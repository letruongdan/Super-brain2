"""How a log record is read, and the console copy of warnings and errors for the daemon and the MCP shim."""

from __future__ import annotations

import contextlib
import logging
import os
import sys
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from superbrain.composition._line_drain import LineDrain
from superbrain.core.incidents import PACKAGE_LOGGER, failure_summary

__all__ = [
    "ConsoleHandler",
    "console_drain",
    "record_failure",
    "record_message",
    "record_timestamp",
    "stderr_incidents",
]

_CONSOLE_RECORDS = 1024
_CLOSE_WAIT_S = 1.0


def record_message(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except Exception:  # noqa: BLE001 - a bad format string must not lose the record it belongs to
        return str(record.msg)


def record_timestamp(record: logging.LogRecord) -> str:
    return datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def record_failure(record: logging.LogRecord) -> BaseException | None:
    explicit = getattr(record, "failure", None)
    return explicit if isinstance(explicit, BaseException) else sys.exc_info()[1]


def _write_console(lines: Sequence[bytes], lost: int) -> None:
    data = b"".join(lines)
    if lost:
        data = f"{lost} log records not shown here\n".encode("ascii") + data
    stream = sys.stderr
    try:
        descriptor = stream.fileno()
    except (OSError, ValueError, AttributeError):  # replaced or missing stream
        with contextlib.suppress(OSError, ValueError, AttributeError):
            stream.write(data.decode("ascii"))
            stream.flush()
        return
    # Past the stream's buffer: a thread stuck in it when nobody reads the pipe would abort the interpreter at exit.
    with contextlib.suppress(OSError):
        while data:
            data = data[os.write(descriptor, data):]


def console_drain() -> LineDrain:
    return LineDrain("superbrain-incident-console", _write_console, max_records=_CONSOLE_RECORDS)


class ConsoleHandler(logging.Handler):
    """Console copy of warnings and errors: time, message and location, never exception text."""

    def __init__(self, drain: LineDrain) -> None:
        super().__init__(level=logging.WARNING)
        self._drain = drain

    def emit(self, record: logging.LogRecord) -> None:
        try:
            failure = record_failure(record)
            text = f"{record_timestamp(record)} {record.levelname} {record_message(record)}"
            if failure is not None:
                text = f"{text}: {failure_summary(failure)}"
            self._drain.offer(text.encode("ascii", errors="backslashreplace") + b"\n")
        except Exception:  # noqa: BLE001 - logging must never fail its caller; the gap is reported as a lost record
            self._drain.count_lost(1)


@contextlib.contextmanager
def stderr_incidents() -> Iterator[None]:
    """Show this process's warnings and errors on stderr; for clients that own no data root."""
    drain = console_drain()
    drain.start()
    handler = ConsoleHandler(drain)
    logger = logging.getLogger(PACKAGE_LOGGER)
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        drain.close()
        drain.join(_CLOSE_WAIT_S)
