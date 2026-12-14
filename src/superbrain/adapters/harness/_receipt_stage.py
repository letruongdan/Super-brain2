"""Pinned staging file/directory creation and lifecycle cleanup for O9 host profiles."""

from __future__ import annotations

import os
import secrets
import threading
import time
import weakref
from collections.abc import Callable
from pathlib import Path

from superbrain.adapters.harness._scratch_pin import (
    PinnedScratchDir,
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
_MAX_OWNER_PID = 0x7FFF_FFFF
_HEX_DIGITS = frozenset("0123456789abcdef")
_HEX_BYTE_VALS = frozenset(b"0123456789abcdef")
_STAGE_NAME_SEPS: tuple[str, ...] = tuple(sep for sep in (os.sep, os.altsep) if sep)
_STAGE_LOCK = threading.Lock()
_LIVE_O9_STAGE_DIRS: set[Path] = set()
_LIVE_O9_STAGE_DIR_IDS: dict[Path, PhysicalObjectId] = {}
_PROTECTED_FOREIGN_STAGE_PATHS: set[str] = set()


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


def _is_valid_sha256_digest(value: str) -> bool:
    return len(value) == 71 and value.startswith("sha256:") and all(ch in _HEX_DIGITS for ch in value[7:])


def _is_valid_prepub_nonce(data: bytes) -> bool:
    return len(data) == 32 and all(b in _HEX_BYTE_VALS for b in data)


def _foreign_marker_name(entry_name: str) -> str:
    return f".foreign-{_entry_name_hash(entry_name)}.guard"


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
    """Delete ``target_dir`` and its regular child files strictly through handle-pinned primitives."""
    if expected_phys.is_link or not expected_phys.is_dir:
        return False
    if is_reparse_or_symlink(target_dir) or not is_valid_non_symlink_dir(target_dir):
        return False
    try:
        with open_pinned_scratch_dir(target_dir, allow_owner_delete=True) as dir_pin:
            if dir_pin.physical_id != expected_phys or not dir_pin.verify_path_matches(target_dir):
                return False
            with os.scandir(dir_pin.resolved_path) as it:
                child_names = [entry.name for entry in it]
            for child_name in child_names:
                if dir_pin.purge_regular_child(child_name) == "unsafe":
                    return False
            return dir_pin.delete_empty_pinned_dir(target_dir, expected_physical_id=expected_phys)
    except (BrainError, OSError):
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


def _stage_pinned_regular_file(target_path: Path, payload: bytes) -> bool:
    if not _ensure_non_symlink_stage_dir(target_path.parent) or is_reparse_or_symlink(target_path):
        return False
    tmp_name = f".{target_path.name}.{secrets.token_hex(6)}.tmp"
    try:
        with open_pinned_scratch_dir(target_path.parent) as parent_pin:
            if not parent_pin.verify_path_matches(target_path.parent) or is_reparse_or_symlink(target_path):
                return False
            cur_bytes = _read_existing_staged_child(parent_pin, target_path)
            if cur_bytes is not None:
                return cur_bytes == payload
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
                    existing = _read_existing_staged_child(parent_pin, target_path)
                    if existing is not None:
                        if existing == payload:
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
            verified_bytes = _read_existing_staged_child(parent_pin, target_path)
            return verified_bytes is not None and digest_bytes(verified_bytes) == digest_bytes(payload)
    except (BrainError, OSError):
        return False


def release_o9_stage_dir(stage_dir: Path) -> None:
    """Deterministically remove a per-resolution O9 staging directory only when registered and ID-verified."""
    with _STAGE_LOCK:
        expected_phys = _LIVE_O9_STAGE_DIR_IDS.pop(stage_dir, None)
        _LIVE_O9_STAGE_DIRS.discard(stage_dir)
        if expected_phys is None:
            return
        if (
            is_reparse_or_symlink(stage_dir)
            or not is_valid_non_symlink_dir(stage_dir)
            or _safe_stat_dir_phys(stage_dir) != expected_phys
            or not _delete_pinned_stage_dir(stage_dir, expected_phys)
        ):
            _record_foreign_stage_path_locked(stage_dir)


def attach_o9_stage_cleanup(owner: object, stage_dir: Path | None) -> None:
    """Bind deterministic cleanup of ``stage_dir`` to ``owner`` lifetime."""
    if stage_dir is not None:
        weakref.finalize(owner, release_o9_stage_dir, stage_dir)


def _prune_stale_o9_stage_dirs_locked(stage_root: Path) -> None:
    if not is_valid_non_symlink_dir(stage_root):
        return
    try:
        with open_pinned_scratch_dir(stage_root) as root_pin:
            if not root_pin.verify_path_matches(stage_root) or not root_pin.acquire_run_lock():
                return
            try:
                entries = list(stage_root.iterdir())
            except OSError:
                return
            now_s = time.time()
            for entry in entries:
                is_tmp = entry.name.startswith(".tmp-")
                if not entry.name.startswith("res-") and not is_tmp:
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
                if is_tmp:
                    try:
                        if (now_s - entry.lstat().st_mtime) < 60.0:
                            continue
                    except OSError:
                        continue
                owned_dead = False
                try:
                    with open_pinned_scratch_dir(entry) as entry_pin:
                        if entry_pin.physical_id != entry_phys or not entry_pin.verify_path_matches(entry):
                            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                return
                            continue
                        prepub_state, prepub_cid = entry_pin.inspect_regular_child_identity(
                            ".prepublish", entry / ".prepublish"
                        )
                        pub_state, _ = entry_pin.inspect_regular_child_identity(".published", entry / ".published")
                        if is_tmp and (prepub_state != "valid" or prepub_cid is None or pub_state != "missing"):
                            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                return
                            continue
                        if not is_tmp and (prepub_state != "missing" or pub_state == "unsafe"):
                            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                return
                            continue
                        pid_state, _ = entry_pin.inspect_regular_child_identity(".owner.pid", entry / ".owner.pid")
                        if pid_state == "valid":
                            _, pid_bytes = entry_pin.read_regular_child_verified(
                                ".owner.pid", entry / ".owner.pid", max_bytes=512
                            )
                            try:
                                lines = pid_bytes.decode("utf-8").splitlines()
                                if len(lines) == 6:
                                    (
                                        raw_pid,
                                        bound_dir_token,
                                        bound_root_token,
                                        bound_tmp_hash,
                                        bound_res_hash,
                                        bound_prepub_hash,
                                    ) = (line.strip() for line in lines)
                                    expected_name_hash = bound_tmp_hash if is_tmp else bound_res_hash
                                    invalid_name_hash = (
                                        not bound_tmp_hash
                                        or not bound_res_hash
                                        or bound_tmp_hash == bound_res_hash
                                        or not _is_valid_sha256_digest(bound_prepub_hash)
                                    )
                                elif is_tmp:
                                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                        return
                                    continue
                                elif len(lines) == 5:
                                    (
                                        raw_pid,
                                        bound_dir_token,
                                        bound_root_token,
                                        bound_tmp_hash,
                                        bound_res_hash,
                                    ) = (line.strip() for line in lines)
                                    expected_name_hash = bound_res_hash
                                    invalid_name_hash = (
                                        not bound_tmp_hash
                                        or not bound_res_hash
                                        or bound_tmp_hash == bound_res_hash
                                    )
                                    bound_prepub_hash = ""
                                elif len(lines) == 4:
                                    raw_pid, bound_dir_token, bound_root_token, expected_name_hash = (
                                        line.strip() for line in lines
                                    )
                                    invalid_name_hash = not expected_name_hash
                                    bound_prepub_hash = ""
                                else:
                                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                        return
                                    continue
                                if (
                                    invalid_name_hash
                                    or not raw_pid.isascii()
                                    or not raw_pid.isdigit()
                                    or len(raw_pid) > 10
                                    or not (1 <= (pid_val := int(raw_pid)) <= _MAX_OWNER_PID)
                                    or bound_dir_token != entry_pin.physical_id.token()
                                    or bound_root_token != root_pin.physical_id.token()
                                    or expected_name_hash != _entry_name_hash(entry.name)
                                ):
                                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                        return
                                    continue
                                if is_tmp:
                                    try:
                                        prepub_rphys, prepub_bytes = entry_pin.read_regular_child_verified(
                                            ".prepublish", entry / ".prepublish", max_bytes=128
                                        )
                                    except (BrainError, OSError, ValueError):
                                        if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                            return
                                        continue
                                    if (
                                        prepub_rphys != prepub_cid
                                        or not _is_valid_prepub_nonce(prepub_bytes)
                                        or digest_bytes(prepub_bytes) != bound_prepub_hash
                                    ):
                                        if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                            return
                                        continue
                                try:
                                    owned_dead = not (pid_val != os.getpid() and pid_is_alive_os(pid_val))
                                except (OverflowError, ValueError, OSError):
                                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                        return
                                    continue
                            except (UnicodeDecodeError, ValueError):
                                if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                    return
                                continue
                        elif pid_state == "unsafe":
                            if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                                return
                            continue
                        else:
                            continue
                except (BrainError, OSError):
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
                    continue
                if (
                    not owned_dead
                    or entry in _LIVE_O9_STAGE_DIRS
                    or _is_protected_foreign_stage_path_locked(entry, root_pin=root_pin)
                ):
                    continue
                if (
                    not is_valid_non_symlink_dir(entry)
                    or _safe_stat_dir_phys(entry) != entry_phys
                    or not _delete_pinned_stage_dir(entry, entry_phys)
                ):
                    if not _record_foreign_stage_path_locked(entry, root_pin=root_pin):
                        return
    except (BrainError, OSError):
        return


def prune_stale_o9_stage_dirs(stage_root: Path) -> None:
    """Sweep stranded per-resolution ``res-*`` directories whose owner PID is dead or inactive."""
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)


