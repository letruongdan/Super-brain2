"""Dedicated Round-33 regression & witness tests for Stream D and C <-> D boundary matrices."""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.application import sp6_proposals as pg_app
from superbrain.application import sp6_public_bundle as pb_app
from superbrain.core import _kernel_approval as ka
from superbrain.core import kernel as kern
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.proposals import ManagedFormat, ProposalStatus
from superbrain.domain.improvement import proposal_gen as pg
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.improvement.proposal_gen import _drift as pg_drift
from superbrain.domain.improvement.proposal_gen import oracle as pg_oracle

_D1, _D2, _D3 = "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64
_TS0, _NOW = "2026-12-06T00:00:00.000000Z", datetime(2026, 12, 6, 0, 1, tzinfo=UTC)
_DEST = "github.com/superbrain/pub"
_MATRIX_FX = Path(__file__).resolve().parents[1] / "fixtures" / "sp6" / "proposal_gen" / "eligibility_matrix.json"


def _ev2() -> tuple[pg.EvidenceItem, ...]:
    return tuple(
        pg.EvidenceItem(
            f"ev-{i}", "dan", "repo-1", f"t-{i}", f"s-{i}", pg.EvidenceChannel.CAPTURE_ADAPTER,
            pg.ClaimType.TECHNICAL, _D1, "verified_host", native_host_receipt_id=f"nhr-{i}",
            check_failed_before_fix=True, check_passed_after_fix=True, command_matched=True,
        )
        for i in (1, 2)
    )


def _static_wr(comp: pg.ComponentId, sig: pg.SignalKind, *, fmt: ManagedFormat = ManagedFormat.MARKDOWN,
               slice_dig: str | None = _D1) -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot(
        "st-d", "dan", "repo-1", 1, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
        connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),),
    )
    tgt = pg.TargetSpec("/repo", "AGENTS.md", fmt, "blk-0", _D2, False, None, None, "pid-r",
                        managed_slice_digest=slice_dig)
    snap = pg.TargetSnapshotEntry("/repo", "AGENTS.md", False, None, None, "pid-r", managed_slice_digest=slice_dig)
    req = pg.ProposalRequest("dan", "repo-1", sig, comp, pg.ProposalScope.CHECKOUT, "static-sum",
                             evidence=_ev2(), targets=(tgt,))
    return pg.WorldSnapshot(policy=pol, targets=(snap,)), req


def _c6_wr(sid: str = "sk-d6") -> tuple[pg.WorldSnapshot, pg.ProposalRequest]:
    pol = pg.PolicySnapshot("st-d", "dan", "repo-1", 1, 1, ka.RISK_POLICY_VERSION, RepoFlags(),
                            connected_harnesses=(pg.ConnectedHarnessState("cc", "1.0", _D1, ka.Layer2State.VERIFIED),))
    res = (kern.ResourceDigest("docs/r0.md", _D1),)
    sk = pg.SkillRevisionSpec(
        sid, 0, 1, _D1, has_script=True, project_content_clean=True,
        resource_digests=res, target_scope=pg.ProposalScope.PUBLIC,
    )
    req = pg.ProposalRequest("dan", "repo-1", pg.SignalKind.SKILL_PUBLISH_TO_PUBLIC, pg.ComponentId.C6,
                             pg.ProposalScope.PUBLIC, "c6-pub", evidence=_ev2(), skill=sk)
    return pg.WorldSnapshot(policy=pol, skill_resource_digests=res), req


