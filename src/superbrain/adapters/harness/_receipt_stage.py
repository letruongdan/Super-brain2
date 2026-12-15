"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import threading
import weakref
from pathlib import Path
from typing import Any, Literal

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _acquire_run_lock_with_retry,
    _canonical_stage_path,
    _close_exclusive_stage_subdir_handle,
    _delete_pinned_stage_dir_outcome_impl,
    _inspect_foreign_marker_state_impl,
    _inspect_stale_owner_entry_impl,
    _persist_foreign_marker_impl,
    _pin_empty_cand_matches_impl,
    _release_posix_slot_files_impl,
    _revoke_pub_owner_impl,
    _stage_pinned_regular_file_impl,
    _try_canonical_stage_path,
    _unlink_pinned_child_if_matches_impl,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _delete_empty_pinned_stage_dir as _delete_empty_pinned_stage_dir,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _ensure_non_symlink_stage_dir as _ensure_non_symlink_stage_dir,
)
from superbrain.adapters.harness._receipt_stage_ops import _entry_name_hash as _entry_name_hash
from superbrain.adapters.harness._receipt_stage_ops import _foreign_marker_name as _foreign_marker_name
from superbrain.adapters.harness._receipt_stage_ops import _is_valid_entry_basename as _is_valid_entry_basename
from superbrain.adapters.harness._receipt_stage_ops import _norm_stage_path as _norm_stage_path
from superbrain.adapters.harness._receipt_stage_ops import _pub_owner_marker_name as _pub_owner_marker_name
from superbrain.adapters.harness._receipt_stage_ops import _safe_stat_dir_phys as _safe_stat_dir_phys
from superbrain.adapters.harness._receipt_stage_win32 import (
    prepare_win32_stage_dir_locked,
    prune_win32_entry_locked,
    release_win32_stage_dir_locked,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import USE_WIN32_HANDLES
from superbrain.adapters.os.host_probe import pid_is_alive_os
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_ALLOWED_STAGE_CHILD_NAMES: frozenset[str] = frozenset({"settings.json", "empty_mcp.json"})
_STAGE_NAME_SEPS: tuple[str, ...] = tuple(sep for sep in (os.sep, os.altsep) if sep)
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
_DEFAULT_OPEN_PINNED_SCRATCH_DIR = open_pinned_scratch_dir
_DEFAULT_PIN_DELETE_REGULAR_CHILD = PinnedScratchDir.delete_regular_child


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


def _cleanup_posix_slot_locked(
    stage_key: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None,
    files_to_clean: dict[str, PhysicalObjectId],
) -> None:
    """Merge and unlink tracked/pending POSIX flat files under ``_STAGE_LOCK``, saving retries across KI."""
    pending = _PENDING_POSIX_CLEANUP.pop(stage_key, None)
    merged: dict[str, PhysicalObjectId] = dict(pending[3]) if pending is not None else {}
    merged.update(files_to_clean)
    eff_slot = slot_info or ((pending[0], pending[1], pending[2]) if pending is not None else None)
    if eff_slot is None or not merged:
        return
    remaining = dict(merged)
    _PENDING_POSIX_CLEANUP[stage_key] = (*eff_slot, remaining)
    try:
        _release_posix_slot_files_impl(
            eff_slot, remaining, allowed_names=_ALLOWED_STAGE_CHILD_NAMES, open_pinned_fn=open_pinned_scratch_dir
        )
    finally:
        if remaining:
            _PENDING_POSIX_CLEANUP[stage_key] = (*eff_slot, dict(remaining))
        else:
            _PENDING_POSIX_CLEANUP.pop(stage_key, None)


def _is_protected_or_live_entry_locked(entry: Path, entry_canon: Path, root_pin: PinnedScratchDir) -> bool:
    entry_canon_key = _norm_stage_path(entry_canon)
    return (
        entry in _LIVE_O9_STAGE_DIRS
        or entry_canon in _LIVE_O9_STAGE_DIRS
        or entry_canon_key in _PENDING_WIN32_CLEANUP
        or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin)
    )


