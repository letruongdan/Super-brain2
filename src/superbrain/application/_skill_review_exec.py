"""SP4-2/SP4-3 runtime execution loop, lease lifecycle, and transactional candidate commit."""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.application._skill_review_context import (
    build_live_context,
    extract_job_admission_pins,
    filter_snapshot_to_pinned,
    resolve_job_principal,
    to_review_candidate_item,
    unverified_profile_fingerprint,
)
from superbrain.application._skill_review_finish import (
    DISCARD_PRELAUNCH_REASONS as _DISCARD_GATE_REASONS,
)
from superbrain.application._skill_review_finish import (
    PreparedReviewExecution as PreparedReviewExecution,
)
from superbrain.application._skill_review_finish import (
    ReviewJobExecutionOutcome as ReviewJobExecutionOutcome,
)
from superbrain.application._skill_review_finish import (
    finalize_review_job_op as finalize_review_job_op,
)
from superbrain.application._skill_review_finish import (
    finish_without_commit as _finish_without_commit,
)
from superbrain.application._skill_review_finish import (
    run_prepared_review_subprocess as run_prepared_review_subprocess,
)
from superbrain.application._skill_review_lifecycle import (
    is_running_lease,
    reserve_provider_invocation_and_quota,
)
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobLease,
    JobState,
    KernelRecord,
    Principal,
)
from superbrain.domain.improvement import (
    SkillReviewFallback,
    prepare_review_job,
    recheck_before_send,
    verify_review_profile_receipt,
)
from superbrain.domain.improvement.admission import utc_day_for
from superbrain.ports._skill_ports import SkillStorePort
from superbrain.ports._skill_review_store import (
    SkillReviewPolicyPort,
    SkillReviewStorePort,
)
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort, KernelTx
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewRunnerPort,
    ReviewRunRequest,
    ReviewRunResult,
)

if TYPE_CHECKING:
    from superbrain.application.skill_review import SkillReviewService

DEFAULT_REVIEW_DEADLINE_S = 60.0


def _lease_or_start_review_job(
    *,
    kernel_store: KernelStorePort,
    job_svc: JobService,
    writer_epoch: int,
    job_id: str,
    expected_lease: JobLease | None,
) -> JobLease:
    if expected_lease is not None:
        if expected_lease.job_id != job_id or expected_lease.writer_epoch != writer_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "mismatched review job lease")

        def _check_lease(tx: KernelTx) -> JobState:
            jrow = tx.read_job(job_id)
            if jrow is None or not (
                jrow.matches(expected_lease, JobState.LEASED) or jrow.matches(expected_lease, JobState.RUNNING)
            ):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "review job lease is not active")
            return jrow.state

        if kernel_store.transact(_check_lease) is JobState.LEASED:
            job_svc.start(expected_lease)
        return expected_lease

    def _claim_specific(tx: KernelTx) -> JobLease:
        jrow = tx.read_job(job_id)
        if jrow is None:
            raise BrainError(ErrorCode.NOT_FOUND, "review job not found")
        if jrow.state is not JobState.QUEUED:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"review job is not queued: {jrow.state.value}")
        lease = JobLease(job_id=jrow.job_id, attempt=jrow.attempt, writer_epoch=writer_epoch, lease_id=new_id())
        meta: dict[str, JsonValue] = {
            "job_id": lease.job_id,
            "attempt": lease.attempt,
            "writer_epoch": lease.writer_epoch,
            "lease_id": lease.lease_id,
        }
        tx.append_record(KernelRecord("job.leased", meta))
        return lease

    lease = kernel_store.transact(_claim_specific)
    job_svc.start(lease)
    return lease


