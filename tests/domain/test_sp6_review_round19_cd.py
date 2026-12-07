"""Regression tests closing Round-19 Codex CLI Stream C & D findings and guard isolations."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import canonical as cjson
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb

_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64
_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_TS = "2026-12-06T12:00:00.000000Z"
_DEST = "github.com/ensemble-agents/public-skills"


def _pb_setup(raw: bytes = b"# Clean Skill\nNo secrets.\n", *, sid: str = "sk-pub", pname: str = "demo-skill",
              extra_tokens: tuple[str, ...] = ()) -> tuple[
    pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], str
]:
    res_dig = cjson.digest_bytes(raw)
    res_in = pb.SkillResourceInput("SKILL.md", raw, res_dig, False)
    sref = pb.SkillRef(sid, 0, 1, pb.compute_skill_source_digest((res_in,)))
    lineage = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", f"obj-{sid}", 1, res_dig)),))
    cand = pb.SkillCandidate(
        sref, pname, "Clean public summary", "dan", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE,
        (res_in,), lineage, False, extra_tokens)
    entry = pb.ResourceDistributionEntry(
        res_dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, "Maintainer")
    pol = pb.PolicyBundleState(
        store_id="store-1", owner_id="dan", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.FIXTURE_PROVISIONAL, "Apache-2.0",
                                     frozenset({"Apache-2.0", "MIT"})),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    return pol, cand, {res_dig: entry}, res_dig


def _sign_msg(pol: pb.PolicyBundleState, action: ka.ApprovalAction, sub: str, *, nonce: str) -> ka.ApprovalMessage:
    return ka.ApprovalMessage(
        store_id=pol.store_id, owner_id="dan", trust_generation=pol.trust_generation, action=action,
        subject_id=sub, subject_revision=1, resource_digests=(), target_files=(), risk_level=ka.RiskLevel.HIGH,
        risk_policy_version=pol.risk_policy_version, recovery_scope=ka.RecoveryScope.NONE, nonce=nonce,
        expires_at=_NOW + timedelta(minutes=10))


def _sign_pub(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id="dan", trust_generation=pol.trust_generation,
        action=ka.ApprovalAction.SKILL_PUBLISH, subject_id=st.approval_subject_id, subject_revision=1,
        resource_digests=st.approval_resource_digests, target_files=(), risk_level=ka.RiskLevel.HIGH,
        risk_policy_version=pol.risk_policy_version, recovery_scope=ka.RecoveryScope.NONE, nonce=nonce,
        expires_at=_NOW + timedelta(minutes=10))
    return pb.SkillPublishApproval(
        f"apr-{nonce}", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED, msg,
        st.manifest.target_destination, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records))


def test_cd_r19_p1_1_cold_restore_zero_hwm_latch_sync_lock_and_new_marker_evidence() -> None:
    """CD-R19-P1-1: cold restore latches at HWM=0; already-present backup markers rejected when epochs lost."""
    pol, cand, mat, res_dig = _pb_setup()
    # Backup already has res_dig quarantined (epoch=1), then live quarantines D2 + syncs lock HWM to epoch=2.
    bkp_q = pb.quarantine_digest(pol, res_dig)
    lock_bkp = pb.sync_lock_security_hwm(bkp_q, pb.LockHwmState())
    assert lock_bkp.security_epoch_hwm == 1
    live_q = pb.quarantine_digest(bkp_q, _D2)
    lock_lost = pb.sync_lock_security_hwm(live_q, lock_bkp)
    assert lock_lost.security_epoch_hwm == 2

    # 1. Cold restore at zero HWM still sets security_markers_unverified and blocks unverified empty reconcile.
    c_zero, l_zero = pb.restore_policy_store(None, pb.LockHwmState(), pol)
    assert c_zero.security_markers_unverified and l_zero.security_markers_unverified
    sub0 = pb.reconcile_subject_id(
        store_id=pol.store_id, trust_generation=c_zero.trust_generation, observed_manifests=(),
        repo_policies=c_zero.repo_policies, o1_policy=c_zero.o1_policy)
    with pytest.raises(BrainError, match="cold restore"):
        pb.reconcile_policy_exports(
            c_zero, l_zero, observed_manifests=(), channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_msg(c_zero, ka.ApprovalAction.POLICY_CHANGE, sub0, nonce="rc-z"), now=_NOW)

    # 2. Cold restore after unsynced/synced loss rejects passing already-present backup marker (markers_changed=False).
    c_lost, l_lost = pb.restore_policy_store(None, lock_lost, bkp_q)
    assert c_lost.security_epoch == 1 and l_lost.security_epoch_hwm == 2
    assert c_lost.security_markers_unverified and l_lost.security_markers_unverified
    for kw in (
        {"security_markers_reverified": True},
        {"restored_quarantined_digests": (res_dig,), "security_markers_reverified": True},
    ):
        sub_noop = pb.reconcile_subject_id(
            store_id=c_lost.store_id, trust_generation=c_lost.trust_generation, observed_manifests=(),
            repo_policies=c_lost.repo_policies, o1_policy=c_lost.o1_policy, **kw)
        with pytest.raises(BrainError) as exc_noop:
            pb.reconcile_policy_exports(
                c_lost, l_lost, observed_manifests=(), channel=ka.ApprovalChannel.PASSKEY_UV,
                approval=_sign_msg(c_lost, ka.ApprovalAction.POLICY_CHANGE, sub_noop, nonce="rc-noop"),
                now=_NOW, **kw)
        assert exc_noop.value.code is ErrorCode.INTEGRITY_FAILURE

    # Positive twin: supplying the genuinely missing marker _D2 opens egress with both res_dig & _D2 quarantined.
    sub_ok = pb.reconcile_subject_id(
        store_id=c_lost.store_id, trust_generation=c_lost.trust_generation, observed_manifests=(),
        restored_quarantined_digests=(_D2,), security_markers_reverified=True,
        repo_policies=c_lost.repo_policies, o1_policy=c_lost.o1_policy)
    ok_pol, ok_lock = pb.reconcile_policy_exports(
        c_lost, l_lost, observed_manifests=(), channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_msg(c_lost, ka.ApprovalAction.POLICY_CHANGE, sub_ok, nonce="rc-ok"),
        now=_NOW, restored_quarantined_digests=(_D2,), security_markers_reverified=True)
    assert not ok_pol.security_markers_unverified and not ok_lock.reconciliation_required
    assert {res_dig, _D2} <= ok_pol.quarantined_digests
    # Clean zero-HWM cold restore with signed explicit owner attestation (security_markers_reverified=True) unlocks.
    sub_clean = pb.reconcile_subject_id(
        store_id=c_zero.store_id, trust_generation=c_zero.trust_generation, observed_manifests=(),
        security_markers_reverified=True, repo_policies=c_zero.repo_policies, o1_policy=c_zero.o1_policy)
    ok_z, ok_lz = pb.reconcile_policy_exports(
        c_zero, l_zero, observed_manifests=(), channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_msg(c_zero, ka.ApprovalAction.POLICY_CHANGE, sub_clean, nonce="rc-zok"),
        now=_NOW, security_markers_reverified=True)
    assert pb_app.stage_public_bundle_for_approval(
        [cand], policy=ok_z, lock=ok_lz, rights_matrix=mat, target_destination=_DEST, published_at=_TS)[0] is not None

    # 3. warm -> cold, cold -> warm latch preservation, and individual recovery of all 4 revocation marker kinds.
    warm_p, warm_l = pb.restore_policy_store(live_q, lock_lost, bkp_q)
    assert not warm_p.security_markers_unverified and not warm_l.security_markers_unverified
    w2c_p, w2c_l = pb.restore_policy_store(None, warm_l, bkp_q)
    c2w_p, c2w_l = pb.restore_policy_store(w2c_p, w2c_l, bkp_q)
    assert c2w_p.security_markers_unverified and c2w_l.security_markers_unverified and c2w_l.reconciliation_required
    extra_pid = pb.PublicSkillId("pub-extra", _D3)
    extra_sref = pb.SkillRef("sk-lost-ref", 0, 1, _D3)
    rec_cases: tuple[tuple[
        tuple[str, ...], tuple[str, ...], tuple[pb.SkillRef, ...], tuple[pb.PublicSkillId, ...],
    ], ...] = (
        ((_D3,), (), (), ()),
        ((), ("sk-lost-id",), (), ()),
        ((), (), (extra_sref,), ()),
        ((), (), (), (extra_pid,)),
    )
    for idx, (r_digs, s_ids, s_refs, p_ids) in enumerate(rec_cases):
        sub_r = pb.reconcile_subject_id(
            store_id=c2w_p.store_id, trust_generation=c2w_p.trust_generation, observed_manifests=(),
            restored_revoked_rights_digests=r_digs, restored_revoked_skill_ids=s_ids,
            restored_revoked_skill_refs=s_refs, additional_revoked_public_ids=p_ids,
            security_markers_reverified=True, repo_policies=c2w_p.repo_policies, o1_policy=c2w_p.o1_policy)
        rp, rl = pb.reconcile_policy_exports(
            c2w_p, c2w_l, observed_manifests=(), channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_msg(c2w_p, ka.ApprovalAction.POLICY_CHANGE, sub_r, nonce=f"rc-m{idx}"),
            now=_NOW, restored_revoked_rights_digests=r_digs, restored_revoked_skill_ids=s_ids,
            restored_revoked_skill_refs=s_refs, additional_revoked_public_ids=p_ids,
            security_markers_reverified=True)
        assert not rp.security_markers_unverified and not rl.reconciliation_required
        assert (not r_digs or _D3 in rp.revoked_rights_digests) and (not s_ids or "sk-lost-id" in rp.revoked_skill_ids)
        assert (not s_refs or extra_sref in rp.revoked_skill_refs) and (not p_ids or extra_pid in rp.revoked_public_ids)


def test_cd_r19_p1_2_reconcile_binds_known_records_rejects_unmapped_ambiguity_and_collision() -> None:
    """CD-R19-P1-2: known_records bound in subject, unmapped/ambiguous fail closed, export_id collision fails."""
    pol, cand1, mat, res_dig = _pb_setup(sid="sk-orig", pname="shared-guide")
    _, cand2, _, _ = _pb_setup(sid="sk-clone", pname="shared-guide")
    st = pb.stage_public_bundle([cand1], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    live_1: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pub = pb.publish_approved_bundle(
        st, export_id="exp-1", approval=_sign_pub(st, pol, nonce="p1"), current_candidates=[cand1],
        policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, lk: live_1.append((p, lk)),
        on_export_completed=lambda _p, _b: None, archive_check_fn=pb_app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (live_1[-1][0], mat, None, live_1[-1][1]))

    cold, clock = pb.restore_policy_store(None, pub.lock, pol)
    obs = [pub.archive.manifest]
    k_recs = pb_app.match_known_export_records(obs, [cand1])
    assert len(k_recs) == 1

    # 1. Ambiguous many-to-one known_candidates sharing PublicSkillId fail closed.
    with pytest.raises(BrainError) as e_amb:
        pb_app.match_known_export_records(obs, [cand1, cand2])
    assert e_amb.value.code is ErrorCode.INTEGRITY_FAILURE

    # 2. Unmapped unrevoked exported skill fails closed with INTEGRITY_FAILURE.
    sub_unmapped = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=obs,
        security_markers_reverified=True, repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    with pytest.raises(BrainError) as e_unmap:
        pb.reconcile_policy_exports(
            cold, clock, observed_manifests=obs, approval=_sign_msg(cold, ka.ApprovalAction.POLICY_CHANGE,
                                                                    sub_unmapped, nonce="n-un"),
            channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, security_markers_reverified=True)
    assert e_unmap.value.code is ErrorCode.INTEGRITY_FAILURE

    # 3. Signed subject for cand1 rejects substituting cand2 known_records without re-signing.
    sub_c1 = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=obs,
        known_records=k_recs, security_markers_reverified=True,
        repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    with pytest.raises(pb.PublicBundleError) as e_swap:
        pb_app.reconcile_public_bundle_history(
            cold, clock, observed_manifests=obs, approval=_sign_msg(cold, ka.ApprovalAction.POLICY_CHANGE,
                                                                    sub_c1, nonce="n-sw"),
            channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=[cand2], security_markers_reverified=True)
    assert e_swap.value.reject_code is pb.RejectCode.APPROVAL_SUBJECT_MISMATCH

    # 4. Retained intent whose export_id collides with 'reconciled-seq-1' fails instead of silently overwriting.
    colliding_rec = dataclasses.replace(pub.policy.export_intents["exp-1"], export_id="reconciled-seq-1",
                                        bundle_sequence=99)
    col_pol = dataclasses.replace(cold, export_intents={"reconciled-seq-1": colliding_rec})
    with pytest.raises(BrainError, match="collision"):
        pb.reconcile_policy_exports(
            col_pol, dataclasses.replace(clock, export_sequence_hwm=1), observed_manifests=obs,
            approval=_sign_msg(col_pol, ka.ApprovalAction.POLICY_CHANGE, sub_c1, nonce="n-col"),
            channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=k_recs, security_markers_reverified=True)

    # 5. Positive twin: signed cand1 mapping recovers exact source_skill_ref -> skill_id revocation finds public_id.
    rec_pol, _, _ = pb_app.reconcile_public_bundle_history(
        cold, clock, observed_manifests=obs, approval=_sign_msg(cold, ka.ApprovalAction.POLICY_CHANGE,
                                                                sub_c1, nonce="n-ok"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=[cand1], security_markers_reverified=True)
    rev_pol = pb.revoke_skill_ref(rec_pol, cand1.skill_ref, revoked_at=_TS)
    assert pb.compute_required_revocations(
        rev_pol, fallback_timestamp=_TS)[0].public_id == st.manifest.skills[0].public_id


def test_cd_r19_p1_3_publish_persistence_hook_and_unemitted_honesty() -> None:
    """CD-R19-P1-3: emit_fn requires on_intent_committed; emit_fn=None stays MAYBE_EXPORTED and unemitted."""
    pol, cand, mat, _ = _pb_setup()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    apr = _sign_pub(st, pol, nonce="np-1")

    # 1. emit_fn without on_intent_committed fails closed BEFORE verify/emit.
    emitted: list[pb.PublicBundleArchive] = []
    with pytest.raises(BrainError, match="on_intent_committed"):
        pb.publish_approved_bundle(st, export_id="e-nohook", approval=apr, current_candidates=[cand], policy=pol,
                                   lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
                                   emit_fn=emitted.append, dispatch_now_fn=lambda: _NOW)
    assert not emitted

    # 2. emit_fn=None leaves intent MAYBE_EXPORTED, distinguishing persisted vs unpersisted intent hooks.
    out_sim, dto_sim = pb_app.publish_public_bundle_checked(
        st, export_id="e-sim", approval=apr, current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS)
    assert out_sim is not None and out_sim.completed is False and dto_sim.outcome == "intent_unpersisted_unemitted"
    assert out_sim.policy.export_intents["e-sim"].status is pb.ExportIntentStatus.MAYBE_EXPORTED
    out_pers, dto_pers = pb_app.publish_public_bundle_checked(
        st, export_id="e-pers", approval=_sign_pub(st, pol, nonce="np-pers"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        on_intent_committed=lambda _p, _l: None)
    assert out_pers is not None and out_pers.completed is False and dto_pers.outcome == "intent_committed_unemitted"

    # 3. Clean durable flow calls on_intent_committed -> emit_fn -> on_export_completed -> status=EXPORTED.
    events, live_ok = [], [(pol, pb.LockHwmState())]
    out_ok, dto_ok = pb_app.publish_public_bundle_checked(
        st, export_id="e-ok", approval=_sign_pub(st, pol, nonce="np-2"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: events.append("emit") or True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, lk: (live_ok.__setitem__(0, (p, lk)), events.append(
            f"commit:{p.export_intents['e-ok'].status.value}")) and None,
        on_export_completed=lambda p, _b: events.append(f"done:{p.export_intents['e-ok'].status.value}"),
        pre_emit_state_fn=lambda: (live_ok[0][0], mat, None, live_ok[0][1]))
    assert out_ok is not None and out_ok.completed and dto_ok.outcome == "published"
    assert events == ["commit:maybe_exported", "emit", "done:exported"]


def test_cd_r19_p1_4_scoped_recovery_grant_and_bypass_closure() -> None:
    """CD-R19-P1-4: reject unverified grant_trust_generation / missing dynamic grant; bind scoped RecoveryGrant."""
    snap = pg.TargetSnapshotEntry("/repo", "CLAUDE.md", True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    spec = pg.TargetSpec("/repo", "CLAUDE.md", ManagedFormat.MARKDOWN, "s1", _D3,
                         True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    ev = tuple(
        pg.EvidenceItem(f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
                        pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
                        check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True)
        for i in (1, 2)
    )
    pol_s = pg.PolicySnapshot("st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                              connected_harnesses=(pg.ConnectedHarnessState("claude-code", "1.0", _D1,
                                                                            ka.Layer2State.VERIFIED),))
    w_s = pg.WorldSnapshot(policy=pol_s, targets=(snap,))
    req_s = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                               pg.ProposalScope.CHECKOUT, "guidance", evidence=ev, targets=(spec,))
    _, rec_s, _ = pg.evaluate_proposal_generation(req_s, w_s, now=_NOW)
    assert rec_s is not None
    app_s, _ = pg.approve_proposal(rec_s, w_s, approval=rec_s.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_s is not None

    # Static bare grant_trust_generation bypass is rejected.
    assert pg.apply_proposal(app_s, w_s, grant_trust_generation=2)[1].error_reason == "apply_approval_or_grant_required"
    g_ok = pg.issue_recovery_grant(
        app_s, w_s, journal_id="j-s1",
        apply_approval=pg.build_apply_challenge(app_s, nonce="apply-js1", now=_NOW),
        channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    for bad_g, exp_reason in (
        (dataclasses.replace(g_ok, proposal_id="other-prop"), "recovery_grant_scope_mismatch"),
        (dataclasses.replace(g_ok, subject_id="other-sub"), "recovery_grant_scope_mismatch"),
        (dataclasses.replace(g_ok, action=ka.ApprovalAction.ROLLBACK), "recovery_grant_scope_mismatch"),
        (dataclasses.replace(g_ok, recovery_scope=ka.RecoveryScope.NONE), "recovery_grant_scope_mismatch"),
        (dataclasses.replace(g_ok, active=False), "recovery_grant_inactive_or_stale"),
        (dataclasses.replace(g_ok, trust_generation=1), "recovery_grant_inactive_or_stale"),
    ):
        assert pg.apply_proposal(app_s, w_s, recovery_grant=bad_g)[1].error_reason == exp_reason
    assert pg.apply_proposal(app_s, w_s, recovery_grant=g_ok)[1].error_reason == "recovery_grant_inactive_or_stale"
    w_s_reg = dataclasses.replace(w_s, policy=dataclasses.replace(pol_s, active_recovery_grants=(g_ok,)))
    assert pg.apply_proposal(app_s, w_s_reg, recovery_grant=g_ok)[1].accepted

    # Dynamic c6 without approval OR grant fails closed; scoped grant succeeds.
    sk_res = (kern.ResourceDigest("scripts/run.py", _D1),)
    sk = pg.SkillRevisionSpec("sk-d", 0, 1, _D1, has_executable=True, resource_digests=sk_res,
                              target_scope=pg.ProposalScope.PROJECT)
    w_d = pg.WorldSnapshot(policy=pol_s, skill_resource_digests=sk_res)
    req_d = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY, pg.ComponentId.C6,
                               pg.ProposalScope.PROJECT, "act", evidence=ev, skill=sk)
    _, rec_d, _ = pg.evaluate_proposal_generation(req_d, w_d, now=_NOW)
    assert rec_d is not None
    app_d, _ = pg.approve_proposal(rec_d, w_d, approval=rec_d.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_d is not None
    assert pg.apply_proposal(app_d, w_d)[1].error_reason == "apply_approval_or_grant_required"
    gd_ok = pg.issue_recovery_grant(
        app_d, w_d, journal_id="j-d1", apply_approval=pg.build_apply_challenge(app_d, nonce="apply-jd1", now=_NOW),
        channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    assert pg.apply_proposal(app_d, w_d, recovery_grant=gd_ok)[1].error_reason == "recovery_grant_inactive_or_stale"
    w_d_reg = dataclasses.replace(w_d, policy=dataclasses.replace(pol_s, active_recovery_grants=(gd_ok,)))
    assert pg.apply_proposal(app_d, w_d_reg, recovery_grant=dataclasses.replace(
        gd_ok, recovery_scope=ka.RecoveryScope.CONTINUE))[1].error_reason == "recovery_grant_scope_mismatch"
    assert pg.apply_proposal(app_d, w_d_reg, recovery_grant=gd_ok)[1].skill_head_updated


def test_cd_r19_p2_readiness_bundle_privacy_dto_redaction_and_direct_vs_derived_isolation() -> None:
    """CD-R19-P2-1/2/4: cross-skill leak readiness, blocked dest redaction, direct vs derived revocation."""
    pol_a, ca, ma, _ = _pb_setup(b"# Skill A\nSafe.\n", sid="sk-secret-a", pname="skill-a")
    _, cb, mb, _ = _pb_setup(b"# Skill B\nRefers to sk-secret-a internally.\n", sid="sk-b", pname="skill-b")
    mat = {**ma, **mb}
    for pair in ([ca, cb], [cb, ca]):
        rdy = pb_app.inspect_public_bundle_readiness(
            pair, policy=pol_a, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=_DEST, published_at=_TS)
        assert not rdy.ready_for_staging and ("__bundle__", "internal_ref_leak") in rdy.blocked_skills

    # HWM skew aligns readiness, staging, and direct commit_export_intent.
    skew_lock = pb.LockHwmState(security_epoch_hwm=2)
    rdy_hwm = pb_app.inspect_public_bundle_readiness(
        [ca], policy=pol_a, lock=skew_lock, rights_matrix=ma, target_destination=_DEST, published_at=_TS)
    assert rdy_hwm.reconciliation_required and not rdy_hwm.ready_for_staging
    st_clean = pb.stage_public_bundle([ca], policy=pol_a, lock=pb.LockHwmState(), rights_matrix=ma,
                                      target_destination=_DEST, published_at=_TS)
    with pytest.raises(pb.PublicBundleError, match="reconciliation_required|approval_invalid"):
        pb.commit_export_intent(pol_a, skew_lock, export_id="e-skew", manifest=st_clean.manifest,
                                skills=st_clean.skill_records, nonce="n-skew")

    # CD-R19-P2-2: rejected DTO omits blocked secret destination; reconcile DTO runs real privacy scan.
    _, rej_dto = pb_app.stage_public_bundle_for_approval(
        [ca], policy=pol_a, lock=pb.LockHwmState(), rights_matrix=ma,
        target_destination="github.com/org/ghp_1234567890abcdef1234", published_at=_TS)
    assert rej_dto.outcome == "rejected" and rej_dto.destination is None
    bad_man = pb.PublicBundleManifest(
        1, _TS, "github.com/org/token-holder", "Apache-2.0",
        (dataclasses.replace(st_clean.manifest.skills[0], summary="Contains sk-1234567890abcdef1234 leak"),), ())
    rec_pol = dataclasses.replace(pol_a, reconciliation_required=True)
    l_rec = pb.LockHwmState(reconciliation_required=True, export_sequence_hwm=1)
    k_r = (dataclasses.replace(st_clean.skill_records[0], public_id=bad_man.skills[0].public_id),)
    sub_b = pb.reconcile_subject_id(
        store_id=pol_a.store_id, trust_generation=pol_a.trust_generation, observed_manifests=[bad_man],
        known_records=k_r, repo_policies=rec_pol.repo_policies, o1_policy=rec_pol.o1_policy)
    _, _, rec_dto_dirty = pb_app.reconcile_public_bundle_history(
        rec_pol, l_rec, observed_manifests=[bad_man],
        approval=_sign_msg(rec_pol, ka.ApprovalAction.POLICY_CHANGE, sub_b, nonce="n-dirty"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=[pb.SkillCandidate(
            ca.skill_ref, ca.public_name, "Contains sk-1234567890abcdef1234 leak",
            ca.owner_id, ca.scope, ca.lifecycle_state, ca.resources, ca.lineage)])
    assert rec_dto_dirty.leak_scan_passed is False and rec_dto_dirty.destination is None
    assert rec_dto_dirty.public_skill_ids == ()

    # CD-R19-P2-4: Isolate derived SkillRef/skill_id revocation (empty revoked_public_ids) vs direct revoked_public_ids.
    pol_d, ca_d, m_d, _ = _pb_setup(sid="sk-orig-d", pname="dup-pub")
    _, cb_d, _, _ = _pb_setup(sid="sk-twin-d", pname="dup-pub")
    st_a = pb.stage_public_bundle([ca_d], policy=pol_d, lock=pb.LockHwmState(), rights_matrix=m_d,
                                  target_destination=_DEST, published_at=_TS)
    live_a: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pub_a = pb.publish_approved_bundle(
        st_a, export_id="exp-der-1", approval=_sign_pub(st_a, pol_d, nonce="pder"), current_candidates=[ca_d],
        policy=pol_d, lock=pb.LockHwmState(), rights_matrix=m_d, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, lk: live_a.append((p, lk)),
        on_export_completed=lambda _p, _b: None, archive_check_fn=pb_app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (live_a[-1][0], m_d, None, live_a[-1][1]))
    st_b = pb.stage_public_bundle([cb_d], policy=pub_a.policy, lock=pub_a.lock, rights_matrix=m_d,
                                  target_destination=_DEST, published_at=_TS)
    derived_pol = pb.revoke_skill_id(pub_a.policy, "sk-orig-d", revoked_at=_TS)
    assert not derived_pol.revoked_public_ids
    with pytest.raises(pb.PublicBundleError) as e_stg:
        pb.stage_public_bundle([cb_d], policy=derived_pol, lock=pub_a.lock, rights_matrix=m_d,
                               target_destination=_DEST, published_at=_TS)
    assert e_stg.value.reject_code is pb.RejectCode.SKILL_REVOKED
    with pytest.raises(pb.PublicBundleError) as e_der:
        pb.verify_pre_publish(st_b, approval=_sign_pub(st_b, pub_a.policy, nonce="nder"),
                              current_candidates=[cb_d], policy=derived_pol, lock=pub_a.lock,
                              rights_matrix=m_d, now=_NOW)
    assert e_der.value.reject_code is pb.RejectCode.SKILL_REVOKED
    direct_pol = pb.revoke_public_id(pol_a, st_clean.manifest.skills[0].public_id, revoked_at=_TS)
    assert not direct_pol.revoked_skill_refs and not direct_pol.revoked_skill_ids
    with pytest.raises(pb.PublicBundleError) as e_dir:
        pb.verify_pre_publish(st_clean, approval=_sign_pub(st_clean, pol_a, nonce="nd2"),
                              current_candidates=[ca], policy=direct_pol, lock=pb.LockHwmState(),
                              rights_matrix=ma, now=_NOW)
    assert e_dir.value.reject_code is pb.RejectCode.SKILL_REVOKED
