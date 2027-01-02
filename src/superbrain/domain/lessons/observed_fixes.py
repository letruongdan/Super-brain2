"""Failed, edited, passed: what the hook saw around a lesson (spec 8.2). Shown to the owner; it verifies nothing.

One observed fix is a command that failed, at least one finished edit inside the checkout after it, and the next run of
the same command in the same directory, shell and session, which passed. That is an order of events. It does not say
that the edit caused the pass, nor that the command checks what the lesson claims.

Host behaviour behind the rules (Claude Code 2.1.358): a failure starts with ``Exit code N``; a success carries no exit
code and the fields of ``_PASSED``: PowerShell leaves out ``noOutputExpected``, and output too long to show adds the
fields of ``_LONG_OUTPUT``. Any other field (a background task, a timeout, a note on the exit code) leaves it unknown.
A pipe, or a PowerShell cmdlet that fails and goes on, can hide a failure: such a command may look passed, but it never
looks failed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.lesson_store import CapturedCall, CapturedGap

SHELL_TOOLS = ("Bash", "PowerShell")
_PASSED: dict[str, type] = {
    "stdout": str, "stderr": str, "interrupted": bool, "isImage": bool, "noOutputExpected": bool
}
_OPTIONAL = {"noOutputExpected"}
_LONG_OUTPUT: dict[str, type] = {"persistedOutputPath": str, "persistedOutputSize": int}
_KNOWN = {**_PASSED, **_LONG_OUTPUT}
_EXIT_CODE_RE = re.compile(r"Exit code (-?[0-9]{1,10})(?:\r?\n|\Z)")
_HIDDEN = "[redacted]"


@dataclass(frozen=True)
class ObservedFix:
    command: str
    tool: str
    exit_code: int
    failed_at: str
    passed_at: str
    edited_files: tuple[str, ...]
    """As stored: the privacy filter may have hidden a path."""
    command_partly_hidden: bool
    """The two commands may differ in the part the privacy filter hid."""
    may_be_incomplete: bool
    """A notification in this range is missing or no longer kept."""


@dataclass
class _Run:
    start: CapturedCall
    tool: str
    command: str
    end: CapturedCall | None = None
    exit_code: int | None = None  # ``None`` when the host stated no single outcome


def _text(source: JsonValue | Mapping[str, JsonValue], name: str) -> str | None:
    value = source.get(name) if isinstance(source, Mapping) else None
    return value if isinstance(value, str) else None


def _names_a_file(response: Mapping[str, JsonValue]) -> bool:
    size = response.get("persistedOutputSize")
    return bool(_text(response, "persistedOutputPath")) and isinstance(size, int) and size >= 0


def exit_code(payload: Mapping[str, JsonValue]) -> int | None:
    """How a shell command ended; ``None`` when the host did not state one outcome."""
    error, response = _text(payload, "error"), payload.get("tool_response")
    if error is not None and "tool_response" not in payload and payload.get("is_interrupt") is False:
        match = _EXIT_CODE_RE.match(error)
        return None if match is None else int(match.group(1)) or None
    if (
        "error" not in payload and isinstance(response, Mapping) and response.get("interrupted") is False
        and set(_PASSED) - _OPTIONAL <= set(response) <= set(_KNOWN)
        and all(type(value) is _KNOWN[key] for key, value in response.items())
        and (_LONG_OUTPUT.keys().isdisjoint(response) or _names_a_file(response))
    ):
        return 0
    return None


def _session_fixes(events: Sequence[CapturedCall], gaps: Sequence[CapturedGap]) -> Iterable[ObservedFix]:
    """``events`` of one session, in order."""
    open_runs: dict[str, _Run] = {}
    latest: dict[tuple[str, str, str], _Run] = {}
    pairs: list[tuple[_Run, _Run]] = []
    edits: list[tuple[int, str]] = []
    unreadable = [event.sequence for event in events if event.payload is None]
    for event in events:
        payload, call = event.payload, _text(event.facts, "call_ref")
        if payload is None or call is None:
            continue
        tool, tool_input = _text(payload, "tool_name"), payload.get("tool_input")
        if event.finished and event.facts.get("edit_inside") is True:
            path = _text(tool_input, "file_path") or _text(tool_input, "notebook_path")
            edits.append((event.sequence, path or _HIDDEN))
        elif tool in SHELL_TOOLS and event.finished:
            run = open_runs.pop(call, None)
            if run is not None:
                run.end, run.exit_code = event, exit_code(payload)
        elif tool in SHELL_TOOLS:
            command, directory = _text(tool_input, "command"), _text(event.facts, "cwd_ref")
            if command is None or directory is None:
                continue
            run = open_runs[call] = _Run(event, tool, command)
            before = latest.get((tool, command, directory))
            if before is not None:
                pairs.append((before, run))
            latest[(tool, command, directory)] = run
    for red, green in pairs:
        if red.end is None or green.end is None or not red.exit_code or green.exit_code != 0:
            continue
        files = [path for at, path in edits if red.end.sequence < at < green.start.sequence]
        if not files:
            continue
        first, last = red.start.sequence, green.end.sequence
        yield ObservedFix(
            command=red.command, tool=red.tool, exit_code=red.exit_code,
            failed_at=red.end.recorded_at, passed_at=green.end.recorded_at,
            edited_files=tuple(dict.fromkeys(files)),
            command_partly_hidden=_HIDDEN in red.command,
            may_be_incomplete=any(first <= at <= last for at in unreadable)
            or any(gap.sequence <= last and gap.sequence + gap.count > first for gap in gaps),
        )


def find_observed_fixes(events: Iterable[CapturedCall], gaps: Iterable[CapturedGap]) -> tuple[ObservedFix, ...]:
    """Newest first. An event without a session belongs to no session, so it is never part of a fix."""
    sessions: dict[tuple[str, str], list[CapturedCall]] = {}
    for event in events:
        if event.session_ref is not None:
            sessions.setdefault((event.producer_stream, event.session_ref), []).append(event)
    missing: dict[str, list[CapturedGap]] = {}
    for gap in gaps:
        missing.setdefault(gap.producer_stream, []).append(gap)
    found = [
        fix
        for (stream, _session), seen in sessions.items()
        for fix in _session_fixes(sorted(seen, key=lambda item: item.sequence), missing.get(stream, []))
    ]
    return tuple(sorted(found, key=lambda fix: fix.passed_at, reverse=True))


__all__ = ["SHELL_TOOLS", "ObservedFix", "exit_code", "find_observed_fixes"]
