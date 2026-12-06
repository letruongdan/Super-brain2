"""Fail-closed public bundle staging, leak scanning, approval verification, and publish lifecycle."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from superbrain.core._kernel_approval import (
    SIGNER_CHANNELS,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    AssuranceLevel,
    RecoveryScope,
    RiskLevel,
    assurance_for,
)
from superbrain.core._kernel_base import ResourceDigest, require_opaque_id, require_sha256_digest
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle.models import (
    LOCK_SCHEMA_VERSION,
    MAX_BUNDLE_SKILLS,
    POLICY_SCHEMA_VERSION,
    PUBLIC_SKILL_FORMAT,
    ExportedSkillRecord,
    O1DecisionStatus,
    O1LicensePolicy,
    PublicBundleArchive,
    PublicBundleFile,
    PublicBundleManifest,
    PublicManifestResourceEntry,
    PublicManifestSkillEntry,
    PublicSkillId,
    RejectCode,
    ResourceDistributionEntry,
    ResourceExportMapping,
    ResourceOrigin,
    RightsStatus,
    SkillCandidate,
    SkillLifecycleState,
    SkillRef,
    SkillResourceInput,
    SkillScope,
    normalize_bundle_rel_path,
    require_destination,
)
from superbrain.domain.improvement.public_bundle.revocation import (
    LockHwmState,
    MainStoreSkillSnapshot,
    PolicyBundleState,
    commit_export_intent,
    compute_required_revocations,
    is_skill_or_resource_blocked,
    record_export_completed,
    reject,
)

PublicFilterFn = Callable[[bytes, str], bytes]
_FORBIDDEN_JSON_KEYS: frozenset[str] = frozenset({
    "skill_id", "skillid", "revision_epoch", "revisionepoch", "internal_revision", "owner_id", "ownerid", "repo_id",
    "repoid", "checkout_id", "checkoutid", "task_id", "taskid", "episode_id", "episodeid", "evidence", "evidence_id",
    "evidence_ids", "evidence_refs", "handoff_id", "handoff_revision", "session_id", "session_ref", "machine_id",
    "principal_id", "store_id", "lineage", "lineage_refs", "source_snapshot_id", "delivery_id", "served_receipt_id",
    "sp5_inventory_ref", "password", "passwd", "secret", "api_key", "access_token", "private_key",
})
_PRIVATE_TAG_RE = re.compile(r"</?private>", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(
    r"(?:-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bgh[pousr]_[A-Za-z0-9_]{16,}|\bsk-[A-Za-z0-9_-]{16,}|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{35}"
    r"|\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"
    r"|(?i:\b(?:authorization|proxy-authorization)\s*[:=]\s*[^\r\n,;]+)"
    r"|(?i:\b(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|private[_-]?key)\s*[=:]\s*\S+)"
    r"|https?://[^\s:/?#]+:[^\s@/?#]+@)"
)
_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'<>]+|\\\\[A-Za-z0-9._-]+\\[^\s\"'<>]+"
    r"|(?<![A-Za-z0-9._-])/(?:Users|home|var|tmp|etc|opt)/[^\s\"'<>]+|file:///)"
)
_INTERNAL_REF_MARKER_RE = re.compile(
    r"\b(?:skill_id|revision_epoch|task_id|checkout_id|evidence_id|evidence_refs?|handoff_id"
    r"|session_id|session_ref|owner_id|repo_id|source_snapshot_id|delivery_id|lineage_refs?)\b\s*[:=]",
    re.IGNORECASE,
)
_INTERNAL_STORE_MARKER_RE = re.compile(
    r"(?:\bwriter\.lock\b|\bpolicy\.db\b|\bbrain\.db\b|(?:\.claude|\.codex|\.agents|\.gemini)[\\/]skills\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SkillPublishApproval:
    """Signed ``skill_publish`` approval pinning exact filtered bytes, digests, manifest, and destination."""
    approval_id: str
    signer_id: str
    channel: ApprovalChannel
    assurance: AssuranceLevel
    message: ApprovalMessage
    target_destination: str
    manifest_digest: str
    approved_filtered_bytes: Mapping[str, bytes]
    approved_source_refs: tuple[SkillRef, ...]

    def __post_init__(self) -> None:
        require_opaque_id(self.approval_id, label="approval_id")
        require_opaque_id(self.signer_id, label="signer_id")
        require_destination(self.target_destination)
        require_sha256_digest(self.manifest_digest)
        if not self.approved_source_refs:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def _require_utf8_bytes(raw_bytes: bytes) -> str:
    if type(raw_bytes) is not bytes:
        raise reject(RejectCode.PRIVACY_FILTER_REJECTED)
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise reject(RejectCode.PRIVACY_FILTER_REJECTED) from exc


def default_public_filter(raw_bytes: bytes, rel_path: str) -> bytes:
    """Validate UTF-8 resource bytes for public bundle staging (non-UTF-8 fails closed)."""
    _ = rel_path
    _require_utf8_bytes(raw_bytes)
    return raw_bytes


def compute_skill_source_digest(resources: Sequence[SkillResourceInput]) -> str:
    """Compute the deterministic internal closure digest over a candidate skill's source resources."""
    items = [
        {"path": r.rel_path, "digest": r.source_digest,
         "executable": r.executable, "command_reference": r.command_reference}
        for r in sorted(resources, key=lambda r: r.rel_path)
    ]
    return digest_bytes(canonical_json({"resources": items}))