def _is_slot_unavailable_locked(
    cand: Path, cand_key: str, root_pin: PinnedScratchDir, *, raw_key: str,
    root_phys: PhysicalObjectId, leaf: str, win32: bool,
) -> bool:
    if (
        cand in _LIVE_O9_STAGE_DIRS or cand in _LIVE_O9_POSIX_SLOTS or cand in _LIVE_O9_STAGE_DIR_IDS
        or cand_key in _RELEASED_O9_STAGE_PATHS or raw_key in _RELEASED_O9_STAGE_PATHS
        or cand_key in _PENDING_POSIX_CLEANUP or raw_key in _PENDING_POSIX_CLEANUP
        or cand_key in _PENDING_WIN32_CLEANUP or raw_key in _PENDING_WIN32_CLEANUP
        or _is_protected_foreign_stage_path_locked(cand, root_pin=root_pin)
    ):
        return True
    if win32:
        key_pair = (root_phys, leaf.casefold())
        return (
            key_pair in _LIVE_O9_WIN32_PARENT_LEAVES or key_pair in _RELEASED_O9_WIN32_PARENT_LEAVES
            or cand_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD or raw_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD
        )
    posix_key = (root_phys, leaf)
    return posix_key in _LIVE_O9_POSIX_ROOT_SLOTS or posix_key in _RELEASED_O9_POSIX_ROOT_SLOTS


def _stage_registered_runtime_file_locked(
    stage_dir: Path,
    filename: str,
    payload: bytes,
    *,
    target: Path,
    expected_parent: Path,
    expected_parent_phys: PhysicalObjectId,
    track_name: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None = None,
) -> Path | None:
    """Stage an allowlisted runtime file under ``_STAGE_LOCK`` with parent binding and release-overlap cleanup."""
    del filename
    existing_phys = _LIVE_O9_STAGED_FILES.get(stage_dir, {}).get(track_name)
    created_in_call: PhysicalObjectId | None = None

    def _on_created(created_phys: PhysicalObjectId) -> None:
        nonlocal created_in_call
        created_in_call = created_phys
        _LIVE_O9_STAGED_FILES.setdefault(stage_dir, {})[track_name] = created_phys

    def _on_reclaimed() -> None:
        nonlocal created_in_call
        created_in_call = None
        tracked = _LIVE_O9_STAGED_FILES.get(stage_dir)
        if tracked is not None:
            tracked.pop(track_name, None)

    stage_key = _norm_stage_path(stage_dir)
    ok = False
    result_phys: PhysicalObjectId | None = None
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
            if not USE_WIN32_HANDLES:
                _cleanup_posix_slot_locked(stage_key, slot_info, pending_files)
            elif del_phys is not None:
                _unlink_pinned_child_if_matches_impl(
                    expected_parent, expected_parent_phys, track_name, del_phys, open_pinned_fn=open_pinned_scratch_dir
                )
    return None if stage_key in _RELEASED_O9_STAGE_PATHS else (target if ok else None)


def _stage_live_win32_file_locked(stage_dir: Path, filename: str, payload: bytes) -> Path | None:
    canon_dir = _canonical_stage_path(stage_dir)
    if filename not in _ALLOWED_STAGE_CHILD_NAMES or not _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir):
        return None
    expected_root_phys, expected_cand_phys, _ = _LIVE_O9_STAGE_DIR_IDS[canon_dir]
    if not is_valid_non_symlink_dir(canon_dir.parent) or _safe_stat_dir_phys(canon_dir.parent) != expected_root_phys:
        return None
    return _stage_registered_runtime_file_locked(
        canon_dir, filename, payload, target=canon_dir / filename, expected_parent=canon_dir,
        expected_parent_phys=expected_cand_phys, track_name=filename,
    )