def prepare_review_job_op(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_svc: JobService,
    writer_epoch: int,
    job_id: str,
    host_receipt: ReviewHostReceipt | None,
    current_fingerprint: ReviewProfileFingerprint | None,
    registered_observer_channels: frozenset[str],
    max_receipt_age_s: int,
    review_runner: ReviewRunnerPort | None,
    skill_store: SkillStorePort | None,
    privacy_filter: PrivacyFilter,
    now: datetime,
    scratch_dir: Path | None = None,
    input_dir: Path | None = None,
    review_workspace_root: Path | None = None,
    deadline_s: float = DEFAULT_REVIEW_DEADLINE_S,
    principal: Principal | None = None,
    lease: JobLease | None = None,
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
) -> ReviewJobExecutionOutcome | PreparedReviewExecution:
    """Lease, prepare, recheck, reserve quota, and stage workspace before off-thread runner spawn."""
    win = review_store.read_window_by_job(job_id)
    if win is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill review window not found")
    if win.status not in ("queued", "leased", "running"):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill review window already terminal")

    pins_ok, pinned_refs, session_fence = extract_job_admission_pins(kernel_store, win)
    raw_snap = review_store.load_task_provenance(
        task_id=win.task_id, session_ref=win.session_ref, owner_id=win.owner_id,
        repo_id=win.repo_id, checkout_id=win.checkout_id, now=now,
    )
    snap = filter_snapshot_to_pinned(
        raw_snap, pinned_refs=pinned_refs, fallback_event_ids=win.event_refs
    )
    eff_principal = resolve_job_principal(policy, snap, principal)
    eff_lease = _lease_or_start_review_job(
        kernel_store=kernel_store, job_svc=job_svc, writer_epoch=writer_epoch, job_id=job_id, expected_lease=lease
    )
    eff_fp = current_fingerprint if current_fingerprint is not None else unverified_profile_fingerprint()
    if not pins_ok or snap.session_record is None:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="binding_mismatch", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )
    if session_fence is not None and review_store.read_session_activity_fence(win.session_ref) != session_fence:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="session_reopened", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )

    candidates = tuple(to_review_candidate_item(r) for r in snap.candidates)
    live_prep = build_live_context(
        win=win, snap=snap, session_record=snap.session_record, principal=eff_principal, policy=policy,
        review_store=review_store, host_receipt=host_receipt, current_fingerprint=eff_fp,
        registered_observer_channels=registered_observer_channels, max_receipt_age_s=max_receipt_age_s, now=now,
        attempt=eff_lease.attempt, require_live_reservation=False, command_argv_matcher=command_argv_matcher,
    )
    prep = prepare_review_job(live=live_prep, candidates=candidates)
    if prep.job is None:
        reason = prep.blocked_reason or "no_eligible_material"
        win_st = "discarded" if reason in _DISCARD_GATE_REASONS else "cancelled"
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status=win_st,
            job_state=JobState.CANCELLED, terminal_reason=reason, spawned=False, counted=False,
            cost_usd="unknown", fallback=prep.fallback, now=now,
        )

    if review_runner is None:
        fb_norunner = SkillReviewFallback(
            "skill_review_pending", win.task_id, win.session_ref, prep.window_digest, "profile_unverified", None, True
        )
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="cancelled",
            job_state=JobState.CANCELLED, terminal_reason="profile_unverified", spawned=False, counted=False,
            cost_usd="unknown", fallback=fb_norunner, now=now,
        )

    raw_snap_send = review_store.load_task_provenance(
        task_id=win.task_id, session_ref=win.session_ref, owner_id=win.owner_id,
        repo_id=win.repo_id, checkout_id=win.checkout_id, now=now,
    )
    snap_send = filter_snapshot_to_pinned(
        raw_snap_send, pinned_refs=pinned_refs, fallback_event_ids=win.event_refs
    )
    if snap_send.session_record is None:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="binding_mismatch", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )
    if session_fence is not None and review_store.read_session_activity_fence(win.session_ref) != session_fence:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="session_reopened", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )
    send_cands = tuple(to_review_candidate_item(r) for r in snap_send.candidates)
    live_send = build_live_context(
        win=win, snap=snap_send, session_record=snap_send.session_record, principal=eff_principal, policy=policy,
        review_store=review_store, host_receipt=host_receipt, current_fingerprint=eff_fp,
        registered_observer_channels=registered_observer_channels, max_receipt_age_s=max_receipt_age_s, now=now,
        attempt=eff_lease.attempt, require_live_reservation=False, command_argv_matcher=command_argv_matcher,
    )
    pre_gate = recheck_before_send(job=prep.job, live=live_send, fallback_candidates=send_cands)
    if not pre_gate.allowed_to_send:
        reason = pre_gate.blocked_reason or "source_unavailable"
        win_st = "discarded" if pre_gate.discarded else "cancelled"
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status=win_st,
            job_state=JobState.CANCELLED, terminal_reason=reason, spawned=False, counted=False,
            cost_usd="unknown", fallback=pre_gate.fallback, now=now,
        )

    try:
        reserve_provider_invocation_and_quota(
            review_store=review_store, policy=policy, job_svc=job_svc,
            lease=eff_lease, max_amount="0", now=now, kernel_store=kernel_store,
        )
    except BrainError as exc:
        if exc.code is not ErrorCode.CAPABILITY_UNAVAILABLE:
            raise
        fb_acct = SkillReviewFallback(
            "skill_review_pending", win.task_id, win.session_ref, prep.window_digest, "accounting_locked", None, True
        )
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="cancelled",
            job_state=JobState.CANCELLED, terminal_reason="accounting_locked", spawned=False, counted=False,
            cost_usd="unknown", fallback=fb_acct, now=now,
        )

    stack = contextlib.ExitStack()
    try:
        eff_in, eff_sc = input_dir, scratch_dir
        if eff_in is None or eff_sc is None:
            if review_workspace_root is not None:
                base_dir = review_workspace_root / f"run-{new_id()}"
                base_dir.mkdir(parents=True, exist_ok=True)
                stack.callback(shutil.rmtree, base_dir, True)
            else:
                base_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="sp4-review-")))
            eff_in = eff_in or (base_dir / "input")
            eff_sc = eff_sc or (base_dir / "scratch")
            eff_in.mkdir(parents=True, exist_ok=True)
            eff_sc.mkdir(parents=True, exist_ok=True)
        assert pre_gate.outbound_bytes is not None
        req = ReviewRunRequest(
            input_dir=eff_in, scratch_dir=eff_sc,
            prompt_text=pre_gate.outbound_bytes.decode("utf-8"), deadline_s=deadline_s,
        )
    except BaseException:
        stack.close()
        with contextlib.suppress(BrainError):
            _finish_without_commit(
                review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
                job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="cancelled",
                job_state=JobState.CANCELLED, terminal_reason="staging_failed", spawned=False, counted=False,
                cost_usd="unknown", fallback=None, now=now,
            )
        raise

    live_clock = getattr(job_svc, "_clock", None)
    prep_job_obj = prep.job

    def _prelaunch_gate() -> str | None:
        """The only launch decision. It reads the owner's stores, so only the owner thread may call it."""
        gate_now = live_clock.now() if live_clock is not None else now
        rcpt_verdict = verify_review_profile_receipt(
            host_receipt, current_fingerprint=eff_fp, registered_observer_channels=registered_observer_channels,
            now=gate_now, max_age_s=max_receipt_age_s, command_argv_matcher=command_argv_matcher,
        )
        if rcpt_verdict.state is not ReviewProfileState.VERIFIED:
            return "profile_unverified"
        if not is_running_lease(kernel_store, eff_lease):
            return "job_not_running"
        reserved = policy.read_skill_review_invocation(win.job_id, eff_lease.attempt)
        if reserved is None or reserved.utc_day != utc_day_for(gate_now):
            return "quota_exhausted"  # a reservation is only good for launches on its own UTC day
        if writer_epoch < review_store.current_restore_epoch():
            return "accounting_locked"
        if session_fence is not None and review_store.read_session_activity_fence(win.session_ref) != session_fence:
            return "session_reopened"
        gate_raw = review_store.load_task_provenance(
            task_id=win.task_id, session_ref=win.session_ref, owner_id=win.owner_id,
            repo_id=win.repo_id, checkout_id=win.checkout_id, now=gate_now,
        )
        gate_snap = filter_snapshot_to_pinned(
            gate_raw, pinned_refs=pinned_refs, fallback_event_ids=win.event_refs
        )
        if gate_snap.session_record is None:
            return "binding_mismatch"
        gate_cands = tuple(to_review_candidate_item(r) for r in gate_snap.candidates)
        if any(selected.candidate not in gate_cands for selected in prep_job_obj.selected_items):
            return "source_unavailable"  # what was prepared is no longer exactly what this task holds
        gate_live = build_live_context(
            win=win, snap=gate_snap, session_record=gate_snap.session_record, principal=eff_principal,
            policy=policy, review_store=review_store, host_receipt=host_receipt, current_fingerprint=eff_fp,
            registered_observer_channels=registered_observer_channels, max_receipt_age_s=max_receipt_age_s,
            now=gate_now, attempt=eff_lease.attempt, require_live_reservation=True,
            command_argv_matcher=command_argv_matcher,
        )
        gate_res = recheck_before_send(job=prep_job_obj, live=gate_live, fallback_candidates=gate_cands)
        if not gate_res.allowed_to_send:
            return gate_res.blocked_reason or "source_unavailable"
        return None

    return PreparedReviewExecution(
        win=win, lease=eff_lease, prep_job=prep.job, live_send=live_send, send_cands=send_cands,
        review_runner=review_runner, request=req, skill_store=skill_store, privacy_filter=privacy_filter,
        writer_epoch=writer_epoch, now=now, stack=stack, prelaunch_gate=_prelaunch_gate,
    )


