"""F33: what the hooks of a real session record belongs to the task that session submits for.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (7.1, 7.4, 8.10).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import sqlite3
import subprocess
import sys
from dataclasses import replace
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.capture_ingest import CaptureIngestService
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition import shim_entry
from superbrain.composition.hook_entry import run_hook
from superbrain.composition.shim_entry import declare_host_session
from superbrain.core.hook_session import declared_session_id, hook_session_ref
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import CaptureBatchCommand, RepoPolicy
from superbrain.mcp.stdio import ToolCaller, run_stdio
from superbrain.storage._handoff_schema import record_v8_revision_header_in_tx
from superbrain.storage._sessions_sources import task_of_event
from superbrain.storage._sessions_sql import SESSION_SELECT_COLS, decode_session
from superbrain.storage._skill_review_commit import SKILL_REVIEW_ACTOR
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.outbox import OutboxSpool
from superbrain.storage.sessions import capture_continuity_hooks
from tests.integration.test_lesson_store import Rig, _rig
from tests.support.inc2_cli import write_client_profile_file

SUBMIT = "mcp__super-brain__submit_episode"
PREPARE = "mcp__super-brain__prepare_task"
RAW = "0b9e6c1e-7f0a-4a52-9d57-2f6a3f1f7c11"
OTHER = "5d1c2b3a-0f0e-4d4c-8b8a-998877665544"


class Session:
    """A host session in the checkout of the rig: hook, queue, daemon service, store."""

    def __init__(self, rig: Rig, base: Path, *, harness: str = "claude-code") -> None:
        self.rig, self.checkout, self.outbox, self.harness = rig, base / "chk", base / "outbox", harness
        self.calls = 0
        self.answers: list[bytes] = []

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions)

    def hook(self, name: str, tool: str, tool_input: object, raw: str | None = RAW, **more: Any) -> dict[str, Any]:
        """Send one notification; returns what the host reads on stdout, or an empty object for no output."""
        self.rig.clock.advance(dt.timedelta(seconds=1))
        self.calls += 1
        body = {
            "session_id": raw, "cwd": str(self.checkout), "hook_event_name": name, "tool_name": tool,
            "tool_use_id": f"toolu_{self.calls}", "tool_input": tool_input,
            "timestamp": self.rig.clock.now().isoformat(), **more,
        }
        self.answers.clear()
        assert run_hook(
            json.dumps(body).encode(), outbox_dir=self.outbox, default_harness_id=self.harness,
            checkout_root=self.checkout, producer_stream="hook-one", cap_ns=20_000_000_000,
            answer=self.answers.append,
        ) == 0
        assert len(self.answers) <= 1
        return dict(json.loads(self.answers[0])) if self.answers else {}

    def work(self, raw: str = RAW) -> str:
        """One command of the session; returns the time it was recorded."""
        self.hook("PostToolUse", "Bash", {"command": "pytest"}, raw, tool_response={"stdout": "ok"})
        return self.rig.clock.now().isoformat()

    def submit(self, task: str, key: str, extra: dict[str, JsonValue] | None = None) -> dict[str, Any]:
        """What the brain receives when the agent submits with a session id it made up."""
        args = {"task_id": task, "session_id": "my-session", **(extra or {})}
        seen = self.hook("PreToolUse", SUBMIT, args)["hookSpecificOutput"]["updatedInput"]
        self.rig.clock.advance(dt.timedelta(seconds=1))
        env = self.rig.submit(
            seen.pop("task_id"), key, session=seen.pop("session_id"), extra=seen,
        )
        assert env.get("ok") is True, env
        return env

    def deliver(self) -> list[str]:
        """Drain the queue into the store the way the daemon does; returns the tasks that got events."""
        rig, pending = self.rig, self.spool().read_pending(limit=500)
        assert rig.scope.checkout_id is not None
        bind, link, touched = capture_continuity_hooks(
            rig.rt.store, rig.rt.policy, principal_id=rig.cred.principal.principal_id, repo_id=rig.scope.repo_id,
            checkout_id=rig.scope.checkout_id, now=rig.clock.now(),
        )
        ack = CaptureIngestService(
            capture_store=KernelCaptureStore(rig.rt.store), privacy_filter=PrivacyFilter(), clock=rig.clock
        ).ingest_batch(
            CaptureBatchCommand(
                producer_stream="hook-one", repo_id=rig.scope.repo_id, checkout_id=rig.scope.checkout_id,
                events=tuple(json.loads(e.payload_json) for e in pending), token=rig.cred.token,
            ),
            principal=rig.cred.principal, repo_policy=RepoPolicy(rig.scope.repo_id, "dan"),
            layer2_lookup=lambda _h: None, before_commit=bind, on_event_committed_in_tx=link,
        )
        self.spool().apply_ack(ack)
        return touched

    def linked(self, task: str) -> int:
        return int(self.rig.rows("SELECT count(*) FROM session_task_events WHERE task_id = ?", task)[0][0])


def _handoff(rig: Rig, task: str, *, state: str = "open") -> dict[str, JsonValue]:
    revision, epoch, generation = rig.rows(
        "SELECT handoff_revision, holder_restore_epoch, writer_generation FROM task_handoffs WHERE task_id = ?", task
    )[0]
    return {
        "handoff": {"next_action": {"summary": "go on"}, "task_state": state}, "base_revision": revision,
        "fence": {"restore_epoch": epoch, "writer_generation": generation},
    }


def _copy(db: sqlite3.Connection, table: str, task: str, **changed: str) -> None:
    """A second row like the one of ``task``, with some columns changed."""
    names = [str(row[1]) for row in db.execute(f"PRAGMA table_info({table})")]
    chosen = ", ".join("?" if name in changed else name for name in names)
    values = [changed[name] for name in names if name in changed]
    db.execute(f"INSERT INTO {table} SELECT {chosen} FROM {table} WHERE task_id = ?", (*values, task))


def test_the_work_of_a_session_reaches_the_task_it_submits_for(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one", _handoff(rig, task))
        host.work()
        assert host.deliver() == [task]
        assert host.linked(task) >= 1
        [(holder,)] = rig.rows("SELECT holder_session_ref FROM tasks WHERE task_id = ?", task)
        assert rig.rows("SELECT DISTINCT session_ref FROM session_task_events") == [(holder,)]
        [(pending,)] = rig.rows("SELECT pending_event_count FROM continuity_refresh_state WHERE task_id = ?", task)
        assert pending >= 1


def test_a_submission_without_a_handoff_also_names_the_task(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one")
        host.work()
        assert host.deliver() == [task]
        with rig.rt.store.transaction() as txn:  # the worker writes the observed part; nobody holds the task yet
            record_v8_revision_header_in_tx(
                txn.db, task_id=task, next_revision=1, next_handoff_revision=0, next_task_state="open",
                next_source="server", principal_id=None, session_ref=None, agent_ref=None, observed_ref=None,
                agent_updated_at=None, observed_through=None, recorded_at=utc_timestamp(rig.clock.now()),
            )
        host.work()
        assert host.deliver() == [task]


def test_work_before_the_first_submission_and_of_another_session_is_not_linked(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.work()
        host.work(OTHER)
        assert host.deliver() == []
        host.submit(task, "one")
        host.work(OTHER)
        host.deliver()
        host.work()
        host.deliver()
        [(ref,)] = rig.rows("SELECT DISTINCT session_ref FROM session_task_events")
        assert host.linked(task) == 1
        with rig.rt.store.transaction() as txn:  # an old event that arrives after all of this
            row = txn.db.execute(f"SELECT {SESSION_SELECT_COLS} FROM sessions WHERE session_ref = ?", (ref,)).fetchone()
            session = decode_session(tuple(row))
            assert task_of_event(txn.db, session, "2026-12-23T00:00:00Z") is None
            assert task_of_event(txn.db, session, "2026-12-24T00:00:00Z") == task
            # bound by the refresh state only: an episode somebody else stored for the session does not count
            unbound = replace(session, principal_id="somebody-else")
            assert task_of_event(txn.db, unbound, "2026-12-24T00:00:00Z") == task


def test_each_event_goes_to_the_task_that_was_current_when_it_happened(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        first, second, host = rig.task("one"), rig.task("two"), Session(rig, trusted_tmp)
        host.submit(first, "one")
        during_first = host.work()
        host.submit(second, "two")
        during_second = host.work()
        assert set(host.deliver()) == {first, second}  # all of it arrives after both submissions
        when = "SELECT recorded_at FROM session_task_events WHERE task_id = ? AND kind = 'command_result'"
        for task, moment in ((first, during_first), (second, during_second)):
            [(recorded,)] = rig.rows(when, task)
            assert dt.datetime.fromisoformat(recorded) == dt.datetime.fromisoformat(moment)


def test_work_after_a_newer_task_was_opened_waits_for_a_submission(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        first, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(first, "one")
        host.work()
        rig.clock.advance(dt.timedelta(seconds=1))
        second = rig.task("two")
        host.work()  # for the first task or the second one: nobody said which
        assert host.deliver() == [first]
        assert (host.linked(first), host.linked(second)) == (1, 0)
        host.submit(first, "again")
        host.work()
        assert host.deliver() == [first]


@pytest.mark.parametrize("place", ["repo_id", "checkout_id"])
def test_a_newer_task_somewhere_else_changes_nothing(trusted_tmp: Path, place: str) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one")
        rig.clock.advance(dt.timedelta(seconds=1))
        with rig.rt.store.transaction() as txn:
            _copy(txn.db, "tasks", task, task_id="task-elsewhere", created_at=utc_timestamp(rig.clock.now()),
                  **{place: "elsewhere"})
        host.work()
        assert host.deliver() == [task]


def test_a_task_in_progress_is_not_finished(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one", _handoff(rig, task))
        with rig.rt.store.transaction() as txn:  # what scripts/rehearse_m2.py starts a task with
            txn.db.execute("UPDATE handoff_revision_headers SET task_state = 'in_progress' WHERE task_id = ?", (task,))
        host.work()
        assert host.deliver() == [task]


def test_what_the_skill_reviewer_writes_is_not_a_submission_of_the_session(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        first, second, host = rig.task("one"), rig.task("two"), Session(rig, trusted_tmp)
        host.submit(first, "one")
        host.submit(second, "two")
        rig.clock.advance(dt.timedelta(hours=1))
        with rig.rt.store.transaction() as txn:  # the row that _skill_review_commit writes for the reviewed task
            _copy(txn.db, "episodes", first, episode_id="review-1", principal_id=SKILL_REVIEW_ACTOR,
                  created_at=utc_timestamp(rig.clock.now()))
        host.work()
        host.deliver()
        assert (host.linked(first), host.linked(second)) == (1, 1)  # the first one: the call that submitted the second


@pytest.mark.parametrize("deliver_first", [True, False])
def test_the_task_does_not_depend_on_when_the_event_arrives(trusted_tmp: Path, deliver_first: bool) -> None:
    """Another session finishes the task, and a third submission opens it again."""
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one", _handoff(rig, task))
        host.work()
        if deliver_first:
            host.deliver()

        def other(key: str, state: str) -> None:
            rig.clock.advance(dt.timedelta(seconds=1))
            extra: dict[str, JsonValue] = {**_handoff(rig, task, state=state), "takeover": {"acknowledge_active": True}}
            assert rig.submit(task, key, session="another", extra=extra).get("ok") is True

        other("two", "done")
        host.work()
        if deliver_first:
            host.deliver()
        other("three", "open")
        if not deliver_first:
            host.deliver()
        assert host.linked(task) == 1  # the command before the task was finished, not the one after


def _take_over(rig: Rig, task: str, key: str, session: str = "another") -> None:
    """Another session becomes the one that holds the task, and leaves it open."""
    rig.clock.advance(dt.timedelta(seconds=1))
    extra: dict[str, JsonValue] = {**_handoff(rig, task), "takeover": {"acknowledge_active": True}}
    assert rig.submit(task, key, session=session, extra=extra).get("ok") is True


@pytest.mark.parametrize("left", ["open", "done"])
def test_work_after_another_session_took_the_task_is_not_linked(trusted_tmp: Path, left: str) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one", _handoff(rig, task, state=left))
        before = 0 if left == "done" else 1
        if before:
            host.work()
        _take_over(rig, task, "two")
        host.work()
        host.deliver()  # all of it arrives after the takeover
        assert host.linked(task) == before
        host.submit(task, "plain")  # a submission without a handoff does not take the task back
        host.work()
        assert host.deliver() == []
        extra: dict[str, JsonValue] = {**_handoff(rig, task), "takeover": {"acknowledge_active": True}}
        host.submit(task, "back", extra)
        host.work()
        assert host.deliver() == [task]
        assert host.linked(task) == before + 1


@pytest.mark.parametrize("state", ["done", "abandoned"])
def test_a_finished_task_gets_what_came_before_its_last_submission_only(trusted_tmp: Path, state: str) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp)
        host.submit(task, "one", _handoff(rig, task))
        host.work()
        host.submit(task, "two", _handoff(rig, task, state=state))
        host.deliver()  # late: the task is already finished
        before = host.linked(task)
        assert before >= 1
        host.work()
        assert host.deliver() == []
        assert host.linked(task) == before


def test_the_hook_changes_only_the_session_id_and_grants_nothing(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        host = Session(rig, trusted_tmp)
        args = {"task_id": "t", "session_id": "made-up", "evidence": [{"text": "việc 😀"}], "n": 3}
        answer = host.hook("PreToolUse", SUBMIT, args)
        assert set(answer) == {"hookSpecificOutput"}
        assert set(answer["hookSpecificOutput"]) == {"hookEventName", "updatedInput"}
        assert answer["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
        changed = answer["hookSpecificOutput"]["updatedInput"]
        assert {**changed, "session_id": "made-up"} == args
        assert host.answers[0].isascii() and RAW.encode() not in host.answers[0]
        # the same session always gets the same id, another one gets another
        assert host.hook("PreToolUse", SUBMIT, {})["hookSpecificOutput"]["updatedInput"] == {
            "session_id": changed["session_id"]
        }
        other = host.hook("PreToolUse", SUBMIT, {}, OTHER)["hookSpecificOutput"]["updatedInput"]
        assert other != {"session_id": changed["session_id"]}
        assert RAW.encode() not in b"".join(p.read_bytes() for p in host.outbox.rglob("*") if p.is_file())


def test_the_agent_is_told_the_id_and_a_call_that_carries_it_is_left_alone(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        host, sent = Session(rig, trusted_tmp), {}
        call = rig.call

        def seen(tool: str, args: dict[str, JsonValue], **more: Any) -> dict[str, Any]:
            """Both tools get what they accept: the hook sees the arguments the brain takes."""
            sent[tool] = host.hook("PreToolUse", f"mcp__super-brain__{tool}", args)
            return call(tool, args, **more)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(rig, "call", seen)
            task = rig.task("one")
            assert host.answers[0].isascii() and RAW.encode() not in host.answers[0]
            answer = sent["prepare_task"]
            told = re.findall(r'"(hook-session\.[0-9a-f]{64})"', answer["hookSpecificOutput"].pop("additionalContext"))
            assert answer == {"hookSpecificOutput": {"hookEventName": "PreToolUse"}} and len(told) == 1
            assert rig.submit(task, "one", session=told[0]).get("ok") is True
            assert host.answers == []  # not even an empty object
        host.work()
        assert host.deliver() == [task]
        # the id of another session is not this one's
        other = host.hook("PreToolUse", SUBMIT, {"session_id": told[0]}, OTHER)["hookSpecificOutput"]["updatedInput"]
        assert other["session_id"] != told[0]


@pytest.mark.parametrize(
    ("harness", "event", "tool", "tool_input", "raw"),
    [
        ("claude-code", "PostToolUse", SUBMIT, {}, RAW),
        ("claude-code", "PostToolUse", PREPARE, {}, RAW),
        ("claude-code", "PreToolUse", PREPARE, {}, None),
        ("claude-code", "PreToolUse", PREPARE, "text", RAW),
        ("codex", "PreToolUse", PREPARE, {}, RAW),
        ("claude-code", "PreToolUse", "mcp__super-brain__get_artifact", {}, RAW),
        ("claude-code", "PreToolUse", "mcp__other__submit_episode", {}, RAW),
        ("claude-code", "PreToolUse", "Bash", {"command": "ls"}, RAW),
        ("claude-code", "PreToolUse", SUBMIT, "text", RAW),
        ("claude-code", "PreToolUse", SUBMIT, {}, None),
        ("codex", "PreToolUse", SUBMIT, {}, RAW),
    ],
)
def test_the_hook_stays_silent_about_every_other_call(
    trusted_tmp: Path, harness: str, event: str, tool: str, tool_input: object, raw: str | None
) -> None:
    with _rig(trusted_tmp) as rig:
        host = Session(rig, trusted_tmp, harness=harness)
        assert host.hook(event, tool, tool_input, raw) == {}
        assert [entry.record_kind for entry in host.spool().read_pending(limit=9)] == ["event"]


def test_the_id_is_filled_in_even_when_the_event_cannot_be_kept(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        host = Session(rig, trusted_tmp)
        host.outbox.write_text("not a directory", encoding="utf-8")
        assert "updatedInput" in host.hook("PreToolUse", SUBMIT, {})["hookSpecificOutput"]


def test_the_hook_process_prints_the_answer_and_nothing_else(trusted_tmp: Path) -> None:
    checkout = trusted_tmp / "chk"
    checkout.mkdir()
    os_adapters().permissions.secure_directory(checkout)
    command = [sys.executable, "-I", "-m", "superbrain.composition.hook_entry", "--outbox", str(trusted_tmp / "out"),
               "--harness", "claude-code", "--checkout", str(checkout)]

    calls = count(1)

    def body(tool: str) -> bytes:
        return json.dumps({"session_id": RAW, "cwd": str(checkout), "hook_event_name": "PreToolUse", "tool_name": tool,
                           "tool_use_id": f"toolu_{next(calls)}", "tool_input": {"session_id": "x"}}).encode()

    def run(tool: str) -> bytes:
        done = subprocess.run(
            command,
            input=body(tool), capture_output=True, timeout=60, check=False,
        )
        assert done.returncode == 0
        return done.stdout

    assert run("Bash") == b""
    answer = json.loads(run(SUBMIT))
    assert answer["hookSpecificOutput"]["updatedInput"]["session_id"].startswith("hook-session.")

    # a host that no longer reads the answer: the hook still leaves quietly, and the event is kept
    deaf = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert deaf.stdin is not None and deaf.stdout is not None and deaf.stderr is not None
    deaf.stdout.close()
    deaf.stdin.write(body(SUBMIT))
    deaf.stdin.close()
    assert (deaf.wait(60), deaf.stderr.read()) == (0, b"")
    deaf.stderr.close()
    assert len(OutboxSpool(trusted_tmp / "out", permissions=os_adapters().permissions).read_pending(limit=9)) == 3


# --- Codex: the shim fills in the id, because a Codex hook could only do it by approving the call ---------------------


def _frames(tool: str, args: dict[str, Any], meta: object) -> io.BytesIO:
    init = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "codex", "version": "1"}}
    params: dict[str, Any] = {"name": tool, "arguments": args}
    if meta is not None:
        params["_meta"] = meta
    frames: list[dict[str, Any]] = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": init},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": params},
    ]
    return io.BytesIO(b"".join(json.dumps(f).encode() + b"\n" for f in frames))


def _recorder(seen: list[dict[str, Any]]) -> ToolCaller:
    def caller(_tool: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        seen.append(dict(arguments))
        return {"ok": True, "data": {}}

    return caller


def _shim_call(checkout: Path, tool: str, args: dict[str, Any], meta: object) -> dict[str, Any]:
    """The arguments the brain receives for one ``tools/call`` that Codex sends to the shim."""
    seen: list[dict[str, Any]] = []
    assert run_stdio(_frames(tool, args, meta), io.BytesIO(), _recorder(seen), declare_host_session(checkout)) == 0
    [received] = seen
    return received


@pytest.mark.parametrize("other_spelling", [False, True])
def test_shim_and_hook_agree_on_the_checkout_of_the_profile(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, other_spelling: bool
) -> None:
    checkout, os_ = trusted_tmp / "chk", os_adapters()
    checkout.mkdir()
    os_.permissions.secure_directory(checkout)
    profile = trusted_tmp / "profile.json"
    write_client_profile_file(
        profile, endpoint_path=trusted_tmp / "endpoint.json", expected_store_id="store-1",
        ca_file=trusted_tmp / "ca.pem", leaf_cert_sha256="a" * 64, credential_file=trusted_tmp / "cred",
        workspace={"alias": "ws", "checkout_path": str(checkout), "expected_workspace_id": "repo-1",
                   "expected_checkout_id": "chk-1"},
    )
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(shim_entry, "build_tool_caller", lambda *_args: _recorder(seen))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=_frames("submit_episode", {}, {"sessionId": RAW})))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=io.BytesIO()))
    assert shim_entry.main(["--profile", str(profile)]) == 0

    root = None
    if other_spelling:  # one directory under two names, as Windows allows; here the check of that is stood in for
        root = trusted_tmp / "CHK-other"
        root.mkdir()
        os_.permissions.secure_directory(root)
        same = SimpleNamespace(checkout_path=checkout)
        monkeypatch.setattr("superbrain.adapters.os.workspaces.physical_checkout", lambda _path: same)
    spool = OutboxSpool(trusted_tmp / "outbox", permissions=os_.permissions)
    body = {"session_id": RAW, "cwd": str(root or checkout), "hook_event_name": "PreToolUse",
            "tool_name": "Bash", "tool_use_id": "call_1", "tool_input": {"command": "ls"}}
    assert run_hook(json.dumps(body).encode(), outbox_dir=trusted_tmp / "outbox", default_harness_id="codex",
                    profile_path=profile, checkout_root=root, cap_ns=20_000_000_000) == 0
    [event] = spool.read_pending(limit=9)
    ref = json.loads(event.payload_json)["session_ref"]
    assert seen == [{"session_id": "hook-session." + ref.removeprefix("sha256:")}]


@pytest.mark.parametrize(
    "meta", [{"x-codex-turn-metadata": {"session_id": RAW, "thread_id": OTHER}}, {"sessionId": RAW, "threadId": OTHER}]
)
def test_a_codex_submission_has_the_same_session_as_the_codex_hooks(
    trusted_tmp: Path, meta: dict[str, Any]
) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp, harness="codex")
        args = _shim_call(host.checkout, "submit_episode", {"task_id": task, "session_id": "made-up"}, meta)
        assert args["task_id"] == task
        assert rig.submit(task, "one", session=args["session_id"]).get("ok") is True
        host.work()
        assert host.deliver() == [task]


@pytest.mark.parametrize(
    ("harness", "key"),
    [("opencode", "ai.opencode/sessionID"), ("antigravity", "antigravity.google/conversation_id")],
)
def test_the_shim_declares_the_session_opencode_and_antigravity_name(
    trusted_tmp: Path, harness: str, key: str
) -> None:
    got = _shim_call(trusted_tmp, "submit_episode", {"session_id": "made-up"}, {key: RAW, "progressToken": 3})
    assert got == {"session_id": declared_session_id(hook_session_ref(harness, trusted_tmp, RAW))}
    assert RAW not in json.dumps(got)
    for unusable in ("", 5, None):
        assert _shim_call(trusted_tmp, "submit_episode", {"session_id": "mine"}, {key: unusable}) == {
            "session_id": "mine"}


@pytest.mark.parametrize(
    ("tool", "meta"),
    [
        ("submit_episode", None),
        ("submit_episode", {"claudecode/toolUseId": "toolu_1"}),
        ("submit_episode", {"x-codex-turn-metadata": "text"}),
        ("submit_episode", {"x-codex-turn-metadata": {"session_id": ""}}),
        ("submit_episode", {"sessionId": 5}),
        ("record_outcome", {"x-codex-turn-metadata": {"session_id": RAW}}),
    ],
)
def test_the_shim_leaves_every_other_call_as_it_was(trusted_tmp: Path, tool: str, meta: object) -> None:
    assert _shim_call(trusted_tmp, tool, {"session_id": "mine"}, meta) == {"session_id": "mine"}


def test_the_shim_keeps_the_id_the_hook_of_claude_code_filled_in(trusted_tmp: Path) -> None:
    args = {"session_id": "hook-session." + "a" * 64}
    assert _shim_call(trusted_tmp, "submit_episode", args, {"claudecode/toolUseId": "toolu_1"}) == args


@pytest.mark.parametrize(
    ("harness", "key"),
    [("codex", "sessionId"), ("opencode", "ai.opencode/sessionID"),
     ("antigravity", "antigravity.google/conversation_id")],
)
def test_an_id_copied_from_an_earlier_session_gives_way_to_the_one_the_host_names(
    trusted_tmp: Path, harness: str, key: str
) -> None:
    copied = {"session_id": declared_session_id(hook_session_ref(harness, trusted_tmp, OTHER))}
    assert _shim_call(trusted_tmp, "submit_episode", copied, {key: RAW}) == {
        "session_id": declared_session_id(hook_session_ref(harness, trusted_tmp, RAW))}


def test_an_id_the_agent_wrote_itself_is_still_hidden_behind_the_store_key(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task = rig.task("one")
        for number, session in enumerate(("mine", "hook-session.short", "hook-session." + "G" * 64)):
            assert rig.submit(task, f"n{number}", session=session).get("ok") is True
        refs = [str(r[0]) for r in rig.rows("SELECT DISTINCT session_ref FROM episodes")]
        assert len(refs) == 3 and all(r.startswith("sha256:") and len(r) == 71 for r in refs)


def test_an_update_that_repeats_a_saved_decision_says_so(trusted_tmp: Path) -> None:
    def decisions(*ids: str) -> dict[str, JsonValue]:
        return {"decisions": [{"id": one, "decision": "x", "reason": "y"} for one in ids]}

    with _rig(trusted_tmp) as rig:
        task = rig.task("one")
        assert rig.submit(task, "one", extra={**_handoff(rig, task), "handoff": decisions("d1")})["ok"] is True
        refused = rig.submit(task, "two", extra={**_handoff(rig, task), "handoff": decisions("d1", "d2")})
        assert refused["error"] == {
            "code": "invalid_input", "message": "a decision id is already used; send only new decisions",
        }
        assert rig.submit(task, "three", extra={**_handoff(rig, task), "handoff": decisions("d2")})["ok"] is True
