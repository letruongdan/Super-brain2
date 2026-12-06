"""Executable oracle tests for SP6 randomized holdout design & simulator (spec §§12.2, 12.3, 19)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import cast

import pytest

from superbrain.application.sp6_holdout_report import (
    HoldoutStudyReportDto,
    OptionComparisonReportDto,
    build_holdout_report,
    build_option_comparison_report,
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
    evaluate_holdout_batch,
)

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
            ref=LessonRef.from_dict(cast(dict[str, JsonValue], c["ref"])),
            kind=CandidateKind(cast(str, c["kind"])),
            lifecycle_state=LessonLifecycleState(cast(str, c["lifecycle_state"])),
            exclusion_reason=LessonExclusionReason(cast(str, c["exclusion_reason"])),
            selector_rank=cast(int, c["selector_rank"]),
            selector_score=cast(float, c["selector_score"]),
        )
        for c in raw_cands
    )
    return DeliveryRequest(
        delivery_id=cast(str, raw["delivery_id"]),
        task_id=cast(str, raw["task_id"]),
        principal_id=cast(str, raw["principal_id"]),
        repo_id=cast(str, raw["repo_id"]),
        checkout_id=cast(str, raw["checkout_id"]),
        idempotency_key=cast(str | None, raw["idempotency_key"]),
        mode=PrepareTaskMode(cast(str, raw["mode"])),
        candidates=cands,
        request_digest=cast(str, raw["request_digest"]),
    )


def _parse_observation(raw: dict[str, object]) -> HoldoutTrialObservation:
    return HoldoutTrialObservation(
        task_id=cast(str, raw["task_id"]),
        delivery_id=cast(str, raw["delivery_id"]),
        seed=cast(int, raw["seed"]),
        policy_version=cast(str, raw["policy_version"]),
        policy_mode=HoldoutPolicyMode(cast(str, raw["policy_mode"])),
        lesson_ref=LessonRef.from_dict(cast(dict[str, JsonValue], raw["lesson_ref"])),
        arm=HoldoutArm(cast(str, raw["arm"])),
        delivered=cast(bool, raw["delivered"]),
        selection_probability=cast(float, raw["selection_probability"]),
        assignment_probability=cast(float, raw["assignment_probability"]),
        exposure_evidence=ExposureEvidence(cast(str, raw["exposure_evidence"])),
        observation_completeness=ObservationCompleteness(cast(str, raw["observation_completeness"])),
        outcome=TaskOutcomeValue(cast(str, raw["outcome"])),
        within_outcome_window=cast(bool, raw["within_outcome_window"]),
        carryover_detected=cast(bool, raw["carryover_detected"]),
        in_denominator=cast(bool, raw["in_denominator"]),
        is_excluded=cast(bool, raw["is_excluded"]),
        prepare_task_mode=PrepareTaskMode(cast(str, raw["prepare_task_mode"])),
    )


def _obs_for(case: dict[str, object]) -> list[HoldoutTrialObservation]:
    return [_parse_observation(o) for o in cast(list[dict[str, object]], case["observations"])]


def test_package_layout_and_exact_measurement_init_bytes() -> None:
    init_path = REPO_ROOT / "src" / "superbrain" / "domain" / "measurement" / "__init__.py"
    assert init_path.read_bytes() == '"""SP6 measurement domain package (spec §12)."""\n'.encode()
    assert not (REPO_ROOT / "tests" / "domain" / "__init__.py").exists()
    design_doc = (REPO_ROOT / "docs" / "design" / "sp6-holdout-design.md").read_text(encoding="utf-8")
    assert SPEC_PATH in design_doc
    assert SPEC_SHA256 in design_doc
    assert BASE_COMMIT in design_doc


def test_option_i_vs_option_ii_comparison_and_canonical_dto() -> None:
    fixture = _load_fixture("option_comparison_multi_lesson_multi_delivery.json")
    cases = cast(list[dict[str, object]], fixture["cases"])
    for case in cases:
        assert cast(list[str], case["open_policy_decisions"])
        requests = tuple(_parse_request(r) for r in cast(list[dict[str, object]], case["requests"]))
        report = build_option_comparison_report(
            seed=cast(int, case["seed"]),
            policy_version_prefix=cast(str, case["policy_version_prefix"]),
            holdout_probability=cast(float, case["holdout_probability"]),
            requests=requests,
            focal_strategy=FocalSelectionStrategy(cast(str, case["focal_strategy"])),
        )
        assert isinstance(report, OptionComparisonReportDto)
        assert dataclasses.is_dataclass(report)
        expected = cast(dict[str, object], case["expected"])
        assert report.option_i.to_dict() == expected["option_i"]
        assert report.option_ii.to_dict() == expected["option_ii"]
        assert report.option_i.max_holdouts_per_task <= 1
        assert report.option_i.tasks_with_multiple_holdouts == 0
        assert report.option_ii.max_holdouts_per_task >= 2
        assert report.option_ii.tasks_with_multiple_holdouts >= 1
        assert report.option_i.multi_delivery_consistent is True
        assert report.option_ii.multi_delivery_consistent is True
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
        sim = HoldoutSimulator(
            seed=20261206,
            policy=HoldoutPolicyConfig(policy_version=f"v-{mode.value}", mode=mode, holdout_probability=0.30),
        )
        first = sim.assign_delivery(requests[0])
        retry = sim.assign_delivery(requests[1])
        second_delivery = sim.assign_delivery(requests[2])
        assert first.replayed_from_idempotency is False
        assert retry.replayed_from_idempotency is True
        assert retry.delivery_id == first.delivery_id
        assert retry.assignments == first.assignments
        assert second_delivery.delivery_id != first.delivery_id
        for a1, a2 in zip(first.assignments, second_delivery.assignments, strict=True):
            assert a1.ref == a2.ref
            assert a1.arm == a2.arm

        with pytest.raises(BrainError) as exc_info:
            sim.assign_delivery(conflict_req)
        assert exc_info.value.code is ErrorCode.IDEMPOTENCY_CONFLICT

        # Task 2 focal becomes quarantined before Delivery 2 -> Option (i) never flips to a second focal lesson.
        d3 = sim.assign_delivery(requests[3])
        d4 = sim.assign_delivery(requests[4])
        assert d4.assignments[0].arm is HoldoutArm.INELIGIBLE_INACTIVE
        assert d4.assignments[0].delivered is False
        if mode is HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK:
            assert all(a.arm is not HoldoutArm.HOLDOUT for a in d4.assignments)
            assert d4.focal_lesson_ref == d3.focal_lesson_ref

        # All excluded classes + skills are NEVER held out across every request; discover stays out of denominator.
        for req in requests[5:]:
            rec = sim.assign_delivery(req)
            if req.mode is PrepareTaskMode.DISCOVER:
                assert rec.in_denominator is False
                assert all(a.arm is HoldoutArm.OUT_OF_SCOPE_DISCOVER and not a.in_denominator for a in rec.assignments)
            else:
                for a in rec.assignments:
                    if a.exclusion_reason is not LessonExclusionReason.NONE:
                        assert a.arm is HoldoutArm.EXCLUDED_ALWAYS_SHOW
                        assert a.delivered is True and a.in_denominator is False
                    if a.kind is CandidateKind.SKILL:
                        assert a.arm is HoldoutArm.NOT_ELIGIBLE_SKILL
                        assert a.delivered is True and a.in_denominator is False


def test_causal_quality_gates_positive_and_negative_twins() -> None:
    fixture = _load_fixture("causal_gates_positive_and_negative_twins.json")
    for case in cast(list[dict[str, object]], fixture["cases"]):
        assert cast(list[str], case["open_policy_decisions"])
        observations = tuple(_parse_observation(o) for o in cast(list[dict[str, object]], case["observations"]))
        peek_raw = cast(dict[str, object], case["peeking"])
        peeking = PeekingContext(
            peek_count=cast(int, peek_raw["peek_count"]),
            allowed_peeks=cast(int, peek_raw["allowed_peeks"]),
            planned_n_per_arm=cast(int, peek_raw["planned_n_per_arm"]),
            stopped_early_on_significance=cast(bool, peek_raw["stopped_early_on_significance"]),
            sequential_alpha_spent=cast(bool, peek_raw["sequential_alpha_spent"]),
        )
        report = build_holdout_report(
            observations,
            deployment_mode=DeploymentMode(cast(str, case["deployment_mode"])),
            peeking=peeking,
        )
        assert isinstance(report, HoldoutStudyReportDto)
        assert report.to_json().encode("utf-8") == canonical_json(report.to_dict())
        assert len(report.lessons) == 1
        row = report.lessons[0]
        exp = cast(dict[str, object], case["expected"])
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
            # Verify served_only (70%) is NEVER merged with read_ack (20%).
            assert row.exposure.read_ack.coverage_within_show == pytest.approx(0.20)
            assert row.exposure.served_only.coverage_within_show == pytest.approx(0.70)


def test_edge_invariants_restore_epoch_dedup_and_bh_multiplicity() -> None:
    fixture = _load_fixture("edge_invariants_restore_epoch_and_dedup.json")
    cases = {cast(str, c["case_id"]): c for c in cast(list[dict[str, object]], fixture["cases"])}

    c_iso = cases["restore_epoch_isolation_dedup_oow_exclusions"]
    rep_iso = build_holdout_report(_obs_for(c_iso))
    assert rep_iso.num_hypotheses_tested == 2
    by_epoch = {row.lesson_ref.revision_epoch: row for row in rep_iso.lessons}
    assert set(by_epoch) == {0, 1}
    assert by_epoch[0].deduplicated_delivery_rows == 1
    assert by_epoch[0].itt.show_assigned_total == 2
    assert by_epoch[0].itt.show_complete_count == 1
    assert by_epoch[0].itt.show_incomplete_count == 1
    assert rep_iso.exclusions.discover_out_of_scope == 1
    assert rep_iso.exclusions.excluded_always_show == 1
    assert rep_iso.exclusions.skills_not_eligible == 1

    c_flip = cases["negative_inconsistent_task_arm_across_deliveries"]
    rep_flip = build_holdout_report(_obs_for(c_flip))
    assert rep_flip.lessons[0].pipeline_has_valid_assignments is False
    assert rep_flip.lessons[0].conclusion is CausalConclusion.PIPELINE_INVALID_ASSIGNMENTS
    assert rep_flip.lessons[0].evidence_label is EvidenceLabel.CORRELATIONAL

    c_excl = cases["negative_excluded_lesson_put_in_holdout"]
    rep_excl = build_holdout_report(_obs_for(c_excl))
    assert rep_excl.pipeline_violations == ("excluded_lesson_held_out",)
    assert rep_excl.lessons == ()

    c_bh = cases["bh_multiplicity_controls_borderline_raw_p"]
    rep_bh = build_holdout_report(_obs_for(c_bh))
    assert rep_bh.num_hypotheses_tested == 5
    alpha_row = next(r for r in rep_bh.lessons if r.lesson_ref.lesson_id == "les-alpha")
    assert alpha_row.itt.raw_p_value is not None and alpha_row.itt.raw_p_value < 0.05
    assert alpha_row.itt.adjusted_p_value is not None and alpha_row.itt.adjusted_p_value > 0.05
    assert alpha_row.causal_benefit_supported is False
    assert alpha_row.conclusion is CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL


def test_fail_closed_validation_and_mutation_oracles() -> None:
    ref = LessonRef("les-fail", 0, 1, DIGEST_A)
    # Empty batch never produces causal claim.
    empty_report = build_holdout_report(())
    assert empty_report.num_hypotheses_tested == 0
    assert empty_report.lessons == ()

    # Missing outcome cannot masquerade as success or complete; skill holdout disabled in rev 17; floor >= 30.
    with pytest.raises(BrainError):
        HoldoutTrialObservation(
            "t-1", "d-1", 1, "p-v1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, HoldoutArm.SHOW,
            True, 1.0, 0.5, ExposureEvidence.READ_ACK, ObservationCompleteness.MISSING, TaskOutcomeValue.SUCCESS,
        )
    with pytest.raises(BrainError):
        HoldoutTrialObservation(
            "t-2", "d-2", 1, "p-v1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, HoldoutArm.SHOW,
            True, 1.0, 0.5, ExposureEvidence.READ_ACK, ObservationCompleteness.COMPLETE, TaskOutcomeValue.UNKNOWN,
        )
    with pytest.raises(BrainError):
        HoldoutPolicyConfig("p-v1", HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.25, skill_holdout_enabled=True)
    with pytest.raises(BrainError):
        QualityGateConfig(min_records_per_arm=29)

    # Positive twin mutated with holdout contamination & mixed policy version MUST fail causal gates.
    fixture = _load_fixture("causal_gates_positive_and_negative_twins.json")
    pos_obs = _obs_for(cast(list[dict[str, object]], fixture["cases"])[0])
    first_holdout_idx = next(i for i, o in enumerate(pos_obs) if o.arm is HoldoutArm.HOLDOUT)
    first_show_idx = next(i for i, o in enumerate(pos_obs) if o.arm is HoldoutArm.SHOW)
    mutated = list(pos_obs)
    mutated[first_holdout_idx] = dataclasses.replace(
        mutated[first_holdout_idx], exposure_evidence=ExposureEvidence.READ_ACK
    )
    mutated[first_show_idx] = dataclasses.replace(mutated[first_show_idx], policy_version="sp6-eval-v2")
    ev_mut = evaluate_holdout_batch(mutated, deployment_mode=DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_mut.pipeline_has_valid_assignments is False
    assert ev_mut.causal_claim_permitted is False
    assert ev_mut.evidence_label is EvidenceLabel.CORRELATIONAL
    assert "holdout_contamination" in ev_mut.failed_gate_codes
    assert "pipeline_assignment_invalid" in ev_mut.failed_gate_codes
