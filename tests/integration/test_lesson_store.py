"""SP5 step 3: a lesson an agent submits is stored once and survives retry, restart, restore and an old binary.

Requirement sources: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (5.7, 5.8, 8.1-8.5, 14.2).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition._daemon_handoff_factory import build_default_handoff_domain
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import HANDLER_RESERVE_NS, CallContext, Identity, PrivateRequestAuth, Scope
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from superbrain.domain.lessons.lifecycle import propose, revoke_by_policy
from superbrain.ports.lessons import AgentReport, Lesson, LessonConditions, LessonKind, LessonState
from superbrain.ports.os import OsAdapters
from superbrain.ports.policy import IntentKind
from superbrain.storage._lesson_schema import apply_lesson_store_v15, apply_lesson_store_v16
from superbrain.storage.backup import create_policy_backup, create_store_backup
from superbrain.storage.cas import blob_path
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.lessons import LessonStore
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.restore import restore_policy, restore_store
from superbrain.storage.runtime import Runtime, admit_existing_pair
from superbrain.storage.sqlite import db_files
from tests.storage.conftest import maintenance_lease
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime
from tests.support.inc2_transport import register_workspace_direct
from tests.support.kernel_auth import SeededCredential, seed_principal_and_credential

LESSON: dict[str, JsonValue] = {
    "title": "Encode before hashing",
    "content": "json.loads keeps lone surrogates, so encode UTF-8 strictly.",
    "conditions": ["JSON wire ingress"],
}

LESSON_MARK = b"json.loads keeps lone surrogates"


class Rig:
    """One data root with one workspace, driven through the same dispatch path as the daemon."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.data = base / "data"
        self.clock = FakeClock(dt.datetime(2026, 12, 23, 9, 0, tzinfo=dt.UTC))
        self.os: OsAdapters = os_adapters(clock=self.clock)
        self.rt: Runtime = open_kernel_job_runtime(self.data, self.os, role="sp5-lessons")
        self.store_id = self.rt.store.store_id
        self.cred: SeededCredential = seed_principal_and_credential(
            self.rt.policy, owner_id="dan", harness_id="claude-code", machine_id="m1"
        )
        ws = register_workspace_direct(
            self.rt, self.clock, self.cred.principal, alias="ws", checkout_dir=base / "chk"
        )
        self.scope = Scope(ws.repo_id, ws.checkout_id)
        self.rt.store.reconcile_policy()
        self._bind()

    def _bind(self) -> None:
        domain = build_default_handoff_domain(rt=self.rt, clock=self.clock, writer_epoch=self.rt.lease.epoch)
        assert domain is not None
        self.bridge = KernelBridge(
            store=self.rt.store, policy=self.rt.policy, clock=self.clock,
            writer_epoch=self.rt.lease.epoch, domain=domain,
        )
        self.lessons = LessonStore(self.rt.store, self.rt.policy)

    def restart(self) -> None:
        self.rt.close()
        self.rt = reopen_kernel_job_runtime(self.data, self.store_id, self.os)
        self._bind()

    def restore(self, backup: Path) -> int:
        self.rt.close()
        self.clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(self.data, self.os) as (root, lease):
            policy = PolicyStore.open(root, lease, self.os, migrations=KERNEL_POLICY_MIGRATIONS)
            try:
                report = restore_store(
                    root, lease, self.os, backup, policy, self.clock.now(), migrations=KERNEL_STORE_MIGRATIONS
                )
            finally:
                policy.close()
        self.rt = reopen_kernel_job_runtime(self.data, self.store_id, self.os)
        self._bind()
        return report.new_epoch

    def lose_policy(self, how: str) -> None:
        self.rt.close()
        for path in db_files(self.data / "policy" / "policy.db"):
            path.unlink(missing_ok=True)
        if how == "corrupt":
            (self.data / "policy" / "policy.db").write_bytes(b"not a database" * 512)

    def restore_policy(self, backup: Path, *, disaster: bool = False) -> None:
        self.rt.close()
        self.clock.advance(dt.timedelta(seconds=5))
        with maintenance_lease(self.data, self.os) as (root, lease):
            restore_policy(
                root, lease, self.os, backup, store_id=self.store_id, now=self.clock.now(),
                migrations=KERNEL_POLICY_MIGRATIONS, allow_corrupt_live=disaster,
            )
        self.rt = reopen_kernel_job_runtime(self.data, self.store_id, self.os)
        self._bind()

    def call(self, tool: str, args: dict[str, JsonValue]) -> dict[str, Any]:
        principal = self.cred.principal
        call = normalize_call(tool, {"schema_version": SCHEMA_VERSION, **args}, principal, selected_scope=self.scope)
        ctx = CallContext(
            principal=principal,
            identity=Identity(self.store_id, self.rt.lease.epoch, "inst-sp5"),
            deadline_ns=10_000_000_000 + HANDLER_RESERVE_NS + 1_500_000_000,
            selected_scope=self.scope,
        )
        auth = PrivateRequestAuth(credential_id=self.cred.credential_id, principal=principal, token=self.cred.token)
        result: dict[str, Any] = self.bridge.dispatch(call, ctx, auth=auth)
        return result

    def task(self, tag: str) -> str:
        env = self.call(
            "prepare_task",
            {
                "mode": "work", "workspace_id": self.scope.repo_id, "checkout_id": self.scope.checkout_id,
                "description": f"work {tag}", "idempotency_key": f"sp5-prepare-{tag}-0001",
            },
        )
        assert env.get("ok") is True, env
        return str(env["data"]["task_id"])

    def submit(
        self, task_id: str, key: str, *, lesson: dict[str, JsonValue] | None = None, session: str = "session-one",
        extra: dict[str, JsonValue] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, JsonValue] = {
            "task_id": task_id, "session_id": session, "evidence": [],
            "idempotency_key": f"sp5-submit-{key}-000001", **(extra or {}),
        }
        if lesson is not None:
            args["candidate_lesson"] = lesson
        return self.call("submit_episode", args)

    def lesson_id(self, *args: Any, **kwargs: Any) -> str:
        env = self.submit(*args, **kwargs)
        assert env.get("ok") is True, env
        return str(env["data"]["candidate_lesson_id"])

    def rows(self, sql: str, *params: object) -> list[tuple[Any, ...]]:
        with self.rt.store.transaction() as txn:
            return txn.db.execute(sql, params).fetchall()

    def read(self, lesson_id: str) -> Lesson:
        lesson = self.lessons.read(lesson_id, owner_id="dan")
        assert lesson is not None
        return lesson


