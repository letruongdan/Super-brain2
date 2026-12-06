"""SP4-4 Skill Promotion Test Pack & Fixture Oracle (scoped ``fixture``).

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md
  (§8.6-8.8, §11.3, §14.2, §20 cases 83-86, 92, 96, 99-100)
- docs/superpowers/plans/2026-12-05-sp4-review-promotion.md (SP4-4)
- docs/notes/2026-12-05-sp4-0-o9-and-decisions.md (§3 #5 Promotion, #6 Default & Dormant)

Scope note:
    Exercises the ``fixture`` promotion/variant store and reusable
    before/after assertions until SP3 skill tables and SP4-4
    ``application/skill_promotion.py`` land; Q25 pre-approval rejection of
    harness skill directories additionally tests the real ``ReviewApplyService``
    and ``assert_not_skill_or_internal_target``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.review_apply import ReviewApplyService, TargetWriteInput
from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RiskResource
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import RepoPolicy
from superbrain.core.proposals import ManagedFormat, assert_not_skill_or_internal_target
from superbrain.storage.proposals import PolicyApplyAuthority, StoreProposalAdapter
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.sp4_promotion_fixtures import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_READ_ACKS,
    MANIFEST_FIELD_TAGS,
    SP4_PROMOTION_SCOPE,
    CanonicalPromotionManifest,
    DatasetRefs,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    EvidenceRecord,
    FixturePromotionStore,
    SkillPinRecord,
    SkillRef,
    SkillResource,
    SkillScope,
    SkillStatus,
    SkillUsageEvent,
    SkillVersionRecord,
    assert_batch_promotion_transition,
    assert_promotion_state_unchanged,
    build_batch_promotion_manifest,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_repo_xy_batch_dataset,
    compute_skill_version_digest,
    sign_approval_message,
)


def _signed_batch(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    records: tuple[SkillVersionRecord, ...],
    *,
    nonce: str = "nonce-batch-001",
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    expected_owner_heads: dict[tuple[str, str], SkillRef | None] | None = None,
) -> tuple[CanonicalPromotionManifest, bytes, ApprovalMessage]:
    cur_now = now or store.now
    manifest = build_batch_promotion_manifest(
        store_id=refs.store_id,
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        records=records,
        expected_owner_heads=expected_owner_heads,
    )
    msg = build_promotion_approval_message(
        manifest,
        trust_generation=store.trust_generation,
        nonce=nonce,
        expires_at=cur_now + ttl,
        action=action,
    )
    sig = sign_approval_message(msg, refs.signer_key)
    return manifest, sig, msg


def test_manifest_tags_spec_locked_and_pending_s19_fields() -> None:
    assert SP4_PROMOTION_SCOPE == "fixture"
    assert MANIFEST_FIELD_TAGS["item.skill_ref"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["item.closure_resource_digests"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["target_scope"].classification == "spec_locked"
    assert MANIFEST_FIELD_TAGS["schema_version"].classification == "pending_§19"
    assert MANIFEST_FIELD_TAGS["source_repo_id"].classification == "pending_§19"
    assert MANIFEST_FIELD_TAGS["item.expected_owner_head_ref"].classification == "pending_§19"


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

    before = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1))
    result = store.commit_batch_promotion(
        refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now
    )
    assert set(result.promoted_refs) == {refs.alpha_v2.ref, refs.beta_v1.ref}
    after = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))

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
    """Plan anchor: mutating revision_epoch or resource bytes/digest on item 2 rejects whole batch atomically."""
    # 1. Restore bumps revision_epoch of item 2 with SAME skill_id, revision, and digest (§8.7, §20 case 96)
    store1, refs1 = build_repo_xy_batch_dataset(restore_epoch=1)
    manifest1, sig1, msg1 = _signed_batch(store1, refs1, (refs1.alpha_v2, refs1.beta_v1), nonce="nonce-epoch-01")
    # Simulate restore to epoch 2 re-storing beta_v1 with identical revision=1 and digest
    store1.restore_epoch = 2
    beta_replayed = replace(
        refs1.beta_v1,
        ref=SkillRef("skill-beta", 2, refs1.beta_v1.ref.revision, refs1.beta_v1.ref.digest),
    )
    del store1.skills[refs1.beta_v1.ref]
    store1.add_skill(beta_replayed, set_project_head=True)
    before1 = store1.capture_state(repo_ids=(refs1.repo_x, refs1.repo_y))

    with pytest.raises(BrainError) as epoch_err:
        store1.commit_batch_promotion(
            refs1.operator_cli, manifest1, msg1, refs1.signer.signer_id, sig1, now=store1.now
        )
    assert epoch_err.value.code in {ErrorCode.REVISION_CONFLICT, ErrorCode.NOT_FOUND}
    assert_promotion_state_unchanged(before1, store1.capture_state(repo_ids=(refs1.repo_x, refs1.repo_y)))

    # 2. Mutate resource bytes / digest on item 2 after signing approval
    store2, refs2 = build_repo_xy_batch_dataset()
    manifest2, sig2, msg2 = _signed_batch(store2, refs2, (refs2.alpha_v2, refs2.beta_v1), nonce="nonce-res-01")
    tampered_res = (
        refs2.beta_v1.resources[0],
        refs2.beta_v1.resources[1],
        SkillResource("examples.md", b"TAMPERED_RESOURCE_BYTES\n"),
    )
    store2.skills[refs2.beta_v1.ref] = replace(refs2.beta_v1, resources=tampered_res)
    before2 = store2.capture_state(repo_ids=(refs2.repo_x, refs2.repo_y))

    with pytest.raises(BrainError) as res_err:
        store2.commit_batch_promotion(
            refs2.operator_cli, manifest2, msg2, refs2.signer.signer_id, sig2, now=store2.now
        )
    assert res_err.value.code in {ErrorCode.REVISION_CONFLICT, ErrorCode.INTEGRITY_FAILURE}
    assert_promotion_state_unchanged(before2, store2.capture_state(repo_ids=(refs2.repo_x, refs2.repo_y)))


@pytest.mark.parametrize(
    "mutation_kind",
    [
        "head_revision_source_advanced",
        "owner_head_expected_conflict",
        "signer_revoked",
        "approval_expired",
        "nonce_replayed",
        "wrong_action",
        "policy_disabled",
        "policy_locked",
        "project_content_repo_name",
        "project_content_abs_path",
        "project_content_secret",
        "resource_quarantined",
        "wrong_target_scope",
        "wrong_source_repo",
        "mixed_repo_batch",
        "wrong_owner_item",
        "pending_approval_scripted_item",
        "unsupported_schema_version",
    ],
)
def test_atomic_whole_batch_refusal_matrix(mutation_kind: str) -> None:
    """Every single post-sign mutation refuses the whole batch and leaves BOTH alpha and beta untouched."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1), nonce="nonce-matrix-1")
    actor = refs.operator_cli
    now = store.now
    second_ref = refs.beta_v1.ref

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
    elif mutation_kind == "approval_expired":
        now = store.now + timedelta(minutes=11)
    elif mutation_kind == "nonce_replayed":
        store.consumed_nonces.add(msg.nonce)
    elif mutation_kind == "wrong_action":
        manifest, sig, msg = _signed_batch(
            store, refs, (refs.alpha_v2, refs.beta_v1), nonce="nonce-wrong-act", action=ApprovalAction.SKILL_ACTIVATE
        )
    elif mutation_kind == "policy_disabled":
        store.repo_policies[refs.repo_x] = RepoPolicy(
            refs.repo_x, refs.owner_id, provider_egress_enabled=True, manual_submission_enabled=False
        )
    elif mutation_kind == "policy_locked":
        store.policy_locked = True
    elif mutation_kind == "project_content_repo_name":
        bad_res = (SkillResource("SKILL.md", b"# Beta\nOnly applies to repo-x workspace.\n"),)
        bad_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_res)),
            resources=bad_res,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(bad_beta, set_project_head=True)
        second_ref = bad_beta.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta), nonce="nonce-pc-repo")
    elif mutation_kind == "project_content_abs_path":
        bad_res = (SkillResource("SKILL.md", b"# Beta\nRead D:\\private\\work\\secret.txt first.\n"),)
        bad_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_res)),
            resources=bad_res,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(bad_beta, set_project_head=True)
        second_ref = bad_beta.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta), nonce="nonce-pc-path")
    elif mutation_kind == "project_content_secret":
        bad_res = (
            SkillResource(
                "SKILL.md",
                b"# Beta\nUse <private>token=ghp_0123456789abcdef0123456789</private>.\n",
            ),
        )
        bad_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_res)),
            resources=bad_res,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(bad_beta, set_project_head=True)
        second_ref = bad_beta.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta), nonce="nonce-pc-sec")
    elif mutation_kind == "resource_quarantined":
        store.quarantine_digest(refs.beta_v1.resources[1].digest)
    elif mutation_kind == "wrong_target_scope":
        manifest = replace(manifest, target_scope=SkillScope.PUBLIC)
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce="nonce-scope",
            expires_at=now + timedelta(minutes=5),
        )
        sig = sign_approval_message(msg, refs.signer_key)
    elif mutation_kind == "wrong_source_repo":
        manifest = replace(manifest, source_repo_id=refs.repo_y)
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce="nonce-srepo",
            expires_at=now + timedelta(minutes=5),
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
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, y_rec), nonce="nonce-mixed-repo")
    elif mutation_kind == "wrong_owner_item":
        alien_res = (SkillResource("SKILL.md", b"# Alien Skill\nClean text.\n"),)
        alien_rec = SkillVersionRecord(
            ref=SkillRef("skill-alien", 1, 1, compute_skill_version_digest("skill-alien", alien_res)),
            owner_id=refs.other_owner_id,
            source_repo_id=refs.repo_other,
            group_id="grp-alien",
            variant_id="var-alien",
            scope=SkillScope.PROJECT,
            status=SkillStatus.ACTIVE,
            resources=alien_res,
            lineage=frozenset(),
        )
        store.add_skill(alien_rec, set_project_head=True)
        second_ref = alien_rec.ref
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, alien_rec), nonce="nonce-alien")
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
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, pending_rec), nonce="nonce-script")
    elif mutation_kind == "unsupported_schema_version":
        manifest = build_batch_promotion_manifest(
            store_id=refs.store_id,
            owner_id=refs.owner_id,
            source_repo_id=refs.repo_x,
            records=(refs.alpha_v2, refs.beta_v1),
            schema_version=99,
        )
        msg = build_promotion_approval_message(
            manifest,
            trust_generation=store.trust_generation,
            nonce="nonce-schema",
            expires_at=now + timedelta(minutes=5),
        )
        sig = sign_approval_message(msg, refs.signer_key)

    before = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    with pytest.raises(BrainError):
        store.commit_batch_promotion(actor, manifest, msg, refs.signer.signer_id, sig, now=now)
    after = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    assert_promotion_state_unchanged(before, after)
    assert after.skills[refs.alpha_v2.ref].scope is SkillScope.PROJECT
    assert after.skills[second_ref].scope is SkillScope.PROJECT


