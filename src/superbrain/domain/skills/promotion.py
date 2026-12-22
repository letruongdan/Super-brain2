"""Pure SP4-4 promotion manifests, variant merge math, section 19 thresholds & approval builders."""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalMessage,
    RecoveryScope,
    RiskResource,
    classify_proposal_risk,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_skills import SkillRef, SkillScope, validate_resource_relpath
from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.skills._promotion_thresholds import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_DISTINCT_REPOS,
    DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO,
    DEFAULT_MIN_READ_ACKS,
    DefaultSwitchEvaluation,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    build_default_switch_approval_message,
    evaluate_threshold_reason,
    is_idle_for_dormant,
    is_success_rate_non_inferior,
    require_strict_positive_int,
)

PROMOTION_MANIFEST_SCHEMA_VERSION = 1


class PromotionResourceLike(Protocol):
    """Minimal skill resource shape required by promotion domain rules."""

    @property
    def name(self) -> str: ...

    @property
    def content(self) -> bytes: ...

    @property
    def executable(self) -> bool: ...

    @property
    def command_reference(self) -> bool: ...


@dataclass(frozen=True)
class ManifestFieldSpec:
    """Documents whether a promotion manifest field is spec-locked or pending section 19 sign-off."""

    field_name: str
    classification: Literal["spec_locked", "pending_§19"]
    basis: str


MANIFEST_FIELD_TAGS: dict[str, ManifestFieldSpec] = {
    "schema_version": ManifestFieldSpec(
        "schema_version",
        "pending_§19",
        "SP4-0 §3 #5 proposed canonical manifest schema_version=1",
    ),
    "store_id": ManifestFieldSpec("store_id", "spec_locked", "§11.3 ApprovalMessage.store_id"),
    "owner_id": ManifestFieldSpec("owner_id", "spec_locked", "§8.7 & §11.3 ApprovalMessage.owner_id"),
    "source_repo_id": ManifestFieldSpec(
        "source_repo_id",
        "pending_§19",
        "SP4-0 §3 #5 proposed single source_repo_id binding per batch",
    ),
    "target_scope": ManifestFieldSpec("target_scope", "spec_locked", "§8.7 promotion target_scope='owner'"),
    "items": ManifestFieldSpec(
        "items",
        "spec_locked",
        "§8.7 batch subject of full SkillRefs (canonical sort order is pending_§19)",
    ),
    "item.skill_ref": ManifestFieldSpec(
        "item.skill_ref",
        "spec_locked",
        "§8.7 & §8.8 full (skill_id, revision_epoch, revision, digest)",
    ),
    "item.group_id": ManifestFieldSpec(
        "item.group_id",
        "spec_locked",
        "§8.8 head key (group, variant, scope, repo)",
    ),
    "item.variant_id": ManifestFieldSpec(
        "item.variant_id",
        "spec_locked",
        "§8.8 head key (group, variant, scope, repo)",
    ),
    "item.closure_resource_digests": ManifestFieldSpec(
        "item.closure_resource_digests",
        "spec_locked",
        "§11.3 digest of full accompanying resource closure",
    ),
    "item.expected_owner_head_ref": ManifestFieldSpec(
        "item.expected_owner_head_ref",
        "pending_§19",
        "SP4-0 §3 #5 proposed optimistic concurrency precondition on owner head",
    ),
    "envelope.action": ManifestFieldSpec(
        "envelope.action",
        "spec_locked",
        "§11.3 ApprovalAction.SKILL_PROMOTE (shared by batch/default/merge until dedicated sub-actions lock in §19)",
    ),
    "envelope.risk_level": ManifestFieldSpec(
        "envelope.risk_level",
        "spec_locked",
        "§11.3 server-classified risk (low for plain-text c6)",
    ),
    "envelope.risk_policy_version": ManifestFieldSpec(
        "envelope.risk_policy_version",
        "spec_locked",
        "§11.3 ApprovalMessage.risk_policy_version",
    ),
    "envelope.subject_revision": ManifestFieldSpec(
        "envelope.subject_revision",
        "spec_locked",
        "§11.3 ApprovalMessage.subject_revision",
    ),
    "envelope.trust_generation": ManifestFieldSpec(
        "envelope.trust_generation",
        "spec_locked",
        "§11.3 ApprovalMessage.trust_generation",
    ),
    "envelope.nonce": ManifestFieldSpec("envelope.nonce", "spec_locked", "§11.3 server-issued single-use nonce"),
    "envelope.expires_at": ManifestFieldSpec("envelope.expires_at", "spec_locked", "§11.3 approval expiry"),
}


