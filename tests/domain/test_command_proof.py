"""SP5 step 1: which captured commands form a red-to-green pair. Payloads follow what Claude Code 2.1.353 sent on
Windows in the 2026-12-22 probe."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness.claude_code import CLAUDE_EVENT_KIND_MAP
from superbrain.application._privacy_rules import REDACTED
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.domain.capture import command_proof
from superbrain.domain.capture.command_proof import RedGreenPair, find_red_green_pairs, is_plain_command
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent

_ROOT = Path("/r").absolute()
_OK = {"stdout": "check ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
_RED: dict[str, Any] = {"error": "Exit code 1\nAssertionError", "is_interrupt": False}
_GREEN: dict[str, Any] = {"tool_response": _OK}


class _Stream:
    """Builds the event stream one checkout's hook would produce."""

    def __init__(self) -> None:
        self.events: list[StagedCaptureEvent] = []
        self.seq = 0

    def add(self, name: str, payload: dict[str, Any], *, session: str = "s1", harness: str = "claude-code",
            verified: bool = True) -> None:
        self.seq += 1
        record = CaptureEventRecord(
            event_id=f"ev-{self.seq}", producer_stream="hook-1", sequence=self.seq, harness_id=harness,
            kind=CLAUDE_EVENT_KIND_MAP[name], recorded_at="2026-12-22T15:00:00Z", payload=payload,
            session_ref=digest_bytes(f"hook-session:{harness}:{_ROOT}:{session}".encode()), source_metadata={})
        body = canonical_json(record.payload)
        self.events.append(StagedCaptureEvent(
            record, body, digest_bytes(body), "tool_observed" if verified else "unknown",
            "verified_host" if verified else "unverified"))

    def start(self, *, command: str = "python check.py", tool: str = "Bash", call_id: Any = None,
              extra_input: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
        call = {"tool_name": tool, "tool_use_id": REDACTED if call_id is None else call_id,
                "tool_input": {"command": command, **(extra_input or {})}}
        self.add("PreToolUse", call, **kw)
        return call

    def finish(self, call: dict[str, Any], result: dict[str, Any], **kw: Any) -> None:
        self.add("PostToolUseFailure" if "error" in result else "PostToolUse", {**call, **result}, **kw)

    def run(self, result: dict[str, Any], *, command: str = "python check.py", tool: str = "Bash",
            call_id: Any = None, extra_input: dict[str, Any] | None = None, **kw: Any) -> None:
        call = self.start(command=command, tool=tool, call_id=call_id, extra_input=extra_input, **kw)
        self.finish(call, result, **kw)

    def edit(self, tool: str = "Edit", name: str = "PostToolUse", path: Any = str(_ROOT / "calc.py"),
             extra: dict[str, Any] | None = None, **kw: Any) -> None:
        self.add(name, {"tool_name": tool, "tool_use_id": REDACTED, "tool_input": {"file_path": path},
                        **(extra or {})}, **kw)


def _find(events: Iterable[StagedCaptureEvent]) -> tuple[RedGreenPair, ...]:
    return find_red_green_pairs(events, checkout_root=str(_ROOT))


def _pairs(stream: _Stream) -> int:
    return len(_find(stream.events))


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
@pytest.mark.parametrize("edit", ["Edit", "Write"])
def test_a_failed_check_then_an_edit_then_the_same_check_passing_is_one_pair(tool: str, edit: str) -> None:
    s = _Stream()
    s.run(_RED, tool=tool)
    s.edit(edit)
    s.run(_GREEN, tool=tool)
    [pair] = _find(reversed(s.events))
    assert pair.red.exit_code == 1
    assert pair.green.exit_code is None  # the host never states the zero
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
    [pair] = _find(s.events)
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
        pytest.param(_RED, _RED, id="still-failing"),
        pytest.param(_RED, {"error": "Exit code 0", "is_interrupt": False}, id="failure-with-code-zero"),
        pytest.param(_RED, {**_GREEN, "error": "x"}, id="pass-with-an-error"),
        pytest.param(_RED, {**_GREEN, "is_interrupt": True}, id="pass-that-was-interrupted"),
        pytest.param(_RED, {**_GREEN, "is_interrupt": False}, id="pass-with-a-failure-field"),
        pytest.param({**_RED, **_GREEN}, _GREEN, id="failure-with-a-response"),
        pytest.param(_RED, {**_RED, **_GREEN}, id="response-with-a-failure"),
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
    s.edit(name="PostToolUseFailure", extra={"error": "no match"})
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


def _other_session(s: _Stream) -> None:
    _between(s, session="s2")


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


def _run_around_the_pair(s: _Stream) -> None:
    outer = s.start(call_id="toolu_outer")
    _between(s)
    s.finish(outer, _RED)


def _late_result_without_a_start(s: _Stream) -> None:
    _between(s)
    s.finish({"tool_name": "Bash", "tool_use_id": "toolu_x", "tool_input": {"command": "python check.py"}}, _RED)


def _background_only_at_the_start(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    call = s.start(extra_input={"run_in_background": True})
    s.finish({**call, "tool_input": {"command": "python check.py"}}, _GREEN)


def _background_flag_is_zero(s: _Stream) -> None:
    _between(s, extra_input={"run_in_background": 0})


def _background_flag_is_zero_at_the_start(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    call = s.start(extra_input={"run_in_background": 0})
    s.finish({**call, "tool_input": {"command": "python check.py", "run_in_background": False}}, _GREEN)


def _no_session(s: _Stream) -> None:
    s.run(_RED, session="anonymous")
    s.edit(session="anonymous")
    s.run(_GREEN, session="anonymous")


def _late_result_behind_a_denied_start(s: _Stream) -> None:
    _between(s)
    s.start()
    s.finish(s.start(), _RED)


def _second_result_of_the_passing_run(s: _Stream) -> None:
    _between(s)
    s.start()
    call = s.events[-1].record.payload
    s.finish(dict(call), _RED)
    s.finish(dict(call), _RED)


def _two_starts_or_two_results(s: _Stream) -> None:
    for result in (_RED, _GREEN):
        call = s.start()
        s.finish(call, result)
        s.events[-1] = replace(s.events[-1], record=replace(s.events[-1].record, kind="tool_use"))
        if result is _RED:
            s.edit()


def _started_as_a_result(s: _Stream) -> None:
    _between(s)
    s.events[3] = replace(s.events[3], record=replace(s.events[3].record, kind="command_result"))


def _edit_not_finished(s: _Stream) -> None:
    s.run(_RED)
    s.edit(name="PreToolUse")
    s.run(_GREEN)


def _repeated_sequence(s: _Stream) -> None:
    _between(s)
    s.events.insert(3, s.events[2])


def _moved_away(s: _Stream) -> None:
    s.run(_RED)
    s.edit()
    s.run(_GREEN, command="ls && cd sub")
    s.run(_GREEN)


@pytest.mark.parametrize(
    "build",
    [_no_edit, _refused_edit, _edit_in_another_session, _edit_during_the_check, _edit_during_the_failed_check,
     _other_command, _other_shell, _other_session, _green_first, _unknown_between, _background_between,
     _denied_between, _overlapping_run, _late_result_of_an_earlier_run, _results_of_other_calls,
     _results_without_a_start, _result_from_the_other_shell, _background, _capture_gap, _denied, _codex,
     _run_around_the_pair, _late_result_without_a_start, _background_only_at_the_start,
     _background_flag_is_zero, _background_flag_is_zero_at_the_start, _no_session,
     _late_result_behind_a_denied_start, _second_result_of_the_passing_run, _two_starts_or_two_results,
     _started_as_a_result, _edit_not_finished, _repeated_sequence, _moved_away],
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
     "pytest \u2018a\u2019", r"i\python check.py", r"python \"[ab]\"", r".venv\Scripts\python.exe -m pytest"],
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
    ["python check.py", 'pytest -k "not slow" "tests/a.py::test_b[1-x]"', '.venv/Scripts/python.exe -m pytest',
     "/usr/bin/python3.14 check.py", "npm test", "go test ./...", "./gradlew test"],
)
def test_a_single_command_is_plain(command: str) -> None:
    assert is_plain_command(command)


def test_the_redaction_marker_is_the_privacy_filters_own() -> None:
    assert command_proof._REDACTED == REDACTED


@pytest.mark.parametrize("move", ["cd sub", "cd sub && ls", "Set-Location sub", "pushd x; pytest", "(cd sub)"])
def test_a_change_of_directory_in_another_session_does_not_matter(move: str) -> None:
    for session, expected in (("s1", 0), ("s2", 1)):
        s = _Stream()
        s.run(_RED)
        s.run(_GREEN, command=move, session=session)
        s.edit()
        s.run(_GREEN)
        assert _pairs(s) == expected


def test_a_word_that_only_looks_like_a_move_keeps_the_pair() -> None:
    s = _Stream()
    s.run(_RED)
    s.run(_GREEN, command="git log --cd | grep abcd cdrom")
    s.edit()
    s.run(_GREEN)
    assert _pairs(s) == 1


def test_a_move_before_or_after_the_pair_keeps_it() -> None:
    s = _Stream()
    s.run(_GREEN, command="cd sub | cat")
    _between(s)
    s.run(_GREEN, command="cd sub | cat")
    assert _pairs(s) == 1


@pytest.mark.parametrize(
    "path",
    [f"{_ROOT}-other{os.sep}a.py", f"{_ROOT}{os.sep}..{os.sep}a.py", "a.py", f"{_ROOT}{os.sep}a\x01.py", str(_ROOT),
     "", None, 5],
)
def test_an_edit_outside_the_checkout_is_not_evidence(path: Any) -> None:
    s = _Stream()
    s.run(_RED)
    s.edit(path=path)
    s.run(_GREEN)
    assert _pairs(s) == 0
    s.edit(path=str(_ROOT / "sub" / "b.py"))
    s.run(_RED)
    s.edit(path=str(_ROOT / "sub" / "b.py"))
    s.run(_GREEN)
    assert _pairs(s) == 1


@pytest.mark.parametrize("path", [REDACTED, f"{REDACTED} notes{os.sep}a.py"])
def test_an_edit_with_a_hidden_path_gives_a_pair_that_says_so(path: str) -> None:
    s = _Stream()
    s.run(_RED)
    s.edit(path=path)
    s.run(_GREEN)
    [pair] = _find(s.events)
    assert (len(pair.edits), pair.edit_in_checkout) == (1, False)


def test_one_known_edit_places_the_pair_in_the_checkout() -> None:
    s = _Stream()
    s.run(_RED)
    s.edit(path=REDACTED)
    s.edit(path=f"{_ROOT}-other{os.sep}a.py")
    s.edit()
    s.run(_GREEN)
    [pair] = _find(s.events)
    assert ([ev.record.sequence for ev in pair.edits], pair.edit_in_checkout) == ([3, 5], True)


def test_a_result_with_another_description_is_not_the_same_call() -> None:
    s = _Stream()
    s.run(_RED)
    s.edit()
    call = s.start()
    s.finish({**call, "tool_input": {**call["tool_input"], "description": "other"}}, _GREEN)
    assert _pairs(s) == 0


def test_events_without_a_session_reference_give_no_pair() -> None:
    s = _Stream()
    _between(s)
    assert _find(replace(ev, record=replace(ev.record, session_ref=None)) for ev in s.events) == ()


@pytest.mark.parametrize("position", range(5))
@pytest.mark.parametrize("change", [{"source": "unknown"}, {"source_verification": "unverified"}])
def test_every_event_of_the_pair_must_come_from_a_verified_host(position: int, change: dict[str, Any]) -> None:
    s = _Stream()
    _between(s)
    assert _find(s.events)[0].host_verified
    s.events[position] = replace(s.events[position], **change)
    assert not _find(s.events)[0].host_verified


def test_a_failed_edit_is_not_evidence() -> None:
    s = _Stream()
    s.run(_RED)
    s.edit(extra={"error": "no match"})
    s.run(_GREEN)
    assert _pairs(s) == 0


def test_a_repeated_sequence_gives_the_same_answer_in_any_order() -> None:
    s = _Stream()
    s.edit()
    _between(s)
    first = s.events[1]
    s.events.append(replace(first, record=replace(first.record, kind="command_result")))
    assert _pairs(s) == len(_find(reversed(s.events))) == 0
    s.events.pop()
    assert _pairs(s) == 1


def test_two_call_ids_that_the_filter_kept_must_agree() -> None:
    s = _Stream()
    s.run(_RED, call_id="a")
    s.edit()
    s.run(_GREEN, call_id="b")
    assert _pairs(s) == 1


def test_a_malformed_event_never_raises() -> None:
    s = _Stream()
    for payload in ({"tool_name": ["Bash"], "tool_input": {}}, {"tool_name": "Bash", "tool_input": "x"}, {},
                    {"tool_name": "Bash", "tool_input": {"command": 5}}):
        s.add("PreToolUse", payload)
        s.add("PostToolUse", payload)
    _between(s)
    assert _pairs(s) == 1


def test_a_long_history_is_read_in_linear_time() -> None:
    def cost(runs: int) -> float:
        s = _Stream()
        for i in range(runs):
            s.run(_RED if i % 2 else _GREEN)
            s.edit()
        start = time.process_time()
        assert _pairs(s) == (runs - 1) // 2
        return time.process_time() - start

    small, large = cost(250), cost(2_000)
    assert large < small * 24, (small, large)
