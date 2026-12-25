"""What the commands of one session show, as facts and without a verdict (spec 12.4).

``read_step`` keeps of each notification only what the report needs. ``read_session`` counts the exit codes and finds
two things: a command that failed several times in a row with the same output, and a command that failed and then ended
with 0 after a file changed. An exit code of 0 is reported as just that: a pipe, a script or a wrapper can end with 0
although something in it failed, and nothing here reads shell. Whether a session went in circles is for the reader to
say: the notifications do not show all that would be needed to be sure.

What is hidden or missing proves nothing. A partly hidden command or output is never taken for the same as another one,
and no row of failures goes across a missing record.
"""

from __future__ import annotations

import json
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
    errors: tuple[str, ...] = ()
    """Lines that name an error."""
    output: str = ""
    """Digest of all of the output, without ``NOT_COMPARED``; empty when a part of it is not there."""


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
class LaterZero:
    """One command that failed, and whose next run after a file had changed ended with 0."""

    command: str
    failures: int
    """How many runs in a row had failed before."""
    at: str
    seconds: float | None
    """Since the first of these failures; ``None`` when the clock went back."""


@dataclass(frozen=True)
class SessionSignals:
    zero: int
    failed: int
    """Any other exit code."""
    no_outcome: int
    """Commands whose result did not come, or does not say how they ended."""
    unreadable: int
    """Notifications whose text is no longer kept or lacks something. A command is counted if one of its two is not."""
    records_missing: bool
    """Something that belongs or may belong to this session is lost or not readable."""
    same_failures: tuple[SameFailure, ...]
    later_zeros: tuple[LaterZero, ...]
    failures: tuple[Failure, ...]

    @property
    def commands(self) -> int:
        return self.zero + self.failed + self.no_outcome


# --- one notification ------------------------------------------------------------------------------------------------

_ERROR = re.compile(r"(?:\w(?:Error|Exception)|(?i:\b(?:error|fatal|panic))(?:\[\w+\]| [A-Z]+\d+)?): *\S")
"""``KeyError: 'x'``, ``error: bad``, ``error[E0308]: mismatched``, ``error TS2304: Cannot find``."""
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
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")
NOT_COMPARED = (
    "colours, the time at the start of a log line, the number after the name of a source file or in a Python traceback,"
    " addresses of objects, folders under /tmp, /var/folders or a Temp folder, and the time a test runner took"
)
"""``_COLOUR`` and ``_VARIES`` in words, for the reader of the report."""
_VARIES = (  # what a machine or a test runner adds, and what an edit moves; "\0" never clashes, see output_digest
    (re.compile(
        r"^\[?\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?(?:Z|[+-]\d\d:?\d\d)?(?=\]?:? +[A-Za-z\[])"
    ), "\0"),
    (re.compile(r"\bat 0x[0-9a-f]+>", re.IGNORECASE), "at \0>"),
    (re.compile(
        r"(?<![\w./\\:-])(?:(?:/private)?(?:/tmp|/var/folders)|[A-Za-z]:[^\s:\"']*[\\/]Temp)[\\/][^\s:\"']*[\\/]",
        re.IGNORECASE,
    ), "\0/"),
    # A line of a source file. A host with the same ending and a port looks alike, which the report says.
    (re.compile(
        r"(?<![\w./\\:-])((?:[A-Za-z]:)?[\w./\\-]*\w\.(?:py|pyi|jsx?|tsx?|mjs|cjs|vue|go|rs|java|kts?|c|cc|cpp|h|hpp"
        r"|cs|rb|php|swift|scala|sql|dart|lua)):\d+(?::\d+)?(?![\w/])"
    ), "\\1:\0"),
    (re.compile(r"^(\S+\.(?:tsx?|cs|vb|fs))\(\d+,\d+\)(?=: (?:error|warning))"), "\\1:\0"),  # tsc, msbuild
    (re.compile(r'^((?:E )?\s*File "[^"]+", line )\d+\b'), "\\1\0"),  # a Python traceback
    # How long it took, only in the lines where a test runner says so.
    (re.compile(
        r"^((?:=+ )?\d+ (?:passed|failed|errors?)\b.* in )\d+(?:\.\d+)?s(?: \([\d:]+\))?((?: =+)?)$"
    ), "\\1\0\\2"),
    (re.compile(r"^(test result: .*; finished in )\d+\.\d+s$"), "\\1\0"),
    (re.compile(r"^(\s*--- (?:FAIL|PASS|SKIP): \S+) \(\d+\.\d+s\)$"), r"\1"),
    (re.compile(r"^((?:FAIL|ok)\s+\S+\s+)\d+\.\d+s$"), "\\1\0"),
    (re.compile(r"^(Time: {4,})\d+(?:\.\d+)? m?s(?:, estimated \d+ m?s)?$"), "\\1\0"),
)
_CUT = re.compile(r"\b(?:characters|chars|lines|bytes) truncated\b", re.IGNORECASE)
_MAX_LINE = 2_000
_EDITED_BY_COMMAND = "bashEditDiff"
"""Claude Code adds this to the result of a command that changed files. It says nothing about how the command ended."""


