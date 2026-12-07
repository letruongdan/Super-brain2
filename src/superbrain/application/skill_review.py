"""Unified SP4-1 post-session skill review admission, slot coordinator, quota accounting, & MCP surface."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from superbrain.application import _skill_review_lifecycle as slife
from superbrain.application import _skill_review_mcp as smcp
from superbrain.application import _skill_review_preflight as spreflight
from superbrain.application._skill_review_preflight import (
    SkillReviewAdmissionResult as SkillReviewAdmissionResult,
)
from superbrain.application.dispatch import PreparedEffect
from superbrain.application.jobs import JobService
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    Call,
    CallContext,
    JobErrorCode,
    JobLease,
    JobState,
    ObjectRef,
    Principal,
    RepoPolicy,
    Scope,
    SkillRef,
)
from superbrain.domain.improvement.admission import (
    DEFAULT_OBSERVER_CHANNEL_ID,
    DEFAULT_RECEIPT_MAX_AGE_S,
    utc_day_for,
)
from superbrain.ports._skill_review_store import (
    ExposedReviewEvent,
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    TaskBindingInfo,
)
from superbrain.ports.clock import Clock
from superbrain.ports.continuity import RecipientProfile
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort
from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint


class SkillReviewService:
    """Unified SP4-1 coordinator for auto post-session review, manual ``request_improvement``,
    single task-slot concurrency, UTC daily rollout quota (20/day), O9 pre-send gating & markers.
    """

    def __init__(
        self,
        *,
        review_store: SkillReviewStorePort,
        policy: SkillReviewPolicyPort,
        kernel_store: KernelStorePort,
        blob_stager: KernelBlobStagePort,
        job_service: JobService,
        clock: Clock,
        writer_epoch: int,
        host_receipt: ReviewHostReceipt | None = None,
        current_fingerprint: ReviewProfileFingerprint | None = None,
        registered_observer_channels: frozenset[str] = frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        max_receipt_age_s: int = DEFAULT_RECEIPT_MAX_AGE_S,
    ) -> None:
        self._review_store = review_store
        self._policy = policy
        self._kernel_store = kernel_store
        self._blob_stager = blob_stager
        self._job_service = job_service
        self._clock = clock
        self._writer_epoch = writer_epoch
        self._host_receipt = host_receipt
        self._current_fingerprint = current_fingerprint
        self._observer_channels = registered_observer_channels
        self._max_receipt_age_s = max_receipt_age_s

    def _ensure_kernel(self) -> tuple[KernelStorePort, JobService]:
        return self._kernel_store, self._job_service

    def rebind(
        self,
        *,
        review_store: SkillReviewStorePort,
        policy: SkillReviewPolicyPort,
        kernel_store: KernelStorePort,
        blob_stager: KernelBlobStagePort,
        job_service: JobService,
        writer_epoch: int,
        host_receipt: ReviewHostReceipt | None = None,
        current_fingerprint: ReviewProfileFingerprint | None = None,
    ) -> None:
        self._review_store = review_store
        self._policy = policy
        self._kernel_store = kernel_store
        self._blob_stager = blob_stager
        self._job_service = job_service
        self._writer_epoch = writer_epoch
        if host_receipt is not None:
            self._host_receipt = host_receipt
        if current_fingerprint is not None:
            self._current_fingerprint = current_fingerprint

    def _evaluate_blocking_reason(
        self,
        *,
        owner_id: str,
        repo_id: str,
        repo_policy: RepoPolicy | None,
        segment_profiles: tuple[RecipientProfile, ...],
        now: datetime,
    ) -> str | None:
        return spreflight.evaluate_blocking_reason(
            self,
            owner_id=owner_id,
            repo_id=repo_id,
            repo_policy=repo_policy,
            segment_profiles=segment_profiles,
            now=now,
        )

    def _record_and_build_fallback(
        self,
        *,
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        session_ref: str,
        win_digest: str,
        internal_reason: str,
        material_refs: tuple[ObjectRef, ...],
        now: datetime,
    ) -> SkillReviewAdmissionResult:
        return spreflight.record_and_build_fallback(
            self,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            session_ref=session_ref,
            win_digest=win_digest,
            internal_reason=internal_reason,
            material_refs=material_refs,
            now=now,
        )

    def _preflight_review(
        self,
        *,
        trigger_source: Literal["auto", "manual"],
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str | None,
        principal: Principal,
        now: datetime,
    ) -> tuple[
        SkillReviewAdmissionResult | None,
        tuple[TaskBindingInfo, int, tuple[ExposedReviewEvent, ...], str] | None,
    ]:
        return spreflight.preflight_review(
            self,
            trigger_source=trigger_source,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=session_ref,
            principal=principal,
            now=now,
        )

    def _admit_review(
        self,
        *,
        trigger_source: Literal["auto", "manual"],
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str | None,
        principal: Principal,
    ) -> SkillReviewAdmissionResult:
        now = self._clock.now()
        early, prepped = self._preflight_review(
            trigger_source=trigger_source,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=session_ref,
            principal=principal,
            now=now,
        )
        if early is not None:
            return early
        assert prepped is not None
        binding, window_no, exposed, win_digest = prepped
        assert self._current_fingerprint is not None and self._host_receipt is not None

        ks, job_svc = self._ensure_kernel()
        event_ids = tuple(item.event.event_id for item in exposed)
        spec, payload_bytes, req_digest = slife.build_review_job_spec(
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=binding.session_ref,
            window_no=window_no,
            source_window_digest=win_digest,
            event_ids=event_ids,
            fingerprint=self._current_fingerprint,
            receipt=self._host_receipt,
        )
        pre_job_id = new_id()
        try:
            inv_id = slife.reserve_quota_for_window(
                self._policy,
                job_id=pre_job_id,
                attempt=1,
                task_id=task_id,
                owner_id=owner_id,
                repo_id=repo_id,
                writer_epoch=self._writer_epoch,
                now=now,
            )
        except BrainError:
            q_stat = self._policy.read_skill_review_quota_status(
                owner_id=owner_id, repo_id=repo_id, utc_day=utc_day_for(now)
            )
            block_reason = "accounting_locked" if q_stat.locked else "quota_exhausted"
            return self._record_and_build_fallback(
                task_id=task_id,
                owner_id=owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                session_ref=binding.session_ref,
                win_digest=win_digest,
                internal_reason=block_reason,
                material_refs=tuple(item.source_ref for item in exposed),
                now=now,
            )

        try:
            self._blob_stager.stage_blob(payload_bytes)
            job_ref = ks.transact(
                lambda tx: self._review_store.tx_admit_review_window(
                    tx,
                    job_id_hint_spec=spec,
                    enqueue_fn=lambda tx_, s_: job_svc.enqueue(tx_, s_, job_id=pre_job_id),
                    task_id=task_id,
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=checkout_id,
                    session_ref=binding.session_ref,
                    principal_id=binding.principal_id,
                    window_no=window_no,
                    trigger_source=trigger_source,
                    source_window_digest=win_digest,
                    event_ids=event_ids,
                    request_payload_digest=req_digest,
                    now=now,
                )
            )
        except BrainError as exc:
            slife.release_unused_quota_reservation(self._policy, invocation_id=inv_id, now=now)
            if exc.code is ErrorCode.REVISION_CONFLICT:
                slot = self._review_store.read_slot(task_id)
                expected_binding = (
                    binding.owner_id,
                    binding.repo_id,
                    binding.checkout_id,
                    binding.session_ref,
                    binding.principal_id,
                )
                if (
                    slot is not None
                    and slot.active_job_id is not None
                    and (slot.owner_id, slot.repo_id, slot.checkout_id, slot.session_ref, slot.principal_id)
                    == expected_binding
                ):
                    active_job = ks.transact(lambda tx: tx.read_job(slot.active_job_id or ""))
                    if active_job is not None and active_job.state in (
                        JobState.QUEUED,
                        JobState.LEASED,
                        JobState.RUNNING,
                    ):
                        if trigger_source == "manual" or slot.active_window_digest == win_digest:
                            return SkillReviewAdmissionResult(
                                admitted=False,
                                status="reused_active",
                                reason_code="active_slot_reused",
                                job_id=slot.active_job_id,
                                job_state=active_job.state,
                                window_no=slot.active_window_no,
                                window_digest=slot.active_window_digest,
                            )
                        return SkillReviewAdmissionResult(
                            admitted=False,
                            status="slot_busy",
                            reason_code="active_slot_occupied",
                            job_id=slot.active_job_id,
                            job_state=active_job.state,
                            window_no=slot.active_window_no,
                            window_digest=slot.active_window_digest,
                        )
            raise
        except BaseException:
            slife.release_unused_quota_reservation(self._policy, invocation_id=inv_id, now=now)
            raise

        return SkillReviewAdmissionResult(
            admitted=True,
            status="admitted",
            reason_code="admitted",
            job_id=job_ref.job_id,
            job_state=job_ref.state,
            window_no=window_no,
            window_digest=win_digest,
        )

    def trigger_post_session_review(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str,
        principal: Principal,
    ) -> SkillReviewAdmissionResult:
        """Unified automatic post-session admission trigger (same state machine as manual trigger)."""
        return self._admit_review(
            trigger_source="auto",
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=session_ref,
            principal=principal,
        )

    def admit_manual_review(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str | None = None,
        principal: Principal,
    ) -> SkillReviewAdmissionResult:
        """Unified manual admission entrypoint for ``request_improvement(job_kind='skill_review')``."""
        return self._admit_review(
            trigger_source="manual",
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            session_ref=session_ref,
            principal=principal,
        )

    def reserve_provider_invocation(self, lease: JobLease, max_amount: str = "0") -> str:
        """Create a ``ProviderInvocation`` reservation synced with ``policy.db`` review quota."""
        _, job_svc = self._ensure_kernel()
        return slife.reserve_provider_invocation_and_quota(
            review_store=self._review_store,
            policy=self._policy,
            job_svc=job_svc,
            lease=lease,
            max_amount=max_amount,
            now=self._clock.now(),
        )

    def record_late_usage(
        self, *, provider_invocation_id: str, review_invocation_id: str | None = None, cost_usd: str
    ) -> None:
        """Settle late usage after ``outcome_unknown`` or timeout across ``ProviderInvocation`` & quota table."""
        ks, job_svc = self._ensure_kernel()
        slife.record_late_invocation_usage(
            policy=self._policy,
            kernel_store=ks,
            job_svc=job_svc,
            provider_invocation_id=provider_invocation_id,
            review_invocation_id=review_invocation_id,
            cost_usd=cost_usd,
            now=self._clock.now(),
        )

    def finish_no_candidate(
        self, *, job_id: str, cost_usd: str = "unknown", lease: JobLease | None = None
    ) -> None:
        self._finish_common(
            job_id=job_id,
            window_status="succeeded_no_candidate",
            job_state=JobState.SUCCEEDED,
            spawned=True,
            counted=True,
            cost_usd=cost_usd,
            lease=lease,
        )

    def finish_candidate(
        self,
        *,
        job_id: str,
        kind: Literal["draft", "patch"],
        ref: SkillRef,
        cost_usd: str = "unknown",
        lease: JobLease | None = None,
    ) -> None:
        self._finish_common(
            job_id=job_id,
            window_status=("succeeded_draft" if kind == "draft" else "succeeded_patch"),
            job_state=JobState.SUCCEEDED,
            result_ref=ref,
            spawned=True,
            counted=True,
            cost_usd=cost_usd,
            lease=lease,
        )

    def finish_discarded(
        self,
        *,
        job_id: str,
        reason: str,
        invocation_spawned: bool,
        cost_usd: str = "unknown",
        lease: JobLease | None = None,
    ) -> None:
        self._finish_common(
            job_id=job_id,
            window_status="discarded",
            job_state=JobState.CANCELLED,
            terminal_reason=reason,
            spawned=invocation_spawned,
            counted=invocation_spawned,
            cost_usd=cost_usd,
            lease=lease,
        )

    def finish_parse_error(
        self, *, job_id: str, cost_usd: str = "unknown", lease: JobLease | None = None
    ) -> None:
        self._finish_common(
            job_id=job_id,
            window_status="discarded",
            job_state=JobState.CANCELLED,
            terminal_reason="parse_error",
            spawned=True,
            counted=True,
            cost_usd=cost_usd,
            lease=lease,
        )

    def finish_timeout_or_cancelled(
        self,
        *,
        job_id: str,
        timed_out: bool,
        reason: str = "deadline_exceeded",
        cost_usd: str = "unknown",
        lease: JobLease | None = None,
    ) -> None:
        self._finish_common(
            job_id=job_id,
            window_status="cancelled",
            job_state=JobState.FAILED if timed_out else JobState.CANCELLED,
            terminal_reason=reason,
            job_error=JobErrorCode.DEADLINE_EXCEEDED if timed_out else None,
            spawned=True,
            counted=True,
            cost_usd=cost_usd,
            lease=lease,
        )

    def _finish_common(
        self,
        *,
        job_id: str,
        window_status: str,
        job_state: JobState,
        terminal_reason: str | None = None,
        job_error: JobErrorCode | None = None,
        result_ref: SkillRef | None = None,
        spawned: bool,
        counted: bool,
        cost_usd: str,
        lease: JobLease | None = None,
    ) -> None:
        _, job_svc = self._ensure_kernel()
        slife.finish_review_window_and_settle(
            review_store=self._review_store,
            policy=self._policy,
            kernel_store=self._kernel_store,
            blob_stager=self._blob_stager,
            job_svc=job_svc,
            job_id=job_id,
            window_status=window_status,
            job_state=job_state,
            terminal_reason=terminal_reason,
            job_error=job_error,
            result_ref=result_ref,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            expected_writer_epoch=self._writer_epoch,
            expected_lease=lease,
            now=self._clock.now(),
        )

    def prepare_mcp_request_improvement(
        self, call: Call, ctx: CallContext, *, selected_scope: Scope | None, now: datetime
    ) -> PreparedEffect:
        """Prepare an atomic ``request_improvement(job_kind='skill_review')`` mutation."""
        return smcp.prepare_mcp_request_improvement(self, call, ctx, selected_scope=selected_scope, now=now)

    def render_request_improvement(
        self, result_id: str, principal: Principal, *, selected_scope: Scope | None
    ) -> dict[str, JsonValue]:
        return smcp.render_request_improvement(self, result_id, principal, selected_scope=selected_scope)

    def query_prepare_task_seam(
        self, *, owner_id: str, repo_id: str, checkout_id: str, task_id: str | None, now: datetime
    ) -> tuple[tuple[str, ...], dict[str, JsonValue] | None]:
        """Compute live ``degraded_codes`` and optional ``SkillReviewSeam`` for ``prepare_task``."""
        return smcp.query_prepare_task_seam(
            self, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, task_id=task_id, now=now
        )


def run_automatic_review_scan(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    clock: Clock,
    writer_epoch: int,
    review_service: SkillReviewService | None,
    max_scan: int = 256,
    scan_cursor: list[tuple[str, str] | None] | None = None,
) -> int:
    """Scan newly ended / IN_PROGRESS_UNKNOWN sessions on the daemon tick and invoke shared auto admission."""
    return smcp.run_automatic_review_scan(
        review_store=review_store,
        policy=policy,
        clock=clock,
        writer_epoch=writer_epoch,
        review_service=review_service,
        max_scan=max_scan,
        scan_cursor=scan_cursor,
    )
