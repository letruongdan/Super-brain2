"""Export intent, crash recovery, restore reconciliation, and revocation state machine (spec §§5.7, 8.7, 20#104)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TypeVar

from superbrain.core._kernel_approval import RISK_POLICY_VERSION, ApprovalChannel, ApprovalMessage
from superbrain.core._kernel_base import (
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement.public_bundle import _reconcile as _rec
from superbrain.domain.improvement.public_bundle._guards import (
    freeze_mapping,
    merge_export_intents_on_restore,
    require_schema_version,
)
from superbrain.domain.improvement.public_bundle._reconcile import reconcile_subject_id as reconcile_subject_id
from superbrain.domain.improvement.public_bundle.models import (
    LOCK_SCHEMA_VERSION,
    MAX_RESOURCE_BYTES,
    POLICY_SCHEMA_VERSION,
    ExportedSkillRecord,
    ExportIntentRecord,
    ExportIntentStatus,
    O1DecisionStatus,
    O1LicensePolicy,
    PublicBundleArchive,
    PublicBundleManifest,
    PublicRevocationEntry,
    PublicSkillId,
    RejectCode,
    RepoExportPolicy,
    RevocationReasonCode,
    SkillCandidate,
    SkillRef,
    require_destination,
)

_KT = TypeVar("_KT")

_DEFAULT_EPOCH_TS = "1970-01-01T00:00:00.000000Z"

class PublicBundleError(BrainError):
    """Domain error carrying a structured ``RejectCode`` alongside ``BrainError.code``."""

    def __init__(self, reject_code: RejectCode, error_code: ErrorCode, message: str) -> None:
        super().__init__(error_code, message)
        self.reject_code = reject_code

def reject(reject_code: RejectCode, error_code: ErrorCode = ErrorCode.INVALID_INPUT) -> PublicBundleError:
    """Create a static, leak-free ``PublicBundleError`` with no input text or internal IDs."""
    if type(reject_code) is not RejectCode or type(error_code) is not ErrorCode:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid reject code")
    return PublicBundleError(reject_code, error_code, reject_code.value)

@dataclass(frozen=True)
class LockHwmState:
    """Monotonic high-water marks stored in ``writer.lock`` (never replaced on store or policy restore)."""
    trust_generation_hwm: int = 1
    export_sequence_hwm: int = 0
    reconciliation_required: bool = False
    security_epoch_hwm: int = 0
    schema_version: int = LOCK_SCHEMA_VERSION
    security_markers_unverified: bool = False

    def __post_init__(self) -> None:
        require_schema_version(self.schema_version, LOCK_SCHEMA_VERSION, label="lock schema_version")
        require_positive_int(self.trust_generation_hwm)
        require_non_negative_int(self.export_sequence_hwm)
        require_non_negative_int(self.security_epoch_hwm)
        if type(self.reconciliation_required) is not bool or type(self.security_markers_unverified) is not bool:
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
    security_epoch: int = 0
    schema_version: int = POLICY_SCHEMA_VERSION
    security_markers_unverified: bool = False

    def __post_init__(self) -> None:
        require_schema_version(self.schema_version, POLICY_SCHEMA_VERSION, label="policy schema_version")
        require_opaque_id(self.store_id, label="store_id")
        require_opaque_id(self.owner_id, label="owner_id")
        require_positive_int(self.trust_generation)
        require_positive_int(self.risk_policy_version)
        require_positive_int(self.next_bundle_sequence)
        require_non_negative_int(self.security_epoch)
        if type(self.reconciliation_required) is not bool or type(self.security_markers_unverified) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        _rec.validate_policy_collections(
            o1_policy=self.o1_policy, used_nonces=self.used_nonces, quarantined_digests=self.quarantined_digests,
            revoked_skill_ids=self.revoked_skill_ids, revoked_skill_refs=self.revoked_skill_refs,
            revoked_rights_digests=self.revoked_rights_digests, revoked_public_ids=self.revoked_public_ids,
            repo_policies=self.repo_policies, export_intents=self.export_intents,
        )
        for attr in ("revoked_skill_ids", "revoked_skill_refs", "revoked_rights_digests",
                     "revoked_public_ids", "repo_policies", "export_intents"):
            object.__setattr__(self, attr, freeze_mapping(getattr(self, attr)))

def _require_policy_v2(policy: PolicyBundleState) -> None:
    if not isinstance(policy, PolicyBundleState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy")
    require_schema_version(policy.schema_version, POLICY_SCHEMA_VERSION, label="policy schema_version")

def _require_pol_lock_v2(policy: PolicyBundleState, lock: LockHwmState) -> None:
    _require_policy_v2(policy)
    if not isinstance(lock, LockHwmState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid lock")
    require_schema_version(lock.schema_version, LOCK_SCHEMA_VERSION, label="lock schema_version")

@dataclass(frozen=True)
class MainStoreSkillSnapshot:
    """Restorable main-store snapshot holding internal skill revisions and CAS blobs."""

    restore_epoch: int
    skills: Mapping[SkillRef, SkillCandidate] = field(default_factory=dict)
    blob_bytes: Mapping[str, bytes] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_non_negative_int(self.restore_epoch)
        if not isinstance(self.skills, Mapping) or not isinstance(self.blob_bytes, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid main store snapshot")
        for sr, cand in self.skills.items():
            if not isinstance(sr, SkillRef) or not isinstance(cand, SkillCandidate) or sr != cand.skill_ref:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid main store skill entry")
            sr.__post_init__()
            cand.__post_init__()
        for bdig, raw in self.blob_bytes.items():
            require_sha256_digest(bdig)
            if type(raw) is not bytes or len(raw) > MAX_RESOURCE_BYTES:
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid main store blob")
        object.__setattr__(self, "skills", freeze_mapping(self.skills))
        object.__setattr__(self, "blob_bytes", freeze_mapping(self.blob_bytes))

@dataclass(frozen=True)
class ExternalPublishedRegistry:
    """Simulated external public repository holding bundles that crossed the egress boundary."""

    destination: str
    published_bundles: tuple[PublicBundleArchive, ...] = ()

    def __post_init__(self) -> None:
        require_destination(self.destination)
        if not isinstance(self.published_bundles, tuple) or not all(
            isinstance(a, PublicBundleArchive) for a in self.published_bundles
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid published_bundles")
        for arch in self.published_bundles:
            arch.validate_strict()
            if arch.manifest.target_destination != self.destination:
                raise reject(RejectCode.APPROVAL_DESTINATION_MISMATCH)
    def record_received(self, archive: PublicBundleArchive) -> ExternalPublishedRegistry:
        """Append a bundle that arrived at the external destination."""
        if not isinstance(archive, PublicBundleArchive):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid archive")
        archive.validate_strict()
        if archive.manifest.target_destination != self.destination:
            raise reject(RejectCode.APPROVAL_DESTINATION_MISMATCH)
        return replace(self, published_bundles=(*self.published_bundles, archive))
def _max_export_sequence(policy: PolicyBundleState | None) -> int:
    if policy is None or not policy.export_intents:
        return 0
    return max(rec.bundle_sequence for rec in policy.export_intents.values())

def find_affected_public_ids_for_resource(policy: PolicyBundleState, resource_digest: str) -> tuple[PublicSkillId, ...]:
    """Locate every exported or ``maybe_exported`` public skill ID referencing ``resource_digest`` (spec §8.7)."""
    if not isinstance(policy, PolicyBundleState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy")
    require_sha256_digest(resource_digest)
    affected: set[PublicSkillId] = set()
    for intent in policy.export_intents.values():
        for skill in intent.skills:
            if any(resource_digest in (m.source_resource_digest, m.filtered_digest) for m in skill.resource_mappings):
                affected.add(skill.public_id)
    return tuple(sorted(affected, key=lambda pid: (pid.public_name, pid.bundle_digest)))

def is_skill_or_resource_blocked(policy: PolicyBundleState, candidate: SkillCandidate) -> RejectCode | None:
    """Return a fail-closed ``RejectCode`` if ``candidate`` or any component resource is revoked or quarantined."""
    if not isinstance(policy, PolicyBundleState) or not isinstance(candidate, SkillCandidate):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy or candidate")
    candidate.__post_init__()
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
        for dig in (m.source_resource_digest, m.filtered_digest):
            if dig in policy.revoked_rights_digests:
                return policy.revoked_rights_digests[dig]
    return policy.revoked_public_ids.get(skill.public_id)

def compute_required_revocations(
    policy: PolicyBundleState, *, fallback_timestamp: str = _DEFAULT_EPOCH_TS
) -> tuple[PublicRevocationEntry, ...]:
    """Compute sorted revocation list from policy export records (both ``exported`` and ``maybe_exported``)."""
    if not isinstance(policy, PolicyBundleState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy")
    require_canonical_timestamp(fallback_timestamp)
    collected: dict[PublicSkillId, PublicRevocationEntry] = {}
    for intent in sorted(policy.export_intents.values(), key=lambda i: (i.bundle_sequence, i.export_id)):
        for skill in intent.skills:
            if (found := _select_revocation_for_skill(policy, skill)) is None or skill.public_id in collected:
                continue
            reason, ts = found
            eff_ts = intent.created_at if ts == _DEFAULT_EPOCH_TS else ts
            if intent.status is ExportIntentStatus.MAYBE_EXPORTED and reason is RevocationReasonCode.OWNER_REVOKED:
                reason = RevocationReasonCode.MAYBE_EXPORTED_WITHDRAWN
            collected[skill.public_id] = PublicRevocationEntry(skill.public_id, reason, eff_ts)
    for pid, (reason, ts) in sorted(policy.revoked_public_ids.items(),
                                    key=lambda item: (item[0].public_name, item[0].bundle_digest)):
        if pid not in collected:
            collected[pid] = PublicRevocationEntry(pid, reason, fallback_timestamp if ts == _DEFAULT_EPOCH_TS else ts)
    return tuple(sorted(collected.values(), key=lambda e: (e.public_id.public_name, e.public_id.bundle_digest)))

def commit_export_intent(
    policy: PolicyBundleState, lock: LockHwmState, *, export_id: str, manifest: PublicBundleManifest,
    skills: Sequence[ExportedSkillRecord], nonce: str,
) -> tuple[PolicyBundleState, LockHwmState]:
    """Durably record a ``maybe_exported`` intent in policy store BEFORE bundle bytes can be emitted."""
    require_opaque_id(export_id, label="export_id")
    _require_pol_lock_v2(policy, lock)
    if (not isinstance(manifest, PublicBundleManifest) or not isinstance(nonce, str)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid manifest or nonce")
    if (policy.reconciliation_required or lock.reconciliation_required or policy.security_markers_unverified
            or lock.security_markers_unverified or policy.trust_generation < lock.trust_generation_hwm
            or policy.next_bundle_sequence <= lock.export_sequence_hwm
            or policy.security_epoch < lock.security_epoch_hwm):
        raise reject(RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if nonce in policy.used_nonces or manifest.bundle_sequence != policy.next_bundle_sequence:
        raise reject(RejectCode.APPROVAL_INVALID)
    if export_id in policy.export_intents:
        raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "duplicate export intent id")
    _rec.validate_intent_skills_closure(manifest, skills)
    record = ExportIntentRecord(
        export_id, manifest.bundle_sequence, manifest.target_destination, manifest.manifest_digest(),
        ExportIntentStatus.MAYBE_EXPORTED, tuple(skills), manifest.revocations, manifest.published_at)
    new_intents = {**policy.export_intents, export_id: record}
    return (replace(policy, next_bundle_sequence=policy.next_bundle_sequence + 1,
                    used_nonces=policy.used_nonces | {nonce}, export_intents=new_intents),
            replace(lock, export_sequence_hwm=max(lock.export_sequence_hwm, manifest.bundle_sequence),
                    security_epoch_hwm=max(lock.security_epoch_hwm, policy.security_epoch)))

def record_export_completed(policy: PolicyBundleState, *, export_id: str, completed_at: str) -> PolicyBundleState:
    """Promote ``maybe_exported`` to ``exported`` after bundle transmission; idempotent on replay."""
    _require_policy_v2(policy)
    require_opaque_id(export_id, label="export_id")
    require_canonical_timestamp(completed_at)
    existing = policy.export_intents.get(export_id)
    if existing is None:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if existing.status is ExportIntentStatus.UNEMITTED_WITHDRAWN:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot complete unemitted withdrawn sequence")
    _rec.validate_retained_intent_skills(existing)
    if existing.status is ExportIntentStatus.EXPORTED:
        return policy
    new_intents = {**policy.export_intents,
                   export_id: replace(existing, status=ExportIntentStatus.EXPORTED, completed_at=completed_at)}
    return replace(policy, export_intents=new_intents)

def quarantine_digest(policy: PolicyBundleState, digest: str) -> PolicyBundleState:
    """Quarantine a blob digest in policy store (blocks future export and triggers revocation)."""
    _require_policy_v2(policy)
    require_sha256_digest(digest)
    if digest in policy.quarantined_digests:
        return policy
    return replace(policy, quarantined_digests=policy.quarantined_digests | {digest},
                   security_epoch=policy.security_epoch + 1)

def sync_lock_security_hwm(policy: PolicyBundleState, lock: LockHwmState) -> LockHwmState:
    """Advance ``lock.security_epoch_hwm`` to match ``policy.security_epoch`` upon durable mutation."""
    _require_pol_lock_v2(policy, lock)
    return replace(lock, security_epoch_hwm=max(lock.security_epoch_hwm, policy.security_epoch))

def _update_rev_map(
    cur: Mapping[_KT, tuple[RevocationReasonCode, str]], key: _KT, entry: tuple[RevocationReasonCode, str], epoch: int,
) -> tuple[dict[_KT, tuple[RevocationReasonCode, str]], int] | None:
    if isinstance(key, (SkillRef, PublicSkillId)):
        key.__post_init__()
    if not isinstance(entry[0], RevocationReasonCode):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocation reason")
    return None if cur.get(key) == entry else ({**cur, key: entry}, (epoch if key in cur else epoch + 1))

def revoke_skill_id(
    policy: PolicyBundleState, skill_id: str, *, revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke every version of ``skill_id`` in the policy store."""
    _require_policy_v2(policy)
    upd = _update_rev_map(policy.revoked_skill_ids, require_opaque_id(skill_id, label="skill_id"),
                          (reason, require_canonical_timestamp(revoked_at)), policy.security_epoch)
    return policy if upd is None else replace(policy, revoked_skill_ids=upd[0], security_epoch=upd[1])

