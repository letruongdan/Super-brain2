"""Red-to-green command evidence from Claude Code hook events (SP5 step 1).

The hook adds what one notification says about a shell command (``command_observation``) or about an edit inside the
checkout (``source_edit``) to the event's ``source_metadata``. Both are computed from that notification alone, never
from the disk, so a retried notification always gives the same record. ``find_red_green_pairs`` later reads captured
events and returns the pairs where one check failed, the agent edited a file, and the same check then passed. A pair
shows that order and nothing more: not that the edit caused the pass, and not that the host was verified
(``host_verified`` carries that separately).

Host behaviour behind the rules (Claude Code 2.1.353 on Windows): a failure starts with ``Exit code N``; a success
carries no exit code; a pipe hides a failure; a command past its timeout moves to the background and still reports
success; a denied command reports nothing after ``PreToolUse``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from superbrain.core._kernel_base import SHA256_DIGEST_RE, is_strict_int
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import StagedCaptureEvent

COMMAND_OBSERVATION_KEY = "command_observation"
_OBSERVATION_FIELDS = frozenset({"version", "phase", "outcome", "exit_code", "call_digest", "cwd_digest"})
SOURCE_EDIT_KEY = "source_edit"
OBSERVATION_VERSION = 1

_HARNESS_ID = "claude-code"
_SHELL_TOOLS = ("Bash", "PowerShell")
_EDIT_TOOLS = ("Edit", "Write")
_PHASES = {"PreToolUse": "before", "PostToolUse": "after", "PostToolUseFailure": "after"}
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
_PROGRAM_RE = re.compile(r"(?:.*[/\\])?([a-z]+)[0-9.]*?(?:\.exe|\.cmd|\.bat)?")
# Arguments: characters that neither Bash nor PowerShell expands, bare or between double quotes. No pipe, list,
# redirection, negation, group, variable, glob, tilde or splat can be written with them.
_ARGUMENT = r"(?:[\w./\\:=+,-]|\"[\w ./:=+,\[\]-]*\")+"
_PLAIN_COMMAND_RE = re.compile(rf"([A-Za-z0-9_./\\:-]+)(?: +{_ARGUMENT})* *")
_REDACTED = "[redacted]"  # the privacy filter's marker: two commands that differ only in a secret look the same


def is_plain_command(command: object) -> bool:
    """One run of a known check program with literal arguments, so the reported outcome is that program's own."""
    match = _PLAIN_COMMAND_RE.fullmatch(command) if isinstance(command, str) and _REDACTED not in command else None
    program = None if match is None else _PROGRAM_RE.fullmatch(match.group(1).lower())
    return program is not None and program.group(1) in _CHECK_PROGRAMS


def _outcome(event_name: str, payload: Mapping[str, object], tool_input: Mapping[str, object]
             ) -> tuple[str, int | None]:
    background = tool_input.get("run_in_background")
    if background is not None and background is not False:
        return "unknown", None
    if event_name == "PostToolUseFailure":
        error = payload.get("error")
        match = _EXIT_CODE_RE.match(error) if isinstance(error, str) else None
        if match is None or payload.get("is_interrupt") is not False or int(match.group(1)) == 0:
            return "unknown", None
        return "failed", int(match.group(1))
    response = payload.get("tool_response")
    if (
        event_name == "PostToolUse"
        and isinstance(response, Mapping)
        and response.get("interrupted") is False
        and set(response) == set(_PLAIN_RESPONSE)
        and all(isinstance(response[key], kind) for key, kind in _PLAIN_RESPONSE.items())
    ):
        return "passed", None  # the host sends no exit code with a success
    return "unknown", None


