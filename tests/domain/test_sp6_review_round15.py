"""Regression tests closing all Codex CLI Round-15 P1 and P2 findings across Streams A-D."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from superbrain.application import sp6_holdout_report as h_app
from superbrain.application import sp6_public_bundle as pb_app
from superbrain.application import sp6_report as m_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import canonical as cjson
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_TS = "2026-12-06T12:00:00.000000Z"
_DEST = "github.com/ensemble-agents/public-skills"


def _pb_setup(raw: bytes = b"# Clean Skill\nNo secrets here.\n") -> tuple[
    pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], str
]:
    res_dig = cjson.digest_bytes(raw)
    res_in = pb.SkillResourceInput("SKILL.md", raw, res_dig, False)
    src_dig = pb.compute_skill_source_digest((res_in,))
    sref = pb.SkillRef("sk-pub", 0, 1, src_dig)
    lineage = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, res_dig)),))
    cand = pb.SkillCandidate(
        sref, "demo-skill", "Public summary", "dan", pb.SkillScope.OWNER,
        pb.SkillLifecycleState.ACTIVE, (res_in,), lineage, False, (),
    )
    entry = pb.ResourceDistributionEntry(
        res_dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED,
        "Apache-2.0", True, True, "Public Maintainer",
    )
    pol = pb.PolicyBundleState(
        store_id="store-1", owner_id="dan", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(
            pb.O1DecisionStatus.FIXTURE_PROVISIONAL, "Apache-2.0", frozenset({"Apache-2.0", "MIT"})),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)},
    )
    return pol, cand, {res_dig: entry}, res_dig


def _sign_msg(pol: pb.PolicyBundleState, action: ka.ApprovalAction, sub: str, *, nonce: str,
              digs: tuple[kern.ResourceDigest, ...] = ()) -> ka.ApprovalMessage:
    return ka.ApprovalMessage(
        store_id=pol.store_id, owner_id="dan", trust_generation=pol.trust_generation,
        action=action, subject_id=sub, subject_revision=1, resource_digests=digs, target_files=(),
        risk_level=ka.RiskLevel.HIGH, risk_policy_version=pol.risk_policy_version,
        recovery_scope=ka.RecoveryScope.NONE, nonce=nonce, expires_at=_NOW + timedelta(minutes=10),
    )


def _sign_pub(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str) -> pb.SkillPublishApproval:
    return pb.SkillPublishApproval(
        f"apr-{nonce}", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        _sign_msg(pol, ka.ApprovalAction.SKILL_PUBLISH, st.approval_subject_id,
                  nonce=nonce, digs=st.approval_resource_digests),
        st.manifest.target_destination, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records),
    )


def _ik(tag: str) -> str:
    return f"idem-r15-key-{tag:0<4}"


def _req(
    did: str, tid: str, pid: str, repo: str, chk: str, idem: str,
    cands: tuple[ho.HoldoutCandidate, ...], *, mode: ho.PrepareTaskMode = ho.PrepareTaskMode.WORK,
) -> ho.DeliveryRequest:
    dig = ho.compute_request_digest(
        mode=mode, task_id=tid, principal_id=pid, repo_id=repo, checkout_id=chk, candidates=cands)
    return ho.DeliveryRequest(
        did, tid, pid, repo, chk, _ik(idem) if mode is ho.PrepareTaskMode.WORK else None, mode, cands, dig)


def _obs(tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
         delivered: bool = True, exp: ho.ExposureEvidence = ho.ExposureEvidence.READ_ACK,
         comp: ho.ObservationCompleteness = ho.ObservationCompleteness.COMPLETE,
         out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, in_denom: bool = True,
         prob: float = 0.5, delivery_sequence: int | None = None) -> ho.HoldoutTrialObservation:
    p_a = prob if arm is ho.HoldoutArm.HOLDOUT else 1.0 - prob
    return ho.HoldoutTrialObservation(tid, did, 1, "pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, arm,
                                      delivered, 1.0, p_a, exp, comp, out, in_denominator=in_denom,
                                      delivery_sequence=delivery_sequence)


def test_cd_p1_1_revoked_public_id_blocked_in_staging_and_pre_publish() -> None:
    pol, cand, mat, _ = _pb_setup()
    lock = pb.LockHwmState()
    st, st_dto = pb_app.stage_public_bundle_for_approval(
        [cand], policy=pol, lock=lock, rights_matrix=mat, target_destination=_DEST, published_at=_TS)
    assert st is not None and st_dto.outcome == "staged"
    pid1 = st.manifest.skills[0].public_id
    pol_rev = pb.revoke_public_id(pol, pid1, revoked_at=_TS)

    st_bad, bad_dto = pb_app.stage_public_bundle_for_approval(
        [cand], policy=pol_rev, lock=lock, rights_matrix=mat, target_destination=_DEST, published_at=_TS)
    assert st_bad is None and bad_dto.reject_code == pb.RejectCode.SKILL_REVOKED.value
    with pytest.raises(pb.PublicBundleError) as e_pre:
        pb.verify_pre_publish(st, approval=_sign_pub(st, pol, nonce="n1"),
                              current_candidates=[cand], policy=pol_rev, lock=lock, rights_matrix=mat, now=_NOW)
    assert e_pre.value.reject_code in (pb.RejectCode.SKILL_REVOKED, pb.RejectCode.REVOCATION_LIST_STALE)

    # Reconstructed/forged manifest listing revoked pid1 in BOTH skills and revocations fails SKILL_REVOKED.
    bad_man = dataclasses.replace(
        st.manifest, revocations=pb.compute_required_revocations(pol_rev, fallback_timestamp=_TS))
    bad_arch = pb.PublicBundleArchive(manifest=bad_man, files=st.archive.files)
    bad_sub = pb.skill_publish_subject_id(target_destination=_DEST, manifest_digest=bad_man.manifest_digest(),
                                          source_skill_refs=[cand.skill_ref],
                                          filtered_resource_digests=(
                                              kern.ResourceDigest("manifest.json", bad_man.manifest_digest()),
                                              *(kern.ResourceDigest(p, cjson.digest_bytes(b))
                                                for p, b in st.filtered_bytes_by_path.items())))
    bad_st = pb.StagedPublicBundle(bad_man, bad_arch, bad_man.manifest_digest(), bad_arch.archive_digest(),
                                   st.skill_records, st.filtered_bytes_by_path,
                                   (kern.ResourceDigest("manifest.json", bad_man.manifest_digest()),
                                    *(kern.ResourceDigest(p, cjson.digest_bytes(b))
                                      for p, b in st.filtered_bytes_by_path.items())), bad_sub)
    with pytest.raises(pb.PublicBundleError) as e_both:
        pb.verify_pre_publish(bad_st, approval=_sign_pub(bad_st, pol_rev, nonce="n2"),
                              current_candidates=[cand], policy=pol_rev, lock=lock, rights_matrix=mat, now=_NOW)
    assert e_both.value.reject_code is pb.RejectCode.SKILL_REVOKED

    # Positive twin: same public_name with updated filtered bytes yields new PublicSkillId and publishes cleanly.
    pol2, cand2, mat2, _ = _pb_setup(b"# Clean Skill v2\nUpdated body.\n")
    pol2 = dataclasses.replace(
        pol2, revoked_public_ids=pol_rev.revoked_public_ids, security_epoch=pol_rev.security_epoch)
    st2, _ = pb_app.stage_public_bundle_for_approval(
        [cand2], policy=pol2, lock=lock, rights_matrix=mat2, target_destination=_DEST, published_at=_TS)
    assert st2 is not None and st2.manifest.skills[0].public_id != pid1
    assert any(r.public_id == pid1 for r in st2.manifest.revocations)
    pub_steps: list[str] = []
    live2 = [(pol2, lock)]
    out2, pub_dto = pb_app.publish_public_bundle_checked(
        st2, export_id="exp-v2", approval=_sign_pub(st2, pol2, nonce="n3"), current_candidates=[cand2],
        policy=pol2, lock=lock, rights_matrix=mat2, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: pub_steps.append("emit") or True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, lk: live2.__setitem__(0, (p, lk)) or pub_steps.append("commit"),
        on_export_completed=lambda _p, _b: pub_steps.append("done"),
        pre_emit_state_fn=lambda: (live2[0][0], mat2, None, live2[0][1]))
    assert out2 is not None and pub_dto.outcome == "published" and pub_steps == ["commit", "emit", "done"]


def test_cd_p1_2_cold_restore_unverified_markers_fail_closed() -> None:
    pol, cand, mat, res_dig = _pb_setup()
    # Cold restore (live=None) with export_hwm=0 and security_epoch_hwm=2 > backup=0 stays locked on empty reconcile.
    cold0, clock0 = pb.restore_policy_store(None, pb.LockHwmState(security_epoch_hwm=2), pol)
    assert cold0.reconciliation_required and cold0.security_markers_unverified and clock0.security_markers_unverified
    cold0_2, clock0_2 = pb.restore_policy_store(None, clock0, pol)
    assert cold0_2.security_markers_unverified and clock0_2.security_markers_unverified

    sub_empty = pb.reconcile_subject_id(
        store_id=cold0_2.store_id, trust_generation=cold0_2.trust_generation, observed_manifests=[],
        repo_policies=cold0_2.repo_policies, o1_policy=cold0_2.o1_policy)
    with pytest.raises(BrainError) as e_cold0:
        pb.reconcile_policy_exports(
            cold0_2, clock0_2, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_msg(cold0_2, ka.ApprovalAction.POLICY_CHANGE, sub_empty, nonce="rc-0"), now=_NOW)
    assert e_cold0.value.code is ErrorCode.INTEGRITY_FAILURE

    # Also fails with export_hwm=1 (published manifest lacking lost quarantine/rights markers) unless reverified.
    st1 = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                 target_destination=_DEST, published_at=_TS)
    steps1: list[str] = []
    live1 = [(pol, pb.LockHwmState())]
    pub1 = pb.publish_approved_bundle(
        st1, export_id="e1", approval=_sign_pub(st1, pol, nonce="n1"),
        current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: steps1.append("emit") or True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, lk: live1.__setitem__(0, (p, lk)) or steps1.append("commit"),
        on_export_completed=lambda _p, _b: steps1.append("done"), archive_check_fn=pb_app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (live1[0][0], mat, None, live1[0][1]))
    assert steps1 == ["commit", "emit", "done"]
    lost_lock = dataclasses.replace(pub1.lock, security_epoch_hwm=3)
    cold1, clock1 = pb.restore_policy_store(None, lost_lock, pol)
    assert cold1.security_markers_unverified and clock1.security_markers_unverified
    k_recs1 = pb_app.match_known_export_records([pub1.archive.manifest], [cand])
    sub_m1 = pb.reconcile_subject_id(
        store_id=cold1.store_id, trust_generation=cold1.trust_generation,
        observed_manifests=[pub1.archive.manifest], known_records=k_recs1,
        repo_policies=cold1.repo_policies, o1_policy=cold1.o1_policy)
    with pytest.raises(BrainError) as e_cold1:
        pb.reconcile_policy_exports(
            cold1, clock1, observed_manifests=[pub1.archive.manifest], channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_msg(cold1, ka.ApprovalAction.POLICY_CHANGE, sub_m1, nonce="rc-1"), now=_NOW,
            known_records=k_recs1)
    assert e_cold1.value.code is ErrorCode.INTEGRITY_FAILURE
    assert pb_app.query_revocation_ledger(cold1, clock1).reconciliation_required is True

    # Recovering only 1 marker for 3 lost epochs fails closed; recovering >=3 distinct markers opens egress.
    sub_one = pb.reconcile_subject_id(
        store_id=cold1.store_id, trust_generation=cold1.trust_generation, observed_manifests=[pub1.archive.manifest],
        known_records=k_recs1, restored_quarantined_digests=(res_dig,), security_markers_reverified=True,
        repo_policies=cold1.repo_policies, o1_policy=cold1.o1_policy)
    with pytest.raises(BrainError, match="recovered markers insufficient"):
        pb_app.reconcile_public_bundle_history(
            cold1, clock1, observed_manifests=[pub1.archive.manifest], channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_msg(cold1, ka.ApprovalAction.POLICY_CHANGE, sub_one, nonce="rc-short"), now=_NOW,
            known_candidates=(cand,), restored_quarantined_digests=(res_dig,), security_markers_reverified=True)
    sub_rec = pb.reconcile_subject_id(
        store_id=cold1.store_id, trust_generation=cold1.trust_generation, observed_manifests=[pub1.archive.manifest],
        known_records=k_recs1, restored_quarantined_digests=(res_dig,), restored_revoked_rights_digests=(_D2,),
        restored_revoked_skill_ids=("sk-lost-1",), security_markers_reverified=True,
        repo_policies=cold1.repo_policies, o1_policy=cold1.o1_policy)
    rec_pol, rec_lock, rec_dto = pb_app.reconcile_public_bundle_history(
        cold1, clock1, observed_manifests=[pub1.archive.manifest], channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_msg(cold1, ka.ApprovalAction.POLICY_CHANGE, sub_rec, nonce="rc-ok"), now=_NOW,
        known_candidates=(cand,), restored_quarantined_digests=(res_dig,), restored_revoked_rights_digests=(_D2,),
        restored_revoked_skill_ids=("sk-lost-1",), security_markers_reverified=True)
    assert pub1.archive.manifest.skills[0].public_id in pb.find_affected_public_ids_for_resource(rec_pol, res_dig)
    assert rec_dto.reconciliation_required is False and res_dig in rec_pol.quarantined_digests
    assert pb_app.stage_public_bundle_for_approval(
        [cand], policy=rec_pol, lock=rec_lock, rights_matrix=mat, target_destination=_DEST, published_at=_TS
    )[1].reject_code == pb.RejectCode.RESOURCE_QUARANTINED.value

    # Clean sibling skill stages after cold recovery; warm restore unlocks on export_hwm=0 without marker args.
    pol_clean, cand_clean, mat_clean, _ = _pb_setup(b"# Sibling Clean Skill\nSafe content.\n")
    rec_pol = dataclasses.replace(rec_pol, repo_policies={**rec_pol.repo_policies, **pol_clean.repo_policies})
    st_ok, _ = pb_app.stage_public_bundle_for_approval(
        [cand_clean], policy=rec_pol, lock=rec_lock, rights_matrix=mat_clean,
        target_destination=_DEST, published_at=_TS)
    assert st_ok is not None
    warm_live = pb.quarantine_digest(pol, res_dig)
    warm_pol, warm_lock = pb.restore_policy_store(warm_live, pb.LockHwmState(), pol)
    assert warm_pol.reconciliation_required and not warm_pol.security_markers_unverified
    sub_w = pb.reconcile_subject_id(
        store_id=warm_pol.store_id, trust_generation=warm_pol.trust_generation,
        observed_manifests=[], repo_policies=warm_pol.repo_policies, o1_policy=warm_pol.o1_policy)
    w_done, _ = pb.reconcile_policy_exports(
        warm_pol, warm_lock, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_msg(warm_pol, ka.ApprovalAction.POLICY_CHANGE, sub_w, nonce="rw"), now=_NOW)
    assert not w_done.reconciliation_required and res_dig in w_done.quarantined_digests


def test_ab_p1_1_deployment_mode_fails_closed_holdout_and_metrics() -> None:
    ref = ho.LessonRef("les-q7", 0, 1, _D1)
    pol = ho.HoldoutPolicyConfig("pv-1", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5)
    sim_obs = ho.simulate_trial_observations(
        seed=3, policy=pol, lesson_ref=ref, num_tasks=90, baseline_success_rate=0.25,
        true_effect=0.55, read_ack_rate=0.90, served_only_rate=0.05)
    assert ho.evaluate_holdout_batch(sim_obs).evaluations[0].conclusion is ho.CausalConclusion.Q7_SINGLE_USER_DEFERRED
    assert h_app.build_holdout_report(sim_obs).lessons[0].evidence_label is ho.EvidenceLabel.CORRELATIONAL
    with pytest.raises(BrainError):
        ho.evaluate_holdout_batch(sim_obs, deployment_mode=cast(ho.DeploymentMode, "multi_user"))
    multi_ev = ho.evaluate_holdout_batch(sim_obs, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert multi_ev.evidence_label is ho.EvidenceLabel.CAUSAL

    # Stream A LessonBenefitInput + JSON parser fail closed when deployment_mode is omitted or single_user.
    lbi_default = mt.LessonBenefitInput("l-1", 0, 1, _D1, 40, 40, 0.2, 0.7, 0.5, 0.3, 0.7, True)
    lbi_multi = mt.LessonBenefitInput(
        "l-1", 0, 1, _D2, 40, 40, 0.2, 0.7, 0.5, 0.3, 0.7, True, deployment_mode="multi_user")
    inp = mt.MetricsOracleInput(mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
                                (), (), (), (), (), (), (), (), (), (), (), (), (), mt.DurabilityObservation(None),
                                lesson_benefits=(lbi_default, lbi_multi))
    out = {b.digest: b.claim_label for b in mt.compute_metrics_oracle(inp).lesson_benefits}
    assert out[_D1] is mt.ClaimLabel.CORRELATIONAL and out[_D2] is mt.ClaimLabel.CAUSAL
    rep = m_app.build_sp6_metrics_report_from_dict({
        "spec_path": mt.PINNED_SPEC_PATH, "spec_sha256": mt.PINNED_SPEC_SHA256, "base_commit": mt.PINNED_BASE_COMMIT,
        "durability": {"tier": None, "reasons": []},
        "lesson_benefits": [{"lesson_id": "lj", "revision_epoch": 0, "revision": 1, "digest": _D1, "control_n": 40,
                             "treatment_n": 40, "control_rate": 0.2, "treatment_rate": 0.7, "effect_estimate": 0.5,
                             "ci_low": 0.3, "ci_high": 0.7, "quality_gates_passed": True, "failure_reasons": []}],
    })
    assert rep.lesson_benefits[0].claim_label is mt.ClaimLabel.CORRELATIONAL


def test_ab_p1_2_simulator_context_mismatch_rejects_without_pollution() -> None:
    l1 = ho.HoldoutCandidate(ho.LessonRef("les-a", 0, 1, _D1), ho.CandidateKind.LESSON)
    l2 = ho.HoldoutCandidate(ho.LessonRef("les-b", 0, 1, _D2), ho.CandidateKind.LESSON)
    for mode in (ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON):
        sim = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig("pv-ctx", mode, 0.5))
        r1 = sim.assign_delivery(_req("d1", "task-1", "p1", "r1", "c1", "idem-1", (l1,)))
        for idx, (pid, rep, chk) in enumerate((("p2", "r1", "c1"), ("p1", "r2", "c1"), ("p1", "r1", "c2")), start=2):
            with pytest.raises(BrainError) as exc:
                sim.assign_delivery(_req(f"d{idx}", "task-1", pid, rep, chk, f"idem-{idx}", (l1, l2)))
            assert exc.value.code is ErrorCode.IDENTITY_MISMATCH
        r2 = sim.assign_delivery(_req("d9", "task-1", "p1", "r1", "c1", "idem-9", (l1, l2)))
        assert r2.consistent_with_prior_task_delivery and r2.assignments[0].arm is r1.assignments[0].arm

    # run_policy_stream propagates consistent_with_prior_task_delivery=False when an arm illegally flips.
    c_act = (l1,)
    c_inact = (dataclasses.replace(l1, lifecycle_state=ho.LessonLifecycleState.DORMANT),)
    reqs_flip = (_req("df1", "tf", "p1", "r1", "c1", "if1", c_inact), _req("df2", "tf", "p1", "r1", "c1", "if2", c_act))
    assert ho.run_policy_stream(seed=5, policy=ho.HoldoutPolicyConfig(
        "pv-f", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.5), requests=reqs_flip
    ).multi_delivery_consistent is False


def test_ab_p1_3_request_digest_bound_to_canonical_payload() -> None:
    cand1 = (ho.HoldoutCandidate(ho.LessonRef("les-d1", 0, 1, _D1), ho.CandidateKind.LESSON),)
    cand2 = (ho.HoldoutCandidate(ho.LessonRef("les-d2", 0, 1, _D2), ho.CandidateKind.LESSON),)
    good = _req("dr1", "td1", "p1", "r1", "c1", "id-d1", cand1)
    with pytest.raises(BrainError) as e_bad:
        ho.DeliveryRequest("dr-x", "td1", "p1", "r1", "c1", "id-dx", ho.PrepareTaskMode.WORK, cand1, _D3)
    assert e_bad.value.code is ErrorCode.INVALID_INPUT

    sim = ho.HoldoutSimulator(
        seed=1, policy=ho.HoldoutPolicyConfig("pv-d", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.5))
    first = sim.assign_delivery(good)
    replay = sim.assign_delivery(_req("dr1-b", "td1", "p1", "r1", "c1", "id-d1", cand1))
    assert replay.replayed_from_idempotency and replay.assignments == first.assignments
    # Reusing good.request_digest with altered payload fails INVALID_INPUT; new matching digest raises CONFLICT.
    with pytest.raises(BrainError) as e_spoof:
        ho.DeliveryRequest(
            "dr2", "td1", "p1", "r1", "c1", _ik("id-d1"), ho.PrepareTaskMode.WORK, cand2, good.request_digest)
    assert e_spoof.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as e_con:
        sim.assign_delivery(_req("dr3", "td1", "p1", "r1", "c1", "id-d1", cand2))
    assert e_con.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    # Even a mutated/forged DISCOVER DeliveryRequest is rejected inside assign_delivery.
    disc = _req("dr-disc", "td1", "p1", "r1", "c1", "id-x", cand1, mode=ho.PrepareTaskMode.DISCOVER)
    object.__setattr__(disc, "request_digest", _D3)
    with pytest.raises(BrainError) as e_mut:
        sim.assign_delivery(disc)
    assert e_mut.value.code is ErrorCode.INVALID_INPUT


def test_ab_p1_4_redacted_skill_id_never_leaks_to_slices_or_json() -> None:
    sk_sec0 = mt.SkillRef("sk-secret", 0, 1, _D1)
    sk_sec1 = mt.SkillRef("sk-secret", 1, 2, _D2)
    sk_open = mt.SkillRef("sk-open", 0, 1, _D3)
    rd = kern.ResourceDigest("SKILL.md", _D1)
    for dup_ref in (sk_sec0, sk_sec1):
        with pytest.raises(BrainError):
            mt.SkillDeliveryRecord("d1", "t1", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (dup_ref,), ("sk-secret",))

    inp = mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        repo_configs=(mt.RepoObservationConfig("r1"),), skill_versions=(),
        deliveries=(
            mt.SkillDeliveryRecord("d1", "t1", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (sk_open,), ("sk-secret",)),
            mt.SkillDeliveryRecord("d2", "t2", "work", "r1", "claude", "linux", "u1",
                                   kern.SelectorPath.RULES, (sk_sec1,), ()),
        ),
        send_receipts=(
            mt.SkillSendReceiptRecord("rc-sec", "d1", "t1", "u1", "r1", "claude", "linux", sk_sec0,
                                      mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),
            mt.SkillSendReceiptRecord("rc-exp", None, "t1", "u1", "r1", "claude", "linux", sk_sec0,
                                      mt.ReadMode.EXPLICIT, mt.SendStatus.SERVED_ONLY, (rd,)),
        ),
        read_acks=(),
        agent_claims=(mt.AgentSkillClaimRecord("cl-1", "t1", None, "r1", "claude", "linux", "u1", sk_sec0),),
        observed_skill_uses=(mt.ObservedSkillUseRecord(
            "ob-sec", "t1", "d1", "r1", "claude", "linux", "u1", sk_sec0, (rd,), mt.CaptureTier.VERIFIED_HOST, False),),
        skill_patches=(), tasks=(), sessions=(), rehearsals=(), invocations=(), approvals=(),
        durability=mt.DurabilityObservation(None),
    )
    res = mt.compute_metrics_oracle(inp)
    assert res.funnel_audit.redacted_delivery_items_count == 1
    got_slices = {(s.skill_ref.skill_id, s.skill_ref.revision_epoch) for s in res.skill_slices}
    assert got_slices == {("sk-open", 0), ("sk-secret", 1)}
    q_json = m_app.query_skill_usage(inp, skill_id="sk-secret").to_json()
    assert '"revision_epoch":0' not in q_json and '"revision_epoch":1' in q_json
    full_json = m_app.build_sp6_metrics_report(inp).to_json()
    assert sk_sec0.digest not in full_json


def test_ab_p1_5_inactive_row_exposure_triggers_violation_and_contamination() -> None:
    ref = ho.LessonRef("les-inact", 0, 1, _D1)
    for bad_exp in (ho.ExposureEvidence.READ_ACK, ho.ExposureEvidence.SERVED_ONLY):
        ev = ho.evaluate_holdout_batch((
            _obs("t1", "d1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                 exp=ho.ExposureEvidence.UNKNOWN, delivery_sequence=1),
            _obs("t1", "d2", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False,
                 exp=bad_exp, comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN,
                 in_denom=False, delivery_sequence=2),
        ), deployment_mode=ho.DeploymentMode.MULTI_USER)
        assert "inactive_lesson_exposure_recorded" in ev.pipeline_violations
        assert ev.evaluations[0].pipeline_has_valid_assignments is False
        assert ev.evaluations[0].exposure.inactive_leakage_count == 1
        assert ev.evaluations[0].exposure.holdout_leakage_count == 0
        assert "holdout_contamination" in ev.evaluations[0].failed_gate_codes

    clean_ev = ho.evaluate_holdout_batch((
        _obs("t1", "d1", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
             exp=ho.ExposureEvidence.UNKNOWN, delivery_sequence=1),
        _obs("t1", "d2", ref, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False, exp=ho.ExposureEvidence.UNKNOWN,
             comp=ho.ObservationCompleteness.MISSING, out=ho.TaskOutcomeValue.UNKNOWN, in_denom=False,
             delivery_sequence=2),
    ), deployment_mode=ho.DeploymentMode.MULTI_USER)
    assert clean_ev.pipeline_violations == () and clean_ev.evaluations[0].exposure.holdout_leakage_count == 0
    assert clean_ev.evaluations[0].exposure.inactive_leakage_count == 0


def test_ab_p2_5_overflow_int_and_small_propensity_parity() -> None:
    huge: float = cast(float, 10**400)
    for bad_num in (huge, float("nan"), float("inf"), cast(float, True)):
        with pytest.raises(BrainError) as e_hm:
            ho.HoldoutCandidate(ho.LessonRef("les-p", 0, 1, _D1), ho.CandidateKind.LESSON, selector_score=bad_num)
        assert e_hm.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_mm:
            mt.LessonBenefitInput("l1", 0, 1, _D1, 30, 30, None, None, bad_num, None, None, True)
        assert e_mm.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_mj:
            m_app.build_sp6_metrics_report_from_dict({
                "spec_path": mt.PINNED_SPEC_PATH, "spec_sha256": mt.PINNED_SPEC_SHA256,
                "base_commit": mt.PINNED_BASE_COMMIT, "durability": {"tier": None, "reasons": []},
                "lesson_benefits": [{"lesson_id": "l1", "revision_epoch": 0, "revision": 1, "digest": _D1,
                                     "control_n": 30, "treatment_n": 30, "effect_estimate": bad_num,
                                     "quality_gates_passed": True, "failure_reasons": []}],
            })
        assert e_mj.value.code is ErrorCode.INVALID_INPUT

    tiny = 1e-7
    pol = ho.HoldoutPolicyConfig("pv-tiny", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, tiny)
    assert pol.holdout_probability == pytest.approx(tiny)
    cand = (ho.HoldoutCandidate(ho.LessonRef("les-t", 0, 1, _D1), ho.CandidateKind.LESSON),)
    cmp_dto = h_app.build_option_comparison_report(seed=1, policy_version_prefix="pt", holdout_probability=tiny,
                                                   requests=(_req("dt1", "tt1", "p1", "r1", "c1", "it1", cand),))
    assert cmp_dto.holdout_probability == pytest.approx(tiny) and '"holdout_probability":1e-07' in cmp_dto.to_json()
    ev_tiny = ho.evaluate_holdout_batch(
        (_obs("t1", "d1", cand[0].ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
              exp=ho.ExposureEvidence.UNKNOWN, prob=tiny),),
        deployment_mode=ho.DeploymentMode.MULTI_USER,
        gate_config=ho.QualityGateConfig(expected_holdout_probability=tiny),
    ).evaluations[0]
    assert ev_tiny.pipeline_has_valid_assignments
    assert "heterogeneous_or_invalid_propensity" not in ev_tiny.failed_gate_codes


def test_ab_p2_2_bh_exact_alpha_boundary_and_complete_arm_floor() -> None:
    ref1, ref2 = ho.LessonRef("les-b1", 0, 1, _D1), ho.LessonRef("les-b2", 0, 1, _D2)
    rows: list[ho.HoldoutTrialObservation] = []
    # 29 complete + 5 missing per arm -> < 30 complete -> INSUFFICIENT_SAMPLE even when total assigned == 34.
    for i in range(34):
        comp = ho.ObservationCompleteness.COMPLETE if i < 29 else ho.ObservationCompleteness.MISSING
        s_out = ho.TaskOutcomeValue.SUCCESS if i < 29 else ho.TaskOutcomeValue.UNKNOWN
        h_out = ho.TaskOutcomeValue.FAILURE if i < 29 else ho.TaskOutcomeValue.UNKNOWN
        rows.append(_obs(f"ts-{i}", f"ds-{i}", ref1, arm=ho.HoldoutArm.SHOW, delivered=True, comp=comp, out=s_out))
        rows.append(_obs(f"th-{i}", f"dh-{i}", ref1, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                         exp=ho.ExposureEvidence.UNKNOWN, comp=comp, out=h_out))
    ev_low = ho.evaluate_holdout_batch(rows, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev_low.conclusion is ho.CausalConclusion.INSUFFICIENT_SAMPLE and not ev_low.causal_claim_permitted

    # Verify BH partition: raw_p <= 0.05 & adjusted_p > 0.05 -> CAUSAL_INCONCLUSIVE_NEUTRAL, causal_claim=True.
    repo_root = Path(__file__).resolve().parents[2]
    assert (repo_root / "docs" / "design" / "sp6-holdout-design.md").exists()
    rows2: list[ho.HoldoutTrialObservation] = []
    for i in range(40):
        rows2.append(_obs(f"b1s-{i}", f"d1s-{i}", ref1, arm=ho.HoldoutArm.SHOW, delivered=True,
                          out=ho.TaskOutcomeValue.SUCCESS if i < 26 else ho.TaskOutcomeValue.FAILURE))
        rows2.append(_obs(f"b1h-{i}", f"d1h-{i}", ref1, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                          exp=ho.ExposureEvidence.UNKNOWN,
                          out=ho.TaskOutcomeValue.SUCCESS if i < 16 else ho.TaskOutcomeValue.FAILURE))
        rows2.append(_obs(f"b2s-{i}", f"d2s-{i}", ref2, arm=ho.HoldoutArm.SHOW, delivered=True,
                          out=ho.TaskOutcomeValue.SUCCESS if i < 20 else ho.TaskOutcomeValue.FAILURE))
        rows2.append(_obs(f"b2h-{i}", f"d2h-{i}", ref2, arm=ho.HoldoutArm.HOLDOUT, delivered=False,
                          exp=ho.ExposureEvidence.UNKNOWN,
                          out=ho.TaskOutcomeValue.SUCCESS if i < 20 else ho.TaskOutcomeValue.FAILURE))
    ev2 = ho.evaluate_holdout_batch(rows2, deployment_mode=ho.DeploymentMode.MULTI_USER).evaluations[0]
    assert ev2.itt.raw_p_value is not None and ev2.itt.raw_p_value < 0.05
    assert ev2.itt.adjusted_p_value is not None and ev2.itt.adjusted_p_value > 0.05
    assert ev2.causal_claim_permitted and ev2.evidence_label is ho.EvidenceLabel.CAUSAL
    assert ev2.conclusion is ho.CausalConclusion.CAUSAL_INCONCLUSIVE_NEUTRAL
