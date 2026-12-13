"""Locked section 19 owner-default switch evaluation and single-tx commit operations."""

from __future__ import annotations

import json
from datetime import datetime

from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    SourceRestrictionsCheckPort,
    VerifiedOperatorPromotionProof,
    abort_uncommitted_promotion_grant,
    check_scripted_risk_agreement,
    forbidden_identifiers_for_owner,
    load_verified_promotion_resources,
    summarize_default_metrics,
    verify_approval_signature,
    verify_open_promotion_grant_before_commit,
    verify_restore_epoch_parity,
)
from superbrain.application._skill_promotion_variants import (
    PolicyVariantAuthorityPort,
    StoreCasTxPort,
    VariantStorePort,
    require_owner_cli,
    utc_iso,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
)
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillStatus
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.kernel import Principal
from superbrain.domain.skills.promotion import (
    DefaultSwitchEvaluation,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    build_default_switch_approval_message,
    compute_skill_closure_digests,
    evaluate_threshold_reason,
)
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.skills import SkillDefaultProposalRecord


def evaluate_default_switch_op(
    skills: VariantStorePort,
    policy: PromotionPolicyReadPort,
    *,
    owner_id: str,
    group_id: str,
    candidate_variant: str,
    config: DefaultThresholdConfig | None = None,
    store_policy: DefaultThresholdConfig | None = None,
    proposal_id: str | None = None,
    cutoff: datetime | None = None,
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
) -> DefaultSwitchEvaluation:
    """Evaluate section 19 ReadAck/diversity/rate gates for ``candidate_variant`` without mutating state."""
    if proposal_id is not None and (not proposal_id.strip() or proposal_id.startswith("__owner__:")):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid proposal_id")
    eff_cfg = config or DefaultThresholdConfig()
    eff_policy = store_policy or DefaultThresholdConfig()
    heads = {
        r.variant_key: r
        for r in skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
        if r.family_id == group_id
    }
    cand_row = heads.get(candidate_variant)
    if cand_row is None:
        raise BrainError(ErrorCode.NOT_FOUND, "candidate owner variant not found")
    cand_ref: SkillRef = cand_row.ref
    cur_var = skills.read_owner_default_variant(owner_id, group_id)
    cur_row = None if cur_var is None else heads.get(cur_var)
    cur_ref = None if cur_row is None else cur_row.ref

    metrics = summarize_default_metrics(
        skills, owner_id=owner_id, candidate_ref=cand_ref, default_ref=cur_ref, cutoff=cutoff
    )
    cand_rate = (
        (metrics.candidate_succeeded_count / metrics.candidate_total_count)
        if metrics.candidate_total_count > 0
        else 0.0
    )
    def_rate = (
        (metrics.default_succeeded_count / metrics.default_total_count)
        if metrics.default_total_count > 0
        else 0.0
    )

    if cand_row.status is not SkillStatus.ACTIVE:
        return DefaultSwitchEvaluation(
            False, "candidate_not_active_owner", metrics.valid_read_ack_count, metrics.distinct_repos,
            metrics.distinct_tasks, metrics.ignored_served_only_count, metrics.ignored_local_file_count,
            metrics.ignored_explicit_read_count, cand_rate, def_rate, None,
        )
    forbidden = forbidden_identifiers_for_owner(skills, policy, owner_id)
    try:
        _res, cand_closure, _scr = load_verified_promotion_resources(
            skills, policy, ref=cand_ref, l1_ref=cand_row.l1_ref,
            resources_meta=cand_row.resources, now=now,
            forbidden_identifiers=forbidden, privacy=privacy, restrictions=restrictions,
            check_content=False,
        )
    except BrainError as err:
        if err.code is ErrorCode.QUARANTINED:
            return DefaultSwitchEvaluation(
                False, "candidate_quarantined_or_restricted", 0, 0, 0,
                metrics.ignored_served_only_count, metrics.ignored_local_file_count,
                metrics.ignored_explicit_read_count, 0.0, def_rate, None,
            )
        raise
    if _scr or cand_row.high_risk:
        return DefaultSwitchEvaluation(
            False, "unactivated_scripted_resource", metrics.valid_read_ack_count, metrics.distinct_repos,
            metrics.distinct_tasks, metrics.ignored_served_only_count, metrics.ignored_local_file_count,
            metrics.ignored_explicit_read_count, cand_rate, def_rate, None,
        )
    fail_reason = evaluate_threshold_reason(
        valid_read_ack_count=metrics.valid_read_ack_count,
        distinct_repos=metrics.distinct_repos,
        distinct_tasks=metrics.distinct_tasks,
        candidate_succeeded=metrics.candidate_succeeded_count,
        candidate_total=metrics.candidate_total_count,
        default_succeeded=metrics.default_succeeded_count,
        default_total=metrics.default_total_count,
        config=eff_cfg,
        store_policy=eff_policy,
    )
    if fail_reason is not None:
        return DefaultSwitchEvaluation(
            False, fail_reason, metrics.valid_read_ack_count, metrics.distinct_repos, metrics.distinct_tasks,
            metrics.ignored_served_only_count, metrics.ignored_local_file_count, metrics.ignored_explicit_read_count,
            cand_rate, def_rate, None,
        )
    if proposal_id is not None:
        resolved_proposal_id = proposal_id
    else:
        auto_tag = digest_bytes(
            canonical_json({
                "cur": None if cur_ref is None else cur_ref.to_dict(),
                "cand": cand_ref.to_dict(),
                "closure": [d.to_dict() for d in cand_closure],
                "metrics": [
                    metrics.valid_read_ack_count, metrics.distinct_repos, metrics.distinct_tasks,
                    metrics.candidate_succeeded_count, metrics.candidate_total_count,
                    metrics.default_succeeded_count, metrics.default_total_count,
                ],
            })
        )[:12]
        base_pid = f"def-{owner_id}-{group_id}-{candidate_variant}-{auto_tag}"
        resolved_proposal_id = base_pid
        idx = 0
        while True:
            prev = skills.read_default_proposal(resolved_proposal_id, owner_id=owner_id)
            if prev is None or getattr(prev, "status", None) != "approved":
                break
            idx += 1
            resolved_proposal_id = f"{base_pid}-{idx}"
    prop = DefaultSwitchProposal(
        proposal_id=resolved_proposal_id,
        owner_id=owner_id,
        group_id=group_id,
        current_default_variant=cur_var,
        current_default_ref=cur_ref,
        candidate_variant=candidate_variant,
        candidate_ref=cand_ref,
        candidate_closure_digests=cand_closure,
        valid_read_ack_count=metrics.valid_read_ack_count,
        distinct_repos=metrics.distinct_repos,
        distinct_tasks=metrics.distinct_tasks,
        candidate_succeeded_count=metrics.candidate_succeeded_count,
        candidate_total_count=metrics.candidate_total_count,
        default_succeeded_count=metrics.default_succeeded_count,
        default_total_count=metrics.default_total_count,
        threshold_config=eff_cfg,
    )
    return DefaultSwitchEvaluation(
        True, "eligible", metrics.valid_read_ack_count, metrics.distinct_repos, metrics.distinct_tasks,
        metrics.ignored_served_only_count, metrics.ignored_local_file_count, metrics.ignored_explicit_read_count,
        cand_rate, def_rate, prop,
    )


