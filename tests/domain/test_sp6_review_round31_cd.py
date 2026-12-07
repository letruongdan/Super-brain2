"""Dedicated Round-31 regression & verification tests for Stream C, Stream D, and C <-> D boundaries."""

from __future__ import annotations

import dataclasses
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
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen import _drift as pg_drift
from superbrain.domain.improvement.public_bundle import _guards as pb_guards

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


def _c6_wr(
    sig: pg.SignalKind = pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, scope: pg.ProposalScope = pg.ProposalScope.PUBLIC,
    *, sid: str = "sk-c6", trust_gen: int = 1, n_res: int = 1,
    has_exec: bool | None = None,
) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot(
        "st-1", "dan", "repo-1", trust_gen, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
        connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),),
    )
    res = tuple(kern.ResourceDigest(f"docs/r{i}.md", _D1) for i in range(n_res))
    exec_flag = (sig is pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY) if has_exec is None else has_exec
    sk = pg.SkillRevisionSpec(
        sid, 0, 1, _D1, has_executable=exec_flag, project_content_clean=True,
        resource_digests=res, target_scope=scope,
    )
    req = pg.ProposalRequest("dan", "repo-1", sig, pg.ComponentId.C6, scope, "c6", evidence=_ev2(), skill=sk)
    return pg.WorldSnapshot(policy=pol, skill_resource_digests=res), req


def _c1_wr(
    *, harnesses: tuple[pg.ConnectedHarnessState, ...] = (), n_targets: int = 1,
) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot(
        "st-1", "dan", "repo-1", 1, 1, ka.RISK_POLICY_VERSION, RepoFlags(), connected_harnesses=harnesses,
    )
    tgts = tuple(
        pg.TargetSpec(
            "/repo", f"AGENTS_{i}.md" if i else "AGENTS.md", ManagedFormat.MARKDOWN,
            f"blk-{i}", _D2, False, None, None, "pid-root", managed_slice_digest=_D1,
        )
        for i in range(n_targets)
    )
    snaps = tuple(
        pg.TargetSnapshotEntry("/repo", f"AGENTS_{i}.md" if i else "AGENTS.md", False, None, None, "pid-root",
                               managed_slice_digest=_D1)
        for i in range(n_targets)
    )
    req = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
        pg.ProposalScope.CHECKOUT, "c1 rule", evidence=_ev2(), targets=tgts,
    )
    return pg.WorldSnapshot(policy=pol, targets=snaps), req


def _pub(
    st: pb.StagedPublicBundle, eid: str, apr: pb.SkillPublishApproval, cands: list[pb.SkillCandidate],
    pol: pb.PolicyBundleState, lock: pb.LockHwmState, mat: dict[str, pb.ResourceDistributionEntry],
    main: pb.MainStoreSkillSnapshot, *, emit: Any, commit: Any, done: Any = None,
    arch: Any = lambda _a: None, pre: Any = None, flt: Any = None, dnow: Any = lambda: _NOW,
) -> pb.PublishLifecycleOutcome:
    kw: dict[str, Any] = {"filter_fn": flt} if flt is not None else {}
    return pb.publish_approved_bundle(
        st, export_id=eid, approval=apr, current_candidates=cands, policy=pol, lock=lock, rights_matrix=mat,
        now=_NOW, completed_at=_TS, main_store=main, emit_fn=emit, on_intent_committed=commit,
        on_export_completed=done, archive_check_fn=arch, pre_emit_state_fn=pre, dispatch_now_fn=dnow, **kw,
    )


