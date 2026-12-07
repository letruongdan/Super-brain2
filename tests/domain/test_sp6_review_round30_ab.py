"""Dedicated Round-30 regression & mutation-witness tests for Stream A and Stream B."""

from __future__ import annotations

import dataclasses
import math
from typing import Any, cast

import pytest

from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout._classify import parse_holdout_observation

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_D4, _D5 = "sha256:" + "4" * 64, "sha256:" + "5" * 64
_RES1 = (kern.ResourceDigest("SKILL.md", _D1),)
_RES2 = (kern.ResourceDigest("SKILL.md", _D2),)


def _minp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...],
    *,
    receipts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    acks: tuple[mt.SkillReadAckRecord, ...] = (),
    obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
    lessons: tuple[mt.LessonBenefitInput, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), (),
        deliveries, receipts, acks, (), obs, patches, (), (), (), (), (), mt.DurabilityObservation(None), lessons,
    )


def _deliv(
    did: str, tid: str, mode: str = "work", *, pid: str = "u1",
    nom: tuple[mt.SkillRef, ...] = (), red: tuple[str, ...] = (),
) -> mt.SkillDeliveryRecord:
    return mt.SkillDeliveryRecord(did, tid, mode, "r1", "claude", "linux", pid, kern.SelectorPath.RULES, nom, red)


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, seq: int | None = 1,
    focal_strategy: ho.FocalSelectionStrategy | None = ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, 7, "pv-1", mode, ref, arm, delivered, 1.0, 0.5, exp, comp, out,
        within_outcome_window=True, in_denominator=in_denom, is_excluded=False,
        prepare_task_mode=ho.PrepareTaskMode.WORK, candidate_kind=ho.CandidateKind.LESSON,
        delivery_sequence=seq, consistent_with_prior_task_delivery=True,
        lifecycle_state=ho.LessonLifecycleState.ACTIVE, focal_strategy=focal_strategy,
    )


def _balanced_cohort(
    ref: ho.LessonRef, *, prefix: str, show_n: int, hold_n: int, show_ok: int, hold_ok: int,
) -> tuple[ho.HoldoutTrialObservation, ...]:
    rows: list[ho.HoldoutTrialObservation] = []
    for i in range(show_n):
        out = ho.TaskOutcomeValue.SUCCESS if i < show_ok else ho.TaskOutcomeValue.FAILURE
        rows.append(_hobs(f"{prefix}-s{i}", f"d-{prefix}-s{i}", ref, arm=ho.HoldoutArm.SHOW, out=out, seq=i + 1))
    for i in range(hold_n):
        out = ho.TaskOutcomeValue.SUCCESS if i < hold_ok else ho.TaskOutcomeValue.FAILURE
        rows.append(_hobs(
            f"{prefix}-h{i}", f"d-{prefix}-h{i}", ref, arm=ho.HoldoutArm.HOLDOUT,
            delivered=False, exp=ho.ExposureEvidence.UNKNOWN, out=out, seq=show_n + i + 1,
        ))
    return tuple(rows)


def _base_obs_dict(ref: ho.LessonRef) -> dict[str, Any]:
    return _hobs("t-p1", "d-p1", ref).to_dict()


def _cand(ref: ho.LessonRef) -> ho.HoldoutCandidate:
    return ho.HoldoutCandidate(
        ref, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE, ho.LessonExclusionReason.NONE, 1, 1.0,
    )


