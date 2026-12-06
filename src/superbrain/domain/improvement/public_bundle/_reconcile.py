"""Helper routines for public bundle restore marker validation and reconciliation."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import replace
from datetime import datetime

from superbrain.core import _kernel_approval as _ka
from superbrain.core._kernel_base import require_opaque_id, require_positive_int, require_sha256_digest
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import models as _m
from superbrain.domain.improvement.public_bundle._guards import (
    o1_policy_regressed as o1_policy_regressed,
)
from superbrain.domain.improvement.public_bundle._guards import (
    repo_policies_regressed as repo_policies_regressed,
)
from superbrain.domain.improvement.public_bundle._guards import (
    require_aware_datetime,
    require_non_str_sequence,
)

_DEFAULT_EPOCH_TS = "1970-01-01T00:00:00.000000Z"
_UNEMITTED_DEST = "unemitted.invalid/withdrawn"
_ZERO_DIGEST = "sha256:" + "0" * 64

def merge_conservative_repo_policies(
    live_policies: Mapping[str, _m.RepoExportPolicy], backup_policies: Mapping[str, _m.RepoExportPolicy],
) -> dict[str, _m.RepoExportPolicy]:
    """Merge repo egress policies conservatively on warm restore (intersection, logical AND of egress flags)."""
    out: dict[str, _m.RepoExportPolicy] = {}
    for rid, live_p in live_policies.items():
        bkp_p = backup_policies.get(rid)
        if bkp_p is None:
            continue
        out[rid] = _m.RepoExportPolicy(
            repo_id=rid, owner_id=live_p.owner_id,
            provider_egress=(live_p.provider_egress and bkp_p.provider_egress),
            public_export_allowed=(live_p.public_export_allowed and bkp_p.public_export_allowed),
        )
    return out

def validate_intent_skills_closure(
    manifest: _m.PublicBundleManifest, skills: Sequence[_m.ExportedSkillRecord],
) -> None:
    """Verify 1-to-1 bijection between manifest entries/resources and internal ``ExportedSkillRecord`` closure."""
    if not isinstance(manifest, _m.PublicBundleManifest):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid manifest")
    manifest.__post_init__()
    _chk_seq(skills, "skills")
    if len(skills) != len(manifest.skills):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")
    by_pid: dict[_m.PublicSkillId, _m.ExportedSkillRecord] = {}
    seen_refs: set[_m.SkillRef] = set()
    for rec in skills:
        if not isinstance(rec, _m.ExportedSkillRecord):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")
        rec.__post_init__()
        if rec.public_id in by_pid or rec.source_skill_ref in seen_refs:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")
        by_pid[rec.public_id] = rec
        seen_refs.add(rec.source_skill_ref)
    for entry in manifest.skills:
        matched = by_pid.get(entry.public_id)
        if (matched is None or len(matched.resource_mappings) != len(entry.resources)
                or len({m.bundle_path for m in matched.resource_mappings}) != len(matched.resource_mappings)
                or sorted((r.bundle_path, r.sha256) for r in entry.resources)
                != sorted((m.bundle_path, m.filtered_digest) for m in matched.resource_mappings)):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")

def validate_retained_intent_skills(rec: _m.ExportIntentRecord) -> None:
    """Validate non-withdrawn retained export intent skills closure even when its manifest is absent."""
    if not isinstance(rec, _m.ExportIntentRecord):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid export intent record")
    rec.validate_header()
    if rec.status is _m.ExportIntentStatus.UNEMITTED_WITHDRAWN:
        if rec.completed_at is not None or rec.skills:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "withdrawn export intent cannot carry completion or skills")
        return
    if not rec.skills:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")
    seen_pids: set[_m.PublicSkillId] = set()
    seen_refs: set[_m.SkillRef] = set()
    for srec in rec.skills:
        if (not isinstance(srec, _m.ExportedSkillRecord) or srec.public_id in seen_pids
                or srec.source_skill_ref in seen_refs or not srec.resource_mappings
                or len({m.bundle_path for m in srec.resource_mappings}) != len(srec.resource_mappings)):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skills closure mismatch with manifest")
        srec.__post_init__()
        seen_pids.add(srec.public_id)
        seen_refs.add(srec.source_skill_ref)

def _chk_seq(value: object, label: str) -> None:
    require_non_str_sequence(value, label=label)

def _chk_manifests_and_pids(observed_manifests: object, additional_revoked_public_ids: object) -> None:
    _chk_seq(observed_manifests, "observed_manifests")
    _chk_seq(additional_revoked_public_ids, "additional_revoked_public_ids")
    assert isinstance(observed_manifests, Sequence) and isinstance(additional_revoked_public_ids, Sequence)
    for m in observed_manifests:
        if not isinstance(m, _m.PublicBundleManifest):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid observed_manifest")
        m.__post_init__()
    for p in additional_revoked_public_ids:
        if not isinstance(p, _m.PublicSkillId):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid PublicSkillId")
        p.__post_init__()
def _chk_rev_map(rmap: object, ktype: type[object]) -> None:
    if not isinstance(rmap, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocation map")
    for k, rv in rmap.items():
        if (not isinstance(k, ktype) or type(rv) is not tuple or len(rv) != 2
                or not isinstance(rv[0], _m.RevocationReasonCode)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid revocation entry")
        require_canonical_timestamp(rv[1])
        if isinstance(k, (_m.SkillRef, _m.PublicSkillId)):
            k.__post_init__()

def _chk_intent_map(export_intents: object, label: str = "export_intents") -> None:
    if not isinstance(export_intents, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    for ek, rec in export_intents.items():
        if not isinstance(ek, str) or not isinstance(rec, _m.ExportIntentRecord) or ek != rec.export_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "export_intents key mismatch")
        rec.validate_header()

def validate_recovery_markers(
    *, restored_quarantined_digests: Sequence[str], restored_revoked_rights_digests: Sequence[str],
    restored_revoked_skill_ids: Sequence[str], restored_revoked_skill_refs: Sequence[_m.SkillRef],
    security_markers_reverified: bool,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[_m.SkillRef, ...]]:
    """Validate optional cold-restore security marker recovery inputs fail-closed."""
    if type(security_markers_reverified) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, "security_markers_reverified must be bool")
    for label, seq in (
        ("restored_quarantined_digests", restored_quarantined_digests),
        ("restored_revoked_rights_digests", restored_revoked_rights_digests),
        ("restored_revoked_skill_ids", restored_revoked_skill_ids),
        ("restored_revoked_skill_refs", restored_revoked_skill_refs),
    ):
        _chk_seq(seq, label)
    q_digs = tuple(sorted({require_sha256_digest(d) for d in restored_quarantined_digests}))
    r_digs = tuple(sorted({require_sha256_digest(d) for d in restored_revoked_rights_digests}))
    s_ids = tuple(sorted({require_opaque_id(s, label="skill_id") for s in restored_revoked_skill_ids}))
    for r in restored_revoked_skill_refs:
        if not isinstance(r, _m.SkillRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid SkillRef in restored_revoked_skill_refs")
        r.__post_init__()
    return q_digs, r_digs, s_ids, tuple(sorted(
        set(restored_revoked_skill_refs), key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest)))
def _index_known_records(
    known_records: Sequence[_m.ExportedSkillRecord],
) -> dict[_m.PublicSkillId, _m.ExportedSkillRecord]:
    _chk_seq(known_records, "known_records")
    by_pid: dict[_m.PublicSkillId, _m.ExportedSkillRecord] = {}
    for krec in known_records:
        if not isinstance(krec, _m.ExportedSkillRecord):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid ExportedSkillRecord")
        krec.__post_init__()
        if krec.public_id in by_pid and by_pid[krec.public_id] != krec:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "ambiguous known_records entry for public_id")
        by_pid[krec.public_id] = krec
    return by_pid

def _index_known_records_by_sequence(
    known_records_by_sequence: Mapping[int, Sequence[_m.ExportedSkillRecord]] | None,
) -> dict[int, dict[_m.PublicSkillId, _m.ExportedSkillRecord]]:
    out: dict[int, dict[_m.PublicSkillId, _m.ExportedSkillRecord]] = {}
    if known_records_by_sequence is None:
        return out
    if not isinstance(known_records_by_sequence, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid known_records_by_sequence")
    for seq, recs in known_records_by_sequence.items():
        if type(seq) is not int or seq < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "sequence key in known_records_by_sequence must be positive int")
        if idx := _index_known_records(recs):
            out[seq] = idx
    return out

def _validate_unemitted_sequences(unemitted_sequences: Sequence[int]) -> tuple[int, ...]:
    _chk_seq(unemitted_sequences, "unemitted_sequences")
    if any(type(seq) is not int or seq < 1 for seq in unemitted_sequences):
        raise BrainError(ErrorCode.INVALID_INPUT, "unemitted_sequences must contain positive strict ints")
    return tuple(sorted(set(unemitted_sequences)))

def _record_payload(rec: _m.ExportedSkillRecord) -> dict[str, JsonValue]:
    return {"public_id": rec.public_id.canonical_id, "source_skill_ref": rec.source_skill_ref.to_dict(),
            "resource_mappings": [{"bundle_path": m.bundle_path, "source_resource_digest": m.source_resource_digest,
                                   "filtered_digest": m.filtered_digest}
                                  for m in sorted(rec.resource_mappings, key=lambda m: m.bundle_path)]}

def _rec_sort_key(r: _m.ExportedSkillRecord) -> tuple[str, str, int, int, str]:
    return (r.public_id.canonical_id, r.source_skill_ref.skill_id,
            r.source_skill_ref.revision_epoch, r.source_skill_ref.revision, r.source_skill_ref.digest)

def reconcile_subject_id(
    *, store_id: str, trust_generation: int, observed_manifests: Sequence[_m.PublicBundleManifest],
    additional_revoked_public_ids: Sequence[_m.PublicSkillId] = (),
    known_records: Sequence[_m.ExportedSkillRecord] = (),
    known_records_by_sequence: Mapping[int, Sequence[_m.ExportedSkillRecord]] | None = None,
    unemitted_sequences: Sequence[int] = (),
    restored_quarantined_digests: Sequence[str] = (), restored_revoked_rights_digests: Sequence[str] = (),
    restored_revoked_skill_ids: Sequence[str] = (), restored_revoked_skill_refs: Sequence[_m.SkillRef] = (),
    security_markers_reverified: bool = False,
    repo_policies: Mapping[str, _m.RepoExportPolicy] | None = None,
    o1_policy: _m.O1LicensePolicy | None = None,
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
    by_seq_pid = _index_known_records_by_sequence(known_records_by_sequence)
    unemitted = _validate_unemitted_sequences(unemitted_sequences)
    _chk_manifests_and_pids(observed_manifests, additional_revoked_public_ids)
    obs_list = list(observed_manifests)
    add_pids = list(additional_revoked_public_ids)
    digests = sorted((m.bundle_sequence, m.target_destination, m.manifest_digest()) for m in obs_list)
    payload: dict[str, JsonValue] = {
        "kind": "public_bundle_export_reconcile", "store_id": store_id, "trust_generation": trust_generation,
        "observed_manifests": [{"bundle_sequence": s, "destination": d, "manifest_digest": g} for s, d, g in digests],
        "additional_revoked_public_ids": [x for x in sorted(pid.canonical_id for pid in add_pids)],
    }
    if by_pid:
        payload["known_records"] = [_record_payload(rec) for rec in sorted(by_pid.values(), key=_rec_sort_key)]
    if by_seq_pid:
        payload["known_records_by_sequence"] = [
            {"bundle_sequence": seq, "records": [_record_payload(r) for r in sorted(rmap.values(), key=_rec_sort_key)]}
            for seq, rmap in sorted(by_seq_pid.items())
        ]
    if unemitted:
        payload["unemitted_sequences"] = list(unemitted)
    if q_digs or r_digs or s_ids or s_refs or security_markers_reverified:
        payload["restored_quarantined_digests"] = list(q_digs)
        payload["restored_revoked_rights_digests"] = list(r_digs)
        payload["restored_revoked_skill_ids"] = list(s_ids)
        payload["restored_revoked_skill_refs"] = [r.to_dict() for r in s_refs]
        payload["security_markers_reverified"] = security_markers_reverified
    if repo_policies is not None:
        _validate_repo_policies(repo_policies)
        payload["repo_policies"] = [
            {"mapping_key": k, "repo_id": p.repo_id, "owner_id": p.owner_id,
             "provider_egress": p.provider_egress, "public_export_allowed": p.public_export_allowed}
            for k, p in sorted(repo_policies.items())
        ]
    if o1_policy is not None:
        if not isinstance(o1_policy, _m.O1LicensePolicy):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid o1_policy")
        o1_policy.__post_init__()
        payload["o1_policy"] = {
            "decision_status": o1_policy.decision_status.value, "bundle_license_spdx": o1_policy.bundle_license_spdx,
            "compatible_resource_licenses": [*sorted(o1_policy.compatible_resource_licenses)],
        }
    validate_json(payload, reject_floats=True)
    return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()

def reconcile_manifest_entry(
    manifest: _m.PublicBundleManifest, *, by_public_id: Mapping[_m.PublicSkillId, _m.ExportedSkillRecord],
    revoked_public_ids: Mapping[_m.PublicSkillId, tuple[_m.RevocationReasonCode, str]]
    | AbstractSet[_m.PublicSkillId] | Sequence[_m.PublicSkillId] = (),
) -> _m.ExportIntentRecord:
    """Reconstruct an ``ExportIntentRecord`` from a published bundle manifest with authoritative mappings."""
    if not isinstance(manifest, _m.PublicBundleManifest):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid manifest")
    manifest.__post_init__()
    if not isinstance(by_public_id, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid by_public_id mapping")
    rev_set: set[_m.PublicSkillId] = set()
    if isinstance(revoked_public_ids, (str, bytes, bytearray, memoryview)) or not isinstance(
        revoked_public_ids, (Mapping, AbstractSet, Sequence)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid revoked_public_ids")
    for p in revoked_public_ids:
        if not isinstance(p, _m.PublicSkillId):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid PublicSkillId")
        p.__post_init__()
        rev_set.add(p)
    skills: list[_m.ExportedSkillRecord] = []
    for entry in manifest.skills:
        if entry.public_id in by_public_id:
            rec = by_public_id[entry.public_id]
            if not isinstance(rec, _m.ExportedSkillRecord):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid ExportedSkillRecord")
            rec.__post_init__()
            exp_res = sorted((r.bundle_path, r.sha256) for r in entry.resources)
            got_res = sorted((m.bundle_path, m.filtered_digest) for m in rec.resource_mappings)
            if len(rec.resource_mappings) != len(entry.resources) or exp_res != got_res:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "known_record resource mismatch")
            skills.append(rec)
        elif entry.public_id in rev_set:
            skills.append(_m.ExportedSkillRecord(
                _m.SkillRef(f"reconciled-{entry.public_id.public_name}", 0, 1, entry.public_id.bundle_digest),
                entry.public_id, tuple(_m.ResourceExportMapping(r.bundle_path, r.sha256, r.sha256)
                                       for r in entry.resources)))
        else:
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE,
                "unmapped exported skill requires known_records or revocation",
            )
    skills_tuple = tuple(skills)
    validate_intent_skills_closure(manifest, skills_tuple)
    return _m.ExportIntentRecord(
        f"reconciled-seq-{manifest.bundle_sequence}", manifest.bundle_sequence, manifest.target_destination,
        manifest.manifest_digest(), _m.ExportIntentStatus.EXPORTED, skills_tuple,
        manifest.revocations, manifest.published_at, manifest.published_at)

def validate_reconcile_approval_fields(
    *, approval: _ka.ApprovalMessage, channel: _ka.ApprovalChannel, store_id: str, owner_id: str,
    trust_generation: int, risk_policy_version: int, used_nonces: Iterable[str], now: datetime, expected_subject: str,
) -> str | None:
    """Return failing ``RejectCode`` name for reconciliation approvals, or ``None`` if valid."""
    if type(channel) is not _ka.ApprovalChannel or not isinstance(approval, _ka.ApprovalMessage):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid approval or channel")
    require_aware_datetime(now, label="now")
    if not isinstance(used_nonces, Iterable) or isinstance(used_nonces, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid used_nonces")
    require_aware_datetime(approval.expires_at, label="approval.expires_at")
    if channel not in _ka.SIGNER_CHANNELS:
        return "APPROVAL_CHANNEL_DISALLOWED"
    if (approval.action is not _ka.ApprovalAction.POLICY_CHANGE or approval.risk_level is not _ka.RiskLevel.HIGH
            or approval.recovery_scope is not _ka.RecoveryScope.NONE or bool(approval.target_files)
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
    *, observed_manifests: Sequence[_m.PublicBundleManifest], existing_intents: Mapping[str, _m.ExportIntentRecord],
    existing_rev_public_ids: Mapping[_m.PublicSkillId, tuple[_m.RevocationReasonCode, str]],
    expected_hwm: int, known_records: Sequence[_m.ExportedSkillRecord],
    known_records_by_sequence: Mapping[int, Sequence[_m.ExportedSkillRecord]] | None = None,
    unemitted_sequences: Sequence[int] = (),
    additional_revoked_public_ids: Sequence[_m.PublicSkillId] = (),
) -> tuple[dict[str, _m.ExportIntentRecord], dict[_m.PublicSkillId, tuple[_m.RevocationReasonCode, str]], int]:
    """Validate manifest sequence continuity against HWM and gather reconciled intents and revocations."""
    _chk_manifests_and_pids(observed_manifests, additional_revoked_public_ids)
    _chk_intent_map(existing_intents, "existing_intents")
    _chk_rev_map(existing_rev_public_ids, _m.PublicSkillId)
    if type(expected_hwm) is not int or expected_hwm < 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid reconciliation state inputs")
    reconciled_intents = dict(existing_intents)
    by_seq, reconciled_revs = dict[int, _m.ExportIntentRecord](), dict(existing_rev_public_ids)
    for rec in reconciled_intents.values():
        validate_retained_intent_skills(rec)
        if rec.bundle_sequence in by_seq:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence in export_intents")
        by_seq[rec.bundle_sequence] = rec
    max_seq, by_pid = expected_hwm, _index_known_records(known_records)
    by_seq_pid = _index_known_records_by_sequence(known_records_by_sequence)
    unemitted = _validate_unemitted_sequences(unemitted_sequences)
    known_rev_pids = (set(existing_rev_public_ids) | set(additional_revoked_public_ids)
                      | {rev.public_id for m in observed_manifests for rev in m.revocations})
    for manifest in sorted(observed_manifests, key=lambda m: m.bundle_sequence):
        if expected_hwm > 0 and manifest.bundle_sequence > expected_hwm:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "observed manifest sequence exceeds export HWM")
        existing = by_seq.get(manifest.bundle_sequence)
        if existing is not None and existing.status is not _m.ExportIntentStatus.UNEMITTED_WITHDRAWN:
            if existing.manifest_digest != manifest.manifest_digest():
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "observed manifest conflicts with retained export record")
            validate_intent_skills_closure(manifest, existing.skills)
            if existing.status is _m.ExportIntentStatus.MAYBE_EXPORTED:
                upd = replace(existing, status=_m.ExportIntentStatus.EXPORTED, completed_at=manifest.published_at)
                reconciled_intents[existing.export_id], by_seq[manifest.bundle_sequence] = upd, upd
        else:
            eff_map = {**by_pid, **by_seq_pid.get(manifest.bundle_sequence, {})}
            rec = reconcile_manifest_entry(manifest, by_public_id=eff_map, revoked_public_ids=known_rev_pids)
            if rec.export_id in reconciled_intents and (existing is None or rec.export_id != existing.export_id):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciled export_id collision")
            if existing is not None:
                reconciled_intents.pop(existing.export_id)
            reconciled_intents[rec.export_id], by_seq[manifest.bundle_sequence] = rec, rec
        for rev in manifest.revocations:
            reconciled_revs.setdefault(rev.public_id, (rev.reason_code, rev.revoked_at))
        max_seq = max(max_seq, manifest.bundle_sequence)
    observed_seqs = {m.bundle_sequence for m in observed_manifests}
    if any(rec.status is _m.ExportIntentStatus.EXPORTED and seq not in observed_seqs for seq, rec in by_seq.items()):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciliation missing observed manifest for exported sequence")
    for u_seq in unemitted:
        if expected_hwm > 0 and u_seq > expected_hwm:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "unemitted sequence exceeds export HWM")
        prev_u = by_seq.get(u_seq)
        if prev_u is not None:
            if prev_u.status is _m.ExportIntentStatus.UNEMITTED_WITHDRAWN and u_seq not in observed_seqs:
                max_seq = max(max_seq, u_seq)
                continue
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE,
                "unemitted sequence conflicts with observed or retained export",
            )
        u_id = f"reconciled-unemitted-seq-{u_seq}"
        if u_id in reconciled_intents:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciled export_id collision")
        u_rec = _m.ExportIntentRecord(u_id, u_seq, _UNEMITTED_DEST, _ZERO_DIGEST,
                                      _m.ExportIntentStatus.UNEMITTED_WITHDRAWN, (), (), _DEFAULT_EPOCH_TS, None)
        reconciled_intents[u_id], by_seq[u_seq] = u_rec, u_rec
        max_seq = max(max_seq, u_seq)
    if (max_seq > 0 and (len(by_seq) != max_seq or any(s < 1 or s > max_seq for s in by_seq))) or (
        max_seq <= 0 and by_seq
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "reconciliation missing contiguous bundle sequence coverage")
    return reconciled_intents, reconciled_revs, max_seq
def apply_and_verify_recovered_markers(
    *, needs_marker_reverify: bool, security_epoch: int, security_epoch_hwm: int, security_markers_reverified: bool,
    q_digs: Sequence[str], r_digs: Sequence[str], s_ids: Sequence[str], s_refs: Sequence[_m.SkillRef],
    additional_revoked_public_ids: Sequence[_m.PublicSkillId], reconciled_ts: str, cur_quarantined: AbstractSet[str],
    cur_rights: Mapping[str, tuple[_m.RevocationReasonCode, str]],
    cur_sids: Mapping[str, tuple[_m.RevocationReasonCode, str]],
    cur_srefs: Mapping[_m.SkillRef, tuple[_m.RevocationReasonCode, str]],
    reconciled_revs: dict[_m.PublicSkillId, tuple[_m.RevocationReasonCode, str]],
    existing_rev_pids: Mapping[_m.PublicSkillId, tuple[_m.RevocationReasonCode, str]],
) -> tuple[frozenset[str], dict[str, tuple[_m.RevocationReasonCode, str]],
           dict[str, tuple[_m.RevocationReasonCode, str]],
           dict[_m.SkillRef, tuple[_m.RevocationReasonCode, str]], int]:
    """Merge recovered security markers and verify sufficient new evidence when epochs regressed."""
    for pid in additional_revoked_public_ids:
        reconciled_revs.setdefault(pid, (_m.RevocationReasonCode.OWNER_REVOKED, reconciled_ts))
    rec_q = frozenset(cur_quarantined) | set(q_digs)
    rec_r, rec_sid, rec_sref = dict(cur_rights), dict(cur_sids), dict(cur_srefs)
    [rec_r.setdefault(d, (_m.RevocationReasonCode.DISTRIBUTION_RIGHTS_REVOKED, reconciled_ts)) for d in r_digs]
    [rec_sid.setdefault(s, (_m.RevocationReasonCode.OWNER_REVOKED, reconciled_ts)) for s in s_ids]
    [rec_sref.setdefault(r, (_m.RevocationReasonCode.OWNER_REVOKED, reconciled_ts)) for r in s_refs]
    added = (len(rec_q - set(cur_quarantined)) + (len(rec_r) - len(cur_rights)) + (len(rec_sid) - len(cur_sids))
             + (len(rec_sref) - len(cur_srefs)) + (len(reconciled_revs) - len(existing_rev_pids)))
    verify_marker_recovery(
        needs_marker_reverify=needs_marker_reverify, epoch_regressed=(security_epoch < security_epoch_hwm),
        security_markers_reverified=security_markers_reverified,
        supplied_recovery=bool(q_digs or r_digs or s_ids or s_refs or additional_revoked_public_ids),
        markers_changed=(added > 0), required_new_markers=max(0, security_epoch_hwm - security_epoch),
        added_marker_count=added)
    return rec_q, rec_r, rec_sid, rec_sref, added

def verify_marker_recovery(
    *, needs_marker_reverify: bool, epoch_regressed: bool, security_markers_reverified: bool,
    supplied_recovery: bool, markers_changed: bool, required_new_markers: int = 0, added_marker_count: int = 0,
) -> None:
    """Enforce cold-restore and lost-marker verification before clearing reconciliation lock."""
    if not needs_marker_reverify:
        return
    if not security_markers_reverified:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "cold restore requires signed security_markers_reverified")
    if (epoch_regressed or supplied_recovery) and not markers_changed:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "lost security markers require newly recovered marker evidence")
    if epoch_regressed and added_marker_count < required_new_markers:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "recovered markers insufficient for lost security epochs")

def _validate_repo_policies(repo_policies: object) -> None:
    if not isinstance(repo_policies, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid repo_policies")
    for k, p in repo_policies.items():
        if not isinstance(k, str) or not isinstance(p, _m.RepoExportPolicy) or k != p.repo_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "repo_policies key mismatch")
        p.__post_init__()

def validate_policy_collections(
    *, o1_policy: object, used_nonces: object, quarantined_digests: object,
    revoked_skill_ids: object, revoked_skill_refs: object, revoked_rights_digests: object,
    revoked_public_ids: object, repo_policies: object, export_intents: object,
) -> None:
    """Validate PolicyBundleState nested collections, key/value types, digests, and timestamps."""
    if not isinstance(o1_policy, _m.O1LicensePolicy):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid o1_policy")
    o1_policy.__post_init__()
    if not isinstance(used_nonces, frozenset) or not isinstance(quarantined_digests, frozenset):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid nonce or quarantine set")
    for n in used_nonces:
        require_opaque_id(n, label="nonce")
    for d in quarantined_digests:
        require_sha256_digest(d)
    _validate_repo_policies(repo_policies)
    _chk_intent_map(export_intents)
    for rmap, ktype in ((revoked_skill_ids, str), (revoked_rights_digests, str),
                        (revoked_skill_refs, _m.SkillRef), (revoked_public_ids, _m.PublicSkillId)):
        _chk_rev_map(rmap, ktype)
    assert isinstance(revoked_skill_ids, Mapping) and isinstance(revoked_rights_digests, Mapping)
    for sid in revoked_skill_ids:
        require_opaque_id(sid, label="skill_id")
    for rdig in revoked_rights_digests:
        require_sha256_digest(rdig)
