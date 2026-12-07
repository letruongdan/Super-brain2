"""Regression tests (positive + negative twins) closing all Round-22 Stream C, Stream D & C<->D findings."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from superbrain.application import sp6_proposals as pg_app
from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import canonical as cjson
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy, RepoFlags
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen.generator import _generate_c6_skill

_REPO_ROOT = Path(__file__).resolve().parents[2]
_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_TS = "2026-12-06T12:00:00.000000Z"
_DEST = "github.com/ensemble-agents/public-skills"
_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64


def _pb_ctx(
    raw: bytes = b"# Clean Skill\nNo secrets.\n", *, sid: str = "sk-pub", pname: str = "demo-skill",
) -> tuple[pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], str]:
    dig = cjson.digest_bytes(raw)
    ri = pb.SkillResourceInput("SKILL.md", raw, dig, False)
    sref = pb.SkillRef(sid, 0, 1, pb.compute_skill_source_digest((ri,)))
    lin = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, dig)),))
    cand = pb.SkillCandidate(sref, pname, "Clean summary.", "dan", pb.SkillScope.OWNER,
                             pb.SkillLifecycleState.ACTIVE, (ri,), lin)
    ent = pb.ResourceDistributionEntry(dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED,
                                       "Apache-2.0", True, True, "Public Maintainer", None)
    pol = pb.PolicyBundleState(
        "store-1", "dan", 1, pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    return pol, cand, {dig: ent}, dig


def _sign_pub(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
        st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH, pol.risk_policy_version,
        ka.RecoveryScope.NONE, nonce, _NOW + timedelta(minutes=10))
    return pb.SkillPublishApproval(
        f"apr-{nonce}", pol.owner_id, ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        msg, st.manifest.target_destination, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records))


def _sign_pol(pol: pb.PolicyBundleState, sub: str, *, nonce: str) -> ka.ApprovalMessage:
    return ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
        sub, 1, (), (), ka.RiskLevel.HIGH, pol.risk_policy_version,
        ka.RecoveryScope.NONE, nonce, _NOW + timedelta(minutes=10))


def test_r22_c_p1_skew_reverify_o1_restore_idempotent_revocations_and_subject_bind() -> None:
    """C-P1-1 / C-P1-2: epoch skew with latches False forces reverify & binds repo+O1; warm O1 & idempotent revs."""
    pol, cand, mat, dig = _pb_ctx()
    # 1. Manual skew policy (security_markers_unverified=False on BOTH) still requires reverify + binds O1/repos.
    skew_pol = dataclasses.replace(
        pol, reconciliation_required=True, security_epoch=0, security_markers_unverified=False)
    skew_clk = pb.LockHwmState(reconciliation_required=True, security_epoch_hwm=2, security_markers_unverified=False)
    sub_skew = pb.reconcile_subject_id(
        store_id=skew_pol.store_id, trust_generation=skew_pol.trust_generation, observed_manifests=[],
        restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-old",),
        security_markers_reverified=True, repo_policies=skew_pol.repo_policies, o1_policy=skew_pol.o1_policy)
    with pytest.raises(BrainError, match="cold restore requires signed security_markers_reverified"):
        sub_nomk = pb.reconcile_subject_id(
            store_id=skew_pol.store_id, trust_generation=skew_pol.trust_generation, observed_manifests=[],
            repo_policies=skew_pol.repo_policies, o1_policy=skew_pol.o1_policy)
        pb.reconcile_policy_exports(skew_pol, skew_clk, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
                                    approval=_sign_pol(skew_pol, sub_nomk, nonce="sk-no"), now=_NOW)
    with pytest.raises(pb.PublicBundleError) as exc_repo:
        alt_repos = {"repo-1": pb.RepoExportPolicy("repo-1", "dan", False, False)}
        sub_alt = pb.reconcile_subject_id(
            store_id=skew_pol.store_id, trust_generation=skew_pol.trust_generation, observed_manifests=[],
            restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-old",),
            security_markers_reverified=True, repo_policies=alt_repos, o1_policy=skew_pol.o1_policy)
        pb.reconcile_policy_exports(
            skew_pol, skew_clk, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_pol(skew_pol, sub_alt, nonce="sk-rep"), now=_NOW,
            restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-old",),
            security_markers_reverified=True)
    assert exc_repo.value.reject_code is pb.RejectCode.APPROVAL_SUBJECT_MISMATCH
    rec_p, rec_l = pb.reconcile_policy_exports(
        skew_pol, skew_clk, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_pol(skew_pol, sub_skew, nonce="sk-ok"), now=_NOW,
        restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-old",), security_markers_reverified=True)
    assert not rec_p.reconciliation_required and rec_l.security_epoch_hwm == 2 and rec_p.security_epoch == 2

    # 2. Warm restore O1 divergence (UNRESOLVED or differing SPDX) preserves UNRESOLVED & latches reconciliation.
    live_unres = dataclasses.replace(pol, o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.UNRESOLVED, None))
    rest_u, rlock_u = pb.restore_policy_store(live_unres, pb.LockHwmState(), pol)
    assert rest_u.reconciliation_required and rlock_u.reconciliation_required
    assert rest_u.o1_policy == pb.O1LicensePolicy(pb.O1DecisionStatus.UNRESOLVED, None)
    assert pb_app.stage_public_bundle_for_approval(
        [cand], policy=dataclasses.replace(rest_u, reconciliation_required=False),
        lock=dataclasses.replace(rlock_u, reconciliation_required=False), rights_matrix=mat,
        target_destination=_DEST, published_at=_TS)[1].reject_code == pb.RejectCode.O1_LICENSE_UNRESOLVED.value
    live_mit = dataclasses.replace(pol, o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "MIT"))
    rest_spdx, _ = pb.restore_policy_store(live_mit, pb.LockHwmState(), pol)
    assert rest_spdx.reconciliation_required and rest_spdx.o1_policy.decision_status is pb.O1DecisionStatus.UNRESOLVED

    # 3. Idempotent quarantine & revocations do NOT inflate security_epoch.
    q1 = pb.quarantine_digest(pol, dig)
    assert pb.quarantine_digest(q1, dig) == q1 and q1.security_epoch == 1
    rs1 = pb.revoke_skill_id(q1, "sk-1", revoked_at=_TS)
    assert pb.revoke_skill_id(rs1, "sk-1", revoked_at=_TS) == rs1
    rr1 = pb.revoke_skill_ref(rs1, cand.skill_ref, revoked_at=_TS)
    assert pb.revoke_skill_ref(rr1, cand.skill_ref, revoked_at=_TS) == rr1
    rd1 = pb.revoke_distribution_rights(rr1, dig, revoked_at=_TS)
    assert pb.revoke_distribution_rights(rd1, dig, revoked_at=_TS) == rd1
    pid = pb.PublicSkillId("pub-x", _D1)
    rp1 = pb.revoke_public_id(rd1, pid, revoked_at=_TS)
    assert pb.revoke_public_id(rp1, pid, revoked_at=_TS) == rp1 and rp1.security_epoch == 5


def test_r22_c_p1_closure_unemitted_withdrawn_crash_unpersisted_and_privacy_gates() -> None:
    """C-P1-3..6: closure check, UNEMITTED_WITHDRAWN lifecycle, emit crash/unpersisted, archive_check_fn, privacy."""
    pol, cand, mat, _ = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    # 1. commit_export_intent and retained reconcile reject empty/mismatched skills closure.
    with pytest.raises(BrainError, match="skills closure mismatch"):
        pb.commit_export_intent(
            pol, pb.LockHwmState(), export_id="e-bad", manifest=st.manifest, skills=(), nonce="n-cl")
    bad_rec = pb.ExportIntentRecord("e-ret", 1, _DEST, st.manifest_digest, pb.ExportIntentStatus.EXPORTED,
                                    st.skill_records, (), _TS, _TS)
    object.__setattr__(bad_rec, "skills", ())
    with pytest.raises(BrainError, match="skills closure mismatch"):
        dataclasses.replace(pol, export_intents={"e-ret": bad_rec}, next_bundle_sequence=2,
                            reconciliation_required=True)
    ret_rec = pb.ExportIntentRecord("e-ret", 1, _DEST, st.manifest_digest, pb.ExportIntentStatus.EXPORTED,
                                    st.skill_records, (), _TS, _TS)
    bad_pol = dataclasses.replace(pol, export_intents={"e-ret": ret_rec}, next_bundle_sequence=2,
                                  reconciliation_required=True)
    object.__setattr__(ret_rec, "skills", ())
    sub_ret = pb.reconcile_subject_id(
        store_id=pol.store_id, trust_generation=pol.trust_generation, observed_manifests=[st.manifest],
        known_records=st.skill_records, repo_policies=bad_pol.repo_policies, o1_policy=bad_pol.o1_policy)
    with pytest.raises(BrainError, match="skills closure mismatch"):
        pb.reconcile_policy_exports(bad_pol, pb.LockHwmState(export_sequence_hwm=1, reconciliation_required=True),
                                    observed_manifests=[st.manifest], approval=_sign_pol(bad_pol, sub_ret, nonce="rc"),
                                    channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=st.skill_records)

    # 2. UNEMITTED_WITHDRAWN constructor bounds, complete rejection, and late observed-manifest upgrade.
    with pytest.raises(BrainError):
        pb.ExportIntentRecord("u-bad", 1, _DEST, _D1, pb.ExportIntentStatus.UNEMITTED_WITHDRAWN, (), (), _TS, _TS)
    cold, clk = pb.restore_policy_store(None, pb.LockHwmState(export_sequence_hwm=1), pol)
    sub_u = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=[],
        unemitted_sequences=(1,), security_markers_reverified=True,
        repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    p_un, l_un = pb.reconcile_policy_exports(
        cold, clk, observed_manifests=[], approval=_sign_pol(cold, sub_u, nonce="n-un"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, unemitted_sequences=(1,), security_markers_reverified=True)
    rec_un = p_un.export_intents["reconciled-unemitted-seq-1"]
    assert rec_un.status is pb.ExportIntentStatus.UNEMITTED_WITHDRAWN
    with pytest.raises(BrainError) as exc_cmp:
        pb.record_export_completed(p_un, export_id=rec_un.export_id, completed_at=_TS)
    assert exc_cmp.value.code is ErrorCode.REVISION_CONFLICT
    sub_late = pb.reconcile_subject_id(
        store_id=p_un.store_id, trust_generation=p_un.trust_generation, observed_manifests=[st.manifest],
        known_records=st.skill_records, repo_policies=p_un.repo_policies, o1_policy=p_un.o1_policy)
    p_upg, _ = pb.reconcile_policy_exports(
        p_un, l_un, observed_manifests=[st.manifest], approval=_sign_pol(p_un, sub_late, nonce="n-late"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=st.skill_records)
    assert p_upg.export_intents["reconciled-seq-1"].status is pb.ExportIntentStatus.EXPORTED
    assert "reconciled-unemitted-seq-1" not in p_upg.export_intents

    # 3. Direct domain publish_approved_bundle requires archive_check_fn before emit & returns completed=False unhooked.
    emitted: list[pb.PublicBundleArchive] = []
    ls_unp = [(pol, pb.LockHwmState())]
    with pytest.raises(BrainError, match="archive_check_fn"):
        pb.publish_approved_bundle(st, export_id="e-nochk", approval=_sign_pub(st, pol, nonce="nc1"),
                                   current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                   now=_NOW, completed_at=_TS, emit_fn=lambda a: emitted.append(a) or True,
                                   dispatch_now_fn=lambda: _NOW,
                                   on_intent_committed=lambda _p, _l: None,
                                   pre_emit_state_fn=lambda: (pol, mat, None, pb.LockHwmState()))
    assert not emitted
    unp = pb.publish_approved_bundle(st, export_id="e-unp", approval=_sign_pub(st, pol, nonce="nc2"),
                                     current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                     now=_NOW, completed_at=_TS, emit_fn=lambda a: emitted.append(a) or True,
                                     dispatch_now_fn=lambda: _NOW,
                                     on_intent_committed=lambda _p, _l: ls_unp.__setitem__(0, (_p, _l)),
                                     archive_check_fn=pb_app.assert_archive_privacy_clean,
                                     pre_emit_state_fn=lambda: (ls_unp[0][0], mat, None, ls_unp[0][1]))
    assert not unp.completed and unp.policy.export_intents["e-unp"].status is pb.ExportIntentStatus.MAYBE_EXPORTED

    # 4. Facade: on_export_completed=None -> maybe_exported_unpersisted; emit raising BrainError -> crash.
    ls_fup = [(pol, pb.LockHwmState())]
    _, dto_up = pb_app.publish_public_bundle_checked(
        st, export_id="e-fup", approval=_sign_pub(st, pol, nonce="nf1"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda _p, _l: ls_fup.__setitem__(0, (_p, _l)),
        pre_emit_state_fn=lambda: (ls_fup[0][0], mat, None, ls_fup[0][1]))
    assert dto_up.outcome == "maybe_exported_unpersisted" and dto_up.export_id == "e-fup"
    for exc_to_raise, exp_rej, exp_err in (
        (BrainError(ErrorCode.IO_ERROR, "network drop"), None, "io_error"),
        (pb.reject(pb.RejectCode.APPROVAL_INVALID), "approval_invalid", "invalid_input"),
    ):
        def _boom(_a: pb.PublicBundleArchive, err: Exception = exc_to_raise) -> None:
            raise err
        ls_b = [(pol, pb.LockHwmState())]
        out_c, dto_c = pb_app.publish_public_bundle_checked(
            st, export_id="e-boom", approval=_sign_pub(st, pol, nonce="nf-b"), current_candidates=[cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
            emit_fn=_boom, dispatch_now_fn=lambda: _NOW,
            on_intent_committed=lambda _p, _l, _ls=ls_b: _ls.__setitem__(0, (_p, _l)),
            on_export_completed=lambda _p, _b: None,
            pre_emit_state_fn=lambda _ls=ls_b: (_ls[0][0], mat, None, _ls[0][1]))
        assert out_c is not None and not out_c.completed and dto_c.outcome == "maybe_exported_after_crash"
        assert dto_c.export_id == "e-boom" and dto_c.reject_code == exp_rej and dto_c.error_code == exp_err

    # 5. Pre-existing policy revocation violating blocked_path_patterns clears reconcile DTO; readiness/ledger mask.
    pol_dirty_rev = pb.revoke_public_id(
        dataclasses.replace(pol, reconciliation_required=True), pb.PublicSkillId("pub-secret-env", _D2), revoked_at=_TS)
    fp = FilterPolicy(blocked_path_patterns=("*secret*",))
    sub_r0 = pb.reconcile_subject_id(
        store_id=pol.store_id, trust_generation=pol.trust_generation, observed_manifests=[],
        repo_policies=pol_dirty_rev.repo_policies, o1_policy=pol_dirty_rev.o1_policy)
    _, _, dto_dirty = pb_app.reconcile_public_bundle_history(
        pol_dirty_rev, pb.LockHwmState(reconciliation_required=True), observed_manifests=[],
        approval=_sign_pol(pol_dirty_rev, sub_r0, nonce="nr0"), channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW,
        filter_policy=fp)
    assert dto_dirty.leak_scan_passed is False and dto_dirty.revoked_public_ids == ()
    _, _, dto_clean = pb_app.reconcile_public_bundle_history(
        pol_dirty_rev, pb.LockHwmState(reconciliation_required=True), observed_manifests=[],
        approval=_sign_pol(pol_dirty_rev, sub_r0, nonce="nr1"), channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW)
    assert dto_clean.leak_scan_passed is True and f"pub-secret-env@{_D2}" in dto_clean.revoked_public_ids
    _, tok_cand, tok_mat, _ = _pb_ctx(sid="tok-in-name-99", pname="pub-tok-in-name-99")
    rdy_tok = pb_app.inspect_public_bundle_readiness(
        [tok_cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=tok_mat,
        target_destination=_DEST, published_at=_TS)
    assert not rdy_tok.ready_for_staging and "tok-in-name-99" not in rdy_tok.to_json()
    pol_exp_leak, _ = pb.commit_export_intent(pol, pb.LockHwmState(), export_id="exp-sk-1234567890abcdef1234",
                                              manifest=st.manifest, skills=st.skill_records, nonce="nlk")
    assert "sk-1234567890abcdef1234" not in pb_app.query_revocation_ledger(pol_exp_leak, pb.LockHwmState()).to_json()


def test_r22_d_phase3_grants_uniqueness_limits_and_c_to_d_boundary() -> None:
    """D-P1/P2 + C<->D: Phase-3 apply-rcpt grant issuance, unique journal_id, 1024 closures & publish isolation."""
    ev = tuple(
        pg.EvidenceItem(f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
                        pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
                        check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True)
        for i in (1, 2))
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    snap = pg.TargetSnapshotEntry("/repo", "CLAUDE.md", True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    spec = pg.TargetSpec("/repo", "CLAUDE.md", ManagedFormat.MARKDOWN, "s1", _D3,
                         True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    w_s = pg.WorldSnapshot(policy=pol, targets=(snap,))
    req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                             pg.ProposalScope.CHECKOUT, "guidance", evidence=ev, targets=(spec,))
    _, rec, _ = pg.evaluate_proposal_generation(req, w_s, now=_NOW)
    assert rec is not None
    app_r, _ = pg.approve_proposal(rec, w_s, approval=rec.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_r is not None
    apply_ok = pg.build_apply_challenge(app_r, nonce="ap-1", now=_NOW)
    # 1. Wrong action / expired / replayed / drift fail issue_recovery_grant.
    with pytest.raises(BrainError, match="apply_approval_mismatch"):
        pg.issue_recovery_grant(app_r, w_s, journal_id="j-bad", apply_approval=app_r.challenge_preview,
                                channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    with pytest.raises(BrainError, match="approval_expired"):
        pg.issue_recovery_grant(app_r, w_s, journal_id="j-exp", apply_approval=apply_ok,
                                channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1",
                                now=_NOW + timedelta(minutes=20), consumed_nonces=set())
    used: set[str] = {"ap-1"}
    with pytest.raises(BrainError, match="approval_nonce_replayed"):
        pg.issue_recovery_grant(app_r, w_s, journal_id="j-rep", apply_approval=apply_ok,
                                channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=used)
    w_drift = dataclasses.replace(w_s, policy=dataclasses.replace(pol, trust_generation=99))
    drift_nonces: set[str] = set()
    with pytest.raises(BrainError, match="policy_drift:trust_generation"):
        pg.issue_recovery_grant(app_r, w_drift, journal_id="j-drift", apply_approval=apply_ok,
                                channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW,
                                consumed_nonces=drift_nonces)
    assert not drift_nonces
    grant = pg.issue_recovery_grant(app_r, w_s, journal_id="j-ok", apply_approval=apply_ok,
                                    channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    assert grant.approval_receipt_id.startswith("apply-rcpt-")
    # 2. PolicySnapshot forbids duplicate journal_id & ended grants; RecoveryGrant rejects apr-rcpt- in _drift.py.
    for dup in ((grant, dataclasses.replace(grant, active=False)), (dataclasses.replace(grant, active=False), grant)):
        with pytest.raises(BrainError):
            dataclasses.replace(pol, active_recovery_grants=dup)
    w_reg = dataclasses.replace(w_s, policy=dataclasses.replace(pol, active_recovery_grants=(grant,)))
    assert pg.apply_proposal(app_r, w_reg, recovery_grant=grant)[1].accepted  # succeeds after approval/offline
    for bad_rcpt in (app_r.approval_receipt_id or "apr-rcpt-0", "apr-rcpt-other-proposal"):
        bad_p2 = dataclasses.replace(grant, approval_receipt_id=bad_rcpt)
        w_bp2 = dataclasses.replace(w_s, policy=dataclasses.replace(pol, active_recovery_grants=(bad_p2,)))
        assert pg.apply_proposal(app_r, w_bp2, recovery_grant=bad_p2)[1].error_reason == "recovery_grant_scope_mismatch"
    g_off = dataclasses.replace(grant, active=False)
    assert pg.apply_proposal(
        app_r, dataclasses.replace(w_s, policy=dataclasses.replace(pol, active_recovery_grants=(g_off,))),
        recovery_grant=g_off)[1].error_reason == "recovery_grant_inactive_or_stale"
    assert pg.apply_proposal(app_r, w_s, recovery_grant=grant)[1].error_reason == "recovery_grant_inactive_or_stale"
    pol_dup = dataclasses.replace(pol, active_recovery_grants=(grant,))
    object.__setattr__(pol_dup, "active_recovery_grants", (grant, g_off))
    assert pg.apply_proposal(
        app_r, dataclasses.replace(w_s, policy=pol_dup),
        recovery_grant=grant)[1].error_reason == "recovery_grant_inactive_or_stale"

    # 3. Closure <= 1024 limits (static 1023 OK / 1024 fail; C6 1023 OK / 1024 fail; grant 1024 OK / 1025 fail).
    specs_1023 = tuple(dataclasses.replace(spec, rel_path=f"d/f{i}.md", slice_id=f"s{i}") for i in range(1023))
    snaps_1023 = tuple(dataclasses.replace(snap, normalized_rel_path=f"d/f{i}.md") for i in range(1023))
    _, rec_1023, ph_1023 = pg.evaluate_proposal_generation(
        dataclasses.replace(req, targets=specs_1023), pg.WorldSnapshot(policy=pol, targets=snaps_1023), now=_NOW)
    assert rec_1023 is not None and ph_1023.accepted and len(rec_1023.resource_digests) == 1024
    specs_1024 = tuple(dataclasses.replace(spec, rel_path=f"d/g{i}.md", slice_id=f"s{i}") for i in range(1024))
    snaps_1024 = tuple(dataclasses.replace(snap, normalized_rel_path=f"d/g{i}.md") for i in range(1024))
    _, rec_1024, ph_1024 = pg.evaluate_proposal_generation(
        dataclasses.replace(req, targets=specs_1024), pg.WorldSnapshot(policy=pol, targets=snaps_1024), now=_NOW)
    assert rec_1024 is None and ph_1024.error_reason == "resource_limit_exceeded"

    rd_1023 = tuple(kern.ResourceDigest(f"f:{i}", _D1) for i in range(1023))
    rd_1024 = tuple(kern.ResourceDigest(f"f:{i}", _D1) for i in range(1024))
    sk_1023 = pg.SkillRevisionSpec("sk-l", 0, 1, _D1, project_content_clean=True, resource_digests=rd_1023,
                                   target_scope=pg.ProposalScope.OWNER)
    req_c6 = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.SKILL_PROMOTE_TO_OWNER, pg.ComponentId.C6,
                                pg.ProposalScope.OWNER, "lim", evidence=ev, skill=sk_1023)
    _, rc6_ok, _ = pg.evaluate_proposal_generation(req_c6, pg.WorldSnapshot(policy=pol, skill_resource_digests=rd_1023))
    assert rc6_ok is not None and len(rc6_ok.resource_digests) == 1024
    sk_1024 = dataclasses.replace(sk_1023, resource_digests=rd_1024)
    _, rc6_no, ph_c6_no = pg.evaluate_proposal_generation(
        dataclasses.replace(req_c6, skill=sk_1024), pg.WorldSnapshot(policy=pol, skill_resource_digests=rd_1024))
    assert rc6_no is None and ph_c6_no.error_reason == "resource_limit_exceeded"
    _, rc6_w, ph_c6_w = pg.evaluate_proposal_generation(
        req_c6, pg.WorldSnapshot(policy=pol, skill_resource_digests=rd_1024))
    assert rc6_w is None and ph_c6_w.error_reason == "resource_limit_exceeded"
    _, rc6_d, ph_c6_d = _generate_c6_skill(
        dataclasses.replace(req_c6, skill=sk_1024), pg.WorldSnapshot(policy=pol, skill_resource_digests=rd_1024),
        False, (), "p-c6-lim", "n-c6-lim", _NOW)
    assert rc6_d is None and ph_c6_d.error_reason == "resource_limit_exceeded"
    with pytest.raises(BrainError, match="limit exceeded"):
        dataclasses.replace(grant, resource_digests=(*rd_1024, kern.ResourceDigest("extra", _D2)))

    # 4. C <-> D boundary: C6 updates store:skill_public_publish_candidate (no egress); Stream C rejects C6 approval.
    mat_row = next(
        r for r in pg_app.build_eligibility_matrix_report().matrix if r.row_id == "c6-dynamic-publish-public")
    assert mat_row.approval_action == "skill_publish" and "no direct public egress" in mat_row.q25_constraint
    mat_fx = json.loads(
        (_REPO_ROOT / "tests" / "fixtures" / "sp6" / "proposal_gen" / "eligibility_matrix.json").read_text("utf-8"))
    fx_row = next(r for r in mat_fx["matrix_rows"] if r["row_id"] == "c6-dynamic-publish-public")
    assert fx_row["affected_resources"] == ["store:skill_public_publish_candidate"]
    sk_pub = pg.SkillRevisionSpec("sk-pub", 0, 1, _D1, project_content_clean=True, target_scope=pg.ProposalScope.PUBLIC)
    w_pub = pg.WorldSnapshot(policy=pol, skill_resource_digests=(kern.ResourceDigest("skill:sk-pub", _D1),))
    req_pub = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ComponentId.C6,
                                 pg.ProposalScope.PUBLIC, "publish", evidence=ev, skill=sk_pub)
    _, rec_pub, _ = pg.evaluate_proposal_generation(req_pub, w_pub, now=_NOW)
    assert rec_pub is not None
    reg = [pb.ExternalPublishedRegistry(_DEST)]
    pb_pol, pb_cand, pb_mat, _ = _pb_ctx(sid="sk-pub", pname="pub-skill")
    pb_st = pb.stage_public_bundle([pb_cand], policy=pb_pol, lock=pb.LockHwmState(), rights_matrix=pb_mat,
                                   target_destination=_DEST, published_at=_TS)
    c6_apr = pb.SkillPublishApproval(
        "apr-c6", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        dataclasses.replace(rec_pub.challenge_preview, trust_generation=pb_pol.trust_generation,
                            store_id=pb_pol.store_id),
        _DEST, pb_st.manifest_digest, dict(pb_st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in pb_st.skill_records))
    ls_ok = [(pb_pol, pb.LockHwmState())]
    _, dto_cross = pb_app.publish_public_bundle_checked(
        pb_st, export_id="exp-cross", approval=c6_apr, current_candidates=[pb_cand], policy=pb_pol,
        lock=pb.LockHwmState(), rights_matrix=pb_mat, now=_NOW, completed_at=_TS,
        emit_fn=lambda a: reg.__setitem__(0, reg[0].record_received(a)) or True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda _p, _l: None, on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (pb_pol, pb_mat, None, pb.LockHwmState()))
    assert dto_cross.reject_code == pb.RejectCode.APPROVAL_SUBJECT_MISMATCH.value and not reg[0].published_bundles
    ok_out, dto_pub = pb_app.publish_public_bundle_checked(
        pb_st, export_id="exp-real", approval=_sign_pub(pb_st, pb_pol, nonce="nr-ok"),
        current_candidates=[pb_cand], policy=pb_pol, lock=pb.LockHwmState(), rights_matrix=pb_mat,
        now=_NOW, completed_at=_TS, dispatch_now_fn=lambda: _NOW,
        emit_fn=lambda a: reg.__setitem__(0, reg[0].record_received(a)) or True,
        on_intent_committed=lambda _p, _l: ls_ok.__setitem__(0, (_p, _l)), on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (ls_ok[0][0], pb_mat, None, ls_ok[0][1]))
    assert ok_out is not None and dto_pub.outcome == "published" and len(reg[0].published_bundles) == 1
