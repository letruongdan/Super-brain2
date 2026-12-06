"""Config file, recipient environment, and CLI flag validation helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._env_isolation import (
    isolated_home_placeholder_mapping,
    normalize_bound_dir_identity,
    reject_case_variant_duplicates,
    validate_clean_codex_home_dir,
)
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    strict_json_loads,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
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
_CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS = _ALLOWED_SETTINGS_ENV_KEYS | _SHARED_HOME_ENV_KEYS | frozenset(
    {"CLAUDE_CONFIG_DIR", "OPENROUTER_BASE_URL"}
)
_CODEX_ALLOWED_AUTHORIZED_ENV_KEYS = _SHARED_HOME_ENV_KEYS | frozenset(
    {"CODEX_HOME", "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "CODEX_MODEL"}
)
_HARNESS_ALLOWED_AUTH_ENV_KEYS = {
    "claude-code": _CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS,
    "codex": _CODEX_ALLOWED_AUTHORIZED_ENV_KEYS,
}
_CLAUDE_EXCLUSIVE_KEYS = _CLAUDE_ALLOWED_AUTHORIZED_ENV_KEYS - _SHARED_HOME_ENV_KEYS
_CODEX_EXCLUSIVE_KEYS = _CODEX_ALLOWED_AUTHORIZED_ENV_KEYS - _SHARED_HOME_ENV_KEYS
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


def allowed_authorized_env_keys(harness_id: str | None = None) -> frozenset[str]:
    """Return allowed ``authorized_env`` keys, scoped strictly per ``harness_id`` when provided."""
    if harness_id is None:
        return _ALLOWED_AUTHORIZED_ENV_KEYS
    return _HARNESS_ALLOWED_AUTH_ENV_KEYS.get(harness_id, _SHARED_HOME_ENV_KEYS)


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
) -> dict[str, str]:
    """Validate keys/values and enforce strict per-harness allowlist on ``authorized_env``."""
    cleaned = reject_case_variant_duplicates(env_map)
    allowed = allowed_authorized_env_keys(harness_id)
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
    if strict_allowlist:
        for raw_k, raw_v in env_map.items():
            upper_k = raw_k.upper()
            if raw_k != raw_k.strip() or upper_k not in harness_allowed:
                return "recipient_env_mismatch"
            if upper_k in _BUDGET_ENV_KEYS:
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


def _normalize_argv_for_config_digest(command_argv: tuple[str, ...]) -> list[str]:
    out: list[str] = []
    idx = 1
    while idx < len(command_argv):
        tok = command_argv[idx]
        if tok in _ARGV_PATH_PLACEHOLDERS and idx + 1 < len(command_argv):
            out.extend((tok, _ARGV_PATH_PLACEHOLDERS[tok]))
            idx += 2
            continue
        matched_eq = False
        for flag, placeholder in _ARGV_PATH_PLACEHOLDERS.items():
            if tok.startswith(f"{flag}="):
                out.extend((flag, placeholder))
                matched_eq = True
                break
        if not matched_eq:
            out.append(tok)
        idx += 1
    return out


def validate_profile_config_base(
    profile_config_base: Mapping[str, JsonValue] | None,
    *,
    harness_id: str,
    command_argv: tuple[str, ...] = (),
    settings_envs: Sequence[Mapping[str, str]] = (),
    authorized_env: Mapping[str, str] | None = None,
) -> tuple[tuple[str, JsonValue], ...]:
    """Validate optional ``profile_config_base`` keys, scalar types, and semantic alignment."""
    if profile_config_base is None:
        return ()
    if not isinstance(profile_config_base, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base must be a mapping")
    cleaned_items: list[tuple[str, JsonValue]] = []
    for raw_k in sorted(profile_config_base):
        raw_v = profile_config_base[raw_k]
        if not isinstance(raw_k, str) or raw_k not in _ALLOWED_PROFILE_CONFIG_BASE_KEYS:
            raise BrainError(ErrorCode.INVALID_INPUT, "unapproved key in profile_config_base")
        if raw_v is not None and not isinstance(raw_v, (str, int, float, bool)):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base values must be scalars")
        if isinstance(raw_v, str) and "\x00" in raw_v:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid null byte in profile_config_base")
        cleaned_items.append((raw_k, raw_v))
    if "harness_id" in profile_config_base and profile_config_base["harness_id"] != harness_id:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base harness_id mismatch")
    if "sandbox" in profile_config_base and profile_config_base["sandbox"] != "read-only":
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base sandbox must be read-only")
    if "ephemeral" in profile_config_base and profile_config_base["ephemeral"] is not True:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base ephemeral must be True")
    for bool_key in ("ignore_user_config", "ignore_rules"):
        if bool_key in profile_config_base and not isinstance(profile_config_base[bool_key], bool):
            raise BrainError(ErrorCode.INVALID_INPUT, f"profile_config_base {bool_key} must be bool")
    if "model" in profile_config_base:
        base_model = profile_config_base["model"]
        if not isinstance(base_model, str) or not base_model.strip():
            raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base model must be non-empty string")
        cli_models = [m.strip() for m in cli_flag_values(command_argv, ("-m", "--model")) if m.strip()]
        if cli_models and any(m != base_model.strip() for m in cli_models):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base model disagrees with CLI model")
        for s_env in settings_envs:
            for mkey in _HARNESS_PRIMARY_MODEL_KEYS.get(harness_id, ()):
                mval = lookup_case_insensitive(s_env, mkey)
                if mval is not None and mval.strip() != base_model.strip():
                    raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base model disagrees with settings")
        if authorized_env:
            for mkey in _HARNESS_PRIMARY_MODEL_KEYS.get(harness_id, ()):
                mval = lookup_case_insensitive(authorized_env, mkey)
                if mval is not None and mval.strip() != base_model.strip():
                    raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base model disagrees with env")
    return tuple(cleaned_items)


def derive_profile_config_digest(
    *,
    harness_id: str,
    command_argv: tuple[str, ...],
    executable_path: Path,
    executable_sha256: str,
    settings_bytes_list: Sequence[bytes] = (),
    mcp_config_bytes_list: Sequence[bytes] = (),
    authorized_env: Mapping[str, str] | None = None,
    isolated_home_root: Path | None = None,
    use_isolated_home_placeholders: bool = False,
    profile_config_base: Mapping[str, JsonValue] | None = None,
) -> str:
    """Derive canonical ``profile_config_digest`` over exe, flags, non-secret settings/budgets, dirs, and MCP SHAs."""
    try:
        resolved_exe = executable_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "executable not found for config digest") from exc
    resolved_iso_root: Path | None = None
    if isolated_home_root is not None:
        if not is_valid_non_symlink_dir(isolated_home_root):
            raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_root must be a non-symlink directory")
        try:
            resolved_iso_root = isolated_home_root.resolve(strict=True)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "unresolvable isolated_home_root") from exc
        if not is_valid_non_symlink_dir(resolved_iso_root):
            raise BrainError(ErrorCode.INVALID_INPUT, "isolated_home_root must be a non-symlink directory")
    if len(settings_bytes_list) != len(cli_flag_values(command_argv, ("--settings",))):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing --settings bytes for profile_config_digest")
    if len(mcp_config_bytes_list) != len(cli_flag_values(command_argv, ("--mcp-config",))):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing --mcp-config bytes for profile_config_digest")

    settings_profiles: list[JsonValue] = []
    parsed_settings_envs: list[dict[str, str]] = []
    for raw_s in settings_bytes_list:
        try:
            parsed = strict_json_loads(raw_s.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid --settings json") from exc
        if not isinstance(parsed, Mapping) or set(parsed) != {"env"} or not isinstance(parsed.get("env"), Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid --settings json structure")
        env_sec = parsed["env"]
        str_env = {str(k): str(v) for k, v in env_sec.items() if isinstance(k, str) and isinstance(v, str)}
        parsed_settings_envs.append(str_env)
        non_sec_s: dict[str, JsonValue] = {
            k: v.strip() for k, v in sorted(str_env.items()) if k.upper() not in _SECRET_ENV_KEYS
        }
        settings_profiles.append(non_sec_s)
    mcp_shas: list[JsonValue] = [digest_bytes(raw_m) for raw_m in mcp_config_bytes_list]
    auth_non_secret: dict[str, JsonValue] = {}
    auth_dir_sha256s: dict[str, JsonValue] = {}
    cleaned_auth: dict[str, str] | None = None
    if authorized_env:
        cleaned_auth = validate_authorized_env_allowlist(authorized_env, harness_id=harness_id)
        for raw_k, raw_v in sorted(cleaned_auth.items()):
            upper_k = raw_k.upper()
            if upper_k in _DIR_ENV_BIND_KEYS:
                if not raw_v:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated directory in authorized_env")
                dir_id = normalize_bound_dir_identity(Path(raw_v), resolved_iso_root=resolved_iso_root)
                auth_dir_sha256s[upper_k] = digest_bytes(dir_id.encode("utf-8"))
            elif upper_k not in _SECRET_ENV_KEYS:
                auth_non_secret[raw_k] = raw_v.strip()
    if use_isolated_home_placeholders:
        for iso_k, iso_tok in sorted(isolated_home_placeholder_mapping(harness_id).items()):
            auth_dir_sha256s.setdefault(iso_k, digest_bytes(iso_tok.encode("utf-8")))

    base_items = validate_profile_config_base(
        profile_config_base,
        harness_id=harness_id,
        command_argv=command_argv,
        settings_envs=parsed_settings_envs,
        authorized_env=cleaned_auth,
    )
    payload: dict[str, JsonValue] = {
        "harness_id": harness_id,
        "executable_path_sha256": digest_bytes(str(resolved_exe).encode("utf-8")),
        "executable_sha256": executable_sha256,
        "normalized_argv": list(_normalize_argv_for_config_digest(command_argv)),
        "settings_profiles": settings_profiles,
        "mcp_config_sha256s": mcp_shas,
        "authorized_env_non_secret": auth_non_secret,
        "authorized_dir_sha256s": auth_dir_sha256s,
    }
    if base_items:
        payload["profile_config_base"] = dict(base_items)
    return digest_bytes(canonical_json(payload))


def extract_expected_claude_model(
    command_argv: tuple[str, ...],
    authorized_env: Mapping[str, str],
) -> str | None:
    """Extract primary model name from ``--settings`` file, ``authorized_env``, or CLI ``-m``/``--model``."""
    claude_primary = _HARNESS_PRIMARY_MODEL_KEYS["claude-code"]
    for settings_arg in cli_flag_values(command_argv, ("--settings",)):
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
    for cli_m in cli_flag_values(command_argv, ("-m", "--model")):
        if cli_m.strip():
            return cli_m.strip()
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
    "MAX_BUDGET_TOKENS",
    "allowed_authorized_env_keys",
    "canonical_env_digest",
    "check_env_mapping_against_recipient",
    "check_mcp_config_bytes_and_path",
    "check_settings_file_binding",
    "cli_flag_values",
    "derive_profile_config_digest",
    "extract_codex_account_digest_bytes",
    "extract_expected_claude_model",
    "is_pinned_regular_file",
    "lookup_case_insensitive",
    "parse_positive_budget_tokens",
    "resolve_pinned_file_and_bytes",
    "validate_authorized_env_allowlist",
    "validate_profile_config_base",
]