def validate_promotion_resource_name(name: object) -> str:
    """Validate a skill promotion closure resource name (``SKILL.md`` or SP3 POSIX relpath)."""
    if not isinstance(name, str) or not name:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource name")
    if name == "SKILL.md":
        return name
    try:
        return validate_resource_relpath(name)
    except BrainError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource name") from err


@dataclass(frozen=True)
class PromotionSkillResource:
    """One named resource file inside a skill promotion closure."""

    name: str
    content: bytes
    executable: bool = False
    command_reference: bool = False

    def __post_init__(self) -> None:
        validate_promotion_resource_name(self.name)
        if not isinstance(self.content, bytes):
            raise BrainError(ErrorCode.INVALID_INPUT, "resource content must be bytes")

    @property
    def digest(self) -> str:
        return digest_bytes(self.content)

    def to_resource_digest(self) -> ResourceDigest:
        return ResourceDigest(name=self.name, digest=self.digest)


def canonical_digest(kind: str, manifest: Mapping[str, JsonValue]) -> str:
    """Compute canonical SHA-256 digest over ``{kind, manifest}`` rejecting floats."""
    if not isinstance(kind, str) or not isinstance(manifest, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid kind or manifest")
    payload: dict[str, JsonValue] = {"kind": kind, "manifest": dict(manifest)}
    validate_json(payload, reject_floats=True)
    return digest_bytes(canonical_json(payload))


def compute_skill_closure_digests(resources: Sequence[PromotionResourceLike]) -> tuple[ResourceDigest, ...]:
    """Return sorted ``ResourceDigest`` pairs covering every file in ``resources``."""
    seen: set[str] = set()
    digests: list[ResourceDigest] = []
    for res in resources:
        name = validate_promotion_resource_name(res.name)
        if name in seen:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource name")
        seen.add(name)
        digests.append(ResourceDigest(name=name, digest=digest_bytes(res.content)))
    return tuple(sorted(digests, key=lambda d: d.name))


def compute_skill_version_digest(skill_id: str, resources: Sequence[PromotionResourceLike]) -> str:
    """Return deterministic digest for ``(skill_id, closure_digests)``."""
    return canonical_digest(
        "skill_version",
        {
            "skill_id": skill_id,
            "resources": [d.to_dict() for d in compute_skill_closure_digests(resources)],
        },
    )


def skill_ref_digest(ref: SkillRef) -> str:
    """Return deterministic SHA-256 digest of a full ``SkillRef``."""
    return canonical_digest("skill_ref", ref.to_dict())


def lineage_to_json(lineage: frozenset[tuple[str, str]] | Sequence[tuple[str, str]]) -> list[JsonValue]:
    """Serialize ``(source_kind, source_id)`` lineage pairs deterministically."""
    pairs = sorted((str(k), str(v)) for k, v in lineage)
    return [{"kind": k, "id": v} for k, v in pairs]


def promotion_risk_resources(
    resources: Sequence[PromotionResourceLike], *, scripted: bool = False
) -> tuple[RiskResource, ...]:
    """Classify skill closure risk resources (HIGH for scripted/executable/command_reference, LOW ``c6``)."""
    if scripted or any(r.executable or r.command_reference for r in resources):
        return (RiskResource("c1"), RiskResource("c6"))
    return (RiskResource("c6"),)


@dataclass(frozen=True)
class CanonicalPromotionItem:
    """One skill promotion entry bound to exact source ref, closure digests, and expected owner head."""

    skill_ref: SkillRef
    group_id: str
    variant_id: str
    closure_resource_digests: tuple[ResourceDigest, ...]
    expected_owner_head_ref: SkillRef | None

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.skill_ref.skill_id, self.skill_ref.revision_epoch, self.skill_ref.revision, self.skill_ref.digest)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "skill_ref": self.skill_ref.to_dict(),
            "group_id": self.group_id,
            "variant_id": self.variant_id,
            "closure_resource_digests": [d.to_dict() for d in self.closure_resource_digests],
            "expected_owner_head_ref": (
                None if self.expected_owner_head_ref is None else self.expected_owner_head_ref.to_dict()
            ),
        }