def test_r31_c_pre_emit_gate_rights_freeze_and_live_state_checks() -> None:
    """C1/C2: mandatory pre_emit_state_fn, rights_matrix type gate, 3/4-tuple live state, CAS, & HWM checks."""
    pol, cand, mat, main = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS, main_store=main)
    apr = _sign_pub(st, pol)

    with pytest.raises(BrainError, match="pre_emit_state_fn required before emit_fn"):
        _pub(st, "e-req", apr, [cand], pol, pb.LockHwmState(), mat, main,
             emit=lambda _a: True, commit=lambda _p, _l: None, pre=None)

    for bad_mat in (["not-mapping"], {"k": "bad-entry"}):
        with pytest.raises(BrainError):
            pb.verify_pre_publish(
                st, approval=apr, current_candidates=[cand], policy=pol, lock=pb.LockHwmState(),
                rights_matrix=cast(Any, bad_mat), now=_NOW, main_store=main,
            )

    state: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    emitted: list[int] = []
    with pytest.raises(BrainError, match="4-tuple"):
        _pub(st, "e-t3", _sign_pub(st, pol, nonce="n-t3"), [cand], pol, pb.LockHwmState(), mat, main,
             emit=lambda _a: emitted.append(1) or True, commit=lambda p, lk: state.append((p, lk)),
             done=lambda _p, _b: None, pre=lambda: (state[-1][0], mat, main))
    assert not emitted

    st4 = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                 target_destination=_DEST, published_at=_TS, main_store=main)
    s4: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    out4 = _pub(st4, "e-t4", _sign_pub(st4, pol, nonce="n-t4"), [cand], pol, pb.LockHwmState(), mat, main,
                emit=lambda _a: emitted.append(1) or True, commit=lambda p, lk: s4.append((p, lk)),
                done=lambda _p, _b: None, pre=lambda: (s4[-1][0], mat, main, s4[-1][1]))
    assert out4.completed and len(emitted) == 1

    bad_em: list[int] = []
    for pay in ("bad", (pol, mat), (pol, mat, main), (pol, mat, main, pb.LockHwmState(), 1),
                ("bad-pol", mat, main, pb.LockHwmState())):
        with pytest.raises(BrainError, match="pre_emit_state_fn"):
            _pub(st, "e-badp", _sign_pub(st, pol, nonce="n-bp"), [cand], pol, pb.LockHwmState(), mat, main,
                 emit=lambda _a: bad_em.append(1) or True, commit=lambda _p, _l: None, pre=lambda _p=pay: _p)
    assert not bad_em

    st5 = pb.stage_public_bundle([cand], policy=out4.policy, lock=out4.lock, rights_matrix=mat,
                                 target_destination=_DEST, published_at=_TS, main_store=main)
    p_cur: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    for pre_fn, code in (
        (lambda: (p_cur[-1][0], mat, None, p_cur[-1][1]), pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL.value),
        (lambda: (dataclasses.replace(p_cur[-1][0], risk_policy_version=99), mat, main, p_cur[-1][1]),
         pb.RejectCode.APPROVAL_POLICY_VERSION_MISMATCH.value),
        (lambda: (dataclasses.replace(p_cur[-1][0], next_bundle_sequence=1), mat, main, p_cur[-1][1]),
         pb.RejectCode.APPROVAL_INVALID.value),
        (lambda: (p_cur[-1][0], mat, main, pb.LockHwmState(export_sequence_hwm=1)),
         pb.RejectCode.RECONCILIATION_REQUIRED.value),
    ):
        with pytest.raises(pb.PublicBundleError, match=code):
            _pub(st5, "e-rc", _sign_pub(st5, out4.policy, nonce="n-rc"), [cand], out4.policy, out4.lock, mat, main,
                 emit=lambda _a: bad_em.append(1) or True, commit=lambda p, lk: p_cur.append((p, lk)), pre=pre_fn)
    assert not bad_em