def compute_public_skill_bundle_digest(
    public_name: str, filtered_resources: Sequence[tuple[str, bytes, str]]
) -> str:
    """Compute the content-bound digest for ``PublicSkillId`` strictly from public name and filtered bytes."""
    payload: dict[str, JsonValue] = {
        "format": PUBLIC_SKILL_FORMAT, "public_name": public_name,
        "resources": [
            {"path": p, "sha256": digest_bytes(b), "size_bytes": len(b), "license_spdx": lic}
            for p, b, lic in sorted(filtered_resources, key=lambda item: item[0])
        ],
    }
    return digest_bytes(canonical_json(payload))


def _token_present(token: str, text: str, lowered: str) -> bool:
    if len(token) >= 8 or any(ch in "-_:/\\" or ch.isdigit() for ch in token):
        return token.casefold() in lowered
    return re.search(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", text, re.IGNORECASE) is not None


def _scan_text_findings(text: str, *, context: str, forbidden_tokens: tuple[str, ...]) -> list[str]:
    findings: list[str] = []
    for regex, tag in (
        (_PRIVATE_TAG_RE, "private_marker"), (_SECRET_VALUE_RE, "secret_pattern"),
        (_ABS_PATH_RE, "absolute_path"), (_INTERNAL_REF_MARKER_RE, "internal_ref_marker"),
        (_INTERNAL_STORE_MARKER_RE, "internal_store_path"),
    ):
        if regex.search(text):
            findings.append(f"{context}:{tag}")
    if "[redacted]" in text.casefold():
        findings.append(f"{context}:private_marker")
    lowered = text.casefold()
    for token in forbidden_tokens:
        if token and _token_present(token, text, lowered):
            findings.append(f"{context}:forbidden_internal_token")
    return findings


def scan_for_internal_leaks(
    payload: object, *, forbidden_tokens: Iterable[str] = ()
) -> tuple[str, ...]:
    """Scan structured JSON, text, or bytes for internal refs, secrets, private blocks, or local paths."""
    tokens = tuple(tok for tok in forbidden_tokens if isinstance(tok, str) and tok.strip())
    findings: list[str] = []

    def visit(node: object, path: str) -> None:
        if isinstance(node, (bytes, str)):
            txt = node.decode("utf-8", errors="replace") if isinstance(node, bytes) else node
            findings.extend(_scan_text_findings(txt, context=path, forbidden_tokens=tokens))
        elif isinstance(node, (list, tuple)):
            for idx, item in enumerate(node):
                visit(item, f"{path}[{idx}]")
        elif isinstance(node, Mapping):
            for raw_key, child in node.items():
                key = str(raw_key)
                if key.strip().casefold() in _FORBIDDEN_JSON_KEYS:
                    findings.append(f"{path}.{key}:forbidden_key")
                findings.extend(_scan_text_findings(key, context=f"{path}.{key}", forbidden_tokens=tokens))
                visit(child, f"{path}.{key}")

    visit(payload, "root")
    return tuple(sorted(set(findings)))


def _collect_forbidden_tokens(candidate: SkillCandidate) -> tuple[str, ...]:
    tokens: list[str] = [candidate.skill_ref.skill_id, candidate.owner_id, *candidate.internal_forbidden_tokens]
    for ref in candidate.lineage:
        tokens.extend((ref.owner_id, ref.repo_id, ref.source.id))
    return tuple(dict.fromkeys(tok for tok in tokens if tok))


def _require_export_ready(policy: PolicyBundleState, lock: LockHwmState) -> str:
    if policy.schema_version != POLICY_SCHEMA_VERSION or lock.schema_version != LOCK_SCHEMA_VERSION:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported policy or lock schema version")
    if (
        policy.reconciliation_required or lock.reconciliation_required
        or policy.trust_generation < lock.trust_generation_hwm
        or policy.next_bundle_sequence <= lock.export_sequence_hwm
        or policy.security_epoch < lock.security_epoch_hwm
    ):
        raise reject(RejectCode.RECONCILIATION_REQUIRED, ErrorCode.POLICY_UNAVAILABLE)
    if policy.o1_policy.decision_status is O1DecisionStatus.UNRESOLVED or policy.o1_policy.bundle_license_spdx is None:
        raise reject(RejectCode.O1_LICENSE_UNRESOLVED, ErrorCode.POLICY_UNAVAILABLE)
    return policy.o1_policy.bundle_license_spdx


def _verify_candidate_lineage_egress(candidate: SkillCandidate, policy: PolicyBundleState) -> None:
    if candidate.unknown_source or not candidate.lineage:
        raise reject(RejectCode.LINEAGE_UNKNOWN)
    for ref in sorted(candidate.lineage, key=repr):
        repo = policy.repo_policies.get(ref.repo_id)
        if (
            ref.owner_id != policy.owner_id or repo is None or repo.owner_id != ref.owner_id
            or not repo.provider_egress or not repo.public_export_allowed
        ):
            raise reject(RejectCode.EGRESS_DISALLOWED)
        if ref.source.digest in policy.quarantined_digests:
            raise reject(RejectCode.RESOURCE_QUARANTINED)
        if ref.source.digest in policy.revoked_rights_digests:
            raise reject(RejectCode.RIGHTS_DISALLOWED)


def _verify_resource_rights(
    resource: SkillResourceInput, rights_matrix: Mapping[str, ResourceDistributionEntry], o1: O1LicensePolicy
) -> ResourceDistributionEntry:
    entry = rights_matrix.get(resource.source_digest)
    if entry is None:
        raise reject(RejectCode.RIGHTS_UNVERIFIED)
    if entry.origin is ResourceOrigin.UNKNOWN or not entry.provenance_verified:
        raise reject(RejectCode.PROVENANCE_UNKNOWN)
    if entry.rights_status in (RightsStatus.REVOKED, RightsStatus.DISALLOWED) or not entry.redistribution_permitted:
        raise reject(RejectCode.RIGHTS_DISALLOWED)
    if entry.rights_status is not RightsStatus.VERIFIED or entry.license_spdx is None:
        raise reject(RejectCode.RIGHTS_UNVERIFIED)
    if entry.license_spdx not in o1.compatible_resource_licenses:
        raise reject(RejectCode.LICENSE_INCOMPATIBLE)
    return entry


def _verify_candidate_eligibility(
    candidate: SkillCandidate, policy: PolicyBundleState, rights_matrix: Mapping[str, ResourceDistributionEntry],
    *, main_store: MainStoreSkillSnapshot | None = None,
) -> dict[str, ResourceDistributionEntry]:
    if candidate.owner_id != policy.owner_id or candidate.scope is not SkillScope.OWNER:
        raise reject(RejectCode.INVALID_SCOPE)
    if candidate.lifecycle_state is SkillLifecycleState.REVOKED:
        raise reject(RejectCode.SKILL_REVOKED)
    if candidate.lifecycle_state is SkillLifecycleState.QUARANTINED:
        raise reject(RejectCode.SKILL_QUARANTINED)
    if candidate.lifecycle_state is not SkillLifecycleState.ACTIVE:
        raise reject(RejectCode.INELIGIBLE_LIFECYCLE)
    if (blocked := is_skill_or_resource_blocked(policy, candidate)) is not None:
        raise reject(blocked)
    if compute_skill_source_digest(candidate.resources) != candidate.skill_ref.digest:
        raise reject(RejectCode.SOURCE_DIGEST_MISMATCH)
    if main_store is not None and (
        main_store.skills.get(candidate.skill_ref) != candidate
        or any(main_store.blob_bytes.get(r.source_digest) != r.raw_bytes for r in candidate.resources)
    ):
        raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    _verify_candidate_lineage_egress(candidate, policy)
    verified: dict[str, ResourceDistributionEntry] = {}
    for res in candidate.resources:
        if digest_bytes(res.raw_bytes) != res.source_digest:
            raise reject(RejectCode.SOURCE_DIGEST_MISMATCH)
        verified[res.rel_path] = _verify_resource_rights(res, rights_matrix, policy.o1_policy)
    return verified


def skill_publish_subject_id(
    *, target_destination: str, manifest_digest: str,
    source_skill_refs: Sequence[SkillRef], filtered_resource_digests: Sequence[ResourceDigest],
) -> str:
    """Compute canonical ``skill_publish`` subject ID binding destination, manifest, full refs, and filtered bytes."""
    require_destination(target_destination)
    refs = sorted(source_skill_refs, key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest))
    body = canonical_json({
        "kind": "skill_publish_v1", "target_destination": target_destination, "manifest_digest": manifest_digest,
        "source_skill_refs": [r.to_dict() for r in refs],
        "filtered_resources": [d.to_dict() for d in sorted(filtered_resource_digests, key=lambda d: d.name)],
    })
    return "sha256:" + hashlib.sha256(body).hexdigest()


