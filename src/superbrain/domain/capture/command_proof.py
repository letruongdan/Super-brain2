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

from superbrain.core._kernel_base import is_strict_int
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import StagedCaptureEvent

COMMAND_OBSERVATION_KEY = "command_observation"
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
_PLAIN_RESPONSE_KEYS = frozenset({"stdout", "stderr", "interrupted", "isImage", "noOutputExpected"})
# The only characters a plain command may hold, inside quotes or not. None of them can pipe, list, redirect, negate,
# group, substitute or expand in Bash or PowerShell, so the reported status is the command's own.
_PLAIN_COMMAND_RE = re.compile(r"[\w \t./\\:=@%+,~^*?\[\]'\"-]+")
_BACKGROUND_WORD_RE = re.compile(r"\s*coproc\b")
_REDACTED = "[redacted]"  # the privacy filter's marker: two commands that differ only in a secret look the same


def is_plain_command(command: object) -> bool:
    """One simple command whose reported outcome is its own. Quoted operators are refused too, on purpose."""
    return (
        isinstance(command, str)
        and bool(command.strip())
        and _PLAIN_COMMAND_RE.fullmatch(command) is not None
        and _BACKGROUND_WORD_RE.match(command) is None
        and _REDACTED not in command
    )


def _outcome(event_name: str, payload: Mapping[str, object], tool_input: Mapping[str, object]
             ) -> tuple[str, int | None]:
    if tool_input.get("run_in_background") not in (None, False):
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
        and set(response) == _PLAIN_RESPONSE_KEYS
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
    """The file a finished Edit or Write names, or ``None``. The host reports a refused edit as another event."""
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
    """One finished command: two consecutive events of the same call."""

    before: StagedCaptureEvent
    after: StagedCaptureEvent
    outcome: str
    exit_code: int | None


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
    if b is None or a is None or (b.get("phase"), a.get("phase")) != ("before", "after"):
        return None
    if before.record.payload.get("tool_name") != after.record.payload.get("tool_name"):
        return None
    if any(not isinstance(b.get(k), str) or b.get(k) != a.get(k) for k in ("call_digest", "cwd_digest")):
        return None
    outcome, exit_code = a.get("outcome"), a.get("exit_code")
    if outcome == "failed" and is_strict_int(exit_code) and exit_code == _CHECK_FAILED_EXIT_CODE:
        return CommandRun(before, after, "failed", _CHECK_FAILED_EXIT_CODE)
    if outcome == "passed" and exit_code is None:
        return CommandRun(before, after, "passed", None)
    return None


def _same_place(red: CommandRun, green: CommandRun) -> bool:
    def _place(run: CommandRun) -> tuple[object, object]:
        obs = _observation(run.before, COMMAND_OBSERVATION_KEY) or {}
        return run.before.record.payload.get("tool_name"), obs.get("cwd_digest")

    return _place(red) == _place(green)


def _segment_pairs(events: Sequence[StagedCaptureEvent]) -> Iterable[RedGreenPair]:
    """Pairs in a stretch without a missing sequence number.

    A pair is four consecutive events of one command in one session. Any other event of that command between them,
    whatever it reports, means another run came in between or overlapped, and there is no pair.
    """
    edits = [ev for ev in events if _observation(ev, SOURCE_EDIT_KEY) is not None]
    checks: dict[tuple[str, str], list[StagedCaptureEvent]] = {}
    for event in events:
        command = _shell_command(event)
        if command is not None and event.record.session_ref is not None:
            checks.setdefault((event.record.session_ref, command), []).append(event)
    for (session, _), seen in checks.items():
        for i in range(len(seen) - 3):
            red, green = _run(seen[i], seen[i + 1]), _run(seen[i + 2], seen[i + 3])
            if red is None or green is None or (red.outcome, green.outcome) != ("failed", "passed"):
                continue
            first, failed, started, last = (ev.record.sequence for ev in seen[i : i + 4])
            near = [ev for ev in edits if first < ev.record.sequence < last]
            between = tuple(ev for ev in near if failed < ev.record.sequence < started)
            if len(between) != len(near):
                continue  # a file changed while the check ran: which version it saw is unknown
            own = tuple(ev for ev in between if ev.record.session_ref == session)
            if own and _same_place(red, green):
                yield RedGreenPair(red=red, edits=own, green=green)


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
