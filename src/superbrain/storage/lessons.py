"""Lesson repository over store v17: one row per lesson, its text as a held blob, each state change in the ledger.

A lesson that the policy store lists as revoked is read as revoked, whatever its row says. Evidence from tools is
refused until something captures it.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import datetime
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.handoff import ArtifactGetRecord
from superbrain.ports.lesson_store import (
    CapturedStretch,
    FeedbackSource,
    LessonDecisionStorePort,
    LessonStorePort,
    LessonVerdict,
    OwnedLessons,
    ServingFacts,
    StoredLesson,
)
from superbrain.ports.lessons import (
    AgentReport,
    Lesson,
    LessonActor,
    LessonChange,
    LessonConditions,
    LessonDecision,
    LessonEvidence,
    LessonKind,
    LessonRef,
    LessonState,
    LessonStep,
    OsFamily,
    OwnerApproval,
    invalid_lesson,
)
from superbrain.storage._handoff_mutations import insert_artifact_get
from superbrain.storage._lesson_feedback import (
    handout_counts,
    offerable_rows,
    record_verdict,
    serving_facts,
    was_handed_out,
)
from superbrain.storage._lesson_work import captured_work
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage._skill_models import txn_of
from superbrain.storage.cas import held_digests, read_held_blob_or_none
from superbrain.storage.errors import sqlite_error
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import Txn, utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store

_HOLDER_KIND = "lesson"
_FINISHED_REVOCATION = "revoked_in_policy_store"
_OS_FAMILIES = {"win32": OsFamily.WINDOWS, "darwin": OsFamily.MACOS, "linux": OsFamily.LINUX}
_COLUMNS = (
    "lesson_id, owner_id, kind, state, revision_epoch, revision, digest, duplicate_key, body_digest,"
    " evidence_json, merged_from_json, replaced_by_json"
)


def _corrupt(lesson_id: str) -> BrainError:
    return BrainError(ErrorCode.INTEGRITY_FAILURE, f"stored lesson {lesson_id} is not consistent")


class _TextLost(BrainError):
    """The lesson holds this text, but its file is missing or changed. The other columns are not checked then. A wrong
    row whose text is there is damage to the database, and stops the command."""


def _ref_list(ref: LessonRef) -> list[str | int]:
    return [ref.lesson_id, ref.revision_epoch, ref.revision, ref.digest]


def _evidence_json(lesson: Lesson) -> str:
    items: list[dict[str, object]] = []
    for item in lesson.evidence:
        if isinstance(item, AgentReport):
            items.append({"task_id": item.task_id, "session_id": item.session_id})
        elif isinstance(item, OwnerApproval):
            items.append(
                {
                    "approval_id": item.approval_id,
                    "decision": item.decision.value,
                    "subject": _ref_list(item.subject),
                    "others": [_ref_list(ref) for ref in item.others],
                }
            )
        else:
            raise invalid_lesson("this kind of lesson evidence cannot be stored yet")
    return json.dumps(items)


def _evidence(item: Mapping[str, Any]) -> LessonEvidence:
    if "approval_id" not in item:
        return AgentReport(item["task_id"], item["session_id"])
    return OwnerApproval(
        item["approval_id"], LessonDecision(item["decision"]), LessonRef(*item["subject"]),
        tuple(LessonRef(*ref) for ref in item["others"]),
    )


def _merged_json(lesson: Lesson) -> str:
    return json.dumps([_ref_list(ref) for ref in lesson.merged_from])


def _replaced_json(lesson: Lesson) -> str | None:
    return None if lesson.replaced_by is None else json.dumps(_ref_list(lesson.replaced_by))


def _append_step(txn: Txn, step: LessonStep, *refs: str) -> None:
    meta: dict[str, JsonValue] = {
        "lesson_id": step.subject.lesson_id,
        "revision_epoch": step.subject.revision_epoch,
        "revision": step.subject.revision,
        "digest": step.subject.digest,
        "from_state": None if step.from_state is None else step.from_state.value,
        "to_state": step.to_state.value,
        "actor": step.actor.value,
        "reason": step.reason,
    }
    if step.actor is LessonActor.OWNER:
        meta["approval_id"] = step.evidence_ids[0]
    txn.append("lesson.step", actor="system:kernel", owner_id=None, meta=meta, refs=refs)


def _conditions(raw: Mapping[str, JsonValue]) -> LessonConditions:
    families, tools, topics, other = (raw[name] for name in ("os_families", "tools", "topics", "other"))
    if not all(isinstance(value, list) for value in (families, tools, topics, other)):
        raise ValueError("conditions")
    return LessonConditions(
        repo_id=None if raw["repo_id"] is None else str(raw["repo_id"]),
        os_families=tuple(OsFamily(str(item)) for item in families),  # type: ignore[union-attr]
        tools=tuple(str(item) for item in tools),  # type: ignore[union-attr]
        topics=tuple(str(item) for item in topics),  # type: ignore[union-attr]
        other=tuple(str(item) for item in other),  # type: ignore[union-attr]
    )


class _Reader:
    """Reads outside a transaction, so showing a lesson never waits for the write lock. One process on one thread
    writes this store, so nothing changes between two reads."""

    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    @property
    def db(self) -> sqlite3.Connection:
        self._store._check()
        return self._store._db

    def read_held_blob(self, digest: str, *, holder_id: str, holder_kind: str) -> bytes | None:
        return read_held_blob_or_none(
            self.db, self._store.cas, self._policy, digest, holder_kind=holder_kind, holder_id=holder_id,
            now=self._store._os.clock.now(),
        )


def _reads_of(tx: object) -> Txn | _Reader:
    return tx if isinstance(tx, _Reader) else txn_of(tx)


class LessonStore(LessonStorePort, LessonDecisionStorePort):
    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    def current_restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def read(self, lesson_id: str, *, owner_id: str) -> Lesson | None:
        reads = _Reader(self._store, self._policy)
        found = self._select(reads, "lesson_id = ? AND owner_id = ?", (lesson_id, owner_id))
        return None if found is None else found.lesson

    def reader(self) -> object:
        return _Reader(self._store, self._policy)

    def tx_readable(self, tx: object, lesson_id: str, *, owner_id: str) -> Lesson | None:
        return self._readable(_reads_of(tx), "lesson_id = ? AND owner_id = ?", (lesson_id, owner_id))

    def tx_named(self, tx: object, lesson_id: str, *, owner_id: str) -> Lesson | None:
        found = self._select(_reads_of(tx), "lesson_id = ? AND owner_id = ?", (lesson_id, owner_id))
        return None if found is None else found.lesson

    def _readable(self, reads: Txn | _Reader, where: str, params: tuple[object, ...]) -> Lesson | None:
        try:
            found = self._select(reads, where, params)
        except Exception:  # noqa: BLE001 - one lesson that cannot be read must not stop the work of every agent
            log_failure("lesson_not_readable")
            return None
        return None if found is None else found.lesson

    @property
    def os_family(self) -> OsFamily | None:
        return _OS_FAMILIES.get(self._store._os.traits.platform)

    def serving_blocked(self) -> bool:
        return self._policy.is_skill_serving_blocked_by_dr_lock(self.current_restore_epoch())

    def tx_offerable(self, tx: object, owner_id: str, repo_id: str) -> Iterator[Lesson]:
        reads = _reads_of(tx)
        for key in offerable_rows(reads.db, owner_id, repo_id):
            lesson = self._readable(reads, "rowid = ?", key)
            if lesson is not None:
                yield lesson

    def tx_serving_facts(self, tx: object, owner_id: str) -> ServingFacts:
        revoked = (text_key for _lesson_id, text_key in self._policy.lesson_revocation_keys())
        return serving_facts(_reads_of(tx).db, owner_id, revoked)

    def tx_was_handed_out(self, tx: object, task_id: str, ref: LessonRef) -> bool:
        return was_handed_out(_reads_of(tx).db, task_id, ref)

    def tx_handout_counts(self, tx: object, owner_id: str) -> Mapping[str, int]:
        return handout_counts(_reads_of(tx).db, owner_id)

    def tx_record_verdict(
        self, tx: object, lesson: Lesson, verdict: LessonVerdict, source: FeedbackSource, *, now: datetime
    ) -> None:
        record_verdict(txn_of(tx).db, lesson, verdict, source, now)

    def tx_task_repo(self, tx: object, task_id: str) -> str | None:
        row = _reads_of(tx).db.execute("SELECT repo_id FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        return None if row is None else str(row[0])

    def tx_record_handout(self, tx: object, record: ArtifactGetRecord, *, now: datetime) -> None:
        insert_artifact_get(txn_of(tx).db, record, utc_timestamp(now))

    def handouts(self, delivery_id: str) -> tuple[ArtifactGetRecord, ...]:
        try:
            rows = _Reader(self._store, self._policy).db.execute(
                "SELECT result_id, task_id, artifact_id, revision_epoch, revision, level, owner_id, repo_id,"
                " checkout_id, principal_id FROM artifact_get_results WHERE result_id GLOB ? ORDER BY rowid",
                (f"{delivery_id}.*",),
            ).fetchall()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the lessons of a delivery", exc) from exc
        return tuple(ArtifactGetRecord(*row) for row in rows)

    def transaction(self) -> AbstractContextManager[Txn]:
        return self._store.transaction()

    def tx_check_new_text(self, tx: object, lesson: Lesson) -> None:
        if self._policy.is_quarantined(lesson.body_digest):
            raise invalid_lesson("this text is quarantined")
        taken = self.tx_find_identical(tx, lesson)
        if taken is not None and taken.ref.lesson_id != lesson.lesson_id:
            raise invalid_lesson("an identical lesson already exists")

    def stage_body(self, lesson: Lesson) -> None:
        self._store.cas.put(lesson.body)

    def needs_no_blob(self, lesson: Lesson) -> bool:
        if self._policy.is_quarantined(lesson.body_digest):
            return True
        with self._store.transaction() as txn:
            return self.tx_find_identical(txn, lesson) is not None

    def tx_find_identical(self, tx: object, lesson: Lesson) -> StoredLesson | None:
        return self._select(txn_of(tx), "owner_id = ? AND duplicate_key = ?", (lesson.owner_id, lesson.duplicate_key))

    def tx_add(self, tx: object, change: LessonChange, *, now: datetime) -> None:
        lesson, txn, stamp = change.lesson, txn_of(tx), utc_timestamp(now)
        if lesson.state is not LessonState.CANDIDATE:
            raise invalid_lesson("a new lesson starts as a candidate")
        evidence, merged = _evidence_json(lesson), _merged_json(lesson)
        txn.hold(lesson.body_digest, _HOLDER_KIND, lesson.lesson_id, RetentionClass.DURABLE, None)
        self._write(
            txn,
            f"INSERT INTO lessons ({_COLUMNS}, text_key, created_at, updated_at) VALUES ({', '.join('?' * 15)})",
            (
                lesson.lesson_id, lesson.owner_id, lesson.kind.value, lesson.state.value, lesson.revision_epoch,
                lesson.revision, lesson.ref.digest, lesson.duplicate_key, lesson.body_digest, evidence, merged,
                None, lesson.text_key, stamp, stamp,
            ),
        )
        for step in change.steps:
            _append_step(txn, step, lesson.body_digest)

    def tx_merge(self, tx: object, before: Lesson, merged: Lesson, *, now: datetime) -> None:
        if (merged.ref, merged.state, merged.owner_id) != (before.ref, before.state, before.owner_id):
            raise invalid_lesson("a merge keeps the text and the state")
        self._replace(txn_of(tx), before, merged, now)

    def tx_owned(self, tx: object, owner_id: str) -> OwnedLessons:
        txn, readable, damaged = txn_of(tx), [], []
        for row in self._rows(txn, "owner_id = ?", (owner_id,)):
            try:
                lesson = self._decode(txn, row).lesson
            except _TextLost:
                if not self._policy.is_lesson_revoked(row[0]):
                    damaged.append(str(row[0]))
                continue
            if lesson is not None:
                readable.append(lesson)
        return OwnedLessons(tuple(readable), tuple(damaged))

    def finish_revocations(self, now: datetime) -> None:
        """Mark every lesson revoked that only the policy store lists as revoked: the process died between the two
        stores, or this store was restored to an earlier time. Without it, a later loss of the policy store would
        bring the lesson back. Lost text is no obstacle. This is repair work at every start: whatever goes wrong is
        logged and left for the next start, because the lesson is read as revoked all the same."""
        try:
            revoked = self._policy.lesson_revocation_keys()
        except Exception:  # noqa: BLE001 - logged; the store must open
            log_failure("lesson_revocations_not_read")
            return
        for lesson_id, text_key in revoked:
            try:
                with self._store.transaction() as txn:
                    self._finish_revocation(txn, lesson_id, text_key, now)
            except Exception:  # noqa: BLE001 - logged; the store must open
                log_failure("lesson_revocation_not_finished")

    def _finish_revocation(self, txn: Txn, lesson_id: str, text_key: str, now: datetime) -> None:
        row = txn.db.execute(
            "SELECT state, revision_epoch, revision, digest FROM lessons WHERE lesson_id = ? AND state != ?",
            (lesson_id, LessonState.REVOKED.value),
        ).fetchone()
        if row is None:
            return
        step = LessonStep(
            LessonRef(lesson_id, *row[1:]), LessonState(row[0]), LessonState.REVOKED, LessonActor.POLICY,
            _FINISHED_REVOCATION, (),
        )
        self._write(
            txn,
            "UPDATE lessons SET state = ?, replaced_by_json = NULL, text_key = ?, updated_at = ? WHERE lesson_id = ?",
            (LessonState.REVOKED.value, text_key, utc_timestamp(now), lesson_id),
        )
        _append_step(txn, step)

    def tx_apply(self, tx: object, before: Lesson, change: LessonChange, *, now: datetime) -> None:
        after, txn = change.lesson, txn_of(tx)
        if (after.lesson_id, after.owner_id, after.kind) != (before.lesson_id, before.owner_id, before.kind):
            raise invalid_lesson("a decision keeps the identity of the lesson")
        if after.body_digest != before.body_digest:
            # The text of the earlier revision stays held, so nothing is erased by narrowing.
            txn.hold(after.body_digest, _HOLDER_KIND, after.lesson_id, RetentionClass.DURABLE, None)
        self._replace(txn, before, after, now)
        for step in change.steps:
            _append_step(txn, step, after.body_digest)

    def tx_work_on(
        self, tx: object, reports: Sequence[AgentReport], owner_id: str
    ) -> tuple[CapturedStretch, ...]:
        return captured_work(txn_of(tx), reports, owner_id)

    def _replace(self, txn: Txn, before: Lesson, after: Lesson, now: datetime) -> None:
        """Compare and set. A lesson revoked by the policy store may still have an older state in its row."""
        changed = self._write(
            txn,
            "UPDATE lessons SET state = ?, revision_epoch = ?, revision = ?, digest = ?, duplicate_key = ?,"
            " body_digest = ?, evidence_json = ?, merged_from_json = ?, replaced_by_json = ?, text_key = ?,"
            " updated_at = ?"
            " WHERE lesson_id = ? AND revision_epoch = ? AND revision = ? AND digest = ? AND evidence_json = ?"
            " AND merged_from_json = ? AND (state = ? OR ?)",
            (
                after.state.value, after.revision_epoch, after.revision, after.ref.digest, after.duplicate_key,
                after.body_digest, _evidence_json(after), _merged_json(after), _replaced_json(after),
                after.text_key, utc_timestamp(now),
                before.lesson_id, before.revision_epoch, before.revision, before.ref.digest, _evidence_json(before),
                _merged_json(before), before.state.value, before.state is LessonState.REVOKED,
            ),
        )
        if changed != 1:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "the lesson changed since it was read")

    @staticmethod
    def _write(txn: Txn, sql: str, params: tuple[object, ...]) -> int:
        try:
            return txn.db.execute(sql, params).rowcount
        except sqlite3.Error as exc:
            raise sqlite_error("cannot write the lesson", exc) from exc

    def _select(self, txn: Txn | _Reader, where: str, params: tuple[object, ...]) -> StoredLesson | None:
        return next((self._decode(txn, row) for row in self._rows(txn, where, params, limit=1)), None)

    @staticmethod
    def _rows(
        txn: Txn | _Reader, where: str, params: tuple[object, ...], *, limit: int = -1
    ) -> list[tuple[Any, ...]]:
        try:
            return txn.db.execute(
                f"SELECT {_COLUMNS} FROM lessons WHERE {where} ORDER BY created_at, lesson_id LIMIT ?",
                (*params, limit),
            ).fetchall()
        except sqlite3.Error as exc:
            if "decode to UTF-8" in str(exc):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a stored lesson is not text") from exc
            raise sqlite_error("cannot read the lessons", exc) from exc

    def _decode(self, txn: Txn | _Reader, row: tuple[Any, ...]) -> StoredLesson:
        (
            lesson_id, owner_id, kind, state, epoch, revision, digest, duplicate_key, body_digest, evidence, merged,
            replaced_by,
        ) = row
        try:
            ref = LessonRef(lesson_id, epoch, revision, digest)
            raw = txn.read_held_blob(body_digest, holder_id=lesson_id, holder_kind=_HOLDER_KIND)
            if raw is None:
                # Lesson text never expires, and an erasure releases all of it. This store remembers the release when
                # the policy store alone is restored to a time before the erasure.
                held = held_digests(txn.db, _HOLDER_KIND, lesson_id)
                if (
                    not held
                    or self._policy.is_tombstoned(_HOLDER_KIND, lesson_id)
                    or self._policy.is_quarantined(body_digest)
                ):
                    return StoredLesson(ref, None)
                if body_digest in held:
                    raise _TextLost(ErrorCode.INTEGRITY_FAILURE, f"the text of lesson {lesson_id} is lost")
                raise _corrupt(str(lesson_id))
            body = json.loads(raw)
            lesson = Lesson(
                lesson_id=lesson_id,
                revision_epoch=epoch,
                revision=revision,
                owner_id=owner_id,
                kind=LessonKind(kind),
                title=body["title"],
                content=body["content"],
                conditions=_conditions(body["conditions"]),
                state=LessonState(state),
                evidence=tuple(_evidence(item) for item in json.loads(evidence)),
                merged_from=tuple(LessonRef(*item) for item in json.loads(merged)),
                replaced_by=None if replaced_by is None else LessonRef(*json.loads(replaced_by)),
            )
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise _corrupt(str(lesson_id)) from exc
        except BrainError as exc:
            if exc.code is ErrorCode.INVALID_INPUT:
                raise _corrupt(str(lesson_id)) from exc
            raise
        if lesson.ref != ref or lesson.duplicate_key != duplicate_key:
            raise _corrupt(str(lesson_id))
        if self._policy.is_lesson_revoked(lesson.lesson_id):
            lesson = replace(lesson, state=LessonState.REVOKED, replaced_by=None)
        return StoredLesson(ref, lesson)


__all__ = ["LessonStore"]
