"""SQLite-backed policy view & live context builders for SP4-2/SP4-3 review execution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from superbrain.application._skill_review_lifecycle import build_wire_seam
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, RepoPolicy
from superbrain.domain.improvement import (
    NewRecipientApproval,
    ReviewCandidateItem,
    ReviewLiveContext,
    ReviewPolicyStoreView,
    ReviewSourceKind,
    SkillReviewFallback,
)
from superbrain.domain.improvement.admission import map_fallback_reason_to_wire, utc_day_for
from superbrain.ports._skill_review_store import (
    ProvenanceCandidateRow,
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    SkillReviewWindowRow,
    TaskProvenanceSnapshot,
)
from superbrain.ports.continuity import RecipientProfile, SessionRecord
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewRunnerPort,
    ReviewRunResult,
)


class SqliteReviewPolicyView(ReviewPolicyStoreView):
    """Fresh SQLite-backed ``ReviewPolicyStoreView`` capturing consistent policy/ACL state per call."""

    def __init__(self, policy: SkillReviewPolicyPort, review_store: SkillReviewStorePort, *, now: datetime) -> None:
        self._policy = policy
        self._review_store = review_store
        self._now = now
        self._snapshot = policy.snapshot()

    def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
        return self._snapshot.repo_policies.get(repo_id)

    def is_quarantined(self, digest: str) -> bool:
        return self._policy.is_quarantined(digest)

    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
        return self._policy.is_tombstoned(holder_kind, holder_id)

    def has_read_acl(
        self,
        principal: Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: ObjectRef,
    ) -> bool:
        return self._review_store.has_source_read_acl(
            principal,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            source_ref=source_ref,
        )

    def is_source_expired(self, source_ref: ObjectRef) -> bool:
        return self._review_store.is_source_blob_expired(source_ref=source_ref, now=self._now)

    def find_new_recipient_approval(
        self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
    ) -> NewRecipientApproval | None:
        rec = self._policy.find_skill_review_recipient_approval(
            owner_id=owner_id,
            repo_id=repo_id,
            target_profile=target_profile,
        )
        if rec is None:
            return None
        return NewRecipientApproval(
            approval_id=rec.approval_id,
            owner_id=rec.owner_id,
            repo_id=rec.repo_id,
            target_profile=rec.target_profile,
            approved=rec.approved,
            revoked=rec.revoked,
            expires_at=rec.expires_at,
        )


def to_review_candidate_item(row: ProvenanceCandidateRow) -> ReviewCandidateItem:
    """Convert storage ``ProvenanceCandidateRow`` into pure domain ``ReviewCandidateItem``."""
    return ReviewCandidateItem(
        item_id=row.item_id,
        owner_id=row.owner_id,
        repo_id=row.repo_id,
        checkout_id=row.checkout_id,
        task_id=row.task_id,
        session_ref=row.session_ref,
        sequence=row.sequence,
        recorded_at=row.recorded_at,
        source_kind=ReviewSourceKind(row.source_kind),
        summary_kind=row.summary_kind,
        source_ref=row.source_ref,
        content=row.content,
        content_digest=row.content_digest,
        backing_content_digest=row.backing_content_digest,
        channel_kind=row.channel_kind,
        source_segment=row.source_segment,
        model_exchange=row.model_exchange,
        lineage=row.lineage,
        unknown_lineage=row.unknown_lineage,
        holder_kind=row.holder_kind,
        holder_id=row.holder_id,
        declared_exposure=row.declared_exposure,
        internal_receipt_ids=row.internal_receipt_ids,
        carries_internal_ref=row.carries_internal_ref,
    )


def resolve_job_principal(
    policy: SkillReviewPolicyPort, snap: TaskProvenanceSnapshot, override: Principal | None
) -> Principal:
    auth = policy.snapshot()
    if override is not None:
        if override.owner_id != snap.owner_id or override.principal_id != snap.principal_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "principal binding mismatch for review execution")
        return override
    known = auth.principals.get(snap.principal_id)
    if known is not None and known.owner_id == snap.owner_id:
        return known
    harness_id = snap.session_record.harness_id if snap.session_record is not None else "claude-code"
    return Principal(
        principal_id=snap.principal_id,
        owner_id=snap.owner_id,
        harness_id=harness_id,
        machine_id="machine-local",
    )


def build_live_context(
    *,
    win: SkillReviewWindowRow,
    snap: TaskProvenanceSnapshot,
    session_record: SessionRecord,
    principal: Principal,
    policy: SkillReviewPolicyPort,
    review_store: SkillReviewStorePort,
    host_receipt: ReviewHostReceipt | None,
    current_fingerprint: ReviewProfileFingerprint,
    registered_observer_channels: frozenset[str],
    max_receipt_age_s: int,
    now: datetime,
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None,
) -> ReviewLiveContext:
    qstat = policy.read_skill_review_quota_status(
        owner_id=win.owner_id, repo_id=win.repo_id, utc_day=utc_day_for(now)
    )
    return ReviewLiveContext(
        job_id=win.job_id,
        principal=principal,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        checkout_id=win.checkout_id,
        task_id=win.task_id,
        session_ref=win.session_ref,
        session_record=session_record,
        target_profile=current_fingerprint.recipient_profile,
        current_fingerprint=current_fingerprint,
        host_receipt=host_receipt,
        registered_observer_channels=registered_observer_channels,
        policy_view=SqliteReviewPolicyView(policy, review_store, now=now),
        now=now,
        has_review_material=snap.has_review_material,
        agent_submitted_skill=snap.agent_submitted_skill,
        review_success_marker_set=snap.review_success_marker_set,
        history_unknown_marker_set=snap.history_unknown_marker_set,
        last_verified_model_call_seq=snap.last_verified_model_call_seq,
        last_verified_model_call_at=snap.last_verified_model_call_at,
        max_receipt_age_s=max_receipt_age_s,
        accounting_locked=qstat.locked,
        quota_remaining=qstat.remaining if qstat.enabled else 0,
        command_argv_matcher=command_argv_matcher,
    )


def persist_fallback(
    review_store: SkillReviewStorePort,
    *,
    win: SkillReviewWindowRow,
    fallback: SkillReviewFallback,
    now: datetime,
) -> dict[str, JsonValue]:
    refs = fallback.material_refs if fallback.material_refs is not None else ()
    wire_reason, is_pol_blocked = map_fallback_reason_to_wire(fallback.reason)
    blocked_pol = is_pol_blocked or not fallback.requires_agent_submission
    wire_seam = build_wire_seam(
        task_id=win.task_id,
        session_ref=win.session_ref,
        source_window_digest=fallback.source_window_digest,
        internal_reason=fallback.reason,
        material_refs=refs,
    )
    review_store.upsert_pending_review(
        task_id=win.task_id,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        checkout_id=win.checkout_id,
        session_ref=win.session_ref,
        source_window_digest=fallback.source_window_digest,
        reason=wire_reason,
        material_refs=refs,
        blocked_by_policy=blocked_pol,
        now=now,
    )
    return wire_seam


def unverified_profile_fingerprint() -> ReviewProfileFingerprint:
    unknown_prof = RecipientProfile(
        harness_id="unknown",
        provider_endpoint_digest="unknown",
        model_config_digest="unknown",
        account_digest="unknown",
    )
    return ReviewProfileFingerprint(
        os_name="unknown",
        harness_id="unknown",
        host_version="unknown",
        command_argv=("unknown",),
        profile_config_digest="0" * 64,
        recipient_profile=unknown_prof,
    )


def read_runner_output_bytes(runner: ReviewRunnerPort, run_res: ReviewRunResult) -> bytes:
    read_verified = getattr(runner, "read_verified_output", None)
    if callable(read_verified):
        raw = read_verified(run_res)
        if not isinstance(raw, bytes):
            raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
        return raw
    out_path = run_res.output_path
    if out_path is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "parse_error")
    if out_path.is_symlink() or not out_path.is_file():
        raise BrainError(ErrorCode.INVALID_INPUT, "unsafe_output_path")
    return out_path.read_bytes()