@contextmanager
def _rig(base: Path) -> Iterator[Rig]:
    rig = Rig(base)
    try:
        yield rig
    finally:
        if not rig.rt.store.closed:
            rig.rt.close()


def _steps(rig: Rig) -> list[dict[str, JsonValue]]:
    return [dict(entry.meta) for entry in rig.rt.store.entries() if entry.kind == "lesson.step"]


def _ephemeral(lesson_id: str = "00000000-0000-7000-8000-0000000000aa") -> Lesson:
    return propose(
        lesson_id=lesson_id, revision_epoch=0, owner_id="dan", kind=LessonKind.WORLD, title="t", content="c",
        conditions=LessonConditions(), report=AgentReport("task-1", "session-1"),
    ).lesson


def test_submitted_lesson_is_stored_as_a_candidate_with_its_origin(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "a") as rig:
        task = rig.task("one")
        lesson = rig.read(rig.lesson_id(task, "one", lesson=LESSON))

        assert (lesson.title, lesson.content) == (LESSON["title"], LESSON["content"])
        assert lesson.conditions == LessonConditions(other=("JSON wire ingress",))
        assert lesson.state is LessonState.CANDIDATE and lesson.owner_id == "dan"
        assert (lesson.revision_epoch, lesson.revision) == (0, 1)
        report = lesson.evidence[0]
        assert isinstance(report, AgentReport) and report.task_id == task
        assert "session-one" not in report.session_id
        with rig.rt.store.transaction() as txn:
            found = rig.lessons.tx_find_identical(txn, lesson)
        assert found is not None and found.ref == lesson.ref
        assert _steps(rig) == [
            {
                "lesson_id": lesson.lesson_id, "revision_epoch": 0, "revision": 1, "digest": lesson.ref.digest,
                "from_state": None, "to_state": "candidate", "actor": "agent", "reason": "agent_proposed",
            }
        ]
        assert rig.lessons.read(lesson.lesson_id, owner_id="someone-else") is None


