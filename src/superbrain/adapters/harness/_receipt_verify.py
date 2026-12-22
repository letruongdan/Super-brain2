"""O9 host receipt verification and deadline detail-code validators (SP4-0)."""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from superbrain.adapters.harness._claude_account import (
    FIRST_PARTY_BASE_URL,
    FIRST_PARTY_PROVIDER_DIGEST,
    OAUTH_TOKEN_KEY,
    claude_settings_path,
)
from superbrain.adapters.harness._env_isolation import reject_case_variant_duplicates
from superbrain.adapters.harness._o9_config_store import (
    ensure_o9_config_file,
    o9_config_name,
    sweep_o9_config_dir_once,
)
from superbrain.adapters.harness._profile_binding import (
    AuthorizedProfileBinding,
    build_authorized_profile_binding,
    derive_profile_config_digest,
    is_placeholder_argv_token,
    match_receipt_command_argv,
)
from superbrain.adapters.harness._profile_config_checks import (
    _ALLOWED_SETTINGS_ENV_KEYS,
    _BUDGET_ENV_KEYS,
    check_env_mapping_against_recipient,
    check_mcp_config_bytes_and_path,
    check_settings_file_binding,
    cli_flag_values,
    is_pinned_regular_file,
    parse_positive_budget_tokens,
    resolve_pinned_file_and_bytes,
)
from superbrain.adapters.harness._scratch_pin import strict_json_loads
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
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

_ACCOUNT_KEYS = frozenset({OAUTH_TOKEN_KEY, "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL"})
_MAX_ACCOUNT_SETTINGS_BYTES = 64 * 1024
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
    return (
        bool(suffix)
        and suffix.isascii()
        and suffix.isdigit()
        and len(suffix) <= 18
        and any(ch != "0" for ch in suffix)
    )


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


def read_claude_account_settings() -> dict[str, str]:
    """The environment every launch on the owner's Claude account uses: probe, product and M2 read it here only."""
    path = claude_settings_path(FIRST_PARTY_PROVIDER_DIGEST)
    refused = BrainError(ErrorCode.INVALID_INPUT, f"invalid Claude review settings file {path.name}")
    try:
        _, raw = resolve_pinned_file_and_bytes(path, error_msg=refused.message, max_bytes=_MAX_ACCOUNT_SETTINGS_BYTES)
        parsed = strict_json_loads(raw.decode("utf-8"))
        env = parsed["env"] if isinstance(parsed, Mapping) and set(parsed) == {"env"} else None
        if not isinstance(env, Mapping) or not _ACCOUNT_KEYS <= set(env) <= _ACCOUNT_KEYS | _BUDGET_ENV_KEYS:
            raise refused
        values = {str(k): v for k, v in env.items() if isinstance(v, str) and v and v == v.strip() and "\x00" not in v}
        if len(values) != len(env) or values["ANTHROPIC_BASE_URL"] != FIRST_PARTY_BASE_URL:
            raise refused
        for key in _BUDGET_ENV_KEYS & set(values):
            values[key] = str(parse_positive_budget_tokens(values[key], key_name=key))
    except (OSError, ValueError, RecursionError) as exc:
        raise refused from exc
    model = values["ANTHROPIC_MODEL"]
    return {**values, "ANTHROPIC_SMALL_FAST_MODEL": model, "CLAUDE_CODE_SUBAGENT_MODEL": model}


def _build_claude_settings_bytes(fp: ReviewProfileFingerprint) -> bytes | None:
    if fp.recipient_profile.provider_endpoint_digest == FIRST_PARTY_PROVIDER_DIGEST:
        try:
            account_env = read_claude_account_settings()
        except BrainError:
            return None
        if check_env_mapping_against_recipient(account_env, fp, require_complete=True) is not None:
            return None
        return canonical_json({"env": dict(account_env)})
    settings_path = claude_settings_path(fp.recipient_profile.provider_endpoint_digest)
    try:
        _, raw_bytes = resolve_pinned_file_and_bytes(settings_path, error_msg="invalid settings.json")
        parsed = strict_json_loads(raw_bytes.decode("utf-8"))
    except (BrainError, OSError, UnicodeDecodeError, ValueError, RecursionError):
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
        roots = (
            ("<REPO_ROOT>/", Path(__file__).resolve().parents[4]),
            ("<USER_HOME>/", Path.home().resolve()),
        )
        for prefix, base in roots:
            if token.startswith(prefix):
                cand = (base / token[len(prefix) :]).resolve()
                return cand if cand.is_relative_to(base.resolve()) else None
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


