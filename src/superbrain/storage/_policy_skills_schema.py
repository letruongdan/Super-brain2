"""Policy v9 skill DDL, dataclasses, queries, activation-grant & restore carry-forward helpers (SP3-2)."""

from __future__ import annotations

import json
import os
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
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.sqlite import open_readonly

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
    "state, end_reason, opened_at, ended_at"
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
) -> SkillActivationGrantRecord:
    apply_policy_v9(db)
    if db.execute("SELECT 1 FROM skill_activation_grants WHERE approval_id = ?", (approval_id,)).fetchone():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill activation grant already exists for approval")
    grant_id = new_id()
    stamp = utc_timestamp(now)
    base_ref_json = None if base_ref is None else canonical_json(base_ref.to_dict()).decode("utf-8")
    db.execute(
        f"INSERT INTO skill_activation_grants ({_ACT_GRANT_COLS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', NULL, ?, NULL)",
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


def _same_db_path(candidate: Path, expected: Path) -> bool:
    try:
        if os.path.lexists(candidate) and os.path.lexists(expected):
            return os.path.samefile(candidate, expected)
    except OSError:
        return False
    return candidate.resolve() == expected.resolve()


def _resolve_epoch_from_store_dir(store_dir: Path | None, *, sch_ver: int) -> int:
    if store_dir is None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot resolve restore_epoch without on-disk store root")
    return read_restore_epoch(store_dir, schema_version=sch_ver)


def read_live_store_snapshot_details(
    store: object,
    *,
    expected_store_id: str,
    expected_store_db: Path | None = None,
) -> tuple[int, tuple[SkillRef, ...], dict[SkillRef, tuple[str, tuple[str, ...]]]]:
    """Read live main-store epoch & 100% skill snapshot directly from the pinned live ``brain.db``."""
    close_conn = False
    conn: sqlite3.Connection
    store_dir_or_root: object = None
    explicit_ver: int | None = None
    if isinstance(store, sqlite3.Connection):
        if store.in_transaction:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "store connection has uncommitted transaction")
        conn = store
        main_file = ""
        for _seq, name, filename in conn.execute("PRAGMA database_list").fetchall():
            if str(name) == "main" and isinstance(filename, str):
                main_file = filename
                break
        if not main_file:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store connection must target live on-disk brain.db")
        cand_path = Path(main_file)
        if expected_store_db is not None and not _same_db_path(cand_path, expected_store_db):
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store connection does not target live brain.db")
        store_dir_or_root = cand_path.parent
    elif isinstance(store, Path):
        if expected_store_db is not None and not _same_db_path(store, expected_store_db):
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store path does not target live brain.db")
        conn = open_readonly(store)
        close_conn = True
        store_dir_or_root = store.parent
    else:
        root = getattr(store, "root", None)
        store_db_path = getattr(root, "store_db", None)
        if not isinstance(store_db_path, Path):
            raise BrainError(ErrorCode.INVALID_INPUT, "store must expose root.store_db, Path, or Connection")
        if expected_store_db is not None and not _same_db_path(store_db_path, expected_store_db):
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store object does not target live brain.db")
        conn = open_readonly(store_db_path)
        close_conn = True
        store_dir_or_root = root if hasattr(root, "restore_epoch_path") else store_db_path.parent
        explicit_ver = int(getattr(store, "schema_version", 12))
    try:
        has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
        if has_meta is None:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store missing meta table")
        sid_row = conn.execute("SELECT value FROM meta WHERE key = 'store_id'").fetchone()
        if sid_row is None or str(sid_row[0]) != expected_store_id:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "store_id mismatch")
        if explicit_ver is None:
            ver_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            explicit_ver = int(str(ver_row[0])) if ver_row is not None else 12
        if hasattr(store_dir_or_root, "restore_epoch_path"):
            live_epoch = read_restore_epoch(store_dir_or_root, schema_version=explicit_ver)  # type: ignore[arg-type]
        else:
            path_dir = store_dir_or_root if isinstance(store_dir_or_root, Path) else None
            live_epoch = _resolve_epoch_from_store_dir(path_dir, sch_ver=explicit_ver)
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_revisions'"
        ).fetchone()
        if has_tbl is None:
            return live_epoch, (), {}
        rows = conn.execute(
            "SELECT skill_id, revision_epoch, revision, digest, l1_ref, resources_json FROM skill_revisions "
            "ORDER BY skill_id, revision_epoch, revision, digest"
        ).fetchall()
        refs: list[SkillRef] = []
        details: dict[SkillRef, tuple[str, tuple[str, ...]]] = {}
        for r in rows:
            ref = SkillRef(
                skill_id=str(r[0]),
                revision_epoch=int(str(r[1])),
                revision=int(str(r[2])),
                digest=str(r[3]),
            )
            res_digests = tuple(
                str(item.get("digest", ""))
                for item in json.loads(str(r[5]))
                if isinstance(item, dict) and item.get("digest")
            )
            refs.append(ref)
            details[ref] = (str(r[4]), res_digests)
        return live_epoch, tuple(refs), details
    finally:
        if close_conn:
            conn.close()
