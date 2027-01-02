"""A new session goes on with open work by copying what each reply gives it, and its results land there (F167, F168).

Requirement source: docs/superpowers/specs/2026-12-26-sp6-handoff-chain-design.md.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from superbrain.application._handoff_continue import (
    AFTER_DISCOVER,
    AFTER_RESUME,
    ASK_USER_FIRST,
    HANDOFF_NOT_STORED,
    LOST_HANDOFF,
    NEW_WORK_BESIDE_OPEN,
    NO_SUCH_TASK,
    NO_SUCH_TASK_CODE,
    NOT_THE_LATEST_TEXT,
    SUCCESS_BUT_OPEN,
)
from superbrain.composition.hook_entry import run_hook
from superbrain.core.canonical import canonical_json
from superbrain.core.ids import new_id
from superbrain.core.wire import load_catalog
from superbrain.ports.capture import CaptureEventRecord
from superbrain.ports.policy import IntentKind
from superbrain.storage.backup import create_store_backup
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.sessions import SessionStore
from tests.integration.test_lesson_store import Rig, _rig
from tests.integration.test_session_linking import SUBMIT, Session, _shim_call
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import seed_principal_and_credential

_QUIET = dt.timedelta(minutes=10)
_HANDOFF: dict[str, Any] = {
    "working_goal": "parse the garden log",
    "decisions": [{"id": "d1", "decision": "read it line by line", "reason": "the file is large"}],
    "next_action": {"summary": "write the encoder"},
    "task_state": "open",
}


class Agent:
    """An agent that knows the tool descriptions and what the replies say, and nothing else."""

    _keys = itertools.count()

    def __init__(self, rig: Rig, session: str) -> None:
        self.rig, self.session = rig, session

    def send(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        """A copied call: the workspace is added by the shim, and ``<...>`` is filled in as the text in it asks."""
        filled = dict(args)
        filled.pop("schema_version", None)
        if str(filled.get("description", "")).startswith("<"):
            filled["description"] = "go on with the garden log"
        if tool != "search_knowledge" and filled.get("mode") != "discover":
            filled["idempotency_key"] = f"resume-key-{next(self._keys):08d}"
        if tool == "prepare_task":
            filled |= {"workspace_id": self.rig.scope.repo_id, "checkout_id": self.rig.scope.checkout_id}
        reply = self.rig.call(tool, filled)
        jsonschema.validate(reply, load_catalog().tools[tool].output_schema)
        return reply

    def ok(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        reply = self.send(tool, args)
        assert reply["ok"] is True, reply
        data = reply["data"]
        assert isinstance(data, dict)
        return data

    def write(self, fields: dict[str, Any], handoff: dict[str, Any]) -> dict[str, Any]:
        return self.send("submit_episode", {"session_id": self.session, "evidence": [], "handoff": handoff, **fields})

    def resume(self, call: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Send a ``continue_call``, then the call that its reply gives."""
        prepared = self.ok("prepare_task", call)
        assert prepared["next_step"] == AFTER_RESUME and "continue_with" not in prepared
        return prepared, self.ok("get_artifact", prepared["handoff"]["read_call"])

    def finish(self, prepared: dict[str, Any]) -> None:
        self.ok("record_outcome", {
            "workspace_id": prepared["workspace_id"], "delivery_id": prepared["delivery_id"], "outcome": "success",
        })


def _leave_open(rig: Rig, handoff: dict[str, Any] | None = None) -> str:
    """The first session writes its handoff with the fields that prepare_task gave it, then stops."""
    first = Agent(rig, "session-one")
    prepared = first.ok("prepare_task", {"description": "parse the garden log"})
    assert "next_step" not in prepared and "open_handoffs" not in prepared
    assert first.write(prepared["continue_with"], handoff or _HANDOFF)["ok"] is True
    return str(prepared["task_id"])


