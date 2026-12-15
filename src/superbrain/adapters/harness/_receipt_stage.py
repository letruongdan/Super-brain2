"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import threading
import weakref
from pathlib import Path

from superbrain.adapters.harness._receipt_stage_ops import (
    StageDeleteOutcome,
    _acquire_run_lock_with_retry,
    _close_exclusive_stage_subdir_handle,
    _create_exclusive_stage_subdir,
    _delete_pinned_stage_dir_outcome_impl,
    _stage_pinned_regular_file_impl,
    _verify_exclusive_stage_subdir_handle,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _delete_empty_pinned_stage_dir as _delete_empty_pinned_stage_dir,
)
from superbrain.adapters.harness._receipt_stage_ops import (
    _ensure_non_symlink_stage_dir as _ensure_non_symlink_stage_dir,
)
from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.harness._scratch_win32 import USE_WIN32_HANDLES
from superbrain.adapters.os.host_probe import pid_is_alive_os
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_MAX_OWNER_PID = 0x7FFF_FFFF
_ALLOWED_STAGE_CHILD_NAMES: frozenset[str] = frozenset({"settings.json", "empty_mcp.json"})
_STAGE_NAME_SEPS: tuple[str, ...] = tuple(sep for sep in (os.sep, os.altsep) if sep)
_STAGE_LOCK = threading.Lock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()
_LIVE_O9_STAGE_DIR_IDS: dict[Path, tuple[PhysicalObjectId, PhysicalObjectId]] = {}
_LIVE_O9_STAGED_FILES: dict[Path, dict[str, PhysicalObjectId]] = {}
_PROTECTED_FOREIGN_STAGE_PATHS: set[str] = set()


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    """Create ``target_path`` exclusively in-place and track POSIX staged files by physical ID."""
    ok, created_phys = _stage_pinned_regular_file_impl(target_path, payload)
    with _STAGE_LOCK:
        if (
            ok
            and created_phys is not None
            and not USE_WIN32_HANDLES
            and target_path.parent in _LIVE_O9_STAGE_DIRS
            and target_path.name in _ALLOWED_STAGE_CHILD_NAMES
        ):
            _LIVE_O9_STAGED_FILES.setdefault(target_path.parent, {})[target_path.name] = created_phys
    return ok


def _norm_stage_path(path: Path) -> str:
    return os.path.abspath(str(path))


def _safe_stat_dir_phys(path: Path) -> PhysicalObjectId | None:
    try:
        return stat_physical_identity(path)
    except BrainError:
        return None


def _is_valid_entry_basename(entry_name: str) -> bool:
    return (
        bool(entry_name)
        and entry_name not in {".", ".."}
        and "\x00" not in entry_name
        and not any(sep in entry_name for sep in _STAGE_NAME_SEPS)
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


def _persist_foreign_marker_locked(
    stage_root: Path,
    entry_name: str,
    *,
    root_pin: PinnedScratchDir | None = None,
) -> bool:
    if not _is_valid_entry_basename(entry_name):
        return False
    marker_name = _foreign_marker_name(entry_name)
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
        with open_pinned_scratch_dir(stage_root) as opened_pin:
            return _ensure_marker(opened_pin)
    except (BrainError, OSError):
        return False


def _record_foreign_stage_path_locked(
    target_dir: Path,
    *,
    root_pin: PinnedScratchDir | None = None,
) -> bool:
    _PROTECTED_FOREIGN_STAGE_PATHS.add(_norm_stage_path(target_dir))
    return _persist_foreign_marker_locked(target_dir.parent, target_dir.name, root_pin=root_pin)


def _is_protected_foreign_stage_path_locked(
    entry: Path,
    *,
    root_pin: PinnedScratchDir | None = None,
) -> bool:
    key = _norm_stage_path(entry)
    if key in _PROTECTED_FOREIGN_STAGE_PATHS:
        return True
    if not _is_valid_entry_basename(entry.name):
        return True
    marker_name = _foreign_marker_name(entry.name)
    marker_path = entry.parent / marker_name
    try:
        if root_pin is not None:
            if not root_pin.verify_path_matches(entry.parent):
                return True
            state, _ = root_pin.inspect_regular_child_identity(marker_name, marker_path)
        else:
            if not is_valid_non_symlink_dir(entry.parent):
                return True
            with open_pinned_scratch_dir(entry.parent) as opened_pin:
                if not opened_pin.verify_path_matches(entry.parent):
                    return True
                state, _ = opened_pin.inspect_regular_child_identity(marker_name, marker_path)
    except (BrainError, OSError):
        return True
    if state != "missing":
        _PROTECTED_FOREIGN_STAGE_PATHS.add(key)
        return True
    return False


def _delete_pinned_stage_dir(target_dir: Path, expected_phys: PhysicalObjectId) -> bool:
    """Delete ``target_dir`` and allowlisted regular child files strictly through handle-pinned primitives."""
    return (
        _delete_pinned_stage_dir_outcome_impl(
            target_dir, expected_phys, allowed_names=_ALLOWED_STAGE_CHILD_NAMES
        )
        == "deleted"
    )


_DEFAULT_DELETE_PINNED_STAGE_DIR = _delete_pinned_stage_dir


def _delete_pinned_stage_dir_outcome(target_dir: Path, expected_phys: PhysicalObjectId) -> StageDeleteOutcome:
    """Delete ``target_dir`` and report ``deleted``, ``aborted_untouched``, or ``partial_failed``."""
    if _delete_pinned_stage_dir is not _DEFAULT_DELETE_PINNED_STAGE_DIR:
        return "deleted" if _delete_pinned_stage_dir(target_dir, expected_phys) else "aborted_untouched"
    return _delete_pinned_stage_dir_outcome_impl(
        target_dir, expected_phys, allowed_names=_ALLOWED_STAGE_CHILD_NAMES
    )


def _revoke_pub_owner_locked(
    root_pin: PinnedScratchDir,
    entry: Path,
    entry_phys: PhysicalObjectId,
    pub_name: str,
    pub_cid: PhysicalObjectId | None = None,
    *,
    allow_missing: bool = False,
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
                pub_bytes,
                expected_dir_token=entry_phys.token(),
                expected_root_token=root_pin.physical_id.token(),
                expected_entry_name=entry.name,
            )
            is None
        ):
            return False
        return bool(root_pin.delete_regular_child(pub_name, expected_physical_id=cur_cid))
    except (BrainError, OSError):
        return False


