"""Pure section 19 threshold, diversity, success-rate & 90-day dormancy domain helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalMessage,
    RecoveryScope,
    RiskResource,
    classify_proposal_risk,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

DEFAULT_MIN_READ_ACKS = 5
DEFAULT_MIN_DISTINCT_REPOS = 2
DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO = 3
DEFAULT_DORMANT_IDLE_DAYS = 90


def require_strict_positive_int(val: object, *, label: str) -> int:
    """Validate strictly positive non-bool integers cleanly."""
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid threshold {label}: expected >= 1 int")
    return val


@dataclass(frozen=True)
class DefaultThresholdConfig:
    """Parameterized section 19 threshold policy (defaults: 5 ReadAcks, 2 repos / 3 tasks, non-inferior)."""

    min_read_acks: int = DEFAULT_MIN_READ_ACKS
    min_distinct_repos: int = DEFAULT_MIN_DISTINCT_REPOS
    min_distinct_tasks_single_repo: int = DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO
    require_non_inferior_success_rate: bool = True

    def __post_init__(self) -> None:
        require_strict_positive_int(self.min_read_acks, label="min_read_acks")
        require_strict_positive_int(self.min_distinct_repos, label="min_distinct_repos")
        require_strict_positive_int(self.min_distinct_tasks_single_repo, label="min_distinct_tasks_single_repo")
        if not isinstance(self.require_non_inferior_success_rate, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid threshold require_non_inferior_success_rate")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "min_read_acks": self.min_read_acks,
            "min_distinct_repos": self.min_distinct_repos,
            "min_distinct_tasks_single_repo": self.min_distinct_tasks_single_repo,
            "require_non_inferior_success_rate": self.require_non_inferior_success_rate,
        }

    def is_stricter_or_equal_to(self, baseline: DefaultThresholdConfig) -> bool:
        """Return True iff every bound in ``self`` is at least as strict as ``baseline``."""
        return (
            self.min_read_acks >= baseline.min_read_acks
            and self.min_distinct_repos >= baseline.min_distinct_repos
            and self.min_distinct_tasks_single_repo >= baseline.min_distinct_tasks_single_repo
            and (self.require_non_inferior_success_rate or not baseline.require_non_inferior_success_rate)
        )


@dataclass(frozen=True)
class DefaultSwitchProposal:
    """Immutable owner-default switch proposal binding full SkillRefs, closures, and exact counts."""

    proposal_id: str
    owner_id: str
    group_id: str
    current_default_variant: str | None
    current_default_ref: SkillRef | None
    candidate_variant: str
    candidate_ref: SkillRef
    candidate_closure_digests: tuple[ResourceDigest, ...]
    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    candidate_succeeded_count: int
    candidate_total_count: int
    default_succeeded_count: int
    default_total_count: int
    threshold_config: DefaultThresholdConfig

    def __post_init__(self) -> None:
        if (
            not isinstance(self.proposal_id, str)
            or not self.proposal_id.strip()
            or self.proposal_id.startswith("__owner__:")
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid proposal_id")

    @property
    def candidate_success_rate(self) -> float:
        return (self.candidate_succeeded_count / self.candidate_total_count) if self.candidate_total_count > 0 else 0.0

    @property
    def default_success_rate(self) -> float:
        return (self.default_succeeded_count / self.default_total_count) if self.default_total_count > 0 else 0.0

    def proposal_digest(self) -> str:
        payload: dict[str, JsonValue] = {
            "kind": "skill_default_switch",
            "manifest": {
                "proposal_id": self.proposal_id,
                "owner_id": self.owner_id,
                "group_id": self.group_id,
                "current_default_variant": self.current_default_variant,
                "current_default_ref": None if self.current_default_ref is None else self.current_default_ref.to_dict(),
                "candidate_variant": self.candidate_variant,
                "candidate_ref": self.candidate_ref.to_dict(),
                "candidate_closure_digests": [d.to_dict() for d in self.candidate_closure_digests],
                "valid_read_ack_count": self.valid_read_ack_count,
                "distinct_repos": self.distinct_repos,
                "distinct_tasks": self.distinct_tasks,
                "candidate_succeeded_count": self.candidate_succeeded_count,
                "candidate_total_count": self.candidate_total_count,
                "default_succeeded_count": self.default_succeeded_count,
                "default_total_count": self.default_total_count,
                "threshold_config": self.threshold_config.to_dict(),
            },
        }
        validate_json(payload, reject_floats=True)
        return digest_bytes(canonical_json(payload))


def build_default_switch_approval_message(
    store_id: str,
    proposal: DefaultSwitchProposal,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    """Build exact ``ApprovalMessage`` binding current default, candidate ref, counts, and closures."""
    digest = proposal.proposal_digest()
    cand_ref_digest = digest_bytes(
        canonical_json({"kind": "skill_ref", "manifest": proposal.candidate_ref.to_dict()})
    )
    res_digests: list[ResourceDigest] = [
        ResourceDigest("proposal", digest),
        ResourceDigest("candidate_ref", cand_ref_digest),
    ]
    if proposal.current_default_ref is not None:
        cur_ref_digest = digest_bytes(
            canonical_json({"kind": "skill_ref", "manifest": proposal.current_default_ref.to_dict()})
        )
        res_digests.append(ResourceDigest("current_default_ref", cur_ref_digest))
    for res in proposal.candidate_closure_digests:
        res_digests.append(ResourceDigest(f"candidate:res:{res.name}", res.digest))
    return ApprovalMessage(
        store_id=store_id,
        owner_id=proposal.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(res_digests, key=lambda d: d.name)),
        target_files=(),
        risk_level=classify_proposal_risk((RiskResource("c6"),)),
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


@dataclass(frozen=True)
class DefaultSwitchEvaluation:
    """Result of evaluating section 19 threshold & diversity gates for a candidate variant."""

    eligible: bool
    reason: str
    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    ignored_served_only_count: int
    ignored_local_file_count: int
    ignored_explicit_read_count: int
    candidate_success_rate: float | None
    default_success_rate: float | None
    proposal: DefaultSwitchProposal | None = None


@dataclass(frozen=True)
class DormantThresholdConfig:
    """Parameterized section 19 dormant idle threshold (default: 90 days)."""

    idle_days: int = DEFAULT_DORMANT_IDLE_DAYS

    def __post_init__(self) -> None:
        require_strict_positive_int(self.idle_days, label="idle_days")


def is_success_rate_non_inferior(
    *,
    candidate_succeeded: int,
    candidate_total: int,
    default_succeeded: int,
    default_total: int,
) -> bool:
    """Compare ``candidate_succeeded / candidate_total >= default_succeeded / default_total`` exactly."""
    if default_total <= 0:
        return True
    if candidate_total <= 0:
        return False
    return candidate_succeeded * default_total >= default_succeeded * candidate_total


def evaluate_threshold_reason(
    *,
    valid_read_ack_count: int,
    distinct_repos: int,
    distinct_tasks: int,
    candidate_succeeded: int,
    candidate_total: int,
    default_succeeded: int,
    default_total: int,
    config: DefaultThresholdConfig,
    store_policy: DefaultThresholdConfig,
) -> str | None:
    """Return ``None`` when all threshold/diversity/rate gates pass, or failure reason token."""
    if not config.is_stricter_or_equal_to(store_policy):
        return "threshold_below_store_policy"
    if valid_read_ack_count < config.min_read_acks:
        return "insufficient_read_acks"
    if distinct_repos < config.min_distinct_repos and distinct_tasks < config.min_distinct_tasks_single_repo:
        return "insufficient_diversity"
    if config.require_non_inferior_success_rate and not is_success_rate_non_inferior(
        candidate_succeeded=candidate_succeeded,
        candidate_total=candidate_total,
        default_succeeded=default_succeeded,
        default_total=default_total,
    ):
        return "inferior_success_rate"
    return None


def is_idle_for_dormant(last_activity_at: datetime, *, now: datetime, config: DormantThresholdConfig) -> bool:
    """Return True iff idle elapsed time meets or exceeds ``config.idle_days``."""
    return (now - last_activity_at) >= timedelta(days=config.idle_days)
