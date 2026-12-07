"""Regression suite (positive + negative twins) for SP6 Round-1 independent review remediations."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.application.sp6_holdout_report import build_holdout_report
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

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TS = "2026-12-06T12:00:00.000000Z"
DONE_TS = "2026-12-06T12:00:05.000000Z"
D_1, D_2, D_3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
DEST = "github.com/superbrain-public/skills"


def _pub_ctx(
    *, summary: str = "Clean public skill guide.", attribution: str = "owner-authored",
    raw: bytes = b"# Guide\nClean content.  \n",
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry], pb.SkillResourceInput]:
    dig = digest_bytes(raw)
    res = pb.SkillResourceInput("SKILL.md", raw, dig, False, False)
    sref = pb.SkillRef("sk-r1", 1, 1, pb.compute_skill_source_digest((res,)))
    lin = frozenset({LineageRef("own-1", "repo-1", ObjectRef("skill_blob", "obj-1", 1, dig))})
    cand = pb.SkillCandidate(
        skill_ref=sref, public_name="clean-skill", summary=summary, owner_id="own-1",
        scope=pb.SkillScope.OWNER, lifecycle_state=pb.SkillLifecycleState.ACTIVE, resources=(res,), lineage=lin,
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


def _sign_pub(
    st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, ref: pb.SkillRef, nonce: str = "n1",
) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id=pol.owner_id, action=ka.ApprovalAction.SKILL_PUBLISH,
        risk_level=ka.RiskLevel.HIGH, risk_policy_version=pol.risk_policy_version,
        trust_generation=pol.trust_generation, subject_id=st.approval_subject_id, subject_revision=1,
        resource_digests=st.approval_resource_digests,
        target_files=(), recovery_scope=ka.RecoveryScope.NONE,
        expires_at=NOW + timedelta(minutes=10), nonce=nonce,
    )
    return pb.SkillPublishApproval(
        approval_id=f"apr-{nonce}", signer_id="sig-1", channel=ka.ApprovalChannel.PASSKEY_UV,
        assurance=ka.assurance_for(ka.ApprovalChannel.PASSKEY_UV), message=msg,
        target_destination=DEST, manifest_digest=st.manifest_digest,
        approved_filtered_bytes=st.filtered_bytes_by_path, approved_source_refs=(ref,),
    )


def test_p1_1_post_sign_filtered_digest_quarantine_and_rights_revocation() -> None:
    """P1-1: quarantine and rights revocation targeting filtered_digest (!= source_digest) must block & revoke."""
    cand, pol, mat, res = _pub_ctx(raw=b"# Guide\nBody line   \n")

    def strip_ws(raw_bytes: bytes, _rel_path: str) -> bytes:
        return raw_bytes.replace(b"   ", b"")

    f_dig = digest_bytes(strip_ws(res.raw_bytes, "SKILL.md"))
    assert f_dig != res.source_digest
    st = pb.stage_public_bundle([cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                target_destination=DEST, published_at=TS, filter_fn=strip_ws)
    apr = _sign_pub(st, pol, cand.skill_ref)
    emitted: list[pb.PublicBundleArchive] = []
    committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    def _rec_int(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        committed.append((p, lk))

    def _q_pre() -> tuple[pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry], None, pb.LockHwmState]:
        return (committed[-1][0] if committed else q_pol, mat, None,
                committed[-1][1] if committed else pb.LockHwmState())

    q_pol = replace(pol, quarantined_digests=frozenset({f_dig}))
    with pytest.raises(pb.PublicBundleError) as e_q:
        pb.publish_approved_bundle(st, export_id="e-q", approval=apr, current_candidates=[cand], policy=q_pol,
                                   lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS,
                                   filter_fn=strip_ws, emit_fn=lambda a: emitted.append(a) or True,
                                   dispatch_now_fn=lambda: NOW,
                                   on_intent_committed=_rec_int, on_export_completed=lambda _p, _b: None,
                                   archive_check_fn=app.assert_archive_privacy_clean, pre_emit_state_fn=_q_pre)
    assert e_q.value.reject_code is pb.RejectCode.RESOURCE_QUARANTINED and not committed and not emitted
    out_q, dto_q = app.publish_public_bundle_checked(
        st, export_id="e-q2", approval=apr, current_candidates=[cand], policy=q_pol, lock=pb.LockHwmState(),
        rights_matrix=mat, now=NOW, completed_at=DONE_TS, filter_fn=strip_ws, dispatch_now_fn=lambda: NOW,
        emit_fn=lambda a: emitted.append(a) or True, on_intent_committed=_rec_int, pre_emit_state_fn=_q_pre,
    )
    assert out_q is None and dto_q.reject_code == "resource_quarantined" and not committed and not emitted

    r_pol = replace(pol, revoked_rights_digests={f_dig: (pb.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED, DONE_TS)})
    with pytest.raises(pb.PublicBundleError) as e_r:
        pb.publish_approved_bundle(st, export_id="e-r", approval=apr, current_candidates=[cand], policy=r_pol,
                                   lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS,
                                   filter_fn=strip_ws, emit_fn=lambda a: emitted.append(a) or True,
                                   dispatch_now_fn=lambda: NOW, on_intent_committed=_rec_int,
                                   on_export_completed=lambda _p, _b: None,
                                   archive_check_fn=app.assert_archive_privacy_clean,
                                   pre_emit_state_fn=lambda: (
                                       committed[-1][0] if committed else r_pol, mat, None,
                                       committed[-1][1] if committed else pb.LockHwmState()))
    assert e_r.value.reject_code is pb.RejectCode.RIGHTS_DISALLOWED and not committed and not emitted

    # Positive twin: clean publish succeeds, AND post-publish revocation on filtered_digest revokes that public ID.
    pub = pb.publish_approved_bundle(st, export_id="e-ok", approval=apr, current_candidates=[cand], policy=pol,
                                     lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS,
                                     filter_fn=strip_ws, emit_fn=lambda a: emitted.append(a) or True,
                                     dispatch_now_fn=lambda: NOW, on_intent_committed=_rec_int,
                                     on_export_completed=lambda _p, _b: None,
                                     archive_check_fn=app.assert_archive_privacy_clean,
                                     pre_emit_state_fn=lambda: (committed[-1][0], mat, None, committed[-1][1]))
    assert pub.completed and len(committed) == 1 and len(emitted) == 1
    rev_pol = replace(pub.policy, revoked_rights_digests={
        f_dig: (pb.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED, DONE_TS),
    })
    revs = pb.compute_required_revocations(rev_pol, fallback_timestamp=DONE_TS)
    assert len(revs) == 1 and revs[0].reason_code is pb.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED


def test_p1_2_manifest_metadata_leak_fail_closed() -> None:
    """P1-2: leaks in summary, attribution, or target_destination fail readiness, staging, and publish before emit."""
    assert pb.scan_for_internal_leaks({"note": "ssh://deploy:s3cr3tPass@git.example.com/team"})
    for bad_sum, bad_att, bad_dest in (
        ("Reads .env before startup.", "owner-authored", DEST),
        ("Clean summary.", "owner-authored token sk-1234567890abcdef1234", DEST),
        ("ssh://deploy:s3cr3tPass@git.example.com/team", "owner-authored", DEST),
        ("Clean summary.", "owner-authored", "example.com/.aws/credentials"),
    ):
        cand, pol, mat, _ = _pub_ctx(summary=bad_sum, attribution=bad_att)
        readiness = app.inspect_public_bundle_readiness(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=bad_dest, published_at=TS,
        )
        assert not readiness.ready_for_staging and readiness.eligible_skill_count == 0
        st_res, dto_st = app.stage_public_bundle_for_approval(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=bad_dest, published_at=TS,
        )
        assert st_res is None and dto_st.outcome == "rejected"
    # Even if pre-staged with domain stage_public_bundle (e.g. raw high-entropy secret), checked publish
    # runs PrivacyFilter before commit_export_intent/emit_fn and rejects cleanly.
    bad_cand, pol, mat, _ = _pub_ctx(summary="Config token Zx9Kp4Qw7Lm2Vb8Rt5Nc6Yj3Df1Gh0Ks leaked.")
    bypass_st = pb.stage_public_bundle([bad_cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
                                       target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b)
    apr = _sign_pub(bypass_st, pol, bad_cand.skill_ref, nonce="n-leak")
    emitted: list[pb.PublicBundleArchive] = []
    committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    pub_out, pub_dto = app.publish_public_bundle_checked(
        bypass_st, export_id="e-leak", approval=apr, current_candidates=[bad_cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS, dispatch_now_fn=lambda: NOW,
        emit_fn=lambda a: emitted.append(a) or True, on_intent_committed=lambda p, lk: committed.append((p, lk)),
        pre_emit_state_fn=lambda: (committed[-1][0] if committed else pol, mat, None,
                                   committed[-1][1] if committed else pb.LockHwmState()),
    )
    assert pub_out is None and pub_dto.reject_code == "privacy_filter_rejected" and not committed and not emitted
    # Positive twin passes readiness, staging, and publish_public_bundle_checked.
    ok_cand, ok_pol, ok_mat, _ = _pub_ctx()
    assert app.inspect_public_bundle_readiness(
        [ok_cand], policy=ok_pol, lock=pb.LockHwmState(), rights_matrix=ok_mat,
        target_destination=DEST, published_at=TS,
    ).ready_for_staging
    ok_st, _ = app.stage_public_bundle_for_approval(
        [ok_cand], policy=ok_pol, lock=pb.LockHwmState(), rights_matrix=ok_mat,
        target_destination=DEST, published_at=TS,
    )
    assert ok_st is not None
    ok_apr = _sign_pub(ok_st, ok_pol, ok_cand.skill_ref, nonce="n-clean")
    clean_emitted: list[pb.PublicBundleArchive] = []
    clean_committed: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    ok_pub, ok_dto = app.publish_public_bundle_checked(
        ok_st, export_id="e-clean", approval=ok_apr, current_candidates=[ok_cand], policy=ok_pol,
        lock=pb.LockHwmState(), rights_matrix=ok_mat, now=NOW, completed_at=DONE_TS,
        emit_fn=lambda a: clean_emitted.append(a) or True, dispatch_now_fn=lambda: NOW,
        on_intent_committed=lambda p, lk: clean_committed.append((p, lk)),
        on_export_completed=lambda _p, _b: None,
        pre_emit_state_fn=lambda: (clean_committed[-1][0], ok_mat, None, clean_committed[-1][1]),
    )
    assert (ok_pub is not None and ok_pub.completed and ok_dto.outcome == "published"
            and len(clean_committed) == 1 and len(clean_emitted) == 1)


def _prop_world(
    *, ch: ka.ApprovalChannel = ka.ApprovalChannel.PASSKEY_UV,
) -> tuple[pg.WorldSnapshot, pg.TargetSpec]:
    pol = pg.PolicySnapshot(
        store_id="st-1", owner_id="dan", repo_id="repo-1", trust_generation=2, restore_epoch=1,
        risk_policy_version=ka.RISK_POLICY_VERSION, repo_flags=RepoFlags(),
        connected_harnesses=(pg.ConnectedHarnessState("claude-code", "1.0.0", D_1, ka.Layer2State.VERIFIED),),
    )
    _ = ch
    spec = pg.TargetSpec(
        target_root="/repos/demo", rel_path="CLAUDE.md", managed_format=ManagedFormat.MARKDOWN, slice_id="s1",
        replacement_digest=D_2, base_present=True, base_digest=D_1, base_physical_id="v:f1",
        parent_physical_id="v:d1", managed_slice_digest=D_3,
    )
    snap = pg.TargetSnapshotEntry("/repos/demo", "CLAUDE.md", True, D_1, "v:f1", "v:d1",
                                  managed_slice_digest=D_3)
    return pg.WorldSnapshot(policy=pol, targets=(snap,)), spec


def _ev(
    idx: int, *, src: pg.EvidenceChannel = pg.EvidenceChannel.CAPTURE_ADAPTER,
    claim: pg.ClaimType = pg.ClaimType.TECHNICAL, failed_before: bool = True,
    passed_after: bool = True, cmd: bool = True,
) -> pg.EvidenceItem:
    ver = "verified_host" if src is pg.EvidenceChannel.CAPTURE_ADAPTER else "receipt_verified"
    return pg.EvidenceItem(
        f"ev-{idx}", "dan", "repo-1", f"t-{idx}", f"s-{idx}", src, claim, D_1, ver,
        native_host_receipt_id=f"nhr-{idx}" if ver == "verified_host" else None,
        approval_receipt_id=f"apr-{idx}" if ver == "receipt_verified" else None,
        check_failed_before_fix=failed_before, check_passed_after_fix=passed_after, command_matched=cmd,
    )


def test_p1_3_c2_and_preference_evidence_fail_closed() -> None:
    """P1-3: C2 rejects unproved/preference TOOL_OBSERVED; static/dynamic PREFERENCE blocks high-risk targets."""
    world, spec = _prop_world()
    bad_ev = pg.EligibilityOutcome.REJECT_INSUFFICIENT_EVIDENCE
    # C2 TOOL_OBSERVED PREFERENCE with valid red->green proof rejected; unproved C2 TECHNICAL rejected.
    c2_pref = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.GUARDRAIL_GAP_OBSERVED, pg.ComponentId.C2, pg.ProposalScope.CHECKOUT, "c2-pref",
        evidence=(_ev(1, claim=pg.ClaimType.PREFERENCE, failed_before=True, passed_after=True, cmd=True),
                  _ev(2, claim=pg.ClaimType.PREFERENCE, failed_before=True, passed_after=True, cmd=True)),
        targets=(spec,),
    )
    assert pg.evaluate_proposal_generation(c2_pref, world, now=NOW)[0].outcome is bad_ev
    c2_noproof = replace(c2_pref, evidence=(_ev(1, passed_after=False), _ev(2, passed_after=False)))
    assert pg.evaluate_proposal_generation(c2_noproof, world, now=NOW)[0].outcome is bad_ev
    # C2 positive twin: TECHNICAL + red->green proof succeeds.
    c2_ok = replace(c2_pref, evidence=(_ev(1), _ev(2)))
    assert pg.evaluate_proposal_generation(c2_ok, world, now=NOW)[0].outcome is pg.EligibilityOutcome.GENERATE_PROPOSAL

    # C1/C4 static USER_CONFIRMED PREFERENCE rejected on high-risk targets (outside_guidance_block/exe/cmd).
    pref_ev = (
        _ev(1, src=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.PREFERENCE),
        _ev(2, src=pg.EvidenceChannel.OPERATOR_LESSON_CONFIRM, claim=pg.ClaimType.PREFERENCE),
    )
    for bad_spec in (
        replace(spec, outside_guidance_block=True),
        replace(spec, executable=True),
        replace(spec, command_reference=True),
    ):
        req = pg.ProposalRequest(
            "dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
            pg.ProposalScope.CHECKOUT, "pref", evidence=pref_ev, targets=(bad_spec,),
        )
        assert pg.evaluate_proposal_generation(req, world, now=NOW)[0].outcome is bad_ev
    # C4 dynamic USER_CONFIRMED PREFERENCE rejected; C1 static low-risk positive twin succeeds.
    c4_dyn = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.TOOL_GUIDANCE_UPDATE, pg.ComponentId.C4,
        pg.ProposalScope.OWNER, "c4-dyn", evidence=pref_ev, targets=(),
    )
    assert pg.evaluate_proposal_generation(c4_dyn, world, now=NOW)[0].outcome is bad_ev
    c1_ok = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1,
        pg.ProposalScope.CHECKOUT, "c1-ok", evidence=pref_ev, targets=(spec,),
    )
    assert pg.evaluate_proposal_generation(c1_ok, world, now=NOW)[0].outcome is pg.EligibilityOutcome.GENERATE_PROPOSAL


def _ho_obs(
    tid: str, did: str, ref: ho.LessonRef, *, arm: ho.HoldoutArm = ho.HoldoutArm.SHOW,
    kind: ho.CandidateKind = ho.CandidateKind.LESSON, excl: bool = False,
    delivered: bool = True, in_denom: bool = True, pver: str = "p1",
    out: ho.TaskOutcomeValue = ho.TaskOutcomeValue.SUCCESS, rep: bool | None = None, usr: bool | None = None,
) -> ho.HoldoutTrialObservation:
    ev = ho.ExposureEvidence.READ_ACK if delivered else ho.ExposureEvidence.UNKNOWN
    return ho.HoldoutTrialObservation(
        tid, did, 1, pver, ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, ref, arm, delivered, 1.0, 0.5, ev,
        ho.ObservationCompleteness.COMPLETE, out, candidate_kind=kind, is_excluded=excl, in_denominator=in_denom,
        repeat_error=rep, user_correction=usr,
    )


def test_p1_4_holdout_batch_pipeline_violations_propagated() -> None:
    """P1-4: every per-trial, per-task, and per-lesson violation surfaces in batch.pipeline_violations."""
    ref = ho.LessonRef("les-p14", 0, 1, D_1)
    bad_batches = (
        ("inconsistent_task_assignment", (
            _ho_obs("t1", "d1", ref, arm=ho.HoldoutArm.SHOW, delivered=True),
            _ho_obs("t1", "d2", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False),
        )),
        ("conflicting_task_outcomes", (
            _ho_obs("t2", "d1", ref, out=ho.TaskOutcomeValue.SUCCESS),
            _ho_obs("t2", "d2", ref, out=ho.TaskOutcomeValue.FAILURE),
        )),
        ("mixed_policy_versions", (
            _ho_obs("t3a", "d1", ref, pver="p1"), _ho_obs("t3b", "d2", ref, pver="p2"),
        )),
        ("unexcluded_item_in_excluded_arm", (
            _ho_obs("t4", "d1", ref, arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, excl=False, in_denom=False),
        )),
        ("skill_in_excluded_arm", (
            _ho_obs("t5", "d1", ref, kind=ho.CandidateKind.SKILL,
                    arm=ho.HoldoutArm.EXCLUDED_ALWAYS_SHOW, excl=False, in_denom=False),
        )),
    )
    for code, batch in bad_batches:
        ev = ho.evaluate_holdout_batch(batch)
        assert code in ev.pipeline_violations
    ok_ev = ho.evaluate_holdout_batch((
        _ho_obs("t-ok-s", "d1", ref, arm=ho.HoldoutArm.SHOW, delivered=True),
        _ho_obs("t-ok-h", "d2", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False),
    ))
    assert ok_ev.pipeline_violations == () and ok_ev.evaluations[0].pipeline_has_valid_assignments


def test_p2_1_ghost_slices_orphan_sessions_and_domain_pins() -> None:
    """P2-1: invalid receipts/unverified obs create no ghost slices; orphans land once; domain checks pins."""
    sref = mt.SkillRef("sk-1", 0, 1, D_1)
    rd = ResourceDigest("SKILL.md", D_2)
    base_inp = mt.MetricsOracleInput(
        mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT,
        repo_configs=(mt.RepoObservationConfig("r1"),), skill_versions=(),
        deliveries=(mt.SkillDeliveryRecord(
            "d1", "t1", "work", "r1", "claude", "linux", "u1", SelectorPath.RULES, (sref,),
        ),),
        send_receipts=(
            mt.SkillSendReceiptRecord("rc-bad-os", "d1", "t1", "u1", "r1", "claude", "windows",
                                      sref, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),
            mt.SkillSendReceiptRecord("rc-ok", "d1", "t1", "u1", "r1", "claude", "linux",
                                      sref, mt.ReadMode.DELIVERY, mt.SendStatus.SERVED_ONLY, (rd,)),
        ),
        read_acks=(), agent_claims=(),
        observed_skill_uses=(mt.ObservedSkillUseRecord(
            "o-unv", "t1", "d1", "r1", "claude", "linux", "u1", sref, (rd,), mt.CaptureTier.UNVERIFIED, False,
        ),),
        skill_patches=(),
        tasks=(
            mt.TaskObservationRecord("t-bug", "r1", "claude", "linux", "bugfix", "2026-W49",
                                     mt.CaptureTier.VERIFIED_HOST, observed_outcome=mt.OutcomeValue.SUCCESS),
            mt.TaskObservationRecord("t-doc", "r1", "claude", "linux", "docs", "2026-W49", mt.CaptureTier.VERIFIED_HOST,
                                     observed_outcome=mt.OutcomeValue.SUCCESS),
        ),
        sessions=(mt.SessionTelemetryRecord(D_3, "t-orphan", "r1", "claude", "linux", "2026-W49", turns=5),),
        rehearsals=(), invocations=(), approvals=(), durability=mt.DurabilityObservation(None),
    )
    res = mt.compute_metrics_oracle(base_inp)
    assert res.funnel_audit.invalid_send_receipt_count == 1 and res.funnel_audit.unverified_observed_count == 1
    assert [s.os_name for s in res.skill_slices] == ["linux"]
    sess_by_kind = {p.task_kind: p.session_count for p in res.passive_slices}
    assert sess_by_kind == {"bugfix": 0, "docs": 0, "unknown": 1}
    for bad_path, bad_sha, bad_commit in (
        ("docs/other.md", mt.PINNED_SPEC_SHA256, mt.PINNED_BASE_COMMIT),
        (mt.PINNED_SPEC_PATH, "0" * 64, mt.PINNED_BASE_COMMIT),
        (mt.PINNED_SPEC_PATH, mt.PINNED_SPEC_SHA256, "0" * 40),
    ):
        with pytest.raises(BrainError) as bad_pin:
            mt.MetricsOracleInput(bad_path, bad_sha, bad_commit, (), (), (), (), (), (), (), (), (),
                                  (), (), (), (), mt.DurabilityObservation(None))
        assert bad_pin.value.code is ErrorCode.UNSUPPORTED_VERSION


def test_p2_2_carryover_interleaved_and_secondary_diagnostics() -> None:
    """P2-2: interleaved deliveries isolate prior vs later seqs; SecondaryDiagnostics exposes arm rates."""
    ref = ho.LessonRef("les-cd", 0, 1, D_1)
    sim = ho.HoldoutSimulator(seed=7, policy=ho.HoldoutPolicyConfig(
        "pv-cd", ho.HoldoutPolicyMode.OPTION_I_FOCAL_PER_TASK, 0.01, carryover_cooldown_tasks=2,
    ))
    cands = (ho.HoldoutCandidate(ref, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE),)

    def _req(did: str, tid: str, key: str) -> ho.DeliveryRequest:
        r_dig = ho.compute_request_digest(
            mode=ho.PrepareTaskMode.WORK, task_id=tid, principal_id="u1",
            repo_id="repo-1", checkout_id="chk-1", candidates=cands,
        )
        idem = f"00000000-0000-4000-8000-{int(key[1:]):012d}"
        return ho.DeliveryRequest(did, tid, "u1", "repo-1", "chk-1", idem, ho.PrepareTaskMode.WORK, cands, r_dig)

    r_t2_d1 = sim.assign_delivery(_req("d1", "task-2", "k1"))
    r_t3 = sim.assign_delivery(_req("d2", "task-3", "k2"))
    r_t4 = sim.assign_delivery(_req("d3", "task-4", "k3"))
    r_t2_d2 = sim.assign_delivery(_req("d4", "task-2", "k4"))
    r_t5 = sim.assign_delivery(_req("d5", "task-5", "k5"))
    assert not r_t2_d1.carryover_detected and r_t3.carryover_detected and r_t4.carryover_detected
    assert not r_t2_d2.carryover_detected and r_t5.carryover_detected

    batch_rep = build_holdout_report((
        _ho_obs("ta", "da", ref, arm=ho.HoldoutArm.SHOW, delivered=True, rep=False, usr=True),
        _ho_obs("tb", "db", ref, arm=ho.HoldoutArm.HOLDOUT, delivered=False, rep=True, usr=False),
    ))
    sd = batch_rep.lessons[0].secondary_diagnostics
    assert (sd.show_repeat_error_known, sd.show_repeat_error_rate) == (1, 0.0)
    assert (sd.holdout_repeat_error_known, sd.holdout_repeat_error_rate) == (1, 1.0)
    assert (sd.show_user_correction_known, sd.show_user_correction_rate) == (1, 1.0)
    assert (sd.holdout_user_correction_known, sd.holdout_user_correction_rate) == (1, 0.0)
    bad_diag = ho.evaluate_holdout_batch((
        _ho_obs("tc", "dc1", ref, rep=True), _ho_obs("tc", "dc2", ref, rep=False),
    ))
    assert "conflicting_secondary_diagnostics" in bad_diag.pipeline_violations


def test_p2_3_boundary_and_fail_closed_invariants() -> None:
    """P2-3: ==expires_at, missing apply kwargs, ALWAYS_HIGH risk_level, matrix conflict, non-UTF-8 fail closed."""
    world, spec = _prop_world()
    req = pg.ProposalRequest(
        "dan", "repo-1", pg.SignalKind.REPEATED_USER_CORRECTIONS, pg.ComponentId.C1, pg.ProposalScope.CHECKOUT, "ok",
        evidence=(_ev(1), _ev(2)), targets=(spec,), client_risk_hint="low",
    )
    _, rec, _ = pg.evaluate_proposal_generation(req, world, now=NOW)
    assert rec is not None
    # Exact expires_at boundary fails closed on approve; -1s positive twin succeeds.
    eq_app = pg.approve_proposal(
        rec, world, approval=rec.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
        signer_id="s1", now=rec.challenge_preview.expires_at, consumed_nonces=set(),
    )
    assert not eq_app[1].accepted and eq_app[1].error_reason == "approval_expired"
    approved, ok_p = pg.approve_proposal(
        rec, world, approval=rec.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
        signer_id="s1", now=rec.challenge_preview.expires_at - timedelta(seconds=1), consumed_nonces=set(),
    )
    assert approved is not None and ok_p.accepted
    ap_msg = pg.build_apply_challenge(approved, nonce="n-eq", now=NOW)
    assert pg.apply_proposal(approved, world)[1].error_reason == "apply_approval_or_grant_required"
    miss_meta_cases: tuple[tuple[datetime | None, ka.ApprovalChannel | None, set[str] | None], ...] = (
        (None, ka.ApprovalChannel.SSH_KEY, set()),
        (NOW, None, set()),
        (NOW, ka.ApprovalChannel.SSH_KEY, None),
    )
    for miss_now, miss_ch, miss_nonces in miss_meta_cases:
        assert pg.apply_proposal(
            approved, world, apply_approval=ap_msg, now=miss_now,
            apply_channel=miss_ch, consumed_nonces=miss_nonces,
        )[1].error_reason == "apply_approval_metadata_required"
    # High-risk proposal must reject TERMINAL apply_channel at apply phase too.
    hi_req = replace(req, component=pg.ComponentId.C2, signal=pg.SignalKind.GUARDRAIL_GAP_OBSERVED)
    _, hi_rec, _ = pg.evaluate_proposal_generation(hi_req, world, now=NOW)
    assert hi_rec is not None
    hi_app, _ = pg.approve_proposal(
        hi_rec, world, approval=hi_rec.challenge_preview, channel=ka.ApprovalChannel.SSH_KEY,
        signer_id="s1", now=NOW, consumed_nonces=set(),
    )
    assert hi_app is not None
    hi_msg = pg.build_apply_challenge(hi_app, nonce="n-hi", now=NOW)
    bad_ch = pg.apply_proposal(hi_app, world, apply_approval=hi_msg, now=NOW, consumed_nonces=set(),
                               apply_channel=ka.ApprovalChannel.TERMINAL, apply_signer_id=None)[1]
    assert bad_ch.error_reason == "channel_forbidden_for_risk_or_layer2"
    assert pg.apply_proposal(
        approved, world, apply_approval=ap_msg, now=ap_msg.expires_at, consumed_nonces=set(),
        apply_channel=ka.ApprovalChannel.SSH_KEY, apply_signer_id="s1",
    )[1].error_reason == "approval_expired"
    assert pg.apply_proposal(
        approved, world, apply_approval=ap_msg, now=NOW, consumed_nonces=set(),
        apply_channel=ka.ApprovalChannel.SSH_KEY, apply_signer_id=None,
    )[1].error_reason == "signer_id_required"
    assert pg.apply_proposal(
        approved, world, apply_approval=ap_msg, now=NOW, consumed_nonces=set(),
        apply_channel=ka.ApprovalChannel.SSH_KEY, apply_signer_id="s1",
    )[1].accepted

    with pytest.raises(BrainError):
        mt.ApprovalAuditRecord("a-low", ka.ApprovalAction.SKILL_PUBLISH, ka.ApprovalChannel.PASSKEY_UV,
                               ka.AssuranceLevel.HUMAN_VERIFIED, ka.RiskLevel.LOW)
    assert mt.ApprovalAuditRecord("a-ok", ka.ApprovalAction.SKILL_PUBLISH, ka.ApprovalChannel.PASSKEY_UV,
                                  ka.AssuranceLevel.HUMAN_VERIFIED, ka.RiskLevel.HIGH).risk_level is ka.RiskLevel.HIGH

    cand, pol, _, _ = _pub_ctx()
    e1 = pb.ResourceDistributionEntry(D_1, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED,
                                      "MIT", True, True)
    e2 = replace(e1, license_spdx="Apache-2.0")
    with pytest.raises(BrainError):
        app.build_rights_matrix(policy=pol, standalone_entries=(e1, e2))
    assert len(app.build_rights_matrix(policy=pol, standalone_entries=(e1, e1))[0]) == 1

    with pytest.raises(BrainError):
        pb.PublicBundleFile("skills/a/x.bin", b"\xff\xfe").to_dict()
    ok_file = pb.PublicBundleFile("skills/a/x.txt", b"ok")
    assert ok_file.to_dict()["encoding"] == "utf-8" and len(cand.public_name) > 0
