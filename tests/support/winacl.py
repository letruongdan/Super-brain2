"""Windows ACL helpers for tests (pywin32 stays out of the test bodies)."""

import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest


def grant(path: Path, sid_string: str, access_mask: int, flags: int = 0) -> None:
    """Add an access-allowed ACE for ``sid_string`` to the existing DACL of ``path``."""
    assert sys.platform == "win32"
    import win32security

    sid = win32security.ConvertStringSidToSid(sid_string)
    sd = win32security.GetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION
    )
    dacl = sd.GetSecurityDescriptorDacl()
    dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION_DS, flags, access_mask, sid)
    win32security.SetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION, None, None, dacl, None
    )


def before_handle_acl_write(monkeypatch: pytest.MonkeyPatch, seen: Callable[..., None]) -> None:
    """Call ``seen`` with the arguments (the open handle first) before each DACL write through a handle."""
    assert sys.platform == "win32"
    import win32security

    def _write(real: Callable[..., None], *args: Any, **kwargs: Any) -> None:
        seen(*args, **kwargs)
        real(*args, **kwargs)

    for name in ("SetSecurityInfo", "SetKernelObjectSecurity"):
        monkeypatch.setattr(win32security, name, partial(_write, getattr(win32security, name)))


def fake_owner(monkeypatch: pytest.MonkeyPatch, path: Path, sid_string: str) -> None:
    """Make the adapter report ``sid_string`` as owner of exactly ``path``."""
    if sys.platform != "win32":
        raise AssertionError("Windows-only helper")
    from superbrain.adapters.os import permissions

    original = permissions._owner_sid
    target = path.absolute()

    def owner_sid(candidate: Path) -> str:
        if candidate.absolute() == target:
            return sid_string
        return str(original(candidate))

    monkeypatch.setattr(permissions, "_owner_sid", owner_sid)


def fake_unsupported_ace(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every DACL read raise ``NotImplementedError`` from ``GetAce``, like a callback ACE does in pywin32."""
    if sys.platform != "win32":
        raise AssertionError("Windows-only helper")
    import win32security

    from superbrain.adapters.os import permissions

    original = permissions._security_descriptor

    class _Dacl:
        def GetAceCount(self) -> int:  # noqa: N802 (mirrors the pywin32 API)
            return 1

        def GetAce(self, index: int) -> object:  # noqa: N802
            raise NotImplementedError("unsupported ACE type 9")

    class _Descriptor:
        def GetSecurityDescriptorDacl(self) -> _Dacl:  # noqa: N802
            return _Dacl()

    def descriptor(path: Path, info: int) -> object:
        if info == win32security.DACL_SECURITY_INFORMATION:
            return _Descriptor()
        return original(path, info)

    monkeypatch.setattr(permissions, "_security_descriptor", descriptor)


def security_sddl(path: Path) -> str:
    """Owner and DACL of ``path`` as an SDDL string, for "unchanged" comparisons."""
    assert sys.platform == "win32"
    import win32security

    info = win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION
    sd = win32security.GetNamedSecurityInfo(str(path), win32security.SE_FILE_OBJECT, info)
    sddl = win32security.ConvertSecurityDescriptorToStringSecurityDescriptor(sd, win32security.SDDL_REVISION_1, info)
    return str(sddl)


def like_a_second_drive(folder: Path) -> None:
    """Default permissions below ``D:\\``: every account may modify, and the owner has no right beyond that."""
    _set_dacl(folder, "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;AU)")


def set_only(path: Path, access_mask: int) -> None:
    """Every account has ``access_mask`` on ``path`` and nothing more, administrators included."""
    _set_dacl(path, f"D:P(A;;{access_mask:#x};;;AU)")


def _set_dacl(path: Path, sddl: str) -> None:
    assert sys.platform == "win32"
    import win32security

    sd = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(sddl, win32security.SDDL_REVISION_1)
    info = win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION
    win32security.SetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT, info, None, None, sd.GetSecurityDescriptorDacl(), None
    )
