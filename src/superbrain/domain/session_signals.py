"""What the commands of one session show after it ended: failures, progress, or the same failure again (spec 12.4).

Only what Claude Code's hooks pass on about shell commands and file edits is used. A session is called ``stuck`` only
when one check failed the same way in at least ``MIN_REPEATS`` runs up to its last one, with a file changed in the
checkout before each new try, and nothing else moved forward meanwhile. Anything missing from there to the end of the
session makes the answer ``unknown``. ``productive`` needs progress that was seen. No test after an edit is not
progress. The result goes into a report and changes nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.lessons.observed_fixes import SHELL_TOOLS, exit_code
from superbrain.ports.lesson_store import CapturedCall, CapturedGap

MIN_REPEATS = 4
"""The first failure and three tries that changed nothing about it."""
MAX_ERRORS = 50
"""Error lines kept of one failure."""
MAX_ERROR_TEXT = 200


class SessionClass(StrEnum):
    STUCK = "stuck"
    PRODUCTIVE = "productive"
    UNKNOWN = "unknown"


class Why(StrEnum):
    SAME_FAILURE = "same_failure_after_each_edit"
    PASSED = "a_failed_check_passed_after_an_edit"
    FEWER = "a_check_failed_with_fewer_errors_after_an_edit"
    NOTHING_FAILED = "no_failed_check_seen"
    TOO_LITTLE = "not_enough_to_tell"
    MISSING = "records_are_missing"
    UNDONE = "an_edit_was_undone"


@dataclass(frozen=True)
class Failure:
    at: str
    errors: frozenset[str]


@dataclass(frozen=True)
class SessionSignals:
    stream: str
    session_ref: str
    first_at: str
    last_at: str
    passed: int
    failed: int
    no_outcome: int
    """Commands whose result did not come, or does not say how they ended."""
    result: SessionClass
    why: Why
    seconds_to_pass: tuple[float, ...]
    """From each failure to the pass that followed the next edit."""
    failures: tuple[Failure, ...]


# --- the text of a failure -------------------------------------------------------------------------------------------

_ERROR = re.compile(
    r"(?i:\b(?:error|errors|exception|failed|failure|fatal|panicked|denied|undefined|not found|no such|cannot"
    r"|could not)\b)|\w(?:Error|Exception)\b"
)
_TOTALS = re.compile(r"\W*(?:found )?\d+ (?:tests? )?(?:failed|errors?|problems?)\b", re.IGNORECASE)
_COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_VARIES = (  # what differs between two runs that failed the same way
    (re.compile(r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?)?"), "<time>"),
    (re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.IGNORECASE), "<id>"),
    (re.compile(r"\b0x[0-9a-f]+", re.IGNORECASE), "<address>"),
    (re.compile(r"(?:/tmp|/var/folders|[A-Za-z]:[^\s:\"']*[\\/]Temp)[\\/][^\s:\"']*[\\/]", re.IGNORECASE), "<temp>/"),
    (re.compile(r"\b\d+(?:\.\d+)? ?(?:ms|s|secs?|seconds?)\b"), "<duration>"),
    (re.compile(r"(?<=:)\d+(?::\d+)?\b|(?<=\bline )\d+"), "#"),
    (re.compile(r"\s+"), " "),
)


def error_lines(text: str) -> frozenset[str]:
    """The lines that name an error, without what changes from run to run. Totals are left out."""
    found: dict[str, None] = {}
    for line in text.splitlines()[1:]:  # the first one is the exit code
        line = _COLOUR.sub("", line[:2_000])
        if _ERROR.search(line) is None:
            continue
        for pattern, instead in _VARIES:
            line = pattern.sub(instead, line)
        line = line.strip()[:MAX_ERROR_TEXT]
        if _TOTALS.match(line) is None:
            found[line] = None
            if len(found) == MAX_ERRORS:
                break
    return frozenset(found)


# --- one session -----------------------------------------------------------------------------------------------------


@dataclass
class _Run:
    start: int
    end: int | None = None
    at: str = ""
    code: int | None = None
    errors: frozenset[str] = frozenset()


@dataclass
class _Work:
    checks: dict[tuple[str, str, str], list[_Run]] = field(default_factory=dict)
    edits: list[tuple[int, tuple[str, str, str] | None]] = field(default_factory=list)
    """Where, and what was replaced by what in which file."""
    missing: list[tuple[int, int]] = field(default_factory=list)

    def edited(self, after: int, before: int) -> bool:
        return any(after < at < before for at, _ in self.edits)

    def complete(self, first: int, last: int | None = None) -> bool:
        return not any((last is None or start <= last) and end >= first for start, end in self.missing)

    def undone(self, first: int, last: int) -> bool:
        """An edit in the range that takes back an earlier one, as after trying out a mutation."""
        seen: set[tuple[str, str, str]] = set()
        for at, change in self.edits:
            if change is None or at > last:
                continue
            path, old, new = change
            if at > first and (path, new, old) in seen:
                return True
            seen.add(change)
        return False


def _text(source: JsonValue | Mapping[str, JsonValue], name: str) -> str | None:
    value = source.get(name) if isinstance(source, Mapping) else None
    return value if isinstance(value, str) else None


def _read(events: Sequence[CapturedCall], gaps: Iterable[CapturedGap]) -> _Work:
    work = _Work(missing=[(gap.sequence, gap.sequence + gap.count - 1) for gap in gaps])
    open_runs: dict[str, _Run] = {}
    for event in events:
        payload, call = event.payload, _text(event.facts, "call_ref")
        if payload is None or call is None:
            work.missing.append((event.sequence, event.sequence))
            continue
        tool, tool_input = _text(payload, "tool_name"), payload.get("tool_input")
        if tool in SHELL_TOOLS and event.finished:
            run = open_runs.pop(call, None)
            if run is not None:
                run.end, run.at, run.code = event.sequence, event.recorded_at, exit_code(payload)
                if run.code:
                    run.errors = error_lines(_text(payload, "error") or "")
        elif tool in SHELL_TOOLS:
            command, directory = _text(tool_input, "command"), _text(event.facts, "cwd_ref")
            if command is not None and directory is not None:
                open_runs[call] = _Run(event.sequence)
                work.checks.setdefault((tool or "", command, directory), []).append(open_runs[call])
        elif event.finished and event.facts.get("edit_inside") is True:
            path, old, new = (_text(tool_input, name) for name in ("file_path", "old_string", "new_string"))
            change = (path, old, new) if path is not None and old is not None and new is not None else None
            work.edits.append((event.sequence, change))
    return work


def _progress(work: _Work) -> dict[int, tuple[Why, _Run, _Run]]:
    """By place in the stream: a check that failed, then passed or failed with only some of its errors."""
    found: dict[int, tuple[Why, _Run, _Run]] = {}
    for runs in work.checks.values():
        for before, after in zip(runs, runs[1:], strict=False):
            if before.end is None or after.end is None or not before.code or after.code is None:
                continue
            if not work.edited(before.end, after.start) or not work.complete(before.start, after.end):
                continue
            if after.code == 0:
                found[after.end] = (Why.PASSED, before, after)
            elif after.errors and after.errors < before.errors:
                found[after.end] = (Why.FEWER, before, after)
    return found


def _loop(work: _Work, runs: Sequence[_Run]) -> tuple[int, int] | None:
    """Where the same failure at the end of ``runs`` began and ended, if it came back often enough."""
    last = runs[-1]
    if last.end is None or not last.code or not last.errors:
        return None
    first, tries = last, 1
    for run in reversed(runs[:-1]):
        if run.end is None or (run.code, run.errors) != (last.code, last.errors):
            break
        tries += work.edited(run.end, first.start)  # a run without a change before it is not another try
        first = run
    return (first.start, last.end) if tries >= MIN_REPEATS else None


def _judge(work: _Work, progress: Mapping[int, tuple[Why, _Run, _Run]]) -> tuple[SessionClass, Why]:
    loops = [found for runs in work.checks.values() if (found := _loop(work, runs)) is not None]
    held_back = None
    for first, end in loops:
        if any(at > first for at in progress):
            continue
        if not work.complete(first):  # also what is lost after the last notification
            held_back = Why.MISSING
        elif work.undone(first, end):
            held_back = held_back or Why.UNDONE
        else:
            return SessionClass.STUCK, Why.SAME_FAILURE
    if held_back is not None:
        return SessionClass.UNKNOWN, held_back
    if progress:
        kinds = {why for why, _, _ in progress.values()}
        return SessionClass.PRODUCTIVE, Why.PASSED if Why.PASSED in kinds else Why.FEWER
    if work.missing:
        return SessionClass.UNKNOWN, Why.MISSING
    failed = any(run.code for runs in work.checks.values() for run in runs)
    return SessionClass.UNKNOWN, Why.TOO_LITTLE if failed else Why.NOTHING_FAILED


def _seconds_to_pass(work: _Work, progress: Mapping[int, tuple[Why, _Run, _Run]]) -> tuple[float, ...]:
    """From the first failure of a check to the run that passed after an edit."""
    out = []
    for runs in work.checks.values():
        failed_at = None
        for run in runs:
            if run.code == 0:
                if failed_at is not None and run.end in progress:
                    out.append((datetime.fromisoformat(run.at) - datetime.fromisoformat(failed_at)).total_seconds())
                failed_at = None
            elif run.code and failed_at is None:
                failed_at = run.at
    return tuple(out)


def read_session(calls: Iterable[CapturedCall], gaps: Iterable[CapturedGap]) -> SessionSignals:
    """``calls`` of one session, at least one, and the gaps of its stream that may hide something of it: from its first
    notification until another session follows."""
    events = sorted(calls, key=lambda item: item.sequence)
    work = _read(events, gaps)
    progress = _progress(work)
    result, why = _judge(work, progress)
    runs = [run for found in work.checks.values() for run in found]
    times = [event.recorded_at for event in events]
    return SessionSignals(
        stream=events[0].producer_stream, session_ref=events[0].session_ref or "", first_at=min(times),
        last_at=max(times), passed=sum(run.code == 0 for run in runs), failed=sum(bool(run.code) for run in runs),
        no_outcome=sum(run.code is None for run in runs), result=result, why=why,
        seconds_to_pass=_seconds_to_pass(work, progress),
        failures=tuple(Failure(run.at, run.errors) for run in runs if run.code),
    )


__all__ = [
    "MAX_ERRORS", "MAX_ERROR_TEXT", "MIN_REPEATS", "Failure", "SessionClass", "SessionSignals", "Why", "error_lines",
    "read_session",
]
