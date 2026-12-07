"""Canonical profile config digest and profile_config_base validation helpers (SP4-0)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._env_isolation import isolated_home_placeholder_mapping, normalize_bound_dir_identity
from superbrain.adapters.harness._profile_config_checks import (
    _ALLOWED_PROFILE_CONFIG_BASE_KEYS,
    _ARGV_PATH_PLACEHOLDERS,
    _DIR_ENV_BIND_KEYS,
    _HARNESS_PRIMARY_MODEL_KEYS,
    _SECRET_ENV_KEYS,
    cli_flag_values,
    lookup_case_insensitive,
    validate_authorized_env_allowlist,
    validate_cli_value_flags,
)
from superbrain.adapters.harness._scratch_pin import is_valid_non_symlink_dir
from superbrain.adapters.harness._strict_json import strict_json_loads
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue


def _normalize_argv_for_config_digest(command_argv: tuple[str, ...]) -> list[str]:
    validate_cli_value_flags(command_argv)
    out: list[str] = []
    idx = 1
    while idx < len(command_argv):
        tok = command_argv[idx]
        if tok in _ARGV_PATH_PLACEHOLDERS:
            if idx + 1 >= len(command_argv) or not command_argv[idx + 1].strip():
                raise BrainError(ErrorCode.INVALID_INPUT, f"dangling CLI flag without value: {tok}")
            out.extend((tok, _ARGV_PATH_PLACEHOLDERS[tok]))
            idx += 2
            continue
        matched_eq = False
        for flag, placeholder in _ARGV_PATH_PLACEHOLDERS.items():
            if tok.startswith(f"{flag}="):
                if not tok.split("=", 1)[1].strip():
                    raise BrainError(ErrorCode.INVALID_INPUT, f"empty CLI flag value: {flag}")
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
        raw_cli_models = cli_flag_values(command_argv, ("-m", "--model"))
        if any(not m.strip() for m in raw_cli_models):
            raise BrainError(ErrorCode.INVALID_INPUT, "empty CLI model flag value")
        cli_models = [m.strip() for m in raw_cli_models]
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
    validate_cli_value_flags(command_argv)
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
    settings_flags = cli_flag_values(command_argv, ("--settings",))
    if len(settings_bytes_list) != len(settings_flags) or any(not s.strip() for s in settings_flags):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing or invalid --settings bytes for profile_config_digest")
    mcp_flags = cli_flag_values(command_argv, ("--mcp-config",))
    if len(mcp_config_bytes_list) != len(mcp_flags) or any(not m.strip() for m in mcp_flags):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing or invalid --mcp-config bytes for profile_config_digest")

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
        cleaned_auth = validate_authorized_env_allowlist(
            authorized_env,
            harness_id=harness_id,
            include_isolated_home_dirs=(resolved_iso_root is not None),
        )
        for raw_k, raw_v in sorted(cleaned_auth.items()):
            upper_k = raw_k.upper()
            if upper_k in _DIR_ENV_BIND_KEYS:
                if not raw_v:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated directory in authorized_env")
                dir_id = normalize_bound_dir_identity(Path(raw_v), resolved_iso_root=resolved_iso_root)
                if (resolved_iso_root is not None or use_isolated_home_placeholders) and not dir_id.startswith(
                    "<ISOLATED_HOME>"
                ):
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated directory in authorized_env")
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


__all__ = ["derive_profile_config_digest", "validate_profile_config_base"]