def test_r31_c_post_commit_order_reread_and_post_emit_interleave() -> None:
    """C1/C2: archive_check before pre_emit, post-filter live re-read drift check, & post-emit fin_pol merge."""
    pol, cand, mat, main = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS, main_store=main)
    apr = _sign_pub(st, pol)

    order: list[str] = []
    live: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []

    def _arch_fail(_a: pb.PublicBundleArchive) -> None:
        order.append("arch_check")
        if live:
            raise pb.PublicBundleError(pb.RejectCode.INTERNAL_REF_LEAK, ErrorCode.POLICY_UNAVAILABLE, "leak")

    with pytest.raises(pb.PublicBundleError) as arch_err:
        _pub(st, "e-af", apr, [cand], pol, pb.LockHwmState(), mat, main,
             emit=lambda _a: order.append("emit") or True,
             commit=lambda p, lk: live.append((p, lk)) or order.append("commit"),
             arch=_arch_fail, pre=lambda: order.append("pre_emit") or (live[-1][0], mat, main, live[-1][1]))
    assert arch_err.value.reject_code is pb.RejectCode.INTERNAL_REF_LEAK
    assert order == ["arch_check", "commit", "arch_check"]

    reads = [0]

    def _drift_on_second() -> tuple[pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry],
                                     pb.MainStoreSkillSnapshot, pb.LockHwmState]:
        reads[0] += 1
        p0, l0 = live[-1]
        return (p0 if reads[0] == 1 else pb.quarantine_digest(p0, _D3), mat, main, l0)

    em_drift: list[int] = []
    with pytest.raises(pb.PublicBundleError, match=pb.RejectCode.APPROVAL_INVALID.value):
        _pub(st, "e-dr", apr, [cand], pol, pb.LockHwmState(), mat, main,
             emit=lambda _a: em_drift.append(1) or True, commit=lambda p, lk: live.append((p, lk)),
             pre=_drift_on_second)
    assert reads[0] == 2 and not em_drift

    trace: list[str] = []
    live2: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []

    def _flt(b: bytes, _p: str) -> bytes:
        trace.append("filter")
        return b

    def _pre_interleaved() -> tuple[pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry],
                                     pb.MainStoreSkillSnapshot, pb.LockHwmState]:
        trace.append("pre_emit")
        return live2[-1][0], mat, main, live2[-1][1]

    def _emit_concurrent(_a: pb.PublicBundleArchive) -> bool:
        trace.append("emit")
        p_cur, l_cur = live2[-1]
        concurrent_p = pb.quarantine_digest(p_cur, _D3)
        live2[-1] = (concurrent_p, dataclasses.replace(l_cur, security_epoch_hwm=l_cur.security_epoch_hwm))
        return True

    out = _pub(
        st, "e-int", apr, [cand], pol, pb.LockHwmState(), mat, main,
        emit=_emit_concurrent, commit=lambda p, lk: live2.append((p, lk)) or trace.append("commit"),
        done=lambda _p, _b: trace.append("completed"), arch=lambda _a: trace.append("archive_check"),
        pre=_pre_interleaved, flt=_flt,
    )
    assert out.completed and _D3 in out.policy.quarantined_digests
    assert out.policy.export_intents["e-int"].status is pb.ExportIntentStatus.EXPORTED
    c_idx = trace.index("commit")
    assert trace[c_idx:] == [
        "commit", "archive_check", "pre_emit", "filter", "pre_emit", "emit", "pre_emit", "completed",
    ]


