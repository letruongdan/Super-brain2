"""Sealed profile-binding dataclass, receipt placeholder matching, and config digest seal helpers (SP4-0)."""

from __future__ import annotations

import contextlib
import hmac
import os
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from superbrain.adapters.harness._env_isolation import (
    isolated_home_placeholder_mapping,
    validate_clean_codex_home_dir,
)
from superbrain.adapters.harness._isolated_home_pin import codex_allows_auth_json
from superbrain.adapters.harness._profile_config_checks import (
    canonical_env_digest,
    check_env_mapping_against_recipient,
    check_mcp_config_bytes_and_path,
    check_settings_file_binding,
    cli_flag_values,
    extract_codex_account_digest_bytes,
    is_pinned_regular_file,
    lookup_case_insensitive,
    resolve_pinned_file_and_bytes,
    strip_codex_home_override,
    validate_authorized_env_allowlist,
    validate_cli_value_flags,
)
from superbrain.adapters.harness._profile_digest import (
    derive_profile_config_digest,
    validate_profile_config_base,
)
from superbrain.adapters.harness._scratch_pin import (
    _has_valid_object_id,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import (
    USE_WIN32_HANDLES,
    win_close_handle,
    win_open_pinned_readonly_file,
    win_physical_id_or_raise,
    win_read_handle_bytes,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import PhysicalObjectId
from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint

_BINDING_SEAL: object = object()
_BINDING_SECRET: bytes = os.urandom(32)
_STATIC_PLACEHOLDERS = frozenset({"<EMPTY_MCP_JSON>", "<ISOLATED_SETTINGS_JSON>", "<INPUT_DIR>", "<SCRATCH_OUTPUT>"})


def is_placeholder_argv_token(token: str) -> bool:
    """Return True if ``token`` is a redacted SP4-0 receipt placeholder."""
    return (
        token == "<REPO_VENV_PYTHON>"
        or token in _STATIC_PLACEHOLDERS
        or token.startswith("<REPO_ROOT>/")
        or token.startswith("<USER_HOME>/")
    )


def _resolve_placeholder_match(rcpt_tok: str, run_tok: str) -> bool:
    if is_placeholder_argv_token(run_tok):
        return False
    run_path = Path(run_tok)
    try:
        if rcpt_tok == "<REPO_VENV_PYTHON>":
            return is_pinned_regular_file(run_path) and run_path.resolve(strict=True) == Path(sys.executable).resolve()
        if rcpt_tok.startswith("<REPO_ROOT>/"):
            rel = rcpt_tok[len("<REPO_ROOT>/") :]
            repo_root = Path(__file__).resolve().parents[4]
            expected = (repo_root / rel).resolve()
            return (
                is_pinned_regular_file(run_path)
                and expected.is_relative_to(repo_root.resolve())
                and run_path.resolve(strict=True) == expected
            )
        if rcpt_tok.startswith("<USER_HOME>/"):
            rel = rcpt_tok[len("<USER_HOME>/") :]
            home_dir = Path.home().resolve()
            expected = (home_dir / rel).resolve()
            return (
                is_pinned_regular_file(run_path)
                and expected.is_relative_to(home_dir)
                and run_path.resolve(strict=True) == expected
            )
    except (OSError, RuntimeError):
        return False
    if rcpt_tok in {"<EMPTY_MCP_JSON>", "<ISOLATED_SETTINGS_JSON>"}:
        return is_pinned_regular_file(run_path)
    if rcpt_tok == "<INPUT_DIR>":
        return is_valid_non_symlink_dir(run_path)
    if rcpt_tok == "<SCRATCH_OUTPUT>":
        return (
            run_path.is_absolute()
            and ".." not in run_path.parts
            and is_valid_non_symlink_dir(run_path.parent)
            and not is_reparse_or_symlink(run_path)
        )
    return False


def match_receipt_command_argv(receipt_argv: tuple[str, ...], runtime_argv: tuple[str, ...]) -> bool:
    """Return True when ``runtime_argv`` matches ``receipt_argv`` identically or via resolved SP4-0 placeholders."""
    if receipt_argv == runtime_argv:
        return True
    if len(receipt_argv) != len(runtime_argv):
        return False
    for rcpt_tok, run_tok in zip(receipt_argv, runtime_argv, strict=True):
        if rcpt_tok == run_tok:
            continue
        if not is_placeholder_argv_token(rcpt_tok) or not _resolve_placeholder_match(rcpt_tok, run_tok):
            return False
    return True


def _compute_seal_mac(
    *,
    fingerprint_digest: str,
    profile_config_digest: str,
    executable_path: Path,
    executable_sha256: str,
    authorized_env_digest: str,
    receipt_digest: str,
    pinned_files: tuple[tuple[Path, str], ...],
    expected_mcp_config_sha256: str | None,
    profile_config_base_items: tuple[tuple[str, JsonValue], ...],
    isolate_scratch_home: bool = False,
) -> str:
    payload = canonical_json(
        {
            "fingerprint_digest": fingerprint_digest,
            "profile_config_digest": profile_config_digest,
            "executable_path": str(executable_path),
            "executable_sha256": executable_sha256,
            "authorized_env_digest": authorized_env_digest,
            "receipt_digest": receipt_digest,
            "pinned_files": [[str(p), s] for p, s in pinned_files],
            "expected_mcp_config_sha256": expected_mcp_config_sha256,
            "profile_config_base_items": [[k, v] for k, v in profile_config_base_items],
            "isolate_scratch_home": isolate_scratch_home,
        }
    )
    return hmac.new(_BINDING_SECRET, payload, "sha256").hexdigest()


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
    """Cryptographic binding linking verified receipt, executable, config files, and authorized_env."""

    fingerprint_digest: str
    profile_config_digest: str
    executable_path: Path
    executable_sha256: str
    authorized_env_digest: str
    receipt_digest: str
    pinned_files: tuple[tuple[Path, str], ...] = ()
    expected_mcp_config_sha256: str | None = None
    profile_config_base_items: tuple[tuple[str, JsonValue], ...] = ()
    isolate_scratch_home: bool = False
    _seal: object = field(default=None, repr=False, compare=False)
    _seal_mac: str = field(default="", repr=False, compare=False)

    def __post_init__(self) -> None:
        if not verify_binding_seal(self):
            raise BrainError(ErrorCode.INVALID_INPUT, "profile binding requires sealed construction")


def verify_binding_seal(binding: AuthorizedProfileBinding) -> bool:
    """Return True if ``binding`` carries the private module seal and valid runtime MAC."""
    if not isinstance(binding, AuthorizedProfileBinding):
        return False
    if binding._seal is not _BINDING_SEAL or not binding.receipt_digest or not binding._seal_mac:
        return False
    expected = _compute_seal_mac(
        fingerprint_digest=binding.fingerprint_digest,
        profile_config_digest=binding.profile_config_digest,
        executable_path=binding.executable_path,
        executable_sha256=binding.executable_sha256,
        authorized_env_digest=binding.authorized_env_digest,
        receipt_digest=binding.receipt_digest,
        pinned_files=binding.pinned_files,
        expected_mcp_config_sha256=binding.expected_mcp_config_sha256,
        profile_config_base_items=binding.profile_config_base_items,
        isolate_scratch_home=binding.isolate_scratch_home,
    )
    return hmac.compare_digest(binding._seal_mac, expected)


def _pin_cli_config_flag(
    raw_arg: str,
    *,
    flag: str,
    validator: Callable[[Path, bytes], str | None],
    file_digest_map: dict[Path, str],
) -> tuple[str, bytes]:
    if not raw_arg.strip():
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {flag} file")
    resolved, raw = resolve_pinned_file_and_bytes(Path(raw_arg), error_msg=f"invalid {flag} file")
    err = validator(resolved, raw)
    if err is not None:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {flag} file: {err}")
    sha = digest_bytes(raw)
    prior_sha = file_digest_map.get(resolved)
    if prior_sha is not None and prior_sha != sha:
        raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
    file_digest_map[resolved] = sha
    return sha, raw


def _pin_and_validate_cli_configs(
    fingerprint: ReviewProfileFingerprint,
    file_digest_map: dict[Path, str],
    *,
    settings_validator: Callable[[Path, bytes], str | None],
    mcp_validator: Callable[[Path, bytes], str | None],
) -> tuple[str | None, tuple[bytes, ...], tuple[bytes, ...]]:
    settings_bytes: list[bytes] = []
    for settings_arg in cli_flag_values(fingerprint.command_argv, ("--settings",)):
        _, raw_s = _pin_cli_config_flag(
            settings_arg,
            flag="--settings",
            validator=settings_validator,
            file_digest_map=file_digest_map,
        )
        settings_bytes.append(raw_s)
    pinned_mcp_sha: str | None = None
    mcp_bytes: list[bytes] = []
    for mcp_arg in cli_flag_values(fingerprint.command_argv, ("--mcp-config",)):
        mcp_sha, raw_m = _pin_cli_config_flag(
            mcp_arg,
            flag="--mcp-config",
            validator=mcp_validator,
            file_digest_map=file_digest_map,
        )
        if pinned_mcp_sha is not None and mcp_sha != pinned_mcp_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "conflicting --mcp-config files")
        pinned_mcp_sha = mcp_sha
        mcp_bytes.append(raw_m)
    return pinned_mcp_sha, tuple(settings_bytes), tuple(mcp_bytes)


def _seal_receipt_validated_binding(
    *,
    fingerprint: ReviewProfileFingerprint,
    receipt: ReviewHostReceipt,
    executable_path: Path,
    executable_sha256: str,
    authorized_env: Mapping[str, str] | None,
    pinned_files: tuple[tuple[Path, str], ...],
    expected_mcp_config_sha256: str | None,
    settings_bytes_list: tuple[bytes, ...],
    mcp_config_bytes_list: tuple[bytes, ...],
    profile_config_base_items: tuple[tuple[str, JsonValue], ...],
    isolated_home_root: Path | None = None,
    isolate_scratch_home: bool = False,
) -> AuthorizedProfileBinding:
    """Validate receipt, pinned CLI files, and derived digest before sealing ``AuthorizedProfileBinding``."""
    if not isinstance(receipt, ReviewHostReceipt) or receipt.compute_digest() != receipt.receipt_digest:
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt digest invalid")
    if receipt.fingerprint.profile_config_digest != fingerprint.profile_config_digest:
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt profile_config_digest mismatch")
    if receipt.fingerprint.recipient_profile.segment_key() != fingerprint.recipient_profile.segment_key():
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt recipient_profile mismatch")
    if (
        fingerprint.os_name != receipt.fingerprint.os_name
        or fingerprint.host_version != receipt.fingerprint.host_version
        or fingerprint.harness_id != receipt.fingerprint.harness_id
        or fingerprint.recipient_profile.harness_id != fingerprint.harness_id
        or not fingerprint.recipient_profile.is_complete
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt fingerprint mismatch or incomplete recipient")
    validate_cli_value_flags(fingerprint.command_argv)
    if not fingerprint.command_argv or any(is_placeholder_argv_token(t) for t in fingerprint.command_argv):
        raise BrainError(ErrorCode.INVALID_INPUT, "runtime command_argv missing or contains placeholder")
    if not match_receipt_command_argv(receipt.fingerprint.command_argv, fingerprint.command_argv):
        raise BrainError(ErrorCode.INVALID_INPUT, "receipt command_argv mismatch")
    for cli_model in cli_flag_values(fingerprint.command_argv, ("-m", "--model")):
        if (
            not cli_model.strip()
            or digest_bytes(cli_model.strip().encode("utf-8")) != fingerprint.recipient_profile.model_config_digest
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "command_argv -m model disagrees with recipient_profile")
    resolved_exe, exe_bytes = resolve_pinned_file_and_bytes(
        Path(fingerprint.command_argv[0]),
        error_msg="executable command_argv[0] must be a non-symlink absolute regular file",
    )
    if resolved_exe != executable_path.resolve(strict=True) or digest_bytes(exe_bytes) != executable_sha256:
        raise BrainError(ErrorCode.INVALID_INPUT, "executable identity mismatch during binding seal")
    pinned_map: dict[Path, str] = {}
    for pf_path, pf_sha in pinned_files:
        resolved_pf, pf_bytes = resolve_pinned_file_and_bytes(pf_path, error_msg="pinned_files entry invalid")
        if digest_bytes(pf_bytes) != pf_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
        if resolved_pf in pinned_map and pinned_map[resolved_pf] != pf_sha:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned file digest mismatch")
        pinned_map[resolved_pf] = pf_sha
    settings_flags = cli_flag_values(fingerprint.command_argv, ("--settings",))
    if len(settings_bytes_list) != len(settings_flags):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing --settings bytes for binding seal")
    for settings_arg, s_bytes in zip(settings_flags, settings_bytes_list, strict=True):
        if not settings_arg.strip():
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid --settings file")
        s_res, disk_s = resolve_pinned_file_and_bytes(Path(settings_arg), error_msg="invalid --settings file")
        if s_res not in pinned_map or s_bytes != disk_s or digest_bytes(s_bytes) != pinned_map[s_res]:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing or mismatched --settings file in pinned_files")
        if check_settings_file_binding(s_res, fingerprint, raw_bytes=s_bytes) is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid --settings file for recipient binding")
    mcp_flags = cli_flag_values(fingerprint.command_argv, ("--mcp-config",))
    if len(mcp_config_bytes_list) != len(mcp_flags):
        raise BrainError(ErrorCode.INVALID_INPUT, "missing --mcp-config bytes for binding seal")
    if not mcp_flags and expected_mcp_config_sha256 is not None:
        raise BrainError(ErrorCode.INVALID_INPUT, "unexpected expected_mcp_config_sha256 without --mcp-config")
    for mcp_arg, m_bytes in zip(mcp_flags, mcp_config_bytes_list, strict=True):
        if not mcp_arg.strip():
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid --mcp-config file")
        m_res, disk_m = resolve_pinned_file_and_bytes(Path(mcp_arg), error_msg="invalid --mcp-config file")
        if (
            m_res not in pinned_map
            or m_bytes != disk_m
            or digest_bytes(m_bytes) != pinned_map[m_res]
            or (expected_mcp_config_sha256 is not None and pinned_map[m_res] != expected_mcp_config_sha256)
            or check_mcp_config_bytes_and_path(m_res, expected_mcp_config_sha256, raw_bytes=m_bytes) is not None
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "missing or mismatched --mcp-config file in pinned_files")

    auth_dict: dict[str, str] = {}
    if authorized_env is not None:
        auth_dict = validate_authorized_env_allowlist(authorized_env, harness_id=fingerprint.harness_id)
        sem_err = check_env_mapping_against_recipient(
            auth_dict,
            fingerprint,
            require_complete=(not settings_flags and bool(auth_dict)),
            strict_allowlist=True,
        )
        if sem_err is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, f"authorized_env violates recipient binding: {sem_err}")
        codex_home = lookup_case_insensitive(auth_dict, "CODEX_HOME")
        if codex_home is not None:
            if fingerprint.harness_id != "codex" or fingerprint.recipient_profile.account_digest == "unknown":
                raise BrainError(ErrorCode.INVALID_INPUT, "CODEX_HOME violates recipient binding")
            allow_auth = codex_allows_auth_json(
                fingerprint.harness_id,
                fingerprint.recipient_profile.account_digest,
                auth_dict,
            )
            validate_clean_codex_home_dir(Path(codex_home), allow_auth_json=allow_auth)
            if allow_auth:
                auth_res, auth_bytes = resolve_pinned_file_and_bytes(
                    Path(codex_home) / "auth.json",
                    error_msg="invalid CODEX_HOME auth.json",
                )
                if (
                    auth_res not in pinned_map
                    or digest_bytes(auth_bytes) != pinned_map[auth_res]
                    or extract_codex_account_digest_bytes(auth_bytes) != fingerprint.recipient_profile.account_digest
                ):
                    raise BrainError(
                        ErrorCode.INVALID_INPUT,
                        "CODEX_HOME auth.json missing from pinned_files or mismatched",
                    )
    base_dict = dict(profile_config_base_items) if profile_config_base_items else None
    validated_base = validate_profile_config_base(
        base_dict,
        harness_id=fingerprint.harness_id,
        command_argv=fingerprint.command_argv,
        authorized_env=auth_dict if authorized_env is not None else None,
    )
    if validated_base != profile_config_base_items:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_base mismatch during binding seal")
    effective_iso = bool(isolate_scratch_home or isolated_home_root is not None)
    stripped_auth = strip_codex_home_override(auth_dict) if (effective_iso and authorized_env is not None) else None
    if effective_iso and isolated_home_root is not None and authorized_env is not None:
        concrete_iso = {
            k: str(
                isolated_home_root
                if tok == "<ISOLATED_HOME>"
                else isolated_home_root / tok.removeprefix("<ISOLATED_HOME>/")
            )
            for k, tok in isolated_home_placeholder_mapping(fingerprint.harness_id).items()
        }
        digest_auth_env: dict[str, str] | None = {**concrete_iso, **(stripped_auth or {})}
    else:
        digest_auth_env = stripped_auth if (effective_iso and authorized_env is not None) else (
            auth_dict if authorized_env is not None else None
        )
    derived_cfg = derive_profile_config_digest(
        harness_id=fingerprint.harness_id,
        command_argv=fingerprint.command_argv,
        executable_path=resolved_exe,
        executable_sha256=executable_sha256,
        settings_bytes_list=settings_bytes_list,
        mcp_config_bytes_list=mcp_config_bytes_list,
        authorized_env=digest_auth_env,
        isolated_home_root=isolated_home_root,
        use_isolated_home_placeholders=(effective_iso and isolated_home_root is None),
        profile_config_base=dict(profile_config_base_items) if profile_config_base_items else None,
    )
    if derived_cfg != fingerprint.profile_config_digest or derived_cfg != receipt.fingerprint.profile_config_digest:
        raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_digest mismatch against executable and config")

    fp_digest = fingerprint.compute_digest()
    auth_env_digest = canonical_env_digest(auth_dict)
    seal_mac = _compute_seal_mac(
        fingerprint_digest=fp_digest,
        profile_config_digest=fingerprint.profile_config_digest,
        executable_path=resolved_exe,
        executable_sha256=executable_sha256,
        authorized_env_digest=auth_env_digest,
        receipt_digest=receipt.receipt_digest,
        pinned_files=pinned_files,
        expected_mcp_config_sha256=expected_mcp_config_sha256,
        profile_config_base_items=profile_config_base_items,
        isolate_scratch_home=effective_iso,
    )
    return AuthorizedProfileBinding(
        fingerprint_digest=fp_digest,
        profile_config_digest=fingerprint.profile_config_digest,
        executable_path=resolved_exe,
        executable_sha256=executable_sha256,
        authorized_env_digest=auth_env_digest,
        receipt_digest=receipt.receipt_digest,
        pinned_files=pinned_files,
        expected_mcp_config_sha256=expected_mcp_config_sha256,
        profile_config_base_items=profile_config_base_items,
        isolate_scratch_home=effective_iso,
        _seal=_BINDING_SEAL,
        _seal_mac=seal_mac,
    )


def compute_executable_bound_config_digest(
    base_config: Mapping[str, JsonValue],
    *,
    executable_path: Path,
    executable_sha256: str,
) -> str:
    """Compute canonical ``profile_config_digest`` pinning non-secret config plus resolved exe path and bytes."""
    resolved = executable_path.resolve(strict=True)
    payload: dict[str, JsonValue] = {
        **base_config,
        "executable_path_sha256": digest_bytes(str(resolved).encode("utf-8")),
        "executable_sha256": executable_sha256,
    }
    return digest_bytes(canonical_json(payload))


def open_pinned_readonly_bytes(
    file_path: Path,
    *,
    failure_reason: str,
    stack: contextlib.ExitStack,
) -> tuple[Path, bytes]:
    """Open and lock regular file with Win32 share-read handle (or verified regular read on non-win32)."""
    if not is_pinned_regular_file(file_path):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    try:
        resolved = file_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    if not is_pinned_regular_file(resolved):
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
    if not USE_WIN32_HANDLES:
        try:
            return resolved, resolved.read_bytes()
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    try:
        raw_h = win_open_pinned_readonly_file(resolved)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc
    stack.callback(win_close_handle, raw_h)
    try:
        cid = win_physical_id_or_raise(raw_h, resolved)
        if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
            raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
        return resolved, win_read_handle_bytes(raw_h)
    except (OSError, BrainError) as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, failure_reason) from exc


@contextlib.contextmanager
def pin_readonly_files_for_launch(
    expected_files: Mapping[Path, str] | Sequence[tuple[Path, str]],
    *,
    failure_reason: str = "pinned_config_drifted",
) -> Iterator[None]:
    """Hold non-writable/non-deletable Win32 read handles on expected files across child launch."""
    items: Sequence[tuple[Path, str]] = (
        tuple(expected_files.items()) if isinstance(expected_files, Mapping) else tuple(expected_files)
    )
    with contextlib.ExitStack() as stack:
        for file_path, expected_sha in items:
            _, raw_bytes = open_pinned_readonly_bytes(file_path, failure_reason=failure_reason, stack=stack)
            if digest_bytes(raw_bytes) != expected_sha:
                raise BrainError(ErrorCode.INVALID_INPUT, failure_reason)
        yield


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


__all__ = [
    "AuthorizedProfileBinding",
    "VerifiedReviewOutput",
    "compute_executable_bound_config_digest",
    "is_placeholder_argv_token",
    "match_receipt_command_argv",
    "open_pinned_readonly_bytes",
    "pin_readonly_files_for_launch",
    "read_verified_run_output",
    "verify_binding_seal",
]
