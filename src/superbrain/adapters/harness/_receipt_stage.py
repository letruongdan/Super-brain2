"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import shutil
import threading
import time
import weakref
from collections.abc import Callable
from pathlib import Path

from superbrain.adapters.harness._profile_config_checks import resolve_pinned_file_and_bytes
from superbrain.adapters.harness._scratch_pin import (
    is_reparse_or_symlink,
    is_valid_non_symlink_dir,
    open_pinned_scratch_dir,
)
from superbrain.adapters.os.host_probe import pid_is_alive_os
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.ports.os import PhysicalObjectId

_WIN32_BUSY_RETRY_DELAYS: tuple[float, ...] = (0.02, 0.05, 0.1, 0.2, 0.4)
_STAGE_LOCK = threading.Lock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()


def _ensure_non_symlink_stage_dir(stage_dir: Path) -> bool:
    parent = stage_dir.parent
    if not is_valid_non_symlink_dir(parent) or is_reparse_or_symlink(stage_dir):
        return False
    try:
        stage_dir.mkdir(parents=False, exist_ok=True)
    except OSError:
        return False
    return is_valid_non_symlink_dir(stage_dir)


def _replace_with_win32_busy_retry(src: Path, dst: Path, *, before_attempt: Callable[[], bool]) -> bool:
    """Call ``os.replace(src, dst)`` with bounded WinError 32/5 retries; return True iff renamed."""
    for attempt in range(len(_WIN32_BUSY_RETRY_DELAYS) + 1):
        if not before_attempt():
            return False
        try:
            os.replace(src, dst)
            return True
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 5) or attempt >= len(_WIN32_BUSY_RETRY_DELAYS):
                raise
            time.sleep(_WIN32_BUSY_RETRY_DELAYS[attempt])
    return False


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False
    if target_path.exists():
        try:
            _, cur = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
            return cur == payload
        except BrainError:
            return False
    tmp_name = f".{target_path.name}.{secrets.token_hex(6)}.tmp"
    try:
        with open_pinned_scratch_dir(target_path.parent) as parent_pin:
            if not parent_pin.verify_path_matches(target_path.parent) or is_reparse_or_symlink(target_path):
                return False
            if target_path.exists():
                _, cur = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
                return cur == payload
            tmp_path, tmp_phys = parent_pin.create_exclusive_regular_child(tmp_name, payload)
            replaced = False
            skipped_valid = False
            try:
                def _before_stage_replace() -> bool:
                    nonlocal skipped_valid
                    if (
                        not parent_pin.verify_path_matches(target_path.parent)
                        or parent_pin.inspect_regular_child_identity(tmp_name, tmp_path) != ("valid", tmp_phys)
                        or is_reparse_or_symlink(target_path)
                    ):
                        raise OSError("unsafe staging source or target before atomic replace")
                    if target_path.exists():
                        _, cur = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
                        if cur == payload:
                            skipped_valid = True
                            return False
                        raise OSError("staged file already exists with mismatched payload")
                    return True

                replaced = _replace_with_win32_busy_retry(
                    tmp_path, parent_pin.resolved_path / target_path.name, before_attempt=_before_stage_replace
                )
            except BaseException:
                if not replaced:
                    parent_pin.delete_regular_child(tmp_name, expected_physical_id=tmp_phys)
                raise
            if not replaced and skipped_valid:
                parent_pin.delete_regular_child(tmp_name, expected_physical_id=tmp_phys)
            _, verified_bytes = resolve_pinned_file_and_bytes(target_path, error_msg="invalid staged file")
            return digest_bytes(verified_bytes) == digest_bytes(payload)
    except (BrainError, OSError):
        return False


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a per-resolution O9 staging directory and unregister it."""
    with _STAGE_LOCK:
        _LIVE_O9_STAGE_DIRS.discard(stage_dir)
    if stage_dir.exists() and not is_reparse_or_symlink(stage_dir):
        shutil.rmtree(stage_dir, ignore_errors=True)


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_stale_o9_stage_dirs_locked(stage_root: Path) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    try:
        entries = list(stage_root.iterdir())
    except OSError:
        return
    now_s = time.time()
    for entry in entries:
        is_tmp = entry.name.startswith(".tmp-")
        if (
            entry in _LIVE_O9_STAGE_DIRS or (not entry.name.startswith("res-") and not is_tmp)
            or is_reparse_or_symlink(entry) or not entry.is_dir()
        ):
            continue
        if is_tmp:
            try:
                if (now_s - entry.lstat().st_mtime) < 60.0:
                    continue
            except OSError:
                continue
        pid_file = entry / ".owner.pid"
        alive = False
        if pid_file.exists() and not is_reparse_or_symlink(pid_file) and pid_file.is_file():
            try:
                pid_val = int(pid_file.read_text(encoding="utf-8").strip())
                alive = pid_val != os.getpid() and pid_is_alive_os(pid_val)
            except (OSError, ValueError):
                alive = False
        elif not is_tmp:
            try:
                alive = (now_s - entry.lstat().st_mtime) < 60.0
            except OSError:
                alive = False
        if not alive:
            shutil.rmtree(entry, ignore_errors=True)


def prune_stale_o9_stage_dirs(stage_root: Path) -> None:
    """Sweep stranded per-resolution ``res-*`` directories whose owner PID is dead or inactive."""
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)


def _safe_stat_dir_phys(path: Path) -> PhysicalObjectId | None:
    try:
        return stat_physical_identity(path)
    except BrainError:
        return None


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory inside ``stage_root``."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    suffix = f"{os.getpid()}-{secrets.token_hex(6)}"
    tmp_cand, cand = stage_root / f".tmp-{suffix}", stage_root / f"res-{suffix}"
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)
        root_phys = _safe_stat_dir_phys(stage_root)
        if root_phys is None or root_phys.is_link or not root_phys.is_dir:
            return None
        try:
            tmp_cand.mkdir(parents=False, exist_ok=False)
        except OSError:
            return None
        tmp_phys = _safe_stat_dir_phys(tmp_cand)
        if tmp_phys is None or tmp_phys.is_link or not tmp_phys.is_dir or not is_valid_non_symlink_dir(tmp_cand):
            shutil.rmtree(tmp_cand, ignore_errors=True)
            return None
        replaced = False
        try:
            (tmp_cand / ".owner.pid").write_text(str(os.getpid()), encoding="utf-8")

            def _before_stage_dir_replace() -> bool:
                if (
                    _safe_stat_dir_phys(stage_root) != root_phys
                    or _safe_stat_dir_phys(tmp_cand) != tmp_phys
                    or not is_valid_non_symlink_dir(stage_root)
                    or not is_valid_non_symlink_dir(tmp_cand)
                    or cand.exists()
                    or is_reparse_or_symlink(cand)
                ):
                    raise OSError("invalid or colliding stage dir")
                return True

            _LIVE_O9_STAGE_DIRS.add(cand)
            replaced = _replace_with_win32_busy_retry(tmp_cand, cand, before_attempt=_before_stage_dir_replace)
        except BaseException as exc:
            if not replaced:
                _LIVE_O9_STAGE_DIRS.discard(cand)
                if _safe_stat_dir_phys(tmp_cand) == tmp_phys:
                    shutil.rmtree(tmp_cand, ignore_errors=True)
            if isinstance(exc, (BrainError, OSError)):
                return None
            raise
    return cand
