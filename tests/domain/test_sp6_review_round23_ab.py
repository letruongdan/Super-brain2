"""Regression tests closing Round-23 Stream A and Stream B findings across A-P1/P2 and B1/B2."""

from __future__ import annotations

import dataclasses
import math
from typing import cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout._classify import (
    normalize_task_trial,
    parse_holdout_observation,
)

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_RES1 = (kern.ResourceDigest("SKILL.md", _D1),)


def _minp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...], *,
    receipts: tuple[mt.SkillSendReceiptRecord, ...] = (), acks: tuple[mt.SkillReadAckRecord, ...] = (),
    claims: tuple[mt.AgentSkillClaimRecord, ...] = (), obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (), lessons: tuple[mt.LessonBenefitInput, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), (),
        deliveries, receipts, acks, claims, obs, patches, (), (), (), (), (), mt.DurabilityObservation(None), lessons,
    )


def _deliv(
    did: str, tid: str, mode: str = "work", *, pid: str = "u1", rid: str = "r1",
    hid: str = "claude", osn: str = "linux", nom: tuple[mt.SkillRef, ...] = (), red: tuple[str, ...] = (),
) -> mt.SkillDeliveryRecord:
    return mt.SkillDeliveryRecord(did, tid, mode, rid, hid, osn, pid, kern.SelectorPath.RULES, nom, red)


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    kind: ho.CandidateKind = ho.CandidateKind.LESSON, prep: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
    life: ho.LessonLifecycleState | None = ho.LessonLifecycleState.ACTIVE,
    win: bool = True, seq: int | None = 1, consistent: bool = True, excl: bool = False,
    sel_p: float = 1.0, assign_p: float = 0.5,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, 7, "pv-1", mode, ref, arm, delivered, sel_p, assign_p, exp, comp, out,
        within_outcome_window=win, in_denominator=in_denom, is_excluded=excl,
        prepare_task_mode=prep, candidate_kind=kind, delivery_sequence=seq,
        consistent_with_prior_task_delivery=consistent, lifecycle_state=life,
    )


def _balanced_cohort(
    ref: ho.LessonRef, *, prefix: str, show_n: int, hold_n: int,
    show_ok: int, hold_ok: int, show_inc: int = 0, hold_inc: int = 0,
) -> tuple[ho.HoldoutTrialObservation, ...]:
    rows: list[ho.HoldoutTrialObservation] = []
    for i in range(show_n):
        if i < show_inc:
            comp, out = ho.ObservationCompleteness.PARTIAL, ho.TaskOutcomeValue.UNKNOWN
        elif i < show_inc + show_ok:
            comp, out = ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS
        else:
            comp, out = ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.FAILURE
        rows.append(_hobs(f"{prefix}-s{i}", f"d-{prefix}-s{i}", ref, arm=ho.HoldoutArm.SHOW, comp=comp, out=out))
    for i in range(hold_n):
        if i < hold_inc:
            comp, out = ho.ObservationCompleteness.PARTIAL, ho.TaskOutcomeValue.UNKNOWN
        elif i < hold_inc + hold_ok:
            comp, out = ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS
        else:
            comp, out = ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.FAILURE
        rows.append(_hobs(f"{prefix}-h{i}", f"d-{prefix}-h{i}", ref, arm=ho.HoldoutArm.HOLDOUT,
                          delivered=False, exp=ho.ExposureEvidence.UNKNOWN, comp=comp, out=out))
    return tuple(rows)


