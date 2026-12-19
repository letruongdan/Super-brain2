"""Shared mutable stage-dir registries, alias maps, and atomic rollback helpers for O9 stage cleanup."""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from superbrain.adapters.harness._receipt_stage_ops import (
    _norm_stage_path,
    _OpenPinnedFn,
    _release_posix_slot_files_impl,
    _safe_stat_dir_phys,
    _stage_pinned_regular_file_impl,
    _try_canonical_stage_path,
    _unlink_pinned_child_if_matches_impl,
)
from superbrain.ports.os import PhysicalObjectId

if TYPE_CHECKING:
    from superbrain.adapters.harness._scratch_pin import PinnedScratchDir

_STAGE_LOCK = threading.RLock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()
_LIVE_O9_STAGE_DIR_IDS: dict[Path, tuple[PhysicalObjectId, PhysicalObjectId, PhysicalObjectId]] = {}
_LIVE_O9_POSIX_SLOTS: dict[Path, tuple[Path, PhysicalObjectId, str]] = {}
_LIVE_O9_STAGED_FILES: dict[Path, dict[str, PhysicalObjectId]] = {}
_PENDING_POSIX_CLEANUP: dict[str, tuple[Path, PhysicalObjectId, str, dict[str, PhysicalObjectId]]] = {}
_PENDING_WIN32_CLEANUP: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]] = {}
_PENDING_WIN32_EMPTY_ONLY: set[str] = set()
_PENDING_WIN32_TRACKED_FILES: dict[str, dict[str, PhysicalObjectId]] = {}
_PENDING_WIN32_HANDLES: list[tuple[int, Path, PhysicalObjectId | None, bool]] = []
_PENDING_WIN32_PRECLOSE_SET: set[int] = set()
_PENDING_WIN32_DELETE_ON_DRAIN: set[int] = set()
_PENDING_WIN32_CRT_FDS: dict[int, int] = {}
_PENDING_WIN32_ADHOC_UNLINKS: list[tuple[int, Path, str, PhysicalObjectId | None, PhysicalObjectId]] = []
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


def _cleanup_posix_slot_locked(
    stage_key: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None,
    files_to_clean: dict[str, PhysicalObjectId],
    *,
    allowed_names: frozenset[str],
    open_pinned_fn: _OpenPinnedFn,
) -> None:
    """Merge and unlink tracked/pending POSIX flat files under ``_STAGE_LOCK``, saving retries across KI."""
    pending = _PENDING_POSIX_CLEANUP.get(stage_key)
    merged: dict[str, PhysicalObjectId] = dict(pending[3]) if pending is not None else {}
    merged.update(files_to_clean)
    eff_slot = slot_info or ((pending[0], pending[1], pending[2]) if pending is not None else None)
    if eff_slot is None or not merged:
        return
    remaining = dict(merged)
    _PENDING_POSIX_CLEANUP[stage_key] = (*eff_slot, remaining)
    try:
        _release_posix_slot_files_impl(eff_slot, remaining, allowed_names=allowed_names, open_pinned_fn=open_pinned_fn)
    finally:
        if remaining:
            _PENDING_POSIX_CLEANUP[stage_key] = (*eff_slot, dict(remaining))
        else:
            _PENDING_POSIX_CLEANUP.pop(stage_key, None)


