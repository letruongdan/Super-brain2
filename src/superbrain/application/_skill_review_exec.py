"""SP4-2/SP4-3 runtime execution loop, lease lifecycle, and transactional candidate commit."""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.application._skill_review_commit_prep import prepare_candidate_commit_payload
from superbrain.application._skill_review_context import (
    SqliteReviewPolicyView,
    build_live_context,
    persist_fallback,
    read_runner_output_bytes,
    resolve_job_principal,
    to_review_candidate_item,
    unverified_profile_fingerprint,
)
from superbrain.application._skill_review_lifecycle import (
    _decode_settlement,
    _settle_provider_and_policy_attempt,
    finish_review_window_and_settle,
    reserve_provider_invocation_and_quota,
)
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobErrorCode,
    JobLease,
    JobState,
    KernelRecord,
    ObjectRef,
    Principal,
    SkillRef,
    result_descriptor,
)
from superbrain.domain.improvement import (
    SkillReviewFallback,
    execute_prepared_review,
    parse_review_output_v1,
    prepare_review_job,
    recheck_before_send,
)
from superbrain.ports._skill_ports import SkillStorePort
from superbrain.ports._skill_review_store import (
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    SkillReviewWindowRow,
)
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort, KernelTx
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewRunnerPort,
    ReviewRunRequest,
)

if TYPE_CHECKING:
    from superbrain.application.skill_review import SkillReviewService

DEFAULT_REVIEW_DEADLINE_S = 60.0
_DISCARD_GATE_REASONS: frozenset[str] = frozenset(
    {
        "agent_already_submitted_skill",
        "binding_mismatch",
        "session_still_active",
        "no_review_material",
        "review_success_marker_set",
        "skill_review_history_unknown",
    }
)


@dataclass(frozen=True)
class ReviewJobExecutionOutcome:
    """Structured result of running one SP4 skill-review worker attempt."""

    job_id: str
    spawned: bool
    window_status: str
    reason_code: str | None
    result_ref: SkillRef | None = None
    fallback: dict[str, JsonValue] | None = None
    episode_id: str | None = None
    evidence_ids: tuple[str, ...] = ()
    cost_usd: str = "unknown"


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


