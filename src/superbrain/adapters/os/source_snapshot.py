"""Bounded digest of a git checkout's working-tree content, taken by the capture hook around a command (SP5 step 1).

The digest covers what the files contain: tracked files as they are on disk plus untracked files that are not ignored.
It leaves out HEAD and the index on purpose, so ``git add`` or ``git commit`` between two runs is not a source change.
Anything that cannot be read exactly gives no digest and a static reason, never a partial digest.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from superbrain.core.canonical import digest_bytes

_MAX_LISTING_BYTES = 32 * 1024 * 1024
_MAX_CHANGED_FILES = 2000
_SUBMODULE_MODE = b"160000"


class _Unavailable(Exception):
    """Carries one of the static reasons returned by ``source_snapshot``."""


def _find_git(checkout_root: Path) -> str:
    """``git`` from the absolute PATH entries only: the hook's working directory is the checkout, and a lookup that
    also searches it (``CreateProcess``, ``shutil.which`` on Windows) would run a file the repository ships."""
    name = "git.exe" if sys.platform == "win32" else "git"
    root = os.path.normcase(os.path.realpath(checkout_root))
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        candidate = os.path.realpath(os.path.join(entry, name))
        if os.path.normcase(candidate).startswith(root + os.sep):
            continue
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            # the PATH spelling, not the resolved one: some installs dispatch on the name they were started by
            return os.path.join(entry, name)
    raise _Unavailable("git_unavailable")


def _run_git(
    exe: str, args: list[str], *, cwd: Path, stdin: bytes, deadline_ns: int, monotonic_ns: Callable[[], int]
) -> bytes:
    remaining_s = (deadline_ns - monotonic_ns()) / 1e9
    if remaining_s <= 0:
        raise _Unavailable("timeout")
    # an inherited GIT_DIR or GIT_INDEX_FILE would describe another repository
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        proc = subprocess.run(
            [exe, "-c", "core.fsmonitor=false", *args],
            cwd=cwd,
            env=env,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=remaining_s,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as err:
        raise _Unavailable("timeout") from err
    except OSError as err:
        raise _Unavailable("git_unavailable") from err
    if proc.returncode != 0:
        raise _Unavailable("git_failed")
    return proc.stdout


def _parse_listing(raw: bytes) -> tuple[dict[bytes, bytes], set[bytes]]:
    """``git ls-files -s -t -z`` output as ``(blob id per indexed path, paths whose bytes must be hashed)``."""
    blobs: dict[bytes, bytes] = {}
    changed: set[bytes] = set()
    removed: set[bytes] = set()
    for item in raw.split(b"\0"):
        if not item:
            continue
        tag, _, rest = item.partition(b" ")
        if tag == b"?":
            if rest.endswith(b"/"):
                raise _Unavailable("nested_repository")
            changed.add(rest)
            continue
        info, tab, path = rest.partition(b"\t")
        fields = info.split(b" ")
        if not tab or len(fields) != 3:
            raise _Unavailable("unexpected_listing")
        mode, blob, stage = fields
        if stage != b"0":
            raise _Unavailable("merge_in_progress")
        if tag in (b"H", b"S"):
            blobs[path] = blob
        elif tag == b"R":
            removed.add(path)
        elif tag == b"C":
            if mode == _SUBMODULE_MODE:
                raise _Unavailable("nested_repository")
            changed.add(path)
        else:
            raise _Unavailable("unexpected_listing")
    for path in removed:
        blobs.pop(path, None)
    return blobs, changed - removed


def _link_blob(target: bytes, *, id_len: int) -> bytes:
    algo = hashlib.sha256 if id_len == 64 else hashlib.sha1
    return algo(b"blob %d\0" % len(target) + target, usedforsecurity=False).hexdigest().encode()


def source_snapshot(
    checkout_root: Path, *, deadline_ns: int, monotonic_ns: Callable[[], int] = time.monotonic_ns
) -> tuple[str | None, str | None]:
    """Return ``(digest, None)``, or ``(None, reason)`` when the content cannot be read exactly before the deadline."""
    try:
        exe = _find_git(checkout_root)

        def _git(args: list[str], stdin: bytes = b"") -> bytes:
            return _run_git(exe, args, cwd=checkout_root, stdin=stdin, deadline_ns=deadline_ns,
                            monotonic_ns=monotonic_ns)

        listing = _git(["ls-files", "-c", "-m", "-d", "-o", "--exclude-standard", "-s", "-t", "-z"])
        if len(listing) > _MAX_LISTING_BYTES:
            raise _Unavailable("too_large")
        blobs, changed = _parse_listing(listing)
        if len(changed) > _MAX_CHANGED_FILES:
            raise _Unavailable("too_large")
        id_len = len(next(iter(blobs.values()), b""))
        to_hash: list[bytes] = []
        for path in sorted(changed):
            full = os.path.join(checkout_root, os.fsdecode(path))
            try:
                mode = os.lstat(full).st_mode
                if stat.S_ISLNK(mode):  # ``hash-object`` would follow the link out of the checkout
                    blobs[path] = _link_blob(os.fsencode(os.readlink(full)), id_len=id_len)
                    continue
            except OSError as err:
                raise _Unavailable("changed_while_reading") from err
            if not stat.S_ISREG(mode) or b"\n" in path or b"\r" in path or path.startswith(b'"'):
                raise _Unavailable("unsupported_path")
            to_hash.append(path)
        if to_hash:
            # the same line-ending and clean filters as ``git add``, so committing a file does not change its id
            ids = _git(["hash-object", "--stdin-paths"], b"".join(p + b"\n" for p in to_hash)).split()
            if len(ids) != len(to_hash):
                raise _Unavailable("changed_while_reading")
            blobs.update(zip(to_hash, ids, strict=True))
    except _Unavailable as err:
        return None, str(err)
    return digest_bytes(b"".join(blobs[p] + b" " + p + b"\0" for p in sorted(blobs))), None


__all__ = ["source_snapshot"]
