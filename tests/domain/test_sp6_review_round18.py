"""Regression tests closing Round-18 subagent P2 findings across metrics redaction and holdout evaluation."""

from __future__ import annotations

import dataclasses

from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_D4 = "sha256:" + "4" * 64


def _obs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    in_denom: bool = True, pv: str = "pv-1", mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    seed: int = 1, s_prob: float = 1.0, a_prob: float = 0.5, deliv_seq: int | None = None,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, mode, ref, arm, delivered, s_prob, a_prob, exp,
        ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS,
        in_denominator=in_denom, delivery_sequence=deliv_seq)


def _m_inp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...],
    *,
    rcpts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    claims: tuple[mt.AgentSkillClaimRecord, ...] = (),
    obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), deliveries, rcpts, (), claims, obs, (),
        (), (), (), (), (), mt.DurabilityObservation(None))


def test_r18_p2_1_cross_task_redacted_delivery_id_blocked_across_work_and_discover() -> None:
    sk_sec = mt.SkillRef("sk-sec", 0, 1, _D1)
    sk0 = mt.SkillRef("sk-shared", 0, 1, _D2)
    sk_ok = mt.SkillRef("sk-ok", 0, 1, _D3)
    rd = kern.ResourceDigest("SKILL.md", _D1)

    for deliv_mode in ("work", "discover"):
        d_other = mt.SkillDeliveryRecord("d-other", "t-other", deliv_mode, "r1", "claude", "linux", "u1",
                                         kern.SelectorPath.RULES, (), ("sk-sec",))
        for local_flag in (False, True):
            rcpt_x = mt.SkillSendReceiptRecord("rc-x", "d-other", "t-clean", "u1", "r1", "claude", "linux", sk_sec,
                                               mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,))
            clm_x = mt.AgentSkillClaimRecord("cl-x", "t-clean", "d-other", "r1", "claude", "linux", "u1", sk_sec)
            obs_x = mt.ObservedSkillUseRecord("ob-x", "t-clean", "d-other", "r1", "claude", "linux", "u1",
                                              sk_sec, (rd,), mt.CaptureTier.VERIFIED_HOST, local_flag)
            res = mt.compute_metrics_oracle(_m_inp((d_other,), rcpts=(rcpt_x,), claims=(clm_x,), obs=(obs_x,)))
            assert res.funnel_audit.invalid_send_receipt_count == 1
            assert (res.skill_slices[0].levels.agent_claimed, res.skill_slices[0].levels.served,
                    res.skill_slices[0].levels.observed) == (0, 0, 0)
            assert res.skill_slices[0].unattributed_local_digest_match_count == 1
            assert res.funnel_audit.unverified_observed_count == 0
            d_same_red = mt.SkillDeliveryRecord("d-clean-red", "t-clean", "work", "r1", "claude", "linux", "u1",
                                                kern.SelectorPath.RULES, (), ("sk-sec",))
            inp_red = _m_inp((d_other, d_same_red), rcpts=(rcpt_x,), claims=(clm_x,), obs=(obs_x,))
            res_red = mt.compute_metrics_oracle(inp_red)
            assert res_red.skill_slices == ()
            assert res_red.funnel_audit.unverified_observed_count == 1
            assert res_red.funnel_audit.invalid_send_receipt_count == 1
            assert '"sk-sec"' not in m_app.build_sp6_metrics_report(inp_red).to_json()

    # Positive twin: same task `t-same` preserves valid nomination on `d1` while `d2` redacts `sk-shared`.
    d1 = mt.SkillDeliveryRecord("d1", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (sk0,), ())
    d2 = mt.SkillDeliveryRecord("d2", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (sk_ok,), ("sk-shared",))
    res_pos = mt.compute_metrics_oracle(_m_inp(
        (d1, d2),
        rcpts=(mt.SkillSendReceiptRecord("rc-d1", "d1", "t-same", "u1", "r1", "claude", "linux", sk0,
                                        mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),),
        obs=(mt.ObservedSkillUseRecord("ob-d1", "t-same", "d1", "r1", "claude", "linux", "u1",
                                       sk0, (rd,), mt.CaptureTier.VERIFIED_HOST, False),),
    ))
    by_id = {s.skill_ref.skill_id: s for s in res_pos.skill_slices}
    assert by_id["sk-shared"].levels.observed == 1 and res_pos.funnel_audit.unverified_observed_count == 0