def _finish_without_commit(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_svc: JobService,
    writer_epoch: int,
    lease: JobLease,
    win: SkillReviewWindowRow,
    window_status: str,
    job_state: JobState,
    terminal_reason: str | None,
    job_error: JobErrorCode | None = None,
    spawned: bool,
    counted: bool,
    cost_usd: str,
    fallback: SkillReviewFallback | None,
    now: datetime,
) -> ReviewJobExecutionOutcome:
    finish_review_window_and_settle(
        review_store=review_store,
        policy=policy,
        kernel_store=kernel_store,
        blob_stager=blob_stager,
        job_svc=job_svc,
        job_id=win.job_id,
        window_status=window_status,
        job_state=job_state,
        terminal_reason=terminal_reason,
        job_error=job_error,
        result_ref=None,
        spawned=spawned,
        counted=counted,
        cost_usd=cost_usd,
        expected_writer_epoch=writer_epoch,
        expected_lease=lease,
        now=now,
    )
    fin = review_store.read_window_by_job(win.job_id) or win
    fb_dict = None
    if fallback is not None and fin.status not in ("succeeded_draft", "succeeded_patch", "succeeded_no_candidate"):
        fb_dict = persist_fallback(review_store, win=fin, fallback=fallback, now=now)
    return ReviewJobExecutionOutcome(
        job_id=win.job_id,
        spawned=spawned,
        window_status=fin.status,
        reason_code=fin.terminal_reason,
        result_ref=fin.result_ref,
        fallback=fb_dict,
        cost_usd=cost_usd,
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
    """Execute one admitted SP4 review job with pre-send recheck, strict parsing, and atomic commit."""
    win = review_store.read_window_by_job(job_id)
    if win is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill review window not found")
    if win.status not in ("queued", "leased", "running"):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill review window already terminal")

    snap = review_store.load_task_provenance(
        task_id=win.task_id, session_ref=win.session_ref, owner_id=win.owner_id,
        repo_id=win.repo_id, checkout_id=win.checkout_id, now=now,
    )
    eff_principal = resolve_job_principal(policy, snap, principal)
    eff_lease = _lease_or_start_review_job(
        kernel_store=kernel_store, job_svc=job_svc, writer_epoch=writer_epoch, job_id=job_id, expected_lease=lease
    )
    eff_fp = current_fingerprint if current_fingerprint is not None else unverified_profile_fingerprint()
    if snap.session_record is None:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="binding_mismatch", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )

    candidates = tuple(to_review_candidate_item(r) for r in snap.candidates)
    live_prep = build_live_context(
        win=win, snap=snap, session_record=snap.session_record, principal=eff_principal, policy=policy,
        review_store=review_store, host_receipt=host_receipt, current_fingerprint=eff_fp,
        registered_observer_channels=registered_observer_channels, max_receipt_age_s=max_receipt_age_s, now=now,
        command_argv_matcher=command_argv_matcher,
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

    snap_send = review_store.load_task_provenance(
        task_id=win.task_id, session_ref=win.session_ref, owner_id=win.owner_id,
        repo_id=win.repo_id, checkout_id=win.checkout_id, now=now,
    )
    if snap_send.session_record is None:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="binding_mismatch", spawned=False, counted=False,
            cost_usd="unknown", fallback=None, now=now,
        )
    send_cands = tuple(to_review_candidate_item(r) for r in snap_send.candidates)
    live_send = build_live_context(
        win=win, snap=snap_send, session_record=snap_send.session_record, principal=eff_principal, policy=policy,
        review_store=review_store, host_receipt=host_receipt, current_fingerprint=eff_fp,
        registered_observer_channels=registered_observer_channels, max_receipt_age_s=max_receipt_age_s, now=now,
        command_argv_matcher=command_argv_matcher,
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

    raw_output: bytes | None = None
    with contextlib.ExitStack() as stack:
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
        exec_res = execute_prepared_review(
            job=prep.job,
            live=live_send,
            runner=review_runner,
            request_template=ReviewRunRequest(
                input_dir=eff_in, scratch_dir=eff_sc, prompt_text="pending", deadline_s=deadline_s
            ),
            fallback_candidates=send_cands,
            post_run_policy_view_factory=lambda: SqliteReviewPolicyView(policy, review_store, now=now),
        )
        run_res = exec_res.run_result
        if (
            exec_res.gate_outcome.allowed_to_send
            and run_res is not None
            and run_res.spawned
            and not run_res.timed_out
            and run_res.exit_code == 0
        ):
            try:
                raw_output = read_runner_output_bytes(review_runner, run_res)
            except BrainError:
                raw_output = None

    if not exec_res.gate_outcome.allowed_to_send:
        reason = exec_res.gate_outcome.blocked_reason or "source_unavailable"
        win_st = "discarded" if exec_res.gate_outcome.discarded else "cancelled"
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status=win_st,
            job_state=JobState.CANCELLED, terminal_reason=reason, spawned=False, counted=False,
            cost_usd="unknown", fallback=exec_res.fallback, now=now,
        )

    assert run_res is not None
    if not run_res.spawned:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="cancelled",
            job_state=JobState.CANCELLED, terminal_reason=run_res.fallback_reason or "profile_unverified",
            spawned=False, counted=False, cost_usd="unknown", fallback=exec_res.fallback, now=now,
        )
    if run_res.timed_out or run_res.exit_code != 0:
        err = JobErrorCode.DEADLINE_EXCEEDED if run_res.timed_out else None
        reason = run_res.fallback_reason or ("deadline_exceeded" if run_res.timed_out else "runner_failed")
        win_st = "cancelled" if run_res.timed_out else "discarded"
        j_st = JobState.FAILED if run_res.timed_out else JobState.CANCELLED
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status=win_st,
            job_state=j_st, terminal_reason=reason, job_error=err, spawned=True, counted=True,
            cost_usd="unknown", fallback=exec_res.fallback, now=now,
        )

    try:
        if raw_output is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
        parsed = parse_review_output_v1(raw_output)
    except BrainError:
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason="parse_error", spawned=True, counted=True,
            cost_usd="unknown", fallback=None, now=now,
        )

    if parsed.outcome == "no_candidate":
        finish_review_window_and_settle(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, job_id=win.job_id, window_status="succeeded_no_candidate",
            job_state=JobState.SUCCEEDED, result_ref=None, spawned=True, counted=True,
            cost_usd=parsed.cost_usd, expected_writer_epoch=writer_epoch, expected_lease=eff_lease, now=now,
        )
        fin = review_store.read_window_by_job(win.job_id) or win
        return ReviewJobExecutionOutcome(
            job_id=win.job_id, spawned=True, window_status=fin.status, reason_code=fin.terminal_reason,
            result_ref=fin.result_ref, cost_usd=parsed.cost_usd,
        )

    if skill_store is None:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill_store required to commit review candidate")

    try:
        episode_id, commit_payload = prepare_candidate_commit_payload(
            parsed=parsed, win=win, prepared_job=prep.job, skill_store=skill_store,
            review_store=review_store, policy=policy, privacy_filter=privacy_filter, now=now,
        )
    except BrainError as exc:
        discard_code = "blocked_by_policy" if exc.code is ErrorCode.CAPABILITY_UNAVAILABLE else "invalid_candidate"
        if "privacy filter" in exc.message:
            discard_code = "privacy_filter_rejected"
        return _finish_without_commit(
            review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
            job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status="discarded",
            job_state=JobState.CANCELLED, terminal_reason=discard_code, spawned=True, counted=True,
            cost_usd=parsed.cost_usd, fallback=None, now=now,
        )

    win_status = "succeeded_draft" if parsed.candidate_kind == "draft" else "succeeded_patch"
    for _eid, ev_bytes in commit_payload.evidence_items:
        blob_stager.stage_blob(ev_bytes)
    blob_stager.stage_blob(commit_payload.skill_md_bytes)
    for _name, rbytes, _mime, _ex in commit_payload.resources:
        blob_stager.stage_blob(rbytes)
    pred_obj_ref = ObjectRef(
        kind="skill",
        id=commit_payload.skill_id,
        revision=commit_payload.expected_revision,
        digest=commit_payload.closure_digest,
        revision_epoch=commit_payload.expected_revision_epoch,
    )
    blob_stager.stage_blob(result_descriptor(win.job_id, (pred_obj_ref,)))

    fin_win, created_ref, ev_ids = kernel_store.transact(
        lambda tx: review_store.tx_commit_review_candidate(
            tx, job_id=win.job_id, window_status=win_status, episode_id=episode_id,
            commit_payload=commit_payload, expected_writer_epoch=writer_epoch, expected_lease=eff_lease,
            spawned=True, counted=True, cost_usd=parsed.cost_usd, now=now,
        )
    )
    t_attempt, t_spawned, t_counted, t_cost = _decode_settlement(
        fin_win.settlement_json,
        fallback_attempt=eff_lease.attempt,
        spawned=True,
        counted=True,
        cost_usd=parsed.cost_usd,
    )
    _settle_provider_and_policy_attempt(
        review_store=review_store, policy=policy, job_svc=job_svc, job_id=win.job_id,
        target_attempt=t_attempt, spawned=t_spawned, counted=t_counted, cost_usd=t_cost,
        now=now, kernel_store=kernel_store,
    )
    return ReviewJobExecutionOutcome(
        job_id=win.job_id,
        spawned=True,
        window_status=fin_win.status,
        reason_code=fin_win.terminal_reason,
        result_ref=created_ref,
        episode_id=episode_id if created_ref is not None else None,
        evidence_ids=ev_ids,
        cost_usd=t_cost,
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
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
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


def process_service_next_queued_review(
    svc: SkillReviewService, *, deadline_s: float = DEFAULT_REVIEW_DEADLINE_S
) -> ReviewJobExecutionOutcome | None:
    """Lease the earliest queued ``skill_review`` job on ``svc`` and execute it."""
    from superbrain.domain.improvement.admission import SKILL_REVIEW_JOB_KIND

    ks, job_svc = svc._ensure_kernel()
    lease = job_svc.lease_next_for_kinds(svc._writer_epoch, svc._clock.now(), (SKILL_REVIEW_JOB_KIND,))
    if lease is None:
        return None
    return execute_service_review_job(svc, job_id=lease.job_id, deadline_s=deadline_s, lease=lease)
