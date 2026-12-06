"""Executable 3-phase ChangeProposal oracle (generate / approve / apply) and eligibility matrix."""

from __future__ import annotations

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
from superbrain.core.proposals import ProposalStatus, assert_not_skill_or_internal_target
from superbrain.domain.improvement.proposal_gen._evidence import compute_terminal_eligibility
from superbrain.domain.improvement.proposal_gen.generator import evaluate_proposal_generation
from superbrain.domain.improvement.proposal_gen.models import (
    SUPPORTED_RISK_POLICY_VERSIONS,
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
    row_id: str,
    component: ComponentId,
    name: str,
    channel: DeliveryChannel,
    signals: tuple[SignalKind, ...],
    *,
    proposal: bool,
    bypass: str | None = None,
    risk: RiskLevel | None = None,
    action: ApprovalAction | None = None,
    channels: str,
    layer2: str,
    q25: str,
    evidence: str,
    refs: tuple[str, ...],
    decisions: tuple[str, ...],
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
        channels="SIGNER_CHANNELS (+ terminal iff all shell L2 == verified)",
        layer2="terminal requires >=1 shell harness and all shell harnesses Layer2State.VERIFIED",
        q25="Managed Markdown block only (CLAUDE.md/AGENTS.md); never inside skill/internal dirs",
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
        channels="SIGNER_CHANNELS (+ terminal iff all shell L2 == verified and no script/cmd/outside)",
        layer2="terminal requires >=1 shell harness and all shell harnesses Layer2State.VERIFIED",
        q25="Managed Markdown block only; upgrades to HIGH if command_ref/exec/outside_block",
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
        channels="SIGNER_CHANNELS (+ terminal iff text-only AND all shell L2 == verified)",
        layer2="terminal requires all shell harnesses Layer2State.VERIFIED; HIGH if script attached",
        q25="Promotes store scope only (no harness dir files); mandatory project-content check",
        evidence=">=2 independent verified tool_observed proofs + project_content_clean=true",
        refs=("§8.7", "§11.3"), decisions=("DEC-SP6-P01", "DEC-SP6-P05"),
    ),
    _rule(
        "c6-dynamic-publish-public", ComponentId.C6, "skill (publish to public bundle)", DeliveryChannel.DYNAMIC,
        (SignalKind.SKILL_PUBLISH_TO_PUBLIC,), proposal=True, risk=RiskLevel.HIGH, action=ApprovalAction.SKILL_PUBLISH,
        channels="SIGNER_CHANNELS only; terminal forbidden (ALWAYS_HIGH_ACTIONS)",
        layer2="terminal forbidden regardless of Layer2State",
        q25="Exports filtered public manifest only; excludes internal refs and harness skill dirs",
        evidence=">=2 independent verified proofs + license/distribution-rights + revocation check",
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


def _detect_policy_and_target_drift(
    record: GeneratedProposalRecord, live: WorldSnapshot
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
                    spec.target_root, spec.rel_path, data_root=live.data_root, home_dir=live.home_dir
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


def _matches_approval_message(
    record: GeneratedProposalRecord,
    live: WorldSnapshot,
    approval: ApprovalMessage,
    *,
    expected_action: ApprovalAction,
    expected_trust_generation: int,
) -> bool:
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


def approve_proposal(
    record: GeneratedProposalRecord, live: WorldSnapshot, *, approval: ApprovalMessage,
    channel: ApprovalChannel, signer_id: str | None, now: datetime, consumed_nonces: set[str],
) -> tuple[GeneratedProposalRecord | None, PhaseOutcome]:
    """Phase 2 gate: verify binding, channel/Layer-2, nonce/TTL, policy drift, and target drift."""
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
    drift_code, drift_reason, regen = _detect_policy_and_target_drift(record, live)
    if drift_code is not None:
        return None, fail(drift_code, drift_reason or "drift_detected", regen=regen, status="invalidated")
    if not _matches_approval_message(
        record, live, approval, expected_action=record.approval_action,
        expected_trust_generation=record.pinned_policy.trust_generation,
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
    approved = replace(
        record, status=ProposalStatus.APPROVED, challenge_preview=approval,
        allowed_channels=allowed, terminal_eligible=terminal_ok,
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
    grant_trust_generation: int | None = None, apply_approval: ApprovalMessage | None = None,
    apply_channel: ApprovalChannel | None = None, apply_signer_id: str | None = None,
    now: datetime | None = None, consumed_nonces: set[str] | None = None,
) -> tuple[GeneratedProposalRecord | None, PhaseOutcome]:
    """Phase 3 gate: re-verify policy, active grant, full approval binding, and target identity before apply."""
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
    effective_grant_gen = (
        record.pinned_policy.trust_generation if grant_trust_generation is None else grant_trust_generation
    )
    if not grant_active or effective_grant_gen != live.policy.trust_generation:
        return None, fail(ErrorCode.UNAUTHENTICATED, "recovery_grant_inactive_or_stale", regen=True)
    if record.change_proposal is not None and apply_approval is None and grant_trust_generation is None:
        return None, fail(ErrorCode.UNAUTHENTICATED, "apply_approval_or_grant_required", status="approved")
    drift_code, drift_reason, regen = _detect_policy_and_target_drift(record, live)
    if drift_code is not None:
        return None, fail(drift_code, drift_reason or "drift_detected", regen=regen)
    if apply_approval is not None:
        if now is None or consumed_nonces is None or apply_channel is None:
            return None, fail(ErrorCode.UNAUTHENTICATED, "apply_approval_metadata_required", status="approved")
        if apply_channel not in allowed:
            return None, fail(ErrorCode.UNAUTHENTICATED, "channel_forbidden_for_risk_or_layer2", status="approved")
        if apply_channel is not ApprovalChannel.TERMINAL and not apply_signer_id:
            return None, fail(ErrorCode.UNAUTHENTICATED, "signer_id_required", status="approved")
        if record.change_proposal is not None:
            expected_action = ApprovalAction.APPLY
            valid_scopes: tuple[RecoveryScope, ...] = (RecoveryScope.CONTINUE, RecoveryScope.CONTINUE_OR_ROLLBACK)
        else:
            expected_action = record.approval_action
            valid_scopes = (RecoveryScope.NONE,)
        if apply_approval.recovery_scope not in valid_scopes or not _matches_approval_message(
            record, live, apply_approval, expected_action=expected_action,
            expected_trust_generation=live.policy.trust_generation,
        ):
            return None, fail(ErrorCode.REVISION_CONFLICT, "apply_approval_mismatch", status="approved")
        if now >= apply_approval.expires_at:
            return None, fail(ErrorCode.UNAUTHENTICATED, "approval_expired", status="approved")
        if apply_approval.nonce in consumed_nonces:
            return None, fail(ErrorCode.UNAUTHENTICATED, "approval_nonce_replayed", status="approved")
        consumed_nonces.add(apply_approval.nonce)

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
    if approved_rec.change_proposal is not None and grant_active and grant_trust_generation is None:
        apply_msg = build_apply_challenge(
            approved_rec, nonce=f"apply-{approved_rec.challenge_preview.nonce}", now=app_time
        )
        _, fin_phase = apply_proposal(
            approved_rec, fin_world, grant_active=grant_active, apply_approval=apply_msg,
            apply_channel=approval_channel, apply_signer_id=signer_id, now=app_time, consumed_nonces=consumed,
        )
    else:
        _, fin_phase = apply_proposal(
            approved_rec, fin_world, grant_active=grant_active, grant_trust_generation=grant_trust_generation
        )
    stages.append(fin_phase)
    return decision, tuple(stages)


def build_apply_challenge(
    record: GeneratedProposalRecord, *, nonce: str, now: datetime,
    recovery_scope: RecoveryScope = RecoveryScope.CONTINUE_OR_ROLLBACK,
) -> ApprovalMessage:
    """Build the separate phase-3 APPLY ApprovalMessage for a static proposal."""
    if record.change_proposal is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "dynamic skill proposal activates via skill_activate directly")
    return ApprovalMessage(
        store_id=record.pinned_policy.store_id, owner_id=record.owner_id,
        trust_generation=record.pinned_policy.trust_generation, action=ApprovalAction.APPLY,
        subject_id=record.proposal_id, subject_revision=record.subject_revision,
        resource_digests=record.resource_digests, target_files=record.change_proposal.to_target_files(),
        risk_level=record.risk_level, risk_policy_version=record.risk_policy_version,
        recovery_scope=recovery_scope, nonce=nonce, expires_at=now + timedelta(minutes=10),
    )
