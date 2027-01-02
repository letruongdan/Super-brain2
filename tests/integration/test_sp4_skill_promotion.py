"""SP4-4 Skill Promotion: batch promotion, variant merge, & operator runtime (scoped ``runtime``)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.application.skill_promotion import SkillPromotionService
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    RiskResource,
    classify_proposal_risk,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import Principal, RepoPolicy, SkillSource
from superbrain.core.proposals import ManagedFormat, assert_not_skill_or_internal_target
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from tests.support._sp4_runtime_proxies import iso_utc
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.sp4_promotion_fixtures import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_READ_ACKS,
    MANIFEST_FIELD_TAGS,
    SP4_PROMOTION_SCOPE,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    SkillPinRecord,
    SkillRef,
    SkillResource,
    SkillScope,
    SkillStatus,
    SkillVersionRecord,
    VariantMergeProposal,
    assert_batch_promotion_transition,
    assert_promotion_state_unchanged,
    build_batch_promotion_manifest,
    build_promotion_approval_message,
    build_repo_xy_batch_dataset,
    build_variant_merge_approval_message,
    compute_skill_version_digest,
    enroll_ed25519_signer,
    record_skill_submission,
    sign_approval_message,
)
from tests.support.sp4_promotion_helpers import (
    _default_proposal_payload,
    _manifest_payload,
    _op_approve_3phase,
    _op_dispatch,
    _record_delivery_usage,
    _setup_default_group_with_evidence,
    _setup_deploy_merge_fixture,
    _signed_batch,
    _signed_default_switch,
    _signed_merge,
)


def test_manifest_tags_spec_locked_and_pending_s19_fields() -> None:
    assert SP4_PROMOTION_SCOPE == "runtime"
    assert MANIFEST_FIELD_TAGS["item.skill_ref"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["item.closure_resource_digests"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["target_scope"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["envelope.risk_policy_version"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["envelope.subject_revision"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["schema_version"].classification == "pending_§19"
    assert MANIFEST_FIELD_TAGS["source_repo_id"].classification == "pending_§19"
    assert MANIFEST_FIELD_TAGS["item.expected_owner_head_ref"].classification == "pending_§19"


def test_approval_wire_roundtrip_across_batch_merge_and_default_switch() -> None:
    """Round-3/4/5/6 F1 & M1/M4: wire roundtrip succeeds with exact key-sets across all reserved names."""
    # 1. Batch promotion: exact resource_digests keys across both item:0 and item:1 (M1/M4)
    store, refs = build_repo_xy_batch_dataset()
    alpha_named_res = (
        SkillResource("SKILL.md", b"# Alpha Skill Named\nClean item 0.\n"),
        SkillResource("manifest", b"Safe item 0 file literally named manifest.\n"),
        SkillResource("skill_ref", b"Safe item 0 file literally named skill_ref.\n"),
    )
    alpha_named = replace(
        refs.alpha_v2,
        ref=SkillRef("skill-alpha", 1, 3, compute_skill_version_digest("skill-alpha", alpha_named_res)),
        resources=alpha_named_res,
        parent_refs=(refs.alpha_v2.ref,),
    )
    named_res = (
        SkillResource("SKILL.md", b"# Gamma Skill\nNamed resource safety.\n"),
        SkillResource("manifest", b"Safe accompanying file literally named manifest.\n"),
        SkillResource("skill_ref", b"Safe accompanying file literally named skill_ref.\n"),
    )
    gamma_named = replace(
        refs.gamma_v1,
        ref=SkillRef("skill-gamma", 1, 2, compute_skill_version_digest("skill-gamma", named_res)),
        resources=named_res,
        parent_refs=(refs.gamma_v1.ref,),
    )
    store.add_skill(alpha_named, set_project_head=True)
    store.add_skill(gamma_named, set_project_head=True)
    manifest, sig, msg = _signed_batch(store, refs, (alpha_named, gamma_named))
    rt_msg = ApprovalMessage.from_dict(msg.to_dict())
    b_names = {d.name for d in rt_msg.resource_digests}
    assert b_names == {
        "manifest",
        "item:0:skill_ref",
        "item:0:res:SKILL.md",
        "item:0:res:manifest",
        "item:0:res:skill_ref",
        "item:1:skill_ref",
        "item:1:res:SKILL.md",
        "item:1:res:manifest",
        "item:1:res:skill_ref",
    }
    res = store.commit_batch_promotion(refs.operator_cli, manifest, rt_msg, refs.signer.signer_id, sig, now=store.now)
    assert set(res.promoted_refs) == {alpha_named.ref, gamma_named.ref}

    u_store, u_refs = build_repo_xy_batch_dataset()
    u_manifest, u_sig, u_msg = _signed_batch(u_store, u_refs, (u_refs.alpha_v2, u_refs.beta_v1))
    unsorted_msg = replace(u_msg, resource_digests=tuple(reversed(u_msg.resource_digests)))
    assert unsorted_msg.canonical_bytes() == u_msg.canonical_bytes()
    u_res = u_store.commit_batch_promotion(
        u_refs.operator_cli, u_manifest, unsorted_msg, u_refs.signer.signer_id, u_sig, now=u_store.now
    )
    assert set(u_res.promoted_refs) == {u_refs.alpha_v2.ref, u_refs.beta_v1.ref}

    # 2. Variant merge: exact resource_digests keys across all reserved names (M1/M4)
    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    prop = m_store.propose_variant_merge(
        m_refs.operator_cli,
        proposal_id="merge-rt-1",
        owner_id=m_refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-rt",
        new_variant_id="var-rt",
        merged_resources=(
            SkillResource("SKILL.md", b"# Deploy\nMerged round-trip.\n"),
            SkillResource("merge_proposal", b"Clean example notes colliding with merge_proposal.\n"),
            SkillResource("source_a_ref", b"Clean example notes colliding with source_a_ref.\n"),
            SkillResource("source_b_ref", b"Clean example notes colliding with source_b_ref.\n"),
            SkillResource("merged_skill", b"Clean example notes colliding with merged_skill.\n"),
        ),
    )
    m_sig, m_msg = _signed_merge(m_store, m_refs, prop)
    m_rt = ApprovalMessage.from_dict(m_msg.to_dict())
    m_names = {d.name for d in m_rt.resource_digests}
    assert m_names == {
        "merge_proposal",
        "source_a_ref",
        "source_b_ref",
        "merged_skill",
        "merged:res:SKILL.md",
        "merged:res:merge_proposal",
        "merged:res:source_a_ref",
        "merged:res:source_b_ref",
        "merged:res:merged_skill",
    }
    merged_rec = m_store.approve_variant_merge(
        m_refs.operator_cli, prop.proposal_id, m_rt, m_refs.signer.signer_id, m_sig, now=m_store.now
    )
    assert merged_rec.variant_id == "var-rt"

    # 3. Default switch: exact resource_digests keys across all reserved names (M1/M4)
    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    cand_named_res = (
        SkillResource("SKILL.md", b"# Candidate Named\nClean workflow.\n"),
        SkillResource("proposal", b"Safe resource body colliding with proposal.\n"),
        SkillResource("candidate_ref", b"Safe resource body colliding with candidate_ref.\n"),
        SkillResource("current_default_ref", b"Safe resource body colliding with current_default_ref.\n"),
    )
    cand_named = SkillVersionRecord(
        ref=SkillRef("skill-def-named", 1, 1, compute_skill_version_digest("skill-def-named", cand_named_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id="var-named",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=cand_named_res,
        lineage=frozenset(),
    )
    d_store.add_skill(cand_named, set_project_head=False, set_owner_head=True)
    p_cand1 = d_store.registered_principals["p-cand-1"]
    p_cand2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", cand_named.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", cand_named.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        r_id = "repo-cand-1" if idx % 2 == 0 else "repo-cand-2"
        r_p = p_cand1 if idx % 2 == 0 else p_cand2
        _record_delivery_usage(
            d_store,
            r_p,
            r_id,
            cand_named,
            event_id=f"u-def-named-{idx}",
            task_id=f"task-def-named-{idx}",
            observed_at=d_store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-def-named-{idx}",
            read_ack_id=f"ack-def-named-{idx}",
        )
    ev = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-named", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
    d_rt = ApprovalMessage.from_dict(d_msg.to_dict())
    d_names = {d.name for d in d_rt.resource_digests}
    assert d_names == {
        "proposal",
        "candidate_ref",
        "current_default_ref",
        "candidate:res:SKILL.md",
        "candidate:res:proposal",
        "candidate:res:candidate_ref",
        "candidate:res:current_default_ref",
    }
    assert (
        d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_rt, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
        == "var-named"
    )


def test_unpinned_source_repo_receives_owner_default_switch_and_owner_head_updates() -> None:
    """Round-3 F2: promoted project head is cleared so unpinned source repo sees default switches & head updates."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)

    # Stale project_heads entry for promoted beta_v1 must be cleared
    assert (refs.owner_id, refs.repo_x, "grp-beta", "var-beta-main") not in store.project_heads
    assert [c.skill_ref for c in store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-beta")] == [
        refs.beta_v1.ref
    ]

    # Introduce second owner variant in grp-beta, gather ReadAcks, switch owner_defaults, and advance from repo_y
    alt_res = (SkillResource("SKILL.md", b"# Beta Alt v1\nBetter workflow.\n"),)
    beta_alt_v1 = SkillVersionRecord(
        ref=SkillRef("skill-beta-alt", 1, 1, compute_skill_version_digest("skill-beta-alt", alt_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta",
        variant_id="var-beta-alt",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=alt_res,
        lineage=frozenset(),
    )
    store.add_skill(beta_alt_v1, set_project_head=False, set_owner_head=True)
    p_ba1 = Principal("p-ba-1", refs.owner_id, "codex", "mac-ba-1")
    p_ba2 = Principal("p-ba-2", refs.owner_id, "codex", "mac-ba-2")
    store.register_repo(RepoPolicy("repo-ba-1", refs.owner_id), principals=(p_ba1,), checkout_ids=("chk-ba-1",))
    store.register_repo(RepoPolicy("repo-ba-2", refs.owner_id), principals=(p_ba2,), checkout_ids=("chk-ba-2",))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-ba-1", "grp-beta", beta_alt_v1.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-ba-2", "grp-beta", beta_alt_v1.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            store,
            p_ba1 if idx % 2 == 0 else p_ba2,
            "repo-ba-1" if idx % 2 == 0 else "repo-ba-2",
            beta_alt_v1,
            event_id=f"u-beta-alt-{idx}",
            task_id=f"task-beta-alt-{idx}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-ba-{idx}",
            read_ack_id=f"ack-ba-{idx}",
        )
    ev = store.evaluate_default_switch(refs.owner_id, "grp-beta", "var-beta-alt", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(store, refs, ev.proposal)
    assert (
        store.apply_default_switch(
            refs.operator_cli, ev.proposal, d_msg, refs.signer.signer_id, d_sig, now=store.now
        )
        == "var-beta-alt"
    )
    # Unpinned source repo X now receives var-beta-alt instead of stale project head beta_v1
    assert [c.skill_ref for c in store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-beta")] == [
        beta_alt_v1.ref
    ]
    # Updating owner head from repo_y propagates cleanly to unpinned source repo X too
    alt_res2 = (SkillResource("SKILL.md", b"# Beta Alt v2\nLatest head.\n"),)
    beta_alt_v2 = replace(
        beta_alt_v1,
        ref=SkillRef("skill-beta-alt", 1, 2, compute_skill_version_digest("skill-beta-alt", alt_res2)),
        resources=alt_res2,
        parent_refs=(beta_alt_v1.ref,),
    )
    store.add_skill(beta_alt_v2, set_project_head=False, set_owner_head=True)
    assert [c.skill_ref for c in store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-beta")] == [
        beta_alt_v2.ref
    ]
    # Pinned grp-alpha on repo X remains pinned to alpha_v1
    assert [c.skill_ref for c in store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-alpha")] == [
        refs.alpha_v1.ref
    ]


def test_promotion_keeps_source_evidence_private_and_repo_pin_stable() -> None:
    """Plan anchor + positive twin: X/Y 2-skill promotion keeps X pin exact and locks Y out of source evidence."""
    store, refs = build_repo_xy_batch_dataset()
    assert [r.ref.skill_id for r in store.promotion_queue(refs.owner_id, refs.repo_x)] == [
        "skill-alpha",
        "skill-beta",
        "skill-gamma",
    ]

    # Before approval: repo Y denied (`not_found`) on project skills and source evidence
    assert store.prepare_task(refs.principal_y, refs.repo_y) == []
    assert store.search_knowledge(refs.principal_y, refs.repo_y) == []
    for target_ref in (refs.alpha_v1.ref, refs.alpha_v2.ref, refs.beta_v1.ref):
        with pytest.raises(BrainError) as err:
            store.get_artifact(refs.principal_y, refs.repo_y, target_ref)
        assert err.value.code is ErrorCode.NOT_FOUND

    for ev_id in ("ev-alpha-1", "ev-alpha-2", "ev-beta-1"):
        assert store.read_evidence(refs.principal_x, refs.repo_x, ev_id).repo_id == refs.repo_x
        with pytest.raises(BrainError) as ev_err:
            store.read_evidence(refs.principal_y, refs.repo_y, ev_id)
        assert ev_err.value.code is ErrorCode.NOT_FOUND

    repo_principals = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=repo_principals)
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    result = store.commit_batch_promotion(
        refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now
    )
    assert set(result.promoted_refs) == {refs.alpha_v2.ref, refs.beta_v1.ref}
    after = store.capture_state(repo_principals=repo_principals)

    assert_batch_promotion_transition(
        before,
        after,
        promoted_refs=(refs.alpha_v2.ref, refs.beta_v1.ref),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        reader_repo_id=refs.repo_y,
        expected_unchanged_pins={(refs.owner_id, refs.repo_x, "grp-alpha"): refs.alpha_v1.ref},
        private_evidence_ids=("ev-alpha-1", "ev-alpha-2", "ev-beta-1"),
    )

    # Repo Y can now discover and read both promoted skills (no evidence bytes/IDs leaked)
    y_candidates = store.prepare_task(refs.principal_y, refs.repo_y)
    assert {c.skill_ref for c in y_candidates} == {refs.alpha_v2.ref, refs.beta_v1.ref}
    assert all(c.scope is SkillScope.OWNER and c.promoted is True for c in y_candidates)
    y_search = store.search_knowledge(refs.principal_y, refs.repo_y)
    assert {c.skill_ref for c in y_search} == {refs.alpha_v2.ref, refs.beta_v1.ref}

    for promoted_rec in (refs.alpha_v2, refs.beta_v1):
        read_res = store.get_artifact(refs.principal_y, refs.repo_y, promoted_rec.ref)
        assert read_res.status == "ok"
        assert read_res.scope is SkillScope.OWNER
        assert read_res.promoted is True
        assert read_res.resources == {res.name: res.content for res in promoted_rec.resources}
        joined = b"".join(read_res.resources.values())
        assert b"PRIVATE_EVIDENCE" not in joined
        assert b"ev-alpha" not in joined and b"ev-beta" not in joined

    # Source evidence stays strictly private to repo X AFTER promotion too (Q12)
    for ev_id in ("ev-alpha-1", "ev-alpha-2", "ev-beta-1"):
        assert store.read_evidence(refs.principal_x, refs.repo_x, ev_id).repo_id == refs.repo_x
        with pytest.raises(BrainError) as ev_post_err:
            store.read_evidence(refs.principal_y, refs.repo_y, ev_id)
        assert ev_post_err.value.code is ErrorCode.NOT_FOUND

    # Cross-owner isolation: other owner still denied (`not_found`) after owner-dan promotion
    assert store.prepare_task(refs.principal_other, refs.repo_other) == []
    with pytest.raises(BrainError) as other_err:
        store.get_artifact(refs.principal_other, refs.repo_other, refs.alpha_v2.ref)
    assert other_err.value.code is ErrorCode.NOT_FOUND

    # Gamma (unpromoted) remains private to repo X
    with pytest.raises(BrainError) as gamma_err:
        store.get_artifact(refs.principal_y, refs.repo_y, refs.gamma_v1.ref)
    assert gamma_err.value.code is ErrorCode.NOT_FOUND

    # Repo X SkillPin stays on exact revision alpha_v1; prepare_task never elevates to alpha_v2
    x_alpha = store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-alpha")
    assert [c.skill_ref for c in x_alpha] == [refs.alpha_v1.ref]
    assert store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v2.ref).scope is SkillScope.OWNER


def test_batch_approval_rejects_changed_epoch_or_resource() -> None:
    """Plan anchor: mutating epoch/resource on item 2 rejects batch; surviving epoch-1 promotes with fresh approval."""
    # 1. Restore bumps revision_epoch of item 2 with SAME skill_id, revision, and digest (§8.7, §20 case 96)
    # Item 1 (alpha_v2) survives intact at epoch=1 while item 2 (beta) is re-stored at epoch=2.
    store1, refs1 = build_repo_xy_batch_dataset(restore_epoch=1)
    manifest1, sig1, msg1 = _signed_batch(store1, refs1, (refs1.alpha_v2, refs1.beta_v1))
    store1.restore_epoch = 2
    beta_replayed = replace(
        refs1.beta_v1,
        ref=SkillRef("skill-beta", 2, refs1.beta_v1.ref.revision, refs1.beta_v1.ref.digest),
    )
    del store1.skills[refs1.beta_v1.ref]
    store1.add_skill(beta_replayed, set_project_head=True)
    rp1 = {refs1.repo_x: refs1.principal_x, refs1.repo_y: refs1.principal_y}
    before1 = store1.capture_state(repo_principals=rp1)

    with pytest.raises(BrainError) as epoch_err:
        store1.commit_batch_promotion(
            refs1.operator_cli, manifest1, msg1, refs1.signer.signer_id, sig1, now=store1.now
        )
    assert epoch_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "skill_ref_missing_or_epoch_changed:skill-beta" in epoch_err.value.message
    assert_promotion_state_unchanged(before1, store1.capture_state(repo_principals=rp1))

    # Positive twin after restore: surviving epoch-1 + epoch-2 beta_replayed promote cleanly with FRESH approval
    fresh_manifest, fresh_sig, fresh_msg = _signed_batch(
        store1, refs1, (refs1.alpha_v2, beta_replayed)
    )
    fresh_res = store1.commit_batch_promotion(
        refs1.operator_cli, fresh_manifest, fresh_msg, refs1.signer.signer_id, fresh_sig, now=store1.now
    )
    assert set(fresh_res.promoted_refs) == {refs1.alpha_v2.ref, beta_replayed.ref}
    assert store1.skills[refs1.alpha_v2.ref].scope is SkillScope.OWNER
    assert store1.skills[refs1.alpha_v2.ref].ref.revision_epoch == 1
    assert store1.skills[beta_replayed.ref].scope is SkillScope.OWNER
    assert store1.skills[beta_replayed.ref].ref.revision_epoch == 2

    # 2. Mutate resource bytes / digest on item 2 after signing approval
    store2, refs2 = build_repo_xy_batch_dataset()
    manifest2, sig2, msg2 = _signed_batch(store2, refs2, (refs2.alpha_v2, refs2.beta_v1))
    tampered_res = (
        refs2.beta_v1.resources[0],
        refs2.beta_v1.resources[1],
        SkillResource("examples.md", b"TAMPERED_RESOURCE_BYTES\n"),
    )
    store2.skills[refs2.beta_v1.ref] = replace(refs2.beta_v1, resources=tampered_res)
    rp2 = {refs2.repo_x: refs2.principal_x, refs2.repo_y: refs2.principal_y}
    before2 = store2.capture_state(repo_principals=rp2)

    with pytest.raises(BrainError) as res_err:
        store2.commit_batch_promotion(
            refs2.operator_cli, manifest2, msg2, refs2.signer.signer_id, sig2, now=store2.now
        )
    assert res_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "resource_closure_changed:skill-beta" in res_err.value.message
    assert_promotion_state_unchanged(before2, store2.capture_state(repo_principals=rp2))


