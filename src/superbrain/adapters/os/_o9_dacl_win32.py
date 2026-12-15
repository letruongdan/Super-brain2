"""Win32 directory DACL freeze/restore helpers to prevent concurrent child creation during 2PC."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any, cast

if sys.platform == "win32":
    import ntsecuritycon
    import pywintypes
    import win32security

    _DIR_FREEZE_MASK = ntsecuritycon.FILE_ADD_FILE | ntsecuritycon.FILE_ADD_SUBDIRECTORY
    _SET_SECURITY_INFO = cast(Callable[..., None], vars(win32security)["SetSecurityInfo"])

    def win_freeze_dir_membership(dir_handle: int) -> tuple[Any, int] | None:
        """Deny child file/subdir creation on ``dir_handle`` while open; return original DACL state."""
        if dir_handle <= 0:
            return None
        try:
            sd = win32security.GetSecurityInfo(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION,
            )
            ctrl, _ = sd.GetSecurityDescriptorControl()
            orig_dacl = sd.GetSecurityDescriptorDacl()
            if orig_dacl is None:
                return None
            orig_flag = (
                win32security.PROTECTED_DACL_SECURITY_INFORMATION
                if (ctrl & win32security.SE_DACL_PROTECTED)
                else win32security.UNPROTECTED_DACL_SECURITY_INFORMATION
            )
            new_dacl = win32security.ACL()
            everyone = win32security.CreateWellKnownSid(win32security.WinWorldSid)
            new_dacl.AddAccessDeniedAce(win32security.ACL_REVISION, _DIR_FREEZE_MASK, everyone)
            denied_aces: list[tuple[int, Any]] = []
            allowed_aces: list[tuple[int, Any]] = []
            for idx in range(orig_dacl.GetAceCount()):
                header, mask, sid = orig_dacl.GetAce(idx)
                ace_type = header[0]
                if ace_type == win32security.ACCESS_DENIED_ACE_TYPE:
                    denied_aces.append((mask, sid))
                elif ace_type == win32security.ACCESS_ALLOWED_ACE_TYPE:
                    allowed_aces.append((mask, sid))
            for mask, sid in denied_aces:
                new_dacl.AddAccessDeniedAceEx(win32security.ACL_REVISION, 0, mask, sid)
            for mask, sid in allowed_aces:
                new_dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION, 0, mask, sid)
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
            )
            return orig_dacl, int(orig_flag)
        except (pywintypes.error, OSError):
            return None

    def win_restore_dir_dacl(dir_handle: int, saved: tuple[Any, int]) -> bool:
        """Restore a directory DACL previously captured by ``win_freeze_dir_membership``."""
        if dir_handle <= 0:
            return False
        orig_dacl, orig_flag = saved
        try:
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION | orig_flag,
                None,
                None,
                orig_dacl,
                None,
            )
            return True
        except (pywintypes.error, OSError):
            return False

else:

    def win_freeze_dir_membership(dir_handle: int) -> tuple[Any, int] | None:
        del dir_handle
        return None

    def win_restore_dir_dacl(dir_handle: int, saved: tuple[Any, int]) -> bool:
        del dir_handle, saved
        return False


__all__ = [
    "win_freeze_dir_membership",
    "win_restore_dir_dacl",
]
