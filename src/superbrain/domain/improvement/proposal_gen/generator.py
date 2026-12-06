"""Signal-to-component eligibility matrix and pure ChangeProposal generator (spec §§8.6-8.11, 11, 14.2)."""

from __future__ import annotations

from datetime import UTC, datetime

from superbrain.core._kernel_approval import (
    APPROVAL_TTL,
    ApprovalAction,
    ApprovalMessage,
    Layer2State,
    RecoveryScope,
    RiskLevel,
    RiskResource,
    TargetFile,
    classify_proposal_risk,
    effective_risk,
    required_channels,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import (
    ChangeProposal,
    ManagedFormat,
    ProposalStatus,
    ProposalTarget,
    assert_not_skill_or_internal_target,
)
from superbrain.domain.improvement.proposal_gen.models import (
    SUPPORTED_RISK_POLICY_VERSIONS,
    ClaimType,
    ComponentId,
    DeliveryChannel,
    EligibilityDecision,
    EligibilityOutcome,
    EvidenceChannel,
    EvidenceItem,
    EvidenceSource,
    EvidenceStatus,
    GeneratedProposalRecord,
    LifecyclePhase,
    PhaseOutcome,
    PolicySnapshot,
    ProposalRequest,
    ProposalScope,
    SignalKind,
    SkillRevisionSpec,
    TargetSnapshotEntry,
    TargetSpec,
    WorldSnapshot,
)

_MAX_RESOURCES = 1024
_MAX_TARGETS = 1024
_FAILURE_FIX_SIGNALS: frozenset[SignalKind] = frozenset(
    {
        SignalKind.GUARDRAIL_GAP_OBSERVED,
        SignalKind.SKILL_SERVED_REPEATED_FAILURES,
        SignalKind.SCRIPT_AUTOMATION_CANDIDATE,
    }
)


def compute_terminal_eligibility(policy: PolicySnapshot) -> tuple[bool, str | None]:
    """Return (terminal_eligible, reason) per §11.3 and SP2 Layer-2 contract (fail closed)."""
    shell_harnesses = [h for h in policy.connected_harnesses if h.has_shell]
    if not shell_harnesses:
        return False, "no_connected_shell_harnesses"
    for harness in shell_harnesses:
        if harness.layer2_state is not Layer2State.VERIFIED:
            return False, f"layer2_{harness.layer2_state.value}:{harness.harness_id}"
    return True, None


def verify_evidence_for_request(
    request: ProposalRequest, policy: PolicySnapshot
) -> tuple[tuple[tuple[str, str, str], ...], ErrorCode | None, str | None]:
    """Validate and deduplicate independent evidence per §8.2 and §11.1."""
    if not request.evidence:
        return (), ErrorCode.INVALID_INPUT, "missing_evidence"
    qualifying: dict[tuple[str, str, str], EvidenceItem] = {}
    flags = {"agent": False, "unverified": False, "user_tech": False}
    for item in request.evidence:
        if item.owner_id != request.owner_id or item.owner_id != policy.owner_id:
            return (), ErrorCode.IDENTITY_MISMATCH, "evidence_owner_mismatch"
        if item.repo_id != request.repo_id or item.repo_id != policy.repo_id:
            return (), ErrorCode.IDENTITY_MISMATCH, "evidence_repo_mismatch"
        if item.status is EvidenceStatus.QUARANTINED:
            return (), ErrorCode.QUARANTINED, "evidence_quarantined"
        if item.status is not EvidenceStatus.ACTIVE:
            return (), ErrorCode.INVALID_INPUT, f"evidence_{item.status.value}"
        source = item.server_assigned_source
        if source is EvidenceSource.AGENT_REPORTED:
            flags["agent"] = True
            continue
        if source is EvidenceSource.TOOL_OBSERVED:
            if item.source_verification != "verified_host" or not item.native_host_receipt_id:
                flags["unverified"] = True
                continue
            needs_red_green = request.signal in _FAILURE_FIX_SIGNALS and item.claim_type is ClaimType.TECHNICAL
            if needs_red_green and not (
                item.check_failed_before_fix and item.check_passed_after_fix and item.command_matched
            ):
                continue
            if not needs_red_green and item.claim_type is ClaimType.TECHNICAL and not (
                item.check_passed_after_fix and item.command_matched
            ):
                continue
            qualifying.setdefault(item.independence_key, item)
            continue
        if item.source_verification != "receipt_verified" or not item.approval_receipt_id:
            flags["unverified"] = True
            continue
        if (
            item.claim_type is ClaimType.PREFERENCE
            and policy.allow_user_confirmed_for_guidance
            and request.component in (ComponentId.C1, ComponentId.C4)
        ):
            qualifying.setdefault(item.independence_key, item)
        else:
            flags["user_tech"] = True
    keys = tuple(sorted(qualifying))
    if not keys:
        if flags["user_tech"]:
            return (), ErrorCode.INVALID_INPUT, "user_confirmed_insufficient_for_technical_or_high_risk"
        if flags["unverified"]:
            return (), ErrorCode.UNAUTHENTICATED, "unverified_capture_evidence"
        if flags["agent"]:
            return (), ErrorCode.INVALID_INPUT, "self_report_only_evidence_rejected"
        return (), ErrorCode.INVALID_INPUT, "insufficient_qualifying_evidence"
    if len(keys) < policy.min_independent_observations:
        return (), ErrorCode.INVALID_INPUT, "insufficient_independent_observations"
    return keys, None, None


def _outcome_pair(
    component: ComponentId, channel: DeliveryChannel, outcome: EligibilityOutcome, accepted: bool,
    status_label: str, policy: PolicySnapshot, spec_refs: tuple[str, ...],
    *, code: ErrorCode | None = None, reason: str | None = None, bypass_reason: str | None = None,
) -> tuple[EligibilityDecision, None, PhaseOutcome]:
    terminal_ok, terminal_reason = compute_terminal_eligibility(policy)
    decision = EligibilityDecision(
        component=component, channel=channel, outcome=outcome, requires_change_proposal=False,
        bypass_reason=bypass_reason, rejection_code=code, rejection_reason=reason, approval_action=None,
        server_risk_level=None, risk_policy_version=policy.risk_policy_version, allowed_channels=(),
        terminal_eligible=terminal_ok, terminal_ineligibility_reason=terminal_reason, spec_refs=spec_refs,
    )
    phase = PhaseOutcome(
        phase=LifecyclePhase.GENERATE, accepted=accepted, proposal_status=status_label, risk_level=None,
        risk_policy_version=policy.risk_policy_version, approval_action=None, allowed_channels=(),
        assurance_level=None, terminal_eligible=terminal_ok, error_code=code, error_reason=reason,
        requires_regeneration=False, checkout_mutated=False, bypassed=bypass_reason is not None,
        bypass_reason=bypass_reason,
    )
    return decision, None, phase


def _reject(
    component: ComponentId, channel: DeliveryChannel, outcome: EligibilityOutcome,
    code: ErrorCode, reason: str, policy: PolicySnapshot, spec_refs: tuple[str, ...],
) -> tuple[EligibilityDecision, None, PhaseOutcome]:
    return _outcome_pair(
        component, channel, outcome, False, "rejected", policy, spec_refs, code=code, reason=reason
    )


def _check_q25_targets(
    request: ProposalRequest, world: WorldSnapshot
) -> tuple[list[str], ErrorCode | None, str | None]:
    if len(request.targets) > _MAX_TARGETS:
        return [], ErrorCode.INVALID_INPUT, "target_limit_exceeded"
    normalized: list[str] = []
    seen: set[tuple[str, str]] = set()
    for t in request.targets:
        try:
            norm = assert_not_skill_or_internal_target(
                t.target_root, t.rel_path, data_root=world.data_root, home_dir=world.home_dir
            )
        except BrainError as err:
            return [], err.code, "q25_forbidden_target_path"
        key = (t.target_root, norm)
        if key in seen:
            return [], ErrorCode.INVALID_INPUT, "duplicate_target_path"
        seen.add(key)
        normalized.append(norm)
    if request.component is ComponentId.C6 and request.targets:
        return [], ErrorCode.UNSAFE_PATH, "q25_c6_forbids_filesystem_targets"
    return normalized, None, None


def _check_targets_at_generation(
    targets: tuple[TargetSpec, ...], norm_paths: list[str], world: WorldSnapshot
) -> tuple[ErrorCode | None, str | None]:
    snap_map: dict[tuple[str, str], TargetSnapshotEntry] = {
        (e.target_root, e.normalized_rel_path): e for e in world.targets
    }
    for t, norm in zip(targets, norm_paths, strict=True):
        if t.managed_format is not ManagedFormat.RAW and t.managed_slice_digest is None:
            return ErrorCode.INVALID_INPUT, "managed_slice_digest_required"
        snap = snap_map.get((t.target_root, norm))
        if snap is None:
            return ErrorCode.NOT_FOUND, "target_snapshot_missing"
        if snap.parent_is_link or snap.target_is_link or snap.parent_physical_id != t.parent_physical_id:
            return ErrorCode.UNSAFE_PATH, "target_parent_or_link_unsafe"
        if snap.present != t.base_present:
            return ErrorCode.REVISION_CONFLICT, "target_existence_mismatch"
        if t.base_present and (snap.file_physical_id != t.base_physical_id or snap.file_digest != t.base_digest):
            return ErrorCode.REVISION_CONFLICT, "target_digest_or_identity_mismatch"
        if t.managed_slice_digest is not None and snap.managed_slice_digest != t.managed_slice_digest:
            return ErrorCode.REVISION_CONFLICT, "managed_slice_digest_mismatch"
    return None, None


def _build_generated_record(
    *,
    request: ProposalRequest, world: WorldSnapshot, channel: DeliveryChannel, action: ApprovalAction,
    server_risk: RiskLevel, evidence_keys: tuple[tuple[str, str, str], ...], prop_id: str,
    subject_id: str, subject_revision: int, digests: tuple[ResourceDigest, ...],
    target_files: tuple[TargetFile, ...], change_prop: ChangeProposal | None,
    pinned_targets: tuple[TargetSpec, ...], pinned_skill: SkillRevisionSpec | None,
    msg_nonce: str, expiry: datetime, spec_refs: tuple[str, ...],
) -> tuple[EligibilityDecision, GeneratedProposalRecord, PhaseOutcome]:
    policy = world.policy
    terminal_ok, terminal_reason = compute_terminal_eligibility(policy)
    allowed = tuple(sorted(required_channels(action, server_risk, terminal_eligible=terminal_ok), key=str))
    msg = ApprovalMessage(
        store_id=policy.store_id, owner_id=request.owner_id, trust_generation=policy.trust_generation,
        action=action, subject_id=subject_id, subject_revision=subject_revision, resource_digests=digests,
        target_files=target_files, risk_level=server_risk, risk_policy_version=policy.risk_policy_version,
        recovery_scope=RecoveryScope.NONE, nonce=msg_nonce, expires_at=expiry,
    )
    record = GeneratedProposalRecord(
        proposal_id=prop_id, owner_id=request.owner_id, repo_id=request.repo_id, component=request.component,
        channel=channel, approval_action=action, risk_level=server_risk,
        risk_policy_version=policy.risk_policy_version, status=ProposalStatus.PENDING, subject_id=subject_id,
        subject_revision=subject_revision, change_proposal=change_prop,
        skill_ref=pinned_skill.full_ref if pinned_skill is not None else None, resource_digests=digests,
        pinned_policy=policy, pinned_targets=pinned_targets, pinned_skill=pinned_skill,
        challenge_preview=msg, allowed_channels=allowed, terminal_eligible=terminal_ok,
        independent_evidence_keys=evidence_keys, created_at=request.created_at,
    )
    decision = EligibilityDecision(
        component=request.component, channel=channel, outcome=EligibilityOutcome.GENERATE_PROPOSAL,
        requires_change_proposal=True, bypass_reason=None, rejection_code=None, rejection_reason=None,
        approval_action=action, server_risk_level=server_risk, risk_policy_version=policy.risk_policy_version,
        allowed_channels=allowed, terminal_eligible=terminal_ok, terminal_ineligibility_reason=terminal_reason,
        spec_refs=spec_refs,
    )
    phase = PhaseOutcome(
        phase=LifecyclePhase.GENERATE, accepted=True, proposal_status=ProposalStatus.PENDING.value,
        risk_level=server_risk, risk_policy_version=policy.risk_policy_version, approval_action=action,
        allowed_channels=allowed, assurance_level=None, terminal_eligible=terminal_ok, error_code=None,
        error_reason=None, requires_regeneration=False, checkout_mutated=False, challenge_issued=False,
    )
    return decision, record, phase


def _resolve_channel(request: ProposalRequest) -> DeliveryChannel:
    if request.delivery_channel_override is not None:
        return request.delivery_channel_override
    if request.component in (ComponentId.C3, ComponentId.C6):
        return DeliveryChannel.DYNAMIC
    if request.component is ComponentId.C4 and not request.targets:
        return DeliveryChannel.DYNAMIC
    return DeliveryChannel.STATIC


def _generate_c6_skill(
    request: ProposalRequest, world: WorldSnapshot, evidence_keys: tuple[tuple[str, str, str], ...],
    prop_id: str, msg_nonce: str, expiry: datetime,
) -> tuple[EligibilityDecision, GeneratedProposalRecord | None, PhaseOutcome]:
    policy = world.policy
    assert request.skill is not None
    skill = request.skill
    if request.signal is SignalKind.SKILL_PUBLISH_TO_PUBLIC or request.scope is ProposalScope.PUBLIC:
        action = ApprovalAction.SKILL_PUBLISH
    elif skill.requires_activation_proposal:
        action = ApprovalAction.SKILL_ACTIVATE
    elif request.signal is SignalKind.SKILL_PROMOTE_TO_OWNER or request.scope is ProposalScope.OWNER:
        if not skill.project_content_clean:
            return _reject(
                ComponentId.C6, DeliveryChannel.DYNAMIC, EligibilityOutcome.REJECT_INVALID_REQUEST,
                ErrorCode.INVALID_INPUT, "project_specific_content_check_failed", policy, ("§8.7", "§20#85"),
            )
        action = ApprovalAction.SKILL_PROMOTE
    else:
        action = ApprovalAction.SKILL_ACTIVATE
    c6_res = (
        RiskResource(
            "c6", executable=skill.has_script or skill.has_executable,
            command_reference=skill.has_indirect_command_ref,
        ),
    )
    server_risk = effective_risk(action, classify_proposal_risk(c6_res, client_hint=request.client_risk_hint))
    digests = skill.resource_digests or (ResourceDigest(f"skill:{skill.skill_id}", skill.digest),)
    return _build_generated_record(
        request=request, world=world, channel=DeliveryChannel.DYNAMIC, action=action, server_risk=server_risk,
        evidence_keys=evidence_keys, prop_id=prop_id, subject_id=skill.full_ref, subject_revision=skill.revision,
        digests=digests, target_files=(), change_prop=None, pinned_targets=(), pinned_skill=skill,
        msg_nonce=msg_nonce, expiry=expiry, spec_refs=("§8.6", "§8.7", "§8.11", "§11.3", "§20#19", "§20#92"),
    )


def _generate_static(
    request: ProposalRequest, world: WorldSnapshot, norm_paths: list[str],
    evidence_keys: tuple[tuple[str, str, str], ...], prop_id: str, msg_nonce: str, expiry: datetime,
) -> tuple[EligibilityDecision, GeneratedProposalRecord | None, PhaseOutcome]:
    policy = world.policy
    if not request.targets:
        return _reject(
            request.component, DeliveryChannel.STATIC, EligibilityOutcome.REJECT_INVALID_REQUEST,
            ErrorCode.INVALID_INPUT, "static_proposal_requires_targets", policy, ("§11.2",),
        )
    snap_code, snap_reason = _check_targets_at_generation(request.targets, norm_paths, world)
    if snap_code is not None:
        return _reject(
            request.component, DeliveryChannel.STATIC, EligibilityOutcome.REJECT_INVALID_REQUEST,
            snap_code, snap_reason or "target_snapshot_mismatch", policy, ("§11.2",),
        )
    resources = tuple(
        RiskResource(
            request.component.value, executable=t.executable or (request.component is ComponentId.C7),
            command_reference=t.command_reference,
            outside_guidance_block=t.outside_guidance_block or (request.component in (ComponentId.C2, ComponentId.C8)),
        )
        for t in request.targets
    )
    if len(resources) > _MAX_RESOURCES:
        return _reject(
            request.component, DeliveryChannel.STATIC, EligibilityOutcome.REJECT_INVALID_REQUEST,
            ErrorCode.INVALID_INPUT, "resource_limit_exceeded", policy, ("§11.3",),
        )
    server_risk = classify_proposal_risk(resources, client_hint=request.client_risk_hint)
    res_bytes = canonical_json(
        [
            {"component": r.component, "executable": r.executable,
             "command_reference": r.command_reference, "outside_guidance_block": r.outside_guidance_block}
            for r in resources
        ]
    )
    digests: list[ResourceDigest] = [ResourceDigest("resources", digest_bytes(res_bytes))]
    prop_targets: list[ProposalTarget] = []
    for idx, (t, norm) in enumerate(zip(request.targets, norm_paths, strict=True)):
        digests.append(ResourceDigest(f"target:{idx}", t.replacement_digest))
        prop_targets.append(
            ProposalTarget(
                rel_path=t.rel_path, normalized_rel_path=norm, managed_format=t.managed_format,
                slice_id=t.slice_id, base_present=t.base_present, base_digest=t.base_digest,
                base_physical_id=t.base_physical_id, replacement_digest=t.replacement_digest,
                managed_slice_digest=t.managed_slice_digest, target_root=t.target_root,
                parent_physical_id=t.parent_physical_id,
            )
        )
    change_prop = ChangeProposal(
        proposal_id=prop_id, owner_id=request.owner_id, kind=f"sp6_{request.component.value}",
        reason=request.reason, status=ProposalStatus.PENDING, subject_revision=1, risk_level=server_risk,
        resources=resources, resource_digests=tuple(digests), targets=tuple(prop_targets),
        created_at=request.created_at, updated_at=request.created_at,
    )
    return _build_generated_record(
        request=request, world=world, channel=DeliveryChannel.STATIC, action=ApprovalAction.APPROVE,
        server_risk=server_risk, evidence_keys=evidence_keys, prop_id=prop_id, subject_id=prop_id,
        subject_revision=1, digests=tuple(digests), target_files=change_prop.to_target_files(),
        change_prop=change_prop, pinned_targets=request.targets, pinned_skill=None, msg_nonce=msg_nonce,
        expiry=expiry, spec_refs=("§11.1", "§11.2", "§11.3", "§20#19", "§20#92"),
    )


def evaluate_proposal_generation(
    request: ProposalRequest,
    world: WorldSnapshot,
    *,
    now: datetime | None = None,
    proposal_id: str | None = None,
    nonce: str | None = None,
) -> tuple[EligibilityDecision, GeneratedProposalRecord | None, PhaseOutcome]:
    """Evaluate signal eligibility and generate a PENDING proposal without touching checkout files."""
    policy = world.policy
    channel = _resolve_channel(request)

    def reject(
        outcome: EligibilityOutcome, code: ErrorCode, reason: str, refs: tuple[str, ...],
        *, ch: DeliveryChannel = channel,
    ) -> tuple[EligibilityDecision, None, PhaseOutcome]:
        return _reject(request.component, ch, outcome, code, reason, policy, refs)

    def bypass(reason: str, status_lbl: str, refs: tuple[str, ...]) -> tuple[EligibilityDecision, None, PhaseOutcome]:
        return _outcome_pair(
            request.component, DeliveryChannel.DYNAMIC, EligibilityOutcome.BYPASS_NO_PROPOSAL,
            True, status_lbl, policy, refs, bypass_reason=reason,
        )

    if request.owner_id != policy.owner_id or request.repo_id != policy.repo_id:
        return reject(
            EligibilityOutcome.REJECT_SCOPE_OR_IDENTITY, ErrorCode.IDENTITY_MISMATCH,
            "request_owner_or_repo_mismatch", ("§5.1", "§8.7"),
        )
    if policy.risk_policy_version not in SUPPORTED_RISK_POLICY_VERSIONS:
        return reject(
            EligibilityOutcome.REJECT_POLICY_BLOCKED, ErrorCode.UNSUPPORTED_VERSION,
            "unsupported_risk_policy_version", ("§11.3", "§14.3"),
        )
    norm_paths, q25_code, q25_reason = _check_q25_targets(request, world)
    if q25_code is not None:
        return reject(
            EligibilityOutcome.REJECT_Q25_FORBIDDEN, q25_code,
            q25_reason or "q25_forbidden_target_path", ("§8.11", "§20#92"),
        )
    if request.component is ComponentId.C6 and channel is DeliveryChannel.STATIC:
        return reject(
            EligibilityOutcome.REJECT_Q25_FORBIDDEN, ErrorCode.UNSAFE_PATH,
            "q25_c6_static_channel_forbidden", ("§8.11", "§11.1", "§20#92"),
        )
    if request.component in (ComponentId.C1, ComponentId.C2, ComponentId.C5, ComponentId.C7, ComponentId.C8) and (
        channel is DeliveryChannel.DYNAMIC
    ):
        return reject(
            EligibilityOutcome.REJECT_INVALID_REQUEST, ErrorCode.INVALID_INPUT,
            "component_requires_static_channel", ("§11.1",),
        )
    if request.component is ComponentId.C3 or (
        request.component is ComponentId.C4 and channel is DeliveryChannel.DYNAMIC
    ):
        reason = (
            "c3_dynamic_lesson_lifecycle_no_static_proposal"
            if request.component is ComponentId.C3
            else "c4_dynamic_tool_guidance_mcp_delivery"
        )
        return bypass(reason, "bypassed", ("§8.1-§8.5", "§11.1"))
    if request.from_post_session_review and not policy.post_session_review:
        return reject(
            EligibilityOutcome.REJECT_POLICY_BLOCKED, ErrorCode.POLICY_UNAVAILABLE,
            "post_session_review_disabled", ("§8.10", "§14.2"),
        )
    if not policy.repo_flags.manual_submission:
        return reject(
            EligibilityOutcome.REJECT_POLICY_BLOCKED, ErrorCode.POLICY_UNAVAILABLE,
            "not_stored_policy_manual_submission_disabled", ("§8.9", "§14.2"),
        )
    if request.component is ComponentId.C6:
        if request.skill is None:
            return reject(
                EligibilityOutcome.REJECT_INVALID_REQUEST, ErrorCode.INVALID_INPUT,
                "missing_skill_revision_spec", ("§8.6", "§8.8"), ch=DeliveryChannel.DYNAMIC,
            )
        skill = request.skill
        if skill.quarantined or skill.revoked or world.skill_quarantined_or_revoked:
            return reject(
                EligibilityOutcome.REJECT_POLICY_BLOCKED, ErrorCode.QUARANTINED,
                "skill_quarantined_or_revoked", ("§8.7", "§8.11"), ch=DeliveryChannel.DYNAMIC,
            )
        if world.skill_head_ref is not None and skill.base_head_ref != world.skill_head_ref:
            return reject(
                EligibilityOutcome.REJECT_INVALID_REQUEST, ErrorCode.REVISION_CONFLICT,
                "skill_base_head_conflict", ("§8.6", "§8.8"), ch=DeliveryChannel.DYNAMIC,
            )
        if (
            request.scope is ProposalScope.PROJECT
            and not skill.requires_activation_proposal
            and request.signal in (SignalKind.REPEATED_SUCCESSFUL_STRATEGY, SignalKind.SKILL_SERVED_REPEATED_FAILURES)
        ):
            return bypass(
                "c6_text_only_project_skill_stored_directly_via_mcp",
                "stored", ("§8.6", "§8.7", "§8.9", "§8.11", "§11.1"),
            )
    uses_capture = request.signal in (
        SignalKind.GUARDRAIL_GAP_OBSERVED, SignalKind.SKILL_SERVED_REPEATED_FAILURES,
    ) or any(e.channel is EvidenceChannel.CAPTURE_ADAPTER for e in request.evidence)
    if uses_capture and not policy.repo_flags.automatic_capture:
        return reject(
            EligibilityOutcome.REJECT_POLICY_BLOCKED, ErrorCode.POLICY_UNAVAILABLE,
            "automatic_capture_disabled", ("§12.1", "§14.2"),
        )
    evidence_keys, ev_code, ev_reason = verify_evidence_for_request(request, policy)
    if ev_code is not None:
        return reject(
            EligibilityOutcome.REJECT_INSUFFICIENT_EVIDENCE, ev_code,
            ev_reason or "insufficient_evidence", ("§8.2", "§11.1", "§20#11"),
        )
    expiry = (now or datetime(2026, 12, 6, 0, 0, tzinfo=UTC)) + APPROVAL_TTL
    prop_id = proposal_id or f"prop-{request.component.value}-0001"
    msg_nonce = nonce or f"nonce-{prop_id}"
    if request.component is ComponentId.C6:
        return _generate_c6_skill(request, world, evidence_keys, prop_id, msg_nonce, expiry)
    return _generate_static(request, world, norm_paths, evidence_keys, prop_id, msg_nonce, expiry)
