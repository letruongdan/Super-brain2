"""Win32 directory DACL freeze/restore helpers to prevent concurrent child creation during 2PC."""

from __future__ import annotations

import struct
import sys
from collections.abc import Callable
from typing import Any, cast

if sys.platform == "win32":
    import ntsecuritycon
    import pywintypes
    import win32security

    _DIR_FREEZE_MASK = ntsecuritycon.FILE_ADD_FILE | ntsecuritycon.FILE_ADD_SUBDIRECTORY
    _DACL_CTRL_MASK = win32security.SE_DACL_PROTECTED | win32security.SE_DACL_AUTO_INHERITED
    _MAKE_SID = cast(Callable[[Any, list[int]], Any], vars(win32security)["SID"])
    _FREEZE_TAG_SID = _MAKE_SID(ntsecuritycon.SECURITY_NULL_SID_AUTHORITY, [0, 0x534232, 0x4F39, 0x46525A])
    _RAW_SET_KERNEL_SECURITY = cast(Callable[..., None], vars(win32security)["SetKernelObjectSecurity"])
    _RAW_SET_SECURITY_INFO = cast(Callable[..., None], vars(win32security)["SetSecurityInfo"])

    def _set_dir_dacl_security(
        handle: int,
        object_type: int,
        security_info: int,
        owner: Any,
        group: Any,
        dacl: Any,
        sacl: Any,
        *,
        sd: Any = None,
    ) -> None:
        if sd is not None:
            _RAW_SET_KERNEL_SECURITY(handle, security_info, sd)
            return
        _RAW_SET_SECURITY_INFO(handle, object_type, security_info, owner, group, dacl, sacl)

    _SET_SECURITY_INFO: Callable[..., None] = _set_dir_dacl_security

    def _unpack_standard_ace(raw_ace: Any) -> tuple[int, int, int, Any] | None:
        if not isinstance(raw_ace, tuple) or len(raw_ace) != 3:
            return None
        header = raw_ace[0]
        if not isinstance(header, tuple) or len(header) != 2:
            return None
        ace_type = int(header[0])
        if ace_type not in (win32security.ACCESS_ALLOWED_ACE_TYPE, win32security.ACCESS_DENIED_ACE_TYPE):
            return None
        return ace_type, int(header[1]), int(raw_ace[1]), raw_ace[2]

    def _is_freeze_sentinel_pair(
        ace0: tuple[int, int, int, Any],
        ace1: tuple[int, int, int, Any],
        everyone: Any,
        tag_sid: Any,
    ) -> bool:
        return bool(
            ace0[0] == win32security.ACCESS_DENIED_ACE_TYPE
            and ace0[1] == 0
            and ace0[2] == _DIR_FREEZE_MASK
            and ace0[3] == everyone
            and ace1[0] == win32security.ACCESS_DENIED_ACE_TYPE
            and ace1[1] == 0
            and ace1[2] == _DIR_FREEZE_MASK
            and ace1[3] == tag_sid
        )

    def _collect_dacl_aces(
        orig_dacl: Any,
        *,
        start_index: int,
        tag_sid: Any,
        reject_sentinel: bool,
    ) -> list[tuple[int, int, int, Any]] | None:
        aces: list[tuple[int, int, int, Any]] = []
        for idx in range(start_index, orig_dacl.GetAceCount()):
            unpacked = _unpack_standard_ace(orig_dacl.GetAce(idx))
            if unpacked is None:
                return None
            if reject_sentinel and unpacked[3] == tag_sid:
                return None
            aces.append(unpacked)
        return aces

    def _build_dacl_sd(aces: list[tuple[int, int, int, Any]], ctrl: int) -> Any | None:
        if len(aces) > 0xFFFF:
            return None
        chunks: list[bytes] = []
        total_ace_bytes = 0
        for ace_type, ace_flags, mask, sid in aces:
            sid_bytes = bytes(sid)
            pad = (-len(sid_bytes)) & 3
            ace_size = 8 + len(sid_bytes) + pad
            if ace_size > 0xFFFF or 8 + total_ace_bytes + ace_size > 0xFFFF:
                return None
            total_ace_bytes += ace_size
            chunks.append(
                struct.pack("<BBHI", ace_type, ace_flags, ace_size, mask & 0xFFFFFFFF)
                + sid_bytes
                + (b"\x00" * pad)
            )
        aces_blob = b"".join(chunks)
        acl_size = 8 + len(aces_blob)
        if acl_size > 0xFFFF:
            return None
        acl_blob = struct.pack("<BBHHH", win32security.ACL_REVISION, 0, acl_size, len(aces), 0) + aces_blob
        sd_ctrl = win32security.SE_SELF_RELATIVE | win32security.SE_DACL_PRESENT | (int(ctrl) & _DACL_CTRL_MASK)
        sd_blob = struct.pack("<BBHIIII", 1, 0, sd_ctrl, 0, 0, 0, 20) + acl_blob
        return cast(Any, win32security.SECURITY_DESCRIPTOR)(sd_blob)

    def win_freeze_dir_membership(
        dir_handle: int,
        *,
        on_captured: Callable[[tuple[Any, int]], None] | None = None,
    ) -> tuple[Any, int] | None:
        """Deny child file/subdir creation on ``dir_handle`` while open; capture original SD before apply."""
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
            everyone = win32security.CreateWellKnownSid(win32security.WinWorldSid)
            if orig_dacl.GetAceCount() >= 2:
                ace0 = _unpack_standard_ace(orig_dacl.GetAce(0))
                ace1 = _unpack_standard_ace(orig_dacl.GetAce(1))
                if ace0 is not None and ace1 is not None and _is_freeze_sentinel_pair(
                    ace0, ace1, everyone, _FREEZE_TAG_SID
                ):
                    return None
            orig_aces = _collect_dacl_aces(
                orig_dacl, start_index=0, tag_sid=_FREEZE_TAG_SID, reject_sentinel=True
            )
            if orig_aces is None:
                return None
            freeze_aces: list[tuple[int, int, int, Any]] = [
                (win32security.ACCESS_DENIED_ACE_TYPE, 0, _DIR_FREEZE_MASK, everyone),
                (win32security.ACCESS_DENIED_ACE_TYPE, 0, _DIR_FREEZE_MASK, _FREEZE_TAG_SID),
                *orig_aces,
            ]
            new_sd = _build_dacl_sd(freeze_aces, int(ctrl))
            if new_sd is None:
                return None
            new_dacl = new_sd.GetSecurityDescriptorDacl()
            saved_state: tuple[Any, int] = (sd, int(ctrl))
            if on_captured is not None:
                on_captured(saved_state)
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION,
                None,
                None,
                new_dacl,
                None,
                sd=new_sd,
            )
            return saved_state
        except (pywintypes.error, OSError, struct.error):
            return None

    def win_restore_dir_dacl(dir_handle: int, saved: tuple[Any, int]) -> bool:
        """Restore a directory DACL previously captured by ``win_freeze_dir_membership``."""
        if dir_handle <= 0:
            return False
        orig_obj, orig_flag = saved
        try:
            if hasattr(orig_obj, "GetSecurityDescriptorDacl"):
                _SET_SECURITY_INFO(
                    dir_handle,
                    win32security.SE_FILE_OBJECT,
                    win32security.DACL_SECURITY_INFORMATION,
                    None,
                    None,
                    orig_obj.GetSecurityDescriptorDacl(),
                    None,
                    sd=orig_obj,
                )
            else:
                _SET_SECURITY_INFO(
                    dir_handle,
                    win32security.SE_FILE_OBJECT,
                    win32security.DACL_SECURITY_INFORMATION | orig_flag,
                    None,
                    None,
                    orig_obj,
                    None,
                )
            return True
        except (pywintypes.error, OSError):
            return False

    def win_unfreeze_dir_dacl_if_frozen(dir_handle: int) -> bool:
        """Strip leading 2-ACE freeze sentinel pair if present on ``dir_handle``, preserving remaining ACEs."""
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
            if cur_dacl is None or cur_dacl.GetAceCount() < 2:
                return True
            everyone = win32security.CreateWellKnownSid(win32security.WinWorldSid)
            ace0 = _unpack_standard_ace(cur_dacl.GetAce(0))
            ace1 = _unpack_standard_ace(cur_dacl.GetAce(1))
            if ace0 is None or ace1 is None or not _is_freeze_sentinel_pair(
                ace0, ace1, everyone, _FREEZE_TAG_SID
            ):
                return True
            clean_aces = _collect_dacl_aces(
                cur_dacl, start_index=2, tag_sid=_FREEZE_TAG_SID, reject_sentinel=True
            )
            if clean_aces is None:
                return False
            clean_sd = _build_dacl_sd(clean_aces, int(ctrl))
            if clean_sd is None:
                return False
            clean_dacl = clean_sd.GetSecurityDescriptorDacl()
            _SET_SECURITY_INFO(
                dir_handle,
                win32security.SE_FILE_OBJECT,
                win32security.DACL_SECURITY_INFORMATION,
                None,
                None,
                clean_dacl,
                None,
                sd=clean_sd,
            )
            return True
        except (pywintypes.error, OSError, struct.error):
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
