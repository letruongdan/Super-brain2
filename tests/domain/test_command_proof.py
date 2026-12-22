"""SP5 step 1: which captured commands form a red-to-green pair. Payloads follow what Claude Code 2.1.353 sent on
Windows in the 2026-12-22 probe."""

from __future__ import annotations

from typing import Any

import pytest

from superbrain.application._privacy_rules import REDACTED
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.domain.capture import command_proof
from superbrain.domain.capture.command_proof import (
    COMMAND_OBSERVATION_KEY,
    find_red_green_pairs,
    is_observable_command,
    is_plain_command,
    observe_command,
)
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent

_OK = {"stdout": "check ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
_RED: dict[str, Any] = {"error": "Exit code 1\nAssertionError", "is_interrupt": False}
_GREEN: dict[str, Any] = {"tool_response": _OK}


class _Stream:
    """Builds the event stream one checkout's hook would produce."""

    def __init__(self) -> None:
        self.events: list[StagedCaptureEvent] = []
        self.seq = 0

    def add(self, name: str, payload: dict[str, Any], snapshot: str | None, *, session: str = "s1", cwd: str = "/r",
            harness: str = "claude-code", verified: bool = True) -> None:
        self.seq += 1
        meta: dict[str, Any] = {}
        if is_observable_command(harness, name, payload):
            meta[COMMAND_OBSERVATION_KEY] = observe_command(
                name, payload, cwd_digest=digest_bytes(cwd.encode()),
                source_snapshot=None if snapshot is None else digest_bytes(snapshot.encode()),
                snapshot_error="timeout" if snapshot is None else None)
        record = CaptureEventRecord(
            event_id=f"ev-{self.seq}", producer_stream="hook-1", sequence=self.seq, harness_id=harness,
            kind="command_result", recorded_at="2026-12-22T15:00:00Z", payload=payload,
            session_ref=digest_bytes(session.encode()), source_metadata=meta)
        body = canonical_json(record.payload)
        self.events.append(StagedCaptureEvent(
            record, body, digest_bytes(body), "tool_observed" if verified else "unknown",
            "verified_host" if verified else "unverified"))

    def run(self, result: dict[str, Any], snapshot: str | None, *, command: str = "python check.py",
            tool: str = "Bash", after: str | None = None, extra_input: dict[str, Any] | None = None,
            **kw: Any) -> None:
        call = {"tool_name": tool, "tool_use_id": f"toolu_{self.seq}",
                "tool_input": {"command": command, **(extra_input or {})}}
        self.add("PreToolUse", call, snapshot, **kw)
        name = "PostToolUseFailure" if "error" in result else "PostToolUse"
        self.add(name, {**call, **result}, snapshot if after is None else after, **kw)


def _pairs(stream: _Stream) -> int:
    return len(find_red_green_pairs(stream.events))


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_a_failed_check_then_a_source_change_then_the_same_check_passing_is_one_pair(tool: str) -> None:
    s = _Stream()
    s.run(_RED, "before", tool=tool)
    s.add("PostToolUse", {"tool_name": "Edit", "tool_use_id": "toolu_edit", "tool_input": {}}, None)
    s.run(_GREEN, "after", tool=tool)
    [pair] = find_red_green_pairs(s.events)
    assert (pair.red.outcome, pair.red.exit_code, pair.red.source_snapshot) == ("failed", 1, digest_bytes(b"before"))
    assert (pair.green.outcome, pair.green.exit_code) == ("passed", None)  # the host never states the zero
    assert pair.green.source_snapshot == digest_bytes(b"after")
    assert pair.host_verified
    s.run(_GREEN, "later", tool=tool)  # a second pass has no failure of its own
    assert _pairs(s) == 1


def test_an_unverified_host_is_reported_on_the_pair() -> None:
    s = _Stream()
    s.run(_RED, "before")
    s.run(_GREEN, "after", verified=False)
    [pair] = find_red_green_pairs(s.events)
    assert not pair.host_verified


@pytest.mark.parametrize(
    ("red", "green"),
    [
        pytest.param({"error": "Exit code 2\ncan't open file", "is_interrupt": False}, _GREEN, id="missing-script"),
        pytest.param({"error": "Exit code 127\nnot found", "is_interrupt": False}, _GREEN, id="missing-command"),
        pytest.param({"error": "Exit code 1\n", "is_interrupt": True}, _GREEN, id="interrupted-failure"),
        pytest.param({"error": "Exit code 1\n"}, _GREEN, id="no-interrupt-flag"),
        pytest.param({"error": "Exit code 0\n", "is_interrupt": False}, _GREEN, id="failure-with-zero"),
        pytest.param({"error": "spawn failed: Exit code 1", "is_interrupt": False}, _GREEN, id="code-not-first"),
        pytest.param({"error": "Exit code 12x", "is_interrupt": False}, _GREEN, id="malformed-code"),
        pytest.param({"error": {"text": "Exit code 1"}, "is_interrupt": False}, _GREEN, id="error-not-text"),
        pytest.param(_RED, {"tool_response": {**_OK, "interrupted": True}}, id="interrupted-pass"),
        pytest.param(_RED, {"tool_response": {**_OK, "backgroundTaskId": "b0"}}, id="moved-to-background"),
        pytest.param(_RED, {"tool_response": {**_OK, "timedOutAfterMs": 3000}}, id="timed-out"),
        pytest.param(_RED, {"tool_response": {**_OK, "returnCodeInterpretation": "No matches"}}, id="reinterpreted"),
        pytest.param(_RED, {"tool_response": "check ok"}, id="response-not-an-object"),
        pytest.param(_RED, {"tool_response": {"stdout": "ok"}}, id="response-without-interrupted"),
        pytest.param(_RED, {}, id="no-response"),
    ],
)
def test_an_outcome_the_host_did_not_state_plainly_is_not_evidence(red: dict[str, Any], green: dict[str, Any]) -> None:
    s = _Stream()
    s.run(red, "before")
    s.run(green, "after")
    assert _pairs(s) == 0


def _unchanged(s: _Stream) -> None:
    s.run(_RED, "same")
    s.run(_GREEN, "same")


def _no_snapshot(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, None)


def _check_edits_source(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after", after="after-and-more")


def _other_command(s: _Stream) -> None:
    s.run(_RED, "before", command="pytest tests/a.py")
    s.run(_GREEN, "after", command="pytest tests/a.py -k one")


def _other_shell(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after", tool="PowerShell")


def _other_cwd(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after", cwd="/r/sub")


def _other_session(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after", session="s2")


def _green_first(s: _Stream) -> None:
    s.run(_GREEN, "before")
    s.run(_RED, "after")


def _unknown_between(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run({"tool_response": {**_OK, "timedOutAfterMs": 1}}, "mid")
    s.run(_GREEN, "after")


def _background(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after", extra_input={"run_in_background": True})


def _capture_gap(s: _Stream) -> None:
    s.run(_RED, "before")
    s.seq += 1  # one sequence number was a CaptureGap
    s.run(_GREEN, "after")


def _denied(s: _Stream) -> None:
    s.run(_RED, "before")
    s.run(_GREEN, "after")
    del s.events[-1]  # nothing follows PreToolUse


def _codex(s: _Stream) -> None:
    s.run(_RED, "before", harness="codex")
    s.run(_GREEN, "after", harness="codex")


@pytest.mark.parametrize(
    "build",
    [_unchanged, _no_snapshot, _check_edits_source, _other_command, _other_shell, _other_cwd, _other_session,
     _green_first, _unknown_between, _background, _capture_gap, _denied, _codex],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_broken_link_between_the_two_runs_is_not_a_pair(build: Any) -> None:
    s = _Stream()
    build(s)
    assert _pairs(s) == 0
    s.run(_RED, "x1")  # the same stream still yields a pair afterwards: the rejection was not for lack of input
    s.run(_GREEN, "x2")
    assert _pairs(s) == 1


@pytest.mark.parametrize(
    "command",
    ["python check.py | cat", "cd x && pytest", "pytest || true", "pytest; true", "pytest &", "pytest > out.txt",
     "pytest < in.txt", "pytest $(cat args)", "pytest `cat args`", "pytest\ntrue", "! pytest", " ", "",
     f"pytest --key {REDACTED}", 'pytest -k "a|b"'],
)
def test_a_compound_or_redacted_command_is_never_evidence(command: str) -> None:
    assert not is_plain_command(command)
    s = _Stream()
    s.run(_RED, "before", command=command)
    s.run(_GREEN, "after", command=command)
    assert _pairs(s) == 0


@pytest.mark.parametrize("command", ["python check.py", 'pytest -k "not (a or b)"', "CI=1 npm test", "go test ./..."])
def test_a_single_command_is_plain(command: str) -> None:
    assert is_plain_command(command)


def test_the_redaction_marker_is_the_privacy_filters_own() -> None:
    assert command_proof._REDACTED == REDACTED
