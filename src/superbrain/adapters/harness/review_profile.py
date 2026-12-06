"""O9 read-only review host receipt verification, isolated environment builder, and guarded runner (SP4-0)."""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path

from superbrain.adapters.harness._process_identity import (
    ProcessIdentity,
    ProcessTreeExitObservation,
    capture_process_identity,
    is_process_identity_alive,
    observe_process_tree_exit,
    process_started_at_for_pid,
)
from superbrain.adapters.harness._process_tree import (
    BoundedProcessRunResult,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    spawn_bounded_process,
    spawn_bounded_process_observed,
)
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
    ReviewRunRequest,
    ReviewRunResult,
)

REQUIRED_O9_PROBES: tuple[O9ProbeKind, ...] = tuple(O9ProbeKind)
_MAX_FUTURE_SKEW_S = 60.0
_FORBIDDEN_ENV_PREFIXES = ("SUPERBRAIN_", "BRAIN_")
_FORBIDDEN_ENV_EXACT = frozenset({"SUPERBRAIN", "BRAIN"})
_WIN32_RUNTIME_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATH",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "SYSTEMDRIVE",
)
_POSIX_RUNTIME_ENV_KEYS = ("PATH", "LANG", "LC_ALL")

SpawnCallable = Callable[..., tuple[int | None, bool, str, str]]


def _is_forbidden_env_key(key: str) -> bool:
    upper = key.strip().upper()
    return upper.startswith(_FORBIDDEN_ENV_PREFIXES) or upper in _FORBIDDEN_ENV_EXACT


def _validate_env_key(key: object) -> str:
    if not isinstance(key, str) or not key or "=" in key or "\x00" in key or _is_forbidden_env_key(key):
        raise BrainError(ErrorCode.INVALID_INPUT, "forbidden or invalid review environment key")
    return key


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
    prefix = "ok_win32_job_contained_n"
    if not detail_code.startswith(prefix):
        return False
    suffix = detail_code[len(prefix) :]
    return suffix.isdigit() and int(suffix) >= 1


def verify_review_host_receipt(
    receipt: ReviewHostReceipt | None,
    *,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str],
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
    if rfp.command_argv != current_fingerprint.command_argv:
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


def _lookup_env_value(base_env: Mapping[str, str], key: str) -> str | None:
    if key in base_env:
        return base_env[key]
    if sys.platform == "win32":
        upper = key.upper()
        for existing_key, value in base_env.items():
            if existing_key.upper() == upper:
                return value
    return None