def _stage_registered_runtime_file_impl_locked(
    stage_dir: Path, filename: str, payload: bytes, *, target: Path, expected_parent: Path,
    expected_parent_phys: PhysicalObjectId, track_name: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None,
    use_win32: bool, allowed_names: frozenset[str], open_pinned_fn: _OpenPinnedFn,
    on_created_extra: Callable[[PhysicalObjectId], None] | None = None,
    on_reclaimed_extra: Callable[[], None] | None = None,
) -> Path | None:
    """Stage an allowlisted runtime file under ``_STAGE_LOCK`` with parent binding and release-overlap cleanup."""
    del filename
    existing_phys = _LIVE_O9_STAGED_FILES.get(stage_dir, {}).get(track_name)
    created_in_call: PhysicalObjectId | None = None

    def _on_created(created_phys: PhysicalObjectId) -> None:
        nonlocal created_in_call
        created_in_call = created_phys
        _LIVE_O9_STAGED_FILES.setdefault(stage_dir, {})[track_name] = created_phys
        if on_created_extra is not None:
            on_created_extra(created_phys)

    def _on_reclaimed() -> None:
        nonlocal created_in_call
        created_in_call = None
        tracked = _LIVE_O9_STAGED_FILES.get(stage_dir)
        if tracked is not None:
            tracked.pop(track_name, None)
        if on_reclaimed_extra is not None:
            on_reclaimed_extra()

    stage_key = _norm_stage_path(stage_dir)
    ok, result_phys = False, None
    try:
        ok, result_phys = _stage_pinned_regular_file_impl(
            target, payload, expected_parent_phys=expected_parent_phys, expected_existing_phys=existing_phys,
            require_exclusive_new=(existing_phys is None), on_created=_on_created, on_reclaimed=_on_reclaimed,
        )
    finally:
        if stage_key in _RELEASED_O9_STAGE_PATHS:
            live_files = _LIVE_O9_STAGED_FILES.pop(stage_dir, None) or {}
            pending_files: dict[str, PhysicalObjectId] = {}
            del_phys = result_phys if ok and result_phys is not None else created_in_call
            if del_phys is not None:
                pending_files[track_name] = del_phys
            for k, v in live_files.items():
                pending_files.setdefault(k, v)
            if not use_win32:
                _cleanup_posix_slot_locked(
                    stage_key, slot_info, pending_files,
                    allowed_names=allowed_names, open_pinned_fn=open_pinned_fn,
                )
            elif del_phys is not None:
                _unlink_pinned_child_if_matches_impl(
                    expected_parent, expected_parent_phys, track_name, del_phys, open_pinned_fn=open_pinned_fn
                )
    return None if stage_key in _RELEASED_O9_STAGE_PATHS else (target if ok else None)


def _has_exact_live_path(paths: set[Path] | dict[Path, Any], canon_dir: Path) -> bool:
    target = str(canon_dir)
    return canon_dir in paths and any(str(p) == target for p in paths)


def _same_stage_owner(existing: Path | None, owner: Path) -> bool:
    return existing is not None and str(existing) == str(owner)


def _register_stage_aliases_locked(cand: Path, cand_key: str, raw_key: str, *, win32: bool) -> None:
    for alias in (cand_key, raw_key):
        existing = _STAGE_ALIAS_TO_CANON.get(alias)
        if existing is not None and str(existing) != str(cand):
            raise OSError("stage alias already bound to another stage dir")
        if win32:
            existing_cf = _STAGE_WIN32_ALIAS_CASEFOLD.get(alias.casefold())
            if existing_cf is not None and str(existing_cf) != str(cand):
                raise OSError("win32 casefold stage alias already bound to another stage dir")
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


def _rollback_aliases_locked(
    cand_key: str,
    raw_key: str,
    *,
    win32: bool,
    owner_cand: Path | None = None,
) -> None:
    canon_owner = _STAGE_ALIAS_TO_CANON.get(cand_key)
    own_canon = owner_cand is None or canon_owner is None or _same_stage_owner(canon_owner, owner_cand)
    aliases = set(_STAGE_CANON_TO_ALIASES.pop(cand_key, set())) if own_canon else set()
    for alias in aliases | {cand_key, raw_key}:
        if owner_cand is None or _same_stage_owner(_STAGE_ALIAS_TO_CANON.get(alias), owner_cand):
            _STAGE_ALIAS_TO_CANON.pop(alias, None)
        if win32 and (
            owner_cand is None or _same_stage_owner(_STAGE_WIN32_ALIAS_CASEFOLD.get(alias.casefold()), owner_cand)
        ):
            _STAGE_WIN32_ALIAS_CASEFOLD.pop(alias.casefold(), None)


