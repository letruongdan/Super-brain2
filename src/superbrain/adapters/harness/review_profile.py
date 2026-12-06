"""O9 read-only review host receipt verification, isolated environment builder, and guarded runner (SP4-0)."""

from __future__ import annotations

import math
import os
import sys
import threading
import weakref
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import UTC, datetime
from pathlib import Path

from superbrain.adapters.harness._env_isolation import (
    _is_profile_bound_env_key,
    _validate_env_key,
    assemble_isolated_review_env,
    reject_case_variant_duplicates,
)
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
    is_valid_non_symlink_dir,
    spawn_bounded_process,
    spawn_bounded_process_observed,
)
from superbrain.adapters.harness._profile_binding import (
    AuthorizedProfileBinding,
    VerifiedReviewOutput,
    build_authorized_profile_binding,
    compute_executable_bound_config_digest,
    match_receipt_command_argv,
    pin_and_verify_profile_for_spawn,
    read_verified_run_output,
    verify_runtime_executable_and_binding,
)
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink as is_reparse_or_symlink,
)
from superbrain.adapters.harness._scratch_pin import open_pinned_scratch_dir
from superbrain.core.canonical import digest_bytes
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

SpawnCallable = Callable[..., tuple[int | None, bool, str, str]]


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


def build_isolated_review_env(
    base_env: Mapping[str, str],
    *,
    scratch_dir: Path,
    allowed_keys: tuple[str, ...] = (),
    extra_env: Mapping[str, str] | None = None,
    isolated_home_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Construct a minimal allowlisted environment stripped of brain credentials and profile overrides."""
    return assemble_isolated_review_env(
        base_env,
        scratch_dir=scratch_dir,
        allowed_keys=allowed_keys,
        extra_env=extra_env,
        isolated_home_env=isolated_home_env,
    )


class GuardedReviewRunner:
    """Production gate ensuring unverified or drifted profiles never spawn a subprocess."""

    def __init__(
        self,
        *,
        registered_observer_channels: AbstractSet[str],
        accepted_build_digests: AbstractSet[str] | None = None,
        base_env: Mapping[str, str] | None = None,
        spawn_fn: SpawnCallable | None = None,
        max_age_s: float | None = None,
        authorized_env: Mapping[str, str] | None = None,
        profile_binding: AuthorizedProfileBinding | None = None,
    ) -> None:
        self._registered_observer_channels = frozenset(registered_observer_channels)
        self._accepted_build_digests = (
            frozenset(accepted_build_digests) if accepted_build_digests is not None else None
        )
        self._base_env = dict(os.environ) if base_env is None else dict(base_env)
        self._custom_spawn_fn: SpawnCallable | None = spawn_fn
        self._max_age_s = max_age_s
        validated_auth: dict[str, str] = {}
        if authorized_env is not None:
            checked_auth = reject_case_variant_duplicates(authorized_env)
            for raw_k, raw_v in checked_auth.items():
                key = _validate_env_key(raw_k)
                if key.upper() in {"TMP", "TEMP", "TMPDIR"}:
                    raise BrainError(ErrorCode.INVALID_INPUT, "authorized_env must not override TMP/TEMP/TMPDIR")
                if not isinstance(raw_v, str) or "\x00" in raw_v:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid authorized_env value")
                validated_auth[key] = raw_v
        self._authorized_env = validated_auth
        self._profile_binding = profile_binding
        self._verified_lock = threading.RLock()
        self._verified_outputs: dict[int, tuple[weakref.ref[ReviewRunResult], VerifiedReviewOutput]] = {}
        self._verified_output_order: list[int] = []
        self._last_verified_output: VerifiedReviewOutput | None = None

    _MAX_VERIFIED_OUTPUT_RECORDS = 64

    def _purge_verified_output_path(self, output_path: Path) -> None:
        with self._verified_lock:
            stale = [
                obj_id
                for obj_id, (ref, verified) in list(self._verified_outputs.items())
                if ref() is None or verified.output_path == output_path
            ]
            for obj_id in stale:
                self._verified_outputs.pop(obj_id, None)
                if obj_id in self._verified_output_order:
                    self._verified_output_order.remove(obj_id)

    def _record_verified_output(self, result: ReviewRunResult, verified: VerifiedReviewOutput) -> None:
        obj_id = id(result)
        verified_map = self._verified_outputs
        order = self._verified_output_order
        verified_lock = self._verified_lock

        def _evict(ref: weakref.ref[ReviewRunResult], kid: int = obj_id) -> None:
            with verified_lock:
                existing = verified_map.get(kid)
                if existing is not None and existing[0] is ref:
                    verified_map.pop(kid, None)
                    if kid in order:
                        order.remove(kid)

        with verified_lock:
            self._purge_verified_output_path(verified.output_path)
            if obj_id in order:
                order.remove(obj_id)
            while len(order) >= self._MAX_VERIFIED_OUTPUT_RECORDS:
                oldest = order.pop(0)
                verified_map.pop(oldest, None)
            order.append(obj_id)
            verified_map[obj_id] = (weakref.ref(result, _evict), verified)
            self._last_verified_output = verified

    @property
    def last_verified_output(self) -> VerifiedReviewOutput | None:
        """Return immutable pinned output identity/bytes from the most recent successful run."""
        with self._verified_lock:
            return self._last_verified_output

    def read_verified_output(self, result: ReviewRunResult) -> bytes:
        """Re-verify scratch directory and output file identity on disk before returning output bytes."""
        if result.output_path is None or not result.spawned or result.timed_out or result.exit_code != 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "no verified review output bound to run result")
        with self._verified_lock:
            entry = self._verified_outputs.get(id(result))
        if entry is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "no verified review output bound to run result")
        ref, verified = entry
        if ref() is not result or verified.output_path != result.output_path:
            raise BrainError(ErrorCode.INVALID_INPUT, "no verified review output bound to run result")
        return read_verified_run_output(verified)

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
            accepted_build_digests=self._accepted_build_digests,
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

        override_keys: list[str] = []
        for raw_key in request.allowed_env_keys:
            override_keys.append(_validate_env_key(raw_key))
        if request.extra_env is not None:
            for raw_key, raw_val in request.extra_env.items():
                key = _validate_env_key(raw_key)
                if not isinstance(raw_val, str) or "\x00" in raw_val:
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid isolated env value")
                override_keys.append(key)
        if any(_is_profile_bound_env_key(k) for k in override_keys):
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "unverified_env_override"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="unverified_env_override",
            )

        if not is_valid_non_symlink_dir(request.scratch_dir):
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

        binding_err = verify_runtime_executable_and_binding(
            current_fingerprint=current_fingerprint,
            authorized_env=self._authorized_env,
            profile_binding=self._profile_binding,
            is_custom_spawn=self._custom_spawn_fn is not None,
            receipt=receipt,
        )
        if binding_err is not None:
            return ReviewRunResult(
                spawned=False,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, binding_err),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason=binding_err,
            )

        with open_pinned_scratch_dir(request.scratch_dir) as scratch_pin:
            if not scratch_pin.acquire_run_lock():
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="scratch_dir_busy",
                )
            pinned_scratch = scratch_pin.resolved_path

            isolated_env = build_isolated_review_env(
                self._base_env,
                scratch_dir=pinned_scratch,
                allowed_keys=request.allowed_env_keys,
                extra_env=request.extra_env,
            )
            if self._authorized_env:
                for auth_key, auth_val in self._authorized_env.items():
                    if sys.platform == "win32":
                        upper = auth_key.upper()
                        for existing in [k for k in isolated_env if k.upper() == upper and k != auth_key]:
                            del isolated_env[existing]
                    isolated_env[auth_key] = auth_val
                resolved_scratch_str = str(pinned_scratch)
                isolated_env["TMP"] = resolved_scratch_str
                isolated_env["TEMP"] = resolved_scratch_str
                isolated_env["TMPDIR"] = resolved_scratch_str

            candidate_output = pinned_scratch / "review_output.json"
            self._purge_verified_output_path(candidate_output)
            if not scratch_pin.verify_path_matches(request.scratch_dir) or not scratch_pin.delete_regular_child(
                "review_output.json"
            ):
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )
            if not scratch_pin.verify_path_matches(request.scratch_dir):
                return ReviewRunResult(
                    spawned=False,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason="unsafe_output_path",
                )

            pre_spawn_bind_err = verify_runtime_executable_and_binding(
                current_fingerprint=current_fingerprint,
                authorized_env=self._authorized_env,
                profile_binding=self._profile_binding,
                is_custom_spawn=self._custom_spawn_fn is not None,
                receipt=receipt,
            )
            if pre_spawn_bind_err is not None:
                return ReviewRunResult(
                    spawned=False,
                    verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, pre_spawn_bind_err),
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason=pre_spawn_bind_err,
                )

            if self._custom_spawn_fn is None:
                assert self._profile_binding is not None
                spawn_entered = False
                try:
                    with pin_and_verify_profile_for_spawn(self._profile_binding, current_fingerprint):
                        spawn_entered = True
                        run_res = spawn_bounded_process_observed(
                            current_fingerprint.command_argv,
                            cwd=request.input_dir,
                            env=isolated_env,
                            stdin_text=request.prompt_text,
                            deadline_s=request.deadline_s,
                            scratch_pin=scratch_pin,
                        )
                except BrainError as exc:
                    if not spawn_entered:
                        allowed_reasons = {
                            "executable_digest_mismatch",
                            "pinned_config_drifted",
                            "recipient_env_mismatch",
                        }
                        fail_reason = exc.message if exc.message in allowed_reasons else "executable_digest_mismatch"
                        return ReviewRunResult(
                            spawned=False,
                            verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, fail_reason),
                            exit_code=None,
                            timed_out=False,
                            output_path=None,
                            fallback_reason=fail_reason,
                        )
                    raise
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
            verified_rec: VerifiedReviewOutput | None = None
            if timed_out:
                fallback_reason = "deadline_exceeded"
            elif exit_code != 0:
                fallback_reason = "runner_failed"
            else:
                child_state = scratch_pin.inspect_regular_child("review_output.json", candidate_output)
                if child_state == "unsafe":
                    fallback_reason = "unsafe_output_path"
                elif child_state == "valid":
                    try:
                        file_phys, raw_out = scratch_pin.read_regular_child_verified(
                            "review_output.json", candidate_output
                        )
                    except BrainError:
                        fallback_reason = "unsafe_output_path"
                    else:
                        output_path = candidate_output
                        verified_rec = VerifiedReviewOutput(
                            output_path=candidate_output,
                            output_sha256=digest_bytes(raw_out),
                            dir_physical_id=scratch_pin.physical_id,
                            file_physical_id=file_phys,
                            content_bytes=raw_out,
                        )

            final_result = ReviewRunResult(
                spawned=True,
                verdict=verdict,
                exit_code=exit_code,
                timed_out=timed_out,
                output_path=output_path,
                fallback_reason=fallback_reason,
            )
            if verified_rec is not None:
                self._record_verified_output(final_result, verified_rec)
            return final_result


__all__ = [
    "REQUIRED_O9_PROBES",
    "AuthorizedProfileBinding",
    "BoundedProcessRunResult",
    "GuardedReviewRunner",
    "ProcessIdentity",
    "ProcessTreeExitObservation",
    "SpawnCallable",
    "VerifiedReviewOutput",
    "build_authorized_profile_binding",
    "build_isolated_review_env",
    "capture_process_identity",
    "compute_executable_bound_config_digest",
    "is_process_identity_alive",
    "observe_process_tree_exit",
    "process_started_at_for_pid",
    "read_verified_run_output",
    "spawn_bounded_process",
    "spawn_bounded_process_observed",
    "verify_review_host_receipt",
]
