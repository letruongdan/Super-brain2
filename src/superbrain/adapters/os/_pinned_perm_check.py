"""Handle-pinned permission inspection helpers for directory verification (R32)."""

from __future__ import annotations

import errno
import os
import re
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_PINNED_DIR_LOCAL = threading.local()
_PINNED_FILE_LOCAL = threading.local()
_NOT_FOUND_ERRORS = (2, 3)  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
_INHERITED_ACE = re.compile(r"\([A-Z]+;(?:[A-Z]{2})*ID(?:[A-Z]{2})*;")  # SDDL: type, then two-letter flags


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


def _pinned_file_identity(path: Path) -> tuple[str, str | None] | None:
    """Return active ``(expected_id, expected_parent_id)`` pin for ``path`` on current thread, if any."""
    pins: dict[str, tuple[str, str | None]] | None = getattr(_PINNED_FILE_LOCAL, "pins", None)
    return pins.get(os.path.normcase(os.path.abspath(path))) if pins is not None else None


@contextmanager
def _pin_file_identity(
    path: Path, expected_id: str, *, expected_parent_id: str | None = None
) -> Iterator[None]:
    """Bind ``path`` to ``(expected_id, expected_parent_id)`` on the current thread across permission restore."""
    pins: dict[str, tuple[str, str | None]] | None = getattr(_PINNED_FILE_LOCAL, "pins", None)
    if pins is None:
        pins = {}
        _PINNED_FILE_LOCAL.pins = pins
    key = os.path.normcase(os.path.abspath(path))
    had_prev = key in pins
    prev = pins.get(key)
    pins[key] = (expected_id, expected_parent_id)
    try:
        yield
    finally:
        if had_prev and prev is not None:
            pins[key] = prev
        else:
            pins.pop(key, None)


def posix_pinned_restore_file_mode(
    path: Path, mode: int, expected_id: str, expected_parent_id: str | None
) -> None:
    """Open ``path`` without following links (and parent if pinned), verify identity, and apply ``os.fchmod``."""
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    nonblock = getattr(os, "O_NONBLOCK", 0)
    file_flags = os.O_RDONLY | nofollow | nonblock
    dir_fd: int | None = None
    fd: int | None = None
    try:
        if expected_parent_id is not None:
            dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | nofollow
            dir_fd = os.open(os.fspath(path.parent), dir_flags)
            p_st = os.fstat(dir_fd)
            if not stat.S_ISDIR(p_st.st_mode) or f"dev:{p_st.st_dev}:ino:{p_st.st_ino}" != expected_parent_id:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT,
                    f"target parent identity changed before mode restore: {path}",
                )
            fd = os.open(path.name, file_flags, dir_fd=dir_fd)
        else:
            fd = os.open(os.fspath(path), file_flags)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or f"dev:{st.st_dev}:ino:{st.st_ino}" != expected_id:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"target file identity changed before mode restore: {path}")
        fchmod_fn = getattr(os, "fchmod", None)
        if fchmod_fn is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"os.fchmod unavailable for {path}")
        fchmod_fn(fd, mode)
    except BrainError:
        raise
    except OSError as err:
        if err.errno in (errno.ENOENT, errno.ELOOP, errno.ENOTDIR):
            raise BrainError(
                ErrorCode.REVISION_CONFLICT, f"target disappeared or changed before mode restore: {path}"
            ) from err
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err
    finally:
        if fd is not None:
            os.close(fd)
        if dir_fd is not None:
            os.close(dir_fd)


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

    def win_pinned_restore_file_acl(
        path: Path, acl: str, expected_id: str, expected_parent_id: str | None
    ) -> None:
        """Open handle to ``path``, verify identity and parent dir, then restore its DACL.

        ``SetSecurityInfo`` replaces inherited entries by what the present folder passes on, which can be wider for
        a file moved in from elsewhere, so a DACL that lists inherited entries is written exactly as it was.
        """
        from superbrain.adapters.os.physical_fs import stat_physical_identity, win_physical_id_from_handle

        try:
            sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(acl, win32security.SDDL_REVISION_1)
            dacl = sd.GetSecurityDescriptorDacl()
            control, _ = sd.GetSecurityDescriptorControl()
            flags = win32security.DACL_SECURITY_INFORMATION | (
                win32security.PROTECTED_DACL_SECURITY_INFORMATION
                if (control & win32security.SE_DACL_PROTECTED)
                else win32security.UNPROTECTED_DACL_SECURITY_INFORMATION
            )
            exact = _INHERITED_ACE.search(acl) is not None  # read as text: pywin32 cannot list conditional entries
            if exact:  # keeps the "auto-inherited" mark, so later changes to the folder still reach the file
                sd.SetSecurityDescriptorControl(0x0100, 0x0100)  # SE_DACL_AUTO_INHERIT_REQ
        except (pywintypes.error, OSError) as err:
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restore {path}: {err}") from err
        access = (
            ntsecuritycon.FILE_READ_DATA
            | win32con.READ_CONTROL
            | win32con.WRITE_DAC
            | ntsecuritycon.FILE_READ_ATTRIBUTES
        )
        # Omit FILE_SHARE_DELETE so neither the file link nor an ancestor dir can be moved before SetSecurityInfo.
        share = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE
        open_flags = win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
        try:
            handle = win32file.CreateFile(
                os.fspath(path), access, share, None, win32con.OPEN_EXISTING, open_flags, None
            )
        except pywintypes.error as err:
            if err.winerror in _NOT_FOUND_ERRORS:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT, f"target file vanished before ACL restore: {path}"
                ) from err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restore {path}: {err}") from err
        try:
            ident = win_physical_id_from_handle(int(handle), path)
            if ident.is_link or ident.is_dir or ident.token() != expected_id:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT, f"target file identity changed before ACL restore: {path}"
                )
            if expected_parent_id is not None:
                final_path = Path(win32file.GetFinalPathNameByHandle(int(handle), 0))
                parent_id = stat_physical_identity(final_path.parent)
                if (
                    parent_id is None
                    or parent_id.is_link
                    or not parent_id.is_dir
                    or parent_id.token() != expected_parent_id
                ):
                    raise BrainError(
                        ErrorCode.REVISION_CONFLICT, f"target parent identity changed before ACL restore: {path}"
                    )
            if exact:
                win32security.SetKernelObjectSecurity(int(handle), win32security.DACL_SECURITY_INFORMATION, sd)
                return
            win32security.SetSecurityInfo(
                int(handle),
                win32security.SE_FILE_OBJECT,
                flags,
                cast(Any, None),
                cast(Any, None),
                dacl,
                cast(Any, None),
            )
        except BrainError:
            raise
        except (pywintypes.error, OSError) as err:
            if isinstance(err, pywintypes.error) and err.winerror in _NOT_FOUND_ERRORS:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT, f"target file vanished before ACL restore: {path}"
                ) from err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restore {path}: {err}") from err
        finally:
            handle.Close()
else:

    def win_pinned_security_descriptor(path: Path, expected: PhysicalObjectId) -> Any:  # pragma: no cover
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"Win32 handle security descriptor unavailable for {path}")

    def win_pinned_restore_file_acl(  # pragma: no cover
        path: Path, acl: str, expected_id: str, expected_parent_id: str | None
    ) -> None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, f"Win32 handle ACL restore unavailable for {path}")
