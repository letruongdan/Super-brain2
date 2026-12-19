"""Low-level pinned stage file/directory OS operations for O9 host profiles."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Literal, Protocol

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
    win_exclusive_create_hooks,
    win_physical_id_or_raise,
)
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_MAX_OWNER_PID = 0x7FFF_FFFF
_STAGE_NAME_SEPS: tuple[str, ...] = tuple(sep for sep in (os.sep, os.altsep) if sep)
_WIN32_BUSY_RETRY_DELAYS: tuple[float, ...] = (0.02, 0.05, 0.1, 0.2, 0.4)
StageDeleteOutcome = Literal["deleted", "aborted_untouched", "partial_failed"]
_ACTIVE_STAGE_TRACKED_CHILDREN: dict[PhysicalObjectId, Mapping[str, PhysicalObjectId]] = {}


@contextmanager
def _scoped_stage_tracked_children(
    expected_phys: PhysicalObjectId, tracked_child_ids: Mapping[str, PhysicalObjectId] | None
) -> Iterator[None]:
    """Bind expected tracked child identities to ``expected_phys`` across non-2PC delete calls."""
    if not tracked_child_ids:
        yield
        return
    prev = _ACTIVE_STAGE_TRACKED_CHILDREN.get(expected_phys)
    _ACTIVE_STAGE_TRACKED_CHILDREN[expected_phys] = dict(tracked_child_ids)
    try:
        yield
    finally:
        if prev is None:
            _ACTIVE_STAGE_TRACKED_CHILDREN.pop(expected_phys, None)
        else:
            _ACTIVE_STAGE_TRACKED_CHILDREN[expected_phys] = prev


def _norm_stage_path(path: Path) -> str:
    return os.path.abspath(str(path))


def _try_canonical_stage_path(path: Path) -> tuple[Path, bool]:
    abs_p = Path(os.path.abspath(str(path)))
    try:
        return abs_p.parent.resolve(strict=True) / abs_p.name, True
    except OSError:
        return abs_p, False


def _canonical_stage_path(path: Path) -> Path:
    return _try_canonical_stage_path(path)[0]


class _OpenPinnedFn(Protocol):
    def __call__(
        self, path: Path, *, allow_owner_delete: bool = False
    ) -> AbstractContextManager[PinnedScratchDir]: ...


def _safe_stat_dir_phys(path: Path) -> PhysicalObjectId | None:
    try:
        return stat_physical_identity(path)
    except BrainError:
        return None


def _is_valid_entry_basename(entry_name: str, *, seps: tuple[str, ...] = _STAGE_NAME_SEPS) -> bool:
    return (
        bool(entry_name) and entry_name not in {".", ".."}
        and "\x00" not in entry_name and not any(sep in entry_name for sep in seps)
    )


def _entry_name_hash(entry_name: str) -> str:
    return digest_bytes(os.fsencode(entry_name)).removeprefix("sha256:")[:32]


def _pub_owner_marker_name(entry_name: str) -> str:
    return f".stage-pub-{_entry_name_hash(entry_name)}.owner"


def _foreign_marker_name(entry_name: str) -> str:
    return f".foreign-{_entry_name_hash(entry_name)}.guard"


def _parse_valid_pub_owner_bytes(
    raw_bytes: bytes,
    *,
    expected_dir_token: str,
    expected_root_token: str,
    expected_entry_name: str,
) -> int | None:
    try:
        lines = raw_bytes.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None
    if len(lines) != 4:
        return None
    raw_pid, bound_dir_token, bound_root_token, expected_name_hash = (line.strip() for line in lines)
    if (
        not raw_pid.isascii()
        or not raw_pid.isdigit()
        or len(raw_pid) > 10
        or not (1 <= (pid_val := int(raw_pid)) <= _MAX_OWNER_PID)
        or bound_dir_token != expected_dir_token
        or bound_root_token != expected_root_token
        or expected_name_hash != _entry_name_hash(expected_entry_name)
    ):
        return None
    return pid_val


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
    if is_valid_non_symlink_dir(stage_dir):
        return True
    try:
        stage_dir.mkdir(parents=False, exist_ok=True)
    except OSError:
        return False
    return is_valid_non_symlink_dir(stage_dir)


def _persist_foreign_marker_impl(
    stage_root: Path,
    marker_name: str,
    *,
    root_pin: PinnedScratchDir | None = None,
    open_pinned_fn: Callable[[Path], AbstractContextManager[PinnedScratchDir]] = open_pinned_scratch_dir,
) -> bool:
    marker_path = stage_root / marker_name

    def _ensure_marker(pin: PinnedScratchDir) -> bool:
        if not pin.verify_path_matches(stage_root):
            return False
        state, _ = pin.inspect_regular_child_identity(marker_name, marker_path)
        if state == "valid":
            return True
        if state == "unsafe":
            return False
        try:
            pin.create_exclusive_regular_child(marker_name, b"protected\n")
            return True
        except (BrainError, OSError):
            state2, _ = pin.inspect_regular_child_identity(marker_name, marker_path)
            return state2 == "valid"

    try:
        if root_pin is not None:
            return _ensure_marker(root_pin)
        if not is_valid_non_symlink_dir(stage_root):
            return False
        with open_pinned_fn(stage_root) as opened_pin:
            return _ensure_marker(opened_pin)
    except (BrainError, OSError):
        return False


def _inspect_foreign_marker_state_impl(
    parent_dir: Path,
    marker_name: str,
    *,
    root_pin: PinnedScratchDir | None = None,
    open_pinned_fn: Callable[[Path], AbstractContextManager[PinnedScratchDir]] = open_pinned_scratch_dir,
) -> str | None:
    marker_path = parent_dir / marker_name
    try:
        if root_pin is not None:
            if not root_pin.verify_path_matches(parent_dir):
                return None
            state, _ = root_pin.inspect_regular_child_identity(marker_name, marker_path)
            return state
        if not is_valid_non_symlink_dir(parent_dir):
            return None
        with open_pinned_fn(parent_dir) as opened_pin:
            if not opened_pin.verify_path_matches(parent_dir):
                return None
            state, _ = opened_pin.inspect_regular_child_identity(marker_name, marker_path)
            return state
    except (BrainError, OSError):
        return None


def _inspect_stale_owner_entry_impl(
    root_pin: PinnedScratchDir,
    entry: Path,
    entry_phys: PhysicalObjectId,
    pub_name: str,
    pub_path: Path,
    pid_is_alive_fn: Callable[[int], bool],
    open_pinned_fn: Callable[[Path], AbstractContextManager[PinnedScratchDir]] = open_pinned_scratch_dir,
    *,
    allowed_names: frozenset[str],
) -> tuple[bool, PhysicalObjectId | None] | None:
    """Validate ``entry`` owner PID, empty pub markers, and allowlisted children; return ``None`` if foreign."""
    try:
        with open_pinned_fn(entry) as entry_pin:
            if entry_pin.physical_id != entry_phys or not entry_pin.verify_path_matches(entry):
                return None
            ep = entry_pin.resolved_path
            m_states = [entry_pin.inspect_regular_child_identity(n, ep / n)[0] for n in (".prepublish", ".published")]
            if m_states[0] != "missing" or m_states[1] == "unsafe":
                return None
            vanished = False
            with os.scandir(entry_pin.resolved_path) as it:
                for child in it:
                    child_path = entry_pin.resolved_path / child.name
                    if child.name in allowed_names and not os.path.lexists(child_path):
                        vanished = True  # listed then gone: defer, unless rogue content shows up in the scan
                        continue
                    if (
                        child.name not in allowed_names
                        or is_reparse_or_symlink(child_path)
                        or child.is_symlink()
                        or not child.is_file(follow_symlinks=False)
                    ):
                        return None
            if vanished:
                return False, None
            pub_state, pub_cid = root_pin.inspect_regular_child_identity(pub_name, pub_path)
            if pub_state != "valid" or pub_cid is None:
                return None
            pub_rphys, pub_bytes = root_pin.read_regular_child_verified(pub_name, pub_path, max_bytes=512)
            if pub_rphys != pub_cid:
                return None
            pid_val = _parse_valid_pub_owner_bytes(
                pub_bytes,
                expected_dir_token=entry_pin.physical_id.token(),
                expected_root_token=root_pin.physical_id.token(),
                expected_entry_name=entry.name,
            )
            if pid_val is None:
                return None
            owned_dead = not (pid_val != os.getpid() and pid_is_alive_fn(pid_val))
            return owned_dead, pub_cid
    except FileNotFoundError:  # a child vanished under a present entry: defer; a vanished entry stays None
        return (False, None) if os.path.lexists(entry) else None
    except (BrainError, OSError, OverflowError, ValueError):
        return None


def _release_posix_slot_files_impl(
    slot_info: tuple[Path, PhysicalObjectId, str],
    remaining: dict[str, PhysicalObjectId],
    *,
    allowed_names: frozenset[str],
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
) -> dict[str, PhysicalObjectId]:
    """Unlink tracked POSIX flat files in-place under pinned root; retain remaining entries across errors/KI."""
    stage_root, expected_root_phys, slot_name = slot_info
    if not remaining or is_reparse_or_symlink(stage_root) or not is_valid_non_symlink_dir(stage_root):
        return remaining
    prefix = f"{slot_name}-"
    try:
        with open_pinned_fn(stage_root, allow_owner_delete=True) as root_pin:
            if root_pin.physical_id != expected_root_phys or not root_pin.verify_path_matches(stage_root):
                return remaining
            for flat_name, created_phys in list(remaining.items()):
                if not flat_name.startswith(prefix) or flat_name[len(prefix) :] not in allowed_names:
                    remaining.pop(flat_name, None)
                    continue
                child_path = stage_root / flat_name
                try:
                    state, cur_cid = root_pin.inspect_regular_child_identity(flat_name, child_path)
                    if state == "missing" or (state == "valid" and cur_cid is not None and cur_cid != created_phys):
                        remaining.pop(flat_name, None)
                        continue
                    if bool(root_pin.delete_regular_child(flat_name, expected_physical_id=created_phys)):
                        remaining.pop(flat_name, None)
                        continue
                    state2, cur_cid2 = root_pin.inspect_regular_child_identity(flat_name, child_path)
                    if state2 == "missing" or (state2 == "valid" and cur_cid2 is not None and cur_cid2 != created_phys):
                        remaining.pop(flat_name, None)
                except (BrainError, OSError):
                    continue
            return remaining
    except (BrainError, OSError):
        return remaining


def _unlink_pinned_child_if_matches_impl(
    parent_dir: Path,
    expected_parent_phys: PhysicalObjectId,
    child_name: str,
    expected_child_phys: PhysicalObjectId,
    *,
    open_pinned_fn: _OpenPinnedFn = open_pinned_scratch_dir,
) -> bool:
    """Best-effort unlink of a single identity-bound child under ``parent_dir``; return True iff gone."""
    if is_reparse_or_symlink(parent_dir) or not is_valid_non_symlink_dir(parent_dir):
        return False
    try:
        with open_pinned_fn(parent_dir, allow_owner_delete=True) as p_pin:
            if p_pin.physical_id != expected_parent_phys or not p_pin.verify_path_matches(parent_dir):
                return False
            if p_pin.delete_regular_child(child_name, expected_physical_id=expected_child_phys):
                return True
            st, cur_cid = p_pin.inspect_regular_child_identity(child_name, p_pin.resolved_path / child_name)
            return st == "missing" or (st == "valid" and cur_cid is not None and cur_cid != expected_child_phys)
    except (BrainError, OSError):
        return False


def _read_existing_staged_child_info(
    parent_pin: PinnedScratchDir,
    target_path: Path,
) -> tuple[PhysicalObjectId, bytes] | None:
    """Inspect and read an existing regular child inside ``parent_pin``; raise OSError if unsafe."""
    state, cid = parent_pin.inspect_regular_child_identity(target_path.name, target_path)
    if state == "missing":
        return None
    if state != "valid" or cid is None:
        raise OSError("unsafe staged target")
    r_phys, cur_bytes = parent_pin.read_regular_child_verified(target_path.name, target_path)
    if r_phys != cid:
        raise OSError("staged target physical identity drifted")
    return cid, cur_bytes


def _stage_pinned_regular_file_impl(
    target_path: Path,
    payload: bytes,
    *,
    expected_parent_phys: PhysicalObjectId | None = None,
    expected_existing_phys: PhysicalObjectId | None = None,
    require_exclusive_new: bool = False,
    on_created: Callable[[PhysicalObjectId], None] | None = None,
    on_reclaimed: Callable[[], None] | None = None,
    on_parent_pinned: Callable[[PhysicalObjectId], None] | None = None,
    on_reclaim_failed: Callable[[], None] | None = None,
) -> tuple[bool, PhysicalObjectId | None]:
    """Create ``target_path`` exclusively in-place, binding parent/child identity and reclaiming on errors."""
    if expected_parent_phys is not None:
        if not is_valid_non_symlink_dir(target_path.parent) or is_reparse_or_symlink(target_path):
            return False, None
    elif not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False, None
    try:
        with open_pinned_scratch_dir(target_path.parent) as parent_pin:
            if not parent_pin.verify_path_matches(target_path.parent) or is_reparse_or_symlink(target_path):
                return False, None
            if expected_parent_phys is not None and parent_pin.physical_id != expected_parent_phys:
                return False, None
            if on_parent_pinned is not None:
                on_parent_pinned(parent_pin.physical_id)
            existing_info = _read_existing_staged_child_info(parent_pin, target_path)
            if existing_info is not None:
                cid, cur_bytes = existing_info
                if require_exclusive_new:
                    return False, None
                if expected_existing_phys is not None and cid != expected_existing_phys:
                    return False, None
                return (cur_bytes == payload), cid
            created_notified = False

            def _notify_created(phys: PhysicalObjectId) -> None:
                nonlocal created_notified
                if not created_notified:
                    created_notified = True
                    if on_created is not None:
                        on_created(phys)

            def _notify_reclaimed() -> None:
                nonlocal created_notified
                created_notified = False
                if on_reclaimed is not None:
                    on_reclaimed()

            with win_exclusive_create_hooks(_notify_created, _notify_reclaimed):
                _, created_phys = parent_pin.create_exclusive_regular_child(target_path.name, payload)
            _notify_created(created_phys)

            def _try_reclaim() -> None:
                deleted = False
                try:
                    deleted = bool(
                        parent_pin.delete_regular_child(target_path.name, expected_physical_id=created_phys)
                    )
                except (BrainError, OSError):
                    deleted = False
                if deleted:
                    _notify_reclaimed()
                elif on_reclaim_failed is not None:
                    on_reclaim_failed()

            try:
                r_phys, verified_bytes = parent_pin.read_regular_child_verified(target_path.name, target_path)
            except (BrainError, OSError):
                _try_reclaim()
                return False, None
            except BaseException:
                _try_reclaim()
                raise
            if r_phys != created_phys:
                _notify_reclaimed()
                return False, None
            if digest_bytes(verified_bytes) != digest_bytes(payload):
                _try_reclaim()
                return False, None
            return True, created_phys
    except (BrainError, OSError):
        return False, None


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Create ``target_path`` exclusively in-place and return True iff verified."""
    ok, _ = _stage_pinned_regular_file_impl(target_path, payload)
    return ok


