"""Activation and crash-reconciliation helpers for ``application.skills.SkillService`` (SP3-3)."""

from __future__ import annotations

import base64
import json
import mimetypes
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RiskLevel,
)
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    FilterPolicy,
    Principal,
    ResourceDigest,
    SkillScope,
    SkillStatus,
    canonicalize_resource_digests,
    require_opaque_id,
)
from superbrain.domain.skills.eligibility import is_closure_quarantined
from superbrain.domain.skills.model import (
    SkillPinChangedSubmissionResult,
    SkillResourceInput,
    parse_skill_pin_change,
)
from superbrain.ports._skill_ports import SkillPolicyPort, SkillResourceMetaView, SkillRevisionView, SkillStorePort
from superbrain.ports.clock import Clock
from superbrain.ports.kernel import KernelTx


def guess_mime(name: str) -> str:
    guessed, _ = mimetypes.guess_type(name)
    return guessed or "text/plain"


def parse_skill_proposal_ref(proposal_id: str) -> tuple[str, int, int] | None:
    """Parse ``skill_activate.<skill_id>.<revision_epoch>.<revision>``, returning None if other proposal kind."""
    if not proposal_id.startswith("skill_activate."):
        return None
    parts = proposal_id.split(".")
    if len(parts) != 4:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    _, skill_id, raw_ep, raw_rev = parts
    try:
        require_opaque_id(skill_id, label="skill_id")
        ep = int(raw_ep)
        rev = int(raw_rev)
        if str(ep) != raw_ep or str(rev) != raw_rev or ep < 0 or rev < 1:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
    except (ValueError, BrainError) as err:
        raise BrainError(ErrorCode.NOT_FOUND, "not found") from err
    return skill_id, ep, rev


def apply_skill_privacy_op(
    privacy: PrivacyFilter,
    *,
    title: str,
    when_to_use: str,
    procedure: str,
    pitfalls: str,
    verification: str,
    harness_notes: str | None,
    tags: tuple[str, ...],
    capabilities: tuple[str, ...],
    resources: tuple[SkillResourceInput, ...],
    fpolicy: FilterPolicy,
) -> None:
    """Fail-closed privacy filter covering all metadata, text sections, resource names & UTF-8 bytes (C2)."""
    payload: dict[str, JsonValue] = {
        "title": title,
        "when_to_use": when_to_use,
        "procedure": procedure,
        "pitfalls": pitfalls,
        "verification": verification,
        "harness_notes": harness_notes,
        "tags": list(tags),
        "capabilities": list(capabilities),
        "resource_names": [r.name for r in resources],
    }
    safe = privacy.apply(payload, fpolicy)
    if safe.redacted_count > 0 or safe.stripped_keys_count > 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "privacy filter rejected secret material in skill")
    for res in resources:
        raw = res.decoded_bytes()
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as err:
            raise BrainError(
                ErrorCode.INVALID_INPUT, "privacy filter requires valid utf-8 resource content"
            ) from err
        res_safe = privacy.apply({"resource_name": res.name, "content": text}, fpolicy)
        if res_safe.redacted_count > 0 or res_safe.stripped_keys_count > 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "privacy filter rejected secret material in skill resource")


def _strip_single_fence_marker(line: str, active_fence: str | None) -> str | None:
    stripped = line.lstrip()
    for ch in ("`", "~"):
        if stripped.startswith(ch * 3):
            if active_fence is None:
                return ch
            if active_fence == ch:
                return None
    return active_fence


def extract_sections(md_text: str) -> dict[str, str]:
    """Parse canonical ``render_skill_md`` markdown preserving exact bodies, fences, and repeated subheadings."""
    lines = md_text[:-1].split("\n") if md_text.endswith("\n") else md_text.split("\n")
    title = ""
    start_idx = 0
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        start_idx = 1

    ordered = [
        ("when_to_use", "## When to Use"),
        ("procedure", "## Procedure"),
        ("pitfalls", "## Pitfalls"),
        ("verification", "## Verification"),
        ("harness_notes", "## Harness Notes"),
    ]
    found_headers: list[tuple[str, int]] = []
    next_pos = 0
    fence: str | None = None
    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        new_fence = _strip_single_fence_marker(line, fence)
        if new_fence != fence:
            fence = new_fence
            continue
        if fence is not None:
            continue
        if next_pos < len(ordered) and line == ordered[next_pos][1]:
            found_headers.append((ordered[next_pos][0], idx))
            next_pos += 1

    sections: dict[str, str] = {"title": title}
    for i, (key, hdr_idx) in enumerate(found_headers):
        body_start = hdr_idx + 1
        if i + 1 < len(found_headers):
            body_end = found_headers[i + 1][1]
            if body_end > body_start and lines[body_end - 1] == "":
                body_end -= 1
        else:
            body_end = len(lines)
        sections[key] = "\n".join(lines[body_start:body_end])
    return sections


