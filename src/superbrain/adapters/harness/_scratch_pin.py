"""Handle-pinned non-symlink scratch directory operations for O9 subprocess isolation (SP4-0)."""

from __future__ import annotations

import os
import secrets
import stat
import sys
from pathlib import Path
from typing import IO, Literal

from superbrain.adapters.os.physical_fs import stat_physical_identity, win_physical_id_from_handle
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_INVALID_SCRATCH_MSG = "scratch_dir must be an existing non-symlink directory"


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if ``path`` itself is a POSIX symlink or Windows symlink/junction reparse point."""
    if path.is_symlink():
        return True
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return isinstance(attrs, int) and bool(reparse_flag and (attrs & reparse_flag))


def is_valid_non_symlink_dir(path: Path) -> bool:
    """Return True iff ``path`` is an existing absolute directory with no symlink/junction components."""
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        return False
    for ancestor in (path, *path.parents):
        if str(ancestor) == ancestor.anchor:
            continue
        if is_reparse_or_symlink(ancestor):
            return False
    return path.is_dir()


def _has_valid_object_id(phys: PhysicalObjectId) -> bool:
    prefix, sep, suffix = phys.object_id.partition(":")
    if not sep or not suffix:
        return False
    if prefix in {"winid", "winidx"}:
        return all(c in "0123456789abcdefABCDEF" for c in suffix) and int(suffix, 16) > 0
    if prefix == "ino":
        return suffix.isdigit() and int(suffix) > 0
    return True


def _valid_lstat_dir(path: Path) -> os.stat_result | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return None
    if not isinstance(st.st_ino, int) or st.st_ino <= 0:
        return None
    return st


def _validate_single_child_name(name: str) -> bool:
    return bool(name) and name not in {".", ".."} and "/" not in name and "\\" not in name and "\x00" not in name


if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _USE_WIN32_HANDLES = True

    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _NTDLL = ctypes.WinDLL("ntdll")
    _INVALID_HANDLE = ctypes.c_void_p(-1).value
    _OPEN_EXISTING = 3
    _DIR_OPEN_ACCESS = 0x0001 | 0x0080 | 0x00100000  # FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES | SYNCHRONIZE
    _FILE_SHARE_ALL = 0x1 | 0x2 | 0x4
    _FILE_FLAGS_NOFOLLOW_DIR = 0x02000000 | 0x00200000  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    _NT_OBJ_CASE_INSENSITIVE = 0x00000040
    _NT_FILE_OPEN = 1
    _NT_FILE_CREATE = 2
    _NT_STATUS_NO_SUCH = frozenset({0xC0000034, 0xC000003A})
    _NT_DELETE_ACCESS = 0x00010000 | 0x0080 | 0x00100000
    _NT_ATTR_ACCESS = 0x0080 | 0x00100000
    _NT_TEMP_RW_ACCESS = 0x80000000 | 0x40000000 | 0x00010000 | 0x00100000
    _NT_OPEN_NOFOLLOW_OPTS = 0x00200000 | 0x00000020  # OPEN_REPARSE_POINT | SYNCHRONOUS_IO_NONALERT
    _NT_TEMP_OPTS = _NT_OPEN_NOFOLLOW_OPTS | 0x00000040 | 0x00001000  # + NON_DIRECTORY_FILE | DELETE_ON_CLOSE
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _FILE_DISPOSITION_INFO = 4

    class _UnicodeString(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", wintypes.LPWSTR)]

    class _ObjectAttributes(ctypes.Structure):
        _fields_ = [
            ("Length", wintypes.ULONG),
            ("RootDirectory", wintypes.HANDLE),
            ("ObjectName", ctypes.POINTER(_UnicodeString)),
            ("Attributes", wintypes.ULONG),
            ("SecurityDescriptor", ctypes.c_void_p),
            ("SecurityQualityOfService", ctypes.c_void_p),
        ]

    class _IoStatusBlock(ctypes.Structure):
        _fields_ = [("Status", ctypes.c_long), ("Information", ctypes.c_size_t)]

    class _FileDispositionInfo(ctypes.Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]

    _CREATE_FILE_W = _K32.CreateFileW
    _CREATE_FILE_W.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CREATE_FILE_W.restype = wintypes.HANDLE
    _SET_FILE_INFO = _K32.SetFileInformationByHandle
    _SET_FILE_INFO.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _SET_FILE_INFO.restype = wintypes.BOOL
    _CLOSE_HANDLE = _K32.CloseHandle
    _CLOSE_HANDLE.argtypes = [wintypes.HANDLE]
    _CLOSE_HANDLE.restype = wintypes.BOOL
    _NT_CREATE_FILE = _NTDLL.NtCreateFile
    _NT_CREATE_FILE.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.ULONG,
        ctypes.POINTER(_ObjectAttributes),
        ctypes.POINTER(_IoStatusBlock),
        ctypes.c_void_p,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        wintypes.ULONG,
        ctypes.c_void_p,
        wintypes.ULONG,
    ]
    _NT_CREATE_FILE.restype = ctypes.c_long

    def _nt_open_relative(
        dir_handle: int,
        name: str,
        *,
        desired_access: int,
        create_disposition: int,
        create_options: int,
        file_attributes: int = 0,
    ) -> tuple[int, int]:
        name_buf = ctypes.create_unicode_buffer(name)
        utf16_len = len(name.encode("utf-16-le"))
        us = _UnicodeString(utf16_len, utf16_len, ctypes.cast(name_buf, wintypes.LPWSTR))
        oa = _ObjectAttributes(
            ctypes.sizeof(_ObjectAttributes),
            wintypes.HANDLE(dir_handle),
            ctypes.pointer(us),
            _NT_OBJ_CASE_INSENSITIVE,
            None,
            None,
        )
        iosb = _IoStatusBlock()
        out_handle = wintypes.HANDLE()
        status = int(
            _NT_CREATE_FILE(
                ctypes.byref(out_handle),
                desired_access,
                ctypes.byref(oa),
                ctypes.byref(iosb),
                None,
                file_attributes,
                _FILE_SHARE_ALL,
                create_disposition,
                create_options,
                None,
                0,
            )
        ) & 0xFFFFFFFF
        raw = int(out_handle.value or 0) if status == 0 else 0
        return status, raw

    def _win_stat_physical_id(target: Path) -> PhysicalObjectId | None:
        raw_h = _CREATE_FILE_W(
            str(target),
            0,
            _FILE_SHARE_ALL,
            None,
            _OPEN_EXISTING,
            _FILE_FLAGS_NOFOLLOW_DIR,
            None,
        )
        if raw_h == _INVALID_HANDLE or not raw_h:
            return None
        try:
            return win_physical_id_from_handle(int(raw_h), target)
        finally:
            _CLOSE_HANDLE(wintypes.HANDLE(raw_h))
else:
    _USE_WIN32_HANDLES = False

    def _win_stat_physical_id(target: Path) -> PhysicalObjectId | None:
        return stat_physical_identity(target)


class PinnedScratchDir:
    """Open handle-pinned non-symlink scratch directory preventing TOCTOU path rebinding."""

    def __init__(
        self,
        *,
        resolved_path: Path,
        physical_id: PhysicalObjectId,
        initial_stat: os.stat_result,
        win_handle: int | None,
        posix_fd: int | None,
    ) -> None:
        self.resolved_path = resolved_path
        self.physical_id = physical_id
        self.initial_stat = initial_stat
        self._win_handle = win_handle
        self._posix_fd = posix_fd

    def __enter__(self) -> PinnedScratchDir:
        return self

    def __exit__(self, *exc: object) -> None:
        del exc
        self.close()

    def close(self) -> None:
        if self._win_handle is not None:
            handle = self._win_handle
            self._win_handle = None
            _CLOSE_HANDLE(wintypes.HANDLE(handle))
        elif self._posix_fd is not None:
            fd = self._posix_fd
            self._posix_fd = None
            os.close(fd)

    def verify_path_matches(self, target_path: Path) -> bool:
        if not is_valid_non_symlink_dir(target_path) or not is_valid_non_symlink_dir(self.resolved_path):
            return False
        try:
            if target_path.resolve(strict=True) != self.resolved_path:
                return False
        except OSError:
            return False
        st_target = _valid_lstat_dir(target_path)
        st_res = _valid_lstat_dir(self.resolved_path)
        if st_target is None or st_res is None:
            return False
        expected_key = (self.initial_stat.st_dev, self.initial_stat.st_ino)
        if (st_target.st_dev, st_target.st_ino) != expected_key or (st_res.st_dev, st_res.st_ino) != expected_key:
            return False
        try:
            if _USE_WIN32_HANDLES:
                phys_target = _win_stat_physical_id(target_path)
                phys_res = _win_stat_physical_id(self.resolved_path)
            else:
                phys_target = stat_physical_identity(target_path)
                phys_res = stat_physical_identity(self.resolved_path)
        except (BrainError, OSError):
            return False
        return phys_target == self.physical_id and phys_res == self.physical_id

    def delete_regular_child(self, name: str) -> bool:
        if not _validate_single_child_name(name):
            return False
        if _USE_WIN32_HANDLES:
            if self._win_handle is None:
                return False
            status, child_h = _nt_open_relative(
                self._win_handle,
                name,
                desired_access=_NT_DELETE_ACCESS,
                create_disposition=_NT_FILE_OPEN,
                create_options=_NT_OPEN_NOFOLLOW_OPTS,
            )
            if status in _NT_STATUS_NO_SUCH:
                return True
            if status != 0 or not child_h:
                return False
            try:
                cid = win_physical_id_from_handle(child_h, self.resolved_path / name)
                if cid.is_link or cid.is_dir:
                    return False
                disp = _FileDispositionInfo(1)
                return bool(
                    _SET_FILE_INFO(
                        wintypes.HANDLE(child_h),
                        _FILE_DISPOSITION_INFO,
                        ctypes.byref(disp),
                        ctypes.sizeof(disp),
                    )
                )
            except (BrainError, OSError):
                return False
            finally:
                _CLOSE_HANDLE(wintypes.HANDLE(child_h))
        if self._posix_fd is None:
            return False
        try:
            st = os.stat(name, dir_fd=self._posix_fd, follow_symlinks=False)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode) or stat.S_ISDIR(st.st_mode):
            return False
        try:
            os.unlink(name, dir_fd=self._posix_fd)
            return True
        except OSError:
            return False

    def inspect_regular_child(self, name: str, child_path: Path) -> Literal["missing", "valid", "unsafe"]:
        if (
            not _validate_single_child_name(name)
            or not self.verify_path_matches(child_path.parent)
            or is_reparse_or_symlink(child_path)
        ):
            return "unsafe"
        if _USE_WIN32_HANDLES:
            if self._win_handle is None:
                return "unsafe"
            status, child_h = _nt_open_relative(
                self._win_handle,
                name,
                desired_access=_NT_ATTR_ACCESS,
                create_disposition=_NT_FILE_OPEN,
                create_options=_NT_OPEN_NOFOLLOW_OPTS,
            )
            if status in _NT_STATUS_NO_SUCH:
                return "missing"
            if status != 0 or not child_h:
                return "unsafe"
            try:
                cid = win_physical_id_from_handle(child_h, child_path)
                if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
                    return "unsafe"
                if (
                    stat_physical_identity(child_path) != cid
                    or child_path.resolve(strict=True) != self.resolved_path / name
                ):
                    return "unsafe"
                return "valid"
            except (BrainError, OSError):
                return "unsafe"
            finally:
                _CLOSE_HANDLE(wintypes.HANDLE(child_h))
        if self._posix_fd is None:
            return "unsafe"
        try:
            st_rel = os.stat(name, dir_fd=self._posix_fd, follow_symlinks=False)
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "unsafe"
        if stat.S_ISLNK(st_rel.st_mode) or not stat.S_ISREG(st_rel.st_mode) or st_rel.st_ino <= 0:
            return "unsafe"
        try:
            st_path = child_path.lstat()
            resolved = child_path.resolve(strict=True)
        except OSError:
            return "unsafe"
        if (st_path.st_dev, st_path.st_ino) != (st_rel.st_dev, st_rel.st_ino) or resolved != self.resolved_path / name:
            return "unsafe"
        return "valid"

    def create_delete_on_close_binary_file(self) -> IO[bytes]:
        name = f".sp4_stdin_{secrets.token_hex(8)}.tmp"
        if _USE_WIN32_HANDLES:
            if self._win_handle is None:
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            status, raw_h = _nt_open_relative(
                self._win_handle,
                name,
                desired_access=_NT_TEMP_RW_ACCESS,
                create_disposition=_NT_FILE_CREATE,
                create_options=_NT_TEMP_OPTS,
                file_attributes=_FILE_ATTRIBUTE_NORMAL,
            )
            if status != 0 or not raw_h:
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            try:
                fd = msvcrt.open_osfhandle(raw_h, os.O_RDWR | os.O_BINARY)
            except OSError as exc:
                _CLOSE_HANDLE(wintypes.HANDLE(raw_h))
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
            try:
                return os.fdopen(fd, "w+b")
            except OSError as exc:
                os.close(fd)
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
        if self._posix_fd is None:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(name, flags, 0o600, dir_fd=self._posix_fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
        try:
            os.unlink(name, dir_fd=self._posix_fd)
            return os.fdopen(fd, "w+b")
        except OSError as exc:
            os.close(fd)
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc


def open_pinned_scratch_dir(path: Path) -> PinnedScratchDir:
    """Validate and open a handle-pinned non-symlink ``PinnedScratchDir`` for ``path``."""
    if not isinstance(path, Path) or not is_valid_non_symlink_dir(path):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
    if not is_valid_non_symlink_dir(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
    initial_stat = _valid_lstat_dir(resolved)
    target_stat = _valid_lstat_dir(path)
    if (
        initial_stat is None
        or target_stat is None
        or (target_stat.st_dev, target_stat.st_ino) != (initial_stat.st_dev, initial_stat.st_ino)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)

    win_handle: int | None = None
    posix_fd: int | None = None
    if _USE_WIN32_HANDLES:
        raw_h = _CREATE_FILE_W(
            str(resolved),
            _DIR_OPEN_ACCESS,
            _FILE_SHARE_ALL,
            None,
            _OPEN_EXISTING,
            _FILE_FLAGS_NOFOLLOW_DIR,
            None,
        )
        if raw_h == _INVALID_HANDLE or not raw_h:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        win_handle = int(raw_h)
        try:
            phys = win_physical_id_from_handle(win_handle, resolved)
            if phys.is_link or not phys.is_dir or not _has_valid_object_id(phys):
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            pin = PinnedScratchDir(
                resolved_path=resolved,
                physical_id=phys,
                initial_stat=initial_stat,
                win_handle=win_handle,
                posix_fd=None,
            )
            if not pin.verify_path_matches(path):
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            return pin
        except BaseException:
            _CLOSE_HANDLE(wintypes.HANDLE(win_handle))
            raise
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        posix_fd = os.open(resolved, flags)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
    try:
        fst = os.fstat(posix_fd)
        if stat.S_ISLNK(fst.st_mode) or not stat.S_ISDIR(fst.st_mode) or fst.st_ino <= 0:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        phys = PhysicalObjectId(
            volume_id=f"dev:{fst.st_dev}",
            object_id=f"ino:{fst.st_ino}",
            is_link=False,
            is_dir=True,
        )
        pin = PinnedScratchDir(
            resolved_path=resolved,
            physical_id=phys,
            initial_stat=initial_stat,
            win_handle=None,
            posix_fd=posix_fd,
        )
        if not pin.verify_path_matches(path):
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        return pin
    except BaseException:
        os.close(posix_fd)
        raise