def test_r33_d_legacy_static_low_risk_policy_and_format_twins() -> None:
    """D P1-1 & P2-3: reject legacy LOW c1/c4 RAW or missing-slice across pending, approved, and grant."""
    for comp, sig in ((pg.ComponentId.C1, pg.SignalKind.REPEATED_USER_CORRECTIONS),
                      (pg.ComponentId.C4, pg.SignalKind.TOOL_GUIDANCE_UPDATE)):
        w_ok, req_ok = _static_wr(comp, sig, fmt=ManagedFormat.MARKDOWN, slice_dig=_D1)
        _, rec_ok, _ = pg.evaluate_proposal_generation(req_ok, w_ok, now=_NOW)
        assert rec_ok is not None and rec_ok.risk_level is ka.RiskLevel.LOW

        # Separate RAW vs missing-slice twins at generation, approval, apply, and grant binding.
        w_raw, req_raw = _static_wr(comp, sig, fmt=ManagedFormat.RAW, slice_dig=_D1)
        _, rec_raw, g_raw = pg.evaluate_proposal_generation(req_raw, w_raw, now=_NOW)
        assert g_raw.accepted and rec_raw is not None and rec_raw.risk_level is ka.RiskLevel.HIGH

        w_nosl, req_nosl = _static_wr(comp, sig, fmt=ManagedFormat.MARKDOWN, slice_dig=None)
        _, rec_ns, g_ns = pg.evaluate_proposal_generation(req_nosl, w_nosl, now=_NOW)
        assert not g_ns.accepted and rec_ns is None

        # Construct legacy pre-R32 LOW-risk records with RAW or missing slice and check pending/approved/grant gates.
        assert rec_ok.change_proposal is not None
        cp_ok = rec_ok.change_proposal
        legacy_raw = dataclasses.replace(
            rec_ok, risk_level=ka.RiskLevel.LOW,
            pinned_targets=(dataclasses.replace(rec_ok.pinned_targets[0], managed_format=ManagedFormat.RAW),),
            change_proposal=dataclasses.replace(
                cp_ok, targets=(dataclasses.replace(cp_ok.targets[0], managed_format=ManagedFormat.RAW),),
            ),
        )
        legacy_nosl = dataclasses.replace(
            rec_ok, risk_level=ka.RiskLevel.LOW,
            pinned_targets=(dataclasses.replace(rec_ok.pinned_targets[0], managed_slice_digest=None),),
            change_proposal=dataclasses.replace(
                cp_ok, targets=(dataclasses.replace(cp_ok.targets[0], managed_slice_digest=None),),
            ),
        )
        for bad_rec, bad_world in ((legacy_raw, w_raw), (legacy_nosl, w_nosl)):
            assert pg_drift.check_record_risk_policy(bad_rec) is not None
            _, o_p2 = pg.approve_proposal(
                bad_rec, bad_world, approval=bad_rec.challenge_preview, channel=ka.ApprovalChannel.SSH_SK,
                signer_id="s1", now=_NOW, consumed_nonces=set(),
            )
            assert not o_p2.accepted and o_p2.error_reason == "policy_drift:c1_c4_non_markdown_requires_high_risk"

            rcpt_id = pg_drift.expected_phase2_receipt_id(bad_rec)
            app_bad = dataclasses.replace(bad_rec, status=ProposalStatus.APPROVED, approval_receipt_id=rcpt_id)
            p3_ch = pg.build_apply_challenge(app_bad, nonce="n-leg-p3", now=_NOW)
            grant = pg.RecoveryGrant(
                "j-leg", app_bad.proposal_id, p3_ch.subject_id, p3_ch.action, p3_ch.trust_generation,
                ka.RecoveryScope.CONTINUE, bad_world.policy.store_id, bad_world.policy.owner_id,
                p3_ch.subject_revision, p3_ch.resource_digests, p3_ch.target_files, rcpt_id,
            )
            w_g = dataclasses.replace(bad_world, policy=dataclasses.replace(
                bad_world.policy, active_recovery_grants=(grant,)))
            _, o_p3 = pg.apply_proposal(
                app_bad, w_g, grant_trust_generation=1, recovery_grant=grant, apply_approval=p3_ch,
                apply_channel=ka.ApprovalChannel.SSH_SK, apply_signer_id="s1", now=_NOW, consumed_nonces=set(),
            )
            assert not o_p3.accepted and o_p3.error_reason == "policy_drift:c1_c4_non_markdown_requires_high_risk"

    # Matrix parity check on allowed_channels_summary, layer2_condition, and q25_constraint across runtime + JSON.
    mat_dto = pg_app.build_eligibility_matrix_report()
    by_id = {r.row_id: r for r in pg_oracle.COMPONENT_ELIGIBILITY_MATRIX}
    fx_rows = {r["row_id"]: r for r in json.loads(_MATRIX_FX.read_text(encoding="utf-8"))["matrix_rows"]}
    for dto_row in mat_dto.matrix:
        dom_row = by_id[dto_row.row_id]
        assert (dto_row.q25_constraint, dto_row.layer2_condition, dto_row.allowed_channels_summary) == (
            dom_row.q25_constraint, dom_row.layer2_condition, dom_row.allowed_channels_summary)
        if dto_row.row_id in fx_rows:
            assert fx_rows[dto_row.row_id]["q25_constraint"] == dom_row.q25_constraint


