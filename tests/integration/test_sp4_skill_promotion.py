"""SP4-4 Skill Promotion Test Pack & Real Runtime Verification (scoped ``runtime``).

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md
  (§8.6-8.8, §11.3, §14.2, §19, §20 cases 83-86, 92, 96, 99-100)
- docs/notes/2026-12-07-sp4-decisions-locked.md (§2 #5 Promotion, #6 Default & Dormant)
- docs/notes/2026-12-07-sp4-4-promotion-runtime.md

Scope note:
    Exercises the real ``SkillStore`` (`v14`) + ``PolicyStore`` (`v11`) +
    ``SkillPromotionService`` + ``SkillService`` + ``OperatorService`` +
    ``ReviewApplyService`` + ``KernelBridge`` stack across all promotion,
    variant-merge, default-switch, dormancy, Q25, crash-recovery & restore paths.
"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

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
from tests.support import sp4_promotion_fixtures as _sp4_fixtures
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.sp4_promotion_fixtures import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_READ_ACKS,
    MANIFEST_FIELD_TAGS,
    SP4_PROMOTION_SCOPE,
    CanonicalPromotionManifest,
    DatasetRefs,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    EvidenceRecord,
    FixturePromotionStore,
    ServedReceiptRecord,
    SkillPinRecord,
    SkillRef,
    SkillResource,
    SkillScope,
    SkillStatus,
    SkillUsageEvent,
    SkillVersionRecord,
    VariantMergeProposal,
    _has_abs_posix_path,
    assert_batch_promotion_transition,
    assert_promotion_state_unchanged,
    build_batch_promotion_manifest,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_repo_xy_batch_dataset,
    build_variant_merge_approval_message,
    check_project_content,
    compute_skill_version_digest,
    enroll_ed25519_signer,
    sign_approval_message,
)


def _issue_challenge_nonce(
    store: FixturePromotionStore,
    *,
    action: ApprovalAction,
    subject_id: str,
    now: datetime,
    ttl: timedelta,
    issue_nonce: bool,
    nonce_override: str | None,
) -> tuple[str, datetime]:
    if issue_nonce and nonce_override is None:
        issued = store.issue_nonce(
            action=action,
            subject_id=subject_id,
            risk_level=classify_proposal_risk((RiskResource("c6"),)),
            now=now,
            ttl=ttl,
        )
        return issued.nonce, issued.expires_at
    return nonce_override or "unissued-nonce-001", now + ttl


def _signed_batch(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    records: tuple[SkillVersionRecord, ...],
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    expected_owner_heads: dict[tuple[str, str], SkillRef | None] | None = None,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
    source_repo_id: str | None = None,
) -> tuple[CanonicalPromotionManifest, bytes, ApprovalMessage]:
    cur_now = now or store.now
    manifest = build_batch_promotion_manifest(
        store_id=refs.store_id,
        owner_id=refs.owner_id,
        source_repo_id=source_repo_id or refs.repo_x,
        records=records,
        expected_owner_heads=expected_owner_heads,
    )
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or manifest.manifest_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_promotion_approval_message(
        manifest,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    sig = sign_approval_message(msg, refs.signer_key)
    return manifest, sig, msg


def _signed_merge(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    proposal: VariantMergeProposal,
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
) -> tuple[bytes, ApprovalMessage]:
    cur_now = now or store.now
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or proposal.proposal_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_variant_merge_approval_message(
        refs.store_id,
        proposal,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    return sign_approval_message(msg, refs.signer_key), msg


def _signed_default_switch(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    proposal: DefaultSwitchProposal,
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
) -> tuple[bytes, ApprovalMessage]:
    cur_now = now or store.now
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or proposal.proposal_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_default_switch_approval_message(
        refs.store_id,
        proposal,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    return sign_approval_message(msg, refs.signer_key), msg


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


def _setup_deploy_merge_fixture() -> tuple[
    FixturePromotionStore, DatasetRefs, SkillVersionRecord, SkillVersionRecord
]:
    store, refs = build_repo_xy_batch_dataset()
    ev_var_a = EvidenceRecord("ev-var-a", refs.owner_id, refs.repo_x, "evidence", b"EVID_A", digest_bytes(b"EVID_A"))
    ev_var_b = EvidenceRecord("ev-var-b", refs.owner_id, refs.repo_y, "evidence", b"EVID_B", digest_bytes(b"EVID_B"))
    store.add_evidence(ev_var_a)
    store.add_evidence(ev_var_b)
    # Disable egress on repo_y to verify taint lineage union inheritance (§20 case 97)
    store.repo_policies[refs.repo_y] = RepoPolicy(refs.repo_y, refs.owner_id, provider_egress_enabled=False)

    res_a = (SkillResource("SKILL.md", b"# Deploy\nApproach A: use blue-green.\nVerify healthcheck.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Deploy\nApproach B: use canary 10%.\nVerify metrics.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-deploy-a", 1, 1, compute_skill_version_digest("skill-deploy-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-deploy",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset({ev_var_a.to_lineage_ref()}),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-deploy-b", 1, 1, compute_skill_version_digest("skill-deploy-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-deploy",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset({ev_var_b.to_lineage_ref()}),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-deploy", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-deploy", var_a.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-deploy", var_b.ref))
    return store, refs, var_a, var_b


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


def _record_delivery_usage(
    store: FixturePromotionStore,
    principal: Principal,
    repo_id: str,
    rec: SkillVersionRecord,
    *,
    event_id: str,
    task_id: str,
    observed_at: datetime,
    has_read_ack: bool,
    task_succeeded: bool,
    served_receipt_id: str | None = None,
    read_ack_id: str | None = None,
    expect_status: str = "ok",
) -> tuple[str, str]:
    """Issue a real Delivery, verify get_artifact status, and record the resulting usage event."""
    dlv_id = store.create_delivery(principal, repo_id, task_id, (rec.ref,))
    read_res = store.get_artifact(
        principal, repo_id, rec.ref, delivery_id=dlv_id, task_id=task_id, now=observed_at
    )
    assert read_res.status == expect_status
    actual_receipt_id = (
        read_res.served_receipt_id
        if read_res.served_receipt_id is not None
        else (served_receipt_id or "refused-receipt")
    )
    store.record_usage(
        SkillUsageEvent(
            event_id=event_id,
            owner_id=rec.owner_id,
            repo_id=repo_id,
            task_id=task_id,
            group_id=rec.group_id,
            variant_id=rec.variant_id,
            skill_ref=rec.ref,
            channel="mcp_delivery",
            has_served_receipt=True,
            has_read_ack=has_read_ack,
            task_succeeded=task_succeeded,
            observed_at=observed_at,
            served_receipt_id=actual_receipt_id,
            read_ack_id=read_ack_id,
            delivery_id=dlv_id,
            principal_id=principal.principal_id,
        ),
        principal=principal,
    )
    return dlv_id, actual_receipt_id


def _setup_default_group_with_evidence(
    threshold_n: int, ack_count: int
) -> tuple[FixturePromotionStore, DatasetRefs, SkillVersionRecord, SkillVersionRecord]:
    store, refs = build_repo_xy_batch_dataset()
    principal_z = Principal("p-z-codex", refs.owner_id, "codex", "mac-z-def")
    principal_cand1 = Principal("p-cand-1", refs.owner_id, "codex", "mac-cand-1")
    principal_cand2 = Principal("p-cand-2", refs.owner_id, "codex", "mac-cand-2")
    store.register_repo(
        RepoPolicy("repo-z", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_z,),
        checkout_ids=("chk-z-def",),
    )
    store.register_repo(
        RepoPolicy("repo-cand-1", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_cand1,),
        checkout_ids=("chk-cand-1",),
    )
    store.register_repo(
        RepoPolicy("repo-cand-2", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_cand2,),
        checkout_ids=("chk-cand-2",),
    )
    res_a = (SkillResource("SKILL.md", b"# Default A\nClean.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Candidate B\nClean.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-def-a", 1, 1, compute_skill_version_digest("skill-def-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-def",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-def-b", 1, 1, compute_skill_version_digest("skill-def-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-def",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-def", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-def", var_a.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-cand-1", "grp-def", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-cand-2", "grp-def", var_b.ref))

    for i in range(2):
        _record_delivery_usage(
            store,
            refs.principal_x if i == 0 else refs.principal_y,
            refs.repo_x if i == 0 else refs.repo_y,
            var_a,
            event_id=f"u-def-{i}",
            task_id=f"task-def-{i}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-def-{i}",
            read_ack_id=f"ack-def-{i}",
        )

    for j in range(threshold_n):
        _record_delivery_usage(
            store,
            principal_cand1,
            "repo-cand-1",
            var_b,
            event_id=f"u-served-only-{j}",
            task_id=f"task-noise-s-{j}",
            observed_at=store.now,
            has_read_ack=False,
            task_succeeded=True,
            served_receipt_id=f"sr-noise-{j}",
        )
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-local-{j}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_x,
                task_id=f"task-noise-l-{j}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="local_file",
                has_served_receipt=False,
                has_read_ack=False,
                task_succeeded=True,
                observed_at=store.now,
            )
        )
        assert store.get_artifact(refs.principal_y, refs.repo_y, var_b.ref).read_mode == "explicit"
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-explicit-{j}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_y,
                task_id=f"task-noise-e-{j}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="mcp_explicit",
                has_served_receipt=True,
                has_read_ack=True,
                task_succeeded=True,
                observed_at=store.now,
                served_receipt_id=f"sr-exp-{j}",
                read_ack_id=f"ack-exp-{j}",
                principal_id=refs.principal_y.principal_id,
            ),
            principal=refs.principal_y,
        )

    # Round-6 F1: var_b ReadAcks come from pinned candidate-consumer repos so repo-y stays unpinned
    for k in range(ack_count):
        _record_delivery_usage(
            store,
            principal_cand1 if k % 2 == 0 else principal_cand2,
            "repo-cand-1" if k % 2 == 0 else "repo-cand-2",
            var_b,
            event_id=f"u-ack-{k}",
            task_id=f"task-cand-{k}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-cand-{k}",
            read_ack_id=f"ack-cand-{k}",
        )
    return store, refs, var_a, var_b


@pytest.mark.parametrize("threshold_n", [DEFAULT_MIN_READ_ACKS, 3])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_default_switch_threshold_boundary_read_ack_only(threshold_n: int, offset: int) -> None:
    """§19 Default evidence boundary (n-1, n, n+1): only verified MCP Delivery ReadAck counts; pins stay stable."""
    ack_count = threshold_n + offset
    store, refs, var_a, var_b = _setup_default_group_with_evidence(threshold_n, ack_count)

    cfg = DefaultThresholdConfig(min_read_acks=threshold_n)
    store.set_default_threshold_config(cfg)
    ev = store.evaluate_default_switch(refs.owner_id, "grp-def", "var-b", config=cfg)
    assert ev.valid_read_ack_count == ack_count
    assert ev.ignored_served_only_count == threshold_n
    assert ev.ignored_local_file_count == threshold_n
    assert ev.ignored_explicit_read_count == threshold_n

    if offset < 0:
        assert ev.eligible is False
        assert ev.proposal is None
    else:
        assert ev.eligible is True
        assert ev.proposal is not None
        assert ev.proposal.candidate_ref == var_b.ref
        assert ev.proposal.current_default_ref == var_a.ref
        # Proposal alone never mutates default or pins
        assert store.owner_defaults[(refs.owner_id, "grp-def")] == "var-a"
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref

        # Explicit approval shifts owner default to var-b, NEVER shifts repo X pin!
        sig, msg = _signed_default_switch(store, refs, ev.proposal)
        new_default = store.apply_default_switch(
            refs.operator_cli, ev.proposal, msg, refs.signer.signer_id, sig, now=store.now
        )
        assert new_default == "var-b"
        assert store.owner_defaults[(refs.owner_id, "grp-def")] == "var-b"
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref
        assert [c.skill_ref for c in store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-def")] == [
            var_a.ref
        ]
        assert [c.skill_ref for c in store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-def")] == [
            var_b.ref
        ]


@pytest.mark.parametrize(
    ("case_kind", "expected_code", "expected_reason"),
    [
        ("default_changed", ErrorCode.REVISION_CONFLICT, "default_changed_since_proposal"),
        ("candidate_head_advanced", ErrorCode.REVISION_CONFLICT, "candidate_head_or_epoch_changed"),
        ("candidate_epoch_changed_same_digest", ErrorCode.REVISION_CONFLICT, "candidate_head_or_epoch_changed"),
        ("candidate_quarantined", ErrorCode.QUARANTINED, "candidate_quarantined_or_restricted"),
        ("candidate_skill_digest_quarantined", ErrorCode.QUARANTINED, "candidate_quarantined_or_restricted"),
        ("candidate_executable_mutated", ErrorCode.INVALID_INPUT, "unactivated_scripted_resource"),
        ("candidate_command_ref_mutated", ErrorCode.INVALID_INPUT, "unactivated_scripted_resource"),
        ("policy_locked", ErrorCode.POLICY_UNAVAILABLE, "policy_locked"),
        ("signer_revoked", ErrorCode.UNAUTHENTICATED, "signer_revoked"),
        ("nonce_replayed", ErrorCode.REVISION_CONFLICT, "nonce_already_consumed"),
        ("exact_expiry_instant", ErrorCode.REVISION_CONFLICT, "approval_expired"),
        ("approval_expired", ErrorCode.REVISION_CONFLICT, "approval_expired"),
        ("risk_policy_version_mismatch", ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch"),
        ("subject_revision_mismatch", ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch"),
        ("unissued_nonce", ErrorCode.UNAUTHENTICATED, "unissued_nonce"),
        ("nonce_binding_mismatch", ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch"),
        ("threshold_no_longer_met", ErrorCode.REVISION_CONFLICT, "threshold_no_longer_met:inferior_success_rate"),
        ("candidate_evidence_drifted_still_eligible", ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted"),
        ("default_evidence_drifted_still_eligible", ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted"),
        ("default_failure_only_drifted_still_eligible", ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted"),
    ],
)
def test_apply_default_switch_refuses_stale_state_and_keeps_pin_stable(
    case_kind: str, expected_code: ErrorCode, expected_reason: str
) -> None:
    """Lens 6: apply_default_switch rechecks live default, candidate ref/epoch, quarantine, and thresholds."""
    store, refs, var_a, var_b = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    ev = store.evaluate_default_switch(refs.owner_id, "grp-def", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    proposal = ev.proposal

    now = store.now
    sig, msg = _signed_default_switch(
        store,
        refs,
        proposal,
        risk_policy_version=RISK_POLICY_VERSION + 1
        if case_kind == "risk_policy_version_mismatch"
        else RISK_POLICY_VERSION,
        subject_revision=2 if case_kind == "subject_revision_mismatch" else 1,
        issue_nonce=case_kind != "unissued_nonce",
        nonce_subject_override="wrong-default-subject" if case_kind == "nonce_binding_mismatch" else None,
    )

    if case_kind == "default_changed":
        res_c = (SkillResource("SKILL.md", b"# Default C\nClean.\n"),)
        var_c = SkillVersionRecord(
            ref=SkillRef("skill-def-c", 1, 1, compute_skill_version_digest("skill-def-c", res_c)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_y,
            group_id="grp-def",
            variant_id="var-c",
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=res_c,
            lineage=frozenset(),
        )
        store.add_skill(var_c, set_project_head=False, set_owner_head=True)
        store.set_owner_default(refs.owner_id, "grp-def", "var-c")
    elif case_kind == "candidate_head_advanced":
        res_b2 = (SkillResource("SKILL.md", b"# Candidate B2\nClean.\n"),)
        var_b2 = replace(
            var_b,
            ref=SkillRef("skill-def-b", 1, 2, compute_skill_version_digest("skill-def-b", res_b2)),
            resources=res_b2,
            parent_refs=(var_b.ref,),
        )
        store.add_skill(var_b2, set_project_head=False, set_owner_head=True)
    elif case_kind == "candidate_epoch_changed_same_digest":
        store.restore_epoch = 2
        var_b_ep2 = replace(
            var_b,
            ref=SkillRef(var_b.ref.skill_id, 2, var_b.ref.revision, var_b.ref.digest),
        )
        del store.skills[var_b.ref]
        store.add_skill(var_b_ep2, set_project_head=False, set_owner_head=True)
    elif case_kind == "candidate_quarantined":
        store.quarantine_digest(var_b.resources[0].digest)
    elif case_kind == "candidate_skill_digest_quarantined":
        store.quarantine_digest(var_b.ref.digest)
    elif case_kind == "candidate_executable_mutated":
        store.skills[var_b.ref] = replace(
            var_b,
            resources=(replace(var_b.resources[0], executable=True),),
        )
    elif case_kind == "candidate_command_ref_mutated":
        store.skills[var_b.ref] = replace(
            var_b,
            resources=(replace(var_b.resources[0], command_reference=True),),
        )
    elif case_kind == "policy_locked":
        store.policy_locked = True
    elif case_kind == "signer_revoked":
        store.revoke_signer(refs.signer.signer_id)
    elif case_kind == "nonce_replayed":
        store.consumed_nonces.add(msg.nonce)
    elif case_kind == "exact_expiry_instant":
        now = msg.expires_at
    elif case_kind == "approval_expired":
        now = store.now + timedelta(minutes=11)
    elif case_kind == "threshold_no_longer_met":
        _record_delivery_usage(
            store,
            store.registered_principals["p-cand-2"],
            "repo-cand-2",
            var_b,
            event_id="u-cand-fail-late",
            task_id="task-cand-late-fail",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=False,
            served_receipt_id="sr-cand-late-fail",
            read_ack_id="ack-cand-late-fail",
        )
    elif case_kind == "candidate_evidence_drifted_still_eligible":
        _record_delivery_usage(
            store,
            store.registered_principals["p-cand-2"],
            "repo-cand-2",
            var_b,
            event_id="u-cand-extra-ok",
            task_id="task-cand-extra-ok",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id="sr-cand-extra-ok",
            read_ack_id="ack-cand-extra-ok",
        )
    elif case_kind == "default_evidence_drifted_still_eligible":
        _record_delivery_usage(
            store,
            refs.principal_y,
            refs.repo_y,
            var_a,
            event_id="u-def-extra-ok",
            task_id="task-def-extra-ok",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id="sr-def-extra-ok",
            read_ack_id="ack-def-extra-ok",
        )
    elif case_kind == "default_failure_only_drifted_still_eligible":
        _record_delivery_usage(
            store,
            refs.principal_y,
            refs.repo_y,
            var_a,
            event_id="u-def-extra-fail",
            task_id="task-def-extra-fail",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=False,
            served_receipt_id="sr-def-extra-fail",
            read_ack_id="ack-def-extra-fail",
        )

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    expected_default = "var-c" if case_kind == "default_changed" else "var-a"
    with pytest.raises(BrainError) as err:
        store.apply_default_switch(refs.operator_cli, proposal, msg, refs.signer.signer_id, sig, now=now)
    assert err.value.code is expected_code
    assert expected_reason in err.value.message
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
    assert store.owner_defaults[(refs.owner_id, "grp-def")] == expected_default
    assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref


@pytest.mark.parametrize("idle_days_threshold", [DEFAULT_DORMANT_IDLE_DAYS, 30])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_dormant_idle_threshold_and_restore_without_shifting_pins(idle_days_threshold: int, offset: int) -> None:
    """§19 Dormant (d-1, d, d+1) + restore: local_file never resets timer; pins never shift on dormant or restore."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Variant A\nClean.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Variant B\nClean.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-dorm-a", 1, 1, compute_skill_version_digest("skill-dorm-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-dorm",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-dorm-b", 1, 1, compute_skill_version_digest("skill-dorm-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-dorm",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-dorm", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-dorm", var_a.ref))

    # Local file load mid-window must NOT refresh dormant timer
    mid_time = store.now + timedelta(days=idle_days_threshold - 2)
    store.record_usage(
        SkillUsageEvent(
            event_id="u-dorm-local",
            owner_id=refs.owner_id,
            repo_id=refs.repo_x,
            task_id="task-dorm-local",
            group_id="grp-dorm",
            variant_id="var-a",
            skill_ref=var_a.ref,
            channel="local_file",
            has_served_receipt=False,
            has_read_ack=False,
            task_succeeded=True,
            observed_at=mid_time,
        )
    )
    # Valid ServedReceipt via pinned consumer repo-b refreshes var-b while keeping repo-y unpinned
    p_b = Principal("p-b-dorm", refs.owner_id, "codex", "mac-b-dorm")
    store.register_repo(RepoPolicy("repo-b", refs.owner_id), principals=(p_b,), checkout_ids=("chk-b-dorm",))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-b", "grp-dorm", var_b.ref))
    _record_delivery_usage(
        store,
        p_b,
        "repo-b",
        var_b,
        event_id="u-dorm-served-b",
        task_id="task-dorm-b",
        observed_at=mid_time,
        has_read_ack=False,
        task_succeeded=True,
        served_receipt_id="sr-dorm-b",
    )

    sweep_time = store.now + timedelta(days=idle_days_threshold + offset)
    cfg = DormantThresholdConfig(idle_days=idle_days_threshold)
    transitioned = store.sweep_dormant_variants(refs.owner_id, now=sweep_time, config=cfg)

    if offset < 0:
        assert transitioned == ()
        assert store.skills[var_a.ref].status is SkillStatus.ACTIVE
    else:
        assert transitioned == (var_a.ref,)
        assert store.skills[var_a.ref].status is SkillStatus.DORMANT
        assert store.skills[var_b.ref].status is SkillStatus.ACTIVE
        # Repo X pin MUST stay on var_a.ref (never removed or shifted to var_b or default)
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref
        x_items = store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-dorm")
        assert [c.skill_ref for c in x_items] == [var_a.ref]
        assert "pinned_variant_dormant" in x_items[0].degraded_codes
        # Unpinned Repo Y does NOT receive dormant var_a
        assert store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-dorm") == []

        # Restore var_a -> active without shifting any pin or default
        restored = store.restore_dormant_variant(
            refs.operator_cli, refs.owner_id, "grp-dorm", "var-a", now=sweep_time + timedelta(hours=1)
        )
        assert restored.status is SkillStatus.ACTIVE
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-dorm")] == var_a.ref
        assert store.owner_defaults[(refs.owner_id, "grp-dorm")] == "var-a"
        assert [c.skill_ref for c in store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-dorm")] == [
            var_a.ref
        ]


def test_delivery_no_longer_eligible_after_pin_change_and_explicit_read() -> None:
    """§8.11 & §20 case 99: delivery enforces principal/repo/task/ref bindings and quarantine beats pin drift."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)

    p_y_second = Principal("p-y-second", refs.owner_id, "codex", "mac-y2")
    store.register_repo(RepoPolicy(refs.repo_y, refs.owner_id), principals=(refs.principal_y, p_y_second))
    store.register_repo(RepoPolicy("repo-z", refs.owner_id), principals=(refs.principal_y,))

    delivery_id = store.create_delivery(refs.principal_x, refs.repo_x, "task-deliv-1", (refs.alpha_v1.ref,))
    dlv_y = store.create_delivery(refs.principal_y, refs.repo_y, "task-deliv-y", (refs.alpha_v2.ref,))
    # While pinned to alpha_v1: matching delivery read works, explicit read of alpha_v2 works
    d_ok = store.get_artifact(
        refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=delivery_id, task_id="task-deliv-1"
    )
    assert d_ok.status == "ok" and d_ok.read_mode == "delivery"
    assert d_ok.resources == {r.name: r.content for r in refs.alpha_v1.resources}
    assert (
        store.get_artifact(
            refs.principal_y, refs.repo_y, refs.alpha_v2.ref, delivery_id=dlv_y, task_id="task-deliv-y"
        ).status
        == "ok"
    )
    exp_v2 = store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v2.ref)
    assert exp_v2.status == "ok" and exp_v2.read_mode == "explicit"

    # Unshadowed single-field Delivery bindings (F7 & F9): ONLY the named field differs per tuple
    for b_principal, b_repo, b_ref, b_dlv, b_task in (
        (refs.principal_y, refs.repo_y, refs.alpha_v2.ref, dlv_y, "task-deliv-OTHER"),
        (refs.principal_y, refs.repo_y, refs.alpha_v2.ref, dlv_y, None),
        (refs.principal_y, refs.repo_y, refs.beta_v1.ref, dlv_y, "task-deliv-y"),
        (p_y_second, refs.repo_y, refs.alpha_v2.ref, dlv_y, "task-deliv-y"),
        (refs.principal_y, "repo-z", refs.alpha_v2.ref, dlv_y, "task-deliv-y"),
    ):
        with pytest.raises(BrainError) as bind_err:
            store.get_artifact(b_principal, b_repo, b_ref, delivery_id=b_dlv, task_id=b_task)
        assert bind_err.value.code is ErrorCode.NOT_FOUND

    # Round-7 M2 (§20 case 99): multi-skill Delivery serves ONLY requested nominated ref & rejects third/omitted ref
    dlv_multi = store.create_delivery(
        refs.principal_y, refs.repo_y, "task-multi", (refs.alpha_v2.ref, refs.beta_v1.ref)
    )
    dlv_multi_rev = store.create_delivery(
        refs.principal_y, refs.repo_y, "task-multi-rev", (refs.beta_v1.ref, refs.alpha_v2.ref)
    )
    multi_b = store.get_artifact(
        refs.principal_y, refs.repo_y, refs.beta_v1.ref, delivery_id=dlv_multi, task_id="task-multi"
    )
    assert multi_b.status == "ok" and multi_b.read_mode == "delivery"
    assert multi_b.resources == {r.name: r.content for r in refs.beta_v1.resources}
    assert isinstance(multi_b.served_receipt_id, str)
    multi_b_rcpt = store.issued_served_receipts[multi_b.served_receipt_id]
    assert multi_b_rcpt.delivery_id == dlv_multi and multi_b_rcpt.skill_ref == refs.beta_v1.ref
    assert multi_b_rcpt.read_mode == "delivery"

    rev_b = store.get_artifact(
        refs.principal_y, refs.repo_y, refs.beta_v1.ref, delivery_id=dlv_multi_rev, task_id="task-multi-rev"
    )
    rev_a = store.get_artifact(
        refs.principal_y, refs.repo_y, refs.alpha_v2.ref, delivery_id=dlv_multi_rev, task_id="task-multi-rev"
    )
    assert rev_b.status == "ok" and rev_b.read_mode == "delivery"
    assert rev_b.resources == {r.name: r.content for r in refs.beta_v1.resources}
    assert isinstance(rev_b.served_receipt_id, str)
    rev_b_rcpt = store.issued_served_receipts[rev_b.served_receipt_id]
    assert rev_b_rcpt.delivery_id == dlv_multi_rev and rev_b_rcpt.skill_ref == refs.beta_v1.ref
    assert rev_b_rcpt.read_mode == "delivery"

    assert rev_a.status == "ok" and rev_a.read_mode == "delivery"
    assert rev_a.resources == {r.name: r.content for r in refs.alpha_v2.resources}
    assert isinstance(rev_a.served_receipt_id, str)
    rev_a_rcpt = store.issued_served_receipts[rev_a.served_receipt_id]
    assert rev_a_rcpt.delivery_id == dlv_multi_rev and rev_a_rcpt.skill_ref == refs.alpha_v2.ref
    assert rev_a_rcpt.read_mode == "delivery"
    assert len({multi_b.served_receipt_id, rev_b.served_receipt_id, rev_a.served_receipt_id}) == 3

    with pytest.raises(BrainError) as omit_err:
        store.get_artifact(refs.principal_y, refs.repo_y, delivery_id=dlv_multi, task_id="task-multi")
    assert omit_err.value.code is ErrorCode.INVALID_INPUT

    extra_owner_res = (SkillResource("SKILL.md", b"# Extra Owner\nNot in multi delivery.\n"),)
    extra_owner = SkillVersionRecord(
        ref=SkillRef("skill-extra-c", 1, 1, compute_skill_version_digest("skill-extra-c", extra_owner_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-extra-c",
        variant_id="var-c",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=extra_owner_res,
        lineage=frozenset(),
    )
    store.add_skill(extra_owner, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-extra-c", "var-c")
    with pytest.raises(BrainError) as third_err:
        store.get_artifact(
            refs.principal_y, refs.repo_y, extra_owner.ref, delivery_id=dlv_multi, task_id="task-multi"
        )
    assert third_err.value.code is ErrorCode.NOT_FOUND

    # Change pin on repo_x to alpha_v2 -> old Delivery nominating alpha_v1 returns no_longer_eligible
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-alpha", refs.alpha_v2.ref))
    stale = store.get_artifact(
        refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=delivery_id, task_id="task-deliv-1"
    )
    assert stale.status == "no_longer_eligible"
    assert stale.resources == {}

    # Round-3 F4: when stale pinned revision is ALSO quarantined, redacted beats no_longer_eligible
    store.quarantine_digest(refs.alpha_v1.resources[0].digest)
    redacted_stale = store.get_artifact(
        refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=delivery_id, task_id="task-deliv-1"
    )
    assert redacted_stale.status == "redacted"
    assert redacted_stale.resources == {}
    # Also verify quarantine via skill_ref digest beats no_longer_eligible when pin shifts
    dlv_b_stale = store.create_delivery(refs.principal_x, refs.repo_x, "task-deliv-b", (refs.beta_v1.ref,))
    alt_beta = SkillVersionRecord(
        ref=SkillRef("skill-beta-other", 1, 1, digest_bytes(b"other-beta")),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta",
        variant_id="var-beta-alt",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=(SkillResource("SKILL.md", b"# Other Beta\nClean.\n"),),
        lineage=frozenset(),
    )
    store.add_skill(alt_beta, set_project_head=False, set_owner_head=True)
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-beta", alt_beta.ref))
    store.quarantine_digest(refs.beta_v1.ref.digest)
    redacted_beta = store.get_artifact(
        refs.principal_x, refs.repo_x, refs.beta_v1.ref, delivery_id=dlv_b_stale, task_id="task-deliv-b"
    )
    assert redacted_beta.status == "redacted"
    assert redacted_beta.resources == {}


def test_default_switch_rejects_low_diversity_duplicate_ack_cross_epoch_and_inferior_success() -> None:
    """§19 Default evidence: deduplicates served_receipt_id, blocks cross-epoch acks, enforces diversity & success."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Default A\nClean.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Candidate B\nClean.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-div-a", 1, 1, compute_skill_version_digest("skill-div-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-div",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-div-b", 2, 1, compute_skill_version_digest("skill-div-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-div",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.restore_epoch = 2
    p_cand1 = Principal("p-cand-div-1", refs.owner_id, "codex", "mac-cand-div-1")
    store.register_repo(RepoPolicy("repo-cand-1", refs.owner_id), principals=(p_cand1,))
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-div", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-div", var_a.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-cand-1", "grp-div", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-div", var_b.ref))

    _record_delivery_usage(
        store,
        refs.principal_x,
        refs.repo_x,
        var_a,
        event_id="u-base-a",
        task_id="task-base-a",
        observed_at=store.now,
        has_read_ack=True,
        task_succeeded=True,
        served_receipt_id="sr-base-a",
        read_ack_id="ack-base-a",
    )
    # Cross-epoch ReadAck (epoch=1 ref vs epoch=2 skill) MUST NOT count (§8.8 / Lens 2)
    stale_epoch_ref = SkillRef(var_b.ref.skill_id, 1, var_b.ref.revision, var_b.ref.digest)
    for idx in range(5):
        use_c1 = idx % 2 == 0
        store.record_usage(
            SkillUsageEvent(
                f"u-old-ep-{idx}",
                refs.owner_id,
                "repo-cand-1" if use_c1 else refs.repo_y,
                f"task-old-ep-{idx}",
                "grp-div",
                "var-b",
                stale_epoch_ref,
                "mcp_delivery",
                True,
                True,
                True,
                store.now,
                served_receipt_id=f"sr-old-ep-{idx}",
                read_ack_id=f"ack-old-ep-{idx}",
                principal_id=p_cand1.principal_id if use_c1 else refs.principal_y.principal_id,
            ),
            principal=p_cand1 if use_c1 else refs.principal_y,
        )
    ev_old_ep = store.evaluate_default_switch(
        refs.owner_id, "grp-div", "var-b", config=DefaultThresholdConfig()
    )
    assert ev_old_ep.valid_read_ack_count == 0

    # 5 duplicate ReadAcks for the SAME server-issued served_receipt_id on 1 repo -> deduplicated to 1
    dlv_dup, rcpt_dup = _record_delivery_usage(
        store,
        p_cand1,
        "repo-cand-1",
        var_b,
        event_id="u-dup-0",
        task_id="task-dup-1",
        observed_at=store.now,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-dup-only",
    )
    for i in range(1, 5):
        store.record_usage(
            SkillUsageEvent(
                f"u-dup-{i}",
                refs.owner_id,
                "repo-cand-1",
                "task-dup-1",
                "grp-div",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                store.now,
                served_receipt_id=rcpt_dup,
                read_ack_id="ack-dup-only",
                delivery_id=dlv_dup,
                principal_id=p_cand1.principal_id,
            ),
            principal=p_cand1,
        )
    cfg = DefaultThresholdConfig()
    ev_dup = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_dup.valid_read_ack_count == 1
    assert ev_dup.eligible is False

    # Round-3 F6 + Reviewer #34: reused read_ack_id, reused served_receipt_id, and empty task_id
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        var_b,
        event_id="u-reuse-ack",
        task_id="task-reuse-ack",
        observed_at=store.now,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-dup-only",
    )
    store.record_usage(
        SkillUsageEvent(
            "u-reuse-sr",
            refs.owner_id,
            "repo-cand-1",
            "task-dup-1",
            "grp-div",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now,
            served_receipt_id=rcpt_dup,
            read_ack_id="ack-distinct-for-dup-sr",
            delivery_id=dlv_dup,
            principal_id=p_cand1.principal_id,
        ),
        principal=p_cand1,
    )
    store.deliveries["dlv-empty"] = (p_cand1.principal_id, "repo-cand-1", "", (var_b.ref,))
    store.issued_served_receipts["rcpt-empty-task"] = ServedReceiptRecord(
        served_receipt_id="rcpt-empty-task",
        delivery_id="dlv-empty",
        principal_id=p_cand1.principal_id,
        repo_id="repo-cand-1",
        task_id="",
        skill_ref=var_b.ref,
        issued_after_usage_index=len(store.usage_events),
        served_at=store.now,
    )
    store.record_usage(
        SkillUsageEvent(
            "u-empty-task",
            refs.owner_id,
            "repo-cand-1",
            "",
            "grp-div",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now,
            served_receipt_id="rcpt-empty-task",
            read_ack_id="ack-empty-task",
            delivery_id="dlv-empty",
            principal_id=p_cand1.principal_id,
        ),
        principal=p_cand1,
    )
    ev_reuse = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_reuse.valid_read_ack_count == 1
    assert ev_reuse.eligible is False

    # Add 4 more distinct ReadAcks on SAME repo-cand-1 and ONLY 2 distinct tasks (< 2 repos and < 3 tasks)
    for i in range(4):
        _record_delivery_usage(
            store,
            p_cand1,
            "repo-cand-1",
            var_b,
            event_id=f"u-lowdiv-{i}",
            task_id="task-dup-1" if i < 2 else "task-dup-2",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-lowdiv-{i}",
            read_ack_id=f"ack-lowdiv-{i}",
        )
    ev_lowdiv = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_lowdiv.valid_read_ack_count == 5
    assert ev_lowdiv.eligible is False

    # Add repo_y ReadAck with task_succeeded=False -> 2 repos, 6 acks, but success_rate < 1.0 (inferior!)
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        var_b,
        event_id="u-fail-y",
        task_id="task-y-fail",
        observed_at=store.now,
        has_read_ack=True,
        task_succeeded=False,
        served_receipt_id="sr-fail-y",
        read_ack_id="ack-fail-y",
    )
    ev_inf = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_inf.valid_read_ack_count == 6
    assert ev_inf.eligible is False
    assert ev_inf.reason == "inferior_success_rate"


