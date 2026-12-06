"""Shared inert byte-level license expression parsing, header extraction, and bundle reconciliation."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from superbrain.domain.catalog._markdown_fence import scan_markdown_fences, split_yaml_frontmatter
from superbrain.domain.catalog._markdown_fence import (
    strip_markdown_fenced_blocks as strip_markdown_fenced_blocks,
)
from superbrain.ports.catalog_import import (
    PERMISSIVE_SPDX_LICENSES,
    RESTRICTED_SPDX_LABELS,
    SCRIPT_EXTENSIONS,
    ImportResourcePayload,
    LicenseInfo,
    LicenseStatus,
    RightClassification,
    normalize_bundle_rel_path,
)

LICENSE_FILENAMES: frozenset[str] = frozenset({
    "license", "license.txt", "license.md", "licence", "licence.txt", "licence.md",
    "copying", "copying.txt", "copying.md",
})
MANIFEST_FILENAMES: frozenset[str] = frozenset({"skill.json", "package.json", ".claude-plugin/plugin.json"})
NOTICE_FILENAMES: frozenset[str] = frozenset({
    *LICENSE_FILENAMES, "notice", "notice.txt", "notice.md", "third_party_notices", "third_party_notices.txt",
})
UNRECOGNIZED_LABEL = "__UNRECOGNIZED__"
_ADMITTED_PERMISSIVE_STATUSES = (LicenseStatus.VERIFIED, LicenseStatus.INHERITED_PACK)
_NON_LEGAL_SUFFIXES: frozenset[str] = SCRIPT_EXTENSIONS | frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".pdf", ".zip", ".tar", ".gz"}
)
_LICENSE_NAME_RE = re.compile(r"^(?:licen[cs]e|copying)(?:[._-].*|v?\d.*)?$")
_NOTICE_NAME_RE = re.compile(
    r"^(?:notice|notices|attribution|attributions|third[_-]?party(?:[._-].*)?)(?:[._-].*|v?\d.*)?$"
)

SPDX_ALIAS_MAP: dict[str, str] = {
    "mit": "MIT", "mit license": "MIT", "apache-2.0": "Apache-2.0", "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "bsd-2-clause": "BSD-2-Clause", "bsd-3-clause": "BSD-3-Clause",
    "isc": "ISC", "0bsd": "0BSD", "unlicense": "Unlicense", "cc0-1.0": "CC0-1.0", "cc-by-4.0": "CC-BY-4.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0", "cc-by-nc-sa-4.0": "CC-BY-NC-SA-4.0", "ofl-1.1": "OFL-1.1",
}
_PURE_SEE_LICENSE_RE = re.compile(
    r"^(?:"
    r"(?:complete\s+terms\s+in|see(?:\s+the)?|refer\s+to(?:\s+the)?)\s+"
    r"(?:(?:the\s+)?(?:included\s+)?)?(?:licen[cs]e|copying)(?:[._-][a-z0-9._-]+|v?\d[a-z0-9._-]*)?"
    r"|(?:licen[cs]e|copying)(?:[._-][a-z0-9._-]+|v?\d[a-z0-9._-]*)?\s+has\s+complete\s+terms"
    r")\.?$"
)
_SPDX_HEADER_RE = re.compile(r"SPDX-License-Identifier:\s*([^\r\n]+)")
_RESTRICTED_TOKEN_RE = re.compile(
    r"(?<![a-z0-9])(?:a?gpl|lgpl|cc-by-nc)(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:sa|nd|only|or-later))?(?![a-z0-9])"
)
_AGPL_RE = re.compile(r"(?<![a-z0-9])agpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_LGPL_RE = re.compile(r"(?<![a-z0-9])lgpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GPL_RE = re.compile(r"(?<![a-z0-9])gpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GNU_GPL_RE = re.compile(r"(?<![a-z0-9])gnu\s+general\s+public\s+license(?![a-z0-9])")
_PROPRIETARY_WORD_RE = re.compile(r"(?<![a-z0-9])proprietary(?![a-z0-9])")
_HOST_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z]:[/\\]|\\\\[^\\\s]+\\[^\\\s]+|\bfile://"
    r"|(?:^|[\s\"'=])/(?:users|home|root|var|tmp|etc|opt|mnt|volumes)(?:/|$)",
    re.IGNORECASE,
)


def contains_host_path(value: str) -> bool:
    """Return True when ``value`` contains a local OS path, UNC share, or ``file://`` URI."""
    return bool(_HOST_PATH_RE.search(value))


