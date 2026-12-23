"""How a log record is read, and the console copy of warnings and errors for the daemon and the MCP shim."""

from __future__ import annotations

import contextlib
import logging
import sys
from collections.abc import Iterator
from datetime import UTC, datetime

from superbrain.core.incidents import PACKAGE_LOGGER, failure_summary

__all__ = ["StderrHandler", "record_failure", "record_message", "record_timestamp", "stderr_incidents"]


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


class StderrHandler(logging.Handler):
    """Console copy of warnings and errors: time, message and location, never exception text."""

    def emit(self, record: logging.LogRecord) -> None:
        failure = record_failure(record)
        text = f"{record_timestamp(record)} {record.levelname} {record_message(record)}"
        if failure is not None:
            text = f"{text}: {failure_summary(failure)}"
        with contextlib.suppress(OSError, ValueError, AttributeError):
            sys.stderr.write(text + "\n")
            sys.stderr.flush()


@contextlib.contextmanager
def stderr_incidents() -> Iterator[None]:
    """Show this process's warnings and errors on stderr; for clients that own no data root."""
    handler = StderrHandler(level=logging.WARNING)
    logger = logging.getLogger(PACKAGE_LOGGER)
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)
