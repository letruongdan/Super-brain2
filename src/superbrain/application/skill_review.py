"""Unified SP4-1 post-session skill review admission, slot coordinator, quota accounting, & MCP surface."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal

from superbrain.application import _skill_review_exec as sexec
from superbrain.application import _skill_review_lifecycle as slife
from superbrain.application import _skill_review_mcp as smcp
from superbrain.application import _skill_review_preflight as spreflight
from superbrain.application._skill_review_exec import DEFAULT_REVIEW_DEADLINE_S
from superbrain.application._skill_review_exec import ReviewJobExecutionOutcome as ReviewJobExecutionOutcome
from superbrain.application._skill_review_preflight import SkillReviewAdmissionResult as SkillReviewAdmissionResult
from superbrain.application.dispatch import PreparedEffect
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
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
)
from superbrain.ports._skill_ports import SkillStorePort
from superbrain.ports._skill_review_store import (
    ExposedReviewEvent,
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    TaskBindingInfo,
)
from superbrain.ports.clock import Clock
from superbrain.ports.continuity import RecipientProfile
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort
from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint, ReviewRunnerPort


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
        skill_store: SkillStorePort | None = None,
        review_runner: ReviewRunnerPort | None = None,
        privacy_filter: PrivacyFilter | None = None,
        review_workspace_root: Path | None = None,
        command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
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
        self._skill_store = skill_store
        self._review_runner = review_runner
        self._privacy_filter = privacy_filter if privacy_filter is not None else PrivacyFilter()
        self._review_workspace_root = review_workspace_root
        self._command_argv_matcher = command_argv_matcher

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
        skill_store: SkillStorePort | None = None,
        review_runner: ReviewRunnerPort | None = None,
        review_workspace_root: Path | None = None,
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
        if skill_store is not None:
            self._skill_store = skill_store
        if review_runner is not None:
            self._review_runner = review_runner
        if review_workspace_root is not None:
            self._review_workspace_root = review_workspace_root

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
            source_refs=tuple(item.source_ref for item in exposed),
            session_fence=self._review_store.read_session_activity_fence(binding.session_ref),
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
            block_reason = slife.resolve_quota_block_reason(
                self._policy, owner_id=owner_id, repo_id=repo_id, now=now
            )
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
                resolved = ks.transact(
                    lambda tx: spreflight.resolve_admission_revision_conflict(
                        self._review_store,
                        tx,
                        trigger_source=trigger_source,
                        owner_id=owner_id,
                        repo_id=repo_id,
                        checkout_id=checkout_id,
                        task_id=task_id,
                        binding=binding,
                        win_digest=win_digest,
                    )
                )
                if resolved is not None:
                    return resolved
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
        ks, job_svc = self._ensure_kernel()
        return slife.reserve_provider_invocation_and_quota(
            review_store=self._review_store,
            policy=self._policy,
            job_svc=job_svc,
            lease=lease,
            max_amount=max_amount,
            now=self._clock.now(),
            kernel_store=ks,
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
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str | None,
        now: datetime,
        principal: Principal | None = None,
    ) -> tuple[tuple[str, ...], dict[str, JsonValue] | None]:
        """Compute live ``degraded_codes`` and optional ``SkillReviewSeam`` for ``prepare_task``."""
        return smcp.query_prepare_task_seam(
            self,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            task_id=task_id,
            now=now,
            principal=principal,
        )

    def execute_review_job(
        self,
        *,
        job_id: str,
        scratch_dir: Path | None = None,
        input_dir: Path | None = None,
        deadline_s: float = DEFAULT_REVIEW_DEADLINE_S,
        principal: Principal | None = None,
        lease: JobLease | None = None,
    ) -> ReviewJobExecutionOutcome:
        """Execute one admitted ``skill_review`` job with live O9/ACL recheck and atomic commit."""
        return sexec.execute_service_review_job(
            self,
            job_id=job_id,
            scratch_dir=scratch_dir,
            input_dir=input_dir,
            deadline_s=deadline_s,
            principal=principal,
            lease=lease,
        )

    def process_next_queued_review(
        self, *, deadline_s: float = DEFAULT_REVIEW_DEADLINE_S
    ) -> ReviewJobExecutionOutcome | None:
        """Lease and execute the next queued ``skill_review`` job if due."""
        return sexec.process_service_next_queued_review(self, deadline_s=deadline_s)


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