def _has_standalone_mit_line(folded: str) -> bool:
    return any(
        " ".join(line.split()) in ("mit license", "the mit license", "mit license (mit)", "the mit license (mit)")
        for line in folded.splitlines()
    )


def is_restricted_license_label(spdx_or_label: str) -> bool:
    """Return True when a license label or expression contains restricted or copyleft terms."""
    folded = spdx_or_label.casefold()
    if spdx_or_label in RESTRICTED_SPDX_LABELS:
        return True
    markers = ("proprietary", "all rights reserved", "all-rights-reserved", "-nc-", "noncommercial")
    return any(tok in folded for tok in markers) or bool(_RESTRICTED_TOKEN_RE.search(folded))


def parse_frontmatter(text: str) -> dict[str, str]:
    """Extract top-level YAML-like scalar frontmatter fields without executing YAML tags."""
    fm_body, _ = split_yaml_frontmatter(text)
    if fm_body is None:
        return {}
    out: dict[str, str] = {}
    for line in fm_body.splitlines():
        if ":" not in line or line.startswith((" ", "\t", "-")):
            continue
        key, val = line.split(":", 1)
        cleaned = val.split(" #", 1)[0].strip().strip("\"'")
        if cleaned:
            out[key.strip()] = cleaned
    return out


def is_pure_see_license_pointer(raw: str) -> bool:
    """Return True only when ``raw`` is a standalone pointer to a local LICENSE/COPYING file."""
    return bool(_PURE_SEE_LICENSE_RE.match(raw.strip().casefold()))


def bound_license_label(label: str, *, suffix: str = "") -> str:
    """Cap compound license strings at 256 chars so ``LicenseInfo`` invariant never overflows."""
    max_base = 256 - len(suffix)
    if len(label) <= max_base:
        return f"{label}{suffix}"
    return f"{label}{suffix}"[:256] if max_base <= 3 else f"{label[: max_base - 3]}...{suffix}"


def make_bounded_license_info(
    spdx_or_label: str, status: LicenseStatus, *, evidence_sources: Sequence[str] = (),
    obligations: Sequence[str] = (), conflicts: Sequence[str] = (), label_suffix: str = "",
) -> LicenseInfo:
    """Construct ``LicenseInfo`` with every string element capped safely at <= 256 chars."""
    return LicenseInfo(
        spdx_or_label=bound_license_label(spdx_or_label, suffix=label_suffix), status=status,
        evidence_sources=tuple(bound_license_label(src) for src in evidence_sources),
        obligations=tuple(bound_license_label(ob) for ob in obligations),
        conflicts=tuple(bound_license_label(c) for c in conflicts),
    )


def _iter_frontmatter_license_tokens(text: str) -> tuple[tuple[bool, str], ...]:
    """Yield ``(was_empty_placeholder, raw_token)`` pairs from YAML frontmatter ``license`` keys."""
    fm_body, _ = split_yaml_frontmatter(text)
    if fm_body is None:
        return ()
    tokens: list[tuple[bool, str]] = []
    in_lic_block = False
    block_had_items = False
    for line in fm_body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line.startswith((" ", "\t", "-")):
            if in_lic_block and not block_had_items:
                tokens.append((True, ""))
            in_lic_block = False
            block_had_items = False
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            if key.strip() != "license":
                continue
            raw_v = val.split(" #", 1)[0].strip()
            if raw_v.startswith("[") and raw_v.endswith("]"):
                for part in raw_v[1:-1].split(","):
                    cleaned = part.strip().strip("\"'").strip()
                    tokens.append((not cleaned, cleaned))
            elif raw_v in ('""', "''"):
                tokens.append((True, ""))
            elif raw_v in ("|", ">", "|-", ">-", ""):
                in_lic_block = True
                block_had_items = False
            else:
                cleaned = raw_v.strip("\"'").strip()
                tokens.append((not cleaned, cleaned))
        elif in_lic_block:
            block_had_items = True
            item = stripped[1:].strip() if stripped.startswith("-") else stripped
            no_comment = item.split(" #", 1)[0].strip()
            cleaned = no_comment.strip("\"'").strip()
            if no_comment in ('""', "''") or (stripped.startswith("-") and not cleaned):
                tokens.append((True, ""))
            elif cleaned:
                tokens.append((False, cleaned))
    if in_lic_block and not block_had_items:
        tokens.append((True, ""))
    return tuple(tokens)


