"""Pure domain constants, enums, and value objects for SP4-2 skill review (§8.10, §14.2)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, cast

from superbrain.core import canonical, errors, jsonvalue, kernel
from superbrain.ports import capture, continuity, skill_review

REVIEW_INPUT_SCHEMA_VERSION = "skill_review_input_v1"
REVIEW_PROMPT_VERSION = "skill_review_prompt_v1"
REVIEW_WINDOW_DIGEST_SCHEMA_VERSION = 1
MAX_REVIEW_OUTBOUND_BYTES = 32 * 1024
FORBIDDEN_OUTBOUND_CONTENT_KEYS: frozenset[str] = frozenset({
    "build_digest",
    "completed_model_call_id",
    "event_ref",
    "field_path_digest",
    "internal_receipt_ids",
    "internal_receipts",
    "lineage",
    "lineage_refs",
    "model_call_id",
    "object_ref",
    "observer_channel_id",
    "raw_session_id",
    "read_ack",
    "read_ack_id",
    "receipt_id",
    "segment_id",
    "served_receipt_id",
    "session_id",
    "session_ref",
    "source_digest",
    "source_event_id",
    "source_ref",
    "source_refs",
})
ALLOWED_SOURCE_KINDS: frozenset[str] = frozenset({"filtered_turn", "observed_handoff_item"})
ALLOWED_SUMMARY_KINDS: frozenset[str] = frozenset({
    "user_correction",
    "user",
    "assistant",
    "command_exit",
    "file_changed",
    "error",
})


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


def invalid_input(msg: str = "invalid review input") -> errors.BrainError:
    """Return canonical INVALID_INPUT BrainError for malformed review inputs or tampering."""
    return errors.BrainError(errors.ErrorCode.INVALID_INPUT, msg)


def req_ids(*vals: str) -> None:
    """Validate one or more opaque domain identifiers."""
    for val in vals:
        kernel.require_opaque_id(val)


def parse_utc(ts: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp ending in Z into an aware UTC datetime."""
    capture.require_iso_utc_timestamp(ts)
    return datetime.fromisoformat(ts[:-1] + "+00:00").astimezone(UTC)


