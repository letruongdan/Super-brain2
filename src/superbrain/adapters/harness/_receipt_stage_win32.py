"""Two-phase commit (2PC) Win32 reclamation and foreign-state helpers for O9 stage dirs."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import (
    _norm_stage_path,
    _OpenPinnedFn,
    _parse_valid_pub_owner_bytes,
)
from superbrain.adapters.harness._receipt_stage_registry import _WIN32_PUB_CLOSE_ATTEMPTED
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

Win32ReclaimOutcome = Literal[
    "deleted",
    "foreign_untouched",
    "transient_untouched",
    "partial_failed",
    "alive_owner",
]


def _inspect_clean_stage_dir_pin(
    root_pin: PinnedScratchDir,
    dir_pin: PinnedScratchDir,
    entry: Path,
    entry_phys: PhysicalObjectId,
    allowed_names: frozenset[str],
) -> tuple[bool, list[tuple[str, PhysicalObjectId]]]:
    """Validate pinned dir identity, zero markers, and allowlisted regular children without deleting."""
    if (
        dir_pin.physical_id != entry_phys
        or not dir_pin.verify_path_matches(entry)
        or not root_pin.verify_path_matches(entry.parent)
    ):
        return False, []
    prepub_state, _ = dir_pin.inspect_regular_child_identity(".prepublish", dir_pin.resolved_path / ".prepublish")
    pub_marker_state, _ = dir_pin.inspect_regular_child_identity(".published", dir_pin.resolved_path / ".published")
    if prepub_state != "missing" or pub_marker_state != "missing":
        return False, []
    with os.scandir(dir_pin.resolved_path) as it:
        child_names: list[str] = []
        for child in it:
            child_path = dir_pin.resolved_path / child.name
            if (
                child.name not in allowed_names
                or is_reparse_or_symlink(child_path)
                or child.is_symlink()
                or not child.is_file(follow_symlinks=False)
            ):
                return False, []
            child_names.append(child.name)
    identities: list[tuple[str, PhysicalObjectId]] = []
    for child_name in child_names:
        c_state, c_phys = dir_pin.inspect_regular_child_identity(child_name, dir_pin.resolved_path / child_name)
        if c_state != "valid" or c_phys is None:
            return False, []
        identities.append((child_name, c_phys))
    return True, identities


def is_clean_win32_stage_dir(
    entry: Path,
    expected_phys: PhysicalObjectId,
    allowed_names: frozenset[str],
    *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
) -> bool | None:
    """Return True if clean allowlisted-only, False if foreign, or None on transient failure."""
    stat_fn = safe_stat_fn or _safe_stat
    if is_reparse_or_symlink(entry):
        return False
    cur_phys = stat_fn(entry)
    if not entry.exists():
        return False
    if not is_valid_non_symlink_dir(entry) or (cur_phys is not None and cur_phys != expected_phys):
        return False
    if cur_phys is None:
        return None
    try:
        with open_pinned_fn(entry, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(entry):
                return False
            prepub_state, _ = dir_pin.inspect_regular_child_identity(
                ".prepublish", dir_pin.resolved_path / ".prepublish"
            )
            pub_state, _ = dir_pin.inspect_regular_child_identity(
                ".published", dir_pin.resolved_path / ".published"
            )
            if prepub_state != "missing" or pub_state != "missing":
                return False
            with os.scandir(dir_pin.resolved_path) as it:
                for child in it:
                    child_path = dir_pin.resolved_path / child.name
                    if (
                        child.name not in allowed_names
                        or is_reparse_or_symlink(child_path)
                        or child.is_symlink()
                        or not child.is_file(follow_symlinks=False)
                    ):
                        return False
            return True
    except (BrainError, OSError):
        return None


def _safe_stat(path: Path) -> PhysicalObjectId | None:
    try:
        return stat_physical_identity(path)
    except BrainError:
        return None


def _close_committed_children(handles: list[int]) -> bool:
    all_closed = True
    while handles:
        h = handles[-1]
        if not h:
            handles.pop()
            continue
        try:
            sw_mod.win_close_handle(h)
        except (BrainError, OSError):
            all_closed = False
            break
        handles.pop()
    return all_closed


def _close_remaining_handles(handles: list[int]) -> None:
    while handles:
        h = handles[-1]
        if not h:
            handles.pop()
            continue
        try:
            sw_mod.win_close_handle(h)
        except (BrainError, OSError):
            pass
        handles.pop()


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


def _parse_pub_bytes_adapter(
    raw_bytes: bytes,
    expected_dir_token: str,
    expected_root_token: str,
    expected_entry_name: str,
) -> int | None:
    return _parse_valid_pub_owner_bytes(
        raw_bytes,
        expected_dir_token=expected_dir_token,
        expected_root_token=expected_root_token,
        expected_entry_name=expected_entry_name,
    )


def reclaim_win32_stage_dir_2pc(
    root_pin: PinnedScratchDir,
    entry: Path,
    entry_phys: PhysicalObjectId,
    pub_name: str,
    *,
    expected_pub_cid: PhysicalObjectId | None,
    allowed_names: frozenset[str],
    check_dead_pid: bool,
    pid_is_alive_fn: Callable[[int], bool],
    parse_pub_bytes_fn: Callable[[bytes, str, str, str], int | None] = _parse_pub_bytes_adapter,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
    revoke_pub: bool = True,
    on_pub_closing: Callable[[], None] | None = None,
    on_pub_committed: Callable[[], None] | None = None,
    on_pub_unmarked: Callable[[], None] | None = None,
) -> Win32ReclaimOutcome:
    """Atomically reclaim a Win32 stage dir under kernel DACL freeze, preserving owner marker unless committed."""
    stat_fn = safe_stat_fn or _safe_stat
    if not sw_mod.USE_WIN32_HANDLES or root_pin._win_handle is None:
        return "transient_untouched"
    if is_reparse_or_symlink(entry):
        return "foreign_untouched"
    if not is_valid_non_symlink_dir(entry):
        cur_phys = stat_fn(entry)
        return "foreign_untouched" if (entry.exists() or cur_phys is not None) else "transient_untouched"

    opened_child_handles: list[int] = []
    marked_child_handles: list[int] = []
    pub_h = 0
    pub_cid_ref: PhysicalObjectId | None = None
    pub_mark_attempted = False
    pub_close_entered = False
    pub_committed = False
    saved_dacl: tuple[Any, int] | None = None
    dacl_restore_ok = True
    dir_h_ref = 0
    dir_mark_attempted = False
    dir_committed = False
    dir_deleted_ok = False

    def _on_dacl_captured(captured: tuple[Any, int]) -> None:
        nonlocal saved_dacl
        saved_dacl = captured

    def _mark_pub_committed() -> None:
        nonlocal pub_committed
        if not pub_committed:
            pub_committed = True
            if on_pub_committed is not None:
                on_pub_committed()

    def _try_clear_pub_mark() -> bool:
        nonlocal pub_mark_attempted
        if not pub_mark_attempted or not pub_h:
            return True
        if _clear_marks([pub_h]):
            pub_mark_attempted = False
            if on_pub_unmarked is not None:
                on_pub_unmarked()
            elif on_pub_committed is None:
                _WIN32_PUB_CLOSE_ATTEMPTED.discard(_norm_stage_path(entry))
            return True
        return False

    def _commit_close_pub() -> None:
        nonlocal pub_h, pub_mark_attempted, pub_close_entered
        if not pub_h:
            return
        h = pub_h
        if on_pub_closing is not None:
            on_pub_closing()
        elif on_pub_committed is None:
            _WIN32_PUB_CLOSE_ATTEMPTED.add(_norm_stage_path(entry))
        pub_close_entered = True
        try:
            sw_mod.win_close_handle(h)
        except BaseException:
            pub_h = 0
            pub_mark_attempted = False
            still_open = False
            if pub_cid_ref is not None:
                try:
                    still_open = sw_mod.win_physical_id_or_raise(h, root_pin.resolved_path / pub_name) == pub_cid_ref
                except (BrainError, OSError):
                    still_open = False
            if still_open:
                if _clear_marks([h]):
                    if on_pub_unmarked is not None:
                        on_pub_unmarked()
                    elif on_pub_committed is None:
                        _WIN32_PUB_CLOSE_ATTEMPTED.discard(_norm_stage_path(entry))
                try:
                    sw_mod.win_close_handle(h)
                except (BrainError, OSError):
                    pass
            raise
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
                dir_mark_attempted = False
                dir_committed = False
            else:
                dir_committed = True

    def _rollback_before_close() -> tuple[bool, bool]:
        if pub_committed:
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

    def _run_2pc_steps(dir_pin: PinnedScratchDir) -> Win32ReclaimOutcome:
        nonlocal pub_h, pub_cid_ref, pub_mark_attempted, saved_dacl, dir_mark_attempted, dir_deleted_ok
        clean_ok, child_identities = _inspect_clean_stage_dir_pin(
            root_pin, dir_pin, entry, entry_phys, allowed_names
        )
        if not clean_ok:
            return "foreign_untouched"

        expected_name_set: set[str] = set()
        for child_name, expected_c_phys in child_identities:
            expected_name_set.add(child_name)
            status, ch = sw_mod.nt_open_relative(
                dir_h_ref,
                child_name,
                desired_access=sw_mod.NT_DELETE_ACCESS,
                create_disposition=sw_mod.NT_FILE_OPEN,
                create_options=sw_mod.NT_OPEN_NOFOLLOW_REG_OPTS,
                share_access=sw_mod.FILE_SHARE_PIN_DIR,
            )
            if status != 0 or not ch:
                return "foreign_untouched" if status in sw_mod.NT_STATUS_NO_SUCH else "transient_untouched"
            opened_child_handles.append(ch)
            cid = sw_mod.win_physical_id_or_raise(ch, dir_pin.resolved_path / child_name)
            if cid.is_link or cid.is_dir or cid != expected_c_phys:
                return "foreign_untouched"

        with os.scandir(dir_pin.resolved_path) as it:
            if {e.name for e in it} != expected_name_set:
                return "foreign_untouched"

        if revoke_pub:
            assert root_pin._win_handle is not None
            pub_status, raw_pub_h = sw_mod.nt_open_relative(
                root_pin._win_handle,
                pub_name,
                desired_access=sw_mod.NT_DELETE_ACCESS | sw_mod.NT_READ_ATTR_ACCESS,
                create_disposition=sw_mod.NT_FILE_OPEN,
                create_options=sw_mod.NT_OPEN_NOFOLLOW_REG_OPTS,
                share_access=sw_mod.FILE_SHARE_READ_ONLY,
            )
            if pub_status != 0 or not raw_pub_h:
                return "foreign_untouched" if pub_status in sw_mod.NT_STATUS_NO_SUCH else "transient_untouched"
            pub_h = raw_pub_h
            pub_cid = sw_mod.win_physical_id_or_raise(pub_h, root_pin.resolved_path / pub_name)
            pub_cid_ref = pub_cid
            if pub_cid.is_link or pub_cid.is_dir or (expected_pub_cid is not None and pub_cid != expected_pub_cid):
                return "foreign_untouched"
            pub_bytes = sw_mod.win_read_handle_bytes(pub_h, max_bytes=512)
            pid_val = parse_pub_bytes_fn(
                pub_bytes,
                entry_phys.token(),
                root_pin.physical_id.token(),
                entry.name,
            )
            if pid_val is None:
                return "foreign_untouched"
            if check_dead_pid and pid_val != os.getpid() and pid_is_alive_fn(pid_val):
                return "alive_owner"
            pub_mark_attempted = True
            if not sw_mod.win_mark_delete_on_close(pub_h):
                pub_mark_attempted = False
                return "transient_untouched"

        for ch in opened_child_handles:
            marked_child_handles.append(ch)
            if not sw_mod.win_mark_delete_on_close(ch):
                marked_child_handles.pop()
                children_ok, pub_ok = _rollback_before_close()
                if children_ok and pub_ok and not pub_committed:
                    return "transient_untouched"
                return "partial_failed"

        if not sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref):
            children_ok, pub_ok = _rollback_before_close()
            if children_ok and pub_ok and not pub_committed:
                return "transient_untouched"
            return "partial_failed"

        saved_dacl = sw_mod.win_freeze_dir_membership(dir_h_ref, on_captured=_on_dacl_captured)
        if saved_dacl is None:
            children_ok, pub_ok = _rollback_before_close()
            if children_ok and pub_ok and not pub_committed:
                return "transient_untouched"
            return "partial_failed"

        with os.scandir(dir_pin.resolved_path) as it:
            if {e.name for e in it} != expected_name_set:
                children_ok, pub_ok = _rollback_before_close()
                if children_ok and pub_ok and not pub_committed:
                    return "foreign_untouched"
                return "partial_failed"

        if not opened_child_handles:
            use_patched_del = type(dir_pin).delete_empty_pinned_dir is not _DEFAULT_PIN_DELETE_EMPTY_DIR
            dir_mark_attempted = True
            try:
                ok = (
                    dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys)
                    if use_patched_del
                    else sw_mod.win_mark_delete_on_close(dir_h_ref)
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
            if on_pub_closing is None and on_pub_committed is None:
                _WIN32_PUB_CLOSE_ATTEMPTED.discard(_norm_stage_path(entry))
            return "deleted"

        _commit_close_pub()
        if not _close_committed_children(opened_child_handles):
            return "partial_failed"
        marked_child_handles.clear()
        if dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys):
            dir_deleted_ok = True
            if on_pub_closing is None and on_pub_committed is None:
                _WIN32_PUB_CLOSE_ATTEMPTED.discard(_norm_stage_path(entry))
            return "deleted"
        return "partial_failed"

    try:
        with open_pinned_fn(entry, allow_owner_delete=True) as dir_pin:
            if dir_pin._win_handle is None:
                return "transient_untouched"
            dir_h_ref = dir_pin._win_handle
            outcome: Win32ReclaimOutcome = "transient_untouched"
            try:
                outcome = _run_2pc_steps(dir_pin)
            finally:
                if not dir_deleted_ok:
                    if dir_mark_attempted:
                        _rollback_empty_dir_mark()
                    if not dir_committed:
                        dacl_ok = (
                            _restore_dacl()
                            if saved_dacl is not None
                            else sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref)
                        )
                        if not dacl_ok:
                            dacl_restore_ok = False
                            outcome = "partial_failed"
                        if not pub_close_entered and pub_h and pub_mark_attempted and not _try_clear_pub_mark():
                            _commit_close_pub()
                    elif not pub_close_entered and pub_h:
                        _commit_close_pub()
                dir_h_ref = 0
            return outcome
    except (BrainError, OSError):
        children_ok, pub_ok = _rollback_before_close()
        if dir_committed or pub_committed or pub_close_entered or not dacl_restore_ok:
            return "partial_failed"
        return "transient_untouched" if (children_ok and pub_ok) else "partial_failed"
    except BaseException:
        _rollback_before_close()
        raise
    finally:
        if pub_h:
            _close_remaining_handles([pub_h])
        _close_remaining_handles(opened_child_handles)


