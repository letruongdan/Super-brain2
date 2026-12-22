"""OS process creation-time identity, descendant snapshot, and termination helpers for O9 harness."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.capture import require_iso_utc_timestamp

_FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
_WIN32_STILL_ACTIVE = 259
_WIN32_ERROR_ACCESS_DENIED = 5
_WIN32_ERROR_NO_MORE_FILES = 18
_WIN32_ERROR_INVALID_PARAMETER = 87
_WIN32_WAIT_OBJECT_0 = 0
_WIN32_WAIT_TIMEOUT = 0x102
_WIN32_TH32CS_SNAPPROCESS = 0x00000002

ProcessProbeState = Literal["exited", "alive", "unverifiable"]

__all__ = [
    "ProcessIdentity",
    "ProcessProbeState",
    "ProcessTreeExitObservation",
    "collect_descendant_identities_os",
    "filetime_ticks_to_utc_rfc3339",
    "libproc_bsdinfo",
    "linux_boot_params",
    "linux_stat_fields",
    "probe_process_alive_os",
    "process_started_at_for_pid_os",
    "started_at_to_floor_ticks",
    "terminate_single_verified_identity_os",
    "win32_capture_popen_root_identity",
    "win32_creation_ticks_for_handle_os",
    "win32_creation_ticks_for_pid_os",
    "win32_inherited_parent_pid_os",
    "win32_is_process_in_job_os",
    "win32_kernel32",
    "win32_snapshot_process_parents_os",
]


@dataclass(frozen=True)
class ProcessIdentity:
    """OS-verified process identity pairing PID with canonical UTC creation time."""

    pid: int
    started_at: str

    def __post_init__(self) -> None:
        if isinstance(self.pid, bool) or not isinstance(self.pid, int) or self.pid <= 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "process pid must be a positive integer")
        require_iso_utc_timestamp(self.started_at)


@dataclass(frozen=True)
class ProcessTreeExitObservation:
    """Fail-closed verification result proving whether every tracked process exited."""

    passed: bool
    detail_code: str
    observed_identities: tuple[ProcessIdentity, ...] = ()
    surviving_identities: tuple[ProcessIdentity, ...] = ()
    unverifiable_identities: tuple[ProcessIdentity, ...] = ()


def filetime_ticks_to_utc_rfc3339(ticks_100ns: int) -> str:
    """Format Win32 100ns FILETIME ticks into canonical microsecond UTC RFC3339."""
    dt = _FILETIME_EPOCH + timedelta(microseconds=ticks_100ns // 10)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def started_at_to_floor_ticks(started_at: str) -> int | None:
    """Parse UTC RFC3339 timestamp to 100ns Win32 FILETIME ticks floor."""
    try:
        parsed = datetime.fromisoformat(started_at[:-1] + "+00:00")
    except ValueError:
        return None
    delta = parsed.astimezone(UTC) - _FILETIME_EPOCH
    micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return micros * 10


def win32_kernel32() -> Any:
    """Load and configure ``kernel32`` DLL bindings for process inspection and termination."""
    if sys.platform != "win32":
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "Win32 kernel32 unavailable on this OS")
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    k32.GetProcessTimes.restype = wintypes.BOOL
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def win32_is_process_in_job_os(handle: int, job: int) -> bool:
    """Return True iff the open Win32 process ``handle`` is currently assigned to ``job``."""
    if sys.platform != "win32" or isinstance(handle, bool) or isinstance(job, bool) or handle <= 0 or job <= 0:
        return False
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    k32.IsProcessInJob.restype = wintypes.BOOL
    in_job = wintypes.BOOL(0)
    ok = k32.IsProcessInJob(wintypes.HANDLE(handle), wintypes.HANDLE(job), ctypes.byref(in_job))
    return bool(ok and in_job.value)


def win32_inherited_parent_pid_os(handle: int) -> int | None:
    """Query inherited parent PID via ``NtQueryInformationProcess`` on Win32."""
    if sys.platform != "win32" or isinstance(handle, bool) or handle <= 0:
        return None
    import ctypes
    from ctypes import wintypes

    class _ProcessBasicInfo(ctypes.Structure):
        _fields_ = [
            ("ExitStatus", ctypes.c_ssize_t),
            ("PebBaseAddress", ctypes.c_void_p),
            ("AffinityMask", ctypes.c_size_t),
            ("BasePriority", ctypes.c_ssize_t),
            ("UniqueProcessId", ctypes.c_size_t),
            ("InheritedFromUniqueProcessId", ctypes.c_size_t),
        ]

    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    ntdll.NtQueryInformationProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.ULONG,
        ctypes.POINTER(wintypes.ULONG),
    ]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_uint32
    info = _ProcessBasicInfo()
    ret_len = wintypes.ULONG(0)
    status = ntdll.NtQueryInformationProcess(
        wintypes.HANDLE(handle),
        0,
        ctypes.byref(info),
        ctypes.sizeof(info),
        ctypes.byref(ret_len),
    )
    if int(status) != 0:
        return None
    return int(info.InheritedFromUniqueProcessId)


def win32_creation_ticks_for_handle_os(
    handle: int,
    *,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
) -> int | None:
    """Return raw 100ns FILETIME creation ticks for an open Win32 process handle."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    k32 = kernel32_factory()
    times = [wintypes.FILETIME() for _ in range(4)]
    if not k32.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times)):
        return None
    return (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)