def execute_review_job_op(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_svc: JobService,
    writer_epoch: int,
    job_id: str,
    host_receipt: ReviewHostReceipt | None,
    current_fingerprint: ReviewProfileFingerprint | None,
    registered_observer_channels: frozenset[str],
    max_receipt_age_s: int,
    review_runner: ReviewRunnerPort | None,
    skill_store: SkillStorePort | None,
    privacy_filter: PrivacyFilter,
    now: datetime,
    scratch_dir: Path | None = None,
    input_dir: Path | None = None,
    review_workspace_root: Path | None = None,
    deadline_s: float = DEFAULT_REVIEW_DEADLINE_S,
    principal: Principal | None = None,
    lease: JobLease | None = None,
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
) -> ReviewJobExecutionOutcome:
    """Execute one admitted SP4 review job synchronously (for callers outside the owner loop)."""
    prep = prepare_review_job_op(
        review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
        job_svc=job_svc, writer_epoch=writer_epoch, job_id=job_id, host_receipt=host_receipt,
        current_fingerprint=current_fingerprint, registered_observer_channels=registered_observer_channels,
        max_receipt_age_s=max_receipt_age_s, review_runner=review_runner, skill_store=skill_store,
        privacy_filter=privacy_filter, now=now, scratch_dir=scratch_dir, input_dir=input_dir,
        review_workspace_root=review_workspace_root, deadline_s=deadline_s, principal=principal,
        lease=lease, command_argv_matcher=command_argv_matcher,
    )
    if isinstance(prep, ReviewJobExecutionOutcome):
        return prep
    run_res, raw_output = run_prepared_review_subprocess(prep)
    live_clock = getattr(job_svc, "_clock", None)
    fin_now = live_clock.now() if live_clock is not None else now
    return finalize_review_job_op(
        prep, run_res, raw_output,
        review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
        job_svc=job_svc, now=fin_now,
    )