def test_undeclared_kind_can_never_verify_itself(trusted_tmp: Path) -> None:
    """The wire has no field for the kind, and only ``bugfix`` can be verified without the owner."""
    with _rig(trusted_tmp / "k") as rig:
        assert rig.read(rig.lesson_id(rig.task("one"), "one", lesson=LESSON)).kind is not LessonKind.BUGFIX


@pytest.mark.parametrize("branch", ["plain", "handoff", "skill"])
def test_every_submission_branch_returns_the_lesson_id_also_on_retry(trusted_tmp: Path, branch: str) -> None:
    extra: dict[str, dict[str, JsonValue]] = {
        "plain": {},
        "handoff": {
            "base_revision": 0, "fence": {"restore_epoch": 0, "writer_generation": 0},
            "handoff": {"next_action": {"summary": "continue"}},
        },
        "skill": {
            "skill_draft": {
                "title": "Review a parser", "when_to_use": "When a parser changes",
                "procedure": "Read the grammar, then the tests.", "pitfalls": "Skipping empty input.",
                "verification": "Run the parser tests.",
            }
        },
    }
    with _rig(trusted_tmp / branch) as rig:
        task = rig.task("one")
        first = rig.submit(task, "one", lesson=LESSON, extra=extra[branch])
        again = rig.submit(task, "one", lesson=LESSON, extra=extra[branch])
        assert first["ok"] is True and again["ok"] is True, first
        assert rig.read(first["data"]["candidate_lesson_id"]).title == LESSON["title"]
        assert again["data"]["candidate_lesson_id"] == first["data"]["candidate_lesson_id"]
        assert len(_steps(rig)) == 1


def test_submission_without_a_lesson_names_none(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "n") as rig:
        assert "candidate_lesson_id" not in rig.submit(rig.task("one"), "one")["data"]
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)]


def test_identical_lesson_from_another_task_joins_the_first_one(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "d") as rig:
        one, two = rig.task("one"), rig.task("two")
        first = rig.lesson_id(one, "one", lesson=LESSON)
        spaced = {**LESSON, "content": f"  {LESSON['content']}\n"}
        assert rig.lesson_id(two, "two", lesson=spaced, session="session-two") == first

        lesson = rig.read(first)
        assert lesson.content == LESSON["content"]
        assert [item.task_id for item in lesson.evidence if isinstance(item, AgentReport)] == [one, two]
        assert len(lesson.merged_from) == 1
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(1,)] and len(_steps(rig)) == 1


def test_the_same_report_again_changes_nothing(trusted_tmp: Path) -> None:
    """A new idempotency key for the same words in the same session is not a new observation."""
    with _rig(trusted_tmp / "s") as rig:
        task = rig.task("one")
        first = rig.lesson_id(task, "one", lesson=LESSON)
        before = rig.read(first), rig.rows("SELECT * FROM lessons")
        assert rig.lesson_id(task, "again", lesson=LESSON) == first
        assert (rig.read(first), rig.rows("SELECT * FROM lessons")) == before


@pytest.mark.parametrize(
    "change", [{"content": "Another claim."}, {"title": "Another title"}, {"conditions": ["Windows only"]}]
)
def test_a_lesson_that_differs_is_kept_apart(trusted_tmp: Path, change: dict[str, JsonValue]) -> None:
    with _rig(trusted_tmp / "x") as rig:
        task = rig.task("one")
        first = rig.lesson_id(task, "one", lesson=LESSON)
        assert rig.lesson_id(task, "two", lesson={**LESSON, **change}) != first


def test_policy_off_stores_no_lesson(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "off") as rig:
        task = rig.task("one")
        rig.rt.policy.set_repo_policy(rig.scope.repo_id, manual_submission_enabled=False)
        env = rig.submit(task, "one", lesson=LESSON)
        assert env["ok"] is True and "candidate_lesson_id" not in env["data"]
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)]


def test_lesson_text_passes_the_privacy_filter(trusted_tmp: Path) -> None:
    secret = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    with _rig(trusted_tmp / "p") as rig:
        lesson = rig.read(rig.lesson_id(rig.task("one"), "one", lesson={**LESSON, "content": f"Use {secret} here"}))
        assert secret not in lesson.content


