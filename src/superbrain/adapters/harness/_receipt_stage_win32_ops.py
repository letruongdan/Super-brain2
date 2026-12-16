"""Win32 stage release, stale-dir pruning, and exclusive prepare orchestration helpers."""

from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Literal

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _create_exclusive_stage_subdir,
    _entry_name_hash,
    _OpenPinnedFn,
    _parse_valid_pub_owner_bytes,
    _pub_owner_marker_name,
    _verify_exclusive_stage_subdir_handle,
)
from superbrain.adapters.harness._receipt_stage_win32 import (
    _handle_probe_state,
    _parse_pub_bytes_adapter,
    _reclaim_owner_marker_name,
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


def _inspect_regular_safe(root_pin: PinnedScratchDir, name: str) -> tuple[str, PhysicalObjectId | None]:
    try:
        return root_pin.inspect_regular_child_identity(name, root_pin.resolved_path / name)
    except (BrainError, OSError):
        return "error", None


def _inspect_owner_marker_child(
    root_pin: PinnedScratchDir, marker_name: str, entry_name: str, expected_phys: PhysicalObjectId,
    *, pid_is_alive_fn: Callable[[int], bool] | None = None,
) -> tuple[Literal["valid", "missing", "error", "foreign", "alive"], PhysicalObjectId | None]:
    m_path = root_pin.resolved_path / marker_name
    m_state, m_cid = _inspect_regular_safe(root_pin, marker_name)
    if m_state in {"error", "missing"}:
        return ("error" if m_state == "error" else "missing"), None
    if m_state != "valid" or m_cid is None:
        return "foreign", None
    try:
        read_cid, raw_bytes = root_pin.read_regular_child_verified(marker_name, m_path)
    except (BrainError, OSError):
        return "error", None
    if read_cid != m_cid:
        return "foreign", None
    pid_val = _parse_valid_pub_owner_bytes(
        raw_bytes, expected_dir_token=expected_phys.token(),
        expected_root_token=root_pin.physical_id.token(), expected_entry_name=entry_name,
    )
    if pid_val is None:
        return "foreign", None
    if pid_is_alive_fn is not None and pid_val != os.getpid():
        try:
            if pid_is_alive_fn(pid_val):
                return "alive", None
        except (OverflowError, ValueError):
            return "foreign", None
    return "valid", m_cid


def _inspect_matching_reclaim_marker(
    root_pin: PinnedScratchDir, entry_name: str, expected_phys: PhysicalObjectId,
    *, pid_is_alive_fn: Callable[[int], bool] | None = None,
) -> tuple[Literal["valid", "missing", "error", "foreign", "alive"], PhysicalObjectId | None]:
    return _inspect_owner_marker_child(
        root_pin, _reclaim_owner_marker_name(entry_name), entry_name, expected_phys, pid_is_alive_fn=pid_is_alive_fn
    )


def _cleanup_matching_reclaim_marker(
    root_pin: PinnedScratchDir, entry_name: str, expected_phys: PhysicalObjectId,
) -> Literal["deleted", "missing", "error", "foreign"]:
    r_status, r_cid = _inspect_matching_reclaim_marker(root_pin, entry_name, expected_phys)
    if r_status != "valid" or r_cid is None:
        return "missing" if r_status == "missing" else ("error" if r_status == "error" else "foreign")
    try:
        ok = root_pin.delete_regular_child(_reclaim_owner_marker_name(entry_name), expected_physical_id=r_cid)
        return "deleted" if ok else "error"
    except (BrainError, OSError):
        return "error"


def release_win32_stage_dir_locked(
    canon_dir: Path,
    canon_key: str,
    pending_entry: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool],
    pub_name: str,
    allowed_names: frozenset[str],
    pending_cleanup: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]],
    *,
    use_2pc: bool,
    open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool],
    delete_outcome_fn: Callable[[Path, PhysicalObjectId], StageDeleteOutcome],
    record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
    pinned_root: PinnedScratchDir | None = None,
    empty_only_keys: set[str] | None = None,
) -> bool:
    """Execute or retry Win32 stage release, preserving ``pending_cleanup`` if guard write or I/O fails."""
    _, root_phys, expected_phys, expected_pub_cid, pub_revoked = pending_entry
    parent_dir = canon_dir.parent
    pending_cleanup[canon_key] = pending_entry

    def _pop_pending() -> None:
        pending_cleanup.pop(canon_key, None)
        if empty_only_keys is not None:
            empty_only_keys.discard(canon_key)

    def _on_pub_committed() -> None:
        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, True)

    def _abort_foreign(root_pin: PinnedScratchDir) -> bool:
        ok = record_foreign_fn(canon_dir, root_pin=root_pin)
        if ok:
            _pop_pending()
        return ok

    try:
        if pinned_root is None and not is_valid_non_symlink_dir(parent_dir):
            return True
        cm = nullcontext(pinned_root) if pinned_root is not None else open_pinned_fn(parent_dir)
        with cm as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(parent_dir):
                return True
            if is_reparse_or_symlink(canon_dir):
                return _abort_foreign(root_pin)
            if not canon_dir.exists():
                if expected_pub_cid is None:
                    rc_state = _cleanup_matching_reclaim_marker(root_pin, canon_dir.name, expected_phys)
                    if rc_state == "error":
                        return True
                    if rc_state == "foreign":
                        return _abort_foreign(root_pin)
                    _pop_pending()
                    return True
                pub_state, pub_cid = _inspect_regular_safe(root_pin, pub_name)
                if pub_state == "error":
                    return True
                if pub_state == "missing":
                    rc_state = _cleanup_matching_reclaim_marker(root_pin, canon_dir.name, expected_phys)
                    if rc_state == "error":
                        return True
                    if rc_state == "foreign":
                        return _abort_foreign(root_pin)
                    _pop_pending()
                    return True
                if pub_state != "valid" or pub_cid is None or pub_cid != expected_pub_cid:
                    if not pub_revoked:
                        return _abort_foreign(root_pin)
                    _pop_pending()
                    return True
                pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, expected_pub_cid, False)
                if revoke_pub_fn(root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False):
                    _cleanup_matching_reclaim_marker(root_pin, canon_dir.name, expected_phys)
                    _pop_pending()
                return True
            cur_phys = safe_stat_fn(canon_dir)
            if not is_valid_non_symlink_dir(canon_dir) or (cur_phys is not None and cur_phys != expected_phys):
                return _abort_foreign(root_pin)
            if cur_phys is None:
                return True
            effective_pub_revoked = True if expected_pub_cid is None else pub_revoked
            if expected_pub_cid is not None and pub_revoked:
                pub_state, pub_cid = _inspect_regular_safe(root_pin, pub_name)
                if pub_state == "error":
                    return True
                if pub_state == "valid" and pub_cid == expected_pub_cid:
                    effective_pub_revoked = False
                    pending_cleanup[canon_key] = (
                        canon_dir, root_phys, expected_phys, expected_pub_cid, False
                    )
                elif pub_state == "missing":
                    effective_pub_revoked = True
                else:
                    return _abort_foreign(root_pin)
            if use_2pc:
                outcome = reclaim_win32_stage_dir_2pc(
                    root_pin, canon_dir, expected_phys, pub_name,
                    expected_pub_cid=expected_pub_cid, allowed_names=allowed_names,
                    check_dead_pid=False, pid_is_alive_fn=pid_is_alive_fn,
                    parse_pub_bytes_fn=_parse_pub_bytes_adapter, open_pinned_fn=open_pinned_fn,
                    safe_stat_fn=safe_stat_fn, revoke_pub=not effective_pub_revoked,
                    on_pub_committed=_on_pub_committed,
                )
                if outcome == "deleted":
                    _pop_pending()
                elif outcome == "foreign_untouched":
                    return _abort_foreign(root_pin)
                elif outcome == "partial_failed":
                    clean = is_clean_win32_stage_dir(
                        canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn,
                        safe_stat_fn=safe_stat_fn,
                    )
                    if clean is False:
                        return _abort_foreign(root_pin)
                return True
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                return _abort_foreign(root_pin)
            if not effective_pub_revoked:
                assert expected_pub_cid is not None
                p_state, _ = _inspect_regular_safe(root_pin, pub_name)
                if p_state == "missing":
                    r_status, _ = _inspect_matching_reclaim_marker(root_pin, canon_dir.name, expected_phys)
                    if r_status == "error":
                        return True
                    if r_status != "valid":
                        return _abort_foreign(root_pin)
                elif not revoke_pub_fn(
                    root_pin, canon_dir, expected_phys, pub_name, expected_pub_cid, allow_missing=False
                ):
                    return _abort_foreign(root_pin)
                _on_pub_committed()
            if delete_outcome_fn(canon_dir, expected_phys) == "deleted":
                _cleanup_matching_reclaim_marker(root_pin, canon_dir.name, expected_phys)
                _pop_pending()
                return True
            if is_clean_win32_stage_dir(
                canon_dir, expected_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            ) is False:
                return _abort_foreign(root_pin)
            return True
    except (BrainError, OSError):
        return True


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
        if outcome == "foreign_untouched":
            return record_foreign_fn(entry, root_pin=root_pin)
        if outcome == "partial_failed":
            clean = is_clean_win32_stage_dir(
                entry, entry_phys, allowed_names, open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            )
            if clean is False:
                return record_foreign_fn(entry, root_pin=root_pin)
            pub_alive = _inspect_owner_marker_child(
                root_pin, pub_name, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn
            )[0] in {"valid", "error", "alive"}
            rec_alive = _inspect_matching_reclaim_marker(
                root_pin, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn
            )[0] in {"valid", "error", "alive"}
            if pub_alive or rec_alive:
                return True
            return record_foreign_fn(entry, root_pin=root_pin)
        return True
    owner_info = inspect_owner_fn(
        root_pin, entry, entry_phys, pub_name, root_pin.resolved_path / pub_name,
        pid_is_alive_fn, open_pinned_fn, allowed_names=allowed_names,
    )
    used_reclaim = False
    if owner_info is None:
        p_state, _ = _inspect_regular_safe(root_pin, pub_name)
        if p_state != "missing":
            return record_foreign_fn(entry, root_pin=root_pin)
        r_status, r_cid = _inspect_matching_reclaim_marker(
            root_pin, entry.name, entry_phys, pid_is_alive_fn=pid_is_alive_fn
        )
        if r_status == "error":
            return True
        if r_status == "alive":
            return True
        if r_status != "valid" or r_cid is None:
            return record_foreign_fn(entry, root_pin=root_pin)
        used_reclaim = True
    else:
        owned_dead, pub_cid = owner_info
        if not owned_dead or pub_cid is None:
            return True
        if not is_valid_non_symlink_dir(entry) or safe_stat_fn(entry) != entry_phys:
            return record_foreign_fn(entry, root_pin=root_pin)
        if not revoke_pub_fn(root_pin, entry, entry_phys, pub_name, pub_cid, allow_missing=False):
            return record_foreign_fn(entry, root_pin=root_pin)
    if not is_valid_non_symlink_dir(entry) or safe_stat_fn(entry) != entry_phys:
        return record_foreign_fn(entry, root_pin=root_pin)
    if delete_outcome_fn(entry, entry_phys) != "deleted":
        return record_foreign_fn(entry, root_pin=root_pin)
    if used_reclaim:
        _cleanup_matching_reclaim_marker(root_pin, entry.name, entry_phys)
    return True


