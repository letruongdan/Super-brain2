"""Low-level pinned stage file/directory OS operations for O9 host profiles."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Literal

from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import (
    USE_WIN32_HANDLES,
    win_close_handle,
    win_create_exclusive_subdir_handle,
    win_delete_verified_regular_children,
    win_physical_id_or_raise,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_WIN32_BUSY_RETRY_DELAYS: tuple[float, ...] = (0.02, 0.05, 0.1, 0.2, 0.4)
StageDeleteOutcome = Literal["deleted", "aborted_untouched", "partial_failed"]


def _acquire_run_lock_with_retry(root_pin: PinnedScratchDir) -> bool:
    if root_pin.acquire_run_lock():
        return True
    for delay_s in _WIN32_BUSY_RETRY_DELAYS:
        time.sleep(delay_s)
        if root_pin.acquire_run_lock():
            return True
    return False


def _ensure_non_symlink_stage_dir(stage_dir: Path) -> bool:
    parent = stage_dir.parent
    if not is_valid_non_symlink_dir(parent) or is_reparse_or_symlink(stage_dir):
        return False
    try:
        stage_dir.mkdir(parents=False, exist_ok=True)
    except OSError:
        return False
    return is_valid_non_symlink_dir(stage_dir)


def _read_existing_staged_child(parent_pin: PinnedScratchDir, target_path: Path) -> bytes | None:
    """Inspect and read an existing regular child inside ``parent_pin``; raise OSError if unsafe."""
    state, cid = parent_pin.inspect_regular_child_identity(target_path.name, target_path)
    if state == "missing":
        return None
    if state != "valid" or cid is None:
        raise OSError("unsafe staged target")
    r_phys, cur_bytes = parent_pin.read_regular_child_verified(target_path.name, target_path)
    if r_phys != cid:
        raise OSError("staged target physical identity drifted")
    return cur_bytes


def _stage_pinned_regular_file_impl(
    target_path: Path,
    payload: bytes,
) -> tuple[bool, PhysicalObjectId | None]:
    """Create ``target_path`` exclusively in-place (zero temp/rename) and verify physical ID + digest."""
    if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False, None
    try:
        with open_pinned_scratch_dir(target_path.parent) as parent_pin:
            if not parent_pin.verify_path_matches(target_path.parent) or is_reparse_or_symlink(target_path):
                return False, None
            cur_bytes = _read_existing_staged_child(parent_pin, target_path)
            if cur_bytes is not None:
                return cur_bytes == payload, None
            _, created_phys = parent_pin.create_exclusive_regular_child(target_path.name, payload)
            r_phys, verified_bytes = parent_pin.read_regular_child_verified(target_path.name, target_path)
            if r_phys != created_phys or digest_bytes(verified_bytes) != digest_bytes(payload):
                if r_phys == created_phys:
                    parent_pin.delete_regular_child(target_path.name, expected_physical_id=created_phys)
                return False, None
            return True, created_phys
    except (BrainError, OSError):
        return False, None


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Create ``target_path`` exclusively in-place and return True iff verified."""
    ok, _ = _stage_pinned_regular_file_impl(target_path, payload)
    return ok


def _create_exclusive_stage_subdir(
    root_pin: PinnedScratchDir,
    cand: Path,
) -> tuple[int, PhysicalObjectId]:
    """Atomically create an exclusive private Win32 subdir under ``root_pin``, keeping its handle open."""
    if not USE_WIN32_HANDLES or root_pin._win_handle is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "missing win32 root handle")
    return win_create_exclusive_subdir_handle(root_pin._win_handle, cand, cand.name)


def _verify_exclusive_stage_subdir_handle(
    handle: int,
    target_path: Path,
    expected_phys: PhysicalObjectId,
) -> bool:
    """Verify an already-open Win32 stage subdir handle still resolves to ``expected_phys``."""
    if not USE_WIN32_HANDLES:
        return False
    try:
        cur = win_physical_id_or_raise(handle, target_path)
    except (BrainError, OSError):
        return False
    return (not cur.is_link) and cur.is_dir and cur == expected_phys