def inherit_parent_resources(
    parent_resources: Sequence[SkillResourceMetaView],
    parent_res_map: Mapping[str, bytes],
) -> tuple[SkillResourceInput, ...]:
    """Reconstruct parent resources while preserving immutable ``executable`` flags (C3)."""
    out: list[SkillResourceInput] = []
    for meta in parent_resources:
        raw = parent_res_map[meta.relpath]
        encoding = "base64"
        content = ""
        if b"\x00" not in raw:
            try:
                content = raw.decode("utf-8", errors="strict")
                encoding = "utf-8"
            except UnicodeDecodeError:
                encoding = "base64"
        if encoding == "base64":
            content = base64.b64encode(raw).decode("ascii")
        out.append(
            SkillResourceInput(
                name=meta.relpath,
                encoding=encoding,
                content=content,
                executable=meta.executable,
            )
        )
    return tuple(out)


def _expected_activation_digests(rev: SkillRevisionView) -> tuple[ResourceDigest, ...]:
    items: list[ResourceDigest] = [
        ResourceDigest("skill_closure", rev.ref.digest),
        ResourceDigest("skill_scope", digest_bytes(f"{rev.scope.value}:{rev.repo_key}".encode())),
    ]
    if rev.base_ref is not None:
        items.append(ResourceDigest("skill_base_ref", digest_bytes(canonical_json(rev.base_ref.to_dict()))))
    ordered, _ = canonicalize_resource_digests(items)
    return ordered


def _validate_skill_activation_approval(
    rev: SkillRevisionView,
    approval: ApprovalMessage,
    *,
    expected_action: ApprovalAction,
    channel: ApprovalChannel,
) -> None:
    expected_digests = _expected_activation_digests(rev)
    expected_subj = f"skill_activate.{rev.ref.skill_id}.{rev.ref.revision_epoch}.{rev.ref.revision}"
    if (
        not isinstance(approval, ApprovalMessage)
        or approval.action is not expected_action
        or approval.risk_level is not RiskLevel.HIGH
        or channel not in SIGNER_CHANNELS
        or approval.owner_id != rev.owner_id
        or approval.subject_revision not in {1, rev.ref.revision}
        or tuple(approval.resource_digests) != expected_digests
        or tuple(approval.target_files) != ()
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "invalid skill_activate approval")
    if approval.subject_id != expected_subj:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval subject mismatch for skill_activate")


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
    """Verify closure & HIGH ``SKILL_ACTIVATE`` approval, atomically open grant, activate head & end grant."""
    live_epoch = skills.current_restore_epoch()
    if policy.is_skill_serving_blocked_by_dr_lock(live_epoch):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill activation blocked by DR lock")
    rev = skills.read_revision_by_ref(ref)
    if rev is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    if rev.status is not SkillStatus.PENDING_APPROVAL:
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"cannot activate skill from status {rev.status.value}")
    if policy.is_skill_revoked(
        skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
    ) or is_closure_quarantined(
        closure_digest=ref.digest,
        l1_ref=rev.l1_ref,
        resource_digests=(r.digest for r in rev.resources),
        is_quarantined=policy.is_quarantined,
    ):
        raise BrainError(ErrorCode.QUARANTINED, "skill revision is revoked or quarantined")
    _validate_skill_activation_approval(rev, approval, expected_action=ApprovalAction.SKILL_ACTIVATE, channel=channel)
    if not skills.verify_revision_closure_intact(ref, now=clock.now()):
        raise BrainError(ErrorCode.NOT_FOUND, "skill closure missing or corrupted")
    intent_id = new_id()
    grant = policy.consume_approval_and_open_skill_activation_grant(
        approval=approval,
        signer_id=signer_id,
        channel=channel,
        new_sign_count=new_sign_count,
        ref=ref,
        family_id=rev.family_id,
        variant_key=rev.variant_key,
        scope=rev.scope.value,
        repo_key=rev.repo_key,
        expected_restore_epoch=live_epoch,
        base_ref=rev.base_ref,
        intent_id=intent_id,
    )
    crashpoint("skill.activate.after_policy_before_head_commit")
    activated = skills.activate_pending_revision(
        ref=ref,
        approval_id=grant.approval_id,
        now=clock.now(),
        intent_id=grant.intent_id or intent_id,
        expected_base_ref=rev.base_ref,
    )
    crashpoint("skill.activate.after_head_commit_before_grant_end")
    policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="committed")
    return activated


