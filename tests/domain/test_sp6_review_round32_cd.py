"""Dedicated Round-32 regression & verification tests for Stream C, Stream D, and C <-> D boundaries."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from superbrain.application import _sp6_bundle_helpers as pb_h
from superbrain.application import sp6_proposals as pg_app
from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat, ProposalStatus
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen import _drift as pg_drift

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_TS, _NOW = "2026-12-06T00:00:00.000000Z", datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
_DEST, _SH = "github.com/superbrain/pub", ka.ApprovalChannel.SSH_SK


def _pb_ctx(sid: str = "sk-c1", pname: str = "clean-one", body: bytes = b"# Clean\nBody.\n") -> tuple[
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


def _ev2() -> tuple[pg.EvidenceItem, ...]:
    return tuple(
        pg.EvidenceItem(
            f"e-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
            pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
            check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True,
        )
        for i in (1, 2)
    )


def _c1_wr(
    *, harnesses: tuple[pg.ConnectedHarnessState, ...] = (),
    fmt: ManagedFormat = ManagedFormat.MARKDOWN, slice_dig: str | None = _D1,
) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", 1, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=harnesses)
    tgt = pg.TargetSpec("/repo", "AGENTS.md", fmt, "blk-0", _D2, False, None, None, "pid-root",
                        managed_slice_digest=slice_dig)
    snap = pg.TargetSnapshotEntry("/repo", "AGENTS.md", False, None, None, "pid-root",
                                  managed_slice_digest=slice_dig)
    req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
                             pg.ProposalScope.CHECKOUT, "c1", evidence=_ev2(), targets=(tgt,))
    return pg.WorldSnapshot(policy=pol, targets=(snap,)), req


def _c6_wr(sig: pg.SignalKind = pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC,
           scope: pg.ProposalScope = pg.ProposalScope.PUBLIC,
           *, sid: str = "sk-c6", has_exec: bool = True) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot("st-1", "dan", "repo-1", 1, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    res = (kern.ResourceDigest("docs/r0.md", _D1),)
    sk = pg.SkillRevisionSpec(sid, 0, 1, _D1, has_executable=has_exec, project_content_clean=True,
                              resource_digests=res, target_scope=scope)
    req = pg.ProposalRequest("dan", "repo-1", sig, pg.ComponentId.C6, scope, "c6", evidence=_ev2(), skill=sk)
    return pg.WorldSnapshot(policy=pol, skill_resource_digests=res), req


class _FailIterSeq(Sequence[Any]):
    def __init__(self, n: int) -> None:
        self._n = n
    def __len__(self) -> int: return self._n
    def __getitem__(self, idx: Any) -> Any: raise AssertionError("unexpected element index before cap")
    def __iter__(self) -> Iterator[Any]: raise AssertionError("unexpected iteration before cap")


def test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas() -> None:
    """C: mandatory 4-tuple, lock-only drift, dispatch_now_fn expiry, monotonic/CAS done, warm merge."""
    pol, cand, mat, main = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS, main_store=main)
    apr = _sign_pub(st, pol)

    with pytest.raises(BrainError, match="4-tuple"):
        pb.publish_approved_bundle(
            st, export_id="e-3t", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
            rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
            emit_fn=lambda _a: True, dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda _p, _l: None,
            archive_check_fn=lambda _a: None, pre_emit_state_fn=lambda: (pol, mat, main),
        )
    for lk_bad in (pb.LockHwmState(reconciliation_required=True), pb.LockHwmState(export_sequence_hwm=2),
                   pb.LockHwmState(security_epoch_hwm=1), pb.LockHwmState(trust_generation_hwm=2)):
        live_c: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
        em_lk: list[int] = []
        with pytest.raises(pb.PublicBundleError, match="reconciliation_required"):
            pb.publish_approved_bundle(
                st, export_id="e-lk", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
                rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
                emit_fn=lambda _a, _e=em_lk: _e.append(1) or True,
                on_intent_committed=lambda p, lk, _lc=live_c: _lc.append((p, lk)),
                archive_check_fn=lambda _a: None, dispatch_now_fn=lambda: _NOW,
                pre_emit_state_fn=lambda _lk=lk_bad, _lc=live_c: (_lc[-1][0], mat, main, _lk),
            )
        assert not em_lk

    ticks: list[datetime] = []
    em_exp: list[int] = []
    lc2: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    with pytest.raises(pb.PublicBundleError, match="approval_expired"):
        pb.publish_approved_bundle(
            st, export_id="e-exp", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
            rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
            emit_fn=lambda _a: em_exp.append(1) or True, on_intent_committed=lambda p, lk: lc2.append((p, lk)),
            archive_check_fn=lambda _a: None, pre_emit_state_fn=lambda: (lc2[-1][0], mat, main, lc2[-1][1]),
            dispatch_now_fn=lambda: (ticks.append(apr.message.expires_at), apr.message.expires_at)[1],
        )
    assert len(ticks) == 1 and not em_exp

    reg_pol: list[pb.PolicyBundleState | None] = [None]
    calls: list[int] = [0]
    lc3: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _pre_regress() -> tuple[pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry],
                                pb.MainStoreSkillSnapshot, pb.LockHwmState]:
        calls[0] += 1
        p0, l0 = lc3[-1]
        p_q = pb.quarantine_digest(p0, _D3)
        if calls[0] <= 2:
            return p_q, mat, main, l0
        return dataclasses.replace(p_q, security_epoch=0), mat, main, l0
    done_called: list[int] = []
    out_reg = pb.publish_approved_bundle(
        st, export_id="e-reg", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main, emit_fn=lambda _a: True,
        on_intent_committed=lambda p, lk: lc3.append((p, lk)),
        on_export_completed=lambda _p, _b: done_called.append(1) and None,
        archive_check_fn=lambda _a: None, pre_emit_state_fn=_pre_regress, dispatch_now_fn=lambda: _NOW,
    )
    assert not out_reg.completed and not done_called and (
        out_reg.policy.export_intents["e-reg"].status is pb.ExportIntentStatus.MAYBE_EXPORTED)

    lc4: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _cas_store(p_done: pb.PolicyBundleState, fin_pol: pb.PolicyBundleState) -> None:
        if reg_pol[0] is not fin_pol:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "interleaved cas write")
        reg_pol[0] = p_done
    def _commit_cas(p_i: pb.PolicyBundleState, l_i: pb.LockHwmState) -> None:
        reg_pol[0] = p_i
        lc4.append((p_i, l_i))
    out_cas, dto_cas = pb_app.publish_public_bundle_checked(
        st, export_id="e-cas", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
        emit_fn=lambda _a: reg_pol.__setitem__(0, pb.quarantine_digest(cast(pb.PolicyBundleState, reg_pol[0]), _D3))
        or True,
        on_intent_committed=_commit_cas, on_export_completed=_cas_store,
        pre_emit_state_fn=lambda: (lc4[-1][0], mat, main, lc4[-1][1]), dispatch_now_fn=lambda: _NOW,
    )
    assert out_cas is not None and not out_cas.completed and dto_cas.outcome == "maybe_exported_after_crash"

    def _emit_ok(_a: pb.PublicBundleArchive) -> bool:
        lc4[-1] = (pb.quarantine_digest(lc4[-1][0], _D3), lc4[-1][1])
        reg_pol[0] = lc4[-1][0]
        return True
    out_ok, dto_ok = pb_app.publish_public_bundle_checked(
        st, export_id="e-ok", approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main, emit_fn=_emit_ok,
        on_intent_committed=_commit_cas, on_export_completed=_cas_store,
        pre_emit_state_fn=lambda: (lc4[-1][0], mat, main, lc4[-1][1]), dispatch_now_fn=lambda: _NOW,
    )
    assert out_ok is not None and out_ok.completed and dto_ok.outcome == "published"
    assert reg_pol[0] is out_ok.policy and _D3 in reg_pol[0].quarantined_digests

    lost_p = dataclasses.replace(pol, trust_generation=out_ok.policy.trust_generation, reconciliation_required=True)
    sub_r = pb.reconcile_subject_id(store_id=lost_p.store_id, trust_generation=lost_p.trust_generation,
                                    observed_manifests=[st.manifest], known_records=st.skill_records,
                                    repo_policies=lost_p.repo_policies, o1_policy=lost_p.o1_policy)
    msg_r = ka.ApprovalMessage(lost_p.store_id, lost_p.owner_id, lost_p.trust_generation,
                               ka.ApprovalAction.POLICY_CHANGE, sub_r, 1, (kern.ResourceDigest("rec", _D1),),
                               (), ka.RiskLevel.HIGH, lost_p.risk_policy_version, ka.RecoveryScope.NONE,
                               "n-wm", _NOW + timedelta(minutes=10))
    rec_pol, rec_lk = pb.reconcile_policy_exports(
        lost_p, out_ok.lock, observed_manifests=[st.manifest], approval=msg_r,
        channel=_SH, now=_NOW, known_records=st.skill_records,
    )
    for live_s, bkp_s in ((out_ok.policy, rec_pol), (rec_pol, out_ok.policy)):
        w_p, w_l = pb.restore_policy_store(live_s, rec_lk, bkp_s)
        w2_p, w2_l = pb.restore_policy_store(w_p, w_l, bkp_s)
        assert "e-ok" in w2_p.export_intents and "reconciled-seq-1" not in w2_p.export_intents
        sub_2 = pb.reconcile_subject_id(store_id=w2_p.store_id, trust_generation=w2_p.trust_generation,
                                        observed_manifests=[st.manifest], known_records=st.skill_records,
                                        repo_policies=w2_p.repo_policies, o1_policy=w2_p.o1_policy)
        msg_2 = ka.ApprovalMessage(w2_p.store_id, w2_p.owner_id, w2_p.trust_generation,
                                   ka.ApprovalAction.POLICY_CHANGE, sub_2, 1, (kern.ResourceDigest("rec", _D1),),
                                   (), ka.RiskLevel.HIGH, w2_p.risk_policy_version, ka.RecoveryScope.NONE,
                                   "n-wm2", _NOW + timedelta(minutes=10))
        w3_p, w3_l = pb.reconcile_policy_exports(
            w2_p, w2_l, observed_manifests=[st.manifest], approval=msg_2,
            channel=_SH, now=_NOW, known_records=st.skill_records,
        )
        src_d = cand.resources[0].source_digest
        f_dig = digest_bytes(pb.default_public_filter(cand.resources[0].raw_bytes, "SKILL.md"))
        assert pb.find_affected_public_ids_for_resource(w3_p, src_d) == (st.manifest.skills[0].public_id,)
        assert pb.find_affected_public_ids_for_resource(w3_p, f_dig) == (st.manifest.skills[0].public_id,)
        st_nxt = pb.stage_public_bundle([cand], policy=w3_p, lock=w3_l, rights_matrix=mat,
                                        target_destination=_DEST, published_at=_TS, main_store=main)
        assert st_nxt.manifest.bundle_sequence == w3_p.next_bundle_sequence


def test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade() -> None:
    """C: overcap safe_dest, 7-field _op_result clear, 256/257 sentinels, header/UTF-8, ObjectRef/Filter."""
    pol, cand, mat, main = _pb_ctx("tokhid1", "tokname", b"# Guide\nBody\n")
    bad_dest = "github.com/tokhid1/repo"
    over_257 = [cand] * 257
    st_over, d_st_over = pb_app.stage_public_bundle_for_approval(
        over_257, policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
        target_destination=bad_dest, published_at=_TS,
    )
    assert st_over is None and d_st_over.destination is None and d_st_over.reject_code == "invalid_scope"
    st_ok = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                   target_destination=_DEST, published_at=_TS, main_store=main)
    _, d_pub_over = pb_app.publish_public_bundle_checked(
        st_ok, export_id="exp-tokhid1", approval=_sign_pub(st_ok, pol), current_candidates=over_257, policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, emit_fn=lambda _a: True,
        dispatch_now_fn=lambda: _NOW, on_intent_committed=lambda _p, _l: None,
        pre_emit_state_fn=lambda: (pol, mat, None, pb.LockHwmState()),
    )
    assert d_pub_over.destination is None and d_pub_over.reject_code == "invalid_scope" and d_pub_over.export_id is None

    bad_ref = LineageRef("own-r32", "repo-r32", ObjectRef("skill_blob", "obj-x", 1, _D1))
    object.__setattr__(bad_ref, "source", "bad-src")
    bad_lin = dataclasses.replace(cand)
    object.__setattr__(bad_lin, "lineage", frozenset((bad_ref,)))
    toks_partial, ok_partial = pb_h.collect_valid_candidate_tokens_with_completeness([cand, bad_lin], max_items=256)
    assert not ok_partial and {"tokhid1", "dan", "repo-1", "obj-1", "own-r32", "repo-r32"} <= set(toks_partial)
    assert pb_h.collect_valid_candidate_tokens_with_completeness(over_257, max_items=256) == ((), False)

    clean_res = pb_app._op_result(
        "published", st_ok.manifest, manifest_digest=st_ok.manifest_digest, archive_digest=st_ok.archive_digest,
        export_id="e-ok", leak_ok=True, subject_id=st_ok.approval_subject_id, dest=_DEST,
    )
    assert (clean_res.destination, clean_res.manifest_digest, clean_res.archive_digest, clean_res.export_id,
            clean_res.approval_subject_id) == (_DEST, st_ok.manifest_digest, st_ok.archive_digest, "e-ok",
                                               st_ok.approval_subject_id)
    assert clean_res.public_skill_ids and clean_res.leak_scan_passed is True
    for r_code, l_ok in (("internal_ref_leak", True), (None, False)):
        cleared = pb_app._op_result(
            "rejected", st_ok.manifest, manifest_digest=st_ok.manifest_digest, archive_digest=st_ok.archive_digest,
            export_id="e-bad", leak_ok=l_ok, subject_id=st_ok.approval_subject_id, reject_code=r_code, dest=_DEST,
        )
        assert (cleared.destination, cleared.public_skill_ids, cleared.revoked_public_ids,
                cleared.manifest_digest, cleared.archive_digest, cleared.export_id,
                cleared.approval_subject_id, cleared.leak_scan_passed) == (
            None, (), (), None, None, None, None, False,
        )

    bad_srec = dataclasses.replace(st_ok.skill_records[0])
    object.__setattr__(bad_srec, "resource_mappings", None)
    with pytest.raises(BrainError):
        dataclasses.replace(st_ok, skill_records=(bad_srec,))
    with pytest.raises(BrainError):
        dataclasses.replace(cand, resources=cast(Any, _FailIterSeq(257)))
    with pytest.raises(BrainError):
        dataclasses.replace(st_ok.manifest, skills=cast(Any, _FailIterSeq(257)))

    r0 = st_ok.skill_records[0]
    with pytest.raises(BrainError):
        pb.ExportIntentRecord("e-d1", 1, pb.ExportIntentStatus.EXPORTED, _DEST, st_ok.manifest_digest,
                              (r0, r0), (), _TS, _TS).validate_header()
    m0 = r0.resource_mappings[0]
    r_dup_m = dataclasses.replace(r0, resource_mappings=(m0, m0))
    with pytest.raises(BrainError):
        pb.ExportIntentRecord("e-d2", 2, pb.ExportIntentStatus.EXPORTED, _DEST, st_ok.manifest_digest,
                              (r_dup_m,), (), _TS, _TS).validate_header()

    bad_file = pb.PublicBundleFile("skills/clean-one/SKILL.md", b"\xff\xfe")
    bad_arch = pb.PublicBundleArchive(st_ok.manifest, (bad_file,))
    with pytest.raises(BrainError):
        pb.ExternalPublishedRegistry(_DEST, (bad_arch,))
    with pytest.raises(BrainError):
        pb.ExternalPublishedRegistry(_DEST).record_received(bad_arch)

    class _GrowSeq(Sequence[pb.SkillCandidate]):
        def __init__(self) -> None: self._n = 0
        def __len__(self) -> int:
            self._n += 1
            return 1 if self._n == 1 else 257
        def __getitem__(self, i: Any) -> Any: return cand
        def __iter__(self) -> Iterator[pb.SkillCandidate]: return iter([cand] * 257)
    rdy_over = pb_app.inspect_public_bundle_readiness(
        cast(Any, _FailIterSeq(257)), policy=pol, lock=pb.LockHwmState(), rights_matrix=cast(Any, "bad"),
        target_destination=_DEST, published_at=_TS,
    )
    assert not rdy_over.ready_for_staging and rdy_over.blocked_skills == (("__bundle__", "invalid_scope"),)
    _, d_grow = pb_app.publish_public_bundle_checked(
        st_ok, export_id="e-gr", approval=_sign_pub(st_ok, pol), current_candidates=_GrowSeq(), policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS,
    )
    assert d_grow.reject_code == "invalid_scope"

    def _boom_f(_b: bytes, _p: str) -> bytes:
        raise BrainError(ErrorCode.IO_ERROR, "filter error")
    with pytest.raises(BrainError, match="filter error"):
        pb_h.match_known_export_records([st_ok.manifest], [cand], _boom_f)
    for bad_fp in ("bad", 123):
        with pytest.raises(BrainError):
            pb_app.query_revocation_ledger(pol, pb.LockHwmState(), filter_policy=cast(Any, bad_fp))
        with pytest.raises(BrainError):
            pb_app.reconcile_public_bundle_history(
                pol, pb.LockHwmState(1, 1), observed_manifests=[st_ok.manifest], approval=_sign_pub(st_ok, pol).message,
                channel=_SH, now=_NOW, filter_policy=cast(Any, bad_fp),
            )


def test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown() -> None:
    """D: fin_world grant admission, Phase-2 proposal_id/sentinel/drift, C<->D matrix, & Markdown risk."""
    w_term, req_c1 = _c1_wr(harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    _, rec_c1, _ = pg.evaluate_proposal_generation(req_c1, w_term, now=_NOW)
    assert rec_c1 is not None
    w_unver, _ = _c1_wr(harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.UNKNOWN),))
    _, stages_term = pg.evaluate_end_to_end_oracle(
        req_c1, w_term, end_phase=pg.LifecyclePhase.APPLY, apply_world=w_unver,
        approval_channel=ka.ApprovalChannel.TERMINAL, now=_NOW, grant_trust_generation=1,
    )
    assert not stages_term[-1].accepted and stages_term[-1].error_reason == "channel_forbidden_for_risk_or_layer2"

    app_c1, _ = pg.approve_proposal(rec_c1, w_term, approval=rec_c1.challenge_preview,
                                    channel=ka.ApprovalChannel.TERMINAL, signer_id=None,
                                    now=_NOW, consumed_nonces=set())
    assert app_c1 is not None
    p3_c1 = pg.build_apply_challenge(app_c1, nonce="n-c1-g", now=_NOW)
    n_burn: set[str] = set()
    with pytest.raises(BrainError, match="channel_forbidden_for_risk_or_layer2"):
        pg.issue_recovery_grant(app_c1, w_unver, journal_id="jg-1", apply_approval=p3_c1,
                                channel=ka.ApprovalChannel.TERMINAL, signer_id=None, now=_NOW, consumed_nonces=n_burn)
    assert not n_burn
    ok_grant = pg.issue_recovery_grant(app_c1, w_term, journal_id="jg-ok", apply_approval=p3_c1,
                                       channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=n_burn)
    w_reg = dataclasses.replace(w_term, policy=dataclasses.replace(w_term.policy, active_recovery_grants=(ok_grant,)))
    done_reg, out_reg = pg.apply_proposal(app_c1, w_reg, recovery_grant=ok_grant)
    assert out_reg.accepted and done_reg is not None and done_reg.status is ProposalStatus.APPLIED

    w_c6, req_c6 = _c6_wr()
    _, rec_a, _ = pg.evaluate_proposal_generation(req_c6, w_c6, proposal_id="prop-c6-a", nonce="n-same", now=_NOW)
    _, rec_b, _ = pg.evaluate_proposal_generation(req_c6, w_c6, proposal_id="prop-c6-b", nonce="n-same", now=_NOW)
    assert rec_a is not None and rec_b is not None
    assert not pg.approve_proposal(rec_a, w_c6, approval=rec_b.challenge_preview, channel=_SH,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())[1].accepted
    assert pg.approve_proposal(rec_a, w_c6, approval=rec_a.challenge_preview, channel=_SH,
                               signer_id="s1", now=_NOW, consumed_nonces=set())[1].accepted

    req_1025 = dataclasses.replace(req_c1, targets=cast(Any, _FailIterSeq(1025)))
    _, _, o_1025 = pg.evaluate_proposal_generation(req_1025, w_term, now=_NOW)
    assert not o_1025.accepted and o_1025.error_reason == "target_limit_exceeded"
    req_1024 = dataclasses.replace(req_c1, targets=cast(Any, _FailIterSeq(1024)))
    _, _, o_1024 = pg.evaluate_proposal_generation(req_1024, w_term, now=_NOW)
    assert not o_1024.accepted and o_1024.error_reason == "resource_limit_exceeded"

    w_bad_res = dataclasses.replace(w_c6, skill_resource_digests=cast(Any, ("not-digest",)))
    with pytest.raises(BrainError, match="invalid_skill_resource_digest"):
        pg_drift.detect_policy_and_target_drift(rec_a, w_bad_res)

    app_a, _ = pg.approve_proposal(rec_a, w_c6, approval=rec_a.challenge_preview, channel=_SH,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_a is not None
    pg.build_apply_challenge(app_a, nonce="n-p3-a", now=_NOW)
    leg_sc = kern.ResourceDigest("skill_scope", _D3)
    rec_r30 = dataclasses.replace(rec_a, resource_digests=(rec_a.resource_digests[0], leg_sc),
                                  challenge_preview=dataclasses.replace(
                                      rec_a.challenge_preview, resource_digests=(rec_a.resource_digests[0], leg_sc)))
    assert not pg.approve_proposal(rec_r30, w_c6, approval=rec_r30.challenge_preview, channel=_SH,
                                   signer_id="s1", now=_NOW, consumed_nonces=set())[1].accepted

    pol_c, cand_c, mat_c, main_c = _pb_ctx("sk-c6", "clean-c6")
    st_c = pb.stage_public_bundle([cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
                                  target_destination=_DEST, published_at=_TS, main_store=main_c)
    c_apr = _sign_pub(st_c, pol_c)
    reg_box = [pb.ExternalPublishedRegistry(_DEST)]
    live_cd: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    p_c, d_c = pb_app.publish_public_bundle_checked(
        st_c, export_id="exp-cd", approval=c_apr, current_candidates=[cand_c], policy=pol_c,
        lock=pb.LockHwmState(), rights_matrix=mat_c, now=_NOW, completed_at=_TS, main_store=main_c,
        emit_fn=lambda a: reg_box.__setitem__(0, reg_box[0].record_received(a)) or True,
        on_intent_committed=lambda p, lk: live_cd.append((p, lk)), on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (live_cd[-1][0], mat_c, main_c, live_cd[-1][1]), dispatch_now_fn=lambda: _NOW,
    )
    assert p_c is not None and p_c.completed and d_c.outcome == "published" and len(reg_box[0].published_bundles) == 1

    c_for_d2 = dataclasses.replace(c_apr.message, store_id="st-1", trust_generation=1)
    for bad_f in (
        {"action": ka.ApprovalAction.SKILL_PROMOTE},
        {"action": ka.ApprovalAction.POLICY_CHANGE, "recovery_scope": ka.RecoveryScope.NONE},
        {"subject_id": c_for_d2.subject_id},
        {"resource_digests": c_for_d2.resource_digests},
        {"store_id": "other-st"}, {"trust_generation": 99},
    ):
        m_bad = dataclasses.replace(rec_a.challenge_preview, **cast(dict[str, Any], bad_f))
        assert not pg.approve_proposal(rec_a, w_c6, approval=m_bad, channel=_SH,
                                       signer_id="s1", now=_NOW, consumed_nonces=set())[1].accepted
    d_bad_c = dataclasses.replace(c_apr.message, action=ka.ApprovalAction.POLICY_CHANGE,
                                  recovery_scope=ka.RecoveryScope.NONE)
    assert pb_app.publish_public_bundle_checked(
        st_c, export_id="exp-polc", approval=dataclasses.replace(c_apr, message=d_bad_c),
        current_candidates=[cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
        now=_NOW, completed_at=_TS, main_store=main_c,
    )[1].reject_code == pb.RejectCode.APPROVAL_INVALID.value
    assert pg.apply_proposal(app_c1, w_reg, grant_active=False, recovery_grant=ok_grant)[1].error_reason == (
        "recovery_grant_inactive_or_stale")
    assert pg.apply_proposal(app_c1, w_reg, grant_trust_generation=99, recovery_grant=ok_grant)[1].error_reason == (
        "recovery_grant_inactive_or_stale")
    with pytest.raises(BrainError):
        pg.build_apply_challenge(app_c1, nonce="n-none", now=_NOW, recovery_scope=ka.RecoveryScope.NONE)
    p3_bad = pg.build_apply_challenge(app_c1, nonce="n-none", now=_NOW)
    object.__setattr__(p3_bad, "recovery_scope", ka.RecoveryScope.NONE)
    n_s: set[str] = set()
    o_s = pg.apply_proposal(app_c1, w_term, apply_approval=p3_bad, apply_channel=_SH,
                            apply_signer_id="s1", now=_NOW, consumed_nonces=n_s)[1]
    assert not o_s.accepted and o_s.error_reason == "apply_approval_mismatch" and not n_s

    w_raw, req_raw = _c1_wr(
        harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),),
        fmt=ManagedFormat.RAW, slice_dig=None,
    )
    _, rec_raw, out_raw = pg.evaluate_proposal_generation(req_raw, w_raw, now=_NOW)
    assert rec_raw is not None and rec_raw.risk_level is ka.RiskLevel.HIGH
    assert ka.ApprovalChannel.TERMINAL not in out_raw.allowed_channels
    assert not pg.approve_proposal(rec_raw, w_raw, approval=rec_raw.challenge_preview,
                                   channel=ka.ApprovalChannel.TERMINAL, signer_id=None,
                                   now=_NOW, consumed_nonces=set())[1].accepted
    w_p, req_p = _c6_wr(pg.SignalKind.SKILL_PROMOTE_TO_OWNER, pg.ProposalScope.OWNER, sid="sk-pr", has_exec=False)
    _, rec_p, out_p = pg.evaluate_proposal_generation(req_p, w_p, now=_NOW)
    assert rec_p is not None and rec_p.risk_level is ka.RiskLevel.LOW and out_p.terminal_eligible
    w_c4_raw = w_raw
    req_c4_raw = dataclasses.replace(req_raw, component=pg.ComponentId.C4, signal=pg.SignalKind.TOOL_GUIDANCE_UPDATE)
    _, rec_c4, out_c4 = pg.evaluate_proposal_generation(req_c4_raw, w_c4_raw, now=_NOW)
    assert rec_c4 is not None and rec_c4.risk_level is ka.RiskLevel.HIGH
    assert ka.ApprovalChannel.TERMINAL not in out_c4.allowed_channels
    h_web = (pg.ConnectedHarnessState("web", "1.0", _D1, ka.Layer2State.VERIFIED, has_shell=False),)
    h_mix = (pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED, has_shell=True), *h_web)
    h_all = (pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED, has_shell=True),)
    for h_cfg, exp_term in (((), False), (h_web, False), (h_mix, True), (h_all, True)):
        for w_base, r_base in (
            _c1_wr(harnesses=h_cfg),
            (dataclasses.replace(w_term, policy=dataclasses.replace(w_term.policy, connected_harnesses=h_cfg)),
             dataclasses.replace(req_c1, component=pg.ComponentId.C4, signal=pg.SignalKind.TOOL_GUIDANCE_UPDATE)),
            (dataclasses.replace(w_p, policy=dataclasses.replace(w_p.policy, connected_harnesses=h_cfg)), req_p),
        ):
            _, r_m, o_m = pg.evaluate_proposal_generation(r_base, w_base, now=_NOW)
            assert r_m is not None and o_m.terminal_eligible is exp_term
            ap_m, o_ap = pg.approve_proposal(r_m, w_base, approval=r_m.challenge_preview,
                                             channel=ka.ApprovalChannel.TERMINAL, signer_id=None,
                                             now=_NOW, consumed_nonces=set())
            assert o_ap.accepted is exp_term
            if ap_m is not None:
                p3_m = pg.build_apply_challenge(ap_m, nonce="n-tm", now=_NOW)
                assert pg.apply_proposal(ap_m, w_base, apply_approval=p3_m, apply_channel=ka.ApprovalChannel.TERMINAL,
                                         apply_signer_id=None, now=_NOW, consumed_nonces=set())[1].accepted is exp_term
    dto_rows = {r.row_id: r for r in pg_app.build_eligibility_matrix_report().matrix}
    for rid in ("c1-static-guidance-block", "c4-static-guidance-block"):
        assert "Managed Markdown" in dto_rows[rid].q25_constraint
        assert ">=1 shell harness AND all shell L2 == verified" in dto_rows[rid].allowed_channels_summary
        assert "Layer2State.VERIFIED" in dto_rows[rid].layer2_condition
    assert "Layer2State.VERIFIED" in dto_rows["c6-dynamic-promote-owner"].layer2_condition
