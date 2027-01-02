"""SP6 step 2: ``brain report sessions`` from the hook to the answer, and what it leaves out (spec 12.4)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from superbrain.application import session_report as collecting
from superbrain.application.session_report import SESSION_PART_PATH, SESSIONS_PATH, collect_session_report
from superbrain.core.errors import ErrorCode
from superbrain.core.hook_session import declared_session_id, hook_session_ref
from superbrain.core.wire import encode_envelope, make_success_envelope, parse_json
from superbrain.domain.session_signals import read_step
from superbrain.ports.lesson_store import CapturedCall
from superbrain.ports.policy import IntentKind
from superbrain.storage import session_report
from tests.integration.test_lesson_evidence import GREEN, Host
from tests.integration.test_lesson_store import LESSON
from tests.integration.test_usage_report import DRAFT, Bureau, _bureau, refused

RED = {"error": "Exit code 1\nKeyError: 'total'", "is_interrupt": False}


@contextmanager
def _worked(base: Path) -> Iterator[tuple[Bureau, Host]]:
    with _bureau(base) as bureau:
        yield bureau, Host(bureau, base)


def _call(bureau: Bureau, path: str, body: dict[str, Any]) -> dict[str, Any]:
    """The answer as the command line gets it: a daemon refuses what the wire cannot carry, such as a tuple."""
    answer = bureau.reports.handle(path, bureau.cli.principal, body, token=bureau.cli.token)
    sent: Any = parse_json(encode_envelope(make_success_envelope(answer)))
    data: dict[str, Any] = sent["data"]
    return data


def _ask(bureau: Bureau, since: str | None = None) -> dict[str, Any]:
    return collect_session_report(lambda path, body: _call(bureau, path, body), since)


def _loop(host: Host, session: str, times: int = 4) -> None:
    for number in range(times):
        if number:
            host.edit(session=session)
        host.command(RED, session=session)


def _fix(host: Host) -> None:
    host.command(RED)
    host.edit()
    host.command(GREEN)


def _change(bureau: Bureau, sql: str, *values: object) -> None:
    with bureau.rt.store.transaction() as txn:
        txn.db.execute(sql, values)


def _gap(bureau: Bureau, sequence: int, status: str = "open") -> None:
    _change(
        bureau, "INSERT INTO capture_gaps (gap_id, producer_stream, sequence, gap_origin, status, reason,"
        " recorded_at) VALUES ('g', 'hook-one', ?, 'daemon', ?, 'test', '2026-12-23T10:00:00Z')", sequence, status,
    )


def _newest_first(report: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(report["sessions"], key=lambda item: str(item["ended"]), reverse=True)


def _missing(report: dict[str, Any]) -> list[bool]:
    return [item["records_missing"] for item in _newest_first(report)]


def _times(report: dict[str, Any]) -> list[int]:
    return [item["times"] for item in report["same_failures"]]


def test_real_notifications_become_sessions_and_nothing_is_written(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        _fix(host)
        host.deliver()
        bureau.clock.advance(dt.timedelta(minutes=10))
        store = bureau.rt.root.store_db.read_bytes()
        assert _ask(bureau)["groups"][0]["still_open"] == 2
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert bureau.rt.root.store_db.read_bytes() == store
        [group] = report["groups"]
        assert (group["repo"], group["tool"]) == (bureau.scope.repo_id, "claude-code")
        assert (group["ended_with_0"], group["failed"], group["still_open"]) == (1, 5, 0)
        assert (group["later_zeros"], group["sessions_with_missing_records"]) == (1, 0)
        [same] = report["same_failures"]
        assert (same["command"], same["times"], same["after_an_edit"]) == (
            "python -m pytest tests/test_calc.py", 4, 3
        )
        assert same["error"] == "KeyError: 'total'"
        [found] = report["repeated_errors"]
        assert (found["error"], found["sessions"]) == ("KeyError: 'total'", 2)


def test_each_tool_that_says_how_a_command_ended_has_a_group(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        for harness, readable in (("opencode", True), ("antigravity", True), ("codex", False)):
            _change(bureau, "UPDATE capture_events SET harness_id = ?", harness)
            report = _ask(bureau)
            assert [(group["tool"], group["failed"]) for group in report["groups"]] == [(harness, 4)] * readable


def _written(bureau: Bureau, host: Host) -> tuple[str, dict[str, Any]]:
    """A lesson and a skill from the session ``origin``, which failed once."""
    host.command(RED, session="origin")
    session = declared_session_id(hook_session_ref("claude-code", host.checkout, "origin"))
    lesson = bureau.lesson_id(bureau.task("one"), "one", session=session, lesson=LESSON)
    env = bureau.submit(bureau.task("two"), "two", session=session, extra={
        "workspace_id": bureau.scope.repo_id, "checkout_id": bureau.scope.checkout_id, "skill_draft": DRAFT,
    })
    assert env["ok"] is True, env
    return lesson, env["data"]["skill_ref"]


def test_a_skill_and_a_lesson_are_followed_from_their_first_offer(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        host.command(RED, session="earlier")
        lesson, _ = _written(bureau, host)
        host.command(RED, session="before the offer")
        assert bureau.decide(f"lesson.confirm.{lesson}")["lesson"]["state"] == "active"
        host.command(GREEN, session="also before")
        bureau.clock.advance(dt.timedelta(seconds=1))
        work = bureau.prepare("Hash the JSON body before it is stored")
        assert work["skills"] and work["lessons"]
        host.command(RED, session="later")
        host.command(GREEN, session="latest")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert {item["kind"] for item in report["before_and_after"]} == {"lesson", "skill"}
        for row in report["before_and_after"]:
            assert row["before"] == {"seen": 2, "sessions": 3, "partly_read": 0, "not_read": 0}
            assert row["after"] == {"seen": 1, "sessions": 2, "partly_read": 0, "not_read": 0}


def test_an_offer_in_another_repository_does_not_count(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        lesson, _ = _written(bureau, host)
        bureau.decide(f"lesson.confirm.{lesson}")
        bureau.prepare("Hash the JSON body before it is stored")
        host.deliver()
        assert all(item["offered_at"] for item in _call(bureau, SESSIONS_PATH, {})["origins"])
        with bureau.rt.store.transaction() as txn:
            txn.db.execute("PRAGMA defer_foreign_keys = ON")
            for table in ("skill_deliveries", "artifact_get_results"):
                txn.db.execute(f"UPDATE {table} SET repo_id = 'elsewhere'")
        assert [item["offered_at"] for item in _call(bureau, SESSIONS_PATH, {})["origins"]] == [None, None]


def test_only_a_skill_or_lesson_in_use_is_followed(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        lesson, ref = _written(bureau, host)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))

        def followed() -> list[str]:
            return sorted(item["kind"] for item in _call(bureau, SESSIONS_PATH, {})["origins"])

        assert followed() == ["skill"]  # the lesson is not signed yet
        assert _ask(bureau)["never_offered"] == 1
        bureau.decide(f"lesson.confirm.{lesson}")
        assert followed() == ["lesson", "skill"]
        [l1] = bureau.rows("SELECT l1_ref FROM skill_revisions")[0]
        bureau.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": l1})
        assert followed() == ["lesson"]
        [body] = bureau.rows("SELECT body_digest FROM lessons")[0]
        bureau.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
        assert followed() == []
        assert ref["digest"] != l1


def test_a_revoked_lesson_is_not_followed_whatever_the_row_says(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        lesson, _ = _written(bureau, host)
        bureau.decide(f"lesson.confirm.{lesson}")
        bureau.decide(f"lesson.revoke.{lesson}")
        _change(bureau, "UPDATE lessons SET state = 'active'")  # as in an older copy of the store
        assert [item["kind"] for item in _call(bureau, SESSIONS_PATH, {})["origins"]] == ["skill"]


@pytest.mark.parametrize(("sequence", "status"), [
    (5, "open"), (5, "closed"), (23, "producer"), (99, "open"),
])
def test_a_gap_counts_against_every_session_it_may_belong_to(
    trusted_tmp: Path, sequence: int, status: str
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        for number in range(4):  # two sessions side by side
            for session in ("first", "second"):
                if number:
                    host.edit(session=session)
                host.command(RED, session=session)
        host.deliver()
        _gap(bureau, sequence, status)
        bureau.clock.advance(dt.timedelta(hours=1))
        assert _missing(_ask(bureau)) == [True, True]


@pytest.mark.parametrize(("sequence", "missing", "times"), [
    (3, [False, False, True], [4, 3]), (13, [True, True, False], [4, 4]),
])
def test_a_gap_far_from_a_session_does_not_count_against_it(
    trusted_tmp: Path, sequence: int, missing: list[bool], times: list[int]
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        bureau.clock.advance(dt.timedelta(hours=2))
        _loop(host, "second", 1)
        bureau.clock.advance(dt.timedelta(hours=2))
        _loop(host, "third")
        host.deliver()
        _gap(bureau, sequence)
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert _missing(report) == missing  # after 13, the start of the third may be missing
        assert _times(report) == times


def test_many_gaps_become_one_that_covers_them(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        monkeypatch.setattr(session_report, "MAX_HOLES", 1)
        _gap(bureau, 3)
        _change(bureau, "INSERT INTO capture_gaps SELECT 'h', producer_stream, 9, gap_origin, status, reason, 2, NULL,"
                " repo_id, checkout_id, recorded_at, NULL FROM capture_gaps")
        [head] = _call(bureau, SESSIONS_PATH, {})["sessions"]
        assert head["holes"] == [[3, 10]]


def test_text_that_is_no_longer_kept_is_said(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(days=91))
        report = _ask(bureau)
        [item] = report["sessions"]
        assert (item["records_missing"], item["unreadable"], item["failed"]) == (True, 11, 0)
        assert report["groups"][0]["failure_rate"] is None


def test_a_session_that_only_reads_is_still_open_and_one_without_a_command_is_counted(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        read = {"tool_input": {"file_path": str(host.checkout / "a.py")}, "tool_response": {"type": "text"}}
        host.send("PostToolUse", "Read", "toolu_other", read, "reader")
        bureau.clock.advance(dt.timedelta(minutes=29))
        host.send("PostToolUse", "Read", "toolu_read", read, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(minutes=29))
        [group] = _ask(bureau)["groups"]
        assert (group["sessions"], group["still_open"], group["without_a_command_or_edit"]) == (0, 1, 1)
        bureau.clock.advance(dt.timedelta(minutes=1))
        assert _times(_ask(bureau)) == [4]


def test_a_session_is_read_in_small_parts_and_a_long_one_is_left_out_whole(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        _loop(host, "second", 2)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        whole = _ask(bureau)
        [_, first] = _call(bureau, SESSIONS_PATH, {})["sessions"]
        where = {"stream": first["stream"], "session_ref": first["session_ref"]}
        for name, limit in (("MAX_PART_CALLS", 2), ("MAX_PART_NS", 0), ("MAX_PART_BYTES", 0)):
            with monkeypatch.context() as patch:
                patch.setattr(session_report, name, limit)
                part = _call(bureau, SESSION_PART_PATH, {**where, "after": 0})
                assert (len(part["steps"]), part["more"]) == (limit or 1, True)
                assert _ask(bureau) == whole
        with monkeypatch.context() as patch:
            patch.setattr(collecting, "MAX_REPLY_BYTES", 0)
            assert len(_call(bureau, SESSION_PART_PATH, {**where, "after": 0})["steps"]) == 1
            assert _ask(bureau) == whole
        last = _call(bureau, SESSION_PART_PATH, {**where, "after": 10})
        assert (len(last["steps"]), last["more"]) == (1, False)
        monkeypatch.setattr(collecting, "MAX_NOTIFICATIONS", 10)
        report = _ask(bureau)
        assert (len(report["sessions"]), report["coverage"]["ended_sessions_not_read"]) == (1, 1)


def test_what_changes_while_a_session_is_read_is_no_part_of_it(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        whole = _ask(bureau)
        assert _times(whole) == [4]
        monkeypatch.setattr(session_report, "MAX_PART_CALLS", 4)

        def between(act: Any) -> dict[str, Any]:
            asked: list[str] = []

            def ask(path: str, body: dict[str, Any]) -> dict[str, Any]:
                asked.append(path)
                if len(asked) == 3:
                    act()
                answer = _call(bureau, path, body)
                return answer

            return collect_session_report(ask, None)

        def goes_on() -> None:
            host.edit(session="first")
            host.command(GREEN, session="first")
            host.deliver()

        assert between(goes_on) == whole
        bureau.clock.advance(dt.timedelta(hours=1))
        assert _ask(bureau)["groups"][0]["later_zeros"] == 1
        [item] = between(
            lambda: bureau.rt.policy.set_repo_policy(bureau.scope.repo_id, automatic_capture_enabled=False)
        )["sessions"]
        assert (item["records_missing"], item["failed"], _times(whole)) == (True, 1, [4])


def test_a_tool_that_cannot_be_judged_is_not_judged(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        _change(bureau, "UPDATE capture_events SET harness_id = 'codex'")
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert (report["sessions"], [item["sessions"] for item in report["coverage"]["unavailable"]]) == ([], [1])


def test_no_older_session_is_read_once_one_did_not_fit(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        for session, times in (("old", 1), ("long", 3), ("new", 1)):
            _loop(host, session, times)
            bureau.clock.advance(dt.timedelta(seconds=1))
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        monkeypatch.setattr(collecting, "MAX_NOTIFICATIONS", 6)
        report = _ask(bureau)
        assert (len(report["sessions"]), report["coverage"]["ended_sessions_not_read"]) == (1, 2)
        monkeypatch.setattr(collecting, "MAX_NOTIFICATIONS", 1)
        assert _ask(bureau) == report  # the newest session is read however long it is


def test_notifications_without_a_session_are_counted(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        _change(bureau, "UPDATE capture_events SET session_ref = NULL WHERE sequence > 8")
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert (report["coverage"]["notifications_without_a_session"], report["groups"][0]["failed"]) == (3, 3)
        [last] = bureau.rows("SELECT recorded_at FROM capture_events WHERE sequence = 10")[0]
        assert _ask(bureau, last)["coverage"]["notifications_without_a_session"] == 2


def test_only_so_many_sessions_are_listed(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first", 1)
        _loop(host, "second", 2)
        host.deliver()
        monkeypatch.setattr(session_report, "MAX_SESSIONS", 1)
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        assert ([item["failed"] for item in report["sessions"]], report["coverage"]["older_sessions_not_listed"]) == (
            [2], 1
        )


def test_since_takes_whole_sessions(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first", 1)
        bureau.clock.advance(dt.timedelta(minutes=2))
        host.command(RED, session="long")
        middle = bureau.clock.now() + dt.timedelta(milliseconds=500)
        host.edit(session="long")
        host.command(GREEN, session="long")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau, middle.isoformat())
        [item] = report["sessions"]
        assert (report["groups"][0]["later_zeros"], item["failed"], item["ended_with_0"]) == (1, 1, 1)
        with refused(ErrorCode.INVALID_INPUT):
            _ask(bureau, "2999-01-01")


@pytest.mark.parametrize("body", [
    {}, {"stream": "s", "session_ref": "r", "after": -1}, {"stream": "s", "session_ref": "r", "after": True},
    {"stream": "s", "session_ref": "r", "after": 2**63},
    {"stream": 1, "session_ref": "r", "after": 0}, {"stream": "s", "session_ref": "r", "after": 0, "more": 1},
])
def test_a_wrong_question_is_refused(trusted_tmp: Path, body: dict[str, Any]) -> None:
    with _worked(trusted_tmp) as (bureau, _host), refused(ErrorCode.INVALID_INPUT):
        _call(bureau, SESSION_PART_PATH, body)


def test_a_repository_without_capture_and_another_owner_are_left_out(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _written(bureau, host)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        assert bureau.reports._usage_report is not None
        reader = bureau.reports._usage_report._sessions
        [head] = reader.list_sessions("dan", None).sessions
        assert reader.read_part("dan", head.stream, head.session_ref, 0, read_step).calls
        assert reader.list_sessions("somebody", None).sessions == ()
        assert reader.read_part("somebody", head.stream, head.session_ref, 0, read_step).calls == ()
        before = _ask(bureau)["coverage"]["repos_not_captured"]
        bureau.rt.policy.set_repo_policy(bureau.scope.repo_id, automatic_capture_enabled=False)
        report = _ask(bureau)
        assert (report["groups"], report["coverage"]["repos_not_captured"]) == ([], before + 1)
        assert (report["never_offered"], report["without_a_known_error"]) == (0, 0)
        assert reader.read_part("dan", head.stream, head.session_ref, 0, read_step).calls == ()


@pytest.mark.parametrize("damage", [b'not json "call_ref"', b'["call_ref"]', b'[' * 200_000 + b'"call_ref"'])
def test_a_damaged_record_is_named_as_such(trusted_tmp: Path, damage: bytes) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first", 1)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        _change(bureau, "UPDATE capture_events SET source_metadata_json = ?", damage)
        with refused(ErrorCode.INTEGRITY_FAILURE):
            _ask(bureau)


@pytest.mark.parametrize("damage", [
    "not a time", "2026-13-45T10:00:00.000000Z", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z",
])
@pytest.mark.parametrize("where", ["sequence = 1", "sequence > 0"])
def test_a_damaged_time_is_named_as_such(trusted_tmp: Path, damage: str, where: str) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first", 2)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        _change(bureau, f"UPDATE capture_events SET recorded_at = ? WHERE {where}", damage)
        with refused(ErrorCode.INTEGRITY_FAILURE):
            _ask(bureau)


def test_a_damaged_time_in_the_middle_is_found_when_it_is_read(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        _change(
            bureau, "UPDATE capture_events SET recorded_at = substr(recorded_at, 1, 19) || '.xZ' WHERE sequence = 3"
        )
        assert _call(bureau, SESSIONS_PATH, {})["sessions"]
        with refused(ErrorCode.INTEGRITY_FAILURE):
            _ask(bureau)


def test_a_damaged_time_beside_a_gap_or_of_an_offer_is_named_as_such(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _written(bureau, host)
        bureau.prepare("Hash the JSON body before it is stored")
        host.deliver()
        for damage in ("x", "0001-01-01T00:00:00+05:00"):
            _change(bureau, "UPDATE skill_deliveries SET delivered_at = ?", damage)
            with refused(ErrorCode.INTEGRITY_FAILURE):
                _call(bureau, SESSIONS_PATH, {})
        _change(bureau, "UPDATE skill_deliveries SET delivered_at = '2026-12-23T10:00:00Z'")
        _loop(host, "first")
        host.deliver()
        _change(
            bureau, "UPDATE capture_events SET recorded_at = substr(recorded_at, 1, 19) || '.xZ' WHERE sequence = 5"
        )
        assert _call(bureau, SESSIONS_PATH, {})["sessions"]
        _gap(bureau, 6)
        with refused(ErrorCode.INTEGRITY_FAILURE):
            _call(bureau, SESSIONS_PATH, {})


def _copy(bureau: Bureau, table: str, **changed: str) -> None:
    columns = [row[1] for row in bureau.rows(f"PRAGMA table_info({table})")]
    values = ", ".join(f"'{changed[name]}'" if name in changed else name for name in columns)
    _change(bureau, f"INSERT INTO {table} ({', '.join(columns)}) SELECT {values} FROM {table}")


def test_a_skill_that_was_submitted_twice_is_followed_once(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _written(bureau, host)
        used = "SELECT episode_id FROM skill_submission_outcomes"
        _change(bureau, f"DELETE FROM episodes WHERE episode_id NOT IN ({used})")
        _copy(bureau, "episodes", episode_id="again")
        _copy(bureau, "skill_submission_outcomes", episode_id="again")
        assert [item["kind"] for item in _call(bureau, SESSIONS_PATH, {})["origins"]] == ["skill"]


def test_a_skill_has_the_name_that_the_other_report_gives_it(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _written(bureau, host)
        _copy(bureau, "skill_revisions", skill_id="another", title="Another title", variant_key="v2", digest="x")
        [skill] = [item for item in _call(bureau, SESSIONS_PATH, {})["origins"] if item["kind"] == "skill"]
        report: Any = _call(bureau, "/v2/operator/report", {})
        assert skill["title"] == report["skills"]["items"][0]["title"] == DRAFT["title"]


def test_the_latest_offers_are_kept_when_there_are_too_many(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        lesson, _ = _written(bureau, host)
        bureau.clock.advance(dt.timedelta(minutes=1))
        assert not bureau.prepare("Bodies")["lessons"], "only the skill is offered first"
        bureau.decide(f"lesson.confirm.{lesson}")
        bureau.clock.advance(dt.timedelta(minutes=1))
        assert bureau.prepare("Hash the JSON body before it is stored")["lessons"]
        found = [item["item"] for item in _call(bureau, SESSIONS_PATH, {})["origins"]]
        assert len(found) == len(set(found)) > 1
        monkeypatch.setattr(collecting, "MAX_ORIGINS", 1)
        reply = _call(bureau, SESSIONS_PATH, {})
        assert (reply["origins"][0]["kind"], reply["origins_omitted"] > 0) == ("lesson", True)  # offered last


def test_only_the_owner_command_line_may_ask(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        [head] = _call(bureau, SESSIONS_PATH, {})["sessions"]
        where = {"stream": head["stream"], "session_ref": head["session_ref"], "after": 0}
        for path, body in ((SESSIONS_PATH, {}), (SESSION_PART_PATH, where)):
            assert _call(bureau, path, body)
            with refused(ErrorCode.IDENTITY_MISMATCH):
                bureau.reports.handle(path, bureau.cred.principal, body, token=bureau.cred.token)


def test_the_limit_of_a_part_covers_what_is_done_with_the_text(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        assert bureau.reports._usage_report is not None
        reader: Any = bureau.reports._usage_report._sessions
        now = 0

        def slow(call: CapturedCall) -> int:
            nonlocal now
            now += session_report.MAX_PART_NS // 2
            return call.sequence

        reader._monotonic_ns = lambda: now
        [head] = reader.list_sessions("dan", None).sessions
        part = reader.read_part("dan", head.stream, head.session_ref, 0, slow)
        assert (part.calls, part.more) == ((1, 2), True)


def test_a_long_path_of_names_does_not_hide_a_command_and_a_token_still_does(trusted_tmp: Path) -> None:
    """On a real store 1,414 of 1,546 commands were partly hidden, and none of those was compared (F146)."""
    path = "src/superbrain/application/_doctor_storage_checks.py"
    with _worked(trusted_tmp) as (bureau, host):
        for _ in range(3):
            host.command({"error": f"Exit code 1\nFileNotFoundError: {path}", "is_interrupt": False}, f"python {path}")
            host.command({"error": "Exit code 1\nKeyError: 'a'", "is_interrupt": False},
                         f"python {path} --token ghp_{'aB3dE5fG7h' * 4}")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
    assert "ghp_" not in str(report) and report["groups"][0]["failed"] == 6
    [same] = report["same_failures"]
    assert (same["command"], same["times"], same["error"]) == (f"python {path}", 3, f"FileNotFoundError: {path}")
