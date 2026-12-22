"""Storage/domain/application boundary types for SP3 skill revisions, pins, usage, and DTOs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    MAX_CLOSURE_BYTES,
    MAX_L0_SUMMARY_BYTES,
    MAX_RESOURCE_BYTES,
    MAX_RESOURCE_COUNT,
    MAX_RESOURCE_PATH_BYTES,
    MAX_SIMILAR_SKILL_REFS,
    MAX_SKILL_CAPABILITIES,
    MAX_SKILL_MD_BYTES,
    MAX_SKILL_TAGS,
    MAX_SKILL_TITLE_CHARS,
    MAX_WHEN_TO_USE_BYTES,
    ObjectRef,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
    check_utf8_strict,
    compute_skill_closure_digest,
    decode_skill_resource_bytes,
    render_skill_md,
    require_non_negative_int,
    require_opaque_id,
    require_sha256_digest,
    truncate_l0_summary,
    validate_resource_relpath,
)

__all__ = [
    "MAX_CLOSURE_BYTES",
    "MAX_L0_SUMMARY_BYTES",
    "MAX_RESOURCE_BYTES",
    "MAX_RESOURCE_COUNT",
    "MAX_RESOURCE_PATH_BYTES",
    "MAX_SIMILAR_SKILL_REFS",
    "MAX_SKILL_CAPABILITIES",
    "MAX_SKILL_MD_BYTES",
    "MAX_SKILL_TAGS",
    "MAX_SKILL_TITLE_CHARS",
    "MAX_WHEN_TO_USE_BYTES",
    "LocalSelectionTraceDTO",
    "SkillDetailDTO",
    "SkillDraft",
    "SkillNotStoredPolicyResult",
    "SkillPatch",
    "SkillPinChange",
    "SkillPinChangedSubmissionResult",
    "SkillPinState",
    "SkillPinStateDTO",
    "SkillRef",
    "SkillResourceInput",
    "SkillReviewSeam",
    "SkillScope",
    "SkillSource",
    "SkillStatus",
    "SkillStoredSubmissionResult",
    "SkillSubmissionResult",
    "SkillSummaryDTO",
    "SkillUsageBreakdownDTO",
    "SkillVariantGroupDTO",
    "compute_skill_closure_digest",
    "render_skill_md",
    "truncate_l0_summary",
]


@dataclass(frozen=True)
class SkillResourceInput:
    """Validated skill attachment resource before CAS staging."""

    name: str
    encoding: str
    content: str
    executable: bool = False

    def __post_init__(self) -> None:
        validate_resource_relpath(self.name)
        if not isinstance(self.executable, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        decode_skill_resource_bytes(self.encoding, self.content)

    def decoded_bytes(self) -> bytes:
        return decode_skill_resource_bytes(self.encoding, self.content)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> SkillResourceInput:
        if not isinstance(raw, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        return cls(
            name=str(raw.get("name", "")),
            encoding=str(raw.get("encoding", "")),
            content=str(raw.get("content", "")),
            executable=bool(raw.get("executable", False)) if isinstance(raw.get("executable", False), bool) else True,
        )


def _validate_tags(tags: tuple[str, ...]) -> None:
    if not isinstance(tags, tuple) or len(tags) > MAX_SKILL_TAGS:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    for tag in tags:
        if not isinstance(tag, str) or not (1 <= len(tag) <= 64):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        check_utf8_strict(tag)
    if len(set(tags)) != len(tags):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def _validate_capabilities(caps: tuple[str, ...]) -> None:
    if not isinstance(caps, tuple) or len(caps) > MAX_SKILL_CAPABILITIES:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    for cap in caps:
        require_opaque_id(cap, label="capability")
    if len(set(caps)) != len(caps):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def _validate_resources(resources: tuple[SkillResourceInput, ...]) -> int:
    if not isinstance(resources, tuple) or len(resources) > MAX_RESOURCE_COUNT:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    seen: set[str] = set()
    total = 0
    for item in resources:
        if not isinstance(item, SkillResourceInput):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        folded = item.name.casefold()
        if folded in seen:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource digest name")
        seen.add(folded)
        total += len(item.decoded_bytes())
    return total


@dataclass(frozen=True)
class SkillDraft:
    """Validated ``skill_draft`` mutation payload (server enforces ``scope=project``)."""

    title: str
    when_to_use: str
    procedure: str
    pitfalls: str
    verification: str
    harness_notes: str | None = None
    tags: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    resources: tuple[SkillResourceInput, ...] = ()
    variant_of: SkillRef | None = None
    adopt: bool = False
    client_risk_hint: str | None = None
    scope: SkillScope = SkillScope.PROJECT

    def __post_init__(self) -> None:
        if self.scope is not SkillScope.PROJECT:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if not isinstance(self.adopt, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.variant_of is not None and not isinstance(self.variant_of, SkillRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.client_risk_hint is not None and self.client_risk_hint not in {"low", "high"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        _validate_tags(self.tags)
        _validate_capabilities(self.capabilities)
        res_bytes = _validate_resources(self.resources)
        skill_md = render_skill_md(
            title=self.title,
            when_to_use=self.when_to_use,
            procedure=self.procedure,
            pitfalls=self.pitfalls,
            verification=self.verification,
            harness_notes=self.harness_notes,
        )
        if len(skill_md) + res_bytes > MAX_CLOSURE_BYTES:
            raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")


@dataclass(frozen=True)
class SkillPatch:
    """Validated ``skill_patch`` mutation payload against ``base_ref``."""

    base_ref: SkillRef
    title: str | None = None
    when_to_use: str | None = None
    procedure: str | None = None
    pitfalls: str | None = None
    verification: str | None = None
    harness_notes: str | None = None
    tags: tuple[str, ...] | None = None
    capabilities: tuple[str, ...] | None = None
    resources: tuple[SkillResourceInput, ...] | None = None
    adopt: bool = False
    client_risk_hint: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.base_ref, SkillRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if not isinstance(self.adopt, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.client_risk_hint is not None and self.client_risk_hint not in {"low", "high"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.title is not None:
            check_utf8_strict(self.title)
            if len(self.title) > MAX_SKILL_TITLE_CHARS:
                raise BrainError(ErrorCode.INVALID_INPUT, "string exceeds size limit")
        if self.when_to_use is not None:
            check_utf8_strict(self.when_to_use, max_bytes=MAX_WHEN_TO_USE_BYTES)
        for text_val in (self.procedure, self.pitfalls, self.verification):
            if text_val is not None:
                check_utf8_strict(text_val)
        if self.harness_notes is not None:
            check_utf8_strict(self.harness_notes, allow_empty=True)
        if self.tags is not None:
            _validate_tags(self.tags)
        if self.capabilities is not None:
            _validate_capabilities(self.capabilities)
        if self.resources is not None:
            _validate_resources(self.resources)


@dataclass(frozen=True)
class SkillPinChange:
    """Validated standalone ``skill_pin`` mutation payload."""

    family_id: str
    action: str
    target_ref: SkillRef | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.family_id, label="family_id")
        if self.action not in {"pin", "unpin", "acknowledge_pin_loss"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.action == "pin":
            if not isinstance(self.target_ref, SkillRef):
                raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
        elif self.target_ref is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


@dataclass(frozen=True)
class SkillPinState:
    pinned_ref: SkillRef | None
    pin_changed: bool
    adopt_ignored_reason: str | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "pinned_ref": self.pinned_ref.to_dict() if self.pinned_ref is not None else None,
            "pin_changed": self.pin_changed,
        }
        if self.adopt_ignored_reason is not None:
            out["adopt_ignored_reason"] = self.adopt_ignored_reason
        return out


@dataclass(frozen=True)
class SkillStoredSubmissionResult:
    """Disjoint result branch for newly created ``stored`` or ``pending_approval`` revision."""

    episode_id: str
    evidence_ids: tuple[str, ...]
    candidate_lesson_id: str | None
    skill_status: str
    skill_ref: SkillRef
    skill_scope: SkillScope
    family_id: str
    variant_id: str
    pin_state: SkillPinState
    similar_skill_refs: tuple[SkillRef, ...] = ()
    project_content_warnings: tuple[str, ...] = ()
    proposal_ref: str | None = None

    def __post_init__(self) -> None:
        if self.skill_status not in {"stored", "pending_approval"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.skill_scope not in {SkillScope.PROJECT, SkillScope.OWNER}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if self.skill_status == "pending_approval" and not self.proposal_ref:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
        if self.skill_status == "stored" and self.proposal_ref is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if len(self.similar_skill_refs) > MAX_SIMILAR_SKILL_REFS:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    def to_dict(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "episode_id": self.episode_id,
            "evidence_ids": list(self.evidence_ids),
            "candidate_lesson_id": self.candidate_lesson_id,
            "skill_status": self.skill_status,
            "skill_ref": self.skill_ref.to_dict(),
            "skill_scope": self.skill_scope.value,
            "family_id": self.family_id,
            "variant_id": self.variant_id,
            "pin_state": self.pin_state.to_dict(),
            "similar_skill_refs": [ref.to_dict() for ref in self.similar_skill_refs],
            "project_content_warnings": list(self.project_content_warnings),
        }
        if self.proposal_ref is not None:
            out["proposal_ref"] = self.proposal_ref
        return out


@dataclass(frozen=True)
class SkillPinChangedSubmissionResult:
    """Disjoint result branch for standalone ``skill_pin``."""

    episode_id: str
    evidence_ids: tuple[str, ...]
    candidate_lesson_id: str | None
    family_id: str
    pin_before: SkillRef | None
    pin_after: SkillRef | None
    skill_status: str = "pin_changed"

    def __post_init__(self) -> None:
        if self.skill_status != "pin_changed":
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "episode_id": self.episode_id,
            "evidence_ids": list(self.evidence_ids),
            "candidate_lesson_id": self.candidate_lesson_id,
            "skill_status": self.skill_status,
            "family_id": self.family_id,
            "pin_before": self.pin_before.to_dict() if self.pin_before is not None else None,
            "pin_after": self.pin_after.to_dict() if self.pin_after is not None else None,
        }


@dataclass(frozen=True)
class SkillNotStoredPolicyResult:
    """Disjoint result branch when ``manual_submission`` is disabled (no IDs/refs leaked)."""

    skill_status: str = "not_stored_policy"

    def __post_init__(self) -> None:
        if self.skill_status != "not_stored_policy":
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    def to_dict(self) -> dict[str, JsonValue]:
        return {"skill_status": self.skill_status}


SkillSubmissionResult = (
    SkillStoredSubmissionResult | SkillPinChangedSubmissionResult | SkillNotStoredPolicyResult
)


@dataclass(frozen=True)
class SkillReviewSeam:
    """SP4 handoff seam carried in ``PrepareTaskWorkResult.skill_review``."""

    task_id: str
    session_ref: str
    source_window_digest: str
    reason: str
    material_refs: tuple[ObjectRef, ...] | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.task_id, label="task_id")
        require_opaque_id(self.session_ref, label="session_ref")
        require_sha256_digest(self.source_window_digest)
        if self.reason == "blocked_by_policy":
            if self.material_refs is not None:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        elif self.reason in {
            "flag_disabled",
            "profile_unverified",
            "no_valid_recipient",
            "quota_exhausted",
            "accounting_locked",
        }:
            if self.material_refs is None:
                raise BrainError(ErrorCode.INVALID_INPUT, "missing required field")
        else:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")

    def to_dict(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "task_id": self.task_id,
            "session_ref": self.session_ref,
            "source_window_digest": self.source_window_digest,
            "reason": self.reason,
        }
        if self.material_refs is not None:
            out["material_refs"] = [ref.to_dict() for ref in self.material_refs]
        return out


@dataclass(frozen=True)
class SkillSummaryDTO:
    skill_ref: SkillRef
    scope: SkillScope
    source: SkillSource
    promoted: bool
    family_id: str
    variant_id: str
    status: SkillStatus
    title: str
    summary: str
    tags: tuple[str, ...]
    capabilities: tuple[str, ...]


@dataclass(frozen=True)
class SkillDetailDTO:
    summary: SkillSummaryDTO
    when_to_use: str
    procedure: str
    pitfalls: str
    verification: str
    harness_notes: str | None
    resource_names: tuple[str, ...]
    provider_egress_allowed: bool


@dataclass(frozen=True)
class SkillVariantGroupDTO:
    family_id: str
    variants: tuple[SkillSummaryDTO, ...]
    pinned_ref: SkillRef | None


@dataclass(frozen=True)
class SkillPinStateDTO:
    repo_id: str
    family_id: str
    pinned_ref: SkillRef | None
    has_unacknowledged_pin_loss: bool
    lost_refs: tuple[SkillRef, ...] = ()


@dataclass(frozen=True)
class SkillUsageBreakdownDTO:
    skill_ref: SkillRef
    variant_id: str
    harness_id: str
    os_name: str
    repo_id: str
    nominated: int = 0
    served_only: int = 0
    read_ack: int = 0
    declared_applied: int = 0
    observed_behavior: int = 0
    task_success: int = 0
    task_failure: int = 0
    task_unknown: int = 0
    user_corrections: int = 0

    def __post_init__(self) -> None:
        for count in (
            self.nominated,
            self.served_only,
            self.read_ack,
            self.declared_applied,
            self.observed_behavior,
            self.task_success,
            self.task_failure,
            self.task_unknown,
            self.user_corrections,
        ):
            require_non_negative_int(count)


@dataclass(frozen=True)
class LocalSelectionTraceDTO:
    candidates_considered: int
    candidates_after_hard_filter: int
    candidates_rejected: int
    selected_count: int
    latency_ms: float
    token_budget_used: int
    token_budget_limit: int
    provider_invocations: int = 0


@dataclass(frozen=True)
class SkillVariantMergeRecord:
    """Durable SP4-4 ``skill_variant_merges`` row binding canonical diffs, lineage, and approval."""

    proposal_id: str
    owner_id: str
    group_id: str
    source_a_ref: SkillRef
    source_b_ref: SkillRef
    new_skill_id: str
    new_variant_id: str
    merged_ref_digest: str
    closure_resource_digests_json: str
    diff_vs_a: str
    diff_vs_b: str
    merged_lineage_json: str
    merged_resources_json: str
    proposal_digest: str
    status: str
    approval_id: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class SkillDormantStateRecord:
    """Durable SP4-4 ``skill_dormant_states`` row tracking 90-day inactivity and owner recovery."""

    owner_id: str
    group_id: str
    variant_key: str
    status: str
    last_activity_at: str
    marked_dormant_at: str | None
    recovered_at: str | None
    recovered_by: str | None
    updated_at: str


@dataclass(frozen=True)
class SkillDefaultProposalRecord:
    """Durable SP4-4 ``skill_default_proposals`` row recording section 19 threshold counts and approval."""

    proposal_id: str
    owner_id: str
    group_id: str
    current_default_variant: str | None
    current_default_ref: SkillRef | None
    candidate_variant: str
    candidate_ref: SkillRef
    candidate_closure_digests_json: str
    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    candidate_succeeded_count: int
    candidate_total_count: int
    default_succeeded_count: int
    default_total_count: int
    proposal_digest: str
    status: str
    approval_id: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class SkillDefaultMetricsSummary:
    """Aggregated SQLite telemetry for verified MCP ReadAcks, exclusions, and task success counts."""

    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    ignored_served_only_count: int
    ignored_local_file_count: int
    ignored_explicit_read_count: int
    candidate_succeeded_count: int
    candidate_total_count: int
    default_succeeded_count: int
    default_total_count: int


@dataclass(frozen=True)
class SkillPromotionGrantItemRecord:
    """One item inside an atomic policy-store ``skill_promotion_grants`` record."""

    item_order: int
    skill_id: str
    revision_epoch: int
    revision: int
    head_digest: str
    closure_digest: str
    expected_owner_head: SkillRef | None


@dataclass(frozen=True)
class SkillPromotionGrantRecord:
    """Policy v11 atomic promotion grant (``skill_promotion_grants`` + items)."""

    grant_id: str
    owner_id: str
    source_repo_id: str
    target_scope: str
    grant_action: str
    manifest_digest: str
    approval_id: str
    signer_id: str
    trust_generation: int
    restore_epoch: int
    status: str
    opened_at: str
    ended_at: str | None
    items: tuple[SkillPromotionGrantItemRecord, ...] = ()

