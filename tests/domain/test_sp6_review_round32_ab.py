"""Dedicated Round-32 regression & verification tests for Stream A and Stream B."""

from __future__ import annotations

import dataclasses
import decimal
import itertools
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.application import sp6_report as m_app
from superbrain.core import kernel as kern
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout import _classify as hc
from superbrain.domain.measurement.holdout import _stats as hs
from superbrain.domain.measurement.metrics import calculator as mc

_ROOT = Path(__file__).resolve().parents[2]
_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_RES1 = (kern.ResourceDigest("SKILL.md", _D1),)
_U = math.ldexp(1.0, -1074)
_M2 = 2.0 * sys.float_info.min


def _minp(
    deliveries: tuple[mt.SkillDeliveryRecord, ...],
    *,
    receipts: tuple[mt.SkillSendReceiptRecord, ...] = (),
    acks: tuple[mt.SkillReadAckRecord, ...] = (),
    obs: tuple[mt.ObservedSkillUseRecord, ...] = (),
    patches: tuple[mt.SkillPatchEventRecord, ...] = (),
) -> mt.MetricsOracleInput:
    return mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        (mt.RepoObservationConfig("r1"),), (), deliveries, receipts, acks, (), obs, patches,
        (), (), (), (), (), mt.DurabilityObservation(None), (),
    )


def _hobs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
    comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
    mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
    is_excl: bool = False, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
    prep: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK, seed: int = 7, pv: str = "pv-1",
    seq: int | None = 1, lstate: ho.LessonLifecycleState | None = ho.LessonLifecycleState.ACTIVE,
    fstrat: ho.FocalSelectionStrategy | None = ho.FocalSelectionStrategy.TOP_RANK_DETERMINISTIC,
    sel_p: float = 1.0, assign_p: float = 0.5, carry: bool = False,
) -> ho.HoldoutTrialObservation:
    return ho.HoldoutTrialObservation(
        tid, did, seed, pv, mode, ref, arm, delivered, sel_p, assign_p, exp, comp, out,
        within_outcome_window=True, carryover_detected=carry, in_denominator=in_denom,
        is_excluded=is_excl, prepare_task_mode=prep, candidate_kind=kind, delivery_sequence=seq,
        consistent_with_prior_task_delivery=True, lifecycle_state=lstate, focal_strategy=fstrat,
    )


def _cohort(
    ref: ho.LessonRef, *, prefix: str, show_n: int, hold_n: int, show_ok: int, hold_ok: int,
    show_miss: int = 0, hold_miss: int = 0, pv: str = "pv-1",
    hold_exp: ho.ExposureEvidence = ho.ExposureEvidence.UNKNOWN,
) -> tuple[ho.HoldoutTrialObservation, ...]:
    rows: list[ho.HoldoutTrialObservation] = []
    for arm_name, n_tot, n_ok, n_miss, arm_e, deliv, exp_e in (
        ("s", show_n, show_ok, show_miss, ho.HoldoutArm.SHOW, True, ho.ExposureEvidence.READ_ACK),
        ("h", hold_n, hold_ok, hold_miss, ho.HoldoutArm.HOLDOUT, False, hold_exp),
    ):
        for i in range(n_tot):
            miss = i < n_miss
            comp = ho.ObservationCompleteness.MISSING if miss else ho.ObservationCompleteness.COMPLETE
            out = (ho.TaskOutcomeValue.UNKNOWN if miss else
                   (ho.TaskOutcomeValue.SUCCESS if i - n_miss < n_ok else ho.TaskOutcomeValue.FAILURE))
            rows.append(_hobs(f"{prefix}-{arm_name}{i}", f"d-{prefix}-{arm_name}{i}", ref, arm=arm_e,
                              delivered=deliv, exp=exp_e, comp=comp, out=out, pv=pv, seq=i + 1))
    return tuple(rows)


def _decimal_phi_neg(z_val: float) -> decimal.Decimal:
    with decimal.localcontext() as ctx:
        ctx.prec = 90
        z = decimal.Decimal(str(z_val))
        val = decimal.Decimal(0)
        for k in range(80, 0, -1):
            val = decimal.Decimal(k) / (z + val)
        inv_cf = decimal.Decimal(1) / (z + val)
        pi = decimal.Decimal(
            "3.1415926535897932384626433832795028841971693993751058209749445923078164062862089986280348"
        )
        return (-(z * z) / 2).exp() * inv_cf / (2 * pi).sqrt()


