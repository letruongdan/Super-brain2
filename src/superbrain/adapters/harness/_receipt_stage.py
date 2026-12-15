"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import threading
import weakref
from pathlib import Path
from typing import Any

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _acquire_run_lock_with_retry,
    _canonical_stage_path,
    _close_exclusive_stage_subdir_handle,
    _create_exclusive_stage_subdir,
    _delete_pinned_stage_dir_outcome_impl,
    _inspect_foreign_marker_state_impl,
    _inspect_stale_owner_entry_impl,
    _persist_foreign_marker_impl,
    _pin_empty_cand_matches_impl,
    _release_posix_slot_files_impl,
    _revoke_pub_owner_impl,
    _stage_pinned_regular_file_impl,
    _unlink_pinned_child_if_matches_impl,
    _verify_exclusive_stage_subdir_handle,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _delete_empty_pinned_stage_dir as _delete_empty_pinned_stage_dir,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _ensure_non_symlink_stage_dir as _ensure_non_symlink_stage_dir,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _entry_name_hash as _entry_name_hash,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _foreign_marker_name as _foreign_marker_name,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _is_valid_entry_basename as _is_valid_entry_basename,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _norm_stage_path as _norm_stage_path,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _pub_owner_marker_name as _pub_owner_marker_name,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _safe_stat_dir_phys as _safe_stat_dir_phys,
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
_RELEASED_O9_STAGE_PATHS: set[str] = set()
_PROTECTED_FOREIGN_STAGE_PATHS: set[str] = set()


def _has_exact_live_path(paths: set[Path] | dict[Path, Any], canon_dir: Path) -> bool:
    target = str(canon_dir)
    return canon_dir in paths and any(str(p) == target for p in paths)


def _cleanup_posix_slot_locked(
    stage_key: str,
    slot_info: tuple[Path, PhysicalObjectId, str] | None,
    files_to_clean: dict[str, PhysicalObjectId],
) -> None:
    """Merge and unlink tracked/pending POSIX flat files under ``_STAGE_LOCK``, saving retries."""
    pending = _PENDING_POSIX_CLEANUP.pop(stage_key, None)
    merged: dict[str, PhysicalObjectId] = dict(pending[3]) if pending is not None else {}
    merged.update(files_to_clean)
    eff_slot = slot_info or ((pending[0], pending[1], pending[2]) if pending is not None else None)
    if eff_slot is None or not merged:
        return
    remaining = _release_posix_slot_files_impl(
        eff_slot, merged, allowed_names=_ALLOWED_STAGE_CHILD_NAMES, open_pinned_fn=open_pinned_scratch_dir
    )
    if remaining:
        _PENDING_POSIX_CLEANUP[stage_key] = (*eff_slot, remaining)


def _is_protected_or_live_entry_locked(entry: Path, entry_canon: Path, root_pin: PinnedScratchDir) -> bool:
    return (
        entry in _LIVE_O9_STAGE_DIRS
        or entry_canon in _LIVE_O9_STAGE_DIRS
        or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin)
    )


def _is_slot_unavailable_locked(cand: Path, cand_key: str, root_pin: PinnedScratchDir) -> bool:
    return (
        cand in _LIVE_O9_STAGE_DIRS
        or cand in _LIVE_O9_POSIX_SLOTS
        or cand in _LIVE_O9_STAGE_DIR_IDS
        or cand_key in _RELEASED_O9_STAGE_PATHS
        or cand_key in _PENDING_POSIX_CLEANUP
        or _is_protected_foreign_stage_path_locked(cand, root_pin=root_pin)
    )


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
            target,
            payload,
            expected_parent_phys=expected_parent_phys,
            expected_existing_phys=existing_phys,
            require_exclusive_new=(existing_phys is None),
            on_created=_on_created,
            on_reclaimed=_on_reclaimed,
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
                    expected_parent, expected_parent_phys, track_name, del_phys,
                    open_pinned_fn=open_pinned_scratch_dir,
                )
    if stage_key in _RELEASED_O9_STAGE_PATHS:
        return None
    return target if ok else None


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


