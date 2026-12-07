"""Regression suite (positive + negative twins) for SP6 Round-3 independent review findings."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from superbrain.application import sp6_public_bundle as app
from superbrain.core import _kernel_approval as ka
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.domain.improvement import public_bundle as pb
from superbrain.domain.measurement import holdout as ho

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
TS, DONE_TS = "2026-12-06T12:00:00.000000Z", "2026-12-06T12:00:05.000000Z"
DEST = "github.com/superbrain-public/skills"


def _cand(
    *, pname: str = "clean-skill", rel_path: str = "SKILL.md", raw: bytes = b"# Clean\nGuide.\n", sid: str = "sk-1"
) -> tuple[pb.SkillCandidate, pb.PolicyBundleState, dict[str, pb.ResourceDistributionEntry]]:
    dig = digest_bytes(raw)
    res = pb.SkillResourceInput(rel_path, raw, dig, False, False)
    sref = pb.SkillRef(sid, 1, 1, pb.compute_skill_source_digest((res,)))
    lin = frozenset({LineageRef("own-1", "repo-1", ObjectRef("skill_blob", "obj-1", 1, dig))})
    cand = pb.SkillCandidate(
        sref, pname, "Clean guide.", "own-1", pb.SkillScope.OWNER, pb.SkillLifecycleState.ACTIVE, (res,), lin,
    )
    pol = pb.PolicyBundleState(
        store_id="st-1", owner_id="own-1", trust_generation=1,
        o1_policy=pb.O1LicensePolicy(pb.O1DecisionStatus.OWNER_APPROVED, "Apache-2.0"),
        repo_policies={"repo-1": pb.RepoExportPolicy("repo-1", "own-1", True, True)},
    )
    mat = {dig: pb.ResourceDistributionEntry(
        dig, pb.ResourceOrigin.OWNER_AUTHORED, pb.RightsStatus.VERIFIED, "Apache-2.0", True, True, "owner-authored",
    )}
    return cand, pol, mat


def _sign(st: pb.StagedPublicBundle, pol: pb.PolicyBundleState, ref: pb.SkillRef) -> pb.SkillPublishApproval:
    msg = ka.ApprovalMessage(
        store_id=pol.store_id, owner_id=pol.owner_id, action=ka.ApprovalAction.SKILL_PUBLISH,
        risk_level=ka.RiskLevel.HIGH, risk_policy_version=pol.risk_policy_version,
        trust_generation=pol.trust_generation, subject_id=st.approval_subject_id, subject_revision=1,
        resource_digests=st.approval_resource_digests, target_files=(), recovery_scope=ka.RecoveryScope.NONE,
        expires_at=NOW + timedelta(minutes=10), nonce="n-r3",
    )
    return pb.SkillPublishApproval(
        "apr-r3", "sig-1", ka.ApprovalChannel.PASSKEY_UV, ka.assurance_for(ka.ApprovalChannel.PASSKEY_UV),
        msg, DEST, st.manifest_digest, st.filtered_bytes_by_path, (ref,),
    )


def test_round3_p1_1_path_symmetry_digits_and_split_secrets() -> None:
    """P1-1: benign digit slugs/destinations pass both paths; /-split high-entropy tokens fail both."""
    priv_fn = app.make_privacy_public_filter()
    benign_cases = (
        ("guide-2026", "references/getting_started_guide.md", "github.com/org-2026/superbrain-public-skills"),
        ("clean-skill", "v2026/getting_started_with_superbrain.md", DEST),
        ("rfc-1234", "docs/2026-12-06/README.md", DEST),
    )
    for pname, rel_path, dest in benign_cases:
        cand, pol, mat = _cand(pname=pname, rel_path=rel_path)
        assert priv_fn(cand.resources[0].raw_bytes, rel_path) == cand.resources[0].raw_bytes
        st = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=dest, published_at=TS, filter_fn=priv_fn,
        )
        app.assert_archive_privacy_clean(st.archive)

    secret_paths = (
        ("references/AKIA/IOSF/ODNN/7EXA/MPLE.md", None),
        ("references/sk-proj-a1b2/c3d4e5f6/g7h8i9j0/k1l2m3n4.md", None),
        ("references/JBSWY3DPFQQFO33SNRSCC4TBMZXW6YTN.md", None),
        ("references/xy9zabcdef8ghijk.md", FilterPolicy(entropy_min_length=16, entropy_min_bits=3.5)),
    )
    for sec_path, custom_policy in secret_paths:
        sec_fn = app.make_privacy_public_filter(custom_policy)
        cand, pol, mat = _cand(rel_path=sec_path)
        with pytest.raises(pb.PublicBundleError) as e_f:
            sec_fn(cand.resources[0].raw_bytes, sec_path)
        assert e_f.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED
        st = pb.stage_public_bundle(
            [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat,
            target_destination=DEST, published_at=TS, filter_fn=lambda b, _p: b,
        )
        with pytest.raises(pb.PublicBundleError) as e_a:
            app.assert_archive_privacy_clean(st.archive, custom_policy)
        assert e_a.value.reject_code is pb.RejectCode.PRIVACY_FILTER_REJECTED


def test_round3_p1_2_carryover_across_four_concurrent_tasks() -> None:
    """P1-2: 4 overlapping tasks preserve earliest show delivery and cooldown carryover without eviction."""
    d_1, d_2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    l1, l_oth = ho.LessonRef("les-1", 0, 1, d_1), ho.LessonRef("les-oth", 0, 1, d_2)
    c_l1 = ho.HoldoutCandidate(l1, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE)
    c_oth = ho.HoldoutCandidate(l_oth, ho.CandidateKind.LESSON, ho.LessonLifecycleState.ACTIVE)

    def mk_req(did: str, tid: str, knum: int, cands: tuple[ho.HoldoutCandidate, ...]) -> ho.DeliveryRequest:
        dig = ho.compute_request_digest(
            mode=ho.PrepareTaskMode.WORK, task_id=tid, principal_id="u1",
            repo_id="r1", checkout_id="chk-p12", candidates=cands,
        )
        return ho.DeliveryRequest(
            did, tid, "u1", "r1", "chk-p12", f"00000000-0000-4000-8000-{knum:012d}",
            ho.PrepareTaskMode.WORK, cands, dig,
        )

    sim_pos = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig(
        "pv", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.01, carryover_cooldown_tasks=2,
    ))
    assert sim_pos.assign_delivery(mk_req("dp1", "task-1", 1, (c_l1,))).assignments[0].delivered
    assert not sim_pos.assign_delivery(mk_req("dp2", "task-2", 2, (c_oth,))).carryover_detected
    assert sim_pos.assign_delivery(mk_req("dp3", "task-3", 3, (c_l1,))).assignments[0].delivered
    assert sim_pos.assign_delivery(mk_req("dp4", "task-4", 4, (c_l1,))).assignments[0].delivered
    assert sim_pos.assign_delivery(mk_req("dp5", "task-2", 5, (c_l1,))).carryover_detected
    assert sim_pos.assign_delivery(mk_req("dp6", "task-1", 6, (c_l1,))).assignments[0].delivered
    assert sim_pos.assign_delivery(mk_req("dp7", "task-2", 7, (c_l1,))).carryover_detected

    sim_neg = ho.HoldoutSimulator(seed=5, policy=ho.HoldoutPolicyConfig(
        "pv", ho.HoldoutPolicyMode.OPTION_II_INDEPENDENT_PER_LESSON, 0.01, carryover_cooldown_tasks=2,
    ))
    assert not sim_neg.assign_delivery(mk_req("dn1", "task-1", 11, (c_oth,))).carryover_detected
    assert not sim_neg.assign_delivery(mk_req("dn2", "task-2", 12, (c_l1,))).carryover_detected
    assert sim_neg.assign_delivery(mk_req("dn3", "task-3", 13, (c_l1,))).assignments[0].delivered
    assert sim_neg.assign_delivery(mk_req("dn4", "task-1", 14, (c_l1,))).assignments[0].delivered
    assert not sim_neg.assign_delivery(mk_req("dn5", "task-2", 15, (c_l1,))).carryover_detected


def test_round3_p2_1_url_userinfo_parity() -> None:
    """P2-1: _leak_scan matches SP1 _userinfo on /, ?, #, multiple @, and token@host passwords."""
    for leak_url in (
        "https://alice:pa/ss@git.example/repo",
        "https://alice:p@ss/1@git.example/repo",
        "https://token@git.example/repo",
    ):
        assert any("secret_pattern" in f for f in pb.scan_for_internal_leaks({"url": leak_url})), leak_url
    for clean_url in (
        "https://docs.example.com/user:pass@ignored",
        "http://" + "a" * 8000 + ":" + "b" * 8000,
    ):
        assert pb.scan_for_internal_leaks({"url": clean_url}) == ()


