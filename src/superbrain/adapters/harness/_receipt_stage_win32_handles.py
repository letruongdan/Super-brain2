"""Handle-ownership retention, drain-all cleanup, and owner/scope marker helpers for Win32 O9 staging."""

from __future__ import annotations

import errno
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
)
from superbrain.adapters.harness._receipt_stage_registry import (
    _PENDING_WIN32_CRT_FDS,
    _PENDING_WIN32_DELETE_ON_DRAIN,
    _PENDING_WIN32_HANDLES,
    _PENDING_WIN32_PRECLOSE_SET,
    _classify_unsafe_child,
)
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir, is_reparse_or_symlink, is_valid_non_symlink_dir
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
        return "error"
    try:
        return "match" if sw_mod.win_physical_id_or_raise(h, path) == expected_cid else "mismatch"
    except (BrainError, OSError):
        return "error"


def _handle_matches_expected(h: int, path: Path, expected_cid: PhysicalObjectId | None) -> bool:
    return _handle_probe_state(h, path, expected_cid) == "match"


def _queue_pending_win32_handle(
    h: int, path: Path, expected_cid: PhysicalObjectId | None, *, pub_marked: bool = False,
    crt_fd: int | None = None, preclose: bool = False, delete_on_drain: bool = False,
) -> None:
    """Retain an open/unverified native Win32 handle for deferred cleanup (validated on drain)."""
    if h <= 0:
        return
    if expected_cid is not None:
        _PENDING_WIN32_PRECLOSE_SET.discard(h)
    elif preclose:
        _PENDING_WIN32_PRECLOSE_SET.add(h)
    if delete_on_drain:
        _PENDING_WIN32_DELETE_ON_DRAIN.add(h)
    if crt_fd is not None:
        _PENDING_WIN32_CRT_FDS[h] = crt_fd
    for idx, (cur_h, cur_path, cur_cid, cur_marked) in enumerate(_PENDING_WIN32_HANDLES):
        if cur_h == h:
            new_cid = expected_cid if cur_cid is None else cur_cid
            _PENDING_WIN32_HANDLES[idx] = (cur_h, cur_path, new_cid, cur_marked or pub_marked)
            return
    _PENDING_WIN32_HANDLES.append((h, path, expected_cid, pub_marked))


def _on_orphan_win32_handle(
    h: int, path: Path, expected_cid: PhysicalObjectId | None, crt_fd: int | None,
    preclose: bool = False, delete_on_drain: bool = False,
) -> None:
    _queue_pending_win32_handle(
        h, path, expected_cid, pub_marked=False, crt_fd=crt_fd, preclose=preclose, delete_on_drain=delete_on_drain
    )


for _oh, _op, _ocid, _ofd, _opc, _odd in sw_mod.register_win32_orphan_handle_sink(_on_orphan_win32_handle):
    _queue_pending_win32_handle(
        _oh, _op, _ocid, pub_marked=False, crt_fd=_ofd, preclose=_opc, delete_on_drain=_odd
    )


def _retain_handle_unless_mismatch(
    h: int, path: Path, expected_cid: PhysicalObjectId | None, *, pub_marked: bool = False,
) -> None:
    if h <= 0:
        return
    try:
        if _handle_probe_state(h, path, expected_cid) == "mismatch":
            return
    except BaseException:
        _queue_pending_win32_handle(h, path, expected_cid, pub_marked=pub_marked)
        raise
    _queue_pending_win32_handle(h, path, expected_cid, pub_marked=pub_marked)


