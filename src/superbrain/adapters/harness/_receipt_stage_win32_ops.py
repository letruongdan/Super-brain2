"""Win32 stage release, stale-dir pruning, and exclusive prepare orchestration helpers."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import Literal

import superbrain.adapters.harness._receipt_stage_win32_handles as hw
from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _create_exclusive_stage_subdir,
    _entry_name_hash,
    _norm_stage_path,
    _OpenPinnedFn,
    _pub_owner_marker_name,
    _verify_exclusive_stage_subdir_handle,
)
from superbrain.adapters.harness._receipt_stage_registry import _demote_transient_unsafe, _probe_stage_dir_status
from superbrain.adapters.harness._receipt_stage_win32 import (
    _classify_clean_win32_stage_dir,
    _parse_pub_bytes_adapter,
    _safe_stat,
    reclaim_win32_stage_dir_2pc,
)
from superbrain.adapters.harness._receipt_stage_win32_absent import _cleanup_absent_win32_dir
from superbrain.adapters.harness._receipt_stage_win32_child import (
    _has_pending_adhoc_for_dir,
    _release_win32_non_2pc_locked,
    _retire_in_place_adhoc_for_dir,
    _unlink_verified_tracked_children,
)
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir, is_reparse_or_symlink, is_valid_non_symlink_dir
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_PendingEntry = tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]
_StatFn = Callable[[Path], PhysicalObjectId | None]


def _cleanup_stage_markers(
    root_pin: PinnedScratchDir, entry_name: str, expected_phys: PhysicalObjectId,
) -> Literal["deleted", "missing", "error", "foreign"]:
    r_res = hw._cleanup_matching_marker(root_pin, hw._reclaim_owner_marker_name(entry_name), entry_name, expected_phys)
    e_res = hw._cleanup_empty_scope(root_pin, entry_name, expected_phys)
    if "error" in {r_res, e_res}:
        return "error"
    return "foreign" if "foreign" in {r_res, e_res} else ("deleted" if "deleted" in {r_res, e_res} else "missing")


def _classify_initial_win32_dir(
    canon_dir: Path, expected_phys: PhysicalObjectId, safe_stat_fn: _StatFn,
) -> Literal["present", "absent", "foreign", "inconclusive"]:
    probe = _probe_stage_dir_status(
        canon_dir, valid_dir_fn=is_valid_non_symlink_dir, reparse_fn=is_reparse_or_symlink
    )
    if probe == "transient":
        return "inconclusive"
    if probe != "dir":
        return probe
    cur_phys = safe_stat_fn(canon_dir)
    return "inconclusive" if cur_phys is None else ("foreign" if cur_phys != expected_phys else "present")


def release_win32_stage_dir_locked(
    canon_dir: Path, canon_key: str, pending_entry: _PendingEntry, pub_name: str,
    allowed_names: frozenset[str], pending_cleanup: dict[str, _PendingEntry], *, use_2pc: bool,
    open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_outcome_fn: Callable[[Path, PhysicalObjectId], StageDeleteOutcome],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: _StatFn = _safe_stat, pinned_root: PinnedScratchDir | None = None,
    empty_only_keys: set[str] | None = None, delete_empty_fn: Callable[[Path, PhysicalObjectId], bool] | None = None,
    tracked_files_map: dict[str, dict[str, PhysicalObjectId]] | None = None,
) -> bool:
    """Execute or retry Win32 stage release, preserving ``pending_cleanup`` if guard write or I/O fails."""
    _, root_phys, expected_phys, expected_pub_cid, pub_revoked = pending_entry
    parent_dir = canon_dir.parent
    pending_cleanup[canon_key] = pending_entry

    def _pop_pending(*, dir_deleted: bool = False) -> None:
        pending_cleanup.pop(canon_key, None)
        if empty_only_keys is not None:
            empty_only_keys.discard(canon_key)
        if tracked_files_map is not None:
            tracked_files_map.pop(canon_key, None)
        _retire_in_place_adhoc_for_dir(expected_phys, dir_deleted=dir_deleted)
    def _on_pub_committed() -> None:
        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, True)
    tracked_child_ids = tracked_files_map.get(canon_key) if tracked_files_map is not None else None
    scope_tracked_ids: dict[str, PhysicalObjectId] | None = None
    owner_verified_flag = False
    def _mark_owner_verified() -> None:
        nonlocal owner_verified_flag
        owner_verified_flag = True
    def _abort_foreign(root_pin: PinnedScratchDir) -> bool:
        def _record() -> bool:
            if (owner_verified_flag and scope_tracked_ids) or tracked_child_ids:
                state = _classify_initial_win32_dir(canon_dir, expected_phys, safe_stat_fn)
                if state == "inconclusive" or (
                    state == "present" and owner_verified_flag and scope_tracked_ids
                    and not _unlink_verified_tracked_children(
                        canon_dir, expected_phys, scope_tracked_ids, open_pinned_fn=open_pinned_fn
                    )
                ):
                    return True
            if _has_pending_adhoc_for_dir(expected_phys):
                return True
            ok = record_foreign_fn(canon_dir, root_pin=root_pin)
            if ok:
                _pop_pending()
            return ok
        return hw._foreign_unless_live_owner(
            root_pin, pub_name, canon_dir.name, expected_phys, pid_is_alive_fn, ignore_own_pid=True, on_foreign=_record,
        )

    try:
        if pinned_root is None and not is_valid_non_symlink_dir(parent_dir):
            return True
        cm = nullcontext(pinned_root) if pinned_root is not None else open_pinned_fn(parent_dir)
        with cm as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(parent_dir):
                return True
            init_state = _classify_initial_win32_dir(canon_dir, expected_phys, safe_stat_fn)
            if init_state in {"inconclusive", "foreign"}:
                return True if init_state == "inconclusive" else _abort_foreign(root_pin)
            if init_state == "absent":
                return _cleanup_absent_win32_dir(
                    root_pin, canon_dir, canon_key, root_phys, expected_phys, expected_pub_cid, pub_revoked,
                    pub_name, pending_cleanup, revoke_pub_fn=revoke_pub_fn, pid_is_alive_fn=pid_is_alive_fn,
                    cleanup_markers_fn=_cleanup_stage_markers, pop_fn=_pop_pending, abort_fn=_abort_foreign,
                )
            e_status, _ = hw._inspect_owner_marker_child(
                root_pin, hw._empty_scope_marker_name(canon_dir.name), canon_dir.name, expected_phys
            )
            if e_status == "error":
                return True
            if e_status == "foreign":
                return _abort_foreign(root_pin)
            effective_allowed = frozenset() if e_status == "valid" else allowed_names
            scope_tracked_ids = tracked_child_ids if e_status in {"valid", "missing"} else None
            if expected_pub_cid is None:
                p_status, disk_pub_cid = hw._inspect_owner_marker_child(
                    root_pin, pub_name, canon_dir.name, expected_phys, pid_is_alive_fn=pid_is_alive_fn
                )
                if p_status in {"error", "alive"}:
                    return True
                if p_status == "foreign":
                    return _abort_foreign(root_pin)
                if p_status == "valid" and disk_pub_cid is not None:
                    expected_pub_cid, effective_pub_revoked = disk_pub_cid, False
                    pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, False)
                else:
                    r_st, _ = hw._inspect_matching_reclaim_marker(
                        root_pin, canon_dir.name, expected_phys, pid_is_alive_fn=pid_is_alive_fn
                    )
                    if r_st in {"error", "alive"}:
                        return True
                    if r_st == "valid":
                        effective_pub_revoked = True
                    elif empty_only_keys is not None and canon_key in empty_only_keys:
                        effective_pub_revoked = True
                    else:
                        effective_pub_revoked = False
            else:
                effective_pub_revoked = pub_revoked
                if pub_revoked:
                    pub_state, pub_cid = _demote_transient_unsafe(
                        *hw._inspect_regular_safe(root_pin, pub_name), root_pin.resolved_path / pub_name,
                        reparse_fn=is_reparse_or_symlink,
                    )
                    if pub_state == "error":
                        return True
                    if pub_state == "valid" and pub_cid == expected_pub_cid:
                        effective_pub_revoked = False
                        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, False)
                    elif pub_state == "missing":
                        effective_pub_revoked = True
                    else:
                        return _abort_foreign(root_pin)
            if use_2pc:
                outcome = reclaim_win32_stage_dir_2pc(
                    root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid=expected_pub_cid,
                    allowed_names=effective_allowed, check_dead_pid=False,
                    pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
                    open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn, revoke_pub=not effective_pub_revoked,
                    on_pub_committed=_on_pub_committed, tracked_child_ids=scope_tracked_ids,
                    on_owner_verified=_mark_owner_verified, check_reclaim_liveness=True,
                )
                if outcome == "deleted":
                    e_rc = hw._cleanup_empty_scope(root_pin, canon_dir.name, expected_phys)
                    if e_rc == "error":
                        return True
                    if e_rc == "foreign":
                        return _abort_foreign(root_pin)
                    _pop_pending(dir_deleted=True)
                elif outcome == "foreign_untouched":
                    return _abort_foreign(root_pin)
                elif outcome == "partial_failed":
                    dir_cls = _classify_initial_win32_dir(canon_dir, expected_phys, safe_stat_fn)
                    if dir_cls == "present":
                        c_cls = _classify_clean_win32_stage_dir(
                            canon_dir, expected_phys, effective_allowed, open_pinned_fn=open_pinned_fn,
                            safe_stat_fn=safe_stat_fn, tracked_child_ids=scope_tracked_ids,
                        )
                        if c_cls == "absent":
                            return _cleanup_absent_win32_dir(
                                root_pin, canon_dir, canon_key, root_phys, expected_phys, expected_pub_cid,
                                effective_pub_revoked, pub_name, pending_cleanup, revoke_pub_fn=revoke_pub_fn,
                                pid_is_alive_fn=pid_is_alive_fn, cleanup_markers_fn=_cleanup_stage_markers,
                                pop_fn=lambda: _pop_pending(dir_deleted=True), abort_fn=_abort_foreign,
                            )
                        if c_cls == "foreign":
                            return _abort_foreign(root_pin)
                    elif dir_cls == "foreign" or (
                        dir_cls == "absent"
                        and hw._cleanup_empty_scope(root_pin, canon_dir.name, expected_phys) == "foreign"
                    ):
                        return _abort_foreign(root_pin)
                return True
            return _release_win32_non_2pc_locked(
                root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, effective_pub_revoked,
                effective_allowed, scope_tracked_ids, empty_scope_valid=(e_status == "valid"),
                open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn, delete_outcome_fn=delete_outcome_fn,
                delete_empty_fn=delete_empty_fn, safe_stat_fn=safe_stat_fn,
                is_clean_false_fn=lambda t, p, al, opf, sc: _is_clean_false(t, p, al, opf, safe_stat_fn, sc),
                inspect_reclaim_fn=lambda rp, en, ep: hw._inspect_matching_reclaim_marker(
                    rp, en, ep, pid_is_alive_fn=pid_is_alive_fn
                ), cleanup_markers_fn=_cleanup_stage_markers,
                on_pub_committed_fn=_on_pub_committed, on_owner_verified_fn=_mark_owner_verified,
                pop_pending_fn=lambda: _pop_pending(dir_deleted=True), abort_foreign_fn=_abort_foreign,
            )
    except (BrainError, OSError):
        return True
def _record_prune_pending(
    pending_cleanup: dict[str, _PendingEntry] | None, root_pin: PinnedScratchDir,
    entry: Path, entry_phys: PhysicalObjectId,
) -> bool:
    if pending_cleanup is None:
        return False
    canon_entry = root_pin.resolved_path / entry.name
    pending_cleanup[_norm_stage_path(canon_entry)] = (canon_entry, root_pin.physical_id, entry_phys, None, True)
    return True


def prune_win32_entry_locked(
    root_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId, pub_name: str,
    allowed_names: frozenset[str], *, use_2pc: bool,
    inspect_owner_fn: Callable[..., tuple[bool, PhysicalObjectId | None] | None], open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool], delete_outcome_fn: Callable[[Path, PhysicalObjectId], StageDeleteOutcome],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: _StatFn = _safe_stat, delete_empty_fn: Callable[[Path, PhysicalObjectId], bool] | None = None,
    pending_cleanup: dict[str, _PendingEntry] | None = None,
) -> bool:
    """Prune one Win32 stale dir via 2PC or verified hooks; return False to halt scan on guard/marker error."""
    def _guard_foreign() -> bool:
        return hw._foreign_unless_live_owner(
            root_pin, pub_name, entry.name, entry_phys, pid_is_alive_fn,
            ignore_own_pid=False, on_foreign=lambda: record_foreign_fn(entry, root_pin=root_pin),
        )
    def _post_delete_markers() -> bool:
        rc_st = _cleanup_stage_markers(root_pin, entry.name, entry_phys)
        if rc_st == "foreign":
            return _guard_foreign()
        return _record_prune_pending(pending_cleanup, root_pin, entry, entry_phys) if rc_st == "error" else True

    e_name = hw._empty_scope_marker_name(entry.name)
    e_status, _ = hw._inspect_owner_marker_child(root_pin, e_name, entry.name, entry_phys)
    if e_status in {"error", "foreign"}:
        return True if e_status == "error" else _guard_foreign()
    effective_allowed = frozenset() if e_status == "valid" else allowed_names
    if use_2pc:
        outcome = reclaim_win32_stage_dir_2pc(
            root_pin, entry, entry_phys, pub_name, expected_pub_cid=None, allowed_names=effective_allowed,
            check_dead_pid=True, pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
            open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn, defer_own_pid_on_dirty=True,
        )
        if outcome == "deleted":
            return _post_delete_markers()
        if outcome == "foreign_untouched":
            return _guard_foreign()
        if outcome == "partial_failed":
            dir_cls = _classify_initial_win32_dir(entry, entry_phys, safe_stat_fn)
            if dir_cls == "present":
                c_cls = _classify_clean_win32_stage_dir(
                    entry, entry_phys, effective_allowed, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
                )
                if c_cls == "foreign":
                    return _guard_foreign()
                if c_cls != "absent":
                    return True
                dir_cls = "absent"
            if dir_cls == "foreign":
                return _guard_foreign()
            if dir_cls != "absent":
                return True
            pub_st, pub_cid = hw._inspect_owner_marker_child(
                root_pin, pub_name, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=False
            )
            rec_st, _ = hw._inspect_matching_reclaim_marker(
                root_pin, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=False
            )
            if pub_st == "foreign" or rec_st == "foreign":
                return _guard_foreign()
            if pub_st == "alive" or rec_st == "alive":
                return True
            if pub_st == "valid" and pub_cid is not None and rec_st == "missing":
                if not revoke_pub_fn(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=True):
                    return _record_prune_pending(pending_cleanup, root_pin, entry, entry_phys)
                return _post_delete_markers()
            if pub_st == "missing" and rec_st == "missing":
                return _post_delete_markers()
            if rec_st == "valid" and hw._cleanup_empty_scope(root_pin, entry.name, entry_phys) == "foreign":
                return _guard_foreign()
            return _record_prune_pending(pending_cleanup, root_pin, entry, entry_phys)
        return True
    owner_info = inspect_owner_fn(
        root_pin, entry, entry_phys, pub_name, root_pin.resolved_path / pub_name,
        pid_is_alive_fn, open_pinned_fn, allowed_names=effective_allowed,
    )
    r_status, r_cid = hw._inspect_matching_reclaim_marker(
        root_pin, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=False
    )
    if r_status in {"error", "alive"}:
        return True
    if owner_info is None:
        p_status, p_cid = hw._inspect_owner_marker_child(
            root_pin, pub_name, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=False
        )
        if p_status in {"error", "alive"}:
            return True
        if p_status == "valid" and p_cid is not None and r_status != "foreign" and (
            _classify_initial_win32_dir(entry, entry_phys, safe_stat_fn) == "absent"
        ):  # dir gone and its pub owner verified dead: reconcile markers, it is not foreign content
            if not revoke_pub_fn(root_pin, entry, entry_phys, pub_name, p_cid, allow_missing=True):
                return _record_prune_pending(pending_cleanup, root_pin, entry, entry_phys)
            return _post_delete_markers()
        if p_status != "missing" or r_status != "valid" or r_cid is None:
            return _guard_foreign()
    else:
        owned_dead, pub_cid = owner_info
        if not owned_dead or pub_cid is None:
            return True
        if r_status == "foreign":
            return _guard_foreign()
        dir_cls = _classify_initial_win32_dir(entry, entry_phys, safe_stat_fn)
        if dir_cls in {"inconclusive", "foreign"}:
            return True if dir_cls == "inconclusive" else _guard_foreign()
        # verified dead owner: a dir that vanished only leaves pub/markers to reconcile, never foreign content
        if not revoke_pub_fn(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=dir_cls == "absent"):
            absent = dir_cls == "absent"
            return _record_prune_pending(pending_cleanup, root_pin, entry, entry_phys) if absent else _guard_foreign()
    dir_cls = _classify_initial_win32_dir(entry, entry_phys, safe_stat_fn)
    if dir_cls in {"inconclusive", "absent"}:
        return True if dir_cls == "inconclusive" else _post_delete_markers()
    if dir_cls != "present":
        return _guard_foreign()
    if effective_allowed == frozenset() and delete_empty_fn is not None:
        if not delete_empty_fn(entry, entry_phys):
            d_cls = _classify_initial_win32_dir(entry, entry_phys, safe_stat_fn)
            if d_cls == "present":
                c_cls2 = _classify_clean_win32_stage_dir(
                    entry, entry_phys, effective_allowed, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
                )
                if c_cls2 == "absent":
                    return _post_delete_markers()
                return _guard_foreign() if c_cls2 == "foreign" else True
            if d_cls == "absent":
                return _post_delete_markers()
            return _guard_foreign() if d_cls == "foreign" else True
    elif delete_outcome_fn(entry, entry_phys) != "deleted":
        return _guard_foreign()
    return _post_delete_markers()


def rollback_win32_prepare_locked(
    root_pin: PinnedScratchDir, cand: Path, cand_phys: PhysicalObjectId, pub_name: str,
    pub_cid: PhysicalObjectId | None, *, use_2pc: bool, open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool], delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
    pub_unknown: bool = False,
    pub_foreign: bool = False,
) -> bool:
    """Roll back an aborted Win32 prepare via 2PC or empty fallback; return False if cleanup remains pending."""
    if pub_unknown:
        return False
    rec_st, _ = hw._inspect_matching_reclaim_marker(
        root_pin, cand.name, cand_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=True
    )
    if rec_st in {"error", "alive"}:
        return False
    def _foreign() -> bool:
        return bool(record_foreign_fn(cand, root_pin=root_pin))
    if pub_foreign:
        return _foreign()
    if pub_cid is None:
        pub_cid, pub_unknown, pub_foreign = hw._inspect_pub_for_rollback(
            root_pin, pub_name, cand.name, cand_phys, pid_is_alive_fn
        )
        if pub_unknown:
            return False
        if pub_foreign:
            return _foreign()
    if rec_st == "foreign":
        return _foreign()
    def _marker_outcome(rc_state: str) -> bool:
        return False if rc_state == "error" else (_foreign() if rc_state == "foreign" else True)
    reconcile_absent_after_partial = False
    if pub_cid is not None and use_2pc:
        outcome = reclaim_win32_stage_dir_2pc(
            root_pin, cand, cand_phys, pub_name, expected_pub_cid=pub_cid, allowed_names=frozenset(),
            check_dead_pid=True, pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
            open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn, check_reclaim_liveness=True,
        )
        if outcome == "deleted":
            return _marker_outcome(hw._cleanup_empty_scope(root_pin, cand.name, cand_phys))
        if outcome == "foreign_untouched":
            return _foreign()
        dir_cls = _classify_initial_win32_dir(cand, cand_phys, safe_stat_fn)
        if outcome == "partial_failed":
            if dir_cls == "present":
                c_cls = _classify_clean_win32_stage_dir(
                    cand, cand_phys, frozenset(), open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
                )
                if c_cls == "foreign":
                    return _foreign()
                if c_cls != "absent":
                    return False
                dir_cls = "absent"
                reconcile_absent_after_partial = True
            elif dir_cls == "absent":
                return _foreign() if hw._cleanup_empty_scope(root_pin, cand.name, cand_phys) == "foreign" else False
            else:
                return _foreign() if dir_cls == "foreign" else False
        if not reconcile_absent_after_partial and not (outcome == "transient_untouched" and dir_cls == "absent"):
            return False
    else:
        dir_cls = _classify_initial_win32_dir(cand, cand_phys, safe_stat_fn)
    if dir_cls in {"inconclusive", "foreign"}:
        return False if dir_cls == "inconclusive" else _foreign()
    if dir_cls == "absent":
        if reconcile_absent_after_partial:
            r_st, _ = hw._inspect_matching_reclaim_marker(
                root_pin, cand.name, cand_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=True
            )
            if r_st in {"error", "alive"}:
                return False
            if r_st == "foreign":
                return _foreign()
        pub_probe, _ = _demote_transient_unsafe(
            *hw._inspect_regular_safe(root_pin, pub_name), root_pin.resolved_path / pub_name,
            reparse_fn=is_reparse_or_symlink,
        )
        if pub_probe == "error":
            return False
        already_revoked = (rec_st == "valid" or reconcile_absent_after_partial) and pub_probe == "missing"
        if pub_cid is not None and not already_revoked and not revoke_pub_fn(
            root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=True
        ):
            return False
        return _marker_outcome(_cleanup_stage_markers(root_pin, cand.name, cand_phys))
    try:
        with os.scandir(cand) as it:
            if any(True for _ in it):
                return _foreign()
    except OSError:
        return False
    if pub_cid is not None and not revoke_pub_fn(root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=False):
        return _foreign()
    if not delete_empty_fn(cand, cand_phys):
        c_cls = _classify_clean_win32_stage_dir(
            cand, cand_phys, frozenset(), open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
        )
        return _foreign() if c_cls == "foreign" else (
            _marker_outcome(_cleanup_stage_markers(root_pin, cand.name, cand_phys)) if c_cls == "absent" else False
        )
    return _marker_outcome(_cleanup_stage_markers(root_pin, cand.name, cand_phys))


def _is_clean_false(
    target: Path, phys: PhysicalObjectId, allowed: frozenset[str], open_pinned_fn: _OpenPinnedFn,
    safe_stat_fn: _StatFn, tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None,
) -> bool:
    return _classify_clean_win32_stage_dir(
        target, phys, allowed, open_pinned_fn=open_pinned_fn,
        safe_stat_fn=safe_stat_fn, tracked_child_ids=tracked_child_ids,
    ) == "foreign"


def prepare_win32_stage_dir_locked(
    stage_root: Path, root_pin: PinnedScratchDir, cand: Path, cand_key: str, raw_key: str, pid: int, *,
    close_sub_fn: Callable[[int], None],
    pin_empty_cand_fn: Callable[[PinnedScratchDir, Path, Path, PhysicalObjectId, int], bool],
    use_2pc: bool, open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool], record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    on_committed: Callable[[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, str, str], None],
    on_rollback_registry: Callable[[Path, PhysicalObjectId, str, str], None] | None = None,
    on_pending_cleanup: Callable[
        [Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, str, str], None
    ] | None = None,
    safe_stat_fn: _StatFn = _safe_stat,
) -> Path | None:
    """Create and publish an exclusive Win32 stage dir with verified single-transfer close and rollback."""
    root_phys, sub_handle, sub_close_attempted, sub_close_failed = root_pin.physical_id, None, False, False
    cand_phys_ref: PhysicalObjectId | None = None

    def _close_sub() -> None:
        nonlocal sub_handle, sub_close_attempted, sub_close_failed
        if sub_handle is None:
            return
        if sub_close_attempted:
            sub_handle = None
            return
        cur_h, sub_close_attempted = sub_handle, True
        sub_handle = None
        try:
            close_sub_fn(cur_h)
        except BaseException:
            sub_close_failed = True
            raise

    try:
        sub_handle, cand_phys = _create_exclusive_stage_subdir(root_pin, cand)
        cand_phys_ref = cand_phys
    except (BrainError, OSError):
        return None
    pub_cid: PhysicalObjectId | None = None
    pub_name, reg_attempted = _pub_owner_marker_name(cand.name), False
    try:
        try:
            dir_cls = _classify_initial_win32_dir(cand, cand_phys, safe_stat_fn)
            if dir_cls == "inconclusive":
                raise OSError("inconclusive stage dir probe")
            if dir_cls != "present" or not _verify_exclusive_stage_subdir_handle(sub_handle, cand, cand_phys):
                _close_sub()
                if not record_foreign_fn(cand, root_pin=root_pin) and on_pending_cleanup is not None:
                    on_pending_cleanup(cand, root_phys, cand_phys, None, cand_key, raw_key)
                return None
            if not pin_empty_cand_fn(root_pin, stage_root, cand, cand_phys, sub_handle):
                raise OSError("stage dir drifted before owner marker")
            pub_payload = f"{pid}\n{cand_phys.token()}\n{root_phys.token()}\n{_entry_name_hash(cand.name)}\n".encode()
            root_pin.create_exclusive_regular_child(hw._empty_scope_marker_name(cand.name), pub_payload)
            _, pub_cid = root_pin.create_exclusive_regular_child(pub_name, pub_payload)
            if not pin_empty_cand_fn(root_pin, stage_root, cand, cand_phys, sub_handle):
                raise OSError("stage dir drifted after owner marker")
            _close_sub()
            reg_attempted = True
            on_committed(cand, root_phys, cand_phys, pub_cid, cand_key, raw_key)
            return cand
        except BaseException as exc:
            resolved = False
            try:
                if reg_attempted and on_rollback_registry is not None:
                    on_rollback_registry(cand, root_phys, cand_key, raw_key)
                with suppress(BrainError, OSError):
                    _close_sub()
                if rollback_win32_prepare_locked(
                    root_pin, cand, cand_phys, pub_name, pub_cid, use_2pc=use_2pc, open_pinned_fn=open_pinned_fn,
                    revoke_pub_fn=revoke_pub_fn, delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn,
                    pid_is_alive_fn=pid_is_alive_fn, safe_stat_fn=safe_stat_fn,
                ) and sub_handle is None and not sub_close_failed:
                    resolved = True
            finally:
                if not resolved and on_pending_cleanup is not None:
                    on_pending_cleanup(cand, root_phys, cand_phys, pub_cid, cand_key, raw_key)
            if isinstance(exc, (BrainError, OSError)):
                return None
            raise
    finally:
        if sub_handle is not None:
            cur_sub, sub_handle = sub_handle, None
            hw._retain_handle_unless_mismatch(cur_sub, cand, cand_phys_ref, pub_marked=False)


def rollback_outer_win32_prepare_locked(
    stage_root: Path, committed: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, str, str], *,
    use_2pc: bool, open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool], record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool], safe_stat_fn: _StatFn = _safe_stat,
) -> bool:
    """Re-open ``stage_root`` after outer failure and undo Win32 stage artifacts; return True if resolved."""
    c_dir, r_phys, c_phys, p_cid, _, _ = committed
    try:
        if not is_valid_non_symlink_dir(stage_root):
            return False
        with open_pinned_fn(stage_root) as rb_root:
            if rb_root.physical_id != r_phys or not rb_root.verify_path_matches(stage_root):
                return False
            return rollback_win32_prepare_locked(
                rb_root, c_dir, c_phys, _pub_owner_marker_name(c_dir.name), p_cid, use_2pc=use_2pc,
                open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn, delete_empty_fn=delete_empty_fn,
                record_foreign_fn=record_foreign_fn, pid_is_alive_fn=pid_is_alive_fn, safe_stat_fn=safe_stat_fn,
            )
    except (BrainError, OSError):
        return False