def test_round3_p2_2_exporter_prechecks_before_emit() -> None:
    """P2-2: invalid completed_at fails pre-commit/pre-emit; duplicate skill_ref fails verify_pre_publish."""
    cand, pol, mat = _cand()
    st = pb.stage_public_bundle(
        [cand], policy=pol, lock=pb.LockHwmState(), rights_matrix=mat, target_destination=DEST, published_at=TS,
    )
    apr = _sign(st, pol, cand.skill_ref)
    intents: list[tuple[pb.PolicyBundleState, pb.LockHwmState]] = []
    emitted: list[pb.PublicBundleArchive] = []

    def _record_intent(p: pb.PolicyBundleState, lk: pb.LockHwmState) -> None:
        intents.append((p, lk))

    for crash_flag in (False, True):
        intents.clear()
        emitted.clear()
        with pytest.raises(BrainError):
            pb.publish_approved_bundle(
                st, export_id="e-bad-ts", approval=apr, current_candidates=[cand], policy=pol,
                lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at="not-a-timestamp",
                emit_fn=lambda a: emitted.append(a) or True, dispatch_now_fn=lambda: NOW,
                crash_after_emit_before_complete=crash_flag,
                on_intent_committed=_record_intent, on_export_completed=lambda _p, _b: None,
                archive_check_fn=app.assert_archive_privacy_clean,
                pre_emit_state_fn=lambda: (*(intents[-1][:1] if intents else (pol,)), mat, None,
                                           *(intents[-1][1:] if intents else (pb.LockHwmState(),))),
            )
        assert not intents and not emitted

    dup_cand = replace(cand, summary="Tampered summary")
    with pytest.raises(pb.PublicBundleError) as e_dup:
        pb.verify_pre_publish(
            st, approval=apr, current_candidates=[cand, dup_cand], policy=pol,
            lock=pb.LockHwmState(), rights_matrix=mat, now=NOW,
        )
    assert e_dup.value.reject_code is pb.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL

    intents.clear()
    emitted.clear()
    out = pb.publish_approved_bundle(
        st, export_id="e-ok-ts", approval=apr, current_candidates=[cand], policy=pol,
        lock=pb.LockHwmState(), rights_matrix=mat, now=NOW, completed_at=DONE_TS,
        emit_fn=lambda a: emitted.append(a) or True, dispatch_now_fn=lambda: NOW, on_intent_committed=_record_intent,
        on_export_completed=lambda _p, _b: None, archive_check_fn=app.assert_archive_privacy_clean,
        pre_emit_state_fn=lambda: (intents[-1][0], mat, None, intents[-1][1]),
    )
    assert out.completed and len(intents) == 1 and len(emitted) == 1
