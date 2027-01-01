"""SP5 step 4b: the owner sees "failed, edited, passed" next to a lesson, from the hook to the review page.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (7.1, 8.2, 11.3).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, cast

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.capture_ingest import CaptureIngestService
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition.hook_entry import run_hook
from superbrain.composition.review_web_entry import DaemonReviewBackend, open_review_session
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import CaptureBatchCommand, RepoPolicy
from superbrain.ports.lessons import AgentReport
from superbrain.storage import _lesson_work
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.lessons import LessonStore
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_lesson_approvals import Desk, _Client, _desk
from tests.integration.test_lesson_store import LESSON

SHOW = "/v2/operator/lesson/show"
GREEN = {"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
RED = {"error": "Exit code 2\nassert 2 == 3", "is_interrupt": False}
COMMAND = "python -m pytest tests/test_calc.py"


class Host:
    """Claude Code working in the checkout of the desk: every notification goes hook, queue, daemon service, store."""

    def __init__(self, desk: Desk, base: Path) -> None:
        self.desk, self.checkout, self.outbox, self.calls = desk, base / "chk", base / "outbox", 0
        self.step, self.shortest_time = dt.timedelta(seconds=1), False

    def send(self, name: str, tool: str, call: str, body: dict[str, Any], session: str = "session-one") -> None:
        self.desk.clock.advance(self.step)
        at = self.desk.clock.now().isoformat()
        if self.shortest_time:  # as a host may write it: no more digits than needed
            at = at.removesuffix("+00:00").rstrip("0").rstrip(".") + "Z" if "." in at else at.replace("+00:00", "Z")
        payload = {"session_id": session, "cwd": str(self.checkout), "hook_event_name": name, "tool_name": tool,
                   "tool_use_id": call, "timestamp": at, **body}
        assert run_hook(json.dumps(payload).encode(), outbox_dir=self.outbox, default_harness_id="claude-code",
                        checkout_root=self.checkout, producer_stream="hook-one", cap_ns=20_000_000_000,
                        spool_factory=lambda _d: self.spool()) == 0

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions)

    def command(self, result: dict[str, Any], command: str = COMMAND, session: str = "session-one") -> None:
        self.calls += 1
        body = {"tool_name": "Bash", "tool_input": {"command": command, "description": "check"}}
        self.send("PreToolUse", "Bash", f"toolu_{self.calls}", body, session)
        name, more = ("PostToolUseFailure", result) if "error" in result else ("PostToolUse", {"tool_response": result})
        self.send(name, "Bash", f"toolu_{self.calls}", {**body, **more}, session)

    def edit(self, path: str = "calc.py", session: str = "session-one") -> None:
        self.calls += 1
        body = {"tool_input": {"file_path": str(self.checkout / path)}}
        self.send("PostToolUse", "Edit", f"toolu_{self.calls}", body, session)

    def fix(self, command: str = COMMAND) -> None:
        self.command(RED, command)
        self.edit()
        self.command(GREEN, command)

    def deliver(self) -> None:
        desk, pending = self.desk, self.spool().read_pending(limit=500)
        assert desk.scope.checkout_id is not None
        service = CaptureIngestService(
            capture_store=KernelCaptureStore(desk.rt.store), privacy_filter=PrivacyFilter(), clock=desk.clock
        )
        ack = service.ingest_batch(
            CaptureBatchCommand(
                producer_stream="hook-one", repo_id=desk.scope.repo_id, checkout_id=desk.scope.checkout_id,
                events=tuple(json.loads(e.payload_json) for e in pending), token=desk.cred.token,
            ),
            principal=desk.cred.principal, repo_policy=RepoPolicy(desk.scope.repo_id, "dan"),
            layer2_lookup=lambda _h: None,
        )
        self.spool().apply_ack(ack)


def _submitted(desk: Desk, host: Host, *, fixes: int = 1) -> str:
    task = desk.task("one")
    for number in range(fixes):
        host.fix(f"{COMMAND} -k case{number}" if fixes > 1 else COMMAND)
    desk.clock.advance(dt.timedelta(seconds=1))
    lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
    host.deliver()
    return lesson_id


def _seen(desk: Desk, lesson_id: str) -> dict[str, Any]:
    found: dict[str, Any] = desk.ask(SHOW, {"lesson_id": lesson_id})["observed_fixes"]
    return found


def test_the_owner_sees_the_fix_when_looking_and_when_confirming_and_still_has_to_sign(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        seen = _seen(desk, lesson_id)
        assert (seen["status"], seen["total"], len(seen["newest"])) == ("available", 1, 1)
        [fix] = seen["newest"]
        assert (fix["command"], fix["tool"], fix["exit_code"]) == (COMMAND, "Bash", 2)
        assert (fix["edited_files_total"], fix["may_be_incomplete"], fix["command_partly_hidden"]) == (1, False, False)
        assert fix["failed_at"] < fix["passed_at"]
        assert "does not show that the edit made them pass" in seen["note"]
        assert desk.state(lesson_id) == "candidate"

        request = f"lesson.confirm.{lesson_id}"
        assert desk.ask(SHOW, {"proposal_id": request})["proposal"]["observed_fixes"] == seen
        challenge = desk.challenge(request)
        assert challenge["proposal"]["observed_fixes"] == seen
        assert COMMAND not in json.dumps(challenge["challenge"])
        assert desk.sign(challenge, request)["lesson"]["state"] == "active"
        revoke = desk.ask(SHOW, {"proposal_id": f"lesson.revoke.{lesson_id}"})["proposal"]
        assert "observed_fixes" not in revoke


@pytest.mark.parametrize(("harness", "total"), [("opencode", 1), ("antigravity", 1), ("codex", 0)])
def test_the_fix_is_seen_in_each_tool_that_says_how_a_command_ended(
    trusted_tmp: Path, harness: str, total: int
) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        with desk.rt.store.transaction() as txn:
            txn.db.execute("UPDATE capture_events SET harness_id = ?", (harness,))
        assert _seen(desk, lesson_id)["total"] == total


def _page(desk: Desk, request: str) -> dict[str, Any]:
    """What the passkey page of ``brain lesson confirm`` gets to draw."""
    state: dict[str, Any] = open_review_session(DaemonReviewBackend(_Client(desk)), request).render_state()
    return state


def test_the_passkey_page_shows_the_same_evidence_outside_the_signature(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        state = _page(desk, f"lesson.confirm.{lesson_id}")
        assert state["subject_summary"]["observed_fixes"] == _seen(desk, lesson_id)
        assert state["subject_summary"]["observed_fixes"]["total"] == 1
        assert COMMAND not in json.dumps([state["challenge"], state["webauthn_options"]])
        assert "observed_fixes" not in _page(desk, f"lesson.revoke.{lesson_id}")["subject_summary"]


def test_the_passkey_page_says_when_the_evidence_cannot_be_read(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: object) -> JsonValue:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "damaged")

    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        monkeypatch.setattr(LessonStore, "tx_work_on", broken)
        summary = _page(desk, f"lesson.confirm.{lesson_id}")["subject_summary"]
        assert summary["observed_fixes"] == {"status": "unavailable"}


def test_only_what_happened_while_the_lesson_was_worked_on_counts(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        host.fix("before the task")
        lesson_id = _submitted(desk, host)
        host.fix("after the lesson")
        host.deliver()
        assert [fix["command"] for fix in _seen(desk, lesson_id)["newest"]] == [COMMAND]


def test_the_newest_calls_are_read_whatever_the_precision_of_their_time(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When there are more than are read, ``...05Z`` is older than ``...05.25Z``."""
    monkeypatch.setattr(_lesson_work, "MAX_CALLS", 5)
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        _whole_second(desk)
        host.shortest_time = True
        host.edit("older.py")
        host.step = dt.timedelta(milliseconds=150)
        host.fix()
        desk.clock.advance(dt.timedelta(seconds=1))
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        assert _seen(desk, lesson_id)["total"] == 1