@dataclass(frozen=True)
class StagedPublicBundle:
    """Result of staging and filtering eligible owner skills before ``skill_publish`` signing."""
    manifest: PublicBundleManifest
    archive: PublicBundleArchive
    manifest_digest: str
    archive_digest: str
    skill_records: tuple[ExportedSkillRecord, ...]
    filtered_bytes_by_path: Mapping[str, bytes]
    approval_resource_digests: tuple[ResourceDigest, ...]
    approval_subject_id: str


def _stage_one_candidate(
    candidate: SkillCandidate, *, policy: PolicyBundleState, rights_matrix: Mapping[str, ResourceDistributionEntry],
    bundle_license: str, filter_fn: PublicFilterFn, main_store: MainStoreSkillSnapshot | None,
) -> tuple[PublicManifestSkillEntry, ExportedSkillRecord, list[PublicBundleFile], dict[str, bytes], tuple[str, ...]]:
    entries = _verify_candidate_eligibility(candidate, policy, rights_matrix, main_store=main_store)
    cand_tokens = _collect_forbidden_tokens(candidate)
    if scan_for_internal_leaks((candidate.public_name, candidate.summary), forbidden_tokens=cand_tokens):
        raise reject(RejectCode.INTERNAL_REF_LEAK)
    filtered_items: list[tuple[str, bytes, str]] = []
    manifest_resources: list[PublicManifestResourceEntry] = []
    resource_mappings: list[ResourceExportMapping] = []
    filtered_by_path: dict[str, bytes] = {}
    for res in sorted(candidate.resources, key=lambda r: r.rel_path):
        entry = entries[res.rel_path]
        f_bytes = filter_fn(res.raw_bytes, res.rel_path)
        _require_utf8_bytes(f_bytes)
        f_digest = digest_bytes(f_bytes)
        if f_digest in policy.quarantined_digests:
            raise reject(RejectCode.RESOURCE_QUARANTINED)
        bundle_path = normalize_bundle_rel_path(f"skills/{candidate.public_name}/{res.rel_path}")
        if scan_for_internal_leaks((bundle_path, f_bytes), forbidden_tokens=cand_tokens):
            raise reject(RejectCode.INTERNAL_REF_LEAK)
        if entry.license_spdx is None:
            raise reject(RejectCode.RIGHTS_UNVERIFIED)
        fallback = "owner-authored" if entry.origin is ResourceOrigin.OWNER_AUTHORED else "third-party-verified"
        attr = entry.attribution_label or fallback
        filtered_items.append((res.rel_path, f_bytes, entry.license_spdx))
        filtered_by_path[bundle_path] = f_bytes
        manifest_resources.append(
            PublicManifestResourceEntry(bundle_path, f_digest, len(f_bytes), entry.license_spdx, attr)
        )
        resource_mappings.append(ResourceExportMapping(bundle_path, res.source_digest, f_digest))
    b_digest = compute_public_skill_bundle_digest(candidate.public_name, filtered_items)
    public_id = PublicSkillId(candidate.public_name, b_digest)
    licenses = {item[2] for item in filtered_items}
    skill_license = next(iter(licenses)) if len(licenses) == 1 else bundle_license
    return (
        PublicManifestSkillEntry(public_id, candidate.summary, skill_license, tuple(manifest_resources)),
        ExportedSkillRecord(candidate.skill_ref, public_id, tuple(resource_mappings)),
        [PublicBundleFile(p, b) for p, b in filtered_by_path.items()], filtered_by_path, cand_tokens,
    )