def has_frontmatter_see_license_pointer(text: str) -> bool:
    """Return True when YAML frontmatter declares a pure pointer to a local LICENSE file."""
    return any(
        (not empty) and is_pure_see_license_pointer(tok)
        for empty, tok in _iter_frontmatter_license_tokens(text)
    )


def parse_frontmatter_license_values(text: str) -> tuple[str, ...]:
    """Extract all YAML frontmatter ``license`` declarations without overwriting duplicates."""
    out: list[str] = []
    for is_empty, cleaned in _iter_frontmatter_license_tokens(text):
        if is_empty:
            out.append(UNRECOGNIZED_LABEL)
        elif (norm := normalize_license_label(cleaned)) is not None:
            out.append(norm)
    return tuple(dict.fromkeys(out))


class _JsonPairs:
    __slots__ = ("pairs",)

    def __init__(self, pairs: list[tuple[str, object]]) -> None:
        self.pairs = tuple(pairs)


def _walk_manifest_license(val: object, out: list[str]) -> None:
    stack: list[object] = [val]
    while stack:
        cur = stack.pop()
        if isinstance(cur, str):
            cleaned = cur.strip()
            norm = normalize_license_label(cleaned) if cleaned else None
            out.append(norm if norm is not None else UNRECOGNIZED_LABEL)
        elif isinstance(cur, _JsonPairs):
            children = [
                sub for key, sub in cur.pairs if key in ("type", "spdx", "id", "name", "license", "licenses")
            ]
            if children:
                stack.extend(reversed(children))
            else:
                out.append(UNRECOGNIZED_LABEL)
        elif isinstance(cur, list) and cur:
            stack.extend(reversed(cur))
        else:
            out.append(UNRECOGNIZED_LABEL)


def extract_manifest_license_values(raw_bytes: bytes) -> tuple[str, ...]:
    """Extract normalized license labels from JSON manifests, keeping duplicate keys and explicit null."""
    try:
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"), object_pairs_hook=_JsonPairs)
    except (json.JSONDecodeError, RecursionError, ValueError):
        return (UNRECOGNIZED_LABEL,)
    if not isinstance(parsed, _JsonPairs):
        return (UNRECOGNIZED_LABEL,)
    out: list[str] = []
    for key, val in parsed.pairs:
        if key in ("license", "licenses"):
            _walk_manifest_license(val, out)
    return tuple(dict.fromkeys(out))


def normalize_license_label(raw: str) -> str | None:
    """Normalize known exact SPDX aliases while rejecting local paths and preserving expressions."""
    stripped = raw.strip()
    if not stripped:
        return None
    if contains_host_path(stripped):
        return UNRECOGNIZED_LABEL
    folded = stripped.casefold()
    if folded in SPDX_ALIAS_MAP:
        return SPDX_ALIAS_MAP[folded]
    if folded in {"proprietary", "all rights reserved", "all-rights-reserved"}:
        return "Proprietary"
    if is_pure_see_license_pointer(stripped):
        return None
    if (
        is_restricted_license_label(stripped)
        and ("proprietary" in folded or "all rights reserved" in folded)
        and "license" in folded
        and not (_RESTRICTED_TOKEN_RE.search(folded) or "-nc-" in folded or "noncommercial" in folded)
    ):
        return "Proprietary"
    return stripped


def _extract_spdx_from_raw(text: str) -> list[str]:
    headers: list[str] = []
    for match in _SPDX_HEADER_RE.finditer(text):
        cleaned = match.group(1).split("-->", 1)[0].split("*/", 1)[0].strip().strip("\"'").strip()
        if not cleaned:
            headers.append(UNRECOGNIZED_LABEL)
            continue
        norm = normalize_license_label(cleaned)
        headers.append(norm if norm is not None else UNRECOGNIZED_LABEL)
    return headers


