"""Sessions labelled by hand before the classifier of SP6 step 2 was written (spec 12.4).

A label says what somebody who watched the whole session would say, also where the notifications alone cannot show it.
So the classifier is not expected to match every label. ``tests/domain/test_session_signals.py`` counts how often it
does, and holds it to the one mistake that matters: calling a session stuck when it was not.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from superbrain.ports.lesson_store import CapturedCall, CapturedGap

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
GREEN = {"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}


def red(*lines: str, code: int = 1) -> dict[str, Any]:
    return {"error": "\n".join((f"Exit code {code}", *lines)), "is_interrupt": False}


ADD = red("E       AssertionError: add(2, 3) must be 5", "FAILED tests/test_calc.py::test_add - AssertionError")


class Script:
    """What one Claude Code session leaves in the store, in the shape the hook writes."""

    def __init__(self, *, session: str = "one", stream: str = "s", start: datetime = START, first: int = 1) -> None:
        self.session, self.stream, self.now, self.first = session, stream, start, first
        self.calls: list[CapturedCall] = []
        self.gaps: list[CapturedGap] = []
        self.count = 0

    def _add(self, finished: bool, payload: dict[str, Any] | None, facts: dict[str, Any]) -> None:
        self.now += timedelta(seconds=10)
        self.calls.append(CapturedCall(
            producer_stream=self.stream, sequence=self.first + len(self.calls) + sum(gap.count for gap in self.gaps),
            session_ref=self.session, finished=finished,
            recorded_at=self.now.isoformat(timespec="microseconds").replace("+00:00", "Z"), payload=payload,
            facts=facts,
        ))

    def run(self, result: dict[str, Any] | None, command: str = "pytest", *, tool: str = "Bash", cwd: str = "here",
            kept: bool = True) -> None:
        """``None``: the result never came."""
        self.count += 1
        facts = {"call_ref": f"{self.session}-{self.count}", "cwd_ref": cwd}
        body = {"tool_name": tool, "tool_input": {"command": command}}
        self._add(False, body, facts)
        if result is not None:
            outcome = result if "error" in result else {"tool_response": result}
            self._add(True, {**body, **outcome} if kept else None, facts)

    def edit(self, old: str = "", new: str = "", path: str = "calc.py", *, inside: bool = True) -> None:
        self.count += 1
        change = {"file_path": path, "old_string": old or f"old {self.count}", "new_string": new or f"new {self.count}"}
        self._add(True, {"tool_name": "Edit", "tool_input": change},
                  {"call_ref": f"{self.session}-{self.count}", "edit_inside": inside})

    def lose(self, count: int = 1) -> None:
        sequence = self.first + len(self.calls) + sum(gap.count for gap in self.gaps)
        self.gaps.append(CapturedGap(self.stream, sequence, count))

    def attempts(self, *results: dict[str, Any], command: str = "pytest") -> None:
        """Run, edit, run, edit, ... run."""
        for number, result in enumerate(results):
            if number:
                self.edit()
            self.run(result, command)


@dataclass(frozen=True)
class Case:
    name: str
    label: str
    """``stuck``, ``productive`` or ``unknown``."""
    why: str
    script: Script


CASES: list[Case] = []
REVIEW_CASES: list[Case] = []
"""Added after the first review, so they say nothing about how often the classifier is right."""


def _case(label: str, why: str, cases: list[Case] = CASES) -> Callable[[Callable[[Script], None]], None]:
    def add(write: Callable[[Script], None]) -> None:
        script = Script()
        write(script)
        cases.append(Case(write.__name__, label, why, script))
    return add


# --- stuck -----------------------------------------------------------------------------------------------------------


@_case("stuck", "four tries, the same failure each time")
def same_failure_after_every_edit(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD)


@_case("stuck", "only times, addresses, line numbers and temporary folders differ")
def same_failure_with_noise(s: Script) -> None:
    for n in range(5):
        if n:
            s.edit()
        s.run(red(
            f"calc.py:{10 + n}: TypeError: cannot add <Money object at 0x7f{n}a3c>",
            f"FAILED /tmp/pytest-of-dan/pytest-{n}/test_calc.py::test_add in 0.{n}3s", f"{1} failed in {n}.21s",
        ))


@_case("stuck", "a compiler says the same thing after each change")
def same_compiler_error(s: Script) -> None:
    for n in range(6):
        if n:
            s.edit(path="main.rs")
        s.run(red("error[E0502]: cannot borrow `x` as mutable", f"  --> src/main.rs:{20 + n}:9", code=101),
              "cargo build", tool="PowerShell")


@_case("stuck", "the linter passes every time, which is not progress on the failing test")
def another_check_was_green_all_along(s: Script) -> None:
    for n in range(4):
        if n:
            s.edit()
        s.run(GREEN, "ruff check")
        s.run(ADD)


@_case("stuck", "one problem was solved first, then the session ended in a loop")
def solved_one_then_looped_on_another(s: Script) -> None:
    s.attempts(red("SyntaxError: invalid syntax"), GREEN, command="python -m compileall .")
    s.attempts(ADD, ADD, ADD, ADD, ADD)


@_case("stuck", "going back and forth between two failures")
def two_failures_in_turn(s: Script) -> None:
    other = red("E       AssertionError: sub(3, 2) must be 1")
    s.attempts(ADD, other, ADD, other, ADD, other)


@_case("stuck", "runs again without a change in between, but also four real tries")
def reruns_between_real_tries(s: Script) -> None:
    for n in range(4):
        if n:
            s.edit()
        s.run(ADD)
        s.run(ADD)


# --- productive ------------------------------------------------------------------------------------------------------


@_case("productive", "a test written first, then the code")
def test_first(s: Script) -> None:
    s.edit(path="test_calc.py")
    s.attempts(ADD, GREEN)


@_case("productive", "the same failure four times, then solved")
def hard_but_solved(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD, GREEN)


@_case("productive", "every run fails on something new")
def different_failures_then_green(s: Script) -> None:
    s.attempts(*(red(f"NameError: name '{n}' is not defined") for n in "abcde"), GREEN)


@_case("productive", "fewer tests fail each time, though the session ends before the last one")
def fewer_failures_each_time(s: Script) -> None:
    lines = [f"FAILED tests/test_calc.py::test_{n} - AssertionError" for n in range(4)]
    s.attempts(red(*lines), red(*lines[:2]), red(*lines[:1]))


@_case("productive", "each mutation is caught, and the code is checked again in between")
def mutations_with_a_green_run_between(s: Script) -> None:
    s.run(GREEN)
    for _ in range(5):
        s.edit("a + b", "a - b")
        s.run(ADD)
        s.edit("a - b", "a + b")
        s.run(GREEN)


@_case("productive", "each mutation is caught and undone, without a green run in between")
def mutations_undone_by_an_edit(s: Script) -> None:
    for _ in range(5):
        s.edit("a + b", "a - b")
        s.run(ADD)
        s.edit("a - b", "a + b")


@_case("productive", "each mutation is caught and undone in the shell, which the notifications do not show")
def mutations_undone_in_the_shell(s: Script) -> None:
    for _ in range(5):
        s.edit("a + b", "a - b")
        s.run(ADD)
        s.run(GREEN, "git checkout calc.py")


@_case("productive", "stopped on one test and finished another part")
def left_one_failure_and_solved_another(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD)
    s.attempts(red("ImportError: cannot import name 'x'"), GREEN, command="pytest tests/test_io.py")


@_case("productive", "three tests written first, one after the other, against missing code")
def several_tests_first(s: Script) -> None:
    lines: list[str] = []
    for n in range(4):
        s.edit(path="test_calc.py")
        lines.append(f"FAILED tests/test_calc.py::test_{n} - NotImplementedError")
        s.run(red(*lines))


# --- unknown ---------------------------------------------------------------------------------------------------------


@_case("unknown", "nothing was run")
def only_edits(s: Script) -> None:
    s.edit()
    s.edit()


@_case("unknown", "every check passed, so nothing shows a problem or its solution")
def only_green(s: Script) -> None:
    s.attempts(GREEN, GREEN, GREEN)


@_case("unknown", "the last change was never checked")
def edited_and_not_tested(s: Script) -> None:
    s.run(ADD)
    s.edit()


@_case("unknown", "two tries are too few")
def gave_up_early(s: Script) -> None:
    s.attempts(ADD, ADD, ADD)


@_case("unknown", "waiting for a job, nothing was changed")
def waiting_for_a_job(s: Script) -> None:
    for _ in range(8):
        s.run(red("error: run 12 is still in progress"), "gh run view 12 --exit-status")


@_case("unknown", "waiting for a job while writing something else")
def waiting_while_editing(s: Script) -> None:
    s.attempts(*[red("build\tpending\t0", code=8)] * 6, command="gh pr checks 12")


@_case("unknown", "a search that finds nothing is no error")
def searches_without_a_match(s: Script) -> None:
    s.attempts(*[red()] * 6, command="grep -rn oldname src")


@_case("unknown", "a run in the middle of the loop is missing")
def lost_notifications(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.lose(3)
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "what came after the loop is missing")
def lost_the_end(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD)
    s.lose(4)
    s.run(GREEN, "git status")


@_case("unknown", "the text of one result is no longer kept")
def text_no_longer_kept(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.edit()
    s.run(ADD, kept=False)
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "nobody knows how the third run ended")
def a_run_without_a_result(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.edit()
    s.run(None)
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "the same command in two places is not the same check")
def two_directories(s: Script) -> None:
    for n in range(4):
        if n:
            s.edit()
        s.run(ADD, cwd="a" if n % 2 else "b")


@_case("unknown", "the edits were outside the checkout, so its files did not change")
def edits_elsewhere(s: Script) -> None:
    for n in range(5):
        if n:
            s.edit(path="notes.md", inside=False)
        s.run(ADD)


@_case("unknown", "the user stopped the command each time")
def stopped_by_the_user(s: Script) -> None:
    s.attempts(*[{"error": "Exit code 1\nerror: interrupted", "is_interrupt": True}] * 5)


# --- from the first review -------------------------------------------------------------------------------------------


def _loop(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD)


@_case("productive", "passed under a slightly different command", REVIEW_CASES)
def passed_with_another_option(s: Script) -> None:
    _loop(s)
    s.edit()
    s.run(GREEN, "pytest -v")


@_case("unknown", "a pipe hides how the last run ended", REVIEW_CASES)
def last_run_through_a_pipe(s: Script) -> None:
    _loop(s)
    s.edit()
    s.run(GREEN, "pytest | tail -60")


@_case("unknown", "something else was repaired, but its result never came", REVIEW_CASES)
def other_repair_without_a_result(s: Script) -> None:
    s.run(red("ImportError: x"), "pytest tests/test_io.py")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(None, "pytest tests/test_io.py")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(ADD)


@_case("unknown", "the same, with the command partly hidden", REVIEW_CASES)
def hidden_repair_without_a_result(s: Script) -> None:
    s.run(red("ImportError: x"), "pytest [redacted]")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(None, "pytest [redacted]")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(ADD)


@_case("unknown", "four commands that look alike once a part is hidden", REVIEW_CASES)
def four_hidden_commands(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD, command="pytest [redacted]")


@_case("unknown", "one hidden command failed and another one passed", REVIEW_CASES)
def two_hidden_commands(s: Script) -> None:
    s.attempts(ADD, GREEN, command="pytest [redacted]")


@_case("unknown", "the pass could be that of tail", REVIEW_CASES)
def failed_then_piped(s: Script) -> None:
    s.attempts(ADD, GREEN, command="cd app && pytest | tail")


@_case("stuck", "a repair of something else before the last tries does not matter", REVIEW_CASES)
def early_progress_then_a_long_loop(s: Script) -> None:
    s.run(ADD)
    s.attempts(red("error: unused import"), GREEN, command="ruff check")
    for _ in range(20):
        s.edit()
        s.run(ADD)


@_case("unknown", "a crash leaves only a general line, which is not fewer errors", REVIEW_CASES)
def crash_after_a_failure(s: Script) -> None:
    s.attempts(red("KeyError: 'a'", "make: *** Error 1"), red("make: *** Error 1"), command="make test")


@_case("productive", "another check was repaired between the last tries", REVIEW_CASES)
def repair_inside_the_loop(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.attempts(red("error: unused import"), GREEN, command="ruff check")
    s.attempts(ADD, ADD)


@_case("unknown", "a check that had failed ran again and could hide how it ended", REVIEW_CASES)
def other_repair_that_can_hide_a_failure(s: Script) -> None:
    s.run(red("error: unused import"), "ruff check; mypy")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(GREEN, "ruff check; mypy")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(ADD)


@_case("stuck", "the unclear rerun was over before the last tries", REVIEW_CASES)
def unclear_rerun_before_the_loop(s: Script) -> None:
    s.run(red("error: unused import"), "ruff check; mypy")
    s.edit()
    s.run(GREEN, "ruff check; mypy")
    _loop(s)


@_case("unknown", "the last edit was not checked", REVIEW_CASES)
def edit_after_the_loop(s: Script) -> None:
    _loop(s)
    s.edit()


# --- from the second review ------------------------------------------------------------------------------------------


@_case("unknown", "a partly hidden command failed before and passed between the last tries", REVIEW_CASES)
def hidden_repair_inside_the_loop(s: Script) -> None:
    s.run(red("ImportError: x"), "pytest [redacted]")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(GREEN, "pytest [redacted]")
    s.attempts(ADD, ADD, ADD)


@_case("unknown", "a command that began before the last try never showed its end", REVIEW_CASES)
def still_running_beside_the_loop(s: Script) -> None:
    s.run(None, "make test")
    _loop(s)


@_case("unknown", "four different tests failed, but their names are hidden", REVIEW_CASES)
def errors_partly_hidden(s: Script) -> None:
    s.attempts(*[red("ERROR [redacted]")] * 5)


@_case("unknown", "the same line each time, beside one that is hidden", REVIEW_CASES)
def one_error_line_hidden(s: Script) -> None:
    s.attempts(*[red("ERROR [redacted]", "AssertionError: x")] * 5)


@_case("unknown", "only the last failure has a hidden line", REVIEW_CASES)
def last_error_line_hidden(s: Script) -> None:
    line = "AssertionError: x"
    s.attempts(*[red(line)] * 4, red(line, "ERROR [redacted]"))


@_case("unknown", "one failure in the middle has a hidden line", REVIEW_CASES)
def middle_error_line_hidden(s: Script) -> None:
    line = "AssertionError: x"
    s.attempts(red(line), red(line), red(line, "ERROR [redacted]"), red(line))


@_case("unknown", "the output was cut, so there may be other errors", REVIEW_CASES)
def output_was_cut(s: Script) -> None:
    s.attempts(*[red("AssertionError: x", "... [512 characters truncated] ...")] * 5)


@_case("productive", "faster each time, though not fast enough yet", REVIEW_CASES)
def getting_faster(s: Script) -> None:
    s.attempts(*(red(f"AssertionError: took {n} ms, expected at most 100 ms") for n in (900, 700, 400, 150)))


@_case("unknown", "with ! in front, a failure means that the check passed", REVIEW_CASES)
def turned_around(s: Script) -> None:
    s.attempts(ADD, ADD, ADD, ADD, command="! pytest")


# --- from the third review -------------------------------------------------------------------------------------------


def _jest(name: str, received: int, seconds: str = "1.2") -> dict[str, Any]:
    return red(
        f"  ● {name}", "", "    expect(received).toBe(expected)", "    Expected: 5", f"    Received: {received}",
        "      at Object.toBe (calc.test.js:7:21)", "Test Suites: 1 failed, 1 total",
        "Tests:       1 failed, 11 passed, 12 total", f"Time:        {seconds} s", "npm error Lifecycle script failed",
        "error TS1: x is not assignable",
    )


@_case("productive", "another test failed each time, which only lines without the word error say", REVIEW_CASES)
def other_test_each_time(s: Script) -> None:
    s.attempts(*(_jest(name, 4) for name in ("adds", "subtracts", "divides", "rounds")), command="npx jest")


@_case("productive", "the value came closer each time", REVIEW_CASES)
def other_value_each_time(s: Script) -> None:
    s.attempts(*(_jest("adds", n) for n in (1, 2, 3, 4)), command="npx jest")


@_case("stuck", "all of the output is the same but for the time it took", REVIEW_CASES)
def same_output_each_time(s: Script) -> None:
    s.attempts(*(_jest("adds", 4, f"{n}.{n}") for n in range(4)), command="npx jest")


@_case("unknown", "the detail that may differ is hidden, in a line that names no error", REVIEW_CASES)
def detail_hidden(s: Script) -> None:
    s.attempts(*[red("E   assert '[redacted]' == 'ok'", "FAILED tests/test_a.py::test_x - assert")] * 4)


@_case("unknown", "a repair between the last tries, of a failure behind a run without a result", REVIEW_CASES)
def repair_after_an_unclear_run(s: Script) -> None:
    s.run(red("error: unused import"), "ruff check")
    s.run(None, "ruff check")
    s.run({"error": "Exit code 1", "is_interrupt": True}, "ruff check")
    s.calls = [call for call in s.calls if call.sequence != 3]
    s.attempts(ADD, ADD)
    s.edit()
    s.run(GREEN, "ruff check")
    s.attempts(ADD, ADD)
    s.edit()
    s.run(ADD)


@_case("unknown", "a pass between the last tries, of a check whose earlier runs may be lost", REVIEW_CASES)
def pass_after_a_gap(s: Script) -> None:
    s.lose()
    s.attempts(ADD, ADD)
    s.run(GREEN, "ruff check")
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "the same, but the earlier runs are of a command that is partly hidden", REVIEW_CASES)
def pass_after_a_hidden_command(s: Script) -> None:
    s.run(red("error: unused import"), "ruff check [redacted]")
    s.attempts(ADD, ADD)
    s.run(GREEN, "ruff check")
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "nobody knows what failed between the last tries", REVIEW_CASES)
def hidden_command_failed_in_between(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.run(red("error: unused import"), "ruff check [redacted]")
    s.edit()
    s.attempts(ADD, ADD)


@_case("stuck", "another command failed once in between; its output is hidden, but it is only one", REVIEW_CASES)
def hidden_output_once(s: Script) -> None:
    s.attempts(ADD, ADD)
    s.run(red("error: [redacted]"), "ruff check")
    s.edit()
    s.attempts(ADD, ADD)


@_case("unknown", "another check failed on something new each time", REVIEW_CASES)
def another_check_moved_on(s: Script) -> None:
    for n in range(4):
        if n:
            s.edit()
        s.run(red(f"error: unused import {n}"), "ruff check")
        s.run(ADD)


@_case("stuck", "two checks fail, each the same way every time", REVIEW_CASES)
def two_checks_in_the_same_loop(s: Script) -> None:
    for n in range(4):
        if n:
            s.edit()
        s.run(red("error: unused import"), "ruff check")
        s.run(ADD)


@_case("productive", "a check that passes now had failed long before", REVIEW_CASES)
def passes_now_but_failed_before(s: Script) -> None:
    s.attempts(red("error: unused import"), GREEN, command="ruff check")
    s.attempts(ADD, ADD)
    s.run(GREEN, "ruff check")
    s.edit()
    s.attempts(ADD, ADD)


__all__ = ["ADD", "CASES", "GREEN", "REVIEW_CASES", "START", "Case", "Script", "red"]