def sweep_orphan_win32_reclaim_markers_locked(
    entries: list[Path],
    root_pin: PinnedScratchDir,
    live_dirs: set[Path],
    pending_cleanup: dict[str, tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]],
    pid_is_alive_fn: Callable[[int], bool],
) -> None:
    """Remove verified dead/own orphan ``.stage-reclaim-*.owner`` markers whose entry is already gone."""
    active_hashes = (
        {_entry_name_hash(e.name) for e in entries}
        | {_entry_name_hash(p.name) for p in live_dirs}
        | {_entry_name_hash(v[0].name) for v in pending_cleanup.values() if v[1] == root_pin.physical_id}
    )
    root_token = root_pin.physical_id.token()
    for entry in entries:
        name = entry.name
        if not name.startswith(".stage-reclaim-") or not name.endswith(".owner"):
            continue
        marker_hash = name.removeprefix(".stage-reclaim-").removesuffix(".owner")
        if len(marker_hash) != 32 or not all(ch in "0123456789abcdef" for ch in marker_hash):
            continue
        if marker_hash in active_hashes:
            continue
        r_state, r_cid = _inspect_regular_safe(root_pin, name)
        if r_state != "valid" or r_cid is None:
            continue
        try:
            read_cid, raw_bytes = root_pin.read_regular_child_verified(name, root_pin.resolved_path / name)
            if read_cid != r_cid:
                continue
            lines = raw_bytes.decode("utf-8").splitlines()
            if len(lines) != 4 or lines[2] != root_token or lines[3] != marker_hash:
                continue
            pid_val = int(lines[0])
            if pid_val <= 0 or (pid_val != os.getpid() and pid_is_alive_fn(pid_val)):
                continue
            root_pin.delete_regular_child(name, expected_physical_id=r_cid)
        except (BrainError, OSError, UnicodeDecodeError, ValueError):
            continue