def win32_creation_ticks_for_pid_os(
    pid: int,
    *,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
    creation_ticks_fn: Callable[[int], int | None] | None = None,
) -> int | None:
    """Return raw 100ns FILETIME creation ticks for live Win32 ``pid``."""
    if sys.platform != "win32" or isinstance(pid, bool) or pid <= 0:
        return None
    k32 = kernel32_factory()
    close_handle = False
    if pid == os.getpid():
        handle = k32.GetCurrentProcess()
    else:
        handle = k32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return None
        close_handle = True
    try:
        ticks_fn = win32_creation_ticks_for_handle_os if creation_ticks_fn is None else creation_ticks_fn
        return ticks_fn(int(handle))
    finally:
        if close_handle:
            k32.CloseHandle(handle)


def win32_snapshot_process_parents_os(
    *,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
) -> dict[int, int] | None:
    """Capture ``{pid: ppid}`` via Win32 Toolhelp process snapshot."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    k32 = kernel32_factory()
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    snap = k32.CreateToolhelp32Snapshot(_WIN32_TH32CS_SNAPPROCESS, 0)
    if not snap or int(snap) == ctypes.c_void_p(-1).value:
        return None
    parents: dict[int, int] = {}
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        ctypes.set_last_error(0)
        if not k32.Process32FirstW(snap, ctypes.byref(entry)):
            return parents if ctypes.get_last_error() == _WIN32_ERROR_NO_MORE_FILES else None
        while True:
            pid = int(entry.th32ProcessID)
            if pid > 0:
                parents[pid] = int(entry.th32ParentProcessID)
            ctypes.set_last_error(0)
            if not k32.Process32NextW(snap, ctypes.byref(entry)):
                if ctypes.get_last_error() != _WIN32_ERROR_NO_MORE_FILES:
                    return None
                break
        return parents
    finally:
        k32.CloseHandle(snap)


def linux_stat_fields(pid: int) -> tuple[str, int, int] | None:
    """Parse ``(state, ppid, start_ticks)`` from ``/proc/<pid>/stat``."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    if not raw.startswith(f"{pid} ("):
        return None
    fields = raw.rpartition(")")[2].split()
    if len(fields) <= 19:
        return None
    try:
        return fields[0], int(fields[1]), int(fields[19])
    except ValueError:
        return None


def linux_boot_params() -> tuple[float, int] | None:
    """Read Linux ``(btime, clk_tck)`` for ``/proc/<pid>/stat`` start time conversion."""
    sysconf = getattr(os, "sysconf", None)
    if sysconf is None:
        return None
    try:
        for line in Path("/proc/stat").read_text(encoding="ascii").splitlines():
            if line.startswith("btime "):
                return float(line.split()[1]), int(sysconf("SC_CLK_TCK"))
    except (OSError, ValueError):
        return None
    return None


def libproc_bsdinfo(pid: int) -> tuple[int, str] | None:
    """Query macOS ``libproc`` ``PROC_PIDTBSDINFO`` for ``(status, started_at)``."""
    if sys.platform != "darwin":
        return None
    import ctypes
    import struct

    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    except OSError:
        return None
    buf = ctypes.create_string_buffer(136)
    if lib.proc_pidinfo(pid, 3, 0, buf, 136) != 136:
        return None
    if struct.unpack_from("<I", buf.raw, 12)[0] != pid:
        return None
    status = struct.unpack_from("<I", buf.raw, 4)[0]
    sec, usec = struct.unpack_from("<QQ", buf.raw, 120)
    dt = datetime.fromtimestamp(sec, tz=UTC) + timedelta(microseconds=usec)
    return int(status), dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def process_started_at_for_pid_os(
    pid: int,
    *,
    creation_ticks_for_pid_fn: Callable[[int], int | None] | None = None,
) -> str | None:
    """Return canonical UTC RFC3339 OS creation timestamp for ``pid``, or ``None`` if unavailable."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if sys.platform == "win32":
        fn = win32_creation_ticks_for_pid_os if creation_ticks_for_pid_fn is None else creation_ticks_for_pid_fn
        ticks = fn(pid)
        return filetime_ticks_to_utc_rfc3339(ticks) if ticks is not None else None
    if sys.platform.startswith("linux"):
        boot = linux_boot_params()
        fields = linux_stat_fields(pid)
        if boot is None or fields is None:
            return None
        btime_s, hz = boot
        return datetime.fromtimestamp(btime_s + (fields[2] / float(hz)), tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if sys.platform == "darwin":
        info = libproc_bsdinfo(pid)
        return info[1] if info is not None else None
    return None


def win32_capture_popen_root_identity(
    pid: int,
    raw_handle: object,
    *,
    creation_ticks_fn: Callable[[int], int | None] = win32_creation_ticks_for_handle_os,
    capture_identity_fn: Callable[[int], ProcessIdentity | None] | None = None,
) -> ProcessIdentity | None:
    """Capture ``ProcessIdentity`` preferring open Win32 process handle when available."""
    if sys.platform == "win32":
        if not isinstance(raw_handle, bool) and isinstance(raw_handle, int) and raw_handle > 0:
            ticks = creation_ticks_fn(raw_handle)
            if ticks is not None:
                return ProcessIdentity(pid=pid, started_at=filetime_ticks_to_utc_rfc3339(ticks))
    if capture_identity_fn is not None:
        return capture_identity_fn(pid)
    started = process_started_at_for_pid_os(pid)
    return ProcessIdentity(pid=pid, started_at=started) if started is not None else None


def probe_process_alive_os(
    identity: ProcessIdentity,
    *,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
    creation_ticks_fn: Callable[[int], int | None] = win32_creation_ticks_for_handle_os,
    snapshot_parents_fn: Callable[[], dict[int, int] | None] = win32_snapshot_process_parents_os,
) -> ProcessProbeState:
    """Inspect OS process table by ``(pid, started_at)``; returns ``exited``, ``alive``, or ``unverifiable``."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = kernel32_factory()
        has_sync = True
        handle: Any = 0
        try:
            ctypes.set_last_error(0)
            handle = k32.OpenProcess(0x00101000, False, identity.pid)
            if not handle:
                err = ctypes.get_last_error()
                if err == _WIN32_ERROR_INVALID_PARAMETER:
                    return "exited"
                if err == _WIN32_ERROR_ACCESS_DENIED:
                    has_sync = False
                    ctypes.set_last_error(0)
                    handle = k32.OpenProcess(0x1000, False, identity.pid)
                    if not handle:
                        if ctypes.get_last_error() == _WIN32_ERROR_INVALID_PARAMETER:
                            return "exited"
                        snap = snapshot_parents_fn()
                        if snap is not None and identity.pid not in snap:
                            return "exited"
                        return "unverifiable"
                else:
                    return "unverifiable"
            ticks = creation_ticks_fn(int(handle))
            if ticks is None:
                return "unverifiable"
            if filetime_ticks_to_utc_rfc3339(ticks) != identity.started_at:
                return "exited"
            if has_sync:
                wait_rc = int(k32.WaitForSingleObject(handle, 0))
                if wait_rc == _WIN32_WAIT_OBJECT_0:
                    return "exited"
                return "alive" if wait_rc == _WIN32_WAIT_TIMEOUT else "unverifiable"
            exit_code = wintypes.DWORD()
            if k32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return "exited" if exit_code.value != _WIN32_STILL_ACTIVE else "alive"
            return "unverifiable"
        finally:
            if handle:
                k32.CloseHandle(handle)

    if sys.platform.startswith("linux"):
        if not Path(f"/proc/{identity.pid}").exists():
            return "exited"
        fields = linux_stat_fields(identity.pid)
        boot = linux_boot_params()
        if fields is None:
            return "exited" if not Path(f"/proc/{identity.pid}").exists() else "unverifiable"
        if fields[0] == "Z":
            return "exited"
        if boot is None:
            return "unverifiable"
        btime_s, hz = boot
        started = datetime.fromtimestamp(btime_s + (fields[2] / float(hz)), tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return "alive" if started == identity.started_at else "exited"

    if sys.platform == "darwin":
        info = libproc_bsdinfo(identity.pid)
        if info is None:
            try:
                os.kill(identity.pid, 0)
            except ProcessLookupError:
                return "exited"
            except PermissionError:
                return "unverifiable"
            return "unverifiable"
        status, started = info
        return "exited" if status == 5 or started != identity.started_at else "alive"

    return "unverifiable"


def collect_descendant_identities_os(
    seeds: Sequence[ProcessIdentity],
    *,
    job_handle: int | None = None,
    snapshot_parents_fn: Callable[[], dict[int, int] | None] = win32_snapshot_process_parents_os,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
    is_in_job_fn: Callable[[int, int], bool] = win32_is_process_in_job_os,
    creation_ticks_fn: Callable[[int], int | None] = win32_creation_ticks_for_handle_os,
    inherited_ppid_fn: Callable[[int], int | None] = win32_inherited_parent_pid_os,
    capture_identity_fn: Callable[[int], ProcessIdentity | None] | None = None,
) -> list[ProcessIdentity]:
    """Discover descendant process identities verifying creator/job membership and creation time."""
    if not seeds:
        return []
    if sys.platform == "win32":
        parents = snapshot_parents_fn()
        if not parents:
            return []
        by_ppid: dict[int, list[int]] = {}
        for pid, ppid in parents.items():
            if ppid > 0 and pid != ppid:
                by_ppid.setdefault(ppid, []).append(pid)
        k32 = kernel32_factory()
        collected: list[ProcessIdentity] = []
        seen_pids: set[int] = set()
        queue: list[tuple[int, int | None]] = []
        for seed in seeds:
            if seed.pid not in seen_pids:
                seen_pids.add(seed.pid)
                queue.append((seed.pid, started_at_to_floor_ticks(seed.started_at)))
        while queue:
            parent_pid, parent_floor = queue.pop(0)
            for child_pid in by_ppid.get(parent_pid, ()):
                if child_pid in seen_pids:
                    continue
                handle = k32.OpenProcess(0x1000, False, int(child_pid))
                if not handle:
                    continue
                try:
                    if job_handle is not None:
                        if not is_in_job_fn(int(handle), job_handle):
                            continue
                    elif inherited_ppid_fn(int(handle)) != parent_pid:
                        continue
                    child_ticks = creation_ticks_fn(int(handle))
                finally:
                    k32.CloseHandle(handle)
                if child_ticks is None:
                    continue
                if parent_floor is not None and child_ticks < parent_floor:
                    continue
                seen_pids.add(child_pid)
                ident = ProcessIdentity(pid=child_pid, started_at=filetime_ticks_to_utc_rfc3339(child_ticks))
                collected.append(ident)
                queue.append((child_pid, child_ticks))
        return collected

    by_ppid_posix: dict[int, list[int]] = {}
    if sys.platform.startswith("linux") and Path("/proc").is_dir():
        try:
            with os.scandir("/proc") as scan:
                for entry in scan:
                    if entry.name.isdigit():
                        cpid = int(entry.name)
                        fields = linux_stat_fields(cpid)
                        if fields is not None and fields[0] != "Z" and fields[1] > 0:
                            by_ppid_posix.setdefault(fields[1], []).append(cpid)
        except OSError:
            return []
    elif sys.platform == "darwin":
        try:
            out = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, text=True, check=False, timeout=1.0)
        except (OSError, subprocess.SubprocessError):
            return []
        for line in out.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                by_ppid_posix.setdefault(int(parts[1]), []).append(int(parts[0]))

    collected_posix: list[ProcessIdentity] = []
    seen_posix: set[int] = {s.pid for s in seeds}
    queue_posix = [s.pid for s in seeds]
    while queue_posix:
        parent_pid = queue_posix.pop(0)
        for child_pid in by_ppid_posix.get(parent_pid, ()):
            if child_pid in seen_posix:
                continue
            seen_posix.add(child_pid)
            if capture_identity_fn is not None:
                ident = capture_identity_fn(child_pid)
            else:
                started = process_started_at_for_pid_os(child_pid)
                ident = ProcessIdentity(pid=child_pid, started_at=started) if started is not None else None
            if ident is not None:
                collected_posix.append(ident)
                queue_posix.append(child_pid)
    return collected_posix


def terminate_single_verified_identity_os(
    ident: ProcessIdentity,
    *,
    job_handle: int | None = None,
    kernel32_factory: Callable[[], Any] = win32_kernel32,
    is_in_job_fn: Callable[[int, int], bool] = win32_is_process_in_job_os,
    creation_ticks_fn: Callable[[int], int | None] = win32_creation_ticks_for_handle_os,
    capture_identity_fn: Callable[[int], ProcessIdentity | None] | None = None,
) -> None:
    """Terminate one verified alive process if OS identity (and optional job) matches ``ident``."""
    if sys.platform == "win32":
        k32 = kernel32_factory()
        handle = k32.OpenProcess(0x0001 | 0x1000, False, ident.pid)
        if handle:
            try:
                if job_handle is not None and not is_in_job_fn(int(handle), job_handle):
                    return
                ticks = creation_ticks_fn(int(handle))
                if ticks is not None and filetime_ticks_to_utc_rfc3339(ticks) == ident.started_at:
                    k32.TerminateProcess(handle, 1)
            finally:
                k32.CloseHandle(handle)
        return
    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
    with contextlib.suppress(OSError):
        current = (
            capture_identity_fn(ident.pid)
            if capture_identity_fn is not None
            else (
                ProcessIdentity(pid=ident.pid, started_at=s)
                if (s := process_started_at_for_pid_os(ident.pid)) is not None
                else None
            )
        )
        if current == ident:
            os.kill(ident.pid, sigkill)
