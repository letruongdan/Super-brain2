"""Port contracts and canonical frozen dataclasses for SP5 Stream B catalog inventory and import validation.

Pure stdlib + ``superbrain.core`` only: no filesystem I/O, no subprocesses, no script execution.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TypeVar

from superbrain.core._kernel_approval import ApprovalAction, RiskLevel
from superbrain.core._kernel_base import (
    ResourceDigest,
    is_strict_int,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core.canonical import canonical_digest, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.proposals import normalize_proposal_rel_path

CATALOG_SCHEMA_VERSION = 1
MAX_IMPORT_RESOURCES = 1024
MAX_SINGLE_RESOURCE_BYTES = 2 * 1024 * 1024
MAX_IMPORT_TOTAL_BYTES = 16 * 1024 * 1024

SCRIPT_EXTENSIONS: frozenset[str] = frozenset({
    ".py", ".pyw", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".psd1", ".bat", ".cmd", ".exe", ".dll",
    ".so", ".dylib", ".com", ".msi", ".vbs", ".vbe", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".rb",
    ".pl", ".php", ".jar", ".wasm", ".appimage",
})
EXECUTABLE_MAGIC_PREFIXES: tuple[bytes, ...] = (
    b"#!", b"MZ", b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\x00asm",
)

PERMISSIVE_SPDX_LICENSES: frozenset[str] = frozenset(
    {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense", "CC0-1.0", "CC-BY-4.0", "OFL-1.1"}
)
ATTRIBUTION_OR_NOTICE_LICENSES: frozenset[str] = frozenset(
    {"MIT", "ISC", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "CC-BY-4.0", "OFL-1.1"}
)
RESTRICTED_SPDX_LABELS: frozenset[str] = frozenset(
    {"CC-BY-NC-4.0", "CC-BY-NC-SA-4.0", "Proprietary", "All-Rights-Reserved"}
)
UNKNOWN_MARKERS: frozenset[str] = frozenset({"", "unknown", "unspecified", "none", "n/a", "null", "tbd"})

_ISO_UTC_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$")
_FORBIDDEN_SEGMENT_SET = frozenset({".git"})
_EnumT = TypeVar("_EnumT", bound=StrEnum)


class CatalogKind(StrEnum):
    AGENCY_AGENTS = "agency_agents"
    LOCAL_SKILLS = "local_skills"


class LicenseStatus(StrEnum):
    VERIFIED = "verified"
    INHERITED_PACK = "inherited_pack"
    CROSS_REFERENCED_UNVERIFIED = "cross_referenced_unverified"
    CONFLICTING = "conflicting"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class RightClassification(StrEnum):
    ALLOWED = "allowed"
    CONDITIONAL = "conditional"
    RESTRICTED = "restricted"
    DENIED = "denied"
    UNKNOWN_FAIL_CLOSED = "unknown_fail_closed"


class DecisionStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ImportStatus(StrEnum):
    ACCEPTED = "accepted"
    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"


class ScopeKind(StrEnum):
    PROJECT = "project"
    OWNER = "owner"
    PUBLIC = "public"


def _invalid(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def require_non_empty_text(value: object, *, max_len: int = 512) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= max_len) or "\x00" in value or not value.strip():
        raise _invalid()
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as err:
        raise _invalid("unpaired surrogate") from err
    return value


def is_unknown_marker(value: str) -> bool:
    return value.strip().casefold() in UNKNOWN_MARKERS


_HTTP_URL_RE = re.compile(
    r"\bhttps?://(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)(?::\d+)?"
    r"(?:[/?#](?:[A-Za-z0-9._~:/?#@!$&*+,;=%-]|\([A-Za-z0-9._~:/?#@!$&*+,;=%-]*\))*)?",
    re.IGNORECASE,
)
_HOST_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[/\\]|\bfile://|//|\\[^\s<>\"'`()\[\]{}]"
    r"|(?<![\w.+%-])/[^\s/<>\"'`()\[\]{}]+|^\s*/\s+\S"
    r"|(?:^|[\"'`<(\[{,;:|])/\s+[^\r\n/]*\S/[^\s<>\"'`()\[\]{}]",
    re.IGNORECASE,
)


def contains_host_path(value: str) -> bool:
    """Return True when ``value`` contains a local OS path, UNC share, or ``file://`` URI."""
    return bool(_HOST_PATH_RE.search(_HTTP_URL_RE.sub(" ", value)))


