"""Typed frozen application DTOs and canonical JSON builders for SP6 holdout reporting (spec §§12.2, 12.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement.holdout import (
    BASE_COMMIT,
    SPEC_PATH,
    SPEC_SHA256,
    AlphaSpendingLedger,
    CausalConclusion,
    DeliveryRequest,
    DeploymentMode,
    EvidenceLabel,
    ExposureEvidence,
    ExposureSubgroupStats,
    FocalSelectionStrategy,
    HoldoutBatchEvaluation,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    IttEstimate,
    LessonHoldoutEvaluation,
    LessonRef,
    OptionComparisonResult,
    PeekingContext,
    PolicyExecutionSummary,
    QualityCheckResult,
    QualityGateConfig,
    SecondaryDiagnostics,
    SupplementaryExposureAnalysis,
    compare_option_i_vs_option_ii,
    evaluate_holdout_batch,
)
from superbrain.domain.measurement.holdout.models import dataclass_to_dict, require_probability

__all__ = [
    "DenominatorExclusionsDto",
    "ExposureTierDto",
    "HoldoutExposureSummaryDto",
    "HoldoutIttSummaryDto",
    "HoldoutStudyReportDto",
    "LessonHoldoutReportDto",
    "OpenPolicyDecisionRef",
    "OptionComparisonPolicyDto",
    "OptionComparisonReportDto",
    "PinnedSpecMetadata",
    "QualityCheckDto",
    "SecondaryDiagnosticsDto",
    "build_holdout_report",
    "build_option_comparison_report",
    "default_open_policy_decisions",
    "holdout_evaluation_to_dto",
    "option_comparison_to_dto",
]


class _CanonicalJsonDto:
    """Shared canonical JSON encoding contract for typed application DTOs."""

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self)

    def to_json_bytes(self) -> bytes:
        payload = self.to_dict()
        validate_json(payload, reject_floats=False)
        return canonical_json(payload)

    def to_json(self) -> str:
        return self.to_json_bytes().decode("utf-8")


@dataclass(frozen=True)
class PinnedSpecMetadata(_CanonicalJsonDto):
    """Pinned spec and baseline commit metadata required on every report and fixture."""

    spec_path: str = SPEC_PATH
    spec_sha256: str = SPEC_SHA256
    base_commit: str = BASE_COMMIT

    def __post_init__(self) -> None:
        if not self.spec_path or not self.spec_sha256 or not self.base_commit:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned metadata fields must be non-empty")


@dataclass(frozen=True)
class OpenPolicyDecisionRef(_CanonicalJsonDto):
    """Open SP6 §12.2 / §19 policy decision requiring owner sign-off."""

    decision_id: str
    topic: str
    status: str
    recommendation: str
    spec_ref: str

    def __post_init__(self) -> None:
        if any(type(v) is not str or not v.strip()
               for v in (self.decision_id, self.topic, self.status, self.recommendation, self.spec_ref)):
            raise BrainError(ErrorCode.INVALID_INPUT, "OpenPolicyDecisionRef fields must be non-empty strings")


_DEFAULT_OPEN_DECISIONS: tuple[tuple[str, str, str, str, str], ...] = (
    ("D-H1", "section_12_2_option_i_vs_option_ii", "open_owner_signoff",
     "Use Option (i) max-1 focal-selected cohort ITT per task to prevent multi-lesson interference.", "§12.2, §19"),
    ("D-H2", "skill_holdout_policy", "open_owner_signoff",
     "Keep c6 skills excluded from holdout in SP6 Phase 1 per rev 17.", "§12.2, §19"),
    ("D-H3", "focal_lesson_invalidated_mid_task", "recommended_pending_signoff",
     "Withhold invalidated focal item on Delivery 2; never reassign a second focal lesson mid-task.", "§12.2, §19"),
    ("D-H4", "outcome_window_hours", "recommended_pending_signoff",
     "Pin 168h (7-day) outcome window from initial work Delivery; open/late outcomes remain unknown.", "§12.2, §19"),
    ("D-H5", "cross_task_carryover_washout", "recommended_pending_signoff",
     "Track checkout cooldown/lineage carryover via carryover_cooldown_tasks; fail causal gate > 5%.", "§12.2, §19"),
    ("D-H6", "causal_quality_gate_thresholds", "recommended_pending_signoff",
     "Require n>=30/arm, SRM p>=0.001, missing<=0.20, diff_miss<=0.10, "
     "read_ack>=0.50, carryover<=0.05, holdout_leakage_count=0 (rate in [0,1]), inactive_leakage_count=0.",
     "§12.2, §12.3, §19"),
    ("D-H7", "primary_metric_success_vs_composite", "open_owner_signoff",
     "Pin binary task_success_rate primary ITT with repeat_error and user_correction secondary diagnostics.",
     "§12.1, §12.2, §19"),
    ("D-H8", "multiplicity_and_peeking_governance", "recommended_pending_signoff",
     "Apply Benjamini-Hochberg FDR across K pipeline-valid batch lessons with finite raw_p_value; "
     "require sequential_alpha_spent and pinned planned_look_alphas (exact sum <= alpha and Fraction match to "
     "sequential_adjusted_alpha) for extra looks (unless allow_uncorrected_peeking; within-plan unpinned spent "
     "looks require sequential_adjusted_alpha <= alpha / peek_count), and reject early-stop peeking unconditionally "
     "(even when allow_uncorrected_peeking).",
     "§12.2, §19"),
    ("D-H9", "dormant_demotion_rule", "open_owner_signoff",
     "Demote to dormant only when all quality gates pass, adjusted p<=eff_alpha, decision (1-eff_alpha) CI "
     "upper bound < -harm_margin (itt.ci_95 stays 95%), and Manski worst-case bounds agree (< -harm_margin).",
     "§8.4, §12.2, §19"),
    ("D-H10", "q7_single_user_vs_multi_user_unlock", "spec_pinned",
     "Defer causal claims (tương quan only) in single_user mode; unlock nhân quả only in multi_user mode.",
     "§12.2, §19"),
)


def default_open_policy_decisions() -> tuple[OpenPolicyDecisionRef, ...]:
    """Return the canonical list of all open §12.2 / §19 holdout decisions (D-H1..D-H10)."""
    return tuple(
        OpenPolicyDecisionRef(decision_id=d, topic=t, status=s, recommendation=r, spec_ref=sr)
        for d, t, s, r, sr in _DEFAULT_OPEN_DECISIONS
    )


@dataclass(frozen=True)
class HoldoutIttSummaryDto(_CanonicalJsonDto):
    """Typed primary ITT report payload."""

    show_assigned_total: int
    show_complete_count: int
    show_incomplete_count: int
    show_success_count: int
    show_success_rate: float | None
    show_missing_rate: float
    holdout_assigned_total: int
    holdout_complete_count: int
    holdout_incomplete_count: int
    holdout_success_count: int
    holdout_success_rate: float | None
    holdout_missing_rate: float
    ate_diff: float | None
    ci_95_low: float | None
    ci_95_high: float | None
    raw_p_value: float | None
    adjusted_p_value: float | None
    manski_worst_case_low: float | None
    manski_worst_case_high: float | None

    @classmethod
    def from_domain(cls, itt: IttEstimate) -> HoldoutIttSummaryDto:
        return cls(
            show_assigned_total=itt.show_assigned_total,
            show_complete_count=itt.show_complete_count,
            show_incomplete_count=itt.show_incomplete_count,
            show_success_count=itt.show_success_count,
            show_success_rate=itt.show_success_rate,
            show_missing_rate=itt.show_missing_rate,
            holdout_assigned_total=itt.holdout_assigned_total,
            holdout_complete_count=itt.holdout_complete_count,
            holdout_incomplete_count=itt.holdout_incomplete_count,
            holdout_success_count=itt.holdout_success_count,
            holdout_success_rate=itt.holdout_success_rate,
            holdout_missing_rate=itt.holdout_missing_rate,
            ate_diff=itt.ate_diff,
            ci_95_low=itt.ci_95_low,
            ci_95_high=itt.ci_95_high,
            raw_p_value=itt.raw_p_value,
            adjusted_p_value=itt.adjusted_p_value,
            manski_worst_case_low=itt.manski_worst_case_low,
            manski_worst_case_high=itt.manski_worst_case_high,
        )


@dataclass(frozen=True)
class ExposureTierDto(_CanonicalJsonDto):
    """Typed DTO for one unmerged ``ExposureEvidence`` tier."""

    evidence_level: ExposureEvidence
    assigned_count: int
    complete_count: int
    success_count: int
    coverage_within_show: float
    success_rate: float | None

    @classmethod
    def from_domain(cls, stats: ExposureSubgroupStats) -> ExposureTierDto:
        return cls(
            evidence_level=stats.evidence_level,
            assigned_count=stats.assigned_count,
            complete_count=stats.complete_count,
            success_count=stats.success_count,
            coverage_within_show=stats.coverage_within_show,
            success_rate=stats.success_rate,
        )


@dataclass(frozen=True)
class HoldoutExposureSummaryDto(_CanonicalJsonDto):
    """Typed DTO for supplementary exposure breakdown."""

    is_primary_itt: bool
    read_ack: ExposureTierDto
    served_only: ExposureTierDto
    unknown: ExposureTierDto
    holdout_leakage_count: int
    holdout_leakage_rate: float
    proxy_assumptions: tuple[str, ...]
    inactive_leakage_count: int = 0

    @classmethod
    def from_domain(cls, exposure: SupplementaryExposureAnalysis) -> HoldoutExposureSummaryDto:
        return cls(
            is_primary_itt=exposure.is_primary_itt,
            read_ack=ExposureTierDto.from_domain(exposure.read_ack),
            served_only=ExposureTierDto.from_domain(exposure.served_only),
            unknown=ExposureTierDto.from_domain(exposure.unknown),
            holdout_leakage_count=exposure.holdout_leakage_count,
            holdout_leakage_rate=exposure.holdout_leakage_rate,
            proxy_assumptions=exposure.proxy_assumptions,
            inactive_leakage_count=exposure.inactive_leakage_count,
        )


@dataclass(frozen=True)
class QualityCheckDto(_CanonicalJsonDto):
    """Typed DTO for one causal quality gate check."""

    name: str
    passed: bool
    observed: str
    threshold: str
    reason_code: str

    @classmethod
    def from_domain(cls, check: QualityCheckResult) -> QualityCheckDto:
        return cls(
            name=check.name,
            passed=check.passed,
            observed=check.observed,
            threshold=check.threshold,
            reason_code=check.reason_code,
        )


@dataclass(frozen=True)
class SecondaryDiagnosticsDto(_CanonicalJsonDto):
    """Typed D-H7 secondary diagnostic rates for repeat error and user correction."""

    show_repeat_error_known: int
    show_repeat_error_rate: float | None
    holdout_repeat_error_known: int
    holdout_repeat_error_rate: float | None
    show_user_correction_known: int
    show_user_correction_rate: float | None
    holdout_user_correction_known: int
    holdout_user_correction_rate: float | None

    @classmethod
    def from_domain(cls, diag: SecondaryDiagnostics) -> SecondaryDiagnosticsDto:
        return cls(
            show_repeat_error_known=diag.show_repeat_error_known,
            show_repeat_error_rate=diag.show_repeat_error_rate,
            holdout_repeat_error_known=diag.holdout_repeat_error_known,
            holdout_repeat_error_rate=diag.holdout_repeat_error_rate,
            show_user_correction_known=diag.show_user_correction_known,
            show_user_correction_rate=diag.show_user_correction_rate,
            holdout_user_correction_known=diag.holdout_user_correction_known,
            holdout_user_correction_rate=diag.holdout_user_correction_rate,
        )


@dataclass(frozen=True)
class LessonHoldoutReportDto(_CanonicalJsonDto):
    """Typed report row for one evaluated lesson."""

    lesson_ref: LessonRef
    policy_version: str
    deployment_mode: DeploymentMode
    pipeline_has_valid_assignments: bool
    causal_claim_permitted: bool
    causal_benefit_supported: bool
    dormant_recommended: bool
    evidence_label: EvidenceLabel
    conclusion: CausalConclusion
    itt: HoldoutIttSummaryDto
    secondary_diagnostics: SecondaryDiagnosticsDto
    exposure: HoldoutExposureSummaryDto
    quality_checks: tuple[QualityCheckDto, ...]
    failed_gate_codes: tuple[str, ...]
    deduplicated_delivery_rows: int

    @classmethod
    def from_domain(cls, item: LessonHoldoutEvaluation) -> LessonHoldoutReportDto:
        return cls(
            lesson_ref=item.lesson_ref,
            policy_version=item.policy_version,
            deployment_mode=item.deployment_mode,
            pipeline_has_valid_assignments=item.pipeline_has_valid_assignments,
            causal_claim_permitted=item.causal_claim_permitted,
            causal_benefit_supported=item.causal_benefit_supported,
            dormant_recommended=item.dormant_recommended,
            evidence_label=item.evidence_label,
            conclusion=item.conclusion,
            itt=HoldoutIttSummaryDto.from_domain(item.itt),
            secondary_diagnostics=SecondaryDiagnosticsDto.from_domain(item.secondary_diagnostics),
            exposure=HoldoutExposureSummaryDto.from_domain(item.exposure),
            quality_checks=tuple(QualityCheckDto.from_domain(c) for c in item.quality_checks),
            failed_gate_codes=item.failed_gate_codes,
            deduplicated_delivery_rows=item.deduplicated_delivery_rows,
        )


@dataclass(frozen=True)
class DenominatorExclusionsDto(_CanonicalJsonDto):
    """Counts isolated strictly outside randomized ITT denominators."""

    discover_out_of_scope: int
    excluded_always_show: int
    skills_not_eligible: int
    inactive_filtered: int
    non_focal_not_in_denominator: int


@dataclass(frozen=True)
class HoldoutStudyReportDto(_CanonicalJsonDto):
    """Top-level typed holdout report emitted by application layer prior to CLI formatting."""

    report_kind: str
    spec: PinnedSpecMetadata
    deployment_mode: DeploymentMode
    num_hypotheses_tested: int
    lessons: tuple[LessonHoldoutReportDto, ...]
    exclusions: DenominatorExclusionsDto
    pipeline_violations: tuple[str, ...]
    open_decisions: tuple[OpenPolicyDecisionRef, ...]


@dataclass(frozen=True)
class OptionComparisonPolicyDto(_CanonicalJsonDto):
    """Typed summary for one policy variant in §12.2 side-by-side comparison."""

    policy_mode: HoldoutPolicyMode
    total_requests: int
    work_deliveries: int
    discover_deliveries: int
    idempotent_replays: int
    randomized_assignments: int
    distinct_tasks_randomized: int
    distinct_lessons_randomized: int
    show_assignments: int
    holdout_assignments: int
    max_holdouts_per_task: int
    tasks_with_multiple_holdouts: int
    excluded_always_show_count: int
    skills_never_held_out_count: int
    multi_delivery_consistent: bool

    @classmethod
    def from_domain(cls, summary: PolicyExecutionSummary) -> OptionComparisonPolicyDto:
        return cls(
            policy_mode=summary.policy_mode,
            total_requests=summary.total_requests,
            work_deliveries=summary.work_deliveries,
            discover_deliveries=summary.discover_deliveries,
            idempotent_replays=summary.idempotent_replays,
            randomized_assignments=summary.randomized_assignments,
            distinct_tasks_randomized=summary.distinct_tasks_randomized,
            distinct_lessons_randomized=summary.distinct_lessons_randomized,
            show_assignments=summary.show_assignments,
            holdout_assignments=summary.holdout_assignments,
            max_holdouts_per_task=summary.max_holdouts_per_task,
            tasks_with_multiple_holdouts=summary.tasks_with_multiple_holdouts,
            excluded_always_show_count=summary.excluded_always_show_count,
            skills_never_held_out_count=summary.skills_never_held_out_count,
            multi_delivery_consistent=summary.multi_delivery_consistent,
        )


@dataclass(frozen=True)
class OptionComparisonReportDto(_CanonicalJsonDto):
    """Typed side-by-side comparison report for §12.2 Option (i) vs Option (ii)."""

    report_kind: str
    spec: PinnedSpecMetadata
    seed: int
    holdout_probability: float
    option_i: OptionComparisonPolicyDto
    option_ii: OptionComparisonPolicyDto
    recommended_policy_mode: HoldoutPolicyMode
    open_decisions: tuple[OpenPolicyDecisionRef, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return dataclass_to_dict(self)


def _resolve_open_decisions(
    open_decisions: Sequence[OpenPolicyDecisionRef] | None,
) -> tuple[OpenPolicyDecisionRef, ...]:
    if open_decisions is None:
        return default_open_policy_decisions()
    if not isinstance(open_decisions, Sequence) or isinstance(open_decisions, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid open_decisions")
    items = tuple(open_decisions)
    if not all(isinstance(d, OpenPolicyDecisionRef) for d in items):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid open_decisions")
    return items
def holdout_evaluation_to_dto(
    evaluation: HoldoutBatchEvaluation, *, open_decisions: Sequence[OpenPolicyDecisionRef] | None = None
) -> HoldoutStudyReportDto:
    """Convert domain ``HoldoutBatchEvaluation`` into typed application report DTO."""
    if not isinstance(evaluation, HoldoutBatchEvaluation):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid HoldoutBatchEvaluation")
    return HoldoutStudyReportDto(
        report_kind="sp6_holdout_report_v1", spec=PinnedSpecMetadata(),
        deployment_mode=evaluation.deployment_mode, num_hypotheses_tested=evaluation.num_hypotheses_tested,
        lessons=tuple(LessonHoldoutReportDto.from_domain(e) for e in evaluation.evaluations),
        exclusions=DenominatorExclusionsDto(
            discover_out_of_scope=evaluation.excluded_discover_count,
            excluded_always_show=evaluation.excluded_safety_pref_handoff_count,
            skills_not_eligible=evaluation.excluded_skill_count,
            inactive_filtered=evaluation.excluded_inactive_count,
            non_focal_not_in_denominator=evaluation.excluded_non_focal_count,
        ),
        pipeline_violations=evaluation.pipeline_violations, open_decisions=_resolve_open_decisions(open_decisions),
    )
def option_comparison_to_dto(
    comparison: OptionComparisonResult, *, open_decisions: Sequence[OpenPolicyDecisionRef] | None = None
) -> OptionComparisonReportDto:
    """Convert domain ``OptionComparisonResult`` into typed application report DTO."""
    if not isinstance(comparison, OptionComparisonResult):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid OptionComparisonResult")
    return OptionComparisonReportDto(
        report_kind="sp6_holdout_option_comparison_v1", spec=PinnedSpecMetadata(), seed=comparison.seed,
        holdout_probability=comparison.holdout_probability,
        option_i=OptionComparisonPolicyDto.from_domain(comparison.option_i),
        option_ii=OptionComparisonPolicyDto.from_domain(comparison.option_ii),
        recommended_policy_mode=HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
        open_decisions=_resolve_open_decisions(open_decisions),
    )


def build_holdout_report(
    observations: Sequence[HoldoutTrialObservation], *, deployment_mode: DeploymentMode = DeploymentMode.SINGLE_USER,
    gate_config: QualityGateConfig | None = None, peeking: PeekingContext | None = None,
    open_decisions: Sequence[OpenPolicyDecisionRef] | None = None,
    alpha_ledger: AlphaSpendingLedger | None = None, study_id: str | None = None,
) -> HoldoutStudyReportDto:
    """Evaluate trial observations and return a typed canonical-JSON-capable holdout report DTO."""
    evaluation = evaluate_holdout_batch(
        observations, deployment_mode=deployment_mode, gate_config=gate_config, peeking=peeking,
        alpha_ledger=alpha_ledger, study_id=study_id)
    return holdout_evaluation_to_dto(evaluation, open_decisions=open_decisions)


def build_option_comparison_report(
    *,
    seed: int,
    policy_version_prefix: str,
    holdout_probability: float,
    requests: Sequence[DeliveryRequest],
    focal_strategy: FocalSelectionStrategy = FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
    open_decisions: Sequence[OpenPolicyDecisionRef] | None = None,
) -> OptionComparisonReportDto:
    """Run §12.2 Option (i) vs Option (ii) and return a typed canonical-JSON comparison DTO."""
    prob = require_probability(holdout_probability, label="holdout_probability")
    comparison = compare_option_i_vs_option_ii(
        seed=seed,
        policy_version_prefix=policy_version_prefix,
        holdout_probability=prob,
        requests=requests,
        focal_strategy=focal_strategy,
    )
    return option_comparison_to_dto(comparison, open_decisions=open_decisions)
