"""SP6 step 2: which sessions went in circles, and which errors came back (spec 12.1, 12.4)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from superbrain.composition.session_report_entry import parse_session_args, render_sessions
from superbrain.domain.session_report import MAX_BYTES, MAX_SESSIONS, QUIET, build_session_report
from superbrain.domain.session_signals import MAX_ERRORS, SessionSignals, Why, error_lines, read_session
from superbrain.ports.lesson_store import CapturedGap
from superbrain.ports.session_report import CapturedSession, Origin, SessionFacts
from tests.support.session_cases import ADD, CASES, GREEN, START, Script, red

# What the notifications cannot show, or show only with a guess. The first is the known false alarm.
KNOWN_MISSES = {
    "mutations_undone_in_the_shell": "stuck",
    "mutations_undone_by_an_edit": "unknown",
    "several_tests_first": "unknown",
    "two_failures_in_turn": "unknown",
}


def signals(script: Script) -> SessionSignals:
    return read_session(script.calls, script.gaps)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_each_labelled_session(case: Any) -> None:
    assert signals(case.script).result == KNOWN_MISSES.get(case.name, case.label), case.why


def test_one_false_alarm_in_the_labelled_sessions() -> None:
    called = [case.label for case in CASES if signals(case.script).result == "stuck"]
    assert (called.count("stuck"), len(called)) == (6, 7)
    assert sum(case.label != "stuck" for case in CASES) == 23


def test_input_order_does_not_matter() -> None:
    script = CASES[0].script
    assert read_session(reversed(script.calls), ()) == signals(script)


def test_an_edit_that_ends_after_the_run_started_is_not_a_new_try() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD)
    script.run(ADD)
    assert signals(script).why is Why.TOO_LITTLE


@pytest.mark.parametrize(
    ("sequence", "stuck"), [(1, False), (0, True), (12, False)], ids=["first-run", "before-it", "after-it"]
)
def test_only_a_gap_from_the_loop_on_matters(sequence: int, stuck: bool) -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, ADD)
    assert (read_session(script.calls, [CapturedGap("s", sequence, 1)]).result == "stuck") is stuck


def test_an_edit_undone_before_the_loop_does_not_hide_it() -> None:
    script = Script()
    script.edit("a", "b")
    script.edit("b", "a")
    script.attempts(ADD, ADD, ADD, ADD)
    assert signals(script).result == "stuck"


def test_another_exit_code_is_another_failure() -> None:
    script = Script()
    script.attempts(ADD, ADD, ADD, {**ADD, "error": ADD["error"].replace("code 1", "code 2")})
    assert signals(script).why is Why.TOO_LITTLE


def test_a_failure_that_names_no_error_is_not_progress() -> None:
    script = Script()
    script.attempts(ADD, red())
    assert signals(script).why is Why.TOO_LITTLE


def test_time_to_pass_starts_at_the_first_failure() -> None:
    script = Script()
    script.attempts(ADD, ADD, GREEN)
    script.attempts(ADD, GREEN)
    assert signals(script).seconds_to_pass == (60.0, 30.0)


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
    found = signals(script)
    assert (found.passed, found.failed, found.no_outcome) == (1, 2, 2)


@pytest.mark.parametrize(("one", "other"), [
    ("a.py:10: error: bad", "a.py:12: error: bad"),
    ("a.rs:10:4: error: bad", "a.rs:12:9: error: bad"),
    ('File "a.py", line 3: SyntaxError', 'File "a.py", line 44: SyntaxError'),
    ("error after 1.21s", "error after 13 ms"),
    ("2026-12-01 10:00:01,123 ERROR x", "2026-12-02T11:00:00Z ERROR x"),
    ("error in /tmp/pytest-1/a.py", "error in /tmp/pytest-22/x/a.py"),
    (r"error in C:\Users\dan\AppData\Local\Temp\ab1\a.py", r"error in C:\Users\dan\AppData\Local\Temp\zz\a.py"),
    ("\x1b[31merror: bad\x1b[0m", "error:   bad"),
    ("KeyError 0x7f12ab", "KeyError 0x7f12ff"),
    ("job 0b8e1f2a-1111-2222-3333-444444444444 failed", "job aaaaaaaa-1111-2222-3333-444444444444 failed"),
])
def test_what_changes_from_run_to_run_is_left_out(one: str, other: str) -> None:
    assert error_lines(f"Exit code 1\n{one}") == error_lines(f"Exit code 1\n{other}") != frozenset()


@pytest.mark.parametrize(("one", "other"), [
    ("AssertionError: 2 == 3", "AssertionError: 2 == 4"),
    ("a.py:1: error: bad", "b.py:1: error: bad"),
    ("KeyError: 'a'", "KeyError: 'b'"),
])
def test_another_error_stays_another_error(one: str, other: str) -> None:
    assert error_lines(f"Exit code 1\n{one}") != error_lines(f"Exit code 1\n{other}")


def test_only_lines_that_name_an_error_are_kept() -> None:
    text = "Exit code 1\nran 3 tests\n2 failed, 1 passed\nFound 3 errors.\n=== 1 error in 0.1s ===\nerror: bad\nterror"
    assert error_lines(text) == {"error: bad"}
    many = "Exit code 1\n" + "\n".join(f"error: number {n} {'x' * 5_000}" for n in range(90))
    assert len(error_lines(many)) == MAX_ERRORS and max(map(len, error_lines(many))) == 200


# --- the report ------------------------------------------------------------------------------------------------------

LATER = START + timedelta(days=30)


def _session(script: Script, repo: str = "r") -> CapturedSession:
    return CapturedSession(repo, "claude-code", tuple(script.calls), tuple(script.gaps))


def _script(day: int, *results: dict[str, Any]) -> Script:
    script = Script(session=f"day-{day}", start=START + timedelta(days=day))
    script.attempts(*results)
    return script


def _report(facts: SessionFacts, **changes: Any) -> dict[str, Any]:
    return build_session_report(facts, **{"now": LATER, "since": None, **changes})


def test_an_empty_store_gives_unknown_and_not_zero() -> None:
    report = _report(SessionFacts())
    assert (report["groups"], report["repeated_errors"], report["label"]) == ([], [], "correlation")
    script = Script()
    script.edit()
    [group] = _report(SessionFacts(sessions=(_session(script),)))["groups"]
    assert (group["failure_rate"], group["median_seconds_to_pass"]) == (None, None)


def test_groups_count_sessions_commands_and_time_to_pass() -> None:
    facts = SessionFacts(sessions=(
        _session(_script(0, ADD, ADD, ADD, ADD)), _session(_script(1, ADD, GREEN)), _session(_script(2, GREEN)),
        _session(_script(3, ADD, GREEN), "other"),
    ), repos={"r": ("app",)})
    report = _report(facts)
    other, group = report["groups"]
    assert (other["repo"], group["repo"]) == ("other", "r")
    assert group["results"] == {"stuck": 1, "productive": 1, "unknown": 1}
    assert (group["sessions"], group["passed"], group["failed"], group["failure_rate"]) == (3, 2, 5, 0.714)
    assert (group["fixed_checks"], group["median_seconds_to_pass"]) == (1, 30)
    assert [item["result"] for item in report["sessions"]] == ["productive", "unknown", "productive", "stuck"]
    assert report["repos"] == {"other": [], "r": ["app"]}


def test_a_session_counts_only_once_it_has_been_quiet() -> None:
    script = _script(0, ADD, ADD, ADD, ADD)
    facts = SessionFacts(sessions=(_session(script),))
    [group] = _report(facts, now=script.now + QUIET - timedelta(seconds=1))["groups"]
    assert (group["still_open"], group["sessions"]) == (1, 0)
    [group] = _report(facts, now=script.now + QUIET)["groups"]
    assert (group["still_open"], group["sessions"]) == (0, 1)


def test_an_error_is_repeated_when_two_sessions_of_one_repository_met_it() -> None:
    missing = red("ModuleNotFoundError: No module named 'x'")
    facts = SessionFacts(sessions=(
        _session(_script(0, missing, missing)), _session(_script(1, missing)), _session(_script(2, ADD)),
        _session(_script(3, ADD), "other"),
    ))
    [found] = _report(facts)["repeated_errors"]
    assert (found["error"], found["sessions"]) == ("ModuleNotFoundError: No module named 'x'", 2)
    assert found["first"] < found["last"]


def test_before_and_after_leave_the_session_of_the_skill_out() -> None:
    sessions = tuple(_session(_script(day, result)) for day, result in enumerate((ADD, GREEN, ADD, GREEN, ADD, GREEN)))
    at = START + timedelta(days=2, hours=1)
    idle = Script(session="idle", start=START + timedelta(days=4))
    idle.edit()
    facts = SessionFacts(sessions=(*sessions, _session(idle), _session(_script(9, ADD), "other")), origins=(
        Origin("skill", "f", "Add numbers", "r", "day-2", at), Origin("lesson", "l", "", "r", "day-3", at),
        Origin("lesson", "gone", "", "r", "not-kept", at),
    ))
    report = _report(facts)
    [row] = report["before_and_after"]
    assert (row["item"], row["errors"]) == ("f", 2)
    assert row["before"] == {"sessions": 2, "met_an_error_again": 1, "rate": 0.5}
    assert row["after"] == {"sessions": 3, "met_an_error_again": 1, "rate": 0.333}
    assert report["without_a_known_error"] == 2


def test_no_later_session_is_unknown_and_not_an_improvement() -> None:
    facts = SessionFacts(
        sessions=(_session(_script(0, ADD)),), origins=(Origin("skill", "f", "T", "r", "day-0", LATER),)
    )
    report = _report(facts)
    assert report["before_and_after"][0]["after"]["rate"] is None
    assert "after unknown" in "\n".join(render_sessions(report))


def test_a_long_report_stays_small_and_says_what_is_left_out() -> None:
    long = "\u1ec7" * 190
    sessions = tuple(
        _session(_script(day % 28, red(*(f"error {n} {long}" for n in range(50)))), f"repo-{day}-{long}")
        for day in range(300)
    )
    report = _report(SessionFacts(sessions=sessions, repos={item.repo_id: (long,) * 9 for item in sessions}))
    assert len(json.dumps(report)) <= MAX_BYTES
    assert report["sessions_omitted"] == 300 - len(report["sessions"]) >= 300 - MAX_SESSIONS
    assert report["groups_omitted"] == 300 - len(report["groups"])


def test_the_text_names_what_it_could_not_see() -> None:
    facts = SessionFacts(
        sessions=(_session(_script(0, ADD, ADD, ADD, ADD)), _session(_script(1, ADD))), not_read=7,
        unusable={("r", "codex"): 3}, repos={"r": ("app",)}, repos_not_captured=2,
    )
    text = "\n".join(render_sessions(_report(facts)))
    assert "app, claude-code: 2 ended (stuck 1, productive 0, unknown 1), open 0" in text
    assert "failure rate 100.0%" in text and "Stuck sessions among the latest" in text
    assert "not read: 7" in text and "capture off: 2" in text and "app, codex: 3 sessions" in text


def test_the_command_takes_the_same_options_as_the_report() -> None:
    parsed = parse_session_args(["report", "sessions", "--profile", "/p", "--json"])
    assert parsed is not None and parsed.as_json
    assert parse_session_args(["report", "--profile", "/p"]) is None
    assert parse_session_args(["report", "sessions", "sessions", "--profile", "/p"]) is None