def _require_enum(raw: object, enum_cls: type[_EnumT]) -> _EnumT:
    if not isinstance(raw, str):
        raise _invalid()
    try:
        return enum_cls(raw)
    except ValueError as err:
        raise _invalid() from err


def require_str_tuple(raw: object, *, max_len: int = 512) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        raise _invalid()
    for item in raw:
        require_non_empty_text(item, max_len=max_len)
    return tuple(raw)


def require_bool(val: object) -> bool:
    if type(val) is not bool:
        raise _invalid()
    return val


def parse_iso_utc(value: object) -> datetime:
    if not isinstance(value, str) or _ISO_UTC_RE.fullmatch(value) is None:
        raise _invalid("invalid UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as err:
        raise _invalid("invalid UTC timestamp") from err
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _invalid("invalid UTC timestamp")
    return parsed.astimezone(UTC)


def normalize_bundle_rel_path(rel_path: str) -> str:
    norm = normalize_proposal_rel_path(rel_path)
    if len(norm) > 256:
        raise _invalid("resource path exceeds 256 characters")
    if any(seg.casefold() in _FORBIDDEN_SEGMENT_SET for seg in norm.split("/")):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe resource path")
    return norm


def compute_skill_bundle_digest(resources: Sequence[ResourceDigest]) -> str:
    ordered = sorted(resources, key=lambda r: r.name)
    manifest: dict[str, JsonValue] = {"resources": [r.to_dict() for r in ordered]}
    return canonical_digest("skill_bundle", manifest)


@dataclass(frozen=True)
class SkillRef:
    """Immutable full skill reference ``(skill_id, revision_epoch, revision, digest)`` (§8.8, §11.3)."""

    skill_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        require_opaque_id(self.skill_id, label="skill_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "skill_id": self.skill_id, "revision_epoch": self.revision_epoch,
            "revision": self.revision, "digest": self.digest,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> SkillRef:
        if not isinstance(raw, Mapping) or set(raw) != {"skill_id", "revision_epoch", "revision", "digest"}:
            raise _invalid()
        return cls(
            skill_id=require_opaque_id(raw["skill_id"]),
            revision_epoch=require_non_negative_int(raw["revision_epoch"]),
            revision=require_positive_int(raw["revision"]),
            digest=require_sha256_digest(raw["digest"]),
        )


@dataclass(frozen=True)
class ImportTargetScope:
    """Target scope binding for catalog import and activation (§8.7, §8.11)."""

    owner_id: str
    scope: ScopeKind
    repo_id: str | None = None
    target_registry: str | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.owner_id, label="owner_id")
        if not isinstance(self.scope, ScopeKind):
            raise _invalid()
        if self.scope is ScopeKind.PROJECT:
            require_opaque_id(self.repo_id, label="repo_id")
            if self.target_registry is not None:
                raise _invalid("project scope forbids target_registry")
        elif self.scope is ScopeKind.OWNER:
            if self.repo_id is not None or self.target_registry is not None:
                raise _invalid("owner scope forbids repo_id or target_registry")
        else:
            if self.repo_id is not None:
                raise _invalid("public scope forbids repo_id")
            require_opaque_id(self.target_registry, label="target_registry")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "owner_id": self.owner_id, "scope": self.scope.value,
            "repo_id": self.repo_id, "target_registry": self.target_registry,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> ImportTargetScope:
        if not isinstance(raw, Mapping) or not ({"owner_id", "scope"} <= set(raw)):
            raise _invalid()
        if set(raw) - {"owner_id", "scope", "repo_id", "target_registry"}:
            raise _invalid()
        repo_id = raw.get("repo_id")
        target_reg = raw.get("target_registry")
        if (repo_id is not None and not isinstance(repo_id, str)) or (
            target_reg is not None and not isinstance(target_reg, str)
        ):
            raise _invalid()
        return cls(
            owner_id=require_opaque_id(raw["owner_id"]),
            scope=_require_enum(raw["scope"], ScopeKind),
            repo_id=repo_id,
            target_registry=target_reg,
        )


@dataclass(frozen=True)
class LicenseInfo:
    """License evidence and classification metadata for a skill or bundled resource."""

    spdx_or_label: str
    status: LicenseStatus
    evidence_sources: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    obligations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_non_empty_text(self.spdx_or_label, max_len=256)
        if not isinstance(self.status, LicenseStatus):
            raise _invalid()
        for seq in (self.evidence_sources, self.conflicts, self.obligations):
            if not isinstance(seq, tuple):
                raise _invalid()
            require_str_tuple(seq, max_len=256)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "spdx_or_label": self.spdx_or_label, "status": self.status.value,
            "evidence_sources": list(self.evidence_sources),
            "conflicts": list(self.conflicts), "obligations": list(self.obligations),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> LicenseInfo:
        if not isinstance(raw, Mapping) or not ({"spdx_or_label", "status"} <= set(raw)):
            raise _invalid()
        if set(raw) - {"spdx_or_label", "status", "evidence_sources", "conflicts", "obligations"}:
            raise _invalid()
        return cls(
            spdx_or_label=require_non_empty_text(raw["spdx_or_label"], max_len=256),
            status=_require_enum(raw["status"], LicenseStatus),
            evidence_sources=require_str_tuple(raw.get("evidence_sources", []), max_len=256),
            conflicts=require_str_tuple(raw.get("conflicts", []), max_len=256),
            obligations=require_str_tuple(raw.get("obligations", []), max_len=256),
        )


@dataclass(frozen=True)
class ProvenanceRecord:
    """Server-verified origin and provenance record for an imported catalog item (§14.1)."""

    portable_source_id: str
    source_category: str
    origin_ref: str
    upstream_verified: bool
    acquired_at: str
    server_assigned_source: str = "third_party_catalog"

    def __post_init__(self) -> None:
        require_non_empty_text(self.portable_source_id, max_len=256)
        require_non_empty_text(self.source_category, max_len=64)
        require_non_empty_text(self.origin_ref, max_len=256)
        if is_unknown_marker(self.portable_source_id) or is_unknown_marker(self.source_category):
            raise _invalid("unknown provenance source metadata")
        if any(contains_host_path(v) for v in (self.portable_source_id, self.source_category, self.origin_ref)):
            raise BrainError(ErrorCode.UNSAFE_PATH, "host path not allowed in portable provenance")
        require_bool(self.upstream_verified)
        if self.upstream_verified and is_unknown_marker(self.origin_ref):
            raise _invalid("upstream_verified provenance requires known origin_ref")
        parse_iso_utc(self.acquired_at)
        if self.server_assigned_source != "third_party_catalog":
            raise _invalid("server_assigned_source must be third_party_catalog")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "portable_source_id": self.portable_source_id, "source_category": self.source_category,
            "origin_ref": self.origin_ref, "upstream_verified": self.upstream_verified,
            "acquired_at": self.acquired_at, "server_assigned_source": self.server_assigned_source,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> ProvenanceRecord:
        req = {"portable_source_id", "source_category", "origin_ref", "upstream_verified", "acquired_at"}
        if not isinstance(raw, Mapping) or not (req <= set(raw)) or (set(raw) - (req | {"server_assigned_source"})):
            raise _invalid()
        src = raw.get("server_assigned_source", "third_party_catalog")
        if not isinstance(src, str):
            raise _invalid()
        return cls(
            portable_source_id=require_non_empty_text(raw["portable_source_id"], max_len=256),
            source_category=require_non_empty_text(raw["source_category"], max_len=64),
            origin_ref=require_non_empty_text(raw["origin_ref"], max_len=256),
            upstream_verified=require_bool(raw["upstream_verified"]),
            acquired_at=require_non_empty_text(raw["acquired_at"], max_len=64),
            server_assigned_source=src,
        )


@dataclass(frozen=True)
class BundledResourceSpec:
    """Inert metadata and SHA-256 digest of one bundled file inside a catalog skill."""

    rel_path: str
    sha256: str
    byte_size: int
    license_info: LicenseInfo
    is_script: bool = False
    is_executable: bool = False
    command_reference: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "rel_path", normalize_bundle_rel_path(self.rel_path))
        require_sha256_digest(self.sha256)
        require_non_negative_int(self.byte_size)
        if not isinstance(self.license_info, LicenseInfo):
            raise _invalid()
        lic_vals = (
            self.rel_path,
            self.license_info.spdx_or_label,
            *self.license_info.evidence_sources,
            *self.license_info.conflicts,
            *self.license_info.obligations,
        )
        if any(contains_host_path(val) for val in lic_vals):
            raise _invalid("host path prohibited in bundled resource metadata")
        for flag in (self.is_script, self.is_executable, self.command_reference):
            require_bool(flag)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "rel_path": self.rel_path, "sha256": self.sha256, "byte_size": self.byte_size,
            "license_info": self.license_info.to_dict(), "is_script": self.is_script,
            "is_executable": self.is_executable, "command_reference": self.command_reference,
        }


