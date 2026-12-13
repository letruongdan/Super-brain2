"""O9 host receipt verification and deadline detail-code validators (SP4-0)."""

from __future__ import annotations

import contextlib
import math
import os
import secrets
import sys
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path

from superbrain.adapters.harness._env_isolation import reject_case_variant_duplicates
from superbrain.adapters.harness._profile_binding import (
    AuthorizedProfileBinding,
    build_authorized_profile_binding,
    derive_profile_config_digest,
    is_placeholder_argv_token,
    match_receipt_command_argv,
)
from superbrain.adapters.harness._profile_config_checks import (
    _ALLOWED_SETTINGS_ENV_KEYS,
    check_env_mapping_against_recipient,
    check_mcp_config_bytes_and_path,
    check_settings_file_binding,
    cli_flag_values,
    is_pinned_regular_file,
    resolve_pinned_file_and_bytes,
)
from superbrain.adapters.harness._scratch_pin import is_reparse_or_symlink, is_valid_non_symlink_dir, strict_json_loads
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.ports.skill_review import (
    REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
)

REQUIRED_O9_PROBES: tuple[O9ProbeKind, ...] = tuple(O9ProbeKind)
_MAX_FUTURE_SKEW_S = 60.0


def _parse_utc_iso(value: str) -> datetime | None:
    if not value.endswith("Z"):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _is_valid_win32_deadline_detail(detail_code: str) -> bool:
    prefix = "ok_win32_job_resumed_contained_n"
    if not detail_code.startswith(prefix):
        return False
    suffix = detail_code[len(prefix) :]
    return suffix.isdigit() and int(suffix) >= 1


def verify_review_host_receipt(
    receipt: ReviewHostReceipt | None,
    *,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str],
    accepted_build_digests: AbstractSet[str] | None = None,
    allow_fixture: bool = False,
    now: datetime | None = None,
    max_age_s: float | None = None,
) -> ReviewProfileVerdict:
    """Fail-closed verification of O9 receipt integrity, channel trust, recipient completeness, and drift."""
    if receipt is None:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_missing")
    if receipt.schema_version != REVIEW_HOST_RECEIPT_SCHEMA_VERSION:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "schema_version_mismatch")
    if receipt.compute_digest() != receipt.receipt_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "invalid_receipt_digest")
    if not allow_fixture and receipt.receipt_kind is not ReviewReceiptKind.NATIVE:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "fixture_receipt_not_allowed")
    if receipt.observer_channel_id not in registered_observer_channels:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "observer_channel_unregistered")
    if not accepted_build_digests or receipt.build_digest not in accepted_build_digests:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "untrusted_build_digest")
    if (
        not receipt.fingerprint.recipient_profile.is_complete
        or not current_fingerprint.recipient_profile.is_complete
    ):
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "incomplete_recipient_profile")

    rfp = receipt.fingerprint
    if rfp.os_name != current_fingerprint.os_name:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "os_changed")
    if rfp.harness_id != current_fingerprint.harness_id:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "harness_changed")
    if rfp.host_version != current_fingerprint.host_version:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "host_version_changed")
    if not match_receipt_command_argv(rfp.command_argv, current_fingerprint.command_argv):
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "command_argv_changed")
    if rfp.profile_config_digest != current_fingerprint.profile_config_digest:
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "profile_config_digest_changed")
    if rfp.recipient_profile.segment_key() != current_fingerprint.recipient_profile.segment_key():
        return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "recipient_profile_changed")

    if max_age_s is not None:
        if (
            isinstance(max_age_s, bool)
            or not math.isfinite(max_age_s)
            or max_age_s <= 0
            or now is None
            or now.tzinfo is None
        ):
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        observed_dt = _parse_utc_iso(receipt.observed_at)
        if observed_dt is None:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")
        age_s = (now.astimezone(UTC) - observed_dt).total_seconds()
        if age_s < -_MAX_FUTURE_SKEW_S or age_s > max_age_s:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "receipt_expired")

    by_kind: dict[O9ProbeKind, O9ProbeObservation] = {}
    for probe in receipt.probes:
        if probe.probe_kind in by_kind:
            return ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "duplicate_probe")
        by_kind[probe.probe_kind] = probe

    missing = tuple(kind for kind in REQUIRED_O9_PROBES if kind not in by_kind)
    if missing:
        return ReviewProfileVerdict(
            ReviewProfileState.UNKNOWN,
            "missing_required_probes",
            missing_probes=missing,
        )

    failed = tuple(
        kind
        for kind in REQUIRED_O9_PROBES
        if not by_kind[kind].passed
        or (
            kind is O9ProbeKind.DEADLINE_CLEANUP
            and rfp.os_name == "win32"
            and not _is_valid_win32_deadline_detail(by_kind[kind].detail_code)
        )
    )
    if failed:
        return ReviewProfileVerdict(
            ReviewProfileState.UNSUPPORTED,
            "probe_failed",
            failed_probes=failed,
        )

    return ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified")


