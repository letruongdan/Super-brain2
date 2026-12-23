"""Red-to-green command evidence, read from captured Claude Code events (SP5 step 1).

``find_red_green_pairs`` returns the pairs where one check failed, the agent edited a file, and the next run of the
same check passed. It reads only what the store already holds, so the hook records nothing extra for
it. A pair shows that order and nothing more: not that the edit caused the pass, not that both runs started in the
same directory (the store does not keep it). ``host_verified`` and ``edit_in_checkout`` say what else is known.

Host behaviour behind the rules (Claude Code 2.1.353 on Windows): a failure starts with ``Exit code N``; a success
carries no exit code; a pipe hides a failure; a command past its timeout moves to the background and still reports
success; a denied command reports nothing after ``PreToolUse``. The privacy filter hides the host's call id, so a
result is tied to its start only by being the very next event of that command.
"""

from __future__ import annotations

import os
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import StagedCaptureEvent

_HARNESS_ID = "claude-code"
_SHELL_TOOLS = ("Bash", "PowerShell")
_EDIT_TOOLS = ("Edit", "Write")
_START, _RESULT = "tool_use", "command_result"  # event kinds the adapter gives PreToolUse and both result events
_CHECK_FAILED_EXIT_CODE = 1
# The host cuts ``error`` near 10,000 characters, so a line that ends the text is a complete line.
_EXIT_CODE_RE = re.compile(r"Exit code (-?[0-9]{1,10})(?:\r?\n|\Z)")
# A finished foreground command carries exactly these. A background task, a timeout or a reinterpreted exit code adds
# a field, so any other set of fields means the outcome is unknown.
_PLAIN_RESPONSE: dict[str, type] = {
    "stdout": str, "stderr": str, "interrupted": bool, "isImage": bool, "noOutputExpected": bool
}
# Programs whose exit status states a check's result, by file name without directory, version or Windows extension.
# Anything else, a shell keyword or builtin included, gives no evidence.
_CHECK_PROGRAMS = frozenset(
    "python py pytest uv tox nox ruff mypy node npm npx pnpm yarn bun deno jest vitest tsc eslint go cargo make ctest "
    "dotnet mvn mvnw gradle gradlew bundle rake rspec phpunit".split()
)
_PROGRAM_RE = re.compile(r"(?:.*/)?([a-z]+)[0-9.]*?(?:\.exe|\.cmd|\.bat)?")
# Arguments: characters that neither Bash nor PowerShell changes, bare or between double quotes. No backslash (Bash
# drops it), pipe, list, redirection, negation, group, variable, glob, tilde or splat can be written with them.
_ARGUMENT = r"(?:[\w./:=+,-]|\"[\w ./:=+,\[\]-]*\")+"
_PLAIN_COMMAND_RE = re.compile(rf"([A-Za-z0-9_./:-]+)(?: +{_ARGUMENT})* *")
# Anything that may move the session's shell to another directory, even inside a longer command.
_MOVES_RE = re.compile(r"(?i)(?<![\w-])(?:cd|chdir|sl|pushd|popd|(?:set|push|pop)-location)(?![\w-])")
_REDACTED = "[redacted]"  # the privacy filter's marker: two commands that differ only in a secret look the same


def is_plain_command(command: object) -> bool:
    """One run of a known check program with literal arguments, so the reported outcome is that program's own."""
    match = _PLAIN_COMMAND_RE.fullmatch(command) if isinstance(command, str) and _REDACTED not in command else None
    program = None if match is None else _PROGRAM_RE.fullmatch(match.group(1).lower())
    return program is not None and program.group(1) in _CHECK_PROGRAMS


@dataclass(frozen=True)
class CommandRun:
    """One finished command whose outcome the host stated: two consecutive events of the same call."""

    before: StagedCaptureEvent
    after: StagedCaptureEvent
    exit_code: int | None
    """The failed run's exit code, or ``None`` for a run that passed: the host sends no code with a success."""


@dataclass(frozen=True)
class RedGreenPair:
    """The same check failed, the agent edited a file, and the next run of that check passed."""

    red: CommandRun
    edits: tuple[StagedCaptureEvent, ...]
    green: CommandRun
    edit_in_checkout: bool
    """At least one edit is known to lie in the checkout. The privacy filter hides most absolute paths; an edit whose
    path it hid is listed in ``edits`` but may have been anywhere."""

    @property
    def host_verified(self) -> bool:
        """Every event of the pair was attributed to a verified host; without this the pair verifies nothing."""
        return all(
            ev.source == "tool_observed" and ev.source_verification == "verified_host"
            for ev in (self.red.before, self.red.after, *self.edits, self.green.before, self.green.after)
        )


def _tool_input(event: StagedCaptureEvent, tools: tuple[str, ...]) -> Mapping[str, JsonValue] | None:
    payload = event.record.payload
    tool_input = payload.get("tool_input")
    known = event.record.harness_id == _HARNESS_ID and payload.get("tool_name") in tools
    return tool_input if known and isinstance(tool_input, Mapping) else None


def _shell_command(event: StagedCaptureEvent) -> str | None:
    tool_input = _tool_input(event, _SHELL_TOOLS)
    command = None if tool_input is None else tool_input.get("command")
    return command if isinstance(command, str) else None


def _exit_code(payload: Mapping[str, JsonValue]) -> int | None:
    """The code of a plain failure, 0 for a plain success, ``None`` when the host did not state one outcome."""
    error, response = payload.get("error"), payload.get("tool_response")
    if isinstance(error, str) and "tool_response" not in payload and payload.get("is_interrupt") is False:
        match = _EXIT_CODE_RE.match(error)
        code = 0 if match is None else int(match.group(1))
        return code if code != 0 else None
    if (
        isinstance(response, Mapping)
        and "error" not in payload
        and "is_interrupt" not in payload
        and response.get("interrupted") is False
        and set(response) == set(_PLAIN_RESPONSE)
        and all(isinstance(response[key], kind) for key, kind in _PLAIN_RESPONSE.items())
    ):
        return 0
    return None