def stage_public_bundle(
    candidates: Sequence[SkillCandidate], *, policy: PolicyBundleState, lock: LockHwmState,
    rights_matrix: Mapping[str, ResourceDistributionEntry], target_destination: str, published_at: str,
    filter_fn: PublicFilterFn = default_public_filter, main_store: MainStoreSkillSnapshot | None = None,
) -> StagedPublicBundle:
    """Filter, verify, and assemble a deterministic public bundle candidate ready for ``skill_publish`` approval."""
    require_destination(target_destination)
    bundle_license = _require_export_ready(policy, lock)
    if (not candidates or len(candidates) > MAX_BUNDLE_SKILLS
            or len({c.public_name for c in candidates}) != len(candidates)
            or len({c.skill_ref for c in candidates}) != len(candidates)):
        raise reject(RejectCode.INVALID_SCOPE)
    rows = [_stage_one_candidate(
        c, policy=policy, rights_matrix=rights_matrix, bundle_license=bundle_license,
        filter_fn=filter_fn, main_store=main_store,
    ) for c in sorted(candidates, key=lambda c: c.public_name)]
    skill_records, filtered_by_path = tuple(r[1] for r in rows), {p: b for r in rows for p, b in r[3].items()}
    revs = compute_required_revocations(policy, fallback_timestamp=published_at)
    manifest = PublicBundleManifest(
        policy.next_bundle_sequence, published_at, target_destination, bundle_license, tuple(r[0] for r in rows), revs
    )
    archive = PublicBundleArchive(manifest=manifest, files=tuple(f for row in rows for f in row[2]))
    manifest_digest = manifest.manifest_digest()
    if scan_for_internal_leaks(archive.to_dict(), forbidden_tokens=(t for r in rows for t in r[4])):
        raise reject(RejectCode.INTERNAL_REF_LEAK)
    res_digests = tuple(sorted((
        ResourceDigest("manifest.json", manifest_digest),
        *(ResourceDigest(p, digest_bytes(b)) for p, b in filtered_by_path.items()),
    ), key=lambda d: d.name))
    sub_id = skill_publish_subject_id(
        target_destination=target_destination, manifest_digest=manifest_digest,
        source_skill_refs=[c.skill_ref for c in candidates], filtered_resource_digests=res_digests,
    )
    return StagedPublicBundle(manifest, archive, manifest_digest, archive.archive_digest(),
                              skill_records, filtered_by_path, res_digests, sub_id)


