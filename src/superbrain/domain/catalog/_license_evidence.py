"""Shared inert byte-level license expression parsing, header extraction, and bundle reconciliation."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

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

LICENSE_FILENAMES: frozenset[str] = frozenset(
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
    }
)
MANIFEST_FILENAMES: frozenset[str] = frozenset({"skill.json", "package.json", ".claude-plugin/plugin.json"})
NOTICE_FILENAMES: frozenset[str] = frozenset(
    {
        *LICENSE_FILENAMES,
        "notice",
        "notice.txt",
        "notice.md",
        "third_party_notices",
        "third_party_notices.txt",
    }
)
UNRECOGNIZED_LABEL = "__UNRECOGNIZED__"
_ADMITTED_PERMISSIVE_STATUSES = (LicenseStatus.VERIFIED, LicenseStatus.INHERITED_PACK)
_NON_LEGAL_SUFFIXES: frozenset[str] = SCRIPT_EXTENSIONS | frozenset(
    {
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".xml",
        ".csv",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
    }
)
_LICENSE_NAME_RE = re.compile(r"^(?:licen[cs]e|copying)(?:[._-].+)?$")
_NOTICE_NAME_RE = re.compile(
    r"^(?:notice|notices|attribution|attributions|third[_-]?party(?:[._-].*)?)(?:[._-].+)?$"
)

SPDX_ALIAS_MAP: dict[str, str] = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "bsd-2-clause": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "isc": "ISC",
    "0bsd": "0BSD",
    "unlicense": "Unlicense",
    "cc0-1.0": "CC0-1.0",
    "cc-by-4.0": "CC-BY-4.0",
    "cc-by-nc-4.0": "CC-BY-NC-4.0",
    "cc-by-nc-sa-4.0": "CC-BY-NC-SA-4.0",
    "ofl-1.1": "OFL-1.1",
}
_SEE_LICENSE_FILE_HINTS = (
    "complete terms in license.txt",
    "license.txt has complete terms",
    "see license",
)
_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---", re.DOTALL)
_SPDX_HEADER_RE = re.compile(r"SPDX-License-Identifier:\s*([^\r\n]+)")
_RESTRICTED_TOKEN_RE = re.compile(
    r"(?<![a-z0-9])(?:a?gpl|lgpl|cc-by-nc)(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:sa|nd|only|or-later))?(?![a-z0-9])"
)
_AGPL_RE = re.compile(r"(?<![a-z0-9])agpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_LGPL_RE = re.compile(r"(?<![a-z0-9])lgpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GPL_RE = re.compile(r"(?<![a-z0-9])gpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GNU_GPL_RE = re.compile(r"(?<![a-z0-9])gnu\s+general\s+public\s+license(?![a-z0-9])")
_PROPRIETARY_WORD_RE = re.compile(r"(?<![a-z0-9])proprietary(?![a-z0-9])")
_STANDALONE_MIT_RE = re.compile(r"^\s*(?:the\s+)?mit\s+license(?:\s*\(mit\))?\s*$", re.MULTILINE)
_BQ_PREFIX_RE = re.compile(r"^(?:[ ]{0,3}>[ ]?)*")
_LIST_PREFIX_RE = re.compile(r"^([ ]{0,3}(?:[-*+]|\d{1,9}[.)])[ ]+)")
_FENCE_CAND_RE = re.compile(r"^([ ]*)(`{3,}|~{3,})(.*)$")


def is_restricted_license_label(spdx_or_label: str) -> bool:
    """Return True when a license label or expression contains restricted or copyleft terms."""
    folded = spdx_or_label.casefold()
    if spdx_or_label in RESTRICTED_SPDX_LABELS:
        return True
    markers = ("proprietary", "all rights reserved", "all-rights-reserved", "-nc-", "noncommercial")
    return any(tok in folded for tok in markers) or bool(_RESTRICTED_TOKEN_RE.search(folded))


def parse_frontmatter(text: str) -> dict[str, str]:
    """Extract top-level YAML-like scalar frontmatter fields without executing YAML tags."""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}
    out: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line or line.startswith((" ", "\t", "-")):
            continue
        key, val = line.split(":", 1)
        cleaned = val.split(" #", 1)[0].strip().strip("\"'")
        if cleaned:
            out[key.strip()] = cleaned
    return out


def normalize_license_label(raw: str) -> str | None:
    """Normalize known exact SPDX aliases while preserving compound or restricted strings untruncated."""
    stripped = raw.strip()
    if not stripped:
        return None
    folded = stripped.casefold()
    if folded in SPDX_ALIAS_MAP:
        return SPDX_ALIAS_MAP[folded]
    if folded in {"proprietary", "all rights reserved", "all-rights-reserved"}:
        return "Proprietary"
    if any(hint in folded for hint in _SEE_LICENSE_FILE_HINTS):
        if is_restricted_license_label(stripped):
            if ("proprietary" in folded or "all rights reserved" in folded) and not (
                _RESTRICTED_TOKEN_RE.search(folded) or "-nc-" in folded or "noncommercial" in folded
            ):
                return "Proprietary"
            return stripped
        return None
    return stripped


def strip_markdown_fenced_blocks(text: str) -> str:
    """Strip CommonMark fenced markdown code blocks so sample snippets are not mistaken for file license headers."""
    kept: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    fence_bq_depth = 0
    fence_min_indent = 0
    prev_bq_depth = 0
    list_col = 0
    lines = text.splitlines(keepends=True)
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        bq_m = _BQ_PREFIX_RE.match(line)
        bq_prefix = bq_m.group(0) if bq_m is not None else ""
        bq_depth = bq_prefix.count(">")
        rest = line[len(bq_prefix):]
        is_blank = not rest.strip()
        leading_spaces = len(rest) - len(rest.lstrip(" "))

        if fence_char is not None:
            if bq_depth < fence_bq_depth or (
                fence_min_indent > 0 and not is_blank and leading_spaces < fence_min_indent
            ):
                fence_char, fence_len, fence_bq_depth, fence_min_indent = None, 0, 0, 0
                continue
            close_m = _FENCE_CAND_RE.match(rest.rstrip("\r\n"))
            if (
                close_m is not None
                and len(close_m.group(1)) <= fence_min_indent + 3
                and close_m.group(2)[0] == fence_char
                and len(close_m.group(2)) >= fence_len
                and not close_m.group(3).strip()
            ):
                fence_char, fence_len, fence_bq_depth, fence_min_indent = None, 0, 0, 0
            idx += 1
            continue

        if bq_depth != prev_bq_depth:
            list_col = 0
        prev_bq_depth = bq_depth
        eval_rest = rest
        active_list_indent = 0
        if not is_blank:
            if leading_spaces < list_col:
                list_col = 0
            list_m = _LIST_PREFIX_RE.match(rest)
            if list_m is not None:
                list_col = len(list_m.group(1))
                eval_rest = rest[list_col:]
                active_list_indent = list_col
            else:
                active_list_indent = list_col

        open_m = _FENCE_CAND_RE.match(eval_rest.rstrip("\r\n"))
        if open_m is not None:
            indent_len = len(open_m.group(1))
            marker = open_m.group(2)
            info = open_m.group(3)
            # Inside a list continuation, fence must sit at [list_col, list_col + 3]; else [0, 3].
            min_ok = 0 if (active_list_indent == 0 or eval_rest is not rest) else active_list_indent
            valid_indent = min_ok <= indent_len <= min_ok + 3
            # Reject backtick or tilde inline spans (e.g. ```foo```, ~~~foo~~~) where marker char recurs in info string.
            if valid_indent and marker[0] not in info:
                fence_char, fence_len = marker[0], len(marker)
                fence_bq_depth, fence_min_indent = bq_depth, active_list_indent
                idx += 1
                continue
        kept.append(line)
        idx += 1
    return "".join(kept)


def extract_spdx_headers(text: str, *, is_markdown: bool = False) -> list[str]:
    """Extract all non-fenced ``SPDX-License-Identifier:`` headers across an entire file."""
    scan_text = strip_markdown_fenced_blocks(text) if is_markdown else text
    headers: list[str] = []
    for match in _SPDX_HEADER_RE.finditer(scan_text):
        cleaned = match.group(1).split("-->", 1)[0].split("*/", 1)[0].strip().strip("\"'").strip()
        if not cleaned:
            headers.append(UNRECOGNIZED_LABEL)
            continue
        norm = normalize_license_label(cleaned)
        headers.append(norm if norm is not None else UNRECOGNIZED_LABEL)
    return headers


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
    text = strip_markdown_fenced_blocks(raw_text) if is_markdown else raw_text
    folded = text.casefold()
    found: list[str] = extract_spdx_headers(text, is_markdown=False)
    found.extend(detect_body_restricted_labels(folded, include_acronyms=True))

    permissive: list[str] = []
    if "apache license" in folded and "version 2.0" in folded:
        permissive.append("Apache-2.0")
    if "permission is hereby granted, free of charge" in folded or _STANDALONE_MIT_RE.search(folded):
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

    if _PROPRIETARY_WORD_RE.search(folded) or _has_non_copyright_all_rights_reserved(
        folded, bool(permissive), is_notice=is_notice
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
    labels: tuple[str, ...],
    res_lic: LicenseInfo,
    reasons: list[str],
    gaps: list[str],
    *,
    is_notice: bool = False,
) -> tuple[RightClassification | None, RightClassification | None]:
    f_int: RightClassification | None = None
    f_red: RightClassification | None = None
    has_rest = any(is_restricted_license_label(lbl) for lbl in labels)
    if has_rest:
        f_red = RightClassification.RESTRICTED
        if res_lic.status is not LicenseStatus.RESTRICTED:
            reasons.extend(["license_metadata_contradicts_bytes", "restricted_or_proprietary_license"])
            gaps.append("bundled_notice_requires_license_review" if is_notice else "restricted_or_proprietary_license")
            f_int = RightClassification.RESTRICTED
        return f_int, f_red
    bad_shape = (
        not labels
        or len(labels) > 1
        or UNRECOGNIZED_LABEL in labels
        or labels[0] not in PERMISSIVE_SPDX_LICENSES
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


def _narrow_opt(cur: RightClassification | None, inc: RightClassification | None) -> RightClassification | None:
    if inc is None:
        return cur
    if cur is None:
        return inc
    rank = {
        RightClassification.DENIED: 0,
        RightClassification.UNKNOWN_FAIL_CLOSED: 1,
        RightClassification.RESTRICTED: 2,
        RightClassification.CONDITIONAL: 3,
        RightClassification.ALLOWED: 4,
    }
    return cur if rank[cur] <= rank[inc] else inc


def reconcile_bundle_license_bytes(
    skill_license: LicenseInfo, resources: Sequence[ImportResourcePayload]
) -> tuple[tuple[str, ...], tuple[str, ...], RightClassification | None, RightClassification | None, frozenset[str]]:
    """Verify caller-supplied license metadata agrees with SKILL.md, manifests, notices, and bundled bytes."""
    reasons: list[str] = []
    gaps: list[str] = []
    f_int: RightClassification | None = None
    f_red: RightClassification | None = None
    skill_evidence: list[str] = []
    verified_notice_labels: set[str] = set()
    non_notice_permissive_labels: set[str] = set()
    if (
        skill_license.status in _ADMITTED_PERMISSIVE_STATUSES
        and skill_license.spdx_or_label in PERMISSIVE_SPDX_LICENSES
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
            fm_raw = parse_frontmatter(text).get("license")
            fm_labels: list[str] = []
            if fm_raw and (fm_lbl := normalize_license_label(fm_raw)) is not None:
                fm_labels.append(fm_lbl)
                skill_evidence.append(fm_lbl)
            hdrs = extract_spdx_headers(text, is_markdown=True)
            body_res = detect_body_restricted_labels(
                strip_markdown_fenced_blocks(text).casefold(), include_acronyms=False
            )
            body_combined = tuple(dict.fromkeys([*hdrs, *body_res]))
            skill_evidence.extend(body_combined)
            skill_md_labels = tuple(dict.fromkeys([*fm_labels, *body_combined]))
            if skill_md_labels:
                ci, cr = _record_contradiction(skill_md_labels, res.license_info, reasons, gaps)
                f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
                if (
                    ci is None
                    and len(skill_md_labels) == 1
                    and skill_md_labels[0] in PERMISSIVE_SPDX_LICENSES
                    and res.license_info.status in _ADMITTED_PERMISSIVE_STATUSES
                ):
                    non_notice_permissive_labels.add(skill_md_labels[0])
            elif _has_admitted_mismatch(res.license_info, skill_license):
                reasons.append("license_metadata_contradicts_bytes")
                gaps.append("skill_license_conflict")
                f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
                f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
        elif is_lic or is_not:
            labels = extract_license_file_labels(res.raw_bytes, is_notice=is_not, is_markdown=is_md)
            if is_lic and "/" not in norm:
                skill_evidence.extend(labels if labels else (UNRECOGNIZED_LABEL,))
            ci, cr = _record_contradiction(labels, res.license_info, reasons, gaps, is_notice=is_not)
            f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
            is_clean_perm = (
                ci is None
                and len(labels) == 1
                and labels[0] in PERMISSIVE_SPDX_LICENSES
                and res.license_info.spdx_or_label == labels[0]
                and len(res.raw_bytes.strip()) > 0
            )
            if is_lic:
                if is_clean_perm and res.license_info.status in _ADMITTED_PERMISSIVE_STATUSES:
                    non_notice_permissive_labels.add(labels[0])
                if is_clean_perm and res.license_info.status is LicenseStatus.VERIFIED:
                    verified_notice_labels.add(labels[0])
            elif is_not and len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES:
                notice_permissive_checks.append(
                    (res.license_info, labels[0], is_clean_perm and res.license_info.status is LicenseStatus.VERIFIED)
                )
        elif norm in MANIFEST_FILENAMES:
            try:
                parsed = json.loads(res.raw_bytes.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict) and isinstance(parsed.get("license"), str):
                ml = normalize_license_label(parsed["license"])
                ml_t = (ml,) if ml is not None else (UNRECOGNIZED_LABEL,)
                skill_evidence.extend(ml_t)
                ci, cr = _record_contradiction(ml_t, res.license_info, reasons, gaps)
                f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
                if ci is None and ml is not None and ml in PERMISSIVE_SPDX_LICENSES:
                    non_notice_permissive_labels.add(ml)
            elif _has_admitted_mismatch(res.license_info, skill_license):
                reasons.append("license_metadata_contradicts_bytes")
                gaps.append("skill_license_conflict")
                f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
                f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)
        else:
            text = res.raw_bytes.decode("utf-8", errors="replace")
            hdrs = extract_spdx_headers(text, is_markdown=is_md)
            scan = strip_markdown_fenced_blocks(text) if is_md else text
            body_res = detect_body_restricted_labels(scan.casefold(), include_acronyms=False)
            asset_labels = tuple(dict.fromkeys([*hdrs, *body_res]))
            if asset_labels:
                ci, cr = _record_contradiction(asset_labels, res.license_info, reasons, gaps)
                f_int, f_red = _narrow_opt(f_int, ci), _narrow_opt(f_red, cr)
                if (
                    ci is None
                    and len(asset_labels) == 1
                    and asset_labels[0] in PERMISSIVE_SPDX_LICENSES
                    and res.license_info.status in _ADMITTED_PERMISSIVE_STATUSES
                ):
                    non_notice_permissive_labels.add(asset_labels[0])
            elif _has_admitted_mismatch(res.license_info, skill_license):
                reasons.append("license_metadata_contradicts_bytes")
                gaps.append("skill_license_conflict")
                f_int = _narrow_opt(f_int, RightClassification.UNKNOWN_FAIL_CLOSED)
                f_red = _narrow_opt(f_red, RightClassification.UNKNOWN_FAIL_CLOSED)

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