def _run(before: StagedCaptureEvent, after: StagedCaptureEvent) -> CommandRun | None:
    if (before.record.kind, after.record.kind) != (_START, _RESULT):
        return None
    start, result = before.record.payload, after.record.payload
    tool_input = start["tool_input"]
    assert isinstance(tool_input, Mapping)
    if tool_input.get("run_in_background", False) is not False:
        return None
    if any(canonical_json(start.get(k)) != canonical_json(result.get(k)) for k in ("tool_input", "tool_use_id")):
        return None  # canonical text, because Python calls 0 and False equal
    code = _exit_code(result)
    return None if code is None else CommandRun(before, after, code or None)


def _serial_runs(seen: Sequence[StagedCaptureEvent]) -> list[CommandRun]:
    """Every run of one command, or none of them.

    Each start must be directly followed by its own result. One event that breaks this (a denied, unfinished,
    background or overlapping run, a result without its start) means some run may have lasted longer than it looks,
    before or after that event, so the command gives no evidence at all in this stretch.
    """
    if len(seen) % 2:
        return []
    runs = [_run(seen[i], seen[i + 1]) for i in range(0, len(seen), 2)]
    return [run for run in runs if run is not None] if None not in runs else []


def _edit_place(event: StagedCaptureEvent, root: str) -> bool | None:
    """Where a finished Edit or Write landed: ``True`` under ``root``, compared as text; ``None`` when the filter hid
    the path; ``False`` for anywhere else and for an event that is no finished edit."""
    tool_input = _tool_input(event, _EDIT_TOOLS)
    path = None if tool_input is None else tool_input.get("file_path")
    if event.record.kind != _RESULT or "error" in event.record.payload or not isinstance(path, str):
        return False
    if _REDACTED in path:
        return None
    inside = os.path.normcase(os.path.normpath(path)).startswith(root)
    return inside and path.isprintable()


def _between(positions: Sequence[int], start: StagedCaptureEvent, end: StagedCaptureEvent) -> slice:
    return slice(bisect_right(positions, start.record.sequence), bisect_left(positions, end.record.sequence))


def _stretch_pairs(events: Sequence[StagedCaptureEvent], root: str, no_session: str) -> Iterable[RedGreenPair]:
    """Pairs in a stretch without a missing sequence number."""
    edits = [ev for ev in events if ev.record.payload.get("tool_name") in _EDIT_TOOLS]
    edited_at = [ev.record.sequence for ev in edits]
    moved_at: dict[str, list[int]] = {}
    checks: dict[tuple[str, str, str], list[StagedCaptureEvent]] = {}
    for event in events:
        command, session = _shell_command(event), event.record.session_ref
        if command is None or session is None or session == no_session:
            continue
        if is_plain_command(command):
            checks.setdefault((session, str(event.record.payload["tool_name"]), command), []).append(event)
        elif _MOVES_RE.search(command):
            moved_at.setdefault(session, []).append(event.record.sequence)
    for (session, _tool, _command), seen in checks.items():
        runs = _serial_runs(seen)
        moves = moved_at.get(session, [])
        for red, green in zip(runs, runs[1:], strict=False):
            if (red.exit_code, green.exit_code) != (_CHECK_FAILED_EXIT_CODE, None):
                continue
            if any(edited_at[_between(edited_at, run.before, run.after)] for run in (red, green)):
                continue  # a file may have changed while the check ran: which version it saw is unknown
            if moves[_between(moves, red.before, green.after)]:
                continue  # the two runs may have checked different directories
            between = edits[_between(edited_at, red.after, green.before)]
            places = [(ev, _edit_place(ev, root)) for ev in between if ev.record.session_ref == session]
            changed = tuple(ev for ev, place in places if place is not False)
            if changed:
                yield RedGreenPair(red, changed, green, edit_in_checkout=any(place for _, place in places))


def find_red_green_pairs(events: Iterable[StagedCaptureEvent], *, checkout_root: str) -> tuple[RedGreenPair, ...]:
    """Every red-to-green pair in ``events``, in stream order.

    Pass all captured events of the range: no pair spans a missing sequence number, and a repeated one counts as
    missing. ``checkout_root`` is the checkout's resolved path on this machine, as the hook that sent the events saw
    it.
    """
    root = os.path.normcase(os.path.normpath(checkout_root)).rstrip(os.sep) + os.sep
    # What the hook writes when the host named no session: such events cannot be tied to each other.
    no_session = digest_bytes(f"hook-session:{_HARNESS_ID}:{checkout_root}:anonymous".encode())
    placed: dict[tuple[str, int], list[StagedCaptureEvent]] = {}
    for event in events:
        placed.setdefault((event.record.producer_stream, event.record.sequence), []).append(event)
    stretches: list[list[StagedCaptureEvent]] = [[]]
    previous: tuple[str, int] | None = None
    for place in sorted(place for place, found in placed.items() if len(found) == 1):
        if previous != (place[0], place[1] - 1):
            stretches.append([])
        stretches[-1].append(placed[place][0])
        previous = place
    pairs = [pair for stretch in stretches for pair in _stretch_pairs(stretch, root, no_session)]
    return tuple(sorted(pairs, key=lambda p: (p.green.after.record.producer_stream, p.green.after.record.sequence)))


__all__ = ["CommandRun", "RedGreenPair", "find_red_green_pairs", "is_plain_command"]
