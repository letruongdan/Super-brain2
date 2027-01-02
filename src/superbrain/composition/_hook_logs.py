"""The failure logs of the capture hooks: what they say about the last day, and removing the old ones (spec 5.6, 7.1).

A hook writes one file a day for each connected checkout (``ports.hook_logs.daily_hook_log``), so a file that is some
days old is never written again and can be deleted whole: nothing has to be moved aside while a hook writes.
"""

from __future__ import annotations

import os
import re
import stat
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode, describe_exception
from superbrain.core.hook_session import HOOK_HARNESSES
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.hook_logs import CAPTURE_LOG_DIR, MAX_HOOK_LOG_BYTES
from superbrain.storage._outbox_io import entry_is_link, reject_links_upward

__all__ = ["HOOK_LOG_KEEP", "HookErrorStatus", "delete_old_hook_logs", "probe_hook_errors_readonly"]

HOOK_LOG_KEEP = timedelta(days=28)
"""Counted from a file's last line; with the day it covers and the daily clean-up no line stays longer than 30 days."""
_WINDOW = timedelta(hours=24)
_HARNESS = "|".join(re.escape(name) for name in sorted(HOOK_HARNESSES))
# the undated name is the one file that hooks wrote before 2027-01
_NAME_RE = re.compile(rf"(?:{_HARNESS})-[0-9a-f]{{12}}(?:\.\d{{4}}-\d{{2}}-\d{{2}})?\.log")
# ``hook_adapter`` says that the host sent something the brain does not collect: that is not a failure.
_LINE_RE = re.compile(rb"^phase=(?!hook_adapter )[a-z_]{1,32} error\.code=([a-z_]{1,64}) time=(\S{1,32})", re.M)


@dataclass(frozen=True)
class HookErrorStatus:
    """Failures the hooks wrote down in the last 24 hours, by stable code."""

    codes: tuple[tuple[str, int], ...] = ()
    last_at: str | None = None
    errors: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, JsonValue]:
        return {"codes": dict(self.codes), "last_at": self.last_at, "errors": list(self.errors)}


def _log_files(config_dir: Path) -> list[tuple[Path, os.stat_result]]:
    """Every log a hook of a connected checkout wrote; files with another name are not the brain's."""
    folder = config_dir / CAPTURE_LOG_DIR
    reject_links_upward(folder)
    found: list[tuple[Path, os.stat_result]] = []
    try:
        entries = os.scandir(folder)
    except FileNotFoundError:
        return found
    with entries:
        for entry in entries:
            if _NAME_RE.fullmatch(entry.name) is None:
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except FileNotFoundError:  # cleared since the folder was listed
                continue
            if entry_is_link(entry) or not stat.S_ISREG(st.st_mode):
                raise BrainError(ErrorCode.UNSAFE_PATH, "a hook log is not a regular file")
            found.append((Path(entry.path), st))
    return found


def _tail(path: Path) -> bytes:
    with open(path, "rb") as fh:
        fh.seek(max(0, os.fstat(fh.fileno()).st_size - MAX_HOOK_LOG_BYTES))
        return fh.read(MAX_HOOK_LOG_BYTES)


def probe_hook_errors_readonly(config_dir: Path | None, now: datetime) -> HookErrorStatus:
    if config_dir is None:
        return HookErrorStatus()
    since = now - _WINDOW
    codes: Counter[str] = Counter()
    last: str | None = None
    try:
        for path, st in _log_files(config_dir):
            if st.st_mtime < since.timestamp():
                continue
            for code, when in _LINE_RE.findall(_tail(path)):
                stamp = when.decode("ascii", "replace")
                try:
                    if datetime.fromisoformat(stamp) < since:
                        continue
                except (TypeError, ValueError):  # not a line of the hook
                    continue
                codes[code.decode("ascii")] += 1
                last = stamp if last is None else max(last, stamp)
    except (BrainError, OSError) as exc:
        return HookErrorStatus(tuple(sorted(codes.items())), last, (f"hook log error: {describe_exception(exc)}",))
    return HookErrorStatus(tuple(sorted(codes.items())), last)


def delete_old_hook_logs(config_dir: Path | None, now: datetime) -> None:
    """Delete the logs whose last line is older than ``HOOK_LOG_KEEP``; what cannot be deleted is tried next time."""
    if config_dir is None:
        return
    cutoff = (now - HOOK_LOG_KEEP).timestamp()
    try:
        for path, st in _log_files(config_dir):
            if st.st_mtime < cutoff:
                path.unlink(missing_ok=True)
    except (BrainError, OSError):
        log_failure("hook_log_cleanup")