@pytest.mark.parametrize(
    ("mutation_kind", "expected_code", "expected_reason"),
    [
        ("head_revision_source_advanced", ErrorCode.REVISION_CONFLICT, "source_head_revision_changed:skill-beta"),
        ("owner_head_expected_conflict", ErrorCode.REVISION_CONFLICT, "owner_head_mismatch:skill-beta"),
        ("signer_revoked", ErrorCode.UNAUTHENTICATED, "signer_revoked"),
        ("trust_generation_bumped", ErrorCode.REVISION_CONFLICT, "trust_generation_mismatch"),
        ("signature_tampered", ErrorCode.UNAUTHENTICATED, "invalid_approval_signature"),
        ("exact_expiry_instant", ErrorCode.REVISION_CONFLICT, "approval_expired"),
        ("approval_expired", ErrorCode.REVISION_CONFLICT, "approval_expired"),
        ("before_issued_at", ErrorCode.REVISION_CONFLICT, "approval_not_yet_valid"),
        ("unissued_nonce", ErrorCode.UNAUTHENTICATED, "unissued_nonce"),
        ("nonce_replayed", ErrorCode.REVISION_CONFLICT, "nonce_already_consumed"),
        ("nonce_binding_mismatch", ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch"),
        ("risk_policy_version_mismatch", ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch"),
        ("subject_revision_mismatch", ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch"),
        ("manifest_store_id_mismatch", ErrorCode.INVALID_INPUT, "manifest_store_id_mismatch"),
        ("wrong_action", ErrorCode.REVISION_CONFLICT, "approval_action_mismatch"),
        ("policy_disabled", ErrorCode.POLICY_UNAVAILABLE, "repo_policy_disabled"),
        ("policy_locked", ErrorCode.POLICY_UNAVAILABLE, "policy_locked"),
        (
            "project_content_repo_name",
            ErrorCode.INVALID_INPUT,
            "project_content_rejected:SKILL.md:forbidden_identifier:repo-x",
        ),
        (
            "project_content_accompanying_machine_id",
            ErrorCode.INVALID_INPUT,
            "project_content_rejected:examples.md:forbidden_identifier:mac-x",
        ),
        (
            "project_content_accompanying_abs_posix",
            ErrorCode.INVALID_INPUT,
            "project_content_rejected:checklist.md:absolute_path",
        ),
        ("project_content_abs_path", ErrorCode.INVALID_INPUT, "project_content_rejected:SKILL.md:absolute_path"),
        ("project_content_secret", ErrorCode.INVALID_INPUT, "project_content_rejected:privacy_filter_redacted"),
        ("resource_quarantined", ErrorCode.QUARANTINED, "resource_quarantined:skill-beta"),
        ("skill_digest_quarantined", ErrorCode.QUARANTINED, "resource_quarantined:skill-beta"),
        ("lineage_restricted", ErrorCode.QUARANTINED, "lineage_restricted:skill-beta"),
        ("wrong_target_scope", ErrorCode.INVALID_INPUT, "invalid_target_scope"),
        ("wrong_source_repo", ErrorCode.INVALID_INPUT, "source_repo_mismatch:skill-alpha"),
        ("mixed_repo_batch", ErrorCode.INVALID_INPUT, "source_repo_mismatch:skill-y-only"),
        ("wrong_owner_item", ErrorCode.NOT_FOUND, "wrong_owner:skill-alien"),
        ("pending_approval_scripted_item", ErrorCode.REVISION_CONFLICT, "skill_not_active:skill-script"),
        ("scripted_resource_unactivated", ErrorCode.INVALID_INPUT, "unactivated_scripted_resource:skill-exec"),
        ("unsupported_schema_version", ErrorCode.UNSUPPORTED_VERSION, "unsupported_manifest_schema_version"),
    ],
)
def test_atomic_whole_batch_refusal_matrix(
    mutation_kind: str, expected_code: ErrorCode, expected_reason: str
) -> None:
    """Every single post-sign mutation refuses with its own code/reason and leaves BOTH items untouched."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    actor = refs.operator_cli
    now = store.now
    second_ref = refs.beta_v1.ref

    def _replace_beta_and_sign(resources: tuple[SkillResource, ...]) -> None:
        nonlocal manifest, sig, msg, second_ref
        bad_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", resources)),
            resources=resources,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(bad_beta, set_project_head=True)
        second_ref = bad_beta.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta))

    if mutation_kind == "head_revision_source_advanced":
        beta_v2_res = (SkillResource("SKILL.md", b"# Beta Skill v2\nWhen: drift.\nSteps: fix.\n"),)
        beta_v2 = SkillVersionRecord(
            ref=SkillRef("skill-beta", 1, 2, compute_skill_version_digest("skill-beta", beta_v2_res)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            group_id="grp-beta",
            variant_id="var-beta-main",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=beta_v2_res,
            lineage=refs.beta_v1.lineage,
            parent_refs=(refs.beta_v1.ref,),
        )
        store.add_skill(beta_v2, set_project_head=True)
    elif mutation_kind == "owner_head_expected_conflict":
        beta_owner_0 = SkillVersionRecord(
            ref=SkillRef("skill-beta", 1, 9, digest_bytes(b"owner-beta-existing")),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            group_id="grp-beta",
            variant_id="var-beta-main",
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=refs.beta_v1.resources,
            lineage=refs.beta_v1.lineage,
        )
        store.add_skill(beta_owner_0, set_project_head=False, set_owner_head=True)
    elif mutation_kind == "signer_revoked":
        store.revoke_signer(refs.signer.signer_id)
    elif mutation_kind == "trust_generation_bumped":
        store.bump_trust_generation()
    elif mutation_kind == "signature_tampered":
        sig = bytes([sig[0] ^ 0xFF]) + sig[1:]
    elif mutation_kind == "exact_expiry_instant":
        now = msg.expires_at
    elif mutation_kind == "approval_expired":
        now = store.now + timedelta(minutes=11)
    elif mutation_kind == "before_issued_at":
        now = store.now - timedelta(seconds=1)
    elif mutation_kind == "unissued_nonce":
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1), issue_nonce=False)
    elif mutation_kind == "nonce_replayed":
        store.consumed_nonces.add(msg.nonce)
    elif mutation_kind == "nonce_binding_mismatch":
        manifest, sig, msg = _signed_batch(
            store, refs, (refs.alpha_v2, refs.beta_v1), nonce_subject_override="wrong-subject-id"
        )
    elif mutation_kind == "risk_policy_version_mismatch":
        manifest, sig, msg = _signed_batch(
            store, refs, (refs.alpha_v2, refs.beta_v1), risk_policy_version=RISK_POLICY_VERSION + 1
        )
    elif mutation_kind == "subject_revision_mismatch":
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1), subject_revision=2)
    elif mutation_kind == "manifest_store_id_mismatch":
        manifest = replace(manifest, store_id="store-foreign")
    elif mutation_kind == "wrong_action":
        manifest, sig, msg = _signed_batch(
            store, refs, (refs.alpha_v2, refs.beta_v1), action=ApprovalAction.SKILL_ACTIVATE
        )
    elif mutation_kind == "policy_disabled":
        store.repo_policies[refs.repo_x] = RepoPolicy(
            refs.repo_x, refs.owner_id, provider_egress_enabled=True, manual_submission_enabled=False
        )
    elif mutation_kind == "policy_locked":
        store.policy_locked = True
    elif mutation_kind == "project_content_repo_name":
        _replace_beta_and_sign((SkillResource("SKILL.md", b"# Beta\nOnly applies to repo-x workspace.\n"),))
    elif mutation_kind == "project_content_accompanying_machine_id":
        _replace_beta_and_sign(
            (
                refs.beta_v1.resources[0],
                refs.beta_v1.resources[1],
                SkillResource("examples.md", b"Run locally on host mac-x before push.\n"),
            )
        )
    elif mutation_kind == "project_content_accompanying_abs_posix":
        _replace_beta_and_sign(
            (
                refs.beta_v1.resources[0],
                SkillResource("checklist.md", b"Check key /root/.ssh/id_ed25519 or /workspace/app.py.\n"),
                refs.beta_v1.resources[2],
            )
        )
    elif mutation_kind == "project_content_abs_path":
        _replace_beta_and_sign((SkillResource("SKILL.md", b"# Beta\nRead D:\\private\\work\\secret.txt first.\n"),))
    elif mutation_kind == "project_content_secret":
        _replace_beta_and_sign(
            (SkillResource("SKILL.md", b"# Beta\nUse <private>token=ghp_0123456789abcdef0123456789</private>.\n"),)
        )
    elif mutation_kind == "resource_quarantined":
        store.quarantine_digest(refs.beta_v1.resources[1].digest)
    elif mutation_kind == "skill_digest_quarantined":
        store.quarantine_digest(refs.beta_v1.ref.digest)
    elif mutation_kind == "lineage_restricted":
        store.revoked_evidence_ids.add(refs.ev_beta_1.evidence_id)
    elif mutation_kind == "wrong_target_scope":
        manifest = replace(manifest, target_scope=SkillScope.PUBLIC)
        issued = store.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE,
            subject_id=manifest.manifest_digest(),
            risk_level=classify_proposal_risk((RiskResource("c6"),)),
            now=now,
        )
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        sig = sign_approval_message(msg, refs.signer_key)
    elif mutation_kind == "wrong_source_repo":
        manifest = replace(manifest, source_repo_id=refs.repo_y)
        issued = store.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE,
            subject_id=manifest.manifest_digest(),
            risk_level=classify_proposal_risk((RiskResource("c6"),)),
            now=now,
        )
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        sig = sign_approval_message(msg, refs.signer_key)
    elif mutation_kind == "mixed_repo_batch":
        y_res = (SkillResource("SKILL.md", b"# Y Skill\nClean text.\n"),)
        y_rec = SkillVersionRecord(
            ref=SkillRef("skill-y-only", 1, 1, compute_skill_version_digest("skill-y-only", y_res)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_y,
            group_id="grp-y-only",
            variant_id="var-y",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=y_res,
            lineage=frozenset(),
        )
        store.add_skill(y_rec, set_project_head=True)
        second_ref = y_rec.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, y_rec))
    elif mutation_kind == "wrong_owner_item":
        # Deliberately set source_repo_id=refs.repo_x so ONLY the owner_id guard distinguishes it
        alien_res = (SkillResource("SKILL.md", b"# Alien Skill\nClean text.\n"),)
        alien_rec = SkillVersionRecord(
            ref=SkillRef("skill-alien", 1, 1, compute_skill_version_digest("skill-alien", alien_res)),
            owner_id=refs.other_owner_id,
            source_repo_id=refs.repo_x,
            group_id="grp-alien",
            variant_id="var-alien",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=alien_res,
            lineage=frozenset(),
        )
        store.add_skill(alien_rec, set_project_head=True)
        second_ref = alien_rec.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, alien_rec))
    elif mutation_kind == "pending_approval_scripted_item":
        script_res = (
            SkillResource("SKILL.md", b"# Scripted Skill\nRun helper.py.\n"),
            SkillResource("helper.py", b"print('hi')\n", executable=True),
        )
        pending_rec = SkillVersionRecord(
            ref=SkillRef("skill-script", 1, 1, compute_skill_version_digest("skill-script", script_res)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            group_id="grp-script",
            variant_id="var-script",
            scope=SkillScope.PROJECT,
            status=SkillStatus.PENDING_APPROVAL,
            resources=script_res,
            lineage=refs.beta_v1.lineage,
        )
        store.add_skill(pending_rec, set_project_head=False)
        second_ref = pending_rec.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, pending_rec))
    elif mutation_kind == "scripted_resource_unactivated":
        exec_res = (
            SkillResource("SKILL.md", b"# Exec Skill\nRun helper.py.\n"),
            SkillResource("helper.py", b"print('hi')\n", executable=True),
        )
        exec_rec = SkillVersionRecord(
            ref=SkillRef("skill-exec", 1, 1, compute_skill_version_digest("skill-exec", exec_res)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            group_id="grp-exec",
            variant_id="var-exec",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=exec_res,
            lineage=refs.beta_v1.lineage,
        )
        store.add_skill(exec_rec, set_project_head=True)
        second_ref = exec_rec.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, exec_rec))
    elif mutation_kind == "unsupported_schema_version":
        manifest = build_batch_promotion_manifest(
            store_id=refs.store_id,
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            records=(refs.alpha_v2, refs.beta_v1),
            schema_version=99,
        )
        issued = store.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE,
            subject_id=manifest.manifest_digest(),
            risk_level=classify_proposal_risk((RiskResource("c6"),)),
            now=now,
        )
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        sig = sign_approval_message(msg, refs.signer_key)

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as err:
        store.commit_batch_promotion(actor, manifest, msg, refs.signer.signer_id, sig, now=now)
    assert err.value.code is expected_code
    assert expected_reason in err.value.message
    after = store.capture_state(repo_principals=rp)
    assert_promotion_state_unchanged(before, after)
    assert after.skills[refs.alpha_v2.ref].scope is SkillScope.PROJECT
    assert after.skills[second_ref].scope is SkillScope.PROJECT


def test_quarantine_blocks_across_all_scopes_and_pins() -> None:
    """§8.7 & §20 cases 86, 100: quarantining resource OR skill digest blocks read, queue, search, and delivery."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    dlv_x = store.create_delivery(refs.principal_x, refs.repo_x, "task-q-x", (refs.alpha_v1.ref,))
    dlv_a2 = store.create_delivery(refs.principal_y, refs.repo_y, "task-q-a2", (refs.alpha_v2.ref,))
    dlv_y = store.create_delivery(refs.principal_y, refs.repo_y, "task-q-y", (refs.beta_v1.ref,))
    pre_a2 = store.get_artifact(
        refs.principal_y, refs.repo_y, refs.alpha_v2.ref, delivery_id=dlv_a2, task_id="task-q-a2"
    )
    assert pre_a2.status == "ok"
    assert [r.ref for r in store.promotion_queue(refs.owner_id, refs.repo_x)] == [refs.gamma_v1.ref]

    # Quarantine component resource digests AND skill-revision digests (promoted OWNER + eligible PROJECT head)
    store.quarantine_digest(refs.alpha_v1.resources[0].digest)
    store.quarantine_digest(refs.beta_v1.resources[1].digest)
    store.quarantine_digest(refs.alpha_v2.ref.digest)
    store.quarantine_digest(refs.gamma_v1.ref.digest)

    # Direct read (explicit and pre-existing delivery) -> redacted, zero bytes
    for read_res in (
        store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref),
        store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=dlv_x, task_id="task-q-x"),
        store.get_artifact(refs.principal_y, refs.repo_y, refs.alpha_v2.ref),
        store.get_artifact(refs.principal_y, refs.repo_y, refs.alpha_v2.ref, delivery_id=dlv_a2, task_id="task-q-a2"),
        store.get_artifact(refs.principal_y, refs.repo_y, refs.beta_v1.ref),
        store.get_artifact(refs.principal_y, refs.repo_y, refs.beta_v1.ref, delivery_id=dlv_y, task_id="task-q-y"),
    ):
        assert read_res.status == "redacted"
        assert read_res.resources == {}

    # prepare_task: quarantined pinned alpha_v1 does NOT fall back; quarantined alpha_v2/beta_v1 excluded from Y
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-alpha") == []
    assert store.prepare_task(refs.principal_y, refs.repo_y) == []

    # search_knowledge and promotion_queue exclude quarantined component and skill-revision digests
    assert store.search_knowledge(refs.principal_x, refs.repo_x) == []
    assert store.search_knowledge(refs.principal_y, refs.repo_y) == []
    assert store.promotion_queue(refs.owner_id, refs.repo_x) == []


def test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion() -> None:
    """§8.8, §14.2, §20 case 97: merge proposal diffs BOTH variants, unions lineages, and requires signed approval."""
    store, refs, var_a, var_b = _setup_deploy_merge_fixture()
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    merged_res = (
        SkillResource(
            "SKILL.md",
            b"# Deploy\nApproach A+B: canary 10% then blue-green.\nVerify healthcheck and metrics.\n",
        ),
    )
    merge_prop = store.propose_variant_merge(
        refs.operator_cli,
        proposal_id="merge-deploy-1",
        owner_id=refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-merged",
        new_variant_id="var-merged",
        merged_resources=merged_res,
    )

    assert "Approach A: use blue-green." in merge_prop.diff_vs_a
    assert "Approach A+B: canary 10% then blue-green." in merge_prop.diff_vs_a
    assert "Approach B: use canary 10%." in merge_prop.diff_vs_b
    assert "Approach A+B: canary 10% then blue-green." in merge_prop.diff_vs_b
    assert merge_prop.merged_lineage == (var_a.lineage | var_b.lineage)
    assert merge_prop.status == "pending_review"

    # Before approval: both variants, pins, and owner default remain untouched!
    after_propose = store.capture_state(repo_principals=rp)
    assert after_propose.skills == before.skills
    assert after_propose.owner_heads == before.owner_heads
    assert after_propose.owner_defaults == before.owner_defaults
    assert after_propose.repo_pins == before.repo_pins

    # Batch promotion rejects already-owner variants / merge separation
    bad_manifest, bad_sig, bad_msg = _signed_batch(store, refs, (var_a, var_b))
    with pytest.raises(BrainError) as sep_err:
        store.commit_batch_promotion(
            refs.operator_cli, bad_manifest, bad_msg, refs.signer.signer_id, bad_sig, now=store.now
        )
    assert sep_err.value.code is ErrorCode.INVALID_INPUT

    # Explicit signed merge approval creates merged version inheriting BOTH lineages and keeps pins untouched
    merge_sig, merge_msg = _signed_merge(store, refs, merge_prop)
    merged_rec = store.approve_variant_merge(
        refs.operator_cli,
        merge_prop.proposal_id,
        merge_msg,
        refs.signer.signer_id,
        merge_sig,
        now=store.now,
    )
    assert merged_rec.lineage == (var_a.lineage | var_b.lineage)
    assert store.merge_proposals[merge_prop.proposal_id].status == "approved"
    after_approve = store.capture_state(repo_principals=rp)
    assert after_approve.repo_pins[(refs.owner_id, refs.repo_x, "grp-deploy")] == var_a.ref
    assert after_approve.repo_pins[(refs.owner_id, refs.repo_y, "grp-deploy")] == var_b.ref
    assert after_approve.owner_defaults[(refs.owner_id, "grp-deploy")] == "var-a"

    # Second approval of same proposal is rejected with full snapshot invariance (F6)
    merge_sig2, merge_msg2 = _signed_merge(store, refs, merge_prop)
    before_second = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as second_err:
        store.approve_variant_merge(
            refs.operator_cli, merge_prop.proposal_id, merge_msg2, refs.signer.signer_id, merge_sig2, now=store.now
        )
    assert second_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "merge_proposal_not_pending" in second_err.value.message
    assert_promotion_state_unchanged(before_second, store.capture_state(repo_principals=rp))


def test_variant_merge_refuses_existing_variant_or_skill_id_and_racing_proposals() -> None:
    """Lens 4, 6 (F3): merge cannot overwrite var_a, var_b, owner_default, another variant, or skill_id."""
    store, refs, var_a, var_b = _setup_deploy_merge_fixture()
    res_c = (SkillResource("SKILL.md", b"# Deploy C\nRolling restart.\n"),)
    var_c = SkillVersionRecord(
        ref=SkillRef("skill-deploy-c", 1, 1, compute_skill_version_digest("skill-deploy-c", res_c)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-deploy",
        variant_id="var-c",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_c,
        lineage=frozenset(),
    )
    store.add_skill(var_c, set_project_head=False, set_owner_head=True)
    res_proj = (SkillResource("SKILL.md", b"# Deploy Project Only\nCanary.\n"),)
    var_proj = SkillVersionRecord(
        ref=SkillRef("skill-deploy-proj", 1, 1, compute_skill_version_digest("skill-deploy-proj", res_proj)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-deploy",
        variant_id="var-proj",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_proj,
        lineage=frozenset(),
    )
    store.add_skill(var_proj, set_project_head=True, set_owner_head=False)
    merged_res = (SkillResource("SKILL.md", b"# Deploy\nSafe merged rollout.\n"),)

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    for colliding_variant in ("var-a", "var-b", "var-c", "var-proj"):
        before_col = store.capture_state(repo_principals=rp)
        with pytest.raises(BrainError) as var_err:
            store.propose_variant_merge(
                refs.operator_cli,
                proposal_id=f"merge-col-{colliding_variant}",
                owner_id=refs.owner_id,
                group_id="grp-deploy",
                variant_a_ref=var_a.ref,
                variant_b_ref=var_b.ref,
                new_skill_id=f"skill-new-{colliding_variant}",
                new_variant_id=colliding_variant,
                merged_resources=merged_res,
            )
        assert var_err.value.code is ErrorCode.REVISION_CONFLICT
        assert "merge_target_variant_already_exists" in var_err.value.message
        assert_promotion_state_unchanged(before_col, store.capture_state(repo_principals=rp))

    before_sid = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as sid_err:
        store.propose_variant_merge(
            refs.operator_cli,
            proposal_id="merge-col-sid",
            owner_id=refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id=var_a.ref.skill_id,
            new_variant_id="var-fresh",
            merged_resources=merged_res,
        )
    assert sid_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "merge_target_skill_id_already_exists" in sid_err.value.message
    assert_promotion_state_unchanged(before_sid, store.capture_state(repo_principals=rp))

    # Concurrent pending proposals targeting the same new_variant_id: second approval refuses cleanly
    prop1 = store.propose_variant_merge(
        refs.operator_cli,
        proposal_id="merge-race-1",
        owner_id=refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-race-1",
        new_variant_id="var-race",
        merged_resources=merged_res,
    )
    prop2 = store.propose_variant_merge(
        refs.operator_cli,
        proposal_id="merge-race-2",
        owner_id=refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-race-2",
        new_variant_id="var-race",
        merged_resources=(SkillResource("SKILL.md", b"# Deploy\nAlternative race rollout.\n"),),
    )
    sig1, msg1 = _signed_merge(store, refs, prop1)
    store.approve_variant_merge(refs.operator_cli, prop1.proposal_id, msg1, refs.signer.signer_id, sig1, now=store.now)

    sig2, msg2 = _signed_merge(store, refs, prop2)
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before_race = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as race_err:
        store.approve_variant_merge(
            refs.operator_cli, prop2.proposal_id, msg2, refs.signer.signer_id, sig2, now=store.now
        )
    assert race_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "merge_target_variant_already_exists" in race_err.value.message
    assert_promotion_state_unchanged(before_race, store.capture_state(repo_principals=rp))
    assert store.owner_defaults[(refs.owner_id, "grp-deploy")] == "var-a"


@pytest.mark.parametrize(
    ("precheck_kind", "expected_code", "expected_reason"),
    [
        ("unauthorized_principal", ErrorCode.IDENTITY_MISMATCH, "identity mismatch"),
        ("cross_owner_operator", ErrorCode.NOT_FOUND, "not found"),
        ("project_scoped_source", ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner"),
        ("pending_source", ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner"),
        ("stale_non_head_source", ErrorCode.REVISION_CONFLICT, "merge_source_head_changed"),
        ("quarantined_source_digest", ErrorCode.QUARANTINED, "merge_source_quarantined_or_restricted"),
        ("quarantined_source_resource", ErrorCode.QUARANTINED, "merge_source_quarantined_or_restricted"),
        ("restricted_source_lineage", ErrorCode.QUARANTINED, "merge_source_quarantined_or_restricted"),
        ("quarantined_merged_resource", ErrorCode.QUARANTINED, "merged_output_quarantined"),
        ("quarantined_merged_ref_digest", ErrorCode.QUARANTINED, "merged_output_quarantined"),
    ],
)
def test_propose_variant_merge_refuses_unauthorized_project_pending_nonhead_quarantined(
    precheck_kind: str, expected_code: ErrorCode, expected_reason: str
) -> None:
    """Round-3/4 F3 & F2: propose_variant_merge blocks bad auth, bad source, and quarantined output before diffing."""
    store, refs, var_a, var_b = _setup_deploy_merge_fixture()
    actor = refs.operator_cli
    src_a = var_a
    src_b = var_b
    merged_res = (SkillResource("SKILL.md", b"# Deploy\nMerged candidate.\n"),)

    if precheck_kind == "unauthorized_principal":
        actor = refs.principal_x
    elif precheck_kind == "cross_owner_operator":
        actor = Principal("user-cli-other", refs.other_owner_id, refs.operator_cli.harness_id, "mac-z")
    elif precheck_kind == "project_scoped_source":
        proj_res = (SkillResource("SKILL.md", b"# Deploy Project\nLocal only.\n"),)
        src_b = replace(
            var_b,
            ref=SkillRef(
                "skill-deploy-proj-only", 1, 1, compute_skill_version_digest("skill-deploy-proj-only", proj_res)
            ),
            variant_id="var-proj-only",
            scope=SkillScope.PROJECT,
            resources=proj_res,
        )
        store.add_skill(src_b, set_project_head=True, set_owner_head=False)
    elif precheck_kind == "pending_source":
        pend_res = (SkillResource("SKILL.md", b"# Deploy Pending\nDraft.\n"),)
        src_b = replace(
            var_b,
            ref=SkillRef("skill-deploy-pend", 1, 1, compute_skill_version_digest("skill-deploy-pend", pend_res)),
            variant_id="var-pend",
            scope=SkillScope.OWNER,
            status=SkillStatus.PENDING_APPROVAL,
            resources=pend_res,
        )
        store.add_skill(src_b, set_project_head=False, set_owner_head=False)
    elif precheck_kind == "stale_non_head_source":
        a2_res = (SkillResource("SKILL.md", b"# Deploy A2\nNewer head.\n"),)
        var_a2 = replace(
            var_a,
            ref=SkillRef("skill-deploy-a", 1, 2, compute_skill_version_digest("skill-deploy-a", a2_res)),
            resources=a2_res,
            parent_refs=(var_a.ref,),
        )
        store.add_skill(var_a2, set_project_head=False, set_owner_head=True)
    elif precheck_kind == "quarantined_source_digest":
        store.quarantine_digest(var_b.ref.digest)
    elif precheck_kind == "quarantined_source_resource":
        store.quarantine_digest(var_b.resources[0].digest)
    elif precheck_kind == "restricted_source_lineage":
        store.revoked_evidence_ids.add("ev-var-a")
    elif precheck_kind == "quarantined_merged_resource":
        store.quarantine_digest(merged_res[0].digest)
    elif precheck_kind == "quarantined_merged_ref_digest":
        store.quarantine_digest(compute_skill_version_digest("skill-deploy-precheck", merged_res))

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as prop_err:
        store.propose_variant_merge(
            actor,
            proposal_id="merge-precheck-1",
            owner_id=refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=src_a.ref,
            variant_b_ref=src_b.ref,
            new_skill_id="skill-deploy-precheck",
            new_variant_id="var-precheck",
            merged_resources=merged_res,
        )
    assert prop_err.value.code is expected_code
    assert expected_reason in prop_err.value.message
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
    assert store.merge_proposals == {}


@pytest.mark.parametrize(
    ("case_kind", "expected_code", "expected_reason"),
    [
        ("source_variant_advanced", ErrorCode.REVISION_CONFLICT, "merge_source_head_changed"),
        ("merged_resources_tampered", ErrorCode.INTEGRITY_FAILURE, "merged_closure_mismatch"),
        ("merged_output_executable_mutated", ErrorCode.INVALID_INPUT, "unactivated_scripted_resource"),
        ("merged_output_command_ref_mutated", ErrorCode.INVALID_INPUT, "unactivated_scripted_resource"),
        ("merged_output_resource_quarantined", ErrorCode.QUARANTINED, "merged_output_quarantined"),
        ("merged_output_skill_digest_quarantined", ErrorCode.QUARANTINED, "merged_output_quarantined"),
        (
            "merged_output_accompanying_forbidden_ident",
            ErrorCode.INVALID_INPUT,
            "project_content_rejected:examples.md:forbidden_identifier:chk-z-9",
        ),
        ("source_quarantined", ErrorCode.QUARANTINED, "merge_source_quarantined_or_restricted"),
        ("wrong_action", ErrorCode.REVISION_CONFLICT, "approval_action_mismatch"),
        ("invalid_signature", ErrorCode.UNAUTHENTICATED, "invalid_approval_signature"),
        ("signer_revoked", ErrorCode.UNAUTHENTICATED, "signer_revoked"),
        ("exact_expiry_instant", ErrorCode.REVISION_CONFLICT, "approval_expired"),
        ("risk_policy_version_mismatch", ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch"),
        ("subject_revision_mismatch", ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch"),
        ("unissued_nonce", ErrorCode.UNAUTHENTICATED, "unissued_nonce"),
        ("nonce_binding_mismatch", ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch"),
    ],
)
def test_approve_variant_merge_refuses_stale_quarantined_or_unsigned(
    case_kind: str, expected_code: ErrorCode, expected_reason: str
) -> None:
    """Lens 6: merge approval rechecks source heads, live merged closure, quarantine, and challenge."""
    store, refs, var_a, var_b = _setup_deploy_merge_fixture()
    merged_res = (
        SkillResource("SKILL.md", b"# Deploy\nMerged clean workflow.\n"),
        SkillResource("examples.md", b"Notes referencing rollout marker chk-z-9.\n"),
    )
    prop = store.propose_variant_merge(
        refs.operator_cli,
        proposal_id="merge-neg-1",
        owner_id=refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-merged",
        new_variant_id="var-merged",
        merged_resources=merged_res,
    )
    now = store.now
    sig, msg = _signed_merge(
        store,
        refs,
        prop,
        action=ApprovalAction.SKILL_ACTIVATE if case_kind == "wrong_action" else ApprovalAction.SKILL_PROMOTE,
        risk_policy_version=RISK_POLICY_VERSION + 1
        if case_kind == "risk_policy_version_mismatch"
        else RISK_POLICY_VERSION,
        subject_revision=2 if case_kind == "subject_revision_mismatch" else 1,
        issue_nonce=case_kind != "unissued_nonce",
        nonce_subject_override="wrong-merge-subject" if case_kind == "nonce_binding_mismatch" else None,
    )

    if case_kind == "source_variant_advanced":
        res_a2 = (SkillResource("SKILL.md", b"# Deploy A2\nUpdated.\n"),)
        var_a2 = replace(
            var_a,
            ref=SkillRef("skill-deploy-a", 1, 2, compute_skill_version_digest("skill-deploy-a", res_a2)),
            resources=res_a2,
            parent_refs=(var_a.ref,),
        )
        store.add_skill(var_a2, set_project_head=False, set_owner_head=True)
    elif case_kind == "merged_resources_tampered":
        store.merge_proposals[prop.proposal_id] = replace(
            prop,
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nTAMPERED MERGED BYTES.\n"),
                merged_res[1],
            ),
        )
    elif case_kind == "merged_output_executable_mutated":
        store.merge_proposals[prop.proposal_id] = replace(
            prop,
            merged_resources=(
                replace(merged_res[0], executable=True),
                merged_res[1],
            ),
        )
    elif case_kind == "merged_output_command_ref_mutated":
        store.merge_proposals[prop.proposal_id] = replace(
            prop,
            merged_resources=(
                merged_res[0],
                replace(merged_res[1], command_reference=True),
            ),
        )
    elif case_kind == "merged_output_resource_quarantined":
        store.quarantine_digest(merged_res[1].digest)
    elif case_kind == "merged_output_skill_digest_quarantined":
        store.quarantine_digest(prop.merged_ref_digest)
    elif case_kind == "merged_output_accompanying_forbidden_ident":
        store.register_repo(RepoPolicy("repo-z", refs.owner_id), checkout_ids=("chk-z-9",))
    elif case_kind == "source_quarantined":
        store.quarantine_digest(var_b.resources[0].digest)
    elif case_kind == "invalid_signature":
        sig = bytes([sig[0] ^ 0xFF]) + sig[1:]
    elif case_kind == "signer_revoked":
        store.revoke_signer(refs.signer.signer_id)
    elif case_kind == "exact_expiry_instant":
        now = msg.expires_at

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as err:
        store.approve_variant_merge(refs.operator_cli, prop.proposal_id, msg, refs.signer.signer_id, sig, now=now)
    assert err.value.code is expected_code
    assert expected_reason in err.value.message
    after = store.capture_state(repo_principals=rp)
    assert_promotion_state_unchanged(before, after)


def test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval(trusted_tmp: Path) -> None:
    """§8.11 (Q25) & §20 case 92: ChangeProposal targeting harness skill dir fails pre-approval; non-skill succeeds."""
    clock = FakeClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    data_root = trusted_tmp / "data"
    checkout = trusted_tmp / "checkout"
    home = trusted_tmp / "home"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)

    harness_skill_targets = (
        (checkout, ".claude/skills/promoted/SKILL.md"),
        (checkout, ".codex/skills/promoted/SKILL.md"),
        (checkout, ".agents/skills/promoted/SKILL.md"),
        (checkout, ".gemini/skills/promoted/SKILL.md"),
        (checkout, ".gemini/antigravity/skills/promoted/SKILL.md"),
        (checkout, ".gemini/config/skills/promoted/SKILL.md"),
        (home, ".claude/skills/user-global/SKILL.md"),
        (home, ".codex/skills/user-global/SKILL.md"),
    )

    rt = open_kernel_job_runtime(data_root, os_, role="sp4-4-q25")
    try:
        proposals = StoreProposalAdapter(rt.store, os_)
        authority = PolicyApplyAuthority(rt.policy)
        svc = ReviewApplyService(proposals, authority, os_, data_root=data_root, home_dir=home)

        # Positive twin: legitimate non-skill target (CLAUDE.md guidance block) creates a PENDING proposal
        ok_prop = svc.create_proposal(
            owner_id="owner-dan",
            kind="bootstrap",
            reason="add non-skill guidance block",
            resources=(RiskResource("c1"),),
            targets=(TargetWriteInput(checkout, "CLAUDE.md", b"# Guidance\nClean.\n", ManagedFormat.RAW, "c1-ok"),),
        )
        assert len(svc.list_proposals()) == 1

        for target_root, rel_path in harness_skill_targets:
            with pytest.raises(BrainError) as path_err:
                assert_not_skill_or_internal_target(
                    str(target_root), rel_path, data_root=str(data_root), home_dir=str(home)
                )
            assert path_err.value.code is ErrorCode.UNSAFE_PATH

            with pytest.raises(BrainError) as skill_kind_err:
                svc.create_proposal(
                    owner_id="owner-dan",
                    kind="skill_sync",
                    reason="skill mutations must use skill_activate instead of workspace proposals",
                    resources=(RiskResource("c1"),),
                    targets=(TargetWriteInput(target_root, rel_path, b"# Forbidden\n", ManagedFormat.RAW, "q25"),),
                )
            assert skill_kind_err.value.code is ErrorCode.INVALID_INPUT
            assert not (target_root / rel_path).exists()

            with pytest.raises(BrainError) as svc_err:
                svc.create_proposal(
                    owner_id="owner-dan",
                    kind="bootstrap",
                    reason="must never touch harness skill dir",
                    resources=(RiskResource("c1"),),
                    targets=(TargetWriteInput(target_root, rel_path, b"# Forbidden\n", ManagedFormat.RAW, "q25"),),
                )
            assert svc_err.value.code is ErrorCode.UNSAFE_PATH
            assert not (target_root / rel_path).exists()

        assert [p.proposal_id for p in svc.list_proposals()] == [ok_prop.proposal_id]
    finally:
        rt.close()


def test_sp4_4_batch_promotion_and_evidence_isolation() -> None:
    """SP4-4 anchor: multi-skill batch promotion across X/Y via OperatorService + grant & Evidence isolation."""
    from superbrain.application.approvals import OperatorService

    store, refs = build_repo_xy_batch_dataset()
    try:
        # Before approval: Y cannot see/read repo-X skills or private evidence
        assert store.prepare_task(refs.principal_y, refs.repo_y) == []
        for sref in (refs.alpha_v2.ref, refs.beta_v1.ref):
            with pytest.raises(BrainError) as pre_err:
                store.get_artifact(refs.principal_y, refs.repo_y, sref)
            assert pre_err.value.code is ErrorCode.NOT_FOUND
        with pytest.raises(BrainError) as ev_pre:
            store.read_evidence(refs.principal_y, refs.repo_y, refs.ev_alpha_2.evidence_id)
        assert ev_pre.value.code is ErrorCode.NOT_FOUND

        manifest = build_batch_promotion_manifest(
            store_id=refs.store_id,
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            records=(refs.alpha_v2, refs.beta_v1),
        )
        op_svc = OperatorService(
            store.rt.policy,
            ssh_verifier=lambda: store.ssh_verifier,
            skill_activation=store.skill_service,
            skill_promotion=store.promotion_service,
        )
        out = _op_approve_3phase(
            op_svc,
            refs.operator_cli,
            proposal_ref=f"skill_promote.batch.{manifest.manifest_digest()}",
            signer_id=refs.signer.signer_id,
            signer_key=refs.signer_key,
            promotion_payload=_manifest_payload(manifest),
        )
        prop_out = out["proposal"]
        assert isinstance(prop_out, dict)
        assert prop_out["status"] == "committed"
        grant_id = str(prop_out["grant_id"])
        grant = store.rt.policy.read_skill_promotion_grant(grant_id)
        assert grant is not None and grant.status == "committed"
        assert grant.grant_action == "skill_promote" and grant.restore_epoch == 1
        assert len(grant.items) == 2

        # After approval: Y nominates & reads BOTH owner skills; X pin keeps alpha_v1; X Evidence stays private!
        y_cands = {c.skill_ref for c in store.prepare_task(refs.principal_y, refs.repo_y)}
        assert len(y_cands) == 2
        snap = store.capture_state(repo_principals={refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y})
        for orig_rec in (refs.alpha_v2, refs.beta_v1):
            own_ref = snap.owner_heads[(refs.owner_id, orig_rec.group_id, orig_rec.variant_id)]
            assert own_ref in y_cands
            got = store.get_artifact(refs.principal_y, refs.repo_y, own_ref)
            assert got.status == "ok" and got.promoted is True
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-alpha")] == refs.alpha_v1.ref
        assert store.read_evidence(refs.principal_x, refs.repo_x, refs.ev_alpha_2.evidence_id).content == (
            refs.ev_alpha_2.content
        )
        for ev_id in (refs.ev_alpha_2.evidence_id, refs.ev_beta_1.evidence_id):
            with pytest.raises(BrainError) as ev_y:
                store.read_evidence(refs.principal_y, refs.repo_y, ev_id)
            assert ev_y.value.code is ErrorCode.NOT_FOUND
    finally:
        store.close()


def test_sp4_4_atomic_batch_reject_on_drift_and_quarantine(trusted_tmp: Path) -> None:
    """SP4-4 anchor: post-sign drift/quarantine aborts whole batch atomically & Q25 blocks pre-approval."""
    from superbrain.application.approvals import OperatorService

    for mut_kind, exp_code in (
        ("resource_tamper", ErrorCode.REVISION_CONFLICT),
        ("restore_epoch_bump", ErrorCode.REVISION_CONFLICT),
        ("signer_revoked", ErrorCode.UNAUTHENTICATED),
        ("quarantined_item2", ErrorCode.QUARANTINED),
    ):
        store, refs = build_repo_xy_batch_dataset()
        try:
            manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
            if mut_kind == "resource_tamper":
                tampered_res = (refs.beta_v1.resources[0], SkillResource("notes.md", b"tampered"))
                with store.rt.store.transaction() as txn:
                    dig = store.rt.store.cas.put(b"tampered")
                    txn.db.execute(
                        "UPDATE skill_revisions SET l1_ref = ? WHERE skill_id = ?",
                        (dig, refs.beta_v1.ref.skill_id),
                    )
                _ = tampered_res
            elif mut_kind == "restore_epoch_bump":
                store.restore_epoch = 2
                with store.rt.store.transaction() as txn:
                    txn.db.execute(
                        "UPDATE skill_revisions SET revision_epoch = 2 WHERE skill_id = ?",
                        (refs.beta_v1.ref.skill_id,),
                    )
                    txn.db.execute(
                        "UPDATE skill_heads SET head_revision_epoch = 2, active_revision_epoch = 2 "
                        "WHERE head_skill_id = ?",
                        (refs.beta_v1.ref.skill_id,),
                    )
            elif mut_kind == "signer_revoked":
                store.revoke_signer(refs.signer.signer_id)
            elif mut_kind == "quarantined_item2":
                store.quarantine_digest(refs.beta_v1.resources[0].digest)

            rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
            before = store.capture_state(repo_principals=rp)
            with pytest.raises(BrainError) as err:
                store.commit_batch_promotion(
                    refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now
                )
            assert err.value.code is exp_code
            assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
            assert store.prepare_task(refs.principal_y, refs.repo_y) == []
        finally:
            store.close()

    # Q25 pre-approval enforcement via real ReviewApplyService + OperatorService
    clock = FakeClock(datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    os_ = os_adapters(clock=clock)
    data_root = trusted_tmp / "q25-rt"
    checkout = trusted_tmp / "q25-chk"
    home = trusted_tmp / "q25-home"
    checkout.mkdir()
    home.mkdir()
    os_.permissions.secure_directory(checkout)
    os_.permissions.secure_directory(home)
    rt = open_kernel_job_runtime(data_root, os_, role="sp4-q25")
    try:
        ra = ReviewApplyService(
            StoreProposalAdapter(rt.store, os_),
            PolicyApplyAuthority(rt.policy),
            os_,
            data_root=data_root,
            home_dir=home,
        )
        for bad_kind in ("skill_sync", "skill_promote", "skill_activate"):
            with pytest.raises(BrainError) as k_err:
                ra.create_proposal(
                    owner_id="owner-dan",
                    kind=bad_kind,
                    reason="try skill sync",
                    resources=(RiskResource("c1"),),
                    targets=(TargetWriteInput(checkout, "README.md", b"# nope\n", ManagedFormat.RAW, "c1"),),
                )
            assert k_err.value.code is ErrorCode.INVALID_INPUT
        for rel in ("skill_sync/s/SKILL.md", ".claude/skills/s/SKILL.md", ".codex/skills/s/SKILL.md"):
            with pytest.raises(BrainError) as p_err:
                ra.create_proposal(
                    owner_id="owner-dan",
                    kind="doc_update",
                    reason="bad dir",
                    resources=(RiskResource("c1"),),
                    targets=(TargetWriteInput(checkout, rel, b"# blocked\n", ManagedFormat.RAW, "q25"),),
                )
            assert p_err.value.code is ErrorCode.UNSAFE_PATH
        op = OperatorService(rt.policy, ssh_verifier=lambda: None, review_apply=ra)
        assert ra.list_proposals() == ()
        with pytest.raises(BrainError) as op_nf:
            op.prepare_call(
                "/v2/operator/proposal/approve",
                Principal("user-cli", "owner-dan", "cli", "mac-x"),
                {"proposal_id": "nonexistent-q25"},
            )
        assert op_nf.value.code is ErrorCode.NOT_FOUND
    finally:
        rt.close()


def test_sp4_4_variant_merge_default_threshold_and_dormant() -> None:
    """SP4-4 anchor: merge proposal + OperatorService approval + §19 >=5 ReadAck / >=2 repo / 90d dormant."""
    from superbrain.application.approvals import OperatorService

    store, refs, var_a, var_b = _setup_deploy_merge_fixture()
    try:
        op_svc = OperatorService(
            store.rt.policy,
            ssh_verifier=lambda: store.ssh_verifier,
            skill_activation=store.skill_service,
            skill_promotion=store.promotion_service,
        )
        merged_res = (SkillResource("SKILL.md", b"# Deploy\nMerged A+B.\n"),)
        prop = store.propose_variant_merge(
            refs.operator_cli,
            proposal_id="anchor-merge-1",
            owner_id=refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id="skill-deploy-merged",
            new_variant_id="var-merged",
            merged_resources=merged_res,
        )
        assert prop.merged_lineage == (var_a.lineage | var_b.lineage)
        assert store.owner_defaults[(refs.owner_id, "grp-deploy")] == "var-a"
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-deploy")] == var_a.ref

        out_m = _op_approve_3phase(
            op_svc,
            refs.operator_cli,
            proposal_ref=f"skill_promote.merge.{prop.proposal_id}",
            signer_id=refs.signer.signer_id,
            signer_key=refs.signer_key,
        )
        m_prop_out = out_m["proposal"]
        assert isinstance(m_prop_out, dict)
        raw_m_ref = m_prop_out["skill_ref"]
        assert isinstance(raw_m_ref, dict)
        merged_ref = SkillRef.from_dict(raw_m_ref)
        assert store.skills[merged_ref].lineage == (var_a.lineage | var_b.lineage)
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-deploy")] == var_a.ref
        assert store.owner_defaults[(refs.owner_id, "grp-deploy")] == "var-a"
    finally:
        store.close()

    # §19 bounds: 4 vs 5 MCP ReadAcks, 1 repo / 2 tasks vs >=2 repos or >=3 tasks, OperatorService, 89d vs 90d
    d_store, d_refs, d_a, d_b = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, 4)
    try:
        ev4 = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
        assert not ev4.eligible and ev4.valid_read_ack_count == 4 and ev4.reason == "insufficient_read_acks"
        p_c1 = d_store.registered_principals["p-cand-1"]
        _record_delivery_usage(
            d_store, p_c1, "repo-cand-1", d_b,
            event_id="u-ack-4", task_id="task-cand-4", observed_at=d_store.now,
            has_read_ack=True, task_succeeded=True, served_receipt_id="sr-cand-4", read_ack_id="ack-cand-4",
        )
        ev5 = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
        assert ev5.eligible and ev5.valid_read_ack_count == 5 and ev5.proposal is not None

        op_d = OperatorService(
            d_store.rt.policy,
            ssh_verifier=lambda: d_store.ssh_verifier,
            skill_activation=d_store.skill_service,
            skill_promotion=d_store.promotion_service,
        )
        d_out = _op_approve_3phase(
            op_d,
            d_refs.operator_cli,
            proposal_ref=f"skill_promote.default.{ev5.proposal.proposal_digest()}",
            signer_id=d_refs.signer.signer_id,
            signer_key=d_refs.signer_key,
            promotion_payload=_default_proposal_payload(ev5.proposal),
        )
        d_prop_out = d_out["proposal"]
        assert isinstance(d_prop_out, dict)
        assert d_prop_out["default_variant"] == "var-b"
        assert d_store.owner_defaults[(d_refs.owner_id, "grp-def")] == "var-b"
        assert d_store.repo_pins[(d_refs.owner_id, d_refs.repo_x, "grp-def")] == d_a.ref

        # 89d stays active; 90d -> dormant without shifting X's pin; restore recovers to active
        t89 = d_store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS - 1)
        assert d_store.sweep_dormant_variants(d_refs.owner_id, now=t89, config=DormantThresholdConfig()) == ()
        t90 = d_store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
        swept = d_store.sweep_dormant_variants(d_refs.owner_id, now=t90, config=DormantThresholdConfig())
        assert d_a.ref in swept and d_b.ref in swept
        assert d_store.skills[d_b.ref].status is SkillStatus.DORMANT
        assert d_store.prepare_task(d_refs.principal_y, d_refs.repo_y, group_id="grp-def") == []
        px_items = d_store.prepare_task(d_refs.principal_x, d_refs.repo_x, group_id="grp-def")
        assert [c.skill_ref for c in px_items] == [d_a.ref]
        assert "pinned_variant_dormant" in px_items[0].degraded_codes

        rec_b = d_store.restore_dormant_variant(d_refs.operator_cli, d_refs.owner_id, "grp-def", "var-b", now=t90)
        assert rec_b.status is SkillStatus.ACTIVE
        assert d_store.repo_pins[(d_refs.owner_id, d_refs.repo_x, "grp-def")] == d_a.ref
    finally:
        d_store.close()


def test_sp4_4_s20_cases_83_84_85_86_92_96_99_100_runtime(trusted_tmp: Path) -> None:
    """§20 acceptance cases 83, 84, 85, 86, 92, 96, 99, 100 driven over real KernelBridge + SkillStore runtime."""
    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.composition.kernel_bridge import KernelBridge
    from superbrain.core.kernel import Scope, compute_skill_closure_digest
    from superbrain.storage.skills import SkillStore
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    clock = FakeClock(datetime(2026, 12, 6, 12, 0, tzinfo=UTC))
    adapters = os_adapters(clock=clock)
    root = trusted_tmp / "s20-rt"
    chk_x = trusted_tmp / "chk-x"
    chk_y = trusted_tmp / "chk-y"
    chk_x.mkdir()
    chk_y.mkdir()
    rt = open_kernel_job_runtime(root, adapters, role="s20-rt")
    try:
        cred_x = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="mac-x")
        cred_y = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="codex", machine_id="mac-y")
        ws_x = register_workspace_direct(
            rt, clock, cred_x.principal, alias="ws-x", checkout_dir=chk_x,
            remote="https://github.example/dan/repo-s20-x.git",
        )
        ws_y = register_workspace_direct(
            rt, clock, cred_y.principal, alias="ws-y", checkout_dir=chk_y,
            remote="https://github.example/dan/repo-s20-y.git",
        )
        rt.store.reconcile_policy()
        skills = SkillStore(rt.store, rt.policy)
        dom = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert dom is not None
        br = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=dom)

        # Case 83: Repo X and Repo Y fork same OWNER skill S@1 -> isolated project forks, owner head stays S@1
        ow_md = b"# S1 Base\n\n## When to Use\nW\n\n## Procedure\nStep 1\n\n## Pitfalls\nP\n\n## Verification\nV\n"
        ow_ref = SkillRef("sk-s20-83", 0, 1, compute_skill_closure_digest(ow_md, ())[0])
        rt.store.cas.put(ow_md)
        skills.create_and_activate_revision(
            ref=ow_ref, family_id="fam-s20-83", variant_key="default", owner_id="dan", scope=SkillScope.OWNER,
            repo_key="", source=SkillSource.AGENT_REPORTED, title="S20 Case 83 Base",
            l0_summary="Base owner skill", skill_md_bytes=ow_md, resources=(), tags=("s20",), capabilities=(),
            base_ref=None, principal_id="user-cli", approval_id="seed-s20", now=clock.now(),
        )
        sx = Scope(ws_x.repo_id, ws_x.checkout_id)
        sy = Scope(ws_y.repo_id, ws_y.checkout_id)
        tx_prep = _op_dispatch(br, rt, cred_x, "prepare_task", {
            "mode": "work", "workspace_id": ws_x.repo_id, "checkout_id": ws_x.checkout_id,
            "description": "S20 Case 83 Base work", "idempotency_key": "sp44-s20-idem-px-01",
        }, scope=sx)
        ty_prep = _op_dispatch(br, rt, cred_y, "prepare_task", {
            "mode": "work", "workspace_id": ws_y.repo_id, "checkout_id": ws_y.checkout_id,
            "description": "S20 Case 83 Base work", "idempotency_key": "sp44-s20-idem-py-01",
        }, scope=sy)
        fx = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-fx-01",
            "skill_patch": {"base_ref": ow_ref.to_dict(), "verification": "X fork verification", "adopt": True},
        }, scope=sx)
        fy = _op_dispatch(br, rt, cred_y, "submit_episode", {
            "task_id": ty_prep["task_id"], "session_id": "s-y", "workspace_id": ws_y.repo_id,
            "checkout_id": ws_y.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-fy-01",
            "skill_patch": {"base_ref": ow_ref.to_dict(), "verification": "Y fork verification", "adopt": True},
        }, scope=sy)
        fx_ref = SkillRef.from_dict(fx["skill_ref"])
        fy_ref = SkillRef.from_dict(fy["skill_ref"])
        assert fx["skill_scope"] == "project" and fy["skill_scope"] == "project" and fx_ref != fy_ref
        fx_dup = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-fx-01",
            "skill_patch": {"base_ref": ow_ref.to_dict(), "verification": "X fork verification", "adopt": True},
        }, scope=sx)
        assert str(fy_ref.skill_id) not in str(fx_dup.get("similar_skill_refs", []))
        assert skills.list_scope_head_rows(owner_id="dan", scope=SkillScope.OWNER, repo_key="")[0].ref == ow_ref

        # Case 84: Multi-variant coexistence + patch with adopt=False preserves pin S@1 then adopt=True moves pin
        d_a = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x2", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-var-a",
            "skill_draft": {
                "title": "Case 84 Var A", "when_to_use": "W",
                "procedure": "Step A", "pitfalls": "P", "verification": "V", "adopt": True,
            },
        }, scope=sx)
        r_a1 = SkillRef.from_dict(d_a["skill_ref"])
        d_b = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x2", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-var-b",
            "skill_draft": {
                "title": "Case 84 Var B", "variant_of": r_a1.to_dict(),
                "when_to_use": "W", "procedure": "Step B", "pitfalls": "P", "verification": "V",
            },
        }, scope=sx)
        assert d_b["family_id"] == d_a["family_id"] and d_b["variant_id"] != d_a["variant_id"]
        p_noadopt = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x2", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-patch-no",
            "skill_patch": {"base_ref": r_a1.to_dict(), "verification": "V2 no adopt", "adopt": False},
        }, scope=sx)
        r_a2 = SkillRef.from_dict(p_noadopt["skill_ref"])
        pin_no = skills.get_pin(repo_id=ws_x.repo_id, family_id=str(d_a["family_id"]))
        assert pin_no is not None and pin_no.ref == r_a1
        got_explicit = _op_dispatch(br, rt, cred_x, "get_artifact", {
            "kind": "skill", "workspace_id": ws_x.repo_id, "task_id": tx_prep["task_id"],
            "skill_ref": r_a2.to_dict(), "level": "L1", "idempotency_key": "sp44-s20-idem-get-exp",
        }, scope=sx)
        assert got_explicit["status"] == "ok"
        p_adopt = _op_dispatch(br, rt, cred_x, "submit_episode", {
            "task_id": tx_prep["task_id"], "session_id": "s-x2", "workspace_id": ws_x.repo_id,
            "checkout_id": ws_x.checkout_id, "evidence": [], "idempotency_key": "sp44-s20-idem-patch-yes",
            "skill_patch": {"base_ref": r_a2.to_dict(), "verification": "V3 adopt", "adopt": True},
        }, scope=sx)
        r_a3 = SkillRef.from_dict(p_adopt["skill_ref"])
        pin_yes = skills.get_pin(repo_id=ws_x.repo_id, family_id=str(d_a["family_id"]))
        assert pin_yes is not None and pin_yes.ref == r_a3

        # Case 92, 99, 100: zero files in chk_x/chk_y & quarantine blocks reads
        assert list(chk_x.iterdir()) == [] and list(chk_y.iterdir()) == []
        from superbrain.ports.policy import IntentKind

        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": r_a3.digest})
        got_q = _op_dispatch(br, rt, cred_x, "get_artifact", {
            "kind": "skill", "workspace_id": ws_x.repo_id, "task_id": tx_prep["task_id"],
            "skill_ref": r_a3.to_dict(), "level": "L1", "idempotency_key": "sp44-s20-idem-get-quar",
        }, scope=sx)
        assert got_q["status"] == "redacted"
    finally:
        rt.close()