def execute_service_review_job(
    svc: SkillReviewService,
    *,
    job_id: str,
    scratch_dir: Path | None = None,
    input_dir: Path | None = None,
    deadline_s: float = DEFAULT_REVIEW_DEADLINE_S,
    principal: Principal | None = None,
    lease: JobLease | None = None,
) -> ReviewJobExecutionOutcome:
    """Thin service wrapper for ``SkillReviewService.execute_review_job``."""
    ks, job_svc = svc._ensure_kernel()
    return execute_review_job_op(
        review_store=svc._review_store, policy=svc._policy, kernel_store=ks, blob_stager=svc._blob_stager,
        job_svc=job_svc, writer_epoch=svc._writer_epoch, job_id=job_id, host_receipt=svc._host_receipt,
        current_fingerprint=svc._current_fingerprint, registered_observer_channels=svc._observer_channels,
        max_receipt_age_s=svc._max_receipt_age_s, review_runner=svc._review_runner,
        skill_store=svc._skill_store, privacy_filter=svc._privacy_filter, now=svc._clock.now(),
        scratch_dir=scratch_dir, input_dir=input_dir, review_workspace_root=svc._review_workspace_root,
        deadline_s=deadline_s, principal=principal, lease=lease, command_argv_matcher=svc._command_argv_matcher,
    )


