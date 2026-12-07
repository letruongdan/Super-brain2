"""Dedicated Round-33 regression & witness tests for Stream B (B1/B2/B3 P1 & P2 findings)."""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement.holdout import _stats as hs
from superbrain.domain.measurement.holdout import _validate as hv
from superbrain.domain.measurement.holdout._classify import parse_holdout_observation

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_U = math.ldexp(1.0, -1074)


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    deliv: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    is_excl: bool = False, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, seed: int = 7, pv: str = "pv-1",
    seq: int | None = 1, lstate: ho.LessonLifecycleState | None = ho.LessonLifecycleState.ACTIVE,
    fstrat: ho.FocalSelectionStrategy | None = ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, arm, deliv,
        (1.0 if in_denom else 0.0), (0.5 if in_denom else (1.0 if deliv else 0.0)), exp,
        comp, out, within_outcome_window=True, in_denominator=in_denom,
        is_excluded=is_excl, prepare_task_mode=mode, candidate_kind=kind, delivery_sequence=seq,
        consistent_with_prior_task_delivery=True, lifecycle_state=lstate, focal_strategy=fstrat,
    )


def _cohort(
    ref: ho.LessonRef, *, prefix: str, show_n: int, hold_n: int, show_ok: int, hold_ok: int,
    missing_show: int = 0, missing_hold: int = 0, ack_show: int | None = None,
) -> tuple[ho.HoldoutTrialObservation, ...]:
    rows: list[ho.HoldoutTrialObservation] = []
    ack_limit = show_n if ack_show is None else ack_show
    for i in range(show_n):
        is_miss = i < missing_show
        comp = ho.ObservationCompleteness.MISSING if is_miss else ho.ObservationCompleteness.COMPLETE
        out = ho.TaskOutcomeValue.UNKNOWN if is_miss else (
            ho.TaskOutcomeValue.SUCCESS if i < show_ok else ho.TaskOutcomeValue.FAILURE)
        exp_e = ho.ExposureEvidence.READ_ACK if i < ack_limit else ho.ExposureEvidence.SERVED_ONLY
        rows.append(_hobs(f"{prefix}-s-{i}", f"{prefix}-ds-{i}", ref, arm=ho.HoldoutArm.SHOW,
                          deliv=True, exp=exp_e, comp=comp, out=out, seq=i + 1))
    for i in range(hold_n):
        is_miss = i < missing_hold
        comp = ho.ObservationCompleteness.MISSING if is_miss else ho.ObservationCompleteness.COMPLETE
        out = ho.TaskOutcomeValue.UNKNOWN if is_miss else (
            ho.TaskOutcomeValue.SUCCESS if i < hold_ok else ho.TaskOutcomeValue.FAILURE)
        rows.append(_hobs(f"{prefix}-h-{i}", f"{prefix}-dh-{i}", ref, arm=ho.HoldoutArm.HOLDOUT,
                          deliv=False, exp=ho.ExposureEvidence.UNKNOWN, comp=comp, out=out, seq=i + 1))
    return tuple(rows)


def _peeking_q(ev: h_app.LessonHoldoutReportDto) -> h_app.QualityCheckDto:
    return next(q for q in ev.quality_checks if q.name == "peeking_discipline")


