"""Win32 handle and NT kernel-relative OS helpers for O9 physical scratch pinning."""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

from superbrain.adapters.os.physical_fs import stat_physical_identity, win_physical_id_from_handle
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_INVALID_SCRATCH_MSG = "scratch_dir must be an existing non-symlink directory"
_CREATE_HOOKS = threading.local()
_OrphanSink = Callable[[int, Path, PhysicalObjectId | None, int | None, bool, bool], None]
_OrphanLeakHook = Callable[[int, Path, PhysicalObjectId | None], None]
_ORPHAN_HANDLE_SINKS: list[_OrphanSink] = []
_FALLBACK_ORPHAN_HANDLES: list[tuple[int, Path, PhysicalObjectId | None, int | None, bool, bool]] = []


def register_win32_orphan_handle_sink(
    sink: _OrphanSink,
) -> list[tuple[int, Path, PhysicalObjectId | None, int | None, bool, bool]]:
    """Register an adapter sink for orphaned Win32 create handles and drain buffered records."""
    if sink not in _ORPHAN_HANDLE_SINKS:
        _ORPHAN_HANDLE_SINKS.append(sink)
    pending = list(_FALLBACK_ORPHAN_HANDLES)
    _FALLBACK_ORPHAN_HANDLES.clear()
    return pending


def get_exclusive_create_hooks() -> tuple[
    Callable[[PhysicalObjectId], None] | None,
    Callable[[], None] | None,
    _OrphanLeakHook | None,
]:
    """Return active thread-local exclusive-create hooks ``(on_created, on_deleted, on_handle_leak)``."""
    hooks = getattr(_CREATE_HOOKS, "current", None)
    return hooks if hooks is not None else (None, None, None)


