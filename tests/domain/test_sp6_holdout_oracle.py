"""Executable oracle tests for SP6 randomized holdout design & simulator (spec §§12.2, 12.3, 19)."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement.holdout._classify import parse_holdout_observation

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "sp6" / "holdout"
DIGEST_A, DIGEST_B = "sha256:" + "a" * 64, "sha256:" + "b" * 64
def _dm(case: dict[str, object]) -> ho.DeploymentMode:
    return ho.DeploymentMode(cast(str, case["deployment_mode"]))


def _load_fixture(name: str) -> dict[str, JsonValue]:
    raw = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    assert raw["spec_path"] == ho.SPEC_PATH
    assert raw["spec_sha256"] == ho.SPEC_SHA256
    assert raw["base_commit"] == ho.BASE_COMMIT
    assert isinstance(raw["open_policy_decisions"], list) and raw["open_policy_decisions"]
    return cast(dict[str, JsonValue], raw)


def _parse_request(raw: dict[str, object]) -> ho.DeliveryRequest:
    cands = tuple(ho.HoldoutCandidate(
        ref=ho.LessonRef.from_dict(cast(dict[str, JsonValue], c["ref"])), kind=ho.CandidateKind(cast(str, c["kind"])),
        lifecycle_state=ho.LessonLifecycleState(cast(str, c["lifecycle_state"])),
        exclusion_reason=ho.LessonExclusionReason(cast(str, c["exclusion_reason"])),
        selector_rank=cast(int, c["selector_rank"]), selector_score=cast(float, c["selector_score"]))
        for c in cast(list[dict[str, object]], raw["candidates"]))
    return ho.DeliveryRequest(
        cast(str, raw["delivery_id"]), cast(str, raw["task_id"]), cast(str, raw["principal_id"]),
        cast(str, raw["repo_id"]), cast(str, raw["checkout_id"]), cast(str | None, raw["idempotency_key"]),
        ho.PrepareTaskMode(cast(str, raw["mode"])), cands, cast(str, raw["request_digest"]))
def _parse_observation(raw: dict[str, object]) -> ho.HoldoutTrialObservation:
    return parse_holdout_observation(raw)
def _mk_obs(
    task_id: str, delivery_id: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, p_sel: float = 1.0, p_assign: float = 0.5,
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    outcome: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True, excluded: bool = False,
    prep_mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    exp: ho.ExposureEvidence | None = None,
) -> ho.HoldoutTrialObservation:
    ev = exp if exp is not None else (ho.ExposureEvidence.READ_ACK if delivered else ho.ExposureEvidence.UNKNOWN)
    return ho.HoldoutTrialObservation(
        task_id, delivery_id, 99, "sp6-twin-v1", mode, ref, arm, delivered, p_sel, p_assign, ev, comp, outcome,
        within_outcome_window=True, carryover_detected=False, in_denominator=in_denom,
        is_excluded=excluded, prepare_task_mode=prep_mode, candidate_kind=kind)


def _obs_for(case: dict[str, object]) -> list[ho.HoldoutTrialObservation]:
    return [_parse_observation(o) for o in cast(list[dict[str, object]], case["observations"])]


def test_package_layout_and_exact_measurement_init_bytes() -> None:
    init_path = REPO_ROOT / "src" / "superbrain" / "domain" / "measurement" / "__init__.py"
    assert init_path.read_bytes() == '"""SP6 measurement domain package (spec §12)."""\n'.encode()
    assert not (REPO_ROOT / "tests" / "domain" / "__init__.py").exists()
    design_doc = (REPO_ROOT / "docs" / "design" / "sp6-holdout-design.md").read_text(encoding="utf-8")
    assert ho.SPEC_PATH in design_doc and ho.SPEC_SHA256 in design_doc and ho.BASE_COMMIT in design_doc


def test_option_i_vs_option_ii_comparison_and_canonical_dto() -> None:
    fixture = _load_fixture("option_comparison_multi_lesson_multi_delivery.json")
    cases = cast(list[dict[str, object]], fixture["cases"])
    cids = [cast(str, c["case_id"]) for c in cases]
    assert len(cids) == len(set(cids)) == 2
    for case in cases:
        assert cast(list[str], case["open_policy_decisions"])
        requests = tuple(_parse_request(r) for r in cast(list[dict[str, object]], case["requests"]))
        comparison = ho.compare_option_i_vs_option_ii(
            seed=cast(int, case["seed"]), policy_version_prefix=cast(str, case["policy_version_prefix"]),
            holdout_probability=cast(float, case["holdout_probability"]), requests=requests,
            focal_strategy=ho.FocalSelectionStrategy(cast(str, case["focal_strategy"])))
        report = h_app.option_comparison_to_dto(comparison)
        assert isinstance(report, h_app.OptionComparisonReportDto) and dataclasses.is_dataclass(report)
        expected = cast(dict[str, object], case["expected"])
        assert report.option_i.to_dict() == expected["option_i"] and report.option_ii.to_dict() == expected["option_ii"]
        assert report.option_i.max_holdouts_per_task <= 1 and report.option_i.tasks_with_multiple_holdouts == 0
        assert report.option_ii.max_holdouts_per_task >= 2 and report.option_ii.tasks_with_multiple_holdouts >= 1
        assert report.option_i.multi_delivery_consistent and report.option_ii.multi_delivery_consistent
        for summary, sfx in ((comparison.option_i, "opt1"), (comparison.option_ii, "opt2")):
            pv = f"{cast(str, case['policy_version_prefix'])}-{sfx}"
            work_recs = [r for r in summary.records if r.prepare_task_mode is ho.PrepareTaskMode.WORK]
            assert len(summary.records) == len(requests) and work_recs[1].replayed_from_idempotency
            assert work_recs[1].assignments == work_recs[0].assignments
            for rq, rc in zip(requests, summary.records, strict=True):
                assert rc.delivery_id == rq.delivery_id and rc.task_id == rq.task_id
                held_refs = [a.ref for a in rc.assignments if a.arm is ho.HoldoutArm.HOLDOUT]
                if sfx == "opt1" and rq.mode is ho.PrepareTaskMode.WORK:
                    assert len(held_refs) <= 1 and (not held_refs or held_refs[0] == rc.focal_lesson_ref)
                for cand, a in zip(rq.candidates, rc.assignments, strict=True):
                    assert a.policy_version == pv
                    if rq.mode is ho.PrepareTaskMode.DISCOVER:
                        assert not rc.in_denominator and a.arm is ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER
                        assert not a.in_denominator and a.delivered is (
                            cand.kind is ho.CandidateKind.HANDOFF
                            and cand.lifecycle_state is ho.LessonLifecycleState.ACTIVE)
                    elif cand.lifecycle_state is not ho.LessonLifecycleState.ACTIVE:
                        assert a.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered and not a.in_denominator
                    elif cand.exclusion_reason is not ho.LessonExclusionReason.NONE:
                        assert a.arm is ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW and a.delivered and not a.in_denominator
                    elif cand.kind is ho.CandidateKind.SKILL:
                        assert a.arm is ho.HoldoutArm.NOT_ELIGIBLE_SKILL and a.delivered and not a.in_denominator
                    elif a.in_denominator:
                        assert a.arm in (ho.HoldoutArm.SHOW, ho.HoldoutArm.HOLDOUT) and (
                            a.delivered is (a.arm is ho.HoldoutArm.SHOW))
                    else:
                        assert sfx == "opt1" and a.arm is ho.HoldoutArm.SHOW and a.delivered and (
                            cand.ref != rc.focal_lesson_ref)
            assert work_recs[4].delivery_id == "del-04" and (
                work_recs[4].assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE)
            if sfx == "opt1":
                assert work_recs[4].focal_lesson_ref == work_recs[3].focal_lesson_ref
        orig_map = {(r.delivery_id, a.ref): a.arm for r in comparison.option_ii.records for a in r.assignments}
        r_sw_h = next(r for r in comparison.option_ii.records
                      if not r.replayed_from_idempotency and r.prepare_task_mode is ho.PrepareTaskMode.WORK
                      for a in r.assignments if a.arm is ho.HoldoutArm.HOLDOUT)
        a_sw_h = next(a for a in r_sw_h.assignments if a.arm is ho.HoldoutArm.HOLDOUT)
        r_sw_s = next(r for r in comparison.option_ii.records
                      if not r.replayed_from_idempotency and r.prepare_task_mode is ho.PrepareTaskMode.WORK
                      and r.task_id != r_sw_h.task_id
                      for a in r.assignments if a.arm is ho.HoldoutArm.SHOW and a.in_denominator)
        a_sw_s = next(a for a in r_sw_s.assignments if a.arm is ho.HoldoutArm.SHOW and a.in_denominator)
        swapped = {**orig_map, (r_sw_h.delivery_id, a_sw_h.ref): ho.HoldoutArm.SHOW,
                   (r_sw_s.delivery_id, a_sw_s.ref): ho.HoldoutArm.HOLDOUT}
        assert list(swapped.values()).count(ho.HoldoutArm.SHOW) == list(orig_map.values()).count(ho.HoldoutArm.SHOW)
        assert list(swapped.values()).count(ho.HoldoutArm.HOLDOUT) == (
            list(orig_map.values()).count(ho.HoldoutArm.HOLDOUT))
        assert swapped != orig_map
        inv = cast(dict[str, bool] | None, expected.get("invariants"))
        if case["case_id"] == "top_rank_focal_vs_independent":
            assert inv is not None
        if inv is not None:
            never_held = all(
                a.arm is not ho.HoldoutArm.HOLDOUT
                for summary in (comparison.option_i, comparison.option_ii)
                for rq, rc in zip(requests, summary.records, strict=True)
                for cand, a in zip(rq.candidates, rc.assignments, strict=True)
                if cand.exclusion_reason is not ho.LessonExclusionReason.NONE
                or cand.kind is not ho.CandidateKind.LESSON)
            assert inv["option_i_max_holdouts_per_task_le_1"] is (report.option_i.max_holdouts_per_task <= 1)
            assert inv["option_ii_has_multi_holdout_tasks"] is (report.option_ii.tasks_with_multiple_holdouts >= 1)
            assert inv["both_multi_delivery_consistent"] is (
                report.option_i.multi_delivery_consistent and report.option_ii.multi_delivery_consistent)
            assert inv["excluded_and_skills_never_held_out"] is never_held
        encoded = report.to_json()
        assert encoded.encode("utf-8") == canonical_json(report.to_dict()) and (
            json.loads(encoded)["spec"]["spec_sha256"] == ho.SPEC_SHA256)
        assert json.loads(encoded)["recommended_policy_mode"] == ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK.value
def test_retry_idempotency_multi_delivery_and_exclusions() -> None:
    fixture = _load_fixture("option_comparison_multi_lesson_multi_delivery.json")
    case0 = cast(list[dict[str, object]], fixture["cases"])[0]
    requests = [_parse_request(r) for r in cast(list[dict[str, object]], case0["requests"])]
    conflict_req = _parse_request(cast(dict[str, object], case0["idempotency_conflict_request"]))
    for mode in (ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        sim = ho.HoldoutSimulator(seed=20261206, policy=ho.HoldoutPolicyConfig(
            policy_version=f"v-{mode.value}", mode=mode, holdout_probability=0.30))
        first, retry, second_delivery = (
            sim.assign_delivery(requests[0]), sim.assign_delivery(requests[1]), sim.assign_delivery(requests[2]))
        assert (not first.replayed_from_idempotency and retry.replayed_from_idempotency
                and retry.delivery_id == first.delivery_id and retry.assignments == first.assignments
                and second_delivery.delivery_id != first.delivery_id
                and second_delivery.consistent_with_prior_task_delivery)
        assert all(a1.ref == a2.ref and a1.arm == a2.arm
                   for a1, a2 in zip(first.assignments, second_delivery.assignments, strict=True))
        with pytest.raises(BrainError) as exc_info:
            sim.assign_delivery(conflict_req)
        assert exc_info.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
        d3, d4 = sim.assign_delivery(requests[3]), sim.assign_delivery(requests[4])
        assert (d4.assignments[0].arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not d4.assignments[0].delivered
                and d4.consistent_with_prior_task_delivery)
        if mode is ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK:
            assert all(a.arm is not ho.HoldoutArm.HOLDOUT for a in d4.assignments) and (
                d4.focal_lesson_ref == d3.focal_lesson_ref)
        for req in requests[5:]:
            rec = sim.assign_delivery(req)
            for cand, a in zip(req.candidates, rec.assignments, strict=True):
                if req.mode is ho.PrepareTaskMode.DISCOVER:
                    assert a.arm is ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER and not a.in_denominator
                elif cand.lifecycle_state is not ho.LessonLifecycleState.ACTIVE:
                    assert a.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not a.in_denominator
                elif cand.exclusion_reason is not ho.LessonExclusionReason.NONE:
                    assert a.arm is ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW and a.delivered and not a.in_denominator
                elif cand.kind is ho.CandidateKind.SKILL:
                    assert a.arm is ho.HoldoutArm.NOT_ELIGIBLE_SKILL and a.delivered and not a.in_denominator


def test_causal_quality_gates_positive_and_negative_twins() -> None:
    fixture = _load_fixture("causal_gates_positive_and_negative_twins.json")
    cases = cast(list[dict[str, object]], fixture["cases"])
    cids = [cast(str, c["case_id"]) for c in cases]
    assert len(cids) == len(set(cids)) == 9
    for case in cases:
        assert cast(list[str], case["open_policy_decisions"])
        observations = tuple(parse_holdout_observation(o, allow_legacy_omitted=False)
                             for o in cast(list[dict[str, object]], case["observations"]))
        peek_raw = cast(dict[str, object], case["peeking"])
        peeking = ho.PeekingContext(
            peek_count=cast(int, peek_raw["peek_count"]), allowed_peeks=cast(int, peek_raw["allowed_peeks"]),
            planned_n_per_arm=cast(int, peek_raw["planned_n_per_arm"]),
            stopped_early_on_significance=cast(bool, peek_raw["stopped_early_on_significance"]),
            sequential_alpha_spent=cast(bool, peek_raw["sequential_alpha_spent"]),
            sequential_adjusted_alpha=cast(float | None, peek_raw.get("sequential_adjusted_alpha")),
            planned_look_alphas=(None if peek_raw.get("planned_look_alphas") is None else
                                 tuple(cast(list[float], peek_raw["planned_look_alphas"]))))
        report = h_app.build_holdout_report(observations, deployment_mode=_dm(case), peeking=peeking)
        assert isinstance(report, h_app.HoldoutStudyReportDto) and report.to_json().encode("utf-8") == canonical_json(
            report.to_dict()) and len(report.lessons) == 1
        row, exp = report.lessons[0], cast(dict[str, object], case["expected"])
        assert set(exp) == {
            "pipeline_has_valid_assignments", "causal_claim_permitted", "causal_benefit_supported",
            "dormant_recommended", "evidence_label", "conclusion", "failed_gate_codes",
        }
        assert (row.pipeline_has_valid_assignments is exp["pipeline_has_valid_assignments"]
                and row.causal_claim_permitted is exp["causal_claim_permitted"]
                and row.causal_benefit_supported is exp["causal_benefit_supported"]
                and row.dormant_recommended is exp["dormant_recommended"]
                and row.evidence_label.value == exp["evidence_label"] and row.conclusion.value == exp["conclusion"])
        assert set(row.failed_gate_codes) == set(cast(list[str], exp["failed_gate_codes"]))
        assert row.exposure.is_primary_itt is False
        assert any("served_only" in msg for msg in row.exposure.proxy_assumptions)
        if case["case_id"] == "negative_critical_low_read_ack_high_served_only":
            assert row.exposure.read_ack.coverage_within_show == pytest.approx(0.20)
            assert row.exposure.served_only.coverage_within_show == pytest.approx(0.70)
    c0_dicts = cast(list[dict[str, object]], cases[0]["observations"])
    legacy_row = {k: v for k, v in c0_dicts[0].items()
                  if k not in ("delivery_sequence", "consistent_with_prior_task_delivery",
                               "lifecycle_state", "focal_strategy")}
    with pytest.raises(BrainError):
        parse_holdout_observation(legacy_row, allow_legacy_omitted=False)
    assert parse_holdout_observation(legacy_row, allow_legacy_omitted=True).task_id == c0_dicts[0]["task_id"]
    pos0 = tuple(parse_holdout_observation(o, allow_legacy_omitted=False) for o in c0_dicts)
    complete0 = tuple(
        dataclasses.replace(
            r, observation_completeness=ho.ObservationCompleteness.COMPLETE,
            outcome=ho.TaskOutcomeValue.SUCCESS if r.arm is ho.HoldoutArm.SHOW else ho.TaskOutcomeValue.FAILURE,
            exposure_evidence=ho.ExposureEvidence.READ_ACK if r.arm is ho.HoldoutArm.SHOW else r.exposure_evidence)
        if r.observation_completeness is not ho.ObservationCompleteness.COMPLETE else r for r in pos0)
    h_tmpl = next(r for r in complete0 if r.arm is ho.HoldoutArm.HOLDOUT)
    ext_base = (*complete0, *(dataclasses.replace(h_tmpl, task_id=f"tx-{i}", delivery_id=f"dx-{i}",
                                                  delivery_sequence=90 + i) for i in range(5)))
    def _miss_arm(
        rows: tuple[ho.HoldoutTrialObservation, ...], arm: ho.HoldoutArm, cnt: int,
    ) -> tuple[ho.HoldoutTrialObservation, ...]:
        m_ids = {r.delivery_id for r in rows if r.arm is arm and cnt > 0 and (cnt := cnt - 1) >= 0}
        return tuple(
            dataclasses.replace(r, observation_completeness=ho.ObservationCompleteness.MISSING,
                                outcome=ho.TaskOutcomeValue.UNKNOWN) if r.delivery_id in m_ids else r for r in rows)
    iso_ex = _miss_arm(_miss_arm(ext_base, ho.HoldoutArm.SHOW, 10), ho.HoldoutArm.HOLDOUT, 8)
    iso_dm = _miss_arm(complete0, ho.HoldoutArm.SHOW, 6)
    iso_co = tuple(dataclasses.replace(r, carryover_detected=(i < 5)) for i, r in enumerate(pos0))
    ext_pos = ho.evaluate_holdout_batch(ext_base, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ext_pos.causal_claim_permitted and ext_pos.causal_benefit_supported and not ext_pos.failed_gate_codes
    for rows_iso, pk_iso, exp_code in (
        (iso_ex, ho.PeekingContext(), {"excessive_missingness"}),
        (iso_dm, ho.PeekingContext(), {"differential_missingness"}),
        (iso_co, ho.PeekingContext(), {"carryover_violation"}),
        (pos0, ho.PeekingContext(peek_count=4, allowed_peeks=1, planned_n_per_arm=30), {"peeking_violation"}),
    ):
        ev_iso = ho.evaluate_holdout_batch(rows_iso, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                        peeking=pk_iso).evaluations[0]
        assert set(ev_iso.failed_gate_codes) == exp_code and not ev_iso.causal_claim_permitted


def test_edge_invariants_restore_epoch_dedup_and_bh_multiplicity() -> None:
    raw_cases = cast(list[dict[str, object]], _load_fixture("edge_invariants_restore_epoch_and_dedup.json")["cases"])
    cids = [cast(str, c["case_id"]) for c in raw_cases]
    assert len(cids) == len(set(cids)) == 4
    cases = {cast(str, c["case_id"]): c for c in raw_cases}
    c_iso = cases["restore_epoch_isolation_dedup_oow_exclusions"]
    ei = cast(dict[str, JsonValue], c_iso["expected"])
    ri = h_app.build_holdout_report(_obs_for(c_iso), deployment_mode=_dm(c_iso))
    assert ri.num_hypotheses_tested == ei["num_hypotheses_tested"]
    e0_ref = ho.LessonRef(
        "les-restore", 0, 1, "sha256:574766866cdbce323d83f7de28bcee183d32b441767a979910477abcb2bafef2")
    e1_ref = dataclasses.replace(e0_ref, revision_epoch=1)
    by_ref = {row.lesson_ref: row for row in ri.lessons}
    assert len(ri.lessons) == 2 and set(by_ref) == {e0_ref, e1_ref}
    r0, r1 = by_ref[e0_ref], by_ref[e1_ref]
    assert (r0.deduplicated_delivery_rows, r0.itt.show_assigned_total, r0.itt.show_complete_count,
            r0.itt.show_incomplete_count, r0.itt.show_success_count, r0.itt.holdout_assigned_total,
            r0.itt.holdout_complete_count, r0.itt.holdout_success_count) == (
        ei["e0_deduplicated_delivery_rows"], ei["e0_show_assigned_total"], ei["e0_show_complete_count"],
        ei["e0_show_incomplete_count"], 1, 1, 1, 0)
    assert (r1.deduplicated_delivery_rows, r1.itt.show_assigned_total, r1.itt.show_complete_count,
            r1.itt.show_success_count, r1.itt.holdout_assigned_total, r1.itt.holdout_complete_count,
            r1.itt.holdout_success_count) == (0, 1, 1, 0, 1, 1, 1)
    assert (r0.itt.ate_diff is not None and r0.itt.ate_diff > 0.0
            and r1.itt.ate_diff is not None and r1.itt.ate_diff < 0.0)
    assert (r0.evidence_label, r1.evidence_label) == (ho.EvidenceLabel.CORRELATIONAL, ho.EvidenceLabel.CORRELATIONAL)
    ex = cast(dict[str, int], ei["excluded_counts"])
    assert (ri.exclusions.discover_out_of_scope, ri.exclusions.excluded_always_show,
            ri.exclusions.skills_not_eligible) == (
        ex["discover_out_of_scope"], ex["excluded_always_show"], ex["skills_not_eligible"])
    c_fl = cases["negative_inconsistent_task_arm_across_deliveries"]
    ef = cast(dict[str, JsonValue], c_fl["expected"])
    rf = h_app.build_holdout_report(
        _obs_for(c_fl), deployment_mode=ho.DeploymentMode(cast(str, c_fl["deployment_mode"]))).lessons[0]
    assert (rf.pipeline_has_valid_assignments is ef["pipeline_has_valid_assignments"]
            and rf.conclusion.value == ef["conclusion"] and rf.evidence_label.value == ef["evidence_label"])
    c_ex = cases["negative_excluded_lesson_put_in_holdout"]
    rex = h_app.build_holdout_report(_obs_for(c_ex), deployment_mode=_dm(c_ex))
    assert list(rex.pipeline_violations) == cast(dict[str, JsonValue], c_ex["expected"])["pipeline_violations"]
    assert rex.lessons == ()
    c_bh = cases["bh_multiplicity_controls_borderline_raw_p"]
    eb = cast(dict[str, JsonValue], c_bh["expected"])
    rbh = h_app.build_holdout_report(_obs_for(c_bh), deployment_mode=_dm(c_bh))
    assert rbh.num_hypotheses_tested == eb["num_hypotheses_tested"]
    al = next(r for r in rbh.lessons if r.lesson_ref.lesson_id == "les-alpha")
    assert (al.itt.raw_p_value is not None and al.itt.raw_p_value < 0.05) is eb["les_alpha_raw_p_lt_0_05"]
    adj_gt = al.itt.adjusted_p_value is not None and al.itt.adjusted_p_value > 0.05
    assert adj_gt is eb["les_alpha_adjusted_p_gt_0_05"]
    assert (al.causal_benefit_supported is eb["les_alpha_causal_benefit_supported"]
            and al.conclusion.value == eb["les_alpha_conclusion"])


def test_fail_closed_validation_and_mutation_oracles() -> None:
    ref = ho.LessonRef("les-fail", 0, 1, DIGEST_A)
    empty_report = h_app.build_holdout_report(())
    assert empty_report.num_hypotheses_tested == 0 and empty_report.lessons == ()
    # Missing outcome cannot masquerade as success or complete; skill holdout disabled in rev 17; floor >= 30.
    for comp_bad, out_bad in (
        (ho.ObservationCompleteness.MISSING, ho.TaskOutcomeValue.SUCCESS),
        (ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.UNKNOWN),
        (ho.ObservationCompleteness.PARTIAL, ho.TaskOutcomeValue.SUCCESS),
        (ho.ObservationCompleteness.PARTIAL, ho.TaskOutcomeValue.FAILURE),
        (ho.ObservationCompleteness.PENDING, ho.TaskOutcomeValue.SUCCESS),
        (ho.ObservationCompleteness.PENDING, ho.TaskOutcomeValue.FAILURE),
    ):
        with pytest.raises(BrainError):
            ho.HoldoutTrialObservation("t-b", "d-b", 1, "p-v1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref,
                                    ho.HoldoutArm.SHOW, True, 1.0, 0.5, ho.ExposureEvidence.READ_ACK, comp_bad, out_bad)
    for fn_b in (
        lambda: ho.HoldoutPolicyConfig(
            "p-v1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.25, skill_holdout_enabled=True),
        lambda: ho.QualityGateConfig(min_records_per_arm=29)):
        with pytest.raises(BrainError):
            fn_b()
    pos_obs = _obs_for(cast(list[dict[str, object]],
                            _load_fixture("causal_gates_positive_and_negative_twins.json")["cases"])[0])
    first_h = next(i for i, o in enumerate(pos_obs) if o.arm is ho.HoldoutArm.HOLDOUT)
    first_s = next(i for i, o in enumerate(pos_obs) if o.arm is ho.HoldoutArm.SHOW)
    mutated = list(pos_obs)
    mutated[first_h] = dataclasses.replace(mutated[first_h], exposure_evidence=ho.ExposureEvidence.READ_ACK)
    mutated[first_s] = dataclasses.replace(mutated[first_s], policy_version="sp6-eval-v2")
    ev_mut = ho.evaluate_holdout_batch(mutated, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert not ev_mut.pipeline_has_valid_assignments and not ev_mut.causal_claim_permitted and (
        ev_mut.evidence_label is ho.EvidenceLabel.CORRELATIONAL
        and set(ev_mut.failed_gate_codes) == {"holdout_contamination", "pipeline_assignment_invalid"})
def test_option_i_cross_lesson_per_task_limit_positive_and_negative_twins() -> None:
    ref_a, ref_b = ho.LessonRef("les-a", 0, 1, DIGEST_A), ho.LessonRef("les-b", 0, 1, DIGEST_B)
    neg_two_denom = ho.evaluate_holdout_batch((
        _mk_obs("t-shared", "d-1", ref_a, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-shared", "d-1", ref_b, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=True)))
    assert "option_i_multiple_lessons_in_task" in neg_two_denom.pipeline_violations and all(
        not ev.pipeline_has_valid_assignments and ev.conclusion is ho.CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
        for ev in neg_two_denom.evaluations)
    neg_two_holdouts = ho.evaluate_holdout_batch((
        _mk_obs("t-h", "d-2", ref_a, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-h", "d-2", ref_b, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=False)))
    assert {"option_i_multiple_lessons_in_task", "holdout_excluded_from_denominator"} <= set(
        neg_two_holdouts.pipeline_violations)
    assert "mixed_task_policy_modes" in ho.evaluate_holdout_batch((
        _mk_obs("t-mix", "d-3", ref_a, mode=ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK),
        _mk_obs("t-mix", "d-3", ref_b, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON))).pipeline_violations
    pos_sf = ho.evaluate_holdout_batch((
        _mk_obs("t-shared", "d-4", ref_a, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _mk_obs("t-shared", "d-4", ref_b, arm=ho.HoldoutArm.SHOW, delivered=True, p_assign=1.0, in_denom=False)))
    assert (pos_sf.pipeline_violations, pos_sf.excluded_non_focal_count, len(pos_sf.evaluations),
            pos_sf.evaluations[0].pipeline_has_valid_assignments) == ((), 1, 1, True)
def test_out_of_scope_skill_excluded_and_denominator_fail_closed_twins() -> None:
    ref = ho.LessonRef("les-scope", 0, 1, DIGEST_A)
    for bad_obs, expected_codes in (
        (_mk_obs("t-s1", "d-s1", ref, kind=ho.CandidateKind.SKILL, arm=ho.HoldoutArm.HOLDOUT,
                 delivered=False, in_denom=True), {"skill_held_out_in_rev17", "skill_in_denominator_in_rev17"}),
        (_mk_obs("t-s2", "d-s2", ref, kind=ho.CandidateKind.SKILL, arm=ho.HoldoutArm.SHOW,
                 delivered=True, in_denom=True), {"skill_in_denominator_in_rev17"}),
        (_mk_obs("t-d1", "d-d1", ref, prep_mode=ho.PrepareTaskMode.DISCOVER, arm=ho.HoldoutArm.HOLDOUT,
                 delivered=False, in_denom=True), {"discover_mode_in_denominator_or_held_out"}),
        (_mk_obs("t-e1", "d-e1", ref, excluded=True, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=True),
         {"excluded_lesson_in_denominator"}),
        (_mk_obs("t-h1", "d-h1", ref, kind=ho.CandidateKind.HANDOFF, arm=ho.HoldoutArm.SHOW,
                 delivered=True, in_denom=True), {"excluded_lesson_in_denominator"}),
        (_mk_obs("t-nh", "d-nh", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=False),
         {"holdout_excluded_from_denominator"})):
        res = ho.evaluate_holdout_batch((bad_obs,))
        assert res.evaluations == () and expected_codes <= set(res.pipeline_violations)
    pos_clean = ho.evaluate_holdout_batch((
        _mk_obs("t-ok-l", "d-ok-1", ref, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=True),
        _mk_obs("t-ok-d", "d-ok-2", ref, prep_mode=ho.PrepareTaskMode.DISCOVER, arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER,
                delivered=False, comp=ho.ObservationCompleteness.MISSING,
                outcome=ho.TaskOutcomeValue.UNKNOWN, in_denom=False),
        _mk_obs("t-ok-h", "d-ok-3", ref, kind=ho.CandidateKind.HANDOFF, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW,
                delivered=True, excluded=True, in_denom=False),
        _mk_obs("t-ok-s", "d-ok-4", ho.LessonRef("sk-1", 0, 1, DIGEST_B), kind=ho.CandidateKind.SKILL,
                arm=ho.HoldoutArm.NOT_ELIGIBLE_SKILL, delivered=True, in_denom=False)))
    assert pos_clean.pipeline_violations == () and (pos_clean.excluded_discover_count,
        pos_clean.excluded_safety_pref_handoff_count, pos_clean.excluded_skill_count) == (1, 1, 1) and len(
        pos_clean.evaluations) == 1 and pos_clean.evaluations[0].pipeline_has_valid_assignments
def _mk_req(deliv_id: str, task_id: str, principal_id: str, idem: str,
            cands: tuple[ho.HoldoutCandidate, ...]) -> ho.DeliveryRequest:
    digest = ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id=task_id, principal_id=principal_id,
                                    repo_id="repo-1", checkout_id="co-1", candidates=cands)
    return ho.DeliveryRequest(
        deliv_id, task_id, principal_id, "repo-1", "co-1", idem, ho.PrepareTaskMode.WORK, cands, digest)


def test_multi_delivery_order_independence_and_option_i_delivery2_propensity() -> None:
    ref = ho.LessonRef("les-md", 0, 1, DIGEST_A)
    r_comp = _mk_obs("t-md", "d-1", ref, comp=ho.ObservationCompleteness.COMPLETE, outcome=ho.TaskOutcomeValue.FAILURE)
    for other_comp in (ho.ObservationCompleteness.PENDING, ho.ObservationCompleteness.MISSING):
        r_other = _mk_obs("t-md", "d-2", ref, comp=other_comp, outcome=ho.TaskOutcomeValue.UNKNOWN)
        for pair in ((r_comp, r_other), (r_other, r_comp)):
            ev = ho.evaluate_holdout_batch(pair).evaluations[0]
            assert ev.pipeline_has_valid_assignments is True and ev.itt.show_complete_count == 1 and (
                ev.itt.show_success_count == 0)
    r_succ = _mk_obs("t-md", "d-2", ref, comp=ho.ObservationCompleteness.COMPLETE, outcome=ho.TaskOutcomeValue.SUCCESS)
    for bad_pair in ((r_comp, r_succ), (r_succ, r_comp)):
        bad_ev = ho.evaluate_holdout_batch(bad_pair).evaluations[0]
        assert not bad_ev.pipeline_has_valid_assignments and (
            bad_ev.conclusion is ho.CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
        ) and "conflicting_task_outcomes" in bad_ev.quality_checks[0].observed
    drift_ev = ho.evaluate_holdout_batch((r_comp, _mk_obs("t-md", "d-2", ref, p_sel=0.25))).evaluations[0]
    assert not drift_ev.pipeline_has_valid_assignments and "inconsistent_task_propensity" in (
        drift_ev.quality_checks[0].observed)

    refs = (ho.LessonRef("les-1", 0, 1, DIGEST_A), ho.LessonRef("les-2", 0, 1, DIGEST_B),
            ho.LessonRef("les-3", 0, 1, "sha256:" + "c" * 64))
    c1 = tuple(ho.HoldoutCandidate(ref=r, kind=ho.CandidateKind.LESSON) for r in refs)
    c2 = (c1[0], dataclasses.replace(c1[1], lifecycle_state=ho.LessonLifecycleState.DORMANT),
          dataclasses.replace(c1[2], exclusion_reason=ho.LessonExclusionReason.SAFETY))
    policy = ho.HoldoutPolicyConfig("v-u1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.30,
                                 focal_strategy=ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE)
    sim = ho.HoldoutSimulator(seed=7, policy=policy)
    d_a = sim.assign_delivery(_mk_req("del-a", "task-u", "prin-1", "sim-idem-u-00000001", c1))
    assert d_a.focal_lesson_ref is not None
    d_b = sim.assign_delivery(_mk_req("del-b", "task-u", "prin-1", "sim-idem-u-00000002",
                                      tuple(c for c in c1 if c.ref == d_a.focal_lesson_ref)))
    a_focal = next(a for a in d_a.assignments if a.ref == d_a.focal_lesson_ref)
    b_focal = next(a for a in d_b.assignments if a.ref == d_a.focal_lesson_ref)
    sel_third = pytest.approx(1.0 / 3.0)
    assert (d_b.consistent_with_prior_task_delivery and a_focal.selection_probability == sel_third
            and b_focal.selection_probability == pytest.approx(a_focal.selection_probability))
    les4 = ho.HoldoutCandidate(ref=ho.LessonRef("les-4", 0, 1, "sha256:" + "d" * 64), kind=ho.CandidateKind.LESSON)
    d_grow = sim.assign_delivery(_mk_req("del-g", "task-u", "prin-1", "sim-idem-u-00000004", (*c1, les4)))
    assert next(a for a in d_grow.assignments if a.ref == d_a.focal_lesson_ref).selection_probability == sel_third
    c_inact = tuple(dataclasses.replace(c, lifecycle_state=ho.LessonLifecycleState.DORMANT)
                    if c.ref == d_a.focal_lesson_ref else c for c in c1)
    d_inact = sim.assign_delivery(_mk_req("del-i", "task-u", "prin-1", "sim-idem-u-00000005", c_inact))
    assert d_inact.consistent_with_prior_task_delivery and all(
        a.arm is not ho.HoldoutArm.HOLDOUT for a in d_inact.assignments)
    assert next(a for a in d_inact.assignments if a.ref != d_a.focal_lesson_ref).selection_probability == sel_third
    with pytest.raises(BrainError) as exc_ctx:
        sim.assign_delivery(_mk_req("del-c", "task-u", "prin-other", "sim-idem-u-00000003", c2))
    assert exc_ctx.value.code is ErrorCode.IDENTITY_MISMATCH
def test_dto_doc_fixture_open_decision_parity_and_carryover_cooldown() -> None:
    dto_list = h_app.default_open_policy_decisions()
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
        assert len(ids) == len(set(ids)) == len(exp_ids) and set(ids) == exp_ids and all(
            dto_decisions[k] == i["status"] for k, i in zip(ids, items, strict=True))
        assert all((c_ids := cast(list[str], c["open_policy_decisions"])) and len(c_ids) == len(set(c_ids))
                   and set(c_ids) <= set(ids) for c in cast(list[dict[str, object]], raw["cases"]))
    ref = ho.LessonRef("les-cool", 0, 1, DIGEST_A)
    obs_cool, obs_zero = (ho.simulate_trial_observations(
        seed=11, policy=ho.HoldoutPolicyConfig(
            f"v-{cd}", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5, carryover_cooldown_tasks=cd),
        lesson_ref=ref, num_tasks=80, baseline_success_rate=0.4, true_effect=0.4,
        read_ack_rate=0.9, served_only_rate=0.05) for cd in (2, 0))
    ev_cool, ev_zero = (ho.evaluate_holdout_batch(x, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
                        for x in (obs_cool, obs_zero))
    assert "carryover_violation" in ev_cool.failed_gate_codes and not ev_cool.causal_claim_permitted
    assert ev_zero.causal_claim_permitted and ev_zero.conclusion is ho.CausalConclusion.CAUSAL_BENEFIT_SUPPORTED