def _outcome_tasks(rig: Rig) -> list[str]:
    rows = rig.rows("SELECT payload_json FROM skill_submission_outcomes WHERE episode_id LIKE 'outcome:%'")
    return [str(json.loads(row[0])["task_id"]) for row in rows]


@pytest.mark.parametrize("start", ["discover", "new_work"])
@pytest.mark.parametrize("holder", ["quiet", "active"])
def test_what_the_next_session_records_lands_on_the_open_work(trusted_tmp: Path, start: str, holder: str) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        if holder == "quiet":
            rig.clock.advance(_QUIET)
        agent = Agent(rig, "session-two")
        if start == "discover":
            found = agent.ok("prepare_task", {"mode": "discover"})
            assert found["next_step"] == AFTER_DISCOVER
            listed = found["continuity"]
        else:
            found = agent.ok("prepare_task", {"description": "go on with the unfinished work"})
            assert found["next_step"] == NEW_WORK_BESIDE_OPEN and found["task_id"] != open_task
            listed = found["open_handoffs"]
        assert "write the encoder" in listed[0]["summary"]

        prepared, read = agent.resume(listed[0]["continue_call"])
        assert prepared["task_id"] == open_task and "open_handoffs" not in prepared
        text = "".join(part["content"] for part in read["resources"])
        assert "read it line by line" in text and "the file is large" in text

        fields = dict(read["continue_with"])
        news = {"next_action": {"summary": "test the encoder"}}
        if holder == "active":
            assert read["ask_user_first"] == ASK_USER_FIRST
            refused = agent.write(fields, news)
            assert refused["error"]["code"] == "invalid_input"
            fields["takeover"] = {**fields["takeover"], "acknowledge_active": True}
        else:
            assert "ask_user_first" not in read
        written = agent.write(fields, news)["data"]
        assert (written["handoff_status"], written["writer_status"]) == ("stored", "holder")
        assert "takeover" not in written["continue_with"] and "next_step" not in written
        again = agent.write(written["continue_with"], {"task_state": "done"})["data"]
        assert again["writer_status"] == "holder"
        agent.finish(prepared)
        assert _outcome_tasks(rig) == [open_task]