def extract_spdx_headers(text: str, *, is_markdown: bool = False) -> list[str]:
    """Extract all non-fenced ``SPDX-License-Identifier:`` headers across an entire file."""
    if not is_markdown:
        return _extract_spdx_from_raw(text)
    scan = scan_markdown_fences(text, strip_frontmatter=True)
    headers: list[str] = []
    if scan.frontmatter:
        headers.extend(lbl for lbl in _extract_spdx_from_raw(scan.frontmatter) if is_restricted_license_label(lbl))
    if scan.depth_exceeded:
        _, raw_body = split_yaml_frontmatter(text)
        raw_hdrs = _extract_spdx_from_raw(raw_body)
        restricted = [lbl for lbl in raw_hdrs if is_restricted_license_label(lbl)]
        headers.extend(restricted)
        if not restricted or len(restricted) < len(raw_hdrs):
            headers.append(UNRECOGNIZED_LABEL)
        return headers
    headers.extend(_extract_spdx_from_raw(scan.stripped_body))
    if scan.ambiguous_tilde_text:
        headers.extend(
            lbl for lbl in _extract_spdx_from_raw(scan.ambiguous_tilde_text) if is_restricted_license_label(lbl)
        )
    return headers


def extract_markdown_body_restricted_labels(text: str, *, include_acronyms: bool = False) -> list[str]:
    """Detect explicit restricted clauses in non-fenced Markdown plus fail-closed fallback spans."""
    scan = scan_markdown_fences(text, strip_frontmatter=True)
    hits: list[str] = []
    if scan.frontmatter:
        hits.extend(detect_body_restricted_labels(scan.frontmatter.casefold(), include_acronyms=include_acronyms))
    fallback_folded = ""
    if scan.depth_exceeded:
        fallback_folded = split_yaml_frontmatter(text)[1].casefold()
    else:
        hits.extend(detect_body_restricted_labels(scan.stripped_body.casefold(), include_acronyms=include_acronyms))
        if scan.ambiguous_tilde_text:
            fallback_folded = scan.ambiguous_tilde_text.casefold()
    if fallback_folded:
        hits.extend(detect_body_restricted_labels(fallback_folded, include_acronyms=True))
        if _PROPRIETARY_WORD_RE.search(fallback_folded) or (
            "all rights reserved" in fallback_folded or "all-rights-reserved" in fallback_folded
        ):
            hits.append("Proprietary")
    return list(dict.fromkeys(hits))


def detect_body_restricted_labels(folded: str, *, include_acronyms: bool = True) -> list[str]:
    """Detect explicit copyleft and non-commercial clauses inside decoded text."""
    hits: list[str] = []
    if "gnu affero general public license" in folded or (include_acronyms and _AGPL_RE.search(folded)):
        hits.append("AGPL-3.0")
    elif "gnu lesser general public license" in folded or (include_acronyms and _LGPL_RE.search(folded)):
        hits.append("LGPL-3.0")
    elif _GNU_GPL_RE.search(folded) or (include_acronyms and _GPL_RE.search(folded)):
        hits.append("GPL-3.0")
    if "creative commons attribution-noncommercial" in folded or "cc-by-nc" in folded:
        hits.append("CC-BY-NC-4.0")
    return hits


def _has_non_copyright_all_rights_reserved(folded: str, has_permissive_grant: bool, *, is_notice: bool) -> bool:
    if "all rights reserved" not in folded and "all-rights-reserved" not in folded:
        return False
    if is_notice or not has_permissive_grant:
        return True
    return any(
        ("all rights reserved" in line or "all-rights-reserved" in line) and "copyright" not in line
        for line in folded.splitlines()
    )