def test_sp4_4_crash_recovery_policy_restore_reopen_and_kernel_bridge_outcomes(trusted_tmp: Path) -> None:
    """Real crashpoints (`after_policy_before_head_commit`, `after_head_commit_before_grant_end`),
    ``policy_restore`` invalidation, DB reopen persistence & ``KernelBridge.record_outcome`` gating.
    """
    import base64
    import os
    import subprocess
    import sys

    from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
    from superbrain.composition.kernel_bridge import KernelBridge
    from superbrain.core.kernel import ObjectRef, Scope, compute_skill_closure_digest
    from superbrain.ports.skills import SkillDefaultProposalRecord, SkillPromotionGrantItemRecord
    from superbrain.storage.backup import create_policy_backup
    from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS
    from superbrain.storage.restore import restore_policy
    from superbrain.storage.skills import SkillStore
    from tests.support.inc2_fixture import reopen_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    # Part 1: Crash recovery across both crashpoints via real subprocess + reopen_kernel_job_runtime
    for cp_name, expect_committed in (
        ("skill.activate.after_policy_before_head_commit", False),
        ("skill.activate.after_head_commit_before_grant_end", True),
    ):
        store, refs = build_repo_xy_batch_dataset()
        root_dir = store.root_dir
        sid = store.store_id
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
        store.rt.policy.close()
        store.rt.store.close()
        store.rt.lease.release()

        run_py = "\n".join([
            "import base64, datetime as dt",
            "from pathlib import Path",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application._skill_promotion_operator import manifest_from_payload",
            "from superbrain.application.skill_promotion import SkillPromotionService",
            "from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage",
            "from superbrain.core.kernel import Principal",
            "from superbrain.storage.skills import SkillStore",
            "from tests.support._sp4_runtime_proxies import EdSshVerifier",
            "from tests.support.clock import FakeClock",
            "from tests.support.inc2_fixture import reopen_kernel_job_runtime",
            f"clock = FakeClock(dt.datetime.fromisoformat({store.now.isoformat()!r}))",
            f"rt = reopen_kernel_job_runtime(Path({str(root_dir)!r}), {sid!r}, os_adapters(clock=clock))",
            "sk = SkillStore(rt.store, rt.policy)",
            "promo = SkillPromotionService(store=rt.store, skills=sk, policy=rt.policy, "
            "clock=clock, ssh_verifier=EdSshVerifier())",
            f"man = manifest_from_payload({sid!r}, {refs.owner_id!r}, {_manifest_payload(manifest)!r})",
            f"msg = ApprovalMessage.from_dict({msg.to_dict()!r})",
            f"sig = base64.b64decode({base64.b64encode(sig).decode('ascii')!r})",
            f"actor = Principal({refs.operator_cli.principal_id!r}, {refs.owner_id!r}, "
            f"{refs.operator_cli.harness_id!r}, {refs.operator_cli.machine_id!r})",
            "try:",
            f"    promo.commit_batch_promotion(actor=actor, manifest=man, approval=msg, "
            f"signer_id={refs.signer.signer_id!r}, channel=ApprovalChannel.SSH_KEY, signature=sig, now=clock.now())",
            "finally:",
            "    rt.close()",
        ])
        env_cp = dict(os.environ)
        env_cp["SUPERBRAIN_CRASHPOINT"] = cp_name
        proc = subprocess.run([sys.executable, "-c", run_py], env=env_cp, capture_output=True, text=True, check=False)
        assert proc.returncode == 86 and f"CRASHPOINT_HIT {cp_name}" in proc.stderr, (cp_name, proc.stderr)

        rt2 = reopen_kernel_job_runtime(root_dir, sid, os_adapters(clock=store.clock))
        try:
            sk2 = SkillStore(rt2.store, rt2.policy)
            p2 = SkillPromotionService(store=rt2.store, skills=sk2, policy=rt2.policy, clock=store.clock)
            assert len(rt2.policy.list_open_skill_promotion_grants()) == 1
            rec = p2.reconcile_pending_promotions()
            assert len(rec) == 1
            assert rec[0].status == ("committed" if expect_committed else "aborted")
            assert p2.reconcile_pending_promotions() == ()
            own_heads = sk2.list_scope_head_rows(owner_id=refs.owner_id, scope=SkillScope.OWNER, repo_key="")
            assert (len(own_heads) == 2) is expect_committed
        finally:
            rt2.close()
            import shutil

            shutil.rmtree(root_dir, ignore_errors=True)

    # Part 2: policy_restore marks open grant invalidated_by_restore; KernelBridge.record_outcome drives rate gate!
    clock = FakeClock(datetime(2026, 12, 6, 14, 0, tzinfo=UTC))
    adapters = os_adapters(clock=clock)
    rt_root = trusted_tmp / "sp4-restore-outcome"
    chk = trusted_tmp / "chk-ro"
    chk.mkdir()
    rt = open_kernel_job_runtime(rt_root, adapters, role="sp4-ro")
    try:
        cred = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="claude-code", machine_id="mac-1")
        ws = register_workspace_direct(
            rt, clock, cred.principal, alias="ws-1", checkout_dir=chk,
            remote="https://github.example/dan/repo-ro-1.git",
        )
        cred2 = seed_principal_and_credential(rt.policy, owner_id="dan", harness_id="codex", machine_id="mac-2")
        chk2 = trusted_tmp / "chk-ro-2"
        chk2.mkdir()
        ws2 = register_workspace_direct(
            rt, clock, cred2.principal, alias="ws-2", checkout_dir=chk2,
            remote="https://github.example/dan/repo-ro-2.git",
        )
        rt.store.reconcile_policy()
        enr, _skey = enroll_ed25519_signer("dan")
        s_rec = rt.policy.enroll_first_signer(enr)

        nonce = rt.policy.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE, subject_id="subj-rest", risk_level=RiskLevel.HIGH
        )

        open_msg = ApprovalMessage(
            store_id=rt.store.store_id, owner_id="dan", trust_generation=rt.policy.trust_generation(),
            action=ApprovalAction.SKILL_PROMOTE, subject_id="subj-rest", subject_revision=1,
            resource_digests=(), target_files=(), risk_level=RiskLevel.HIGH,
            risk_policy_version=RISK_POLICY_VERSION, recovery_scope=RecoveryScope.NONE,
            nonce=nonce.nonce, expires_at=nonce.expires_at,
        )
        grant_open = rt.policy.consume_approval_and_open_skill_promotion_grant(
            approval=open_msg, signer_id=s_rec.signer_id, channel=ApprovalChannel.SSH_KEY,
            source_repo_id=ws.repo_id, manifest_digest="sha256:" + "a" * 64,
            expected_restore_epoch=rt.policy.live_restore_epoch(),
            items=(
                SkillPromotionGrantItemRecord(
                    0, "sk-1", 1, 1, "sha256:" + "b" * 64, "sha256:" + "c" * 64, None
                ),
            ),
            now=clock.now(),
        )
        pol_bkp = create_policy_backup(rt.policy, adapters, now=clock.now())
        sid = rt.store.store_id
        data_root_ref = rt.store.root
        rt.store.close()
        rt.policy.close()
        restore_policy(
            data_root_ref,
            rt.lease,
            adapters,
            pol_bkp,
            store_id=sid,
            migrations=KERNEL_POLICY_MIGRATIONS,
            now=clock.now(),
        )
        rt.lease.release()

        rt = reopen_kernel_job_runtime(rt_root, sid, adapters)
        restored_g = rt.policy.read_skill_promotion_grant(grant_open.grant_id)
        assert restored_g is not None and restored_g.status == "invalidated_by_restore"
        with pytest.raises(BrainError) as inv_err:
            rt.policy.end_skill_promotion_grant(grant_open.grant_id, status="committed")
        assert inv_err.value.code is ErrorCode.REVISION_CONFLICT

        # Real KernelBridge.record_outcome feeding candidate/default success rate evaluation across reopen
        sk = SkillStore(rt.store, rt.policy)
        promo = SkillPromotionService(store=rt.store, skills=sk, policy=rt.policy, clock=clock)
        dom = build_default_handoff_domain(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert dom is not None
        br = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=dom)

        md_a = b"# Def A\n\n## When to Use\nW\n\n## Procedure\nA\n\n## Pitfalls\nP\n\n## Verification\nV\n"
        md_b = b"# Cand B\n\n## When to Use\nW\n\n## Procedure\nB\n\n## Pitfalls\nP\n\n## Verification\nV\n"
        ref_a = SkillRef("sk-kb-a", 0, 1, compute_skill_closure_digest(md_a, ())[0])
        ref_b = SkillRef("sk-kb-b", 0, 1, compute_skill_closure_digest(md_b, ())[0])
        rt.store.cas.put(md_a)
        rt.store.cas.put(md_b)
        for vkey, rref, rmd in (("var_a", ref_a, md_a), ("var_b", ref_b, md_b)):
            sk.create_and_activate_revision(
                ref=rref, family_id="fam-kb-def", variant_key=vkey, owner_id="dan", scope=SkillScope.OWNER,
                repo_key="", source=SkillSource.AGENT_REPORTED, title=f"KB {vkey}",
                l0_summary=f"KB {vkey}", skill_md_bytes=rmd, resources=(), tags=("kb",), capabilities=(),
                base_ref=None, principal_id="user-cli", approval_id="seed-kb", now=clock.now(),
            )
        with rt.store.transaction() as txn:
            for rref in (ref_a, ref_b):
                record_skill_submission(
                    txn.db, rref, owner_id="dan", repo_id=ws.repo_id, stamp=iso_utc(clock.now()))
            sk.tx_upsert_default_proposal(
                txn,
                SkillDefaultProposalRecord(
                    "seed-kb-def", "dan", "fam-kb-def", None, None, "var_a", ref_a, "[]",
                    5, 2, 2, 1, 1, 0, 0, digest_bytes(b"seed-kb"), "approved", "apr-seed",
                    clock.now().isoformat().replace("+00:00", "Z"),
                    clock.now().isoformat().replace("+00:00", "Z"),
                ),
            )
        # Send 1 success for default var_a (rate 1.0) and 5 ReadAcks (2 failures, 3 successes -> 0.6) for var_b
        pairs = [
            (cred, ws, Scope(ws.repo_id, ws.checkout_id), ref_a, "success", "def-a-0"),
            (cred, ws, Scope(ws.repo_id, ws.checkout_id), ref_b, "success", "cand-b-0"),
            (cred2, ws2, Scope(ws2.repo_id, ws2.checkout_id), ref_b, "success", "cand-b-1"),
            (cred, ws, Scope(ws.repo_id, ws.checkout_id), ref_b, "success", "cand-b-2"),
            (cred2, ws2, Scope(ws2.repo_id, ws2.checkout_id), ref_b, "failure", "cand-b-3"),
            (cred, ws, Scope(ws.repo_id, ws.checkout_id), ref_b, "failure", "cand-b-4"),
        ]
        for idx, (c, w, sc, sref, outc, tag) in enumerate(pairs):
            if idx == 1:
                sk.pin_family(
                    repo_id=ws.repo_id, family_id="fam-kb-def", ref=ref_b, owner_id="dan",
                    scope=SkillScope.OWNER, repo_key="", variant_key="var_b", principal_id="user-cli", now=clock.now(),
                )
                sk.pin_family(
                    repo_id=ws2.repo_id, family_id="fam-kb-def", ref=ref_b, owner_id="dan",
                    scope=SkillScope.OWNER, repo_key="", variant_key="var_b", principal_id="user-cli", now=clock.now(),
                )
            p_res = _op_dispatch(br, rt, c, "prepare_task", {
                "mode": "work", "workspace_id": w.repo_id, "checkout_id": w.checkout_id,
                "description": f"KB work {tag}", "idempotency_key": f"sp44-kb-idem-p-{tag}",
            }, scope=sc)
            g_res = _op_dispatch(br, rt, c, "get_artifact", {
                "kind": "skill", "workspace_id": w.repo_id, "task_id": p_res["task_id"],
                "delivery_id": p_res["delivery_id"], "skill_ref": sref.to_dict(),
                "level": "L1", "idempotency_key": f"sp44-kb-idem-g-{tag}",
            }, scope=sc)
            br.finalize_send_attempt(br.build_send_completion(str(g_res["served_receipt_id"])))
            digs = [{"name": r["name"], "digest": r["digest"]} for r in g_res["resources"]]
            app_obj = ObjectRef("skill", sref.skill_id, sref.revision, sref.digest, revision_epoch=sref.revision_epoch)
            _op_dispatch(br, rt, c, "record_outcome", {
                "workspace_id": w.repo_id, "delivery_id": p_res["delivery_id"], "outcome": outc,
                "applied_refs": [app_obj.to_dict()],
                "read_acks": [{
                    "served_receipt_id": g_res["served_receipt_id"], "task_id": p_res["task_id"],
                    "artifact_id": sref.skill_id, "revision_epoch": sref.revision_epoch,
                    "revision": sref.revision, "resource_digests": digs,
                    "artifact_kind": "skill", "artifact_digest": sref.digest,
                }],
                "idempotency_key": f"sp44-kb-idem-o-{tag}",
            }, scope=sc)
        ev_inf = promo.evaluate_default_switch(owner_id="dan", group_id="fam-kb-def", candidate_variant="var_b")
        assert ev_inf.valid_read_ack_count == 5 and ev_inf.distinct_repos == 2
        assert ev_inf.candidate_success_rate == pytest.approx(0.6)
        assert ev_inf.default_success_rate == pytest.approx(1.0)
        assert not ev_inf.eligible and ev_inf.reason == "inferior_success_rate"
    finally:
        rt.close()


