"""SP3-2 skill storage adapter, restore stage hook, and DR lock helper over ``store v12``."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.ids import new_id
from superbrain.core.kernel import (
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.storage._policy_skills import (
    check_dr_lock_rows,
    compute_snapshot_skill_coverage_digest,
    query_dr_locks,
)
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.layout import DataRoot
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store

_PIN_COLS = (
    "repo_id, family_id, owner_id, scope, repo_key, variant_key, "
    "skill_id, revision_epoch, revision, digest, pinned_at, pinned_by_principal"
)
_PIN_LOSS_COLS = (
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


def _decode_pin(row: tuple[object, ...]) -> SkillPinRecord:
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


def _decode_pin_loss(row: tuple[object, ...]) -> SkillPinLossRecord:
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


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    row = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
    return row is not None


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
        if not (_has_table(staged_db, "skill_pins") and _has_table(staged_db, "skill_pin_losses")):
            return
        staged_db.execute("BEGIN IMMEDIATE")
        try:
            if live_db_path is None or not os.path.lexists(live_db_path):
                staged_db.execute("DELETE FROM skill_pins")
                staged_db.execute("DELETE FROM skill_pin_losses")
                staged_db.execute("COMMIT")
            else:
                self._reconcile_live_pins_into_stage(
                    stage_dir=stage_dir,
                    staged_db=staged_db,
                    live_db_path=live_db_path,
                    now=now,
                    restore_epoch=restore_epoch,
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
            "SELECT status, l1_ref FROM skill_revisions "
            "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (skill_id, rev_epoch, revision, digest),
        ).fetchone()
        if rev_row is None or str(rev_row[0]) != SkillStatus.ACTIVE.value:
            return False
        l1_ref = str(rev_row[1])
        if l1_ref.startswith("sha256:"):
            hex_part = l1_ref[7:]
            blob_file = stage_dir / "cas" / hex_part[:2] / hex_part
            if not blob_file.is_file():
                return False
        return True

    def _reconcile_live_pins_into_stage(
        self,
        *,
        stage_dir: Path,
        staged_db: sqlite3.Connection,
        live_db_path: Path,
        now: datetime,
        restore_epoch: int,
    ) -> None:
        live_db = open_readonly(live_db_path)
        try:
            has_live_pins = _has_table(live_db, "skill_pins")
            has_live_losses = _has_table(live_db, "skill_pin_losses")
            live_pins = live_db.execute(f"SELECT {_PIN_COLS} FROM skill_pins").fetchall() if has_live_pins else []
            live_losses = (
                live_db.execute(f"SELECT {_PIN_LOSS_COLS} FROM skill_pin_losses").fetchall() if has_live_losses else []
            )
        finally:
            live_db.close()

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

        staged_db.execute("DELETE FROM skill_pins")
        for pin_row in surviving_pins:
            staged_db.execute(
                f"INSERT INTO skill_pins ({_PIN_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                pin_row,
            )

        staged_db.execute("DELETE FROM skill_pin_losses")
        for loss_row in loss_by_key.values():
            staged_db.execute(
                f"INSERT INTO skill_pin_losses ({_PIN_LOSS_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                loss_row,
            )


class SkillStore:
    """Storage repository for skill families, immutable revisions, heads, pins & pin-losses over ``store v12``."""

    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    def current_restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def _read_conn(self) -> sqlite3.Connection:
        return open_readonly(self._store.root.store_db)

    def list_all_refs(self) -> tuple[SkillRef, ...]:
        conn = self._read_conn()
        try:
            if not _has_table(conn, "skill_revisions"):
                return ()
            rows = conn.execute(
                "SELECT skill_id, revision_epoch, revision, digest FROM skill_revisions "
                "ORDER BY skill_id, revision_epoch, revision, digest"
            ).fetchall()
            return tuple(
                SkillRef(
                    skill_id=str(r[0]),
                    revision_epoch=int(str(r[1])),
                    revision=int(str(r[2])),
                    digest=str(r[3]),
                )
                for r in rows
            )
        finally:
            conn.close()

    def get_status_by_ref(self, ref: SkillRef) -> SkillStatus | None:
        if self._policy.is_skill_revoked(
            skill_id=ref.skill_id,
            revision_epoch=ref.revision_epoch,
            revision=ref.revision,
            digest=ref.digest,
        ):
            return SkillStatus.REVOKED
        if self._policy.is_quarantined(ref.digest):
            return SkillStatus.QUARANTINED
        conn = self._read_conn()
        try:
            row = conn.execute(
                "SELECT status FROM skill_revisions "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
            ).fetchone()
            return None if row is None else SkillStatus(str(row[0]))
        finally:
            conn.close()

    def create_and_activate_revision(
        self,
        *,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        source: SkillSource,
        title: str,
        l0_summary: str,
        skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str]],
        tags: Sequence[str],
        capabilities: Sequence[str],
        principal_id: str,
        approval_id: str,
        now: datetime,
        base_ref: SkillRef | None = None,
    ) -> None:
        stamp = utc_timestamp(now)
        self._store.cas.put(skill_md_bytes)
        l1_ref = digest_bytes(skill_md_bytes)
        l1_holder_id = new_id()
        res_meta: list[dict[str, object]] = []
        res_blobs: list[tuple[str, str]] = []
        for relpath, raw_res, mime in resources:
            self._store.cas.put(raw_res)
            rdig = digest_bytes(raw_res)
            rhid = new_id()
            res_meta.append(
                {
                    "relpath": relpath,
                    "digest": rdig,
                    "holder_id": rhid,
                    "mime_type": mime,
                    "size_bytes": len(raw_res),
                }
            )
            res_blobs.append((rdig, rhid))

        with self._store.transaction() as txn:
            txn.hold(l1_ref, "artifact", l1_holder_id, RetentionClass.DURABLE, None)
            for rdig, rhid in res_blobs:
                txn.hold(rdig, "artifact", rhid, RetentionClass.DURABLE, None)

            txn.db.execute(
                "INSERT INTO skill_families "
                "(family_id, owner_id, scope, repo_key, title, latest_revision_epoch, latest_revision, "
                "active_revision_epoch, active_revision, active_digest, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (family_id) DO UPDATE SET title = excluded.title, "
                "latest_revision_epoch = excluded.latest_revision_epoch, latest_revision = excluded.latest_revision, "
                "active_revision_epoch = excluded.active_revision_epoch, active_revision = excluded.active_revision, "
                "active_digest = excluded.active_digest, updated_at = excluded.updated_at",
                (
                    family_id,
                    owner_id,
                    scope.value,
                    repo_key,
                    title,
                    ref.revision_epoch,
                    ref.revision,
                    ref.revision_epoch,
                    ref.revision,
                    ref.digest,
                    stamp,
                    stamp,
                ),
            )
            txn.db.execute(
                "INSERT INTO skill_revisions "
                "(skill_id, revision_epoch, revision, digest, family_id, variant_key, owner_id, scope, repo_key, "
                "source, status, title, l0_summary, l1_ref, l1_holder_id, l2_ref, resources_json, tags_json, "
                "capabilities_json, base_skill_id, base_revision_epoch, base_revision, base_digest, high_risk, "
                "indirect_command, created_at, created_by_principal, activated_at, activated_approval_id, "
                "superseded_at, superseded_by_digest) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, NULL, "
                "?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?, NULL, NULL)",
                (
                    ref.skill_id,
                    ref.revision_epoch,
                    ref.revision,
                    ref.digest,
                    family_id,
                    variant_key,
                    owner_id,
                    scope.value,
                    repo_key,
                    source.value,
                    title,
                    l0_summary,
                    l1_ref,
                    l1_holder_id,
                    json.dumps(res_meta),
                    json.dumps(list(tags)),
                    json.dumps(list(capabilities)),
                    None if base_ref is None else base_ref.skill_id,
                    None if base_ref is None else base_ref.revision_epoch,
                    None if base_ref is None else base_ref.revision,
                    None if base_ref is None else base_ref.digest,
                    stamp,
                    principal_id,
                    stamp,
                    approval_id,
                ),
            )
            txn.db.execute(
                "INSERT INTO skill_heads "
                "(family_id, variant_key, scope, repo_key, head_skill_id, head_revision_epoch, head_revision, "
                "head_digest, head_status, active_skill_id, active_revision_epoch, active_revision, "
                "active_digest, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?) "
                "ON CONFLICT (family_id, variant_key, scope, repo_key) DO UPDATE SET "
                "head_skill_id = excluded.head_skill_id, head_revision_epoch = excluded.head_revision_epoch, "
                "head_revision = excluded.head_revision, head_digest = excluded.head_digest, "
                "head_status = 'active', active_skill_id = excluded.active_skill_id, "
                "active_revision_epoch = excluded.active_revision_epoch, active_revision = excluded.active_revision, "
                "active_digest = excluded.active_digest, updated_at = excluded.updated_at",
                (
                    family_id,
                    variant_key,
                    scope.value,
                    repo_key,
                    ref.skill_id,
                    ref.revision_epoch,
                    ref.revision,
                    ref.digest,
                    ref.skill_id,
                    ref.revision_epoch,
                    ref.revision,
                    ref.digest,
                    stamp,
                ),
            )

    def pin_family(
        self,
        *,
        repo_id: str,
        family_id: str,
        ref: SkillRef,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        variant_key: str,
        principal_id: str,
        now: datetime,
    ) -> SkillPinRecord:
        stamp = utc_timestamp(now)
        with self._store.transaction() as txn:
            txn.db.execute(
                f"INSERT INTO skill_pins ({_PIN_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (repo_id, family_id) DO UPDATE SET "
                "variant_key = excluded.variant_key, skill_id = excluded.skill_id, "
                "revision_epoch = excluded.revision_epoch, revision = excluded.revision, "
                "digest = excluded.digest, pinned_at = excluded.pinned_at, "
                "pinned_by_principal = excluded.pinned_by_principal",
                (
                    repo_id,
                    family_id,
                    owner_id,
                    scope.value,
                    repo_key,
                    variant_key,
                    ref.skill_id,
                    ref.revision_epoch,
                    ref.revision,
                    ref.digest,
                    stamp,
                    principal_id,
                ),
            )
            row = txn.db.execute(
                f"SELECT {_PIN_COLS} FROM skill_pins WHERE repo_id = ? AND family_id = ?",
                (repo_id, family_id),
            ).fetchone()
            assert row is not None
            return _decode_pin(tuple(row))

    def list_pins(self, *, repo_id: str | None = None) -> tuple[SkillPinRecord, ...]:
        conn = self._read_conn()
        try:
            if not _has_table(conn, "skill_pins"):
                return ()
            if repo_id is None:
                rows = conn.execute(f"SELECT {_PIN_COLS} FROM skill_pins ORDER BY repo_id, family_id").fetchall()
            else:
                rows = conn.execute(
                    f"SELECT {_PIN_COLS} FROM skill_pins WHERE repo_id = ? ORDER BY family_id",
                    (repo_id,),
                ).fetchall()
            return tuple(_decode_pin(tuple(r)) for r in rows)
        finally:
            conn.close()

    def list_pin_losses(
        self, *, repo_id: str | None = None, include_resolved: bool = False
    ) -> tuple[SkillPinLossRecord, ...]:
        conn = self._read_conn()
        try:
            if not _has_table(conn, "skill_pin_losses"):
                return ()
            where_parts: list[str] = []
            params: list[object] = []
            if repo_id is not None:
                where_parts.append("repo_id = ?")
                params.append(repo_id)
            if not include_resolved:
                where_parts.append("resolved_at IS NULL")
            where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
            rows = conn.execute(
                f"SELECT {_PIN_LOSS_COLS} FROM skill_pin_losses {where_sql} "
                "ORDER BY repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision",
                tuple(params),
            ).fetchall()
            return tuple(_decode_pin_loss(tuple(r)) for r in rows)
        finally:
            conn.close()

    def resolve_pin_loss(
        self,
        *,
        repo_id: str,
        family_id: str,
        lost_ref: SkillRef,
        principal_id: str,
        now: datetime,
    ) -> None:
        stamp = utc_timestamp(now)
        with self._store.transaction() as txn:
            cur = txn.db.execute(
                "UPDATE skill_pin_losses SET resolved_at = ?, resolved_by_principal = ? "
                "WHERE repo_id = ? AND family_id = ? AND lost_skill_id = ? "
                "AND lost_revision_epoch = ? AND lost_revision = ? AND lost_digest = ? AND resolved_at IS NULL",
                (
                    stamp,
                    principal_id,
                    repo_id,
                    family_id,
                    lost_ref.skill_id,
                    lost_ref.revision_epoch,
                    lost_ref.revision,
                    lost_ref.digest,
                ),
            )
            if cur.rowcount != 1:
                raise BrainError(ErrorCode.NOT_FOUND, "unresolved skill pin loss not found")


__all__ = [
    "SkillPinLossRecord",
    "SkillPinRecord",
    "SkillRestoreStageHook",
    "SkillStore",
    "compute_snapshot_skill_coverage_digest",
    "is_skill_serving_blocked_by_dr_lock",
]
