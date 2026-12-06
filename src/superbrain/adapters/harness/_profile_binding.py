"""Executable, environment, and output cryptographic binding helpers for GuardedReviewRunner (SP4-0)."""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from superbrain.adapters.harness._env_isolation import reject_case_variant_duplicates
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
    "OPENAI_MODEL",
    "CLAUDE_MODEL",
    "CODEX_MODEL",
)
_STATIC_PLACEHOLDERS = frozenset({"<EMPTY_MCP_JSON>", "<ISOLATED_SETTINGS_JSON>", "<INPUT_DIR>", "<SCRATCH_OUTPUT>"})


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
    pinned_files: tuple[tuple[Path, str], ...] = ()
    receipt_digest: str | None = None
    expected_mcp_config_sha256: str | None = None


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
    if rcpt_tok == "<REPO_VENV_PYTHON>":
        return _is_pinned_regular_file(run_path) and run_path.resolve(strict=True) == Path(sys.executable).resolve()
    if rcpt_tok.startswith("<REPO_ROOT>/"):
        rel = rcpt_tok[len("<REPO_ROOT>/") :]
        repo_root = Path(__file__).resolve().parents[4]
        expected = (repo_root / rel).resolve()
        return (
            _is_pinned_regular_file(run_path)
            and expected.is_relative_to(repo_root.resolve())
            and run_path.resolve(strict=True) == expected
        )
    if rcpt_tok.startswith("<USER_HOME>/"):
        rel = rcpt_tok[len("<USER_HOME>/") :]
        try:
            home_dir = Path.home().resolve()
        except RuntimeError:
            return False
        expected = (home_dir / rel).resolve()
        return (
            _is_pinned_regular_file(run_path)
            and expected.is_relative_to(home_dir)
            and run_path.resolve(strict=True) == expected
        )
    if rcpt_tok in {"<EMPTY_MCP_JSON>", "<ISOLATED_SETTINGS_JSON>"}:
        return _is_pinned_regular_file(run_path)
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


def _check_mcp_config_file(mcp_path: Path, profile_binding: AuthorizedProfileBinding | None) -> str | None:
    if not _is_pinned_regular_file(mcp_path):
        return "pinned_config_drifted"
    try:
        raw = mcp_path.read_bytes()
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "pinned_config_drifted"
    if not isinstance(parsed, Mapping) or set(parsed) != {"mcpServers"} or parsed["mcpServers"] != {}:
        return "pinned_config_drifted"
    if (
        profile_binding is not None
        and profile_binding.expected_mcp_config_sha256 is not None
        and digest_bytes(raw) != profile_binding.expected_mcp_config_sha256
    ):
        return "pinned_config_drifted"
    return None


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
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in env_sec.items()):
        return "recipient_env_mismatch"
    return _check_env_mapping_against_recipient(
        {str(k): str(v) for k, v in env_sec.items()},
        fp,
        require_complete=(fp.harness_id == "claude-code"),
    )


def _check_env_mapping_against_recipient(
    env_map: Mapping[str, str],
    fp: ReviewProfileFingerprint,
    *,
    require_complete: bool = False,
) -> str | None:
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
        if not _is_pinned_regular_file(auth_file):
            return "recipient_env_mismatch"
        if _extract_codex_account_digest(auth_file) != rp.account_digest:
            return "recipient_env_mismatch"
    elif require_complete and fp.harness_id == "codex" and openai_key is None:
        return "recipient_env_mismatch"

    return None


def build_authorized_profile_binding(
    *,
    fingerprint: ReviewProfileFingerprint,
    receipt: ReviewHostReceipt | None = None,
    profile_config_base: Mapping[str, JsonValue] | None = None,
    expected_executable_sha256: str | None = None,
    authorized_env: Mapping[str, str] | None = None,
    pinned_files: Mapping[Path, str] | Sequence[tuple[Path, str]] = (),
) -> AuthorizedProfileBinding:
    """Create a receipt-anchored cryptographic binding over ``fingerprint``, executable, config files, and env."""
    if not fingerprint.command_argv or any(is_placeholder_argv_token(t) for t in fingerprint.command_argv):
        raise BrainError(ErrorCode.INVALID_INPUT, "runtime command_argv must contain concrete paths")
    if profile_config_base is None and expected_executable_sha256 is None:
        raise BrainError(
            ErrorCode.INVALID_INPUT,
            "profile binding requires receipt anchor (profile_config_base or expected_executable_sha256)",
        )
    exe_path = Path(fingerprint.command_argv[0])
    if not _is_pinned_regular_file(exe_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "executable command_argv[0] must be a non-symlink absolute file")
    resolved_exe = exe_path.resolve(strict=True)
    if not _is_pinned_regular_file(resolved_exe):
        raise BrainError(ErrorCode.INVALID_INPUT, "resolved executable must be a non-symlink regular file")
    exe_sha = digest_bytes(resolved_exe.read_bytes())
    if expected_executable_sha256 is not None and exe_sha != expected_executable_sha256:
        raise BrainError(ErrorCode.INVALID_INPUT, "executable digest mismatch against expected receipt anchor")
    if profile_config_base is not None:
        derived_cfg = compute_executable_bound_config_digest(
            profile_config_base,
            executable_path=resolved_exe,
            executable_sha256=exe_sha,
        )
        if derived_cfg != fingerprint.profile_config_digest:
            raise BrainError(ErrorCode.INVALID_INPUT, "profile_config_digest mismatch against executable and config")
    if receipt is not None:
        if receipt.compute_digest() != receipt.receipt_digest:
            raise BrainError(ErrorCode.INVALID_INPUT, "receipt digest invalid")
        if receipt.fingerprint.profile_config_digest != fingerprint.profile_config_digest:
            raise BrainError(ErrorCode.INVALID_INPUT, "receipt profile_config_digest mismatch")
        if not match_receipt_command_argv(receipt.fingerprint.command_argv, fingerprint.command_argv):
            raise BrainError(ErrorCode.INVALID_INPUT, "receipt command_argv mismatch")
        if receipt.fingerprint.recipient_profile.segment_key() != fingerprint.recipient_profile.segment_key():
            raise BrainError(ErrorCode.INVALID_INPUT, "receipt recipient_profile mismatch")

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

    pinned_mcp_sha: str | None = None
    file_digest_map = dict(normalized_files)
    for mcp_arg in _cli_flag_values(fingerprint.command_argv, ("--mcp-config",)):
        mcp_resolved = Path(mcp_arg).resolve(strict=True)
        if mcp_resolved in file_digest_map:
            pinned_mcp_sha = file_digest_map[mcp_resolved]

    cleaned_auth: dict[str, str] = {}
    if authorized_env is not None:
        cleaned_auth = reject_case_variant_duplicates(authorized_env)
        has_settings = bool(_cli_flag_values(fingerprint.command_argv, ("--settings",)))
        sem_err = _check_env_mapping_against_recipient(
            cleaned_auth,
            fingerprint,
            require_complete=(not has_settings and bool(cleaned_auth)),
        )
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
        profile_config_digest=fingerprint.profile_config_digest,
        executable_path=resolved_exe,
        executable_sha256=exe_sha,
        authorized_env_digest=_canonical_env_digest(cleaned_auth),
        pinned_files=tuple(normalized_files),
        receipt_digest=receipt.receipt_digest if receipt is not None else None,
        expected_mcp_config_sha256=pinned_mcp_sha,
    )


