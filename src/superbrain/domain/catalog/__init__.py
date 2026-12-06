"""Pure domain package for SP5 Stream B catalog inventory and third-party import validation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

from superbrain.core._kernel_base import is_strict_int, require_positive_int, require_sha256_digest
from superbrain.core.canonical import validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.catalog._license_evidence import is_restricted_license_label
from superbrain.domain.catalog.import_validator import (
    InertResourceInspection,
    classify_license_rights,
    detect_indirect_command_references,
    inspect_resource_inertly,
    validate_import_candidate,
)
from superbrain.ports.catalog_import import (
    CATALOG_SCHEMA_VERSION,
    BundledResourceSpec,
    CatalogKind,
    CatalogPolicySnapshot,
    DecisionStatus,
    ImportApproval,
    ImportCandidate,
    ImportResourcePayload,
    ImportStatus,
    ImportTargetScope,
    ImportValidationResult,
    LicenseInfo,
    LicenseStatus,
    ProvenanceRecord,
    RightClassification,
    ScopeKind,
    SkillRef,
    compute_skill_bundle_digest,
    contains_host_path,
    normalize_bundle_rel_path,
    parse_iso_utc,
    require_bool,
    require_non_empty_text,
    require_str_tuple,
)


def _invalid(message: str = "invalid input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


class _FrozenJsonList(tuple[object, ...]):
    """Immutable sequence wrapper for nested JSON arrays stored inside frozen reports."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        if isinstance(other, list):
            return len(self) == len(other) and all(a == b for a, b in zip(self, other, strict=True))
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        eq = self.__eq__(other)
        return NotImplemented if eq is NotImplemented else not eq


def _thaw_json_value(value: object) -> object:
    if isinstance(value, (MappingProxyType, dict)):
        return {k: _thaw_json_value(v) for k, v in value.items()}
    if isinstance(value, (_FrozenJsonList, list)):
        return [_thaw_json_value(item) for item in value]
    return value


def _thaw_json_mapping(raw: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    if not isinstance(raw, Mapping):
        raise _invalid()
    try:
        return {k: cast(JsonValue, _thaw_json_value(v)) for k, v in raw.items()}
    except RecursionError as err:
        raise _invalid("invalid JSON value or nesting depth") from err


def _freeze_json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_json_value(v) for k, v in value.items()})
    if isinstance(value, (_FrozenJsonList, list)):
        return _FrozenJsonList(_freeze_json_value(item) for item in value)
    return value


def _freeze_json_mapping(raw: dict[str, JsonValue]) -> Mapping[str, JsonValue]:
    try:
        return MappingProxyType({k: cast(JsonValue, _freeze_json_value(v)) for k, v in raw.items()})
    except RecursionError as err:
        raise _invalid("invalid JSON value or nesting depth") from err


def has_host_path_in_json(value: object) -> bool:
    """Return True when any string key or value inside JSON-like ``value`` contains a host path."""
    stack: list[object] = [value]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            if contains_host_path(cur):
                return True
        elif isinstance(cur, Mapping):
            for k, v in cur.items():
                if isinstance(k, str) and contains_host_path(k):
                    return True
                stack.append(v)
        elif isinstance(cur, (list, tuple)):
            stack.extend(cur)
    return False


