"""Read-only SP5 Stream B catalog scanner producing agency-agents, local skills, and decision inventories.

Strictly read-only: never modifies scanned directories, never executes scripts, and never emits raw secrets,
transcripts, or host usernames/absolute user paths into portable inventory artifacts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from superbrain.core._kernel_base import ResourceDigest
from superbrain.core.canonical import digest_bytes, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.catalog import (
    BundledResourceSpec,
    CatalogInventoryReport,
    CatalogKind,
    DecisionNeededEntry,
    DecisionsNeededReport,
    DecisionStatus,
    InertResourceInspection,
    InventoryEntry,
    LicenseInfo,
    LicenseStatus,
    RightClassification,
    classify_license_rights,
    compute_skill_bundle_digest,
    detect_indirect_command_references,
    has_host_path_in_json,
    inspect_resource_inertly,
    is_restricted_license_label,
    normalize_bundle_rel_path,
)
from superbrain.domain.catalog._license_evidence import (
    MANIFEST_FILENAMES,
    UNRECOGNIZED_LABEL,
    contains_host_path,
    detect_body_restricted_labels,
    extract_license_file_labels,
    extract_manifest_license_values,
    extract_markdown_body_restricted_labels,
    extract_spdx_headers,
    has_frontmatter_see_license_pointer,
    is_license_filename,
    is_notice_candidate_name,
    make_bounded_license_info,
    parse_frontmatter,
    parse_frontmatter_license_values,
)
from superbrain.domain.catalog._markdown_fence import scan_markdown_fences
from superbrain.ports.catalog_import import (
    ATTRIBUTION_OR_NOTICE_LICENSES,
    CATALOG_SCHEMA_VERSION,
    PERMISSIVE_SPDX_LICENSES,
    ImportResourcePayload,
    parse_iso_utc,
)

SKIP_DIR_NAMES: frozenset[str] = frozenset(
    {".git", "node_modules", "__pycache__", ".venv", ".curator_backups", ".hub", ".locks"}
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


def _detect_skill_license(
    skill_dir: Path,
    root_spec: SourceRootSpec,
    frontmatter: dict[str, str],
    skill_md_text: str = "",
    *,
    bundle_files: Sequence[tuple[str, bytes, bool]] | None = None,
) -> tuple[LicenseInfo, tuple[str, ...]]:
    """Determine skill license strictly from observed files, SKILL.md SPDX/clauses, frontmatter, and spec cross-refs."""
    _ = frontmatter
    gaps: list[str] = []
    observations: list[tuple[str, str]] = []  # (source_tag, normalized_label)

    # 1. Local LICENSE* files inside skill_dir (prefer already-hashed bundle bytes to prevent TOCTOU drift).
    local_license_texts = False
    local_lic_items: list[tuple[str, bytes]] = (
        sorted(
            ((name, raw) for name, raw, _ in bundle_files if "/" not in name and is_license_filename(name)),
            key=lambda item: item[0].casefold(),
        )
        if bundle_files is not None
        else [
            (child.name, child.read_bytes())
            for child in sorted(skill_dir.iterdir(), key=lambda p: p.name.casefold())
            if child.is_file() and is_license_filename(child.name)
        ]
    )
    for fname, raw_lic in local_lic_items:
        is_md = Path(fname).suffix.lower() in {".md", ".markdown"}
        labels = extract_license_file_labels(raw_lic, is_notice=False, is_markdown=is_md)
        if not labels:
            gaps.append("unrecognized_license_file_text")
            observations.append((f"license_file_unrecognized:{fname}", UNRECOGNIZED_LABEL))
        else:
            local_license_texts = True
            for lbl in labels:
                if lbl == UNRECOGNIZED_LABEL:
                    gaps.append("unrecognized_license_file_text")
                    observations.append((f"license_file_unrecognized:{fname}", UNRECOGNIZED_LABEL))
                else:
                    observations.append((f"license_file:{fname}", lbl))

    # 2. Frontmatter license declaration(s) + non-fenced SKILL.md SPDX / copyleft body clauses
    for fm_lbl in parse_frontmatter_license_values(skill_md_text):
        if fm_lbl == UNRECOGNIZED_LABEL:
            gaps.append("unrecognized_license_file_text")
            observations.append(("skill_frontmatter_unrecognized", UNRECOGNIZED_LABEL))
        else:
            observations.append(("skill_frontmatter", fm_lbl))
    if skill_md_text:
        clauses = extract_markdown_body_restricted_labels(skill_md_text, include_acronyms=False)
        for clause in clauses:
            observations.append(("skill_md_clause", clause))
        has_rest_clause = any(is_restricted_license_label(c) for c in clauses)
        stripped_md = scan_markdown_fences(skill_md_text, strip_frontmatter=True).stripped_body
        for hdr in extract_spdx_headers(skill_md_text, is_markdown=True):
            if (
                hdr == UNRECOGNIZED_LABEL
                and has_rest_clause
                and "spdx-license-identifier:" not in stripped_md.casefold()
            ):
                continue
            if hdr == UNRECOGNIZED_LABEL:
                gaps.append("unrecognized_license_file_text")
                observations.append(("skill_md_spdx_unrecognized", UNRECOGNIZED_LABEL))
            else:
                observations.append(("skill_md_spdx", hdr))

    # 3. Local package/skill/plugin JSON inside skill_dir (prefer already-hashed bundle bytes)
    manifest_items: list[tuple[str, bytes]] = (
        sorted(
            ((name, raw) for name, raw, _ in bundle_files if name in MANIFEST_FILENAMES),
            key=lambda item: item[0],
        )
        if bundle_files is not None
        else [
            (manifest_rel, (skill_dir / manifest_rel).read_bytes())
            for manifest_rel in sorted(MANIFEST_FILENAMES)
            if (skill_dir / manifest_rel).is_file()
        ]
    )
    for manifest_rel, mraw in manifest_items:
        for ml in extract_manifest_license_values(mraw):
            if ml == UNRECOGNIZED_LABEL:
                gaps.append("unrecognized_license_file_text")
                observations.append((f"manifest_unrecognized:{manifest_rel}", UNRECOGNIZED_LABEL))
            else:
                observations.append((f"manifest:{manifest_rel}", ml))

    if has_frontmatter_see_license_pointer(skill_md_text) and not local_lic_items:
        gaps.append("missing_referenced_local_license_file")
        observations.append(("skill_frontmatter_missing_license_file", UNRECOGNIZED_LABEL))

    # 4. Agency-agents spec §3 cross-reference handling only when no explicit local evidence exists
    if root_spec.catalog_kind is CatalogKind.AGENCY_AGENTS and not observations:
        gaps.append("missing_local_license_file")
        gaps.append("upstream_commit_b37b5bb_not_locally_verified")
        ev = [f"spec_s3:{root_spec.cross_reference_origin}"]
        if root_spec.alias == "superbrain_agency_pack":
            gaps.append("enclosing_repo_apache2_vs_upstream_mit_unreconciled")
            ev.append("parent_repo_license:Apache-2.0")
        return (
            make_bounded_license_info(
                "MIT",
                LicenseStatus.CROSS_REFERENCED_UNVERIFIED,
                evidence_sources=tuple(ev),
            ),
            tuple(gaps),
        )

    # 5. Enclosing pack/repo LICENSE walking up (inspecting all LICENSE* files in the nearest matching directory)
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
                if child.is_file() and is_license_filename(child.name):
                    is_md = child.suffix.lower() in {".md", ".markdown"}
                    labels = extract_license_file_labels(child.read_bytes(), is_notice=False, is_markdown=is_md)
                    if not labels:
                        gaps.append("unrecognized_license_file_text")
                        inherited.append((f"enclosing_license_unrecognized:{child.name}", UNRECOGNIZED_LABEL))
                    else:
                        for lbl in labels:
                            if lbl == UNRECOGNIZED_LABEL:
                                gaps.append("unrecognized_license_file_text")
                                inherited.append((f"enclosing_license_unrecognized:{child.name}", UNRECOGNIZED_LABEL))
                            else:
                                inherited.append((f"enclosing_license:{child.name}", lbl))
            if inherited:
                break

    all_obs = observations if observations else inherited
    if not all_obs:
        gaps.append("skill_license_unknown_or_missing")
        if root_spec.alias == "repo_local_skills":
            gaps.append("repo_license_open_item_O1")
        return make_bounded_license_info("unknown", LicenseStatus.UNKNOWN), tuple(gaps)

    unique_labels = list(dict.fromkeys(lbl for _, lbl in all_obs))
    ev_sources = tuple(src for src, _ in all_obs)
    if UNRECOGNIZED_LABEL in unique_labels:
        named = [lbl for lbl in unique_labels if lbl != UNRECOGNIZED_LABEL]
        if not named:
            gaps.append("skill_license_unknown_or_missing")
            return (
                make_bounded_license_info("unknown", LicenseStatus.UNKNOWN, evidence_sources=ev_sources),
                tuple(gaps),
            )
        conflicts = tuple(
            f"{src}:{'unrecognized' if lbl == UNRECOGNIZED_LABEL else lbl}" for src, lbl in all_obs
        )
        gaps.append("skill_license_conflict")
        return (
            make_bounded_license_info(
                " / ".join([*named, "unrecognized"]),
                LicenseStatus.CONFLICTING,
                evidence_sources=ev_sources,
                conflicts=conflicts,
                label_suffix=" (conflict)",
            ),
            tuple(gaps),
        )
    if all(lbl != UNRECOGNIZED_LABEL and is_restricted_license_label(lbl) for lbl in unique_labels):
        chosen_restricted = _format_restricted_labels(unique_labels)
        gaps.append("restricted_or_proprietary_license")
        return (
            make_bounded_license_info(
                chosen_restricted,
                LicenseStatus.RESTRICTED,
                evidence_sources=ev_sources,
            ),
            tuple(gaps),
        )
    if len(unique_labels) > 1:
        conflicts = tuple(f"{src}:{lbl}" for src, lbl in all_obs)
        gaps.append("skill_license_conflict")
        return (
            make_bounded_license_info(
                " / ".join(unique_labels),
                LicenseStatus.CONFLICTING,
                evidence_sources=ev_sources,
                conflicts=conflicts,
                label_suffix=" (conflict)",
            ),
            tuple(gaps),
        )

    chosen = unique_labels[0]
    if is_restricted_license_label(chosen):
        gaps.append("restricted_or_proprietary_license")
        return (
            make_bounded_license_info(chosen, LicenseStatus.RESTRICTED, evidence_sources=ev_sources),
            tuple(gaps),
        )
    if chosen not in PERMISSIVE_SPDX_LICENSES:
        gaps.append("unrecognized_license_spdx")
        return (
            make_bounded_license_info(chosen, LicenseStatus.UNKNOWN, evidence_sources=ev_sources),
            tuple(gaps),
        )

    obligations: list[str] = []
    if chosen in ATTRIBUTION_OR_NOTICE_LICENSES:
        obligations.append("preserve_license_and_notice")

    if not observations and inherited:
        gaps.append("missing_per_skill_license_declaration")
        return (
            make_bounded_license_info(
                chosen,
                LicenseStatus.INHERITED_PACK,
                evidence_sources=ev_sources,
                obligations=tuple(obligations),
            ),
            tuple(gaps),
        )

    if not local_license_texts and chosen in PERMISSIVE_SPDX_LICENSES:
        gaps.append("missing_full_license_text_file")
        obligations.append("verify_copyright_and_license_text_for_sp6")

    return (
        make_bounded_license_info(
            chosen,
            LicenseStatus.VERIFIED,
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
    cleaned = [lbl if lbl != UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
    if any(is_restricted_license_label(lbl) for lbl in labels):
        return (
            make_bounded_license_info(
                _format_restricted_labels(labels),
                LicenseStatus.RESTRICTED,
                evidence_sources=(ev_src,),
            ),
            (restricted_gap,),
        )
    if len(labels) > 1 or UNRECOGNIZED_LABEL in labels:
        return (
            make_bounded_license_info(
                " / ".join(cleaned),
                LicenseStatus.CONFLICTING,
                evidence_sources=(ev_src,),
                conflicts=tuple(f"{ev_src}:{lbl}" for lbl in cleaned),
                label_suffix=" (conflict)",
            ),
            (conflict_gap,),
        )
    if labels[0] not in PERMISSIVE_SPDX_LICENSES:
        return (
            make_bounded_license_info(labels[0], LicenseStatus.UNKNOWN, evidence_sources=(ev_src,)),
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
    declared_non_notice_labels: frozenset[str] = frozenset(),
) -> tuple[LicenseInfo, tuple[str, ...], bool]:
    """Evaluate a bundled file's own license evidence fail-closed without overwriting explicit declarations."""
    is_md = Path(name).suffix.lower() in {".md", ".markdown"}
    if is_license_file:
        labels = extract_license_file_labels(raw, is_notice=False, is_markdown=is_md)
        if not labels:
            return (
                make_bounded_license_info(
                    "unknown",
                    LicenseStatus.UNKNOWN,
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
            make_bounded_license_info(
                lbl,
                LicenseStatus.VERIFIED,
                evidence_sources=(f"resource_file:{name}",),
                obligations=obs,
            ),
            (),
            len(raw.strip()) > 0,
        )

    if is_notice_candidate:
        labels = extract_license_file_labels(raw, is_notice=True, is_markdown=is_md)
        if any(is_restricted_license_label(lbl) for lbl in labels):
            return (
                make_bounded_license_info(
                    _format_restricted_labels(labels),
                    LicenseStatus.RESTRICTED,
                    evidence_sources=(f"notice_file:{name}",),
                ),
                ("bundled_notice_requires_license_review",),
                False,
            )
        allowed_notice_targets = set(declared_non_notice_labels)
        if skill_license.status is LicenseStatus.VERIFIED and skill_license.spdx_or_label in PERMISSIVE_SPDX_LICENSES:
            allowed_notice_targets.add(skill_license.spdx_or_label)
        if (
            len(labels) == 1
            and labels[0] in PERMISSIVE_SPDX_LICENSES
            and labels[0] in allowed_notice_targets
        ):
            return (
                make_bounded_license_info(
                    labels[0],
                    LicenseStatus.VERIFIED,
                    evidence_sources=(f"notice_file:{name}",),
                ),
                (),
                len(raw.strip()) > 0,
            )
        if len(labels) > 1 or (len(labels) == 1 and labels[0] in PERMISSIVE_SPDX_LICENSES):
            cleaned = [lbl if lbl != UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
            return (
                make_bounded_license_info(
                    " / ".join(cleaned),
                    LicenseStatus.CONFLICTING,
                    evidence_sources=(f"notice_file:{name}",),
                    conflicts=tuple(f"notice_file:{name}:{lbl}" for lbl in cleaned),
                    label_suffix=" (conflict)",
                ),
                ("bundled_notice_requires_license_review",),
                False,
            )
        if len(labels) == 1 and labels[0] != UNRECOGNIZED_LABEL:
            return (
                make_bounded_license_info(
                    labels[0],
                    LicenseStatus.UNKNOWN,
                    evidence_sources=(f"notice_file:{name}",),
                ),
                ("bundled_notice_requires_license_review",),
                False,
            )
        return (
            make_bounded_license_info(
                "unknown",
                LicenseStatus.UNKNOWN,
                evidence_sources=(f"notice_file_unverified:{name}",),
            ),
            ("bundled_notice_requires_license_review",),
            False,
        )

    text = raw.decode("utf-8", errors="replace")
    is_md = Path(name).suffix.lower() in {".md", ".markdown"}
    hdr_labels = extract_spdx_headers(text, is_markdown=is_md)
    body_restricted = (
        extract_markdown_body_restricted_labels(text, include_acronyms=False)
        if is_md
        else detect_body_restricted_labels(text.casefold(), include_acronyms=False)
    )
    asset_labels = tuple(dict.fromkeys([*hdr_labels, *body_restricted]))
    if asset_labels:
        ev_src = f"spdx_header:{name}" if hdr_labels else f"license_clause:{name}"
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
        res_lic = make_bounded_license_info(
            lbl,
            LicenseStatus.VERIFIED,
            evidence_sources=(ev_src,),
            obligations=obs,
        )
        return res_lic, (), False

    if skill_license.status is LicenseStatus.VERIFIED:
        return (
            make_bounded_license_info(
                skill_license.spdx_or_label,
                LicenseStatus.INHERITED_PACK,
                evidence_sources=("inherited_from_skill_root",),
                obligations=skill_license.obligations,
            ),
            ("bundled_resource_license_unverified",),
            False,
        )
    return skill_license, (), False


def _sanitize_external_name(raw_name: str | None, fallback_rel: str) -> str:
    if raw_name and not contains_host_path(raw_name):
        return raw_name
    leaf = Path(fallback_rel).name
    if leaf and not contains_host_path(leaf):
        return leaf
    return f"skill_{hashlib.sha256(fallback_rel.encode('utf-8')).hexdigest()[:12]}"


def _build_entry(
    skill_dir: Path,
    rel_posix: str,
    is_link: bool,
    root_spec: SourceRootSpec,
) -> InventoryEntry:
    norm_rel = _normalize_rel_for_portable_id(rel_posix)
    if contains_host_path(norm_rel):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "host path prohibited in portable_source_id")
    portable_id = f"{root_spec.alias}:{norm_rel}"
    files = _collect_bundle_files(skill_dir)

    skill_md_bytes = next(raw for name, raw, _ in files if name == "SKILL.md")
    skill_md_text = skill_md_bytes.decode("utf-8", errors="replace")
    fm = parse_frontmatter(skill_md_text)
    skill_name = _sanitize_external_name(fm.get("name"), norm_rel)
    raw_version = fm.get("version")
    version = None if (raw_version is None or contains_host_path(raw_version)) else raw_version

    skill_license, skill_gaps = _detect_skill_license(
        skill_dir, root_spec, fm, skill_md_text=skill_md_text, bundle_files=files
    )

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
    bundled_map: dict[str, BundledResourceSpec] = {}
    has_scripts = False
    has_executables = False
    verified_notice_labels: set[str] = set()
    declared_non_notice_labels: set[str] = set()
    if skill_license.status in (LicenseStatus.VERIFIED, LicenseStatus.INHERITED_PACK) and (
        skill_license.spdx_or_label in PERMISSIVE_SPDX_LICENSES
    ):
        declared_non_notice_labels.add(skill_license.spdx_or_label)
    notice_queue: list[tuple[str, bytes, InertResourceInspection]] = []
    differing_verified_assets: set[str] = set()
    extra_gaps: list[str] = []
    for name, raw, exec_flag in files:
        insp = inspect_resource_inertly(
            name,
            raw,
            declared_executable=exec_flag,
            command_reference=(name in cmd_refs),
        )
        closure_digests.append(ResourceDigest(name=name, digest=insp.actual_sha256))
        if insp.is_script or insp.command_reference:
            has_scripts = True
        if insp.is_executable:
            has_executables = True
        if name == "SKILL.md":
            continue
        is_lic_file = is_license_filename(name)
        is_not_cand = (not is_lic_file) and is_notice_candidate_name(name)
        if is_not_cand:
            notice_queue.append((name, raw, insp))
            continue
        res_license, res_gaps, res_notice = _classify_bundled_resource_license(
            name,
            raw,
            skill_license,
            is_license_file=is_lic_file,
            is_notice_candidate=False,
        )
        extra_gaps.extend(res_gaps)
        if res_license.status in (LicenseStatus.VERIFIED, LicenseStatus.INHERITED_PACK) and (
            res_license.spdx_or_label in PERMISSIVE_SPDX_LICENSES
        ):
            declared_non_notice_labels.add(res_license.spdx_or_label)
        if res_license.status is LicenseStatus.VERIFIED and not is_lic_file and (
            res_license.spdx_or_label != skill_license.spdx_or_label
        ):
            differing_verified_assets.add(res_license.spdx_or_label)
        if res_notice:
            verified_notice_labels.add(res_license.spdx_or_label)
        bundled_map[name] = BundledResourceSpec(
            rel_path=name,
            sha256=insp.actual_sha256,
            byte_size=insp.byte_size,
            license_info=res_license,
            is_script=insp.is_script,
            is_executable=insp.is_executable,
            command_reference=insp.command_reference,
        )
    frozen_non_notice = frozenset(declared_non_notice_labels)
    for name, raw, insp in notice_queue:
        res_license, res_gaps, res_notice = _classify_bundled_resource_license(
            name,
            raw,
            skill_license,
            is_license_file=False,
            is_notice_candidate=True,
            declared_non_notice_labels=frozen_non_notice,
        )
        extra_gaps.extend(res_gaps)
        if res_notice:
            verified_notice_labels.add(res_license.spdx_or_label)
        bundled_map[name] = BundledResourceSpec(
            rel_path=name,
            sha256=insp.actual_sha256,
            byte_size=insp.byte_size,
            license_info=res_license,
            is_script=insp.is_script,
            is_executable=insp.is_executable,
            command_reference=insp.command_reference,
        )
    for diff_lbl in sorted(differing_verified_assets):
        if skill_license.status is not LicenseStatus.VERIFIED or (
            diff_lbl in ATTRIBUTION_OR_NOTICE_LICENSES and diff_lbl not in verified_notice_labels
        ):
            extra_gaps.append("bundled_resource_requires_license_review")
            break
    bundled = [bundled_map[name] for name, _, _ in files if name != "SKILL.md"]

    if skill_license.status is LicenseStatus.VERIFIED and skill_license.spdx_or_label in verified_notice_labels:
        skill_gaps = tuple(g for g in skill_gaps if g != "missing_full_license_text_file")
        if "verify_copyright_and_license_text_for_sp6" in skill_license.obligations:
            kept_obs = tuple(o for o in skill_license.obligations if o != "verify_copyright_and_license_text_for_sp6")
            skill_license = make_bounded_license_info(
                skill_license.spdx_or_label,
                skill_license.status,
                evidence_sources=skill_license.evidence_sources,
                obligations=kept_obs,
                conflicts=skill_license.conflicts,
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

    required_notice_labels = {
        lic.spdx_or_label
        for lic in (skill_license, *(b.license_info for b in bundled))
        if lic.spdx_or_label in ATTRIBUTION_OR_NOTICE_LICENSES
    }
    notice_satisfied = required_notice_labels <= verified_notice_labels

    all_verified_lics = skill_license.status is LicenseStatus.VERIFIED and all(
        b.license_info.status is LicenseStatus.VERIFIED for b in bundled
    )
    needs_decision = bool(
        internal_right is not RightClassification.ALLOWED
        or redist_right not in (RightClassification.ALLOWED, RightClassification.CONDITIONAL)
        or not all_verified_lics
        or has_scripts
        or has_executables
        or (redist_right is RightClassification.CONDITIONAL and not notice_satisfied)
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
            or (redist_right is RightClassification.CONDITIONAL and notice_satisfied)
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
    agency_dig = digest_bytes(_serialize_report_bytes(agency_report))
    local_dig = digest_bytes(_serialize_report_bytes(local_report))
    dec_summary = dict(decisions_report.summary)
    dec_summary["source_report_digests"] = {
        "inventory_agency_agents_v1.json": agency_dig,
        "inventory_local_skills_v1.json": local_dig,
    }
    decisions_report = DecisionsNeededReport(
        schema_version=decisions_report.schema_version,
        generated_at=decisions_report.generated_at,
        owner_approval_required=decisions_report.owner_approval_required,
        summary=dec_summary,
        decisions=decisions_report.decisions,
    )
    return agency_report, local_report, decisions_report


def _format_restricted_labels(labels: Sequence[str]) -> str:
    cleaned = [lbl if lbl != UNRECOGNIZED_LABEL else "unrecognized" for lbl in labels]
    sorted_rest = sorted(set(cleaned), key=lambda s: (len(s), s))
    longest = sorted_rest[-1]
    return (
        longest
        if all(lbl.casefold() in longest.casefold() for lbl in sorted_rest)
        else " / ".join(sorted(set(cleaned)))
    )


MAX_INVENTORY_REPORT_BYTES = 32 * 1024 * 1024
_PUBLISH_LOCKS_GUARD = threading.Lock()
_PUBLISH_LOCKS: dict[str, threading.Lock] = {}


def _serialize_report_bytes(report: CatalogInventoryReport | DecisionsNeededReport) -> bytes:
    payload = report.to_dict()
    if has_host_path_in_json(payload):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "host path prohibited in serialized report")
    try:
        serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    except ValueError as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "non-standard float prohibited in serialized report") from exc
    return (serialized + "\n").encode("utf-8")


_WIN_GENERIC_RW = 0x80000000 | 0x40000000
_WIN_OPEN_ALWAYS = 4
_WIN_LOCK_FLAGS = 0x00000080 | 0x04000000  # FILE_ATTRIBUTE_NORMAL | FILE_FLAG_DELETE_ON_CLOSE
_WIN_ERR_ACCESS_DENIED = 5
_WIN_ERR_SHARING_VIOLATION = 32


def _strict_json_equal(a: object, b: object) -> bool:
    """Compare JSON-like structures without conflating bool and int (e.g. True == 1)."""
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_strict_json_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_strict_json_equal(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and a == b


@contextmanager
def _inventory_publish_lock(resolved_dir: Path) -> Iterator[None]:
    """Serialize inventory writes and verified reads per resolved output directory across threads and processes."""
    key = str(resolved_dir).casefold()
    with _PUBLISH_LOCKS_GUARD:
        tlock = _PUBLISH_LOCKS.get(key)
        if tlock is None:
            tlock = threading.Lock()
            _PUBLISH_LOCKS[key] = tlock
    lock_file = resolved_dir / ".inventory_sp5_catalog.lock"
    with tlock:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.LPVOID,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.HANDLE,
            ]
            k32.CreateFileW.restype = wintypes.HANDLE
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            invalid_handle = ctypes.c_void_p(-1).value
            win_path = str(lock_file)
            if len(win_path) >= 248 and not win_path.startswith("\\\\?\\"):
                win_path = (
                    ("\\\\?\\UNC\\" + win_path[2:]) if win_path.startswith("\\\\") else ("\\\\?\\" + win_path)
                )
            access_denied = 0
            while True:
                win_handle = k32.CreateFileW(
                    win_path,
                    _WIN_GENERIC_RW,
                    0,
                    None,
                    _WIN_OPEN_ALWAYS,
                    _WIN_LOCK_FLAGS,
                    None,
                )
                if win_handle != invalid_handle:
                    break
                err = ctypes.get_last_error()
                if err == _WIN_ERR_SHARING_VIOLATION:
                    access_denied = 0
                    time.sleep(0.005)
                elif err == _WIN_ERR_ACCESS_DENIED and access_denied < 200:
                    access_denied += 1
                    time.sleep(0.005)
                else:
                    raise ctypes.WinError(err)
            try:
                yield
            finally:
                k32.CloseHandle(win_handle)
        else:
            import fcntl  # type: ignore[import-not-found,unused-ignore]

            while True:
                handle = lock_file.open("a+b")
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    if lock_file.exists() and os.fstat(handle.fileno()).st_ino == os.stat(lock_file).st_ino:
                        break
                except OSError:
                    pass
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
            try:
                yield
            finally:
                try:
                    lock_file.unlink(missing_ok=True)
                except OSError:
                    pass
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()


def _validate_coherent_reports(
    agency_report: CatalogInventoryReport,
    local_report: CatalogInventoryReport,
    decisions_report: DecisionsNeededReport,
) -> tuple[bytes, bytes, bytes, str, str, str]:
    if agency_report.catalog_kind is not CatalogKind.AGENCY_AGENTS:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "agency_report catalog_kind must be agency_agents")
    if local_report.catalog_kind is not CatalogKind.LOCAL_SKILLS:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "local_report catalog_kind must be local_skills")
    if any(e.catalog_kind is not CatalogKind.AGENCY_AGENTS for e in agency_report.entries):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "agency_report contains entry with mismatched catalog_kind")
    if any(e.catalog_kind is not CatalogKind.LOCAL_SKILLS for e in local_report.entries):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "local_report contains entry with mismatched catalog_kind")
    if not _strict_json_equal(dict(agency_report.summary), _summarize_entries(list(agency_report.entries))):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "agency_report summary diverges from entries")
    if not _strict_json_equal(dict(local_report.summary), _summarize_entries(list(local_report.entries))):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "local_report summary diverges from entries")
    gens = (agency_report.generated_at, local_report.generated_at, decisions_report.generated_at)
    if len(set(gens)) != 1:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "inventory reports have mismatched generated_at timestamps")
    for ts in gens:
        parse_iso_utc(ts)
    expected_decisions = _build_decisions_report(
        list(agency_report.entries), list(local_report.entries), decisions_report.generated_at
    )
    if (
        decisions_report.schema_version != expected_decisions.schema_version
        or decisions_report.owner_approval_required != expected_decisions.owner_approval_required
        or decisions_report.decisions != expected_decisions.decisions
    ):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE,
            "decisions_report does not match agency and local inventory reports",
        )
    expected_dec_keys = set(expected_decisions.summary.keys())
    actual_dec_keys = set(decisions_report.summary.keys())
    if actual_dec_keys not in (expected_dec_keys, expected_dec_keys | {"source_report_digests"}):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "decisions_report summary keys diverge from expected schema")
    if any(
        not _strict_json_equal(decisions_report.summary.get(k), exp_val)
        for k, exp_val in expected_decisions.summary.items()
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "decisions_report summary counts diverge from inventories")

    agency_raw = _serialize_report_bytes(agency_report)
    local_raw = _serialize_report_bytes(local_report)
    agency_dig = digest_bytes(agency_raw)
    local_dig = digest_bytes(local_raw)
    expected_linked: dict[str, JsonValue] = {
        "inventory_agency_agents_v1.json": agency_dig,
        "inventory_local_skills_v1.json": local_dig,
    }
    if "source_report_digests" in decisions_report.summary and not _strict_json_equal(
        decisions_report.summary["source_report_digests"], expected_linked
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "decisions_report source_report_digests mismatch")
    linked_summary: dict[str, JsonValue] = {
        **dict(expected_decisions.summary),
        "source_report_digests": expected_linked,
    }
    linked_decisions = DecisionsNeededReport(
        schema_version=decisions_report.schema_version,
        generated_at=decisions_report.generated_at,
        owner_approval_required=decisions_report.owner_approval_required,
        summary=linked_summary,
        decisions=decisions_report.decisions,
    )
    decisions_raw = _serialize_report_bytes(linked_decisions)
    decisions_dig = digest_bytes(decisions_raw)
    for fname, raw_payload in (
        ("inventory_agency_agents_v1.json", agency_raw),
        ("inventory_local_skills_v1.json", local_raw),
        ("inventory_decisions_needed_v1.json", decisions_raw),
    ):
        if len(raw_payload) > MAX_INVENTORY_REPORT_BYTES:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"oversized inventory report: {fname}")
    return agency_raw, local_raw, decisions_raw, agency_dig, local_dig, decisions_dig