def verify_runtime_executable_and_binding(
    *,
    current_fingerprint: ReviewProfileFingerprint,
    authorized_env: Mapping[str, str],
    profile_binding: AuthorizedProfileBinding | None,
    is_custom_spawn: bool,
    receipt: ReviewHostReceipt | None = None,
) -> str | None:
    """Return static fail-closed reason code if runtime executable or env drifts from verified profile."""
    if not current_fingerprint.command_argv or any(
        is_placeholder_argv_token(t) for t in current_fingerprint.command_argv
    ):
        return "unpinned_executable"

    if profile_binding is not None or not is_custom_spawn:
        argv0_path = Path(current_fingerprint.command_argv[0])
        if not _is_pinned_regular_file(argv0_path):
            return "unpinned_executable"

    if (authorized_env or not is_custom_spawn) and profile_binding is None:
        return "unverified_profile_binding"

    if profile_binding is not None:
        if profile_binding.fingerprint_digest != current_fingerprint.compute_digest():
            return "profile_binding_mismatch"
        if profile_binding.profile_config_digest != current_fingerprint.profile_config_digest:
            return "profile_binding_mismatch"
        if receipt is not None and profile_binding.receipt_digest is not None:
            if profile_binding.receipt_digest != receipt.receipt_digest:
                return "profile_binding_mismatch"
        if _canonical_env_digest(authorized_env) != profile_binding.authorized_env_digest:
            return "profile_binding_mismatch"
        try:
            argv0_resolved = Path(current_fingerprint.command_argv[0]).resolve(strict=True)
            bound_resolved = profile_binding.executable_path.resolve(strict=True)
        except OSError:
            return "executable_digest_mismatch"
        if argv0_resolved != bound_resolved or not _is_pinned_regular_file(argv0_resolved):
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

    settings_flags = _cli_flag_values(current_fingerprint.command_argv, ("--settings",))
    for settings_arg in settings_flags:
        settings_err = _check_settings_file_binding(Path(settings_arg), current_fingerprint)
        if settings_err is not None:
            return settings_err

    for mcp_arg in _cli_flag_values(current_fingerprint.command_argv, ("--mcp-config",)):
        mcp_err = _check_mcp_config_file(Path(mcp_arg), profile_binding)
        if mcp_err is not None:
            return mcp_err

    if authorized_env:
        env_err = _check_env_mapping_against_recipient(
            authorized_env,
            current_fingerprint,
            require_complete=(not settings_flags),
        )
        if env_err is not None:
            return env_err

    return None


@contextlib.contextmanager
def pin_and_verify_executable_for_spawn(exe_path: Path, expected_sha256: str) -> Iterator[None]:
    """Hold non-writable/non-deletable Win32 read handle across SHA-256 verification and child launch."""
    if not _is_pinned_regular_file(exe_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch")
    try:
        resolved = exe_path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch") from exc
    if not USE_WIN32_HANDLES:
        try:
            raw_posix = resolved.read_bytes()
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch") from exc
        if digest_bytes(raw_posix) != expected_sha256:
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch")
        yield
        return
    raw_h = win_open_pinned_readonly_file(resolved)
    try:
        cid = win_physical_id_or_raise(raw_h, resolved)
        if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch")
        raw_bytes = win_read_handle_bytes(raw_h)
        if digest_bytes(raw_bytes) != expected_sha256:
            raise BrainError(ErrorCode.INVALID_INPUT, "executable_digest_mismatch")
        yield
    finally:
        win_close_handle(raw_h)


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