def _lookup_stage_dir_locked(
    stage_dir: Path,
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
    if USE_WIN32_HANDLES and (
        raw_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD or canon_key.casefold() in _RELEASED_O9_WIN32_CASEFOLD
    ):
        return "reject", canon_dir
    reg_dir = _STAGE_ALIAS_TO_CANON.get(raw_key) or _STAGE_ALIAS_TO_CANON.get(canon_key)
    if reg_dir is None and USE_WIN32_HANDLES:
        reg_dir = _STAGE_WIN32_ALIAS_CASEFOLD.get(raw_key.casefold()) or _STAGE_WIN32_ALIAS_CASEFOLD.get(
            canon_key.casefold()
        )
    if reg_dir is not None and (not resolved_ok or str(canon_dir) != str(reg_dir)):
        return "reject", canon_dir
    cur_parent_phys = _safe_stat_dir_phys(canon_dir.parent) if resolved_ok else None
    if USE_WIN32_HANDLES:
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


def stage_o9_runtime_file(stage_dir: Path, filename: str, payload: bytes) -> Path | None:
    """Stage ``filename`` safely into a registered Win32 dir, POSIX flat slot, or ad-hoc stage dir."""
    with _STAGE_LOCK:
        if filename not in _ALLOWED_STAGE_CHILD_NAMES:
            return None
        kind, canon_dir = _lookup_stage_dir_locked(stage_dir)
        if kind == "reject":
            return None
        if kind == "live_posix":
            slot_info = _LIVE_O9_POSIX_SLOTS[canon_dir]
            stage_root, expected_root_phys, slot_name = slot_info
            track_name = f"{slot_name}-{filename}"
            return _stage_registered_runtime_file_locked(
                canon_dir, filename, payload, target=stage_root / track_name, expected_parent=stage_root,
                expected_parent_phys=expected_root_phys, track_name=track_name, slot_info=slot_info,
            )
        if kind == "live_win32":
            return _stage_live_win32_file_locked(canon_dir, filename, payload)
        target = canon_dir / filename
        ok, _ = _stage_pinned_regular_file_impl(target, payload)
        return target if ok else None


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Stage ``target_path`` exclusively in-place under ``_STAGE_LOCK``, binding live stage identity."""
    with _STAGE_LOCK:
        kind, canon_dir = _lookup_stage_dir_locked(target_path.parent)
        if kind in {"reject", "live_posix"}:
            return False
        if kind == "live_win32":
            return _stage_live_win32_file_locked(canon_dir, target_path.name, payload) is not None
        ok, _ = _stage_pinned_regular_file_impl(canon_dir / target_path.name, payload)
        return ok


def _persist_foreign_marker_locked(
    stage_root: Path, entry_name: str, *, root_pin: PinnedScratchDir | None = None
) -> bool:
    if not _is_valid_entry_basename(entry_name, seps=_STAGE_NAME_SEPS):
        return False
    return _persist_foreign_marker_impl(
        stage_root, _foreign_marker_name(entry_name), root_pin=root_pin, open_pinned_fn=open_pinned_scratch_dir
    )


def _record_foreign_stage_path_locked(target_dir: Path, *, root_pin: PinnedScratchDir | None = None) -> bool:
    _PROTECTED_FOREIGN_STAGE_PATHS.add(_norm_stage_path(target_dir))
    return _persist_foreign_marker_locked(target_dir.parent, target_dir.name, root_pin=root_pin)


def _is_protected_foreign_stage_path_locked(entry: Path, *, root_pin: PinnedScratchDir | None = None) -> bool:
    key = _norm_stage_path(entry)
    if key in _PROTECTED_FOREIGN_STAGE_PATHS or not _is_valid_entry_basename(entry.name, seps=_STAGE_NAME_SEPS):
        return True
    state = _inspect_foreign_marker_state_impl(
        entry.parent, _foreign_marker_name(entry.name), root_pin=root_pin, open_pinned_fn=open_pinned_scratch_dir
    )
    if state is None:
        return True
    if state != "missing":
        _PROTECTED_FOREIGN_STAGE_PATHS.add(key)
        return True
    return False


def _delete_pinned_stage_dir(target_dir: Path, expected_phys: PhysicalObjectId) -> bool:
    """Delete ``target_dir`` and allowlisted regular child files strictly through handle-pinned primitives."""
    return (
        _delete_pinned_stage_dir_outcome_impl(target_dir, expected_phys, allowed_names=_ALLOWED_STAGE_CHILD_NAMES)
        == "deleted"
    )


_DEFAULT_DELETE_PINNED_STAGE_DIR = _delete_pinned_stage_dir


def _delete_pinned_stage_dir_outcome(target_dir: Path, expected_phys: PhysicalObjectId) -> StageDeleteOutcome:
    """Delete ``target_dir`` and report ``deleted``, ``aborted_untouched``, or ``partial_failed``."""
    if _delete_pinned_stage_dir is not _DEFAULT_DELETE_PINNED_STAGE_DIR:
        return "deleted" if _delete_pinned_stage_dir(target_dir, expected_phys) else "aborted_untouched"
    return _delete_pinned_stage_dir_outcome_impl(target_dir, expected_phys, allowed_names=_ALLOWED_STAGE_CHILD_NAMES)


def _revoke_pub_owner_locked(
    root_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId, pub_name: str,
    pub_cid: PhysicalObjectId | None = None, *, allow_missing: bool = False,
) -> bool:
    """Delete ``pub_name`` under ``root_pin`` strictly after verifying owner bytes; fail closed if missing."""
    return _revoke_pub_owner_impl(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=allow_missing)


def _pin_empty_cand_matches_locked(
    root_pin: PinnedScratchDir, stage_root: Path, cand: Path, tmp_phys: PhysicalObjectId, sub_handle: int
) -> bool:
    return _pin_empty_cand_matches_impl(
        root_pin, stage_root, cand, tmp_phys, sub_handle, open_pinned_fn=open_pinned_scratch_dir
    )


def _delete_empty_stage_dir_for_rollback(target_dir: Path, expected_phys: PhysicalObjectId) -> bool:
    """Delete ``target_dir`` strictly empty during prepare rollback (honoring monkeypatched test hook)."""
    if _delete_pinned_stage_dir is not _DEFAULT_DELETE_PINNED_STAGE_DIR:
        return _delete_pinned_stage_dir(target_dir, expected_phys)
    return _delete_empty_pinned_stage_dir(target_dir, expected_phys)


_DEFAULT_DELETE_PINNED_STAGE_DIR_OUTCOME = _delete_pinned_stage_dir_outcome
_DEFAULT_REVOKE_PUB_OWNER_LOCKED = _revoke_pub_owner_locked
_DEFAULT_DELETE_EMPTY_STAGE_DIR_FOR_ROLLBACK = _delete_empty_stage_dir_for_rollback


def _uses_default_win32_reclaim_hooks() -> bool:
    return (
        _revoke_pub_owner_locked is _DEFAULT_REVOKE_PUB_OWNER_LOCKED
        and _delete_pinned_stage_dir_outcome is _DEFAULT_DELETE_PINNED_STAGE_DIR_OUTCOME
        and _delete_empty_stage_dir_for_rollback is _DEFAULT_DELETE_EMPTY_STAGE_DIR_FOR_ROLLBACK
        and _delete_pinned_stage_dir is _DEFAULT_DELETE_PINNED_STAGE_DIR
        and open_pinned_scratch_dir is _DEFAULT_OPEN_PINNED_SCRATCH_DIR
        and PinnedScratchDir.delete_regular_child is _DEFAULT_PIN_DELETE_REGULAR_CHILD
    )


def _resolve_release_target_locked(stage_dir: Path) -> tuple[Path, str]:
    raw_key = _norm_stage_path(stage_dir)
    canon_dir, resolved_ok = _try_canonical_stage_path(stage_dir)
    canon_key = _norm_stage_path(canon_dir)
    if not resolved_ok:
        alias_canon = _STAGE_ALIAS_TO_CANON.get(raw_key)
        if alias_canon is not None and alias_canon.name == stage_dir.name:
            return alias_canon, _norm_stage_path(alias_canon)
    return canon_dir, canon_key


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a registered O9 staging dir/slot using OS-capability-exact cleanup."""
    with _STAGE_LOCK:
        canon_dir, canon_key = _resolve_release_target_locked(stage_dir)
        pend_w = _PENDING_WIN32_CLEANUP.get(canon_key)
        was_live = (
            _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, canon_dir)
        )
        if not was_live and canon_key not in _PENDING_POSIX_CLEANUP and pend_w is None:
            return
        entry_ids = _LIVE_O9_STAGE_DIR_IDS.pop(canon_dir, None)
        slot_info = _LIVE_O9_POSIX_SLOTS.pop(canon_dir, None)
        staged_files = _LIVE_O9_STAGED_FILES.pop(canon_dir, None) or {}
        _LIVE_O9_STAGE_DIRS.discard(canon_dir)
        _mark_released_aliases_locked(canon_key, win32=USE_WIN32_HANDLES)
        if slot_info is not None:
            _LIVE_O9_POSIX_ROOT_SLOTS.pop((slot_info[1], slot_info[2]), None)
            _RELEASED_O9_POSIX_ROOT_SLOTS.add((slot_info[1], slot_info[2]))
        if not USE_WIN32_HANDLES:
            _cleanup_posix_slot_locked(canon_key, slot_info, staged_files)
            return
        pending_entry = pend_w or ((canon_dir, *entry_ids, False) if entry_ids is not None else None)
        if pending_entry is None:
            return
        _LIVE_O9_WIN32_PARENT_LEAVES.pop((pending_entry[1], canon_dir.name.casefold()), None)
        _RELEASED_O9_WIN32_PARENT_LEAVES.add((pending_entry[1], canon_dir.name.casefold()))
        release_win32_stage_dir_locked(
            canon_dir, canon_key, pending_entry, _pub_owner_marker_name(canon_dir.name),
            _ALLOWED_STAGE_CHILD_NAMES, _PENDING_WIN32_CLEANUP,
            use_2pc=_uses_default_win32_reclaim_hooks(), open_pinned_fn=open_pinned_scratch_dir,
            revoke_pub_fn=_revoke_pub_owner_locked, delete_outcome_fn=_delete_pinned_stage_dir_outcome,
            record_foreign_fn=_record_foreign_stage_path_locked, pid_is_alive_fn=pid_is_alive_os,
            safe_stat_fn=_safe_stat_dir_phys,
        )


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_with_root_pin_locked(stage_root: Path, root_pin: PinnedScratchDir) -> None:
    if (
        not USE_WIN32_HANDLES
        or not is_valid_non_symlink_dir(stage_root)
        or not root_pin.verify_path_matches(stage_root)
    ):
        return
    try:
        entries = list(stage_root.iterdir())
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith("res-"):
            continue
        entry_canon = _canonical_stage_path(entry)
        if _is_protected_or_live_entry_locked(entry, entry_canon, root_pin):
            continue
        if is_reparse_or_symlink(entry):
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        if not entry.is_dir():
            continue
        entry_phys = _safe_stat_dir_phys(entry)
        if entry_phys is None or entry_phys.is_link or not entry_phys.is_dir:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        if not prune_win32_entry_locked(
            root_pin, entry, entry_phys, _pub_owner_marker_name(entry.name), _ALLOWED_STAGE_CHILD_NAMES,
            use_2pc=_uses_default_win32_reclaim_hooks(), inspect_owner_fn=_inspect_stale_owner_entry_impl,
            open_pinned_fn=open_pinned_scratch_dir, revoke_pub_fn=_revoke_pub_owner_locked,
            delete_outcome_fn=_delete_pinned_stage_dir_outcome,
            record_foreign_fn=_record_foreign_stage_path_locked, pid_is_alive_fn=pid_is_alive_os,
            safe_stat_fn=_safe_stat_dir_phys,
        ):
            return


