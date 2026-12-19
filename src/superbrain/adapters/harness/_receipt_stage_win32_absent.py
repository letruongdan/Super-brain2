"""Absent-directory marker reconciliation helper for Win32 O9 staging release."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import superbrain.adapters.harness._receipt_stage_win32_handles as hw
from superbrain.adapters.harness._receipt_stage_registry import _demote_transient_unsafe
from superbrain.adapters.harness._receipt_stage_win32_child import _has_pending_adhoc_for_dir
from superbrain.adapters.harness._scratch_pin import PinnedScratchDir, is_reparse_or_symlink
from superbrain.ports.os import PhysicalObjectId

_PendingEntry = tuple[Path, PhysicalObjectId, PhysicalObjectId, PhysicalObjectId | None, bool]


def _cleanup_absent_win32_dir(
    root_pin: PinnedScratchDir, canon_dir: Path, canon_key: str, root_phys: PhysicalObjectId,
    expected_phys: PhysicalObjectId, expected_pub_cid: PhysicalObjectId | None, pub_revoked: bool,
    pub_name: str, pending_cleanup: dict[str, _PendingEntry],
    *, revoke_pub_fn: Callable[..., bool], pid_is_alive_fn: Callable[[int], bool],
    pop_fn: Callable[[], None], abort_fn: Callable[[PinnedScratchDir], bool],
    cleanup_markers_fn: Callable[[PinnedScratchDir, str, PhysicalObjectId], str],
) -> bool:
    """Reconcile publication and reclaim/scope markers after a Win32 stage dir disappears."""
    if _has_pending_adhoc_for_dir(expected_phys):
        return True
    r_st, _ = hw._inspect_matching_reclaim_marker(
        root_pin, canon_dir.name, expected_phys, pid_is_alive_fn=pid_is_alive_fn, ignore_own_pid=True
    )
    if r_st in {"error", "alive"}:
        return True
    if r_st == "foreign":
        return hw._foreign_unless_live_owner(
            root_pin, pub_name, canon_dir.name, expected_phys, pid_is_alive_fn,
            ignore_own_pid=True, on_foreign=lambda: abort_fn(root_pin),
        )

    def _revoke_and_mark(cid: PhysicalObjectId) -> bool:
        pending_cleanup[canon_key] = (canon_dir, root_phys, expected_phys, cid, False)
        return revoke_pub_fn(root_pin, canon_dir, expected_phys, pub_name, cid, allow_missing=False)

    if expected_pub_cid is None:
        p_status, disk_pub_cid = hw._inspect_owner_marker_child(
            root_pin, pub_name, canon_dir.name, expected_phys, pid_is_alive_fn=pid_is_alive_fn
        )
        if p_status in {"error", "alive"}:
            return True
        if p_status == "foreign":
            return hw._foreign_unless_live_owner(
                root_pin, pub_name, canon_dir.name, expected_phys, pid_is_alive_fn,
                ignore_own_pid=True, on_foreign=lambda: abort_fn(root_pin),
            )
        if p_status == "valid" and disk_pub_cid is not None and not _revoke_and_mark(disk_pub_cid):
            return True
    else:
        pub_state, pub_cid = _demote_transient_unsafe(
            *hw._inspect_regular_safe(root_pin, pub_name), root_pin.resolved_path / pub_name,
            reparse_fn=is_reparse_or_symlink,
        )
        if pub_state == "error":
            return True
        if pub_state != "missing":
            if pub_state != "valid" or pub_cid is None or pub_cid != expected_pub_cid:
                if not pub_revoked:
                    return abort_fn(root_pin)
            elif not _revoke_and_mark(expected_pub_cid):
                return True
    rc_state = cleanup_markers_fn(root_pin, canon_dir.name, expected_phys)
    if rc_state == "error":
        return True
    if rc_state == "foreign":
        return abort_fn(root_pin)
    pop_fn()
    return True
