"""Policy/target drift detection and Phase-2/3 approval/grant verification helpers for SP6 proposal oracle."""

from __future__ import annotations

from superbrain.core._kernel_approval import ApprovalAction, ApprovalMessage, RecoveryScope
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import assert_not_skill_or_internal_target
from superbrain.domain.improvement.proposal_gen._grant import RecoveryGrant
from superbrain.domain.improvement.proposal_gen.models import (
    SUPPORTED_RISK_POLICY_VERSIONS,
    GeneratedProposalRecord,
    WorldSnapshot,
)


def detect_policy_and_target_drift(
    record: GeneratedProposalRecord, live: WorldSnapshot,
) -> tuple[ErrorCode | None, str | None, bool]:
    """Detect Q25 violations, policy drift, and target/skill drift; return (code, reason, requires_regen)."""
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
) -> bool:
    """Verify full subject, digest, target, policy, and generation binding for Phase-2/3 approvals."""
    expected_digests = sorted(record.resource_digests, key=lambda d: d.name)
    actual_digests = sorted(approval.resource_digests, key=lambda d: d.name)
    expected_targets = sorted(
        record.change_proposal.to_target_files() if record.change_proposal is not None else (),
        key=lambda f: (f.root_path, f.normalized_rel_path),
    )
    actual_targets = sorted(approval.target_files, key=lambda f: (f.root_path, f.normalized_rel_path))
    return (
        approval.store_id == record.pinned_policy.store_id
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


def validate_apply_grant_binding(
    record: GeneratedProposalRecord,
    live: WorldSnapshot,
    *,
    recovery_grant: RecoveryGrant,
    grant_active: bool,
    grant_trust_generation: int | None,
) -> tuple[ErrorCode, str] | None:
    """Validate scoped ``RecoveryGrant`` binding against proposal, payload, receipt, and live policy authority."""
    if len(recovery_grant.resource_digests) > 1024 or len(recovery_grant.target_files) > 1024:
        return ErrorCode.INVALID_INPUT, "recovery_grant_limit_exceeded"
    exp_action = ApprovalAction.APPLY if record.change_proposal is not None else record.approval_action
    exp_scopes = (
        (RecoveryScope.CONTINUE, RecoveryScope.CONTINUE_OR_ROLLBACK)
        if record.change_proposal is not None else (RecoveryScope.NONE,)
    )
    expected_digests = sorted(record.resource_digests, key=lambda d: (d.name, d.digest))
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
        or record.approval_receipt_id is None
        or not record.approval_receipt_id.startswith("apr-rcpt-")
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
