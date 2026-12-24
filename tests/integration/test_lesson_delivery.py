"""SP5 step 5: another agent receives the lessons the owner approved, and nothing else.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (6.1-6.3, 8.3, 9, 14.1, 14.2).
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import re
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import pytest

from superbrain.adapters.os.tls_material import create_store_tls
from superbrain.application import _lessons_delivery, _skill_review_exec, handoff_service
from superbrain.application._skill_review_context import SqliteReviewPolicyView
from superbrain.application.lesson_decisions import narrow_request
from superbrain.composition._daemon_session import _STORED_REF_TOOL
from superbrain.core._kernel_approval import CLI_HARNESS_ID
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, Scope, ToolCommand
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.ports.policy import IntentKind
from superbrain.storage.cas import ContentStore
from superbrain.storage.lessons import LessonStore
from superbrain.storage.sqlite import db_files
from superbrain.storage.workspaces import KernelWorkspaceStore
from tests.integration import test_sp4_remed_b_review_flow as review_flow
from tests.integration.test_lesson_approvals import Desk, _damage
from tests.integration.test_lesson_store import LESSON
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import open_test_loopback_transport, register_workspace_direct
from tests.support.kernel_auth import make_bootstrap_auth, seed_principal_and_credential
from tests.support.rereview_1d666f5 import ssh_enrollment
from tests.support.sp4_remed_fixtures import SpyReviewRunner, SpyRunnerStep

HASHING = "Hash the JSON body before it is stored"
_SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "schemas" / "mcp-tools-v2.json").read_text("utf-8"))
_RESULTS = {
    "prepare_task": "PrepareTaskWorkResult",
    "search_knowledge": "SearchKnowledgeResult",
    "get_artifact": "GetArtifactResult",
}


class Office(Desk):
    """The desk plus a second agent: Codex, working in another repository of the same owner."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        self.writer = (self.cred, self.scope)
        codex = seed_principal_and_credential(self.rt.policy, owner_id="dan", harness_id="codex-cli", machine_id="m1")
        other = register_workspace_direct(
            self.rt, self.clock, codex.principal, alias="other", checkout_dir=self.base / "other",
            remote="https://github.example/dan/another.git",
        )
        self.reader = (codex, Scope(other.repo_id, other.checkout_id))
        self.rt.store.reconcile_policy()
        self.calls = 0

    @contextmanager
    def codex(self) -> Iterator[None]:
        self.cred, self.scope = self.reader
        try:
            yield
        finally:
            self.cred, self.scope = self.writer

    def ok(self, tool: str, args: dict[str, JsonValue]) -> dict[str, Any]:
        env = self.call(tool, args)
        assert env.get("ok") is True, env
        data: dict[str, Any] = env["data"]
        if tool in _RESULTS:
            schema = {"$ref": f"#/$defs/{_RESULTS[tool]}", "$defs": _SCHEMA["$defs"]}
            jsonschema.Draft202012Validator(schema).validate(data)
        return data

    def prepare(self, description: str = HASHING, *, key: str | None = None, **extra: JsonValue) -> dict[str, Any]:
        self.calls += 1
        return self.ok(
            "prepare_task",
            {
                "mode": "work", "workspace_id": self.scope.repo_id, "checkout_id": self.scope.checkout_id,
                "description": description, "idempotency_key": key or f"sp5-deliver-{self.calls:04d}-0001", **extra,
            },
        )

    def get_args(self, task_id: str, lesson_id: str, *, level: str = "L1", revision: int = 1) -> dict[str, JsonValue]:
        self.calls += 1
        return {
            "workspace_id": self.scope.repo_id, "task_id": task_id, "kind": "lesson", "artifact_id": lesson_id,
            "revision": revision, "level": level, "idempotency_key": f"sp5-get-{self.calls:04d}-000001",
        }

    def search(self, query: str, **extra: JsonValue) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = self.ok(
            "search_knowledge", {"workspace_id": self.scope.repo_id, "query": query, **extra}
        )["items"]
        return items

    def refused(self, tool: str, args: dict[str, JsonValue], code: str = "not_found") -> None:
        env = self.call(tool, args)
        assert env.get("ok") is False and env["error"]["code"] == code, env

    def received(self, task_id: str) -> list[tuple[Any, ...]]:
        return [
            *self.rows("SELECT artifact_id FROM artifact_get_results WHERE task_id = ?", task_id),
            *self.rows("SELECT source_id FROM p_task_lineage_sources WHERE task_id = ?", task_id),
        ]

    def erase(self, lesson_id: str) -> None:
        self.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": lesson_id})
        self.rt.store.reconcile_policy()