def _drop_win32_live_registration_locked_impl(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
) -> None:
    """Idempotently drop every Win32 live-registration entry owned by ``cand``."""
    if _has_exact_live_path(_LIVE_O9_STAGE_DIRS, cand):
        _LIVE_O9_STAGE_DIRS.discard(cand)
    if _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, cand):
        _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
    if _has_exact_live_path(_LIVE_O9_STAGED_FILES, cand):
        _LIVE_O9_STAGED_FILES.pop(cand, None)
    leaf_key = (root_phys, cand.name.casefold())
    if _same_stage_owner(_LIVE_O9_WIN32_PARENT_LEAVES.get(leaf_key), cand):
        _LIVE_O9_WIN32_PARENT_LEAVES.pop(leaf_key, None)
    _rollback_aliases_locked(cand_key, raw_key, win32=True, owner_cand=cand)


def _drop_win32_live_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
) -> None:
    """Idempotently drop every Win32 live-registration entry owned by ``cand``."""
    _drop_win32_live_registration_locked_impl(cand, cand_key, raw_key, root_phys)


def _force_drop_win32_live_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
) -> None:
    """Unpatched idempotent live-registration cleanup resilient to mocked helper interrupts."""
    _drop_win32_live_registration_locked_impl(cand, cand_key, raw_key, root_phys)


def _complete_win32_pending_cleanup_locked(
    c_dir: Path,
    r_phys: PhysicalObjectId,
    c_phys: PhysicalObjectId,
    p_cid: PhysicalObjectId | None,
    c_key: str,
    r_key: str,
    *,
    empty_only_set: set[str],
    pending_cleanup: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]],
    released_leaves: set[tuple[PhysicalObjectId, str]],
    released_paths: set[str],
    released_casefold: set[str],
    canon_to_aliases: dict[str, set[str]],
    mark_aliases_fn: Callable[..., None],
    drop_live_fn: Callable[[Path, str, str, PhysicalObjectId], None],
) -> None:
    """Persist pending Win32 cleanup/release obligations and drop live state even across KI."""
    aliases = {c_key, r_key, *canon_to_aliases.get(c_key, set())}
    try:
        empty_only_set.add(c_key)
    finally:
        _PENDING_WIN32_EMPTY_ONLY.add(c_key)
        pending_cleanup[c_key] = (c_dir, r_phys, c_phys, p_cid, False)
        released_leaves.add((r_phys, c_dir.name.casefold()))
        released_paths.update(aliases)
        released_casefold.update(alias.casefold() for alias in aliases)
        try:
            mark_aliases_fn(c_key, win32=True)
        finally:
            try:
                drop_live_fn(c_dir, c_key, r_key, r_phys)
            finally:
                _force_drop_win32_live_registration_locked(c_dir, c_key, r_key, r_phys)


def _rollback_win32_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
) -> None:
    """Undo every Win32 in-memory registry write owned by ``cand`` for an aborted prepare."""
    _drop_win32_live_registration_locked(cand, cand_key, raw_key, root_phys)


def _rollback_posix_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_phys: PhysicalObjectId,
    slot_name: str,
) -> None:
    """Undo every POSIX in-memory registry write owned by ``cand`` for an aborted prepare."""
    if _has_exact_live_path(_LIVE_O9_STAGE_DIRS, cand):
        _LIVE_O9_STAGE_DIRS.discard(cand)
    if _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, cand):
        _LIVE_O9_POSIX_SLOTS.pop(cand, None)
    if _has_exact_live_path(_LIVE_O9_STAGED_FILES, cand):
        _LIVE_O9_STAGED_FILES.pop(cand, None)
    slot_key = (root_phys, slot_name)
    if _same_stage_owner(_LIVE_O9_POSIX_ROOT_SLOTS.get(slot_key), cand):
        _LIVE_O9_POSIX_ROOT_SLOTS.pop(slot_key, None)
    _rollback_aliases_locked(cand_key, raw_key, win32=False, owner_cand=cand)