@dataclass(frozen=True)
class ImportResourcePayload:
    """In-memory inert resource payload for import validation; ``raw_bytes`` is never executed or logged."""

    rel_path: str
    raw_bytes: bytes
    license_info: LicenseInfo
    claimed_sha256: str | None = None
    declared_executable: bool = False
    command_reference: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "rel_path", normalize_bundle_rel_path(self.rel_path))
        if type(self.raw_bytes) is not bytes or not isinstance(self.license_info, LicenseInfo):
            raise _invalid("resource raw_bytes must be exact bytes")
        if self.claimed_sha256 is not None:
            require_sha256_digest(self.claimed_sha256)
        require_bool(self.declared_executable)
        require_bool(self.command_reference)

    def actual_digest(self) -> str:
        return digest_bytes(self.raw_bytes)


@dataclass(frozen=True)
class ImportApproval:
    """Full approval scope ``(skill_ref, revision, all_resource_digests, target_scope)`` for catalog import."""

    approval_id: str
    action: ApprovalAction
    skill_ref: SkillRef
    revision: int
    all_resource_digests: tuple[ResourceDigest, ...]
    target_scope: ImportTargetScope
    risk_level: RiskLevel
    trust_generation: int
    expires_at: str

    def __post_init__(self) -> None:
        require_opaque_id(self.approval_id, label="approval_id")
        if not isinstance(self.action, ApprovalAction) or not isinstance(self.skill_ref, SkillRef):
            raise _invalid()
        require_positive_int(self.revision)
        if self.revision != self.skill_ref.revision:
            raise _invalid("approval revision must match skill_ref.revision")
        if not isinstance(self.all_resource_digests, tuple) or not self.all_resource_digests:
            raise _invalid()
        if len(self.all_resource_digests) > MAX_IMPORT_RESOURCES:
            raise _invalid("approval resource digests exceed limit")
        normed: list[ResourceDigest] = []
        seen: set[str] = set()
        for rd in self.all_resource_digests:
            if not isinstance(rd, ResourceDigest):
                raise _invalid()
            norm_name = normalize_bundle_rel_path(rd.name)
            folded = norm_name.casefold()
            if folded in seen:
                raise _invalid("duplicate resource digest name")
            seen.add(folded)
            normed.append(ResourceDigest(name=norm_name, digest=rd.digest))
        object.__setattr__(self, "all_resource_digests", tuple(sorted(normed, key=lambda r: r.name)))
        if not isinstance(self.target_scope, ImportTargetScope) or not isinstance(self.risk_level, RiskLevel):
            raise _invalid()
        require_positive_int(self.trust_generation)
        parse_iso_utc(self.expires_at)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "approval_id": self.approval_id, "action": self.action.value,
            "skill_ref": self.skill_ref.to_dict(), "revision": self.revision,
            "all_resource_digests": [d.to_dict() for d in self.all_resource_digests],
            "target_scope": self.target_scope.to_dict(), "risk_level": self.risk_level.value,
            "trust_generation": self.trust_generation, "expires_at": self.expires_at,
        }