def _pin_empty_cand_matches_locked(
    root_pin: PinnedScratchDir,
    stage_root: Path,
    cand: Path,
    tmp_phys: PhysicalObjectId,
    sub_handle: int,
) -> bool:
    """Pin ``cand`` and verify empty contents, identity match, and open ``sub_handle`` continuity."""
    with open_pinned_scratch_dir(cand) as cand_pin:
        with os.scandir(cand_pin.resolved_path) as it:
            has_entries = any(True for _ in it)
        return (
            cand_pin.physical_id == tmp_phys
            and cand_pin.verify_path_matches(cand)
            and root_pin.verify_path_matches(stage_root)
            and not has_entries
            and _verify_exclusive_stage_subdir_handle(sub_handle, cand, tmp_phys)
        )


def _delete_empty_stage_dir_for_rollback(target_dir: Path, expected_phys: PhysicalObjectId) -> bool:
    """Delete ``target_dir`` strictly empty during prepare rollback (honoring monkeypatched test hook)."""
    if _delete_pinned_stage_dir is not _DEFAULT_DELETE_PINNED_STAGE_DIR:
        return _delete_pinned_stage_dir(target_dir, expected_phys)
    return _delete_empty_pinned_stage_dir(target_dir, expected_phys)


def _release_posix_tracked_files_locked(stage_dir: Path, staged_files: dict[str, PhysicalObjectId]) -> None:
    """Unlink only tracked allowlisted files whose physical ID still matches; never rmdir POSIX stage_dir."""
    if not staged_files or is_reparse_or_symlink(stage_dir) or not is_valid_non_symlink_dir(stage_dir):
        return
    try:
        with open_pinned_scratch_dir(stage_dir, allow_owner_delete=True) as dir_pin:
            if not dir_pin.verify_path_matches(stage_dir):
                return
            for child_name, created_phys in staged_files.items():
                if child_name not in _ALLOWED_STAGE_CHILD_NAMES:
                    continue
                dir_pin.delete_regular_child(child_name, expected_physical_id=created_phys)
    except (BrainError, OSError):
        return


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a registered O9 staging dir using OS-capability-exact revoke-first cleanup."""
    with _STAGE_LOCK:
        entry_ids = _LIVE_O9_STAGE_DIR_IDS.pop(stage_dir, None)
        staged_files = _LIVE_O9_STAGED_FILES.pop(stage_dir, None)
        _LIVE_O9_STAGE_DIRS.discard(stage_dir)
        if not USE_WIN32_HANDLES:
            if staged_files:
                _release_posix_tracked_files_locked(stage_dir, staged_files)
            return
        if entry_ids is None:
            return
        expected_phys, expected_pub_cid = entry_ids
        parent_dir = stage_dir.parent
        pub_name = _pub_owner_marker_name(stage_dir.name)
        if (
            is_reparse_or_symlink(stage_dir)
            or not is_valid_non_symlink_dir(stage_dir)
            or _safe_stat_dir_phys(stage_dir) != expected_phys
            or not is_valid_non_symlink_dir(parent_dir)
        ):
            _record_foreign_stage_path_locked(stage_dir)
            return
        try:
            with open_pinned_scratch_dir(parent_dir) as root_pin:
                if not root_pin.verify_path_matches(parent_dir):
                    _record_foreign_stage_path_locked(stage_dir)
                    return
                revoked = _revoke_pub_owner_locked(
                    root_pin,
                    stage_dir,
                    expected_phys,
                    pub_name,
                    expected_pub_cid,
                    allow_missing=False,
                )
                if not revoked:
                    _record_foreign_stage_path_locked(stage_dir, root_pin=root_pin)
                    return
                outcome = _delete_pinned_stage_dir_outcome(stage_dir, expected_phys)
                if outcome != "deleted":
                    _record_foreign_stage_path_locked(stage_dir, root_pin=root_pin)
        except (BrainError, OSError):
            _record_foreign_stage_path_locked(stage_dir)
            return


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_with_root_pin_locked(stage_root: Path, root_pin: PinnedScratchDir) -> None:
    if not USE_WIN32_HANDLES:
        return
    if not is_valid_non_symlink_dir(stage_root) or not root_pin.verify_path_matches(stage_root):
        return
    try:
        entries = list(stage_root.iterdir())
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith("res-"):
            continue
        if entry in _LIVE_O9_STAGE_DIRS or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin):
            continue
        if is_reparse_or_symlink(entry):
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        if not entry.is_dir():
            continue
        entry_phys = _safe_stat_dir_phys(entry)
        if entry_phys is None or entry_phys.is_link or not entry_phys.is_dir:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        owned_dead = False
        pub_name = _pub_owner_marker_name(entry.name)
        pub_path = stage_root / pub_name
        pub_cid: PhysicalObjectId | None = None
        try:
            with open_pinned_scratch_dir(entry) as entry_pin:
                if entry_pin.physical_id != entry_phys or not entry_pin.verify_path_matches(entry):
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                prepub_state, _ = entry_pin.inspect_regular_child_identity(".prepublish", entry / ".prepublish")
                pub_marker_state, _ = entry_pin.inspect_regular_child_identity(".published", entry / ".published")
                if prepub_state != "missing" or pub_marker_state == "unsafe":
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                pub_state, pub_cid = root_pin.inspect_regular_child_identity(pub_name, pub_path)
                if pub_state != "valid" or pub_cid is None:
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                pub_rphys, pub_bytes = root_pin.read_regular_child_verified(pub_name, pub_path, max_bytes=512)
                if pub_rphys != pub_cid:
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                pid_val = _parse_valid_pub_owner_bytes(
                    pub_bytes,
                    expected_dir_token=entry_pin.physical_id.token(),
                    expected_root_token=root_pin.physical_id.token(),
                    expected_entry_name=entry.name,
                )
                if pid_val is None:
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                try:
                    owned_dead = not (pid_val != os.getpid() and pid_is_alive_os(pid_val))
                except (OverflowError, ValueError, OSError):
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
        except (BrainError, OSError, ValueError):
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        if (
            not owned_dead
            or pub_cid is None
            or entry in _LIVE_O9_STAGE_DIRS
            or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin)
        ):
            continue
        if not is_valid_non_symlink_dir(entry) or _safe_stat_dir_phys(entry) != entry_phys:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        revoked = _revoke_pub_owner_locked(
            root_pin,
            entry,
            entry_phys,
            pub_name,
            pub_cid,
            allow_missing=False,
        )
        if not revoked:
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue
        outcome = _delete_pinned_stage_dir_outcome(entry, entry_phys)
        if outcome != "deleted":
            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                return
            continue


def _prune_stale_o9_stage_dirs_impl_locked(
    stage_root: Path,
    *,
    root_pin: PinnedScratchDir | None = None,
) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    if root_pin is not None:
        _prune_with_root_pin_locked(stage_root, root_pin)
        return
    try:
        with open_pinned_scratch_dir(stage_root) as opened_pin:
            if not opened_pin.verify_path_matches(stage_root) or not opened_pin.acquire_run_lock():
                return
            _prune_with_root_pin_locked(stage_root, opened_pin)
    except (BrainError, OSError):
        return


def _prune_stale_o9_stage_dirs_locked(stage_root: Path) -> None:
    _prune_stale_o9_stage_dirs_impl_locked(stage_root)


_DEFAULT_PRUNE_LOCKED = _prune_stale_o9_stage_dirs_locked


def prune_stale_o9_stage_dirs(stage_root: Path) -> None:
    """Sweep stranded per-resolution ``res-*`` directories whose owner PID is dead or inactive."""
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory directly inside ``stage_root``."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    pid = os.getpid()
    cand = stage_root / f"res-{pid}-{secrets.token_hex(16)}"
    with _STAGE_LOCK:
        try:
            with open_pinned_scratch_dir(stage_root) as root_pin:
                if not root_pin.verify_path_matches(stage_root) or not _acquire_run_lock_with_retry(root_pin):
                    return None
                prune_fn = _prune_stale_o9_stage_dirs_locked
                if prune_fn is _DEFAULT_PRUNE_LOCKED:
                    _prune_stale_o9_stage_dirs_impl_locked(stage_root, root_pin=root_pin)
                else:
                    prune_fn(stage_root)
                if _is_protected_foreign_stage_path_locked(cand, root_pin=root_pin):
                    return None
                root_phys = root_pin.physical_id
                if root_phys.is_link or not root_phys.is_dir:
                    return None
                if not USE_WIN32_HANDLES:
                    if root_pin._posix_fd is None or is_reparse_or_symlink(cand) or cand.exists():
                        return None
                    try:
                        os.mkdir(cand.name, 0o700, dir_fd=root_pin._posix_fd)
                    except OSError:
                        return None
                    if is_reparse_or_symlink(cand) or not is_valid_non_symlink_dir(cand):
                        return None
                    _LIVE_O9_STAGE_DIRS.add(cand)
                    _LIVE_O9_STAGED_FILES[cand] = {}
                    _PROTECTED_FOREIGN_STAGE_PATHS.discard(_norm_stage_path(cand))
                    return cand
                sub_handle: int | None = None

                def _close_sub_handle() -> None:
                    nonlocal sub_handle
                    if sub_handle is not None:
                        cur_h = sub_handle
                        sub_handle = None
                        _close_exclusive_stage_subdir_handle(cur_h)

                try:
                    sub_handle, cand_phys = _create_exclusive_stage_subdir(root_pin, cand)
                except (BrainError, OSError):
                    return None
                pub_cid: PhysicalObjectId | None = None
                pub_name = _pub_owner_marker_name(cand.name)
                try:
                    if (
                        _safe_stat_dir_phys(cand) != cand_phys
                        or not is_valid_non_symlink_dir(cand)
                        or not _verify_exclusive_stage_subdir_handle(sub_handle, cand, cand_phys)
                    ):
                        _close_sub_handle()
                        _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                        return None
                    if not _pin_empty_cand_matches_locked(
                        root_pin, stage_root, cand, cand_phys, sub_handle
                    ):
                        raise OSError("stage dir drifted before owner marker")
                    pub_payload = (
                        f"{pid}\n{cand_phys.token()}\n{root_phys.token()}\n{_entry_name_hash(cand.name)}\n".encode()
                    )
                    _, pub_cid = root_pin.create_exclusive_regular_child(pub_name, pub_payload)
                    if not _pin_empty_cand_matches_locked(
                        root_pin, stage_root, cand, cand_phys, sub_handle
                    ):
                        raise OSError("stage dir drifted after owner marker")
                    _close_sub_handle()
                    _LIVE_O9_STAGE_DIRS.add(cand)
                    _LIVE_O9_STAGE_DIR_IDS[cand] = (cand_phys, pub_cid)
                    _PROTECTED_FOREIGN_STAGE_PATHS.discard(_norm_stage_path(cand))
                except BaseException as exc:
                    _close_sub_handle()
                    _LIVE_O9_STAGE_DIRS.discard(cand)
                    _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
                    revoked = (
                        True
                        if pub_cid is None
                        else _revoke_pub_owner_locked(
                            root_pin, cand, cand_phys, pub_name, pub_cid, allow_missing=False
                        )
                    )
                    if (
                        revoked
                        and not is_reparse_or_symlink(cand)
                        and is_valid_non_symlink_dir(cand)
                        and _safe_stat_dir_phys(cand) == cand_phys
                    ):
                        if not _delete_empty_stage_dir_for_rollback(cand, cand_phys):
                            _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                    else:
                        _record_foreign_stage_path_locked(cand, root_pin=root_pin)
                    if isinstance(exc, (BrainError, OSError)):
                        return None
                    raise
        except (BrainError, OSError):
            return None
    return cand