def _verify_approval_binding(
    staged: StagedPublicBundle, approval: SkillPublishApproval, policy: PolicyBundleState, now: datetime
) -> None:
    msg: ApprovalMessage = approval.message
    if (approval.channel not in SIGNER_CHANNELS):
        raise reject(RejectCode.APPROVAL_CHANNEL_DISALLOWED)
    if (approval.assurance is not assurance_for(approval.channel) or msg.action is not ApprovalAction.SKILL_PUBLISH
            or msg.risk_level is not RiskLevel.HIGH or msg.recovery_scope is not RecoveryScope.NONE
            or bool(msg.target_files) or msg.store_id != policy.store_id
            or msg.owner_id != policy.owner_id or msg.nonce in policy.used_nonces):
        raise reject(RejectCode.APPROVAL_INVALID)
    for bad, code in (
        (msg.trust_generation != policy.trust_generation, RejectCode.APPROVAL_TRUST_GENERATION_MISMATCH),
        (msg.risk_policy_version != policy.risk_policy_version, RejectCode.APPROVAL_POLICY_VERSION_MISMATCH),
        (now >= msg.expires_at, RejectCode.APPROVAL_EXPIRED),
        (approval.target_destination != staged.manifest.target_destination, RejectCode.APPROVAL_DESTINATION_MISMATCH),
        (approval.manifest_digest != staged.manifest_digest or msg.subject_id != staged.approval_subject_id,
         RejectCode.APPROVAL_SUBJECT_MISMATCH),
    ):
        if bad:
            raise reject(code)
    if (tuple(sorted(msg.resource_digests, key=lambda d: d.name)) != staged.approval_resource_digests
            or set(approval.approved_filtered_bytes) != set(staged.filtered_bytes_by_path)
            or any(approval.approved_filtered_bytes[p] != b for p, b in staged.filtered_bytes_by_path.items())):
        raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    if (tuple(sorted(approval.approved_source_refs, key=repr))
            != tuple(sorted((r.source_skill_ref for r in staged.skill_records), key=repr))):
        raise reject(RejectCode.APPROVAL_SUBJECT_MISMATCH)


