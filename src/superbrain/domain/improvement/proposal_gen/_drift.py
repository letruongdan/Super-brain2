"""Policy/target drift detection and Phase-2/3 approval/grant verification helpers for SP6 proposal oracle."""

from __future__ import annotations

import hashlib
from datetime import datetime

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ManagedFormat, assert_not_skill_or_internal_target
from superbrain.domain.improvement.proposal_gen._grant import RecoveryGrant
from superbrain.domain.improvement.proposal_gen.models import (
    RESERVED_SKILL_SCOPE_DIGEST_NAME,
    SUPPORTED_RISK_POLICY_VERSIONS,
    ComponentId,
    DeliveryChannel,
    GeneratedProposalRecord,
    PolicySnapshot,
    TargetSnapshotEntry,
    WorldSnapshot,
)

_MAX_ITEMS = 1024


def expected_phase2_receipt_id(record: GeneratedProposalRecord) -> str:
    """Compute the canonical Phase-2 receipt identifier bound to proposal_id and challenge nonce."""
    payload = f"{record.proposal_id}:{record.challenge_preview.nonce}".encode()
    return f"apr-rcpt-{hashlib.sha256(payload).hexdigest()[:32]}"


def expected_phase2_skill_scope_digest(record: GeneratedProposalRecord) -> str | None:
    """Return canonical Phase-2 C6 ``skill_scope`` digest bound to ``proposal_id``, ``scope``, and ``skill_ref``."""
    if record.pinned_skill is None or record.skill_scope is None:
        return None
    return digest_bytes(canonical_json({
        "proposal_id": record.proposal_id,
        "scope": record.skill_scope.value,
        "skill_ref": record.pinned_skill.full_ref,
    }))


def expected_phase3_resource_digests(record: GeneratedProposalRecord) -> tuple[ResourceDigest, ...] | None:
    """Return Phase-3 resource digests, domain-separating C6 skill_scope within the 1024-item cap."""
    if len(record.resource_digests) > _MAX_ITEMS:
        return None
    if record.change_proposal is not None:
        return record.resource_digests
    if record.approval_receipt_id != expected_phase2_receipt_id(record):
        return None
    scope_indices = [i for i, d in enumerate(record.resource_digests) if d.name == RESERVED_SKILL_SCOPE_DIGEST_NAME]
    if len(scope_indices) != 1:
        return None
    idx = scope_indices[0]
    exp_p2_scope = expected_phase2_skill_scope_digest(record)
    if exp_p2_scope is None or record.resource_digests[idx].digest != exp_p2_scope:
        return None
    p3_scope = digest_bytes(canonical_json({
        "phase": "apply",
        "proposal_id": record.proposal_id,
        "approval_receipt_id": record.approval_receipt_id,
        "scope": record.resource_digests[idx].digest,
    }))
    return tuple(
        ResourceDigest(RESERVED_SKILL_SCOPE_DIGEST_NAME, p3_scope) if i == idx else d
        for i, d in enumerate(record.resource_digests)
    )


def validate_world_envelope(world: object) -> WorldSnapshot:
    """Validate outer ``WorldSnapshot`` and ``PolicySnapshot`` types upfront."""
    if not isinstance(world, WorldSnapshot) or not isinstance(world.policy, PolicySnapshot):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_world_snapshot")
    return world


def validate_world_targets(world: WorldSnapshot) -> None:
    """Validate ``world.targets`` element types after cap enforcement and before indexing."""
    if not isinstance(world.targets, tuple) or any(not isinstance(e, TargetSnapshotEntry) for e in world.targets):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_world_target")


