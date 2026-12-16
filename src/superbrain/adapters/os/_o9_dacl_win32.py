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

    def _is_freeze_sentinel_ace(
        ace_type: int,
        ace_flags: int,
        mask: int,
        sid: Any,
        everyone: Any,
    ) -> bool:
        return bool(
            ace_type == win32security.ACCESS_DENIED_ACE_TYPE
            and ace_flags == 0
            and mask == _DIR_FREEZE_MASK
            and sid == everyone
        )

    def _copy_dacl_aces(
        orig_dacl: Any,
        target_dacl: Any,
        *,
        is_protected: bool,
        start_index: int,
        everyone: Any,
        reject_sentinel: bool,
    ) -> bool:
        for idx in range(start_index, orig_dacl.GetAceCount()):
            header, mask, sid = orig_dacl.GetAce(idx)
            ace_type, ace_flags = int(header[0]), int(header[1])
            if ace_type not in (win32security.ACCESS_ALLOWED_ACE_TYPE, win32security.ACCESS_DENIED_ACE_TYPE):
                return False
            if reject_sentinel and _is_freeze_sentinel_ace(ace_type, ace_flags, int(mask), sid, everyone):
                return False
            if (ace_flags & win32security.INHERITED_ACE) and not is_protected:
                continue
            clean_flags = ace_flags & ~win32security.INHERITED_ACE
            if ace_type == win32security.ACCESS_DENIED_ACE_TYPE:
                target_dacl.AddAccessDeniedAceEx(win32security.ACL_REVISION, clean_flags, mask, sid)
            else:
                target_dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION, clean_flags, mask, sid)
        return True

    def win_freeze_dir_membership(
        dir_handle: int,
        *,
        on_captured: Callable[[tuple[Any, int]], None] | None = None,
    ) -> tuple[Any, int] | None:
        """Deny child file/subdir creation on ``dir_handle`` while open; capture original DACL before apply."""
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
            is_protected = bool(ctrl & win32security.SE_DACL_PROTECTED)
            orig_flag = (
                win32security.PROTECTED_DACL_SECURITY_INFORMATION
                if is_protected
                else win32security.UNPROTECTED_DACL_SECURITY_INFORMATION
            )
            new_dacl = win32security.ACL()
            everyone = win32security.CreateWellKnownSid(win32security.WinWorldSid)
            new_dacl.AddAccessDeniedAceEx(win32security.ACL_REVISION, 0, _DIR_FREEZE_MASK, everyone)
            if not _copy_dacl_aces(
                orig_dacl, new_dacl, is_protected=is_protected, start_index=0, everyone=everyone, reject_sentinel=True
            ):
                return None
            saved_state = (orig_dacl, int(orig_flag))
            if on_captured is not None:
                on_captured(saved_state)
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION | orig_flag,
                None,
                None,
                new_dacl,
                None,
            )
            return saved_state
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

    def win_unfreeze_dir_dacl_if_frozen(dir_handle: int) -> bool:
        """Strip leading freeze sentinel ACE #0 if present on ``dir_handle``, preserving remaining ACEs."""
        if dir_handle <= 0:
            return False
        try:
            sd = win32security.GetSecurityInfo(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION,
            )
            ctrl, _ = sd.GetSecurityDescriptorControl()
            cur_dacl = sd.GetSecurityDescriptorDacl()
            if cur_dacl is None or cur_dacl.GetAceCount() == 0:
                return True
            everyone = win32security.CreateWellKnownSid(win32security.WinWorldSid)
            header0, mask0, sid0 = cur_dacl.GetAce(0)
            if not _is_freeze_sentinel_ace(int(header0[0]), int(header0[1]), int(mask0), sid0, everyone):
                return True
            is_protected = bool(ctrl & win32security.SE_DACL_PROTECTED)
            orig_flag = (
                win32security.PROTECTED_DACL_SECURITY_INFORMATION
                if is_protected
                else win32security.UNPROTECTED_DACL_SECURITY_INFORMATION
            )
            clean_dacl = win32security.ACL()
            if not _copy_dacl_aces(
                cur_dacl, clean_dacl, is_protected=is_protected, start_index=1, everyone=everyone, reject_sentinel=False
            ):
                return False
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION | orig_flag,
                None,
                None,
                clean_dacl,
                None,
            )
            return True
        except (pywintypes.error, OSError):
            return False

else:

    def win_freeze_dir_membership(
        dir_handle: int,
        *,
        on_captured: Callable[[tuple[Any, int]], None] | None = None,
    ) -> tuple[Any, int] | None:
        del dir_handle, on_captured
        return None

    def win_restore_dir_dacl(dir_handle: int, saved: tuple[Any, int]) -> bool:
        del dir_handle, saved
        return False

    def win_unfreeze_dir_dacl_if_frozen(dir_handle: int) -> bool:
        del dir_handle
        return False


__all__ = [
    "win_freeze_dir_membership",
    "win_restore_dir_dacl",
    "win_unfreeze_dir_dacl_if_frozen",
]