def require_aware_utc(value: object) -> datetime:
    """Require a timezone-aware datetime and normalize to UTC."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise invalid_input("timezone-aware datetime required")
    return value.astimezone(UTC)


def clone_json(value: jsonvalue.JsonValue) -> jsonvalue.JsonValue:
    """Return a detached deep copy of a validated JSON value tree."""
    if isinstance(value, dict):
        return {k: clone_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clone_json(v) for v in value]
    return value


def decode_verified_json(raw: bytes) -> jsonvalue.JsonValue:
    """Decode and validate an immutable canonical JSON snapshot."""
    if not raw:
        raise invalid_input("missing verified outbound content snapshot")
    obj = cast(jsonvalue.JsonValue, json.loads(raw.decode("utf-8")))
    canonical.validate_json(obj)
    return obj


def require_event_refs(refs: Sequence[kernel.ObjectRef]) -> None:
    """Require all source/material ObjectRefs to have ``kind == 'event'``."""
    if any(not isinstance(r, kernel.ObjectRef) or r.kind != "event" for r in refs):
        raise invalid_input("event_refs must reference event ObjectRefs")


def dedup_event_refs(refs: Iterable[kernel.ObjectRef]) -> tuple[kernel.ObjectRef, ...]:
    """Validate and return distinct ``event`` ObjectRefs preserving deterministic order."""
    items = tuple(refs)
    require_event_refs(items)
    return tuple(dict.fromkeys(items))


def profile_digests(rp: continuity.RecipientProfile) -> tuple[str, ...]:
    """Return concrete non-'unknown' SHA-256 digests from a ``RecipientProfile``."""
    return tuple(d for d in (rp.provider_endpoint_digest, rp.model_config_digest, rp.account_digest) if d != "unknown")


def fingerprint_tokens(fp: skill_review.ReviewProfileFingerprint) -> tuple[str, ...]:
    """Return internal SHA-256 config and recipient digests from an O9 fingerprint."""
    return (fp.profile_config_digest, *profile_digests(fp.recipient_profile))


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
        req_ids(self.approval_id, self.owner_id, self.repo_id)
        if (
            not isinstance(self.target_profile, continuity.RecipientProfile)
            or type(self.approved) is not bool
            or type(self.revoked) is not bool
        ):
            raise invalid_input()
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
    backing_content_digest: str | None = None

    def __post_init__(self) -> None:
        req_ids(self.item_id, self.owner_id, self.repo_id, self.checkout_id, self.task_id, self.summary_kind)
        kernel.require_sha256_digest(self.session_ref)
        kernel.require_sha256_digest(self.content_digest)
        kernel.require_positive_int(self.sequence)
        capture.require_iso_utc_timestamp(self.recorded_at)
        canonical.validate_json(self.content)
        lin_ok = isinstance(self.lineage, frozenset) and all(isinstance(r, kernel.LineageRef) for r in self.lineage)
        rcpts_ok = isinstance(self.internal_receipt_ids, tuple) and all(
            isinstance(r, str) and bool(r.strip()) for r in self.internal_receipt_ids
        )
        if not (
            isinstance(self.source_kind, ReviewSourceKind)
            and isinstance(self.source_ref, kernel.ObjectRef)
            and isinstance(self.channel_kind, str)
            and bool(self.channel_kind.strip())
            and (self.source_segment is None or isinstance(self.source_segment, continuity.SessionSegmentRecord))
            and (self.model_exchange is None or isinstance(self.model_exchange, continuity.ModelExchangeProof))
            and isinstance(self.holder_kind, str)
            and bool(self.holder_kind.strip())
            and (self.holder_id is None or (isinstance(self.holder_id, str) and bool(self.holder_id.strip())))
            and (self.declared_exposure is None or isinstance(self.declared_exposure, continuity.ExposureEvidence))
            and lin_ok
            and rcpts_ok
            and type(self.unknown_lineage) is bool
            and type(self.carries_internal_ref) is bool
        ):
            raise invalid_input()
        if self.backing_content_digest is not None:
            if self.source_kind is not ReviewSourceKind.OBSERVED_HANDOFF_ITEM:
                raise invalid_input("backing_content_digest requires observed_handoff_item")
            kernel.require_sha256_digest(self.backing_content_digest)
        object.__setattr__(self, "content", clone_json(self.content))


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
    verified_content_json: bytes = field(default=b"", repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.candidate, ReviewCandidateItem) or not isinstance(self.branch, ReviewSendBranch):
            raise invalid_input("invalid selected review item")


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
    item_lineages: tuple[tuple[kernel.ObjectRef, kernel.LineageSet], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.branch, ReviewSendBranch):
            raise invalid_input("invalid send branch")
        require_event_refs(self.source_refs)
        for entry in self.item_lineages:
            if (
                not isinstance(entry, tuple)
                or len(entry) != 2
                or not isinstance(entry[0], kernel.ObjectRef)
                or entry[0].kind != "event"
                or not isinstance(entry[1], frozenset)
                or not all(isinstance(r, kernel.LineageRef) for r in entry[1])
            ):
                raise invalid_input("invalid item_lineages entry")


@dataclass(frozen=True)
class OutboundReviewItem:
    """Sanitized outbound projection of one eligible item (no internal refs, lineage, or receipts)."""

    content_kind: str
    summary_kind: str
    content: jsonvalue.JsonValue

    def __post_init__(self) -> None:
        canonical.validate_json(self.content)
        object.__setattr__(self, "content", clone_json(self.content))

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

    def __post_init__(self) -> None:
        if self.material_refs is not None:
            require_event_refs(self.material_refs)

    def to_dict(self) -> dict[str, jsonvalue.JsonValue]:
        """Serialize fallback omitting ``material_refs`` when manual submission is disabled."""
        out: dict[str, jsonvalue.JsonValue] = {
            "degraded_code": self.degraded_code,
            "task_id": self.task_id,
            "session_ref": self.session_ref,
            "source_window_digest": self.source_window_digest,
            "reason": self.reason,
            "requires_agent_submission": self.requires_agent_submission,
        }
        if self.material_refs is not None:
            out["material_refs"] = [r.to_dict() for r in self.material_refs]
        return out


class ReviewPolicyStoreView(Protocol):
    """Read-only live policy and ACL port consulted at preparation, pre-send, and retry.

    SP4-1/SP4-3 runtime callers must back each invocation of ``prepare_review_job``,
    ``recheck_before_send``/retry, and post-run ``build_skill_review_fallback`` with its
    own fresh, internally consistent SQLite read snapshot/transaction (never reusing a
    stale preparation snapshot across retries or post-run fallback).
    """

    def get_repo_policy(self, repo_id: str) -> kernel.RepoPolicy | None: ...
    def is_quarantined(self, digest: str) -> bool: ...
    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool: ...
    def has_read_acl(
        self,
        principal: kernel.Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: kernel.ObjectRef,
    ) -> bool: ...
    def is_source_expired(self, source_ref: kernel.ObjectRef) -> bool: ...
    def find_new_recipient_approval(
        self, *, owner_id: str, repo_id: str, target_profile: continuity.RecipientProfile
    ) -> NewRecipientApproval | None: ...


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
    command_argv_matcher: Callable[[tuple[str, ...], tuple[str, ...]], bool] | None = None

    def __post_init__(self) -> None:
        req_ids(self.job_id, self.owner_id, self.repo_id, self.checkout_id, self.task_id)
        kernel.require_sha256_digest(self.session_ref)
        require_aware_utc(self.now)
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
    diagnostic_code: str | None = None


def build_internal_metadata(
    live: ReviewLiveContext, selected: Sequence[SelectedReviewItem], win_digest: str
) -> ReviewJobInternalMetadata:
    """Project verified selection and live context into internal-only Job metadata."""
    is_new = any(s.branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT for s in selected)
    branch = ReviewSendBranch.APPROVED_NEW_RECIPIENT if is_new else ReviewSendBranch.RESEND
    return ReviewJobInternalMetadata(
        live.job_id, live.owner_id, live.repo_id, live.checkout_id, live.task_id, live.session_ref, branch,
        live.target_profile, live.current_fingerprint, win_digest,
        dedup_event_refs(s.candidate.source_ref for s in selected),
        frozenset(r for s in selected for r in s.candidate.lineage),
        tuple(rid for s in selected for rid in s.candidate.internal_receipt_ids),
        tuple((s.candidate.source_ref, s.candidate.lineage) for s in selected),
    )


def candidate_pool(
    job: PreparedReviewJob, override: Sequence[ReviewCandidateItem] | None
) -> Sequence[ReviewCandidateItem]:
    """Return override candidate sequence or the job's prepared fallback pool."""
    return (job.fallback_pool or tuple(s.candidate for s in job.selected_items)) if override is None else override


def policy_read_failed_fallback(task_id: str, session_ref: str, win_digest: str) -> SkillReviewFallback:
    """Return fail-closed ``policy_read_failed`` fallback omitting ``material_refs``."""
    return SkillReviewFallback(
        "skill_review_pending", task_id, session_ref, win_digest, "policy_read_failed", None, False
    )
