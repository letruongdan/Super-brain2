"""Application helpers for public bundle privacy checks, HWM reconciliation flags, and known-record matching."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
    PublicRevocationEntry,
    PublicSkillId,
    RejectCode,
    ResourceExportMapping,
    SkillCandidate,
    compute_public_skill_bundle_digest,
    compute_skill_source_digest,
    normalize_bundle_rel_path,
    require_destination,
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


def sanitize_public_text(
    text: str, filter_policy: FilterPolicy | None = None, *, placeholder: str = "<redacted>",
) -> str:
    """Return ``text`` only when privacy/leak-clean; otherwise replace with ``placeholder``."""
    return text if is_text_privacy_clean(text, filter_policy) else placeholder


def sanitize_candidate_public_name(candidate: SkillCandidate, filter_policy: FilterPolicy | None = None) -> str:
    """Return ``candidate.public_name`` iff privacy-clean and free of candidate-specific internal tokens."""
    if not is_text_privacy_clean(candidate.public_name, filter_policy):
        return "<redacted-skill>"
    tokens: list[str] = [candidate.skill_ref.skill_id, candidate.owner_id, *candidate.internal_forbidden_tokens]
    for ref in candidate.lineage:
        tokens.extend((ref.owner_id, ref.repo_id, ref.source.id))
    uniq = tuple(dict.fromkeys(tok for tok in tokens if tok))
    if scan_for_internal_leaks({"public_name": candidate.public_name}, forbidden_tokens=uniq):
        return "<redacted-skill>"
    return candidate.public_name


def safe_rejected_destination(
    destination: str | None, *, reject_code: RejectCode | None = None,
    filter_policy: FilterPolicy | None = None,
) -> str | None:
    """Return ``destination`` only when valid, privacy-clean, and not rejected for privacy/leak reasons."""
    if destination is None or reject_code in (RejectCode.INTERNAL_REF_LEAK, RejectCode.PRIVACY_FILTER_REJECTED):
        return None
    try:
        require_destination(destination)
    except (BrainError, PublicBundleError):
        return None
    return destination if is_text_privacy_clean(destination, filter_policy) else None


def are_observed_manifests_privacy_clean(
    observed_manifests: Sequence[PublicBundleManifest], filter_policy: FilterPolicy | None = None,
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
    revocation_entries: Sequence[PublicRevocationEntry] = (),
) -> bool:
    """Validate observed manifests and external revocation IDs with full archive-level privacy parity."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    try:
        for manifest in observed_manifests:
            m_dict: JsonValue = manifest.to_dict()
            if scan_for_internal_leaks(m_dict):
                return False
            seq_meta: JsonValue = {
                "bundle_sequence": manifest.bundle_sequence, "bundle_license": manifest.bundle_license,
            }
            _apply_strict(privacy, seq_meta, policy, "bad manifest metadata")
            _apply_strict(privacy, manifest.published_at, path_policy, "bad manifest timestamp")
            require_destination(manifest.target_destination)
            _check_public_path_privacy(privacy, manifest.target_destination, policy, path_policy, "bad manifest dest")
            seen_paths: set[str] = set()
            for skill in manifest.skills:
                s_meta: JsonValue = {
                    "public_name": skill.public_id.public_name, "license_spdx": skill.license_spdx,
                    "bundle_digest": skill.public_id.bundle_digest, "summary": skill.summary,
                }
                _apply_strict(privacy, s_meta, policy, "bad manifest skill metadata")
                for res in skill.resources:
                    r_meta: JsonValue = {"sha256": res.sha256, "size_bytes": res.size_bytes,
                                         "license_spdx": res.license_spdx, "attribution": res.attribution}
                    _apply_strict(privacy, r_meta, policy, "bad manifest resource metadata")
                    if res.bundle_path not in seen_paths:
                        seen_paths.add(res.bundle_path)
                        _check_public_path_privacy(privacy, res.bundle_path, policy, path_policy, "bad manifest path")
                    if res.bundle_path.startswith("skills/") and len(parts := res.bundle_path.split("/", 2)) == 3:
                        if parts[2] not in seen_paths:
                            seen_paths.add(parts[2])
                            _check_public_path_privacy(privacy, parts[2], policy, path_policy, "bad manifest path")
            for rev in manifest.revocations:
                rev_meta: JsonValue = {
                    "public_name": rev.public_id.public_name, "reason_code": rev.reason_code.value,
                    "bundle_digest": rev.public_id.bundle_digest,
                }
                _apply_strict(privacy, rev_meta, policy, "bad manifest revocation")
                _check_public_path_privacy(
                    privacy, rev.public_id.public_name, policy, path_policy, "bad manifest revocation name",
                )
                _apply_strict(privacy, rev.revoked_at, path_policy, "bad manifest revocation timestamp")
        for pid in additional_revoked_public_ids:
            p_meta: JsonValue = {"public_name": pid.public_name, "bundle_digest": pid.bundle_digest}
            if scan_for_internal_leaks(p_meta):
                return False
            _apply_strict(privacy, p_meta, policy, "bad additional revocation")
            _check_public_path_privacy(privacy, pid.public_name, policy, path_policy, "bad additional revocation")
        for rev in revocation_entries:
            c_meta: JsonValue = {"public_name": rev.public_id.public_name, "reason_code": rev.reason_code.value,
                                 "bundle_digest": rev.public_id.bundle_digest}
            if scan_for_internal_leaks(c_meta) or scan_for_internal_leaks(rev.revoked_at):
                return False
            _apply_strict(privacy, c_meta, policy, "bad computed revocation")
            _check_public_path_privacy(
                privacy, rev.public_id.public_name, policy, path_policy, "bad computed revocation name",
            )
            _apply_strict(privacy, rev.revoked_at, path_policy, "bad computed revocation timestamp")
    except (BrainError, PublicBundleError):
        return False
    return True


