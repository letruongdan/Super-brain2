"""Frozen canonical-JSON DTOs and open policy defaults for SP6 public bundle operations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement import public_bundle as _pb


class _JsonDto:
    """Shared canonical JSON serializer for SP6 application DTOs."""

    def to_dict(self) -> dict[str, JsonValue]:
        raise NotImplementedError

    def to_json_bytes(self) -> bytes:
        data = self.to_dict()
        validate_json(data, reject_floats=True)
        return canonical_json(data)

    def to_json(self) -> str:
        return self.to_json_bytes().decode("utf-8")

    @staticmethod
    def _spec_header() -> dict[str, JsonValue]:
        return {"spec_path": _pb.SPEC_PATH, "spec_sha256": _pb.SPEC_SHA256, "base_commit": _pb.BASE_COMMIT}


@dataclass(frozen=True)
class OpenPolicyDecisionSummary(_JsonDto):
    """Explicit open policy decision recorded alongside SP6 public bundle reports."""

    decision_id: str
    status: str
    summary: str
    blocking_for_real_api: bool

    def to_dict(self) -> dict[str, JsonValue]:
        return {"decision_id": self.decision_id, "status": self.status,
                "summary": self.summary, "blocking_for_real_api": self.blocking_for_real_api}


DEFAULT_OPEN_POLICY_DECISIONS: tuple[OpenPolicyDecisionSummary, ...] = (
    OpenPolicyDecisionSummary("O1", "open_before_first_github_public_release",
                              "Project and public bundle license must be approved by owner before release.", True),
    OpenPolicyDecisionSummary("O6", "open_until_sp5_local_skill_import",
                              "Local skill licenses (~70) stay unverified until SP5; unverified blocks export.", True),
    OpenPolicyDecisionSummary("SP6-PUBLIC-EGRESS-FLAG", "provisional_fail_closed",
                              "Checks provider_egress (§14.2) and public_export_allowed; confirm 6th flag.", False),
    OpenPolicyDecisionSummary("SP6-REVOCATION-GRANULARITY", "provisional_dual_key",
                              "Supports skill_id, immutable SkillRef, and component digest revocation.", False),
    OpenPolicyDecisionSummary("SP6-BUNDLE-WIRE-PACKAGING", "provisional_canonical_json_archive",
                              "Domain emits JSON archive; release transport wraps archive+sig.", False),
)

REAL_API_PREREQUISITES: tuple[str, ...] = (
    "Pinned full SkillRef (skill_id, revision_epoch, revision, digest) and live repo_policy from SP3/SP4/SP5.",
    "Verified per-resource provenance and distribution-rights matrix (including resolving O6 for local imports).",
    "Approved policy-store export intent, per-resource-digest index, and restore reconciliation schema + lock HWM.",
    "Resolved O1 project and public bundle license decision from project owner.",
)


@dataclass(frozen=True)
class PublicBundleReadinessReport(_JsonDto):
    """Typed readiness report summarizing prerequisites, O1 status, and blocked candidates."""

    store_id: str
    owner_id: str
    trust_generation: int
    o1_decision_status: str
    bundle_license_spdx: str | None
    reconciliation_required: bool
    maybe_exported_count: int
    exported_count: int
    active_revocations_count: int
    eligible_skill_count: int
    blocked_skills: tuple[tuple[str, str], ...]
    ready_for_staging: bool
    real_api_prerequisites: tuple[str, ...] = REAL_API_PREREQUISITES
    open_policy_decisions: tuple[OpenPolicyDecisionSummary, ...] = DEFAULT_OPEN_POLICY_DECISIONS
    spec_path: str = _pb.SPEC_PATH
    spec_sha256: str = _pb.SPEC_SHA256
    base_commit: str = _pb.BASE_COMMIT

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            **self._spec_header(), "store_id": self.store_id, "owner_id": self.owner_id,
            "trust_generation": self.trust_generation, "o1_decision_status": self.o1_decision_status,
            "bundle_license_spdx": self.bundle_license_spdx, "reconciliation_required": self.reconciliation_required,
            "maybe_exported_count": self.maybe_exported_count, "exported_count": self.exported_count,
            "active_revocations_count": self.active_revocations_count,
            "eligible_skill_count": self.eligible_skill_count,
            "blocked_skills": [{"public_name": n, "reject_code": c} for n, c in self.blocked_skills],
            "ready_for_staging": self.ready_for_staging, "real_api_prerequisites": list(self.real_api_prerequisites),
            "open_policy_decisions": [d.to_dict() for d in self.open_policy_decisions],
        }


@dataclass(frozen=True)
class ResourceRightsRowDto(_JsonDto):
    """Typed per-resource source and distribution-rights matrix row."""

    resource_digest: str
    origin: str
    rights_status: str
    license_spdx: str | None
    redistribution_permitted: bool
    provenance_verified: bool
    attribution_label: str | None
    sp5_inventory_ref: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        return {"resource_digest": self.resource_digest, "origin": self.origin, "rights_status": self.rights_status,
                "license_spdx": self.license_spdx, "redistribution_permitted": self.redistribution_permitted,
                "provenance_verified": self.provenance_verified, "attribution_label": self.attribution_label,
                "sp5_inventory_ref": self.sp5_inventory_ref}


@dataclass(frozen=True)
class ResourceRightsMatrixReport(_JsonDto):
    """Typed rights matrix report built from SP5 inventory records and/or standalone license entries."""

    o1_decision_status: str
    bundle_license_spdx: str | None
    total_resources: int
    verified_count: int
    blocked_count: int
    rows: tuple[ResourceRightsRowDto, ...]
    spec_path: str = _pb.SPEC_PATH
    spec_sha256: str = _pb.SPEC_SHA256
    base_commit: str = _pb.BASE_COMMIT

    def to_dict(self) -> dict[str, JsonValue]:
        return {**self._spec_header(), "o1_decision_status": self.o1_decision_status,
                "bundle_license_spdx": self.bundle_license_spdx, "total_resources": self.total_resources,
                "verified_count": self.verified_count, "blocked_count": self.blocked_count,
                "rows": [row.to_dict() for row in self.rows]}


@dataclass(frozen=True)
class PublicBundleOperationResult(_JsonDto):
    """Typed canonical result of staging, publishing, crash-intent, or reconciling a public bundle."""

    outcome: str
    reject_code: str | None
    error_code: str | None
    destination: str | None
    bundle_sequence: int | None
    manifest_digest: str | None
    archive_digest: str | None
    export_id: str | None
    public_skill_ids: tuple[str, ...]
    revoked_public_ids: tuple[str, ...]
    leak_scan_passed: bool
    reconciliation_required: bool
    approval_subject_id: str | None
    open_policy_decisions: tuple[OpenPolicyDecisionSummary, ...] = DEFAULT_OPEN_POLICY_DECISIONS
    spec_path: str = _pb.SPEC_PATH
    spec_sha256: str = _pb.SPEC_SHA256
    base_commit: str = _pb.BASE_COMMIT

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            **self._spec_header(), "outcome": self.outcome, "reject_code": self.reject_code,
            "error_code": self.error_code, "destination": self.destination, "bundle_sequence": self.bundle_sequence,
            "manifest_digest": self.manifest_digest, "archive_digest": self.archive_digest,
            "export_id": self.export_id, "public_skill_ids": list(self.public_skill_ids),
            "revoked_public_ids": list(self.revoked_public_ids), "leak_scan_passed": self.leak_scan_passed,
            "reconciliation_required": self.reconciliation_required, "approval_subject_id": self.approval_subject_id,
            "open_policy_decisions": [d.to_dict() for d in self.open_policy_decisions],
        }


@dataclass(frozen=True)
class RevocationLedgerEntryDto(_JsonDto):
    """Typed public revocation entry inside the owner's revocation ledger query."""

    public_id: str
    public_name: str
    bundle_digest: str
    reason_code: str
    revoked_at: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {"public_id": self.public_id, "public_name": self.public_name, "bundle_digest": self.bundle_digest,
                "reason_code": self.reason_code, "revoked_at": self.revoked_at}


