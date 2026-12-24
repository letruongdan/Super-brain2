"""Revoked lessons in the policy store (policy v13, spec 8.3): ``PolicyLessonMixin`` and the restore carry-forward."""

from __future__ import annotations

import sqlite3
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
from superbrain.ports.lessons import LessonRef
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage.sqlite import open_readonly

_COLUMNS = "lesson_id, owner_id, revision_epoch, revision, digest, text_key, approval_id, revoked_at"


class PolicyLessonMixin:
    """``PolicyStore`` methods for lessons."""

    def is_lesson_revoked(self: object, lesson_id: str) -> bool:
        sql = "SELECT 1 FROM lesson_revocations WHERE lesson_id = ?"
        return bool(self._query(sql, (lesson_id,)))  # type: ignore[attr-defined]

    def lesson_revocations(self: object) -> tuple[LessonRevocation, ...]:
        """Every revocation, of every owner."""
        rows = self._query(  # type: ignore[attr-defined]
            "SELECT lesson_id, revision_epoch, revision, digest, text_key FROM lesson_revocations ORDER BY lesson_id",
            (),
        )
        return tuple(LessonRevocation(LessonRef(*row[:4]), row[4]) for row in rows)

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


__all__ = ["PolicyLessonMixin", "carry_forward_lesson_revocations", "recover_lesson_revocations"]
