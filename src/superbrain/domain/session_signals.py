"""What the commands of one session show after it ended: failures, progress, or the same failure again (spec 12.4).

``read_step`` keeps of each notification only what is needed to judge. ``read_session`` then judges a whole session:

- ``productive``: a check failed and its next run, after a file changed, passed.
- ``stuck``: the session ended on a check whose last ``MIN_REPEATS`` tries had the same output, with a file changed
  before each new try. From the first of these tries on, everything has to be known: no record is missing, and of every
  command it is known which one it was and how it ended. And no other check may have changed how it ends. Otherwise the
  session is not called stuck.
- ``unknown``: everything else.

What is hidden proves nothing. A partly hidden command is never taken for the same check as another one, and a partly
hidden output never for the same output. A command that could hide a failure, such as ``pytest | tail``, never counts
as passed. The result goes into a report and changes nothing.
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
    """Lines that name an error. They tell what came back in another session, not whether two outputs are the same."""
    all_errors: bool = True
    """False when a part of the output is hidden or was cut, so that an error may not be among them."""
    output: str = ""
    """Digest of all of the output, without what changes from run to run; empty when a part of it is not there."""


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
    """Nothing is missing, every command has a clear end, and every failure names its errors in full."""
    seconds_to_pass: tuple[float, ...]
    failures: tuple[Failure, ...]


# --- one notification ------------------------------------------------------------------------------------------------

_ERROR = re.compile(
    r"(?i:\b(?:error|errors|exception|failed|failure|fatal|panicked|denied|undefined|not found|no such|cannot"
    r"|could not)\b)|\w(?:Error|Exception)\b"
)
_WORD = re.compile(r"[^\W\d_]+")
_SAYS_NOTHING = frozenset(
    "a an all and at by can cannot code command completed could did error errors err exit exited fail failed failing"
    " failure failures fatal file files filtered finished for found from had has ignored in is it job lifecycle m make"
    " makefile measured min ms non not npm of on or out passed passes pending pnpm problem problems process recipe"
    " result returned run running s script sec second seconds skipped snapshots some spec specs status step suite"
    " suites summary target task tasks test tests the there time to todo total warning warnings was were with yarn"
    " zero".split()
)
"""A line of only these words and numbers says that something failed, but not what."""
_COLOUR = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_VARIES = (  # what differs between two runs that failed the same way
    # Each one only where it cannot be the value that a check is about; what stays costs at most an "unknown".
    (re.compile(
        r"^\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?(?=\]?:? +[A-Za-z\[])"
    ), "<time>"),
    (re.compile(r"\bat 0x[0-9a-f]+>", re.IGNORECASE), "at <address>>"),
    (re.compile(r"(?:/tmp|/var/folders|[A-Za-z]:[^\s:\"']*[\\/]Temp)[\\/][^\s:\"']*[\\/]", re.IGNORECASE), "<temp>/"),
    # A line of a source file, not a port of a host and not any number after a colon.
    (re.compile(
        r"(?<![\w./\\:-])((?:[A-Za-z]:)?[\w./\\-]*\w\.(?:py|pyi|jsx?|tsx?|mjs|cjs|vue|go|rs|java|kts?|c|cc|cpp|h|hpp"
        r"|cs|rb|php|swift|scala|sql|dart|lua)):\d+(?::\d+)?(?![\w/])"
    ), r"\1:#"),
    (re.compile(r"^(\S+\.(?:tsx?|cs|vb|fs))\(\d+,\d+\)(?=: (?:error|warning))"), r"\1:#"),  # tsc, msbuild
    (re.compile(r'(?<=", )line \d+\b'), "line #"),  # a Python traceback
    # How long it took, only in the lines where a test runner says so.
    (re.compile(
        r"^((?:=+ )?\d+ (?:passed|failed|errors?)\b.* in )\d+(?:\.\d+)?s(?: \([\d:]+\))?((?: =+)?)$"
    ), r"\1#\2"),
    (re.compile(r"^(test result: .*; finished in )\d+\.\d+s$"), r"\1#"),
    (re.compile(r"^(\s*--- (?:FAIL|PASS|SKIP): \S+) \(\d+\.\d+s\)$"), r"\1"),
    (re.compile(r"^((?:FAIL|ok)\s+\S+\s+)\d+\.\d+s$"), r"\1#"),
    (re.compile(r"^(Time: {4,})\d+(?:\.\d+)? m?s(?:, estimated \d+ m?s)?$"), r"\1#"),
    (re.compile(r"\s+"), " "),
)
_REDIRECT = re.compile(r"&?>>?&?\d*|<&\d*")
_CAN_HIDE = re.compile(r"[|;&\n`]|\$\(")
_NEGATED = re.compile(r"(?:^|[\s(;&|])!\s")
_CUT = re.compile(r"\b(?:characters|chars|lines|bytes) truncated\b", re.IGNORECASE)
_MAX_LINE = 2_000
_EDITED_BY_COMMAND = "bashEditDiff"
"""Claude Code adds this to the result of a command that changed files. It says nothing about how the command ended."""


def _shown(line: str) -> str:
    line = _COLOUR.sub("", line)
    if len(line) <= _MAX_LINE:
        for pattern, instead in _VARIES:
            line = pattern.sub(instead, line)
    return line.strip()


def _whole(text: str) -> bool:
    return _HIDDEN not in text and _CUT.search(text) is None


def output_digest(text: str) -> str:
    """The same for two runs only if all they printed is the same, apart from what a runner or a machine adds."""
    if not _whole(text):
        return ""
    return digest_bytes("\n".join(_shown(line) for line in text.splitlines()[1:]).encode("utf-8", "surrogatepass"))


def error_lines(text: str) -> tuple[tuple[str, ...], bool]:
    """The lines that name an error, without what changes from run to run, and whether no other can be missing.

    A line that only says that something failed is left out. A long line is shown cut, with a digest of all of it, so
    that it stays comparable.
    """
    found: dict[str, None] = {}
    complete = _whole(text)
    for line in text.splitlines()[1:]:  # the first one is the exit code
        if len(line) > _MAX_LINE:
            complete = False
            continue
        line = _shown(line)
        if _HIDDEN in line or _ERROR.search(line) is None or _says_nothing(line):
            continue
        if len(line) > MAX_ERROR_TEXT:
            line = f"{line[:MAX_ERROR_TEXT - 16]}... {digest_bytes(line.encode('utf-8', 'surrogatepass'))[-12:]}"
        if line not in found and len(found) == MAX_ERRORS:
            return tuple(found), False
        found[line] = None
    return tuple(found), complete


def _says_nothing(line: str) -> bool:
    return all(word.lower() in _SAYS_NOTHING for word in _WORD.findall(line))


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
    if tool is None:
        return lost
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
    code = None if _NEGATED.search(command) else _outcome(payload)  # ``!`` turns the exit code around
    text = _text(payload, "error") or ""
    errors, all_errors = error_lines(text)
    return Step(
        event.sequence, event.recorded_at, StepKind.END, call, code=code,
        may_hide=code == 0 and can_hide_a_failure(command),
        errors=errors, all_errors=all_errors, output=output_digest(text),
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
    def errors(self) -> frozenset[str]:
        return frozenset() if self.end is None else frozenset(self.end.errors)

    def failed_like(self, other: _Run) -> bool:
        """Both failed, and all of what they printed is there and the same."""
        return (
            self.end is not None and other.end is not None and bool(self.end.code) and self.end.code == other.end.code
            and bool(self.end.output) and self.end.output == other.end.output
        )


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
    if not last.errors:
        return None
    tries = 1
    for run in reversed(runs[:-1]):
        if tries == MIN_REPEATS:
            break
        if run.end is None or not run.failed_like(last):
            return None
        tries += work.edited(run.end.sequence, first.start.sequence)  # without a change it is not another try
        first = run
    return (first, last) if tries == MIN_REPEATS else None


def _since(work: _Work, first: _Run) -> list[_Run]:
    """Every run that was not over when ``first`` began. One without a result may have ended at any time."""
    began = first.start.sequence
    return [run for run in work.runs if run.end is None or run.end.sequence > began]


def _unclear(run: _Run) -> bool:
    return not run.check or not (run.passed or run.failed)


def _progress_elsewhere(work: _Work, window: Sequence[_Run]) -> bool:
    """Whether another check may have come further in ``window``. It has not only if it always ended the same way: it
    passed and never did anything else in a session of which everything is known, or it failed with the same output."""
    for check in {run.check for run in window}:
        here = [run for run in window if run.check == check]
        if all(run.failed for run in here):
            if len(here) > 1 and not all(run.failed_like(here[0]) for run in here):
                return True
        elif work.missing or any(_unclear(run) or (run.check == check and not run.passed) for run in work.runs):
            return True
    return False


def _judge(work: _Work, fixes: Sequence[tuple[_Run, _Run]]) -> tuple[SessionClass, Why]:
    held_back = None
    for runs in work.checks():
        loop = _loop(work, runs)
        if loop is None:
            continue
        first, last = loop
        window = _since(work, first)
        if work.lost(first.start.sequence):
            held_back = Why.MISSING
        elif any(_unclear(run) for run in window):
            held_back = held_back or Why.TOO_LITTLE
        elif work.edited(last.start.sequence) or not all(run.failed for run in _since(work, last)):
            held_back = held_back or Why.WENT_ON
        elif _progress_elsewhere(work, window):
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
        complete=not work.missing and not may_hide and not no_outcome
        and all(run.errors and run.end is not None and run.end.all_errors for run in failed),
        seconds_to_pass=tuple(value for pair in fixes if (value := _seconds(*pair)) >= 0),  # the clock may go back
        failures=tuple(Failure(run.end.at, run.errors) for run in failed if run.end is not None),
    )


__all__ = [
    "MAX_ERRORS", "MAX_ERROR_TEXT", "MIN_REPEATS", "Failure", "SessionClass", "SessionSignals", "Step", "StepKind",
    "Why", "can_hide_a_failure", "error_lines", "output_digest", "read_session", "read_step",
]
