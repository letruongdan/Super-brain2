"""Which stored files a bounded ``brain doctor`` scan reads, and with which it starts."""

from __future__ import annotations

import os
import random
import re
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import TypeVar

from superbrain.core._fs_walk import stat_reparse_or_link
from superbrain.core.errors import describe_exception

_T = TypeVar("_T")
_SHARD_RE = re.compile(r"^[0-9a-f]{2}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def from_a_new_place(items: Sequence[_T]) -> list[_T]:
    """All items, from a random one on: a scan that stops early then reads other files than the last one did."""
    start = random.randrange(len(items)) if items else 0
    return [*items[start:], *items[:start]]


def real_stat(entry: Path | os.DirEntry[str], unread: list[str]) -> os.stat_result | None:
    """None for a link, for what is gone, and for what cannot be looked at, which alone is added to ``unread``."""
    try:
        found = os.lstat(entry)
        if not stat_reparse_or_link(found) and not isinstance(entry, Path):
            found = entry.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        unread.append(f"{entry.name}: {describe_exception(exc)}")
        return None
    return None if stat_reparse_or_link(found) else found


def entries_of(folder: Path, unread: list[str]) -> list[os.DirEntry[str]]:
    try:
        return sorted(os.scandir(folder), key=lambda e: e.name)
    except FileNotFoundError:
        return []
    except OSError as exc:
        unread.append(f"{folder.name}: {describe_exception(exc)}")
        return []


def collect_cas_digests(cas_dir: Path, unread: list[str]) -> list[tuple[str, Path, int]]:
    """Every stored file, and in ``unread`` what could not be looked at: that is no damage, and not clean either."""
    items: list[tuple[str, Path, int]] = []
    if real_stat(cas_dir, unread) is None:
        return items
    for shard in entries_of(cas_dir, unread):
        if _SHARD_RE.fullmatch(shard.name) is None:
            continue
        est = real_stat(shard, unread)
        if est is None or not stat.S_ISDIR(est.st_mode):
            continue
        for blob in entries_of(Path(shard.path), unread):
            bst = real_stat(blob, unread) if _HEX64_RE.fullmatch(blob.name) else None
            if bst is not None and stat.S_ISREG(bst.st_mode):
                items.append((f"sha256:{blob.name}", Path(blob.path), int(bst.st_size)))
    items.sort(key=lambda t: t[0])
    return items


__all__ = ["collect_cas_digests", "entries_of", "from_a_new_place", "real_stat"]
