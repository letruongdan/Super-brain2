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
    o1_policy_regressed,
    repo_policies_regressed,
    require_aware_datetime,
    snapshot_bounded,
    status_evidence_rank,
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


def _read_and_verify_live_state(
    pre_emit_state_fn: Callable[[], Any], p_intent: _rv.PolicyBundleState, lock_after: _rv.LockHwmState,
    *, export_id: str, expected_bundle_license: str, main_store: _rv.MainStoreSkillSnapshot | None,
) -> tuple[_rv.PolicyBundleState, _rv.LockHwmState, Mapping[str, _m.ResourceDistributionEntry],
           _rv.MainStoreSkillSnapshot | None]:
    state_tuple = pre_emit_state_fn()
    if not isinstance(state_tuple, tuple) or len(state_tuple) != 4:
        raise BrainError(ErrorCode.INVALID_INPUT, "pre_emit_state_fn must return 4-tuple")
    raw_live_pol, raw_live_rights, live_main, raw_live_lock = state_tuple
    if not isinstance(raw_live_pol, _rv.PolicyBundleState) or not isinstance(raw_live_lock, _rv.LockHwmState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_emit_state_fn payload")
    _rv._require_pol_lock_v2(raw_live_pol, raw_live_lock)
    if not isinstance(raw_live_rights, Mapping) or (
        live_main is not None and not isinstance(live_main, _rv.MainStoreSkillSnapshot)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid pre_emit_state_fn payload")
    live_pol, live_lock, live_rights = raw_live_pol, raw_live_lock, freeze_mapping(raw_live_rights)
    if main_store is not None and live_main is None:
        raise _rv.reject(_m.RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    if live_pol.risk_policy_version != p_intent.risk_policy_version:
        raise _rv.reject(_m.RejectCode.APPROVAL_POLICY_VERSION_MISMATCH)
    if (live_pol.store_id != p_intent.store_id or live_pol.owner_id != p_intent.owner_id
            or live_pol.trust_generation != p_intent.trust_generation
            or live_pol.next_bundle_sequence < p_intent.next_bundle_sequence
            or live_pol.export_intents.get(export_id) != p_intent.export_intents[export_id]):
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    if (live_pol.reconciliation_required or live_lock.reconciliation_required
            or live_pol.security_markers_unverified or live_lock.security_markers_unverified
            or live_lock.trust_generation_hwm < lock_after.trust_generation_hwm
            or live_lock.export_sequence_hwm < lock_after.export_sequence_hwm
            or live_lock.security_epoch_hwm < lock_after.security_epoch_hwm
            or live_pol.trust_generation < live_lock.trust_generation_hwm
            or live_pol.next_bundle_sequence <= live_lock.export_sequence_hwm
            or live_pol.security_epoch < live_lock.security_epoch_hwm):
        raise _rv.reject(_m.RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if (live_pol.o1_policy.decision_status is _m.O1DecisionStatus.UNRESOLVED
            or live_pol.o1_policy.bundle_license_spdx is None):
        raise _rv.reject(_m.RejectCode.O1_LICENSE_UNRESOLVED, ErrorCode.POLICY_UNAVAILABLE)
    if expected_bundle_license != live_pol.o1_policy.bundle_license_spdx:
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    return live_pol, live_lock, live_rights, live_main


def verify_post_commit_dispatch(
    staged: Any, *, export_id: str, approval: Any, current_candidates: Sequence[_m.SkillCandidate],
    p_intent: _rv.PolicyBundleState, lock_after: _rv.LockHwmState,
    filter_fn: Callable[[bytes, str], bytes],
    main_store: _rv.MainStoreSkillSnapshot | None, archive_check_fn: Callable[[_m.PublicBundleArchive], None],
    pre_emit_state_fn: Callable[..., Any],
    src_digest_fn: Callable[[Sequence[_m.SkillResourceInput]], str],
    dispatch_now_fn: Callable[[], datetime] | None = None,
) -> tuple[_rv.PolicyBundleState, _rv.LockHwmState]:
    cands_snap = snapshot_bounded(
        current_candidates, _m.MAX_BUNDLE_SKILLS, label="current_candidates",
        over_error_fn=lambda: _rv.reject(_m.RejectCode.INVALID_SCOPE),
    )
    if not cands_snap:
        raise _rv.reject(_m.RejectCode.INVALID_SCOPE)
    if dispatch_now_fn is None:
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "dispatch_now_fn required before emit_fn")
    archive_check_fn(staged.archive)
    live_pol, live_lock, live_rights, live_main = _read_and_verify_live_state(
        pre_emit_state_fn, p_intent, lock_after, export_id=export_id,
        expected_bundle_license=staged.manifest.bundle_license, main_store=main_store)
    assert live_pol.o1_policy.bundle_license_spdx is not None
    chk_cands_and_rights(cands_snap, live_rights, live_main)
    verify_live_candidates_and_archive(
        staged, approval=approval, current_candidates=cands_snap, policy=live_pol,
        rights_matrix=live_rights, bundle_license=live_pol.o1_policy.bundle_license_spdx,
        filter_fn=filter_fn, main_store=live_main, src_digest_fn=src_digest_fn)
    disp_now = require_aware_datetime(dispatch_now_fn(), label="dispatch_now")
    if disp_now >= approval.message.expires_at:
        raise _rv.reject(_m.RejectCode.APPROVAL_EXPIRED)
    live_pol2, live_lock2, live_rights2, live_main2 = _read_and_verify_live_state(
        pre_emit_state_fn, p_intent, lock_after, export_id=export_id,
        expected_bundle_license=staged.manifest.bundle_license, main_store=main_store)
    if (live_pol2, live_lock2, live_rights2, live_main2) != (live_pol, live_lock, live_rights, live_main):
        raise _rv.reject(_m.RejectCode.APPROVAL_INVALID)
    return live_pol2, live_lock2


def _intent_core_tuple(rec: _m.ExportIntentRecord) -> tuple[Any, ...]:
    return (
        rec.export_id, rec.bundle_sequence, rec.destination, rec.manifest_digest,
        rec.skills, rec.revocations_included, rec.created_at,
    )


def _latches_clean_or_advanced(
    fin_pol: _rv.PolicyBundleState, fin_lock: _rv.LockHwmState,
    cur_pol: _rv.PolicyBundleState, cur_lock: _rv.LockHwmState, *, allow_exported_status: bool,
) -> bool:
    if not allow_exported_status and (
        fin_pol.reconciliation_required or fin_lock.reconciliation_required
        or fin_pol.security_markers_unverified or fin_lock.security_markers_unverified
    ):
        return False
    cleared = (
        (cur_pol.reconciliation_required and not fin_pol.reconciliation_required)
        or (cur_lock.reconciliation_required and not fin_lock.reconciliation_required)
        or (cur_pol.security_markers_unverified and not fin_pol.security_markers_unverified)
        or (cur_lock.security_markers_unverified and not fin_lock.security_markers_unverified)
    )
    return (not cleared) or (fin_pol.used_nonces > cur_pol.used_nonces)


def _monotonic_pol_lock(
    fin_pol: _rv.PolicyBundleState, fin_lock: _rv.LockHwmState,
    p_intent: _rv.PolicyBundleState, cur_pol: _rv.PolicyBundleState, cur_lock: _rv.LockHwmState,
    *, export_id: str, allow_exported_status: bool = False,
) -> bool:
    if (fin_pol.store_id != p_intent.store_id or fin_pol.owner_id != p_intent.owner_id
            or fin_pol.trust_generation != p_intent.trust_generation):
        return False
    exp_int, fin_int = p_intent.export_intents[export_id], fin_pol.export_intents.get(export_id)
    if fin_int is None or (not allow_exported_status and fin_int != exp_int):
        return False
    if allow_exported_status:
        cur_int = cur_pol.export_intents.get(export_id)
        min_rank = max(
            status_evidence_rank(exp_int.status.value),
            status_evidence_rank(cur_int.status.value) if cur_int is not None else 0,
        )
        if (_intent_core_tuple(fin_int) != _intent_core_tuple(exp_int)
                or status_evidence_rank(fin_int.status.value) < min_rank
                or (cur_int is not None and cur_int.completed_at is not None
                    and fin_int.completed_at != cur_int.completed_at)):
            return False
    for eid, cur_s in cur_pol.export_intents.items():
        if eid == export_id:
            continue
        fin_s = fin_pol.export_intents.get(eid)
        if (fin_s is None or _intent_core_tuple(fin_s) != _intent_core_tuple(cur_s)
                or status_evidence_rank(fin_s.status.value) < status_evidence_rank(cur_s.status.value)
                or (cur_s.completed_at is not None and fin_s.completed_at != cur_s.completed_at)):
            return False
    rev_pairs: tuple[tuple[Mapping[Any, Any], Mapping[Any, Any]], ...] = (
        (cur_pol.revoked_skill_ids, fin_pol.revoked_skill_ids),
        (cur_pol.revoked_skill_refs, fin_pol.revoked_skill_refs),
        (cur_pol.revoked_rights_digests, fin_pol.revoked_rights_digests),
        (cur_pol.revoked_public_ids, fin_pol.revoked_public_ids),
    )
    rev_ok = all(fin_m.get(k) == v for cur_m, fin_m in rev_pairs for k, v in cur_m.items())
    return (
        rev_ok
        and _latches_clean_or_advanced(
            fin_pol, fin_lock, cur_pol, cur_lock, allow_exported_status=allow_exported_status)
        and not o1_policy_regressed(cur_pol.o1_policy, fin_pol.o1_policy)
        and not repo_policies_regressed(cur_pol.repo_policies, fin_pol.repo_policies)
        and fin_pol.security_epoch >= max(cur_pol.security_epoch, p_intent.security_epoch)
        and fin_pol.next_bundle_sequence >= max(cur_pol.next_bundle_sequence, p_intent.next_bundle_sequence)
        and fin_pol.used_nonces >= (cur_pol.used_nonces | p_intent.used_nonces)
        and fin_pol.quarantined_digests >= cur_pol.quarantined_digests
        and fin_lock.trust_generation_hwm >= cur_lock.trust_generation_hwm
        and fin_lock.export_sequence_hwm >= cur_lock.export_sequence_hwm
        and fin_lock.security_epoch_hwm >= cur_lock.security_epoch_hwm
        and fin_pol.security_epoch >= fin_lock.security_epoch_hwm
        and fin_pol.trust_generation >= fin_lock.trust_generation_hwm
        and fin_pol.next_bundle_sequence > fin_lock.export_sequence_hwm
    )


def read_post_emit_state_for_completion(
    pre_emit_state_fn: Callable[..., Any], p_intent: _rv.PolicyBundleState,
    cur_pol: _rv.PolicyBundleState, cur_lock: _rv.LockHwmState, *, export_id: str,
) -> tuple[_rv.PolicyBundleState, _rv.LockHwmState] | None:
    try:
        state_tuple = pre_emit_state_fn()
        if not isinstance(state_tuple, tuple) or len(state_tuple) != 4:
            return None
        fin_pol, _, _, fin_lock = state_tuple
        if not isinstance(fin_pol, _rv.PolicyBundleState) or not isinstance(fin_lock, _rv.LockHwmState):
            return None
        _rv._require_pol_lock_v2(fin_pol, fin_lock)
        if not _monotonic_pol_lock(fin_pol, fin_lock, p_intent, cur_pol, cur_lock, export_id=export_id):
            return None
        return fin_pol, fin_lock
    except Exception:  # noqa: BLE001 — fail closed to MAYBE_EXPORTED on post-emit state drift/error
        return None


def refresh_monotonic_post_commit_state(
    pre_emit_state_fn: Callable[..., Any] | None, p_intent: _rv.PolicyBundleState,
    cur_pol: _rv.PolicyBundleState, cur_lock: _rv.LockHwmState, *, export_id: str,
) -> tuple[_rv.PolicyBundleState, _rv.LockHwmState]:
    """Return latest monotonic 4-tuple state when available, else fallback to ``(cur_pol, cur_lock)``."""
    if pre_emit_state_fn is None:
        return cur_pol, cur_lock
    try:
        state_tuple = pre_emit_state_fn()
        if not isinstance(state_tuple, tuple) or len(state_tuple) != 4:
            return cur_pol, cur_lock
        fin_pol, _, _, fin_lock = state_tuple
        if not isinstance(fin_pol, _rv.PolicyBundleState) or not isinstance(fin_lock, _rv.LockHwmState):
            return cur_pol, cur_lock
        _rv._require_pol_lock_v2(fin_pol, fin_lock)
        if _monotonic_pol_lock(fin_pol, fin_lock, p_intent, cur_pol, cur_lock,
                               export_id=export_id, allow_exported_status=True):
            return fin_pol, fin_lock
    except Exception:  # noqa: BLE001 — fail closed keeping best verified state
        return cur_pol, cur_lock
    return cur_pol, cur_lock