def extract_license_file_labels(
    raw_bytes: bytes, *, is_notice: bool = False, is_markdown: bool = False
) -> tuple[str, ...]:
    """Extract all observed SPDX headers and license body clauses without short-circuiting."""
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    if is_markdown:
        scan = scan_markdown_fences(raw_text, strip_frontmatter=True)
        found = extract_spdx_headers(raw_text, is_markdown=True)
        found.extend(extract_markdown_body_restricted_labels(raw_text, include_acronyms=True))
        if scan.depth_exceeded:
            folded = ""
            prop_folded = f"{scan.frontmatter or ''}\n{split_yaml_frontmatter(raw_text)[1]}".casefold()
        else:
            folded = scan.stripped_body.casefold()
            prop_folded = f"{scan.frontmatter or ''}\n{scan.stripped_body}\n{scan.ambiguous_tilde_text}".casefold()
    else:
        found = _extract_spdx_from_raw(raw_text)
        folded = prop_folded = raw_text.casefold()
        found.extend(detect_body_restricted_labels(folded, include_acronyms=True))

    permissive: list[str] = []
    if folded:
        if "apache license" in folded and "version 2.0" in folded:
            permissive.append("Apache-2.0")
        if "permission is hereby granted, free of charge" in folded or _has_standalone_mit_line(folded):
            permissive.append("MIT")
        if "redistribution and use in source and binary forms" in folded:
            permissive.append("BSD-3-Clause" if "neither the name of" in folded else "BSD-2-Clause")
        if "permission to use, copy, modify, and/or distribute this software" in folded:
            permissive.append("ISC")
        if "sil open font license" in folded:
            permissive.append("OFL-1.1")
        if "this is free and unencumbered software released into the public domain" in folded:
            permissive.append("Unlicense")
        if "cc0 1.0 universal" in folded:
            permissive.append("CC0-1.0")

    if _PROPRIETARY_WORD_RE.search(prop_folded) or _has_non_copyright_all_rights_reserved(
        prop_folded, bool(permissive), is_notice=is_notice
    ):
        found.append("Proprietary")
    found.extend(permissive)
    return tuple(dict.fromkeys(found))


def is_license_filename(rel_path: str) -> bool:
    """Return True when ``rel_path`` basename denotes a primary license or COPYING artifact."""
    fname = Path(normalize_bundle_rel_path(rel_path)).name.casefold()
    if Path(fname).suffix in _NON_LEGAL_SUFFIXES:
        return False
    return bool(_LICENSE_NAME_RE.match(fname))


def is_notice_candidate_name(rel_path: str) -> bool:
    """Return True when ``rel_path`` basename denotes a legal notice or attribution artifact."""
    fname = Path(normalize_bundle_rel_path(rel_path)).name.casefold()
    if Path(fname).suffix in _NON_LEGAL_SUFFIXES or is_license_filename(fname):
        return False
    return bool(_NOTICE_NAME_RE.match(fname)) or "third_party" in fname or "third-party" in fname


def _has_admitted_mismatch(res_lic: LicenseInfo, skill_license: LicenseInfo) -> bool:
    return (
        res_lic.status in _ADMITTED_PERMISSIVE_STATUSES
        and skill_license.status in _ADMITTED_PERMISSIVE_STATUSES
        and res_lic.spdx_or_label != skill_license.spdx_or_label
    )


def _record_contradiction(
    labels: tuple[str, ...], res_lic: LicenseInfo, reasons: list[str], gaps: list[str], *, is_notice: bool = False,
) -> tuple[RightClassification | None, RightClassification | None]:
    f_int: RightClassification | None = None
    f_red: RightClassification | None = None
    if any(is_restricted_license_label(lbl) for lbl in labels):
        f_red = RightClassification.RESTRICTED
        if res_lic.status is not LicenseStatus.RESTRICTED:
            reasons.extend(["license_metadata_contradicts_bytes", "restricted_or_proprietary_license"])
            gaps.append("bundled_notice_requires_license_review" if is_notice else "restricted_or_proprietary_license")
            f_int = RightClassification.RESTRICTED
        return f_int, f_red
    bad_shape = (
        not labels or len(labels) > 1 or UNRECOGNIZED_LABEL in labels or labels[0] not in PERMISSIVE_SPDX_LICENSES
    )
    if bad_shape:
        if res_lic.status in _ADMITTED_PERMISSIVE_STATUSES:
            reasons.append("license_metadata_contradicts_bytes")
            gaps.append("bundled_notice_requires_license_review" if is_notice else "unrecognized_license_spdx")
            return RightClassification.UNKNOWN_FAIL_CLOSED, RightClassification.UNKNOWN_FAIL_CLOSED
        return None, None
    if res_lic.status in _ADMITTED_PERMISSIVE_STATUSES and res_lic.spdx_or_label != labels[0]:
        reasons.append("license_metadata_contradicts_bytes")
        gaps.append("bundled_notice_requires_license_review" if is_notice else "skill_license_conflict")
        return RightClassification.UNKNOWN_FAIL_CLOSED, RightClassification.UNKNOWN_FAIL_CLOSED
    return None, None