def _close_exclusive_stage_subdir_handle(handle: int) -> None:
    """Close the Win32 handle returned by ``_create_exclusive_stage_subdir``."""
    if USE_WIN32_HANDLES:
        win_close_handle(handle)


def _delete_empty_pinned_stage_dir(target_dir: Path, expected_phys: PhysicalObjectId) -> bool:
    """Delete ``target_dir`` strictly when identity matches ``expected_phys`` and it contains zero entries."""
    if expected_phys.is_link or not expected_phys.is_dir:
        return False
    if is_reparse_or_symlink(target_dir) or not is_valid_non_symlink_dir(target_dir):
        return False
    try:
        with open_pinned_scratch_dir(target_dir, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(target_dir):
                return False
            with os.scandir(dir_pin.resolved_path) as it:
                if any(True for _ in it):
                    return False
            return dir_pin.delete_empty_pinned_dir(target_dir, expected_physical_id=expected_phys)
    except (BrainError, OSError):
        return False


def _delete_pinned_stage_dir_outcome_impl(
    target_dir: Path,
    expected_phys: PhysicalObjectId,
    *,
    allowed_names: frozenset[str],
) -> StageDeleteOutcome:
    """Delete ``target_dir`` atomically and report ``deleted``, ``aborted_untouched``, or ``partial_failed``."""
    if expected_phys.is_link or not expected_phys.is_dir:
        return "aborted_untouched"
    if is_reparse_or_symlink(target_dir) or not is_valid_non_symlink_dir(target_dir):
        return "aborted_untouched"
    children_deleted = False
    try:
        with open_pinned_scratch_dir(target_dir, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(target_dir):
                return "aborted_untouched"
            with os.scandir(dir_pin.resolved_path) as it:
                child_names = [entry.name for entry in it]
            child_identities: list[tuple[str, PhysicalObjectId]] = []
            for child_name in child_names:
                if child_name not in allowed_names:
                    return "aborted_untouched"
                c_state, c_phys = dir_pin.inspect_regular_child_identity(
                    child_name, dir_pin.resolved_path / child_name
                )
                if c_state != "valid" or c_phys is None:
                    return "aborted_untouched"
                child_identities.append((child_name, c_phys))
            if child_identities:
                if USE_WIN32_HANDLES:
                    if dir_pin._win_handle is None:
                        return "aborted_untouched"
                    win_outcome = win_delete_verified_regular_children(
                        dir_pin._win_handle,
                        dir_pin.resolved_path,
                        tuple(child_identities),
                        allowed_names,
                    )
                    if win_outcome != "deleted":
                        return win_outcome
                    children_deleted = True
                else:
                    with os.scandir(dir_pin.resolved_path) as it2:
                        rescan_names = {entry.name for entry in it2}
                    if rescan_names != {name for name, _ in child_identities}:
                        return "aborted_untouched"
                    for child_name, c_phys in child_identities:
                        if (
                            dir_pin.inspect_regular_child_identity(child_name, dir_pin.resolved_path / child_name)
                            != ("valid", c_phys)
                        ):
                            return "aborted_untouched"
                    for child_name, c_phys in child_identities:
                        if not dir_pin.delete_regular_child(child_name, expected_physical_id=c_phys):
                            return "partial_failed" if children_deleted else "aborted_untouched"
                        children_deleted = True
            if dir_pin.delete_empty_pinned_dir(target_dir, expected_physical_id=expected_phys):
                return "deleted"
            return "partial_failed" if child_identities else "aborted_untouched"
    except (BrainError, OSError):
        return "partial_failed" if children_deleted else "aborted_untouched"


def _delete_pinned_stage_dir_impl(
    target_dir: Path,
    expected_phys: PhysicalObjectId,
    *,
    allowed_names: frozenset[str],
) -> bool:
    """Delete ``target_dir`` and identity-verified allowlisted regular child files atomically."""
    return (
        _delete_pinned_stage_dir_outcome_impl(
            target_dir, expected_phys, allowed_names=allowed_names
        )
        == "deleted"
    )
