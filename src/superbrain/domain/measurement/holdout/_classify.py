"""Observation classification and order-independent multi-delivery normalization for SP6 holdout."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import is_strict_int
from superbrain.domain.measurement.holdout._validate import (
    require_bool,
    require_finite_float,
)
from superbrain.domain.measurement.holdout.models import (
    CandidateKind,
    ExposureEvidence,
    FocalSelectionStrategy,
    HoldoutArm,
    HoldoutPolicyMode,
    HoldoutTrialObservation,
    LessonLifecycleState,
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
            r.arm.value, r.delivered, r.policy_version, r.policy_mode.value, r.seed,
            r.assignment_probability, r.selection_probability,
            r.exposure_evidence.value, r.observation_completeness.value, r.outcome.value,
            r.carryover_detected, -1 if r.repeat_error is None else int(r.repeat_error),
            -1 if r.user_correction is None else int(r.user_correction),
            "" if r.lifecycle_state is None else r.lifecycle_state.value,
            "" if r.focal_strategy is None else r.focal_strategy.value,
            r.consistent_with_prior_task_delivery,
        ),
    )
    violations: list[str] = []
    if (len({r.arm for r in ordered}) != 1 or len({r.policy_version for r in ordered}) != 1
            or len({r.policy_mode for r in ordered}) != 1 or len({r.seed for r in ordered}) != 1
            or len({r.focal_strategy for r in ordered}) != 1):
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
    in_win_rows = [r for r in ordered if r.within_outcome_window]
    within_window = bool(in_win_rows)
    complete_rows = [r for r in in_win_rows if r.observation_completeness is ObservationCompleteness.COMPLETE]
    complete_outcomes = {r.outcome for r in complete_rows}
    if len(complete_outcomes) > 1:
        violations.append("conflicting_task_outcomes")
        comp, outcome = ObservationCompleteness.MISSING, TaskOutcomeValue.UNKNOWN
    elif not in_win_rows:
        comp, outcome = ObservationCompleteness.MISSING, TaskOutcomeValue.UNKNOWN
    elif complete_rows:
        comp, outcome = ObservationCompleteness.COMPLETE, complete_rows[0].outcome
    else:
        comp = max((r.observation_completeness for r in in_win_rows), key=lambda c: _COMPLETENESS_RANK[c])
        outcome = TaskOutcomeValue.UNKNOWN
    repeat_err, rep_conflict = _merge_opt_bool([r.repeat_error for r in in_win_rows])
    user_corr, usr_conflict = _merge_opt_bool([r.user_correction for r in in_win_rows])
    if rep_conflict or usr_conflict:
        violations.append("conflicting_secondary_diagnostics")
    if not within_window:
        repeat_err, user_corr = None, None
    merged_delivered = (any(r.delivered for r in ordered) if ordered[0].arm is HoldoutArm.HOLDOUT
                        else ordered[0].delivered)
    return replace(
        ordered[0], delivered=merged_delivered, exposure_evidence=best_exposure([r.exposure_evidence for r in ordered]),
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
        elif (obs.candidate_kind is CandidateKind.HANDOFF and obs.delivered
              and obs.lifecycle_state is not LessonLifecycleState.ACTIVE):
            viols.append("discover_unverified_or_inactive_handoff")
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
        if obs.lifecycle_state is not None and obs.lifecycle_state is not LessonLifecycleState.ACTIVE:
            if obs.delivered:
                viols.append("inactive_lesson_delivered")
            if obs.exposure_evidence is not ExposureEvidence.UNKNOWN:
                viols.append("inactive_lesson_exposure_recorded")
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
        if obs.lifecycle_state is not None and obs.lifecycle_state is not LessonLifecycleState.ACTIVE:
            if obs.delivered:
                viols.append("inactive_lesson_delivered")
            if obs.exposure_evidence is not ExposureEvidence.UNKNOWN:
                viols.append("inactive_lesson_exposure_recorded")
        return "skill", viols
    if (obs.arm in (HoldoutArm.SHOW, HoldoutArm.HOLDOUT) and obs.lifecycle_state is not None
            and obs.lifecycle_state is not LessonLifecycleState.ACTIVE):
        viols.append("inactive_lesson_in_randomized_arm")
        if obs.arm is HoldoutArm.HOLDOUT and not obs.in_denominator:
            viols.append("holdout_excluded_from_denominator")
        return "inactive", viols
    if not obs.in_denominator:
        if obs.arm is HoldoutArm.HOLDOUT:
            viols.append("holdout_excluded_from_denominator")
        elif obs.arm is HoldoutArm.SHOW:
            if not obs.delivered:
                viols.append("show_item_not_delivered")
            if obs.assignment_probability != 1.0:
                viols.append("invalid_propensity_probability")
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
    deliv_envelopes: dict[
        str, set[tuple[str, int, str, HoldoutPolicyMode, PrepareTaskMode, int | None, FocalSelectionStrategy | None]]
    ] = {}
    deliv_refs: dict[str, set[LessonRef]] = {}
    deliv_buckets: dict[tuple[LessonRef, str], set[str]] = {}
    deliv_holdout: set[tuple[LessonRef, str]] = set()
    deliv_delivered: set[tuple[LessonRef, str]] = set()
    non_rand_by_deliv: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]] = {}
    task_work_buckets: dict[tuple[LessonRef, str], set[str]] = {}
    task_all_work_refs: dict[str, set[LessonRef]] = {}
    task_complete_outcomes: dict[str, set[TaskOutcomeValue]] = {}
    task_seq_delivs: dict[tuple[str, int], set[str]] = {}
    inconsistent_refs: set[LessonRef] = set()
    lesson_extra_viols: dict[LessonRef, list[str]] = {}
    batch_viols: list[str] = []

    for obs, bucket in classified:
        dkey = (obs.lesson_ref, obs.delivery_id)
        deliv_envelopes.setdefault(obs.delivery_id, set()).add((
            obs.task_id, obs.seed, obs.policy_version, obs.policy_mode, obs.prepare_task_mode,
            obs.delivery_sequence, obs.focal_strategy,
        ))
        deliv_refs.setdefault(obs.delivery_id, set()).add(obs.lesson_ref)
        if obs.delivery_sequence is not None:
            task_seq_delivs.setdefault((obs.task_id, obs.delivery_sequence), set()).add(obs.delivery_id)
        deliv_buckets.setdefault(dkey, set()).add(bucket)
        if obs.arm is HoldoutArm.HOLDOUT:
            deliv_holdout.add(dkey)
        if obs.delivered:
            deliv_delivered.add(dkey)
        if bucket != "randomized":
            non_rand_by_deliv.setdefault(dkey, []).append(obs)
        if bucket in ("non_focal", "excluded", "skill"):
            task_work_buckets.setdefault((obs.lesson_ref, obs.task_id), set()).add(bucket)
        if obs.prepare_task_mode is PrepareTaskMode.WORK:
            task_all_work_refs.setdefault(obs.task_id, set()).add(obs.lesson_ref)
            if (obs.within_outcome_window
                    and obs.observation_completeness is ObservationCompleteness.COMPLETE):
                task_complete_outcomes.setdefault(obs.task_id, set()).add(obs.outcome)

    for did, envs in deliv_envelopes.items():
        if len(envs) > 1:
            batch_viols.append("inconsistent_task_assignment")
            for lref in deliv_refs[did]:
                inconsistent_refs.add(lref)
                if (lref, did) in deliv_holdout and (lref, did) in deliv_delivered:
                    lesson_extra_viols.setdefault(lref, []).append("holdout_item_delivered")
                    batch_viols.append("holdout_item_delivered")

    for (_tid, _seq), dids in task_seq_delivs.items():
        if len(dids) > 1:
            batch_viols.append("inconsistent_task_assignment")
            for did in dids:
                inconsistent_refs.update(deliv_refs[did])

    for tid, outs in task_complete_outcomes.items():
        if len(outs) > 1:
            batch_viols.append("conflicting_task_outcomes")
            for lref in task_all_work_refs[tid]:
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


def audit_inactive_chronology(
    inactive_rows_by_key: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]],
    by_lesson_task: dict[LessonRef, dict[str, list[HoldoutTrialObservation]]],
    non_rand_rows: dict[tuple[LessonRef, str], list[HoldoutTrialObservation]],
) -> set[LessonRef]:
    """Return refs where randomized or non-randomized WORK rows lack strict precedence before INELIGIBLE_INACTIVE."""
    bad: set[LessonRef] = set()
    for (lref, tid), inact_rows in inactive_rows_by_key.items():
        work_rows = [*by_lesson_task.get(lref, {}).get(tid, ()), *non_rand_rows.get((lref, tid), ())]
        if not work_rows:
            continue
        if (any(r.delivery_sequence is None for r in (*work_rows, *inact_rows))
                or max(r.delivery_sequence for r in work_rows if r.delivery_sequence is not None)
                >= min(i.delivery_sequence for i in inact_rows if i.delivery_sequence is not None)):
            bad.add(lref)
    return bad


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
        s = f"{val:.12g}"
        return f"{val:.17g}" if (s == "1" or float(s) == 1.0) else s
    return f"{val:.{decimals}f}"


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


def _flag_rate(trials: Sequence[HoldoutTrialObservation], attr: str) -> tuple[int, float | None]:
    vals = [getattr(t, attr) for t in trials if getattr(t, attr) is not None]
    return (len(vals), sum(int(bool(v)) for v in vals) / float(len(vals))) if vals else (0, None)


_OBS_ALLOWED_KEYS = frozenset({
    "task_id", "delivery_id", "seed", "policy_version", "policy_mode", "lesson_ref", "arm", "delivered",
    "selection_probability", "assignment_probability", "exposure_evidence", "observation_completeness", "outcome",
    "repeat_error", "user_correction", "within_outcome_window", "carryover_detected", "in_denominator",
    "is_excluded", "prepare_task_mode", "candidate_kind", "consistent_with_prior_task_delivery",
    "delivery_sequence", "lifecycle_state", "focal_strategy",
})


def parse_holdout_observation(raw: object, *, allow_legacy_omitted: bool = True) -> HoldoutTrialObservation:
    """Strictly parse a JSON observation mapping without silent bool/null/missing coercions."""
    require_bool(allow_legacy_omitted, label="allow_legacy_omitted")
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "observation must be an object")
    if any(type(k) is not str for k in raw):
        raise BrainError(ErrorCode.INVALID_INPUT, "unexpected observation fields: non-str key rejected")
    if unknown := (set(raw) - _OBS_ALLOWED_KEYS):
        raise BrainError(ErrorCode.INVALID_INPUT, f"unexpected observation fields: {sorted(unknown)}")
    def _str(k: str) -> str:
        val = raw.get(k)
        if not isinstance(val, str):
            raise BrainError(ErrorCode.INVALID_INPUT, f"{k} must be str")
        return val
    def _enum(k: str, cls: type) -> object:
        try:
            return cls(_str(k))
        except ValueError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {k}") from exc
    if "lifecycle_state" in raw:
        if raw["lifecycle_state"] is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "explicit null lifecycle_state rejected; omit for legacy rows")
        life: LessonLifecycleState | None = _enum("lifecycle_state", LessonLifecycleState)  # type: ignore[assignment]
    else:
        if not allow_legacy_omitted:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing lifecycle_state")
        life = None
    p_mode: HoldoutPolicyMode = _enum("policy_mode", HoldoutPolicyMode)  # type: ignore[assignment]
    prep_mode: PrepareTaskMode = _enum("prepare_task_mode", PrepareTaskMode)  # type: ignore[assignment]
    if "focal_strategy" in raw:
        if raw["focal_strategy"] is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "explicit null focal_strategy rejected")
        f_strat: FocalSelectionStrategy | None = _enum("focal_strategy", FocalSelectionStrategy)  # type: ignore[assignment]
    else:
        if (not allow_legacy_omitted and p_mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK
                and prep_mode is PrepareTaskMode.WORK):
            raise BrainError(ErrorCode.INVALID_INPUT, "missing focal_strategy for Option (i) work observation")
        f_strat = None
    if "consistent_with_prior_task_delivery" in raw:
        consistent = require_bool(
            raw["consistent_with_prior_task_delivery"], label="consistent_with_prior_task_delivery")
    else:
        if not allow_legacy_omitted:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing consistent_with_prior_task_delivery")
        consistent = True
    seed = raw.get("seed")
    if not is_strict_int(seed) or not isinstance(seed, int):
        raise BrainError(ErrorCode.INVALID_INPUT, "seed must be strict int")
    seq = raw.get("delivery_sequence")
    if "delivery_sequence" in raw and seq is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "explicit null delivery_sequence rejected")
    if not allow_legacy_omitted and "delivery_sequence" not in raw:
        raise BrainError(ErrorCode.INVALID_INPUT, "missing delivery_sequence")
    if seq is not None and (not is_strict_int(seq) or not isinstance(seq, int)):
        raise BrainError(ErrorCode.INVALID_INPUT, "delivery_sequence must be strict int")
    lref_raw = raw.get("lesson_ref")
    if not isinstance(lref_raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "lesson_ref must be an object")
    opt_b: dict[str, bool | None] = {}
    for bk in ("repeat_error", "user_correction"):
        bv = raw.get(bk)
        opt_b[bk] = None if bv is None else require_bool(bv, label=bk)
    return HoldoutTrialObservation(
        task_id=_str("task_id"), delivery_id=_str("delivery_id"), seed=seed, policy_version=_str("policy_version"),
        policy_mode=p_mode,
        lesson_ref=LessonRef.from_dict(dict(lref_raw)),
        arm=_enum("arm", HoldoutArm), delivered=require_bool(raw.get("delivered"), label="delivered"),  # type: ignore[arg-type]
        selection_probability=require_finite_float(raw.get("selection_probability"), label="selection_probability"),
        assignment_probability=require_finite_float(raw.get("assignment_probability"), label="assignment_probability"),
        exposure_evidence=_enum("exposure_evidence", ExposureEvidence),  # type: ignore[arg-type]
        observation_completeness=_enum("observation_completeness", ObservationCompleteness),  # type: ignore[arg-type]
        outcome=_enum("outcome", TaskOutcomeValue), repeat_error=opt_b["repeat_error"],  # type: ignore[arg-type]
        user_correction=opt_b["user_correction"],
        within_outcome_window=require_bool(raw.get("within_outcome_window"), label="within_outcome_window"),
        carryover_detected=require_bool(raw.get("carryover_detected"), label="carryover_detected"),
        in_denominator=require_bool(raw.get("in_denominator"), label="in_denominator"),
        is_excluded=require_bool(raw.get("is_excluded"), label="is_excluded"),
        prepare_task_mode=prep_mode,
        candidate_kind=_enum("candidate_kind", CandidateKind),  # type: ignore[arg-type]
        consistent_with_prior_task_delivery=consistent, delivery_sequence=seq, lifecycle_state=life,
        focal_strategy=f_strat,
    )
