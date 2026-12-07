"""Dedicated Round-33 regression & witness tests for Stream C (C1/C2 P1 & P2 findings)."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import LineageRef, ObjectRef, ResourceDigest
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.public_bundle import _guards as pb_guards
from superbrain.domain.improvement.public_bundle import _publish_verify as pb_pv

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_TS0 = "2026-12-06T00:00:00.000000Z"
_TS1 = "2026-12-06T00:00:10.000000Z"
_NOW = datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
_DEST = "github.com/superbrain/pub"
_FX = Path(__file__).resolve().parents[1] / "fixtures" / "sp6" / "public_bundle" / "manifest_and_rights_cases.json"


def _mk_cand(sid: str = "sk-c", pname: str = "clean-c", *, owner: str = "dan",
             extra_res: tuple[tuple[str, bytes], ...] = (), tok: str = "") -> tuple[
                 pb.SkillCandidate, dict[str, pb.ResourceDistributionEntry], pb.MainStoreSkillSnapshot]:
    b0 = b"# Clean\nSafe body.\n"
    d0 = digest_bytes(b0)
    ris = [pb.SkillResourceInput("SKILL.md", b0, d0, False)]
    rmap = {d0: pb.ResourceDistributionEntry(
        d0, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "MIT", True, True, "sp5-0", None)}
    bmap = {d0: b0}
    for rel, raw in extra_res:
        dg = digest_bytes(raw)
        ris.append(pb.SkillResourceInput(rel, raw, dg, False))
        rmap[dg] = pb.ResourceDistributionEntry(
            dg, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "MIT", True, True, f"sp5-{rel}", None)
        bmap[dg] = raw
    rit = tuple(ris)
    sref = pb.SkillRef(sid, 0, 1, pb.compute_skill_source_digest(rit))
    lin = frozenset((LineageRef(owner, "repo-1", ObjectRef("skill_blob", "obj-1", 1, d0)),))
    toks = (tok,) if tok else ()
    cand = pb.SkillCandidate(
        sref, pname, "Clean summary.", owner, pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE,
        rit, lin, internal_forbidden_tokens=toks,
    )
    return cand, rmap, pb.MainStoreSkillSnapshot(1, {sref: cand}, bmap)


def _mk_pol(owner: str = "dan") -> pb.PolicyBundleState:
    o1 = pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0", frozenset({"MIT"}))
    return pb.PolicyBundleState("st-c", owner, 1, o1, repo_policies={
        "repo-1": pb.RepoExportPolicy("repo-1", owner, True, True),
    })


def _sign(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, *, nonce: str = "n-1",
          delta_s: int = 600) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        pol.store_id, pol.owner_id, pol.trust_generation, ka.ApprovalAction.SKILL_PUBLISH,
        st.approval_subject_id, 1, st.approval_resource_digests, (), ka.RiskLevel.HIGH,
        pol.risk_policy_version, ka.RecoveryScope.NONE, nonce, _NOW + timedelta(seconds=delta_s),
    )
    return pb.SkillPublishApproval(
        "apr-c", pol.owner_id, ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        msg, st.manifest.target_destination, st.manifest_digest, dict(st.filtered_bytes_by_path),
        tuple(r.source_skill_ref for r in st.skill_records),
    )


def test_r33_c_dispatch_clock_cas_false_and_deep_monotonic() -> None:
    """C1/C2/D P1-1..P1-3: mandatory clock, drift inside clock, CAS False, deep monotonic, post-emit refresh."""
    pol = _mk_pol()
    cand, mat, main = _mk_cand()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS0, main_store=main)
    apr = _sign(st, pol)

    # 1. dispatch_now_fn required whenever emit_fn is given (domain + facade); expiry & drift inside clock -> 0 emit.
    with pytest.raises(BrainError, match="dispatch_now_fn required before emit_fn"):
        pb.publish_approved_bundle(
            st, export_id="e-noclk", approval=apr, current_candidates=[cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main,
            emit_fn=lambda _a: True, on_intent_committed=lambda _p, _l: None,
            archive_check_fn=lambda _a: None, pre_emit_state_fn=lambda: (pol, mat, main, pb.LockHwmState()),
        )
    out_nc, dto_nc = pb_app.publish_public_bundle_checked(
        st, export_id="e-fnc", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main, emit_fn=lambda _a: True,
        on_intent_committed=lambda _p, _l: None, pre_emit_state_fn=lambda: (pol, mat, main, pb.LockHwmState()),
    )
    assert out_nc is None and dto_nc.error_code == "policy_unavailable"

    emitted: list[int] = []
    live: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _on_c1(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        live.append((p, lk))
    def _tick_drift() -> datetime:
        live[-1] = (live[-1][0], dataclasses.replace(live[-1][1], reconciliation_required=True))
        return _NOW + timedelta(seconds=1)
    def _emit_1(_a: pb.PublicBundleArchive) -> bool:
        emitted.append(1)
        return True

    out_clk, dto_clk = pb_app.publish_public_bundle_checked(
        st, export_id="e-cd", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main,
        emit_fn=_emit_1, on_intent_committed=_on_c1,
        pre_emit_state_fn=lambda: (live[-1][0], mat, main, live[-1][1]), dispatch_now_fn=_tick_drift,
    )
    assert not emitted and out_clk is not None and dto_clk.reject_code == "reconciliation_required"

    # Direct domain dispatch_now_fn check + post-clock main_store epoch TOCTOU drift (lines 302, 320).
    p_int_c, l_int_c = pb.commit_export_intent(
        pol, pb.LockHwmState(), export_id="e-dom", manifest=st.manifest, skills=st.skill_records, nonce="n-dom",
    )
    with pytest.raises(BrainError, match="dispatch_now_fn required before emit_fn"):
        pb_pv.verify_post_commit_dispatch(
            st, export_id="e-dom", approval=apr, current_candidates=[cand], p_intent=p_int_c, lock_after=l_int_c,
            filter_fn=lambda b, _r: b, main_store=main, archive_check_fn=lambda _a: None,
            pre_emit_state_fn=lambda: (p_int_c, mat, main, l_int_c),
            src_digest_fn=pb.compute_skill_source_digest, dispatch_now_fn=None,
        )
    live_m: list[tuple[pb.PolicyBundleState, pb.LockHwmState, pb.MainStoreSkillSnapshot]] = []
    def _tick_main() -> datetime:
        p, lk, mc = live_m[-1]
        live_m[-1] = (p, lk, pb.MainStoreSkillSnapshot(mc.restore_epoch + 1, mc.skills, mc.blob_bytes))
        return _NOW
    out_tm, dto_tm = pb_app.publish_public_bundle_checked(
        st, export_id="e-tm", approval=_sign(st, pol, nonce="n-tm"), current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main,
        emit_fn=_emit_1, on_intent_committed=lambda p, lk: live_m.append((p, lk, main)),
        pre_emit_state_fn=lambda: (live_m[-1][0], mat, live_m[-1][2], live_m[-1][1]), dispatch_now_fn=_tick_main,
    )
    assert not emitted and out_tm is not None and dto_tm.reject_code == "approval_invalid"

    # At exact expires_at (now == expires_at -> expired).
    live2: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _on_c2(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        live2.append((p, lk))
    out_exp, dto_exp = pb_app.publish_public_bundle_checked(
        st, export_id="e-ex", approval=_sign(st, pol, nonce="n-ex", delta_s=5), current_candidates=[cand],
        policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main,
        emit_fn=_emit_1, on_intent_committed=_on_c2,
        pre_emit_state_fn=lambda: (live2[-1][0], mat, main, live2[-1][1]),
        dispatch_now_fn=lambda: apr.message.expires_at,
    )
    assert not emitted and out_exp is not None and dto_exp.reject_code == "approval_expired"

    # 2. CAS returning False or non-bool must keep completed=False and NOT report published.
    persisted: list[pb.PolicyBundleState] = []
    live3: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _commit3(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        persisted.append(p)
        live3.append((p, lk))
    def _emit_3(_a: pb.PublicBundleArchive, _dst: list[int]) -> bool:
        _dst.append(1)
        return True
    for cas_ret in (False, "yes"):
        em3: list[int] = []
        live3.clear()
        def _cas_fn(_p: pb.PolicyBundleState, _b: pb.PolicyBundleState, _r: Any = cas_ret) -> bool | None:
            return cast(bool | None, _r)
        def _emit_cur(a: pb.PublicBundleArchive, _e: list[int] = em3) -> bool:
            return _emit_3(a, _e)
        out_f, dto_f = pb_app.publish_public_bundle_checked(
            st, export_id=f"e-cas-{cas_ret}", approval=_sign(st, pol, nonce=f"nc-{cas_ret}"),
            current_candidates=[cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            now=_NOW, completed_at=_TS1, main_store=main,
            emit_fn=_emit_cur, on_intent_committed=_commit3,
            on_export_completed=_cas_fn,
            pre_emit_state_fn=lambda: (live3[-1][0], mat, main, live3[-1][1]), dispatch_now_fn=lambda: _NOW,
        )
        assert len(em3) == 1 and out_f is not None and not out_f.completed and dto_f.outcome != "published"
        assert persisted[-1].export_intents[f"e-cas-{cas_ret}"].status is pb.ExportIntentStatus.MAYBE_EXPORTED

    # 3. Deep _monotonic_pol_lock rejects sibling regression, revocation value tamper, nonce drop, policy & latch clear.
    live4: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _on_c4(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        live4.append((p, lk))
    sib = pb.ExportIntentRecord(
        "sib-1", 1, _DEST, st.manifest_digest, pb.ExportIntentStatus.EXPORTED,
        st.skill_records, (), _TS0, completed_at=_TS1,
    )
    pol_sib = dataclasses.replace(
        pol, next_bundle_sequence=2, export_intents={"sib-1": sib}, used_nonces=frozenset({"old-n"}),
        revoked_skill_ids={"sk-z": (pb.RevocationReasonCode.OWNER_REVOKED, _TS0)},
        reconciliation_required=False, security_markers_unverified=False,
    )
    st_s = pb.stage_public_bundle([cand], policy=pol_sib, lock=pb.LockHwmState(export_sequence_hwm=1),
                                  rights_matrix=mat, target_destination=_DEST, published_at=_TS0, main_store=main)
    apr_s = _sign(st_s, pol_sib, nonce="n-sib")
    sib_reg = dataclasses.replace(sib, status=pb.ExportIntentStatus.MAYBE_EXPORTED, completed_at=None)
    def _mut_sib(p: pb.PolicyBundleState) -> pb.PolicyBundleState:
        return dataclasses.replace(p, export_intents={**p.export_intents, "sib-1": sib_reg})
    def _mut_rev(p: pb.PolicyBundleState) -> pb.PolicyBundleState:
        return dataclasses.replace(
            p, revoked_skill_ids={"sk-z": (pb.RevocationReasonCode.COMPONENT_RESOURCE_QUARANTINED, _TS1)})
    def _mut_nonce(p: pb.PolicyBundleState) -> pb.PolicyBundleState:
        return dataclasses.replace(p, used_nonces=frozenset())
    def _mut_repo(p: pb.PolicyBundleState) -> pb.PolicyBundleState:
        return dataclasses.replace(p, repo_policies={})
    def _mut_o1(p: pb.PolicyBundleState) -> pb.PolicyBundleState:
        return dataclasses.replace(p, o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.UNRESOLVED, None))
    mutations: tuple[Callable[[pb.PolicyBundleState], pb.PolicyBundleState], ...] = (
        _mut_sib, _mut_rev, _mut_nonce, _mut_repo, _mut_o1,
    )
    for idx, mut in enumerate(mutations):
        calls = [0]
        live4.clear()
        def _pre_mut(_m: Any = mut, _c: list[int] = calls) -> tuple[
            pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry],
            pb.MainStoreSkillSnapshot, pb.LockHwmState,
        ]:
            _c[0] += 1
            base_p, base_l = live4[-1]
            return (base_p if _c[0] <= 2 else _m(base_p)), mat, main, base_l
        out_m = pb.publish_approved_bundle(
            st_s, export_id=f"e-m{idx}", approval=apr_s, current_candidates=[cand], policy=pol_sib,
            lock=pb.LockHwmState(export_sequence_hwm=1), rights_matrix=mat, now=_NOW, completed_at=_TS1,
            main_store=main, emit_fn=lambda _a: True, on_intent_committed=_on_c4,
            on_export_completed=lambda _p, _b: True, archive_check_fn=lambda _a: None,
            pre_emit_state_fn=_pre_mut, dispatch_now_fn=lambda: _NOW,
        )
        assert not out_m.completed
    p_int_n = dataclasses.replace(
        pol_sib, next_bundle_sequence=3, used_nonces=frozenset({"old-n", "n-sib"}),
        export_intents={**pol_sib.export_intents, "e-n": dataclasses.replace(
            sib, export_id="e-n", bundle_sequence=2, status=pb.ExportIntentStatus.MAYBE_EXPORTED, completed_at=None)},
    )
    pol_no_nsib = dataclasses.replace(p_int_n, used_nonces=frozenset({"old-n"}))
    assert pb_pv._monotonic_pol_lock(
        pol_no_nsib, pb.LockHwmState(export_sequence_hwm=1), p_int_n,
        pol_no_nsib, pb.LockHwmState(export_sequence_hwm=1), export_id="e-n",
    ) is False


def test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine() -> None:
    """C1 P1-4, C2 P2-5/P2-3: multi-skill/resource permutation warm merge preserving orig created_at & diff digest."""
    cand, mat, main = _mk_cand(sid="sk-p1", pname="perm-one", extra_res=(("guide.md", b"# Guide   \nTxt\n"),))
    cand2, mat2, main2 = _mk_cand(sid="sk-p2", pname="perm-two")
    pol = _mk_pol()
    mat_all = {**mat, **mat2}
    main_all = pb.MainStoreSkillSnapshot(1, {**main.skills, **main2.skills}, {**main.blob_bytes, **main2.blob_bytes})
    def _strip_filter(raw: bytes, _rel: str) -> bytes:
        return b" ".join(raw.split())

    st = pb.stage_public_bundle(
        [cand, cand2], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat_all,
        target_destination=_DEST, published_at=_TS0, filter_fn=_strip_filter, main_store=main_all,
    )
    # Source digest of guide.md differs from stripped digest -> both tracked & quarantined distinctly.
    guide_map = next(m for sr in st.skill_records if sr.source_skill_ref == cand.skill_ref
                     for m in sr.resource_mappings if m.bundle_path.endswith("guide.md"))
    assert guide_map.source_resource_digest != guide_map.filtered_digest

    # Caller intent keeps reversed skill & resource ordering and LATER created_at than reconstructed _TS0.
    rev_skills = tuple(
        dataclasses.replace(sr, resource_mappings=tuple(reversed(sr.resource_mappings)))
        for sr in reversed(st.skill_records)
    )
    caller_intent = pb.ExportIntentRecord(
        "caller-exp", 1, _DEST, st.manifest_digest, pb.ExportIntentStatus.EXPORTED,
        rev_skills, (), _TS1, completed_at=_TS1,
    )
    lost_pol = dataclasses.replace(pol, next_bundle_sequence=2, trust_generation=2,
                                   reconciliation_required=True, export_intents={"caller-exp": caller_intent})
    sub = pb.reconcile_subject_id(
        store_id=lost_pol.store_id, trust_generation=lost_pol.trust_generation, observed_manifests=[st.manifest],
        known_records=st.skill_records, security_markers_reverified=True,
        repo_policies=lost_pol.repo_policies, o1_policy=lost_pol.o1_policy,
    )
    apr_r = ka.ApprovalMessage(
        lost_pol.store_id, lost_pol.owner_id, lost_pol.trust_generation, ka.ApprovalAction.POLICY_CHANGE, sub,
        1, (ResourceDigest("reconcile_exports", st.manifest_digest),), (), ka.RiskLevel.HIGH,
        lost_pol.risk_policy_version, ka.RecoveryScope.NONE, "nr-perm", _NOW + timedelta(seconds=300),
    )
    rec1, lrec1 = pb.reconcile_policy_exports(
        lost_pol, pb.LockHwmState(), observed_manifests=[st.manifest], approval=apr_r,
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=st.skill_records,
        security_markers_reverified=True,
    )
    assert rec1.export_intents["caller-exp"].created_at == _TS1
    # Re-reconciling again from caller_intent or rec1 stays idempotent!
    rec_pol2 = dataclasses.replace(rec1, trust_generation=3, reconciliation_required=True)
    sub2 = pb.reconcile_subject_id(
        store_id=rec_pol2.store_id, trust_generation=rec_pol2.trust_generation, observed_manifests=[st.manifest],
        known_records=st.skill_records, security_markers_reverified=True,
        repo_policies=rec_pol2.repo_policies, o1_policy=rec_pol2.o1_policy,
    )
    rec2, _ = pb.reconcile_policy_exports(
        rec_pol2, lrec1, observed_manifests=[st.manifest],
        approval=dataclasses.replace(apr_r, trust_generation=3, subject_id=sub2, nonce="nr-2"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=st.skill_records,
        security_markers_reverified=True,
    )
    assert rec2.export_intents["caller-exp"].created_at == _TS1

    empty_lost = dataclasses.replace(lost_pol, export_intents={})
    sub_e = pb.reconcile_subject_id(
        store_id=empty_lost.store_id, trust_generation=empty_lost.trust_generation, observed_manifests=[st.manifest],
        known_records=st.skill_records, security_markers_reverified=True,
        repo_policies=empty_lost.repo_policies, o1_policy=empty_lost.o1_policy)
    rec_canon, _ = pb.reconcile_policy_exports(
        empty_lost, pb.LockHwmState(), observed_manifests=[st.manifest],
        approval=dataclasses.replace(apr_r, subject_id=sub_e, nonce="nr-emp"),
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_records=st.skill_records,
        security_markers_reverified=True)
    live_caller = dataclasses.replace(lost_pol, reconciliation_required=False, used_nonces=rec_canon.used_nonces,
                                      export_intents={"caller-exp": caller_intent})
    rest_pol, _ = pb.restore_policy_store(live_caller, pb.LockHwmState(export_sequence_hwm=1), rec_canon)
    assert rest_pol.export_intents["caller-exp"].created_at == _TS1

    # Contaminating either source OR filtered digest triggers separate quarantine revocation in next manifest.
    for dig in (guide_map.source_resource_digest, guide_map.filtered_digest):
        pq = pb.quarantine_digest(rec1, dig)
        revs = pb.compute_required_revocations(pq, fallback_timestamp=_TS1)
        assert any(r.public_id == st.manifest.skills[0].public_id for r in revs)


def test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C1/C2 P1-3, P2-1..P2-4, P2-7: 7-field clear, lineage, tuple cap, bijection, upfront FilterPolicy."""
    pol = _mk_pol()
    cand, mat, main = _mk_cand(sid="sk-s7", pname="tokname", tok="secret-tok-x")
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS0, main_store=main)

    # Post-commit error BEFORE privacy verify clears all 7 fields (including approval_subject_id).
    apr = _sign(st, pol)
    live: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _on_cio(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        live.append((p, lk))
    priv_calls = [0]
    orig_assert = pb_app.assert_archive_privacy_clean
    def _boom_post(arch: pb.PublicBundleArchive, fp: FilterPolicy | None = None) -> None:
        priv_calls[0] += 1
        if priv_calls[0] >= 3:
            raise OSError("disk fail during post-commit privacy check")
        orig_assert(arch, fp)
    monkeypatch.setattr(pb_app, "assert_archive_privacy_clean", _boom_post)
    out_io, dto_io = pb_app.publish_public_bundle_checked(
        st, export_id="exp-io", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS1, main_store=main,
        emit_fn=lambda _a: True, on_intent_committed=_on_cio,
        pre_emit_state_fn=lambda: (live[-1][0], mat, main, live[-1][1]), dispatch_now_fn=lambda: _NOW,
    )
    monkeypatch.undo()
    assert out_io is not None and not dto_io.leak_scan_passed and dto_io.destination is None
    assert dto_io.bundle_sequence == 1
    assert (dto_io.destination, dto_io.manifest_digest, dto_io.archive_digest, dto_io.export_id,
            dto_io.public_skill_ids, dto_io.revoked_public_ids, dto_io.approval_subject_id) == (
        None, None, None, None, (), (), None)

    # Reconcile privacy fail clears approval_subject_id; staging batch mutation rejects destination cleanly.
    tok_clean, tok_mat, tok_main = _mk_cand(sid="sk-rec", pname="leaktok")
    st_tok = pb.stage_public_bundle([tok_clean], policy=pol, lock=pb.LockHwmState(), rights_matrix=tok_mat,
                                    target_destination=_DEST, published_at=_TS0, main_store=tok_main)
    lost = dataclasses.replace(pol, next_bundle_sequence=2, trust_generation=2, reconciliation_required=True)
    sub_tok = pb.reconcile_subject_id(
        store_id=lost.store_id, trust_generation=lost.trust_generation, observed_manifests=[st_tok.manifest],
        known_records=st_tok.skill_records, security_markers_reverified=False,
        repo_policies=lost.repo_policies, o1_policy=lost.o1_policy,
    )
    apr_tok = ka.ApprovalMessage(
        lost.store_id, lost.owner_id, lost.trust_generation, ka.ApprovalAction.POLICY_CHANGE, sub_tok, 1,
        (ResourceDigest("reconcile_exports", st_tok.manifest_digest),), (), ka.RiskLevel.HIGH,
        lost.risk_policy_version, ka.RecoveryScope.NONE, "nr-tok", _NOW + timedelta(seconds=300),
    )
    tok_cand = dataclasses.replace(tok_clean, internal_forbidden_tokens=("leaktok",))
    _, _, dto_rtok = pb_app.reconcile_public_bundle_history(
        lost, pb.LockHwmState(), observed_manifests=[st_tok.manifest], approval=apr_tok,
        channel=ka.ApprovalChannel.PASSKEY_UV, now=_NOW, known_candidates=[tok_cand],
    )
    assert not dto_rtok.leak_scan_passed and dto_rtok.approval_subject_id is None and dto_rtok.destination is None

    c_mut, m_mut, mn_mut = _mk_cand(sid="sk-mut", pname="muttok", tok="mutleak")
    batch = [c_mut]
    def _mut_filter(raw: bytes, _rel: str) -> bytes:
        batch.clear()
        return raw + b"\nmutleak\n"
    out_sm, dto_sm = pb_app.stage_public_bundle_for_approval(
        batch, policy=pol, lock=pb.LockHwmState(), rights_matrix=m_mut,
        target_destination=f"{_DEST}/mutleak", published_at=_TS0, filter_fn=_mut_filter, main_store=mn_mut,
    )
    assert out_sm is None and dto_sm.reject_code == "internal_ref_leak" and dto_sm.destination is None

    # Bad LineageRef.source rejected at constructor/stage/readiness; FilterPolicy validated before manifest traversal.
    bad_ref = LineageRef("dan", "repo-1", ObjectRef("skill_blob", "obj-1", 1, _D1))
    object.__setattr__(bad_ref, "source", "bad-src")
    with pytest.raises(BrainError, match="invalid lineage source"):
        pb.SkillCandidate(cand.skill_ref, "clean-c", "S.", "dan", pb.SkillScope.OWNER,
                          pb.SkillLifecycleState.ACTIVE, cand.resources, frozenset((bad_ref,)))
    class _FailIterTuple(Sequence[Any]):
        def __len__(self) -> int: return 257
        def __getitem__(self, i: Any) -> Any: raise AssertionError("traversed before cap")
        def __iter__(self) -> Iterator[Any]: raise AssertionError("iterated before cap")
    assert pb_app.are_observed_manifests_privacy_clean.__name__ == "are_observed_manifests_privacy_clean"
    with pytest.raises(BrainError):
        pb_app.are_observed_manifests_privacy_clean(cast(Any, _FailIterTuple()), filter_policy=cast(Any, "bad-fp"))
    with pytest.raises(BrainError, match="exceeds limit 256"):
        pb_guards.snapshot_bounded(_FailIterTuple(), 256, label="candidates")
    with pytest.raises(BrainError, match="invalid filter_policy"):
        pb_app.are_observed_manifests_privacy_clean([], filter_policy=cast(Any, "bad-fp"))
    assert pb_app.are_observed_manifests_privacy_clean([], filter_policy=FilterPolicy()) is True

    # ExternalPublishedRegistry constructor and record_received reject missing/extra/bad-digest/bad-bytes bijection.
    bad_files = (
        (),
        (*st.archive.files, pb.PublicBundleFile(
            f"skills/{st.manifest.skills[0].public_id.public_name}/extra.txt", b"extra")),
        (pb.PublicBundleFile(st.archive.files[0].bundle_path, b"# Wrong\n"),),
        (pb.PublicBundleFile(st.archive.files[0].bundle_path, b"\xff\xfe"),),
    )
    for bf in bad_files:
        bad_arch = dataclasses.replace(st.archive, files=bf)
        with pytest.raises(BrainError):
            pb.ExternalPublishedRegistry(_DEST, (bad_arch,))
        with pytest.raises(BrainError):
            pb.ExternalPublishedRegistry(_DEST).record_received(bad_arch)

    # Full open_policy_decisions parity against application constants.
    fx = json.loads(_FX.read_text(encoding="utf-8"))
    exp_rows = [d.to_dict() for d in pb_app.DEFAULT_OPEN_POLICY_DECISIONS]
    assert fx["open_policy_decisions"] == exp_rows
    # Lying _GrowSeq stops strictly at element 257 via snapshot_bounded.
    class _GrowSeq(Sequence[Any]):
        def __init__(self) -> None: self.reads = 0
        def __len__(self) -> int: return 1
        def __getitem__(self, i: Any) -> Any: raise AssertionError("indexed")
        def __iter__(self) -> Iterator[Any]:
            for _idx in range(300):
                self.reads += 1
                yield cand
    gs = _GrowSeq()
    with pytest.raises(BrainError, match="exceeds limit 256"):
        pb_guards.snapshot_bounded(gs, 256, label="candidates")
    assert gs.reads == 257

    # Positive non-empty revoked_public_ids + post-emit error preserving concurrent verified_state updates.
    c_old, m_old, mn_old = _mk_cand(sid="sk-old", pname="oldpub")
    st_old = pb.stage_public_bundle([c_old], policy=pol, lock=pb.LockHwmState(), rights_matrix=m_old,
                                    target_destination=_DEST, published_at=_TS0, main_store=mn_old)
    rec_old = pb.ExportIntentRecord("e-old", 1, _DEST, st_old.manifest_digest, pb.ExportIntentStatus.EXPORTED,
                                    st_old.skill_records, (), _TS0, completed_at=_TS1)
    pol_rv = dataclasses.replace(pol, next_bundle_sequence=2, export_intents={"e-old": rec_old},
                                 revoked_skill_ids={"sk-old": (pb.RevocationReasonCode.OWNER_REVOKED, _TS1)})
    c_new, m_new, mn_new = _mk_cand(sid="sk-new", pname="newpub")
    st_rv = pb.stage_public_bundle([c_new], policy=pol_rv, lock=pb.LockHwmState(export_sequence_hwm=1),
                                   rights_matrix=m_new, target_destination=_DEST, published_at=_TS1, main_store=mn_new)
    lrv: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out_rv, dto_rv = pb_app.publish_public_bundle_checked(
        st_rv, export_id="e-rv", approval=_sign(st_rv, pol_rv, nonce="n-rv"), current_candidates=[c_new],
        policy=pol_rv, lock=pb.LockHwmState(export_sequence_hwm=1), rights_matrix=m_new, now=_NOW,
        completed_at=_TS1, main_store=mn_new, emit_fn=lambda _a: True,
        on_intent_committed=lambda p, lk: lrv.append((p, lk)), on_export_completed=lambda _p, _b: True,
        pre_emit_state_fn=lambda: (lrv[-1][0], m_new, mn_new, lrv[-1][1]), dispatch_now_fn=lambda: _NOW,
    )
    assert out_rv is not None and dto_rv.outcome == "published"
    assert dto_rv.revoked_public_ids == (st_old.manifest.skills[0].public_id.canonical_id,)

    lpe: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pe_calls = [0]
    def _pre_pe() -> tuple[pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry],
                           pb.MainStoreSkillSnapshot, pb.LockHwmState]:
        pe_calls[0] += 1
        p_cur, lk_cur = lpe[-1]
        if pe_calls[0] <= 2:
            return dataclasses.replace(
                p_cur,
                revoked_skill_ids={**p_cur.revoked_skill_ids, "sk-ext": (pb.RevocationReasonCode.OWNER_REVOKED, _TS1)},
            ), m_new, mn_new, lk_cur
        return p_cur, m_new, mn_new, lk_cur
    out_pe, dto_pe = pb_app.publish_public_bundle_checked(
        st_rv, export_id="e-pe", approval=_sign(st_rv, pol_rv, nonce="n-pe"), current_candidates=[c_new],
        policy=pol_rv, lock=pb.LockHwmState(export_sequence_hwm=1), rights_matrix=m_new, now=_NOW,
        completed_at=_TS1, main_store=mn_new,
        emit_fn=lambda _a: (_ for _ in ()).throw(OSError("net boom")),
        on_intent_committed=lambda p, lk: lpe.append((p, lk)), on_export_completed=lambda _p, _b: True,
        pre_emit_state_fn=_pre_pe, dispatch_now_fn=lambda: _NOW,
    )
    assert out_pe is not None and not out_pe.completed and dto_pe.outcome == "maybe_exported_after_crash"
    assert dto_pe.error_code == "transport_error" and "sk-ext" in out_pe.policy.revoked_skill_ids