def write_inventory_reports(
    output_dir: Path,
    agency_report: CatalogInventoryReport,
    local_report: CatalogInventoryReport,
    decisions_report: DecisionsNeededReport,
) -> dict[str, str]:
    """Stage and swap the three inventory JSON reports via os.replace with linked digests."""
    agency_raw, local_raw, decisions_raw, agency_dig, local_dig, decisions_dig = _validate_coherent_reports(
        agency_report, local_report, decisions_report
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    resolved_dir = output_dir.resolve()
    payloads = (
        ("inventory_agency_agents_v1.json", agency_raw),
        ("inventory_local_skills_v1.json", local_raw),
        ("inventory_decisions_needed_v1.json", decisions_raw),
    )
    with _inventory_publish_lock(resolved_dir):
        staged: list[tuple[Path, Path]] = []
        try:
            for filename, raw in payloads:
                fd, tmp_name = tempfile.mkstemp(prefix=f".{filename}.", suffix=".tmp", dir=str(resolved_dir))
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "wb") as handle:
                        handle.write(raw)
                        handle.flush()
                        os.fsync(handle.fileno())
                except BaseException:
                    tmp_path.unlink(missing_ok=True)
                    raise
                staged.append((tmp_path, resolved_dir / filename))
            for tmp_path, dest_path in staged:
                os.replace(tmp_path, dest_path)
        finally:
            for tmp_path, _ in staged:
                tmp_path.unlink(missing_ok=True)
    return {
        "inventory_agency_agents_v1.json": agency_dig,
        "inventory_local_skills_v1.json": local_dig,
        "inventory_decisions_needed_v1.json": decisions_dig,
    }