def test_a_lesson_keeps_the_names_it_is_about(trusted_tmp: Path) -> None:
    """Words of the first lesson a real host wrote (2026-12-24): four of its names were stored as ``[redacted]``."""
    content = (
        "Symptom: init_entry exits 1 and most tests in tests/integration/test_connect_harness.py ERROR. Cause: "
        "WindowsPermissionGuard.check_ancestors treats inherited ACEs as takeover rights. Diagnose with "
        "WindowsPermissionGuard().check_ancestors(path). Fix: call WindowsPermissionGuard().secure_directory on a new "
        "folder. All 38 tests passed after that."
    )
    with _rig(trusted_tmp / "names") as rig:
        sent: dict[str, JsonValue] = {
            **LESSON, "content": content, "conditions": ["fixtures under LOCALAPPDATA/superbrain-tests"],
        }
        lesson = rig.read(rig.lesson_id(rig.task("one"), "one", lesson=sent))
        assert lesson.content == content
        assert "[redacted]" not in " ".join(lesson.conditions.other)


HANDOFF: dict[str, JsonValue] = {
    "base_revision": 0, "fence": {"restore_epoch": 0, "writer_generation": 0},
    "handoff": {"next_action": {"summary": "continue"}},
}


@pytest.mark.parametrize(
    "change",
    [
        {"title": "  "}, {"content": " \n"}, {"conditions": ["x" * 300]}, {"conditions": ["*"]},
        {"conditions": ["\u200b"]}, {"content": "<private>never closed"},
        {"title": "x" * 246 + " pwd=ab."},  # within the limit as sent, longer than it once the password is masked
    ],
)
def test_an_unusable_lesson_is_left_out_and_the_handoff_is_kept(
    trusted_tmp: Path, change: dict[str, JsonValue]
) -> None:
    """Owner's decision, 2026-12-23: a handoff is never lost because of the lesson sent with it."""
    with _rig(trusted_tmp / "bad") as rig:
        task = rig.task("one")
        for _attempt in ("first", "retry"):
            env = rig.submit(task, "one", lesson={**LESSON, **change}, extra=HANDOFF)
            assert env["ok"] is True and "candidate_lesson_id" not in env["data"]
        assert rig.rows("SELECT COUNT(*) FROM handoff_revisions") == [(1,)]
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)] and _steps(rig) == []


def test_restart_keeps_the_lesson_and_still_recognizes_it(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "r") as rig:
        one = rig.task("one")
        first = rig.lesson_id(one, "one", lesson=LESSON)
        before = rig.read(first)
        rig.restart()
        assert rig.read(first) == before
        assert rig.lesson_id(one, "one", lesson=LESSON) == first  # the same request, retried after the restart
        assert rig.lesson_id(rig.task("two"), "two", lesson=LESSON) == first


def test_restore_returns_to_the_backup_and_a_retry_does_not_duplicate(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "b") as rig:
        task = rig.task("one")
        kept = rig.lesson_id(task, "one", lesson=LESSON)
        before = rig.read(kept)
        backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        later = {**LESSON, "title": "After the backup"}
        lost = rig.lesson_id(task, "two", lesson=later)

        epoch = rig.restore(backup)

        assert epoch >= 1 and rig.read(kept) == before
        assert rig.lessons.read(lost, owner_id="dan") is None
        assert rig.lesson_id(task, "one", lesson=LESSON) == kept
        again = rig.read(rig.lesson_id(task, "two", lesson=later))
        assert again.lesson_id != lost and again.revision_epoch == epoch
        (raw,) = rig.rows("SELECT refs_json FROM idempotency WHERE refs_json LIKE ?", f"%{again.lesson_id}%")[0]
        assert [ref for ref in json.loads(raw) if ref["kind"] == "lesson"][0]["revision_epoch"] == epoch
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(2,)]


