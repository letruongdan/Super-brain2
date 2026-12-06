"""Regression tests (positive + negative twins) closing all Round-22 Stream A & Stream B findings."""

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
from superbrain.domain.measurement.holdout._classify import classify_observation, normalize_task_trial

_REPO_ROOT = Path(__file__).resolve().parents[2]
_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_D4 = "sha256:" + "4" * 64


def _m_inp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...], *,
    claims: tuple[mt.AgentSkillClaimRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
    lessons: tuple[mt.LessonBenefitInput, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        spec_path=mt.PINNED_SPEC_PATH, spec_sha256=mt.PINNED_SPEC_SHA256, base_commit=mt.PINNED_BASE_COMMIT,
        repo_configs=(mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), skill_versions=(),
        deliveries=deliveries, send_receipts=(), read_acks=(), agent_claims=claims, observed_skill_uses=(),
        skill_patches=patches, tasks=(), sessions=(), rehearsals=(), invocations=(), approvals=(),
        durability=mt.DurabilityObservation(None), lesson_benefits=lessons)


def _cand(
    ref: ho.LessonRef, *, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    life: ho.LessonLifecycleState = ho.LessonLifecycleState.ACTIVE,
    excl: ho.LessonExclusionReason = ho.LessonExclusionReason.NONE, rank: int = 1,
) -> ho.HoldoutCandidate:
    return ho.HoldoutCandidate(ref=ref, kind=kind, lifecycle_state=life, exclusion_reason=excl,
                               selector_rank=rank, selector_score=1.0 / float(rank))


def _dreq(
    did: str, tid: str, cands: tuple[ho.HoldoutCandidate, ...], *,
    mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, chk: str = "chk-1", idem: str | None = None,
) -> ho.DeliveryRequest:
    dig = ho.compute_request_digest(mode=mode, task_id=tid, principal_id="u1", repo_id="r1",
                                    checkout_id=chk, candidates=cands)
    return ho.DeliveryRequest(did, tid, "u1", "r1", chk, f"idem-r22-holdout-{did}"
                              if (idem is None and mode is ho.PrepareTaskMode.WORK) else idem, mode, cands, dig)


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    kind: ho.CandidateKind = ho.CandidateKind.LESSON, prep: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
    life: ho.LessonLifecycleState | None = ho.LessonLifecycleState.ACTIVE,
    win: bool = True, seq: int | None = 1, consistent: bool = True, rep: bool | None = None,
    usr: bool | None = None, excl: bool = False,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, 7, "pv-1", mode, ref, arm, delivered, 1.0, 0.5, exp, comp, out,
        repeat_error=rep, user_correction=usr, within_outcome_window=win, in_denominator=in_denom,
        is_excluded=excl, prepare_task_mode=prep, candidate_kind=kind, delivery_sequence=seq,
        consistent_with_prior_task_delivery=consistent, lifecycle_state=life)


def test_r22_a_unlinked_claims_per_axis_and_nom_ref_scope() -> None:
    """A-P1 / M8: unlinked agent_claims & valid_nom_task_refs isolate principal/repo/harness/os & discover."""
    sk0 = mt.SkillRef("sk-0", 0, 1, _D1)
    sk_red = mt.SkillRef("sk-red", 0, 1, _D2)
    sk_tgt = mt.SkillRef("sk-tgt", 0, 1, _D3)
    d_w = mt.SkillDeliveryRecord("dw-1", "t-w", "work", "r1", "claude", "linux", "u1",
                                 kern.SelectorPath.RULES, (sk0,), ())
    d_disc = mt.SkillDeliveryRecord("dd-1", "t-disc", "discover", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (sk0,), ())
    base_c = mt.AgentSkillClaimRecord("c0", "t-w", None, "r1", "claude", "linux", "u1", sk0)
    for bad_c in (
        dataclasses.replace(base_c, principal_id="u2"),
        dataclasses.replace(base_c, repo_id="r2"),
        dataclasses.replace(base_c, harness_id="codex"),
        dataclasses.replace(base_c, os_name="windows"),
        dataclasses.replace(base_c, task_id="t-disc"),
    ):
        res_neg = mt.compute_metrics_oracle(_m_inp((d_w, d_disc), claims=(bad_c,)))
        assert all(s.levels.agent_claimed == 0 and s.levels.agent_claimed_tasks == 0 for s in res_neg.skill_slices)
    res_pos = mt.compute_metrics_oracle(_m_inp((d_w, d_disc), claims=(base_c,)))
    assert any(s.levels.agent_claimed == 1 and s.levels.agent_claimed_tasks == 1 for s in res_pos.skill_slices)

    # Split M8 redaction bypass per axis on valid_nom_task_refs (sk_red nominated in dw_red, redacted in dw_r2).
    dw_nom = mt.SkillDeliveryRecord("d-n1", "t-m8", "work", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (sk_red,), ())
    dw_red = mt.SkillDeliveryRecord("d-n2", "t-m8", "work", "r2", "codex", "windows", "u1",
                                    kern.SelectorPath.RULES, (), ("sk-red",))
    base_p = mt.SkillPatchEventRecord("p-m8", "t-m8", "r1", "claude", "linux", sk_red, sk_tgt, mt.SkillAuthorKind.AGENT)
    for bad_p in (
        dataclasses.replace(base_p, repo_id="r2"),
        dataclasses.replace(base_p, harness_id="codex"),
        dataclasses.replace(base_p, os_name="windows"),
    ):
        res_bp = mt.compute_metrics_oracle(_m_inp((dw_nom, dw_red), patches=(bad_p,)))
        assert not any(
            (s.repo_id, s.harness_id, s.os_name) == (bad_p.repo_id, bad_p.harness_id, bad_p.os_name)
            for s in res_bp.skill_slices if s.skill_ref == sk_red)
    res_gp = mt.compute_metrics_oracle(_m_inp((dw_nom, dw_red), patches=(base_p,)))
    assert any(s.patches_without_read_ack == 1 and s.repo_id == "r1" for s in res_gp.skill_slices)