_RANK_ORDER = {
    RightClassification.DENIED: 0, RightClassification.UNKNOWN_FAIL_CLOSED: 1,
    RightClassification.RESTRICTED: 2, RightClassification.CONDITIONAL: 3, RightClassification.ALLOWED: 4,
}


def _narrow_opt(cur: RightClassification | None, inc: RightClassification | None) -> RightClassification | None:
    if inc is None:
        return cur
    if cur is None:
        return inc
    return cur if _RANK_ORDER[cur] <= _RANK_ORDER[inc] else inc


def _reconcile_labels(
    labels: tuple[str, ...], res_lic: LicenseInfo, skill_license: LicenseInfo,
    reasons: list[str], gaps: list[str], f_int: RightClassification | None, f_red: RightClassification | None,
    non_notice_permissive_labels: set[str],
) -> tuple[RightClassification | None, RightClassification | None]:
    if labels:
        ci, cr = _record_contradiction(labels, res_lic, reasons, gaps)
        f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
        if ci is None and len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES and (
            res_lic.status in _ADMITTED_PERMISSIVE_STATUSES
        ):
            non_notice_permissive_labels.add(labels[0])
    elif _has_admitted_mismatch(res_lic, skill_license):
        reasons.append("license_metadata_contradicts_bytes")
        gaps.append("skill_license_conflict")
        f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
        f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
    return f_int, f_red


