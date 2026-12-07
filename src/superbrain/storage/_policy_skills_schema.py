"""Policy v9/v10 skill DDL, dataclasses, queries, activation-grant & restore carry-forward helpers (SP3-2)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from superbrain.core._kernel_base import (
    is_strict_int,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.storage._policy_skills_snapshot import (
    extract_live_store_snapshot_from_conn,
    hold_live_store_snapshot_lock,
    read_live_store_snapshot_details,
    resolve_canonical_live_store_db,
)
from superbrain.storage.ledger import utc_timestamp

POLICY_V9_TABLES: frozenset[str] = frozenset(
    {
        "skill_revocations",
        "skill_block_reconcile_locks",
        "skill_activation_grants",
    }
)

_SKILL_REV_COLS = (
    "revocation_id, skill_id, revision_epoch, revision, digest, reason, revoked_at, revoked_approval_id, intent_id"
)
DR_LOCK_COLS = (
    "lock_id, state, trigger_reason, created_at, created_trust_generation, approved_restore_epoch, "
    "reconciled_at, reconciled_approval_id, reconciled_trust_generation, snapshot_coverage_digest, "
    "reapplied_revocations, reapplied_quarantines"
)
_ACT_GRANT_COLS = (
    "grant_id, approval_id, skill_id, revision_epoch, revision, digest, family_id, variant_key, "
    "scope, repo_key, trust_generation, expected_restore_epoch, signer_id, base_ref_json, intent_id, "
    "state, end_reason, opened_at, ended_at, grant_action"
)


@dataclass(frozen=True)
class SkillRevocationRecord:
    revocation_id: str
    skill_id: str
    revision_epoch: int
    revision: int
    digest: str
    reason: str
    revoked_at: str
    revoked_approval_id: str | None
    intent_id: str | None


@dataclass(frozen=True)
class SkillBlockReconcileLockRecord:
    lock_id: str
    state: str
    trigger_reason: str
    created_at: str
    created_trust_generation: int
    approved_restore_epoch: int | None
    reconciled_at: str | None
    reconciled_approval_id: str | None
    reconciled_trust_generation: int | None
    snapshot_coverage_digest: str | None
    reapplied_revocations: int
    reapplied_quarantines: int


@dataclass(frozen=True)
class SkillActivationGrantRecord:
    grant_id: str
    approval_id: str
    skill_id: str
    revision_epoch: int
    revision: int
    digest: str
    family_id: str
    variant_key: str
    scope: str
    repo_key: str
    trust_generation: int
    expected_restore_epoch: int
    signer_id: str | None
    base_ref: SkillRef | None
    intent_id: str
    state: str
    end_reason: str | None
    opened_at: str
    ended_at: str | None
    grant_action: str = "skill_activate"


def apply_policy_v9(db: sqlite3.Connection) -> None:
    """Create policy v9 tables (skill revocations, DR reconcile locks, skill activation grants)."""
    existing = {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "skill_revocations" not in existing:
        db.execute(
            "CREATE TABLE skill_revocations ("
            "revocation_id TEXT PRIMARY KEY, "
            "skill_id TEXT NOT NULL, "
            "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
            "revision INTEGER NOT NULL CHECK (revision >= 1), "
            "digest TEXT NOT NULL, "
            "reason TEXT NOT NULL, "
            "revoked_at TEXT NOT NULL, "
            "revoked_approval_id TEXT, "
            "intent_id TEXT, "
            "UNIQUE (skill_id, revision_epoch, revision, digest))"
        )
    if "skill_block_reconcile_locks" not in existing:
        db.execute(
            "CREATE TABLE skill_block_reconcile_locks ("
            "lock_id TEXT PRIMARY KEY, "
            "state TEXT NOT NULL CHECK (state IN ('locked', 'reconciled')), "
            "trigger_reason TEXT NOT NULL, "
            "created_at TEXT NOT NULL, "
            "created_trust_generation INTEGER NOT NULL CHECK (created_trust_generation >= 1), "
            "approved_restore_epoch INTEGER, "
            "reconciled_at TEXT, "
            "reconciled_approval_id TEXT, "
            "reconciled_trust_generation INTEGER, "
            "snapshot_coverage_digest TEXT, "
            "reapplied_revocations INTEGER NOT NULL DEFAULT 0 CHECK (reapplied_revocations >= 0), "
            "reapplied_quarantines INTEGER NOT NULL DEFAULT 0 CHECK (reapplied_quarantines >= 0))"
        )
    if "skill_activation_grants" not in existing:
        db.execute(
            "CREATE TABLE skill_activation_grants ("
            "grant_id TEXT PRIMARY KEY, "
            "approval_id TEXT NOT NULL UNIQUE, "
            "skill_id TEXT NOT NULL, "
            "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
            "revision INTEGER NOT NULL CHECK (revision >= 1), "
            "digest TEXT NOT NULL, "
            "family_id TEXT NOT NULL, "
            "variant_key TEXT NOT NULL, "
            "scope TEXT NOT NULL, "
            "repo_key TEXT NOT NULL, "
            "trust_generation INTEGER NOT NULL CHECK (trust_generation >= 1), "
            "expected_restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (expected_restore_epoch >= 0), "
            "signer_id TEXT, "
            "base_ref_json TEXT, "
            "intent_id TEXT NOT NULL DEFAULT '', "
            "state TEXT NOT NULL CHECK (state IN ('active', 'ended')), "
            "end_reason TEXT, "
            "opened_at TEXT NOT NULL, "
            "ended_at TEXT)"
        )


def apply_policy_v10(db: sqlite3.Connection) -> None:
    """Policy v10 upgrade: persist explicit ``grant_action`` fence on ``skill_activation_grants``."""
    cols = {str(r[1]) for r in db.execute("PRAGMA table_info(skill_activation_grants)")}
    if cols and "grant_action" not in cols:
        db.execute(
            "ALTER TABLE skill_activation_grants ADD COLUMN grant_action TEXT NOT NULL DEFAULT 'skill_activate' "
            "CHECK (grant_action IN ('skill_activate', 'reject'))"
        )
    if cols:
        db.execute(
            "UPDATE skill_activation_grants SET grant_action = 'reject' "
            "WHERE intent_id LIKE 'reject:%' AND grant_action = 'skill_activate'"
        )


def _decode_revocation(row: tuple[object, ...]) -> SkillRevocationRecord:
    return SkillRevocationRecord(
        revocation_id=str(row[0]),
        skill_id=str(row[1]),
        revision_epoch=int(str(row[2])),
        revision=int(str(row[3])),
        digest=str(row[4]),
        reason=str(row[5]),
        revoked_at=str(row[6]),
        revoked_approval_id=None if row[7] is None else str(row[7]),
        intent_id=None if row[8] is None else str(row[8]),
    )


def _decode_dr_lock(row: tuple[object, ...]) -> SkillBlockReconcileLockRecord:
    return SkillBlockReconcileLockRecord(
        lock_id=str(row[0]),
        state=str(row[1]),
        trigger_reason=str(row[2]),
        created_at=str(row[3]),
        created_trust_generation=int(str(row[4])),
        approved_restore_epoch=None if row[5] is None else int(str(row[5])),
        reconciled_at=None if row[6] is None else str(row[6]),
        reconciled_approval_id=None if row[7] is None else str(row[7]),
        reconciled_trust_generation=None if row[8] is None else int(str(row[8])),
        snapshot_coverage_digest=None if row[9] is None else str(row[9]),
        reapplied_revocations=int(str(row[10])),
        reapplied_quarantines=int(str(row[11])),
    )


def _decode_activation_grant(row: tuple[object, ...]) -> SkillActivationGrantRecord:
    raw_base = None if row[13] is None else json.loads(str(row[13]))
    base_ref = None if raw_base is None else SkillRef.from_dict(raw_base)
    return SkillActivationGrantRecord(
        grant_id=str(row[0]),
        approval_id=str(row[1]),
        skill_id=str(row[2]),
        revision_epoch=int(str(row[3])),
        revision=int(str(row[4])),
        digest=str(row[5]),
        family_id=str(row[6]),
        variant_key=str(row[7]),
        scope=str(row[8]),
        repo_key=str(row[9]),
        trust_generation=int(str(row[10])),
        expected_restore_epoch=int(str(row[11])),
        signer_id=None if row[12] is None else str(row[12]),
        base_ref=base_ref,
        intent_id=str(row[14]),
        state=str(row[15]),
        end_reason=None if row[16] is None else str(row[16]),
        opened_at=str(row[17]),
        ended_at=None if row[18] is None else str(row[18]),
        grant_action=str(row[19]) if len(row) > 19 else "skill_activate",
    )


def _has_table(db: sqlite3.Connection, table: str) -> bool:
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    return row is not None


def insert_skill_revocation(
    db: sqlite3.Connection,
    *,
    skill_id: str,
    revision_epoch: int,
    revision: int,
    digest: str,
    reason: str = "revoked",
    approval_id: str | None = None,
    now: datetime,
) -> SkillRevocationRecord:
    require_opaque_id(skill_id, label="skill_id")
    require_non_negative_int(revision_epoch)
    require_positive_int(revision)
    require_sha256_digest(digest)
    if not isinstance(reason, str) or not reason:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    existing = db.execute(
        f"SELECT {_SKILL_REV_COLS} FROM skill_revocations "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (skill_id, revision_epoch, revision, digest),
    ).fetchone()
    if existing is not None:
        return _decode_revocation(tuple(existing))
    rev_id = new_id()
    stamp = utc_timestamp(now)
    db.execute(
        f"INSERT INTO skill_revocations ({_SKILL_REV_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
        (rev_id, skill_id, revision_epoch, revision, digest, reason, stamp, approval_id),
    )
    row = db.execute(f"SELECT {_SKILL_REV_COLS} FROM skill_revocations WHERE revocation_id = ?", (rev_id,)).fetchone()
    assert row is not None
    return _decode_revocation(tuple(row))


def query_skill_revoked(
    db: sqlite3.Connection, *, skill_id: str, revision_epoch: int, revision: int, digest: str
) -> bool:
    if not _has_table(db, "skill_revocations"):
        return False
    row = db.execute(
        "SELECT 1 FROM skill_revocations WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (skill_id, revision_epoch, revision, digest),
    ).fetchone()
    return row is not None


def query_skill_revocations(db: sqlite3.Connection) -> tuple[SkillRevocationRecord, ...]:
    if not _has_table(db, "skill_revocations"):
        return ()
    rows = db.execute(f"SELECT {_SKILL_REV_COLS} FROM skill_revocations ORDER BY revoked_at, revocation_id").fetchall()
    return tuple(_decode_revocation(tuple(r)) for r in rows)


def query_dr_locks(db: sqlite3.Connection) -> tuple[SkillBlockReconcileLockRecord, ...]:
    if not _has_table(db, "skill_block_reconcile_locks"):
        return ()
    rows = db.execute(
        f"SELECT {DR_LOCK_COLS} FROM skill_block_reconcile_locks ORDER BY created_at, lock_id"
    ).fetchall()
    return tuple(_decode_dr_lock(tuple(r)) for r in rows)


def check_dr_lock_rows(locks: tuple[SkillBlockReconcileLockRecord, ...], live_restore_epoch: int) -> bool:
    """True when any DR lock is still ``locked`` or reconciled only for a different restore epoch."""
    if not is_strict_int(live_restore_epoch) or live_restore_epoch < 0:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    for lock in locks:
        if lock.state == "locked":
            return True
        if lock.state == "reconciled" and lock.approved_restore_epoch != live_restore_epoch:
            return True
    return False


def carry_forward_skill_policy_from_live(live_db: sqlite3.Connection, staged_db: sqlite3.Connection) -> None:
    """Carry forward ``skill_revocations`` and all ``skill_block_reconcile_locks`` rows from readable live policy."""
    staged_tables = {str(r[0]) for r in staged_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    live_tables = {str(r[0]) for r in live_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "skill_revocations" in staged_tables and "skill_revocations" in live_tables:
        for row in live_db.execute(f"SELECT {_SKILL_REV_COLS} FROM skill_revocations").fetchall():
            staged_db.execute(
                f"INSERT OR IGNORE INTO skill_revocations ({_SKILL_REV_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(row),
            )
    if "skill_block_reconcile_locks" in staged_tables and "skill_block_reconcile_locks" in live_tables:
        for row in live_db.execute(f"SELECT {DR_LOCK_COLS} FROM skill_block_reconcile_locks").fetchall():
            staged_db.execute(
                f"INSERT OR REPLACE INTO skill_block_reconcile_locks ({DR_LOCK_COLS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                tuple(row),
            )


def stage_skill_dr_lock_if_needed(
    staged_db: sqlite3.Connection,
    *,
    live_carry_forward: bool,
    live_path: Path | None,
    stamp: str,
    generation: int,
) -> None:
    """Retire stale active activation grants and ensure a DR lock exists when live policy is not carried forward."""
    staged_tables = {str(r[0]) for r in staged_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "skill_activation_grants" in staged_tables:
        staged_db.execute(
            "UPDATE skill_activation_grants SET state = 'ended', end_reason = 'retired_by_restore', ended_at = ? "
            "WHERE state = 'active'",
            (stamp,),
        )
    if "skill_block_reconcile_locks" not in staged_tables:
        return
    if live_carry_forward and live_path is not None:
        return
    trigger = "corrupt_or_missing_live_policy" if live_path is None or not live_carry_forward else "policy_restore"
    staged_db.execute(
        f"INSERT INTO skill_block_reconcile_locks ({DR_LOCK_COLS}) "
        "VALUES (?, 'locked', ?, ?, ?, NULL, NULL, NULL, NULL, NULL, 0, 0)",
        (new_id(), trigger, stamp, generation),
    )


def open_skill_activation_grant_in_tx(
    db: sqlite3.Connection,
    *,
    approval_id: str,
    ref: SkillRef,
    family_id: str,
    variant_key: str,
    scope: str,
    repo_key: str,
    trust_generation: int,
    expected_restore_epoch: int,
    signer_id: str | None,
    base_ref: SkillRef | None,
    intent_id: str,
    now: datetime,
    grant_action: str = "skill_activate",
) -> SkillActivationGrantRecord:
    if grant_action not in {"skill_activate", "reject"}:
        raise BrainError(ErrorCode.INVALID_INPUT, "grant_action must be 'skill_activate' or 'reject'")
    apply_policy_v9(db)
    apply_policy_v10(db)
    if db.execute("SELECT 1 FROM skill_activation_grants WHERE approval_id = ?", (approval_id,)).fetchone():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill activation grant already exists for approval")
    grant_id = new_id()
    stamp = utc_timestamp(now)
    base_ref_json = None if base_ref is None else canonical_json(base_ref.to_dict()).decode("utf-8")
    db.execute(
        f"INSERT INTO skill_activation_grants ({_ACT_GRANT_COLS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, NULL, ?)",
        (
            grant_id,
            approval_id,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            family_id,
            variant_key,
            scope,
            repo_key,
            trust_generation,
            expected_restore_epoch,
            signer_id,
            base_ref_json,
            intent_id,
            stamp,
            grant_action,
        ),
    )
    row = db.execute(
        f"SELECT {_ACT_GRANT_COLS} FROM skill_activation_grants WHERE grant_id = ?", (grant_id,)
    ).fetchone()
    assert row is not None
    return _decode_activation_grant(tuple(row))


def end_skill_activation_grant_in_tx(
    db: sqlite3.Connection, *, grant_id: str, reason: str = "committed", now: datetime
) -> SkillActivationGrantRecord:
    stamp = utc_timestamp(now)
    cur = db.execute(
        "UPDATE skill_activation_grants SET state = 'ended', end_reason = ?, ended_at = ? "
        "WHERE grant_id = ? AND state = 'active'",
        (reason, stamp, grant_id),
    )
    if cur.rowcount != 1:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill activation grant is not active")
    row = db.execute(
        f"SELECT {_ACT_GRANT_COLS} FROM skill_activation_grants WHERE grant_id = ?", (grant_id,)
    ).fetchone()
    assert row is not None
    return _decode_activation_grant(tuple(row))


def list_skill_activation_grants_in_db(db: sqlite3.Connection) -> tuple[SkillActivationGrantRecord, ...]:
    if not _has_table(db, "skill_activation_grants"):
        return ()
    rows = db.execute(f"SELECT {_ACT_GRANT_COLS} FROM skill_activation_grants ORDER BY opened_at, grant_id").fetchall()
    return tuple(_decode_activation_grant(tuple(r)) for r in rows)


__all__ = [
    "DR_LOCK_COLS",
    "POLICY_V9_TABLES",
    "SkillActivationGrantRecord",
    "SkillBlockReconcileLockRecord",
    "SkillRevocationRecord",
    "apply_policy_v10",
    "apply_policy_v9",
    "carry_forward_skill_policy_from_live",
    "check_dr_lock_rows",
    "end_skill_activation_grant_in_tx",
    "extract_live_store_snapshot_from_conn",
    "hold_live_store_snapshot_lock",
    "insert_skill_revocation",
    "list_skill_activation_grants_in_db",
    "open_skill_activation_grant_in_tx",
    "query_dr_locks",
    "query_skill_revocations",
    "query_skill_revoked",
    "read_live_store_snapshot_details",
    "resolve_canonical_live_store_db",
    "stage_skill_dr_lock_if_needed",
]