class HostAgent(Agent):
    """An agent whose tool names the session by itself: a hook of Claude Code, the call's ``_meta`` in the others."""

    _meta = {
        "codex": "sessionId", "opencode": "ai.opencode/sessionID", "antigravity": "antigravity.google/conversation_id",
    }

    def __init__(self, rig: Rig, base: Path, harness: str, raw: str) -> None:
        super().__init__(rig, "made-up")
        self.base, self.harness, self.raw = base, harness, raw
        # as ``init --connect`` does it: an identity of its own for each tool, for the same checkout
        self.cred = seed_principal_and_credential(rig.rt.policy, owner_id="dan", harness_id=harness, machine_id="m1")
        ws = register_workspace_direct(
            rig.rt, rig.clock, self.cred.principal, alias="ws", checkout_dir=base / "chk"
        )
        assert (ws.repo_id, ws.checkout_id) == (rig.scope.repo_id, rig.scope.checkout_id)

    def send(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "submit_episode":
            if self.harness == "claude-code":
                host = Session(self.rig, self.base)
                args = host.hook("PreToolUse", SUBMIT, args, self.raw)["hookSpecificOutput"]["updatedInput"]
            else:
                args = _shim_call(self.base / "chk", tool, args, {self._meta[self.harness]: self.raw})
            assert args["session_id"].startswith("hook-session.")
        self.rig.cred = self.cred
        return super().send(tool, args)

    def go_on(self, expected: str, news: dict[str, Any]) -> str:
        """Find the open work, take it over, and write; ``expected`` is what the tool before it wrote.

        Returns the task."""
        [listed] = self.ok("prepare_task", {"mode": "discover"})["continuity"]
        prepared, read = self.resume(listed["continue_call"])
        assert read["continue_with"]["task_id"] == prepared["task_id"]
        assert expected in "".join(part["content"] for part in read["resources"])
        written = self.write(read["continue_with"], news)["data"]
        assert (written["handoff_status"], written["writer_status"]) == ("stored", "holder")
        return str(prepared["task_id"])


@pytest.mark.parametrize(
    ("first", "second"),
    [("claude-code", "opencode"), ("opencode", "claude-code"), ("codex", "antigravity"), ("antigravity", "codex")],
)
def test_work_goes_from_one_tool_to_another_and_back(trusted_tmp: Path, first: str, second: str) -> None:
    with _rig(trusted_tmp / "a") as rig:
        one = HostAgent(rig, trusted_tmp / "a", first, "raw-one")
        prepared = one.ok("prepare_task", {"description": "parse the garden log"})
        begun = one.write(prepared["continue_with"], _HANDOFF)["data"]
        rig.clock.advance(_QUIET)

        two = HostAgent(rig, trusted_tmp / "a", second, "raw-two")
        assert one.cred.principal.principal_id != two.cred.principal.principal_id
        taken = two.go_on("read it line by line", {"next_action": {"summary": "test the encoder"}})
        assert taken == prepared["task_id"]
        # the first tool is no longer the writer, and what it still sends does not replace the newer text
        stale = one.write(begun["continue_with"], {"next_action": {"summary": "start again"}})
        assert stale["error"]["code"] == "revision_conflict"

        rig.clock.advance(_QUIET)
        back = HostAgent(rig, trusted_tmp / "a", first, "raw-three").go_on("test the encoder", {"task_state": "done"})
        assert back == prepared["task_id"]


def test_other_work_keeps_a_task_of_its_own(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        agent = Agent(rig, "session-two")
        prepared = agent.ok("prepare_task", {"description": "paint the fence"})
        assert "takeover" not in prepared["continue_with"] and "ask_user_first" not in prepared
        assert agent.write(prepared["continue_with"], {"working_goal": "paint"})["data"]["writer_status"] == "holder"
        agent.finish(prepared)
        assert _outcome_tasks(rig) == [prepared["task_id"]] and prepared["task_id"] != open_task
        # the first handoff is as it was left
        assert rig.rows("SELECT handoff_revision FROM task_handoffs WHERE task_id = ?", open_task) == [(1,)]


def test_a_repeated_call_gives_the_handoff_that_was_written_since(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        call: dict[str, Any] = {
            "workspace_id": rig.scope.repo_id, "checkout_id": rig.scope.checkout_id, "description": "paint the fence",
            "idempotency_key": "one-key-for-both-calls",
        }
        prepared = rig.call("prepare_task", call)["data"]
        Agent(rig, "session-two").write(prepared["continue_with"], {"working_goal": "paint"})
        repeated = rig.call("prepare_task", call)["data"]
        assert repeated["handoff"]["read_call"]["task_id"] == prepared["task_id"]
        assert "continue_with" not in repeated and "open_handoffs" not in repeated


def test_open_work_of_another_checkout_is_not_listed(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        other = register_workspace_direct(
            rig.rt, rig.clock, rig.cred.principal, alias="other", checkout_dir=trusted_tmp / "a" / "other"
        )
        rig.scope = type(rig.scope)(other.repo_id, other.checkout_id)
        prepared = Agent(rig, "session-two").ok("prepare_task", {"description": "go on"})
        assert "open_handoffs" not in prepared and "next_step" not in prepared


def test_a_long_handoff_is_read_with_the_call_that_is_given(trusted_tmp: Path) -> None:
    long = {**_HANDOFF, "decisions": [
        {"id": f"d{n}", "decision": "read it line by line " * 40, "reason": "large"} for n in range(12)
    ]}
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig, long)
        rig.clock.advance(_QUIET)
        agent = Agent(rig, "session-two")
        call = agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"]
        prepared, read = agent.resume(call)
        assert prepared["continuity"][0]["id"] == open_task
        assert "read it line by line" in "".join(part["content"] for part in read["resources"])
        assert read["continue_with"]["base_revision"] == 1


def test_a_small_budget_drops_whole_handoffs_and_says_so(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        prepared = Agent(rig, "session-two").ok(
            "prepare_task", {"description": "go on", "context_budget_tokens": 20}
        )
        assert "open_handoffs" not in prepared and "next_step" not in prepared
        assert {"open_handoffs_present", "continuity_truncated"} <= set(prepared["degraded_codes"])


def test_the_fields_are_right_after_a_restore(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        epoch = rig.restore(backup)
        rig.clock.advance(_QUIET)
        agent = Agent(rig, "session-one")  # the same session has to take over again: the restore ended its hold
        call = agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"]
        prepared, read = agent.resume(call)
        assert prepared["task_id"] == open_task and read["continue_with"]["fence"]["restore_epoch"] == epoch
        assert agent.write(read["continue_with"], {"task_state": "done"})["data"]["writer_status"] == "holder"


def test_a_session_that_lost_the_handoff_is_told_to_stop(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        prepared = Agent(rig, "session-one").ok("prepare_task", {"description": "parse the garden log"})
        write: dict[str, Any] = {
            **prepared["continue_with"], "session_id": "session-one", "evidence": [], "handoff": _HANDOFF,
            "idempotency_key": "the-first-session-write",
        }
        assert rig.call("submit_episode", write)["data"]["writer_status"] == "holder"
        rig.clock.advance(_QUIET)
        agent = Agent(rig, "session-two")
        call = agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"]
        agent.write(agent.resume(call)[1]["continue_with"], {"next_action": {"summary": "test"}})
        repeated = rig.call("submit_episode", write)
        jsonschema.validate(repeated, load_catalog().tools["submit_episode"].output_schema)
        assert repeated["data"]["writer_status"] == "not_holder" and repeated["data"]["next_step"] == LOST_HANDOFF
        assert "continue_with" not in repeated["data"]


def test_a_repository_that_stores_no_handoff_says_what_to_do(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        agent = Agent(rig, "session-one")
        prepared = agent.ok("prepare_task", {"description": "parse the garden log"})
        rig.rt.policy.set_repo_policy(rig.scope.repo_id, manual_submission_enabled=False)
        written = agent.write(prepared["continue_with"], _HANDOFF)["data"]
        assert written["handoff_status"] == "not_stored_policy" and written["next_step"] == HANDOFF_NOT_STORED


def test_a_skill_is_read_with_the_reference_that_is_given(trusted_tmp: Path) -> None:
    draft = {
        "title": "Garden log parser", "when_to_use": "When you parse a garden log", "procedure": "Read line by line.",
        "pitfalls": "Large files.", "verification": "Run the parser test.",
    }
    with _rig(trusted_tmp / "a") as rig:
        agent = Agent(rig, "session-one")
        task = agent.ok("prepare_task", {"description": "parse the garden log"})["task_id"]
        agent.ok("submit_episode", {
            "task_id": task, "session_id": "session-one", "evidence": [], "skill_draft": draft,
        })
        prepared = agent.ok("prepare_task", {"description": "parse a garden log"})
        found = agent.ok("search_knowledge", {"workspace_id": prepared["workspace_id"], "query": "garden log"})
        for item in (prepared["skills"][0], found["items"][0]):
            read = agent.ok("get_artifact", {
                "workspace_id": prepared["workspace_id"], "task_id": prepared["task_id"], "kind": "skill",
                "skill_ref": item["skill_ref"], "level": "L1",
            })
            assert read["skill_ref"] == item["skill_ref"]


def test_a_task_prepared_before_a_restore_can_still_be_written(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        agent = Agent(rig, "session-one")
        task = agent.ok("prepare_task", {"description": "parse the garden log"})["task_id"]
        rig.restore(create_store_backup(rig.rt.store, rig.os, rig.clock.now()))
        prepared = agent.ok("prepare_task", {"task_id": task, "description": "parse the garden log"})
        assert agent.write(prepared["continue_with"], _HANDOFF)["data"]["writer_status"] == "holder"


def test_a_handoff_whose_text_is_gone_offers_nothing_to_go_on_with(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        agent = Agent(rig, "session-two")
        call = agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"]
        agent.write(agent.resume(call)[1]["continue_with"] | {"takeover": {"acknowledge_active": True}}, {
            "next_action": {"summary": "test the encoder"},
        })
        [(digest,)] = rig.rows("SELECT agent_ref FROM task_handoffs WHERE task_id = ?", open_task)
        rig.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        rig.rt.store.reconcile_policy()
        [listed] = agent.ok("prepare_task", {"mode": "discover"})["continuity"]
        assert listed["status"] == "redacted" and "continue_call" not in listed
        prepared = agent.ok("prepare_task", call)
        assert "handoff" not in prepared and "next_step" not in prepared and "continue_with" in prepared
        assert "read it line by line" not in json.dumps(prepared)


def _prepare_and_read(rig: Rig, agent: Agent) -> tuple[dict[str, Any], dict[str, Any]]:
    """The calls of a session that goes on with the open work, with keys so that they can be sent again."""
    call = {
        **agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"],
        "workspace_id": rig.scope.repo_id, "checkout_id": rig.scope.checkout_id,
        "idempotency_key": "prepare-again-0001",
    }
    read = {
        **rig.call("prepare_task", call)["data"]["handoff"]["read_call"], "idempotency_key": "read-again-00000001",
    }
    return call, read


@pytest.mark.parametrize("path", ["same read", "read after", "older by hand", "summary"])
def test_no_fields_for_writing_without_the_latest_words(trusted_tmp: Path, path: str) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        rig.clock.advance(_QUIET)
        first, second = Agent(rig, "session-one"), Agent(rig, "session-two")
        call, read = _prepare_and_read(rig, second)
        if path in ("same read", "older by hand"):
            assert rig.call("get_artifact", read)["data"]["continue_with"]["base_revision"] == 1
        news = {"decisions": [{"id": "d2", "decision": "skip the header", "reason": "it is no data"}]}
        first.write(first.resume(call)[1]["continue_with"], news)

        # the prepare_task that is sent again leads to the news, however old its first answer is
        again = rig.call("prepare_task", call)["data"]
        assert "continue_with" not in again and again["handoff"]["read_call"]["revision"] > read["revision"]
        if path == "older by hand":
            read["idempotency_key"] = "read-the-old-one-0001"
        elif path == "summary":
            read = {**again["handoff"]["read_call"], "level": "L0", "idempotency_key": "read-the-summary-001"}
        old = rig.call("get_artifact", read)
        jsonschema.validate(old, load_catalog().tools["get_artifact"].output_schema)
        assert old["data"]["next_step"] == NOT_THE_LATEST_TEXT
        assert "continue_with" not in old["data"] and "ask_user_first" not in old["data"]
        text = second.ok("get_artifact", again["handoff"]["read_call"])
        assert "skip the header" in json.dumps(text) and text["continue_with"]["base_revision"] == 2


@pytest.mark.parametrize(("since_write", "ended", "asked"), [(5, False, True), (299, False, True), (301, False, False),
                                                             (5, True, False)])
def test_a_write_is_a_sign_of_life(trusted_tmp: Path, since_write: int, ended: bool, asked: bool) -> None:
    """A client without hooks shows that it is at work only by writing."""
    with _rig(trusted_tmp / "a") as rig:
        first = Agent(rig, "session-one")
        prepared = first.ok("prepare_task", {"description": "parse the garden log"})
        fields = first.write(prepared["continue_with"], _HANDOFF)["data"]["continue_with"]
        rig.clock.advance(_QUIET)
        first.write(fields, {"next_action": {"summary": "test the encoder"}})
        assert rig.rows("SELECT session_state FROM handoff_revision_headers ORDER BY revision") == [("active",)] * 2
        if ended:
            with rig.rt.store.transaction() as txn:
                txn.db.execute("UPDATE sessions SET state = 'ended', ended_at = last_event_at")
        rig.clock.advance(dt.timedelta(seconds=since_write))
        second = Agent(rig, "session-two")
        [listed] = second.ok("prepare_task", {"mode": "discover"})["continuity"]
        _, read = second.resume(listed["continue_call"])
        assert ("ask_user_first" in read) is asked
        for text in (listed["summary"], json.dumps(read["resources"])):
            assert bool(re.search(r"session(_state)?\W+active", text)) is asked, text
        assert second.write(read["continue_with"], {"task_state": "done"})["ok"] is not asked


def _host_says(rig: Rig, base: Path, agent: HostAgent, event: str, **more: str) -> str:
    """What the host sends when a session starts or ends, through the hook and the queue; returns the stored kind."""
    rig.clock.advance(dt.timedelta(seconds=1))
    rig.cred = agent.cred
    host = Session(rig, base, harness=agent.harness)
    body = {"session_id": agent.raw, "transcript_path": str(base / "t.jsonl"), "cwd": str(base / "chk"),
            "hook_event_name": event, "timestamp": rig.clock.now().isoformat(), **more}
    answers: list[bytes] = []
    assert run_hook(json.dumps(body).encode(), outbox_dir=host.outbox, default_harness_id=agent.harness,
                    checkout_root=host.checkout, producer_stream="hook-one", cap_ns=20_000_000_000,
                    answer=answers.append) == 0
    assert answers == []  # the host would put any output before the agent
    sent = json.loads(host.spool().read_pending(limit=9)[-1].payload_json)
    host.deliver()
    return str(sent["kind"])


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
def test_a_closed_session_lets_go_at_once_and_a_resumed_one_holds_again(trusted_tmp: Path, harness: str) -> None:
    """F198: the next tool need not ask the user for five minutes after a session was closed."""
    base = trusted_tmp / "a"

    def asked() -> bool:
        other = HostAgent(rig, base, "opencode", "raw-two")
        _, read = other.resume(other.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"])
        return "ask_user_first" in read

    with _rig(base) as rig:
        one = HostAgent(rig, base, harness, "raw-one")
        one.write(one.ok("prepare_task", {"description": "parse the garden log"})["continue_with"], _HANDOFF)
        assert asked()
        assert _host_says(rig, base, one, "SessionEnd", reason="other") == "session_ended"
        assert not asked()
        assert _host_says(rig, base, one, "SessionStart", source="resume") == "session_resumed"
        assert asked()
        bystander = HostAgent(rig, base, harness, "raw-three")
        assert _host_says(rig, base, bystander, "SessionEnd", reason="other") == "session_ended"
        assert asked()  # the end of another session says nothing about this one


END, BACK = "session_ended", "session_resumed"


@pytest.mark.parametrize(("arrivals", "states"), [
    # each arrival: queue, its number there, what it says, the second it says so
    ([("q", 1, END, 1), ("q", 2, BACK, 2), ("q", 3, END, 3)], "ended active ended"),
    ([("q", 2, BACK, 2), ("q", 1, END, 1)], "active active"),
    ([("q", 2, BACK, 1), ("q", 1, END, 1)], "active active"),  # the same time: the queue tells the order
    ([("q", 3, END, 3), ("q", 2, BACK, 2)], "ended ended"),
    ([("q", 1, END, 300), ("q", 2, BACK, 60), ("q", 3, END, 90)], "ended active ended"),  # the clock was set back
    ([("q", 9, BACK, 2), ("other", 1, END, 1)], "active active"),
    ([("other", 9, END, 1), ("q", 1, BACK, 2)], "ended active"),
])
def test_late_news_of_a_session_does_not_undo_newer_news(
    trusted_tmp: Path, arrivals: list[tuple[str, int, str, int]], states: str
) -> None:
    """Two processes deliver one queue, so an end can arrive after the resume that followed it, and the reverse."""
    with _rig(trusted_tmp / "a") as rig:
        one = HostAgent(rig, trusted_tmp / "a", "claude-code", "raw-one")
        one.write(one.ok("prepare_task", {"description": "parse the garden log"})["continue_with"], _HANDOFF)
        [(ref,)] = rig.rows("SELECT session_ref FROM sessions")
        start, checkout_id = rig.clock.now(), rig.scope.checkout_id
        assert checkout_id is not None
        seen = []
        for queue, number, kind, second in arrivals:
            SessionStore(rig.rt.store, rig.rt.policy).record_session_event(
                session_ref=ref, repo_id=rig.scope.repo_id, checkout_id=checkout_id, task_id=None,
                producer_stream=queue, now=rig.clock.now(),
                event=CaptureEventRecord(
                    event_id=f"{queue}-{number}", producer_stream=queue, sequence=number, harness_id="claude-code",
                    kind=kind, recorded_at=utc_timestamp(start + dt.timedelta(seconds=second)), payload={},
                    session_ref=ref))
            [(state, ended_at)] = rig.rows("SELECT state, ended_at FROM sessions")
            assert (state == "ended") is (ended_at is not None)
            seen.append(state)
        assert " ".join(seen) == states


def test_an_event_after_the_last_write_counts_too(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        rig.clock.advance(_QUIET)
        with rig.rt.store.transaction() as txn:
            txn.db.execute("UPDATE sessions SET last_event_at = ?", (utc_timestamp(rig.clock.now()),))
        agent = Agent(rig, "session-two")
        _, read = agent.resume(agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"])
        assert read["ask_user_first"] == ASK_USER_FIRST


def test_work_that_a_restore_took_away_is_not_started_again_unsaid(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        open_task = _leave_open(rig)
        call, _ = _prepare_and_read(rig, Agent(rig, "session-two"))
        rig.restore(backup)
        call["idempotency_key"] = "prepare-after-restore"
        for _ in range(2):  # the answer that is sent again says it too
            prepared = rig.call("prepare_task", call)["data"]
            jsonschema.validate({"ok": True, "data": prepared}, load_catalog().tools["prepare_task"].output_schema)
            assert (prepared["task_id"], prepared["next_step"]) == (open_task, NO_SUCH_TASK)


def test_a_budget_without_room_for_the_summary_still_leads_to_the_text(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        prepared, read = Agent(rig, "session-two").resume(
            {"task_id": open_task, "description": "go on", "context_budget_tokens": 20}
        )
        assert prepared["continuity"] == [] and "continuity_truncated" in prepared["degraded_codes"]
        assert "read it line by line" in json.dumps(read)


def test_a_new_task_named_by_the_caller_lists_no_other_work(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        prepared = Agent(rig, "session-two").ok("prepare_task", {"task_id": new_id(), "description": "paint"})
        assert "open_handoffs" not in prepared and NO_SUCH_TASK_CODE in prepared["degraded_codes"]
        assert prepared["next_step"] == NO_SUCH_TASK and prepared["continue_with"]["base_revision"] == 0


@pytest.mark.parametrize("budget", [700, 900, 1100, 1300, 1500, 4000])
@pytest.mark.parametrize("start", ["resume", "new_work"])
def test_all_that_is_listed_stays_within_the_budget(trusted_tmp: Path, start: str, budget: int) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        for n in range(8):
            made = rig.submit(open_task, f"skill{n}", session="session-one", extra={"skill_draft": {
                "title": f"Garden log parser {n}", "when_to_use": f"When you go on with garden log {n}",
                "procedure": "Read line by line.", "pitfalls": "None.", "verification": "Run the test.",
            }})
            assert made["ok"] is True, made
        call = {"description": "go on with the garden log", "context_budget_tokens": budget}
        prepared = Agent(rig, "session-two").ok(
            "prepare_task", {**call, "task_id": open_task} if start == "resume" else call
        )
        listed = [
            *prepared["skills"], *prepared["lessons"], *prepared["continuity"], *prepared.get("open_handoffs", []),
        ]
        assert prepared["skills"] and sum(len(canonical_json(item)) for item in listed) <= budget * 4
        if start == "resume":
            assert bool(prepared["continuity"]) != ("continuity_truncated" in prepared["degraded_codes"])
            assert prepared["next_step"] == AFTER_RESUME


def test_the_sentence_gives_the_two_conditions_and_the_call() -> None:
    """Without them, an agent that did one step would close the work of the whole task, or of another session."""
    for words in ("If all of the work is done", "no other session took the task over", "submit_episode",
                  "task_state is done", "Otherwise leave it open"):
        assert words in SUCCESS_BUT_OPEN


_ONLY_THE_WRITER_IS_TOLD = [
    ("success", "open", "session-one", True),
    ("success", "done", "session-one", False),
    ("success", "abandoned", "session-one", False),
    ("failure", "open", "session-one", False),
    ("unknown", "open", "session-one", False),
]


@pytest.mark.parametrize(("outcome", "state", "session", "told"), _ONLY_THE_WRITER_IS_TOLD)
def test_a_success_on_open_work_says_how_to_close_it(
    trusted_tmp: Path, outcome: str, state: str, session: str, told: bool
) -> None:
    with _rig(trusted_tmp / "a") as rig:
        agent = Agent(rig, session)
        prepared = agent.ok("prepare_task", {"description": "parse the garden log"})
        written = agent.write(prepared["continue_with"], {**_HANDOFF, "task_state": state})["data"]
        said = agent.ok("record_outcome", {
            "workspace_id": prepared["workspace_id"], "delivery_id": prepared["delivery_id"], "outcome": outcome,
        })
        assert said.get("next_step") == (SUCCESS_BUT_OPEN if told else None)
        # brain closes nothing by itself: the work stays listed until the agent says that it is done
        found = agent.ok("prepare_task", {"mode": "discover"})["continuity"]
        assert len(found) == (1 if state == "open" else 0)
        if told:
            assert agent.write(written["continue_with"], {"task_state": "done"})["ok"] is True
            assert agent.ok("prepare_task", {"mode": "discover"})["continuity"] == []


def test_a_success_without_a_handoff_says_nothing_about_one(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        agent = Agent(rig, "session-one")
        prepared = agent.ok("prepare_task", {"description": "parse the garden log"})
        assert "next_step" not in agent.ok("record_outcome", {
            "workspace_id": prepared["workspace_id"], "delivery_id": prepared["delivery_id"], "outcome": "success",
        })


def test_who_does_not_hold_the_handoff_is_not_told_to_close_it(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        first = Agent(rig, "session-one")
        prepared = first.ok("prepare_task", {"description": "parse the garden log"})
        assert first.write(prepared["continue_with"], _HANDOFF)["ok"] is True
        rig.clock.advance(_QUIET)
        other = HostAgent(rig, trusted_tmp / "a", "codex", "0199a000-0000-7000-8000-000000000001")
        own = rig.cred
        found = other.ok("prepare_task", {"mode": "discover"})["continuity"]
        resumed, read = other.resume(found[0]["continue_call"])
        rig.cred = own
        # the first tool reports late, after the other one took the work over
        rig.cred = other.cred
        assert other.write(read["continue_with"], {"next_action": {"summary": "x"}})["ok"] is True
        rig.cred = own
        assert "next_step" not in first.ok("record_outcome", {
            "workspace_id": prepared["workspace_id"], "delivery_id": prepared["delivery_id"], "outcome": "success",
        })
        assert resumed["task_id"] == prepared["task_id"]
