"""Handle-pinned non-symlink scratch directory operations for O9 subprocess isolation (SP4-0)."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
import threading
from pathlib import Path
from typing import IO, Literal

from superbrain.adapters.harness._scratch_win32 import (
    FILE_ATTRIBUTE_NORMAL,
    NT_ATTR_ACCESS,
    NT_DELETE_ACCESS,
    NT_FILE_CREATE,
    NT_FILE_OPEN,
    NT_FILE_OPEN_IF,
    NT_OPEN_NOFOLLOW_OPTS,
    NT_READ_ATTR_ACCESS,
    NT_STATUS_NO_SUCH,
    NT_TEMP_OPTS,
    NT_TEMP_RW_ACCESS,
    USE_WIN32_HANDLES,
    get_exclusive_create_hooks,
    nt_open_relative,
    verify_posix_dir_fd,
    win_close_handle,
    win_create_exclusive_regular_file,
    win_get_osfhandle,
    win_mark_delete_on_close,
    win_open_osfhandle,
    win_open_pinned_dir_handle,
    win_physical_id_or_raise,
    win_stat_physical_id,
)
from superbrain.adapters.harness._strict_json import strict_json_loads as strict_json_loads
from superbrain.adapters.os.physical_fs import stat_physical_identity
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PhysicalObjectId

_INVALID_SCRATCH_MSG = "scratch_dir must be an existing non-symlink directory"
MAX_REVIEW_OUTPUT_BYTES = 1024 * 1024
_ACTIVE_LOCK_GUARD = threading.Lock()
_ACTIVE_SCRATCH_KEYS: set[tuple[str, str]] = set()
_RUN_LOCK_NAME = ".sp4_scratch_run.lock"


def is_reparse_or_symlink(path: Path) -> bool:
    """Return True if ``path`` itself is a POSIX symlink or Windows symlink/junction reparse point."""
    if path.is_symlink():
        return True
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return isinstance(attrs, int) and bool(reparse_flag and (attrs & reparse_flag))


def is_valid_non_symlink_dir(path: Path) -> bool:
    """Return True iff ``path`` is an existing absolute directory with no symlink/junction components."""
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        return False
    for ancestor in (path, *path.parents):
        if str(ancestor) == ancestor.anchor:
            continue
        if is_reparse_or_symlink(ancestor):
            return False
    return path.is_dir()


def _has_valid_object_id(phys: PhysicalObjectId) -> bool:
    prefix, sep, suffix = phys.object_id.partition(":")
    if not sep or not suffix:
        return False
    if prefix in {"winid", "winidx"}:
        return all(c in "0123456789abcdefABCDEF" for c in suffix) and int(suffix, 16) > 0
    if prefix == "ino":
        return suffix.isdigit() and int(suffix) > 0
    return True


def _valid_lstat_dir(path: Path) -> os.stat_result | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or not isinstance(st.st_ino, int) or st.st_ino <= 0:
        return None
    return st


def _validate_single_child_name(name: str) -> bool:
    return bool(name) and name not in {".", ".."} and "/" not in name and "\\" not in name and "\x00" not in name


class PinnedScratchDir:
    """Handle-pinned dir (Win32 atomic disposition; POSIX 0o700 fstatat/unlinkat, same-UID outside §5.9)."""

    def __init__(
        self, *, resolved_path: Path, physical_id: PhysicalObjectId, initial_stat: os.stat_result,
        win_handle: int | None, posix_fd: int | None,
    ) -> None:
        self.resolved_path = resolved_path
        self.physical_id = physical_id
        self.initial_stat = initial_stat
        self._win_handle = win_handle
        self._posix_fd = posix_fd
        self._lock_key: tuple[str, str] | None = None
        self._win_lock_handle: int | None = None
        self._posix_lock_fd: int | None = None

    def __enter__(self) -> PinnedScratchDir:
        return self

    def __exit__(self, *exc: object) -> None:
        del exc
        self.close()

    def _release_lock_key(self) -> None:
        if (key := self._lock_key) is not None:
            self._lock_key = None
            with _ACTIVE_LOCK_GUARD:
                _ACTIVE_SCRATCH_KEYS.discard(key)

    def acquire_run_lock(self) -> bool:
        """Acquire non-blocking in-process and OS exclusive lock inside pinned scratch dir."""
        if self._lock_key is not None:
            return True
        key = (self.physical_id.volume_id, self.physical_id.object_id)
        with _ACTIVE_LOCK_GUARD:
            if key in _ACTIVE_SCRATCH_KEYS:
                return False
            _ACTIVE_SCRATCH_KEYS.add(key)
        self._lock_key = key
        try:
            if USE_WIN32_HANDLES:
                if self._win_handle is None:
                    self._release_lock_key()
                    return False
                st_code, raw_h = nt_open_relative(
                    self._win_handle, _RUN_LOCK_NAME, desired_access=NT_TEMP_RW_ACCESS,
                    create_disposition=NT_FILE_OPEN_IF, create_options=NT_TEMP_OPTS,
                    file_attributes=FILE_ATTRIBUTE_NORMAL, share_access=0,
                )
                if st_code != 0 or not raw_h:
                    self._release_lock_key()
                    return False
                self._win_lock_handle = raw_h
                return True
            if self._posix_fd is None:
                self._release_lock_key()
                return False
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(_RUN_LOCK_NAME, flags, 0o600, dir_fd=self._posix_fd)
            try:
                import importlib

                fcntl_mod = importlib.import_module("fcntl")
                fcntl_mod.flock(fd, fcntl_mod.LOCK_EX | fcntl_mod.LOCK_NB)
            except OSError:
                os.close(fd)
                self._release_lock_key()
                return False
            self._posix_lock_fd = fd
            return True
        except BaseException:
            self._release_lock_key()
            raise

    def close(self) -> None:
        with contextlib.ExitStack() as stack:
            stack.callback(self._release_lock_key)
            if self._win_handle is not None:
                handle = self._win_handle
                self._win_handle = None
                stack.callback(win_close_handle, handle)
            elif self._posix_fd is not None:
                fd = self._posix_fd
                self._posix_fd = None
                stack.callback(os.close, fd)
            if self._win_lock_handle is not None:
                lh = self._win_lock_handle
                self._win_lock_handle = None
                stack.callback(win_close_handle, lh)
            elif self._posix_lock_fd is not None:
                lfd = self._posix_lock_fd
                self._posix_lock_fd = None
                stack.callback(os.close, lfd)

    def verify_path_matches(self, target_path: Path) -> bool:
        if not is_valid_non_symlink_dir(target_path) or not is_valid_non_symlink_dir(self.resolved_path):
            return False
        try:
            if target_path.resolve(strict=True) != self.resolved_path:
                return False
        except OSError:
            return False
        st_target, st_res = _valid_lstat_dir(target_path), _valid_lstat_dir(self.resolved_path)
        expected_key = (self.initial_stat.st_dev, self.initial_stat.st_ino)
        if (
            st_target is None or st_res is None
            or (st_target.st_dev, st_target.st_ino) != expected_key
            or (st_res.st_dev, st_res.st_ino) != expected_key
        ):
            return False
        try:
            if USE_WIN32_HANDLES:
                phys_target = win_stat_physical_id(target_path)
                phys_res = win_stat_physical_id(self.resolved_path)
            else:
                phys_target = stat_physical_identity(target_path)
                phys_res = stat_physical_identity(self.resolved_path)
        except (BrainError, OSError):
            return False
        return phys_target == self.physical_id and phys_res == self.physical_id

    def delete_regular_child(self, name: str, *, expected_physical_id: PhysicalObjectId | None = None) -> bool:
        """Delete child (Win32 atomic; POSIX fstatat+unlinkat under serialized/0o700 custody, no funlinkat)."""
        if not _validate_single_child_name(name):
            return False
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                return False
            status, child_h = nt_open_relative(
                self._win_handle, name, desired_access=NT_DELETE_ACCESS,
                create_disposition=NT_FILE_OPEN, create_options=NT_OPEN_NOFOLLOW_OPTS,
            )
            if status in NT_STATUS_NO_SUCH:
                return expected_physical_id is None
            if status != 0 or not child_h:
                return False
            try:
                cid = win_physical_id_or_raise(child_h, self.resolved_path / name)
                if cid.is_link or cid.is_dir or (expected_physical_id is not None and cid != expected_physical_id):
                    return False
                return win_mark_delete_on_close(child_h)
            except (BrainError, OSError):
                return False
            finally:
                win_close_handle(child_h)
        if self._posix_fd is None or not verify_posix_dir_fd(self._posix_fd, self.initial_stat):
            return False
        try:
            st = os.stat(name, dir_fd=self._posix_fd, follow_symlinks=False)
        except FileNotFoundError:
            return expected_physical_id is None
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode) or stat.S_ISDIR(st.st_mode):
            return False
        if expected_physical_id is not None:
            cid = PhysicalObjectId(f"dev:{st.st_dev}", f"ino:{st.st_ino}", False, False)
            if cid != expected_physical_id:
                return False
        try:
            os.unlink(name, dir_fd=self._posix_fd)
            return True
        except OSError:
            return False

    def _kernel_child_identity(
        self, name: str, child_path: Path | None
    ) -> tuple[Literal["missing", "valid", "unsafe"], PhysicalObjectId | None]:
        if not _validate_single_child_name(name):
            return "unsafe", None
        check_path = child_path if child_path is not None else (self.resolved_path / name)
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                return "unsafe", None
            status, child_h = nt_open_relative(
                self._win_handle, name, desired_access=NT_ATTR_ACCESS,
                create_disposition=NT_FILE_OPEN, create_options=NT_OPEN_NOFOLLOW_OPTS,
            )
            if status in NT_STATUS_NO_SUCH:
                return "missing", None
            if status != 0 or not child_h:
                return "unsafe", None
            try:
                cid = win_physical_id_or_raise(child_h, check_path)
                if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
                    return "unsafe", None
                if child_path is not None and (
                    win_stat_physical_id(child_path) != cid
                    or child_path.resolve(strict=True) != self.resolved_path / name
                ):
                    return "unsafe", None
                return "valid", cid
            except (BrainError, OSError):
                return "unsafe", None
            finally:
                win_close_handle(child_h)
        if self._posix_fd is None:
            return "unsafe", None
        try:
            st_rel = os.stat(name, dir_fd=self._posix_fd, follow_symlinks=False)
        except FileNotFoundError:
            return "missing", None
        except OSError:
            return "unsafe", None
        if stat.S_ISLNK(st_rel.st_mode) or not stat.S_ISREG(st_rel.st_mode) or st_rel.st_ino <= 0:
            return "unsafe", None
        if child_path is not None:
            try:
                st_path = child_path.lstat()
                if (st_path.st_dev, st_path.st_ino) != (st_rel.st_dev, st_rel.st_ino) or (
                    child_path.resolve(strict=True) != self.resolved_path / name
                ):
                    return "unsafe", None
            except OSError:
                return "unsafe", None
        return "valid", PhysicalObjectId(f"dev:{st_rel.st_dev}", f"ino:{st_rel.st_ino}", False, False)

    def inspect_regular_child_identity(
        self, name: str, child_path: Path
    ) -> tuple[Literal["missing", "valid", "unsafe"], PhysicalObjectId | None]:
        """Inspect child regular non-symlink status and return ``(state, physical_id)``."""
        if not self.verify_path_matches(child_path.parent) or is_reparse_or_symlink(child_path):
            return "unsafe", None
        return self._kernel_child_identity(name, child_path)

    def purge_regular_child(self, name: str) -> Literal["missing", "deleted", "unsafe"]:
        """Inspect and unlink child (Win32 atomic; POSIX fstatat+unlinkat under serialized/0o700 custody)."""
        state, cid = self._kernel_child_identity(name, None)
        if state != "valid" or cid is None:
            return "missing" if state == "missing" else "unsafe"
        return "deleted" if self.delete_regular_child(name, expected_physical_id=cid) else "unsafe"

    def inspect_regular_child(self, name: str, child_path: Path) -> Literal["missing", "valid", "unsafe"]:
        return self.inspect_regular_child_identity(name, child_path)[0]

    def delete_empty_pinned_dir(self, dir_path: Path, *, expected_physical_id: PhysicalObjectId) -> bool:
        """Delete pinned empty dir via kernel handle (Win32) or verified fd check (POSIX)."""
        if self.physical_id != expected_physical_id or not self.verify_path_matches(dir_path):
            return False
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                return False
            try:
                return (
                    win_physical_id_or_raise(self._win_handle, dir_path) == expected_physical_id
                    and win_mark_delete_on_close(self._win_handle)
                )
            except (BrainError, OSError):
                return False
        if self._posix_fd is None:
            return False
        try:
            fst = os.fstat(self._posix_fd)
            if (fst.st_dev, fst.st_ino) != (self.initial_stat.st_dev, self.initial_stat.st_ino):
                return False
            dir_path.rmdir()
            return True
        except OSError:
            return False

    def read_regular_child_verified(
        self,
        name: str,
        child_path: Path,
        *,
        max_bytes: int = MAX_REVIEW_OUTPUT_BYTES,
    ) -> tuple[PhysicalObjectId, bytes]:
        """Verify regular child inside pinned dir handle and read bounded exact bytes without path rebind."""
        if isinstance(max_bytes, bool) or max_bytes < 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid max_bytes limit")
        if (
            not _validate_single_child_name(name) or not self.verify_path_matches(child_path.parent)
            or is_reparse_or_symlink(child_path)
        ):
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output path unsafe")
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            status, child_h = nt_open_relative(
                self._win_handle, name, desired_access=NT_READ_ATTR_ACCESS,
                create_disposition=NT_FILE_OPEN, create_options=NT_OPEN_NOFOLLOW_OPTS, share_access=0x1,
            )
            if status != 0 or not child_h:
                raise BrainError(ErrorCode.INVALID_INPUT, "verified output missing or unreadable")
            fd: int | None = None
            try:
                cid = win_physical_id_or_raise(child_h, child_path)
                if (
                    cid.is_link or cid.is_dir or not _has_valid_object_id(cid)
                    or win_stat_physical_id(child_path) != cid
                    or child_path.resolve(strict=True) != self.resolved_path / name
                ):
                    raise BrainError(ErrorCode.INVALID_INPUT, "verified output physical identity mismatch")
                fd = win_open_osfhandle(child_h, os.O_RDONLY | getattr(os, "O_BINARY", 0))
            except BaseException:
                if fd is None:
                    win_close_handle(child_h)
                raise
            with os.fdopen(fd, "rb") as fh:
                st_win = os.fstat(fh.fileno())
                if st_win.st_size > max_bytes or len(data := fh.read(max_bytes + 1)) > max_bytes:
                    raise BrainError(ErrorCode.INVALID_INPUT, "verified output exceeds maximum size limit")
                return cid, data
        if self._posix_fd is None:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            rel_fd = os.open(name, flags, dir_fd=self._posix_fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "verified output missing or unreadable") from exc
        with os.fdopen(rel_fd, "rb") as fh:
            fst = os.fstat(fh.fileno())
            if stat.S_ISLNK(fst.st_mode) or not stat.S_ISREG(fst.st_mode) or fst.st_ino <= 0:
                raise BrainError(ErrorCode.INVALID_INPUT, "verified output must be regular non-symlink file")
            if fst.st_size > max_bytes:
                raise BrainError(ErrorCode.INVALID_INPUT, "verified output exceeds maximum size limit")
            cid = PhysicalObjectId(f"dev:{fst.st_dev}", f"ino:{fst.st_ino}", False, False)
            st_p = child_path.lstat()
            if (
                (st_p.st_dev, st_p.st_ino) != (fst.st_dev, fst.st_ino)
                or child_path.resolve(strict=True) != self.resolved_path / name
            ):
                raise BrainError(ErrorCode.INVALID_INPUT, "verified output physical identity mismatch")
            if len(data := fh.read(max_bytes + 1)) > max_bytes:
                raise BrainError(ErrorCode.INVALID_INPUT, "verified output exceeds maximum size limit")
            return cid, data

    def create_delete_on_close_binary_file(self) -> IO[bytes]:
        name = f".sp4_stdin_{secrets.token_hex(8)}.tmp"
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            status, raw_h = nt_open_relative(
                self._win_handle, name, desired_access=NT_TEMP_RW_ACCESS,
                create_disposition=NT_FILE_CREATE, create_options=NT_TEMP_OPTS, file_attributes=FILE_ATTRIBUTE_NORMAL,
            )
            if status != 0 or not raw_h:
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            try:
                fd = win_open_osfhandle(raw_h, os.O_RDWR | getattr(os, "O_BINARY", 0))
            except OSError as exc:
                win_close_handle(raw_h)
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
            try:
                return os.fdopen(fd, "w+b")
            except OSError as exc:
                os.close(fd)
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
        if self._posix_fd is None:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(name, flags, 0o600, dir_fd=self._posix_fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
        try:
            os.unlink(name, dir_fd=self._posix_fd)
            return os.fdopen(fd, "w+b")
        except OSError as exc:
            os.close(fd)
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc

    def create_exclusive_regular_child(self, name: str, payload: bytes) -> tuple[Path, PhysicalObjectId]:
        """Create child (Win32 disposition; POSIX 0o700 dir_fd + open-fd pin + unlinkat, cross-UID §5.9)."""
        if not _validate_single_child_name(name) or not self.verify_path_matches(self.resolved_path):
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        child_path = self.resolved_path / name
        if USE_WIN32_HANDLES:
            if self._win_handle is None:
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
            return child_path, win_create_exclusive_regular_file(self._win_handle, child_path, name, payload)
        if self._posix_fd is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(name, flags, 0o600, dir_fd=self._posix_fd)
        except OSError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
        eff_created, eff_deleted, _ = get_exclusive_create_hooks()
        created_cid: PhysicalObjectId | None = None
        created_reported = fd_closed = close_attempted = False
        try:
            created_cid = physical_id_from_open_fd(fd, child_path)
            if eff_created is not None:
                created_reported = True
                eff_created(created_cid)
            view, written = memoryview(payload), 0
            while written < len(view):
                n = os.write(fd, view[written:])
                if n <= 0:
                    raise OSError("short os.write")
                written += n
            close_attempted = True
            os.close(fd)
            fd_closed = True
            return child_path, created_cid
        except BaseException as exc:
            fd_open = False
            if not fd_closed and not close_attempted:
                try:
                    fst = os.fstat(fd)
                    if not stat.S_ISLNK(fst.st_mode) and stat.S_ISREG(fst.st_mode) and fst.st_ino > 0:
                        obs_cid = PhysicalObjectId(f"dev:{fst.st_dev}", f"ino:{fst.st_ino}", False, False)
                        if created_cid is None:
                            created_cid = obs_cid
                            fd_open = True
                        elif obs_cid == created_cid:
                            fd_open = True
                except OSError:
                    fd_open = False
            deleted = False
            try:
                if created_cid is not None:
                    with contextlib.suppress(BrainError, OSError):
                        deleted = bool(self.delete_regular_child(name, expected_physical_id=created_cid))
            finally:
                if fd_open:
                    with contextlib.suppress(OSError):
                        os.close(fd)
            if deleted:
                if created_reported and eff_deleted is not None:
                    eff_deleted()
            elif not created_reported and created_cid is not None and eff_created is not None:
                eff_created(created_cid)
            if isinstance(exc, (OSError, BrainError)):
                raise BrainError(ErrorCode.INVALID_INPUT, "pinned_config_drifted") from exc
            raise


def _finalize_pinned_scratch_dir(
    path: Path, res: Path, phys: PhysicalObjectId, st0: os.stat_result,
    *, win_handle: int | None = None, posix_fd: int | None = None,
) -> PinnedScratchDir:
    pin = PinnedScratchDir(
        resolved_path=res, physical_id=phys, initial_stat=st0, win_handle=win_handle, posix_fd=posix_fd
    )
    if not pin.verify_path_matches(path):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
    return pin


def open_pinned_scratch_dir(path: Path, *, allow_owner_delete: bool = False) -> PinnedScratchDir:
    """Validate and open a handle-pinned non-symlink ``PinnedScratchDir`` for ``path``."""
    if not isinstance(path, Path) or not is_valid_non_symlink_dir(path):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
    initial_stat, target_stat = _valid_lstat_dir(resolved), _valid_lstat_dir(path)
    if (
        not is_valid_non_symlink_dir(resolved) or initial_stat is None or target_stat is None
        or (target_stat.st_dev, target_stat.st_ino) != (initial_stat.st_dev, initial_stat.st_ino)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
    if USE_WIN32_HANDLES:
        win_handle = win_open_pinned_dir_handle(resolved, allow_owner_delete=allow_owner_delete)
        try:
            phys = win_physical_id_or_raise(win_handle, resolved)
            if phys.is_link or not phys.is_dir or not _has_valid_object_id(phys):
                raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
            return _finalize_pinned_scratch_dir(path, resolved, phys, initial_stat, win_handle=win_handle)
        except BaseException:
            win_close_handle(win_handle)
            raise
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        posix_fd = os.open(resolved, flags)
    except OSError as exc:
        raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG) from exc
    try:
        fst = os.fstat(posix_fd)
        if stat.S_ISLNK(fst.st_mode) or not stat.S_ISDIR(fst.st_mode) or fst.st_ino <= 0:
            raise BrainError(ErrorCode.INVALID_INPUT, _INVALID_SCRATCH_MSG)
        return _finalize_pinned_scratch_dir(
            path, resolved, PhysicalObjectId(f"dev:{fst.st_dev}", f"ino:{fst.st_ino}", False, True),
            initial_stat, posix_fd=posix_fd,
        )
    except BaseException:
        os.close(posix_fd)
        raise


def physical_id_from_open_fd(fd: int, path: Path) -> PhysicalObjectId:
    """Return verified non-link, non-dir ``PhysicalObjectId`` directly from an open file descriptor."""
    if USE_WIN32_HANDLES:
        cid = win_physical_id_or_raise(win_get_osfhandle(fd), path)
        if cid.is_link or cid.is_dir or not _has_valid_object_id(cid):
            raise BrainError(ErrorCode.INVALID_INPUT, "open file handle identity invalid")
        return cid
    fst = os.fstat(fd)
    if stat.S_ISLNK(fst.st_mode) or not stat.S_ISREG(fst.st_mode) or fst.st_ino <= 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "open file handle is not regular file")
    return PhysicalObjectId(f"dev:{fst.st_dev}", f"ino:{fst.st_ino}", False, False)