@dataclass(frozen=True)
class InventoryEntry:
    """Canonical inventory row for one agency-agent or local skill item (O6)."""

    entry_id: str
    catalog_kind: CatalogKind
    skill_name: str
    portable_source_id: str
    source_category: str
    source_origin: str
    version: str | None
    content_digest: str
    skill_license: LicenseInfo
    bundled_resources: tuple[BundledResourceSpec, ...]
    has_scripts: bool
    has_executables: bool
    is_symlink_or_junction: bool
    internal_import_right: RightClassification
    redistribution_right: RightClassification
    missing_evidence_gaps: tuple[str, ...]
    needs_decision: bool
    sp6_public_export_eligible: bool

    def __post_init__(self) -> None:
        require_non_empty_text(self.entry_id, max_len=256)
        require_non_empty_text(self.skill_name, max_len=256)
        require_non_empty_text(self.portable_source_id, max_len=256)
        require_non_empty_text(self.source_category, max_len=64)
        require_non_empty_text(self.source_origin, max_len=256)
        if self.version is not None:
            require_non_empty_text(self.version, max_len=128)
        if not isinstance(self.catalog_kind, CatalogKind) or not isinstance(self.skill_license, LicenseInfo):
            raise _invalid()
        host_vals = [
            self.entry_id,
            self.skill_name,
            self.portable_source_id,
            self.source_category,
            self.source_origin,
            self.skill_license.spdx_or_label,
            *self.skill_license.evidence_sources,
            *self.skill_license.conflicts,
            *self.skill_license.obligations,
        ]
        if self.version is not None:
            host_vals.append(self.version)
        if any(contains_host_path(val) for val in host_vals):
            raise _invalid("host path prohibited in inventory entry")
        require_sha256_digest(self.content_digest)
        if not isinstance(self.bundled_resources, tuple) or not all(
            isinstance(r, BundledResourceSpec) for r in self.bundled_resources
        ):
            raise _invalid()
        for res in self.bundled_resources:
            res_vals = (
                res.rel_path,
                res.license_info.spdx_or_label,
                *res.license_info.evidence_sources,
                *res.license_info.conflicts,
                *res.license_info.obligations,
            )
            if any(contains_host_path(val) for val in res_vals):
                raise _invalid("host path prohibited in bundled resource metadata")
        if not isinstance(self.internal_import_right, RightClassification) or not isinstance(
            self.redistribution_right, RightClassification
        ):
            raise _invalid()
        if not isinstance(self.missing_evidence_gaps, tuple):
            raise _invalid()
        require_str_tuple(self.missing_evidence_gaps, max_len=128)
        if any(contains_host_path(gap) for gap in self.missing_evidence_gaps):
            raise _invalid("host path prohibited in inventory entry")
        for flag in (
            self.has_scripts,
            self.has_executables,
            self.is_symlink_or_junction,
            self.needs_decision,
            self.sp6_public_export_eligible,
        ):
            require_bool(flag)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "entry_id": self.entry_id,
            "catalog_kind": self.catalog_kind.value,
            "skill_name": self.skill_name,
            "portable_source_id": self.portable_source_id,
            "source_category": self.source_category,
            "source_origin": self.source_origin,
            "version": self.version,
            "content_digest": self.content_digest,
            "skill_license": self.skill_license.to_dict(),
            "bundled_resources": [r.to_dict() for r in self.bundled_resources],
            "has_scripts": self.has_scripts,
            "has_executables": self.has_executables,
            "is_symlink_or_junction": self.is_symlink_or_junction,
            "internal_import_right": self.internal_import_right.value,
            "redistribution_right": self.redistribution_right.value,
            "missing_evidence_gaps": list(self.missing_evidence_gaps),
            "needs_decision": self.needs_decision,
            "sp6_public_export_eligible": self.sp6_public_export_eligible,
        }


@dataclass(frozen=True)
class DecisionNeededEntry:
    """PROPOSED decision item for SP5/SP6 owner review when license or provenance evidence fails closed."""

    decision_id: str
    status: DecisionStatus
    catalog_kind: CatalogKind
    scope_type: str
    subject_name: str
    portable_source_ids: tuple[str, ...]
    affected_count: int
    observed_license: str
    license_status: LicenseStatus
    internal_import_right: RightClassification
    redistribution_right: RightClassification
    gaps: tuple[str, ...]
    has_scripts_or_executables: bool
    proposed_action: str
    sp6_contract_effect: str

    def __post_init__(self) -> None:
        require_non_empty_text(self.decision_id, max_len=256)
        if not isinstance(self.status, DecisionStatus) or not isinstance(self.catalog_kind, CatalogKind):
            raise _invalid()
        for text_val in (
            self.scope_type,
            self.subject_name,
            self.observed_license,
            self.proposed_action,
            self.sp6_contract_effect,
        ):
            require_non_empty_text(text_val, max_len=512)
        if not isinstance(self.portable_source_ids, tuple) or not isinstance(self.gaps, tuple):
            raise _invalid()
        require_str_tuple(self.portable_source_ids, max_len=256)
        require_str_tuple(self.gaps, max_len=128)
        if any(
            contains_host_path(val)
            for val in (
                self.decision_id,
                self.scope_type,
                self.subject_name,
                self.observed_license,
                self.proposed_action,
                self.sp6_contract_effect,
                *self.portable_source_ids,
                *self.gaps,
            )
        ):
            raise _invalid("host path prohibited in decision entry")
        require_positive_int(self.affected_count)
        if len(self.portable_source_ids) != self.affected_count:
            raise _invalid("affected_count must match portable_source_ids length")
        if not isinstance(self.license_status, LicenseStatus):
            raise _invalid()
        if not isinstance(self.internal_import_right, RightClassification) or not isinstance(
            self.redistribution_right, RightClassification
        ):
            raise _invalid()
        require_bool(self.has_scripts_or_executables)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "decision_id": self.decision_id,
            "status": self.status.value,
            "catalog_kind": self.catalog_kind.value,
            "scope_type": self.scope_type,
            "subject_name": self.subject_name,
            "portable_source_ids": list(self.portable_source_ids),
            "affected_count": self.affected_count,
            "observed_license": self.observed_license,
            "license_status": self.license_status.value,
            "internal_import_right": self.internal_import_right.value,
            "redistribution_right": self.redistribution_right.value,
            "gaps": list(self.gaps),
            "has_scripts_or_executables": self.has_scripts_or_executables,
            "proposed_action": self.proposed_action,
            "sp6_contract_effect": self.sp6_contract_effect,
        }


