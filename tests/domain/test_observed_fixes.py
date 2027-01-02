"""SP5 step 4b: which captured runs count as "failed, a file was edited, the same command passed".

Requirement source: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (8.2).
"""

from __future__ import annotations

from typing import Any

import pytest

from superbrain.domain.lessons.observed_fixes import find_observed_fixes
from superbrain.ports.lesson_store import CapturedCall, CapturedGap

GREEN = {"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
RED = {"error": "Exit code 1\nassert 2 == 3", "is_interrupt": False}


class Log:
    """A captured stream, written the way the hook writes it."""

    def __init__(self) -> None:
        self.events: list[CapturedCall] = []
        self.calls = 0

    def add(self, finished: bool, payload: dict[str, Any] | None, facts: dict[str, Any], **changes: Any) -> None:
        sequence = len(self.events) + 1
        event = {"producer_stream": "s", "sequence": sequence, "session_ref": "one", "finished": finished,
                 "recorded_at": f"t{sequence:03}", "payload": payload, "facts": facts, **changes}
        self.events.append(CapturedCall(**event))

    def start(self, command: str = "pytest", *, tool: str = "Bash", cwd: str = "here", **changes: Any) -> str:
        self.calls += 1
        call = f"call-{self.calls}"
        self.add(False, {"tool_name": tool, "tool_input": {"command": command}}, {"call_ref": call, "cwd_ref": cwd},
                 **changes)
        return call

    def end(self, call: str, result: dict[str, Any], command: str = "pytest", *, tool: str = "Bash",
            **changes: Any) -> None:
        body = result if "error" in result else {"tool_response": result}
        self.add(True, {"tool_name": tool, "tool_input": {"command": command}, **body},
                 {"call_ref": call, "cwd_ref": "after"}, **changes)

    def run(self, result: dict[str, Any], command: str = "pytest", *, tool: str = "Bash", cwd: str = "here",
            **changes: Any) -> None:
        self.end(self.start(command, tool=tool, cwd=cwd, **changes), result, command, tool=tool, **changes)

    def edit(self, path: str = "calc.py", *, inside: bool = True, **changes: Any) -> None:
        self.calls += 1
        self.add(True, {"tool_name": "Edit", "tool_input": {"file_path": path}},
                 {"call_ref": f"call-{self.calls}", "edit_inside": inside}, **changes)


def _pair(log: Log, *gaps: CapturedGap) -> Any:
    [found] = find_observed_fixes(log.events, gaps)
    return found


def test_a_failure_an_edit_and_a_pass_are_one_observed_fix() -> None:
    log = Log()
    log.run(RED)
    log.edit("a.py")
    log.edit("a.py")
    log.edit("b.py")
    log.edit("elsewhere.py", inside=False)
    log.run(GREEN)
    found = _pair(log)
    assert (found.command, found.tool, found.exit_code) == ("pytest", "Bash", 1)
    assert (found.failed_at, found.passed_at) == ("t002", "t008")
    assert found.edited_files == ("a.py", "b.py")
    assert found.may_be_incomplete is False


def test_input_order_does_not_matter_and_the_newest_fix_comes_first() -> None:
    log = Log()
    for command in ("pytest a", "pytest b"):
        log.run(RED, command)
        log.edit()
        log.run(GREEN, command)
    assert [f.command for f in find_observed_fixes(log.events[::-1], ())] == ["pytest b", "pytest a"]


def test_other_work_between_the_two_runs_is_allowed() -> None:
    log = Log()
    log.run(RED)
    log.run(GREEN, "ls")
    log.edit()
    log.run(RED, "ruff check")
    log.run(GREEN)
    assert _pair(log).command == "pytest"


NO_FIX: dict[str, Any] = {
    "no edit": lambda log: (log.run(RED), log.run(GREEN)),
    "edit outside": lambda log: (log.run(RED), log.edit(inside=False), log.run(GREEN)),
    "edit before": lambda log: (log.edit(), log.run(RED), log.run(GREEN)),
    "edit after": lambda log: (log.run(RED), log.run(GREEN), log.edit()),
    "edit in another session": lambda log: (log.run(RED), log.edit(session_ref="two"), log.run(GREEN)),
    "edit in another stream": lambda log: (log.run(RED), log.edit(producer_stream="t"), log.run(GREEN)),
    "still failing": lambda log: (log.run(RED), log.edit(), log.run(RED)),
    "never failed": lambda log: (log.run(GREEN), log.edit(), log.run(GREEN)),
    "another command": lambda log: (log.run(RED), log.edit(), log.run(GREEN, "pytest -k one")),
    "another shell": lambda log: (log.run(RED), log.edit(), log.run(GREEN, tool="PowerShell")),
    "another directory": lambda log: (log.run(RED), log.edit(), log.run(GREEN, cwd="there")),
    "another session": lambda log: (log.run(RED), log.edit(), log.run(GREEN, session_ref="two")),
    "no session": lambda log: (
        log.run(RED, session_ref=None), log.edit(session_ref=None), log.run(GREEN, session_ref=None)
    ),
    "a result of another call": lambda log: (log.run(RED), log.edit(), log.start(), log.end("unknown", GREEN)),
    "a run without a result between": lambda log: (log.run(RED), log.edit(), log.start(), log.run(GREEN)),
    "the passing run started before the edit": lambda log: (
        log.run(RED), log.start(), log.edit(), log.end("call-2", GREEN)
    ),
}


@pytest.mark.parametrize("name", NO_FIX)
def test_no_fix_is_reported_for(name: str) -> None:
    log = Log()
    NO_FIX[name](log)
    assert find_observed_fixes(log.events, ()) == ()


@pytest.mark.parametrize(
    "result",
    [
        {**GREEN, "interrupted": True}, {**GREEN, "interrupted": 0}, {**GREEN, "backgroundTaskId": "b1"},
        {k: v for k, v in GREEN.items() if k != "stderr"}, {**GREEN, "stdout": None},
        {**GREEN, "exitMeaning": "no_match", "returnCodeInterpretation": "No matches found"},
        {**GREEN, "persistedOutputPath": None, "persistedOutputSize": 9}, {**GREEN, "persistedOutputSize": 9},
        {**GREEN, "persistedOutputPath": "out.txt"},
        {**GREEN, "persistedOutputPath": "out.txt", "persistedOutputSize": -1},
        {**GREEN, "persistedOutputPath": "", "persistedOutputSize": 9},
        {**GREEN, "persistedOutputPath": "out.txt", "persistedOutputSize": True}, {**GREEN, "noOutputExpected": "no"},
        {"error": "Exit code 0", "is_interrupt": False}, {"error": "timed out", "is_interrupt": False}, {},
    ],
    ids=repr,
)
def test_a_result_that_does_not_state_a_pass_is_no_pass(result: dict[str, Any]) -> None:
    log = Log()
    log.run(RED)
    log.edit()
    log.run(result)
    assert find_observed_fixes(log.events, ()) == ()


@pytest.mark.parametrize(
    "result",
    [
        {**RED, "is_interrupt": True}, {"error": "Exit code 1"}, {"error": "Exit code 0", "is_interrupt": False},
        {"error": "Exit code 1a", "is_interrupt": False}, {"error": "it said: Exit code 1", "is_interrupt": False},
        {**RED, "tool_response": GREEN},
    ],
    ids=repr,
)
def test_a_result_that_does_not_state_a_failure_is_no_failure(result: dict[str, Any]) -> None:
    log = Log()
    log.run(result)
    log.edit()
    log.run(GREEN)
    assert find_observed_fixes(log.events, ()) == ()


_POWERSHELL = {k: v for k, v in GREEN.items() if k != "noOutputExpected"}
_LONG = {"persistedOutputPath": "out.txt", "persistedOutputSize": 60894}


@pytest.mark.parametrize("result", [_POWERSHELL, {**_POWERSHELL, **_LONG}, {**GREEN, **_LONG}], ids=repr)
def test_each_shape_of_a_pass_that_claude_code_sends_is_one(result: dict[str, Any]) -> None:
    """The field names as Claude Code 2.1.358 sent them on Windows, 2027-01-02 (F154)."""
    log = Log()
    log.run(RED)
    log.edit()
    log.run(result)
    assert len(find_observed_fixes(log.events, ())) == 1


def test_a_missing_or_unreadable_notification_inside_the_range_is_said() -> None:
    log = Log()
    log.run(RED)
    log.edit()
    log.run(GREEN)
    assert _pair(log).may_be_incomplete is False
    assert _pair(log, CapturedGap("s", 3, 1)).may_be_incomplete is True
    assert _pair(log, CapturedGap("s", 1, 1), CapturedGap("s", 5, 1)).may_be_incomplete is True
    assert _pair(log, CapturedGap("s", 6, 1), CapturedGap("t", 3, 1)).may_be_incomplete is False
    log = Log()
    log.run(RED)
    log.edit()
    log.add(True, None, {"call_ref": "x"})
    log.run(GREEN)
    assert _pair(log).may_be_incomplete is True


def test_two_commands_that_only_look_the_same_after_filtering_are_marked() -> None:
    log = Log()
    log.run(RED, "check --key [redacted]")
    log.edit()
    log.run(GREEN, "check --key [redacted]")
    assert _pair(log).command_partly_hidden is True


def test_strange_payloads_are_ignored() -> None:
    log = Log()
    log.run(RED)
    log.edit()
    for payload in ({}, {"tool_name": 3}, {"tool_name": "Bash", "tool_input": "x"},
                    {"tool_name": "Bash", "tool_input": {"command": 5}}, {"tool_name": "Edit", "tool_input": None}):
        log.add(True, payload, {"call_ref": "odd", "edit_inside": True})
        log.add(False, payload, {"call_ref": ["odd"]})
    log.run(GREEN)
    assert _pair(log).command == "pytest"


def test_a_gap_that_reaches_into_the_range_counts() -> None:
    log = Log()
    for command in ("one", "two"):
        log.run(GREEN, command)
    log.run(RED)
    log.edit()
    log.run(GREEN)
    assert _pair(log, CapturedGap("s", 2, 3)).may_be_incomplete is False  # 2 to 4, the failed run starts at 5
    assert _pair(log, CapturedGap("s", 2, 4)).may_be_incomplete is True
