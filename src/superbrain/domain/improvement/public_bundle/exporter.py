"""Fail-closed public bundle staging, leak scanning, approval verification, and publish lifecycle."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from superbrain.core import _kernel_approval as _ka
from superbrain.core._kernel_base import ResourceDigest, require_opaque_id, require_sha256_digest
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import _reconcile as _rec
from superbrain.domain.improvement.public_bundle import models as _m
from superbrain.domain.improvement.public_bundle import revocation as _rv
from superbrain.domain.improvement.public_bundle._leak_scan import scan_for_internal_leaks

PublicFilterFn = Callable[[bytes, str], bytes]

@dataclass(frozen=True)
class SkillPublishApproval:
    """Signed ``skill_publish`` approval pinning exact filtered bytes, digests, manifest, and destination."""
    approval_id: str
    signer_id: str
    channel: _ka.ApprovalChannel
    assurance: _ka.AssuranceLevel
    message: _ka.ApprovalMessage
    target_destination: str
    manifest_digest: str
    approved_filtered_bytes: Mapping[str, bytes]
    approved_source_refs: tuple[_m.SkillRef, ...]

    def __post_init__(self) -> None:
        require_opaque_id(self.approval_id, label="approval_id")
        require_opaque_id(self.signer_id, label="signer_id")
        _m.require_destination(self.target_destination)
        require_sha256_digest(self.manifest_digest)
        if (not isinstance(self.channel, _ka.ApprovalChannel) or not isinstance(self.assurance, _ka.AssuranceLevel)
                or not isinstance(self.message, _ka.ApprovalMessage) or not isinstance(self.approved_source_refs, tuple)
                or not self.approved_source_refs or not isinstance(self.approved_filtered_bytes, Mapping)
                or not all(isinstance(k, str) and type(v) is bytes for k, v in self.approved_filtered_bytes.items())
                or not all(isinstance(r, _m.SkillRef) for r in self.approved_source_refs)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        for r in self.approved_source_refs:
            r.__post_init__()
def _require_utf8_bytes(raw_bytes: bytes) -> str:
    if type(raw_bytes) is not bytes:
        raise _rv.reject(_m.RejectCode.PRIVACY_FILTER_REJECTED)
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _rv.reject(_m.RejectCode.PRIVACY_FILTER_REJECTED) from exc

def _filter_utf8(filter_fn: PublicFilterFn, raw: bytes, rel_path: str) -> bytes:
    _require_utf8_bytes(raw)
    out = filter_fn(raw, rel_path)
    _require_utf8_bytes(out)
    return out
def _chk_out_dig(dig: str, policy: _rv.PolicyBundleState) -> None:
    if dig in policy.quarantined_digests:
        raise _rv.reject(_m.RejectCode.RESOURCE_QUARANTINED)
    if dig in policy.revoked_rights_digests:
        raise _rv.reject(_m.RejectCode.RIGHTS_DISALLOWED)
def _rej_if(cond: object, code: _m.RejectCode) -> None:
    if cond:
        raise _rv.reject(code)
def _cjson(payload: JsonValue) -> bytes:
    validate_json(payload, reject_floats=True)
    return canonical_json(payload)

def default_public_filter(raw_bytes: bytes, rel_path: str) -> bytes:
    """Validate UTF-8 resource bytes and rel_path for public bundle staging (fails closed on surrogates)."""
    if not isinstance(rel_path, str) or any("\ud800" <= ch <= "\udfff" for ch in rel_path):
        raise _rv.reject(_m.RejectCode.PRIVACY_FILTER_REJECTED)
    _require_utf8_bytes(raw_bytes)
    return raw_bytes

def compute_skill_source_digest(resources: Sequence[_m.SkillResourceInput]) -> str:
    """Compute the deterministic internal closure digest over a candidate skill's source resources."""
    _rec._chk_seq(resources, "resources")
    for r in resources:
        if not isinstance(r, _m.SkillResourceInput):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill resource")
        r.__post_init__()
    return digest_bytes(_cjson({"resources": [
        {"path": r.rel_path, "digest": r.source_digest,
         "executable": r.executable, "command_reference": r.command_reference}
        for r in sorted(resources, key=lambda r: r.rel_path)]}))

