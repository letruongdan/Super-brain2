"""Read every skill revision and lesson of the main store, of every owner, for ``brain recover``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from typing import Any

from superbrain.core._kernel_skills import SkillRef
from superbrain.core.errors import BrainError
from superbrain.core.incidents import log_failure
from superbrain.ports.lessons import LessonRef
from superbrain.ports.recovery import KnownLesson, KnownSkill
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.errors import sqlite_error
from superbrain.storage.lessons import LessonStore
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store

_SKILLS = (
    "SELECT skill_id, revision_epoch, revision, digest, owner_id, title, status, l1_ref, resources_json"
    " FROM skill_revisions ORDER BY title, skill_id, revision_epoch, revision"
)
_LESSONS = (
    "SELECT lesson_id, revision_epoch, revision, digest, owner_id, state, text_key, body_digest"
    " FROM lessons ORDER BY created_at, lesson_id"
)


class RecoveryReader:
    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy
        self._lessons = LessonStore(store, policy)

    def restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def skills(self) -> tuple[KnownSkill, ...]:
        return tuple(
            KnownSkill(
                SkillRef(skill_id, epoch, revision, digest), owner_id, title, status,
                (("SKILL.md", l1_ref), *((item["relpath"], item["digest"]) for item in json.loads(resources))),
            )
            for skill_id, epoch, revision, digest, owner_id, title, status, l1_ref, resources in self._rows(_SKILLS)
        )

    def lessons(self) -> tuple[KnownLesson, ...]:
        return tuple(self._lesson(row) for row in self._rows(_LESSONS))

    def _lesson(self, row: Sequence[Any]) -> KnownLesson:
        lesson_id, epoch, revision, digest, owner_id, state, text_key, body_digest = row
        ref = LessonRef(lesson_id, epoch, revision, digest)
        erased, title = False, None
        try:
            lesson = self._lessons.read(ref.lesson_id, owner_id=str(owner_id))
        except BrainError:  # still listed: the owner may want to drop it, and its row says which lesson it is
            log_failure("recover_lesson_not_readable")
        else:
            erased = lesson is None
            if lesson is not None:
                title, text_key = lesson.title, lesson.text_key
        return KnownLesson(
            ref, str(owner_id), str(state), title, str(text_key or body_digest), str(body_digest), erased
        )

    def _rows(self, sql: str) -> list[tuple[Any, ...]]:
        try:
            return self._store._db.execute(sql).fetchall()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the main store", exc) from exc


__all__ = ["RecoveryReader"]
