"""Ports & value records for SP4-1 skill review store, slots, windows, markers & policy quotas."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    AuthSnapshot,
    InvocationState,
    JobErrorCode,
    JobLease,
    JobRef,
    JobSpec,
    JobState,
    LineageSet,
    ObjectRef,
    Principal,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.ports.capture import CaptureEventRecord
from superbrain.ports.continuity import (
    ExposureEvidence,
    ModelExchangeProof,
    RecipientProfile,
    SessionRecord,
    SessionSegmentRecord,
    SessionState,
)
from superbrain.ports.kernel import KernelTx

MAX_REVIEW_WINDOWS_PER_TASK = 2


def canonical_event_order_key(ev: CaptureEventRecord) -> tuple[int, str, str]:
    """Deterministic ordering key ``(sequence, event_id, producer_stream)`` for window items."""
    return (ev.sequence, ev.event_id, ev.producer_stream)


@dataclass(frozen=True)
class TaskBindingInfo:
    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    session_state: SessionState


@dataclass(frozen=True)
class ExposedReviewEvent:
    event: CaptureEventRecord
    payload_digest: str
    segment: SessionSegmentRecord
    completed_model_call_id: str
    source_ref: ObjectRef


@dataclass(frozen=True)
class SkillReviewSlotRow:
    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    active_job_id: str | None
    active_window_no: int | None
    active_window_digest: str | None
    last_window_no: int
    last_terminal_outcome: str | None
    last_terminal_reason: str | None
    last_window_event_refs: tuple[str, ...]
    last_terminal_job_id: str | None


@dataclass(frozen=True)
class SkillReviewWindowRow:
    job_id: str
    task_id: str
    window_no: int
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    trigger_source: str
    source_window_digest: str
    event_refs: tuple[str, ...]
    request_payload_digest: str
    status: str
    terminal_reason: str | None
    result_ref: SkillRef | None
    settlement_json: str | None = None


@dataclass(frozen=True)
class SkillReviewMarkerRow:
    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    marker_kind: str
    job_id: str | None
    result_ref: SkillRef | None
    source_window_digest: str | None
    restore_epoch: int


@dataclass(frozen=True)
class SkillReviewPendingRow:
    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    source_window_digest: str
    reason: str
    material_refs: tuple[ObjectRef, ...]
    blocked_by_policy: bool


@dataclass(frozen=True)
class SkillReviewQuotaStatus:
    """Effective UTC-day review quota & lock snapshot for ``(owner_id, repo_id, utc_day)``."""

    owner_id: str
    repo_id: str
    utc_day: str
    enabled: bool
    max_reviews_per_day: int
    used_today: int
    remaining: int
    locked: bool
    lock_reason: str | None


@dataclass(frozen=True)
class SkillReviewInvocationRecord:
    """Durable ``policy.db`` record for one SP4 skill review quota reservation / settlement."""

    invocation_id: str
    job_id: str
    attempt: int
    task_id: str
    owner_id: str
    repo_id: str
    utc_day: str
    writer_epoch: int
    state: str
    counted: bool
    spawned: bool
    cost_usd: str
    reserved_at: str
    settled_at: str | None
    pending_rollover_utc_day: str | None = None
    pending_rollover_writer_epoch: int | None = None


@dataclass(frozen=True)
class NewRecipientApprovalRecord:
    """Persistent repository approval authorizing review egress to a specific new ``RecipientProfile``."""

    approval_id: str
    owner_id: str
    repo_id: str
    target_profile: RecipientProfile
    approved: bool
    revoked: bool
    expires_at: str | None = None


@dataclass(frozen=True)
class ProvenanceCandidateRow:
    """SQLite-rehydrated candidate item before pure domain filtering in ``domain.improvement``."""

    item_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    task_id: str
    session_ref: str
    sequence: int
    recorded_at: str
    source_kind: str
    summary_kind: str
    source_ref: ObjectRef
    content: JsonValue
    content_digest: str
    backing_content_digest: str | None
    channel_kind: str
    source_segment: SessionSegmentRecord | None
    model_exchange: ModelExchangeProof | None
    lineage: LineageSet
    unknown_lineage: bool
    holder_kind: str
    holder_id: str | None
    declared_exposure: ExposureEvidence | None
    internal_receipt_ids: tuple[str, ...]
    carries_internal_ref: bool


@dataclass(frozen=True)
class TaskProvenanceSnapshot:
    """Authoritative SQLite provenance + window state snapshot for one ``(task_id, session_ref)``."""

    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    session_record: SessionRecord | None
    candidates: tuple[ProvenanceCandidateRow, ...]
    last_verified_model_call_seq: int | None
    last_verified_model_call_at: str | None
    agent_submitted_skill: bool
    review_success_marker_set: bool
    history_unknown_marker_set: bool
    has_review_material: bool


@dataclass(frozen=True)
class PendingSeamCandidate:
    """Pre-loaded checkout review candidate row used to assemble ``prepare_task`` fallback in ``O(1)`` opens."""

    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    session_ref: str
    principal_id: str
    session_state: SessionState
    slot: SkillReviewSlotRow | None
    exposed_events: tuple[ExposedReviewEvent, ...]
    pending_row: SkillReviewPendingRow | None = None


@dataclass(frozen=True)
class ReviewSkillCommitPayload:
    """Prepared skill revision + sanitized repo evidence for atomic SP4-3 review commit."""

    skill_id: str
    family_id: str
    variant_key: str
    owner_id: str
    scope: SkillScope
    repo_key: str
    source: SkillSource
    status: SkillStatus
    title: str
    l0_summary: str
    skill_md_bytes: bytes
    resources: tuple[tuple[str, bytes, str, bool], ...]
    tags: tuple[str, ...]
    capabilities: tuple[str, ...]
    closure_digest: str
    base_ref: SkillRef | None
    high_risk: bool
    indirect_command: bool
    sections: Mapping[str, str | None]
    expected_base_head_ref: SkillRef | None
    expected_base_scope: SkillScope | None
    expected_base_repo_key: str | None
    expected_base_variant_key: str | None
    similar_skill_refs: tuple[SkillRef, ...]
    project_content_warnings: tuple[str, ...]
    evidence_items: tuple[tuple[str, bytes], ...]
    expected_revision: int = 1
    expected_revision_epoch: int = 0


class SkillReviewStorePort(Protocol):
    """Port for SP4-1 review slots, windows, markers, exposed events, & transactions."""

    @property
    def schema_version(self) -> int: ...

    def current_restore_epoch(self) -> int: ...

    def resolve_task_session_binding(self, *, task_id: str) -> TaskBindingInfo | None: ...

    def read_session_activity_fence(self, session_ref: str) -> dict[str, JsonValue] | None: ...

    def verify_launch_barrier(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        task_id: str,
        session_ref: str,
        principal: Principal,
        job_id: str,
        attempt: int,
        writer_epoch: int,
        pinned_refs: tuple[ObjectRef, ...],
        session_fence: dict[str, JsonValue] | None,
        now: datetime,
    ) -> str | None: ...

    def read_marker(self, task_id: str) -> SkillReviewMarkerRow | None: ...

    def verify_marker_intact(self, marker: SkillReviewMarkerRow) -> tuple[bool, JobState | None]: ...

    def read_slot(self, task_id: str) -> SkillReviewSlotRow | None: ...

    def read_window_by_job(self, job_id: str) -> SkillReviewWindowRow | None: ...

    def has_agent_submitted_skill(self, *, task_id: str, owner_id: str) -> bool: ...

    def list_eligible_exposed_events(
        self,
        *,
        task_id: str,
        session_ref: str,
        now: datetime,
        target_profile: RecipientProfile | None = None,
    ) -> tuple[ExposedReviewEvent, ...]: ...

    def list_checkout_review_candidates(
        self, *, owner_id: str, repo_id: str, checkout_id: str
    ) -> tuple[str, ...]: ...

    def list_pending_auto_review_tasks(
        self, *, limit: int = 16, after: tuple[str, str] | None = None
    ) -> tuple[tuple[str, str, str, str, str, str, str], ...]: ...

    def read_open_provider_invocation_ids(self, job_id: str) -> tuple[tuple[str, int, InvocationState], ...]: ...

    def read_provider_invocations_for_job(
        self, job_id: str
    ) -> tuple[tuple[str, int, InvocationState, str | None], ...]: ...

    def list_terminal_windows_with_settlement(self) -> tuple[SkillReviewWindowRow, ...]: ...

    def tx_read_slot_job_and_digest(self, tx: KernelTx, task_id: str) -> tuple[str | None, str | None]: ...

    def tx_read_slot_for_reuse(self, tx: KernelTx, task_id: str) -> SkillReviewSlotRow | None: ...

    def tx_read_window_by_job(self, tx: KernelTx, job_id: str) -> SkillReviewWindowRow | None: ...

    def tx_read_marker(self, tx: KernelTx, task_id: str) -> SkillReviewMarkerRow | None: ...

    def tx_verify_marker_intact(self, tx: KernelTx, marker: SkillReviewMarkerRow) -> tuple[bool, JobState | None]: ...

    def tx_admit_review_window(
        self,
        tx: KernelTx,
        *,
        job_id_hint_spec: JobSpec,
        enqueue_fn: Callable[[KernelTx, JobSpec], JobRef],
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        session_ref: str,
        principal_id: str,
        window_no: int,
        trigger_source: str,
        source_window_digest: str,
        event_ids: tuple[str, ...],
        request_payload_digest: str,
        now: datetime,
    ) -> JobRef: ...

    def tx_finish_review_window(
        self,
        tx: KernelTx,
        *,
        job_id: str,
        window_status: str,
        job_state: JobState,
        terminal_reason: str | None = None,
        job_error: JobErrorCode | None = None,
        result_ref: SkillRef | None = None,
        expected_writer_epoch: int | None = None,
        expected_lease: JobLease | None = None,
        spawned: bool = False,
        counted: bool = False,
        cost_usd: str = "unknown",
        now: datetime,
    ) -> SkillReviewWindowRow: ...

    def upsert_pending_review(
        self,
        *,
        task_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        session_ref: str,
        source_window_digest: str,
        reason: str,
        material_refs: tuple[ObjectRef, ...],
        blocked_by_policy: bool,
        now: datetime,
    ) -> None: ...

    def load_task_provenance(
        self,
        *,
        task_id: str,
        session_ref: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        now: datetime,
    ) -> TaskProvenanceSnapshot: ...

    def is_source_blob_expired(self, *, source_ref: ObjectRef, now: datetime) -> bool: ...

    def has_source_read_acl(
        self,
        principal: Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: ObjectRef,
    ) -> bool: ...

    def query_checkout_pending_seam_candidates(
        self,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str,
        now: datetime,
        target_profile: RecipientProfile | None = None,
        principal_id: str | None = None,
    ) -> tuple[PendingSeamCandidate, ...]: ...

    def next_skill_revision_numbers(self, *, family_id: str) -> tuple[int, int]: ...

    def tx_commit_review_candidate(
        self,
        tx: KernelTx,
        *,
        job_id: str,
        window_status: str,
        episode_id: str,
        commit_payload: ReviewSkillCommitPayload,
        expected_writer_epoch: int | None = None,
        expected_lease: JobLease | None = None,
        spawned: bool = True,
        counted: bool = True,
        cost_usd: str = "unknown",
        now: datetime,
    ) -> tuple[SkillReviewWindowRow, SkillRef | None, tuple[str, ...]]: ...


class SkillReviewPolicyPort(Protocol):
    """Port for SP4-1 review quota, DR lock, invocation reservation, and principal/scope ACL."""

    @property
    def schema_version(self) -> int: ...

    def snapshot(self) -> AuthSnapshot: ...

    def allows(self, principal: Principal, scope: Scope | None, *, action: str) -> bool: ...

    def is_quarantined(self, digest: str) -> bool: ...

    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool: ...

    def is_skill_serving_blocked_by_dr_lock(self, live_restore_epoch: int) -> bool: ...

    def read_skill_review_quota_status(
        self, *, owner_id: str, repo_id: str, utc_day: str
    ) -> SkillReviewQuotaStatus: ...

    def reserve_skill_review_invocation(
        self,
        *,
        invocation_id: str,
        job_id: str,
        attempt: int,
        task_id: str,
        owner_id: str,
        repo_id: str,
        utc_day: str,
        writer_epoch: int,
        now: datetime,
    ) -> SkillReviewInvocationRecord: ...

    def settle_skill_review_invocation(
        self,
        *,
        invocation_id: str,
        spawned: bool,
        counted: bool,
        cost_usd: str = "unknown",
        outcome_unknown: bool = False,
        now: datetime,
    ) -> SkillReviewInvocationRecord: ...

    def rollback_skill_review_rollover(
        self,
        *,
        invocation_id: str,
        prev_utc_day: str,
        prev_writer_epoch: int,
    ) -> bool: ...

    def confirm_skill_review_rollover(self, *, invocation_id: str) -> bool: ...

    def list_pending_rollover_invocations(self) -> tuple[SkillReviewInvocationRecord, ...]: ...

    def read_skill_review_invocation_id(self, job_id: str, attempt: int | None = None) -> str | None: ...

    def read_skill_review_invocation(
        self, job_id: str, attempt: int
    ) -> SkillReviewInvocationRecord | None: ...

    def list_skill_review_invocation_attempts(
        self, job_id: str
    ) -> tuple[SkillReviewInvocationRecord, ...]: ...

    def find_skill_review_recipient_approval(
        self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
    ) -> NewRecipientApprovalRecord | None: ...


__all__ = [
    "ExposedReviewEvent",
    "MAX_REVIEW_WINDOWS_PER_TASK",
    "NewRecipientApprovalRecord",
    "PendingSeamCandidate",
    "ProvenanceCandidateRow",
    "ReviewSkillCommitPayload",
    "SkillReviewInvocationRecord",
    "SkillReviewMarkerRow",
    "SkillReviewPendingRow",
    "SkillReviewPolicyPort",
    "SkillReviewQuotaStatus",
    "SkillReviewSlotRow",
    "SkillReviewStorePort",
    "SkillReviewWindowRow",
    "TaskBindingInfo",
    "TaskProvenanceSnapshot",
    "canonical_event_order_key",
]