@dataclass(frozen=True)
class CatalogPolicySnapshot:
    """Current policy-store security state checked before accepting any catalog import."""

    trust_generation: int
    quarantined_digests: frozenset[str] = frozenset()
    revoked_digests: frozenset[str] = frozenset()
    allow_internal_restricted: bool = False

    def __post_init__(self) -> None:
        require_positive_int(self.trust_generation)
        for vals in (self.quarantined_digests, self.revoked_digests):
            if not isinstance(vals, frozenset):
                raise _invalid()
            for digest in vals:
                require_sha256_digest(digest)
        require_bool(self.allow_internal_restricted)


@dataclass(frozen=True)
class ImportCandidate:
    """Complete candidate payload submitted to ``validate_import_candidate``."""

    skill_ref: SkillRef
    skill_license: LicenseInfo
    provenance: ProvenanceRecord | None
    target_scope: ImportTargetScope
    resources: tuple[ImportResourcePayload, ...]
    expected_resource_names: tuple[str, ...] = ()
    client_risk_hint: str | None = None
    has_indirect_command_refs: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.skill_ref, SkillRef) or not isinstance(self.skill_license, LicenseInfo):
            raise _invalid()
        if self.provenance is not None and not isinstance(self.provenance, ProvenanceRecord):
            raise _invalid()
        if not isinstance(self.target_scope, ImportTargetScope):
            raise _invalid()
        if not isinstance(self.resources, tuple) or not all(
            isinstance(r, ImportResourcePayload) for r in self.resources
        ):
            raise _invalid()
        if not isinstance(self.expected_resource_names, tuple):
            raise _invalid()
        for name in self.expected_resource_names:
            normalize_bundle_rel_path(name)
        if self.client_risk_hint is not None and not isinstance(self.client_risk_hint, str):
            raise _invalid()
        require_bool(self.has_indirect_command_refs)