def test_r23_a_discover_foreign_redaction_isolation_and_patch_principal() -> None:
    """A-P1-1 / A-P1-2: DISCOVER and foreign-ctx redactions do not suppress; patch principal cannot borrow ACK."""
    sk0, sk_tgt = mt.SkillRef("sk-0", 0, 1, _D1), mt.SkillRef("sk-t", 0, 1, _D2)
    dw = _deliv("dw-1", "t1", nom=(sk0,))
    dd_same = _deliv("dd-1", "t1", "discover", red=("sk-0",))
    for_ctxs = (
        _deliv("df-u", "t1", pid="u2", red=("sk-0",)),
        _deliv("df-r", "t1", rid="r2", red=("sk-0",)),
        _deliv("df-h", "t1", hid="codex", red=("sk-0",)),
        _deliv("df-o", "t1", osn="windows", red=("sk-0",)),
    )
    claim = mt.AgentSkillClaimRecord("c1", "t1", None, "r1", "claude", "linux", "u1", sk0)
    exp_r = mt.SkillSendReceiptRecord(
        "sr-e", None, "t1", "u1", "r1", "claude", "linux", sk0,
        mt.ReadMode.EXPLICIT, mt.SendStatus.SERVED_ONLY, _RES1)
    assert exp_r.read_mode is mt.ReadMode.EXPLICIT
    loc_o = mt.ObservedSkillUseRecord(
        "ob-l", "t1", None, "r1", "claude", "linux", "u1", sk0, _RES1, mt.CaptureTier.VERIFIED_HOST, True)
    patch = mt.SkillPatchEventRecord("p1", "t1", "r1", "claude", "linux", sk0, sk_tgt, mt.SkillAuthorKind.AGENT, "u1")
    res_pos = mt.compute_metrics_oracle(_minp(
        (dw, dd_same, *for_ctxs), receipts=(exp_r,), claims=(claim,), obs=(loc_o,), patches=(patch,)))
    sl_pos = next(s for s in res_pos.skill_slices if (s.repo_id, s.harness_id, s.os_name) == ("r1", "claude", "linux"))
    assert (sl_pos.levels.agent_claimed, sl_pos.explicit_served_count,
            sl_pos.unattributed_local_digest_match_count, sl_pos.patches_without_read_ack) == (1, 1, 1, 1)

    # Same-context WORK redaction suppresses unlinked claim, explicit receipt, local/DISCOVER fallback obs, and
    # redacted patches; DISCOVER delivery_id redaction alone does not suppress unredacted WORK context fallback.
    sk_un = mt.SkillRef("sk-un", 0, 1, _D3)
    dw_red = _deliv("dw-r", "t1", red=("sk-0", "sk-un"))
    p_un = dataclasses.replace(patch, patch_id="p-un", base_ref=sk_un, target_ref=sk_tgt)
    p_tg = dataclasses.replace(patch, patch_id="p-tg", target_ref=sk0)
    obs_dd = dataclasses.replace(loc_o, observation_id="ob-dd", delivery_id="dd-1", local_only_without_delivery=False)
    res_sup = mt.compute_metrics_oracle(_minp(
        (dw, dd_same, dw_red), receipts=(exp_r,), claims=(claim,), obs=(loc_o, obs_dd), patches=(p_un, p_tg)))
    assert all(
        (s.levels.agent_claimed, s.explicit_served_count, s.unattributed_local_digest_match_count,
         s.patches_after_read_ack, s.patches_without_read_ack) == (0, 0, 0, 0, 0)
        for s in res_sup.skill_slices
    )
    assert res_sup.funnel_audit.invalid_send_receipt_count == 1
    assert res_sup.funnel_audit.unverified_observed_count == 2
    res_obs_dd = mt.compute_metrics_oracle(_minp((dw, dd_same), obs=(obs_dd,)))
    assert (res_obs_dd.skill_slices[0].levels.observed == 0
            and res_obs_dd.skill_slices[0].unattributed_local_digest_match_count == 1
            and res_obs_dd.funnel_audit.unverified_observed_count == 0)

    # Principal isolation on patch attribution: u1 nominated+acked sk_a; u2 redacted sk_a on same (task,repo,h,os).
    sk_a = mt.SkillRef("sk-a", 0, 1, _D1)
    d_u1 = _deliv("du1", "tp", pid="u1", nom=(sk_a,))
    d_u2_red = _deliv("du2", "tp", pid="u2", red=("sk-a",))
    r_u1 = mt.SkillSendReceiptRecord("su1", "du1", "tp", "u1", "r1", "claude", "linux", sk_a,
                                     mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1)
    a_u1 = mt.SkillReadAckRecord("au1", "su1", "tp", "u1", sk_a, _RES1)
    p_u2 = mt.SkillPatchEventRecord("pu2", "tp", "r1", "claude", "linux", sk_a, sk_tgt, mt.SkillAuthorKind.AGENT, "u2")
    p_amb = dataclasses.replace(p_u2, patch_id="pamb", principal_id=None)
    p_u1 = dataclasses.replace(p_u2, patch_id="pu1", principal_id="u1")
    for p_bad in (p_u2, p_amb):
        rp = mt.compute_metrics_oracle(_minp((d_u1, d_u2_red), receipts=(r_u1,), acks=(a_u1,), patches=(p_bad,)))
        assert (rp.skill_slices[0].patches_after_read_ack, rp.skill_slices[0].patches_without_read_ack) == (0, 0)
    # Unredacted foreign p_u2 stays unacked; multi-principal ambiguous patch stays 0 credited even if both u1 & u2 ACK!
    d_u2_clean = _deliv("du2c", "tp", pid="u2", nom=(sk_a,))
    r_u2 = mt.SkillSendReceiptRecord("su2", "du2c", "tp", "u2", "r1", "claude", "linux", sk_a,
                                     mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1)
    a_u2 = mt.SkillReadAckRecord("au2", "su2", "tp", "u2", sk_a, _RES1)
    rp_u2_unred = mt.compute_metrics_oracle(_minp((d_u1, d_u2_clean), receipts=(r_u1,), acks=(a_u1,), patches=(p_u2,)))
    assert (rp_u2_unred.skill_slices[0].patches_after_read_ack,
            rp_u2_unred.skill_slices[0].patches_without_read_ack) == (0, 1)
    rp_both_amb = mt.compute_metrics_oracle(
        _minp((d_u1, d_u2_clean), receipts=(r_u1, r_u2), acks=(a_u1, a_u2), patches=(p_amb,)))
    assert (rp_both_amb.skill_slices[0].patches_after_read_ack,
            rp_both_amb.skill_slices[0].patches_without_read_ack) == (0, 1)
    assert mt.compute_metrics_oracle(_minp(
        (d_u1, d_u2_red), receipts=(r_u1,), acks=(a_u1,), patches=(p_u1,),
    )).skill_slices[0].patches_after_read_ack == 1


