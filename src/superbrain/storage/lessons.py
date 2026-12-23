"""Lesson repository over store v15: one row per lesson, its text as a held blob, each state change in the ledger.

This version stores what step 3 of SP5 can produce: candidates with agent reports. Any other state or evidence is
refused, because it needs records that do not exist yet (an approval, and a revocation that survives a restore).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.lesson_store import LessonStorePort, StoredLesson
from superbrain.ports.lessons import (
    AgentReport,
    Lesson,
    LessonChange,
    LessonConditions,
    LessonKind,
    LessonRef,
    LessonState,
    OsFamily,
    invalid_lesson,
)
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage._skill_models import txn_of
from superbrain.storage.cas import held_digests
from superbrain.storage.errors import sqlite_error
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import Txn, utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store

_HOLDER_KIND = "lesson"
_COLUMNS = (
    "lesson_id, owner_id, kind, state, revision_epoch, revision, digest, duplicate_key, body_digest,"
    " evidence_json, merged_from_json"
)


def _corrupt(lesson_id: str) -> BrainError:
    return BrainError(ErrorCode.INTEGRITY_FAILURE, f"stored lesson {lesson_id} is not consistent")


def _evidence_json(lesson: Lesson) -> str:
    reports: list[dict[str, str]] = []
    for item in lesson.evidence:
        if not isinstance(item, AgentReport):
            raise invalid_lesson("this kind of lesson evidence cannot be stored yet")
        reports.append({"task_id": item.task_id, "session_id": item.session_id})
    return json.dumps(reports)


def _merged_json(lesson: Lesson) -> str:
    return json.dumps([[ref.lesson_id, ref.revision_epoch, ref.revision, ref.digest] for ref in lesson.merged_from])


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


class LessonStore(LessonStorePort):
    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    def current_restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def read(self, lesson_id: str, *, owner_id: str) -> Lesson | None:
        """The lesson, or ``None`` when this owner has none by that ID or its text was erased or quarantined."""
        with self._store.transaction() as txn:
            found = self._select(txn, "lesson_id = ? AND owner_id = ?", (lesson_id, owner_id))
        return None if found is None else found.lesson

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
            raise invalid_lesson("a lesson in this state cannot be stored yet")
        evidence, merged = _evidence_json(lesson), _merged_json(lesson)
        txn.hold(lesson.body_digest, _HOLDER_KIND, lesson.lesson_id, RetentionClass.DURABLE, None)
        self._write(
            txn,
            f"INSERT INTO lessons ({_COLUMNS}, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                lesson.lesson_id, lesson.owner_id, lesson.kind.value, lesson.state.value, lesson.revision_epoch,
                lesson.revision, lesson.ref.digest, lesson.duplicate_key, lesson.body_digest, evidence, merged,
                stamp, stamp,
            ),
        )
        for step in change.steps:
            txn.append(
                "lesson.step",
                actor="system:kernel",
                owner_id=None,
                meta={
                    "lesson_id": step.subject.lesson_id,
                    "revision_epoch": step.subject.revision_epoch,
                    "revision": step.subject.revision,
                    "digest": step.subject.digest,
                    "from_state": None if step.from_state is None else step.from_state.value,
                    "to_state": step.to_state.value,
                    "actor": step.actor.value,
                    "reason": step.reason,
                },
                refs=(lesson.body_digest,),
            )

    def tx_merge(self, tx: object, before: Lesson, merged: Lesson, *, now: datetime) -> None:
        txn = txn_of(tx)
        if (merged.ref, merged.state, merged.owner_id) != (before.ref, before.state, before.owner_id):
            raise invalid_lesson("a merge keeps the text and the state")
        changed = self._write(
            txn,
            "UPDATE lessons SET evidence_json = ?, merged_from_json = ?, updated_at = ?"
            " WHERE lesson_id = ? AND digest = ? AND state = ? AND evidence_json = ? AND merged_from_json = ?",
            (
                _evidence_json(merged), _merged_json(merged), utc_timestamp(now),
                before.lesson_id, before.ref.digest, before.state.value, _evidence_json(before), _merged_json(before),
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

    def _select(self, txn: Txn, where: str, params: tuple[object, ...]) -> StoredLesson | None:
        try:
            row = txn.db.execute(
                f"SELECT {_COLUMNS} FROM lessons WHERE {where} ORDER BY created_at, lesson_id LIMIT 1", params
            ).fetchone()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the lessons", exc) from exc
        if row is None:
            return None
        lesson_id, owner_id, kind, state, epoch, revision, digest, duplicate_key, body_digest, evidence, merged = row
        try:
            ref = LessonRef(lesson_id, epoch, revision, digest)
            raw = txn.read_held_blob(body_digest, holder_id=lesson_id, holder_kind=_HOLDER_KIND)
            if raw is None:
                # Lesson text never expires, so only an erasure releases it. This store remembers the release when the
                # policy store alone is restored to a time before the erasure (after two restores: F24).
                if (
                    self._policy.is_tombstoned(_HOLDER_KIND, lesson_id)
                    or self._policy.is_quarantined(body_digest)
                    or body_digest not in held_digests(txn.db, _HOLDER_KIND, lesson_id)
                ):
                    return StoredLesson(ref, None)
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
                evidence=tuple(AgentReport(item["task_id"], item["session_id"]) for item in json.loads(evidence)),
                merged_from=tuple(LessonRef(*item) for item in json.loads(merged)),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise _corrupt(str(lesson_id)) from exc
        except BrainError as exc:
            if exc.code is ErrorCode.INVALID_INPUT:
                raise _corrupt(str(lesson_id)) from exc
            raise
        if lesson.ref != ref or lesson.duplicate_key != duplicate_key:
            raise _corrupt(str(lesson_id))
        return StoredLesson(ref, lesson)


__all__ = ["LessonStore"]
