"""SP5 step 1: which captured commands form a red-to-green pair. Payloads follow what Claude Code 2.1.353 sent on
Windows in the 2026-12-22 probe."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from superbrain.application._privacy_rules import REDACTED
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.domain.capture import command_proof
from superbrain.domain.capture.command_proof import (
    COMMAND_OBSERVATION_KEY,
    SOURCE_EDIT_KEY,
    edited_path,
    find_red_green_pairs,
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

    def add(self, name: str, payload: dict[str, Any], *, session: str | None = "s1", cwd: str | None = "/r",
            harness: str = "claude-code", verified: bool = True) -> None:
        self.seq += 1
        ref = digest_bytes((session or "anonymous").encode())
        observed = observe_command(harness, name, payload, session_ref=None if session is None else ref,
                                   cwd_digest=None if cwd is None else digest_bytes(cwd.encode()))
        meta: dict[str, Any] = {} if observed is None else {COMMAND_OBSERVATION_KEY: observed}
        if session is not None and edited_path(harness, name, payload) is not None:
            meta[SOURCE_EDIT_KEY] = {"version": 1}
        record = CaptureEventRecord(
            event_id=f"ev-{self.seq}", producer_stream="hook-1", sequence=self.seq, harness_id=harness,
            kind="command_result", recorded_at="2026-12-22T15:00:00Z", payload=payload,
            session_ref=ref, source_metadata=meta)
        body = canonical_json(record.payload)
        self.events.append(StagedCaptureEvent(
            record, body, digest_bytes(body), "tool_observed" if verified else "unknown",
            "verified_host" if verified else "unverified"))

    def start(self, *, command: str = "python check.py", tool: str = "Bash", call_id: Any = None,
              extra_input: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
        call = {"tool_name": tool, "tool_use_id": f"toolu_{self.seq}" if call_id is None else call_id,
                "tool_input": {"command": command, **(extra_input or {})}}
        self.add("PreToolUse", call, **kw)
        return call

    def finish(self, call: dict[str, Any], result: dict[str, Any], **kw: Any) -> None:
        self.add("PostToolUseFailure" if "error" in result else "PostToolUse", {**call, **result}, **kw)

    def run(self, result: dict[str, Any], *, command: str = "python check.py", tool: str = "Bash",
            call_id: Any = None, extra_input: dict[str, Any] | None = None, **kw: Any) -> None:
        call = self.start(command=command, tool=tool, call_id=call_id, extra_input=extra_input, **kw)
        self.finish(call, result, **kw)

    def edit(self, tool: str = "Edit", name: str = "PostToolUse", **kw: Any) -> None:
        self.add(name, {"tool_name": tool, "tool_use_id": "toolu_edit", "tool_input": {"file_path": "/r/calc.py"}},
                 **kw)

    def tamper(self, index: int, *, key: str = COMMAND_OBSERVATION_KEY, drop: str = "", **fields: Any) -> None:
        """Change stored observation fields, as an older or damaged record could hold them."""
        record = self.events[index].record
        observed = {**record.source_metadata[key], **fields}  # type: ignore[dict-item]
        observed.pop(drop, None)
        self.events[index] = replace(self.events[index], record=replace(record, source_metadata={key: observed}))


def _pairs(stream: _Stream) -> int:
    return len(find_red_green_pairs(stream.events))


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
@pytest.mark.parametrize("edit", ["Edit", "Write"])
def test_a_failed_check_then_an_edit_then_the_same_check_passing_is_one_pair(tool: str, edit: str) -> None:
    s = _Stream()
    s.run(_RED, tool=tool)
    s.edit(edit)
    s.run(_GREEN, tool=tool)
    [pair] = find_red_green_pairs(reversed(s.events))
    assert (pair.red.outcome, pair.red.exit_code) == ("failed", 1)
    assert (pair.green.outcome, pair.green.exit_code) == ("passed", None)  # the host never states the zero
    assert [e.record.sequence for e in pair.edits] == [3]
    assert pair.host_verified
    s.edit(edit)
    s.run(_GREEN, tool=tool)  # a second pass has no failure of its own
    assert _pairs(s) == 1


@pytest.mark.parametrize("unverified", ["red", "edit", "green"])
def test_an_unverified_host_is_reported_on_the_pair(unverified: str) -> None:
    s = _Stream()
    s.run(_RED, verified=unverified != "red")
    s.edit(verified=unverified != "edit")
    s.run(_GREEN, verified=unverified != "green")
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
        pytest.param(_RED, {"tool_response": {"interrupted": False}}, id="response-missing-fields"),
        pytest.param(_RED, {"tool_response": {**_OK, "stdout": None}}, id="response-wrong-type"),
        pytest.param(_RED, {"tool_response": {**_OK, "isImage": 42}}, id="response-wrong-flag"),
        pytest.param(_RED, {}, id="no-response"),
    ],
)
def test_an_outcome_the_host_did_not_state_plainly_is_not_evidence(red: dict[str, Any], green: dict[str, Any]) -> None:
    s = _Stream()
    s.run(red)
    s.edit()
    s.run(green)
    assert _pairs(s) == 0


def _no_edit(s: _Stream) -> None:
    s.run(_RED)
    s.run(_GREEN)


def _refused_edit(s: _Stream) -> None:
    s.run(_RED)
    s.edit(name="PostToolUseFailure")
    s.edit(name="PreToolUse")
    s.run(_GREEN)


def _edit_in_another_session(s: _Stream) -> None:
    s.run(_RED)
    s.edit(session="s2")
    s.run(_GREEN)


def _edit_during_the_check(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    call = s.start()
    s.edit(session="s2")
    s.finish(call, _GREEN)


def _edit_during_the_failed_check(s: _Stream) -> None:
    call = s.start()
    s.edit()
    s.finish(call, _RED)
    s.edit()
    s.run(_GREEN)


def _between(s: _Stream, green: dict[str, Any] | None = None, **kw: Any) -> None:
    s.run(_RED)
    s.edit()
    s.run(_GREEN if green is None else green, **kw)


def _other_command(s: _Stream) -> None:
    _between(s, command="python check.py -v")


def _other_shell(s: _Stream) -> None:
    _between(s, tool="PowerShell")


def _other_cwd(s: _Stream) -> None:
    _between(s, cwd="/r/sub")


def _unknown_cwd(s: _Stream) -> None:
    s.run(_RED, cwd=None)
    s.edit()
    s.run(_GREEN, cwd=None)


def _other_session(s: _Stream) -> None:
    _between(s, session="s2")


def _no_session(s: _Stream) -> None:
    s.run(_RED, session=None)
    s.edit(session=None)
    s.run(_GREEN, session=None)


def _green_first(s: _Stream) -> None:
    s.run(_GREEN)
    s.edit()
    s.run(_RED)


def _unknown_between(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.run({"tool_response": {**_OK, "timedOutAfterMs": 1}})
    s.run(_GREEN)


def _background_between(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.run({"tool_response": {**_OK, "backgroundTaskId": "b0"}}, extra_input={"run_in_background": True})
    s.run(_GREEN)


def _denied_between(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.start()  # a denied command reports nothing more
    s.run(_GREEN)


def _call_without_id_between(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.run(_GREEN, call_id="")
    s.run(_GREEN)


def _overlapping_run(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    first, second = s.start(call_id="toolu_a"), s.start(call_id="toolu_b")
    s.finish(second, _GREEN)
    s.finish(first, _RED)


def _late_result_of_an_earlier_run(s: _Stream) -> None:
    early = s.start(call_id="toolu_early")
    s.run(_RED)
    s.finish(early, _GREEN)
    s.edit()
    s.run(_GREEN)


def _results_of_other_calls(s: _Stream) -> None:
    s.finish(s.start(call_id="toolu_1") | {"tool_use_id": "toolu_2"}, _RED)
    s.edit()
    s.finish(s.start(call_id="toolu_3") | {"tool_use_id": "toolu_4"}, _GREEN)


def _results_without_a_start(s: _Stream) -> None:
    call = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}}
    for call_id, result in (("toolu_1", _RED), ("toolu_2", _GREEN)):
        s.finish({**call, "tool_use_id": call_id}, result)
        s.finish({**call, "tool_use_id": call_id}, result)
        if result is _RED:
            s.edit()


def _result_from_the_other_shell(s: _Stream) -> None:
    s.finish(s.start() | {"tool_name": "PowerShell"}, _RED)
    s.edit()
    s.run(_GREEN)


def _numeric_call_ids(s: _Stream) -> None:
    s.run(_RED, call_id=1)
    s.edit()
    s.run(_GREEN, call_id=2)


def _background(s: _Stream) -> None:
    _between(s, extra_input={"run_in_background": True})


def _capture_gap(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.seq += 1  # one sequence number was a CaptureGap
    s.run(_GREEN)


def _denied(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.start()


def _codex(s: _Stream) -> None:
    s.run(_RED, harness="codex")
    s.edit(harness="codex")
    s.run(_GREEN, harness="codex")


def _other_version(s: _Stream) -> None:
    _between(s)
    s.tamper(0, version=2)


def _boolean_version(s: _Stream) -> None:
    _between(s)
    s.tamper(1, version=True)


def _pass_with_an_exit_code(s: _Stream) -> None:
    _between(s)
    s.tamper(4, exit_code=1)


def _edit_without_a_session(s: _Stream) -> None:
    s.run(_RED, session="anonymous")
    s.edit(session=None)
    s.run(_GREEN, session="anonymous")


def _run_around_the_pair(s: _Stream) -> None:
    outer = s.start(call_id="toolu_outer")
    _between(s)
    s.finish(outer, _RED)


def _late_result_without_a_start(s: _Stream) -> None:
    _between(s)
    s.finish({"tool_name": "Bash", "tool_use_id": "toolu_x", "tool_input": {"command": "python check.py"}}, _RED)


def _one_call_id_for_both(s: _Stream) -> None:
    s.run(_RED, call_id="toolu_same")
    s.edit()
    s.run(_GREEN, call_id="toolu_same")


def _background_only_at_the_start(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    call = s.start(extra_input={"run_in_background": True})
    s.finish({**call, "tool_input": {"command": "python check.py"}}, _GREEN)


def _background_flag_is_zero(s: _Stream) -> None:
    _between(s, extra_input={"run_in_background": 0})


def _missing_exit_code(s: _Stream) -> None:
    _between(s)
    s.tamper(4, drop="exit_code")


def _empty_digests(s: _Stream) -> None:
    _between(s)
    for i in (0, 1):
        s.tamper(i, call_digest="", cwd_digest="")


def _unreadable_edit_during_the_check(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    call = s.start()
    s.edit()
    s.finish(call, _GREEN)
    s.tamper(4, key=SOURCE_EDIT_KEY, version=2)


def _unreadable_edit_only(s: _Stream) -> None:
    _between(s)
    s.tamper(2, key=SOURCE_EDIT_KEY, version=2)


@pytest.mark.parametrize(
    "build",
    [_no_edit, _refused_edit, _edit_in_another_session, _edit_during_the_check, _edit_during_the_failed_check,
     _other_command, _other_shell,
     _other_cwd, _unknown_cwd, _other_session, _no_session, _green_first, _unknown_between, _background_between,
     _denied_between, _call_without_id_between, _overlapping_run, _late_result_of_an_earlier_run,
     _results_of_other_calls, _results_without_a_start, _result_from_the_other_shell,
     _numeric_call_ids, _background, _capture_gap, _denied, _codex, _other_version,
     _boolean_version, _pass_with_an_exit_code, _edit_without_a_session, _run_around_the_pair,
     _late_result_without_a_start, _one_call_id_for_both, _background_only_at_the_start, _background_flag_is_zero,
     _missing_exit_code, _empty_digests, _unreadable_edit_during_the_check, _unreadable_edit_only],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_broken_link_between_the_two_runs_is_not_a_pair(build: Any) -> None:
    s = _Stream()
    build(s)
    assert _pairs(s) == 0
    s.run(_RED, session="s9")  # the same stream still yields a pair: the rejection was not for lack of input
    s.edit(session="s9")
    s.run(_GREEN, session="s9")
    assert _pairs(s) == 1


@pytest.mark.parametrize(
    "command",
    ["python check.py | cat", "cd x && pytest", "pytest || true", "pytest; true", "pytest &", "pytest > out.txt",
     "pytest < in.txt", "pytest $(cat args)", "pytest `cat args`", "pytest\ntrue", "! pytest", " ", "",
     f"pytest --key {REDACTED}", f'pytest --key "{REDACTED}"', 'pytest -k "a|b"', "time ! pytest",
     "(pytest)", "@(pytest)", "Write-Output (pytest)",
     "if pytest {}", "pytest $ARGS", "coproc pytest", "time coproc pytest", "python @args", "python check*.py",
     "pytest ~", "-not 1", "CI=1 npm test", "bash -c pytest", "Write-Output pytest", "pytest 'a'", 'pytest "a',
     "pytest \u2018a\u2019"],
)
def test_a_compound_or_redacted_command_is_never_evidence(command: str) -> None:
    assert not is_plain_command(command)
    s = _Stream()
    s.run(_RED, command=command)
    s.edit()
    s.run(_GREEN, command=command)
    assert _pairs(s) == 0


@pytest.mark.parametrize(
    "command",
    ["python check.py", 'pytest -k "not slow" "tests/a.py::test_b[1-x]"', r'.venv\Scripts\python.exe -m pytest',
     "/usr/bin/python3.14 check.py", "npm test", "go test ./...", "./gradlew test"],
)
def test_a_single_command_is_plain(command: str) -> None:
    assert is_plain_command(command)


def test_the_redaction_marker_is_the_privacy_filters_own() -> None:
    assert command_proof._REDACTED == REDACTED


def test_a_malformed_notification_is_not_observed_and_never_raises() -> None:
    for payload in ({"tool_name": ["Bash"], "tool_input": {}}, {"tool_name": "Bash", "tool_input": "x"}, {}):
        assert observe_command("claude-code", "PreToolUse", payload, session_ref="s", cwd_digest=None) is None
        assert edited_path("claude-code", "PostToolUse", payload) is None
