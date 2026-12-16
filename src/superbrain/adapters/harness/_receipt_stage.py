"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import weakref
from collections.abc import Callable
from pathlib import Path

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _acquire_run_lock_with_retry,
    _canonical_stage_path,
    _delete_pinned_stage_dir_outcome_impl,
    _inspect_foreign_marker_state_impl,
    _inspect_stale_owner_entry_impl,
    _persist_foreign_marker_impl,
    _pin_empty_cand_matches_impl,
    _revoke_pub_owner_impl,
    _unlink_pinned_child_if_matches_impl,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _close_exclusive_stage_subdir_handle as _close_exclusive_stage_subdir_handle,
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
from superbrain.adapters.harness._receipt_stage_registry import (
    _LIVE_O9_POSIX_ROOT_SLOTS as _LIVE_O9_POSIX_ROOT_SLOTS,
)
from superbrain.adapters.harness._receipt_stage_registry import _LIVE_O9_POSIX_SLOTS as _LIVE_O9_POSIX_SLOTS
from superbrain.adapters.harness._receipt_stage_registry import _LIVE_O9_STAGE_DIR_IDS as _LIVE_O9_STAGE_DIR_IDS
from superbrain.adapters.harness._receipt_stage_registry import _LIVE_O9_STAGE_DIRS as _LIVE_O9_STAGE_DIRS
from superbrain.adapters.harness._receipt_stage_registry import _LIVE_O9_STAGED_FILES as _LIVE_O9_STAGED_FILES
from superbrain.adapters.harness._receipt_stage_registry import (
    _LIVE_O9_WIN32_PARENT_LEAVES as _LIVE_O9_WIN32_PARENT_LEAVES,
)
from superbrain.adapters.harness._receipt_stage_registry import _PENDING_POSIX_CLEANUP as _PENDING_POSIX_CLEANUP
from superbrain.adapters.harness._receipt_stage_registry import _PENDING_WIN32_CLEANUP as _PENDING_WIN32_CLEANUP
from superbrain.adapters.harness._receipt_stage_registry import _PENDING_WIN32_EMPTY_ONLY as _PENDING_WIN32_EMPTY_ONLY
from superbrain.adapters.harness._receipt_stage_registry import (
    _PENDING_WIN32_TRACKED_FILES,
    _cleanup_posix_slot_locked,
    _commit_posix_registration_locked,
    _commit_win32_registration_locked,
    _complete_win32_pending_cleanup_locked,
    _drop_win32_live_registration_locked,
    _has_exact_live_path,
    _lookup_stage_dir_locked,
    _resolve_release_target_locked,
    _rollback_posix_registration_locked,
    _rollback_win32_registration_locked,
    _stage_registered_runtime_file_impl_locked,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _PROTECTED_FOREIGN_STAGE_PATHS as _PROTECTED_FOREIGN_STAGE_PATHS,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _RELEASED_O9_POSIX_ROOT_SLOTS as _RELEASED_O9_POSIX_ROOT_SLOTS,
)
from superbrain.adapters.harness._receipt_stage_registry import _RELEASED_O9_STAGE_PATHS as _RELEASED_O9_STAGE_PATHS
from superbrain.adapters.harness._receipt_stage_registry import (
    _RELEASED_O9_WIN32_CASEFOLD as _RELEASED_O9_WIN32_CASEFOLD,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _RELEASED_O9_WIN32_PARENT_LEAVES as _RELEASED_O9_WIN32_PARENT_LEAVES,
)
from superbrain.adapters.harness._receipt_stage_registry import _STAGE_ALIAS_TO_CANON as _STAGE_ALIAS_TO_CANON
from superbrain.adapters.harness._receipt_stage_registry import _STAGE_CANON_TO_ALIASES as _STAGE_CANON_TO_ALIASES
from superbrain.adapters.harness._receipt_stage_registry import _STAGE_LOCK as _STAGE_LOCK
from superbrain.adapters.harness._receipt_stage_registry import (
    _STAGE_WIN32_ALIAS_CASEFOLD as _STAGE_WIN32_ALIAS_CASEFOLD,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _mark_released_aliases_locked as _mark_released_aliases_locked,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _register_stage_aliases_locked as _register_stage_aliases_locked,
)
from superbrain.adapters.harness._receipt_stage_win32_handles import (
    _clear_empty_scope_marker_locked,
    _drain_pending_win32_adhoc_unlinks,
    _drain_pending_win32_handles,
    _stage_adhoc_win32_file_locked,
    sweep_orphan_win32_reclaim_markers_locked,
)
from superbrain.adapters.harness._receipt_stage_win32_ops import (
    prepare_win32_stage_dir_locked,
    prune_win32_entry_locked,
    release_win32_stage_dir_locked,
    rollback_outer_win32_prepare_locked,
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
_DEFAULT_OPEN_PINNED_SCRATCH_DIR = open_pinned_scratch_dir
_DEFAULT_PIN_DELETE_REGULAR_CHILD = PinnedScratchDir.delete_regular_child


def _is_slot_unavailable_locked(
    cand: Path, cand_key: str, root_pin: PinnedScratchDir, *, raw_key: str,
    root_phys: PhysicalObjectId, leaf: str, win32: bool,
) -> bool:
    if (
        cand in _LIVE_O9_STAGE_DIRS or cand in _LIVE_O9_POSIX_SLOTS or cand in _LIVE_O9_STAGE_DIR_IDS
        or cand_key in _RELEASED_O9_STAGE_PATHS or raw_key in _RELEASED_O9_STAGE_PATHS
        or cand_key in _PENDING_POSIX_CLEANUP or raw_key in _PENDING_POSIX_CLEANUP
        or cand_key in _PENDING_WIN32_CLEANUP or raw_key in _PENDING_WIN32_CLEANUP
        or cand_key in _STAGE_ALIAS_TO_CANON or raw_key in _STAGE_ALIAS_TO_CANON
        or _is_protected_foreign_stage_path_locked(cand, root_pin=root_pin)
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


def _stage_registered_runtime_file_locked(
    stage_dir: Path, filename: str, payload: bytes, *, target: Path, expected_parent: Path,
    expected_parent_phys: PhysicalObjectId, track_name: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None = None,
) -> Path | None:
    """Stage an allowlisted runtime file under ``_STAGE_LOCK`` with parent binding and release-overlap cleanup."""
    return _stage_registered_runtime_file_impl_locked(
        stage_dir, filename, payload, target=target, expected_parent=expected_parent,
        expected_parent_phys=expected_parent_phys, track_name=track_name, slot_info=slot_info,
        use_win32=USE_WIN32_HANDLES, allowed_names=_ALLOWED_STAGE_CHILD_NAMES,
        open_pinned_fn=open_pinned_scratch_dir,
    )


def _stage_live_win32_file_locked(stage_dir: Path, filename: str, payload: bytes) -> Path | None:
    canon_dir = _canonical_stage_path(stage_dir)
    if filename not in _ALLOWED_STAGE_CHILD_NAMES or not _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir):
        return None
    expected_root_phys, expected_cand_phys, _ = _LIVE_O9_STAGE_DIR_IDS[canon_dir]
    if (
        not is_valid_non_symlink_dir(canon_dir.parent) or _safe_stat_dir_phys(canon_dir.parent) != expected_root_phys
    ):
        return None
    was_tracked = filename in (_LIVE_O9_STAGED_FILES.get(canon_dir) or {})
    accepted, staged = False, None
    try:
        staged = _stage_registered_runtime_file_locked(
            canon_dir, filename, payload, target=canon_dir / filename, expected_parent=canon_dir,
            expected_parent_phys=expected_cand_phys, track_name=filename,
        )
        if staged is None or not _clear_empty_scope_marker_locked(
            canon_dir.parent, canon_dir.name, expected_cand_phys, expected_root_phys, open_pinned_scratch_dir
        ):
            return None
        accepted = True
        return staged
    except (BrainError, OSError):
        return None
    finally:
        if not accepted and not was_tracked:
            tracked = _LIVE_O9_STAGED_FILES.get(canon_dir)
            staged_phys = tracked.get(filename) if tracked is not None else None
            if staged_phys is not None and _unlink_pinned_child_if_matches_impl(
                canon_dir, expected_cand_phys, filename, staged_phys, open_pinned_fn=open_pinned_scratch_dir
            ) and tracked is not None:
                tracked.pop(filename, None)


def stage_o9_runtime_file(stage_dir: Path, filename: str, payload: bytes) -> Path | None:
    """Stage ``filename`` safely into a registered Win32 dir, POSIX flat slot, or ad-hoc stage dir."""
    with _STAGE_LOCK:
        _drain_pending_win32_adhoc_unlinks(open_pinned_fn=open_pinned_scratch_dir)
        if filename not in _ALLOWED_STAGE_CHILD_NAMES:
            return None
        kind, canon_dir = _lookup_stage_dir_locked(stage_dir, use_win32=USE_WIN32_HANDLES)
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
        ok = _stage_adhoc_win32_file_locked(
            canon_dir, filename, payload, use_win32=USE_WIN32_HANDLES,
            open_pinned_fn=open_pinned_scratch_dir, allowed_names=_ALLOWED_STAGE_CHILD_NAMES,
        )
        return (canon_dir / filename) if ok else None


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Stage ``target_path`` exclusively in-place under ``_STAGE_LOCK``, binding live stage identity."""
    with _STAGE_LOCK:
        _drain_pending_win32_adhoc_unlinks(open_pinned_fn=open_pinned_scratch_dir)
        kind, canon_dir = _lookup_stage_dir_locked(target_path.parent, use_win32=USE_WIN32_HANDLES)
        if kind in {"reject", "live_posix"}:
            return False
        if kind == "live_win32":
            return _stage_live_win32_file_locked(canon_dir, target_path.name, payload) is not None
        return _stage_adhoc_win32_file_locked(
            canon_dir, target_path.name, payload, use_win32=USE_WIN32_HANDLES,
            open_pinned_fn=open_pinned_scratch_dir, allowed_names=_ALLOWED_STAGE_CHILD_NAMES,
        )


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


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a registered O9 staging dir/slot using OS-capability-exact cleanup."""
    with _STAGE_LOCK:
        _drain_pending_win32_handles()
        resolved = _resolve_release_target_locked(stage_dir, use_win32=USE_WIN32_HANDLES)
        if resolved is None:
            return
        canon_dir, canon_key = resolved
        pend_w = _PENDING_WIN32_CLEANUP.get(canon_key)
        pend_p = _PENDING_POSIX_CLEANUP.get(canon_key)
        was_live = (
            _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, canon_dir)
        )
        if not was_live and pend_p is None and pend_w is None:
            return
        if not USE_WIN32_HANDLES:
            slot_info = _LIVE_O9_POSIX_SLOTS.get(canon_dir)
            live_files = _LIVE_O9_STAGED_FILES.get(canon_dir) or {}
            merged: dict[str, PhysicalObjectId] = dict(pend_p[3]) if pend_p is not None else {}
            merged.update(live_files)
            eff_slot = slot_info or ((pend_p[0], pend_p[1], pend_p[2]) if pend_p is not None else None)
            if eff_slot is not None and merged:
                _PENDING_POSIX_CLEANUP[canon_key] = (*eff_slot, dict(merged))
            _mark_released_aliases_locked(canon_key, win32=False)
            if eff_slot is not None:
                _RELEASED_O9_POSIX_ROOT_SLOTS.add((eff_slot[1], eff_slot[2]))
                _LIVE_O9_POSIX_ROOT_SLOTS.pop((eff_slot[1], eff_slot[2]), None)
            _LIVE_O9_STAGED_FILES.pop(canon_dir, None)
            _LIVE_O9_STAGE_DIRS.discard(canon_dir)
            _LIVE_O9_POSIX_SLOTS.pop(canon_dir, None)
            if eff_slot is not None and merged:
                _cleanup_posix_slot_locked(
                    canon_key, eff_slot, merged,
                    allowed_names=_ALLOWED_STAGE_CHILD_NAMES, open_pinned_fn=open_pinned_scratch_dir,
                )
            return
        entry_ids = _LIVE_O9_STAGE_DIR_IDS.get(canon_dir)
        pending_entry = pend_w or ((canon_dir, *entry_ids, False) if entry_ids is not None else None)
        if pending_entry is None:
            return
        live_tracked = _LIVE_O9_STAGED_FILES.get(canon_dir)
        if live_tracked:
            _PENDING_WIN32_TRACKED_FILES.setdefault(canon_key, {}).update(live_tracked)
        _PENDING_WIN32_CLEANUP[canon_key] = pending_entry
        _mark_released_aliases_locked(canon_key, win32=True)
        _RELEASED_O9_WIN32_PARENT_LEAVES.add((pending_entry[1], canon_dir.name.casefold()))
        _LIVE_O9_WIN32_PARENT_LEAVES.pop((pending_entry[1], canon_dir.name.casefold()), None)
        _LIVE_O9_STAGED_FILES.pop(canon_dir, None)
        _LIVE_O9_STAGE_DIRS.discard(canon_dir)
        _LIVE_O9_STAGE_DIR_IDS.pop(canon_dir, None)
        release_win32_stage_dir_locked(
            canon_dir, canon_key, pending_entry, _pub_owner_marker_name(canon_dir.name),
            frozenset() if canon_key in _PENDING_WIN32_EMPTY_ONLY else _ALLOWED_STAGE_CHILD_NAMES,
            _PENDING_WIN32_CLEANUP, use_2pc=_uses_default_win32_reclaim_hooks(),
            open_pinned_fn=open_pinned_scratch_dir, revoke_pub_fn=_revoke_pub_owner_locked,
            delete_outcome_fn=_delete_pinned_stage_dir_outcome, record_foreign_fn=_record_foreign_stage_path_locked,
            pid_is_alive_fn=pid_is_alive_os, safe_stat_fn=_safe_stat_dir_phys,
            empty_only_keys=_PENDING_WIN32_EMPTY_ONLY, delete_empty_fn=_delete_empty_stage_dir_for_rollback,
            tracked_files_map=_PENDING_WIN32_TRACKED_FILES,
        )


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_with_root_pin_locked(stage_root: Path, root_pin: PinnedScratchDir) -> None:
    if (
        not USE_WIN32_HANDLES or not is_valid_non_symlink_dir(stage_root)
        or not root_pin.verify_path_matches(stage_root)
    ):
        return
    use_2pc = _uses_default_win32_reclaim_hooks()
    for p_key, p_entry in list(_PENDING_WIN32_CLEANUP.items()):
        if p_entry[1] != root_pin.physical_id:
            continue
        if not release_win32_stage_dir_locked(
            p_entry[0], p_key, p_entry, _pub_owner_marker_name(p_entry[0].name),
            frozenset() if p_key in _PENDING_WIN32_EMPTY_ONLY else _ALLOWED_STAGE_CHILD_NAMES, _PENDING_WIN32_CLEANUP,
            use_2pc=use_2pc, open_pinned_fn=open_pinned_scratch_dir, revoke_pub_fn=_revoke_pub_owner_locked,
            delete_outcome_fn=_delete_pinned_stage_dir_outcome, record_foreign_fn=_record_foreign_stage_path_locked,
            pid_is_alive_fn=pid_is_alive_os, safe_stat_fn=_safe_stat_dir_phys, pinned_root=root_pin,
            empty_only_keys=_PENDING_WIN32_EMPTY_ONLY, delete_empty_fn=_delete_empty_stage_dir_for_rollback,
            tracked_files_map=_PENDING_WIN32_TRACKED_FILES,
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
        if (
            entry in _LIVE_O9_STAGE_DIRS or entry_canon in _LIVE_O9_STAGE_DIRS
            or _norm_stage_path(entry_canon) in _PENDING_WIN32_CLEANUP
            or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin)
        ):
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
            use_2pc=use_2pc, inspect_owner_fn=_inspect_stale_owner_entry_impl, open_pinned_fn=open_pinned_scratch_dir,
            revoke_pub_fn=_revoke_pub_owner_locked, delete_outcome_fn=_delete_pinned_stage_dir_outcome,
            record_foreign_fn=_record_foreign_stage_path_locked, pid_is_alive_fn=pid_is_alive_os,
            safe_stat_fn=_safe_stat_dir_phys, delete_empty_fn=_delete_empty_stage_dir_for_rollback,
        ):
            return
    sweep_orphan_win32_reclaim_markers_locked(
        entries, root_pin, _LIVE_O9_STAGE_DIRS, _PENDING_WIN32_CLEANUP, pid_is_alive_os
    )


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
        _drain_pending_win32_handles()
        _prune_stale_o9_stage_dirs_locked(stage_root)


