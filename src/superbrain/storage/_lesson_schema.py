"""Store v15: the ``lessons`` table and the ``lesson.step`` ledger kind (spec 8.3)."""

from __future__ import annotations

import sqlite3

from superbrain.ports.lessons import LessonActor, LessonState
from superbrain.storage.kinds import EntryKind, FieldType

_STATES = frozenset(state.value for state in LessonState)

KERNEL_LESSON_KINDS: tuple[EntryKind, ...] = (
    EntryKind(
        "lesson.step",
        1,
        {
            "lesson_id": FieldType.UUID,
            "revision_epoch": FieldType.INT,
            "revision": FieldType.INT,
            "digest": FieldType.DIGEST,
            "from_state": FieldType.ENUM,
            "to_state": FieldType.ENUM,
            "actor": FieldType.ENUM,
            "reason": FieldType.OPAQUE_ID,
        },
        {"from_state": _STATES, "to_state": _STATES, "actor": frozenset(actor.value for actor in LessonActor)},
        nullable=frozenset({"from_state"}),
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


__all__ = ["KERNEL_LESSON_KINDS", "apply_lesson_store_v15"]
