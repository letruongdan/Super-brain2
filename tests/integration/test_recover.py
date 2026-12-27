"""F108: after a restore that lost the policy store, the owner sees everything and unlocks it with one signature.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (5.7, 8.3, 8.7) and
docs/superpowers/specs/2026-12-26-sp6-step6-public-bundle-design.md (part A).
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application import recovery
from superbrain.application.approvals import OperatorService
from superbrain.cli.main import _parse_cli_args
from superbrain.composition import recover_entry
from superbrain.composition._doctor_bootstrap import with_recovery_status
from superbrain.composition._lesson_wiring import build_recovery, build_skill_catalog
from superbrain.composition.skill_entry import SubjectBackend
from superbrain.core._json_parse import _validate_wire_structure
from superbrain.core._kernel_approval import ApprovalAction, RecoveryScope
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.lesson_store import LessonTally, ServingFacts
from superbrain.ports.policy import IntentKind
from superbrain.ports.recovery import KnownLesson, KnownSkill, LessonDisposition, LessonFate
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.cas import blob_path
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.recovery import read_recovery_lock
from superbrain.storage.restore import restore_policy
from superbrain.storage.sqlite import db_files
from tests.integration.test_connect_harness import _keypair, _run
from tests.integration.test_lesson_approvals import _Keygen
from tests.integration.test_skill_catalog import LIST as SKILLS
from tests.integration.test_skill_catalog import REMOVE, Desk, refused, skill
from tests.storage.conftest import maintenance_lease
from tests.support.inc2_cli import InstalledServeProcess
from tests.support.kernel_auth import seed_principal_and_credential

LIST, UNLOCK, STATUS = "/v2/operator/recover/list", "/v2/operator/recover", "/v2/operator/recover/status"
GOOD: dict[str, JsonValue] = {"title": "Encode before hashing", "content": "Encode strictly.", "conditions": []}
BAD: dict[str, JsonValue] = {"title": "Skip the encoder", "content": "Hash the raw text.", "conditions": []}


class LockedDesk(Desk):
    def _bind(self) -> None:
        super()._bind()
        self.operator = OperatorService(
            self.rt.policy, ssh_verifier=_Keygen, skill_catalog=build_skill_catalog(rt=self.rt, clock=self.clock),
            recovery=build_recovery(self.rt),
        )

    def ask(self, path: str, body: Mapping[str, JsonValue]) -> dict[str, Any]:
        """Says that nothing was ever published where that has to be said and the test is about something else."""
        if path == UNLOCK and "published" not in body and self.rt.policy.published_statement_needed():
            body = {**body, "published": []}
        return super().ask(path, body)

    def policy_backup(self) -> Path:
        return create_policy_backup(self.rt.policy, self.os, self.clock.now())

    def disaster(self, backup: Path) -> None:
        self.lose_policy("corrupt")
        self.restore_policy(backup, disaster=True)

    def rows_by_name(self, **body: JsonValue) -> dict[str, dict[str, Any]]:
        return {row["name"]: row for row in self.ask(LIST, body)["rows"]}

    def groups(self, **body: JsonValue) -> dict[str, str]:
        return {name: row["group"] for name, row in self.rows_by_name(**body).items()}

    def offered(self) -> set[str]:
        """The lessons that a search in their own repository finds."""
        env = self.call(
            "search_knowledge", {"workspace_id": self.scope.repo_id, "query": "encode hashing encoder raw text"}
        )
        assert env["ok"] is True, env
        found = {item["artifact_id"] for item in env["data"]["items"] if item["kind"] == "lesson"}
        return {str(self.read(lesson_id).title) for lesson_id in found}


@contextlib.contextmanager
def _desk(base: Path) -> Iterator[LockedDesk]:
    desk = LockedDesk(base)
    try:
        yield desk
    finally:
        if not desk.rt.store.closed:
            desk.rt.close()


def test_what_the_owner_confirms_is_used_again_and_what_the_owner_drops_is_not(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        assert desk.ask(LIST, {}) == {"locked": False}
        assert desk.ask(STATUS, {}) == {"locked": False}
        with refused(ErrorCode.REVISION_CONFLICT):  # nothing to unlock, so nothing to sign
            desk.ask(UNLOCK, {})
        desk.add(skill(), skill("draft-notes"))
        task = desk.task("one")
        good, bad = desk.lesson_id(task, "good", lesson=GOOD), desk.lesson_id(task, "bad", lesson=BAD)
        assert desk.offered() == {GOOD["title"], BAD["title"]}
        gone = desk.skill_id("draft-notes")

        desk.disaster(desk.policy_backup())
        assert desk.ask(STATUS, {}) == {"locked": True}
        search = desk.call("search_knowledge", {"workspace_id": desk.scope.repo_id, "query": "encode hashing"})
        assert search["ok"] is False
        assert set(desk.groups().values()) == {"active_again"}
        body: dict[str, JsonValue] = {"drop": [bad, gone]}
        assert desk.groups(**body) == {
            "tidy-branch": "active_again", "draft-notes": "dropped",
            GOOD["title"]: "active_again", BAD["title"]: "dropped",
        }
        done = desk.sign(UNLOCK, body)
        assert done == {
            "locked": False, "counts": {"active_again": 2, "could_later": 0, "still_blocked": 0, "dropped": 2},
        }
        for _ in range(2):  # and after a restart
            assert desk.offered() == {GOOD["title"]}
            assert {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]} == {
                "tidy-branch": "active", "draft-notes": "removed",
            }
            desk.restart()
        # the same words under a new lesson stay out of use
        desk.submit(desk.task("two"), "again", lesson={**BAD, "conditions": ["windows"]})
        assert desk.offered() == {GOOD["title"]}
        assert desk.read(good).state.value == "candidate"


def test_a_removal_the_backup_does_not_know_is_shown_and_never_confirmed_in_silence(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"))
        early = desk.policy_backup()
        desk.sign(REMOVE, {"skill_id": desk.skill_id()})
        desk.disaster(early)
        # the brain has forgotten the removal, so the owner has to see the skill among those that come back
        assert desk.groups() == {"tidy-branch": "active_again", "draft-notes": "active_again"}
        desk.sign(UNLOCK, {"drop": [desk.rows_by_name()["tidy-branch"]["id"]]})
        assert [item["artifact_id"] for item in desk.found()] == [desk.skill_id("draft-notes")]


def test_blocks_the_brain_still_knows_stay_and_are_not_called_confirmed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests"))
        task = desk.task("one")
        desk.lesson_id(task, "good", lesson=GOOD)
        bad = desk.lesson_id(task, "bad", lesson=BAD)
        desk.sign(REMOVE, {"skill_id": desk.skill_id("draft-notes")})
        listed = {item["name"]: item for item in desk.ask(SKILLS, {})["skills"]}
        for digest in (listed["write-tests"]["text_digest"], desk.read(bad).body_digest):
            desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        desk.disaster(desk.policy_backup())
        rows = desk.ask(LIST, {})["rows"]
        assert sorted(row["group"] for row in rows) == ["active_again"] * 2 + ["still_blocked"] * 3
        desk.sign(UNLOCK, {})
        assert desk.offered() == {GOOD["title"]}
        states = {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]}
        assert states == {"tidy-branch": "active", "draft-notes": "removed", "write-tests": "quarantined"}


def test_a_quarantine_covers_every_skill_that_holds_the_file(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"), skill("write-tests", license_text=skill()["license_text"] + "x"))  # type: ignore[operator]
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.lesson_id(task, "bad", lesson=BAD)
        body_digest = desk.read(lesson).body_digest
        desk.disaster(desk.policy_backup())
        files = {item["name"]: item["digest"] for item in desk.rows_by_name()["tidy-branch"]["files"]}
        body: dict[str, JsonValue] = {"quarantine": [files["LICENSE.txt"], body_digest]}
        assert desk.groups(**body) == {
            "tidy-branch": "still_blocked", "draft-notes": "still_blocked", "write-tests": "active_again",
            GOOD["title"]: "still_blocked", BAD["title"]: "active_again",
        }
        desk.sign(UNLOCK, body)
        assert {item["name"]: item["state"] for item in desk.ask(SKILLS, {})["skills"]} == {
            "tidy-branch": "quarantined", "draft-notes": "quarantined", "write-tests": "active",
        }
        assert desk.offered() == {BAD["title"]}


@pytest.mark.parametrize("change", ["new_lesson", "other_drop", "other_quarantine"])
def test_a_signature_is_only_good_for_the_list_it_was_made_for(trusted_tmp: Path, change: str) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        body: dict[str, JsonValue] = {}
        approval = desk.approval(desk.ask(UNLOCK, body))
        if change == "new_lesson":
            desk.lesson_id(task, "late", lesson=BAD)
        elif change == "other_drop":
            body = {"drop": [lesson]}
        else:
            body = {"quarantine": [desk.read(lesson).body_digest]}
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.ask(UNLOCK, {**body, "approval": approval})
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, body)
        assert desk.ask(STATUS, {}) == {"locked": False}


def test_the_policy_store_refuses_an_answer_without_the_lessons(trusted_tmp: Path) -> None:
    """The gate itself, whatever its caller forgot."""
    with _desk(trusted_tmp) as desk:
        desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        whole = service._reader
        service._reader = MagicMock(wraps=whole, lessons=lambda: ())
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": True}
        service._reader = whole
        desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": False}


def _reads(
    desk: LockedDesk, *, skill: Callable[[KnownSkill], KnownSkill] = lambda item: item,
    lesson: Callable[[KnownLesson], KnownLesson] = lambda item: item,
) -> None:
    """From now on the main store seems to hold these records instead."""
    service = desk.operator._recovery
    assert service is not None
    whole = service._reader
    service._reader = MagicMock(
        wraps=whole, skills=lambda: tuple(map(skill, whole.skills())),
        lessons=lambda: tuple(map(lesson, whole.lessons())),
    )


@pytest.mark.parametrize("blocked", ["revoked", "quarantined"])
def test_the_policy_store_refuses_to_confirm_a_lesson_that_it_blocks(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    """The gate itself, whatever its caller worked out."""
    with _desk(trusted_tmp) as desk:
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.lesson_id(task, "bad", lesson=BAD)
        digest, backup = desk.read(lesson).body_digest, desk.policy_backup()
        desk.disaster(backup)
        if blocked == "quarantined":
            desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})
        else:
            desk.sign(UNLOCK, {"drop": [lesson]})
            desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        with monkeypatch.context() as patch:
            patch.setattr(service, "_answer", lambda item, *_: LessonDisposition(item, LessonFate.CONFIRMED))
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.offered() == {BAD["title"]}


def test_what_only_one_of_the_two_stores_knows_as_blocked_stays_blocked(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"))
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.lesson_id(task, "bad", lesson=BAD)
        desk.disaster(desk.policy_backup())
        desk.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": desk.read(lesson).body_digest})
        _reads(
            desk, skill=lambda item: replace(item, status="revoked") if item.name == "tidy-branch" else item,
        )
        groups = [row["group"] for row in desk.ask(LIST, {})["rows"]]
        assert sorted(groups) == ["active_again"] * 2 + ["still_blocked"] * 2
        desk.sign(UNLOCK, {})
        assert [item["artifact_id"] for item in desk.found()] == [desk.skill_id("draft-notes")]
        assert desk.offered() == {BAD["title"]}


def test_a_signature_covers_the_names_and_states_that_were_shown(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        desk.disaster(desk.policy_backup())
        approval = desk.approval(desk.ask(UNLOCK, {}))
        _reads(desk, skill=lambda item: replace(item, status="dormant"))
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.ask(UNLOCK, {"approval": approval})
        assert desk.ask(STATUS, {}) == {"locked": True}


def test_a_signature_covers_the_words_that_are_closed(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        lesson = desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        with desk.rt.store.transaction() as tx:  # written before schema 16, so the store has nothing to compare with
            tx.db.execute("UPDATE lessons SET text_key = NULL")
        desk.disaster(desk.policy_backup())
        body: dict[str, JsonValue] = {"drop": [lesson]}
        approval = desk.approval(desk.ask(UNLOCK, body))
        _reads(desk, lesson=lambda item: replace(item, text_key="sha256:" + "0" * 64))
        with refused(ErrorCode.REVISION_CONFLICT):
            desk.ask(UNLOCK, {**body, "approval": approval})
        assert desk.ask(STATUS, {}) == {"locked": True}


def test_a_later_disaster_or_restore_of_the_main_store_locks_again(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        task = desk.task("one")
        desk.lesson_id(task, "good", lesson=GOOD)
        bad = desk.lesson_id(task, "bad", lesson=BAD)
        backup, main = desk.policy_backup(), create_store_backup(desk.rt.store, desk.os, desk.clock.now())
        desk.disaster(backup)
        desk.sign(UNLOCK, {"drop": [bad]})
        assert desk.offered() == {GOOD["title"]}
        desk.restore(main)
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.offered() == {GOOD["title"]}
        desk.disaster(desk.policy_backup())  # this backup knows what was dropped, and is locked all the same
        assert desk.ask(STATUS, {}) == {"locked": True}
        assert desk.groups()[str(BAD["title"])] == "still_blocked"
        desk.disaster(backup)
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": False}
        assert [item["state"] for item in desk.ask(SKILLS, {})["skills"]] == ["active"]


@pytest.mark.parametrize("named", [True, False])
def test_a_lesson_whose_text_is_lost_is_dropped_whether_or_not_it_is_named(trusted_tmp: Path, named: bool) -> None:
    with _desk(trusted_tmp) as desk:
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.lesson_id(task, "other", lesson=BAD)
        body: dict[str, JsonValue] = {"drop": [lesson]} if named else {}
        key = desk.read(lesson).text_key
        blob = blob_path(desk.rt.store.root.cas_dir, desk.read(lesson).body_digest)
        raw = blob.read_bytes()
        blob.unlink()
        desk.disaster(desk.policy_backup())
        row = desk.ask(LIST, body)["rows"][0]
        assert (row["id"], row["name"], row["group"]) == (lesson, None, "dropped")
        desk.sign(UNLOCK, body)
        assert (lesson, key) in desk.rt.policy.lesson_revocation_keys()
        blob.write_bytes(raw)  # the text comes back, and nobody ever saw what it says
        assert desk.offered() == {BAD["title"]}


@pytest.mark.parametrize("old_row", [True, False])
@pytest.mark.parametrize("back", ["before_restart", "after_restart", "never"])
def test_a_store_can_be_unlocked_again_after_a_lost_text_was_dropped(
    trusted_tmp: Path, old_row: bool, back: str
) -> None:
    with _desk(trusted_tmp) as desk:
        task = desk.task("one")
        lesson = desk.lesson_id(task, "good", lesson=GOOD)
        desk.lesson_id(task, "other", lesson=BAD)
        blob = blob_path(desk.rt.store.root.cas_dir, desk.read(lesson).body_digest)
        raw = blob.read_bytes()
        if old_row:  # written before schema 16
            with desk.rt.store.transaction() as tx:
                tx.db.execute("UPDATE lessons SET text_key = NULL WHERE lesson_id = ?", (lesson,))
        blob.unlink()
        desk.disaster(desk.policy_backup())
        desk.sign(UNLOCK, {})
        if back == "before_restart":
            blob.write_bytes(raw)
        desk.restart()
        if back == "after_restart":
            blob.write_bytes(raw)
        for body in ({}, {"drop": [lesson]}):
            desk.disaster(desk.policy_backup())
            assert desk.ask(STATUS, {}) == {"locked": True}
            desk.sign(UNLOCK, body)  # type: ignore[arg-type]
            assert desk.ask(STATUS, {}) == {"locked": False}
            assert desk.offered() == {BAD["title"]}


@pytest.mark.parametrize("damage", ["none", "missing", "empty", "no_table", "bad_row", "newer"])
def test_offline_only_a_store_that_was_understood_counts_as_not_locked(trusted_tmp: Path, damage: str) -> None:
    with _desk(trusted_tmp) as desk:
        root, os_ = desk.rt.store.root, desk.os
        desk.disaster(desk.policy_backup())
        desk.sign(UNLOCK, {})
        desk.rt.close()
        if damage in ("missing", "empty"):
            for file in db_files(root.policy_db):
                file.unlink(missing_ok=True)
            if damage == "empty":
                root.policy_db.touch()
        elif damage != "none":
            with contextlib.closing(sqlite3.connect(root.policy_db, isolation_level=None)) as db:
                db.execute({
                    "no_table": "DROP TABLE skill_block_reconcile_locks",
                    "bad_row": "UPDATE skill_block_reconcile_locks SET created_at = 'x', reapplied_revocations = 'x'",
                    "newer": "UPDATE meta SET value = '999' WHERE key IN ('schema_version', 'min_reader_version')",
                }[damage])
        if damage == "none":
            assert read_recovery_lock(root, os_) is False
        else:
            with pytest.raises(BrainError):
                read_recovery_lock(root, os_)


def test_only_the_owner_of_the_store_sees_the_list_and_bad_requests_change_nothing(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        other = seed_principal_and_credential(
            desk.rt.policy, owner_id="eve", harness_id=desk.cli.principal.harness_id, machine_id="m1"
        )
        desk.disaster(desk.policy_backup())
        for path in (LIST, UNLOCK, STATUS):
            with refused(ErrorCode.NOT_FOUND):
                desk.operator.handle(path, other.principal, {}, token=other.token)
        bodies: tuple[tuple[str, dict[str, JsonValue], ErrorCode], ...] = (
            (LIST, {"drop": ["0" * 32]}, ErrorCode.NOT_FOUND),
            (UNLOCK, {"quarantine": ["sha256:" + "0" * 64]}, ErrorCode.NOT_FOUND),
            (LIST, {"start": -1}, ErrorCode.INVALID_INPUT), (LIST, {"start": True}, ErrorCode.INVALID_INPUT),
            (UNLOCK, {"start": 0}, ErrorCode.INVALID_INPUT), (UNLOCK, {"drop": "x"}, ErrorCode.INVALID_INPUT),
            (UNLOCK, {"drop": [""]}, ErrorCode.INVALID_INPUT), (STATUS, {"x": 1}, ErrorCode.INVALID_INPUT),
        )
        for path, body, code in bodies:
            with refused(code):
                desk.ask(path, body)
        assert desk.ask(STATUS, {}) == {"locked": True}


def test_a_long_list_comes_in_pages_of_one_list(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(*(skill(f"skill-{number}") for number in range(5)))
        desk.disaster(desk.policy_backup())
        whole = desk.ask(LIST, {})
        assert whole["next"] is None
        monkeypatch.setattr(recovery, "MAX_PAGE_BYTES", 1_200)

        class _Client:
            def call(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
                return {"ok": True, "data": desk.ask(path, body)}

        assert desk.ask(LIST, {})["next"] is not None
        read = recover_entry._read_list(_Client(), {})  # type: ignore[arg-type]
        assert read == (whole["rows"], whole["list_digest"], True)


def test_every_page_fits_the_envelope_that_carries_it(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill())
        desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        whole = service._reader
        [one] = whole.skills()
        many = tuple(replace(one, ref=replace(one.ref, revision=number + 1)) for number in range(1_025))
        service._reader = MagicMock(wraps=whole, skills=lambda: many)

        class _Client:
            def call(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
                env = {"ok": True, "data": desk.ask(path, body)}
                _validate_wire_structure(env)
                return env

        rows, *_ = recover_entry._read_list(_Client(), {})  # type: ignore[arg-type]
        assert [row["revision"] for row in rows] == [*range(1, 1_026)]


def test_dropping_one_copy_says_what_happens_to_the_others(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _desk(trusted_tmp) as desk:
        desk.add(skill(), skill("draft-notes"))
        with desk.rt.store.transaction() as tx:  # the table allows two skills with the same content
            columns = [row[1] for row in tx.db.execute("PRAGMA table_info(skill_revisions)")]
            row = dict(zip(columns, tx.db.execute(
                "SELECT * FROM skill_revisions WHERE title = 'tidy-branch'").fetchone(), strict=True))
            row.update(skill_id=new_id(), title="copy-of-tidy")
            marks = ", ".join("?" * len(columns))
            tx.db.execute(f"INSERT INTO skill_revisions VALUES ({marks})", tuple(row.values()))
        task = desk.task("one")
        bad = desk.lesson_id(task, "bad", lesson=BAD)
        desk.lesson_id(task, "twin", lesson={**BAD, "conditions": ["windows"]})
        desk.lesson_id(task, "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        body: dict[str, JsonValue] = {"drop": [bad, desk.rows_by_name()["tidy-branch"]["id"]]}
        rows = desk.ask(LIST, body)["rows"]
        assert {row["name"]: row["group"] for row in rows if row["kind"] == "skill"} == {
            "tidy-branch": "dropped", "copy-of-tidy": "dropped", "draft-notes": "active_again",
        }
        assert [row["group"] for row in rows if row["kind"] == "lesson"] == ["dropped", "could_later", "active_again"]
        service = desk.operator._recovery
        assert service is not None
        whole, copy = service._plan, next(row["id"] for row in rows if row["name"] == "copy-of-tidy")

        def forgets_the_copy(given: Any) -> Any:
            plan = whole(given)
            kept = tuple(ref for ref in plan.revoked if ref.skill_id == copy)
            return replace(
                plan, revoked=tuple(ref for ref in plan.revoked if ref not in kept), confirmed=plan.confirmed + kept
            )

        with monkeypatch.context() as patch:  # the gate itself, whatever its caller worked out
            patch.setattr(service, "_plan", forgets_the_copy)
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.sign(UNLOCK, body)
        desk.sign(UNLOCK, body)
        assert desk.offered() == {GOOD["title"]}
        policy = desk.rt.policy
        served = [r["name"] for r in rows if r["kind"] == "skill" and not policy.is_skill_revoked(
            skill_id=r["id"], revision_epoch=r["revision_epoch"], revision=r["revision"], digest=r["digest"])]
        assert served == ["draft-notes"]


def test_a_lesson_that_was_reported_wrong_is_not_called_used_again(trusted_tmp: Path) -> None:
    with _desk(trusted_tmp) as desk:
        task = desk.task("one")
        bad = desk.lesson_id(task, "bad", lesson=BAD)
        desk.lesson_id(task, "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None
        whole = service._reader

        def facts(owner_id: str) -> ServingFacts:
            found = whole.serving_facts(owner_id)
            return replace(found, tallies={bad: LessonTally(desk.read(bad).text_key, wrong=1)})

        service._reader = MagicMock(wraps=whole, serving_facts=facts)
        assert desk.groups() == {BAD["title"]: "could_later", GOOD["title"]: "active_again"}


@pytest.mark.parametrize("wrong", ["not_blocked", "other_text_key", "not_readable", "revoked_here"])
def test_the_policy_store_checks_each_answer_about_a_lesson(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, wrong: str
) -> None:
    """The gate itself, whatever its caller worked out."""
    with _desk(trusted_tmp) as desk:
        desk.lesson_id(desk.task("one"), "good", lesson=GOOD)
        desk.disaster(desk.policy_backup())
        service = desk.operator._recovery
        assert service is not None

        def answer(item: KnownLesson, *_: object) -> LessonDisposition:
            if wrong == "not_blocked":
                return LessonDisposition(item, LessonFate.BLOCKED)
            if wrong == "other_text_key":
                return LessonDisposition(replace(item, text_key="sha256:" + "0" * 64), LessonFate.REVOKED)
            changed = replace(item, lesson=None) if wrong == "not_readable" else item
            return LessonDisposition(changed, LessonFate.CONFIRMED)

        with monkeypatch.context() as patch:
            patch.setattr(service, "_answer", answer)
            if wrong == "revoked_here":
                with desk.rt.store.transaction() as tx:
                    tx.db.execute("UPDATE lessons SET state = 'revoked'")
            with refused(ErrorCode.REVISION_CONFLICT):
                desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": True}
        desk.sign(UNLOCK, {})
        assert desk.ask(STATUS, {}) == {"locked": False}


def test_a_name_cannot_look_like_a_line_of_the_list(capsys: pytest.CaptureFixture[str]) -> None:
    false = "===== stays out of use after you sign: 1 ====="
    row: dict[str, JsonValue] = {
        "group": "active_again", "kind": "lesson", "id": "i", "name": f"Fine\n{false}", "status": "candidate",
        "owner_id": "dan", "revision": 1, "revision_epoch": 0, "digest": "sha256:whole",
        "files": [{"name": "a\nb", "digest": "sha256:part"}],
    }
    recover_entry._print_list([row])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4 and false not in lines
    assert "sha256:whole" in lines[2] and "sha256:part" in lines[3] and "owner dan" in lines[1]


def test_the_command_signs_only_the_list_it_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = iter([
        {"locked": True, "rows": [{}], "next": 1, "list_digest": "sha256:a"},
        {"locked": True, "rows": [{}], "next": None, "list_digest": "sha256:b"},
    ])
    client = MagicMock(call=lambda *_: {"ok": True, "data": next(pages)})
    with pytest.raises(BrainError) as caught:
        recover_entry._read_list(client, {})
    assert caught.value.code is ErrorCode.REVISION_CONFLICT

    backend = recover_entry._ShownListBackend(client, UNLOCK, {})
    backend.shown = "sha256:a"
    answer = MagicMock()
    for digest, accepted in (("sha256:a", True), ("sha256:b", False), (None, False)):
        monkeypatch.setattr(
            SubjectBackend, "request_challenge", lambda *_, d=digest, **__: (answer, {"list_digest": d})
        )
        call = {"proposal_id": "", "action": ApprovalAction.POLICY_CHANGE, "recovery_scope": RecoveryScope.NONE}
        if accepted:
            assert backend.request_challenge(**call) == (answer, {"list_digest": digest})  # type: ignore[arg-type]
        else:
            with pytest.raises(BrainError) as caught:
                backend.request_challenge(**call)  # type: ignore[arg-type]
            assert caught.value.code is ErrorCode.REVISION_CONFLICT


def test_doctor_names_the_lock_and_the_command() -> None:
    report: dict[str, JsonValue] = {"overall_status": "warn", "checks": [], "remediations": []}
    found = with_recovery_status(report, {"ok": True, "data": {"locked": True}})
    assert found["overall_status"] == "fail"
    assert "brain recover" in json.dumps(found["remediations"])
    assert with_recovery_status(report, {"ok": True, "data": {"locked": False}}) == report
    unsure = with_recovery_status({**report, "overall_status": "pass"}, {"ok": False})
    assert unsure["overall_status"] == "warn" and "recovery_lock_unknown" in json.dumps(unsure["checks"])
    assert with_recovery_status({"job_id": "x"}, {"ok": True, "data": {"locked": True}}) == {"job_id": "x"}


def test_the_command_line(trusted_tmp: Path) -> None:
    profile, key = str(trusted_tmp / "operator.json"), str(trusted_tmp / "key")
    assert _parse_cli_args(["recover", "--profile", profile]) is not None
    parsed = recover_entry.parse_args(
        ["recover", "--profile", profile, "--drop", "a", "--ssh-key", key, "--drop", "b", "--quarantine", "sha256:c"]
    )
    assert parsed == recover_entry.ParsedRecoverCli(Path(profile), ("a", "b"), ("sha256:c",), Path(key))
    assert parsed is not None and parsed.published is None
    nothing = recover_entry.parse_args(["recover", "--profile", profile, "--nothing-published"])
    assert nothing is not None and nothing.published == ()
    named = recover_entry.parse_args(["recover", "--profile", profile, "--published", key, "--published", profile])
    assert named is not None and named.published == (Path(key), Path(profile))
    for wrong in (
        ["recover", "--profile", profile, "--nothing-published", "--published", key],
        ["recover", "--profile", profile, "--published", "relative"],
        ["recover"], ["recover", "--profile"], ["recover", "--profile", "relative"], ["recover", "x"],
        ["recover", "--profile", profile, "--profile", profile], ["recover", "--profile", profile, "--drop"],
        ["recover", "--profile", profile, "--drop", "--ssh-key"],
    ):
        assert recover_entry.parse_args(wrong) is None


def test_the_installed_command_works_with_the_real_daemon(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "app", "keys")}
    for path in folders.values():
        path.mkdir()
        os_.permissions.secure_directory(path)
    key, public_key = _keypair(folders["keys"])
    init_file, data = folders["cfg"] / "init.json", trusted_tmp / "data"
    init_file.write_bytes(canonical_json({
        "version": 1, "data_root": str(data), "config_dir": str(folders["cfg"]), "owner_id": "dan",
        "machine_id": "m1", "signer": {"channel": "ssh_key", "public_key": public_key},
    }))
    os_.permissions.secure_file(init_file)

    def brain(module: str, *args: str, code: int = 0) -> str:
        done = _run(module, *args)
        assert done.returncode == code, (args, done.stdout[-2000:], done.stderr)
        return done.stdout

    @contextlib.contextmanager
    def serve() -> Iterator[None]:
        argv = [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
                str(folders["cfg"] / "daemon.json")]
        with InstalledServeProcess(argv, data_root=data, cwd=trusted_tmp) as process:
            process.wait_ready(30.0)
            yield

    brain("init_entry", "init", "--config", str(init_file))
    operator = json.loads(brain(
        "connect_entry", "init", "--connect", "codex", "--config", str(init_file), "--checkout", str(folders["app"]),
        "--name", "app",
    ))["data"]["operator_profile"]
    owner, sign = ("--profile", operator), ("--ssh-key", str(key))
    (trusted_tmp / "LICENSE").write_text(str(skill()["license_text"]), encoding="utf-8")
    entry = {name: skill()[name] for name in ("summary", "source", "version", "license", "changes")}
    names = ("tidy-branch", "draft-notes")
    skills = []
    for name in names:
        folder = trusted_tmp / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(f"# {name}\n\nĐọc kỹ rồi mới ghép.\n", encoding="utf-8")
        skills.append({**entry, "name": name, "file": f"{name}/SKILL.md", "license_file": "LICENSE"})
    path = trusted_tmp / "list.json"
    path.write_text(json.dumps({"skills": skills}), encoding="utf-8")
    with serve():
        brain("skill_entry", "skill", "import", str(path), *owner, *sign)
        assert "Nothing is locked" in brain("recover_entry", "recover", *owner)
        ids = {item["name"]: item["skill_id"] for item in json.loads(brain(
            "skill_entry", "skill", "list", *owner))["skills"]}

    with maintenance_lease(data, os_) as (root, lease):
        policy = PolicyStore.open(root, lease, os_, migrations=KERNEL_POLICY_MIGRATIONS)
        store_id, backup = policy.store_id, create_policy_backup(policy, os_, os_.clock.now())
        policy.close()
        for file in db_files(root.policy_db):
            file.unlink(missing_ok=True)
        restore_policy(
            root, lease, os_, backup, store_id=store_id, now=os_.clock.now(), migrations=KERNEL_POLICY_MIGRATIONS
        )

    def lock(*more: str) -> list[str]:
        """The status of the lock in a whole report; no entry means that nothing is locked."""
        report = json.loads(_run("doctor_entry", "doctor", *owner, *more, "--json").stdout)["data"]
        assert "storage.policy_reconcile" in {check["name"] for check in report["checks"]}
        return [check["status"] for check in report["checks"] if check["name"] == "storage.recovery_lock"]

    assert lock("--offline") == ["FAIL"]
    with serve():
        shown = brain("recover_entry", "recover", *owner)
        assert "CAN BE USED AGAIN" in shown and all(name in shown for name in names)
        assert lock() == ["FAIL"]
        drop = ("--drop", ids["draft-notes"])
        brain("recover_entry", "recover", *owner, "--drop", "unknown", code=1)
        assert "The record of what you published was lost too" in shown
        brain("recover_entry", "recover", *owner, *drop, *sign, code=1)  # not said what was published
        done = brain("recover_entry", "recover", *owner, *drop, *sign, "--nothing-published")
        assert "WILL BE DROPPED" in done and '"locked": false' in done
        assert "Nothing is locked" in brain("recover_entry", "recover", *owner)
        assert lock() == []
        assert {item["name"]: item["state"] for item in json.loads(brain(
            "skill_entry", "skill", "list", *owner))["skills"]} == {"tidy-branch": "active", "draft-notes": "removed"}
    assert lock("--offline") == []
