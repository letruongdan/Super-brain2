"""Win32 Job Object and suspended-process OS helpers for O9 bounded review execution."""

from __future__ import annotations

import contextlib
import math
import sys
import time
from collections.abc import Callable
from typing import Any

from superbrain.adapters.os._o9_process_identity import (
    ProcessIdentity,
    filetime_ticks_to_utc_rfc3339,
    win32_creation_ticks_for_handle_os,
    win32_is_process_in_job_os,
)

WIN32_MAX_JOB_PIDS = 16_384
WIN32_JOB_DRAIN_TIMEOUT_S = 2.0
WIN32_CREATE_SUSPENDED = 0x00000004
_WIN32_ERROR_MORE_DATA = 234
_WIN32_TH32CS_SNAPTHREAD = 0x00000004
_WIN32_THREAD_SUSPEND_RESUME = 0x0002

__all__ = [
    "WIN32_CREATE_SUSPENDED",
    "WIN32_JOB_DRAIN_TIMEOUT_S",
    "WIN32_MAX_JOB_PIDS",
    "win32_assign_kill_job_os",
    "win32_close_job_os",
    "win32_job_pids_os",
    "win32_resume_process_status_os",
]


def win32_assign_kill_job_os(raw_handle: int, *, job_slot: list[int | None] | None = None) -> int | None:
    """Create a kill-on-close Win32 Job Object and assign ``raw_handle`` before resume."""
    if sys.platform != "win32" or isinstance(raw_handle, bool) or raw_handle <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class _BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    target_slot: list[int | None] = [None] if job_slot is None else job_slot
    assigned = False
    kernel32: Any = None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        target_slot[0] = int(kernel32.CreateJobObjectW(None, None) or 0) or None
        if target_slot[0] is None:
            return None
        job_h = wintypes.HANDLE(target_slot[0])
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(job_h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        if not kernel32.AssignProcessToJobObject(job_h, raw_handle):
            return None
        assigned = True
        return target_slot[0]
    except BaseException:
        if job_slot is None and kernel32 is not None and target_slot[0] is not None:
            closing = target_slot[0]
            target_slot[0] = None
            kernel32.CloseHandle(wintypes.HANDLE(closing))
        raise
    finally:
        if not assigned and kernel32 is not None and target_slot[0] is not None:
            closing = target_slot[0]
            target_slot[0] = None
            kernel32.CloseHandle(wintypes.HANDLE(closing))


def win32_resume_process_status_os(
    pid: int,
    *,
    deadline_monotonic: float | None = None,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> tuple[bool, bool]:
    """Resume newly spawned suspended Win32 threads; return ``(fully_resumed, any_resumed)``."""
    if sys.platform != "win32" or isinstance(pid, bool) or pid <= 0:
        return False, False
    if deadline_monotonic is not None and monotonic_fn() >= deadline_monotonic:
        return False, False
    import ctypes
    from ctypes import wintypes

    class _ThreadEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    k32.Thread32First.restype = wintypes.BOOL
    k32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    k32.Thread32Next.restype = wintypes.BOOL
    k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenThread.restype = wintypes.HANDLE
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    snap = k32.CreateToolhelp32Snapshot(_WIN32_TH32CS_SNAPTHREAD, 0)
    if not snap or int(snap) == ctypes.c_void_p(-1).value:
        return False, False
    resumed = 0
    still_suspended = 0
    deadline_expired = False
    try:
        entry = _ThreadEntry32()
        entry.dwSize = ctypes.sizeof(_ThreadEntry32)
        if not k32.Thread32First(snap, ctypes.byref(entry)):
            return False, False
        while True:
            if deadline_monotonic is not None and monotonic_fn() >= deadline_monotonic:
                deadline_expired = True
                break
            if int(entry.th32OwnerProcessID) == pid:
                th = k32.OpenThread(_WIN32_THREAD_SUSPEND_RESUME, False, int(entry.th32ThreadID))
                if th:
                    try:
                        if deadline_monotonic is not None and monotonic_fn() >= deadline_monotonic:
                            deadline_expired = True
                            break
                        prev = int(k32.ResumeThread(th))
                        if prev != 0xFFFFFFFF:
                            if prev == 1:
                                resumed += 1
                            elif prev > 1:
                                still_suspended += 1
                    finally:
                        k32.CloseHandle(th)
            if not k32.Thread32Next(snap, ctypes.byref(entry)):
                break
        return (not deadline_expired and still_suspended == 0 and resumed >= 1), (resumed >= 1)
    finally:
        k32.CloseHandle(snap)


def win32_job_pids_os(job: int) -> list[int] | None:
    """Return active PIDs reported inside ``job``, or ``None`` if query fails."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
    ]
    kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    capacity = 64
    while True:
        class _ProcessList(ctypes.Structure):
            _fields_ = [
                ("assigned", wintypes.DWORD),
                ("count", wintypes.DWORD),
                ("ids", ctypes.c_size_t * capacity),
            ]

        info = _ProcessList()
        ctypes.set_last_error(0)
        ok = kernel32.QueryInformationJobObject(wintypes.HANDLE(job), 3, ctypes.byref(info), ctypes.sizeof(info), None)
        err = ctypes.get_last_error()
        if not ok and err != _WIN32_ERROR_MORE_DATA:
            return None
        if not ok or info.count < info.assigned:
            needed = max(capacity * 2, int(info.assigned))
            if needed > WIN32_MAX_JOB_PIDS:
                return None
            capacity = needed
            continue
        return [int(info.ids[idx]) for idx in range(info.count) if 0 < int(info.ids[idx]) <= 0xFFFFFFFF]


def win32_close_job_os(
    job: int | None,
    *,
    terminate: bool,
    collected: list[ProcessIdentity] | None = None,
    deadline_monotonic: float | None = None,
    job_slot: list[int | None] | None = None,
    job_pids_fn: Callable[[int], list[int] | None] = win32_job_pids_os,
    is_in_job_fn: Callable[[int, int], bool] = win32_is_process_in_job_os,
    creation_ticks_fn: Callable[[int], int | None] = win32_creation_ticks_for_handle_os,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> bool:
    """Terminate/drain verified members of ``job`` under a shared wall-clock deadline and close handle once."""
    target_slot: list[int | None] = [job] if job_slot is None else job_slot
    if target_slot[0] is None or sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    open_handles: list[int] = []
    kernel32: Any = None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateJobObject.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        deadline = (monotonic_fn() + WIN32_JOB_DRAIN_TIMEOUT_S) if deadline_monotonic is None else deadline_monotonic
        terminated = False
        job_val = int(target_slot[0])
        while True:
            pids = job_pids_fn(job_val)
            if pids is None:
                if terminate and not terminated:
                    kernel32.TerminateJobObject(wintypes.HANDLE(job_val), 1)
                return False
            if not pids:
                if terminate and not terminated and not kernel32.TerminateJobObject(wintypes.HANDLE(job_val), 1):
                    return False
                return True
            batch: list[int] = []
            for pid in pids:
                if monotonic_fn() >= deadline:
                    break
                handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)
                if not handle:
                    continue
                handle_val = int(handle)
                open_handles.append(handle_val)
                if not is_in_job_fn(handle_val, job_val):
                    open_handles.pop()
                    kernel32.CloseHandle(wintypes.HANDLE(handle_val))
                    continue
                if collected is not None:
                    ticks = creation_ticks_fn(handle_val)
                    if ticks is not None:
                        ident = ProcessIdentity(pid=pid, started_at=filetime_ticks_to_utc_rfc3339(ticks))
                        if ident not in collected:
                            collected.append(ident)
                batch.append(handle_val)
            if terminate and not terminated:
                if not kernel32.TerminateJobObject(wintypes.HANDLE(job_val), 1):
                    return False
                terminated = True
            for handle_val in batch:
                remaining = deadline - monotonic_fn()
                if remaining <= 0:
                    return False
                kernel32.WaitForSingleObject(wintypes.HANDLE(handle_val), max(1, math.ceil(remaining * 1000)))
            if monotonic_fn() >= deadline:
                return False
    finally:
        if kernel32 is None:
            with contextlib.suppress(Exception):
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
        if kernel32 is not None:
            def _close_member(hv: int) -> None:
                with contextlib.suppress(OSError):
                    kernel32.CloseHandle(wintypes.HANDLE(hv))

            with contextlib.ExitStack() as close_stack:
                if target_slot[0] is not None:
                    closing_job = target_slot[0]
                    target_slot[0] = None
                    close_stack.callback(kernel32.CloseHandle, wintypes.HANDLE(closing_job))
                for handle_val in reversed(open_handles):
                    close_stack.callback(_close_member, handle_val)