def rollback_win32_prepare_locked(
    root_pin: PinnedScratchDir, cand: Path, cand_phys: PhysicalObjectId, pub_name: str,
    pub_cid: PhysicalObjectId | None, *, use_2pc: bool, open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool], delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    record_foreign_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> bool:
    """Roll back an aborted Win32 prepare via 2PC or empty fallback; return False if cleanup remains pending."""
    if pub_cid is not None and use_2pc:
        outcome = reclaim_win32_stage_dir_2pc(
            root_pin, cand, cand_phys, pub_name, expected_pub_cid=pub_cid, allowed_names=frozenset(),
            check_dead_pid=False, pid_is_alive_fn=pid_is_alive_fn, parse_pub_bytes_fn=_parse_pub_bytes_adapter,
            open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn,
        )
        if outcome == "deleted":
            return True
        if outcome == "foreign_untouched":
            return bool(record_foreign_fn(cand, root_pin=root_pin))
        if outcome == "partial_failed":
            clean = is_clean_win32_stage_dir(
                cand, cand_phys, frozenset(), open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
            )
            if clean is False:
                return bool(record_foreign_fn(cand, root_pin=root_pin))
        return False
    if is_reparse_or_symlink(cand):
        return bool(record_foreign_fn(cand, root_pin=root_pin))
    if not cand.exists():
        if pub_cid is not None and not revoke_pub_fn(root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=True):
            return False
        _cleanup_matching_reclaim_marker(root_pin, cand.name, cand_phys)
        return True
    cur_phys = safe_stat_fn(cand)
    if not is_valid_non_symlink_dir(cand) or (cur_phys is not None and cur_phys != cand_phys):
        return bool(record_foreign_fn(cand, root_pin=root_pin))
    if cur_phys is None:
        return False
    try:
        with os.scandir(cand) as it:
            if any(True for _ in it):
                return bool(record_foreign_fn(cand, root_pin=root_pin))
    except OSError:
        return False
    revoked = (
        True
        if pub_cid is None
        else revoke_pub_fn(root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=False)
    )
    if not revoked:
        return bool(record_foreign_fn(cand, root_pin=root_pin))
    if not delete_empty_fn(cand, cand_phys):
        clean = is_clean_win32_stage_dir(
            cand, cand_phys, frozenset(), open_pinned_fn=open_pinned_fn, safe_stat_fn=safe_stat_fn
        )
        if clean is False:
            return bool(record_foreign_fn(cand, root_pin=root_pin))
        return False
    _cleanup_matching_reclaim_marker(root_pin, cand.name, cand_phys)
    return True