def observe_command(
    harness_id: str,
    event_name: str | None,
    payload: Mapping[str, object],
    *,
    session_ref: str | None,
    cwd_digest: str | None,
) -> dict[str, JsonValue] | None:
    """What one notification says about a shell command, or ``None`` when it is not about one.

    ``session_ref`` is ``None`` when the host named no session. The call is kept as a digest because the privacy
    filter redacts the host's own call id, which would make every call look the same.
    """
    tool_input = payload.get("tool_input")
    if (
        harness_id != _HARNESS_ID
        or event_name not in _PHASES
        or payload.get("tool_name") not in _SHELL_TOOLS
        or not isinstance(tool_input, Mapping)
    ):
        return None
    outcome, exit_code = _outcome(event_name, payload, tool_input)
    call_id = payload.get("tool_use_id")
    known_call = session_ref is not None and isinstance(call_id, str) and bool(call_id)
    return {
        "version": OBSERVATION_VERSION,
        "phase": _PHASES[event_name],
        "outcome": outcome,
        "exit_code": exit_code,
        "call_digest": digest_bytes(canonical_json([session_ref, str(call_id)])) if known_call else None,
        "cwd_digest": cwd_digest,
    }


def edited_path(harness_id: str, event_name: str | None, payload: Mapping[str, object]) -> str | None:
    """The path a finished Edit or Write names, or ``None``: text from the host, not a checked file. The host reports
    a refused edit as another event."""
    tool_input = payload.get("tool_input")
    if (
        harness_id != _HARNESS_ID
        or event_name != "PostToolUse"
        or payload.get("tool_name") not in _EDIT_TOOLS
        or not isinstance(tool_input, Mapping)
    ):
        return None
    path = tool_input.get("file_path")
    return path if isinstance(path, str) and path else None


@dataclass(frozen=True)
class CommandRun:
    """One finished command whose outcome the host stated: two consecutive events of the same call."""

    before: StagedCaptureEvent
    after: StagedCaptureEvent
    outcome: str
    exit_code: int | None
    call_digest: str
    cwd_digest: str


@dataclass(frozen=True)
class RedGreenPair:
    """The same check failed, the agent edited the checkout, and the next run of that check passed."""

    red: CommandRun
    edits: tuple[StagedCaptureEvent, ...]
    green: CommandRun

    @property
    def host_verified(self) -> bool:
        """Every event of the pair was attributed to a verified host; without this the pair verifies nothing."""
        return all(
            ev.source == "tool_observed" and ev.source_verification == "verified_host"
            for ev in (self.red.before, self.red.after, *self.edits, self.green.before, self.green.after)
        )


def _observation(event: StagedCaptureEvent, key: str) -> Mapping[str, JsonValue] | None:
    obs = event.record.source_metadata.get(key)
    if event.record.harness_id != _HARNESS_ID or not isinstance(obs, Mapping):
        return None
    version = obs.get("version")
    return obs if is_strict_int(version) and version == OBSERVATION_VERSION else None


def _shell_command(event: StagedCaptureEvent) -> str | None:
    payload = event.record.payload
    tool_input = payload.get("tool_input")
    if payload.get("tool_name") not in _SHELL_TOOLS or not isinstance(tool_input, Mapping):
        return None
    command = tool_input.get("command")
    return command if isinstance(command, str) and is_plain_command(command) else None


def _run(before: StagedCaptureEvent, after: StagedCaptureEvent) -> CommandRun | None:
    b, a = _observation(before, COMMAND_OBSERVATION_KEY), _observation(after, COMMAND_OBSERVATION_KEY)
    if b is None or a is None or set(b) != _OBSERVATION_FIELDS or set(a) != _OBSERVATION_FIELDS:
        return None
    if (b["phase"], b["outcome"], b["exit_code"], a["phase"]) != ("before", "unknown", None, "after"):
        return None
    if any(before.record.payload.get(k) != after.record.payload.get(k) for k in ("tool_name", "tool_input")):
        return None
    call, cwd, outcome, exit_code = a["call_digest"], a["cwd_digest"], a["outcome"], a["exit_code"]
    if (b["call_digest"], b["cwd_digest"]) != (call, cwd) or not (_is_digest(call) and _is_digest(cwd)):
        return None
    if outcome == "failed" and isinstance(exit_code, int) and is_strict_int(exit_code) and exit_code != 0:
        return CommandRun(before, after, "failed", exit_code, str(call), str(cwd))
    if outcome == "passed" and exit_code is None:
        return CommandRun(before, after, "passed", None, str(call), str(cwd))
    return None  # the host did not state how it ended, so it may still be running


