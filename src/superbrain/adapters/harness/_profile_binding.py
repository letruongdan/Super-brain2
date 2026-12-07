"""Executable, environment, and output cryptographic binding helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._env_isolation import (
    isolated_home_placeholder_mapping,
    reject_case_variant_duplicates,
    validate_clean_codex_home_dir,
    validate_clean_isolated_home_tree,
)
from superbrain.adapters.harness._isolated_home_pin import (
    codex_allows_auth_json,
    pin_codex_home_for_spawn,
    pin_isolated_home_tree_for_launch,
    verify_codex_home_preflight,
)
from superbrain.adapters.harness._profile_config_checks import (
    _DISALLOWED_AUTH_HOME_KEYS,
    check_env_mapping_against_recipient,
    check_settings_file_binding,
)
from superbrain.adapters.harness._profile_config_checks import canonical_env_digest as _canonical_env_digest
from superbrain.adapters.harness._profile_config_checks import (
    check_mcp_config_bytes_and_path as _check_mcp_config_bytes_and_path,
)
from superbrain.adapters.harness._profile_config_checks import cli_flag_values as _cli_flag_values
from superbrain.adapters.harness._profile_config_checks import (
    extract_codex_account_digest_bytes as _extract_codex_account_digest_bytes,
)
from superbrain.adapters.harness._profile_config_checks import is_pinned_regular_file as _is_pinned_regular_file
from superbrain.adapters.harness._profile_config_checks import lookup_case_insensitive as _lookup_case_insensitive
from superbrain.adapters.harness._profile_config_checks import (
    resolve_pinned_file_and_bytes as _resolve_pinned_file_and_bytes,
)
from superbrain.adapters.harness._profile_config_checks import (
    strip_codex_home_override as _strip_codex_home_override,
)
from superbrain.adapters.harness._profile_config_checks import (
    validate_authorized_env_allowlist as _validate_authorized_env_allowlist,
)
from superbrain.adapters.harness._profile_config_checks import (
    validate_cli_value_flags as _validate_cli_value_flags,
)
from superbrain.adapters.harness._profile_digest import (
    derive_profile_config_digest as derive_profile_config_digest,
)
from superbrain.adapters.harness._profile_digest import validate_profile_config_base as _validate_profile_config_base
from superbrain.adapters.harness._profile_seal import (
    AuthorizedProfileBinding as AuthorizedProfileBinding,
)
from superbrain.adapters.harness._profile_seal import VerifiedReviewOutput as VerifiedReviewOutput
from superbrain.adapters.harness._profile_seal import _pin_and_validate_cli_configs, _seal_receipt_validated_binding
from superbrain.adapters.harness._profile_seal import _resolve_placeholder_match as _resolve_placeholder_match_fn
from superbrain.adapters.harness._profile_seal import (
    compute_executable_bound_config_digest as compute_executable_bound_config_digest,
)
from superbrain.adapters.harness._profile_seal import is_placeholder_argv_token as is_placeholder_argv_token
from superbrain.adapters.harness._profile_seal import match_receipt_command_argv as match_receipt_command_argv
from superbrain.adapters.harness._profile_seal import open_pinned_readonly_bytes as _open_pinned_readonly_bytes
from superbrain.adapters.harness._profile_seal import pin_readonly_files_for_launch as pin_readonly_files_for_launch
from superbrain.adapters.harness._profile_seal import read_verified_run_output as read_verified_run_output
from superbrain.adapters.harness._profile_seal import verify_binding_seal as _verify_binding_seal
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import PhysicalObjectId as PhysicalObjectId
from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint

_check_settings_file_binding = check_settings_file_binding
_check_env_mapping_against_recipient = check_env_mapping_against_recipient
_resolve_placeholder_match = _resolve_placeholder_match_fn


def _merge_isolated_home_env(
    isolated_home_env: Mapping[str, str] | None,
    authorized_env: Mapping[str, str] | None,
) -> dict[str, str]:
    merged = dict(isolated_home_env or {})
    if authorized_env:
        for key, val in authorized_env.items():
            upper = key.upper()
            if upper in _DISALLOWED_AUTH_HOME_KEYS:
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch")
            if sys.platform == "win32":
                for existing in [k for k in merged if k.upper() == upper and k != key]:
                    del merged[existing]
            merged[key] = val
    return merged


def _validate_iso_home_usage(
    profile_binding: AuthorizedProfileBinding,
    current_fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str] | None,
    isolated_home_env: Mapping[str, str] | None,
    isolated_home_root: Path | None,
    use_isolated_home_placeholders: bool,
) -> tuple[bool, dict[str, str] | None, Path | None, bool] | str:
    if not profile_binding.isolate_scratch_home:
        if (
            isolated_home_env is not None
            or isolated_home_root is not None
            or use_isolated_home_placeholders
        ):
            return "profile_binding_mismatch"
        return False, (dict(authorized_env) if authorized_env else None), None, False
    if isolated_home_env is not None or isolated_home_root is not None:
        if (
            isolated_home_env is None
            or isolated_home_root is None
            or use_isolated_home_placeholders
        ):
            return "profile_binding_mismatch"
        expected_keys = set(isolated_home_placeholder_mapping(current_fingerprint.harness_id))
        if {k.upper() for k in isolated_home_env} != expected_keys:
            return "profile_binding_mismatch"
        merged_iso = _merge_isolated_home_env(isolated_home_env, _strip_codex_home_override(authorized_env))
        return True, merged_iso, isolated_home_root, False
    if use_isolated_home_placeholders:
        return True, _strip_codex_home_override(authorized_env), None, True
    return "profile_binding_mismatch"


def _codex_allows_auth_json(
    fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str] | None,
) -> bool:
    return codex_allows_auth_json(fingerprint.harness_id, fingerprint.recipient_profile.account_digest, authorized_env)


def _verify_bound_config_digest(
    *,
    profile_binding: AuthorizedProfileBinding,
    current_fingerprint: ReviewProfileFingerprint,
    exe_resolved: Path,
    exe_sha: str,
    settings_bytes_list: tuple[bytes, ...],
    mcp_bytes_list: tuple[bytes, ...],
    authorized_env: Mapping[str, str] | None,
    isolated_home_env: Mapping[str, str] | None = None,
    isolated_home_root: Path | None = None,
    use_isolated_home_placeholders: bool = False,
) -> str | None:
    usage = _validate_iso_home_usage(
        profile_binding,
        current_fingerprint,
        authorized_env,
        isolated_home_env,
        isolated_home_root,
        use_isolated_home_placeholders,
    )
    if isinstance(usage, str):
        return usage
    use_iso, effective_auth, effective_iso_root, effective_placeholders = usage
    if effective_iso_root is not None:
        try:
            validate_clean_isolated_home_tree(
                effective_iso_root,
                harness_id=current_fingerprint.harness_id,
                allow_codex_auth_json=_codex_allows_auth_json(current_fingerprint, authorized_env),
            )
        except BrainError:
            return "pinned_config_drifted"
    try:
        derived_cfg = derive_profile_config_digest(
            harness_id=current_fingerprint.harness_id,
            command_argv=current_fingerprint.command_argv,
            executable_path=exe_resolved,
            executable_sha256=exe_sha,
            settings_bytes_list=settings_bytes_list,
            mcp_config_bytes_list=mcp_bytes_list,
            authorized_env=effective_auth or None,
            isolated_home_root=effective_iso_root,
            use_isolated_home_placeholders=effective_placeholders,
            profile_config_base=dict(profile_binding.profile_config_base_items)
            if profile_binding.profile_config_base_items
            else None,
        )
    except BrainError:
        return "profile_binding_mismatch"
    if (
        derived_cfg != current_fingerprint.profile_config_digest
        or derived_cfg != profile_binding.profile_config_digest
    ):
        return "profile_binding_mismatch"
    return None


def _load_cli_configs(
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


def _check_mcp_config_file(
    mcp_path: Path,
    profile_binding: AuthorizedProfileBinding | None,
    *,
    raw_bytes: bytes | None = None,
) -> str | None:
    expected_sha = profile_binding.expected_mcp_config_sha256 if profile_binding is not None else None
    return _check_mcp_config_bytes_and_path(mcp_path, expected_sha, raw_bytes=raw_bytes)


def build_authorized_profile_binding(
    *,
    fingerprint: ReviewProfileFingerprint,
    receipt: ReviewHostReceipt | None = None,
    profile_config_base: Mapping[str, JsonValue] | None = None,
    expected_executable_sha256: str | None = None,
    authorized_env: Mapping[str, str] | None = None,
    pinned_files: Mapping[Path, str] | Sequence[tuple[Path, str]] = (),
    isolated_home_root: Path | None = None,
    isolate_scratch_home: bool = False,
) -> AuthorizedProfileBinding:
    """Create a receipt-anchored cryptographic binding over ``fingerprint``, executable, config files, and env."""
    if not fingerprint.command_argv or any(is_placeholder_argv_token(t) for t in fingerprint.command_argv):
        raise BrainError(ErrorCode.INVALID_INPUT, "runtime command_argv must contain concrete paths")
    if receipt is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile binding requires verified receipt")
    if not match_receipt_command_argv(receipt.fingerprint.command_argv, fingerprint.command_argv):
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt command_argv mismatch")

    resolved_exe, exe_bytes = _resolve_pinned_file_and_bytes(
        Path(fingerprint.command_argv[0]),
        error_msg="executable command_argv[0] must be a non-symlink absolute regular file",
    )
    exe_sha = digest_bytes(exe_bytes)
    if expected_executable_sha256 is not None and exe_sha != expected_executable_sha256:
        raise BrainError(ErrorCode.INVALID_INPUT, "executable digest mismatch against expected receipt anchor")

    items: Sequence[tuple[Path, str]] = (
        tuple(pinned_files.items()) if isinstance(pinned_files, Mapping) else tuple(pinned_files)
    )
    file_digest_map: dict[Path, str] = {}
    for raw_path, expected_sha in items:
        resolved_pf, pf_bytes = _resolve_pinned_file_and_bytes(
            raw_path,
            error_msg="pinned_files entries must be existing non-symlink files",
        )
        if digest_bytes(pf_bytes) != expected_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
        if resolved_pf in file_digest_map and file_digest_map[resolved_pf] != expected_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
        file_digest_map[resolved_pf] = expected_sha

    pinned_mcp_sha, settings_bytes_list, mcp_bytes_list = _pin_and_validate_cli_configs(
        fingerprint,
        file_digest_map,
        settings_validator=lambda p, raw: _check_settings_file_binding(p, fingerprint, raw_bytes=raw),
        mcp_validator=lambda p, raw: _check_mcp_config_file(p, None, raw_bytes=raw),
    )

    cleaned_auth: dict[str, str] = {}
    if authorized_env is not None:
        cleaned_auth = _validate_authorized_env_allowlist(
            reject_case_variant_duplicates(authorized_env),
            harness_id=fingerprint.harness_id,
        )
        has_settings = bool(_cli_flag_values(fingerprint.command_argv, ("--settings",)))
        sem_err = _check_env_mapping_against_recipient(
            cleaned_auth,
            fingerprint,
            require_complete=(not has_settings and bool(cleaned_auth)),
            strict_allowlist=True,
        )
        if sem_err is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, f"authorized_env violates recipient binding: {sem_err}")
        codex_home = _lookup_case_insensitive(cleaned_auth, "CODEX_HOME")
        if codex_home is not None:
            if _codex_allows_auth_json(fingerprint, cleaned_auth):
                auth_res, auth_bytes = _resolve_pinned_file_and_bytes(
                    Path(codex_home) / "auth.json",
                    error_msg="invalid CODEX_HOME auth.json",
                )
                if _extract_codex_account_digest_bytes(auth_bytes) != fingerprint.recipient_profile.account_digest:
                    raise BrainError(ErrorCode.INVALID_INPUT, "CODEX_HOME auth.json violates recipient binding")
                auth_sha = digest_bytes(auth_bytes)
                prior_auth = file_digest_map.get(auth_res)
                if prior_auth is not None and prior_auth != auth_sha:
                    raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
                file_digest_map[auth_res] = auth_sha
            else:
                validate_clean_codex_home_dir(Path(codex_home), allow_auth_json=False)

    for cli_model in _cli_flag_values(fingerprint.command_argv, ("-m", "--model")):
        if (
            not cli_model.strip()
            or digest_bytes(cli_model.strip().encode("utf-8")) != fingerprint.recipient_profile.model_config_digest
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "command_argv -m model disagrees with recipient_profile")

    base_items = _validate_profile_config_base(
        profile_config_base,
        harness_id=fingerprint.harness_id,
        command_argv=fingerprint.command_argv,
        authorized_env=cleaned_auth if authorized_env is not None else None,
    )
    return _seal_receipt_validated_binding(
        fingerprint=fingerprint,
        receipt=receipt,
        executable_path=resolved_exe,
        executable_sha256=exe_sha,
        authorized_env=cleaned_auth if authorized_env is not None else None,
        pinned_files=tuple(file_digest_map.items()),
        expected_mcp_config_sha256=pinned_mcp_sha,
        settings_bytes_list=settings_bytes_list,
        mcp_config_bytes_list=mcp_bytes_list,
        profile_config_base_items=base_items,
        isolated_home_root=isolated_home_root,
        isolate_scratch_home=isolate_scratch_home,
    )


def verify_runtime_executable_and_binding(
    *,
    current_fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str],
    profile_binding: AuthorizedProfileBinding | None,
    is_custom_spawn: bool,
    receipt: ReviewHostReceipt | None = None,
    isolated_home_env: Mapping[str, str] | None = None,
    isolated_home_root: Path | None = None,
    use_isolated_home_placeholders: bool = False,
) -> str | None:
    """Return static fail-closed reason code if runtime executable or env drifts from verified profile."""
    if not current_fingerprint.command_argv or any(
        is_placeholder_argv_token(t) for t in current_fingerprint.command_argv
    ):
        return "unpinned_executable"
    try:
        _validate_cli_value_flags(current_fingerprint.command_argv)
    except BrainError:
        return "pinned_config_drifted"

    if profile_binding is not None or not is_custom_spawn:
        argv0_path = Path(current_fingerprint.command_argv[0])
        if not _is_pinned_regular_file(argv0_path):
            return "unpinned_executable"

    if authorized_env:
        try:
            _validate_authorized_env_allowlist(authorized_env, harness_id=current_fingerprint.harness_id)
        except BrainError:
            return "recipient_env_mismatch"
    if (authorized_env or not is_custom_spawn) and profile_binding is None:
        return "unverified_profile_binding"

    if profile_binding is not None:
        if (
            not _verify_binding_seal(profile_binding)
            or profile_binding.fingerprint_digest != current_fingerprint.compute_digest()
            or profile_binding.profile_config_digest != current_fingerprint.profile_config_digest
            or receipt is None
            or not profile_binding.receipt_digest
            or profile_binding.receipt_digest != receipt.receipt_digest
            or _canonical_env_digest(authorized_env) != profile_binding.authorized_env_digest
        ):
            return "profile_binding_mismatch"
        try:
            argv0_resolved = Path(current_fingerprint.command_argv[0]).resolve(strict=True)
            bound_resolved = profile_binding.executable_path.resolve(strict=True)
            if argv0_resolved != bound_resolved or not _is_pinned_regular_file(argv0_resolved):
                return "executable_digest_mismatch"
            live_exe_sha = digest_bytes(argv0_resolved.read_bytes())
        except OSError:
            return "executable_digest_mismatch"
        if live_exe_sha != profile_binding.executable_sha256:
            return "executable_digest_mismatch"
        for pf_path, pf_sha in profile_binding.pinned_files:
            try:
                if not _is_pinned_regular_file(pf_path) or digest_bytes(pf_path.read_bytes()) != pf_sha:
                    return "pinned_config_drifted"
            except OSError:
                return "pinned_config_drifted"

    try:
        cli_models = _cli_flag_values(current_fingerprint.command_argv, ("-m", "--model"))
    except BrainError:
        return "recipient_env_mismatch"
    for cli_model in cli_models:
        if (
            not cli_model.strip()
            or digest_bytes(cli_model.strip().encode("utf-8"))
            != current_fingerprint.recipient_profile.model_config_digest
        ):
            return "recipient_env_mismatch"

    try:
        settings_flags = _cli_flag_values(current_fingerprint.command_argv, ("--settings",))
        mcp_flags = _cli_flag_values(current_fingerprint.command_argv, ("--mcp-config",))
        if current_fingerprint.harness_id == "claude-code":
            _cli_flag_values(current_fingerprint.command_argv, ("--output-format",))
        settings_bytes_list = _load_cli_configs(
            settings_flags,
            lambda p: _resolve_pinned_file_and_bytes(p, error_msg="pinned_config_drifted"),
            lambda p, b: _check_settings_file_binding(p, current_fingerprint, raw_bytes=b),
        )
        mcp_bytes_list = _load_cli_configs(
            mcp_flags,
            lambda p: _resolve_pinned_file_and_bytes(p, error_msg="pinned_config_drifted"),
            lambda p, b: _check_mcp_config_file(p, profile_binding, raw_bytes=b),
        )
    except BrainError as exc:
        valid = {"pinned_config_drifted", "recipient_env_mismatch"}
        return exc.message if exc.message in valid else "pinned_config_drifted"

    if authorized_env:
        try:
            _validate_authorized_env_allowlist(authorized_env, harness_id=current_fingerprint.harness_id)
        except BrainError:
            return "recipient_env_mismatch"
        env_err = _check_env_mapping_against_recipient(
            authorized_env,
            current_fingerprint,
            require_complete=(not settings_flags),
            strict_allowlist=True,
        )
        if env_err is not None:
            return env_err

    codex_preflight_err = verify_codex_home_preflight(
        harness_id=current_fingerprint.harness_id,
        account_digest=current_fingerprint.recipient_profile.account_digest,
        authorized_env=authorized_env,
        isolated_home_env=isolated_home_env,
    )
    if codex_preflight_err is not None:
        return codex_preflight_err

    if profile_binding is not None:
        return _verify_bound_config_digest(
            profile_binding=profile_binding,
            current_fingerprint=current_fingerprint,
            exe_resolved=argv0_resolved,
            exe_sha=live_exe_sha,
            settings_bytes_list=tuple(settings_bytes_list),
            mcp_bytes_list=tuple(mcp_bytes_list),
            authorized_env=authorized_env,
            isolated_home_env=isolated_home_env,
            isolated_home_root=isolated_home_root,
            use_isolated_home_placeholders=use_isolated_home_placeholders,
        )

    return None


@contextlib.contextmanager
def pin_and_verify_profile_for_spawn(
    profile_binding: AuthorizedProfileBinding,
    current_fingerprint: ReviewProfileFingerprint,
    *,
    authorized_env: Mapping[str, str] | None = None,
    isolated_home_env: Mapping[str, str] | None = None,
    isolated_home_root: Path | None = None,
    expected_iso_root_phys: PhysicalObjectId | None = None,
    expected_iso_dir_phys: Mapping[Path, PhysicalObjectId] | None = None,
    extra_pinned_files: Sequence[tuple[Path, str]] = (),
) -> Iterator[None]:
    """Hold non-writable/non-deletable Win32 read handles on exe, pinned files, and CLI configs across launch."""
    if not _verify_binding_seal(profile_binding):
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_binding_mismatch")
    if (
        not current_fingerprint.command_argv
        or profile_binding.fingerprint_digest != current_fingerprint.compute_digest()
        or profile_binding.profile_config_digest != current_fingerprint.profile_config_digest
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_binding_mismatch")
    if _canonical_env_digest(authorized_env or {}) != profile_binding.authorized_env_digest:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_binding_mismatch")
    with contextlib.ExitStack() as stack:
        exe_resolved, exe_bytes = _open_pinned_readonly_bytes(
            Path(current_fingerprint.command_argv[0]),
            failure_reason="executable_digest_mismatch",
            stack=stack,
        )
        exe_sha = digest_bytes(exe_bytes)
        try:
            bound_exe = profile_binding.executable_path.resolve(strict=True)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch") from exc
        if exe_resolved != bound_exe or exe_sha != profile_binding.executable_sha256:
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch")

        locked_bytes: dict[Path, bytes] = {}
        for pf_path, pf_sha in (*profile_binding.pinned_files, *extra_pinned_files):
            pf_resolved, pf_bytes = _open_pinned_readonly_bytes(
                pf_path,
                failure_reason="pinned_config_drifted",
                stack=stack,
            )
            if digest_bytes(pf_bytes) != pf_sha:
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
            locked_bytes[pf_resolved] = pf_bytes

        def _get_locked(cfg_path: Path) -> tuple[Path, bytes]:
            if not _is_pinned_regular_file(cfg_path):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
            try:
                cfg_res = cfg_path.resolve(strict=True)
            except OSError as exc:
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
            cached = locked_bytes.get(cfg_res)
            if cached is not None:
                return cfg_res, cached
            cfg_res, cfg_bytes = _open_pinned_readonly_bytes(
                cfg_path,
                failure_reason="pinned_config_drifted",
                stack=stack,
            )
            locked_bytes[cfg_res] = cfg_bytes
            return cfg_res, cfg_bytes

        try:
            _validate_cli_value_flags(current_fingerprint.command_argv)
            settings_flags = _cli_flag_values(current_fingerprint.command_argv, ("--settings",))
            mcp_flags = _cli_flag_values(current_fingerprint.command_argv, ("--mcp-config",))
        except BrainError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
        locked_settings_bytes = _load_cli_configs(
            settings_flags,
            _get_locked,
            lambda p, b: _check_settings_file_binding(p, current_fingerprint, raw_bytes=b),
        )
        locked_mcp_bytes = _load_cli_configs(
            mcp_flags,
            _get_locked,
            lambda p, b: _check_mcp_config_file(p, profile_binding, raw_bytes=b),
        )

        if authorized_env:
            try:
                _validate_authorized_env_allowlist(authorized_env, harness_id=current_fingerprint.harness_id)
            except BrainError as exc:
                raise BrainError(ErrorCode.INVALID_INPUT, "recipient_env_mismatch") from exc
            env_err = _check_env_mapping_against_recipient(
                authorized_env,
                current_fingerprint,
                require_complete=(not settings_flags),
                strict_allowlist=True,
            )
            if env_err is not None:
                raise BrainError(ErrorCode.INVALID_INPUT, env_err)
        iso_recheck: Callable[[], None] | None = None
        if isolated_home_root is not None:
            iso_recheck = pin_isolated_home_tree_for_launch(
                isolated_home_root,
                stack,
                harness_id=current_fingerprint.harness_id,
                allow_codex_auth_json=_codex_allows_auth_json(current_fingerprint, authorized_env),
                expected_root_phys=expected_iso_root_phys,
                expected_dir_phys=expected_iso_dir_phys,
            )
        codex_recheck = pin_codex_home_for_spawn(
            harness_id=current_fingerprint.harness_id,
            account_digest=current_fingerprint.recipient_profile.account_digest,
            authorized_env=authorized_env,
            isolated_home_env=isolated_home_env,
            stack=stack,
            get_locked_fn=_get_locked,
            expected_auth_shas=dict((*profile_binding.pinned_files, *extra_pinned_files)),
        )

        cfg_err = _verify_bound_config_digest(
            profile_binding=profile_binding,
            current_fingerprint=current_fingerprint,
            exe_resolved=exe_resolved,
            exe_sha=exe_sha,
            settings_bytes_list=tuple(locked_settings_bytes),
            mcp_bytes_list=tuple(locked_mcp_bytes),
            authorized_env=authorized_env,
            isolated_home_env=isolated_home_env,
            isolated_home_root=isolated_home_root,
        )
        if cfg_err is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, cfg_err)
        if iso_recheck is not None:
            iso_recheck()
        if codex_recheck is not None:
            codex_recheck()

        yield