def test_quarantine_blocks_across_all_scopes_and_pins() -> None:
    """§8.7 & §20 cases 86, 100: quarantining a resource digest blocks pinned X and owner Y reads as redacted."""
    store, refs = build_repo_xy_batch_dataset()
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, refs.beta_v1), nonce="nonce-q-1")
    store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)

    # Quarantine alpha_v1's SKILL.md (pinned in X) and beta_v1's checklist.md (owner scope in Y)
    store.quarantine_digest(refs.alpha_v1.resources[0].digest)
    store.quarantine_digest(refs.beta_v1.resources[1].digest)

    x_read = store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref)
    assert x_read.status == "redacted"
    assert x_read.resources == {}

    y_read = store.get_artifact(refs.principal_y, refs.repo_y, refs.beta_v1.ref)
    assert y_read.status == "redacted"
    assert y_read.resources == {}


def test_variant_merge_proposal_diffs_union_lineage_and_separation_from_batch_promotion() -> None:
    """§8.8, §14.2, §20 case 97: merge proposal diffs BOTH variants and unions lineages before approval."""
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

    before = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    merged_res = (
        SkillResource(
            "SKILL.md",
            b"# Deploy\nApproach A+B: canary 10% then blue-green.\nVerify healthcheck and metrics.\n",
        ),
    )
    merge_prop = store.propose_variant_merge(
        proposal_id="merge-deploy-1",
        owner_id=refs.owner_id,
        group_id="grp-deploy",
        variant_a_ref=var_a.ref,
        variant_b_ref=var_b.ref,
        merged_resources=merged_res,
    )

    assert "Approach A: use blue-green." in merge_prop.diff_vs_a
    assert "Approach A+B: canary 10% then blue-green." in merge_prop.diff_vs_a
    assert "Approach B: use canary 10%." in merge_prop.diff_vs_b
    assert "Approach A+B: canary 10% then blue-green." in merge_prop.diff_vs_b
    assert merge_prop.merged_lineage == (var_a.lineage | var_b.lineage)
    assert merge_prop.status == "pending_review"

    # Before approval: both variants, pins, and owner default remain untouched!
    after_propose = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    assert after_propose.skills == before.skills
    assert after_propose.owner_heads == before.owner_heads
    assert after_propose.owner_defaults == before.owner_defaults
    assert after_propose.repo_pins == before.repo_pins

    # Batch promotion rejects already-owner variants / merge separation
    bad_manifest, bad_sig, bad_msg = _signed_batch(store, refs, (var_a, var_b), nonce="nonce-merge-sep")
    with pytest.raises(BrainError):
        store.commit_batch_promotion(
            refs.operator_cli, bad_manifest, bad_msg, refs.signer.signer_id, bad_sig, now=store.now
        )

    # Explicit merge approval creates merged version inheriting BOTH lineages and keeps pins untouched
    merged_rec = store.approve_variant_merge(
        refs.operator_cli,
        merge_prop.proposal_id,
        new_skill_id="skill-deploy-merged",
        new_variant_id="var-merged",
    )
    assert merged_rec.lineage == (var_a.lineage | var_b.lineage)
    after_approve = store.capture_state(repo_ids=(refs.repo_x, refs.repo_y))
    assert after_approve.repo_pins[(refs.owner_id, refs.repo_x, "grp-deploy")] == var_a.ref
    assert after_approve.repo_pins[(refs.owner_id, refs.repo_y, "grp-deploy")] == var_b.ref
    assert after_approve.owner_defaults[(refs.owner_id, "grp-deploy")] == "var-a"


