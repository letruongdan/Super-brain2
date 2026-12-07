"""Regression tests closing Codex CLI Round-16 AB (P1/P2) and Round-16 Subagent (P2) findings."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout import evaluator as h_eval
from superbrain.domain.measurement.holdout.evaluator import _finalize_lesson_eval

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_D4 = "sha256:" + "4" * 64
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _ik(tag: str) -> str:
    return f"idem-r16-key-{tag:0<4}"


def _req(
    did: str, tid: str, pid: str, repo: str, chk: str, idem: str,
    cands: tuple[ho.HoldoutCandidate, ...], *, mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
) -> ho.DeliveryRequest:
    dig = ho.compute_request_digest(
        mode=mode, task_id=tid, principal_id=pid, repo_id=repo, checkout_id=chk, candidates=cands)
    return ho.DeliveryRequest(
        did, tid, pid, repo, chk, _ik(idem) if mode is ho.PrepareTaskMode.WORK else None, mode, cands, dig)


def _obs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    prob: float = 0.5, consistent: bool = True, delivery_sequence: int | None = None,
) -> ho.HoldoutTrialObservation:
    p_a = prob if arm is ho.HoldoutArm.HOLDOUT else 1.0 - prob
    return ho.HoldoutTrialObservation(
        tid, did, 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, arm, delivered, 1.0, p_a, exp,
        comp, out, in_denominator=in_denom, consistent_with_prior_task_delivery=consistent,
        delivery_sequence=delivery_sequence)
def test_r16_p1_1_per_delivery_redaction_preserves_sibling_delivery_and_checks_patch_target() -> None:
    sk_ep0 = mt.SkillRef("sk-shared", 0, 1, _D1)
    sk_ep1 = mt.SkillRef("sk-shared", 1, 1, _D2)
    sk_open = mt.SkillRef("sk-open", 0, 1, _D3)
    sk_next = mt.SkillRef("sk-next", 0, 2, _D4)
    rd = kern.ResourceDigest("SKILL.md", _D1)
    d1 = mt.SkillDeliveryRecord("d1", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (sk_ep0,), ())
    d2 = mt.SkillDeliveryRecord("d2", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (sk_open,), ("sk-shared",))

    for order in ((d1, d2), (d2, d1)):
        inp = mt.MetricsOracleInput(
            mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
            repo_configs=(mt.RepoObservationConfig("r1"),),
            skill_versions=(mt.SkillVersionMeta(sk_ep0, "fam-x", "v0", "owner", "r0", "h0",
                                                mt.SkillAuthorKind.AGENT),),
            deliveries=order,
            send_receipts=(
                mt.SkillSendReceiptRecord("rc-d1", "d1", "t-same", "u1", "r1", "claude", "linux", sk_ep0,
                                          mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),
                mt.SkillSendReceiptRecord("rc-d2", "d2", "t-same", "u1", "r1", "claude", "linux", sk_ep1,
                                          mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),
                mt.SkillSendReceiptRecord("rc-exp", None, "t-same", "u1", "r1", "claude", "linux", sk_ep1,
                                          mt.ReadMode.EXPLICIT, mt.SendStatus.SERVED_ONLY, (rd,)),
            ),
            read_acks=(mt.SkillReadAckRecord("ack-d1", "rc-d1", "t-same", "u1", sk_ep0, (rd,)),),
            agent_claims=(
                mt.AgentSkillClaimRecord("cl-d1", "t-same", "d1", "r1", "claude", "linux", "u1", sk_ep0),
                mt.AgentSkillClaimRecord("cl-unb", "t-same", None, "r1", "claude", "linux", "u1", sk_ep1),
            ),
            observed_skill_uses=(
                mt.ObservedSkillUseRecord("ob-d1", "t-same", "d1", "r1", "claude", "linux", "u1", sk_ep0,
                                          (rd,), mt.CaptureTier.VERIFIED_HOST, False),
                mt.ObservedSkillUseRecord("ob-unb", "t-same", None, "r1", "claude", "linux", "u1", sk_ep1,
                                          (rd,), mt.CaptureTier.VERIFIED_HOST, True),
            ),
            skill_patches=(
                mt.SkillPatchEventRecord("pat-ok", "t-same", "r1", "claude", "linux", sk_ep0, sk_next,
                                         mt.SkillAuthorKind.AGENT),
                mt.SkillPatchEventRecord("pat-red-tgt", "t-same", "r1", "claude", "linux", sk_open, sk_ep0,
                                         mt.SkillAuthorKind.AGENT),
            ),
            tasks=(), sessions=(), rehearsals=(), invocations=(), approvals=(),
            durability=mt.DurabilityObservation(None),
        )
        res = mt.compute_metrics_oracle(inp)
        by_id = {(s.skill_ref.skill_id, s.skill_ref.revision_epoch): s for s in res.skill_slices}
        assert ("sk-shared", 1) not in by_id
        s0 = by_id[("sk-shared", 0)]
        assert (s0.levels.selected, s0.levels.served, s0.levels.read_ack,
                s0.levels.agent_claimed, s0.levels.observed) == (1, 1, 1, 1, 1)
        assert s0.patches_after_read_ack == 1
        assert by_id[("sk-open", 0)].patches_after_read_ack == 0
        assert by_id[("sk-open", 0)].patches_without_read_ack == 0


def test_r16_p1_2_inactive_exposure_leakage_isolated_from_show_and_inactive_only() -> None:
    ref = ho.LessonRef("les-leak", 0, 1, _D1)
    # Inactive-only with READ_ACK or SERVED_ONLY fails contamination and records leakage=1.
    for bad_exp in (ho.ExposureEvidence.READ_ACK, ho.ExposureEvidence.SERVED_ONLY):
        ev_only = ho.evaluate_holdout_batch((
            _obs("t-only", "d-only", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                 exp=bad_exp, comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
        ), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "inactive_lesson_exposure_recorded" in ev_only.pipeline_violations and len(ev_only.evaluations) == 1
        row = ev_only.evaluations[0]
        assert row.exposure.inactive_leakage_count == 1 and row.exposure.holdout_leakage_count == 0 and (
            row.exposure.holdout_leakage_rate == pytest.approx(0.0)
            and "holdout_contamination" in row.failed_gate_codes)

    # Clean inactive-only lesson emits no evaluations and no violations.
    clean_only = ho.evaluate_holdout_batch((
        _obs("t-c", "d-c", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert clean_only.evaluations == () and clean_only.pipeline_violations == ()

    # SHOW + UNKNOWN paired with multiple INACTIVE + READ_ACK/SERVED_ONLY rows never inflates SHOW coverage.
    ev_mix = ho.evaluate_holdout_batch((
        _obs("t-mix", "d-show", ref, arm=ho.HoldoutArm.SHOW, delivered=True, exp=ho.ExposureEvidence.UNKNOWN),
        _obs("t-mix", "d-in1", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.READ_ACK, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
        _obs("t-mix", "d-in2", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.SERVED_ONLY, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
        _obs("t-h1", "d-h1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_mix.exposure.read_ack.assigned_count == 0 and ev_mix.exposure.unknown.assigned_count == 1
    assert ev_mix.exposure.inactive_leakage_count == 1 and ev_mix.exposure.holdout_leakage_count == 0
    assert "holdout_contamination" in ev_mix.failed_gate_codes

    # Separate inactive task alongside clean randomized tasks also triggers inactive leakage & contamination.
    ev_sep = ho.evaluate_holdout_batch((
        _obs("t-s", "d-s", ref, arm=ho.HoldoutArm.SHOW, delivered=True, exp=ho.ExposureEvidence.READ_ACK),
        _obs("t-h", "d-h", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN),
        _obs("t-sep-in", "d-sep-in", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.SERVED_ONLY, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_sep.exposure.inactive_leakage_count == 1 and ev_sep.exposure.holdout_leakage_rate == 0.0
    assert "holdout_contamination" in ev_sep.failed_gate_codes


def test_r16_p1_3_evaluator_catches_inconsistent_inactive_to_active_and_same_delivery_conflict() -> None:
    ref = ho.LessonRef("les-inc", 0, 1, _D1)
    c_act = (ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON),)
    c_inact = (dataclasses.replace(c_act[0], lifecycle_state=ho.LessonLifecycleState.DORMANT),)
    for mode in (ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        sim = ho.HoldoutSimulator(seed=7, policy=ho.HoldoutPolicyConfig("pv-i", mode, 0.5))
        r1 = sim.assign_delivery(_req("d1", "tf", "p1", "r1", "c1", "i1", c_inact))
        r2 = sim.assign_delivery(_req("d2", "tf", "p1", "r1", "c1", "i2", c_act))
        assert r1.consistent_with_prior_task_delivery and not r2.consistent_with_prior_task_delivery
        a1, a2 = r1.assignments[0], r2.assignments[0]
        obs_bad = (
            _obs("tf", "d1", ref, arm=a1.arm, delivered=a1.delivered, exp=ho.ExposureEvidence.UNKNOWN,
                 comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False,
                 consistent=r1.consistent_with_prior_task_delivery),
            _obs("tf", "d2", ref, arm=a2.arm, delivered=a2.delivered, exp=ho.ExposureEvidence.UNKNOWN,
                 in_denom=a2.in_denominator, consistent=r2.consistent_with_prior_task_delivery))
        ev_bad = ho.evaluate_holdout_batch(obs_bad, deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "inconsistent_task_assignment" in ev_bad.pipeline_violations
        assert not ev_bad.evaluations[0].pipeline_has_valid_assignments
        assert ev_bad.evaluations[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL

    # Permutation invariance for lawful D-H3 SHOW -> INACTIVE (chronological seq=1 < seq=2), vs same-delivery conflict.
    o_show = _obs("t-dh3", "d1", ref, arm=ho.HoldoutArm.SHOW, delivered=True, delivery_sequence=1)
    o_inact = _obs("t-dh3", "d2", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                   exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                   out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, delivery_sequence=2)
    for perm in ((o_show, o_inact), (o_inact, o_show)):
        assert ho.evaluate_holdout_batch(perm, deployment_mode=ho.DeploymentMode.MULTI_USER).pipeline_violations == ()
    same_did = _obs("t-dh3", "d1", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                    exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                    out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False)
    ev_same = ho.evaluate_holdout_batch((o_show, same_did), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert "inconsistent_task_assignment" in ev_same.pipeline_violations


def test_r16_p1_4_discover_checks_task_context_and_inactive_handoff() -> None:
    l1 = ho.HoldoutCandidate(ho.LessonRef("les-d", 0, 1, _D1), ho.CandidateKind.LESSON)
    h_act = ho.HoldoutCandidate(ho.LessonRef("ho-act", 0, 1, _D2), ho.CandidateKind.HANDOFF)
    h_dorm = ho.HoldoutCandidate(ho.LessonRef("ho-q", 0, 1, _D3), ho.CandidateKind.HANDOFF,
                                 lifecycle_state=ho.LessonLifecycleState.QUARANTINED)
    sim = ho.HoldoutSimulator(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-d", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5))

    # First DISCOVER binds task context; subsequent matching DISCOVER/WORK pass and mismatches raise IDENTITY_MISMATCH.
    d_first = sim.assign_delivery(_req("disc-0", "t-new", "p1", "r1", "c1", "k0", (h_act, h_dorm),
                                       mode=ho.PrepareTaskMode.DISCOVER))
    assert d_first.assignments[0].delivered is True and d_first.assignments[1].delivered is False
    for pid, rep, chk in (("p2", "r1", "c1"), ("p1", "r2", "c1"), ("p1", "r1", "c2")):
        with pytest.raises(BrainError) as exc_d:
            sim.assign_delivery(_req("disc-x", "t-new", pid, rep, chk, "k", (h_act,), mode=ho.PrepareTaskMode.DISCOVER))
        assert exc_d.value.code is ErrorCode.IDENTITY_MISMATCH
    sim.assign_delivery(_req("w-lock", "t-new", "p1", "r1", "c1", "wlock1", (l1, h_act)))
    d_ok = sim.assign_delivery(_req("disc-ok", "t-new", "p1", "r1", "c1", "k1", (h_act,),
                                    mode=ho.PrepareTaskMode.DISCOVER))
    assert d_ok.assignments[0].arm is ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER
    for pid, rep, chk in (("p2", "r1", "c1"), ("p1", "r2", "c1"), ("p1", "r1", "c2")):
        with pytest.raises(BrainError) as exc:
            sim.assign_delivery(_req("disc-bad", "t-new", pid, rep, chk, "k2", (h_act,),
                                     mode=ho.PrepareTaskMode.DISCOVER))
        assert exc.value.code is ErrorCode.IDENTITY_MISMATCH


def test_r16_p2_1_extreme_propensity_srm_format_and_true_effect_overflow() -> None:
    tiny_bad = 2.0**-54
    for edge in (tiny_bad, 1.0 - tiny_bad):
        with pytest.raises(BrainError) as e_pol:
            ho.HoldoutPolicyConfig("pv-e", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, edge)
        assert e_pol.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_gate:
            ho.QualityGateConfig(expected_holdout_probability=edge)
        assert e_gate.value.code is ErrorCode.INVALID_INPUT

    tiny = 1e-7
    ref = ho.LessonRef("les-tiny", 0, 1, _D1)
    ev_both = ho.evaluate_holdout_batch(
        (_obs("t1", "d1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN, prob=tiny),
         _obs("t2", "d2", ref, arm=ho.HoldoutArm.SHOW, delivered=True, prob=tiny)),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(expected_holdout_probability=tiny),
    ).evaluations[0]
    assert ev_both.pipeline_has_valid_assignments
    srm_chk = next(c for c in ev_both.quality_checks if c.name == "arm_balance_srm")
    assert ",p=1e-07)" in srm_chk.observed and ",p=0.000)" not in srm_chk.observed

    ev_drift = ho.evaluate_holdout_batch(
        (_obs("t1", "d1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
              exp=ho.ExposureEvidence.UNKNOWN, prob=2e-7),),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(expected_holdout_probability=tiny),
    ).evaluations[0]
    assert ("expected_vs_declared_propensity_mismatch" in ev_drift.failed_gate_codes
            or not ev_drift.pipeline_has_valid_assignments)

    pol = ho.HoldoutPolicyConfig("pv-t", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    for bad_eff in (cast(float, 10**400), float("nan"), float("inf"), cast(float, True)):
        with pytest.raises(BrainError) as e_sim:
            ho.simulate_trial_observations(
                seed=1, policy=pol, lesson_ref=ref, num_tasks=4, baseline_success_rate=0.5, true_effect=bad_eff)
        assert e_sim.value.code is ErrorCode.INVALID_INPUT


def test_r16_p2_2_exact_alpha_boundary_dto_precision_and_metrics_doc_parity() -> None:
    ref = ho.LessonRef("les-alpha", 0, 1, _D1)
    pol = ho.HoldoutPolicyConfig("pv-a", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    obs = ho.simulate_trial_observations(seed=3, policy=pol, lesson_ref=ref, num_tasks=90,
                                         baseline_success_rate=0.25, true_effect=0.55,
                                         read_ack_rate=0.90, served_only_rate=0.05)
    base_ev = ho.evaluate_holdout_batch(obs, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    cfg = ho.QualityGateConfig()
    # Exact alpha = 0.05 permits benefit (CI > 0) and harm (CI < 0); 0.0500001 -> neutral unrounded in DTO JSON.
    pos_at_alpha = _finalize_lesson_eval(base_ev, 0.05, cfg)
    assert (pos_at_alpha.causal_benefit_supported
            and pos_at_alpha.conclusion is ho.CausalConclusion.CAUSAL_BENEFIT_SUPPORTED)
    harm_item = dataclasses.replace(base_ev, itt=dataclasses.replace(
        base_ev.itt, ci_95_low=-0.4, ci_95_high=-0.1, manski_worst_case_low=-0.45, manski_worst_case_high=-0.05))
    harm_at_alpha = _finalize_lesson_eval(harm_item, 0.05, cfg)
    assert (harm_at_alpha.dormant_recommended
            and harm_at_alpha.conclusion is ho.CausalConclusion.CAUSAL_HARM_DORMANT_RECOMMENDED)

    over_ev = _finalize_lesson_eval(base_ev, 0.0500001, cfg)
    assert over_ev.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    touch_ci = _finalize_lesson_eval(
        dataclasses.replace(base_ev, itt=dataclasses.replace(base_ev.itt, ci_95_low=0.0, ci_95_high=0.3)), 0.01, cfg)
    assert touch_ci.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
    dto = h_app.holdout_evaluation_to_dto(ho.HoldoutBatchEvaluation(
        ho.DeploymentMode.MULTI_USER, 1, (over_ev,), 0, 0, 0, 0, 0, ()))
    assert json.loads(dto.to_json())["lessons"][0]["itt"]["adjusted_p_value"] == pytest.approx(0.0500001)

    # Metrics doc verbatim table & Sample C parity.
    doc = (_REPO_ROOT / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(encoding="utf-8")
    mdef = next(d for d in mt.METRIC_DICTIONARY if d.metric_id == "lesson_benefit_holdout")
    row_line = next(ln for ln in doc.splitlines() if ln.startswith("| `lesson_benefit_holdout` |"))
    assert f"`{mdef.filter_conditions}`" in row_line
    after_c = doc.split("### Sample C:", 1)[1]
    sample_c_json = after_c.split("```json\n", 1)[1].split("\n```", 1)[0]
    fix = json.loads((_REPO_ROOT / "tests" / "fixtures" / "sp6" / "metrics" / "jev_cost_approvals_durability.json")
                     .read_text(encoding="utf-8"))
    live_report = m_app.build_sp6_metrics_report_from_dict(cast(Mapping[str, JsonValue], fix["oracle_input"]))
    assert json.loads(sample_c_json) == json.loads(live_report.to_json())


def test_r16_p2_3_num_hypotheses_tested_matches_bh_family() -> None:
    l_two = ho.LessonRef("les-two", 0, 1, _D1)
    l_show = ho.LessonRef("les-show", 0, 1, _D2)
    l_miss = ho.LessonRef("les-miss", 0, 1, _D3)
    batch = ho.evaluate_holdout_batch((
        _obs("t1", "d1", l_two, arm=ho.HoldoutArm.SHOW, delivered=True),
        _obs("t2", "d2", l_two, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN),
        _obs("t3", "d3", l_show, arm=ho.HoldoutArm.SHOW, delivered=True),
        _obs("t4", "d4", l_miss, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN,
             comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert len(batch.evaluations) == 3 and batch.num_hypotheses_tested == 1
    assert h_app.holdout_evaluation_to_dto(batch).num_hypotheses_tested == 1
    no_p = ho.evaluate_holdout_batch((_obs("t3", "d3", l_show, arm=ho.HoldoutArm.SHOW, delivered=True),),
                                     deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert len(no_p.evaluations) == 1 and no_p.num_hypotheses_tested == 0


def test_r16_p2_4_holdout_per_case_open_policy_decisions_exact_parity() -> None:
    expected = {
        "option_comparison_multi_lesson_multi_delivery.json": {
            "top_rank_focal_vs_independent": {"D-H1", "D-H2", "D-H3"},
            "uniform_focal_vs_independent": {"D-H1", "D-H2", "D-H3"},
        },
        "causal_gates_positive_and_negative_twins.json": {
            "positive_causal_benefit_twin": {"D-H6", "D-H10"},
            "negative_critical_high_missingness_with_ge30_per_arm": {"D-H6"},
            "negative_critical_arm_imbalance_srm_with_ge30_per_arm": {"D-H6"},
            "negative_critical_low_read_ack_high_served_only": {"D-H6"},
            "negative_critical_carryover_and_peeking_violation": {"D-H6", "D-H8"},
            "negative_q7_single_user_deferred": {"D-H10"},
            "negative_insufficient_sample_floor_29_per_arm": {"D-H6"},
            "positive_causal_harm_dormant_twin": {"D-H9"},
            "negative_harm_blocked_by_quality_gate": {"D-H6", "D-H9"},
        },
        "edge_invariants_restore_epoch_and_dedup.json": {
            "restore_epoch_isolation_dedup_oow_exclusions": {"D-H4"},
            "negative_inconsistent_task_arm_across_deliveries": {"D-H3"},
            "negative_excluded_lesson_put_in_holdout": {"D-H2"},
            "bh_multiplicity_controls_borderline_raw_p": {"D-H8"},
        },
    }
    hdir = _REPO_ROOT / "tests" / "fixtures" / "sp6" / "holdout"
    for fname, exp_cases in expected.items():
        data = json.loads((hdir / fname).read_text(encoding="utf-8"))
        cids = [c["case_id"] for c in data["cases"]]
        assert len(cids) == len(set(cids))
        assert {c["case_id"]: set(c["open_policy_decisions"]) for c in data["cases"]} == exp_cases


def _m_inp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...], rcpts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    claims: tuple[mt.AgentSkillClaimRecord, ...] = (), obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), deliveries, rcpts, (), claims, obs, patches,
        (), (), (), (), (), mt.DurabilityObservation(None))


def test_r17_p2_1_redacted_task_blocks_unnominated_local_obs_and_discover_redactions() -> None:
    sk0, sk1 = mt.SkillRef("sk-shared", 0, 1, _D1), mt.SkillRef("sk-shared", 1, 2, _D2)
    sk_clean, sk_disc = mt.SkillRef("sk-clean", 0, 1, _D3), mt.SkillRef("sk-disc", 0, 1, _D4)
    rd = kern.ResourceDigest("SKILL.md", _D1)
    d1 = mt.SkillDeliveryRecord("d1", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (sk0,), ())
    d2 = mt.SkillDeliveryRecord("d2", "t-same", "work", "r1", "claude", "linux", "u1",
                                kern.SelectorPath.RULES, (), ("sk-shared",))
    d_oth = mt.SkillDeliveryRecord("d-other", "t-other", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (sk1,), ())
    d_disc = mt.SkillDeliveryRecord("d-disc", "t-disc", "discover", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (), ("sk-disc",))
    res = mt.compute_metrics_oracle(_m_inp(
        (d1, d2, d_oth, d_disc),
        rcpts=(mt.SkillSendReceiptRecord("rc-disc", None, "t-disc", "u1", "r1", "claude", "linux", sk_disc,
                                        mt.ReadMode.EXPLICIT, mt.SendStatus.SERVED_ONLY, (rd,)),
               mt.SkillSendReceiptRecord("rc-clean", None, "t-clean", "u1", "r1", "claude", "linux", sk_clean,
                                         mt.ReadMode.EXPLICIT, mt.SendStatus.SERVED_ONLY, (rd,))),
        claims=(mt.AgentSkillClaimRecord("cl-disc", "t-disc", None, "r1", "claude", "linux", "u1", sk_disc),
                mt.AgentSkillClaimRecord("cl-clean", "t-clean", None, "r1", "claude", "linux", "u1", sk_clean)),
        obs=(mt.ObservedSkillUseRecord("ob-loc-0", "t-same", "d1", "r1", "claude", "linux", "u1",
                                       sk0, (rd,), mt.CaptureTier.VERIFIED_HOST, True),
             mt.ObservedSkillUseRecord("ob-loc-1", "t-same", "d1", "r1", "claude", "linux", "u1",
                                       sk1, (rd,), mt.CaptureTier.VERIFIED_HOST, True),
             mt.ObservedSkillUseRecord("ob-unnom", "t-same", "d1", "r1", "claude", "linux", "u1",
                                       sk1, (rd,), mt.CaptureTier.VERIFIED_HOST, False),
             mt.ObservedSkillUseRecord("ob-miss", "t-same", "d-missing", "r1", "claude", "linux", "u1",
                                       sk1, (rd,), mt.CaptureTier.VERIFIED_HOST, False),
             mt.ObservedSkillUseRecord("ob-xtask", "t-same", "d-other", "r1", "claude", "linux", "u1",
                                       sk1, (rd,), mt.CaptureTier.VERIFIED_HOST, False),
             mt.ObservedSkillUseRecord("ob-disc", "t-disc", None, "r1", "claude", "linux", "u1",
                                       sk_disc, (rd,), mt.CaptureTier.VERIFIED_HOST, True),
             mt.ObservedSkillUseRecord("ob-clean", "t-clean", None, "r1", "claude", "linux", "u1",
                                       sk_clean, (rd,), mt.CaptureTier.VERIFIED_HOST, True)),
        patches=(mt.SkillPatchEventRecord("pa-disc", "t-disc", "r1", "claude", "linux", sk_disc, sk_clean,
                                          mt.SkillAuthorKind.AGENT),
                 mt.SkillPatchEventRecord("pa-clean", "t-clean", "r1", "claude", "linux", sk_clean, sk0,
                                          mt.SkillAuthorKind.AGENT))))
    by_id = {(s.skill_ref.skill_id, s.skill_ref.revision_epoch): s for s in res.skill_slices}
    assert (by_id[("sk-shared", 0)].unattributed_local_digest_match_count
            == by_id[("sk-shared", 1)].unattributed_local_digest_match_count == 0)
    assert by_id[("sk-disc", 0)].explicit_served_count == 1 and by_id[("sk-disc", 0)].levels.agent_claimed == 0
    assert (res.funnel_audit.unattributed_local_digest_match_count == 2
            and res.funnel_audit.invalid_send_receipt_count == 0 and res.funnel_audit.unverified_observed_count == 5
            and by_id[("sk-clean", 0)].unattributed_local_digest_match_count == 1)


def test_r17_p2_2_simulator_inactive_irreversible_and_evaluator_non_rand_delivery_conflicts() -> None:
    ref_a = ho.LessonRef("les-a", 0, 1, _D1)
    act = ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON)
    inact = ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON, lifecycle_state=ho.LessonLifecycleState.DORMANT)
    excl = ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON, exclusion_reason=ho.LessonExclusionReason.SAFETY)
    for mode in (ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        sim = ho.HoldoutSimulator(seed=7, policy=ho.HoldoutPolicyConfig("pv-1", mode, 0.5))
        sim.assign_delivery(_req("d1", "t-seq", "u1", "r1", "c1", "k1", (act,)))
        r2 = sim.assign_delivery(_req("d2", "t-seq", "u1", "r1", "c1", "k2", (inact,)))
        r3 = sim.assign_delivery(_req("d3", "t-seq", "u1", "r1", "c1", "k3", (act,)))
        assert r2.consistent_with_prior_task_delivery and not r3.consistent_with_prior_task_delivery
        sim_ok = ho.HoldoutSimulator(seed=7, policy=ho.HoldoutPolicyConfig("pv-1", mode, 0.5))
        s1 = sim_ok.assign_delivery(_req("d1", "t-ok", "u1", "r1", "c1", "k1", (act,)))
        s2 = sim_ok.assign_delivery(_req("d2", "t-ok", "u1", "r1", "c1", "k2", (inact,)))
        s3 = sim_ok.assign_delivery(_req("d3", "t-ok", "u1", "r1", "c1", "k3", (inact,)))
        assert s1.consistent_with_prior_task_delivery and s2.consistent_with_prior_task_delivery and (
            s3.consistent_with_prior_task_delivery)
        res_bad = ho.run_policy_stream(
            seed=7, policy=ho.HoldoutPolicyConfig("pv-1", mode, 0.5),
            requests=(_req("d1", "t-bad", "u1", "r1", "c1", "s1", (act,)),
                      _req("d2", "t-bad", "u1", "r1", "c1", "s2", (excl,)),
                      _req("d3", "t-bad", "u1", "r1", "c1", "s3", (act,))))
        assert not res_bad.multi_delivery_consistent

    inact_row = _obs("tx", "dx", ref_a, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                     exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                     out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, prob=0.0)
    base60 = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref_a, num_tasks=80, baseline_success_rate=0.25, true_effect=0.5,
        read_ack_rate=0.9, served_only_rate=0.05)
    for other_row in (
        _obs("tx", "dx", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, prob=0.0),
        dataclasses.replace(_obs("tx", "dx", ref_a, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, in_denom=False, prob=0.0),
                            is_excluded=True),
        dataclasses.replace(_obs("tx", "dx", ref_a, arm=ho.HoldoutArm.NOT_ELIGIBLE_SKILL, in_denom=False, prob=0.0),
                            candidate_kind=ho.CandidateKind.SKILL),
        dataclasses.replace(_obs("tx", "dx", ref_a, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                                 delivered=False, exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, prob=0.0),
                            prepare_task_mode=ho.PrepareTaskMode.DISCOVER)):
        ev_solo = ho.evaluate_holdout_batch((inact_row, other_row), deployment_mode=ho.DeploymentMode.MULTI_USER)
        ev_mix = ho.evaluate_holdout_batch((*base60, inact_row, other_row),
                                           deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert ev_solo.pipeline_violations == ("inconsistent_task_assignment",) and not (
            ev_mix.evaluations[0].pipeline_has_valid_assignments) and (
                ev_mix.evaluations[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL)
    ev_nr = ho.evaluate_holdout_batch((
        _obs("tx", "dx", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, prob=0.0),
        dataclasses.replace(_obs("tx", "dx", ref_a, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, in_denom=False, prob=0.0),
                            is_excluded=True),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_nr.pipeline_violations == ("inconsistent_task_assignment",)
    ev_clean = ho.evaluate_holdout_batch((
        *base60, _obs("tx", "da", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, prob=0.0),
        dataclasses.replace(_obs("tx", "db", ref_a, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                                 delivered=False, exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, prob=0.0),
                            prepare_task_mode=ho.PrepareTaskMode.DISCOVER),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_clean.evaluations[0].evidence_label is ho.EvidenceLabel.CAUSAL


def test_r17_p2_3_domain_and_dto_to_dict_preserve_decision_boundary_precision() -> None:
    ref = ho.LessonRef("les-prec", 0, 1, _D1)
    pol = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    obs = ho.simulate_trial_observations(seed=3, policy=pol, lesson_ref=ref, num_tasks=90,
                                         baseline_success_rate=0.25, true_effect=0.55,
                                         read_ack_rate=0.90, served_only_rate=0.05)
    base_ev = ho.evaluate_holdout_batch(obs, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    tiny_itt = dataclasses.replace(
        base_ev.itt, ci_95_low=1e-7, ci_95_high=-1e-7, raw_p_value=1e-7, adjusted_p_value=0.0500001)
    tiny_tier = dataclasses.replace(base_ev.exposure.read_ack, success_rate=1e-7, coverage_within_show=0.5000001)
    tiny_exp = dataclasses.replace(base_ev.exposure, read_ack=tiny_tier, holdout_leakage_rate=1e-7)
    tiny_diag = h_eval.SecondaryDiagnostics(40, 1e-7, 40, 1e-7, 40, 1e-7, 40, 1e-7)
    edge_ev = _finalize_lesson_eval(
        dataclasses.replace(base_ev, itt=tiny_itt, exposure=tiny_exp, secondary_diagnostics=tiny_diag),
        0.0500001, ho.QualityGateConfig())
    batch = h_eval.HoldoutBatchEvaluation(ho.DeploymentMode.MULTI_USER, 1, (edge_ev,), 0, 0, 0, 0, 0, ())
    dom_ev_dict = edge_ev.to_dict()
    dom_itt = cast(dict[str, JsonValue], dom_ev_dict["itt"])
    assert dom_itt["adjusted_p_value"] == pytest.approx(0.0500001) and dom_itt["adjusted_p_value"] != 0.05
    assert dom_itt["ci_95_low"] == pytest.approx(1e-7) and dom_itt["ci_95_high"] == pytest.approx(-1e-7)
    assert dom_itt["raw_p_value"] == pytest.approx(1e-7)
    assert cast(dict[str, JsonValue], dom_ev_dict["exposure"])["holdout_leakage_rate"] == pytest.approx(1e-7)
    dto_ev_dict = cast(list[dict[str, JsonValue]], h_app.holdout_evaluation_to_dto(batch).to_dict()["lessons"])[0]
    for sec in ("itt", "exposure", "secondary_diagnostics"):
        assert dto_ev_dict[sec] == dom_ev_dict[sec]
    assert cast(dict[str, JsonValue], dom_ev_dict["secondary_diagnostics"])["show_repeat_error_rate"] == pytest.approx(
        1e-7) and cast(dict[str, JsonValue], dto_ev_dict["secondary_diagnostics"])[
            "show_repeat_error_rate"] == pytest.approx(1e-7)