def test_default_switch_isolates_acks_and_rates_to_exact_head_ref() -> None:
    """Lens 2, 6, 10 (F2): older surviving OWNER/ACTIVE revisions never donate ReadAcks or failures to head."""
    store, refs = build_repo_xy_batch_dataset()
    res_a1 = (SkillResource("SKILL.md", b"# Default A1\nOld.\n"),)
    res_a2 = (SkillResource("SKILL.md", b"# Default A2\nHead.\n"),)
    res_b1 = (SkillResource("SKILL.md", b"# Candidate B1\nOld.\n"),)
    res_b2 = (SkillResource("SKILL.md", b"# Candidate B2\nNew head.\n"),)
    var_a_v1 = SkillVersionRecord(
        ref=SkillRef("skill-head-a", 1, 1, compute_skill_version_digest("skill-head-a", res_a1)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-head",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a1,
        lineage=frozenset(),
    )
    var_a_v2 = replace(
        var_a_v1,
        ref=SkillRef("skill-head-a", 1, 2, compute_skill_version_digest("skill-head-a", res_a2)),
        resources=res_a2,
        parent_refs=(var_a_v1.ref,),
    )
    var_b_v1 = SkillVersionRecord(
        ref=SkillRef("skill-head-b", 1, 1, compute_skill_version_digest("skill-head-b", res_b1)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-head",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b1,
        lineage=frozenset(),
    )
    var_b_v2 = replace(
        var_b_v1,
        ref=SkillRef("skill-head-b", 1, 2, compute_skill_version_digest("skill-head-b", res_b2)),
        resources=res_b2,
        parent_refs=(var_b_v1.ref,),
    )
    p_a1 = Principal("p-a1-hd", refs.owner_id, "codex", "mac-a1-hd")
    p_b1 = Principal("p-b1-hd", refs.owner_id, "codex", "mac-b1-hd")
    p_b2 = Principal("p-b2-hd", refs.owner_id, "codex", "mac-b2-hd")
    store.register_repo(RepoPolicy("repo-a1", refs.owner_id), principals=(p_a1,))
    store.register_repo(RepoPolicy("repo-b1", refs.owner_id), principals=(p_b1,))
    store.register_repo(RepoPolicy("repo-b2", refs.owner_id), principals=(p_b2,))

    store.add_skill(var_a_v1, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b_v1, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-head", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-a1", "grp-head", var_a_v1.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-b1", "grp-head", var_b_v1.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-b2", "grp-head", var_b_v1.ref))

    # Surviving OWNER/ACTIVE var_b_v1 accumulates 5 succeeded ReadAcks across 2 repos before var_b_v2 supersedes it
    for i in range(5):
        _record_delivery_usage(
            store,
            p_b1 if i % 2 == 0 else p_b2,
            "repo-b1" if i % 2 == 0 else "repo-b2",
            var_b_v1,
            event_id=f"u-b1-{i}",
            task_id=f"task-b1-{i}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-b1-{i}",
            read_ack_id=f"ack-b1-{i}",
        )
    # Incumbent old revision accumulates 3 failed acks before var_a_v2 becomes head
    for j in range(3):
        _record_delivery_usage(
            store,
            p_a1,
            "repo-a1",
            var_a_v1,
            event_id=f"u-a1-fail-{j}",
            task_id=f"task-a1-fail-{j}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=False,
            served_receipt_id=f"sr-a1-fail-{j}",
            read_ack_id=f"ack-a1-fail-{j}",
        )
    store.add_skill(var_a_v2, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b_v2, set_project_head=False, set_owner_head=True)
    ev_same_epoch = store.evaluate_default_switch(refs.owner_id, "grp-head", "var-b", config=DefaultThresholdConfig())
    assert ev_same_epoch.valid_read_ack_count == 0
    assert ev_same_epoch.eligible is False

    # Post-restore surviving OWNER/ACTIVE v1/v2 vs epoch-2 v2 head: older acks do not cross into restored epoch head
    store.restore_epoch = 2
    var_b_ep2 = replace(
        var_b_v2,
        ref=SkillRef("skill-head-b", 2, 2, var_b_v2.ref.digest),
    )
    store.add_skill(var_b_ep2, set_project_head=False, set_owner_head=True)
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-b1", "grp-head", var_b_ep2.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-b2", "grp-head", var_b_ep2.ref))
    ev_post_restore = store.evaluate_default_switch(
        refs.owner_id, "grp-head", "var-b", config=DefaultThresholdConfig()
    )
    assert ev_post_restore.valid_read_ack_count == 0
    assert ev_post_restore.eligible is False

    # Incumbent isolation: var_a_v1 (surviving OWNER/ACTIVE) has 3 failures, incumbent head var_a_v2 is 2/2 (100%);
    # candidate head var_b_ep2 gets 5 succeeded + 1 failed (83.3%) -> must fail inferior_success_rate!
    for j in range(2):
        _record_delivery_usage(
            store,
            refs.principal_x,
            refs.repo_x,
            var_a_v2,
            event_id=f"u-a2-ok-{j}",
            task_id=f"task-a2-ok-{j}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-a2-ok-{j}",
            read_ack_id=f"ack-a2-ok-{j}",
        )
    for k in range(6):
        _record_delivery_usage(
            store,
            p_b1 if k % 2 == 0 else p_b2,
            "repo-b1" if k % 2 == 0 else "repo-b2",
            var_b_ep2,
            event_id=f"u-bep2-{k}",
            task_id=f"task-bep2-{k}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=k < 5,
            served_receipt_id=f"sr-bep2-{k}",
            read_ack_id=f"ack-bep2-{k}",
        )
    ev_rate = store.evaluate_default_switch(refs.owner_id, "grp-head", "var-b", config=DefaultThresholdConfig())
    assert ev_rate.valid_read_ack_count == 6
    assert ev_rate.eligible is False
    assert ev_rate.reason == "inferior_success_rate"

    # Round-3 F7: evaluate_default_switch also blocks unactivated script metadata
    store.skills[var_b_ep2.ref] = replace(
        var_b_ep2,
        resources=(replace(var_b_ep2.resources[0], executable=True),),
    )
    ev_exec = store.evaluate_default_switch(refs.owner_id, "grp-head", "var-b", config=DefaultThresholdConfig())
    assert ev_exec.eligible is False
    assert ev_exec.reason == "unactivated_scripted_resource"