def test_r22_a_lesson_benefit_dictionary_and_failure_reasons() -> None:
    """A-P5: dictionary/DTO parity, bypassed _compute_lessons contradiction check, neutral CI & unavailable CI."""
    row = next(d for d in mt.METRIC_DICTIONARY if d.metric_id == "lesson_benefit_holdout")
    assert "no failure_reasons" in row.filter_conditions and "finite estimate+CI" in row.filter_conditions
    dto_row = next(d for d in m_app.get_metric_dictionary().entries if d.metric_id == "lesson_benefit_holdout")
    assert dto_row.filter_conditions == row.filter_conditions
    fx_txt = (_REPO_ROOT / "tests" / "fixtures" / "sp6" / "metrics" / "jev_cost_approvals_durability.json").read_text(
        encoding="utf-8")
    assert "unavailable when estimate or either CI bound is missing" in fx_txt

    bad_item = mt.LessonBenefitInput("les-byp", 0, 1, _D1, 35, 35, 0.2, 0.5, 0.3, 0.1, 0.5,
                                     False, ("srm_failed",), "multi_user")
    object.__setattr__(bad_item, "quality_gates_passed", True)
    with pytest.raises(BrainError) as exc_d:
        mt._compute_lessons((bad_item,))
    assert exc_d.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError):
        mt.compute_metrics_oracle(_m_inp((), lessons=(bad_item,)))
    with pytest.raises(BrainError):
        m_app.build_sp6_metrics_report(_m_inp((), lessons=(bad_item,)))

    neutral = mt.LessonBenefitInput("les-0", 0, 1, _D2, 35, 35, 0.4, 0.45, 0.05, -0.1, 0.2, True, (), "multi_user")
    miss_ci = mt.LessonBenefitInput("les-m", 0, 1, _D3, 35, 35, 0.4, None, 0.1, None, 0.2, False, ("missing",),
                                    "multi_user")
    summaries, st = mt._compute_lessons((neutral, miss_ci))
    assert st is mt.MetricStatus.OK and summaries[0].claim_label is mt.ClaimLabel.CAUSAL
    assert summaries[0].status is mt.MetricStatus.OK
    assert summaries[1].claim_label is mt.ClaimLabel.UNAVAILABLE and summaries[1].status is mt.MetricStatus.UNAVAILABLE