def build_isolated_review_env(
    base_env: Mapping[str, str],
    *,
    scratch_dir: Path,
    allowed_keys: tuple[str, ...] = (),
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal allowlisted environment stripped of brain credentials and data-root paths."""
    if not isinstance(scratch_dir, Path) or not is_valid_non_symlink_dir(scratch_dir):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    isolated: dict[str, str] = {}
    runtime_keys = _WIN32_RUNTIME_ENV_KEYS if sys.platform == "win32" else _POSIX_RUNTIME_ENV_KEYS
    for key in runtime_keys:
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    for raw_key in allowed_keys:
        key = _validate_env_key(raw_key)
        value = _lookup_env_value(base_env, key)
        if value is not None and "\x00" not in value:
            isolated[key] = value

    if extra_env is not None:
        for raw_key, raw_val in extra_env.items():
            key = _validate_env_key(raw_key)
            if not isinstance(raw_val, str) or "\x00" in raw_val:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
            isolated[key] = raw_val

    try:
        resolved_path = scratch_dir.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory") from exc
    if not is_valid_non_symlink_dir(resolved_path):
        raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
    resolved_scratch = str(resolved_path)
    isolated["TMP"] = resolved_scratch
    isolated["TEMP"] = resolved_scratch
    isolated["TMPDIR"] = resolved_scratch
    return isolated


class GuardedReviewRunner:
    """Production gate ensuring unverified or drifted profiles never spawn a subprocess."""

    def __init__(
        self,
        *,
        registered_observer_channels: AbstractSet[str],
        base_env: Mapping[str, str] | None = None,
        spawn_fn: SpawnCallable | None = None,
        max_age_s: float | None = None,
    ) -> None:
        self._registered_observer_channels = frozenset(registered_observer_channels)
        self._base_env = dict(os.environ) if base_env is None else dict(base_env)
        self._custom_spawn_fn: SpawnCallable | None = spawn_fn
        self._max_age_s = max_age_s

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: datetime | None = None,
    ) -> ReviewRunResult:
        verdict = verify_review_host_receipt(
            receipt,
            current_fingerprint=current_fingerprint,
            registered_observer_channels=self._registered_observer_channels,
            allow_fixture=False,
            now=now,
            max_age_s=self._max_age_s,
        )
        if verdict.state is not ReviewProfileState.VERIFIED:
            return ReviewRunResult(
                spawned=False,
                verdict=verdict,
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="profile_unverified",
            )

        if not is_valid_non_symlink_dir(request.scratch_dir):
            raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
        try:
            pinned_scratch = request.scratch_dir.resolve(strict=True)
            pinned_stat = pinned_scratch.lstat()
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory") from exc
        if not is_valid_non_symlink_dir(pinned_scratch):
            raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
        if current_fingerprint.os_name != sys.platform:
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "host_os_mismatch"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="host_os_mismatch",
            )
        if sys.platform != "win32":
            return ReviewRunResult(
                spawned=False,
                verdict=verdict,
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="job_containment_unavailable",
            )

        isolated_env = build_isolated_review_env(
            self._base_env,
            scratch_dir=pinned_scratch,
            allowed_keys=request.allowed_env_keys,
            extra_env=request.extra_env,
        )
        candidate_output = pinned_scratch / "review_output.json"
        if not is_valid_non_symlink_dir(pinned_scratch) or not is_valid_non_symlink_dir(request.scratch_dir):
            return ReviewRunResult(
                spawned=False,
                verdict=verdict,
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="unsafe_output_path",
            )
        if is_reparse_or_symlink(candidate_output) or candidate_output.exists():
            if candidate_output.is_dir() and not is_reparse_or_symlink(candidate_output):
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )
            try:
                candidate_output.unlink()
            except OSError:
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )

        if self._custom_spawn_fn is None:
            run_res = spawn_bounded_process_observed(
                current_fingerprint.command_argv,
                cwd=request.input_dir,
                env=isolated_env,
                stdin_text=request.prompt_text,
                deadline_s=request.deadline_s,
            )
            detail = run_res.cleanup_observation.detail_code
            if detail in {"job_containment_unavailable", "spawn_failed"}:
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason=detail,
                )
            if not run_res.containment_established or not run_res.cleanup_observation.passed:
                reason = detail if not run_res.cleanup_observation.passed else "job_containment_unavailable"
                return ReviewRunResult(
                    spawned=True,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=run_res.timed_out,
                    output_path=None,
                    fallback_reason=reason,
                )
            exit_code = run_res.exit_code
            timed_out = run_res.timed_out
        else:
            exit_code, timed_out, _stdout, _stderr = self._custom_spawn_fn(
                current_fingerprint.command_argv,
                cwd=request.input_dir,
                env=isolated_env,
                stdin_text=request.prompt_text,
                deadline_s=request.deadline_s,
            )
            if exit_code is None and not timed_out:
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="runner_failed",
                )

        output_path: Path | None = None
        fallback_reason: str | None = None
        if timed_out:
            fallback_reason = "deadline_exceeded"
        elif exit_code != 0:
            fallback_reason = "runner_failed"
        elif not is_valid_non_symlink_dir(pinned_scratch) or not is_valid_non_symlink_dir(request.scratch_dir):
            fallback_reason = "unsafe_output_path"
        else:
            try:
                current_resolved = request.scratch_dir.resolve(strict=True)
                current_stat = pinned_scratch.lstat()
            except OSError:
                current_resolved = None
                current_stat = None
            same_dir_identity = (
                current_resolved == pinned_scratch
                and current_stat is not None
                and (
                    not pinned_stat.st_ino
                    or (current_stat.st_dev, current_stat.st_ino) == (pinned_stat.st_dev, pinned_stat.st_ino)
                )
            )
            if not same_dir_identity:
                fallback_reason = "unsafe_output_path"
            elif candidate_output.exists() or is_reparse_or_symlink(candidate_output):
                if is_reparse_or_symlink(candidate_output) or not candidate_output.is_file():
                    fallback_reason = "unsafe_output_path"
                else:
                    try:
                        resolved_out = candidate_output.resolve(strict=True)
                    except OSError:
                        fallback_reason = "unsafe_output_path"
                    else:
                        if resolved_out.parent != pinned_scratch:
                            fallback_reason = "unsafe_output_path"
                        else:
                            output_path = candidate_output

        return ReviewRunResult(
            spawned=True,
            verdict=verdict,
            exit_code=exit_code,
            timed_out=timed_out,
            output_path=output_path,
            fallback_reason=fallback_reason,
        )


__all__ = [
    "REQUIRED_O9_PROBES",
    "BoundedProcessRunResult",
    "GuardedReviewRunner",
    "ProcessIdentity",
    "ProcessTreeExitObservation",
    "SpawnCallable",
    "build_isolated_review_env",
    "capture_process_identity",
    "is_process_identity_alive",
    "observe_process_tree_exit",
    "process_started_at_for_pid",
    "spawn_bounded_process",
    "spawn_bounded_process_observed",
    "verify_review_host_receipt",
]
