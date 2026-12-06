"""ITT holdout evaluator, supplementary exposure breakdown, and causal quality gates (spec §§8.4, 12.2, 12.3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement.holdout.models import (
    CandidateKind,
    CausalConclusion,
    DeploymentMode,
    EvidenceLabel,
    ExposureEvidence,
    HoldoutArm,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    LessonRef,
    ObservationCompleteness,
    PeekingContext,
    PrepareTaskMode,
    QualityGateConfig,
    TaskOutcomeValue,
    _DictMixin,
    _RoundedDictMixin,
)

PROXY_EXPOSURE_ASSUMPTIONS: tuple[str, ...] = (
    "served_only proves server dispatch (ServedReceipt) only, never client ingestion or application",
    "read_ack and served_only are never merged into a single received flag",
    "exposure subgroups are post-randomization and subject to compliance bias; primary claim remains ITT",
)


def _normal_z_for_alpha(alpha: float) -> float:
    if abs(alpha - 0.05) < 1e-12:
        return 1.959963984540054
    lo, hi, inv_sqrt2 = 0.0, 10.0, 1.0 / math.sqrt(2.0)
    for _ in range(64):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if math.erfc(mid * inv_sqrt2) > alpha else (lo, mid)
    return 0.5 * (lo + hi)


def _wilson_ci(successes: int, total: int, z: float) -> tuple[float, float]:
    p, z2 = successes / float(total), z * z
    denom = 1.0 + z2 / float(total)
    center = (p + z2 / (2.0 * float(total))) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * float(total))) / float(total))
    return max(0.0, center - half), min(1.0, center + half)


def _newcombe_diff_ci(s1: int, n1: int, s0: int, n0: int, z: float) -> tuple[float, float]:
    p1, p0 = s1 / float(n1), s0 / float(n0)
    l1, u1 = _wilson_ci(s1, n1, z)
    l0, u0 = _wilson_ci(s0, n0, z)
    diff = p1 - p0
    return (
        max(-1.0, diff - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)),
        min(1.0, diff + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)),
    )


def _two_proportion_p_value(s1: int, n1: int, s0: int, n0: int) -> float:
    pooled = (s1 + s0) / float(n1 + n0)
    if pooled <= 0.0 or pooled >= 1.0:
        return 1.0
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / float(n1) + 1.0 / float(n0)))
    return 1.0 if se <= 0.0 else math.erfc(abs((s1 / float(n1)) - (s0 / float(n0))) / (se * math.sqrt(2.0)))


def _srm_chi2_p_value(observed_holdout: int, total: int, expected_holdout_prob: float) -> float:
    if total <= 0 or not (0.0 < expected_holdout_prob < 1.0):
        return 0.0
    exp_h, exp_s = float(total) * expected_holdout_prob, float(total) * (1.0 - expected_holdout_prob)
    chi2 = ((observed_holdout - exp_h) ** 2) / exp_h + (((total - observed_holdout) - exp_s) ** 2) / exp_s
    return math.erfc(math.sqrt(chi2 / 2.0))


def _benjamini_hochberg(p_values: Sequence[float]) -> tuple[float, ...]:
    n = len(p_values)
    indexed = sorted(enumerate(p_values), key=lambda pair: pair[1])
    adjusted, running_min = [1.0] * n, 1.0
    for rank_idx in range(n - 1, -1, -1):
        orig_idx, p_val = indexed[rank_idx]
        running_min = min(running_min, min(1.0, (p_val * float(n)) / float(rank_idx + 1)))
        adjusted[orig_idx] = running_min
    return tuple(adjusted)


@dataclass(frozen=True)
class QualityCheckResult(_DictMixin):
    name: str
    passed: bool
    observed: str
    threshold: str
    reason_code: str


@dataclass(frozen=True)
class ExposureSubgroupStats(_RoundedDictMixin):
    evidence_level: ExposureEvidence
    assigned_count: int
    complete_count: int
    success_count: int
    coverage_within_show: float
    success_rate: float | None


@dataclass(frozen=True)
class SupplementaryExposureAnalysis(_RoundedDictMixin):
    is_primary_itt: bool
    read_ack: ExposureSubgroupStats
    served_only: ExposureSubgroupStats
    unknown: ExposureSubgroupStats
    holdout_leakage_count: int
    holdout_leakage_rate: float
    proxy_assumptions: tuple[str, ...] = PROXY_EXPOSURE_ASSUMPTIONS


@dataclass(frozen=True)
class IttEstimate(_RoundedDictMixin):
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


@dataclass(frozen=True)
class LessonHoldoutEvaluation(_DictMixin):
    lesson_ref: LessonRef
    policy_version: str
    deployment_mode: DeploymentMode
    pipeline_has_valid_assignments: bool
    causal_claim_permitted: bool
    causal_benefit_supported: bool
    dormant_recommended: bool
    evidence_label: EvidenceLabel
    conclusion: CausalConclusion
    itt: IttEstimate
    exposure: SupplementaryExposureAnalysis
    quality_checks: tuple[QualityCheckResult, ...]
    failed_gate_codes: tuple[str, ...]
    deduplicated_delivery_rows: int


@dataclass(frozen=True)
class HoldoutBatchEvaluation:
    """Batch evaluation across one or more lessons plus isolated out-of-denominator counts."""

    deployment_mode: DeploymentMode
    num_hypotheses_tested: int
    evaluations: tuple[LessonHoldoutEvaluation, ...]
    excluded_discover_count: int
    excluded_safety_pref_handoff_count: int
    excluded_skill_count: int
    excluded_inactive_count: int
    excluded_non_focal_count: int
    pipeline_violations: tuple[str, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        excluded: dict[str, JsonValue] = {
            "discover_out_of_scope": self.excluded_discover_count,
            "excluded_always_show": self.excluded_safety_pref_handoff_count,
            "skills_not_eligible": self.excluded_skill_count,
            "inactive_filtered": self.excluded_inactive_count,
            "non_focal_not_in_denominator": self.excluded_non_focal_count,
        }
        return {"deployment_mode": self.deployment_mode.value, "num_hypotheses_tested": self.num_hypotheses_tested,
                "evaluations": [e.to_dict() for e in self.evaluations], "excluded_counts": excluded,
                "pipeline_violations": list(self.pipeline_violations)}


_COMPLETENESS_RANK = {
    ObservationCompleteness.COMPLETE: 3, ObservationCompleteness.PARTIAL: 2,
    ObservationCompleteness.PENDING: 1, ObservationCompleteness.MISSING: 0,
}


def _best_exposure(levels: Sequence[ExposureEvidence]) -> ExposureEvidence:
    if ExposureEvidence.READ_ACK in levels:
        return ExposureEvidence.READ_ACK
    return ExposureEvidence.SERVED_ONLY if ExposureEvidence.SERVED_ONLY in levels else ExposureEvidence.UNKNOWN


def _merge_opt_bool(values: Sequence[bool | None]) -> tuple[bool | None, bool]:
    present = {v for v in values if v is not None}
    return (None, True) if len(present) > 1 else ((next(iter(present)) if present else None), False)


def _normalize_task_trial(rows: Sequence[HoldoutTrialObservation]) -> tuple[HoldoutTrialObservation, list[str]]:
    ordered = sorted(rows, key=lambda r: r.delivery_id)
    violations: list[str] = []
    if (len({r.arm for r in ordered}) != 1 or len({r.policy_version for r in ordered}) != 1
            or len({r.policy_mode for r in ordered}) != 1 or len({r.seed for r in ordered}) != 1):
        violations.append("inconsistent_task_assignment")
    if (len({round(r.assignment_probability, 6) for r in ordered}) != 1
            or len({round(r.selection_probability, 6) for r in ordered}) != 1):
        violations.append("inconsistent_task_propensity")
    if any(r.arm is HoldoutArm.HOLDOUT and r.delivered for r in ordered):
        violations.append("holdout_item_delivered")
    if any(r.arm is HoldoutArm.SHOW and not r.delivered for r in ordered):
        violations.append("show_item_not_delivered")
    within_window = all(r.within_outcome_window for r in ordered)
    complete_rows = [r for r in ordered if r.observation_completeness is ObservationCompleteness.COMPLETE]
    complete_outcomes = {r.outcome for r in complete_rows}
    if len(complete_outcomes) > 1:
        violations.append("conflicting_task_outcomes")
        comp, outcome = ObservationCompleteness.MISSING, TaskOutcomeValue.UNKNOWN
    elif not within_window:
        comp, outcome = ObservationCompleteness.MISSING, TaskOutcomeValue.UNKNOWN
    elif complete_rows:
        comp, outcome = ObservationCompleteness.COMPLETE, complete_rows[0].outcome
    else:
        comp = max((r.observation_completeness for r in ordered), key=lambda c: _COMPLETENESS_RANK[c])
        outcome = TaskOutcomeValue.UNKNOWN
    repeat_err, rep_conflict = _merge_opt_bool([r.repeat_error for r in ordered])
    user_corr, usr_conflict = _merge_opt_bool([r.user_correction for r in ordered])
    if rep_conflict or usr_conflict:
        violations.append("conflicting_task_outcomes")
    return replace(
        ordered[0], exposure_evidence=_best_exposure([r.exposure_evidence for r in ordered]),
        observation_completeness=comp, outcome=outcome, repeat_error=repeat_err, user_correction=user_corr,
        within_outcome_window=within_window, carryover_detected=any(r.carryover_detected for r in ordered),
        in_denominator=True, is_excluded=False, prepare_task_mode=PrepareTaskMode.WORK,
        candidate_kind=CandidateKind.LESSON,
    ), violations


def _arm_summary(trials: Sequence[HoldoutTrialObservation]) -> tuple[int, int, int, int, float, float | None]:
    total = len(trials)
    complete = [
        t for t in trials if t.observation_completeness is ObservationCompleteness.COMPLETE
        and t.outcome in (TaskOutcomeValue.SUCCESS, TaskOutcomeValue.FAILURE)
    ]
    n_comp = len(complete)
    succ = sum(1 for t in complete if t.outcome is TaskOutcomeValue.SUCCESS)
    inc = total - n_comp
    miss = (inc / float(total)) if total > 0 else 1.0
    return total, n_comp, succ, inc, miss, (succ / float(n_comp)) if n_comp else None


def _build_exposure_subgroup(
    trials: Sequence[HoldoutTrialObservation], level: ExposureEvidence, show_total: int
) -> ExposureSubgroupStats:
    subset = [t for t in trials if t.exposure_evidence is level]
    total, n_comp, succ, _inc, _miss, rate = _arm_summary(subset)
    return ExposureSubgroupStats(
        evidence_level=level, assigned_count=total, complete_count=n_comp, success_count=succ,
        coverage_within_show=(total / float(show_total)) if show_total > 0 else 0.0, success_rate=rate,
    )


def _evaluate_lesson_preliminary(
    *, lesson_ref: LessonRef, trials: Sequence[HoldoutTrialObservation], dedup_rows_removed: int,
    task_violations: Sequence[str], deployment_mode: DeploymentMode,
    gate_config: QualityGateConfig, peeking: PeekingContext,
) -> tuple[LessonHoldoutEvaluation, float | None]:
    policy_versions = sorted({t.policy_version for t in trials})
    policy_version = policy_versions[0] if len(policy_versions) == 1 else "mixed_policies"
    declared_probs = sorted({
        round(t.assignment_probability if t.arm is HoldoutArm.HOLDOUT else 1.0 - t.assignment_probability, 6)
        for t in trials
    })
    violations = list(task_violations)
    if len(policy_versions) != 1:
        violations.append("mixed_policy_versions")
    if len(declared_probs) != 1 or not (0.0 < declared_probs[0] < 1.0):
        violations.append("heterogeneous_or_invalid_propensity")
    pipeline_valid = len(violations) == 0
    show_trials = [t for t in trials if t.arm is HoldoutArm.SHOW]
    holdout_trials = [t for t in trials if t.arm is HoldoutArm.HOLDOUT]
    show_total, n1, show_succ, show_inc, show_miss, show_rate = _arm_summary(show_trials)
    holdout_total, n0, holdout_succ, holdout_inc, holdout_miss, holdout_rate = _arm_summary(holdout_trials)
    ate_diff = (show_rate - holdout_rate) if (show_rate is not None and holdout_rate is not None) else None
    ci_low, ci_high = (
        _newcombe_diff_ci(show_succ, n1, holdout_succ, n0, _normal_z_for_alpha(gate_config.alpha))
        if ate_diff is not None else (None, None)
    )
    raw_p = _two_proportion_p_value(show_succ, n1, holdout_succ, n0) if ate_diff is not None else None
    manski_low, manski_high = (
        ((show_succ / float(show_total)) - ((holdout_succ + holdout_inc) / float(holdout_total)),
         ((show_succ + show_inc) / float(show_total)) - (holdout_succ / float(holdout_total)))
        if show_total > 0 and holdout_total > 0 else (None, None)
    )
    itt = IttEstimate(
        show_assigned_total=show_total, show_complete_count=n1, show_incomplete_count=show_inc,
        show_success_count=show_succ, show_success_rate=show_rate, show_missing_rate=show_miss,
        holdout_assigned_total=holdout_total, holdout_complete_count=n0, holdout_incomplete_count=holdout_inc,
        holdout_success_count=holdout_succ, holdout_success_rate=holdout_rate, holdout_missing_rate=holdout_miss,
        ate_diff=ate_diff, ci_95_low=ci_low, ci_95_high=ci_high, raw_p_value=raw_p, adjusted_p_value=None,
        manski_worst_case_low=manski_low, manski_worst_case_high=manski_high,
    )
    read_ack_stats, served_stats, unknown_stats = (
        _build_exposure_subgroup(show_trials, lvl, show_total)
        for lvl in (ExposureEvidence.READ_ACK, ExposureEvidence.SERVED_ONLY, ExposureEvidence.UNKNOWN)
    )
    leakage_cnt = sum(1 for t in holdout_trials if t.exposure_evidence is not ExposureEvidence.UNKNOWN)
    leakage_rate = (leakage_cnt / float(holdout_total)) if holdout_total > 0 else 0.0
    exposure = SupplementaryExposureAnalysis(
        is_primary_itt=False, read_ack=read_ack_stats, served_only=served_stats, unknown=unknown_stats,
        holdout_leakage_count=leakage_cnt, holdout_leakage_rate=leakage_rate,
    )
    expected_p = (
        gate_config.expected_holdout_probability if gate_config.expected_holdout_probability is not None
        else (declared_probs[0] if len(declared_probs) == 1 else 0.5)
    )
    g, total_trials = gate_config, show_total + holdout_total
    srm_p = _srm_chi2_p_value(holdout_total, total_trials, expected_p)
    max_miss, diff_miss = max(show_miss, holdout_miss), abs(show_miss - holdout_miss)
    carryover_rate = (sum(1 for t in trials if t.carryover_detected) / float(total_trials)) if total_trials > 0 else 0.0
    peeking_ok = g.allow_uncorrected_peeking or not peeking.has_violation
    floor, cov = g.min_records_per_arm, read_ack_stats.coverage_within_show

    def _chk(name: str, ok: bool, obs: str, thr: str, code: str) -> QualityCheckResult:
        return QualityCheckResult(name=name, passed=ok, observed=obs, threshold=thr, reason_code="ok" if ok else code)

    srm_obs = f"srm_p={srm_p:.6f} (show={show_total},holdout={holdout_total},p={expected_p:.3f})"
    peek_obs = f"peeks={peeking.peek_count}/{peeking.allowed_peeks},early={peeking.stopped_early_on_significance}"
    integ_obs = "clean" if pipeline_valid else ",".join(sorted(set(violations)))
    checks = (
        _chk("pipeline_assignment_integrity", pipeline_valid, integ_obs, "zero_violations",
             "pipeline_assignment_invalid"),
        _chk("deployment_mode_q7", deployment_mode is DeploymentMode.MULTI_USER,
             deployment_mode.value, DeploymentMode.MULTI_USER.value, "q7_single_user_deferred"),
        _chk("sample_floor_per_arm", n1 >= floor and n0 >= floor,
             f"show={n1},holdout={n0}", f">={floor}", "insufficient_sample"),
        _chk("arm_balance_srm", srm_p >= g.max_srm_chi2_p_floor,
             srm_obs, f"srm_p>={g.max_srm_chi2_p_floor}", "arm_imbalance_srm"),
        _chk("missingness_rate", max_miss <= g.max_missing_rate,
             f"max={max_miss:.4f}", f"<={g.max_missing_rate:.4f}", "excessive_missingness"),
        _chk("differential_missingness", diff_miss <= g.max_differential_missingness,
             f"diff={diff_miss:.4f}", f"<={g.max_differential_missingness:.4f}", "differential_missingness"),
        _chk("exposure_coverage", cov >= g.min_show_read_ack_coverage,
             f"read_ack={cov:.4f}", f">={g.min_show_read_ack_coverage:.4f}", "low_exposure_coverage"),
        _chk("holdout_contamination", leakage_rate <= g.max_holdout_exposure_leakage_rate,
             f"leakage={leakage_rate:.4f}", f"<={g.max_holdout_exposure_leakage_rate:.4f}", "holdout_contamination"),
        _chk("carryover_bound", carryover_rate <= g.max_carryover_violation_rate,
             f"carryover={carryover_rate:.4f}", f"<={g.max_carryover_violation_rate:.4f}", "carryover_violation"),
        _chk("peeking_discipline", peeking_ok, peek_obs, "within_alpha_plan", "peeking_violation"),
    )
    return LessonHoldoutEvaluation(
        lesson_ref=lesson_ref, policy_version=policy_version, deployment_mode=deployment_mode,
        pipeline_has_valid_assignments=pipeline_valid, causal_claim_permitted=False, causal_benefit_supported=False,
        dormant_recommended=False, evidence_label=EvidenceLabel.CORRELATIONAL,
        conclusion=CausalConclusion.PIPELINE_VALID_QUALITY_FAILED, itt=itt, exposure=exposure,
        quality_checks=checks, failed_gate_codes=tuple(c.reason_code for c in checks if not c.passed),
        deduplicated_delivery_rows=dedup_rows_removed,
    ), raw_p


def _classify_observation(obs: HoldoutTrialObservation) -> tuple[str, list[str]]:
    viols: list[str] = []
    if obs.prepare_task_mode is PrepareTaskMode.DISCOVER or obs.arm is HoldoutArm.OUT_OF_SCOPE_DISCOVER:
        if obs.in_denominator or (obs.prepare_task_mode is PrepareTaskMode.DISCOVER
                                  and obs.arm in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT)):
            viols.append("discover_mode_in_denominator_or_held_out")
        elif obs.prepare_task_mode is PrepareTaskMode.DISCOVER and obs.arm is not HoldoutArm.OUT_OF_SCOPE_DISCOVER:
            viols.append("discover_mode_unexpected_arm")
        elif obs.prepare_task_mode is not PrepareTaskMode.DISCOVER:
            viols.append("unexpected_discover_arm_in_work")
        return "discover", viols
    if obs.is_excluded or obs.candidate_kind is CandidateKind.HANDOFF or obs.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW:
        if obs.arm is HoldoutArm.HOLDOUT or not obs.delivered:
            viols.append("excluded_lesson_held_out")
        if obs.in_denominator:
            viols.append("excluded_lesson_in_denominator")
        elif obs.arm not in (HoldoutArm.EXCLUDED_ALWAYS_SHOW, HoldoutArm.HOLDOUT):
            viols.append("excluded_item_wrong_arm")
        return "excluded", viols
    if obs.candidate_kind is CandidateKind.SKILL or obs.arm is HoldoutArm.NOT_ELIGIBLE_SKILL:
        if obs.arm is HoldoutArm.HOLDOUT or not obs.delivered:
            viols.append("skill_held_out_in_rev17")
        if obs.in_denominator:
            viols.append("skill_in_denominator_in_rev17")
        if obs.candidate_kind is not CandidateKind.SKILL:
            viols.append("non_skill_in_skill_arm")
        return "skill", viols
    if obs.arm is HoldoutArm.INELIGIBLE_INACTIVE:
        if obs.delivered:
            viols.append("inactive_lesson_delivered")
        if obs.in_denominator:
            viols.append("inactive_lesson_in_denominator")
        return "inactive", viols
    if not obs.in_denominator:
        if obs.arm is HoldoutArm.HOLDOUT:
            viols.append("holdout_excluded_from_denominator")
        elif obs.arm is HoldoutArm.SHOW and not obs.delivered:
            viols.append("show_item_not_delivered")
        elif obs.arm is not HoldoutArm.SHOW:
            viols.append("unexpected_arm_outside_denominator")
        return "non_focal", viols
    return "randomized", viols


def _finalize_lesson_eval(
    item: LessonHoldoutEvaluation, adj_p: float | None, config: QualityGateConfig
) -> LessonHoldoutEvaluation:
    itt_with_adj = replace(item.itt, adjusted_p_value=adj_p)
    causal_ok = benefit_ok = dormant_ok = False
    label = EvidenceLabel.CORRELATIONAL
    if not item.pipeline_has_valid_assignments:
        conclusion = CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
    elif item.deployment_mode is DeploymentMode.SINGLE_USER:
        conclusion = CausalConclusion.Q7_SINGLE_USER_DEFERRED
    elif "insufficient_sample" in item.failed_gate_codes:
        conclusion = CausalConclusion.INSUFFICIENT_SAMPLE
    elif item.failed_gate_codes:
        conclusion = CausalConclusion.PIPELINE_VALID_QUALITY_FAILED
    else:
        label, causal_ok = EvidenceLabel.CAUSAL, True
        ci_lo, ci_hi = itt_with_adj.ci_95_low, itt_with_adj.ci_95_high
        if ci_lo is not None and adj_p is not None and ci_lo > config.benefit_margin and adj_p <= config.alpha:
            benefit_ok, conclusion = True, CausalConclusion.CAUSAL_BENEFIT_SUPPORTED
        elif ci_hi is not None and adj_p is not None and ci_hi < -config.harm_margin and adj_p <= config.alpha:
            dormant_ok, conclusion = True, CausalConclusion.CAUSAL_HARM_DORMANT_RECOMMENDED
        else:
            conclusion = CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    return replace(item, causal_claim_permitted=causal_ok, causal_benefit_supported=benefit_ok,
                   dormant_recommended=dormant_ok, evidence_label=label, conclusion=conclusion, itt=itt_with_adj)


def evaluate_holdout_batch(
    observations: Sequence[HoldoutTrialObservation], *, deployment_mode: DeploymentMode = DeploymentMode.MULTI_USER,
    gate_config: QualityGateConfig | None = None, peeking: PeekingContext | None = None,
) -> HoldoutBatchEvaluation:
    """Evaluate trial observations across lessons with BH multiplicity control and strict causal gates."""
    if isinstance(observations, (str, bytes)) or not all(isinstance(o, HoldoutTrialObservation) for o in observations):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid observation sequence")
    config = gate_config or QualityGateConfig()
    peek_ctx = peeking or PeekingContext()
    counts = {"discover": 0, "excluded": 0, "skill": 0, "inactive": 0, "non_focal": 0}
    pipeline_violations: list[str] = []
    by_lesson_task: dict[LessonRef, dict[str, list[HoldoutTrialObservation]]] = {}
    task_modes: dict[str, set[HoldoutPolicyMode]] = {}
    opt1_denom_refs: dict[str, set[LessonRef]] = {}
    opt1_held_refs: dict[str, set[LessonRef]] = {}
    for obs in observations:
        if obs.prepare_task_mode is PrepareTaskMode.WORK and (
            obs.in_denominator or obs.arm in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT)
        ):
            task_modes.setdefault(obs.task_id, set()).add(obs.policy_mode)
        if obs.policy_mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK and obs.in_denominator:
            opt1_denom_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
        if obs.policy_mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK and obs.arm is HoldoutArm.HOLDOUT:
            opt1_held_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
        bucket, row_viols = _classify_observation(obs)
        pipeline_violations.extend(row_viols)
        if bucket == "randomized":
            by_lesson_task.setdefault(obs.lesson_ref, {}).setdefault(obs.task_id, []).append(obs)
        else:
            counts[bucket] += 1
    if any(len(modes) > 1 for modes in task_modes.values()):
        pipeline_violations.append("mixed_task_policy_modes")
    if any(len(r) > 1 for r in opt1_denom_refs.values()) or any(len(r) > 1 for r in opt1_held_refs.values()):
        pipeline_violations.append("option_i_multiple_lessons_in_task")
    prelims: list[LessonHoldoutEvaluation] = []
    raw_p_indices: list[int] = []
    raw_p_values: list[float] = []
    for lesson_ref in sorted(by_lesson_task, key=lambda r: r.sort_key()):
        task_map, merged_trials, dedup_removed = by_lesson_task[lesson_ref], [], 0
        task_violations = list(pipeline_violations)
        for task_id in sorted(task_map):
            dedup_removed += max(0, len(task_map[task_id]) - 1)
            merged, row_viols = _normalize_task_trial(task_map[task_id])
            merged_trials.append(merged)
            task_violations.extend(row_viols)
        prelim, raw_p = _evaluate_lesson_preliminary(
            lesson_ref=lesson_ref, trials=merged_trials, dedup_rows_removed=dedup_removed,
            task_violations=task_violations, deployment_mode=deployment_mode, gate_config=config, peeking=peek_ctx,
        )
        if raw_p is not None:
            raw_p_indices.append(len(prelims))
            raw_p_values.append(raw_p)
        prelims.append(prelim)
    adj_map = {idx: p for idx, p in zip(raw_p_indices, _benjamini_hochberg(raw_p_values), strict=True)}
    final_evals = tuple(_finalize_lesson_eval(item, adj_map.get(idx), config) for idx, item in enumerate(prelims))
    return HoldoutBatchEvaluation(
        deployment_mode=deployment_mode, num_hypotheses_tested=len(final_evals), evaluations=final_evals,
        excluded_discover_count=counts["discover"], excluded_safety_pref_handoff_count=counts["excluded"],
        excluded_skill_count=counts["skill"], excluded_inactive_count=counts["inactive"],
        excluded_non_focal_count=counts["non_focal"], pipeline_violations=tuple(sorted(set(pipeline_violations))),
    )
