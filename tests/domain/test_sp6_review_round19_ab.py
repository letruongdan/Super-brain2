"""Regression tests closing Round-19 Codex CLI Stream A & B findings."""

from __future__ import annotations

import hashlib
from unittest.mock import patch

import pytest

from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64


def _req(
    did: str, tid: str, pid: str, repo: str, chk: str, idem: str,
    cands: tuple[ho.HoldoutCandidate, ...], *, mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
) -> ho.DeliveryRequest:
    dig = ho.compute_request_digest(
        mode=mode, task_id=tid, principal_id=pid, repo_id=repo, checkout_id=chk, candidates=cands)
    return ho.DeliveryRequest(
        did, tid, pid, repo, chk, f"idem-r19-{idem:0<8}" if mode is ho.PrepareTaskMode.WORK else None,
        mode, cands, dig)


def _obs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    s_prob: float = 1.0, a_prob: float = 0.5, mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    pv: str = "pv-1", seed: int = 1, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    prep: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, deliv_seq: int | None = None,
    lifecycle: ho.LessonLifecycleState | None = None,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, mode, ref, arm, delivered, s_prob, a_prob, exp, comp, out,
        in_denominator=in_denom, candidate_kind=kind, prepare_task_mode=prep,
        delivery_sequence=deliv_seq, lifecycle_state=lifecycle)


