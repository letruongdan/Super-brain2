"""Domain models, public IDs, and rights-matrix types for public skill bundles (spec §§8.7, 11.3, 14.2, 18 O1)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from superbrain.core._kernel_base import (
    LineageRef,
    LineageSet,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.proposals import assert_not_skill_or_internal_target, normalize_proposal_rel_path
from superbrain.domain.improvement.public_bundle._guards import (
    no_surrogates,
    require_schema_version,
    revalidate_all,
    validate_export_intent_state_closure,
)

SPEC_PATH = "docs/superpowers/specs/2026-10-30-super-brain2-system-design.md"
SPEC_SHA256 = "46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344"
BASE_COMMIT = "ea38307d415a539d7c2194e62f6ecb25585cb760"
PUBLIC_MANIFEST_VERSION = "superbrain-public-bundle-manifest-v1"
PUBLIC_SKILL_FORMAT = "superbrain-public-skill-v1"
PUBLIC_ARCHIVE_VERSION = "superbrain-public-bundle-archive-v1"
POLICY_SCHEMA_VERSION = LOCK_SCHEMA_VERSION = EXPORT_INTENT_SCHEMA_VERSION = 2
MAX_BUNDLE_SKILLS, MAX_SKILL_RESOURCES, MAX_RESOURCE_BYTES = 256, 256, 1024 * 1024
_PUBLIC_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SPDX_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]{0,63}$")
_DESTINATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,255}$")
_ATTRIBUTION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .,_:/()-]{0,127}$")
_VIRTUAL_TARGET_ROOT = "/public-bundle"

class SkillScope(StrEnum):
    """Visibility scope of a skill revision (spec §8.7)."""
    PROJECT, OWNER, PUBLIC = "project", "owner", "public"
class SkillLifecycleState(StrEnum):
    """Lifecycle status of an internal skill revision (spec §§8.6-8.8)."""
    ACTIVE, PENDING_APPROVAL, REJECTED = "active", "pending_approval", "rejected"
    DORMANT, REVOKED, QUARANTINED = "dormant", "revoked", "quarantined"
class ResourceOrigin(StrEnum):
    """Verified provenance category for a skill resource."""
    OWNER_AUTHORED, THIRD_PARTY_CATALOG = "owner_authored", "third_party_catalog"
    LOCAL_IMPORT, UNKNOWN = "local_import", "unknown"
class RightsStatus(StrEnum):
    """Distribution-rights verification state per resource (spec §8.7, O1/O6)."""
    VERIFIED, UNVERIFIED, DISALLOWED, REVOKED = "verified", "unverified", "disallowed", "revoked"
class O1DecisionStatus(StrEnum):
    """Open policy decision O1 status for project and public bundle licensing (spec §18)."""
    UNRESOLVED, FIXTURE_PROVISIONAL, OWNER_APPROVED = "unresolved", "fixture_provisional", "owner_approved"
class ExportIntentStatus(StrEnum):
    """Durable write-ahead status of a public bundle export intent in policy store (spec §8.7)."""
    MAYBE_EXPORTED, EXPORTED, UNEMITTED_WITHDRAWN = "maybe_exported", "exported", "unemitted_withdrawn"
class RevocationReasonCode(StrEnum):
    """Static public-safe revocation reason codes; never carries internal IDs or exception text."""
    OWNER_REVOKED, SOURCE_QUARANTINED = "owner_revoked", "source_quarantined"
    COMPONENT_RESOURCE_QUARANTINED = "component_resource_quarantined"
    DISTRIBUTION_RIGHTS_REVOKED = "distribution_rights_revoked"
    MAYBE_EXPORTED_WITHDRAWN = "maybe_exported_withdrawn"
class RejectCode(StrEnum):
    """Fail-closed rejection codes for public bundle preparation, approval, and publish."""
    RECONCILIATION_REQUIRED, O1_LICENSE_UNRESOLVED = "reconciliation_required", "o1_license_unresolved"
    INVALID_SCOPE, INELIGIBLE_LIFECYCLE = "invalid_scope", "ineligible_lifecycle"
    SKILL_REVOKED, SKILL_QUARANTINED = "skill_revoked", "skill_quarantined"
    RESOURCE_QUARANTINED, PROVENANCE_UNKNOWN = "resource_quarantined", "provenance_unknown"
    RIGHTS_UNVERIFIED, RIGHTS_DISALLOWED = "rights_unverified", "rights_disallowed"
    LICENSE_INCOMPATIBLE, LINEAGE_UNKNOWN = "license_incompatible", "lineage_unknown"
    EGRESS_DISALLOWED, PRIVACY_FILTER_REJECTED = "egress_disallowed", "privacy_filter_rejected"
    INTERNAL_REF_LEAK, APPROVAL_INVALID = "internal_ref_leak", "approval_invalid"
    APPROVAL_EXPIRED, APPROVAL_CHANNEL_DISALLOWED = "approval_expired", "approval_channel_disallowed"
    APPROVAL_TRUST_GENERATION_MISMATCH, APPROVAL_POLICY_VERSION_MISMATCH = (
        "approval_trust_generation_mismatch", "approval_policy_version_mismatch")
    APPROVAL_DESTINATION_MISMATCH, APPROVAL_SUBJECT_MISMATCH = (
        "approval_destination_mismatch", "approval_subject_mismatch")
    RESOURCE_CHANGED_AFTER_APPROVAL, SOURCE_DIGEST_MISMATCH = (
        "resource_changed_after_approval", "source_digest_mismatch")
    REVOCATION_LIST_STALE = "revocation_list_stale"

def _check(condition: bool, message: str = "invalid input") -> None:
    if not condition:
        raise BrainError(ErrorCode.INVALID_INPUT, message)
def _req_bools(*flags: object) -> None:
    _check(all(type(f) is bool for f in flags))
def _req_text(value: object, *, max_len: int = 1024) -> str:
    _check(isinstance(value, str) and bool(value) and len(value) <= max_len
           and "\x00" not in value and no_surrogates(value))
    return str(value)
def _req_spdx(value: object) -> str:
    _check(isinstance(value, str) and _SPDX_RE.fullmatch(value) is not None, "invalid license identifier")
    return str(value)
def _req_attr(value: object, *, required: bool = False) -> None:
    _check((value is None and not required)
           or (isinstance(value, str) and _ATTRIBUTION_RE.fullmatch(value) is not None))

def require_public_slug(value: object) -> str:
    """Validate a public skill slug (lowercase alphanumeric and hyphens only)."""
    _check(isinstance(value, str) and _PUBLIC_SLUG_RE.fullmatch(value) is not None, "invalid public slug")
    return str(value)
def require_destination(value: object) -> str:
    """Validate a public bundle destination identifier (e.g. ``github.com/org/repo``)."""
    _check(isinstance(value, str) and _DESTINATION_RE.fullmatch(value) is not None
           and not any(b in value for b in ("..", "\\", "://")), "invalid destination")
    return str(value)
def normalize_bundle_rel_path(rel_path: str) -> str:
    """Normalize a public-bundle-relative POSIX path, rejecting escapes, devices, and harness skill dirs."""
    _check(isinstance(rel_path, str) and no_surrogates(rel_path), "invalid path")
    return assert_not_skill_or_internal_target(_VIRTUAL_TARGET_ROOT, normalize_proposal_rel_path(rel_path))
_SP5_ORIGINS: Mapping[str, ResourceOrigin] = {
    "owner_skill": ResourceOrigin.OWNER_AUTHORED, "local_skill": ResourceOrigin.LOCAL_IMPORT}
@dataclass(frozen=True)
class SkillRef:
    """Immutable internal skill version reference ``(skill_id, revision_epoch, revision, digest)`` (spec §8.8)."""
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
        """Internal-only dict serialization; must never appear in public manifests or archives."""
        return {"skill_id": self.skill_id, "revision_epoch": self.revision_epoch, "revision": self.revision,
                "digest": self.digest}
@dataclass(frozen=True)
class PublicSkillId:
    """Stable public identifier bound to filtered bytes: ``public_name`` + ``bundle_digest`` (no internal refs)."""
    public_name: str
    bundle_digest: str
    def __post_init__(self) -> None:
        require_public_slug(self.public_name)
        require_sha256_digest(self.bundle_digest)
    @property
    def canonical_id(self) -> str:
        """Canonical string form ``<public_name>@<bundle_digest>``."""
        return f"{self.public_name}@{self.bundle_digest}"

    def to_dict(self) -> dict[str, JsonValue]:
        return {"public_id": self.canonical_id, "public_name": self.public_name, "bundle_digest": self.bundle_digest}
@dataclass(frozen=True)
class SkillResourceInput:
    """One internal component resource belonging to a candidate skill revision."""
    rel_path: str
    raw_bytes: bytes
    source_digest: str
    executable: bool = False
    command_reference: bool = False

    def __post_init__(self) -> None:
        norm = normalize_bundle_rel_path(self.rel_path)
        if norm != self.rel_path:
            object.__setattr__(self, "rel_path", norm)
        _check(type(self.raw_bytes) is bytes and len(self.raw_bytes) <= MAX_RESOURCE_BYTES)
        require_sha256_digest(self.source_digest)
        _req_bools(self.executable, self.command_reference)
@dataclass(frozen=True)
class ResourceDistributionEntry:
    """Per-resource provenance and distribution-rights verdict (spec §8.7)."""
    resource_digest: str
    origin: ResourceOrigin
    rights_status: RightsStatus
    license_spdx: str | None
    redistribution_permitted: bool
    provenance_verified: bool
    attribution_label: str | None = None
    sp5_inventory_ref: str | None = None

    def __post_init__(self) -> None:
        require_sha256_digest(self.resource_digest)
        _check(isinstance(self.origin, ResourceOrigin) and isinstance(self.rights_status, RightsStatus))
        _req_attr(self.attribution_label)
        _req_bools(self.redistribution_permitted, self.provenance_verified)
        if self.license_spdx is not None:
            _req_spdx(self.license_spdx)
        if self.sp5_inventory_ref is not None:
            require_opaque_id(self.sp5_inventory_ref, label="sp5_inventory_ref")
@dataclass(frozen=True)
class Sp5InventoryRecord:
    """Adapter input representing a resource entry from SP5 catalog / local-skill inventory (spec §15, O6)."""
    catalog_entry_id: str
    resource_digest: str
    source_kind: str
    origin_verified: bool
    license_spdx: str | None
    license_verified: bool
    redistribution_allowed: bool
    attribution: str | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.catalog_entry_id, label="catalog_entry_id")
        require_sha256_digest(self.resource_digest)
        _req_text(self.source_kind, max_len=64)
        _req_bools(self.origin_verified, self.license_verified, self.redistribution_allowed)
        _req_attr(self.attribution)
        if self.license_spdx is not None:
            _req_spdx(self.license_spdx)

    def to_distribution_entry(self) -> ResourceDistributionEntry:
        """Convert an SP5 inventory record into a fail-closed ``ResourceDistributionEntry``."""
        origin = (ResourceOrigin.UNKNOWN if not self.origin_verified
                  else _SP5_ORIGINS.get(self.source_kind, ResourceOrigin.THIRD_PARTY_CATALOG))
        unverified = not self.origin_verified or not self.license_verified or not self.license_spdx
        status = (RightsStatus.UNVERIFIED if unverified
                  else (RightsStatus.VERIFIED if self.redistribution_allowed else RightsStatus.DISALLOWED))
        return ResourceDistributionEntry(
            self.resource_digest, origin, status, self.license_spdx,
            self.redistribution_allowed, self.origin_verified, self.attribution, self.catalog_entry_id)
@dataclass(frozen=True)
class RepoExportPolicy:
    """Current repo egress policy flags read directly from policy store at verification time."""
    repo_id: str
    owner_id: str
    provider_egress: bool
    public_export_allowed: bool = True

    def __post_init__(self) -> None:
        require_opaque_id(self.repo_id, label="repo_id")
        require_opaque_id(self.owner_id, label="owner_id")
        _req_bools(self.provider_egress, self.public_export_allowed)
_COMPATIBLE_DEFAULT_LICENSES: frozenset[str] = frozenset(
    {"MIT", "Apache-2.0", "BSD-3-Clause", "CC-BY-4.0", "OWNER-ORIGINAL"})
@dataclass(frozen=True)
class O1LicensePolicy:
    """Bundle-level license decision governing whether O1 (spec §18) permits public export."""
    decision_status: O1DecisionStatus
    bundle_license_spdx: str | None
    compatible_resource_licenses: frozenset[str] = _COMPATIBLE_DEFAULT_LICENSES
    decision_note: str = ""

    def __post_init__(self) -> None:
        _check(isinstance(self.decision_status, O1DecisionStatus))
        _check(self.decision_status is O1DecisionStatus.UNRESOLVED or self.bundle_license_spdx is not None)
        _check(isinstance(self.compatible_resource_licenses, frozenset) and all(
            isinstance(lic, str) and _SPDX_RE.fullmatch(lic) is not None for lic in self.compatible_resource_licenses))
        _check(isinstance(self.decision_note, str) and no_surrogates(self.decision_note))
        if self.bundle_license_spdx is not None:
            _req_spdx(self.bundle_license_spdx)
@dataclass(frozen=True)
class SkillCandidate:
    """An internal owner-scope skill revision candidate submitted for public bundle staging."""
    skill_ref: SkillRef
    public_name: str
    summary: str
    owner_id: str
    scope: SkillScope
    lifecycle_state: SkillLifecycleState
    resources: tuple[SkillResourceInput, ...]
    lineage: LineageSet
    unknown_source: bool = False
    internal_forbidden_tokens: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_public_slug(self.public_name)
        _req_text(self.summary, max_len=1024)
        require_opaque_id(self.owner_id, label="owner_id")
        _check(isinstance(self.skill_ref, SkillRef) and isinstance(self.scope, SkillScope)
               and isinstance(self.lifecycle_state, SkillLifecycleState) and isinstance(self.resources, tuple)
               and 0 < len(self.resources) <= MAX_SKILL_RESOURCES
               and all(isinstance(r, SkillResourceInput) and type(r.rel_path) is str and type(r.raw_bytes) is bytes
                       and type(r.source_digest) is str and type(r.executable) is bool
                       and type(r.command_reference) is bool for r in self.resources)
               and len({r.rel_path for r in self.resources}) == len(self.resources)
               and isinstance(self.lineage, frozenset) and all(isinstance(r, LineageRef) for r in self.lineage)
               and isinstance(self.internal_forbidden_tokens, tuple)
               and all(isinstance(t, str) and no_surrogates(t) for t in self.internal_forbidden_tokens))
        _req_bools(self.unknown_source)
        self.skill_ref.__post_init__()

def _chk_mres(r: object) -> bool:
    """Validate structural field types of one ``PublicManifestResourceEntry`` without path/content re-parsing."""
    return (isinstance(r, PublicManifestResourceEntry) and type(r.bundle_path) is str and type(r.sha256) is str
            and type(r.size_bytes) is int and type(r.license_spdx) is str and type(r.attribution) is str)

@dataclass(frozen=True)
class PublicManifestResourceEntry:
    """One public-safe resource descriptor inside a ``PublicManifestSkillEntry``."""
    bundle_path: str
    sha256: str
    size_bytes: int
    license_spdx: str
    attribution: str

    def __post_init__(self) -> None:
        normalize_bundle_rel_path(self.bundle_path)
        require_sha256_digest(self.sha256)
        require_non_negative_int(self.size_bytes)
        _req_spdx(self.license_spdx)
        _req_attr(self.attribution, required=True)

    def to_dict(self) -> dict[str, JsonValue]:
        return {"bundle_path": self.bundle_path, "sha256": self.sha256, "size_bytes": self.size_bytes,
                "license_spdx": self.license_spdx, "attribution": self.attribution}
@dataclass(frozen=True)
class PublicManifestSkillEntry:
    """One exported skill entry in the public manifest (strictly no internal IDs or epochs)."""
    public_id: PublicSkillId
    summary: str
    license_spdx: str
    resources: tuple[PublicManifestResourceEntry, ...]

    def __post_init__(self) -> None:
        _check(isinstance(self.public_id, PublicSkillId) and isinstance(self.resources, tuple)
               and 0 < len(self.resources) <= MAX_SKILL_RESOURCES and all(_chk_mres(r) for r in self.resources))
        self.public_id.__post_init__()
        _req_text(self.summary, max_len=1024)
        _req_spdx(self.license_spdx)
    def to_dict(self) -> dict[str, JsonValue]:
        return {"public_id": self.public_id.canonical_id, "public_name": self.public_id.public_name,
                "bundle_digest": self.public_id.bundle_digest, "summary": self.summary,
                "license_spdx": self.license_spdx,
                "resources": [r.to_dict() for r in sorted(self.resources, key=lambda r: r.bundle_path)]}
@dataclass(frozen=True)
class PublicRevocationEntry:
    """One revoked public skill identifier carried in a public bundle manifest."""
    public_id: PublicSkillId
    reason_code: RevocationReasonCode
    revoked_at: str

    def __post_init__(self) -> None:
        _check(isinstance(self.public_id, PublicSkillId) and isinstance(self.reason_code, RevocationReasonCode))
        self.public_id.__post_init__()
        require_canonical_timestamp(self.revoked_at)
    def to_dict(self) -> dict[str, JsonValue]:
        return {"public_id": self.public_id.canonical_id, "public_name": self.public_id.public_name,
                "bundle_digest": self.public_id.bundle_digest, "reason_code": self.reason_code.value,
                "revoked_at": self.revoked_at}
@dataclass(frozen=True)
class PublicBundleManifest:
    """Canonical public bundle manifest pinned by ``skill_publish`` approval (spec §§8.7, 11.3)."""
    bundle_sequence: int
    published_at: str
    target_destination: str
    bundle_license: str
    skills: tuple[PublicManifestSkillEntry, ...]
    revocations: tuple[PublicRevocationEntry, ...]
    manifest_version: str = PUBLIC_MANIFEST_VERSION

    def __post_init__(self) -> None:
        if self.manifest_version != PUBLIC_MANIFEST_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported manifest version")
        require_positive_int(self.bundle_sequence)
        require_canonical_timestamp(self.published_at)
        require_destination(self.target_destination)
        _req_spdx(self.bundle_license)
        _check(isinstance(self.skills, tuple) and 0 < len(self.skills) <= MAX_BUNDLE_SKILLS
               and isinstance(self.revocations, tuple))
        for s in self.skills:
            _check(isinstance(s, PublicManifestSkillEntry) and isinstance(s.public_id, PublicSkillId)
                   and type(s.summary) is str and type(s.license_spdx) is str and isinstance(s.resources, tuple)
                   and 0 < len(s.resources) <= MAX_SKILL_RESOURCES and all(_chk_mres(r) for r in s.resources))
            s.public_id.__post_init__()
        for rev in self.revocations:
            _check(isinstance(rev, PublicRevocationEntry) and isinstance(rev.public_id, PublicSkillId)
                   and isinstance(rev.reason_code, RevocationReasonCode) and type(rev.revoked_at) is str)
            rev.public_id.__post_init__()
        _check(len({s.public_id.public_name for s in self.skills}) == len(self.skills))
    def validate_strict(self) -> None:
        """Strictly re-validate all nested manifest skills, resources, and revocations."""
        self.__post_init__()
        revalidate_all(self.skills, self.revocations)
        revalidate_all(*(s.resources for s in self.skills))
    def to_dict(self) -> dict[str, JsonValue]:
        self.validate_strict()
        skills = sorted(self.skills, key=lambda s: (s.public_id.public_name, s.public_id.bundle_digest))
        revs = sorted(self.revocations, key=lambda r: (r.public_id.public_name, r.public_id.bundle_digest))
        payload: dict[str, JsonValue] = {
            "manifest_version": self.manifest_version, "bundle_sequence": self.bundle_sequence,
            "published_at": self.published_at, "target_destination": self.target_destination,
            "bundle_license": self.bundle_license, "skills": [s.to_dict() for s in skills],
            "revocations": [r.to_dict() for r in revs]}
        validate_json(payload, reject_floats=True)
        return payload
    def manifest_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))
@dataclass(frozen=True)
class PublicBundleFile:
    """Exact filtered bytes of one resource emitted inside the public bundle archive."""
    bundle_path: str
    content_bytes: bytes

    def __post_init__(self) -> None:
        normalize_bundle_rel_path(self.bundle_path)
        _check(type(self.content_bytes) is bytes and len(self.content_bytes) <= MAX_RESOURCE_BYTES)
    @property
    def sha256(self) -> str:
        return digest_bytes(self.content_bytes)
    def to_dict(self) -> dict[str, JsonValue]:
        try:
            content = self.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "non-utf8 public bundle file") from exc
        return {"bundle_path": self.bundle_path, "sha256": self.sha256, "size_bytes": len(self.content_bytes),
                "encoding": "utf-8", "content": content}

@dataclass(frozen=True)
class PublicBundleArchive:
    """Complete self-contained public bundle output (manifest + exact filtered resource bytes)."""
    manifest: PublicBundleManifest
    files: tuple[PublicBundleFile, ...]
    archive_version: str = PUBLIC_ARCHIVE_VERSION

    def __post_init__(self) -> None:
        if self.archive_version != PUBLIC_ARCHIVE_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported archive version")
        _check(isinstance(self.manifest, PublicBundleManifest) and isinstance(self.files, tuple))
        self.manifest.__post_init__()
        _check(all(isinstance(bf, PublicBundleFile) and type(bf.bundle_path) is str and type(bf.content_bytes) is bytes
                   and len(bf.content_bytes) <= MAX_RESOURCE_BYTES for bf in self.files))
    def validate_strict(self) -> None:
        """Strictly re-validate nested manifest entries, resources, revocations, and archive files."""
        self.__post_init__()
        self.manifest.validate_strict()
        revalidate_all(self.files)
        try:
            for bf in self.files:
                bf.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "non-utf8 public bundle file") from exc
    def to_dict(self) -> dict[str, JsonValue]:
        self.validate_strict()
        payload: dict[str, JsonValue] = {
            "archive_version": self.archive_version, "manifest_digest": self.manifest.manifest_digest(),
            "manifest": self.manifest.to_dict(), "files": [
                f.to_dict() for f in sorted(self.files, key=lambda f: f.bundle_path)]}
        validate_json(payload, reject_floats=True)
        return payload
    def archive_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))
@dataclass(frozen=True)
class ResourceExportMapping:
    """Policy-store mapping from source CAS digest and filtered digest to exported bundle path (spec §8.7)."""
    bundle_path: str
    source_resource_digest: str
    filtered_digest: str

    def __post_init__(self) -> None:
        normalize_bundle_rel_path(self.bundle_path)
        require_sha256_digest(self.source_resource_digest)
        require_sha256_digest(self.filtered_digest)

@dataclass(frozen=True)
class ExportedSkillRecord:
    """Policy-store export record connecting an internal ``SkillRef`` to its exported ``PublicSkillId``."""
    source_skill_ref: SkillRef
    public_id: PublicSkillId
    resource_mappings: tuple[ResourceExportMapping, ...]

    def __post_init__(self) -> None:
        _check(isinstance(self.source_skill_ref, SkillRef) and isinstance(self.public_id, PublicSkillId)
               and isinstance(self.resource_mappings, tuple) and bool(self.resource_mappings)
               and all(isinstance(m, ResourceExportMapping) for m in self.resource_mappings))
        self.source_skill_ref.__post_init__()
        self.public_id.__post_init__()
        for m in self.resource_mappings:
            m.__post_init__()
@dataclass(frozen=True)
class ExportIntentRecord:
    """Durable export record stored in policy store BEFORE bundle dispatch (spec §8.7, case 104)."""
    export_id: str
    bundle_sequence: int
    destination: str
    manifest_digest: str
    status: ExportIntentStatus
    skills: tuple[ExportedSkillRecord, ...]
    revocations_included: tuple[PublicRevocationEntry, ...]
    created_at: str
    completed_at: str | None = None
    schema_version: int = EXPORT_INTENT_SCHEMA_VERSION

    def validate_header(self) -> None:
        """Validate version, IDs, destination, digests, skill records, revocations, and timestamps."""
        require_schema_version(self.schema_version, EXPORT_INTENT_SCHEMA_VERSION, label="export intent schema_version")
        require_opaque_id(self.export_id, label="export_id")
        require_positive_int(self.bundle_sequence)
        require_destination(self.destination)
        require_sha256_digest(self.manifest_digest)
        _check(isinstance(self.status, ExportIntentStatus) and isinstance(self.skills, tuple)
               and all(isinstance(s, ExportedSkillRecord) for s in self.skills)
               and isinstance(self.revocations_included, tuple)
               and all(isinstance(r, PublicRevocationEntry) for r in self.revocations_included))
        revalidate_all(self.skills, self.revocations_included)
        require_canonical_timestamp(self.created_at)
        if self.completed_at is not None:
            require_canonical_timestamp(self.completed_at)
        validate_export_intent_state_closure(self.status.value, self.skills, self.completed_at)

    def __post_init__(self) -> None:
        self.validate_header()