def test_r30_a_p1_1_red_local_blocks_exempt_nomination_fallback() -> None:
    """A-P1-1: redacted context blocks local fallback even when another delivery nominated the skill."""
    sk_nom = mt.SkillRef("sk-nom", 0, 1, _D1)
    d_nom = _deliv("dw-1", "t1", nom=(sk_nom,))
    rcpt = mt.SkillSendReceiptRecord(
        "sr-1", "dw-1", "t1", "u1", "r1", "claude", "linux", sk_nom,
        mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1,
    )
    obs_mismatch = mt.ObservedSkillUseRecord(
        "ob-1", "t1", "dw-1", "r1", "claude", "linux", "u1", sk_nom, _RES2, mt.CaptureTier.VERIFIED_HOST, False,
    )
    res_clean = mt.compute_metrics_oracle(_minp((d_nom,), receipts=(rcpt,), obs=(obs_mismatch,)))
    assert res_clean.skill_slices[0].unattributed_local_digest_match_count == 1
    assert res_clean.funnel_audit.unverified_observed_count == 0

    d_red = _deliv("dw-red", "t1", red=("sk-nom",))
    res_red = mt.compute_metrics_oracle(_minp((d_nom, d_red), receipts=(rcpt,), obs=(obs_mismatch,)))
    assert res_red.skill_slices[0].unattributed_local_digest_match_count == 0
    assert res_red.funnel_audit.unverified_observed_count == 1


def test_r30_a_p1_2_pre_dedup_lesson_benefit_validation() -> None:
    """A-P1-2: lesson_benefits validates Sequence & LessonBenefitInput invariants BEFORE dedup_by_key."""
    with pytest.raises(BrainError) as exc_str:
        mt._compute_lessons(cast(Any, "abc"))
    assert exc_str.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_elem:
        mt._compute_lessons(cast(Any, ["not-a-lesson"]))
    assert exc_elem.value.code is ErrorCode.INVALID_INPUT

    good = mt.LessonBenefitInput("l-1", 0, 1, _D1, 30, 30, 0.2, 0.5, 0.3, 0.05, 0.55, True, (), "multi_user")
    bad_dup = dataclasses.replace(good, treatment_n=31)
    object.__setattr__(bad_dup, "ci_low", math.nan)
    with pytest.raises(BrainError) as exc_dup:
        mt._compute_lessons((good, bad_dup))
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT


def test_r30_a_p1_3_explicit_null_observation_completeness_rejected() -> None:
    """A-P1-3: explicit JSON null observation_completeness fails closed while omitted defaults COMPLETE."""
    task_base: dict[str, Any] = {
        "task_id": "t-1", "repo_id": "r1", "harness_id": "claude", "os_name": "linux",
        "task_kind": "fix", "period_id": "p1", "capture_tier": "verified_host", "observed_outcome": "success",
    }
    raw_omit: dict[str, Any] = {
        "spec_path": mt.PINNED_SPEC_PATH, "spec_sha256": mt.PINNED_SPEC_SHA256,
        "base_commit": mt.PINNED_BASE_COMMIT, "repo_configs": [{"repo_id": "r1"}],
        "durability": {"tier": None, "reasons": []}, "tasks": [task_base],
    }
    rep_ok = m_app.build_sp6_metrics_report_from_dict(raw_omit)
    assert rep_ok.passive_signals.slices[0].known_outcome_count == 1
    raw_null = {**raw_omit, "tasks": [{**task_base, "observation_completeness": None}]}
    with pytest.raises(BrainError, match="observation_completeness must be ObservationCompleteness string"):
        m_app.build_sp6_metrics_report_from_dict(raw_null)


