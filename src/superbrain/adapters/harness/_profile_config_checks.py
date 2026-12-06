"""Config file, recipient environment, and CLI flag validation helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from superbrain.adapters.harness._env_isolation import reject_case_variant_duplicates
from superbrain.adapters.harness._scratch_pin import is_reparse_or_symlink, is_valid_non_symlink_dir
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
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
_MODEL_ENV_KEYS = (
    "ANTHROPIC_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "OPENAI_MODEL",
    "CLAUDE_MODEL",
    "CODEX_MODEL",
)
_ALLOWED_SETTINGS_ENV_KEYS = frozenset(
    {
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_MODEL",
        "ANTHROPIC_SMALL_FAST_MODEL",
        "CLAUDE_CODE_SUBAGENT_MODEL",
        "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
    }
)


def is_pinned_regular_file(path: Path) -> bool:
    """Return True if ``path`` is an existing absolute non-symlink regular file under non-symlink dirs."""
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        return False
    if not is_valid_non_symlink_dir(path.parent) or is_reparse_or_symlink(path):
        return False
    return path.is_file()


def canonical_env_digest(env_map: Mapping[str, str]) -> str:
    """Compute canonical SHA-256 hex digest of an environment mapping."""
    payload: dict[str, JsonValue] = {k: str(env_map[k]) for k in sorted(env_map)}
    return digest_bytes(canonical_json(payload))


def _lookup_case_insensitive(env_map: Mapping[str, str], target: str) -> str | None:
    upper = target.upper()
    matches = [val for key, val in env_map.items() if key.upper() == upper]
    if len(matches) > 1:
        raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant env key")
    return matches[0] if matches else None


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


def cli_flag_values(argv: tuple[str, ...], flags: tuple[str, ...]) -> tuple[str, ...]:
    """Return all values attached to ``flags`` (``--flag val`` or ``--flag=val``) in ``argv``."""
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


def check_mcp_config_bytes_and_path(
    mcp_path: Path,
    expected_mcp_sha256: str | None,
    *,
    raw_bytes: bytes | None = None,
) -> str | None:
    """Validate an empty pinned ``--mcp-config`` JSON file and optional expected SHA-256."""
    if not is_pinned_regular_file(mcp_path):
        return "pinned_config_drifted"
    try:
        raw = raw_bytes if raw_bytes is not None else mcp_path.read_bytes()
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "pinned_config_drifted"
    if not isinstance(parsed, Mapping) or set(parsed) != {"mcpServers"} or parsed["mcpServers"] != {}:
        return "pinned_config_drifted"
    if expected_mcp_sha256 is not None and digest_bytes(raw) != expected_mcp_sha256:
        return "pinned_config_drifted"
    return None


def check_settings_file_binding(
    settings_path: Path,
    fp: ReviewProfileFingerprint,
    *,
    raw_bytes: bytes | None = None,
) -> str | None:
    """Validate isolated ``--settings`` JSON strictly allows only ``env`` bound to ``fp.recipient_profile``."""
    if not is_pinned_regular_file(settings_path):
        return "pinned_config_drifted"
    try:
        raw = raw_bytes if raw_bytes is not None else settings_path.read_bytes()
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "pinned_config_drifted"
    if not isinstance(parsed, Mapping) or set(parsed) != {"env"}:
        return "pinned_config_drifted"
    env_sec = parsed.get("env")
    if not isinstance(env_sec, Mapping):
        return "recipient_env_mismatch"
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in env_sec.items()):
        return "recipient_env_mismatch"
    if any(k != k.strip() or k.upper() not in _ALLOWED_SETTINGS_ENV_KEYS for k in env_sec):
        return "pinned_config_drifted"
    return check_env_mapping_against_recipient(
        {str(k): str(v) for k, v in env_sec.items()},
        fp,
        require_complete=(fp.harness_id == "claude-code"),
    )


def check_env_mapping_against_recipient(
    env_map: Mapping[str, str],
    fp: ReviewProfileFingerprint,
    *,
    require_complete: bool = False,
) -> str | None:
    """Verify endpoint/model/account keys and config-dir bindings in ``env_map`` match ``fp.recipient_profile``."""
    try:
        reject_case_variant_duplicates(env_map)
    except BrainError:
        return "recipient_env_mismatch"

    rp = fp.recipient_profile
    endpoint_seen = False
    for ep_key in _ENDPOINT_ENV_KEYS:
        val = _lookup_case_insensitive(env_map, ep_key)
        if val is not None:
            endpoint_seen = True
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.provider_endpoint_digest:
                return "recipient_env_mismatch"

    model_seen = False
    for model_key in _MODEL_ENV_KEYS:
        val = _lookup_case_insensitive(env_map, model_key)
        if val is not None:
            model_seen = True
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.model_config_digest:
                return "recipient_env_mismatch"

    claude_auth_seen = False
    for auth_key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        val = _lookup_case_insensitive(env_map, auth_key)
        if val is not None and fp.harness_id == "claude-code":
            claude_auth_seen = True
            if not val.strip() or digest_bytes(f"openrouter-account:{val.strip()}".encode()) != rp.account_digest:
                return "recipient_env_mismatch"

    openai_key = _lookup_case_insensitive(env_map, "OPENAI_API_KEY")
    if openai_key is not None and fp.harness_id == "codex":
        if not openai_key.strip() or digest_bytes(f"codex-account:{openai_key.strip()}".encode()) != rp.account_digest:
            return "recipient_env_mismatch"

    if require_complete and fp.harness_id == "claude-code":
        if not endpoint_seen or not model_seen or not claude_auth_seen:
            return "recipient_env_mismatch"

    for raw_k, raw_v in env_map.items():
        if raw_k.upper() in _DIR_ENV_BIND_KEYS:
            if not raw_v or not is_valid_non_symlink_dir(Path(raw_v)):
                return "recipient_env_mismatch"

    codex_home = _lookup_case_insensitive(env_map, "CODEX_HOME")
    if codex_home is not None:
        auth_file = Path(codex_home) / "auth.json"
        if not is_pinned_regular_file(auth_file):
            return "recipient_env_mismatch"
        if _extract_codex_account_digest(auth_file) != rp.account_digest:
            return "recipient_env_mismatch"
    elif require_complete and fp.harness_id == "codex" and openai_key is None:
        return "recipient_env_mismatch"

    return None


def resolve_pinned_file_and_bytes(raw_path: Path, *, error_msg: str) -> tuple[Path, bytes]:
    """Resolve a pinned regular non-symlink file and read its raw bytes, raising ``BrainError`` on error."""
    if not is_pinned_regular_file(raw_path):
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
    try:
        resolved = raw_path.resolve(strict=True)
        if not is_pinned_regular_file(resolved):
            raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
        return resolved, resolved.read_bytes()
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg) from exc


__all__ = [
    "canonical_env_digest",
    "check_env_mapping_against_recipient",
    "check_mcp_config_bytes_and_path",
    "check_settings_file_binding",
    "cli_flag_values",
    "is_pinned_regular_file",
    "resolve_pinned_file_and_bytes",
]
