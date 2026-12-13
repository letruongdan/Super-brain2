"""Single-transaction batch promotion commit and crash recovery for SP4-4."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from superbrain.application._skill_promotion_eval import (
    PromotionGrantAuthorityPort,
    PromotionStoreReadPort,
    SkillRevisionLike,
    SourceRestrictionsCheckPort,
    VerifiedOperatorPromotionProof,
    abort_uncommitted_promotion_grant,
    check_scripted_risk_agreement,
    forbidden_identifiers_for_owner,
    load_verified_promotion_resources,
    verify_approval_signature,
    verify_open_promotion_grant_before_commit,
    verify_restore_epoch_parity,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    CLI_HARNESS_ID,
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillStatus
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.kernel import Principal
from superbrain.domain.skills.promotion import (
    PROMOTION_MANIFEST_SCHEMA_VERSION,
    CanonicalPromotionManifest,
    build_promotion_approval_message,
    skill_ref_digest,
    validate_promotion_resource_name,
)
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.skills import SkillPromotionGrantItemRecord, SkillPromotionGrantRecord


class StoreTxRunnerPort(Protocol):
    @property
    def store_id(self) -> str: ...
    def transaction(self) -> AbstractContextManager[object]: ...


class SkillBatchStorePort(PromotionStoreReadPort, Protocol):
    def current_restore_epoch(self) -> int: ...
    def read_revision_by_ref(self, ref: SkillRef) -> SkillRevisionLike | None: ...
    def list_heads_in_scope(self, *, owner_id: str, repo_id: str) -> tuple[tuple[SkillRef, str, str], ...]: ...
    def list_scope_head_rows(
        self, *, owner_id: str, scope: SkillScope, repo_key: str | None = ""
    ) -> tuple[SkillRevisionLike, ...]: ...
    def tx_promote_batch_to_owner(
        self,
        tx: object,
        *,
        owner_id: str,
        source_repo_id: str,
        items: Sequence[tuple[SkillRef, str, str, SkillRef | None]],
        approval_id: str,
        now: datetime,
    ) -> tuple[SkillRevisionLike, ...]: ...
    def read_batch_promotion_decision(self, *, owner_id: str, manifest_digest: str) -> str | None: ...
    def is_batch_promotion_rejected(self, *, owner_id: str, manifest_digest: str) -> bool: ...
    def tx_claim_batch_promotion_decision(
        self, tx: object, *, owner_id: str, manifest_digest: str, decision: str, approval_id: str
    ) -> None: ...
    def is_promotion_grant_committed_in_store(self, grant: SkillPromotionGrantRecord) -> bool: ...


class PolicyBatchAuthorityPort(PromotionGrantAuthorityPort, Protocol):
    def consume_approval_and_open_skill_promotion_grant(
        self,
        *,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        grant_id: str | None = None,
        source_repo_id: str,
        target_scope: str = "owner",
        grant_action: str = "skill_promote",
        manifest_digest: str,
        expected_restore_epoch: int,
        expected_subject_revision: int = 1,
        items: Sequence[SkillPromotionGrantItemRecord],
        now: datetime | None = None,
    ) -> SkillPromotionGrantRecord: ...

    def read_skill_promotion_grant(self, grant_id: str) -> SkillPromotionGrantRecord | None: ...
    def list_open_skill_promotion_grants(self) -> tuple[SkillPromotionGrantRecord, ...]: ...


def _check_manifest_binding(
    manifest: CanonicalPromotionManifest,
    *,
    store_id: str,
    approval: ApprovalMessage,
    expected_subject_revision: int = 1,
) -> tuple[ResourceDigest, ...]:
    if manifest.schema_version != PROMOTION_MANIFEST_SCHEMA_VERSION:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported_manifest_schema_version")
    scope_val = (
        manifest.target_scope.value if isinstance(manifest.target_scope, SkillScope) else manifest.target_scope
    )
    if scope_val != "owner" or not manifest.items:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_target_scope")
    if manifest.store_id != store_id:
        raise BrainError(ErrorCode.INVALID_INPUT, "manifest_store_id_mismatch")
    if approval.store_id != store_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store_id mismatch")
    if approval.risk_policy_version != RISK_POLICY_VERSION:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch")
    if approval.subject_revision != expected_subject_revision:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch")
    sorted_items = tuple(sorted(manifest.items, key=lambda i: i.sort_key()))
    if manifest.items != sorted_items:
        raise BrainError(ErrorCode.INVALID_INPUT, "manifest items not in canonical order")
    for item in manifest.items:
        seen_names: set[str] = set()
        for res_dig in item.closure_resource_digests:
            name = validate_promotion_resource_name(res_dig.name)
            if name in seen_names:
                raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource name")
            seen_names.add(name)
    expected_msg = build_promotion_approval_message(
        manifest,
        trust_generation=approval.trust_generation,
        nonce=approval.nonce,
        expires_at=approval.expires_at,
        action=approval.action,
        risk_policy_version=approval.risk_policy_version,
        subject_revision=approval.subject_revision,
    )
    if approval.subject_id != manifest.manifest_digest():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "manifest_digest_mismatch")
    if sorted(approval.resource_digests, key=lambda d: d.name) != list(expected_msg.resource_digests):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_resource_digests_mismatch")
    return expected_msg.resource_digests


def _validate_batch_preconditions(
    store: StoreTxRunnerPort,
    skills: SkillBatchStorePort,
    policy: PolicyBatchAuthorityPort,
    *,
    manifest: CanonicalPromotionManifest,
    approval: ApprovalMessage,
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None,
    expected_subject_revision: int = 1,
) -> tuple[list[tuple[SkillRef, str, str, SkillRef | None]], list[SkillPromotionGrantItemRecord]]:
    if manifest.source_repo_id.startswith("__"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid source_repo_id")
    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
    decision = skills.read_batch_promotion_decision(
        owner_id=manifest.owner_id, manifest_digest=manifest.manifest_digest()
    )
    if decision == "rejected":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_rejected")
    if decision == "approved":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_already_approved")
    src_owner, _auto, manual_enabled = policy.repo_policy_flags(manifest.source_repo_id)
    if src_owner != manifest.owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "source_repo_id does not belong to owner")
    if not manual_enabled:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "repo_policy_disabled")
    _check_manifest_binding(
        manifest,
        store_id=store.store_id,
        approval=approval,
        expected_subject_revision=expected_subject_revision,
    )

    owner_heads = {
        (r.family_id, r.variant_key): r.ref
        for r in skills.list_scope_head_rows(owner_id=manifest.owner_id, scope=SkillScope.OWNER, repo_key="")
    }
    proj_heads = {
        (r.family_id, r.variant_key): r.ref
        for r in skills.list_scope_head_rows(
            owner_id=manifest.owner_id, scope=SkillScope.PROJECT, repo_key=manifest.source_repo_id
        )
    }
    forbidden_idents = forbidden_identifiers_for_owner(skills, policy, manifest.owner_id)
    tx_items: list[tuple[SkillRef, str, str, SkillRef | None]] = []
    grant_items: list[SkillPromotionGrantItemRecord] = []
    seen_refs: set[SkillRef] = set()

    for idx, item in enumerate(manifest.items):
        if item.skill_ref in seen_refs:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate skill_ref in manifest")
        seen_refs.add(item.skill_ref)
        rev = skills.read_revision_by_ref(item.skill_ref)
        if rev is None:
            head_ref = proj_heads.get((item.group_id, item.variant_id))
            if head_ref is not None and head_ref.skill_id == item.skill_ref.skill_id:
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT,
                    f"skill_ref_missing_or_epoch_changed:{item.skill_ref.skill_id}",
                )
            raise BrainError(ErrorCode.NOT_FOUND, f"wrong_owner:{item.skill_ref.skill_id}")
        if rev.owner_id != manifest.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, f"wrong_owner:{item.skill_ref.skill_id}")
        if rev.scope is not SkillScope.PROJECT or rev.repo_key != manifest.source_repo_id:
            raise BrainError(ErrorCode.INVALID_INPUT, f"source_repo_mismatch:{item.skill_ref.skill_id}")
        if rev.family_id != item.group_id or rev.variant_key != item.variant_id:
            raise BrainError(
                ErrorCode.REVISION_CONFLICT, f"promotion item group/variant drift:{item.skill_ref.skill_id}"
            )
        if rev.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"skill_not_active:{item.skill_ref.skill_id}")
        if proj_heads.get((item.group_id, item.variant_id)) != item.skill_ref:
            raise BrainError(
                ErrorCode.REVISION_CONFLICT, f"source_head_revision_changed:{item.skill_ref.skill_id}"
            )
        if owner_heads.get((item.group_id, item.variant_id)) != item.expected_owner_head_ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"owner_head_mismatch:{item.skill_ref.skill_id}")

        res_tuple, actual_closure, scripted = load_verified_promotion_resources(
            skills,
            policy,
            ref=item.skill_ref,
            l1_ref=rev.l1_ref,
            resources_meta=rev.resources,
            now=now,
            forbidden_identifiers=forbidden_idents,
            privacy=privacy,
            restrictions=restrictions,
        )
        if actual_closure != item.closure_resource_digests:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"resource_closure_changed:{item.skill_ref.skill_id}")
        check_scripted_risk_agreement(
            approval, res_tuple, scripted=scripted or rev.high_risk, skill_id=item.skill_ref.skill_id
        )
        tx_items.append((item.skill_ref, item.group_id, item.variant_id, item.expected_owner_head_ref))
        grant_items.append(
            SkillPromotionGrantItemRecord(
                item_order=idx,
                skill_id=item.skill_ref.skill_id,
                revision_epoch=item.skill_ref.revision_epoch,
                revision=item.skill_ref.revision,
                head_digest=item.skill_ref.digest,
                closure_digest=skill_ref_digest(item.skill_ref),
                expected_owner_head=item.expected_owner_head_ref,
            )
        )
    return tx_items, grant_items


def commit_batch_promotion_op(
    store: StoreTxRunnerPort,
    skills: SkillBatchStorePort,
    policy: PolicyBatchAuthorityPort,
    *,
    actor: Principal,
    manifest: CanonicalPromotionManifest,
    approval: ApprovalMessage,
    signer_id: str,
    channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
    signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None,
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
    new_sign_count: int | None = None,
    expected_subject_revision: int = 1,
    operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> tuple[SkillPromotionGrantRecord, tuple[SkillRef, ...]]:
    """Verify manifest & approval, open atomic policy grant, promote entire batch in 1 tx, commit grant."""
    if actor.harness_id != CLI_HARNESS_ID or actor.owner_id != manifest.owner_id:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "only owner CLI principal may commit promotions")
    if approval.action is not ApprovalAction.SKILL_PROMOTE:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_action_mismatch")
    if approval.owner_id != manifest.owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "approval owner mismatch")

    tx_items, grant_items = _validate_batch_preconditions(
        store,
        skills,
        policy,
        manifest=manifest,
        approval=approval,
        now=now,
        privacy=privacy,
        restrictions=restrictions,
        expected_subject_revision=expected_subject_revision,
    )
    verify_approval_signature(
        policy,
        approval=approval,
        signer_id=signer_id,
        channel=channel,
        signature=signature,
        ssh_verifier=ssh_verifier,
        operator_proof=operator_proof,
    )

    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())

    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval,
        signer_id=signer_id,
        channel=channel,
        new_sign_count=new_sign_count,
        source_repo_id=manifest.source_repo_id,
        target_scope="owner",
        grant_action="skill_promote",
        manifest_digest=manifest.manifest_digest(),
        expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision,
        items=grant_items,
        now=now,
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
            skills.tx_claim_batch_promotion_decision(
                tx, owner_id=manifest.owner_id, manifest_digest=manifest.manifest_digest(),
                decision="approved", approval_id=grant.approval_id,
            )
            promoted_rows = skills.tx_promote_batch_to_owner(
                tx,
                owner_id=manifest.owner_id,
                source_repo_id=manifest.source_repo_id,
                items=tx_items,
                approval_id=grant.approval_id,
                now=now,
            )
        store_committed = True
        crashpoint("skill.activate.after_head_commit_before_grant_end")
    except Exception:
        if not store_committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    committed = policy.end_skill_promotion_grant(grant.grant_id, status="committed")
    return committed, tuple(r.ref for r in promoted_rows)


def reject_batch_promotion_op(
    store: StoreTxRunnerPort, skills: SkillBatchStorePort, policy: PolicyBatchAuthorityPort, *,
    actor: Principal, manifest: CanonicalPromotionManifest, expected_digest: str, approval: ApprovalMessage,
    signer_id: str, channel: ApprovalChannel = ApprovalChannel.SSH_KEY, signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None, now: datetime, new_sign_count: int | None = None,
    expected_subject_revision: int = 1, operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> None:
    """Verify signed ``REJECT`` binding for ``manifest`` and record durable terminal rejection."""
    if actor.harness_id != CLI_HARNESS_ID or actor.owner_id != manifest.owner_id:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "only owner CLI principal may commit promotions")
    if manifest.source_repo_id.startswith("__"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid source_repo_id")
    if approval.action is not ApprovalAction.REJECT:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_action_mismatch")
    if approval.owner_id != manifest.owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "approval owner mismatch")
    if manifest.manifest_digest() != expected_digest:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "manifest_digest_mismatch")
    decision = skills.read_batch_promotion_decision(owner_id=manifest.owner_id, manifest_digest=expected_digest)
    if decision == "rejected":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_already_rejected")
    if decision == "approved":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_already_approved")
    _check_manifest_binding(
        manifest, store_id=store.store_id, approval=approval, expected_subject_revision=expected_subject_revision
    )
    verify_approval_signature(
        policy, approval=approval, signer_id=signer_id, channel=channel, signature=signature,
        ssh_verifier=ssh_verifier, operator_proof=operator_proof,
    )
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    grant_items = tuple(
        SkillPromotionGrantItemRecord(
            item_order=idx, skill_id=it.skill_ref.skill_id, revision_epoch=it.skill_ref.revision_epoch,
            revision=it.skill_ref.revision, head_digest=it.skill_ref.digest,
            closure_digest=skill_ref_digest(it.skill_ref), expected_owner_head=it.expected_owner_head_ref,
        )
        for idx, it in enumerate(manifest.items)
    )
    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count,
        source_repo_id="__batch_reject__", target_scope="owner", grant_action="reject",
        manifest_digest=expected_digest, expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision, items=grant_items, now=now,
    )
    committed = False
    try:
        verify_open_promotion_grant_before_commit(
            skills.current_restore_epoch(), policy, grant_id=grant.grant_id, approval=approval,
            signer_id=signer_id, channel=channel, signature=signature,
            ssh_verifier=ssh_verifier, operator_proof=operator_proof,
        )
        with store.transaction() as tx:
            skills.tx_claim_batch_promotion_decision(
                tx, owner_id=manifest.owner_id, manifest_digest=expected_digest,
                decision="rejected", approval_id=grant.approval_id,
            )
        committed = True
    except Exception:
        if not committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    policy.end_skill_promotion_grant(grant.grant_id, status="committed")


def reconcile_pending_promotions_op(
    skills: SkillBatchStorePort, policy: PolicyBatchAuthorityPort
) -> tuple[SkillPromotionGrantRecord, ...]:
    """Resolve open ``skill_promotion_grants`` after crash or policy restore cleanly."""
    reconciled: list[SkillPromotionGrantRecord] = []
    live_epoch = skills.current_restore_epoch()
    policy_epoch = policy.live_restore_epoch()
    for grant in policy.list_open_skill_promotion_grants():
        if grant.restore_epoch != live_epoch or grant.restore_epoch != policy_epoch:
            reconciled.append(policy.end_skill_promotion_grant(grant.grant_id, status="invalidated_by_restore"))
            continue
        target_status = "committed" if skills.is_promotion_grant_committed_in_store(grant) else "aborted"
        reconciled.append(policy.end_skill_promotion_grant(grant.grant_id, status=target_status))
    return tuple(reconciled)