def revoke_skill_ref(
    policy: PolicyBundleState, skill_ref: SkillRef, *, revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke a specific immutable ``SkillRef`` in the policy store."""
    _require_policy_v2(policy)
    if not isinstance(skill_ref, SkillRef):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_ref")
    upd = _update_rev_map(policy.revoked_skill_refs, skill_ref,
                          (reason, require_canonical_timestamp(revoked_at)), policy.security_epoch)
    return policy if upd is None else replace(policy, revoked_skill_refs=upd[0], security_epoch=upd[1])

def revoke_distribution_rights(
    policy: PolicyBundleState, resource_digest: str, *, revoked_at: str
) -> PolicyBundleState:
    """Record withdrawn distribution rights for ``resource_digest`` in the policy store."""
    _require_policy_v2(policy)
    entry = (RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED, require_canonical_timestamp(revoked_at))
    upd = _update_rev_map(policy.revoked_rights_digests, require_sha256_digest(resource_digest),
                          entry, policy.security_epoch)
    return policy if upd is None else replace(policy, revoked_rights_digests=upd[0], security_epoch=upd[1])

def revoke_public_id(
    policy: PolicyBundleState, public_id: PublicSkillId, *, revoked_at: str,
    reason: RevocationReasonCode = RevocationReasonCode.OWNER_REVOKED,
) -> PolicyBundleState:
    """Revoke a public skill ID directly (e.g. after reconciling against published bundles)."""
    _require_policy_v2(policy)
    if not isinstance(public_id, PublicSkillId):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid public_id")
    upd = _update_rev_map(policy.revoked_public_ids, public_id,
                          (reason, require_canonical_timestamp(revoked_at)), policy.security_epoch)
    return policy if upd is None else replace(policy, revoked_public_ids=upd[0], security_epoch=upd[1])

def restore_main_store(backup: MainStoreSkillSnapshot, *, new_writer_epoch: int) -> MainStoreSkillSnapshot:
    """Restore main store from ``backup`` with a strictly fresh ``restore_epoch``; policy store is untouched."""
    if not isinstance(backup, MainStoreSkillSnapshot):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid backup")
    backup.__post_init__()
    require_positive_int(new_writer_epoch)
    if new_writer_epoch <= backup.restore_epoch:
        raise BrainError(ErrorCode.INVALID_INPUT, "restore epoch must advance monotonically")
    return replace(backup, restore_epoch=new_writer_epoch)

def _markers_regressed(live: PolicyBundleState, backup: PolicyBundleState) -> bool:
    return (
        not live.used_nonces.issubset(backup.used_nonces)
        or not live.quarantined_digests.issubset(backup.quarantined_digests)
        or any(k not in backup.revoked_skill_ids for k in live.revoked_skill_ids)
        or any(k not in backup.revoked_skill_refs for k in live.revoked_skill_refs)
        or any(k not in backup.revoked_rights_digests for k in live.revoked_rights_digests)
        or any(k not in backup.revoked_public_ids for k in live.revoked_public_ids)
        or _rec.repo_policies_regressed(live.repo_policies, backup.repo_policies)
        or _rec.o1_policy_regressed(live.o1_policy, backup.o1_policy)
        or live.security_epoch > backup.security_epoch
        or live.next_bundle_sequence > backup.next_bundle_sequence
    )

def restore_policy_store(
    live_policy: PolicyBundleState | None, lock: LockHwmState, backup_policy: PolicyBundleState
) -> tuple[PolicyBundleState, LockHwmState]:
    """Restore policy store, preserving security markers and latching ``reconciliation_required``."""
    _require_pol_lock_v2(backup_policy, lock)
    if live_policy is not None:
        _require_policy_v2(live_policy)
        if live_policy.store_id != backup_policy.store_id or live_policy.owner_id != backup_policy.owner_id:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store_id or owner_id mismatch on policy restore")
    live = live_policy if live_policy is not None else backup_policy
    next_gen = max(lock.trust_generation_hwm, live_policy.trust_generation if live_policy else 0,
                   backup_policy.trust_generation) + 1
    live_max_seq, backup_max_seq = _max_export_sequence(live_policy), _max_export_sequence(backup_policy)
    markers_lost = (live_policy is None or lock.security_markers_unverified or backup_policy.security_markers_unverified
                    or live_policy.security_markers_unverified or live_policy.security_epoch < lock.security_epoch_hwm)
    history_lost = (markers_lost or live_policy is None or live_policy.reconciliation_required
                    or lock.reconciliation_required or live_max_seq > backup_max_seq
                    or lock.export_sequence_hwm > backup_max_seq
                    or not set(live_policy.export_intents).issubset(set(backup_policy.export_intents))
                    or _markers_regressed(live_policy, backup_policy)
                    or lock.security_epoch_hwm > backup_policy.security_epoch)
    merged_intents = (merge_export_intents_on_restore(live_policy.export_intents, backup_policy.export_intents)
                      if live_policy is not None else dict(backup_policy.export_intents))
    for rec in merged_intents.values():
        _rec.validate_retained_intent_skills(rec)
    merged_max = max((r.bundle_sequence for r in merged_intents.values()), default=0)
    next_seq = max(backup_policy.next_bundle_sequence, live.next_bundle_sequence,
                   lock.export_sequence_hwm + 1, live_max_seq + 1, backup_max_seq + 1, merged_max + 1)
    sec_epoch = (min(live.security_epoch, backup_policy.security_epoch) if markers_lost
                 else max(live.security_epoch, backup_policy.security_epoch))
    lock_sec_hwm = max(lock.security_epoch_hwm, live.security_epoch, backup_policy.security_epoch)
    m_repos = (_rec.merge_conservative_repo_policies(live_policy.repo_policies, backup_policy.repo_policies)
               if live_policy is not None else dict(backup_policy.repo_policies))
    m_o1 = (O1LicensePolicy(O1DecisionStatus.UNRESOLVED, None)
            if (live_policy is not None and live_policy.o1_policy != backup_policy.o1_policy)
            else backup_policy.o1_policy)
    return (
        replace(backup_policy, trust_generation=next_gen, next_bundle_sequence=next_seq,
                reconciliation_required=history_lost, security_epoch=sec_epoch, repo_policies=m_repos,
                export_intents=merged_intents, o1_policy=m_o1, used_nonces=backup_policy.used_nonces | live.used_nonces,
                quarantined_digests=backup_policy.quarantined_digests | live.quarantined_digests,
                revoked_skill_ids={**backup_policy.revoked_skill_ids, **live.revoked_skill_ids},
                revoked_skill_refs={**backup_policy.revoked_skill_refs, **live.revoked_skill_refs},
                revoked_rights_digests={**backup_policy.revoked_rights_digests, **live.revoked_rights_digests},
                revoked_public_ids={**backup_policy.revoked_public_ids, **live.revoked_public_ids},
                security_markers_unverified=markers_lost),
        LockHwmState(next_gen, max(lock.export_sequence_hwm, backup_max_seq, merged_max),
                     history_lost, lock_sec_hwm, LOCK_SCHEMA_VERSION, markers_lost))
def reconcile_policy_exports(
    policy: PolicyBundleState, lock: LockHwmState, *,
    observed_manifests: Sequence[PublicBundleManifest], approval: ApprovalMessage,
    channel: ApprovalChannel, now: datetime, additional_revoked_public_ids: Sequence[PublicSkillId] = (),
    known_records: Sequence[ExportedSkillRecord] = (),
    known_records_by_sequence: Mapping[int, Sequence[ExportedSkillRecord]] | None = None,
    unemitted_sequences: Sequence[int] = (), restored_quarantined_digests: Sequence[str] = (),
    restored_revoked_rights_digests: Sequence[str] = (), restored_revoked_skill_ids: Sequence[str] = (),
    restored_revoked_skill_refs: Sequence[SkillRef] = (), security_markers_reverified: bool = False,
) -> tuple[PolicyBundleState, LockHwmState]:
    """Owner reconciliation clearing ``reconciliation_required`` after verifying manifests and lost markers."""
    _require_pol_lock_v2(policy, lock)
    q_digs, r_digs, s_ids, s_refs = _rec.validate_recovery_markers(
        restored_quarantined_digests=restored_quarantined_digests,
        restored_revoked_rights_digests=restored_revoked_rights_digests,
        restored_revoked_skill_ids=restored_revoked_skill_ids,
        restored_revoked_skill_refs=restored_revoked_skill_refs,
        security_markers_reverified=security_markers_reverified)
    needs_rev = (policy.security_markers_unverified or lock.security_markers_unverified
                 or policy.security_epoch < lock.security_epoch_hwm)
    expected_sub = reconcile_subject_id(
        store_id=policy.store_id, trust_generation=policy.trust_generation, observed_manifests=observed_manifests,
        additional_revoked_public_ids=additional_revoked_public_ids, known_records=known_records,
        known_records_by_sequence=known_records_by_sequence, unemitted_sequences=unemitted_sequences,
        restored_quarantined_digests=q_digs, restored_revoked_rights_digests=r_digs,
        restored_revoked_skill_ids=s_ids, restored_revoked_skill_refs=s_refs,
        security_markers_reverified=security_markers_reverified,
        repo_policies=policy.repo_policies, o1_policy=policy.o1_policy)
    err = _rec.validate_reconcile_approval_fields(
        approval=approval, channel=channel, store_id=policy.store_id, owner_id=policy.owner_id,
        trust_generation=policy.trust_generation, risk_policy_version=policy.risk_policy_version,
        used_nonces=policy.used_nonces, now=now, expected_subject=expected_sub)
    if err is not None:
        raise reject(RejectCode[err])
    hwm = max(lock.export_sequence_hwm, _max_export_sequence(policy), policy.next_bundle_sequence - 1)
    rec_intents, rec_revs, max_seq = _rec.collect_manifest_reconciliation(
        observed_manifests=observed_manifests, existing_intents=policy.export_intents,
        existing_rev_public_ids=policy.revoked_public_ids, expected_hwm=hwm, known_records=known_records,
        known_records_by_sequence=known_records_by_sequence, unemitted_sequences=unemitted_sequences,
        additional_revoked_public_ids=additional_revoked_public_ids)
    rec_ts = max((m.published_at for m in observed_manifests), default=_DEFAULT_EPOCH_TS)
    rec_q, rec_r, rec_sid, rec_sref, added = _rec.apply_and_verify_recovered_markers(
        needs_marker_reverify=needs_rev, security_epoch=policy.security_epoch,
        security_epoch_hwm=lock.security_epoch_hwm, security_markers_reverified=security_markers_reverified,
        q_digs=q_digs, r_digs=r_digs, s_ids=s_ids, s_refs=s_refs,
        additional_revoked_public_ids=additional_revoked_public_ids, reconciled_ts=rec_ts,
        cur_quarantined=policy.quarantined_digests, cur_rights=policy.revoked_rights_digests,
        cur_sids=policy.revoked_skill_ids, cur_srefs=policy.revoked_skill_refs,
        reconciled_revs=rec_revs, existing_rev_pids=policy.revoked_public_ids)
    sec_epoch = max(lock.security_epoch_hwm, policy.security_epoch + added)
    return (replace(policy, reconciliation_required=False, security_markers_unverified=False,
                    next_bundle_sequence=max(policy.next_bundle_sequence, max_seq + 1),
                    used_nonces=policy.used_nonces | {approval.nonce}, export_intents=rec_intents,
                    quarantined_digests=rec_q, revoked_rights_digests=rec_r, revoked_skill_ids=rec_sid,
                    revoked_skill_refs=rec_sref, revoked_public_ids=rec_revs, security_epoch=sec_epoch),
            replace(lock, export_sequence_hwm=max_seq, reconciliation_required=False,
                    security_markers_unverified=False, security_epoch_hwm=sec_epoch))