HALF = dt.timedelta(milliseconds=500)


def _whole_second(desk: Desk) -> None:
    desk.clock.advance(dt.timedelta(microseconds=-desk.clock.now().microsecond % 1_000_000))


def test_a_failure_just_before_the_task_is_not_part_of_it(trusted_tmp: Path) -> None:
    """``...02Z`` is before ``...02.500000Z``, although it sorts after it as text."""
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        _whole_second(desk)
        host.shortest_time, host.step = True, dt.timedelta(0)
        host.command(RED)
        desk.clock.advance(HALF)
        task, host.step = desk.task("one"), dt.timedelta(seconds=1)
        host.edit()
        host.command(GREEN)
        desk.clock.advance(dt.timedelta(seconds=1))
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        assert _seen(desk, lesson_id)["total"] == 0


def test_a_run_just_before_the_submission_is_part_of_it(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        _whole_second(desk)
        host.shortest_time = True
        host.fix()
        passed_at = desk.clock.now().strftime("%Y-%m-%dT%H:%M:%S.000000Z")
        desk.clock.advance(HALF)
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        seen = _seen(desk, lesson_id)
        assert [fix["passed_at"] for fix in seen["newest"]] == [passed_at]


def test_the_newest_fix_comes_first_whatever_the_precision_of_its_time(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        _whole_second(desk)
        host.shortest_time = True
        for session in ("session-one", "session-two"):
            host.command(RED, f"{COMMAND} -k {session[8:]}", session)
            host.edit(session=session)
        host.command(GREEN, f"{COMMAND} -k one", "session-one")
        host.step = dt.timedelta(milliseconds=250)
        host.command(GREEN, f"{COMMAND} -k two", "session-two")
        desk.clock.advance(dt.timedelta(seconds=1))
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        newest = [fix["command"] for fix in _seen(desk, lesson_id)["newest"]]
        assert newest == [f"{COMMAND} -k two", f"{COMMAND} -k one"]


def test_a_lesson_without_captured_work_shows_none(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        seen = _seen(desk, desk.candidate("one", LESSON))
        assert (seen["status"], seen["total"], seen["newest"]) == ("available", 0, [])


def test_the_answer_is_bounded_and_says_how_much_there_was(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        for number in range(4):
            host.fix(f"run-{number}")
        host.command(RED, "x " * 400)
        for number in range(7):
            host.edit(f"f{number}.py")
        host.command(GREEN, "x " * 400)
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        seen = _seen(desk, lesson_id)
        assert (seen["total"], len(seen["newest"])) == (5, 3)
        assert seen["newest"][0]["command"].endswith(" [cut]") and len(seen["newest"][0]["command"]) < 320
        assert [fix["command"] for fix in seen["newest"][1:]] == ["run-3", "run-2"]


def test_only_the_newest_notifications_are_read(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp), fixes=3)
        monkeypatch.setattr(_lesson_work, "MAX_CALLS", 7)  # the last fix is five of them
        assert _seen(desk, lesson_id)["total"] == 1
        monkeypatch.setattr(_lesson_work, "MAX_CALLS", 400)
        monkeypatch.setattr(_lesson_work, "MAX_TEXT_BYTES", 1)
        assert _seen(desk, lesson_id)["total"] == 0


def test_a_refused_notification_in_the_range_is_said(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        host.command(RED)
        host.edit()
        host.command({**GREEN, "stdout": "<private>never closed"}, "cat notes")
        host.command(GREEN)
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        [fix] = _seen(desk, lesson_id)["newest"]
        assert fix["may_be_incomplete"] is True


def test_text_that_is_no_longer_kept_is_not_shown(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        assert _seen(desk, lesson_id)["total"] == 1
        desk.clock.advance(dt.timedelta(days=400))
        assert _seen(desk, lesson_id)["total"] == 0


def test_not_being_able_to_read_the_work_never_blocks_the_decision(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: object) -> JsonValue:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "damaged")

    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        monkeypatch.setattr(LessonStore, "tx_work_on", broken)
        assert _seen(desk, lesson_id) == {"status": "unavailable"}
        assert "lesson_observed_fixes" in caplog.text
        assert desk.decide(f"lesson.confirm.{lesson_id}")["lesson"]["state"] == "active"


def test_work_is_read_only_for_a_submission_this_owner_made(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson_id = _submitted(desk, Host(desk, trusted_tmp))
        [report] = desk.read(lesson_id).evidence
        assert isinstance(report, AgentReport)
        with desk.rt.store.transaction() as tx:
            assert desk.lessons.tx_work_on(tx, (report,), "dan")[0].calls
            assert desk.lessons.tx_work_on(tx, (report,), "someone") == ()
            assert desk.lessons.tx_work_on(tx, (AgentReport(report.task_id, "0" * 64),), "dan") == ()


def test_two_stretches_of_work_are_never_read_as_one(trusted_tmp: Path) -> None:
    """The same lesson from two tasks: what happened between them was not read, so nothing is concluded across it."""
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        first = desk.task("one")
        host.command(RED)
        lesson_id = desk.lesson_id(first, "one", lesson=LESSON)
        host.command(GREEN)
        desk.clock.advance(dt.timedelta(seconds=1))
        second = desk.task("two")
        host.edit()
        host.command(GREEN)
        assert desk.lesson_id(second, "two", lesson=LESSON) == lesson_id
        host.deliver()
        assert _seen(desk, lesson_id)["total"] == 0


def test_a_fix_inside_two_overlapping_stretches_is_shown_once(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        tasks = [desk.task("one"), desk.task("two")]
        host.fix()
        assert len({desk.lesson_id(task, f"key-{task}"[:20], lesson=LESSON) for task in tasks}) == 1
        lesson_id = desk.lesson_id(tasks[0], "again", lesson=LESSON)
        host.deliver()
        assert _seen(desk, lesson_id)["total"] == 1


def test_a_notification_left_unread_inside_the_range_is_said(trusted_tmp: Path) -> None:
    """The clock was set back while the work went on, so one result lies before the start of the task."""
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        task = desk.task("one")
        host.command(RED)
        host.edit()
        host.send("PreToolUse", "Bash", "toolu_odd", {"tool_input": {"command": COMMAND},
                                                      "timestamp": "2026-12-01T00:00:00+00:00"})
        host.command(GREEN)
        lesson_id = desk.lesson_id(task, "one", lesson=LESSON)
        host.deliver()
        [fix] = _seen(desk, lesson_id)["newest"]
        assert fix["may_be_incomplete"] is True


def test_a_fix_read_twice_is_shown_once_from_the_stretch_that_read_all_of_it(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        first = desk.task("one")
        early = desk.clock.now().isoformat()
        desk.clock.advance(dt.timedelta(seconds=5))
        second = desk.task("two")
        host.command(RED)
        host.send("PreToolUse", "Bash", "toolu_odd", {"tool_input": {"command": "ls"}, "timestamp": early})
        host.edit()
        host.command(GREEN)
        lesson_id = desk.lesson_id(first, "one", lesson=LESSON)
        assert desk.lesson_id(second, "two", lesson=LESSON) == lesson_id
        host.deliver()
        seen = _seen(desk, lesson_id)
        assert (seen["total"], [fix["may_be_incomplete"] for fix in seen["newest"]]) == (1, [False])


def test_the_newest_reports_are_the_ones_read(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        host = Host(desk, trusted_tmp)
        for number in range(4):
            desk.clock.advance(dt.timedelta(seconds=1))
            task = desk.task(f"t{number}")
            host.fix(f"run-{number}")
            lesson_id = desk.lesson_id(task, f"t{number}", lesson=LESSON)
        host.deliver()
        reports = tuple(item for item in desk.read(lesson_id).evidence if isinstance(item, AgentReport))
        with desk.rt.store.transaction() as tx:
            read = desk.lessons.tx_work_on(tx, reports, "dan")
        commands = [next(c.payload["tool_input"] for c in part.calls if c.payload and not c.finished) for part in read]
        assert [str(dict(item)["command"]) for item in cast(Any, commands)] == ["run-3", "run-2", "run-1"]
