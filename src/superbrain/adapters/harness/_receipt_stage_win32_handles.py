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
)
from superbrain.adapters.harness._receipt_stage_registry import _PENDING_WIN32_HANDLES
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir, is_valid_non_symlink_dir
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId


def _reclaim_owner_marker_name(entry_name: str) -> str:
    return f".stage-reclaim-{_entry_name_hash(entry_name)}.owner"


def _empty_scope_marker_name(entry_name: str) -> str:
    return f".stage-empty-{_entry_name_hash(entry_name)}.scope"


def _handle_probe_state(h: int, path: Path, expected_cid: PhysicalObjectId) -> Literal["match", "mismatch", "error"]:
    if not sw_mod.win_handle_is_valid(h):
        return "mismatch"
    try:
        return "match" if sw_mod.win_physical_id_or_raise(h, path) == expected_cid else "mismatch"
    except (BrainError, OSError):
        return "error"


def _handle_matches_expected(h: int, path: Path, expected_cid: PhysicalObjectId) -> bool:
    return _handle_probe_state(h, path, expected_cid) == "match"


def _queue_pending_win32_handle(
    h: int, path: Path, expected_cid: PhysicalObjectId, *, pub_marked: bool = False
) -> None:
    """Retain an open/unverified native Win32 handle for deferred cleanup if still kernel-valid."""
    if h <= 0 or not sw_mod.win_handle_is_valid(h):
        return
    for idx, (cur_h, cur_path, cur_cid, cur_marked) in enumerate(_PENDING_WIN32_HANDLES):
        if cur_h == h:
            if pub_marked and not cur_marked:
                _PENDING_WIN32_HANDLES[idx] = (cur_h, cur_path, cur_cid, True)
            return
    _PENDING_WIN32_HANDLES.append((h, path, expected_cid, pub_marked))


def _drain_pending_win32_handles() -> None:
    """Probe queued Win32 handles, clearing delete marks and closing once matched."""
    if not _PENDING_WIN32_HANDLES:
        return
    snapshot = list(_PENDING_WIN32_HANDLES)
    _PENDING_WIN32_HANDLES.clear()
    remaining: list[tuple[int, Path, PhysicalObjectId, bool]] = []
    idx = 0
    try:
        while idx < len(snapshot):
            h, path, cid, pub_marked = snapshot[idx]
            idx += 1
            probe = _handle_probe_state(h, path, cid)
            if probe == "mismatch":
                continue
            if probe == "error":
                if sw_mod.win_handle_is_valid(h):
                    remaining.append((h, path, cid, pub_marked))
                continue
            if pub_marked:
                try:
                    if not sw_mod.win_clear_delete_on_close(h):
                        if sw_mod.win_handle_is_valid(h):
                            remaining.append((h, path, cid, True))
                        continue
                except (BrainError, OSError):
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    continue
                except BaseException:
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    raise
            try:
                sw_mod.win_close_handle(h)
            except (BrainError, OSError):
                if sw_mod.win_handle_is_valid(h) and _handle_probe_state(h, path, cid) != "mismatch":
                    remaining.append((h, path, cid, False))
            except BaseException:
                if sw_mod.win_handle_is_valid(h) and _handle_probe_state(h, path, cid) != "mismatch":
                    remaining.append((h, path, cid, False))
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
            if expected_cid is not None and _handle_probe_state(h, path, expected_cid) != "mismatch":
                handles.append((h, path, expected_cid, True))
            all_closed = False
            break
        except BaseException:
            if expected_cid is not None and _handle_probe_state(h, path, expected_cid) != "mismatch":
                handles.append((h, path, expected_cid, True))
            raise
    return all_closed


def _close_handle_if_matched(h: int, path: Path, expected_cid: PhysicalObjectId | None) -> None:
    if expected_cid is None:
        return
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
