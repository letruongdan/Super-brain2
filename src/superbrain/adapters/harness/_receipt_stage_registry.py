"""Shared mutable stage-dir registries, alias maps, and atomic rollback helpers for O9 stage cleanup."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Literal

from superbrain.adapters.harness._receipt_stage_ops import (
    _norm_stage_path,
    _safe_stat_dir_phys,
    _try_canonical_stage_path,
)
from superbrain.ports.os import PhysicalObjectId

_STAGE_LOCK = threading.RLock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()
_LIVE_O9_STAGE_DIR_IDS: dict[Path, tuple[PhysicalObjectId, PhysicalObjectId, PhysicalObjectId]] = {}
_LIVE_O9_POSIX_SLOTS: dict[Path, tuple[Path, PhysicalObjectId, str]] = {}
_LIVE_O9_STAGED_FILES: dict[Path, dict[str, PhysicalObjectId]] = {}
_PENDING_POSIX_CLEANUP: dict[str, tuple[Path, PhysicalObjectId, str, dict[str, PhysicalObjectId]]] = {}
_PENDING_WIN32_CLEANUP: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, bool]] = {}
_RELEASED_O9_STAGE_PATHS: set[str] = set()
_PROTECTED_FOREIGN_STAGE_PATHS: set[str] = set()
_STAGE_ALIAS_TO_CANON: dict[str, Path] = {}
_STAGE_CANON_TO_ALIASES: dict[str, set[str]] = {}
_STAGE_WIN32_ALIAS_CASEFOLD: dict[str, Path] = {}
_LIVE_O9_WIN32_PARENT_LEAVES: dict[tuple[PhysicalObjectId, str], Path] = {}
_RELEASED_O9_WIN32_PARENT_LEAVES: set[tuple[PhysicalObjectId, str]] = set()
_RELEASED_O9_WIN32_CASEFOLD: set[str] = set()
_LIVE_O9_POSIX_ROOT_SLOTS: dict[tuple[PhysicalObjectId, str], Path] = {}
_RELEASED_O9_POSIX_ROOT_SLOTS: set[tuple[PhysicalObjectId, str]] = set()


def _has_exact_live_path(paths: set[Path] | dict[Path, Any], canon_dir: Path) -> bool:
    target = str(canon_dir)
    return canon_dir in paths and any(str(p) == target for p in paths)


def _register_stage_aliases_locked(cand: Path, cand_key: str, raw_key: str, *, win32: bool) -> None:
    aliases = _STAGE_CANON_TO_ALIASES.setdefault(cand_key, set())
    for alias in (cand_key, raw_key):
        aliases.add(alias)
        _STAGE_ALIAS_TO_CANON[alias] = cand
        if win32:
            _STAGE_WIN32_ALIAS_CASEFOLD[alias.casefold()] = cand


def _mark_released_aliases_locked(canon_key: str, *, win32: bool) -> None:
    aliases = {canon_key, *_STAGE_CANON_TO_ALIASES.get(canon_key, set())}
    _RELEASED_O9_STAGE_PATHS.update(aliases)
    if win32:
        _RELEASED_O9_WIN32_CASEFOLD.update(alias.casefold() for alias in aliases)


def _rollback_aliases_locked(cand_key: str, raw_key: str, *, win32: bool) -> None:
    aliases = _STAGE_CANON_TO_ALIASES.pop(cand_key, set()) | {cand_key, raw_key}
    for alias in aliases:
        _STAGE_ALIAS_TO_CANON.pop(alias, None)
        if win32:
            _STAGE_WIN32_ALIAS_CASEFOLD.pop(alias.casefold(), None)


def _rollback_win32_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
) -> None:
    """Undo every Win32 in-memory registry write for an aborted prepare."""
    _LIVE_O9_STAGE_DIRS.discard(cand)
    _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
    _LIVE_O9_STAGED_FILES.pop(cand, None)
    _LIVE_O9_WIN32_PARENT_LEAVES.pop((root_phys, cand.name.casefold()), None)
    _rollback_aliases_locked(cand_key, raw_key, win32=True)


def _rollback_posix_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
    slot_name: str,
) -> None:
    """Undo every POSIX in-memory registry write for an aborted prepare."""
    _LIVE_O9_STAGE_DIRS.discard(cand)
    _LIVE_O9_POSIX_SLOTS.pop(cand, None)
    _LIVE_O9_STAGED_FILES.pop(cand, None)
    _LIVE_O9_POSIX_ROOT_SLOTS.pop((root_phys, slot_name), None)
    _rollback_aliases_locked(cand_key, raw_key, win32=False)


def _lookup_stage_dir_locked(
    stage_dir: Path,
    *,
    use_win32: bool,
) -> tuple[Literal["live_win32", "live_posix", "ad_hoc", "reject"], Path]:
    """Classify ``stage_dir`` against live, pending, released, and alias-drift registries under ``_STAGE_LOCK``."""
    raw_key = _norm_stage_path(stage_dir)
    canon_dir, resolved_ok = _try_canonical_stage_path(stage_dir)
    canon_key = _norm_stage_path(canon_dir)
    if (
        raw_key in _RELEASED_O9_STAGE_PATHS or canon_key in _RELEASED_O9_STAGE_PATHS
        or raw_key in _PENDING_POSIX_CLEANUP or canon_key in _PENDING_POSIX_CLEANUP
        or raw_key in _PENDING_WIN32_CLEANUP or canon_key in _PENDING_WIN32_CLEANUP
    ):
        return "reject", canon_dir
    if use_win32 and (
        raw_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD or canon_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD
    ):
        return "reject", canon_dir
    reg_dir = _STAGE_ALIAS_TO_CANON.get(raw_key) or _STAGE_ALIAS_TO_CANON.get(canon_key)
    if reg_dir is None and use_win32:
        reg_dir = _STAGE_WIN32_ALIAS_CASEFOLD.get(raw_key.casefold()) or _STAGE_WIN32_ALIAS_CASEFOLD.get(
            canon_key.casefold()
        )
    if reg_dir is not None and (not resolved_ok or str(canon_dir) != str(reg_dir)):
        return "reject", canon_dir
    cur_parent_phys = _safe_stat_dir_phys(canon_dir.parent) if resolved_ok else None
    if use_win32:
        leaf_cf = canon_dir.name.casefold()
        if cur_parent_phys is not None:
            if (cur_parent_phys, leaf_cf) in _RELEASED_O9_WIN32_PARENT_LEAVES:
                return "reject", canon_dir
            live_w = _LIVE_O9_WIN32_PARENT_LEAVES.get((cur_parent_phys, leaf_cf))
            if live_w is not None and str(canon_dir) != str(live_w):
                return "reject", canon_dir
        if _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir):
            return "live_win32", canon_dir
        if canon_dir in _LIVE_O9_POSIX_SLOTS or canon_dir in _LIVE_O9_STAGE_DIR_IDS or canon_dir in _LIVE_O9_STAGE_DIRS:
            return "reject", canon_dir
        return "ad_hoc", canon_dir
    if cur_parent_phys is not None:
        if (cur_parent_phys, canon_dir.name) in _RELEASED_O9_POSIX_ROOT_SLOTS:
            return "reject", canon_dir
        live_p = _LIVE_O9_POSIX_ROOT_SLOTS.get((cur_parent_phys, canon_dir.name))
        if live_p is not None and str(canon_dir) != str(live_p):
            return "reject", canon_dir
    if _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, canon_dir):
        if _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir):
            return "live_posix", canon_dir
        return "reject", canon_dir
    if _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir) or _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir):
        return "reject", canon_dir
    return "ad_hoc", canon_dir


def _resolve_release_target_locked(stage_dir: Path, *, use_win32: bool) -> tuple[Path, str] | None:
    """Resolve ``stage_dir`` for release, rejecting retargeted aliases and mismatched leaf casing."""
    raw_key = _norm_stage_path(stage_dir)
    canon_dir, resolved_ok = _try_canonical_stage_path(stage_dir)
    alias_canon = _STAGE_ALIAS_TO_CANON.get(raw_key)
    if alias_canon is None and use_win32:
        cf_match = _STAGE_WIN32_ALIAS_CASEFOLD.get(raw_key.casefold())
        if cf_match is not None and cf_match.name == stage_dir.name:
            alias_canon = cf_match
    if alias_canon is not None:
        if alias_canon.name != stage_dir.name or (resolved_ok and str(canon_dir) != str(alias_canon)):
            return None
        return alias_canon, _norm_stage_path(alias_canon)
    if not resolved_ok or canon_dir.name != stage_dir.name:
        return None
    return canon_dir, _norm_stage_path(canon_dir)
