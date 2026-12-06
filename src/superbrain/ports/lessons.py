"""Port contracts, value objects, and policy boundaries for SP5 standalone lessons (§8.1–8.5, §14.2)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, runtime_checkable

from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    LineageRef,
    LineageSet,
    RepoPolicy,
    is_strict_int,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)

MAX_APPLICABILITY_ITEMS, MAX_PROOFS_PER_LESSON, MAX_LINEAGE_SOURCES = 32, 256, 256
MAX_BATCH_LESSONS, MAX_L0_LENGTH, MAX_CONTENT_LENGTH = 100, 512, 16_384
MAX_COMMAND_LENGTH, MAX_TEXT_LENGTH = 2048, 4096


def _invalid(message: str = "invalid lesson input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)

def _require_bools(*values: object) -> None:
    if any(type(v) is not bool for v in values):
        raise _invalid("boolean required")

def _require_text(value: object, *, max_len: int = MAX_TEXT_LENGTH) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value or len(value) > max_len:
        raise _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as err:
        raise _invalid("unpaired surrogate") from err
    return value

def parse_utc_timestamp(value: object) -> datetime:
    """Validate and parse an ISO-8601 UTC timestamp terminating in ``Z``."""
    text = _require_text(value, max_len=64)
    if not text.endswith("Z"):
        raise _invalid("UTC Z timestamp required")
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00")
    except ValueError as err:
        raise _invalid("invalid UTC timestamp") from err
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _invalid("UTC offset must be zero")
    return parsed.astimezone(UTC)

def _normalize_dim_values(values: object) -> tuple[str, ...]:
    if not isinstance(values, tuple) or len(values) > MAX_APPLICABILITY_ITEMS:
        raise _invalid("applicability dimension must be a bounded tuple")
    return tuple(sorted({_require_text(item, max_len=64).strip().lower() for item in values}))

def _require_enums(*pairs: tuple[object, type[StrEnum]]) -> None:
    if any(not isinstance(value, enum_cls) for value, enum_cls in pairs):
        raise _invalid()

def _require_ids(*pairs: tuple[object, str]) -> None:
    for value, label in pairs:
        require_opaque_id(value, label=label)

def _require_instances(*pairs: tuple[object, type]) -> None:
    if any(not isinstance(value, cls) for value, cls in pairs):
        raise _invalid()

def _require_bounded_tuple(value: object, cls: type, *, limit: int, non_empty: bool = False) -> None:
    if not isinstance(value, tuple) or (non_empty and not value) or len(value) > limit:
        raise _invalid()
    if not all(isinstance(item, cls) for item in value):
        raise _invalid()

def _require_texts(*pairs: tuple[object, int]) -> None:
    for value, limit in pairs:
        _require_text(value, max_len=limit)

def _require_digests(*values: object) -> None:
    for val in values:
        require_sha256_digest(val)

@runtime_checkable
class _JsonConvertible(Protocol):
    def to_dict(self) -> dict[str, JsonValue]: ...

def _to_json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value.value if isinstance(value, StrEnum) else value
    if isinstance(value, LineageRef):
        return {"owner_id": value.owner_id, "repo_id": value.repo_id, "source": value.source.to_dict()}
    if isinstance(value, frozenset):
        items = sorted(value, key=lambda r: (r.owner_id, r.repo_id, r.source.id, r.source.digest))
        return [_to_json_value(item) for item in items]
    if isinstance(value, tuple):
        return [_to_json_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(k): _to_json_value(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, _JsonConvertible):
        return value.to_dict()
    raise _invalid("non-serializable lesson field")

def record_to_dict(obj: object, *, exclude: frozenset[str] = frozenset()) -> dict[str, JsonValue]:
    """Serialize any frozen lesson dataclass to a canonical key-sorted JSON dictionary."""
    if not is_dataclass(obj) or isinstance(obj, type):
        raise _invalid("dataclass instance required")
    return {
        f.name: _to_json_value(getattr(obj, f.name))
        for f in sorted(fields(obj), key=lambda x: x.name) if f.name not in exclude
    }

class LessonJsonMixin:
    """Shared canonical ``.to_dict()`` serialization mixin for lesson dataclasses."""
    def to_dict(self) -> dict[str, JsonValue]:
        return record_to_dict(self)


class LessonKind(StrEnum):
    WORLD = "world"
    EXPERIENCE = "experience"
    BELIEF = "belief"


class ClaimType(StrEnum):
    TECHNICAL = "technical"
    PREFERENCE = "preference"


class ProofTaxonomyKind(StrEnum):
    BUGFIX = "bugfix"
    PREFERENCE_CONFIRMATION = "preference_confirmation"
    WORLD = "world"  # PROPOSED / pending owner approval (§19)
    SUCCESSFUL_STRATEGY = "successful_strategy"  # PROPOSED / pending owner approval (§19)


class LessonState(StrEnum):
    CANDIDATE = "candidate"
    VERIFIED = "verified"
    PENDING_CONFLICT_CHECK = "pending_conflict_check"
    ACTIVE = "active"
    CONFLICTED = "conflicted"
    SUSPENDED = "suspended"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"
    DORMANT = "dormant"


class EvidenceSource(StrEnum):
    TOOL_OBSERVED = "tool_observed"
    AGENT_REPORTED = "agent_reported"
    USER_CONFIRMED = "user_confirmed"


class IngestionChannel(StrEnum):
    CAPTURE_ADAPTER = "capture_adapter"
    SUBMIT_EPISODE = "submit_episode"
    APPROVAL_GATE = "approval_gate"


class SourceVerification(StrEnum):
    VERIFIED_HOST = "verified_host"
    UNVERIFIED = "unverified"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class ApplicabilityCondition(LessonJsonMixin):
    """Canonical normalized applicability scope (safe for outbound Jev Conflict Review)."""

    topic: str
    os_families: tuple[str, ...] = ()
    harnesses: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "topic", _require_text(self.topic, max_len=128).strip().lower())
        for attr in ("os_families", "harnesses", "languages", "tags"):
            object.__setattr__(self, attr, _normalize_dim_values(getattr(self, attr)))


def compute_lesson_content_digest(l0_summary: str, content: str, applicability: ApplicabilityCondition) -> str:
    """Compute canonical SHA-256 content digest binding L0, body content, and applicability."""
    _require_instances((applicability, ApplicabilityCondition))
    payload: dict[str, JsonValue] = {
        "applicability": applicability.to_dict(),
        "content": _require_text(content, max_len=MAX_CONTENT_LENGTH),
        "l0_summary": _require_text(l0_summary, max_len=MAX_L0_LENGTH),
    }
    return digest_bytes(canonical_json(payload))


@dataclass(frozen=True)
class CommandObservation(LessonJsonMixin):
    """Observed command execution (exit status, output digest, snapshot digest, UTC timestamp)."""
    command: str
    exit_code: int
    output_digest: str
    recorded_at: str
    snapshot_digest: str

    def __post_init__(self) -> None:
        _require_text(self.command, max_len=MAX_COMMAND_LENGTH)
        if not is_strict_int(self.exit_code):
            raise _invalid("integer exit_code required")
        _require_digests(self.output_digest, self.snapshot_digest)
        parse_utc_timestamp(self.recorded_at)


@dataclass(frozen=True)
class InterveningChange(LessonJsonMixin):
    """Verified code/state change sitting between red and green runs."""
    change_digest: str
    changed_at: str
    before_snapshot_digest: str
    after_snapshot_digest: str

    def __post_init__(self) -> None:
        _require_digests(self.change_digest, self.before_snapshot_digest, self.after_snapshot_digest)
        parse_utc_timestamp(self.changed_at)


@dataclass(frozen=True)
class LessonApprovalEvidence(LessonJsonMixin):
    """Verified ApprovalReceipt projection bound to full lesson identity and trust_generation (§11.3)."""
    approval_id: str
    store_id: str
    owner_id: str
    trust_generation: int
    action: str
    lesson_id: str
    lesson_revision: int
    content_digest: str
    channel: str
    assurance: str
    actor: str
    lesson_revision_epoch: int = 0

    def __post_init__(self) -> None:
        _require_ids(
            (self.approval_id, "approval_id"), (self.store_id, "store_id"),
            (self.owner_id, "owner_id"), (self.lesson_id, "lesson_id"),
        )
        require_positive_int(self.trust_generation)
        require_positive_int(self.lesson_revision)
        require_non_negative_int(self.lesson_revision_epoch)
        require_sha256_digest(self.content_digest)
        _require_texts((self.action, 64), (self.channel, 64), (self.assurance, 64), (self.actor, 128))


_CHANNEL_TO_SOURCE = {
    IngestionChannel.SUBMIT_EPISODE: EvidenceSource.AGENT_REPORTED,
    IngestionChannel.CAPTURE_ADAPTER: EvidenceSource.TOOL_OBSERVED,
    IngestionChannel.APPROVAL_GATE: EvidenceSource.USER_CONFIRMED,
}


@dataclass(frozen=True)
class LessonProofRecord:
    """Server-normalized lesson evidence with channel-enforced ``source`` and ``source_verification``."""

    proof_id: str
    lesson_id: str
    lesson_revision: int
    taxonomy_kind: ProofTaxonomyKind
    channel: IngestionChannel
    source: EvidenceSource
    source_verification: SourceVerification
    task_id: str
    session_ref: str | None
    source_snapshot_id: str
    claim_criterion: str
    conclusion_scope: ApplicabilityCondition
    red_run: CommandObservation | None = None
    intervening_change: InterveningChange | None = None
    green_run: CommandObservation | None = None
    approval: LessonApprovalEvidence | None = None
    observation_summary: str | None = None

    def __post_init__(self) -> None:
        _require_ids(
            (self.proof_id, "proof_id"), (self.lesson_id, "lesson_id"),
            (self.task_id, "task_id"), (self.source_snapshot_id, "source_snapshot_id"),
        )
        require_positive_int(self.lesson_revision)
        _require_enums(
            (self.taxonomy_kind, ProofTaxonomyKind), (self.channel, IngestionChannel),
            (self.source, EvidenceSource), (self.source_verification, SourceVerification),
        )
        if self.source is not _CHANNEL_TO_SOURCE[self.channel]:
            raise _invalid("source does not match ingestion channel")
        if self.source in (EvidenceSource.TOOL_OBSERVED, EvidenceSource.AGENT_REPORTED) or self.session_ref is not None:
            require_sha256_digest(self.session_ref)
        _require_text(self.claim_criterion, max_len=512)
        _require_instances((self.conclusion_scope, ApplicabilityCondition))
        for val, cls in (
            (self.red_run, CommandObservation), (self.intervening_change, InterveningChange),
            (self.green_run, CommandObservation), (self.approval, LessonApprovalEvidence),
        ):
            if val is not None:
                _require_instances((val, cls))
        if self.observation_summary is not None:
            _require_text(self.observation_summary, max_len=1024)

    def independence_key(self) -> tuple[str, str, str]:
        """Independence tuple ``(task_id, session_ref_or_gate, source)``, never proof_id count (§8.2)."""
        return (self.task_id, self.session_ref or "operator_gate", self.source.value)

    def proof_digest(self) -> str:
        """Canonical semantic digest of the proof (excluding ``proof_id``) for merge deduplication."""
        return digest_bytes(canonical_json(record_to_dict(self, exclude=frozenset({"proof_id"}))))

    def to_dict(self) -> dict[str, JsonValue]:
        out = record_to_dict(self)
        out["independence_key"] = list(self.independence_key())
        out["proof_digest"] = self.proof_digest()
        return out


@dataclass(frozen=True)
class LessonProvenance(LessonJsonMixin):
    """Immutable provenance & merge history preserved across merges (§8.5, §14.2)."""

    origin_lesson_ids: tuple[str, ...]
    merged_from: tuple[tuple[str, int, str], ...] = ()
    created_by: str = "system:worker:reflection"
    created_at: str = "2026-12-06T00:00:00Z"
    merge_actor: str | None = None
    merge_approval_id: str | None = None
    merge_rule_status: str = "not_merged"
    merged_from_epochs: tuple[tuple[str, int, int], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.origin_lesson_ids, tuple) or not self.origin_lesson_ids:
            raise _invalid("origin_lesson_ids required")
        origins = tuple(sorted({require_opaque_id(lid, label="origin_lesson_id") for lid in self.origin_lesson_ids}))
        object.__setattr__(self, "origin_lesson_ids", origins)
        if not isinstance(self.merged_from, tuple) or not isinstance(self.merged_from_epochs, tuple):
            raise _invalid()
        parents: set[tuple[str, int, str]] = set()
        for e in self.merged_from:
            if not isinstance(e, tuple) or len(e) != 3:
                raise _invalid()
            parents.add((
                require_opaque_id(e[0], label="parent_lesson_id"),
                require_positive_int(e[1]), require_sha256_digest(e[2]),
            ))
        sorted_parents = tuple(sorted(parents))
        object.__setattr__(self, "merged_from", sorted_parents)
        merged_keys = {(pid, prev) for pid, prev, _ in sorted_parents}
        epochs: dict[tuple[str, int], int] = {}
        for item in self.merged_from_epochs:
            if not isinstance(item, tuple) or len(item) != 3:
                raise _invalid()
            k = (require_opaque_id(item[0], label="parent_lesson_id"), require_positive_int(item[1]))
            ep = require_non_negative_int(item[2])
            if k not in merged_keys or (k in epochs and epochs[k] != ep):
                raise _invalid("invalid or conflicting merged_from_epochs")
            epochs[k] = ep
        if set(epochs) != merged_keys:
            raise _invalid("merged_from_epochs must cover every merged_from parent")
        object.__setattr__(self, "merged_from_epochs", tuple(sorted((p, r, e) for (p, r), e in epochs.items())))
        _require_text(self.created_by, max_len=128)
        parse_utc_timestamp(self.created_at)
        if self.merge_actor is not None:
            _require_text(self.merge_actor, max_len=128)
        if self.merge_approval_id is not None:
            require_opaque_id(self.merge_approval_id, label="merge_approval_id")
        if self.merge_rule_status not in ("not_merged", "proposed_pending_owner_approval", "owner_approved"):
            raise _invalid("invalid merge_rule_status")


@dataclass(frozen=True)
class LessonRecord(LessonJsonMixin):
    """Versioned standalone lesson record with server lineage, proof lineage, and lifecycle state."""

    lesson_id: str
    revision: int
    revision_epoch: int
    owner_id: str
    repo_id: str
    kind: LessonKind
    claim_type: ClaimType
    taxonomy_kind: ProofTaxonomyKind
    l0_summary: str
    content: str
    content_digest: str
    applicability: ApplicabilityCondition
    state: LessonState
    source: EvidenceSource
    lineage: LineageSet
    unknown_source: bool
    proof_lineage: tuple[LessonProofRecord, ...]
    provenance: LessonProvenance
    conflict_review_passed: bool = False
    conflict_checked_epoch: int | None = None
    measured_effective: bool = False
    superseded_by: str | None = None
    quarantined: bool = False

    def __post_init__(self) -> None:
        _require_ids((self.lesson_id, "lesson_id"), (self.owner_id, "owner_id"), (self.repo_id, "repo_id"))
        require_positive_int(self.revision)
        require_non_negative_int(self.revision_epoch)
        _require_enums(
            (self.kind, LessonKind), (self.claim_type, ClaimType), (self.taxonomy_kind, ProofTaxonomyKind),
            (self.state, LessonState), (self.source, EvidenceSource),
        )
        _require_texts((self.l0_summary, MAX_L0_LENGTH), (self.content, MAX_CONTENT_LENGTH))
        require_sha256_digest(self.content_digest)
        _require_instances((self.applicability, ApplicabilityCondition), (self.provenance, LessonProvenance))
        if (
            not isinstance(self.lineage, frozenset) or len(self.lineage) > MAX_LINEAGE_SOURCES
            or not all(isinstance(r, LineageRef) for r in self.lineage)
        ):
            raise _invalid()
        _require_bools(self.unknown_source, self.conflict_review_passed, self.measured_effective, self.quarantined)
        _require_bounded_tuple(self.proof_lineage, LessonProofRecord, limit=MAX_PROOFS_PER_LESSON)
        if len({p.proof_id for p in self.proof_lineage}) != len(self.proof_lineage):
            raise _invalid("duplicate proof_id in proof_lineage")
        if not self.provenance.merged_from and self.provenance.origin_lesson_ids != (self.lesson_id,):
            raise _invalid("unmerged lesson origin_lesson_ids must equal (lesson_id,)")
        if self.provenance.merged_from and (
            not {pid for pid, _, _ in self.provenance.merged_from}.issubset(set(self.provenance.origin_lesson_ids))
            or self.provenance.merge_rule_status == "not_merged"
        ):
            raise _invalid("invalid merged provenance")
        if self.conflict_checked_epoch is not None:
            require_non_negative_int(self.conflict_checked_epoch)
        if self.state is LessonState.ACTIVE and not self.conflict_review_passed:
            raise _invalid("active lesson requires conflict_review_passed=True")
        if (self.state is LessonState.SUPERSEDED) != (self.superseded_by is not None):
            raise _invalid("superseded_by required iff state is superseded")
        if self.superseded_by is not None:
            require_opaque_id(self.superseded_by, label="superseded_by")


@dataclass(frozen=True)
class LessonLedgerEntry(LessonJsonMixin):
    """Immutable ledger metadata entry for a lesson transition (no raw secrets/unfiltered prose, §5.3)."""

    event_kind: str
    lesson_id: str
    revision: int
    from_state: LessonState | None
    to_state: LessonState
    actor: str
    reason_code: str
    evidence_refs: tuple[str, ...]
    policy_epoch: int
    recorded_at: str
    metadata: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_texts((self.event_kind, 64), (self.actor, 128), (self.reason_code, 128))
        require_opaque_id(self.lesson_id, label="lesson_id")
        require_positive_int(self.revision)
        if self.from_state is not None:
            _require_enums((self.from_state, LessonState))
        _require_enums((self.to_state, LessonState))
        _require_bounded_tuple(self.evidence_refs, str, limit=MAX_PROOFS_PER_LESSON)
        _require_texts(*((ref, 128) for ref in self.evidence_refs))
        require_non_negative_int(self.policy_epoch)
        parse_utc_timestamp(self.recorded_at)
        validate_json(dict(self.metadata))
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


@dataclass(frozen=True)
class LessonEgressPolicy:
    """Point-in-time policy authority snapshot governing Jev enablement, per-repo egress, and restrictions."""

    store_id: str
    owner_id: str
    policy_epoch: int
    jev_enabled: bool = False
    repo_policies: Mapping[str, RepoPolicy] = field(default_factory=dict)
    quarantined_digests: frozenset[str] = frozenset()
    tombstoned_holders: frozenset[tuple[str, str]] = frozenset()
    trust_generation: int = 1

    def __post_init__(self) -> None:
        _require_ids((self.store_id, "store_id"), (self.owner_id, "owner_id"))
        require_non_negative_int(self.policy_epoch)
        require_positive_int(self.trust_generation)
        _require_bools(self.jev_enabled)
        if not isinstance(self.repo_policies, Mapping):
            raise _invalid()
        _require_instances((self.quarantined_digests, frozenset), (self.tombstoned_holders, frozenset))
        for repo_id, pol in self.repo_policies.items():
            require_opaque_id(repo_id, label="repo_id")
            if not isinstance(pol, RepoPolicy) or pol.repo_id != repo_id:
                raise _invalid()
        object.__setattr__(self, "repo_policies", MappingProxyType(dict(self.repo_policies)))
        _require_digests(*self.quarantined_digests)
        for item in self.tombstoned_holders:
            if not isinstance(item, tuple) or len(item) != 2:
                raise _invalid()
            _require_texts((item[0], 64), (item[1], 128))


@dataclass(frozen=True)
class JevConflictPayload(LessonJsonMixin):
    """Allowlisted Jev Conflict Review payload: L0 and conditions only, zero internal refs/lineage (§14.2)."""
    candidate_l0: str
    candidate_condition: ApplicabilityCondition
    existing_l0: str
    existing_condition: ApplicabilityCondition
    overlap_condition: ApplicabilityCondition
    request_kind: str = "conflict_review"

    def __post_init__(self) -> None:
        if self.request_kind != "conflict_review":
            raise _invalid()
        _require_texts((self.candidate_l0, MAX_L0_LENGTH), (self.existing_l0, MAX_L0_LENGTH))
        for cond in (self.candidate_condition, self.existing_condition, self.overlap_condition):
            _require_instances((cond, ApplicabilityCondition))


@dataclass(frozen=True)
class JevConflictVerdict(LessonJsonMixin):
    """Strict response from an injected Jev conflict checker."""
    status: str
    conflicts: bool | None = None
    confidence: float | None = None
    invocation_id: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("ok", "error", "timeout", "invalid"):
            raise _invalid()
        if self.status == "ok":
            _require_bools(self.conflicts)
        elif self.conflicts is not None:
            raise _invalid()
        if self.confidence is not None:
            c = self.confidence
            bad = isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c)
            if bad or not (0.0 <= float(c) <= 1.0):
                raise _invalid()
        if self.invocation_id is not None:
            require_opaque_id(self.invocation_id, label="invocation_id")


@dataclass(frozen=True)
class OutboundEgressLessonItem(LessonJsonMixin):
    """Allowlisted outbound lesson entry: ephemeral candidate_ref, L0, and condition (zero internal refs)."""
    candidate_ref: str
    l0_text: str
    applicability: ApplicabilityCondition

    def __post_init__(self) -> None:
        require_opaque_id(self.candidate_ref, label="candidate_ref")
        _require_text(self.l0_text, max_len=MAX_L0_LENGTH)
        _require_instances((self.applicability, ApplicabilityCondition))


@dataclass(frozen=True)
class OutboundEgressBatch(LessonJsonMixin):
    """Allowlisted batch payload sent to Jev/external receiver (zero internal IDs/lineage, Lens #8)."""
    policy_epoch: int
    items: tuple[OutboundEgressLessonItem, ...]
    request_kind: str = "selection_lessons"

    def __post_init__(self) -> None:
        require_non_negative_int(self.policy_epoch)
        if self.request_kind != "selection_lessons":
            raise _invalid()
        _require_bounded_tuple(self.items, OutboundEgressLessonItem, limit=MAX_BATCH_LESSONS, non_empty=True)


class ConflictCheckerPort(Protocol):
    """Injected Jev Noul Conflict Review port (never makes live calls in domain)."""
    def check_conflict(self, payload: JevConflictPayload) -> JevConflictVerdict: ...


class EgressReceiverPort(Protocol):
    """Injected outbound egress batch receiver (used with FakeEgressReceiver in tests)."""
    def send_batch(self, batch: OutboundEgressBatch) -> None: ...


__all__ = [
    "MAX_APPLICABILITY_ITEMS", "MAX_BATCH_LESSONS", "MAX_COMMAND_LENGTH", "MAX_CONTENT_LENGTH",
    "MAX_L0_LENGTH", "MAX_LINEAGE_SOURCES", "MAX_PROOFS_PER_LESSON", "MAX_TEXT_LENGTH",
    "ApplicabilityCondition", "ClaimType", "CommandObservation", "ConflictCheckerPort",
    "EgressReceiverPort", "EvidenceSource", "IngestionChannel", "InterveningChange",
    "JevConflictPayload", "JevConflictVerdict", "LessonApprovalEvidence", "LessonEgressPolicy",
    "LessonJsonMixin", "LessonKind", "LessonLedgerEntry", "LessonProofRecord", "LessonProvenance",
    "LessonRecord", "LessonState", "OutboundEgressBatch", "OutboundEgressLessonItem",
    "ProofTaxonomyKind", "SourceVerification", "compute_lesson_content_digest", "parse_utc_timestamp", "record_to_dict",
]
