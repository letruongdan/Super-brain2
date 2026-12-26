"""A new session goes on with open work by copying what each reply gives it, and its results land there (F167, F168).

Requirement source: docs/superpowers/specs/2026-12-26-sp6-handoff-chain-design.md.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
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
)
from superbrain.core.canonical import canonical_json
from superbrain.core.ids import new_id
from superbrain.core.wire import load_catalog
from superbrain.ports.policy import IntentKind
from superbrain.storage.backup import create_store_backup
from tests.integration.test_lesson_store import Rig, _rig
from tests.support.inc2_transport import register_workspace_direct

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

        prepared = agent.ok("prepare_task", listed[0]["continue_call"])
        assert prepared["task_id"] == open_task and prepared["next_step"] == AFTER_RESUME
        assert "open_handoffs" not in prepared
        text = "".join(part["content"] for part in prepared["handoff"]["resources"])
        assert "read it line by line" in text and "the file is large" in text

        fields = dict(prepared["continue_with"])
        news = {"next_action": {"summary": "test the encoder"}}
        if holder == "active":
            assert prepared["ask_user_first"] == ASK_USER_FIRST
            refused = agent.write(fields, news)
            assert refused["error"]["code"] == "invalid_input"
            fields["takeover"] = {**fields["takeover"], "acknowledge_active": True}
        else:
            assert "ask_user_first" not in prepared
        written = agent.write(fields, news)["data"]
        assert (written["handoff_status"], written["writer_status"]) == ("stored", "holder")
        assert "takeover" not in written["continue_with"] and "next_step" not in written
        again = agent.write(written["continue_with"], {"task_state": "done"})["data"]
        assert again["writer_status"] == "holder"
        agent.finish(prepared)
        assert _outcome_tasks(rig) == [open_task]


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


def test_a_repeated_call_does_not_list_its_own_task_as_open_work(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        open_task = _leave_open(rig)
        call: dict[str, Any] = {
            "workspace_id": rig.scope.repo_id, "checkout_id": rig.scope.checkout_id, "description": "paint the fence",
            "idempotency_key": "one-key-for-both-calls",
        }
        prepared = rig.call("prepare_task", call)["data"]
        Agent(rig, "session-two").write(prepared["continue_with"], {"working_goal": "paint"})
        repeated = rig.call("prepare_task", call)["data"]
        assert [item["task_id"] for item in repeated["open_handoffs"]] == [open_task]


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
        prepared = agent.ok("prepare_task", call)
        assert set(prepared["handoff"]) == {"read_call"} and prepared["continuity"][0]["id"] == open_task
        read = agent.ok("get_artifact", prepared["handoff"]["read_call"])
        assert "read it line by line" in "".join(part["content"] for part in read["resources"])
        assert read["continue_with"] == prepared["continue_with"]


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
        prepared = agent.ok("prepare_task", call)
        assert prepared["task_id"] == open_task and prepared["continue_with"]["fence"]["restore_epoch"] == epoch
        assert agent.write(prepared["continue_with"], {"task_state": "done"})["data"]["writer_status"] == "holder"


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
        agent.write(agent.ok("prepare_task", call)["continue_with"], {"next_action": {"summary": "test"}})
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
        [(digest,)] = rig.rows("SELECT agent_ref FROM task_handoffs WHERE task_id = ?", open_task)
        rig.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        rig.rt.store.reconcile_policy()
        [listed] = agent.ok("prepare_task", {"mode": "discover"})["continuity"]
        assert listed["status"] == "redacted" and "continue_call" not in listed
        prepared = agent.ok("prepare_task", call)
        assert "handoff" not in prepared and "next_step" not in prepared
        assert "read it line by line" not in json.dumps(prepared)


def test_the_text_needs_the_right_to_read_it(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        agent = Agent(rig, "session-two")
        call = agent.ok("prepare_task", {"mode": "discover"})["continuity"][0]["continue_call"]
        allows = type(rig.rt.policy).allows
        monkeypatch.setattr(
            type(rig.rt.policy), "allows",
            lambda self, who, scope, *, action: action != "get_artifact" and allows(self, who, scope, action=action),
        )
        assert "handoff" not in agent.ok("prepare_task", call)


def test_a_new_task_named_by_the_caller_lists_no_other_work(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        _leave_open(rig)
        prepared = Agent(rig, "session-two").ok("prepare_task", {"task_id": new_id(), "description": "paint"})
        assert "open_handoffs" not in prepared and "next_step" not in prepared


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
            *([prepared["handoff"]] if "resources" in prepared.get("handoff", {}) else []),
        ]
        assert prepared["skills"] and sum(len(canonical_json(item)) for item in listed) <= budget * 4
        if start == "resume":
            assert bool(prepared["continuity"]) == (prepared.get("next_step") == AFTER_RESUME)
