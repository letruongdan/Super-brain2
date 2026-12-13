"""O9 read-only review host receipt verification, isolated environment builder, and guarded runner (SP4-0)."""

from __future__ import annotations

import contextlib
import os
import threading
import weakref
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from datetime import datetime
from pathlib import Path

import superbrain.adapters.harness._profile_binding as _profile_binding
from superbrain.adapters.harness._claude_stream import persist_claude_stream_output_under_pin
from superbrain.adapters.harness._env_isolation import (
    _is_profile_bound_env_key,
    _validate_env_key,
    assemble_isolated_review_env,
)
from superbrain.adapters.harness._isolated_home_pin import (
    OwnedIsolatedHomeTree,
    cleanup_runner_isolated_home,
    pin_non_symlink_dir_in_stack,
    prepare_runner_isolated_home,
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
    pin_and_verify_profile_for_spawn,
    pin_readonly_files_for_launch,
    read_verified_run_output,
    verify_runtime_executable_and_binding,
)
from superbrain.adapters.harness._profile_binding import derive_profile_config_digest as derive_profile_config_digest
from superbrain.adapters.harness._profile_config_checks import (
    _DISALLOWED_AUTH_HOME_KEYS,
    cli_flag_values,
    dir_physical_identity,
    extract_expected_claude_model,
    validate_authorized_env_allowlist,
    validate_invocation_input_dir_scope,
    verify_pinned_input_dir_identity,
)
from superbrain.adapters.harness._receipt_verify import REQUIRED_O9_PROBES as REQUIRED_O9_PROBES
from superbrain.adapters.harness._receipt_verify import (
    _format_runtime_review_prompt as _format_runtime_review_prompt,
)
from superbrain.adapters.harness._receipt_verify import verify_review_host_receipt as verify_review_host_receipt
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir
from superbrain.adapters.harness._scratch_pin import is_reparse_or_symlink as is_reparse_or_symlink
from superbrain.adapters.harness._scratch_pin import open_pinned_scratch_dir as open_pinned_scratch_dir
from superbrain.adapters.os._o9_platform import (
    assign_env_key_platform,
    current_platform_name,
    is_win32_host,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewRunRequest,
    ReviewRunResult,
)

SpawnCallable = Callable[..., tuple[int | None, bool, str, str]]
_ORIG_PIN_FOR_SPAWN = pin_and_verify_profile_for_spawn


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


