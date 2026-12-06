"""Bounded subprocess execution and Win32 Job Object / POSIX process-group cleanup."""

from __future__ import annotations

import contextlib
import math
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    ProcessTreeExitObservation,
    capture_process_identity,
    filetime_ticks_to_utc_rfc3339,
    observe_process_tree_exit,
    probe_process_alive,
    win32_creation_ticks_for_handle,
    win32_is_process_in_job,
)
from superbrain.core.errors import BrainError, ErrorCode

_WIN32_MAX_JOB_PIDS = 16_384
_WIN32_JOB_DRAIN_TIMEOUT_S = 2.0
_WIN32_ERROR_MORE_DATA = 234
_WIN32_CREATE_SUSPENDED = 0x00000004
_WIN32_TH32CS_SNAPTHREAD = 0x00000004
_WIN32_THREAD_SUSPEND_RESUME = 0x0002


@dataclass(frozen=True)
class BoundedProcessRunResult:
    """Outcome of ``spawn_bounded_process_observed`` including tracked process-tree cleanup."""

    exit_code: int | None
    timed_out: bool
    stdout: str
    stderr: str
    observed_identities: tuple[ProcessIdentity, ...]
    cleanup_observation: ProcessTreeExitObservation
    containment_established: bool = False


def _capture_popen_root_identity(proc: subprocess.Popen[str]) -> ProcessIdentity | None:
    if sys.platform == "win32":
        raw_handle = getattr(proc, "_handle", None)
        if not isinstance(raw_handle, bool) and isinstance(raw_handle, int) and raw_handle > 0:
            ticks = win32_creation_ticks_for_handle(raw_handle)
            if ticks is not None:
                return ProcessIdentity(pid=proc.pid, started_at=filetime_ticks_to_utc_rfc3339(ticks))
    return capture_process_identity(proc.pid)


def _assign_win32_kill_job(proc: subprocess.Popen[str]) -> int | None:
    if sys.platform != "win32":
        return None
    raw_handle = getattr(proc, "_handle", None)
    if isinstance(raw_handle, bool) or not isinstance(raw_handle, int) or raw_handle <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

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

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        return None
    if not kernel32.AssignProcessToJobObject(job, raw_handle):
        kernel32.CloseHandle(job)
        return None
    return int(job)


def _resume_win32_process(pid: int) -> bool:
    if sys.platform != "win32" or isinstance(pid, bool) or pid <= 0:
        return False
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
        return False
    resumed = 0
    try:
        entry = _ThreadEntry32()
        entry.dwSize = ctypes.sizeof(_ThreadEntry32)
        if not k32.Thread32First(snap, ctypes.byref(entry)):
            return False
        while True:
            if int(entry.th32OwnerProcessID) == pid:
                th = k32.OpenThread(_WIN32_THREAD_SUSPEND_RESUME, False, int(entry.th32ThreadID))
                if th:
                    try:
                        prev = int(k32.ResumeThread(th))
                        if prev != 0xFFFFFFFF and prev >= 1:
                            resumed += 1
                    finally:
                        k32.CloseHandle(th)
            if not k32.Thread32Next(snap, ctypes.byref(entry)):
                break
        return resumed >= 1
    finally:
        k32.CloseHandle(snap)


def _win32_job_pids(job: int) -> list[int] | None:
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
            if needed > _WIN32_MAX_JOB_PIDS:
                return None
            capacity = needed
            continue
        return [int(info.ids[idx]) for idx in range(info.count) if 0 < int(info.ids[idx]) <= 0xFFFFFFFF]


def _prepare_stdin_source(
    stdin_text: str,
    env: Mapping[str, str],
) -> tuple[int | IO[bytes], IO[bytes] | None]:
    if stdin_text == "":
        return subprocess.DEVNULL, None
    temp_dir: str | None = None
    for key in ("TMP", "TEMP", "TMPDIR"):
        cand = env.get(key)
        if cand and Path(cand).is_dir():
            temp_dir = cand
            break
    fh = tempfile.TemporaryFile(mode="w+b", dir=temp_dir)
    try:
        fh.write(stdin_text.encode("utf-8"))
        fh.flush()
        fh.seek(0)
    except BaseException:
        fh.close()
        raise
    return fh, fh