def _ensure_non_symlink_stage_dir(stage_dir: Path) -> bool:
    parent = stage_dir.parent
    if not is_valid_non_symlink_dir(parent) or is_reparse_or_symlink(stage_dir):
        return False
    try:
        stage_dir.mkdir(parents=False, exist_ok=True)
    except OSError:
        return False
    return is_valid_non_symlink_dir(stage_dir)


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False
    if target_path.exists():
        if not is_pinned_regular_file(target_path):
            return False
        try:
            if target_path.read_bytes() == payload:
                return True
        except OSError:
            return False
    tmp_path = target_path.parent / f".{target_path.name}.{secrets.token_hex(6)}.tmp"
    try:
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            view, written = memoryview(payload), 0
            while written < len(view):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError("short write")
                written += n
        finally:
            os.close(fd)
        os.replace(tmp_path, target_path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        return False
    return is_pinned_regular_file(target_path) and digest_bytes(target_path.read_bytes()) == digest_bytes(payload)


def _build_openrouter_claude_settings_bytes(fp: ReviewProfileFingerprint) -> bytes | None:
    settings_path = Path.home() / ".claude" / "settings.json"
    if not is_pinned_regular_file(settings_path):
        return None
    try:
        parsed = strict_json_loads(settings_path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, Mapping) or not isinstance(parsed.get("env"), Mapping):
        return None
    env_sec = parsed["env"]
    if not isinstance(env_sec, Mapping):
        return None
    if not all(isinstance(k, str) and isinstance(v, str) and "\x00" not in v for k, v in env_sec.items()):
        return None
    try:
        cleaned = reject_case_variant_duplicates({str(k): str(v) for k, v in env_sec.items()})
    except BrainError:
        return None
    if any(k != k.strip() or k.upper() not in _ALLOWED_SETTINGS_ENV_KEYS for k in cleaned):
        return None
    if (
        check_env_mapping_against_recipient(
            cleaned, fp, require_complete=(fp.harness_id == "claude-code"), strict_allowlist=True
        )
        is not None
    ):
        return None
    return canonical_json({"env": cleaned})


def _resolve_rooted_placeholder_path(token: str) -> Path | None:
    try:
        if token == "<REPO_VENV_PYTHON>":
            return Path(sys.executable)
        if token.startswith("<REPO_ROOT>/"):
            rel = token[len("<REPO_ROOT>/") :]
            repo_root = Path(__file__).resolve().parents[4]
            cand = (repo_root / rel).resolve()
            return cand if cand.is_relative_to(repo_root.resolve()) else None
        if token.startswith("<USER_HOME>/"):
            rel = token[len("<USER_HOME>/") :]
            home_dir = Path.home().resolve()
            cand = (home_dir / rel).resolve()
            return cand if cand.is_relative_to(home_dir) else None
    except (OSError, RuntimeError):
        return None
    return None


def resolve_pinned_receipt_executable(command_argv: tuple[str, ...]) -> Path | None:
    """Resolve and pin ``command_argv[0]`` from a verified O9 receipt without consulting ``PATH``."""
    if not command_argv:
        return None
    cmd0 = command_argv[0]
    if is_placeholder_argv_token(cmd0):
        exe_path = _resolve_rooted_placeholder_path(cmd0)
    else:
        exe_path = Path(cmd0)
    if exe_path is None or not is_pinned_regular_file(exe_path):
        return None
    try:
        exe_res = exe_path.resolve(strict=True)
    except OSError:
        return None
    return exe_res if is_pinned_regular_file(exe_res) else None


def resolve_o9_runtime_command_argv(
    fp: ReviewProfileFingerprint,
    *,
    stage_dir: Path,
) -> tuple[str, ...] | None:
    """Materialize concrete O9 runtime argv and validate config digest/recipient binding."""
    exe_res = resolve_pinned_receipt_executable(fp.command_argv)
    if exe_res is None:
        return None
    tokens = list(fp.command_argv)
    tokens[0] = str(exe_res)
    has_cfg_or_placeholder = any(is_placeholder_argv_token(t) for t in fp.command_argv)
    settings_bytes_list: list[bytes] = []
    mcp_bytes_list: list[bytes] = []
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        prev = tokens[idx - 1]
        if tok == "<ISOLATED_SETTINGS_JSON>" or tok.startswith("--settings=<ISOLATED_SETTINGS_JSON>"):
            s_bytes = _build_openrouter_claude_settings_bytes(fp)
            s_path = stage_dir / "settings.json"
            if s_bytes is None or not _stage_pinned_regular_file(s_path, s_bytes):
                return None
            tokens[idx] = str(s_path) if tok == "<ISOLATED_SETTINGS_JSON>" else f"--settings={s_path}"
            settings_bytes_list.append(s_bytes)
            has_cfg_or_placeholder = True
        elif tok == "<EMPTY_MCP_JSON>" or tok.startswith("--mcp-config=<EMPTY_MCP_JSON>"):
            m_bytes = b'{"mcpServers":{}}'
            m_path = stage_dir / "empty_mcp.json"
            if not _stage_pinned_regular_file(m_path, m_bytes):
                return None
            tokens[idx] = str(m_path) if tok == "<EMPTY_MCP_JSON>" else f"--mcp-config={m_path}"
            mcp_bytes_list.append(m_bytes)
            has_cfg_or_placeholder = True
        elif is_placeholder_argv_token(tok):
            resolved_p = _resolve_rooted_placeholder_path(tok)
            if resolved_p is None or not is_pinned_regular_file(resolved_p):
                return None
            tokens[idx] = str(resolved_p.resolve(strict=True))
            has_cfg_or_placeholder = True
        elif prev == "--settings" or tok.startswith("--settings="):
            raw_p = Path(tok if prev == "--settings" else tok.split("=", 1)[1])
            try:
                _, raw_b = resolve_pinned_file_and_bytes(raw_p, error_msg="invalid --settings")
            except BrainError:
                return None
            if check_settings_file_binding(raw_p, fp, raw_bytes=raw_b) is not None:
                return None
            settings_bytes_list.append(raw_b)
            has_cfg_or_placeholder = True
        elif prev == "--mcp-config" or tok.startswith("--mcp-config="):
            raw_p = Path(tok if prev == "--mcp-config" else tok.split("=", 1)[1])
            try:
                _, raw_b = resolve_pinned_file_and_bytes(raw_p, error_msg="invalid --mcp-config")
            except BrainError:
                return None
            if check_mcp_config_bytes_and_path(raw_p, None, raw_bytes=raw_b) is not None:
                return None
            mcp_bytes_list.append(raw_b)
            has_cfg_or_placeholder = True
        idx += 1

    concrete_argv = tuple(tokens)
    if not match_receipt_command_argv(fp.command_argv, concrete_argv):
        return None
    if has_cfg_or_placeholder:
        try:
            exe_sha = digest_bytes(exe_res.read_bytes())
        except OSError:
            return None
        matched_digest = False
        for use_iso in (True, False):
            try:
                cand_dig = derive_profile_config_digest(
                    harness_id=fp.harness_id,
                    command_argv=concrete_argv,
                    executable_path=exe_res,
                    executable_sha256=exe_sha,
                    settings_bytes_list=tuple(settings_bytes_list),
                    mcp_config_bytes_list=tuple(mcp_bytes_list),
                    use_isolated_home_placeholders=use_iso,
                )
            except BrainError:
                continue
            if cand_dig == fp.profile_config_digest:
                matched_digest = True
                break
        if not matched_digest:
            return None
    return concrete_argv


def build_default_o9_profile_binding(
    receipt: ReviewHostReceipt,
    fingerprint: ReviewProfileFingerprint,
) -> AuthorizedProfileBinding | None:
    """Construct a sealed ``AuthorizedProfileBinding`` for concrete O9 daemon execution, or ``None``."""
    if not fingerprint.command_argv or any(is_placeholder_argv_token(t) for t in fingerprint.command_argv):
        return None
    exe_path = Path(fingerprint.command_argv[0])
    if not is_pinned_regular_file(exe_path):
        return None
    try:
        exe_res = exe_path.resolve(strict=True)
        exe_sha = digest_bytes(exe_res.read_bytes())
        pinned_files: list[tuple[Path, str]] = [(exe_res, exe_sha)]
        settings_bytes: list[bytes] = []
        mcp_bytes: list[bytes] = []
        for s_arg in cli_flag_values(fingerprint.command_argv, ("--settings",)):
            s_res, s_raw = resolve_pinned_file_and_bytes(Path(s_arg), error_msg="invalid --settings")
            pinned_files.append((s_res, digest_bytes(s_raw)))
            settings_bytes.append(s_raw)
        for m_arg in cli_flag_values(fingerprint.command_argv, ("--mcp-config",)):
            m_res, m_raw = resolve_pinned_file_and_bytes(Path(m_arg), error_msg="invalid --mcp-config")
            pinned_files.append((m_res, digest_bytes(m_raw)))
            mcp_bytes.append(m_raw)
    except (BrainError, OSError):
        return None
    use_iso: bool | None = None
    for cand_iso in (True, False):
        try:
            dig = derive_profile_config_digest(
                harness_id=fingerprint.harness_id,
                command_argv=fingerprint.command_argv,
                executable_path=exe_res,
                executable_sha256=exe_sha,
                settings_bytes_list=tuple(settings_bytes),
                mcp_config_bytes_list=tuple(mcp_bytes),
                use_isolated_home_placeholders=cand_iso,
            )
        except BrainError:
            continue
        if dig == fingerprint.profile_config_digest:
            use_iso = cand_iso
            break
    if use_iso is None:
        return None
    try:
        return build_authorized_profile_binding(
            fingerprint=fingerprint,
            receipt=receipt,
            expected_executable_sha256=exe_sha,
            pinned_files=tuple(pinned_files),
            isolate_scratch_home=use_iso,
        )
    except BrainError:
        return None


_CLAUDE_REVIEW_SCHEMA_SUFFIX = (
    "\n\nRespond ONLY with one valid raw JSON object (no markdown fences, no commentary, no extra top-level keys) "
    'matching schema_version="skill_review_output_v1":\n'
    '- Either {"schema_version":"skill_review_output_v1","outcome":"no_candidate","cost_usd":"0.01"}\n'
    '- Or {"schema_version":"skill_review_output_v1","outcome":"candidate","candidate":{"kind":"draft",'
    '"title":"<concise title>","when_to_use":"<when>","procedure":"<steps>","pitfalls":"<pitfalls>",'
    '"verification":"<how to verify>","tags":["<tag>"],"adopt":false},"cost_usd":"0.01"}'
)


def _format_runtime_review_prompt(harness_id: str, prompt_text: str) -> str:
    """Append strict ``skill_review_output_v1`` instructions for real headless ``claude-code`` spawns."""
    if harness_id != "claude-code" or not prompt_text.lstrip().startswith("{"):
        return prompt_text
    try:
        parsed = strict_json_loads(prompt_text)
    except ValueError:
        return prompt_text
    if isinstance(parsed, dict) and parsed.get("schema_version") == "skill_review_input_v1":
        return prompt_text + _CLAUDE_REVIEW_SCHEMA_SUFFIX
    return prompt_text


__all__ = [
    "REQUIRED_O9_PROBES",
    "_format_runtime_review_prompt",
    "_is_valid_win32_deadline_detail",
    "_parse_utc_iso",
    "build_default_o9_profile_binding",
    "resolve_o9_runtime_command_argv",
    "resolve_pinned_receipt_executable",
    "verify_review_host_receipt",
]
