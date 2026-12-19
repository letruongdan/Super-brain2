"""Moved-directory child handle ownership, ad-hoc retry, and tracked-child cleanup for Win32 O9 staging."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path

import superbrain.adapters.harness._receipt_stage_win32_handles as hw32_mod
import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import (
    _norm_stage_path,
    _OpenPinnedFn,
    _safe_stat_dir_phys,
    _scoped_stage_tracked_children,
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _LIVE_O9_STAGE_DIRS,
    _LIVE_O9_STAGED_FILES,
    _PENDING_WIN32_ADHOC_UNLINKS,
    _PENDING_WIN32_HANDLES,
    _PENDING_WIN32_TRACKED_FILES,
    _demote_transient_unsafe,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.os.physical_fs import win_physical_id_from_handle
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_DEFAULT_OPEN_PINNED = open_pinned_scratch_dir


def _close_owned_child_handle(
    child_h: int,
    child_path: Path,
    expected_cid: PhysicalObjectId | None,
    *,
    track_dir_h: int = 0,
    child_name: str = "",
) -> bool:
    """Close an owned native child handle once pre-close identity is known; retain unclosed on pre-close failure."""
    del track_dir_h, child_name
    cid_hint = expected_cid
    if cid_hint is None:
        try:
            cid_hint = win_physical_id_from_handle(child_h, child_path)
        except (BrainError, OSError):
            if sw_mod.win_handle_is_valid(child_h):
                hw32_mod._queue_pending_win32_handle(child_h, child_path, None, pub_marked=False, preclose=True)
            return False
        except BaseException:
            if sw_mod.win_handle_is_valid(child_h):
                hw32_mod._queue_pending_win32_handle(child_h, child_path, None, pub_marked=False, preclose=True)
            raise
    try:
        sw_mod.win_close_handle(child_h)
        return True
    except (BrainError, OSError):
        return False


def _probe_relative_absent_or_changed(
    track_dir_h: int, canon_dir: Path, filename: str, staged_phys: PhysicalObjectId
) -> bool:
    try:
        st, probe_h = sw_mod.nt_open_relative(
            track_dir_h, filename, desired_access=sw_mod.NT_READ_ATTR_ACCESS,
            create_disposition=sw_mod.NT_FILE_OPEN, create_options=sw_mod.NT_OPEN_NOFOLLOW_OPTS,
        )
    except (BrainError, OSError):
        return False
    if st in sw_mod.NT_STATUS_NO_SUCH:
        return True
    if st != 0 or not probe_h:
        return False
    child_path = canon_dir / filename
    probe_cid: PhysicalObjectId | None = None
    changed = probe_closed = False
    try:
        probe_cid = sw_mod.win_physical_id_or_raise(probe_h, child_path)
        changed = probe_cid.is_link or probe_cid.is_dir or probe_cid != staged_phys
    except (BrainError, OSError):
        changed = False
    finally:
        probe_closed = _close_owned_child_handle(
            probe_h, child_path, probe_cid, track_dir_h=track_dir_h, child_name=filename
        )
    return changed and probe_closed


def _unlink_via_track_dir_handle(
    track_dir_h: int, canon_dir: Path, filename: str,
    expected_dir_phys: PhysicalObjectId | None, staged_phys: PhysicalObjectId,
) -> bool:
    """Unlink ``staged_phys`` inside an open moved/original ``track_dir_h`` without leaking ``child_h``."""
    if track_dir_h <= 0 or not sw_mod.USE_WIN32_HANDLES:
        return False
    try:
        if not sw_mod.win_handle_is_valid(track_dir_h):
            return True
        dir_phys = sw_mod.win_physical_id_or_raise(track_dir_h, canon_dir)
        if dir_phys.is_link or not dir_phys.is_dir or (expected_dir_phys is not None and dir_phys != expected_dir_phys):
            return True
        status, child_h = sw_mod.nt_open_relative(
            track_dir_h, filename, desired_access=sw_mod.NT_DELETE_ACCESS,
            create_disposition=sw_mod.NT_FILE_OPEN, create_options=sw_mod.NT_OPEN_NOFOLLOW_OPTS,
        )
    except (BrainError, OSError):
        return False
    if status in sw_mod.NT_STATUS_NO_SUCH:
        return True
    if status == 0xC0000056:
        with suppress(BrainError, OSError):
            p_st, p_h = sw_mod.nt_open_relative(
                track_dir_h, f".{filename}.delprobe", desired_access=sw_mod.NT_READ_ATTR_ACCESS,
                create_disposition=sw_mod.NT_FILE_OPEN, create_options=sw_mod.NT_OPEN_NOFOLLOW_OPTS,
            )
            if p_h:
                sw_mod.win_close_handle(p_h)
            if p_st == 0xC0000056:
                return True
    if status != 0 or not child_h:
        return False
    child_path = canon_dir / filename
    try:
        cid = sw_mod.win_physical_id_or_raise(child_h, child_path)
    except (BrainError, OSError):
        _close_owned_child_handle(child_h, child_path, None, track_dir_h=track_dir_h, child_name=filename)
        return False
    except BaseException:
        _close_owned_child_handle(child_h, child_path, None, track_dir_h=track_dir_h, child_name=filename)
        raise
    if cid.is_link or cid.is_dir or cid != staged_phys:
        _close_owned_child_handle(child_h, child_path, cid, track_dir_h=track_dir_h, child_name=filename)
        return True
    marked = False
    try:
        marked = bool(sw_mod.win_mark_delete_on_close(child_h))
    except (BrainError, OSError):
        marked = False
    except BaseException:
        _close_owned_child_handle(child_h, child_path, staged_phys, track_dir_h=track_dir_h, child_name=filename)
        raise
    if not marked:
        _close_owned_child_handle(child_h, child_path, staged_phys, track_dir_h=track_dir_h, child_name=filename)
        return False
    if _close_owned_child_handle(child_h, child_path, staged_phys, track_dir_h=track_dir_h, child_name=filename):
        return True
    if any(item[0] == child_h for item in _PENDING_WIN32_HANDLES):
        return False
    return _probe_relative_absent_or_changed(track_dir_h, canon_dir, filename, staged_phys)


def _rollback_or_queue_adhoc(
    track_dir_h: int, canon_dir: Path, filename: str,
    expected_dir_phys: PhysicalObjectId | None, staged_phys: PhysicalObjectId,
    *, open_pinned_fn: _OpenPinnedFn, skip_in_place_delete: bool = False,
    on_resolved: Callable[[], None] | None = None,
) -> None:
    """Try identity-bound ad-hoc unlink via ``canon_dir`` or ``track_dir_h``; retain retry record if unresolved."""
    resolved = False
    try:
        canon_matched = False
        defer_in_place_live = (
            canon_dir in _LIVE_O9_STAGE_DIRS or _norm_stage_path(canon_dir) in _PENDING_WIN32_TRACKED_FILES
        )
        if not is_reparse_or_symlink(canon_dir) and is_valid_non_symlink_dir(canon_dir):
            try:
                with open_pinned_fn(canon_dir) as dir_pin:
                    if dir_pin.verify_path_matches(canon_dir) and (
                        expected_dir_phys is None or dir_pin.physical_id == expected_dir_phys
                    ):
                        canon_matched = True
                        if defer_in_place_live:
                            return
                        if not skip_in_place_delete:
                            with suppress(BrainError, OSError):
                                if bool(dir_pin.delete_regular_child(filename, expected_physical_id=staged_phys)):
                                    resolved = True
                                    return
                        cs, cid = dir_pin.inspect_regular_child_identity(filename, dir_pin.resolved_path / filename)
                        resolved = cs == "missing" or (cs == "valid" and cid is not None and cid != staged_phys)
                        return
            except (BrainError, OSError):
                pass
        if not canon_matched:
            resolved = _unlink_via_track_dir_handle(track_dir_h, canon_dir, filename, expected_dir_phys, staged_phys)
    finally:
        if resolved:
            if on_resolved is not None:
                on_resolved()
            if track_dir_h > 0:
                hw32_mod._close_handle_if_matched(track_dir_h, canon_dir, expected_dir_phys)
        else:
            _PENDING_WIN32_ADHOC_UNLINKS.append((track_dir_h, canon_dir, filename, expected_dir_phys, staged_phys))


def _drain_pending_win32_adhoc_unlinks(
    *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    drain_handles_fn: Callable[[], None] | None = None,
) -> None:
    """Drain queued handles first, then retry deferred identity-bound ad-hoc unlinks."""
    if not _PENDING_WIN32_ADHOC_UNLINKS:
        return
    if drain_handles_fn is not None:
        drain_handles_fn()
    else:
        hw32_mod._drain_win32_handle_queue()
    snapshot = list(_PENDING_WIN32_ADHOC_UNLINKS)
    _PENDING_WIN32_ADHOC_UNLINKS.clear()
    remaining: list[tuple[int, Path, str, PhysicalObjectId | None, PhysicalObjectId]] = []
    idx = 0
    try:
        while idx < len(snapshot):
            h, cdir, fname, exp_dir, staged_phys = snapshot[idx]
            idx += 1
            before = len(_PENDING_WIN32_ADHOC_UNLINKS)
            def _on_resolved(
                c: Path = cdir, f: str = fname, sp: PhysicalObjectId = staged_phys
            ) -> None:
                _clear_resolved_tracked_entry(c, f, sp)

            _rollback_or_queue_adhoc(
                h, cdir, fname, exp_dir, staged_phys, open_pinned_fn=open_pinned_fn,
                on_resolved=_on_resolved,
            )
            if len(_PENDING_WIN32_ADHOC_UNLINKS) > before:
                remaining.append(_PENDING_WIN32_ADHOC_UNLINKS.pop())
    finally:
        if idx < len(snapshot):
            remaining.extend(snapshot[idx:])
        for item in remaining:
            if item not in _PENDING_WIN32_ADHOC_UNLINKS:
                _PENDING_WIN32_ADHOC_UNLINKS.append(item)


def _clear_resolved_tracked_entry(cdir: Path, fname: str, staged_phys: PhysicalObjectId) -> None:
    live_map = _LIVE_O9_STAGED_FILES.get(cdir)
    if live_map is not None and live_map.get(fname) == staged_phys:
        live_map.pop(fname, None)
    pend_map = _PENDING_WIN32_TRACKED_FILES.get(_norm_stage_path(cdir))
    if pend_map is not None and pend_map.get(fname) == staged_phys:
        pend_map.pop(fname, None)


def _has_pending_adhoc_for_dir(expected_phys: PhysicalObjectId) -> bool:
    for _, cdir, _, exp_dir, _ in _PENDING_WIN32_ADHOC_UNLINKS:
        if exp_dir != expected_phys:
            continue
        is_live_in_place = (
            (cdir in _LIVE_O9_STAGE_DIRS or _norm_stage_path(cdir) in _PENDING_WIN32_TRACKED_FILES)
            and not is_reparse_or_symlink(cdir) and is_valid_non_symlink_dir(cdir)
            and _safe_stat_dir_phys(cdir) == expected_phys
        )
        if not is_live_in_place:
            return True
    return False


def _dir_confirmed_absent_or_replaced(
    canon_dir: Path,
    expected_phys: PhysicalObjectId,
    *,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
) -> bool:
    try:
        st = os.lstat(canon_dir)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400) or not stat.S_ISDIR(st.st_mode):
        return True
    if not is_valid_non_symlink_dir(canon_dir):
        return False
    cur_phys = _safe_stat_dir_phys(canon_dir) if safe_stat_fn is None else safe_stat_fn(canon_dir)
    return cur_phys is not None and cur_phys != expected_phys


def _retire_in_place_adhoc_for_dir(expected_phys: PhysicalObjectId, *, dir_deleted: bool = False) -> bool:
    snapshot = list(_PENDING_WIN32_ADHOC_UNLINKS)
    _PENDING_WIN32_ADHOC_UNLINKS.clear()
    remaining: list[tuple[int, Path, str, PhysicalObjectId | None, PhysicalObjectId]] = []
    all_retired = True
    idx = 0
    try:
        while idx < len(snapshot):
            item = snapshot[idx]
            h, cdir, fname, exp_dir, staged_phys = item
            if exp_dir != expected_phys:
                idx += 1
                remaining.append(item)
                continue
            retire = dir_deleted
            if not retire:
                try:
                    cst = os.lstat(cdir)
                except OSError:
                    cst = None
                if (
                    cst is not None and stat.S_ISDIR(cst.st_mode) and not stat.S_ISLNK(cst.st_mode)
                    and not (getattr(cst, "st_file_attributes", 0) & 0x400)
                    and is_valid_non_symlink_dir(cdir) and _safe_stat_dir_phys(cdir) == exp_dir
                ):
                    try:
                        with open_pinned_scratch_dir(cdir) as dpin:
                            if dpin.physical_id == exp_dir and dpin.verify_path_matches(cdir):
                                cs, cid = dpin.inspect_regular_child_identity(fname, cdir / fname)
                                retire = cs == "missing" or (cs == "valid" and cid is not None and cid != staged_phys)
                    except (BrainError, OSError):
                        retire = False
            if retire:
                idx += 1
                if h > 0:
                    hw32_mod._close_handle_if_matched(h, cdir, expected_phys)
            else:
                all_retired = False
                remaining.append(item)
                idx += 1
    finally:
        if idx < len(snapshot):
            remaining.extend(snapshot[idx:])
        for item in remaining:
            if item not in _PENDING_WIN32_ADHOC_UNLINKS:
                _PENDING_WIN32_ADHOC_UNLINKS.append(item)
    return all_retired


def _unlink_verified_tracked_children(
    canon_dir: Path,
    expected_phys: PhysicalObjectId,
    tracked_child_ids: Mapping[str, PhysicalObjectId],
    *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
) -> bool:
    """Unlink owned tracked children matching ``PhysicalObjectId`` without mutating ``tracked_child_ids``."""
    if not tracked_child_ids:
        return True
    if _dir_confirmed_absent_or_replaced(canon_dir, expected_phys, safe_stat_fn=safe_stat_fn):
        return True
    all_resolved = True
    eff_open = open_pinned_scratch_dir if open_pinned_fn is _DEFAULT_OPEN_PINNED else open_pinned_fn
    try:
        with eff_open(canon_dir, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(canon_dir):
                return _dir_confirmed_absent_or_replaced(canon_dir, expected_phys, safe_stat_fn=safe_stat_fn)
            for cname, exp_cphys in tracked_child_ids.items():
                child_path = dir_pin.resolved_path / cname
                cs, cid = dir_pin.inspect_regular_child_identity(cname, child_path)
                if cs == "missing" or (cs == "valid" and cid is not None and cid != exp_cphys):
                    continue
                if cs == "unsafe":
                    try:
                        cst = os.lstat(child_path)
                    except FileNotFoundError:
                        continue
                    except OSError:
                        all_resolved = False
                        continue
                    if stat.S_ISLNK(cst.st_mode) or bool(getattr(cst, "st_file_attributes", 0) & 0x400):
                        continue
                    all_resolved = False
                elif cs == "valid" and cid == exp_cphys:
                    deleted = False
                    with suppress(BrainError, OSError):
                        deleted = bool(dir_pin.delete_regular_child(cname, expected_physical_id=exp_cphys))
                    if not deleted:
                        all_resolved = False
                else:
                    all_resolved = False
    except (BrainError, OSError):
        return _dir_confirmed_absent_or_replaced(canon_dir, expected_phys, safe_stat_fn=safe_stat_fn)
    return all_resolved


def _delete_tracked_empty_win32_dir(
    entry: Path,
    expected_phys: PhysicalObjectId,
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None,
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
) -> bool:
    if tracked_child_ids and not _unlink_verified_tracked_children(
        entry, expected_phys, tracked_child_ids, open_pinned_fn=open_pinned_fn
    ):
        return False
    return delete_empty_fn(entry, expected_phys)


def _finalize_live_win32_stage(
    canon_dir: Path,
    filename: str,
    expected_cand_phys: PhysicalObjectId,
    track_dir_h: int,
    accepted: bool,
    created_in_call_phys: PhysicalObjectId | None,
    staged_files: dict[Path, dict[str, PhysicalObjectId]],
    *,
    unlink_in_place_fn: Callable[[Path, PhysicalObjectId, str, PhysicalObjectId], bool],
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
) -> None:
    """Clean up or queue moved/failed live Win32 staged child created in this call."""
    if accepted or created_in_call_phys is None:
        if track_dir_h > 0:
            hw32_mod._close_handle_if_matched(track_dir_h, canon_dir, expected_cand_phys)
        return
    tracked = staged_files.get(canon_dir)
    staged_phys = created_in_call_phys
    unlinked_ok = False
    try:
        in_place_dir = (
            not is_reparse_or_symlink(canon_dir)
            and is_valid_non_symlink_dir(canon_dir)
            and _safe_stat_dir_phys(canon_dir) == expected_cand_phys
        )
        if in_place_dir:
            if unlink_in_place_fn(canon_dir, expected_cand_phys, filename, staged_phys):
                unlinked_ok = True
                return
            if (
                _safe_stat_dir_phys(canon_dir) == expected_cand_phys
                and not is_reparse_or_symlink(canon_dir)
                and is_valid_non_symlink_dir(canon_dir)
            ):
                return
        unlinked_ok = _unlink_via_track_dir_handle(track_dir_h, canon_dir, filename, expected_cand_phys, staged_phys)
    finally:
        if unlinked_ok:
            if tracked is not None and tracked.get(filename) == staged_phys:
                tracked.pop(filename, None)
            if track_dir_h > 0:
                hw32_mod._close_handle_if_matched(track_dir_h, canon_dir, expected_cand_phys)
        else:
            _PENDING_WIN32_ADHOC_UNLINKS.append((track_dir_h, canon_dir, filename, expected_cand_phys, staged_phys))


def _stage_live_win32_file_impl_locked(
    canon_dir: Path,
    filename: str,
    payload: bytes,
    expected_root_phys: PhysicalObjectId,
    expected_cand_phys: PhysicalObjectId,
    *,
    use_win32: bool,
    staged_files: dict[Path, dict[str, PhysicalObjectId]],
    stage_reg_fn: Callable[..., Path | None],
    clear_scope_fn: Callable[..., bool],
    unlink_in_place_fn: Callable[[Path, PhysicalObjectId, str, PhysicalObjectId], bool],
    open_pinned_fn: _OpenPinnedFn,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None],
) -> Path | None:
    """Stage ``filename`` into a registered Win32 stage dir, validating post-clear identity and rollback."""
    created_in_call_phys: list[PhysicalObjectId | None] = [None]
    track_dir_h = 0

    def _on_created_live(c_phys: PhysicalObjectId) -> None:
        nonlocal track_dir_h
        created_in_call_phys[0] = c_phys
        if use_win32 and track_dir_h == 0 and (h := sw_mod.win_open_shared_dir_handle(canon_dir)) > 0:
            try:
                hp = sw_mod.win_physical_id_or_raise(h, canon_dir)
                if hp.is_link or not hp.is_dir or hp != expected_cand_phys:
                    sw_mod.win_close_handle(h)
                else:
                    track_dir_h = h
            except (BrainError, OSError):
                hw32_mod._close_handle_if_matched(h, canon_dir, expected_cand_phys)
            except BaseException:
                hw32_mod._close_handle_if_matched(h, canon_dir, expected_cand_phys)
                raise

    def _on_reclaimed_live() -> None:
        nonlocal track_dir_h
        created_in_call_phys[0] = None
        if track_dir_h > 0:
            h, track_dir_h = track_dir_h, 0
            hw32_mod._close_handle_if_matched(h, canon_dir, expected_cand_phys)

    accepted, staged = False, None
    try:
        staged = stage_reg_fn(
            canon_dir, filename, payload, target=canon_dir / filename, expected_parent=canon_dir,
            expected_parent_phys=expected_cand_phys, track_name=filename,
            on_created_extra=_on_created_live, on_reclaimed_extra=_on_reclaimed_live,
        )
        if staged is None or not clear_scope_fn(
            canon_dir.parent, canon_dir.name, expected_cand_phys, expected_root_phys, open_pinned_fn
        ):
            return None
        expected_cid = (staged_files.get(canon_dir) or {}).get(filename)
        if expected_cid is None or safe_stat_fn(canon_dir.parent) != expected_root_phys:
            return None
        with open_pinned_fn(canon_dir) as dpin:
            if dpin.physical_id != expected_cand_phys or not dpin.verify_path_matches(canon_dir):
                return None
            cs, cid = dpin.inspect_regular_child_identity(filename, dpin.resolved_path / filename)
            if cs != "valid" or cid != expected_cid:
                return None
        accepted = True
        return staged
    except (BrainError, OSError):
        return None
    finally:
        _finalize_live_win32_stage(
            canon_dir, filename, expected_cand_phys, track_dir_h, accepted, created_in_call_phys[0], staged_files,
            unlink_in_place_fn=unlink_in_place_fn, open_pinned_fn=open_pinned_fn,
        )


def _release_win32_non_2pc_locked(
    root_pin: PinnedScratchDir,
    canon_dir: Path,
    expected_phys: PhysicalObjectId,
    pub_name: str,
    expected_pub_cid: PhysicalObjectId | None,
    effective_pub_revoked: bool,
    effective_allowed: frozenset[str],
    scope_tracked_ids: dict[str, PhysicalObjectId] | None,
    *,
    empty_scope_valid: bool,
    open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool],
    delete_outcome_fn: Callable[[Path, PhysicalObjectId], object],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool] | None,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None],
    is_clean_false_fn: Callable[..., bool],
    inspect_reclaim_fn: Callable[[PinnedScratchDir, str, PhysicalObjectId], tuple[str, PhysicalObjectId | None]],
    cleanup_markers_fn: Callable[[PinnedScratchDir, str, PhysicalObjectId], object],
    on_pub_committed_fn: Callable[[], None],
    on_owner_verified_fn: Callable[[], None],
    pop_pending_fn: Callable[[], None],
    abort_foreign_fn: Callable[[PinnedScratchDir], bool],
) -> bool:
    """Execute non-2PC Win32 release, verifying/revoking owner before any tracked-child deletion."""
    del safe_stat_fn
    r_status, _ = inspect_reclaim_fn(root_pin, canon_dir.name, expected_phys)
    if r_status in {"error", "alive"}:
        return True
    if r_status == "foreign":
        return abort_foreign_fn(root_pin)
    if not effective_pub_revoked:
        p_state, _ = _demote_transient_unsafe(
            *hw32_mod._inspect_regular_safe(root_pin, pub_name), root_pin.resolved_path / pub_name,
            reparse_fn=is_reparse_or_symlink,
        )
        if p_state == "error":
            return True
        if p_state == "missing":
            if r_status != "valid":
                return abort_foreign_fn(root_pin)
            on_owner_verified_fn()
            on_pub_committed_fn()
            effective_pub_revoked = True
        else:
            assert expected_pub_cid is not None
            if not revoke_pub_fn(root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False):
                return abort_foreign_fn(root_pin)
            on_owner_verified_fn()
            on_pub_committed_fn()
            effective_pub_revoked = True
    else:
        on_owner_verified_fn()
    if empty_scope_valid and scope_tracked_ids and not _unlink_verified_tracked_children(
        canon_dir, expected_phys, scope_tracked_ids, open_pinned_fn=open_pinned_fn
    ):
        return True
    if is_clean_false_fn(canon_dir, expected_phys, effective_allowed, open_pinned_fn, scope_tracked_ids):
        return abort_foreign_fn(root_pin)
    if empty_scope_valid and delete_empty_fn is not None:
        deleted_ok = _delete_tracked_empty_win32_dir(
            canon_dir, expected_phys, scope_tracked_ids if empty_scope_valid else None,
            delete_empty_fn, open_pinned_fn=open_pinned_fn,
        )
    else:
        with _scoped_stage_tracked_children(expected_phys, scope_tracked_ids):
            deleted_ok = delete_outcome_fn(canon_dir, expected_phys) == "deleted"
    if deleted_ok:
        rc_st = cleanup_markers_fn(root_pin, canon_dir.name, expected_phys)
        if rc_st == "error":
            return True
        if rc_st == "foreign":
            return abort_foreign_fn(root_pin)
        pop_pending_fn()
        return True
    return abort_foreign_fn(root_pin) if is_clean_false_fn(
        canon_dir, expected_phys, effective_allowed, open_pinned_fn, scope_tracked_ids
    ) else True