def prepare_service_next_queued_review(
    svc: SkillReviewService, *, deadline_s: float = DEFAULT_REVIEW_DEADLINE_S
) -> ReviewJobExecutionOutcome | PreparedReviewExecution | None:
    """Lease the earliest queued ``skill_review`` job and run owner-thread preflight."""
    from superbrain.domain.improvement.admission import SKILL_REVIEW_JOB_KIND

    ks, job_svc = svc._ensure_kernel()
    lease = job_svc.lease_next_for_kinds(svc._writer_epoch, svc._clock.now(), (SKILL_REVIEW_JOB_KIND,))
    if lease is None:
        return None
    return prepare_review_job_op(
        review_store=svc._review_store, policy=svc._policy, kernel_store=ks, blob_stager=svc._blob_stager,
        job_svc=job_svc, writer_epoch=svc._writer_epoch, job_id=lease.job_id, host_receipt=svc._host_receipt,
        current_fingerprint=svc._current_fingerprint, registered_observer_channels=svc._observer_channels,
        max_receipt_age_s=svc._max_receipt_age_s, review_runner=svc._review_runner,
        skill_store=svc._skill_store, privacy_filter=svc._privacy_filter, now=svc._clock.now(),
        review_workspace_root=svc._review_workspace_root, deadline_s=deadline_s, lease=lease,
        command_argv_matcher=svc._command_argv_matcher,
    )


def finalize_service_review_run(
    svc: SkillReviewService,
    prepared: PreparedReviewExecution,
    run_res: ReviewRunResult,
    raw_output: bytes | None,
) -> ReviewJobExecutionOutcome:
    """Commit or settle a background ``PreparedReviewExecution`` on the owner thread."""
    ks, job_svc = svc._ensure_kernel()
    return finalize_review_job_op(
        prepared, run_res, raw_output,
        review_store=svc._review_store, policy=svc._policy, kernel_store=ks, blob_stager=svc._blob_stager,
        job_svc=job_svc, now=svc._clock.now(),
    )


def process_service_next_queued_review(
    svc: SkillReviewService, *, deadline_s: float = DEFAULT_REVIEW_DEADLINE_S
) -> ReviewJobExecutionOutcome | None:
    """Lease the earliest queued ``skill_review`` job on ``svc`` and execute it synchronously."""
    prep = prepare_service_next_queued_review(svc, deadline_s=deadline_s)
    if prep is None or isinstance(prep, ReviewJobExecutionOutcome):
        return prep
    run_res, raw_output = run_prepared_review_subprocess(prep)
    return finalize_service_review_run(svc, prep, run_res, raw_output)
