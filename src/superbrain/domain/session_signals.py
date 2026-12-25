"""What the commands of one session show after it ended: failures, progress, or the same failure again (spec 12.4).

``read_step`` keeps of each notification only what is needed to judge. ``read_session`` then judges a whole session:

- ``productive``: a check failed and its next run, after a file changed, passed.
- ``stuck``: the session ended on a check that had failed the same way ``MIN_REPEATS`` times, with a file changed before
  each new try. Any edit, any command that did not clearly fail, or anything lost after the last failure means that the
  session did not simply end there, so it is not called stuck.
- ``unknown``: everything else.

Two rules hold everywhere. A command that is partly hidden is never taken for the same check as another one. A command
that could hide a failure, such as ``pytest | tail``, never counts as passed. The result goes into a report and changes
nothing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.lessons.observed_fixes import SHELL_TOOLS, exit_code
from superbrain.ports.lesson_store import CapturedCall

MIN_REPEATS = 4
"""The first failure and three tries that changed nothing about it."""
MAX_ERRORS = 50
"""Error lines kept of one failure."""
MAX_ERROR_TEXT = 200
_HIDDEN = "[redacted]"


class SessionClass(StrEnum):
    STUCK = "stuck"
    PRODUCTIVE = "productive"
    UNKNOWN = "unknown"


class Why(StrEnum):
    SAME_FAILURE = "ended_on_the_same_failure_after_each_edit"
    PASSED = "a_failed_check_passed_after_an_edit"
    NOTHING_FAILED = "no_failed_check_seen"
    TOO_LITTLE = "not_enough_to_tell"
    MISSING = "records_are_missing"
    WENT_ON = "went_on_after_the_same_failure"


class StepKind(StrEnum):
    EDIT = "edit"
    START = "start"
    END = "end"
    LOST = "lost"
    """Its text is no longer kept, or it lacks what every such notification has."""
    OTHER = "other"
    """An edit outside the checkout."""


@dataclass(frozen=True)
class Step:
    """One notification, reduced to what the judgement needs. It holds no command and no path but those in errors."""

    sequence: int
    at: str
    kind: StepKind
    call: str = ""
    check: str = ""
    """Which command, directory and shell; empty when a part is hidden, since then nobody knows."""
    code: int | None = None
    """``None`` when the host stated no single outcome."""
    may_hide: bool = False
    """Exit code 0 of a command that can end with 0 although a part of it failed."""
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class Failure:
    at: str
    errors: frozenset[str]


@dataclass(frozen=True)
class SessionSignals:
    passed: int
    failed: int
    may_hide: int
    no_outcome: int
    """Commands whose result did not come, or does not say how they ended."""
    result: SessionClass
    why: Why
    complete: bool
    """Nothing is missing, every command has a clear end, and every failure names an error."""
    seconds_to_pass: tuple[float, ...]
    failures: tuple[Failure, ...]


# --- one notification ------------------------------------------------------------------------------------------------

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
    (re.compile(r"(\.[A-Za-z]\w{0,4}):\d+(?::\d+)?\b"), r"\1:#"),  # a line of a file, not any number after a colon
    (re.compile(r"\bline \d+"), "line #"),
    (re.compile(r"\s+"), " "),
)
_REDIRECT = re.compile(r"&?>>?&?\d*|<&\d*")
_CAN_HIDE = re.compile(r"[|;&\n`]|\$\(")
_EDITED_BY_COMMAND = "bashEditDiff"
"""Claude Code adds this to the result of a command that changed files. It says nothing about how the command ended."""


def error_lines(text: str) -> tuple[str, ...]:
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
    return tuple(found)


def can_hide_a_failure(command: str) -> bool:
    """True unless its parts are only joined with ``&&``. A quoted ``|`` counts, too: nothing here reads shell."""
    return _CAN_HIDE.search(_REDIRECT.sub("", command).replace("&&", "")) is not None


def _text(source: JsonValue | Mapping[str, JsonValue], name: str) -> str | None:
    value = source.get(name) if isinstance(source, Mapping) else None
    return value if isinstance(value, str) else None


def _outcome(payload: Mapping[str, JsonValue]) -> int | None:
    response = payload.get("tool_response")
    if isinstance(response, Mapping) and _EDITED_BY_COMMAND in response:
        kept = {key: value for key, value in response.items() if key != _EDITED_BY_COMMAND}
        payload = {**payload, "tool_response": kept}
    return exit_code(payload)


def read_step(event: CapturedCall) -> Step:
    payload, call = event.payload, _text(event.facts, "call_ref")
    lost = Step(event.sequence, event.recorded_at, StepKind.LOST)
    if payload is None or call is None:
        return lost
    tool, tool_input = _text(payload, "tool_name"), payload.get("tool_input")
    if tool not in SHELL_TOOLS:
        inside = event.finished and event.facts.get("edit_inside") is True
        return Step(event.sequence, event.recorded_at, StepKind.EDIT if inside else StepKind.OTHER)
    command = _text(tool_input, "command")
    if command is None:
        return lost
    if not event.finished:
        directory = _text(event.facts, "cwd_ref")
        if directory is None:
            return lost
        check = "" if _HIDDEN in command else digest_bytes(canonical_json([tool, command, directory]))
        return Step(event.sequence, event.recorded_at, StepKind.START, call, check)
    code = _outcome(payload)
    return Step(
        event.sequence, event.recorded_at, StepKind.END, call, code=code,
        may_hide=code == 0 and can_hide_a_failure(command),
        errors=error_lines(_text(payload, "error") or ""),
    )


# --- one session -----------------------------------------------------------------------------------------------------


@dataclass
class _Run:
    start: Step
    end: Step | None = None

    @property
    def check(self) -> str:
        return self.start.check

    @property
    def failed(self) -> bool:
        return self.end is not None and bool(self.end.code)

    @property
    def passed(self) -> bool:
        return self.end is not None and self.end.code == 0 and not self.end.may_hide

    @property
    def failure(self) -> tuple[int | None, frozenset[str]]:
        assert self.end is not None
        return self.end.code, frozenset(self.end.errors)


@dataclass
class _Work:
    runs: list[_Run] = field(default_factory=list)
    edits: list[int] = field(default_factory=list)
    missing: list[tuple[int, int]] = field(default_factory=list)

    def edited(self, after: int, before: int | None = None) -> bool:
        return any(after < at and (before is None or at < before) for at in self.edits)

    def lost(self, first: int, last: int | None = None) -> bool:
        return any(end >= first and (last is None or start <= last) for start, end in self.missing)

    def checks(self) -> list[list[_Run]]:
        found: dict[str, list[_Run]] = {}
        for run in self.runs:
            if run.check:
                found.setdefault(run.check, []).append(run)
        return list(found.values())


def _work(steps: Iterable[Step], holes: Iterable[tuple[int, int]]) -> _Work:
    work, open_runs = _Work(missing=list(holes)), {}
    for step in sorted(steps, key=lambda item: item.sequence):
        if step.kind is StepKind.START:
            run = _Run(step)
            open_runs[step.call] = run
            work.runs.append(run)
        elif step.kind is StepKind.END and step.call in open_runs:
            open_runs.pop(step.call).end = step
        elif step.kind is StepKind.EDIT:
            work.edits.append(step.sequence)
        elif step.kind is not StepKind.OTHER:  # also a result whose start is not there
            work.missing.append((step.sequence, step.sequence))
    return work


def _fixes(work: _Work) -> list[tuple[_Run, _Run]]:
    """The first failure of a check in a row, and the run that passed after an edit."""
    found = []
    for runs in work.checks():
        first = None
        for before, after in zip([None, *runs], runs, strict=False):
            if after.passed and first is not None and before is not None and before.failed:
                assert before.end is not None and after.end is not None
                if work.edited(before.end.sequence, after.start.sequence) and not work.lost(
                    first.start.sequence, after.end.sequence
                ):
                    found.append((first, after))
            if not after.failed:
                first = None
            elif first is None:
                first = after
    return found


def _loop(work: _Work, runs: Sequence[_Run]) -> tuple[_Run, _Run] | None:
    """The last failure of ``runs`` and the run where the last ``MIN_REPEATS`` tries of it began."""
    last = first = runs[-1]
    if not last.failed or not last.failure[1]:
        return None
    tries = 1
    for run in reversed(runs[:-1]):
        if tries == MIN_REPEATS:
            break
        if not run.failed or run.failure != last.failure:
            return None
        assert run.end is not None
        tries += work.edited(run.end.sequence, first.start.sequence)  # without a change it is not another try
        first = run
    return (first, last) if tries == MIN_REPEATS else None


def _ended_there(work: _Work, last: _Run) -> bool:
    """Nothing but clear failures ended, and nothing changed, after ``last`` began."""
    began = last.start.sequence
    return not work.edited(began) and all(
        run.failed for run in work.runs
        if run.start.sequence > began or (run.end is not None and run.end.sequence > began)
    )


def _may_be_fixed(work: _Work, first: _Run) -> bool:
    """A check that failed ran again since ``first``, and nobody knows how it ended."""
    failed: set[str] = set()
    for run in work.runs:
        unclear = not run.failed and not run.passed
        if unclear and run.start.sequence > first.start.sequence and run.check in failed:
            return True  # two partly hidden commands have the same empty check here, as they may be the same
        if run.failed:
            failed.add(run.check)
    return False


def _judge(work: _Work, fixes: Sequence[tuple[_Run, _Run]]) -> tuple[SessionClass, Why]:
    passed = [after.end.sequence for _, after in fixes if after.end is not None]
    held_back = None
    for runs in work.checks():
        loop = _loop(work, runs)
        if loop is None or any(at > loop[0].start.sequence for at in passed):
            continue
        first, last = loop
        if work.lost(first.start.sequence):
            held_back = Why.MISSING
        elif not _ended_there(work, last):
            held_back = held_back or Why.WENT_ON
        elif _may_be_fixed(work, first):
            held_back = held_back or Why.TOO_LITTLE
        else:
            return SessionClass.STUCK, Why.SAME_FAILURE
    if fixes:
        return SessionClass.PRODUCTIVE, Why.PASSED
    if held_back is not None:
        return SessionClass.UNKNOWN, held_back
    if work.missing:
        return SessionClass.UNKNOWN, Why.MISSING
    return SessionClass.UNKNOWN, Why.TOO_LITTLE if any(run.failed for run in work.runs) else Why.NOTHING_FAILED


def _seconds(first: _Run, after: _Run) -> float:
    assert first.end is not None and after.end is not None
    return (datetime.fromisoformat(after.end.at) - datetime.fromisoformat(first.end.at)).total_seconds()


def read_session(steps: Iterable[Step], holes: Iterable[tuple[int, int]]) -> SessionSignals:
    """All steps of one session, and the places in its stream where something that may belong to it is missing."""
    work = _work(steps, holes)
    fixes = _fixes(work)
    result, why = _judge(work, fixes)
    failed = [run for run in work.runs if run.failed]
    passed = sum(run.passed for run in work.runs)
    may_hide = sum(run.end is not None and run.end.may_hide for run in work.runs)
    no_outcome = len(work.runs) - len(failed) - passed - may_hide
    return SessionSignals(
        passed=passed, failed=len(failed), may_hide=may_hide, no_outcome=no_outcome, result=result, why=why,
        complete=not work.missing and not may_hide and not no_outcome and all(run.failure[1] for run in failed),
        seconds_to_pass=tuple(value for pair in fixes if (value := _seconds(*pair)) >= 0),  # the clock may go back
        failures=tuple(Failure(run.end.at, run.failure[1]) for run in failed if run.end is not None),
    )


__all__ = [
    "MAX_ERRORS", "MAX_ERROR_TEXT", "MIN_REPEATS", "Failure", "SessionClass", "SessionSignals", "Step", "StepKind",
    "Why", "can_hide_a_failure", "error_lines", "read_session", "read_step",
]
