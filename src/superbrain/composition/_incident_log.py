"""The daemon's ``logs/brain.log``: one JSON object per line, written off the threads that serve requests (spec 13).

Records are formatted where they happen and queued; one writer thread appends them to the file and another copies
warnings and errors to the console, so neither can hold up the other. A full queue, a failing disk or a log that cannot
be rotated loses records, counts them and says so on the next line that is written. It never blocks or fails the daemon.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from superbrain.adapters.os.physical_fs import atomic_append_no_follow
from superbrain.application._log_rotate import RotationStopped, rotate_logs
from superbrain.composition._line_drain import LineDrain
from superbrain.composition._stderr_incidents import (
    ConsoleHandler,
    console_drain,
    record_failure,
    record_message,
    record_timestamp,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import (
    PACKAGE_LOGGER,
    code_location,
    current_scope,
    describe_failure,
    log_failure,
)
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters
from superbrain.storage._outbox_io import ensure_secure_regular_file_atomic

__all__ = ["IncidentLog"]

LOG_NAME = "brain.log"
MAX_ACTIVE_LOG_BYTES = 4 * 1024 * 1024
"""Above the 1 MiB at which an owner may ask doctor to rotate, so the two never compete for the same file. Appending
stops at twice this size, which is also as much of a log as doctor's privacy rescan reads."""
ACTIVE_LOG_AGE_S = 5 * 24 * 3600
ROTATED_LOG_KEEP_S = 25 * 24 * 3600
"""Together the 30 days of spec 5.6: a rotated file is dated by its last line."""
MAX_ROTATED_LOGS = 20
_ROTATED_RE = re.compile(r"^brain\.log\.([1-9][0-9]*)$")
_FIRST_TIME_RE = re.compile(rb'\{"time": "([0-9T:.-]{23})Z"')
_QUEUE_RECORDS = 4096
_CLOSE_WAIT_S = 1.0
_QUIESCE_WAIT_S = 5.0
_RETRY_S = 60.0
_IDLE_S = 3600.0
_CLOCK_SLACK_S = 3600.0
_LOGGER = logging.getLogger(__name__)


def _encode(record: logging.LogRecord) -> bytes:
    line: dict[str, JsonValue] = {
        "time": record_timestamp(record),
        "level": record.levelname,
        "message": record_message(record),
        "logger": record.name,
        "pid": record.process,
        "thread": record.threadName,
        **current_scope(),
    }
    failure = record_failure(record)
    if failure is not None:
        line["failure"] = describe_failure(failure)
    line["logged_from"] = code_location(3)
    return json.dumps(line, ensure_ascii=True).encode("ascii") + b"\n"


class _QueueHandler(logging.Handler):
    def __init__(self, drain: LineDrain) -> None:
        super().__init__(level=logging.INFO)
        self._drain = drain

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._drain.offer(_encode(record))
        except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record
            self._drain.count_lost(1)


