"""Export intent, crash recovery, restore reconciliation, and revocation state machine (spec §§5.7, 8.7, 20#104)."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
)
from superbrain.core._kernel_base import (
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement.public_bundle.models import (
    ExportedSkillRecord,
    ExportIntentRecord,
    ExportIntentStatus,
    O1LicensePolicy,
    PublicBundleArchive,
    PublicBundleManifest,
    PublicRevocationEntry,
    PublicSkillId,
    RejectCode,
    RepoExportPolicy,
    ResourceExportMapping,
    RevocationReasonCode,
    SkillCandidate,
    SkillRef,
)

_DEFAULT_EPOCH_TS = "1970-01-01T00:00:00.000000Z"


class PublicBundleError(BrainError):
    """Domain error carrying a structured ``RejectCode`` alongside ``BrainError.code``."""

    def __init__(self, reject_code: RejectCode, error_code: ErrorCode, message: str) -> None:
        super().__init__(error_code, message)
        self.reject_code = reject_code


def reject(reject_code: RejectCode, error_code: ErrorCode = ErrorCode.INVALID_INPUT) -> PublicBundleError:
    """Create a static, leak-free ``PublicBundleError`` with no input text or internal IDs."""
    return PublicBundleError(reject_code, error_code, reject_code.value)


@dataclass(frozen=True)
class LockHwmState:
    """Monotonic high-water marks stored in ``writer.lock`` (never replaced on store or policy restore)."""

    trust_generation_hwm: int = 1
    export_sequence_hwm: int = 0
    reconciliation_required: bool = False

    def __post_init__(self) -> None:
        require_positive_int(self.trust_generation_hwm)
        require_non_negative_int(self.export_sequence_hwm)
        if type(self.reconciliation_required) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


@dataclass(frozen=True)
class PolicyBundleState:
    """Security-store state governing public bundle exports, quarantines, revocations, and reconciliation."""

    store_id: str
    owner_id: str
    trust_generation: int
    o1_policy: O1LicensePolicy
    risk_policy_version: int = RISK_POLICY_VERSION
    next_bundle_sequence: int = 1
    reconciliation_required: bool = False
    used_nonces: frozenset[str] = frozenset()
    quarantined_digests: frozenset[str] = frozenset()
    revoked_skill_ids: Mapping[str, tuple[RevocationReasonCode, str]] = field(default_factory=dict)
    revoked_skill_refs: Mapping[SkillRef, tuple[RevocationReasonCode, str]] = field(default_factory=dict)
    revoked_rights_digests: Mapping[str, tuple[RevocationReasonCode, str]] = field(default_factory=dict)
    revoked_public_ids: Mapping[PublicSkillId, tuple[RevocationReasonCode, str]] = field(default_factory=dict)
    repo_policies: Mapping[str, RepoExportPolicy] = field(default_factory=dict)
    export_intents: Mapping[str, ExportIntentRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_opaque_id(self.store_id, label="store_id")
        require_opaque_id(self.owner_id, label="owner_id")
        require_positive_int(self.trust_generation)
        require_positive_int(self.risk_policy_version)
        require_positive_int(self.next_bundle_sequence)
        if type(self.reconciliation_required) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


@dataclass(frozen=True)
class MainStoreSkillSnapshot:
    """Restorable main-store snapshot holding internal skill revisions and CAS blobs."""

    restore_epoch: int
    skills: Mapping[SkillRef, SkillCandidate] = field(default_factory=dict)
    blob_bytes: Mapping[str, bytes] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_non_negative_int(self.restore_epoch)


@dataclass(frozen=True)
class ExternalPublishedRegistry:
    """Simulated external public repository holding bundles that crossed the egress boundary."""

    destination: str
    published_bundles: tuple[PublicBundleArchive, ...] = ()

    def record_received(self, archive: PublicBundleArchive) -> ExternalPublishedRegistry:
        """Append a bundle that arrived at the external destination."""
        if archive.manifest.target_destination != self.destination:
            raise reject(RejectCode.APPROVAL_DESTINATION_MISMATCH)
        return replace(self, published_bundles=(*self.published_bundles, archive))


def _max_export_sequence(policy: PolicyBundleState | None) -> int:
    if policy is None or not policy.export_intents:
        return 0
    return max(rec.bundle_sequence for rec in policy.export_intents.values())


def find_affected_public_ids_for_resource(policy: PolicyBundleState, resource_digest: str) -> tuple[PublicSkillId, ...]:
    """Locate every exported or ``maybe_exported`` public skill ID referencing ``resource_digest`` (spec §8.7)."""
    require_sha256_digest(resource_digest)
    affected: set[PublicSkillId] = set()
    for intent in policy.export_intents.values():
        for skill in intent.skills:
            if any(
                resource_digest in (m.source_resource_digest, m.filtered_digest) for m in skill.resource_mappings
            ):
                affected.add(skill.public_id)
    return tuple(sorted(affected, key=lambda pid: (pid.public_name, pid.bundle_digest)))


def is_skill_or_resource_blocked(policy: PolicyBundleState, candidate: SkillCandidate) -> RejectCode | None:
    """Return a fail-closed ``RejectCode`` if ``candidate`` or any component resource is revoked or quarantined."""
    ref = candidate.skill_ref
    if ref in policy.revoked_skill_refs or ref.skill_id in policy.revoked_skill_ids:
        return RejectCode.SKILL_REVOKED
    if ref.digest in policy.quarantined_digests:
        return RejectCode.SKILL_QUARANTINED
    for res in candidate.resources:
        if res.source_digest in policy.quarantined_digests:
            return RejectCode.RESOURCE_QUARANTINED
        if res.source_digest in policy.revoked_rights_digests:
            return RejectCode.RIGHTS_DISALLOWED
    return None


def _select_revocation_for_skill(
    policy: PolicyBundleState, skill: ExportedSkillRecord
) -> tuple[RevocationReasonCode, str] | None:
    ref = skill.source_skill_ref
    if ref in policy.revoked_skill_refs:
        return policy.revoked_skill_refs[ref]
    if ref.skill_id in policy.revoked_skill_ids:
        return policy.revoked_skill_ids[ref.skill_id]
    if ref.digest in policy.quarantined_digests:
        return (RevocationReasonCode.SOURCE_QUARANTINED, _DEFAULT_EPOCH_TS)
    for m in skill.resource_mappings:
        if m.source_resource_digest in policy.quarantined_digests or m.filtered_digest in policy.quarantined_digests:
            return (RevocationReasonCode.COMPONENT_RESOURCE_QUARANTINED, _DEFAULT_EPOCH_TS)
        if m.source_resource_digest in policy.revoked_rights_digests:
            return policy.revoked_rights_digests[m.source_resource_digest]
    return policy.revoked_public_ids.get(skill.public_id)


def compute_required_revocations(
    policy: PolicyBundleState, *, fallback_timestamp: str = _DEFAULT_EPOCH_TS
) -> tuple[PublicRevocationEntry, ...]:
    """Compute sorted revocation list from policy export records (both ``exported`` and ``maybe_exported``)."""
    require_canonical_timestamp(fallback_timestamp)
    collected: dict[PublicSkillId, PublicRevocationEntry] = {}
    for intent in sorted(policy.export_intents.values(), key=lambda i: (i.bundle_sequence, i.export_id)):
        for skill in intent.skills:
            found = _select_revocation_for_skill(policy, skill)
            if found is None:
                continue
            reason, ts = found
            effective_ts = intent.created_at if ts == _DEFAULT_EPOCH_TS else ts
            if intent.status is ExportIntentStatus.MAYBE_EXPORTED and reason is RevocationReasonCode.OWNER_REVOKED:
                reason = RevocationReasonCode.MAYBE_EXPORTED_WITHDRAWN
            if skill.public_id not in collected:
                collected[skill.public_id] = PublicRevocationEntry(
                    public_id=skill.public_id, reason_code=reason, revoked_at=effective_ts
                )
    for public_id, (reason, ts) in sorted(
        policy.revoked_public_ids.items(), key=lambda item: (item[0].public_name, item[0].bundle_digest)
    ):
        if public_id not in collected:
            effective_ts = fallback_timestamp if ts == _DEFAULT_EPOCH_TS else ts
            collected[public_id] = PublicRevocationEntry(
                public_id=public_id, reason_code=reason, revoked_at=effective_ts
            )
    return tuple(sorted(collected.values(), key=lambda e: (e.public_id.public_name, e.public_id.bundle_digest)))


def commit_export_intent(
    policy: PolicyBundleState,
    lock: LockHwmState,
    *,
    export_id: str,
    manifest: PublicBundleManifest,
    skills: Sequence[ExportedSkillRecord],
    nonce: str,
) -> tuple[PolicyBundleState, LockHwmState]:
    """Durably record a ``maybe_exported`` intent in policy store BEFORE bundle bytes can be emitted."""
    require_opaque_id(export_id, label="export_id")
    if policy.reconciliation_required or lock.reconciliation_required:
        raise reject(RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if nonce in policy.used_nonces or manifest.bundle_sequence != policy.next_bundle_sequence:
        raise reject(RejectCode.APPROVAL_INVALID)
    if export_id in policy.export_intents:
        raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "duplicate export intent id")
    record = ExportIntentRecord(
        export_id=export_id, bundle_sequence=manifest.bundle_sequence, destination=manifest.target_destination,
        manifest_digest=manifest.manifest_digest(), status=ExportIntentStatus.MAYBE_EXPORTED,
        skills=tuple(skills), revocations_included=manifest.revocations, created_at=manifest.published_at,
    )
    new_intents = dict(policy.export_intents)
    new_intents[export_id] = record
    return (
        replace(
            policy, next_bundle_sequence=policy.next_bundle_sequence + 1,
            used_nonces=policy.used_nonces | {nonce}, export_intents=new_intents,
        ),
        replace(lock, export_sequence_hwm=max(lock.export_sequence_hwm, manifest.bundle_sequence)),
    )


def record_export_completed(policy: PolicyBundleState, *, export_id: str, completed_at: str) -> PolicyBundleState:
    """Promote ``maybe_exported`` to ``exported`` after bundle transmission; idempotent on replay."""
    require_opaque_id(export_id, label="export_id")
    require_canonical_timestamp(completed_at)
    existing = policy.export_intents.get(export_id)
    if existing is None:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if existing.status is ExportIntentStatus.EXPORTED:
        return policy
    new_intents = dict(policy.export_intents)
    new_intents[export_id] = replace(existing, status=ExportIntentStatus.EXPORTED, completed_at=completed_at)
    return replace(policy, export_intents=new_intents)


def quarantine_digest(policy: PolicyBundleState, digest: str) -> PolicyBundleState:
    """Quarantine a blob digest in policy store (blocks future export and triggers revocation)."""
    require_sha256_digest(digest)
    return replace(policy, quarantined_digests=policy.quarantined_digests | {digest})


def revoke_skill_id(
    policy: PolicyBundleState,
    skill_id: str,
    *,
    revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke every version of ``skill_id`` in the policy store."""
    require_opaque_id(skill_id, label="skill_id")
    require_canonical_timestamp(revoked_at)
    updated = dict(policy.revoked_skill_ids)
    updated[skill_id] = (reason, revoked_at)
    return replace(policy, revoked_skill_ids=updated)