@dataclass(frozen=True)
class O9PreparedRuntimeSpec:
    """In-memory digest-verified O9 runtime specification ready for probe and isolated staging."""

    exe_res: Path
    exe_sha: str
    tokens: tuple[str, ...]
    staged_items: tuple[tuple[int, str, bytes, str], ...]


def _match_profile_config_digest_iso(
    fp: ReviewProfileFingerprint,
    command_argv: tuple[str, ...],
    exe_res: Path,
    exe_sha: str,
    settings_bytes_list: tuple[bytes, ...],
    mcp_bytes_list: tuple[bytes, ...],
) -> bool | None:
    for cand_iso in (True, False):
        try:
            dig = derive_profile_config_digest(
                harness_id=fp.harness_id, command_argv=command_argv, executable_path=exe_res,
                executable_sha256=exe_sha, settings_bytes_list=settings_bytes_list,
                mcp_config_bytes_list=mcp_bytes_list, use_isolated_home_placeholders=cand_iso,
            )
        except BrainError:
            continue
        if dig == fp.profile_config_digest:
            return cand_iso
    return None


def verify_o9_runtime_spec(fp: ReviewProfileFingerprint) -> O9PreparedRuntimeSpec | None:
    """Verify O9 executable, source config, and digest before probing or writing any staging files."""
    exe_path = resolve_pinned_receipt_executable(fp.command_argv)
    if exe_path is None:
        return None
    try:
        exe_res, exe_bytes = resolve_pinned_file_and_bytes(exe_path, error_msg="invalid receipt executable")
    except BrainError:
        return None
    exe_sha = digest_bytes(exe_bytes)
    tokens = list(fp.command_argv)
    tokens[0] = str(exe_res)
    staged_items: list[tuple[int, str, bytes, str]] = []
    settings_bytes_list: list[bytes] = []
    mcp_bytes_list: list[bytes] = []
    digest_tokens = list(tokens)
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        prev = tokens[idx - 1]
        if tok == "<ISOLATED_SETTINGS_JSON>" or tok.startswith("--settings=<ISOLATED_SETTINGS_JSON>"):
            s_bytes = _build_claude_settings_bytes(fp)
            if s_bytes is None:
                return None
            prefix = "" if tok == "<ISOLATED_SETTINGS_JSON>" else "--settings="
            staged_items.append((idx, "settings.json", s_bytes, prefix))
            settings_bytes_list.append(s_bytes)
            digest_tokens[idx] = f"{prefix}staged-settings.json"
        elif tok == "<EMPTY_MCP_JSON>" or tok.startswith("--mcp-config=<EMPTY_MCP_JSON>"):
            m_bytes = b'{"mcpServers":{}}'
            prefix = "" if tok == "<EMPTY_MCP_JSON>" else "--mcp-config="
            staged_items.append((idx, "empty_mcp.json", m_bytes, prefix))
            mcp_bytes_list.append(m_bytes)
            digest_tokens[idx] = f"{prefix}staged-empty-mcp.json"
        elif is_placeholder_argv_token(tok):
            resolved_p = _resolve_rooted_placeholder_path(tok)
            if resolved_p is None or not is_pinned_regular_file(resolved_p):
                return None
            res_tok = str(resolved_p.resolve(strict=True))
            tokens[idx] = res_tok
            digest_tokens[idx] = res_tok
        elif (prev == "--settings" or tok.startswith("--settings=")) or (
            prev == "--mcp-config" or tok.startswith("--mcp-config=")
        ):
            is_settings = prev == "--settings" or tok.startswith("--settings=")
            raw_p = Path(tok.split("=", 1)[1] if tok.startswith(("--settings=", "--mcp-config=")) else tok)
            try:
                res_p, raw_b = resolve_pinned_file_and_bytes(raw_p, error_msg="invalid cli config")
            except BrainError:
                return None
            err = (
                check_settings_file_binding(res_p, fp, raw_bytes=raw_b)
                if is_settings
                else check_mcp_config_bytes_and_path(res_p, None, raw_bytes=raw_b)
            )
            if err is not None:
                return None
            (settings_bytes_list if is_settings else mcp_bytes_list).append(raw_b)
        idx += 1

    if (
        _match_profile_config_digest_iso(
            fp, tuple(digest_tokens), exe_res, exe_sha, tuple(settings_bytes_list), tuple(mcp_bytes_list)
        )
        is None
    ):
        return None
    return O9PreparedRuntimeSpec(
        exe_res=exe_res, exe_sha=exe_sha, tokens=tuple(tokens), staged_items=tuple(staged_items)
    )


