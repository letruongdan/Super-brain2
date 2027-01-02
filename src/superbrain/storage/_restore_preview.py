"""What the owner has to see, and who may sign, before a restore."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from superbrain.core._kernel_approval import SignerRecord
from superbrain.core.errors import BrainError
from superbrain.ports.lessons import LessonState
from superbrain.ports.maintenance import RevivedLesson
from superbrain.storage import _policy_approvals
from superbrain.storage.errors import sqlite_error
from superbrain.storage.layout import DataRoot
from superbrain.storage.sqlite import open_immutable, open_readonly

__all__ = ["live_trust_generation", "restore_signers", "revived_lessons"]


def live_trust_generation(root: DataRoot) -> int | None:
    """Of the live policy store; ``None`` if there is none that can be relied on, so that only a backup helps."""
    if not os.path.lexists(root.policy_db):
        return None
    try:
        with closing(open_readonly(root.policy_db)) as db:
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                return None  # what it still says about removals may be only a part
            row = db.execute("SELECT generation FROM trust WHERE id = 1").fetchone()
            return int(row[0]) if row is not None and type(row[0]) is int else None
    except (BrainError, sqlite3.Error):
        return None


def _states(db: sqlite3.Connection) -> dict[str, str] | None:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lessons'").fetchone() is None:
        return None
    return {str(lesson_id): str(state) for lesson_id, state in db.execute("SELECT lesson_id, state FROM lessons")}


def revived_lessons(root: DataRoot, backup: Path) -> tuple[RevivedLesson, ...] | None:
    """The lessons in use in ``backup`` that are out of use now; ``None`` if the live store cannot be read.

    A revoked one is not among them: the policy store keeps it revoked through a restore of the main store.
    """
    with closing(open_immutable(backup / "brain.db")) as db:
        then = _states(db)
    if then is None:
        return ()  # made before there were lessons: none can come back
    try:
        with closing(open_readonly(root.store_db)) as db:
            whole = db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            now = _states(db) if whole else None  # what a damaged one still says may be only a part
    except (BrainError, sqlite3.Error):
        return None
    if now is None:
        return None
    out = (LessonState.ACTIVE.value, LessonState.REVOKED.value)
    return tuple(
        RevivedLesson(lesson_id, now[lesson_id])
        for lesson_id, state in sorted(then.items())
        if state == LessonState.ACTIVE.value and lesson_id in now and now[lesson_id] not in out
    )


def restore_signers(root: DataRoot, backup: Path) -> tuple[SignerRecord, ...]:
    """Who may sign: the signers of the live policy store, or of the backup when that store is what is broken.

    ``backup`` must have passed the preview, which verifies it: who may sign is not read from an unchecked folder.
    """
    alive = live_trust_generation(root) is not None
    try:
        with closing(open_readonly(root.policy_db) if alive else open_immutable(backup / "policy.db")) as db:
            return _policy_approvals.active_signers(db)
    except sqlite3.Error as exc:
        raise sqlite_error("cannot read the signers", exc) from exc