def validate_world_skill_resources(world: WorldSnapshot) -> None:
    """Validate ``world.skill_resource_digests`` element types after cap enforcement and before sorting."""
    if (not isinstance(world.skill_resource_digests, tuple)
            or any(not isinstance(d, ResourceDigest) for d in world.skill_resource_digests)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_skill_resource_digest")


def check_record_risk_policy(record: GeneratedProposalRecord) -> tuple[ErrorCode, str, bool] | None:
    """Reject legacy pending/approved ``c1``/``c4`` static non-Markdown or unsliced proposals carrying ``LOW`` risk."""
    if record.component in (ComponentId.C1, ComponentId.C4) and record.channel is DeliveryChannel.STATIC:
        non_md_pinned = any(
            t.managed_format is not ManagedFormat.MARKDOWN or t.managed_slice_digest is None
            for t in record.pinned_targets
        )
        non_md_prop = record.change_proposal is not None and any(
            t.managed_format is not ManagedFormat.MARKDOWN or t.managed_slice_digest is None
            for t in record.change_proposal.targets
        )
        if (non_md_pinned or non_md_prop) and record.risk_level is not RiskLevel.HIGH:
            return ErrorCode.REVISION_CONFLICT, "policy_drift:c1_c4_non_markdown_requires_high_risk", True
    return None


def detect_policy_and_target_drift(
    record: GeneratedProposalRecord, live: WorldSnapshot,
) -> tuple[ErrorCode | None, str | None, bool]:
    """Detect Q25 violations, policy drift, and target/skill drift; return (code, reason, requires_regen)."""
    validate_world_envelope(live)
    if risk_err := check_record_risk_policy(record):
        return risk_err
    pinned, cur = record.pinned_policy, live.policy
    if cur.store_id != pinned.store_id or cur.owner_id != pinned.owner_id or cur.repo_id != pinned.repo_id:
        return ErrorCode.IDENTITY_MISMATCH, "policy_drift:identity_mismatch", True
    if cur.risk_policy_version not in SUPPORTED_RISK_POLICY_VERSIONS:
        return ErrorCode.UNSUPPORTED_VERSION, "policy_drift:unsupported_risk_policy_version", True
    if cur.risk_policy_version != record.risk_policy_version:
        return ErrorCode.REVISION_CONFLICT, "policy_drift:risk_policy_version", True
    if cur.trust_generation != pinned.trust_generation:
        return ErrorCode.UNAUTHENTICATED, "policy_drift:trust_generation", True
    if cur.restore_epoch != pinned.restore_epoch:
        return ErrorCode.REVISION_CONFLICT, "policy_drift:restore_epoch", True
    if pinned.invalidate_on_any_repo_flag_change and (
        cur.repo_flags != pinned.repo_flags or cur.post_session_review != pinned.post_session_review
    ):
        return ErrorCode.REVISION_CONFLICT, "policy_drift:repo_flags", True
    if not cur.repo_flags.manual_submission:
        return ErrorCode.POLICY_UNAVAILABLE, "policy_drift:manual_submission_disabled", True
    if record.from_post_session_review and not cur.post_session_review:
        return ErrorCode.POLICY_UNAVAILABLE, "policy_drift:post_session_review_disabled", True
    if record.uses_capture and not cur.repo_flags.automatic_capture:
        return ErrorCode.POLICY_UNAVAILABLE, "policy_drift:automatic_capture_disabled", True

    if record.change_proposal is not None:
        if not isinstance(live.targets, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid_world_target")
        if (len(live.targets) > _MAX_ITEMS or len(record.pinned_targets) > _MAX_ITEMS
                or len(record.change_proposal.targets) > _MAX_ITEMS
                or len(record.change_proposal.targets) != len(record.pinned_targets)):
            return ErrorCode.INVALID_INPUT, "target_limit_exceeded", True
        validate_world_targets(live)
        snap_map = {(e.target_root, e.normalized_rel_path): e for e in live.targets}
        for spec, prop_t in zip(record.pinned_targets, record.change_proposal.targets, strict=True):
            try:
                assert_not_skill_or_internal_target(
                    spec.target_root, spec.rel_path, data_root=live.data_root, home_dir=live.home_dir,
                )
            except BrainError as err:
                return err.code, "q25_forbidden_target_path", True
            snap = snap_map.get((spec.target_root, prop_t.normalized_rel_path))
            if snap is None:
                return ErrorCode.NOT_FOUND, "target_drift:snapshot_missing", True
            if snap.parent_is_link or snap.target_is_link or snap.parent_physical_id != spec.parent_physical_id:
                return ErrorCode.UNSAFE_PATH, "target_drift:parent_or_link_changed", True
            if snap.present != spec.base_present:
                return ErrorCode.REVISION_CONFLICT, "target_drift:existence_changed", True
            if spec.base_present:
                if snap.file_physical_id != spec.base_physical_id:
                    return ErrorCode.REVISION_CONFLICT, "target_drift:physical_identity_changed", True
                if snap.file_digest != spec.base_digest:
                    return ErrorCode.REVISION_CONFLICT, "target_drift:file_digest_changed", True
            if spec.managed_slice_digest is not None and snap.managed_slice_digest != spec.managed_slice_digest:
                return ErrorCode.REVISION_CONFLICT, "target_drift:managed_slice_changed", True

    if record.pinned_skill is not None:
        if not isinstance(live.skill_resource_digests, tuple):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid_skill_resource_digest")
        if len(record.skill_base_resources) + 1 > _MAX_ITEMS or len(live.skill_resource_digests) + 1 > _MAX_ITEMS:
            return ErrorCode.INVALID_INPUT, "resource_limit_exceeded", True
        validate_world_skill_resources(live)
        if live.skill_quarantined_or_revoked:
            return ErrorCode.QUARANTINED, "target_drift:skill_quarantined_or_revoked", True
        if live.skill_head_ref != record.pinned_skill.base_head_ref:
            return ErrorCode.REVISION_CONFLICT, "target_drift:skill_head_changed", True
        expected_res = sorted(record.skill_base_resources, key=lambda d: d.name)
        actual_res = sorted(live.skill_resource_digests, key=lambda d: d.name)
        if actual_res != expected_res:
            return ErrorCode.REVISION_CONFLICT, "target_drift:skill_resources_changed", True
    return None, None, False


def matches_approval_message(
    record: GeneratedProposalRecord,
    live: WorldSnapshot,
    approval: ApprovalMessage,
    *,
    expected_action: ApprovalAction,
    expected_trust_generation: int,
    expected_resource_digests: tuple[ResourceDigest, ...] | None = None,
    require_challenge_match: bool = False,
) -> bool:
    """Verify full subject, digest, target, policy, and generation binding for Phase-2/3 approvals."""
    validate_world_envelope(live)
    exp_raw = record.resource_digests if expected_resource_digests is None else expected_resource_digests
    cp = record.change_proposal
    if (
        len(exp_raw) > _MAX_ITEMS
        or len(approval.resource_digests) > _MAX_ITEMS
        or (cp is not None and len(cp.targets) > _MAX_ITEMS)
        or len(approval.target_files) > _MAX_ITEMS
    ):
        return False
    if expected_resource_digests is None and record.pinned_skill is not None:
        exp_p2_scope = expected_phase2_skill_scope_digest(record)
        scope_digs = [d.digest for d in exp_raw if d.name == RESERVED_SKILL_SCOPE_DIGEST_NAME]
        if exp_p2_scope is None or len(scope_digs) != 1 or scope_digs[0] != exp_p2_scope:
            return False
    exp_tgt_raw = cp.to_target_files() if cp is not None else ()
    expected_digests = sorted(exp_raw, key=lambda d: d.name)
    actual_digests = sorted(approval.resource_digests, key=lambda d: d.name)
    expected_targets = sorted(exp_tgt_raw, key=lambda f: (f.root_path, f.normalized_rel_path))
    actual_targets = sorted(approval.target_files, key=lambda f: (f.root_path, f.normalized_rel_path))
    challenge_ok = (
        True if not require_challenge_match else (
            approval.nonce == record.challenge_preview.nonce
            and approval.expires_at == record.challenge_preview.expires_at
        )
    )
    return (
        challenge_ok
        and approval.store_id == record.pinned_policy.store_id
        and approval.store_id == live.policy.store_id
        and approval.owner_id == record.owner_id
        and approval.owner_id == live.policy.owner_id
        and approval.trust_generation == expected_trust_generation
        and approval.action is expected_action
        and approval.subject_id == record.subject_id
        and approval.subject_revision == record.subject_revision
        and approval.risk_level is record.risk_level
        and approval.risk_policy_version == record.risk_policy_version
        and approval.risk_policy_version == live.policy.risk_policy_version
        and actual_digests == expected_digests
        and actual_targets == expected_targets
    )


def check_target_grant_capacity(fin_world: WorldSnapshot, journal_id: str) -> None:
    """Verify target registry capacity (< 1024) and journal_id uniqueness before grant admission."""
    if len(fin_world.policy.active_recovery_grants) >= _MAX_ITEMS:
        raise BrainError(ErrorCode.INVALID_INPUT, "recovery_grant_limit_exceeded")
    if any(g.journal_id == journal_id for g in fin_world.policy.active_recovery_grants):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "duplicate_recovery_grant_journal_id")


def validate_apply_grant_binding(
    record: GeneratedProposalRecord,
    live: WorldSnapshot,
    *,
    recovery_grant: RecoveryGrant,
    grant_active: bool,
    grant_trust_generation: int | None,
) -> tuple[ErrorCode, str] | None:
    """Validate scoped ``RecoveryGrant`` binding against proposal, payload, receipt, and live policy authority."""
    validate_world_envelope(live)
    if (risk_err := check_record_risk_policy(record)) is not None:
        return risk_err[0], risk_err[1]
    if (
        len(recovery_grant.resource_digests) > _MAX_ITEMS
        or len(recovery_grant.target_files) > _MAX_ITEMS
        or len(record.resource_digests) > _MAX_ITEMS
        or (record.change_proposal is not None and len(record.change_proposal.targets) > _MAX_ITEMS)
        or len(live.policy.active_recovery_grants) > _MAX_ITEMS
    ):
        return ErrorCode.INVALID_INPUT, "recovery_grant_limit_exceeded"
    exp_p2 = expected_phase2_receipt_id(record)
    exp_p3_digs = expected_phase3_resource_digests(record)
    if record.approval_receipt_id != exp_p2 or exp_p3_digs is None:
        return ErrorCode.UNAUTHENTICATED, "recovery_grant_scope_mismatch"
    exp_action = ApprovalAction.APPLY if record.change_proposal is not None else record.approval_action
    exp_scopes = (
        (RecoveryScope.CONTINUE, RecoveryScope.CONTINUE_OR_ROLLBACK)
        if record.change_proposal is not None else (RecoveryScope.NONE,)
    )
    expected_digests = sorted(exp_p3_digs, key=lambda d: (d.name, d.digest))
    grant_digests = sorted(recovery_grant.resource_digests, key=lambda d: (d.name, d.digest))
    expected_targets = sorted(
        record.change_proposal.to_target_files() if record.change_proposal is not None else (),
        key=lambda f: (f.root_path, f.normalized_rel_path, f.original_digest or ""),
    )
    grant_targets = sorted(
        recovery_grant.target_files,
        key=lambda f: (f.root_path, f.normalized_rel_path, f.original_digest or ""),
    )
    if (
        recovery_grant.proposal_id != record.proposal_id
        or recovery_grant.subject_id != record.subject_id
        or recovery_grant.subject_id != record.challenge_preview.subject_id
        or recovery_grant.action is not exp_action
        or recovery_grant.recovery_scope not in exp_scopes
        or recovery_grant.store_id != record.pinned_policy.store_id
        or recovery_grant.store_id != live.policy.store_id
        or recovery_grant.owner_id != record.owner_id
        or recovery_grant.owner_id != live.policy.owner_id
        or recovery_grant.subject_revision != record.subject_revision
        or grant_digests != expected_digests
        or grant_targets != expected_targets
        or not recovery_grant.approval_receipt_id.startswith("apply-rcpt-")
        or recovery_grant.approval_receipt_id == record.approval_receipt_id
    ):
        return ErrorCode.UNAUTHENTICATED, "recovery_grant_scope_mismatch"
    same_j = [g for g in live.policy.active_recovery_grants if g.journal_id == recovery_grant.journal_id]
    if (
        not recovery_grant.active
        or not grant_active
        or recovery_grant.trust_generation != live.policy.trust_generation
        or (grant_trust_generation is not None and grant_trust_generation != live.policy.trust_generation)
        or len(same_j) != 1
        or same_j[0] != recovery_grant
        or not same_j[0].active
    ):
        return ErrorCode.UNAUTHENTICATED, "recovery_grant_inactive_or_stale"
    return None


def verify_apply_approval(
    record: GeneratedProposalRecord,
    live: WorldSnapshot,
    *,
    apply_approval: ApprovalMessage,
    channel: ApprovalChannel,
    signer_id: str | None,
    now: datetime,
    consumed_nonces: set[str],
    allowed: tuple[ApprovalChannel, ...],
    consume_nonce: bool = True,
) -> tuple[ErrorCode, str] | None:
    """Verify Phase-3 apply approval binding, Phase-2 receipt origin, TTL, and nonce consumption."""
    if type(channel) is not ApprovalChannel:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid channel")
    if not isinstance(apply_approval, ApprovalMessage):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid apply_approval")
    if channel not in allowed:
        return ErrorCode.UNAUTHENTICATED, "channel_forbidden_for_risk_or_layer2"
    if channel is not ApprovalChannel.TERMINAL and not signer_id:
        return ErrorCode.UNAUTHENTICATED, "signer_id_required"
    if record.approval_receipt_id != expected_phase2_receipt_id(record):
        return ErrorCode.UNAUTHENTICATED, "invalid_phase2_approval_receipt"
    exp_p3 = expected_phase3_resource_digests(record)
    is_s = record.change_proposal is not None
    exp_act = ApprovalAction.APPLY if is_s else record.approval_action
    scopes: tuple[RecoveryScope, ...] = (
        (RecoveryScope.CONTINUE, RecoveryScope.CONTINUE_OR_ROLLBACK) if is_s else (RecoveryScope.NONE,)
    )
    if (
        exp_p3 is None
        or apply_approval.recovery_scope not in scopes
        or not matches_approval_message(
            record,
            live,
            apply_approval,
            expected_action=exp_act,
            expected_trust_generation=live.policy.trust_generation,
            expected_resource_digests=exp_p3,
        )
    ):
        return ErrorCode.REVISION_CONFLICT, "apply_approval_mismatch"
    if now >= apply_approval.expires_at:
        return ErrorCode.UNAUTHENTICATED, "approval_expired"
    if apply_approval.nonce in consumed_nonces or apply_approval.nonce == record.challenge_preview.nonce:
        return ErrorCode.UNAUTHENTICATED, "approval_nonce_replayed"
    if consume_nonce:
        consumed_nonces.add(apply_approval.nonce)
    return None
