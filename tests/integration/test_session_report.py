"""SP6 step 2: ``brain report sessions`` from the hook to the answer, and what it leaves out (spec 12.4)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import declared_session_id, hook_session_ref
from superbrain.storage import session_report
from superbrain.storage.session_report import SessionFactsReader
from tests.integration.test_lesson_evidence import GREEN, Host
from tests.integration.test_lesson_store import LESSON
from tests.integration.test_usage_report import DRAFT, Bureau, _bureau, refused

PATH = "/v2/operator/report/sessions"
RED = {"error": "Exit code 1\nKeyError: 'total'", "is_interrupt": False}


@contextmanager
def _worked(base: Path) -> Iterator[tuple[Bureau, Host]]:
    with _bureau(base) as bureau:
        yield bureau, Host(bureau, base)


def _ask(bureau: Bureau, **body: Any) -> dict[str, Any]:
    return bureau.reports.handle(PATH, bureau.cli.principal, body, token=bureau.cli.token)


def _loop(host: Host, session: str, times: int = 4) -> None:
    for number in range(times):
        if number:
            host.edit(session=session)
        host.command(RED, session=session)


def _fix(host: Host) -> None:
    host.command(RED)
    host.edit()
    host.command(GREEN)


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
        assert group["results"] == {"stuck": 1, "productive": 1, "unknown": 0}
        assert (group["passed"], group["failed"], group["still_open"]) == (1, 5, 0)
        assert [item["result"] for item in report["sessions"]] == ["productive", "stuck"]
        [found] = report["repeated_errors"]
        assert (found["error"], found["sessions"]) == ("KeyError: 'total'", 2)


def test_the_errors_of_the_session_that_wrote_a_skill_and_a_lesson_are_followed(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        host.command(RED, session="earlier")
        host.command(RED, session="origin")
        ref = hook_session_ref("claude-code", host.checkout, "origin")
        env = bureau.submit(bureau.task("one"), "one", session=declared_session_id(ref), lesson=LESSON, extra={
            "workspace_id": bureau.scope.repo_id, "checkout_id": bureau.scope.checkout_id, "skill_draft": DRAFT,
        })
        assert env["ok"] is True, env
        host.command(RED, session="later")
        host.command(GREEN, session="latest")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        report = _ask(bureau)
        [row] = [item for item in report["before_and_after"] if item["kind"] == "skill"]
        assert (row["title"], row["errors"]) == (DRAFT["title"], 1)
        assert row["before"] == {"sessions": 1, "met_an_error_again": 1, "rate": 1.0}
        assert row["after"] == {"sessions": 2, "met_an_error_again": 1, "rate": 0.5}
        [found] = report["repeated_errors"]
        assert (found["error"], found["sessions"]) == ("KeyError: 'total'", 3)


def test_only_a_skill_or_lesson_in_use_is_followed(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        host.command(RED, session="origin")
        session = declared_session_id(hook_session_ref("claude-code", host.checkout, "origin"))
        lesson = bureau.lesson_id(bureau.task("one"), "one", session=session, lesson=LESSON)
        env = bureau.submit(bureau.task("two"), "two", session=session, extra={
            "workspace_id": bureau.scope.repo_id, "checkout_id": bureau.scope.checkout_id, "skill_draft": DRAFT,
        })
        assert env["ok"] is True, env
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))

        def followed() -> list[str]:
            return sorted(item["kind"] for item in _ask(bureau)["before_and_after"])

        assert followed() == ["skill"]  # the lesson is not signed yet
        bureau.decide(f"lesson.confirm.{lesson}")
        assert followed() == ["lesson", "skill"]
        ref = env["data"]["skill_ref"]
        with bureau.rt.policy._authority_tx() as db:
            db.execute(
                "INSERT INTO skill_revocations (skill_id, revision_epoch, revision, digest, reason, revoked_at)"
                " VALUES (?, ?, ?, ?, 'test', ?)",
                (ref["skill_id"], ref["revision_epoch"], ref["revision"], ref["digest"], "2026-12-25T00:00:00Z"),
            )
        assert followed() == ["lesson"]
        bureau.decide(f"lesson.revoke.{lesson}")
        _change(bureau, "UPDATE lessons SET state = 'active'")  # as in an older copy of the store
        assert followed() == []


def _change(bureau: Bureau, sql: str, *values: object) -> None:
    with bureau.rt.store.transaction() as txn:
        txn.db.execute(sql, values)


@pytest.mark.parametrize(("status", "sequence", "results"), [
    ("open", 5, ["stuck", "unknown"]), ("closed", 5, ["stuck", "stuck"]), ("producer", 23, ["unknown", "stuck"]),
])
def test_a_gap_counts_against_the_session_it_may_belong_to(
    trusted_tmp: Path, status: str, sequence: int, results: list[str]
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        _loop(host, "second")
        host.deliver()
        _change(
            bureau, "INSERT INTO capture_gaps (gap_id, producer_stream, sequence, gap_origin, status, reason,"
            " recorded_at) VALUES ('g', 'hook-one', ?, 'daemon', ?, 'test', '2026-12-23T10:00:00Z')", sequence, status,
        )
        bureau.clock.advance(dt.timedelta(hours=1))
        assert [item["result"] for item in _ask(bureau)["sessions"]] == results


def test_a_stored_notification_that_was_not_read_is_a_gap(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        start = bureau.clock.now()
        _loop(host, "first")
        host.deliver()
        _change(bureau, "UPDATE capture_events SET recorded_at = '2020-01-01T00:00:00Z' WHERE sequence = 6")
        bureau.clock.advance(dt.timedelta(hours=1))
        [item] = _ask(bureau, since=start.isoformat())["sessions"]
        assert (item["result"], item["why"]) == ("unknown", "records_are_missing")


def test_text_that_is_no_longer_kept_makes_the_answer_unknown(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(days=91))
        [item] = _ask(bureau)["sessions"]
        assert (item["result"], item["why"], item["failed"]) == ("unknown", "records_are_missing", 0)


def test_only_the_newest_are_read_and_the_rest_is_counted(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        _loop(host, "second", 2)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        assert _ask(bureau)["coverage"]["notifications_not_read"] == 0
        monkeypatch.setattr(session_report, "MAX_CALLS", 5)
        report = _ask(bureau)
        assert (len(report["sessions"]), report["coverage"]["notifications_not_read"]) == (1, 11)
        monkeypatch.setattr(session_report, "MAX_CALLS", 3_000)
        monkeypatch.setattr(session_report, "MAX_TEXT_BYTES", 1)
        assert _ask(bureau)["coverage"]["notifications_not_read"] == 15


def test_since_cuts_by_the_time_of_the_notification(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        middle = bureau.clock.now() + dt.timedelta(minutes=1)
        bureau.clock.advance(dt.timedelta(minutes=2))
        _fix(host)
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        assert [item["result"] for item in _ask(bureau, since=middle.isoformat())["sessions"]] == ["productive"]
        with refused(ErrorCode.INVALID_INPUT):
            _ask(bureau, since="2999-01-01")
        with refused(ErrorCode.INVALID_INPUT):
            _ask(bureau, other=1)


def test_a_repository_without_capture_and_another_owner_are_left_out(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _loop(host, "first")
        host.deliver()
        bureau.clock.advance(dt.timedelta(hours=1))
        reader = SessionFactsReader(bureau.rt.store, bureau.rt.policy, bureau.clock)
        assert len(reader.read_sessions("dan", None).sessions) == 1
        assert reader.read_sessions("somebody", None).sessions == ()
        before = _ask(bureau)["coverage"]["repos_not_captured"]
        bureau.rt.policy.set_repo_policy(bureau.scope.repo_id, automatic_capture_enabled=False)
        report = _ask(bureau)
        assert (report["groups"], report["coverage"]["repos_not_captured"]) == ([], before + 1)


def test_only_the_owner_command_line_may_ask(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, _host), pytest.raises(BrainError):
        bureau.reports.handle(PATH, bureau.cred.principal, {}, token=bureau.cred.token)
