"""Handle-ownership retention, drain-all cleanup, and owner/scope marker helpers for Win32 O9 staging."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import superbrain.adapters.harness._scratch_win32 as sw_mod
from superbrain.adapters.harness._receipt_stage_ops import (
    _entry_name_hash,
    _OpenPinnedFn,
    _parse_valid_pub_owner_bytes,
    _safe_stat_dir_phys,
    _stage_pinned_regular_file_impl,
    _unlink_pinned_child_if_matches_impl,
)
from superbrain.adapters.harness._receipt_stage_registry import _PENDING_WIN32_HANDLES
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir, is_valid_non_symlink_dir
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_PendingEntry = tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]


def _reclaim_owner_marker_name(entry_name: str) -> str:
    return f".stage-reclaim-{_entry_name_hash(entry_name)}.owner"


def _empty_scope_marker_name(entry_name: str) -> str:
    return f".stage-empty-{_entry_name_hash(entry_name)}.scope"


def _handle_probe_state(
    h: int, path: Path, expected_cid: PhysicalObjectId | None
) -> Literal["match", "mismatch", "error"]:
    if not sw_mod.win_handle_is_valid(h):
        return "mismatch"
    if expected_cid is None:
        return "match"
    try:
        return "match" if sw_mod.win_physical_id_or_raise(h, path) == expected_cid else "mismatch"
    except (BrainError, OSError):
        return "error"


def _handle_matches_expected(h: int, path: Path, expected_cid: PhysicalObjectId | None) -> bool:
    return _handle_probe_state(h, path, expected_cid) == "match"


def _queue_pending_win32_handle(
    h: int, path: Path, expected_cid: PhysicalObjectId | None, *, pub_marked: bool = False
) -> None:
    """Retain an open/unverified native Win32 handle for deferred cleanup if still kernel-valid."""
    if h <= 0 or not sw_mod.win_handle_is_valid(h):
        return
    for idx, (cur_h, cur_path, cur_cid, cur_marked) in enumerate(_PENDING_WIN32_HANDLES):
        if cur_h == h:
            new_cid = expected_cid if cur_cid is None else cur_cid
            _PENDING_WIN32_HANDLES[idx] = (cur_h, cur_path, new_cid, cur_marked or pub_marked)
            return
    _PENDING_WIN32_HANDLES.append((h, path, expected_cid, pub_marked))


def _drain_pending_win32_handles() -> None:
    """Probe queued Win32 handles, clearing delete marks and closing once matched."""
    if not _PENDING_WIN32_HANDLES:
        return
    snapshot = list(_PENDING_WIN32_HANDLES)
    _PENDING_WIN32_HANDLES.clear()
    remaining: list[tuple[int, Path, PhysicalObjectId | None, bool]] = []
    idx = 0
    try:
        while idx < len(snapshot):
            h, path, cid, pub_marked = snapshot[idx]
            probe = _handle_probe_state(h, path, cid)
            if probe == "mismatch":
                idx += 1
                continue
            if probe == "error":
                if sw_mod.win_handle_is_valid(h):
                    remaining.append((h, path, cid, pub_marked))
                idx += 1
                continue
            if pub_marked:
                try:
                    cleared = bool(sw_mod.win_clear_delete_on_close(h))
                except (BrainError, OSError):
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    idx += 1
                    continue
                if not cleared:
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    idx += 1
                    continue
                snapshot[idx] = (h, path, cid, False)
            try:
                sw_mod.win_close_handle(h)
                idx += 1
            except (BrainError, OSError):
                if sw_mod.win_handle_is_valid(h) and _handle_probe_state(h, path, cid) != "mismatch":
                    remaining.append((h, path, cid, False))
                idx += 1
            except BaseException:
                if not sw_mod.win_handle_is_valid(h) or _handle_probe_state(h, path, cid) == "mismatch":
                    idx += 1
                raise
    finally:
        if idx < len(snapshot):
            remaining.extend(snapshot[idx:])
        for item in remaining:
            if not any(cur[0] == item[0] for cur in _PENDING_WIN32_HANDLES):
                _PENDING_WIN32_HANDLES.append(item)


def _close_committed_children(handles: list[tuple[int, Path, PhysicalObjectId | None, bool]]) -> bool:
    all_closed = True
    while handles:
        h, path, expected_cid, _ = handles.pop()
        if not h:
            continue
        try:
            sw_mod.win_close_handle(h)
        except (BrainError, OSError):
            if _handle_probe_state(h, path, expected_cid) != "mismatch":
                handles.append((h, path, expected_cid, True))
            all_closed = False
            break
        except BaseException:
            if _handle_probe_state(h, path, expected_cid) != "mismatch":
                handles.append((h, path, expected_cid, True))
            raise
    return all_closed


def _close_handle_if_matched(h: int, path: Path, expected_cid: PhysicalObjectId | None) -> None:
    if expected_cid is None:
        if not sw_mod.win_handle_is_valid(h):
            return
        try:
            expected_cid = sw_mod.win_physical_id_or_raise(h, path)
        except (BrainError, OSError):
            pass
        except BaseException:
            if sw_mod.win_handle_is_valid(h):
                _queue_pending_win32_handle(h, path, None, pub_marked=False)
            raise
    probe = _handle_probe_state(h, path, expected_cid)
    if probe == "mismatch":
        return
    if probe == "error":
        _queue_pending_win32_handle(h, path, expected_cid, pub_marked=False)
        return
    try:
        sw_mod.win_close_handle(h)
    except (BrainError, OSError):
        if sw_mod.win_handle_is_valid(h) and _handle_probe_state(h, path, expected_cid) != "mismatch":
            _queue_pending_win32_handle(h, path, expected_cid, pub_marked=False)
    except BaseException:
        if sw_mod.win_handle_is_valid(h) and _handle_probe_state(h, path, expected_cid) != "mismatch":
            _queue_pending_win32_handle(h, path, expected_cid, pub_marked=False)
        raise


def _close_remaining_handles(handles: list[tuple[int, Path, PhysicalObjectId | None, bool]]) -> None:
    while handles:
        h, path, expected_cid, close_attempted = handles.pop()
        if not h:
            continue
        try:
            if close_attempted:
                _close_handle_if_matched(h, path, expected_cid)
            else:
                try:
                    sw_mod.win_close_handle(h)
                except (BrainError, OSError):
                    _close_handle_if_matched(h, path, expected_cid)
                except BaseException:
                    _close_handle_if_matched(h, path, expected_cid)
                    raise
        finally:
            if handles:
                _close_remaining_handles(handles)


def _inspect_regular_safe(root_pin: PinnedScratchDir, name: str) -> tuple[str, PhysicalObjectId | None]:
    try:
        return root_pin.inspect_regular_child_identity(name, root_pin.resolved_path / name)
    except (BrainError, OSError):
        return "error", None


def _inspect_owner_marker_child(
    root_pin: PinnedScratchDir, marker_name: str, entry_name: str, expected_phys: PhysicalObjectId,
    *, pid_is_alive_fn: Callable[[int], bool] | None = None, ignore_own_pid: bool = True,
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
    if pid_is_alive_fn is not None and (not ignore_own_pid or pid_val != os.getpid()):
        try:
            if pid_is_alive_fn(pid_val):
                return "alive", None
        except (OverflowError, ValueError):
            return "foreign", None
    return "valid", m_cid


def _owner_markers_defer_foreign(
    root_pin: PinnedScratchDir, pub_name: str, entry_name: str, entry_phys: PhysicalObjectId,
    pid_is_alive_fn: Callable[[int], bool], *, ignore_own_pid: bool = False,
) -> bool:
    p_st, _ = _inspect_owner_marker_child(
        root_pin, pub_name, entry_name, entry_phys,
        pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=ignore_own_pid,
    )
    if p_st in {"alive", "error"}:
        return True
    r_st, _ = _inspect_owner_marker_child(
        root_pin, _reclaim_owner_marker_name(entry_name), entry_name, entry_phys,
        pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=ignore_own_pid,
    )
    return r_st in {"alive", "error"}


def _inspect_pub_for_rollback(
    root_pin: PinnedScratchDir, pub_name: str, entry_name: str,
    entry_phys: PhysicalObjectId, pid_is_alive_fn: Callable[[int], bool],
) -> tuple[PhysicalObjectId | None, bool, bool]:
    p_status, disk_pub_cid = _inspect_owner_marker_child(
        root_pin, pub_name, entry_name, entry_phys,
        pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=True,
    )
    if p_status == "valid" and disk_pub_cid is not None:
        return disk_pub_cid, False, False
    if p_status in {"error", "alive"}:
        return None, True, False
    if p_status == "foreign":
        return None, False, True
    return None, False, False


def _cleanup_matching_marker(
    root_pin: PinnedScratchDir, marker_name: str, entry_name: str, expected_phys: PhysicalObjectId,
) -> Literal["deleted", "missing", "error", "foreign"]:
    m_status, m_cid = _inspect_owner_marker_child(root_pin, marker_name, entry_name, expected_phys)
    if m_status != "valid" or m_cid is None:
        return "missing" if m_status == "missing" else ("error" if m_status == "error" else "foreign")
    try:
        ok = root_pin.delete_regular_child(marker_name, expected_physical_id=m_cid)
        return "deleted" if ok else "error"
    except (BrainError, OSError):
        return "error"


def _clear_empty_scope_marker_locked(
    stage_root: Path, entry_name: str, entry_phys: PhysicalObjectId,
    root_phys: PhysicalObjectId, open_pinned_fn: _OpenPinnedFn,
) -> bool:
    if not is_valid_non_symlink_dir(stage_root):
        return False
    try:
        with open_pinned_fn(stage_root) as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(stage_root):
                return False
            res = _cleanup_matching_marker(root_pin, _empty_scope_marker_name(entry_name), entry_name, entry_phys)
            return res in {"deleted", "missing"}
    except (BrainError, OSError):
        return False


def sweep_orphan_win32_reclaim_markers_locked(
    entries: list[Path], root_pin: PinnedScratchDir, live_dirs: set[Path],
    pending_cleanup: dict[str, _PendingEntry], pid_is_alive_fn: Callable[[int], bool],
) -> None:
    """Remove verified dead/own orphan ``.stage-reclaim-*.owner`` and ``.stage-empty-*.scope`` markers."""
    active_hashes = (
        {_entry_name_hash(e.name) for e in entries}
        | {_entry_name_hash(p.name) for p in live_dirs}
        | {_entry_name_hash(v[0].name) for v in pending_cleanup.values() if v[1] == root_pin.physical_id}
    )
    root_token = root_pin.physical_id.token()
    for entry in entries:
        name = entry.name
        if name.startswith(".stage-reclaim-") and name.endswith(".owner"):
            marker_hash = name.removeprefix(".stage-reclaim-").removesuffix(".owner")
        elif name.startswith(".stage-empty-") and name.endswith(".scope"):
            marker_hash = name.removeprefix(".stage-empty-").removesuffix(".scope")
        else:
            continue
        if len(marker_hash) != 32 or marker_hash in active_hashes or not all(
            ch in "0123456789abcdef" for ch in marker_hash
        ):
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


def _adhoc_empty_scope_locked(
    canon_dir: Path, *, use_win32: bool, open_pinned_fn: _OpenPinnedFn, clear: bool = False,
) -> Literal["valid", "missing", "block", "cleared"]:
    if not use_win32:
        return "cleared" if clear else "missing"
    cand_phys, root_phys = _safe_stat_dir_phys(canon_dir), _safe_stat_dir_phys(canon_dir.parent)
    if cand_phys is None or root_phys is None or cand_phys.is_link or root_phys.is_link:
        return "cleared" if clear else "missing"
    if not is_valid_non_symlink_dir(canon_dir.parent):
        return "block"
    if clear:
        ok = _clear_empty_scope_marker_locked(
            canon_dir.parent, canon_dir.name, cand_phys, root_phys, open_pinned_fn
        )
        return "cleared" if ok else "block"
    try:
        with open_pinned_fn(canon_dir.parent) as root_pin:
            if root_pin.physical_id != root_phys or not root_pin.verify_path_matches(canon_dir.parent):
                return "block"
            st, _ = _inspect_owner_marker_child(
                root_pin, _empty_scope_marker_name(canon_dir.name), canon_dir.name, cand_phys
            )
            return "valid" if st == "valid" else ("missing" if st == "missing" else "block")
    except (BrainError, OSError):
        return "block"


def _stage_adhoc_win32_file_locked(
    canon_dir: Path, filename: str, payload: bytes,
    *, use_win32: bool, open_pinned_fn: _OpenPinnedFn, allowed_names: frozenset[str],
) -> bool:
    scope_state = (
        _adhoc_empty_scope_locked(canon_dir, use_win32=use_win32, open_pinned_fn=open_pinned_fn)
        if filename in allowed_names
        else "missing"
    )
    if scope_state == "block":
        return False
    created_cand: list[PhysicalObjectId | None] = []
    ok, staged_phys = _stage_pinned_regular_file_impl(
        canon_dir / filename, payload, require_exclusive_new=(scope_state == "valid"),
        on_created=lambda _p: created_cand.append(_safe_stat_dir_phys(canon_dir)),
        on_reclaimed=created_cand.clear,
    )
    if not ok:
        return False
    if filename in allowed_names and _adhoc_empty_scope_locked(
        canon_dir, use_win32=use_win32, open_pinned_fn=open_pinned_fn, clear=True
    ) != "cleared":
        if created_cand and staged_phys is not None and created_cand[0] is not None:
            _unlink_pinned_child_if_matches_impl(
                canon_dir, created_cand[0], filename, staged_phys, open_pinned_fn=open_pinned_fn
            )
        return False
    return True