def reconcile_bundle_license_bytes(
    skill_license: LicenseInfo, resources: Sequence[ImportResourcePayload]
) -> tuple[tuple[str, ...], tuple[str, ...], RightClassification | None, RightClassification | None, frozenset[str]]:
    """Verify caller-supplied license metadata agrees with SKILL.md, manifests, notices, and bundled bytes."""
    reasons, gaps, skill_evidence = list[str](), list[str](), list[str]()
    f_int: RightClassification | None = None
    f_red: RightClassification | None = None
    verified_notice_labels, non_notice_permissive_labels = set[str](), set[str]()
    if skill_license.status in _ADMITTED_PERMISSIVE_STATUSES and (
        skill_license.spdx_or_label in PERMISSIVE_SPDX_LICENSES
    ):
        non_notice_permissive_labels.add(skill_license.spdx_or_label)
    notice_permissive_checks: list[tuple[LicenseInfo, str, bool]] = []

    for res in resources:
        norm = normalize_bundle_rel_path(res.rel_path)
        is_lic = is_license_filename(norm)
        is_not = (not is_lic) and is_notice_candidate_name(norm)
        is_md = Path(norm).suffix.lower() in {".md", ".markdown"}
        if norm == "SKILL.md":
            text = res.raw_bytes.decode("utf-8", errors="replace")
            has_root_lic = any(
                is_license_filename(nr := normalize_bundle_rel_path(r.rel_path)) and "/" not in nr for r in resources
            )
            if has_frontmatter_see_license_pointer(text) and not has_root_lic:
                reasons.append("license_metadata_contradicts_bytes")
                gaps.append("missing_referenced_local_license_file")
                f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
                f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
            fm_labels = parse_frontmatter_license_values(text)
            skill_evidence.extend(fm_labels)
            body_combined = tuple(dict.fromkeys([
                *extract_spdx_headers(text, is_markdown=True),
                *extract_markdown_body_restricted_labels(text, include_acronyms=False),
            ]))
            skill_evidence.extend(body_combined)
            skill_md_labels = tuple(dict.fromkeys([*fm_labels, *body_combined]))
            f_int, f_red = _reconcile_labels(
                skill_md_labels, res.license_info, skill_license, reasons, gaps, f_int, f_red,
                non_notice_permissive_labels,
            )
        elif is_lic or is_not:
            labels = extract_license_file_labels(res.raw_bytes, is_notice=is_not, is_markdown=is_md)
            if is_lic and "/" not in norm:
                skill_evidence.extend(labels if labels else (UNRECOGNIZED_LABEL,))
            ci, cr = _record_contradiction(labels, res.license_info, reasons, gaps, is_notice=is_not)
            f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
            is_clean_perm = (
                ci is None and len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES
                and res.license_info.spdx_or_label == labels[0] and len(res.raw_bytes.strip()) > 0
            )
            if is_lic:
                if is_clean_perm and res.license_info.status in _ADMITTED_PERMISSIVE_STATUSES:
                    non_notice_permissive_labels.add(labels[0])
                if is_clean_perm and res.license_info.status is LicenseStatus.VERIFIED:
                    verified_notice_labels.add(labels[0])
            elif is_not and len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES:
                ok_pub = is_clean_perm and res.license_info.status is LicenseStatus.VERIFIED
                notice_permissive_checks.append((res.license_info, labels[0], ok_pub))
        elif norm in MANIFEST_FILENAMES:
            ml_vals = extract_manifest_license_values(res.raw_bytes)
            if ml_vals:
                skill_evidence.extend(ml_vals)
            f_int, f_red = _reconcile_labels(
                ml_vals, res.license_info, skill_license, reasons, gaps, f_int, f_red, non_notice_permissive_labels,
            )
        else:
            text = res.raw_bytes.decode("utf-8", errors="replace")
            hdrs = extract_spdx_headers(text, is_markdown=is_md)
            body_res = (
                extract_markdown_body_restricted_labels(text, include_acronyms=False)
                if is_md else detect_body_restricted_labels(text.casefold(), include_acronyms=False)
            )
            asset_labels = tuple(dict.fromkeys([*hdrs, *body_res]))
            f_int, f_red = _reconcile_labels(
                asset_labels, res.license_info, skill_license, reasons, gaps, f_int, f_red,
                non_notice_permissive_labels,
            )

    for _notice_lic, notice_lbl, valid_pub_notice in notice_permissive_checks:
        if notice_lbl not in non_notice_permissive_labels:
            reasons.append("license_metadata_contradicts_bytes")
            gaps.append("bundled_notice_requires_license_review")
            f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
            f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
        elif valid_pub_notice:
            verified_notice_labels.add(notice_lbl)

    uniq_skill = tuple(dict.fromkeys(skill_evidence))
    if any(is_restricted_license_label(lbl) for lbl in uniq_skill):
        if skill_license.status is not LicenseStatus.RESTRICTED:
            reasons.extend(["license_metadata_contradicts_bytes", "restricted_or_proprietary_license"])
            gaps.append("restricted_or_proprietary_license")
            f_int = _narrow_opt(f_int, RightClassification.RESTRICTED)
        f_red = _narrow_opt(f_red, RightClassification.RESTRICTED)
    elif skill_license.status is LicenseStatus.VERIFIED:
        if (
            not uniq_skill
            or UNRECOGNIZED_LABEL in uniq_skill
            or len(uniq_skill) > 1
            or uniq_skill[0] != skill_license.spdx_or_label
        ):
            reasons.append("license_metadata_contradicts_bytes")
            gaps.append("skill_license_conflict" if len(uniq_skill) > 1 else "unrecognized_license_spdx")
            f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
            f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
    elif skill_license.status is LicenseStatus.INHERITED_PACK and uniq_skill:
        if UNRECOGNIZED_LABEL in uniq_skill or len(uniq_skill) > 1 or uniq_skill[0] != skill_license.spdx_or_label:
            reasons.append("license_metadata_contradicts_bytes")
            gaps.append("skill_license_conflict" if len(uniq_skill) > 1 else "unrecognized_license_spdx")
            f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
            f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)

    return tuple(dict.fromkeys(reasons)), tuple(dict.fromkeys(gaps)), f_int, f_red, frozenset(verified_notice_labels)