def test_erased_lesson_text_stays_erased_after_restore_and_after_resubmission(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "t") as rig:
        task = rig.task("one")
        gone = rig.lesson_id(task, "one", lesson=LESSON)
        backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        rig.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": gone})
        rig.rt.store.reconcile_policy()
        assert rig.lessons.read(gone, owner_id="dan") is None

        rig.restore(backup)

        assert rig.lessons.read(gone, owner_id="dan") is None
        env = rig.submit(rig.task("two"), "two", lesson=LESSON)
        assert env["ok"] is True and "candidate_lesson_id" not in env["data"]
        assert rig.lessons.read(gone, owner_id="dan") is None
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(1,)]


def test_an_agent_can_say_what_the_lesson_is_and_where_it_applies(trusted_tmp: Path) -> None:
    said: dict[str, JsonValue] = {
        "kind": "bugfix", "os_families": ["windows"], "tools": ["Python@3.11"], "topics": ["Encoding"],
    }
    with _rig(trusted_tmp) as rig:
        lesson = rig.read(rig.lesson_id(rig.task("a"), "k1", lesson={**LESSON, **said}))
        assert lesson.kind is LessonKind.BUGFIX and lesson.state is LessonState.CANDIDATE
        assert lesson.conditions.to_dict() == {
            "repo_id": None, "os_families": ["windows"], "tools": ["python@3.11"], "topics": ["encoding"],
            "other": ["json wire ingress"],
        }


@pytest.mark.parametrize(
    "said",
    [
        {"kind": "fact"}, {"kind": None}, {"kind": ["bugfix"]}, {"os_families": ["beos"]}, {"os_families": "linux"},
        {"os_families": ["linux"] * 4}, {"tools": [""]}, {"tools": ["x" * 257]}, {"topics": [1]},
        {"topics": ["t"] * 65}, {"repo_id": "r1"}, {"verified": True},
    ],
)
def test_the_wire_refuses_a_malformed_statement_about_a_lesson(trusted_tmp: Path, said: dict[str, JsonValue]) -> None:
    with _rig(trusted_tmp) as rig:
        task = rig.task("a")
        with pytest.raises(BrainError) as err:
            rig.submit(task, "k1", lesson={**LESSON, **said})
        assert err.value.code is ErrorCode.INVALID_INPUT


def _lesson_blobs(rig: Rig) -> int:
    root = rig.rt.store.root.cas_dir
    return sum(LESSON_MARK in path.read_bytes() for path in root.rglob("*") if path.is_file())


@pytest.mark.parametrize("state", ["stored", "erased", "quarantined"])
@pytest.mark.parametrize(
    "respelled", [{}, {"content": f"{LESSON['content']}  "}, {"title": "Encode  before\thashing"}]
)
def test_text_already_known_is_not_written_to_disk_again(
    trusted_tmp: Path, state: str, respelled: dict[str, JsonValue]
) -> None:
    with _rig(trusted_tmp / "z") as rig:
        first = rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        ((body,),) = rig.rows("SELECT body_digest FROM lessons")
        if state == "erased":
            rig.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": first})
        elif state == "quarantined":
            rig.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
        rig.rt.store.reconcile_policy()
        rig.rt.store.cas.collect_garbage(now=dt.datetime.now(dt.UTC) + dt.timedelta(days=3))
        before = _lesson_blobs(rig)
        assert before == (0 if state == "erased" else 1)

        env = rig.submit(rig.task("two"), "two", lesson={**LESSON, **respelled})

        assert env["ok"] is True
        assert env["data"].get("candidate_lesson_id") == (first if state == "stored" else None)
        assert _lesson_blobs(rig) == before


def test_quarantined_lesson_text_is_not_stored_again(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "q") as rig:
        task = rig.task("one")
        first = rig.lesson_id(task, "one", lesson=LESSON)
        (body,) = rig.rows("SELECT body_digest FROM lessons")[0]
        count = rig.rows("SELECT COUNT(*) FROM lessons")
        rig.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
        rig.rt.store.reconcile_policy()
        assert rig.lessons.read(first, owner_id="dan") is None
        env = rig.submit(rig.task("two"), "two", lesson=LESSON, extra=HANDOFF)
        assert env["ok"] is True and "candidate_lesson_id" not in env["data"]
        assert rig.rows("SELECT COUNT(*) FROM lessons") == count