def _drain_win32_handle_queue() -> None:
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
            if cid is None and h in _PENDING_WIN32_PRECLOSE_SET:
                if not sw_mod.win_handle_is_valid(h):
                    _PENDING_WIN32_PRECLOSE_SET.discard(h)
                    _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
                    _PENDING_WIN32_CRT_FDS.pop(h, None)
                    idx += 1
                    continue
                try:
                    h_cid = sw_mod.win_physical_id_or_raise(h, path)
                except (BrainError, OSError):
                    remaining.append((h, path, None, pub_marked))
                    idx += 1
                    continue
                _PENDING_WIN32_PRECLOSE_SET.discard(h)
                cid, probe = h_cid, "match"
                snapshot[idx] = (h, path, cid, pub_marked)
            else:
                probe = _handle_probe_state(h, path, cid)
            if probe == "mismatch":
                _PENDING_WIN32_PRECLOSE_SET.discard(h)
                _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
                _PENDING_WIN32_CRT_FDS.pop(h, None)
                idx += 1
                continue
            if probe == "error":
                crt_fd_err = _PENDING_WIN32_CRT_FDS.get(h)
                if sw_mod.win_handle_is_valid(h) and (cid is not None or crt_fd_err is not None):
                    remaining.append((h, path, cid, pub_marked))
                else:
                    _PENDING_WIN32_PRECLOSE_SET.discard(h)
                    _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
                    _PENDING_WIN32_CRT_FDS.pop(h, None)
                idx += 1
                continue
            if cid is not None and (cid.is_dir or cid.is_link):
                _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
            elif h in _PENDING_WIN32_DELETE_ON_DRAIN:
                try:
                    del_ok = bool(sw_mod.win_mark_delete_on_close(h))
                except (BrainError, OSError):
                    del_ok = False
                if not del_ok:
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, pub_marked))
                    else:
                        _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
                        _PENDING_WIN32_CRT_FDS.pop(h, None)
                    idx += 1
                    continue
                _PENDING_WIN32_DELETE_ON_DRAIN.discard(h)
            if pub_marked:
                try:
                    cleared = bool(sw_mod.win_clear_delete_on_close(h))
                except (BrainError, OSError):
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    else:
                        _PENDING_WIN32_CRT_FDS.pop(h, None)
                    idx += 1
                    continue
                if not cleared:
                    if sw_mod.win_handle_is_valid(h):
                        remaining.append((h, path, cid, True))
                    else:
                        _PENDING_WIN32_CRT_FDS.pop(h, None)
                    idx += 1
                    continue
                snapshot[idx] = (h, path, cid, False)
            crt_fd = _PENDING_WIN32_CRT_FDS.get(h)
            if crt_fd is not None:
                try:
                    matches_crt = sw_mod.win_get_osfhandle(crt_fd) == h
                except (ValueError, OSError) as exc:
                    if isinstance(exc, OSError) and getattr(exc, "errno", None) != errno.EBADF:
                        raise
                    _PENDING_WIN32_CRT_FDS.pop(h, None)
                    idx += 1
                    continue
                _PENDING_WIN32_CRT_FDS.pop(h, None)
                idx += 1
                if matches_crt:
                    try:
                        os.close(crt_fd)
                    except (BrainError, OSError):
                        continue
            else:
                idx += 1
                try:
                    sw_mod.win_close_handle(h)
                except (BrainError, OSError):
                    continue
    finally:
        if idx < len(snapshot):
            remaining.extend(snapshot[idx:])
        for item in remaining:
            if not any(cur[0] == item[0] for cur in _PENDING_WIN32_HANDLES):
                _PENDING_WIN32_HANDLES.append(item)


def _drain_pending_win32_handles() -> None:
    """Drain queued Win32 handles and retry any deferred ad-hoc/moved-dir unlinks."""
    from superbrain.adapters.harness._receipt_stage_win32_child import _drain_pending_win32_adhoc_unlinks

    _drain_win32_handle_queue()
    _drain_pending_win32_adhoc_unlinks(drain_handles_fn=_drain_win32_handle_queue)


def _close_committed_children(handles: list[tuple[int, Path, PhysicalObjectId | None, bool]]) -> bool:
    all_closed = True
    while handles:
        h, _, _, _ = handles.pop()
        if not h:
            continue
        try:
            sw_mod.win_close_handle(h)
        except (BrainError, OSError):
            all_closed = False
            break
    return all_closed


def _try_close_verified_handle(
    h: int, path: Path, expected_cid: PhysicalObjectId | None, *, retry_on_base: bool = False,
) -> None:
    del path, expected_cid, retry_on_base
    try:
        sw_mod.win_close_handle(h)
    except (BrainError, OSError):
        return


def _close_handle_if_matched(h: int, path: Path, expected_cid: PhysicalObjectId | None) -> None:
    if expected_cid is None:
        return
    try:
        probe = _handle_probe_state(h, path, expected_cid)
    except BaseException:
        _queue_pending_win32_handle(h, path, expected_cid, pub_marked=False)
        raise
    if probe == "mismatch":
        return
    if probe == "error":
        _queue_pending_win32_handle(h, path, expected_cid, pub_marked=False)
        return
    _try_close_verified_handle(h, path, expected_cid)