def prepare_win32_stage_dir_locked(
    stage_root: Path, root_pin: PinnedScratchDir, cand: Path, cand_key: str, raw_key: str, pid: int, *,
    close_sub_fn: Callable[[int], None],
    pin_empty_cand_fn: Callable[[PinnedScratchDir, Path, Path, PhysicalObjectId, int], bool],
    use_2pc: bool, open_pinned_fn: _OpenPinnedFn, revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool], record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    on_committed: Callable[[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId, str, str], None],
    on_rollback_registry: Callable[[Path, PhysicalObjectId, str, str], None] | None = None,
    on_pending_cleanup: Callable[[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, str, str], None]
    | None = None,
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
) -> Path | None:
    """Create and publish an exclusive Win32 stage dir with verified single-transfer close and rollback."""
    root_phys = root_pin.physical_id
    sub_handle: int | None = None
    cand_phys_ref: PhysicalObjectId | None = None
    sub_close_attempted = False

    def _close_sub() -> None:
        nonlocal sub_handle, sub_close_attempted
        if sub_handle is None:
            return
        if sub_close_attempted:
            if cand_phys_ref is not None and _handle_probe_state(sub_handle, cand, cand_phys_ref) == "match":
                sub_close_attempted = False
            else:
                sub_handle = None
                sub_close_attempted = False
                return
        cur_h = sub_handle
        sub_close_attempted = True
        try:
            close_sub_fn(cur_h)
        except BaseException:
            probe = "mismatch" if cand_phys_ref is None else _handle_probe_state(cur_h, cand, cand_phys_ref)
            if probe == "mismatch":
                sub_handle = None
                sub_close_attempted = False
            elif probe == "match":
                sub_close_attempted = False
                try:
                    close_sub_fn(cur_h)
                except (BrainError, OSError):
                    if cand_phys_ref is not None and _handle_probe_state(cur_h, cand, cand_phys_ref) == "mismatch":
                        sub_handle = None
                        sub_close_attempted = False
                    else:
                        sub_handle = cur_h
                        sub_close_attempted = True
                except BaseException:
                    sub_handle = cur_h
                    sub_close_attempted = True
                    raise
                else:
                    sub_handle = None
            else:
                sub_handle = cur_h
                sub_close_attempted = True
            raise
        sub_handle = None
        sub_close_attempted = False

    try:
        sub_handle, cand_phys = _create_exclusive_stage_subdir(root_pin, cand)
        cand_phys_ref = cand_phys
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
            if not record_foreign_fn(cand, root_pin=root_pin) and on_pending_cleanup is not None:
                on_pending_cleanup(cand, root_phys, cand_phys, None, cand_key, raw_key)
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
        if pub_cid is None:
            p_state, disk_pub_cid = _inspect_regular_safe(root_pin, pub_name)
            if p_state == "valid" and disk_pub_cid is not None:
                try:
                    read_cid, raw_bytes = root_pin.read_regular_child_verified(
                        pub_name, root_pin.resolved_path / pub_name
                    )
                    if (
                        read_cid == disk_pub_cid
                        and _parse_pub_bytes_adapter(
                            raw_bytes, cand_phys.token(), root_phys.token(), cand.name
                        )
                        is not None
                    ):
                        pub_cid = disk_pub_cid
                except (BrainError, OSError):
                    pass
        resolved = rollback_win32_prepare_locked(
            root_pin, cand, cand_phys, pub_name, pub_cid,
            use_2pc=use_2pc, open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn,
            delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn, pid_is_alive_fn=pid_is_alive_fn,
            safe_stat_fn=safe_stat_fn,
        )
        if not resolved and on_pending_cleanup is not None:
            on_pending_cleanup(cand, root_phys, cand_phys, pub_cid, cand_key, raw_key)
        if isinstance(exc, (BrainError, OSError)):
            return None
        raise


def rollback_outer_win32_prepare_locked(
    stage_root: Path,
    committed: tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, str, str],
    *,
    use_2pc: bool,
    open_pinned_fn: _OpenPinnedFn,
    revoke_pub_fn: Callable[..., bool],
    delete_empty_fn: Callable[[Path, PhysicalObjectId], bool],
    record_foreign_fn: Callable[..., bool],
    pid_is_alive_fn: Callable[[int], bool],
    safe_stat_fn: Callable[[Path], PhysicalObjectId | None] = _safe_stat,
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
                rb_root, c_dir, c_phys, _pub_owner_marker_name(c_dir.name), p_cid,
                use_2pc=use_2pc, open_pinned_fn=open_pinned_fn, revoke_pub_fn=revoke_pub_fn,
                delete_empty_fn=delete_empty_fn, record_foreign_fn=record_foreign_fn,
                pid_is_alive_fn=pid_is_alive_fn, safe_stat_fn=safe_stat_fn,
            )
    except (BrainError, OSError):
        return False