def materialize_o9_runtime_command_argv(
    fp: ReviewProfileFingerprint,
    spec: O9PreparedRuntimeSpec,
    *,
    config_dir: Path | None,
) -> tuple[str, ...] | None:
    """Point the argv at verified content-addressed O9 config files in ``config_dir`` (written once, reused)."""
    tokens = list(spec.tokens)
    if spec.staged_items:
        if config_dir is None:
            return None
        sweep_o9_config_dir_once(config_dir, frozenset(o9_config_name(item[2]) for item in spec.staged_items))
        for idx, _filename, payload, prefix in spec.staged_items:
            target = ensure_o9_config_file(config_dir, payload)
            if target is None:
                return None
            tokens[idx] = f"{prefix}{target}"
    concrete_argv = tuple(tokens)
    return concrete_argv if match_receipt_command_argv(fp.command_argv, concrete_argv) else None


def resolve_o9_runtime_command_argv(
    fp: ReviewProfileFingerprint,
    *,
    config_dir: Path,
) -> tuple[str, ...] | None:
    """Verify O9 config digest first, then materialize concrete runtime argv against ``config_dir``."""
    spec = verify_o9_runtime_spec(fp)
    if spec is None:
        return None
    return materialize_o9_runtime_command_argv(fp, spec, config_dir=config_dir)


def build_default_o9_profile_binding(
    receipt: ReviewHostReceipt,
    fingerprint: ReviewProfileFingerprint,
) -> AuthorizedProfileBinding | None:
    """Construct a sealed ``AuthorizedProfileBinding`` for concrete O9 daemon execution, or ``None``."""
    if not fingerprint.command_argv or any(is_placeholder_argv_token(t) for t in fingerprint.command_argv):
        return None
    try:
        exe_res, exe_raw = resolve_pinned_file_and_bytes(
            Path(fingerprint.command_argv[0]), error_msg="invalid executable"
        )
        exe_sha = digest_bytes(exe_raw)
        pinned_files: list[tuple[Path, str]] = [(exe_res, exe_sha)]
        settings_bytes: list[bytes] = []
        mcp_bytes: list[bytes] = []
        for flag, dest in (("--settings", settings_bytes), ("--mcp-config", mcp_bytes)):
            for arg in cli_flag_values(fingerprint.command_argv, (flag,)):
                cfg_res, cfg_raw = resolve_pinned_file_and_bytes(Path(arg), error_msg=f"invalid {flag}")
                pinned_files.append((cfg_res, digest_bytes(cfg_raw)))
                dest.append(cfg_raw)
    except BrainError:
        return None
    use_iso = _match_profile_config_digest_iso(
        fingerprint, fingerprint.command_argv, exe_res, exe_sha, tuple(settings_bytes), tuple(mcp_bytes)
    )
    if use_iso is None:
        return None
    try:
        return build_authorized_profile_binding(
            fingerprint=fingerprint, receipt=receipt, expected_executable_sha256=exe_sha,
            pinned_files=tuple(pinned_files), isolate_scratch_home=use_iso,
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
    "O9PreparedRuntimeSpec", "REQUIRED_O9_PROBES", "_format_runtime_review_prompt",
    "_is_valid_win32_deadline_detail", "_parse_utc_iso",
    "build_default_o9_profile_binding", "materialize_o9_runtime_command_argv",
    "resolve_o9_runtime_command_argv", "resolve_pinned_receipt_executable",
    "verify_o9_runtime_spec", "verify_review_host_receipt",
]