def _compared(line: str) -> str:
    line = _COLOUR.sub("", line)
    if len(line) <= _MAX_LINE:
        for pattern, instead in _VARIES:
            line = pattern.sub(instead, line)
    return line


def output_digest(text: str) -> str:
    """The same for two runs only if all they printed is the same, apart from ``NOT_COMPARED``."""
    if _HIDDEN in text or "\0" in text or _CUT.search(text) is not None:
        return ""
    whole = text.splitlines(keepends=True)
    lines = [(_compared(line), full[len(line):]) for line, full in zip(text.splitlines(), whole, strict=True)]
    return digest_bytes(json.dumps(lines).encode("ascii"))


def error_lines(text: str) -> tuple[str, ...]:
    """The lines that name an error and say something about it, as they were printed, without colours.

    A line that is partly hidden or very long, or only says that something failed, is left out. A long line is shown
    cut, with a digest of all of it, so that it stays comparable.
    """
    found: dict[str, None] = {}
    for line in text.splitlines()[1:]:  # the first one is the exit code
        line = _COLOUR.sub("", line)
        if _HIDDEN in line or len(line) > _MAX_LINE or _ERROR.search(line) is None:
            continue
        if all(word.lower() in _SAYS_NOTHING for word in _WORD.findall(line)):
            continue
        if len(line) > MAX_ERROR_TEXT:
            line = f"{line[:MAX_ERROR_TEXT - 16]}... {digest_bytes(line.encode('utf-8', 'surrogatepass'))[-12:]}"
        found[line] = None
        if len(found) == MAX_ERRORS:
            break
    return tuple(found)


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
    command, directory = _text(tool_input, "command"), _text(event.facts, "cwd_ref")
    if command is None or directory is None:
        return lost
    if not event.finished:
        return Step(
            event.sequence, event.recorded_at, StepKind.START, call,
            check=digest_bytes(canonical_json([tool, command, directory])) if _HIDDEN not in command else "",
            command=command if len(command) <= MAX_COMMAND_TEXT else command[:MAX_COMMAND_TEXT - 3] + "...",
        )
    text = _text(payload, "error") or ""
    return Step(
        event.sequence, event.recorded_at, StepKind.END, call, code=_outcome(payload),
        errors=error_lines(text), output=output_digest(text),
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
    def zero(self) -> bool:
        return self.end is not None and self.end.code == 0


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


def _later_zero(work: _Work, runs: list[tuple[Step, Step | None]], row: list[tuple[Step, Step]]) -> list[LaterZero]:
    last_start, last_end = row[-1]
    following = runs[runs.index((last_start, last_end)) + 1:]
    if not following:
        return []
    start, end = following[0]
    if end is None or end.code != 0 or not work.edited(last_end.sequence, start.sequence):
        return []
    if work.lost(row[0][0].sequence, end.sequence):
        return []
    seconds = (datetime.fromisoformat(end.at) - datetime.fromisoformat(row[0][1].at)).total_seconds()
    return [LaterZero(start.command, len(row), end.at, seconds if seconds >= 0 else None)]


def read_session(steps: Iterable[Step], holes: Iterable[tuple[int, int]]) -> SessionSignals:
    """All steps of one session, and the places in its stream where something that may belong to it is missing."""
    work = _work(steps, holes)
    checks = [(runs, row) for runs in work.checks() for row in _rows(work, runs)]
    zero, failed = sum(run.zero for run in work.runs), sum(run.failed for run in work.runs)
    return SessionSignals(
        zero=zero, failed=failed, no_outcome=len(work.runs) - failed - zero,
        unreadable=work.unreadable, records_missing=bool(work.missing),
        same_failures=tuple(found for _, row in checks for found in _same_failures(work, row)),
        later_zeros=tuple(found for runs, row in checks for found in _later_zero(work, runs, row)),
        failures=tuple(Failure(run.end.at, run.end.errors) for run in work.runs if run.end is not None and run.failed),
    )


__all__ = [
    "MAX_COMMAND_TEXT", "MAX_ERRORS", "MAX_ERROR_TEXT", "MIN_REPEATS", "NOT_COMPARED", "Failure", "LaterZero",
    "SameFailure", "SessionSignals", "Step", "StepKind", "error_lines", "output_digest", "read_session",
    "read_step",
]