def _is_digest(value: object) -> bool:
    return isinstance(value, str) and SHA256_DIGEST_RE.fullmatch(value) is not None


def _serial_runs(seen: Sequence[StagedCaptureEvent]) -> list[CommandRun]:
    """The runs of one command from its first event on, while each start is directly followed by its own result.

    The first event that breaks this (a denied, unfinished, background or overlapping run, or one that cannot be
    read) ends the evidence for this command: that run may still be going on, so nothing after it stands alone. A
    result without its start also discards the runs before it, because it may have overlapped them.
    """
    runs: list[CommandRun] = []
    for i in range(0, len(seen), 2):
        run = _run(seen[i], seen[i + 1]) if i + 1 < len(seen) else None
        if run is None or any(run.call_digest == earlier.call_digest for earlier in runs):
            started = _observation(seen[i], COMMAND_OBSERVATION_KEY)
            return runs if started is not None and started.get("phase") == "before" else []
        runs.append(run)
    return runs


def _segment_pairs(events: Sequence[StagedCaptureEvent]) -> Iterable[RedGreenPair]:
    """Pairs in a stretch without a missing sequence number."""
    edits = [ev for ev in events if ev.record.payload.get("tool_name") in _EDIT_TOOLS]
    checks: dict[tuple[str, str], list[StagedCaptureEvent]] = {}
    for event in events:
        command = _shell_command(event)
        if command is not None and event.record.session_ref is not None:
            checks.setdefault((event.record.session_ref, command), []).append(event)
    for (session, _), seen in checks.items():
        runs = _serial_runs(seen)
        for red, green in zip(runs, runs[1:], strict=False):
            if (red.outcome, red.exit_code, green.outcome) != ("failed", _CHECK_FAILED_EXIT_CODE, "passed"):
                continue
            if red.cwd_digest != green.cwd_digest or red.before.record.payload.get(
                "tool_name"
            ) != green.before.record.payload.get("tool_name"):
                continue
            if any(_within(ev, red.before, red.after) or _within(ev, green.before, green.after) for ev in edits):
                continue  # a file may have changed while the check ran: which version it saw is unknown
            between = tuple(
                ev for ev in edits
                if _within(ev, red.after, green.before)
                and ev.record.session_ref == session
                and _observation(ev, SOURCE_EDIT_KEY) is not None
            )
            if between:
                yield RedGreenPair(red=red, edits=between, green=green)


def _within(event: StagedCaptureEvent, start: StagedCaptureEvent, end: StagedCaptureEvent) -> bool:
    return start.record.sequence < event.record.sequence < end.record.sequence


def find_red_green_pairs(events: Iterable[StagedCaptureEvent]) -> tuple[RedGreenPair, ...]:
    """Every red-to-green pair in ``events``. Pass all captured events of the range: a missing sequence number is
    treated as a capture gap, and no pair spans a gap."""
    segments: list[list[StagedCaptureEvent]] = []
    for event in sorted(events, key=lambda ev: (ev.record.producer_stream, ev.record.sequence)):
        last = segments[-1][-1].record if segments else None
        if last is None or (last.producer_stream, last.sequence + 1) != (
            event.record.producer_stream, event.record.sequence
        ):
            segments.append([])
        segments[-1].append(event)
    pairs = [pair for segment in segments for pair in _segment_pairs(segment)]
    return tuple(sorted(pairs, key=lambda p: (p.green.after.record.producer_stream, p.green.after.record.sequence)))


__all__ = [
    "COMMAND_OBSERVATION_KEY",
    "OBSERVATION_VERSION",
    "SOURCE_EDIT_KEY",
    "CommandRun",
    "RedGreenPair",
    "edited_path",
    "find_red_green_pairs",
    "is_plain_command",
    "observe_command",
]
