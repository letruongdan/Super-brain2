"""Evidence and live Layer-2 terminal eligibility checks for Stream D ChangeProposal generation."""

from __future__ import annotations

from superbrain.core._kernel_approval import Layer2State
from superbrain.core.errors import ErrorCode
from superbrain.core.proposals import ManagedFormat
from superbrain.domain.improvement.proposal_gen.models import (
    ClaimType,
    ComponentId,
    DeliveryChannel,
    EvidenceItem,
    EvidenceSource,
    EvidenceStatus,
    PolicySnapshot,
    ProposalRequest,
    SignalKind,
)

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


def _default_channel(request: ProposalRequest) -> DeliveryChannel:
    if request.delivery_channel_override is not None:
        return request.delivery_channel_override
    if request.component in (ComponentId.C3, ComponentId.C6):
        return DeliveryChannel.DYNAMIC
    if request.component is ComponentId.C4 and not request.targets:
        return DeliveryChannel.DYNAMIC
    return DeliveryChannel.STATIC


def verify_evidence_for_request(
    request: ProposalRequest,
    policy: PolicySnapshot,
    *,
    channel: DeliveryChannel | None = None,
    allow_agent_reported: bool = False,
    min_observations_override: int | None = None,
) -> tuple[tuple[tuple[str, str, str], ...], ErrorCode | None, str | None]:
    """Validate and deduplicate independent evidence per §8.2, §8.9, and §11.1."""
    if not request.evidence:
        return (), ErrorCode.INVALID_INPUT, "missing_evidence"
    eff_channel = channel if channel is not None else _default_channel(request)
    all_markdown_managed = bool(request.targets) and all(
        t.managed_format is ManagedFormat.MARKDOWN
        and t.managed_slice_digest is not None
        and not (t.outside_guidance_block or t.executable or t.command_reference)
        for t in request.targets
    )
    preference_allowed = (
        request.component in (ComponentId.C1, ComponentId.C4)
        and eff_channel is DeliveryChannel.STATIC
        and all_markdown_managed
    )
    qualifying: dict[tuple[str, str, str], EvidenceItem] = {}
    flags = {"agent": False, "unverified": False, "user_tech": False, "pref_disallowed": False}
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
            if allow_agent_reported:
                qualifying.setdefault(item.independence_key, item)
            else:
                flags["agent"] = True
            continue
        if source is EvidenceSource.TOOL_OBSERVED:
            if item.source_verification != "verified_host" or not item.native_host_receipt_id:
                flags["unverified"] = True
                continue
            if item.claim_type is ClaimType.PREFERENCE and not preference_allowed:
                flags["pref_disallowed"] = True
                continue
            if request.signal in _FAILURE_FIX_SIGNALS:
                if not (item.check_failed_before_fix and item.check_passed_after_fix and item.command_matched):
                    continue
            elif not (item.check_passed_after_fix and item.command_matched):
                continue
            qualifying.setdefault(item.independence_key, item)
            continue
        if item.source_verification != "receipt_verified" or not item.approval_receipt_id:
            flags["unverified"] = True
            continue
        if (
            item.claim_type is ClaimType.PREFERENCE
            and policy.allow_user_confirmed_for_guidance
            and preference_allowed
        ):
            qualifying.setdefault(item.independence_key, item)
        else:
            flags["user_tech"] = True
    keys = tuple(sorted(qualifying))
    if not keys:
        if flags["pref_disallowed"]:
            return (), ErrorCode.INVALID_INPUT, "preference_claim_disallowed_for_technical_or_high_risk"
        if flags["user_tech"]:
            return (), ErrorCode.INVALID_INPUT, "user_confirmed_insufficient_for_technical_or_high_risk"
        if flags["unverified"]:
            return (), ErrorCode.UNAUTHENTICATED, "unverified_capture_evidence"
        if flags["agent"]:
            return (), ErrorCode.INVALID_INPUT, "self_report_only_evidence_rejected"
        return (), ErrorCode.INVALID_INPUT, "insufficient_qualifying_evidence"
    min_needed = min_observations_override or policy.min_independent_observations
    if len(keys) < min_needed:
        return (), ErrorCode.INVALID_INPUT, "insufficient_independent_observations"
    return keys, None, None