def _verify_candidate_digests(cand: SkillCandidate) -> None:
    for res in cand.resources:
        if digest_bytes(res.raw_bytes) != res.source_digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "known candidate resource source_digest mismatch")
    if compute_skill_source_digest(cand.resources) != cand.skill_ref.digest:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "known candidate skill_ref digest mismatch")


def match_known_export_records(
    observed_manifests: Sequence[PublicBundleManifest], known_candidates: Sequence[SkillCandidate],
    fn: PublicFilterFn | None = None,
) -> list[ExportedSkillRecord]:
    """Resolve authoritative ``ExportedSkillRecord`` mappings from known candidates, failing closed on ambiguity."""
    eff = fn if fn is not None else make_privacy_public_filter()
    by_pid: dict[PublicSkillId, ExportedSkillRecord] = {}
    for cand in known_candidates:
        _verify_candidate_digests(cand)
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


def match_known_export_records_by_sequence(
    observed_manifests: Sequence[PublicBundleManifest],
    known_candidates_by_sequence: Mapping[int, Sequence[SkillCandidate]],
    fn: PublicFilterFn | None = None,
) -> dict[int, list[ExportedSkillRecord]]:
    """Resolve per-sequence ``ExportedSkillRecord`` lists when ``PublicSkillId`` repeats across exports."""
    eff = fn if fn is not None else make_privacy_public_filter()
    valid_by_seq: dict[int, Sequence[SkillCandidate]] = {}
    for seq, cands in known_candidates_by_sequence.items():
        if type(seq) is not int or seq < 1:
            raise BrainError(ErrorCode.INVALID_INPUT,
                             "sequence key in known_candidates_by_sequence must be positive int")
        for cand in cands:
            _verify_candidate_digests(cand)
        valid_by_seq[seq] = cands
    out: dict[int, list[ExportedSkillRecord]] = {}
    for manifest in observed_manifests:
        cands = valid_by_seq.get(manifest.bundle_sequence, ())
        if cands:
            matched = match_known_export_records([manifest], cands, eff)
            if matched:
                out[manifest.bundle_sequence] = matched
    return out
