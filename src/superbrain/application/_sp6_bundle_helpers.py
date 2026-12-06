"""Application helpers for public bundle privacy checks, HWM reconciliation flags, and known-record matching."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from superbrain.application._sp6_bundle_privacy import (
    _apply_strict,
    _check_public_path_privacy,
    make_privacy_public_filter,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import (
    ExportedSkillRecord,
    LockHwmState,
    PolicyBundleState,
    PublicBundleError,
    PublicBundleManifest,
    PublicFilterFn,
    PublicSkillId,
    ResourceExportMapping,
    SkillCandidate,
    compute_public_skill_bundle_digest,
    normalize_bundle_rel_path,
    scan_for_internal_leaks,
)


def is_export_reconcile_required(policy: PolicyBundleState, lock: LockHwmState) -> bool:
    """Return True iff any lock/policy latch or HWM skew blocks public export staging or commit."""
    return (
        policy.reconciliation_required or lock.reconciliation_required
        or policy.security_markers_unverified or lock.security_markers_unverified
        or policy.trust_generation < lock.trust_generation_hwm
        or policy.next_bundle_sequence <= lock.export_sequence_hwm
        or policy.security_epoch < lock.security_epoch_hwm
    )


def is_text_privacy_clean(text: str, filter_policy: FilterPolicy | None = None) -> bool:
    """Return True only when ``text`` passes surrogate, path/secret privacy filter, and internal leak scans."""
    if not isinstance(text, str) or any("\ud800" <= ch <= "\udfff" for ch in text):
        return False
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    try:
        if scan_for_internal_leaks({"text": text}):
            return False
        _check_public_path_privacy(privacy, text, policy, path_policy, "privacy filter rejected text")
        _apply_strict(privacy, text, policy, "privacy filter rejected text")
    except (BrainError, PublicBundleError):
        return False
    return True


def are_observed_manifests_privacy_clean(
    observed_manifests: Sequence[PublicBundleManifest], filter_policy: FilterPolicy | None = None,
) -> bool:
    """Validate observed manifest destinations, skill metadata, paths, and revocations for leak/privacy hygiene."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    try:
        for manifest in observed_manifests:
            m_dict: JsonValue = manifest.to_dict()
            if scan_for_internal_leaks(m_dict):
                return False
            _check_public_path_privacy(privacy, manifest.target_destination, policy, path_policy, "bad manifest dest")
            for skill in manifest.skills:
                s_meta: JsonValue = {
                    "public_name": skill.public_id.public_name, "license_spdx": skill.license_spdx,
                    "bundle_digest": skill.public_id.bundle_digest, "summary": skill.summary,
                }
                _apply_strict(privacy, s_meta, policy, "bad manifest skill metadata")
                for res in skill.resources:
                    _check_public_path_privacy(privacy, res.bundle_path, policy, path_policy, "bad manifest path")
            for rev in manifest.revocations:
                r_meta: JsonValue = {
                    "public_name": rev.public_id.public_name, "reason_code": rev.reason_code.value,
                    "bundle_digest": rev.public_id.bundle_digest,
                }
                _apply_strict(privacy, r_meta, policy, "bad manifest revocation")
    except (BrainError, PublicBundleError):
        return False
    return True


def match_known_export_records(
    observed_manifests: Sequence[PublicBundleManifest], known_candidates: Sequence[SkillCandidate],
    fn: PublicFilterFn | None = None,
) -> list[ExportedSkillRecord]:
    """Resolve authoritative ``ExportedSkillRecord`` mappings from known candidates, failing closed on ambiguity."""
    eff = fn if fn is not None else make_privacy_public_filter()
    by_pid: dict[PublicSkillId, ExportedSkillRecord] = {}
    for cand in known_candidates:
        for entry in (e for m in observed_manifests for e in m.skills):
            if entry.public_id.public_name != cand.public_name or len(entry.resources) != len(cand.resources):
                continue
            by_path = {r.bundle_path: r for r in entry.resources}
            items, mappings = [], []
            for res in sorted(cand.resources, key=lambda r: r.rel_path):
                bp = normalize_bundle_rel_path(f"skills/{cand.public_name}/{res.rel_path}")
                m_res = by_path.get(bp)
                try:
                    res.raw_bytes.decode("utf-8")
                    f_bytes = eff(res.raw_bytes, res.rel_path)
                    f_bytes.decode("utf-8")
                except (BrainError, PublicBundleError, UnicodeDecodeError):
                    break
                f_dig = digest_bytes(f_bytes)
                if m_res is None or f_dig != m_res.sha256:
                    break
                items.append((res.rel_path, f_bytes, m_res.license_spdx))
                mappings.append(ResourceExportMapping(bp, res.source_digest, f_dig))
            else:
                if compute_public_skill_bundle_digest(cand.public_name, items) == entry.public_id.bundle_digest:
                    rec = ExportedSkillRecord(cand.skill_ref, entry.public_id, tuple(mappings))
                    if entry.public_id in by_pid and by_pid[entry.public_id] != rec:
                        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "ambiguous known_candidates match for public_id")
                    by_pid[entry.public_id] = rec
    return list(by_pid.values())