@dataclass(frozen=True)
class ImportValidationResult:
    """Deterministic validation result for a catalog import candidate (no raw bytes or secrets)."""

    schema_version: int
    status: ImportStatus
    skill_ref: SkillRef
    target_scope: ImportTargetScope
    risk_level: RiskLevel
    has_scripts_or_executables: bool
    treated_as_inert_data: bool
    executed: bool
    internal_import_right: RightClassification
    redistribution_right: RightClassification
    reason_codes: tuple[str, ...]
    missing_evidence_gaps: tuple[str, ...]
    resource_closure: tuple[ResourceDigest, ...]
    required_approval_action: ApprovalAction | None
    provenance_verified: bool

    def __post_init__(self) -> None:
        if not is_strict_int(self.schema_version) or self.schema_version != CATALOG_SCHEMA_VERSION:
            raise _invalid()
        if not isinstance(self.status, ImportStatus) or not isinstance(self.risk_level, RiskLevel):
            raise _invalid()
        if not isinstance(self.skill_ref, SkillRef) or not isinstance(self.target_scope, ImportTargetScope):
            raise _invalid()
        require_bool(self.has_scripts_or_executables)
        require_bool(self.provenance_verified)
        if self.executed is not False or self.treated_as_inert_data is not True:
            raise _invalid("scripts must always be inert data and never executed")
        if not isinstance(self.internal_import_right, RightClassification) or not isinstance(
            self.redistribution_right, RightClassification
        ):
            raise _invalid()
        if not isinstance(self.reason_codes, tuple) or not isinstance(self.missing_evidence_gaps, tuple):
            raise _invalid()
        require_str_tuple(self.reason_codes, max_len=128)
        require_str_tuple(self.missing_evidence_gaps, max_len=128)
        if not isinstance(self.resource_closure, tuple) or not all(
            isinstance(r, ResourceDigest) for r in self.resource_closure
        ):
            raise _invalid()
        if self.required_approval_action is not None and not isinstance(self.required_approval_action, ApprovalAction):
            raise _invalid()

    def to_dict(self) -> dict[str, JsonValue]:
        req_action = None if self.required_approval_action is None else self.required_approval_action.value
        return {
            "schema_version": self.schema_version, "status": self.status.value,
            "skill_ref": self.skill_ref.to_dict(), "target_scope": self.target_scope.to_dict(),
            "risk_level": self.risk_level.value, "has_scripts_or_executables": self.has_scripts_or_executables,
            "treated_as_inert_data": self.treated_as_inert_data, "executed": self.executed,
            "internal_import_right": self.internal_import_right.value, "provenance_verified": self.provenance_verified,
            "redistribution_right": self.redistribution_right.value, "required_approval_action": req_action,
            "reason_codes": list(self.reason_codes), "missing_evidence_gaps": list(self.missing_evidence_gaps),
            "resource_closure": [r.to_dict() for r in self.resource_closure],
        }


__all__ = [
    "ATTRIBUTION_OR_NOTICE_LICENSES", "CATALOG_SCHEMA_VERSION", "EXECUTABLE_MAGIC_PREFIXES", "MAX_IMPORT_RESOURCES",
    "MAX_IMPORT_TOTAL_BYTES", "MAX_SINGLE_RESOURCE_BYTES", "PERMISSIVE_SPDX_LICENSES", "RESTRICTED_SPDX_LABELS",
    "SCRIPT_EXTENSIONS", "UNKNOWN_MARKERS", "BundledResourceSpec", "CatalogKind", "CatalogPolicySnapshot",
    "DecisionStatus", "ImportApproval", "ImportCandidate", "ImportResourcePayload", "ImportStatus",
    "ImportTargetScope", "ImportValidationResult", "LicenseInfo", "LicenseStatus", "ProvenanceRecord",
    "RightClassification", "ScopeKind", "SkillRef", "compute_skill_bundle_digest", "contains_host_path",
    "is_unknown_marker", "normalize_bundle_rel_path", "parse_iso_utc", "require_bool", "require_non_empty_text",
    "require_str_tuple",
]