def test_erased_text_is_not_called_damaged_after_the_policy_store_alone_is_restored(trusted_tmp: Path) -> None:
    """The restored policy store has no record of the erasure, but the main store released the text because of it."""
    with _rig(trusted_tmp / "pr") as rig:
        task = rig.task("one")
        gone = rig.lesson_id(task, "one", lesson=LESSON)
        backup = create_policy_backup(rig.rt.policy, rig.os, rig.clock.now())
        rig.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": gone})
        rig.rt.store.reconcile_policy()

        rig.restore_policy(backup)

        assert rig.lessons.read(gone, owner_id="dan") is None
        env = rig.submit(task, "two", lesson=LESSON)
        assert env["ok"] is True and "candidate_lesson_id" not in env["data"]


@pytest.mark.parametrize("collected", [False, True])
def test_erasure_survives_restoring_both_stores_and_a_rebuild(trusted_tmp: Path, collected: bool) -> None:
    """Restoring the main store releases the text because of the tombstone; the ledger must say so."""
    with _rig(trusted_tmp / "both") as rig:
        task = rig.task("one")
        gone = rig.lesson_id(task, "one", lesson=LESSON)
        store_backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        policy_backup = create_policy_backup(rig.rt.policy, rig.os, rig.clock.now())
        rig.rt.policy.record_intent(IntentKind.TOMBSTONE, {"holder_kind": "lesson", "holder_id": gone})
        rig.rt.store.reconcile_policy()

        rig.restore(store_backup)
        if collected:
            rig.rt.store.cas.collect_garbage(now=dt.datetime.now(dt.UTC) + dt.timedelta(days=3))
        rig.restore_policy(policy_backup)
        rig.rt.store.rebuild_projections()

        assert rig.lessons.read(gone, owner_id="dan") is None
        env = rig.submit(task, "two", lesson=LESSON)
        assert env["ok"] is True and "candidate_lesson_id" not in env["data"]


def test_quarantine_outlives_a_restore_to_before_the_lesson(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "qr") as rig:
        task = rig.task("one")
        backup = create_store_backup(rig.rt.store, rig.os, rig.clock.now())
        rig.lesson_id(task, "one", lesson=LESSON)
        ((body,),) = rig.rows("SELECT body_digest FROM lessons")
        rig.rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": body})
        rig.rt.store.reconcile_policy()
        rig.restore(backup)
        blob_path(rig.rt.store.root.cas_dir, body).unlink(missing_ok=True)
        assert "candidate_lesson_id" not in rig.submit(task, "one", lesson=LESSON)["data"]
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)] and _lesson_blobs(rig) == 0


@pytest.mark.parametrize(("store_version", "policy_version"), [(14, 11), (16, 13)])
def test_an_older_binary_refuses_the_store_before_writing(
    trusted_tmp: Path, store_version: int, policy_version: int
) -> None:
    with _rig(trusted_tmp / "old") as rig:
        rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        rig.rt.close()
        stores = (rig.data / "store" / "brain.db", rig.data / "policy" / "policy.db")
        before = [db.read_bytes() for db in stores]
        with pytest.raises(BrainError) as refused:
            admit_existing_pair(
                rig.data, rig.store_id, rig.os, purpose="serve",
                store_migrations=KERNEL_STORE_MIGRATIONS[:store_version],
                policy_migrations=KERNEL_POLICY_MIGRATIONS[:policy_version],
            )
        assert refused.value.code is ErrorCode.UNSUPPORTED_VERSION
        assert [db.read_bytes() for db in stores] == before


def test_a_lesson_from_the_previous_schema_survives_the_upgrade() -> None:
    db = sqlite3.connect(":memory:")
    apply_lesson_store_v15(db)
    db.execute(
        "INSERT INTO lessons VALUES ('id', 'dan', 'world', 'candidate', 0, 1, 'd', 'k', 'b', '[]', '[]', 't', 't')"
    )
    before = db.execute("SELECT * FROM lessons").fetchall()
    for _ in range(2):  # a crash can make the migration run again
        apply_lesson_store_v16(db)
    assert db.execute("SELECT * FROM lessons").fetchall() == [(*before[0], None, None)]
    db.close()


