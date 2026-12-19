"""Config file, recipient environment, and CLI flag validation helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Mapping
from pathlib import Path

from superbrain.adapters.harness._env_isolation import reject_case_variant_duplicates, validate_clean_codex_home_dir
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    strict_json_loads,
)
from superbrain.adapters.harness._scratch_win32 import (
    USE_WIN32_HANDLES,
    win_close_handle,
    win_open_pinned_readonly_file,
    win_physical_id_or_raise,
    win_read_handle_bytes,
    win_stat_physical_id,
)
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import PhysicalObjectId
from superbrain.ports.skill_review import ReviewProfileFingerprint

_SHARED_HOME_ENV_KEYS = frozenset(
    {
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
    }
)
_DIR_ENV_BIND_KEYS = _SHARED_HOME_ENV_KEYS | frozenset({"CODEX_HOME", "CLAUDE_CONFIG_DIR"})
_ENDPOINT_ENV_KEYS = ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "OPENROUTER_BASE_URL")
_HARNESS_ENDPOINT_ENV_KEYS = {
    "claude-code": ("ANTHROPIC_BASE_URL", "OPENROUTER_BASE_URL"),
    "codex": ("OPENAI_BASE_URL",),
}
_PRIMARY_MODEL_KEYS = ("ANTHROPIC_MODEL", "OPENAI_MODEL", "CODEX_MODEL")
_AUX_MODEL_KEYS = (
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
)
_MODEL_ENV_KEYS = _PRIMARY_MODEL_KEYS + _AUX_MODEL_KEYS
_HARNESS_PRIMARY_MODEL_KEYS = {
    "claude-code": ("ANTHROPIC_MODEL",),
    "codex": ("OPENAI_MODEL", "CODEX_MODEL"),
}
_BUDGET_ENV_KEYS = frozenset({"CLAUDE_CODE_MAX_CONTEXT_TOKENS", "CLAUDE_CODE_MAX_OUTPUT_TOKENS"})
MAX_BUDGET_TOKENS = 10_000_000
_MAX_BUDGET_TOKEN_DIGITS = 8
_SECRET_ENV_KEYS = frozenset({"ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"})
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
_CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS = _ALLOWED_SETTINGS_ENV_KEYS | frozenset({"OPENROUTER_BASE_URL"})
_CODEX_ALLOWED_AUTHORIZED_ENV_KEYS = frozenset(
    {"CODEX_HOME", "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "CODEX_MODEL"}
)
_DISALLOWED_AUTH_HOME_KEYS = _SHARED_HOME_ENV_KEYS | frozenset({"CLAUDE_CONFIG_DIR"})
_HARNESS_ALLOWED_AUTH_ENV_KEYS = {
    "claude-code": _CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS,
    "codex": _CODEX_ALLOWED_AUTHORIZED_ENV_KEYS,
}
_CLAUDE_EXCLUSIVE_KEYS = _CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS
_CODEX_EXCLUSIVE_KEYS = _CODEX_ALLOWED_AUTHORIZED_ENV_KEYS
_ALLOWED_AUTHORIZED_ENV_KEYS = _CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS | _CODEX_ALLOWED_AUTHORIZED_ENV_KEYS
_ALLOWED_PROFILE_CONFIG_BASE_KEYS = frozenset(
    {
        "profile_config_digest",
        "harness_id",
        "profile",
        "runner_script_sha",
        "model",
        "sandbox",
        "ephemeral",
        "ignore_user_config",
        "ignore_rules",
        "shell_environment_policy_inherit",
    }
)
_NON_EMPTY_VALUE_CLI_FLAGS = frozenset({"--settings", "--mcp-config", "-m", "--model", "--output-format", "-C", "-o"})
_ARGV_PATH_PLACEHOLDERS = {
    "--settings": "<ISOLATED_SETTINGS_JSON>",
    "--mcp-config": "<EMPTY_MCP_JSON>",
    "-C": "<INPUT_DIR>",
    "-o": "<SCRATCH_OUTPUT>",
}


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


def lookup_case_insensitive(env_map: Mapping[str, str], target: str) -> str | None:
    """Return case-insensitive env value, failing closed on duplicate case variants."""
    upper = target.upper()
    matches = [val for key, val in env_map.items() if key.upper() == upper]
    if len(matches) > 1:
        raise BrainError(ErrorCode.INVALID_INPUT, "duplicate case-variant env key")
    return matches[0] if matches else None


def extract_codex_account_digest_bytes(raw_bytes: bytes) -> str:
    """Extract canonical Codex account SHA-256 digest from raw ``auth.json`` bytes."""
    try:
        raw = strict_json_loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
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


def _extract_codex_account_digest(auth_file: Path) -> str:
    try:
        return extract_codex_account_digest_bytes(auth_file.read_bytes())
    except OSError:
        return "unknown"


def cli_flag_values(argv: tuple[str, ...], flags: tuple[str, ...]) -> tuple[str, ...]:
    """Return all values attached to ``flags`` (``--flag val`` or ``--flag=val``), failing closed on malformed flags."""
    values: list[str] = []
    for idx, tok in enumerate(argv):
        if tok in flags:
            if idx + 1 >= len(argv):
                raise BrainError(ErrorCode.INVALID_INPUT, f"dangling CLI flag without value: {tok}")
            val = argv[idx + 1]
            if tok in _NON_EMPTY_VALUE_CLI_FLAGS and (not val.strip() or val.startswith("-")):
                raise BrainError(ErrorCode.INVALID_INPUT, f"invalid or empty CLI flag value: {tok}")
            values.append(val)
            continue
        for flag in flags:
            if tok.startswith(f"{flag}="):
                val = tok.split("=", 1)[1]
                if flag in _NON_EMPTY_VALUE_CLI_FLAGS and (not val.strip() or val.startswith("-")):
                    raise BrainError(ErrorCode.INVALID_INPUT, f"empty or invalid CLI flag value: {flag}")
                values.append(val)
                break
    return tuple(values)


def validate_cli_value_flags(argv: tuple[str, ...]) -> None:
    """Validate all non-empty option flags across ``argv`` without rejecting ``--tools ''``."""
    cli_flag_values(argv, tuple(sorted(_NON_EMPTY_VALUE_CLI_FLAGS)))


def strip_codex_home_override(env_map: Mapping[str, str] | None) -> dict[str, str] | None:
    """Return copy of ``env_map`` without external ``CODEX_HOME`` keys (for isolated-home staging)."""
    if env_map is None:
        return None
    return {k: v for k, v in env_map.items() if k.upper() != "CODEX_HOME"}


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
        parsed = strict_json_loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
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
        parsed = strict_json_loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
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
        strict_allowlist=True,
    )


def allowed_authorized_env_keys(
    harness_id: str | None = None,
    *,
    include_isolated_home_dirs: bool = False,
) -> frozenset[str]:
    """Return allowed ``authorized_env`` keys, scoped strictly per ``harness_id`` when provided."""
    if include_isolated_home_dirs:
        if harness_id is None:
            return _ALLOWED_AUTHORIZED_ENV_KEYS | _DIR_ENV_BIND_KEYS
        iso_dirs = _SHARED_HOME_ENV_KEYS | (
            frozenset({"CLAUDE_CONFIG_DIR"}) if harness_id == "claude-code" else frozenset()
        )
        return _HARNESS_ALLOWED_AUTH_ENV_KEYS.get(harness_id, _SHARED_HOME_ENV_KEYS) | iso_dirs
    if harness_id is None:
        return _ALLOWED_AUTHORIZED_ENV_KEYS
    return _HARNESS_ALLOWED_AUTH_ENV_KEYS.get(harness_id, frozenset())


def parse_positive_budget_tokens(raw_val: object, *, key_name: str = "") -> int:
    """Parse bounded positive-integer token budget without triggering Python >4300-digit int DoS."""
    if not isinstance(raw_val, str) or "\x00" in raw_val:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid budget value for {key_name or 'budget'}")
    stripped = raw_val.strip()
    if (
        not stripped
        or len(stripped) > _MAX_BUDGET_TOKEN_DIGITS
        or not stripped.isascii()
        or not stripped.isdigit()
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid budget value for {key_name or 'budget'}")
    parsed = int(stripped)
    if parsed <= 0 or parsed > MAX_BUDGET_TOKENS:
        raise BrainError(ErrorCode.INVALID_INPUT, f"budget out of range for {key_name or 'budget'}")
    return parsed


def validate_authorized_env_allowlist(
    env_map: Mapping[str, str],
    *,
    harness_id: str | None = None,
    include_isolated_home_dirs: bool = False,
) -> dict[str, str]:
    """Validate keys/values and enforce strict per-harness allowlist on ``authorized_env``."""
    cleaned = reject_case_variant_duplicates(env_map)
    allowed = allowed_authorized_env_keys(harness_id, include_isolated_home_dirs=include_isolated_home_dirs)
    seen_upper: set[str] = set()
    for raw_k, raw_v in cleaned.items():
        upper_k = raw_k.upper()
        if raw_k != raw_k.strip() or upper_k not in allowed:
            raise BrainError(ErrorCode.INVALID_INPUT, "unapproved key in authorized_env")
        seen_upper.add(upper_k)
        if upper_k in _BUDGET_ENV_KEYS:
            parse_positive_budget_tokens(raw_v, key_name=upper_k)
    if harness_id is None and (seen_upper & _CLAUDE_EXCLUSIVE_KEYS) and (seen_upper & _CODEX_EXCLUSIVE_KEYS):
        raise BrainError(ErrorCode.INVALID_INPUT, "cross-harness keys mixed in authorized_env")
    return cleaned


def check_env_mapping_against_recipient(
    env_map: Mapping[str, str],
    fp: ReviewProfileFingerprint,
    *,
    require_complete: bool = False,
    strict_allowlist: bool = True,
) -> str | None:
    """Verify endpoint/model/account/budget keys and dirs in ``env_map`` match ``fp.recipient_profile``."""
    try:
        reject_case_variant_duplicates(env_map)
    except BrainError:
        return "recipient_env_mismatch"

    harness_allowed = allowed_authorized_env_keys(fp.harness_id)
    for raw_k, raw_v in env_map.items():
        upper_k = raw_k.upper()
        if raw_k != raw_k.strip() or upper_k in _DISALLOWED_AUTH_HOME_KEYS:
            return "recipient_env_mismatch"
        if strict_allowlist and upper_k not in harness_allowed:
            return "recipient_env_mismatch"
        if strict_allowlist and upper_k in _BUDGET_ENV_KEYS:
            try:
                parse_positive_budget_tokens(raw_v, key_name=upper_k)
            except BrainError:
                return "recipient_env_mismatch"

    rp = fp.recipient_profile
    endpoint_keys = _HARNESS_ENDPOINT_ENV_KEYS.get(fp.harness_id, ())
    endpoint_seen = False
    for ep_key in _ENDPOINT_ENV_KEYS:
        val = lookup_case_insensitive(env_map, ep_key)
        if val is not None:
            if ep_key not in endpoint_keys:
                return "recipient_env_mismatch"
            endpoint_seen = True
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.provider_endpoint_digest:
                return "recipient_env_mismatch"

    primary_keys = _HARNESS_PRIMARY_MODEL_KEYS.get(fp.harness_id, ())
    primary_model_seen = False
    for pkey in _PRIMARY_MODEL_KEYS:
        val = lookup_case_insensitive(env_map, pkey)
        if val is not None:
            if pkey not in primary_keys:
                return "recipient_env_mismatch"
            primary_model_seen = True
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.model_config_digest:
                return "recipient_env_mismatch"

    aux_model_seen = False
    for aux_key in _AUX_MODEL_KEYS:
        val = lookup_case_insensitive(env_map, aux_key)
        if val is not None:
            if fp.harness_id != "claude-code":
                return "recipient_env_mismatch"
            aux_model_seen = True
            if not val.strip() or digest_bytes(val.strip().encode("utf-8")) != rp.model_config_digest:
                return "recipient_env_mismatch"

    if (require_complete and fp.harness_id == "claude-code") or aux_model_seen:
        if not primary_model_seen:
            return "recipient_env_mismatch"

    claude_auth_seen = False
    for auth_key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        val = lookup_case_insensitive(env_map, auth_key)
        if val is not None:
            if fp.harness_id != "claude-code":
                return "recipient_env_mismatch"
            claude_auth_seen = True
            if not val.strip() or digest_bytes(f"openrouter-account:{val.strip()}".encode()) != rp.account_digest:
                return "recipient_env_mismatch"

    openai_key = lookup_case_insensitive(env_map, "OPENAI_API_KEY")
    if openai_key is not None:
        if fp.harness_id != "codex":
            return "recipient_env_mismatch"
        if not openai_key.strip() or digest_bytes(f"codex-account:{openai_key.strip()}".encode()) != rp.account_digest:
            return "recipient_env_mismatch"

    if require_complete and fp.harness_id == "claude-code":
        if not endpoint_seen or not primary_model_seen or not claude_auth_seen:
            return "recipient_env_mismatch"

    for raw_k, raw_v in env_map.items():
        if raw_k.upper() in _DIR_ENV_BIND_KEYS:
            if not raw_v or not is_valid_non_symlink_dir(Path(raw_v)):
                return "recipient_env_mismatch"

    codex_home = lookup_case_insensitive(env_map, "CODEX_HOME")
    if codex_home is not None:
        if fp.harness_id != "codex" or rp.account_digest == "unknown":
            return "recipient_env_mismatch"
        allow_auth = openai_key is None
        try:
            validate_clean_codex_home_dir(Path(codex_home), allow_auth_json=allow_auth)
        except BrainError:
            return "recipient_env_mismatch"
        if allow_auth:
            auth_file = Path(codex_home) / "auth.json"
            if not is_pinned_regular_file(auth_file) or _extract_codex_account_digest(auth_file) != rp.account_digest:
                return "recipient_env_mismatch"
    elif require_complete and fp.harness_id == "codex" and openai_key is None:
        return "recipient_env_mismatch"

    return None


def extract_expected_claude_model(
    command_argv: tuple[str, ...],
    authorized_env: Mapping[str, str],
) -> str | None:
    """Extract primary model name from ``--settings`` file, ``authorized_env``, or CLI ``-m``/``--model``."""
    claude_primary = _HARNESS_PRIMARY_MODEL_KEYS["claude-code"]
    try:
        settings_args = cli_flag_values(command_argv, ("--settings",))
    except BrainError:
        return None
    for settings_arg in settings_args:
        try:
            _, raw = resolve_pinned_file_and_bytes(Path(settings_arg), error_msg="invalid --settings file")
            parsed = strict_json_loads(raw.decode("utf-8"))
            env_sec = parsed.get("env") if isinstance(parsed, Mapping) else None
            if isinstance(env_sec, Mapping):
                for key in claude_primary:
                    val = lookup_case_insensitive({str(k): str(v) for k, v in env_sec.items()}, key)
                    if val and val.strip():
                        return val.strip()
        except (BrainError, UnicodeDecodeError, ValueError, RecursionError):
            continue
    for key in claude_primary:
        val = lookup_case_insensitive(authorized_env, key)
        if val and val.strip():
            return val.strip()
    try:
        cli_models = cli_flag_values(command_argv, ("-m", "--model"))
    except BrainError:
        return None
    for cli_m in cli_models:
        if cli_m.strip():
            return cli_m.strip()
    return None


def resolve_pinned_file_and_bytes(
    raw_path: Path, *, error_msg: str, max_bytes: int | None = None
) -> tuple[Path, bytes]:
    """Resolve a pinned regular non-symlink file and read bytes via pinned handle without path-swap TOCTOU.

    With ``max_bytes``, a file longer than that is refused (``BrainError``) after reading at most one chunk past it.
    """
    if not is_pinned_regular_file(raw_path):
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
    try:
        resolved = raw_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg) from exc
    if not is_pinned_regular_file(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
    if USE_WIN32_HANDLES:
        handle = win_open_pinned_readonly_file(resolved)
        try:
            if win_physical_id_or_raise(handle, resolved) != win_stat_physical_id(resolved):
                raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
            return resolved, win_read_handle_bytes(handle, max_bytes=max_bytes)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, error_msg) from exc
        finally:
            win_close_handle(handle)
    try:
        fd = os.open(resolved, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg) from exc
    try:
        st_fd, st_p = os.fstat(fd), os.lstat(resolved)
        if not stat.S_ISREG(st_fd.st_mode) or (st_fd.st_dev, st_fd.st_ino) != (st_p.st_dev, st_p.st_ino):
            raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
        with os.fdopen(os.dup(fd), "rb", closefd=True) as fh:
            data = fh.read() if max_bytes is None else fh.read(max_bytes + 1)
        if max_bytes is not None and len(data) > max_bytes:
            raise BrainError(ErrorCode.INVALID_INPUT, error_msg)
        return resolved, data
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, error_msg) from exc
    finally:
        os.close(fd)


def validate_invocation_input_dir_scope(
    input_dir: Path,
    scratch_dir: Path,
) -> tuple[Path, Path, PhysicalObjectId, PhysicalObjectId] | None:
    """Ensure ``input_dir`` is an existing non-symlink dir owned by ``scratch_dir.parent`` with physical IDs."""
    if not is_valid_non_symlink_dir(input_dir) or not is_valid_non_symlink_dir(scratch_dir):
        return None
    try:
        resolved_in = input_dir.resolve(strict=True)
        resolved_sc = scratch_dir.resolve(strict=True)
    except OSError:
        return None
    if not is_valid_non_symlink_dir(resolved_in) or not is_valid_non_symlink_dir(resolved_sc):
        return None
    run_root = resolved_sc.parent
    if str(run_root) == run_root.anchor:
        return None
    if resolved_in == resolved_sc or resolved_in.is_relative_to(resolved_sc) or resolved_sc.is_relative_to(resolved_in):
        return None
    if resolved_in == run_root or not resolved_in.is_relative_to(run_root):
        return None
    in_phys, sc_phys = dir_physical_identity(resolved_in), dir_physical_identity(resolved_sc)
    if in_phys is None or sc_phys is None or in_phys == sc_phys:
        return None
    return resolved_in, resolved_sc, in_phys, sc_phys


def dir_physical_identity(path: Path) -> PhysicalObjectId | None:
    """Capture physical object identity for an existing non-symlink directory, or ``None``."""
    try:
        phys = win_stat_physical_id(path) if USE_WIN32_HANDLES else stat_physical_identity(path)
    except (BrainError, OSError):
        return None
    return None if (phys is None or phys.is_link or not phys.is_dir) else phys


def verify_pinned_input_dir_identity(
    raw_input_dir: Path,
    expected_resolved: Path,
    expected_phys: PhysicalObjectId,
    scratch_phys: PhysicalObjectId,
    command_argv: tuple[str, ...],
) -> bool:
    """Re-verify ``raw_input_dir`` non-symlink physical identity, disjointness, and ``-C`` agreement."""
    if expected_phys == scratch_phys or not is_valid_non_symlink_dir(raw_input_dir):
        return False
    try:
        if raw_input_dir.resolve(strict=True) != expected_resolved:
            return False
    except OSError:
        return False
    live_phys = dir_physical_identity(raw_input_dir)
    if live_phys is None or live_phys != expected_phys:
        return False
    try:
        c_dirs = cli_flag_values(command_argv, ("-C",))
    except BrainError:
        return False
    for raw_c in c_dirs:
        if "\x00" in raw_c or not raw_c.strip():
            return False
        raw_c_path = Path(raw_c)
        c_path = raw_c_path if raw_c_path.is_absolute() else (expected_resolved / raw_c_path)
        if not is_valid_non_symlink_dir(c_path):
            return False
        try:
            if c_path.resolve(strict=True) != expected_resolved:
                return False
        except OSError:
            return False
        if dir_physical_identity(c_path) != expected_phys:
            return False
    return True


def load_cli_configs(
    flags: tuple[str, ...],
    loader: Callable[[Path], tuple[Path, bytes]],
    validator: Callable[[Path, bytes], str | None],
) -> tuple[bytes, ...]:
    out: list[bytes] = []
    for raw_arg in flags:
        if not raw_arg.strip():
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        res_p, raw_b = loader(Path(raw_arg))
        err = validator(res_p, raw_b)
        if err is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, err)
        out.append(raw_b)
    return tuple(out)


__all__ = [
    "MAX_BUDGET_TOKENS", "allowed_authorized_env_keys", "canonical_env_digest",
    "check_env_mapping_against_recipient", "check_mcp_config_bytes_and_path", "check_settings_file_binding",
    "cli_flag_values", "dir_physical_identity", "extract_codex_account_digest_bytes",
    "extract_expected_claude_model", "is_pinned_regular_file", "load_cli_configs",
    "lookup_case_insensitive", "parse_positive_budget_tokens", "resolve_pinned_file_and_bytes",
    "strip_codex_home_override", "validate_authorized_env_allowlist", "validate_cli_value_flags",
    "validate_invocation_input_dir_scope", "verify_pinned_input_dir_identity",
]
