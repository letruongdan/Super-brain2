"""Observation classification and order-independent multi-delivery normalization for SP6 holdout."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace

from superbrain.domain.measurement.holdout.models import (
    CandidateKind,
    ExposureEvidence,
    HoldoutArm,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    LessonRef,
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
    ordered = sorted(
        rows,
        key=lambda r: (
            r.delivery_id, -1 if r.delivery_sequence is None else r.delivery_sequence,
            r.assignment_probability, r.selection_probability,
            r.exposure_evidence.value, r.observation_completeness.value, r.outcome.value,
            r.carryover_detected, -1 if r.repeat_error is None else int(r.repeat_error),
            -1 if r.user_correction is None else int(r.user_correction),
        ),
    )
    violations: list[str] = []
    if (len({r.arm for r in ordered}) != 1 or len({r.policy_version for r in ordered}) != 1
            or len({r.policy_mode for r in ordered}) != 1 or len({r.seed for r in ordered}) != 1):
        violations.append("inconsistent_task_assignment")
    aps = [r.assignment_probability for r in ordered]
    sps = [r.selection_probability for r in ordered]
    if any(not math.isfinite(sp) or not (0.0 < sp <= 1.0) for sp in sps):
        violations.append("invalid_selection_probability")
    if (any(r.arm in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT) and (
            not math.isfinite(r.assignment_probability)
            or not (0.0 < r.assignment_probability < 1.0)
            or not (0.0 < (1.0 - r.assignment_probability) < 1.0)) for r in ordered)
            or (max(aps) - min(aps) > 1e-12)):
        violations.append("heterogeneous_or_invalid_propensity")
    if max(sps) - min(sps) > 1e-12:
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
        if obs.candidate_kind is not CandidateKind.HANDOFF and (
            obs.delivered or obs.exposure_evidence is not ExposureEvidence.UNKNOWN
        ):
            viols.append("discover_non_handoff_delivered")
        elif (obs.candidate_kind is CandidateKind.HANDOFF and not obs.delivered
              and obs.exposure_evidence is not ExposureEvidence.UNKNOWN):
            viols.append("discover_undelivered_exposure")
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


def audit_batch_delivery_consistency(
    classified: Sequence[tuple[HoldoutTrialObservation, str]],
) -> tuple[set[LessonRef], dict[LessonRef, list[str]], list[str]]:
    """Verify delivery envelope uniqueness, global task outcome consistency, and work-bucket compatibility."""
    deliv_envelopes: dict[str, set[tuple[str, int, str, HoldoutPolicyMode, PrepareTaskMode]]] = {}
    deliv_refs: dict[str, set[LessonRef]] = {}
    deliv_buckets: dict[tuple[LessonRef, str], set[str]] = {}
    deliv_holdout: set[tuple[LessonRef, str]] = set()
    deliv_delivered: set[tuple[LessonRef, str]] = set()
    non_rand_by_deliv: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]] = {}
    task_work_buckets: dict[tuple[LessonRef, str], set[str]] = {}
    task_complete_outcomes: dict[str, set[TaskOutcomeValue]] = {}
    task_complete_refs: dict[str, set[LessonRef]] = {}
    inconsistent_refs: set[LessonRef] = set()
    lesson_extra_viols: dict[LessonRef, list[str]] = {}
    batch_viols: list[str] = []

    for obs, bucket in classified:
        dkey = (obs.lesson_ref, obs.delivery_id)
        deliv_envelopes.setdefault(obs.delivery_id, set()).add(
            (obs.task_id, obs.seed, obs.policy_version, obs.policy_mode, obs.prepare_task_mode)
        )
        deliv_refs.setdefault(obs.delivery_id, set()).add(obs.lesson_ref)
        deliv_buckets.setdefault(dkey, set()).add(bucket)
        if obs.arm is HoldoutArm.HOLDOUT:
            deliv_holdout.add(dkey)
        if obs.delivered:
            deliv_delivered.add(dkey)
        if bucket != "randomized":
            non_rand_by_deliv.setdefault(dkey, []).append(obs)
        if bucket in ("non_focal", "excluded", "skill"):
            task_work_buckets.setdefault((obs.lesson_ref, obs.task_id), set()).add(bucket)
        if (obs.prepare_task_mode is PrepareTaskMode.WORK
                and obs.observation_completeness is ObservationCompleteness.COMPLETE):
            task_complete_outcomes.setdefault(obs.task_id, set()).add(obs.outcome)
            task_complete_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)

    for did, envs in deliv_envelopes.items():
        if len(envs) > 1:
            batch_viols.append("inconsistent_task_assignment")
            for lref in deliv_refs[did]:
                inconsistent_refs.add(lref)
                if (lref, did) in deliv_holdout and (lref, did) in deliv_delivered:
                    lesson_extra_viols.setdefault(lref, []).append("holdout_item_delivered")
                    batch_viols.append("holdout_item_delivered")

    for tid, outs in task_complete_outcomes.items():
        if len(outs) > 1:
            batch_viols.append("conflicting_task_outcomes")
            for lref in task_complete_refs[tid]:
                lesson_extra_viols.setdefault(lref, []).append("conflicting_task_outcomes")

    for (lref, did), bset in deliv_buckets.items():
        if len(bset) > 1:
            inconsistent_refs.add(lref)
            if (lref, did) in deliv_holdout and (lref, did) in deliv_delivered:
                lesson_extra_viols.setdefault(lref, []).append("holdout_item_delivered")
                batch_viols.append("holdout_item_delivered")

    for (lref, _did), rows in non_rand_by_deliv.items():
        if len(rows) > 1:
            if (len({r.arm for r in rows}) > 1 or len({r.delivered for r in rows}) > 1
                    or len({r.policy_version for r in rows}) > 1
                    or len({r.policy_mode for r in rows}) > 1 or len({r.seed for r in rows}) > 1):
                inconsistent_refs.add(lref)
            aps = [r.assignment_probability for r in rows]
            sps = [r.selection_probability for r in rows]
            if (max(aps) - min(aps) > 1e-12) or (max(sps) - min(sps) > 1e-12):
                lesson_extra_viols.setdefault(lref, []).append("inconsistent_task_propensity")
                batch_viols.append("inconsistent_task_propensity")

    for (lref, _tid), wset in task_work_buckets.items():
        if len(wset) > 1:
            inconsistent_refs.add(lref)

    return inconsistent_refs, lesson_extra_viols, batch_viols


def format_probability_or_rate(val: float, *, decimals: int = 4) -> str:
    """Format diagnostic probabilities and rates without collapsing tiny positive or near-1 values."""
    if val == 0.0:
        return f"{0.0:.{decimals}f}"
    if val == 1.0:
        return f"{1.0:.{decimals}f}"
    thr = 10.0 ** (-decimals)
    if 0.0 < val < thr:
        return f"{val:.6g}"
    if 1.0 - val < thr:
        return f"{val:.12g}"
    return f"{val:.{decimals}f}"