def _close_remaining_handles(handles: list[tuple[int, Path, PhysicalObjectId | None, bool]]) -> None:
    while handles:
        h, path, expected_cid, close_attempted = handles.pop()
        if not h or close_attempted:
            continue
        try:
            if expected_cid is None:
                try:
                    expected_cid = sw_mod.win_physical_id_or_raise(h, path)
                except (BrainError, OSError):
                    if sw_mod.win_handle_is_valid(h):
                        _queue_pending_win32_handle(h, path, None, pub_marked=False, preclose=True)
                    continue
                except BaseException:
                    if sw_mod.win_handle_is_valid(h):
                        _queue_pending_win32_handle(h, path, None, pub_marked=False, preclose=True)
                    raise
            _try_close_verified_handle(h, path, expected_cid)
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
        cls_u = _classify_unsafe_child(m_path, reparse_fn=is_reparse_or_symlink)
        return ("error" if cls_u == "transient" else "foreign"), None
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
    for m_name in (pub_name, _reclaim_owner_marker_name(entry_name)):
        st, _ = _inspect_owner_marker_child(
            root_pin, m_name, entry_name, entry_phys,
            pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=ignore_own_pid,
        )
        if st in {"alive", "error"}:
            return True
    return False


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
    return None, p_status in {"error", "alive"}, p_status == "foreign"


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


def _finalize_pub_handle(
    closing_pub: int, pub_target: Path, pub_cid_ref: PhysicalObjectId | None,
    *, pub_close_entered: bool, pub_mark_attempted: bool, dir_committed: bool,
    clear_pub_mark_fn: Callable[[int], bool],
) -> None:
    if not closing_pub or pub_close_entered:
        return
    if pub_mark_attempted and not dir_committed:
        try:
            ok_clr = clear_pub_mark_fn(closing_pub)
        except (BrainError, OSError):
            _retain_handle_unless_mismatch(closing_pub, pub_target, pub_cid_ref, pub_marked=True)
            return
        except BaseException:
            _queue_pending_win32_handle(closing_pub, pub_target, pub_cid_ref, pub_marked=True)
            raise
        if not ok_clr:
            _retain_handle_unless_mismatch(closing_pub, pub_target, pub_cid_ref, pub_marked=True)
            return
    _close_remaining_handles([(closing_pub, pub_target, pub_cid_ref, False)])


def _verify_pinned_dir_and_child(
    canon_dir: Path, filename: str, expected_dir_phys: PhysicalObjectId,
    staged_phys: PhysicalObjectId, *, open_pinned_fn: _OpenPinnedFn,
) -> bool:
    """Verify ``canon_dir`` and staged ``filename`` both still match expected physical identities."""
    with open_pinned_fn(canon_dir) as dpin:
        if dpin.physical_id != expected_dir_phys or not dpin.verify_path_matches(canon_dir):
            return False
        cs, cid = dpin.inspect_regular_child_identity(filename, dpin.resolved_path / filename)
        return cs == "valid" and cid == staged_phys


