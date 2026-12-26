"""Make one Windows file or directory accessible to the current user and SYSTEM only."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, cast

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

if sys.platform == "win32":
    import ntsecuritycon
    import pywintypes
    import win32con
    import win32file
    import win32security

    _SYSTEM_SID = "S-1-5-18"
    _NOT_FOUND_ERRORS = (2, 3)  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
    _SHARE_ALL = win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE
    _OPEN_FLAGS = win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000  # FILE_FLAG_OPEN_REPARSE_POINT
    _DACL_INFO = win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION
    _SID_CACHE: dict[str, tuple[Any, Any]] = {}

    def _user_and_system(user_sid: str) -> tuple[Any, Any]:
        if user_sid not in _SID_CACHE:
            _SID_CACHE[user_sid] = (
                win32security.ConvertStringSidToSid(user_sid),
                win32security.ConvertStringSidToSid(_SYSTEM_SID),
            )
        return _SID_CACHE[user_sid]

    def _owner_only_dacl(user_sid: str, inherit_flags: int) -> Any:
        dacl = win32security.ACL()
        for sid in _user_and_system(user_sid):
            dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION_DS, inherit_flags, ntsecuritycon.FILE_ALL_ACCESS, sid)
        return dacl

    def _open(path: Path, access: int) -> Any:
        return win32file.CreateFile(
            os.fspath(path), access, _SHARE_ALL, None, win32con.OPEN_EXISTING, _OPEN_FLAGS, None
        )

    def _open_to_secure(path: Path, user_sid: str) -> tuple[Any, Any]:
        """A handle that may set the DACL, and the owner to set with it (``None`` when it is the user already).

        An owner may always write the DACL, but WRITE_OWNER needs a right of its own, which the default permissions
        of a second drive do not give. So it is asked for only when the owner has to change.
        """
        access = win32con.READ_CONTROL | win32con.WRITE_DAC | ntsecuritycon.FILE_READ_ATTRIBUTES
        user = _user_and_system(user_sid)[0]
        handle = _open(path, access)
        try:
            owner = win32security.GetSecurityInfo(
                int(handle), win32security.SE_FILE_OBJECT, win32security.OWNER_SECURITY_INFORMATION
            ).GetSecurityDescriptorOwner()
            if owner == user:
                return handle, None
        except BaseException:
            handle.Close()
            raise
        handle.Close()
        return _open(path, access | win32con.WRITE_OWNER), user

    def can_secure(path: Path, user_sid: str) -> bool:
        """Whether ``secure`` would be allowed to change ``path``; nothing is changed."""
        try:
            handle, _ = _open_to_secure(path, user_sid)
        except pywintypes.error:
            return False
        handle.Close()
        return True

    def can_add_to(directory: Path, a_folder: bool) -> bool:
        """Whether a file (or a folder) may be created in ``directory``; nothing is changed."""
        try:
            handle = _open(directory, ntsecuritycon.FILE_ADD_SUBDIRECTORY if a_folder else ntsecuritycon.FILE_ADD_FILE)
        except pywintypes.error:
            return False
        handle.Close()
        return True

    def secure(path: Path, user_sid: str, inherit_flags: int) -> None:
        """Give ``path`` a protected owner-only DACL."""
        user = _user_and_system(user_sid)[0]
        try:
            sd = win32security.GetNamedSecurityInfo(
                os.fspath(path), win32security.SE_FILE_OBJECT, win32security.OWNER_SECURITY_INFORMATION
            )
            foreign = sd.GetSecurityDescriptorOwner() != user  # see _open_to_secure
            win32security.SetNamedSecurityInfo(
                os.fspath(path),
                win32security.SE_FILE_OBJECT,
                _DACL_INFO | (win32security.OWNER_SECURITY_INFORMATION if foreign else 0),
                user if foreign else None,
                None,
                _owner_only_dacl(user_sid, inherit_flags),
                None,
            )
        except pywintypes.error as err:
            cause: BaseException = err
            if err.winerror in _NOT_FOUND_ERRORS:
                cause = FileNotFoundError(str(path))
                cause.__cause__ = err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from cause

    def secure_pinned_directory(
        path: Path, user_sid: str, inherit_flags: int, expected: PhysicalObjectId
    ) -> None:
        """``secure`` through a handle, only if ``path`` is still the directory ``expected``."""
        from superbrain.adapters.os.physical_fs import win_physical_id_from_handle

        try:
            handle, new_owner = _open_to_secure(path, user_sid)
            try:
                ident = win_physical_id_from_handle(int(handle), path)
                if ident.is_link or not ident.is_dir or ident.token() != expected.token():
                    raise BrainError(ErrorCode.UNSAFE_PATH, f"directory identity changed before hardening: {path}")
                info = _DACL_INFO | (win32security.OWNER_SECURITY_INFORMATION if new_owner is not None else 0)
                win32security.SetSecurityInfo(
                    int(handle), win32security.SE_FILE_OBJECT, info, cast(Any, new_owner), cast(Any, None),
                    _owner_only_dacl(user_sid, inherit_flags), cast(Any, None),
                )
            finally:
                handle.Close()
        except pywintypes.error as err:
            if err.winerror in _NOT_FOUND_ERRORS:
                raise BrainError(ErrorCode.UNSAFE_PATH, f"directory disappeared before hardening: {path}") from err
            raise BrainError(ErrorCode.INSECURE_PERMISSIONS, f"cannot restrict {path}: {err}") from err
