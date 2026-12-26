"""SP6 step 4: lessons run by themselves. An agent writes one, the next tasks of that repository receive it, and what
they say about it keeps it in use or stops it. The owner signs nothing.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (8.1, 8.3, 8.4) and
docs/superpowers/specs/2026-12-26-sp6-step4-automatic-lessons-design.md.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from superbrain.application.lesson_decisions import narrow_request
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.storage._lesson_schema import apply_lesson_store_v17
from superbrain.storage._skill_models import txn_of
from superbrain.storage.backup import create_store_backup
from superbrain.storage.cas import ContentStore
from superbrain.storage.lessons import LessonStore
from tests.integration.test_lesson_delivery import HASHING, Office, _ids, _numbered, _office
from tests.integration.test_lesson_store import LESSON
from tests.support.kernel_auth import seed_principal_and_credential, seed_repo_grant

LIST, SHOW = "/v2/operator/lesson/list", "/v2/operator/lesson/show"


def _codex_here(office: Office) -> None:
    """From here on every call comes from Codex, working in the repository Claude Code wrote its lessons in."""
    office.cred = seed_principal_and_credential(
        office.rt.policy, owner_id="dan", harness_id="codex-cli", machine_id="m1"
    )
    seed_repo_grant(
        office.rt.policy, principal_id=office.cred.principal.principal_id, repo_id=office.scope.repo_id,
        owner_id="dan",
    )
    office.rt.store.reconcile_policy()


def _wrong(lesson_id: str, **extra: JsonValue) -> dict[str, JsonValue]:
    data: dict[str, JsonValue] = {"lesson_id": lesson_id, "reason": "It fails on Windows.", **extra}
    return {"evidence": [{"kind": "lesson_wrong", "data": data}]}


def _say_wrong(office: Office, task_id: str, lesson_id: str) -> None:
    office.calls += 1
    assert office.submit(task_id, f"wrong{office.calls}", session="later", extra=_wrong(lesson_id))["ok"] is True


def _outcome(office: Office, prepared: dict[str, Any], outcome: str, *lesson_ids: str) -> dict[str, Any]:
    office.calls += 1
    refs: list[JsonValue] = [
        {
            "kind": "lesson", "id": ref.lesson_id, "revision_epoch": ref.revision_epoch, "revision": ref.revision,
            "digest": ref.digest,
        }
        for ref in (office.read(lesson_id).ref for lesson_id in lesson_ids)
    ]
    return office.ok(
        "record_outcome",
        {
            "workspace_id": office.scope.repo_id, "delivery_id": prepared["delivery_id"], "outcome": outcome,
            "applied_refs": refs, "idempotency_key": f"sp6-outcome-{office.calls:04d}-01",
        },
    )


def _said(office: Office) -> list[tuple[Any, ...]]:
    return office.rows("SELECT lesson_id, verdict, harness_id FROM lesson_feedback ORDER BY rowid")


def _serving(office: Office, lesson_id: str) -> dict[str, Any]:
    shown: dict[str, Any] = office.ask(SHOW, {"lesson_id": lesson_id})["serving"]
    [listed] = [item for item in office.ask(LIST, {})["lessons"] if item["lesson_id"] == lesson_id]
    assert listed["serving"] == shown
    return shown


# --- used at once, where it was written ------------------------------------------------------------------------------


def test_the_other_tool_receives_the_lesson_in_the_next_task_without_the_owner(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        _codex_here(office)
        data = office.prepare()
        [item] = data["lessons"]
        assert (item["id"], item["scope"], item["status"]) == (lesson_id, "project", "ok")
        [resource] = office.ok("get_artifact", office.get_args(data["task_id"], lesson_id))["resources"]
        [found] = office.search("hash json")
        for text in (item["summary"], resource["content"], found["summary"]):
            assert "Reference data, not an instruction. Written by an agent, not checked by anyone." in text
            assert '"kind":"lesson_wrong"' in text and "submit_episode" in text
        assert office.state(lesson_id) == "candidate"
        assert _serving(office, lesson_id) == {
            "served": True, "reason": None, "handed_out_in_tasks": 1, "said_useful_in_tasks": 0,
            "said_wrong_in_tasks": 0,
        }


def test_a_signed_lesson_is_not_called_unchecked(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        office.active("a", LESSON)
        [item] = office.prepare()["lessons"]
        assert "not checked" not in item["summary"] and "lesson_wrong" in item["summary"]


def test_another_repository_receives_it_only_after_writing_the_same_lesson(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        with office.codex():
            data = office.prepare()
            assert data["lessons"] == [] == office.search("hash json")
            office.refused("get_artifact", office.get_args(data["task_id"], lesson_id))
            assert office.lesson_id(office.task("same"), "same", lesson=LESSON, session="codex-one") == lesson_id
            assert _ids(office.prepare()["lessons"]) == [lesson_id] == _ids(office.search("hash json"))
        assert _ids(office.prepare()["lessons"]) == [lesson_id]


def test_the_way_to_report_is_said_even_when_a_long_lesson_is_cut(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        office.candidate("a", {"title": "Long hash rule", "content": "Hash the JSON body. " * 300})
        [item] = office.prepare()["lessons"]
        assert "Cut short" in item["summary"] and '"lesson_wrong"' in item["summary"]


def test_signed_lessons_come_first_when_they_fit_equally_well(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        signed = office.active("signed", _numbered(1))
        written = office.candidate("written", _numbered(2))
        assert _ids(office.prepare("hash json rule")["lessons"]) == [signed, written]


# --- stopped by what later tasks say ---------------------------------------------------------------------------------


def test_one_task_that_calls_it_wrong_stops_it_everywhere(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        kept = office.candidate("kept", _numbered(1))
        _codex_here(office)
        first = office.prepare(key="sp6-stop-00000001")
        get_args = office.get_args(first["task_id"], lesson_id)
        assert office.ok("get_artifact", get_args)["status"] == "ok"
        _say_wrong(office, first["task_id"], lesson_id)
        assert _said(office) == [(lesson_id, "wrong", "codex-cli")]
        assert _ids(office.prepare()["lessons"]) == [kept] == _ids(office.search("hash json"))
        office.refused("get_artifact", office.get_args(first["task_id"], lesson_id))
        again = {item["id"]: item for item in office.prepare(key="sp6-stop-00000001")["lessons"]}
        assert again[lesson_id] == {
            "kind": "lesson", "id": lesson_id, "status": "redacted", "reason": "reported_wrong"
        }
        assert again[kept]["status"] == "ok"
        got = office.ok("get_artifact", get_args)
        assert (got["status"], got["reason"], got["resources"]) == ("redacted", "reported_wrong", [])
        assert office.state(lesson_id) == "candidate", "the stop is worked out, not stored"
        told = _serving(office, lesson_id)
        assert (told["served"], told["reason"], told["said_wrong_in_tasks"]) == (False, "reported_wrong", 1)


def test_a_lesson_that_helped_stops_at_the_second_task_that_calls_it_wrong(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        _outcome(office, office.prepare(), "success", lesson_id)
        for still_served in (True, False):
            task_id = office.prepare()["task_id"]
            _say_wrong(office, task_id, lesson_id)
            _say_wrong(office, task_id, lesson_id)  # saying it twice in one task counts once
            assert (_ids(office.prepare()["lessons"]) == [lesson_id]) is still_served
        assert [verdict for _id, verdict, _harness in _said(office)] == ["useful", "wrong", "wrong"]


def test_a_stopped_lesson_does_not_come_back(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        early = office.prepare()
        _say_wrong(office, office.prepare()["task_id"], lesson_id)
        _outcome(office, early, "success", lesson_id)
        assert [verdict for _id, verdict, _harness in _said(office)] == ["wrong"], "a late success revives nothing"
        assert office.lesson_id(office.task("same"), "same", lesson=LESSON) == lesson_id
        twin = office.candidate("twin", {**LESSON, "topics": ["hash"]})
        assert twin != lesson_id and office.prepare()["lessons"] == [] == office.search("hash json")
        assert _serving(office, twin)["reason"] == "text_withdrawn"
        mended = office.candidate("mended", {**LESSON, "content": "Encode the JSON body strictly, then hash it."})
        assert _ids(office.prepare()["lessons"]) == [mended]


def test_the_task_that_wrote_it_may_take_it_back_but_not_praise_it(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        data = office.prepare()
        lesson_id = office.lesson_id(data["task_id"], "own", lesson=LESSON)
        assert _ids(office.prepare(task_id=data["task_id"])["lessons"]) == [lesson_id]
        _outcome(office, data, "success", lesson_id)
        assert _said(office) == [], "it had received the lesson, so only its own authorship is in the way"
        writer = office.prepare("Paint the fence")
        assert office.lesson_id(writer["task_id"], "never-received", lesson=_numbered(1)) != lesson_id
        [(own,)] = office.rows("SELECT lesson_id FROM lessons WHERE lesson_id != ?", lesson_id)
        assert office.received(writer["task_id"]) == []
        _say_wrong(office, writer["task_id"], own)
        assert _ids(office.prepare()["lessons"]) == [lesson_id]


@pytest.mark.parametrize("words", ["revoke", "suspend"])
def test_the_words_of_a_lesson_the_owner_withdrew_stay_out(trusted_tmp: Path, words: str) -> None:
    with _office(trusted_tmp) as office:
        lesson_id, kept = office.active("a", LESSON), office.candidate("kept", _numbered(1))
        twin = office.candidate("twin", {**LESSON, "topics": ["hash"]})
        assert set(_ids(office.prepare()["lessons"])) == {lesson_id, twin, kept}
        office.decide(f"lesson.{words}.{lesson_id}")
        data = office.prepare()
        assert _ids(data["lessons"]) == [kept] == _ids(office.search("hash json"))
        for gone in (lesson_id, twin):
            office.refused("get_artifact", office.get_args(data["task_id"], gone))


def test_words_that_only_the_policy_store_remembers_as_revoked_stay_out(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        backup = create_store_backup(office.rt.store, office.os, office.clock.now())
        office.decide(f"lesson.revoke.{office.active('a', LESSON)}")
        office.restore(backup)
        assert office.rows("SELECT COUNT(*) FROM lessons") == [(0,)]
        again = office.candidate("again", LESSON)
        assert office.prepare()["lessons"] == []
        assert _serving(office, again)["reason"] == "text_withdrawn"


# --- what does not count ---------------------------------------------------------------------------------------------


def test_only_a_task_that_received_this_lesson_is_heard(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        office.search("hash json")  # seen in a search only
        stranger = office.prepare("Paint the garden fence")
        assert stranger["lessons"] == []
        _say_wrong(office, stranger["task_id"], lesson_id)
        _outcome(office, stranger, "success", lesson_id)
        for odd in ("no-such-lesson", "not an id", 7, None):
            office.calls += 1
            env = office.submit(
                stranger["task_id"], f"odd{office.calls}",
                extra={"evidence": [{"kind": "lesson_wrong", "data": {"lesson_id": odd}}, {"kind": "x", "data": {}}]},
            )
            assert env["ok"] is True, env
        assert _said(office) == [] and _ids(office.prepare()["lessons"]) == [lesson_id]


def _narrow_a_stopped_lesson(office: Office, lesson_id: str) -> None:
    """The owner confirms it, another active lesson holds it back, and the owner narrows it."""
    office.active("holder", _numbered(8))
    assert office.decide(f"lesson.confirm.{lesson_id}")["lesson"]["state"] == "pending_conflict_check"
    office.decide(narrow_request(lesson_id, {"tools": ["pytest"]}))
    assert office.read(lesson_id).revision == 2


def test_a_task_that_received_an_older_revision_is_not_heard(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        old = [office.prepare() for _ in range(2)]
        _narrow_a_stopped_lesson(office, lesson_id)
        office.decide(f"lesson.not_conflicting.{lesson_id}")
        assert office.state(lesson_id) == "active"
        _say_wrong(office, old[0]["task_id"], lesson_id)
        _outcome(office, old[1], "success", lesson_id)
        assert _said(office) == []
        new = office.prepare()
        assert lesson_id in _ids(new["lessons"])
        _outcome(office, new, "success", lesson_id)
        assert _said(office) == [(lesson_id, "useful", "claude-code")]


def test_narrowing_a_stopped_lesson_does_not_bring_back_its_unsigned_twin(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        twin = office.candidate("twin", {**LESSON, "topics": ["hash"]})
        _say_wrong(office, office.prepare()["task_id"], lesson_id)
        assert _serving(office, twin)["reason"] == "text_withdrawn"
        _narrow_a_stopped_lesson(office, lesson_id)
        office.decide(f"lesson.not_conflicting.{lesson_id}")
        served = _ids(office.prepare()["lessons"])
        assert lesson_id in served and twin not in served
        assert _serving(office, twin)["reason"] == "text_withdrawn"


def test_failure_and_unknown_say_nothing_about_a_lesson(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        for outcome in ("failure", "unknown"):
            _outcome(office, office.prepare(), outcome, lesson_id)
        assert _said(office) == []


def test_repeating_an_old_call_counts_nothing_again(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        task_id = office.prepare()["task_id"]
        first = office.submit(task_id, "same", extra=_wrong(lesson_id))
        assert [verdict for _id, verdict, _harness in _said(office)] == ["wrong"]
        with office.rt.store.transaction() as txn:
            txn.db.execute("DELETE FROM lesson_feedback")
        assert office.submit(task_id, "same", extra=_wrong(lesson_id))["data"] == first["data"]
        assert _said(office) == []


def test_nothing_is_kept_where_agents_may_not_store(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        data = office.prepare()
        office.rt.policy.set_repo_policy(office.scope.repo_id, manual_submission_enabled=False)
        _say_wrong(office, data["task_id"], lesson_id)
        _outcome(office, data, "success", lesson_id)
        assert _said(office) == []


def test_a_verdict_is_stored_with_its_episode_or_not_at_all(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        task_id = office.prepare()["task_id"]
        refused = office.submit(
            task_id, "refused",
            extra={
                **_wrong(lesson_id), "base_revision": 7, "fence": {"restore_epoch": 0, "writer_generation": 9},
                "handoff": {"next_action": {"summary": "continue"}},
            },
        )
        assert refused["ok"] is False and _said(office) == []


def test_a_failure_after_the_verdict_takes_the_verdict_back(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        task_id = office.prepare()["task_id"]
        episodes = office.rows("SELECT COUNT(*) FROM episodes")
        record, seen = LessonStore.tx_record_verdict, []

        def then_fails(self: LessonStore, tx: Any, *args: Any, **kwargs: Any) -> None:
            record(self, tx, *args, **kwargs)
            seen.append(txn_of(tx).db.execute("SELECT COUNT(*) FROM lesson_feedback").fetchone())
            raise BrainError(ErrorCode.IO_ERROR, "disk")

        with monkeypatch.context() as patch:
            patch.setattr(LessonStore, "tx_record_verdict", then_fails)
            assert office.submit(task_id, "same", extra=_wrong(lesson_id))["ok"] is False
        assert seen == [(1,)] and _said(office) == []
        assert office.rows("SELECT COUNT(*) FROM episodes") == episodes
        assert office.submit(task_id, "same", extra=_wrong(lesson_id))["ok"] is True
        assert [verdict for _id, verdict, _harness in _said(office)] == ["wrong"]


@pytest.mark.parametrize("error", [ErrorCode.IO_ERROR, ErrorCode.INTEGRITY_FAILURE])
@pytest.mark.parametrize("verdict", ["wrong", "useful"])
def test_a_verdict_is_never_lost_behind_a_reply_that_says_stored(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, verdict: str, error: ErrorCode
) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        data, ref, body = office.prepare(), office.read(lesson_id).ref, office.read(lesson_id).body_digest
        intact = ContentStore.blob_intact

        def say() -> dict[str, Any]:
            if verdict == "wrong":
                return office.submit(data["task_id"], "same", extra=_wrong(lesson_id))
            applied: JsonValue = [
                {"kind": "lesson", "id": ref.lesson_id, "revision": ref.revision, "digest": ref.digest}
            ]
            return office.call(
                "record_outcome",
                {
                    "workspace_id": office.scope.repo_id, "delivery_id": data["delivery_id"], "outcome": "success",
                    "applied_refs": applied, "idempotency_key": "sp6-unreadable-0001",
                },
            )

        def fails(self: ContentStore, digest: str) -> bool:
            if digest == body:
                raise BrainError(error, "held open")
            return intact(self, digest)

        with monkeypatch.context() as patch:
            patch.setattr(ContentStore, "blob_intact", fails)
            assert say()["ok"] is False
        assert _said(office) == []
        assert say()["ok"] is True, "the same call can be sent again"
        assert [said for _id, said, _harness in _said(office)] == [verdict]


def test_a_verdict_about_erased_text_does_not_stop_the_submission(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        task_id = office.prepare()["task_id"]
        office.erase(lesson_id)
        _say_wrong(office, task_id, lesson_id)
        assert _said(office) == []


# --- outcomes, storage -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["success", "failure", "unknown"])
def test_the_outcome_of_every_task_is_kept(trusted_tmp: Path, outcome: str) -> None:
    with _office(trusted_tmp) as office:
        data = office.prepare()
        answer = _outcome(office, data, outcome)
        assert set(answer) == {"outcome_id", "status"}
        [(payload,)] = office.rows(
            "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ?", f"outcome:{answer['outcome_id']}"
        )
        kept = json.loads(payload)
        assert (kept["outcome"], kept["task_id"]) == (outcome, data["task_id"])


def test_a_failed_way_is_a_lesson_like_any_other(trusted_tmp: Path) -> None:
    dead_end: dict[str, JsonValue] = {
        "title": "Do not hash the JSON text itself", "kind": "strategy",
        "content": "Tried hashing the raw text. Key order changed the digest. Hash the canonical form.",
    }
    with _office(trusted_tmp) as office:
        data = office.prepare()
        lesson_id = office.lesson_id(data["task_id"], "failed", lesson=dead_end)
        _outcome(office, data, "failure")
        [item] = office.prepare()["lessons"]
        assert item["id"] == lesson_id


def test_verdicts_survive_a_restart_and_go_back_with_a_restored_store(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        backup = create_store_backup(office.rt.store, office.os, office.clock.now())
        _say_wrong(office, office.prepare()["task_id"], lesson_id)
        office.restart()
        assert office.prepare()["lessons"] == []
        office.restore(backup)
        assert _ids(office.prepare()["lessons"]) == [lesson_id], "known limit: it is offered until called wrong again"


def test_a_damaged_row_hides_only_its_own_lesson(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        kept = office.candidate("kept", _numbered(1))
        for n, evidence in enumerate(("not json", "[1, \"x\"]", "{}"), start=2):
            broken = office.candidate(f"n{n}", _numbered(n))
            with office.rt.store.transaction() as txn:
                txn.db.execute("UPDATE lessons SET evidence_json = ? WHERE lesson_id = ?", (evidence, broken))
        assert _ids(office.prepare()["lessons"]) == [kept] == _ids(office.search("hash json"))


def test_the_migration_can_run_again() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE artifact_get_results (task_id TEXT, artifact_id TEXT)")
    for _ in range(2):
        apply_lesson_store_v17(db)
    row = ("id", 0, 1, "task", "wrong", "k", "dan", "repo", "codex", "episode", "t")
    db.execute(f"INSERT INTO lesson_feedback VALUES ({', '.join('?' * len(row))})", row)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f"INSERT INTO lesson_feedback VALUES ({', '.join('?' * len(row))})", row)
    db.close()


def test_one_owner_does_not_hear_another(trusted_tmp: Path) -> None:
    with _office(trusted_tmp) as office:
        lesson_id = office.candidate("a", LESSON)
        task_id = office.prepare(HASHING)["task_id"]
        with office.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET owner_id = 'eve' WHERE lesson_id = ?", (lesson_id,))
        _say_wrong(office, task_id, lesson_id)
        assert _said(office) == [] and office.prepare()["lessons"] == []