def _prepare_posix_slot_locked(
    stage_root: Path, root_pin: PinnedScratchDir, pid: int,
    *, on_committed: Callable[[Path, str, str, PhysicalObjectId, str], None] | None = None,
) -> Path | None:
    root_phys, root_stat_phys = root_pin.physical_id, _safe_stat_dir_phys(stage_root)
    if root_stat_phys is None or root_stat_phys.is_link or not root_stat_phys.is_dir or root_stat_phys != root_phys:
        return None
    slot_name = f"res-{pid}-{secrets.token_hex(16)}"
    cand = _canonical_stage_path(root_pin.resolved_path / slot_name)
    cand_key, raw_key = _norm_stage_path(cand), _norm_stage_path(stage_root / slot_name)
    if (
        _is_slot_unavailable_locked(
            cand, cand_key, root_pin, raw_key=raw_key, root_phys=root_phys, leaf=slot_name, win32=False
        ) or is_reparse_or_symlink(cand) or cand.exists()
    ):
        return None
    with os.scandir(root_pin.resolved_path) as it:
        prefix = f"{slot_name}-"
        if any(e.name == slot_name or e.name.startswith(prefix) for e in it):
            return None
    if not root_pin.verify_path_matches(stage_root):
        return None
    if on_committed is not None:
        on_committed(cand, cand_key, raw_key, root_phys, slot_name)
    _commit_posix_registration_locked(
        cand, cand_key, raw_key, root_pin.resolved_path, root_phys, slot_name,
        reg_alias_fn=_register_stage_aliases_locked,
    )
    return cand


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory (Win32) or flat exclusive slot (POSIX)."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    pid, use_2pc = os.getpid(), True
    committed_posix: tuple[Path, str, str, PhysicalObjectId, str] | None = None
    committed_win32: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, str, str] | None = None

    def _on_posix_committed(c_dir: Path, c_key: str, r_key: str, r_phys: PhysicalObjectId, s_name: str) -> None:
        nonlocal committed_posix
        committed_posix = (c_dir, c_key, r_key, r_phys, s_name)
    def _on_win32_committed(
        c_dir: Path, r_phys: PhysicalObjectId, c_phys: PhysicalObjectId, p_cid: PhysicalObjectId, c_key: str, r_key: str
    ) -> None:
        nonlocal committed_win32
        committed_win32 = (c_dir, r_phys, c_phys, p_cid, c_key, r_key)
        _commit_win32_registration_locked(
            c_dir, r_phys, c_phys, p_cid, c_key, r_key, reg_alias_fn=_register_stage_aliases_locked
        )
    def _on_win32_rollback_reg(c_dir: Path, r_phys: PhysicalObjectId, c_key: str, r_key: str) -> None:
        nonlocal committed_win32
        committed_win32 = None
        _rollback_win32_registration_locked(c_dir, c_key, r_key, r_phys)
    def _on_win32_pending(
        c_dir: Path, r_phys: PhysicalObjectId, c_phys: PhysicalObjectId,
        p_cid: PhysicalObjectId | None, c_key: str, r_key: str,
    ) -> None:
        _complete_win32_pending_cleanup_locked(
            c_dir, r_phys, c_phys, p_cid, c_key, r_key, empty_only_set=_PENDING_WIN32_EMPTY_ONLY,
            pending_cleanup=_PENDING_WIN32_CLEANUP, released_leaves=_RELEASED_O9_WIN32_PARENT_LEAVES,
            released_paths=_RELEASED_O9_STAGE_PATHS, released_casefold=_RELEASED_O9_WIN32_CASEFOLD,
            canon_to_aliases=_STAGE_CANON_TO_ALIASES, mark_aliases_fn=_mark_released_aliases_locked,
            drop_live_fn=_drop_win32_live_registration_locked,
        )
    def _unwind_aborted() -> None:
        with _STAGE_LOCK:
            if committed_posix is not None:
                _rollback_posix_registration_locked(*committed_posix)
            if committed_win32 is not None:
                c_dir, r_phys, c_phys, p_cid, c_key, r_key = committed_win32
                rb_resolved = False
                try:
                    _rollback_win32_registration_locked(c_dir, c_key, r_key, r_phys)
                    rb_resolved = rollback_outer_win32_prepare_locked(
                        stage_root, committed_win32, use_2pc=use_2pc, open_pinned_fn=open_pinned_scratch_dir,
                        revoke_pub_fn=_revoke_pub_owner_locked, delete_empty_fn=_delete_empty_stage_dir_for_rollback,
                        pid_is_alive_fn=pid_is_alive_os, record_foreign_fn=_record_foreign_stage_path_locked,
                        safe_stat_fn=_safe_stat_dir_phys,
                    )
                finally:
                    if not rb_resolved:
                        _on_win32_pending(c_dir, r_phys, c_phys, p_cid, c_key, r_key)

    result: Path | None = None
    try:
        with _STAGE_LOCK:
            _drain_pending_win32_handles()
            use_2pc = _uses_default_win32_reclaim_hooks()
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
                    result = _prepare_posix_slot_locked(stage_root, root_pin, pid, on_committed=_on_posix_committed)
                else:
                    leaf = f"res-{pid}-{secrets.token_hex(16)}"
                    cand = _canonical_stage_path(root_pin.resolved_path / leaf)
                    cand_key, raw_key = _norm_stage_path(cand), _norm_stage_path(stage_root / leaf)
                    if not _is_slot_unavailable_locked(
                        cand, cand_key, root_pin, raw_key=raw_key, root_phys=root_phys, leaf=leaf, win32=True
                    ):
                        result = prepare_win32_stage_dir_locked(
                            stage_root, root_pin, cand, cand_key, raw_key, pid, use_2pc=use_2pc,
                            close_sub_fn=_close_exclusive_stage_subdir_handle,
                            pin_empty_cand_fn=_pin_empty_cand_matches_locked,
                            open_pinned_fn=open_pinned_scratch_dir, revoke_pub_fn=_revoke_pub_owner_locked,
                            delete_empty_fn=_delete_empty_stage_dir_for_rollback, pid_is_alive_fn=pid_is_alive_os,
                            record_foreign_fn=_record_foreign_stage_path_locked, on_committed=_on_win32_committed,
                            on_rollback_registry=_on_win32_rollback_reg, on_pending_cleanup=_on_win32_pending,
                            safe_stat_fn=_safe_stat_dir_phys,
                        )
        return result
    except BaseException as exc:
        _unwind_aborted()
        if isinstance(exc, (BrainError, OSError)):
            return None
        raise
