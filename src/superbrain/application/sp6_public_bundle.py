"""Application DTOs (frozen dataclasses + canonical JSON) and service bridge for SP6 public bundles."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TypeVar

from superbrain.application._sp6_bundle_helpers import (
    are_observed_manifests_privacy_clean as are_observed_manifests_privacy_clean,
)
from superbrain.application._sp6_bundle_helpers import (
    is_export_reconcile_required,
    safe_rejected_destination,
    sanitize_candidate_public_name,
    sanitize_public_text,
)
from superbrain.application._sp6_bundle_helpers import match_known_export_records as match_known_export_records
from superbrain.application._sp6_bundle_helpers import (
    match_known_export_records_by_sequence as match_known_export_records_by_sequence,
)
from superbrain.application._sp6_bundle_privacy import assert_archive_privacy_clean as assert_archive_privacy_clean
from superbrain.application._sp6_bundle_privacy import make_privacy_public_filter as make_privacy_public_filter
from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement import public_bundle as _pb
from superbrain.domain.improvement.public_bundle import PublishLifecycleOutcome as PublishLifecycleOutcome

_T = TypeVar("_T")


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

def build_rights_matrix(
    *, policy: _pb.PolicyBundleState, standalone_entries: Sequence[_pb.ResourceDistributionEntry] = (),
    sp5_records: Sequence[_pb.Sp5InventoryRecord] = (),
) -> tuple[dict[str, _pb.ResourceDistributionEntry], ResourceRightsMatrixReport]:
    """Assemble the per-resource distribution-rights matrix from SP5 records and standalone fixtures."""
    matrix: dict[str, _pb.ResourceDistributionEntry] = {}
    for entry in (*(r.to_distribution_entry() for r in sp5_records), *standalone_entries):
        existing = matrix.get(entry.resource_digest)
        if existing is not None and existing != entry:
            raise BrainError(ErrorCode.INVALID_INPUT, "conflicting rights matrix entry")
        matrix[entry.resource_digest] = entry
    ordered = sorted(matrix.values(), key=lambda e: e.resource_digest)
    rows = tuple(ResourceRightsRowDto(
        e.resource_digest, e.origin.value, e.rights_status.value, e.license_spdx,
        e.redistribution_permitted, e.provenance_verified, e.attribution_label, e.sp5_inventory_ref,
    ) for e in ordered)
    verified = sum(1 for e in ordered if e.provenance_verified and e.redistribution_permitted
                   and e.rights_status.value == "verified"
                   and e.license_spdx in policy.o1_policy.compatible_resource_licenses)
    return matrix, ResourceRightsMatrixReport(policy.o1_policy.decision_status.value,
                                              policy.o1_policy.bundle_license_spdx,
                                              len(ordered), verified, len(ordered) - verified, rows)


def inspect_public_bundle_readiness(
    candidates: Sequence[_pb.SkillCandidate], *, policy: _pb.PolicyBundleState, lock: _pb.LockHwmState,
    rights_matrix: Mapping[str, _pb.ResourceDistributionEntry], target_destination: str, published_at: str,
    filter_fn: _pb.PublicFilterFn | None = None, main_store: _pb.MainStoreSkillSnapshot | None = None,
    filter_policy: FilterPolicy | None = None,
) -> PublicBundleReadinessReport:
    """Evaluate readiness of candidate owner skills without mutating policy or main store."""
    eff = filter_fn if filter_fn is not None else make_privacy_public_filter(filter_policy)
    eligible, blocked, eligible_cands = 0, list[tuple[str, str]](), list[_pb.SkillCandidate]()
    ordered = sorted(candidates, key=lambda c: c.public_name)
    name_counts = Counter(c.public_name for c in ordered)
    ref_counts = Counter(c.skill_ref for c in ordered)
    for idx, cand in enumerate(ordered):
        s_name = sanitize_candidate_public_name(cand, filter_policy)
        if idx >= _pb.MAX_BUNDLE_SKILLS or name_counts[cand.public_name] > 1 or ref_counts[cand.skill_ref] > 1:
            blocked.append((s_name, "invalid_scope"))
            continue
        try:
            staged = _pb.stage_public_bundle(
                [cand], policy=policy, lock=lock, rights_matrix=rights_matrix,
                target_destination=target_destination, published_at=published_at,
                filter_fn=eff, main_store=main_store)
            assert_archive_privacy_clean(staged.archive, filter_policy)
            eligible += 1
            eligible_cands.append(cand)
        except _pb.PublicBundleError as err:
            blocked.append((s_name, err.reject_code.value))
        except BrainError as err:
            blocked.append((s_name, err.code.value))
    rec_flag = is_export_reconcile_required(policy, lock)
    if eligible_cands and not blocked and not rec_flag and len(candidates) <= _pb.MAX_BUNDLE_SKILLS:
        try:
            combined = _pb.stage_public_bundle(
                eligible_cands, policy=policy, lock=lock, rights_matrix=rights_matrix,
                target_destination=target_destination, published_at=published_at,
                filter_fn=eff, main_store=main_store)
            assert_archive_privacy_clean(combined.archive, filter_policy)
        except _pb.PublicBundleError as err:
            blocked.append(("__bundle__", err.reject_code.value))
        except BrainError as err:
            blocked.append(("__bundle__", err.code.value))
    maybe_cnt = sum(1 for r in policy.export_intents.values() if r.status is _pb.ExportIntentStatus.MAYBE_EXPORTED)
    exp_cnt = sum(1 for r in policy.export_intents.values() if r.status is _pb.ExportIntentStatus.EXPORTED)
    revs = _pb.compute_required_revocations(policy, fallback_timestamp=published_at)
    ready = (not rec_flag and policy.o1_policy.decision_status.value != "unresolved"
             and eligible > 0 and not blocked and len(candidates) <= _pb.MAX_BUNDLE_SKILLS)
    return PublicBundleReadinessReport(
        policy.store_id, policy.owner_id, policy.trust_generation, policy.o1_policy.decision_status.value,
        policy.o1_policy.bundle_license_spdx, rec_flag, maybe_cnt, exp_cnt, len(revs), eligible, tuple(blocked), ready)


def _run_checked(
    fn: Callable[[], _T], *, destination: str | None, reconcile_flag: bool,
    filter_policy: FilterPolicy | None = None,
) -> _T | PublicBundleOperationResult:
    try:
        return fn()
    except (_pb.PublicBundleError, BrainError) as err:
        rej = err.reject_code if isinstance(err, _pb.PublicBundleError) else None
        safe_dest = safe_rejected_destination(destination, reject_code=rej, filter_policy=filter_policy)
        return PublicBundleOperationResult("rejected", rej.value if rej else None, err.code.value, safe_dest,
                                           None, None, None, None, (), (), False, reconcile_flag, None)


def _op_result(
    outcome: str, manifest: _pb.PublicBundleManifest, *, manifest_digest: str | None = None,
    archive_digest: str | None = None, export_id: str | None = None, leak_ok: bool = True,
    rec_req: bool = False, subject_id: str | None = None, reject_code: str | None = None,
    error_code: str | None = None, dest: str | None = None,
) -> PublicBundleOperationResult:
    eff_dest = manifest.target_destination if (reject_code is None and error_code is None) else dest
    return PublicBundleOperationResult(
        outcome, reject_code, error_code, eff_dest, manifest.bundle_sequence, manifest_digest, archive_digest,
        export_id, tuple(s.public_id.canonical_id for s in manifest.skills),
        tuple(r.public_id.canonical_id for r in manifest.revocations), leak_ok, rec_req, subject_id)


def stage_public_bundle_for_approval(
    candidates: Sequence[_pb.SkillCandidate], *, policy: _pb.PolicyBundleState, lock: _pb.LockHwmState,
    rights_matrix: Mapping[str, _pb.ResourceDistributionEntry], target_destination: str, published_at: str,
    filter_fn: _pb.PublicFilterFn | None = None, main_store: _pb.MainStoreSkillSnapshot | None = None,
    filter_policy: FilterPolicy | None = None,
) -> tuple[_pb.StagedPublicBundle | None, PublicBundleOperationResult]:
    """Run privacy filter + domain staging checks and return typed operation result."""
    eff = filter_fn if filter_fn is not None else make_privacy_public_filter(filter_policy)
    def _stage_and_filter() -> _pb.StagedPublicBundle:
        staged = _pb.stage_public_bundle(
            candidates, policy=policy, lock=lock, rights_matrix=rights_matrix,
            target_destination=target_destination, published_at=published_at,
            filter_fn=eff, main_store=main_store)
        assert_archive_privacy_clean(staged.archive, filter_policy)
        return staged
    rec_flag = is_export_reconcile_required(policy, lock)
    res = _run_checked(_stage_and_filter, destination=target_destination, reconcile_flag=rec_flag,
                       filter_policy=filter_policy)
    if isinstance(res, PublicBundleOperationResult):
        return None, res
    leaks = _pb.scan_for_internal_leaks(res.archive.to_dict())
    return res, _op_result("staged", res.manifest, manifest_digest=res.manifest_digest,
                           archive_digest=res.archive_digest, leak_ok=not leaks, subject_id=res.approval_subject_id)


def publish_public_bundle_checked(
    staged: _pb.StagedPublicBundle, *, export_id: str, approval: _pb.SkillPublishApproval,
    current_candidates: Sequence[_pb.SkillCandidate], policy: _pb.PolicyBundleState, lock: _pb.LockHwmState,
    rights_matrix: Mapping[str, _pb.ResourceDistributionEntry], now: datetime, completed_at: str,
    filter_fn: _pb.PublicFilterFn | None = None, main_store: _pb.MainStoreSkillSnapshot | None = None,
    emit_fn: Callable[[_pb.PublicBundleArchive], bool | None] | None = None,
    crash_after_emit_before_complete: bool = False, filter_policy: FilterPolicy | None = None,
    on_intent_committed: Callable[[_pb.PolicyBundleState, _pb.LockHwmState], None] | None = None,
    on_export_completed: Callable[[_pb.PolicyBundleState], None] | None = None,
) -> tuple[_pb.PublishLifecycleOutcome | None, PublicBundleOperationResult]:
    """Execute pre-publish verification, write-ahead intent commit, emission, and typed result DTO."""
    eff = filter_fn if filter_fn is not None else make_privacy_public_filter(filter_policy)
    emit_confirmed, committed, dest = True, None, staged.manifest.target_destination
    def _emit_checked(arch: _pb.PublicBundleArchive) -> bool | None:
        nonlocal emit_confirmed
        emit_confirmed = (res_em := emit_fn(arch)) is not False  # type: ignore[misc]
        return res_em
    def _commit_wrap(p_i: _pb.PolicyBundleState, l_i: _pb.LockHwmState) -> None:
        nonlocal committed
        if on_intent_committed is not None:
            on_intent_committed(p_i, l_i)
        committed = (p_i, l_i)
    try:
        assert_archive_privacy_clean(staged.archive, filter_policy)
        res = _pb.publish_approved_bundle(
            staged, export_id=export_id, approval=approval, current_candidates=current_candidates, policy=policy,
            lock=lock, rights_matrix=rights_matrix, now=now, completed_at=completed_at, filter_fn=eff,
            main_store=main_store, emit_fn=(_emit_checked if emit_fn is not None else None),
            crash_after_emit_before_complete=crash_after_emit_before_complete,
            on_intent_committed=(_commit_wrap if on_intent_committed is not None else None),
            on_export_completed=on_export_completed,
            archive_check_fn=lambda arch: assert_archive_privacy_clean(arch, filter_policy))
    except (_pb.PublicBundleError, BrainError) as err:
        rej = err.reject_code if isinstance(err, _pb.PublicBundleError) else None
        safe_d = safe_rejected_destination(dest, reject_code=rej, filter_policy=filter_policy)
        rej_s = rej.value if rej else None
        if committed is None:
            return None, PublicBundleOperationResult(
                "rejected", rej_s, err.code.value, safe_d, None, None, None, None, (), (),
                False, is_export_reconcile_required(policy, lock), None)
        out = _pb.PublishLifecycleOutcome(export_id, committed[0], committed[1], staged.archive, False)
        return out, _op_result(
            "maybe_exported_after_crash", staged.manifest, manifest_digest=staged.manifest_digest,
            archive_digest=staged.archive_digest, export_id=export_id,
            rec_req=is_export_reconcile_required(committed[0], committed[1]),
            subject_id=staged.approval_subject_id, reject_code=rej_s, error_code=err.code.value, dest=safe_d)
    m = res.archive.manifest
    if res.completed:
        out_label = "published"
    elif emit_fn is None:
        out_label = "intent_committed_unemitted" if on_intent_committed is not None else "intent_unpersisted_unemitted"
    elif not emit_confirmed:
        out_label = "maybe_exported_unconfirmed"
    elif on_export_completed is None and not crash_after_emit_before_complete:
        out_label = "maybe_exported_unpersisted"
    else:
        out_label = "maybe_exported_after_crash"
    return res, _op_result(out_label, m, manifest_digest=m.manifest_digest(),
                           archive_digest=res.archive.archive_digest(), export_id=res.export_id,
                           rec_req=is_export_reconcile_required(res.policy, res.lock),
                           subject_id=staged.approval_subject_id)

def query_revocation_ledger(
    policy: _pb.PolicyBundleState, lock: _pb.LockHwmState, *, fallback_timestamp: str = "1970-01-01T00:00:00.000000Z",
    filter_policy: FilterPolicy | None = None,
) -> RevocationLedgerReport:
    """Return a typed query report of active revocations, export records, and resource mappings (sanitized)."""
    revs = _pb.compute_required_revocations(policy, fallback_timestamp=fallback_timestamp)
    def _s(text: str) -> str:
        return sanitize_public_text(text, filter_policy)
    rev_dtos = tuple(RevocationLedgerEntryDto(_s(r.public_id.canonical_id), _s(r.public_id.public_name),
                     r.public_id.bundle_digest, r.reason_code.value, _s(r.revoked_at)) for r in revs)
    exports = tuple(
        ExportRecordSummaryDto(_s(rec.export_id), rec.bundle_sequence, _s(rec.destination), rec.status.value,
                               rec.manifest_digest, tuple(_s(s.public_id.canonical_id) for s in rec.skills))
        for rec in sorted(policy.export_intents.values(), key=lambda i: (i.bundle_sequence, i.export_id)))
    digs = sorted({d for r in policy.export_intents.values() for s in r.skills
                   for m in s.resource_mappings for d in (m.source_resource_digest, m.filtered_digest)})
    res_map = {d: tuple(_s(pid.canonical_id) for pid in _pb.find_affected_public_ids_for_resource(policy, d))
               for d in digs}
    return RevocationLedgerReport(policy.store_id, policy.owner_id, policy.trust_generation, lock.export_sequence_hwm,
                                  is_export_reconcile_required(policy, lock), rev_dtos, exports, res_map)


def reconcile_public_bundle_history(
    policy: _pb.PolicyBundleState, lock: _pb.LockHwmState, *, observed_manifests: Sequence[_pb.PublicBundleManifest],
    approval: ApprovalMessage, channel: ApprovalChannel, now: datetime,
    additional_revoked_public_ids: Sequence[_pb.PublicSkillId] = (),
    known_candidates: Sequence[_pb.SkillCandidate] = (),
    known_candidates_by_sequence: Mapping[int, Sequence[_pb.SkillCandidate]] | None = None,
    unemitted_sequences: Sequence[int] = (), filter_fn: _pb.PublicFilterFn | None = None,
    restored_quarantined_digests: Sequence[str] = (), restored_revoked_rights_digests: Sequence[str] = (),
    restored_revoked_skill_ids: Sequence[str] = (), restored_revoked_skill_refs: Sequence[_pb.SkillRef] = (),
    security_markers_reverified: bool = False, filter_policy: FilterPolicy | None = None,
) -> tuple[_pb.PolicyBundleState, _pb.LockHwmState, PublicBundleOperationResult]:
    """Reconcile lost policy export history against published manifests with typed canonical report."""
    eff = filter_fn if filter_fn is not None else make_privacy_public_filter(filter_policy)
    recs = match_known_export_records(observed_manifests, known_candidates, eff) if known_candidates else []
    recs_by_seq = (match_known_export_records_by_sequence(observed_manifests, known_candidates_by_sequence, eff)
                   if known_candidates_by_sequence is not None else None)
    new_pol, new_lock = _pb.reconcile_policy_exports(
        policy, lock, observed_manifests=observed_manifests, approval=approval, channel=channel, now=now,
        additional_revoked_public_ids=additional_revoked_public_ids, known_records=recs,
        known_records_by_sequence=recs_by_seq, unemitted_sequences=unemitted_sequences,
        restored_quarantined_digests=restored_quarantined_digests,
        restored_revoked_rights_digests=restored_revoked_rights_digests,
        restored_revoked_skill_ids=restored_revoked_skill_ids,
        restored_revoked_skill_refs=restored_revoked_skill_refs,
        security_markers_reverified=security_markers_reverified)
    revs = _pb.compute_required_revocations(new_pol)
    leak_ok = are_observed_manifests_privacy_clean(
        observed_manifests, filter_policy, additional_revoked_public_ids, revs)
    raw_dest = observed_manifests[0].target_destination if observed_manifests else None
    safe_dest = safe_rejected_destination(raw_dest, filter_policy=filter_policy) if leak_ok else None
    pub_ids = tuple(s.public_id.canonical_id for m in observed_manifests for s in m.skills) if leak_ok else ()
    rev_ids = tuple(r.public_id.canonical_id for r in revs) if leak_ok else ()
    hwm = new_lock.export_sequence_hwm if new_lock.export_sequence_hwm > 0 else None
    return new_pol, new_lock, PublicBundleOperationResult(
        "reconciled", None, None, safe_dest, hwm, None, None, None, pub_ids, rev_ids,
        leak_ok, is_export_reconcile_required(new_pol, new_lock), approval.subject_id)
