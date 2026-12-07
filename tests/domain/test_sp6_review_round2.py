"""Regression suite (positive + negative twins) for SP6 Round-2 independent review remediations."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import LineageRef, ObjectRef, ResourceDigest
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import SelectorPath
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.measurement import holdout as ho
from superbrain.domain.measurement import metrics as mt
from superbrain.domain.measurement.holdout._classify import classify_observation, normalize_task_trial

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TS, DONE_TS = "2026-12-06T12:00:00.000000Z", "2026-12-06T12:00:05.000000Z"
D_1, D_2, D_3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
DEST = "github.com/superbrain-public/skills"


def _pub_setup(
    *, rel_path: str = "SKILL.md", raw: bytes = b"# Clean\nGuide text.\n",
    summary: str = "Clean guide.", attribution: str = "owner-authored", pname: str = "clean-skill",
    sid: str = "sk-1", rev_epoch: int = 1,
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry], pb.SkillResourceInput]:
    dig = digest_bytes(raw)
    res = pb.SkillResourceInput(rel_path, raw, dig, False, False)
    sref = pb.SkillRef(sid, rev_epoch, 1, pb.compute_skill_source_digest((res,)))
    lin = frozenset({LineageRef("own-1", "repo-1", ObjectRef("skill_blob", "obj-1", 1, dig))})
    cand = pb.SkillCandidate(
        sref, pname, summary, "own-1", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE, (res,), lin,
    )
    pol = pb.PolicyBundleState(
        store_id="st-1", owner_id="own-1", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "own-1", True, True)},
    )
    mat = {dig: pb.ResourceDistributionEntry(
        dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, attribution,
    )}
    return cand, pol, mat, res


def _sign(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, ref: pb.SkillRef, nonce: str = "n1") -> (
    pb.SkillPublishApproval
):
    msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id=pol.owner_id, action=ka.ApprovalAction.SKILL_PUBLISH,
        risk_level=ka.RiskLevel.HIGH, risk_policy_version=pol.risk_policy_version,
        trust_generation=pol.trust_generation, subject_id=st.approval_subject_id, subject_revision=1,
        resource_digests=st.approval_resource_digests, target_files=(), recovery_scope=ka.RecoveryScope.NONE,
        expires_at=NOW + timedelta(minutes=10), nonce=nonce,
    )
    return pb.SkillPublishApproval(
        f"apr-{nonce}", "sig-1", ka.ApprovalChannel.PASSKEY_UV,
        ka.assurance_for(ka.ApprovalChannel.PASSKEY_UV), msg, DEST, st.manifest_digest,
        st.filtered_bytes_by_path, (ref,),
    )


def test_round2_stream_c_privacy_and_leak_scan() -> None:
    """Round-2 Stream C privacy: path symmetry, /-split secrets, linear userinfo, secret files, static contexts."""
    priv_fn = app.make_privacy_public_filter()
    for good_path in ("references/api/getting_started_with_superbrain.md", "skills/clean-guide/SKILL.md"):
        cand, pol, mat, res = _pub_setup(rel_path=good_path)
        assert priv_fn(res.raw_bytes, good_path) == res.raw_bytes
        st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                    target_destination=DEST, published_at=TS, filter_fn=priv_fn)
        app.assert_archive_privacy_clean(st.archive)

    for split_secret in (
        "references/ghp_12345678/90abcdef/12345678.md",
        "references/wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY.md",
    ):
        bad_cand, bad_pol, bad_mat, bad_res = _pub_setup(rel_path=split_secret)
        with pytest.raises(pb.PublicBundleError) as e_f:
            priv_fn(bad_res.raw_bytes, split_secret)
        assert e_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        bad_st = pb.stage_public_bundle([bad_cand], policy=bad_pol, lock=pb.LockHwmState(), rights_matrix=bad_mat,
                                        target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b)
        with pytest.raises(pb.PublicBundleError) as e_a:
            app.assert_archive_privacy_clean(bad_st.archive)
        assert e_a.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    long_benign = "http://" + "a" * 8000 + ":" + "b" * 8000
    assert pb.scan_for_internal_leaks({"url": long_benign}) == ()
    assert any("secret_pattern" in f for f in pb.scan_for_internal_leaks({"url": "https://alice:pw123@git.example/x"}))
    for sec_path in (".env", "ssh/id_ed25519", "config/credentials.json"):
        assert any("blocked_secret_filename" in f for f in pb.scan_for_internal_leaks({"path": sec_path}))
    raw_secret_key = "ghp_SecretToken1234567890"
    key_findings = pb.scan_for_internal_leaks({raw_secret_key: "ok"})
    assert key_findings and all(raw_secret_key not in f for f in key_findings)
    assert pb.scan_for_internal_leaks({"guide": "https://docs.example.com/start"}) == ()


def test_round2_stream_c_exporter_revocation_and_app() -> None:
    """Round-2 Stream C exporter: staged integrity, rights/license parity, pre-UTF8, intent hook, O(1) reconcile."""
    cand, pol, mat, res = _pub_setup()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=DEST, published_at=TS)
    with pytest.raises(pb.PublicBundleError):
        replace(st, archive_digest="sha256:" + "0" * 64)
    wrong_mat = {res.source_digest: replace(mat[res.source_digest], resource_digest=D_3)}
    with pytest.raises(pb.PublicBundleError) as e_r:
        pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=wrong_mat,
                               target_destination=DEST, published_at=TS)
    assert e_r.value.reject_code is pb.RejectCode.RIGHTS_UNVERIFIED

    bin_cand, _, _, _ = _pub_setup(raw=b"\xff\xfe\x00")
    bin_dig = bin_cand.resources[0].source_digest
    bin_mat = {bin_dig: pb.ResourceDistributionEntry(
        bin_dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, "owner-authored",
    )}
    with pytest.raises(pb.PublicBundleError) as e_utf:
        pb.stage_public_bundle([bin_cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=bin_mat,
                               target_destination=DEST, published_at=TS, filter_fn=lambda _b, _p: b"clean")
    assert e_utf.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED

    apr = _sign(st, pol, cand.skill_ref)
    drifted_mat = {res.source_digest: replace(mat[res.source_digest], attribution_label="other-org")}
    with pytest.raises(pb.PublicBundleError) as e_attr:
        pb.verify_pre_publish(st, approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
                              rights_matrix=drifted_mat, now=NOW)
    assert e_attr.value.reject_code is pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL

    committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []

    def boom_emit(_arc: pb.PublicBundleArchive) -> None:
        raise RuntimeError("disk offline")

    crash_out, crash_dto = app.publish_public_bundle_checked(
        st, export_id="e-crash", approval=apr, current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS,
        emit_fn=boom_emit, dispatch_now_fn=lambda: NOW, on_intent_committed=lambda p, lk: committed.append((p, lk)),
        pre_emit_state_fn=lambda: (committed[-1][0], mat, None, committed[-1][1]),
    )
    assert crash_out is not None and not crash_out.completed
    assert crash_dto.outcome == "maybe_exported_after_crash" and crash_dto.error_code == "transport_error"
    assert crash_dto.export_id == "e-crash"
    assert len(committed) == 1
    assert committed[0][0].export_intents["e-crash"].status is pb.ExportIntentStatus.MAYBE_EXPORTED

    c_dup_name, _, _, res2 = _pub_setup(sid="sk-2", raw=b"# Other\nContent\n")
    dup_mat = {**mat, res2.source_digest: replace(mat[res.source_digest], resource_digest=res2.source_digest)}
    rd_dup = app.inspect_public_bundle_readiness(
        [cand, c_dup_name], policy=pol, lock=pb.LockHwmState(), rights_matrix=dup_mat,
        target_destination=DEST, published_at=TS,
    )
    assert not rd_dup.ready_for_staging and any(c == "invalid_scope" for _, c in rd_dup.blocked_skills)
    c_dup_ref = replace(cand, public_name="clean-skill-2")
    rd_ref = app.inspect_public_bundle_readiness(
        [cand, c_dup_ref], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=DEST, published_at=TS,
    )
    assert not rd_ref.ready_for_staging and any(c == "invalid_scope" for _, c in rd_ref.blocked_skills)
    over_cands = [
        replace(cand, public_name=f"sk-{i}", skill_ref=replace(cand.skill_ref, revision=i + 1))
        for i in range(pb.MAX_BUNDLE_SKILLS + 1)
    ]
    rd_over = app.inspect_public_bundle_readiness(
        over_cands, policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=DEST, published_at=TS,
    )
    assert not rd_over.ready_for_staging and any(c == "invalid_scope" for _, c in rd_over.blocked_skills)

    rec_pol = replace(pol, reconciliation_required=True)
    rec_msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id=pol.owner_id, trust_generation=pol.trust_generation,
        action=ka.ApprovalAction.POLICY_CHANGE,
        subject_id=pb.reconcile_subject_id(store_id=pol.store_id, trust_generation=pol.trust_generation,
                                           observed_manifests=(), repo_policies=pol.repo_policies,
                                           o1_policy=pol.o1_policy),
        subject_revision=1, resource_digests=(), target_files=(), risk_level=ka.RiskLevel.HIGH,
        risk_policy_version=pol.risk_policy_version, recovery_scope=ka.RecoveryScope.NONE,
        nonce="n-rec", expires_at=NOW + timedelta(minutes=10),
    )
    pid = st.manifest.skills[0].public_id
    r1 = st.skill_records[0]
    r2 = replace(r1, source_skill_ref=replace(r1.source_skill_ref, skill_id="sk-alt"))
    with pytest.raises(BrainError) as e_amb:
        pb.reconcile_policy_exports(rec_pol, pb.LockHwmState(reconciliation_required=True),
                                    observed_manifests=(), approval=rec_msg,
                                    channel=ka.ApprovalChannel.PASSKEY_UV, now=NOW, known_records=(r1, r2))
    assert e_amb.value.code is ErrorCode.INTEGRITY_FAILURE

    huge_m = replace(st.manifest, bundle_sequence=10**9)
    huge_sub = pb.reconcile_subject_id(store_id=pol.store_id, trust_generation=pol.trust_generation,
                                       observed_manifests=(huge_m,), known_records=(r1,),
                                       repo_policies=pol.repo_policies, o1_policy=pol.o1_policy)
    with pytest.raises(BrainError) as e_gap:
        pb.reconcile_policy_exports(rec_pol, pb.LockHwmState(reconciliation_required=True),
                                    observed_manifests=(huge_m,),
                                    approval=replace(rec_msg, subject_id=huge_sub),
                                    channel=ka.ApprovalChannel.PASSKEY_UV, now=NOW, known_records=(r1,))
    assert e_gap.value.code is ErrorCode.INTEGRITY_FAILURE
    ok_sub = pb.reconcile_subject_id(store_id=pol.store_id, trust_generation=pol.trust_generation,
                                     observed_manifests=(st.manifest,), known_records=(r1,),
                                     repo_policies=pol.repo_policies, o1_policy=pol.o1_policy)
    re_pol, re_lk = pb.reconcile_policy_exports(
        rec_pol, pb.LockHwmState(reconciliation_required=True), observed_manifests=(st.manifest,),
        approval=replace(rec_msg, subject_id=ok_sub, nonce="n-ok-rec"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=NOW, known_records=(r1,),
    )
    assert not re_pol.reconciliation_required and re_lk.export_sequence_hwm == 1 and pid == r1.public_id


def _prop_world_and_target(layer2: ka.Layer2State = ka.Layer2State.VERIFIED) -> tuple[pg.WorldSnapshot, pg.TargetSpec]:
    pol = pg.PolicySnapshot(
        "st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
        connected_harnesses=(pg.ConnectedHarnessState("claude-code", "1.0.0", D_1, layer2),),
    )
    spec = pg.TargetSpec("/repos/demo", "CLAUDE.md", ManagedFormat.MARKDOWN, "s1", D_2, True, D_1, "v:f1", "v:d1",
                         managed_slice_digest=D_3)
    snap = pg.TargetSnapshotEntry("/repos/demo", "CLAUDE.md", True, D_1, "v:f1", "v:d1", managed_slice_digest=D_3)
    return pg.WorldSnapshot(policy=pol, targets=(snap,)), spec


def _ev_d(
    idx: int, *, ch: pg.EvidenceChannel = pg.EvidenceChannel.CAPTURE_ADAPTER,
    claim: pg.ClaimType = pg.ClaimType.TECHNICAL, passed: bool = True,
) -> pg.EvidenceItem:
    ver = "verified_host" if ch is pg.EvidenceChannel.CAPTURE_ADAPTER else (
        "receipt_verified" if ch is pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM else "self_reported")
    return pg.EvidenceItem(
        f"ev-{idx}", "dan", "repo-1", f"t-{idx}", f"s-{idx}", ch, claim, D_1, ver,
        native_host_receipt_id=f"nhr-{idx}" if ver == "verified_host" else None,
        approval_receipt_id=f"apr-{idx}" if ver == "receipt_verified" else None,
        check_failed_before_fix=True, check_passed_after_fix=passed, command_matched=True,
    )


def test_round2_stream_d_evidence_apply_and_e2e() -> None:
    """Round-2 Stream D: markdown/slice PREFERENCE gate, allow_agent_reported scoping, fail-closed static apply."""
    world, spec = _prop_world_and_target()
    pref_ev = (_ev_d(1, ch=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.PREFERENCE),
               _ev_d(2, ch=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.PREFERENCE))
    for bad_spec in (replace(spec, managed_format=ManagedFormat.RAW), replace(spec, managed_slice_digest=None)):
        bad_req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                                     pg.ProposalScope.CHECKOUT, "raw-pref", evidence=pref_ev, targets=(bad_spec,))
        assert pg.evaluate_proposal_generation(
            bad_req, world, now=NOW)[0].outcome is pg.EligibilityOutcome.REJECT_INSUFFICIENT_EVIDENCE
    ok_req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                                pg.ProposalScope.CHECKOUT, "ok-pref", evidence=pref_ev, targets=(spec,))
    assert pg.evaluate_proposal_generation(
        ok_req, world, now=NOW)[0].outcome is pg.EligibilityOutcome.GENERATE_PROPOSAL

    skill = pg.SkillRevisionSpec("sk-p", 0, 1, D_1, target_scope=pg.ProposalScope.PROJECT)
    c6_w = replace(world, skill_resource_digests=(ResourceDigest("skill:sk-p", D_1),))
    for bad_ev in (
        (_ev_d(1, ch=pg.EvidenceChannel.CAPTURE_ADAPTER, passed=False),
         _ev_d(2, ch=pg.EvidenceChannel.CAPTURE_ADAPTER, passed=False)),
        (_ev_d(1, ch=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.TECHNICAL),
         _ev_d(2, ch=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.TECHNICAL)),
    ):
        r_bad = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY, pg.ComponentId.C6,
                                   pg.ProposalScope.PROJECT, "txt", evidence=bad_ev, skill=skill)
        assert pg.evaluate_proposal_generation(
            r_bad, c6_w, now=NOW)[0].outcome is pg.EligibilityOutcome.REJECT_INSUFFICIENT_EVIDENCE
    r_ok_c6 = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY, pg.ComponentId.C6, pg.ProposalScope.PROJECT, "txt",
        evidence=(_ev_d(1, ch=pg.EvidenceChannel.SUBMIT_EPISODE),), skill=skill,
    )
    ok_c6_out = pg.evaluate_proposal_generation(r_ok_c6, c6_w, now=NOW)[0].outcome
    assert ok_c6_out is pg.EligibilityOutcome.BYPASS_NO_PROPOSAL

    st_req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                                pg.ProposalScope.CHECKOUT, "apply", evidence=(_ev_d(1), _ev_d(2)), targets=(spec,))
    _, st_rec, _ = pg.evaluate_proposal_generation(st_req, world, now=NOW)
    assert st_rec is not None
    ap_rec, _ = pg.approve_proposal(st_rec, world, approval=st_rec.challenge_preview,
                                    channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=NOW, consumed_nonces=set())
    assert ap_rec is not None
    no_auth = pg.apply_proposal(ap_rec, world)[1]
    assert not no_auth.accepted and no_auth.error_reason == "apply_approval_or_grant_required"
    assert pg.apply_proposal(
        ap_rec, world, grant_trust_generation=world.policy.trust_generation,
    )[1].error_reason == "apply_approval_or_grant_required"
    grant_r2 = pg.issue_recovery_grant(
        ap_rec, world, journal_id="j-r2", apply_approval=pg.build_apply_challenge(ap_rec, nonce="apply-r2", now=NOW),
        channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=NOW, consumed_nonces=set(),
    )
    unreg = pg.apply_proposal(ap_rec, world, recovery_grant=grant_r2)[1]
    assert unreg.error_reason == "recovery_grant_inactive_or_stale"
    w_r2 = replace(world, policy=replace(world.policy, active_recovery_grants=(grant_r2,)))
    assert pg.apply_proposal(ap_rec, w_r2, recovery_grant=grant_r2)[1].accepted

    degraded_w, _ = _prop_world_and_target(ka.Layer2State.UNKNOWN)
    _, stages_term = pg.evaluate_end_to_end_oracle(
        st_req, world, end_phase=pg.LifecyclePhase.APPLY, approve_world=world, apply_world=degraded_w,
        approval_channel=ka.ApprovalChannel.TERMINAL, signer_id=None, now=NOW, approve_at=NOW,
    )
    assert not stages_term[-1].accepted and stages_term[-1].error_reason == "channel_forbidden_for_risk_or_layer2"
    _, stages_ok = pg.evaluate_end_to_end_oracle(
        st_req, world, end_phase=pg.LifecyclePhase.APPLY, approve_world=world, apply_world=degraded_w,
        approval_channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=NOW, approve_at=NOW,
    )
    assert stages_ok[-1].accepted and stages_ok[-1].checkout_mutated


def _ho(tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
        mode: ho.HoldoutPolicyMode = ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK,
        delivered: bool = True, in_denom: bool = True, sel_p: float = 1.0, win: bool = True,
        rep: bool | None = None, usr: bool | None = None, kind: ho.CandidateKind = ho.CandidateKind.LESSON,
        excl: bool = False) -> ho.HoldoutTrialObservation:
    ev = ho.ExposureEvidence.READ_ACK if delivered else ho.ExposureEvidence.UNKNOWN
    return ho.HoldoutTrialObservation(
        tid, did, 1, "p1", mode, ref, arm, delivered, sel_p, 0.5, ev,
        ho.ObservationCompleteness.COMPLETE, ho.TaskOutcomeValue.SUCCESS,
        repeat_error=rep, user_correction=usr, within_outcome_window=win,
        in_denominator=in_denom, candidate_kind=kind, is_excluded=excl,
    )


def test_round2_stream_b_holdout_chronology_and_validation() -> None:
    """Round-2 Stream B: INACTIVE precedence, chronological carryover, out-of-window diagnostics, Option II & batch."""
    l1, l_other = ho.LessonRef("les-1", 0, 1, D_1), ho.LessonRef("les-other", 0, 1, D_2)
    sim = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig(
        "pv", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.01, carryover_cooldown_tasks=2,
    ))
    c_l1 = ho.HoldoutCandidate(l1, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE)
    c_oth = ho.HoldoutCandidate(l_other, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE)
    c_inact_excl = ho.HoldoutCandidate(l1, ho.CandidateKind.LESSON, ho.LessonLifecycleState.DORMANT,
                                       exclusion_reason=ho.LessonExclusionReason.SAFETY)
    c_inact_sk = ho.HoldoutCandidate(l_other, ho.CandidateKind.SKILL, ho.LessonLifecycleState.DORMANT)
    prec_dig = ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id="tp", principal_id="u1",
                                         repo_id="r1", checkout_id="c1", candidates=(c_inact_excl, c_inact_sk))
    req_prec = ho.DeliveryRequest("d-prec", "tp", "u1", "r1", "c1", "00000000-0000-4000-8000-000000000001",
                                  ho.PrepareTaskMode.WORK, (c_inact_excl, c_inact_sk), prec_dig)
    rec_prec = sim.assign_delivery(req_prec)
    assert all(a.arm is ho.HoldoutArm.INELIGIBLE_INACTIVE and not a.delivered for a in rec_prec.assignments)
    assert classify_observation(
        _ho("ti", "di", l1, arm=ho.HoldoutArm.INELIGIBLE_INACTIVE, delivered=False, in_denom=False, excl=True)
    )[0] == "inactive"

    def mk_req(did: str, tid: str, knum: int, cands: tuple[ho.HoldoutCandidate, ...]) -> ho.DeliveryRequest:
        return ho.DeliveryRequest(
            did, tid, "u1", "r1", "chk-ov", f"00000000-0000-4000-8000-{knum:012d}", ho.PrepareTaskMode.WORK, cands,
            ho.compute_request_digest(mode=ho.PrepareTaskMode.WORK, task_id=tid, principal_id="u1",
                                      repo_id="r1", checkout_id="chk-ov", candidates=cands),
        )

    assert not sim.assign_delivery(mk_req("dx1", "task-1", 10, (c_oth,))).carryover_detected
    assert not sim.assign_delivery(mk_req("dx2", "task-2", 11, (c_l1,))).carryover_detected
    assert sim.assign_delivery(mk_req("dx3", "task-1", 12, (c_l1,))).assignments[0].delivered
    assert not sim.assign_delivery(mk_req("dx4", "task-2", 13, (c_l1,))).carryover_detected

    sim_pos = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig(
        "pv", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.01, carryover_cooldown_tasks=2,
    ))
    assert sim_pos.assign_delivery(mk_req("dp1", "task-1", 20, (c_l1,))).assignments[0].delivered
    assert sim_pos.assign_delivery(mk_req("dp2", "task-2", 21, (c_l1,))).carryover_detected
    assert sim_pos.assign_delivery(mk_req("dp3", "task-1", 22, (c_l1,))).assignments[0].delivered
    assert sim_pos.assign_delivery(mk_req("dp4", "task-2", 23, (c_l1,))).carryover_detected

    norm_late, late_viols = normalize_task_trial((_ho("tl", "dl", l1, win=False, rep=True, usr=True),))
    assert not late_viols and norm_late.repeat_error is None and norm_late.user_correction is None
    assert "option_ii_eligible_excluded_from_denominator" in classify_observation(
        _ho("to2", "do2", l1, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, in_denom=False)
    )[1]
    cross_ev = ho.evaluate_holdout_batch((
        _ho("tc", "dc1", l1, arm=ho.HoldoutArm.HOLDOUT, delivered=False, in_denom=True),
        _ho("tc", "dc2", l1, arm=ho.HoldoutArm.SHOW, delivered=True, in_denom=False),
    ))
    assert {"inconsistent_task_assignment", "holdout_item_delivered"} <= set(cross_ev.pipeline_violations)

    for bad_code, bad_rows in (
        ("mixed_policy_modes", (_ho("m1", "d1", l1, mode=ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK),
                                _ho("m2", "d2", l1, mode=ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON))),
        ("invalid_selection_probability", (_ho("sp1", "d3", l1, sel_p=0.0),)),
        ("expected_vs_declared_propensity_mismatch", (_ho("pr1", "d4", l1),)),
    ):
        ev = ho.evaluate_holdout_batch(bad_rows, gate_config=ho.QualityGateConfig(expected_holdout_probability=0.25))
        assert bad_code in ev.pipeline_violations


def test_round2_stream_a_metrics_validation_and_attribution() -> None:
    """Round-2 Stream A: HIGH+TERMINAL ban, LessonBenefit bounds, claim pairs, VERIFIED_HOST order, passive scope."""
    with pytest.raises(BrainError):
        mt.ApprovalAuditRecord("a1", ka.ApprovalAction.APPLY, ka.ApprovalChannel.TERMINAL,
                               ka.assurance_for(ka.ApprovalChannel.TERMINAL), ka.RiskLevel.HIGH)
    assert mt.ApprovalAuditRecord("a2", ka.ApprovalAction.APPLY, ka.ApprovalChannel.PASSKEY_UV,
                                  ka.assurance_for(ka.ApprovalChannel.PASSKEY_UV),
                                  ka.RiskLevel.HIGH).risk_level is ka.RiskLevel.HIGH
    for bad_kw in ({"control_rate": 1.2}, {"ci_low": 0.2, "ci_high": 0.1}, {"effect_estimate": 0.5, "ci_high": 0.3}):
        with pytest.raises(BrainError):
            mt.LessonBenefitInput("l1", 0, 1, D_1, 30, 30, bad_kw.get("control_rate", 0.5), 0.7,
                                  bad_kw.get("effect_estimate", 0.2), bad_kw.get("ci_low", 0.05),
                                  bad_kw.get("ci_high", 0.35), True)

    s_nom, s_other = mt.SkillRef("sk-nom", 0, 1, D_1), mt.SkillRef("sk-other", 0, 1, D_2)
    rd = ResourceDigest("SKILL.md", D_1)
    inp = mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        repo_configs=(mt.RepoObservationConfig("r1"), mt.RepoObservationConfig("r2")), skill_versions=(),
        deliveries=(mt.SkillDeliveryRecord("d1", "t1", "work", "r1", "claude", "linux", "u1",
                                           SelectorPath.RULES, (s_nom,)),),
        send_receipts=(), read_acks=(),
        agent_claims=(
            mt.AgentSkillClaimRecord("c-bad", "t1", "d1", "r1", "claude", "linux", "u1", s_other),
            mt.AgentSkillClaimRecord("c-ok", "t1", "d1", "r1", "claude", "linux", "u1", s_nom),
        ),
        observed_skill_uses=(
            mt.ObservedSkillUseRecord("o-unv", "t1", None, "r1", "claude", "linux", "u1", s_other, (rd,),
                                      mt.CaptureTier.UNVERIFIED, True),
            mt.ObservedSkillUseRecord("o-empty", "t1", None, "r1", "claude", "linux", "u1", s_other, (),
                                      mt.CaptureTier.VERIFIED_HOST, True),
            mt.ObservedSkillUseRecord("o-loc", "t1", None, "r1", "claude", "linux", "u1", s_nom, (rd,),
                                      mt.CaptureTier.VERIFIED_HOST, True),
        ),
        skill_patches=(),
        tasks=(mt.TaskObservationRecord("t-shared", "r1", "claude", "linux", "bugfix", "2026-W49",
                                        mt.CaptureTier.VERIFIED_HOST, observed_outcome=mt.OutcomeValue.SUCCESS),),
        sessions=(
            mt.SessionTelemetryRecord(D_3, "t-shared", "r2", "claude", "linux", "2026-W49", turns=8),
            mt.SessionTelemetryRecord(D_2, "t-shared", "r1", "claude", "linux", "2026-W49", turns=4),
        ),
        rehearsals=(), invocations=(), approvals=(), durability=mt.DurabilityObservation(None),
    )
    res = mt.compute_metrics_oracle(inp)
    assert [s.skill_ref for s in res.skill_slices] == [s_nom]
    assert res.skill_slices[0].levels.agent_claimed == 1
    assert res.skill_slices[0].unattributed_local_digest_match_count == 1
    assert res.funnel_audit.unverified_observed_count == 2
    assert res.funnel_audit.unattributed_local_digest_match_count == 1
    r1_slice = next(p for p in res.passive_slices if p.repo_id == "r1")
    r2_slice = next(p for p in res.passive_slices if p.repo_id == "r2")
    assert r1_slice.task_kind == "bugfix" and r1_slice.turns_mean == 4.0
    assert r2_slice.task_kind == "unknown" and r2_slice.turns_mean is None
