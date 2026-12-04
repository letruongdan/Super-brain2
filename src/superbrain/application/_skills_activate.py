"""Activation and crash-reconciliation helpers for ``application.skills.SkillService`` (SP3-3)."""

from __future__ import annotations

import json
import mimetypes
import re
from collections.abc import Callable, Mapping
from datetime import datetime

from superbrain.core._kernel_approval import (
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RiskLevel,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import Principal, ResourceDigest, SkillRef, SkillStatus
from superbrain.domain.skills.model import (
    SkillPinChangedSubmissionResult,
    parse_skill_pin_change,
)
from superbrain.ports._skill_ports import SkillPolicyPort, SkillRevisionView, SkillStorePort
from superbrain.ports.clock import Clock
from superbrain.ports.kernel import KernelTx

_SECTION_RE = re.compile(r"^## (When to Use|Procedure|Pitfalls|Verification|Harness Notes)\n", re.MULTILINE)


def guess_mime(name: str) -> str:
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "text/plain"


def extract_sections(md_text: str) -> dict[str, str]:
    title_match = re.match(r"^# ([^\n]+)\n", md_text)
    title = title_match.group(1).strip() if title_match else ""
    parts = _SECTION_RE.split(md_text)
    sections: dict[str, str] = {"title": title}
    for idx in range(1, len(parts) - 1, 2):
        key = parts[idx].strip().lower().replace(" ", "_")
        sections[key] = parts[idx + 1].strip()
    return sections


def activate_skill_op(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    clock: Clock,
    ref: SkillRef,
    approval: ApprovalMessage,
    signer_id: str | None,
    channel: ApprovalChannel,
    new_sign_count: int | None = None,
) -> SkillRevisionView:
    """Consume HIGH ``SKILL_ACTIVATE`` approval, open grant, activate head, and close grant cleanly."""
    if (
        not isinstance(approval, ApprovalMessage)
        or approval.action is not ApprovalAction.SKILL_ACTIVATE
        or approval.risk_level is not RiskLevel.HIGH
        or channel not in SIGNER_CHANNELS
        or tuple(approval.resource_digests) != (ResourceDigest("skill_closure", ref.digest),)
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "invalid skill_activate approval")
    rev = skills.read_revision_by_ref(ref)
    if rev is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    expected_subj = f"skill_activate:{ref.skill_id}:{ref.revision_epoch}:{ref.revision}"
    if approval.subject_id != expected_subj:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval subject mismatch for skill_activate")
    receipt = policy.consume_approval(
        approval,
        signer_id=signer_id,
        channel=channel,
        new_sign_count=new_sign_count,
    )
    approval_id = str(getattr(receipt, "approval_id", approval.nonce))
    grant = policy.open_skill_activation_grant(
        approval_id=approval_id,
        ref=ref,
        family_id=rev.family_id,
        variant_key=rev.variant_key,
        scope=rev.scope.value,
        repo_key=rev.repo_key,
    )
    crashpoint("skill.activate.after_policy_before_head_commit")
    activated = skills.activate_pending_revision(
        ref=ref,
        approval_id=grant.approval_id,
        now=clock.now(),
    )
    crashpoint("skill.activate.after_head_commit_before_grant_end")
    policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="committed")
    return activated


def reconcile_pending_activations_op(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    clock: Clock,
) -> int:
    """Complete any interrupted ``skill_activate`` grants after crash between policy.db and brain.db."""
    reconciled = 0
    now = clock.now()
    for grant in policy.list_skill_activation_grants():
        if grant.state != "active":
            continue
        ref = SkillRef(
            skill_id=grant.skill_id,
            revision_epoch=grant.revision_epoch,
            revision=grant.revision,
            digest=grant.digest,
        )
        status = skills.get_status_by_ref(ref)
        if status is SkillStatus.PENDING_APPROVAL:
            skills.activate_pending_revision(
                ref=ref,
                approval_id=grant.approval_id,
                now=now,
            )
        policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="reconciled")
        reconciled += 1
    return reconciled


def prepare_skill_pin_op(
    *,
    skills: SkillStorePort,
    require_readable_fn: Callable[[SkillRef, str, str], SkillRevisionView],
    raw_pin: JsonValue,
    episode_id: str,
    owner_id: str,
    repo_id: str,
    principal: Principal,
    now: datetime,
) -> tuple[tuple[bytes, ...], Callable[[KernelTx, tuple[str, ...]], None]]:
    if not isinstance(raw_pin, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_pin")
    pin_cmd = parse_skill_pin_change(raw_pin)
    if pin_cmd.action == "pin":
        assert pin_cmd.target_ref is not None
        target = require_readable_fn(pin_cmd.target_ref, owner_id, repo_id)
        if target.family_id != pin_cmd.family_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "target_ref family_id mismatch")
        status = skills.get_status_by_ref(target.ref)
        if status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot pin non-active skill revision")

    def _apply(tx: KernelTx, evidence_ids: tuple[str, ...]) -> None:
        prev_pin = skills.get_pin(repo_id=repo_id, family_id=pin_cmd.family_id)
        pin_before = prev_pin.ref if prev_pin is not None else None
        if pin_cmd.action == "pin":
            assert pin_cmd.target_ref is not None
            target_rev = skills.read_revision_by_ref(pin_cmd.target_ref)
            assert target_rev is not None
            skills.tx_pin_family_for_repo(
                tx,
                repo_id=repo_id,
                family_id=pin_cmd.family_id,
                ref=target_rev.ref,
                owner_id=owner_id,
                scope=target_rev.scope,
                repo_key=target_rev.repo_key,
                variant_key=target_rev.variant_key,
                principal_id=principal.principal_id,
                now=now,
            )
            pin_after: SkillRef | None = target_rev.ref
        elif pin_cmd.action == "unpin":
            skills.tx_unpin_family_for_repo(
                tx,
                repo_id=repo_id,
                family_id=pin_cmd.family_id,
                principal_id=principal.principal_id,
                now=now,
            )
            pin_after = None
        else:
            skills.tx_acknowledge_pin_loss_for_repo(
                tx,
                repo_id=repo_id,
                family_id=pin_cmd.family_id,
                principal_id=principal.principal_id,
                now=now,
            )
            pin_after = None

        result = SkillPinChangedSubmissionResult(
            episode_id=episode_id,
            evidence_ids=evidence_ids,
            candidate_lesson_id=None,
            family_id=pin_cmd.family_id,
            pin_before=pin_before,
            pin_after=pin_after,
        )
        skills.tx_record_submission_outcome(
            tx,
            episode_id=episode_id,
            owner_id=owner_id,
            repo_id=repo_id,
            principal_id=principal.principal_id,
            payload_json=json.dumps(result.to_dict()),
            now=now,
        )

    return (), _apply
