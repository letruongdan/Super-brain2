"""Content-addressed, write-once O9 review config files under ``<data_root>/review_run/o9_config/``.

Safety boundary (design 2026-12-19): the directory lives in the verified, owner-only data root, so a process of the
same user is trusted like the daemon. Two invariants hold on every path: a path handed to the host always carries
exactly the derived bytes (checked before use), and only our own names in this directory are ever deleted.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import threading
import uuid
from pathlib import Path

from superbrain.adapters.harness._common import _MAX_TEXT_FILE_BYTES
from superbrain.adapters.harness._profile_config_checks import resolve_pinned_file_and_bytes
from superbrain.adapters.harness._scratch_pin import is_valid_non_symlink_dir
from superbrain.adapters.os.host_probe import pid_confirmed_dead_os
from superbrain.core.errors import BrainError

O9_CONFIG_DIR_NAME = "o9_config"
_FINAL_RE = re.compile(r"[0-9a-f]{64}\.json")
_TEMP_RE = re.compile(r"\.tmp-([0-9]+)-[0-9a-f]+\.json")
_TEMP_FLAGS = (
    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    | getattr(os, "O_CLOEXEC", 0)
)
_SWEPT: set[str] = set()
_KEPT: dict[str, set[str]] = {}
# One lock for every store operation in this process: a reader (verify, sweep) holding the published file without
# delete sharing between another thread's link and temp unlink would otherwise strand that temp (Windows).
_STORE_LOCK = threading.Lock()


def o9_config_name(payload: bytes) -> str:
    """Return the content-addressed file name for ``payload``."""
    return hashlib.sha256(payload).hexdigest() + ".json"


def prepare_o9_config_dir(review_run_root: Path) -> Path | None:
    """Create (if needed) and return ``review_run_root/o9_config``; ``None`` if either is not a plain directory."""
    if not is_valid_non_symlink_dir(review_run_root):
        return None
    config_dir = review_run_root / O9_CONFIG_DIR_NAME
    try:
        created = not os.path.lexists(config_dir)
        config_dir.mkdir(parents=False, exist_ok=True)
        if created:
            os.chmod(config_dir, 0o700)  # POSIX private mode; on Windows only the read-only bit applies (no-op)
    except OSError:
        return None
    return config_dir if is_valid_non_symlink_dir(config_dir) else None


def verify_o9_config_file(target: Path, expected_payload: bytes) -> bool:
    """Return True iff ``target`` is a plain regular file whose bytes equal ``expected_payload``."""
    with _STORE_LOCK:
        return _verify_locked(target, expected_payload)


def _verify_locked(target: Path, expected_payload: bytes) -> bool:
    """Body of :func:`verify_o9_config_file`; the caller holds ``_STORE_LOCK``."""
    if len(expected_payload) > _MAX_TEXT_FILE_BYTES:
        return False
    try:
        _, data = resolve_pinned_file_and_bytes(
            target, error_msg="invalid o9 config file", max_bytes=_MAX_TEXT_FILE_BYTES
        )
    except (BrainError, OSError):
        return False
    return data == expected_payload


def _fsync_dir(config_dir: Path) -> None:
    try:  # POSIX durability of the new link; Windows cannot open a directory this way (skipped)
        fd = os.open(config_dir, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _unlink_quietly(path: Path) -> bool:
    try:
        os.unlink(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def ensure_o9_config_file(config_dir: Path, payload: bytes) -> Path | None:
    """Return the verified content-addressed file for ``payload``, writing it once; ``None`` means fail closed."""
    with _STORE_LOCK:
        result = _ensure_locked(config_dir, payload)
        if result is None or _kept_locked(config_dir, frozenset({result.name})) is None:
            return None  # a returned path must be protected from later sweeps; unprotectable means fail closed
        return result


def _ensure_locked(config_dir: Path, payload: bytes) -> Path | None:
    if len(payload) > _MAX_TEXT_FILE_BYTES:
        return None
    target = config_dir / o9_config_name(payload)
    if os.path.lexists(target):
        return target if _verify_locked(target, payload) else None
    tmp = config_dir / f".tmp-{os.getpid()}-{uuid.uuid4().hex}.json"
    try:
        fd = os.open(tmp, _TEMP_FLAGS, 0o600)
    except OSError:
        return None
    try:
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.link(tmp, target)  # no-overwrite publish on NTFS and POSIX
        except FileExistsError:
            pass  # another writer won the race; verified below
        else:
            _fsync_dir(config_dir)
    except OSError:
        _unlink_quietly(tmp)
        return None
    _unlink_quietly(tmp)
    return target if _verify_locked(target, payload) else None


def _plain_regular_size(path: Path) -> int | None:
    """Size of a plain regular non-reparse file; ``None`` if it is gone or confirmed to be anything else.

    Raises ``OSError`` when its metadata cannot be read (inconclusive: the caller keeps it and retries later).
    """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    reparse = int(getattr(st, "st_file_attributes", 0)) & int(getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    if not stat.S_ISREG(st.st_mode) or reparse:
        return None
    return st.st_size


def _digest_confirmed_corrupt(path: Path, size: int) -> bool | None:
    """True only on proof the file is not what its name says; ``None`` when it cannot be read (inconclusive)."""
    if size > _MAX_TEXT_FILE_BYTES:
        return True  # we never write a payload over the limit, so this is not one of ours as named
    try:
        _, data = resolve_pinned_file_and_bytes(
            path, error_msg="invalid o9 config file", max_bytes=_MAX_TEXT_FILE_BYTES
        )
    except (BrainError, OSError):
        return None
    return o9_config_name(data) != path.name


def _temp_writer_confirmed_dead(pid_text: str) -> bool:
    """True only when the writer pid is another process the OS confirms is gone; our own temps are never removed."""
    try:
        return pid_confirmed_dead_os(int(pid_text))
    except (OverflowError, ValueError, OSError):
        return False


def _dir_identity(config_dir: Path) -> str | None:
    """Physical identity of the directory (same for every spelling of it), or ``None`` if it cannot be established."""
    try:
        st = os.stat(config_dir)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode) or not st.st_ino:
        return None
    return f"{st.st_dev}:{st.st_ino}"


def _kept_locked(config_dir: Path, keep_names: frozenset[str]) -> tuple[str, frozenset[str]] | None:
    """Record ``keep_names`` for the physical directory; return its key and every name requested there, or ``None``."""
    key = _dir_identity(config_dir)
    if key is None:
        return None
    kept = _KEPT.setdefault(key, set())
    kept.update(keep_names)  # every digest this process has used stays protected from its own later sweeps
    return key, frozenset(kept)


def sweep_o9_config_dir(config_dir: Path, keep_names: frozenset[str]) -> bool:
    """Sweep now (no latch) under the store lock, keeping ``keep_names`` and every name requested here before."""
    with _STORE_LOCK:
        recorded = _kept_locked(config_dir, keep_names)
        return recorded is not None and _sweep_locked(config_dir, recorded[1])  # unknown identity: delete nothing


def _sweep_locked(config_dir: Path, keep_names: frozenset[str]) -> bool:
    """Remove dead writers' temp files, stale digests and confirmed-corrupt kept digests; leave every other entry.

    Deletion needs positive evidence; anything inconclusive is kept. Returns False if the directory could not be
    listed, a kept digest could not be checked, or an intended removal failed (the caller may retry).
    """
    try:
        names = os.listdir(config_dir)
    except OSError:
        return False
    ok = True
    for name in names:
        path = config_dir / name
        temp = _TEMP_RE.fullmatch(name)
        final = _FINAL_RE.fullmatch(name)
        try:
            size = _plain_regular_size(path) if (temp or final) else None
        except OSError:
            ok = False
            continue
        if size is None:
            doomed = False
        elif temp:
            doomed = _temp_writer_confirmed_dead(temp.group(1))
        elif name not in keep_names:
            doomed = True
        else:
            verdict = _digest_confirmed_corrupt(path, size)
            ok = ok and verdict is not None
            doomed = verdict is True
        if doomed and not _unlink_quietly(path):
            ok = False
    return ok


def sweep_o9_config_dir_once(config_dir: Path, keep_names: frozenset[str]) -> None:
    """Run :func:`sweep_o9_config_dir` once per physical directory per process; a failed sweep runs again later."""
    with _STORE_LOCK:
        recorded = _kept_locked(config_dir, keep_names)
        if recorded is None:
            return  # unknown identity: delete nothing, latch untouched
        key, kept = recorded
        if key not in _SWEPT and _sweep_locked(config_dir, kept):
            _SWEPT.add(key)
