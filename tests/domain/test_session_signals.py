"""SP6 step 2: which sessions went in circles, and which errors came back (spec 12.1, 12.4)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.composition.session_report_entry import parse_session_args, render_sessions
from superbrain.domain.session_report import MAX_SESSIONS, QUIET, JudgedSession, build_session_report
from superbrain.domain.session_signals import (
    MAX_ERROR_TEXT,
    MAX_ERRORS,
    SessionSignals,
    StepKind,
    Why,
    can_hide_a_failure,
    error_lines,
    output_digest,
    read_session,
    read_step,
)
from superbrain.ports.session_report import Origin, SessionHead, SessionOverview
from tests.support.session_cases import ADD, CASES, GREEN, REVIEW_CASES, START, Script, red

# What the notifications cannot show. None of these is called stuck.
KNOWN_MISSES = {
    name: "unknown" for name in (
        "two_failures_in_turn", "fewer_failures_each_time", "mutations_undone_by_an_edit",
        "mutations_undone_in_the_shell", "several_tests_first", "passed_with_another_option",
        "same_failure_with_noise", "getting_faster",
        "other_test_each_time", "other_value_each_time",
    )
}


def signals(script: Script, *holes: tuple[int, int]) -> SessionSignals:
    lost = [(gap.sequence, gap.sequence + gap.count - 1) for gap in script.gaps]
    return read_session([read_step(call) for call in script.calls], [*lost, *holes])


@pytest.mark.parametrize("case", [*CASES, *REVIEW_CASES], ids=lambda case: case.name)
def test_each_labelled_session(case: Any) -> None:
    assert signals(case.script).result == KNOWN_MISSES.get(case.name, case.label), case.why


def test_no_false_alarm_in_the_sessions_labelled_beforehand() -> None:
    called = [case.label for case in CASES if signals(case.script).result == "stuck"]
    assert called == ["stuck"] * 5 and sum(case.label == "stuck" for case in CASES) == 7


def test_input_order_does_not_matter() -> None:
    script = CASES[0].script
    assert read_session([read_step(call) for call in reversed(script.calls)], ()) == signals(script)


def test_an_edit_that_ends_after_the_run_started_is_not_a_new_try() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD)
    script.run(ADD)
    assert signals(script).why is Why.TOO_LITTLE


@pytest.mark.parametrize(("sequence", "why"), [
    (0, Why.SAME_FAILURE), (1, Why.MISSING), (12, Why.MISSING), (99, Why.MISSING),
])
def test_a_gap_matters_from_the_loop_on(sequence: int, why: Why) -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, ADD)
    assert signals(script, (sequence, sequence)).why is why


def test_only_the_last_four_tries_have_to_be_known() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, ADD, ADD, ADD)
    assert signals(script, (2, 2)).result == "stuck"


@pytest.mark.parametrize(("last", "why"), [(GREEN, Why.WENT_ON), (None, Why.TOO_LITTLE)])
def test_a_command_after_the_loop_that_did_not_fail_ends_the_claim(last: Any, why: Why) -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, ADD)
    script.run(last, "make deploy")
    assert signals(script).why is why


def test_a_command_that_ran_beside_the_last_try_and_passed_ends_the_claim() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD)
    script.edit()
    script.run(GREEN, "make deploy")
    script.run(ADD)
    [begun, passed] = script.calls[-4:-2]
    script.calls[-4:] = [begun, *script.calls[-2:], replace(passed, sequence=script.calls[-1].sequence + 1)]
    assert signals(script).why is Why.WENT_ON


def test_a_failed_search_after_the_loop_changes_nothing() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, ADD)
    script.run(red(), "grep -rn x src")
    assert signals(script).result == "stuck"


def test_even_a_harmless_command_without_a_clear_end_between_the_last_tries_ends_the_claim() -> None:
    script = Script()
    for number in range(4):
        if number:
            script.edit()
        script.run(GREEN, "ls | head")
        script.run(ADD)
    assert signals(script).why is Why.TOO_LITTLE


def test_another_exit_code_is_another_failure() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, {**ADD, "error": ADD["error"].replace("code 1", "code 2")})
    assert signals(script).why is Why.TOO_LITTLE


def test_a_result_without_its_start_is_a_missing_record() -> None:
    script = Script()
    script.run(GREEN)
    found = read_session([read_step(script.calls[1])], ())
    assert (found.why, found.complete, found.passed) == (Why.MISSING, False, 0)


def test_time_to_pass_starts_at_the_first_failure() -> None:
    script = Script()
    script.attempts(ADD, ADD, GREEN)
    script.attempts(ADD, GREEN)
    assert signals(script).seconds_to_pass == (60.0, 30.0)
    assert signals(script, (2, 2)).seconds_to_pass == (30.0,)


def test_time_to_pass_starts_again_after_a_run_without_a_result() -> None:
    script = Script()
    script.run(ADD)
    script.run(None)
    script.attempts(ADD, GREEN)
    assert signals(script).seconds_to_pass == (30.0,)


def test_a_clock_that_went_back_gives_no_time() -> None:
    script = Script()
    script.run(ADD)
    script.edit()
    script.now -= timedelta(hours=1)
    script.run(GREEN)
    assert (signals(script).result, signals(script).seconds_to_pass) == ("productive", ())


def test_a_fix_with_a_gap_inside_is_not_counted_as_progress() -> None:
    script = Script()
    script.run(ADD)
    script.lose()
    script.edit()
    script.run(GREEN)
    assert (signals(script).why, signals(script).seconds_to_pass) == (Why.MISSING, ())


def test_passing_again_without_a_change_is_not_progress() -> None:
    script = Script()
    script.run(ADD)
    script.run(GREEN)
    assert (signals(script).why, signals(script).seconds_to_pass) == (Why.TOO_LITTLE, ())


def test_commands_are_counted_by_how_they_ended() -> None:
    script = Script()
    for result in (GREEN, ADD, ADD, None, {"error": "Exit code 1", "is_interrupt": True}):
        script.run(result)
    script.run(GREEN, "pytest | tail")
    found = signals(script)
    assert (found.passed, found.failed, found.no_outcome, found.may_hide) == (1, 2, 2, 1)


def test_a_command_that_changed_files_still_says_how_it_ended() -> None:
    script = Script()
    script.run({**GREEN, "bashEditDiff": {"files": []}})
    script.run({**GREEN, "backgroundTaskId": "x"})
    assert (signals(script).passed, signals(script).no_outcome) == (1, 1)


@pytest.mark.parametrize(("results", "complete"), [
    ([GREEN, ADD], True), ([None], False), ([red()], False), ([{**ADD, "is_interrupt": True}], False),
])
def test_a_session_is_complete_only_when_every_command_is_clear(results: list[Any], complete: bool) -> None:
    script = Script()
    for result in results:
        script.run(result)
    assert signals(script).complete is complete
    assert signals(script, (50, 50)).complete is False
    script.run(GREEN, "a; b")
    assert signals(script).complete is False


def test_a_failure_with_a_hidden_error_line_is_not_complete_and_keeps_the_others() -> None:
    script = Script()
    script.run(red("ERROR [redacted]", "KeyError: 'a'"))
    assert signals(script).complete is False
    assert [failure.errors for failure in signals(script).failures] == [frozenset({"KeyError: 'a'"})]


@pytest.mark.parametrize("command", ["! pytest", "cd app && ! pytest", "(! pytest)"])
def test_an_exit_code_that_is_turned_around_says_nothing(command: str) -> None:
    script = Script()
    script.run(GREEN, command)
    script.run(ADD, command)
    assert (signals(script).no_outcome, signals(script).failed) == (2, 0)


@pytest.mark.parametrize(("command", "hides"), [
    ("pytest", False), ("cd app && pytest", False), ("pytest 2>&1", False), ("pytest > out.txt 2>&1", False),
    ("pytest &> out.txt", False), ("pytest | tail", True), ("pytest; echo", True), ("pytest || true", True),
    ("pytest &", True), ("pytest\necho", True), ("echo $(pytest)", True), ("echo `pytest`", True),
    ("pytest 2>&1 | tail -60", True),
])
def test_commands_that_can_hide_a_failure(command: str, hides: bool) -> None:
    assert can_hide_a_failure(command) is hides


def test_a_step_keeps_no_command_and_no_path() -> None:
    script = Script()
    script.run(ADD, "pytest secret-folder")
    script.edit(path="secret-folder/a.py")
    steps = [read_step(call) for call in script.calls]
    assert "secret-folder" not in json.dumps([asdict(step) for step in steps])
    assert [step.kind for step in steps] == [StepKind.START, StepKind.END, StepKind.EDIT]


@pytest.mark.parametrize("change", [
    {"facts": {}}, {"payload": None}, {"payload": {"tool_name": "Bash"}},
    {"payload": {"tool_input": {"command": "pytest"}}},
])
def test_a_notification_without_what_it_needs_is_lost(change: dict[str, Any]) -> None:
    script = Script()
    script.run(None)
    assert read_step(replace(script.calls[0], **change)).kind is StepKind.LOST


@pytest.mark.parametrize(("one", "other"), [
    ("a.py:10: error: bad", "a.py:12: error: bad"),
    ("a.rs:10:4: error: bad", "a.rs:12:9: error: bad"),
    ('File "a.py", line 3: SyntaxError', 'File "a.py", line 44: SyntaxError'),
    ("2026-12-01 10:00:01,123 ERROR x", "2026-12-02T11:00:00Z ERROR x"),
    ("error in /tmp/pytest-1/a.py", "error in /tmp/pytest-22/x/a.py"),
    (r"error in C:\Users\dan\AppData\Local\Temp\ab1\a.py", r"error in C:\Users\dan\AppData\Local\Temp\zz\a.py"),
    ("\x1b[31merror: bad\x1b[0m", "error:   bad"),
    ("KeyError: <X object at 0x7f12ab>", "KeyError: <X object at 0x7f12ff>"),
])
def test_what_changes_from_run_to_run_is_left_out(one: str, other: str) -> None:
    assert error_lines(f"Exit code 1\n{one}") == error_lines(f"Exit code 1\n{other}") != ((), True)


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
    ("x" * 3_000 + "a", "x" * 3_000 + "b"),
])
def test_any_other_difference_makes_two_outputs_differ(one: str, other: str) -> None:
    assert not _same(one, other)


@pytest.mark.parametrize("text", ["ok\nvalue [redacted]", "a\n... [90 lines truncated] ...\nb"])
def test_an_output_with_a_hidden_part_is_like_no_other(text: str) -> None:
    assert output_digest(f"Exit code 1\n{text}") == ""
    assert error_lines(f"Exit code 1\n{text}\nKeyError: 'a'") == (("KeyError: 'a'",), False)


@pytest.mark.parametrize("line", [
    "Tests:       1 failed, 11 passed, 12 total", "Test Suites: 1 failed, 1 total", "FAILED (failures=1, errors=2)",
    "make: *** [Makefile:2: test] Error 1", "npm error Lifecycle script failed", "404 not found",
    "error: Process completed with exit code 1", "test result: FAILED. 0 passed; 1 failed; finished in 0.00s",
])
def test_a_line_that_does_not_say_what_failed_names_no_error(line: str) -> None:
    assert error_lines(f"Exit code 1\n{line}") == ((), True)


def test_only_lines_that_name_an_error_are_kept() -> None:
    text = "Exit code 1\nran 3 tests\n2 failed, 1 passed\nFound 3 errors.\n=== 1 error in 0.1s ===\nerror: bad\nterror"
    assert error_lines(text) == (("error: bad",), True)
    lines = [f"error: number {n} {'x' * 500}" for n in range(MAX_ERRORS + 1)]
    found, complete = error_lines("\n".join(("Exit code 1", *lines[:-1])))
    assert (len(found), {len(line) for line in found}, complete) == (MAX_ERRORS, {MAX_ERROR_TEXT}, True)
    assert error_lines("\n".join(("Exit code 1", *lines[:-1], *lines[:-1]))) == (found, True)
    assert error_lines("\n".join(("Exit code 1", *lines, *lines))) == (found, False)
    assert error_lines("Exit code 1\nerror: b2b\nerror: " + "x" * 5_000) == (("error: b2b",), False)


# --- the report ------------------------------------------------------------------------------------------------------

LATER = START + timedelta(days=30)


def _session(script: Script, repo: str = "r") -> JudgedSession:
    times = [call.recorded_at for call in script.calls]
    head = SessionHead(repo, "claude-code", "s", script.session, min(times), max(times), len(script.calls),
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
    assert (group["failure_rate"], group["median_seconds_to_pass"]) == (None, None)


def test_groups_count_sessions_commands_and_time_to_pass() -> None:
    piped = _script(2)
    piped.run(GREEN, "pytest | tail")
    report = _report(
        _session(_script(0, ADD, ADD, ADD, ADD)), _session(_script(1, ADD, GREEN)), _session(piped),
        _session(_script(3, ADD, GREEN), "other"), repos={"r": ("app",), "other": ()},
    )
    other, group = report["groups"]
    assert (other["repo"], group["repo"]) == ("other", "r")
    assert group["results"] == {"stuck": 1, "productive": 1, "unknown": 1}
    assert (group["sessions"], group["passed"], group["failed"], group["may_hide_a_failure"]) == (3, 1, 5, 1)
    assert group["failure_rate"] == [0.714, 0.857]
    assert (group["fixed_checks"], group["median_seconds_to_pass"]) == (1, 30)
    assert [item["result"] for item in report["sessions"]] == ["stuck", "productive", "unknown", "productive"]
    assert report["repos"] == {"r": ["app"], "other": []}


def test_what_was_not_judged_is_still_counted() -> None:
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
    unclear = _script(6, GREEN)
    unclear.run(None)
    idle = Script(session="idle", start=START + timedelta(days=7))
    idle.edit()
    offered = (START + timedelta(days=3)).isoformat().replace("+00:00", ".000000Z")
    judged = [_session(_script(day, result)) for day, result in enumerate((ADD, GREEN, ADD, GREEN, ADD))]
    origins = (
        Origin("skill", "f", "Add numbers", "r", "day-2", offered), Origin("lesson", "l", "", "r", "day-3", offered),
        Origin("lesson", "new", "", "r", "day-2", None), Origin("lesson", "old", "", "r", "not-kept", offered),
    )
    report = _report(
        *judged, _session(unclear), _session(idle), _session(_script(9, ADD), "other"), origins=origins
    )
    [row] = report["before_and_after"]
    assert (row["item"], row["errors"]) == ("f", 2)
    assert row["before"] == {"met": 1, "not_met": 1, "not_known": 0}
    assert row["after"] == {"met": 1, "not_met": 1, "not_known": 1}
    assert (report["never_offered"], report["without_a_known_error"]) == (1, 2)


def test_an_ended_session_that_could_not_be_read_is_not_known_on_its_side() -> None:
    gone = _script(3, ADD)
    gone.calls = [replace(call, payload=None) for call in gone.calls]
    edits = Script(session="edits", start=START + timedelta(days=4))
    edits.edit()
    edits.lose()
    head = replace(_session(_script(5, ADD)).head, usable=0)
    origin = Origin("skill", "f", "T", "r", "day-0", (START + timedelta(days=2)).isoformat())
    [row] = _report(
        _session(_script(0, ADD)), _session(gone), _session(edits), origins=(origin,),
        not_read=[replace(head, session_ref="long", usable=9), replace(head, session_ref="day-0"),
                  replace(head, repo_id="other"), replace(head, first_at="2026-11-01", last_at="2026-11-02")],
        heads=(replace(head, session_ref="lost", holes=((1, 2),)), replace(head, session_ref="reads"),
               replace(head, session_ref="codex", tool="codex", holes=((1, 2),)),
               replace(head, session_ref="open", holes=((1, 2),), last_at=LATER.isoformat())),
    )["before_and_after"]
    assert row["before"] == {"met": 0, "not_met": 0, "not_known": 1}
    assert row["after"] == {"met": 0, "not_met": 0, "not_known": 4}


def test_a_stuck_session_is_listed_before_newer_ones() -> None:
    days = [_session(_script(day, GREEN)) for day in range(1, MAX_SESSIONS + 9)]
    report = _report(_session(_script(0, ADD, ADD, ADD, ADD)), *days)
    assert [item["result"] for item in report["sessions"][:2]] == ["stuck", "unknown"]
    assert "ended on the same failure again and again" in "\n".join(render_sessions(report))


def test_not_met_needs_all_errors_of_the_session_it_was_written_in() -> None:
    source = _script(0, ADD)
    source.run(GREEN, "pytest | tail")
    origin = Origin("skill", "f", "T", "r", "day-0", (START + timedelta(days=1)).isoformat())
    other = _session(_script(2, red("KeyError: 'x'")))
    [row] = _report(_session(source), other, _session(_script(3, ADD)), origins=(origin,))["before_and_after"]
    assert (row["all_errors_known"], row["after"]) == (False, {"met": 1, "not_met": 0, "not_known": 1})
    [row] = _report(_session(_script(0, ADD)), other, origins=(origin,))["before_and_after"]
    for first, said in ((_script(0, ADD), False), (source, True)):
        text = "\n".join(render_sessions(_report(_session(first), other, origins=(origin,))))
        assert ("not all errors" in text) is said
    assert (row["all_errors_known"], row["after"]) == (True, {"met": 0, "not_met": 1, "not_known": 0})


def test_a_session_that_was_running_when_it_was_offered_is_on_neither_side() -> None:
    running = _script(1, ADD, ADD)
    origin = Origin("skill", "f", "T", "r", "day-0", running.calls[2].recorded_at)
    [row] = _report(_session(_script(0, ADD)), _session(running), origins=(origin,))["before_and_after"]
    assert row["before"] == row["after"] == {"met": 0, "not_met": 0, "not_known": 0}


def test_a_long_report_stays_short_and_says_what_is_left_out() -> None:
    failures = red(*(f"error {n} {'x' * 190}" for n in range(50)))
    report = _report(*(_session(_script(day, failures), f"repo-{day % 120}") for day in range(130)))
    assert report["sessions_omitted"] == 130 - len(report["sessions"]) == 130 - MAX_SESSIONS
    assert (report["groups_omitted"], report["repeated_errors_omitted"]) == (20, 480)


def test_the_text_names_what_it_could_not_see() -> None:
    done = _session(_script(0, ADD, ADD, ADD, ADD))
    report = _report(
        done, _session(_script(1, ADD)), not_read=[done.head] * 7, heads=(replace(done.head, tool="codex"),),
        repos={"r": ("app",)}, repos_not_captured=2, origins=(Origin("skill", "f", "T", "r", "day-0", "2026-12-02"),),
    )
    text = "\n".join(render_sessions(report))
    assert "app, claude-code: 2 ended (stuck 1, productive 0, unknown 1)" in text
    assert "between 100.0% and 100.0%" in text and "ended on the same failure again and again" in text
    assert "to keep this short: 7" in text and "capture off: 2" in text and "app, codex: 1 sessions" in text
    assert "after: met 1, not met 0, not known 0" in text


def test_the_command_takes_the_same_options_as_the_report(tmp_path: Path) -> None:
    profile = str(tmp_path / "profile.json")
    parsed = parse_session_args(["report", "sessions", "--profile", profile, "--json"])
    assert parsed is not None and parsed.as_json
    assert parse_session_args(["report", "--profile", profile]) is None
    assert parse_session_args(["report", "sessions", "sessions", "--profile", profile]) is None
