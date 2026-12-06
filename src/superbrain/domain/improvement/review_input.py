"""Pure domain selection, outbound projection, pre-send recheck, and fallback for SP4-2 (§8.10, §14.2)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from superbrain.core import canonical, errors, jsonvalue, kernel
from superbrain.ports import capture, continuity, skill_review

REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"
REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"
REVIEW_WINDOW_DIGEST_SCHEMA_VERSION = 1
MAX_REVIEW_OUTBOUND_BYTES = 32 * 1024
FORBIDDEN_OUTBOUND_CONTENT_KEYS: frozenset[str] = frozenset({
    "build_digest", "completed_model_call_id", "event_ref", "field_path_digest", "internal_receipt_ids",
    "internal_receipts", "lineage", "lineage_refs", "model_call_id", "object_ref", "observer_channel_id",
    "raw_session_id", "read_ack", "read_ack_id", "receipt_id", "segment_id", "served_receipt_id",
    "session_id", "session_ref", "source_digest", "source_event_id", "source_ref", "source_refs"})
_ALLOWED_KINDS = frozenset({"filtered_turn", "observed_handoff_item"})


class ReviewSourceKind(StrEnum):
    """Allowed and forbidden source item classes for post-session skill review (§8.10)."""
    FILTERED_TURN = "filtered_turn"
    OBSERVED_HANDOFF_ITEM = "observed_handoff_item"
    HANDOFF_AGENT_PATCH = "handoff_agent_patch"
    HANDOFF_MERGED_STATE = "handoff_merged_state"
    DERIVED_FIELD = "derived_field"
    OTHER = "other"

class ReviewSendBranch(StrEnum):
    """Disclosure branch authorizing outbound item projection (§8.10, §14.2)."""
    RESEND = "resend"
    APPROVED_NEW_RECIPIENT = "approved_new_recipient"

class ExclusionReason(StrEnum):
    """Deterministic per-item exclusion reasons for SP4-2 provenance checks."""
    WRONG_BINDING = "wrong_binding"
    CROSS_SESSION_EVENT = "cross_session_event"
    BRAIN_ONLY_HANDOFF_PATCH = "brain_only_handoff_patch"
    DERIVED_FIELD_CARRYING_REF = "derived_field_carrying_ref"
    DISALLOWED_CONTENT_KIND = "disallowed_content_kind"
    INCOMPLETE_SOURCE_PROFILE = "incomplete_source_profile"
    DIGEST_MISMATCH = "digest_mismatch"
    AFTER_LAST_VERIFIED_MODEL_CALL = "after_last_verified_model_call"
    LOCAL_ONLY_EXPOSURE = "local_only_exposure"
    UNKNOWN_EXPOSURE = "unknown_exposure"
    RECIPIENT_MISMATCH_UNAPPROVED = "recipient_mismatch_unapproved"
    FORBIDDEN_LINEAGE_SOURCE = "forbidden_lineage_source"
    SOURCE_QUARANTINED = "source_quarantined"
    SOURCE_TOMBSTONED = "source_tombstoned"
    READ_ACL_DENIED = "read_acl_denied"
    SOURCE_EXPIRED = "source_expired"


def _invalid(msg: str = "invalid review input") -> errors.BrainError:
    return errors.BrainError(errors.ErrorCode.INVALID_INPUT, msg)

def _req_ids(*vals: str) -> None:
    for val in vals:
        kernel.require_opaque_id(val)

def _parse_utc(ts: str) -> datetime:
    capture.require_iso_utc_timestamp(ts)
    return datetime.fromisoformat(ts[:-1] + "+00:00").astimezone(UTC)

def _require_aware_utc(value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise _invalid("timezone-aware datetime required")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class NewRecipientApproval:
    """Explicit repo-scoped approval authorizing egress to one exact ``RecipientProfile`` (§8.10, §14.2)."""
    approval_id: str
    owner_id: str
    repo_id: str
    target_profile: continuity.RecipientProfile
    approved: bool = True
    revoked: bool = False
    expires_at: str | None = None

    def __post_init__(self) -> None:
        _req_ids(self.approval_id, self.owner_id, self.repo_id)
        if (not isinstance(self.target_profile, continuity.RecipientProfile)
                or type(self.approved) is not bool or type(self.revoked) is not bool):
            raise _invalid()
        if self.expires_at is not None:
            capture.require_iso_utc_timestamp(self.expires_at)

@dataclass(frozen=True)
class ReviewCandidateItem:
    """Candidate source item carrying internal provenance and lineage metadata."""
    item_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    task_id: str
    session_ref: str
    sequence: int
    recorded_at: str
    source_kind: ReviewSourceKind
    summary_kind: str
    source_ref: kernel.ObjectRef
    content: jsonvalue.JsonValue
    content_digest: str
    channel_kind: str
    source_segment: continuity.SessionSegmentRecord | None
    model_exchange: continuity.ModelExchangeProof | None
    lineage: kernel.LineageSet = field(default_factory=frozenset)
    unknown_lineage: bool = False
    holder_kind: str = "event"
    holder_id: str | None = None
    declared_exposure: continuity.ExposureEvidence | None = None
    internal_receipt_ids: tuple[str, ...] = ()
    carries_internal_ref: bool = False

    def __post_init__(self) -> None:
        _req_ids(self.item_id, self.owner_id, self.repo_id, self.checkout_id, self.task_id, self.summary_kind)
        kernel.require_sha256_digest(self.session_ref)
        kernel.require_sha256_digest(self.content_digest)
        kernel.require_positive_int(self.sequence)
        capture.require_iso_utc_timestamp(self.recorded_at)
        canonical.validate_json(self.content)
        lin_ok = isinstance(self.lineage, frozenset) and all(isinstance(r, kernel.LineageRef) for r in self.lineage)
        if not (isinstance(self.source_kind, ReviewSourceKind) and isinstance(self.source_ref, kernel.ObjectRef)
                and isinstance(self.channel_kind, str) and bool(self.channel_kind.strip()) and lin_ok
                and type(self.unknown_lineage) is bool and type(self.carries_internal_ref) is bool):
            raise _invalid()

@dataclass(frozen=True)
class ExcludedReviewItem:
    """Deterministic per-item exclusion receipt recorded during preparation."""
    item_id: str
    source_ref: kernel.ObjectRef
    reason: ExclusionReason

@dataclass(frozen=True)
class SelectedReviewItem:
    """Eligible candidate bound to the disclosure branch authorizing its egress."""
    candidate: ReviewCandidateItem
    branch: ReviewSendBranch

@dataclass(frozen=True)
class ReviewJobInternalMetadata:
    """Internal-only Job/ProviderInvocation metadata; never serialized into outbound payload."""
    job_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    task_id: str
    session_ref: str
    branch: ReviewSendBranch
    target_profile: continuity.RecipientProfile
    pinned_fingerprint: skill_review.ReviewProfileFingerprint
    window_digest: str
    source_refs: tuple[kernel.ObjectRef, ...]
    lineage: kernel.LineageSet
    internal_receipt_ids: tuple[str, ...]

@dataclass(frozen=True)
class OutboundReviewItem:
    """Sanitized outbound projection of one eligible item (no internal refs, lineage, or receipts)."""
    content_kind: str
    summary_kind: str
    content: jsonvalue.JsonValue

    def to_dict(self) -> dict[str, jsonvalue.JsonValue]:
        """Serialize sanitized item projection without internal metadata."""
        return {"content_kind": self.content_kind, "summary_kind": self.summary_kind, "content": self.content}

@dataclass(frozen=True)
class ReviewOutboundPayload:
    """Canonical outbound bytes and SHA-256 digest projected from selected items."""
    schema_version: str
    prompt_version: str
    items: tuple[OutboundReviewItem, ...]
    canonical_bytes: bytes
    payload_digest: str

@dataclass(frozen=True)
class SkillReviewFallback:
    """``prepare_task`` fallback object when headless post-session review cannot run (§8.10)."""
    degraded_code: str
    task_id: str
    session_ref: str
    source_window_digest: str
    reason: str
    material_refs: tuple[kernel.ObjectRef, ...] | None
    requires_agent_submission: bool

    def to_dict(self) -> dict[str, jsonvalue.JsonValue]:
        """Serialize fallback omitting ``material_refs`` when manual submission is disabled."""
        out: dict[str, jsonvalue.JsonValue] = {
            "degraded_code": self.degraded_code, "task_id": self.task_id, "session_ref": self.session_ref,
            "source_window_digest": self.source_window_digest, "reason": self.reason,
            "requires_agent_submission": self.requires_agent_submission}
        if self.material_refs is not None:
            out["material_refs"] = [r.to_dict() for r in self.material_refs]
        return out

class ReviewPolicyStoreView(Protocol):
    """Read-only live policy and ACL port consulted at preparation, pre-send, and retry."""
    def get_repo_policy(self, repo_id: str) -> kernel.RepoPolicy | None: ...
    def is_quarantined(self, digest: str) -> bool: ...
    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool: ...
    def has_read_acl(self, principal: kernel.Principal, *, owner_id: str, repo_id: str,
                     checkout_id: str | None, source_ref: kernel.ObjectRef) -> bool: ...
    def is_source_expired(self, source_ref: kernel.ObjectRef) -> bool: ...
    def find_new_recipient_approval(self, *, owner_id: str, repo_id: str,
                                    target_profile: continuity.RecipientProfile) -> NewRecipientApproval | None: ...

@dataclass(frozen=True)
class ReviewLiveContext:
    """Live runtime and policy context evaluated at Job preparation, send, and retry."""
    job_id: str
    principal: kernel.Principal
    owner_id: str
    repo_id: str
    checkout_id: str
    task_id: str
    session_ref: str
    session_record: continuity.SessionRecord
    target_profile: continuity.RecipientProfile
    current_fingerprint: skill_review.ReviewProfileFingerprint
    host_receipt: skill_review.ReviewHostReceipt | None
    registered_observer_channels: frozenset[str]
    policy_view: ReviewPolicyStoreView
    now: datetime
    has_review_material: bool = True
    agent_submitted_skill: bool = False
    review_success_marker_set: bool = False
    history_unknown_marker_set: bool = False
    last_verified_model_call_seq: int | None = None
    last_verified_model_call_at: str | None = None
    max_receipt_age_s: float | None = None
    accounting_locked: bool = False
    quota_remaining: int | None = None

    def __post_init__(self) -> None:
        _req_ids(self.job_id, self.owner_id, self.repo_id, self.checkout_id, self.task_id)
        kernel.require_sha256_digest(self.session_ref)
        _require_aware_utc(self.now)
        if self.last_verified_model_call_at is not None:
            capture.require_iso_utc_timestamp(self.last_verified_model_call_at)

@dataclass(frozen=True)
class PreparedReviewJob:
    """Prepared review job keeping internal metadata isolated from outbound bytes."""
    internal_metadata: ReviewJobInternalMetadata
    selected_items: tuple[SelectedReviewItem, ...]
    exclusions: tuple[ExcludedReviewItem, ...]
    outbound_payload: ReviewOutboundPayload
    fallback_pool: tuple[ReviewCandidateItem, ...] = ()

@dataclass(frozen=True)
class ReviewPreparationOutcome:
    """Result of preparing a review job or degrading to fallback."""
    job: PreparedReviewJob | None
    exclusions: tuple[ExcludedReviewItem, ...]
    window_digest: str
    blocked_reason: str | None
    fallback: SkillReviewFallback | None

@dataclass(frozen=True)
class ReviewSendGateOutcome:
    """Result of live pre-send/retry recheck immediately prior to invoking a runner."""
    allowed_to_send: bool
    outbound_bytes: bytes | None
    blocked_reason: str | None
    discarded: bool
    fallback: SkillReviewFallback | None

@dataclass(frozen=True)
class ReviewSendExecutionOutcome:
    """End-to-end outcome of gating and optionally invoking ``ReviewRunnerPort``."""
    invoked: bool
    gate_outcome: ReviewSendGateOutcome
    run_result: skill_review.ReviewRunResult | None
    fallback: SkillReviewFallback | None


def compute_review_window_digest(*, task_id: str, session_ref: str, source_refs: Sequence[kernel.ObjectRef]) -> str:
    """Compute canonical SHA-256 window digest pinning task, session, and ordered source refs."""
    _req_ids(task_id)
    kernel.require_sha256_digest(session_ref)
    refs: list[jsonvalue.JsonValue] = [r.to_dict() for r in source_refs]
    return canonical.digest_bytes(canonical.canonical_json({
        "schema_version": REVIEW_WINDOW_DIGEST_SCHEMA_VERSION, "task_id": task_id,
        "session_ref": session_ref, "event_refs": refs}))

def verify_review_profile_receipt(
    receipt: skill_review.ReviewHostReceipt | None, *, current_fingerprint: skill_review.ReviewProfileFingerprint,
    registered_observer_channels: AbstractSet[str], now: datetime, max_age_s: float | None = None,
) -> skill_review.ReviewProfileVerdict:
    """Pure fail-closed O9 verification using ``ports.skill_review`` models (rejects ``fixture`` receipts)."""
    now_dt, unk, v = _require_aware_utc(now), skill_review.ReviewProfileState.UNKNOWN, skill_review.ReviewProfileVerdict
    if receipt is None:
        return v(unk, "receipt_missing")
    rfp, cfp = receipt.fingerprint, current_fingerprint
    rp, cp = rfp.recipient_profile, cfp.recipient_profile
    if bad := next((msg for cond, msg in (
        (receipt.schema_version != skill_review.REVIEW_HOST_RECEIPT_SCHEMA_VERSION, "schema_version_mismatch"),
        (receipt.compute_digest() != receipt.receipt_digest, "invalid_receipt_digest"),
        (receipt.receipt_kind is not skill_review.ReviewReceiptKind.NATIVE, "fixture_receipt_not_allowed"),
        (receipt.observer_channel_id not in registered_observer_channels, "observer_channel_unregistered"),
        (not rp.is_complete or not cp.is_complete, "incomplete_recipient_profile"),
        (rp.segment_key() != cp.segment_key(), "recipient_profile_changed"),
        (rfp.os_name != cfp.os_name, "os_changed"), (rfp.harness_id != cfp.harness_id, "harness_changed"),
        (rfp.host_version != cfp.host_version, "host_version_changed"),
        (rfp.command_argv != cfp.command_argv, "command_argv_changed"),
        (rfp.profile_config_digest != cfp.profile_config_digest, "profile_config_digest_changed"),
    ) if cond), None):
        return v(unk, bad)
    age = (now_dt - _parse_utc(receipt.observed_at)).total_seconds()
    if age < -60.0 or (max_age_s is not None and (
            isinstance(max_age_s, bool) or not math.isfinite(max_age_s) or max_age_s <= 0 or age > max_age_s)):
        return v(unk, "receipt_expired")
    by_kind = {p.probe_kind: p for p in receipt.probes}
    if len(by_kind) != len(receipt.probes):
        return v(unk, "duplicate_probe")
    if missing := tuple(k for k in skill_review.O9ProbeKind if k not in by_kind):
        return v(unk, "missing_required_probes", missing_probes=missing)
    if failed := tuple(k for k in skill_review.O9ProbeKind if not by_kind[k].passed):
        return v(skill_review.ReviewProfileState.UNSUPPORTED, "probe_failed", failed_probes=failed)
    return v(skill_review.ReviewProfileState.VERIFIED, "verified")

def _content_carries_internal_ref(item: ReviewCandidateItem, extra_tokens: Sequence[str] = ()) -> bool:
    if item.carries_internal_ref or item.summary_kind.strip().lower() in FORBIDDEN_OUTBOUND_CONTENT_KEYS:
        return True
    bad = {item.source_ref.id, item.source_ref.digest, item.session_ref, *item.internal_receipt_ids, *extra_tokens,
           *(tok for ref in item.lineage for tok in (ref.source.id, ref.source.digest)),
           item.source_segment.segment_id if item.source_segment else "",
           item.model_exchange.completed_model_call_id if item.model_exchange else ""}
    tokens, stack = tuple(t for t in bad if t), [item.summary_kind, item.content]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Mapping):
            for k, val in cur.items():
                if (not isinstance(k, str) or k.strip().lower() in FORBIDDEN_OUTBOUND_CONTENT_KEYS
                        or any(t in k for t in tokens)):
                    return True
                stack.append(val)
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
        elif isinstance(cur, str) and any(t in cur for t in tokens):
            return True
    return False

def _source_access_error(item: ReviewCandidateItem, principal: kernel.Principal,
                         policy: ReviewPolicyStoreView) -> ExclusionReason | None:
    refs = (item.source_ref, *(r.source for r in item.lineage))
    holders = ((item.holder_kind, item.source_ref.id if item.holder_id is None else item.holder_id),
               *((r.source.kind, r.source.id) for r in item.lineage))
    acls = ((item.owner_id, item.repo_id, item.checkout_id, item.source_ref),
            *((r.owner_id, r.repo_id, None, r.source) for r in item.lineage))
    return next((r for cond, r in (
        (any(policy.is_quarantined(ref.digest) for ref in refs), ExclusionReason.SOURCE_QUARANTINED),
        (any(policy.is_tombstoned(k, h) for k, h in holders), ExclusionReason.SOURCE_TOMBSTONED),
        (any(policy.is_source_expired(ref) for ref in refs), ExclusionReason.SOURCE_EXPIRED),
        (any(not policy.has_read_acl(principal, owner_id=o, repo_id=rp, checkout_id=chk, source_ref=ref)
             for o, rp, chk, ref in acls), ExclusionReason.READ_ACL_DENIED),
    ) if cond), None)

def _check_new_recipient_lineage(item: ReviewCandidateItem, live: ReviewLiveContext) -> ExclusionReason | None:
    tp = live.target_profile
    appr = live.policy_view.find_new_recipient_approval(owner_id=live.owner_id, repo_id=live.repo_id, target_profile=tp)
    if (appr is None or not appr.approved or appr.revoked or not tp.is_complete or not appr.target_profile.is_complete
            or (appr.owner_id, appr.repo_id) != (live.owner_id, live.repo_id)
            or appr.target_profile.segment_key() != tp.segment_key()
            or (appr.expires_at is not None and _parse_utc(appr.expires_at) <= _require_aware_utc(live.now))):
        return ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED
    if any((rp := live.policy_view.get_repo_policy(r.repo_id)) is None
           or rp.owner_id != r.owner_id or not rp.provider_egress_enabled for r in item.lineage):
        return ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    return None

def _evaluate_candidate(
    item: ReviewCandidateItem, live: ReviewLiveContext
) -> tuple[SelectedReviewItem | None, ExclusionReason | None]:
    sk, seg, mx, exp = item.source_kind, item.source_segment, item.model_exchange, item.declared_exposure
    actual = canonical.digest_bytes(canonical.canonical_json(item.content))
    after = ((live.last_verified_model_call_seq is not None and item.sequence > live.last_verified_model_call_seq)
             or (live.last_verified_model_call_at is not None
                 and _parse_utc(item.recorded_at) > _parse_utc(live.last_verified_model_call_at)))
    has_ref = sk is ReviewSourceKind.DERIVED_FIELD or _content_carries_internal_ref(
        item, (live.session_ref, live.task_id, live.job_id, live.checkout_id))
    if early := next((r for cond, r in (
        ((item.owner_id, item.repo_id, item.checkout_id, item.task_id)
         != (live.owner_id, live.repo_id, live.checkout_id, live.task_id), ExclusionReason.WRONG_BINDING),
        (item.session_ref != live.session_ref or (seg is not None and seg.session_ref != live.session_ref),
         ExclusionReason.CROSS_SESSION_EVENT),
        (sk is ReviewSourceKind.HANDOFF_AGENT_PATCH, ExclusionReason.BRAIN_ONLY_HANDOFF_PATCH),
        (has_ref, ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        (sk.value not in _ALLOWED_KINDS, ExclusionReason.DISALLOWED_CONTENT_KIND),
        (item.content_digest != actual or item.source_ref.digest != actual
         or (mx is not None and mx.item_digest != actual), ExclusionReason.DIGEST_MISMATCH),
        (after, ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL),
        (item.channel_kind == "local_capture" or exp is continuity.ExposureEvidence.LOCAL_ONLY,
         ExclusionReason.LOCAL_ONLY_EXPOSURE),
    ) if cond), None):
        return None, early
    if seg is None:
        return None, ExclusionReason.UNKNOWN_EXPOSURE
    if not seg.profile.is_complete:
        return None, ExclusionReason.INCOMPLETE_SOURCE_PROFILE
    if (item.channel_kind != "model_io" or mx is None or not mx.completed or mx.segment_id != seg.segment_id
            or not mx.recipient_profile.is_complete or mx.recipient_profile.segment_key() != seg.profile.segment_key()
            or exp is continuity.ExposureEvidence.UNKNOWN):
        return None, ExclusionReason.UNKNOWN_EXPOSURE
    if err := _source_access_error(item, live.principal, live.policy_view):
        return None, err
    if item.unknown_lineage or not item.lineage:
        return None, ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    if seg.profile.segment_key() == live.target_profile.segment_key():
        return SelectedReviewItem(item, ReviewSendBranch.RESEND), None
    err = _check_new_recipient_lineage(item, live)
    return (None, err) if err is not None else (SelectedReviewItem(item, ReviewSendBranch.APPROVED_NEW_RECIPIENT), None)

def _readable_binding_refs(
    bind: tuple[str, str, str, str, str], candidates: Sequence[ReviewCandidateItem],
    principal: kernel.Principal, policy_view: ReviewPolicyStoreView,
) -> tuple[kernel.ObjectRef, ...]:
    refs: dict[tuple[str, str, int, str], kernel.ObjectRef] = {}
    for item in sorted(candidates, key=lambda c: (c.sequence, c.source_ref.id, c.item_id)):
        if ((item.owner_id, item.repo_id, item.checkout_id, item.task_id, item.session_ref) == bind
                and (item.source_segment is None or item.source_segment.session_ref == bind[4])
                and item.source_kind.value in _ALLOWED_KINDS):
            actual = canonical.digest_bytes(canonical.canonical_json(item.content))
            if (item.content_digest == actual and item.source_ref.digest == actual
                    and _source_access_error(item, principal, policy_view) is None):
                r = item.source_ref
                refs.setdefault((r.kind, r.id, r.revision, r.digest), r)
    return tuple(refs.values())

def build_skill_review_fallback(
    *, owner_id: str, repo_id: str, checkout_id: str, task_id: str, session_ref: str, source_window_digest: str,
    reason: str, manual_submission_enabled: bool, principal: kernel.Principal,
    candidates: Sequence[ReviewCandidateItem], policy_view: ReviewPolicyStoreView,
) -> SkillReviewFallback:
    """Build ``skill_review_pending`` or ``blocked_by_policy`` (material_refs absent) fallback (§8.10)."""
    _req_ids(owner_id, repo_id, checkout_id, task_id)
    kernel.require_sha256_digest(session_ref)
    kernel.require_sha256_digest(source_window_digest)
    if not manual_submission_enabled:
        return SkillReviewFallback("skill_review_pending", task_id, session_ref,
                                   source_window_digest, "blocked_by_policy", None, False)
    refs = _readable_binding_refs((owner_id, repo_id, checkout_id, task_id, session_ref),
                                  candidates, principal, policy_view)
    return SkillReviewFallback("skill_review_pending", task_id, session_ref, source_window_digest, reason, refs, True)

def _manual_allowed(live: ReviewLiveContext) -> tuple[kernel.RepoPolicy | None, bool]:
    policy = live.policy_view.get_repo_policy(live.repo_id)
    return policy, policy is not None and policy.owner_id == live.owner_id and policy.manual_submission_enabled

def _check_live_execution_gates(
    live: ReviewLiveContext, *, pinned_fingerprint: skill_review.ReviewProfileFingerprint | None = None
) -> tuple[str | None, bool, bool]:
    policy, manual = _manual_allowed(live)
    sr, fp, tp = live.session_record, live.current_fingerprint, live.target_profile
    bad_bind = ((sr.session_ref, sr.repo_id, sr.checkout_id, sr.principal_id)
                != (live.session_ref, live.repo_id, live.checkout_id, live.principal.principal_id))
    active_ok = sr.state in (continuity.SessionState.ENDED, continuity.SessionState.IN_PROGRESS_UNKNOWN)
    if discard := next((code for flag, code in (
        (bad_bind, "binding_mismatch"), (live.agent_submitted_skill, "agent_already_submitted_skill"),
        (live.review_success_marker_set, "review_success_marker_set"),
        (live.history_unknown_marker_set, "skill_review_history_unknown"),
        (not active_ok, "session_still_active"), (not live.has_review_material, "no_review_material"),
    ) if flag), None):
        return discard, True, manual
    if not manual or policy is None:
        return "blocked_by_policy", False, False
    prof_bad = (not tp.is_complete or fp.recipient_profile.segment_key() != tp.segment_key()
                or fp.harness_id != tp.harness_id)
    if block := next((reason for cond, reason in (
        (not policy.post_session_review_enabled, "post_session_review_disabled"),
        (live.accounting_locked, "accounting_locked"),
        (live.quota_remaining is not None and live.quota_remaining <= 0, "quota_exhausted"),
        (prof_bad or (pinned_fingerprint is not None and fp != pinned_fingerprint), "profile_unverified"),
    ) if cond), None):
        return block, False, True
    ok = verify_review_profile_receipt(
        live.host_receipt, current_fingerprint=fp, registered_observer_channels=live.registered_observer_channels,
        now=live.now, max_age_s=live.max_receipt_age_s,
    ).state is skill_review.ReviewProfileState.VERIFIED
    return (None, False, True) if ok else ("profile_unverified", False, True)

def _fb(live: ReviewLiveContext, dig: str, r: str, manual: bool,
        pool: Sequence[ReviewCandidateItem]) -> SkillReviewFallback:
    return build_skill_review_fallback(
        owner_id=live.owner_id, repo_id=live.repo_id, checkout_id=live.checkout_id, task_id=live.task_id,
        session_ref=live.session_ref, source_window_digest=dig, reason=r, manual_submission_enabled=manual,
        principal=live.principal, candidates=pool, policy_view=live.policy_view)

def _pool(job: PreparedReviewJob, override: Sequence[ReviewCandidateItem] | None) -> Sequence[ReviewCandidateItem]:
    return (job.fallback_pool or tuple(s.candidate for s in job.selected_items)) if override is None else override

def prepare_review_job(
    *, live: ReviewLiveContext, candidates: Sequence[ReviewCandidateItem]
) -> ReviewPreparationOutcome:
    """Filter candidates, verify O9 + policy gates, and build outbound payload + internal Job metadata."""
    ordered = tuple(sorted(candidates, key=lambda c: (c.sequence, c.source_ref.id, c.item_id)))
    def fail(excl: tuple[ExcludedReviewItem, ...], dig: str, r: str, disc: bool = False) -> ReviewPreparationOutcome:
        return ReviewPreparationOutcome(None, excl, dig, r, None if disc else _fb(live, dig, r, manual, ordered))
    gate_reason, discarded, manual = _check_live_execution_gates(live)
    prelim = _readable_binding_refs((live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref),
                                    ordered, live.principal, live.policy_view)
    p_digest = compute_review_window_digest(task_id=live.task_id, session_ref=live.session_ref, source_refs=prelim)
    if gate_reason is not None:
        return fail((), p_digest, gate_reason, discarded)
    selected: list[SelectedReviewItem] = []
    exclusions: list[ExcludedReviewItem] = []
    for item in ordered:
        sel, reason = _evaluate_candidate(item, live)
        if sel is not None:
            selected.append(sel)
        else:
            assert reason is not None
            exclusions.append(ExcludedReviewItem(item.item_id, item.source_ref, reason))
    excl_t = tuple(exclusions)
    if not selected:
        unapproved = any(e.reason is ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED for e in excl_t)
        return fail(excl_t, p_digest, "no_eligible_recipient" if unapproved else "no_eligible_material")
    sel_refs = tuple(s.candidate.source_ref for s in selected)
    win_digest = compute_review_window_digest(task_id=live.task_id, session_ref=live.session_ref, source_refs=sel_refs)
    out_items = tuple(OutboundReviewItem(s.candidate.source_kind.value, s.candidate.summary_kind, s.candidate.content)
                      for s in selected)
    items_json: list[jsonvalue.JsonValue] = [i.to_dict() for i in out_items]
    raw = canonical.canonical_json({"schema_version": REVIEW_INPUT_SCHEMA_VERSION,
                                    "prompt_version": REVIEW_PROMPT_VERSION, "items": items_json})
    outbound = ReviewOutboundPayload(REVIEW_INPUT_SCHEMA_VERSION, REVIEW_PROMPT_VERSION,
                                     out_items, raw, canonical.digest_bytes(raw))
    if len(raw) > MAX_REVIEW_OUTBOUND_BYTES:
        return fail(excl_t, win_digest, "input_too_large")
    is_new = any(s.branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT for s in selected)
    branch = ReviewSendBranch.APPROVED_NEW_RECIPIENT if is_new else ReviewSendBranch.RESEND
    internal = ReviewJobInternalMetadata(
        live.job_id, live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref, branch,
        live.target_profile, live.current_fingerprint, win_digest, sel_refs,
        frozenset(r for s in selected for r in s.candidate.lineage),
        tuple(rid for s in selected for rid in s.candidate.internal_receipt_ids))
    return ReviewPreparationOutcome(PreparedReviewJob(internal, tuple(selected), excl_t, outbound, ordered),
                                    excl_t, win_digest, None, None)

def recheck_before_send(
    *, job: PreparedReviewJob, live: ReviewLiveContext, fallback_candidates: Sequence[ReviewCandidateItem] | None = None
) -> ReviewSendGateOutcome:
    """Re-verify policy flags, O9 profile/receipt, ACL/quarantine, and payload integrity before send/retry."""
    meta, pool = job.internal_metadata, _pool(job, fallback_candidates)
    def fail(r: str, disc: bool = False) -> ReviewSendGateOutcome:
        fb = None if disc else _fb(live, meta.window_digest, r, manual, pool)
        return ReviewSendGateOutcome(False, None, r, disc, fb)
    if ((live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref)
            != (meta.owner_id, meta.repo_id, meta.checkout_id, meta.task_id, meta.session_ref)):
        return ReviewSendGateOutcome(False, None, "binding_mismatch", True, None)
    reason, discarded, manual = _check_live_execution_gates(live, pinned_fingerprint=meta.pinned_fingerprint)
    if reason is None and live.target_profile.segment_key() != meta.target_profile.segment_key():
        reason = "profile_unverified"
    if reason is not None:
        return fail(reason, discarded)
    if not job.selected_items or len(job.outbound_payload.items) != len(job.selected_items):
        return fail("no_eligible_material")
    for selected in job.selected_items:
        re_sel, err = _evaluate_candidate(selected.candidate, live)
        if re_sel is None or re_sel.branch != selected.branch or err is not None:
            return fail("source_unavailable")
    raw = job.outbound_payload.canonical_bytes
    win = compute_review_window_digest(task_id=meta.task_id, session_ref=meta.session_ref,
                                       source_refs=[s.candidate.source_ref for s in job.selected_items])
    if (canonical.digest_bytes(raw) != job.outbound_payload.payload_digest
            or len(raw) > MAX_REVIEW_OUTBOUND_BYTES or win != meta.window_digest):
        raise _invalid("prepared outbound payload or window digest tampered")
    return ReviewSendGateOutcome(True, raw, None, False, None)

def execute_prepared_review(
    *, job: PreparedReviewJob, live: ReviewLiveContext, runner: skill_review.ReviewRunnerPort,
    request_template: skill_review.ReviewRunRequest, fallback_candidates: Sequence[ReviewCandidateItem] | None = None,
) -> ReviewSendExecutionOutcome:
    """Perform live pre-send/retry recheck, invoke runner ONLY when eligible, else return exact fallback."""
    gate = recheck_before_send(job=job, live=live, fallback_candidates=fallback_candidates)
    if not gate.allowed_to_send:
        return ReviewSendExecutionOutcome(False, gate, None, gate.fallback)
    assert gate.outbound_bytes is not None
    req = replace(request_template, prompt_text=gate.outbound_bytes.decode("utf-8"))
    res = runner.run(receipt=live.host_receipt, current_fingerprint=live.current_fingerprint, request=req, now=live.now)
    if not res.spawned or res.timed_out or res.exit_code != 0:
        _, manual = _manual_allowed(live)
        return ReviewSendExecutionOutcome(True, gate, res, _fb(
            live, job.internal_metadata.window_digest, res.fallback_reason or "runner_failed",
            manual, _pool(job, fallback_candidates)))
    return ReviewSendExecutionOutcome(True, gate, res, None)