def test_change_proposal_targeting_harness_skill_dir_rejected_pre_approval(trusted_tmp: Path) -> None:
    """§8.11 (Q25) & §20 case 92: ChangeProposal targeting any harness skill dir is rejected pre-approval."""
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

        for target_root, rel_path in harness_skill_targets:
            with pytest.raises(BrainError) as path_err:
                assert_not_skill_or_internal_target(
                    str(target_root), rel_path, data_root=str(data_root), home_dir=str(home)
                )
            assert path_err.value.code is ErrorCode.UNSAFE_PATH

            with pytest.raises(BrainError) as svc_err:
                svc.create_proposal(
                    owner_id="owner-dan",
                    kind="skill_sync",
                    reason="must never touch harness skill dir",
                    resources=(RiskResource("c1"),),
                    targets=(TargetWriteInput(target_root, rel_path, b"# Forbidden\n", ManagedFormat.RAW, "q25"),),
                )
            assert svc_err.value.code is ErrorCode.UNSAFE_PATH
            assert not (target_root / rel_path).exists()

        assert svc.list_proposals() == ()
    finally:
        rt.close()


@pytest.mark.parametrize("threshold_n", [DEFAULT_MIN_READ_ACKS, 3])
@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_default_switch_threshold_boundary_read_ack_only(threshold_n: int, offset: int) -> None:
    """§19 Default evidence boundary (n-1, n, n+1): only verified MCP Delivery ReadAck counts; pins stay stable."""
    store, refs = build_repo_xy_batch_dataset()
    # Set up grp-deploy with old default var-a (100% success) and candidate var-b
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

    # Give current default var-a 2 baseline successes (rate=1.0)
    for i in range(2):
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-def-{i}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_x if i == 0 else refs.repo_y,
                task_id=f"task-def-{i}",
                group_id="grp-def",
                variant_id="var-a",
                skill_ref=var_a.ref,
                channel="mcp_delivery",
                has_served_receipt=True,
                has_read_ack=True,
                task_succeeded=True,
                observed_at=store.now,
                served_receipt_id=f"sr-def-{i}",
                read_ack_id=f"ack-def-{i}",
            )
        )

    # Always add non-counting noise (ServedReceipt-only, local_file, explicit_read)
    for j in range(threshold_n):
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-served-only-{j}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_y,
                task_id=f"task-noise-s-{j}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="mcp_delivery",
                has_served_receipt=True,
                has_read_ack=False,
                task_succeeded=True,
                observed_at=store.now,
                served_receipt_id=f"sr-noise-{j}",
            )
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
            )
        )

    ack_count = threshold_n + offset
    for k in range(ack_count):
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-ack-{k}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_x if k % 2 == 0 else refs.repo_y,
                task_id=f"task-cand-{k}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="mcp_delivery",
                has_served_receipt=True,
                has_read_ack=True,
                task_succeeded=True,
                observed_at=store.now,
                served_receipt_id=f"sr-cand-{k}",
                read_ack_id=f"ack-cand-{k}",
            )
        )

    cfg = DefaultThresholdConfig(min_read_acks=threshold_n)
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
        # Proposal alone never mutates default or pins
        assert store.owner_defaults[(refs.owner_id, "grp-def")] == "var-a"
        assert store.repo_pins[(refs.owner_id, refs.repo_x, "grp-def")] == var_a.ref

        # Explicit approval shifts owner default to var-b, NEVER shifts repo X pin!
        msg = build_default_switch_approval_message(
            refs.store_id,
            ev.proposal,
            var_b.ref,
            trust_generation=store.trust_generation,
            nonce=f"nonce-def-{threshold_n}-{offset}",
            expires_at=store.now + timedelta(minutes=10),
        )
        sig = sign_approval_message(msg, refs.signer_key)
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
    # Valid ServedReceipt refreshes var-b so var-b stays active
    store.record_usage(
        SkillUsageEvent(
            event_id="u-dorm-served-b",
            owner_id=refs.owner_id,
            repo_id=refs.repo_y,
            task_id="task-dorm-b",
            group_id="grp-dorm",
            variant_id="var-b",
            skill_ref=var_b.ref,
            channel="mcp_delivery",
            has_served_receipt=True,
            has_read_ack=False,
            task_succeeded=True,
            observed_at=mid_time,
            served_receipt_id="sr-dorm-b",
        )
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
    """§8.11 & §20 case 99: stale Delivery returns no_longer_eligible after pin change; explicit read still works."""
    store, refs = build_repo_xy_batch_dataset()
    delivery_id = store.create_delivery(refs.principal_x, refs.repo_x, "task-deliv-1", (refs.alpha_v1.ref,))
    # While pinned to alpha_v1: delivery read works, explicit read of alpha_v2 works
    d_ok = store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=delivery_id)
    assert d_ok.status == "ok" and d_ok.read_mode == "delivery"
    exp_v2 = store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v2.ref)
    assert exp_v2.status == "ok" and exp_v2.read_mode == "explicit"

    # Change pin on repo_x to alpha_v2 -> old Delivery nominating alpha_v1 returns no_longer_eligible
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-alpha", refs.alpha_v2.ref))
    stale = store.get_artifact(refs.principal_x, refs.repo_x, refs.alpha_v1.ref, delivery_id=delivery_id)
    assert stale.status == "no_longer_eligible"
    assert stale.resources == {}