def test_failed_submission_leaves_no_lesson(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "f") as rig:
        task = rig.task("one")
        env = rig.submit(
            task, "one", lesson=LESSON,
            extra={
                "base_revision": 7, "fence": {"restore_epoch": 0, "writer_generation": 9},
                "handoff": {"next_action": {"summary": "continue"}},
            },
        )
        assert env["ok"] is False
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)] and _steps(rig) == []


def test_a_row_that_does_not_match_its_text_is_an_integrity_failure(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "c") as rig:
        first = rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        with rig.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET revision = 2")
            txn.db.execute("UPDATE lessons SET digest = ?", ("sha256:" + "0" * 64,))
        with pytest.raises(BrainError) as broken:
            rig.lessons.read(first, owner_id="dan")
        assert broken.value.code is ErrorCode.INTEGRITY_FAILURE


def test_a_row_filed_under_another_duplicate_key_is_an_integrity_failure(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "ck") as rig:
        first = rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        with rig.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET duplicate_key = ?", ("sha256:" + "0" * 64,))
        with pytest.raises(BrainError) as broken:
            rig.lessons.read(first, owner_id="dan")
        assert broken.value.code is ErrorCode.INTEGRITY_FAILURE


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_damaged_text_is_never_reported_as_erased(trusted_tmp: Path, damage: str) -> None:
    """Text that is still held, not erased and not quarantined must be readable; anything else is damage."""
    with _rig(trusted_tmp / damage) as rig:
        first = rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        ((body,),) = rig.rows("SELECT body_digest FROM lessons")
        path = blob_path(rig.rt.store.root.cas_dir, body)
        path.chmod(0o600)
        path.unlink()
        if damage == "changed":
            path.write_bytes(b"{}")
            path.chmod(0o600)
        with pytest.raises(BrainError) as broken:
            rig.lessons.read(first, owner_id="dan")
        assert broken.value.code is ErrorCode.INTEGRITY_FAILURE
        for key, content in (("two", LESSON["content"]), ("three", f" {LESSON['content']}")):
            env = rig.submit(rig.task(key), key, lesson={**LESSON, "content": content})
            assert env["ok"] is False and env["error"]["code"] == ErrorCode.INTEGRITY_FAILURE.value


def test_store_only_accepts_what_this_version_can_read_back(trusted_tmp: Path) -> None:
    """Later states need the approval gate and a revocation record outside this store; neither exists yet."""
    with _rig(trusted_tmp / "w") as rig:
        lesson = _ephemeral(str(uuid.uuid4()))
        digest = rig.rt.store.cas.put(lesson.body)
        assert digest == lesson.body_digest
        with pytest.raises(BrainError) as refused, rig.rt.store.transaction() as txn:
            rig.lessons.tx_add(txn, revoke_by_policy(lesson, "test_policy"), now=rig.clock.now())
        assert refused.value.code is ErrorCode.INVALID_INPUT
        assert rig.rows("SELECT COUNT(*) FROM lessons") == [(0,)]


def test_a_merge_based_on_an_old_reading_is_refused(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "m") as rig:
        first = rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        old = rig.read(first)
        rig.lesson_id(rig.task("two"), "two", lesson=LESSON)
        with pytest.raises(BrainError) as refused, rig.rt.store.transaction() as txn:
            rig.lessons.tx_merge(txn, old, old, now=rig.clock.now())
        assert refused.value.code is ErrorCode.REVISION_CONFLICT


@pytest.mark.parametrize("change", [{"title": "Other"}, {"owner_id": "someone-else"}])
def test_a_merge_cannot_change_the_lesson_itself(trusted_tmp: Path, change: dict[str, Any]) -> None:
    with _rig(trusted_tmp / "g") as rig:
        before = rig.read(rig.lesson_id(rig.task("one"), "one", lesson=LESSON))
        with pytest.raises(BrainError) as refused, rig.rt.store.transaction() as txn:
            rig.lessons.tx_merge(txn, before, dataclasses.replace(before, **change), now=rig.clock.now())
        assert refused.value.code is ErrorCode.INVALID_INPUT


def test_the_database_itself_refuses_an_unknown_state(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp / "u") as rig:
        rig.lesson_id(rig.task("one"), "one", lesson=LESSON)
        with pytest.raises(sqlite3.IntegrityError), rig.rt.store.transaction() as txn:
            txn.db.execute("UPDATE lessons SET state = 'approved'")