def prepare_exclusive_o9_stage_dir(stage_root: Path) -> Path | None:
    """Create a private per-resolution staging directory inside ``stage_root``."""
    if not _ensure_non_symlink_stage_dir(stage_root):
        return None
    pid = os.getpid()
    tmp_cand = stage_root / f".tmp-{pid}-{secrets.token_hex(6)}"
    cand = stage_root / f"res-{pid}-{secrets.token_hex(6)}"
    with _STAGE_LOCK:
        _prune_stale_o9_stage_dirs_locked(stage_root)
        if _is_protected_foreign_stage_path_locked(tmp_cand) or _is_protected_foreign_stage_path_locked(cand):
            return None
        root_phys = _safe_stat_dir_phys(stage_root)
        if root_phys is None or root_phys.is_link or not root_phys.is_dir:
            return None
        try:
            tmp_cand.mkdir(parents=False, exist_ok=False)
        except OSError:
            return None
        tmp_phys = _safe_stat_dir_phys(tmp_cand)
        if tmp_phys is None or tmp_phys.is_link or not tmp_phys.is_dir or not is_valid_non_symlink_dir(tmp_cand):
            _record_foreign_stage_path_locked(tmp_cand)
            return None
        prepub_nonce = secrets.token_hex(16).encode("ascii")
        prepub_hash = digest_bytes(prepub_nonce)
        replaced = False
        try:
            with open_pinned_scratch_dir(tmp_cand) as tmp_pin:
                if tmp_pin.physical_id != tmp_phys or not tmp_pin.verify_path_matches(tmp_cand):
                    raise OSError("unverified temp stage dir before owner write")
                tmp_pin.create_exclusive_regular_child(
                    ".owner.pid",
                    (
                        f"{pid}\n{tmp_phys.token()}\n{root_phys.token()}\n"
                        f"{_entry_name_hash(tmp_cand.name)}\n{_entry_name_hash(cand.name)}\n"
                        f"{prepub_hash}\n"
                    ).encode(),
                )
                tmp_pin.create_exclusive_regular_child(".prepublish", prepub_nonce)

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
                with open_pinned_scratch_dir(tmp_cand) as prepub_pin:
                    if prepub_pin.physical_id != tmp_phys or not prepub_pin.verify_path_matches(tmp_cand):
                        raise OSError("unverified temp stage dir before prepublish clear")
                    prepub_state, prepub_cid = prepub_pin.inspect_regular_child_identity(
                        ".prepublish", tmp_cand / ".prepublish"
                    )
                    if prepub_state == "missing":
                        pass
                    elif prepub_state == "valid" and prepub_cid is not None:
                        if not prepub_pin.delete_regular_child(".prepublish", expected_physical_id=prepub_cid):
                            raise OSError("failed to clear prepublish marker")
                    else:
                        raise OSError("unsafe prepublish marker")
                return True

            _LIVE_O9_STAGE_DIRS.add(cand)
            _LIVE_O9_STAGE_DIR_IDS[cand] = tmp_phys
            replaced = _replace_with_win32_busy_retry(tmp_cand, cand, before_attempt=_before_stage_dir_replace)
        except BaseException as exc:
            if not replaced:
                _LIVE_O9_STAGE_DIRS.discard(cand)
                _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
                if (
                    is_reparse_or_symlink(tmp_cand)
                    or not is_valid_non_symlink_dir(tmp_cand)
                    or _safe_stat_dir_phys(tmp_cand) != tmp_phys
                    or not _delete_pinned_stage_dir(tmp_cand, tmp_phys)
                ):
                    _record_foreign_stage_path_locked(tmp_cand)
            if isinstance(exc, (BrainError, OSError)):
                return None
            raise
        if not replaced or _safe_stat_dir_phys(cand) != tmp_phys or not is_valid_non_symlink_dir(cand):
            _LIVE_O9_STAGE_DIRS.discard(cand)
            _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
            _record_foreign_stage_path_locked(cand)
            return None
        try:
            with open_pinned_scratch_dir(cand) as cand_pin:
                if cand_pin.physical_id != tmp_phys or not cand_pin.verify_path_matches(cand):
                    raise OSError("unverified published stage dir before marker")
                cand_pin.create_exclusive_regular_child(".published", b"1\n")
        except BaseException as exc:
            _LIVE_O9_STAGE_DIRS.discard(cand)
            _LIVE_O9_STAGE_DIR_IDS.pop(cand, None)
            if (
                is_reparse_or_symlink(cand)
                or not is_valid_non_symlink_dir(cand)
                or _safe_stat_dir_phys(cand) != tmp_phys
                or not _delete_pinned_stage_dir(cand, tmp_phys)
            ):
                _record_foreign_stage_path_locked(cand)
            if isinstance(exc, (BrainError, OSError)):
                return None
            raise
        _PROTECTED_FOREIGN_STAGE_PATHS.discard(_norm_stage_path(cand))
    return cand
