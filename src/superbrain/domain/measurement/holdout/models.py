"""Domain models and invariants for SP6 randomized holdout evaluation (spec §§12.2, 12.3, 19)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    is_strict_int,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.domain.measurement.holdout._stats import evaluate_peeking_alpha
from superbrain.domain.measurement.holdout._validate import _DictMixin as _DictMixin
from superbrain.domain.measurement.holdout._validate import (
    compute_request_digest_for_fields,
    require_str_keys,
    validate_candidate_arm_invariants,
    validate_delivery_envelope,
    validate_delivery_mode_arms,
    validate_focal_strategy,
    validate_peeking_fields,
)
from superbrain.domain.measurement.holdout._validate import dataclass_to_dict as dataclass_to_dict
from superbrain.domain.measurement.holdout._validate import (
    require_attrs as _require_attrs,
)
from superbrain.domain.measurement.holdout._validate import (
    require_bool as require_bool,
)
from superbrain.domain.measurement.holdout._validate import (
    require_enums as _require_enums,
)
from superbrain.domain.measurement.holdout._validate import (
    require_finite_float as require_finite_float,
)
from superbrain.domain.measurement.holdout._validate import (
    require_idempotency_key as require_idempotency_key,
)
from superbrain.domain.measurement.holdout._validate import (
    require_probability as require_probability,
)
from superbrain.domain.measurement.holdout._validate import (
    to_json_value as to_json_value,
)

SPEC_PATH = "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md"
SPEC_SHA256 = "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
BASE_COMMIT = "ea38307d415a539d7c2194e62f6ecb25585cb760"
MIN_RECORDS_PER_ARM_FLOOR = 30
DEFAULT_OUTCOME_WINDOW_HOURS = 168


class HoldoutPolicyMode(StrEnum):
    OPTION_I_FOCAL_PER_TASK = "option_i_focal_per_task"
    OPTION_II_INDEPENDENT_PER_LESSON = "option_ii_independent_per_lesson"


class FocalSelectionStrategy(StrEnum):
    TOP_RANK_DETERMINISTIC = "top_rank_deterministic"
    UNIFORM_ELIGIBLE = "uniform_eligible"


class CandidateKind(StrEnum):
    LESSON = "lesson"
    SKILL = "skill"
    HANDOFF = "handoff"


class LessonLifecycleState(StrEnum):
    ACTIVE = "active"
    DORMANT = "dormant"
    SUSPENDED = "suspended"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"
    QUARANTINED = "quarantined"
    PENDING_CONFLICT_CHECK = "pending_conflict_check"
    CONFLICTED = "conflicted"


class LessonExclusionReason(StrEnum):
    NONE = "none"
    SAFETY = "safety"
    SECURITY = "security"
    DATA_LOSS = "data_loss"
    USER_CONFIRMED_CONVENTION = "user_confirmed_convention"
    USER_CONFIRMED_PREFERENCE = "user_confirmed_preference"
    HANDOFF_LEDGER = "handoff_ledger"


class PrepareTaskMode(StrEnum):
    WORK = "work"
    DISCOVER = "discover"


class HoldoutArm(StrEnum):
    SHOW = "show"
    HOLDOUT = "holdout"
    EXCLUDED_ALWAYS_SHOW = "excluded_always_show"
    NOT_ELIGIBLE_SKILL = "not_eligible_skill"
    INELIGIBLE_INACTIVE = "ineligible_inactive"
    OUT_OF_SCOPE_DISCOVER = "out_of_scope_discover"


class ExposureEvidence(StrEnum):
    READ_ACK = "read_ack"
    SERVED_ONLY = "served_only"
    UNKNOWN = "unknown"


class ObservationCompleteness(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"
    PENDING = "pending"


class TaskOutcomeValue(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = "unknown"


class DeploymentMode(StrEnum):
    SINGLE_USER = "single_user"
    MULTI_USER = "multi_user"


class EvidenceLabel(StrEnum):
    CAUSAL = "nhân quả"
    CORRELATIONAL = "tương quan"


class CausalConclusion(StrEnum):
    INSUFFICIENT_SAMPLE = "insufficient_sample"
    PIPELINE_INVALID_ASSIGNMENTS = "pipeline_invalid_assignments"
    PIPELINE_VALID_QUALITY_FAILED = "pipeline_valid_quality_failed"
    Q7_SINGLE_USER_DEFERRED = "q7_single_user_deferred"
    CAUSAL_BENEFIT_SUPPORTED = "causal_benefit_supported"
    CAUSAL_HARM_DORMANT_RECOMMENDED = "causal_harm_dormant_recommended"
    CAUSAL_INCONCLUSIVE_NEUTRAL = "causal_inconclusive_neutral"


@dataclass(frozen=True)
class LessonRef(_DictMixin):
    lesson_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        require_opaque_id(self.lesson_id, label="lesson_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.lesson_id, self.revision_epoch, self.revision, self.digest)

    def canonical_key(self) -> str:
        return f"{self.lesson_id}@e{self.revision_epoch}:r{self.revision}#{self.digest}"

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> LessonRef:
        require_str_keys(raw, label="lesson_ref")
        if set(raw) != {"lesson_id", "revision_epoch", "revision", "digest"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid lesson_ref")
        return cls(require_opaque_id(raw["lesson_id"], label="lesson_id"),
                   require_non_negative_int(raw["revision_epoch"]),
                   require_positive_int(raw["revision"]), require_sha256_digest(raw["digest"]))


@dataclass(frozen=True)
class HoldoutCandidate(_DictMixin):
    """Candidate knowledge item considered during ``prepare_task``."""

    ref: LessonRef
    kind: CandidateKind
    lifecycle_state: LessonLifecycleState = LessonLifecycleState.ACTIVE
    exclusion_reason: LessonExclusionReason = LessonExclusionReason.NONE
    selector_rank: int = 1
    selector_score: float = 1.0

    def __post_init__(self) -> None:
        if not isinstance(self.ref, LessonRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate ref")
        _require_enums(
            (self.kind, CandidateKind), (self.lifecycle_state, LessonLifecycleState),
            (self.exclusion_reason, LessonExclusionReason),
        )
        require_positive_int(self.selector_rank)
        object.__setattr__(self, "selector_score", require_finite_float(self.selector_score, label="selector_score"))
        if self.kind is CandidateKind.HANDOFF and self.exclusion_reason is LessonExclusionReason.NONE:
            object.__setattr__(self, "exclusion_reason", LessonExclusionReason.HANDOFF_LEDGER)

    @property
    def is_never_held_out(self) -> bool:
        return self.exclusion_reason is not LessonExclusionReason.NONE or self.kind is CandidateKind.HANDOFF

    @property
    def is_holdout_eligible(self) -> bool:
        return (
            self.kind is CandidateKind.LESSON and self.lifecycle_state is LessonLifecycleState.ACTIVE
            and self.exclusion_reason is LessonExclusionReason.NONE
        )


@dataclass(frozen=True)
class HoldoutPolicyConfig(_DictMixin):
    """Versioned holdout randomization policy."""

    policy_version: str
    mode: HoldoutPolicyMode
    holdout_probability: float
    focal_strategy: FocalSelectionStrategy = FocalSelectionStrategy.TOP_RANK_DETERMINISTIC
    skill_holdout_enabled: bool = False
    outcome_window_hours: int = DEFAULT_OUTCOME_WINDOW_HOURS
    carryover_cooldown_tasks: int = 0

    def __post_init__(self) -> None:
        require_opaque_id(self.policy_version, label="policy_version")
        _require_enums((self.mode, HoldoutPolicyMode), (self.focal_strategy, FocalSelectionStrategy))
        prob = require_probability(self.holdout_probability, label="holdout_probability")
        if not (0.0 < prob < 1.0 and 0.0 < (1.0 - prob) < 1.0):
            raise BrainError(ErrorCode.INVALID_INPUT, "holdout_probability must lie in (0, 1)")
        if require_bool(self.skill_holdout_enabled, label="skill_holdout_enabled"):
            raise BrainError(ErrorCode.INVALID_INPUT, "skill holdout is disabled in rev 17 pending owner sign-off")
        require_positive_int(self.outcome_window_hours)
        require_non_negative_int(self.carryover_cooldown_tasks)


@dataclass(frozen=True)
class DeliveryRequest:
    """Inputs to ``prepare_task`` delivery holdout assignment."""

    delivery_id: str
    task_id: str
    principal_id: str
    repo_id: str
    checkout_id: str
    idempotency_key: str | None
    mode: PrepareTaskMode
    candidates: tuple[HoldoutCandidate, ...]
    request_digest: str

    def __post_init__(self) -> None:
        _require_attrs(self, require_opaque_id, "delivery_id", "task_id", "principal_id", "repo_id", "checkout_id")
        _require_enums((self.mode, PrepareTaskMode))
        if self.mode is PrepareTaskMode.WORK:
            require_idempotency_key(self.idempotency_key)
        elif self.idempotency_key is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "discover mode forbids idempotency_key")
        if not isinstance(self.candidates, tuple) or not all(isinstance(c, HoldoutCandidate) for c in self.candidates):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidates")
        if len({c.ref for c in self.candidates}) != len(self.candidates):
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate candidate lesson_ref in delivery")
        require_sha256_digest(self.request_digest)
        expected = compute_request_digest_for_fields(
            mode_value=self.mode.value, task_id=self.task_id, principal_id=self.principal_id,
            repo_id=self.repo_id, checkout_id=self.checkout_id,
            candidate_dicts=[c.to_dict() for c in self.candidates])
        if self.request_digest != expected:
            raise BrainError(ErrorCode.INVALID_INPUT, "request_digest mismatch")


@dataclass(frozen=True)
class CandidateAssignment:
    """Immutable per-candidate holdout decision recorded on a Delivery."""

    ref: LessonRef
    kind: CandidateKind
    arm: HoldoutArm
    delivered: bool
    selection_probability: float
    assignment_probability: float
    focal_selected: bool
    exclusion_reason: LessonExclusionReason
    policy_version: str
    in_denominator: bool
    carryover_detected: bool = False
    lifecycle_state: LessonLifecycleState | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.ref, LessonRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid ref")
        _require_enums((self.kind, CandidateKind), (self.arm, HoldoutArm),
                       (self.exclusion_reason, LessonExclusionReason),
                       *((self.lifecycle_state, LessonLifecycleState),) if self.lifecycle_state is not None else ())
        _require_attrs(self, require_bool, "delivered", "focal_selected", "in_denominator", "carryover_detected")
        for attr in ("selection_probability", "assignment_probability"):
            object.__setattr__(self, attr, require_probability(getattr(self, attr), label=attr))
        require_opaque_id(self.policy_version, label="policy_version")
        validate_candidate_arm_invariants(
            self.arm.value, self.kind.value, self.delivered, self.in_denominator,
            self.exclusion_reason is LessonExclusionReason.NONE,
            self.lifecycle_state.value if self.lifecycle_state is not None else None)
        if self.in_denominator:
            if self.selection_probability <= 0.0:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid denominator selection_probability")
            if not (0.0 < self.assignment_probability < 1.0 and 0.0 < (1.0 - self.assignment_probability) < 1.0):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid denominator assignment_probability")
        elif self.arm is HoldoutArm.SHOW and self.assignment_probability != 1.0:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid non-focal SHOW assignment_probability")

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self, rename={"ref": "lesson_ref"})


@dataclass(frozen=True)
class DeliveryHoldoutRecord(_DictMixin):
    """Complete durable assignment record attached to one ``prepare_task`` call."""

    delivery_id: str
    task_id: str
    seed: int
    policy_version: str
    policy_mode: HoldoutPolicyMode
    prepare_task_mode: PrepareTaskMode
    assignments: tuple[CandidateAssignment, ...]
    request_digest: str
    idempotency_key: str | None
    in_denominator: bool
    replayed_from_idempotency: bool = False
    focal_lesson_ref: LessonRef | None = None
    consistent_with_prior_task_delivery: bool = True
    carryover_detected: bool = False
    delivery_sequence: int | None = None
    focal_strategy: FocalSelectionStrategy | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        drop = frozenset({"focal_strategy"}) if self.focal_strategy is None else frozenset()
        return dataclass_to_dict(self, exclude=drop)

    def __post_init__(self) -> None:
        _require_attrs(self, require_opaque_id, "delivery_id", "task_id", "policy_version")
        if not is_strict_int(self.seed):
            raise BrainError(ErrorCode.INVALID_INPUT, "seed must be an integer")
        if self.delivery_sequence is not None:
            require_positive_int(self.delivery_sequence)
        _require_enums((self.policy_mode, HoldoutPolicyMode), (self.prepare_task_mode, PrepareTaskMode),
                       *((self.focal_strategy, FocalSelectionStrategy),) if self.focal_strategy is not None else ())
        validate_focal_strategy(self.focal_strategy, self.prepare_task_mode.value, self.policy_mode.value)
        if not isinstance(self.assignments, tuple) or not all(
            isinstance(a, CandidateAssignment) for a in self.assignments
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid assignments")
        require_sha256_digest(self.request_digest)
        if self.idempotency_key is not None:
            require_idempotency_key(self.idempotency_key)
        if self.focal_lesson_ref is not None and not isinstance(self.focal_lesson_ref, LessonRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid focal_lesson_ref")
        _require_attrs(self, require_bool, "in_denominator", "replayed_from_idempotency",
                       "consistent_with_prior_task_delivery", "carryover_detected")
        validate_delivery_mode_arms(
            self.prepare_task_mode.value, self.in_denominator, [a.arm.value for a in self.assignments])
        if self.prepare_task_mode is PrepareTaskMode.WORK:
            require_idempotency_key(self.idempotency_key)
        elif self.idempotency_key is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "discover mode forbids idempotency_key")
        validate_delivery_envelope(
            mode_value=self.prepare_task_mode.value, policy_mode_value=self.policy_mode.value,
            policy_version=self.policy_version, in_denominator=self.in_denominator,
            carryover_detected=self.carryover_detected, focal_lesson_ref=self.focal_lesson_ref,
            assignments=self.assignments)


@dataclass(frozen=True)
class HoldoutTrialObservation(_DictMixin):
    """Joined delivery assignment, exposure evidence, and task outcome for evaluation."""

    task_id: str
    delivery_id: str
    seed: int
    policy_version: str
    policy_mode: HoldoutPolicyMode
    lesson_ref: LessonRef
    arm: HoldoutArm
    delivered: bool
    selection_probability: float
    assignment_probability: float
    exposure_evidence: ExposureEvidence
    observation_completeness: ObservationCompleteness
    outcome: TaskOutcomeValue
    repeat_error: bool | None = None
    user_correction: bool | None = None
    within_outcome_window: bool = True
    carryover_detected: bool = False
    in_denominator: bool = True
    is_excluded: bool = False
    prepare_task_mode: PrepareTaskMode = PrepareTaskMode.WORK
    candidate_kind: CandidateKind = CandidateKind.LESSON
    consistent_with_prior_task_delivery: bool = True
    delivery_sequence: int | None = None
    lifecycle_state: LessonLifecycleState | None = None
    focal_strategy: FocalSelectionStrategy | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self, exclude=frozenset(
            k for k in ("lifecycle_state", "delivery_sequence", "focal_strategy") if getattr(self, k) is None))

    def __post_init__(self) -> None:
        _require_attrs(self, require_opaque_id, "task_id", "delivery_id", "policy_version")
        if not is_strict_int(self.seed) or not isinstance(self.lesson_ref, LessonRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid seed or lesson_ref")
        if self.delivery_sequence is not None:
            require_positive_int(self.delivery_sequence)
        _require_enums((self.policy_mode, HoldoutPolicyMode), (self.arm, HoldoutArm),
                       (self.exposure_evidence, ExposureEvidence),
                       (self.observation_completeness, ObservationCompleteness),
                       (self.outcome, TaskOutcomeValue), (self.prepare_task_mode, PrepareTaskMode),
                       (self.candidate_kind, CandidateKind),
                       *((self.lifecycle_state, LessonLifecycleState),) if self.lifecycle_state is not None else (),
                       *((self.focal_strategy, FocalSelectionStrategy),) if self.focal_strategy is not None else ())
        validate_focal_strategy(self.focal_strategy, self.prepare_task_mode.value, self.policy_mode.value)
        for attr in ("selection_probability", "assignment_probability"):
            object.__setattr__(self, attr, require_probability(getattr(self, attr), label=attr))
        for opt_flag, lbl in ((self.repeat_error, "repeat_error"), (self.user_correction, "user_correction")):
            if opt_flag is not None:
                require_bool(opt_flag, label=lbl)
        _require_attrs(self, require_bool, "delivered", "within_outcome_window",
                       "carryover_detected", "in_denominator", "is_excluded", "consistent_with_prior_task_delivery")
        if (self.observation_completeness is ObservationCompleteness.COMPLETE) != (
            self.outcome in (TaskOutcomeValue.SUCCESS, TaskOutcomeValue.FAILURE)):
            raise BrainError(ErrorCode.INVALID_INPUT, "observation_completeness/outcome state conflict")


@dataclass(frozen=True)
class PeekingContext:
    """Multiple-look / optional-stopping governance metadata."""

    peek_count: int = 1
    allowed_peeks: int = 1
    planned_n_per_arm: int = MIN_RECORDS_PER_ARM_FLOOR
    stopped_early_on_significance: bool = False
    sequential_alpha_spent: bool = False
    sequential_adjusted_alpha: float | None = None
    planned_look_alphas: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        adj, plan = validate_peeking_fields(
            self.peek_count, self.allowed_peeks, self.planned_n_per_arm, self.stopped_early_on_significance,
            self.sequential_alpha_spent, self.sequential_adjusted_alpha, self.planned_look_alphas)
        if self.sequential_adjusted_alpha is not None:
            object.__setattr__(self, "sequential_adjusted_alpha", adj)
        if self.planned_look_alphas is not None:
            object.__setattr__(self, "planned_look_alphas", plan)

    def has_violation_for(self, nominal_alpha: float = 0.05, *, allow_uncorrected_peeking: bool = False) -> bool:
        """Return whether peeking violates the budget for ``nominal_alpha`` using evaluator rules."""
        return evaluate_peeking_alpha(self, nominal_alpha, allow_uncorrected_peeking=allow_uncorrected_peeking)[0]

    @property
    def has_violation(self) -> bool:
        return self.has_violation_for(0.05)


@dataclass(frozen=True)
class QualityGateConfig:
    """Thresholds separating valid assignment pipeline from causal claim permission."""

    min_records_per_arm: int = MIN_RECORDS_PER_ARM_FLOOR
    expected_holdout_probability: float | None = None
    max_srm_chi2_p_floor: float = 0.001
    max_missing_rate: float = 0.20
    max_differential_missingness: float = 0.10
    min_show_read_ack_coverage: float = 0.50
    max_holdout_exposure_leakage_rate: float = 0.0
    max_carryover_violation_rate: float = 0.05
    allow_uncorrected_peeking: bool = False
    alpha: float = 0.05
    benefit_margin: float = 0.0
    harm_margin: float = 0.0

    def __post_init__(self) -> None:
        if require_positive_int(self.min_records_per_arm) < MIN_RECORDS_PER_ARM_FLOOR:
            raise BrainError(ErrorCode.INVALID_INPUT, "min_records_per_arm cannot undercut spec floor 30")
        if self.expected_holdout_probability is not None:
            prob = require_probability(self.expected_holdout_probability, label="expected_holdout_probability")
            if not (0.0 < prob < 1.0 and 0.0 < (1.0 - prob) < 1.0):
                raise BrainError(ErrorCode.INVALID_INPUT, "expected_holdout_probability must lie in (0, 1)")
        _require_attrs(
            self, require_probability, "max_srm_chi2_p_floor", "max_missing_rate",
            "max_differential_missingness", "min_show_read_ack_coverage",
            "max_holdout_exposure_leakage_rate", "max_carryover_violation_rate")
        if self.max_holdout_exposure_leakage_rate != 0.0:
            raise BrainError(ErrorCode.INVALID_INPUT, "max_holdout_exposure_leakage_rate must be 0.0")
        require_bool(self.allow_uncorrected_peeking, label="allow_uncorrected_peeking")
        if not (0.0 < require_probability(self.alpha, label="alpha") < 0.5):
            raise BrainError(ErrorCode.INVALID_INPUT, "alpha must lie in (0, 0.5)")
        if (require_finite_float(self.benefit_margin, label="benefit_margin") < 0.0
                or require_finite_float(self.harm_margin, label="harm_margin") < 0.0):
            raise BrainError(ErrorCode.INVALID_INPUT, "margins must be non-negative")
