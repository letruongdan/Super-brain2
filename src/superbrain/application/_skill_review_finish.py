"""Post-runner settlement and transactional candidate commit helpers for SP4 skill review."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from superbrain.application._skill_review_commit_prep import prepare_candidate_commit_payload
from superbrain.application._skill_review_context import (
    SqliteReviewPolicyView,
    persist_fallback,
    read_runner_output_bytes,
)
from superbrain.application._skill_review_lifecycle import (
    _decode_settlement,
    _settle_provider_and_policy_attempt,
    finish_review_window_and_settle,
)
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobErrorCode,
    JobLease,
    JobState,
    ObjectRef,
    SkillRef,
    result_descriptor,
)
from superbrain.domain.improvement import (
    PreparedReviewJob,
    ReviewCandidateItem,
    ReviewLiveContext,
    SkillReviewFallback,
    build_skill_review_fallback,
    parse_review_output_v1,
)
from superbrain.domain.improvement._review_models import candidate_pool, policy_read_failed_fallback
from superbrain.ports._skill_ports import SkillStorePort
from superbrain.ports._skill_review_store import (
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    SkillReviewWindowRow,
)
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort
from superbrain.ports.skill_review import (
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewRunnerPort,
    ReviewRunRequest,
    ReviewRunResult,
)

DISCARD_PRELAUNCH_REASONS: frozenset[str] = frozenset(
    {
        "agent_already_submitted_skill",
        "binding_mismatch",
        "session_still_active",
        "session_reopened",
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


@dataclass(frozen=True)
class PreparedReviewExecution:
    """Owner-thread preflight result ready for off-thread ``ReviewRunnerPort.run``."""

    win: SkillReviewWindowRow
    lease: JobLease
    prep_job: PreparedReviewJob
    live_send: ReviewLiveContext
    send_cands: tuple[ReviewCandidateItem, ...]
    review_runner: ReviewRunnerPort
    request: ReviewRunRequest
    skill_store: SkillStorePort | None
    privacy_filter: PrivacyFilter
    writer_epoch: int
    now: datetime
    stack: contextlib.ExitStack
    prelaunch_gate: Callable[[], str | None] | None = None


def finish_without_commit(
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
    """Settle a failed, cancelled, or discarded review window without skill commit."""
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


def run_prepared_review_subprocess(
    prepared: PreparedReviewExecution,
) -> tuple[ReviewRunResult, bytes | None]:
    """Execute only the external ``ReviewRunnerPort`` call (thread-safe, zero SQLite access)."""
    req_for_run = prepared.request
    inner_err: list[str] = []
    if prepared.prelaunch_gate is not None:
        gate_fn = prepared.prelaunch_gate
        gate_err = gate_fn()
        if gate_err is not None:
            return (
                ReviewRunResult(
                    spawned=False,
                    verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, gate_err),
                    exit_code=None,
                    timed_out=False,
                    output_path=None,
                    fallback_reason=gate_err,
                ),
                None,
            )
        orig_req_gate = prepared.request.prelaunch_gate

        def _inner_gate() -> bool:
            if orig_req_gate is not None and orig_req_gate() is not True:
                return False
            err = gate_fn()
            if err is not None:
                inner_err.append(err)
                return False
            return True

        req_for_run = replace(prepared.request, prelaunch_gate=_inner_gate)
    try:
        run_res = prepared.review_runner.run(
            receipt=prepared.live_send.host_receipt,
            current_fingerprint=prepared.live_send.current_fingerprint,
            request=req_for_run,
            now=prepared.now,
        )
    except Exception:  # noqa: BLE001
        log_failure("review_run")
        # The host may have run before this failed (e.g. in cleanup): never settle it as "not run, cost 0".
        return (
            ReviewRunResult(
                spawned=True,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, "runner_failed"),
                exit_code=None,
                timed_out=False,
                output_path=None,
                fallback_reason="runner_failed",
            ),
            None,
        )
    if not run_res.spawned and run_res.fallback_reason == "prelaunch_gate_blocked" and inner_err:
        return (
            replace(
                run_res,
                verdict=ReviewProfileVerdict(ReviewProfileState.UNKNOWN, inner_err[-1]),
                fallback_reason=inner_err[-1],
            ),
            None,
        )
    raw_output: bytes | None = None
    if run_res.spawned and not run_res.timed_out and run_res.exit_code == 0:
        try:
            raw_output = read_runner_output_bytes(prepared.review_runner, run_res)
        except Exception:  # noqa: BLE001 - it did run: unreadable output is a parse failure, not "not run"
            log_failure("review_output_read")
            raw_output = None
    return run_res, raw_output


def _build_post_run_fallback(
    prepared: PreparedReviewExecution,
    run_res: ReviewRunResult,
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    now: datetime,
) -> tuple[SkillReviewFallback, str | None]:
    win_dig = prepared.prep_job.internal_metadata.window_digest
    reason = run_res.fallback_reason or "runner_failed"
    try:
        post_view = SqliteReviewPolicyView(policy, review_store, now=now)
        pool = candidate_pool(prepared.prep_job, prepared.send_cands)
        fb = build_skill_review_fallback(
            owner_id=prepared.live_send.owner_id,
            repo_id=prepared.live_send.repo_id,
            checkout_id=prepared.live_send.checkout_id,
            task_id=prepared.live_send.task_id,
            session_ref=prepared.live_send.session_ref,
            reason=reason,
            manual_submission_enabled=True,
            principal=prepared.live_send.principal,
            candidates=pool,
            policy_view=post_view,
            source_window_digest=win_dig,
        )
        return fb, None
    except Exception:  # noqa: BLE001
        log_failure("review_post_run_policy")
        return (
            policy_read_failed_fallback(prepared.live_send.task_id, prepared.live_send.session_ref, win_dig),
            "post_run_policy_read_failed",
        )


def finalize_review_job_op(
    prepared: PreparedReviewExecution,
    run_res: ReviewRunResult,
    raw_output: bytes | None,
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_svc: JobService,
    now: datetime,
) -> ReviewJobExecutionOutcome:
    """Validate runner output and atomically commit or settle on the owner thread."""
    win = prepared.win
    eff_lease = prepared.lease
    writer_epoch = prepared.writer_epoch
    try:
        if not run_res.spawned:
            term_reason = run_res.fallback_reason or "profile_unverified"
            is_discard = term_reason in DISCARD_PRELAUNCH_REASONS
            fb = (
                None
                if is_discard
                else _build_post_run_fallback(prepared, run_res, review_store=review_store, policy=policy, now=now)[0]
            )
            return finish_without_commit(
                review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
                job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win,
                window_status=("discarded" if is_discard else "cancelled"),
                job_state=JobState.CANCELLED, terminal_reason=term_reason,
                spawned=False, counted=False, cost_usd="unknown", fallback=fb, now=now,
            )
        if run_res.timed_out or run_res.exit_code != 0:
            err = JobErrorCode.DEADLINE_EXCEEDED if run_res.timed_out else None
            fb, fb_reason = _build_post_run_fallback(
                prepared, run_res, review_store=review_store, policy=policy, now=now
            )
            reason = run_res.fallback_reason or fb_reason or (
                "deadline_exceeded" if run_res.timed_out else "runner_failed"
            )
            win_st = "cancelled" if run_res.timed_out else "discarded"
            j_st = JobState.FAILED if run_res.timed_out else JobState.CANCELLED
            return finish_without_commit(
                review_store=review_store, policy=policy, kernel_store=kernel_store, blob_stager=blob_stager,
                job_svc=job_svc, writer_epoch=writer_epoch, lease=eff_lease, win=win, window_status=win_st,
                job_state=j_st, terminal_reason=reason, job_error=err, spawned=True, counted=True,
                cost_usd="unknown", fallback=fb, now=now,
            )

        try:
            if raw_output is None:
                raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
            parsed = parse_review_output_v1(raw_output)
        except BrainError:
            return finish_without_commit(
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

        if prepared.skill_store is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill_store required to commit review candidate")

        try:
            episode_id, commit_payload = prepare_candidate_commit_payload(
                parsed=parsed, win=win, prepared_job=prepared.prep_job, skill_store=prepared.skill_store,
                review_store=review_store, policy=policy, privacy_filter=prepared.privacy_filter, now=now,
            )
        except BrainError as exc:
            discard_code = "blocked_by_policy" if exc.code is ErrorCode.CAPABILITY_UNAVAILABLE else "invalid_candidate"
            if "privacy filter" in exc.message:
                discard_code = "privacy_filter_rejected"
            return finish_without_commit(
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
    finally:
        prepared.stack.close()