@dataclass(frozen=True)
class CanonicalPromotionManifest:
    """Immutable canonical batch manifest signed by ``ApprovalAction.SKILL_PROMOTE``."""

    schema_version: int
    store_id: str
    owner_id: str
    source_repo_id: str
    target_scope: Literal["owner"] | SkillScope
    items: tuple[CanonicalPromotionItem, ...]

    def manifest_digest(self) -> str:
        scope_val = self.target_scope.value if isinstance(self.target_scope, SkillScope) else self.target_scope
        payload: dict[str, JsonValue] = {
            "schema_version": self.schema_version,
            "store_id": self.store_id,
            "owner_id": self.owner_id,
            "source_repo_id": self.source_repo_id,
            "target_scope": scope_val,
            "items": [item.to_dict() for item in sorted(self.items, key=lambda i: i.sort_key())],
        }
        return canonical_digest("skill_promotion_manifest", payload)


def build_batch_promotion_manifest(
    *,
    store_id: str,
    owner_id: str,
    source_repo_id: str,
    entries: Sequence[tuple[SkillRef, str, str, Sequence[PromotionResourceLike], SkillRef | None]],
    schema_version: int = PROMOTION_MANIFEST_SCHEMA_VERSION,
    target_scope: Literal["owner"] | SkillScope = "owner",
) -> CanonicalPromotionManifest:
    """Construct canonically ordered ``CanonicalPromotionManifest`` from source skill closures."""
    items = tuple(
        sorted(
            (
                CanonicalPromotionItem(
                    skill_ref=ref,
                    group_id=group_id,
                    variant_id=variant_id,
                    closure_resource_digests=compute_skill_closure_digests(resources),
                    expected_owner_head_ref=expected_head,
                )
                for ref, group_id, variant_id, resources, expected_head in entries
            ),
            key=lambda i: i.sort_key(),
        )
    )
    return CanonicalPromotionManifest(
        schema_version=schema_version,
        store_id=store_id,
        owner_id=owner_id,
        source_repo_id=source_repo_id,
        target_scope=target_scope,
        items=items,
    )