def _commit_win32_registration_locked(
    cand: Path,
    root_phys: PhysicalObjectId,
    cand_phys: PhysicalObjectId,
    pub_cid: PhysicalObjectId,
    cand_key: str,
    raw_key: str,
    *,
    reg_alias_fn: Callable[..., None] = _register_stage_aliases_locked,
) -> None:
    try:
        _LIVE_O9_STAGE_DIRS.add(cand)
        _LIVE_O9_STAGE_DIR_IDS[cand] = (root_phys, cand_phys, pub_cid)
        _LIVE_O9_STAGED_FILES[cand] = {}
        _LIVE_O9_WIN32_PARENT_LEAVES[(root_phys, cand.name.casefold())] = cand
        reg_alias_fn(cand, cand_key, raw_key, win32=True)
        _PROTECTED_FOREIGN_STAGE_PATHS.discard(cand_key)
    except BaseException:
        _rollback_win32_registration_locked(cand, cand_key, raw_key, root_phys)
        raise


def _commit_posix_registration_locked(
    cand: Path,
    cand_key: str,
    raw_key: str,
    root_dir: Path,
    root_phys: PhysicalObjectId,
    slot_name: str,
    *,
    reg_alias_fn: Callable[..., None] = _register_stage_aliases_locked,
) -> None:
    try:
        _LIVE_O9_STAGE_DIRS.add(cand)
        _LIVE_O9_POSIX_SLOTS[cand] = (root_dir, root_phys, slot_name)
        _LIVE_O9_STAGED_FILES[cand] = {}
        _LIVE_O9_POSIX_ROOT_SLOTS[(root_phys, slot_name)] = cand
        reg_alias_fn(cand, cand_key, raw_key, win32=False)
        _PROTECTED_FOREIGN_STAGE_PATHS.discard(cand_key)
    except BaseException:
        _rollback_posix_registration_locked(cand, cand_key, raw_key, root_phys, slot_name)
        raise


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


def is_slot_unavailable_locked(
    cand: Path, cand_key: str, *, raw_key: str, root_phys: PhysicalObjectId, leaf: str, win32: bool,
    is_protected_foreign: bool,
) -> bool:
    if (
        cand in _LIVE_O9_STAGE_DIRS or cand in _LIVE_O9_POSIX_SLOTS or cand in _LIVE_O9_STAGE_DIR_IDS
        or cand_key in _RELEASED_O9_STAGE_PATHS or raw_key in _RELEASED_O9_STAGE_PATHS
        or cand_key in _PENDING_POSIX_CLEANUP or raw_key in _PENDING_POSIX_CLEANUP
        or cand_key in _PENDING_WIN32_CLEANUP or raw_key in _PENDING_WIN32_CLEANUP
        or cand_key in _STAGE_ALIAS_TO_CANON or raw_key in _STAGE_ALIAS_TO_CANON
        or is_protected_foreign
    ):
        return True
    if win32:
        key_pair = (root_phys, leaf.casefold())
        return (
            key_pair in _LIVE_O9_WIN32_PARENT_LEAVES or key_pair in _RELEASED_O9_WIN32_PARENT_LEAVES
            or cand_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD or raw_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD
            or cand_key.casefold() in _STAGE_WIN32_ALIAS_CASEFOLD or raw_key.casefold() in _STAGE_WIN32_ALIAS_CASEFOLD
        )
    posix_key = (root_phys, leaf)
    return posix_key in _LIVE_O9_POSIX_ROOT_SLOTS or posix_key in _RELEASED_O9_POSIX_ROOT_SLOTS


def _probe_stage_dir_status(
    entry: Path, *, valid_dir_fn: Callable[[Path], bool], reparse_fn: Callable[[Path], bool],
) -> Literal["dir", "absent", "foreign", "transient"]:
    if not isinstance(entry, Path) or not entry.is_absolute() or ".." in entry.parts:
        return "foreign"
    for anc in (entry, *entry.parents):
        if str(anc) == anc.anchor:
            continue
        try:
            st = anc.lstat()
        except FileNotFoundError:
            return "absent"
        except OSError:
            return "transient"
        if stat.S_ISLNK(st.st_mode) or (getattr(st, "st_file_attributes", 0) & 0x400) or not stat.S_ISDIR(st.st_mode):
            return "foreign"
    if reparse_fn(entry):
        return "foreign"
    try:
        if entry.exists():
            return "dir" if valid_dir_fn(entry) else "transient"
        entry.lstat()
        return "foreign" if reparse_fn(entry) else "transient"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "transient"


