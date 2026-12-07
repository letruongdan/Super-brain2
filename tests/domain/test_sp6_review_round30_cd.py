"""Dedicated Round-30 regression & mutation-witness tests for Stream C, Stream D, and C <-> D boundaries."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any, cast

import pytest

from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ChangeProposal
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen import _drift as pg_drift
from superbrain.domain.improvement.proposal_gen import generator as pg_gen
from superbrain.domain.improvement.public_bundle import _reconcile as pb_rec
from superbrain.domain.improvement.public_bundle import _schema as pb_schema

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_TS, _NOW = "2026-12-06T00:00:00.000000Z", datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
_DEST = "github.com/superbrain/pub"
_SH = ka.ApprovalChannel.SSH_SK


def _pb_ctx(
    sid: str = "sk-c1", pname: str = "clean-one", body: bytes = b"# Clean\nBody.\n",
) -> tuple[
    pb.PolicyBundleState, pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], pb.MainStoreSkillSnapshot,
]:
    src_d = digest_bytes(body)
    ri = pb.SkillResourceInput("SKILL.md", body, src_d, False)
    sref = pb.SkillRef(sid, 0, 1, pb.compute_skill_source_digest((ri,)))
    lin = frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, src_d)),))
    cand = pb.SkillCandidate(
        sref, pname, "Clean skill.", "dan", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE, (ri,), lin,
    )
    rdy = pb.ResourceDistributionEntry(
        src_d, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "MIT", True, True, "sp5-1", None,
    )
    o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", frozenset({"MIT"}))
    pol = pb.PolicyBundleState(
        "st-pb", "dan", 1, o1, repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)},
    )
    return pol, cand, {src_d: rdy}, pb.MainStoreSkillSnapshot(1, {sref: cand}, {src_d: body})


def _sign_pub(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str = "n-pub") -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
        st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH,
        pol.risk_policy_version, ka.RecoveryScope.NONE, nonce, _NOW + timedelta(minutes=10),
    )
    return pb.SkillPublishApproval(
        "apr-pb", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        msg, st.manifest.target_destination, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records),
    )


def _c6_world_and_req(
    sig: pg.SignalKind = pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY,
    scope: pg.ProposalScope = pg.ProposalScope.PROJECT,
    *,
    sid: str = "sk-c6",
    trust_gen: int = 2,
    extra_res: tuple[kern.ResourceDigest, ...] = (),
) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot(
        "st-1", "dan", "repo-1", trust_gen, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
        connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),),
    )
    res = extra_res or (kern.ResourceDigest("scripts/run.py", _D1),)
    sk = pg.SkillRevisionSpec(
        sid, 0, 1, _D1, has_executable=sig is pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY,
        project_content_clean=True, resource_digests=res, target_scope=scope,
    )
    ev = tuple(
        pg.EvidenceItem(
            f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
            pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
            check_failed_before_fix=sig is not pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY,
            check_passed_after_fix=True, command_matched=True,
        )
        for i in (1, 2)
    )
    req = pg.ProposalRequest("dan", "repo-1", sig, pg.ComponentId.C6, scope, "c6 action", evidence=ev, skill=sk)
    return pg.WorldSnapshot(policy=pol, skill_resource_digests=res), req


def _stage(
    cands: list[pb.SkillCandidate], pol: pb.PolicyBundleState, lock: pb.LockHwmState,
    mat: dict[str, pb.ResourceDistributionEntry], dest: str = _DEST,
) -> pb.StagedPublicBundle:
    return pb.stage_public_bundle(
        cands, policy=pol, lock=lock, rights_matrix=mat, target_destination=dest, published_at=_TS,
    )


def test_r30_c_p1_1_restore_preserves_live_intents_and_reconcile_requires_exported() -> None:
    """C-P1-1: restore preserves live intents, detects conflicts, requires observed manifest for EXPORTED."""
    p0, c1, m1, _ = _pb_ctx("sk-1", "skill-one", b"# One\n")
    st1 = _stage([c1], p0, pb.LockHwmState(), m1)
    h1: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out1 = pb.publish_approved_bundle(
        st1, export_id="exp-1", approval=_sign_pub(st1, p0, nonce="n1"), current_candidates=[c1], policy=p0,
        lock=pb.LockHwmState(), rights_matrix=m1, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=lambda p, lk: h1.append((p, lk)), on_export_completed=lambda _p, _b: None,
        archive_check_fn=lambda _a: None, pre_emit_state_fn=lambda: (h1[-1][0], m1, None, h1[-1][1]),
        dispatch_now_fn=lambda: _NOW)
    p1, l1 = out1.policy, out1.lock
    _, c2, m2, _ = _pb_ctx("sk-2", "skill-two", b"# Two\n")
    st2 = _stage([c2], p1, l1, m2)
    h2: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out2 = pb.publish_approved_bundle(
        st2, export_id="exp-2", approval=_sign_pub(st2, p1, nonce="n2"), current_candidates=[c2], policy=p1, lock=l1,
        rights_matrix=m2, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=lambda p, lk: h2.append((p, lk)), on_export_completed=lambda _p, _b: None,
        archive_check_fn=lambda _a: None, pre_emit_state_fn=lambda: (h2[-1][0], m2, None, h2[-1][1]),
        dispatch_now_fn=lambda: _NOW)
    p2, l2 = pb.quarantine_digest(out2.policy, _D3), out2.lock
    rp1, rl1 = pb.restore_policy_store(p2, l2, p1)
    rp2, _ = pb.restore_policy_store(rp1, rl1, p1)
    assert rp1.reconciliation_required and {"exp-1", "exp-2"} == set(rp1.export_intents) == set(rp2.export_intents)
    assert _D3 in rp1.quarantined_digests and rp1.next_bundle_sequence >= 3

    bad_d = dataclasses.replace(p2.export_intents["exp-2"], destination="github.com/o/d")
    p_bad_int = {**p1.export_intents, "exp-2": bad_d}
    with pytest.raises(BrainError, match="conflicting export_intents payload"):
        pb.restore_policy_store(p2, l2, dataclasses.replace(p1, export_intents=p_bad_int))

    sub_m = pb.reconcile_subject_id(
        store_id=rp1.store_id, trust_generation=rp1.trust_generation, observed_manifests=[st1.manifest],
        repo_policies=rp1.repo_policies, o1_policy=rp1.o1_policy,
    )
    msg_m = ka.ApprovalMessage(
        rp1.store_id, rp1.owner_id, rp1.trust_generation, ka.ApprovalAction.POLICY_CHANGE, sub_m, 1,
        (kern.ResourceDigest("rec", _D1),), (), ka.RiskLevel.HIGH, rp1.risk_policy_version,
        ka.RecoveryScope.NONE, "nr-m", _NOW + timedelta(minutes=10),
    )
    with pytest.raises(BrainError, match="reconciliation missing observed manifest for exported sequence"):
        pb.reconcile_policy_exports(
            rp1, rl1, observed_manifests=[st1.manifest], approval=msg_m,
            channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW,
        )

    p_m2 = pb.publish_approved_bundle(
        st2, export_id="exp-2m", approval=_sign_pub(st2, p1, nonce="n2m"), current_candidates=[c2], policy=p1,
        lock=l1, rights_matrix=m2, now=_NOW, completed_at=_TS, emit_fn=None, on_intent_committed=lambda _p, _l: None,
    ).policy
    rm, rlm = pb.restore_policy_store(p_m2, pb.LockHwmState(1, 2), p1)
    assert rm.export_intents["exp-2m"].status is pb.ExportIntentStatus.MAYBE_EXPORTED
    rec_in, _, _ = pb_rec.collect_manifest_reconciliation(
        observed_manifests=[st1.manifest, st2.manifest], existing_intents=rm.export_intents,
        existing_rev_public_ids=rm.revoked_public_ids, expected_hwm=rlm.export_sequence_hwm, known_records=(),
    )
    assert rec_in["exp-2m"].status is pb.ExportIntentStatus.EXPORTED and _D3 in rp1.quarantined_digests
    with pytest.raises(BrainError, match="unemitted sequence conflicts"):
        pb_rec.collect_manifest_reconciliation(
            observed_manifests=[st1.manifest], existing_intents=rm.export_intents,
            existing_rev_public_ids={}, expected_hwm=2, known_records=(), unemitted_sequences=(2,),
        )


def test_r30_c_p1_2_snapshot_immutability_and_post_commit_pre_emit_reverify() -> None:
    """C-P1-2: MappingProxyType snapshots, frozen rights_matrix, and post-commit/pre-emit re-verification."""
    pol, cand, mat, main = _pb_ctx()
    assert isinstance(pol.repo_policies, MappingProxyType) and isinstance(main.skills, MappingProxyType)
    with pytest.raises(TypeError):
        cast(Any, pol.repo_policies)["repo-x"] = pb.RepoExportPolicy("repo-x", "dan", True, True)
    with pytest.raises(TypeError):
        cast(Any, main.blob_bytes)[_D1] = b"tamper"

    st = _stage([cand], pol, pb.LockHwmState(), mat)
    mut_mat, src_d = dict(mat), next(iter(mat))
    no_r = pb.RepoExportPolicy("repo-1", "dan", False, False)
    unres_o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.UNRESOLVED, None)
    mit_o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "MIT", frozenset({"MIT"}))
    for label, pre_state in (
        ("rev", lambda p, lk: (pb.revoke_skill_id(p, "sk-c1", revoked_at=_TS), mat, main, lk)),
        ("repo", lambda p, lk: (dataclasses.replace(p, repo_policies={"repo-1": no_r}), mat, main, lk)),
        ("o1_u", lambda p, lk: (dataclasses.replace(p, o1_policy=unres_o1), mat, main, lk)),
        ("o1_c", lambda p, lk: (dataclasses.replace(p, o1_policy=mit_o1), mat, main, lk)),
        ("cas", lambda p, lk: (p, mat, pb.MainStoreSkillSnapshot(2, {}, {}), lk)),
        ("seq", lambda p, lk: (dataclasses.replace(p, next_bundle_sequence=1), mat, main, lk)),
        ("rgt", lambda p, lk: (p, {src_d: dataclasses.replace(mat[src_d], redistribution_permitted=False)}, main, lk)),
    ):
        emits: list[int] = []
        holder: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
        out, dto = pb_app.publish_public_bundle_checked(
            st, export_id=f"exp-{label}", approval=_sign_pub(st, pol, nonce=f"n-{label}"), current_candidates=[cand],
            policy=pol, lock=pb.LockHwmState(), rights_matrix=mut_mat, now=_NOW, completed_at=_TS, main_store=main,
            emit_fn=lambda _a, _e=emits: _e.append(1) or True, dispatch_now_fn=lambda: _NOW,
            on_intent_committed=lambda p_i, l_i, _h=holder: _h.append((p_i, l_i)),
            on_export_completed=lambda _p, _b: None,
            pre_emit_state_fn=lambda _fn=pre_state, _h=holder: _fn(*_h[-1]),
        )
        assert not emits and out is not None and not out.completed and dto.outcome == "intent_committed_unemitted"

    mut_mat.clear()
    ok_h: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    ok_emits: list[int] = []
    def _ok_emit(_a: pb.PublicBundleArchive) -> bool: return ok_emits.append(1) or True
    out_ok, dto_ok = pb_app.publish_public_bundle_checked(
        st, export_id="exp-ok", approval=_sign_pub(st, pol, nonce="n-ok"), current_candidates=[cand],
        policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
        emit_fn=_ok_emit, on_intent_committed=lambda p_i, l_i: ok_h.append((p_i, l_i)),
        on_export_completed=lambda _p, _b: None, dispatch_now_fn=lambda: _NOW,
        pre_emit_state_fn=lambda: (ok_h[-1][0], mat, main, ok_h[-1][1]))
    assert len(ok_emits) == 1 and out_ok is not None and out_ok.completed and dto_ok.outcome == "published"


def test_r30_c_p2_1_rejected_destination_scrubs_batch_forbidden_tokens() -> None:
    """C-P2-1: rejected staging & publish transport error scrub batch forbidden tokens from destination."""
    pol, c_sec, mat, _ = _pb_ctx("toksecret42", "sec-name", b"# Body\n")
    c_rev = dataclasses.replace(c_sec, lifecycle_state=pb.SkillLifecycleState.REVOKED)
    sec_dest = "github.com/org/toksecret42/repo"
    st_none, dto_rej = pb_app.stage_public_bundle_for_approval(
        [c_rev], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=sec_dest, published_at=_TS,
    )
    assert st_none is None and dto_rej.outcome == "rejected" and dto_rej.destination is None

    p_ok, c_ok, m_ok, _ = _pb_ctx("sk-clean-p2", "clean-nm", b"# Clean\n")
    st_pub = _stage([c_ok], p_ok, pb.LockHwmState(), m_ok, sec_dest)
    _, dto_pre = pb_app.publish_public_bundle_checked(
        st_pub, export_id="exp-toksecret42", approval=_sign_pub(st_pub, p_ok), current_candidates=[c_ok, c_sec],
        policy=p_ok, lock=pb.LockHwmState(), rights_matrix=m_ok, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: True, dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda _p, _l: None,
        pre_emit_state_fn=lambda: (p_ok, m_ok, None, pb.LockHwmState()))
    assert dto_pre.destination is None and dto_pre.reject_code == pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL.value
    st_cln = _stage([c_sec], p_ok, pb.LockHwmState(), mat)
    hc = [(p_ok, pb.LockHwmState())]
    _, dto_err = pb_app.publish_public_bundle_checked(
        st_cln, export_id="exp-toksecret42", approval=_sign_pub(st_cln, p_ok), current_candidates=[c_sec],
        policy=p_ok, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
        emit_fn=lambda _a: (_ for _ in ()).throw(TimeoutError("net")), dispatch_now_fn=lambda: _NOW,
        on_intent_committed=lambda p, l_s: hc.__setitem__(0, (p, l_s)),
        pre_emit_state_fn=lambda: (hc[0][0], mat, None, hc[0][1]))
    assert dto_err.export_id == "<redacted>" and dto_err.outcome == "maybe_exported_after_crash"
    dto_clean = pb_app.stage_public_bundle_for_approval(
        [c_rev], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=_DEST, published_at=_TS,
    )[1]
    assert dto_clean.destination == _DEST


def test_r30_c_p2_2_hook_callability_naive_expiry_schema_and_pre_traversal_caps() -> None:
    """C-P2-2: upfront hook callability, aware expiry, non-bytes filter, strict schema int, str tokens, caps."""
    pol, cand, mat, _ = _pb_ctx()
    st = _stage([cand], pol, pb.LockHwmState(), mat)
    apr = _sign_pub(st, pol)
    for bad_kw in ({"emit_fn": "not-call"}, {"archive_check_fn": 123}, {"pre_emit_state_fn": "nope"}):
        with pytest.raises(BrainError, match="callable"):
            pb.publish_approved_bundle(
                st, export_id="e-hook", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
                rights_matrix=mat, now=_NOW, completed_at=_TS,
                on_intent_committed=lambda _p, _l: None, **cast(Any, bad_kw),
            )
    with pytest.raises(BrainError, match="invalid publish input"):
        pb_app.publish_public_bundle_checked(
            st, export_id="e-hf", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
            rights_matrix=mat, now=_NOW, completed_at=_TS, pre_emit_state_fn=cast(Any, "bad"),
        )
    naive_m = dataclasses.replace(apr.message)
    object.__setattr__(naive_m, "expires_at", datetime(2026, 12, 6, 1, 0))
    naive_apr = dataclasses.replace(apr, message=naive_m)
    with pytest.raises(BrainError, match="approval.expires_at"):
        pb.verify_pre_publish(
            st, approval=naive_apr, current_candidates=[cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW,
        )
    with pytest.raises((BrainError, pb.PublicBundleError)):
        pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=_DEST, published_at=_TS, filter_fn=cast(Any, lambda _b, _p: "str"),
        )
    for bad_ver in (2.0, True):
        with pytest.raises(BrainError):
            pb.LockHwmState(schema_version=cast(int, bad_ver))
        with pytest.raises(BrainError):
            pb.PolicyBundleState("st", "dan", 1, pol.o1_policy, schema_version=cast(int, bad_ver))
    with pytest.raises(BrainError):
        v1_pol: dict[str, object] = {
            "store_id": "s", "owner_id": "dan", "trust_generation": 1,
            "o1_policy": pol.o1_policy, "schema_version": 1.0,
        }
        pb_schema.migrate_v1_store_state(v1_pol, {"trust_generation_hwm": 1, "schema_version": 1})
    for bad_tok in ("secret", {"a": "b"}, ("ok", "\ud800")):
        with pytest.raises(BrainError):
            pb.scan_for_internal_leaks({"k": "v"}, forbidden_tokens=cast(Any, bad_tok))
    too_many = tuple([cand] * pb.MAX_BUNDLE_SKILLS + [cast(Any, "bad-sentinel")])
    with pytest.raises(pb.PublicBundleError, match="invalid_scope"):
        pb.stage_public_bundle(too_many, policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                               target_destination=_DEST, published_at=_TS)
    with pytest.raises(pb.PublicBundleError, match="invalid_scope"):
        pb.verify_pre_publish(st, approval=apr, current_candidates=too_many, policy=pol,
                              lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW)
    bad_cand = dataclasses.replace(cand)
    object.__setattr__(bad_cand, "summary", "bad \ud800 summary")
    rdy = pb_app.inspect_public_bundle_readiness(
        [bad_cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=_DEST, published_at=_TS,
    )
    assert not rdy.ready_for_staging and not any("\ud800" in str(x) for x in rdy.blocked_skills)
    bad_struct = dataclasses.replace(cand)
    object.__setattr__(bad_struct, "lineage", "not-frozenset")
    with pytest.raises(BrainError, match="invalid candidate structure"):
        pb_app.inspect_public_bundle_readiness([bad_struct], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                              target_destination=_DEST, published_at=_TS)


def test_r30_c_p2_3_non_empty_resources_enforced_across_models_and_lifecycle() -> None:
    """C-P2-3: empty resources/resource_mappings fail closed on manifest entries, records, and bundles."""
    pol, cand, mat, _ = _pb_ctx()
    st = _stage([cand], pol, pb.LockHwmState(), mat)
    rec0 = st.skill_records[0]
    with pytest.raises(BrainError):
        pb.PublicManifestSkillEntry(rec0.public_id, "clean", "MIT", ())
    with pytest.raises(BrainError):
        pb.ExportedSkillRecord(rec0.source_skill_ref, rec0.public_id, ())
    bad_entry = object.__new__(pb.PublicManifestSkillEntry)
    object.__setattr__(bad_entry, "public_id", rec0.public_id)
    object.__setattr__(bad_entry, "summary", "clean")
    object.__setattr__(bad_entry, "license_spdx", "MIT")
    object.__setattr__(bad_entry, "resources", ())
    with pytest.raises(BrainError):
        pb.PublicBundleManifest(1, _TS, _DEST, "Apache-2.0", (bad_entry,), ())
    assert len(st.manifest.skills[0].resources) == 1 and len(rec0.resource_mappings) == 1


def test_r30_d_p1_1_phase2_challenge_match_and_preserved_preview() -> None:
    """D-P1-1: Phase-2 approve rejects nonce/expiry drift, preserves preview, isolates proposals."""
    w1, req1 = _c6_world_and_req(sid="sk-p1")
    w2, req2 = _c6_world_and_req(sid="sk-p2")
    _, r1, _ = pg.evaluate_proposal_generation(req1, w1, now=_NOW)
    _, r2, _ = pg.evaluate_proposal_generation(req2, w2, now=_NOW)
    assert r1 is not None and r2 is not None
    nonces: set[str] = set()
    for bad_msg in (
        dataclasses.replace(r1.challenge_preview, nonce="other-n"),
        dataclasses.replace(r1.challenge_preview, expires_at=_NOW + timedelta(minutes=99)),
        r2.challenge_preview,
    ):
        res_bad = pg.approve_proposal(
            r1, w1, approval=bad_msg, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces,
        )
        assert res_bad[1].error_reason == "approval_message_subject_mismatch"
    assert not nonces
    a1, out1 = pg.approve_proposal(
        r1, w1, approval=r1.challenge_preview, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces,
    )
    assert out1.accepted and a1 is not None and a1.challenge_preview == r1.challenge_preview
    assert r1.challenge_preview.nonce in nonces


def test_r30_d_p1_2_recovery_grant_capacity_checked_before_nonce_burn() -> None:
    """D-P1-2: 1024 active recovery grants reject BEFORE burning nonce; freeing 1 slot allows same nonce retry."""
    w, req = _c6_world_and_req()
    _, rec, _ = pg.evaluate_proposal_generation(req, w, now=_NOW)
    assert rec is not None
    app, _ = pg.approve_proposal(
        rec, w, approval=rec.challenge_preview, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=set(),
    )
    assert app is not None
    tf = app.change_proposal.to_target_files() if app.change_proposal is not None else ()
    g0 = pg.RecoveryGrant(
        "j-0", app.proposal_id, app.subject_id, app.approval_action, app.pinned_policy.trust_generation,
        ka.RecoveryScope.CONTINUE, "st-1", "dan", 1, app.resource_digests, tf, app.approval_receipt_id or "rcpt",
    )
    grants_1023 = tuple(dataclasses.replace(g0, journal_id=f"j-{i}") for i in range(1023))
    grants_full = (*grants_1023, dataclasses.replace(g0, journal_id="j-full"))
    w_full = dataclasses.replace(w, policy=dataclasses.replace(w.policy, active_recovery_grants=grants_full))
    p3 = pg.build_apply_challenge(app, nonce="p3-cap-n", now=_NOW)
    nonces: set[str] = set()
    with pytest.raises(BrainError, match="recovery_grant_limit_exceeded"):
        pg.issue_recovery_grant(
            app, w_full, journal_id="j-new", apply_approval=p3,
            channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces,
        )
    assert not nonces

    w_1023 = dataclasses.replace(w, policy=dataclasses.replace(w.policy, active_recovery_grants=grants_1023))
    issued = pg.issue_recovery_grant(
        app, w_1023, journal_id="j-new", apply_approval=p3,
        channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces,
    )
    assert issued.journal_id == "j-new" and p3.nonce in nonces


def test_r30_d_p2_2_pre_traversal_caps_and_strict_approval_channel_type() -> None:
    """D-P2-2: pre-traversal caps before iterating/indexing; strict ApprovalChannel/ApprovalMessage checks."""
    rd1024 = tuple(kern.ResourceDigest(f"f:{i}", _D1) for i in range(1024))
    with pytest.raises(BrainError, match="resource_limit_exceeded"):
        pg.SkillRevisionSpec(
            "sk-cap", 0, 1, _D1, resource_digests=(*rd1024, cast(Any, "bad-sentinel")),
            target_scope=pg.ProposalScope.PROJECT,
        )
    w, req = _c6_world_and_req()
    w_big = dataclasses.replace(w, targets=tuple([cast(Any, "bad")] * 2049))
    assert pg_gen._check_targets_at_generation((), [], w_big) == (ErrorCode.INVALID_INPUT, "target_limit_exceeded")

    _, rec, _ = pg.evaluate_proposal_generation(req, w, now=_NOW)
    assert rec is not None
    cp_big = dataclasses.replace(rec.challenge_preview, resource_digests=rd1024)
    fake_cp = object.__new__(ChangeProposal)
    object.__setattr__(fake_cp, "targets", tuple([cast(Any, "bad-sentinel")] * 1025))
    bad_rec = dataclasses.replace(rec, change_proposal=fake_cp)
    assert not pg_drift.matches_approval_message(
        bad_rec, w, cp_big, expected_action=rec.approval_action, expected_trust_generation=2,
    )
    with pytest.raises(BrainError):
        pg.approve_proposal(
            rec, w, approval=rec.challenge_preview, channel=cast(Any, "ssh_sk"),
            signer_id="s1", now=_NOW, consumed_nonces=set(),
        )
    app, _ = pg.approve_proposal(
        rec, w, approval=rec.challenge_preview, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=set(),
    )
    assert app is not None
    p3 = pg.build_apply_challenge(app, nonce="p3-chk", now=_NOW)
    with pytest.raises(BrainError, match="invalid channel"):
        pg_drift.verify_apply_approval(app, w, apply_approval=p3, channel=cast(Any, "ssh_sk"), signer_id="s1",
                                       now=_NOW, consumed_nonces=set(), allowed=(_SH,))


def test_r30_cd_bidirectional_boundary_phase2_phase3_and_grant_matrix() -> None:
    """C-P2-4 / D-P2-3: full isolated C <-> D matrix across Phase 2, Phase 3 direct apply, and grant issuance."""
    w_pub, req_pub = _c6_world_and_req(pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ProposalScope.PUBLIC, trust_gen=1)
    _, rec_d, _ = pg.evaluate_proposal_generation(req_pub, w_pub, now=_NOW)
    assert rec_d is not None
    app_d, _ = pg.approve_proposal(
        rec_d, w_pub, approval=rec_d.challenge_preview, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=set(),
    )
    assert app_d is not None
    p3_d = pg.build_apply_challenge(app_d, nonce="p3-cd", now=_NOW)

    pol_c, cand_c, mat_c, _ = _pb_ctx("sk-c6", "clean-c6")
    st_c = _stage([cand_c], pol_c, pb.LockHwmState(), mat_c)
    c_apr = _sign_pub(st_c, pol_c)

    mut_cases: tuple[tuple[dict[str, Any], str], ...] = (
        ({"subject_id": p3_d.subject_id}, pb.RejectCode.APPROVAL_SUBJECT_MISMATCH.value),
        ({"resource_digests": p3_d.resource_digests}, pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL.value),
        ({"action": ka.ApprovalAction.APPLY, "recovery_scope": ka.RecoveryScope.CONTINUE},
         pb.RejectCode.APPROVAL_INVALID.value),
    )
    for fmut, code in mut_cases:
        emits: list[int] = []
        commits: list[int] = []
        mut_apr = dataclasses.replace(c_apr, message=dataclasses.replace(c_apr.message, **fmut))
        o_m, d_m = pb_app.publish_public_bundle_checked(
            st_c, export_id="exp-m", approval=mut_apr, current_candidates=[cand_c], policy=pol_c,
            lock=pb.LockHwmState(), rights_matrix=mat_c, now=_NOW, completed_at=_TS,
            emit_fn=lambda _a, _e=emits: _e.append(1) or True, dispatch_now_fn=lambda: _NOW,
            on_intent_committed=lambda _p, _l, _c=commits: _c.append(1) and None,
            pre_emit_state_fn=lambda: (pol_c, mat_c, None, pb.LockHwmState()))
        assert o_m is None and d_m.reject_code == code and not emits and not commits

    c_msg_d = dataclasses.replace(c_apr.message, store_id="st-1", trust_generation=1)
    n2: set[str] = set()
    n3: set[str] = set()
    ng: set[str] = set()
    p2_bad = pg.approve_proposal(
        rec_d, w_pub, approval=c_msg_d, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=n2,
    )
    assert not p2_bad[1].accepted and not n2
    for bad_m in (
        c_msg_d,
        dataclasses.replace(p3_d, subject_id=c_msg_d.subject_id),
        dataclasses.replace(p3_d, resource_digests=c_msg_d.resource_digests),
        dataclasses.replace(p3_d, action=ka.ApprovalAction.POLICY_CHANGE, recovery_scope=ka.RecoveryScope.NONE),
    ):
        _, out3 = pg.apply_proposal(
            app_d, w_pub, apply_approval=bad_m, apply_channel=_SH, apply_signer_id="s1", now=_NOW, consumed_nonces=n3,
        )
        assert not out3.accepted and not out3.skill_head_updated and not n3
        with pytest.raises(BrainError):
            pg.issue_recovery_grant(
                app_d, w_pub, journal_id="jg-bad", apply_approval=bad_m,
                channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=ng,
            )
        assert not ng

    done_d, out_d = pg.apply_proposal(
        app_d, w_pub, apply_approval=p3_d, apply_channel=_SH, apply_signer_id="s1", now=_NOW, consumed_nonces=n3,
    )
    assert done_d is not None and out_d.accepted and out_d.skill_head_updated and p3_d.nonce in n3
    live_ok = [(pol_c, pb.LockHwmState())]
    o_ok, d_ok = pb_app.publish_public_bundle_checked(
        st_c, export_id="exp-ok", approval=c_apr, current_candidates=[cand_c], policy=pol_c, lock=pb.LockHwmState(),
        rights_matrix=mat_c, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        on_intent_committed=lambda p, l_s: live_ok.__setitem__(0, (p, l_s)), on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (live_ok[0][0], mat_c, None, live_ok[0][1]), dispatch_now_fn=lambda: _NOW)
    assert o_ok is not None and d_ok.outcome == "published"