def stage_o9_runtime_file(stage_dir: Path, filename: str, payload: bytes) -> Path | None:
    """Stage ``filename`` safely into a registered Win32 dir, POSIX flat slot, or ad-hoc stage dir."""
    with _STAGE_LOCK:
        canon_dir = _canonical_stage_path(stage_dir)
        canon_key = _norm_stage_path(canon_dir)
        if (
            filename not in _ALLOWED_STAGE_CHILD_NAMES
            or canon_key in _RELEASED_O9_STAGE_PATHS
            or canon_key in _PENDING_POSIX_CLEANUP
        ):
            return None
        if not USE_WIN32_HANDLES and _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, canon_dir):
            if not _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir):
                return None
            slot_info = _LIVE_O9_POSIX_SLOTS[canon_dir]
            stage_root, expected_root_phys, slot_name = slot_info
            track_name = f"{slot_name}-{filename}"
            return _stage_registered_runtime_file_locked(
                canon_dir, filename, payload, target=stage_root / track_name, expected_parent=stage_root,
                expected_parent_phys=expected_root_phys, track_name=track_name, slot_info=slot_info,
            )
        if USE_WIN32_HANDLES and _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir):
            return _stage_live_win32_file_locked(canon_dir, filename, payload)
        if canon_dir in _LIVE_O9_POSIX_SLOTS or canon_dir in _LIVE_O9_STAGE_DIR_IDS or canon_dir in _LIVE_O9_STAGE_DIRS:
            return None
        target = canon_dir / filename
        ok, _ = _stage_pinned_regular_file_impl(target, payload)
        return target if ok else None


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Stage ``target_path`` exclusively in-place under ``_STAGE_LOCK``, binding live stage identity."""
    with _STAGE_LOCK:
        canon_dir = _canonical_stage_path(target_path.parent)
        canon_key = _norm_stage_path(canon_dir)
        if (
            canon_key in _RELEASED_O9_STAGE_PATHS
            or canon_key in _PENDING_POSIX_CLEANUP
            or canon_dir in _LIVE_O9_POSIX_SLOTS
        ):
            return False
        if USE_WIN32_HANDLES and _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir):
            return _stage_live_win32_file_locked(canon_dir, target_path.name, payload) is not None
        if canon_dir in _LIVE_O9_STAGE_DIR_IDS or canon_dir in _LIVE_O9_STAGE_DIRS:
            return False
        ok, _ = _stage_pinned_regular_file_impl(canon_dir / target_path.name, payload)
        return ok


def _persist_foreign_marker_locked(
    stage_root: Path,
    entry_name: str,
    *,
    root_pin: PinnedScratchDir | None = None,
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


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a registered O9 staging dir/slot using OS-capability-exact cleanup."""
    with _STAGE_LOCK:
        canon_dir = _canonical_stage_path(stage_dir)
        canon_key = _norm_stage_path(canon_dir)
        was_live = (
            _has_exact_live_path(_LIVE_O9_STAGE_DIRS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_STAGE_DIR_IDS, canon_dir)
            or _has_exact_live_path(_LIVE_O9_POSIX_SLOTS, canon_dir)
        )
        if not was_live and canon_key not in _PENDING_POSIX_CLEANUP:
            return
        entry_ids = _LIVE_O9_STAGE_DIR_IDS.pop(canon_dir, None)
        slot_info = _LIVE_O9_POSIX_SLOTS.pop(canon_dir, None)
        staged_files = _LIVE_O9_STAGED_FILES.pop(canon_dir, None) or {}
        _LIVE_O9_STAGE_DIRS.discard(canon_dir)
        _RELEASED_O9_STAGE_PATHS.add(canon_key)
        if not USE_WIN32_HANDLES:
            _cleanup_posix_slot_locked(canon_key, slot_info, staged_files)
            return
        if entry_ids is None:
            return
        _, expected_phys, expected_pub_cid = entry_ids
        parent_dir = canon_dir.parent
        pub_name = _pub_owner_marker_name(canon_dir.name)
        if (
            is_reparse_or_symlink(canon_dir)
            or not is_valid_non_symlink_dir(canon_dir)
            or _safe_stat_dir_phys(canon_dir) != expected_phys
            or not is_valid_non_symlink_dir(parent_dir)
        ):
            _record_foreign_stage_path_locked(canon_dir)
            return
        try:
            with open_pinned_scratch_dir(parent_dir) as root_pin:
                if not root_pin.verify_path_matches(parent_dir):
                    _record_foreign_stage_path_locked(canon_dir)
                    return
                revoked = _revoke_pub_owner_locked(
                    root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False
                )
                if not revoked or _delete_pinned_stage_dir_outcome(canon_dir, expected_phys) != "deleted":
                    _record_foreign_stage_path_locked(canon_dir, root_pin=root_pin)
                    return
        except (BrainError, OSError):
            _record_foreign_stage_path_locked(canon_dir)
            return


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_with_root_pin_locked(stage_root: Path, root_pin: PinnedScratchDir) -> None:
    if not USE_WIN32_HANDLES:
        return
    if not is_valid_non_symlink_dir(stage_root) or not root_pin.verify_path_matches(stage_root):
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
        pub_name = _pub_owner_marker_name(entry.name)
        owner_info = _inspect_stale_owner_entry_impl(
            root_pin, entry, entry_phys, pub_name, root_pin.resolved_path / pub_name,
            pid_is_alive_os, open_pinned_scratch_dir, allowed_names=_ALLOWED_STAGE_CHILD_NAMES,
        )
        if owner_info is None:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        owned_dead, pub_cid = owner_info
        if not owned_dead or pub_cid is None or _is_protected_or_live_entry_locked(entry, entry_canon, root_pin):
            continue
        if not is_valid_non_symlink_dir(entry) or _safe_stat_dir_phys(entry) != entry_phys:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        revoked = _revoke_pub_owner_locked(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=False)
        if not revoked or _delete_pinned_stage_dir_outcome(entry, entry_phys) != "deleted":
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue


def _prune_stale_o9_stage_dirs_impl_locked(
    stage_root: Path,
    *,
    root_pin: PinnedScratchDir | None = None,
) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    if root_pin is not None:
        _prune_with_root_pin_locked(stage_root, root_pin)
        return
    try:
        with open_pinned_scratch_dir(stage_root) as opened_pin:
            if not opened_pin.verify_path_matches(stage_root) or not opened_pin.acquire_run_lock():
                return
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
    root_phys = root_pin.physical_id
    root_stat_phys = _safe_stat_dir_phys(stage_root)
    if (
        root_stat_phys is None
        or root_stat_phys.is_link
        or not root_stat_phys.is_dir
        or root_stat_phys != root_phys
    ):
        return None
    slot_name = f"res-{pid}-{secrets.token_hex(16)}"
    cand = _canonical_stage_path(root_pin.resolved_path / slot_name)
    cand_key = _norm_stage_path(cand)
    if _is_slot_unavailable_locked(cand, cand_key, root_pin) or is_reparse_or_symlink(cand) or cand.exists():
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
                cand = _canonical_stage_path(root_pin.resolved_path / f"res-{pid}-{secrets.token_hex(16)}")
                cand_key = _norm_stage_path(cand)
                if _is_slot_unavailable_locked(cand, cand_key, root_pin):
                    return None
                sub_handle: int | None = None

                def _close_sub_handle() -> None:
                    nonlocal sub_handle
                    if sub_handle is not None:
                        cur_h = sub_handle
                        sub_handle = None
                        _close_exclusive_stage_subdir_handle(cur_h)

                try:
                    sub_handle, cand_phys = _create_exclusive_stage_subdir(root_pin, cand)
                except (BrainError, OSError):
                    return None
                pub_cid: PhysicalObjectId | None = None
                pub_name = _pub_owner_marker_name(cand.name)
                try:
                    if (
                        _safe_stat_dir_phys(cand) != cand_phys
                        or not is_valid_non_symlink_dir(cand)
                        or not _verify_exclusive_stage_subdir_handle(sub_handle, cand, cand_phys)
                    ):
                        _close_sub_handle()
                        _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                        return None
                    if not _pin_empty_cand_matches_locked(
                        root_pin, stage_root, cand, cand_phys, sub_handle
                    ):
                        raise OSError("stage dir drifted before owner marker")
                    pub_payload = (
                        f"{pid}\n{cand_phys.token()}\n{root_phys.token()}\n{_entry_name_hash(cand.name)}\n".encode()
                    )
                    _, pub_cid = root_pin.create_exclusive_regular_child(pub_name, pub_payload)
                    if not _pin_empty_cand_matches_locked(
                        root_pin, stage_root, cand, cand_phys, sub_handle
                    ):
                        raise OSError("stage dir drifted after owner marker")
                    _close_sub_handle()
                    _LIVE_O9_STAGE_DIRS.add(cand)
                    _LIVE_O9_STAGE_DIR_IDS[cand] = (root_phys, cand_phys, pub_cid)
                    _LIVE_O9_STAGED_FILES[cand] = {}
                    _PROTECTED_FOREIGN_STAGE_PATHS.discard(_norm_stage_path(cand))
                except BaseException as exc:
                    _close_sub_handle()
                    _LIVE_O9_STAGE_DIRS.discard(cand)
                    _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
                    _LIVE_O9_STAGED_FILES.pop(cand, None)
                    revoked = (
                        True
                        if pub_cid is None
                        else _revoke_pub_owner_locked(
                            root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=False
                        )
                    )
                    if (
                        revoked
                        and not is_reparse_or_symlink(cand)
                        and is_valid_non_symlink_dir(cand)
                        and _safe_stat_dir_phys(cand) == cand_phys
                    ):
                        if not _delete_empty_stage_dir_for_rollback(cand, cand_phys):
                            _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                    else:
                        _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                    if isinstance(exc, (BrainError, OSError)):
                        return None
                    raise
        except (BrainError, OSError):
            return None
    return cand