def test_r31_c_restore_upgrade_strict_models_reject_and_rev_map_keys() -> None:
    """C1/C2: restore unemitted<->reconciled-seq-N, earliest completed_at, strict models, reject(), _update_rev_map."""
    pol, cand, mat, _ = _pb_ctx()
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    unem = pb.ExportIntentRecord("reconciled-unemitted-seq-1", 1, "unemitted.invalid/none", "sha256:" + "0" * 64,
                                 pb.ExportIntentStatus.UNEMITTED_WITHDRAWN, (), (), _TS, None)
    exp_early = pb.ExportIntentRecord("reconciled-seq-1", 1, _DEST, st.manifest_digest, pb.ExportIntentStatus.EXPORTED,
                                      st.skill_records, (), _TS, "2026-12-06T00:00:01.000000Z")
    exp_late = dataclasses.replace(exp_early, completed_at="2026-12-06T00:00:09.000000Z")

    for left, right in ((unem, exp_late), (exp_late, unem)):
        lk = "reconciled-unemitted-seq-1" if left is unem else "reconciled-seq-1"
        rk = "reconciled-seq-1" if left is unem else "reconciled-unemitted-seq-1"
        m = pb_guards.merge_export_intents_on_restore({lk: left}, {rk: right})
        assert set(m) == {"reconciled-seq-1"} and m["reconciled-seq-1"].status is pb.ExportIntentStatus.EXPORTED
    for left, right in ((exp_early, exp_late), (exp_late, exp_early)):
        m = pb_guards.merge_export_intents_on_restore({"reconciled-seq-1": left}, {"reconciled-seq-1": right})
        assert m["reconciled-seq-1"].completed_at == "2026-12-06T00:00:01.000000Z"

    for status, skills, cat in (
        (pb.ExportIntentStatus.UNEMITTED_WITHDRAWN, st.skill_records, None),
        (pb.ExportIntentStatus.MAYBE_EXPORTED, (), None),
        (pb.ExportIntentStatus.MAYBE_EXPORTED, st.skill_records, _TS),
        (pb.ExportIntentStatus.EXPORTED, st.skill_records, None),
    ):
        with pytest.raises(BrainError, match="closure mismatch"):
            pb.ExportIntentRecord("e-bad", 1, _DEST, st.manifest_digest, status, skills, (), _TS, cat).validate_header()

    bad_mres = dataclasses.replace(st.manifest.skills[0].resources[0])
    object.__setattr__(bad_mres, "license_spdx", "BAD\ud800")
    bad_sk = dataclasses.replace(st.manifest.skills[0], resources=(bad_mres,))
    bad_man = dataclasses.replace(st.manifest, skills=(bad_sk,))
    with pytest.raises(BrainError):
        bad_man.validate_strict()
    bad_file = dataclasses.replace(st.archive.files[0])
    object.__setattr__(bad_file, "bundle_path", "bad/\ud800")
    with pytest.raises(BrainError):
        dataclasses.replace(st.archive, files=(bad_file,)).validate_strict()
    with pytest.raises(BrainError):
        pb.StagedPublicBundle(
            bad_man, st.archive, st.manifest_digest, st.archive_digest, st.skill_records,
            st.filtered_bytes_by_path, st.approval_resource_digests, st.approval_subject_id,
        )

    with pytest.raises(BrainError, match="invalid reject code"):
        pb.reject(cast(Any, "bad"))
    with pytest.raises(BrainError, match="invalid reject code"):
        pb.reject(pb.RejectCode.INVALID_SCOPE, cast(Any, "bad"))

    bad_ref = dataclasses.replace(cand.skill_ref)
    object.__setattr__(bad_ref, "skill_id", "bad id")
    with pytest.raises(BrainError):
        pb.revoke_skill_ref(pol, bad_ref, revoked_at=_TS)
    bad_pid = dataclasses.replace(st.manifest.skills[0].public_id)
    object.__setattr__(bad_pid, "public_name", "BAD_SLUG")
    with pytest.raises(BrainError):
        pb.revoke_public_id(pol, bad_pid, revoked_at=_TS)


def test_r31_c_app_bounded_tokens_caps_exceptions_filter_and_op_result() -> None:
    """C1/C2 app: mixed-batch tokens, phase=='committed', match_known BrainError, 257 caps, _op_result clear."""
    pol, cand, mat, main = _pb_ctx(sid="sk-secret-tok", pname="clean-tok")
    assert "sk-secret-tok" in pb_h.collect_valid_candidate_tokens_bounded([cast(Any, 123), cand], max_items=10)
    assert "sk-secret-tok" in pb_h.collect_valid_candidate_tokens_bounded([cand, cast(Any, 123)], max_items=10)
    assert pb_h.collect_valid_candidate_tokens_bounded([cand] * 5, max_items=4) == ()

    pair = (pol, pb.LockHwmState())
    cls_comm = pb_h.classify_publish_exception(RuntimeError("boom"), phase="committed", pending=pair, committed=pair)
    cls_emit = pb_h.classify_publish_exception(RuntimeError("boom"), phase="emitting", pending=pair, committed=pair)
    assert cls_comm == ("intent_committed_unemitted", pair, None, "pre_emit_state_error")
    assert cls_emit == ("maybe_exported_after_crash", pair, None, "transport_error")

    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=_DEST, published_at=_TS)
    with pytest.raises(BrainError, match="filter_fn must return bytes"):
        pb_h.match_known_export_records([st.manifest], [cand], fn=cast(Any, lambda _b, _p: "bad"))

    bad_257 = [cast(Any, object())] * (pb.MAX_BUNDLE_SKILLS + 1)
    rdy = pb_app.inspect_public_bundle_readiness(
        bad_257, policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=_DEST, published_at=_TS,
    )
    assert not rdy.ready_for_staging and rdy.blocked_skills == (("__bundle__", "invalid_scope"),)
    assert pb_app.stage_public_bundle_for_approval(
        bad_257, policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=_DEST, published_at=_TS,
    )[1].reject_code == "invalid_scope"
    assert pb_app.publish_public_bundle_checked(
        st, export_id="e-cap", approval=_sign_pub(st, pol), current_candidates=bad_257, policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=_NOW, completed_at=_TS, main_store=main,
    )[1].reject_code == "invalid_scope"

    for rej_code in ("internal_ref_leak", "privacy_filter_rejected"):
        op_r = pb_app._op_result("rejected", st.manifest, reject_code=rej_code, error_code="invalid_input", dest=None)
        assert op_r.public_skill_ids == () and op_r.revoked_public_ids == () and not op_r.leak_scan_passed


