"""Allowlisted environment variable stripping and profile-bound override checks (SP4-0)."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

from superbrain.adapters.harness._scratch_pin import is_valid_non_symlink_dir
from superbrain.core.errors import BrainError, ErrorCode

_FORBIDDEN_ENV_PREFIXES = ("SUPERBRAIN_", "BRAIN_")
_FORBIDDEN_ENV_EXACT = frozenset({"SUPERBRAIN", "BRAIN"})
_PROFILE_BOUND_ENV_PREFIXES = (
    "ANTHROPIC_",
    "OPENAI_",
    "OPENROUTER_",
    "CLAUDE_",
    "CODEX_",
    "XDG_",
    "MCP_",
    "GIT_",
    "SSH_",
    "NODE_",
    "PYTHON",
    "LD_",
    "DYLD_",
    "SSL_",
    "UV_",
    "PIP_",
    "NPM_",
    "LC_",
)
_PROFILE_BOUND_ENV_EXACT = frozenset(
    {
        "HOME",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PATH",
        "PATHEXT",
        "COMSPEC",
        "SHELL",
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "OS",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "LANG",
        "TMP",
        "TEMP",
        "TMPDIR",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "FTP_PROXY",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "VIRTUAL_ENV",
    }
)
_ISOLATED_HOME_ENV_KEYS = frozenset({"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "CODEX_HOME"})
_WIN32_RUNTIME_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATH",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "SYSTEMDRIVE",
)
_POSIX_RUNTIME_ENV_KEYS = ("PATH", "LANG", "LC_ALL")


def _is_forbidden_env_key(key: str) -> bool:
    upper = key.strip().upper()
    return upper.startswith(_FORBIDDEN_ENV_PREFIXES) or upper in _FORBIDDEN_ENV_EXACT


def _is_profile_bound_env_key(key: str) -> bool:
    upper = key.strip().upper()
    return upper.startswith(_PROFILE_BOUND_ENV_PREFIXES) or upper in _PROFILE_BOUND_ENV_EXACT


def _validate_env_key(key: object) -> str:
    if (
        not isinstance(key, str)
        or not key
        or key != key.strip()
        or any(ch.isspace() for ch in key)
        or "=" in key
        or "\x00" in key
        or _is_forbidden_env_key(key)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "forbidden or invalid review environment key")
    return key


def _lookup_env_value(base_env: Mapping[str, str], key: str) -> str | None:
    if key in base_env:
        return base_env[key]
    if sys.platform == "win32":
        upper = key.upper()
        for existing_key, value in base_env.items():
            if existing_key.upper() == upper:
                return value
    return None


def assemble_isolated_review_env(
    base_env: Mapping[str, str],
    *,
    scratch_dir: Path,
    allowed_keys: tuple[str, ...] = (),
    extra_env: Mapping[str, str] | None = None,
    isolated_home_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct minimal allowlisted environment stripped of brain secrets and profile overrides."""
    if not isinstance(scratch_dir, Path) or not is_valid_non_symlink_dir(scratch_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    isolated: dict[str, str] = {}
    runtime_keys = _WIN32_RUNTIME_ENV_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_ENV_KEYS
    for key in runtime_keys:
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if isolated_home_env is not None:
        for raw_key, raw_val in isolated_home_env.items():
            key = _validate_env_key(raw_key)
            if key.upper() not in _ISOLATED_HOME_ENV_KEYS:
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env may only bind home directory vars")
            if not isinstance(raw_val, str) or not raw_val or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated_home_env directory value")
            dir_path = Path(raw_val)
            if not is_valid_non_symlink_dir(dir_path):
                raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_env values must be existing non-symlink dirs")
            isolated[key] = str(dir_path.resolve(strict=True))

    for raw_key in allowed_keys:
        key = _validate_env_key(raw_key)
        if _is_profile_bound_env_key(key):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if extra_env is not None:
        for raw_key, raw_val in extra_env.items():
            key = _validate_env_key(raw_key)
            if _is_profile_bound_env_key(key):
                raise BrainError(ErrorCode.INVALID_INPUT, "profile-bound review environment key cannot be overridden")
            if not isinstance(raw_val, str) or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
            isolated[key] = raw_val

    try:
        resolved_path = scratch_dir.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory") from exc
    if not is_valid_non_symlink_dir(resolved_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    resolved_scratch = str(resolved_path)
    isolated["TMP"] = resolved_scratch
    isolated["TEMP"] = resolved_scratch
    isolated["TMPDIR"] = resolved_scratch
    return isolated


__all__ = [
    "_is_profile_bound_env_key",
    "_validate_env_key",
    "assemble_isolated_review_env",
]