@contextlib.contextmanager
def win_exclusive_create_hooks(
    on_created_id: Callable[[PhysicalObjectId], None] | None = None,
    on_deleted_id: Callable[[], None] | None = None,
    on_handle_leak: _OrphanLeakHook | None = None,
) -> Iterator[None]:
    """Thread-local hook stack for recording exclusive file IDs and orphan handles during creation."""
    prev = getattr(_CREATE_HOOKS, "current", None)
    _CREATE_HOOKS.current = (on_created_id, on_deleted_id, on_handle_leak)
    try:
        yield
    finally:
        _CREATE_HOOKS.current = prev

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    USE_WIN32_HANDLES = True

    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _NTDLL = ctypes.WinDLL("ntdll")
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    _OPEN_EXISTING = 3
    _DIR_OPEN_ACCESS = 0x0001 | 0x0080 | 0x00100000  # FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    FILE_SHARE_ALL = 0x1 | 0x2 | 0x4
    FILE_SHARE_PIN_DIR = 0x1 | 0x2  # Exclude FILE_SHARE_DELETE so pinned dir cannot move/unlink
    FILE_SHARE_READ_ONLY = 0x1  # Exclude FILE_SHARE_WRITE and FILE_SHARE_DELETE for binary locks
    _FILE_FLAGS_NOFOLLOW_DIR = 0x02000000 | 0x00200000  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    _FILE_FLAGS_NOFOLLOW_REG = 0x00200000  # OPEN_REPARSE_POINT
    _FILE_READ_ACCESS = 0x80000000 | 0x0080 | 0x00100000  # GENERIC_READ | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    _NT_OBJ_CASE_INSENSITIVE = 0x00000040
    NT_FILE_OPEN = 1
    NT_FILE_CREATE = 2
    NT_FILE_OPEN_IF = 3
    NT_STATUS_NO_SUCH = frozenset({0xC0000034, 0xC000003A})
    NT_DELETE_ACCESS = 0x00010000 | 0x0080 | 0x00100000
    NT_ATTR_ACCESS = 0x0080 | 0x00100000
    NT_READ_ATTR_ACCESS = 0x0001 | 0x0080 | 0x00100000
    NT_TEMP_RW_ACCESS = 0x80000000 | 0x40000000 | 0x00010000 | 0x00100000
    NT_OPEN_NOFOLLOW_OPTS = 0x00200000 | 0x00000020  # OPEN_REPARSE_POINT | SYNCHRONOUS_IO_NONALERT
    NT_OPEN_NOFOLLOW_REG_OPTS = NT_OPEN_NOFOLLOW_OPTS | 0x00000040  # + FILE_NON_DIRECTORY_FILE
    NT_TEMP_OPTS = NT_OPEN_NOFOLLOW_REG_OPTS | 0x00001000  # + DELETE_ON_CLOSE
    FILE_ATTRIBUTE_NORMAL = 0x80
    _FILE_ATTRIBUTE_DIRECTORY = 0x10
    _NT_FILE_DIRECTORY_FILE = 0x00000001
    _FILE_DISPOSITION_INFO = 4

    class _UnicodeString(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", wintypes.LPWSTR)]

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(_UnicodeString)), ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", ctypes.c_void_p), ("SecurityQualityOfService", ctypes.c_void_p),
        ]

    class _IoStatusBlock(ctypes.Structure):
        _fields_ = [("Status", ctypes.c_long), ("Information", ctypes.c_size_t)]

    class _FileDispositionInfo(ctypes.Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]

    _CREATE_FILE_W = _K32.CreateFileW
    _CREATE_FILE_W.argtypes, _CREATE_FILE_W.restype = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ], wintypes.HANDLE
    _SET_FILE_INFO = _K32.SetFileInformationByHandle
    _SET_FILE_INFO.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _SET_FILE_INFO.restype = wintypes.BOOL
    FILE_SHARE_READ_DELETE = 0x1 | 0x4
    _CLOSE_HANDLE = _K32.CloseHandle
    _CLOSE_HANDLE.argtypes, _CLOSE_HANDLE.restype = [wintypes.HANDLE], wintypes.BOOL
    _GET_HANDLE_INFO = _K32.GetHandleInformation
    _GET_HANDLE_INFO.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _GET_HANDLE_INFO.restype = wintypes.BOOL
    _READ_FILE = _K32.ReadFile
    _READ_FILE.argtypes, _READ_FILE.restype = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ], wintypes.BOOL
    _SET_FILE_POINTER_EX = _K32.SetFilePointerEx
    _SET_FILE_POINTER_EX.argtypes, _SET_FILE_POINTER_EX.restype = [
        wintypes.HANDLE, ctypes.c_int64, ctypes.POINTER(ctypes.c_int64), wintypes.DWORD,
    ], wintypes.BOOL
    _GET_FINAL_PATH = _K32.GetFinalPathNameByHandleW
    _GET_FINAL_PATH.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    _GET_FINAL_PATH.restype = wintypes.DWORD
    _NT_CREATE_FILE = _NTDLL.NtCreateFile
    _NT_CREATE_FILE.argtypes, _NT_CREATE_FILE.restype = [
        ctypes.POINTER(wintypes.HANDLE), wintypes.ULONG, ctypes.POINTER(_ObjectAttributes),
        ctypes.POINTER(_IoStatusBlock), ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG,
        wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
    ], ctypes.c_long

    def nt_open_relative(
        dir_handle: int, name: str, *, desired_access: int, create_disposition: int,
        create_options: int, file_attributes: int = 0, share_access: int = FILE_SHARE_ALL,
    ) -> tuple[int, int]:
        """Open or create a child relative to pinned ``dir_handle`` via ``NtCreateFile``."""
        name_buf = ctypes.create_unicode_buffer(name)
        utf16_len = len(name.encode("utf-16-le"))
        us = _UnicodeString(utf16_len, utf16_len, ctypes.cast(name_buf, wintypes.LPWSTR))
        oa = _ObjectAttributes(
            ctypes.sizeof(_ObjectAttributes), wintypes.HANDLE(dir_handle),
            ctypes.pointer(us), _NT_OBJ_CASE_INSENSITIVE, None, None,
        )
        iosb, out_handle = _IoStatusBlock(), wintypes.HANDLE()
        status = int(_NT_CREATE_FILE(
            ctypes.byref(out_handle), desired_access, ctypes.byref(oa), ctypes.byref(iosb),
            None, file_attributes, share_access, create_disposition, create_options, None, 0,
        )) & 0xFFFFFFFF
        return status, (int(out_handle.value or 0) if status == 0 else 0)

    def win_open_pinned_dir_handle(resolved: Path, *, allow_owner_delete: bool = False) -> int:
        """Open a pinned non-symlink Win32 directory handle excluding delete sharing."""
        # Grant DELETE | READ_CONTROL | WRITE_DAC (0x00070000) when owner reclaim may freeze DACL.
        access = _DIR_OPEN_ACCESS | (0x00070000 if allow_owner_delete else 0)
        raw_h = _CREATE_FILE_W(
            str(resolved), access, FILE_SHARE_PIN_DIR, None, _OPEN_EXISTING, _FILE_FLAGS_NOFOLLOW_DIR, None,
        )
        if raw_h == _INVALID_HANDLE or not raw_h:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        return int(raw_h)
    def win_open_shared_dir_handle(resolved: Path) -> int:
        """Open a non-symlink Win32 directory handle with full delete/rename sharing."""
        raw_h = _CREATE_FILE_W(
            str(resolved), _DIR_OPEN_ACCESS, FILE_SHARE_ALL, None, _OPEN_EXISTING, _FILE_FLAGS_NOFOLLOW_DIR, None,
        )
        return 0 if (raw_h == _INVALID_HANDLE or not raw_h) else int(raw_h)
    def win_stat_physical_id(target: Path) -> PhysicalObjectId | None:
        """Read ``PhysicalObjectId`` for ``target`` without following reparse points."""
        raw_h = _CREATE_FILE_W(str(target), 0, FILE_SHARE_ALL, None, _OPEN_EXISTING, _FILE_FLAGS_NOFOLLOW_DIR, None)
        if raw_h == _INVALID_HANDLE or not raw_h:
            return None
        try:
            return win_physical_id_from_handle(int(raw_h), target)
        finally:
            _CLOSE_HANDLE(wintypes.HANDLE(raw_h))

    def _set_delete_disp(handle: int, flag: int) -> bool:
        d = _FileDispositionInfo(flag)
        return bool(_SET_FILE_INFO(wintypes.HANDLE(handle), _FILE_DISPOSITION_INFO, ctypes.byref(d), ctypes.sizeof(d)))
    def win_mark_delete_on_close(handle: int) -> bool:
        """Mark an open Win32 handle delete-on-close via ``SetFileInformationByHandle``."""
        return _set_delete_disp(handle, 1)
    def win_clear_delete_on_close(handle: int) -> bool:
        """Clear ``FILE_DISPOSITION_INFO`` delete flag on an open Win32 handle."""
        return _set_delete_disp(handle, 0)
    def win_close_handle(handle: int) -> None:
        """Close a raw Win32 handle, failing closed if CloseHandle returns False."""
        if not _CLOSE_HANDLE(wintypes.HANDLE(handle)):
            err = ctypes.get_last_error()
            raise ctypes.WinError(err) if err else OSError(f"CloseHandle failed for handle {handle}")
    def win_handle_is_valid(handle: int) -> bool:
        """Return True if ``handle`` refers to an open Win32 kernel handle."""
        if handle <= 0:
            return False
        flags = wintypes.DWORD(0)
        return bool(_GET_HANDLE_INFO(wintypes.HANDLE(handle), ctypes.byref(flags)))
    def win_open_osfhandle(handle: int, flags: int) -> int:
        """Wrap an OS Win32 handle in a CRT file descriptor."""
        return msvcrt.open_osfhandle(handle, flags)
    def win_get_osfhandle(fd: int) -> int:
        """Extract the underlying Win32 handle for a CRT file descriptor."""
        return msvcrt.get_osfhandle(fd)
    def win_physical_id_or_raise(handle: int, path: Path) -> PhysicalObjectId:
        """Read ``PhysicalObjectId`` from an already-open handle or fail closed."""
        return win_physical_id_from_handle(handle, path)
    def _win_final_path(handle: int) -> str | None:
        if handle <= 0 or not win_handle_is_valid(handle):
            return None
        size = 512
        for _ in range(3):
            buf = ctypes.create_unicode_buffer(size)
            n = int(_GET_FINAL_PATH(wintypes.HANDLE(handle), buf, size, 0))
            if n == 0:
                return None
            if n < size:
                return buf.value
            size = n + 1
        return None
    def win_handle_matches_dir_child(child_h: int, dir_h: int, child_name: str) -> bool:
        """Return True iff ``child_h``'s normalized final path equals ``dir_h``'s path / ``child_name``."""
        if not child_name or child_h <= 0 or dir_h <= 0:
            return False
        c_raw, d_raw = _win_final_path(child_h), _win_final_path(dir_h)
        if not c_raw or not d_raw:
            return False
        c_path, d_path = Path(c_raw), Path(d_raw)
        c_p, d_p = c_path.parent.as_posix().casefold(), d_path.as_posix().casefold()
        return c_p == d_p and c_path.name.casefold() == child_name.casefold()
    def win_open_pinned_readonly_file(resolved: Path) -> int:
        """Open a pinned regular file excluding writers and deleters."""
        raw_h = _CREATE_FILE_W(
            str(resolved), _FILE_READ_ACCESS, FILE_SHARE_READ_ONLY, None,
            _OPEN_EXISTING, _FILE_FLAGS_NOFOLLOW_REG, None,
        )
        if raw_h == _INVALID_HANDLE or not raw_h:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned regular file unreadable or locked")
        return int(raw_h)
    def win_read_handle_bytes(handle: int, *, max_bytes: int | None = None) -> bytes:
        """Rewind and read bytes from an open Win32 file handle up to ``max_bytes``."""
        if not _SET_FILE_POINTER_EX(wintypes.HANDLE(handle), 0, None, 0):
            raise BrainError(ErrorCode.INVALID_INPUT, "cannot rewind pinned file handle")
        chunk, n_read, out = ctypes.create_string_buffer(65536), wintypes.DWORD(0), bytearray()
        while True:
            ok = _READ_FILE(wintypes.HANDLE(handle), chunk, 65536, ctypes.byref(n_read), None)
            if not ok:
                raise BrainError(ErrorCode.INVALID_INPUT, "failed reading pinned file handle")
            count = int(n_read.value)
            if count == 0:
                break
            out.extend(chunk.raw[:count])
            if max_bytes is not None and len(out) > max_bytes:
                raise BrainError(ErrorCode.INVALID_INPUT, "verified content exceeds maximum size limit")
        return bytes(out)
    def _close_win_handle_safe(handle: int) -> bool:
        try:
            win_close_handle(handle)
            return True
        except (OSError, BrainError):
            return False

    def _retain_orphan_win32_handle(
        handle: int, child_path: Path, expected_cid: PhysicalObjectId | None,
        *, crt_fd: int | None = None, expected_raw_h: int | None = None,
        preclose: bool = False, delete_on_drain: bool = False,
    ) -> None:
        if handle <= 0 or (expected_cid is None and not preclose):
            return
        try:
            if not win_handle_is_valid(handle) or (
                crt_fd is not None
                and (win_get_osfhandle(crt_fd) != handle or (expected_raw_h is not None and handle != expected_raw_h))
            ):
                return
        except (OSError, ValueError, BrainError):
            return
        if expected_cid is not None:
            try:
                obs_cid = win_physical_id_from_handle(handle, child_path)
            except (OSError, BrainError):
                obs_cid = None
            if obs_cid is not None and obs_cid != expected_cid:
                return
        if _ORPHAN_HANDLE_SINKS:
            _ORPHAN_HANDLE_SINKS[-1](handle, child_path, expected_cid, crt_fd, preclose, delete_on_drain)
        else:
            _FALLBACK_ORPHAN_HANDLES.append((handle, child_path, expected_cid, crt_fd, preclose, delete_on_drain))
        if (eff_leak := get_exclusive_create_hooks()[2]) is not None:
            eff_leak(handle, child_path, expected_cid)

    def _rollback_pre_crt_handle(
        child_h: int, child_path: Path, cid: PhysicalObjectId | None,
    ) -> tuple[bool, bool]:
        marked = close_entered = closed_ok = False
        try:
            with contextlib.suppress(OSError, BrainError):
                marked = bool(win_mark_delete_on_close(child_h))
            if cid is not None and marked:
                close_entered = True
                closed_ok = _close_win_handle_safe(child_h)
        finally:
            if cid is None or (not marked and not close_entered):
                _retain_orphan_win32_handle(child_h, child_path, cid, preclose=True, delete_on_drain=not marked)
        return marked, closed_ok

    def win_create_exclusive_regular_file(
        dir_handle: int, child_path: Path, name: str, payload: bytes, *,
        on_created_id: Callable[[PhysicalObjectId], None] | None = None,
        on_deleted_id: Callable[[], None] | None = None,
    ) -> PhysicalObjectId:
        """Create and fsync a brand-new regular child file under ``dir_handle``."""
        hk_created, hk_deleted, _ = get_exclusive_create_hooks()
        eff_created, eff_deleted = on_created_id or hk_created, on_deleted_id or hk_deleted
        status, child_h = nt_open_relative(
            dir_handle, name, desired_access=NT_TEMP_RW_ACCESS, create_disposition=NT_FILE_CREATE,
            create_options=NT_OPEN_NOFOLLOW_REG_OPTS, file_attributes=FILE_ATTRIBUTE_NORMAL, share_access=0,
        )
        if status != 0 or not child_h:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        cid: PhysicalObjectId | None = None
        created_reported = False
        try:
            cid = win_physical_id_or_raise(child_h, child_path)
            if cid.is_link or cid.is_dir:
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
            if eff_created is not None:
                created_reported = True
                eff_created(cid)
        except BaseException as exc:
            if cid is None:
                with contextlib.suppress(OSError, BrainError):
                    cid = win_physical_id_from_handle(child_h, child_path)
            marked, closed_ok = _rollback_pre_crt_handle(child_h, child_path, cid)
            if cid is not None:
                if marked and closed_ok and created_reported and eff_deleted is not None:
                    eff_deleted()
                elif not created_reported and eff_created is not None and not (marked and closed_ok):
                    eff_created(cid)
            if isinstance(exc, OSError):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
            raise
        try:
            fd = win_open_osfhandle(child_h, os.O_RDWR | os.O_BINARY)
        except BaseException as exc:
            marked, closed_ok = _rollback_pre_crt_handle(child_h, child_path, cid)
            if marked and closed_ok and eff_deleted is not None:
                eff_deleted()
            if isinstance(exc, (OSError, BrainError)):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
            raise
        fd_closed = close_attempted = False
        try:
            view, written = memoryview(payload), 0
            while written < len(view):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError("short os.write")
                written += n
            os.fsync(fd)
            close_attempted = True
            os.close(fd)
            fd_closed = True
        except BaseException as exc:
            cur_h, cur_mismatch, marked = -1, False, False
            if not fd_closed and not close_attempted:
                with contextlib.suppress(OSError, ValueError):
                    cur_h = win_get_osfhandle(fd)
                try:
                    if cur_h > 0 and win_handle_is_valid(cur_h):
                        obs_cid: PhysicalObjectId | None = None
                        with contextlib.suppress(OSError, BrainError):
                            obs_cid = win_physical_id_from_handle(cur_h, child_path)
                        cur_mismatch = obs_cid is not None and obs_cid != cid
                        if cur_h == child_h and not cur_mismatch:
                            with contextlib.suppress(OSError, BrainError):
                                marked = bool(win_mark_delete_on_close(cur_h))
                    if not cur_mismatch and marked and not close_attempted:
                        try:
                            close_attempted = True
                            os.close(fd)
                            fd_closed = True
                        except OSError:
                            fd_closed = False
                finally:
                    if not fd_closed and not close_attempted:
                        still_h = -1
                        with contextlib.suppress(OSError, ValueError):
                            still_h = win_get_osfhandle(fd)
                        if still_h > 0:
                            _retain_orphan_win32_handle(
                                still_h, child_path, cid, crt_fd=fd, expected_raw_h=child_h,
                                preclose=True, delete_on_drain=not (not cur_mismatch and marked),
                            )
                    elif fd_closed and marked and cur_h > 0 and eff_deleted is not None:
                        if not win_handle_is_valid(cur_h):
                            eff_deleted()
            if isinstance(exc, OSError):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
            raise
        return cid

    def win_open_readonly_no_write_in_dir(dir_handle: int, child_path: Path, name: str) -> tuple[int, PhysicalObjectId]:
        """Open ``name`` inside pinned ``dir_handle`` blocking external writers while permitting POSIX replace."""
        status, child_h = nt_open_relative(
            dir_handle, name, desired_access=NT_READ_ATTR_ACCESS, create_disposition=NT_FILE_OPEN,
            create_options=NT_OPEN_NOFOLLOW_REG_OPTS, share_access=FILE_SHARE_READ_DELETE,
        )
        if status != 0 or not child_h:
            raise OSError(f"cannot open pinned backup handle for {name}: 0x{status:08x}")
        try:
            cid = win_physical_id_or_raise(child_h, child_path)
            if cid.is_link or cid.is_dir or win_stat_physical_id(child_path) != cid:
                raise OSError(f"unsafe backup handle identity for {name}")
            return child_h, cid
        except BaseException:
            win_close_handle(child_h)
            raise

    def win_create_exclusive_subdir_handle(
        dir_handle: int, child_path: Path, name: str,
    ) -> tuple[int, PhysicalObjectId]:
        """Atomically create an exclusive non-symlink subdir under ``dir_handle`` and keep its handle open."""
        status, raw_h = nt_open_relative(
            dir_handle, name, desired_access=_DIR_OPEN_ACCESS, create_disposition=NT_FILE_CREATE,
            create_options=NT_OPEN_NOFOLLOW_OPTS | _NT_FILE_DIRECTORY_FILE,
            file_attributes=_FILE_ATTRIBUTE_DIRECTORY, share_access=FILE_SHARE_ALL,
        )
        if status != 0 or not raw_h:
            raise BrainError(ErrorCode.INVALID_INPUT, f"cannot create exclusive subdir {name}: 0x{status:08x}")
        try:
            phys = win_physical_id_or_raise(raw_h, child_path)
            if phys.is_link or not phys.is_dir or not phys.volume_id or not phys.object_id:
                raise BrainError(ErrorCode.INVALID_INPUT, f"invalid exclusive subdir identity for {name}")
            return raw_h, phys
        except BaseException:
            win_close_handle(raw_h)
            raise

    def win_create_exclusive_subdir(dir_handle: int, child_path: Path, name: str) -> PhysicalObjectId:
        """Atomically create an exclusive non-symlink subdirectory under ``dir_handle`` and return its ID."""
        raw_h, phys = win_create_exclusive_subdir_handle(dir_handle, child_path, name)
        win_close_handle(raw_h)
        return phys
    def win_delete_verified_regular_children(
        dir_handle: int, resolved_dir: Path,
        expected_children: tuple[tuple[str, PhysicalObjectId], ...], allowed_names: frozenset[str],
    ) -> Literal["deleted", "aborted_untouched", "partial_failed"]:
        """Open, identity-verify, re-enumerate, and delete allowlisted regular children atomically."""
        if not expected_children:
            return "deleted"
        opened_handles: list[int] = []
        marked_handles: list[int] = []
        def _rollback_marks() -> bool:
            all_cleared = True
            for mh in marked_handles:
                try:
                    if not win_clear_delete_on_close(mh):
                        all_cleared = False
                except (BrainError, OSError, ctypes.ArgumentError, RuntimeError, TypeError, ValueError):
                    all_cleared = False
            return all_cleared
        try:
            expected_name_set: set[str] = set()
            for name, expected_phys in expected_children:
                if name not in allowed_names:
                    return "aborted_untouched"
                expected_name_set.add(name)
                status, ch = nt_open_relative(
                    dir_handle, name, desired_access=NT_DELETE_ACCESS, create_disposition=NT_FILE_OPEN,
                    create_options=NT_OPEN_NOFOLLOW_REG_OPTS, share_access=FILE_SHARE_PIN_DIR,
                )
                if status != 0 or not ch:
                    return "aborted_untouched"
                opened_handles.append(ch)
                cid = win_physical_id_or_raise(ch, resolved_dir / name)
                if cid.is_link or cid.is_dir or cid != expected_phys:
                    return "aborted_untouched"
            try:
                with os.scandir(resolved_dir) as it:
                    current_names = {entry.name for entry in it}
            except OSError:
                return "aborted_untouched"
            if current_names != expected_name_set:
                return "aborted_untouched"
            for ch in opened_handles:
                if not win_mark_delete_on_close(ch):
                    all_cleared = _rollback_marks()
                    return "aborted_untouched" if (not marked_handles or all_cleared) else "partial_failed"
                marked_handles.append(ch)
            return "deleted"
        except (BrainError, OSError):
            all_cleared = _rollback_marks()
            return "aborted_untouched" if (not marked_handles or all_cleared) else "partial_failed"
        finally:
            for ch in opened_handles:
                win_close_handle(ch)