def test_sp4_4_r1_f1_post_commit_grant_close_and_reconcile_merge_default() -> None:
    """R1 F1: post-commit grant-close keeps grants open; reconcile settles batch, merge, and default."""
    import base64
    import os
    import subprocess
    import sys
    from typing import Any, cast

    from superbrain.application._skill_promotion_defaults import apply_default_switch_op
    from superbrain.application._skill_promotion_variants import approve_variant_merge_op
    from superbrain.application.privacy import PrivacyFilter
    from superbrain.application.skill_promotion import SkillPromotionService
    from superbrain.storage.skills import SkillStore
    from tests.support._sp4_runtime_proxies import EdSshVerifier
    from tests.support.inc2_fixture import reopen_kernel_job_runtime

    class _FailCommitClosePolicy:
        def __init__(self, inner: Any, *, invalidated: bool = False) -> None:
            self._inner = inner
            self._invalidated = invalidated
            self.aborted_calls: list[str] = []

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def read_skill_promotion_grant(self, grant_id: str) -> Any:
            rec = self._inner.read_skill_promotion_grant(grant_id)
            if self._invalidated and rec is not None:
                return replace(rec, status="invalidated_by_restore")
            return rec

        def end_skill_promotion_grant(self, grant_id: str, *, status: str, ended_at: str | None = None) -> Any:
            if status == "aborted":
                self.aborted_calls.append(grant_id)
                return self._inner.end_skill_promotion_grant(grant_id, status=status, ended_at=ended_at)
            raise BrainError(ErrorCode.IO_ERROR, "simulated post-commit grant close failure")

    # Part A: Post-commit grant-close preserves open grant and reconciles cleanly across batch/merge/default
    # 1) Batch
    b_store, b_refs = build_repo_xy_batch_dataset()
    try:
        man, b_sig, b_msg = _signed_batch(b_store, b_refs, (b_refs.alpha_v2,))
        wrap_pol = _FailCommitClosePolicy(b_store.rt.policy)
        svc = SkillPromotionService(
            store=b_store.rt.store, skills=b_store.skill_store, policy=cast(Any, wrap_pol),
            clock=b_store.clock, ssh_verifier=EdSshVerifier(), restrictions=b_store._restrictions,
        )
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            svc.commit_batch_promotion(
                actor=b_refs.operator_cli, manifest=man, approval=b_msg,
                signer_id=b_refs.signer.signer_id, signature=b_sig,
            )
        assert wrap_pol.aborted_calls == []
        open_g = b_store.rt.policy.list_open_skill_promotion_grants()
        assert len(open_g) == 1 and open_g[0].status == "open"
        rec_b = b_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_b) == 1 and rec_b[0].status == "committed"
    finally:
        b_store.close()

    # 2) Variant merge post-commit grant close failure -> reconcile commits cleanly
    m_store, m_refs, m_va, m_vb = _setup_deploy_merge_fixture()
    try:
        m_prop = m_store.propose_variant_merge(
            m_refs.operator_cli, proposal_id="m-r1-f1", owner_id=m_refs.owner_id, group_id="grp-deploy",
            variant_a_ref=m_va.ref, variant_b_ref=m_vb.ref, new_skill_id="skill-m-r1f1", new_variant_id="var-r1f1",
            merged_resources=(SkillResource("SKILL.md", b"# Deploy Merged\nClean merge rule.\n"),),
        )
        m_sig, m_msg = _signed_merge(m_store, m_refs, m_prop)
        wrap_m = _FailCommitClosePolicy(m_store.rt.policy)
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            approve_variant_merge_op(
                m_store.rt.store, m_store.skill_store, cast(Any, wrap_m), actor=m_refs.operator_cli,
                proposal_id=m_prop.proposal_id, approval=m_msg, signer_id=m_refs.signer.signer_id,
                signature=m_sig, ssh_verifier=EdSshVerifier(), now=m_store.now, privacy=PrivacyFilter(),
                restrictions=m_store._restrictions,
            )
        assert wrap_m.aborted_calls == []
        open_mg = m_store.rt.policy.list_open_skill_promotion_grants()
        assert len(open_mg) == 1 and open_mg[0].source_repo_id == "__variant_merge__"
        rec_m = m_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_m) == 1 and rec_m[0].status == "committed"
    finally:
        m_store.close()

    # 3) Default switch post-commit grant close failure -> reconcile commits cleanly
    d_store, d_refs, d_va, d_vb = _setup_default_group_with_evidence(5, 5)
    try:
        ev = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
        assert ev.eligible and ev.proposal is not None
        d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
        wrap_d = _FailCommitClosePolicy(d_store.rt.policy)
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            apply_default_switch_op(
                d_store.rt.store, d_store.skill_store, cast(Any, wrap_d), actor=d_refs.operator_cli,
                proposal=ev.proposal, approval=d_msg, signer_id=d_refs.signer.signer_id, signature=d_sig,
                ssh_verifier=EdSshVerifier(), now=d_store.now, privacy=PrivacyFilter(),
                restrictions=d_store._restrictions,
            )
        assert wrap_d.aborted_calls == []
        open_dg = d_store.rt.policy.list_open_skill_promotion_grants()
        assert len(open_dg) == 1 and open_dg[0].source_repo_id == "__default_switch__"
        rec_d = d_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_d) == 1 and rec_d[0].status == "committed"
        assert d_store.skill_store.read_owner_default_variant(d_refs.owner_id, "grp-def") == "var-b"
    finally:
        d_store.close()

    # Part B: Pre-commit grant invalidation never masked or overwritten to aborted across all 3 paths
    b2, r2 = build_repo_xy_batch_dataset()
    try:
        m2, s2, msg2 = _signed_batch(b2, r2, (r2.alpha_v2,))
        inv_p = _FailCommitClosePolicy(b2.rt.policy, invalidated=True)
        svc2 = SkillPromotionService(
            store=b2.rt.store, skills=b2.skill_store, policy=cast(Any, inv_p), clock=b2.clock,
            ssh_verifier=EdSshVerifier(), restrictions=b2._restrictions,
        )
        with pytest.raises(BrainError, match="promotion grant invalidated by restore") as inv_err:
            svc2.commit_batch_promotion(
                actor=r2.operator_cli, manifest=m2, approval=msg2, signer_id=r2.signer.signer_id, signature=s2
            )
        assert inv_err.value.code is ErrorCode.REVISION_CONFLICT and inv_p.aborted_calls == []
    finally:
        b2.close()

    # Part C: Real crashpoints for BOTH approve_variant_merge and apply_default_switch
    for cp_kind, cp_name, exp_status in (
        ("merge", "skill.activate.after_policy_before_head_commit", "aborted"),
        ("merge", "skill.activate.after_head_commit_before_grant_end", "committed"),
        ("default", "skill.activate.after_policy_before_head_commit", "aborted"),
        ("default", "skill.activate.after_head_commit_before_grant_end", "committed"),
    ):
        if cp_kind == "merge":
            c_store, c_refs, c_va, c_vb = _setup_deploy_merge_fixture()
            m_p = c_store.propose_variant_merge(
                c_refs.operator_cli, proposal_id="cp-m", owner_id=c_refs.owner_id, group_id="grp-deploy",
                variant_a_ref=c_va.ref, variant_b_ref=c_vb.ref, new_skill_id="skill-cp-m", new_variant_id="var-cp-m",
                merged_resources=(SkillResource("SKILL.md", b"# Merge CP\nMerged cleanly.\n"),),
            )
            c_sig, c_msg = _signed_merge(c_store, c_refs, m_p)
            call_line = (
                f"promo.approve_variant_merge(actor=actor, proposal_id={m_p.proposal_id!r}, approval=msg, "
                f"signer_id={c_refs.signer.signer_id!r}, channel=ApprovalChannel.SSH_KEY, "
                "signature=sig, now=clock.now())"
            )
            msg_d = c_msg.to_dict()
        else:
            c_store, c_refs, _a, _b = _setup_default_group_with_evidence(5, 5)
            c_ev = c_store.evaluate_default_switch(c_refs.owner_id, "grp-def", "var-b")
            assert c_ev.proposal is not None
            d_p = c_ev.proposal
            c_sig, c_msg = _signed_default_switch(c_store, c_refs, d_p)
            prop_pl: dict[str, Any] = {
                "proposal_id": d_p.proposal_id, "owner_id": d_p.owner_id, "group_id": d_p.group_id,
                "current_default_variant": d_p.current_default_variant,
                "current_default_ref": None if d_p.current_default_ref is None else d_p.current_default_ref.to_dict(),
                "candidate_variant": d_p.candidate_variant, "candidate_ref": d_p.candidate_ref.to_dict(),
                "candidate_closure_digests": [x.to_dict() for x in d_p.candidate_closure_digests],
                "valid_read_ack_count": d_p.valid_read_ack_count, "distinct_repos": d_p.distinct_repos,
                "distinct_tasks": d_p.distinct_tasks,
                "candidate_succeeded_count": d_p.candidate_succeeded_count,
                "candidate_total_count": d_p.candidate_total_count,
                "default_succeeded_count": d_p.default_succeeded_count,
                "default_total_count": d_p.default_total_count,
                "threshold_config": d_p.threshold_config.to_dict(),
            }
            call_line = (
                f"promo.apply_default_switch(actor=actor, "
                f"proposal=default_proposal_from_payload({c_refs.owner_id!r}, {prop_pl!r}), "
                f"approval=msg, signer_id={c_refs.signer.signer_id!r}, channel=ApprovalChannel.SSH_KEY, "
                f"signature=sig, now=clock.now())"
            )
            msg_d = c_msg.to_dict()
        root_dir = c_store.root_dir
        sid = c_store.store_id
        now_iso = c_store.now.isoformat()
        c_store.rt.policy.close()
        c_store.rt.store.close()
        c_store.rt.lease.release()
        py_src = "\n".join([
            "import base64, datetime as dt",
            "from pathlib import Path",
            "from superbrain.adapters.os import os_adapters",
            "from superbrain.application._skill_promotion_operator import default_proposal_from_payload",
            "from superbrain.application.skill_promotion import SkillPromotionService",
            "from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage",
            "from superbrain.core.kernel import Principal",
            "from superbrain.storage.skills import SkillStore",
            "from tests.support._sp4_runtime_proxies import EdSshVerifier",
            "from tests.support.clock import FakeClock",
            "from tests.support.inc2_fixture import reopen_kernel_job_runtime",
            f"clock = FakeClock(dt.datetime.fromisoformat({now_iso!r}))",
            f"rt = reopen_kernel_job_runtime(Path({str(root_dir)!r}), {sid!r}, os_adapters(clock=clock))",
            "sk = SkillStore(rt.store, rt.policy)",
            "promo = SkillPromotionService(store=rt.store, skills=sk, policy=rt.policy, "
            "clock=clock, ssh_verifier=EdSshVerifier())",
            f"msg = ApprovalMessage.from_dict({msg_d!r})",
            f"sig = base64.b64decode({base64.b64encode(c_sig).decode('ascii')!r})",
            f"actor = Principal({c_refs.operator_cli.principal_id!r}, {c_refs.owner_id!r}, "
            f"{c_refs.operator_cli.harness_id!r}, {c_refs.operator_cli.machine_id!r})",
            "try:",
            f"    {call_line}",
            "finally:",
            "    rt.close()",
        ])
        env_cp = dict(os.environ)
        env_cp["SUPERBRAIN_CRASHPOINT"] = cp_name
        proc = subprocess.run([sys.executable, "-c", py_src], env=env_cp, capture_output=True, text=True, check=False)
        assert proc.returncode == 86 and f"CRASHPOINT_HIT {cp_name}" in proc.stderr, proc.stderr
        rt2 = reopen_kernel_job_runtime(root_dir, sid, os_adapters(clock=c_store.clock))
        try:
            sk2 = SkillStore(rt2.store, rt2.policy)
            p2 = SkillPromotionService(store=rt2.store, skills=sk2, policy=rt2.policy, clock=c_store.clock)
            assert len(rt2.policy.list_open_skill_promotion_grants()) == 1
            rec = p2.reconcile_pending_promotions()
            assert len(rec) == 1 and rec[0].status == exp_status
            assert p2.reconcile_pending_promotions() == ()
            if cp_kind == "merge":
                m_row = sk2.read_variant_merge("cp-m")
                assert m_row is not None and m_row.status == (
                    "approved" if exp_status == "committed" else "pending_review"
                )
            else:
                expected_def = "var-b" if exp_status == "committed" else "var-a"
                assert sk2.read_owner_default_variant(c_refs.owner_id, "grp-def") == expected_def
        finally:
            rt2.close()
            import shutil

            shutil.rmtree(root_dir, ignore_errors=True)


