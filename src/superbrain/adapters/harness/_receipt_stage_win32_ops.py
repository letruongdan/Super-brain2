"""Win32 stage release, stale-dir pruning, and exclusive prepare orchestration helpers."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _create_exclusive_stage_subdir,
    _entry_name_hash,
    _OpenPinnedFn,
    _pub_owner_marker_name,
    _verify_exclusive_stage_subdir_handle,
)
from superbrain.adapters.harness._receipt_stage_win32 import (
    _parse_pub_bytes_adapter,
    _safe_stat,
    is_clean_win32_stage_dir,
    reclaim_win32_stage_dir_2pc,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
)
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId


def _inspect_surviving_pub(
    root_pin: PinnedScratchDir,
    pub_name: str,
) -> tuple[str, PhysicalObjectId | None]:
    try:
        return root_pin.inspect_regular_child_identity(pub_name, root_pin.resolved_path / pub_name)
    except (BrainError, OSError):
        return "error", None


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
    pub_close_attempted: set[str] | None = None,
) -> None:
    """Execute or retry Win32 stage release, retaining ``pending_cleanup`` across transient/KI errors."""
    _, root_phys, expected_phys, expected_pub_cid, pub_revoked = pending_entry
    parent_dir = canon_dir.parent
    pending_cleanup[canon_key] = pending_entry

    def _on_pub_closing() -> None:
        if pub_close_attempted is not None:
            pub_close_attempted.add(canon_key)

    def _on_pub_committed() -> None:
        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, True)
        if pub_close_attempted is not None:
            pub_close_attempted.discard(canon_key)

    def _on_pub_unmarked() -> None:
        if pub_close_attempted is not None:
            pub_close_attempted.discard(canon_key)

    def _clear_pub_attempted() -> None:
        if pub_close_attempted is not None:
            pub_close_attempted.discard(canon_key)

    try:
        if not is_valid_non_symlink_dir(parent_dir):
            return
        with open_pinned_fn(parent_dir) as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(parent_dir):
                return
            if is_reparse_or_symlink(canon_dir):
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                _clear_pub_attempted()
                return
            close_uncertain = pub_close_attempted is not None and canon_key in pub_close_attempted
            if not canon_dir.exists():
                pub_state, pub_cid = _inspect_surviving_pub(root_pin, pub_name)
                if pub_state == "error":
                    return
                if pub_state == "missing":
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                    return
                if pub_state != "valid" or pub_cid is None or pub_cid != expected_pub_cid:
                    if not pub_revoked and not close_uncertain:
                        record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                    return
                _clear_pub_attempted()
                pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, False)
                if revoke_pub_fn(root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False):
                    pending_cleanup.pop(canon_key, None)
                return
            cur_phys = safe_stat_fn(canon_dir)
            if not is_valid_non_symlink_dir(canon_dir) or (cur_phys is not None and cur_phys != expected_phys):
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                _clear_pub_attempted()
                return
            if cur_phys is None:
                return
            effective_pub_revoked = pub_revoked
            if pub_revoked or close_uncertain:
                pub_state, pub_cid = _inspect_surviving_pub(root_pin, pub_name)
                if pub_state == "error":
                    return
                if pub_state == "missing":
                    effective_pub_revoked = True
                    pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, True)
                    _clear_pub_attempted()
                elif pub_state == "valid" and pub_cid == expected_pub_cid:
                    effective_pub_revoked = False
                    pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, False)
                    _clear_pub_attempted()
                else:
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                    return
            if use_2pc:
                outcome = reclaim_win32_stage_dir_2pc(
                    root_pin, canon_dir, expected_phys, pub_name,
                    expected_pub_cid=expected_pub_cid, allowed_names=allowed_names,
                    check_dead_pid=False, pid_is_alive_fn=pid_is_alive_fn,
                    parse_pub_bytes_fn=_parse_pub_bytes_adapter, open_pinned_fn=open_pinned_fn,
                    safe_stat_fn=safe_stat_fn, revoke_pub=not effective_pub_revoked,
                    on_pub_closing=_on_pub_closing, on_pub_committed=_on_pub_committed,
                    on_pub_unmarked=_on_pub_unmarked,
                )
                if outcome == "deleted":
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                elif outcome == "foreign_untouched":
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                elif outcome == "partial_failed":
                    clean = is_clean_win32_stage_dir(
                        canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn,
                        safe_stat_fn=safe_stat_fn,
                    )
                    if clean is False:
                        record_foreign_fn(canon_dir, root_pin=root_pin)
                        pending_cleanup.pop(canon_key, None)
                        _clear_pub_attempted()
                return
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                _clear_pub_attempted()
                return
            if not effective_pub_revoked:
                if not revoke_pub_fn(
                    root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False
                ):
                    record_foreign_fn(canon_dir, root_pin=root_pin)
                    pending_cleanup.pop(canon_key, None)
                    _clear_pub_attempted()
                    return
                _on_pub_committed()
            if delete_outcome_fn(canon_dir, expected_phys) == "deleted":
                pending_cleanup.pop(canon_key, None)
                _clear_pub_attempted()
                return
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                record_foreign_fn(canon_dir, root_pin=root_pin)
                pending_cleanup.pop(canon_key, None)
                _clear_pub_attempted()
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
        if outcome in {"foreign_untouched", "partial_failed"}:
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
    on_rollback_registry: Callable[[Path, PhysicalObjectId, str, str], None] | None = None,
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
    reg_attempted = False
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
        reg_attempted = True
        on_committed(cand, root_phys, cand_phys, pub_cid, cand_key, raw_key)
        return cand
    except BaseException as exc:
        _close_sub()
        if reg_attempted and on_rollback_registry is not None:
            on_rollback_registry(cand, root_phys, cand_key, raw_key)
        rollback_win32_prepare_locked(
            root_pin, cand, cand_phys, pub_name, pub_cid,
            use_2pc=use_2pc, open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn,
            delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn, pid_is_alive_fn=pid_is_alive_fn,
            safe_stat_fn=safe_stat_fn,
        )
        if isinstance(exc, (BrainError, OSError)):
            return None
        raise


def rollback_outer_win32_prepare_locked(
    stage_root: Path,
    committed: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, str, str],
    *,
    use_2pc: bool,
    open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> bool:
    """Re-open ``stage_root`` after outer ``root_pin.__exit__`` failure and undo Win32 stage artifacts."""
    c_dir, r_phys, c_phys, p_cid, _, _ = committed
    try:
        if not is_valid_non_symlink_dir(stage_root):
            return False
        with open_pinned_fn(stage_root) as rb_root:
            if rb_root.physical_id != r_phys or not rb_root.verify_path_matches(stage_root):
                return False
            rollback_win32_prepare_locked(
                rb_root, c_dir, c_phys, _pub_owner_marker_name(c_dir.name), p_cid,
                use_2pc=use_2pc, open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn,
                delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn,
                pid_is_alive_fn=pid_is_alive_fn, safe_stat_fn=safe_stat_fn,
            )
            return True
    except (BrainError, OSError):
        return False
