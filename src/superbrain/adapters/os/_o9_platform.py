"""OS platform detection, Win32 handle wait, and platform env-key helpers for O9 harness adapters."""

from __future__ import annotations

import sys
from collections.abc import Mapping

from superbrain.core.errors import BrainError, ErrorCode

__all__ = [
    "assign_env_key_platform",
    "current_platform_name",
    "is_darwin_host",
    "is_linux_host",
    "is_win32_host",
    "lookup_platform_env_value",
    "platform_runtime_env_keys",
    "reject_win32_case_duplicate_keys",
    "win32_wait_for_handle",
]


def is_win32_host() -> bool:
    """Return True dynamically when running on Windows (``sys.platform == 'win32'``)."""
    return sys.platform == "win32"


def is_linux_host() -> bool:
    """Return True dynamically when running on Linux."""
    return sys.platform.startswith("linux")


def is_darwin_host() -> bool:
    """Return True dynamically when running on macOS."""
    return sys.platform == "darwin"


def current_platform_name() -> str:
    """Return current ``sys.platform`` dynamically for runtime OS fingerprint matching."""
    return sys.platform


def win32_wait_for_handle(handle_int: int, wait_ms: int) -> None:
    """Wait up to ``wait_ms`` milliseconds on a native Win32 handle."""
    if sys.platform != "win32" or handle_int <= 0 or wait_ms <= 0:
        return
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.WaitForSingleObject(wintypes.HANDLE(handle_int), wintypes.DWORD(wait_ms))


def lookup_platform_env_value(base_env: Mapping[str, str], key: str) -> str | None:
    """Look up an environment variable honoring Win32 case-insensitivity and duplicate failure."""
    if key in base_env and sys.platform != "win32":
        return base_env[key]
    if sys.platform == "win32":
        upper = key.upper()
        matches = [value for existing_key, value in base_env.items() if existing_key.upper() == upper]
        if len(matches) > 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
        return matches[0] if matches else None
    return base_env.get(key)


def platform_runtime_env_keys(*, win32_keys: tuple[str, ...], posix_keys: tuple[str, ...]) -> tuple[str, ...]:
    """Return allowlisted baseline runtime env keys appropriate for the host OS."""
    return win32_keys if sys.platform == "win32" else posix_keys


def reject_win32_case_duplicate_keys(env: Mapping[str, str]) -> None:
    """Reject keys differing only by ASCII case when running on Windows."""
    if sys.platform != "win32":
        return
    seen_upper: set[str] = set()
    for raw_key in env:
        if not isinstance(raw_key, str) or "\x00" in raw_key:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid review environment key")
        upper = raw_key.upper()
        if upper in seen_upper:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant review environment key")
        seen_upper.add(upper)


def assign_env_key_platform(target: dict[str, str], key: str, value: str) -> None:
    """Assign ``target[key] = value`` while removing Win32 case-variant collisions."""
    if sys.platform == "win32":
        upper = key.upper()
        for existing in [k for k in target if k.upper() == upper and k != key]:
            del target[existing]
    target[key] = value