def test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2() -> None:
    """A: direct valid_acks[rid] permutation invariance, 10-field METRIC_DICTIONARY §2 parity, & A-P2."""
    sk = mt.SkillRef("sk-perm", 0, 1, _D1)
    dlv = mt.SkillDeliveryRecord("d-1", "t-1", "work", "r1", "claude", "linux", "u1", kern.SelectorPath.RULES, (sk,))
    rcpt = mt.SkillSendReceiptRecord(
        "rc-1", "d-1", "t-1", "u1", "r1", "claude", "linux", sk, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, _RES1,
    )
    patch = mt.SkillPatchEventRecord(
        "pat-1", "t-1", "r1", "claude", "linux", sk, mt.SkillRef("sk-perm", 0, 2, _D2),
        mt.SkillAuthorKind.AGENT, principal_id="u1", event_seq=3,
    )
    for acks_trio, exp_id, exp_seq, exp_acked in (
        ((mt.SkillReadAckRecord("ack-b", "rc-1", "t-1", "u1", sk, _RES1, event_seq=5),
          mt.SkillReadAckRecord("ack-z", "rc-1", "t-1", "u1", sk, _RES1, event_seq=2),
          mt.SkillReadAckRecord("ack-a", "rc-1", "t-1", "u1", sk, _RES1, event_seq=None)), "ack-z", 2, 1),
        ((mt.SkillReadAckRecord("ack-b", "rc-1", "t-1", "u1", sk, _RES1, event_seq=4),
          mt.SkillReadAckRecord("ack-a", "rc-1", "t-1", "u1", sk, _RES1, event_seq=4),
          mt.SkillReadAckRecord("ack-c", "rc-1", "t-1", "u1", sk, _RES1, event_seq=None)), "ack-a", 4, 0),
        ((mt.SkillReadAckRecord("ack-c", "rc-1", "t-1", "u1", sk, _RES1, event_seq=None),
          mt.SkillReadAckRecord("ack-a", "rc-1", "t-1", "u1", sk, _RES1, event_seq=None),
          mt.SkillReadAckRecord("ack-b", "rc-1", "t-1", "u1", sk, _RES1, event_seq=None)), "ack-a", None, 1),
    ):
        for perm in itertools.permutations(acks_trio):
            inp = _minp((dlv,), receipts=(rcpt,), acks=perm, patches=(patch,))
            _, _, valid_acks, slices, audit = mc.compute_funnel(inp)
            assert valid_acks["rc-1"].ack_id == exp_id and valid_acks["rc-1"].event_seq == exp_seq
            assert audit.duplicate_read_ack_ignored_count == 2 and slices[0].patches_after_read_ack == exp_acked

    doc_text = (_ROOT / "docs" / "design" / "sp6-metrics-report-oracle.md").read_text(encoding="utf-8")
    h2s = re.findall(r"^##\s+(.+)$", doc_text, flags=re.MULTILINE)
    assert len(h2s) == len(set(h2s))
    def _no_dup_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [k for k, _ in pairs]
        assert len(keys) == len(set(keys))
        return dict(pairs)
    for blk in re.findall(r"```json\n(.*?)\n```", doc_text, flags=re.DOTALL):
        json.loads(blk, object_pairs_hook=_no_dup_keys)
    sec2 = doc_text.split("## 2. Formal Metric Dictionary", 1)[1].split("\n---", 1)[0]
    rows = [ln for ln in sec2.splitlines() if ln.startswith("| `") and not ln.startswith("| `metric_id`")]
    assert len(rows) == len(mt.METRIC_DICTIONARY) == 25
    prev_cov: tuple[str, ...] = ()
    for ln, mdef in zip(rows, mt.METRIC_DICTIONARY, strict=True):
        cols = [c.strip() for c in ln.strip().strip("|").split("|")]
        assert len(cols) == 10
        unbt = [c[1:-1] if (c.startswith("`") and c.endswith("`")) else c for c in cols]
        cov = prev_cov if cols[8] == "same as above" else tuple(x.strip().strip("`") for x in cols[8].split(","))
        prev_cov = cov
        assert (unbt[0], unbt[1], unbt[2], unbt[3], unbt[4], unbt[5], unbt[6], unbt[7], cov, unbt[9]) == (
            mdef.metric_id, mdef.category, mdef.definition, mdef.numerator, mdef.denominator,
            mdef.scope, mdef.dedup_key, mdef.filter_conditions, mdef.coverage_fields, mdef.claim_label.value,
        )

    ap2 = next(d for d in m_app.DEFAULT_OPEN_POLICY_DECISIONS if d.decision_id == "A-P2")
    assert all(tok in ap2.policy for tok in ("VERIFIED_HOST", "resource_digests", "not red_local"))
    d_unred = mt.SkillDeliveryRecord("d-unr", "t-loc", "work", "r1", "claude", "linux", "u1",
                                      kern.SelectorPath.RULES, (), ())
    d_red = mt.SkillDeliveryRecord("d-red", "t-red", "work", "r1", "claude", "linux", "u1",
                                    kern.SelectorPath.RULES, (), ("sk-loc",))
    sk_unreg = mt.SkillRef("sk-loc", 9, 1, _D3)
    for ob_args, exp_loc, exp_unv in (
        ((_RES1, mt.CaptureTier.VERIFIED_HOST, "t-loc"), 1, 0),
        (((), mt.CaptureTier.VERIFIED_HOST, "t-loc"), 0, 1),
        ((_RES1, mt.CaptureTier.UNVERIFIED, "t-loc"), 0, 1),
        ((_RES1, mt.CaptureTier.VERIFIED_HOST, "t-red"), 0, 1),
    ):
        ob = mt.ObservedSkillUseRecord("ob-1", ob_args[2], None, "r1", "claude", "linux", "u1",
                                       sk_unreg, ob_args[0], ob_args[1], False)
        r_loc = mt.compute_metrics_oracle(_minp((d_unred, d_red), obs=(ob,)))
        assert (r_loc.funnel_audit.unattributed_local_digest_match_count,
                r_loc.funnel_audit.unverified_observed_count) == (exp_loc, exp_unv)