def test_r30_a_p2_1_event_seq_read_ack_patch_ordering() -> None:
    """A-P2-1: ReadAck -> patch event_seq enforces strict causal ordering across memory and JSON inputs."""
    sk0, sk_t = mt.SkillRef("sk-seq", 0, 1, _D1), mt.SkillRef("sk-tgt", 0, 1, _D2)
    d = _deliv("dw-1", "t1", nom=(sk0,))
    rcpt = mt.SkillSendReceiptRecord(
        "sr-1", "dw-1", "t1", "u1", "r1", "claude", "linux", sk0,
        mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1,
    )
    for ack_seq, patch_seq, exp_after, exp_without in ((20, 10, 0, 1), (10, 10, 0, 1), (5, 10, 1, 0)):
        ack = mt.SkillReadAckRecord("ack-1", "sr-1", "t1", "u1", sk0, _RES1, event_seq=ack_seq)
        patch = mt.SkillPatchEventRecord(
            "p-1", "t1", "r1", "claude", "linux", sk0, sk_t, mt.SkillAuthorKind.AGENT, "u1", event_seq=patch_seq,
        )
        sl = mt.compute_metrics_oracle(_minp((d,), receipts=(rcpt,), acks=(ack,), patches=(patch,))).skill_slices[0]
        assert (sl.patches_after_read_ack, sl.patches_without_read_ack) == (exp_after, exp_without)

    raw_json: dict[str, Any] = {
        "spec_path": mt.PINNED_SPEC_PATH, "spec_sha256": mt.PINNED_SPEC_SHA256,
        "base_commit": mt.PINNED_BASE_COMMIT, "repo_configs": [{"repo_id": "r1"}],
        "durability": {"tier": None, "reasons": []},
        "deliveries": [{
            "delivery_id": "dw-j", "task_id": "tj", "mode": "work", "repo_id": "r1",
            "harness_id": "claude", "os_name": "linux", "principal_id": "u1",
            "selector_path": "rules", "nominated_skills": [sk0.to_dict()],
        }],
        "send_receipts": [{
            "served_receipt_id": "sr-j", "delivery_id": "dw-j", "task_id": "tj", "principal_id": "u1",
            "repo_id": "r1", "harness_id": "claude", "os_name": "linux", "skill_ref": sk0.to_dict(),
            "read_mode": "delivery", "state": "served_only",
            "required_resources": [{"name": "SKILL.md", "digest": _D1}],
        }],
        "read_acks": [{
            "ack_id": "ack-j", "served_receipt_id": "sr-j", "task_id": "tj", "principal_id": "u1",
            "skill_ref": sk0.to_dict(), "resource_digests": [{"name": "SKILL.md", "digest": _D1}], "event_seq": 15,
        }],
        "skill_patches": [{
            "patch_id": "p-j", "task_id": "tj", "repo_id": "r1", "harness_id": "claude", "os_name": "linux",
            "base_ref": sk0.to_dict(), "target_ref": sk_t.to_dict(),
            "actor_kind": "agent", "principal_id": "u1", "event_seq": 8,
        }],
    }
    parsed = m_app.parse_metrics_input(raw_json)
    assert parsed.read_acks[0].event_seq == 15 and parsed.skill_patches[0].event_seq == 8
    sl_j = m_app.build_sp6_metrics_report(parsed).skill_usage.slices[0]
    assert (sl_j.patches_after_read_ack, sl_j.patches_without_read_ack) == (0, 1)


