"""Pure SP6 metrics domain input and funnel leaf models (spec §§8.8, 12.1-12.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

import superbrain.core._kernel_approval as _ka
import superbrain.core.kernel as _k
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import DurabilityTier

PINNED_SPEC_PATH = "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md"
PINNED_SPEC_SHA256 = "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
PINNED_BASE_COMMIT = "ea38307d415a539d7c2194e62f6ecb25585cb760"


def _chk(cond: bool, msg: str = "invalid input") -> None:
    if not cond:
        raise BrainError(ErrorCode.INVALID_INPUT, msg)

def _is_fin(val: object) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except OverflowError:
        return False

def _v(
    oids: Sequence[str] = (), opt_oids: Sequence[str | None] = (), nn: Sequence[int] = (),
    opt_nn: Sequence[int | None] = (), bools: Sequence[bool] = (),
    enums: Sequence[tuple[object, type[StrEnum]]] = (), fin: Sequence[float | None] = (),
) -> None:
    for s1 in oids:
        _k.require_opaque_id(s1)
    for s2 in opt_oids:
        if s2 is not None:
            _k.require_opaque_id(s2)
    for n1 in nn:
        _k.require_non_negative_int(n1)
    for n2 in opt_nn:
        if n2 is not None:
            _k.require_non_negative_int(n2)
    _chk(all(type(b) is bool for b in bools) and all(isinstance(e, c) for e, c in enums)
         and all(f is None or _is_fin(f) for f in fin))

def _tup(vals: object, cls: type[object]) -> None:
    _chk(isinstance(vals, tuple) and all(isinstance(x, cls) for x in vals), f"expected tuple of {cls.__name__}")

def _oid_tup(vals: object) -> None:
    _chk(isinstance(vals, tuple))
    assert isinstance(vals, tuple)
    _v(vals)


class ClaimLabel(StrEnum):
    CORRELATIONAL = "tương quan"
    CAUSAL = "nhân quả"
    UNAVAILABLE = "unavailable"

class MetricStatus(StrEnum):
    OK = "ok"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"
    INSUFFICIENT_DATA = "insufficient_data"

class CaptureTier(StrEnum):
    VERIFIED_HOST = "verified_host"
    UNVERIFIED = "unverified"
    UNAVAILABLE = "unavailable"

class ReadMode(StrEnum):
    DELIVERY = "delivery"
    EXPLICIT = "explicit"

class SendStatus(StrEnum):
    PENDING = "pending"
    SERVED_ONLY = "served_only"
    UNKNOWN = "unknown"
    NO_LONGER_ELIGIBLE = "no_longer_eligible"


class OutcomeValue(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = "unknown"


class ObservationCompleteness(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"

class SkillAuthorKind(StrEnum):
    AGENT = "agent"
    POST_SESSION_REVIEW = "post_session_review"
    CATALOG_IMPORT = "catalog_import"

class RehearsalOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"

@dataclass(frozen=True, slots=True)
class SkillRef:
    """Restore-safe full skill ref ``(skill_id, revision_epoch, revision, digest)`` (§8.8)."""
    skill_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.skill_id, label="skill_id")
        _k.require_non_negative_int(self.revision_epoch)
        _k.require_positive_int(self.revision)
        _k.require_sha256_digest(self.digest)

    def key(self) -> tuple[str, int, int, str]:
        return (self.skill_id, self.revision_epoch, self.revision, self.digest)

    def to_dict(self) -> dict[str, JsonValue]:
        return {"skill_id": self.skill_id, "revision_epoch": self.revision_epoch,
                "revision": self.revision, "digest": self.digest}


@dataclass(frozen=True, slots=True)
class SkillVersionMeta:
    ref: SkillRef
    family_id: str
    variant_id: str
    scope: str
    origin_repo_id: str
    origin_harness_id: str
    author_kind: SkillAuthorKind

    def __post_init__(self) -> None:
        _chk(isinstance(self.ref, SkillRef) and self.scope in ("project", "owner", "public"))
        _v((self.family_id, self.variant_id, self.origin_repo_id, self.origin_harness_id),
           enums=((self.author_kind, SkillAuthorKind),))


@dataclass(frozen=True, slots=True)
class RepoObservationConfig:
    repo_id: str
    automatic_capture: bool = True
    manual_submission: bool = True
    provider_egress: bool = True

    def __post_init__(self) -> None:
        _v((self.repo_id,), bools=(self.automatic_capture, self.manual_submission, self.provider_egress))


@dataclass(frozen=True, slots=True)
class SkillDeliveryRecord:
    delivery_id: str
    task_id: str
    mode: str
    repo_id: str
    harness_id: str
    os_name: str
    principal_id: str
    selector_path: _k.SelectorPath
    nominated_skills: tuple[SkillRef, ...] = ()
    redacted_skill_ids: tuple[str, ...] = ()
    replayed: bool = False
    period_id: str = "default"

    def __post_init__(self) -> None:
        _v((self.delivery_id, self.task_id, self.repo_id, self.harness_id, self.os_name,
            self.principal_id, self.period_id), bools=(self.replayed,), enums=((self.selector_path, _k.SelectorPath),))
        _chk(self.mode in ("work", "discover"))
        _tup(self.nominated_skills, SkillRef)
        _oid_tup(self.redacted_skill_ids)
        redacted = frozenset(self.redacted_skill_ids)
        _chk(all(r.skill_id not in redacted for r in self.nominated_skills), "redacted skill in nominated_skills")


@dataclass(frozen=True, slots=True)
class SkillSendReceiptRecord:
    served_receipt_id: str
    delivery_id: str | None
    task_id: str
    principal_id: str
    repo_id: str
    harness_id: str
    os_name: str
    skill_ref: SkillRef
    read_mode: ReadMode
    state: SendStatus
    required_resources: tuple[_k.ResourceDigest, ...] = ()
    block_reason: str | None = None

    def __post_init__(self) -> None:
        _v((self.served_receipt_id, self.task_id, self.principal_id, self.repo_id, self.harness_id, self.os_name),
           (self.delivery_id, self.block_reason), enums=((self.read_mode, ReadMode), (self.state, SendStatus)))
        _chk(isinstance(self.skill_ref, SkillRef) and (self.read_mode is ReadMode.DELIVERY) == (
            self.delivery_id is not None))
        _tup(self.required_resources, _k.ResourceDigest)
        _chk(len({r.name for r in self.required_resources}) == len(self.required_resources), "duplicate resource")


@dataclass(frozen=True, slots=True)
class SkillReadAckRecord:
    ack_id: str
    served_receipt_id: str
    task_id: str
    principal_id: str
    skill_ref: SkillRef
    resource_digests: tuple[_k.ResourceDigest, ...]
    event_seq: int | None = None

    def __post_init__(self) -> None:
        _v((self.ack_id, self.served_receipt_id, self.task_id, self.principal_id))
        if self.event_seq is not None:
            _k.require_positive_int(self.event_seq)
        _chk(self.ack_id != self.served_receipt_id and isinstance(self.skill_ref, SkillRef))
        _tup(self.resource_digests, _k.ResourceDigest)
        _chk(bool(self.resource_digests) and len({r.name for r in self.resource_digests}) == len(self.resource_digests))
@dataclass(frozen=True, slots=True)
class AgentSkillClaimRecord:
    claim_id: str
    task_id: str
    delivery_id: str | None
    repo_id: str
    harness_id: str
    os_name: str
    principal_id: str
    skill_ref: SkillRef

    def __post_init__(self) -> None:
        _v((self.claim_id, self.task_id, self.repo_id, self.harness_id, self.os_name, self.principal_id),
           (self.delivery_id,))
        _chk(isinstance(self.skill_ref, SkillRef))


@dataclass(frozen=True, slots=True)
class ObservedSkillUseRecord:
    observation_id: str
    task_id: str
    delivery_id: str | None
    repo_id: str
    harness_id: str
    os_name: str
    principal_id: str
    skill_ref: SkillRef
    resource_digests: tuple[_k.ResourceDigest, ...]
    source_verification: CaptureTier
    local_only_without_delivery: bool = False

    def __post_init__(self) -> None:
        _v((self.observation_id, self.task_id, self.repo_id, self.harness_id, self.os_name, self.principal_id),
           (self.delivery_id,), bools=(self.local_only_without_delivery,),
           enums=((self.source_verification, CaptureTier),))
        _chk(isinstance(self.skill_ref, SkillRef))
        _tup(self.resource_digests, _k.ResourceDigest)
        _chk(len({r.name for r in self.resource_digests}) == len(self.resource_digests), "duplicate resource")
@dataclass(frozen=True, slots=True)
class SkillPatchEventRecord:
    patch_id: str
    task_id: str
    repo_id: str
    harness_id: str
    os_name: str
    base_ref: SkillRef
    target_ref: SkillRef
    actor_kind: SkillAuthorKind
    principal_id: str | None = None
    event_seq: int | None = None

    def __post_init__(self) -> None:
        _v((self.patch_id, self.task_id, self.repo_id, self.harness_id, self.os_name), (self.principal_id,),
           enums=((self.actor_kind, SkillAuthorKind),))
        if self.event_seq is not None:
            _k.require_positive_int(self.event_seq)
        _chk(isinstance(self.base_ref, SkillRef) and isinstance(self.target_ref, SkillRef))

@dataclass(frozen=True, slots=True)
class TaskObservationRecord:
    task_id: str
    repo_id: str
    harness_id: str
    os_name: str
    task_kind: str
    period_id: str
    capture_tier: CaptureTier
    capture_gaps_count: int = 0
    capture_gaps_estimated_events: int = 0
    declared_outcome: OutcomeValue | None = None
    observed_outcome: OutcomeValue | None = None
    observation_completeness: ObservationCompleteness = ObservationCompleteness.COMPLETE
    user_correction_count: int = 0
    repeat_error_after_lesson: bool | None = None
    error_signatures: tuple[str, ...] = ()
    related_skill_refs: tuple[SkillRef, ...] = ()
    has_skill_material: bool = False
    skill_authored_by: SkillAuthorKind | None = None
    tool_calls_success: int = 0
    tool_calls_failed: int = 0
    tool_calls_unknown: int = 0
    time_to_green_ms: int | None = None
    handoff_agent_updates: int = 0
    handoff_worker_refreshes: int = 0
    handoff_takeover_staleness_s: tuple[int, ...] = ()
    handoff_no_agent_takeovers: int = 0
    user_constraint_change_proposals: int = 0

    def __post_init__(self) -> None:
        _v((self.task_id, self.repo_id, self.harness_id, self.os_name, self.task_kind, self.period_id),
           nn=(self.capture_gaps_count, self.capture_gaps_estimated_events, self.user_correction_count,
               self.tool_calls_success, self.tool_calls_failed, self.tool_calls_unknown, self.handoff_agent_updates,
               self.handoff_worker_refreshes, self.handoff_no_agent_takeovers, self.user_constraint_change_proposals),
           opt_nn=(self.time_to_green_ms,), bools=(self.has_skill_material,),
           enums=((self.capture_tier, CaptureTier), (self.observation_completeness, ObservationCompleteness)))
        _chk(all(o is None or isinstance(o, c) for o, c in (
            (self.declared_outcome, OutcomeValue), (self.observed_outcome, OutcomeValue),
            (self.skill_authored_by, SkillAuthorKind))))
        _chk(self.repeat_error_after_lesson is None or type(self.repeat_error_after_lesson) is bool)
        _oid_tup(self.error_signatures)
        _tup(self.related_skill_refs, SkillRef)
        _chk(isinstance(self.handoff_takeover_staleness_s, tuple) and all(
            _k.is_strict_int(v) and v >= 0 for v in self.handoff_takeover_staleness_s))

@dataclass(frozen=True, slots=True)
class SessionTelemetryRecord:
    session_ref: str
    task_id: str
    repo_id: str
    harness_id: str
    os_name: str
    period_id: str
    turns: int | None = None
    tokens: int | None = None
    duration_ms: int | None = None

    def __post_init__(self) -> None:
        _k.require_sha256_digest(self.session_ref)
        _v((self.task_id, self.repo_id, self.harness_id, self.os_name, self.period_id),
           opt_nn=(self.turns, self.tokens, self.duration_ms))

@dataclass(frozen=True, slots=True)
class HandoffRehearsalRecord:
    rehearsal_id: str
    direction: str
    outcome: RehearsalOutcome
    evidence_kind: str
    from_harness: str
    to_harness: str

    def __post_init__(self) -> None:
        _v((self.rehearsal_id, self.from_harness, self.to_harness), enums=((self.outcome, RehearsalOutcome),))
        _chk(self.direction in ("forward", "reverse") and self.evidence_kind in ("native", "fixture"))


@dataclass(frozen=True, slots=True)
class JevInvocationRecord:
    invocation_id: str
    invocation_kind: str
    state: _k.InvocationState
    reserved_max_amount: str
    actual_amount: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    pinned_expected_amount: str | None = None
    period_id: str = "default"

    def __post_init__(self) -> None:
        _v((self.invocation_id, self.period_id), opt_nn=(self.input_tokens, self.output_tokens),
           enums=((self.state, _k.InvocationState),))
        _chk(self.invocation_kind in ("jev", "skill_review"))
        _k.require_decimal(self.reserved_max_amount)
        for amt in (self.actual_amount, self.pinned_expected_amount):
            if amt is not None:
                _k.require_decimal(amt)

@dataclass(frozen=True, slots=True)
class ApprovalAuditRecord:
    approval_id: str
    action: _ka.ApprovalAction
    channel: _ka.ApprovalChannel
    assurance: _ka.AssuranceLevel
    risk_level: _ka.RiskLevel

    def __post_init__(self) -> None:
        _v((self.approval_id,), enums=((self.action, _ka.ApprovalAction), (self.channel, _ka.ApprovalChannel),
                                      (self.assurance, _ka.AssuranceLevel), (self.risk_level, _ka.RiskLevel)))
        _chk(_ka.assurance_for(self.channel) is self.assurance
             and (self.action not in _ka.ALWAYS_HIGH_ACTIONS or self.risk_level is _ka.RiskLevel.HIGH)
             and (self.risk_level is not _ka.RiskLevel.HIGH or self.channel in _ka.SIGNER_CHANNELS))

@dataclass(frozen=True, slots=True)
class DurabilityObservation:
    tier: DurabilityTier | None
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _chk(self.tier is None or isinstance(self.tier, DurabilityTier))
        _oid_tup(self.reasons)

@dataclass(frozen=True, slots=True)
class LessonBenefitInput:
    lesson_id: str
    revision_epoch: int
    revision: int
    digest: str
    control_n: int
    treatment_n: int
    control_rate: float | None
    treatment_rate: float | None
    effect_estimate: float | None
    ci_low: float | None
    ci_high: float | None
    quality_gates_passed: bool
    failure_reasons: tuple[str, ...] = ()
    deployment_mode: str = "single_user"

    def __post_init__(self) -> None:
        _v((self.lesson_id,), nn=(self.revision_epoch, self.control_n, self.treatment_n),
           bools=(self.quality_gates_passed,),
           fin=(self.control_rate, self.treatment_rate, self.effect_estimate, self.ci_low, self.ci_high))
        _k.require_positive_int(self.revision)
        _k.require_sha256_digest(self.digest)
        _chk(all(r is None or 0.0 <= r <= 1.0 for r in (self.control_rate, self.treatment_rate))
             and (self.ci_low is None or self.ci_high is None or self.ci_low <= self.ci_high)
             and (self.effect_estimate is None or ((self.ci_low is None or self.ci_low <= self.effect_estimate)
                  and (self.ci_high is None or self.effect_estimate <= self.ci_high)))
             and self.deployment_mode in ("single_user", "multi_user")
             and not (self.quality_gates_passed and self.failure_reasons))
        _oid_tup(self.failure_reasons)


@dataclass(frozen=True, slots=True)
class MetricsOracleInput:
    spec_path: str
    spec_sha256: str
    base_commit: str
    repo_configs: tuple[RepoObservationConfig, ...]
    skill_versions: tuple[SkillVersionMeta, ...]
    deliveries: tuple[SkillDeliveryRecord, ...]
    send_receipts: tuple[SkillSendReceiptRecord, ...]
    read_acks: tuple[SkillReadAckRecord, ...]
    agent_claims: tuple[AgentSkillClaimRecord, ...]
    observed_skill_uses: tuple[ObservedSkillUseRecord, ...]
    skill_patches: tuple[SkillPatchEventRecord, ...]
    tasks: tuple[TaskObservationRecord, ...]
    sessions: tuple[SessionTelemetryRecord, ...]
    rehearsals: tuple[HandoffRehearsalRecord, ...]
    invocations: tuple[JevInvocationRecord, ...]
    approvals: tuple[ApprovalAuditRecord, ...]
    durability: DurabilityObservation
    lesson_benefits: tuple[LessonBenefitInput, ...] = ()
    cost_ceiling: str | None = None
    price_drift_tolerance_ratio: str = "0.05"
    unresolved_accounting_locks_count: int = 0

    def __post_init__(self) -> None:
        if (self.spec_path, self.spec_sha256, self.base_commit) != (
            PINNED_SPEC_PATH, PINNED_SPEC_SHA256, PINNED_BASE_COMMIT):
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "spec pin mismatch")
        for val, typ in (
            (self.repo_configs, RepoObservationConfig), (self.skill_versions, SkillVersionMeta),
            (self.deliveries, SkillDeliveryRecord), (self.send_receipts, SkillSendReceiptRecord),
            (self.read_acks, SkillReadAckRecord), (self.agent_claims, AgentSkillClaimRecord),
            (self.observed_skill_uses, ObservedSkillUseRecord), (self.skill_patches, SkillPatchEventRecord),
            (self.tasks, TaskObservationRecord), (self.sessions, SessionTelemetryRecord),
            (self.rehearsals, HandoffRehearsalRecord), (self.invocations, JevInvocationRecord),
            (self.approvals, ApprovalAuditRecord), (self.lesson_benefits, LessonBenefitInput)):
            _tup(val, typ)
        _chk(isinstance(self.durability, DurabilityObservation))
        for amt in (self.cost_ceiling, self.price_drift_tolerance_ratio):
            if amt is not None:
                _k.require_decimal(amt)
        _k.require_non_negative_int(self.unresolved_accounting_locks_count)

@dataclass(frozen=True, slots=True)
class FunnelAuditCounts:
    excluded_discover_count: int = 0
    deduped_delivery_replay_count: int = 0
    deduped_receipt_replay_count: int = 0
    duplicate_read_ack_ignored_count: int = 0
    invalid_send_receipt_count: int = 0
    invalid_read_ack_count: int = 0
    blocked_no_longer_eligible_count: int = 0
    unverified_send_attempt_count: int = 0
    explicit_served_count: int = 0
    unattributed_local_digest_match_count: int = 0
    unverified_observed_count: int = 0
    observed_without_read_ack_count: int = 0
    redacted_delivery_items_count: int = 0
