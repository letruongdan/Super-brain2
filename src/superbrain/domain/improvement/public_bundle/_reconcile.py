"""Helper routines for public bundle restore marker validation and reconciliation."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import datetime

from superbrain.core._kernel_approval import (
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
)
from superbrain.core._kernel_base import require_opaque_id, require_positive_int, require_sha256_digest
from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle.models import (
    ExportedSkillRecord,
    ExportIntentRecord,
    ExportIntentStatus,
    PublicBundleManifest,
    PublicSkillId,
    ResourceExportMapping,
    RevocationReasonCode,
    SkillRef,
)


def validate_recovery_markers(
    *, restored_quarantined_digests: Sequence[str], restored_revoked_rights_digests: Sequence[str],
    restored_revoked_skill_ids: Sequence[str], restored_revoked_skill_refs: Sequence[SkillRef],
    security_markers_reverified: bool,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[SkillRef, ...]]:
    """Validate optional cold-restore security marker recovery inputs fail-closed."""
    if type(security_markers_reverified) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, "security_markers_reverified must be bool")
    q_digs = tuple(sorted({require_sha256_digest(d) for d in restored_quarantined_digests}))
    r_digs = tuple(sorted({require_sha256_digest(d) for d in restored_revoked_rights_digests}))
    s_ids = tuple(sorted({require_opaque_id(s, label="skill_id") for s in restored_revoked_skill_ids}))
    for ref in restored_revoked_skill_refs:
        if not isinstance(ref, SkillRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid SkillRef in restored_revoked_skill_refs")
    s_refs = tuple(sorted(
        set(restored_revoked_skill_refs), key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest)))
    return q_digs, r_digs, s_ids, s_refs


def _index_known_records(known_records: Sequence[ExportedSkillRecord]) -> dict[PublicSkillId, ExportedSkillRecord]:
    by_pid: dict[PublicSkillId, ExportedSkillRecord] = {}
    for krec in known_records:
        if not isinstance(krec, ExportedSkillRecord):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid ExportedSkillRecord")
        if krec.public_id in by_pid and by_pid[krec.public_id] != krec:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "ambiguous known_records entry for public_id")
        by_pid[krec.public_id] = krec
    return by_pid


def reconcile_subject_id(
    *, store_id: str, trust_generation: int, observed_manifests: Sequence[PublicBundleManifest],
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
    known_records: Sequence[ExportedSkillRecord] = (),
    restored_quarantined_digests: Sequence[str] = (), restored_revoked_rights_digests: Sequence[str] = (),
    restored_revoked_skill_ids: Sequence[str] = (), restored_revoked_skill_refs: Sequence[SkillRef] = (),
    security_markers_reverified: bool = False,
) -> str:
    """Compute canonical ``policy_change`` subject ID for reconciling lost policy export history."""
    require_opaque_id(store_id, label="store_id")
    require_positive_int(trust_generation)
    q_digs, r_digs, s_ids, s_refs = validate_recovery_markers(
        restored_quarantined_digests=restored_quarantined_digests,
        restored_revoked_rights_digests=restored_revoked_rights_digests,
        restored_revoked_skill_ids=restored_revoked_skill_ids,
        restored_revoked_skill_refs=restored_revoked_skill_refs,
        security_markers_reverified=security_markers_reverified)
    by_pid = _index_known_records(known_records)
    digests = sorted((m.bundle_sequence, m.target_destination, m.manifest_digest()) for m in observed_manifests)
    payload: dict[str, JsonValue] = {
        "kind": "public_bundle_export_reconcile", "store_id": store_id, "trust_generation": trust_generation,
        "observed_manifests": [{"bundle_sequence": s, "destination": d, "manifest_digest": g} for s, d, g in digests],
        "additional_revoked_public_ids": [x for x in sorted(pid.canonical_id for pid in additional_revoked_public_ids)],
    }
    if by_pid:
        payload["known_records"] = [
            {
                "public_id": rec.public_id.canonical_id,
                "source_skill_ref": rec.source_skill_ref.to_dict(),
                "resource_mappings": [
                    {"bundle_path": m.bundle_path, "source_resource_digest": m.source_resource_digest,
                     "filtered_digest": m.filtered_digest}
                    for m in sorted(rec.resource_mappings, key=lambda m: m.bundle_path)
                ],
            }
            for rec in sorted(
                by_pid.values(),
                key=lambda r: (r.public_id.canonical_id, r.source_skill_ref.skill_id,
                               r.source_skill_ref.revision_epoch, r.source_skill_ref.revision,
                               r.source_skill_ref.digest),
            )
        ]
    if q_digs or r_digs or s_ids or s_refs or security_markers_reverified:
        payload["restored_quarantined_digests"] = list(q_digs)
        payload["restored_revoked_rights_digests"] = list(r_digs)
        payload["restored_revoked_skill_ids"] = list(s_ids)
        payload["restored_revoked_skill_refs"] = [r.to_dict() for r in s_refs]
        payload["security_markers_reverified"] = security_markers_reverified
    validate_json(payload, reject_floats=True)
    return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()


def reconcile_manifest_entry(
    manifest: PublicBundleManifest, *, by_public_id: Mapping[PublicSkillId, ExportedSkillRecord],
    revoked_public_ids: (
        Mapping[PublicSkillId, tuple[RevocationReasonCode, str]] | AbstractSet[PublicSkillId] | Sequence[PublicSkillId]
    ) = (),
) -> ExportIntentRecord:
    """Reconstruct an ``ExportIntentRecord`` from a published bundle manifest with authoritative mappings."""
    rev_set = set(revoked_public_ids)
    skills: list[ExportedSkillRecord] = []
    for entry in manifest.skills:
        if entry.public_id in by_public_id:
            rec = by_public_id[entry.public_id]
            exp_res = sorted((r.bundle_path, r.sha256) for r in entry.resources)
            got_res = sorted((m.bundle_path, m.filtered_digest) for m in rec.resource_mappings)
            if len(rec.resource_mappings) != len(entry.resources) or exp_res != got_res:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "known_record resource mismatch")
            skills.append(rec)
        elif entry.public_id in rev_set:
            skills.append(ExportedSkillRecord(
                SkillRef(f"reconciled-{entry.public_id.public_name}", 0, 1, entry.public_id.bundle_digest),
                entry.public_id, tuple(ResourceExportMapping(r.bundle_path, r.sha256, r.sha256)
                                       for r in entry.resources)))
        else:
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE,
                "unmapped exported skill requires authoritative known_records or explicit revocation",
            )
    return ExportIntentRecord(
        export_id=f"reconciled-seq-{manifest.bundle_sequence}", bundle_sequence=manifest.bundle_sequence,
        destination=manifest.target_destination, manifest_digest=manifest.manifest_digest(),
        status=ExportIntentStatus.EXPORTED, skills=tuple(skills), revocations_included=manifest.revocations,
        created_at=manifest.published_at, completed_at=manifest.published_at)


def validate_reconcile_approval_fields(
    *, approval: ApprovalMessage, channel: ApprovalChannel, store_id: str, owner_id: str,
    trust_generation: int, risk_policy_version: int, used_nonces: Iterable[str], now: datetime, expected_subject: str,
) -> str | None:
    """Return failing ``RejectCode`` name for reconciliation approvals, or ``None`` if valid."""
    if channel not in SIGNER_CHANNELS:
        return "APPROVAL_CHANNEL_DISALLOWED"
    if (approval.action is not ApprovalAction.POLICY_CHANGE or approval.risk_level is not RiskLevel.HIGH
            or approval.recovery_scope is not RecoveryScope.NONE or bool(approval.target_files)
            or approval.store_id != store_id or approval.owner_id != owner_id
            or approval.nonce in used_nonces):
        return "APPROVAL_INVALID"
    for bad, code in (
        (approval.trust_generation != trust_generation, "APPROVAL_TRUST_GENERATION_MISMATCH"),
        (approval.risk_policy_version != risk_policy_version, "APPROVAL_POLICY_VERSION_MISMATCH"),
        (now >= approval.expires_at, "APPROVAL_EXPIRED"),
        (approval.subject_id != expected_subject, "APPROVAL_SUBJECT_MISMATCH"),
    ):
        if bad:
            return code
    return None

def collect_manifest_reconciliation(
    *, observed_manifests: Sequence[PublicBundleManifest], existing_intents: Mapping[str, ExportIntentRecord],
    existing_rev_public_ids: Mapping[PublicSkillId, tuple[RevocationReasonCode, str]],
    expected_hwm: int, known_records: Sequence[ExportedSkillRecord],
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
) -> tuple[dict[str, ExportIntentRecord], dict[PublicSkillId, tuple[RevocationReasonCode, str]], int]:
    """Validate manifest sequence continuity against HWM and gather reconciled intents and revocations."""
    reconciled_intents = dict(existing_intents)
    by_seq = {rec.bundle_sequence: rec for rec in reconciled_intents.values()}
    reconciled_revs = dict(existing_rev_public_ids)
    max_seq = expected_hwm
    by_pid = _index_known_records(known_records)
    known_rev_pids = (
        set(existing_rev_public_ids)
        | set(additional_revoked_public_ids)
        | {rev.public_id for m in observed_manifests for rev in m.revocations}
    )
    for manifest in sorted(observed_manifests, key=lambda m: m.bundle_sequence):
        if expected_hwm > 0 and manifest.bundle_sequence > expected_hwm:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "observed manifest sequence exceeds export HWM")
        existing = by_seq.get(manifest.bundle_sequence)
        if existing is not None:
            if existing.manifest_digest != manifest.manifest_digest():
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "observed manifest conflicts with retained export record")
        else:
            rec = reconcile_manifest_entry(manifest, by_public_id=by_pid, revoked_public_ids=known_rev_pids)
            if rec.export_id in reconciled_intents:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciled export_id collision")
            reconciled_intents[rec.export_id], by_seq[manifest.bundle_sequence] = rec, rec
        for rev in manifest.revocations:
            reconciled_revs.setdefault(rev.public_id, (rev.reason_code, rev.revoked_at))
        max_seq = max(max_seq, manifest.bundle_sequence)
    if (max_seq > 0 and (len(by_seq) != max_seq or any(s < 1 or s > max_seq for s in by_seq))) or (
        max_seq <= 0 and by_seq
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciliation missing contiguous bundle sequence coverage")
    return reconciled_intents, reconciled_revs, max_seq


def verify_marker_recovery(
    *, needs_marker_reverify: bool, epoch_regressed: bool, security_markers_reverified: bool,
    supplied_recovery: bool, markers_changed: bool,
) -> None:
    """Enforce cold-restore and lost-marker verification before clearing reconciliation lock."""
    if not needs_marker_reverify:
        return
    if not security_markers_reverified:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "cold restore requires signed security_markers_reverified")
    if (epoch_regressed or supplied_recovery) and not markers_changed:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "lost security markers require newly recovered marker evidence")