def test_default_switch_rejects_low_diversity_duplicate_ack_and_inferior_success() -> None:
    """§19 Default evidence: deduplicates repeated served_receipt_id, enforces diversity and non-inferior success."""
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
        ref=SkillRef("skill-div-b", 1, 1, compute_skill_version_digest("skill-div-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-div",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-div", "var-a")

    store.record_usage(
        SkillUsageEvent(
            "u-base-a",
            refs.owner_id,
            refs.repo_x,
            "task-base-a",
            "grp-div",
            "var-a",
            var_a.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now,
            served_receipt_id="sr-base-a",
            read_ack_id="ack-base-a",
        )
    )
    # 5 duplicate ReadAcks for the SAME served_receipt_id on 1 repo -> deduplicated to 1
    for i in range(5):
        store.record_usage(
            SkillUsageEvent(
                f"u-dup-{i}",
                refs.owner_id,
                refs.repo_x,
                "task-dup-1",
                "grp-div",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                store.now,
                served_receipt_id="sr-dup-only",
                read_ack_id="ack-dup-only",
            )
        )
    cfg = DefaultThresholdConfig()
    ev_dup = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_dup.valid_read_ack_count == 1
    assert ev_dup.eligible is False

    # Add 4 more distinct ReadAcks on SAME repo_x and ONLY 2 distinct tasks (< 2 repos and < 3 tasks)
    for i in range(4):
        store.record_usage(
            SkillUsageEvent(
                f"u-lowdiv-{i}",
                refs.owner_id,
                refs.repo_x,
                "task-dup-1" if i < 2 else "task-dup-2",
                "grp-div",
                "var-b",
                var_b.ref,
                "mcp_delivery",
                True,
                True,
                True,
                store.now,
                served_receipt_id=f"sr-lowdiv-{i}",
                read_ack_id=f"ack-lowdiv-{i}",
            )
        )
    ev_lowdiv = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_lowdiv.valid_read_ack_count == 5
    assert ev_lowdiv.eligible is False

    # Add repo_y ReadAck with task_succeeded=False -> 2 repos, 6 acks, but success_rate < 1.0 (inferior!)
    store.record_usage(
        SkillUsageEvent(
            "u-fail-y",
            refs.owner_id,
            refs.repo_y,
            "task-y-fail",
            "grp-div",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            False,
            store.now,
            served_receipt_id="sr-fail-y",
            read_ack_id="ack-fail-y",
        )
    )
    ev_inf = store.evaluate_default_switch(refs.owner_id, "grp-div", "var-b", config=cfg)
    assert ev_inf.valid_read_ack_count == 6
    assert ev_inf.eligible is False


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

    # Keep var_b active at day 89 while var_a goes dormant at day 90
    store.record_usage(
        SkillUsageEvent(
            "u-iso-b",
            refs.owner_id,
            refs.repo_y,
            "task-iso-b",
            "grp-iso",
            "var-b",
            var_b.ref,
            "mcp_delivery",
            True,
            True,
            True,
            store.now + timedelta(days=89),
            served_receipt_id="sr-iso-b",
            read_ack_id="ack-iso-b",
        )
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

    # Unauthorized principal cannot restore dormant variant
    with pytest.raises(BrainError):
        store.restore_dormant_variant(refs.principal_other, refs.owner_id, "grp-iso", "var-a", now=dorm_time)
    with pytest.raises(BrainError):
        store.restore_dormant_variant(refs.principal_y, refs.owner_id, "grp-iso", "var-a", now=dorm_time)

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