def test_r22_b_arm_mode_lifecycle_classify_and_normalize() -> None:
    """B1/B2: CandidateAssignment/DeliveryHoldoutRecord arm+lifecycle invariants, classify & late-row merge."""
    lref = ho.LessonRef("les-v", 0, 1, _D1)
    # OUT_OF_SCOPE_DISCOVER delivered=True requires HANDOFF + ACTIVE.
    ok_d = ho.CandidateAssignment(lref, ho.CandidateKind.HANDOFF, ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                                  True, 0.0, 0.0, False, ho.LessonExclusionReason.NONE, "pv-1", False,
                                  lifecycle_state=ho.LessonLifecycleState.ACTIVE)
    ho.DeliveryHoldoutRecord("d-ok", "t-ok", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                             ho.PrepareTaskMode.DISCOVER, (ok_d,), _D1, None, False)
    for kw in (
        {"kind": ho.CandidateKind.LESSON}, {"kind": ho.CandidateKind.SKILL},
        {"lifecycle_state": ho.LessonLifecycleState.SUSPENDED}, {"lifecycle_state": None},
    ):
        with pytest.raises(BrainError):
            ho.CandidateAssignment(lref, cast(ho.CandidateKind, kw.get("kind", ho.CandidateKind.HANDOFF)),
                                   ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, True, 0.0, 0.0, False,
                                   ho.LessonExclusionReason.NONE, "pv-1", False,
                                   lifecycle_state=cast(ho.LessonLifecycleState | None,
                                                        kw.get("lifecycle_state", ho.LessonLifecycleState.ACTIVE)))
    for bad_arm, deliv in ((ho.HoldoutArm.SHOW, True), (ho.HoldoutArm.HOLDOUT, False)):
        with pytest.raises(BrainError):
            ho.CandidateAssignment(lref, ho.CandidateKind.LESSON, bad_arm, deliv, 1.0, 0.5, False,
                                   ho.LessonExclusionReason.NONE, "pv-1", True,
                                   lifecycle_state=ho.LessonLifecycleState.SUSPENDED)
    with pytest.raises(BrainError):
        ho.DeliveryHoldoutRecord("d-w", "t-w", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                                 ho.PrepareTaskMode.WORK, (ok_d,), _D1, "ik-1", False)
    ok_s = ho.CandidateAssignment(lref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, 0.5, True,
                                  ho.LessonExclusionReason.NONE, "pv-1", True,
                                  lifecycle_state=ho.LessonLifecycleState.ACTIVE)
    with pytest.raises(BrainError):
        ho.DeliveryHoldoutRecord("d-d", "t-d", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                                 ho.PrepareTaskMode.DISCOVER, (ok_s,), _D1, None, False)

    assert "inactive_lesson_in_randomized_arm" in classify_observation(
        _hobs("t-in", "d-1", lref, arm=ho.HoldoutArm.SHOW, life=ho.LessonLifecycleState.SUSPENDED))[1]
    assert "discover_unverified_or_inactive_handoff" in classify_observation(
        _hobs("t-dh", "d-2", lref, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
              prep=ho.PrepareTaskMode.DISCOVER, kind=ho.CandidateKind.HANDOFF,
              in_denom=False, delivered=True, life=None))[1]

    r_a = _hobs("t-tie", "d-tie", lref, life=ho.LessonLifecycleState.ACTIVE, consistent=True)
    r_b = _hobs("t-tie", "d-tie", lref, life=ho.LessonLifecycleState.SUSPENDED, consistent=False)
    m_ab, _ = normalize_task_trial((r_a, r_b))
    m_ba, _ = normalize_task_trial((r_b, r_a))
    assert m_ab == m_ba
    r_in = _hobs("t-w", "d-w", lref, win=True, rep=True, usr=False)
    r_late = _hobs("t-w", "d-w", lref, win=False, exp=ho.ExposureEvidence.UNKNOWN,
                   comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN)
    assert normalize_task_trial((r_in, r_late))[0].within_outcome_window is True
    assert normalize_task_trial((r_late, r_in))[0].repeat_error is True
    late_only, _ = normalize_task_trial((r_late,))
    assert not late_only.within_outcome_window and late_only.repeat_error is None


