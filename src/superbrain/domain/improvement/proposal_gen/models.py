"""Pure domain models for SP6 auto-generated ChangeProposal eligibility and oracle (spec §§8.6-8.11, 11, 14.2, 19)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    AssuranceLevel,
    Layer2State,
    RiskLevel,
)
from superbrain.core._kernel_base import (
    ResourceDigest,
    is_strict_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import RepoFlags
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.proposals import ChangeProposal, ManagedFormat, ProposalStatus

SPEC_PATH = "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md"
SPEC_SHA256 = "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
BASE_COMMIT = "ea38307d415a539d7c2194e62f6ecb25585cb760"
SUPPORTED_RISK_POLICY_VERSIONS: frozenset[int] = frozenset({RISK_POLICY_VERSION})


def _invalid(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


class ComponentId(StrEnum):
    C1 = "c1"
    C2 = "c2"
    C3 = "c3"
    C4 = "c4"
    C5 = "c5"
    C6 = "c6"
    C7 = "c7"
    C8 = "c8"


class DeliveryChannel(StrEnum):
    DYNAMIC = "dynamic"
    STATIC = "static"


class SignalKind(StrEnum):
    REPEATED_USER_CORRECTIONS = "repeated_user_corrections"
    TOOL_GUIDANCE_UPDATE = "tool_guidance_update"
    GUARDRAIL_GAP_OBSERVED = "guardrail_gap_observed"
    STANDALONE_LESSON_VERIFIED = "standalone_lesson_verified"
    SUBAGENT_WORKFLOW_PATTERN = "subagent_workflow_pattern"
    REPEATED_SUCCESSFUL_STRATEGY = "repeated_successful_strategy"
    SKILL_SERVED_REPEATED_FAILURES = "skill_served_repeated_failures"
    SKILL_PROMOTE_TO_OWNER = "skill_promote_to_owner"
    SKILL_PUBLISH_TO_PUBLIC = "skill_publish_to_public"
    SCRIPT_AUTOMATION_CANDIDATE = "script_automation_candidate"
    HARNESS_CONFIG_OR_HOOK_UPDATE = "harness_config_or_hook_update"


class ProposalScope(StrEnum):
    PROJECT = "project"
    OWNER = "owner"
    PUBLIC = "public"
    CHECKOUT = "checkout"


class EvidenceChannel(StrEnum):
    CAPTURE_ADAPTER = "capture_adapter"
    SUBMIT_EPISODE = "submit_episode"
    OPERATOR_LESSON_CONFIRM = "operator_lesson_confirm"


class EvidenceSource(StrEnum):
    TOOL_OBSERVED = "tool_observed"
    AGENT_REPORTED = "agent_reported"
    USER_CONFIRMED = "user_confirmed"


class ClaimType(StrEnum):
    TECHNICAL = "technical"
    PREFERENCE = "preference"


class EvidenceStatus(StrEnum):
    ACTIVE = "active"
    QUARANTINED = "quarantined"
    EXPIRED = "expired"
    REDACTED = "redacted"


class LifecyclePhase(StrEnum):
    GENERATE = "generate"
    APPROVE = "approve"
    APPLY = "apply"


class EligibilityOutcome(StrEnum):
    GENERATE_PROPOSAL = "generate_proposal"
    BYPASS_NO_PROPOSAL = "bypass_no_proposal"
    REJECT_Q25_FORBIDDEN = "reject_q25_forbidden"
    REJECT_INSUFFICIENT_EVIDENCE = "reject_insufficient_evidence"
    REJECT_POLICY_BLOCKED = "reject_policy_blocked"
    REJECT_SCOPE_OR_IDENTITY = "reject_scope_or_identity"
    REJECT_INVALID_REQUEST = "reject_invalid_request"


@dataclass(frozen=True)
class OpenPolicyDecision:
    decision_id: str
    title: str
    deadline: str
    default_in_oracle: str
    impact: str
    options: tuple[str, ...]

    def __post_init__(self) -> None:
        require_opaque_id(self.decision_id, label="decision_id")
        if not self.title or not self.deadline or not self.default_in_oracle or not self.impact:
            raise _invalid()
        if not self.options:
            raise _invalid()


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    owner_id: str
    repo_id: str
    task_id: str
    session_ref: str
    channel: EvidenceChannel
    claim_type: ClaimType
    proof_digest: str
    source_verification: str = "none"
    status: EvidenceStatus = EvidenceStatus.ACTIVE
    client_claimed_source: str | None = None
    native_host_receipt_id: str | None = None
    approval_receipt_id: str | None = None
    check_failed_before_fix: bool = False
    check_passed_after_fix: bool = False
    command_matched: bool = False

    def __post_init__(self) -> None:
        require_opaque_id(self.evidence_id, label="evidence_id")
        require_opaque_id(self.owner_id, label="owner_id")
        require_opaque_id(self.repo_id, label="repo_id")
        require_opaque_id(self.task_id, label="task_id")
        if not isinstance(self.session_ref, str) or not self.session_ref or "\x00" in self.session_ref:
            raise _invalid()
        if not isinstance(self.channel, EvidenceChannel):
            raise _invalid()
        if not isinstance(self.claim_type, ClaimType):
            raise _invalid()
        require_sha256_digest(self.proof_digest)
        if not isinstance(self.status, EvidenceStatus):
            raise _invalid()

    @property
    def server_assigned_source(self) -> EvidenceSource:
        """Derive evidence source strictly from ingress channel (spec §8.2); never trust client claim."""
        if self.channel is EvidenceChannel.CAPTURE_ADAPTER:
            return EvidenceSource.TOOL_OBSERVED
        if self.channel is EvidenceChannel.OPERATOR_LESSON_CONFIRM:
            return EvidenceSource.USER_CONFIRMED
        return EvidenceSource.AGENT_REPORTED

    @property
    def independence_key(self) -> tuple[str, str, str]:
        """Deduplication key for independent proof counting: (task_id, session_ref, proof_digest)."""
        return (self.task_id, self.session_ref, self.proof_digest)


@dataclass(frozen=True)
class TargetSpec:
    target_root: str
    rel_path: str
    managed_format: ManagedFormat
    slice_id: str
    replacement_digest: str
    base_present: bool
    base_digest: str | None
    base_physical_id: str | None
    parent_physical_id: str
    managed_slice_digest: str | None = None
    outside_guidance_block: bool = False
    executable: bool = False
    command_reference: bool = False
    replacement_text: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target_root, str) or not self.target_root or "\x00" in self.target_root:
            raise _invalid()
        if not isinstance(self.rel_path, str) or not self.rel_path or "\x00" in self.rel_path:
            raise _invalid()
        if not isinstance(self.managed_format, ManagedFormat):
            raise _invalid()
        if not isinstance(self.slice_id, str) or not self.slice_id or "\x00" in self.slice_id:
            raise _invalid()
        require_sha256_digest(self.replacement_digest)
        if not isinstance(self.base_present, bool):
            raise _invalid()
        if self.base_present:
            require_sha256_digest(self.base_digest)
            if not self.base_physical_id:
                raise _invalid()
        elif self.base_digest is not None or self.base_physical_id is not None:
            raise _invalid()
        if not self.parent_physical_id:
            raise _invalid()
        if self.managed_slice_digest is not None:
            require_sha256_digest(self.managed_slice_digest)


@dataclass(frozen=True)
class SkillRevisionSpec:
    skill_id: str
    revision_epoch: int
    revision: int
    digest: str
    base_head_ref: str | None = None
    has_script: bool = False
    has_executable: bool = False
    has_indirect_command_ref: bool = False
    project_content_clean: bool = True
    resource_digests: tuple[ResourceDigest, ...] = ()
    target_scope: ProposalScope = ProposalScope.PROJECT
    quarantined: bool = False
    revoked: bool = False

    def __post_init__(self) -> None:
        require_opaque_id(self.skill_id, label="skill_id")
        if not is_strict_int(self.revision_epoch) or self.revision_epoch < 0:
            raise _invalid()
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)
        if not isinstance(self.target_scope, ProposalScope):
            raise _invalid()

    @property
    def full_ref(self) -> str:
        return f"{self.skill_id}@{self.revision_epoch}:{self.revision}:{self.digest}"

    @property
    def requires_activation_proposal(self) -> bool:
        return self.has_script or self.has_executable or self.has_indirect_command_ref


@dataclass(frozen=True)
class ConnectedHarnessState:
    harness_id: str
    host_version: str
    config_digest: str
    layer2_state: Layer2State
    has_shell: bool = True

    def __post_init__(self) -> None:
        require_opaque_id(self.harness_id, label="harness_id")
        if not self.host_version or "\x00" in self.host_version:
            raise _invalid()
        require_sha256_digest(self.config_digest)
        if not isinstance(self.layer2_state, Layer2State):
            raise _invalid()
        if not isinstance(self.has_shell, bool):
            raise _invalid()


@dataclass(frozen=True)
class PolicySnapshot:
    store_id: str
    owner_id: str
    repo_id: str
    trust_generation: int
    restore_epoch: int
    risk_policy_version: int
    repo_flags: RepoFlags
    post_session_review: bool = True
    connected_harnesses: tuple[ConnectedHarnessState, ...] = ()
    min_independent_observations: int = 2
    allow_user_confirmed_for_guidance: bool = True
    invalidate_on_any_repo_flag_change: bool = True

    def __post_init__(self) -> None:
        require_opaque_id(self.store_id, label="store_id")
        require_opaque_id(self.owner_id, label="owner_id")
        require_opaque_id(self.repo_id, label="repo_id")
        require_positive_int(self.trust_generation)
        if not is_strict_int(self.restore_epoch) or self.restore_epoch < 0:
            raise _invalid()
        require_positive_int(self.risk_policy_version)
        if not isinstance(self.repo_flags, RepoFlags):
            raise _invalid()
        require_positive_int(self.min_independent_observations)
        for flag in (
            self.post_session_review,
            self.allow_user_confirmed_for_guidance,
            self.invalidate_on_any_repo_flag_change,
        ):
            if not isinstance(flag, bool):
                raise _invalid()


@dataclass(frozen=True)
class TargetSnapshotEntry:
    target_root: str
    normalized_rel_path: str
    present: bool
    file_digest: str | None
    file_physical_id: str | None
    parent_physical_id: str
    parent_is_link: bool = False
    target_is_link: bool = False
    managed_slice_digest: str | None = None


@dataclass(frozen=True)
class WorldSnapshot:
    policy: PolicySnapshot
    targets: tuple[TargetSnapshotEntry, ...] = ()
    skill_head_ref: str | None = None
    skill_resource_digests: tuple[ResourceDigest, ...] = ()
    skill_quarantined_or_revoked: bool = False
    data_root: str | None = None
    home_dir: str | None = None


@dataclass(frozen=True)
class ProposalRequest:
    owner_id: str
    repo_id: str
    signal: SignalKind
    component: ComponentId
    scope: ProposalScope
    reason: str
    evidence: tuple[EvidenceItem, ...]
    targets: tuple[TargetSpec, ...] = ()
    skill: SkillRevisionSpec | None = None
    client_risk_hint: str | None = None
    from_post_session_review: bool = False
    delivery_channel_override: DeliveryChannel | None = None
    created_at: str = "2026-12-06T00:00:00.000000Z"


@dataclass(frozen=True)
class EligibilityRule:
    row_id: str
    component: ComponentId
    component_name: str
    channel: DeliveryChannel
    trigger_signals: tuple[SignalKind, ...]
    requires_change_proposal: bool
    bypass_reason: str | None
    default_risk_level: RiskLevel | None
    approval_action: ApprovalAction | None
    allowed_channels_summary: str
    layer2_condition: str
    q25_constraint: str
    required_evidence: str
    spec_refs: tuple[str, ...]
    open_decision_ids: tuple[str, ...]


@dataclass(frozen=True)
class EligibilityDecision:
    component: ComponentId
    channel: DeliveryChannel
    outcome: EligibilityOutcome
    requires_change_proposal: bool
    bypass_reason: str | None
    rejection_code: ErrorCode | None
    rejection_reason: str | None
    approval_action: ApprovalAction | None
    server_risk_level: RiskLevel | None
    risk_policy_version: int
    allowed_channels: tuple[ApprovalChannel, ...]
    terminal_eligible: bool
    terminal_ineligibility_reason: str | None
    spec_refs: tuple[str, ...]


@dataclass(frozen=True)
class GeneratedProposalRecord:
    proposal_id: str
    owner_id: str
    repo_id: str
    component: ComponentId
    channel: DeliveryChannel
    approval_action: ApprovalAction
    risk_level: RiskLevel
    risk_policy_version: int
    status: ProposalStatus
    subject_id: str
    subject_revision: int
    change_proposal: ChangeProposal | None
    skill_ref: str | None
    resource_digests: tuple[ResourceDigest, ...]
    pinned_policy: PolicySnapshot
    pinned_targets: tuple[TargetSpec, ...]
    pinned_skill: SkillRevisionSpec | None
    challenge_preview: ApprovalMessage
    allowed_channels: tuple[ApprovalChannel, ...]
    terminal_eligible: bool
    independent_evidence_keys: tuple[tuple[str, str, str], ...]
    created_at: str


@dataclass(frozen=True)
class PhaseOutcome:
    phase: LifecyclePhase
    accepted: bool
    proposal_status: str
    risk_level: RiskLevel | None
    risk_policy_version: int
    approval_action: ApprovalAction | None
    allowed_channels: tuple[ApprovalChannel, ...]
    assurance_level: AssuranceLevel | None
    terminal_eligible: bool
    error_code: ErrorCode | None
    error_reason: str | None
    requires_regeneration: bool
    checkout_mutated: bool
    applied_targets: tuple[str, ...] = ()
    challenge_issued: bool = False
    skill_head_updated: bool = False
    bypassed: bool = False
    bypass_reason: str | None = None


OPEN_POLICY_DECISIONS: tuple[OpenPolicyDecision, ...] = (
    OpenPolicyDecision(
        decision_id="DEC-SP6-P01",
        title="Minimum independent observations for auto-generated proposals",
        deadline="SP6 (§19)",
        default_in_oracle="2 independent (task_id, session_ref, proof_digest) proofs",
        impact="Prevents single-incident noise from generating proposals.",
        options=("2 independent proofs", "2 for c1/c4, 3 for c2/c5/c7/c8", "Configurable per repo"),
    ),
    OpenPolicyDecision(
        decision_id="DEC-SP6-P02",
        title="User-confirmed receipts for c1/c4 preference rules without tool_observed",
        deadline="SP6 (§8.2, §19)",
        default_in_oracle="Allowed only for ClaimType.PREFERENCE on c1/c4; never technical or c2/c5/c7/c8",
        impact="Lets explicit user style corrections generate low-risk c1/c4 proposals with ApprovalReceipt.",
        options=("Allow user_confirmed for c1/c4 preference", "Require tool_observed for all proposals"),
    ),
    OpenPolicyDecision(
        decision_id="DEC-SP6-P03",
        title="Repo policy flag drift invalidation scope on pending proposals",
        deadline="SP6 (§14.2, §19)",
        default_in_oracle="Any change to repo_flags or post_session_review invalidates pending proposals",
        impact="Re-validates against current capture/submission/egress policy before approval and apply.",
        options=("Invalidate on any repo flag drift", "Invalidate only on lineage/signal-linked flags"),
    ),
    OpenPolicyDecision(
        decision_id="DEC-SP6-P04",
        title="Pending auto-generated proposal TTL and deduplication key",
        deadline="SP6 (§19)",
        default_in_oracle="No auto-expiry during generation; deduplicate by (repo_id, component, target/slice)",
        impact="Avoids flooding the review queue with duplicate proposals for recurring signals.",
        options=("Deduplicate per (repo_id, component, slice_id) with 14d TTL", "Keep latest draft only"),
    ),
    OpenPolicyDecision(
        decision_id="DEC-SP6-P05",
        title="Layer-2 terminal eligibility when active harness set is empty or mixed",
        deadline="SP6 (§11.3, §19)",
        default_in_oracle="Require >=1 shell harness and ALL shell harnesses in Layer2State.VERIFIED",
        impact="Fails closed to SIGNER_CHANNELS whenever any shell harness is unknown/unsupported or absent.",
        options=("All shell harnesses VERIFIED (>=1)", "All registered harnesses VERIFIED"),
    ),
    OpenPolicyDecision(
        decision_id="DEC-SP6-P06",
        title="Auto-generation daily cap and review queue priority vs post-session review",
        deadline="SP6 (§8.7, §8.10, §19)",
        default_in_oracle="Prioritize reused-skill / high-evidence items ahead of cold drafts",
        impact="Aligns review queue capacity with §8.7 promotion queue and §8.10 daily quota.",
        options=("Shared daily budget with post-session review", "Separate proposal generation quota"),
    ),
)