def revoke_skill_ref(
    policy: PolicyBundleState,
    skill_ref: SkillRef,
    *,
    revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke a specific immutable ``SkillRef`` in the policy store."""
    require_canonical_timestamp(revoked_at)
    updated = dict(policy.revoked_skill_refs)
    updated[skill_ref] = (reason, revoked_at)
    return replace(policy, revoked_skill_refs=updated)


def revoke_distribution_rights(
    policy: PolicyBundleState, resource_digest: str, *, revoked_at: str
) -> PolicyBundleState:
    """Record withdrawn distribution rights for ``resource_digest`` in the policy store."""
    require_sha256_digest(resource_digest)
    require_canonical_timestamp(revoked_at)
    updated = dict(policy.revoked_rights_digests)
    updated[resource_digest] = (RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED, revoked_at)
    return replace(policy, revoked_rights_digests=updated)


def revoke_public_id(
    policy: PolicyBundleState,
    public_id: PublicSkillId,
    *,
    revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke a public skill ID directly (e.g. after reconciling against published bundles)."""
    require_canonical_timestamp(revoked_at)
    updated = dict(policy.revoked_public_ids)
    updated[public_id] = (reason, revoked_at)
    return replace(policy, revoked_public_ids=updated)


def restore_main_store(backup: MainStoreSkillSnapshot, *, new_writer_epoch: int) -> MainStoreSkillSnapshot:
    """Restore main store from ``backup`` with a strictly fresh ``restore_epoch``; policy store is untouched."""
    require_positive_int(new_writer_epoch)
    if new_writer_epoch <= backup.restore_epoch:
        raise BrainError(ErrorCode.INVALID_INPUT, "restore epoch must advance monotonically")
    return replace(backup, restore_epoch=new_writer_epoch)


def restore_policy_store(
    live_policy: PolicyBundleState | None, lock: LockHwmState, backup_policy: PolicyBundleState
) -> tuple[PolicyBundleState, LockHwmState]:
    """Restore policy store, advancing ``trust_generation`` and latching ``reconciliation_required``."""
    if live_policy is not None and live_policy.store_id != backup_policy.store_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store_id mismatch on policy restore")
    live_gen = live_policy.trust_generation if live_policy is not None else 0
    next_gen = max(lock.trust_generation_hwm, live_gen, backup_policy.trust_generation) + 1
    live_max_seq, backup_max_seq = _max_export_sequence(live_policy), _max_export_sequence(backup_policy)
    missing_live = (
        live_policy is not None and not set(live_policy.export_intents).issubset(set(backup_policy.export_intents))
    )
    history_lost = (
        live_policy is None
        or live_policy.reconciliation_required
        or lock.reconciliation_required
        or live_max_seq > backup_max_seq
        or lock.export_sequence_hwm > backup_max_seq
        or missing_live
    )
    next_seq = max(backup_policy.next_bundle_sequence, lock.export_sequence_hwm + 1, backup_max_seq + 1)
    restored = replace(
        backup_policy, trust_generation=next_gen, next_bundle_sequence=next_seq, reconciliation_required=history_lost
    )
    new_lock = LockHwmState(
        trust_generation_hwm=next_gen,
        export_sequence_hwm=max(lock.export_sequence_hwm, backup_max_seq),
        reconciliation_required=history_lost,
    )
    return restored, new_lock


def reconcile_subject_id(
    *,
    store_id: str,
    trust_generation: int,
    observed_manifests: Sequence[PublicBundleManifest],
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
) -> str:
    """Compute canonical ``policy_change`` subject ID for reconciling lost policy export history."""
    require_opaque_id(store_id, label="store_id")
    require_positive_int(trust_generation)
    digests = sorted(
        (m.bundle_sequence, m.target_destination, m.manifest_digest()) for m in observed_manifests
    )
    body = canonical_json(
        {
            "kind": "public_bundle_export_reconcile",
            "store_id": store_id,
            "trust_generation": trust_generation,
            "observed_manifests": [
                {"bundle_sequence": s, "destination": d, "manifest_digest": dig} for s, d, dig in digests
            ],
            "additional_revoked_public_ids": sorted(pid.canonical_id for pid in additional_revoked_public_ids),
        }
    )
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _reconcile_manifest_entry(
    manifest: PublicBundleManifest, *, by_public_id: Mapping[PublicSkillId, ExportedSkillRecord]
) -> ExportIntentRecord:
    export_id = f"reconciled-seq-{manifest.bundle_sequence}"
    skills = tuple(
        by_public_id[entry.public_id]
        if entry.public_id in by_public_id
        else ExportedSkillRecord(
            source_skill_ref=SkillRef(
                skill_id=f"reconciled-{entry.public_id.public_name}",
                revision_epoch=0,
                revision=1,
                digest=entry.public_id.bundle_digest,
            ),
            public_id=entry.public_id,
            resource_mappings=tuple(
                ResourceExportMapping(r.bundle_path, r.sha256, r.sha256) for r in entry.resources
            ),
        )
        for entry in manifest.skills
    )
    return ExportIntentRecord(
        export_id=export_id, bundle_sequence=manifest.bundle_sequence, destination=manifest.target_destination,
        manifest_digest=manifest.manifest_digest(), status=ExportIntentStatus.EXPORTED, skills=skills,
        revocations_included=manifest.revocations, created_at=manifest.published_at, completed_at=manifest.published_at,
    )


def reconcile_policy_exports(
    policy: PolicyBundleState, lock: LockHwmState, *,
    observed_manifests: Sequence[PublicBundleManifest], approval: ApprovalMessage,
    channel: ApprovalChannel, now: datetime,
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
    known_records: Sequence[ExportedSkillRecord] = (),
) -> tuple[PolicyBundleState, LockHwmState]:
    """Owner reconciliation clearing ``reconciliation_required`` after verifying published bundle manifests."""
    if channel not in SIGNER_CHANNELS:
        raise reject(RejectCode.APPROVAL_CHANNEL_DISALLOWED)
    if (
        approval.action is not ApprovalAction.POLICY_CHANGE
        or approval.risk_level is not RiskLevel.HIGH
        or approval.recovery_scope is not RecoveryScope.NONE
        or bool(approval.target_files)
        or approval.store_id != policy.store_id
        or approval.owner_id != policy.owner_id
        or approval.nonce in policy.used_nonces
    ):
        raise reject(RejectCode.APPROVAL_INVALID)
    if approval.trust_generation != policy.trust_generation:
        raise reject(RejectCode.APPROVAL_TRUST_GENERATION_MISMATCH)
    if approval.risk_policy_version != policy.risk_policy_version:
        raise reject(RejectCode.APPROVAL_POLICY_VERSION_MISMATCH)
    if now >= approval.expires_at:
        raise reject(RejectCode.APPROVAL_EXPIRED)
    expected_subject = reconcile_subject_id(
        store_id=policy.store_id, trust_generation=policy.trust_generation,
        observed_manifests=observed_manifests, additional_revoked_public_ids=additional_revoked_public_ids,
    )
    if approval.subject_id != expected_subject:
        raise reject(RejectCode.APPROVAL_SUBJECT_MISMATCH)

    reconciled_intents = dict(policy.export_intents)
    by_seq = {rec.bundle_sequence: rec for rec in reconciled_intents.values()}
    reconciled_revs = dict(policy.revoked_public_ids)
    max_seq = max(lock.export_sequence_hwm, _max_export_sequence(policy))

    by_pid = {rec.public_id: rec for rec in known_records}
    for manifest in sorted(observed_manifests, key=lambda m: m.bundle_sequence):
        existing = by_seq.get(manifest.bundle_sequence)
        if existing is not None:
            if existing.manifest_digest != manifest.manifest_digest():
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "observed manifest conflicts with retained export record")
        else:
            rec = _reconcile_manifest_entry(manifest, by_public_id=by_pid)
            reconciled_intents[rec.export_id] = rec
            by_seq[manifest.bundle_sequence] = rec
        for rev in manifest.revocations:
            reconciled_revs.setdefault(rev.public_id, (rev.reason_code, rev.revoked_at))
        max_seq = max(max_seq, manifest.bundle_sequence)

    reconciled_ts = max((m.published_at for m in observed_manifests), default=_DEFAULT_EPOCH_TS)
    for pid in additional_revoked_public_ids:
        reconciled_revs.setdefault(pid, (RevocationReasonCode.OWNER_REVOKED, reconciled_ts))

    return (
        replace(
            policy, reconciliation_required=False, next_bundle_sequence=max(policy.next_bundle_sequence, max_seq + 1),
            used_nonces=policy.used_nonces | {approval.nonce}, export_intents=reconciled_intents,
            revoked_public_ids=reconciled_revs,
        ),
        replace(lock, export_sequence_hwm=max_seq, reconciliation_required=False),
    )