def test_r22_b_simulator_visit_seq_carryover_and_first_show() -> None:
    """B1/B2: per-(checkout,ref) visit_seq isolation, static/opt1/opt2 carryover, and _arm_ok non-rand."""
    ref_a = ho.LessonRef("les-a", 0, 1, _D1)
    ref_b = ho.LessonRef("les-b", 0, 1, _D2)
    ref_x = ho.LessonRef("les-x", 0, 1, _D3)
    pol1 = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.0001,
                                  carryover_cooldown_tasks=2)
    sim1 = ho.HoldoutSimulator(seed=7, policy=pol1)
    # t1: ref_a SHOW+delivered, ref_x SUSPENDED (init inactive).
    r1 = sim1.assign_delivery(_dreq("d1", "t1", (_cand(ref_a, rank=1),
                                                 _cand(ref_x, life=ho.LessonLifecycleState.SUSPENDED, rank=2))))
    a_x1 = next(a for a in r1.assignments if a.ref == ref_x)
    assert a_x1.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not a_x1.carryover_detected and not r1.carryover_detected
    # Interleave 3 tasks with ONLY ref_b on same chk-1 (must NOT increment ref_a's visit counter!).
    for idx in (2, 3, 4):
        sim1.assign_delivery(_dreq(f"db-{idx}", f"tb-{idx}", (_cand(ref_b),)))
    # t5: ref_a delivered on same chk-1 (visit 2 - 1 = 1 <= cooldown=2 => carryover_detected=True); EXCLUDED=False!
    r5 = sim1.assign_delivery(_dreq("d5", "t5", (
        _cand(ref_a, rank=1), _cand(ref_b, excl=ho.LessonExclusionReason.SAFETY, rank=2))))
    assert next(a for a in r5.assignments if a.ref == ref_a).carryover_detected is True
    assert next(a for a in r5.assignments if a.ref == ref_b).carryover_detected is False
    # Same-task non-rand -> INELIGIBLE_INACTIVE allowed cleanly by _arm_ok (EXCLUDED & SKILL).
    r5_in = sim1.assign_delivery(_dreq("d5-b", "t5", (
        _cand(ref_a, rank=1), _cand(ref_b, life=ho.LessonLifecycleState.SUSPENDED, rank=2))))
    assert r5_in.consistent_with_prior_task_delivery is True
    ref_sk = ho.LessonRef("sk-r22", 0, 1, _D2)
    sim1.assign_delivery(_dreq("d-sk1", "t-sk", (_cand(ref_sk, kind=ho.CandidateKind.SKILL, rank=1),)))
    r_sk2 = sim1.assign_delivery(_dreq("d-sk2", "t-sk", (
        _cand(ref_sk, kind=ho.CandidateKind.SKILL, life=ho.LessonLifecycleState.SUSPENDED, rank=1),)))
    assert r_sk2.assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and r_sk2.consistent_with_prior_task_delivery
    # t6: Option (i) reactivation on t5 after paused => blocked in INELIGIBLE_INACTIVE & carryover_detected=False!
    r_opt1_react = sim1.assign_delivery(_dreq("d5-c", "t5", (
        _cand(ref_a, rank=1), _cand(ref_b, life=ho.LessonLifecycleState.ACTIVE, rank=2))))
    re_b1 = next(a for a in r_opt1_react.assignments if a.ref == ref_b)
    assert re_b1.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and re_b1.carryover_detected is False
    assert r_opt1_react.consistent_with_prior_task_delivery is False

    # Separate Option (ii) simulator testing INELIGIBLE_INACTIVE -> ACTIVE reactivation carryover=False & visit scope.
    pol2 = ho.HoldoutPolicyConfig("pv-2", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.0001,
                                  carryover_cooldown_tasks=2)
    sim2 = ho.HoldoutSimulator(seed=7, policy=pol2)
    sim2.assign_delivery(_dreq("o2-1", "t-o1", (_cand(ref_a, rank=1),)))
    r2_inact = sim2.assign_delivery(_dreq("o2-2", "t-o2", (
        _cand(ref_a, life=ho.LessonLifecycleState.SUSPENDED, rank=1), _cand(ref_b, rank=2))))
    assert next(a for a in r2_inact.assignments if a.ref == ref_a).carryover_detected is False
    r2_react = sim2.assign_delivery(_dreq("o2-3", "t-o2", (
        _cand(ref_a, life=ho.LessonLifecycleState.ACTIVE, rank=1), _cand(ref_b, rank=2))))
    re_a2 = next(a for a in r2_react.assignments if a.ref == ref_a)
    assert re_a2.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and re_a2.carryover_detected is False
    assert r2_react.consistent_with_prior_task_delivery is False
    # Verify _lesson_task_first_show does NOT record non-SHOW (e.g. EXCLUDED_ALWAYS_SHOW) for carryover on next task.
    r_ns = sim2.assign_delivery(_dreq("o2-4", "t-ns", (
        _cand(ref_x, excl=ho.LessonExclusionReason.SAFETY, rank=1),)))
    assert next(a for a in r_ns.assignments if a.ref == ref_x).arm is ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW
    r_ns2 = sim2.assign_delivery(_dreq("o2-5", "t-ns2", (_cand(ref_x, rank=1),)))
    assert next(a for a in r_ns2.assignments if a.ref == ref_x).carryover_detected is False