def apply_default_switch_op(
    store: StoreCasTxPort,
    skills: VariantStorePort,
    policy: PolicyVariantAuthorityPort,
    *,
    actor: Principal,
    proposal: DefaultSwitchProposal,
    approval: ApprovalMessage,
    signer_id: str,
    channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
    signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None,
    store_policy: DefaultThresholdConfig | None = None,
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
    new_sign_count: int | None = None,
    expected_subject_revision: int = 1,
    operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> str:
    """Re-verify threshold/state/signature and switch owner default while leaving ``skill_pins`` untouched."""
    require_owner_cli(actor, proposal.owner_id)
    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
    existing = skills.read_default_proposal(proposal.proposal_id, owner_id=proposal.owner_id)
    if (
        existing is not None
        and existing.proposal_digest == proposal.proposal_digest()
        and existing.status == "rejected"
    ) or skills.is_default_proposal_rejected(
        owner_id=proposal.owner_id, proposal_digest=proposal.proposal_digest()
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_rejected")
    eff_policy = store_policy or DefaultThresholdConfig()
    if not proposal.threshold_config.is_stricter_or_equal_to(eff_policy):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")
    cur_def = skills.read_owner_default_variant(proposal.owner_id, proposal.group_id)
    if cur_def != proposal.current_default_variant:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_changed_since_proposal")
    heads = {
        r.variant_key: r
        for r in skills.list_scope_head_rows(owner_id=proposal.owner_id, scope=SkillScope.OWNER, repo_key="")
        if r.family_id == proposal.group_id
    }
    cand_head = heads.get(proposal.candidate_variant)
    if cand_head is None or cand_head.ref != proposal.candidate_ref:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_head_or_epoch_changed")
    ev = evaluate_default_switch_op(
        skills,
        policy,
        owner_id=proposal.owner_id,
        group_id=proposal.group_id,
        candidate_variant=proposal.candidate_variant,
        config=proposal.threshold_config,
        store_policy=eff_policy,
        proposal_id=proposal.proposal_id,
        now=now,
        privacy=privacy,
        restrictions=restrictions,
    )
    if not ev.eligible or ev.proposal is None:
        if ev.reason == "candidate_quarantined_or_restricted":
            raise BrainError(ErrorCode.QUARANTINED, ev.reason)
        if ev.reason == "unactivated_scripted_resource":
            raise BrainError(ErrorCode.INVALID_INPUT, ev.reason)
        if ev.reason == "candidate_not_active_owner":
            raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_not_active_owner")
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"threshold_no_longer_met:{ev.reason}")
    live_prop = ev.proposal
    if (
        live_prop.candidate_ref != proposal.candidate_ref
        or live_prop.current_default_ref != proposal.current_default_ref
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_head_or_epoch_changed")
    if (
        live_prop.candidate_closure_digests != proposal.candidate_closure_digests
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "resource_closure_changed")
    if (
        live_prop.valid_read_ack_count != proposal.valid_read_ack_count
        or live_prop.distinct_repos != proposal.distinct_repos
        or live_prop.distinct_tasks != proposal.distinct_tasks
        or live_prop.candidate_succeeded_count != proposal.candidate_succeeded_count
        or live_prop.candidate_total_count != proposal.candidate_total_count
        or live_prop.default_succeeded_count != proposal.default_succeeded_count
        or live_prop.default_total_count != proposal.default_total_count
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted")
    if live_prop.proposal_digest() != proposal.proposal_digest():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_proposal_mismatch")

    cand_row = skills.read_revision_by_ref(proposal.candidate_ref)
    assert cand_row is not None
    forbidden = forbidden_identifiers_for_owner(skills, policy, proposal.owner_id)
    res_tuple, _, scripted = load_verified_promotion_resources(
        skills, policy, ref=proposal.candidate_ref, l1_ref=cand_row.l1_ref,
        resources_meta=cand_row.resources, now=now,
        forbidden_identifiers=forbidden, privacy=privacy, restrictions=restrictions,
    )
    if compute_skill_closure_digests(res_tuple) != proposal.candidate_closure_digests:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "resource_closure_changed")
    check_scripted_risk_agreement(approval, res_tuple, scripted=scripted)
    expected = build_default_switch_approval_message(
        store.store_id, proposal,
        trust_generation=approval.trust_generation, nonce=approval.nonce, expires_at=approval.expires_at,
        action=approval.action, risk_policy_version=approval.risk_policy_version,
        subject_revision=approval.subject_revision,
    )
    if (
        approval.action is not ApprovalAction.SKILL_PROMOTE
        or approval.store_id != store.store_id
        or approval.owner_id != proposal.owner_id
        or approval.subject_id != proposal.proposal_digest()
        or sorted(approval.resource_digests, key=lambda d: d.name) != list(expected.resource_digests)
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_approval_mismatch")

    verify_approval_signature(
        policy, approval=approval, signer_id=signer_id, channel=channel, signature=signature,
        ssh_verifier=ssh_verifier, operator_proof=operator_proof,
    )
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval,
        signer_id=signer_id,
        channel=channel,
        new_sign_count=new_sign_count,
        source_repo_id="__default_switch__",
        target_scope="owner",
        grant_action="skill_promote",
        manifest_digest=proposal.proposal_digest(),
        expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision,
        items=(),
        now=now,
    )
    now_iso = utc_iso(now)
    rec = SkillDefaultProposalRecord(
        proposal_id=proposal.proposal_id,
        owner_id=proposal.owner_id,
        group_id=proposal.group_id,
        current_default_variant=proposal.current_default_variant,
        current_default_ref=proposal.current_default_ref,
        candidate_variant=proposal.candidate_variant,
        candidate_ref=proposal.candidate_ref,
        candidate_closure_digests_json=json.dumps([d.to_dict() for d in proposal.candidate_closure_digests]),
        valid_read_ack_count=proposal.valid_read_ack_count,
        distinct_repos=proposal.distinct_repos,
        distinct_tasks=proposal.distinct_tasks,
        candidate_succeeded_count=proposal.candidate_succeeded_count,
        candidate_total_count=proposal.candidate_total_count,
        default_succeeded_count=proposal.default_succeeded_count,
        default_total_count=proposal.default_total_count,
        proposal_digest=proposal.proposal_digest(),
        status="approved",
        approval_id=grant.approval_id,
        created_at=now_iso,
        updated_at=now_iso,
    )
    store_committed = False
    try:
        verify_open_promotion_grant_before_commit(
            skills.current_restore_epoch(),
            policy,
            grant_id=grant.grant_id,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            signature=signature,
            ssh_verifier=ssh_verifier,
            operator_proof=operator_proof,
        )
        crashpoint("skill.activate.after_policy_before_head_commit")
        with store.transaction() as tx:
            skills.tx_upsert_default_proposal(tx, rec)
        store_committed = True
        crashpoint("skill.activate.after_head_commit_before_grant_end")
    except Exception:
        if not store_committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    policy.end_skill_promotion_grant(grant.grant_id, status="committed")
    return proposal.candidate_variant


def reject_default_switch_op(
    store: StoreCasTxPort, skills: VariantStorePort, policy: PolicyVariantAuthorityPort, *,
    actor: Principal, proposal: DefaultSwitchProposal, expected_digest: str, approval: ApprovalMessage,
    signer_id: str, channel: ApprovalChannel = ApprovalChannel.SSH_KEY, signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None, now: datetime, new_sign_count: int | None = None,
    expected_subject_revision: int = 1, operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> None:
    """Verify signed ``REJECT`` binding for ``proposal`` and persist durable rejected state."""
    require_owner_cli(actor, proposal.owner_id)
    if proposal.proposal_digest() != expected_digest:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_proposal_mismatch")
    cand_rev = skills.read_revision_by_ref(proposal.candidate_ref)
    if (
        cand_rev is None
        or cand_rev.owner_id != proposal.owner_id
        or cand_rev.scope is not SkillScope.OWNER
        or cand_rev.family_id != proposal.group_id
        or cand_rev.variant_key != proposal.candidate_variant
    ):
        raise BrainError(ErrorCode.NOT_FOUND, "candidate_variant_not_found")
    existing = skills.read_default_proposal(proposal.proposal_id, owner_id=proposal.owner_id)
    if (
        existing is not None
        and existing.proposal_digest == expected_digest
        and existing.status != "pending_review"
    ) or skills.is_default_proposal_rejected(
        owner_id=proposal.owner_id, proposal_digest=expected_digest
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_not_pending")
    if approval.risk_policy_version != RISK_POLICY_VERSION:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch")
    if approval.subject_revision != expected_subject_revision:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch")
    expected = build_default_switch_approval_message(
        store.store_id, proposal, trust_generation=approval.trust_generation, nonce=approval.nonce,
        expires_at=approval.expires_at, action=approval.action, risk_policy_version=approval.risk_policy_version,
        subject_revision=approval.subject_revision,
    )
    if (
        approval.action is not ApprovalAction.REJECT
        or approval.store_id != store.store_id
        or approval.owner_id != proposal.owner_id
        or approval.subject_id != expected_digest
        or sorted(approval.resource_digests, key=lambda d: d.name) != list(expected.resource_digests)
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_approval_mismatch")
    verify_approval_signature(
        policy, approval=approval, signer_id=signer_id, channel=channel, signature=signature,
        ssh_verifier=ssh_verifier, operator_proof=operator_proof,
    )
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count,
        source_repo_id="__default_switch__", target_scope="owner", grant_action="reject",
        manifest_digest=expected_digest, expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision, items=(), now=now,
    )
    now_iso = utc_iso(now)
    rec = SkillDefaultProposalRecord(
        proposal_id=proposal.proposal_id, owner_id=proposal.owner_id, group_id=proposal.group_id,
        current_default_variant=proposal.current_default_variant, current_default_ref=proposal.current_default_ref,
        candidate_variant=proposal.candidate_variant, candidate_ref=proposal.candidate_ref,
        candidate_closure_digests_json=json.dumps([d.to_dict() for d in proposal.candidate_closure_digests]),
        valid_read_ack_count=proposal.valid_read_ack_count, distinct_repos=proposal.distinct_repos,
        distinct_tasks=proposal.distinct_tasks, candidate_succeeded_count=proposal.candidate_succeeded_count,
        candidate_total_count=proposal.candidate_total_count,
        default_succeeded_count=proposal.default_succeeded_count, default_total_count=proposal.default_total_count,
        proposal_digest=expected_digest, status="rejected", approval_id=grant.approval_id,
        created_at=now_iso, updated_at=now_iso,
    )
    committed = False
    try:
        verify_open_promotion_grant_before_commit(
            skills.current_restore_epoch(), policy, grant_id=grant.grant_id, approval=approval,
            signer_id=signer_id, channel=channel, signature=signature,
            ssh_verifier=ssh_verifier, operator_proof=operator_proof,
        )
        with store.transaction() as tx:
            skills.tx_record_default_rejection(tx, rec=rec)
        committed = True
    except Exception:
        if not committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    policy.end_skill_promotion_grant(grant.grant_id, status="committed")