def _create_exclusive_stage_subdir(root_pin: PinnedScratchDir, cand: Path) -> tuple[int, PhysicalObjectId]:
    """Atomically create an exclusive private Win32 subdir under ``root_pin``, keeping its handle open."""
    if not USE_WIN32_HANDLES or root_pin._win_handle is None:
        raise BrainError(ErrorCode.INVALID_INPUT, "missing win32 root handle")
    return win_create_exclusive_subdir_handle(root_pin._win_handle, cand, cand.name)


def _verify_exclusive_stage_subdir_handle(handle: int, target_path: Path, expected_phys: PhysicalObjectId) -> bool:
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
            tracked_expected = _ACTIVE_STAGE_TRACKED_CHILDREN.get(expected_phys)
            child_identities: list[tuple[str, PhysicalObjectId]] = []
            for child_name in child_names:
                if child_name not in allowed_names:
                    return "aborted_untouched"
                c_state, c_phys = dir_pin.inspect_regular_child_identity(
                    child_name, dir_pin.resolved_path / child_name
                )
                if (
                    c_state != "valid" or c_phys is None
                    or (
                        tracked_expected is not None and child_name in tracked_expected
                        and tracked_expected[child_name] != c_phys
                    )
                ):
                    return "aborted_untouched"
                child_identities.append((child_name, c_phys))
            if child_identities:
                if USE_WIN32_HANDLES:
                    if dir_pin._win_handle is None:
                        return "aborted_untouched"
                    win_outcome = win_delete_verified_regular_children(
                        dir_pin._win_handle, dir_pin.resolved_path, tuple(child_identities), allowed_names,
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


def _revoke_pub_owner_impl(
    root_pin: PinnedScratchDir, entry: Path, entry_phys: PhysicalObjectId, pub_name: str,
    pub_cid: PhysicalObjectId | None = None, *, allow_missing: bool = False,
) -> bool:
    """Delete ``pub_name`` under ``root_pin`` strictly after verifying owner bytes; fail closed if missing."""
    pub_path = root_pin.resolved_path / pub_name
    try:
        pub_state, cur_cid = root_pin.inspect_regular_child_identity(pub_name, pub_path)
        if pub_state == "missing":
            return allow_missing and pub_cid is None
        if pub_state != "valid" or cur_cid is None:
            return False
        if pub_cid is not None and cur_cid != pub_cid:
            return False
        pub_rphys, pub_bytes = root_pin.read_regular_child_verified(pub_name, pub_path, max_bytes=512)
        if pub_rphys != cur_cid:
            return False
        if (
            _parse_valid_pub_owner_bytes(
                pub_bytes, expected_dir_token=entry_phys.token(),
                expected_root_token=root_pin.physical_id.token(), expected_entry_name=entry.name,
            )
            is None
        ):
            return False
        return bool(root_pin.delete_regular_child(pub_name, expected_physical_id=cur_cid))
    except (BrainError, OSError):
        return False


def _pin_empty_cand_matches_impl(
    root_pin: PinnedScratchDir, stage_root: Path, cand: Path, cand_phys: PhysicalObjectId, sub_handle: int,
    open_pinned_fn: Callable[[Path], AbstractContextManager[PinnedScratchDir]] = open_pinned_scratch_dir,
) -> bool:
    """Pin ``cand`` and verify empty contents, identity match, and open ``sub_handle`` continuity."""
    with open_pinned_fn(cand) as cand_pin:
        with os.scandir(cand_pin.resolved_path) as it:
            has_entries = any(True for _ in it)
        return (
            cand_pin.physical_id == cand_phys and cand_pin.verify_path_matches(cand)
            and root_pin.verify_path_matches(stage_root) and not has_entries
            and _verify_exclusive_stage_subdir_handle(sub_handle, cand, cand_phys)
        )


def _delete_pinned_stage_dir_impl(
    target_dir: Path, expected_phys: PhysicalObjectId, *, allowed_names: frozenset[str],
) -> bool:
    """Delete ``target_dir`` and identity-verified allowlisted regular child files atomically."""
    return _delete_pinned_stage_dir_outcome_impl(target_dir, expected_phys, allowed_names=allowed_names) == "deleted"