def test_r31_d_caps_skill_spec_scope_digest_grant_capacity_and_c1_matrix() -> None:
    """D1/D2: SkillRevisionSpec guard, C6 proposal_id scope binding, 1024 caps, grant capacity, & C1/matrix parity."""
    with pytest.raises(BrainError):
        pg.SkillRevisionSpec("sk-d", 0, 1, _D1, resource_digests=cast(Any, ("not-digest",)))

    w_a, req_a = _c6_wr(pg.SignalKind.REPEATED_SUCCESSFUL_STRATEGY, pg.ProposalScope.OWNER, sid="sk-same")
    _, r_a, _ = pg.evaluate_proposal_generation(req_a, w_a, now=_NOW, proposal_id="prop-alpha")
    _, r_b, _ = pg.evaluate_proposal_generation(req_a, w_a, now=_NOW, proposal_id="prop-beta")
    assert r_a is not None and r_b is not None
    sa = next(d for d in r_a.resource_digests if d.name == pg.RESERVED_SKILL_SCOPE_DIGEST_NAME)
    sb = next(d for d in r_b.resource_digests if d.name == pg.RESERVED_SKILL_SCOPE_DIGEST_NAME)
    assert sa != sb
    nonces: set[str] = set()
    app_a, _ = pg.approve_proposal(r_a, w_a, approval=r_a.challenge_preview, channel=_SH, signer_id="s1",
                                  now=_NOW, consumed_nonces=nonces)
    assert app_a is not None
    p3_a = pg.build_apply_challenge(app_a, nonce="p3-prop-a", now=_NOW)
    bad_msg = dataclasses.replace(r_a.challenge_preview, nonce=r_b.challenge_preview.nonce)
    _, cross_out = pg.approve_proposal(
        r_b, w_a, approval=bad_msg, channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces,
    )
    assert not cross_out.accepted
    app_b, _ = pg.approve_proposal(r_b, w_a, approval=r_b.challenge_preview, channel=_SH, signer_id="s1",
                                  now=_NOW, consumed_nonces=nonces)
    assert app_b is not None
    grant_a = pg.issue_recovery_grant(app_a, w_a, journal_id="jg-a", apply_approval=p3_a,
                                      channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=nonces)
    p3_a_digs = pg_drift.expected_phase3_resource_digests(app_a)
    p3_b_digs = pg_drift.expected_phase3_resource_digests(app_b)
    assert p3_a_digs is not None and p3_b_digs is not None and p3_a_digs != p3_b_digs
    exp_names = tuple(sorted(p3_a_digs, key=lambda d: d.name))
    assert tuple(sorted(grant_a.resource_digests, key=lambda d: d.name)) == exp_names
    assert sa not in grant_a.resource_digests and sb not in grant_a.resource_digests

    w_1023, req_1023 = _c1_wr(n_targets=1023)
    d_ok, rec_1023, out_1023 = pg.evaluate_proposal_generation(req_1023, w_1023, now=_NOW)
    assert out_1023.accepted and rec_1023 is not None and d_ok.outcome is pg.EligibilityOutcome.GENERATE_PROPOSAL
    w_1024, req_1024 = _c1_wr(n_targets=1024)
    _, _, out_1024 = pg.evaluate_proposal_generation(req_1024, w_1024, now=_NOW)
    assert not out_1024.accepted and out_1024.error_reason == "resource_limit_exceeded"

    bad_pin = dataclasses.replace(rec_1023, pinned_targets=rec_1023.pinned_targets[:-1])
    assert pg_drift.detect_policy_and_target_drift(bad_pin, w_1023)[1] == "target_limit_exceeded"
    cp1023 = rec_1023.change_proposal
    assert cp1023 is not None
    too_many_t = (*cp1023.targets, cp1023.targets[0], cp1023.targets[0])
    bad_cp = dataclasses.replace(cp1023, targets=too_many_t)  # type: ignore[arg-type]
    with pytest.raises(BrainError, match="resource_or_target_limit_exceeded"):
        pg.build_apply_challenge(dataclasses.replace(rec_1023, change_proposal=bad_cp), nonce="n-big", now=_NOW)

    g0 = grant_a
    g_1023 = tuple(dataclasses.replace(g0, journal_id=f"fill-{i}") for i in range(1023))
    w_end_1023 = dataclasses.replace(w_a, policy=dataclasses.replace(w_a.policy, active_recovery_grants=g_1023))
    w_end_1024 = dataclasses.replace(w_a, policy=dataclasses.replace(
        w_a.policy, active_recovery_grants=(*g_1023, dataclasses.replace(g0, journal_id="fill-1023"))))
    res_1023 = pg.evaluate_end_to_end_oracle(
        req_a, w_a, end_phase=pg.LifecyclePhase.APPLY, apply_world=w_end_1023,
        approval_channel=_SH, now=_NOW, grant_active=False,
    )
    assert res_1023[1][-1].error_reason == "recovery_grant_inactive_or_stale"
    _, fin_stages = pg.evaluate_end_to_end_oracle(
        req_a, w_a, end_phase=pg.LifecyclePhase.APPLY, apply_world=w_end_1024,
        approval_channel=_SH, now=_NOW, grant_trust_generation=1,
    )
    assert not fin_stages[-1].accepted and fin_stages[-1].error_reason == "recovery_grant_limit_exceeded"
    dup_jid = f"journal-prop-{pg.ComponentId.C6.value}-0001"
    w_dup_j = dataclasses.replace(w_a, policy=dataclasses.replace(
        w_a.policy, active_recovery_grants=(dataclasses.replace(g0, journal_id=dup_jid),)))
    _, dup_stages = pg.evaluate_end_to_end_oracle(req_a, w_a, end_phase=pg.LifecyclePhase.APPLY, apply_world=w_dup_j,
                                                 approval_channel=_SH, now=_NOW, grant_trust_generation=1)
    assert not dup_stages[-1].accepted and dup_stages[-1].error_reason == "duplicate_recovery_grant_journal_id"
    dto_rows = {r.row_id: r for r in pg_app.build_eligibility_matrix_report().matrix}
    for rid in ("c1-static-guidance-block", "c4-static-guidance-block", "c6-dynamic-promote-owner"):
        assert ">=1 shell harness AND all shell L2 == verified" in dto_rows[rid].allowed_channels_summary
    assert dto_rows["c1-static-guidance-block"].default_risk_level == "low"
    w_empty, req_c1 = _c1_wr(harnesses=())
    w_noshell, _ = _c1_wr(harnesses=(
        pg.ConnectedHarnessState("web", "1.0", _D1, ka.Layer2State.VERIFIED, has_shell=False),))
    w_mixed, _ = _c1_wr(harnesses=(
        pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED, has_shell=True),
        pg.ConnectedHarnessState("web", "1.0", _D1, ka.Layer2State.UNKNOWN, has_shell=False)))
    assert not pg.evaluate_proposal_generation(req_c1, w_empty, now=_NOW)[2].terminal_eligible
    assert not pg.evaluate_proposal_generation(req_c1, w_noshell, now=_NOW)[2].terminal_eligible
    assert pg.evaluate_proposal_generation(req_c1, w_mixed, now=_NOW)[2].terminal_eligible