def _stage_adhoc_win32_file_locked(
    canon_dir: Path, filename: str, payload: bytes,
    *, use_win32: bool, open_pinned_fn: _OpenPinnedFn, allowed_names: frozenset[str],
) -> bool:
    from superbrain.adapters.harness._receipt_stage_win32_child import _rollback_or_queue_adhoc

    check_scope = use_win32 and filename in allowed_names
    pre_cand_phys = _safe_stat_dir_phys(canon_dir) if check_scope else None
    pre_root_phys = _safe_stat_dir_phys(canon_dir.parent) if check_scope else None
    scope_state: Literal["valid", "missing"] = "missing"
    if check_scope:
        if pre_root_phys is None or pre_root_phys.is_link or not is_valid_non_symlink_dir(canon_dir.parent):
            return False
        if pre_cand_phys is None:
            if canon_dir.exists() or is_reparse_or_symlink(canon_dir):
                return False
        else:
            if pre_cand_phys.is_link:
                return False
            try:
                with open_pinned_fn(canon_dir.parent) as rp:
                    if rp.physical_id != pre_root_phys or not rp.verify_path_matches(canon_dir.parent):
                        return False
                    st, _ = _inspect_owner_marker_child(
                        rp, _empty_scope_marker_name(canon_dir.name), canon_dir.name, pre_cand_phys
                    )
                    if st not in {"valid", "missing"}:
                        return False
                    scope_state = "valid" if st == "valid" else "missing"
            except (BrainError, OSError):
                return False
    written_dir_phys: list[PhysicalObjectId | None] = [pre_cand_phys]
    created_phys_box: list[PhysicalObjectId | None] = [None]
    reclaim_failed = [False]
    track_dir_h = 0

    def _on_created(c_phys: PhysicalObjectId) -> None:
        nonlocal track_dir_h
        created_phys_box[0] = c_phys
        if check_scope and track_dir_h == 0 and (h := sw_mod.win_open_shared_dir_handle(canon_dir)) > 0:
            exp_dir = pre_cand_phys or written_dir_phys[0]
            try:
                hp = sw_mod.win_physical_id_or_raise(h, canon_dir)
                if hp.is_link or not hp.is_dir or (exp_dir is not None and hp != exp_dir):
                    sw_mod.win_close_handle(h)
                else:
                    track_dir_h = h
            except (BrainError, OSError):
                _close_handle_if_matched(h, canon_dir, exp_dir)
            except BaseException:
                _close_handle_if_matched(h, canon_dir, exp_dir)
                raise

    def _on_reclaimed() -> None:
        nonlocal track_dir_h
        created_phys_box[0] = None
        if track_dir_h > 0:
            h, track_dir_h = track_dir_h, 0
            _close_handle_if_matched(h, canon_dir, pre_cand_phys or written_dir_phys[0])

    accepted = False
    try:
        ok, staged_phys = _stage_pinned_regular_file_impl(
            canon_dir / filename, payload, expected_parent_phys=pre_cand_phys,
            require_exclusive_new=(scope_state == "valid" or (check_scope and pre_cand_phys is None)),
            on_created=_on_created, on_reclaimed=_on_reclaimed,
            on_parent_pinned=(lambda p: written_dir_phys.__setitem__(0, p)) if check_scope else None,
            on_reclaim_failed=lambda: reclaim_failed.__setitem__(0, True),
        )
        if not ok or staged_phys is None:
            return False
        if not check_scope:
            accepted = True
            return True
        expected_dir_phys = pre_cand_phys or written_dir_phys[0]
        cur_cand, cur_root = _safe_stat_dir_phys(canon_dir), _safe_stat_dir_phys(canon_dir.parent)
        if (
            expected_dir_phys is None or cur_cand != expected_dir_phys or cur_root != pre_root_phys
            or cur_cand.is_link or cur_root is None or cur_root.is_link
        ):
            return False
        if not _verify_pinned_dir_and_child(
            canon_dir, filename, expected_dir_phys, staged_phys, open_pinned_fn=open_pinned_fn
        ):
            return False
        if pre_cand_phys is None:
            with open_pinned_fn(canon_dir.parent) as rp:
                if rp.physical_id != cur_root or not rp.verify_path_matches(canon_dir.parent):
                    return False
                if _inspect_owner_marker_child(
                    rp, _empty_scope_marker_name(canon_dir.name), canon_dir.name, expected_dir_phys
                )[0] != "missing":
                    return False
        elif scope_state == "valid" or created_phys_box[0] is not None:
            assert pre_root_phys is not None
            if not _clear_empty_scope_marker_locked(
                canon_dir.parent, canon_dir.name, expected_dir_phys, pre_root_phys, open_pinned_fn
            ):
                return False
        if not _verify_pinned_dir_and_child(
            canon_dir, filename, expected_dir_phys, staged_phys, open_pinned_fn=open_pinned_fn
        ):
            return False
        accepted = True
        return True
    except (BrainError, OSError):
        return False
    finally:
        exp_dir = pre_cand_phys or written_dir_phys[0]
        if accepted or created_phys_box[0] is None:
            if track_dir_h > 0:
                _close_handle_if_matched(track_dir_h, canon_dir, exp_dir)
        else:
            _rollback_or_queue_adhoc(
                track_dir_h, canon_dir, filename, exp_dir, created_phys_box[0],
                open_pinned_fn=open_pinned_fn, skip_in_place_delete=reclaim_failed[0],
            )
def _foreign_unless_live_owner(
    root_pin: PinnedScratchDir, pub_name: str, entry_name: str, entry_phys: PhysicalObjectId,
    pid_is_alive_fn: Callable[[int], bool], *, ignore_own_pid: bool, on_foreign: Callable[[], bool],
) -> bool:
    return _owner_markers_defer_foreign(
        root_pin, pub_name, entry_name, entry_phys, pid_is_alive_fn, ignore_own_pid=ignore_own_pid
    ) or on_foreign()


def _inspect_matching_reclaim_marker(
    root_pin: PinnedScratchDir, entry_name: str, expected_phys: PhysicalObjectId,
    *, pid_is_alive_fn: Callable[[int], bool] | None = None, ignore_own_pid: bool = True,
) -> tuple[Literal["valid", "missing", "error", "foreign", "alive"], PhysicalObjectId | None]:
    return _inspect_owner_marker_child(
        root_pin, _reclaim_owner_marker_name(entry_name), entry_name, expected_phys,
        pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=ignore_own_pid,
    )


def _cleanup_empty_scope(root_pin: PinnedScratchDir, entry_name: str, expected_phys: PhysicalObjectId) -> str:
    return _cleanup_matching_marker(root_pin, _empty_scope_marker_name(entry_name), entry_name, expected_phys)