@pytest.mark.parametrize(
    ("snippet", "expected_marker"),
    [
        (b"Do not run on mac-x.\n", "forbidden_identifier:mac-x"),
        (b"Principal p-x-claude created this.\n", "forbidden_identifier:p-x-claude"),
        (b"Store __LIVE_STORE_ID__ holds state.\n", "forbidden_identifier:__LIVE_STORE_ID__"),
        (b"Checkout chk-x-1 path.\n", "forbidden_identifier:chk-x-1"),
        (b"Cache dir /build-cache first.\n", "absolute_path"),
        (b"Cache `/build-cache` dir.\n", "absolute_path"),
        (b"Archive /2026 logs.\n", "absolute_path"),
        (b"Archive `/2026` logs.\n", "absolute_path"),
        (b"Release /2026.1 tag.\n", "absolute_path"),
        (b"Release `/2026.1` tag.\n", "absolute_path"),
        (b"Sync /donn\xc3\xa9es cache.\n", "absolute_path"),
        (b"Sync `/donn\xc3\xa9es` cache.\n", "absolute_path"),
        (b"Read /team/donn\xc3\xa9es/file.md.\n", "absolute_path"),
        (b"Sync /team/donn\xc3\xa9es/ dir.\n", "absolute_path"),
        (b"Sync `/team/donn\xc3\xa9es/` dir.\n", "absolute_path"),
        (b"Cache /builds/cache/ tmp.\n", "absolute_path"),
        (b"Cache `/builds/cache/` tmp.\n", "absolute_path"),
        (b"Open /d\xe1\xbb\xb1-\xc3\xa1n/notes.\n", "absolute_path"),
        (b"Key at /root/.ssh/id_ed25519.\n", "absolute_path"),
        (b"Dump /data/cache/items.json.\n", "absolute_path"),
        (b"Repo at /workspace/repo/main.py.\n", "absolute_path"),
        (b"Config /app/settings.yaml.\n", "absolute_path"),
        (b"Danger **/build-cache** here.\n", "absolute_path"),
        (b"Danger **/builds/cache/** here.\n", "absolute_path"),
        (b"Danger */2026.1* here.\n", "absolute_path"),
        (b"Danger */builds/cache/* here.\n", "absolute_path"),
        (b"Danger ~~/donn\xc3\xa9es~~ here.\n", "absolute_path"),
        (b"Danger ~~/builds/cache/~~ here.\n", "absolute_path"),
        (b"Danger </build-cache> here.\n", "absolute_path"),
        (b"Danger </builds/cache/> here.\n", "absolute_path"),
        (b"Cache /~~cache/file.md here.\n", "absolute_path"),
        (b"Strike ~~/~~cache/file.md~~ here.\n", "absolute_path"),
        (b"Tag <em>/builds/cache/</em> here.\n", "absolute_path"),
        (b"Strong **label: /build-cache** here.\n", "absolute_path"),
        (b"Danger ***/builds/cache/*** here.\n", "absolute_path"),
        (b"Danger ___/builds/cache/___ here.\n", "absolute_path"),
        (b"Danger _**/builds/cache/**_ here.\n", "absolute_path"),
        (b"Danger **_/builds/cache/_** here.\n", "absolute_path"),
        (b"Danger __/builds/cache/__ here.\n", "absolute_path"),
        (b"Nested **/builds/cache/ (see **the runbook**) first** here.\n", "absolute_path"),
        (b"Nested */builds/cache/ (see *the runbook*) first* here.\n", "absolute_path"),
        (b"Nested _**/builds/cache/ (see **the runbook**) first**_ here.\n", "absolute_path"),
        (b"# **/builds/cache/**\n", "absolute_path"),
        (b"- **/builds/cache/**\n", "absolute_path"),
        (b"- item\n  **/builds/cache/**\n", "absolute_path"),
        (b"**see\n/builds/cache/**\n", "absolute_path"),
        (b"<div><em>/builds/cache/</em></div>\n", "absolute_path"),
        (b"<div><span><em>**/builds/cache/**</em></span></div>\n", "absolute_path"),
        (b"<div><span><em><b>/builds/cache/</b></em></span></div>\n", "absolute_path"),
        (b"> **Read\n> /builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n> > /builds/cache/**\n", "absolute_path"),
        (b"> **Read\n/builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n> /builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n/builds/cache/**\n", "absolute_path"),
        (b"```text /builds/cache/\nx\n```\n", "absolute_path"),
        (b"~~~bash /builds/cache/\nx\n~~~\n", "absolute_path"),
        (b"```text **/builds/cache/**\nx\n```\n", "absolute_path"),
        (b"See **/builds/cache/**\n===\nnext\n", "absolute_path"),
        (b"See **/builds/cache/**\n---\nnext\n", "absolute_path"),
        (b"- a\n    - **/builds/cache/**\n", "absolute_path"),
        (b"<a href=/builds/cache/>docs</a>\n", "absolute_path"),
        (b'<a href="/builds/cache/">docs</a>\n', "absolute_path"),
        (b"<a href='/build-cache'>docs</a>\n", "absolute_path"),
        (b'<a title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"<a title='>' href='/build-cache'>docs</a>\n", "absolute_path"),
        (b'<a title="<" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"Check **a**<b>/builds/cache/</b>\n", "absolute_path"),
        (b"<em>a</em><b>/builds/cache/</b>\n", "absolute_path"),
        (b"**/builds/cache/**<em>next</em>\n", "absolute_path"),
        (b"<em>**/builds/cache/**</em>next\n", "absolute_path"),
        (b"<em>docs</em>**/builds/cache/**\n", "absolute_path"),
        (b"<em>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"<!--/builds/cache/-->\n", "absolute_path"),
        (b"<!-- /builds/cache/ -->\n", "absolute_path"),
        (b"<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\n", "absolute_path"),
        (
            (("**a " * 300) + "/builds/cache/" + (" b**" * 300) + "\n").encode("ascii"),
            "absolute_path",
        ),
        (b"<!--**/builds/cache/**-->\n", "absolute_path"),
        (b"<!--<em>/builds/cache/</em>-->\n", "absolute_path"),
        (b"<!--</builds/cache/>-->\n", "absolute_path"),
        (b"<!--_/builds/cache/_-->\n", "absolute_path"),
        (b"<!--~~/builds/cache/~~-->\n", "absolute_path"),
        (b"<!--<em>**/builds/cache/**</em>-->\n", "absolute_path"),
        (b"<!--**/etc/**-->\n", "absolute_path"),
        (b"<!--\n> **Read\n/builds/cache/**\n-->\n", "absolute_path"),
        (b'<a title="</builds/cache/>">docs</a>\n', "absolute_path"),
        (b'<a title="</etc>">docs</a>\n', "absolute_path"),
        (b'<a title="**/builds/cache/**">docs</a>\n', "absolute_path"),
        (b'<a title="<em>**/builds/cache/**</em>">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x> <b title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"<a title='x <b title='>' href=/builds/cache/>docs</a>\n", "absolute_path"),
        (b'<a title="x <b title = ">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href=/etc>docs</a>\n', "absolute_path"),
        (b"<input value=/etc/>docs\n", "absolute_path"),
        (b"See href=/builds/cache/>docs\n", "absolute_path"),
        (b"See href=/etc>docs\n", "absolute_path"),
        (b"See =/etc> here.\n", "absolute_path"),
        (b"```\n**Read\n/builds/cache/**\n```\n", "absolute_path"),
        (b"~~~\n**Read\n/builds/cache/**\n~~~\n", "absolute_path"),
        (b"```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n```\n", "absolute_path"),
        (b"- ```text /builds/cache/\n  rel\n  ```\n", "absolute_path"),
        (b"1. ~~~bash /builds/cache/\n   rel\n   ~~~\n", "absolute_path"),
        (b"- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n", "absolute_path"),
        (b"1. ~~~\n   **Read\n   ---\n   /builds/cache/**\n   ~~~\n", "absolute_path"),
        (b"> - ```\n>   **Read\n>   # heading\n>   /builds/cache/**\n>   ```\n", "absolute_path"),
        (b"  - > ~~~\n    > **Read\n    > - item\n    > /builds/cache/**\n    > ~~~\n", "absolute_path"),
        (b'<a title="x <b title=">" href="**/builds/cache/**">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href="</builds/cache/>">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\n', "absolute_path"),
        (b"Check **a**<em><b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"<em>a</em><em><b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"docs<br><b>/builds/cache/</b>\n", "absolute_path"),
        (b"docs<div><b>/builds/cache/</b></div>\n", "absolute_path"),
        (b"docs<em><br>/builds/cache/</em>\n", "absolute_path"),
        (b"docs<em> <b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"docs<span/><b>/builds/cache/</b>\n", "absolute_path"),
        (b"```\n**Read\n> ```\n/builds/cache/**\n```\n", "absolute_path"),
        (b"~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~\n", "absolute_path"),
        (b"> ```\n> **Read\n> > ```\n> /builds/cache/**\n> ```\n", "absolute_path"),
        (b"docs<em><br/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><br/>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"docs<em><hr>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"docs<em><div/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><div>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><span/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><div>clean</div>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><!--note-->/2026</em>(note)\n", "absolute_path"),
        (b"\n**Read\n\t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n\t===\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n \t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n  \t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n   \t***\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n \t# clean\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n  \t# clean\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n\t```\n/builds/cache/**\n", "absolute_path"),
        (b"\n\t**Read\n\t/builds/cache/**\n", "absolute_path"),
        (b"> **Read\n> \t\t---\n> /builds/cache/**\n", "absolute_path"),
        (b"- **Read\n  \t\t---\n  /builds/cache/**\n", "absolute_path"),
        (b"- > **Read\n  > \t\t---\n  > /builds/cache/**\n", "absolute_path"),
        (b"- item\n  \t**Read\n  \t/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n2. /builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n*   \n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n===\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n=\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n--\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n   ===\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n --\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n--   \n/builds/cache/**\n", "absolute_path"),
        (b"- **Read\n===\n/builds/cache/**\n", "absolute_path"),
        (b"- **Read\n--\n/builds/cache/**\n", "absolute_path"),
        (b"\n> - **Read\n> ===\n> /builds/cache/**\n", "absolute_path"),
        (b"\n> > **Read\n> --\n> /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    **Read\n    ===\n    /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    **Read\n    # clean\n    /builds/cache/**\n", "absolute_path"),
        (b"\n1.\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n> -\n> \n>     ```\n>     **Read\n>     ```\n>     /builds/cache/**\n", "absolute_path"),
        (b"\n-\n    \n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n- item\n\n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n- \n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n> 2. /builds/cache/**\n", "absolute_path"),
        (b"\n- **Read\n  2. /builds/cache/**\n", "absolute_path"),
        (b"\n1. **Read\n   2. /builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n*\n/builds/cache/**\n", "absolute_path"),
        (b"\n- **Read\n  *\n  /builds/cache/**\n", "absolute_path"),
        (b"See docs<menu>/2026</menu> here.\n", "absolute_path"),
        (b"See docs<menu>/builds/cache/</menu> here.\n", "absolute_path"),
        (b"See docs<em><menu>/2026</menu></em> here.\n", "absolute_path"),
        (b"See docs<em><menu>clean</menu>/2026</em> here.\n", "absolute_path"),
        (b"See docs<summary>/2026</summary> here.\n", "absolute_path"),
        (b"See docs<caption>/2026</caption> here.\n", "absolute_path"),
        (b"See docs<script>/2026</script> here.\n", "absolute_path"),
        (b"See docs<style>/2026</style> here.\n", "absolute_path"),
        (b"See docs<textarea>/2026</textarea> here.\n", "absolute_path"),
        (b"See docs<iframe>/2026</iframe> here.\n", "absolute_path"),
        (b"See docs<title>/2026</title> here.\n", "absolute_path"),
        (b"See docs<option>/2026</option> here.\n", "absolute_path"),
        (b"See docs<optgroup>/2026</optgroup> here.\n", "absolute_path"),
        (b"See docs<legend>/2026</legend> here.\n", "absolute_path"),
        (b"See docs<head>/2026</head> here.\n", "absolute_path"),
        (b"See docs<body>/2026</body> here.\n", "absolute_path"),
        (b"See docs<html>/2026</html> here.\n", "absolute_path"),
        (b"See docs<colgroup>/2026</colgroup> here.\n", "absolute_path"),
        (b"See docs<search>/2026</search> here.\n", "absolute_path"),
        (b"See docs<dir>/2026</dir> here.\n", "absolute_path"),
        (b"See docs<center>/2026</center> here.\n", "absolute_path"),
        (b"See docs<frameset>/2026</frameset> here.\n", "absolute_path"),
        (b"See docs<noframes>/2026</noframes> here.\n", "absolute_path"),
        (b"See docs<menuitem>/2026</menuitem> here.\n", "absolute_path"),
        (b"See docs<basefont>/2026</basefont> here.\n", "absolute_path"),
        (b"See docs<frame>/2026</frame> here.\n", "absolute_path"),
        (b"See docs<menu/>/2026 here.\n", "absolute_path"),
        (b"See docs<em><summary>clean</summary>/2026</em> here.\n", "absolute_path"),
        ("- **Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n\u0662) /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n\uff12. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n1\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("> **Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\n**Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\n\u0662. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        (b"\nSee **Read\n<span>\n/builds/cache/**\n</span>\n", "absolute_path"),
        (b"\nSee **Read\n</script>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n<br>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n<hgroup>\n/builds/cache/**\n</hgroup>\n", "absolute_path"),
        (b"\nSee **Read\n<!doctype html>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n\t<div>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **/file.md\n<script>\n> **Read\n/builds/cache/**\n</script>\n", "absolute_path"),
        (b"\nSee **/file.md\n<div>\n**/builds/cache/**\n</div>\n", "absolute_path"),
        (b"\n> <!--\n> > **Read\n> /builds/cache/**\n> -->\n", "absolute_path"),
        (b"\n<script>\n**Read\n\n/2026**\n</script>\n", "absolute_path"),
        (b"See </span/> here.\n", "absolute_path"),
        (b"See </DIV/> here.\n", "absolute_path"),
        (b"See </script /> here.\n", "absolute_path"),
        (b"See </span x=1> here.\n", "absolute_path"),
        ("See </span\u00a0> here.\n".encode("utf-8"), "absolute_path"),
        (b"See <span>a</span/> here.\n", "absolute_path"),
        (b"See <span>a</span x=1> here.\n", "absolute_path"),
        (b"See </span>/builds/cache/ here.\n", "absolute_path"),
        (b"See </span >/2026 here.\n", "absolute_path"),
        ("\nSee **Read\n\u2028\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n\u2029\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        (b"\nSee **Read\n\x0b\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n\x0c\n/builds/cache/**\n", "absolute_path"),
        ("\nSee **Read\n\x85\n/builds/cache/**\n".encode(), "absolute_path"),
        ("\n<div>\n\u2028\nSee **Read\n\u2028\n/builds/cache/**\n</div>\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n<\u017fcript>\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n<\u017fection>\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
    ],
)
def test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources(
    snippet: bytes, expected_marker: str
) -> None:
    """§8.7 (F4-F6/F8): forbidden IDs, numeric/backtick POSIX paths fail in batch and merge."""
    store, refs = build_repo_xy_batch_dataset()
    b_snip = snippet.replace(b"__LIVE_STORE_ID__", refs.store_id.encode("utf-8"))
    b_mark = expected_marker.replace("__LIVE_STORE_ID__", refs.store_id)
    bad_res = (
        refs.beta_v1.resources[0],
        SkillResource("checklist.md", refs.beta_v1.resources[1].content + b_snip),
        refs.beta_v1.resources[2],
    )
    bad_beta = replace(
        refs.beta_v1,
        ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_res)),
        resources=bad_res,
    )
    del store.skills[refs.beta_v1.ref]
    store.add_skill(bad_beta, set_project_head=True)
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta))
    rp_b = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before_b = store.capture_state(repo_principals=rp_b)
    with pytest.raises(BrainError) as batch_err:
        store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    assert batch_err.value.code is ErrorCode.INVALID_INPUT
    assert f"project_content_rejected:checklist.md:{b_mark}" in batch_err.value.message
    assert_promotion_state_unchanged(before_b, store.capture_state(repo_principals=rp_b))

    # Variant merge proposal also rejects the exact same forbidden snippet inside accompanying examples.md
    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    m_snip = snippet.replace(b"__LIVE_STORE_ID__", m_refs.store_id.encode("utf-8"))
    m_mark = expected_marker.replace("__LIVE_STORE_ID__", m_refs.store_id)
    rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    before_m = m_store.capture_state(repo_principals=rp_m)
    with pytest.raises(BrainError) as merge_err:
        m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id="merge-pc-1",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id="skill-deploy-pc",
            new_variant_id="var-pc",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean heading.\n"),
                SkillResource("examples.md", m_snip),
            ),
        )
    assert merge_err.value.code is ErrorCode.INVALID_INPUT
    assert f"project_content_rejected:examples.md:{m_mark}" in merge_err.value.message
    assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))


def _run_clean_content_through_gate(
    gate: Literal["batch", "merge", "default_switch"],
    body: bytes,
    suffix: str,
) -> None:
    """Verify clean skill resources commit successfully through the requested gate."""
    if gate == "batch":
        store, refs = build_repo_xy_batch_dataset()
        rel_res = (
            refs.beta_v1.resources[0],
            refs.beta_v1.resources[1],
            SkillResource("examples.md", body),
        )
        rel_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", rel_res)),
            resources=rel_res,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(rel_beta, set_project_head=True)
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, rel_beta))
        b_res = store.commit_batch_promotion(
            refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now
        )
        assert rel_beta.ref in b_res.promoted_refs
        return

    if gate == "merge":
        m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
        prop = m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id=f"merge-clean-{suffix}",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id=f"skill-deploy-{suffix}",
            new_variant_id=f"var-{suffix}",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean merged guide.\n"),
                SkillResource("examples.md", body),
            ),
        )
        m_sig, m_msg = _signed_merge(m_store, m_refs, prop)
        merged = m_store.approve_variant_merge(
            m_refs.operator_cli, prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
        )
        assert merged.scope is SkillScope.OWNER
        return

    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    d_res = (
        SkillResource("SKILL.md", b"# Clean Def Rel\nClean heading.\n"),
        SkillResource("examples.md", body),
    )
    cand_sid = f"skill-def-{suffix}"
    d_cand = SkillVersionRecord(
        ref=SkillRef(cand_sid, 1, 1, compute_skill_version_digest(cand_sid, d_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id=f"var-{suffix}",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=d_res,
        lineage=frozenset(),
    )
    d_store.add_skill(d_cand, set_project_head=False, set_owner_head=True)
    p_c1 = d_store.registered_principals["p-cand-1"]
    p_c2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", d_cand.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", d_cand.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            d_store,
            p_c1 if idx % 2 == 0 else p_c2,
            "repo-cand-1" if idx % 2 == 0 else "repo-cand-2",
            d_cand,
            event_id=f"u-clean-{suffix}-{idx}",
            task_id=f"task-clean-{suffix}-{idx}",
            observed_at=d_store.now,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=f"ack-clean-{suffix}-{idx}",
        )
    d_ev = d_store.evaluate_default_switch(
        d_refs.owner_id, "grp-def", f"var-{suffix}", config=DefaultThresholdConfig()
    )
    assert d_ev.eligible is True and d_ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, d_ev.proposal)
    assert (
        d_store.apply_default_switch(
            d_refs.operator_cli, d_ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
        == f"var-{suffix}"
    )


def test_project_content_gate_allows_clean_relative_paths() -> None:
    """Round-4/5 F3-F4 positive twin: clean relative/Unicode/ratio prose passes batch and merge."""
    rel_body = (
        b"See docs/runbook.md, notes/checklist.md, builds/cache/, my_dir_/file.md, **builds/cache/**, "
        b"docs/**/file.md, assets/*/logo.png, *italic/rel/path*, _italic/rel/path_, <rel/path>, "
        b"~~docs/runbook.md~~, <em>fast</em>, <code>rel/path</code>, "
        b"Check **/file.md and **the runbook** first, Check */file.md and *the runbook* first, "
        b"Check ~~/file.md and ~~the runbook~~ first, Check _/file.md and _the runbook_ first, "
        b"Check ***/file.md and ***the runbook*** first, Check ___/file.md and ___the runbook___ first.\n\n"
        b"Check **/file.md\n\nThen match docs/**\n\nCheck **/file.md\r\n\r\nThen **match** docs/**\n\n"
        b"# Heading **/file.md\nThen **the runbook** first\n\n"
        b"- item 1 **/file.md\n- item 2 **the runbook** first\n\n"
        b"1. first **/file.md\n2. second **the runbook** first\n\n"
        b"> quote **/file.md\n\n> **the runbook**\n\n"
        b"<div><em>fast</em></div>, <code>**rel/path**</code>, "
        b"<a><b><c><d><e><f>docs/runbook.md</f></e></d></c></b></a>, "
        + ("**a " * 300).encode("ascii")
        + b"docs/runbook.md"
        + (" b**" * 300).encode("ascii")
        + b", "
        + ("Check */rel/path _rel/path ~rel/path " * 200).encode("ascii")
        + b"notes/donn\xc3\xa9es/, "
        b"notes/donn\xc3\xa9es/r\xc3\xa9sum\xc3\xa9.md, v2.1, ratio 1/2.5.\n"
    )
    for gate in ("batch", "merge", "default_switch"):
        _run_clean_content_through_gate(gate, rel_body, "rel")
    for clean_block in (
        b"Check **/file.md\n\nThen match docs/**\n",
        b"Check **/file.md\r\n\r\nThen **match** docs/**\n",
        b"# Heading **/file.md\nThen **the runbook** first\n",
        b"- item 1 **/file.md\n- item 2 **the runbook** first\n",
        b"1. first **/file.md\n2. second **the runbook** first\n",
        b"> quote **/file.md\n\n> **the runbook**\n",
        b"<a><b><c><d><e><f>docs/runbook.md</f></e></d></c></b></a>\n",
        (("**a " * 300) + "docs/runbook.md" + (" b**" * 300) + "\n").encode("ascii"),
        ("Check */rel/path _rel/path ~rel/path " * 400).encode("ascii"),
    ):
        assert check_project_content((SkillResource("SKILL.md", clean_block),)) == ()
    assert _sp4_fixtures._iter_inline_blocks("<script>\na\n</\u017fcript>\n\nb\n</script>\n") == [
        "<script>\na\n</\u017fcript>\n\nb\n</script>"
    ]
    assert _has_abs_posix_path("See </span\r> here.") is False
    assert _has_abs_posix_path("See </span\x0c> here.") is False


@pytest.mark.parametrize("gate", ("batch", "merge", "default_switch"))
@pytest.mark.parametrize(
    ("case_id", "snippet"),
    [
        pytest.param(
            "blockquote_depth_change",
            b"> quote 1 **/file.md\n> > quote 2 **the runbook**\n\n> quote 1 **/file.md\n> > quote 2 docs/**\n",
            id="blockquote_depth_change",
        ),
        pytest.param(
            "blockquote_nested_list",
            b"> - **/file.md\n> - docs/**\n\n> > quote 2 **/file.md\n> - docs/**\n",
            id="blockquote_nested_list",
        ),
        pytest.param(
            "fence_info_isolated",
            b"```text **/file.md\nline\n```\n\ndocs/**\n\n~~~text **/file.md\nline\n~~~\n\ndocs/**\n",
            id="fence_info_isolated",
        ),
        pytest.param(
            "indented_list_siblings",
            b"- a\n    - **/file.md\n    - docs/**\n\n    - **/file.md\n  - docs/**\n",
            id="indented_list_siblings",
        ),
        pytest.param(
            "setext_headings",
            b"H1\n===\n**/file.md\nSub\n===\ndocs/**\n\nH2\n---\n**/file.md\nSub2\n---\ndocs/**\n",
            id="setext_headings",
        ),
        pytest.param(
            "inline_html_zero_space",
            (
                b"<em>docs</em>/runbook.md, docs<em>/runbook.md</em>, **docs**/runbook.md, "
                b"<code>my</code>/rel/path, <em>**docs**</em>/runbook.md\n"
            ),
            id="inline_html_zero_space",
        ),
        pytest.param(
            "html_quoted_gt_and_void_tags",
            (
                b'<a title=">" href=docs/guide/>docs</a>\n\n'
                b'<a title="> <b>">docs</a><em><c><d><e><f><g>docs/runbook.md</g></f></e></d></c></em>\n\n'
                b"<area> <base> <br> <col> <embed> <hr> <img> <input> <link> <meta> "
                b"<param> <source> <track> <wbr> docs/runbook.md\n\n"
                + (b"<input type=text>" * 7)
                + b"\n"
            ),
            id="html_quoted_gt_and_void_tags",
        ),
        pytest.param(
            "linear_scale_3000_tags",
            ("<em>fast</em> " * 3000).encode("ascii") + b"docs/runbook.md\n",
            id="linear_scale_3000_tags",
        ),
        pytest.param(
            "comment_and_attr_clean_wrappers",
            (
                b"<!-- docs/runbook.md -->\n"
                b"<!-- <em>docs</em>/runbook.md -->\n"
                b"<!-- **builds/cache/** -->\n"
                b'<a title="builds/cache/">docs</a>\n'
                b'<a title="docs/**/file.md" alt="**the runbook**">docs</a>\n'
                b"<a href=docs/guide/>docs</a>\n"
            ),
            id="comment_and_attr_clean_wrappers",
        ),
        pytest.param(
            "angle_gt_and_quote_clean",
            (
                b"See docs/runbook.md> next, <rel/path>, <em>docs</em>/runbook.md, "
                b'<a title="use <b>" alt="x=" href=docs/guide/>docs</a>, '
                b'<a title="example <b attr=">docs</a>, '
                b"<a title='example <b attr='>docs</a>, "
                b'<a title="example <b attr=" alt="x=">docs</a>, '
                b'Click <a title="example <b attr=">see "docs"</a>, and '
                b'<a title="x <img title=">" src=docs/rel/></a>'
                b"<b><c><d><e><f><g>docs/runbook.md</g></f></e></d></c></b>\n"
            ),
            id="angle_gt_and_quote_clean",
        ),
        pytest.param(
            "nested_inline_html_and_list_fence_clean",
            (
                b"docs<em><strong>/runbook.md</strong></em>\n"
                b"docs<span><em><strong>/runbook.md</strong></em></span>\n"
                b"**docs<em><strong>/runbook.md</strong></em>**\n"
                b"docs<b></b>/runbook.md\n"
                b"docs/<br/>runbook.md\n"
                b"<em>docs</em><br/><em>sub/runbook.md</em>\n\n"
                b"- ```text docs/guide.md\n  Check **/file.md\n\n  Then match docs/**\n  ```\n\n"
                b"  - ~~~\n    rel/path\n    ~~~\n# Check **/file.md\nThen the runbook** first\n\n"
                b"```\nCheck **/file.md\n\nThen match docs/**\n```\n"
            ),
            id="nested_inline_html_and_list_fence_clean",
        ),
        pytest.param(
            "list_fence_dedent_continuation_and_nested_void_clean",
            (
                b"- item\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"- item\n    ~~~\n    **/file.md\n    ~~~\n    docs/**\n\n"
                b"- ```\n  code\n# **/file.md\ndocs/**\n\n"
                b"- ~~~\n  code\n# **/file.md\ndocs/**\n\n"
                b"> - item\n>     ```\n>     **/file.md\n>     ```\n>     docs/**\n\n"
                b"> - ```\n>   code\n> # **/file.md\n> docs/**\n\n"
                b"docs<em><br/>rel/path</em>\n"
                b"docs<em><hr/>rel/path</em>\n"
                b"docs<em><div>rel/path</div></em>\n"
                b"docs<em><span/>rel/path</em>\n"
            ),
            id="list_fence_dedent_continuation_and_nested_void_clean",
        ),
        pytest.param(
            "container_exit_and_tab_stop_clean",
            (
                b"- > ```\n  > code\n> # **/file.md\n> docs/**\n\n"
                b"- item\n  > ```\n  > code\n> # **/file.md\n> docs/**\n\n"
                b"1. > ```\n   > code\n> # **/file.md\n> docs/**\n\n"
                b"> - > ```\n>   > code\n> > # **/file.md\n> > docs/**\n\n"
                b"> - ```\n>   code\n> - # **/file.md\n> docs/**\n\n"
                b"  - > ~~~\n  > code\n  > - # **/file.md\n  > docs/**\n\n"
                # Post-blank genuine indented code block (in_paragraph=False) followed by ATX dedent
                b"- item\n\n  \t\t```\n  # **/file.md\n  docs/**\n\n"
                # Active-paragraph continuation with >=4 visual cols (in_paragraph=True keeps item paragraph open)
                b"- item\n  \t\t```\n  # **/file.md\n  docs/**\n\n"
                b"- item\n \t\t```\n  # **/file.md\n  docs/**\n\n"
                b"1. item\n\t\t```\n   # **/file.md\n   docs/**\n\n"
                b"- item\n    \t```\n  # **/file.md\n  docs/**\n\n"
                b"\t```\n# **/file.md\ndocs/**\n\n"
                b" \t```\n# **/file.md\ndocs/**\n\n"
                b"  \t```\n# **/file.md\ndocs/**\n\n"
                b"   \t```\n# **/file.md\ndocs/**\n\n"
                b"> \t\t```\n> # **/file.md\n> docs/**\n\n"
                b"-\t\t```\n  # **/file.md\n  docs/**\n\n"
                b"1.\t\t```\n   # **/file.md\n   docs/**\n\n"
                b"> \t```\n> **/file.md\n> ```\n# **/file.md\ndocs/**\n\n"
                b"- item\n\t```\n\t**/file.md\n\t```\n\tdocs/**\n\n"
                b"1. item\n \t```\n   **/file.md\n   ```\n   docs/**\n\n"
                b"- See **/file.md\n  \t---\n  docs/**\n\n"
                b"> See **/file.md\n> \t---\n> docs/**\n"
            ),
            id="container_exit_and_tab_stop_clean",
        ),
        pytest.param(
            "lazy_hr_matched_setext_and_empty_list_clean",
            (
                b"> See **/file.md\n---\ndocs/**\n\n"
                b"- See **/file.md\n***\ndocs/**\n\n"
                b"> > See **/file.md\n> ___\n> docs/**\n\n"
                b"> See **/file.md\n> ===\n> docs/**\n\n"
                b"- See **/file.md\n  ===\n  docs/**\n\n"
                b"> See **/file.md\nlazy line\n> ===\n> docs/**\n\n"
                b"-\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"1.\n     ```\n     **/file.md\n     ```\n     docs/**\n\n"
                b"- item\n\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"- -\n\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"-\n  # h1\n\n    ```\n    **/file.md\n    ```\n    docs/**\n"
            ),
            id="lazy_hr_matched_setext_and_empty_list_clean",
        ),
        pytest.param(
            "ordered_and_empty_list_sibling_exit_clean",
            (
                b"1. See **/file.md\n2. docs/**\n\n"
                b"1) See **/file.md\n2) docs/**\n\n"
                b"2. See **/file.md\n3. docs/**\n\n"
                b"1. See **/file.md\n2) docs/**\n\n"
                b"1. See **/file.md\n2.\n3. docs/**\n\n"
                b"> 1. See **/file.md\n> 2. docs/**\n\n"
                b"1. > See **/file.md\n2. docs/**\n\n"
                b"1. See **/file.md\n-\ndocs/**\n\n"
                b"- See **/file.md\n2. docs/**\n\n"
                b"- See **/file.md\n*\ndocs/**\n\n"
                b"> 1. See **/file.md\n2. docs/**\n\n"
                b"1. outer\n   - See **/file.md\n2. docs/**\n\n"
                b"> See **/file.md\n2. docs/**\n\n"
                b"> See **/file.md\n*\ndocs/**\n\n"
                b"1. item\n   > See **/file.md\n   2. docs/**\n\n"
                b"- 1. See **/file.md\n   2. docs/**\n\n"
                b"> - See **/file.md\n> 2. docs/**\n\n"
                b"1. See **/file.md\n*\ndocs/**\n\n"
                b"1. See **/file.md\n+\ndocs/**\n\n"
                b"1. See **/file.md\n2.   \n3. docs/**\n\n"
                b"1. See **/file.md\n1.\ndocs/**\n"
            ),
            id="ordered_and_empty_list_sibling_exit_clean",
        ),
        pytest.param(
            "html_block_type1_type6_relative_clean",
            (
                b"See docs<menu>rel/path</menu> here.\n"
                b"See docs<summary>rel/path</summary> here.\n"
                b"See docs<caption>rel/path</caption> here.\n"
                b"See docs<script>rel/path</script> here.\n"
                b"See docs<style>rel/path</style> here.\n"
                b"See docs<textarea>rel/path</textarea> here.\n"
                b"See docs<iframe>rel/path</iframe> here.\n"
                b"See docs<title>rel/path</title> here.\n"
                b"See docs<option>rel/path</option> here.\n"
                b"See docs<search>rel/path</search> here.\n"
                b"See docs<basefont>rel/path</basefont> here.\n"
                b"See docs<frame>rel/path</frame> here.\n"
            ),
            id="html_block_type1_type6_relative_clean",
        ),
        pytest.param(
            "html_block_interrupts_paragraph_clean",
            (
                b"See **/file.md\n<menu>\ndocs/**\n</menu>\n\n"
                b"See **/file.md\n<script>\n> x\n```\n</script>\ndocs/**\n\n"
                b"See **/file.md\n<script>a</script>\ndocs/**\n\n"
                b"See **/file.md\n<pre>x</pre>\ndocs/**\n\n"
                b"See **/file.md\n<div>\ndocs/**\n</div>\n\n"
                b"See **/file.md\n   <div>\ndocs/**\n\n**a**\n\n"
                b"See **/file.md\n</div>\ndocs/**\n\n"
                b"> See **/file.md\n> <div>\n> docs/**\n> </div>\n\n"
                b"> See **/file.md\n<div>\ndocs/**\n\n"
                b"- See **/file.md\n  <div>\n  docs/**\n\n"
                b"- See **/file.md\n<div>\ndocs/**\n\n"
                b"- a\n  \t<div>\n  docs/**\n\n"
                b"See **/file.md\n<!-- **Read -->\n**next**\n\n"
                b"See **/file.md\n<!--\ndocs/**\n-->\n\n"
                b"See **/file.md\n<?php\ndocs/**\n?>\n\n"
                b"See **/file.md\n<!DOCTYPE html>\ndocs/**\n\n"
                b"See **/file.md\n<![CDATA[\ndocs/**\n]]>\n\n"
                b"See **/file.md\n<STYLE>\na {}\n</STYLE>\ndocs/**\n\n"
                b"See **/file.md\n<textarea>x</textarea>\ndocs/**\n\n"
                b"<div>\n**/file.md\n\ndocs/**\n\n"
                b"<span>\n**/file.md\n\n</span>\ndocs/**\n\n"
                b"See </span > here.\n\n"
                b"See </span\t> here.\n\n"
                b"See </span\n> here.\n\n"
                b"See </span\x0c> here.\n\n"
                b"See **/file.md\r\rdocs/**\r\r"
                b"See **/file.md\r\n\r\ndocs/**\r\n\r\n"
                + "<div>\n\u2028\nSee **/file.md\n\ndocs/**\n</div>\n".encode("utf-8")
            ),
            id="html_block_interrupts_paragraph_clean",
        ),
    ],
)
def test_project_content_gate_allows_markdown_and_html_clean_blocks(
    gate: Literal["batch", "merge", "default_switch"],
    case_id: str,
    snippet: bytes,
) -> None:
    """Round-12/13 positive twins: each block/HTML structural case passes every promotion gate independently."""
    _run_clean_content_through_gate(gate, snippet, case_id)
    assert check_project_content((SkillResource("SKILL.md", snippet),)) == ()


@pytest.mark.parametrize(
    ("label", "payload", "expected"),
    [
        pytest.param(
            "hr_nonmatching", ("***" + (" " * 12000) + "x\n").encode("ascii"), (), id="hr_nonmatching"
        ),
        pytest.param(
            "dash_nonmatching", ("---" + (" " * 12000) + "x\n").encode("ascii"), (), id="dash_nonmatching"
        ),
        pytest.param(
            "html_unclosed_nonmatching",
            ("<a " + (" " * 12000) + "x\n").encode("ascii"),
            (),
            id="html_unclosed_nonmatching",
        ),
        pytest.param(
            "html_unclosed_with_later_tag",
            ("<a " + (" " * 12000) + "x <b>y</b>\n").encode("ascii"),
            (),
            id="html_unclosed_with_later_tag",
        ),
        pytest.param(
            "angle_repeated_unclosed", ("</x " * 4000 + "\n").encode("ascii"), (), id="angle_repeated_unclosed"
        ),
        pytest.param("hr_matching", ("***" + (" " * 12000) + "\n").encode("ascii"), (), id="hr_matching"),
        pytest.param("html_matching", ("<a" + (" " * 12000) + ">docs</a>\n").encode("ascii"), (), id="html_matching"),
        pytest.param(
            "inline_3000_tags", (("<em>fast</em> " * 3000) + "\n").encode("ascii"), (), id="inline_3000_tags"
        ),
        pytest.param(
            "comment_unclosed_with_gt",
            (("<!--" * 15000) + ">\n").encode("ascii"),
            (),
            id="comment_unclosed_with_gt",
        ),
        pytest.param(
            "comment_early_close_then_unclosed",
            ("<!--ok-->" + ("<!--" * 14997) + ">\n").encode("ascii"),
            (),
            id="comment_early_close_then_unclosed",
        ),
        pytest.param(
            "comment_closed_at_end",
            (("<!--" * 15000) + "-->\n").encode("ascii"),
            (),
            id="comment_closed_at_end",
        ),
        pytest.param(
            "angle_numeric_unclosed_with_gt",
            (("<1" * 28000) + ">\n").encode("ascii"),
            (),
            id="angle_numeric_unclosed_with_gt",
        ),
        pytest.param(
            "html_attr_unclosed_with_gt",
            (("<a " * 20000) + ">\n").encode("ascii"),
            (),
            id="html_attr_unclosed_with_gt",
        ),
        pytest.param(
            "html_unclosed_quote_cross_tag",
            ('<a title="' + ("<b " * 19000) + '=">\n').encode("ascii"),
            (),
            id="html_unclosed_quote_cross_tag",
        ),
        pytest.param(
            "html_2000_quoted_attrs",
            (('<a title="rel/path">ok</a> ' * 2000) + "\n").encode("ascii"),
            (),
            id="html_2000_quoted_attrs",
        ),
        pytest.param(
            "list_quote_prefix_stress",
            ((("- > " * 4000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="list_quote_prefix_stress",
        ),
        pytest.param(
            "repeated_empty_inline_tags_stress",
            (("<b></b>" * 4000) + "docs/runbook.md\n").encode("ascii"),
            (),
            id="repeated_empty_inline_tags_stress",
        ),
        pytest.param(
            "nested_list_depth2000_continuation_stress",
            ((("- " * 2000) + "x\n" + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth2000_continuation_stress",
        ),
        pytest.param(
            "nested_list_depth2000_blank_lines_stress",
            ((("- " * 2000) + "x\n" + ("\n" * 2000) + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth2000_blank_lines_stress",
        ),
        pytest.param(
            "nested_list_depth2000_fence_stress",
            (
                ("- " * 2000)
                + "```\n"
                + ("\n" * 2000)
                + ("  " * 2000)
                + "docs/runbook.md\n"
                + ("  " * 2000)
                + "```\n"
            ).encode("ascii"),
            (),
            id="nested_list_depth2000_fence_stress",
        ),
        pytest.param(
            "nested_list_depth1000_tab_quote_stress",
            ((("- > " * 1000) + "x\n" + ("\t> " * 1000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth1000_tab_quote_stress",
        ),
        pytest.param(
            "html_block_type1_unclosed_stress",
            (("See **ok\n<script>\n" + ("x " * 10000) + "\n").encode("ascii")),
            (),
            id="html_block_type1_unclosed_stress",
        ),
        pytest.param(
            "html_block_type2_repeated_stress",
            ((("<!--ok-->\n" * 4000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="html_block_type2_repeated_stress",
        ),
        pytest.param(
            "html_block_depth2000_nested_list_stress",
            ((("- " * 2000) + "x\n" + ("  " * 2000) + "<div>\n" + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="html_block_depth2000_nested_list_stress",
        ),
    ],
)
def test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs(
    label: str,
    payload: bytes,
    expected: tuple[str, ...],
) -> None:
    """Round-13 Imp #4: matching and nonmatching Setext/HR and HTML inputs run in strict O(N) time."""
    started = time.perf_counter()
    got = check_project_content((SkillResource("SKILL.md", payload),))
    elapsed = time.perf_counter() - started
    assert got == expected, f"{label}: unexpected hits {got!r}"
    assert elapsed < 0.25, f"{label}: non-linear scan took {elapsed:.3f}s"


@pytest.mark.parametrize(
    ("label", "n_small", "n_large", "factory", "expected"),
    [
        pytest.param(
            "comment_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<!--" + ("x" * 180)) * n + ">",
            False,
            id="comment_unclosed_with_gt",
        ),
        pytest.param(
            "comment_early_close_then_unclosed",
            2000,
            20000,
            lambda n: "<!--ok-->" + ("<!--" + ("x" * 180)) * n + ">",
            False,
            id="comment_early_close_then_unclosed",
        ),
        pytest.param(
            "angle_numeric_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<1" + ("x" * 180)) * n + ">",
            False,
            id="angle_numeric_unclosed_with_gt",
        ),
        pytest.param(
            "html_attr_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<a " + ("x" * 180)) * n + ">",
            False,
            id="html_attr_unclosed_with_gt",
        ),
        pytest.param(
            "nested_list_depth_continuation_scaling",
            300,
            5000,
            lambda n: ("- " * n) + "x\n" + (("  " * n) + "docs/runbook.md\n") * 5,
            False,
            id="nested_list_depth_continuation_scaling",
        ),
        pytest.param(
            "close_tag_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</a " + ("x" * 180)) * n + ">",
            True,
            id="close_tag_unclosed_with_gt",
        ),
        pytest.param(
            "close_tag_nbsp_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</span\u00a0" + ("x" * 180)) * n + ">",
            True,
            id="close_tag_nbsp_unclosed_with_gt",
        ),
        pytest.param(
            "close_tag_whitespace_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</span " + (" " * 180)) * n + ">",
            False,
            id="close_tag_whitespace_unclosed_with_gt",
        ),
    ],
)
def test_project_content_gate_linear_scaling_ratio_on_large_html_inputs(
    label: str,
    n_small: int,
    n_large: int,
    factory: Any,
    expected: bool,
) -> None:
    """Round-14/22 Imp #3/#1: unclosed HTML comment, open/close tag, and angle scans scale strictly O(N)."""
    small_payload = factory(n_small)
    large_payload = factory(n_large)
    t_small_start = time.perf_counter()
    assert _has_abs_posix_path(small_payload) is expected
    dt_small = time.perf_counter() - t_small_start

    t_large_start = time.perf_counter()
    assert _has_abs_posix_path(large_payload) is expected
    dt_large = time.perf_counter() - t_large_start

    scale = n_large / n_small
    assert dt_large < 0.70, f"{label}: O(N) large payload took {dt_large:.3f}s"
    assert dt_large <= max(dt_small, 0.03) * (scale * 1.8), (
        f"{label}: superlinear scaling small={dt_small:.4f}s large={dt_large:.4f}s scale={scale:.1f}x"
    )


@pytest.mark.parametrize("gate", ("approve_merge", "apply_default_switch"))
@pytest.mark.parametrize(
    ("case_id", "ex_body"),
    [
        ("backtick_root", b"Cache `/build-cache` logs.\n"),
        ("backtick_dotted_numeric", b"Release `/2026.1` tag.\n"),
        ("bold_multi_trailing", b"Danger **/builds/cache/** here.\n"),
        ("italic_dotted_numeric", b"Danger */2026.1* here.\n"),
        ("strike_tilde", b"Strike ~~/~~cache/file.md~~ here.\n"),
        ("angle_multi_trailing", b"Danger </builds/cache/> here.\n"),
        ("tilde_seg_path", b"Cache /~~cache/file.md here.\n"),
        ("backtick_unicode", b"Sync `/donn\xc3\xa9es` cache.\n"),
        ("wrap_triple_star", b"Danger ***/builds/cache/*** here.\n"),
        ("wrap_triple_under", b"Danger ___/builds/cache/___ here.\n"),
        ("wrap_under_star", b"Danger _**/builds/cache/**_ here.\n"),
        ("wrap_nested_bold", b"Nested **/builds/cache/ (see **the runbook**) first** here.\n"),
        ("wrap_div_em", b"<div><em>/builds/cache/</em></div>\n"),
        ("wrap_heading", b"# **/builds/cache/**\n"),
        ("wrap_blockquote_same_depth", b"> **Read\n> /builds/cache/**\n"),
        ("wrap_blockquote_lazy", b"> **Read\n/builds/cache/**\n"),
        ("wrap_fence_info", b"```text /builds/cache/\nx\n```\n"),
        ("wrap_href_unquoted", b"<a href=/builds/cache/>docs</a>\n"),
        ("wrap_attr_quoted_gt", b'<a title=">" href=/builds/cache/>docs</a>\n'),
        ("wrap_bold_before_em", b"**/builds/cache/**<em>next</em>\n"),
        ("wrap_deep_bold", (("**a " * 200) + "/builds/cache/" + (" b**" * 200) + "\n").encode("ascii")),
        ("wrap_comment_md", b"<!--**/builds/cache/**-->\n"),
        ("wrap_attr_angle", b'<a title="</builds/cache/>">docs</a>\n'),
        ("wrap_unclosed_quote_tag", b'<a title="x <b title=">" href=/builds/cache/>docs</a>\n'),
        ("wrap_unquoted_gt", b"See href=/builds/cache/>docs\n"),
        ("wrap_fence_multiline", b"```\n**Read\n/builds/cache/**\n```\n"),
        ("wrap_list_fence_info", b"- ```text /builds/cache/\n  rel\n  ```\n"),
        ("wrap_list_fence_multiline", b"- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n"),
        ("wrap_mixed_nested_inline", b"Check **a**<em><b>/builds/cache/</b></em>\n"),
        ("wrap_fence_literal_gt", b"```\n**Read\n> ```\n/builds/cache/**\n```\n"),
        ("wrap_nested_void_root", b"docs<em><br/>/2026</em>(note)\n"),
        ("wrap_nested_void_trailing", b"docs<em><br/>/builds/cache/</em>(note)\n"),
        ("wrap_close_block_root", b"docs<em><div>clean</div>/2026</em>(note)\n"),
        ("wrap_tab_setext_paragraph", b"**Read\n\t---\n/builds/cache/**\n"),
        ("wrap_tab_atx_paragraph", b"**Read\n \t# clean\n/builds/cache/**\n"),
        ("wrap_list_quote_4sp_fence", b"  - > ~~~\n    > **Read\n    > - item\n    > /builds/cache/**\n    > ~~~\n"),
        ("wrap_lazy_quote_setext", b"> **Read\n===\n/builds/cache/**\n"),
        ("wrap_lazy_list_setext", b"- **Read\n--\n/builds/cache/**\n"),
        ("wrap_empty_list_blank_fence", b"-\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n"),
        ("wrap_nested_empty_list_blank_fence", b"- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n"),
        ("wrap_same_list_ord_interrupt", b"\n1. **Read\n   2. /builds/cache/**\n"),
        ("wrap_same_quote_empty_star_interrupt", b"\n> **Read\n> *\n> /builds/cache/**\n"),
        ("wrap_block_menu_tag", b"See docs<menu>/2026</menu> here.\n"),
        ("wrap_block_summary_nested_em", b"See docs<em><summary>/2026</summary></em> here.\n"),
        ("wrap_block_script_tag", b"See docs<script>/2026</script> here.\n"),
        ("wrap_unicode_ord_dot_list", "- **Read\n\u0662. /builds/cache/**\n".encode("utf-8")),
        ("wrap_unicode_ord_paren_quote", "> **Read\n\uff12) /builds/cache/**\n".encode("utf-8")),
        (
            "wrap_unicode_ord_indented_fence",
            "\u0662. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n".encode("utf-8"),
        ),
        ("wrap_type7_span_in_paragraph", b"See **Read\n<span>\n/builds/cache/**\n</span>\n"),
        ("wrap_malformed_close_slash", b"See </span/> here.\n"),
        ("wrap_malformed_close_attr", b"See </span x=1> here.\n"),
        ("wrap_unicode_line_sep_para", "See **Read\n\u2028\n/builds/cache/**\n".encode("utf-8")),
        ("wrap_unicode_long_s_script", "See **Read\n<\u017fcript>\n/builds/cache/**\n".encode("utf-8")),
    ],
)
def test_approve_merge_and_default_switch_block_numeric_and_backtick_paths(
    gate: Literal["approve_merge", "apply_default_switch"],
    case_id: str,
    ex_body: bytes,
) -> None:
    """Round-4/13 F4: approve_variant_merge & apply_default_switch isolate and reject every wrapper class."""
    if gate == "approve_merge":
        m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
        prop = m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id=f"merge-path-{case_id}",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id=f"skill-deploy-{case_id}",
            new_variant_id=f"var-{case_id}",
            merged_resources=(SkillResource("SKILL.md", b"# Deploy\nClean draft.\n"),),
        )
        bad_merged = (
            SkillResource("SKILL.md", b"# Deploy\nClean draft.\n"),
            SkillResource("examples.md", ex_body),
        )
        tampered_prop = replace(
            prop,
            merged_resources=bad_merged,
            closure_resource_digests=tuple(r.to_resource_digest() for r in sorted(bad_merged, key=lambda x: x.name)),
            merged_ref_digest=compute_skill_version_digest(prop.new_skill_id, bad_merged),
        )
        m_store.merge_proposals[prop.proposal_id] = tampered_prop
        m_sig, m_msg = _signed_merge(m_store, m_refs, tampered_prop)
        rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
        before_m = m_store.capture_state(repo_principals=rp_m)
        with pytest.raises(BrainError) as m_err:
            m_store.approve_variant_merge(
                m_refs.operator_cli, tampered_prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
            )
        assert m_err.value.code is ErrorCode.INVALID_INPUT
        assert "project_content_rejected:examples.md:absolute_path" in m_err.value.message
        assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))
        return

    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    cand_res = (
        SkillResource("SKILL.md", b"# Candidate Path\nClean.\n"),
        SkillResource("examples.md", ex_body),
    )
    cand_sid = f"skill-def-{case_id}"
    cand_rec = SkillVersionRecord(
        ref=SkillRef(cand_sid, 1, 1, compute_skill_version_digest(cand_sid, cand_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id=f"var-{case_id}",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=cand_res,
        lineage=frozenset(),
    )
    d_store.add_skill(cand_rec, set_project_head=False, set_owner_head=True)
    p_cand1 = d_store.registered_principals["p-cand-1"]
    p_cand2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", cand_rec.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", cand_rec.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            d_store,
            p_cand1 if idx % 2 == 0 else p_cand2,
            "repo-cand-1" if idx % 2 == 0 else "repo-cand-2",
            cand_rec,
            event_id=f"u-path-{case_id}-{idx}",
            task_id=f"task-path-{case_id}-{idx}",
            observed_at=d_store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-path-{case_id}-{idx}",
            read_ack_id=f"ack-path-{case_id}-{idx}",
        )
    ev = d_store.evaluate_default_switch(
        d_refs.owner_id, "grp-def", f"var-{case_id}", config=DefaultThresholdConfig()
    )
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
    rp_d = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    before_d = d_store.capture_state(repo_principals=rp_d)
    with pytest.raises(BrainError) as d_err:
        d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:examples.md:absolute_path" in d_err.value.message
    assert_promotion_state_unchanged(before_d, d_store.capture_state(repo_principals=rp_d))


def test_project_content_gate_rejects_forbidden_resource_filenames() -> None:
    """Round-3 F5: project/machine identifiers in resource filenames are rejected across batch, merge, & default."""
    store, refs = build_repo_xy_batch_dataset()
    bad_name_res = (
        refs.beta_v1.resources[0],
        SkillResource("repo-x.md", b"# Clean body text\nNothing sensitive here.\n"),
    )
    bad_beta = replace(
        refs.beta_v1,
        ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_name_res)),
        resources=bad_name_res,
    )
    del store.skills[refs.beta_v1.ref]
    store.add_skill(bad_beta, set_project_head=True)
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta))
    rp_b = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before_b = store.capture_state(repo_principals=rp_b)
    with pytest.raises(BrainError) as b_err:
        store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    assert b_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:repo-x.md:forbidden_identifier:repo-x" in b_err.value.message
    assert_promotion_state_unchanged(before_b, store.capture_state(repo_principals=rp_b))

    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    before_m = m_store.capture_state(repo_principals=rp_m)
    with pytest.raises(BrainError) as m_err:
        m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id="merge-fn-1",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id="skill-deploy-fn",
            new_variant_id="var-fn",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean text.\n"),
                SkillResource("mac-x.md", b"# Clean filename test body\n"),
            ),
        )
    assert m_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:mac-x.md:forbidden_identifier:mac-x" in m_err.value.message
    assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))

    # Default switch also rejects forbidden identifier in resource filename at commit time
    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    cand_fn_res = (
        SkillResource("SKILL.md", b"# Cand FN\nClean text.\n"),
        SkillResource("chk-late-fn.md", b"# Clean note body\n"),
    )
    cand_fn = SkillVersionRecord(
        ref=SkillRef("skill-fn-b", 1, 1, compute_skill_version_digest("skill-fn-b", cand_fn_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id="var-fn",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=cand_fn_res,
        lineage=frozenset(),
    )
    d_store.add_skill(cand_fn, set_project_head=False, set_owner_head=True)
    p_cand1 = d_store.registered_principals["p-cand-1"]
    p_cand2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", cand_fn.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", cand_fn.ref))
    for k in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            d_store,
            p_cand1 if k % 2 == 0 else p_cand2,
            "repo-cand-1" if k % 2 == 0 else "repo-cand-2",
            cand_fn,
            event_id=f"u-fn-{k}",
            task_id=f"task-fn-{k}",
            observed_at=d_store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-fn-{k}",
            read_ack_id=f"ack-fn-{k}",
        )
    ev_fn = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-fn", config=DefaultThresholdConfig())
    assert ev_fn.eligible is True and ev_fn.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev_fn.proposal)
    d_store.register_repo(RepoPolicy("repo-late-fn", d_refs.owner_id), checkout_ids=("chk-late-fn",))
    rp_d = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    before_d = d_store.capture_state(repo_principals=rp_d)
    with pytest.raises(BrainError) as d_err:
        d_store.apply_default_switch(
            d_refs.operator_cli, ev_fn.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:chk-late-fn.md:forbidden_identifier:chk-late-fn" in d_err.value.message
    assert_promotion_state_unchanged(before_d, d_store.capture_state(repo_principals=rp_d))


def test_default_switch_rejects_accompanying_resource_forbidden_identifier() -> None:
    """§8.7 (F6): apply_default_switch also blocks newly forbidden identifiers in accompanying resources."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Default A\nClean workflow.\n"),)
    res_b = (
        SkillResource("SKILL.md", b"# Candidate B\nClean workflow.\n"),
        SkillResource("examples.md", b"Verified on host mac-late-1.\n"),
    )
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-pcdef-a", 1, 1, compute_skill_version_digest("skill-pcdef-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-pcdef",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-pcdef-b", 1, 1, compute_skill_version_digest("skill-pcdef-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-pcdef",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-pcdef", "var-a")
    p_pc1 = Principal("p-pc-1", refs.owner_id, "codex", "mac-pc-1")
    p_pc2 = Principal("p-pc-2", refs.owner_id, "codex", "mac-pc-2")
    store.register_repo(RepoPolicy("repo-pc-1", refs.owner_id), principals=(p_pc1,))
    store.register_repo(RepoPolicy("repo-pc-2", refs.owner_id), principals=(p_pc2,))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-pc-1", "grp-pcdef", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-pc-2", "grp-pcdef", var_b.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            store,
            p_pc1 if idx % 2 == 0 else p_pc2,
            "repo-pc-1" if idx % 2 == 0 else "repo-pc-2",
            var_b,
            event_id=f"u-pcdef-{idx}",
            task_id=f"task-pcdef-{idx}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-pcdef-{idx}",
            read_ack_id=f"ack-pcdef-{idx}",
        )
    ev = store.evaluate_default_switch(refs.owner_id, "grp-pcdef", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    sig, msg = _signed_default_switch(store, refs, ev.proposal)
    # New owner machine registers after proposal -> apply_default_switch rejects accompanying resource live
    store.register_repo(
        RepoPolicy("repo-late", refs.owner_id),
        principals=(Principal("p-late", refs.owner_id, "codex", "mac-late-1"),),
    )
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as def_err:
        store.apply_default_switch(refs.operator_cli, ev.proposal, msg, refs.signer.signer_id, sig, now=store.now)
    assert def_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:examples.md:forbidden_identifier:mac-late-1" in def_err.value.message
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))


def test_refused_batch_merge_and_default_keep_nonce_unconsumed_for_retry() -> None:
    """Lens 1, 10 (F8): post-verification refusal never consumes challenge nonce; same approval commits after fix."""
    # 1. Batch promotion refused late at repo_policy_disabled, then succeeds with the SAME signed approval
    b_store, b_refs = build_repo_xy_batch_dataset()
    rp_b = {b_refs.repo_x: b_refs.principal_x, b_refs.repo_y: b_refs.principal_y}
    manifest, b_sig, b_msg = _signed_batch(b_store, b_refs, (b_refs.alpha_v2, b_refs.beta_v1))
    b_store.repo_policies[b_refs.repo_x] = RepoPolicy(
        b_refs.repo_x, b_refs.owner_id, provider_egress_enabled=True, manual_submission_enabled=False
    )
    b_before = b_store.capture_state(repo_principals=rp_b)
    with pytest.raises(BrainError, match="repo_policy_disabled"):
        b_store.commit_batch_promotion(
            b_refs.operator_cli, manifest, b_msg, b_refs.signer.signer_id, b_sig, now=b_store.now
        )
    assert b_msg.nonce not in b_store.consumed_nonces
    assert_promotion_state_unchanged(b_before, b_store.capture_state(repo_principals=rp_b))

    b_store.repo_policies[b_refs.repo_x] = RepoPolicy(
        b_refs.repo_x, b_refs.owner_id, provider_egress_enabled=True, manual_submission_enabled=True
    )
    b_res = b_store.commit_batch_promotion(
        b_refs.operator_cli, manifest, b_msg, b_refs.signer.signer_id, b_sig, now=b_store.now
    )
    assert set(b_res.promoted_refs) == {b_refs.alpha_v2.ref, b_refs.beta_v1.ref}
    assert b_msg.nonce in b_store.consumed_nonces

    # 2. Variant merge refused late when source temporarily DORMANT, then succeeds with SAME signed approval
    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    prop = m_store.propose_variant_merge(
        m_refs.operator_cli,
        proposal_id="merge-retry-1",
        owner_id=m_refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-retry",
        new_variant_id="var-retry",
        merged_resources=(SkillResource("SKILL.md", b"# Deploy\nMerged retry workflow.\n"),),
    )
    m_sig, m_msg = _signed_merge(m_store, m_refs, prop)
    m_store.skills[var_a.ref] = replace(var_a, status=SkillStatus.DORMANT)
    m_before = m_store.capture_state(repo_principals=rp_m)
    with pytest.raises(BrainError, match="merge_source_not_active_owner"):
        m_store.approve_variant_merge(
            m_refs.operator_cli, prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
        )
    assert m_msg.nonce not in m_store.consumed_nonces
    assert_promotion_state_unchanged(m_before, m_store.capture_state(repo_principals=rp_m))

    m_store.skills[var_a.ref] = var_a
    merged_rec = m_store.approve_variant_merge(
        m_refs.operator_cli, prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
    )
    assert merged_rec.variant_id == "var-retry"
    assert m_msg.nonce in m_store.consumed_nonces

    # 3. Default switch refused late when candidate temporarily DORMANT, then succeeds with SAME signed approval
    d_store, d_refs, _da, d_cand = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    rp_d = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    ev = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
    d_store.skills[d_cand.ref] = replace(d_cand, status=SkillStatus.DORMANT)
    d_before = d_store.capture_state(repo_principals=rp_d)
    with pytest.raises(BrainError, match="candidate_not_active_owner"):
        d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_msg.nonce not in d_store.consumed_nonces
    assert_promotion_state_unchanged(d_before, d_store.capture_state(repo_principals=rp_d))

    d_store.skills[d_cand.ref] = d_cand
    assert (
        d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
        == "var-b"
    )
    assert d_msg.nonce in d_store.consumed_nonces


def test_dormant_pin_isolated_from_active_default_and_unauthorized_restore_rejected() -> None:
    """§19 Dormant: pinned dormant variant never shifts to active owner default; non-owner restore fails closed."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Variant A Pinned\nClean.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Variant B Default\nClean.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-iso-a", 1, 1, compute_skill_version_digest("skill-iso-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-iso",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-iso-b", 1, 1, compute_skill_version_digest("skill-iso-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-iso",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-iso", "var-b")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-iso", var_a.ref))

    # Keep var_b active at day 89 via real OK delivery while var_a goes dormant at day 90
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        var_b,
        event_id="u-iso-b",
        task_id="task-iso-b",
        observed_at=store.now + timedelta(days=89),
        has_read_ack=True,
        task_succeeded=True,
        served_receipt_id="sr-iso-b",
        read_ack_id="ack-iso-b",
    )
    dorm_time = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    transitioned = store.sweep_dormant_variants(refs.owner_id, now=dorm_time, config=DormantThresholdConfig())
    assert transitioned == (var_a.ref,)

    # Repo X pin stays on dormant var_a (never switches to active owner default var_b!)
    x_items = store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-iso")
    assert [c.skill_ref for c in x_items] == [var_a.ref]
    assert "pinned_variant_dormant" in x_items[0].degraded_codes
    # Unpinned Repo Y gets active owner default var_b
    y_items = store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-iso")
    assert [c.skill_ref for c in y_items] == [var_b.ref]

    # Unauthorized principal cannot restore dormant variant (F6: snapshot unchanged)
    rp_iso = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    for bad_principal in (refs.principal_other, refs.principal_y):
        before_unauth = store.capture_state(repo_principals=rp_iso)
        with pytest.raises(BrainError):
            store.restore_dormant_variant(bad_principal, refs.owner_id, "grp-iso", "var-a", now=dorm_time)
        assert_promotion_state_unchanged(before_unauth, store.capture_state(repo_principals=rp_iso))

    # Owner restores var_a; immediate re-sweep does NOT re-dormant it; pin remains untouched
    restored = store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-iso", "var-a", now=dorm_time)
    assert restored.status is SkillStatus.ACTIVE
    assert (
        store.sweep_dormant_variants(
            refs.owner_id, now=dorm_time + timedelta(days=1), config=DormantThresholdConfig()
        )
        == ()
    )
    assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-iso")] == var_a.ref
    assert store.owner_defaults[(refs.owner_id, "grp-iso")] == "var-b"


def test_refused_and_synthetic_delivery_reads_never_count_or_refresh_dormancy() -> None:
    """Round-4 F1: refused (no_longer_eligible / redacted) & synthetic events neither count nor reset dormancy."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Var A\nPinned.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Var B\nUnpinned cand.\n"),)
    res_c = (SkillResource("SKILL.md", b"# Var C\nQuarantined.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-rf-a", 1, 1, compute_skill_version_digest("skill-rf-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-rf",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-rf-b", 1, 1, compute_skill_version_digest("skill-rf-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-rf",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    var_c = SkillVersionRecord(
        ref=SkillRef("skill-rf-c", 1, 1, compute_skill_version_digest("skill-rf-c", res_c)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-rf2",
        variant_id="var-c",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_c,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.add_skill(var_c, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-rf", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-rf", var_a.ref))

    mid_time = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS - 2)
    # 1. Refused no_longer_eligible Delivery reads on repo-x (pin moved from var_b -> var_a) never count or refresh
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-rf", var_b.ref))
    refused_dlvs = [
        store.create_delivery(refs.principal_x, refs.repo_x, f"task-refused-pin-{k}", (var_b.ref,))
        for k in range(5)
    ]
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-rf", var_a.ref))
    for k, dlv_refused in enumerate(refused_dlvs):
        ref_res = store.get_artifact(
            refs.principal_x,
            refs.repo_x,
            var_b.ref,
            delivery_id=dlv_refused,
            task_id=f"task-refused-pin-{k}",
            now=mid_time,
        )
        assert ref_res.status == "no_longer_eligible"
        assert ref_res.served_receipt_id is None
        store.record_usage(
            SkillUsageEvent(
                f"u-refused-pin-{k}",
                refs.owner_id,
                refs.repo_x,
                f"task-refused-pin-{k}",
                "grp-rf",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                mid_time,
                served_receipt_id=f"sr-refused-pin-{k}",
                read_ack_id=f"ack-refused-pin-{k}",
                delivery_id=dlv_refused,
                principal_id=refs.principal_x.principal_id,
            ),
            principal=refs.principal_x,
        )
    # 2. Fabricated mcp_delivery event with no Delivery / OK get_artifact never counts or refreshes dormancy
    store.record_usage(
        SkillUsageEvent(
            "u-synthetic",
            refs.owner_id,
            refs.repo_y,
            "task-synthetic",
            "grp-rf",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_time,
            served_receipt_id="sr-synth",
            read_ack_id="ack-synth",
            delivery_id="dlv-does-not-exist",
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev = store.evaluate_default_switch(refs.owner_id, "grp-rf", "var-b", config=DefaultThresholdConfig())
    assert ev.valid_read_ack_count == 0
    assert ev.eligible is False

    # 3. Refused redacted Delivery read on quarantined var_c never refreshes dormancy
    store.set_owner_default(refs.owner_id, "grp-rf2", "var-c")
    dlv_q = store.create_delivery(refs.principal_y, refs.repo_y, "task-refused-q", (var_c.ref,))
    del store.owner_defaults[(refs.owner_id, "grp-rf2")]
    store.quarantine_digest(var_c.ref.digest)
    q_res = store.get_artifact(
        refs.principal_y, refs.repo_y, var_c.ref, delivery_id=dlv_q, task_id="task-refused-q", now=mid_time
    )
    assert q_res.status == "redacted"
    assert q_res.served_receipt_id is None
    store.record_usage(
        SkillUsageEvent(
            "u-refused-q",
            refs.owner_id,
            refs.repo_y,
            "task-refused-q",
            "grp-rf",
            "var-c",
            var_c.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_time,
            served_receipt_id="sr-refused-q",
            read_ack_id="ack-refused-q",
            delivery_id=dlv_q,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )

    dorm_at = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    transitioned = store.sweep_dormant_variants(refs.owner_id, now=dorm_at, config=DormantThresholdConfig())
    assert set(transitioned) == {var_a.ref, var_b.ref, var_c.ref}


def test_dormant_sweep_and_restore_apply_across_all_owner_revisions_of_variant() -> None:
    """Round-4 F5: sweep/restore cover all OWNER revisions of a dormant variant across search, pins, & restore."""
    store, refs = build_repo_xy_batch_dataset()
    res_1 = (SkillResource("SKILL.md", b"# Var Multi v1\nLegacy pinned revision.\n"),)
    res_2 = (SkillResource("SKILL.md", b"# Var Multi v2\nHead revision.\n"),)
    rev1 = SkillVersionRecord(
        ref=SkillRef("skill-multi-d", 1, 1, compute_skill_version_digest("skill-multi-d", res_1)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-mdorm",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_1,
        lineage=frozenset(),
    )
    rev2 = replace(
        rev1,
        ref=SkillRef("skill-multi-d", 1, 2, compute_skill_version_digest("skill-multi-d", res_2)),
        resources=res_2,
        parent_refs=(rev1.ref,),
    )
    store.add_skill(rev1, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-mdorm", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-mdorm", rev1.ref))
    # Issue pre-sweep Deliveries BEFORE rev2 supersedes rev1 and BEFORE sweep_dormant_variants (Round-5/6 F1/F2)
    dlv_y_rev1 = store.create_delivery(refs.principal_y, refs.repo_y, "task-pre-sweep-y1", (rev1.ref,))
    dlv_x_rev1 = store.create_delivery(refs.principal_x, refs.repo_x, "task-pre-sweep-x1", (rev1.ref,))

    store.add_skill(rev2, set_project_head=False, set_owner_head=True)
    dlv_y_rev2 = store.create_delivery(refs.principal_y, refs.repo_y, "task-pre-sweep-y2", (rev2.ref,))

    dorm_time = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    transitioned = store.sweep_dormant_variants(refs.owner_id, now=dorm_time, config=DormantThresholdConfig())
    assert set(transitioned) == {rev1.ref, rev2.ref}
    assert store.skills[rev1.ref].status is SkillStatus.DORMANT
    assert store.skills[rev2.ref].status is SkillStatus.DORMANT

    # Neither rev1 nor rev2 leaks in search_knowledge; unpinned Y receives nothing
    y_search = [c.skill_ref for c in store.search_knowledge(refs.principal_y, refs.repo_y)]
    assert rev1.ref not in y_search and rev2.ref not in y_search
    assert store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-mdorm") == []
    # Pre-existing unpinned Deliveries stop serving DORMANT head & older revisions (Round-5 F2)
    for bad_dlv, bad_task, bad_ref in (
        (dlv_y_rev2, "task-pre-sweep-y2", rev2.ref),
        (dlv_y_rev1, "task-pre-sweep-y1", rev1.ref),
    ):
        d_res = store.get_artifact(refs.principal_y, refs.repo_y, bad_ref, delivery_id=bad_dlv, task_id=bad_task)
        assert d_res.status == "no_longer_eligible"
        assert d_res.resources == {}
        assert getattr(d_res, "served_receipt_id", None) is None

    # Pinned X keeps exact rev1 on prepare_task AND pre-sweep Delivery; explicit historical read of rev1 still ok
    x_items = store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-mdorm")
    assert [c.skill_ref for c in x_items] == [rev1.ref]
    assert "pinned_variant_dormant" in x_items[0].degraded_codes
    x_dlv_res = store.get_artifact(
        refs.principal_x, refs.repo_x, rev1.ref, delivery_id=dlv_x_rev1, task_id="task-pre-sweep-x1"
    )
    assert x_dlv_res.status == "ok"
    assert x_dlv_res.resources == {r.name: r.content for r in rev1.resources}
    exp_hist = store.get_artifact(refs.principal_y, refs.repo_y, rev1.ref)
    assert exp_hist.status == "ok" and isinstance(exp_hist.served_receipt_id, str)
    assert store.issued_served_receipts[exp_hist.served_receipt_id].read_mode == "explicit"

    # Restore brings BOTH rev1 and rev2 back to ACTIVE without shifting X pin; fresh unpinned Delivery works again
    restored = store.restore_dormant_variant(
        refs.operator_cli, refs.owner_id, "grp-mdorm", "var-a", now=dorm_time + timedelta(hours=1)
    )
    assert restored.ref == rev2.ref and restored.status is SkillStatus.ACTIVE
    assert store.skills[rev1.ref].status is SkillStatus.ACTIVE
    assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-mdorm")] == rev1.ref
    assert [c.skill_ref for c in store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-mdorm")] == [
        rev2.ref
    ]
    # Round-6 M3: retrying original pre-restore Delivery dlv_y_rev2 succeeds now that rev2 is active head;
    # retrying superseded dlv_y_rev1 remains no_longer_eligible while rev2 is head
    retry_rev2 = store.get_artifact(
        refs.principal_y, refs.repo_y, rev2.ref, delivery_id=dlv_y_rev2, task_id="task-pre-sweep-y2"
    )
    assert retry_rev2.status == "ok" and retry_rev2.resources == {r.name: r.content for r in rev2.resources}
    assert isinstance(getattr(retry_rev2, "served_receipt_id", None), str)
    retry_rev1 = store.get_artifact(
        refs.principal_y, refs.repo_y, rev1.ref, delivery_id=dlv_y_rev1, task_id="task-pre-sweep-y1"
    )
    assert retry_rev1.status == "no_longer_eligible" and retry_rev1.resources == {}
    dlv_after = store.create_delivery(refs.principal_y, refs.repo_y, "task-post-restore", (rev2.ref,))
    after_res = store.get_artifact(
        refs.principal_y, refs.repo_y, rev2.ref, delivery_id=dlv_after, task_id="task-post-restore"
    )
    assert after_res.status == "ok"


def test_capture_state_detects_skill_evidence_mutations_and_propagates_unexpected_errors() -> None:
    """Round-4 F6 & Reviewer #34: snapshot tracks metadata/evidence fields and propagates unexpected ACL errors."""
    store, refs = build_repo_xy_batch_dataset()
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    base = store.capture_state(repo_principals=rp)

    store.skills[refs.beta_v1.ref] = replace(refs.beta_v1, source_label="harness_inferred")
    with pytest.raises(AssertionError, match="skills table changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))

    store.skills[refs.beta_v1.ref] = replace(refs.beta_v1, reuse_read_ack_count=99)
    with pytest.raises(AssertionError, match="skills table changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))

    store.skills[refs.beta_v1.ref] = refs.beta_v1
    store.evidences[refs.ev_beta_1.evidence_id] = replace(
        refs.ev_beta_1, content=b"MUTATED_EVIDENCE", digest=digest_bytes(b"MUTATED_EVIDENCE")
    )
    with pytest.raises(AssertionError, match="evidences changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))

    store.evidences[refs.ev_beta_1.evidence_id] = refs.ev_beta_1
    store.revoked_evidence_ids.add(refs.ev_beta_1.evidence_id)
    with pytest.raises(AssertionError, match="revoked_evidence_ids changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.revoked_evidence_ids.clear()

    store.revoke_skill(refs.beta_v1.ref)
    with pytest.raises(AssertionError, match="revoked_skill_refs changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.revoked_skill_refs.clear()

    store.revoked_skill_digests.add(refs.beta_v1.ref.digest)
    with pytest.raises(AssertionError, match="revoked_skill_digests changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.revoked_skill_digests.clear()

    # Round-5 F6: capture_state detects mutations to deliveries, issued_served_receipts, & dormancy refresh
    dlv_snap = store.create_delivery(refs.principal_x, refs.repo_x, "task-snap", (refs.beta_v1.ref,))
    with pytest.raises(AssertionError, match="deliveries changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    del store.deliveries[dlv_snap]
    store._delivery_seq -= 1

    store.issued_served_receipts["rcpt-snap"] = ServedReceiptRecord(
        "rcpt-snap", "dlv-snap", refs.principal_y.principal_id, refs.repo_y, "task-snap", refs.beta_v1.ref, 0, store.now
    )
    with pytest.raises(AssertionError, match="issued_served_receipts changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    del store.issued_served_receipts["rcpt-snap"]

    store.dormancy_refreshed_receipts.add("rcpt-snap")
    with pytest.raises(AssertionError, match="dormancy_refreshed_receipts changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.dormancy_refreshed_receipts.clear()

    # Round-6 F6: snapshot detects authority, policy, epoch, ack-ledger, and monotonic seq mutations
    store.set_default_threshold_config(DefaultThresholdConfig(min_read_acks=7))
    with pytest.raises(AssertionError, match="default_threshold_config changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.set_default_threshold_config(DefaultThresholdConfig())

    store.consumed_project_ack_receipts.add("rcpt-proj-snap")
    with pytest.raises(AssertionError, match="consumed_project_ack_receipts changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.consumed_project_ack_receipts.clear()

    store.consumed_project_ack_ids.add("ack-proj-snap")
    with pytest.raises(AssertionError, match="consumed_project_ack_ids changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.consumed_project_ack_ids.clear()

    store.authenticated_usage_indices.add(999)
    with pytest.raises(AssertionError, match="authenticated_usage_indices changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.authenticated_usage_indices.clear()

    store.admitted_owner_delivery_indices.add(999)
    with pytest.raises(AssertionError, match="admitted_owner_delivery_indices changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.admitted_owner_delivery_indices.clear()

    snap_key = (refs.owner_id, refs.repo_y, refs.principal_y.principal_id, "u-snap-key-check")
    store.recorded_usage_event_keys.add(snap_key)
    with pytest.raises(AssertionError, match="recorded_usage_event_keys changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.recorded_usage_event_keys.remove(snap_key)

    # Behavioral replay-lock check: an authenticated local_file event prevents mcp_delivery replay mutation
    snap_store, snap_refs = build_repo_xy_batch_dataset()
    snap_manifest, snap_sig, snap_msg = _signed_batch(snap_store, snap_refs, (snap_refs.alpha_v2, snap_refs.beta_v1))
    snap_store.commit_batch_promotion(
        snap_refs.operator_cli, snap_manifest, snap_msg, snap_refs.signer.signer_id, snap_sig, now=snap_store.now
    )
    snap_dlv = snap_store.create_delivery(
        snap_refs.principal_y, snap_refs.repo_y, "task-snap-dedup", (snap_refs.beta_v1.ref,)
    )
    snap_rcpt = snap_store.get_artifact(
        snap_refs.principal_y,
        snap_refs.repo_y,
        snap_refs.beta_v1.ref,
        delivery_id=snap_dlv,
        task_id="task-snap-dedup",
        now=snap_store.now,
    )
    assert snap_rcpt.served_receipt_id is not None
    snap_store.record_usage(
        SkillUsageEvent(
            event_id="u-snap-beh",
            owner_id=snap_refs.owner_id,
            repo_id=snap_refs.repo_y,
            task_id="task-snap-dedup",
            group_id=snap_refs.beta_v1.group_id,
            variant_id=snap_refs.beta_v1.variant_id,
            skill_ref=snap_refs.beta_v1.ref,
            channel="local_file",
            has_served_receipt=False,
            has_read_ack=False,
            task_succeeded=True,
            observed_at=snap_store.now,
            principal_id=snap_refs.principal_y.principal_id,
        ),
        principal=snap_refs.principal_y,
    )
    snap_rp = {snap_refs.repo_x: snap_refs.principal_x, snap_refs.repo_y: snap_refs.principal_y}
    snap_locked = snap_store.capture_state(repo_principals=snap_rp)
    snap_store.record_usage(
        SkillUsageEvent(
            event_id="u-snap-beh",
            owner_id=snap_refs.owner_id,
            repo_id=snap_refs.repo_y,
            task_id="task-snap-dedup",
            group_id=snap_refs.beta_v1.group_id,
            variant_id=snap_refs.beta_v1.variant_id,
            skill_ref=snap_refs.beta_v1.ref,
            channel="mcp_delivery",
            has_served_receipt=True,
            has_read_ack=True,
            task_succeeded=True,
            observed_at=snap_store.now,
            served_receipt_id=snap_rcpt.served_receipt_id,
            read_ack_id="ack-snap-beh",
            delivery_id=snap_dlv,
            principal_id=snap_refs.principal_y.principal_id,
        ),
        principal=snap_refs.principal_y,
    )
    assert_promotion_state_unchanged(snap_locked, snap_store.capture_state(repo_principals=snap_rp))
    store.trust_generation += 1
    with pytest.raises(AssertionError, match="trust_generation changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.trust_generation -= 1

    store.restore_epoch += 1
    with pytest.raises(AssertionError, match="restore_epoch changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.restore_epoch -= 1

    store.policy_locked = True
    with pytest.raises(AssertionError, match="policy_locked changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.policy_locked = False

    orig_pol = store.repo_policies[refs.repo_x]
    store.repo_policies[refs.repo_x] = replace(orig_pol, manual_submission_enabled=False)
    with pytest.raises(AssertionError, match="repo_policies changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.repo_policies[refs.repo_x] = orig_pol

    store.revoke_signer(refs.signer.signer_id)
    with pytest.raises(AssertionError, match="signers changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store.signers[refs.signer.signer_id] = refs.signer

    store._delivery_seq += 1
    with pytest.raises(AssertionError, match="delivery_seq changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store._delivery_seq -= 1

    store._receipt_seq += 1
    with pytest.raises(AssertionError, match="receipt_seq changed unexpectedly"):
        assert_promotion_state_unchanged(base, store.capture_state(repo_principals=rp))
    store._receipt_seq -= 1

    class FailingAclStore(FixturePromotionStore):
        def read_evidence(self, principal: Principal, repo_id: str, evidence_id: str) -> EvidenceRecord:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "db unavailable")

    failing = FailingAclStore(store_id="s-fail", owner_id=refs.owner_id)
    failing.add_evidence(refs.ev_beta_1)
    with pytest.raises(BrainError) as acl_err:
        failing.capture_state(repo_principals=rp)
    assert acl_err.value.code is ErrorCode.POLICY_UNAVAILABLE


def test_delivery_read_issues_unique_receipt_one_to_one_and_blocks_retroactive_events() -> None:
    """Round-5 F1: each OK delivery read issues 1 unique receipt usable once, never matching pre-read usage."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Def A\nDefault.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Cand B\nCandidate.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-r5-a", 1, 1, compute_skill_version_digest("skill-r5-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r5-dlv",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-r5-b", 1, 1, compute_skill_version_digest("skill-r5-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r5-dlv",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r5-dlv", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-r5-dlv", var_b.ref))

    # 1. Pre-read usage BEFORE get_artifact cannot become valid retroactively (even predicting next rcpt ID)
    mid_t = store.now + timedelta(days=5)
    dlv_pre = store.create_delivery(refs.principal_y, refs.repo_y, "task-pre", (var_b.ref,))
    store.record_usage(
        SkillUsageEvent(
            "u-retro-guess",
            refs.owner_id,
            refs.repo_y,
            "task-pre",
            "grp-r5-dlv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_t,
            served_receipt_id="rcpt-1",
            read_ack_id="ack-retro",
            delivery_id=dlv_pre,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    pre_read = store.get_artifact(
        refs.principal_y, refs.repo_y, var_b.ref, delivery_id=dlv_pre, task_id="task-pre", now=store.now
    )
    assert pre_read.status == "ok"
    rcpt_pre = getattr(pre_read, "served_receipt_id", None)
    assert isinstance(rcpt_pre, str) and rcpt_pre
    # Forged caller receipt reusing dlv_pre + genuine receipt's pre-read event both fail to count or move activity
    store.record_usage(
        SkillUsageEvent(
            "u-forged-on-dlv",
            refs.owner_id,
            refs.repo_y,
            "task-pre",
            "grp-r5-dlv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_t,
            served_receipt_id="sr-forged-1",
            read_ack_id="ack-forged-1",
            delivery_id=dlv_pre,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev_0 = store.evaluate_default_switch(refs.owner_id, "grp-r5-dlv", "var-b", config=DefaultThresholdConfig())
    assert ev_0.valid_read_ack_count == 0
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == store.now

    # 2. Same delivery_id issues distinct receipts per OK read; unused receipt fails wrong-task unshadowed (M1)
    dlv_1 = store.create_delivery(refs.principal_y, refs.repo_y, "task-once", (var_b.ref,))
    r1 = store.get_artifact(
        refs.principal_y, refs.repo_y, var_b.ref, delivery_id=dlv_1, task_id="task-once", now=mid_t
    )
    r1_again = store.get_artifact(
        refs.principal_y, refs.repo_y, var_b.ref, delivery_id=dlv_1, task_id="task-once", now=mid_t
    )
    rcpt_1 = getattr(r1, "served_receipt_id", None)
    rcpt_1b = getattr(r1_again, "served_receipt_id", None)
    assert isinstance(rcpt_1, str) and isinstance(rcpt_1b, str)
    assert rcpt_1 != rcpt_pre and rcpt_1b != rcpt_1
    # Round-7 F2: ServedReceipt issuance on active OWNER Delivery refreshes variant_activity immediately
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t

    # Fresh UNUSED receipt rcpt_1b with wrong task_id must fail unshadowed before rcpt_1 is ever consumed
    store.record_usage(
        SkillUsageEvent(
            "u-wrong-task-unused",
            refs.owner_id,
            refs.repo_y,
            "task-wrong",
            "grp-r5-dlv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_t,
            served_receipt_id=rcpt_1b,
            read_ack_id="ack-wrong-task",
            delivery_id=dlv_1,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev_wrong_task = store.evaluate_default_switch(refs.owner_id, "grp-r5-dlv", "var-b", config=DefaultThresholdConfig())
    assert ev_wrong_task.valid_read_ack_count == 0
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t

    store.record_usage(
        SkillUsageEvent(
            "u-real-1",
            refs.owner_id,
            refs.repo_y,
            "task-once",
            "grp-r5-dlv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_t,
            served_receipt_id=rcpt_1,
            read_ack_id="ack-real-1",
            delivery_id=dlv_1,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t
    # Retry same rcpt_1 later with new task/ack/later timestamp: neither counts nor advances variant_activity!
    late_t = mid_t + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS - 1)
    for eid, t_id, ack_id in (
        ("u-replay-same-task", "task-once", "ack-real-2"),
        ("u-replay-other-task", "task-other", "ack-real-3"),
    ):
        store.record_usage(
            SkillUsageEvent(
                eid,
                refs.owner_id,
                refs.repo_y,
                t_id,
                "grp-r5-dlv",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                late_t,
                served_receipt_id=rcpt_1,
                read_ack_id=ack_id,
                delivery_id=dlv_1,
                principal_id=refs.principal_y.principal_id,
            ),
            principal=refs.principal_y,
        )
    ev_1 = store.evaluate_default_switch(refs.owner_id, "grp-r5-dlv", "var-b", config=DefaultThresholdConfig())
    assert ev_1.valid_read_ack_count == 1
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t

    # Newer delivery at mid_t + 2d advances activity; replaying stale rcpt_1 must NOT regress variant_activity
    mid_t2 = mid_t + timedelta(days=2)
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        var_b,
        event_id="u-real-2",
        task_id="task-twice",
        observed_at=mid_t2,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-real-2",
    )
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t2
    store.record_usage(
        SkillUsageEvent(
            "u-replay-stale-after-newer",
            refs.owner_id,
            refs.repo_y,
            "task-once",
            "grp-r5-dlv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            mid_t2 + timedelta(days=5),
            served_receipt_id=rcpt_1,
            read_ack_id="ack-stale-replay",
            delivery_id=dlv_1,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev_2 = store.evaluate_default_switch(refs.owner_id, "grp-r5-dlv", "var-b", config=DefaultThresholdConfig())
    assert ev_2.valid_read_ack_count == 2
    assert store.variant_activity[(refs.owner_id, "grp-r5-dlv", "var-b")] == mid_t2
    dorm_at = mid_t2 + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    assert var_b.ref in store.sweep_dormant_variants(refs.owner_id, now=dorm_at, config=DormantThresholdConfig())


def test_approval_rejects_mismatched_signer_public_key_or_key_digest_across_all_ops() -> None:
    """Round-5 F4: _verify_signed_approval verifies against SignerRecord public_key and key_digest."""
    other_enrollment, _other_key = enroll_ed25519_signer("owner-dan", label="other@fixture")

    def _run_tamper_cases(call_fn: Any, store: FixturePromotionStore, signer_id: str) -> None:
        base_rec = store.signers[signer_id]
        rp = {"repo-x": Principal("p-x-claude", "owner-dan", "claude-code", "mac-x")}
        for tampered_rec in (
            replace(base_rec, public_key=other_enrollment.public_key),
            replace(base_rec, key_digest=other_enrollment.key_digest),
            replace(base_rec, channel=ApprovalChannel.SSH_SK),
            replace(base_rec, public_key=other_enrollment.public_key, key_digest=other_enrollment.key_digest),
        ):
            store.signers[signer_id] = tampered_rec
            before = store.capture_state(repo_principals=rp)
            with pytest.raises(BrainError) as err:
                call_fn()
            assert err.value.code is ErrorCode.UNAUTHENTICATED
            assert "invalid_approval_signature" in err.value.message
            assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
        store.signers[signer_id] = base_rec

    # 1. Batch promotion
    b_store, b_refs = build_repo_xy_batch_dataset()
    manifest, b_sig, b_msg = _signed_batch(b_store, b_refs, (b_refs.alpha_v2, b_refs.beta_v1))
    _run_tamper_cases(
        lambda: b_store.commit_batch_promotion(
            b_refs.operator_cli, manifest, b_msg, b_refs.signer.signer_id, b_sig, now=b_store.now
        ),
        b_store,
        b_refs.signer.signer_id,
    )

    # 2. Variant merge approval
    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    prop = m_store.propose_variant_merge(
        m_refs.operator_cli,
        proposal_id="merge-f4-1",
        owner_id=m_refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        new_skill_id="skill-deploy-f4",
        new_variant_id="var-f4",
        merged_resources=(SkillResource("SKILL.md", b"# Deploy F4\nClean.\n"),),
    )
    m_sig, m_msg = _signed_merge(m_store, m_refs, prop)
    _run_tamper_cases(
        lambda: m_store.approve_variant_merge(
            m_refs.operator_cli, prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
        ),
        m_store,
        m_refs.signer.signer_id,
    )

    # 3. Default switch approval
    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    ev = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
    _run_tamper_cases(
        lambda: d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        ),
        d_store,
        d_refs.signer.signer_id,
    )


def test_default_switch_proposal_derives_rates_from_signed_counts_and_handles_zero_samples() -> None:
    """Round-5 F5: rates on DefaultSwitchProposal derive from signed integer counts (no untrusted stored float)."""
    store, refs = build_repo_xy_batch_dataset()
    p_z = Principal("p-z-f5", refs.owner_id, "codex", "mac-z-f5")
    store.register_repo(RepoPolicy("repo-z", refs.owner_id), principals=(p_z,), checkout_ids=("chk-z-f5",))
    res_a = (SkillResource("SKILL.md", b"# Def Zero\nZero usage default.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Cand Rate\nFour of five.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-z-a", 1, 1, compute_skill_version_digest("skill-z-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-f5",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-z-b", 1, 1, compute_skill_version_digest("skill-z-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-f5",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-f5", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-f5", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-z", "grp-f5", var_b.ref))

    for i in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            store,
            refs.principal_y if i % 2 == 0 else p_z,
            refs.repo_y if i % 2 == 0 else "repo-z",
            var_b,
            event_id=f"u-f5-{i}",
            task_id=f"task-f5-{i}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=(i < 4),
            served_receipt_id=f"sr-f5-{i}",
            read_ack_id=f"ack-f5-{i}",
        )
    ev = store.evaluate_default_switch(refs.owner_id, "grp-f5", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    assert ev.proposal.default_total_count == 0
    assert ev.proposal.default_success_rate == 0.0
    assert ev.proposal.candidate_succeeded_count == 4
    assert ev.proposal.candidate_total_count == 5
    assert ev.proposal.candidate_success_rate == pytest.approx(0.8)

    replace_fn: Any = replace
    with pytest.raises(TypeError):
        replace_fn(ev.proposal, candidate_success_rate=0.0)
    with pytest.raises(TypeError):
        replace_fn(ev.proposal, default_success_rate=1.0)


def test_promotion_queue_orders_by_reuse_count_before_insertion_and_skill_id() -> None:
    """Round-5 F7: queue ranks higher reuse_read_ack_count first even when inserted last & lexically latest."""
    store, refs = build_repo_xy_batch_dataset()
    q_store = FixturePromotionStore(store_id=refs.store_id, owner_id=refs.owner_id, now=store.now)
    q_store.register_repo(RepoPolicy(refs.repo_x, refs.owner_id), principals=(refs.principal_x,))
    specs = (
        ("skill-alpha-low", "grp-q1", "var-1", 1, 1, 1),
        ("skill-beta-mid", "grp-q2", "var-1", 1, 1, 3),
        ("skill-zeta-high", "grp-q3", "var-1", 1, 1, 9),
        ("skill-tie-z", "grp-q4", "var-1", 1, 1, 5),
        ("skill-tie-a", "grp-q5", "var-1", 1, 1, 5),
        ("skill-same", "grp-q6", "var-1", 2, 1, 5),
        ("skill-same", "grp-q7", "var-1", 1, 2, 5),
    )
    for sid, gid, vid, epoch, rev, acks in specs:
        res = (SkillResource("SKILL.md", f"# {sid} {gid}\nQueue rank.\n".encode()),)
        q_store.add_skill(
            SkillVersionRecord(
                ref=SkillRef(sid, epoch, rev, compute_skill_version_digest(sid, res)),
                owner_id=refs.owner_id,
                source_repo_id=refs.repo_x,
                group_id=gid,
                variant_id=vid,
                scope=SkillScope.PROJECT,
                status=SkillStatus.ACTIVE,
                resources=res,
                lineage=frozenset(),
                reuse_read_ack_count=acks,
            ),
            set_project_head=True,
        )
    ranked = q_store.promotion_queue(refs.owner_id, refs.repo_x)
    assert [(r.ref.skill_id, r.ref.revision_epoch, r.ref.revision, r.reuse_read_ack_count) for r in ranked] == [
        ("skill-zeta-high", 1, 1, 9),
        ("skill-same", 1, 2, 5),
        ("skill-same", 2, 1, 5),
        ("skill-tie-a", 1, 1, 5),
        ("skill-tie-z", 1, 1, 5),
        ("skill-beta-mid", 1, 1, 3),
        ("skill-alpha-low", 1, 1, 1),
    ]


def test_create_delivery_refuses_unnominated_cross_repo_superseded_or_dormant_refs() -> None:
    """Round-6 F1: create_delivery only accepts SkillRefs nominated by prepare_task (§8.8)."""
    store, refs = build_repo_xy_batch_dataset()
    res_a1 = (SkillResource("SKILL.md", b"# Default A v1\nInitial.\n"),)
    res_a2 = (SkillResource("SKILL.md", b"# Default A v2\nLatest head.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Non-Default B\nCandidate.\n"),)
    res_d = (SkillResource("SKILL.md", b"# Dormant D\nIdle.\n"),)
    var_a1 = SkillVersionRecord(
        ref=SkillRef("skill-nom-a", 1, 1, compute_skill_version_digest("skill-nom-a", res_a1)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-nom",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a1,
        lineage=frozenset(),
    )
    var_a2 = replace(
        var_a1,
        ref=SkillRef("skill-nom-a", 1, 2, compute_skill_version_digest("skill-nom-a", res_a2)),
        resources=res_a2,
        parent_refs=(var_a1.ref,),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-nom-b", 1, 1, compute_skill_version_digest("skill-nom-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-nom",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    var_dorm = SkillVersionRecord(
        ref=SkillRef("skill-nom-d", 1, 1, compute_skill_version_digest("skill-nom-d", res_d)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-nom-dorm",
        variant_id="var-d",
        scope=SkillScope.OWNER,
        status=SkillStatus.DORMANT,
        resources=res_d,
        lineage=frozenset(),
    )
    store.add_skill(var_a1, set_project_head=False, set_owner_head=True)
    store.add_skill(var_a2, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.add_skill(var_dorm, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-nom", "var-a")
    store.set_owner_default(refs.owner_id, "grp-nom-dorm", "var-d")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-nom", var_a2.ref))

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    # 1. Empty skill_refs refused
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as empty_err:
        store.create_delivery(refs.principal_y, refs.repo_y, "task-empty-dlv", ())
    assert empty_err.value.code is ErrorCode.INVALID_INPUT
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))

    # 2. Cross-repo private PROJECT skill fails NOT_FOUND (never leaks existence)
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as cross_err:
        store.create_delivery(refs.principal_y, refs.repo_y, "task-cross-dlv", (refs.gamma_v1.ref,))
    assert cross_err.value.code is ErrorCode.NOT_FOUND
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))

    # 3. Non-default OWNER variant, superseded revision, overridden repo_x pin, and DORMANT unpinned default refused
    for bad_principal, bad_repo, bad_ref in (
        (refs.principal_y, refs.repo_y, var_b.ref),
        (refs.principal_y, refs.repo_y, var_a1.ref),
        (refs.principal_x, refs.repo_x, var_b.ref),
        (refs.principal_y, refs.repo_y, var_dorm.ref),
    ):
        before = store.capture_state(repo_principals=rp)
        with pytest.raises(BrainError) as nom_err:
            store.create_delivery(bad_principal, bad_repo, "task-bad-nom", (bad_ref,))
        assert nom_err.value.code is ErrorCode.INVALID_INPUT
        assert "skill_ref_not_nominated" in nom_err.value.message
        assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))

    # 4. Positive twin: legitimately nominated refs succeed
    dlv_ok = store.create_delivery(refs.principal_y, refs.repo_y, "task-ok-nom", (var_a2.ref,))
    ok_res = store.get_artifact(refs.principal_y, refs.repo_y, var_a2.ref, delivery_id=dlv_ok, task_id="task-ok-nom")
    assert ok_res.status == "ok"


def test_usage_authenticates_principal_and_uses_server_served_at_for_dormancy() -> None:
    """Round-6 F2: record_usage authenticates principal_id/principal and advances dormancy strictly by served_at."""
    store, refs = build_repo_xy_batch_dataset()
    p_y_alt = Principal("p-y-alt", refs.owner_id, "codex", "mac-y-alt")
    store.register_repo(RepoPolicy(refs.repo_y, refs.owner_id), principals=(refs.principal_y, p_y_alt))
    res_b = (SkillResource("SKILL.md", b"# Server Time Cand\nClean.\n"),)
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-srv-b", 1, 1, compute_skill_version_digest("skill-srv-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-srv",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-srv", "var-b")

    # 1. Backdated observed_at (< server served_at) never counts or moves activity
    dlv_back = store.create_delivery(refs.principal_y, refs.repo_y, "task-backdate", (var_b.ref,))
    r_back = store.get_artifact(
        refs.principal_y, refs.repo_y, var_b.ref, delivery_id=dlv_back, task_id="task-backdate", now=store.now
    )
    rcpt_back = getattr(r_back, "served_receipt_id", None)
    assert isinstance(rcpt_back, str)
    store.record_usage(
        SkillUsageEvent(
            "u-backdate",
            refs.owner_id,
            refs.repo_y,
            "task-backdate",
            "grp-srv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now - timedelta(seconds=1),
            served_receipt_id=rcpt_back,
            read_ack_id="ack-backdate",
            delivery_id=dlv_back,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev_back = store.evaluate_default_switch(refs.owner_id, "grp-srv", "var-b", config=DefaultThresholdConfig())
    assert ev_back.valid_read_ack_count == 0

    # 2. Wrong / missing / mismatched principal_id never counts or moves activity and leaves receipt unconsumed
    dlv_fwd = store.create_delivery(refs.principal_y, refs.repo_y, "task-fwd", (var_b.ref,))
    r_fwd = store.get_artifact(
        refs.principal_y, refs.repo_y, var_b.ref, delivery_id=dlv_fwd, task_id="task-fwd", now=store.now
    )
    rcpt_fwd = getattr(r_fwd, "served_receipt_id", None)
    assert isinstance(rcpt_fwd, str)
    later_claim = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS - 1)
    for eid, ev_pid, caller_p, ack in (
        ("u-wrong-pid", p_y_alt.principal_id, p_y_alt, "ack-wrong-pid"),
        ("u-none-pid", None, None, "ack-none-pid"),
        ("u-no-caller-auth", refs.principal_y.principal_id, None, "ack-no-caller"),
        ("u-spoof-caller", refs.principal_y.principal_id, p_y_alt, "ack-spoof-caller"),
    ):
        store.record_usage(
            SkillUsageEvent(
                eid,
                refs.owner_id,
                refs.repo_y,
                "task-fwd",
                "grp-srv",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                later_claim,
                served_receipt_id=rcpt_fwd,
                read_ack_id=ack,
                delivery_id=dlv_fwd,
                principal_id=ev_pid,
            ),
            principal=caller_p,
        )
    ev_bad_p = store.evaluate_default_switch(refs.owner_id, "grp-srv", "var-b", config=DefaultThresholdConfig())
    assert ev_bad_p.valid_read_ack_count == 0
    assert store.variant_activity[(refs.owner_id, "grp-srv", "var-b")] == store.now

    # 3. Genuine principal_id counts rcpt_fwd, yet observed_at = t0 + 89d cannot defer dormancy past server served_at
    store.record_usage(
        SkillUsageEvent(
            "u-fwd-claim",
            refs.owner_id,
            refs.repo_y,
            "task-fwd",
            "grp-srv",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            later_claim,
            served_receipt_id=rcpt_fwd,
            read_ack_id="ack-fwd",
            delivery_id=dlv_fwd,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    ev_fwd = store.evaluate_default_switch(refs.owner_id, "grp-srv", "var-b", config=DefaultThresholdConfig())
    assert ev_fwd.valid_read_ack_count == 1
    assert store.variant_activity[(refs.owner_id, "grp-srv", "var-b")] == store.now
    assert var_b.ref in store.sweep_dormant_variants(
        refs.owner_id, now=store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS), config=DormantThresholdConfig()
    )


def test_promotion_queue_tracks_verified_project_read_acks_via_record_usage() -> None:
    """Round-6 F3: promotion_queue reflects live verified in-repo PROJECT ReadAcks updated by record_usage."""
    store, refs = build_repo_xy_batch_dataset()
    q_store = FixturePromotionStore(store_id=refs.store_id, owner_id=refs.owner_id, now=store.now)
    p_x_alt = Principal("p-x-alt", refs.owner_id, "codex", "mac-x-alt")
    q_store.register_repo(RepoPolicy(refs.repo_x, refs.owner_id), principals=(refs.principal_x, p_x_alt))
    q_store.register_repo(RepoPolicy(refs.repo_y, refs.owner_id), principals=(refs.principal_y,))

    def _add_proj(sid: str, gid: str, rev: int = 1, set_head: bool = True) -> SkillVersionRecord:
        res = (SkillResource("SKILL.md", f"# {sid} r{rev}\nQueue rank.\n".encode()),)
        rec = SkillVersionRecord(
            ref=SkillRef(sid, 1, rev, compute_skill_version_digest(sid, res)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            group_id=gid,
            variant_id="var-1",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=res,
            lineage=frozenset(),
            reuse_read_ack_count=0,
        )
        q_store.add_skill(rec, set_project_head=set_head)
        return rec

    low_v1 = _add_proj("skill-alpha-live", "grp-lq1", rev=1, set_head=True)

    # Round-7 M1: drive a real ReadAck on low_v1 while head, AND stage a pre-supersession ServedReceipt
    dlv_v1_live = q_store.create_delivery(refs.principal_x, refs.repo_x, "t-v1-live", (low_v1.ref,))
    r_v1_live = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v1.ref, delivery_id=dlv_v1_live, task_id="t-v1-live", now=q_store.now
    )
    assert isinstance(r_v1_live.served_receipt_id, str)
    q_store.record_usage(
        SkillUsageEvent(
            "u-low-v1-live",
            refs.owner_id,
            refs.repo_x,
            "t-v1-live",
            "grp-lq1",
            "var-1",
            low_v1.ref,
            "mcp_delivery",
            True,
            True,
            True,
            q_store.now,
            served_receipt_id=r_v1_live.served_receipt_id,
            read_ack_id="ack-low-v1-live",
            delivery_id=dlv_v1_live,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )
    assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1
    dlv_v1_sup = q_store.create_delivery(refs.principal_x, refs.repo_x, "t-v1-sup", (low_v1.ref,))
    r_v1_sup = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v1.ref, delivery_id=dlv_v1_sup, task_id="t-v1-sup", now=q_store.now
    )
    rcpt_v1_sup = r_v1_sup.served_receipt_id
    assert isinstance(rcpt_v1_sup, str)

    low_v2 = _add_proj("skill-alpha-live", "grp-lq1", rev=2, set_head=True)
    # Post-supersession Delivery retry AND delayed usage for pre-supersession low_v1 receipt stay rejected
    assert (
        q_store.get_artifact(
            refs.principal_x, refs.repo_x, low_v1.ref, delivery_id=dlv_v1_sup, task_id="t-v1-sup", now=q_store.now
        ).status
        == "no_longer_eligible"
    )
    q_store.record_usage(
        SkillUsageEvent(
            "u-low-v1-late",
            refs.owner_id,
            refs.repo_x,
            "t-v1-sup",
            "grp-lq1",
            "var-1",
            low_v1.ref,
            "mcp_delivery",
            True,
            True,
            True,
            q_store.now,
            served_receipt_id=rcpt_v1_sup,
            read_ack_id="ack-low-v1-late",
            delivery_id=dlv_v1_sup,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )
    assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1

    mid_v1 = _add_proj("skill-beta-live", "grp-lq2")
    high_v1 = _add_proj("skill-zeta-live", "grp-lq3")

    # Controls: unacknowledged (has_read_ack=False WITH non-empty read_ack_id), failed task, wrong principal
    dlv_noop = q_store.create_delivery(refs.principal_x, refs.repo_x, "t-noop", (low_v2.ref,))
    r_noop = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v2.ref, delivery_id=dlv_noop, task_id="t-noop", now=q_store.now
    )
    q_store.record_usage(
        SkillUsageEvent(
            "u-no-ack",
            refs.owner_id,
            refs.repo_x,
            "t-noop",
            "grp-lq1",
            "var-1",
            low_v2.ref,
            "mcp_delivery",
            True,
            False,
            True,
            q_store.now,
            served_receipt_id=getattr(r_noop, "served_receipt_id", None),
            read_ack_id="ack-noop-ignored",
            delivery_id=dlv_noop,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )
    dlv_fail = q_store.create_delivery(refs.principal_x, refs.repo_x, "t-fail", (low_v2.ref,))
    r_fail = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v2.ref, delivery_id=dlv_fail, task_id="t-fail", now=q_store.now
    )
    q_store.record_usage(
        SkillUsageEvent(
            "u-fail",
            refs.owner_id,
            refs.repo_x,
            "t-fail",
            "grp-lq1",
            "var-1",
            low_v2.ref,
            "mcp_delivery",
            True,
            True,
            False,
            q_store.now,
            served_receipt_id=getattr(r_fail, "served_receipt_id", None),
            read_ack_id="ack-fail",
            delivery_id=dlv_fail,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )
    dlv_wrong_p = q_store.create_delivery(refs.principal_x, refs.repo_x, "t-wrong-p", (low_v2.ref,))
    r_wrong_p = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v2.ref, delivery_id=dlv_wrong_p, task_id="t-wrong-p", now=q_store.now
    )
    q_store.record_usage(
        SkillUsageEvent(
            "u-wrong-p",
            refs.owner_id,
            refs.repo_x,
            "t-wrong-p",
            "grp-lq1",
            "var-1",
            low_v2.ref,
            "mcp_delivery",
            True,
            True,
            True,
            q_store.now,
            served_receipt_id=getattr(r_wrong_p, "served_receipt_id", None),
            read_ack_id="ack-wrong-p",
            delivery_id=dlv_wrong_p,
            principal_id=p_x_alt.principal_id,
        ),
        principal=p_x_alt,
    )
    assert q_store.skills[low_v2.ref].reuse_read_ack_count == 0

    def _drive_proj_ack(rec: SkillVersionRecord, ack_id: str, task_id: str, idx: int) -> None:
        dlv = q_store.create_delivery(refs.principal_x, refs.repo_x, task_id, (rec.ref,))
        rd = q_store.get_artifact(
            refs.principal_x, refs.repo_x, rec.ref, delivery_id=dlv, task_id=task_id, now=q_store.now
        )
        rcpt = getattr(rd, "served_receipt_id", None)
        assert isinstance(rcpt, str)
        q_store.record_usage(
            SkillUsageEvent(
                f"u-{rec.ref.skill_id}-{idx}",
                refs.owner_id,
                refs.repo_x,
                task_id,
                rec.group_id,
                rec.variant_id,
                rec.ref,
                "mcp_delivery",
                True,
                True,
                True,
                q_store.now,
                served_receipt_id=rcpt,
                read_ack_id=ack_id,
                delivery_id=dlv,
                principal_id=refs.principal_x.principal_id,
            ),
            principal=refs.principal_x,
        )
        # Replaying same rcpt with new ack_id or reusing same ack_id with fresh delivery stays 1-to-1!
        q_store.record_usage(
            SkillUsageEvent(
                f"u-{rec.ref.skill_id}-dup-{idx}",
                refs.owner_id,
                refs.repo_x,
                task_id,
                rec.group_id,
                rec.variant_id,
                rec.ref,
                "mcp_delivery",
                True,
                True,
                True,
                q_store.now,
                served_receipt_id=rcpt,
                read_ack_id=f"{ack_id}-replay",
                delivery_id=dlv,
                principal_id=refs.principal_x.principal_id,
            ),
            principal=refs.principal_x,
        )

    nom_refs = [c.skill_ref for c in q_store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-lq1")]
    assert nom_refs == [low_v2.ref]
    _drive_proj_ack(low_v2, "ack-low-0", "task-low-0", 0)
    # Cross-repo delivery for low_v2 is denied (NOT_FOUND); superseded low_v1 stays excluded & unincremented
    with pytest.raises(BrainError):
        q_store.create_delivery(refs.principal_y, refs.repo_y, "task-cross", (low_v2.ref,))
    assert q_store.skills[low_v1.ref].reuse_read_ack_count == 1
    assert all(r.ref != low_v1.ref for r in q_store.promotion_queue(refs.owner_id, refs.repo_x))
    for k in range(3):
        _drive_proj_ack(mid_v1, f"ack-mid-{k}", f"task-mid-{k}", k)
    for k in range(6):
        _drive_proj_ack(high_v1, f"ack-high-{k}", f"task-high-{k}", k)
    # Reusing already-consumed read_ack_id on a new delivery for low_v2 does NOT increment count
    dlv_dup_ack = q_store.create_delivery(refs.principal_x, refs.repo_x, "task-low-dup-ack", (low_v2.ref,))
    rd_dup_ack = q_store.get_artifact(
        refs.principal_x, refs.repo_x, low_v2.ref, delivery_id=dlv_dup_ack, task_id="task-low-dup-ack", now=q_store.now
    )
    q_store.record_usage(
        SkillUsageEvent(
            "u-low-dup-ack",
            refs.owner_id,
            refs.repo_x,
            "task-low-dup-ack",
            low_v2.group_id,
            low_v2.variant_id,
            low_v2.ref,
            "mcp_delivery",
            True,
            True,
            True,
            q_store.now,
            served_receipt_id=getattr(rd_dup_ack, "served_receipt_id", None),
            read_ack_id="ack-high-0",
            delivery_id=dlv_dup_ack,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )

    ranked = q_store.promotion_queue(refs.owner_id, refs.repo_x)
    assert [(r.ref.skill_id, r.reuse_read_ack_count) for r in ranked] == [
        ("skill-zeta-live", 6),
        ("skill-beta-live", 3),
        ("skill-alpha-live", 1),
    ]


def test_default_threshold_config_bounds_and_apply_enforces_live_store_policy() -> None:
    """Round-6 F4: threshold bounds reject <1/bools and evaluate/apply enforce live store policy."""
    bad_zero: Any = 0
    bad_neg: Any = -1
    bad_bool: Any = True
    for kwargs in (
        {"min_read_acks": bad_zero},
        {"min_read_acks": bad_neg},
        {"min_read_acks": bad_bool},
        {"min_distinct_repos": bad_zero},
        {"min_distinct_tasks_single_repo": bad_bool},
    ):
        with pytest.raises(BrainError) as cfg_err:
            DefaultThresholdConfig(**kwargs)
        assert cfg_err.value.code is ErrorCode.INVALID_INPUT
    for bad_idle in (0, -5, True):
        with pytest.raises(BrainError) as dorm_cfg_err:
            DormantThresholdConfig(idle_days=bad_idle)
        assert dorm_cfg_err.value.code is ErrorCode.INVALID_INPUT

    # Evaluate against default store policy (5) using weak caller config (3) -> threshold_below_store_policy
    store, refs, _var_a, var_b = _setup_default_group_with_evidence(3, 3)
    weak_cfg = DefaultThresholdConfig(min_read_acks=3)
    ev_below = store.evaluate_default_switch(refs.owner_id, "grp-def", "var-b", config=weak_cfg)
    assert ev_below.eligible is False
    assert ev_below.reason == "threshold_below_store_policy"
    assert ev_below.proposal is None

    # Allow 3 temporarily to sign a proposal, then tighten store threshold policy -> apply refuses
    store.set_default_threshold_config(weak_cfg)
    ev = store.evaluate_default_switch(refs.owner_id, "grp-def", "var-b", config=weak_cfg)
    assert ev.eligible is True and ev.proposal is not None
    sig, msg = _signed_default_switch(store, refs, ev.proposal)

    store.set_default_threshold_config(DefaultThresholdConfig(min_read_acks=5))
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as pol_err:
        store.apply_default_switch(refs.operator_cli, ev.proposal, msg, refs.signer.signer_id, sig, now=store.now)
    assert pol_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "threshold_policy_changed" in pol_err.value.message
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))


def test_pre_promotion_project_and_dormant_receipts_never_promote_or_requalify() -> None:
    """Round-7 F1: PROJECT/DORMANT receipts & cross-variant ack IDs never qualify OWNER default switches."""
    store, refs = build_repo_xy_batch_dataset()
    def_res = (SkillResource("SKILL.md", b"# Default F1\nBaseline owner default.\n"),)
    cand_res = (SkillResource("SKILL.md", b"# Candidate F1\nProject before promotion.\n"),)
    var_def = SkillVersionRecord(
        ref=SkillRef("skill-f1-def", 1, 1, compute_skill_version_digest("skill-f1-def", def_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-f1",
        variant_id="var-def",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=def_res,
        lineage=frozenset(),
    )
    proj_cand = SkillVersionRecord(
        ref=SkillRef("skill-f1-cand", 1, 1, compute_skill_version_digest("skill-f1-cand", cand_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-f1",
        variant_id="var-cand",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=cand_res,
        lineage=frozenset(),
    )
    store.add_skill(var_def, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-f1", "var-def")
    store.add_skill(proj_cand, set_project_head=True, set_owner_head=False)

    # 1. Accrue 5 PROJECT ReadAcks on repo-x plus a 6th issued PROJECT ServedReceipt withheld until after promotion
    for idx in range(5):
        _record_delivery_usage(
            store,
            refs.principal_x,
            refs.repo_x,
            proj_cand,
            event_id=f"u-f1-proj-{idx}",
            task_id=f"task-f1-proj-{idx}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=f"ack-f1-proj-{idx}",
        )
    assert store.skills[proj_cand.ref].reuse_read_ack_count == 5
    dlv_delayed = store.create_delivery(refs.principal_x, refs.repo_x, "task-f1-delayed", (proj_cand.ref,))
    r_delayed = store.get_artifact(
        refs.principal_x, refs.repo_x, proj_cand.ref, delivery_id=dlv_delayed, task_id="task-f1-delayed", now=store.now
    )
    rcpt_delayed = r_delayed.served_receipt_id
    assert isinstance(rcpt_delayed, str)

    # Promote proj_cand -> same SkillRef becomes OWNER scope; pre-promotion & delayed PROJECT acks MUST NOT count!
    manifest, sig, msg = _signed_batch(store, refs, (proj_cand,))
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    store.record_usage(
        SkillUsageEvent(
            "u-f1-proj-delayed",
            refs.owner_id,
            refs.repo_x,
            "task-f1-delayed",
            "grp-f1",
            "var-cand",
            proj_cand.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now,
            served_receipt_id=rcpt_delayed,
            read_ack_id="ack-f1-proj-delayed",
            delivery_id=dlv_delayed,
            principal_id=refs.principal_x.principal_id,
        ),
        principal=refs.principal_x,
    )
    ev_pre = store.evaluate_default_switch(
        refs.owner_id, "grp-f1", "var-cand", config=DefaultThresholdConfig(min_distinct_repos=1)
    )
    assert ev_pre.valid_read_ack_count == 0
    assert ev_pre.eligible is False

    # 2. Cross-variant read_ack_id collision: incumbent var-def consumes "ack-f1-shared" before var-cand tries it
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        var_def,
        event_id="u-f1-def-shared",
        task_id="task-f1-def-shared",
        observed_at=store.now,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-f1-shared",
    )
    p_c1 = Principal("p-f1-c1", refs.owner_id, "codex", "mac-f1-c1")
    p_c2 = Principal("p-f1-c2", refs.owner_id, "codex", "mac-f1-c2")
    store.register_repo(RepoPolicy("repo-f1-c1", refs.owner_id), principals=(p_c1,))
    store.register_repo(RepoPolicy("repo-f1-c2", refs.owner_id), principals=(p_c2,))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-f1-c1", "grp-f1", proj_cand.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-f1-c2", "grp-f1", proj_cand.ref))
    for k, ack_id in enumerate(
        ("ack-f1-shared", "ack-f1-cand-1", "ack-f1-cand-2", "ack-f1-cand-3", "ack-f1-cand-4")
    ):
        _record_delivery_usage(
            store,
            p_c1 if k % 2 == 0 else p_c2,
            "repo-f1-c1" if k % 2 == 0 else "repo-f1-c2",
            proj_cand,
            event_id=f"u-f1-owner-{k}",
            task_id=f"task-f1-owner-{k}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=ack_id,
        )
    ev_shared = store.evaluate_default_switch(refs.owner_id, "grp-f1", "var-cand")
    assert ev_shared.valid_read_ack_count == 4
    assert ev_shared.eligible is False

    # 3. Receipt issued during DORMANT pinned delivery neither refreshes dormancy nor counts post-restore
    dorm_res = (SkillResource("SKILL.md", b"# Dormant F1\nPinned dormant.\n"),)
    var_dorm = SkillVersionRecord(
        ref=SkillRef("skill-f1-dorm", 1, 1, compute_skill_version_digest("skill-f1-dorm", dorm_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-f1-dorm",
        variant_id="var-dorm",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=dorm_res,
        lineage=frozenset(),
    )
    store.add_skill(var_dorm, set_project_head=False, set_owner_head=True)
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-f1-dorm", var_dorm.ref))
    store.sweep_dormant_variants(
        refs.owner_id, now=store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS), config=DormantThresholdConfig()
    )
    t_dorm_read = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 5)
    assert store.variant_activity[(refs.owner_id, "grp-f1-dorm", "var-dorm")] == store.now
    _record_delivery_usage(
        store,
        refs.principal_x,
        refs.repo_x,
        var_dorm,
        event_id="u-f1-while-dormant",
        task_id="task-f1-dorm",
        observed_at=t_dorm_read,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-f1-while-dormant",
    )
    assert store.variant_activity[(refs.owner_id, "grp-f1-dorm", "var-dorm")] == store.now
    store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-f1-dorm", "var-dorm", now=t_dorm_read)
    ev_dorm = store.evaluate_default_switch(
        refs.owner_id,
        "grp-f1-dorm",
        "var-dorm",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_dorm.valid_read_ack_count == 0
    assert ev_dorm.eligible is False


def test_delivery_served_receipt_refreshes_dormancy_on_issuance_and_explicit_receipt_isolation() -> None:
    """Round-7 F2: OK OWNER delivery ServedReceipt refreshes dormancy at issuance; explicit reads stay isolated."""
    store, refs = build_repo_xy_batch_dataset()
    res_o = (SkillResource("SKILL.md", b"# Owner Live F2\nDelivery vs explicit.\n"),)
    var_o = SkillVersionRecord(
        ref=SkillRef("skill-f2-o", 1, 1, compute_skill_version_digest("skill-f2-o", res_o)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-f2",
        variant_id="var-o",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_o,
        lineage=frozenset(),
    )
    res_p = (SkillResource("SKILL.md", b"# Proj Live F2\nQueue isolation.\n"),)
    var_p = SkillVersionRecord(
        ref=SkillRef("skill-f2-p", 1, 1, compute_skill_version_digest("skill-f2-p", res_p)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-f2-p",
        variant_id="var-p",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_p,
        lineage=frozenset(),
    )
    store.add_skill(var_o, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-f2", "var-o")
    store.add_skill(var_p, set_project_head=True, set_owner_head=False)

    # 1. Explicit get_artifact records ServedReceipt(read_mode="explicit") and never counts or refreshes dormancy
    t_89 = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS - 1)
    exp_o = store.get_artifact(refs.principal_y, refs.repo_y, var_o.ref, now=t_89)
    assert exp_o.status == "ok" and exp_o.read_mode == "explicit"
    assert isinstance(exp_o.served_receipt_id, str)
    assert store.issued_served_receipts[exp_o.served_receipt_id].read_mode == "explicit"
    assert store.variant_activity[(refs.owner_id, "grp-f2", "var-o")] == store.now

    exp_p = store.get_artifact(refs.principal_x, refs.repo_x, var_p.ref, now=t_89)
    assert exp_p.status == "ok" and isinstance(exp_p.served_receipt_id, str)
    assert store.issued_served_receipts[exp_p.served_receipt_id].read_mode == "explicit"
    for ev_id, tgt_rec, repo_id, prin, rcpt_id, dlv_id in (
        ("u-f2-exp-o", var_o, refs.repo_y, refs.principal_y, exp_o.served_receipt_id, None),
        ("u-f2-exp-fake-dlv", var_o, refs.repo_y, refs.principal_y, exp_o.served_receipt_id, "dlv-fake"),
        ("u-f2-exp-p", var_p, refs.repo_x, refs.principal_x, exp_p.served_receipt_id, None),
    ):
        store.record_usage(
            SkillUsageEvent(
                ev_id,
                refs.owner_id,
                repo_id,
                "task-f2-exp",
                tgt_rec.group_id,
                tgt_rec.variant_id,
                tgt_rec.ref,
                "mcp_delivery",
                True,
                True,
                True,
                t_89,
                served_receipt_id=rcpt_id,
                read_ack_id=f"ack-{ev_id}",
                delivery_id=dlv_id,
                principal_id=prin.principal_id,
            ),
            principal=prin,
        )
    assert store.skills[var_p.ref].reuse_read_ack_count == 0
    assert (
        store.evaluate_default_switch(
            refs.owner_id,
            "grp-f2",
            "var-o",
            config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
        ).valid_read_ack_count
        == 0
    )

    # 2. Active OWNER delivery ServedReceipt at day 89 WITH ZERO record_usage calls prevents day-90 dormancy
    dlv_keepalive = store.create_delivery(refs.principal_y, refs.repo_y, "task-f2-keep", (var_o.ref,))
    r_keepalive = store.get_artifact(
        refs.principal_y, refs.repo_y, var_o.ref, delivery_id=dlv_keepalive, task_id="task-f2-keep", now=t_89
    )
    assert r_keepalive.status == "ok" and isinstance(r_keepalive.served_receipt_id, str)
    assert store.issued_served_receipts[r_keepalive.served_receipt_id].read_mode == "delivery"
    assert store.variant_activity[(refs.owner_id, "grp-f2", "var-o")] == t_89
    assert (
        store.sweep_dormant_variants(
            refs.owner_id, now=store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS), config=DormantThresholdConfig()
        )
        == ()
    )
    # 3. After full idle from t_89 it sweeps DORMANT; historical explicit read records explicit receipt only
    t_dorm = t_89 + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    assert var_o.ref in store.sweep_dormant_variants(refs.owner_id, now=t_dorm, config=DormantThresholdConfig())
    t_hist = t_dorm + timedelta(days=5)
    exp_hist = store.get_artifact(refs.principal_y, refs.repo_y, var_o.ref, now=t_hist)
    assert exp_hist.status == "ok" and isinstance(exp_hist.served_receipt_id, str)
    assert store.issued_served_receipts[exp_hist.served_receipt_id].read_mode == "explicit"
    assert store.skills[var_o.ref].status is SkillStatus.DORMANT
    assert store.variant_activity[(refs.owner_id, "grp-f2", "var-o")] == t_89


def test_stricter_default_threshold_config_than_store_policy_succeeds_on_evaluate_and_apply() -> None:
    """Round-7 F3: stricter caller DefaultThresholdConfig passes unless policy tightens past it."""
    store, refs, var_a, var_b = _setup_default_group_with_evidence(6, 6)
    # Store policy stays at defaults (5, 2, 3, True); caller demands stricter (6, 2, 4, True)
    strict_cfg = DefaultThresholdConfig(min_read_acks=6, min_distinct_repos=2, min_distinct_tasks_single_repo=4)
    ev = store.evaluate_default_switch(refs.owner_id, "grp-def", "var-b", config=strict_cfg)
    assert ev.eligible is True and ev.proposal is not None
    sig, msg = _signed_default_switch(store, refs, ev.proposal)
    assert (
        store.apply_default_switch(refs.operator_cli, ev.proposal, msg, refs.signer.signer_id, sig, now=store.now)
        == "var-b"
    )
    assert store.owner_defaults[(refs.owner_id, "grp-def")] == "var-b"

    # Separate setup: proposal strict at 6 (vs store 5) is refused if store policy subsequently tightens to 7
    store2, refs2, _var_a2, _var_b2 = _setup_default_group_with_evidence(6, 6)
    ev2 = store2.evaluate_default_switch(refs2.owner_id, "grp-def", "var-b", config=strict_cfg)
    assert ev2.eligible is True and ev2.proposal is not None
    sig2, msg2 = _signed_default_switch(store2, refs2, ev2.proposal)
    store2.set_default_threshold_config(DefaultThresholdConfig(min_read_acks=7))
    rp2 = {refs2.repo_x: refs2.principal_x, refs2.repo_y: refs2.principal_y}
    before2 = store2.capture_state(repo_principals=rp2)
    with pytest.raises(BrainError) as tight_err:
        store2.apply_default_switch(
            refs2.operator_cli, ev2.proposal, msg2, refs2.signer.signer_id, sig2, now=store2.now
        )
    assert tight_err.value.code is ErrorCode.REVISION_CONFLICT
    assert "threshold_policy_changed" in tight_err.value.message
    assert_promotion_state_unchanged(before2, store2.capture_state(repo_principals=rp2))


def test_skill_revocation_redacts_across_all_scopes_pins_and_flows() -> None:
    """Round-7 F4 (§8.7, §20 case 86): explicit skill revocation blocks read/pin/search/queue/promote/merge/default."""
    store, refs = build_repo_xy_batch_dataset()
    # Add an unaffected control OWNER skill to ensure revocation stays strictly scoped to revoked refs
    ctrl_res = (SkillResource("SKILL.md", b"# Clean Control\nStays active and readable.\n"),)
    ctrl_owner = SkillVersionRecord(
        ref=SkillRef("skill-ctrl-ok", 1, 1, compute_skill_version_digest("skill-ctrl-ok", ctrl_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-ctrl",
        variant_id="var-ctrl",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=ctrl_res,
        lineage=frozenset(),
    )
    store.add_skill(ctrl_owner, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-ctrl", "var-ctrl")

    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)

    # Pre-existing deliveries on pinned alpha_v1, unpinned owner default beta_v1, stale-pin repo-z, & PROJECT gamma_v1
    p_z = Principal("p-z-codex", refs.owner_id, "codex", "mac-z")
    store.register_repo(RepoPolicy("repo-z-pin", refs.owner_id), principals=(p_z,))
    dlv_x_pin = store.create_delivery(refs.principal_x, refs.repo_x, "task-rev-x1", (refs.alpha_v1.ref,))
    dlv_y_beta = store.create_delivery(refs.principal_y, refs.repo_y, "task-rev-yb", (refs.beta_v1.ref,))
    dlv_z_beta = store.create_delivery(p_z, "repo-z-pin", "task-rev-zb", (refs.beta_v1.ref,))
    dlv_x_gamma = store.create_delivery(refs.principal_x, refs.repo_x, "task-rev-xg", (refs.gamma_v1.ref,))

    # Build alt_b + same-digest variants across revision, revision_epoch, & skill_id BEFORE revoking beta_v1
    alt_b_res = (SkillResource("SKILL.md", b"# Beta Alt Rev\nCandidate.\n"),)
    alt_b = SkillVersionRecord(
        ref=SkillRef("skill-beta-rev-alt", 1, 1, compute_skill_version_digest("skill-beta-rev-alt", alt_b_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta",
        variant_id="var-beta-alt",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=alt_b_res,
        lineage=frozenset(),
    )
    store.add_skill(alt_b, set_project_head=False, set_owner_head=True)
    # Shift ONLY repo-z-pin onto alt_b (keep repo-y UNPINNED on grp-beta!) -> redacted beats no_longer_eligible
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-z-pin", "grp-beta", alt_b.ref))

    # Same-digest variants across different revision, revision_epoch, and skill_id
    beta_rev2_same_dig = SkillVersionRecord(
        ref=SkillRef("skill-beta", 1, 2, refs.beta_v1.ref.digest),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta-rev2",
        variant_id="var-rev2",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=refs.beta_v1.resources,
        lineage=frozenset(),
    )
    beta_ep2_same_dig = SkillVersionRecord(
        ref=SkillRef("skill-beta", 2, 1, refs.beta_v1.ref.digest),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-beta-ep2",
        variant_id="var-ep2",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=refs.beta_v1.resources,
        lineage=frozenset(),
    )
    other_id_same_dig = SkillVersionRecord(
        ref=SkillRef("skill-beta-clone", 1, 1, refs.beta_v1.ref.digest),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta-clone",
        variant_id="var-clone",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=refs.beta_v1.resources,
        lineage=frozenset(),
    )
    store.add_skill(beta_rev2_same_dig, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-beta-rev2", "var-rev2")
    store.add_skill(beta_ep2_same_dig, set_project_head=True, set_owner_head=False)
    store.add_skill(other_id_same_dig, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-beta-clone", "var-clone")
    dlv_same_rev2 = store.create_delivery(refs.principal_y, refs.repo_y, "task-same-rev2", (beta_rev2_same_dig.ref,))
    dlv_same_ep2 = store.create_delivery(refs.principal_x, refs.repo_x, "task-same-ep2", (beta_ep2_same_dig.ref,))

    # Build merge & default-switch fixtures for same-digest sibling BEFORE revoking beta_v1
    clean_b_res = (SkillResource("SKILL.md", b"# Merge Partner\nClean partner.\n"),)
    clean_b = SkillVersionRecord(
        ref=SkillRef("skill-beta-partner", 1, 1, compute_skill_version_digest("skill-beta-partner", clean_b_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta-rev2",
        variant_id="var-partner",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=clean_b_res,
        lineage=frozenset(),
    )
    store.add_skill(clean_b, set_project_head=False, set_owner_head=True)
    same_dig_merge = store.propose_variant_merge(
        refs.operator_cli,
        proposal_id="merge-same-dig-rev",
        owner_id=refs.owner_id,
        group_id="grp-beta-rev2",
        variant_a_ref=beta_rev2_same_dig.ref,
        variant_b_ref=clean_b.ref,
        new_skill_id="skill-beta-rev2-merged",
        new_variant_id="var-merged",
        merged_resources=(SkillResource("SKILL.md", b"# Merged\nClean merged body.\n"),),
    )
    same_dig_m_sig, same_dig_m_msg = _signed_merge(store, refs, same_dig_merge)
    store.set_owner_default(refs.owner_id, "grp-beta-rev2", "var-partner")
    p_d1 = Principal("p-rev-d1", refs.owner_id, "codex", "mac-rd1")
    p_d2 = Principal("p-rev-d2", refs.owner_id, "codex", "mac-rd2")
    store.register_repo(RepoPolicy("repo-rev-d1", refs.owner_id), principals=(p_d1,))
    store.register_repo(RepoPolicy("repo-rev-d2", refs.owner_id), principals=(p_d2,))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-rev-d1", "grp-beta-rev2", beta_rev2_same_dig.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-rev-d2", "grp-beta-rev2", beta_rev2_same_dig.ref))
    for k in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            store,
            p_d1 if k % 2 == 0 else p_d2,
            "repo-rev-d1" if k % 2 == 0 else "repo-rev-d2",
            beta_rev2_same_dig,
            event_id=f"u-rev-sdig-{k}",
            task_id=f"task-rev-sdig-{k}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=f"ack-rev-sdig-{k}",
        )
    same_dig_def_ev = store.evaluate_default_switch(refs.owner_id, "grp-beta-rev2", "var-rev2")
    assert same_dig_def_ev.eligible is True and same_dig_def_ev.proposal is not None
    same_dig_d_sig, same_dig_d_msg = _signed_default_switch(store, refs, same_dig_def_ev.proposal)

    clean_clone_res = (SkillResource("SKILL.md", b"# Clone Partner\nClean clone partner.\n"),)
    clean_clone_dig = compute_skill_version_digest("skill-beta-clone-partner", clean_clone_res)
    clean_clone = SkillVersionRecord(
        ref=SkillRef("skill-beta-clone-partner", 1, 1, clean_clone_dig),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-beta-clone",
        variant_id="var-clone-partner",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=clean_clone_res,
        lineage=frozenset(),
    )
    store.add_skill(clean_clone, set_project_head=False, set_owner_head=True)

    # Unpinned repo-y nominates ONLY default beta_v1 while pinned repo-z-pin nominates same-group alt_b BEFORE revoke
    assert [c.skill_ref for c in store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-beta")] == [
        refs.beta_v1.ref
    ]
    assert [c.skill_ref for c in store.prepare_task(p_z, "repo-z-pin", group_id="grp-beta")] == [alt_b.ref]

    store.revoke_skill(refs.alpha_v1.ref)
    store.revoke_skill(refs.beta_v1.ref)
    store.revoke_skill(refs.gamma_v1.ref)

    for read_res in (
        store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref),
        store.get_artifact(
            refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=dlv_x_pin, task_id="task-rev-x1"
        ),
        store.get_artifact(refs.principal_y, refs.repo_y, refs.beta_v1.ref),
        store.get_artifact(
            refs.principal_y, refs.repo_y, refs.beta_v1.ref, delivery_id=dlv_y_beta, task_id="task-rev-yb"
        ),
        store.get_artifact(p_z, "repo-z-pin", refs.beta_v1.ref, delivery_id=dlv_z_beta, task_id="task-rev-zb"),
        store.get_artifact(refs.principal_x, refs.repo_x, refs.gamma_v1.ref),
        store.get_artifact(
            refs.principal_x, refs.repo_x, refs.gamma_v1.ref, delivery_id=dlv_x_gamma, task_id="task-rev-xg"
        ),
        store.get_artifact(refs.principal_y, refs.repo_y, beta_rev2_same_dig.ref),
        store.get_artifact(
            refs.principal_y, refs.repo_y, beta_rev2_same_dig.ref, delivery_id=dlv_same_rev2, task_id="task-same-rev2"
        ),
        store.get_artifact(refs.principal_x, refs.repo_x, beta_ep2_same_dig.ref),
        store.get_artifact(
            refs.principal_x, refs.repo_x, beta_ep2_same_dig.ref, delivery_id=dlv_same_ep2, task_id="task-same-ep2"
        ),
        store.get_artifact(refs.principal_y, refs.repo_y, other_id_same_dig.ref),
    ):
        assert read_res.status == "redacted"
        assert read_res.resources == {}
        assert read_res.served_receipt_id is None

    # prepare_task refuses pinned alpha_v1, unpinned default beta_v1, and same-digest siblings
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-alpha") == []
    assert store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-beta") == []
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-gamma") == []
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-beta-ep2") == []
    assert store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-beta-clone") == []
    assert [c.skill_ref for c in store.prepare_task(p_z, "repo-z-pin", group_id="grp-beta")] == [alt_b.ref]
    seen_y = {c.skill_ref for c in store.search_knowledge(refs.principal_y, refs.repo_y)}
    seen_x = {c.skill_ref for c in store.search_knowledge(refs.principal_x, refs.repo_x)}
    assert {refs.beta_v1.ref, beta_rev2_same_dig.ref, other_id_same_dig.ref}.isdisjoint(seen_y)
    assert {refs.gamma_v1.ref, beta_ep2_same_dig.ref}.isdisjoint(seen_x)
    assert store.promotion_queue(refs.owner_id, refs.repo_x) == []

    # Same-digest batch promotion, merge, and default switch fail closed with QUARANTINED
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    same_ep2_man, same_ep2_sig, same_ep2_msg = _signed_batch(store, refs, (beta_ep2_same_dig,))
    before_ep2 = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as ep2_err:
        store.commit_batch_promotion(
            refs.operator_cli, same_ep2_man, same_ep2_msg, refs.signer.signer_id, same_ep2_sig, now=store.now
        )
    assert ep2_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(before_ep2, store.capture_state(repo_principals=rp))

    with pytest.raises(BrainError) as mp_err:
        store.propose_variant_merge(
            refs.operator_cli,
            proposal_id="merge-clone-prop",
            owner_id=refs.owner_id,
            group_id="grp-beta-clone",
            variant_a_ref=other_id_same_dig.ref,
            variant_b_ref=clean_clone.ref,
            new_skill_id="skill-beta-clone-merged",
            new_variant_id="var-clone-merged",
            merged_resources=(SkillResource("SKILL.md", b"# Clone Merge\nBlocked.\n"),),
        )
    assert mp_err.value.code is ErrorCode.QUARANTINED

    before_sdm = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as sdm_err:
        store.approve_variant_merge(
            refs.operator_cli,
            same_dig_merge.proposal_id,
            same_dig_m_msg,
            refs.signer.signer_id,
            same_dig_m_sig,
            now=store.now,
        )
    assert sdm_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(before_sdm, store.capture_state(repo_principals=rp))

    assert store.evaluate_default_switch(refs.owner_id, "grp-beta-rev2", "var-rev2").eligible is False
    before_sdd = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as sdd_err:
        store.apply_default_switch(
            refs.operator_cli,
            same_dig_def_ev.proposal,
            same_dig_d_msg,
            refs.signer.signer_id,
            same_dig_d_sig,
            now=store.now,
        )
    assert sdd_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(before_sdd, store.capture_state(repo_principals=rp))

    # Unaffected control OWNER skill still serves exact bytes
    ctrl_read = store.get_artifact(refs.principal_y, refs.repo_y, ctrl_owner.ref)
    assert ctrl_read.status == "ok" and ctrl_read.resources == {r.name: r.content for r in ctrl_owner.resources}

    # Revoked PROJECT item blocked from batch promotion; revoked OWNER item blocked from merge & default switch
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    bad_man, bad_sig, bad_msg = _signed_batch(store, refs, (refs.gamma_v1,))
    before_b = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as b_err:
        store.commit_batch_promotion(refs.operator_cli, bad_man, bad_msg, refs.signer.signer_id, bad_sig, now=store.now)
    assert b_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(before_b, store.capture_state(repo_principals=rp))

    m_store, m_refs, m_a, m_b = _setup_deploy_merge_fixture()
    m_prop = m_store.propose_variant_merge(
        m_refs.operator_cli,
        proposal_id="merge-rev-1",
        owner_id=m_refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=m_a.ref,
        variant_b_ref=m_b.ref,
        new_skill_id="skill-deploy-rev",
        new_variant_id="var-rev",
        merged_resources=(SkillResource("SKILL.md", b"# Deploy\nRevoke test.\n"),),
    )
    m_sig, m_msg = _signed_merge(m_store, m_refs, m_prop)
    m_store.revoke_skill(m_a.ref)
    m_rp = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    m_before = m_store.capture_state(repo_principals=m_rp)
    with pytest.raises(BrainError) as m_err:
        m_store.approve_variant_merge(
            m_refs.operator_cli, m_prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
        )
    assert m_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(m_before, m_store.capture_state(repo_principals=m_rp))

    d_store, d_refs, _da, d_cand = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    d_ev = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b")
    assert d_ev.eligible is True and d_ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, d_ev.proposal)
    d_store.revoke_skill(d_cand.ref)
    assert d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-b").eligible is False
    d_rp = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    d_before = d_store.capture_state(repo_principals=d_rp)
    with pytest.raises(BrainError) as d_err:
        d_store.apply_default_switch(
            d_refs.operator_cli, d_ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_err.value.code is ErrorCode.QUARANTINED
    assert_promotion_state_unchanged(d_before, d_store.capture_state(repo_principals=d_rp))


def test_dormant_time_usage_stays_unadmitted_and_revoked_ack_id_stays_blocked() -> None:
    """Round-8 F1: DORMANT-time usage stays excluded post-restore; ack IDs stay blocked on revoke."""
    store, refs = build_repo_xy_batch_dataset()
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}

    # Part A: OWNER/ACTIVE delivery ServedReceipt whose record_usage arrives while DORMANT must not count after restore
    res_dorm = (SkillResource("SKILL.md", b"# Dorm Late F1\nActive read before sweep.\n"),)
    var_dorm = SkillVersionRecord(
        ref=SkillRef("skill-r8-dorm", 1, 1, compute_skill_version_digest("skill-r8-dorm", res_dorm)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r8-dorm",
        variant_id="var-dorm",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_dorm,
        lineage=frozenset(),
    )
    store.add_skill(var_dorm, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r8-dorm", "var-dorm")
    dlv_pre_ack = store.create_delivery(refs.principal_y, refs.repo_y, "task-r8-pre-ack", (var_dorm.ref,))
    r_pre_ack = store.get_artifact(
        refs.principal_y, refs.repo_y, var_dorm.ref, delivery_id=dlv_pre_ack, task_id="task-r8-pre-ack", now=store.now
    )
    assert isinstance(r_pre_ack.served_receipt_id, str)
    dlv_pre_noack = store.create_delivery(refs.principal_y, refs.repo_y, "task-r8-pre-noack", (var_dorm.ref,))
    r_pre_noack = store.get_artifact(
        refs.principal_y,
        refs.repo_y,
        var_dorm.ref,
        delivery_id=dlv_pre_noack,
        task_id="task-r8-pre-noack",
        now=store.now,
    )
    assert isinstance(r_pre_noack.served_receipt_id, str)

    t_sweep = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    assert var_dorm.ref in store.sweep_dormant_variants(refs.owner_id, now=t_sweep, config=DormantThresholdConfig())

    dorm_events: list[SkillUsageEvent] = []
    for ev_id, task_id, rcpt_id, dlv_id, has_ack, ack_id in (
        ("u-r8-while-dorm-ack", "task-r8-pre-ack", r_pre_ack.served_receipt_id, dlv_pre_ack, True, "ack-r8-dorm"),
        ("u-r8-while-dorm-noack", "task-r8-pre-noack", r_pre_noack.served_receipt_id, dlv_pre_noack, False, None),
    ):
        ev = SkillUsageEvent(
            ev_id,
            refs.owner_id,
            refs.repo_y,
            task_id,
            "grp-r8-dorm",
            "var-dorm",
            var_dorm.ref,
            "mcp_delivery",
            has_ack,
            True,
            True,
            t_sweep + timedelta(days=1),
            served_receipt_id=rcpt_id,
            read_ack_id=ack_id,
            delivery_id=dlv_id,
            principal_id=refs.principal_y.principal_id,
        )
        dorm_events.append(ev)
        store.record_usage(ev, principal=refs.principal_y)
    store.restore_dormant_variant(
        refs.operator_cli, refs.owner_id, "grp-r8-dorm", "var-dorm", now=t_sweep + timedelta(days=2)
    )
    admitted_pre_replay = frozenset(store.admitted_owner_delivery_indices)
    refreshed_pre_replay = frozenset(store.dormancy_refreshed_receipts)
    activity_pre_replay = store.variant_activity[(refs.owner_id, "grp-r8-dorm", "var-dorm")]
    # Round-9 F1: exact replay and same-event_id retry post-restore must never retroactively admit DORMANT-time events
    for replay_ev in (
        *dorm_events,
        replace(dorm_events[0], observed_at=t_sweep + timedelta(days=3), read_ack_id="ack-r9-retry-alt"),
    ):
        store.record_usage(replay_ev, principal=refs.principal_y)
    assert store.admitted_owner_delivery_indices == admitted_pre_replay
    assert store.dormancy_refreshed_receipts == refreshed_pre_replay
    assert store.variant_activity[(refs.owner_id, "grp-r8-dorm", "var-dorm")] == activity_pre_replay
    ev_dorm = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r8-dorm",
        "var-dorm",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_dorm.valid_read_ack_count == 0
    assert ev_dorm.ignored_served_only_count == 0
    assert ev_dorm.eligible is False

    # Part B: Admitted OWNER/ACTIVE ack IDs stay consumed after source revoke, quarantine, or sweep
    p_b1 = Principal("p-r8-b1", refs.owner_id, "codex", "mac-r8-b1")
    p_b2 = Principal("p-r8-b2", refs.owner_id, "codex", "mac-r8-b2")
    store.register_repo(RepoPolicy("repo-r8-b1", refs.owner_id), principals=(p_b1,))
    store.register_repo(RepoPolicy("repo-r8-b2", refs.owner_id), principals=(p_b2,))

    def _mk_owner_var(sid: str, gid: str, vid: str, body: bytes) -> SkillVersionRecord:
        rs = (SkillResource("SKILL.md", body),)
        rec = SkillVersionRecord(
            ref=SkillRef(sid, 1, 1, compute_skill_version_digest(sid, rs)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_y,
            group_id=gid,
            variant_id=vid,
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=rs,
            lineage=frozenset(),
        )
        store.add_skill(rec, set_project_head=False, set_owner_head=True)
        store.set_owner_default(refs.owner_id, gid, vid)
        return rec

    v_rev = _mk_owner_var("skill-r8-rev", "grp-r8-a", "var-a", b"# Var A\nWill revoke.\n")
    v_quar = _mk_owner_var("skill-r8-quar", "grp-r8-q", "var-q", b"# Var Q\nWill quarantine.\n")
    v_sleep = _mk_owner_var("skill-r8-sleep", "grp-r8-s", "var-s", b"# Var S\nWill sweep dormant.\n")

    for rec, ack_id in (
        (v_rev, "ack-r8-rev-dup"),
        (v_quar, "ack-r8-quar-dup"),
        (v_sleep, "ack-r8-dorm-dup"),
    ):
        _record_delivery_usage(
            store,
            refs.principal_y,
            refs.repo_y,
            rec,
            event_id=f"u-{ack_id}",
            task_id=f"task-{ack_id}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=ack_id,
        )

    store.revoke_skill(v_rev.ref)
    store.quarantine_digest(v_quar.ref.digest)
    assert v_sleep.ref in store.sweep_dormant_variants(
        refs.owner_id,
        now=t_sweep + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 5),
        config=DormantThresholdConfig(),
    )

    t_cand = t_sweep + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 6)
    v_cand = _mk_owner_var("skill-r8-cand", "grp-r8-cand", "var-cand", b"# Cand\nThreshold target.\n")
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-r8-b1", "grp-r8-cand", v_cand.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-r8-b2", "grp-r8-cand", v_cand.ref))
    for k, ack_id in enumerate(
        (
            "ack-r8-rev-dup",
            "ack-r8-quar-dup",
            "ack-r8-dorm-dup",
            "ack-r8-cand-1",
            "ack-r8-cand-2",
            "ack-r8-cand-3",
            "ack-r8-cand-4",
        )
    ):
        _record_delivery_usage(
            store,
            p_b1 if k % 2 == 0 else p_b2,
            "repo-r8-b1" if k % 2 == 0 else "repo-r8-b2",
            v_cand,
            event_id=f"u-r8-cand-{k}",
            task_id=f"task-r8-cand-{k}",
            observed_at=t_cand,
            has_read_ack=True,
            task_succeeded=True,
            read_ack_id=ack_id,
        )

    ev_cand = store.evaluate_default_switch(refs.owner_id, "grp-r8-cand", "var-cand")
    assert ev_cand.valid_read_ack_count == 4
    assert ev_cand.eligible is False
    assert_promotion_state_unchanged(store.capture_state(repo_principals=rp), store.capture_state(repo_principals=rp))


def test_restore_dormant_variant_refuses_revoked_quarantined_or_restricted_lineage() -> None:
    """Round-8 F3: restore_dormant_variant fails closed on revoked, quarantined, or restricted-lineage variants."""
    store, refs = build_repo_xy_batch_dataset()
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}

    def _add_pair(
        sid: str, gid: str, vid: str, *, with_evidence: str | None = None
    ) -> tuple[SkillVersionRecord, SkillVersionRecord]:
        lineage = frozenset({refs.ev_alpha_1.to_lineage_ref()}) if with_evidence else frozenset()
        r1 = (SkillResource("SKILL.md", f"# {sid} v1\nOld rev.\n".encode()),)
        r2 = (SkillResource("SKILL.md", f"# {sid} v2\nHead rev.\n".encode()),)
        rec1 = SkillVersionRecord(
            ref=SkillRef(sid, 1, 1, compute_skill_version_digest(sid, r1)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_y,
            group_id=gid,
            variant_id=vid,
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=r1,
            lineage=lineage,
            evidence_ids=(with_evidence,) if with_evidence else (),
        )
        rec2 = SkillVersionRecord(
            ref=SkillRef(sid, 1, 2, compute_skill_version_digest(sid, r2)),
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_y,
            group_id=gid,
            variant_id=vid,
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=r2,
            lineage=lineage,
            evidence_ids=(with_evidence,) if with_evidence else (),
        )
        store.add_skill(rec1, set_project_head=False, set_owner_head=True)
        store.add_skill(rec2, set_project_head=False, set_owner_head=True)
        return rec1, rec2

    _h1_r, h2_rev = _add_pair("skill-r8-drev-h", "grp-r8-d1", "var-d1")
    h1_older, _h2_older = _add_pair("skill-r8-drev-o", "grp-r8-d2", "var-d2")
    _h1_qr, h2_qres = _add_pair("skill-r8-dqr", "grp-r8-d3", "var-d3")
    _h1_qs, h2_qskill = _add_pair("skill-r8-dqs", "grp-r8-d4", "var-d4")
    _h1_lin, h2_lin = _add_pair("skill-r8-dlin", "grp-r8-d5", "var-d5", with_evidence=refs.ev_alpha_1.evidence_id)
    _h1_ok, h2_ok = _add_pair("skill-r8-dok", "grp-r8-dok", "var-dok")

    t_sweep = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    swept = store.sweep_dormant_variants(refs.owner_id, now=t_sweep, config=DormantThresholdConfig())
    assert {h2_rev.ref, h1_older.ref, h2_qres.ref, h2_qskill.ref, h2_lin.ref, h2_ok.ref}.issubset(swept)

    store.revoke_skill(h2_rev.ref)
    store.revoke_skill(h1_older.ref)
    store.quarantine_digest(h2_qres.resources[0].digest)
    store.quarantine_digest(h2_qskill.ref.digest)
    store.revoked_evidence_ids.add(refs.ev_alpha_1.evidence_id)

    before = store.capture_state(repo_principals=rp)
    t_restore = t_sweep + timedelta(days=1)
    for gid, vid in (
        ("grp-r8-d1", "var-d1"),
        ("grp-r8-d2", "var-d2"),
        ("grp-r8-d3", "var-d3"),
        ("grp-r8-d4", "var-d4"),
        ("grp-r8-d5", "var-d5"),
    ):
        with pytest.raises(BrainError) as rest_err:
            store.restore_dormant_variant(refs.operator_cli, refs.owner_id, gid, vid, now=t_restore)
        assert rest_err.value.code is ErrorCode.QUARANTINED
        assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))

    # Positive twins: unaffected DORMANT variant restores cleanly, and quarantined REJECTED sibling never blocks restore
    restored = store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-r8-dok", "var-dok", now=t_restore)
    assert restored.ref == h2_ok.ref
    assert restored.status is SkillStatus.ACTIVE

    # Round-9 F3: REJECTED historical siblings stay outside restore validation & state transition
    rej_res = (SkillResource("SKILL.md", b"# R9 Rejected Sib\nQuarantined historical.\n"),)
    head_res = (SkillResource("SKILL.md", b"# R9 Clean Head\nClean dormant head.\n"),)
    rej_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-rejsib", 1, 1, compute_skill_version_digest("skill-r9-rejsib", rej_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-rejsib",
        variant_id="var-rejsib",
        scope=SkillScope.OWNER,
        status=SkillStatus.REJECTED,
        resources=rej_res,
        lineage=frozenset(),
    )
    clean_head = SkillVersionRecord(
        ref=SkillRef("skill-r9-rejsib", 1, 2, compute_skill_version_digest("skill-r9-rejsib", head_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-rejsib",
        variant_id="var-rejsib",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=head_res,
        lineage=frozenset(),
    )
    store.add_skill(rej_rec, set_project_head=False, set_owner_head=False)
    store.add_skill(clean_head, set_project_head=False, set_owner_head=True)

    rej_lin_res = (SkillResource("SKILL.md", b"# R9 Rejected Lin Sib\nRestricted historical.\n"),)
    clean_lin_head_res = (SkillResource("SKILL.md", b"# R9 Clean Lin Head\nClean dormant head.\n"),)
    ev_rej_sib = EvidenceRecord(
        evidence_id="ev-r9-rejsib",
        owner_id=refs.owner_id,
        repo_id=refs.repo_x,
        kind="evidence",
        content=b"r9 rejected sib evidence",
        digest=digest_bytes(b"r9 rejected sib evidence"),
    )
    store.add_evidence(ev_rej_sib)
    rej_lin_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-rejlinsib", 1, 1, compute_skill_version_digest("skill-r9-rejlinsib", rej_lin_res)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-rejlinsib",
        variant_id="var-rejlinsib",
        scope=SkillScope.OWNER,
        status=SkillStatus.REJECTED,
        resources=rej_lin_res,
        lineage=frozenset({ev_rej_sib.to_lineage_ref()}),
        evidence_ids=(ev_rej_sib.evidence_id,),
    )
    clean_lin_head = SkillVersionRecord(
        ref=SkillRef(
            "skill-r9-rejlinsib", 1, 2, compute_skill_version_digest("skill-r9-rejlinsib", clean_lin_head_res)
        ),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-rejlinsib",
        variant_id="var-rejlinsib",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=clean_lin_head_res,
        lineage=frozenset(),
    )
    store.add_skill(rej_lin_rec, set_project_head=False, set_owner_head=False)
    store.add_skill(clean_lin_head, set_project_head=False, set_owner_head=True)

    t_sweep_2 = t_restore + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    swept_2 = store.sweep_dormant_variants(refs.owner_id, now=t_sweep_2, config=DormantThresholdConfig())
    assert {clean_head.ref, clean_lin_head.ref}.issubset(swept_2)
    store.revoke_skill(rej_rec.ref)
    store.quarantine_digest(rej_rec.ref.digest)
    store.quarantine_digest(rej_rec.resources[0].digest)
    store.revoked_evidence_ids.add(ev_rej_sib.evidence_id)

    t_restore_2 = t_sweep_2 + timedelta(days=1)
    restored_rejsib = store.restore_dormant_variant(
        refs.operator_cli, refs.owner_id, "grp-r9-rejsib", "var-rejsib", now=t_restore_2
    )
    restored_rejlinsib = store.restore_dormant_variant(
        refs.operator_cli, refs.owner_id, "grp-r9-rejlinsib", "var-rejlinsib", now=t_restore_2
    )
    assert restored_rejsib.ref == clean_head.ref and restored_rejsib.status is SkillStatus.ACTIVE
    assert restored_rejlinsib.ref == clean_lin_head.ref and restored_rejlinsib.status is SkillStatus.ACTIVE
    assert store.skills[rej_rec.ref].status is SkillStatus.REJECTED
    assert store.skills[rej_lin_rec.ref].status is SkillStatus.REJECTED


def test_usage_event_id_dedup_locks_first_authenticated_outcome_across_owner_and_project() -> None:
    """Round-9 F1: event_id deduplication locks first authenticated outcome across OWNER and PROJECT ledgers."""
    store, refs = build_repo_xy_batch_dataset()

    # 1. OWNER: unauthenticated call does NOT lock event_id; authenticated active event cannot replay twice;
    #    DORMANT-time authenticated call locks event_id across dormancy restore (including dormancy_refreshed_receipts).
    res_o = (SkillResource("SKILL.md", b"# R9 F1 Owner\nDedup check.\n"),)
    o_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-f1-owner", 1, 1, compute_skill_version_digest("skill-r9-f1-owner", res_o)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-f1-owner",
        variant_id="var-f1",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_o,
        lineage=frozenset(),
    )
    store.add_skill(o_rec, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r9-f1-owner", "var-f1")

    dlv_ok = store.create_delivery(refs.principal_y, refs.repo_y, "task-r9-o1", (o_rec.ref,))
    r_ok = store.get_artifact(
        refs.principal_y, refs.repo_y, o_rec.ref, delivery_id=dlv_ok, task_id="task-r9-o1", now=store.now
    )
    assert isinstance(r_ok.served_receipt_id, str)
    ev_ok = SkillUsageEvent(
        "u-r9-owner-auth-lock",
        refs.owner_id,
        refs.repo_y,
        "task-r9-o1",
        "grp-r9-f1-owner",
        "var-f1",
        o_rec.ref,
        "mcp_delivery",
        True,
        True,
        True,
        store.now + timedelta(minutes=1),
        served_receipt_id=r_ok.served_receipt_id,
        read_ack_id="ack-r9-o1",
        delivery_id=dlv_ok,
        principal_id=refs.principal_y.principal_id,
    )
    store.record_usage(ev_ok, principal=None)
    ev_unauth = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-f1-owner",
        "var-f1",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_unauth.valid_read_ack_count == 0
    assert len(store.admitted_owner_delivery_indices) == 0
    store.record_usage(ev_ok, principal=refs.principal_y)
    assert len(store.admitted_owner_delivery_indices) == 1
    ev_first_auth = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-f1-owner",
        "var-f1",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_first_auth.valid_read_ack_count == 1
    admitted_snapshot = frozenset(store.admitted_owner_delivery_indices)
    store.record_usage(ev_ok, principal=refs.principal_y)
    assert store.admitted_owner_delivery_indices == admitted_snapshot

    # Round-10 F1: retrying an admitted delivery on mcp_explicit/local_file never inflates ignored counts
    alt_retries: tuple[tuple[Literal["mcp_explicit", "local_file"], bool, bool, str | None, str | None], ...] = (
        ("mcp_explicit", True, True, "sr-exp-dup", "ack-exp-dup"),
        ("local_file", False, False, None, None),
    )
    for alt_channel, alt_ack_flag, alt_rcpt_flag, alt_rcpt_id, alt_ack_id in alt_retries:
        store.record_usage(
            replace(
                ev_ok,
                channel=alt_channel,
                has_read_ack=alt_ack_flag,
                has_served_receipt=alt_rcpt_flag,
                served_receipt_id=alt_rcpt_id,
                read_ack_id=alt_ack_id,
                delivery_id=None,
            ),
            principal=refs.principal_y,
        )

    # Round-10 F1: authenticated local_file / mcp_explicit first calls lock event_id so later mcp_delivery retries fail
    dlv_ch1 = store.create_delivery(refs.principal_y, refs.repo_y, "task-r10-ch1", (o_rec.ref,))
    r_ch1 = store.get_artifact(
        refs.principal_y, refs.repo_y, o_rec.ref, delivery_id=dlv_ch1, task_id="task-r10-ch1", now=store.now
    )
    dlv_ch2 = store.create_delivery(refs.principal_y, refs.repo_y, "task-r10-ch2", (o_rec.ref,))
    r_ch2 = store.get_artifact(
        refs.principal_y, refs.repo_y, o_rec.ref, delivery_id=dlv_ch2, task_id="task-r10-ch2", now=store.now
    )
    assert isinstance(r_ch1.served_receipt_id, str)
    assert isinstance(r_ch2.served_receipt_id, str)
    ev_exp_first = SkillUsageEvent(
        "u-r10-exp-then-dlv",
        refs.owner_id,
        refs.repo_y,
        "task-r10-ch1",
        "grp-r9-f1-owner",
        "var-f1",
        o_rec.ref,
        "mcp_explicit",
        True,
        True,
        True,
        store.now + timedelta(minutes=2),
        served_receipt_id=r_ch1.served_receipt_id,
        read_ack_id="ack-r10-exp-first",
        delivery_id=dlv_ch1,
        principal_id=refs.principal_y.principal_id,
    )
    ev_loc_first = SkillUsageEvent(
        "u-r10-loc-then-dlv",
        refs.owner_id,
        refs.repo_y,
        "task-r10-ch2",
        "grp-r9-f1-owner",
        "var-f1",
        o_rec.ref,
        "local_file",
        False,
        False,
        True,
        store.now + timedelta(minutes=2),
        principal_id=refs.principal_y.principal_id,
    )
    store.record_usage(ev_exp_first, principal=refs.principal_y)
    store.record_usage(ev_loc_first, principal=refs.principal_y)
    store.record_usage(replace(ev_exp_first, channel="mcp_delivery"), principal=refs.principal_y)
    store.record_usage(
        replace(
            ev_loc_first,
            channel="mcp_delivery",
            has_read_ack=True,
            has_served_receipt=True,
            served_receipt_id=r_ch2.served_receipt_id,
            read_ack_id="ack-r10-loc-later",
            delivery_id=dlv_ch2,
        ),
        principal=refs.principal_y,
    )
    assert store.admitted_owner_delivery_indices == admitted_snapshot
    ev_after_ch = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-f1-owner",
        "var-f1",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_after_ch.valid_read_ack_count == 1
    assert ev_after_ch.ignored_explicit_read_count == 1
    assert ev_after_ch.ignored_local_file_count == 1

    # Unauthenticated noise (principal=None) keeps counting without locking event_id
    store.record_usage(
        SkillUsageEvent(
            "u-r10-unauth-local",
            refs.owner_id,
            refs.repo_y,
            "task-r10-unauth",
            "grp-r9-f1-owner",
            "var-f1",
            o_rec.ref,
            "local_file",
            False,
            False,
            True,
            store.now + timedelta(minutes=3),
        ),
        principal=None,
    )
    ev_after_unauth = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-f1-owner",
        "var-f1",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_after_unauth.ignored_local_file_count == 2

    dlv_dorm = store.create_delivery(refs.principal_y, refs.repo_y, "task-r9-o2", (o_rec.ref,))
    r_dorm = store.get_artifact(
        refs.principal_y, refs.repo_y, o_rec.ref, delivery_id=dlv_dorm, task_id="task-r9-o2", now=store.now
    )
    assert isinstance(r_dorm.served_receipt_id, str)
    t_sweep = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    assert o_rec.ref in store.sweep_dormant_variants(refs.owner_id, now=t_sweep, config=DormantThresholdConfig())

    ev_dorm = SkillUsageEvent(
        "u-r9-owner-dorm-lock",
        refs.owner_id,
        refs.repo_y,
        "task-r9-o2",
        "grp-r9-f1-owner",
        "var-f1",
        o_rec.ref,
        "mcp_delivery",
        True,
        True,
        True,
        t_sweep + timedelta(hours=2),
        served_receipt_id=r_dorm.served_receipt_id,
        read_ack_id="ack-r9-o2",
        delivery_id=dlv_dorm,
        principal_id=refs.principal_y.principal_id,
    )
    store.record_usage(ev_dorm, principal=refs.principal_y)
    assert store.admitted_owner_delivery_indices == admitted_snapshot

    t_restore = t_sweep + timedelta(days=1)
    store.restore_dormant_variant(refs.operator_cli, refs.owner_id, "grp-r9-f1-owner", "var-f1", now=t_restore)
    store.dormancy_refreshed_receipts.discard(r_dorm.served_receipt_id)
    store.record_usage(ev_dorm, principal=refs.principal_y)
    assert store.admitted_owner_delivery_indices == admitted_snapshot
    assert r_dorm.served_receipt_id not in store.dormancy_refreshed_receipts
    ev_switch = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-f1-owner",
        "var-f1",
        config=DefaultThresholdConfig(min_read_acks=2, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_switch.valid_read_ack_count == 1
    assert ev_switch.eligible is False

    # 2. PROJECT: exact retry after head change or admission never double-counts or retroactively consumes acks
    res_p1 = (SkillResource("SKILL.md", b"# R9 F1 Proj v1\nInitial project skill.\n"),)
    res_p2 = (SkillResource("SKILL.md", b"# R9 F1 Proj v2\nSuperseding project skill.\n"),)
    p1 = SkillVersionRecord(
        ref=SkillRef("skill-r9-f1-proj", 1, 1, compute_skill_version_digest("skill-r9-f1-proj", res_p1)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r9-f1-proj",
        variant_id="var-p1",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_p1,
        lineage=frozenset(),
    )
    p2 = SkillVersionRecord(
        ref=SkillRef("skill-r9-f1-proj", 1, 2, compute_skill_version_digest("skill-r9-f1-proj", res_p2)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r9-f1-proj",
        variant_id="var-p1",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_p2,
        lineage=frozenset(),
    )
    store.add_skill(p1, set_project_head=True, set_owner_head=False)
    dlv_p1_a = store.create_delivery(refs.principal_x, refs.repo_x, "task-r9-p1a", (p1.ref,))
    r_p1_a = store.get_artifact(
        refs.principal_x, refs.repo_x, p1.ref, delivery_id=dlv_p1_a, task_id="task-r9-p1a", now=t_restore
    )
    dlv_p1_b = store.create_delivery(refs.principal_x, refs.repo_x, "task-r9-p1b", (p1.ref,))
    r_p1_b = store.get_artifact(
        refs.principal_x, refs.repo_x, p1.ref, delivery_id=dlv_p1_b, task_id="task-r9-p1b", now=t_restore
    )
    dlv_p1_c = store.create_delivery(refs.principal_x, refs.repo_x, "task-r9-p1c", (p1.ref,))
    r_p1_c = store.get_artifact(
        refs.principal_x, refs.repo_x, p1.ref, delivery_id=dlv_p1_c, task_id="task-r9-p1c", now=t_restore
    )
    assert isinstance(r_p1_a.served_receipt_id, str)
    assert isinstance(r_p1_b.served_receipt_id, str)
    assert isinstance(r_p1_c.served_receipt_id, str)

    ev_p1_ok = SkillUsageEvent(
        "u-r9-proj-ok",
        refs.owner_id,
        refs.repo_x,
        "task-r9-p1a",
        "grp-r9-f1-proj",
        "var-p1",
        p1.ref,
        "mcp_delivery",
        True,
        True,
        True,
        t_restore + timedelta(minutes=1),
        served_receipt_id=r_p1_a.served_receipt_id,
        read_ack_id="ack-r9-proj-1",
        delivery_id=dlv_p1_a,
        principal_id=refs.principal_x.principal_id,
    )
    store.record_usage(ev_p1_ok, principal=refs.principal_x)
    assert store.skills[p1.ref].reuse_read_ack_count == 1
    assert r_p1_a.served_receipt_id in store.consumed_project_ack_receipts
    assert "ack-r9-proj-1" in store.consumed_project_ack_ids

    # Round-10 M1: altered retry uses valid (task_id, delivery_id, served_receipt_id) so only event_id blocks it
    altered_retry_b = replace(
        ev_p1_ok,
        task_id="task-r9-p1b",
        delivery_id=dlv_p1_b,
        served_receipt_id=r_p1_b.served_receipt_id,
        read_ack_id="ack-r9-proj-unused",
    )
    store.record_usage(altered_retry_b, principal=refs.principal_x)
    assert store.skills[p1.ref].reuse_read_ack_count == 1
    assert "ack-r9-proj-unused" not in store.consumed_project_ack_ids
    assert r_p1_b.served_receipt_id not in store.consumed_project_ack_receipts

    # Positive twin: fresh event_id with exact same (dlv_p1_b, task-r9-p1b, r_p1_b, ack-r9-proj-unused) admits cleanly
    store.record_usage(replace(altered_retry_b, event_id="u-r10-proj-fresh"), principal=refs.principal_x)
    assert store.skills[p1.ref].reuse_read_ack_count == 2
    assert r_p1_b.served_receipt_id in store.consumed_project_ack_receipts
    assert "ack-r9-proj-unused" in store.consumed_project_ack_ids

    # First authenticated recording while superseded rejects and locks key; exact retry later never commits
    store.add_skill(p2, set_project_head=True, set_owner_head=False)
    ev_p1_stale = SkillUsageEvent(
        "u-r9-proj-stale",
        refs.owner_id,
        refs.repo_x,
        "task-r9-p1c",
        "grp-r9-f1-proj",
        "var-p1",
        p1.ref,
        "mcp_delivery",
        True,
        True,
        True,
        t_restore + timedelta(minutes=2),
        served_receipt_id=r_p1_c.served_receipt_id,
        read_ack_id="ack-r9-proj-stale",
        delivery_id=dlv_p1_c,
        principal_id=refs.principal_x.principal_id,
    )
    store.record_usage(ev_p1_stale, principal=refs.principal_x)
    assert store.skills[p1.ref].reuse_read_ack_count == 2
    assert "ack-r9-proj-stale" not in store.consumed_project_ack_ids
    store.project_heads[(refs.owner_id, refs.repo_x, "grp-r9-f1-proj", "var-p1")] = p1.ref
    store.record_usage(ev_p1_stale, principal=refs.principal_x)
    assert store.skills[p1.ref].reuse_read_ack_count == 2
    assert r_p1_c.served_receipt_id not in store.consumed_project_ack_receipts
    assert "ack-r9-proj-stale" not in store.consumed_project_ack_ids

    # 3. Round-10 F1 adjacent: squatting across distinct principals, repos, or owners never blocks legitimate events
    p_y2 = Principal("p-r10-y2", refs.owner_id, "codex", "mac-r10-y2")
    p_multi = Principal("p-r10-multi", refs.owner_id, "codex", "mac-r10-multi")
    p_mal = Principal("p-r10-mallory", refs.other_owner_id, "codex", "mac-r10-mal")
    store.register_repo(RepoPolicy("repo-r10-a", refs.owner_id), principals=(p_y2, p_multi))
    store.register_repo(RepoPolicy("repo-r10-b", refs.owner_id), principals=(p_multi,))
    store.grants.add((p_y2.principal_id, refs.repo_y))
    store.register_repo(RepoPolicy("repo-r10-other", refs.other_owner_id), principals=(p_mal,))

    sq_res = (SkillResource("SKILL.md", b"# R10 Squat\nScope check.\n"),)
    sq_rec = SkillVersionRecord(
        ref=SkillRef("skill-r10-sq", 1, 1, compute_skill_version_digest("skill-r10-sq", sq_res)),
        owner_id=refs.owner_id,
        source_repo_id="repo-r10-b",
        group_id="grp-r10-sq",
        variant_id="var-sq",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=sq_res,
        lineage=frozenset(),
    )
    store.add_skill(sq_rec, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r10-sq", "var-sq")

    mal_res = (SkillResource("SKILL.md", b"# R10 Mallory\nOther owner scope.\n"),)
    mal_rec = SkillVersionRecord(
        ref=SkillRef("skill-r10-mal", 1, 1, compute_skill_version_digest("skill-r10-mal", mal_res)),
        owner_id=refs.other_owner_id,
        source_repo_id="repo-r10-other",
        group_id="grp-r10-mal",
        variant_id="var-mal",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=mal_res,
        lineage=frozenset(),
    )
    store.add_skill(mal_rec, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.other_owner_id, "grp-r10-mal", "var-mal")

    # (a) Cross-principal on same repo_y: rejected/valid first submission by p_y2 never blocks refs.principal_y
    dlv_sq_p = store.create_delivery(refs.principal_y, refs.repo_y, "task-r10-sqp", (sq_rec.ref,))
    r_sq_p = store.get_artifact(
        refs.principal_y, refs.repo_y, sq_rec.ref, delivery_id=dlv_sq_p, task_id="task-r10-sqp", now=t_restore
    )
    assert isinstance(r_sq_p.served_receipt_id, str)
    store.record_usage(
        SkillUsageEvent(
            "u-r10-shared-id",
            refs.owner_id,
            refs.repo_y,
            "task-r10-squat-p",
            "grp-r10-sq",
            "var-sq",
            sq_rec.ref,
            "local_file",
            False,
            False,
            True,
            t_restore,
            principal_id=p_y2.principal_id,
        ),
        principal=p_y2,
    )
    # (b) Cross-repo by same principal p_multi: invalid submission on repo-r10-a never blocks repo-r10-b
    dlv_sq_r = store.create_delivery(p_multi, "repo-r10-b", "task-r10-sqr", (sq_rec.ref,))
    r_sq_r = store.get_artifact(
        p_multi, "repo-r10-b", sq_rec.ref, delivery_id=dlv_sq_r, task_id="task-r10-sqr", now=t_restore
    )
    assert isinstance(r_sq_r.served_receipt_id, str)
    store.record_usage(
        SkillUsageEvent(
            "u-r10-shared-id",
            refs.owner_id,
            "repo-r10-a",
            "task-r10-squat-r",
            "grp-r10-sq",
            "var-sq",
            sq_rec.ref,
            "mcp_delivery",
            True,
            False,
            True,
            t_restore,
            principal_id=p_multi.principal_id,
        ),
        principal=p_multi,
    )
    # (c) Valid admission on owner-dan/repo_y never blocks owner-mallory/repo-r10-other reusing "u-r10-shared-id"
    store.record_usage(
        SkillUsageEvent(
            "u-r10-shared-id",
            refs.owner_id,
            refs.repo_y,
            "task-r10-sqp",
            "grp-r10-sq",
            "var-sq",
            sq_rec.ref,
            "mcp_delivery",
            True,
            True,
            True,
            t_restore,
            served_receipt_id=r_sq_p.served_receipt_id,
            read_ack_id="ack-r10-sqp",
            delivery_id=dlv_sq_p,
            principal_id=refs.principal_y.principal_id,
        ),
        principal=refs.principal_y,
    )
    store.record_usage(
        SkillUsageEvent(
            "u-r10-shared-id",
            refs.owner_id,
            "repo-r10-b",
            "task-r10-sqr",
            "grp-r10-sq",
            "var-sq",
            sq_rec.ref,
            "mcp_delivery",
            True,
            True,
            True,
            t_restore,
            served_receipt_id=r_sq_r.served_receipt_id,
            read_ack_id="ack-r10-sqr",
            delivery_id=dlv_sq_r,
            principal_id=p_multi.principal_id,
        ),
        principal=p_multi,
    )
    dlv_mal = store.create_delivery(p_mal, "repo-r10-other", "task-r10-mal", (mal_rec.ref,))
    r_mal = store.get_artifact(
        p_mal, "repo-r10-other", mal_rec.ref, delivery_id=dlv_mal, task_id="task-r10-mal", now=t_restore
    )
    assert isinstance(r_mal.served_receipt_id, str)
    store.record_usage(
        SkillUsageEvent(
            "u-r10-shared-id",
            refs.other_owner_id,
            "repo-r10-other",
            "task-r10-mal",
            "grp-r10-mal",
            "var-mal",
            mal_rec.ref,
            "mcp_delivery",
            True,
            True,
            True,
            t_restore,
            served_receipt_id=r_mal.served_receipt_id,
            read_ack_id="ack-r10-mal",
            delivery_id=dlv_mal,
            principal_id=p_mal.principal_id,
        ),
        principal=p_mal,
    )
    store.set_default_threshold_config(
        DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1)
    )
    ev_sq = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r10-sq",
        "var-sq",
        config=DefaultThresholdConfig(min_read_acks=2, min_distinct_repos=2, min_distinct_tasks_single_repo=1),
    )
    assert ev_sq.valid_read_ack_count == 2
    assert ev_sq.eligible is True
    ev_mal = store.evaluate_default_switch(
        refs.other_owner_id,
        "grp-r10-mal",
        "var-mal",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_mal.valid_read_ack_count == 1
    assert ev_mal.eligible is True


def test_restricted_lineage_blocks_reads_deliveries_search_and_queue() -> None:
    """Round-9 F2: restricted lineage redacts get_artifact and blocks prepare_task, search, queue, and defaults."""
    store, refs = build_repo_xy_batch_dataset()
    store.set_default_threshold_config(
        DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1)
    )
    p_pin = Principal("p-r9-lin-pin", refs.owner_id, "codex", "mac-r9-lin")
    store.register_repo(RepoPolicy("repo-r9-lin-pin", refs.owner_id), principals=(p_pin,))

    def _mk_ev(eid: str, body: bytes) -> EvidenceRecord:
        ev = EvidenceRecord(
            evidence_id=eid,
            owner_id=refs.owner_id,
            repo_id=refs.repo_x,
            kind="evidence",
            content=body,
            digest=digest_bytes(body),
        )
        store.add_evidence(ev)
        return ev

    ev_proj = _mk_ev("ev-r9-lin-proj", b"r9 proj restricted evidence")
    ev_dorm = _mk_ev("ev-r9-lin-dorm", b"r9 dorm restricted evidence")
    ev_owner = _mk_ev("ev-r9-lin-owner", b"r9 owner restricted evidence")
    ev_cand = _mk_ev("ev-r9-lin-cand", b"r9 cand restricted evidence")
    ev_dig = _mk_ev("ev-r9-lin-dig", b"r9 dig quarantined lineage evidence")

    res_proj = (SkillResource("SKILL.md", b"# R9 Lin Proj\nProject skill with lineage.\n"),)
    res_dorm = (SkillResource("SKILL.md", b"# R9 Lin Dorm\nPinned dormant skill with lineage.\n"),)
    res_owner = (SkillResource("SKILL.md", b"# R9 Lin Owner\nDefault owner skill with lineage.\n"),)
    res_cand = (SkillResource("SKILL.md", b"# R9 Lin Cand\nDefault candidate with lineage.\n"),)
    res_dig = (SkillResource("SKILL.md", b"# R9 Lin Dig\nQuarantined digest lineage skill.\n"),)

    proj_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-lin-proj", 1, 1, compute_skill_version_digest("skill-r9-lin-proj", res_proj)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r9-lproj",
        variant_id="var-lp",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_proj,
        lineage=frozenset({ev_proj.to_lineage_ref()}),
        evidence_ids=(ev_proj.evidence_id,),
    )
    dorm_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-lin-dorm", 1, 1, compute_skill_version_digest("skill-r9-lin-dorm", res_dorm)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-ldorm",
        variant_id="var-ld",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_dorm,
        lineage=frozenset({ev_dorm.to_lineage_ref()}),
        evidence_ids=(ev_dorm.evidence_id,),
    )
    owner_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-lin-owner", 1, 1, compute_skill_version_digest("skill-r9-lin-owner", res_owner)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-lowner",
        variant_id="var-lo",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_owner,
        lineage=frozenset({ev_owner.to_lineage_ref()}),
        evidence_ids=(ev_owner.evidence_id,),
    )
    cand_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-lin-cand", 1, 1, compute_skill_version_digest("skill-r9-lin-cand", res_cand)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-r9-lowner",
        variant_id="var-lcand",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_cand,
        lineage=frozenset({ev_cand.to_lineage_ref()}),
        evidence_ids=(ev_cand.evidence_id,),
    )
    dig_rec = SkillVersionRecord(
        ref=SkillRef("skill-r9-lin-dig", 1, 1, compute_skill_version_digest("skill-r9-lin-dig", res_dig)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r9-ldig",
        variant_id="var-ldig",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_dig,
        lineage=frozenset({ev_dig.to_lineage_ref()}),
        evidence_ids=(ev_dig.evidence_id,),
    )

    store.add_skill(proj_rec, set_project_head=True, set_owner_head=False)
    store.add_skill(dig_rec, set_project_head=True, set_owner_head=False)
    store.add_skill(dorm_rec, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r9-ldorm", "var-ld")
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-r9-lin-pin", "grp-r9-ldorm", dorm_rec.ref))
    store.add_skill(owner_rec, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r9-lowner", "var-lo")
    store.add_skill(cand_rec, set_project_head=False, set_owner_head=True)
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-r9-lin-pin", "grp-r9-lowner", cand_rec.ref))

    dlv_proj = store.create_delivery(refs.principal_x, refs.repo_x, "task-r9-lproj", (proj_rec.ref,))
    dlv_dorm = store.create_delivery(p_pin, "repo-r9-lin-pin", "task-r9-ldorm", (dorm_rec.ref,))
    dlv_owner = store.create_delivery(refs.principal_y, refs.repo_y, "task-r9-lowner", (owner_rec.ref,))
    dlv_dig = store.create_delivery(refs.principal_x, refs.repo_x, "task-r9-ldig", (dig_rec.ref,))

    t_sweep = store.now + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS)
    t_recent = t_sweep - timedelta(days=1)

    # Pre-restriction baselines confirm all paths are active before revoking/quarantining lineage
    _record_delivery_usage(
        store,
        refs.principal_x,
        refs.repo_x,
        proj_rec,
        event_id="u-r9-lproj-reuse",
        task_id="task-r9-lproj-reuse",
        observed_at=t_recent,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-r9-lproj-reuse",
    )
    _record_delivery_usage(
        store,
        refs.principal_y,
        refs.repo_y,
        owner_rec,
        event_id="u-r9-lowner-active",
        task_id="task-r9-lowner-active",
        observed_at=t_recent,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-r9-lowner-active",
    )
    _record_delivery_usage(
        store,
        p_pin,
        "repo-r9-lin-pin",
        cand_rec,
        event_id="u-r9-lcand-1",
        task_id="task-r9-lcand-1",
        observed_at=t_recent,
        has_read_ack=True,
        task_succeeded=True,
        read_ack_id="ack-r9-lcand-1",
    )
    dlv_cand_late = store.create_delivery(p_pin, "repo-r9-lin-pin", "task-r9-lcand-late", (cand_rec.ref,))
    r_cand_late = store.get_artifact(
        p_pin, "repo-r9-lin-pin", cand_rec.ref, delivery_id=dlv_cand_late, task_id="task-r9-lcand-late", now=t_recent
    )
    assert isinstance(r_cand_late.served_receipt_id, str)
    assert any(q.ref == proj_rec.ref for q in store.promotion_queue(refs.owner_id, refs.repo_x))
    assert (
        store.evaluate_default_switch(
            refs.owner_id,
            "grp-r9-lowner",
            "var-lcand",
            config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
        ).eligible
        is True
    )

    swept = store.sweep_dormant_variants(refs.owner_id, now=t_sweep, config=DormantThresholdConfig())
    assert dorm_rec.ref in swept
    assert store.skills[dorm_rec.ref].status is SkillStatus.DORMANT
    assert store.skills[owner_rec.ref].status is SkillStatus.ACTIVE
    assert store.skills[cand_rec.ref].status is SkillStatus.ACTIVE

    # Restrict evidence and quarantine lineage source digest
    store.revoked_evidence_ids.update(
        {ev_proj.evidence_id, ev_dorm.evidence_id, ev_owner.evidence_id, ev_cand.evidence_id}
    )
    store.quarantined_digests.add(ev_dig.digest)

    # Late usage on pre-restriction delivery stays unadmitted once lineage becomes restricted
    admitted_before_late = frozenset(store.admitted_owner_delivery_indices)
    store.record_usage(
        SkillUsageEvent(
            "u-r9-lcand-late",
            refs.owner_id,
            "repo-r9-lin-pin",
            "task-r9-lcand-late",
            "grp-r9-lowner",
            "var-lcand",
            cand_rec.ref,
            "mcp_delivery",
            True,
            True,
            True,
            t_sweep,
            served_receipt_id=r_cand_late.served_receipt_id,
            read_ack_id="ack-r9-lcand-late",
            delivery_id=dlv_cand_late,
            principal_id=p_pin.principal_id,
        ),
        principal=p_pin,
    )
    assert store.admitted_owner_delivery_indices == admitted_before_late

    # All explicit & delivery retry reads redact bytes and mint no ServedReceipt
    for read_res in (
        store.get_artifact(refs.principal_x, refs.repo_x, proj_rec.ref),
        store.get_artifact(refs.principal_x, refs.repo_x, proj_rec.ref, delivery_id=dlv_proj, task_id="task-r9-lproj"),
        store.get_artifact(p_pin, "repo-r9-lin-pin", dorm_rec.ref),
        store.get_artifact(p_pin, "repo-r9-lin-pin", dorm_rec.ref, delivery_id=dlv_dorm, task_id="task-r9-ldorm"),
        store.get_artifact(refs.principal_y, refs.repo_y, owner_rec.ref),
        store.get_artifact(
            refs.principal_y, refs.repo_y, owner_rec.ref, delivery_id=dlv_owner, task_id="task-r9-lowner"
        ),
        store.get_artifact(refs.principal_x, refs.repo_x, dig_rec.ref),
        store.get_artifact(refs.principal_x, refs.repo_x, dig_rec.ref, delivery_id=dlv_dig, task_id="task-r9-ldig"),
    ):
        assert read_res.status == "redacted"
        assert read_res.resources == {}
        assert read_res.served_receipt_id is None

    # Nominations, search, queue, and default-switch eligibility all block restricted lineage
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-r9-lproj") == []
    assert store.prepare_task(p_pin, "repo-r9-lin-pin", group_id="grp-r9-ldorm") == []
    assert store.prepare_task(refs.principal_y, refs.repo_y, group_id="grp-r9-lowner") == []
    assert store.prepare_task(p_pin, "repo-r9-lin-pin", group_id="grp-r9-lowner") == []
    assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-r9-ldig") == []

    seen_x = {c.skill_ref for c in store.search_knowledge(refs.principal_x, refs.repo_x)}
    seen_pin = {c.skill_ref for c in store.search_knowledge(p_pin, "repo-r9-lin-pin")}
    assert {proj_rec.ref, dig_rec.ref, owner_rec.ref, dorm_rec.ref}.isdisjoint(seen_x)
    assert {dorm_rec.ref, owner_rec.ref, cand_rec.ref}.isdisjoint(seen_pin)
    queued_refs = {q.ref for q in store.promotion_queue(refs.owner_id, refs.repo_x)}
    assert proj_rec.ref not in queued_refs

    ev_cand_after = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r9-lowner",
        "var-lcand",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_cand_after.eligible is False
    assert ev_cand_after.valid_read_ack_count == 0
    assert ev_cand_after.reason == "candidate_quarantined_or_restricted"

    # Round-10 F2 adjacent: rebinding stored evidences[ev_id] to mismatched digest/repo/owner/kind blocks every path
    ev_bind = _mk_ev("ev-r10-bind", b"r10 original pinned evidence")
    res_bind = (SkillResource("SKILL.md", b"# R10 Bind\nPinned lineage identity.\n"),)
    bind_proj = SkillVersionRecord(
        ref=SkillRef("skill-r10-bind", 1, 1, compute_skill_version_digest("skill-r10-bind", res_bind)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r10-bind",
        variant_id="var-bind",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_bind,
        lineage=frozenset({ev_bind.to_lineage_ref()}),
        evidence_ids=(ev_bind.evidence_id,),
    )
    bind_owner = SkillVersionRecord(
        ref=SkillRef("skill-r10-bind-own", 1, 1, compute_skill_version_digest("skill-r10-bind-own", res_bind)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-r10-bind-own",
        variant_id="var-bind-own",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_bind,
        lineage=frozenset({ev_bind.to_lineage_ref()}),
    )
    store.add_skill(bind_proj, set_project_head=True, set_owner_head=False)
    store.add_skill(bind_owner, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r10-bind-own", "var-bind-own")
    dlv_bind_p = store.create_delivery(refs.principal_x, refs.repo_x, "task-r10-bp", (bind_proj.ref,))
    dlv_bind_o = store.create_delivery(refs.principal_y, refs.repo_y, "task-r10-bo", (bind_owner.ref,))
    assert store.sweep_dormant_variants(
        refs.owner_id, now=t_sweep + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 1), config=DormantThresholdConfig()
    )
    assert store.skills[bind_owner.ref].status is SkillStatus.DORMANT

    for mutated_ev in (
        replace(ev_bind, digest=digest_bytes(b"tampered rebound content")),
        replace(ev_bind, repo_id=refs.repo_y),
        replace(ev_bind, owner_id=refs.other_owner_id),
        replace(ev_bind, kind="workspace_snapshot"),
    ):
        store.evidences[ev_bind.evidence_id] = mutated_ev
        for read_mut in (
            store.get_artifact(refs.principal_x, refs.repo_x, bind_proj.ref),
            store.get_artifact(
                refs.principal_x, refs.repo_x, bind_proj.ref, delivery_id=dlv_bind_p, task_id="task-r10-bp"
            ),
            store.get_artifact(refs.principal_y, refs.repo_y, bind_owner.ref),
            store.get_artifact(
                refs.principal_y, refs.repo_y, bind_owner.ref, delivery_id=dlv_bind_o, task_id="task-r10-bo"
            ),
        ):
            assert read_mut.status == "redacted"
            assert read_mut.resources == {}
            assert read_mut.served_receipt_id is None
        assert store.prepare_task(refs.principal_x, refs.repo_x, group_id="grp-r10-bind") == []
        assert bind_proj.ref not in {c.skill_ref for c in store.search_knowledge(refs.principal_x, refs.repo_x)}
        assert bind_proj.ref not in {q.ref for q in store.promotion_queue(refs.owner_id, refs.repo_x)}
        with pytest.raises(BrainError) as rest_mut_err:
            store.restore_dormant_variant(
                refs.operator_cli,
                refs.owner_id,
                "grp-r10-bind-own",
                "var-bind-own",
                now=t_sweep + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 2),
            )
        assert rest_mut_err.value.code is ErrorCode.QUARANTINED

    # Positive twin once genuine matching EvidenceRecord is restored
    store.evidences[ev_bind.evidence_id] = ev_bind
    assert store.get_artifact(refs.principal_x, refs.repo_x, bind_proj.ref).status == "ok"
    restored_bind = store.restore_dormant_variant(
        refs.operator_cli,
        refs.owner_id,
        "grp-r10-bind-own",
        "var-bind-own",
        now=t_sweep + timedelta(days=DEFAULT_DORMANT_IDLE_DAYS + 2),
    )
    assert restored_bind.status is SkillStatus.ACTIVE


def test_record_usage_verifies_live_repo_ownership_and_prevents_stale_grant_replay_squat() -> None:
    """Round-11 Imp #1: record_usage & register_repo enforce live repo_policies owner across ownership changes."""
    store, refs = build_repo_xy_batch_dataset()
    p_a = Principal("p-r11-a", refs.owner_id, "codex", "mac-r11-a")
    p_a2 = Principal("p-r11-a2", refs.owner_id, "codex", "mac-r11-a2")
    p_b2 = Principal("p-r11-b2", refs.other_owner_id, "codex", "mac-r11-b2")
    store.register_repo(RepoPolicy("repo-r11-t", refs.owner_id), principals=(p_a,))
    store.register_repo(RepoPolicy("repo-r11-t2", refs.owner_id), principals=(p_a2,))

    res_o = (SkillResource("SKILL.md", b"# R11 Ownership\nClean owner skill.\n"),)
    rec_o = SkillVersionRecord(
        ref=SkillRef("skill-r11-own", 1, 1, compute_skill_version_digest("skill-r11-own", res_o)),
        owner_id=refs.owner_id,
        source_repo_id="repo-r11-t",
        group_id="grp-r11-own",
        variant_id="var-r11-o",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_o,
        lineage=frozenset(),
    )
    store.add_skill(rec_o, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-r11-own", "var-r11-o")

    res_p = (SkillResource("SKILL.md", b"# R11 Project\nClean project skill.\n"),)
    rec_p = SkillVersionRecord(
        ref=SkillRef("skill-r11-proj", 1, 1, compute_skill_version_digest("skill-r11-proj", res_p)),
        owner_id=refs.owner_id,
        source_repo_id="repo-r11-t2",
        group_id="grp-r11-proj",
        variant_id="var-r11-p",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=res_p,
        lineage=frozenset(),
    )
    store.add_skill(rec_p, set_project_head=True, set_owner_head=False)

    res_m = (SkillResource("SKILL.md", b"# R11 Other Owner\nOther owner skill.\n"),)
    rec_m = SkillVersionRecord(
        ref=SkillRef("skill-r11-other", 1, 1, compute_skill_version_digest("skill-r11-other", res_m)),
        owner_id=refs.other_owner_id,
        source_repo_id="repo-r11-t2",
        group_id="grp-r11-other",
        variant_id="var-r11-m",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_m,
        lineage=frozenset(),
    )
    store.add_skill(rec_m, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.other_owner_id, "grp-r11-other", "var-r11-m")

    # Issue pre-transfer delivery/receipt for p_a on OWNER skill
    dlv_pre = store.create_delivery(p_a, "repo-r11-t", "task-r11-pre", (rec_o.ref,))
    r_pre = store.get_artifact(p_a, "repo-r11-t", rec_o.ref, delivery_id=dlv_pre, task_id="task-r11-pre", now=store.now)
    assert isinstance(r_pre.served_receipt_id, str)

    # 1. Policy override leaves (p_a, repo-r11-t) unpruned in store.grants while other_owner_id holds repo-r11-t
    store.repo_policies["repo-r11-t"] = RepoPolicy("repo-r11-t", refs.other_owner_id)
    with pytest.raises(BrainError) as auth_err:
        store.create_delivery(p_a, "repo-r11-t", "task-r11-denied", (rec_o.ref,))
    assert auth_err.value.code is ErrorCode.NOT_FOUND

    unauth_attempts: tuple[
        tuple[Literal["mcp_delivery", "mcp_explicit", "local_file"], str, str | None, str | None, str | None], ...
    ] = (
        ("mcp_explicit", "ev-r11-xover-exp", None, None, None),
        ("local_file", "ev-r11-xover-loc", None, None, None),
        ("mcp_delivery", "ev-r11-xover-dlv", dlv_pre, r_pre.served_receipt_id, "ack-r11-pre"),
    )
    for channel, eid, dlv_id, rcpt_id, ack_id in unauth_attempts:
        store.record_usage(
            SkillUsageEvent(
                eid,
                refs.owner_id,
                "repo-r11-t",
                "task-r11-pre",
                "grp-r11-own",
                "var-r11-o",
                rec_o.ref,
                channel,
                ack_id is not None,
                rcpt_id is not None,
                True,
                store.now + timedelta(minutes=1),
                served_receipt_id=rcpt_id,
                read_ack_id=ack_id,
                delivery_id=dlv_id,
                principal_id=p_a.principal_id,
            ),
            principal=p_a,
        )
    ev_mid = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r11-own",
        "var-r11-o",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_mid.valid_read_ack_count == 0
    assert len(store.admitted_owner_delivery_indices) == 0

    # Revert repo-r11-t back to refs.owner_id: none of the unauthorized attempts may squat those event_ids
    store.repo_policies["repo-r11-t"] = RepoPolicy("repo-r11-t", refs.owner_id)
    for idx, (eid, ack_id) in enumerate(
        (
            ("ev-r11-xover-exp", "ack-r11-restored-1"),
            ("ev-r11-xover-loc", "ack-r11-restored-2"),
            ("ev-r11-xover-dlv", "ack-r11-pre"),
        ),
        start=1,
    ):
        dlv_r = store.create_delivery(p_a, "repo-r11-t", f"task-r11-r-{idx}", (rec_o.ref,))
        r_r = store.get_artifact(
            p_a, "repo-r11-t", rec_o.ref, delivery_id=dlv_r, task_id=f"task-r11-r-{idx}", now=store.now
        )
        assert isinstance(r_r.served_receipt_id, str)
        store.record_usage(
            SkillUsageEvent(
                eid,
                refs.owner_id,
                "repo-r11-t",
                f"task-r11-r-{idx}",
                "grp-r11-own",
                "var-r11-o",
                rec_o.ref,
                "mcp_delivery",
                True,
                True,
                True,
                store.now + timedelta(minutes=2 + idx),
                served_receipt_id=r_r.served_receipt_id,
                read_ack_id=ack_id,
                delivery_id=dlv_r,
                principal_id=p_a.principal_id,
            ),
            principal=p_a,
        )
    store.set_default_threshold_config(
        DefaultThresholdConfig(min_read_acks=3, min_distinct_repos=1, min_distinct_tasks_single_repo=3)
    )
    ev_restored = store.evaluate_default_switch(
        refs.owner_id,
        "grp-r11-own",
        "var-r11-o",
        config=DefaultThresholdConfig(min_read_acks=3, min_distinct_repos=1, min_distinct_tasks_single_repo=3),
    )
    assert ev_restored.valid_read_ack_count == 3
    assert ev_restored.eligible is True

    # 2. register_repo transfer prunes prior owner grants, blocks record_usage across PROJECT too, and restores cleanly
    dlv_p_pre = store.create_delivery(p_a2, "repo-r11-t2", "task-r11-p-pre", (rec_p.ref,))
    r_p_pre = store.get_artifact(
        p_a2, "repo-r11-t2", rec_p.ref, delivery_id=dlv_p_pre, task_id="task-r11-p-pre", now=store.now
    )
    assert isinstance(r_p_pre.served_receipt_id, str)
    store.register_repo(RepoPolicy("repo-r11-t2", refs.other_owner_id), principals=(p_b2,))
    assert (p_a2.principal_id, "repo-r11-t2") not in store.grants
    assert (p_b2.principal_id, "repo-r11-t2") in store.grants
    dlv_m = store.create_delivery(p_b2, "repo-r11-t2", "task-r11-m", (rec_m.ref,))
    r_m = store.get_artifact(p_b2, "repo-r11-t2", rec_m.ref, delivery_id=dlv_m, task_id="task-r11-m", now=store.now)
    assert isinstance(r_m.served_receipt_id, str)

    # Former owner p_a2 trying mcp_explicit / local_file / mcp_delivery cannot admit or reserve event_id
    unauth_proj_channels: tuple[Literal["mcp_delivery", "mcp_explicit", "local_file"], ...] = (
        "mcp_explicit",
        "local_file",
        "mcp_delivery",
    )
    for channel2 in unauth_proj_channels:
        store.record_usage(
            SkillUsageEvent(
                "ev-r11-proj-reg",
                refs.owner_id,
                "repo-r11-t2",
                "task-r11-p-pre",
                "grp-r11-proj",
                "var-r11-p",
                rec_p.ref,
                channel2,
                channel2 == "mcp_delivery",
                channel2 == "mcp_delivery",
                True,
                store.now + timedelta(minutes=10),
                served_receipt_id=r_p_pre.served_receipt_id if channel2 == "mcp_delivery" else None,
                read_ack_id="ack-r11-p-pre" if channel2 == "mcp_delivery" else None,
                delivery_id=dlv_p_pre if channel2 == "mcp_delivery" else None,
                principal_id=p_a2.principal_id,
            ),
            principal=p_a2,
        )
    assert store.skills[rec_p.ref].reuse_read_ack_count == 0

    # Revert repo-r11-t2 back to refs.owner_id via register_repo
    store.register_repo(RepoPolicy("repo-r11-t2", refs.owner_id), principals=(p_a2,))
    assert (p_b2.principal_id, "repo-r11-t2") not in store.grants
    assert (p_a2.principal_id, "repo-r11-t2") in store.grants

    # Former other-owner principal p_b2 with previously issued r_m is now rejected
    store.record_usage(
        SkillUsageEvent(
            "ev-r11-other-stale",
            refs.other_owner_id,
            "repo-r11-t2",
            "task-r11-m",
            "grp-r11-other",
            "var-r11-m",
            rec_m.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now + timedelta(minutes=11),
            served_receipt_id=r_m.served_receipt_id,
            read_ack_id="ack-r11-m",
            delivery_id=dlv_m,
            principal_id=p_b2.principal_id,
        ),
        principal=p_b2,
    )
    ev_other = store.evaluate_default_switch(
        refs.other_owner_id,
        "grp-r11-other",
        "var-r11-m",
        config=DefaultThresholdConfig(min_read_acks=1, min_distinct_repos=1, min_distinct_tasks_single_repo=1),
    )
    assert ev_other.valid_read_ack_count == 0

    # Restored owner p_a2 can now admit genuine PROJECT mcp_delivery reusing ev-r11-proj-reg
    dlv_p_ok = store.create_delivery(p_a2, "repo-r11-t2", "task-r11-p-ok", (rec_p.ref,))
    r_p_ok = store.get_artifact(
        p_a2, "repo-r11-t2", rec_p.ref, delivery_id=dlv_p_ok, task_id="task-r11-p-ok", now=store.now
    )
    assert isinstance(r_p_ok.served_receipt_id, str)
    store.record_usage(
        SkillUsageEvent(
            "ev-r11-proj-reg",
            refs.owner_id,
            "repo-r11-t2",
            "task-r11-p-ok",
            "grp-r11-proj",
            "var-r11-p",
            rec_p.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now + timedelta(minutes=12),
            served_receipt_id=r_p_ok.served_receipt_id,
            read_ack_id="ack-r11-p-ok",
            delivery_id=dlv_p_ok,
            principal_id=p_a2.principal_id,
        ),
        principal=p_a2,
    )
    assert store.skills[rec_p.ref].reuse_read_ack_count == 1

    # Positive control: while refs.owner_id genuinely owns repo-r11-t2, mcp_explicit DOES lock ev-r11-active-lock
    dlv_p_lock = store.create_delivery(p_a2, "repo-r11-t2", "task-r11-p-lock", (rec_p.ref,))
    r_p_lock = store.get_artifact(
        p_a2, "repo-r11-t2", rec_p.ref, delivery_id=dlv_p_lock, task_id="task-r11-p-lock", now=store.now
    )
    assert isinstance(r_p_lock.served_receipt_id, str)
    store.record_usage(
        SkillUsageEvent(
            "ev-r11-active-lock",
            refs.owner_id,
            "repo-r11-t2",
            "task-r11-p-lock",
            "grp-r11-proj",
            "var-r11-p",
            rec_p.ref,
            "mcp_explicit",
            False,
            False,
            True,
            store.now + timedelta(minutes=13),
            principal_id=p_a2.principal_id,
        ),
        principal=p_a2,
    )
    store.record_usage(
        SkillUsageEvent(
            "ev-r11-active-lock",
            refs.owner_id,
            "repo-r11-t2",
            "task-r11-p-lock",
            "grp-r11-proj",
            "var-r11-p",
            rec_p.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now + timedelta(minutes=14),
            served_receipt_id=r_p_lock.served_receipt_id,
            read_ack_id="ack-r11-p-lock",
            delivery_id=dlv_p_lock,
            principal_id=p_a2.principal_id,
        ),
        principal=p_a2,
    )
    assert store.skills[rec_p.ref].reuse_read_ack_count == 1


def test_register_repo_failure_keeps_policies_grants_principals_and_checkouts_unchanged() -> None:
    """Round-12 Imp #4: invalid register_repo refuses atomically before altering state."""
    store, refs = build_repo_xy_batch_dataset()
    p_orig = Principal("p-r12-orig", refs.owner_id, "codex", "mac-r12-orig")
    p_new = Principal("p-r12-new", refs.other_owner_id, "codex", "mac-r12-new")
    store.register_repo(
        RepoPolicy("repo-r12-atomic", refs.owner_id),
        principals=(p_orig,),
        checkout_ids=("chk-r12-orig",),
    )

    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y, "repo-r12-atomic": p_orig}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as err:
        store.register_repo(
            RepoPolicy("repo-r12-atomic", refs.other_owner_id),
            principals=(p_new,),
            checkout_ids=("chk-r12-valid-prefix", "   "),
        )
    assert err.value.code is ErrorCode.INVALID_INPUT
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
    assert store.repo_policies["repo-r12-atomic"].owner_id == refs.owner_id
    assert (p_orig.principal_id, "repo-r12-atomic") in store.grants
    assert (p_new.principal_id, "repo-r12-atomic") not in store.grants
    assert p_new.principal_id not in store.registered_principals
    assert "chk-r12-valid-prefix" not in store.checkout_ids

    # Brand-new repo failure leaves all tables untouched too
    with pytest.raises(BrainError) as err_new:
        store.register_repo(
            RepoPolicy("repo-r12-brandnew", refs.owner_id),
            principals=(Principal("p-r12-bn", refs.owner_id, "codex", "mac-r12-bn"),),
            checkout_ids=("chk-r12-bn-good", ""),
        )
    assert err_new.value.code is ErrorCode.INVALID_INPUT
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))

    # Positive twin: valid checkout_ids commits cleanly
    store.register_repo(
        RepoPolicy("repo-r12-atomic", refs.other_owner_id),
        principals=(p_new,),
        checkout_ids=("chk-r12-valid-prefix",),
    )
    assert store.repo_policies["repo-r12-atomic"].owner_id == refs.other_owner_id
    assert (p_orig.principal_id, "repo-r12-atomic") not in store.grants
    assert (p_new.principal_id, "repo-r12-atomic") in store.grants
    assert "chk-r12-valid-prefix" in store.checkout_ids


def _op_dispatch(
    bridge: Any,
    rt: Any,
    cred: Any,
    tool: str,
    args: dict[str, Any],
    *,
    scope: Any,
) -> dict[str, Any]:
    from superbrain.core.kernel import CallContext, Identity, PrivateRequestAuth
    from superbrain.core.wire import SCHEMA_VERSION, normalize_call

    call = normalize_call(tool, {"schema_version": SCHEMA_VERSION, **args}, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    res: dict[str, Any] = bridge.dispatch(call, ctx, auth=auth)
    assert res.get("ok") is True, res
    data: dict[str, Any] = res["data"]
    return data


def _op_approve_3phase(
    op_svc: Any,
    cli_actor: Principal,
    *,
    proposal_ref: str,
    signer_id: str,
    signer_key: Any,
    promotion_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    import base64

    chal_body: dict[str, Any] = {"proposal_id": proposal_ref}
    if promotion_payload is not None:
        chal_body["promotion"] = promotion_payload
    chal_prep = op_svc.prepare_call("/v2/operator/proposal/approve", cli_actor, chal_body)
    assert chal_prep.immediate is not None
    raw_chal = chal_prep.immediate["challenge"]
    assert isinstance(raw_chal, dict)
    chal_msg = ApprovalMessage.from_dict(raw_chal)
    sig = sign_approval_message(chal_msg, signer_key)
    apr_body: dict[str, Any] = {
        "proposal_id": proposal_ref,
        "approval": {
            "message": chal_msg.to_dict(),
            "channel": ApprovalChannel.SSH_KEY.value,
            "signer_id": signer_id,
            "signature": base64.b64encode(sig).decode("ascii"),
        },
    }
    if promotion_payload is not None:
        apr_body["promotion"] = promotion_payload
    pending_prep = op_svc.prepare_call("/v2/operator/proposal/approve", cli_actor, apr_body)
    assert pending_prep.pending is not None
    nsc = op_svc.verify_pending(pending_prep.pending)
    return dict(op_svc.commit_call(pending_prep.pending, new_sign_count=nsc))


def _default_proposal_payload(prop: DefaultSwitchProposal) -> dict[str, Any]:
    return {
        "proposal_id": prop.proposal_id,
        "owner_id": prop.owner_id,
        "group_id": prop.group_id,
        "current_default_variant": prop.current_default_variant,
        "current_default_ref": None if prop.current_default_ref is None else prop.current_default_ref.to_dict(),
        "candidate_variant": prop.candidate_variant,
        "candidate_ref": prop.candidate_ref.to_dict(),
        "candidate_closure_digests": [d.to_dict() for d in prop.candidate_closure_digests],
        "valid_read_ack_count": prop.valid_read_ack_count,
        "distinct_repos": prop.distinct_repos,
        "distinct_tasks": prop.distinct_tasks,
        "candidate_succeeded_count": prop.candidate_succeeded_count,
        "candidate_total_count": prop.candidate_total_count,
        "default_succeeded_count": prop.default_succeeded_count,
        "default_total_count": prop.default_total_count,
        "threshold_config": {
            "min_read_acks": prop.threshold_config.min_read_acks,
            "min_distinct_repos": prop.threshold_config.min_distinct_repos,
            "min_distinct_tasks_single_repo": prop.threshold_config.min_distinct_tasks_single_repo,
            "require_non_inferior_success_rate": prop.threshold_config.require_non_inferior_success_rate,
        },
    }


def _manifest_payload(manifest: CanonicalPromotionManifest) -> dict[str, Any]:
    return {
        "schema_version": manifest.schema_version,
        "store_id": manifest.store_id,
        "owner_id": manifest.owner_id,
        "source_repo_id": manifest.source_repo_id,
        "target_scope": "owner",
        "items": [item.to_dict() for item in manifest.items],
    }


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