def test_r32_a_identical_envelope_work_partial_conflict_twin() -> None:
    """A: identical-envelope WORK PARTIAL propagation toggled solely by partner COMPLETE outcome."""
    rc = ho.LessonRef("les-rc", 0, 1, _D1)
    rd = ho.LessonRef("les-rd", 0, 1, _D2)
    ro = ho.LessonRef("les-ro", 0, 1, _D3)
    clean_c = _cohort(rc, prefix="c", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    clean_d = _cohort(rd, prefix="d", show_n=32, hold_n=32, show_ok=28, hold_ok=6)
    for flip_out, exp_valid, exp_conflict in (
        (ho.TaskOutcomeValue.SUCCESS, True, False),
        (ho.TaskOutcomeValue.FAILURE, False, True),
    ):
        shared_rows = (
            _hobs("t-sh", "d-sh-p", rc, arm=ho.HoldoutArm.SHOW, in_denom=False, assign_p=1.0, seq=1,
                  comp=ho.ObservationCompleteness.PARTIAL, out=ho.TaskOutcomeValue.UNKNOWN),
            _hobs("t-sh", "d-sh-1", ro, arm=ho.HoldoutArm.SHOW, in_denom=True, assign_p=0.5, seq=2,
                  comp=ho.ObservationCompleteness.COMPLETE, out=ho.TaskOutcomeValue.SUCCESS),
            _hobs("t-sh", "d-sh-2", ro, arm=ho.HoldoutArm.SHOW, in_denom=False, assign_p=1.0, seq=3,
                  comp=ho.ObservationCompleteness.COMPLETE, out=flip_out),
        )
        for rows in ((*clean_c, *shared_rows, *clean_d), (*clean_d, *tuple(reversed(shared_rows)), *clean_c)):
            ev = ho.evaluate_holdout_batch(rows, deployment_mode=ho.DeploymentMode.MULTI_USER)
            by_ref = {e.lesson_ref: e for e in ev.evaluations}
            assert set(by_ref) == {rc, rd, ro}
            ec, ed = by_ref[rc], by_ref[rd]
            assert (ec.itt.show_assigned_total, ec.itt.holdout_assigned_total) == (32, 32)
            assert (ed.itt.show_assigned_total, ed.itt.holdout_assigned_total) == (32, 32)
            assert ec.pipeline_has_valid_assignments is exp_valid and ec.causal_claim_permitted is exp_valid
            assert ("conflicting_task_outcomes" in ec.quality_checks[0].observed) is exp_conflict
            assert ed.causal_claim_permitted and ed.causal_benefit_supported


def test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins() -> None:
    """B: independent Decimal normal tail oracle (u..5u, m2 boundary), rational peeking, & decision CI."""
    zs: dict[float, float] = {}
    for alpha in (_U, 2 * _U, 3 * _U, 4 * _U, 5 * _U, _M2 - _U, _M2):
        z = hs.normal_z_for_alpha(alpha)
        zs[alpha] = z
        phi = _decimal_phi_neg(z)
        target = decimal.Decimal(alpha) / 2
        assert abs(phi - target) / target < decimal.Decimal("1e-12")
    assert zs[_U] > zs[2 * _U] > zs[3 * _U] > zs[4 * _U] > zs[5 * _U]
    assert zs[_M2 - _U] >= zs[_M2] > 0.0
    for alpha in (0.01, 0.05):
        z = hs.normal_z_for_alpha(alpha)
        assert abs(math.erfc(z / math.sqrt(2.0)) - alpha) < 1e-12

    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 2 * _U, None), 3 * _U,
    ) == (True, 3 * _U)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 2 * _U, (2 * _U, 2 * _U)), 3 * _U,
    ) == (True, 3 * _U)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 2, 50, False, True, 2 * _U, (2 * _U, 2 * _U)), 4 * _U,
    ) == (False, 2 * _U)
    big_p = ho.PeekingContext(10**309, 1, 50, False, True, 0.01, None)
    assert big_p.has_violation_for(0.05) is True
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 1, 50, False, True, 0.01, None), 0.05,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(1, 1, 50, True, True, 0.025, (0.025, 0.025)), 0.05, allow_uncorrected_peeking=True,
    ) == (True, 0.05)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 1, 50, False, True, 0.04, (0.01, 0.04)), 0.05,
    ) == (False, 0.04)
    assert hs.evaluate_peeking_alpha(
        ho.PeekingContext(2, 1, 50, False, True, 0.039, (0.01, 0.04)), 0.05,
    ) == (True, 0.05)

    ref = ho.LessonRef("les-marg", 0, 1, _D1)
    ben = _cohort(ref, prefix="mb", show_n=40, hold_n=40, show_ok=25, hold_ok=14)
    harm = _cohort(ref, prefix="mh", show_n=40, hold_n=40, show_ok=14, hold_ok=25)
    pk05 = ho.PeekingContext(1, 1, 40, False, True, 0.05, (0.05,))
    pk01 = ho.PeekingContext(2, 1, 40, False, True, 0.01, (0.04, 0.01))
    b_05 = ho.evaluate_holdout_batch(ben, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk05).evaluations[0]
    b_01 = ho.evaluate_holdout_batch(ben, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk01).evaluations[0]
    assert b_05.causal_benefit_supported and not b_01.causal_benefit_supported
    assert b_01.itt.ci_95_low == b_05.itt.ci_95_low and b_01.itt.ci_95_high == b_05.itt.ci_95_high
    h_05 = ho.evaluate_holdout_batch(harm, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk05).evaluations[0]
    h_01 = ho.evaluate_holdout_batch(harm, deployment_mode=ho.DeploymentMode.MULTI_USER, peeking=pk01).evaluations[0]
    assert h_05.dormant_recommended and not h_01.dormant_recommended


