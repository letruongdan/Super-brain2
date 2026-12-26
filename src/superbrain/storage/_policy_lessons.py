"""Revoked lessons in the policy store (policy v13, spec 8.3): ``PolicyLessonMixin`` and the restore carry-forward."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    ApprovalReceipt,
    canonical_utc,
)
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.ports.lesson_store import LessonRevocation
from superbrain.ports.lessons import LessonRef, LessonState
from superbrain.ports.recovery import LessonDisposition, LessonFate
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage.sqlite import open_readonly

_COLUMNS = "lesson_id, owner_id, revision_epoch, revision, digest, text_key, approval_id, revoked_at"


class PolicyLessonMixin:
    """``PolicyStore`` methods for lessons."""

    def is_lesson_revoked(self: object, lesson_id: str) -> bool:
        sql = "SELECT 1 FROM lesson_revocations WHERE lesson_id = ?"
        return bool(self._query(sql, (lesson_id,)))  # type: ignore[attr-defined]

    def lesson_revocation_keys(self: object) -> list[tuple[str, str]]:
        """``(lesson_id, text_key)`` of every revocation, of every owner, as stored."""
        sql = "SELECT lesson_id, text_key FROM lesson_revocations ORDER BY lesson_id"
        return self._query(sql, ())  # type: ignore[attr-defined,no-any-return]

    def revoked_with_text(self: object, owner_id: str, text_key: str) -> tuple[LessonRef, ...]:
        rows = self._query(  # type: ignore[attr-defined]
            "SELECT lesson_id, revision_epoch, revision, digest FROM lesson_revocations"
            " WHERE owner_id = ? AND text_key = ? ORDER BY lesson_id",
            (owner_id, text_key),
        )
        return tuple(LessonRef(*row) for row in rows)

    def consume_lesson_approval(
        self: object,
        approval: ApprovalMessage,
        *,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        revocation: LessonRevocation | None = None,
    ) -> ApprovalReceipt:
        """Spend the approval of one lesson decision; a revocation is recorded in the same transaction."""
        if approval.action is not ApprovalAction.LESSON_CONFIRM:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval is not about a lesson")
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            now = self._now()  # type: ignore[attr-defined]
            receipt = approvals.consume_approval(
                db,
                approval,
                store_id=self._store_id,  # type: ignore[attr-defined]
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                signer_id=signer_id,
                channel=channel,
                now=now,
                new_sign_count=new_sign_count,
                terminal_eligible=False,
            )
            if revocation is not None:
                ref = revocation.ref
                db.execute(
                    f"INSERT INTO lesson_revocations ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ref.lesson_id, approval.owner_id, ref.revision_epoch, ref.revision, ref.digest,
                        revocation.text_key, receipt.approval_id, canonical_utc(now),
                    ),
                )
        return receipt


def carry_forward_lesson_revocations(live_db: sqlite3.Connection, staged_db: sqlite3.Connection) -> None:
    """Restoring an older policy store keeps every revocation the live one has."""
    for db in (live_db, staged_db):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'lesson_revocations'").fetchone() is None:
            return
    staged_db.executemany(
        f"INSERT OR IGNORE INTO lesson_revocations ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        live_db.execute(f"SELECT {_COLUMNS} FROM lesson_revocations").fetchall(),
    )


def recover_lesson_revocations(store_path: Path, staged_db: sqlite3.Connection) -> None:
    """Restoring without a readable live policy store takes the revocations from the live main store.

    What the main store does not know either (it is damaged too, or the process died between the two stores) is as
    lost as everything else written after the last backup.
    """
    if staged_db.execute("SELECT 1 FROM sqlite_master WHERE name = 'lesson_revocations'").fetchone() is None:
        return
    try:
        store_db = open_readonly(store_path)
        try:
            if "text_key" not in {str(row[1]) for row in store_db.execute("PRAGMA table_info(lessons)")}:
                return
            rows = store_db.execute(
                "SELECT lesson_id, owner_id, revision_epoch, revision, digest, text_key, 'from_main_store', updated_at"
                " FROM lessons WHERE state = 'revoked' AND text_key IS NOT NULL"
            ).fetchall()
        finally:
            store_db.close()
    except (BrainError, sqlite3.Error):
        log_failure("lesson_revocation_recovery")
        return
    staged_db.executemany(
        f"INSERT OR IGNORE INTO lesson_revocations ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
    )


def check_lessons_unchanged(store_db: sqlite3.Connection, answered: Sequence[LessonDisposition]) -> None:
    """Every lesson of the store has exactly one answer, for the revision the store has now."""
    if store_db.execute("SELECT 1 FROM main.sqlite_master WHERE name = 'lessons'").fetchone() is None:
        now: list[tuple[object, ...]] = []
    else:
        now = store_db.execute(
            "SELECT lesson_id, revision_epoch, revision, digest, owner_id, state, body_digest, text_key"
            " FROM main.lessons"
        ).fetchall()
    signed = [
        (r.lesson_id, r.revision_epoch, r.revision, r.digest, item.owner_id, item.state, item.body_digest)
        for item in (answer.lesson for answer in answered) for r in (item.ref,)
    ]
    keys = {str(row[0]): row[7] for row in now}  # none in rows older than schema 16
    if len(signed) != len(now) or set(signed) != {row[:7] for row in now} or any(
        keys[answer.lesson.ref.lesson_id] not in (None, answer.lesson.text_key) for answer in answered
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "the answer does not cover the lessons of the store")


def apply_lesson_answers(
    policy_db: sqlite3.Connection, answered: Sequence[LessonDisposition], *, approval_id: str, stamp: str
) -> None:
    """In the transaction that opens the lock, after its quarantines were written."""
    for answer in answered:
        lesson = answer.lesson
        ref = lesson.ref
        if answer.fate is LessonFate.REVOKED:
            policy_db.execute(
                f"INSERT OR IGNORE INTO lesson_revocations ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ref.lesson_id, lesson.owner_id, ref.revision_epoch, ref.revision, ref.digest, lesson.text_key,
                    approval_id, stamp,
                ),
            )
            continue
        revoked = policy_db.execute(
            "SELECT 1 FROM lesson_revocations WHERE lesson_id = ?", (ref.lesson_id,)
        ).fetchone()
        quarantined = policy_db.execute(
            "SELECT 1 FROM quarantine WHERE digest = ?", (lesson.body_digest,)
        ).fetchone()
        if answer.fate is LessonFate.BLOCKED:
            if quarantined is None and not lesson.erased:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "nothing blocks a lesson that is called blocked")
        elif quarantined is not None or lesson.lesson is None or lesson.state == LessonState.REVOKED:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "a confirmed lesson is blocked or cannot be read")
        if revoked is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "a revoked lesson is not answered as revoked")


__all__ = [
    "PolicyLessonMixin",
    "apply_lesson_answers",
    "carry_forward_lesson_revocations",
    "check_lessons_unchanged",
    "recover_lesson_revocations",
]
