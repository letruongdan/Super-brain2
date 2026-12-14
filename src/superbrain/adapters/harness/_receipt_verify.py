"""O9 host receipt verification and deadline detail-code validators (SP4-0)."""

from __future__ import annotations

import contextlib
import math
import os
import secrets
import shutil
import sys
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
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
from superbrain.adapters.os.host_probe import pid_is_alive_os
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
_WIN32_BUSY_RETRY_DELAYS: tuple[float, ...] = (0.02, 0.05, 0.1, 0.2, 0.4)


def _replace_with_win32_busy_retry(src: Path, dst: Path, *, before_attempt: Callable[[], bool]) -> None:
    """Call ``os.replace(src, dst)`` with bounded WinError 32/5 retries and pre-attempt checks."""
    for attempt in range(len(_WIN32_BUSY_RETRY_DELAYS) + 1):
        if not before_attempt():
            return
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 5) or attempt >= len(_WIN32_BUSY_RETRY_DELAYS):
                raise
            time.sleep(_WIN32_BUSY_RETRY_DELAYS[attempt])


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False
    if target_path.exists():
        try:
            _, cur = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
            return cur == payload
        except BrainError:
            return False
    tmp_path = target_path.parent / f".{target_path.name}.{secrets.token_hex(6)}.tmp"
    try:
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            view, written = memoryview(payload), 0
            while written < len(view):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError("short write")
                written += n
        finally:
            os.close(fd)
        def _before_stage_replace() -> bool:
            if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
                raise OSError("unsafe staging target before atomic replace")
            if target_path.exists():
                _, cur = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
                if cur == payload:
                    return False
                raise OSError("staged file already exists with mismatched payload")
            return True
        _replace_with_win32_busy_retry(tmp_path, target_path, before_attempt=_before_stage_replace)
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        _, verified_bytes = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
        return digest_bytes(verified_bytes) == digest_bytes(payload)
    except (BrainError, OSError):
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        return False


def _build_openrouter_claude_settings_bytes(fp: ReviewProfileFingerprint) -> bytes | None:
    settings_path = Path.home() / ".claude" / "settings.json"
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


_STAGE_LOCK = threading.Lock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a per-resolution O9 staging directory and unregister it."""
    with _STAGE_LOCK:
        _LIVE_O9_STAGE_DIRS.discard(stage_dir)
    if stage_dir.exists() and not is_reparse_or_symlink(stage_dir):
        shutil.rmtree(stage_dir, ignore_errors=True)


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_stale_o9_stage_dirs_locked(stage_root: Path) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    try:
        entries = list(stage_root.iterdir())
    except OSError:
        return
    now_s = time.time()
    for entry in entries:
        is_tmp = entry.name.startswith(".tmp-")
        if (
            entry in _LIVE_O9_STAGE_DIRS or (not entry.name.startswith("res-") and not is_tmp)
            or is_reparse_or_symlink(entry) or not entry.is_dir()
        ):
            continue
        if is_tmp:
            try:
                if (now_s - entry.lstat().st_mtime) < 60.0:
                    continue
            except OSError:
                continue
        pid_file = entry / ".owner.pid"
        alive = False
        if pid_file.exists() and not is_reparse_or_symlink(pid_file) and pid_file.is_file():
            try:
                pid_val = int(pid_file.read_text(encoding="utf-8").strip())
                alive = pid_val != os.getpid() and pid_is_alive_os(pid_val)
            except (OSError, ValueError):
                alive = False
        elif not is_tmp:
            try:
                alive = (now_s - entry.lstat().st_mtime) < 60.0
            except OSError:
                alive = False
        if not alive:
            shutil.rmtree(entry, ignore_errors=True)


def prune_stale_o9_stage_dirs(stage_root: Path) -> None:
    """Sweep stranded per-resolution ``res-*`` directories whose owner PID is dead or inactive."""
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory inside ``stage_root``."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    suffix = f"{os.getpid()}-{secrets.token_hex(6)}"
    tmp_cand, cand = stage_root / f".tmp-{suffix}", stage_root / f"res-{suffix}"
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)
        try:
            tmp_cand.mkdir(parents=False, exist_ok=False)
        except OSError:
            return None
        try:
            (tmp_cand / ".owner.pid").write_text(str(os.getpid()), encoding="utf-8")
            def _before_stage_dir_replace() -> bool:
                if not is_valid_non_symlink_dir(stage_root) or not is_valid_non_symlink_dir(tmp_cand) or cand.exists():
                    raise OSError("invalid or colliding stage dir")
                return True

            _LIVE_O9_STAGE_DIRS.add(cand)
            _replace_with_win32_busy_retry(tmp_cand, cand, before_attempt=_before_stage_dir_replace)
        except OSError:
            _LIVE_O9_STAGE_DIRS.discard(cand)
            shutil.rmtree(tmp_cand, ignore_errors=True)
            return None
    return cand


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
            s_bytes = _build_openrouter_claude_settings_bytes(fp)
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
    stage_dir: Path | None,
) -> tuple[str, ...] | None:
    """Stage isolated O9 config files inside ``stage_dir`` for a pre-verified ``O9PreparedRuntimeSpec``."""
    tokens = list(spec.tokens)
    if spec.staged_items:
        if stage_dir is None:
            return None
        for idx, filename, payload, prefix in spec.staged_items:
            target = stage_dir / filename
            if not _stage_pinned_regular_file(target, payload):
                return None
            tokens[idx] = f"{prefix}{target}"
    concrete_argv = tuple(tokens)
    return concrete_argv if match_receipt_command_argv(fp.command_argv, concrete_argv) else None


def resolve_o9_runtime_command_argv(
    fp: ReviewProfileFingerprint,
    *,
    stage_dir: Path,
) -> tuple[str, ...] | None:
    """Verify O9 config digest first, then materialize concrete runtime argv inside ``stage_dir``."""
    spec = verify_o9_runtime_spec(fp)
    if spec is None:
        return None
    return materialize_o9_runtime_command_argv(fp, spec, stage_dir=stage_dir)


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
    "_is_valid_win32_deadline_detail", "_parse_utc_iso", "attach_o9_stage_cleanup",
    "build_default_o9_profile_binding", "materialize_o9_runtime_command_argv",
    "prepare_exclusive_o9_stage_dir", "prune_stale_o9_stage_dirs", "release_o9_stage_dir",
    "resolve_o9_runtime_command_argv", "resolve_pinned_receipt_executable",
    "verify_o9_runtime_spec", "verify_review_host_receipt",
]
