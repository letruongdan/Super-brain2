"""Regression tests closing all Round-20 Stream A & Stream B independent review findings."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout._classify import format_probability_or_rate, normalize_task_trial

_REPO_ROOT = Path(__file__).resolve().parents[2]
_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_D4 = "sha256:" + "4" * 64


def _m_inp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...], *,
    rcpts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    claims: tuple[mt.AgentSkillClaimRecord, ...] = (),
    obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
    lessons: tuple[mt.LessonBenefitInput, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        spec_path=mt.PINNED_SPEC_PATH, spec_sha256=mt.PINNED_SPEC_SHA256, base_commit=mt.PINNED_BASE_COMMIT,
        repo_configs=(mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), skill_versions=(),
        deliveries=deliveries, send_receipts=rcpts, read_acks=(), agent_claims=claims, observed_skill_uses=obs,
        skill_patches=patches, tasks=(), sessions=(), rehearsals=(), invocations=(), approvals=(),
        durability=mt.DurabilityObservation(None), lesson_benefits=lessons)


def _obs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    s_prob: float = 1.0, a_prob: float = 0.5, pv: str = "pv-1",
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    seed: int = 1, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    prep: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, deliv_seq: int | None = None,
    lifecycle: ho.LessonLifecycleState | None = None, excluded: bool = False,
    win: bool = True, rep: bool | None = None, usr: bool | None = None,
    focal_strategy: ho.FocalSelectionStrategy | None = None,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, mode, ref, arm, delivered, s_prob, a_prob, exp, comp, out,
        repeat_error=rep, user_correction=usr, within_outcome_window=win,
        in_denominator=in_denom, is_excluded=excluded, candidate_kind=kind,
        prepare_task_mode=prep, delivery_sequence=deliv_seq, lifecycle_state=lifecycle,
        focal_strategy=focal_strategy)


def _req(
    did: str, tid: str, pid: str, chk: str, idem: str, cands: tuple[ho.HoldoutCandidate, ...],
    *, mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
) -> ho.DeliveryRequest:
    dig = ho.compute_request_digest(
        mode=mode, task_id=tid, principal_id=pid, repo_id="r1", checkout_id=chk, candidates=cands)
    return ho.DeliveryRequest(
        did, tid, pid, "r1", chk, f"idem-r20-{idem:0<8}" if mode is ho.PrepareTaskMode.WORK else None,
        mode, cands, dig)


def test_r20_ab_p1_1_lesson_benefit_contradiction_and_fixture_durability() -> None:
    """AB-R20-P1-1: forbid quality_gates_passed=True with failure_reasons; isolate control_n<30 in fixture."""
    with pytest.raises(BrainError) as exc_bi:
        mt.LessonBenefitInput("les-bad", 0, 1, _D1, 35, 35, 0.2, 0.4, 0.3, 0.1, 0.5, True, ("control_n_below_30",))
    assert exc_bi.value.code is ErrorCode.INVALID_INPUT

    # Defense-in-depth inside _compute_lessons even if post-init were bypassed via object.__setattr__.
    bypassed = mt.LessonBenefitInput("les-byp", 0, 1, _D1, 35, 35, 0.2, 0.4, 0.3, 0.1, 0.5, True, (), "multi_user")
    object.__setattr__(bypassed, "failure_reasons", ("tampered_gate",))
    for fn in (
        lambda: mt.compute_metrics_oracle(_m_inp((), lessons=(bypassed,))),
        lambda: m_app.build_sp6_metrics_report(_m_inp((), lessons=(bypassed,))),
    ):
        with pytest.raises(BrainError) as exc_byp:
            fn()
        assert exc_byp.value.code is ErrorCode.INVALID_INPUT
    neut = mt.LessonBenefitInput("les-n", 0, 1, _D1, 35, 35, 0.2, 0.2, 0.0, -0.1, 0.0, True, (), "multi_user")
    neut_row = m_app.build_sp6_metrics_report(_m_inp((), lessons=(neut,))).lesson_benefits[0]
    assert neut_row.claim_label == "nhân quả" and neut_row.status == "ok"

    # JEV/cost fixture lesson-small-n isolates control_n=29 < 30 without contradictory failure_reasons.
    fix = json.loads((_REPO_ROOT / "tests" / "fixtures" / "sp6" / "metrics" / "jev_cost_approvals_durability.json")
                     .read_text(encoding="utf-8"))
    raw_items = cast(list[dict[str, JsonValue]], fix["oracle_input"]["lesson_benefits"])
    small_n = next(x for x in raw_items if x["lesson_id"] == "lesson-small-n")
    assert small_n["quality_gates_passed"] is True and small_n["failure_reasons"] == []
    rep = m_app.build_sp6_metrics_report_from_dict(cast(dict[str, JsonValue], fix["oracle_input"]))
    dto_small = next(row for row in rep.lesson_benefits if row.lesson_id == "lesson-small-n")
    assert dto_small.claim_label == "tương quan" and dto_small.control_n == 29


def test_r20_ab_p2_1_unlinked_claim_work_vs_discover_and_multi_axis_nominations() -> None:
    """AB-R20-P2-1 / M8: exclude unlinked discover claims; count work/mixed; enforce 5-tuple nomination axes."""
    sk0, sk1 = mt.SkillRef("sk-1", 0, 1, _D1), mt.SkillRef("sk-1-v2", 0, 2, _D2)
    rd = kern.ResourceDigest("SKILL.md", _D1)
    d_work = mt.SkillDeliveryRecord("dw-1", "t-work", "work", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (sk0,), ())
    d_disc = mt.SkillDeliveryRecord("dd-1", "t-disc", "discover", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (), ())
    d_mix_d = mt.SkillDeliveryRecord("dm-d", "t-mix", "discover", "r1", "claude", "linux", "u1",
                                     kern.SelectorPath.RULES, (), ())
    d_mix_w = mt.SkillDeliveryRecord("dm-w", "t-mix", "work", "r1", "claude", "linux", "u1",
                                     kern.SelectorPath.RULES, (sk0,), ())

    # Discover-only unlinked claim is excluded from work rate; WORK-only & mixed discover+work count cleanly.
    c_disc = mt.AgentSkillClaimRecord("cl-d", "t-disc", None, "r1", "claude", "linux", "u1", sk0)
    res_cd = mt.compute_metrics_oracle(_m_inp((d_work, d_disc), claims=(c_disc,)))
    assert res_cd.skill_slices[0].levels.agent_claimed == 0

    for delivs, tid in (((d_work,), "t-work"), ((d_mix_d, d_mix_w), "t-mix")):
        c_unlinked = mt.AgentSkillClaimRecord("cl-w", tid, None, "r1", "claude", "linux", "u1", sk0)
        res_cl = mt.compute_metrics_oracle(_m_inp(delivs, claims=(c_unlinked,)))
        assert res_cl.skill_slices[0].levels.agent_claimed == 1

    # Multi-axis 5-tuple checks (M8): mismatching ONLY repo_id, ONLY harness_id, or ONLY os_name must fail.
    base_rc = mt.SkillSendReceiptRecord("rc-base", "dw-1", "t-work", "u1", "r1", "claude", "linux", sk0,
                                        mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,))
    base_ob = mt.ObservedSkillUseRecord("ob-base", "t-work", "dw-1", "r1", "claude", "linux", "u1",
                                        sk0, (rd,), mt.CaptureTier.VERIFIED_HOST)
    d_red = mt.SkillDeliveryRecord("d-red", "t-work", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (), ("sk-1",))
    base_pt = mt.SkillPatchEventRecord("p-base", "t-work", "r1", "claude", "linux", sk0, sk1, mt.SkillAuthorKind.AGENT)
    for idx, (bad_rc, bad_ob, bad_pt) in enumerate((
        (dataclasses.replace(base_rc, repo_id="r2"), dataclasses.replace(base_ob, repo_id="r2"),
         dataclasses.replace(base_pt, repo_id="r2")),
        (dataclasses.replace(base_rc, harness_id="codex"), dataclasses.replace(base_ob, harness_id="codex"),
         dataclasses.replace(base_pt, harness_id="codex")),
        (dataclasses.replace(base_rc, os_name="windows"), dataclasses.replace(base_ob, os_name="windows"),
         dataclasses.replace(base_pt, os_name="windows")),
    )):
        d_red_ctx = dataclasses.replace(d_red, delivery_id=f"d-red-{idx}", repo_id=bad_pt.repo_id,
                                        harness_id=bad_pt.harness_id, os_name=bad_pt.os_name)
        res_rc = mt.compute_metrics_oracle(_m_inp((d_work,), rcpts=(bad_rc,)))
        assert res_rc.funnel_audit.invalid_send_receipt_count == 1
        res_ob = mt.compute_metrics_oracle(_m_inp((d_work,), obs=(bad_ob,)))
        assert res_ob.funnel_audit.unattributed_local_digest_match_count == 1
        assert all(s.levels.observed == 0 for s in res_ob.skill_slices)
        res_pt = mt.compute_metrics_oracle(_m_inp((d_work, d_red_ctx), patches=(bad_pt,)))
        assert (bad_pt.repo_id, bad_pt.harness_id, bad_pt.os_name) not in {
            (s.repo_id, s.harness_id, s.os_name) for s in res_pt.skill_slices
        }

    # Positive twin when all axes match cleanly.
    res_ok = mt.compute_metrics_oracle(_m_inp((d_work, d_red), rcpts=(base_rc,), obs=(base_ob,), patches=(base_pt,)))
    assert res_ok.funnel_audit.invalid_send_receipt_count == 0
    assert res_ok.funnel_audit.unverified_observed_count == 0 and res_ok.skill_slices[0].levels.observed == 1
    assert res_ok.skill_slices[0].patches_without_read_ack == 1


def test_r20_b_p1_leakage_gate_config_delivered_holdout_and_rate_fmt() -> None:
    """B1-P1-1 / B2-P1-2 / 75054a70-P2-1: zero leakage gate floor, delivered UNKNOWN holdout, near-1 formatting."""
    for bad_rate in (0.01, -0.05):
        with pytest.raises(BrainError) as exc_q:
            ho.QualityGateConfig(max_holdout_exposure_leakage_rate=bad_rate)
        assert exc_q.value.code is ErrorCode.INVALID_INPUT

    ref = ho.LessonRef("les-leak", 0, 1, _D1)
    base = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref, num_tasks=80, baseline_success_rate=0.25, true_effect=0.55,
        read_ack_rate=0.9, served_only_rate=0.05)
    leak_row = _obs("t-leak", "d-leak", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=True,
                    exp=ho.ExposureEvidence.UNKNOWN, deliv_seq=1)
    ev = ho.evaluate_holdout_batch((*base, leak_row), deployment_mode=ho.DeploymentMode.MULTI_USER)
    le = ev.evaluations[0]
    assert le.exposure.holdout_leakage_count == 1
    assert any(c.name == "holdout_contamination" and not c.passed for c in le.quality_checks)
    assert le.evidence_label is ho.EvidenceLabel.CORRELATIONAL and not le.causal_claim_permitted

    near_one = format_probability_or_rate(1.0 - 1e-13, decimals=6)
    assert near_one != "1" and near_one.startswith("0.999999999999") and float(near_one) < 1.0


def test_r20_b_p1_inactive_chronology_dup_seq_and_work_partial_conflict() -> None:
    """B1-P1-3 / B2-P1-1 / 75054a70-P2-2: inactive chronology on rand & non-rand WORK, dup seq, partial conflict."""
    ref_a, ref_b = ho.LessonRef("les-a", 0, 1, _D1), ho.LessonRef("les-b", 0, 1, _D2)
    base = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref_a, num_tasks=80, baseline_success_rate=0.25, true_effect=0.5,
        read_ack_rate=0.9, served_only_rate=0.05)

    # 1. Chronology enforced on BOTH randomized (SHOW/HOLDOUT) AND non-randomized (EXCLUDED/SKILL) WORK rows.
    for work_row in (
        _obs("t-chr", "d-w", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=True, deliv_seq=2),
        _obs("t-chr", "d-w", ref_a, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, in_denom=False,
             kind=ho.CandidateKind.LESSON, excluded=True, deliv_seq=2),
        _obs("t-chr", "d-w", ref_a, arm=ho.HoldoutArm.NOT_ELIGIBLE_SKILL, in_denom=False,
             kind=ho.CandidateKind.SKILL, deliv_seq=2),
    ):
        for bad_inact in (
            _obs("t-chr", "d-in", ref_a, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                 exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                 out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, deliv_seq=None),
            _obs("t-chr", "d-in", ref_a, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                 exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                 out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, deliv_seq=1),
        ):
            res_bad = ho.evaluate_holdout_batch(
                (*base, work_row, bad_inact), deployment_mode=ho.DeploymentMode.MULTI_USER)
            assert "inconsistent_task_assignment" in res_bad.pipeline_violations

    # Positive strict ascending chronology twin on non-randomized WORK -> clean.
    non_rand_w = _obs("t-chr-ok", "d-w-ok", ref_a, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW,
                      in_denom=False, excluded=True, deliv_seq=1)
    inact_ok = _obs("t-chr-ok", "d-in-ok", ref_a, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                    exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                    out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, deliv_seq=2)
    assert ho.evaluate_holdout_batch(
        (*base, non_rand_w, inact_ok), deployment_mode=ho.DeploymentMode.MULTI_USER).pipeline_violations == ()

    # 2. Duplicate delivery_sequence across distinct delivery_ids & split sequence on same delivery_id fail closed.
    dup_seq = ho.evaluate_holdout_batch((
        _obs("t-dup", "d1", ref_a, arm=ho.HoldoutArm.SHOW, in_denom=False, deliv_seq=4, a_prob=1.0),
        _obs("t-dup", "d2", ref_b, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, prep=ho.PrepareTaskMode.DISCOVER, deliv_seq=4)))
    assert "inconsistent_task_assignment" in dup_seq.pipeline_violations
    for bad_s in (2, None):
        split_ev = ho.evaluate_holdout_batch((
            _obs("t-spl", "d-spl", ref_a, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, deliv_seq=1),
            _obs("t-spl", "d-spl", ref_b, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON,
                 deliv_seq=bad_s)))
        assert "inconsistent_task_assignment" in split_ev.pipeline_violations
        assert {e.lesson_ref for e in split_ev.evaluations} == {ref_a, ref_b}
        assert all(not e.pipeline_has_valid_assignments
                   and "inconsistent_task_assignment" in e.quality_checks[0].observed for e in split_ev.evaluations)
    ok_opt2 = ho.evaluate_holdout_batch((
        _obs("t-spl", "d-spl", ref_a, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, deliv_seq=1),
        _obs("t-spl", "d-spl", ref_b, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, deliv_seq=1)))
    assert ok_opt2.pipeline_violations == () and {e.lesson_ref for e in ok_opt2.evaluations} == {ref_a, ref_b}
    assert all(e.pipeline_has_valid_assignments for e in ok_opt2.evaluations)

    # 3. Conflicting WORK COMPLETE outcomes flag ALL WORK refs on task_id incl. causal MULTI_USER >=30/arm + clean twin.
    ref_c, ref_d = ho.LessonRef("les-c", 0, 1, _D3), ho.LessonRef("les-d", 0, 1, _D4)
    cohort_c = ho.simulate_trial_observations(
        seed=11, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref_c, num_tasks=90, baseline_success_rate=0.20, true_effect=0.55,
        read_ack_rate=0.9, served_only_rate=0.05)
    clean_ev = ho.evaluate_holdout_batch(cohort_c, deployment_mode=ho.DeploymentMode.MULTI_USER)
    clean_c = clean_ev.evaluations[0]
    assert (clean_c.pipeline_has_valid_assignments and clean_c.causal_claim_permitted
            and clean_c.itt.show_complete_count >= 30 and clean_c.itt.holdout_complete_count >= 30
            and clean_c.evidence_label is ho.EvidenceLabel.CAUSAL and clean_c.causal_benefit_supported)
    conf_rows = (
        _obs("t-c", "dc1", ref_a, comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.SUCCESS),
        _obs("t-c", "dc2", ref_b, comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.FAILURE,
             in_denom=False, a_prob=1.0),
        _obs("t-c", "dc3", ref_c, comp=ho.ObservationCompleteness.PARTIAL, out=ho.TaskOutcomeValue.UNKNOWN,
             in_denom=False, a_prob=1.0),
        _obs("t-other", "do1", ref_d, comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.SUCCESS))
    for order in (conf_rows, tuple(reversed(conf_rows))):
        ev_conf = ho.evaluate_holdout_batch((*cohort_c, *order), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "conflicting_task_outcomes" in ev_conf.pipeline_violations
        by_r = {e.lesson_ref: e for e in ev_conf.evaluations}
        assert set(by_r) == {ref_a, ref_b, ref_c, ref_d}
        for r_bad in (ref_a, ref_b, ref_c):
            assert not by_r[r_bad].pipeline_has_valid_assignments and not by_r[r_bad].causal_claim_permitted
            assert by_r[r_bad].evidence_label is ho.EvidenceLabel.CORRELATIONAL
            assert "conflicting_task_outcomes" in by_r[r_bad].quality_checks[0].observed
        assert by_r[ref_d].pipeline_has_valid_assignments and (
            "conflicting_task_outcomes" not in by_r[ref_d].quality_checks[0].observed)


def test_r20_b_p1_4_simulator_per_lesson_carryover_and_inactive_isolation() -> None:
    """B1-P1-4: cooldown carryover isolated per lesson_ref; initial & reactivated INELIGIBLE_INACTIVE stay False."""
    ref_a, ref_b = ho.LessonRef("les-a", 0, 1, _D1), ho.LessonRef("les-b", 0, 1, _D2)
    ca_act = ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON)
    ca_dorm = ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON, lifecycle_state=ho.LessonLifecycleState.DORMANT)
    cb_act = ho.HoldoutCandidate(ref_b, ho.CandidateKind.LESSON)

    # Same-task multi-lesson isolation & per-lesson cooldown on chk-1.
    sim_show = ho.HoldoutSimulator(seed=1, policy=ho.HoldoutPolicyConfig(
        "pv-1", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.001, carryover_cooldown_tasks=2))
    r1 = sim_show.assign_delivery(_req("d1", "t1", "u1", "chk-1", "1", (ca_act,)))
    assert r1.assignments[0].delivered is True and r1.assignments[0].carryover_detected is False
    # Different lesson ref_b on same checkout chk-1 within cooldown window must NOT inherit ref_a's carryover!
    r2 = sim_show.assign_delivery(_req("d2", "t2", "u1", "chk-1", "2", (cb_act,)))
    assert r2.assignments[0].carryover_detected is False
    # Same lesson ref_a on t3 within cooldown window MUST flag carryover=True!
    r3 = sim_show.assign_delivery(_req("d3", "t3", "u1", "chk-1", "3", (ca_act,)))
    assert r3.assignments[0].carryover_detected is True

    # Interleaved deliveries on chk-i: cb on t-i1 (seq1,d1) & t-i2 (seq2,d2), then ca SHOW on t-i1 (d3);
    # ca first eval on t-i2 (seq2,d4): per-lesson first_eval=4 > s_deliv=3 -> carryover True.
    sim_inter = ho.HoldoutSimulator(seed=1, policy=ho.HoldoutPolicyConfig(
        "pv-1", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.001, carryover_cooldown_tasks=2))
    _ = sim_inter.assign_delivery(_req("di-1", "t-i1", "u1", "chk-i", "i1", (cb_act,)))
    _ = sim_inter.assign_delivery(_req("di-2", "t-i2", "u1", "chk-i", "i2", (cb_act,)))
    r_src = sim_inter.assign_delivery(_req("di-3", "t-i1", "u1", "chk-i", "i3", (ca_act,)))
    assert r_src.assignments[0].delivered is True
    r_i4 = sim_inter.assign_delivery(_req("di-4", "t-i2", "u1", "chk-i", "i4", (ca_act,)))
    assert r_i4.assignments[0].carryover_detected is True

    # Reactivated INELIGIBLE_INACTIVE forces carryover_detected=False even after prior-task SHOW delivery.
    _ = sim_show.assign_delivery(_req("dr1", "t-prior", "u1", "chk-r", "r1", (ca_act,)))
    r_init_in = sim_show.assign_delivery(_req("dr2", "t-re", "u1", "chk-r", "r2", (ca_dorm,)))
    r_react = sim_show.assign_delivery(_req("dr3", "t-re", "u1", "chk-r", "r3", (ca_act,)))
    assert r_init_in.assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE
    assert r_init_in.assignments[0].carryover_detected is False
    assert r_react.assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE
    assert r_react.assignments[0].carryover_detected is False


def test_r20_b_p2_discover_handoff_lifecycle_post_window_and_sort_order() -> None:
    """B1-P2-1 / B2-P1-3 / B2-P1-4 / B2-P2-2: DISCOVER constraints, post-window merge, permutation sort."""
    ref = ho.LessonRef("les-d", 0, 1, _D1)
    with pytest.raises(BrainError) as exc_ca:
        ho.CandidateAssignment(ref, ho.CandidateKind.LESSON, ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                               True, 0.0, 0.0, False, ho.LessonExclusionReason.NONE, "pv-1", False)
    assert exc_ca.value.code is ErrorCode.INVALID_INPUT

    for bad_ls in (None, ho.LessonLifecycleState.DORMANT):
        h_bad = _obs("td", "dd", ref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=True,
                     exp=ho.ExposureEvidence.READ_ACK, comp=ho.ObservationCompleteness.MISSING,
                     out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, kind=ho.CandidateKind.HANDOFF,
                     prep=ho.PrepareTaskMode.DISCOVER, lifecycle=bad_ls)
        assert "discover_unverified_or_inactive_handoff" in ho.evaluate_holdout_batch((h_bad,)).pipeline_violations
    h_ok = _obs("td", "dd", ref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=True,
                exp=ho.ExposureEvidence.READ_ACK, comp=ho.ObservationCompleteness.MISSING,
                out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, kind=ho.CandidateKind.HANDOFF,
                prep=ho.PrepareTaskMode.DISCOVER, lifecycle=ho.LessonLifecycleState.ACTIVE)
    assert ho.evaluate_holdout_batch((h_ok,)).pipeline_violations == ()

    # Post-window row does not erase valid in-window COMPLETE/SUCCESS or secondary flags; late-only stays MISSING.
    r_in = _obs("tw", "dw", ref, comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.SUCCESS,
                win=True, rep=True, deliv_seq=1)
    r_late = _obs("tw", "dw2", ref, comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.FAILURE,
                  win=False, rep=False, deliv_seq=2)
    for pair in ((r_in, r_late), (r_late, r_in)):
        merged, viols = normalize_task_trial(pair)
        assert viols == [] and merged.within_outcome_window and merged.repeat_error is True
        assert (merged.observation_completeness, merged.outcome) == (
            ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS)
    late_only, late_viols = normalize_task_trial((r_late,))
    assert late_viols == [] and not late_only.within_outcome_window and late_only.repeat_error is None
    assert (late_only.observation_completeness, late_only.outcome) == (
        ho.ObservationCompleteness.MISSING, ho.TaskOutcomeValue.UNKNOWN)

    # Permutation invariance when delivery_id/sequence match across conflicting arm/delivered/pv/mode/seed.
    v1 = _obs("tp", "dp", ref, arm=ho.HoldoutArm.SHOW, delivered=True, pv="pv-a", seed=1, deliv_seq=1)
    v2 = _obs("tp", "dp", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, pv="pv-b", seed=2,
              mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, exp=ho.ExposureEvidence.UNKNOWN, deliv_seq=1)
    m1, _ = normalize_task_trial((v1, v2))
    m2, _ = normalize_task_trial((v2, v1))
    assert m1 == m2

    # Direct deterministic_unit_float strict-int check + 2-delivery HOLDOUT delivered=True order-independent merge.
    for bad_seed in (True, False, 1.5, "3"):
        with pytest.raises(BrainError) as exc_uf:
            ho.deterministic_unit_float(bad_seed, "pv-1", "dom", "k")  # type: ignore[arg-type]
        assert exc_uf.value.code is ErrorCode.INVALID_INPUT
    assert 0.0 <= ho.deterministic_unit_float(7, "pv-1", "dom", "k") < 1.0

    base_h = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref, num_tasks=80, baseline_success_rate=0.25, true_effect=0.5,
        read_ack_rate=0.9, served_only_rate=0.05)
    h_s_clean = _obs("th-s-iso", "dh-s-iso", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                     exp=ho.ExposureEvidence.UNKNOWN, deliv_seq=1,
                     focal_strategy=ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC)
    h_s_leak = dataclasses.replace(h_s_clean, delivered=True)
    ev_sc = ho.evaluate_holdout_batch((*base_h, h_s_clean), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    ev_sl = ho.evaluate_holdout_batch((*base_h, h_s_leak), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_sc.exposure.holdout_leakage_count == 0 and ev_sc.causal_claim_permitted and ev_sc.failed_gate_codes == ()
    assert ev_sl.exposure.holdout_leakage_count == 1 and not ev_sl.causal_claim_permitted
    assert set(ev_sl.failed_gate_codes) == {"holdout_contamination", "pipeline_assignment_invalid"}

    h_iso_1 = _obs("th-iso", "dh-iso-1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                   exp=ho.ExposureEvidence.UNKNOWN, deliv_seq=1,
                   focal_strategy=ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC)
    h_clean_2 = dataclasses.replace(h_iso_1, delivery_id="dh-iso-2", delivery_sequence=2, delivered=False)
    h_leak_2 = dataclasses.replace(h_iso_1, delivery_id="dh-iso-2", delivery_sequence=2, delivered=True)
    for pair in ((h_iso_1, h_clean_2), (h_clean_2, h_iso_1)):
        ev_clean = ho.evaluate_holdout_batch(
            (*base_h, *pair), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
        assert ev_clean.exposure.holdout_leakage_count == 0 and ev_clean.causal_claim_permitted
        assert ev_clean.failed_gate_codes == ()
    for pair in ((h_iso_1, h_leak_2), (h_leak_2, h_iso_1)):
        ev_m = ho.evaluate_holdout_batch((*base_h, *pair), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
        assert ev_m.exposure.holdout_leakage_count == 1 and not ev_m.causal_claim_permitted
        assert set(ev_m.failed_gate_codes) == {"holdout_contamination", "pipeline_assignment_invalid"}
