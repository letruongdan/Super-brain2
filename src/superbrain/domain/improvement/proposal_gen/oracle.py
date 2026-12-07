"""Executable 3-phase ChangeProposal oracle (generate / approve / apply) and eligibility matrix."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import datetime, timedelta

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    assurance_for,
    required_channels,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ProposalStatus
from superbrain.domain.improvement.proposal_gen._drift import (
    check_target_grant_capacity,
    detect_policy_and_target_drift,
    expected_phase2_receipt_id,
    expected_phase3_resource_digests,
    matches_approval_message,
    validate_apply_grant_binding,
    verify_apply_approval,
)
from superbrain.domain.improvement.proposal_gen._evidence import compute_terminal_eligibility
from superbrain.domain.improvement.proposal_gen._grant import RecoveryGrant
from superbrain.domain.improvement.proposal_gen.generator import evaluate_proposal_generation
from superbrain.domain.improvement.proposal_gen.models import (
    ComponentId,
    DeliveryChannel,
    EligibilityDecision,
    EligibilityRule,
    GeneratedProposalRecord,
    LifecyclePhase,
    OpenPolicyDecision,
    PhaseOutcome,
    ProposalRequest,
    SignalKind,
    WorldSnapshot,
)

OPEN_POLICY_DECISIONS: tuple[OpenPolicyDecision, ...] = (
    OpenPolicyDecision(
        "DEC-SP6-P01", "Minimum independent observations for auto-generated proposals", "SP6 (§19)",
        "2 independent (task_id, session_ref, proof_digest) proofs",
        "Prevents single-incident noise from generating proposals.",
        ("2 independent proofs", "2 for c1/c4, 3 for c2/c5/c7/c8", "Configurable per repo"),
    ),
    OpenPolicyDecision(
        "DEC-SP6-P02", "User-confirmed receipts for c1/c4 preference rules without tool_observed", "SP6 (§8.2, §19)",
        "Allowed only for ClaimType.PREFERENCE on c1/c4; never technical or c2/c5/c7/c8",
        "Lets explicit user style corrections generate low-risk c1/c4 proposals with ApprovalReceipt.",
        ("Allow user_confirmed for c1/c4 preference", "Require tool_observed for all proposals"),
    ),
    OpenPolicyDecision(
        "DEC-SP6-P03", "Repo policy flag drift invalidation scope on pending proposals", "SP6 (§14.2, §19)",
        "Any change to repo_flags or post_session_review invalidates pending proposals",
        "Re-validates against current capture/submission/egress policy before approval and apply.",
        ("Invalidate on any repo flag drift", "Invalidate only on lineage/signal-linked flags"),
    ),
    OpenPolicyDecision(
        "DEC-SP6-P04", "Pending auto-generated proposal TTL and deduplication key", "SP6 (§19)",
        "No auto-expiry during generation; deduplicate by (repo_id, component, target/slice)",
        "Avoids flooding the review queue with duplicate proposals for recurring signals.",
        ("Deduplicate per (repo_id, component, slice_id) with 14d TTL", "Keep latest draft only"),
    ),
    OpenPolicyDecision(
        "DEC-SP6-P05", "Layer-2 terminal eligibility when active harness set is empty or mixed", "SP6 (§11.3, §19)",
        "Require >=1 shell harness and ALL shell harnesses in Layer2State.VERIFIED",
        "Fails closed to SIGNER_CHANNELS whenever any shell harness is unknown/unsupported or absent.",
        ("All shell harnesses VERIFIED (>=1)", "All registered harnesses VERIFIED"),
    ),
    OpenPolicyDecision(
        "DEC-SP6-P06", "Auto-generation daily cap and review queue priority vs post-session review",
        "SP6 (§8.7, §8.10, §19)", "Prioritize reused-skill / high-evidence items ahead of cold drafts",
        "Aligns review queue capacity with §8.7 promotion queue and §8.10 daily quota.",
        ("Shared daily budget with post-session review", "Separate proposal generation quota"),
    ),
)


def _rule(
    row_id: str, component: ComponentId, name: str, channel: DeliveryChannel, signals: tuple[SignalKind, ...],
    *, proposal: bool, bypass: str | None = None, risk: RiskLevel | None = None,
    action: ApprovalAction | None = None, channels: str, layer2: str, q25: str, evidence: str,
    refs: tuple[str, ...], decisions: tuple[str, ...],
) -> EligibilityRule:
    return EligibilityRule(
        row_id=row_id, component=component, component_name=name, channel=channel, trigger_signals=signals,
        requires_change_proposal=proposal, bypass_reason=bypass, default_risk_level=risk,
        approval_action=action, allowed_channels_summary=channels, layer2_condition=layer2,
        q25_constraint=q25, required_evidence=evidence, spec_refs=refs, open_decision_ids=decisions,
    )


COMPONENT_ELIGIBILITY_MATRIX: tuple[EligibilityRule, ...] = (
    _rule(
        "c1-static-guidance-block", ComponentId.C1, "rule / system prompt", DeliveryChannel.STATIC,
        (SignalKind.REPEATED_USER_CORRECTIONS,), proposal=True, risk=RiskLevel.LOW, action=ApprovalAction.APPROVE,
        channels=(
            "SIGNER_CHANNELS (+ terminal iff Managed Markdown w/ slice & risk==low & "
            ">=1 shell harness AND all shell L2 == verified; RAW -> HIGH SIGNER_CHANNELS only)"
        ),
        layer2="terminal requires Managed Markdown (not RAW), >=1 shell harness, & all shell Layer2State.VERIFIED",
        q25="Managed Markdown (+slice) -> LOW; RAW -> HIGH; managed non-RAW missing slice rejected; no skill dirs",
        evidence=">=2 independent tool_observed (or user_confirmed for preference)",
        refs=("§11.1", "§11.2", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P02", "DEC-SP6-P05"),
    ),
    _rule(
        "c2-static-guardrail", ComponentId.C2, "guardrail", DeliveryChannel.STATIC,
        (SignalKind.GUARDRAIL_GAP_OBSERVED,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.APPROVE,
        channels="SIGNER_CHANNELS only; terminal forbidden",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Checkout harness config files only; never inside skill/internal dirs",
        evidence=">=2 independent verified tool_observed proofs (failing -> passing)",
        refs=("§11.1", "§11.3", "§20#19"), decisions=("DEC-SP6-P01", "DEC-SP6-P03"),
    ),
    _rule(
        "c3-dynamic-lesson", ComponentId.C3, "memory / standalone lesson", DeliveryChannel.DYNAMIC,
        (SignalKind.STANDALONE_LESSON_VERIFIED,), proposal=False,
        bypass="Dynamic MCP lesson lifecycle (candidate -> verified -> conflict_check -> active)",
        channels="N/A for file ChangeProposal (lesson_confirm is separate)",
        layer2="Not applicable for static file apply",
        q25="Never writes harness files; served dynamically via prepare_task / get_artifact",
        evidence="verified tool_observed proofs per policy (user_confirmed disallowed; lesson_confirm is separate)",
        refs=("§8.1-§8.5", "§11.1"), decisions=("DEC-SP6-P01",),
    ),
    _rule(
        "c4-dynamic-tool-guidance", ComponentId.C4, "tool guidance (dynamic MCP)", DeliveryChannel.DYNAMIC,
        (SignalKind.TOOL_GUIDANCE_UPDATE,), proposal=False,
        bypass="Dynamic MCP context delivery via prepare_task / get_artifact; no static config mutation",
        channels="Served dynamically from verified/active store state",
        layer2="Not applicable (no static config write)",
        q25="Never writes harness files",
        evidence=">=2 independent tool_observed proofs",
        refs=("§11.1",), decisions=("DEC-SP6-P01",),
    ),
    _rule(
        "c4-static-guidance-block", ComponentId.C4, "tool guidance (static managed block)", DeliveryChannel.STATIC,
        (SignalKind.TOOL_GUIDANCE_UPDATE, SignalKind.REPEATED_USER_CORRECTIONS),
        proposal=True, risk=RiskLevel.LOW, action=ApprovalAction.APPROVE,
        channels=(
            "SIGNER_CHANNELS (+ terminal iff Managed Markdown w/ slice & risk==low & "
            ">=1 shell harness AND all shell L2 == verified; RAW -> HIGH SIGNER_CHANNELS only)"
        ),
        layer2="terminal requires Managed Markdown (not RAW), >=1 shell harness, & all shell Layer2State.VERIFIED",
        q25="Managed Markdown (+slice) -> LOW; RAW -> HIGH; managed without slice rejected; no skill dirs",
        evidence=">=2 independent tool_observed (or user_confirmed for preference)",
        refs=("§11.1", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P02", "DEC-SP6-P05"),
    ),
    _rule(
        "c5-static-subagent", ComponentId.C5, "subagent", DeliveryChannel.STATIC,
        (SignalKind.SUBAGENT_WORKFLOW_PATTERN,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.APPROVE,
        channels="SIGNER_CHANNELS only; terminal forbidden",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Harness subagent config only; never inside skill/internal dirs",
        evidence=">=2 independent verified tool_observed proofs",
        refs=("§11.1", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P03"),
    ),
    _rule(
        "c6-dynamic-project-text-bypass", ComponentId.C6, "skill (project scope, text-only)", DeliveryChannel.DYNAMIC,
        (SignalKind.REPEATED_SUCCESSFUL_STRATEGY, SignalKind.SKILL_SERVED_REPEATED_FAILURES), proposal=False,
        bypass="Repo-isolated text-only project skill served as data via MCP; no static dir write, no script",
        channels="Immediate stored head in originating repo when manual_submission=true",
        layer2="Not required for text-only project skill write; Q25 static skill dirs banned",
        q25="ZERO filesystem targets; served via MCP Delivery only (Q25)",
        evidence="Privacy filter pass + repo scope binding",
        refs=("§8.6", "§8.7", "§8.9", "§8.11", "§11.1"), decisions=("DEC-SP6-P06",),
    ),
    _rule(
        "c6-dynamic-script-activate", ComponentId.C6, "skill (with script / executable / cmd ref)",
        DeliveryChannel.DYNAMIC,
        (SignalKind.REPEATED_SUCCESSFUL_STRATEGY, SignalKind.SKILL_SERVED_REPEATED_FAILURES),
        proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.SKILL_ACTIVATE,
        channels="SIGNER_CHANNELS only; terminal forbidden (ALWAYS_HIGH_ACTIONS + executable/cmd)",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Activates store revision head only; NEVER writes to harness skill dirs (Q25, §20#92)",
        evidence=">=2 independent verified tool_observed proofs + full 4-tuple skill ref & closure",
        refs=("§8.6", "§8.11", "§11.3", "§20#19", "§20#92"), decisions=("DEC-SP6-P01", "DEC-SP6-P03"),
    ),
    _rule(
        "c6-dynamic-promote-owner", ComponentId.C6, "skill (promote to owner)", DeliveryChannel.DYNAMIC,
        (SignalKind.SKILL_PROMOTE_TO_OWNER,), proposal=True, risk=RiskLevel.LOW, action=ApprovalAction.SKILL_PROMOTE,
        channels="SIGNER_CHANNELS (+ terminal iff text-only AND >=1 shell harness AND all shell L2 == verified)",
        layer2="terminal requires >=1 shell harness and all shell harnesses Layer2State.VERIFIED; "
               "HIGH if script attached",
        q25="Promotes store scope only (no harness dir files); mandatory project-content check",
        evidence=">=2 independent verified tool_observed proofs + project_content_clean=true",
        refs=("§8.7", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P05"),
    ),
    _rule(
        "c6-dynamic-publish-public", ComponentId.C6, "skill (publish to public bundle)", DeliveryChannel.DYNAMIC,
        (SignalKind.SKILL_PUBLISH_TO_PUBLIC,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.SKILL_PUBLISH,
        channels="SIGNER_CHANNELS only; terminal forbidden (ALWAYS_HIGH_ACTIONS)",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Q25 path check + binds skill.full_ref & sorted resource_digests incl. skill_scope; "
            "no direct public egress",
        evidence=">=2 verified proofs + project_content_clean=true -> skill_head_updated=True; "
                 "Stream C enforces O1/manifest/revocation",
        refs=("§8.7", "§11.3", "§14.2"), decisions=("DEC-SP6-P03",),
    ),
    _rule(
        "c7-static-script", ComponentId.C7, "script", DeliveryChannel.STATIC,
        (SignalKind.SCRIPT_AUTOMATION_CANDIDATE,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.APPROVE,
        channels="SIGNER_CHANNELS only; terminal forbidden",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Repo-relative script target outside skill/internal dirs; never inside .git/ or skill dirs",
        evidence=">=2 independent verified tool_observed proofs",
        refs=("§11.1", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P03"),
    ),
    _rule(
        "c8-static-plugin-hook-mcp", ComponentId.C8, "plugin / hook / MCP config", DeliveryChannel.STATIC,
        (SignalKind.HARNESS_CONFIG_OR_HOOK_UPDATE,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.APPROVE,
        channels="SIGNER_CHANNELS only; terminal forbidden",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Managed JSON/TOML slice outside skill/internal dirs",
        evidence=">=2 independent verified tool_observed proofs",
        refs=("§11.1", "§11.2", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P03"),
    ),
)


def _reject_phase(
    phase: LifecyclePhase, record: GeneratedProposalRecord, live: WorldSnapshot, *,
    code: ErrorCode, reason: str, requires_regeneration: bool, status_label: str,
    allowed: tuple[ApprovalChannel, ...], terminal_ok: bool,
) -> PhaseOutcome:
    return PhaseOutcome(
        phase=phase, accepted=False, proposal_status=status_label, risk_level=record.risk_level,
        risk_policy_version=live.policy.risk_policy_version, approval_action=record.approval_action,
        allowed_channels=allowed, assurance_level=None, terminal_eligible=terminal_ok, error_code=code,
        error_reason=reason, requires_regeneration=requires_regeneration, checkout_mutated=False,
        challenge_issued=False,
    )


def issue_recovery_grant(
    record: GeneratedProposalRecord, live: WorldSnapshot, *, journal_id: str,
    apply_approval: ApprovalMessage, channel: ApprovalChannel, signer_id: str | None,
    now: datetime, consumed_nonces: set[str], active: bool = True,
) -> RecoveryGrant:
    """Create a Phase-3 ``RecoveryGrant`` bound to a verified Phase-3 ``apply_approval`` and live snapshot."""
    if record.status is not ProposalStatus.APPROVED:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "recovery grant requires an approved proposal")
    if not record.approval_receipt_id or record.approval_receipt_id != expected_phase2_receipt_id(record):
        raise BrainError(ErrorCode.UNAUTHENTICATED, "approved proposal lacks verified approval_receipt_id")
    if len(live.policy.active_recovery_grants) >= 1024:
        raise BrainError(ErrorCode.INVALID_INPUT, "recovery_grant_limit_exceeded")
    if any(g.journal_id == journal_id for g in live.policy.active_recovery_grants):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "duplicate_recovery_grant_journal_id")
    drift_code, drift_reason, _ = detect_policy_and_target_drift(record, live)
    if drift_code is not None:
        raise BrainError(drift_code, drift_reason or "drift_detected")
    term_ok, _ = compute_terminal_eligibility(live.policy)
    allowed = tuple(
        sorted(required_channels(record.approval_action, record.risk_level, terminal_eligible=term_ok), key=str)
    )
    err = verify_apply_approval(
        record, live, apply_approval=apply_approval, channel=channel, signer_id=signer_id,
        now=now, consumed_nonces=consumed_nonces, allowed=allowed, consume_nonce=False,
    )
    if err is not None:
        raise BrainError(err[0], err[1])
    p3_digs = expected_phase3_resource_digests(record)
    if p3_digs is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_c6_phase3_scope")
    if record.change_proposal is not None and len(record.change_proposal.targets) > 1024:
        raise BrainError(ErrorCode.INVALID_INPUT, "target_limit_exceeded")
    rcpt_pay = f"{record.proposal_id}:{apply_approval.nonce}".encode()
    receipt_id = f"apply-rcpt-{hashlib.sha256(rcpt_pay).hexdigest()[:32]}"
    targets = record.change_proposal.to_target_files() if record.change_proposal is not None else ()
    grant = RecoveryGrant(
        journal_id=journal_id, proposal_id=record.proposal_id, subject_id=record.subject_id,
        action=apply_approval.action, trust_generation=live.policy.trust_generation,
        recovery_scope=apply_approval.recovery_scope, store_id=live.policy.store_id, owner_id=record.owner_id,
        subject_revision=record.subject_revision, resource_digests=p3_digs,
        target_files=targets, approval_receipt_id=receipt_id, active=active)
    consumed_nonces.add(apply_approval.nonce)
    return grant


def approve_proposal(
    record: GeneratedProposalRecord, live: WorldSnapshot, *, approval: ApprovalMessage,
    channel: ApprovalChannel, signer_id: str | None, now: datetime, consumed_nonces: set[str],
) -> tuple[GeneratedProposalRecord | None, PhaseOutcome]:
    """Phase 2 gate: verify binding, channel/Layer-2, nonce/TTL, policy drift, and target drift."""
    if type(channel) is not ApprovalChannel:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid channel")
    if not isinstance(approval, ApprovalMessage):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid approval")
    terminal_ok, _ = compute_terminal_eligibility(live.policy)
    allowed = tuple(
        sorted(required_channels(record.approval_action, record.risk_level, terminal_eligible=terminal_ok), key=str)
    )

    def fail(code: ErrorCode, reason: str, *, regen: bool = False, status: str = "pending") -> PhaseOutcome:
        return _reject_phase(
            LifecyclePhase.APPROVE, record, live, code=code, reason=reason, requires_regeneration=regen,
            status_label=status, allowed=allowed, terminal_ok=terminal_ok,
        )

    if record.status is not ProposalStatus.PENDING:
        return None, fail(ErrorCode.REVISION_CONFLICT, "proposal_not_pending", regen=True, status=record.status.value)
    drift_code, drift_reason, regen = detect_policy_and_target_drift(record, live)
    if drift_code is not None:
        return None, fail(drift_code, drift_reason or "drift_detected", regen=regen, status="invalidated")
    if not matches_approval_message(
        record, live, approval, expected_action=record.approval_action,
        expected_trust_generation=record.pinned_policy.trust_generation, require_challenge_match=True,
    ):
        return None, fail(ErrorCode.REVISION_CONFLICT, "approval_message_subject_mismatch")
    if now >= approval.expires_at:
        return None, fail(ErrorCode.UNAUTHENTICATED, "approval_expired")
    if approval.nonce in consumed_nonces:
        return None, fail(ErrorCode.UNAUTHENTICATED, "approval_nonce_replayed")
    if channel not in allowed:
        return None, fail(ErrorCode.UNAUTHENTICATED, "channel_forbidden_for_risk_or_layer2")
    if channel is not ApprovalChannel.TERMINAL and not signer_id:
        return None, fail(ErrorCode.UNAUTHENTICATED, "signer_id_required")
    consumed_nonces.add(approval.nonce)
    receipt_id = expected_phase2_receipt_id(record)
    approved = replace(
        record, status=ProposalStatus.APPROVED, challenge_preview=record.challenge_preview,
        allowed_channels=allowed, terminal_eligible=terminal_ok, approval_receipt_id=receipt_id,
    )
    return approved, PhaseOutcome(
        phase=LifecyclePhase.APPROVE, accepted=True, proposal_status=ProposalStatus.APPROVED.value,
        risk_level=record.risk_level, risk_policy_version=live.policy.risk_policy_version,
        approval_action=record.approval_action, allowed_channels=allowed, assurance_level=assurance_for(channel),
        terminal_eligible=terminal_ok, error_code=None, error_reason=None, requires_regeneration=False,
        checkout_mutated=False, challenge_issued=True,
    )


def apply_proposal(
    record: GeneratedProposalRecord, live: WorldSnapshot, *, grant_active: bool = True,
    grant_trust_generation: int | None = None, recovery_grant: RecoveryGrant | None = None,
    apply_approval: ApprovalMessage | None = None,
    apply_channel: ApprovalChannel | None = None, apply_signer_id: str | None = None,
    now: datetime | None = None, consumed_nonces: set[str] | None = None,
) -> tuple[GeneratedProposalRecord | None, PhaseOutcome]:
    """Phase 3 gate: re-verify policy, scoped grant, full approval binding, and target identity before apply."""
    terminal_ok, _ = compute_terminal_eligibility(live.policy)
    allowed = tuple(
        sorted(required_channels(record.approval_action, record.risk_level, terminal_eligible=terminal_ok), key=str)
    )

    def fail(code: ErrorCode, reason: str, *, regen: bool = False, status: str = "invalidated") -> PhaseOutcome:
        return _reject_phase(
            LifecyclePhase.APPLY, record, live, code=code, reason=reason, requires_regeneration=regen,
            status_label=status, allowed=allowed, terminal_ok=terminal_ok,
        )

    if record.status is not ProposalStatus.APPROVED:
        return None, fail(ErrorCode.REVISION_CONFLICT, "proposal_not_approved", regen=True, status=record.status.value)
    if not record.approval_receipt_id or record.approval_receipt_id != expected_phase2_receipt_id(record):
        return None, fail(ErrorCode.UNAUTHENTICATED, "invalid_phase2_approval_receipt", regen=True)
    if apply_approval is None and recovery_grant is None:
        return None, fail(ErrorCode.UNAUTHENTICATED, "apply_approval_or_grant_required", status="approved")
    if recovery_grant is not None:
        grant_err = validate_apply_grant_binding(
            record, live, recovery_grant=recovery_grant, grant_active=grant_active,
            grant_trust_generation=grant_trust_generation,
        )
        if grant_err is not None:
            return None, fail(grant_err[0], grant_err[1], regen=True)
    else:
        eff_gen = record.pinned_policy.trust_generation if grant_trust_generation is None else grant_trust_generation
        if not grant_active or eff_gen != live.policy.trust_generation:
            return None, fail(ErrorCode.UNAUTHENTICATED, "recovery_grant_inactive_or_stale", regen=True)
    drift_code, drift_reason, regen = detect_policy_and_target_drift(record, live)
    if drift_code is not None:
        return None, fail(drift_code, drift_reason or "drift_detected", regen=regen)
    if apply_approval is not None:
        if now is None or consumed_nonces is None or apply_channel is None:
            return None, fail(ErrorCode.UNAUTHENTICATED, "apply_approval_metadata_required", status="approved")
        err = verify_apply_approval(
            record, live, apply_approval=apply_approval, channel=apply_channel, signer_id=apply_signer_id,
            now=now, consumed_nonces=consumed_nonces, allowed=allowed,
        )
        if err is not None:
            return None, fail(err[0], err[1], status="approved")

    is_static = record.change_proposal is not None
    cp = record.change_proposal
    applied_paths = tuple(t.normalized_rel_path for t in cp.targets) if cp is not None else ()
    applied_record = replace(
        record, status=ProposalStatus.APPLIED, allowed_channels=allowed, terminal_eligible=terminal_ok
    )
    return applied_record, PhaseOutcome(
        phase=LifecyclePhase.APPLY, accepted=True, proposal_status=ProposalStatus.APPLIED.value,
        risk_level=record.risk_level, risk_policy_version=live.policy.risk_policy_version,
        approval_action=record.approval_action, allowed_channels=allowed, assurance_level=None,
        terminal_eligible=terminal_ok, error_code=None, error_reason=None, requires_regeneration=False,
        checkout_mutated=is_static, applied_targets=applied_paths, skill_head_updated=not is_static,
    )


def evaluate_end_to_end_oracle(
    request: ProposalRequest, generate_world: WorldSnapshot, *, end_phase: LifecyclePhase = LifecyclePhase.GENERATE,
    approve_world: WorldSnapshot | None = None, apply_world: WorldSnapshot | None = None,
    approval_channel: ApprovalChannel = ApprovalChannel.SSH_KEY, signer_id: str | None = "signer-1",
    now: datetime | None = None, approve_at: datetime | None = None,
    grant_active: bool = True, grant_trust_generation: int | None = None,
    recovery_grant: RecoveryGrant | None = None,
) -> tuple[EligibilityDecision, tuple[PhaseOutcome, ...]]:
    """Run generate -> optional approve -> optional apply, preserving strict phase separation."""
    decision, record, gen_phase = evaluate_proposal_generation(request, generate_world, now=now)
    stages: list[PhaseOutcome] = [gen_phase]
    if end_phase is LifecyclePhase.GENERATE or record is None or not gen_phase.accepted:
        return decision, tuple(stages)

    app_world = approve_world or generate_world
    app_time = approve_at or now or (record.challenge_preview.expires_at - timedelta(seconds=1))
    consumed: set[str] = set()
    approved_rec, app_phase = approve_proposal(
        record, app_world, approval=record.challenge_preview, channel=approval_channel,
        signer_id=signer_id, now=app_time, consumed_nonces=consumed,
    )
    stages.append(app_phase)
    if end_phase is LifecyclePhase.APPROVE or approved_rec is None or not app_phase.accepted:
        return decision, tuple(stages)

    fin_world = apply_world or app_world
    if recovery_grant is not None:
        _, fin_phase = apply_proposal(approved_rec, fin_world, grant_active=grant_active,
                                      grant_trust_generation=grant_trust_generation, recovery_grant=recovery_grant)
    elif grant_active and grant_trust_generation is None:
        apply_msg = build_apply_challenge(
            approved_rec, nonce=f"apply-{approved_rec.challenge_preview.nonce}", now=app_time)
        _, fin_phase = apply_proposal(
            approved_rec, fin_world, grant_active=grant_active, apply_approval=apply_msg,
            apply_channel=approval_channel, apply_signer_id=signer_id, now=app_time, consumed_nonces=consumed)
    else:
        apply_msg = build_apply_challenge(
            approved_rec, nonce=f"apply-{approved_rec.challenge_preview.nonce}", now=app_time)
        jid = f"journal-{approved_rec.proposal_id}"
        try:
            check_target_grant_capacity(fin_world, jid)
            grant = issue_recovery_grant(
                approved_rec, fin_world, journal_id=jid, apply_approval=apply_msg, channel=approval_channel,
                signer_id=signer_id, now=app_time, consumed_nonces=consumed, active=grant_active)
        except BrainError as exc:
            term_ok, _ = compute_terminal_eligibility(fin_world.policy)
            allowed = tuple(sorted(required_channels(
                approved_rec.approval_action, approved_rec.risk_level, terminal_eligible=term_ok), key=str))
            stages.append(_reject_phase(
                LifecyclePhase.APPLY, approved_rec, fin_world, code=exc.code, reason=exc.message,
                requires_regeneration=True, status_label="invalidated", allowed=allowed, terminal_ok=term_ok))
            return decision, tuple(stages)
        if grant_trust_generation is not None and grant_trust_generation != grant.trust_generation:
            grant = replace(grant, trust_generation=grant_trust_generation)
        fin_world = replace(fin_world, policy=replace(
            fin_world.policy, active_recovery_grants=(*fin_world.policy.active_recovery_grants, grant)))
        _, fin_phase = apply_proposal(approved_rec, fin_world, grant_active=grant_active,
                                      grant_trust_generation=grant_trust_generation, recovery_grant=grant)
    stages.append(fin_phase)
    return decision, tuple(stages)


def build_apply_challenge(
    record: GeneratedProposalRecord, *, nonce: str, now: datetime,
    recovery_scope: RecoveryScope = RecoveryScope.CONTINUE_OR_ROLLBACK,
) -> ApprovalMessage:
    """Build a domain-separated Phase-3 ApprovalMessage for static APPLY or C6 dynamic execution."""
    if len(record.resource_digests) > 1024 or (
        record.change_proposal is not None and len(record.change_proposal.targets) > 1024
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "resource_or_target_limit_exceeded")
    if record.change_proposal is not None:
        return ApprovalMessage(
            record.pinned_policy.store_id, record.owner_id, record.pinned_policy.trust_generation, ApprovalAction.APPLY,
            record.proposal_id, record.subject_revision, record.resource_digests,
            record.change_proposal.to_target_files(), record.risk_level, record.risk_policy_version,
            recovery_scope, nonce, now + timedelta(minutes=10))
    if record.status is not ProposalStatus.APPROVED:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "proposal_not_approved")
    if not record.approval_receipt_id or record.approval_receipt_id != expected_phase2_receipt_id(record):
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_phase2_approval_receipt")
    if (p3_digests := expected_phase3_resource_digests(record)) is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_c6_phase3_scope")
    return ApprovalMessage(
        record.pinned_policy.store_id, record.owner_id, record.pinned_policy.trust_generation, record.approval_action,
        record.subject_id, record.subject_revision, p3_digests, (),
        record.risk_level, record.risk_policy_version, RecoveryScope.NONE, nonce, now + timedelta(minutes=10))