_BUNDLED_RESOURCE_KEYS = frozenset(
    {"rel_path", "sha256", "byte_size", "license_info", "is_script", "is_executable", "command_reference"}
)
_INVENTORY_ENTRY_KEYS = frozenset(
    {
        "entry_id", "catalog_kind", "skill_name", "portable_source_id", "source_category", "source_origin",
        "version", "content_digest", "skill_license", "bundled_resources", "has_scripts", "has_executables",
        "is_symlink_or_junction", "internal_import_right", "redistribution_right", "missing_evidence_gaps",
        "needs_decision", "sp6_public_export_eligible",
    }
)


def _parse_inventory_entry_from_dict(
    raw: object, *, expected_catalog_kind: CatalogKind, report_name: str
) -> InventoryEntry:
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid inventory entry object in {report_name}")
    row = cast(Mapping[str, object], raw)
    try:
        if set(row) != _INVENTORY_ENTRY_KEYS:
            raise ValueError("unexpected or missing keys in inventory entry")
        bundled_raw = row["bundled_resources"]
        if not isinstance(bundled_raw, list):
            raise ValueError("bundled_resources must be list")
        bundled: list[BundledResourceSpec] = []
        for item in bundled_raw:
            if not isinstance(item, Mapping):
                raise ValueError("bundled resource must be object")
            b_row = cast(Mapping[str, JsonValue], item)
            if set(b_row) != _BUNDLED_RESOURCE_KEYS:
                raise ValueError("unexpected or missing keys in bundled resource")
            bundled.append(
                BundledResourceSpec(
                    rel_path=cast(str, b_row["rel_path"]),
                    sha256=cast(str, b_row["sha256"]),
                    byte_size=cast(int, b_row["byte_size"]),
                    license_info=LicenseInfo.from_dict(cast(Mapping[str, JsonValue], b_row["license_info"])),
                    is_script=cast(bool, b_row["is_script"]),
                    is_executable=cast(bool, b_row["is_executable"]),
                    command_reference=cast(bool, b_row["command_reference"]),
                )
            )
        gaps_raw = row["missing_evidence_gaps"]
        if not isinstance(gaps_raw, list):
            raise ValueError("missing_evidence_gaps must be list")
        entry = InventoryEntry(
            entry_id=cast(str, row["entry_id"]),
            catalog_kind=CatalogKind(cast(str, row["catalog_kind"])),
            skill_name=cast(str, row["skill_name"]),
            portable_source_id=cast(str, row["portable_source_id"]),
            source_category=cast(str, row["source_category"]),
            source_origin=cast(str, row["source_origin"]),
            version=cast(str | None, row["version"]),
            content_digest=cast(str, row["content_digest"]),
            skill_license=LicenseInfo.from_dict(cast(Mapping[str, JsonValue], row["skill_license"])),
            bundled_resources=tuple(bundled),
            has_scripts=cast(bool, row["has_scripts"]),
            has_executables=cast(bool, row["has_executables"]),
            is_symlink_or_junction=cast(bool, row["is_symlink_or_junction"]),
            internal_import_right=RightClassification(cast(str, row["internal_import_right"])),
            redistribution_right=RightClassification(cast(str, row["redistribution_right"])),
            missing_evidence_gaps=tuple(cast(list[str], gaps_raw)),
            needs_decision=cast(bool, row["needs_decision"]),
            sp6_public_export_eligible=cast(bool, row["sp6_public_export_eligible"]),
        )
        if entry.catalog_kind is not expected_catalog_kind:
            raise BrainError(ErrorCode.INVALID_INPUT, "entry catalog_kind mismatch")
        return entry
    except BrainError as exc:
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, f"malformed inventory entry payload in {report_name}: {exc}"
        ) from None
    except (KeyError, TypeError, ValueError):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, f"malformed inventory entry payload in {report_name}: invalid entry field"
        ) from None