class IncidentLog:
    """Collects the package's records while the daemon runs; ``bind`` starts writing them to a data root.

    Until ``bind``, records wait in memory and reach only the console: a daemon that was refused its data root must
    not write into it.
    """

    def __init__(self, os_: OsAdapters, *, max_bytes: int = MAX_ACTIVE_LOG_BYTES) -> None:
        self._os = os_
        self._max_bytes = max_bytes
        self._file = LineDrain(
            "superbrain-incident-log", self._append, max_records=_QUEUE_RECORDS, idle_s=_IDLE_S, on_idle=self._maintain,
        )
        self._console = console_drain()
        self._io_lock = threading.Lock()
        self._path: Path | None = None
        self._holds_lease: Callable[[], bool] = lambda: False
        self._active_since = time.time()
        self._next_rotation = 0.0
        self._handlers: tuple[logging.Handler, ...] = (_QueueHandler(self._file), ConsoleHandler(self._console))
        self._saved_level = logging.NOTSET
        self._saved_thread_hook = threading.excepthook
        self._saved_unraisable_hook = sys.unraisablehook

    # -- collecting ---------------------------------------------------------------------------------------------

    def __enter__(self) -> IncidentLog:
        logger = logging.getLogger(PACKAGE_LOGGER)
        self._saved_level = logger.level
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)
        self._console.start()
        for handler in self._handlers:
            logger.addHandler(handler)
        self._saved_thread_hook, threading.excepthook = threading.excepthook, self._on_thread_exception
        self._saved_unraisable_hook, sys.unraisablehook = sys.unraisablehook, self._on_unraisable
        return self

    def __exit__(
        self, _kind: type[BaseException] | None, error: BaseException | None, _tb: TracebackType | None
    ) -> None:
        if error is not None:
            # A typed refusal is this caller's to report; anything else has no other reporter.
            level = logging.INFO if isinstance(error, BrainError) else logging.ERROR
            _LOGGER.log(level, "daemon stopped by an error", extra={"failure": error})
        else:
            _LOGGER.info("daemon stopped")
        if threading.excepthook == self._on_thread_exception:
            threading.excepthook = self._saved_thread_hook
        if sys.unraisablehook == self._on_unraisable:
            sys.unraisablehook = self._saved_unraisable_hook
        logger = logging.getLogger(PACKAGE_LOGGER)
        for handler in self._handlers:
            logger.removeHandler(handler)
        logger.setLevel(self._saved_level)
        deadline = time.monotonic() + _CLOSE_WAIT_S
        for drain in (self._file, self._console):
            drain.close()
        for drain in (self._file, self._console):
            drain.join(deadline - time.monotonic())

    def _on_thread_exception(self, args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None and not isinstance(args.exc_value, SystemExit):
            _LOGGER.error("uncaught exception in a thread", extra={"failure": args.exc_value})
        # The interpreter's own hook would print the exception text this log leaves out.
        if self._saved_thread_hook is not threading.__excepthook__:
            self._saved_thread_hook(args)

    def _on_unraisable(self, args: Any) -> None:
        if isinstance(args.exc_value, BaseException):
            _LOGGER.error("exception that could not be raised", extra={"failure": args.exc_value})
        if self._saved_unraisable_hook is not sys.__unraisablehook__:
            self._saved_unraisable_hook(args)

    # -- writing ------------------------------------------------------------------------------------------------

    def bind(self, logs_dir: Path, *, writer_epoch: int, holds_lease: Callable[[], bool]) -> None:
        """Start appending to ``logs_dir``, which the caller has just verified and holds the writer lease for.

        Files are rotated and deleted only while ``holds_lease``; the last lines of a stopping daemon are appended.
        """
        self._path = logs_dir / LOG_NAME
        self._holds_lease = holds_lease
        self._active_since = self._first_record_time()
        _LOGGER.info(
            "daemon ready (writer_epoch=%d, python=%d.%d.%d)", writer_epoch, *sys.version_info[:3],
        )
        self._maintain()
        if not self._file.start():
            _LOGGER.error("incident log writer could not start; records stay on the console")

    def _first_record_time(self) -> float:
        assert self._path is not None
        with contextlib.suppress(OSError, ValueError):
            with open(self._path, "rb") as fh:
                match = _FIRST_TIME_RE.match(fh.read(64))
            if match is not None:
                return datetime.fromisoformat(match.group(1).decode("ascii")).replace(tzinfo=UTC).timestamp()
            return os.lstat(self._path).st_mtime
        return time.time()

    def _append(self, lines: Sequence[bytes], lost: int) -> None:
        assert self._path is not None
        data = b"".join(lines)
        if lost:
            now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            gap = {"time": now, "level": "WARNING", "message": "log records lost", "count": lost}
            data = json.dumps(gap).encode("ascii") + b"\n" + data
        with self._io_lock:
            ensure_secure_regular_file_atomic(self._path, self._os.permissions)
            if self._would_overflow(len(data)):
                self._rotate()
                if self._would_overflow(len(data)):
                    raise BrainError(ErrorCode.STORAGE_FULL, "incident log is full and cannot be rotated")
            atomic_append_no_follow(self._path, data)
            if os.lstat(self._path).st_size >= self._max_bytes:
                self._rotate()
        if self._is_old():
            self._maintain()

    def _would_overflow(self, added: int) -> bool:
        assert self._path is not None
        size = os.lstat(self._path).st_size
        return size > 0 and size + added > 2 * self._max_bytes

    def _is_old(self) -> bool:
        age = time.time() - self._active_since
        # Dated well ahead of now: the clock was wrong then, so the true age is unknown.
        return age >= ACTIVE_LOG_AGE_S or age < -_CLOCK_SLACK_S

    def _maintain(self) -> None:
        """Move an old active file aside and delete rotated files past their time."""
        with self._io_lock:
            if self._is_old():
                self._rotate()
            self._sweep_old()

    def _rotate(self) -> None:
        assert self._path is not None
        if time.monotonic() < self._next_rotation:
            return
        try:
            rotated, _ = rotate_logs(self._path.parent, self._os, force=True, may_write=self._holds_lease)
        except RotationStopped:
            return
        except Exception:  # noqa: BLE001 - the records wait in the active file; a stray entry in logs/ is enough
            self._next_rotation = time.monotonic() + _RETRY_S
            log_failure("log_rotation", level=logging.WARNING)
            return
        if rotated:
            self._active_since = time.time()
            self._sweep_old()

    def _sweep_old(self) -> None:
        """Delete this log's own rotated files past their time, or past the count that bounds a storm."""
        assert self._path is not None
        if not self._holds_lease():
            return
        cutoff = time.time() - ROTATED_LOG_KEEP_S
        with contextlib.suppress(OSError), os.scandir(self._path.parent) as entries:
            for entry in entries:
                match = _ROTATED_RE.fullmatch(entry.name)
                if match is None or not entry.is_file(follow_symlinks=False):
                    continue
                if int(match.group(1)) > MAX_ROTATED_LOGS or entry.stat(follow_symlinks=False).st_mtime < cutoff:
                    with contextlib.suppress(OSError):
                        os.unlink(entry.path)

    @contextlib.contextmanager
    def quiesce(self) -> Iterator[None]:
        """Hold writing while ``brain doctor --fix`` rotates; records keep queueing."""
        if not self._io_lock.acquire(timeout=_QUIESCE_WAIT_S):
            raise BrainError(ErrorCode.FILESYSTEM_BUSY, "incident log is busy")
        try:
            yield
        finally:
            self._io_lock.release()
