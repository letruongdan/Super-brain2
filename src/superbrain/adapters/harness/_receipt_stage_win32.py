"""Two-phase commit (2PC) Win32 reclamation and foreign-state helpers for O9 stage dirs."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _create_exclusive_stage_subdir,
    _entry_name_hash,
    _OpenPinnedFn,
    _parse_valid_pub_owner_bytes,
    _pub_owner_marker_name,
    _verify_exclusive_stage_subdir_handle,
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


def _close_all(handles: list[int]) -> None:
    while handles:
        h = handles.pop()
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
    parse_pub_bytes_fn: Callable[[bytes, str, str, str], int | None],
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] | None = None,
    revoke_pub: bool = True,
    on_pub_committed: Callable[[], None] | None = None,
) -> Win32ReclaimOutcome:
    """Atomically reclaim a Win32 stage dir, preserving ``.stage-pub-*.owner`` unless all preconditions pass."""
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
    pub_mark_attempted = False
    pub_committed = False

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
            return True
        return False

    def _close_pub_committed() -> None:
        nonlocal pub_h, pub_mark_attempted
        _mark_pub_committed()
        if pub_h:
            sw_mod.win_close_handle(pub_h)
            pub_h = 0
            pub_mark_attempted = False

    def _rollback_before_close() -> tuple[bool, bool]:
        nonlocal pub_h, pub_mark_attempted
        children_ok = _clear_marks(marked_child_handles) if marked_child_handles else True
        if children_ok:
            marked_child_handles.clear()
        pub_ok = _try_clear_pub_mark() if children_ok else False
        if not pub_ok and pub_mark_attempted and pub_h:
            _close_pub_committed()
        return children_ok, pub_ok

    try:
        with open_pinned_fn(entry, allow_owner_delete=True) as dir_pin:
            if dir_pin._win_handle is None:
                return "transient_untouched"
            clean_ok, child_identities = _inspect_clean_stage_dir_pin(
                root_pin, dir_pin, entry, entry_phys, allowed_names
            )
            if not clean_ok:
                return "foreign_untouched"

            expected_name_set: set[str] = set()
            for child_name, expected_c_phys in child_identities:
                expected_name_set.add(child_name)
                status, ch = sw_mod.nt_open_relative(
                    dir_pin._win_handle,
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
                pub_status, raw_pub_h = sw_mod.nt_open_relative(
                    root_pin._win_handle,
                    pub_name,
                    desired_access=sw_mod.NT_DELETE_ACCESS | sw_mod.NT_READ_ATTR_ACCESS,
                    create_disposition=sw_mod.NT_FILE_OPEN,
                    create_options=sw_mod.NT_OPEN_NOFOLLOW_REG_OPTS,
                    share_access=sw_mod.FILE_SHARE_READ_ONLY,
                )
                if pub_status != 0 or not raw_pub_h:
                    return (
                        "foreign_untouched" if pub_status in sw_mod.NT_STATUS_NO_SUCH else "transient_untouched"
                    )
                pub_h = raw_pub_h
                pub_cid = sw_mod.win_physical_id_or_raise(pub_h, root_pin.resolved_path / pub_name)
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

            if not opened_child_handles:
                with os.scandir(dir_pin.resolved_path) as it:
                    if any(True for _ in it):
                        if _try_clear_pub_mark():
                            return "foreign_untouched"
                        _close_pub_committed()
                        return "partial_failed"
                if not sw_mod.win_mark_delete_on_close(dir_pin._win_handle):
                    if not _try_clear_pub_mark():
                        _close_pub_committed()
                        return "partial_failed"
                    with os.scandir(dir_pin.resolved_path) as it:
                        return "foreign_untouched" if any(True for _ in it) else "transient_untouched"
                _close_pub_committed()
                return "deleted"

            for ch in opened_child_handles:
                marked_child_handles.append(ch)
                if not sw_mod.win_mark_delete_on_close(ch):
                    marked_child_handles.pop()
                    if _clear_marks(marked_child_handles):
                        marked_child_handles.clear()
                        if _try_clear_pub_mark():
                            return "transient_untouched"
                    _close_pub_committed()
                    return "partial_failed"

            with os.scandir(dir_pin.resolved_path) as it:
                if {e.name for e in it} != expected_name_set:
                    if _clear_marks(marked_child_handles):
                        marked_child_handles.clear()
                        if _try_clear_pub_mark():
                            return "foreign_untouched"
                    _close_pub_committed()
                    return "partial_failed"

            _close_pub_committed()
            _close_all(opened_child_handles)
            marked_child_handles.clear()
            if dir_pin.delete_empty_pinned_dir(entry, expected_physical_id=entry_phys):
                return "deleted"
            return "partial_failed"
    except (BrainError, OSError):
        children_ok, pub_ok = _rollback_before_close()
        if pub_committed:
            return "partial_failed"
        return "transient_untouched" if (children_ok and pub_ok) else "partial_failed"
    except BaseException:
        _rollback_before_close()
        raise
    finally:
        if pub_h:
            _close_all([pub_h])
        _close_all(opened_child_handles)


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


def release_win32_stage_dir_locked(
    canon_dir: Path,
    canon_key: str,
    pending_entry: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, bool],
    pub_name: str,
    allowed_names: frozenset[str],
    pending_cleanup: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, bool]],
    *,
    use_2pc: bool,
    open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool],
    delete_outcome_fn: Callable[[Path, PhysicalObjectId], StageDeleteOutcome],
    record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> None:
    """Execute or retry Win32 stage release, retaining ``pending_cleanup`` across transient/KI errors."""
    _, root_phys, expected_phys, expected_pub_cid, pub_revoked = pending_entry
    parent_dir = canon_dir.parent
    pending_cleanup[canon_key] = pending_entry

    def _on_pub_committed() -> None:
        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, True)

    try:
        if not is_valid_non_symlink_dir(parent_dir):
            return
        with open_pinned_fn(parent_dir) as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(parent_dir):
                return
            if is_reparse_or_symlink(canon_dir):
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                return
            if not canon_dir.exists():
                if pub_revoked:
                    pending_cleanup.pop(canon_key, None)
                    return
                pub_state, pub_cid = root_pin.inspect_regular_child_identity(
                    pub_name, root_pin.resolved_path / pub_name
                )
                if pub_state == "missing":
                    pending_cleanup.pop(canon_key, None)
                    return
                if pub_state != "valid" or pub_cid is None or pub_cid != expected_pub_cid:
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    return
                if revoke_pub_fn(root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False):
                    pending_cleanup.pop(canon_key, None)
                return
            cur_phys = safe_stat_fn(canon_dir)
            if not is_valid_non_symlink_dir(canon_dir) or (cur_phys is not None and cur_phys != expected_phys):
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                return
            if cur_phys is None:
                return
            if use_2pc:
                outcome = reclaim_win32_stage_dir_2pc(
                    root_pin, canon_dir, expected_phys, pub_name,
                    expected_pub_cid=expected_pub_cid, allowed_names=allowed_names,
                    check_dead_pid=False, pid_is_alive_fn=pid_is_alive_fn,
                    parse_pub_bytes_fn=_parse_pub_bytes_adapter, open_pinned_fn=open_pinned_fn,
                    safe_stat_fn=safe_stat_fn, revoke_pub=not pub_revoked, on_pub_committed=_on_pub_committed,
                )
                if outcome == "deleted":
                    pending_cleanup.pop(canon_key, None)
                elif outcome == "foreign_untouched":
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                elif outcome == "partial_failed":
                    _on_pub_committed()
                    clean = is_clean_win32_stage_dir(
                        canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn,
                        safe_stat_fn=safe_stat_fn,
                    )
                    if clean is False:
                        record_foreign_fn(canon_dir, root_pin=root_pin)
                        pending_cleanup.pop(canon_key, None)
                return
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                return
            if not pub_revoked:
                if not revoke_pub_fn(
                    root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False
                ):
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    return
                _on_pub_committed()
            if delete_outcome_fn(canon_dir, expected_phys) == "deleted":
                pending_cleanup.pop(canon_key, None)
                return
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
    except (BrainError, OSError):
        return


def prune_win32_entry_locked(
    root_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId, pub_name: str,
    allowed_names: frozenset[str], *, use_2pc: bool,
    inspect_owner_fn: Callable[..., tuple[bool, PhysicalObjectId | None] | None],
    open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_outcome_fn: Callable[[Path, PhysicalObjectId], StageDeleteOutcome],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> bool:
    """Prune one Win32 stale dir via 2PC or verified hooks; return False to halt scan on guard write error."""
    if use_2pc:
        outcome = reclaim_win32_stage_dir_2pc(
            root_pin, entry, entry_phys, pub_name, expected_pub_cid=None, allowed_names=allowed_names,
            check_dead_pid=True, pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
            open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn,
        )
        if outcome in {"foreign_untouched", "partial_failed"}:
            return record_foreign_fn(entry, root_pin=root_pin)
        return True
    owner_info = inspect_owner_fn(
        root_pin, entry, entry_phys, pub_name, root_pin.resolved_path / pub_name,
        pid_is_alive_fn, open_pinned_fn, allowed_names=allowed_names,
    )
    if owner_info is None:
        return record_foreign_fn(entry, root_pin=root_pin)
    owned_dead, pub_cid = owner_info
    if not owned_dead or pub_cid is None:
        return True
    if not is_valid_non_symlink_dir(entry) or safe_stat_fn(entry) != entry_phys:
        return record_foreign_fn(entry, root_pin=root_pin)
    if not revoke_pub_fn(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=False):
        return record_foreign_fn(entry, root_pin=root_pin)
    return record_foreign_fn(entry, root_pin=root_pin) if delete_outcome_fn(entry, entry_phys) != "deleted" else True


def rollback_win32_prepare_locked(
    root_pin: PinnedScratchDir, cand: Path, cand_phys: PhysicalObjectId, pub_name: str,
    pub_cid: PhysicalObjectId | None, *, use_2pc: bool, open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool], delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> None:
    """Roll back an aborted Win32 prepare via 2PC or empty-verified fallback, preserving markers on foreign state."""
    if pub_cid is not None and use_2pc:
        outcome = reclaim_win32_stage_dir_2pc(
            root_pin, cand, cand_phys, pub_name, expected_pub_cid=pub_cid, allowed_names=frozenset(),
            check_dead_pid=False, pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
            open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn,
        )
        if outcome != "deleted":
            record_foreign_fn(cand, root_pin=root_pin)
        return
    if is_reparse_or_symlink(cand) or not is_valid_non_symlink_dir(cand) or safe_stat_fn(cand) != cand_phys:
        record_foreign_fn(cand, root_pin=root_pin)
        return
    try:
        with os.scandir(cand) as it:
            if any(True for _ in it):
                record_foreign_fn(cand, root_pin=root_pin)
                return
    except OSError:
        record_foreign_fn(cand, root_pin=root_pin)
        return
    revoked = (
        True
        if pub_cid is None
        else revoke_pub_fn(root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=False)
    )
    if not revoked or not delete_empty_fn(cand, cand_phys):
        record_foreign_fn(cand, root_pin=root_pin)


def prepare_win32_stage_dir_locked(
    stage_root: Path, root_pin: PinnedScratchDir, cand: Path, cand_key: str, raw_key: str, pid: int, *,
    close_sub_fn: Callable[[int], None],
    pin_empty_cand_fn: Callable[[PinnedScratchDir, Path, Path, PhysicalObjectId, int], bool],
    use_2pc: bool, open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool], record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    on_committed: Callable[[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, str, str], None],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> Path | None:
    """Create and publish an exclusive Win32 stage dir with verified rollback on any failure."""
    root_phys = root_pin.physical_id
    sub_handle: int | None = None

    def _close_sub() -> None:
        nonlocal sub_handle
        if sub_handle is not None:
            cur_h, sub_handle = sub_handle, None
            close_sub_fn(cur_h)

    try:
        sub_handle, cand_phys = _create_exclusive_stage_subdir(root_pin, cand)
    except (BrainError, OSError):
        return None
    pub_cid: PhysicalObjectId | None = None
    pub_name = _pub_owner_marker_name(cand.name)
    try:
        if (
            safe_stat_fn(cand) != cand_phys
            or not is_valid_non_symlink_dir(cand)
            or not _verify_exclusive_stage_subdir_handle(sub_handle, cand, cand_phys)
        ):
            _close_sub()
            record_foreign_fn(cand, root_pin=root_pin)
            return None
        if not pin_empty_cand_fn(root_pin, stage_root, cand, cand_phys, sub_handle):
            raise OSError("stage dir drifted before owner marker")
        pub_payload = f"{pid}\n{cand_phys.token()}\n{root_phys.token()}\n{_entry_name_hash(cand.name)}\n".encode()
        _, pub_cid = root_pin.create_exclusive_regular_child(pub_name, pub_payload)
        if not pin_empty_cand_fn(root_pin, stage_root, cand, cand_phys, sub_handle):
            raise OSError("stage dir drifted after owner marker")
        _close_sub()
        on_committed(cand, root_phys, cand_phys, pub_cid, cand_key, raw_key)
        return cand
    except BaseException as exc:
        _close_sub()
        rollback_win32_prepare_locked(
            root_pin, cand, cand_phys, pub_name, pub_cid,
            use_2pc=use_2pc, open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn,
            delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn, pid_is_alive_fn=pid_is_alive_fn,
            safe_stat_fn=safe_stat_fn,
        )
        if isinstance(exc, (BrainError, OSError)):
            return None
        raise