@dataclass(frozen=True)
class CatalogInventoryReport:
    """Top-level JSON report for ``inventory_agency_agents_v1.json`` or ``inventory_local_skills_v1.json``."""

    schema_version: int
    catalog_kind: CatalogKind
    generated_at: str
    scan_metadata: Mapping[str, JsonValue]
    summary: Mapping[str, JsonValue]
    entries: tuple[InventoryEntry, ...]

    def __post_init__(self) -> None:
        if (
            not is_strict_int(self.schema_version)
            or self.schema_version != CATALOG_SCHEMA_VERSION
            or not isinstance(self.catalog_kind, CatalogKind)
        ):
            raise _invalid()
        parse_iso_utc(self.generated_at)
        if not isinstance(self.entries, tuple) or not all(isinstance(e, InventoryEntry) for e in self.entries):
            raise _invalid()
        meta_copy = _thaw_json_mapping(self.scan_metadata)
        summary_copy = _thaw_json_mapping(self.summary)
        validate_json(meta_copy)
        validate_json(summary_copy)
        if has_host_path_in_json(meta_copy) or has_host_path_in_json(summary_copy):
            raise _invalid("host path prohibited in catalog report metadata")
        object.__setattr__(self, "scan_metadata", _freeze_json_mapping(meta_copy))
        object.__setattr__(self, "summary", _freeze_json_mapping(summary_copy))

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "schema_version": self.schema_version,
            "catalog_kind": self.catalog_kind.value,
            "generated_at": self.generated_at,
            "scan_metadata": _thaw_json_mapping(self.scan_metadata),
            "summary": _thaw_json_mapping(self.summary),
            "entries": [e.to_dict() for e in self.entries],
        }


@dataclass(frozen=True)
class DecisionsNeededReport:
    """Top-level JSON report for ``inventory_decisions_needed_v1.json``."""

    schema_version: int
    generated_at: str
    owner_approval_required: bool
    summary: Mapping[str, JsonValue]
    decisions: tuple[DecisionNeededEntry, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not is_strict_int(self.schema_version) or self.schema_version != CATALOG_SCHEMA_VERSION:
            raise _invalid()
        parse_iso_utc(self.generated_at)
        require_bool(self.owner_approval_required)
        if not isinstance(self.decisions, tuple) or not all(isinstance(d, DecisionNeededEntry) for d in self.decisions):
            raise _invalid()
        summary_copy = _thaw_json_mapping(self.summary)
        validate_json(summary_copy)
        if has_host_path_in_json(summary_copy):
            raise _invalid("host path prohibited in decisions report summary")
        object.__setattr__(self, "summary", _freeze_json_mapping(summary_copy))

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "owner_approval_required": self.owner_approval_required,
            "summary": _thaw_json_mapping(self.summary),
            "decisions": [d.to_dict() for d in self.decisions],
        }


__all__ = [
    "CATALOG_SCHEMA_VERSION",
    "BundledResourceSpec", "CatalogInventoryReport", "CatalogKind", "CatalogPolicySnapshot",
    "DecisionNeededEntry", "DecisionStatus", "DecisionsNeededReport", "ImportApproval",
    "ImportCandidate", "ImportResourcePayload", "ImportStatus", "ImportTargetScope",
    "ImportValidationResult", "InertResourceInspection", "InventoryEntry", "LicenseInfo",
    "LicenseStatus", "ProvenanceRecord", "RightClassification", "ScopeKind", "SkillRef",
    "classify_license_rights", "compute_skill_bundle_digest",
    "detect_indirect_command_references", "has_host_path_in_json", "inspect_resource_inertly",
    "is_restricted_license_label", "normalize_bundle_rel_path", "validate_import_candidate",
]
