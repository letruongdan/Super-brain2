"""Executable oracle tests for SP6 randomized holdout design & simulator (spec §§12.2, 12.3, 19)."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from typing import cast

import pytest

from superbrain.application.sp6_holdout_report import (
    HoldoutStudyReportDto,
    OptionComparisonReportDto,
    build_holdout_report,
    build_option_comparison_report,
    default_open_policy_decisions,
)
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement.holdout import (
    BASE_COMMIT,
    SPEC_PATH,
    SPEC_SHA256,
    CandidateKind,
    CausalConclusion,
    DeliveryRequest,
    DeploymentMode,
    EvidenceLabel,
    ExposureEvidence,
    FocalSelectionStrategy,
    HoldoutArm,
    HoldoutCandidate,
    HoldoutPolicyConfig,
    HoldoutPolicyMode,
    HoldoutSimulator,
    HoldoutTrialObservation,
    LessonExclusionReason,
    LessonLifecycleState,
    LessonRef,
    ObservationCompleteness,
    PeekingContext,
    PrepareTaskMode,
    QualityGateConfig,
    TaskOutcomeValue,
    compute_request_digest,
    evaluate_holdout_batch,
    simulate_trial_observations,
)
from superbrain.domain.measurement.holdout._classify import parse_holdout_observation

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "sp6" / "holdout"
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64


def _load_fixture(name: str) -> dict[str, JsonValue]:
    raw = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    assert raw["spec_path"] == SPEC_PATH
    assert raw["spec_sha256"] == SPEC_SHA256
    assert raw["base_commit"] == BASE_COMMIT
    assert isinstance(raw["open_policy_decisions"], list) and raw["open_policy_decisions"]
    return cast(dict[str, JsonValue], raw)


def _parse_request(raw: dict[str, object]) -> DeliveryRequest:
    raw_cands = cast(list[dict[str, object]], raw["candidates"])
    cands = tuple(
        HoldoutCandidate(
            ref=LessonRef.from_dict(cast(dict[str, JsonValue], c["ref"])), kind=CandidateKind(cast(str, c["kind"])),
            lifecycle_state=LessonLifecycleState(cast(str, c["lifecycle_state"])),
            exclusion_reason=LessonExclusionReason(cast(str, c["exclusion_reason"])),
            selector_rank=cast(int, c["selector_rank"]), selector_score=cast(float, c["selector_score"]),
        )
        for c in raw_cands
    )
    return DeliveryRequest(
        delivery_id=cast(str, raw["delivery_id"]), task_id=cast(str, raw["task_id"]),
        principal_id=cast(str, raw["principal_id"]), repo_id=cast(str, raw["repo_id"]),
        checkout_id=cast(str, raw["checkout_id"]), idempotency_key=cast(str | None, raw["idempotency_key"]),
        mode=PrepareTaskMode(cast(str, raw["mode"])), candidates=cands, request_digest=cast(str, raw["request_digest"]),
    )


def _parse_observation(raw: dict[str, object]) -> HoldoutTrialObservation:
    return parse_holdout_observation(raw)


def _mk_obs(
    task_id: str, delivery_id: str, ref: LessonRef, *, arm: HoldoutArm = HoldoutArm.SHOW,
    delivered: bool = True, p_sel: float = 1.0, p_assign: float = 0.5,
    mode: HoldoutPolicyMode = HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    comp: ObservationCompleteness = ObservationCompleteness.COMPLETE,
    outcome: TaskOutcomeValue = TaskOutcomeValue.SUCCESS, in_denom: bool = True, excluded: bool = False,
    prep_mode: PrepareTaskMode = PrepareTaskMode.WORK, kind: CandidateKind = CandidateKind.LESSON,
    exp: ExposureEvidence | None = None,
) -> HoldoutTrialObservation:
    ev = exp if exp is not None else (ExposureEvidence.READ_ACK if delivered else ExposureEvidence.UNKNOWN)
    return HoldoutTrialObservation(
        task_id, delivery_id, 99, "sp6-twin-v1", mode, ref, arm, delivered, p_sel, p_assign, ev, comp, outcome,
        within_outcome_window=True, carryover_detected=False, in_denominator=in_denom,
        is_excluded=excluded, prepare_task_mode=prep_mode, candidate_kind=kind,
    )


def _obs_for(case: dict[str, object]) -> list[HoldoutTrialObservation]:
    return [_parse_observation(o) for o in cast(list[dict[str, object]], case["observations"])]


def test_package_layout_and_exact_measurement_init_bytes() -> None:
    init_path = REPO_ROOT / "src" / "superbrain" / "domain" / "measurement" / "__init__.py"
    assert init_path.read_bytes() == '"""SP6 measurement domain package (spec §12)."""\n'.encode()
    assert not (REPO_ROOT / "tests" / "domain" / "__init__.py").exists()
    design_doc = (REPO_ROOT / "docs" / "design" / "sp6-holdout-design.md").read_text(encoding="utf-8")
    assert SPEC_PATH in design_doc and SPEC_SHA256 in design_doc and BASE_COMMIT in design_doc


def test_option_i_vs_option_ii_comparison_and_canonical_dto() -> None:
    fixture = _load_fixture("option_comparison_multi_lesson_multi_delivery.json")
    cases = cast(list[dict[str, object]], fixture["cases"])
    cids = [cast(str, c["case_id"]) for c in cases]
    assert len(cids) == len(set(cids)) == 2
    for case in cases:
        assert cast(list[str], case["open_policy_decisions"])
        requests = tuple(_parse_request(r) for r in cast(list[dict[str, object]], case["requests"]))
        report = build_option_comparison_report(
            seed=cast(int, case["seed"]), policy_version_prefix=cast(str, case["policy_version_prefix"]),
            holdout_probability=cast(float, case["holdout_probability"]), requests=requests,
            focal_strategy=FocalSelectionStrategy(cast(str, case["focal_strategy"])),
        )
        assert isinstance(report, OptionComparisonReportDto) and dataclasses.is_dataclass(report)
        expected = cast(dict[str, object], case["expected"])
        assert report.option_i.to_dict() == expected["option_i"] and report.option_ii.to_dict() == expected["option_ii"]
        assert report.option_i.max_holdouts_per_task <= 1 and report.option_i.tasks_with_multiple_holdouts == 0
        assert report.option_ii.max_holdouts_per_task >= 2 and report.option_ii.tasks_with_multiple_holdouts >= 1
        assert report.option_i.multi_delivery_consistent and report.option_ii.multi_delivery_consistent
        for m in (HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
            sfx = "opt1" if m is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK else "opt2"
            pv = f"{cast(str, case['policy_version_prefix'])}-{sfx}"
            sm = HoldoutSimulator(seed=cast(int, case["seed"]), policy=HoldoutPolicyConfig(
                pv, m, cast(float, case["holdout_probability"]),
                focal_strategy=FocalSelectionStrategy(cast(str, case["focal_strategy"]))))
            for rq in requests:
                rc = sm.assign_delivery(rq)
                for cand, a in zip(rq.candidates, rc.assignments, strict=True):
                    assert a.policy_version == pv
                    if rq.mode is PrepareTaskMode.DISCOVER:
                        assert not rc.in_denominator and a.arm is HoldoutArm.OUT_OF_SCOPE_DISCOVER
                        assert not a.in_denominator and a.delivered is (
                            cand.kind is CandidateKind.HANDOFF and cand.lifecycle_state is LessonLifecycleState.ACTIVE)
                    elif cand.lifecycle_state is not LessonLifecycleState.ACTIVE:
                        assert a.arm is HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered and not a.in_denominator
                    elif cand.exclusion_reason is not LessonExclusionReason.NONE:
                        assert a.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW and a.delivered and not a.in_denominator
                    elif cand.kind is CandidateKind.SKILL:
                        assert a.arm is HoldoutArm.NOT_ELIGIBLE_SKILL and a.delivered and not a.in_denominator
        inv = cast(dict[str, bool] | None, expected.get("invariants"))
        if case["case_id"] == "top_rank_focal_vs_independent":
            assert inv is not None
        if inv is not None:
            assert inv["option_i_max_holdouts_per_task_le_1"] is (report.option_i.max_holdouts_per_task <= 1)
            assert inv["option_ii_has_multi_holdout_tasks"] is (report.option_ii.tasks_with_multiple_holdouts >= 1)
            assert inv["both_multi_delivery_consistent"] is (
                report.option_i.multi_delivery_consistent and report.option_ii.multi_delivery_consistent)
            assert inv["excluded_and_skills_never_held_out"] is True
        encoded = report.to_json()
        assert encoded.encode("utf-8") == canonical_json(report.to_dict())
        parsed = json.loads(encoded)
        assert parsed["spec"]["spec_sha256"] == SPEC_SHA256
        assert parsed["recommended_policy_mode"] == HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK.value


def test_retry_idempotency_multi_delivery_and_exclusions() -> None:
    fixture = _load_fixture("option_comparison_multi_lesson_multi_delivery.json")
    case0 = cast(list[dict[str, object]], fixture["cases"])[0]
    requests = [_parse_request(r) for r in cast(list[dict[str, object]], case0["requests"])]
    conflict_req = _parse_request(cast(dict[str, object], case0["idempotency_conflict_request"]))

    for mode in (HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        sim = HoldoutSimulator(seed=20261206, policy=HoldoutPolicyConfig(
            policy_version=f"v-{mode.value}", mode=mode, holdout_probability=0.30))
        first, retry, second_delivery = (
            sim.assign_delivery(requests[0]), sim.assign_delivery(requests[1]), sim.assign_delivery(requests[2]))
        assert first.replayed_from_idempotency is False and retry.replayed_from_idempotency is True
        assert retry.delivery_id == first.delivery_id and retry.assignments == first.assignments
        assert second_delivery.delivery_id != first.delivery_id and second_delivery.consistent_with_prior_task_delivery
        for a1, a2 in zip(first.assignments, second_delivery.assignments, strict=True):
            assert a1.ref == a2.ref and a1.arm == a2.arm

        with pytest.raises(BrainError) as exc_info:
            sim.assign_delivery(conflict_req)
        assert exc_info.value.code is ErrorCode.IDEMPOTENCY_CONFLICT

        # Task 2 focal becomes quarantined before Delivery 2 -> Option (i) never flips to a second focal lesson.
        d3 = sim.assign_delivery(requests[3])
        d4 = sim.assign_delivery(requests[4])
        assert d4.assignments[0].arm is HoldoutArm.INELIGIBLE_INACTIVE
        assert d4.assignments[0].delivered is False
        assert d4.consistent_with_prior_task_delivery is True
        if mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK:
            assert all(a.arm is not HoldoutArm.HOLDOUT for a in d4.assignments)
            assert d4.focal_lesson_ref == d3.focal_lesson_ref

        # All excluded classes + inactive/skills/discover follow delivery & denominator invariants.
        for req in requests[5:]:
            rec = sim.assign_delivery(req)
            for cand, a in zip(req.candidates, rec.assignments, strict=True):
                if req.mode is PrepareTaskMode.DISCOVER:
                    assert not rec.in_denominator and a.arm is HoldoutArm.OUT_OF_SCOPE_DISCOVER
                    assert not a.in_denominator and a.delivered is (
                        cand.kind is CandidateKind.HANDOFF and cand.lifecycle_state is LessonLifecycleState.ACTIVE)
                elif cand.lifecycle_state is not LessonLifecycleState.ACTIVE:
                    assert a.arm is HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered and not a.in_denominator
                elif cand.exclusion_reason is not LessonExclusionReason.NONE:
                    assert a.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW and a.delivered and not a.in_denominator
                elif cand.kind is CandidateKind.SKILL:
                    assert a.arm is HoldoutArm.NOT_ELIGIBLE_SKILL and a.delivered and not a.in_denominator


def test_causal_quality_gates_positive_and_negative_twins() -> None:
    fixture = _load_fixture("causal_gates_positive_and_negative_twins.json")
    cases = cast(list[dict[str, object]], fixture["cases"])
    cids = [cast(str, c["case_id"]) for c in cases]
    assert len(cids) == len(set(cids)) == 9
    for case in cases:
        assert cast(list[str], case["open_policy_decisions"])
        observations = tuple(_parse_observation(o) for o in cast(list[dict[str, object]], case["observations"]))
        peek_raw = cast(dict[str, object], case["peeking"])
        peeking = PeekingContext(
            peek_count=cast(int, peek_raw["peek_count"]), allowed_peeks=cast(int, peek_raw["allowed_peeks"]),
            planned_n_per_arm=cast(int, peek_raw["planned_n_per_arm"]),
            stopped_early_on_significance=cast(bool, peek_raw["stopped_early_on_significance"]),
            sequential_alpha_spent=cast(bool, peek_raw["sequential_alpha_spent"]))
        report = build_holdout_report(observations, deployment_mode=DeploymentMode(cast(str, case["deployment_mode"])),
                                      peeking=peeking)
        assert isinstance(report, HoldoutStudyReportDto) and report.to_json().encode("utf-8") == canonical_json(
            report.to_dict()) and len(report.lessons) == 1
        row = report.lessons[0]
        exp = cast(dict[str, object], case["expected"])
        assert set(exp) <= {
            "pipeline_has_valid_assignments", "causal_claim_permitted", "causal_benefit_supported",
            "evidence_label", "conclusion", "dormant_recommended", "failed_gate_codes", "required_failed_codes",
        }
        assert row.pipeline_has_valid_assignments is exp["pipeline_has_valid_assignments"]
        assert row.causal_claim_permitted is exp["causal_claim_permitted"]
        assert row.causal_benefit_supported is exp["causal_benefit_supported"]
        assert row.evidence_label.value == exp["evidence_label"]
        assert row.conclusion.value == exp["conclusion"]
        if "dormant_recommended" in exp:
            assert row.dormant_recommended is exp["dormant_recommended"]
        if "failed_gate_codes" in exp:
            assert list(row.failed_gate_codes) == exp["failed_gate_codes"]
        for req_code in cast(list[str], exp.get("required_failed_codes", [])):
            assert req_code in row.failed_gate_codes
        assert row.exposure.is_primary_itt is False
        assert any("served_only" in msg for msg in row.exposure.proxy_assumptions)
        if case["case_id"] == "negative_critical_low_read_ack_high_served_only":
            assert row.exposure.read_ack.coverage_within_show == pytest.approx(0.20)
            assert row.exposure.served_only.coverage_within_show == pytest.approx(0.70)


def test_edge_invariants_restore_epoch_dedup_and_bh_multiplicity() -> None:
    raw_cases = cast(list[dict[str, object]], _load_fixture("edge_invariants_restore_epoch_and_dedup.json")["cases"])
    cids = [cast(str, c["case_id"]) for c in raw_cases]
    assert len(cids) == len(set(cids)) == 4
    cases = {cast(str, c["case_id"]): c for c in raw_cases}
    c_iso = cases["restore_epoch_isolation_dedup_oow_exclusions"]
    ei = cast(dict[str, JsonValue], c_iso["expected"])
    ri = build_holdout_report(_obs_for(c_iso), deployment_mode=DeploymentMode(cast(str, c_iso["deployment_mode"])))
    assert ri.num_hypotheses_tested == ei["num_hypotheses_tested"]
    bep = {row.lesson_ref.revision_epoch: row for row in ri.lessons}
    assert set(bep) == {0, 1} and bep[0].deduplicated_delivery_rows == ei["e0_deduplicated_delivery_rows"]
    assert (bep[0].itt.show_assigned_total, bep[0].itt.show_complete_count, bep[0].itt.show_incomplete_count) == (
        ei["e0_show_assigned_total"], ei["e0_show_complete_count"], ei["e0_show_incomplete_count"])
    ex = cast(dict[str, int], ei["excluded_counts"])
    assert (ri.exclusions.discover_out_of_scope, ri.exclusions.excluded_always_show,
            ri.exclusions.skills_not_eligible) == (
        ex["discover_out_of_scope"], ex["excluded_always_show"], ex["skills_not_eligible"])
    c_fl = cases["negative_inconsistent_task_arm_across_deliveries"]
    ef = cast(dict[str, JsonValue], c_fl["expected"])
    rf = build_holdout_report(
        _obs_for(c_fl), deployment_mode=DeploymentMode(cast(str, c_fl["deployment_mode"]))).lessons[0]
    assert (rf.pipeline_has_valid_assignments is ef["pipeline_has_valid_assignments"]
            and rf.conclusion.value == ef["conclusion"] and rf.evidence_label.value == ef["evidence_label"])
    c_ex = cases["negative_excluded_lesson_put_in_holdout"]
    rex = build_holdout_report(_obs_for(c_ex), deployment_mode=DeploymentMode(cast(str, c_ex["deployment_mode"])))
    assert list(rex.pipeline_violations) == cast(dict[str, JsonValue], c_ex["expected"])["pipeline_violations"]
    assert rex.lessons == ()
    c_bh = cases["bh_multiplicity_controls_borderline_raw_p"]
    eb = cast(dict[str, JsonValue], c_bh["expected"])
    rbh = build_holdout_report(_obs_for(c_bh), deployment_mode=DeploymentMode(cast(str, c_bh["deployment_mode"])))
    assert rbh.num_hypotheses_tested == eb["num_hypotheses_tested"]
    al = next(r for r in rbh.lessons if r.lesson_ref.lesson_id == "les-alpha")
    assert (al.itt.raw_p_value is not None and al.itt.raw_p_value < 0.05) is eb["les_alpha_raw_p_lt_0_05"]
    adj_gt = al.itt.adjusted_p_value is not None and al.itt.adjusted_p_value > 0.05
    assert adj_gt is eb["les_alpha_adjusted_p_gt_0_05"]
    assert (al.causal_benefit_supported is eb["les_alpha_causal_benefit_supported"]
            and al.conclusion.value == eb["les_alpha_conclusion"])


def test_fail_closed_validation_and_mutation_oracles() -> None:
    ref = LessonRef("les-fail", 0, 1, DIGEST_A)
    empty_report = build_holdout_report(())
    assert empty_report.num_hypotheses_tested == 0 and empty_report.lessons == ()
    # Missing outcome cannot masquerade as success or complete; skill holdout disabled in rev 17; floor >= 30.
    for comp_bad, out_bad in (
        (ObservationCompleteness.MISSING, TaskOutcomeValue.SUCCESS),
        (ObservationCompleteness.COMPLETE, TaskOutcomeValue.UNKNOWN),
        (ObservationCompleteness.PARTIAL, TaskOutcomeValue.SUCCESS),
        (ObservationCompleteness.PARTIAL, TaskOutcomeValue.FAILURE),
        (ObservationCompleteness.PENDING, TaskOutcomeValue.SUCCESS),
        (ObservationCompleteness.PENDING, TaskOutcomeValue.FAILURE),
    ):
        with pytest.raises(BrainError):
            HoldoutTrialObservation("t-b", "d-b", 1, "p-v1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref,
                                    HoldoutArm.SHOW, True, 1.0, 0.5, ExposureEvidence.READ_ACK, comp_bad, out_bad)
    with pytest.raises(BrainError):
        HoldoutPolicyConfig("p-v1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.25, skill_holdout_enabled=True)
    with pytest.raises(BrainError):
        QualityGateConfig(min_records_per_arm=29)

    # Positive twin mutated with holdout contamination & mixed policy version MUST fail causal gates.
    fixture = _load_fixture("causal_gates_positive_and_negative_twins.json")
    pos_obs = _obs_for(cast(list[dict[str, object]], fixture["cases"])[0])
    first_h = next(i for i, o in enumerate(pos_obs) if o.arm is HoldoutArm.HOLDOUT)
    first_s = next(i for i, o in enumerate(pos_obs) if o.arm is HoldoutArm.SHOW)
    mutated = list(pos_obs)
    mutated[first_h] = dataclasses.replace(mutated[first_h], exposure_evidence=ExposureEvidence.READ_ACK)
    mutated[first_s] = dataclasses.replace(mutated[first_s], policy_version="sp6-eval-v2")
    ev_mut = evaluate_holdout_batch(mutated, deployment_mode=DeploymentMode.MULTI_USER).evaluations[0]
    assert not ev_mut.pipeline_has_valid_assignments and not ev_mut.causal_claim_permitted
    assert ev_mut.evidence_label is EvidenceLabel.CORRELATIONAL
    assert set(ev_mut.failed_gate_codes) == {"holdout_contamination", "pipeline_assignment_invalid"}


def test_option_i_cross_lesson_per_task_limit_positive_and_negative_twins() -> None:
    ref_a, ref_b = LessonRef("les-a", 0, 1, DIGEST_A), LessonRef("les-b", 0, 1, DIGEST_B)
    neg_two_denom = evaluate_holdout_batch((
        _mk_obs("t-shared", "d-1", ref_a, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-shared", "d-1", ref_b, arm=HoldoutArm.SHOW, delivered=True, in_denom=True),
    ))
    assert "option_i_multiple_lessons_in_task" in neg_two_denom.pipeline_violations
    assert all(
        not ev.pipeline_has_valid_assignments and ev.conclusion is CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
        for ev in neg_two_denom.evaluations
    )
    neg_two_holdouts = evaluate_holdout_batch((
        _mk_obs("t-h", "d-2", ref_a, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-h", "d-2", ref_b, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=False)))
    assert {"option_i_multiple_lessons_in_task", "holdout_excluded_from_denominator"} <= set(
        neg_two_holdouts.pipeline_violations)
    neg_mixed_mode = evaluate_holdout_batch((
        _mk_obs("t-mix", "d-3", ref_a, mode=HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK),
        _mk_obs("t-mix", "d-3", ref_b, mode=HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON)))
    assert "mixed_task_policy_modes" in neg_mixed_mode.pipeline_violations
    pos_single_focal = evaluate_holdout_batch((
        _mk_obs("t-shared", "d-4", ref_a, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-shared", "d-4", ref_b, arm=HoldoutArm.SHOW, delivered=True, in_denom=False)))
    assert pos_single_focal.pipeline_violations == () and pos_single_focal.excluded_non_focal_count == 1
    assert len(pos_single_focal.evaluations) == 1 and pos_single_focal.evaluations[0].pipeline_has_valid_assignments


def test_out_of_scope_skill_excluded_and_denominator_fail_closed_twins() -> None:
    ref = LessonRef("les-scope", 0, 1, DIGEST_A)
    bad_cases = (
        (_mk_obs("t-s1", "d-s1", ref, kind=CandidateKind.SKILL, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
         {"skill_held_out_in_rev17", "skill_in_denominator_in_rev17"}),
        (_mk_obs("t-s2", "d-s2", ref, kind=CandidateKind.SKILL, arm=HoldoutArm.SHOW, delivered=True, in_denom=True),
         {"skill_in_denominator_in_rev17"}),
        (_mk_obs("t-d1", "d-d1", ref, prep_mode=PrepareTaskMode.DISCOVER, arm=HoldoutArm.HOLDOUT,
                 delivered=False, in_denom=True), {"discover_mode_in_denominator_or_held_out"}),
        (_mk_obs("t-e1", "d-e1", ref, excluded=True, arm=HoldoutArm.SHOW, delivered=True, in_denom=True),
         {"excluded_lesson_in_denominator"}),
        (_mk_obs("t-h1", "d-h1", ref, kind=CandidateKind.HANDOFF, arm=HoldoutArm.SHOW, delivered=True, in_denom=True),
         {"excluded_lesson_in_denominator"}),
        (_mk_obs("t-nh", "d-nh", ref, arm=HoldoutArm.HOLDOUT, delivered=False, in_denom=False),
         {"holdout_excluded_from_denominator"}))
    for bad_obs, expected_codes in bad_cases:
        res = evaluate_holdout_batch((bad_obs,))
        assert res.evaluations == () and expected_codes <= set(res.pipeline_violations)

    pos_clean = evaluate_holdout_batch((
        _mk_obs("t-ok-l", "d-ok-1", ref, arm=HoldoutArm.SHOW, delivered=True, in_denom=True),
        _mk_obs("t-ok-d", "d-ok-2", ref, prep_mode=PrepareTaskMode.DISCOVER, arm=HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                delivered=False, comp=ObservationCompleteness.MISSING,
                outcome=TaskOutcomeValue.UNKNOWN, in_denom=False),
        _mk_obs("t-ok-h", "d-ok-3", ref, kind=CandidateKind.HANDOFF, arm=HoldoutArm.EXCLUDED_ALWAYS_SHOW,
                delivered=True, excluded=True, in_denom=False),
        _mk_obs("t-ok-s", "d-ok-4", LessonRef("sk-1", 0, 1, DIGEST_B), kind=CandidateKind.SKILL,
                arm=HoldoutArm.NOT_ELIGIBLE_SKILL, delivered=True, in_denom=False)))
    assert pos_clean.pipeline_violations == () and (pos_clean.excluded_discover_count,
        pos_clean.excluded_safety_pref_handoff_count, pos_clean.excluded_skill_count) == (1, 1, 1) and len(
        pos_clean.evaluations) == 1 and pos_clean.evaluations[0].pipeline_has_valid_assignments


def _mk_req(
    deliv_id: str, task_id: str, principal_id: str, idem: str, cands: tuple[HoldoutCandidate, ...]
) -> DeliveryRequest:
    digest = compute_request_digest(mode=PrepareTaskMode.WORK, task_id=task_id, principal_id=principal_id,
                                    repo_id="repo-1", checkout_id="co-1", candidates=cands)
    return DeliveryRequest(deliv_id, task_id, principal_id, "repo-1", "co-1", idem, PrepareTaskMode.WORK, cands, digest)


def test_multi_delivery_order_independence_and_option_i_delivery2_propensity() -> None:
    ref = LessonRef("les-md", 0, 1, DIGEST_A)
    r_comp = _mk_obs("t-md", "d-1", ref, comp=ObservationCompleteness.COMPLETE, outcome=TaskOutcomeValue.FAILURE)
    for other_comp in (ObservationCompleteness.PENDING, ObservationCompleteness.MISSING):
        r_other = _mk_obs("t-md", "d-2", ref, comp=other_comp, outcome=TaskOutcomeValue.UNKNOWN)
        for pair in ((r_comp, r_other), (r_other, r_comp)):
            ev = evaluate_holdout_batch(pair).evaluations[0]
            assert ev.pipeline_has_valid_assignments is True
            assert ev.itt.show_complete_count == 1 and ev.itt.show_success_count == 0

    r_succ = _mk_obs("t-md", "d-2", ref, comp=ObservationCompleteness.COMPLETE, outcome=TaskOutcomeValue.SUCCESS)
    for bad_pair in ((r_comp, r_succ), (r_succ, r_comp)):
        bad_ev = evaluate_holdout_batch(bad_pair).evaluations[0]
        assert not bad_ev.pipeline_has_valid_assignments and (
            bad_ev.conclusion is CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
        ) and "conflicting_task_outcomes" in bad_ev.quality_checks[0].observed

    drift_ev = evaluate_holdout_batch((r_comp, _mk_obs("t-md", "d-2", ref, p_sel=0.25))).evaluations[0]
    assert drift_ev.pipeline_has_valid_assignments is False
    assert "inconsistent_task_propensity" in drift_ev.quality_checks[0].observed

    refs = (LessonRef("les-1", 0, 1, DIGEST_A), LessonRef("les-2", 0, 1, DIGEST_B),
            LessonRef("les-3", 0, 1, "sha256:" + "c" * 64))
    c1 = tuple(HoldoutCandidate(ref=r, kind=CandidateKind.LESSON) for r in refs)
    c2 = (c1[0], dataclasses.replace(c1[1], lifecycle_state=LessonLifecycleState.DORMANT),
          dataclasses.replace(c1[2], exclusion_reason=LessonExclusionReason.SAFETY))
    policy = HoldoutPolicyConfig("v-u1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.30,
                                 focal_strategy=FocalSelectionStrategy.UNIFORM_ELIGIBLE)
    sim = HoldoutSimulator(seed=7, policy=policy)
    d_a = sim.assign_delivery(_mk_req("del-a", "task-u", "prin-1", "sim-idem-u-00000001", c1))
    assert d_a.focal_lesson_ref is not None
    c2_keep = tuple(c for c in c1 if c.ref == d_a.focal_lesson_ref)
    d_b = sim.assign_delivery(_mk_req("del-b", "task-u", "prin-1", "sim-idem-u-00000002", c2_keep))
    a_focal = next(a for a in d_a.assignments if a.ref == d_a.focal_lesson_ref)
    b_focal = next(a for a in d_b.assignments if a.ref == d_a.focal_lesson_ref)
    assert d_b.consistent_with_prior_task_delivery is True
    assert a_focal.selection_probability == pytest.approx(1.0 / 3.0)
    assert b_focal.selection_probability == pytest.approx(a_focal.selection_probability)
    # Pool expansion or focal deactivation preserves Delivery-1 p_select and never flips focal.
    les4 = HoldoutCandidate(ref=LessonRef("les-4", 0, 1, "sha256:" + "d" * 64), kind=CandidateKind.LESSON)
    d_grow = sim.assign_delivery(_mk_req("del-g", "task-u", "prin-1", "sim-idem-u-00000004", (*c1, les4)))
    assert next(a for a in d_grow.assignments if a.ref == d_a.focal_lesson_ref).selection_probability == pytest.approx(
        1.0 / 3.0
    )
    c_inact = tuple(
        dataclasses.replace(c, lifecycle_state=LessonLifecycleState.DORMANT) if c.ref == d_a.focal_lesson_ref else c
        for c in c1)
    d_inact = sim.assign_delivery(_mk_req("del-i", "task-u", "prin-1", "sim-idem-u-00000005", c_inact))
    assert d_inact.consistent_with_prior_task_delivery
    assert all(a.arm is not HoldoutArm.HOLDOUT for a in d_inact.assignments)
    other = next(a for a in d_inact.assignments if a.ref != d_a.focal_lesson_ref)
    assert other.selection_probability == pytest.approx(1.0 / 3.0)
    # Cross-principal task reuse fails closed BEFORE reading or mutating task state.
    with pytest.raises(BrainError) as exc_ctx:
        sim.assign_delivery(_mk_req("del-c", "task-u", "prin-other", "sim-idem-u-00000003", c2))
    assert exc_ctx.value.code is ErrorCode.IDENTITY_MISMATCH


def test_dto_doc_fixture_open_decision_parity_and_carryover_cooldown() -> None:
    dto_list = default_open_policy_decisions()
    dto_decisions = {d.decision_id: d.status for d in dto_list}
    assert len(dto_list) == 10 and set(dto_decisions) == {f"D-H{i}" for i in range(1, 11)}
    doc_text = (REPO_ROOT / "docs" / "design" / "sp6-holdout-design.md").read_text(encoding="utf-8")
    doc_rows = re.findall(r"^\|\s*\*\*(D-H\d+)\*\*\s*\|\s*[^|]+\|\s*`([^`]+)`\s*\|", doc_text, flags=re.MULTILINE)
    assert len(doc_rows) == 10 and {did: st for did, st in doc_rows} == dto_decisions
    for fname, exp_ids in (
        ("option_comparison_multi_lesson_multi_delivery.json", {"D-H1", "D-H2", "D-H3"}),
        ("causal_gates_positive_and_negative_twins.json", {"D-H6", "D-H8", "D-H9", "D-H10"}),
        ("edge_invariants_restore_epoch_and_dedup.json", {"D-H2", "D-H3", "D-H4", "D-H8"}),
    ):
        raw = _load_fixture(fname)
        items = cast(list[dict[str, str]], raw["open_policy_decisions"])
        ids = [i["decision_id"] for i in items]
        assert len(ids) == len(set(ids)) and set(ids) == exp_ids
        assert all(dto_decisions[k] == i["status"] for k, i in zip(ids, items, strict=True))
        for c in cast(list[dict[str, object]], raw["cases"]):
            c_ids = cast(list[str], c["open_policy_decisions"])
            assert c_ids and len(c_ids) == len(set(c_ids)) and set(c_ids) <= set(ids)
    ref = LessonRef("les-cool", 0, 1, DIGEST_A)
    p_cool = HoldoutPolicyConfig("v-cool", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, carryover_cooldown_tasks=2)
    p_zero = HoldoutPolicyConfig("v-zero", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, carryover_cooldown_tasks=0)
    obs_cool = simulate_trial_observations(seed=11, policy=p_cool, lesson_ref=ref, num_tasks=80,
        baseline_success_rate=0.4, true_effect=0.4, read_ack_rate=0.9, served_only_rate=0.05)
    obs_zero = simulate_trial_observations(seed=11, policy=p_zero, lesson_ref=ref, num_tasks=80,
        baseline_success_rate=0.4, true_effect=0.4, read_ack_rate=0.9, served_only_rate=0.05)
    ev_cool = evaluate_holdout_batch(obs_cool, deployment_mode=DeploymentMode.MULTI_USER).evaluations[0]
    ev_zero = evaluate_holdout_batch(obs_zero, deployment_mode=DeploymentMode.MULTI_USER).evaluations[0]
    assert "carryover_violation" in ev_cool.failed_gate_codes and not ev_cool.causal_claim_permitted
    assert ev_zero.causal_claim_permitted and ev_zero.conclusion is CausalConclusion.CAUSAL_BENEFIT_SUPPORTED