def test_sp4_4_r1_f2_dormant_dr_lock_and_epoch_mismatch() -> None:
    """R1 F2: BOTH sweep_dormant_variants and restore_dormant_variant fail closed under DR lock or epoch mismatch."""
    # Epoch mismatch rejects sweep without mutating state
    from typing import Any, cast

    class _EpochDiffPolicy:
        def __init__(self, inner: Any, epoch: int) -> None:
            self._inner = inner
            self._epoch = epoch

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def live_restore_epoch(self) -> int:
            return self._epoch

    store, refs, _va, _vb = _setup_default_group_with_evidence(5, 5)
    try:
        t_idle = store.now + timedelta(days=95)
        rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
        # DR lock rejects sweep without mutating any dormant state/heads
        before_sweep_lock = store.capture_state(repo_principals=rp)
        store.policy_locked = True
        with pytest.raises(BrainError, match="policy_locked") as e_sw_lock:
            store.sweep_dormant_variants(refs.owner_id, now=t_idle, config=DormantThresholdConfig())
        assert e_sw_lock.value.code is ErrorCode.POLICY_UNAVAILABLE
        store.policy_locked = False
        assert_promotion_state_unchanged(before_sweep_lock, store.capture_state(repo_principals=rp))

        # Epoch mismatch rejects sweep without mutating state
        svc_mismatch = SkillPromotionService(
            store=store.rt.store,
            skills=store.skill_store,
            policy=cast(Any, _EpochDiffPolicy(store.rt.policy, store.skill_store.current_restore_epoch() + 1)),
            clock=store.clock,
            restrictions=store._restrictions,
        )
        with pytest.raises(BrainError, match="stale_restore_epoch") as e_sw_ep:
            svc_mismatch.sweep_dormant_variants(
                owner_id=refs.owner_id, now=t_idle, config=DormantThresholdConfig()
            )
        assert e_sw_ep.value.code is ErrorCode.REVISION_CONFLICT

        # Sweep succeeds cleanly, then verify BOTH DR lock and epoch mismatch reject restore_dormant_variant
        swept = store.sweep_dormant_variants(refs.owner_id, now=t_idle, config=DormantThresholdConfig())
        assert swept
        store.policy_locked = True
        with pytest.raises(BrainError, match="policy_locked") as e_rs_lock:
            store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-def", "var-b", now=t_idle)
        assert e_rs_lock.value.code is ErrorCode.POLICY_UNAVAILABLE
        store.policy_locked = False

        with pytest.raises(BrainError, match="stale_restore_epoch") as e_rs_ep:
            svc_mismatch.restore_dormant_variant(
                actor=refs.operator_cli, owner_id=refs.owner_id, group_id="grp-def", variant_key="var-b", now=t_idle
            )
        assert e_rs_ep.value.code is ErrorCode.REVISION_CONFLICT

        # Positive control once unlocked and epoch aligned
        restored = store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-def", "var-b", now=t_idle)
        assert restored.ref.skill_id == _vb.ref.skill_id
    finally:
        store.close()