def test_r31_cd_isolated_bidirectional_matrix_and_side_effects() -> None:
    """C <-> D: isolated Phase-2, Phase-3, POLICY_CHANGE+NONE, & registered grant side-effect invariants."""
    w_d, req_d = _c6_wr()
    _, rec_d, _ = pg.evaluate_proposal_generation(req_d, w_d, now=_NOW)
    assert rec_d is not None
    app_d, _ = pg.approve_proposal(rec_d, w_d, approval=rec_d.challenge_preview, channel=_SH,
                                  signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_d is not None
    p3_d = pg.build_apply_challenge(app_d, nonce="n-p3-cd", now=_NOW)
    pol_c, cand_c, mat_c, main_c = _pb_ctx("sk-c6", "clean-c6")
    st_c = pb.stage_public_bundle([cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
                                  target_destination=_DEST, published_at=_TS, main_store=main_c)
    c_apr = _sign_pub(st_c, pol_c)
    sub_r = pb.reconcile_subject_id(
        store_id=pol_c.store_id, trust_generation=pol_c.trust_generation, observed_manifests=[st_c.manifest],
        known_records=st_c.skill_records, repo_policies=pol_c.repo_policies, o1_policy=pol_c.o1_policy)
    pol_chg = ka.ApprovalMessage(
        pol_c.store_id, pol_c.owner_id, pol_c.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
        sub_r, 1, (kern.ResourceDigest("rec", _D1),), (), ka.RiskLevel.HIGH,
        pol_c.risk_policy_version, ka.RecoveryScope.NONE, "n-rec-c", _NOW + timedelta(minutes=10))
    n_d: set[str] = set()
    for bad_d in (c_apr.message, dataclasses.replace(pol_chg, store_id="st-1", trust_generation=1)):
        _, o2 = pg.approve_proposal(rec_d, w_d, approval=bad_d, channel=_SH, signer_id="s1",
                                    now=_NOW, consumed_nonces=n_d)
        _, o3 = pg.apply_proposal(app_d, w_d, apply_approval=bad_d, apply_channel=_SH, apply_signer_id="s1",
                                  now=_NOW, consumed_nonces=n_d)
        assert not o2.accepted and not o3.accepted and not o3.skill_head_updated and not n_d
    reconciled_p, _ = pb.reconcile_policy_exports(
        pol_c, pb.LockHwmState(1, 1), observed_manifests=[st_c.manifest], approval=pol_chg,
        channel=_SH, now=_NOW, known_records=st_c.skill_records)
    assert "reconciled-seq-1" in reconciled_p.export_intents
    grant_d = pg.issue_recovery_grant(app_d, w_d, journal_id="jg-cd-ok", apply_approval=p3_d,
                                      channel=_SH, signer_id="s1", now=_NOW, consumed_nonces=n_d)
    w_d_reg = dataclasses.replace(w_d, policy=dataclasses.replace(w_d.policy, active_recovery_grants=(grant_d,)))
    done_d, out_d = pg.apply_proposal(app_d, w_d_reg, recovery_grant=grant_d)
    assert done_d is not None and out_d.accepted and out_d.skill_head_updated and p3_d.nonce in n_d
    emits: list[int] = []
    commits: list[int] = []
    for bad_msg in (
        dataclasses.replace(p3_d, store_id=pol_c.store_id, trust_generation=pol_c.trust_generation),
        dataclasses.replace(c_apr.message, subject_id=p3_d.subject_id),
        dataclasses.replace(c_apr.message, resource_digests=p3_d.resource_digests),
        dataclasses.replace(pol_chg),
    ):
        o_bad, d_bad = pb_app.publish_public_bundle_checked(
            st_c, export_id="e-bad-cd", approval=dataclasses.replace(c_apr, message=bad_msg),
            current_candidates=[cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
            now=_NOW, completed_at=_TS, main_store=main_c, emit_fn=lambda _a: emits.append(1) or True,
            on_intent_committed=lambda _p, _l: commits.append(1) and None, dispatch_now_fn=lambda: _NOW,
            pre_emit_state_fn=lambda: (pol_c, mat_c, main_c, pb.LockHwmState()))
        assert o_bad is None and d_bad.outcome == "rejected" and not emits and not commits