def reject_skill_op(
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
    """Consume HIGH ``REJECT`` approval for a pending skill proposal without altering heads or pins."""
    rev = skills.read_revision_by_ref(ref)
    if rev is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    if rev.status is not SkillStatus.PENDING_APPROVAL:
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"cannot reject skill from status {rev.status.value}")
    _validate_skill_activation_approval(rev, approval, expected_action=ApprovalAction.REJECT, channel=channel)
    policy.consume_approval(
        approval,
        signer_id=signer_id,
        channel=channel,
        new_sign_count=new_sign_count,
    )
    return skills.reject_pending_revision(ref=ref, now=clock.now())


def reconcile_pending_activations_op(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    clock: Clock,
) -> int:
    """Complete or invalidate interrupted ``skill_activate`` grants after crash between policy.db and brain.db."""
    live_epoch = skills.current_restore_epoch()
    dr_blocked = policy.is_skill_serving_blocked_by_dr_lock(live_epoch)
    reconciled = 0
    now = clock.now()
    live_trust_gen = policy.trust_generation()
    snap = policy.snapshot()
    for grant in policy.list_skill_activation_grants():
        if grant.state != "active":
            continue
        ref = SkillRef(
            skill_id=grant.skill_id,
            revision_epoch=grant.revision_epoch,
            revision=grant.revision,
            digest=grant.digest,
        )
        rev = skills.read_revision_by_ref(ref)
        if (
            grant.expected_restore_epoch == live_epoch
            and grant.intent_id
            and skills.is_intent_applied(grant.intent_id)
            and rev is not None
            and rev.status is SkillStatus.ACTIVE
        ):
            policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="reconciled")
            reconciled += 1
            continue
        if dr_blocked:
            policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="dr_lock_active")
            reconciled += 1
            continue
        signer_ok = grant.signer_id is None or policy.is_signer_active(grant.signer_id)
        repo_ok = True
        if rev is not None and rev.scope is SkillScope.PROJECT:
            rpol = snap.repo_policies.get(rev.repo_key)
            repo_ok = rpol is not None and rpol.owner_id == rev.owner_id and bool(rpol.manual_submission_enabled)
        fenced_bad = (
            grant.trust_generation != live_trust_gen
            or grant.expected_restore_epoch != live_epoch
            or not signer_ok
            or not repo_ok
            or rev is None
            or policy.is_skill_revoked(
                skill_id=ref.skill_id, revision_epoch=ref.revision_epoch,
                revision=ref.revision, digest=ref.digest,
            )
            or is_closure_quarantined(
                closure_digest=ref.digest,
                l1_ref=rev.l1_ref,
                resource_digests=(r.digest for r in rev.resources),
                is_quarantined=policy.is_quarantined,
            )
        )
        if rev is None or fenced_bad:
            policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="invalidated_by_fence")
            reconciled += 1
            continue
        if not skills.verify_revision_closure_intact(ref, now=now):
            policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="closure_unavailable")
            reconciled += 1
            continue
        if rev.status in {SkillStatus.PENDING_APPROVAL, SkillStatus.ACTIVE}:
            try:
                skills.activate_pending_revision(
                    ref=ref,
                    approval_id=grant.approval_id,
                    now=now,
                    intent_id=grant.intent_id or None,
                    expected_base_ref=grant.base_ref,
                )
            except BrainError as err:
                if err.code is ErrorCode.REVISION_CONFLICT:
                    policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="base_head_conflict")
                    reconciled += 1
                    continue
                if err.code in {ErrorCode.NOT_FOUND, ErrorCode.INTEGRITY_FAILURE}:
                    policy.end_skill_activation_grant(grant_id=grant.grant_id, reason="closure_unavailable")
                    reconciled += 1
                    continue
                raise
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
    checkout_id: str | None = None,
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
        prev_pin = skills.tx_get_pin(tx, repo_id=repo_id, family_id=pin_cmd.family_id)
        pin_before = prev_pin.ref if prev_pin is not None else None
        if pin_cmd.action == "pin":
            assert pin_cmd.target_ref is not None
            target_rev = skills.tx_read_revision_by_ref(tx, pin_cmd.target_ref)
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
            checkout_id=checkout_id,
        )

    return (), _apply