def test_r33_b_alpha_ledger_and_override_preservation() -> None:
    """B1/B2/B3 P1-1 & P1-2: cross-look AlphaSpendingLedger, replay, threshold labels, and override alpha."""
    ref_b = ho.LessonRef("les-ben", 0, 1, _D1)
    ref_h = ho.LessonRef("les-hrm", 0, 1, _D2)
    ben_rows = _cohort(ref_b, prefix="lb", show_n=40, hold_n=40, show_ok=36, hold_ok=4)
    hrm_rows = _cohort(ref_h, prefix="lh", show_n=40, hold_n=40, show_ok=4, hold_ok=36)
    sched = (0.01, 0.04)

    for rows, attr_ok in ((ben_rows, "causal_benefit_supported"), (hrm_rows, "dormant_recommended")):
        ledger = ho.AlphaSpendingLedger()
        sid = f"study-{attr_ok}"
        h_app.build_holdout_report(
            rows[:-10], deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(1, 2, 40, False, True, 0.01, sched), alpha_ledger=ledger, study_id=sid,
        )
        r2 = h_app.build_holdout_report(
            rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(2, 2, 40, False, True, 0.04, sched), alpha_ledger=ledger, study_id=sid,
        )
        assert getattr(r2.lessons[0], attr_ok) is True and not r2.lessons[0].failed_gate_codes
        pq = _peeking_q(r2.lessons[0])
        assert pq.threshold == "plan[2]=0.04" and f"plan_digest={ledger.plan_digest_for(sid)}" in pq.observed

        # Same-look exact replay succeeds; same look with different data fails; rewind & plan swap fail.
        r_rep = h_app.build_holdout_report(
            rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(2, 2, 40, False, True, 0.04, sched), alpha_ledger=ledger, study_id=sid,
        )
        assert "ledger=replayed" in _peeking_q(r_rep.lessons[0]).observed and not r_rep.lessons[0].failed_gate_codes
        r_con = h_app.build_holdout_report(
            rows[1:], deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(2, 2, 40, False, True, 0.04, sched), alpha_ledger=ledger, study_id=sid,
        )
        assert "ledger=look_data_conflict" in _peeking_q(r_con.lessons[0]).observed
        assert "peeking_violation" in r_con.lessons[0].failed_gate_codes
        r_rew = h_app.build_holdout_report(
            rows[:-10], deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(1, 2, 40, False, True, 0.01, sched), alpha_ledger=ledger, study_id=sid,
        )
        assert "ledger=look_order_rewind" in _peeking_q(r_rew.lessons[0]).observed
        r_swp = h_app.build_holdout_report(
            rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
            peeking=ho.PeekingContext(2, 2, 40, False, True, 0.04, (0.04, 0.01)), alpha_ledger=ledger, study_id=sid,
        )
        assert "ledger=alpha_plan_drift" in _peeking_q(r_swp.lessons[0]).observed and not getattr(
            r_swp.lessons[0], attr_ok)

    # Legacy-then-plan, append/drop look, and extra-look override preserving valid adjusted alpha.
    led_mix = ho.AlphaSpendingLedger()
    h_app.build_holdout_report(ben_rows[:-5], deployment_mode=ho.DeploymentMode.MULTI_USER,
                               peeking=ho.PeekingContext(1, 1, 40, False, False, None, None),
                               alpha_ledger=led_mix, study_id="st-leg")
    r_add = h_app.build_holdout_report(ben_rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                       peeking=ho.PeekingContext(2, 2, 40, False, True, 0.04, (0.01, 0.04)),
                                       alpha_ledger=led_mix, study_id="st-leg")
    assert "ledger=alpha_plan_drift" in _peeking_q(r_add.lessons[0]).observed

    led_pad = ho.AlphaSpendingLedger()
    h_app.build_holdout_report(ben_rows[:-5], deployment_mode=ho.DeploymentMode.MULTI_USER,
                               peeking=ho.PeekingContext(1, 2, 40, False, True, 0.025, (0.025, 0.025)),
                               alpha_ledger=led_pad, study_id="st-pad")
    r_pad = h_app.build_holdout_report(ben_rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                       peeking=ho.PeekingContext(2, 3, 40, False, True, 0.02, (0.02, 0.02, 0.01)),
                                       alpha_ledger=led_pad, study_id="st-pad")
    assert "ledger=alpha_plan_drift" in _peeking_q(r_pad.lessons[0]).observed

    # Override preserves valid adjusted alpha; invalid schedule / mismatch fails closed even with override.
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 0.02, (0.02, 0.02)), 0.05, allow_uncorrected_peeking=True,
    ) == (False, 0.02)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(3, 2, 50, False, True, 0.02, (0.02, 0.02)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 0.015, (0.02, 0.02)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 1, 50, False, False, None, None), 0.05, allow_uncorrected_peeking=True,
    ) == (False, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 0.03, (0.03, 0.03)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(1, 2, 50, True, True, 0.02, (0.02, 0.02)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(1, 2, 50, False, False, None, (0.04, 0.04)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.peeking_threshold_label(ho.PeekingContext(2, 1, 50, False, False, None, None)) == (
        "alpha_spending_plan_required")
    assert hs.peeking_threshold_label(ho.PeekingContext(1, 1, 50, False, False, None, None)) == "within_alpha_plan"


def test_r33_b_subnormal_logspace_bh_and_ci_p_separation() -> None:
    """B2 P1-2 & P2: log-space subnormal p rejection and isolated CI-only / adj-p-only twins."""
    ref_b = ho.LessonRef("les-sub-b", 0, 1, _D1)
    ref_h = ho.LessonRef("les-sub-h", 0, 1, _D2)
    # 740/740 vs 0/741 gives erfc(sqrt(740.5)) ~= 1.066 * 2**-1074 > 2**-1074 while float rounds to 2**-1074.
    b_rows = _cohort(ref_b, prefix="sb", show_n=740, hold_n=741, show_ok=740, hold_ok=0)
    h_rows = _cohort(ref_h, prefix="sh", show_n=740, hold_n=741, show_ok=0, hold_ok=741)
    z_sub = hs.two_proportion_abs_z(740, 740, 0, 741)
    assert hs.log_two_sided_p_upper(z_sub) > math.log(_U)

    ev_b = ho.evaluate_holdout_batch(b_rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                     gate_config=ho.QualityGateConfig(alpha=_U)).evaluations[0]
    ev_h = ho.evaluate_holdout_batch(h_rows, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                     gate_config=ho.QualityGateConfig(alpha=_U)).evaluations[0]
    assert not ev_b.causal_benefit_supported and ev_b.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    assert not ev_h.dormant_recommended and ev_h.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL

    # K > 1 + p underflowing to 0.0 cleanly passes when log_p <= log(alpha / K).
    b_strong = _cohort(ho.LessonRef("les-k1", 0, 1, _D3), prefix="sk", show_n=800, hold_n=800, show_ok=800, hold_ok=0)
    ev_k2 = ho.evaluate_holdout_batch((*b_strong, *h_rows), deployment_mode=ho.DeploymentMode.MULTI_USER,
                                      gate_config=ho.QualityGateConfig(alpha=_U))
    by_k2 = {e.lesson_ref.lesson_id: e for e in ev_k2.evaluations}
    assert by_k2["les-k1"].causal_benefit_supported is True and by_k2["les-sub-h"].dormant_recommended is False

    # Separate CI-only vs adjusted-p-only suppression for BOTH benefit and harm (Manski + BH pass, CI crosses margin).
    ben_p = _cohort(ref_b, prefix="cib", show_n=40, hold_n=40, show_ok=28, hold_ok=12)
    hrm_p = _cohort(ref_h, prefix="cih", show_n=40, hold_n=40, show_ok=12, hold_ok=28)
    ev_ci_b = ho.evaluate_holdout_batch(
        ben_p, deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(alpha=0.05, benefit_margin=0.25),
    ).evaluations[0]
    ev_p_b = ho.evaluate_holdout_batch(
        ben_p, deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(alpha=0.0001, benefit_margin=0.10),
    ).evaluations[0]
    assert ev_ci_b.itt.adjusted_p_value is not None and ev_ci_b.itt.adjusted_p_value <= 0.05
    assert not ev_ci_b.causal_benefit_supported and not ev_p_b.causal_benefit_supported

    ev_ci_h = ho.evaluate_holdout_batch(hrm_p, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                        gate_config=ho.QualityGateConfig(alpha=0.05, harm_margin=0.25)).evaluations[0]
    ev_p_h = ho.evaluate_holdout_batch(hrm_p, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                       gate_config=ho.QualityGateConfig(alpha=0.0001, harm_margin=0.10)).evaluations[0]
    assert not ev_ci_h.dormant_recommended and not ev_p_h.dormant_recommended
    assert ev_ci_h.itt.manski_worst_case_high is not None
    ev_m_eq = ho.evaluate_holdout_batch(
        hrm_p, deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(alpha=0.05, harm_margin=-ev_ci_h.itt.manski_worst_case_high),
    ).evaluations[0]
    assert not ev_m_eq.dormant_recommended


def test_r33_b_inactive_work_drift_and_option_oracles() -> None:
    """B2 P1-3 & P2: inactive WORK drift on own/other cohort, independent option oracle, and multi-epoch exposure."""
    ref_a = ho.LessonRef("les-a", 0, 1, _D1)
    ref_b = ho.LessonRef("les-b", 0, 1, _D2)
    ref_clean = ho.LessonRef("les-cln", 0, 1, _D3)
    coh_a = _cohort(ref_a, prefix="ca", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    coh_b = _cohort(ref_b, prefix="cb", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    coh_c = _cohort(ref_clean, prefix="cc", show_n=32, hold_n=32, show_ok=28, hold_ok=6)

    for kw in ({"pv": "pv-2"}, {"seed": 99}, {"fstrat": ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE}):
        d_a = _hobs("t-x", "dx-1", ref_a, seq=1)
        d_b = _hobs("t-x", "dx-2", ref_b, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, deliv=False,
                    exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, lstate=ho.LessonLifecycleState.DORMANT,
                    seq=2, **kw)
        for rows in ((*coh_a, *coh_b, *coh_c, d_a, d_b), tuple(reversed((*coh_a, *coh_b, *coh_c, d_a, d_b)))):
            ev = ho.evaluate_holdout_batch(rows, deployment_mode=ho.DeploymentMode.MULTI_USER)
            by_r = {e.lesson_ref: e for e in ev.evaluations}
            assert set(by_r) == {ref_a, ref_b, ref_clean}
            assert ev.num_hypotheses_tested == 1 and "inconsistent_task_assignment" in ev.pipeline_violations
            assert not by_r[ref_a].pipeline_has_valid_assignments and not by_r[ref_b].pipeline_has_valid_assignments
            assert by_r[ref_a].conclusion is ho.CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
            assert by_r[ref_b].conclusion is ho.CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
            assert by_r[ref_clean].causal_benefit_supported is True

    # Independent expected Option (i) (both strategies) & Option (ii) oracle + real JSON round-trip.
    sim_i_top = ho.HoldoutSimulator(seed=11, policy=ho.HoldoutPolicyConfig(
        "pv-opt1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC))
    sim_i_uni = ho.HoldoutSimulator(seed=11, policy=ho.HoldoutPolicyConfig(
        "pv-opt1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE))
    sim_ii = ho.HoldoutSimulator(seed=11, policy=ho.HoldoutPolicyConfig(
        "pv-opt2", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.5))
    cands = (
        ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE,
                            ho.LessonExclusionReason.NONE, 1, 0.9),
        ho.HoldoutCandidate(ref_b, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE,
                            ho.LessonExclusionReason.NONE, 2, 0.8),
    )
    reqs = tuple(ho.DeliveryRequest(
        f"d-{i}", f"t-{i}", "u1", "r1", "chk-1", f"idem-key-{i:08d}", ho.PrepareTaskMode.WORK, cands,
        ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id=f"t-{i}", principal_id="u1",
                                  repo_id="r1", checkout_id="chk-1", candidates=cands),
    ) for i in range(6))
    for sim, strat in ((sim_i_top, ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC),
                       (sim_i_uni, ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE)):
        recs = [sim.assign_delivery(rq) for rq in reqs]
        for rq, rc in zip(reqs, recs, strict=True):
            raw_obs = ho.HoldoutTrialObservation(
                rc.task_id, rc.delivery_id, rc.seed, rc.policy_version, rc.policy_mode,
                rc.assignments[0].ref, rc.assignments[0].arm, rc.assignments[0].delivered,
                rc.assignments[0].selection_probability, rc.assignments[0].assignment_probability,
                ho.ExposureEvidence.READ_ACK if rc.assignments[0].delivered else ho.ExposureEvidence.UNKNOWN,
                ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS, True,
                in_denominator=rc.assignments[0].in_denominator, prepare_task_mode=rc.prepare_task_mode,
                focal_strategy=rc.focal_strategy,
            )
            rt_obs = json.loads(json.dumps(raw_obs.to_dict()))
            assert parse_holdout_observation(cast(dict[str, JsonValue], rt_obs)).task_id == rq.task_id
            for a in rc.assignments:
                if strat is ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC:
                    assert a.selection_probability == (1.0 if a.ref == rc.focal_lesson_ref else 0.0)
                else:
                    assert a.selection_probability == pytest.approx(0.5)
    recs_ii = [sim_ii.assign_delivery(rq) for rq in reqs]
    assert len(recs_ii) == 6 and all(rc.assignments[0].selection_probability == 1.0 for rc in recs_ii)

    # Multi-epoch restore exposure exact tuples in forward and reversed delivery order.
    edge_fx = json.loads((
        Path(__file__).resolve().parents[1] / "fixtures" / "sp6" / "holdout"
        / "edge_invariants_restore_epoch_and_dedup.json"
    ).read_text(encoding="utf-8"))
    rest_case = next(c for c in edge_fx["cases"] if c["case_id"] == "restore_epoch_isolation_dedup_oow_exclusions")
    rest_obs = tuple(parse_holdout_observation(o) for o in rest_case["observations"])
    for seq in (rest_obs, tuple(reversed(rest_obs))):
        ev_re = h_app.build_holdout_report(seq, deployment_mode=ho.DeploymentMode.SINGLE_USER)
        by_ep = {row.lesson_ref.revision_epoch: row.exposure for row in ev_re.lessons}
        assert ((by_ep[0].read_ack.assigned_count, by_ep[0].read_ack.complete_count,
                 by_ep[0].read_ack.success_count),
                (by_ep[0].served_only.assigned_count, by_ep[0].served_only.complete_count,
                 by_ep[0].served_only.success_count),
                (by_ep[0].unknown.assigned_count, by_ep[0].unknown.complete_count,
                 by_ep[0].unknown.success_count)) == ((2, 1, 1), (0, 0, 0), (0, 0, 0))
        assert ((by_ep[1].read_ack.assigned_count, by_ep[1].read_ack.complete_count,
                 by_ep[1].read_ack.success_count),
                (by_ep[1].served_only.assigned_count, by_ep[1].served_only.complete_count,
                 by_ep[1].served_only.success_count),
                (by_ep[1].unknown.assigned_count, by_ep[1].unknown.complete_count,
                 by_ep[1].unknown.success_count)) == ((1, 1, 0), (0, 0, 0), (0, 0, 0))


def test_r33_b_nested_validation_open_decisions_and_bounds() -> None:
    """B1/B2/B3 P2: LessonRef non-str keys, single-pass open_decisions, peeking bounds, and 29/30 twins."""
    class _AliasKey(str):
        pass

    bad_ref: dict[Any, Any] = {_AliasKey("lesson_id"): "l1", "revision_epoch": 0, "revision": 1, "digest": _D1}
    with pytest.raises(BrainError):
        ho.LessonRef.from_dict(cast(dict[str, JsonValue], bad_ref))

    class _MutSeq(Sequence[Any]):
        def __init__(self) -> None:
            self._n = 0
            self._d = h_app.default_open_policy_decisions()[0]
        def __len__(self) -> int: return 1
        def __getitem__(self, idx: Any) -> Any: return self._d
        def __iter__(self) -> Iterator[Any]:
            self._n += 1
            return iter((self._d,)) if self._n == 1 else iter((self._d, self._d))

    ev = ho.evaluate_holdout_batch(())
    dto_m = h_app.holdout_evaluation_to_dto(ev, open_decisions=_MutSeq())
    assert len(dto_m.open_decisions) == 1
    assert len(h_app.holdout_evaluation_to_dto(ev, open_decisions=[]).open_decisions) == 0
    assert len(h_app.build_holdout_report((), open_decisions=()).open_decisions) == 0

    for bad_nom in (float("nan"), float("inf"), 0.0, 1.0):
        with pytest.raises(BrainError):
            ho.PeekingContext(1, 1, 30, False, False, None, None).has_violation_for(bad_nom)
    with pytest.raises(BrainError):
        ho.PeekingContext(1, 1, 30, False, False, None, None).has_violation_for(
            0.05, allow_uncorrected_peeking=cast(Any, "false"))
    with pytest.raises(BrainError):
        ho.PeekingContext(10**1000 + 1, 1, 30, False, False, None, None)
    assert hv.MAX_PEEK_COUNT == 10**1000
    for big_p in (
        ho.PeekingContext(10**1000, 1, 30, False, False, None, None),
        ho.PeekingContext(1, 10**1000, 30, False, False, None, None),
    ):
        assert big_p.has_violation_for(0.05) is True
        rep_big = h_app.build_holdout_report(
            _cohort(ho.LessonRef("les-big", 0, 1, _D1), prefix="bg", show_n=35, hold_n=35, show_ok=32, hold_ok=3),
            deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=big_p,
        )
        assert "peeking_violation" in rep_big.lessons[0].failed_gate_codes
        assert '"peeks=' in json.dumps(rep_big.to_dict())

    # Two-sided 29/30 floor, SRM/read-ack boundary, and 1-row flip from passing harm to differential_missingness.
    r_f = ho.LessonRef("les-f", 0, 1, _D1)
    assert not ho.evaluate_holdout_batch(_cohort(r_f, prefix="f29", show_n=29, hold_n=30, show_ok=28, hold_ok=1),
                                         deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0].causal_claim_permitted
    assert ho.evaluate_holdout_batch(_cohort(r_f, prefix="f30", show_n=30, hold_n=30, show_ok=28, hold_ok=1),
                                     deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0].causal_claim_permitted
    h_base4 = _cohort(r_f, prefix="hf", show_n=40, hold_n=40, show_ok=2, hold_ok=36, missing_hold=4)
    flip_idx = next(
        i for i, r in enumerate(h_base4)
        if r.arm is ho.HoldoutArm.HOLDOUT and r.observation_completeness is ho.ObservationCompleteness.COMPLETE
    )
    h_flip1 = tuple(
        dataclasses.replace(r, observation_completeness=ho.ObservationCompleteness.MISSING,
                            outcome=ho.TaskOutcomeValue.UNKNOWN) if i == flip_idx else r
        for i, r in enumerate(h_base4)
    )
    assert ho.evaluate_holdout_batch(
        h_base4, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0].dormant_recommended
    assert ho.evaluate_holdout_batch(
        _cohort(r_f, prefix="acklo", show_n=40, hold_n=40, show_ok=36, hold_ok=4, ack_show=27),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(min_show_read_ack_coverage=0.70),
    ).evaluations[0].failed_gate_codes == ("low_exposure_coverage",)
    assert ho.evaluate_holdout_batch(
        _cohort(r_f, prefix="ackhi", show_n=40, hold_n=40, show_ok=36, hold_ok=4, ack_show=28),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(min_show_read_ack_coverage=0.70),
    ).evaluations[0].causal_benefit_supported is True
    assert not ho.evaluate_holdout_batch(
        _cohort(r_f, prefix="srmlo", show_n=40, hold_n=60, show_ok=38, hold_ok=2),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(max_srm_chi2_p_floor=0.05),
    ).evaluations[0].causal_claim_permitted
    assert ho.evaluate_holdout_batch(
        _cohort(r_f, prefix="srmhi", show_n=41, hold_n=59, show_ok=38, hold_ok=2),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(max_srm_chi2_p_floor=0.05),
    ).evaluations[0].causal_claim_permitted is True
    ev_hm = ho.evaluate_holdout_batch(h_flip1, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert not ev_hm.dormant_recommended and ev_hm.failed_gate_codes == ("differential_missingness",)