def test_r33_d_world_validation_order_and_boundary_c_d_matrix() -> None:
    """D P2-1/P2-2/C1 P2-4/C2 P2-6: 1024/1025 caps before element checks, Phase 2+3 isolation, GRANT, D->C."""
    w_c1, req_c1 = _static_wr(pg.ComponentId.C1, pg.SignalKind.REPEATED_USER_CORRECTIONS)
    w_c6, req_c6 = _c6_wr()
    _, rec_c1, _ = pg.evaluate_proposal_generation(req_c1, w_c1, now=_NOW)
    _, rec_c6, _ = pg.evaluate_proposal_generation(req_c6, w_c6, now=_NOW)
    assert rec_c1 is not None and rec_c6 is not None

    w_1025_t = dataclasses.replace(w_c1, targets=cast(Any, tuple(w_c1.targets * 1024) + ("bad-target",)))
    assert pg.evaluate_proposal_generation(req_c1, w_1025_t, now=_NOW)[2].error_reason == "target_limit_exceeded"
    w_1025_s = dataclasses.replace(
        w_c6, skill_resource_digests=cast(Any, tuple(w_c6.skill_resource_digests * 1024) + ("bad-res",)))
    assert pg.evaluate_proposal_generation(req_c6, w_1025_s, now=_NOW)[2].error_reason == "resource_limit_exceeded"
    w_bad_t = dataclasses.replace(w_c1, targets=cast(Any, ("bad-target",)))
    with pytest.raises(BrainError, match="invalid_world_target"):
        pg.evaluate_proposal_generation(req_c1, w_bad_t, now=_NOW)
    with pytest.raises(BrainError, match="invalid_world_target"):
        pg_drift.detect_policy_and_target_drift(rec_c1, w_bad_t)
    w_bad_s = dataclasses.replace(w_c6, skill_resource_digests=cast(Any, ("bad-res",)))
    with pytest.raises(BrainError, match="invalid_skill_resource_digest"):
        pg.evaluate_proposal_generation(req_c6, w_bad_s, now=_NOW)
    with pytest.raises(BrainError, match="invalid_skill_resource_digest"):
        pg_drift.detect_policy_and_target_drift(rec_c6, w_bad_s)

    # 2. Full Phase-2 + Phase-3 C<->D boundary matrix + STATIC CONTINUE / CONTINUE_OR_ROLLBACK grants.
    for w_cur, rec_cur in ((w_c1, rec_c1), (w_c6, rec_c6)):
        for bad_kw, call_now, exp_tag in (
            ({"subject_id": "sub-other"}, _NOW, "approval_message_subject_mismatch"),
            ({"resource_digests": (kern.ResourceDigest("tamper", _D3),)}, _NOW, "approval_message_subject_mismatch"),
            ({"action": ka.ApprovalAction.POLICY_CHANGE}, _NOW, "approval_message_subject_mismatch"),
            ({}, rec_cur.challenge_preview.expires_at, "approval_expired"),
        ):
            nonces_p2: set[str] = set()
            bad_m = dataclasses.replace(rec_cur.challenge_preview, **bad_kw) if bad_kw else rec_cur.challenge_preview
            _, o2 = pg.approve_proposal(rec_cur, w_cur, approval=bad_m, channel=ka.ApprovalChannel.SSH_SK,
                                        signer_id="s1", now=call_now, consumed_nonces=nonces_p2)
            assert not o2.accepted and o2.error_reason == exp_tag and not nonces_p2

        ok_p2, _ = pg.approve_proposal(
            rec_cur, w_cur, approval=rec_cur.challenge_preview,
            channel=ka.ApprovalChannel.SSH_SK, signer_id="s1", now=_NOW, consumed_nonces=set(),
        )
        assert ok_p2 is not None
        p3_ch = pg.build_apply_challenge(ok_p2, nonce="n-p3-ok", now=_NOW)
        p3_cases: tuple[tuple[dict[str, Any], datetime, str], ...] = (
            ({"subject_id": "sub-other"}, _NOW, "apply_approval_mismatch"),
            ({"resource_digests": (kern.ResourceDigest("tamper", _D3),)}, _NOW, "apply_approval_mismatch"),
            ({"action": ka.ApprovalAction.POLICY_CHANGE, "recovery_scope": ka.RecoveryScope.NONE},
             _NOW, "apply_approval_mismatch"),
            ({}, p3_ch.expires_at, "approval_expired"),
        )
        for bad_kw, call_now, exp_tag in p3_cases:
            nonces_p3: set[str] = set()
            bad_p3 = dataclasses.replace(p3_ch, **bad_kw) if bad_kw else p3_ch
            _, o3 = pg.apply_proposal(
                ok_p2, w_cur, grant_trust_generation=1, apply_approval=bad_p3,
                apply_channel=ka.ApprovalChannel.SSH_SK, apply_signer_id="s1", now=call_now, consumed_nonces=nonces_p3,
            )
            assert not o3.accepted and o3.error_reason == exp_tag and not nonces_p3

    # Valid STATIC RecoveryScope.CONTINUE and CONTINUE_OR_ROLLBACK grants.
    app_c1, _ = pg.approve_proposal(rec_c1, w_c1, approval=rec_c1.challenge_preview,
                                    channel=ka.ApprovalChannel.SSH_SK, signer_id="s1", now=_NOW, consumed_nonces=set())
    assert app_c1 is not None
    p3_c1 = pg.build_apply_challenge(app_c1, nonce="n-sc", now=_NOW)
    for rec_scope in (ka.RecoveryScope.CONTINUE, ka.RecoveryScope.CONTINUE_OR_ROLLBACK):
        nb: set[str] = set()
        grant = pg.issue_recovery_grant(
            app_c1, w_c1, journal_id=f"j-{rec_scope.value}",
            apply_approval=dataclasses.replace(p3_c1, recovery_scope=rec_scope, nonce=f"ns-{rec_scope.value}"),
            channel=ka.ApprovalChannel.SSH_SK, signer_id="s1", now=_NOW, consumed_nonces=nb,
        )
        w_g = dataclasses.replace(w_c1, policy=dataclasses.replace(w_c1.policy, active_recovery_grants=(grant,)))
        done_g, o_g = pg.apply_proposal(app_c1, w_g, grant_trust_generation=1, recovery_grant=grant)
        assert o_g.accepted and done_g is not None and done_g.status is ProposalStatus.APPLIED
        assert grant.recovery_scope is rec_scope and f"ns-{rec_scope.value}" in nb

    # Independent Phase 3 failure when policy drifts AFTER valid Phase 2 approval.
    w_drifted = dataclasses.replace(w_c1, policy=dataclasses.replace(w_c1.policy, restore_epoch=2))
    _, o_drift = pg.apply_proposal(app_c1, w_drifted, grant_trust_generation=1, apply_approval=p3_c1,
                                   apply_channel=ka.ApprovalChannel.SSH_SK, apply_signer_id="s1",
                                   now=_NOW, consumed_nonces=set())
    assert not o_drift.accepted and o_drift.error_reason == "policy_drift:restore_epoch"

    # D -> C POLICY_CHANGE rejected WITH commit/emit/registry hooks verifying zero side effects.
    body = b"# Clean\nSafe.\n"
    dig = digest_bytes(body)
    ri = pb.SkillResourceInput("SKILL.md", body, dig, False)
    sref = pb.SkillRef("sk-dc", 0, 1, pb.compute_skill_source_digest((ri,)))
    cand_c = pb.SkillCandidate(
        sref, "clean-dc", "S.", "dan", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE,
        (ri,), frozenset((LineageRef("dan", "repo-1", ObjectRef("skill_blob", "o1", 1, dig)),)),
    )
    mat_c = {dig: pb.ResourceDistributionEntry(
        dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "MIT", True, True, "sp5-dc", None)}
    pol_c = pb.PolicyBundleState("st-c", "dan", 1, pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "MIT"),
                                 repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "dan", True, True)})
    main_c = pb.MainStoreSkillSnapshot(1, {sref: cand_c}, {dig: body})
    st_c = pb.stage_public_bundle([cand_c], policy=pol_c, lock=pb.LockHwmState(), rights_matrix=mat_c,
                                  target_destination=_DEST, published_at=_TS0, main_store=main_c)
    bad_msg = ka.ApprovalMessage(
        pol_c.store_id, pol_c.owner_id, pol_c.trust_generation, ka.ApprovalAction.POLICY_CHANGE,
        st_c.approval_subject_id, 1, st_c.approval_resource_digests, (), ka.RiskLevel.HIGH,
        pol_c.risk_policy_version, ka.RecoveryScope.NONE, "n-dc-bad", _NOW + timedelta(seconds=300),
    )
    bad_apr = pb.SkillPublishApproval(
        "apr-dc", "dan", ka.ApprovalChannel.PASSKEY_UV, ka.AssuranceLevel.HUMAN_VERIFIED,
        bad_msg, _DEST, st_c.manifest_digest, dict(st_c.filtered_bytes_by_path), (sref,),
    )
    commits: list[int] = []
    emits: list[int] = []
    reg = [pb.ExternalPublishedRegistry(_DEST)]
    def _emit_dc(a: pb.PublicBundleArchive) -> bool:
        reg[0] = reg[0].record_received(a)
        emits.append(1)
        return True
    def _commit_dc(_p: pb.PolicyBundleState, _l: pb.LockHwmState) -> None:
        commits.append(1)
    out_dc, dto_dc = pb_app.publish_public_bundle_checked(
        st_c, export_id="e-dc", approval=bad_apr, current_candidates=[cand_c], policy=pol_c,
        lock=pb.LockHwmState(), rights_matrix=mat_c, now=_NOW, completed_at=_TS0, main_store=main_c,
        emit_fn=_emit_dc, on_intent_committed=_commit_dc,
        pre_emit_state_fn=lambda: (pol_c, mat_c, main_c, pb.LockHwmState()), dispatch_now_fn=lambda: _NOW,
    )
    assert out_dc is None and dto_dc.reject_code == "approval_invalid"
    assert not commits and not emits and not reg[0].published_bundles
