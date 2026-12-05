"""SP3-2 skill pin restore hook and DR lock helpers over ``store v12``."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillStatus
from superbrain.core.errors import BrainError
from superbrain.core.faults import crashpoint
from superbrain.storage._policy_skills import check_dr_lock_rows, query_dr_locks
from superbrain.storage.layout import DataRoot
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly

PIN_COLS = (
    "repo_id, family_id, owner_id, scope, repo_key, variant_key, "
    "skill_id, revision_epoch, revision, digest, pinned_at, pinned_by_principal"
)
PIN_LOSS_COLS = (
    "repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision, lost_digest, "
    "reason, detected_at, detected_restore_epoch, resolved_at, resolved_by_principal"
)


@dataclass(frozen=True)
class SkillPinRecord:
    repo_id: str
    family_id: str
    owner_id: str
    scope: SkillScope
    repo_key: str
    variant_key: str
    ref: SkillRef
    pinned_at: str
    pinned_by_principal: str


@dataclass(frozen=True)
class SkillPinLossRecord:
    repo_id: str
    family_id: str
    lost_ref: SkillRef
    reason: str
    detected_at: str
    detected_restore_epoch: int
    resolved_at: str | None
    resolved_by_principal: str | None


def decode_pin(row: tuple[object, ...]) -> SkillPinRecord:
    return SkillPinRecord(
        repo_id=str(row[0]),
        family_id=str(row[1]),
        owner_id=str(row[2]),
        scope=SkillScope(str(row[3])),
        repo_key=str(row[4]),
        variant_key=str(row[5]),
        ref=SkillRef(
            skill_id=str(row[6]),
            revision_epoch=int(str(row[7])),
            revision=int(str(row[8])),
            digest=str(row[9]),
        ),
        pinned_at=str(row[10]),
        pinned_by_principal=str(row[11]),
    )


def decode_pin_loss(row: tuple[object, ...]) -> SkillPinLossRecord:
    return SkillPinLossRecord(
        repo_id=str(row[0]),
        family_id=str(row[1]),
        lost_ref=SkillRef(
            skill_id=str(row[2]),
            revision_epoch=int(str(row[3])),
            revision=int(str(row[4])),
            digest=str(row[5]),
        ),
        reason=str(row[6]),
        detected_at=str(row[7]),
        detected_restore_epoch=int(str(row[8])),
        resolved_at=None if row[9] is None else str(row[9]),
        resolved_by_principal=None if row[10] is None else str(row[10]),
    )


def is_skill_serving_blocked_by_dr_lock(policy: PolicyStore | sqlite3.Connection, live_restore_epoch: int) -> bool:
    """Return True when policy DR lock blocks skill serving/evaluation for ``live_restore_epoch``."""
    if isinstance(policy, sqlite3.Connection):
        return check_dr_lock_rows(query_dr_locks(policy), live_restore_epoch)
    return policy.is_skill_serving_blocked_by_dr_lock(live_restore_epoch)


def has_table(db: sqlite3.Connection, name: str) -> bool:
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


def _live_pins_and_losses_empty(live_db_path: Path) -> bool:
    try:
        db = open_readonly(live_db_path)
    except (sqlite3.DatabaseError, BrainError):
        return False
    try:
        has_pins = has_table(db, "skill_pins") and db.execute("SELECT 1 FROM skill_pins LIMIT 1").fetchone() is not None
        has_losses = (
            has_table(db, "skill_pin_losses")
            and db.execute("SELECT 1 FROM skill_pin_losses LIMIT 1").fetchone() is not None
        )
        return not has_pins and not has_losses
    except (sqlite3.DatabaseError, BrainError):
        return False
    finally:
        db.close()


class SkillRestoreStageHook:
    """Stage-store hook handling R1-R3 pin preservation and ``skill_pin_losses`` detection before swap."""

    def __init__(self, policy: PolicyStore) -> None:
        self._policy = policy

    def on_stage_store(
        self,
        stage_dir: Path,
        staged_db: sqlite3.Connection,
        *,
        now: datetime,
        restore_epoch: int,
        expired_holders: tuple[tuple[str, str], ...],
        live_db_path: Path | None = None,
    ) -> None:
        _ = expired_holders
        if not (has_table(staged_db, "skill_pins") and has_table(staged_db, "skill_pin_losses")):
            return
        staged_pins = sorted(
            [tuple(r) for r in staged_db.execute(
                f"SELECT {PIN_COLS} FROM skill_pins ORDER BY repo_id, family_id"
            ).fetchall()],
            key=lambda row: (str(row[0]), str(row[1])),
        )
        staged_losses = sorted(
            [tuple(r) for r in staged_db.execute(
                f"SELECT {PIN_LOSS_COLS} FROM skill_pin_losses "
                "ORDER BY repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision, lost_digest"
            ).fetchall()],
            key=lambda row: (str(row[0]), str(row[1]), str(row[2]), int(str(row[3])), int(str(row[4])), str(row[5])),
        )
        target_pins, target_losses = self._compute_target_stage_rows(
            stage_dir=stage_dir,
            staged_db=staged_db,
            live_db_path=live_db_path,
            now=now,
            restore_epoch=restore_epoch,
        )
        if staged_pins == target_pins and staged_losses == target_losses:
            return
        staged_db.execute("BEGIN IMMEDIATE")
        try:
            if staged_pins != target_pins:
                staged_db.execute("DELETE FROM skill_pins")
                for pin_row in target_pins:
                    staged_db.execute(
                        f"INSERT INTO skill_pins ({PIN_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        pin_row,
                    )
            if staged_losses != target_losses:
                staged_db.execute("DELETE FROM skill_pin_losses")
                for loss_row in target_losses:
                    staged_db.execute(
                        f"INSERT INTO skill_pin_losses ({PIN_LOSS_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        loss_row,
                    )
            staged_db.execute("COMMIT")
        except BaseException:
            if staged_db.in_transaction:
                staged_db.execute("ROLLBACK")
            raise
        crashpoint("restoring.store.after_pin_loss_stage")

    def on_drain_store(
        self,
        root: DataRoot,
        policy: PolicyStore,
        *,
        restore_epoch: int,
        expired_holders: tuple[tuple[str, str], ...],
        now: datetime,
    ) -> None:
        _ = root, policy, restore_epoch, expired_holders, now

    def _is_ref_active_and_readable(
        self, staged_db: sqlite3.Connection, stage_dir: Path, row: tuple[object, ...]
    ) -> bool:
        skill_id = str(row[6])
        rev_epoch = int(str(row[7]))
        revision = int(str(row[8]))
        digest = str(row[9])
        if self._policy.is_skill_revoked(
            skill_id=skill_id, revision_epoch=rev_epoch, revision=revision, digest=digest
        ):
            return False
        if self._policy.is_quarantined(digest):
            return False
        rev_row = staged_db.execute(
            "SELECT status, l1_ref, resources_json FROM skill_revisions "
            "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (skill_id, rev_epoch, revision, digest),
        ).fetchone()
        if rev_row is None or str(rev_row[0]) != SkillStatus.ACTIVE.value:
            return False
        l1_ref = str(rev_row[1])
        if self._policy.is_quarantined(l1_ref):
            return False
        if l1_ref.startswith("sha256:"):
            hex_part = l1_ref[7:]
            blob_file = stage_dir / "cas" / hex_part[:2] / hex_part
            if not blob_file.is_file():
                return False
        for item in json.loads(str(rev_row[2])):
            res_dig = str(item.get("digest", ""))
            if not res_dig:
                return False
            if self._policy.is_quarantined(res_dig):
                return False
            if res_dig.startswith("sha256:"):
                r_hex = res_dig[7:]
                if not (stage_dir / "cas" / r_hex[:2] / r_hex).is_file():
                    return False
        return True

    def _compute_target_stage_rows(
        self,
        *,
        stage_dir: Path,
        staged_db: sqlite3.Connection,
        live_db_path: Path | None,
        now: datetime,
        restore_epoch: int,
    ) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
        if live_db_path is None or not os.path.lexists(live_db_path):
            return [], []
        try:
            live_db = open_readonly(live_db_path)
            try:
                has_live_pins = has_table(live_db, "skill_pins")
                has_live_losses = has_table(live_db, "skill_pin_losses")
                live_pins = (
                    live_db.execute(f"SELECT {PIN_COLS} FROM skill_pins ORDER BY repo_id, family_id").fetchall()
                    if has_live_pins
                    else []
                )
                live_losses = (
                    live_db.execute(
                        f"SELECT {PIN_LOSS_COLS} FROM skill_pin_losses "
                        "ORDER BY repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision, lost_digest"
                    ).fetchall()
                    if has_live_losses
                    else []
                )
            finally:
                live_db.close()
        except (sqlite3.DatabaseError, BrainError):
            return [], []

        stamp = utc_timestamp(now)
        loss_by_key: dict[tuple[str, str, str, int, int, str], tuple[object, ...]] = {}
        resolved_keys: set[tuple[str, str, str, int, int, str]] = set()
        for row in live_losses:
            key = (str(row[0]), str(row[1]), str(row[2]), int(str(row[3])), int(str(row[4])), str(row[5]))
            if row[9] is None:
                loss_by_key[key] = tuple(row)
            else:
                resolved_keys.add(key)

        surviving_pins: list[tuple[object, ...]] = []
        for row in live_pins:
            rtuple = tuple(row)
            if self._is_ref_active_and_readable(staged_db, stage_dir, rtuple):
                surviving_pins.append(rtuple)
            else:
                key = (
                    str(rtuple[0]),
                    str(rtuple[1]),
                    str(rtuple[6]),
                    int(str(rtuple[7])),
                    int(str(rtuple[8])),
                    str(rtuple[9]),
                )
                if key not in resolved_keys and key not in loss_by_key:
                    loss_by_key[key] = (
                        key[0],
                        key[1],
                        key[2],
                        key[3],
                        key[4],
                        key[5],
                        "missing_in_restored_snapshot",
                        stamp,
                        restore_epoch,
                        None,
                        None,
                    )

        sorted_pins = sorted(surviving_pins, key=lambda row: (str(row[0]), str(row[1])))
        sorted_losses = [loss_by_key[k] for k in sorted(loss_by_key)]
        return sorted_pins, sorted_losses


def _check_brain_error_import() -> type[BrainError]:
    return BrainError