def test_r18_p2_2_batch_delivery_task_uniqueness_non_rand_dups_and_work_bucket_conflicts() -> None:
    ref_a = ho.LessonRef("les-a", 0, 1, _D1)
    ref_b = ho.LessonRef("les-b", 0, 1, _D4)
    base60 = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref_a, num_tasks=80, baseline_success_rate=0.25, true_effect=0.5,
        read_ack_rate=0.9, served_only_rate=0.05)

    # 1. Same (lesson_ref, delivery_id) across distinct task_ids + HOLDOUT vs SHOW conflict.
    same_did_xtask = (
        _obs("t1", "dx", ref_a, arm=ho.HoldoutArm.SHOW, delivered=True, a_prob=0.5),
        _obs("t2", "dx", ref_a, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, a_prob=0.5),
    )
    ev_a = ho.evaluate_holdout_batch(same_did_xtask, deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert {"inconsistent_task_assignment", "holdout_item_delivered"} <= set(ev_a.pipeline_violations)
    ev_a_mix = ho.evaluate_holdout_batch((*base60, *same_did_xtask), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert not ev_a_mix.evaluations[0].pipeline_has_valid_assignments
    assert ev_a_mix.evaluations[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL

    # 2. Same delivery_id across distinct task_ids on DIFFERENT lesson_refs fails both lessons.
    ev_diff_ref = ho.evaluate_holdout_batch((
        _obs("t1", "dx", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, a_prob=1.0),
        _obs("t2", "dx", ref_b, arm=ho.HoldoutArm.SHOW, in_denom=False, a_prob=1.0),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert "inconsistent_task_assignment" in ev_diff_ref.pipeline_violations
    assert {e.lesson_ref for e in ev_diff_ref.evaluations} == {ref_a, ref_b}
    assert all(not e.pipeline_has_valid_assignments for e in ev_diff_ref.evaluations)

    # 3. Non-randomized duplicates on (lesson_ref, delivery_id): exact replay clean vs field conflicts fail.
    nf_row = _obs("tx", "dx", ref_a, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=False, a_prob=1.0)
    ev_dup_ok = ho.evaluate_holdout_batch((*base60, nf_row, nf_row), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_dup_ok.pipeline_violations == () and ev_dup_ok.evaluations[0].evidence_label is ho.EvidenceLabel.CAUSAL

    for bad_dup, exp_code in (
        (dataclasses.replace(nf_row, delivered=False), "inconsistent_task_assignment"),
        (dataclasses.replace(nf_row, policy_version="pv-2"), "inconsistent_task_assignment"),
        (dataclasses.replace(nf_row, policy_mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON),
         "inconsistent_task_assignment"),
        (dataclasses.replace(nf_row, seed=99), "inconsistent_task_assignment"),
        (dataclasses.replace(nf_row, selection_probability=0.25), "inconsistent_task_propensity"),
        (dataclasses.replace(nf_row, assignment_probability=0.25), "inconsistent_task_propensity"),
    ):
        ev_bad = ho.evaluate_holdout_batch((nf_row, bad_dup), deployment_mode=ho.DeploymentMode.MULTI_USER)
        ev_bad_mix = ho.evaluate_holdout_batch(
            (*base60, nf_row, bad_dup), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert exp_code in ev_bad.pipeline_violations
        assert not ev_bad_mix.evaluations[0].pipeline_has_valid_assignments
        assert ev_bad_mix.evaluations[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL

    # 4. Cross-delivery incompatible work buckets {non_focal, excluded, skill} on same (lesson_ref, task_id).
    excl_row = dataclasses.replace(
        _obs("tx", "d-excl", ref_a, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, in_denom=False), is_excluded=True)
    skill_row = dataclasses.replace(
        _obs("tx", "d-sk", ref_a, arm=ho.HoldoutArm.NOT_ELIGIBLE_SKILL, in_denom=False),
        candidate_kind=ho.CandidateKind.SKILL)
    for r1, r2 in ((_obs("tx", "d-nf", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, a_prob=1.0), excl_row),
                   (_obs("tx", "d-nf", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, a_prob=1.0), skill_row),
                   (excl_row, skill_row)):
        ev_wb = ho.evaluate_holdout_batch((r1, r2), deployment_mode=ho.DeploymentMode.MULTI_USER)
        ev_wb_mix = ho.evaluate_holdout_batch((*base60, r1, r2), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert ev_wb.pipeline_violations == ("inconsistent_task_assignment",)
        assert not ev_wb_mix.evaluations[0].pipeline_has_valid_assignments
        assert ev_wb_mix.evaluations[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL

    # 5. Lawful positive twins: non_focal+discover, D-H3 inactive, Option(ii) same (tx, da) across distinct lessons.
    inact_ok = dataclasses.replace(
        _obs("tx", "d-inact", ref_a, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, deliv_seq=3),
        observation_completeness=ho.ObservationCompleteness.MISSING, outcome=ho.TaskOutcomeValue.UNKNOWN)
    disc_ok = dataclasses.replace(
        _obs("tx", "db", ref_a, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, deliv_seq=2),
        prepare_task_mode=ho.PrepareTaskMode.DISCOVER)
    ev_pos = ho.evaluate_holdout_batch(
        (*base60, _obs("tx", "da", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, deliv_seq=1, a_prob=1.0),
         disc_ok, inact_ok),
        deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_pos.pipeline_violations == () and ev_pos.evaluations[0].evidence_label is ho.EvidenceLabel.CAUSAL
    ev_shared_opt2 = ho.evaluate_holdout_batch((
        _obs("tx", "da", ref_a, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON),
        _obs("tx", "da", ref_b, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_shared_opt2.pipeline_violations == ()