_INVENTORY_REPORT_KEYS = frozenset(
    {"schema_version", "catalog_kind", "generated_at", "scan_metadata", "summary", "entries"}
)


def _reject_json_constant(token: str) -> object:
    raise ValueError(f"non-standard JSON constant: {token}")


def _make_no_duplicate_pairs_hook(report_name: str) -> Callable[[list[tuple[str, object]]], dict[str, object]]:
    def _hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        out: dict[str, object] = {}
        for k, v in pairs:
            if k in out:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"duplicate JSON key in {report_name}")
            out[k] = v
        return out

    return _hook


def _read_bounded_regular_file(path: Path, *, max_bytes: int, report_name: str) -> bytes:
    """Open ``path`` once without blocking on FIFOs, check fstat(fd), and read <= max_bytes + 1 raw bytes."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except (FileNotFoundError, IsADirectoryError):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"missing inventory report: {report_name}") from None
    except OSError as exc:
        if sys.platform == "win32" and isinstance(exc, PermissionError):
            try:
                is_dir = path.is_dir()
            except OSError:
                is_dir = False
            if is_dir:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"missing inventory report: {report_name}") from None
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"corrupt or truncated inventory report: {report_name}") from None
    try:
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"missing inventory report: {report_name}")
        if not stat.S_ISREG(st.st_mode):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"corrupt or truncated inventory report: {report_name}")
        chunks: list[bytes] = []
        total = 0
        cap_plus_one = max_bytes + 1
        while total < cap_plus_one:
            chunk = os.read(fd, cap_plus_one - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except BrainError:
        raise
    except OSError:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"corrupt or truncated inventory report: {report_name}") from None
    finally:
        os.close(fd)
    if total > max_bytes:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"oversized inventory report: {report_name}")
    return b"".join(chunks)


def load_verified_inventory_generation(
    output_dir: Path,
) -> tuple[dict[str, object], dict[str, object], dict[str, object], dict[str, str]]:
    """Read and verify all three inventory JSON files atomically, failing closed on corruption or skew."""
    names = (
        "inventory_agency_agents_v1.json",
        "inventory_local_skills_v1.json",
        "inventory_decisions_needed_v1.json",
    )
    expected_kinds = {
        "inventory_agency_agents_v1.json": CatalogKind.AGENCY_AGENTS.value,
        "inventory_local_skills_v1.json": CatalogKind.LOCAL_SKILLS.value,
    }
    if not output_dir.is_dir():
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"missing inventory directory: {output_dir}")
    resolved_dir = output_dir.resolve()
    digests: dict[str, str] = {}
    parsed: dict[str, dict[str, object]] = {}
    gen_timestamps: list[str] = []
    with _inventory_publish_lock(resolved_dir):
        for name in names:
            path = resolved_dir / name
            raw = _read_bounded_regular_file(path, max_bytes=MAX_INVENTORY_REPORT_BYTES, report_name=name)
            try:
                doc = json.loads(
                    raw.decode("utf-8"),
                    object_pairs_hook=_make_no_duplicate_pairs_hook(name),
                    parse_constant=_reject_json_constant,
                )
            except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
                raise BrainError(
                    ErrorCode.INTEGRITY_FAILURE, f"corrupt or truncated inventory report: {name}"
                ) from None
            if not isinstance(doc, dict):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid inventory object: {name}")
            if type(doc.get("schema_version")) is not int or doc.get("schema_version") != CATALOG_SCHEMA_VERSION:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"unsupported inventory schema_version: {name}")
            if name in expected_kinds and set(doc) != _INVENTORY_REPORT_KEYS:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"unexpected inventory report keys in {name}")
            if name in expected_kinds and doc.get("catalog_kind") != expected_kinds[name]:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"unexpected catalog_kind in {name}")
            if name in expected_kinds:
                scan_meta = doc.get("scan_metadata")
                if not isinstance(scan_meta, dict) or has_host_path_in_json(scan_meta):
                    raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid or unsafe scan_metadata in {name}")
                try:
                    validate_json(scan_meta)
                except BrainError as exc:
                    raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid or unsafe scan_metadata in {name}") from exc
            gen_val = doc.get("generated_at")
            if not isinstance(gen_val, str):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid generated_at type in {name}")
            try:
                parse_iso_utc(gen_val)
            except BrainError as exc:
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"invalid generated_at timestamp in {name}") from exc
            gen_timestamps.append(gen_val)
            digests[name] = digest_bytes(raw)
            parsed[name] = doc

    if len(set(gen_timestamps)) != 1:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "inconsistent generated_at across inventory reports")
    agency_doc = parsed["inventory_agency_agents_v1.json"]
    local_doc = parsed["inventory_local_skills_v1.json"]
    dec_doc = parsed["inventory_decisions_needed_v1.json"]
    expected_linked: dict[str, JsonValue] = {
        "inventory_agency_agents_v1.json": digests["inventory_agency_agents_v1.json"],
        "inventory_local_skills_v1.json": digests["inventory_local_skills_v1.json"],
    }
    raw_ag_entries = agency_doc.get("entries")
    if not isinstance(raw_ag_entries, list):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, "invalid inventory entries list in inventory_agency_agents_v1.json"
        )
    raw_loc_entries = local_doc.get("entries")
    if not isinstance(raw_loc_entries, list):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, "invalid inventory entries list in inventory_local_skills_v1.json"
        )
    agency_entries = [
        _parse_inventory_entry_from_dict(
            item,
            expected_catalog_kind=CatalogKind.AGENCY_AGENTS,
            report_name="inventory_agency_agents_v1.json",
        )
        for item in raw_ag_entries
    ]
    local_entries = [
        _parse_inventory_entry_from_dict(
            item,
            expected_catalog_kind=CatalogKind.LOCAL_SKILLS,
            report_name="inventory_local_skills_v1.json",
        )
        for item in raw_loc_entries
    ]
    if not _strict_json_equal(agency_doc.get("summary"), _summarize_entries(agency_entries)):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, "summary diverges from entries in inventory_agency_agents_v1.json"
        )
    if not _strict_json_equal(local_doc.get("summary"), _summarize_entries(local_entries)):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "summary diverges from entries in inventory_local_skills_v1.json")
    expected_dec = _build_decisions_report(agency_entries, local_entries, gen_timestamps[0]).to_dict()
    cast(dict[str, JsonValue], expected_dec["summary"])["source_report_digests"] = expected_linked
    if not _strict_json_equal(dec_doc, expected_dec):
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE,
            "decisions report fails derivation or schema verification in inventory_decisions_needed_v1.json",
        )
    return agency_doc, local_doc, dec_doc, digests


def verify_inventory_generation(output_dir: Path) -> dict[str, str]:
    """Verify the three published inventory JSON reports exist, parse cleanly, and match one coherent generation."""
    return load_verified_inventory_generation(output_dir)[3]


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