def build_promotion_approval_message(
    manifest: CanonicalPromotionManifest,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_resources: Sequence[RiskResource] = (RiskResource("c6"),),
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    """Build exact ``ApprovalMessage`` binding all batch item SkillRefs and resource digests."""
    digest = manifest.manifest_digest()
    flattened: list[ResourceDigest] = [ResourceDigest("manifest", digest)]
    for idx, item in enumerate(manifest.items):
        flattened.append(ResourceDigest(f"item:{idx}:skill_ref", skill_ref_digest(item.skill_ref)))
        for res in item.closure_resource_digests:
            flattened.append(ResourceDigest(f"item:{idx}:res:{res.name}", res.digest))
    return ApprovalMessage(
        store_id=manifest.store_id,
        owner_id=manifest.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(flattened, key=lambda d: d.name)),
        target_files=(),
        risk_level=classify_proposal_risk(risk_resources),
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


def compute_resource_diff(
    source_resources: Sequence[PromotionResourceLike],
    merged_resources: Sequence[PromotionResourceLike],
    *,
    label: str,
) -> str:
    """Render deterministic unified diff comparing ``source_resources`` against ``merged_resources``."""
    src_map = {r.name: r.content.decode("utf-8", errors="replace").splitlines(keepends=True) for r in source_resources}
    mrg_map = {r.name: r.content.decode("utf-8", errors="replace").splitlines(keepends=True) for r in merged_resources}
    names = sorted(set(src_map) | set(mrg_map))
    chunks: list[str] = []
    for name in names:
        chunks.extend(
            difflib.unified_diff(
                src_map.get(name, []),
                mrg_map.get(name, []),
                fromfile=f"{label}/{name}",
                tofile=f"merged/{name}",
            )
        )
    return "".join(chunks)


@dataclass(frozen=True)
class VariantMergeProposal:
    """Pending or decided merge proposal combining two owner variants cleanly."""

    proposal_id: str
    owner_id: str
    group_id: str
    source_variant_a: SkillRef
    source_variant_b: SkillRef
    new_skill_id: str
    new_variant_id: str
    merged_resources: tuple[PromotionSkillResource, ...]
    merged_ref_digest: str
    closure_resource_digests: tuple[ResourceDigest, ...]
    diff_vs_a: str
    diff_vs_b: str
    merged_lineage: frozenset[tuple[str, str]]
    status: Literal["pending_review", "approved", "rejected"] = "pending_review"

    def proposal_digest(self) -> str:
        return canonical_digest(
            "skill_variant_merge",
            {
                "proposal_id": self.proposal_id,
                "owner_id": self.owner_id,
                "group_id": self.group_id,
                "source_variant_a": self.source_variant_a.to_dict(),
                "source_variant_b": self.source_variant_b.to_dict(),
                "new_skill_id": self.new_skill_id,
                "new_variant_id": self.new_variant_id,
                "merged_ref_digest": self.merged_ref_digest,
                "closure_resource_digests": [d.to_dict() for d in self.closure_resource_digests],
                "merged_lineage": lineage_to_json(self.merged_lineage),
            },
        )


def build_variant_merge_approval_message(
    store_id: str,
    proposal: VariantMergeProposal,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_resources: Sequence[RiskResource] = (RiskResource("c6"),),
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    """Build exact ``ApprovalMessage`` binding source refs, merged digest, and closure digests."""
    digest = proposal.proposal_digest()
    res_digests: list[ResourceDigest] = [
        ResourceDigest("merge_proposal", digest),
        ResourceDigest("source_a_ref", skill_ref_digest(proposal.source_variant_a)),
        ResourceDigest("source_b_ref", skill_ref_digest(proposal.source_variant_b)),
        ResourceDigest("merged_skill", proposal.merged_ref_digest),
    ]
    for res in proposal.closure_resource_digests:
        res_digests.append(ResourceDigest(f"merged:res:{res.name}", res.digest))
    return ApprovalMessage(
        store_id=store_id,
        owner_id=proposal.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(res_digests, key=lambda d: d.name)),
        target_files=(),
        risk_level=classify_proposal_risk(risk_resources),
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


__all__ = [
    "DEFAULT_DORMANT_IDLE_DAYS",
    "DEFAULT_MIN_DISTINCT_REPOS",
    "DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO",
    "DEFAULT_MIN_READ_ACKS",
    "MANIFEST_FIELD_TAGS",
    "PROMOTION_MANIFEST_SCHEMA_VERSION",
    "CanonicalPromotionItem",
    "CanonicalPromotionManifest",
    "DefaultSwitchEvaluation",
    "DefaultSwitchProposal",
    "DefaultThresholdConfig",
    "DormantThresholdConfig",
    "ManifestFieldSpec",
    "PromotionResourceLike",
    "PromotionSkillResource",
    "VariantMergeProposal",
    "build_batch_promotion_manifest",
    "build_default_switch_approval_message",
    "build_promotion_approval_message",
    "build_variant_merge_approval_message",
    "canonical_digest",
    "compute_resource_diff",
    "compute_skill_closure_digests",
    "compute_skill_version_digest",
    "evaluate_threshold_reason",
    "is_idle_for_dormant",
    "is_success_rate_non_inferior",
    "lineage_to_json",
    "promotion_risk_resources",
    "require_strict_positive_int",
    "skill_ref_digest",
    "validate_promotion_resource_name",
]
