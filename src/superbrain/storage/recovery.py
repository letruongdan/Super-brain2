"""Read every skill revision and lesson of the main store, of every owner, for ``brain recover``."""

from __future__ import annotations

import contextlib
import json
import shutil
import sqlite3
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from superbrain.core._kernel_skills import SkillRef
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.ports.lesson_store import ServingFacts
from superbrain.ports.lessons import LessonRef
from superbrain.ports.os import OsAdapters
from superbrain.ports.recovery import KnownLesson, KnownSkill
from superbrain.storage._policy_skills_schema import check_dr_lock_rows, query_dr_locks
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.errors import sqlite_error
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS
from superbrain.storage.layout import DataRoot
from superbrain.storage.lessons import LessonStore
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.schema import ensure_readable, read_schema_info
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store

_FIRST_POLICY_WITH_LOCKS = 9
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

    def serving_facts(self, owner_id: str) -> ServingFacts:
        return self._lessons.tx_serving_facts(self._lessons.reader(), owner_id)

    def _lesson(self, row: Sequence[Any]) -> KnownLesson:
        lesson_id, epoch, revision, digest, owner_id, state, text_key, body_digest = row
        try:
            lesson = self._lessons.read(str(lesson_id), owner_id=str(owner_id))
        except BrainError:  # still listed: its row says which lesson it is
            log_failure("recover_lesson_not_readable")
            lesson = None
        # Rows older than schema 16 may have no key. A stored one is never worked out again: it may be the one an
        # earlier recovery had to fall back on.
        key = text_key or (body_digest if lesson is None else lesson.text_key)
        return KnownLesson(
            LessonRef(lesson_id, epoch, revision, digest), str(owner_id), str(state), lesson, str(key), str(body_digest)
        )

    def _rows(self, sql: str) -> list[tuple[Any, ...]]:
        try:
            return self._store._db.execute(sql).fetchall()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the main store", exc) from exc


def read_recovery_lock(root: DataRoot, os_: OsAdapters) -> bool:
    """Whether skills and lessons are locked, for a store that no daemon has open. Changes no file."""
    scratch = None
    try:
        scratch = Path(tempfile.mkdtemp(prefix="sb-recovery-", dir=os_.traits.resolved_temp_dir()))
        for path in (root.policy_db, root.store_db):
            os_.paths.reject_links(path)
        store = read_schema_info(root.store_db, scratch_dir=scratch)
        policy = read_schema_info(root.policy_db, scratch_dir=scratch)
        if store is None or policy is None:
            raise BrainError(ErrorCode.NOT_FOUND, "a store is missing")
        ensure_readable(policy, KERNEL_POLICY_MIGRATIONS)
        if policy.schema_version < _FIRST_POLICY_WITH_LOCKS:
            return False
        with contextlib.closing(open_readonly(root.policy_db, scratch_dir=scratch)) as db:
            db.execute("SELECT 1 FROM skill_block_reconcile_locks LIMIT 1")  # a store without it is damaged
            locks = query_dr_locks(db)
        return check_dr_lock_rows(locks, read_restore_epoch(root, schema_version=store.schema_version, os_=os_))
    except (sqlite3.Error, OSError, ValueError) as exc:
        raise BrainError(ErrorCode.IO_ERROR, "cannot read the recovery lock") from exc
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


__all__ = ["RecoveryReader", "read_recovery_lock"]
