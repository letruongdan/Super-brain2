"""Handle-pinned permission inspection helpers for directory verification (R32)."""

from __future__ import annotations

import errno
import os
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_PINNED_DIR_LOCAL = threading.local()
_NOT_FOUND_ERRORS = (2, 3)  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND


def _pinned_dir_identity(path: Path) -> PhysicalObjectId | None:
    """Return active pinned ``PhysicalObjectId`` for ``path`` on the current thread, if any."""
    pins: dict[str, PhysicalObjectId] | None = getattr(_PINNED_DIR_LOCAL, "pins", None)
    return pins.get(os.path.abspath(path)) if pins is not None else None


@contextmanager
def _pin_directory_identity(path: Path, expected_id: PhysicalObjectId) -> Iterator[None]:
    """Bind ``path`` to ``expected_id`` on the current thread across permission checks/hardening."""
    pins: dict[str, PhysicalObjectId] | None = getattr(_PINNED_DIR_LOCAL, "pins", None)
    if pins is None:
        pins = {}
        _PINNED_DIR_LOCAL.pins = pins
    key = os.path.abspath(path)
    had_prev = key in pins
    prev = pins.get(key)
    pins[key] = expected_id
    try:
        yield
    finally:
        if had_prev and prev is not None:
            pins[key] = prev
        else:
            pins.pop(key, None)


def posix_pinned_stat(path: Path, expected: PhysicalObjectId) -> os.stat_result:
    """Open ``path`` without following links, verify its physical ID matches ``expected``, and return ``os.fstat``."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(os.fspath(path), flags)
    except OSError as err:
        if err.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
            raise BrainError(
                ErrorCode.UNSAFE_PATH, f"directory disappeared or changed during permission check: {path}"
            ) from err
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot inspect permissions of {path}: {err}") from err
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode) or f"dev:{st.st_dev}:ino:{st.st_ino}" != expected.token():
            raise BrainError(ErrorCode.UNSAFE_PATH, f"directory identity changed during permission check: {path}")
        return st
    except BrainError:
        raise
    except OSError as err:
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot inspect permissions of {path}: {err}") from err
    finally:
        os.close(fd)


if sys.platform == "win32":
    import ntsecuritycon
    import pywintypes
    import win32con
    import win32file
    import win32security

    def win_pinned_security_descriptor(path: Path, expected: PhysicalObjectId) -> Any:
        """Open ``path`` without following reparse points, verify ``expected`` ID, and read OWNER/DACL from handle."""
        from superbrain.adapters.os.physical_fs import win_physical_id_from_handle

        access = win32con.READ_CONTROL | ntsecuritycon.FILE_READ_ATTRIBUTES
        share = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE
        flags = win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
        try:
            handle = win32file.CreateFile(os.fspath(path), access, share, None, win32con.OPEN_EXISTING, flags, None)
        except pywintypes.error as err:
            if err.winerror in _NOT_FOUND_ERRORS:
                raise BrainError(ErrorCode.UNSAFE_PATH, f"directory vanished during permission check: {path}") from err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot inspect permissions of {path}: {err}") from err
        try:
            ident = win_physical_id_from_handle(int(handle), path)
            if ident.is_link or not ident.is_dir or ident.token() != expected.token():
                raise BrainError(ErrorCode.UNSAFE_PATH, f"directory identity changed during permission check: {path}")
            return win32security.GetSecurityInfo(
                int(handle),
                win32security.SE_FILE_OBJECT,
                win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
            )
        except BrainError:
            raise
        except pywintypes.error as err:
            if err.winerror in _NOT_FOUND_ERRORS:
                raise BrainError(ErrorCode.UNSAFE_PATH, f"directory vanished during permission check: {path}") from err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot inspect permissions of {path}: {err}") from err
        finally:
            handle.Close()
else:

    def win_pinned_security_descriptor(path: Path, expected: PhysicalObjectId) -> Any:  # pragma: no cover
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"Win32 handle security descriptor unavailable for {path}")