def verify_pre_publish(
    staged: StagedPublicBundle, *, approval: SkillPublishApproval, current_candidates: Sequence[SkillCandidate],
    policy: PolicyBundleState, lock: LockHwmState, rights_matrix: Mapping[str, ResourceDistributionEntry],
    now: datetime, filter_fn: PublicFilterFn = default_public_filter, main_store: MainStoreSkillSnapshot | None = None,
) -> None:
    """Fail-closed pre-publish gate verifying approval, byte immutability, policy, and fresh revocations."""
    _require_export_ready(policy, lock)
    _verify_approval_binding(staged, approval, policy, now)
    if staged.manifest.bundle_sequence != policy.next_bundle_sequence:
        raise reject(RejectCode.APPROVAL_INVALID)
    candidate_by_ref = {c.skill_ref: c for c in current_candidates}
    if len(candidate_by_ref) != len(staged.skill_records):
        raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
    all_tokens: list[str] = []
    for record in staged.skill_records:
        current = candidate_by_ref.get(record.source_skill_ref)
        if current is None or current.public_name != record.public_id.public_name:
            raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
        pfx = f"skills/{current.public_name}/"
        cur_by_path = {normalize_bundle_rel_path(f"{pfx}{r.rel_path}"): r for r in current.resources}
        if len(cur_by_path) != len(record.resource_mappings):
            raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
        for m in record.resource_mappings:
            cur_res = cur_by_path.get(m.bundle_path)
            if (cur_res is None or cur_res.source_digest != m.source_resource_digest
                    or digest_bytes(cur_res.raw_bytes) != m.source_resource_digest):
                raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
            cur_f = filter_fn(cur_res.raw_bytes, cur_res.rel_path)
            _require_utf8_bytes(cur_f)
            if cur_f != approval.approved_filtered_bytes[m.bundle_path] or digest_bytes(cur_f) != m.filtered_digest:
                raise reject(RejectCode.RESOURCE_CHANGED_AFTER_APPROVAL)
        _verify_candidate_eligibility(current, policy, rights_matrix, main_store=main_store)
        all_tokens.extend(_collect_forbidden_tokens(current))
    expected_revs = compute_required_revocations(policy, fallback_timestamp=staged.manifest.published_at)
    if expected_revs != staged.manifest.revocations:
        raise reject(RejectCode.REVOCATION_LIST_STALE)
    if scan_for_internal_leaks(staged.archive.to_dict(), forbidden_tokens=all_tokens):
        raise reject(RejectCode.INTERNAL_REF_LEAK)


@dataclass(frozen=True)
class PublishLifecycleOutcome:
    """Result of executing pre-publish verification, intent write-ahead, emission, and completion."""
    export_id: str
    policy: PolicyBundleState
    lock: LockHwmState
    archive: PublicBundleArchive
    completed: bool


def publish_approved_bundle(
    staged: StagedPublicBundle, *, export_id: str, approval: SkillPublishApproval,
    current_candidates: Sequence[SkillCandidate], policy: PolicyBundleState, lock: LockHwmState,
    rights_matrix: Mapping[str, ResourceDistributionEntry], now: datetime, completed_at: str,
    filter_fn: PublicFilterFn = default_public_filter, main_store: MainStoreSkillSnapshot | None = None,
    emit_fn: Callable[[PublicBundleArchive], None] | None = None, crash_after_emit_before_complete: bool = False,
) -> PublishLifecycleOutcome:
    """Execute the full crash-safe publish sequence: verify -> durable intent -> emit -> complete."""
    require_opaque_id(export_id, label="export_id")
    verify_pre_publish(staged, approval=approval, current_candidates=current_candidates, policy=policy, lock=lock,
                       rights_matrix=rights_matrix, now=now, filter_fn=filter_fn, main_store=main_store)
    p_intent, lock_after = commit_export_intent(policy, lock, export_id=export_id, manifest=staged.manifest,
                                                skills=staged.skill_records, nonce=approval.message.nonce)
    if emit_fn is not None:
        emit_fn(staged.archive)
    p_done = p_intent if crash_after_emit_before_complete else record_export_completed(
        p_intent, export_id=export_id, completed_at=completed_at
    )
    return PublishLifecycleOutcome(export_id, p_done, lock_after, staged.archive, not crash_after_emit_before_complete)
