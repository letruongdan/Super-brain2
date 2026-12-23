"""The daemon's ``logs/brain.log``: one JSON object per line, written off the threads that serve requests (spec 13).

Records are formatted where they happen and queued; one writer thread appends them. A full queue or a failing disk
loses records, counts them and says so on the next line that is written. It never blocks or fails the daemon.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from superbrain.adapters.os.physical_fs import atomic_append_no_follow
from superbrain.application._log_rotate import rotate_logs
from superbrain.composition._stderr_incidents import (
    StderrHandler,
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
)
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters
from superbrain.storage._outbox_io import ensure_secure_regular_file_atomic

__all__ = ["IncidentLog"]

LOG_NAME = "brain.log"
MAX_ACTIVE_LOG_BYTES = 4 * 1024 * 1024
"""Above the 1 MiB at which an owner may ask doctor to rotate, so the two never compete for the same file."""
LOG_RETENTION_S = 30 * 24 * 3600
MAX_ROTATED_LOGS = 20
_ROTATED_RE = re.compile(r"^brain\.log\.([1-9][0-9]*)$")
_QUEUE_RECORDS = 4096
_CLOSE_WAIT_S = 1.0
_QUIESCE_WAIT_S = 5.0
_RETRY_S = 60.0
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
    def __init__(self, sink: IncidentLog) -> None:
        super().__init__(level=logging.INFO)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._sink.offer(_encode(record))
        except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record
            self._sink.count_lost(1)


class IncidentLog:
    """Collects the package's records while the daemon runs; ``bind`` starts writing them to a data root.

    Until ``bind``, records wait in memory: a daemon that was refused its data root must not write into it.
    """

    def __init__(self, os_: OsAdapters, *, max_bytes: int = MAX_ACTIVE_LOG_BYTES) -> None:
        self._os = os_
        self._max_bytes = max_bytes
        self._items: queue.Queue[bytes | None] = queue.Queue(maxsize=_QUEUE_RECORDS)
        self._lost = 0
        self._lost_lock = threading.Lock()
        self._io_lock = threading.Lock()
        self._closing = threading.Event()
        self._path: Path | None = None
        self._writer: threading.Thread | None = None
        self._next_rotation = 0.0
        self._handlers: tuple[logging.Handler, ...] = (_QueueHandler(self), StderrHandler(level=logging.WARNING))
        self._saved_level = logging.NOTSET
        self._saved_thread_hook = threading.excepthook
        self._saved_unraisable_hook = sys.unraisablehook

    # -- collecting ---------------------------------------------------------------------------------------------

    def __enter__(self) -> IncidentLog:
        logger = logging.getLogger(PACKAGE_LOGGER)
        self._saved_level = logger.level
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)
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
        self._closing.set()
        with contextlib.suppress(queue.Full):
            self._items.put_nowait(None)
        if self._writer is not None:
            self._writer.join(_CLOSE_WAIT_S)

    def _on_thread_exception(self, args: threading.ExceptHookArgs) -> None:
        if args.exc_value is not None:
            _LOGGER.error("uncaught exception in a thread", extra={"failure": args.exc_value})
        self._saved_thread_hook(args)

    def _on_unraisable(self, args: Any) -> None:
        if isinstance(args.exc_value, BaseException):
            _LOGGER.error("exception that could not be raised", extra={"failure": args.exc_value})
        self._saved_unraisable_hook(args)

    def offer(self, line: bytes) -> None:
        try:
            self._items.put_nowait(line)
        except queue.Full:
            self.count_lost(1)

    def count_lost(self, count: int) -> None:
        with self._lost_lock:
            self._lost += count

    # -- writing ------------------------------------------------------------------------------------------------

    def bind(self, logs_dir: Path, *, writer_epoch: int) -> None:
        """Start appending to ``logs_dir``, which the caller has just verified and holds the writer lease for."""
        self._path = logs_dir / LOG_NAME
        _LOGGER.info(
            "daemon ready (writer_epoch=%d, python=%d.%d.%d)", writer_epoch, *sys.version_info[:3],
        )
        writer = threading.Thread(target=self._write_loop, name="superbrain-incident-log", daemon=True)
        try:
            writer.start()
        except RuntimeError:
            _LOGGER.error("incident log writer could not start; records stay on the console")
            return
        self._writer = writer

    def _write_loop(self) -> None:
        assert self._path is not None
        with self._io_lock:
            self._sweep_old()
        while True:
            first = self._items.get()
            batch: list[bytes] = []
            stop = first is None
            if first is not None:
                batch.append(first)
            while len(batch) < 256 and not stop:
                try:
                    item = self._items.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    stop = True
                else:
                    batch.append(item)
            self._write(batch)
            if stop or (self._closing.is_set() and self._items.empty()):
                return

    def _write(self, batch: list[bytes]) -> None:
        with self._lost_lock:
            lost, self._lost = self._lost, 0
        if lost:
            now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            gap = {"time": now, "level": "WARNING", "message": "log records lost", "count": lost}
            batch = [json.dumps(gap).encode("ascii") + b"\n", *batch]
        if not batch:
            return
        assert self._path is not None
        try:
            with self._io_lock:
                ensure_secure_regular_file_atomic(self._path, self._os.permissions)
                atomic_append_no_follow(self._path, b"".join(batch))
                self._rotate_if_large()
        except Exception:  # noqa: BLE001 - reported as lost records once the disk accepts a line again
            self.count_lost(lost + len(batch) - (1 if lost else 0))

    def _rotate_if_large(self) -> None:
        # The daemon is told to stop: rotating would outlive the lease that makes this process the only rotator.
        assert self._path is not None
        if self._closing.is_set() or time.monotonic() < self._next_rotation:
            return
        if os.lstat(self._path).st_size < self._max_bytes:
            return
        try:
            rotate_logs(self._path.parent, self._os, max_bytes=self._max_bytes)
        except (BrainError, OSError):
            self._next_rotation = time.monotonic() + _RETRY_S
            _LOGGER.warning("log rotation failed; it is retried later")
            return
        self._sweep_old()

    def _sweep_old(self) -> None:
        """Delete this log's own rotated files past the 30 days of spec 5.6, or past the count that bounds a storm."""
        assert self._path is not None
        cutoff = time.time() - LOG_RETENTION_S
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
