"""Observation classification and order-independent multi-delivery normalization for SP6 holdout."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from superbrain.domain.measurement.holdout.models import (
    CandidateKind,
    ExposureEvidence,
    HoldoutArm,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    ObservationCompleteness,
    PrepareTaskMode,
    TaskOutcomeValue,
)

_COMPLETENESS_RANK = {
    ObservationCompleteness.COMPLETE: 3,
    ObservationCompleteness.PARTIAL: 2,
    ObservationCompleteness.PENDING: 1,
    ObservationCompleteness.MISSING: 0,
}


def best_exposure(levels: Sequence[ExposureEvidence]) -> ExposureEvidence:
    if ExposureEvidence.READ_ACK in levels:
        return ExposureEvidence.READ_ACK
    return ExposureEvidence.SERVED_ONLY if ExposureEvidence.SERVED_ONLY in levels else ExposureEvidence.UNKNOWN


def _merge_opt_bool(values: Sequence[bool | None]) -> tuple[bool | None, bool]:
    present = {v for v in values if v is not None}
    return (None, True) if len(present) > 1 else ((next(iter(present)) if present else None), False)


def normalize_task_trial(rows: Sequence[HoldoutTrialObservation]) -> tuple[HoldoutTrialObservation, list[str]]:
    """Merge multiple Deliveries for the same ``(task_id, lesson_ref)`` order-independently."""
    ordered = sorted(rows, key=lambda r: r.delivery_id)
    violations: list[str] = []
    if (len({r.arm for r in ordered}) != 1 or len({r.policy_version for r in ordered}) != 1
            or len({r.policy_mode for r in ordered}) != 1 or len({r.seed for r in ordered}) != 1):
        violations.append("inconsistent_task_assignment")
    aps = [r.assignment_probability for r in ordered]
    sps = [r.selection_probability for r in ordered]
    if (max(aps) - min(aps) > 1e-12) or (max(sps) - min(sps) > 1e-12):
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
        violations.append("conflicting_secondary_diagnostics")
    if not within_window:
        repeat_err, user_corr = None, None
    return replace(
        ordered[0], exposure_evidence=best_exposure([r.exposure_evidence for r in ordered]),
        observation_completeness=comp, outcome=outcome, repeat_error=repeat_err, user_correction=user_corr,
        within_outcome_window=within_window, carryover_detected=any(r.carryover_detected for r in ordered),
        in_denominator=True, is_excluded=False, prepare_task_mode=PrepareTaskMode.WORK,
        candidate_kind=CandidateKind.LESSON,
    ), violations


def classify_observation(obs: HoldoutTrialObservation) -> tuple[str, list[str]]:
    """Classify a single observation and emit fail-closed assignment integrity violation codes."""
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
    if obs.arm is HoldoutArm.INELIGIBLE_INACTIVE:
        if obs.delivered:
            viols.append("inactive_lesson_delivered")
        if obs.in_denominator:
            viols.append("inactive_lesson_in_denominator")
        if obs.exposure_evidence is not ExposureEvidence.UNKNOWN:
            viols.append("inactive_lesson_exposure_recorded")
        return "inactive", viols
    if obs.is_excluded or obs.candidate_kind is CandidateKind.HANDOFF or obs.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW:
        if not obs.is_excluded and obs.candidate_kind is not CandidateKind.HANDOFF:
            viols.append("unexcluded_item_in_excluded_arm")
            if obs.candidate_kind is CandidateKind.SKILL:
                viols.append("skill_in_excluded_arm")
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
        elif obs.arm is not HoldoutArm.NOT_ELIGIBLE_SKILL:
            viols.append("skill_wrong_arm")
        return "skill", viols
    if not obs.in_denominator:
        if obs.arm is HoldoutArm.HOLDOUT:
            viols.append("holdout_excluded_from_denominator")
        elif obs.arm is HoldoutArm.SHOW:
            if not obs.delivered:
                viols.append("show_item_not_delivered")
            if obs.policy_mode is HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON:
                viols.append("option_ii_eligible_excluded_from_denominator")
        else:
            viols.append("unexpected_arm_outside_denominator")
        return "non_focal", viols
    return "randomized", viols
