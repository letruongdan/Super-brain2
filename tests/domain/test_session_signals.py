"""SP6 step 2: how commands ended, and which failures came back (spec 12.1, 12.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.composition.session_report_entry import parse_session_args, render_sessions
from superbrain.domain.session_report import MAX_SESSIONS, QUIET, JudgedSession, build_session_report
from superbrain.domain.session_signals import (
    MAX_COMMAND_TEXT,
    MAX_ERROR_TEXT,
    MAX_ERRORS,
    NOT_COMPARED,
    SessionSignals,
    StepKind,
    error_lines,
    is_in_parts,
    output_digest,
    read_session,
    read_step,
)
from superbrain.ports.session_report import Origin, SessionHead, SessionOverview
from tests.support.session_cases import ADD, GREEN, START, Script, red

HIDDEN = red("E   assert '[redacted]' == 'ok'", "KeyError: 'a'")
STOPPED = {"error": "Exit code 1", "is_interrupt": True}


def signals(script: Script, *holes: tuple[int, int]) -> SessionSignals:
    return read_session([read_step(call) for call in script.calls], holes)


def times(script: Script, *holes: tuple[int, int]) -> list[tuple[int, int]]:
    return [(same.times, same.after_an_edit) for same in signals(script, *holes).same_failures]


def tries(*results: Any, command: str = "pytest") -> Script:
    script = Script()
    script.attempts(*results, command=command)
    return script


# --- the same failure in a row ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("results", "found"), [
    ([ADD, ADD], []),
    ([ADD, ADD, ADD], [(3, 2)]),
    ([ADD] * 7, [(7, 6)]),
    ([ADD, ADD, ADD, GREEN, ADD, ADD, ADD], [(3, 2), (3, 2)]),
    ([ADD, ADD, GREEN, ADD, ADD], []),
    ([ADD, ADD, STOPPED, ADD, ADD], []),
    ([ADD, ADD, red("KeyError: 'x'"), ADD, ADD], []),
    ([red("KeyError: 'x'"), ADD, ADD, ADD, red("KeyError: 'x'")], [(3, 2)]),
    ([ADD, ADD, {**ADD, "error": ADD["error"].replace("code 1", "code 2")}], []),
    ([HIDDEN] * 5, []),
    ([ADD, ADD, HIDDEN, ADD, ADD], []),
    ([red("KeyError: 'x'", "... [512 characters truncated] ...")] * 5, []),
    ([red("Received: 1"), red("Received: 2"), red("Received: 3")], []),
    ([red()] * 3, [(3, 2)]),
    ([GREEN] * 5, []),
])
def test_the_same_failure_in_a_row(results: list[Any], found: list[tuple[int, int]]) -> None:
    assert times(tries(*results)) == found


def test_what_a_row_of_failures_says() -> None:
    script = tries(ADD, ADD, ADD, command="pytest " + "x" * 300)
    [same] = signals(script).same_failures
    assert same.command == ("pytest " + "x" * 300)[:MAX_COMMAND_TEXT]
    assert (same.first_at, same.last_at) == (script.calls[1].recorded_at, script.calls[-1].recorded_at)
    assert same.error == "E       AssertionError: add(2, 3) must be 5"
    assert [same.error for same in signals(tries(red(), red(), red())).same_failures] == [""]


def test_only_edits_in_the_checkout_between_two_runs_count_as_a_change() -> None:
    script = Script()
    script.edit()
    script.run(ADD)
    script.run(ADD)
    script.edit(inside=False)
    script.edit()
    script.calls[-1] = replace(script.calls[-1], finished=False)  # asked for, and perhaps never done
    script.run(ADD)
    script.edit()
    script.edit()
    script.run(ADD)
    script.edit()
    assert times(script) == [(4, 1)]


def test_the_same_command_means_the_same_text_directory_and_shell() -> None:
    script = Script()
    changes: tuple[dict[str, Any], ...] = ({}, {"cwd": "there"}, {"tool": "PowerShell"}, {"command": "pytest -v"})
    for change in changes:
        script.run(ADD, **{"command": "pytest", **change})
        script.run(ADD, **{"command": "pytest", **change})
    assert times(script) == []


def test_a_command_with_a_hidden_part_is_never_the_same_as_another() -> None:
    script = tries(ADD, ADD, ADD, ADD, command="pytest [redacted]")
    assert times(script) == [] and signals(script).failed == 4


def test_other_commands_may_run_in_between() -> None:
    script = Script()
    for _ in range(3):
        script.run(ADD)
        script.run(GREEN, "ruff check")
        script.run(None, "make | tail")
    assert times(script) == [(3, 0)]


@pytest.mark.parametrize(("sequence", "found"), [(0, [(3, 2)]), (1, []), (4, []), (8, []), (9, [(3, 2)])])
def test_a_row_does_not_go_across_a_missing_record(sequence: int, found: list[tuple[int, int]]) -> None:
    script = Script(first=1)
    script.attempts(ADD, ADD, ADD)
    assert times(script, (sequence, sequence)) == found


def test_a_text_that_is_not_kept_ends_a_row() -> None:
    script = tries(ADD, ADD)
    script.edit()
    script.run(ADD, kept=False)
    script.attempts(ADD, ADD)
    found = signals(script)
    assert (found.same_failures, found.failed, found.no_outcome, found.unreadable) == ((), 4, 1, 1)


def _swap(script: Script, one: int, other: int) -> None:
    first, second = script.calls[one], script.calls[other]
    script.calls[one] = replace(first, sequence=second.sequence)
    script.calls[other] = replace(second, sequence=first.sequence)


def test_two_runs_at_the_same_time_are_not_in_a_row() -> None:
    script = tries(ADD, ADD, ADD)
    _swap(script, 4, 6)
    assert signals(script).failed == 3 and times(script) == []


def test_a_change_during_a_run_is_not_a_change_before_the_next() -> None:
    script = tries(ADD, ADD, ADD)
    _swap(script, 1, 2)
    assert times(script) == [(3, 1)]


def test_input_order_does_not_matter() -> None:
    script = tries(ADD, ADD, ADD, GREEN)
    assert read_session([read_step(call) for call in reversed(script.calls)], ()) == signals(script)


# --- how commands ended ----------------------------------------------------------------------------------------------


def test_every_command_is_counted_once_by_how_it_ended() -> None:
    script = Script()
    for result in (GREEN, ADD, ADD, None, STOPPED):
        script.run(result)
    for command in ("pytest | tail", "curl [redacted]", "! pytest"):
        script.run(GREEN, command)
        script.run(ADD, command)
    found = signals(script)
    assert (found.zero, found.in_parts, found.failed, found.no_outcome) == (4, 3, 5, 2)
    assert found.commands == 11 and not found.records_missing


@pytest.mark.parametrize(("result", "command", "found"), [
    (GREEN, "pytest", (1, 0, 0)), (ADD, "pytest", (0, 1, 0)), (GREEN, "pytest | tail", (1, 0, 1)),
])
def test_a_command_whose_start_was_lost_still_counts(result: Any, command: str, found: tuple[int, int, int]) -> None:
    script = Script()
    script.run(result, command)
    lost = signals(script)
    script.calls = script.calls[1:]
    seen = signals(script)
    assert (seen.zero, seen.failed, seen.in_parts) == (lost.zero, lost.failed, lost.in_parts) == found
    assert (lost.records_missing, seen.records_missing, len(seen.failures)) == (False, True, found[1])


def test_a_command_that_changed_files_still_says_how_it_ended() -> None:
    script = Script()
    script.run({**GREEN, "bashEditDiff": {"files": []}})
    script.run({**GREEN, "backgroundTaskId": "x"})
    assert (signals(script).zero, signals(script).no_outcome) == (1, 1)


def test_missing_records_are_said() -> None:
    script = tries(GREEN)
    assert not signals(script).records_missing and signals(script, (50, 50)).records_missing


def seconds(script: Script, *holes: tuple[int, int]) -> list[float | None]:
    return [found.seconds for found in signals(script, *holes).later_zeros]


def test_time_to_zero_starts_at_the_first_failure_of_the_row() -> None:
    script = tries(ADD, red("KeyError: 'x'"), GREEN)
    script.attempts(ADD, GREEN)
    assert seconds(script) == [60.0, 30.0]
    first, _ = signals(script).later_zeros
    assert (first.command, first.failures, first.at) == ("pytest", 2, script.calls[7].recorded_at)
    assert seconds(script, (2, 2)) == [30.0, 30.0]
    assert seconds(script, (10, 10)) == [60.0]


@pytest.mark.parametrize(("result", "took"), [(None, 30.0), (STOPPED, 30.0), (HIDDEN, 70.0)])
def test_a_run_in_between_that_did_not_clearly_fail_starts_the_time_again(result: Any, took: float) -> None:
    script = Script()
    script.run(ADD)
    script.run(result)
    script.attempts(ADD, GREEN)
    assert seconds(script) == [took]


def test_a_later_zero_needs_a_change_and_a_known_end() -> None:
    script = Script()
    script.run(ADD)
    script.run(GREEN)
    assert seconds(script) == []
    assert seconds(tries(ADD, STOPPED, GREEN)) == []
    assert seconds(tries(ADD, GREEN, command="pytest [redacted]")) == []
    script = Script()
    script.run(ADD)
    script.edit()
    script.now -= timedelta(hours=1)
    script.run(GREEN)
    assert seconds(script) == [None]  # the clock went back


# --- one notification ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"facts": {}}, {"payload": None}, {"payload": {"tool_name": "Bash"}},
    {"payload": {"tool_input": {"command": "pytest"}}},
])
def test_a_notification_without_what_it_needs_is_lost(change: dict[str, Any]) -> None:
    script = Script()
    script.run(None)
    assert read_step(replace(script.calls[0], **change)).kind is StepKind.LOST


def test_a_notification_without_a_directory_ends_a_row() -> None:
    script = tries(ADD, ADD, ADD)
    script.calls[3] = replace(script.calls[3], facts={**script.calls[3].facts, "cwd_ref": None})
    found = signals(script)
    assert (found.failed, found.unreadable, found.same_failures) == (3, 1, ())


@pytest.mark.parametrize(("command", "several"), [
    ("pytest", False), ("cd app && pytest", False), ("pytest 2>&1", False), ("pytest > out.txt 2>&1", False),
    ("pytest &> out.txt", False), ("pytest | tail", True), ("pytest; echo", True), ("pytest || true", True),
    ("pytest &", True), ("pytest\necho", True), ("echo $(pytest)", True), ("echo `pytest`", True),
    ("pytest 2>&1 | tail -60", True), ("! pytest", True), ("cat <(pytest)", True),
    ("tee >(cat)", True), ("cd app && ! pytest", True), ("curl [redacted]", True),
    ("pytest -k 'not!x'", False),
])
def test_a_command_in_parts(command: str, several: bool) -> None:
    assert is_in_parts(command) is several


@pytest.mark.parametrize(("one", "other"), [
    ("a.py:10: error: bad", "a.py:12: error: bad"),
    ("a.rs:10:4: error: bad", "a.rs:12:9: error: bad"),
    ('File "a.py", line 3: SyntaxError', 'File "a.py", line 44: SyntaxError'),
    ("2026-12-01 10:00:01,123 ERROR x", "2026-12-02T11:00:00Z ERROR x"),
    ("error in /tmp/pytest-1/a.py", "error in /tmp/pytest-22/x/a.py"),
    (r"error in C:\Users\dan\AppData\Local\Temp\ab1\a.py", r"error in C:\Users\dan\AppData\Local\Temp\zz\a.py"),
    ("\x1b[31merror: bad\x1b[0m", "error: bad"),
    ("KeyError: <X object at 0x7f12ab>", "KeyError: <X object at 0x7f12ff>"),
])
def test_what_changes_from_run_to_run_is_left_out(one: str, other: str) -> None:
    assert error_lines(f"Exit code 1\n{one}") == error_lines(f"Exit code 1\n{other}") != ()


@pytest.mark.parametrize(("one", "other"), [
    ("AssertionError: 2 == 3", "AssertionError: 2 == 4"),
    ("error: expected:5", "error: expected:6"),
    ("error: took 900 ms", "error: took 700 ms"),
    ("error: due 2026-12-01", "error: due 2026-12-02"),
    ("error: flags 0x01", "error: flags 0x02"),
    ("error: no 0b8e1f2a-1111-2222-3333-444444444444", "error: no aaaaaaaa-1111-2222-3333-444444444444"),
    ("error: " + "x" * 300 + "a", "error: " + "x" * 300 + "b"),
    ("a.py:1: error: bad", "b.py:1: error: bad"),
    ("KeyError: 'a'", "KeyError: 'b'"),
])
def test_another_error_stays_another_error(one: str, other: str) -> None:
    assert error_lines(f"Exit code 1\n{one}") != error_lines(f"Exit code 1\n{other}")


def _same(one: str, other: str) -> bool:
    return output_digest(f"Exit code 1\n{one}") == output_digest(f"Exit code 1\n{other}")


@pytest.mark.parametrize(("one", "other"), [
    ("=== 1 failed, 2 passed in 0.12s ===", "=== 1 failed, 2 passed in 63.50s (0:01:03) ==="),
    ("1 failed in 0.12s", "1 failed in 0.90s"),
    ("test result: FAILED. 1 failed; finished in 0.00s", "test result: FAILED. 1 failed; finished in 1.52s"),
    ("--- FAIL: TestAdd (0.00s)", "--- FAIL: TestAdd (0.31s)"),
    ("FAIL\texample.com/calc\t0.003s", "FAIL\texample.com/calc\t0.010s"),
    ("Time:        1.2 s, estimated 2 s", "Time:        3 s"),
    ("src/a.ts(12,5): error TS1: x", "src/a.ts(14,5): error TS1: x"),
    (r"C:\Work\a.py:3: x", r"C:\Work\a.py:9: x"),
    ('  File "a.py", line 3, in f', '  File "a.py", line 30, in f'),
    ("[2026-12-01 10:00:01] started", "[2026-12-01 10:00:09] started"),
    ("\x1b[31mx\x1b[0m", "x"),
])
def test_what_a_runner_adds_does_not_make_two_outputs_differ(one: str, other: str) -> None:
    assert _same(one, other)


@pytest.mark.parametrize(("one", "other"), [
    ("=== 1 failed, 2 passed in 0.12s ===", "=== 1 failed, 3 passed in 0.12s ==="),
    ("connect to example.com:8080", "connect to example.com:9090"),
    ("http://host.rs:8080/x", "http://host.rs:9090/x"),
    ("- 2026-12-01 10:00:01", "- 2026-12-01 10:00:09"),
    ("2026-12-01 10:00:01", "2026-12-01 10:00:09"),
    ("expected line 3", "expected line 4"),
    ("took (900 ms)", "took (700 ms)"),
    ("Time: 900 ms", "Time: 700 ms"),
    ("v.c(1,2)", "v.c(1,3)"),
    ("Received: 4", "Received: 5"),
    ("  indented", "indented"),
    ("a  b", "a b"),
    ("a", "a\n"),
    ("a\nb", "a\vb"),
    ("a\nb", "a\r\nb"),
    ("\x1b[2Ka", "a"),
    ("\x1b[1Aa", "a"),
    ("actual: 3", "actual: 4"),
    ('error: "a", line 1', 'error: "a", line 2'),
    ("a.py:3: bad", "a.py:#: bad"),
    ("x" * 3_000 + "a", "x" * 3_000 + "b"),
])
def test_any_other_difference_makes_two_outputs_differ(one: str, other: str) -> None:
    assert not _same(one, other)


@pytest.mark.parametrize("line", [
    "Tests:       1 failed, 11 passed, 12 total", "Test Suites: 1 failed, 1 total", "FAILED (failures=1, errors=2)",
    "make: *** [Makefile:2: test] Error 1", "npm error Lifecycle script failed", "404 not found",
    "error: Process completed with exit code 1", "test result: FAILED. 0 passed; 1 failed; finished in 0.00s",
])
def test_a_line_that_does_not_say_what_failed_names_no_error(line: str) -> None:
    assert error_lines(f"Exit code 1\n{line}") == ()


def test_only_lines_that_name_an_error_are_kept() -> None:
    text = "Exit code 1\nran 3 tests\n2 failed, 1 passed\nFound 3 errors.\n=== 1 error in 0.1s ===\nerror:  bad\nterror"
    assert error_lines(text) == ("error:  bad",)
    assert error_lines("Exit code 1\nerror: [redacted]\nerror: b2b\nerror: " + "x" * 5_000) == ("error: b2b",)
    lines = [f"error: number {n} {'x' * 500}" for n in range(MAX_ERRORS + 1)]
    found = error_lines("\n".join(("Exit code 1", *lines)))
    assert (len(found), {len(line) for line in found}) == (MAX_ERRORS, {MAX_ERROR_TEXT})


# --- the report ------------------------------------------------------------------------------------------------------

LATER = START + timedelta(days=60)


def _session(script: Script, repo: str = "r") -> JudgedSession:
    at = [call.recorded_at for call in script.calls]
    head = SessionHead(repo, "claude-code", "s", script.session, min(at), max(at), len(script.calls),
                       script.calls[-1].sequence, ())
    return JudgedSession(head, signals(script))


def _script(day: int, *results: Any) -> Script:
    script = Script(session=f"day-{day}", start=START + timedelta(days=day))
    script.attempts(*results)
    return script


def _report(*judged: JudgedSession, not_read: Sequence[SessionHead] = (), **overview: Any) -> dict[str, Any]:
    heads = (*(item.head for item in judged), *overview.pop("heads", ()))
    ordered = sorted(judged, key=lambda item: item.head.last_at, reverse=True)
    found = SessionOverview(sessions=heads, **overview)
    return build_session_report(found, ordered, not_read=not_read, now=LATER, since=None)


def test_an_empty_store_gives_unknown_and_not_zero() -> None:
    report = _report()
    assert (report["groups"], report["repeated_errors"], report["label"]) == ([], [], "correlation")
    script = Script()
    script.edit()
    [group] = _report(_session(script))["groups"]
    assert (group["failure_rate"], group["median_seconds_to_0"]) == (None, None)


def test_groups_count_sessions_commands_and_time_to_pass() -> None:
    piped = _script(2)
    piped.run(GREEN, "pytest | tail")
    piped.run(ADD, kept=False)
    report = _report(
        _session(_script(0, ADD, ADD, ADD, ADD)), _session(_script(1, ADD, GREEN)), _session(piped),
        _session(_script(3, ADD, GREEN), "other"), repos={"r": ("app",), "other": ()},
    )
    other, group = report["groups"]
    assert (other["repo"], group["repo"]) == ("other", "r")
    assert (group["sessions"], group["ended_with_0"], group["failed"], group["of_them_in_parts"]) == (3, 2, 5, 1)
    assert (group["no_outcome"], group["unreadable"], group["sessions_with_missing_records"]) == (1, 1, 1)
    assert group["failure_rate"] == 0.714
    assert (group["later_zeros"], group["median_seconds_to_0"]) == (1, 30)
    assert [(item["repo"], item["command"], item["failures"]) for item in report["later_zeros"]] == [
        ("other", "pytest", 1), ("r", "pytest", 1)
    ]
    assert [(item["failed"], item["records_missing"]) for item in report["sessions"]] == [
        (1, False), (0, True), (1, False), (4, False)
    ]
    assert report["repos"] == {"r": ["app"], "other": []}


def test_the_failures_that_came_most_often_are_first() -> None:
    report = _report(
        _session(_script(0, *[ADD] * 4)), _session(_script(1, *[ADD] * 5), "other"), _session(_script(2, *[ADD] * 4)),
    )
    assert [(item["times"], item["repo"], item["session_started"][:10]) for item in report["same_failures"]] == [
        (5, "other", "2026-12-02"), (4, "r", "2026-12-03"), (4, "r", "2026-12-01")
    ]
    assert report["same_failures_omitted"] == 0


def test_what_was_not_read_is_still_counted() -> None:
    done = _session(_script(0, ADD)).head
    fresh = (LATER - QUIET + timedelta(seconds=1)).isoformat()
    report = _report(heads=(
        replace(done, usable=0), replace(done, last_at=fresh), replace(done, usable=0, last_at=fresh),
        replace(done, usable=0, last_at=(LATER - QUIET).isoformat()), replace(done, tool="codex"),
        replace(done, tool="codex", session_ref="two"),
    ), older_sessions=3, without_session=4, repos_not_captured=5, not_read=[done] * 6)
    [group] = report["groups"]
    assert (group["sessions"], group["still_open"], group["without_a_command_or_edit"]) == (0, 2, 2)
    assert group["not_read"] == 6
    coverage = report["coverage"]
    assert [item["sessions"] for item in coverage["unavailable"]] == [2]
    assert list(coverage.values())[:4] == [6, 3, 4, 5]


def test_an_error_is_repeated_when_two_sessions_of_one_repository_met_it() -> None:
    missing = red("ModuleNotFoundError: No module named 'x'")
    first = _script(0, missing, missing, GREEN)
    report = _report(
        _session(first), _session(_script(1, missing)), _session(_script(2, ADD)), _session(_script(3, ADD), "other"),
    )
    [found] = report["repeated_errors"]
    assert (found["error"], found["sessions"]) == ("ModuleNotFoundError: No module named 'x'", 2)
    assert found["first"] == first.calls[1].recorded_at and found["last"].startswith("2026-12-02T09:00:20")


def test_before_and_after_follow_the_first_offer() -> None:
    idle = Script(session="idle", start=START + timedelta(days=7))
    idle.edit()
    gone = _script(6, ADD)
    gone.calls = [replace(call, payload=None) for call in gone.calls]
    offered = (START + timedelta(days=3)).isoformat().replace("+00:00", ".000000Z")
    judged = [_session(_script(day, result)) for day, result in enumerate((ADD, GREEN, ADD, GREEN, ADD))]
    origins = (
        Origin("skill", "f", "Add numbers", "r", "day-2", offered), Origin("lesson", "l", "", "r", "day-3", offered),
        Origin("lesson", "new", "", "r", "day-2", None), Origin("lesson", "old", "", "r", "not-kept", offered),
    )
    head = replace(_session(_script(8, ADD)).head, usable=0)
    report = _report(
        *judged, _session(gone), _session(idle), _session(_script(9, ADD), "other"), origins=origins,
        not_read=[replace(head, session_ref="long", usable=9), replace(head, session_ref="day-2"),
                  replace(head, repo_id="other"), replace(head, first_at="2026-11-01", last_at="2026-11-02")],
        heads=(replace(head, session_ref="lost", holes=((1, 2),)), replace(head, session_ref="reads"),
               replace(head, session_ref="codex", tool="codex", holes=((1, 2),)),
               replace(head, session_ref="open", holes=((1, 2),), last_at=LATER.isoformat())),
    )
    [row] = report["before_and_after"]
    assert (row["item"], row["errors"]) == ("f", 2)
    assert row["before"] == {"seen": 1, "sessions": 2, "partly_read": 0, "not_read": 1}
    assert row["after"] == {"seen": 1, "sessions": 2, "partly_read": 0, "not_read": 3}
    assert (report["never_offered"], report["without_a_known_error"]) == (1, 2)


def test_a_session_that_was_running_when_it_was_offered_is_on_neither_side() -> None:
    running = _script(1, ADD, ADD)
    origin = Origin("skill", "f", "T", "r", "day-0", running.calls[2].recorded_at)
    [row] = _report(_session(_script(0, ADD)), _session(running), origins=(origin,))["before_and_after"]
    assert row["before"] == row["after"] == {"seen": 0, "sessions": 0, "partly_read": 0, "not_read": 0}


def test_a_session_counts_as_read_only_when_the_end_of_a_command_is_known() -> None:
    nothing, partly, unfinished, edits = (_script(day, ADD, ADD) for day in (2, 3, 4, 5))
    nothing.calls = [replace(call, payload=None) for call in nothing.calls]
    partly.calls = partly.calls[1:]
    unfinished.calls = unfinished.calls[:1]
    edits.calls = [replace(edits.calls[2], sequence=1), replace(edits.calls[3], sequence=2, payload=None)]
    after = [nothing, partly, unfinished, edits, _script(6, ADD), _script(7, red("KeyError: 'x'"))]
    origin = Origin("skill", "f", "T", "r", "day-0", _script(1).now.isoformat())
    [row] = _report(_session(_script(0, ADD)), *map(_session, after), origins=(origin,))["before_and_after"]
    assert row["after"] == {"seen": 2, "sessions": 3, "partly_read": 1, "not_read": 3}


def test_a_long_report_stays_short_and_says_what_is_left_out() -> None:
    failures = red(*(f"error {n} {'x' * 190}" for n in range(50)))
    report = _report(*(_session(_script(day % 50, *[failures] * 3), f"repo-{day % 120}") for day in range(130)))
    assert report["sessions_omitted"] == 130 - len(report["sessions"]) == 130 - MAX_SESSIONS
    assert (report["groups_omitted"], report["same_failures_omitted"], len(report["same_failures"])) == (20, 110, 20)
    zeros = _report(_session(_script(0, *[ADD, GREEN] * 25)))
    assert (len(zeros["later_zeros"]), zeros["later_zeros_omitted"]) == (20, 5)
    again = [_session(_script(day, failures)) for day in range(2)]
    assert _report(*again)["repeated_errors_omitted"] == 30
    text = "\n".join(render_sessions(report))
    assert "110 more commands not shown" in text and "20 more repositories not shown" in text


def test_the_text_says_what_was_seen_and_what_was_not() -> None:
    done = _session(_script(0, ADD, ADD, ADD, ADD))
    report = _report(
        done, _session(_script(1, ADD)), not_read=[done.head] * 7, heads=(replace(done.head, tool="codex"),),
        repos={"r": ("app",)}, repos_not_captured=2, origins=(Origin("skill", "f", "T", "r", "day-0", "2026-12-02"),),
    )
    text = "\n".join(render_sessions(report))
    assert "Not compared: colours, the time at the start" in text and "1 failures before" not in text
    assert "app, claude-code: 2 ended, 0 of them with missing records" in text
    assert "Failure rate: 100.0%, expected" in text and "4 times, 3 of them after a file changed, app, 2026" in text
    assert "    pytest\n    E       AssertionError: add(2, 3) must be 5" in text
    assert "to keep this short: 7" in text and "capture off: 2" in text and "app, codex: 1 sessions" in text
    assert "after: seen in 1 of 1 sessions, 0 of them only partly read; 0 more not read" in text
    assert "with the same output: none" in "\n".join(render_sessions(_report()))


def test_the_text_names_what_ended_with_0_and_what_that_does_not_show() -> None:
    script = _script(0, ADD, ADD, GREEN)
    script.run(GREEN, "make | tail")
    script.run(ADD, kept=False)
    report = _report(_session(script))
    text = "\n".join(render_sessions(report))
    assert "Commands: 2 ended with 0, 2 failed, 1 with an unknown end" in text
    assert "Of those that ended with 0, 1 have a pipe" in text and "commands may be missing: 1" in text
    assert "  2 failures before, 60 s after the first failure, r, 2026-12-01T09:01:20.000000Z\n    pytest" in text
    listed = {key for part in ("groups", "sessions") for item in report[part] for key in item}
    explained = {key for key in listed if key in report["definitions"]}
    assert explained >= {"ended_with_0", "of_them_in_parts", "failed", "no_outcome", "unreadable", "records_missing"}
    assert NOT_COMPARED in report["definitions"]["same_failures"]
    assert set(report) >= {"same_failures", "later_zeros", "before_and_after"} <= set(report["definitions"])


def test_a_clock_that_went_back_hides_the_time_and_not_the_command() -> None:
    script = _script(0, ADD)
    script.edit()
    script.now -= timedelta(hours=1)
    script.run(GREEN)
    report = _report(_session(script))
    assert (report["groups"][0]["later_zeros"], report["groups"][0]["median_seconds_to_0"]) == (1, None)
    assert "1 failures before, the clock went back" in "\n".join(render_sessions(report))


def test_since_is_shown_as_it_was_used() -> None:
    since = START + timedelta(microseconds=500_000)
    report = build_session_report(SessionOverview(), [], not_read=[], now=LATER, since=since)
    assert report["since"] == since.isoformat()


def test_the_command_takes_the_same_options_as_the_report(tmp_path: Path) -> None:
    profile = str(tmp_path / "profile.json")
    parsed = parse_session_args(["report", "sessions", "--profile", profile, "--json"])
    assert parsed is not None and parsed.as_json
    assert parse_session_args(["report", "--profile", profile]) is None
    assert parse_session_args(["report", "sessions", "sessions", "--profile", profile]) is None