def test_r23_a_nonfinite_lesson_bounds_arm_edge_and_clean_downgrade() -> None:
    """A-P2-3 / A-P2-6: non-finite bypassed lessons fail closed; clean 30/30 causal downgraded by partial conflict."""
    for fld in ("effect_estimate", "ci_low", "ci_high"):
        for val in (math.nan, math.inf, -math.inf):
            ok_item = mt.LessonBenefitInput("l-ok", 0, 1, _D1, 30, 30, 0.2, 0.5, 0.3, 0.01, 0.5, True, (), "multi_user")
            object.__setattr__(ok_item, fld, val)
            with pytest.raises(BrainError) as exc:
                mt._compute_lessons((ok_item,))
            assert exc.value.code is ErrorCode.INVALID_INPUT
            with pytest.raises(BrainError):
                m_app.build_sp6_metrics_report(_minp((), lessons=(ok_item,)))

    edge29 = mt.LessonBenefitInput("l-29", 0, 1, _D1, 29, 30, 0.2, 0.5, 0.3, 0.0, 0.5, True, (), "multi_user")
    edge30 = dataclasses.replace(edge29, lesson_id="l-30", control_n=30, ci_low=0.0)
    rows, _ = mt._compute_lessons((edge29, edge30))
    assert (rows[0].claim_label, rows[1].claim_label) == (mt.ClaimLabel.CORRELATIONAL, mt.ClaimLabel.CAUSAL)
    dup_a = mt.LessonBenefitInput("l-dup", 0, 1, _D1, 30, 30, 0.2, 0.5, 0.3, 0.1, 0.5, True, (), "multi_user")
    dup_b = dataclasses.replace(dup_a, treatment_n=31)
    with pytest.raises(BrainError) as dup_exc:
        mt._compute_lessons((dup_a, dup_b))
    assert dup_exc.value.code is ErrorCode.INTEGRITY_FAILURE

    # Clean >= 30/arm multi-user causal cohort downgraded by partial conflict (both orders), sibling ref_d stays ok.
    rc, rd, ro = (ho.LessonRef("les-c", 0, 1, _D1), ho.LessonRef("les-d", 0, 1, _D2),
                  ho.LessonRef("les-o", 0, 1, _D3))
    clean_c = _balanced_cohort(rc, prefix="c", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    clean_d = _balanced_cohort(rd, prefix="d", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    iso_d1 = _hobs("tc-iso", "dc-iso-1", rc, arm=ho.HoldoutArm.SHOW, seq=1, out=ho.TaskOutcomeValue.SUCCESS)
    iso_d2_ok = _hobs("tc-iso", "dc-iso-2", rc, arm=ho.HoldoutArm.SHOW, seq=2, out=ho.TaskOutcomeValue.SUCCESS)
    iso_d2_bad = dataclasses.replace(iso_d2_ok, outcome=ho.TaskOutcomeValue.FAILURE)
    b_clean = ho.evaluate_holdout_batch(
        (*clean_c, iso_d1, iso_d2_ok, *clean_d), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert all(e.causal_claim_permitted and e.causal_benefit_supported for e in b_clean.evaluations)
    for iso_pair in ((iso_d1, iso_d2_bad), (iso_d2_bad, iso_d1)):
        b_iso_neg = ho.evaluate_holdout_batch(
            (*clean_c, *iso_pair, *clean_d), deployment_mode=ho.DeploymentMode.MULTI_USER)
        ev_c = next(e for e in b_iso_neg.evaluations if e.lesson_ref == rc)
        ev_d = next(e for e in b_iso_neg.evaluations if e.lesson_ref == rd)
        assert {e.lesson_ref for e in b_iso_neg.evaluations} == {rc, rd} and b_iso_neg.num_hypotheses_tested == 1
        assert not ev_c.causal_claim_permitted and set(ev_c.failed_gate_codes) == {"pipeline_assignment_invalid"}
        assert "conflicting_task_outcomes" in ev_c.quality_checks[0].observed
        assert ev_d.causal_claim_permitted and ev_d.causal_benefit_supported
        assert (ev_d.itt.show_assigned_total, ev_d.itt.holdout_assigned_total) == (32, 32)
    part_rows = (
        _hobs("tc-x", "dc-x1", rc, arm=ho.HoldoutArm.SHOW, in_denom=False, assign_p=1.0,
              comp=ho.ObservationCompleteness.PARTIAL, out=ho.TaskOutcomeValue.UNKNOWN),
        _hobs("tc-x", "dc-x2", ro, arm=ho.HoldoutArm.SHOW, comp=ho.ObservationCompleteness.COMPLETE,
              out=ho.TaskOutcomeValue.SUCCESS),
        _hobs("tc-x", "dc-x3", ro, arm=ho.HoldoutArm.SHOW, in_denom=False, assign_p=1.0,
              comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.FAILURE),
    )
    for rows_in in ((*clean_c, *part_rows, *clean_d), (*part_rows, *clean_c, *clean_d)):
        b_conf = ho.evaluate_holdout_batch(rows_in, deployment_mode=ho.DeploymentMode.MULTI_USER)
        ev_c = next(e for e in b_conf.evaluations if e.lesson_ref == rc)
        ev_d = next(e for e in b_conf.evaluations if e.lesson_ref == rd)
        assert not ev_c.causal_claim_permitted and "pipeline_assignment_invalid" in ev_c.failed_gate_codes
        assert ev_d.causal_claim_permitted and ev_d.causal_benefit_supported


def test_r23_b_lifecycle_envelope_contamination_and_manski() -> None:
    """B1-P1-1..4 / B2-P1-1..3 / B2-P2-1: lifecycle isolation, mixed SHOW+HOLDOUT leak, envelope, Manski sign."""
    ref_in, ref_ok = ho.LessonRef("les-in", 0, 1, _D1), ho.LessonRef("les-ok", 0, 1, _D2)
    for bad_arm, bad_kind, excl in (
        (ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, ho.CandidateKind.LESSON, ho.LessonExclusionReason.SAFETY),
        (ho.HoldoutArm.NOT_ELIGIBLE_SKILL, ho.CandidateKind.SKILL, ho.LessonExclusionReason.NONE),
    ):
        with pytest.raises(BrainError):
            ho.CandidateAssignment(ref_in, bad_kind, bad_arm, True, 1.0, 0.5, False, excl, "pv-1", False,
                                   lifecycle_state=ho.LessonLifecycleState.SUSPENDED)
    # Suspended row with in_denominator=True must not enter ITT/BH or taint clean sibling lesson!
    susp_show = _hobs("t-in1", "di-1", ref_in, arm=ho.HoldoutArm.SHOW, life=ho.LessonLifecycleState.SUSPENDED)
    susp_hold = _hobs("t-in2", "di-2", ref_in, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                      exp=ho.ExposureEvidence.UNKNOWN, life=ho.LessonLifecycleState.REVOKED)
    clean_ok = _balanced_cohort(ref_ok, prefix="ok", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    b_mix = ho.evaluate_holdout_batch((susp_show, susp_hold, *clean_ok), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert {e.lesson_ref for e in b_mix.evaluations} == {ref_in, ref_ok}
    ev_in = next(e for e in b_mix.evaluations if e.lesson_ref == ref_in)
    ev_ok = next(e for e in b_mix.evaluations if e.lesson_ref == ref_ok)
    assert (ev_in.itt.show_assigned_total, ev_in.itt.holdout_assigned_total, b_mix.excluded_inactive_count) == (0, 0, 2)
    assert b_mix.num_hypotheses_tested == 1 and ev_ok.causal_claim_permitted

    # Mixed SHOW(delivered, READ_ACK) + HOLDOUT(undelivered, UNKNOWN) same task -> count=1 in both delivery_id orders.
    r_leak = ho.LessonRef("les-lk", 0, 1, _D3)
    base_clean = _balanced_cohort(r_leak, prefix="lk", show_n=32, hold_n=32, show_ok=26, hold_ok=8)
    for d_s, d_h in (("del-a", "del-b"), ("del-z", "del-a")):
        s_row = _hobs("t-mx", d_s, r_leak, arm=ho.HoldoutArm.SHOW, seq=1)
        h_row = _hobs("t-mx", d_h, r_leak, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                      exp=ho.ExposureEvidence.UNKNOWN, seq=2)
        ev_lk = ho.evaluate_holdout_batch((*base_clean, s_row, h_row),
                                          deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
        assert ev_lk.exposure.holdout_leakage_count == 1 and "holdout_contamination" in ev_lk.failed_gate_codes
    # 1 clean HOLDOUT + 2 out-of-denominator HOLDOUT leaks on distinct tasks -> rate 2/3 in [0, 1].
    c_h = _hobs("th-1", "dh-1", r_leak, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN)
    l_1 = _hobs("th-2", "dh-2", r_leak, arm=ho.HoldoutArm.HOLDOUT, in_denom=False, delivered=True)
    l_2 = _hobs("th-3", "dh-3", r_leak, arm=ho.HoldoutArm.HOLDOUT, in_denom=False, delivered=True)
    ev_rate = ho.evaluate_holdout_batch((c_h, l_1, l_2), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_rate.exposure.holdout_leakage_count == 2 and ev_rate.exposure.holdout_leakage_rate == pytest.approx(2 / 3)

    # DeliveryHoldoutRecord rejects envelope/focal/denominator contradictions.
    a_f = ho.CandidateAssignment(ref_ok, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1, 0.5, True,
                                 ho.LessonExclusionReason.NONE, "pv-1", True)
    assert type(a_f.selection_probability) is float and type(a_f.assignment_probability) is float
    with pytest.raises(BrainError, match="in_denominator mismatch"):
        ho.DeliveryHoldoutRecord("d-env", "t-e", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                                 ho.PrepareTaskMode.WORK, (a_f,), _D1, "idem-r23-holdout-env1", False)
    with pytest.raises(BrainError, match="duplicate lesson_ref"):
        ho.DeliveryHoldoutRecord("d-dup", "t-e", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON,
                                 ho.PrepareTaskMode.WORK, (a_f, a_f), _D1, "idem-r23-holdout-env2", True)

    # Manski sign blocks benefit & dormant when Manski interval crosses zero even though complete-case CI excludes 0.
    m_pos = _balanced_cohort(ref_ok, prefix="mp", show_n=1000, hold_n=1000, show_ok=490, hold_ok=430,
                             show_inc=100, hold_inc=100)
    m_neg = _balanced_cohort(ref_ok, prefix="mn", show_n=1000, hold_n=1000, show_ok=430, hold_ok=490,
                             show_inc=100, hold_inc=100)
    ev_mp = ho.evaluate_holdout_batch(m_pos, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    ev_mn = ho.evaluate_holdout_batch(m_neg, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_mp.causal_claim_permitted and not ev_mp.causal_benefit_supported
    assert ev_mp.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    assert ev_mn.causal_claim_permitted and not ev_mn.dormant_recommended
    assert ev_mn.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL

    # Separate tie-break axes + canonical float storage -> identical serialized output on reversed inputs.
    t_int = _hobs("t-num", "d-num", ref_ok, sel_p=cast(float, 1), life=ho.LessonLifecycleState.ACTIVE, consistent=True)
    t_flt = _hobs("t-num", "d-num", ref_ok, sel_p=1.0, life=ho.LessonLifecycleState.SUSPENDED, consistent=True)
    assert type(t_int.selection_probability) is float
    assert normalize_task_trial((t_int, t_flt))[0].to_dict() == normalize_task_trial((t_flt, t_int))[0].to_dict()
    c_t = _hobs("t-con", "d-con", ref_ok, life=ho.LessonLifecycleState.ACTIVE, consistent=True)
    c_f = _hobs("t-con", "d-con", ref_ok, life=ho.LessonLifecycleState.ACTIVE, consistent=False)
    assert normalize_task_trial((c_t, c_f))[0].to_dict() == normalize_task_trial((c_f, c_t))[0].to_dict()


def test_r23_b_cooldown_window_and_strict_parser_and_policy_parity() -> None:
    """B2-P2-4 / B1-P2-2 / B1-P2-5: O(cooldown) equivalence, strict parser rejections, and policy surfaces."""
    ra, rb = ho.LessonRef("les-ca", 0, 1, _D1), ho.LessonRef("les-cb", 0, 1, _D2)
    cand_a = ho.HoldoutCandidate(ra, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE,
                                 ho.LessonExclusionReason.NONE, 1, 1.0)
    cand_b = dataclasses.replace(cand_a, ref=rb, selector_rank=2, selector_score=0.5)
    for cd in (0, 1, 3):
        sim = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig(
            "pv-cd", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, carryover_cooldown_tasks=cd))
        visit_shows: list[bool] = []
        cd1_non_adjacent_false = False
        for idx in range(12):
            cands = (cand_a,) if idx % 3 != 1 else (cand_b,)
            tid = f"t-{idx}" if idx != 2 else "t-0"
            dig = ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id=tid, principal_id="u1",
                                            repo_id="r1", checkout_id="c1", candidates=cands)
            rec = sim.assign_delivery(ho.DeliveryRequest(
                f"d-{idx}", tid, "u1", "r1", "c1", f"idem-r23-holdout-cd{cd}-{idx}",
                ho.PrepareTaskMode.WORK, cands, dig))
            for a in rec.assignments:
                if a.ref == ra and idx != 2:
                    exp_cd = cd > 0 and any(visit_shows[-cd:])
                    assert a.carryover_detected is exp_cd
                    if cd == 1 and any(visit_shows) and not exp_cd:
                        cd1_non_adjacent_false = True
                    visit_shows.append(a.arm is ho.HoldoutArm.SHOW and a.delivered)
        if cd == 1:
            assert cd1_non_adjacent_false
    bad_raw = {
        "task_id": "t1", "delivery_id": "d1", "seed": 1, "policy_version": "pv-1",
        "policy_mode": "option_i_focal_per_task", "lesson_ref": ra.to_dict(), "arm": "show",
        "delivered": "true", "selection_probability": 1.0, "assignment_probability": 0.5,
        "exposure_evidence": "read_ack", "observation_completeness": "complete", "outcome": "success",
    }
    with pytest.raises(BrainError):
        parse_holdout_observation(bad_raw)
    dto = h_app.build_holdout_report((), deployment_mode=ho.DeploymentMode.MULTI_USER)
    d_map = {d.decision_id: d.recommendation for d in dto.open_decisions}
    assert "allow_uncorrected_peeking" in d_map["D-H8"] and "Manski worst-case bounds" in d_map["D-H9"]
    assert "rate in [0,1]" in d_map["D-H6"] and "inactive_leakage_count=0" in d_map["D-H6"]
    a_map = {d.decision_id: d.policy for d in m_app.DEFAULT_OPEN_POLICY_DECISIONS}
    assert "5-tuple work_ctx" in a_map["A-P1"] and "finite estimate+CI" in a_map["A-P5"]