def _classify_unsafe_child(
    child_path: Path, *, reparse_fn: Callable[[Path], bool],
) -> Literal["foreign", "transient"]:
    try:
        st = child_path.lstat()
    except FileNotFoundError:
        return "foreign" if reparse_fn(child_path) else "transient"
    except OSError:
        return "transient"
    if (
        stat.S_ISLNK(st.st_mode)
        or bool(getattr(st, "st_file_attributes", 0) & 0x400)
        or not stat.S_ISREG(st.st_mode)
        or reparse_fn(child_path)
    ):
        return "foreign"
    return "transient"


def _demote_transient_unsafe(
    state: str, cid: PhysicalObjectId | None, child_path: Path, *, reparse_fn: Callable[[Path], bool],
) -> tuple[str, PhysicalObjectId | None]:
    """Report an "unsafe" child that is only transiently unsafe as "error", so callers retry instead of abort."""
    if state == "unsafe" and _classify_unsafe_child(child_path, reparse_fn=reparse_fn) == "transient":
        return "error", None
    return state, cid


def _scan_allowed_regular_children(
    dir_pin: PinnedScratchDir, allowed_names: frozenset[str],
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None,
    *, reparse_fn: Callable[[Path], bool],
) -> tuple[Literal["clean", "foreign", "transient"], list[str]]:
    """Verify no pub markers exist and all children are allowlisted or tracked non-symlink regular files."""
    for marker_name in (".prepublish", ".published"):
        m_path = dir_pin.resolved_path / marker_name
        m_state, _ = dir_pin.inspect_regular_child_identity(marker_name, m_path)
        if m_state == "valid":
            return "foreign", []
        if m_state != "missing":
            return _classify_unsafe_child(m_path, reparse_fn=reparse_fn), []
    child_names: list[str] = []
    with os.scandir(dir_pin.resolved_path) as it:
        for child in it:
            child_path = dir_pin.resolved_path / child.name
            is_allowed = child.name in allowed_names or (
                tracked_child_ids is not None and child.name in tracked_child_ids
            )
            if not is_allowed:
                return "foreign", []
            try:
                cst = child_path.lstat()
            except FileNotFoundError:  # vanished after scandir listed it: a race, not foreign content
                return _classify_unsafe_child(child_path, reparse_fn=reparse_fn), []
            except OSError:
                return "transient", []
            if (
                stat.S_ISLNK(cst.st_mode) or (getattr(cst, "st_file_attributes", 0) & 0x400)
                or not stat.S_ISREG(cst.st_mode) or reparse_fn(child_path)
                or child.is_symlink() or not child.is_file(follow_symlinks=False)
            ):
                return "foreign", []
            child_names.append(child.name)
    return "clean", child_names


def _verify_scanned_children_pin(
    dir_pin: PinnedScratchDir, child_names: list[str], allowed_names: frozenset[str],
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None, *, reparse_fn: Callable[[Path], bool],
) -> tuple[Literal["clean", "foreign", "transient"], list[tuple[str, PhysicalObjectId]]]:
    identities: list[tuple[str, PhysicalObjectId]] = []
    for cname in child_names:
        child_path = dir_pin.resolved_path / cname
        cs, c_phys = dir_pin.inspect_regular_child_identity(cname, child_path)
        if cs != "valid" or c_phys is None:
            if cs == "missing":  # listed by the scan, gone now: concurrent disappearance, retry later
                return "transient", []
            st_cls = _classify_unsafe_child(child_path, reparse_fn=reparse_fn) if cs == "unsafe" else "foreign"
            return st_cls, []
        if tracked_child_ids is not None and cname in tracked_child_ids:
            if tracked_child_ids[cname] != c_phys:
                return "foreign", []
        elif cname not in allowed_names:
            return "foreign", []
        identities.append((cname, c_phys))
    return "clean", identities