else:
    USE_WIN32_HANDLES, NT_FILE_OPEN, NT_FILE_CREATE, NT_FILE_OPEN_IF = False, 1, 2, 3
    FILE_SHARE_ALL, FILE_SHARE_PIN_DIR, FILE_SHARE_READ_ONLY, FILE_SHARE_READ_DELETE = 0x7, 0x3, 0x1, 0x5
    NT_STATUS_NO_SUCH: frozenset[int] = frozenset()
    NT_DELETE_ACCESS = NT_ATTR_ACCESS = NT_READ_ATTR_ACCESS = NT_TEMP_RW_ACCESS = 0
    NT_OPEN_NOFOLLOW_OPTS = NT_OPEN_NOFOLLOW_REG_OPTS = NT_TEMP_OPTS = FILE_ATTRIBUTE_NORMAL = 0

    def nt_open_relative(dir_handle: int, name: str, **kw: Any) -> tuple[int, int]:
        raise RuntimeError("win32 only")
    def win_open_pinned_dir_handle(resolved: Path, *, allow_owner_delete: bool = False) -> int:
        raise RuntimeError("win32 only")
    def win_open_shared_dir_handle(resolved: Path) -> int:
        return 0
    def win_stat_physical_id(target: Path) -> PhysicalObjectId | None:
        return stat_physical_identity(target)
    def win_mark_delete_on_close(handle: int) -> bool:
        return False
    def win_clear_delete_on_close(handle: int) -> bool:
        return False
    def win_close_handle(handle: int) -> None:
        return None
    def win_handle_is_valid(handle: int) -> bool:
        return False
    def win_open_osfhandle(handle: int, flags: int) -> int:
        raise RuntimeError("win32 only")
    def win_get_osfhandle(fd: int) -> int:
        raise RuntimeError("win32 only")
    def win_physical_id_or_raise(handle: int, path: Path) -> PhysicalObjectId:
        phys = stat_physical_identity(path)
        if phys is None:
            raise BrainError(ErrorCode.INVALID_INPUT, f"cannot stat physical identity for {path}")
        return phys
    def win_open_pinned_readonly_file(resolved: Path) -> int:
        raise RuntimeError("win32 only")
    def win_read_handle_bytes(handle: int, *, max_bytes: int | None = None) -> bytes:
        raise RuntimeError("win32 only")
    def win_create_exclusive_regular_file(
        dir_handle: int, child_path: Path, name: str, payload: bytes, *,
        on_created_id: Callable[[PhysicalObjectId], None] | None = None,
        on_deleted_id: Callable[[], None] | None = None,
    ) -> PhysicalObjectId:
        raise RuntimeError("win32 only")
    def win_open_readonly_no_write_in_dir(dir_handle: int, child_path: Path, name: str) -> tuple[int, PhysicalObjectId]:
        raise RuntimeError("win32 only")
    def win_create_exclusive_subdir_handle(dir_h: int, cp: Path, name: str) -> tuple[int, PhysicalObjectId]:
        raise BrainError(ErrorCode.INVALID_INPUT, "win32 only")
    def win_create_exclusive_subdir(dir_h: int, cp: Path, name: str) -> PhysicalObjectId:
        raise BrainError(ErrorCode.INVALID_INPUT, "win32 only")
    def win_delete_verified_regular_children(
        dh: int, rd: Path, ec: tuple[tuple[str, PhysicalObjectId], ...], al: frozenset[str],
    ) -> Literal["deleted", "aborted_untouched", "partial_failed"]:
        return "aborted_untouched"
    def win_handle_matches_dir_child(child_h: int, dir_h: int, child_name: str) -> bool:
        return False
