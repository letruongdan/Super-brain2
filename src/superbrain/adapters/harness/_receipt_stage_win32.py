"""Two-phase commit (2PC) Win32 reclamation and foreign-state helpers for O9 stage dirs."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import (
    _entry_name_hash,
    _OpenPinnedFn,
    _parse_valid_pub_owner_bytes,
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


def _reclaim_owner_marker_name(entry_name: str) -> str:
    return f".stage-reclaim-{_entry_name_hash(entry_name)}.owner"


def _handle_matches_expected(h: int, path: Path, expected_cid: PhysicalObjectId) -> bool:
    try:
        return sw_mod.win_physical_id_or_raise(h, path) == expected_cid
    except (BrainError, OSError):
        return False


def _close_committed_children(handles: list[tuple[int, Path, PhysicalObjectId]]) -> bool:
    all_closed = True
    while handles:
        h, path, expected_cid = handles.pop()
        if not h:
            continue
        try:
            sw_mod.win_close_handle(h)
        except (BrainError, OSError):
            if _handle_matches_expected(h, path, expected_cid):
                handles.append((h, path, expected_cid))
            all_closed = False
            break
        except BaseException:
            if _handle_matches_expected(h, path, expected_cid):
                handles.append((h, path, expected_cid))
            raise
    return all_closed


def _close_remaining_handles(handles: list[tuple[int, Path, PhysicalObjectId]]) -> None:
    while handles:
        h, _, _ = handles.pop()
        if h:
            try:
                sw_mod.win_close_handle(h)
            except (BrainError, OSError):
                pass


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

    opened_children: list[tuple[int, Path, PhysicalObjectId]] = []
    marked_child_handles: list[int] = []
    pub_h = 0
    pub_cid_ref: PhysicalObjectId | None = None
    pub_mark_attempted = False
    pub_close_entered = False
    pub_committed = False
    pid_val: int | None = None
    reclaim_name = _reclaim_owner_marker_name(entry.name)
    reclaim_cid: PhysicalObjectId | None = None
    reclaim_created_by_us = False
    owner_verified = False
    freeze_attempted = False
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

    def _inspect_reclaim_marker(*, check_liveness: bool) -> tuple[
        Literal["valid", "missing", "error", "foreign", "alive"], PhysicalObjectId | None, int | None
    ]:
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
        if check_liveness and check_dead_pid and r_pid != os.getpid() and pid_is_alive_fn(r_pid):
            return "alive", None, r_pid
        return "valid", r_cid, r_pid

    def _delete_reclaim_best_effort(*, only_created: bool) -> None:
        nonlocal reclaim_cid, reclaim_created_by_us
        if reclaim_cid is None or (only_created and not reclaim_created_by_us):
            return
        try:
            if root_pin.delete_regular_child(reclaim_name, expected_physical_id=reclaim_cid):
                reclaim_cid = None
                reclaim_created_by_us = False
        except (BrainError, OSError):
            pass

    def _try_clear_pub_mark() -> bool:
        nonlocal pub_mark_attempted
        if not pub_mark_attempted or not pub_h:
            return True
        if _clear_marks([pub_h]):
            pub_mark_attempted = False
            if on_pub_unmarked is not None:
                on_pub_unmarked()
            _delete_reclaim_best_effort(only_created=True)
            return True
        return False

    def _ensure_reclaim_marker() -> None:
        nonlocal reclaim_cid, reclaim_created_by_us
        if reclaim_cid is not None:
            return
        r_status, r_cid, _ = _inspect_reclaim_marker(check_liveness=True)
        if r_status == "valid" and r_cid is not None:
            reclaim_cid = r_cid
            return
        if r_status != "missing":
            raise OSError("conflicting or invalid reclaim marker")
        payload = (
            f"{os.getpid()}\n{entry_phys.token()}\n{root_pin.physical_id.token()}\n"
            f"{_entry_name_hash(entry.name)}\n"
        ).encode()
        _, created_cid = root_pin.create_exclusive_regular_child(reclaim_name, payload)
        reclaim_cid = created_cid
        reclaim_created_by_us = True

    def _commit_close_pub() -> None:
        nonlocal pub_h, pub_mark_attempted, pub_close_entered
        if not pub_h:
            return
        _ensure_reclaim_marker()
        h = pub_h
        if on_pub_closing is not None:
            on_pub_closing()
        pub_close_entered = True
        try:
            sw_mod.win_close_handle(h)
        except BaseException:
            if pub_cid_ref is not None and _handle_matches_expected(h, root_pin.resolved_path / pub_name, pub_cid_ref):
                if _clear_marks([h]):
                    pub_mark_attempted = False
                    if on_pub_unmarked is not None:
                        on_pub_unmarked()
                    _delete_reclaim_best_effort(only_created=True)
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

    def _abort_with_rollback(fail_outcome: Win32ReclaimOutcome = "transient_untouched") -> Win32ReclaimOutcome:
        children_ok, pub_ok = _rollback_before_close()
        return fail_outcome if (children_ok and pub_ok and not pub_committed) else "partial_failed"

    def _verify_owner_before_dir_open() -> Win32ReclaimOutcome | None:
        nonlocal pub_h, pub_cid_ref, pid_val, owner_verified, reclaim_cid
        if not revoke_pub:
            owner_verified = True
            r_status, r_cid, _ = _inspect_reclaim_marker(check_liveness=False)
            if r_status == "error":
                return "transient_untouched"
            if r_status == "valid" and r_cid is not None:
                reclaim_cid = r_cid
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
                return "foreign_untouched"
            pub_bytes = sw_mod.win_read_handle_bytes(pub_h, max_bytes=512)
            pid_val = parse_pub_bytes_fn(pub_bytes, entry_phys.token(), root_pin.physical_id.token(), entry.name)
            if pid_val is None:
                return "foreign_untouched"
            owner_verified = True
            return None
        if pub_status in sw_mod.NT_STATUS_NO_SUCH:
            r_status, r_cid, r_pid = _inspect_reclaim_marker(check_liveness=False)
            if r_status == "error":
                return "transient_untouched"
            if r_status != "valid" or r_cid is None:
                return "foreign_untouched"
            pid_val = r_pid
            owner_verified = True
            reclaim_cid = r_cid
            return None
        return "transient_untouched"

    def _run_2pc_steps(dir_pin: PinnedScratchDir) -> Win32ReclaimOutcome:
        nonlocal pub_mark_attempted, freeze_attempted, saved_dacl, dir_mark_attempted, dir_deleted_ok
        if (
            dir_pin.physical_id != entry_phys
            or not dir_pin.verify_path_matches(entry)
            or not root_pin.verify_path_matches(entry.parent)
        ):
            return "foreign_untouched"

        clean_ok, child_identities = _inspect_clean_stage_dir_pin(
            root_pin, dir_pin, entry, entry_phys, allowed_names
        )
        if not clean_ok:
            if owner_verified and not sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref):
                return "partial_failed"
            return "foreign_untouched"

        if check_dead_pid and pid_val is not None and pid_val != os.getpid() and pid_is_alive_fn(pid_val):
            return "alive_owner"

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
            child_path = dir_pin.resolved_path / child_name
            opened_children.append((ch, child_path, expected_c_phys))
            cid = sw_mod.win_physical_id_or_raise(ch, child_path)
            if cid.is_link or cid.is_dir or cid != expected_c_phys:
                return "foreign_untouched"

        with os.scandir(dir_pin.resolved_path) as it:
            if {e.name for e in it} != expected_name_set:
                return "foreign_untouched"

        if pub_h:
            pub_mark_attempted = True
            if not sw_mod.win_mark_delete_on_close(pub_h):
                pub_mark_attempted = False
                return "transient_untouched"

        for ch, _, _ in opened_children:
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
            _delete_reclaim_best_effort(only_created=False)
            return "deleted"

        _commit_close_pub()
        if not _close_committed_children(opened_children):
            return "partial_failed"
        marked_child_handles.clear()
        if dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys):
            dir_deleted_ok = True
            _delete_reclaim_best_effort(only_created=False)
            return "deleted"
        return "partial_failed"

    try:
        if stat_fn(entry) != entry_phys:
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
            finally:
                if not dir_deleted_ok:
                    if dir_mark_attempted:
                        _rollback_empty_dir_mark()
                    if not dir_committed:
                        if saved_dacl is not None:
                            dacl_ok = _restore_dacl()
                        elif freeze_attempted and owner_verified:
                            dacl_ok = sw_mod.win_unfreeze_dir_dacl_if_frozen(dir_h_ref)
                        else:
                            dacl_ok = True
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
        if check_dead_pid and pid_val is not None and pid_val != os.getpid() and pid_is_alive_fn(pid_val):
            return "alive_owner"
        return "transient_untouched" if (children_ok and pub_ok) else "partial_failed"
    except BaseException:
        _rollback_before_close()
        raise
    finally:
        if pub_h:
            if pub_close_entered:
                if pub_cid_ref is not None and _handle_matches_expected(
                    pub_h, root_pin.resolved_path / pub_name, pub_cid_ref
                ):
                    if pub_mark_attempted and _clear_marks([pub_h]):
                        pub_mark_attempted = False
                        if on_pub_unmarked is not None:
                            on_pub_unmarked()
                        _delete_reclaim_best_effort(only_created=True)
                    try:
                        sw_mod.win_close_handle(pub_h)
                    except (BrainError, OSError):
                        pass
                pub_h = 0
            else:
                _close_remaining_handles([(pub_h, root_pin.resolved_path / pub_name, pub_cid_ref or entry_phys)])
                pub_h = 0
        _close_remaining_handles(opened_children)


