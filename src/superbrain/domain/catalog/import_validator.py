"""Pure domain validator and license classifier for SP5 Stream B catalog imports (§8.6, §8.7, §11.3, §14.1).

Treats all skill scripts and executables strictly as inert bytes/digests: NEVER executes, imports, or spawns.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from superbrain.core._kernel_approval import (
    ApprovalAction,
    RiskLevel,
    RiskResource,
    classify_proposal_risk,
    effective_risk,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.catalog_import import (
    ATTRIBUTION_OR_NOTICE_LICENSES,
    CATALOG_SCHEMA_VERSION,
    EXECUTABLE_MAGIC_PREFIXES,
    MAX_IMPORT_RESOURCES,
    MAX_IMPORT_TOTAL_BYTES,
    MAX_SINGLE_RESOURCE_BYTES,
    PERMISSIVE_SPDX_LICENSES,
    RESTRICTED_SPDX_LABELS,
    SCRIPT_EXTENSIONS,
    CatalogPolicySnapshot,
    ImportApproval,
    ImportCandidate,
    ImportResourcePayload,
    ImportStatus,
    ImportValidationResult,
    LicenseInfo,
    LicenseStatus,
    RightClassification,
    ScopeKind,
    compute_skill_bundle_digest,
    is_unknown_marker,
    normalize_bundle_rel_path,
    parse_iso_utc,
)

_NOTICE_FILENAMES: frozenset[str] = frozenset(
    {
        "license",
        "license.txt",
        "license.md",
        "licence",
        "licence.txt",
        "licence.md",
        "copying",
        "copying.txt",
        "copying.md",
        "notice",
        "notice.txt",
        "notice.md",
    }
)
_TEXT_DOC_EXTS: frozenset[str] = frozenset({".md", ".txt", ".yaml", ".yml", ".json"})
_COMMAND_STARTERS: frozenset[str] = frozenset(
    {
        "py",
        "bash",
        "sh",
        "zsh",
        "fish",
        "dash",
        "ksh",
        "pwsh",
        "powershell",
        "cmd",
        "node",
        "deno",
        "bun",
        "ruby",
        "perl",
        "php",
        "source",
        "env",
        "chmod",
        "xargs",
        "command",
        "exec",
    }
)
_PYTHON_STARTER_RE = re.compile(r"^python[0-9.]*$")
_DOT_SLASH_RE = re.compile(r"(?:^|[\s\"'(])((?:\./|\.\\)[A-Za-z0-9_.@/\\-]+)")
_TOKEN_RE = re.compile(r'"([^"]+)"|\'([^\']+)\'|(\S+)')
_SEGMENT_SPLIT_RE = re.compile(r"[\r\n;`]+|&&|\|\||\|+|\$\(")
_WIN_CMD_FLAGS: frozenset[str] = frozenset({"/c", "/k", "/s", "/q"})
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")


@dataclass(frozen=True)
class InertResourceInspection:
    """Inert byte-level inspection summary for a single resource (never executes)."""

    rel_path: str
    actual_sha256: str
    byte_size: int
    is_script: bool
    is_executable: bool
    command_reference: bool


_RESTRICTED_TOKEN_RE = re.compile(
    r"(?<![a-z0-9])(?:a?gpl|lgpl|cc-by-nc)(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:sa|nd|only|or-later))?(?![a-z0-9])"
)


def is_restricted_license_label(spdx_or_label: str) -> bool:
    """Return True when a license label or expression contains restricted/copyleft terms."""
    folded = spdx_or_label.casefold()
    if spdx_or_label in RESTRICTED_SPDX_LABELS:
        return True
    markers = ("proprietary", "all rights reserved", "all-rights-reserved", "-nc-", "noncommercial")
    return any(tok in folded for tok in markers) or bool(_RESTRICTED_TOKEN_RE.search(folded))


_is_restricted_label = is_restricted_license_label


def _classify_single_license(
    lic: LicenseInfo, *, allow_internal_restricted: bool
) -> tuple[RightClassification, RightClassification, tuple[str, ...]]:
    spdx = lic.spdx_or_label.strip()
    folded = spdx.casefold()
    fail = RightClassification.UNKNOWN_FAIL_CLOSED
    if lic.status is LicenseStatus.UNKNOWN or folded in {"", "unknown", "unspecified", "none"}:
        return fail, fail, ("skill_license_unknown_or_missing",)
    if lic.status is LicenseStatus.CONFLICTING or len(lic.conflicts) > 0:
        return fail, fail, ("skill_license_conflict",)
    if lic.status is LicenseStatus.CROSS_REFERENCED_UNVERIFIED:
        return fail, fail, ("license_upstream_reference_unverified",)
    if lic.status is LicenseStatus.RESTRICTED or _is_restricted_label(spdx):
        internal = RightClassification.ALLOWED if allow_internal_restricted else RightClassification.RESTRICTED
        return internal, RightClassification.RESTRICTED, ("restricted_or_proprietary_license",)
    if lic.status is LicenseStatus.INHERITED_PACK:
        if spdx in PERMISSIVE_SPDX_LICENSES:
            return (
                RightClassification.ALLOWED,
                RightClassification.UNKNOWN_FAIL_CLOSED,
                ("missing_per_skill_license_declaration",),
            )
        return (
            RightClassification.UNKNOWN_FAIL_CLOSED,
            RightClassification.UNKNOWN_FAIL_CLOSED,
            ("missing_per_skill_license_declaration", "unrecognized_license_spdx"),
        )
    if spdx in PERMISSIVE_SPDX_LICENSES and lic.status is LicenseStatus.VERIFIED:
        redist = (
            RightClassification.CONDITIONAL
            if spdx in ATTRIBUTION_OR_NOTICE_LICENSES
            else RightClassification.ALLOWED
        )
        return RightClassification.ALLOWED, redist, ()
    return fail, fail, ("unrecognized_license_spdx",)


_RIGHT_RANK: dict[RightClassification, int] = {
    RightClassification.DENIED: 0,
    RightClassification.UNKNOWN_FAIL_CLOSED: 1,
    RightClassification.RESTRICTED: 2,
    RightClassification.CONDITIONAL: 3,
    RightClassification.ALLOWED: 4,
}


def _narrow_right(current: RightClassification, incoming: RightClassification) -> RightClassification:
    return current if _RIGHT_RANK[current] <= _RIGHT_RANK[incoming] else incoming


def classify_license_rights(
    skill_license: LicenseInfo,
    resource_licenses: Sequence[LicenseInfo],
    *,
    allow_internal_restricted: bool = False,
) -> tuple[RightClassification, RightClassification, tuple[str, ...]]:
    """Fail-closed rights classifier across a skill and every bundled resource."""
    internal, redist, primary_gaps = _classify_single_license(
        skill_license, allow_internal_restricted=allow_internal_restricted
    )
    gaps: list[str] = list(primary_gaps)
    for res_lic in resource_licenses:
        res_internal, res_redist, res_gaps = _classify_single_license(
            res_lic, allow_internal_restricted=allow_internal_restricted
        )
        internal = _narrow_right(internal, res_internal)
        redist = _narrow_right(redist, res_redist)
        for gap in res_gaps:
            mapped = {
                "skill_license_unknown_or_missing": "bundled_resource_license_unknown",
                "skill_license_conflict": "bundled_resource_license_conflict",
                "license_upstream_reference_unverified": "bundled_resource_license_unverified",
                "missing_per_skill_license_declaration": "bundled_resource_license_inherited_unverified",
                "restricted_or_proprietary_license": "bundled_resource_license_restricted",
                "unrecognized_license_spdx": "bundled_resource_license_unknown",
            }.get(gap, gap)
            if mapped not in gaps:
                gaps.append(mapped)
    return internal, redist, tuple(gaps)


def inspect_resource_inertly(
    rel_path: str,
    raw_bytes: bytes,
    *,
    declared_executable: bool = False,
    command_reference: bool = False,
) -> InertResourceInspection:
    """Inspect resource path and raw bytes without executing anything."""
    norm = normalize_bundle_rel_path(rel_path)
    ext = Path(norm).suffix.lower()
    stripped = raw_bytes.lstrip(b"\xef\xbb\xbf")
    has_shebang = stripped.startswith(b"#!")
    has_binary_magic = any(raw_bytes.startswith(prefix) for prefix in EXECUTABLE_MAGIC_PREFIXES if prefix != b"#!")
    is_script = (ext in SCRIPT_EXTENSIONS) or has_shebang
    is_executable = declared_executable or has_shebang or has_binary_magic
    return InertResourceInspection(
        rel_path=norm,
        actual_sha256=digest_bytes(raw_bytes),
        byte_size=len(raw_bytes),
        is_script=is_script,
        is_executable=is_executable,
        command_reference=command_reference,
    )


def _strip_dot_slash(raw_token: str) -> str:
    norm = raw_token.strip(" \t`'\"();,").replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _is_command_starter(token: str, *, allow_dot: bool) -> bool:
    cleaned = token.strip(" \t`'\"").replace("\\", "/")
    if cleaned == ".":
        return allow_dot
    base = cleaned.rsplit("/", 1)[-1].casefold()
    if base.endswith(".exe"):
        base = base[:-4]
    return base in _COMMAND_STARTERS or _PYTHON_STARTER_RE.fullmatch(base) is not None


def detect_indirect_command_references(resources: Sequence[ImportResourcePayload]) -> set[str]:
    """Detect bundled paths referenced as commands inside markdown/text resources (inert tokenizer scan)."""
    by_folded: dict[str, str] = {r.rel_path.casefold(): r.rel_path for r in resources}
    referenced: set[str] = {r.rel_path for r in resources if r.command_reference}
    for res in resources:
        if Path(res.rel_path).suffix.lower() not in _TEXT_DOC_EXTS or len(res.raw_bytes) > MAX_SINGLE_RESOURCE_BYTES:
            continue
        self_folded = res.rel_path.casefold()
        text = res.raw_bytes.decode("utf-8", errors="ignore")
        for seg in _SEGMENT_SPLIT_RE.split(text):
            for dm in _DOT_SLASH_RE.finditer(seg):
                cand = _strip_dot_slash(dm.group(1)).casefold()
                if cand in by_folded and cand != self_folded:
                    referenced.add(by_folded[cand])
            tokens = [next(g for g in m.groups() if g is not None) for m in _TOKEN_RE.finditer(seg)]
            for idx, tok in enumerate(tokens):
                if not _is_command_starter(tok, allow_dot=(idx == 0)):
                    continue
                pos = idx + 1
                while pos < len(tokens):
                    arg = tokens[pos]
                    cand = _strip_dot_slash(arg).casefold()
                    if cand in by_folded and cand != self_folded:
                        referenced.add(by_folded[cand])
                        break
                    if _ENV_ASSIGN_RE.fullmatch(arg) or _is_command_starter(arg, allow_dot=False):
                        pos += 1
                        continue
                    stripped_arg = arg.strip("\"'`")
                    if stripped_arg.casefold() in _WIN_CMD_FLAGS or stripped_arg.startswith("+"):
                        pos += 1
                        continue
                    if stripped_arg.startswith("-"):
                        pos += 1
                        if pos < len(tokens):
                            nxt = tokens[pos]
                            nxt_cand = _strip_dot_slash(nxt).casefold()
                            if (
                                nxt_cand not in by_folded
                                and not nxt.strip("\"'`").startswith("-")
                                and not _is_command_starter(nxt, allow_dot=False)
                            ):
                                pos += 1
                        continue
                    break
    return referenced


def _verify_approval(
    approval: ImportApproval,
    *,
    candidate: ImportCandidate,
    closure: tuple[ResourceDigest, ...],
    risk_level: RiskLevel,
    required_action: ApprovalAction | None,
    policy: CatalogPolicySnapshot,
    check_now: datetime,
) -> list[str]:
    reasons: list[str] = []
    if approval.trust_generation != policy.trust_generation:
        reasons.append("approval_stale_trust_generation")
    if check_now >= parse_iso_utc(approval.expires_at):
        reasons.append("approval_expired")
    if approval.skill_ref != candidate.skill_ref:
        reasons.append("approval_skill_ref_mismatch")
    if approval.revision != candidate.skill_ref.revision:
        reasons.append("approval_revision_mismatch")
    if approval.target_scope != candidate.target_scope:
        reasons.append("approval_scope_mismatch")
    if approval.all_resource_digests != tuple(sorted(closure, key=lambda d: d.name)):
        reasons.append("approval_resource_closure_mismatch")
    if risk_level is RiskLevel.HIGH and approval.risk_level is not RiskLevel.HIGH:
        reasons.append("approval_risk_level_insufficient")
    elif approval.risk_level != risk_level:
        reasons.append("approval_risk_level_mismatch")
    if required_action is not None:
        if approval.action != required_action:
            reasons.append("approval_action_mismatch")
    elif approval.action not in (ApprovalAction.APPROVE, ApprovalAction.SKILL_PROMOTE, ApprovalAction.SKILL_ACTIVATE):
        reasons.append("approval_action_mismatch")
    return reasons


def _dedupe(items: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def _check_closure_and_bytes(
    candidate: ImportCandidate,
    *,
    reasons: list[str],
    gaps: list[str],
) -> tuple[tuple[InertResourceInspection, ...], tuple[ResourceDigest, ...]]:
    if not candidate.resources:
        reasons.append("empty_resource_bundle")
        gaps.append("incomplete_resource_closure")
        return (), ()
    if len(candidate.resources) > MAX_IMPORT_RESOURCES:
        reasons.append("resource_count_exceeds_limit")
    total_bytes = sum(len(r.raw_bytes) for r in candidate.resources)
    if total_bytes > MAX_IMPORT_TOTAL_BYTES:
        reasons.append("bundle_bytes_exceed_limit")
    if any(len(r.raw_bytes) > MAX_SINGLE_RESOURCE_BYTES for r in candidate.resources):
        reasons.append("resource_bytes_exceed_limit")

    cmd_refs = detect_indirect_command_references(candidate.resources)
    inspections: list[InertResourceInspection] = []
    closure: list[ResourceDigest] = []
    seen_folded: set[str] = set()
    for res in candidate.resources:
        folded = res.rel_path.casefold()
        if folded in seen_folded:
            reasons.append("duplicate_resource_path")
            continue
        seen_folded.add(folded)
        insp = inspect_resource_inertly(
            res.rel_path,
            res.raw_bytes,
            declared_executable=res.declared_executable,
            command_reference=res.command_reference or (res.rel_path in cmd_refs),
        )
        if res.claimed_sha256 is not None and res.claimed_sha256 != insp.actual_sha256:
            reasons.append("resource_digest_mismatch")
        inspections.append(insp)
        closure.append(ResourceDigest(name=insp.rel_path, digest=insp.actual_sha256))

    if "SKILL.md" not in {c.name for c in closure}:
        reasons.append("missing_skill_md")
        gaps.append("incomplete_resource_closure")
    if candidate.expected_resource_names:
        expected_norm = {normalize_bundle_rel_path(n) for n in candidate.expected_resource_names}
        if expected_norm != {c.name for c in closure}:
            reasons.append("incomplete_resource_closure")
            gaps.append("incomplete_resource_closure")
    sorted_closure = tuple(sorted(closure, key=lambda d: d.name))
    if sorted_closure and compute_skill_bundle_digest(sorted_closure) != candidate.skill_ref.digest:
        reasons.append("bundle_digest_mismatch")
    return tuple(inspections), sorted_closure


def validate_import_candidate(
    candidate: ImportCandidate,
    *,
    policy: CatalogPolicySnapshot,
    approval: ImportApproval | None = None,
    now: datetime | None = None,
) -> ImportValidationResult:
    """Validate a catalog import candidate fail-closed across license, closure, provenance, risk, and approval."""
    if not isinstance(candidate, ImportCandidate) or not isinstance(policy, CatalogPolicySnapshot):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    check_now = datetime.now(UTC) if now is None else now
    if check_now.tzinfo is None or check_now.utcoffset() is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "now must be timezone-aware")

    reasons: list[str] = []
    gaps: list[str] = []
    inspections, sorted_closure = _check_closure_and_bytes(candidate, reasons=reasons, gaps=gaps)

    if any(
        d in policy.quarantined_digests
        for d in (candidate.skill_ref.digest, *(c.digest for c in sorted_closure))
    ):
        reasons.append("quarantined_resource")
    if any(
        d in policy.revoked_digests
        for d in (candidate.skill_ref.digest, *(c.digest for c in sorted_closure))
    ):
        reasons.append("revoked_resource")

    provenance_verified = bool(
        candidate.provenance is not None
        and candidate.provenance.upstream_verified
        and not is_unknown_marker(candidate.provenance.origin_ref)
        and not is_unknown_marker(candidate.provenance.portable_source_id)
    )
    if not provenance_verified:
        reasons.append("incomplete_or_unverified_provenance")
        gaps.append("missing_verified_provenance")

    internal_right, redist_right, lic_gaps = classify_license_rights(
        candidate.skill_license,
        [r.license_info for r in candidate.resources],
        allow_internal_restricted=policy.allow_internal_restricted,
    )
    gaps.extend(lic_gaps)
    if internal_right in (
        RightClassification.UNKNOWN_FAIL_CLOSED,
        RightClassification.RESTRICTED,
        RightClassification.DENIED,
    ):
        reasons.extend(lic_gaps or ("license_fail_closed",))

    if candidate.target_scope.scope is ScopeKind.PUBLIC:
        all_licenses = (candidate.skill_license, *(r.license_info for r in candidate.resources))
        if any(lic.status is not LicenseStatus.VERIFIED for lic in all_licenses):
            reasons.append("public_export_requires_verified_per_skill_license")
            gaps.append("public_export_requires_verified_per_skill_license")
        if redist_right not in (RightClassification.ALLOWED, RightClassification.CONDITIONAL):
            reasons.append("redistribution_not_permitted")
        elif redist_right is RightClassification.CONDITIONAL:
            notice_present = any(
                Path(r.rel_path).name.casefold() in _NOTICE_FILENAMES and len(r.raw_bytes.strip()) > 0
                for r in candidate.resources
            )
            if not notice_present:
                reasons.append("missing_notice_or_license_file_for_public_export")
                gaps.append("missing_notice_or_license_file")

    has_exec_or_script = any(i.is_script or i.is_executable or i.command_reference for i in inspections)
    has_scripts_or_executables = has_exec_or_script or candidate.has_indirect_command_refs
    risk_resources = [
        RiskResource(
            component="c6",
            executable=any(i.is_script or i.is_executable for i in inspections),
            command_reference=any(i.command_reference for i in inspections) or candidate.has_indirect_command_refs,
        )
    ]
    base_risk = classify_proposal_risk(risk_resources, client_hint=candidate.client_risk_hint)

    if candidate.target_scope.scope is ScopeKind.PUBLIC:
        required_action: ApprovalAction | None = ApprovalAction.SKILL_PUBLISH
    elif has_scripts_or_executables:
        required_action = ApprovalAction.SKILL_ACTIVATE
    elif candidate.target_scope.scope is ScopeKind.OWNER:
        required_action = ApprovalAction.SKILL_PROMOTE
    else:
        required_action = None

    risk_level = effective_risk(required_action, base_risk) if required_action is not None else base_risk

    if approval is not None and sorted_closure:
        reasons.extend(
            _verify_approval(
                approval,
                candidate=candidate,
                closure=sorted_closure,
                risk_level=risk_level,
                required_action=required_action,
                policy=policy,
                check_now=check_now,
            )
        )

    if reasons:
        status = ImportStatus.REJECTED
    elif approval is None:
        if required_action is not None:
            status = ImportStatus.PENDING_APPROVAL
            reasons.append(
                "script_or_executable_requires_approval"
                if has_scripts_or_executables
                else "scope_requires_approval"
            )
        else:
            status = ImportStatus.ACCEPTED
    else:
        status = ImportStatus.ACCEPTED

    return ImportValidationResult(
        schema_version=CATALOG_SCHEMA_VERSION,
        status=status,
        skill_ref=candidate.skill_ref,
        target_scope=candidate.target_scope,
        risk_level=risk_level,
        has_scripts_or_executables=has_scripts_or_executables,
        treated_as_inert_data=True,
        executed=False,
        internal_import_right=internal_right,
        redistribution_right=redist_right,
        reason_codes=_dedupe(reasons),
        missing_evidence_gaps=_dedupe(gaps),
        resource_closure=sorted_closure,
        required_approval_action=required_action,
        provenance_verified=provenance_verified,
    )


__all__ = [
    "InertResourceInspection",
    "classify_license_rights",
    "detect_indirect_command_references",
    "inspect_resource_inertly",
    "validate_import_candidate",
]