def verify_posix_dir_fd(posix_fd: int, initial_stat: os.stat_result) -> bool:
    """Verify POSIX directory fd matches ``initial_stat`` (True on Win32 simulated-fd runs)."""
    if sys.platform == "win32":
        return True
    try:
        fst = os.fstat(posix_fd)
    except OSError:
        return False
    return (fst.st_dev, fst.st_ino) == (initial_stat.st_dev, initial_stat.st_ino)
__all__ = [
    "FILE_ATTRIBUTE_NORMAL", "FILE_SHARE_ALL", "FILE_SHARE_PIN_DIR", "FILE_SHARE_READ_DELETE",
    "FILE_SHARE_READ_ONLY", "NT_ATTR_ACCESS", "NT_DELETE_ACCESS", "NT_FILE_CREATE", "NT_FILE_OPEN",
    "NT_FILE_OPEN_IF", "NT_OPEN_NOFOLLOW_OPTS", "NT_OPEN_NOFOLLOW_REG_OPTS", "NT_READ_ATTR_ACCESS",
    "NT_STATUS_NO_SUCH", "NT_TEMP_OPTS", "NT_TEMP_RW_ACCESS", "USE_WIN32_HANDLES",
    "get_exclusive_create_hooks", "nt_open_relative", "register_win32_orphan_handle_sink",
    "win_clear_delete_on_close", "win_close_handle", "win_create_exclusive_regular_file",
    "win_create_exclusive_subdir", "win_create_exclusive_subdir_handle", "win_delete_verified_regular_children",
    "win_exclusive_create_hooks", "win_get_osfhandle", "win_handle_is_valid", "win_mark_delete_on_close",
    "win_open_osfhandle", "win_open_pinned_dir_handle", "win_open_shared_dir_handle", "win_open_pinned_readonly_file",
    "win_open_readonly_no_write_in_dir", "win_physical_id_or_raise", "win_read_handle_bytes",
    "win_stat_physical_id", "verify_posix_dir_fd", "win_handle_matches_dir_child",
]