@dataclass(frozen=True)
class ExportRecordSummaryDto(_JsonDto):
    """Typed summary of a durable policy-store export intent (``exported`` or ``maybe_exported``)."""

    export_id: str
    bundle_sequence: int
    destination: str
    status: str
    manifest_digest: str
    public_skill_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {"export_id": self.export_id, "bundle_sequence": self.bundle_sequence, "destination": self.destination,
                "status": self.status, "manifest_digest": self.manifest_digest,
                "public_skill_ids": list(self.public_skill_ids)}


@dataclass(frozen=True)
class RevocationLedgerReport(_JsonDto):
    """Typed owner-side revocation and export-intent ledger report."""

    store_id: str
    owner_id: str
    trust_generation: int
    export_sequence_hwm: int
    reconciliation_required: bool
    active_revocations: tuple[RevocationLedgerEntryDto, ...]
    export_records: tuple[ExportRecordSummaryDto, ...]
    resource_to_public_ids: Mapping[str, tuple[str, ...]]
    spec_path: str = _pb.SPEC_PATH
    spec_sha256: str = _pb.SPEC_SHA256
    base_commit: str = _pb.BASE_COMMIT

    def to_dict(self) -> dict[str, JsonValue]:
        return {**self._spec_header(), "store_id": self.store_id, "owner_id": self.owner_id,
                "trust_generation": self.trust_generation, "export_sequence_hwm": self.export_sequence_hwm,
                "reconciliation_required": self.reconciliation_required,
                "active_revocations": [e.to_dict() for e in self.active_revocations],
                "export_records": [r.to_dict() for r in self.export_records],
                "resource_to_public_ids": {d: list(ids) for d, ids in sorted(self.resource_to_public_ids.items())}}
