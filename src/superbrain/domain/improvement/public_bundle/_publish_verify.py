"""Pre-publish and post-commit pre-dispatch verification helpers for SP6 public bundles."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from superbrain.core import _kernel_approval as _ka
from superbrain.core.canonical import canonical_json, digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import models as _m
from superbrain.domain.improvement.public_bundle import revocation as _rv
from superbrain.domain.improvement.public_bundle._guards import (
    freeze_mapping,
    require_aware_datetime,
)
from superbrain.domain.improvement.public_bundle._leak_scan import scan_for_internal_leaks


def require_utf8_bytes(raw_bytes: bytes) -> str:
    if type(raw_bytes) is not bytes:
        raise _rv.reject(_m.RejectCode.PRIVACY_FILTER_REJECTED)
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _rv.reject(_m.RejectCode.PRIVACY_FILTER_REJECTED) from exc


def filter_utf8(filter_fn: Callable[[bytes, str], bytes], raw: bytes, rel_path: str) -> bytes:
    require_utf8_bytes(raw)
    out = filter_fn(raw, rel_path)
    require_utf8_bytes(out)
    return out


def chk_out_dig(dig: str, policy: _rv.PolicyBundleState) -> None:
    if dig in policy.quarantined_digests:
        raise _rv.reject(_m.RejectCode.RESOURCE_QUARANTINED)
    if dig in policy.revoked_rights_digests:
        raise _rv.reject(_m.RejectCode.RIGHTS_DISALLOWED)


def rej_if(cond: object, code: _m.RejectCode) -> None:
    if cond:
        raise _rv.reject(code)


def cjson(payload: JsonValue) -> bytes:
    validate_json(payload, reject_floats=True)
    return canonical_json(payload)


def collect_forbidden_tokens(candidate: _m.SkillCandidate) -> tuple[str, ...]:
    toks = [candidate.skill_ref.skill_id, candidate.owner_id, *candidate.internal_forbidden_tokens,
            *(s for ref in candidate.lineage for s in (ref.owner_id, ref.repo_id, ref.source.id))]
    return tuple(dict.fromkeys(tok for tok in toks if tok))


def chk_cands_and_rights(candidates: object, rights_matrix: object, main_store: object) -> None:
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidates")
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
    if main_store is not None:
        if not isinstance(main_store, _rv.MainStoreSkillSnapshot):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid main_store")
        main_store.__post_init__()


def require_export_ready(policy: _rv.PolicyBundleState, lock: _rv.LockHwmState) -> str:
    _rv._require_pol_lock_v2(policy, lock)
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
        chk_out_dig(ref.source.digest, policy)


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


def verify_candidate_eligibility(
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


def verify_approval_binding(staged: Any, approval: Any, policy: _rv.PolicyBundleState, now: datetime) -> None:
    msg: _ka.ApprovalMessage = approval.message
    if not isinstance(msg, _ka.ApprovalMessage) or type(approval.channel) is not _ka.ApprovalChannel:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid approval payload")
    require_aware_datetime(msg.expires_at, label="approval.expires_at")
    rej_if(approval.channel not in _ka.SIGNER_CHANNELS, _m.RejectCode.APPROVAL_CHANNEL_DISALLOWED)
    rej_if(approval.assurance is not _ka.assurance_for(approval.channel)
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
        rej_if(bad, code)
    rej_if(tuple(sorted(msg.resource_digests, key=lambda d: d.name)) != staged.approval_resource_digests
           or set(approval.approved_filtered_bytes) != set(staged.filtered_bytes_by_path)
           or any(approval.approved_filtered_bytes[p] != b for p, b in staged.filtered_bytes_by_path.items()),
           _m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    rej_if(tuple(sorted(approval.approved_source_refs, key=repr))
           != tuple(sorted((r.source_skill_ref for r in staged.skill_records), key=repr)),
           _m.RejectCode.APPROVAL_SUBJECT_MISMATCH)


def verify_live_candidates_and_archive(
    staged: Any, *, approval: Any, current_candidates: Sequence[_m.SkillCandidate],
    policy: _rv.PolicyBundleState, rights_matrix: Mapping[str, _m.ResourceDistributionEntry],
    bundle_license: str, filter_fn: Callable[[bytes, str], bytes],
    main_store: _rv.MainStoreSkillSnapshot | None, src_digest_fn: Callable[[Sequence[_m.SkillResourceInput]], str],
) -> None:
    candidate_by_ref = {c.skill_ref: c for c in current_candidates}
    if (len(candidate_by_ref) != len(current_candidates) or len(candidate_by_ref) != len(staged.skill_records)
            or len(staged.manifest.skills) != len(staged.skill_records)):
        raise _rv.reject(_m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    chg = _m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL
    manifest_skills_by_name = {s.public_id.public_name: s for s in staged.manifest.skills}
    expected_archive_files, all_tokens = list[tuple[str, bytes]](), list[str]()
    for record in staged.skill_records:
        rej_if(record.public_id in policy.revoked_public_ids, _m.RejectCode.SKILL_REVOKED)
        current, m_skill = candidate_by_ref.get(record.source_skill_ref), manifest_skills_by_name.get(
            record.public_id.public_name)
        if (current is None or m_skill is None or current.public_name != record.public_id.public_name
                or m_skill.public_id != record.public_id or m_skill.summary != current.summary):
            raise _rv.reject(chg)
        rej_if(src_digest_fn(current.resources) != current.skill_ref.digest, _m.RejectCode.SOURCE_DIGEST_MISMATCH)
        entries = verify_candidate_eligibility(current, policy, rights_matrix, main_store=main_store)
        pfx = f"skills/{current.public_name}/"
        cur_by_path = {_m.normalize_bundle_rel_path(f"{pfx}{r.rel_path}"): r for r in current.resources}
        m_res_by_path = {r.bundle_path: r for r in m_skill.resources}
        rej_if(
            len(cur_by_path) != len(record.resource_mappings) or len(m_res_by_path) != len(record.resource_mappings),
            chg,
        )
        res_licenses: set[str] = set()
        for m in record.resource_mappings:
            cur_res, m_res = cur_by_path.get(m.bundle_path), m_res_by_path.get(m.bundle_path)
            if (cur_res is None or m_res is None or cur_res.source_digest != m.source_resource_digest
                    or digest_bytes(cur_res.raw_bytes) != m.source_resource_digest):
                raise _rv.reject(chg)
            cur_f = filter_utf8(filter_fn, cur_res.raw_bytes, cur_res.rel_path)
            cur_f_digest = digest_bytes(cur_f)
            rej_if(cur_f != approval.approved_filtered_bytes[m.bundle_path] or cur_f_digest != m.filtered_digest, chg)
            cur_entry = entries[cur_res.rel_path]
            exp_attr = cur_entry.attribution_label or (
                "owner-authored" if cur_entry.origin is _m.ResourceOrigin.OWNER_AUTHORED else "third-party-verified")
            rej_if(cur_entry.license_spdx is None or m_res.license_spdx != cur_entry.license_spdx
                   or m_res.attribution != exp_attr or m_res.sha256 != cur_f_digest
                   or m_res.size_bytes != len(cur_f), chg)
            assert cur_entry.license_spdx is not None
            res_licenses.add(cur_entry.license_spdx)
            expected_archive_files.append((m.bundle_path, cur_f))
            chk_out_dig(cur_f_digest, policy)
        rej_if(m_skill.license_spdx != (next(iter(res_licenses)) if len(res_licenses) == 1 else bundle_license), chg)
        all_tokens.extend(collect_forbidden_tokens(current))
    expected_revs = _rv.compute_required_revocations(policy, fallback_timestamp=staged.manifest.published_at)
    expected_rev_pids = {r.public_id for r in expected_revs}
    rej_if(tuple((f.bundle_path, f.content_bytes) for f in staged.archive.files) != tuple(expected_archive_files), chg)
    rej_if(any(s.public_id in expected_rev_pids for s in staged.manifest.skills), _m.RejectCode.SKILL_REVOKED)
    rej_if(expected_revs != staged.manifest.revocations, _m.RejectCode.REVOCATION_LIST_STALE)
    rej_if(scan_for_internal_leaks(staged.archive.to_dict(), forbidden_tokens=all_tokens),
           _m.RejectCode.INTERNAL_REF_LEAK)


def verify_post_commit_dispatch(
    staged: Any, *, export_id: str, approval: Any, current_candidates: Sequence[_m.SkillCandidate],
    p_intent: _rv.PolicyBundleState, lock_after: _rv.LockHwmState,
    rights_matrix: Mapping[str, _m.ResourceDistributionEntry], filter_fn: Callable[[bytes, str], bytes],
    main_store: _rv.MainStoreSkillSnapshot | None, archive_check_fn: Callable[[_m.PublicBundleArchive], None],
    pre_emit_state_fn: Callable[
        [], tuple[_rv.PolicyBundleState, Mapping[str, _m.ResourceDistributionEntry], _rv.MainStoreSkillSnapshot | None]
    ] | None,
    src_digest_fn: Callable[[Sequence[_m.SkillResourceInput]], str],
) -> None:
    if pre_emit_state_fn is not None:
        state_tuple = pre_emit_state_fn()
        if not isinstance(state_tuple, tuple) or len(state_tuple) != 3:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_emit_state_fn payload")
        raw_live_pol, raw_live_rights, live_main = state_tuple
        _rv._require_pol_lock_v2(raw_live_pol, lock_after)
        if not isinstance(raw_live_rights, Mapping) or (
            live_main is not None and not isinstance(live_main, _rv.MainStoreSkillSnapshot)
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_emit_state_fn payload")
        live_pol, live_rights = raw_live_pol, freeze_mapping(raw_live_rights)
        if (live_pol.store_id != p_intent.store_id or live_pol.owner_id != p_intent.owner_id
                or live_pol.trust_generation != p_intent.trust_generation
                or live_pol.next_bundle_sequence < p_intent.next_bundle_sequence
                or live_pol.export_intents.get(export_id) != p_intent.export_intents[export_id]):
            raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    else:
        live_pol, live_rights, live_main = p_intent, freeze_mapping(rights_matrix), main_store
    if (live_pol.reconciliation_required or lock_after.reconciliation_required
            or live_pol.security_markers_unverified or lock_after.security_markers_unverified
            or live_pol.security_epoch < lock_after.security_epoch_hwm):
        raise _rv.reject(_m.RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if (live_pol.o1_policy.decision_status is _m.O1DecisionStatus.UNRESOLVED
            or live_pol.o1_policy.bundle_license_spdx is None):
        raise _rv.reject(_m.RejectCode.O1_LICENSE_UNRESOLVED, ErrorCode.POLICY_UNAVAILABLE)
    if staged.manifest.bundle_license != live_pol.o1_policy.bundle_license_spdx:
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    chk_cands_and_rights(current_candidates, live_rights, live_main)
    verify_live_candidates_and_archive(
        staged, approval=approval, current_candidates=current_candidates, policy=live_pol,
        rights_matrix=live_rights, bundle_license=live_pol.o1_policy.bundle_license_spdx,
        filter_fn=filter_fn, main_store=live_main, src_digest_fn=src_digest_fn)
    archive_check_fn(staged.archive)