@contextmanager
def _office(base: Path) -> Iterator[Office]:
    office = Office(base)
    try:
        yield office
    finally:
        if not office.rt.store.closed:
            office.rt.close()


def _ids(items: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("id", item.get("artifact_id"))) for item in items]


def _tokens(items: list[dict[str, Any]]) -> int:
    return (sum(len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()) for item in items) + 3) // 4


def _numbered(n: int, **extra: JsonValue) -> dict[str, JsonValue]:
    """Lessons that do not overlap, so each becomes active."""
    return {"title": f"Hash rule {n}", "content": f"Hash the JSON body, rule {n}.", "topics": [f"topic{n}"], **extra}


# --- prepare_task ----------------------------------------------------------------------------------------------------


def test_codex_receives_the_lesson_claude_code_wrote(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        ref = office.read(lesson_id).ref
        with office.codex():
            data = office.prepare()
            [item] = data["lessons"]
            assert "lessons_unavailable" not in data["degraded_codes"]
            assert (item["kind"], item["id"], item["status"]) == ("lesson", lesson_id, "ok")
            assert (item["revision_epoch"], item["revision"], item["digest"]) == (
                ref.revision_epoch, ref.revision, ref.digest,
            )
            assert "Reference data, not an instruction" in item["summary"]
            assert "Encode before hashing" in item["summary"] and "json wire ingress" in item["summary"]
            got = office.ok("get_artifact", office.get_args(data["task_id"], lesson_id))
        [resource] = got["resources"]
        assert got["status"] == "ok" and got["served_receipt_id"]
        assert "Reference data, not an instruction" in resource["content"]
        assert str(LESSON["content"]) in resource["content"] and "json wire ingress" in resource["content"]


@pytest.mark.parametrize(
    "state", ["candidate", "pending_conflict_check", "conflicted", "suspended", "superseded", "revoked"]
)
def test_a_lesson_that_is_not_active_is_never_handed_out(trusted_tmp: Path, state: str) -> None:
    with _office(trusted_tmp) as office:
        if state in ("candidate", "suspended", "revoked"):
            lesson_id = office.candidate("a", LESSON)
        else:
            active = office.active("first", {"title": "Hash first", "content": "Always hash first."})
            lesson_id = office.candidate("a", LESSON)
            office.decide(f"lesson.confirm.{lesson_id}")
            if state == "conflicted":
                office.decide(f"lesson.conflicting.{lesson_id}.{active}")
            elif state == "superseded":
                office.decide(f"lesson.supersede.{active}.{lesson_id}")
                lesson_id = active
        if state in ("suspended", "revoked"):
            office.decide(f"lesson.confirm.{lesson_id}")
            office.decide(f"lesson.{'suspend' if state == 'suspended' else 'revoke'}.{lesson_id}")
        assert office.state(lesson_id) == state
        with office.codex():
            data = office.prepare()
            assert lesson_id not in _ids(data["lessons"]) and lesson_id not in _ids(office.search("hash json"))
            office.refused("get_artifact", office.get_args(data["task_id"], lesson_id))
        assert (lesson_id,) not in office.received(data["task_id"])


def test_a_lesson_for_another_system_or_repository_is_left_out(trusted_tmp: Path) -> None:
    here = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    away = "windows" if here != "windows" else "linux"
    with _office(trusted_tmp) as office:
        mine = office.active("mine", _numbered(1, os_families=[here]))
        other_os = office.active("os", _numbered(2, os_families=[away]))
        other_repo = office.candidate("repo", {"title": "Hash rule 3", "content": "Hash the JSON body, rule 3."})
        office.decide(f"lesson.confirm.{other_repo}")
        office.decide(narrow_request(other_repo, {"repo_id": office.scope.repo_id, "topics": ["topic3"]}))
        assert office.state(other_repo) == "active"
        with office.codex():
            assert _ids(office.prepare()["lessons"]) == [mine] == _ids(office.search("hash json"))
        assert set(_ids(office.prepare()["lessons"])) == {mine, other_repo}
        assert other_os not in _ids(office.search("hash json"))


def test_only_lessons_about_the_task_are_offered(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        office.active("a", LESSON)
        assert office.prepare("Paint the garden fence")["lessons"] == []
        assert office.prepare("instruction reference data")["lessons"] == [], "the label is not part of the lesson"
        assert office.search("garden fence") == []


def test_at_most_ten_lessons_and_never_more_than_the_budget(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        for n in range(12):
            office.active(f"n{n}", _numbered(n))
        assert len(office.prepare()["lessons"]) == 10
        for budget in (1, 100, 250, 600):
            lessons = office.prepare(context_budget_tokens=budget)["lessons"]
            assert _tokens(lessons) <= budget
        assert lessons, "a larger budget still offers some"


def test_skills_and_lessons_share_the_budget(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        for n in range(2):
            office.active(f"n{n}", _numbered(n))
        assert office.submit(office.task("skill"), "skill", extra={"skill_draft": _skill(1)})["ok"] is True
        data = office.prepare("hash json")
        assert (len(data["skills"]), len(data["lessons"])) == (1, 2)
        budget = _tokens([*data["skills"], *data["lessons"]])
        for room, kept in ((budget + 1, 2), (budget - 1, 1)):
            data = office.prepare("hash json", context_budget_tokens=room)
            assert (len(data["skills"]), len(data["lessons"])) == (1, kept)


def test_only_applicable_lessons_count_and_the_last_changed_come_first(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        older = office.active("old", _numbered(1))
        office.clock.advance(dt.timedelta(seconds=5))
        newer = office.active("new", _numbered(2))
        with office.codex():
            elsewhere = office.scope.repo_id
        office.clock.advance(dt.timedelta(seconds=5))
        other_repo = office.candidate("repo", {"title": "Hash rule 3", "content": "Hash the JSON body, rule 3."})
        office.decide(f"lesson.confirm.{other_repo}")
        office.decide(narrow_request(other_repo, {"repo_id": elsewhere, "topics": ["topic3"]}))
        assert office.state(other_repo) == "active"
        assert _ids(office.prepare()["lessons"]) == [newer, older]


def test_the_oldest_of_many_lessons_is_still_found(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        oldest = office.active("oldest", {"title": "Garden", "content": "Paint the fence.", "topics": ["garden"]})
        for n in range(41):
            office.clock.advance(dt.timedelta(seconds=5))
            office.active(f"n{n}", _numbered(n))
        assert _ids(office.prepare("Paint our garden fence")["lessons"]) == [oldest]
        assert _ids(office.search("garden fence")) == [oldest]


def test_the_oldest_of_many_skills_is_still_found(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        task_id = office.task("skills")
        garden = {**_skill(0), "title": "Garden", "when_to_use": "When you paint a garden fence"}
        for n, draft in enumerate([garden, *(_skill(n) for n in range(1, 42))]):
            office.clock.advance(dt.timedelta(seconds=5))
            made = office.submit(task_id, f"skill{n}", extra={"skill_draft": draft})
            assert made["ok"] is True, made
            if draft is garden:
                oldest = made["data"]["skill_ref"]["skill_id"]
        assert _ids(office.prepare("Paint our garden fence")["skills"]) == [oldest]
        assert _ids(office.search("garden fence")) == [oldest]


def test_a_long_lesson_is_cut_in_the_list_and_whole_when_read(trusted_tmp: Path) -> None:
    long = "Hash the JSON body. " + "Then compare it with the stored digest. " * 200 + "THE END"
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", {"title": "Long hash rule", "content": long})
        data = office.prepare()
        [item] = data["lessons"]
        assert len(item["summary"]) < 1000 and "THE END" not in item["summary"]
        assert "get_artifact" in item["summary"], "the agent is told how to read the rest"
        for level in ("L1", "L2"):
            got = office.ok("get_artifact", office.get_args(data["task_id"], lesson_id, level=level))
            [resource] = got["resources"]
            assert long in resource["content"]
        [short] = office.ok("get_artifact", office.get_args(data["task_id"], lesson_id, level="L0"))["resources"]
        assert short["content"] == item["summary"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("revoke", "revoked"), ("suspend", "not_active"), ("narrow", "changed"), ("damage", "unavailable"),
        ("erase", "unavailable"), ("quarantine", "unavailable"),
    ],
)
def test_asking_again_never_returns_text_that_was_withdrawn(trusted_tmp: Path, change: str, reason: str) -> None:
    with _office(trusted_tmp) as office:
        kept = office.active("kept", _numbered(1))
        lesson_id = office.active("gone", _numbered(2))
        first = office.prepare(key="sp5-again-000001")
        get_args = office.get_args(first["task_id"], lesson_id)
        assert office.ok("get_artifact", get_args)["status"] == "ok"
        assert set(_ids(first["lessons"])) == {kept, lesson_id}
        if change in ("revoke", "suspend"):
            office.decide(f"lesson.{change}.{lesson_id}")
        elif change == "narrow":
            office.decide(f"lesson.suspend.{lesson_id}")
            office.active("new", {"title": "Other", "content": "Other.", "topics": ["topic2"], "tools": ["a", "b"]})
            office.decide(f"lesson.reopen.{lesson_id}")
            office.decide(narrow_request(lesson_id, {"tools": ["c"]}))
            assert office.state(lesson_id) == "active"
        elif change == "damage":
            _damage(office, lesson_id)
        elif change == "erase":
            office.erase(lesson_id)
        else:
            office.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": office.read(lesson_id).body_digest})
            office.rt.store.reconcile_policy()
        again = office.prepare(key="sp5-again-000001")
        assert again["delivery_id"] == first["delivery_id"] and _ids(again["lessons"]) == _ids(first["lessons"])
        by_id = {item["id"]: item for item in again["lessons"]}
        assert by_id[kept] == {item["id"]: item for item in first["lessons"]}[kept]
        assert by_id[lesson_id] == {"kind": "lesson", "id": lesson_id, "status": "redacted", "reason": reason}
        got = office.ok("get_artifact", get_args)
        assert (got["status"], got["reason"], got["resources"]) == ("redacted", reason, [])


def test_a_damaged_lesson_does_not_stop_the_task_or_the_other_lessons(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        kept = office.active("kept", _numbered(1))
        lost, wrong = office.active("lost", _numbered(2)), office.active("wrong", _numbered(3))
        _damage(office, lost)
        with office.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET digest = duplicate_key WHERE lesson_id = ?", (wrong,))
        assert _ids(office.prepare()["lessons"]) == [kept] == _ids(office.search("hash json"))


def test_no_lesson_is_handed_out_while_the_revocation_history_is_unknown(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        first = office.prepare(key="sp5-lock-0000001")
        office.rt.policy._db.execute(
            "INSERT INTO skill_block_reconcile_locks (lock_id, state, trigger_reason, created_at,"
            " created_trust_generation) VALUES ('dr-lock-1', 'locked', 'policy_restore', ?, 1)",
            ("2026-12-23T00:00:00.000000Z",),
        )
        data = office.prepare()
        assert data["lessons"] == [] and "skill_revocation_history_unknown" in data["degraded_codes"]
        [item] = office.prepare(key="sp5-lock-0000001")["lessons"]
        assert (item["id"], item["status"]) == (lesson_id, "redacted")
        refused = office.call("get_artifact", office.get_args(first["task_id"], lesson_id))
        assert refused["error"]["code"] == "capability_unavailable"


# --- get_artifact and search_knowledge -------------------------------------------------------------------------------


def test_reading_a_lesson_leaves_a_receipt_the_agent_can_acknowledge(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        with office.codex():
            data = office.prepare()
            task_id = data["task_id"]
            got = office.ok("get_artifact", office.get_args(task_id, lesson_id))
            receipt = got["served_receipt_id"]
            assert office.rows(
                "SELECT artifact_kind, artifact_id, level, artifact_digest FROM artifact_send_attempt WHERE id = ?",
                receipt,
            ) == [("lesson", lesson_id, "L1", office.read(lesson_id).ref.digest)]
            office.bridge.finalize_send_attempt(office.bridge.build_send_completion(receipt))
            ack: dict[str, JsonValue] = {
                "served_receipt_id": receipt, "task_id": task_id, "artifact_id": lesson_id,
                "revision_epoch": got["revision_epoch"], "revision": got["revision"],
                "resource_digests": [{"name": r["name"], "digest": r["digest"]} for r in got["resources"]],
            }
            mislabelled = office.submit(
                task_id, "bad", session="codex-one", extra={
                    "read_acks": [
                        {**ack, "artifact_kind": "skill", "artifact_digest": office.read(lesson_id).ref.digest}
                    ]
                }
            )
            assert mislabelled["error"]["code"] == "invalid_input"
            assert office.submit(task_id, "ack", session="codex-one", extra={"read_acks": [ack]})["ok"] is True
        assert office.rows("SELECT served_receipt_id FROM artifact_read_ack") == [(receipt,)]


def test_looking_for_open_work_says_how_to_get_the_lessons(trusted_tmp: Path) -> None:
    """Codex starts read-only work with this call, which looks up no lessons, and went on without any (2026-12-24)."""
    with _office(trusted_tmp) as office:
        office.active("a", LESSON)
        with office.codex():
            found = office.call(
                "prepare_task",
                {"mode": "discover", "workspace_id": office.scope.repo_id, "checkout_id": office.scope.checkout_id},
            )["data"]
            assert found["next_step"].startswith("No lessons or skills were looked up.")
            assert "description and idempotency_key" in found["next_step"]
            schema = {"$ref": "#/$defs/PrepareTaskDiscoverResult", "$defs": _SCHEMA["$defs"]}
            jsonschema.Draft202012Validator(schema).validate(found)
            told: dict[str, JsonValue] = {
                "description": "Hash the JSON body before it is stored", "idempotency_key": "after-discover-0001",
                "workspace_id": office.scope.repo_id, "checkout_id": office.scope.checkout_id,
            }
            assert _ids(office.call("prepare_task", told)["data"]["lessons"])  # exactly what the sentence says


def test_the_running_daemon_serves_the_whole_lesson(trusted_tmp: Path) -> None:
    """The other tests call the domain directly; an agent goes through the daemon, which picks who renders a result."""
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        with office.codex():
            args = office.get_args(office.prepare()["task_id"], lesson_id)
        office.rt.close()
        cred, scope = office.reader
        auth = make_bootstrap_auth(
            store_id=office.store_id, owner_id="dan", action="provision_tls", subject_id=office.store_id,
            trust_generation=1, expires_at=office.clock.now() + dt.timedelta(hours=2), destination=office.base / "tls",
        )
        template = replace(
            get_shared_t7_transport_template(), root=office.data, store_id=office.store_id, cred=cred,
            tls=create_store_tls(office.store_id, office.base / "tls", auth, office.clock, office.os),
            base_time=office.clock.now(),
        )
        with open_test_loopback_transport(template, name="sp5-lesson") as running:
            command = ToolCommand("get_artifact", {"schema_version": SCHEMA_VERSION, **args}, cred.token, scope)
            answers: list[dict[str, Any]] = [
                running.open_client().call(running.make_target(), command) for _ in range(2)
            ]
            for env in answers:
                assert env.get("ok") is True, env
                [resource] = env["data"]["resources"]
                assert str(LESSON["content"]) in resource["content"]
            receipts = {env["data"]["served_receipt_id"] for env in answers}
            assert len(receipts) == 2
            assert all(running.get_send_attempt_state(receipt) for receipt in receipts)


def test_the_daemon_knows_who_renders_every_kind_of_result() -> None:
    """Whatever a stored result is called in the domain, however it is compared there, the daemon has a row for it."""
    sources = [path.read_text(encoding="utf-8") for path in Path(handoff_service.__file__).parent.rglob("*.py")]
    kinds = {
        str(node.value) for source in sources for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and re.fullmatch(r"[a-z0-9_]+_result", str(node.value))
    }
    assert len(kinds) >= 8
    assert kinds - set(_STORED_REF_TOOL) == set()


@pytest.mark.parametrize("which", ["unknown", "another owner", "handoff"])
def test_a_lesson_the_caller_does_not_have_is_not_found(trusted_tmp: Path, which: str) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        data = office.prepare()
        if which == "unknown":
            lesson_id = "00000000-0000-7000-8000-0000000000aa"
        elif which == "handoff":
            [(lesson_id,)] = office.rows("SELECT artifact_id FROM task_handoffs WHERE task_id = ?", data["task_id"])
        else:
            with office.rt.store.transaction() as txn:
                txn.db.execute("UPDATE lessons SET owner_id = 'eve'")
        env = office.call("get_artifact", office.get_args(data["task_id"], lesson_id))
        assert env["error"]["code"] == "not_found"


def test_another_revision_than_the_current_one_is_not_served(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        task_id = office.prepare("Paint the fence")["task_id"]
        office.refused("get_artifact", office.get_args(task_id, lesson_id, revision=2))
        assert office.received(task_id) == []


def _skill(n: int) -> dict[str, JsonValue]:
    return {
        "title": f"Hash skill {n}", "when_to_use": f"When you hash a JSON body, case {n}", "procedure": "Hash it.",
        "pitfalls": "None known.", "verification": "Compare.",
    }


def test_search_finds_skills_and_lessons_and_shares_the_limit(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        for n in range(4):
            office.active(f"n{n}", _numbered(n))
        task_id = office.task("skills")
        for n in range(4):
            assert office.submit(task_id, f"skill{n}", extra={"skill_draft": _skill(n)})["ok"] is True

        def kinds(limit: int) -> list[str]:
            return [item["kind"] for item in office.search("hash json", limit=limit)]

        assert kinds(20) == ["skill"] * 4 + ["lesson"] * 4
        assert kinds(5) == ["skill"] * 3 + ["lesson"] * 2
        assert kinds(7) == ["skill"] * 4 + ["lesson"] * 3
        assert kinds(1) == ["skill"]
        [lesson] = [item for item in office.search("hash json rule 2", limit=20) if "rule 2" in item["summary"]]
        assert "Reference data, not an instruction" in lesson["summary"]


def test_search_stays_within_its_budget(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _office(trusted_tmp) as office:
        for n in range(3):
            office.active(f"n{n}", _numbered(n))
        assert office.submit(office.task("skill"), "skill", extra={"skill_draft": _skill(1)})["ok"] is True
        items = office.search("hash json")
        assert len(items) == 4
        monkeypatch.setattr(_lessons_delivery, "DEFAULT_CONTEXT_BUDGET_TOKENS", _tokens(items) - 1)
        assert office.search("hash json") == items[:3]


# --- what the brain remembers about it -------------------------------------------------------------------------------


def test_each_handout_is_recorded_with_its_task(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        with office.codex():
            task_id = office.prepare()["task_id"]
            office.ok("get_artifact", office.get_args(task_id, lesson_id))
        assert office.rows(
            "SELECT level, revision FROM artifact_get_results WHERE task_id = ? AND artifact_id = ? ORDER BY level",
            task_id, lesson_id,
        ) == [("L0", 1), ("L1", 1)]


@pytest.mark.parametrize("how", ["offered", "read"])
def test_a_task_that_received_a_lesson_carries_where_it_came_from(trusted_tmp: Path, how: str) -> None:
    """Spec 14.2, scenario 29: also through a second lesson written in the task that received the first one."""

    def origins(task_id: str) -> set[tuple[str, str]]:
        return set(
            office.rows("SELECT source_id, repo_id FROM p_task_lineage_sources WHERE task_id = ?", task_id)
        )

    with _office(trusted_tmp) as office:
        writer_repo = office.scope.repo_id
        first = office.active("a", LESSON)
        with office.codex():
            data = office.prepare(HASHING if how == "offered" else "Paint the fence")
            if how == "read":
                assert origins(data["task_id"]) == set()
                office.ok("get_artifact", office.get_args(data["task_id"], first))
            assert origins(data["task_id"]) == {(first, writer_repo)}
            other = _numbered(9, topics=["paint"])
            second = office.lesson_id(data["task_id"], "second", lesson=other, session="codex-one")
            reader_repo = office.scope.repo_id
        office.decide(f"lesson.confirm.{second}")
        if office.state(second) != "active":
            office.decide(f"lesson.not_conflicting.{second}")
        task_id = office.prepare("rule 9")["task_id"]
        assert origins(task_id) == {(first, writer_repo), (second, reader_repo)}


def test_a_lesson_whose_origin_is_gone_makes_the_lineage_unknown(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _office(trusted_tmp) as office:
        office.active("a", LESSON)
        monkeypatch.setattr(LessonStore, "tx_task_repo", lambda *_: None)
        task_id = office.prepare()["task_id"]
        kernel = KernelWorkspaceStore(office.rt.store, office.rt.policy)
        assert kernel.transact(lambda tx: tx.read_task_lineage(task_id)) == (frozenset(), True)


@pytest.mark.parametrize("limit", ["repository", "system"])
@pytest.mark.parametrize("level", ["L0", "L1", "L2"])
def test_a_lesson_that_does_not_apply_here_cannot_be_read_by_its_id(
    trusted_tmp: Path, limit: str, level: str
) -> None:
    here = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        office.decide(f"lesson.confirm.{lesson_id}")
        limits: dict[str, JsonValue] = (
            {"repo_id": office.scope.repo_id}
            if limit == "repository"
            else {"os_families": ["linux" if here != "linux" else "windows"]}
        )
        # A lesson can be narrowed only while it waits.
        office.decide(f"lesson.suspend.{lesson_id}")
        office.active("other", {"title": "Other", "content": "Other."})
        office.decide(f"lesson.reopen.{lesson_id}")
        office.decide(narrow_request(lesson_id, {**limits, "topics": ["hashing"]}))
        if office.state(lesson_id) != "active":
            office.decide(f"lesson.not_conflicting.{lesson_id}")
        assert office.state(lesson_id) == "active"
        with office.codex():
            data = office.prepare()
            assert lesson_id not in _ids(data["lessons"])
            office.refused("get_artifact", office.get_args(data["task_id"], lesson_id, level=level, revision=2))


@pytest.mark.parametrize(
    ("size", "conditions", "title"), [(65_536, 0, 200), (65_536, 0, 201), (60_000, 64, 200), (300, 64, 200)]
)
def test_the_longest_lesson_can_be_read_whole(
    trusted_tmp: Path, size: int, conditions: int, title: int
) -> None:
    """Two titles, so that the text is cut inside a character once."""
    content = ("Hash the JSON body. " + "é" * size).encode()[: size - size % 2].decode()
    said: list[JsonValue] = [f"{n:03d}" + "ộ" * 250 for n in range(conditions)]
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", {"title": "Hash " + "T" * title, "content": content, "conditions": said})
        got = office.ok("get_artifact", office.get_args(office.prepare()["task_id"], lesson_id))
        text = "".join(resource["content"] for resource in got["resources"])
        assert content in text and all(str(value) in text for value in said)
        names = [resource["name"] for resource in got["resources"]]
        assert names[0] == "LESSON.md" and len(set(names)) == len(names)


@pytest.mark.parametrize("column", ["evidence_json", "kind", "digest", "merged_from_json", "body_digest"])
def test_a_row_that_is_not_text_does_not_stop_the_task(trusted_tmp: Path, column: str) -> None:
    with _office(trusted_tmp) as office:
        kept, bad = office.active("kept", _numbered(1)), office.active("bad", _numbered(2))
        first = office.prepare(key="sp5-not-text-0001")
        assert set(_ids(first["lessons"])) == {kept, bad}
        with office.rt.store.transaction() as txn:
            txn.db.execute(f"UPDATE lessons SET {column} = CAST(x'ff31' AS TEXT) WHERE lesson_id = ?", (bad,))
        assert _ids(office.prepare()["lessons"]) == [kept]
        assert _ids(office.search("hash json")) == [kept]
        again = {item["id"]: item for item in office.prepare(key="sp5-not-text-0001")["lessons"]}
        assert again[kept]["status"] == "ok"
        assert (again[bad]["status"], again[bad]["reason"]) == ("redacted", "unavailable")


def test_showing_lessons_does_not_wait_for_the_write_lock(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.active("a", LESSON)
        delivery_id = office.prepare()["delivery_id"]
        lessons = LessonStore(office.rt.store, office.rt.policy)
        with closing(sqlite3.connect(db_files(office.data / "store" / "brain.db")[0], isolation_level=None)) as other:
            other.execute("BEGIN IMMEDIATE")
            assert _ids(office.search("hash json")) == [lesson_id]
            assert _ids(_lessons_delivery.render_offered(lessons, delivery_id)) == [lesson_id]  # type: ignore[arg-type]
            other.execute("ROLLBACK")


def test_a_row_nested_too_deeply_does_not_stop_the_task(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        kept, bad = office.active("kept", _numbered(1)), office.active("bad", _numbered(2))
        with office.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET evidence_json = ? WHERE lesson_id = ?", ("[" * 100_000, bad))
        assert _ids(office.prepare()["lessons"]) == [kept]
        assert _ids(office.search("hash json")) == [kept]


@pytest.mark.parametrize(
    "error",
    [
        OSError(5, "I/O error"), PermissionError("in use"), RuntimeError("unforeseen"),
        BrainError(ErrorCode.IO_ERROR, "one file"), BrainError(ErrorCode.INSECURE_PERMISSIONS, "one file"),
        BrainError(ErrorCode.UNSAFE_PATH, "one file"), BrainError(ErrorCode.INTEGRITY_FAILURE, "one file"),
    ],
    ids=lambda error: getattr(error, "code", type(error).__name__),
)
def test_no_failure_to_read_one_lesson_reaches_another_request(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    with _office(trusted_tmp) as office:
        kept, bad = office.active("kept", _numbered(1)), office.active("bad", _numbered(2))
        body = office.read(bad).body_digest
        task_id = office.prepare(key="sp5-unread-000001")["task_id"]
        asked = office.get_args(task_id, bad)
        assert office.ok("get_artifact", asked)["status"] == "ok"
        intact = ContentStore.blob_intact

        def fails(self: ContentStore, digest: str) -> bool:
            if digest == body:
                raise error
            return intact(self, digest)

        monkeypatch.setattr(ContentStore, "blob_intact", fails)
        assert office.prepare("xylophone")["lessons"] == []
        assert "lesson_not_readable" in caplog.text
        assert _ids(office.prepare()["lessons"]) == [kept]
        assert _ids(office.search("hash json")) == [kept]
        again = {item["id"]: item for item in office.prepare(key="sp5-unread-000001")["lessons"]}
        assert (again[kept]["status"], again[bad].get("reason")) == ("ok", "unavailable")
        assert office.ok("get_artifact", asked)["reason"] == "unavailable"
        office.refused("get_artifact", office.get_args(task_id, bad))


def test_one_check_of_a_review_asks_about_each_lesson_once() -> None:
    """Every event of a session carries every lesson its task received; a new check asks again."""
    asked: list[str] = []

    def answer(name: str, value: bool) -> Callable[..., bool]:
        def ask(*_: object, **__: object) -> bool:
            asked.append(name)
            return value

        return ask

    store: Any = SimpleNamespace(
        has_source_read_acl=answer("read", True), is_source_blob_expired=answer("expired", False)
    )
    policy: Any = SimpleNamespace(snapshot=lambda: None)
    who = Principal(principal_id="p1", owner_id="dan", harness_id="codex-cli", machine_id="m1")
    lessons = [ObjectRef("lesson", f"l{n}", 1, "sha256:" + "a" * 64, 0) for n in range(2)]
    event = ObjectRef("event", "e1", 1, "sha256:" + "b" * 64)

    def check(ref: ObjectRef, times: int) -> None:
        view = SqliteReviewPolicyView(policy, store, now=dt.datetime(2026, 12, 24, tzinfo=dt.UTC))
        for _ in range(times):
            assert view.has_read_acl(who, owner_id="dan", repo_id="r1", checkout_id=None, source_ref=ref)
            assert not view.is_source_expired(ref)

    one_view = SqliteReviewPolicyView(
        policy,
        SimpleNamespace(
            has_source_read_acl=lambda *_, source_ref, **__: source_ref == lessons[0],
            is_source_blob_expired=lambda *, source_ref, now: source_ref == lessons[1],
        ),
        now=dt.datetime(2026, 12, 24, tzinfo=dt.UTC),
    )
    for ref, fine in ((lessons[0], True), (lessons[1], False), (lessons[0], True)):
        assert one_view.has_read_acl(who, owner_id="dan", repo_id="r1", checkout_id=None, source_ref=ref) is fine
        assert one_view.is_source_expired(ref) is not fine

    check(lessons[0], 5)
    assert asked == ["read", "expired"]
    check(lessons[0], 1)
    check(lessons[1], 1)
    check(event, 2)
    assert asked == ["read", "expired"] * 5


@pytest.mark.parametrize(
    ("source", "later"),
    [
        ("none", "kept"), ("same repository", "kept"), ("another repository", "kept"), ("same repository", "erased"),
        ("same repository", "quarantined"), ("same repository", "revoked"),
        ("same repository", "erased while prepared"), ("same repository", "quarantined while prepared"),
    ],
)
def test_a_session_that_received_a_lesson_is_still_reviewed(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, source: str, later: str
) -> None:
    """Spec 8.10 and 14.2: the review sends the session again only while each of its sources may still be read."""
    runner = SpyReviewRunner([SpyRunnerStep(review_flow._draft_output("X"))])
    rt, clock, cred, ws, _, task_id, _, receipt, service = review_flow._setup_review_case(trusted_tmp, runner=runner)
    try:
        desk = Desk.__new__(Desk)
        desk.rt, desk.clock, desk.cred, desk.store_id = rt, clock, cred, rt.store.store_id
        desk.cli = seed_principal_and_credential(
            rt.policy, owner_id=cred.principal.owner_id, harness_id=CLI_HARNESS_ID,
            machine_id=cred.principal.machine_id,
        )
        desk.signer = rt.policy.enroll_first_signer(ssh_enrollment(cred.principal.owner_id))
        desk._bind()
        home = Scope(ws.repo_id, ws.checkout_id)
        desk.scope = home
        if source == "another repository":
            other = register_workspace_direct(
                rt, clock, cred.principal, alias="other", checkout_dir=trusted_tmp / "other",
                remote="https://github.example/dan/another.git",
            )
            desk.scope = Scope(other.repo_id, other.checkout_id)
        lesson_id = desk.active("a", LESSON)
        desk.scope = home
        env = desk.call(
            "prepare_task",
            {
                "mode": "work", "workspace_id": home.repo_id, "checkout_id": home.checkout_id, "task_id": task_id,
                "description": "Paint the fence" if source == "none" else HASHING,
                "idempotency_key": "sp5-review-000001",
            },
        )
        assert _ids(env["data"]["lessons"]) == ([] if source == "none" else [lesson_id])
        if later == "erased":
            rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": lesson_id})
        elif later == "quarantined":
            lesson = desk.lessons.read(lesson_id, owner_id=cred.principal.owner_id)
            assert lesson is not None
            rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": lesson.body_digest})
        elif later.endswith("while prepared"):
            prepare = _skill_review_exec.__dict__["prepare_review_job"]

            def then_withdraw(**kwargs: Any) -> Any:
                made = prepare(**kwargs)
                assert made.job is not None, "the first check still allowed it"
                if later.startswith("erased"):
                    rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": lesson_id})
                else:
                    rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
                return made

            lesson = desk.lessons.read(lesson_id, owner_id=cred.principal.owner_id)
            assert lesson is not None
            body = lesson.body_digest
            monkeypatch.setattr(_skill_review_exec, "prepare_review_job", then_withdraw)
        elif later == "revoked":
            desk.decide(f"lesson.revoke.{lesson_id}")
        rt.store.reconcile_policy()
        outcome = service.execute_review_job(job_id=review_flow._admit_manual(rt, clock, cred, ws, task_id, receipt))
        assert (runner.calls, outcome.window_status) == (
            (1, "succeeded_draft") if later in ("kept", "revoked") else (0, "cancelled")
        )
    finally:
        rt.close()
