"""Regression tests closing all Round-20 Stream C & Stream D independent review findings."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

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

_REPO_ROOT = Path(__file__).resolve().parents[2]
_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_TS = "2026-12-06T12:00:00.000000Z"
_DEST = "github.com/ensemble-agents/public-skills"
_D1 = "sha256:" + "1" * 64
_D2 = "sha256:" + "2" * 64
_D3 = "sha256:" + "3" * 64


def _pb_setup(
    raw: bytes = b"# Clean Skill\nNo secrets.\n", *, sid: str = "sk-pub", pname: str = "demo-skill",
) -> tuple[pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], str]:
    dig = cjson.digest_bytes(raw)
    res_in = pb.SkillResourceInput("SKILL.md", raw, dig, False)
    src_dig = pb.compute_skill_source_digest((res_in,))
    sref = pb.SkillRef(sid, 0, 1, src_dig)
    lin = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, dig)),))
    cand = pb.SkillCandidate(sref, pname, "Clean summary.", "dan", pb.SkillScope.OWNER,
                             pb.SkillLifecycleState.ACTIVE, (res_in,), lin, False, ())
    ent = pb.ResourceDistributionEntry(dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED,
                                       "Apache-2.0", True, True, "Public Maintainer", None)
    pol = pb.PolicyBundleState(
        store_id="store-1", owner_id="dan", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)},
    )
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


def test_r20_c_p1_1_2_restore_multi_marker_epoch_and_repo_policy_regression() -> None:
    """C-P1-1 / C-P1-2: multi-epoch marker deficit fails closed; regressed repo policies merge & latch."""
    pol, cand, mat, d_q = _pb_setup()
    # 1. Cold restore with 3 lost epochs requires >=3 distinct new markers; 0/1/2 fail closed.
    cold, clock = pb.restore_policy_store(None, pb.LockHwmState(security_epoch_hwm=3), pol)
    sub_2 = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=[],
        restored_quarantined_digests=(d_q,), restored_revoked_rights_digests=(_D2,),
        security_markers_reverified=True, repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    with pytest.raises(BrainError, match="recovered markers insufficient"):
        pb.reconcile_policy_exports(
            cold, clock, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
            approval=_sign_pol(cold, sub_2, nonce="m2"), now=_NOW,
            restored_quarantined_digests=(d_q,), restored_revoked_rights_digests=(_D2,),
            security_markers_reverified=True)

    sub_3 = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=[],
        restored_quarantined_digests=(d_q,), restored_revoked_rights_digests=(_D2,),
        restored_revoked_skill_ids=("sk-lost",), security_markers_reverified=True,
        repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    rec_pol, rec_lock = pb.reconcile_policy_exports(
        cold, clock, observed_manifests=[], channel=ka.ApprovalChannel.PASSKEY_UV,
        approval=_sign_pol(cold, sub_3, nonce="m3"), now=_NOW,
        restored_quarantined_digests=(d_q,), restored_revoked_rights_digests=(_D2,),
        restored_revoked_skill_ids=("sk-lost",), security_markers_reverified=True)
    assert not rec_pol.reconciliation_required and not rec_lock.security_markers_unverified

    # 2. Warm restore with regressed repo_policies & markers_lost=True preserves restrictions + min epoch.
    live = dataclasses.replace(
        pol, security_epoch=3,
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", False, True)})
    backup = dataclasses.replace(
        pol, security_epoch=1,
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    rest, rlock = pb.restore_policy_store(live, pb.LockHwmState(security_epoch_hwm=4), backup)
    assert rest.reconciliation_required and rlock.reconciliation_required
    assert rest.security_epoch == 1 and rest.repo_policies["repo-1"].provider_egress is False

    # 3. Isolated repo_policies regression with equal epochs/hwm/nonces/intents still latches reconciliation.
    live_iso = dataclasses.replace(
        pol, security_epoch=1, repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", False, True)})
    bak_iso = dataclasses.replace(
        pol, security_epoch=1, repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    rest_iso, rlock_iso = pb.restore_policy_store(live_iso, pb.LockHwmState(security_epoch_hwm=1), bak_iso)
    assert rest_iso.reconciliation_required and rlock_iso.reconciliation_required
    assert rest_iso.repo_policies["repo-1"].provider_egress is False


def test_r20_c_p1_3_4_sequence_disambiguation_dup_seq_unemitted_and_digest_check() -> None:
    """C-P1-3 / C-P1-4: seq disambiguation for shared PublicSkillId, dup seq reject, unemitted & digest checks."""
    p1, ca, mat_a, _ = _pb_setup(b"# Twin\nBody\n", sid="sk-seq-1", pname="shared-pub")
    _, cb, _, _ = _pb_setup(b"# Twin\nBody\n", sid="sk-seq-2", pname="shared-pub")
    st1 = pb.stage_public_bundle([ca], policy=p1, lock=pb.LockHwmState(), rights_matrix=mat_a,
                                 target_destination=_DEST, published_at=_TS)
    h1: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pub1 = pb.publish_approved_bundle(
        st1, export_id="e-1", approval=_sign_pub(st1, p1, nonce="s1"), current_candidates=[ca], policy=p1,
        lock=pb.LockHwmState(), rights_matrix=mat_a, now=_NOW, completed_at=_TS, dispatch_now_fn=lambda: _NOW,
        emit_fn=lambda _a: True, on_intent_committed=lambda p, lk: h1.append((p, lk)),
        on_export_completed=lambda _p, _b: None, archive_check_fn=pb_app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (h1[-1][0], mat_a, None, h1[-1][1]))
    # Stage & unemitted commit seq=2, then publish seq=3 with cb sharing identical PublicSkillId!
    p2, l2 = pb.commit_export_intent(pub1.policy, pub1.lock, export_id="e-unemitted",
                                     manifest=dataclasses.replace(pub1.archive.manifest, bundle_sequence=2),
                                     skills=st1.skill_records, nonce="un-2")
    st3 = pb.stage_public_bundle([cb], policy=p2, lock=l2, rights_matrix=mat_a,
                                 target_destination=_DEST, published_at=_TS)
    h3: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pub3 = pb.publish_approved_bundle(
        st3, export_id="e-3", approval=_sign_pub(st3, p2, nonce="s3"), current_candidates=[cb], policy=p2,
        lock=l2, rights_matrix=mat_a, now=_NOW, completed_at=_TS, dispatch_now_fn=lambda: _NOW,
        emit_fn=lambda _a: True, on_intent_committed=lambda p, lk: h3.append((p, lk)),
        on_export_completed=lambda _p, _b: None, archive_check_fn=pb_app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (h3[-1][0], mat_a, None, h3[-1][1]))
    assert pub1.archive.manifest.skills[0].public_id == pub3.archive.manifest.skills[0].public_id

    cold, clock = pb.restore_policy_store(None, dataclasses.replace(pub3.lock, security_epoch_hwm=0), p1)
    obs = [pub1.archive.manifest, pub3.archive.manifest]
    with pytest.raises(BrainError, match="ambiguous"):
        pb_app.match_known_export_records(obs, [ca, cb])

    # Duplicate bundle_sequence in retained export_intents rejected.
    dup_intents = {
        "ea": dataclasses.replace(pub1.policy.export_intents["e-1"], export_id="ea"),
        "eb": dataclasses.replace(pub1.policy.export_intents["e-1"], export_id="eb"),
    }
    bad_pol = dataclasses.replace(cold, export_intents=dup_intents)
    k_seq = pb_app.match_known_export_records_by_sequence(obs, {1: [ca], 3: [cb]})
    sub_u = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=obs,
        known_records_by_sequence=k_seq, unemitted_sequences=(2,), security_markers_reverified=True,
        repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    with pytest.raises(BrainError, match="duplicate bundle_sequence"):
        pb.reconcile_policy_exports(
            bad_pol, clock, observed_manifests=obs, approval=_sign_pol(bad_pol, sub_u, nonce="dup"),
            channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records_by_sequence=k_seq,
            unemitted_sequences=(2,), security_markers_reverified=True)

    # Conflicting / out-of-range unemitted_sequences rejected; valid (2,) reconciles distinct SkillRefs per seq.
    for bad_un in ((1,), (99,)):
        sub_bad = pb.reconcile_subject_id(
            store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=obs,
            known_records_by_sequence=k_seq, unemitted_sequences=bad_un, security_markers_reverified=True,
            repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
        with pytest.raises(BrainError) as exc_bad:
            pb_app.reconcile_public_bundle_history(
                cold, clock, observed_manifests=obs, approval=_sign_pol(cold, sub_bad, nonce=f"c-{bad_un[0]}"),
                channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates_by_sequence={1: [ca], 3: [cb]},
                unemitted_sequences=bad_un, security_markers_reverified=True)
        assert exc_bad.value.code is ErrorCode.INTEGRITY_FAILURE
    rec_p, rec_l, _ = pb_app.reconcile_public_bundle_history(
        cold, clock, observed_manifests=obs, approval=_sign_pol(cold, sub_u, nonce="ok"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates_by_sequence={1: [ca], 3: [cb]},
        unemitted_sequences=(2,), security_markers_reverified=True)
    assert rec_p.export_intents["reconciled-seq-1"].skills[0].source_skill_ref == ca.skill_ref
    assert rec_p.export_intents["reconciled-seq-3"].skills[0].source_skill_ref == cb.skill_ref
    assert rec_p.export_intents["reconciled-unemitted-seq-2"].destination == "unemitted.invalid/withdrawn"
    assert not rec_l.reconciliation_required

    # Forged source_digest / skill_ref.digest in known_candidates fails closed.
    bad_cand = dataclasses.replace(ca, resources=(dataclasses.replace(ca.resources[0], source_digest=_D3),))
    with pytest.raises(BrainError, match="mismatch"):
        pb_app.match_known_export_records(obs, [bad_cand])

    # Non-positive / bool / str keys in known_candidates_by_sequence and unemitted_sequences fail closed.
    for bad_key in (True, False, 0, -1, "1"):
        with pytest.raises(BrainError) as exc_seq_k:
            pb_app.match_known_export_records_by_sequence(obs, {bad_key: [ca]})  # type: ignore[dict-item]
        assert exc_seq_k.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as exc_rec_k:
            pb_app.reconcile_public_bundle_history(
                cold, clock, observed_manifests=obs, approval=_sign_pol(cold, sub_u, nonce="bk"),
                channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW,
                known_candidates_by_sequence={bad_key: [ca]},  # type: ignore[dict-item]
                unemitted_sequences=(2,), security_markers_reverified=True)
        assert exc_rec_k.value.code is ErrorCode.INVALID_INPUT
    for bad_unem in (True, False, 0, -1):
        with pytest.raises(BrainError) as exc_un:
            pb_app.reconcile_public_bundle_history(
                cold, clock, observed_manifests=obs, approval=_sign_pol(cold, sub_u, nonce="bu"),
                channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates_by_sequence={1: [ca], 3: [cb]},
                unemitted_sequences=(bad_unem,), security_markers_reverified=True)
        assert exc_un.value.code is ErrorCode.INVALID_INPUT


def test_r20_c_p1_5_p2_emit_unconfirmed_hwm_skew_and_privacy_surfaces() -> None:
    """C-P1-5 / C-P2-1 / C-P2-2: emit_fn->False, commit_export_intent HWM skew, full manifest/ledger privacy."""
    pol, cand, mat, _ = _pb_setup()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    hf: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out_false, dto_false = pb_app.publish_public_bundle_checked(
        st, export_id="e-false", approval=_sign_pub(st, pol, nonce="nf"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, dispatch_now_fn=lambda: _NOW,
        emit_fn=lambda _a: False, on_intent_committed=lambda p, lk: hf.append((p, lk)),
        pre_emit_state_fn=lambda: (hf[-1][0], mat, None, hf[-1][1]))
    assert out_false is not None and not out_false.completed and dto_false.outcome == "maybe_exported_unconfirmed"

    def _boom(_pol: pb.PolicyBundleState, _b: pb.PolicyBundleState) -> None:
        raise RuntimeError("disk full")

    def _boom_brain(_pol: pb.PolicyBundleState, _b: pb.PolicyBundleState) -> None:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "post-emit db write fail")

    hc: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out_crash, dto_crash = pb_app.publish_public_bundle_checked(
        st, export_id="e-boom", approval=_sign_pub(st, pol, nonce="nb"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda p, lk: hc.append((p, lk)),
        on_export_completed=_boom,
        pre_emit_state_fn=lambda: (hc[-1][0], mat, None, hc[-1][1]))
    assert out_crash is not None and not out_crash.completed
    assert dto_crash.outcome == "maybe_exported_after_crash" and dto_crash.export_id == "e-boom"
    assert out_crash.policy.export_intents["e-boom"].status is pb.ExportIntentStatus.MAYBE_EXPORTED

    hb: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out_bcrash, dto_bcrash = pb_app.publish_public_bundle_checked(
        st, export_id="e-brain", approval=_sign_pub(st, pol, nonce="nb-b"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda p, lk: hb.append((p, lk)),
        on_export_completed=_boom_brain,
        pre_emit_state_fn=lambda: (hb[-1][0], mat, None, hb[-1][1]))
    assert out_bcrash is not None and not out_bcrash.completed and dto_bcrash.export_id == "e-brain"
    assert dto_bcrash.outcome == "maybe_exported_after_crash"
    assert out_bcrash.policy.export_intents["e-brain"].status is pb.ExportIntentStatus.MAYBE_EXPORTED

    ho: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out_ok, dto_ok = pb_app.publish_public_bundle_checked(
        st, export_id="e-ok", approval=_sign_pub(st, pol, nonce="nb-ok"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda p, lk: ho.append((p, lk)),
        on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (ho[-1][0], mat, None, ho[-1][1]))
    assert out_ok is not None and out_ok.completed and dto_ok.outcome == "published" and dto_ok.export_id == "e-ok"
    assert out_ok.policy.export_intents["e-ok"].status is pb.ExportIntentStatus.EXPORTED

    with pytest.raises(pb.PublicBundleError, match="reconciliation_required"):
        pb.commit_export_intent(pol, pb.LockHwmState(export_sequence_hwm=1), export_id="e-skew",
                                manifest=st.manifest, skills=st.skill_records, nonce="sk1")

    # Manifest privacy parity catches blocked suffix, attribution secret, and additional_revoked_public_ids.
    secret_pid = pb.PublicSkillId("pub-sk-1234567890abcdef1234", _D1)
    assert not pb_app.are_observed_manifests_privacy_clean([st.manifest], additional_revoked_public_ids=(secret_pid,))
    attr_man = dataclasses.replace(st.manifest, skills=(dataclasses.replace(
        st.manifest.skills[0], resources=(dataclasses.replace(
            st.manifest.skills[0].resources[0], attribution="author sk-1234567890abcdef1234"),)),))
    assert not pb_app.are_observed_manifests_privacy_clean([attr_man])
    fp = FilterPolicy(blocked_path_patterns=(".env",))
    suffix_man = dataclasses.replace(st.manifest, skills=(dataclasses.replace(
        st.manifest.skills[0], resources=(dataclasses.replace(
            st.manifest.skills[0].resources[0], bundle_path="skills/demo-skill/.env"),)),))
    assert not pb_app.are_observed_manifests_privacy_clean([suffix_man], fp)

    # Reconcile clears BOTH public_skill_ids and revoked_public_ids on privacy leak; ledger sanitizes secrets.
    bad_man = dataclasses.replace(st.manifest, target_destination="github.com/org/sk-1234567890abcdef1234")
    cold, clk = pb.restore_policy_store(None, pb.LockHwmState(export_sequence_hwm=1), pol)
    sub_b = pb.reconcile_subject_id(
        store_id=cold.store_id, trust_generation=cold.trust_generation, observed_manifests=[bad_man],
        additional_revoked_public_ids=(secret_pid,), known_records=st.skill_records,
        security_markers_reverified=True, repo_policies=cold.repo_policies, o1_policy=cold.o1_policy)
    # reconcile_policy_exports needs authoritative match (replace target_dest on record or via additional_revoked).
    rec_p, rec_l, rec_dto = pb_app.reconcile_public_bundle_history(
        cold, clk, observed_manifests=[bad_man], approval=_sign_pol(cold, sub_b, nonce="rec-l"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=(cand,),
        additional_revoked_public_ids=(secret_pid,), security_markers_reverified=True)
    assert rec_dto.leak_scan_passed is False and rec_dto.destination is None
    assert rec_dto.public_skill_ids == () and rec_dto.revoked_public_ids == ()
    ledger = pb_app.query_revocation_ledger(rec_p, rec_l)
    assert "sk-1234567890abcdef1234" not in ledger.to_json()
    _, c_badname, mat_bn, _ = _pb_setup(b"# Safe\nBody.\n", sid="sk-bn", pname="pub-sk-1234567890abcdef1234")
    rdy_bn = pb_app.inspect_public_bundle_readiness(
        [c_badname], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat_bn,
        target_destination=_DEST, published_at=_TS)
    assert not rdy_bn.ready_for_staging and "sk-1234567890abcdef1234" not in rdy_bn.to_json()


def test_r20_d_p1_1_recovery_grant_authority_and_full_payload_binding() -> None:
    """D-P1-1: live active_recovery_grants authority, full field binding, dynamic phase-3 apply_approval."""
    snap = pg.TargetSnapshotEntry("/repo", "CLAUDE.md", True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    spec = pg.TargetSpec("/repo", "CLAUDE.md", ManagedFormat.MARKDOWN, "s1", _D3,
                         True, _D1, "v:f1", "v:d1", managed_slice_digest=_D2)
    ev = tuple(
        pg.EvidenceItem(f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
                        pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
                        check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True)
        for i in (1, 2)
    )
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    w_s = pg.WorldSnapshot(policy=pol, targets=(snap,))
    req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                             pg.ProposalScope.CHECKOUT, "guidance", evidence=ev, targets=(spec,))
    _, rec, _ = pg.evaluate_proposal_generation(req, w_s, now=_NOW)
    assert rec is not None
    with pytest.raises(BrainError):
        pg.issue_recovery_grant(
            rec, w_s, journal_id="j-fail", apply_approval=pg.build_apply_challenge(rec, nonce="ap-fail", now=_NOW),
            channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    app, _ = pg.approve_proposal(rec, w_s, approval=rec.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
                                 signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app is not None and app.approval_receipt_id is not None
    grant = pg.issue_recovery_grant(
        app, w_s, journal_id="j-1", apply_approval=pg.build_apply_challenge(app, nonce="apply-j1", now=_NOW),
        channel=ka.ApprovalChannel.SSH_KEY, signer_id="s1", now=_NOW, consumed_nonces=set())
    # Unregistered grant must fail closed.
    assert pg.apply_proposal(app, w_s, recovery_grant=grant)[1].error_reason == "recovery_grant_inactive_or_stale"

    # Mutating any new bound field must fail with recovery_grant_scope_mismatch even when registered.
    for bad_g in (
        dataclasses.replace(grant, store_id="st-other"),
        dataclasses.replace(grant, owner_id="other"),
        dataclasses.replace(grant, subject_revision=99),
        dataclasses.replace(grant, resource_digests=()),
        dataclasses.replace(grant, target_files=()),
        dataclasses.replace(grant, approval_receipt_id="apr-rcpt-wrong"),
    ):
        w_bad = dataclasses.replace(w_s, policy=dataclasses.replace(pol, active_recovery_grants=(bad_g,)))
        assert pg.apply_proposal(app, w_bad, recovery_grant=bad_g)[1].error_reason == "recovery_grant_scope_mismatch"

    w_reg = dataclasses.replace(w_s, policy=dataclasses.replace(pol, active_recovery_grants=(grant,)))
    assert pg.apply_proposal(app, w_reg, recovery_grant=grant)[1].accepted

    # Dynamic c6 E2E uses phase-3 apply_approval: degraded Layer-2 terminal apply fails, grant_active=False fails.
    sk = pg.SkillRevisionSpec("sk-own", 0, 1, _D1, project_content_clean=True, target_scope=pg.ProposalScope.OWNER)
    req_d = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.SKILL_PROMOTE_TO_OWNER, pg.ComponentId.C6,
                               pg.ProposalScope.OWNER, "promote", evidence=ev, skill=sk)
    w_dyn = pg.WorldSnapshot(policy=pol, skill_resource_digests=(kern.ResourceDigest("skill:sk-own", _D1),))
    pol_deg = dataclasses.replace(
        pol, connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.UNKNOWN),))
    w_deg = dataclasses.replace(w_dyn, policy=pol_deg)
    _, st_deg = pg.evaluate_end_to_end_oracle(
        req_d, w_dyn, end_phase=pg.LifecyclePhase.APPLY, approve_world=w_dyn, apply_world=w_deg,
        approval_channel=ka.ApprovalChannel.TERMINAL, signer_id=None, now=_NOW, approve_at=_NOW)
    assert not st_deg[-1].accepted and st_deg[-1].error_reason == "channel_forbidden_for_risk_or_layer2"
    _, st_no_grant = pg.evaluate_end_to_end_oracle(
        req_d, w_dyn, end_phase=pg.LifecyclePhase.APPLY, grant_active=False, now=_NOW, approve_at=_NOW)
    assert not st_no_grant[-1].accepted and st_no_grant[-1].error_reason == "recovery_grant_inactive_or_stale"


def test_r20_d_p2_project_content_clean_default_and_c6_publish_contract() -> None:
    """D-P2-1 / D-P2-2: SkillRevisionSpec defaults clean=False; c6-dynamic-publish-public parity."""
    sk_default = pg.SkillRevisionSpec("sk-def", 0, 1, _D1, target_scope=pg.ProposalScope.OWNER)
    assert sk_default.project_content_clean is False
    with pytest.raises(BrainError) as exc_cl:
        pg.SkillRevisionSpec("sk-nb", 0, 1, _D1, project_content_clean=cast(bool, 1))
    assert exc_cl.value.code is ErrorCode.INVALID_INPUT

    ev = tuple(
        pg.EvidenceItem(f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
                        pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
                        check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True)
        for i in (1, 2)
    )
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    w_o = pg.WorldSnapshot(policy=pol, skill_resource_digests=(kern.ResourceDigest("skill:sk-def", _D1),))
    dec_rej, _, _ = pg.evaluate_proposal_generation(pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.SKILL_PROMOTE_TO_OWNER, pg.ComponentId.C6, pg.ProposalScope.OWNER, "p",
        evidence=ev, skill=sk_default), w_o, now=_NOW)
    assert dec_rej.outcome is pg.EligibilityOutcome.REJECT_INVALID_REQUEST

    sk_pub = pg.SkillRevisionSpec("sk-pub", 0, 1, _D1, project_content_clean=True, target_scope=pg.ProposalScope.PUBLIC)
    w_pub = pg.WorldSnapshot(policy=pol, skill_resource_digests=(kern.ResourceDigest("skill:sk-pub", _D1),))
    _, stages_pub = pg.evaluate_end_to_end_oracle(
        pg.ProposalRequest("dan", "repo-1", pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ComponentId.C6,
                           pg.ProposalScope.PUBLIC, "pub", evidence=ev, skill=sk_pub),
        w_pub, end_phase=pg.LifecyclePhase.APPLY, approval_channel=ka.ApprovalChannel.PASSKEY_UV,
        signer_id="s1", now=_NOW, approve_at=_NOW)
    assert stages_pub[-1].accepted and stages_pub[-1].skill_head_updated

    rule = next(r for r in pg.COMPONENT_ELIGIBILITY_MATRIX if r.row_id == "c6-dynamic-publish-public")
    assert "Stream C" in rule.required_evidence and "skill_head_updated=True" in rule.required_evidence
    fix = json.loads((_REPO_ROOT / "tests" / "fixtures" / "sp6" / "proposal_gen" / "eligibility_matrix.json")
                     .read_text(encoding="utf-8"))
    f_row = next(r for r in fix["matrix_rows"] if r["row_id"] == "c6-dynamic-publish-public")
    assert "Stream C" in f_row["open_policy_notes"] and "skill_head_updated=true" in f_row["open_policy_notes"]