def test_r22_b_evaluator_peeking_mixed_leak_and_relaxed_harm_twin() -> None:
    """B1/B2: stopped_early_on_significance fails even with allow_uncorrected_peeking; mixed leak & relaxed harm."""
    ref = ho.LessonRef("les-pk", 0, 1, _D1)
    pol = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    obs = ho.simulate_trial_observations(seed=3, policy=pol, lesson_ref=ref, num_tasks=80,
                                         baseline_success_rate=0.25, true_effect=0.55)
    early_peek = ho.PeekingContext(1, 1, 30, stopped_early_on_significance=True, sequential_alpha_spent=True)
    ev_pk = ho.evaluate_holdout_batch(
        obs, deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(allow_uncorrected_peeking=True), peeking=early_peek).evaluations[0]
    assert "peeking_violation" in ev_pk.failed_gate_codes and not ev_pk.causal_claim_permitted

    # Mixed HOLDOUT (by_lesson_task) + EXCLUDED delivered (non_rand_rows) triggers holdout_leakage_count=1.
    mixed = (
        _hobs("t-mx", "d-mx1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN, seq=1),
        _hobs("t-mx", "d-mx2", ref, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, delivered=True,
              exp=ho.ExposureEvidence.READ_ACK, in_denom=False, excl=True, seq=2))
    ev_mx = ho.evaluate_holdout_batch((*obs, *mixed), deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_mx.exposure.holdout_leakage_count == 1 and "holdout_contamination" in ev_mx.failed_gate_codes

    # Holdout row outside by_lesson_task (holdout_total == 0, non_focal=False invalid delivered) -> leakage_rate == 1.0.
    zero_ht = (_hobs("t-zh", "d-zh", _D2_REF := ho.LessonRef("les-zh", 0, 1, _D2), arm=ho.HoldoutArm.HOLDOUT,
                     delivered=True, exp=ho.ExposureEvidence.READ_ACK, in_denom=False),)
    ev_zh = ho.evaluate_holdout_batch(zero_ht, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_zh.itt.holdout_assigned_total == 0 and ev_zh.exposure.holdout_leakage_count == 1
    assert ev_zh.exposure.holdout_leakage_rate == pytest.approx(1.0)
    assert _D2_REF.lesson_id == "les-zh"

    # negative_harm_blocked_by_quality_gate -> relaxed missingness flips dormant_recommended=True.
    fx = json.loads((_REPO_ROOT / "tests" / "fixtures" / "sp6" / "holdout"
                     / "causal_gates_positive_and_negative_twins.json").read_text(encoding="utf-8"))
    harm_case = next(c for c in cast(list[dict[str, JsonValue]], fx["cases"])
                     if c["case_id"] == "negative_harm_blocked_by_quality_gate")
    h_obs = tuple(
        ho.HoldoutTrialObservation(
            task_id=cast(str, o["task_id"]), delivery_id=cast(str, o["delivery_id"]), seed=cast(int, o["seed"]),
            policy_version=cast(str, o["policy_version"]),
            policy_mode=ho.HoldoutPolicyMode(cast(str, o["policy_mode"])),
            lesson_ref=ho.LessonRef.from_dict(cast(dict[str, JsonValue], o["lesson_ref"])),
            arm=ho.HoldoutArm(cast(str, o["arm"])), delivered=cast(bool, o["delivered"]),
            selection_probability=cast(float, o["selection_probability"]),
            assignment_probability=cast(float, o["assignment_probability"]),
            exposure_evidence=ho.ExposureEvidence(cast(str, o["exposure_evidence"])),
            observation_completeness=ho.ObservationCompleteness(cast(str, o["observation_completeness"])),
            outcome=ho.TaskOutcomeValue(cast(str, o["outcome"])),
            within_outcome_window=cast(bool, o["within_outcome_window"]),
            carryover_detected=cast(bool, o["carryover_detected"]),
            in_denominator=cast(bool, o["in_denominator"]), is_excluded=cast(bool, o["is_excluded"]),
            prepare_task_mode=ho.PrepareTaskMode(cast(str, o["prepare_task_mode"])),
            candidate_kind=ho.CandidateKind(cast(str, o["candidate_kind"])))
        for o in cast(list[dict[str, object]], harm_case["observations"]))
    strict_ev = ho.evaluate_holdout_batch(h_obs, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    relaxed_ev = ho.evaluate_holdout_batch(
        h_obs, deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(max_missing_rate=0.9, max_differential_missingness=0.9)).evaluations[0]
    assert not strict_ev.dormant_recommended and "excessive_missingness" in strict_ev.failed_gate_codes
    assert (
        relaxed_ev.dormant_recommended and relaxed_ev.conclusion is ho.CausalConclusion.CAUSAL_HARM_DORMANT_RECOMMENDED
    )
