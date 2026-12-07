"""Application helpers for public bundle privacy checks, HWM reconciliation flags, and known-record matching."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from superbrain.application._sp6_bundle_privacy import (
    _apply_strict,
    _check_public_path_privacy,
    assert_manifest_privacy_clean,
    assert_revocation_entry_privacy_clean,
    make_privacy_public_filter,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_base import LineageRef, ObjectRef
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import (
    MAX_BUNDLE_SKILLS,
    ExportedSkillRecord,
    LockHwmState,
    PolicyBundleState,
    PublicBundleError,
    PublicBundleManifest,
    PublicFilterFn,
    PublicRevocationEntry,
    PublicSkillId,
    RejectCode,
    ResourceDistributionEntry,
    ResourceExportMapping,
    SkillCandidate,
    compute_public_skill_bundle_digest,
    compute_skill_source_digest,
    normalize_bundle_rel_path,
    require_destination,
    scan_for_internal_leaks,
)
from superbrain.domain.improvement.public_bundle._guards import snapshot_bounded


def _chk_seq(val: object, label: str) -> None:
    if not isinstance(val, Sequence) or isinstance(val, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")


def _chk_cands(candidates: object, label: str = "candidates", *, validate_elements: bool = True) -> None:
    _chk_seq(candidates, label)
    assert isinstance(candidates, Sequence)
    for cand in candidates:
        if not isinstance(cand, SkillCandidate):
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label} entry")
        if validate_elements:
            cand.__post_init__()


def _chk_manifests(observed_manifests: object) -> None:
    _chk_seq(observed_manifests, "observed_manifests")
    assert isinstance(observed_manifests, Sequence)
    for m in observed_manifests:
        if not isinstance(m, PublicBundleManifest):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid observed_manifest")
        m.__post_init__()


def _chk_str_seq(values: object, label: str) -> None:
    _chk_seq(values, label)
    assert isinstance(values, Sequence)
    if not all(isinstance(v, str) for v in values):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label} entry")


def _chk_rights_map(rights_matrix: object) -> None:
    if not isinstance(rights_matrix, Mapping) or not all(
        isinstance(k, str) and isinstance(v, ResourceDistributionEntry) for k, v in rights_matrix.items()
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid rights_matrix")
    for v in rights_matrix.values():
        v.__post_init__()


def is_export_reconcile_required(policy: PolicyBundleState, lock: LockHwmState) -> bool:
    """Return True iff any lock/policy latch or HWM skew blocks public export staging or commit."""
    if not isinstance(policy, PolicyBundleState) or not isinstance(lock, LockHwmState):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid policy or lock")
    return (
        policy.reconciliation_required or lock.reconciliation_required
        or policy.security_markers_unverified or lock.security_markers_unverified
        or policy.trust_generation < lock.trust_generation_hwm
        or policy.next_bundle_sequence <= lock.export_sequence_hwm
        or policy.security_epoch < lock.security_epoch_hwm
    )


def _extract_cand_tokens(cand: SkillCandidate) -> list[str]:
    tokens = [cand.skill_ref.skill_id, cand.owner_id, *cand.internal_forbidden_tokens]
    for ref in cand.lineage:
        if (not isinstance(ref, LineageRef) or not isinstance(ref.owner_id, str)
                or not isinstance(ref.repo_id, str)
                or not isinstance(getattr(ref, "source", None), ObjectRef)
                or not isinstance(ref.source.id, str)):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid lineage ref")
        tokens.extend((ref.owner_id, ref.repo_id, ref.source.id))
    return tokens


def collect_candidates_forbidden_tokens(candidates: Sequence[SkillCandidate]) -> tuple[str, ...]:
    """Aggregate internal skill/owner/lineage/custom forbidden tokens across a sequence of candidates."""
    _chk_cands(candidates, "candidates", validate_elements=False)
    tokens: list[str] = []
    for cand in candidates:
        tokens.extend(_extract_cand_tokens(cand))
    return tuple(dict.fromkeys(tok for tok in tokens if tok))


def collect_valid_candidate_tokens_with_completeness(
    candidates: object, *, max_items: int = MAX_BUNDLE_SKILLS,
) -> tuple[tuple[str, ...], bool]:
    """Collect valid tokens field-by-field within ``max_items`` and report whether scan was complete."""
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes, bytearray, memoryview)):
        return (), False
    tokens: list[str] = []
    complete = True
    for idx, cand in enumerate(candidates):
        if idx >= max_items:
            return (), False
        if not isinstance(cand, SkillCandidate):
            complete = False
            continue
        sref = getattr(cand, "skill_ref", None)
        sid = getattr(sref, "skill_id", None)
        if isinstance(sid, str):
            tokens.append(sid)
        else:
            complete = False
        oid = getattr(cand, "owner_id", None)
        if isinstance(oid, str):
            tokens.append(oid)
        else:
            complete = False
        ift = getattr(cand, "internal_forbidden_tokens", None)
        if isinstance(ift, tuple):
            for tok in ift:
                if isinstance(tok, str):
                    tokens.append(tok)
                else:
                    complete = False
        else:
            complete = False
        lin = getattr(cand, "lineage", None)
        if isinstance(lin, frozenset):
            for ref in lin:
                if isinstance(ref, LineageRef):
                    if isinstance(ref.owner_id, str):
                        tokens.append(ref.owner_id)
                    else:
                        complete = False
                    if isinstance(ref.repo_id, str):
                        tokens.append(ref.repo_id)
                    else:
                        complete = False
                    src = getattr(ref, "source", None)
                    src_id = getattr(src, "id", None)
                    if isinstance(src, ObjectRef) and isinstance(src_id, str):
                        tokens.append(src_id)
                    else:
                        complete = False
                else:
                    complete = False
        else:
            complete = False
    return tuple(dict.fromkeys(tok for tok in tokens if tok)), complete


class _SnapshotOverCapError(Exception):
    pass


def snapshot_candidates_and_tokens(
    candidates: object, *, max_items: int = MAX_BUNDLE_SKILLS,
) -> tuple[tuple[SkillCandidate, ...] | None, tuple[str, ...], bool]:
    """Snapshot non-str ``Sequence`` once up to ``max_items`` and collect forbidden tokens from that snapshot."""
    _chk_seq(candidates, "candidates")
    try:
        snap = snapshot_bounded(candidates, max_items, label="candidates", over_error_fn=_SnapshotOverCapError)
    except _SnapshotOverCapError:
        return None, (), False
    toks, complete = collect_valid_candidate_tokens_with_completeness(snap, max_items=max_items)
    return snap, toks, complete


def collect_valid_candidate_tokens_bounded(
    candidates: object, *, max_items: int = MAX_BUNDLE_SKILLS,
) -> tuple[str, ...]:
    """Collect forbidden tokens from valid ``SkillCandidate`` entries within ``max_items`` without raising."""
    return collect_valid_candidate_tokens_with_completeness(candidates, max_items=max_items)[0]


def is_text_privacy_clean(
    text: str, filter_policy: FilterPolicy | None = None, *, forbidden_tokens: Sequence[str] = (),
) -> bool:
    """Return True only when ``text`` passes surrogate, path/secret privacy filter, and internal leak scans."""
    if filter_policy is not None and not isinstance(filter_policy, FilterPolicy):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_policy")
    _chk_str_seq(forbidden_tokens, "forbidden_tokens")
    if not isinstance(text, str) or any("\ud800" <= ch <= "\udfff" for ch in text):
        return False
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    try:
        if scan_for_internal_leaks({"text": text}, forbidden_tokens=forbidden_tokens):
            return False
        _check_public_path_privacy(privacy, text, policy, path_policy, "privacy filter rejected text")
        _apply_strict(privacy, text, policy, "privacy filter rejected text")
    except (BrainError, PublicBundleError):
        return False
    return True


def sanitize_public_text(
    text: str, filter_policy: FilterPolicy | None = None, *, placeholder: str = "<redacted>",
    forbidden_tokens: Sequence[str] = (),
) -> str:
    """Return ``text`` only when privacy/leak-clean; otherwise replace with ``placeholder``."""
    return text if is_text_privacy_clean(text, filter_policy, forbidden_tokens=forbidden_tokens) else placeholder


def sanitize_candidate_public_name(
    candidate: SkillCandidate, filter_policy: FilterPolicy | None = None,
    *, extra_forbidden_tokens: Sequence[str] = (),
) -> str:
    """Return ``candidate.public_name`` iff privacy-clean and free of candidate or bundle internal tokens."""
    if not isinstance(candidate, SkillCandidate):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate")
    _chk_str_seq(extra_forbidden_tokens, "extra_forbidden_tokens")
    uniq = tuple(dict.fromkeys((*collect_candidates_forbidden_tokens((candidate,)), *extra_forbidden_tokens)))
    return (
        candidate.public_name
        if is_text_privacy_clean(candidate.public_name, filter_policy, forbidden_tokens=uniq)
        else "<redacted-skill>"
    )


def safe_rejected_destination(
    destination: str | None, *, reject_code: RejectCode | None = None,
    filter_policy: FilterPolicy | None = None, forbidden_tokens: Sequence[str] = (),
) -> str | None:
    """Return ``destination`` only when valid, privacy-clean, and not rejected for privacy/leak reasons."""
    if reject_code is not None and type(reject_code) is not RejectCode:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid reject_code")
    if filter_policy is not None and not isinstance(filter_policy, FilterPolicy):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_policy")
    _chk_str_seq(forbidden_tokens, "forbidden_tokens")
    if destination is None or reject_code in (RejectCode.INTERNAL_REF_LEAK, RejectCode.PRIVACY_FILTER_REJECTED):
        return None
    try:
        require_destination(destination)
    except (BrainError, PublicBundleError):
        return None
    return destination if is_text_privacy_clean(destination, filter_policy, forbidden_tokens=forbidden_tokens) else None


def are_observed_manifests_privacy_clean(
    observed_manifests: Sequence[PublicBundleManifest], filter_policy: FilterPolicy | None = None,
    additional_revoked_public_ids: Sequence[PublicSkillId] = (),
    revocation_entries: Sequence[PublicRevocationEntry] = (),
    *, forbidden_tokens: Sequence[str] = (),
) -> bool:
    """Validate observed manifests and external revocation IDs with full archive-level privacy parity."""
    if filter_policy is not None and not isinstance(filter_policy, FilterPolicy):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_policy")
    _chk_manifests(observed_manifests)
    _chk_seq(additional_revoked_public_ids, "additional_revoked_public_ids")
    _chk_seq(revocation_entries, "revocation_entries")
    for p in additional_revoked_public_ids:
        if not isinstance(p, PublicSkillId):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid PublicSkillId")
        p.__post_init__()
    for r in revocation_entries:
        if not isinstance(r, PublicRevocationEntry):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid PublicRevocationEntry")
        r.__post_init__()
    _chk_str_seq(forbidden_tokens, "forbidden_tokens")
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    try:
        for manifest in observed_manifests:
            if scan_for_internal_leaks(manifest.to_dict(), forbidden_tokens=forbidden_tokens):
                return False
            require_destination(manifest.target_destination)
            assert_manifest_privacy_clean(
                privacy, manifest, policy, path_policy,
                meta_err="bad manifest metadata", path_err="bad manifest path",
            )
        for pid in additional_revoked_public_ids:
            p_meta: JsonValue = {"public_name": pid.public_name, "bundle_digest": pid.bundle_digest}
            if scan_for_internal_leaks(p_meta, forbidden_tokens=forbidden_tokens):
                return False
            _apply_strict(privacy, p_meta, policy, "bad additional revocation")
            _check_public_path_privacy(privacy, pid.public_name, policy, path_policy, "bad additional revocation")
        for rev in revocation_entries:
            c_meta: JsonValue = {"public_name": rev.public_id.public_name, "reason_code": rev.reason_code.value,
                                 "bundle_digest": rev.public_id.bundle_digest}
            if scan_for_internal_leaks(c_meta, forbidden_tokens=forbidden_tokens) or scan_for_internal_leaks(
                rev.revoked_at, forbidden_tokens=forbidden_tokens
            ):
                return False
            assert_revocation_entry_privacy_clean(
                privacy, rev, policy, path_policy, "bad computed revocation", "bad computed revocation name",
            )
    except (BrainError, PublicBundleError):
        return False
    return True


def classify_publish_exception(
    err: Exception, *, phase: str, pending: tuple[PolicyBundleState, LockHwmState] | None,
    committed: tuple[PolicyBundleState, LockHwmState] | None,
) -> tuple[str, tuple[PolicyBundleState, LockHwmState] | None, str | None, str] | None:
    """Map publish lifecycle exceptions across pre-commit, committing, and post-commit transport phases."""
    rej = err.reject_code.value if isinstance(err, PublicBundleError) else None
    if phase == "pre_commit" or (pending is None and committed is None):
        if isinstance(err, (PublicBundleError, BrainError)):
            return ("rejected", None, rej, err.code.value)
        return None
    if phase == "committing" and committed is None and pending is not None:
        err_c = err.code.value if isinstance(err, (PublicBundleError, BrainError)) else "persistence_error"
        return ("intent_commit_uncertain", pending, rej, err_c)
    state = committed if committed is not None else pending
    assert state is not None
    if phase == "committed":
        err_c = err.code.value if isinstance(err, (PublicBundleError, BrainError)) else "pre_emit_state_error"
        return ("intent_committed_unemitted", state, rej, err_c)
    err_c = err.code.value if isinstance(err, (PublicBundleError, BrainError)) else "transport_error"
    return ("maybe_exported_after_crash", state, rej, err_c)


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
    _chk_manifests(observed_manifests)
    _chk_cands(known_candidates, "known_candidates")
    if fn is not None and not callable(fn):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_fn")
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
                except (PublicBundleError, UnicodeDecodeError):
                    break
                if type(f_bytes) is not bytes:
                    raise BrainError(ErrorCode.INVALID_INPUT, "filter_fn must return bytes")
                try:
                    f_bytes.decode("utf-8")
                except UnicodeDecodeError:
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
    _chk_manifests(observed_manifests)
    if not isinstance(known_candidates_by_sequence, Mapping) or (fn is not None and not callable(fn)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid known_candidates_by_sequence or filter_fn")
    eff = fn if fn is not None else make_privacy_public_filter()
    valid_by_seq: dict[int, Sequence[SkillCandidate]] = {}
    for seq, cands in known_candidates_by_sequence.items():
        if type(seq) is not int or seq < 1:
            raise BrainError(ErrorCode.INVALID_INPUT,
                             "sequence key in known_candidates_by_sequence must be positive int")
        _chk_cands(cands, "known_candidates_by_sequence value")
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