def test_r30_b_p1_1_focal_strategy_persistence_and_mixed_rejection() -> None:
    """B1-P1-1 / B2-P1-2: focal_strategy persists on Option (i) records & rejects mixed strategies."""
    ref = ho.LessonRef("les-fs", 0, 1, _D1)
    pol = ho.HoldoutPolicyConfig(
        "pv-fs", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5,
        focal_strategy=ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE,
    )
    sim = ho.HoldoutSimulator(seed=3, policy=pol)
    cands = (_cand(ref),)
    dig = ho.compute_request_digest(
        mode=ho.PrepareTaskMode.WORK, task_id="t-f1", principal_id="u1",
        repo_id="r1", checkout_id="c1", candidates=cands,
    )
    req = ho.DeliveryRequest(
        "d-f1", "t-f1", "u1", "r1", "c1", "idem-r30-focal-key1", ho.PrepareTaskMode.WORK, cands, dig,
    )
    rec = sim.assign_delivery(req)
    assert rec.focal_strategy is ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE
    assert rec.to_dict()["focal_strategy"] == "uniform_eligible"

    obs_none = _hobs("t-n", "d-n", ref, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, focal_strategy=None)
    assert "focal_strategy" not in obs_none.to_dict()
    sim_obs = ho.simulate_trial_observations(
        seed=9, policy=pol, lesson_ref=ref, num_tasks=8, baseline_success_rate=0.2, true_effect=0.3,
    )
    assert all(o.focal_strategy is ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE for o in sim_obs)

    with pytest.raises(BrainError, match="focal_strategy"):
        parse_holdout_observation({**_base_obs_dict(ref), "focal_strategy": None})
    no_fs = _base_obs_dict(ref)
    del no_fs["focal_strategy"]
    assert parse_holdout_observation(no_fs, allow_legacy_omitted=True).focal_strategy is None
    with pytest.raises(BrainError, match="missing focal_strategy"):
        parse_holdout_observation(no_fs, allow_legacy_omitted=False)
    assert parse_holdout_observation(obs_none.to_dict(), allow_legacy_omitted=False).focal_strategy is None
    disc_raw = dataclasses.replace(
        _hobs("t-d", "d-d", ref, in_denom=False, focal_strategy=None),
        arm=ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, prepare_task_mode=ho.PrepareTaskMode.DISCOVER,
        candidate_kind=ho.CandidateKind.HANDOFF, observation_completeness=ho.ObservationCompleteness.MISSING,
        outcome=ho.TaskOutcomeValue.UNKNOWN,
    ).to_dict()
    assert parse_holdout_observation(disc_raw, allow_legacy_omitted=False).focal_strategy is None

    coh = _balanced_cohort(ref, prefix="fs", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    mixed = (*coh[:-1], dataclasses.replace(coh[-1], focal_strategy=ho.FocalSelectionStrategy.UNIFORM_ELIGIBLE))
    batch = ho.evaluate_holdout_batch(mixed, deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert "pipeline_assignment_invalid" in batch.evaluations[0].failed_gate_codes
    assert "mixed_focal_strategies" in batch.evaluations[0].quality_checks[0].observed
    assert "mixed_focal_strategies" in batch.pipeline_violations and not batch.evaluations[0].causal_claim_permitted
    mixed_none = (*coh[:-1], dataclasses.replace(coh[-1], focal_strategy=None))
    batch_none = ho.evaluate_holdout_batch(mixed_none, deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert "mixed_focal_strategies" in batch_none.pipeline_violations
    assert not batch_none.evaluations[0].causal_claim_permitted


def test_r30_b_p1_2_task_anomaly_isolation_does_not_poison_unrelated_lessons() -> None:
    """B1-P1-2 / B2-P1-1: mixed mode / inconsistent task / opt1 multi-lesson only downgrade participating lessons."""
    r_clean = ho.LessonRef("les-clean", 0, 1, _D1)
    r_a, r_b = ho.LessonRef("les-ma", 0, 1, _D2), ho.LessonRef("les-mb", 0, 1, _D3)
    r_c = ho.LessonRef("les-inc", 0, 1, _D4)
    r_d, r_e = ho.LessonRef("les-o1a", 0, 1, _D5), ho.LessonRef("les-o1b", 0, 2, _D5)

    clean = _balanced_cohort(r_clean, prefix="cln", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    mix_rows = (
        _hobs("t-mix", "d-m1", r_a, mode=ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, seq=1),
        _hobs("t-mix", "d-m2", r_b, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON,
              focal_strategy=None, seq=2),
    )
    inc_rows = (
        _hobs("t-inc", "d-i1", r_c, arm=ho.HoldoutArm.SHOW, seq=1),
        _hobs("t-inc", "d-i2", r_c, arm=ho.HoldoutArm.HOLDOUT, delivered=False, exp=ho.ExposureEvidence.UNKNOWN, seq=2),
    )
    opt1_rows = (
        _hobs("t-opt1", "d-o1", r_d, arm=ho.HoldoutArm.SHOW, seq=1),
        _hobs("t-opt1", "d-o2", r_e, arm=ho.HoldoutArm.HOLDOUT,
              delivered=False, exp=ho.ExposureEvidence.UNKNOWN, seq=2),
    )
    batch = ho.evaluate_holdout_batch(
        (*clean, *mix_rows, *inc_rows, *opt1_rows), deployment_mode=ho.DeploymentMode.MULTI_USER,
    )
    by_ref = {e.lesson_ref: e for e in batch.evaluations}
    assert by_ref[r_clean].causal_claim_permitted and by_ref[r_clean].causal_benefit_supported
    assert by_ref[r_clean].failed_gate_codes == () and by_ref[r_clean].pipeline_has_valid_assignments
    for lref, msg in (
        (r_a, "mixed_task_policy_modes"),
        (r_b, "mixed_task_policy_modes"),
        (r_c, "inconsistent_task_assignment"),
        (r_d, "option_i_multiple_lessons_in_task"),
        (r_e, "option_i_multiple_lessons_in_task"),
    ):
        ev = by_ref[lref]
        assert not ev.causal_claim_permitted and "pipeline_assignment_invalid" in ev.failed_gate_codes
        assert msg in ev.quality_checks[0].observed
    expected_v = {"mixed_task_policy_modes", "inconsistent_task_assignment", "option_i_multiple_lessons_in_task"}
    assert expected_v <= set(batch.pipeline_violations)


def test_r30_b_p1_3_sequential_adjusted_alpha_and_ci_95_invariant() -> None:
    """B1-P1-3 / B1-P2-3: sequential_adjusted_alpha < g.alpha drives decisions while itt.ci_95 stays 95%."""
    assert ho.PeekingContext(peek_count=3, allowed_peeks=1, sequential_alpha_spent=True).has_violation

    ref = ho.LessonRef("les-pk", 0, 1, _D1)
    border = _balanced_cohort(ref, prefix="pk", show_n=40, hold_n=40, show_ok=25, hold_ok=14)
    pk_relaxed = ho.PeekingContext(
        peek_count=2, allowed_peeks=1, sequential_alpha_spent=True, sequential_adjusted_alpha=0.05,
    )
    ev_relaxed = ho.evaluate_holdout_batch(
        border, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk_relaxed,
    ).evaluations[0]
    assert "peeking_violation" in ev_relaxed.failed_gate_codes and not ev_relaxed.causal_claim_permitted

    pk_strict = ho.PeekingContext(
        peek_count=2, allowed_peeks=1, sequential_alpha_spent=True, sequential_adjusted_alpha=0.01,
        planned_look_alphas=(0.04, 0.01),
    )
    ev_strict = ho.evaluate_holdout_batch(
        border, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk_strict,
    ).evaluations[0]
    def _wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
        z2, p = z * z, k / float(n)
        den = 1.0 + z2 / n
        ctr = (p + z2 / (2.0 * n)) / den
        rad = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / den
        return ctr - rad, ctr + rad
    l1, u1 = _wilson(25, 40)
    l0, u0 = _wilson(14, 40)
    d_est = 25 / 40.0 - 14 / 40.0
    exp_95_lo = d_est - math.sqrt(((25 / 40.0) - l1) ** 2 + (u0 - (14 / 40.0)) ** 2)
    exp_95_hi = d_est + math.sqrt((u1 - (25 / 40.0)) ** 2 + ((14 / 40.0) - l0) ** 2)
    assert ev_strict.itt.ci_95_low == pytest.approx(exp_95_lo)
    assert ev_strict.itt.ci_95_high == pytest.approx(exp_95_hi)
    assert ev_strict.itt.ci_95_low is not None and ev_strict.itt.ci_95_low > 0.0
    assert ev_strict.causal_claim_permitted and not ev_strict.causal_benefit_supported
    assert ev_strict.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL

    strong = _balanced_cohort(ref, prefix="pks", show_n=40, hold_n=40, show_ok=34, hold_ok=8)
    ev_ok = ho.evaluate_holdout_batch(
        strong, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk_strict,
    ).evaluations[0]
    assert ev_ok.causal_claim_permitted and ev_ok.causal_benefit_supported


def test_r30_b_p2_1_option_ii_denominator_work_idem_and_interior_prob() -> None:
    """B1-P2-1 / B1-P2-2 / B2-P2: opt2 eligible SHOW in_denominator, WORK idem key, interior propensity."""
    ref = ho.LessonRef("les-env", 0, 1, _D1)
    a_bad_denom = ho.CandidateAssignment(
        ref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, 1.0, False,
        ho.LessonExclusionReason.NONE, "pv-1", False,
    )
    with pytest.raises(BrainError, match="option_ii eligible show must be in_denominator"):
        ho.DeliveryHoldoutRecord(
            "d-1", "t-1", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON,
            ho.PrepareTaskMode.WORK, (a_bad_denom,), _D1, "idem-r30-holdout-env1", False,
        )
    a_ok = ho.CandidateAssignment(
        ref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, 0.5, True,
        ho.LessonExclusionReason.NONE, "pv-1", True,
    )
    with pytest.raises(BrainError, match="invalid idempotency_key"):
        ho.DeliveryHoldoutRecord(
            "d-2", "t-2", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
            ho.PrepareTaskMode.WORK, (a_ok,), _D1, None, True, focal_lesson_ref=ref,
        )
    a_disc = ho.CandidateAssignment(
        ref, ho.CandidateKind.LESSON, ho.HoldoutArm.OUT_OF_SCOPE_DISCOVER, False, 1.0, 0.5, False,
        ho.LessonExclusionReason.NONE, "pv-1", False,
    )
    with pytest.raises(BrainError, match="discover mode forbids idempotency_key"):
        ho.DeliveryHoldoutRecord(
            "d-3", "t-3", 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
            ho.PrepareTaskMode.DISCOVER, (a_disc,), _D1, "idem-r30-holdout-disc", False,
        )
    for bad_p in (0.0, 1.0, 1e-18):
        with pytest.raises(BrainError, match="invalid denominator assignment_probability"):
            ho.CandidateAssignment(
                ref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, bad_p, True,
                ho.LessonExclusionReason.NONE, "pv-1", True,
            )


def test_r30_b_p2_2_sequence_type_guards_and_strict_parser_non_legacy() -> None:
    """B1-P2-4 / B2-P2: reject non-Sequence/str/invalid configs, sort mixed unknown keys, enforce non-legacy seq."""
    pol = ho.HoldoutPolicyConfig("pv-sq", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    with pytest.raises(BrainError):
        ho.run_policy_stream(seed=1, policy=pol, requests=cast(Any, "bad"))
    for bad_obs in (cast(Any, "abc"), cast(Any, {"a": 1})):
        with pytest.raises(BrainError):
            ho.evaluate_holdout_batch(bad_obs)
    with pytest.raises(BrainError):
        ho.evaluate_holdout_batch((), gate_config=cast(Any, "bad"))
    with pytest.raises(BrainError):
        ho.evaluate_holdout_batch((), peeking=cast(Any, "bad"))

    ref = ho.LessonRef("les-ps", 0, 1, _D1)
    with pytest.raises(BrainError, match="unexpected observation fields"):
        parse_holdout_observation(cast(Any, {**_base_obs_dict(ref), 1: "x", "extra": "y"}))

    no_seq = _base_obs_dict(ref)
    del no_seq["delivery_sequence"]
    assert parse_holdout_observation(no_seq, allow_legacy_omitted=True).delivery_sequence is None
    with pytest.raises(BrainError, match="delivery_sequence"):
        parse_holdout_observation(no_seq, allow_legacy_omitted=False)