def test_ab_r19_p1_1_sticky_inactive_blocks_reactivation_and_enforces_evaluator_chronology() -> None:
    """AB-R19-P1-1: reactivating inactive ref emits INELIGIBLE_INACTIVE in both arms and fails missing/inverted seq."""
    ref = ho.LessonRef("les-stick", 0, 1, _D1)
    act = ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON)
    dorm = ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON, lifecycle_state=ho.LessonLifecycleState.DORMANT)

    saw_holdout_zero_carryover = False
    for mode in (ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        for seed in (1, 2, 3, 7):
            sim = ho.HoldoutSimulator(seed=seed, policy=ho.HoldoutPolicyConfig("pv-1", mode, 0.5,
                                                                               carryover_cooldown_tasks=2))
            r1 = sim.assign_delivery(_req("d1", "t1", "u1", "r1", "c1", f"s{seed}1", (act,)))
            assert r1.assignments[0].arm in (ho.HoldoutArm.SHOW, ho.HoldoutArm.HOLDOUT)
            r2 = sim.assign_delivery(_req("d2", "t1", "u1", "r1", "c1", f"s{seed}2", (dorm,)))
            assert r2.assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not r2.assignments[0].delivered
            # Reactivating after absent intermediate task still clamps to INELIGIBLE_INACTIVE & blocks carryover.
            sim.assign_delivery(_req("d2b", "t-mid", "u1", "r1", "c1", f"s{seed}m", (
                ho.HoldoutCandidate(ho.LessonRef("les-oth", 0, 1, _D2), ho.CandidateKind.LESSON),)))
            r3 = sim.assign_delivery(_req("d3", "t1", "u1", "r1", "c1", f"s{seed}3", (act,)))
            a3 = r3.assignments[0]
            assert a3.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not a3.delivered and not a3.in_denominator
            assert r3.consistent_with_prior_task_delivery is False
            if r1.assignments[0].arm is ho.HoldoutArm.HOLDOUT:
                r4 = sim.assign_delivery(_req("d4", "t2", "u1", "r1", "c1", f"s{seed}4", (act,)))
                assert r4.carryover_detected is False
                saw_holdout_zero_carryover = True
    assert saw_holdout_zero_carryover

    # Evaluator rejects mixed randomized + INELIGIBLE_INACTIVE without chronology or with inactive before rand.
    for s_rand, s_inact in ((None, None), (2, 1), (2, 2)):
        ev_bad = ho.evaluate_holdout_batch((
            _obs("tx", "dr", ref, arm=ho.HoldoutArm.SHOW, delivered=True, deliv_seq=s_rand),
            _obs("tx", "di", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                 exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                 out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, deliv_seq=s_inact),
        ), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "inconsistent_task_assignment" in ev_bad.pipeline_violations

    # Lawful deactivation twin (rand seq=1 < inactive seq=2) passes cleanly.
    ev_ok = ho.evaluate_holdout_batch((
        _obs("tx", "dr", ref, arm=ho.HoldoutArm.SHOW, delivered=True, deliv_seq=1),
        _obs("tx", "di", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
             out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, deliv_seq=2),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_ok.pipeline_violations == ()


def test_ab_r19_p1_2_cross_lesson_delivery_envelope_task_outcome_and_simulator_dup_id() -> None:
    """AB-R19-P1-2: catch cross-lesson delivery metadata/COMPLETE outcome conflicts and duplicate delivery_id."""
    ref_a, ref_b = ho.LessonRef("les-a", 0, 1, _D1), ho.LessonRef("les-b", 0, 1, _D2)
    m2 = ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON
    base = _obs("t1", "dx", ref_a, mode=m2, a_prob=0.5)
    for bad_b in (
        _obs("t1", "dx", ref_b, mode=m2, seed=99, a_prob=0.5),
        _obs("t1", "dx", ref_b, mode=m2, pv="pv-2", a_prob=0.5),
        _obs("t1", "dx", ref_b, mode=ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, a_prob=0.5),
        _obs("t1", "dx", ref_b, mode=m2, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, in_denom=False, prep=ho.PrepareTaskMode.DISCOVER),
    ):
        ev = ho.evaluate_holdout_batch((base, bad_b), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "inconsistent_task_assignment" in ev.pipeline_violations
        assert all(not e.pipeline_has_valid_assignments for e in ev.evaluations)

    # Opposing COMPLETE task outcomes across two lessons on distinct deliveries fail conflicting_task_outcomes.
    ev_out = ho.evaluate_holdout_batch((
        _obs("t1", "d-a", ref_a, mode=m2, out=ho.TaskOutcomeValue.SUCCESS),
        _obs("t1", "d-b", ref_b, mode=m2, out=ho.TaskOutcomeValue.FAILURE),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert "conflicting_task_outcomes" in ev_out.pipeline_violations
    assert all(not e.pipeline_has_valid_assignments for e in ev_out.evaluations)

    # Simulator rejects reusing an already-emitted delivery_id for a non-idempotent WORK or DISCOVER request.
    sim = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig("pv-1", m2, 0.5))
    ca = (ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON),)
    sim.assign_delivery(_req("d-uniq", "t1", "u1", "r1", "c1", "k1", ca))
    assert sim.assign_delivery(_req("d-uniq", "t1", "u1", "r1", "c1", "k1", ca)).replayed_from_idempotency
    with pytest.raises(BrainError) as exc_dup:
        sim.assign_delivery(_req("d-uniq", "t2", "u1", "r1", "c1", "k2", ca))
    assert exc_dup.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    with pytest.raises(BrainError) as exc_disc:
        sim.assign_delivery(_req("d-uniq", "t3", "u1", "r1", "c1", "", ca, mode=ho.PrepareTaskMode.DISCOVER))
    assert exc_disc.value.code is ErrorCode.IDEMPOTENCY_CONFLICT


def test_ab_r19_p1_3_patch_redaction_exemption_scoped_to_slice() -> None:
    """AB-R19-P1-3: patch cannot borrow valid nomination from another repo/harness/OS slice to bypass task redaction."""
    sk = mt.SkillRef("sk-patch", 0, 1, _D1)
    sk_new = mt.SkillRef("sk-patch-new", 0, 2, _D2)
    rd = kern.ResourceDigest("SKILL.md", _D1)
    d_nom = mt.SkillDeliveryRecord("d-nom", "t1", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (sk,), ())
    d_red = mt.SkillDeliveryRecord("d-red", "t1", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (), ("sk-patch",))
    for idx, (bad_repo, bad_har, bad_os) in enumerate((
        ("r2", "claude", "linux"),
        ("r1", "codex", "linux"),
        ("r1", "claude", "windows"),
    )):
        d_red_ctx = mt.SkillDeliveryRecord(f"d-red-{idx}", "t1", "work", bad_repo, bad_har, bad_os, "u1",
                                           kern.SelectorPath.RULES, (), ("sk-patch",))
        for order in ((d_nom, d_red_ctx), (d_red_ctx, d_nom)):
            res = mt.compute_metrics_oracle(mt.MetricsOracleInput(
                mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
                (mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), (), order,
                (), (), (), (), (mt.SkillPatchEventRecord(
                    "p1", "t1", bad_repo, bad_har, bad_os, sk, sk_new, mt.SkillAuthorKind.AGENT),),
                (), (), (), (), (), mt.DurabilityObservation(None)))
            assert (bad_repo, bad_har, bad_os) not in {
                (s.repo_id, s.harness_id, s.os_name) for s in res.skill_slices
            }
    # Positive twin: patch in exact nominated slice (r1, claude, linux) with ReadAck counts cleanly.
    pos = mt.compute_metrics_oracle(mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), (d_nom, d_red),
        (mt.SkillSendReceiptRecord("rc-1", "d-nom", "t1", "u1", "r1", "claude", "linux", sk,
                                   mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),),
        (mt.SkillReadAckRecord("ak-1", "rc-1", "t1", "u1", sk, (rd,)),), (), (),
        (mt.SkillPatchEventRecord("p-ok", "t1", "r1", "claude", "linux", sk, sk_new, mt.SkillAuthorKind.AGENT),),
        (), (), (), (), (), mt.DurabilityObservation(None)))
    assert pos.skill_slices[0].patches_after_read_ack == 1


def test_ab_r19_p2_discover_normalization_leakage_fmt_and_numeric_bounds() -> None:
    """AB-R19-P2-1/2/3/4/5: DISCOVER contract, order-invariant propensity, separated leakage, strict int & 53-bit."""
    ref = ho.LessonRef("les-edge", 0, 1, _D1)
    # 1. DISCOVER on separate delivery_id alongside HOLDOUT WORK stays clean; non-handoff delivered fails.
    base60 = ho.simulate_trial_observations(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5),
        lesson_ref=ref, num_tasks=80, baseline_success_rate=0.25, true_effect=0.5,
        read_ack_rate=0.9, served_only_rate=0.05)
    disc_clean = _obs("task-0001", "d-disc-ok", ref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
                      exp=ho.ExposureEvidence.UNKNOWN, comp=ho.ObservationCompleteness.MISSING,
                      out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False, prep=ho.PrepareTaskMode.DISCOVER)
    assert ho.evaluate_holdout_batch(
        (*base60, disc_clean), deployment_mode=ho.DeploymentMode.MULTI_USER).pipeline_violations == ()
    for bad_disc in (
        _obs("t1", "dd1", ref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=True,
             exp=ho.ExposureEvidence.READ_ACK, in_denom=False, prep=ho.PrepareTaskMode.DISCOVER),
        _obs("t1", "dd2", ref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, delivered=False,
             exp=ho.ExposureEvidence.READ_ACK, in_denom=False, kind=ho.CandidateKind.HANDOFF,
             prep=ho.PrepareTaskMode.DISCOVER),
    ):
        assert "discover_non_handoff_delivered" in ho.evaluate_holdout_batch(
            (bad_disc,)).pipeline_violations or "discover_undelivered_exposure" in ho.evaluate_holdout_batch(
                (bad_disc,)).pipeline_violations

    # 1b. HoldoutSimulator DISCOVER round-trip (HANDOFF active + dormant + LESSON) into evaluate_holdout_batch.
    sim_rt = ho.HoldoutSimulator(
        seed=5, policy=ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5))
    c_ha = ho.HoldoutCandidate(ho.LessonRef("h-act", 0, 1, _D1), ho.CandidateKind.HANDOFF)
    c_hd = ho.HoldoutCandidate(ho.LessonRef("h-dorm", 0, 1, _D2), ho.CandidateKind.HANDOFF,
                               lifecycle_state=ho.LessonLifecycleState.DORMANT)
    c_la = ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON)
    rec_rt = sim_rt.assign_delivery(
        _req("d-disc-rt", "task-0001", "u1", "r1", "c1", "", (c_ha, c_hd, c_la), mode=ho.PrepareTaskMode.DISCOVER))
    disc_obs = tuple(
        _obs(rec_rt.task_id, rec_rt.delivery_id, asg.ref, arm=asg.arm, delivered=asg.delivered,
             exp=ho.ExposureEvidence.READ_ACK if asg.delivered else ho.ExposureEvidence.UNKNOWN,
             comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN, in_denom=asg.in_denominator,
             s_prob=asg.selection_probability, a_prob=asg.assignment_probability, pv=rec_rt.policy_version,
             seed=rec_rt.seed, kind=asg.kind, prep=rec_rt.prepare_task_mode,
             deliv_seq=rec_rt.delivery_sequence + 100, lifecycle=asg.lifecycle_state)
        for asg in rec_rt.assignments
    )
    assert [row.delivered for row in disc_obs] == [True, False, False]
    assert ho.evaluate_holdout_batch(
        (*base60, *disc_obs), deployment_mode=ho.DeploymentMode.MULTI_USER).pipeline_violations == ()

    # 1c. Simultaneous holdout_leakage_count == 1 and inactive_leakage_count == 1 without diluting holdout rate.
    hl_row = _obs("task-hl", "d-hl", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=True,
                  exp=ho.ExposureEvidence.SERVED_ONLY, in_denom=True)
    il_row = _obs("task-il", "d-il", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=True,
                  exp=ho.ExposureEvidence.READ_ACK, comp=ho.ObservationCompleteness.MISSING,
                  out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False)
    ev_mix = ho.evaluate_holdout_batch((*base60, hl_row, il_row), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert ev_mix.evaluations[0].exposure.holdout_leakage_count == 1
    assert ev_mix.evaluations[0].exposure.inactive_leakage_count == 1
    h_total = sum(1 for row in base60 if row.arm is ho.HoldoutArm.HOLDOUT) + 1
    assert ev_mix.evaluations[0].exposure.holdout_leakage_rate == pytest.approx(1.0 / h_total)

    # 2. AB-R19-P2-2: same-delivery_id rows at [1.0, 1.0 - 5e-13] and [0.0, 1e-13] reject in BOTH permutations.
    r_one = _obs("tp", "dp", ref, arm=ho.HoldoutArm.SHOW, a_prob=1.0)
    r_near = _obs("tp", "dp", ref, arm=ho.HoldoutArm.SHOW, a_prob=1.0 - 5e-13)
    for perm in ((r_one, r_near), (r_near, r_one)):
        assert "heterogeneous_or_invalid_propensity" in ho.evaluate_holdout_batch(perm).pipeline_violations
    r_s0, r_sp = _obs("tp", "dp", ref, s_prob=0.0), _obs("tp", "dp", ref, s_prob=1e-13)
    for perm in ((r_s0, r_sp), (r_sp, r_s0)):
        assert "invalid_selection_probability" in ho.evaluate_holdout_batch(perm).pipeline_violations

    # 3. AB-R19-P2-3: 1e-7 / (1 - 1e-7) formatting never collapses to 0.0000 or 1.
    from superbrain.domain.measurement.holdout._classify import format_probability_or_rate
    assert format_probability_or_rate(1e-7) == "1e-07"
    assert format_probability_or_rate(1.0 - 1e-7, decimals=6).startswith("0.999999")

    # 4. AB-R19-P2-4: strict integer validation & 53-bit upper-bound witness < 1.0.
    pol = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    for bad_nt in (1.5, "3", None, True, False, 0, -2):
        with pytest.raises(BrainError) as exc_nt:
            ho.simulate_trial_observations(seed=1, policy=pol, lesson_ref=ref, num_tasks=bad_nt,  # type: ignore[arg-type]
                                           baseline_success_rate=0.5, true_effect=0.1)
        assert exc_nt.value.code is ErrorCode.INVALID_INPUT

    class _MaxDigest:
        def digest(self) -> bytes:
            return b"\xff" * 32

    with patch.object(hashlib, "sha256", return_value=_MaxDigest()):
        val = ho.deterministic_unit_float(1, "pv-1", "dom", "key")
        assert 0.0 <= val < 1.0
