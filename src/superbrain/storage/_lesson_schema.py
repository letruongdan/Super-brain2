"""Lesson tables (spec 8.3): store v15 and v16 (``lessons``), v17 (``lesson_feedback``), policy v13
(``lesson_revocations``), and the ``lesson.step`` ledger kind."""

from __future__ import annotations

import sqlite3

from superbrain.ports.lesson_store import LessonVerdict
from superbrain.ports.lessons import LessonActor, LessonState
from superbrain.storage.kinds import EntryKind, FieldType
from superbrain.storage.schema import Migration

_STATES = frozenset(state.value for state in LessonState)

KERNEL_LESSON_KINDS: tuple[EntryKind, ...] = (
    EntryKind(
        "lesson.step",
        2,  # v2 (store v16) names the approval behind an owner's step
        {
            "lesson_id": FieldType.UUID,
            "revision_epoch": FieldType.INT,
            "revision": FieldType.INT,
            "digest": FieldType.DIGEST,
            "from_state": FieldType.ENUM,
            "to_state": FieldType.ENUM,
            "actor": FieldType.ENUM,
            "reason": FieldType.OPAQUE_ID,
            "approval_id": FieldType.UUID,
        },
        {"from_state": _STATES, "to_state": _STATES, "actor": frozenset(actor.value for actor in LessonActor)},
        nullable=frozenset({"from_state"}),
        optional=frozenset({"approval_id"}),
    ),
)
"""One entry for each state change. The current state is in ``lessons``, written in the same transaction."""


def apply_lesson_store_v15(db: sqlite3.Connection) -> None:
    """One row per lesson. Title, content and conditions are one blob held by ``(lesson, lesson_id)``, so quarantine,
    tombstones, backup and garbage collection treat lesson text like every other stored text."""
    states = ", ".join(f"'{state.value}'" for state in LessonState)
    db.execute(
        "CREATE TABLE IF NOT EXISTS lessons ("
        "lesson_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "kind TEXT NOT NULL, "
        f"state TEXT NOT NULL CHECK (state IN ({states})), "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "duplicate_key TEXT NOT NULL, "
        "body_digest TEXT NOT NULL, "
        "evidence_json TEXT NOT NULL, "
        "merged_from_json TEXT NOT NULL, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_lessons_duplicate ON lessons (owner_id, duplicate_key, created_at)")


def apply_lesson_store_v16(db: sqlite3.Connection) -> None:
    """``replaced_by_json`` is the lesson that replaced a superseded one: ``[lesson_id, revision_epoch, revision,
    digest]``. ``text_key`` is empty for a row not written since v15; no such lesson has been decided on."""
    present = {str(row[1]) for row in db.execute("PRAGMA table_info(lessons)")}
    for column in ("replaced_by_json", "text_key"):
        if column not in present:
            db.execute(f"ALTER TABLE lessons ADD COLUMN {column} TEXT")


def apply_lesson_store_v17(db: sqlite3.Connection) -> None:
    """What the agent of one task said about one lesson revision it had received. Rows are only added, one for each
    task and verdict. ``source_id`` is the outcome or episode that said it."""
    verdicts = ", ".join(f"'{verdict.value}'" for verdict in LessonVerdict)
    db.execute(
        "CREATE TABLE IF NOT EXISTS lesson_feedback ("
        "lesson_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "task_id TEXT NOT NULL, "
        f"verdict TEXT NOT NULL CHECK (verdict IN ({verdicts})), "
        "text_key TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "harness_id TEXT NOT NULL, "
        "source_id TEXT NOT NULL, "
        "created_at TEXT NOT NULL, "
        "PRIMARY KEY (lesson_id, revision_epoch, revision, task_id, verdict))"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_artifact_get_results_task ON artifact_get_results (task_id, artifact_id)"
    )


def _policy_v12(db: sqlite3.Connection) -> None:
    """Policy store v12 capability fence paired with store v15 for cross-store restore protection."""


def apply_lesson_policy_v13(db: sqlite3.Connection) -> None:
    """Revoked lessons, written once and never changed. This row alone makes the lesson revoked, whatever state the
    main store has, so neither a crash between the two stores nor a restore of the main store can revive it.
    ``text_key`` recognizes the same claim under a new lesson ID."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS lesson_revocations ("
        "lesson_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "text_key TEXT NOT NULL, "
        "approval_id TEXT NOT NULL, "
        "revoked_at TEXT NOT NULL)"
    )


def _policy_v14(db: sqlite3.Connection) -> None:
    """Policy store v14 capability fence paired with store v17 for cross-store restore protection."""


LESSON_STORE_MIGRATIONS: tuple[Migration, ...] = (
    Migration(to_version=15, min_reader_version=15, apply=apply_lesson_store_v15),
    Migration(to_version=16, min_reader_version=16, apply=apply_lesson_store_v16),
    Migration(to_version=17, min_reader_version=17, apply=apply_lesson_store_v17),
)
LESSON_POLICY_MIGRATIONS: tuple[Migration, ...] = (
    Migration(to_version=12, min_reader_version=12, apply=_policy_v12),
    Migration(to_version=13, min_reader_version=13, apply=apply_lesson_policy_v13),
    Migration(to_version=14, min_reader_version=14, apply=_policy_v14),
)


__all__ = [
    "KERNEL_LESSON_KINDS",
    "LESSON_POLICY_MIGRATIONS",
    "LESSON_STORE_MIGRATIONS",
    "apply_lesson_policy_v13",
    "apply_lesson_store_v15",
    "apply_lesson_store_v16",
    "apply_lesson_store_v17",
]