def _refusal_result(reason: str, verdict: ReviewProfileVerdict | None = None) -> ReviewRunResult:
    v = verdict if verdict is not None else ReviewProfileVerdict(ReviewProfileState.UNKNOWN, reason)
    return ReviewRunResult(
        spawned=False, verdict=v, exit_code=None, timed_out=False, output_path=None, fallback_reason=reason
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
            checked_auth = validate_authorized_env_allowlist(authorized_env)
            for key, raw_v in checked_auth.items():
                if key.upper() in {"TMP", "TEMP", "TMPDIR"}:
                    raise BrainError(ErrorCode.INVALID_INPUT, "authorized_env must not override TMP/TEMP/TMPDIR")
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
            if self._last_verified_output is not None and self._last_verified_output.output_path == output_path:
                self._last_verified_output = None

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
            return _refusal_result("profile_unverified", verdict)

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
            return _refusal_result("unverified_env_override")

        if not is_valid_non_symlink_dir(request.scratch_dir):
            raise BrainError(ErrorCode.INVALID_INPUT, "scratch_dir must be an existing non-symlink directory")
        if current_fingerprint.os_name != current_platform_name():
            return _refusal_result("host_os_mismatch")
        if not is_win32_host():
            return _refusal_result("job_containment_unavailable", verdict)
        scope_pair = validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir)
        if scope_pair is None:
            return _refusal_result("unsafe_input_dir", verdict)
        scoped_input, scoped_scratch = scope_pair
        scoped_in_phys, scoped_sc_phys = dir_physical_identity(scoped_input), dir_physical_identity(scoped_scratch)
        if scoped_in_phys is None or scoped_sc_phys is None or scoped_in_phys == scoped_sc_phys:
            return _refusal_result("unsafe_input_dir", verdict)

        use_iso = bool(self._profile_binding is not None and self._profile_binding.isolate_scratch_home)
        binding_err = verify_runtime_executable_and_binding(
            current_fingerprint=current_fingerprint,
            authorized_env=self._authorized_env,
            profile_binding=self._profile_binding,
            is_custom_spawn=self._custom_spawn_fn is not None,
            receipt=receipt,
            use_isolated_home_placeholders=use_iso,
        )
        if binding_err is not None:
            return _refusal_result(binding_err)

        with open_pinned_scratch_dir(scoped_scratch) as scratch_pin:
            if not scratch_pin.acquire_run_lock():
                return _refusal_result("scratch_dir_busy", verdict)
            pinned_scratch = scratch_pin.resolved_path
            if (
                pinned_scratch != scoped_scratch
                or scratch_pin.physical_id != scoped_sc_phys
                or not scratch_pin.verify_path_matches(request.scratch_dir)
            ):
                return _refusal_result("unsafe_output_path", verdict)
            with contextlib.ExitStack() as input_stack:
                try:
                    pinned_input, input_phys = pin_non_symlink_dir_in_stack(
                        scoped_input, input_stack, expected_phys=scoped_in_phys, failure_reason="unsafe_input_dir"
                    )
                    if (
                        pinned_input != scoped_input
                        or input_phys != scoped_in_phys
                        or request.input_dir.resolve(strict=True) != pinned_input
                        or not pinned_input.is_relative_to(pinned_scratch.parent)
                    ):
                        return _refusal_result("unsafe_input_dir", verdict)
                except (BrainError, OSError):
                    return _refusal_result("unsafe_input_dir", verdict)
                if not verify_pinned_input_dir_identity(
                    request.input_dir,
                    pinned_input,
                    input_phys,
                    scratch_pin.physical_id,
                    current_fingerprint.command_argv,
                ):
                    return _refusal_result("unsafe_input_dir", verdict)
                owned_iso: OwnedIsolatedHomeTree | None = None
                scratch_iso_root: Path | None = None
                scratch_iso_env: dict[str, str] | None = None
                if use_iso:
                    try:
                        owned_iso = prepare_runner_isolated_home(
                            pinned_scratch,
                            harness_id=current_fingerprint.harness_id,
                            account_digest=current_fingerprint.recipient_profile.account_digest,
                            authorized_env=self._authorized_env,
                        )
                        scratch_iso_root = owned_iso.root_path
                        scratch_iso_env = owned_iso.env_map
                    except BrainError as exc:
                        if exc.message == "pinned_config_cleanup_incomplete":
                            raise
                        reason = exc.message if exc.message == "recipient_env_mismatch" else "pinned_config_drifted"
                        return _refusal_result(reason)
                try:
                    return self._run_inside_pinned_scratch(
                        scratch_pin=scratch_pin,
                        pinned_scratch=pinned_scratch,
                        pinned_input=pinned_input,
                        input_phys=input_phys,
                        owned_iso=owned_iso,
                        scratch_iso_root=scratch_iso_root,
                        scratch_iso_env=scratch_iso_env,
                        verdict=verdict,
                        receipt=receipt,
                        current_fingerprint=current_fingerprint,
                        request=request,
                    )
                finally:
                    if owned_iso is not None:
                        try:
                            cleanup_runner_isolated_home(owned_iso)
                        except BaseException:
                            self._purge_verified_output_path(pinned_scratch / "review_output.json")
                            raise

    def _run_inside_pinned_scratch(
        self,
        *,
        scratch_pin: PinnedScratchDir,
        pinned_scratch: Path,
        pinned_input: Path,
        input_phys: PhysicalObjectId,
        owned_iso: OwnedIsolatedHomeTree | None,
        scratch_iso_root: Path | None,
        scratch_iso_env: dict[str, str] | None,
        verdict: ReviewProfileVerdict,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
    ) -> ReviewRunResult:

            isolated_env = build_isolated_review_env(
                self._base_env,
                scratch_dir=pinned_scratch,
                allowed_keys=request.allowed_env_keys,
                extra_env=request.extra_env,
                isolated_home_env=scratch_iso_env,
            )
            if self._authorized_env:
                for auth_key, auth_val in self._authorized_env.items():
                    upper = auth_key.upper()
                    if upper in _DISALLOWED_AUTH_HOME_KEYS:
                        return _refusal_result("recipient_env_mismatch")
                    if scratch_iso_env is not None and upper == "CODEX_HOME":
                        continue
                    assign_env_key_platform(isolated_env, auth_key, auth_val)
                resolved_scratch_str = str(pinned_scratch)
                isolated_env["TMP"] = resolved_scratch_str
                isolated_env["TEMP"] = resolved_scratch_str
                isolated_env["TMPDIR"] = resolved_scratch_str

            candidate_output = pinned_scratch / "review_output.json"
            self._purge_verified_output_path(candidate_output)
            pre_purge = scratch_pin.purge_regular_child("review_output.json")
            if not scratch_pin.verify_path_matches(request.scratch_dir) or pre_purge == "unsafe":
                return _refusal_result("unsafe_output_path", verdict)

            pre_spawn_bind_err = verify_runtime_executable_and_binding(
                current_fingerprint=current_fingerprint,
                authorized_env=self._authorized_env,
                profile_binding=self._profile_binding,
                is_custom_spawn=self._custom_spawn_fn is not None,
                receipt=receipt,
                isolated_home_env=scratch_iso_env,
                isolated_home_root=scratch_iso_root,
            )
            if pre_spawn_bind_err is not None:
                return _refusal_result(pre_spawn_bind_err)

            def _early(
                reason: str, *, spawned: bool = False, timed_out: bool = False
            ) -> tuple[ReviewRunResult, None, bool, str]:
                res = ReviewRunResult(
                    spawned=spawned,
                    verdict=verdict,
                    exit_code=None,
                    timed_out=timed_out,
                    output_path=None,
                    fallback_reason=reason,
                )
                return res, None, False, ""

            def _invoke_spawn() -> tuple[ReviewRunResult | None, int | None, bool, str]:
                stdin_prompt = (
                    _format_runtime_review_prompt(current_fingerprint.harness_id, request.prompt_text)
                    if self._custom_spawn_fn is None
                    else request.prompt_text
                )
                if not verify_pinned_input_dir_identity(
                    request.input_dir,
                    pinned_input,
                    input_phys,
                    scratch_pin.physical_id,
                    current_fingerprint.command_argv,
                ):
                    return _early("unsafe_input_dir")
                if request.prelaunch_gate is not None:
                    try:
                        gate_res = request.prelaunch_gate()
                    except BrainError:
                        return _early("prelaunch_gate_blocked")
                    if gate_res is not True:
                        return _early("prelaunch_gate_blocked")
                if self._custom_spawn_fn is None:
                    run_res = spawn_bounded_process_observed(
                        current_fingerprint.command_argv,
                        cwd=pinned_input,
                        env=isolated_env,
                        stdin_text=stdin_prompt,
                        deadline_s=request.deadline_s,
                        scratch_pin=scratch_pin,
                    )
                    detail = run_res.cleanup_observation.detail_code
                    if detail in {"job_containment_unavailable", "spawn_failed"}:
                        return _early(detail)
                    if not run_res.containment_established or not run_res.cleanup_observation.passed:
                        reason = detail if not run_res.cleanup_observation.passed else "job_containment_unavailable"
                        return _early(reason, spawned=True, timed_out=run_res.timed_out)
                    return None, run_res.exit_code, run_res.timed_out, run_res.stdout
                c_rc, c_to, c_out, _stderr = self._custom_spawn_fn(
                    current_fingerprint.command_argv,
                    cwd=pinned_input,
                    env=isolated_env,
                    stdin_text=request.prompt_text,
                    deadline_s=request.deadline_s,
                )
                if c_rc is None and not c_to:
                    return _early("runner_failed")
                return None, c_rc, c_to, c_out

            if self._profile_binding is not None:
                spawn_entered = False
                extra_pins = tuple(
                    p for p in ((owned_iso.source_pinned_file, owned_iso.staged_pinned_file) if owned_iso else ()) if p
                )
                try:
                    pin_fn = (
                        pin_and_verify_profile_for_spawn
                        if pin_and_verify_profile_for_spawn is not _ORIG_PIN_FOR_SPAWN
                        else _profile_binding.pin_and_verify_profile_for_spawn
                    )
                    with pin_fn(
                        self._profile_binding,
                        current_fingerprint,
                        authorized_env=self._authorized_env,
                        isolated_home_env=scratch_iso_env,
                        isolated_home_root=scratch_iso_root,
                        expected_iso_root_phys=(owned_iso.root_physical_id if owned_iso is not None else None),
                        expected_iso_dir_phys=(dict(owned_iso.dir_physical_ids) if owned_iso is not None else None),
                        extra_pinned_files=extra_pins,
                        expected_input_dir=(
                            request.input_dir, pinned_input, input_phys, scratch_pin.physical_id
                        ),
                    ):
                        spawn_entered = True
                        early_res, exit_code, timed_out, stdout_text = _invoke_spawn()
                except BrainError as exc:
                    if not spawn_entered:
                        allowed = frozenset({
                            "profile_binding_mismatch", "unverified_profile_binding", "unpinned_executable",
                            "executable_digest_mismatch", "pinned_config_drifted", "recipient_env_mismatch",
                            "unsafe_input_dir",
                        })
                        return _refusal_result(exc.message if exc.message in allowed else "executable_digest_mismatch")
                    raise
            else:
                early_res, exit_code, timed_out, stdout_text = _invoke_spawn()
            if early_res is not None:
                return early_res

            output_path: Path | None = None
            fallback_reason: str | None = None
            verified_rec: VerifiedReviewOutput | None = None
            if timed_out:
                fallback_reason = "deadline_exceeded"
            elif exit_code != 0:
                fallback_reason = "runner_failed"
            else:
                is_claude_stream_json = (
                    current_fingerprint.harness_id == "claude-code"
                    and "stream-json" in cli_flag_values(current_fingerprint.command_argv, ("--output-format",))
                )
                child_state, child_phys = scratch_pin.inspect_regular_child_identity(
                    "review_output.json", candidate_output
                )
                persisted_out = None
                if is_claude_stream_json and child_state != "missing":
                    fallback_reason = "unsafe_output_path" if child_state == "unsafe" else "unexpected_child_output"
                    child_state = "missing"
                elif (
                    is_claude_stream_json
                    and child_state == "missing"
                    and (stdout_text or "").strip()
                ):
                    expected_model = extract_expected_claude_model(
                        current_fingerprint.command_argv,
                        self._authorized_env,
                    )
                    persisted_out = persist_claude_stream_output_under_pin(
                        stdout_text,
                        exit_code,
                        timed_out,
                        scratch_pin=scratch_pin,
                        candidate_output=candidate_output,
                        expected_model=expected_model,
                    )
                    if persisted_out is not None:
                        child_state = scratch_pin.inspect_regular_child("review_output.json", candidate_output)
                        if child_state != "valid":
                            fallback_reason = "unsafe_output_path"
                    else:
                        fallback_reason = "runner_failed"
                if child_state == "unsafe":
                    fallback_reason = "unsafe_output_path"
                elif child_state == "valid" and fallback_reason is None:
                    try:
                        file_phys, raw_out = scratch_pin.read_regular_child_verified(
                            "review_output.json", candidate_output
                        )
                    except BrainError:
                        fallback_reason = "unsafe_output_path"
                    else:
                        if persisted_out is not None and (
                            file_phys != persisted_out.file_physical_id
                            or raw_out != persisted_out.payload_bytes
                            or digest_bytes(raw_out) != persisted_out.payload_sha256
                        ):
                            scratch_pin.delete_regular_child(
                                "review_output.json",
                                expected_physical_id=persisted_out.file_physical_id,
                            )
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
    "REQUIRED_O9_PROBES", "AuthorizedProfileBinding", "BoundedProcessRunResult", "GuardedReviewRunner",
    "ProcessIdentity", "ProcessTreeExitObservation", "SpawnCallable", "VerifiedReviewOutput",
    "build_authorized_profile_binding", "build_isolated_review_env", "capture_process_identity",
    "compute_executable_bound_config_digest", "derive_profile_config_digest", "is_process_identity_alive",
    "observe_process_tree_exit", "pin_readonly_files_for_launch", "process_started_at_for_pid",
    "read_verified_run_output", "spawn_bounded_process", "spawn_bounded_process_observed", "verify_review_host_receipt",
]