def test_sp4_4_r1_f3_merged_lineage_nested_revocation_and_minors() -> None:
    """R1 F3 + Minors: nested merge lineage, source revocation/quarantine blocking & strict payload bool rejection."""
    from superbrain.application._skill_promotion_operator import (
        default_proposal_from_payload,
        is_pinned_dormant_eligible,
        manifest_from_payload,
    )
    from tests.support._sp4_runtime_proxies import SkillPinRecord

    store, refs = build_repo_xy_batch_dataset()
    try:
        # Seed PROJECT ancestor pa_base (stays PROJECT in repo X) -> pa (patched from pa_base, promoted to OWNER)
        # Seed pb (with evidence ev-nest-b in repo Y), pc (repo X), and p_ok (clean twin)
        r_pa_base = (SkillResource("SKILL.md", b"# Nested A Base\nBase A.\n"),)
        pa_base = SkillVersionRecord(
            ref=SkillRef("sk-n-pabase", 1, 1, compute_skill_version_digest("sk-n-pabase", r_pa_base)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-nested", variant_id="var-a",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_pa_base, lineage=frozenset(),
        )
        store.add_skill(pa_base, set_project_head=True, set_owner_head=False)
        r_pa = (SkillResource("SKILL.md", b"# Nested A\nStep A clean.\n"),)
        r_pb = (SkillResource("SKILL.md", b"# Nested B\nStep B clean.\n"),)
        r_pc = (SkillResource("SKILL.md", b"# Nested C\nStep C clean.\n"),)
        r_pa_clean = (SkillResource("SKILL.md", b"# Nested Clean\nClean twin.\n"),)
        pa = SkillVersionRecord(
            ref=SkillRef("sk-n-pa", 1, 2, compute_skill_version_digest("sk-n-pa", r_pa)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-nested", variant_id="var-a",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_pa,
            lineage=frozenset({("skill", pa_base.ref.skill_id), ("evidence", refs.ev_beta_1.evidence_id)}),
            parent_refs=(pa_base.ref,), evidence_ids=(refs.ev_beta_1.evidence_id,),
        )
        pb = SkillVersionRecord(
            ref=SkillRef("sk-n-pb", 1, 1, compute_skill_version_digest("sk-n-pb", r_pb)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_y, group_id="grp-nested", variant_id="var-b",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_pb, lineage=frozenset(),
        )
        pc = SkillVersionRecord(
            ref=SkillRef("sk-n-pc", 1, 1, compute_skill_version_digest("sk-n-pc", r_pc)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-nested", variant_id="var-c",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_pc, lineage=frozenset(),
        )
        p_ok = SkillVersionRecord(
            ref=SkillRef("sk-n-ok", 1, 1, compute_skill_version_digest("sk-n-ok", r_pa_clean)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-clean", variant_id="var-ok",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_pa_clean, lineage=frozenset(),
        )
        for v in (pa, pb, pc, p_ok):
            store.add_skill(v, set_project_head=True, set_owner_head=False)
        for item in (pa, pc, p_ok, pb):
            m_b, s_b, msg_b = _signed_batch(store, refs, (item,), source_repo_id=item.source_repo_id)
            store.commit_batch_promotion(refs.operator_cli, m_b, msg_b, refs.signer.signer_id, s_b, now=store.now)

        # Fetch OWNER heads created by batch promotion
        heads_n = {
            h.variant_key: h for h in store.skill_store.list_scope_head_rows(
                owner_id=refs.owner_id, scope=SkillScope.OWNER, repo_key=""
            ) if h.family_id == "grp-nested"
        }
        oa_ref, ob_ref, oc_ref = heads_n["var-a"].ref, heads_n["var-b"].ref, heads_n["var-c"].ref

        # Level 1 merge M1 = merge(oa, ob), then Level 2 nested merge M2 = merge(M1, oc)
        p1 = store.propose_variant_merge(
            refs.operator_cli, proposal_id="m-nest-1", owner_id=refs.owner_id, group_id="grp-nested",
            variant_a_ref=oa_ref, variant_b_ref=ob_ref, new_skill_id="sk-m1", new_variant_id="var-m1",
            merged_resources=(SkillResource("SKILL.md", b"# Merged M1\nClean M1.\n"),),
        )
        s1, msg1 = _signed_merge(store, refs, p1)
        m1_rev = store.approve_variant_merge(
            refs.operator_cli, p1.proposal_id, msg1, refs.signer.signer_id, s1, now=store.now
        )
        p2 = store.propose_variant_merge(
            refs.operator_cli, proposal_id="m-nest-2", owner_id=refs.owner_id, group_id="grp-nested",
            variant_a_ref=m1_rev.ref, variant_b_ref=oc_ref, new_skill_id="sk-m2", new_variant_id="var-m2",
            merged_resources=(SkillResource("SKILL.md", b"# Nested M2\nClean nested M2.\n"),),
        )
        assert {("skill", pa_base.ref.skill_id), ("evidence", refs.ev_beta_1.evidence_id)} <= p2.merged_lineage
        s2, msg2 = _signed_merge(store, refs, p2)
        m2_rev = store.approve_variant_merge(
            refs.operator_cli, p2.proposal_id, msg2, refs.signer.signer_id, s2, now=store.now
        )

        # Feed 5 verified ReadAcks across X/Y for M2 so default switch is genuinely eligible before attack
        store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-nested", m2_rev.ref))
        store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-nested", m2_rev.ref))
        m2_ver = store.skills[m2_rev.ref]
        for idx, (princ, rid) in enumerate(
            ((refs.principal_x, refs.repo_x), (refs.principal_y, refs.repo_y)) * 3
        ):
            if idx == 5:
                break
            _record_delivery_usage(
                store, princ, rid, m2_ver, event_id=f"ev-nest-{idx}", task_id=f"tn-{idx}",
                observed_at=store.now, has_read_ack=True, task_succeeded=True,
                served_receipt_id=f"sr-n-{idx}", read_ack_id=f"ack-n-{idx}",
            )
        ev_clean = store.evaluate_default_switch(refs.owner_id, "grp-nested", "var-m2")
        assert ev_clean.eligible and ev_clean.proposal is not None

        # Dormant sweep marks M2 dormant while pinned to repo_x -> pin-eligible while clean!
        t_dorm = store.now + timedelta(days=95)
        store.sweep_dormant_variants(refs.owner_id, now=t_dorm, config=DormantThresholdConfig())
        m2_row = store.skill_store.read_revision_by_ref(m2_rev.ref)
        assert m2_row is not None and is_pinned_dormant_eligible(
            store.skill_store, store.rt.policy, rev=m2_row, owner_id=refs.owner_id, repo_id=refs.repo_x,
            harness_id="claude-code",
        )

        # Positive control before quarantine/revocation: M2 restores cleanly and passes default evaluation
        store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-nested", "var-m2", now=t_dorm)
        assert store.evaluate_default_switch(refs.owner_id, "grp-nested", "var-m2").eligible

        # Sweep again so pinned dormant eligibility holds cleanly, then attack PROJECT ancestor pa_base
        store.sweep_dormant_variants(refs.owner_id, now=t_dorm + timedelta(days=95), config=DormantThresholdConfig())
        store.quarantine_digest(pa_base.ref.digest)
        with pytest.raises(BrainError) as e_rest_proj:
            store.restore_dormant_variant(
                refs.operator_cli, refs.owner_id, "grp-nested", "var-m2", now=t_dorm + timedelta(days=95)
            )
        assert e_rest_proj.value.code is ErrorCode.QUARANTINED
        assert not is_pinned_dormant_eligible(
            store.skill_store, store.rt.policy, rev=m2_row, owner_id=refs.owner_id, repo_id=refs.repo_x,
            harness_id="claude-code",
        )
        ev_q = store.evaluate_default_switch(refs.owner_id, "grp-nested", "var-m2")
        assert not ev_q.eligible

        # Post-merge attack B on fresh nested chain: revoke OWNER source ob2 inside M1b -> M2b!
        r_qb = (SkillResource("SKILL.md", b"# Nested B2\nStep B2 clean.\n"),)
        r_qc = (SkillResource("SKILL.md", b"# Nested C2\nStep C2 clean.\n"),)
        r_qa2 = (SkillResource("SKILL.md", b"# Nested A2\nStep A2 clean.\n"),)
        qa2 = SkillVersionRecord(
            ref=SkillRef("sk-n-qa2", 1, 1, compute_skill_version_digest("sk-n-qa2", r_qa2)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-nest2", variant_id="var-a2",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_qa2, lineage=frozenset(),
        )
        qb2 = SkillVersionRecord(
            ref=SkillRef("sk-n-qb2", 1, 1, compute_skill_version_digest("sk-n-qb2", r_qb)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_y, group_id="grp-nest2", variant_id="var-b2",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_qb, lineage=frozenset(),
        )
        qc2 = SkillVersionRecord(
            ref=SkillRef("sk-n-qc2", 1, 1, compute_skill_version_digest("sk-n-qc2", r_qc)),
            owner_id=refs.owner_id, source_repo_id=refs.repo_x, group_id="grp-nest2", variant_id="var-c2",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=r_qc, lineage=frozenset(),
        )
        for v2 in (qa2, qb2, qc2):
            store.add_skill(v2, set_project_head=True, set_owner_head=False)
            mb2, sb2, msgb2 = _signed_batch(store, refs, (v2,), now=t_dorm, source_repo_id=v2.source_repo_id)
            store.commit_batch_promotion(refs.operator_cli, mb2, msgb2, refs.signer.signer_id, sb2, now=t_dorm)
        h2 = {
            h.variant_key: h for h in store.skill_store.list_scope_head_rows(
                owner_id=refs.owner_id, scope=SkillScope.OWNER, repo_key=""
            ) if h.family_id == "grp-nest2"
        }
        p2a = store.propose_variant_merge(
            refs.operator_cli, proposal_id="m-n2-1", owner_id=refs.owner_id, group_id="grp-nest2",
            variant_a_ref=h2["var-a2"].ref, variant_b_ref=h2["var-b2"].ref, new_skill_id="sk-m1b",
            new_variant_id="var-m1b", merged_resources=(SkillResource("SKILL.md", b"# M1B\nClean M1B.\n"),),
        )
        s2a, msg2a = _signed_merge(store, refs, p2a, now=t_dorm)
        m1b = store.approve_variant_merge(
            refs.operator_cli, p2a.proposal_id, msg2a, refs.signer.signer_id, s2a, now=t_dorm
        )
        p2b = store.propose_variant_merge(
            refs.operator_cli, proposal_id="m-n2-2", owner_id=refs.owner_id, group_id="grp-nest2",
            variant_a_ref=m1b.ref, variant_b_ref=h2["var-c2"].ref, new_skill_id="sk-m2b",
            new_variant_id="var-m2b", merged_resources=(SkillResource("SKILL.md", b"# M2B\nClean M2B.\n"),),
        )
        s2b, msg2b = _signed_merge(store, refs, p2b, now=t_dorm)
        m2b = store.approve_variant_merge(
            refs.operator_cli, p2b.proposal_id, msg2b, refs.signer.signer_id, s2b, now=t_dorm
        )
        store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-nest2", m2b.ref))
        store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-nest2", m2b.ref))
        m2b_ver = store.skills[m2b.ref]
        for idx, (princ, rid) in enumerate(((refs.principal_x, refs.repo_x), (refs.principal_y, refs.repo_y)) * 3):
            if idx == 5:
                break
            _record_delivery_usage(
                store, princ, rid, m2b_ver, event_id=f"ev-n2-{idx}", task_id=f"tn2-{idx}", observed_at=t_dorm,
                has_read_ack=True, task_succeeded=True, served_receipt_id=f"sr-n2-{idx}", read_ack_id=f"ack-n2-{idx}",
            )
        ev_b_ok = store.evaluate_default_switch(refs.owner_id, "grp-nest2", "var-m2b")
        assert ev_b_ok.eligible and ev_b_ok.proposal is not None

        store.revoke_skill(h2["var-b2"].ref)
        ev_rev = store.evaluate_default_switch(refs.owner_id, "grp-nest2", "var-m2b")
        assert not ev_rev.eligible and ev_rev.reason == "candidate_quarantined_or_restricted"
        d_sig, d_msg = _signed_default_switch(store, refs, ev_b_ok.proposal, now=t_dorm)
        with pytest.raises(BrainError) as e_app_rev:
            store.apply_default_switch(
                refs.operator_cli, ev_b_ok.proposal, d_msg, refs.signer.signer_id, d_sig, now=t_dorm
            )
        assert e_app_rev.value.code is ErrorCode.QUARANTINED
        t_dorm2 = t_dorm + timedelta(days=95)
        store.sweep_dormant_variants(refs.owner_id, now=t_dorm2, config=DormantThresholdConfig())
        m2b_row = store.skill_store.read_revision_by_ref(m2b.ref)
        assert m2b_row is not None and not is_pinned_dormant_eligible(
            store.skill_store, store.rt.policy, rev=m2b_row, owner_id=refs.owner_id, repo_id=refs.repo_x,
            harness_id="claude-code",
        )
        with pytest.raises(BrainError) as e_rs_rev:
            store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-nest2", "var-m2b", now=t_dorm2)
        assert e_rs_rev.value.code is ErrorCode.QUARANTINED

        # Positive twin: clean promoted group succeeds apply_default_switch without any interference
        ok_head = store.skill_store.list_scope_head_rows(
            owner_id=refs.owner_id, scope=SkillScope.OWNER, repo_key=""
        )
        ok_var = next(h for h in ok_head if h.family_id == "grp-clean")
        assert not store.skill_store.has_blocked_skill_ancestors(ok_var.ref)

        # Minor #1 & #2 checks: bool rejection in manifest_from_payload / default_proposal_from_payload
        with pytest.raises(BrainError) as e_bool_m:
            manifest_from_payload(
                store.store_id, refs.owner_id,
                {"schema_version": True, "source_repo_id": refs.repo_x, "items": [
                    {"skill_ref": ok_var.ref.to_dict(), "group_id": "g", "variant_id": "v",
                     "closure_resource_digests": []}
                ]},
            )
        assert e_bool_m.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_bool_d:
            default_proposal_from_payload(
                refs.owner_id,
                {"proposal_id": "p", "group_id": "g", "candidate_variant": "v", "candidate_ref": ok_var.ref.to_dict(),
                 "candidate_closure_digests": [], "valid_read_ack_count": True, "distinct_repos": 2,
                 "distinct_tasks": 3, "candidate_succeeded_count": 5, "candidate_total_count": 5,
                 "default_succeeded_count": 0, "default_total_count": 0},
            )
        assert e_bool_d.value.code is ErrorCode.INVALID_INPUT

        # Minor #2: dormant explicit read must NOT inflate ignored_explicit_read_count
        store.skill_store.record_standalone_usage_event(
            delivery_id=None, principal_id=refs.principal_x.principal_id, owner_id=refs.owner_id,
            repo_id=refs.repo_x, harness_id="claude-code", task_id="tx-exp", ref=ok_var.ref,
            level="declared_applied", local_file_excluded=False,
            detail={"channel": "mcp_explicit", "dormant_at_record": True}, now=store.now,
        )
        assert store.skill_store.read_raw_promotion_telemetry(refs.owner_id, ok_var.ref)[2][2] == 0
    finally:
        store.close()


def test_sp4_4_stage2_codex_r1_fixes() -> None:
    """Close all 8 Important + 1 Minor findings from Stage-2 Codex review (#424)."""
    import base64
    import json
    from typing import cast

    from superbrain.application._skill_promotion_batch import commit_batch_promotion_op
    from superbrain.application._skill_promotion_defaults import apply_default_switch_op
    from superbrain.application._skill_promotion_dormant import sweep_dormant_variants_op
    from superbrain.application._skill_promotion_eval import has_restricted_skill_lineage
    from superbrain.application._skill_promotion_operator import (
        default_proposal_from_payload,
        manifest_from_payload,
    )
    from superbrain.application._skill_promotion_variants import (
        approve_variant_merge_op,
        utc_iso,
    )
    from superbrain.application.approvals import OperatorService
    from superbrain.application.privacy import PrivacyFilter
    from superbrain.core._kernel_base import ResourceDigest
    from superbrain.domain.skills.promotion import (
        PromotionSkillResource,
        compute_skill_closure_digests,
    )
    from superbrain.ports.kernel import KernelTx
    from superbrain.ports.skills import SkillDefaultProposalRecord, SkillVariantMergeRecord
    from superbrain.storage.policy_store import PolicyStore
    from tests.support._sp4_runtime_proxies import EdSshVerifier

    class _FailCommitClosePolicy:
        def __init__(self, inner: PolicyStore) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def end_skill_promotion_grant(self, grant_id: str, *, status: str, ended_at: str | None = None) -> Any:
            if status == "committed":
                raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "simulated post-commit grant close failure")
            return self._inner.end_skill_promotion_grant(grant_id, status=status, ended_at=ended_at)

    # Finding #1: Reconcile commits open durable grants even after post-commit signer revocation, DR lock,
    # trust_generation bump, and subsequent dormant transition (batch, merge, default).
    b_store, b_refs = build_repo_xy_batch_dataset()
    try:
        man, b_sig, b_msg = _signed_batch(b_store, b_refs, (b_refs.alpha_v2,))
        svc_b = SkillPromotionService(
            store=b_store.rt.store,
            skills=b_store.skill_store,
            policy=cast(Any, _FailCommitClosePolicy(b_store.rt.policy)),
            clock=b_store.clock,
            ssh_verifier=EdSshVerifier(),
            restrictions=b_store._restrictions,
        )
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            svc_b.commit_batch_promotion(
                actor=b_refs.operator_cli, manifest=man, approval=b_msg,
                signer_id=b_refs.signer.signer_id, signature=b_sig,
            )
        t_dorm = b_store.now + timedelta(days=95)
        b_store.sweep_dormant_variants(b_refs.owner_id, now=t_dorm, config=DormantThresholdConfig())
        b_store.signers[b_refs.signer.signer_id] = replace(b_refs.signer, revoked=True)
        b_store.rt.policy._write_generation(b_store.rt.policy.trust_generation() + 1)
        b_store.policy_locked = True
        rec_b = b_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_b) == 1 and rec_b[0].status == "committed"
    finally:
        b_store.close()

    m_store, m_refs, m_va, m_vb = _setup_deploy_merge_fixture()
    try:
        m_prop = m_store.propose_variant_merge(
            m_refs.operator_cli, proposal_id="m-f1-s2", owner_id=m_refs.owner_id, group_id="grp-deploy",
            variant_a_ref=m_va.ref, variant_b_ref=m_vb.ref, new_skill_id="skill-m-f1s2", new_variant_id="var-f1s2",
            merged_resources=(SkillResource("SKILL.md", b"# Deploy F1\nClean merge rule.\n"),),
        )
        m_sig, m_msg = _signed_merge(m_store, m_refs, m_prop)
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            approve_variant_merge_op(
                m_store.rt.store, m_store.skill_store, cast(Any, _FailCommitClosePolicy(m_store.rt.policy)),
                actor=m_refs.operator_cli, proposal_id=m_prop.proposal_id, approval=m_msg,
                signer_id=m_refs.signer.signer_id, signature=m_sig, ssh_verifier=EdSshVerifier(),
                now=m_store.now, privacy=PrivacyFilter(), restrictions=m_store._restrictions,
            )
        t_dorm_m = m_store.now + timedelta(days=95)
        m_store.sweep_dormant_variants(m_refs.owner_id, now=t_dorm_m, config=DormantThresholdConfig())
        m_store.signers[m_refs.signer.signer_id] = replace(m_refs.signer, revoked=True)
        m_store.policy_locked = True
        rec_m = m_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_m) == 1 and rec_m[0].status == "committed"
    finally:
        m_store.close()

    # Finding #2 & #3 & #1 (__default_switch__): A -> B -> A -> B default switches preserve unique proposal_ids,
    # tx_upsert_default_proposal refuses conflicting overwrite, apply_default_switch verifies candidate_closure_digests,
    # and __default_switch__ reconciles to committed after post-commit signer revoke + DR lock.
    d_store, d_refs, d_va, d_vb = _setup_default_group_with_evidence(5, 5)
    try:
        ev1 = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
        assert ev1.eligible and ev1.proposal is not None
        bad_prop = replace(
            ev1.proposal,
            candidate_closure_digests=(ResourceDigest(name="SKILL.md", digest=digest_bytes(b"tampered")),),
        )
        bad_sig, bad_msg = _signed_default_switch(d_store, d_refs, bad_prop)
        with pytest.raises(BrainError, match="resource_closure_changed") as e_clos:
            d_store.apply_default_switch(
                d_refs.operator_cli, bad_prop, bad_msg, d_refs.signer.signer_id, bad_sig, now=d_store.now
            )
        assert e_clos.value.code is ErrorCode.REVISION_CONFLICT

        sig1, msg1 = _signed_default_switch(d_store, d_refs, ev1.proposal)
        # Finding #8 check on apply_default_switch too when ssh_verifier=None
        svc_d_nossh = SkillPromotionService(
            store=d_store.rt.store, skills=d_store.skill_store, policy=d_store.rt.policy,
            clock=d_store.clock, ssh_verifier=None, restrictions=d_store._restrictions,
        )
        with pytest.raises(BrainError, match="ssh verifier required"):
            svc_d_nossh.apply_default_switch(
                actor=d_refs.operator_cli, proposal=ev1.proposal, approval=msg1,
                signer_id=d_refs.signer.signer_id, signature=None, now=d_store.now,
            )
        assert (
            d_store.apply_default_switch(
                d_refs.operator_cli, ev1.proposal, msg1, d_refs.signer.signer_id, sig1, now=d_store.now
            )
            == "var-b"
        )
        row1_before = d_store.skill_store.read_default_proposal(ev1.proposal.proposal_id)
        assert row1_before is not None and row1_before.approval_id is not None
        for rid in (d_refs.repo_x, d_refs.repo_y):
            d_store.set_pin(SkillPinRecord(d_refs.owner_id, rid, "grp-def", d_va.ref))
        for idx, (princ, rid) in enumerate(
            ((d_refs.principal_x, d_refs.repo_x), (d_refs.principal_y, d_refs.repo_y)) * 3
        ):
            if idx == 5:
                break
            _record_delivery_usage(
                d_store, princ, rid, d_va, event_id=f"ev-f2-a-{idx}", task_id=f"tf2a-{idx}", observed_at=d_store.now,
                has_read_ack=True, task_succeeded=True, served_receipt_id=f"sr-f2a-{idx}", read_ack_id=f"ack-f2a-{idx}",
            )
        ev2 = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-a")
        assert ev2.eligible and ev2.proposal is not None and ev2.proposal.proposal_id != ev1.proposal.proposal_id
        sig2, msg2 = _signed_default_switch(d_store, d_refs, ev2.proposal)
        assert (
            d_store.apply_default_switch(
                d_refs.operator_cli, ev2.proposal, msg2, d_refs.signer.signer_id, sig2, now=d_store.now
            )
            == "var-a"
        )
        assert d_store.skill_store.read_owner_default_variant(d_refs.owner_id, "grp-def") == "var-a"

        ev3 = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
        assert ev3.eligible and ev3.proposal is not None and ev3.proposal.proposal_id != ev1.proposal.proposal_id
        sig3, msg3 = _signed_default_switch(d_store, d_refs, ev3.proposal)
        with pytest.raises(BrainError, match="simulated post-commit grant close failure"):
            apply_default_switch_op(
                d_store.rt.store, d_store.skill_store, cast(Any, _FailCommitClosePolicy(d_store.rt.policy)),
                actor=d_refs.operator_cli, proposal=ev3.proposal, approval=msg3, signer_id=d_refs.signer.signer_id,
                signature=sig3, ssh_verifier=EdSshVerifier(), now=d_store.now, privacy=PrivacyFilter(),
                restrictions=d_store._restrictions,
            )
        d_store.signers[d_refs.signer.signer_id] = replace(d_refs.signer, revoked=True)
        d_store.policy_locked = True
        rec_d = d_store.promotion_service.reconcile_pending_promotions()
        assert len(rec_d) == 1 and rec_d[0].status == "committed"
        d_store.policy_locked = False
        assert d_store.skill_store.read_owner_default_variant(d_refs.owner_id, "grp-def") == "var-b"

        row1_after = d_store.skill_store.read_default_proposal(ev1.proposal.proposal_id)
        assert row1_after is not None and row1_after.approval_id == row1_before.approval_id

        conflict_rec = SkillDefaultProposalRecord(
            ev1.proposal.proposal_id, d_refs.owner_id, "grp-def", "var-b", d_vb.ref, "var-a", d_va.ref,
            "[]", 5, 2, 2, 5, 5, 5, 5, digest_bytes(b"conflict"), "approved", "apr-conflict",
            utc_iso(d_store.now), utc_iso(d_store.now),
        )
        with pytest.raises(BrainError, match="default_proposal_conflict") as e_conf:
            with d_store.rt.store.transaction() as txn:
                d_store.skill_store.tx_upsert_default_proposal(txn, conflict_rec)
        assert e_conf.value.code is ErrorCode.REVISION_CONFLICT
    finally:
        d_store.close()

    # Finding #4, #5, #6, #7, #8 & Minor
    s_store, s_refs = build_repo_xy_batch_dataset()
    try:
        ev_id = s_refs.ev_alpha_1.evidence_id
        assert s_store.promotion_service.read_private_evidence(
            principal=s_refs.principal_x, repo_id=s_refs.repo_x, evidence_id=ev_id
        )[-1] == s_refs.ev_alpha_1.content
        with pytest.raises(BrainError, match="grant") as e_acl:
            s_store.promotion_service.read_private_evidence(
                principal=s_refs.principal_y, repo_id=s_refs.repo_x, evidence_id=ev_id
            )
        assert e_acl.value.code is ErrorCode.UNAUTHENTICATED

        # Finding #5: restrictions=None STILL blocks quarantined Evidence across queue/eval/merge/dormant
        svc_no_restr = SkillPromotionService(
            store=s_store.rt.store, skills=s_store.skill_store, policy=s_store.rt.policy,
            clock=s_store.clock, ssh_verifier=EdSshVerifier(), restrictions=None,
        )
        s_res_ev = (
            SkillResource("SKILL.md", b"# Ev Skill\n\n## When to Use\nW\n\n## Procedure\nP\n\n## Verification\nV\n"),
        )
        sk_with_ev = SkillVersionRecord(
            ref=SkillRef("skill-with-ev-f5", 1, 1, compute_skill_version_digest("skill-with-ev-f5", s_res_ev)),
            owner_id=s_refs.owner_id, source_repo_id=s_refs.repo_x, group_id="grp-f5", variant_id="var-ev",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=s_res_ev,
            lineage=frozenset({("evidence", ev_id)}), evidence_ids=(ev_id,),
        )
        s_store.add_skill(sk_with_ev, set_project_head=True, set_owner_head=False)
        assert sk_with_ev.ref in svc_no_restr.promotion_queue(s_refs.owner_id, s_refs.repo_x)
        s_store.quarantined_digests.add(s_refs.ev_alpha_1.digest)
        assert has_restricted_skill_lineage(
            s_store.skill_store, sk_with_ev.ref, policy=s_store.rt.policy, restrictions=None
        )
        assert s_store.skill_store.has_blocked_skill_ancestors(sk_with_ev.ref)
        assert sk_with_ev.ref not in svc_no_restr.promotion_queue(s_refs.owner_id, s_refs.repo_x)

        # Positive twin & Finding #6: merge targeting reserved "default" variant rejected at propose AND approve
        g1_res = (SkillResource("SKILL.md", b"# Gamma One\nClean.\n"),)
        g2_res = (SkillResource("SKILL.md", b"# Gamma Two\nClean.\n"),)
        g1 = SkillVersionRecord(
            ref=SkillRef("skill-g1-f6", 1, 1, compute_skill_version_digest("skill-g1-f6", g1_res)),
            owner_id=s_refs.owner_id, source_repo_id=s_refs.repo_x, group_id="grp-f6", variant_id="var-g1",
            scope=SkillScope.OWNER, status=SkillStatus.ACTIVE, resources=g1_res, lineage=frozenset(),
        )
        g2 = SkillVersionRecord(
            ref=SkillRef("skill-g2-f6", 1, 1, compute_skill_version_digest("skill-g2-f6", g2_res)),
            owner_id=s_refs.owner_id, source_repo_id=s_refs.repo_x, group_id="grp-f6", variant_id="var-g2",
            scope=SkillScope.OWNER, status=SkillStatus.ACTIVE, resources=g2_res, lineage=frozenset(),
        )
        s_store.add_skill(g1, set_project_head=False, set_owner_head=True)
        s_store.add_skill(g2, set_project_head=False, set_owner_head=True)
        with pytest.raises(BrainError, match="reserved_default") as e_mdef:
            s_store.propose_variant_merge(
                s_refs.operator_cli, proposal_id="m-f6-def", owner_id=s_refs.owner_id, group_id="grp-f6",
                variant_a_ref=g1.ref, variant_b_ref=g2.ref, new_skill_id="skill-m-f6def", new_variant_id="default",
                merged_resources=(SkillResource("SKILL.md", b"# Merged Default\nClean.\n"),),
            )
        assert e_mdef.value.code is ErrorCode.INVALID_INPUT
        m_bad_res = (PromotionSkillResource("SKILL.md", b"# Legacy Default\nClean.\n"),)
        m_bad_clo = json.dumps([d.to_dict() for d in compute_skill_closure_digests(m_bad_res)])
        legacy_def_rec = SkillVariantMergeRecord(
            "m-f6-legacy", s_refs.owner_id, "grp-f6", g1.ref, g2.ref, "skill-m-f6leg", "default",
            compute_skill_version_digest("skill-m-f6leg", (SkillResource("SKILL.md", b"# Legacy Default\nClean.\n"),)),
            m_bad_clo, "", "", "[]",
            json.dumps([{"name": "SKILL.md", "content": "# Legacy Default\nClean.\n", "executable": False}]),
            digest_bytes(b"leg"), "pending_review", None, utc_iso(s_store.now), utc_iso(s_store.now),
        )
        with s_store.rt.store.transaction() as txn:
            s_store.skill_store.tx_insert_variant_merge(txn, legacy_def_rec)
        m_bad_prop = VariantMergeProposal(
            "m-f6-legacy", s_refs.owner_id, "grp-f6", g1.ref, g2.ref, "skill-m-f6leg", "default",
            m_bad_res, legacy_def_rec.merged_ref_digest, compute_skill_closure_digests(m_bad_res),
            "", "", frozenset(),
        )
        with pytest.raises(BrainError, match="reserved_default") as e_mdef_app:
            approve_variant_merge_op(
                s_store.rt.store, s_store.skill_store, s_store.rt.policy,
                actor=s_refs.operator_cli, proposal_id="m-f6-legacy",
                approval=build_variant_merge_approval_message(
                    s_store.store_id, m_bad_prop, trust_generation=s_store.trust_generation,
                    nonce="n-leg", expires_at=s_store.now + timedelta(minutes=5),
                ),
                signer_id=s_refs.signer.signer_id, ssh_verifier=EdSshVerifier(), now=s_store.now,
                privacy=PrivacyFilter(),
            )
        assert e_mdef_app.value.code is ErrorCode.INVALID_INPUT

        # Finding #7: mandatory policy on sweep_dormant_variants_op + get_artifact read time refreshes idle window
        with pytest.raises(TypeError):
            cast(Any, sweep_dormant_variants_op)(
                s_store.rt.store, s_store.skill_store, owner_id=s_refs.owner_id, now=s_store.now
            )
        t0 = s_store.now
        dlv_f7 = s_store.create_delivery(s_refs.principal_y, s_refs.repo_y, "t-f7-dlv", (g1.ref,))
        t_read = t0 + timedelta(days=60)
        with s_store.rt.store.transaction() as txn:
            s_store.skill_store.tx_record_skill_get_result(
                cast(KernelTx, txn), result_id="res-f7-read", task_id="t-f7-dlv", delivery_id=dlv_f7,
                owner_id=s_refs.owner_id, repo_id=s_refs.repo_y, principal_id=s_refs.principal_y.principal_id,
                ref=g1.ref, level="L1", read_mode="delivery", status="ok", reason=None, now=t_read,
            )
        swept_100 = s_store.sweep_dormant_variants(
            s_refs.owner_id, now=t0 + timedelta(days=100), config=DormantThresholdConfig()
        )
        assert g1.ref not in swept_100
        g1_row_100 = s_store.skill_store.read_revision_by_ref(g1.ref)
        assert g1_row_100 is not None and g1_row_100.status is SkillStatus.ACTIVE
        swept_150 = s_store.sweep_dormant_variants(
            s_refs.owner_id, now=t0 + timedelta(days=150), config=DormantThresholdConfig()
        )
        assert g1.ref in swept_150
        for vkey in ("var-g1", "var-g2"):
            s_store.restore_dormant_variant(
                s_refs.operator_cli, s_refs.owner_id, "grp-f6", vkey, now=t0 + timedelta(days=150)
            )

        # Finding #8: ssh_verifier=None cannot bypass commit; OperatorService verifies before commit
        svc_no_ssh = SkillPromotionService(
            store=s_store.rt.store, skills=s_store.skill_store, policy=s_store.rt.policy,
            clock=s_store.clock, ssh_verifier=None, restrictions=s_store._restrictions,
        )
        c8_res = (
            SkillResource(
                "SKILL.md",
                b"# Clean Batch 8\n\n## When to Use\nW\n\n## Procedure\nP\n\n## Verification\nV\n",
            ),
        )
        sk_clean8 = SkillVersionRecord(
            ref=SkillRef("skill-clean-f8", 1, 1, compute_skill_version_digest("skill-clean-f8", c8_res)),
            owner_id=s_refs.owner_id, source_repo_id=s_refs.repo_x, group_id="grp-clean8", variant_id="var-c8",
            scope=SkillScope.PROJECT, status=SkillStatus.ACTIVE, resources=c8_res, lineage=frozenset(),
        )
        s_store.add_skill(sk_clean8, set_project_head=True, set_owner_head=False)
        man8, _sig8, msg8 = _signed_batch(s_store, s_refs, (sk_clean8,))
        with pytest.raises(BrainError, match="ssh verifier required") as e_noss1:
            svc_no_ssh.commit_batch_promotion(
                actor=s_refs.operator_cli, manifest=man8, approval=msg8,
                signer_id=s_refs.signer.signer_id, signature=None,
            )
        assert e_noss1.value.code is ErrorCode.CAPABILITY_UNAVAILABLE
        with pytest.raises(BrainError, match="signer channel mismatch") as e_term:
            svc_no_ssh.commit_batch_promotion(
                actor=s_refs.operator_cli, manifest=man8, approval=msg8,
                signer_id=s_refs.signer.signer_id, channel=ApprovalChannel.TERMINAL, signature=None,
            )
        assert e_term.value.code is ErrorCode.UNAUTHENTICATED
        from superbrain.core._kernel_approval import SignerRecord

        pk_sid = "signer-pk-f8"
        s_store.signers[pk_sid] = SignerRecord(
            signer_id=pk_sid, owner_id=s_refs.owner_id, channel=ApprovalChannel.PASSKEY_UV,
            public_key=s_refs.signer.public_key, key_digest=digest_bytes(b"pk-f8"),
            credential_id="cred-f8", sign_count=0, tofu=False, revoked=False,
        )
        with pytest.raises(BrainError, match="non-ssh promotion approval requires verified operator channel") as e_pk:
            svc_no_ssh.commit_batch_promotion(
                actor=s_refs.operator_cli, manifest=man8, approval=msg8,
                signer_id=pk_sid, channel=ApprovalChannel.PASSKEY_UV, signature=None,
            )
        assert e_pk.value.code is ErrorCode.UNAUTHENTICATED
        with pytest.raises(BrainError, match="ssh verifier required"):
            commit_batch_promotion_op(
                s_store.rt.store, s_store.skill_store, s_store.rt.policy,
                actor=s_refs.operator_cli, manifest=man8, approval=msg8, signer_id=s_refs.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, signature=None, ssh_verifier=None,
                now=s_store.now, privacy=PrivacyFilter(), restrictions=s_store._restrictions,
            )
        m8_prop = s_store.propose_variant_merge(
            s_refs.operator_cli, proposal_id="m-f8-ssh", owner_id=s_refs.owner_id, group_id="grp-f6",
            variant_a_ref=g1.ref, variant_b_ref=g2.ref, new_skill_id="skill-m-f8ssh", new_variant_id="var-f8ssh",
            merged_resources=(SkillResource("SKILL.md", b"# M8 SSH\nClean.\n"),),
        )
        _m8_sig, m8_msg = _signed_merge(s_store, s_refs, m8_prop)
        with pytest.raises(BrainError, match="ssh verifier required"):
            svc_no_ssh.approve_variant_merge(
                actor=s_refs.operator_cli, proposal_id=m8_prop.proposal_id, approval=m8_msg,
                signer_id=s_refs.signer.signer_id, signature=None,
            )
        op_svc = OperatorService(
            s_store.rt.policy, ssh_verifier=lambda: EdSshVerifier(), skill_promotion=svc_no_ssh
        )
        chal = op_svc.prepare_call(
            "/v2/operator/proposal/approve",
            s_refs.operator_cli,
            {"proposal_id": f"skill_promote.merge.{m8_prop.proposal_id}"},
        )
        assert chal.immediate is not None
        ch_msg = ApprovalMessage.from_dict(cast(dict[str, Any], chal.immediate["challenge"]))
        ch_sig = sign_approval_message(ch_msg, s_refs.signer_key)
        prep_m = op_svc.prepare_call(
            "/v2/operator/proposal/approve",
            s_refs.operator_cli,
            {
                "proposal_id": f"skill_promote.merge.{m8_prop.proposal_id}",
                "approval": {
                    "message": ch_msg.to_dict(),
                    "channel": ApprovalChannel.SSH_KEY.value,
                    "signer_id": s_refs.signer.signer_id,
                    "signature": base64.b64encode(ch_sig).decode("ascii"),
                },
            },
        )
        assert prep_m.pending is not None
        with pytest.raises(BrainError, match="unverified promotion approval") as e_unver:
            op_svc.commit_call(prep_m.pending, new_sign_count=None)
        assert e_unver.value.code is ErrorCode.UNAUTHENTICATED
        op_svc.verify_pending(prep_m.pending)
        ok_res = op_svc.commit_call(prep_m.pending, new_sign_count=None)
        assert cast(dict[str, Any], ok_res["proposal"])["status"] == "approved"

        # Minor: manifest_from_payload missing keys or non-"owner" target_scope raise INVALID_INPUT
        with pytest.raises(BrainError) as e_miss_repo:
            manifest_from_payload(
                s_store.store_id, s_refs.owner_id,
                {"items": [{
                    "skill_ref": s_refs.alpha_v2.ref.to_dict(), "group_id": "g",
                    "variant_id": "v", "closure_resource_digests": [],
                }]},
            )
        assert e_miss_repo.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_miss_gid:
            manifest_from_payload(
                s_store.store_id, s_refs.owner_id,
                {"source_repo_id": s_refs.repo_x, "items": [{
                    "skill_ref": s_refs.alpha_v2.ref.to_dict(), "variant_id": "v", "closure_resource_digests": [],
                }]},
            )
        assert e_miss_gid.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError, match="invalid_target_scope") as e_tscope:
            manifest_from_payload(
                s_store.store_id, s_refs.owner_id,
                {"source_repo_id": s_refs.repo_x, "target_scope": "repo", "items": [{
                    "skill_ref": s_refs.alpha_v2.ref.to_dict(), "group_id": "g",
                    "variant_id": "v", "closure_resource_digests": [],
                }]},
            )
        assert e_tscope.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as e_miss_dp:
            default_proposal_from_payload(s_refs.owner_id, {"group_id": "g"})
        assert e_miss_dp.value.code is ErrorCode.INVALID_INPUT
    finally:
        s_store.close()


def test_sp4_4_stage2_codex_r2_fixes() -> None:
    """Close Stage-2 R2 findings (#451): unforgeable canonical proof, non-downgrade upsert & strict payload str."""
    import base64
    from dataclasses import replace
    from typing import cast

    from superbrain.application._skill_promotion_eval import (
        VerifiedOperatorPromotionProof,
        _mint_verified_operator_proof,
        verify_approval_signature,
    )
    from superbrain.application._skill_promotion_operator import (
        default_proposal_from_payload,
        manifest_from_payload,
    )
    from superbrain.application.approvals import OperatorService, PendingApprovalCall
    from superbrain.ports.skills import SkillDefaultProposalRecord
    from tests.support._sp4_runtime_proxies import EdSshVerifier

    store, refs = build_repo_xy_batch_dataset()
    try:
        # 1a. Caller-constructed VerifiedOperatorPromotionProof is rejected
        with pytest.raises(BrainError, match="forged") as e_ctor:
            VerifiedOperatorPromotionProof()
        assert e_ctor.value.code is ErrorCode.UNAUTHENTICATED

        # 1b. Direct commit_operator_promotion rejects non-genuine verified_proof (both with and without ssh_verifier)
        man, _sig, msg = _signed_batch(store, refs, (refs.alpha_v2,))
        bad_proof = cast(Any, type("_FakeProof", (), {"matches": lambda self, **kw: True})())
        svc_no_ssh = SkillPromotionService(
            store=store.rt.store, skills=store.skill_store, policy=store.rt.policy,
            clock=store.clock, ssh_verifier=None, restrictions=store._restrictions,
        )
        with pytest.raises(BrainError, match="forged operator proof") as e_fake1:
            svc_no_ssh.commit_operator_promotion(
                proposal_ref=f"skill_promote.batch.{man.manifest_digest()}",
                owner_id=refs.owner_id, actor=refs.operator_cli, approval=msg,
                signer_id=refs.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
                payload=_manifest_payload(man), verified_proof=bad_proof,
            )
        assert e_fake1.value.code is ErrorCode.UNAUTHENTICATED
        with pytest.raises(BrainError, match="forged operator proof") as e_fake2:
            store.promotion_service.commit_operator_promotion(
                proposal_ref=f"skill_promote.batch.{man.manifest_digest()}",
                owner_id=refs.owner_id, actor=refs.operator_cli, approval=msg,
                signer_id=refs.signer.signer_id, channel=ApprovalChannel.SSH_KEY,
                payload=_manifest_payload(man), verified_proof=bad_proof,
            )
        assert e_fake2.value.code is ErrorCode.UNAUTHENTICATED

        # 1c. Same-nonce message substitution rejected in BOTH _minted proof AND OperatorService.commit_call
        minted = _mint_verified_operator_proof(
            approval=msg, signer_id=refs.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        sub_msg = replace(msg, subject_id="tampered-subject-same-nonce")
        with pytest.raises(BrainError, match="forged or mismatched") as e_sub:
            verify_approval_signature(
                store.rt.policy, approval=sub_msg, signer_id=refs.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY, signature=None, ssh_verifier=None, operator_proof=minted,
            )
        assert e_sub.value.code is ErrorCode.UNAUTHENTICATED

        op_svc = OperatorService(
            store.rt.policy, ssh_verifier=lambda: EdSshVerifier(), skill_promotion=svc_no_ssh
        )
        prop_ref = f"skill_promote.batch.{man.manifest_digest()}"
        mpay = _manifest_payload(man)
        chal = op_svc.prepare_call(
            "/v2/operator/proposal/approve", refs.operator_cli,
            {"proposal_id": prop_ref, "promotion": mpay},
        )
        assert chal.immediate is not None
        ch_msg = ApprovalMessage.from_dict(cast(dict[str, Any], chal.immediate["challenge"]))
        ch_sig = sign_approval_message(ch_msg, refs.signer_key)
        prep = op_svc.prepare_call(
            "/v2/operator/proposal/approve", refs.operator_cli,
            {
                "proposal_id": prop_ref,
                "promotion": mpay,
                "approval": {
                    "message": ch_msg.to_dict(),
                    "channel": ApprovalChannel.SSH_KEY.value,
                    "signer_id": refs.signer.signer_id,
                    "signature": base64.b64encode(ch_sig).decode("ascii"),
                },
            },
        )
        assert prep.pending is not None
        op_svc.verify_pending(prep.pending)
        swapped_pending = PendingApprovalCall(
            path=prep.pending.path, principal=prep.pending.principal, token=prep.pending.token,
            enrollment=None, revoke_signer_id=None,
            message=replace(prep.pending.message, subject_id="different-subject-same-nonce"),
            channel=prep.pending.channel, signer=prep.pending.signer, raw_approval=prep.pending.raw_approval,
            proposal_id=prep.pending.proposal_id, promotion_ref=prep.pending.promotion_ref,
            promotion_payload=prep.pending.promotion_payload,
        )
        with pytest.raises(BrainError, match="unverified promotion approval") as e_swap:
            op_svc.commit_call(swapped_pending, new_sign_count=None)
        assert e_swap.value.code is ErrorCode.UNAUTHENTICATED
        # Positive twin: original verified pending call still commits cleanly!
        ok_commit = op_svc.commit_call(prep.pending, new_sign_count=None)
        assert cast(dict[str, Any], ok_commit["proposal"])["status"] == "committed"

        # 2. tx_upsert_default_proposal refuses downgrading 'approved' row even with same proposal_id & approval_id
        d_rec = SkillDefaultProposalRecord(
            "prop-r2-f2", refs.owner_id, "grp-r2", None, None, "var-b", refs.alpha_v2.ref,
            "[]", 5, 2, 2, 5, 5, 0, 0, digest_bytes(b"r2-f2-prop"), "approved", "apr-r2-f2",
            "2026-12-06T10:00:00Z", "2026-12-06T10:00:00Z",
        )
        with store.rt.store.transaction() as txn:
            store.skill_store.tx_upsert_default_proposal(txn, d_rec)
        for bad_status in ("pending_review", "rejected"):
            downgraded = replace(d_rec, status=bad_status)
            with pytest.raises(BrainError, match="default_proposal_conflict") as e_down:
                with store.rt.store.transaction() as txn:
                    store.skill_store.tx_upsert_default_proposal(txn, downgraded)
            assert e_down.value.code is ErrorCode.REVISION_CONFLICT
        kept = store.skill_store.read_default_proposal("prop-r2-f2")
        assert kept is not None and kept.status == "approved"

        # 3 (Minor): explicit owner_id / store_id reject non-str or empty values instead of coercing str(...)
        from superbrain.core.jsonvalue import JsonValue

        base_item: dict[str, JsonValue] = {
            "skill_ref": refs.alpha_v2.ref.to_dict(), "group_id": "g",
            "variant_id": "v", "closure_resource_digests": [],
        }
        for bad_val in (None, "", 123):
            with pytest.raises(BrainError) as e_own:
                manifest_from_payload(
                    store.store_id, refs.owner_id,
                    {"owner_id": bad_val, "source_repo_id": refs.repo_x, "items": [base_item]},
                )
            assert e_own.value.code is ErrorCode.INVALID_INPUT
            with pytest.raises(BrainError) as e_sid:
                manifest_from_payload(
                    store.store_id, refs.owner_id,
                    {"store_id": bad_val, "source_repo_id": refs.repo_x, "items": [base_item]},
                )
            assert e_sid.value.code is ErrorCode.INVALID_INPUT
            with pytest.raises(BrainError) as e_down2:
                default_proposal_from_payload(refs.owner_id, {"owner_id": bad_val})
            assert e_down2.value.code is ErrorCode.INVALID_INPUT
    finally:
        store.close()


def test_sp4_4_operator_proof_forbids_subclassing_and_requires_exact_type() -> None:
    """Phase-3 (#473): ``VerifiedOperatorPromotionProof`` blocks subclassing and requires exact ``type(...) is``."""
    from unittest.mock import MagicMock

    from superbrain.application._skill_promotion_eval import (
        VerifiedOperatorPromotionProof,
        _mint_verified_operator_proof,
        verify_approval_signature,
    )

    with pytest.raises(TypeError, match="cannot be subclassed"):
        type(
            "_ForgedProofSubclass",
            (VerifiedOperatorPromotionProof,),
            {"matches": lambda _self, **_kw: True},
        )

    store, refs = build_repo_xy_batch_dataset()
    try:
        man, _sig, msg = _signed_batch(store, refs, (refs.alpha_v2,))
        mock_proof = MagicMock(spec=VerifiedOperatorPromotionProof)
        mock_proof.matches.return_value = True
        assert isinstance(mock_proof, VerifiedOperatorPromotionProof)
        assert type(mock_proof) is not VerifiedOperatorPromotionProof

        with pytest.raises(BrainError, match="forged or mismatched") as e_eval:
            verify_approval_signature(
                store.rt.policy,
                approval=msg,
                signer_id=refs.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                signature=None,
                ssh_verifier=None,
                operator_proof=mock_proof,
            )
        assert e_eval.value.code is ErrorCode.UNAUTHENTICATED

        with pytest.raises(BrainError, match="forged operator proof") as e_op:
            store.promotion_service.commit_operator_promotion(
                proposal_ref=f"skill_promote.batch.{man.manifest_digest()}",
                owner_id=refs.owner_id,
                actor=refs.operator_cli,
                approval=msg,
                signer_id=refs.signer.signer_id,
                channel=ApprovalChannel.SSH_KEY,
                payload=_manifest_payload(man),
                verified_proof=mock_proof,
            )
        assert e_op.value.code is ErrorCode.UNAUTHENTICATED

        # Positive twin: genuine minted proof has exact type and passes verification
        genuine = _mint_verified_operator_proof(
            approval=msg, signer_id=refs.signer.signer_id, channel=ApprovalChannel.SSH_KEY
        )
        assert type(genuine) is VerifiedOperatorPromotionProof
        verify_approval_signature(
            store.rt.policy,
            approval=msg,
            signer_id=refs.signer.signer_id,
            channel=ApprovalChannel.SSH_KEY,
            signature=None,
            ssh_verifier=None,
            operator_proof=genuine,
        )
    finally:
        store.close()