def _snapshot_job_identities(
    root_identity: ProcessIdentity | None,
    win_job: int | None,
) -> list[ProcessIdentity]:
    seeds: list[ProcessIdentity] = []
    seen: set[tuple[int, str]] = set()

    def _add(ident: ProcessIdentity | None) -> None:
        if ident is None:
            return
        key = (ident.pid, ident.started_at)
        if key not in seen:
            seen.add(key)
            seeds.append(ident)

    _add(root_identity)
    if sys.platform != "win32" or win_job is None:
        return seeds
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    for jpid in _win32_job_pids(win_job) or ():
        handle = k32.OpenProcess(0x1000, False, jpid)
        if not handle:
            continue
        try:
            if not win32_is_process_in_job(int(handle), win_job):
                continue
            ticks = win32_creation_ticks_for_handle(int(handle))
            if ticks is not None:
                _add(ProcessIdentity(pid=jpid, started_at=filetime_ticks_to_utc_rfc3339(ticks)))
        finally:
            k32.CloseHandle(handle)
    return seeds


def _close_win32_job(job: int | None, *, terminate: bool, collected: list[ProcessIdentity] | None = None) -> bool:
    if job is None or sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    deadline = time.monotonic() + _WIN32_JOB_DRAIN_TIMEOUT_S
    handles: list[int] = []
    terminated = False
    try:
        while True:
            pids = _win32_job_pids(job)
            if pids is None:
                if terminate and not terminated:
                    kernel32.TerminateJobObject(wintypes.HANDLE(job), 1)
                return False
            if not pids:
                if terminate and not terminated and not kernel32.TerminateJobObject(wintypes.HANDLE(job), 1):
                    return False
                return True
            batch: list[int] = []
            for pid in pids:
                handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)
                if not handle:
                    continue
                if not win32_is_process_in_job(int(handle), job):
                    kernel32.CloseHandle(handle)
                    continue
                if collected is not None:
                    ticks = win32_creation_ticks_for_handle(int(handle))
                    if ticks is not None:
                        ident = ProcessIdentity(pid=pid, started_at=filetime_ticks_to_utc_rfc3339(ticks))
                        if ident not in collected:
                            collected.append(ident)
                batch.append(int(handle))
                handles.append(int(handle))
            if not terminated:
                if not kernel32.TerminateJobObject(wintypes.HANDLE(job), 1):
                    return False
                terminated = True
            for handle in batch:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                kernel32.WaitForSingleObject(handle, max(1, math.ceil(remaining * 1000)))
            if time.monotonic() >= deadline:
                return False
    finally:
        for handle in handles:
            kernel32.CloseHandle(wintypes.HANDLE(handle))
        kernel32.CloseHandle(wintypes.HANDLE(job))


def _kill_process_tree(
    proc: subprocess.Popen[str],
    win_job: int | None,
    collected: list[ProcessIdentity] | None = None,
) -> bool:
    if sys.platform != "win32":
        return False
    drained = _close_win32_job(win_job, terminate=True, collected=collected) if win_job is not None else False
    with contextlib.suppress(OSError):
        proc.kill()
    return drained


def _drain_terminated_popen(proc: subprocess.Popen[str]) -> None:
    try:
        proc.communicate(timeout=1.0)
    except (subprocess.TimeoutExpired, OSError):
        with contextlib.suppress(subprocess.SubprocessError, OSError):
            proc.kill()
            proc.wait(timeout=1.0)
        # Do not call stdout.close()/stderr.close() after TimeoutExpired: Python's
        # communicate() reader thread holds the BufferedReader lock while any surviving
        # descendant keeps the write end open, which would block past the cutoff.
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        return
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            with contextlib.suppress(OSError):
                stream.close()


def _finalize_cleanup_observation(
    collected: Sequence[ProcessIdentity],
    *,
    containment_established: bool,
    drained_empty: bool,
    timeout_s: float,
) -> tuple[ProcessTreeExitObservation, bool]:
    obs = observe_process_tree_exit(collected, timeout_s=timeout_s)
    if not containment_established:
        detail = "job_containment_unavailable" if obs.passed else obs.detail_code
        return (
            ProcessTreeExitObservation(
                passed=False,
                detail_code=detail,
                observed_identities=obs.observed_identities,
                surviving_identities=obs.surviving_identities,
                unverifiable_identities=obs.unverifiable_identities,
            ),
            False,
        )
    if not drained_empty:
        detail = "job_drain_incomplete" if obs.passed else obs.detail_code
        return (
            ProcessTreeExitObservation(
                passed=False,
                detail_code=detail,
                observed_identities=obs.observed_identities,
                surviving_identities=obs.surviving_identities,
                unverifiable_identities=obs.unverifiable_identities,
            ),
            False,
        )
    return obs, obs.passed


