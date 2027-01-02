"""Keeps the numbers of ``brain dashboard`` fresh: one question at a time, and only while somebody looks.

The page never waits for the brain. It shows the newest answer of each section with its time, and says when the last
try failed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from superbrain.application.cost_report import COST_PATH, collect_cost_report
from superbrain.application.dashboard_snapshot import (
    CaptureView,
    Part,
    Viewer,
    view_cost,
    view_sessions,
    view_status,
    view_use,
)
from superbrain.application.session_report import SESSION_PART_PATH, SESSIONS_PATH, Ask, collect_session_report
from superbrain.application.usage_report import REPORT_PATH, STATUS_PATH
from superbrain.composition._hook_logs import probe_hook_errors_readonly
from superbrain.composition.doctor_probes_sp2_store import probe_capture_queues_readonly
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure

READ_PATHS = frozenset({REPORT_PATH, SESSIONS_PATH, SESSION_PART_PATH, COST_PATH, STATUS_PATH})
"""All that this process ever asks for. Each of them only reads."""
PERIODS: dict[str, timedelta | None] = {"7": timedelta(days=7), "30": timedelta(days=30), "all": None}
RETRY_S = 30.0
"""After a failure, such as a closed brain, no section waits longer than this."""
LOOKED_AT_S = 120.0
"""How long after the last look at a period its numbers are still kept fresh."""


@dataclass(frozen=True)
class _Section:
    every_s: float
    read: Callable[[Ask, str | None], Mapping[str, Any]]
    view: Viewer


def _report(ask: Ask, since: str | None) -> Mapping[str, Any]:
    return ask(REPORT_PATH, {} if since is None else {"since": since})


SECTIONS = {
    "status": _Section(30, lambda ask, since: ask(STATUS_PATH, {}), view_status),
    "use": _Section(30, _report, view_use),
    "cost": _Section(300, collect_cost_report, view_cost),
    # it takes the brain some ten seconds of work, in short answers
    "sessions": _Section(600, collect_session_report, view_sessions),
}


class DashboardReader:
    """``connect`` is called again for every section, so a brain that was closed and opened again is found."""

    def __init__(
        self, connect: Callable[[], Callable[[str, Mapping[str, object]], Mapping[str, Any]]], config_dir: Path, *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._connect, self._config_dir, self._now = connect, config_dir, now
        self._parts: dict[tuple[str, str], Part] = {}
        self._tried_at: dict[tuple[str, str], datetime] = {}
        self._looked_at: dict[str, datetime] = {}
        self._changed = threading.Condition()
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name="dashboard-reader", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        with self._changed:
            self._stopping = True
            self._changed.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=5.0)

    def look(self, period: str) -> dict[str, Part]:
        """The newest answers for ``period``, at once; from now on it is kept fresh."""
        with self._changed:
            self._looked_at[period] = self._now()
            self._changed.notify_all()
            return {name: self._parts.get((period, name), Part()) for name in SECTIONS}

    def capture(self) -> CaptureView:
        """From the files the hooks leave beside the profile, so it also works while the brain is closed."""
        queues = probe_capture_queues_readonly(self._config_dir)
        failures = probe_hook_errors_readonly(self._config_dir, self._now())
        oldest = queues.oldest_pending_at
        return CaptureView(
            queued=queues.pending_event_count,
            oldest_queued_at=None if oldest is None else datetime.fromtimestamp(oldest, UTC),
            queue_readable=not queues.errors,
            hook_errors=sum(count for _, count in failures.codes), log_readable=not failures.errors,
        )

    def _run(self) -> None:
        while True:
            with self._changed:
                while not self._stopping and (due := self._due()) is None:
                    self._changed.wait(timeout=1.0)
                if self._stopping:
                    return
                assert due is not None
                self._tried_at[due] = self._now()
            self.read(*due)

    def _due(self) -> tuple[str, str] | None:
        """What was never tried comes first, in the order of the page; then what has waited longest past its time."""
        now = self._now()
        waiting = [
            (now - self._tried_at[key]).total_seconds() - self._wait_s(key, section)
            if key in self._tried_at else float("inf") for key, section in self._kept(now)
        ]
        longest = max(waiting, default=-1.0)
        return None if longest < 0 else self._kept(now)[waiting.index(longest)][0]

    def _wait_s(self, key: tuple[str, str], section: _Section) -> float:
        return RETRY_S if self._parts.get(key, Part()).error is not None else section.every_s

    def _kept(self, now: datetime) -> list[tuple[tuple[str, str], _Section]]:
        return [
            ((period, name), section) for period, at in self._looked_at.items()
            if (now - at).total_seconds() < LOOKED_AT_S for name, section in SECTIONS.items()
        ]

    def read(self, period: str, name: str) -> None:
        """Ask once. A failure keeps the last answer and its time."""
        section, back, error, view = SECTIONS[name], PERIODS[period], None, None
        started = self._now()
        try:
            since = None if back is None else (started - back).isoformat()
            view = section.view(section.read(self._ask(self._connect()), since))
        except BrainError as err:
            error = err.code.value
        except OSError:
            error = ErrorCode.IO_ERROR.value
        except Exception:  # noqa: BLE001
            log_failure("dashboard_read")
            error = ErrorCode.INTEGRITY_FAILURE.value
        with self._changed:
            kept = self._parts.get((period, name), Part())
            self._parts[period, name] = (
                Part(view, started, None) if error is None else Part(kept.view, kept.read_at, error))

    def _ask(self, call: Callable[[str, Mapping[str, object]], Mapping[str, Any]]) -> Ask:
        def ask(path: str, body: Mapping[str, object]) -> Mapping[str, Any]:
            if path not in READ_PATHS:
                raise BrainError(ErrorCode.INVALID_INPUT, "the page only reads")
            if self._stopping:
                raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "the page is closing")
            return call(path, body)

        return ask


__all__ = ["PERIODS", "READ_PATHS", "SECTIONS", "DashboardReader"]
