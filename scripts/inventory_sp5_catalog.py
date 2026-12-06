"""Read-only SP5 Stream B catalog scanner producing agency-agents, local skills, and decision inventories.

Strictly read-only: never modifies scanned directories, never executes scripts, and never emits raw secrets,
transcripts, or host usernames/absolute user paths into portable inventory artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.catalog import (
    BundledResourceSpec,
    CatalogInventoryReport,
    CatalogKind,
    DecisionNeededEntry,
    DecisionsNeededReport,
    DecisionStatus,
    InventoryEntry,
    LicenseInfo,
    LicenseStatus,
    RightClassification,
    classify_license_rights,
    compute_skill_bundle_digest,
    detect_indirect_command_references,
    inspect_resource_inertly,
    is_restricted_license_label,
    normalize_bundle_rel_path,
)
from superbrain.ports.catalog_import import (
    ATTRIBUTION_OR_NOTICE_LICENSES,
    CATALOG_SCHEMA_VERSION,
    PERMISSIVE_SPDX_LICENSES,
    ImportResourcePayload,
)

SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {".git", "node_modules", "__pycache__", ".venv", ".curator_backups", ".hub", ".locks"}
)
LICENSE_FILENAMES: frozenset[str] = frozenset(
    {"license", "license.txt", "license.md", "licence", "licence.txt", "licence.md", "copying", "copying.txt"}
)
MANIFEST_FILENAMES: frozenset[str] = frozenset({"skill.json", "package.json", ".claude-plugin/plugin.json"})

_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---", re.DOTALL)
_SPDX_HEADER_RE = re.compile(r"SPDX-License-Identifier:\s*([^\r\n]+)")
_UNRECOGNIZED_LABEL = "__UNRECOGNIZED__"
_AGPL_RE = re.compile(r"(?<![a-z0-9])agpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_LGPL_RE = re.compile(r"(?<![a-z0-9])lgpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GPL_RE = re.compile(r"(?<![a-z0-9])gpl(?:v?[0-9]+(?:\.[0-9]+)*)?(?:-(?:only|or-later))?(?![a-z0-9])")
_GNU_GPL_RE = re.compile(r"(?<![a-z0-9])gnu\s+general\s+public\s+license(?![a-z0-9])")
_PROPRIETARY_WORD_RE = re.compile(r"(?<![a-z0-9])proprietary(?![a-z0-9])")
_SPDX_ALIAS_MAP: dict[str, str] = {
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


@dataclass(frozen=True)
class SourceRootSpec:
    """One read-only catalog source root with portable alias and exclusion rules."""

    alias: str
    catalog_kind: CatalogKind
    source_category: str
    path: Path
    excluded_top_dirs: frozenset[str] = frozenset()
    max_parent_license_depth: int = 2
    cross_reference_origin: str | None = None


def default_source_roots(repo_root: Path | None = None) -> tuple[SourceRootSpec, ...]:
    """Configured SP5 Stream B read-only Windows local sources (spec §3 & §18 O6)."""
    root = Path(__file__).resolve().parents[1] if repo_root is None else repo_root
    home = Path.home()
    return (
        SourceRootSpec(
            alias="hermes_agency_pack",
            catalog_kind=CatalogKind.AGENCY_AGENTS,
            source_category="agency_pack",
            path=Path(r"D:\ensemble-agents\hermes\skill-packs\agency-agents"),
            max_parent_license_depth=0,
            cross_reference_origin="msitarzewski/agency-agents@b37b5bb",
        ),
        SourceRootSpec(
            alias="superbrain_agency_pack",
            catalog_kind=CatalogKind.AGENCY_AGENTS,
            source_category="agency_pack",
            path=Path(r"D:\ensemble-agents\Super-brain\packs\agency_skills"),
            max_parent_license_depth=2,
            cross_reference_origin="msitarzewski/agency-agents@b37b5bb",
        ),
        SourceRootSpec(
            alias="superbrain_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="local_skill",
            path=Path(r"D:\ensemble-agents\Super-brain\skills"),
            max_parent_license_depth=2,
        ),
        SourceRootSpec(
            alias="hermes_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="local_skill",
            path=Path(r"D:\ensemble-agents\hermes\skills"),
            excluded_top_dirs=frozenset({"agency-agents", ".archive"}),
            max_parent_license_depth=2,
        ),
        SourceRootSpec(
            alias="user_agents_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="local_skill",
            path=home / ".agents" / "skills",
            max_parent_license_depth=2,
        ),
        SourceRootSpec(
            alias="user_claude_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="local_skill",
            path=home / ".claude" / "skills",
            max_parent_license_depth=2,
        ),
        SourceRootSpec(
            alias="user_gemini_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="local_skill",
            path=home / ".gemini" / "config" / "skills",
            max_parent_license_depth=4,
        ),
        SourceRootSpec(
            alias="repo_local_skills",
            catalog_kind=CatalogKind.LOCAL_SKILLS,
            source_category="repo_local",
            path=root / "skills",
            max_parent_license_depth=2,
        ),
    )


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    return bool(is_junction(path)) if callable(is_junction) else False


def _normalize_rel_for_portable_id(rel_posix: str) -> str:
    """Normalize local sync UUID folders so no machine/profile UUID leaks into portable source IDs."""
    parts = rel_posix.split("/")
    if len(parts) >= 3 and parts[0] == "synced":
        bundle_digest = hashlib.sha256(parts[1].encode("utf-8")).hexdigest()[:12]
        return "/".join(["synced", f"bundle_{bundle_digest}", *parts[2:]])
    return rel_posix


def _parse_frontmatter(text: str) -> dict[str, str]:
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


def _normalize_license_label(raw: str) -> str | None:
    stripped = raw.strip()
    if not stripped:
        return None
    folded = stripped.casefold()
    if folded in _SPDX_ALIAS_MAP:
        return _SPDX_ALIAS_MAP[folded]
    if folded in {"proprietary", "all rights reserved", "all-rights-reserved"}:
        return "Proprietary"
    if any(hint in folded for hint in _SEE_LICENSE_FILE_HINTS):
        if "proprietary" in folded or "all rights reserved" in folded:
            return "Proprietary"
        return None
    return stripped


def _clean_spdx_header_value(raw_val: str) -> str:
    cleaned = raw_val.split("-->", 1)[0].split("*/", 1)[0].strip()
    return cleaned.strip("\"'").strip()


def _extract_spdx_headers(text: str) -> list[str]:
    headers: list[str] = []
    for match in _SPDX_HEADER_RE.finditer(text):
        cleaned = _clean_spdx_header_value(match.group(1))
        if not cleaned:
            headers.append(_UNRECOGNIZED_LABEL)
            continue
        norm = _normalize_license_label(cleaned)
        headers.append(norm if norm is not None else _UNRECOGNIZED_LABEL)
    return headers


def _detect_body_restricted_labels(folded: str, *, include_acronyms: bool = True) -> list[str]:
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


def _extract_license_file_labels(raw_bytes: bytes) -> tuple[str, ...]:
    """Extract all observed SPDX headers and license body clauses without short-circuiting."""
    text = raw_bytes.decode("utf-8", errors="replace")
    folded = text.casefold()
    found: list[str] = _extract_spdx_headers(text)
    found.extend(_detect_body_restricted_labels(folded))
    if (
        _PROPRIETARY_WORD_RE.search(folded)
        or (
            "all rights reserved" in folded
            and "permission is hereby granted" not in folded
            and "apache license" not in folded
        )
    ):
        found.append("Proprietary")
    if "apache license" in folded and "version 2.0" in folded:
        found.append("Apache-2.0")
    if "permission is hereby granted, free of charge" in folded:
        found.append("MIT")
    if "redistribution and use in source and binary forms" in folded:
        found.append("BSD-3-Clause" if "neither the name of" in folded else "BSD-2-Clause")
    if "permission to use, copy, modify, and/or distribute this software" in folded:
        found.append("ISC")
    if "sil open font license" in folded:
        found.append("OFL-1.1")
    if "this is free and unencumbered software released into the public domain" in folded:
        found.append("Unlicense")
    if "cc0 1.0 universal" in folded:
        found.append("CC0-1.0")
    return tuple(dict.fromkeys(found))


def _classify_license_file_bytes(raw_bytes: bytes) -> str | None:
    labels = _extract_license_file_labels(raw_bytes)
    if not labels:
        return None
    if len(labels) == 1:
        return None if labels[0] == _UNRECOGNIZED_LABEL else labels[0]
    cleaned = [lbl if lbl != _UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
    return " / ".join(cleaned)


def _detect_skill_license(
    skill_dir: Path,
    root_spec: SourceRootSpec,
    frontmatter: dict[str, str],
) -> tuple[LicenseInfo, tuple[str, ...]]:
    """Determine skill license strictly from observed files, frontmatter, and spec cross-refs."""
    gaps: list[str] = []
    observations: list[tuple[str, str]] = []  # (source_tag, normalized_label)

    # 1. Local LICENSE* files inside skill_dir
    local_license_texts = False
    for child in sorted(skill_dir.iterdir(), key=lambda p: p.name.casefold()):
        if child.is_file() and child.name.casefold() in LICENSE_FILENAMES:
            labels = _extract_license_file_labels(child.read_bytes())
            if not labels:
                gaps.append("unrecognized_license_file_text")
                observations.append((f"license_file_unrecognized:{child.name}", _UNRECOGNIZED_LABEL))
            else:
                local_license_texts = True
                for lbl in labels:
                    if lbl == _UNRECOGNIZED_LABEL:
                        gaps.append("unrecognized_license_file_text")
                        observations.append((f"license_file_unrecognized:{child.name}", _UNRECOGNIZED_LABEL))
                    else:
                        observations.append((f"license_file:{child.name}", lbl))

    # 2. Frontmatter license declaration
    fm_license_raw = frontmatter.get("license")
    fm_license = _normalize_license_label(fm_license_raw) if fm_license_raw else None
    if fm_license is not None:
        observations.append(("skill_frontmatter", fm_license))

    # 3. Local package/skill/plugin JSON inside skill_dir
    for manifest_rel in ("skill.json", "package.json", ".claude-plugin/plugin.json"):
        mpath = skill_dir / manifest_rel
        if mpath.is_file():
            try:
                parsed = json.loads(mpath.read_text(encoding="utf-8", errors="replace"))
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict) and isinstance(parsed.get("license"), str):
                ml = _normalize_license_label(parsed["license"])
                if ml is not None:
                    observations.append((f"manifest:{manifest_rel}", ml))

    # 4. Agency-agents spec §3 cross-reference handling (always unverified locally without LICENSE file)
    if root_spec.catalog_kind is CatalogKind.AGENCY_AGENTS:
        gaps.append("missing_local_license_file")
        gaps.append("upstream_commit_b37b5bb_not_locally_verified")
        ev = [f"spec_s3:{root_spec.cross_reference_origin}"]
        if root_spec.alias == "superbrain_agency_pack":
            gaps.append("enclosing_repo_apache2_vs_upstream_mit_unreconciled")
            ev.append("parent_repo_license:Apache-2.0")
        return (
            LicenseInfo(
                spdx_or_label="MIT",
                status=LicenseStatus.CROSS_REFERENCED_UNVERIFIED,
                evidence_sources=tuple(ev),
            ),
            tuple(gaps),
        )

    # 5. Enclosing pack/repo LICENSE walking up (within allowed depth, or resolved junction repo)
    inherited: list[tuple[str, str]] = []
    if not observations:
        resolved_dir = skill_dir.resolve()
        ancestors: list[Path] = []
        cur = skill_dir.parent
        for _ in range(root_spec.max_parent_license_depth):
            ancestors.append(cur)
            if cur == root_spec.path or cur.parent == cur:
                break
            cur = cur.parent
        # Also inspect immediate resolved target ancestors if skill_dir is a junction/symlink
        if _is_link_or_junction(skill_dir):
            rcur = resolved_dir.parent
            for _ in range(3):
                if rcur not in ancestors:
                    ancestors.append(rcur)
                if rcur.parent == rcur:
                    break
                rcur = rcur.parent
        for anc in ancestors:
            if not anc.is_dir():
                continue
            for child in sorted(anc.iterdir(), key=lambda p: p.name.casefold()):
                if child.is_file() and child.name.casefold() in LICENSE_FILENAMES:
                    labels = _extract_license_file_labels(child.read_bytes())
                    if not labels:
                        gaps.append("unrecognized_license_file_text")
                        inherited.append((f"enclosing_license_unrecognized:{child.name}", _UNRECOGNIZED_LABEL))
                    else:
                        for lbl in labels:
                            if lbl == _UNRECOGNIZED_LABEL:
                                gaps.append("unrecognized_license_file_text")
                                inherited.append((f"enclosing_license_unrecognized:{child.name}", _UNRECOGNIZED_LABEL))
                            else:
                                inherited.append((f"enclosing_license:{child.name}", lbl))
                    break
            if inherited:
                break

    all_obs = observations if observations else inherited
    if not all_obs:
        gaps.append("skill_license_unknown_or_missing")
        if root_spec.alias == "repo_local_skills":
            gaps.append("repo_license_open_item_O1")
        return LicenseInfo(spdx_or_label="unknown", status=LicenseStatus.UNKNOWN), tuple(gaps)

    unique_labels = list(dict.fromkeys(lbl for _, lbl in all_obs))
    ev_sources = tuple(src for src, _ in all_obs)
    if _UNRECOGNIZED_LABEL in unique_labels:
        named = [lbl for lbl in unique_labels if lbl != _UNRECOGNIZED_LABEL]
        if not named:
            gaps.append("skill_license_unknown_or_missing")
            return (
                LicenseInfo(spdx_or_label="unknown", status=LicenseStatus.UNKNOWN, evidence_sources=ev_sources),
                tuple(gaps),
            )
        conflicts = tuple(
            f"{src}:{'unrecognized' if lbl == _UNRECOGNIZED_LABEL else lbl}" for src, lbl in all_obs
        )
        gaps.append("skill_license_conflict")
        return (
            LicenseInfo(
                spdx_or_label=" / ".join([*named, "unrecognized"]) + " (conflict)",
                status=LicenseStatus.CONFLICTING,
                evidence_sources=ev_sources,
                conflicts=conflicts,
            ),
            tuple(gaps),
        )
    if len(unique_labels) > 1:
        conflicts = tuple(f"{src}:{lbl}" for src, lbl in all_obs)
        gaps.append("skill_license_conflict")
        return (
            LicenseInfo(
                spdx_or_label=" / ".join(unique_labels) + " (conflict)",
                status=LicenseStatus.CONFLICTING,
                evidence_sources=ev_sources,
                conflicts=conflicts,
            ),
            tuple(gaps),
        )

    chosen = unique_labels[0]
    if is_restricted_license_label(chosen):
        gaps.append("restricted_or_proprietary_license")
        return (
            LicenseInfo(spdx_or_label=chosen, status=LicenseStatus.RESTRICTED, evidence_sources=ev_sources),
            tuple(gaps),
        )
    if chosen not in PERMISSIVE_SPDX_LICENSES:
        gaps.append("unrecognized_license_spdx")
        return (
            LicenseInfo(spdx_or_label=chosen, status=LicenseStatus.UNKNOWN, evidence_sources=ev_sources),
            tuple(gaps),
        )

    obligations: list[str] = []
    if chosen in ATTRIBUTION_OR_NOTICE_LICENSES:
        obligations.append("preserve_license_and_notice")

    if not observations and inherited:
        gaps.append("missing_per_skill_license_declaration")
        return (
            LicenseInfo(
                spdx_or_label=chosen,
                status=LicenseStatus.INHERITED_PACK,
                evidence_sources=ev_sources,
                obligations=tuple(obligations),
            ),
            tuple(gaps),
        )

    if not local_license_texts and chosen in PERMISSIVE_SPDX_LICENSES:
        gaps.append("missing_full_license_text_file")
        obligations.append("verify_copyright_and_license_text_for_sp6")

    return (
        LicenseInfo(
            spdx_or_label=chosen,
            status=LicenseStatus.VERIFIED,
            evidence_sources=ev_sources,
            obligations=tuple(obligations),
        ),
        tuple(gaps),
    )


def _iter_skill_dirs(root_spec: SourceRootSpec) -> tuple[list[tuple[Path, str, bool]], dict[str, int]]:
    """Walk ``root_spec.path`` read-only without cycles or excluded subpaths."""
    found: list[tuple[Path, str, bool]] = []
    stats = {"skipped_excluded_dirs": 0, "skipped_cycle_links": 0}
    if not root_spec.path.exists():
        return found, stats

    visited_real_dirs: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root_spec.path, followlinks=True):
        cur_path = Path(dirpath)
        real_key = str(cur_path.resolve()).casefold()
        if real_key in visited_real_dirs:
            stats["skipped_cycle_links"] += 1
            dirnames[:] = []
            continue
        visited_real_dirs.add(real_key)

        rel = cur_path.relative_to(root_spec.path)
        if rel.parts and rel.parts[0] in root_spec.excluded_top_dirs:
            stats["skipped_excluded_dirs"] += 1
            dirnames[:] = []
            continue

        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in SKIP_DIR_NAMES:
                stats["skipped_excluded_dirs"] += 1
                continue
            if not rel.parts and d in root_spec.excluded_top_dirs:
                stats["skipped_excluded_dirs"] += 1
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        if "SKILL.md" in filenames:
            rel_posix = rel.as_posix() if rel.parts else root_spec.path.name
            is_link = _is_link_or_junction(cur_path)
            if not is_link:
                # Check if any intermediate parent inside root is a junction/symlink
                probe = cur_path
                while probe != root_spec.path and probe.parent != probe:
                    if _is_link_or_junction(probe):
                        is_link = True
                        break
                    probe = probe.parent
            found.append((cur_path, rel_posix, is_link))
            dirnames[:] = []  # Never descend into child directories of a skill as separate skills
    found.sort(key=lambda item: item[1])
    return found, stats


def _collect_bundle_files(skill_dir: Path) -> list[tuple[str, bytes, bool]]:
    """Collect ``(normalized_rel_path, raw_bytes, declared_executable)`` read-only inside ``skill_dir``."""
    collected: list[tuple[str, bytes, bool]] = []
    visited_real: set[str] = set()
    for dp, dns, fns in os.walk(skill_dir, followlinks=True):
        cur = Path(dp)
        rkey = str(cur.resolve()).casefold()
        if rkey in visited_real:
            dns[:] = []
            continue
        visited_real.add(rkey)
        dns[:] = sorted(d for d in dns if d not in SKIP_DIR_NAMES)
        for fn in sorted(fns):
            fpath = cur / fn
            rel_posix = fpath.relative_to(skill_dir).as_posix()
            norm = normalize_bundle_rel_path(rel_posix)
            raw = fpath.read_bytes()
            mode_exec = False if os.name == "nt" else bool(fpath.stat().st_mode & 0o111)
            collected.append((norm, raw, mode_exec))
    collected.sort(key=lambda t: t[0])
    return collected


def _resolve_resource_label_set(
    labels: tuple[str, ...],
    ev_src: str,
    *,
    restricted_gap: str,
    conflict_gap: str,
    unknown_gap: str,
) -> tuple[LicenseInfo, tuple[str, ...]] | None:
    """Resolve restricted/conflicting/unrecognized label tuples fail-closed; return None for single valid SPDX."""
    if not labels:
        return None
    cleaned = [lbl if lbl != _UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
    if any(is_restricted_license_label(lbl) for lbl in labels):
        return (
            LicenseInfo(spdx_or_label=" / ".join(cleaned), status=LicenseStatus.RESTRICTED, evidence_sources=(ev_src,)),
            (restricted_gap,),
        )
    if len(labels) > 1 or _UNRECOGNIZED_LABEL in labels:
        return (
            LicenseInfo(
                spdx_or_label=" / ".join(cleaned) + " (conflict)",
                status=LicenseStatus.CONFLICTING,
                evidence_sources=(ev_src,),
                conflicts=tuple(f"{ev_src}:{lbl}" for lbl in cleaned),
            ),
            (conflict_gap,),
        )
    if labels[0] not in PERMISSIVE_SPDX_LICENSES:
        return (
            LicenseInfo(spdx_or_label=labels[0], status=LicenseStatus.UNKNOWN, evidence_sources=(ev_src,)),
            (unknown_gap,),
        )
    return None


def _classify_bundled_resource_license(
    name: str,
    raw: bytes,
    skill_license: LicenseInfo,
    *,
    is_license_file: bool,
    is_notice_candidate: bool,
) -> tuple[LicenseInfo, tuple[str, ...], bool]:
    """Evaluate a bundled file's own license evidence fail-closed without overwriting explicit declarations."""
    if is_license_file:
        labels = _extract_license_file_labels(raw)
        if not labels:
            return (
                LicenseInfo(
                    spdx_or_label="unknown",
                    status=LicenseStatus.UNKNOWN,
                    evidence_sources=(f"resource_file_unrecognized:{name}",),
                ),
                ("unrecognized_license_file_text",),
                False,
            )
        non_permissive = _resolve_resource_label_set(
            labels,
            f"resource_file:{name}",
            restricted_gap="bundled_resource_license_restricted",
            conflict_gap="bundled_resource_license_conflict",
            unknown_gap="bundled_resource_license_unknown",
        )
        if non_permissive is not None:
            return non_permissive[0], non_permissive[1], False
        lbl = labels[0]
        obs = ("preserve_license_and_notice",) if lbl in ATTRIBUTION_OR_NOTICE_LICENSES else ()
        return (
            LicenseInfo(
                spdx_or_label=lbl,
                status=LicenseStatus.VERIFIED,
                evidence_sources=(f"resource_file:{name}",),
                obligations=obs,
            ),
            (),
            len(raw.strip()) > 0,
        )

    if is_notice_candidate:
        labels = _extract_license_file_labels(raw)
        if any(is_restricted_license_label(lbl) for lbl in labels):
            cleaned = [lbl if lbl != _UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
            return (
                LicenseInfo(
                    spdx_or_label=" / ".join(cleaned),
                    status=LicenseStatus.RESTRICTED,
                    evidence_sources=(f"notice_file:{name}",),
                ),
                ("bundled_notice_requires_license_review",),
                False,
            )
        if (
            len(labels) == 1
            and labels[0] in PERMISSIVE_SPDX_LICENSES
            and skill_license.status is LicenseStatus.VERIFIED
            and labels[0] == skill_license.spdx_or_label
        ):
            return (
                LicenseInfo(
                    spdx_or_label=labels[0],
                    status=LicenseStatus.VERIFIED,
                    evidence_sources=(f"notice_file:{name}",),
                ),
                (),
                len(raw.strip()) > 0,
            )
        if len(labels) > 1 or (len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES):
            cleaned = [lbl if lbl != _UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
            return (
                LicenseInfo(
                    spdx_or_label=" / ".join(cleaned) + " (conflict)",
                    status=LicenseStatus.CONFLICTING,
                    evidence_sources=(f"notice_file:{name}",),
                    conflicts=tuple(f"notice_file:{name}:{lbl}" for lbl in cleaned),
                ),
                ("bundled_notice_requires_license_review",),
                False,
            )
        return (
            LicenseInfo(
                spdx_or_label="unknown",
                status=LicenseStatus.UNKNOWN,
                evidence_sources=(f"notice_file_unverified:{name}",),
            ),
            ("bundled_notice_requires_license_review",),
            False,
        )

    text = raw.decode("utf-8", errors="replace")
    top_hdr_labels = _extract_spdx_headers(text[:4096])
    all_hdr_labels = _extract_spdx_headers(text)
    body_restricted = _detect_body_restricted_labels(text.casefold(), include_acronyms=False)
    extra_hdrs = all_hdr_labels if len(set(all_hdr_labels)) > 1 else []
    restricted_or_extra = [
        lbl
        for lbl in (*all_hdr_labels, *body_restricted)
        if is_restricted_license_label(lbl) or lbl == _UNRECOGNIZED_LABEL or lbl not in PERMISSIVE_SPDX_LICENSES
    ]
    asset_labels = tuple(dict.fromkeys([*top_hdr_labels, *extra_hdrs, *restricted_or_extra]))
    if asset_labels:
        ev_src = f"spdx_header:{name}" if (top_hdr_labels or all_hdr_labels) else f"license_clause:{name}"
        non_permissive = _resolve_resource_label_set(
            asset_labels,
            ev_src,
            restricted_gap="bundled_resource_license_restricted",
            conflict_gap="bundled_resource_license_conflict",
            unknown_gap="bundled_resource_license_unverified",
        )
        if non_permissive is not None:
            return non_permissive[0], non_permissive[1], False
        lbl = asset_labels[0]
        obs = ("preserve_license_and_notice",) if lbl in ATTRIBUTION_OR_NOTICE_LICENSES else ()
        res_lic = LicenseInfo(
            spdx_or_label=lbl,
            status=LicenseStatus.VERIFIED,
            evidence_sources=(ev_src,),
            obligations=obs,
        )
        if skill_license.status is LicenseStatus.VERIFIED and lbl == skill_license.spdx_or_label:
            return res_lic, (), False
        return res_lic, ("bundled_resource_requires_license_review",), False

    if skill_license.status is LicenseStatus.VERIFIED:
        return (
            LicenseInfo(
                spdx_or_label=skill_license.spdx_or_label,
                status=LicenseStatus.INHERITED_PACK,
                evidence_sources=("inherited_from_skill_root",),
                obligations=skill_license.obligations,
            ),
            ("bundled_resource_license_unverified",),
            False,
        )
    return skill_license, (), False


def _build_entry(
    skill_dir: Path,
    rel_posix: str,
    is_link: bool,
    root_spec: SourceRootSpec,
) -> InventoryEntry:
    norm_rel = _normalize_rel_for_portable_id(rel_posix)
    portable_id = f"{root_spec.alias}:{norm_rel}"
    files = _collect_bundle_files(skill_dir)

    skill_md_bytes = next(raw for name, raw, _ in files if name == "SKILL.md")
    fm = _parse_frontmatter(skill_md_bytes.decode("utf-8", errors="replace"))
    skill_name = fm.get("name") or Path(rel_posix).name
    version = fm.get("version")

    skill_license, skill_gaps = _detect_skill_license(skill_dir, root_spec, fm)

    payloads = [
        ImportResourcePayload(
            rel_path=name,
            raw_bytes=raw,
            license_info=skill_license,
            declared_executable=exec_flag,
        )
        for name, raw, exec_flag in files
    ]
    cmd_refs = detect_indirect_command_references(payloads)

    closure_digests: list[ResourceDigest] = []
    bundled: list[BundledResourceSpec] = []
    has_scripts = False
    has_executables = False
    notice_present = False
    extra_gaps: list[str] = []
    notice_names = LICENSE_FILENAMES | {"notice", "notice.txt", "notice.md", "copying.md"}
    for name, raw, exec_flag in files:
        insp = inspect_resource_inertly(
            name,
            raw,
            declared_executable=exec_flag,
            command_reference=(name in cmd_refs),
        )
        closure_digests.append(ResourceDigest(name=name, digest=insp.actual_sha256))
        if name == "SKILL.md":
            continue
        fname = Path(name).name.casefold()
        is_notice_candidate = (
            fname in (notice_names - LICENSE_FILENAMES)
            or "third_party" in fname
            or "third-party" in fname
        )
        res_license, res_gaps, res_notice = _classify_bundled_resource_license(
            name,
            raw,
            skill_license,
            is_license_file=(fname in LICENSE_FILENAMES),
            is_notice_candidate=is_notice_candidate,
        )
        extra_gaps.extend(res_gaps)
        if res_notice:
            notice_present = True
        if insp.is_script or insp.command_reference:
            has_scripts = True
        if insp.is_executable:
            has_executables = True
        bundled.append(
            BundledResourceSpec(
                rel_path=name,
                sha256=insp.actual_sha256,
                byte_size=insp.byte_size,
                license_info=res_license,
                is_script=insp.is_script,
                is_executable=insp.is_executable,
                command_reference=insp.command_reference,
            )
        )

    content_digest = compute_skill_bundle_digest(closure_digests)
    internal_right, redist_right, class_gaps = classify_license_rights(
        skill_license,
        [b.license_info for b in bundled],
        allow_internal_restricted=False,
    )

    gaps = list(dict.fromkeys([*skill_gaps, *class_gaps, *extra_gaps]))
    if has_scripts or has_executables:
        gaps.append("contains_scripts_requires_high_risk_approval")
    if "missing_full_license_text_file" in gaps and redist_right is RightClassification.ALLOWED:
        redist_right = RightClassification.CONDITIONAL

    all_verified_lics = skill_license.status is LicenseStatus.VERIFIED and all(
        b.license_info.status is LicenseStatus.VERIFIED for b in bundled
    )
    needs_decision = bool(
        internal_right is not RightClassification.ALLOWED
        or redist_right not in (RightClassification.ALLOWED, RightClassification.CONDITIONAL)
        or not all_verified_lics
        or has_scripts
        or has_executables
        or bool(gaps)
    )
    sp6_eligible = bool(
        not needs_decision
        and not has_scripts
        and not has_executables
        and all_verified_lics
        and internal_right is RightClassification.ALLOWED
        and (
            redist_right is RightClassification.ALLOWED
            or (redist_right is RightClassification.CONDITIONAL and notice_present)
        )
    )

    origin = (
        f"spec_s3:{root_spec.cross_reference_origin}"
        if root_spec.cross_reference_origin
        else f"local_catalog:{root_spec.alias}"
    )

    return InventoryEntry(
        entry_id=portable_id,
        catalog_kind=root_spec.catalog_kind,
        skill_name=skill_name,
        portable_source_id=portable_id,
        source_category=root_spec.source_category,
        source_origin=origin,
        version=version,
        content_digest=content_digest,
        skill_license=skill_license,
        bundled_resources=tuple(bundled),
        has_scripts=has_scripts,
        has_executables=has_executables,
        is_symlink_or_junction=is_link,
        internal_import_right=internal_right,
        redistribution_right=redist_right,
        missing_evidence_gaps=tuple(gaps),
        needs_decision=needs_decision,
        sp6_public_export_eligible=sp6_eligible,
    )


def _summarize_entries(entries: list[InventoryEntry]) -> dict[str, JsonValue]:
    by_root = Counter(e.portable_source_id.split(":", 1)[0] for e in entries)
    by_license = Counter(e.skill_license.spdx_or_label for e in entries)
    by_internal = Counter(e.internal_import_right.value for e in entries)
    by_redist = Counter(e.redistribution_right.value for e in entries)
    return {
        "total_entries": len(entries),
        "unique_content_digests": len({e.content_digest for e in entries}),
        "entries_with_bundled_resources": sum(1 for e in entries if e.bundled_resources),
        "entries_with_scripts_or_executables": sum(1 for e in entries if e.has_scripts or e.has_executables),
        "entries_via_symlink_or_junction": sum(1 for e in entries if e.is_symlink_or_junction),
        "entries_needing_decision": sum(1 for e in entries if e.needs_decision),
        "sp6_public_export_eligible_count": sum(1 for e in entries if e.sp6_public_export_eligible),
        "by_source_alias": dict(sorted(by_root.items())),
        "by_license": dict(sorted(by_license.items())),
        "by_internal_import_right": dict(sorted(by_internal.items())),
        "by_redistribution_right": dict(sorted(by_redist.items())),
    }


def _build_decisions_report(
    agency_entries: list[InventoryEntry],
    local_entries: list[InventoryEntry],
    generated_at: str,
) -> DecisionsNeededReport:
    decisions: list[DecisionNeededEntry] = []

    # Group agency-agents entries by source_alias (pack-level decisions for b37b5bb verification).
    agency_by_alias: dict[str, list[InventoryEntry]] = {}
    for entry in agency_entries:
        if entry.needs_decision:
            alias = entry.portable_source_id.split(":", 1)[0]
            agency_by_alias.setdefault(alias, []).append(entry)

    for alias, group in sorted(agency_by_alias.items()):
        sample = group[0]
        decisions.append(
            DecisionNeededEntry(
                decision_id=f"dec:{alias}:mit_upstream_verification",
                status=DecisionStatus.PROPOSED,
                catalog_kind=CatalogKind.AGENCY_AGENTS,
                scope_type="pack_batch",
                subject_name=alias,
                portable_source_ids=tuple(e.portable_source_id for e in group),
                affected_count=len(group),
                observed_license=sample.skill_license.spdx_or_label,
                license_status=sample.skill_license.status,
                internal_import_right=sample.internal_import_right,
                redistribution_right=sample.redistribution_right,
                gaps=sample.missing_evidence_gaps,
                has_scripts_or_executables=any(e.has_scripts or e.has_executables for e in group),
                proposed_action=(
                    "PROPOSED: Verify local pack snapshot against msitarzewski/agency-agents@b37b5bb (MIT) and "
                    "attach upstream MIT LICENSE file before enabling internal_import_right=allowed."
                ),
                sp6_contract_effect="Blocked from SP6 public export and internal import until pack license verified.",
            )
        )

    # Group local skills needing decisions by (license_label, license_status, gaps) or individual item
    local_groups: dict[tuple[str, str, tuple[str, ...]], list[InventoryEntry]] = {}
    for entry in local_entries:
        if not entry.needs_decision:
            continue
        key = (entry.skill_license.spdx_or_label, entry.skill_license.status.value, entry.missing_evidence_gaps)
        local_groups.setdefault(key, []).append(entry)

    for (lic_label, lic_status_val, gaps), group in sorted(local_groups.items()):
        sample = group[0]
        key_hash = hashlib.sha256(f"{lic_label}|{lic_status_val}|{'|'.join(gaps)}".encode()).hexdigest()[:8]
        has_scripts = any(e.has_scripts or e.has_executables for e in group)
        if sample.skill_license.status is LicenseStatus.CONFLICTING:
            action = "PROPOSED: Reconcile conflicting frontmatter vs LICENSE file before import or SP6 export."
        elif sample.skill_license.status is LicenseStatus.RESTRICTED:
            action = (
                "PROPOSED: Proprietary / Non-Commercial / copyleft item; keep internal-only or exclude; "
                "block SP6 public export."
            )
        elif "unrecognized_license_file_text" in gaps or "bundled_notice_requires_license_review" in gaps:
            action = (
                "PROPOSED: Unrecognized LICENSE or third-party NOTICE file text; verify license terms explicitly "
                "before internal import or SP6 export."
            )
        elif "bundled_resource_license_unverified" in gaps or "bundled_resource_license_inherited_unverified" in gaps:
            action = (
                "PROPOSED: Bundled scripts/assets lack per-resource license verification; attach SPDX headers or "
                "resource provenance and complete high-risk review before SP6 export."
            )
        elif "missing_full_license_text_file" in gaps:
            action = (
                "PROPOSED: Frontmatter declares permissive SPDX without full LICENSE file; "
                "pin upstream LICENSE text for SP6."
            )
        elif "missing_per_skill_license_declaration" in gaps:
            action = (
                "PROPOSED: Inherits enclosing pack/repo LICENSE; "
                "confirm per-skill authorship before SP6 public export."
            )
        elif "contains_scripts_requires_high_risk_approval" in gaps:
            action = (
                "PROPOSED: Contains inert scripts/executables; keep blocked from SP6 export unless approved via "
                "high-risk skill_activate."
            )
        else:
            action = "PROPOSED: Missing or unknown license; obtain explicit license/provenance evidence before import."
        sp6_effect = (
            "Blocked from SP6 public export until owner resolves decision."
            if not sample.sp6_public_export_eligible
            else f"Eligible only with {sample.skill_license.spdx_or_label} LICENSE/NOTICE preservation in SP6 manifest."
        )
        decisions.append(
            DecisionNeededEntry(
                decision_id=f"dec:local:{sample.skill_license.status.value}:{key_hash}",
                status=DecisionStatus.PROPOSED,
                catalog_kind=CatalogKind.LOCAL_SKILLS,
                scope_type="single_skill" if len(group) == 1 else "license_gap_group",
                subject_name=group[0].skill_name if len(group) == 1 else f"{lic_label} ({lic_status_val})",
                portable_source_ids=tuple(e.portable_source_id for e in group),
                affected_count=len(group),
                observed_license=lic_label,
                license_status=sample.skill_license.status,
                internal_import_right=sample.internal_import_right,
                redistribution_right=sample.redistribution_right,
                gaps=gaps,
                has_scripts_or_executables=has_scripts,
                proposed_action=action,
                sp6_contract_effect=sp6_effect,
            )
        )

    summary: dict[str, JsonValue] = {
        "total_decision_items": len(decisions),
        "total_affected_entries": sum(d.affected_count for d in decisions),
        "all_status_proposed": all(d.status is DecisionStatus.PROPOSED for d in decisions),
        "agency_pack_decisions": sum(1 for d in decisions if d.catalog_kind is CatalogKind.AGENCY_AGENTS),
        "local_skill_decisions": sum(1 for d in decisions if d.catalog_kind is CatalogKind.LOCAL_SKILLS),
    }
    return DecisionsNeededReport(
        schema_version=CATALOG_SCHEMA_VERSION,
        generated_at=generated_at,
        owner_approval_required=True,
        summary=summary,
        decisions=tuple(decisions),
    )


def scan_catalogs(
    roots: tuple[SourceRootSpec, ...] | None = None,
    *,
    generated_at: str | None = None,
) -> tuple[CatalogInventoryReport, CatalogInventoryReport, DecisionsNeededReport]:
    """Scan all configured read-only catalog roots and produce the three O6 reports."""
    ts = (
        datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        if generated_at is None
        else generated_at
    )
    active_roots = default_source_roots() if roots is None else roots

    agency_entries: list[InventoryEntry] = []
    local_entries: list[InventoryEntry] = []
    agency_sources_meta: list[JsonValue] = []
    local_sources_meta: list[JsonValue] = []

    for root_spec in active_roots:
        skill_dirs, walk_stats = _iter_skill_dirs(root_spec)
        built = [_build_entry(sdir, rel, is_link, root_spec) for sdir, rel, is_link in skill_dirs]
        meta_row: dict[str, JsonValue] = {
            "source_alias": root_spec.alias,
            "source_category": root_spec.source_category,
            "present": root_spec.path.exists(),
            "entry_count": len(built),
            "excluded_top_dirs": list[JsonValue](sorted(root_spec.excluded_top_dirs)),
            "walk_stats": dict(walk_stats),
        }
        if root_spec.cross_reference_origin is not None:
            meta_row["spec_cross_reference"] = root_spec.cross_reference_origin
        if root_spec.catalog_kind is CatalogKind.AGENCY_AGENTS:
            agency_entries.extend(built)
            agency_sources_meta.append(meta_row)
        else:
            local_entries.extend(built)
            local_sources_meta.append(meta_row)

    # Record cross-reference metadata for agency-agents MOVED.json reconciliation
    agency_reconciliation: dict[str, JsonValue] = {
        "spec_reference": "msitarzewski/agency-agents@b37b5bb (MIT)",
        "hermes_skills_agency_subfolder_excluded_from_local": True,
        "agency_tiktok_strategist_note": (
            "Kept in hermes/skills/agency-agents per MOVED.json and present in superbrain_agency_pack; "
            "excluded from local_skills to avoid double-counting."
        ),
    }

    agency_report = CatalogInventoryReport(
        schema_version=CATALOG_SCHEMA_VERSION,
        catalog_kind=CatalogKind.AGENCY_AGENTS,
        generated_at=ts,
        scan_metadata={
            "read_only_scan": True,
            "scripts_executed": False,
            "sources": agency_sources_meta,
            "reconciliation": agency_reconciliation,
        },
        summary=_summarize_entries(agency_entries),
        entries=tuple(agency_entries),
    )
    local_report = CatalogInventoryReport(
        schema_version=CATALOG_SCHEMA_VERSION,
        catalog_kind=CatalogKind.LOCAL_SKILLS,
        generated_at=ts,
        scan_metadata={
            "read_only_scan": True,
            "scripts_executed": False,
            "double_count_exclusions": ["hermes_skills:agency-agents", "hermes_skills:.archive"],
            "sources": local_sources_meta,
        },
        summary=_summarize_entries(local_entries),
        entries=tuple(local_entries),
    )
    decisions_report = _build_decisions_report(agency_entries, local_entries, ts)
    return agency_report, local_report, decisions_report


def write_inventory_reports(
    output_dir: Path,
    agency_report: CatalogInventoryReport,
    local_report: CatalogInventoryReport,
    decisions_report: DecisionsNeededReport,
) -> dict[str, str]:
    """Write the three inventory JSON files with deterministic formatting and return SHA-256 digests."""
    output_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        "inventory_agency_agents_v1.json": agency_report.to_dict(),
        "inventory_local_skills_v1.json": local_report.to_dict(),
        "inventory_decisions_needed_v1.json": decisions_report.to_dict(),
    }
    digests: dict[str, str] = {}
    for filename, payload in targets.items():
        raw = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        (output_dir / filename).write_bytes(raw)
        digests[filename] = digest_bytes(raw)
    return digests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate SP5 Stream B read-only license & resource inventories.")
    default_out = Path(__file__).resolve().parents[1] / "docs" / "notes" / "sp5-fixtures"
    parser.add_argument("--output-dir", type=Path, default=default_out)
    parser.add_argument("--generated-at", type=str, default=None)
    args = parser.parse_args(argv)
    agency, local, decisions = scan_catalogs(generated_at=args.generated_at)
    digests = write_inventory_reports(args.output_dir, agency, local, decisions)
    print(
        json.dumps(
            {
                "agency_total": agency.summary["total_entries"],
                "local_total": local.summary["total_entries"],
                "decision_groups": decisions.summary["total_decision_items"],
                "digests": digests,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
