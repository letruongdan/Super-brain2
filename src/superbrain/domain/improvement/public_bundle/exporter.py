"""Fail-closed public bundle staging, leak scanning, approval verification, and publish lifecycle."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from superbrain.core import _kernel_approval as _ka
from superbrain.core._kernel_base import ResourceDigest, require_opaque_id, require_sha256_digest
from superbrain.core._kernel_workspace import require_canonical_timestamp
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.improvement.public_bundle import _reconcile as _rec
from superbrain.domain.improvement.public_bundle import models as _m
from superbrain.domain.improvement.public_bundle import revocation as _rv
from superbrain.domain.improvement.public_bundle._guards import (
    check_bounded_tuple_cap,
    freeze_mapping,
    no_surrogates,
    require_aware_datetime,
    require_callable,
    require_optional_callable,
    snapshot_bounded,
)
from superbrain.domain.improvement.public_bundle._leak_scan import scan_for_internal_leaks
from superbrain.domain.improvement.public_bundle._publish_verify import (
    chk_cands_and_rights as _chk_cands_and_rights,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    chk_out_dig as _chk_out_dig,
)
from superbrain.domain.improvement.public_bundle._publish_verify import cjson as _cjson
from superbrain.domain.improvement.public_bundle._publish_verify import (
    collect_forbidden_tokens as _collect_forbidden_tokens,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    filter_utf8 as _filter_utf8,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    read_post_emit_state_for_completion as _read_post_emit_state,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    refresh_monotonic_post_commit_state as _refresh_post_commit_state,
)
from superbrain.domain.improvement.public_bundle._publish_verify import rej_if as _rej_if
from superbrain.domain.improvement.public_bundle._publish_verify import (
    require_export_ready as _require_export_ready,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    require_utf8_bytes as _require_utf8_bytes,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    verify_approval_binding as _verify_approval_binding,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    verify_candidate_eligibility as _verify_candidate_eligibility,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    verify_live_candidates_and_archive as _verify_live_candidates_and_archive,
)
from superbrain.domain.improvement.public_bundle._publish_verify import (
    verify_post_commit_dispatch as _verify_post_commit_dispatch,
)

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

def default_public_filter(raw_bytes: bytes, rel_path: str) -> bytes:
    """Validate UTF-8 resource bytes and rel_path for public bundle staging (fails closed on surrogates)."""
    if not isinstance(rel_path, str) or not no_surrogates(rel_path):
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
        check_bounded_tuple_cap(self.skill_records, _m.MAX_BUNDLE_SKILLS, label="skill_records")
        check_bounded_tuple_cap(self.approval_resource_digests, 65536, label="approval_resource_digests")
        self.manifest.validate_strict()
        self.archive.validate_strict()
        for s_rec in self.skill_records:
            s_rec.__post_init__()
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
    _rej_if(compute_skill_source_digest(candidate.resources) != candidate.skill_ref.digest,
            _m.RejectCode.SOURCE_DIGEST_MISMATCH)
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
    require_callable(filter_fn, label="filter_fn")
    cands = snapshot_bounded(
        candidates, _m.MAX_BUNDLE_SKILLS, label="candidates",
        over_error_fn=lambda: _rv.reject(_m.RejectCode.INVALID_SCOPE),
    )
    if not isinstance(rights_matrix, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid rights_matrix")
    _rej_if(not cands, _m.RejectCode.INVALID_SCOPE)
    rights_frozen = freeze_mapping(rights_matrix)
    _chk_cands_and_rights(cands, rights_frozen, main_store)
    _m.require_destination(target_destination)
    bundle_license = _require_export_ready(policy, lock)
    _rej_if(len({c.public_name for c in cands}) != len(cands)
            or len({c.skill_ref for c in cands}) != len(cands), _m.RejectCode.INVALID_SCOPE)
    rows = [_stage_one_candidate(c, policy=policy, rights_matrix=rights_frozen, bundle_license=bundle_license,
                                 filter_fn=filter_fn, main_store=main_store)
            for c in sorted(cands, key=lambda c: c.public_name)]
    skill_records, f_by_path = tuple(r[1] for r in rows), {p: b for r in rows for p, b in r[3].items()}
    revs = _rv.compute_required_revocations(policy, fallback_timestamp=published_at)
    rev_pids = {r.public_id for r in revs}
    _rej_if(any(rec.public_id in rev_pids for rec in skill_records), _m.RejectCode.SKILL_REVOKED)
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
        source_skill_refs=[c.skill_ref for c in cands], filtered_resource_digests=res_digs)
    return StagedPublicBundle(
        manifest, archive, m_dig, archive.archive_digest(), skill_records, f_by_path, res_digs, sub_id)

def verify_pre_publish(
    staged: StagedPublicBundle, *, approval: SkillPublishApproval, current_candidates: Sequence[_m.SkillCandidate],
    policy: _rv.PolicyBundleState, lock: _rv.LockHwmState, rights_matrix: Mapping[str, _m.ResourceDistributionEntry],
    now: datetime, filter_fn: PublicFilterFn = default_public_filter,
    main_store: _rv.MainStoreSkillSnapshot | None = None,
    archive_check_fn: Callable[[_m.PublicBundleArchive], None] | None = None,
) -> tuple[_m.SkillCandidate, ...]:
    """Fail-closed pre-publish gate verifying approval, byte immutability, policy, and fresh revocations."""
    if not isinstance(staged, StagedPublicBundle) or not isinstance(approval, SkillPublishApproval):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_publish input")
    require_aware_datetime(now, label="now")
    require_callable(filter_fn, label="filter_fn")
    require_optional_callable(archive_check_fn, label="archive_check_fn")
    cands = snapshot_bounded(
        current_candidates, _m.MAX_BUNDLE_SKILLS, label="current_candidates",
        over_error_fn=lambda: _rv.reject(_m.RejectCode.INVALID_SCOPE),
    )
    if not isinstance(rights_matrix, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid rights_matrix")
    _rej_if(not cands, _m.RejectCode.INVALID_SCOPE)
    staged.__post_init__()
    approval.__post_init__()
    rights_frozen = freeze_mapping(rights_matrix)
    _chk_cands_and_rights(cands, rights_frozen, main_store)
    bundle_license = _require_export_ready(policy, lock)
    if (staged.archive.manifest != staged.manifest or staged.manifest_digest != staged.manifest.manifest_digest()
            or staged.archive_digest != staged.archive.archive_digest()
            or staged.manifest.bundle_license != bundle_license
            or staged.manifest.bundle_sequence != policy.next_bundle_sequence):
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    _verify_approval_binding(staged, approval, policy, now)
    _verify_live_candidates_and_archive(
        staged, approval=approval, current_candidates=cands, policy=policy,
        rights_matrix=rights_frozen, bundle_license=bundle_license, filter_fn=filter_fn, main_store=main_store,
        src_digest_fn=compute_skill_source_digest)
    if archive_check_fn is not None:
        archive_check_fn(staged.archive)
    return cands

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
    on_export_completed: Callable[[_rv.PolicyBundleState, _rv.PolicyBundleState], bool | None] | None = None,
    archive_check_fn: Callable[[_m.PublicBundleArchive], None] | None = None,
    pre_emit_state_fn: Callable[..., object] | None = None,
    dispatch_now_fn: Callable[[], datetime] | None = None,
    on_dispatch_verified: Callable[[_rv.PolicyBundleState, _rv.LockHwmState], None] | None = None,
) -> PublishLifecycleOutcome:
    """Execute crash-safe publish: verify -> durable intent persistence -> pre-emit verify -> emit -> completion."""
    if type(crash_after_emit_before_complete) is not bool:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid crash_after_emit_before_complete")
    require_opaque_id(export_id, label="export_id")
    require_canonical_timestamp(completed_at)
    require_callable(filter_fn, label="filter_fn")
    require_optional_callable(emit_fn, label="emit_fn")
    require_optional_callable(on_intent_committed, label="on_intent_committed")
    require_optional_callable(on_export_completed, label="on_export_completed")
    require_optional_callable(archive_check_fn, label="archive_check_fn")
    require_optional_callable(pre_emit_state_fn, label="pre_emit_state_fn")
    require_optional_callable(dispatch_now_fn, label="dispatch_now_fn")
    require_optional_callable(on_dispatch_verified, label="on_dispatch_verified")
    if emit_fn is not None and on_intent_committed is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "on_intent_committed persistence hook required before emit_fn")
    if emit_fn is not None and archive_check_fn is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "archive_check_fn privacy gate required before emit_fn")
    if emit_fn is not None and pre_emit_state_fn is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "pre_emit_state_fn required before emit_fn")
    if emit_fn is not None and dispatch_now_fn is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "dispatch_now_fn required before emit_fn")
    cands_snap = verify_pre_publish(
        staged, approval=approval, current_candidates=current_candidates, policy=policy, lock=lock,
        rights_matrix=rights_matrix, now=now, filter_fn=filter_fn, main_store=main_store,
        archive_check_fn=archive_check_fn)
    p_intent, lock_after = _rv.commit_export_intent(
        policy, lock, export_id=export_id, manifest=staged.manifest,
        skills=staged.skill_records, nonce=approval.message.nonce)
    if on_intent_committed is not None:
        on_intent_committed(p_intent, lock_after)
    cur_pol, cur_lock = p_intent, lock_after
    if emit_fn is not None:
        assert archive_check_fn is not None and pre_emit_state_fn is not None
        cur_pol, cur_lock = _verify_post_commit_dispatch(
            staged, export_id=export_id, approval=approval, current_candidates=cands_snap,
            p_intent=p_intent, lock_after=lock_after, filter_fn=filter_fn, main_store=main_store,
            archive_check_fn=archive_check_fn, pre_emit_state_fn=pre_emit_state_fn,
            src_digest_fn=compute_skill_source_digest, dispatch_now_fn=dispatch_now_fn)
        if on_dispatch_verified is not None:
            on_dispatch_verified(cur_pol, cur_lock)
    if (emit_fn is None or emit_fn(staged.archive) is not True
            or crash_after_emit_before_complete or on_export_completed is None):
        r_pol, r_lock = _refresh_post_commit_state(pre_emit_state_fn, p_intent, cur_pol, cur_lock, export_id=export_id)
        return PublishLifecycleOutcome(export_id, r_pol, r_lock, staged.archive, False)
    fin_state = _read_post_emit_state(
        pre_emit_state_fn, p_intent, cur_pol, cur_lock, export_id=export_id) if pre_emit_state_fn is not None else (
        cur_pol, cur_lock)
    if fin_state is None:
        r_pol, r_lock = _refresh_post_commit_state(pre_emit_state_fn, p_intent, cur_pol, cur_lock, export_id=export_id)
        return PublishLifecycleOutcome(export_id, r_pol, r_lock, staged.archive, False)
    fin_pol, fin_lock = fin_state
    p_done = _rv.record_export_completed(fin_pol, export_id=export_id, completed_at=completed_at)
    try:
        cas_ok = on_export_completed(p_done, fin_pol)
        if cas_ok is False:
            r_pol, r_lock = _refresh_post_commit_state(
                pre_emit_state_fn, p_intent, fin_pol, fin_lock, export_id=export_id)
            return PublishLifecycleOutcome(export_id, r_pol, r_lock, staged.archive, False)
        if cas_ok is not None and type(cas_ok) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "on_export_completed must return bool or None")
    except Exception:  # noqa: BLE001 — fail closed to MAYBE_EXPORTED on any post-emit callback error
        r_pol, r_lock = _refresh_post_commit_state(pre_emit_state_fn, p_intent, fin_pol, fin_lock, export_id=export_id)
        return PublishLifecycleOutcome(export_id, r_pol, r_lock, staged.archive, False)
    return PublishLifecycleOutcome(export_id, p_done, fin_lock, staged.archive, True)
