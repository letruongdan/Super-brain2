"""Executable, environment, and output cryptographic binding helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import PhysicalObjectId
from superbrain.ports.skill_review import ReviewProfileFingerprint

_DIR_ENV_BIND_KEYS = frozenset(
    {
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
    }
)
_ENDPOINT_ENV_KEYS = ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "OPENROUTER_BASE_URL")
_MODEL_ENV_KEYS = ("ANTHROPIC_MODEL", "OPENAI_MODEL", "CLAUDE_MODEL", "CODEX_MODEL")


@dataclass(frozen=True)
class VerifiedReviewOutput:
    """Immutable run-owned output identity and bytes captured under physical scratch pin."""

    output_path: Path
    output_sha256: str
    dir_physical_id: PhysicalObjectId
    file_physical_id: PhysicalObjectId
    content_bytes: bytes


@dataclass(frozen=True)
class AuthorizedProfileBinding:
    """Cryptographic binding linking verified fingerprint, resolved executable, config files, and authorized_env."""

    fingerprint_digest: str
    executable_path: Path
    executable_sha256: str
    authorized_env_digest: str
    pinned_files: tuple[tuple[Path, str], ...] = ()


def _is_pinned_regular_file(path: Path) -> bool:
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        return False
    if not is_valid_non_symlink_dir(path.parent) or is_reparse_or_symlink(path):
        return False
    return path.is_file()


def _canonical_env_digest(env_map: Mapping[str, str]) -> str:
    payload: dict[str, JsonValue] = {k: str(env_map[k]) for k in sorted(env_map)}
    return digest_bytes(canonical_json(payload))


def _lookup_case_insensitive(env_map: Mapping[str, str], target: str) -> str | None:
    if target in env_map:
        return env_map[target]
    upper = target.upper()
    for key, val in env_map.items():
        if key.upper() == upper:
            return val
    return None


def _extract_codex_account_digest(auth_file: Path) -> str:
    try:
        raw = json.loads(auth_file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "unknown"
    if not isinstance(raw, Mapping):
        return "unknown"
    tokens = raw.get("tokens")
    acct_id = tokens.get("account_id") if isinstance(tokens, Mapping) else None
    if isinstance(acct_id, str) and acct_id.strip() and "\x00" not in acct_id:
        return digest_bytes(f"codex-account:{acct_id.strip()}".encode())
    api_key = raw.get("OPENAI_API_KEY")
    if isinstance(api_key, str) and api_key.strip() and "\x00" not in api_key:
        return digest_bytes(f"codex-account:{api_key.strip()}".encode())
    return "unknown"


def _cli_flag_values(argv: tuple[str, ...], flags: tuple[str, ...]) -> tuple[str, ...]:
    values: list[str] = []
    for idx, tok in enumerate(argv):
        if tok in flags and idx + 1 < len(argv):
            values.append(argv[idx + 1])
            continue
        for flag in flags:
            if tok.startswith(f"{flag}="):
                values.append(tok.split("=", 1)[1])
                break
    return tuple(values)


def _check_settings_file_binding(settings_path: Path, fp: ReviewProfileFingerprint) -> str | None:
    if not _is_pinned_regular_file(settings_path):
        return "pinned_config_drifted"
    try:
        parsed = json.loads(settings_path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "pinned_config_drifted"
    if not isinstance(parsed, Mapping):
        return "pinned_config_drifted"
    env_sec = parsed.get("env")
    if not isinstance(env_sec, Mapping):
        return "recipient_env_mismatch"
    return _check_env_mapping_against_recipient(
        {str(k): str(v) for k, v in env_sec.items() if isinstance(k, str) and isinstance(v, str)},
        fp,
    )


def _check_env_mapping_against_recipient(env_map: Mapping[str, str], fp: ReviewProfileFingerprint) -> str | None:
    rp = fp.recipient_profile
    for ep_key in _ENDPOINT_ENV_KEYS:
        val = _lookup_case_insensitive(env_map, ep_key)
        if val is not None:
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.provider_endpoint_digest:
                return "recipient_env_mismatch"

    for model_key in _MODEL_ENV_KEYS:
        val = _lookup_case_insensitive(env_map, model_key)
        if val is not None:
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.model_config_digest:
                return "recipient_env_mismatch"

    for auth_key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        val = _lookup_case_insensitive(env_map, auth_key)
        if val is not None and fp.harness_id == "claude-code":
            if not val.strip() or digest_bytes(f"openrouter-account:{val.strip()}".encode()) != rp.account_digest:
                return "recipient_env_mismatch"

    openai_key = _lookup_case_insensitive(env_map, "OPENAI_API_KEY")
    if openai_key is not None and fp.harness_id == "codex":
        if not openai_key.strip() or digest_bytes(f"codex-account:{openai_key.strip()}".encode()) != rp.account_digest:
            return "recipient_env_mismatch"

    for raw_k, raw_v in env_map.items():
        if raw_k.upper() in _DIR_ENV_BIND_KEYS:
            if not raw_v or not is_valid_non_symlink_dir(Path(raw_v)):
                return "recipient_env_mismatch"

    codex_home = _lookup_case_insensitive(env_map, "CODEX_HOME")
    if codex_home is not None:
        auth_file = Path(codex_home) / "auth.json"
        if not _is_pinned_regular_file(auth_file):
            return "recipient_env_mismatch"
        if _extract_codex_account_digest(auth_file) != rp.account_digest:
            return "recipient_env_mismatch"

    return None


def build_authorized_profile_binding(
    *,
    fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str] | None = None,
    pinned_files: Mapping[Path, str] | Sequence[tuple[Path, str]] = (),
) -> AuthorizedProfileBinding:
    """Create a cryptographic binding over ``fingerprint``, its resolved executable, config files, and env."""
    if not fingerprint.command_argv:
        raise BrainError(ErrorCode.INVALID_INPUT, "fingerprint.command_argv must not be empty")
    exe_path = Path(fingerprint.command_argv[0])
    if not _is_pinned_regular_file(exe_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "executable command_argv[0] must be a non-symlink absolute file")
    resolved_exe = exe_path.resolve(strict=True)
    if not _is_pinned_regular_file(resolved_exe):
        raise BrainError(ErrorCode.INVALID_INPUT, "resolved executable must be a non-symlink regular file")
    exe_sha = digest_bytes(resolved_exe.read_bytes())

    items: Sequence[tuple[Path, str]] = (
        tuple(pinned_files.items()) if isinstance(pinned_files, Mapping) else tuple(pinned_files)
    )
    normalized_files: list[tuple[Path, str]] = []
    for raw_path, expected_sha in items:
        if not _is_pinned_regular_file(raw_path):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_files entries must be existing non-symlink files")
        resolved_pf = raw_path.resolve(strict=True)
        if not _is_pinned_regular_file(resolved_pf) or digest_bytes(resolved_pf.read_bytes()) != expected_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
        normalized_files.append((resolved_pf, expected_sha))

    if not isinstance(raw_files := tuple(normalized_files), tuple):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid pinned_files")
    if authorized_env:
        sem_err = _check_env_mapping_against_recipient(authorized_env, fingerprint)
        if sem_err is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, f"authorized_env violates recipient binding: {sem_err}")
    for cli_model in _cli_flag_values(fingerprint.command_argv, ("-m", "--model")):
        if (
            not cli_model.strip()
            or digest_bytes(cli_model.strip().encode("utf-8")) != fingerprint.recipient_profile.model_config_digest
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "command_argv -m model disagrees with recipient_profile")

    return AuthorizedProfileBinding(
        fingerprint_digest=fingerprint.compute_digest(),
        executable_path=resolved_exe,
        executable_sha256=exe_sha,
        authorized_env_digest=_canonical_env_digest(authorized_env or {}),
        pinned_files=raw_files,
    )


def verify_runtime_executable_and_binding(
    *,
    current_fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str],
    profile_binding: AuthorizedProfileBinding | None,
    is_custom_spawn: bool,
) -> str | None:
    """Return static fail-closed reason code if runtime executable or env drifts from verified profile."""
    if authorized_env and profile_binding is None:
        return "unverified_profile_binding"

    if not current_fingerprint.command_argv:
        return "unpinned_executable"

    if profile_binding is not None or not is_custom_spawn:
        argv0_path = Path(current_fingerprint.command_argv[0])
        if not _is_pinned_regular_file(argv0_path):
            return "unpinned_executable"

    if profile_binding is not None:
        if profile_binding.fingerprint_digest != current_fingerprint.compute_digest():
            return "profile_binding_mismatch"
        if _canonical_env_digest(authorized_env) != profile_binding.authorized_env_digest:
            return "profile_binding_mismatch"
        argv0_resolved = Path(current_fingerprint.command_argv[0]).resolve(strict=True)
        if argv0_resolved != profile_binding.executable_path.resolve(strict=True):
            return "executable_digest_mismatch"
        if not _is_pinned_regular_file(argv0_resolved):
            return "executable_digest_mismatch"
        try:
            live_exe_sha = digest_bytes(argv0_resolved.read_bytes())
        except OSError:
            return "executable_digest_mismatch"
        if live_exe_sha != profile_binding.executable_sha256:
            return "executable_digest_mismatch"
        for pf_path, pf_sha in profile_binding.pinned_files:
            if not _is_pinned_regular_file(pf_path):
                return "pinned_config_drifted"
            try:
                if digest_bytes(pf_path.read_bytes()) != pf_sha:
                    return "pinned_config_drifted"
            except OSError:
                return "pinned_config_drifted"

    for cli_model in _cli_flag_values(current_fingerprint.command_argv, ("-m", "--model")):
        if (
            not cli_model.strip()
            or digest_bytes(cli_model.strip().encode("utf-8"))
            != current_fingerprint.recipient_profile.model_config_digest
        ):
            return "recipient_env_mismatch"

    for settings_arg in _cli_flag_values(current_fingerprint.command_argv, ("--settings",)):
        if not (settings_arg.startswith("<") and settings_arg.endswith(">")):
            settings_err = _check_settings_file_binding(Path(settings_arg), current_fingerprint)
            if settings_err is not None:
                return settings_err

    for mcp_arg in _cli_flag_values(current_fingerprint.command_argv, ("--mcp-config",)):
        if not (mcp_arg.startswith("<") and mcp_arg.endswith(">")):
            if not _is_pinned_regular_file(Path(mcp_arg)):
                return "pinned_config_drifted"

    if authorized_env:
        env_err = _check_env_mapping_against_recipient(authorized_env, current_fingerprint)
        if env_err is not None:
            return env_err

    return None


def read_verified_run_output(verified: VerifiedReviewOutput) -> bytes:
    """Re-verify physical directory and output file identity on disk before returning verified bytes."""
    with open_pinned_scratch_dir(verified.output_path.parent) as pin:
        if pin.physical_id != verified.dir_physical_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output directory changed after run")
        file_phys, live_bytes = pin.read_regular_child_verified(
            verified.output_path.name,
            verified.output_path,
        )
        if file_phys != verified.file_physical_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output file identity changed after run")
        if digest_bytes(live_bytes) != verified.output_sha256 or live_bytes != verified.content_bytes:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output content tampered after run")
        return live_bytes
