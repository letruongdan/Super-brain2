"""Dedicated Round-31 regression & verification tests for Stream A and Stream B."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout import _stats as hs
from superbrain.domain.measurement.holdout._classify import parse_holdout_observation
from superbrain.domain.measurement.holdout.simulator import compute_request_digest

_ROOT = Path(__file__).resolve().parents[2]
_D1, _D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
_RES1 = (kern.ResourceDigest("SKILL.md", _D1),)
_Z95 = 1.959963984540054


def _minp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...],
    *,
    receipts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    acks: tuple[mt.SkillReadAckRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), deliveries, receipts, acks, (), (), patches,
        (), (), (), (), (), mt.DurabilityObservation(None), (),
    )


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    is_excl: bool = False, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, seed: int = 7, pv: str = "pv-1",
    seq: int | None = 1, lstate: ho.LessonLifecycleState | None = ho.LessonLifecycleState.ACTIVE,
    fstrat: ho.FocalSelectionStrategy | None = ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, arm, delivered,
        (1.0 if in_denom else 0.0), (0.5 if in_denom else (1.0 if delivered else 0.0)), exp,
        ho.ObservationCompleteness.COMPLETE, out, within_outcome_window=True, in_denominator=in_denom,
        is_excluded=is_excl, prepare_task_mode=mode, candidate_kind=kind, delivery_sequence=seq,
        consistent_with_prior_task_delivery=True, lifecycle_state=lstate, focal_strategy=fstrat,
    )


def _cohort(
    ref: ho.LessonRef, *, prefix: str, show_n: int, hold_n: int, show_ok: int, hold_ok: int,
    missing_show: int = 0, s_leak: bool = False,
) -> tuple[ho.HoldoutTrialObservation, ...]:
    rows: list[ho.HoldoutTrialObservation] = []
    for i in range(show_n):
        miss = i < missing_show
        out = (ho.TaskOutcomeValue.UNKNOWN if miss else
               (ho.TaskOutcomeValue.SUCCESS if i < show_ok else ho.TaskOutcomeValue.FAILURE))
        rows.append(ho.HoldoutTrialObservation(
            f"{prefix}-s{i}", f"d-{prefix}-s{i}", 7, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
            ref, ho.HoldoutArm.SHOW, True, 1.0, 0.5, ho.ExposureEvidence.READ_ACK,
            ho.ObservationCompleteness.MISSING if miss else ho.ObservationCompleteness.COMPLETE,
            out, within_outcome_window=True, in_denominator=True, is_excluded=False,
            prepare_task_mode=ho.PrepareTaskMode.WORK, candidate_kind=ho.CandidateKind.LESSON,
            delivery_sequence=i + 1, consistent_with_prior_task_delivery=True,
            lifecycle_state=ho.LessonLifecycleState.ACTIVE,
            focal_strategy=ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
        ))
    for i in range(hold_n):
        out = ho.TaskOutcomeValue.SUCCESS if i < hold_ok else ho.TaskOutcomeValue.FAILURE
        rows.append(_hobs(
            f"{prefix}-h{i}", f"d-{prefix}-h{i}", ref, arm=ho.HoldoutArm.HOLDOUT,
            delivered=s_leak and i == 0,
            exp=(ho.ExposureEvidence.SERVED_ONLY if (s_leak and i == 0) else ho.ExposureEvidence.UNKNOWN),
            out=out, seq=show_n + i + 1,
        ))
    return tuple(rows)


def _newcombe_ci_oracle(s1: int, n1: int, s0: int, n0: int, z: float = _Z95) -> tuple[float, float]:
    def _wilson(s: int, n: int) -> tuple[float, float]:
        p, z2 = s / float(n), z * z
        denom = 1.0 + z2 / float(n)
        mid = (p + z2 / (2.0 * float(n))) / denom
        half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * float(n))) / float(n))
        return max(0.0, mid - half), min(1.0, mid + half)

    p1, p0 = s1 / float(n1), s0 / float(n0)
    l1, u1 = _wilson(s1, n1)
    l0, u0 = _wilson(s0, n0)
    return max(-1.0, (p1 - p0) - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)), min(
        1.0, (p1 - p0) + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    )


def test_r31_a_ack_dedup_earliest_event_seq_and_patch_principals() -> None:
    """A F1/F2: out-of-order & legacy None ReadAck dedup picks earliest non-None seq; unattributed patch fenced."""
    s1 = mt.SkillRef("sk-1", 0, 1, _D1)
    s2 = mt.SkillRef("sk-1", 0, 2, _D2)
    deliv = mt.SkillDeliveryRecord("d1", "t1", "work", "r1", "cc", "linux", "u1", kern.SelectorPath.RULES, (s1,), ())
    rcpt = mt.SkillSendReceiptRecord(
        "rcpt-1", "d1", "t1", "u1", "r1", "cc", "linux", s1, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1,
    )
    a_late = mt.SkillReadAckRecord("ack-2", "rcpt-1", "t1", "u1", s1, _RES1, event_seq=20)
    a_early = mt.SkillReadAckRecord("ack-1", "rcpt-1", "t1", "u1", s1, _RES1, event_seq=10)
    a_none = mt.SkillReadAckRecord("ack-none", "rcpt-1", "t1", "u1", s1, _RES1, event_seq=None)
    p15 = mt.SkillPatchEventRecord(
        "p15", "t1", "r1", "cc", "linux", s1, s2, mt.SkillAuthorKind.POST_SESSION_REVIEW, "u1", 15,
    )
    p5 = mt.SkillPatchEventRecord(
        "p5", "t1", "r1", "cc", "linux", s1, s2, mt.SkillAuthorKind.POST_SESSION_REVIEW, "u1", 5,
    )

    for order in ((a_late, a_early), (a_early, a_late)):
        r = mt.compute_metrics_oracle(_minp((deliv,), receipts=(rcpt,), acks=order, patches=(p15,)))
        assert r.funnel_audit.duplicate_read_ack_ignored_count == 1
        assert r.skill_slices[0].patches_after_read_ack == 1
        assert r.skill_slices[0].patches_without_read_ack == 0

    for order in ((a_none, a_early), (a_early, a_none)):
        before = mt.compute_metrics_oracle(_minp((deliv,), receipts=(rcpt,), acks=order, patches=(p5,)))
        after = mt.compute_metrics_oracle(_minp((deliv,), receipts=(rcpt,), acks=order, patches=(p15,)))
        b_sl, a_sl = before.skill_slices[0], after.skill_slices[0]
        assert (b_sl.patches_after_read_ack, b_sl.patches_without_read_ack) == (0, 1)
        assert (a_sl.patches_after_read_ack, a_sl.patches_without_read_ack) == (1, 0)

    a_eq = mt.SkillReadAckRecord("ack-eq", "rcpt-1", "t1", "u1", s1, _RES1, event_seq=10)
    eq_res = mt.compute_metrics_oracle(_minp((deliv,), receipts=(rcpt,), acks=(a_early, a_eq), patches=(p15,)))
    assert eq_res.funnel_audit.duplicate_read_ack_ignored_count == 1
    assert eq_res.skill_slices[0].patches_after_read_ack == 1

    rcpt2 = mt.SkillSendReceiptRecord(
        "rcpt-2", "d1", "t1", "u1", "r1", "cc", "linux", s1, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1,
    )
    a_r1_30 = mt.SkillReadAckRecord("ack-30", "rcpt-1", "t1", "u1", s1, _RES1, event_seq=30)
    a_r2_10 = mt.SkillReadAckRecord("ack-10", "rcpt-2", "t1", "u1", s1, _RES1, event_seq=10)
    multi_r = mt.compute_metrics_oracle(
        _minp((deliv,), receipts=(rcpt, rcpt2), acks=(a_r1_30, a_r2_10), patches=(p15,)),
    )
    assert multi_r.skill_slices[0].patches_after_read_ack == 1 and multi_r.skill_slices[0].patches_without_read_ack == 0

    p_no_prin = mt.SkillPatchEventRecord(
        "pn", "t1", "r1", "cc", "linux", s1, s2, mt.SkillAuthorKind.POST_SESSION_REVIEW, None, 15,
    )
    solo_res = mt.compute_metrics_oracle(_minp((deliv,), receipts=(rcpt,), acks=(a_early,), patches=(p_no_prin,)))
    assert solo_res.skill_slices[0].patches_after_read_ack == 1

    d_u2 = mt.SkillDeliveryRecord("d2", "t1", "work", "r1", "cc", "linux", "u2", kern.SelectorPath.RULES, (s1,), ())
    two_p = mt.compute_metrics_oracle(_minp((deliv, d_u2), receipts=(rcpt,), acks=(a_early,), patches=(p_no_prin,)))
    assert (two_p.skill_slices[0].patches_after_read_ack, two_p.skill_slices[0].patches_without_read_ack) == (0, 1)


def test_r31_a_doc_samples_a_b_c_full_json_parity() -> None:
    """A F4: automated full-JSON parity between docs/design/sp6-metrics-report-oracle.md Samples A/B/C & sp6_report."""
    doc = (_ROOT / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(encoding="utf-8")
    matches = re.findall(r"### Sample ([ABC]):[^\n]*\n\n```json\n(.*?)\n```", doc, re.S)
    samples = {key: json.loads(raw) for key, raw in matches}
    assert set(samples) == {"A", "B", "C"}

    fdir = _ROOT / "tests" / "fixtures" / "sp6" / "metrics"
    in_a = json.loads((fdir / "funnel_retries_and_dups.json").read_text(encoding="utf-8"))["oracle_input"]
    in_b = json.loads((fdir / "passive_missing_capture_flags.json").read_text(encoding="utf-8"))["oracle_input"]
    in_c = json.loads((fdir / "jev_cost_approvals_durability.json").read_text(encoding="utf-8"))["oracle_input"]

    act_a = m_app.query_skill_usage(m_app.parse_metrics_input(in_a))
    rep_a = m_app.build_sp6_metrics_report_from_dict(in_a)
    act_b = m_app.query_passive_signals(m_app.parse_metrics_input(in_b))
    rep_c = m_app.build_sp6_metrics_report_from_dict(in_c)
    jev_c = m_app.query_jev_cost(m_app.parse_metrics_input(in_c))

    assert act_a.to_json() == rep_a.skill_usage.to_json() == canonical_json(samples["A"]).decode("utf-8")
    assert act_b.to_json() == canonical_json(samples["B"]).decode("utf-8")
    assert rep_c.to_json() == canonical_json(samples["C"]).decode("utf-8")
    assert jev_c.to_json() == canonical_json(samples["C"]["jev_cost"]).decode("utf-8")


def test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle() -> None:
    """B2-P1-1: IEEE-754 subnormal alpha support in normal_z_for_alpha, build_holdout_report, & Newcombe 95% oracle."""
    assert hs.normal_z_for_alpha(0.05) == _Z95
    prev_z = _Z95
    for alpha in (math.ldexp(1.0, -53), 1e-20, 1e-308, 1e-320, 5e-324):
        z = hs.normal_z_for_alpha(alpha)
        assert math.isfinite(z) and z > prev_z
        z2 = z * z
        series = 1.0 - (1.0 / z2) + (3.0 / (z2 * z2)) - (15.0 / (z2 * z2 * z2))
        residual = abs(
            -0.5 * z2 - math.log(z) - 0.5 * math.log(2.0 * math.pi)
            + math.log(series) - (math.log(alpha) - math.log(2.0)),
        )
        assert residual < (1e-10 if alpha < 1e-300 else 1e-5)
        prev_z = z

    ref = ho.LessonRef("les-sub", 0, 1, _D1)
    obs = _cohort(ref, prefix="sub", show_n=35, hold_n=35, show_ok=35, hold_ok=0)
    rep = h_app.build_holdout_report(
        obs, deployment_mode=ho.DeploymentMode.MULTI_USER, gate_config=ho.QualityGateConfig(alpha=1e-320),
    )
    row = rep.lessons[0]
    exp_lo, exp_hi = _newcombe_ci_oracle(35, 35, 0, 35)
    assert row.itt.ci_95_low == pytest.approx(exp_lo, abs=1e-12)
    assert row.itt.ci_95_high == pytest.approx(exp_hi, abs=1e-12)
    assert row.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    assert row.evidence_label is ho.EvidenceLabel.CAUSAL


def test_r31_b_candidate_assignment_and_parse_observation_guards() -> None:
    """B1/B2/B3: CandidateAssignment denominator selection_prob > 0; require_bool & non-str unknown keys."""
    ref = ho.LessonRef("les-ca", 0, 1, _D1)
    for arm, deliv, aprob in ((ho.HoldoutArm.SHOW, True, 0.5), (ho.HoldoutArm.HOLDOUT, False, 0.5)):
        with pytest.raises(BrainError, match="invalid denominator selection_probability"):
            ho.CandidateAssignment(
                ref, ho.CandidateKind.LESSON, arm, deliv, 0.0, aprob, True,
                ho.LessonExclusionReason.NONE, "pv-1", True, False, ho.LessonLifecycleState.ACTIVE,
            )
    for bad_prob in (0.0, 1.0):
        with pytest.raises(BrainError, match="invalid denominator assignment_probability"):
            ho.CandidateAssignment(
                ref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, bad_prob, True,
                ho.LessonExclusionReason.NONE, "pv-1", True, False, ho.LessonLifecycleState.ACTIVE,
            )

    raw = _hobs("t-p", "d-p", ref).to_dict()
    assert parse_holdout_observation(raw, allow_legacy_omitted=False).lesson_ref == ref
    with pytest.raises(BrainError):
        parse_holdout_observation(raw, allow_legacy_omitted=cast(Any, "true"))

    class _ExplodingKey:
        def __str__(self) -> str:
            raise AssertionError("__str__ must not be called on non-str observation keys")

        def __repr__(self) -> str:
            raise AssertionError("__repr__ must not be called on non-str observation keys")

        def __lt__(self, other: object) -> bool:
            raise AssertionError("__lt__ must not be called on non-str observation keys")

    with pytest.raises(BrainError, match="unexpected observation fields: non-str key rejected"):
        parse_holdout_observation(cast(Any, {**raw, _ExplodingKey(): 1, "extra": 2}), allow_legacy_omitted=False)
    with pytest.raises(BrainError, match="unexpected observation fields: non-str key rejected"):
        parse_holdout_observation(cast(Any, {**raw, 123: 1, "extra": 2}), allow_legacy_omitted=False)


def test_r31_b_peeking_threshold_and_option_i_cross_arm_split() -> None:
    """B2: sequential_adjusted_alpha <= alpha / peek_count boundary & Option (i) cross-arm split detection."""
    ref_a = ho.LessonRef("les-a", 0, 1, _D1)
    ref_b = ho.LessonRef("les-b", 0, 1, _D2)
    obs = _cohort(ref_a, prefix="pk", show_n=40, hold_n=40, show_ok=36, hold_ok=6)
    g = ho.QualityGateConfig(alpha=0.05)

    ok_peek = ho.PeekingContext(peek_count=4, allowed_peeks=1, sequential_alpha_spent=True,
                                sequential_adjusted_alpha=0.0125,
                                planned_look_alphas=(0.0125, 0.0125, 0.0125, 0.0125))
    ok_res = ho.evaluate_holdout_batch(
        obs, deployment_mode=ho.DeploymentMode.MULTI_USER, gate_config=g, peeking=ok_peek,
    )
    assert ok_res.evaluations[0].causal_claim_permitted
    assert "peeking_violation" not in ok_res.evaluations[0].failed_gate_codes

    bad_peek = ho.PeekingContext(peek_count=4, allowed_peeks=1, sequential_alpha_spent=True,
                                 sequential_adjusted_alpha=0.0126)
    bad_res = ho.evaluate_holdout_batch(
        obs, deployment_mode=ho.DeploymentMode.MULTI_USER, gate_config=g, peeking=bad_peek,
    )
    assert not bad_res.evaluations[0].causal_claim_permitted
    assert "peeking_violation" in bad_res.evaluations[0].failed_gate_codes

    split_bad = (
        *_cohort(ref_a, prefix="sp", show_n=35, hold_n=35, show_ok=32, hold_ok=5),
        _hobs("t-split", "d-sp1", ref_a, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=True, seq=90),
        _hobs("t-split", "d-sp2", ref_b, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
              exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, seq=91),
    )
    sp_bad_res = ho.evaluate_holdout_batch(split_bad)
    assert "option_i_multiple_lessons_in_task" in sp_bad_res.pipeline_violations

    clean_non_held = (
        *_cohort(ref_a, prefix="ok", show_n=35, hold_n=35, show_ok=32, hold_ok=5),
        _hobs("t-clean", "d-cl1", ref_a, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=True, seq=90),
        _hobs("t-clean", "d-cl2", ref_b, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, delivered=True,
              in_denom=False, is_excl=True, seq=91),
    )
    sp_ok_res = ho.evaluate_holdout_batch(clean_non_held)
    assert "option_i_multiple_lessons_in_task" not in sp_ok_res.pipeline_violations


def test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion() -> None:
    """B2: active WORK excluded/skill drift triggers violation; invalid-pipeline cohorts excluded from BH K."""
    ref_base = ho.LessonRef("les-main", 0, 1, _D1)
    ref_excl = ho.LessonRef("les-excl", 0, 1, _D2)
    base_rows = _cohort(ref_base, prefix="dr", show_n=32, hold_n=32, show_ok=28, hold_ok=6)

    for arm, kind, excl, lstate in (
        (ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, ho.CandidateKind.LESSON, True, ho.LessonLifecycleState.ACTIVE),
        (ho.HoldoutArm.NOT_ELIGIBLE_SKILL, ho.CandidateKind.SKILL, False, ho.LessonLifecycleState.ACTIVE),
    ):
        for drift in ({"pv": "pv-2"}, {"seed": 99}, {"fstrat": ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE}):
            d1 = _hobs("t-dr", "d-dr1", ref_base, seq=1)
            d2 = _hobs("t-dr", "d-dr2", ref_excl, arm=arm, kind=kind, in_denom=False, is_excl=excl, lstate=lstate,
                       seq=2, **drift)
            res = ho.evaluate_holdout_batch((*base_rows, d1, d2))
            assert "inconsistent_task_assignment" in res.pipeline_violations

        d1_disc = _hobs(
            "t-disc", "dd-1", ref_base, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
            exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, mode=ho.PrepareTaskMode.DISCOVER, fstrat=None, seq=1,
        )
        d2_disc = _hobs(
            "t-disc", "dd-2", ref_excl, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
            exp=ho.ExposureEvidence.UNKNOWN, kind=kind, in_denom=False, is_excl=excl,
            mode=ho.PrepareTaskMode.DISCOVER, pv="pv-2", seed=99, fstrat=None, seq=2,
        )
        res_disc = ho.evaluate_holdout_batch((*base_rows, d1_disc, d2_disc))
        assert "inconsistent_task_assignment" not in res_disc.pipeline_violations

    d1_ina = _hobs("t-inact", "di-1", ref_base, seq=1)
    d2_ina = _hobs("t-inact", "di-2", ref_excl, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                   exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, is_excl=False,
                   lstate=ho.LessonLifecycleState.DORMANT, pv="pv-2", seed=99, seq=2)
    res_ina = ho.evaluate_holdout_batch((*base_rows, d1_ina, d2_ina))
    assert "inconsistent_task_assignment" in res_ina.pipeline_violations
    d2_ina_ok = _hobs("t-inact", "di-2-ok", ref_excl, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                      exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, is_excl=False,
                      lstate=ho.LessonLifecycleState.DORMANT, pv="pv-1", seed=7, seq=2)
    res_ina_ok = ho.evaluate_holdout_batch((*base_rows, d1_ina, d2_ina_ok))
    assert "inconsistent_task_assignment" not in res_ina_ok.pipeline_violations

    ref_inv1 = ho.LessonRef("les-inv-deliv", 0, 1, _D2)
    ref_inv2 = ho.LessonRef("les-inv-drift", 0, 1, _D1)
    ref_inv3 = ho.LessonRef("les-inv-split", 0, 1, _D2)
    ref_inv3b = ho.LessonRef("les-inv-split-b", 0, 1, _D2)
    invalid_extra = (
        *_cohort(ref_inv1, prefix="il", show_n=35, hold_n=35, show_ok=18, hold_ok=18, s_leak=True),
        *_cohort(ref_inv2, prefix="id", show_n=32, hold_n=32, show_ok=16, hold_ok=16),
        _hobs("id-s0", "d-id-drift", ref_inv2, pv="pv-2", seq=99),
        *_cohort(ref_inv3, prefix="is", show_n=32, hold_n=32, show_ok=16, hold_ok=16),
        _hobs("is-s0", "d-is-split", ref_inv3b, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
              exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, seq=99),
    )
    # Borderline 19/30 vs 10/30 (two-sided p ~= 0.020) passes at K=1 (<0.05) and would fail BH if K >= 4.
    for tag, s_ok, h_ok, exp_conc in (
        ("ben", 19, 10, ho.CausalConclusion.CAUSAL_BENEFIT_SUPPORTED),
        ("hrm", 10, 19, ho.CausalConclusion.CAUSAL_HARM_DORMANT_RECOMMENDED),
    ):
        r_valid = ho.LessonRef(f"les-{tag}", 0, 1, _D1)
        valid_rows = _cohort(r_valid, prefix=tag, show_n=30, hold_n=30, show_ok=s_ok, hold_ok=h_ok)
        bh_res = ho.evaluate_holdout_batch(
            (*valid_rows, *invalid_extra), deployment_mode=ho.DeploymentMode.MULTI_USER,
        )
        assert bh_res.num_hypotheses_tested == 1
        by_id = {ev.lesson_ref.lesson_id: ev for ev in bh_res.evaluations}
        v_ev = by_id[f"les-{tag}"]
        assert v_ev.itt.raw_p_value is not None and 0.017 < v_ev.itt.raw_p_value < 0.030
        assert v_ev.itt.adjusted_p_value == v_ev.itt.raw_p_value
        assert v_ev.conclusion is exp_conc


def test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions() -> None:
    """B1/B3/B2: simulator seed/policy immutability, digest guards, strict round-trip, & DTO open_decisions."""
    pol1 = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.25)
    pol2 = ho.HoldoutPolicyConfig("pv-2", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.25)
    sim = ho.HoldoutSimulator(seed=42, policy=pol1)
    for op in (
        lambda: setattr(sim, "seed", 99),
        lambda: setattr(sim, "policy", pol2),
        lambda: delattr(sim, "seed"),
        lambda: delattr(sim, "policy"),
    ):
        with pytest.raises((BrainError, AttributeError)):
            op()

    ref = ho.LessonRef("les-sim", 0, 1, _D1)
    cand = ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE,
                               ho.LessonExclusionReason.NONE, 1, 1.0)
    with pytest.raises(BrainError):
        compute_request_digest(
            mode=cast(Any, "work"), task_id="t1", principal_id="p1", repo_id="r1", checkout_id="c1",
            candidates=(cand,),
        )
    with pytest.raises(BrainError):
        compute_request_digest(
            mode=ho.PrepareTaskMode.WORK, task_id="t1", principal_id="p1", repo_id="r1", checkout_id="c1",
            candidates=cast(Any, "abc"),
        )
    with pytest.raises(BrainError):
        compute_request_digest(
            mode=ho.PrepareTaskMode.WORK, task_id="t1", principal_id="p1", repo_id="r1", checkout_id="c1",
            candidates=cast(Any, ("not-cand",)),
        )

    sim_obs = ho.simulate_trial_observations(
        seed=42, policy=pol1, lesson_ref=ref, num_tasks=20, baseline_success_rate=0.4, true_effect=0.2,
    )
    assert all(parse_holdout_observation(row.to_dict(), allow_legacy_omitted=False) == row for row in sim_obs)

    ev = ho.evaluate_holdout_batch(sim_obs)
    req_dig = compute_request_digest(
        mode=ho.PrepareTaskMode.WORK, task_id="t-cmp", principal_id="p1", repo_id="r1", checkout_id="c1",
        candidates=(cand,),
    )
    cmp_res = ho.compare_option_i_vs_option_ii(
        seed=42, policy_version_prefix="pv", holdout_probability=0.25,
        requests=(ho.DeliveryRequest("d-cmp", "t-cmp", "p1", "r1", "c1", "idem-r31-00000001",
                                     ho.PrepareTaskMode.WORK, (cand,), req_dig),),
    )
    for bad_dec in ("D-H1", b"D-H1", ("bad",)):
        with pytest.raises(BrainError, match="invalid open_decisions"):
            h_app.holdout_evaluation_to_dto(ev, open_decisions=cast(Any, bad_dec))
        with pytest.raises(BrainError, match="invalid open_decisions"):
            h_app.option_comparison_to_dto(cmp_res, open_decisions=cast(Any, bad_dec))

    by_id = {d.decision_id: d for d in h_app.default_open_policy_decisions()}
    assert "<= alpha / peek_count" in by_id["D-H8"].recommendation
    assert "decision (1-eff_alpha) CI upper bound < -harm_margin" in by_id["D-H9"].recommendation