def _prune_stale_o9_stage_dirs_impl_locked(stage_root: Path, *, root_pin: PinnedScratchDir | None = None) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    if root_pin is not None:
        _prune_with_root_pin_locked(stage_root, root_pin)
        return
    try:
        with open_pinned_scratch_dir(stage_root) as opened_pin:
            if opened_pin.verify_path_matches(stage_root) and opened_pin.acquire_run_lock():
                _prune_with_root_pin_locked(stage_root, opened_pin)
    except (BrainError, OSError):
        return


def _prune_stale_o9_stage_dirs_locked(stage_root: Path) -> None:
    _prune_stale_o9_stage_dirs_impl_locked(stage_root)


_DEFAULT_PRUNE_LOCKED = _prune_stale_o9_stage_dirs_locked


def prune_stale_o9_stage_dirs(stage_root: Path) -> None:
    """Sweep stranded per-resolution ``res-*`` directories whose owner PID is dead or inactive."""
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)


def _prepare_posix_slot_locked(stage_root: Path, root_pin: PinnedScratchDir, pid: int) -> Path | None:
    root_phys, root_stat_phys = root_pin.physical_id, _safe_stat_dir_phys(stage_root)
    if root_stat_phys is None or root_stat_phys.is_link or not root_stat_phys.is_dir or root_stat_phys != root_phys:
        return None
    slot_name = f"res-{pid}-{secrets.token_hex(16)}"
    cand = _canonical_stage_path(root_pin.resolved_path / slot_name)
    cand_key, raw_key = _norm_stage_path(cand), _norm_stage_path(stage_root / slot_name)
    if (
        _is_slot_unavailable_locked(
            cand, cand_key, root_pin, raw_key=raw_key, root_phys=root_phys, leaf=slot_name, win32=False
        )
        or is_reparse_or_symlink(cand) or cand.exists()
    ):
        return None
    with os.scandir(root_pin.resolved_path) as it:
        prefix = f"{slot_name}-"
        if any(e.name == slot_name or e.name.startswith(prefix) for e in it):
            return None
    if not root_pin.verify_path_matches(stage_root):
        return None
    _LIVE_O9_STAGE_DIRS.add(cand)
    _LIVE_O9_POSIX_SLOTS[cand] = (root_pin.resolved_path, root_phys, slot_name)
    _LIVE_O9_STAGED_FILES[cand] = {}
    _LIVE_O9_POSIX_ROOT_SLOTS[(root_phys, slot_name)] = cand
    _register_stage_aliases_locked(cand, cand_key, raw_key, win32=False)
    _PROTECTED_FOREIGN_STAGE_PATHS.discard(cand_key)
    return cand


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory (Win32) or flat exclusive slot (POSIX)."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    pid = os.getpid()
    with _STAGE_LOCK:
        try:
            with open_pinned_scratch_dir(stage_root) as root_pin:
                if not root_pin.verify_path_matches(stage_root) or not _acquire_run_lock_with_retry(root_pin):
                    return None
                prune_fn = _prune_stale_o9_stage_dirs_locked
                if prune_fn is _DEFAULT_PRUNE_LOCKED:
                    _prune_stale_o9_stage_dirs_impl_locked(stage_root, root_pin=root_pin)
                else:
                    prune_fn(stage_root)
                root_phys = root_pin.physical_id
                if root_phys.is_link or not root_phys.is_dir:
                    return None
                if not USE_WIN32_HANDLES:
                    return _prepare_posix_slot_locked(stage_root, root_pin, pid)
                leaf = f"res-{pid}-{secrets.token_hex(16)}"
                cand = _canonical_stage_path(root_pin.resolved_path / leaf)
                cand_key, raw_key = _norm_stage_path(cand), _norm_stage_path(stage_root / leaf)
                if _is_slot_unavailable_locked(
                    cand, cand_key, root_pin, raw_key=raw_key, root_phys=root_phys, leaf=leaf, win32=True
                ):
                    return None

                def _on_win32_committed(
                    c_dir: Path, r_phys: PhysicalObjectId, c_phys: PhysicalObjectId,
                    p_cid: PhysicalObjectId, c_key: str, r_key: str,
                ) -> None:
                    _LIVE_O9_STAGE_DIRS.add(c_dir)
                    _LIVE_O9_STAGE_DIR_IDS[c_dir] = (r_phys, c_phys, p_cid)
                    _LIVE_O9_STAGED_FILES[c_dir] = {}
                    _LIVE_O9_WIN32_PARENT_LEAVES[(r_phys, c_dir.name.casefold())] = c_dir
                    _register_stage_aliases_locked(c_dir, c_key, r_key, win32=True)
                    _PROTECTED_FOREIGN_STAGE_PATHS.discard(c_key)

                return prepare_win32_stage_dir_locked(
                    stage_root, root_pin, cand, cand_key, raw_key, pid,
                    close_sub_fn=_close_exclusive_stage_subdir_handle, pin_empty_cand_fn=_pin_empty_cand_matches_locked,
                    use_2pc=_uses_default_win32_reclaim_hooks(), open_pinned_fn=open_pinned_scratch_dir,
                    revoke_pub_fn=_revoke_pub_owner_locked, delete_empty_fn=_delete_empty_stage_dir_for_rollback,
                    record_foreign_fn=_record_foreign_stage_path_locked, pid_is_alive_fn=pid_is_alive_os,
                    on_committed=_on_win32_committed, safe_stat_fn=_safe_stat_dir_phys,
                )
        except (BrainError, OSError):
            return None
    return cand
