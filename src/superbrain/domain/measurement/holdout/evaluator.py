"""ITT holdout evaluator, supplementary exposure breakdown, and causal quality gates (spec §§8.4, 12.2, 12.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement.holdout._classify import (
    _arm_summary,
    _flag_rate,
    audit_batch_delivery_consistency,
    audit_inactive_chronology,
    classify_observation,
    format_probability_or_rate,
    normalize_task_trial,
)
from superbrain.domain.measurement.holdout._stats import (
    benjamini_hochberg,
    newcombe_diff_ci,
    normal_z_for_alpha,
    srm_chi2_p_value,
    two_proportion_p_value,
)
from superbrain.domain.measurement.holdout.models import (
    CausalConclusion,
    DeploymentMode,
    EvidenceLabel,
    ExposureEvidence,
    HoldoutArm,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    LessonRef,
    PeekingContext,
    PrepareTaskMode,
    QualityGateConfig,
    _DictMixin,
)

PROXY_EXPOSURE_ASSUMPTIONS: tuple[str, ...] = (
    "served_only proves server dispatch (ServedReceipt) only, never client ingestion or application",
    "read_ack and served_only are never merged into a single received flag",
    "exposure subgroups are post-randomization and subject to compliance bias; primary claim remains ITT",
)


@dataclass(frozen=True)
class QualityCheckResult(_DictMixin):
    name: str
    passed: bool
    observed: str
    threshold: str
    reason_code: str


@dataclass(frozen=True)
class ExposureSubgroupStats(_DictMixin):
    evidence_level: ExposureEvidence
    assigned_count: int
    complete_count: int
    success_count: int
    coverage_within_show: float
    success_rate: float | None


@dataclass(frozen=True)
class SupplementaryExposureAnalysis(_DictMixin):
    is_primary_itt: bool
    read_ack: ExposureSubgroupStats
    served_only: ExposureSubgroupStats
    unknown: ExposureSubgroupStats
    holdout_leakage_count: int
    holdout_leakage_rate: float
    proxy_assumptions: tuple[str, ...] = PROXY_EXPOSURE_ASSUMPTIONS
    inactive_leakage_count: int = 0


@dataclass(frozen=True)
class IttEstimate(_DictMixin):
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
class SecondaryDiagnostics(_DictMixin):
    """D-H7 secondary trial diagnostics aggregated per arm over non-missing flags."""

    show_repeat_error_known: int
    show_repeat_error_rate: float | None
    holdout_repeat_error_known: int
    holdout_repeat_error_rate: float | None
    show_user_correction_known: int
    show_user_correction_rate: float | None
    holdout_user_correction_known: int
    holdout_user_correction_rate: float | None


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
    secondary_diagnostics: SecondaryDiagnostics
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
        return {
            "deployment_mode": self.deployment_mode.value, "num_hypotheses_tested": self.num_hypotheses_tested,
            "evaluations": [e.to_dict() for e in self.evaluations],
            "excluded_counts": {
                "discover_out_of_scope": self.excluded_discover_count,
                "excluded_always_show": self.excluded_safety_pref_handoff_count,
                "skills_not_eligible": self.excluded_skill_count,
                "inactive_filtered": self.excluded_inactive_count,
                "non_focal_not_in_denominator": self.excluded_non_focal_count,
            },
            "pipeline_violations": list(self.pipeline_violations),
        }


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
    extra_leak_tasks: frozenset[str] = frozenset(), holdout_leak_tasks: frozenset[str] = frozenset(),
    all_holdout_tasks: frozenset[str] = frozenset(),
) -> tuple[LessonHoldoutEvaluation, float | None, list[str], float, float | None, float | None]:
    policy_versions = sorted({t.policy_version for t in trials})
    policy_version = policy_versions[0] if len(policy_versions) == 1 else "mixed_policies"
    policy_modes = {t.policy_mode for t in trials}
    raw_probs = [t.assignment_probability if t.arm is HoldoutArm.HOLDOUT else 1.0 - t.assignment_probability
                 for t in trials]
    lesson_viols: list[str] = []
    if trials:
        if len(policy_versions) != 1:
            lesson_viols.append("mixed_policy_versions")
        if len(policy_modes) != 1:
            lesson_viols.append("mixed_policy_modes")
        if len({t.focal_strategy for t in trials}) > 1:
            lesson_viols.append("mixed_focal_strategies")
        if any(t.selection_probability <= 0.0 or t.selection_probability > 1.0 for t in trials):
            lesson_viols.append("invalid_selection_probability")
        if any(not (0.0 < p < 1.0) for p in raw_probs) or (max(raw_probs) - min(raw_probs) > 1e-12):
            lesson_viols.append("heterogeneous_or_invalid_propensity")
        if (exp := gate_config.expected_holdout_probability) is not None:
            tol = max(1e-12, min(1e-9, 1e-3 * min(exp, 1.0 - exp)))
            if any(abs(exp - p) > tol for p in raw_probs):
                lesson_viols.append("expected_vs_declared_propensity_mismatch")
    violations = [*task_violations, *lesson_viols]
    pipeline_valid = len(violations) == 0
    show_trials = [t for t in trials if t.arm is HoldoutArm.SHOW]
    holdout_trials = [t for t in trials if t.arm is HoldoutArm.HOLDOUT]
    show_total, n1, show_succ, show_inc, show_miss, show_rate = _arm_summary(show_trials)
    holdout_total, n0, holdout_succ, holdout_inc, holdout_miss, holdout_rate = _arm_summary(holdout_trials)
    ate_diff = (show_rate - holdout_rate) if (show_rate is not None and holdout_rate is not None) else None
    ci_low, ci_high = (
        newcombe_diff_ci(show_succ, n1, holdout_succ, n0, normal_z_for_alpha(0.05))
        if ate_diff is not None else (None, None)
    )
    raw_p = two_proportion_p_value(show_succ, n1, holdout_succ, n0) if ate_diff is not None else None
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
    leak_tasks = set(holdout_leak_tasks) | {
        t.task_id for t in holdout_trials if t.exposure_evidence is not ExposureEvidence.UNKNOWN or t.delivered}
    leak_denom = set(all_holdout_tasks) | {t.task_id for t in holdout_trials}
    leakage_cnt = len(leak_tasks)
    leakage_rate = (leakage_cnt / float(len(leak_denom))) if leak_denom else 0.0
    inactive_leak_cnt = len(extra_leak_tasks)
    exposure = SupplementaryExposureAnalysis(
        is_primary_itt=False, read_ack=read_ack_stats, served_only=served_stats, unknown=unknown_stats,
        holdout_leakage_count=leakage_cnt, holdout_leakage_rate=leakage_rate,
        inactive_leakage_count=inactive_leak_cnt,
    )
    expected_p = (
        gate_config.expected_holdout_probability if gate_config.expected_holdout_probability is not None
        else (raw_probs[0] if raw_probs else 0.5)
    )
    g, total_trials = gate_config, show_total + holdout_total
    srm_p = srm_chi2_p_value(holdout_total, total_trials, expected_p)
    max_miss, diff_miss = max(show_miss, holdout_miss), abs(show_miss - holdout_miss)
    carryover_rate = (sum(1 for t in trials if t.carryover_detected) / float(total_trials)) if total_trials > 0 else 0.0
    has_adj_alpha = (
        peeking.sequential_alpha_spent and peeking.sequential_adjusted_alpha is not None
        and peeking.sequential_adjusted_alpha <= (g.alpha / float(peeking.peek_count))
    )
    peeking_ok = (not peeking.stopped_early_on_significance) and (
        g.allow_uncorrected_peeking or peeking.peek_count <= peeking.allowed_peeks or has_adj_alpha
    )
    eff_alpha = (
        peeking.sequential_adjusted_alpha
        if (peeking.peek_count > peeking.allowed_peeks and has_adj_alpha
            and peeking.sequential_adjusted_alpha is not None)
        else g.alpha
    )
    dec_ci_lo, dec_ci_hi = (
        (ci_low, ci_high)
        if eff_alpha == 0.05
        else (newcombe_diff_ci(show_succ, n1, holdout_succ, n0, normal_z_for_alpha(eff_alpha))
              if ate_diff is not None else (None, None))
    )
    floor, cov = g.min_records_per_arm, read_ack_stats.coverage_within_show

    def _chk(name: str, ok: bool, obs: str, thr: str, code: str) -> QualityCheckResult:
        return QualityCheckResult(name=name, passed=ok, observed=obs, threshold=thr, reason_code="ok" if ok else code)

    fmt = format_probability_or_rate
    exp_fmt, srm_fmt = fmt(expected_p, decimals=3), fmt(srm_p, decimals=6)
    srm_obs = f"srm_p={srm_fmt} (show={show_total},holdout={holdout_total},p={exp_fmt})"
    peek_obs = (
        f"peeks={peeking.peek_count}/{peeking.allowed_peeks},spent={peeking.sequential_alpha_spent},"
        f"adj={peeking.sequential_adjusted_alpha},eff={eff_alpha},early={peeking.stopped_early_on_significance}"
    )
    integ_obs = "clean" if pipeline_valid else ",".join(sorted(set(violations)))
    leak_ok = (leakage_cnt == 0) and (inactive_leak_cnt == 0)
    leak_obs = (f"leakage={fmt(leakage_rate)},inactive_leaks={inactive_leak_cnt}" if inactive_leak_cnt > 0
                else f"leakage={fmt(leakage_rate)}")
    checks = (
        _chk("pipeline_assignment_integrity", pipeline_valid, integ_obs, "zero_violations",
             "pipeline_assignment_invalid"),
        _chk("deployment_mode_q7", deployment_mode is DeploymentMode.MULTI_USER,
             deployment_mode.value, DeploymentMode.MULTI_USER.value, "q7_single_user_deferred"),
        _chk("sample_floor_per_arm", n1 >= floor and n0 >= floor,
             f"show={n1},holdout={n0}", f">={floor}", "insufficient_sample"),
        _chk("arm_balance_srm", srm_p >= g.max_srm_chi2_p_floor, srm_obs,
             f"srm_p>={fmt(g.max_srm_chi2_p_floor)}", "arm_imbalance_srm"),
        _chk("missingness_rate", max_miss <= g.max_missing_rate, f"max={fmt(max_miss)}",
             f"<={fmt(g.max_missing_rate)}", "excessive_missingness"),
        _chk("differential_missingness", diff_miss <= g.max_differential_missingness,
             f"diff={fmt(diff_miss)}", f"<={fmt(g.max_differential_missingness)}", "differential_missingness"),
        _chk("exposure_coverage", cov >= g.min_show_read_ack_coverage,
             f"read_ack={fmt(cov)}", f">={fmt(g.min_show_read_ack_coverage)}", "low_exposure_coverage"),
        _chk("holdout_contamination", leak_ok, leak_obs,
             f"<={fmt(g.max_holdout_exposure_leakage_rate)}", "holdout_contamination"),
        _chk("carryover_bound", carryover_rate <= g.max_carryover_violation_rate,
             f"carryover={fmt(carryover_rate)}", f"<={fmt(g.max_carryover_violation_rate)}", "carryover_violation"),
        _chk("peeking_discipline", peeking_ok, peek_obs,
             f"<=alpha/{peeking.peek_count}" if peeking.peek_count > peeking.allowed_peeks else "within_alpha_plan",
             "peeking_violation"),
    )
    s_rep_n, s_rep_r = _flag_rate(show_trials, "repeat_error")
    h_rep_n, h_rep_r = _flag_rate(holdout_trials, "repeat_error")
    s_usr_n, s_usr_r = _flag_rate(show_trials, "user_correction")
    h_usr_n, h_usr_r = _flag_rate(holdout_trials, "user_correction")
    sec_diag = SecondaryDiagnostics(s_rep_n, s_rep_r, h_rep_n, h_rep_r, s_usr_n, s_usr_r, h_usr_n, h_usr_r)
    return LessonHoldoutEvaluation(
        lesson_ref=lesson_ref, policy_version=policy_version, deployment_mode=deployment_mode,
        pipeline_has_valid_assignments=pipeline_valid, causal_claim_permitted=False, causal_benefit_supported=False,
        dormant_recommended=False, evidence_label=EvidenceLabel.CORRELATIONAL,
        conclusion=CausalConclusion.PIPELINE_VALID_QUALITY_FAILED, itt=itt, secondary_diagnostics=sec_diag,
        exposure=exposure, quality_checks=checks,
        failed_gate_codes=tuple(c.reason_code for c in checks if not c.passed),
        deduplicated_delivery_rows=dedup_rows_removed,
    ), raw_p, lesson_viols, eff_alpha, dec_ci_lo, dec_ci_hi


def _finalize_lesson_eval(
    item: LessonHoldoutEvaluation, adj_p: float | None, config: QualityGateConfig,
    eff_alpha: float | None = None, dec_ci_lo: float | None = None, dec_ci_hi: float | None = None,
) -> LessonHoldoutEvaluation:
    itt_with_adj = replace(item.itt, adjusted_p_value=adj_p)
    ea = config.alpha if eff_alpha is None else eff_alpha
    d_lo = itt_with_adj.ci_95_low if (eff_alpha is None and dec_ci_lo is None) else dec_ci_lo
    d_hi = itt_with_adj.ci_95_high if (eff_alpha is None and dec_ci_hi is None) else dec_ci_hi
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
        m_lo, m_hi = itt_with_adj.manski_worst_case_low, itt_with_adj.manski_worst_case_high
        if (d_lo is not None and m_lo is not None and adj_p is not None
                and d_lo > config.benefit_margin and m_lo > config.benefit_margin and adj_p <= ea):
            benefit_ok, conclusion = True, CausalConclusion.CAUSAL_BENEFIT_SUPPORTED
        elif (d_hi is not None and m_hi is not None and adj_p is not None
              and d_hi < -config.harm_margin and m_hi < -config.harm_margin and adj_p <= ea):
            dormant_ok, conclusion = True, CausalConclusion.CAUSAL_HARM_DORMANT_RECOMMENDED
        else:
            conclusion = CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    return replace(item, causal_claim_permitted=causal_ok, causal_benefit_supported=benefit_ok,
                   dormant_recommended=dormant_ok, evidence_label=label, conclusion=conclusion, itt=itt_with_adj)


def evaluate_holdout_batch(
    observations: Sequence[HoldoutTrialObservation], *, deployment_mode: DeploymentMode = DeploymentMode.SINGLE_USER,
    gate_config: QualityGateConfig | None = None, peeking: PeekingContext | None = None,
) -> HoldoutBatchEvaluation:
    """Evaluate trial observations across lessons with BH multiplicity control and strict causal gates."""
    if type(deployment_mode) is not DeploymentMode:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid deployment_mode")
    if (not isinstance(observations, Sequence)
            or isinstance(observations, (str, bytes, bytearray, memoryview))
            or not all(isinstance(o, HoldoutTrialObservation) for o in observations)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid observation sequence")
    if gate_config is not None and not isinstance(gate_config, QualityGateConfig):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid gate_config")
    if peeking is not None and not isinstance(peeking, PeekingContext):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid peeking context")
    config = QualityGateConfig() if gate_config is None else gate_config
    peek_ctx = PeekingContext() if peeking is None else peeking
    counts = {"discover": 0, "excluded": 0, "skill": 0, "inactive": 0, "non_focal": 0}
    per_ref_row_viols: dict[LessonRef, list[str]] = {}
    all_row_viols: list[str] = []
    by_lesson_task: dict[LessonRef, dict[str, list[HoldoutTrialObservation]]] = {}
    non_rand_rows: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]] = {}
    inactive_leak_tasks: dict[LessonRef, set[str]] = {}
    mixed_holdout_leak_tasks: dict[LessonRef, set[str]] = {}
    all_holdout_tasks: dict[LessonRef, set[str]] = {}
    all_exposed_tasks: dict[LessonRef, set[str]] = {}
    all_delivered_tasks: dict[LessonRef, set[str]] = {}
    inactive_rows_by_key: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]] = {}
    inconsistent_refs: set[LessonRef] = set()
    classified: list[tuple[HoldoutTrialObservation, str]] = []
    task_modes: dict[str, set[HoldoutPolicyMode]] = {}
    task_mode_refs: dict[str, set[LessonRef]] = {}
    task_policy_sigs: dict[str, set[tuple[object, ...]]] = {}
    task_policy_refs: dict[str, set[LessonRef]] = {}
    opt1_denom_refs: dict[str, set[LessonRef]] = {}
    opt1_held_refs: dict[str, set[LessonRef]] = {}
    for obs in observations:
        if not obs.consistent_with_prior_task_delivery:
            inconsistent_refs.add(obs.lesson_ref)
        if obs.arm is HoldoutArm.HOLDOUT:
            all_holdout_tasks.setdefault(obs.lesson_ref, set()).add(obs.task_id)
        bucket, row_viols = classify_observation(obs)
        life = obs.lifecycle_state
        is_inact = bucket == "inactive" or (life is not None and life.value != "active")
        if not is_inact and obs.prepare_task_mode is PrepareTaskMode.WORK:
            task_modes.setdefault(obs.task_id, set()).add(obs.policy_mode)
            task_policy_sigs.setdefault(obs.task_id, set()).add(
                (obs.policy_mode, obs.policy_version, obs.seed, obs.focal_strategy))
            if obs.in_denominator or obs.arm in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT):
                task_mode_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
                task_policy_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
            if obs.policy_mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK and obs.in_denominator:
                opt1_denom_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
            if obs.policy_mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK and obs.arm is HoldoutArm.HOLDOUT:
                opt1_held_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
        if not is_inact and (obs.delivered or obs.exposure_evidence is not ExposureEvidence.UNKNOWN):
            all_exposed_tasks.setdefault(obs.lesson_ref, set()).add(obs.task_id)
            if obs.delivered:
                all_delivered_tasks.setdefault(obs.lesson_ref, set()).add(obs.task_id)
        all_row_viols.extend(row_viols)
        if row_viols:
            per_ref_row_viols.setdefault(obs.lesson_ref, []).extend(row_viols)
        classified.append((obs, bucket))
        if bucket == "randomized":
            by_lesson_task.setdefault(obs.lesson_ref, {}).setdefault(obs.task_id, []).append(obs)
        else:
            counts[bucket] += 1
            if is_inact and (obs.exposure_evidence is not ExposureEvidence.UNKNOWN or obs.delivered):
                inactive_leak_tasks.setdefault(obs.lesson_ref, set()).add(obs.task_id)
            if bucket == "inactive":
                inactive_rows_by_key.setdefault((obs.lesson_ref, obs.task_id), []).append(obs)
            elif bucket != "discover":
                non_rand_rows.setdefault((obs.lesson_ref, obs.task_id), []).append(obs)
    c_inconsistent, lesson_extra_viols, c_viols = audit_batch_delivery_consistency(classified)
    inconsistent_refs |= c_inconsistent | audit_inactive_chronology(inactive_rows_by_key, by_lesson_task, non_rand_rows)
    all_batch_violations: set[str] = set(all_row_viols) | set(c_viols)
    for tid, modes in task_modes.items():
        if len(modes) > 1:
            all_batch_violations.add("mixed_task_policy_modes")
            for ref in task_mode_refs.get(tid, ()):
                lesson_extra_viols.setdefault(ref, []).append("mixed_task_policy_modes")
    for tid, sigs in task_policy_sigs.items():
        if len(sigs) > 1:
            all_batch_violations.add("inconsistent_task_assignment")
            for ref in task_policy_refs.get(tid, ()):
                lesson_extra_viols.setdefault(ref, []).append("inconsistent_task_assignment")
    for tid in set(opt1_denom_refs) | set(opt1_held_refs):
        union_refs = opt1_denom_refs.get(tid, set()) | opt1_held_refs.get(tid, set())
        if len(union_refs) > 1:
            all_batch_violations.add("option_i_multiple_lessons_in_task")
            for ref in union_refs:
                lesson_extra_viols.setdefault(ref, []).append("option_i_multiple_lessons_in_task")
    for lref, h_tasks in all_holdout_tasks.items():
        if leaked := (h_tasks & all_exposed_tasks.get(lref, set())):
            mixed_holdout_leak_tasks.setdefault(lref, set()).update(leaked)
            if h_tasks & all_delivered_tasks.get(lref, set()):
                lesson_extra_viols.setdefault(lref, []).append("holdout_item_delivered")
                all_batch_violations.add("holdout_item_delivered")
    evaluated_refs = sorted(
        set(by_lesson_task) | set(inactive_leak_tasks) | set(mixed_holdout_leak_tasks)
        | inconsistent_refs | set(lesson_extra_viols), key=lambda r: r.sort_key())
    for lref in evaluated_refs:
        if any((lref, tid) in non_rand_rows for tid in by_lesson_task.get(lref, {})) or lref in inconsistent_refs:
            lesson_extra_viols.setdefault(lref, []).append("inconsistent_task_assignment")
            all_batch_violations.add("inconsistent_task_assignment")
        if lref in inactive_leak_tasks:
            lesson_extra_viols.setdefault(lref, []).append("inactive_lesson_exposure_recorded")
            all_batch_violations.add("inactive_lesson_exposure_recorded")
    prelims: list[tuple[LessonHoldoutEvaluation, float, float | None, float | None]] = []
    raw_p_indices, raw_p_values = list[int](), list[float]()
    for lesson_ref in evaluated_refs:
        task_map, merged_trials, dedup_removed = by_lesson_task.get(lesson_ref, {}), [], 0
        task_violations = [*per_ref_row_viols.get(lesson_ref, ()), *lesson_extra_viols.get(lesson_ref, ())]
        for task_id in sorted(task_map):
            dedup_removed += max(0, len(task_map[task_id]) - 1)
            merged, row_viols = normalize_task_trial(task_map[task_id])
            merged_trials.append(merged)
            task_violations.extend(row_viols)
            all_batch_violations.update(row_viols)
        prelim, raw_p, lesson_viols, eff_alpha, dec_ci_lo, dec_ci_hi = _evaluate_lesson_preliminary(
            lesson_ref=lesson_ref, trials=merged_trials, dedup_rows_removed=dedup_removed,
            task_violations=task_violations, deployment_mode=deployment_mode, gate_config=config, peeking=peek_ctx,
            extra_leak_tasks=frozenset(inactive_leak_tasks.get(lesson_ref, ())),
            holdout_leak_tasks=frozenset(mixed_holdout_leak_tasks.get(lesson_ref, ())),
            all_holdout_tasks=frozenset(all_holdout_tasks.get(lesson_ref, ())))
        all_batch_violations.update(lesson_viols)
        if raw_p is not None and prelim.pipeline_has_valid_assignments:
            raw_p_indices.append(len(prelims))
            raw_p_values.append(raw_p)
        prelims.append((prelim, eff_alpha, dec_ci_lo, dec_ci_hi))
    adj_map = {idx: p for idx, p in zip(raw_p_indices, benjamini_hochberg(raw_p_values), strict=True)}
    final_evals = tuple(
        _finalize_lesson_eval(item, adj_map.get(idx), config, eff_a, d_lo, d_hi)
        for idx, (item, eff_a, d_lo, d_hi) in enumerate(prelims)
    )
    return HoldoutBatchEvaluation(
        deployment_mode=deployment_mode, num_hypotheses_tested=len(raw_p_values), evaluations=final_evals,
        excluded_discover_count=counts["discover"], excluded_safety_pref_handoff_count=counts["excluded"],
        excluded_skill_count=counts["skill"], excluded_inactive_count=counts["inactive"],
        excluded_non_focal_count=counts["non_focal"], pipeline_violations=tuple(sorted(all_batch_violations)),
    )