def test_r32_b_isolated_twins_cooldown_drift_and_propensity() -> None:
    """B: isolated stopped_early/holdout_exp/single-gate harm/cooldown twins, excl drift, & non-focal 1.0."""
    ref = ho.LessonRef("les-iso", 0, 1, _D1)
    base_ok = _cohort(ref, prefix="iso", show_n=40, hold_n=40, show_ok=36, hold_ok=6, pv="pv-fixed")
    pk_ok = ho.PeekingContext(1, 1, 40, False, True, 0.025, (0.025, 0.025))
    pk_early = ho.PeekingContext(1, 1, 40, True, True, 0.025, (0.025, 0.025))
    assert ho.evaluate_holdout_batch(base_ok, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                     peeking=pk_ok).evaluations[0].causal_claim_permitted
    ev_early = ho.evaluate_holdout_batch(base_ok, deployment_mode=ho.DeploymentMode.MULTI_USER,
                                         peeking=pk_early).evaluations[0]
    assert ev_early.failed_gate_codes == ("peeking_violation",) and not ev_early.causal_claim_permitted

    leak_obs = list(base_ok)
    idx_h = next(i for i, o in enumerate(leak_obs) if o.arm is ho.HoldoutArm.HOLDOUT)
    leak_obs[idx_h] = dataclasses.replace(leak_obs[idx_h], exposure_evidence=ho.ExposureEvidence.READ_ACK)
    ev_leak = ho.evaluate_holdout_batch(tuple(leak_obs), deployment_mode=ho.DeploymentMode.MULTI_USER,
                                        peeking=pk_ok).evaluations[0]
    assert ev_leak.failed_gate_codes == ("holdout_contamination",) and ev_leak.exposure.holdout_leakage_count == 1

    harm_ok = _cohort(ref, prefix="h1g", show_n=50, hold_n=50, show_ok=4, hold_ok=34, show_miss=8, hold_miss=10)
    harm_bad = _cohort(ref, prefix="h1g", show_n=50, hold_n=50, show_ok=4, hold_ok=32, show_miss=8, hold_miss=11)
    ev_hok = ho.evaluate_holdout_batch(harm_ok, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_hok.dormant_recommended
    ev_hbad = ho.evaluate_holdout_batch(harm_bad, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_hbad.failed_gate_codes == ("excessive_missingness",) and not ev_hbad.dormant_recommended

    for ext_miss, exp_g in ((0, ()), (16, ("excessive_missingness", "differential_missingness"))):
        ev_t = ho.evaluate_holdout_batch(
            _cohort(ref, prefix="ec", show_n=50, hold_n=50, show_ok=28, hold_ok=6, show_miss=ext_miss),
            deployment_mode=ho.DeploymentMode.MULTI_USER,
        ).evaluations[0]
        assert ev_t.failed_gate_codes == exp_g
        assert ev_t.causal_benefit_supported is (exp_g == ())

    o_cd2, o_cd0 = (
        ho.simulate_trial_observations(
            seed=11, policy=ho.HoldoutPolicyConfig("pv-fixed", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
                                                   0.5, carryover_cooldown_tasks=cd),
            lesson_ref=ref, num_tasks=80, baseline_success_rate=0.4, true_effect=0.4,
            read_ack_rate=0.9, served_only_rate=0.05)
        for cd in (2, 0)
    )
    assert ho.evaluate_holdout_batch(o_cd2, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[
        0].failed_gate_codes == ("carryover_violation",)
    assert ho.evaluate_holdout_batch(o_cd0, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[
        0].causal_benefit_supported

    ref_ex = ho.LessonRef("les-ex", 0, 1, _D2)
    ex_drift = _hobs("t-ed", "d-ed", ref_ex, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW,
                     in_denom=False, is_excl=True, assign_p=1.0, fstrat=None,
                     mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON)
    r_drift = _hobs("t-ed", "d-rd", ref, arm=ho.HoldoutArm.SHOW, in_denom=True, assign_p=0.5, seq=2,
                    mode=ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK)
    ev_ed = ho.evaluate_holdout_batch((*base_ok, ex_drift, r_drift), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert {e.lesson_ref for e in ev_ed.evaluations} == {ref}
    assert "mixed_task_policy_modes" in ev_ed.evaluations[0].quality_checks[0].observed

    with pytest.raises(BrainError, match="invalid non-focal SHOW assignment_probability"):
        ho.CandidateAssignment(ref, ho.CandidateKind.LESSON, ho.HoldoutArm.SHOW, True, 1.0, 0.5,
                               False, ho.LessonExclusionReason.NONE, "pv-1", False)
    _, bad_v = hc.classify_observation(_hobs("t-nf", "d-nf", ref, arm=ho.HoldoutArm.SHOW, in_denom=False, assign_p=0.5))
    assert bad_v == ["invalid_propensity_probability"]


def test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip() -> None:
    """B: non-str key before set diff, opaque IDs, Option(i/ii) arm oracle, post-dedup exp, Opt-ii rt, immut."""
    class _StrAliasKey:
        def __hash__(self) -> int: return hash("task_id")
        def __eq__(self, other: object) -> bool: return other == "task_id"

    sample_d = _hobs("t-1", "d-1", ho.LessonRef("les-k", 0, 1, _D1)).to_dict()
    bad_d = {(_StrAliasKey() if k == "task_id" else k): v for k, v in sample_d.items()}
    with pytest.raises(BrainError, match="non-str key rejected"):
        hc.parse_holdout_observation(cast(Any, bad_d))

    ref_a, ref_b = ho.LessonRef("les-a", 0, 1, _D1), ho.LessonRef("les-b", 0, 1, _D2)
    cands = (ho.HoldoutCandidate(ref_a, ho.CandidateKind.LESSON), ho.HoldoutCandidate(ref_b, ho.CandidateKind.LESSON))
    for bad_id in ("", "bad id", "\ud800"):
        for kw in ({"task_id": bad_id}, {"principal_id": bad_id}, {"repo_id": bad_id}, {"checkout_id": bad_id}):
            base_kw = {"mode": ho.PrepareTaskMode.WORK, "task_id": "t1", "principal_id": "p1",
                       "repo_id": "r1", "checkout_id": "c1", "candidates": cands, **kw}
            with pytest.raises(BrainError):
                ho.compute_request_digest(**cast(Any, base_kw))
        with pytest.raises(BrainError):
            ho.compare_option_i_vs_option_ii(seed=1, policy_version_prefix=bad_id, holdout_probability=0.5, requests=())
    with pytest.raises(BrainError, match="OpenPolicyDecisionRef"):
        h_app.OpenPolicyDecisionRef("", "t", "s", "r", "§1")

    reqs = tuple(ho.DeliveryRequest(
        f"d-{i}", f"t-{i}", "p1", "r1", "c1", f"idem-r32-0000{i:04d}", ho.PrepareTaskMode.WORK, cands,
        ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id=f"t-{i}",
                                  principal_id="p1", repo_id="r1", checkout_id="c1", candidates=cands),
    ) for i in range(6))
    cmp_res = ho.compare_option_i_vs_option_ii(seed=9, policy_version_prefix="pv-cmp",
                                               holdout_probability=0.5, requests=reqs)
    def _assert_opt1_oracle(rec: ho.DeliveryHoldoutRecord) -> None:
        focal = [a for a in rec.assignments if a.focal_selected]
        assert len(focal) == 1 and rec.focal_lesson_ref == focal[0].ref
        assert sum(1 for a in rec.assignments if a.in_denominator) == 1
        assert all((a.in_denominator is False and a.arm is ho.HoldoutArm.SHOW and a.assignment_probability == 1.0)
                   for a in rec.assignments if not a.focal_selected)
    for r in cmp_res.option_i.records:
        _assert_opt1_oracle(r)
    rec0 = cmp_res.option_i.records[0]
    a_foc = next(a for a in rec0.assignments if a.focal_selected)
    a_non = next(a for a in rec0.assignments if not a.focal_selected)
    swapped_non = dataclasses.replace(a_foc, arm=ho.HoldoutArm.SHOW, delivered=True, selection_probability=0.0,
                                      assignment_probability=1.0, focal_selected=False, in_denominator=False)
    swapped_foc = dataclasses.replace(a_non, arm=a_foc.arm, delivered=a_foc.delivered,
                                      selection_probability=a_foc.selection_probability,
                                      assignment_probability=a_foc.assignment_probability,
                                      focal_selected=True, in_denominator=True)
    with pytest.raises((AssertionError, BrainError)):
        _assert_opt1_oracle(dataclasses.replace(rec0, assignments=(swapped_non, swapped_foc)))

    dedup_ev = ho.evaluate_holdout_batch((
        _hobs("t-dd", "d-1", ref_a, exp=ho.ExposureEvidence.UNKNOWN, seq=1),
        _hobs("t-dd", "d-2", ref_a, exp=ho.ExposureEvidence.READ_ACK, seq=2),
    )).evaluations[0]
    assert dedup_ev.exposure.read_ack.assigned_count == 1 and dedup_ev.deduplicated_delivery_rows == 1

    pol2 = ho.HoldoutPolicyConfig("pv-2", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.25)
    opt2_obs = ho.simulate_trial_observations(seed=5, policy=pol2, lesson_ref=ref_a, num_tasks=20,
                                             baseline_success_rate=0.4, true_effect=0.2)
    assert all(hc.parse_holdout_observation(r.to_dict(), allow_legacy_omitted=False) == r for r in opt2_obs)
    assert ho.evaluate_holdout_batch(opt2_obs).evaluations[0].itt.show_assigned_total > 0

    sim = ho.HoldoutSimulator(seed=5, policy=pol2)
    with pytest.raises(BrainError) as e_imm:
        sim.seed = 6
    assert e_imm.value.code is ErrorCode.INVALID_INPUT
