"""Red-to-green command evidence from Claude Code hook events (SP5 step 1).

The hook records what the host said about one shell command as ``command_observation`` in the event's
``source_metadata``. ``find_red_green_pairs`` later reads captured events and returns the pairs where one check
failed, the source changed, and the same check then passed. A pair shows that order and nothing more: not that the
change caused the pass, and not that the host was verified (``host_verified`` carries that separately).

Host behaviour behind the rules (Claude Code 2.1.353 on Windows): a failure starts with ``Exit code N``; a success
carries no exit code; a pipe hides a failure; a command past its timeout moves to the background and still reports
success; a denied command reports nothing after ``PreToolUse``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from superbrain.core._kernel_base import is_strict_int
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import StagedCaptureEvent

COMMAND_OBSERVATION_KEY = "command_observation"
COMMAND_OBSERVATION_VERSION = 1

_HARNESS_ID = "claude-code"
_SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
_PHASES = {"PreToolUse": "before", "PostToolUse": "after", "PostToolUseFailure": "after"}
_CHECK_FAILED_EXIT_CODE = 1
_EXIT_CODE_RE = re.compile(r"Exit code (-?[0-9]{1,10})(?:\r?\n|\Z)")
# A finished foreground command carries exactly these. A background task, a timeout or a reinterpreted exit code adds
# a field, so an unknown field means the outcome is unknown.
_PLAIN_RESPONSE_KEYS = frozenset({"stdout", "stderr", "interrupted", "isImage", "noOutputExpected"})
# Pipes, lists, redirections, substitutions, and line continuations: the status would not be the check's own.
_COMPOUND_RE = re.compile(r"[|&;<>`\r\n]|\$\(|^\s*!")
_REDACTED = "[redacted]"  # the privacy filter's marker: two commands that differ only in a secret look the same


def is_plain_command(command: object) -> bool:
    """One simple command whose reported outcome is its own. Quoted operators are refused too, on purpose."""
    return (
        isinstance(command, str)
        and bool(command.strip())
        and _COMPOUND_RE.search(command) is None
        and _REDACTED not in command
    )


def is_observable_command(harness_id: str, event_name: str | None, payload: Mapping[str, object]) -> bool:
    """Whether this host event belongs to a command that could ever be evidence; only these cost a source snapshot."""
    tool_input = payload.get("tool_input")
    return (
        harness_id == _HARNESS_ID
        and event_name in _PHASES
        and payload.get("tool_name") in _SHELL_TOOLS
        and isinstance(tool_input, Mapping)
        and tool_input.get("run_in_background") in (None, False)
        and is_plain_command(tool_input.get("command"))
    )


def _outcome(event_name: str, payload: Mapping[str, object]) -> tuple[str, int | None]:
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
        and set(response) <= _PLAIN_RESPONSE_KEYS
    ):
        return "passed", None  # the host sends no exit code with a success
    return "unknown", None


def observe_command(
    event_name: str,
    payload: Mapping[str, object],
    *,
    cwd_digest: str,
    source_snapshot: str | None,
    snapshot_error: str | None,
) -> dict[str, JsonValue]:
    """What the hook records for an observable command event."""
    outcome, exit_code = _outcome(event_name, payload)
    return {
        "version": COMMAND_OBSERVATION_VERSION,
        "phase": _PHASES[event_name],
        "outcome": outcome,
        "exit_code": exit_code,
        "cwd_digest": cwd_digest,
        "source_snapshot": source_snapshot,
        "snapshot_error": snapshot_error,
    }


@dataclass(frozen=True)
class CommandRun:
    """One finished command: its ``before`` and ``after`` events agree on the source and the working directory."""

    before: StagedCaptureEvent
    after: StagedCaptureEvent
    outcome: str
    exit_code: int | None
    source_snapshot: str


@dataclass(frozen=True)
class RedGreenPair:
    """The same check failed on one source snapshot and passed on a later, different one."""

    red: CommandRun
    green: CommandRun

    @property
    def host_verified(self) -> bool:
        """Every event of the pair was attributed to a verified host; without this the pair verifies nothing."""
        return all(
            ev.source == "tool_observed" and ev.source_verification == "verified_host"
            for run in (self.red, self.green)
            for ev in (run.before, run.after)
        )


_CheckKey = tuple[str, str, str, str]


def _observation(event: StagedCaptureEvent) -> Mapping[str, JsonValue] | None:
    obs = event.record.source_metadata.get(COMMAND_OBSERVATION_KEY)
    if not isinstance(obs, Mapping) or obs.get("version") != COMMAND_OBSERVATION_VERSION:
        return None
    return obs


def _check_key(event: StagedCaptureEvent, obs: Mapping[str, JsonValue]) -> _CheckKey | None:
    record = event.record
    tool = record.payload.get("tool_name")
    tool_input = record.payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, Mapping) else None
    cwd = obs.get("cwd_digest")
    if (
        record.harness_id != _HARNESS_ID
        or record.session_ref is None
        or not isinstance(tool, str)
        or not isinstance(command, str)
        or not is_plain_command(command)
        or not isinstance(cwd, str)
    ):
        return None
    return record.session_ref, tool, command, cwd


def _finished_run(
    before: tuple[StagedCaptureEvent, _CheckKey] | None, after: StagedCaptureEvent, key: _CheckKey
) -> CommandRun | None:
    obs = _observation(after)
    if before is None or before[1] != key or obs is None:
        return None
    before_obs = _observation(before[0])
    snapshot = obs.get("source_snapshot")
    if before_obs is None or not isinstance(snapshot, str) or before_obs.get("source_snapshot") != snapshot:
        return None  # not measured, or the source changed while the check ran
    outcome, exit_code = obs.get("outcome"), obs.get("exit_code")
    if outcome == "failed" and is_strict_int(exit_code) and exit_code == _CHECK_FAILED_EXIT_CODE:
        return CommandRun(before[0], after, "failed", _CHECK_FAILED_EXIT_CODE, snapshot)
    if outcome == "passed":
        return CommandRun(before[0], after, "passed", None, snapshot)
    return None


def _stream_pairs(events: Sequence[StagedCaptureEvent]) -> Iterable[RedGreenPair]:
    started: dict[tuple[str, str], tuple[StagedCaptureEvent, _CheckKey]] = {}
    last: dict[_CheckKey, CommandRun | None] = {}
    expected: int | None = None
    for event in events:
        if expected is not None and event.record.sequence != expected:
            started.clear()  # something was not captured here: nothing before it can be joined to anything after it
            last.clear()
        expected = event.record.sequence + 1
        obs = _observation(event)
        key = None if obs is None else _check_key(event, obs)
        call_id = event.record.payload.get("tool_use_id")
        if obs is None or key is None or not isinstance(call_id, str) or not call_id:
            continue
        if obs.get("phase") == "before":
            started[(key[0], call_id)] = (event, key)
            continue
        run = _finished_run(started.pop((key[0], call_id), None), event, key)
        red = last.get(key)
        last[key] = run  # an unusable run in between breaks the pair as well
        if (
            run is not None
            and run.outcome == "passed"
            and red is not None
            and red.outcome == "failed"
            and red.after.record.sequence < run.before.record.sequence
            and red.source_snapshot != run.source_snapshot
        ):
            yield RedGreenPair(red=red, green=run)


def find_red_green_pairs(events: Iterable[StagedCaptureEvent]) -> tuple[RedGreenPair, ...]:
    """Every red-to-green pair in ``events``. Pass all captured events of the range: a missing sequence number is
    treated as a capture gap, and no pair spans a gap."""
    streams: dict[str, list[StagedCaptureEvent]] = {}
    for event in events:
        streams.setdefault(event.record.producer_stream, []).append(event)
    return tuple(
        pair
        for name in sorted(streams)
        for pair in _stream_pairs(sorted(streams[name], key=lambda ev: ev.record.sequence))
    )


__all__ = [
    "COMMAND_OBSERVATION_KEY",
    "CommandRun",
    "RedGreenPair",
    "find_red_green_pairs",
    "is_observable_command",
    "is_plain_command",
    "observe_command",
]
