"""Two-phase commit (2PC) Win32 reclamation and foreign-state helpers for O9 stage dirs."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import _entry_name_hash, _OpenPinnedFn, _parse_valid_pub_owner_bytes
from superbrain.adapters.harness._receipt_stage_registry import _probe_stage_dir_status
from superbrain.adapters.harness._receipt_stage_win32_handles import (
    _close_committed_children,
    _close_remaining_handles,
    _drain_pending_win32_handles,
    _finalize_pub_handle,
)
from superbrain.adapters.harness._receipt_stage_win32_handles import (
    _handle_matches_expected as _handle_matches_expected,
)
from superbrain.adapters.harness._receipt_stage_win32_handles import _handle_probe_state as _handle_probe_state
from superbrain.adapters.harness._receipt_stage_win32_handles import (
    _reclaim_owner_marker_name as _reclaim_owner_marker_name,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

Win32ReclaimOutcome = Literal["deleted", "foreign_untouched", "transient_untouched", "partial_failed", "alive_owner"]


def _scan_allowed_regular_children(
    dir_pin: PinnedScratchDir, allowed_names: frozenset[str],
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None,
) -> list[str] | None:
    """Verify no pub markers exist and all children are allowlisted or tracked non-symlink regular files."""
    prepub_state, _ = dir_pin.inspect_regular_child_identity(".prepublish", dir_pin.resolved_path / ".prepublish")
    pub_marker_state, _ = dir_pin.inspect_regular_child_identity(".published", dir_pin.resolved_path / ".published")
    if prepub_state != "missing" or pub_marker_state != "missing":
        return None
    child_names: list[str] = []
    with os.scandir(dir_pin.resolved_path) as it:
        for child in it:
            child_path = dir_pin.resolved_path / child.name
            is_allowed = child.name in allowed_names or (
                tracked_child_ids is not None and child.name in tracked_child_ids
            )
            if (
                not is_allowed or is_reparse_or_symlink(child_path)
                or child.is_symlink() or not child.is_file(follow_symlinks=False)
            ):
                return None
            child_names.append(child.name)
    return child_names


def _verify_scanned_children_pin(
    dir_pin: PinnedScratchDir, child_names: list[str], allowed_names: frozenset[str],
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None,
) -> tuple[Literal["clean", "foreign", "transient"], list[tuple[str, PhysicalObjectId]]]:
    identities: list[tuple[str, PhysicalObjectId]] = []
    for cname in child_names:
        child_path = dir_pin.resolved_path / cname
        cs, c_phys = dir_pin.inspect_regular_child_identity(cname, child_path)
        if cs != "valid" or c_phys is None:
            if cs == "unsafe" and not is_reparse_or_symlink(child_path):
                return "transient", []
            return "foreign", []
        if tracked_child_ids is not None and cname in tracked_child_ids:
            if tracked_child_ids[cname] != c_phys:
                return "foreign", []
        elif cname not in allowed_names:
            return "foreign", []
        identities.append((cname, c_phys))
    return "clean", identities


def _inspect_clean_stage_dir_pin(
    root_pin: PinnedScratchDir, dir_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId,
    allowed_names: frozenset[str], tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None,
) -> tuple[Literal["clean", "foreign", "transient"], list[tuple[str, PhysicalObjectId]]]:
    """Validate pinned dir identity, zero markers, and allowlisted/tracked children without deleting."""
    if (
        dir_pin.physical_id != entry_phys or not dir_pin.verify_path_matches(entry)
        or not root_pin.verify_path_matches(entry.parent)
    ):
        return "foreign", []
    names = _scan_allowed_regular_children(dir_pin, allowed_names, tracked_child_ids)
    if names is None:
        return "foreign", []
    return _verify_scanned_children_pin(dir_pin, names, allowed_names, tracked_child_ids)


def is_clean_win32_stage_dir(
    entry: Path, expected_phys: PhysicalObjectId, allowed_names: frozenset[str], *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None,
) -> bool | None:
    """Return True if clean allowlisted/tracked-only, False if foreign, or None on transient failure."""
    stat_fn = safe_stat_fn or _safe_stat
    probe = _probe_stage_dir_status(entry, valid_dir_fn=is_valid_non_symlink_dir, reparse_fn=is_reparse_or_symlink)
    if probe == "transient":
        return None
    if probe != "dir":
        return False
    cur_phys = stat_fn(entry)
    if cur_phys is None:
        return None
    if cur_phys != expected_phys:
        return False
    try:
        with open_pinned_fn(entry, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(entry):
                return False
            child_names = _scan_allowed_regular_children(dir_pin, allowed_names, tracked_child_ids)
            if child_names is None:
                return False
            to_verify = [
                name for name in child_names
                if name not in allowed_names or (tracked_child_ids is not None and name in tracked_child_ids)
            ]
            if not to_verify:
                return True
            v_status, _ = _verify_scanned_children_pin(dir_pin, to_verify, allowed_names, tracked_child_ids)
            return True if v_status == "clean" else (None if v_status == "transient" else False)
    except (BrainError, OSError):
        return None


def _safe_stat(path: Path) -> PhysicalObjectId | None:
    try:
        return stat_physical_identity(path)
    except BrainError:
        return None


def _clear_marks(handles: list[int]) -> bool:
    all_cleared = True
    for h in handles:
        try:
            if not sw_mod.win_clear_delete_on_close(h):
                all_cleared = False
        except (BrainError, OSError):
            all_cleared = False
    return all_cleared


_DEFAULT_PIN_DELETE_EMPTY_DIR = PinnedScratchDir.delete_empty_pinned_dir
_RECLAIM_ERR_MAP: dict[str, Win32ReclaimOutcome] = {
    "error": "transient_untouched", "alive": "alive_owner", "foreign": "foreign_untouched",
}


def _parse_pub_bytes_adapter(
    raw_bytes: bytes, expected_dir_token: str, expected_root_token: str, expected_entry_name: str,
) -> int | None:
    return _parse_valid_pub_owner_bytes(
        raw_bytes, expected_dir_token=expected_dir_token,
        expected_root_token=expected_root_token, expected_entry_name=expected_entry_name,
    )
def reclaim_win32_stage_dir_2pc(
    root_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId, pub_name: str, *,
    expected_pub_cid: PhysicalObjectId | None, allowed_names: frozenset[str],
    check_dead_pid: bool, pid_is_alive_fn: Callable[[int], bool],
    parse_pub_bytes_fn: Callable[[bytes, str, str, str], int | None] = _parse_pub_bytes_adapter,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None, revoke_pub: bool = True,
    on_pub_closing: Callable[[], None] | None = None, on_pub_committed: Callable[[], None] | None = None,
    on_pub_unmarked: Callable[[], None] | None = None, on_owner_verified: Callable[[], None] | None = None,
    tracked_child_ids: Mapping[str, PhysicalObjectId] | None = None, ignore_own_pid_markers: bool = True,
    defer_own_pid_on_dirty: bool = False, check_reclaim_liveness: bool = False,
) -> Win32ReclaimOutcome:
    """Atomically reclaim a Win32 stage dir under kernel DACL freeze, preserving owner marker unless committed."""
    if sw_mod.USE_WIN32_HANDLES:
        _drain_pending_win32_handles()
    stat_fn = safe_stat_fn or _safe_stat
    if not sw_mod.USE_WIN32_HANDLES or root_pin._win_handle is None:
        return "transient_untouched"
    probe = _probe_stage_dir_status(entry, valid_dir_fn=is_valid_non_symlink_dir, reparse_fn=is_reparse_or_symlink)
    if probe in {"transient", "absent"}:
        return "transient_untouched"
    if probe != "dir":
        return "foreign_untouched"
    cur_probe_phys = stat_fn(entry)
    if cur_probe_phys is None:
        return "transient_untouched"
    if cur_probe_phys != entry_phys:
        return "foreign_untouched"
    opened_children: list[tuple[int, Path, PhysicalObjectId | None, bool]] = []
    marked_child_handles: list[int] = []
    children_close_entered = pub_mark_attempted = pub_close_entered = pub_committed = False
    owner_verified = freeze_attempted = dir_mark_attempted = dir_committed = dir_deleted_ok = False
    pub_h = dir_h_ref = 0
    pub_cid_ref: PhysicalObjectId | None = None
    pid_val: int | None = None
    reclaim_name, reclaim_cid, reclaim_created_by_us = _reclaim_owner_marker_name(entry.name), None, False
    saved_dacl: tuple[Any, int] | None = None
    dacl_restore_ok = True
    check_rec = check_dead_pid or check_reclaim_liveness

    def _on_dacl_captured(captured: tuple[Any, int]) -> None:
        nonlocal saved_dacl
        saved_dacl = captured

    def _mark_pub_committed() -> None:
        nonlocal pub_committed
        if not pub_committed:
            pub_committed = True
            if on_pub_committed is not None:
                on_pub_committed()

    def _pid_alive_status(
        candidate_pid: int, *, ignore_own_pid: bool | None = None, force_check: bool = False,
    ) -> Literal["alive", "dead", "invalid"]:
        eff_ignore = ignore_own_pid_markers if ignore_own_pid is None else ignore_own_pid
        if (not check_dead_pid and not force_check) or (eff_ignore and candidate_pid == os.getpid()):
            return "dead"
        try:
            return "alive" if pid_is_alive_fn(candidate_pid) else "dead"
        except (OverflowError, ValueError):
            return "invalid"

    def _inspect_reclaim_marker(*, check_liveness: bool, ignore_own_pid: bool | None = None) -> tuple[
        Literal["valid", "missing", "error", "foreign", "alive"], PhysicalObjectId | None, int | None
    ]:
        eff_ignore = ignore_own_pid_markers if ignore_own_pid is None else ignore_own_pid
        reclaim_path = root_pin.resolved_path / reclaim_name
        try:
            r_state, r_cid = root_pin.inspect_regular_child_identity(reclaim_name, reclaim_path)
        except (BrainError, OSError):
            return "error", None, None
        if r_state == "missing":
            return "missing", None, None
        if r_state != "valid" or r_cid is None:
            return "foreign", None, None
        try:
            read_cid, raw_bytes = root_pin.read_regular_child_verified(reclaim_name, reclaim_path)
        except (BrainError, OSError):
            return "error", None, None
        if read_cid != r_cid:
            return "foreign", None, None
        r_pid = parse_pub_bytes_fn(raw_bytes, entry_phys.token(), root_pin.physical_id.token(), entry.name)
        if r_pid is None:
            return "foreign", None, None
        if check_liveness:
            liveness = _pid_alive_status(r_pid, ignore_own_pid=eff_ignore, force_check=True)
            if liveness != "dead":
                return ("alive", None, r_pid) if liveness == "alive" else ("foreign", None, None)
        return "valid", r_cid, r_pid

    def _delete_reclaim(*, only_created: bool) -> bool:
        nonlocal reclaim_cid, reclaim_created_by_us
        if reclaim_cid is None or (only_created and not reclaim_created_by_us):
            return True
        try:
            if root_pin.delete_regular_child(reclaim_name, expected_physical_id=reclaim_cid):
                reclaim_cid, reclaim_created_by_us = None, False
                return True
        except (BrainError, OSError):
            return False
        if not only_created and _inspect_reclaim_marker(check_liveness=False)[0] == "missing":
            reclaim_cid, reclaim_created_by_us = None, False
            return True
        return False

    def _clear_pub_mark_on_handle(h: int) -> bool:
        nonlocal pub_mark_attempted
        if not _clear_marks([h]):
            return False
        pub_mark_attempted = False
        if on_pub_unmarked is not None:
            on_pub_unmarked()
        _delete_reclaim(only_created=True)
        return True

    def _try_clear_pub_mark() -> bool:
        return True if (not pub_mark_attempted or not pub_h) else _clear_pub_mark_on_handle(pub_h)

    def _ensure_reclaim_marker() -> Win32ReclaimOutcome | None:
        nonlocal reclaim_cid, reclaim_created_by_us
        if reclaim_cid is not None:
            return None
        r_status, r_cid, _ = _inspect_reclaim_marker(check_liveness=True)
        if r_status == "valid" and r_cid is not None:
            reclaim_cid = r_cid
            return None
        if r_status in _RECLAIM_ERR_MAP:
            return _RECLAIM_ERR_MAP[r_status]
        payload = (
            f"{os.getpid()}\n{entry_phys.token()}\n{root_pin.physical_id.token()}\n{_entry_name_hash(entry.name)}\n"
        ).encode()
        try:
            _, created_cid = root_pin.create_exclusive_regular_child(reclaim_name, payload)
        except (BrainError, OSError):
            return "transient_untouched"
        reclaim_cid = created_cid
        reclaim_created_by_us = True
        return None

    def _commit_close_pub() -> None:
        nonlocal pub_h, pub_mark_attempted, pub_close_entered
        if not pub_h:
            return
        reclaim_err = _ensure_reclaim_marker()
        if reclaim_err is not None:
            raise OSError(f"reclaim marker unavailable: {reclaim_err}")
        h = pub_h
        if on_pub_closing is not None:
            on_pub_closing()
        pub_close_entered = True
        sw_mod.win_close_handle(h)
        pub_h = 0
        pub_mark_attempted = False
        _mark_pub_committed()

    def _restore_dacl() -> bool:
        nonlocal saved_dacl
        if saved_dacl is not None and dir_h_ref:
            saved = saved_dacl
            if sw_mod.win_restore_dir_dacl(dir_h_ref, saved):
                saved_dacl = None
                return True
            return False
        return True

    def _rollback_empty_dir_mark() -> None:
        nonlocal dir_mark_attempted, dir_committed
        if dir_mark_attempted and dir_h_ref:
            if _clear_marks([dir_h_ref]):
                dir_mark_attempted = dir_committed = False
            else:
                dir_committed = True

    def _rollback_before_close() -> tuple[bool, bool]:
        if pub_committed or children_close_entered:
            return False, False
        children_ok = _clear_marks(marked_child_handles) if marked_child_handles else True
        if children_ok:
            marked_child_handles.clear()
        if pub_close_entered:
            return children_ok, False
        pub_ok = _try_clear_pub_mark() if children_ok else False
        if not pub_ok and pub_mark_attempted and pub_h:
            _commit_close_pub()
        return children_ok, pub_ok

    def _abort_with_rollback(fail_outcome: Win32ReclaimOutcome = "transient_untouched") -> Win32ReclaimOutcome:
        children_ok, pub_ok = _rollback_before_close()
        return fail_outcome if (children_ok and pub_ok and not pub_committed) else "partial_failed"

    def _pin_matches(dir_pin: PinnedScratchDir) -> bool:
        return dir_pin.physical_id == entry_phys and (
            dir_pin.verify_path_matches(entry) and root_pin.verify_path_matches(entry.parent)
        )
    def _foreign_unless_reclaim_blocks() -> Win32ReclaimOutcome:
        r_status, _, _ = _inspect_reclaim_marker(check_liveness=check_rec)
        return _RECLAIM_ERR_MAP[r_status] if r_status in _RECLAIM_ERR_MAP else "foreign_untouched"
    def _mark_owner_verified() -> None:
        nonlocal owner_verified
        owner_verified = True
        if on_owner_verified is not None:
            on_owner_verified()
    def _verify_owner_before_dir_open() -> Win32ReclaimOutcome | None:
        nonlocal pub_h, pub_cid_ref, pid_val, reclaim_cid
        if not revoke_pub:
            r_status, r_cid, r_pid = _inspect_reclaim_marker(check_liveness=check_rec)
            if r_status in _RECLAIM_ERR_MAP:
                return _RECLAIM_ERR_MAP[r_status]
            if r_status == "valid" and r_cid is not None:
                reclaim_cid, pid_val = r_cid, r_pid
            _mark_owner_verified()
            return None
        assert root_pin._win_handle is not None
        pub_status, raw_pub_h = sw_mod.nt_open_relative(
            root_pin._win_handle, pub_name,
            desired_access=sw_mod.NT_DELETE_ACCESS | sw_mod.NT_READ_ATTR_ACCESS,
            create_disposition=sw_mod.NT_FILE_OPEN, create_options=sw_mod.NT_OPEN_NOFOLLOW_REG_OPTS,
            share_access=sw_mod.FILE_SHARE_READ_ONLY,
        )
        if pub_status == 0 and raw_pub_h:
            pub_h = raw_pub_h
            pub_cid = sw_mod.win_physical_id_or_raise(pub_h, root_pin.resolved_path / pub_name)
            pub_cid_ref = pub_cid
            if pub_cid.is_link or pub_cid.is_dir or (expected_pub_cid is not None and pub_cid != expected_pub_cid):
                return _foreign_unless_reclaim_blocks()
            pub_bytes = sw_mod.win_read_handle_bytes(pub_h, max_bytes=512)
            pid_val = parse_pub_bytes_fn(pub_bytes, entry_phys.token(), root_pin.physical_id.token(), entry.name)
            if pid_val is None:
                return _foreign_unless_reclaim_blocks()
            liveness = _pid_alive_status(pid_val)
            if liveness != "dead":
                return "alive_owner" if liveness == "alive" else _foreign_unless_reclaim_blocks()
            r_status, r_cid, _ = _inspect_reclaim_marker(check_liveness=check_rec)
            if r_status in _RECLAIM_ERR_MAP:
                return _RECLAIM_ERR_MAP[r_status]
            if r_status == "valid" and r_cid is not None:
                reclaim_cid = r_cid
            _mark_owner_verified()
            return None
        if pub_status in sw_mod.NT_STATUS_NO_SUCH:
            r_status, r_cid, r_pid = _inspect_reclaim_marker(check_liveness=check_rec)
            if r_status in _RECLAIM_ERR_MAP:
                return _RECLAIM_ERR_MAP[r_status]
            if r_status != "valid" or r_cid is None:
                return "foreign_untouched"
            pid_val, reclaim_cid = r_pid, r_cid
            _mark_owner_verified()
            return None
        return "transient_untouched"

    def _run_2pc_steps(dir_pin: PinnedScratchDir) -> Win32ReclaimOutcome:
        nonlocal pub_mark_attempted, freeze_attempted, saved_dacl, dir_mark_attempted, dir_deleted_ok
        nonlocal children_close_entered
        if not _pin_matches(dir_pin):
            return "foreign_untouched"
        clean_status, child_identities = _inspect_clean_stage_dir_pin(
            root_pin, dir_pin, entry, entry_phys, allowed_names, tracked_child_ids
        )
        if clean_status != "clean":
            ign = ignore_own_pid_markers and not defer_own_pid_on_dirty
            if check_dead_pid and pid_val is not None and _pid_alive_status(pid_val, ignore_own_pid=ign) == "alive":
                return "alive_owner"
            if check_rec:
                r_status, _, _ = _inspect_reclaim_marker(check_liveness=True, ignore_own_pid=ign)
                if r_status in _RECLAIM_ERR_MAP:
                    return _RECLAIM_ERR_MAP[r_status]
            if owner_verified and _pin_matches(dir_pin) and not sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref):
                return "partial_failed"
            return "transient_untouched" if clean_status == "transient" else "foreign_untouched"
        if check_dead_pid and pid_val is not None:
            liveness = _pid_alive_status(pid_val)
            if liveness != "dead":
                return "alive_owner" if liveness == "alive" else _foreign_unless_reclaim_blocks()

        expected_name_set: set[str] = set()
        for child_name, expected_c_phys in child_identities:
            expected_name_set.add(child_name)
            status, ch = sw_mod.nt_open_relative(
                dir_h_ref, child_name, desired_access=sw_mod.NT_DELETE_ACCESS,
                create_disposition=sw_mod.NT_FILE_OPEN, create_options=sw_mod.NT_OPEN_NOFOLLOW_REG_OPTS,
                share_access=sw_mod.FILE_SHARE_PIN_DIR,
            )
            if status != 0 or not ch:
                return "foreign_untouched" if status in sw_mod.NT_STATUS_NO_SUCH else "transient_untouched"
            child_path = dir_pin.resolved_path / child_name
            opened_children.append((ch, child_path, expected_c_phys, False))
            cid = sw_mod.win_physical_id_or_raise(ch, child_path)
            if cid.is_link or cid.is_dir or cid != expected_c_phys:
                return "foreign_untouched"

        with os.scandir(dir_pin.resolved_path) as it:
            if {e.name for e in it} != expected_name_set:
                return "foreign_untouched"

        if pub_h:
            reclaim_err = _ensure_reclaim_marker()
            if reclaim_err is not None:
                return reclaim_err
            pub_mark_attempted = True
            if not sw_mod.win_mark_delete_on_close(pub_h):
                pub_mark_attempted = False
                _delete_reclaim(only_created=True)
                return "transient_untouched"

        for ch, _, _, _ in opened_children:
            marked_child_handles.append(ch)
            if not sw_mod.win_mark_delete_on_close(ch):
                marked_child_handles.pop()
                return _abort_with_rollback()

        if not sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref):
            return _abort_with_rollback()
        freeze_attempted = True
        saved_dacl = sw_mod.win_freeze_dir_membership(dir_h_ref, on_captured=_on_dacl_captured)
        if saved_dacl is None:
            return _abort_with_rollback()
        with os.scandir(dir_pin.resolved_path) as it:
            if {e.name for e in it} != expected_name_set:
                return _abort_with_rollback("foreign_untouched")
        if not opened_children:
            use_patched_del = type(dir_pin).delete_empty_pinned_dir is not _DEFAULT_PIN_DELETE_EMPTY_DIR
            dir_mark_attempted = True
            try:
                ok = (
                    dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys)
                    if use_patched_del else sw_mod.win_mark_delete_on_close(dir_h_ref)
                )
            except BaseException:
                _rollback_empty_dir_mark()
                raise
            if not ok:
                _rollback_empty_dir_mark()
                if dir_committed:
                    return "partial_failed"
                if not _try_clear_pub_mark():
                    _commit_close_pub()
                    return "partial_failed"
                with os.scandir(dir_pin.resolved_path) as it:
                    return "foreign_untouched" if any(True for _ in it) else "transient_untouched"
            try:
                _commit_close_pub()
            except BaseException:
                _rollback_empty_dir_mark()
                raise
            dir_deleted_ok = True
            return "deleted" if _delete_reclaim(only_created=False) else "partial_failed"

        _commit_close_pub()
        children_close_entered = True
        marked_child_handles.clear()
        if not _close_committed_children(opened_children):
            return "partial_failed"
        if dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys):
            dir_deleted_ok = True
            return "deleted" if _delete_reclaim(only_created=False) else "partial_failed"
        return "partial_failed"

    in_flight = False
    try:
        cur_entry_phys = stat_fn(entry)
        if cur_entry_phys is None:
            return "transient_untouched"
        if cur_entry_phys != entry_phys:
            return "foreign_untouched"
        pre_err = _verify_owner_before_dir_open()
        if pre_err is not None:
            return pre_err
        with open_pinned_fn(entry, allow_owner_delete=True) as dir_pin:
            if dir_pin._win_handle is None:
                return "transient_untouched"
            dir_h_ref = dir_pin._win_handle
            outcome: Win32ReclaimOutcome = "transient_untouched"
            try:
                outcome = _run_2pc_steps(dir_pin)
            except BaseException:
                in_flight = True
                raise
            finally:
                if not dir_deleted_ok:
                    if dir_mark_attempted:
                        _rollback_empty_dir_mark()
                    if not dir_committed:
                        if saved_dacl is not None:
                            dacl_ok = _restore_dacl()
                        elif freeze_attempted and owner_verified and _pin_matches(dir_pin):
                            dacl_ok = sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref)
                        else:
                            dacl_ok = True
                        if not dacl_ok:
                            dacl_restore_ok = False
                            outcome = "partial_failed"
                        try:
                            if not pub_close_entered and pub_h and pub_mark_attempted and not _try_clear_pub_mark():
                                _commit_close_pub()
                        except (BrainError, OSError):
                            if not in_flight:
                                raise
                    elif not pub_close_entered and pub_h:
                        try:
                            _commit_close_pub()
                        except (BrainError, OSError):
                            if not in_flight:
                                raise
                dir_h_ref = 0
            return outcome
    except (BrainError, OSError):
        children_ok, pub_ok = _rollback_before_close()
        if dir_committed or pub_committed or pub_close_entered or children_close_entered or not dacl_restore_ok:
            return "partial_failed"
        if check_dead_pid and pid_val is not None and _pid_alive_status(pid_val) == "alive":
            return "alive_owner"
        return "transient_untouched" if (children_ok and pub_ok) else "partial_failed"
    except BaseException:
        try:
            _rollback_before_close()
        except (BrainError, OSError):
            pass
        raise
    finally:
        try:
            if pub_h:
                pub_target = root_pin.resolved_path / pub_name
                closing_pub, pub_h = pub_h, 0
                _finalize_pub_handle(
                    closing_pub, pub_target, pub_cid_ref, pub_close_entered=pub_close_entered,
                    pub_mark_attempted=pub_mark_attempted, dir_committed=dir_committed,
                    clear_pub_mark_fn=_clear_pub_mark_on_handle,
                )
        finally:
            _close_remaining_handles(opened_children)