def compute_public_skill_bundle_digest(public_name: str, filtered_resources: Sequence[tuple[str, bytes, str]]) -> str:
    """Compute the content-bound digest for ``PublicSkillId`` strictly from public name and filtered bytes."""
    if not isinstance(public_name, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid public_name")
    _rec._chk_seq(filtered_resources, "filtered_resources")
    for it in filtered_resources:
        if (type(it) is not tuple or len(it) != 3 or not isinstance(it[0], str)
                or type(it[1]) is not bytes or not isinstance(it[2], str)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid filtered resource item")
    return digest_bytes(_cjson({
        "format": _m.PUBLIC_SKILL_FORMAT, "public_name": public_name,
        "resources": [{"path": p, "sha256": digest_bytes(b), "size_bytes": len(b), "license_spdx": lic}
                      for p, b, lic in sorted(filtered_resources, key=lambda item: item[0])]}))

def _chk_cands_and_rights(candidates: object, rights_matrix: object, main_store: object) -> None:
    _rec._chk_seq(candidates, "candidates")
    assert isinstance(candidates, Sequence)
    for c in candidates:
        if not isinstance(c, _m.SkillCandidate):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate")
        c.__post_init__()
    if not isinstance(rights_matrix, Mapping) or not all(
        isinstance(k, str) and isinstance(v, _m.ResourceDistributionEntry) for k, v in rights_matrix.items()
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid rights_matrix")
    for v in rights_matrix.values():
        v.__post_init__()
    if main_store is not None and not isinstance(main_store, _rv.MainStoreSkillSnapshot):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid main_store")
    if main_store is not None:
        main_store.__post_init__()

def _collect_forbidden_tokens(candidate: _m.SkillCandidate) -> tuple[str, ...]:
    toks = [candidate.skill_ref.skill_id, candidate.owner_id, *candidate.internal_forbidden_tokens,
            *(s for ref in candidate.lineage for s in (ref.owner_id, ref.repo_id, ref.source.id))]
    return tuple(dict.fromkeys(tok for tok in toks if tok))

def _require_export_ready(policy: _rv.PolicyBundleState, lock: _rv.LockHwmState) -> str:
    if not isinstance(policy, _rv.PolicyBundleState) or not isinstance(lock, _rv.LockHwmState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy or lock")
    if policy.schema_version != _m.POLICY_SCHEMA_VERSION or lock.schema_version != _m.LOCK_SCHEMA_VERSION:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported policy or lock schema version")
    if (policy.reconciliation_required or lock.reconciliation_required
            or policy.security_markers_unverified or lock.security_markers_unverified
            or policy.trust_generation < lock.trust_generation_hwm
            or policy.next_bundle_sequence <= lock.export_sequence_hwm
            or policy.security_epoch < lock.security_epoch_hwm):
        raise _rv.reject(_m.RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if (policy.o1_policy.decision_status is _m.O1DecisionStatus.UNRESOLVED
            or policy.o1_policy.bundle_license_spdx is None):
        raise _rv.reject(_m.RejectCode.O1_LICENSE_UNRESOLVED, ErrorCode.POLICY_UNAVAILABLE)
    return policy.o1_policy.bundle_license_spdx
def _verify_candidate_lineage_egress(candidate: _m.SkillCandidate, policy: _rv.PolicyBundleState) -> None:
    if candidate.unknown_source or not candidate.lineage:
        raise _rv.reject(_m.RejectCode.LINEAGE_UNKNOWN)
    for ref in sorted(candidate.lineage, key=repr):
        repo = policy.repo_policies.get(ref.repo_id)
        if (ref.owner_id != policy.owner_id or repo is None or repo.owner_id != ref.owner_id
                or not repo.provider_egress or not repo.public_export_allowed):
            raise _rv.reject(_m.RejectCode.EGRESS_DISALLOWED)
        _chk_out_dig(ref.source.digest, policy)
def _verify_resource_rights(
    resource: _m.SkillResourceInput, rights_matrix: Mapping[str, _m.ResourceDistributionEntry], o1: _m.O1LicensePolicy
) -> _m.ResourceDistributionEntry:
    entry = rights_matrix.get(resource.source_digest)
    if entry is None or entry.resource_digest != resource.source_digest:
        raise _rv.reject(_m.RejectCode.RIGHTS_UNVERIFIED)
    if entry.origin is _m.ResourceOrigin.UNKNOWN or not entry.provenance_verified:
        raise _rv.reject(_m.RejectCode.PROVENANCE_UNKNOWN)
    if (entry.rights_status in (_m.RightsStatus.REVOKED, _m.RightsStatus.DISALLOWED)
            or not entry.redistribution_permitted):
        raise _rv.reject(_m.RejectCode.RIGHTS_DISALLOWED)
    if entry.rights_status is not _m.RightsStatus.VERIFIED or entry.license_spdx is None:
        raise _rv.reject(_m.RejectCode.RIGHTS_UNVERIFIED)
    if entry.license_spdx not in o1.compatible_resource_licenses:
        raise _rv.reject(_m.RejectCode.LICENSE_INCOMPATIBLE)
    return entry
def _verify_candidate_eligibility(
    candidate: _m.SkillCandidate, policy: _rv.PolicyBundleState,
    rights_matrix: Mapping[str, _m.ResourceDistributionEntry], *, main_store: _rv.MainStoreSkillSnapshot | None = None,
) -> dict[str, _m.ResourceDistributionEntry]:
    if candidate.owner_id != policy.owner_id or candidate.scope is not _m.SkillScope.OWNER:
        raise _rv.reject(_m.RejectCode.INVALID_SCOPE)
    for st, code in ((_m.SkillLifecycleState.REVOKED, _m.RejectCode.SKILL_REVOKED),
                     (_m.SkillLifecycleState.QUARANTINED, _m.RejectCode.SKILL_QUARANTINED)):
        if candidate.lifecycle_state is st:
            raise _rv.reject(code)
    if candidate.lifecycle_state is not _m.SkillLifecycleState.ACTIVE:
        raise _rv.reject(_m.RejectCode.INELIGIBLE_LIFECYCLE)
    if (blocked := _rv.is_skill_or_resource_blocked(policy, candidate)) is not None:
        raise _rv.reject(blocked)
    _rej_if(compute_skill_source_digest(candidate.resources) != candidate.skill_ref.digest,
            _m.RejectCode.SOURCE_DIGEST_MISMATCH)
    if main_store is not None and (
        main_store.skills.get(candidate.skill_ref) != candidate
        or any(main_store.blob_bytes.get(r.source_digest) != r.raw_bytes for r in candidate.resources)
    ):
        raise _rv.reject(_m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    _verify_candidate_lineage_egress(candidate, policy)
    verified: dict[str, _m.ResourceDistributionEntry] = {}
    for res in candidate.resources:
        if digest_bytes(res.raw_bytes) != res.source_digest:
            raise _rv.reject(_m.RejectCode.SOURCE_DIGEST_MISMATCH)
        verified[res.rel_path] = _verify_resource_rights(res, rights_matrix, policy.o1_policy)
    return verified

def skill_publish_subject_id(
    *, target_destination: str, manifest_digest: str,
    source_skill_refs: Sequence[_m.SkillRef], filtered_resource_digests: Sequence[ResourceDigest],
) -> str:
    """Compute canonical ``skill_publish`` subject ID binding destination, manifest, full refs, and filtered bytes."""
    _m.require_destination(target_destination)
    require_sha256_digest(manifest_digest)
    _rec._chk_seq(source_skill_refs, "source_skill_refs")
    _rec._chk_seq(filtered_resource_digests, "filtered_resource_digests")
    for r in source_skill_refs:
        if not isinstance(r, _m.SkillRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid source_skill_ref")
        r.__post_init__()
    for d in filtered_resource_digests:
        if not isinstance(d, ResourceDigest):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid filtered_resource_digest")
    refs = sorted(source_skill_refs, key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest))
    return "sha256:" + hashlib.sha256(_cjson({
        "kind": "skill_publish_v1", "target_destination": target_destination, "manifest_digest": manifest_digest,
        "source_skill_refs": [r.to_dict() for r in refs],
        "filtered_resources": [d.to_dict() for d in sorted(filtered_resource_digests, key=lambda d: d.name)],
    })).hexdigest()

@dataclass(frozen=True)
class StagedPublicBundle:
    """Result of staging and filtering eligible owner skills before ``skill_publish`` signing."""
    manifest: _m.PublicBundleManifest
    archive: _m.PublicBundleArchive
    manifest_digest: str
    archive_digest: str
    skill_records: tuple[_m.ExportedSkillRecord, ...]
    filtered_bytes_by_path: Mapping[str, bytes]
    approval_resource_digests: tuple[ResourceDigest, ...]
    approval_subject_id: str

    def __post_init__(self) -> None:
        if (not isinstance(self.manifest, _m.PublicBundleManifest)
                or not isinstance(self.archive, _m.PublicBundleArchive)
                or type(self.manifest_digest) is not str or type(self.archive_digest) is not str
                or type(self.approval_subject_id) is not str or not isinstance(self.skill_records, tuple)
                or not all(isinstance(r, _m.ExportedSkillRecord) for r in self.skill_records)
                or not isinstance(self.filtered_bytes_by_path, Mapping)
                or not all(isinstance(p, str) and type(b) is bytes for p, b in self.filtered_bytes_by_path.items())
                or not isinstance(self.approval_resource_digests, tuple)
                or not all(isinstance(d, ResourceDigest) for d in self.approval_resource_digests)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid staged public bundle")
        _s = _m.RejectCode.APPROVAL_SUBJECT_MISMATCH
        _rej_if(self.archive.manifest != self.manifest or self.manifest_digest != self.manifest.manifest_digest()
                or self.archive_digest != self.archive.archive_digest()
                or len(self.manifest.skills) != len(self.skill_records), _s)
        exp_files: list[tuple[str, bytes]] = []
        for s_entry, s_rec in zip(self.manifest.skills, self.skill_records, strict=True):
            _rej_if(s_entry.public_id != s_rec.public_id or len(s_entry.resources) != len(s_rec.resource_mappings), _s)
            items, pfx = [], f"skills/{s_entry.public_id.public_name}/"
            for m_res, m_map in zip(s_entry.resources, s_rec.resource_mappings, strict=True):
                raw = self.filtered_bytes_by_path.get(m_res.bundle_path)
                _rej_if(raw is None or not m_res.bundle_path.startswith(pfx) or m_res.bundle_path != m_map.bundle_path
                        or digest_bytes(raw) != m_map.filtered_digest or m_res.sha256 != m_map.filtered_digest
                        or m_res.size_bytes != len(raw), _s)
                assert raw is not None
                items.append((m_res.bundle_path.removeprefix(pfx), raw, m_res.license_spdx))
                exp_files.append((m_res.bundle_path, raw))
            lics = {it[2] for it in items}
            exp_lic = next(iter(lics)) if len(lics) == 1 else self.manifest.bundle_license
            _rej_if(s_entry.license_spdx != exp_lic
                    or compute_public_skill_bundle_digest(s_entry.public_id.public_name, items)
                    != s_entry.public_id.bundle_digest, _s)
        _rej_if(len(self.filtered_bytes_by_path) != len(exp_files)
                or tuple((f.bundle_path, f.content_bytes) for f in self.archive.files) != tuple(exp_files), _s)
        exp_digs = tuple(sorted(
            (ResourceDigest("manifest.json", self.manifest_digest),
             *(ResourceDigest(p, digest_bytes(b)) for p, b in self.filtered_bytes_by_path.items())),
            key=lambda d: d.name))
        exp_sub = skill_publish_subject_id(
            target_destination=self.manifest.target_destination, manifest_digest=self.manifest_digest,
            source_skill_refs=[r.source_skill_ref for r in self.skill_records],
            filtered_resource_digests=self.approval_resource_digests)
        _rej_if(exp_digs != self.approval_resource_digests or exp_sub != self.approval_subject_id, _s)

def _stage_one_candidate(
    candidate: _m.SkillCandidate, *, policy: _rv.PolicyBundleState,
    rights_matrix: Mapping[str, _m.ResourceDistributionEntry], bundle_license: str,
    filter_fn: PublicFilterFn, main_store: _rv.MainStoreSkillSnapshot | None,
) -> tuple[_m.PublicManifestSkillEntry, _m.ExportedSkillRecord, list[_m.PublicBundleFile],
           dict[str, bytes], tuple[str, ...]]:
    entries = _verify_candidate_eligibility(candidate, policy, rights_matrix, main_store=main_store)
    cand_tokens = _collect_forbidden_tokens(candidate)
    _rej_if(scan_for_internal_leaks((candidate.public_name, candidate.summary), forbidden_tokens=cand_tokens),
            _m.RejectCode.INTERNAL_REF_LEAK)
    f_items, m_res_list = list[tuple[str, bytes, str]](), list[_m.PublicManifestResourceEntry]()
    res_maps, f_by_path = list[_m.ResourceExportMapping](), dict[str, bytes]()
    for res in sorted(candidate.resources, key=lambda r: r.rel_path):
        entry = entries[res.rel_path]
        f_bytes = _filter_utf8(filter_fn, res.raw_bytes, res.rel_path)
        f_digest = digest_bytes(f_bytes)
        _chk_out_dig(f_digest, policy)
        bundle_path = _m.normalize_bundle_rel_path(f"skills/{candidate.public_name}/{res.rel_path}")
        _rej_if(scan_for_internal_leaks((bundle_path, f_bytes), forbidden_tokens=cand_tokens),
                _m.RejectCode.INTERNAL_REF_LEAK)
        if entry.license_spdx is None:
            raise _rv.reject(_m.RejectCode.RIGHTS_UNVERIFIED)
        attr = entry.attribution_label or (
            "owner-authored" if entry.origin is _m.ResourceOrigin.OWNER_AUTHORED else "third-party-verified")
        f_items.append((res.rel_path, f_bytes, entry.license_spdx))
        f_by_path[bundle_path] = f_bytes
        m_res_list.append(_m.PublicManifestResourceEntry(bundle_path, f_digest, len(f_bytes), entry.license_spdx, attr))
        res_maps.append(_m.ResourceExportMapping(bundle_path, res.source_digest, f_digest))
    public_id = _m.PublicSkillId(
        candidate.public_name, compute_public_skill_bundle_digest(candidate.public_name, f_items))
    _rej_if(public_id in policy.revoked_public_ids, _m.RejectCode.SKILL_REVOKED)
    licenses = {item[2] for item in f_items}
    skill_lic = next(iter(licenses)) if len(licenses) == 1 else bundle_license
    return (_m.PublicManifestSkillEntry(public_id, candidate.summary, skill_lic, tuple(m_res_list)),
            _m.ExportedSkillRecord(candidate.skill_ref, public_id, tuple(res_maps)),
            [_m.PublicBundleFile(p, b) for p, b in f_by_path.items()], f_by_path, cand_tokens)

def stage_public_bundle(
    candidates: Sequence[_m.SkillCandidate], *, policy: _rv.PolicyBundleState, lock: _rv.LockHwmState,
    rights_matrix: Mapping[str, _m.ResourceDistributionEntry], target_destination: str, published_at: str,
    filter_fn: PublicFilterFn = default_public_filter, main_store: _rv.MainStoreSkillSnapshot | None = None,
) -> StagedPublicBundle:
    """Filter, verify, and assemble a deterministic public bundle candidate ready for ``skill_publish`` approval."""
    if not callable(filter_fn):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_fn")
    _chk_cands_and_rights(candidates, rights_matrix, main_store)
    _m.require_destination(target_destination)
    bundle_license = _require_export_ready(policy, lock)
    _rej_if(not candidates or len(candidates) > _m.MAX_BUNDLE_SKILLS
            or len({c.public_name for c in candidates}) != len(candidates)
            or len({c.skill_ref for c in candidates}) != len(candidates), _m.RejectCode.INVALID_SCOPE)
    rows = [_stage_one_candidate(c, policy=policy, rights_matrix=rights_matrix, bundle_license=bundle_license,
                                 filter_fn=filter_fn, main_store=main_store)
            for c in sorted(candidates, key=lambda c: c.public_name)]
    skill_records, f_by_path = tuple(r[1] for r in rows), {p: b for r in rows for p, b in r[3].items()}
    revs = _rv.compute_required_revocations(policy, fallback_timestamp=published_at)
    _rej_if(any(rec.public_id in {r.public_id for r in revs} for rec in skill_records), _m.RejectCode.SKILL_REVOKED)
    manifest = _m.PublicBundleManifest(policy.next_bundle_sequence, published_at, target_destination,
                                       bundle_license, tuple(r[0] for r in rows), revs)
    archive = _m.PublicBundleArchive(manifest=manifest, files=tuple(f for row in rows for f in row[2]))
    m_dig = manifest.manifest_digest()
    _rej_if(scan_for_internal_leaks(archive.to_dict(), forbidden_tokens=(t for r in rows for t in r[4])),
            _m.RejectCode.INTERNAL_REF_LEAK)
    res_digs = tuple(sorted(
        (ResourceDigest("manifest.json", m_dig), *(ResourceDigest(p, digest_bytes(b)) for p, b in f_by_path.items())),
        key=lambda d: d.name))
    sub_id = skill_publish_subject_id(
        target_destination=target_destination, manifest_digest=m_dig,
        source_skill_refs=[c.skill_ref for c in candidates], filtered_resource_digests=res_digs)
    return StagedPublicBundle(
        manifest, archive, m_dig, archive.archive_digest(), skill_records, f_by_path, res_digs, sub_id)

def _verify_approval_binding(
    staged: StagedPublicBundle, approval: SkillPublishApproval, policy: _rv.PolicyBundleState, now: datetime
) -> None:
    msg: _ka.ApprovalMessage = approval.message
    _rej_if(approval.channel not in _ka.SIGNER_CHANNELS, _m.RejectCode.APPROVAL_CHANNEL_DISALLOWED)
    _rej_if(approval.assurance is not _ka.assurance_for(approval.channel)
            or msg.action is not _ka.ApprovalAction.SKILL_PUBLISH or msg.risk_level is not _ka.RiskLevel.HIGH
            or msg.recovery_scope is not _ka.RecoveryScope.NONE or bool(msg.target_files)
            or msg.store_id != policy.store_id or msg.owner_id != policy.owner_id
            or msg.nonce in policy.used_nonces, _m.RejectCode.APPROVAL_INVALID)
    for bad, code in (
        (msg.trust_generation != policy.trust_generation, _m.RejectCode.APPROVAL_TRUST_GENERATION_MISMATCH),
        (msg.risk_policy_version != policy.risk_policy_version, _m.RejectCode.APPROVAL_POLICY_VERSION_MISMATCH),
        (now >= msg.expires_at, _m.RejectCode.APPROVAL_EXPIRED),
        (approval.target_destination != staged.manifest.target_destination,
         _m.RejectCode.APPROVAL_DESTINATION_MISMATCH),
        (approval.manifest_digest != staged.manifest_digest or msg.subject_id != staged.approval_subject_id,
         _m.RejectCode.APPROVAL_SUBJECT_MISMATCH),
    ):
        _rej_if(bad, code)
    _rej_if(tuple(sorted(msg.resource_digests, key=lambda d: d.name)) != staged.approval_resource_digests
            or set(approval.approved_filtered_bytes) != set(staged.filtered_bytes_by_path)
            or any(approval.approved_filtered_bytes[p] != b for p, b in staged.filtered_bytes_by_path.items()),
            _m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    _rej_if(tuple(sorted(approval.approved_source_refs, key=repr))
            != tuple(sorted((r.source_skill_ref for r in staged.skill_records), key=repr)),
            _m.RejectCode.APPROVAL_SUBJECT_MISMATCH)

def verify_pre_publish(
    staged: StagedPublicBundle, *, approval: SkillPublishApproval, current_candidates: Sequence[_m.SkillCandidate],
    policy: _rv.PolicyBundleState, lock: _rv.LockHwmState, rights_matrix: Mapping[str, _m.ResourceDistributionEntry],
    now: datetime, filter_fn: PublicFilterFn = default_public_filter,
    main_store: _rv.MainStoreSkillSnapshot | None = None,
    archive_check_fn: Callable[[_m.PublicBundleArchive], None] | None = None,
) -> None:
    """Fail-closed pre-publish gate verifying approval, byte immutability, policy, and fresh revocations."""
    if (not isinstance(staged, StagedPublicBundle) or not isinstance(approval, SkillPublishApproval)
            or not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None
            or not callable(filter_fn) or (archive_check_fn is not None and not callable(archive_check_fn))):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_publish input")
    _chk_cands_and_rights(current_candidates, rights_matrix, main_store)
    bundle_license = _require_export_ready(policy, lock)
    if (staged.archive.manifest != staged.manifest or staged.manifest_digest != staged.manifest.manifest_digest()
            or staged.archive_digest != staged.archive.archive_digest()
            or staged.manifest.bundle_license != bundle_license
            or staged.manifest.bundle_sequence != policy.next_bundle_sequence):
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    _verify_approval_binding(staged, approval, policy, now)
    candidate_by_ref = {c.skill_ref: c for c in current_candidates}
    if (len(candidate_by_ref) != len(current_candidates) or len(candidate_by_ref) != len(staged.skill_records)
            or len(staged.manifest.skills) != len(staged.skill_records)):
        raise _rv.reject(_m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    chg = _m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL
    manifest_skills_by_name = {s.public_id.public_name: s for s in staged.manifest.skills}
    expected_archive_files, all_tokens = list[tuple[str, bytes]](), list[str]()
    for record in staged.skill_records:
        _rej_if(record.public_id in policy.revoked_public_ids, _m.RejectCode.SKILL_REVOKED)
        current, m_skill = candidate_by_ref.get(record.source_skill_ref), manifest_skills_by_name.get(
            record.public_id.public_name)
        if (current is None or m_skill is None or current.public_name != record.public_id.public_name
                or m_skill.public_id != record.public_id or m_skill.summary != current.summary):
            raise _rv.reject(chg)
        entries = _verify_candidate_eligibility(current, policy, rights_matrix, main_store=main_store)
        pfx = f"skills/{current.public_name}/"
        cur_by_path = {_m.normalize_bundle_rel_path(f"{pfx}{r.rel_path}"): r for r in current.resources}
        m_res_by_path = {r.bundle_path: r for r in m_skill.resources}
        _rej_if(len(cur_by_path) != len(record.resource_mappings)
                or len(m_res_by_path) != len(record.resource_mappings), chg)
        res_licenses: set[str] = set()
        for m in record.resource_mappings:
            cur_res, m_res = cur_by_path.get(m.bundle_path), m_res_by_path.get(m.bundle_path)
            if (cur_res is None or m_res is None or cur_res.source_digest != m.source_resource_digest
                    or digest_bytes(cur_res.raw_bytes) != m.source_resource_digest):
                raise _rv.reject(chg)
            cur_f = _filter_utf8(filter_fn, cur_res.raw_bytes, cur_res.rel_path)
            cur_f_digest = digest_bytes(cur_f)
            _rej_if(cur_f != approval.approved_filtered_bytes[m.bundle_path]
                    or cur_f_digest != m.filtered_digest, chg)
            cur_entry = entries[cur_res.rel_path]
            exp_attr = cur_entry.attribution_label or (
                "owner-authored" if cur_entry.origin is _m.ResourceOrigin.OWNER_AUTHORED else "third-party-verified")
            _rej_if(cur_entry.license_spdx is None or m_res.license_spdx != cur_entry.license_spdx
                    or m_res.attribution != exp_attr or m_res.sha256 != cur_f_digest
                    or m_res.size_bytes != len(cur_f), chg)
            assert cur_entry.license_spdx is not None
            res_licenses.add(cur_entry.license_spdx)
            expected_archive_files.append((m.bundle_path, cur_f))
            _chk_out_dig(cur_f_digest, policy)
        _rej_if(m_skill.license_spdx != (next(iter(res_licenses)) if len(res_licenses) == 1 else bundle_license), chg)
        all_tokens.extend(_collect_forbidden_tokens(current))
    expected_revs = _rv.compute_required_revocations(policy, fallback_timestamp=staged.manifest.published_at)
    _rej_if(tuple((f.bundle_path, f.content_bytes) for f in staged.archive.files) != tuple(expected_archive_files), chg)
    _rej_if(any(s.public_id in {r.public_id for r in expected_revs} for s in staged.manifest.skills),
            _m.RejectCode.SKILL_REVOKED)
    _rej_if(expected_revs != staged.manifest.revocations, _m.RejectCode.REVOCATION_LIST_STALE)
    _rej_if(scan_for_internal_leaks(staged.archive.to_dict(), forbidden_tokens=all_tokens),
            _m.RejectCode.INTERNAL_REF_LEAK)
    if archive_check_fn is not None:
        archive_check_fn(staged.archive)
@dataclass(frozen=True)
class PublishLifecycleOutcome:
    """Result of executing pre-publish verification, intent write-ahead, emission, and completion."""
    export_id: str
    policy: _rv.PolicyBundleState
    lock: _rv.LockHwmState
    archive: _m.PublicBundleArchive
    completed: bool
    def __post_init__(self) -> None:
        require_opaque_id(self.export_id, label="export_id")
        if (not isinstance(self.policy, _rv.PolicyBundleState) or not isinstance(self.lock, _rv.LockHwmState)
                or not isinstance(self.archive, _m.PublicBundleArchive) or type(self.completed) is not bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid publish lifecycle outcome")

def publish_approved_bundle(
    staged: StagedPublicBundle, *, export_id: str, approval: SkillPublishApproval,
    current_candidates: Sequence[_m.SkillCandidate], policy: _rv.PolicyBundleState, lock: _rv.LockHwmState,
    rights_matrix: Mapping[str, _m.ResourceDistributionEntry], now: datetime, completed_at: str,
    filter_fn: PublicFilterFn = default_public_filter, main_store: _rv.MainStoreSkillSnapshot | None = None,
    emit_fn: Callable[[_m.PublicBundleArchive], bool | None] | None = None,
    crash_after_emit_before_complete: bool = False,
    on_intent_committed: Callable[[_rv.PolicyBundleState, _rv.LockHwmState], None] | None = None,
    on_export_completed: Callable[[_rv.PolicyBundleState], None] | None = None,
    archive_check_fn: Callable[[_m.PublicBundleArchive], None] | None = None,
) -> PublishLifecycleOutcome:
    """Execute crash-safe publish: verify -> durable intent persistence -> optional emit -> completion."""
    if type(crash_after_emit_before_complete) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid crash_after_emit_before_complete")
    require_opaque_id(export_id, label="export_id")
    require_canonical_timestamp(completed_at)
    if emit_fn is not None and on_intent_committed is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "on_intent_committed persistence hook required before emit_fn")
    if emit_fn is not None and archive_check_fn is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "archive_check_fn privacy gate required before emit_fn")
    verify_pre_publish(staged, approval=approval, current_candidates=current_candidates, policy=policy, lock=lock,
                       rights_matrix=rights_matrix, now=now, filter_fn=filter_fn, main_store=main_store,
                       archive_check_fn=archive_check_fn)
    p_intent, lock_after = _rv.commit_export_intent(
        policy, lock, export_id=export_id, manifest=staged.manifest,
        skills=staged.skill_records, nonce=approval.message.nonce)
    if on_intent_committed is not None:
        on_intent_committed(p_intent, lock_after)
    if (emit_fn is None or emit_fn(staged.archive) is not True
            or crash_after_emit_before_complete or on_export_completed is None):
        return PublishLifecycleOutcome(export_id, p_intent, lock_after, staged.archive, False)
    p_done = _rv.record_export_completed(p_intent, export_id=export_id, completed_at=completed_at)
    try:
        on_export_completed(p_done)
    except Exception:  # noqa: BLE001 — fail closed to MAYBE_EXPORTED on any post-emit callback error
        return PublishLifecycleOutcome(export_id, p_intent, lock_after, staged.archive, False)
    return PublishLifecycleOutcome(export_id, p_done, lock_after, staged.archive, True)
