"""Regression tests closing Round-23 Stream C, Stream D, and bidirectional C <-> D boundary findings."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from superbrain.application import sp6_public_bundle as pb_app
from superbrain.application._sp6_bundle_privacy import assert_archive_privacy_clean
from superbrain.core import _kernel_approval as ka
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy, RepoFlags
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen import _drift as pg_drift
from superbrain.domain.improvement.public_bundle import _reconcile as pb_rec
from superbrain.domain.improvement.public_bundle import _schema as pb_schema

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_TS = "2026-12-06T00:00:00.000000Z"
_NOW = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
_DEST = "github.com/superbrain/public-skills"


def _pb_ctx(sid: str = "sk-int-1", pname: str = "safe-skill", body: bytes = b"# Clean\nSafe.\n"):
    src_d = digest_bytes(body)
    ri = pb.SkillResourceInput("SKILL.md", body, src_d, False)
    sref = pb.SkillRef(sid, 0, 1, pb.compute_skill_source_digest((ri,)))
    lin = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, src_d)),))
    cand = pb.SkillCandidate(sref, pname, "Clean.", "dan", pb.SkillScope.OWNER,
                             pb.SkillLifecycleState.ACTIVE, (ri,), lin)
    rdy_res = pb.ResourceDistributionEntry(src_d, pb.ResourceOrigin.OWNER_AUTHORED,
                                           pb.RightsStatus.VERIFIED, "MIT", True, True, "sp5-1", None)
    o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", frozenset({"MIT"}))
    pol = pb.PolicyBundleState("st-pb", "dan", 1, o1, repo_policies={
        "repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    return pol, cand, {src_d: rdy_res}


def _sign_pub(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str = "n-pb") -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
                             st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH,
                             pol.risk_policy_version, ka.RecoveryScope.NONE, nonce, _NOW + timedelta(minutes=10))
    return pb.SkillPublishApproval(
        "apr-pb", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED, msg,
        _DEST, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records))
def _rec_app(pol: pb.PolicyBundleState, subj: str, nonce: str = "nr-1") -> ka.ApprovalMessage:
    return ka.ApprovalMessage(pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
                              subj, 1, (kern.ResourceDigest("reconcile", _D1),), (), ka.RiskLevel.HIGH,
                              pol.risk_policy_version, ka.RecoveryScope.NONE, nonce, _NOW + timedelta(minutes=10))
def _c6_world_and_req(sig: pg.SignalKind = pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY,
                      scope: pg.ProposalScope = pg.ProposalScope.PROJECT,
                      *, extra_res: tuple[kern.ResourceDigest, ...] = (), trust_gen: int = 2):
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", trust_gen, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    res = extra_res or (kern.ResourceDigest("scripts/run.py", _D1),)
    scripted = sig is pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY
    sk = pg.SkillRevisionSpec("sk-c6", 0, 1, _D1, has_executable=scripted, project_content_clean=True,
                              resource_digests=res, target_scope=scope)
    ev = tuple(pg.EvidenceItem(
        f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER, pg.ClaimType.TECHNICAL, _D1,
        "verified_host", native_host_receipt_id=f"nhr-{i}", check_failed_before_fix=not scripted,
        check_passed_after_fix=True, command_matched=True) for i in (1, 2))
    return pg.WorldSnapshot(policy=pol, skill_resource_digests=res), pg.ProposalRequest(
        "dan", "repo-1", sig, pg.ComponentId.C6, scope, "c6 action", evidence=ev, skill=sk)


def test_r23_c_warm_policy_reconcile_epoch_closure_and_v1_migration() -> None:
    """C-P1-1..4: warm policy reconcile binding, epoch vs added markers, closure edges, and v1->v2 migration."""
    pol, cand, mat = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    ls1 = [(pol, pb.LockHwmState())]
    out, _ = pb_app.publish_public_bundle_checked(
        st, export_id="exp-1", approval=_sign_pub(st, pol), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=lambda _p, _l: ls1.__setitem__(0, (_p, _l)), on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (ls1[0][0], mat, None, ls1[0][1]), dispatch_now_fn=lambda: _NOW)
    assert out is not None and out.completed
    p1, l1 = out.policy, out.lock
    # C-P1-1: reconcile_subject_id rejects mismatched repo_policies mapping key & distinguishes O1 compat/mapping key.
    s_base = pb.reconcile_subject_id(
        store_id=p1.store_id, trust_generation=p1.trust_generation, observed_manifests=[st.manifest],
        repo_policies=p1.repo_policies, o1_policy=p1.o1_policy)
    o1_alt = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", frozenset({"MIT", "ISC"}))
    assert pb.reconcile_subject_id(store_id=p1.store_id, trust_generation=p1.trust_generation,
                                   observed_manifests=[st.manifest], repo_policies=p1.repo_policies,
                                   o1_policy=o1_alt) != s_base
    with pytest.raises(BrainError, match="repo_policies key mismatch"):
        pb.reconcile_subject_id(store_id=p1.store_id, trust_generation=p1.trust_generation, observed_manifests=[],
                                repo_policies={"wrong-k": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    # Warm restore sets reconciliation_required=True with security_markers_unverified=False & security_epoch==hwm.
    warm_p = dataclasses.replace(p1, trust_generation=p1.trust_generation + 1, reconciliation_required=True)
    warm_l = dataclasses.replace(l1, trust_generation_hwm=warm_p.trust_generation, reconciliation_required=True)
    wrong_subj = pb.reconcile_subject_id(store_id=warm_p.store_id, trust_generation=warm_p.trust_generation,
                                         observed_manifests=[st.manifest], repo_policies={}, o1_policy=warm_p.o1_policy)
    with pytest.raises(pb.PublicBundleError, match="approval_subject_mismatch"):
        pb.reconcile_policy_exports(
            warm_p, warm_l, observed_manifests=[st.manifest], approval=_rec_app(warm_p, wrong_subj, "nr-w"),
            channel=ka.ApprovalChannel.SSH_KEY, now=_NOW, known_records=st.skill_records)

    # C-P1-2: metadata-only revocation update keeps epoch unchanged; multi-marker reconcile adds exact count.
    p_rev = pb.revoke_skill_id(p1, "sk-int-1", revoked_at=_TS)
    p_meta = pb.revoke_skill_id(
        p_rev, "sk-int-1", revoked_at="2026-12-06T00:05:00.000000Z", reason=pb.RevocationReasonCode.SOURCE_QUARANTINED)
    assert p_meta.security_epoch == p_rev.security_epoch
    lost_p = dataclasses.replace(p1, trust_generation=2, security_epoch=0, security_markers_unverified=True,
                                 reconciliation_required=True)
    lost_l = pb.LockHwmState(2, 1, True, 2, security_markers_unverified=True)
    rec_subj = pb.reconcile_subject_id(
        store_id=lost_p.store_id, trust_generation=2, observed_manifests=[st.manifest], known_records=st.skill_records,
        restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-int-1",),
        security_markers_reverified=True, repo_policies=lost_p.repo_policies, o1_policy=lost_p.o1_policy)
    rp_ok, rl_ok = pb.reconcile_policy_exports(
        lost_p, lost_l, observed_manifests=[st.manifest], approval=_rec_app(lost_p, rec_subj, "nr-m"),
        channel=ka.ApprovalChannel.SSH_KEY, now=_NOW, known_records=st.skill_records,
        restored_quarantined_digests=(_D1,), restored_revoked_skill_ids=("sk-int-1",), security_markers_reverified=True)
    assert rp_ok.security_epoch == 2 and rl_ok.security_epoch_hwm == 2
    ep_only_p = dataclasses.replace(p1, trust_generation=2, security_epoch=0, reconciliation_required=True)
    ep_only_l = pb.LockHwmState(2, 1, True, 2)
    with pytest.raises(BrainError, match="cold restore requires signed security_markers_reverified"):
        sub_e0 = pb.reconcile_subject_id(
            store_id=ep_only_p.store_id, trust_generation=2, observed_manifests=[st.manifest],
            known_records=st.skill_records, repo_policies=ep_only_p.repo_policies, o1_policy=ep_only_p.o1_policy)
        pb.reconcile_policy_exports(
            ep_only_p, ep_only_l, observed_manifests=[st.manifest], approval=_rec_app(ep_only_p, sub_e0, "nr-e0"),
            channel=ka.ApprovalChannel.SSH_KEY, now=_NOW, known_records=st.skill_records,
            security_markers_reverified=False)
    with pytest.raises(BrainError, match="recovered markers insufficient for lost security epochs"):
        sub_e1 = pb.reconcile_subject_id(
            store_id=ep_only_p.store_id, trust_generation=2, observed_manifests=[st.manifest],
            known_records=st.skill_records, restored_quarantined_digests=(_D1,),
            security_markers_reverified=True, repo_policies=ep_only_p.repo_policies, o1_policy=ep_only_p.o1_policy)
        pb.reconcile_policy_exports(
            ep_only_p, ep_only_l, observed_manifests=[st.manifest], approval=_rec_app(ep_only_p, sub_e1, "nr-e1"),
            channel=ka.ApprovalChannel.SSH_KEY, now=_NOW, known_records=st.skill_records,
            restored_quarantined_digests=(_D1,), security_markers_reverified=True)
    # C-P1-3: ExportIntentRecord invariants + reconcile_manifest_entry / record_export_completed closure checks.
    for _eid, _st, _sk, _cat in (
        ("bad-w", pb.ExportIntentStatus.UNEMITTED_WITHDRAWN, st.skill_records, None),
        ("bad-e", pb.ExportIntentStatus.EXPORTED, (), _TS),
    ):
        with pytest.raises(BrainError):
            pb.ExportIntentRecord(_eid, 1, _DEST, st.manifest_digest, _st, _sk, (), _TS, _cat)
    bad_w = pb.ExportIntentRecord("exp-w", 1, "unemitted.invalid/withdrawn", pb_rec._ZERO_DIGEST,
                                  pb.ExportIntentStatus.UNEMITTED_WITHDRAWN, (), (), _TS)
    with pytest.raises(BrainError, match="unemitted withdrawn"):
        pb.record_export_completed(dataclasses.replace(p1, export_intents={"exp-w": bad_w}),
                                   export_id="exp-w", completed_at=_TS)
    dup_rec = pb.ExportedSkillRecord(st.skill_records[0].source_skill_ref, pb.PublicSkillId("pub-2", _D2),
                                     (pb.ResourceExportMapping("skills/pub-2/SKILL.md", _D1, _D1),))
    with pytest.raises(BrainError, match="skills closure mismatch") as exc_cls:
        pb_rec.validate_intent_skills_closure(pb.PublicBundleManifest(
            1, _TS, _DEST, "Apache-2.0",
            (*st.manifest.skills, pb.PublicManifestSkillEntry(
                pb.PublicSkillId("pub-2", _D2), "s2", "MIT",
                (pb.PublicManifestResourceEntry("skills/pub-2/SKILL.md", _D1, 1, "MIT", "owner-authored"),))),
            ()), (*st.skill_records, dup_rec))
    assert exc_cls.value.code is ErrorCode.INTEGRITY_FAILURE

    # C-P1-4: v1 write fence & migrate_v1_store_state (placeholder upgrade vs corrupt failure & bad schema).
    v1_pol = dataclasses.replace(p1)
    object.__setattr__(v1_pol, "schema_version", 1)
    with pytest.raises(BrainError) as exc_v1:
        pb.quarantine_digest(v1_pol, _D2)
    assert exc_v1.value.code is ErrorCode.UNSUPPORTED_VERSION
    v1_idem = dataclasses.replace(p1, quarantined_digests=frozenset({_D1}))
    object.__setattr__(v1_idem, "schema_version", 1)
    with pytest.raises(BrainError) as exc_v1_idem:
        pb.quarantine_digest(v1_idem, _D1)
    assert exc_v1_idem.value.code is ErrorCode.UNSUPPORTED_VERSION
    v1_placeholder = {
        "export_id": "reconciled-unemitted-seq-1", "bundle_sequence": 1,
        "destination": "unemitted.invalid/withdrawn", "manifest_digest": pb_rec._ZERO_DIGEST,
        "status": "maybe_exported", "skills": [], "revocations_included": [], "created_at": _TS, "completed_at": None,
    }
    raw_v1_p: dict[str, Any] = {
        "schema_version": 1, "store_id": "st-pb", "owner_id": "dan", "trust_generation": 1,
        "o1_policy": {"decision_status": "owner_approved", "bundle_license_spdx": "Apache-2.0",
                      "compatible_resource_licenses": ["MIT"]},
        "export_intents": {"reconciled-unemitted-seq-1": v1_placeholder},
    }
    raw_v1_l: dict[str, Any] = {"schema_version": 1, "trust_generation_hwm": 1, "export_sequence_hwm": 1}
    mp, ml = pb.migrate_v1_store_state(raw_v1_p, raw_v1_l)
    assert mp.schema_version == 2 and ml.schema_version == 2
    assert mp.export_intents["reconciled-unemitted-seq-1"].status is pb.ExportIntentStatus.UNEMITTED_WITHDRAWN
    bad_empty = {**v1_placeholder, "export_id": "exp-corrupt", "status": "exported", "completed_at": _TS}
    with pytest.raises(BrainError) as exc_corrupt:
        pb.migrate_v1_store_state({**raw_v1_p, "export_intents": {"exp-corrupt": bad_empty}}, raw_v1_l)
    assert exc_corrupt.value.code is ErrorCode.INTEGRITY_FAILURE
    with pytest.raises(BrainError) as exc_v9:
        pb.migrate_v1_store_state({**raw_v1_p, "schema_version": 9}, raw_v1_l)
    assert exc_v9.value.code is ErrorCode.UNSUPPORTED_VERSION
    oa = {"decision_status": "owner_approved", "bundle_license_spdx": "Apache-2.0"}
    assert pb.migrate_v1_store_state({**raw_v1_p, "o1_policy": {"decision_status": "unresolved"}}, raw_v1_l)[
        0].o1_policy.compatible_resource_licenses == pb.O1LicensePolicy(
            pb.O1DecisionStatus.UNRESOLVED, None).compatible_resource_licenses
    bad_sk = dataclasses.replace(st.skill_records[0])
    object.__setattr__(bad_sk, "resource_mappings", "bad")
    p_rid = {"public_name": "good-skill", "bundle_digest": _D1}
    bad_rv = [("s1", ("bogus", _TS)), ("s1", ("owner_revoked", 123)), ("bad/skill", ("owner_revoked", _TS)),
              ("s1", ("owner_revoked", "not-a-ts"))]
    bad_ps: list[dict[str, Any]] = [
        *({**raw_v1_p, "o1_policy": {**oa, "compatible_resource_licenses": c}}
          for c in ("GPL-3.0", None, [True], [123])),
        *({**raw_v1_p, "o1_policy": {"decision_status": "unresolved", "compatible_resource_licenses": c}}
          for c in (None, "GPL-3.0")),
        *({**raw_v1_p, "revoked_skill_ids": {sk: rv}} for sk, rv in bad_rv), {**raw_v1_p, "o1_policy": oa},
        {**raw_v1_p, "repo_policies": {"r1": pb.RepoExportPolicy("r-other", "dan", False, True)}},
        {**raw_v1_p, "repo_policies": {"r1": {"repo_id": "r-other", "owner_id": "dan", "provider_egress": False,
                                              "public_export_allowed": True}}},
        {k: v for k, v in raw_v1_p.items() if k != "store_id"},
        {**raw_v1_p, "export_intents": {"e1": {**v1_placeholder, "export_id": "e1", "status": "bogus"}}},
        {**raw_v1_p, "export_intents": {"e1": {**v1_placeholder, "export_id": "e1", "status": "exported",
                                               "completed_at": _TS, "skills": [bad_sk]}}},
        {**raw_v1_p, "revoked_public_ids": [(p_rid, ("owner_revoked", "not-a-ts"))]},
    ]
    bad_v1 = [(bp, raw_v1_l) for bp in bad_ps] + [
        (raw_v1_p, {k: v for k, v in raw_v1_l.items() if k != "trust_generation_hwm"})]
    rev_r = pb.RevocationReasonCode.OWNER_REVOKED
    for fn in [lambda b=x: pb.migrate_v1_store_state(*b) for x in bad_v1] + [
        lambda: pb_schema._rev_entry(("owner_revoked", "not-a-ts")),
        lambda: pb.PolicyBundleState("st", "dan", 1, pol.o1_policy, revoked_skill_ids={"bad/skill": (rev_r, _TS)}),
        lambda: pb.PolicyBundleState("st", "dan", 1, pol.o1_policy,
                                     revoked_public_ids={pb.PublicSkillId("good-skill", _D1): (rev_r, "not-a-ts")}),
    ]:
        with pytest.raises(BrainError) as exc_bad:
            fn()
        assert exc_bad.value.code is ErrorCode.INVALID_INPUT


def test_r23_c_privacy_parity_cross_tokens_and_transport_exceptions() -> None:
    """C-P1-5..7: revocation path privacy parity, cross-candidate tokens, non-True emit & OSError/TimeoutError."""
    pol, cand, mat = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    bad_rev = pb.PublicRevocationEntry(
        pb.PublicSkillId("secret-rev-slug", _D2), pb.RevocationReasonCode.OWNER_REVOKED, _TS)
    bad_man = dataclasses.replace(st.manifest, revocations=(bad_rev,))
    bad_arch = pb.PublicBundleArchive(bad_man, st.archive.files)
    fp_blk = FilterPolicy(blocked_path_patterns=("secret-rev-slug",))
    with pytest.raises(pb.PublicBundleError):
        assert_archive_privacy_clean(bad_arch, fp_blk)
    assert not pb_app.are_observed_manifests_privacy_clean([bad_man], fp_blk)
    assert not pb_app.are_observed_manifests_privacy_clean([], fp_blk, revocation_entries=(bad_rev,))

    # Cross-candidate forbidden token scrubbing across readiness, ledger, reconcile, and DTO export_id.
    _, c_b, m_b = _pb_ctx(sid="toksecret99", pname="clean-b", body=b"# B\n")
    c_a_leak = dataclasses.replace(cand, public_name="uses-toksecret99-bad",
                                   lifecycle_state=pb.SkillLifecycleState.REVOKED)
    rdy = pb_app.inspect_public_bundle_readiness(
        [c_a_leak, c_b], policy=pol, lock=pb.LockHwmState(), rights_matrix={**mat, **m_b},
        target_destination=_DEST, published_at=_TS)
    assert ("<redacted-skill>", "skill_revoked") in rdy.blocked_skills
    assert "toksecret99" not in str(rdy.blocked_skills)
    led = pb_app.query_revocation_ledger(
        dataclasses.replace(pol, export_intents={
            "exp-toksecret99": pb.ExportIntentRecord("exp-toksecret99", 1, _DEST, st.manifest_digest,
                                                     pb.ExportIntentStatus.EXPORTED, st.skill_records, (), _TS, _TS),
        }), pb.LockHwmState(), known_candidates=[c_b])
    assert led.export_records[0].export_id == "<redacted>"
    m_tok = dataclasses.replace(st.manifest, target_destination="github.com/org/toksecret99")
    rec_p0 = pb.PolicyBundleState("st-pb", "dan", 2, pol.o1_policy, reconciliation_required=True,
                                  repo_policies=pol.repo_policies)
    rec_l0 = pb.LockHwmState(trust_generation_hwm=2, export_sequence_hwm=1, reconciliation_required=True)
    rec_sub = pb.reconcile_subject_id(
        store_id="st-pb", trust_generation=2, observed_manifests=[m_tok], known_records=st.skill_records,
        repo_policies=rec_p0.repo_policies, o1_policy=rec_p0.o1_policy)
    _, _, rec_dto = pb_app.reconcile_public_bundle_history(
        rec_p0, rec_l0, observed_manifests=[m_tok], approval=_rec_app(rec_p0, rec_sub, "nr-tok"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=[cand, c_b])
    assert (not rec_dto.leak_scan_passed and rec_dto.destination is None
            and rec_dto.public_skill_ids == () and rec_dto.revoked_public_ids == ())

    # C-P1-6: non-True emit_fn; TimeoutError / OSError / persistence error preserve out.export_id & redact DTO.
    def _boom(exc: Exception):
        def _fn(_arg: Any, *_rest: Any) -> Any:
            raise exc
        return _fn
    for bad_ret in (None, cast(bool, 1)):
        ls = [(pol, pb.LockHwmState())]
        o_unc, d_unc = pb_app.publish_public_bundle_checked(
            st, export_id="exp-u", approval=_sign_pub(st, pol, nonce=f"nu-{bad_ret}"), current_candidates=[cand],
            policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
            emit_fn=lambda _a, _r=bad_ret: _r, dispatch_now_fn=lambda: _NOW,
            on_intent_committed=lambda _p, _l, _ls=ls: _ls.__setitem__(0, (_p, _l)),
            on_export_completed=lambda _p, _b: None,
            pre_emit_state_fn=lambda _ls=ls: (_ls[0][0], mat, None, _ls[0][1]))
        assert o_unc is not None and not o_unc.completed and d_unc.outcome == "maybe_exported_unconfirmed"
    for exc_obj in (TimeoutError("net timeout"), OSError("broken pipe")):
        ls = [(pol, pb.LockHwmState())]
        o_tr, d_tr = pb_app.publish_public_bundle_checked(
            st, export_id="exp-sk-int-1", approval=_sign_pub(st, pol), current_candidates=[cand],
            policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
            emit_fn=_boom(exc_obj), on_intent_committed=lambda _p, _l, _ls=ls: _ls.__setitem__(0, (_p, _l)),
            on_export_completed=lambda _p, _b: None, dispatch_now_fn=lambda: _NOW,
            pre_emit_state_fn=lambda _ls=ls: (_ls[0][0], mat, None, _ls[0][1]))
        assert o_tr is not None and o_tr.export_id == "exp-sk-int-1" and d_tr.export_id == "<redacted>"
        assert d_tr.outcome == "maybe_exported_after_crash" and d_tr.error_code == "transport_error"
    ls_p, ls_cp, ls_br = [(pol, pb.LockHwmState())], [(pol, pb.LockHwmState())], [(pol, pb.LockHwmState())]
    o_p, d_p = pb_app.publish_public_bundle_checked(
        st, export_id="exp-pe", approval=_sign_pub(st, pol), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=_boom(RuntimeError("db stall")), on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (ls_p[0][0], mat, None, ls_p[0][1]), dispatch_now_fn=lambda: _NOW)
    assert o_p is not None and d_p.outcome == "intent_commit_uncertain" and d_p.error_code == "persistence_error"
    o_cp, d_cp = pb_app.publish_public_bundle_checked(
        st, export_id="exp-cp", approval=_sign_pub(st, pol), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=lambda _p, _l: ls_cp.__setitem__(0, (_p, _l)),
        on_export_completed=_boom(RuntimeError("commit2 fail")), dispatch_now_fn=lambda: _NOW,
        pre_emit_state_fn=lambda: (ls_cp[0][0], mat, None, ls_cp[0][1]))
    assert (o_cp is not None and not o_cp.completed and d_cp.error_code is None
            and o_cp.policy.export_intents["exp-cp"].status is pb.ExportIntentStatus.MAYBE_EXPORTED
            and d_cp.outcome == "maybe_exported_after_crash")
    o_br, d_br = pb_app.publish_public_bundle_checked(
        st, export_id="exp-br", approval=_sign_pub(st, pol), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        emit_fn=_boom(BrainError(ErrorCode.POLICY_UNAVAILABLE, "emit brain fail")), dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda _p, _l: ls_br.__setitem__(0, (_p, _l)),
        on_export_completed=lambda _p, _b: None, pre_emit_state_fn=lambda: (ls_br[0][0], mat, None, ls_br[0][1]))
    assert (o_br is not None and not o_br.completed and d_br.outcome == "maybe_exported_after_crash"
            and d_br.error_code == "policy_unavailable")


def test_r23_d_c6_phase3_atomic_grant_and_cardinality_limits() -> None:
    """D-P1-1 / D-P1-2 / D-P2-1 / D-P2-4: C6 Phase-3 challenge, atomic nonce consume, limits, isolated grants."""
    for sig, scope in (
        (pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY, pg.ProposalScope.PROJECT),
        (pg.SignalKind.SKILL_PROMOTE_TO_OWNER, pg.ProposalScope.OWNER),
        (pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ProposalScope.PUBLIC),
    ):
        w, req = _c6_world_and_req(sig, scope)
        _, rec, _ = pg.evaluate_proposal_generation(req, w, now=_NOW)
        assert rec is not None
        app, _ = pg.approve_proposal(rec, w, approval=rec.challenge_preview, channel=ka.ApprovalChannel.SSH_SK,
                                     signer_id="sk1", now=_NOW, consumed_nonces=set())
        assert app is not None
        # Phase-2 challenge_preview (even with fresh nonce & fresh consumed_nonces) MUST fail direct apply AND grant!
        for p2_msg in (app.challenge_preview, dataclasses.replace(app.challenge_preview, nonce="fresh-p2")):
            assert pg.apply_proposal(
                app, w, apply_approval=p2_msg, apply_channel=ka.ApprovalChannel.SSH_SK,
                apply_signer_id="sk1", now=_NOW, consumed_nonces=set())[1].error_reason == "apply_approval_mismatch"
            nonces_g: set[str] = set()
            with pytest.raises(BrainError, match="apply_approval_mismatch"):
                pg.issue_recovery_grant(app, w, journal_id="jg-bad", apply_approval=p2_msg,
                                        channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW,
                                        consumed_nonces=nonces_g)
            assert not nonces_g
        p3_msg = pg.build_apply_challenge(app, nonce=f"p3-{sig.value}", now=_NOW)
        done, fin = pg.apply_proposal(app, w, apply_approval=p3_msg, apply_channel=ka.ApprovalChannel.SSH_SK,
                                      apply_signer_id="sk1", now=_NOW, consumed_nonces=set())
        assert done is not None and fin.accepted and fin.skill_head_updated and not fin.checkout_mutated
        p3_reused_n = dataclasses.replace(p3_msg, nonce=app.challenge_preview.nonce)
        assert pg.apply_proposal(
            app, w, apply_approval=p3_reused_n, apply_channel=ka.ApprovalChannel.SSH_SK,
            apply_signer_id="sk1", now=_NOW, consumed_nonces=set(),
        )[1].error_reason == "approval_nonce_replayed"
        assert pg.apply_proposal(
            app, w, apply_approval=p3_msg, apply_channel=ka.ApprovalChannel.SSH_SK,
            apply_signer_id="sk1", now=_NOW, consumed_nonces=set(), grant_trust_generation=1,
        )[1].error_reason == "recovery_grant_inactive_or_stale"
        assert pg_drift.verify_apply_approval(
            dataclasses.replace(app, approval_receipt_id="apr-rcpt-forged"), w, apply_approval=p3_msg,
            channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW, consumed_nonces=set(),
            allowed=(ka.ApprovalChannel.SSH_SK,),
        ) == (ErrorCode.UNAUTHENTICATED, "invalid_phase2_approval_receipt")

        # Atomic grant issuance: bad journal_id / active="yes" / dup journal_id never consume nonce; retry succeeds!
        g_nonces: set[str] = set()
        with pytest.raises(BrainError):
            pg.issue_recovery_grant(app, w, journal_id="bad/id", apply_approval=p3_msg,
                                    channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW,
                                    consumed_nonces=g_nonces)
        with pytest.raises(BrainError):
            pg.issue_recovery_grant(app, w, journal_id="jg-ok", apply_approval=p3_msg,
                                    channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW,
                                    consumed_nonces=g_nonces, active=cast(bool, "yes"))
        assert not g_nonces
        g_ok = pg.issue_recovery_grant(app, w, journal_id="jg-ok", apply_approval=p3_msg,
                                       channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW,
                                       consumed_nonces=g_nonces)
        assert p3_msg.nonce in g_nonces
        w_reg = dataclasses.replace(w, policy=dataclasses.replace(w.policy, active_recovery_grants=(g_ok,)))
        assert pg.apply_proposal(app, w_reg, recovery_grant=g_ok)[1].accepted
        assert pg.apply_proposal(
            app, w_reg, recovery_grant=g_ok, grant_active=False,
        )[1].error_reason == "recovery_grant_inactive_or_stale"
        dup_nonces: set[str] = set()
        with pytest.raises(BrainError, match="duplicate_recovery_grant_journal_id"):
            pg.issue_recovery_grant(app, w_reg, journal_id="jg-ok",
                                    apply_approval=pg.build_apply_challenge(app, nonce="p3-retry", now=_NOW),
                                    channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW,
                                    consumed_nonces=dup_nonces)
        assert not dup_nonces

    # D-P2-1: independent 1024/1025 caps BEFORE element iteration/sorting (sentinel after index 1024).
    rd_1024 = tuple(kern.ResourceDigest(f"f:{i}", _D1) for i in range(1024))
    tf_1024 = tuple(ka.TargetFile("/repo", f"d/f{i}.md", "v:d1", "v:f1", _D1, True) for i in range(1024))
    g1024 = pg.RecoveryGrant("jg-1024", "p1", "s1", ka.ApprovalAction.APPLY, 2, ka.RecoveryScope.CONTINUE,
                             "st-1", "dan", 1, rd_1024, tf_1024, "apply-rcpt-1")
    with pytest.raises(BrainError, match="closure limit exceeded"):
        dataclasses.replace(g1024, resource_digests=(*rd_1024, cast(kern.ResourceDigest, "bad-sentinel")))
    with pytest.raises(BrainError, match="closure limit exceeded"):
        dataclasses.replace(g1024, target_files=(*tf_1024, cast(ka.TargetFile, "bad-sentinel")))
    pol_g = pg.PolicySnapshot("st-1", "dan", "repo-1", 2, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                              active_recovery_grants=tuple(dataclasses.replace(g1024, journal_id=f"j-{i}")
                                                           for i in range(1024)))
    with pytest.raises(BrainError):
        dataclasses.replace(pol_g, active_recovery_grants=(*pol_g.active_recovery_grants, cast(Any, "bad-sentinel")))
    # D-P2-1: 1023 vs 1024 on live drift & C6 text-only bypass; D-P2-4: isolated E2E grant_active=False vs stale gen.
    w1023, r1023 = _c6_world_and_req(extra_res=rd_1024[:1023])
    txt_sk = pg.SkillRevisionSpec("sk-txt", 0, 1, _D1, resource_digests=rd_1024[:1023],
                                  target_scope=pg.ProposalScope.PROJECT)
    txt_req = dataclasses.replace(r1023, skill=txt_sk)
    assert pg.evaluate_proposal_generation(txt_req, w1023, now=_NOW)[0].outcome is (
        pg.EligibilityOutcome.BYPASS_NO_PROPOSAL)
    dec_txt_no, _, ph_txt_no = pg.evaluate_proposal_generation(
        dataclasses.replace(txt_req, skill=dataclasses.replace(txt_sk, resource_digests=rd_1024)),
        dataclasses.replace(w1023, skill_resource_digests=rd_1024), now=_NOW)
    assert not dec_txt_no.outcome.value.startswith("bypass") and ph_txt_no.error_reason == "resource_limit_exceeded"
    _, rec_lim, _ = pg.evaluate_proposal_generation(r1023, w1023, now=_NOW)
    assert rec_lim is not None
    w1024_drift = dataclasses.replace(w1023, skill_resource_digests=(*rd_1024[:1023], cast(Any, "bad-sentinel")))
    assert pg_drift.detect_policy_and_target_drift(rec_lim, w1024_drift)[1] == "resource_limit_exceeded"
    object.__setattr__(pol_g, "active_recovery_grants", (*pol_g.active_recovery_grants, g1024))
    assert pg_drift.validate_apply_grant_binding(
        rec_lim, dataclasses.replace(w1023, policy=pol_g), recovery_grant=g1024,
        grant_active=True, grant_trust_generation=None) == (ErrorCode.INVALID_INPUT, "recovery_grant_limit_exceeded")
    w_pub, req_pub = _c6_world_and_req(pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ProposalScope.PUBLIC)
    for kw_e2e in ({"grant_active": False}, {"grant_trust_generation": 1}):
        assert pg.evaluate_end_to_end_oracle(req_pub, w_pub, end_phase=pg.LifecyclePhase.APPLY, now=_NOW,
                                             approve_at=_NOW, **cast(Any, kw_e2e))[1][-1].error_reason == (
            "recovery_grant_inactive_or_stale")


def test_r23_cd_bidirectional_boundary_single_field_isolation() -> None:
    """D-P2-3: bidirectional D->C and C->D boundary with single-field isolation and Phase-3 completion."""
    w_pub, req_pub = _c6_world_and_req(pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ProposalScope.PUBLIC, trust_gen=1)
    _, rec_d, _ = pg.evaluate_proposal_generation(req_pub, w_pub, now=_NOW)
    assert rec_d is not None
    app_d, _ = pg.approve_proposal(rec_d, w_pub, approval=rec_d.challenge_preview,
                                   channel=ka.ApprovalChannel.SSH_SK, signer_id="sk1", now=_NOW, consumed_nonces=set())
    assert app_d is not None
    d_p3_msg = pg.build_apply_challenge(app_d, nonce="d-p3-pub", now=_NOW)
    d_done, d_fin = pg.apply_proposal(app_d, w_pub, apply_approval=d_p3_msg, apply_channel=ka.ApprovalChannel.SSH_SK,
                                      apply_signer_id="sk1", now=_NOW, consumed_nonces=set())
    assert d_done is not None and d_fin.accepted and d_fin.skill_head_updated and not d_fin.checkout_mutated

    # D -> C direction: single-field mismatches against valid Stream C SkillPublishApproval -> 0 uploads/commits.
    pol_c, cand_c, mat_c = _pb_ctx(sid="sk-c6")
    st_c = pb.stage_public_bundle([cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
                                 target_destination=_DEST, published_at=_TS)
    c_good = _sign_pub(st_c, pol_c, nonce="n-c-ok")
    for field_mut, exp_rej in (
        ({"subject_id": d_p3_msg.subject_id}, pb.RejectCode.APPROVAL_SUBJECT_MISMATCH.value),
        ({"resource_digests": d_p3_msg.resource_digests}, pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL.value),
        ({"action": ka.ApprovalAction.APPLY, "recovery_scope": ka.RecoveryScope.CONTINUE},
         pb.RejectCode.APPROVAL_INVALID.value),
    ):
        reg, commits, ls_b = [pb.ExternalPublishedRegistry(_DEST)], [], [(pol_c, pb.LockHwmState())]
        bad_apr = dataclasses.replace(c_good, message=dataclasses.replace(
            c_good.message, **cast(dict[str, Any], field_mut)))
        o_bad, d_bad = pb_app.publish_public_bundle_checked(
            st_c, export_id="exp-bad", approval=bad_apr, current_candidates=[cand_c], policy=pol_c,
            lock=pb.LockHwmState(), rights_matrix=mat_c, now=_NOW, completed_at=_TS, dispatch_now_fn=lambda: _NOW,
            emit_fn=lambda a, _reg=reg: _reg.__setitem__(0, _reg[0].record_received(a)) or True,
            on_intent_committed=lambda p, l_s, _ls=ls_b, _c=commits: (_ls.__setitem__(0, (p, l_s)), _c.append("exp-bad")
                                                                       ) and None,
            on_export_completed=lambda _p, _b: None,
            pre_emit_state_fn=lambda _ls=ls_b: (_ls[0][0], mat_c, None, _ls[0][1]))
        assert o_bad is None and d_bad.reject_code == exp_rej and not reg[0].published_bundles and not commits
    reg_ok, commits_ok, ls_ok = [pb.ExternalPublishedRegistry(_DEST)], [], [(pol_c, pb.LockHwmState())]
    o_ok, d_ok = pb_app.publish_public_bundle_checked(
        st_c, export_id="exp-ok", approval=c_good, current_candidates=[cand_c], policy=pol_c,
        lock=pb.LockHwmState(), rights_matrix=mat_c, now=_NOW, completed_at=_TS,
        emit_fn=lambda a: reg_ok.__setitem__(0, reg_ok[0].record_received(a)) or True, dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, l_s: (ls_ok.__setitem__(0, (p, l_s)), commits_ok.append("exp-ok")) and None,
        on_export_completed=lambda _p, _b: None, pre_emit_state_fn=lambda: (ls_ok[0][0], mat_c, None, ls_ok[0][1]))
    assert o_ok is not None and d_ok.outcome == "published" and len(reg_ok[0].published_bundles) == 1 and commits_ok
    # C -> D direction: Stream C approval message & single-field mutations rejected by Stream D Phase-2 & Phase-3!
    c_for_d = dataclasses.replace(c_good.message, store_id="st-1", trust_generation=1)
    d_n2, d_n3 = set(), set()
    assert not pg.approve_proposal(rec_d, w_pub, approval=c_for_d, channel=ka.ApprovalChannel.SSH_SK,
                                   signer_id="sk1", now=_NOW, consumed_nonces=d_n2)[1].accepted and not d_n2
    for c_mut in (dataclasses.replace(d_p3_msg, subject_id=c_for_d.subject_id),
                  dataclasses.replace(d_p3_msg, resource_digests=c_for_d.resource_digests),
                  dataclasses.replace(d_p3_msg, action=ka.ApprovalAction.POLICY_CHANGE)):
        res_m = pg.apply_proposal(app_d, w_pub, apply_approval=c_mut, apply_channel=ka.ApprovalChannel.SSH_SK,
                                  apply_signer_id="sk1", now=_NOW, consumed_nonces=d_n3)[1]
        assert not res_m.accepted and not res_m.skill_head_updated and not d_n3