def spawn_bounded_process_observed(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
) -> BoundedProcessRunResult:
    """Run ``argv`` inside fail-closed OS containment and observe exit of the entire process tree."""
    if not argv or isinstance(deadline_s, bool) or not math.isfinite(deadline_s) or deadline_s <= 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid subprocess invocation parameters")
    if not cwd.is_dir():
        raise BrainError(ErrorCode.INVALID_INPUT, "review cwd must be an existing directory")

    if sys.platform != "win32":
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=(),
            cleanup_observation=ProcessTreeExitObservation(
                passed=False,
                detail_code="job_containment_unavailable",
            ),
            containment_established=False,
        )

    win_flags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | _WIN32_CREATE_SUSPENDED
    )

    stdin_arg, stdin_handle = _prepare_stdin_source(stdin_text, env)
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=str(cwd),
            env=dict(env),
            stdin=stdin_arg,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            creationflags=win_flags,
        )
    except (OSError, subprocess.SubprocessError):
        if stdin_handle is not None:
            with contextlib.suppress(OSError):
                stdin_handle.close()
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=(),
            cleanup_observation=ProcessTreeExitObservation(passed=False, detail_code="spawn_failed"),
            containment_established=False,
        )

    win_job: int | None = None
    cleanup_completed = False
    containment_established = False
    try:
        root_identity = _capture_popen_root_identity(proc)
        collected: list[ProcessIdentity] = [root_identity] if root_identity is not None else []
        win_job = _assign_win32_kill_job(proc)
        resumed = _resume_win32_process(proc.pid) if win_job is not None else False
        if win_job is None or not resumed:
            if win_job is not None:
                _close_win32_job(win_job, terminate=True, collected=collected)
                win_job = None
            with contextlib.suppress(OSError):
                proc.kill()
            _drain_terminated_popen(proc)
            cleanup_completed = True
            cleanup_obs, _ = _finalize_cleanup_observation(
                collected, containment_established=False, drained_empty=False, timeout_s=0.5
            )
            return BoundedProcessRunResult(
                exit_code=None,
                timed_out=False,
                stdout="",
                stderr="",
                observed_identities=tuple(collected),
                cleanup_observation=cleanup_obs,
                containment_established=False,
            )
        containment_established = True

        stdout_text, stderr_text = proc.communicate(timeout=deadline_s)
        rc: int | None = int(proc.returncode)
        collected = _snapshot_job_identities(root_identity, win_job)
        job_pids = _win32_job_pids(win_job)
        lingering = any(probe_process_alive(ident) == "alive" for ident in collected)
        should_terminate = bool(job_pids is None or job_pids or lingering)
        drained_empty = _close_win32_job(win_job, terminate=should_terminate, collected=collected)
        win_job = None
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected, containment_established=containment_established, drained_empty=drained_empty, timeout_s=0.5
        )
        return BoundedProcessRunResult(
            exit_code=rc,
            timed_out=False,
            stdout=stdout_text,
            stderr=stderr_text,
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    except subprocess.TimeoutExpired:
        collected = _snapshot_job_identities(root_identity, win_job)
        drained_empty = _kill_process_tree(proc, win_job, collected)
        win_job = None
        _drain_terminated_popen(proc)
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected, containment_established=containment_established, drained_empty=drained_empty, timeout_s=1.0
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=True,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    except (OSError, subprocess.SubprocessError):
        collected = _snapshot_job_identities(root_identity, win_job)
        drained_empty = _kill_process_tree(proc, win_job, collected)
        win_job = None
        _drain_terminated_popen(proc)
        cleanup_completed = True
        cleanup_obs, full_contained = _finalize_cleanup_observation(
            collected, containment_established=containment_established, drained_empty=drained_empty, timeout_s=1.0
        )
        return BoundedProcessRunResult(
            exit_code=None,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=tuple(collected),
            cleanup_observation=cleanup_obs,
            containment_established=full_contained,
        )
    finally:
        if win_job is not None:
            _close_win32_job(win_job, terminate=True)
            win_job = None
        if not cleanup_completed:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc.kill()
            _drain_terminated_popen(proc)
        if stdin_handle is not None:
            with contextlib.suppress(OSError):
                stdin_handle.close()


def spawn_bounded_process(
    argv: tuple[str, ...],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_text: str,
    deadline_s: float,
) -> tuple[int | None, bool, str, str]:
    """Run ``argv`` with explicit shell-free process tree isolation and hard deadline termination."""
    res = spawn_bounded_process_observed(
        argv,
        cwd=cwd,
        env=env,
        stdin_text=stdin_text,
        deadline_s=deadline_s,
    )
    if not res.containment_established or not res.cleanup_observation.passed:
        return (None, res.timed_out, "", "")
    return (res.exit_code, res.timed_out, res.stdout, res.stderr)
