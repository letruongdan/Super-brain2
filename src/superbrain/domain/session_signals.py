"""What the commands of one session show, as facts and without a verdict (spec 12.4).

``read_step`` keeps of each notification only what the report needs. ``read_session`` counts how the commands ended and
finds two things: a check that failed several times in a row with the same output, and a check that failed and then
passed after a file changed. Whether a session went in circles is for the reader to say: the notifications do not show
all that would be needed to be sure (four reviews of a classifier found a way to a wrong answer each time).

What is hidden or missing proves nothing. A partly hidden command or output is never taken for the same as another one,
a command that could hide a failure, such as ``pytest | tail``, never counts as passed, and no row of failures goes
across a missing record.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.lessons.observed_fixes import SHELL_TOOLS, exit_code
from superbrain.ports.lesson_store import CapturedCall

MIN_REPEATS = 3
"""Failures in a row with the same output that are worth a line in the report."""
MAX_ERRORS = 50
"""Error lines kept of one failure."""
MAX_ERROR_TEXT = 200
MAX_COMMAND_TEXT = 200
_HIDDEN = "[redacted]"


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
    """One notification, reduced to what the report needs."""

    sequence: int
    at: str
    kind: StepKind
    call: str = ""
    check: str = ""
    """Which command, directory and shell; empty when a part is hidden, since then nobody knows."""
    command: str = ""
    """Its beginning, as the privacy filter left it, to show to the owner."""
    code: int | None = None
    """``None`` when the host stated no single outcome."""
    may_hide: bool = False
    """The command can end with 0 although a part of it failed, or a part of the command is hidden."""
    errors: tuple[str, ...] = ()
    """Lines that name an error."""
    output: str = ""
    """Digest of all of the output, without what changes from run to run; empty when a part of it is not there."""


@dataclass(frozen=True)
class Failure:
    at: str
    errors: tuple[str, ...]


@dataclass(frozen=True)
class SameFailure:
    """One check that failed several times in a row with the same output. Other commands may have run in between."""

    command: str
    times: int
    after_an_edit: int
    """How many of these runs came after a file had changed since the run before."""
    first_at: str
    last_at: str
    error: str
    """The first line that names an error; may be empty."""


@dataclass(frozen=True)
class SessionSignals:
    passed: int
    failed: int
    may_hide: int
    no_outcome: int
    """Commands whose result did not come, or does not say how they ended."""
    unreadable: int
    """Notifications whose text is no longer kept or lacks something. The commands in them are not counted."""
    records_missing: bool
    """Something that belongs or may belong to this session is lost or not readable."""
    same_failures: tuple[SameFailure, ...]
    seconds_to_pass: tuple[float, ...]
    failures: tuple[Failure, ...]

    @property
    def commands(self) -> int:
        return self.passed + self.failed + self.may_hide + self.no_outcome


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
_VARIES = (  # what a machine or a test runner adds, and what an edit moves
    (re.compile(
        r"^\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?(?=\]?:? +[A-Za-z\[])"
    ), "<time>"),
    (re.compile(r"\bat 0x[0-9a-f]+>", re.IGNORECASE), "at <address>>"),
    (re.compile(r"(?:/tmp|/var/folders|[A-Za-z]:[^\s:\"']*[\\/]Temp)[\\/][^\s:\"']*[\\/]", re.IGNORECASE), "<temp>/"),
    # A line of a source file. A host with the same ending and a port looks alike, which the report says.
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
)
_REDIRECT = re.compile(r"&?>>?&?\d*|<&\d*")
_CAN_HIDE = re.compile(r"[|;&\n`]|\$\(|(?:^|[\s(])!\s")
_CUT = re.compile(r"\b(?:characters|chars|lines|bytes) truncated\b", re.IGNORECASE)
_MAX_LINE = 2_000
_EDITED_BY_COMMAND = "bashEditDiff"
"""Claude Code adds this to the result of a command that changed files. It says nothing about how the command ended."""


def _shown(line: str) -> str:
    line = _COLOUR.sub("", line)
    if len(line) <= _MAX_LINE:
        for pattern, instead in _VARIES:
            line = pattern.sub(instead, line)
    return line


def output_digest(text: str) -> str:
    """The same for two runs only if all they printed is the same, apart from ``_VARIES`` and colours."""
    if _HIDDEN in text or _CUT.search(text) is not None:
        return ""
    return digest_bytes("\n".join(map(_shown, text.splitlines())).encode("utf-8", "surrogatepass"))


def error_lines(text: str) -> tuple[str, ...]:
    """The lines that name an error, without what changes from run to run.

    A line that is partly hidden or very long, or only says that something failed, is left out. A long line is shown
    cut, with a digest of all of it, so that it stays comparable.
    """
    found: dict[str, None] = {}
    for line in text.splitlines()[1:]:  # the first one is the exit code
        if _HIDDEN in line or len(line) > _MAX_LINE:
            continue
        line = " ".join(_shown(line).split())
        if _ERROR.search(line) is None or all(word.lower() in _SAYS_NOTHING for word in _WORD.findall(line)):
            continue
        if len(line) > MAX_ERROR_TEXT:
            line = f"{line[:MAX_ERROR_TEXT - 16]}... {digest_bytes(line.encode('utf-8', 'surrogatepass'))[-12:]}"
        found[line] = None
        if len(found) == MAX_ERRORS:
            break
    return tuple(found)


def can_hide_a_failure(command: str) -> bool:
    """True unless its parts are only joined with ``&&`` and all of it is shown. A quoted ``|`` counts, too: nothing
    here reads shell."""
    return _HIDDEN in command or _CAN_HIDE.search(_REDIRECT.sub("", command).replace("&&", "")) is not None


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
        known = directory is not None and _HIDDEN not in command
        return Step(
            event.sequence, event.recorded_at, StepKind.START, call,
            check=digest_bytes(canonical_json([tool, command, directory])) if known else "",
            command=command[:MAX_COMMAND_TEXT],
        )
    text = _text(payload, "error") or ""
    return Step(
        event.sequence, event.recorded_at, StepKind.END, call, code=_outcome(payload),
        may_hide=can_hide_a_failure(command), errors=error_lines(text), output=output_digest(text),
    )


# --- one session -----------------------------------------------------------------------------------------------------


@dataclass
class _Run:
    """One command. One of the two notifications may be lost."""

    start: Step | None = None
    end: Step | None = None

    @property
    def failed(self) -> bool:
        return self.end is not None and bool(self.end.code)

    @property
    def may_hide(self) -> bool:
        return self.end is not None and self.end.code == 0 and self.end.may_hide

    @property
    def passed(self) -> bool:
        return self.end is not None and self.end.code == 0 and not self.end.may_hide


@dataclass
class _Work:
    runs: list[_Run] = field(default_factory=list)
    edits: list[int] = field(default_factory=list)
    missing: list[tuple[int, int]] = field(default_factory=list)
    unreadable: int = 0

    def edited(self, after: int, before: int) -> bool:
        return any(after < at < before for at in self.edits)

    def lost(self, first: int, last: int) -> bool:
        return any(end >= first and start <= last for start, end in self.missing)

    def checks(self) -> list[list[tuple[Step, Step | None]]]:
        """The runs of each command that is known in full, in the order in which they began."""
        found: dict[str, list[tuple[Step, Step | None]]] = {}
        for run in self.runs:
            if run.start is not None and run.start.check:
                found.setdefault(run.start.check, []).append((run.start, run.end))
        return list(found.values())


def _work(steps: Iterable[Step], holes: Iterable[tuple[int, int]]) -> _Work:
    work, open_runs = _Work(missing=list(holes)), {}
    for step in sorted(steps, key=lambda item: item.sequence):
        if step.kind is StepKind.START:
            run = _Run(start=step)
            open_runs[step.call] = run
            work.runs.append(run)
        elif step.kind is StepKind.END:
            found = open_runs.pop(step.call, None)
            if found is None:  # its start is lost, but it ran
                work.runs.append(_Run(end=step))
                work.missing.append((step.sequence, step.sequence))
            else:
                found.end = step
        elif step.kind is StepKind.EDIT:
            work.edits.append(step.sequence)
        elif step.kind is StepKind.LOST:
            work.unreadable += 1
            work.missing.append((step.sequence, step.sequence))
    return work


def _rows(work: _Work, runs: Iterable[tuple[Step, Step | None]]) -> list[list[tuple[Step, Step]]]:
    """Failures of one check in a row, each one over before the next began, with no record missing in between."""
    rows: list[list[tuple[Step, Step]]] = []
    row: list[tuple[Step, Step]] = []
    for start, end in runs:
        if end is None or not end.code or (
            row and (row[-1][1].sequence > start.sequence or work.lost(row[-1][0].sequence, end.sequence))
        ):
            row = []
        if end is not None and end.code:
            if not row:
                rows.append(row)
            row.append((start, end))
    return rows


def _same_failures(work: _Work, row: list[tuple[Step, Step]]) -> list[SameFailure]:
    found, same = [], row[:1]
    for start, end in [*row[1:], (None, None)]:
        if start is not None and end is not None and end.output and (
            (end.code, end.output) == (same[-1][1].code, same[-1][1].output)
        ):
            same.append((start, end))
            continue
        if len(same) >= MIN_REPEATS:
            found.append(SameFailure(
                command=same[0][0].command, times=len(same),
                after_an_edit=sum(
                    work.edited(before[1].sequence, after[0].sequence)
                    for before, after in zip(same, same[1:], strict=False)
                ),
                first_at=same[0][1].at, last_at=same[-1][1].at, error=next(iter(same[0][1].errors), ""),
            ))
        if start is not None and end is not None:
            same = [(start, end)]
    return found


def _seconds_to_pass(work: _Work, runs: list[tuple[Step, Step | None]], row: list[tuple[Step, Step]]) -> list[float]:
    """From the first failure of ``row`` to the next run, if that one passed after an edit."""
    last_start, last_end = row[-1]
    following = runs[runs.index((last_start, last_end)) + 1:]
    if not following:
        return []
    start, end = following[0]
    if end is None or end.code != 0 or end.may_hide or not work.edited(last_end.sequence, start.sequence):
        return []
    if work.lost(row[0][0].sequence, end.sequence):
        return []
    seconds = (datetime.fromisoformat(end.at) - datetime.fromisoformat(row[0][1].at)).total_seconds()
    return [seconds] if seconds >= 0 else []  # the clock may go back


def read_session(steps: Iterable[Step], holes: Iterable[tuple[int, int]]) -> SessionSignals:
    """All steps of one session, and the places in its stream where something that may belong to it is missing."""
    work = _work(steps, holes)
    checks = [(runs, row) for runs in work.checks() for row in _rows(work, runs)]
    failed, passed = sum(run.failed for run in work.runs), sum(run.passed for run in work.runs)
    may_hide = sum(run.may_hide for run in work.runs)
    return SessionSignals(
        passed=passed, failed=failed, may_hide=may_hide, no_outcome=len(work.runs) - failed - passed - may_hide,
        unreadable=work.unreadable, records_missing=bool(work.missing),
        same_failures=tuple(found for _, row in checks for found in _same_failures(work, row)),
        seconds_to_pass=tuple(value for runs, row in checks for value in _seconds_to_pass(work, runs, row)),
        failures=tuple(Failure(run.end.at, run.end.errors) for run in work.runs if run.end is not None and run.failed),
    )


__all__ = [
    "MAX_COMMAND_TEXT", "MAX_ERRORS", "MAX_ERROR_TEXT", "MIN_REPEATS", "Failure", "SameFailure", "SessionSignals",
    "Step", "StepKind", "can_hide_a_failure", "error_lines", "output_digest", "read_session", "read_step",
]
