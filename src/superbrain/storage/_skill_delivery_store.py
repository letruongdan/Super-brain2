"""SQL-only skill delivery, selection candidate & get_artifact storage helpers (SP3-4, 0 CAS reads)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from superbrain.core.ids import new_id
from superbrain.core.kernel import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.kernel import KernelTx
from superbrain.storage._skill_models import (
    REV_COLS,
    SkillRevisionRow,
    StoredSkillResourceMeta,
    db_of,
    decode_revision_row,
)
from superbrain.storage._skill_restore import has_table
from superbrain.storage.ledger import utc_timestamp


@dataclass(frozen=True)
class SkillCandidateRow:
    """In-scope active skill candidate hydrated solely from SQLite tables."""

    row: SkillRevisionRow
    is_head: bool
    is_owner_default: bool
    recency_rank: int

    @property
    def ref(self) -> SkillRef:
        return self.row.ref

    @property
    def family_id(self) -> str:
        return self.row.family_id

    @property
    def variant_key(self) -> str:
        return self.row.variant_key

    @property
    def owner_id(self) -> str:
        return self.row.owner_id

    @property
    def scope(self) -> SkillScope:
        return self.row.scope

    @property
    def repo_key(self) -> str:
        return self.row.repo_key

    @property
    def source(self) -> SkillSource:
        return self.row.source

    @property
    def status(self) -> SkillStatus:
        return self.row.status

    @property
    def title(self) -> str:
        return self.row.title

    @property
    def l0_summary(self) -> str:
        return self.row.l0_summary

    @property
    def l1_ref(self) -> str:
        return self.row.l1_ref

    @property
    def resources(self) -> tuple[StoredSkillResourceMeta, ...]:
        return self.row.resources

    @property
    def tags(self) -> tuple[str, ...]:
        return self.row.tags

    @property
    def capabilities(self) -> tuple[str, ...]:
        return self.row.capabilities

    @property
    def base_ref(self) -> SkillRef | None:
        return self.row.base_ref

    @property
    def sections(self) -> dict[str, str | None] | None:
        return self.row.sections


@dataclass(frozen=True)
class SkillDeliveryHeaderRow:
    delivery_id: str
    task_id: str
    owner_id: str
    repo_id: str
    checkout_id: str
    principal_id: str


@dataclass(frozen=True)
class SkillGetResultRow:
    result_id: str
    task_id: str
    delivery_id: str | None
    owner_id: str
    repo_id: str
    checkout_id: str
    principal_id: str
    ref: SkillRef
    level: str
    read_mode: str
    status: str
    reason: str | None


def list_active_candidates_sql(
    conn: sqlite3.Connection, *, owner_id: str, repo_id: str
) -> tuple[SkillCandidateRow, ...]:
    if not has_table(conn, "skill_revisions"):
        return ()
    rows = conn.execute(
        f"SELECT {REV_COLS}, EXISTS ("
        "SELECT 1 FROM skill_heads AS h WHERE h.family_id = skill_revisions.family_id "
        "AND h.variant_key = skill_revisions.variant_key AND h.scope = skill_revisions.scope "
        "AND h.repo_key = skill_revisions.repo_key "
        "AND h.active_skill_id = skill_revisions.skill_id "
        "AND h.active_revision_epoch = skill_revisions.revision_epoch "
        "AND h.active_revision = skill_revisions.revision "
        "AND h.active_digest = skill_revisions.digest"
        ") AS is_active_head "
        "FROM skill_revisions "
        "WHERE status = 'active' AND ((scope = 'project' AND owner_id = ? AND repo_key = ?) "
        "OR (scope = 'owner' AND owner_id = ?)) "
        "ORDER BY created_at DESC, skill_id ASC, revision_epoch DESC, revision DESC",
        (owner_id, repo_id, owner_id),
    ).fetchall()
    out: list[SkillCandidateRow] = []
    for idx, raw in enumerate(rows, start=1):
        rev = decode_revision_row(tuple(raw[:-1]))
        is_head = bool(int(str(raw[-1])))
        out.append(
            SkillCandidateRow(
                row=rev,
                is_head=is_head,
                is_owner_default=(is_head and rev.scope is SkillScope.OWNER),
                recency_rank=idx,
            )
        )
    return tuple(out)


def list_pins_for_repo_sql(conn: sqlite3.Connection, *, repo_id: str) -> dict[str, SkillRef]:
    if not has_table(conn, "skill_pins"):
        return {}
    rows = conn.execute(
        "SELECT family_id, skill_id, revision_epoch, revision, digest FROM skill_pins WHERE repo_id = ?",
        (repo_id,),
    ).fetchall()
    return {
        str(r[0]): SkillRef(
            skill_id=str(r[1]),
            revision_epoch=int(str(r[2])),
            revision=int(str(r[3])),
            digest=str(r[4]),
        )
        for r in rows
    }


def has_unresolved_pin_loss_sql(conn: sqlite3.Connection, *, repo_id: str) -> bool:
    if not has_table(conn, "skill_pin_losses"):
        return False
    row = conn.execute(
        "SELECT 1 FROM skill_pin_losses WHERE repo_id = ? AND resolved_at IS NULL LIMIT 1",
        (repo_id,),
    ).fetchone()
    return row is not None


def record_skill_delivery_tx(
    db: sqlite3.Connection,
    *,
    delivery_id: str,
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    principal_id: str,
    harness_id: str,
    os_name: str = "",
    session_ref: str | None,
    selector_mode: str,
    query_text: str,
    revisions: Sequence[SkillRevisionView],
    now: datetime,
    restore_epoch: int,
    trust_generation: int,
) -> None:
    eff_os = os_name or "unknown"
    stamp = utc_timestamp(now)
    db.execute(
        "INSERT INTO skill_deliveries "
        "(delivery_id, task_id, owner_id, repo_id, checkout_id, principal_id, os_name, session_ref, "
        "selector_mode, query_text, delivered_at, restore_epoch, trust_generation) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            delivery_id,
            task_id,
            owner_id,
            repo_id,
            checkout_id,
            principal_id,
            eff_os,
            session_ref,
            selector_mode,
            query_text,
            stamp,
            restore_epoch,
            trust_generation,
        ),
    )
    for order, rev in enumerate(revisions):
        ref = rev.ref
        db.execute(
            "INSERT INTO skill_delivery_items "
            "(delivery_id, item_order, skill_id, revision_epoch, revision, digest, "
            "family_id, scope, status_at_delivery, read_mode) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'delivery')",
            (
                delivery_id,
                order,
                ref.skill_id,
                ref.revision_epoch,
                ref.revision,
                ref.digest,
                rev.family_id,
                rev.scope.value,
                rev.status.value,
            ),
        )
        usage_id = new_id()
        db.execute(
            "INSERT INTO skill_usage "
            "(usage_id, delivery_id, principal_id, owner_id, repo_id, harness_id, os_name, session_ref, task_id, "
            "skill_id, revision_epoch, revision, digest, level, read_mode, served_receipt_id, "
            "outcome_id, local_file_excluded, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'nominated', NULL, NULL, NULL, 0, ?)",
            (
                usage_id,
                delivery_id,
                principal_id,
                owner_id,
                repo_id,
                harness_id,
                eff_os,
                session_ref,
                task_id,
                ref.skill_id,
                ref.revision_epoch,
                ref.revision,
                ref.digest,
                stamp,
            ),
        )
        db.execute(
            "INSERT INTO skill_usage_events "
            "(event_id, delivery_id, principal_id, harness_id, os_name, repo_id, skill_id, revision_epoch, "
            "revision, digest, level, served_receipt_id, detail_json, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'nominated', NULL, ?, ?)",
            (
                new_id(),
                delivery_id,
                principal_id,
                harness_id,
                eff_os,
                repo_id,
                ref.skill_id,
                ref.revision_epoch,
                ref.revision,
                ref.digest,
                json.dumps({"selector_mode": selector_mode, "task_id": task_id}),
                stamp,
            ),
        )


def read_delivered_skill_items_sql(
    conn: sqlite3.Connection, delivery_id: str, *, owner_id: str
) -> tuple[SkillRevisionRow, ...]:
    if not has_table(conn, "skill_delivery_items"):
        return ()
    prefixed_cols = ", ".join(f"r.{c.strip()}" for c in REV_COLS.split(","))
    rows = conn.execute(
        f"SELECT {prefixed_cols} "
        "FROM skill_delivery_items AS i "
        "JOIN skill_deliveries AS d ON d.delivery_id = i.delivery_id "
        "JOIN skill_revisions AS r ON r.skill_id = i.skill_id "
        "AND r.revision_epoch = i.revision_epoch AND r.revision = i.revision AND r.digest = i.digest "
        "WHERE i.delivery_id = ? AND d.owner_id = ? ORDER BY i.item_order ASC",
        (delivery_id, owner_id),
    ).fetchall()
    return tuple(decode_revision_row(tuple(r)) for r in rows)


def read_skill_delivery_item_sql(
    conn: sqlite3.Connection, *, delivery_id: str, ref: SkillRef
) -> SkillDeliveryHeaderRow | None:
    if not has_table(conn, "skill_deliveries"):
        return None
    row = conn.execute(
        "SELECT d.delivery_id, d.task_id, d.owner_id, d.repo_id, d.checkout_id, d.principal_id "
        "FROM skill_deliveries AS d "
        "JOIN skill_delivery_items AS i ON i.delivery_id = d.delivery_id "
        "WHERE d.delivery_id = ? AND i.skill_id = ? AND i.revision_epoch = ? "
        "AND i.revision = ? AND i.digest = ?",
        (delivery_id, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    ).fetchone()
    if row is None:
        return None
    return SkillDeliveryHeaderRow(
        delivery_id=str(row[0]),
        task_id=str(row[1]),
        owner_id=str(row[2]),
        repo_id=str(row[3]),
        checkout_id=str(row[4]),
        principal_id=str(row[5]),
    )


def record_skill_get_result_tx(
    db: sqlite3.Connection,
    *,
    result_id: str,
    task_id: str,
    delivery_id: str | None,
    owner_id: str,
    repo_id: str,
    principal_id: str,
    ref: SkillRef,
    level: str,
    read_mode: str,
    status: str,
    reason: str | None,
    now: datetime,
) -> None:
    db.execute(
        "INSERT INTO skill_get_results "
        "(result_id, task_id, delivery_id, owner_id, repo_id, principal_id, skill_id, revision_epoch, "
        "revision, digest, level, read_mode, status, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            result_id,
            task_id,
            delivery_id,
            owner_id,
            repo_id,
            principal_id,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            level,
            read_mode,
            status,
            reason,
            utc_timestamp(now),
        ),
    )


def read_skill_get_result_sql(
    conn: sqlite3.Connection, result_id: str, *, owner_id: str
) -> SkillGetResultRow | None:
    if not has_table(conn, "skill_get_results"):
        return None
    row = conn.execute(
        "SELECT r.result_id, r.task_id, r.delivery_id, r.owner_id, r.repo_id, t.checkout_id, "
        "r.principal_id, r.skill_id, r.revision_epoch, r.revision, r.digest, r.level, r.read_mode, "
        "r.status, r.reason "
        "FROM skill_get_results AS r JOIN tasks AS t ON t.task_id = r.task_id "
        "WHERE r.result_id = ? AND r.owner_id = ?",
        (result_id, owner_id),
    ).fetchone()
    if row is None:
        return None
    return SkillGetResultRow(
        result_id=str(row[0]),
        task_id=str(row[1]),
        delivery_id=None if row[2] is None else str(row[2]),
        owner_id=str(row[3]),
        repo_id=str(row[4]),
        checkout_id=str(row[5]),
        principal_id=str(row[6]),
        ref=SkillRef(
            skill_id=str(row[7]),
            revision_epoch=int(str(row[8])),
            revision=int(str(row[9])),
            digest=str(row[10]),
        ),
        level=str(row[11]),
        read_mode=str(row[12]),
        status=str(row[13]),
        reason=None if row[14] is None else str(row[14]),
    )


class SkillDeliveryMixin:
    """Mixin adding SQL-only skill delivery, selection, and ``get_artifact`` persistence to ``SkillStore``."""

    def _read_conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def list_active_candidates_in_scope(
        self, *, owner_id: str, repo_id: str
    ) -> tuple[SkillCandidateRow, ...]:
        conn = self._read_conn()
        try:
            return list_active_candidates_sql(conn, owner_id=owner_id, repo_id=repo_id)
        finally:
            conn.close()

    def list_pins_for_repo(self, *, repo_id: str) -> dict[str, SkillRef]:
        conn = self._read_conn()
        try:
            return list_pins_for_repo_sql(conn, repo_id=repo_id)
        finally:
            conn.close()

    def has_unresolved_pin_loss(self, *, repo_id: str) -> bool:
        conn = self._read_conn()
        try:
            return has_unresolved_pin_loss_sql(conn, repo_id=repo_id)
        finally:
            conn.close()

    def tx_record_skill_delivery(
        self, tx: KernelTx, *, delivery_id: str, task_id: str, owner_id: str, repo_id: str,
        checkout_id: str, principal_id: str, harness_id: str, os_name: str = "", session_ref: str | None,
        selector_mode: str, query_text: str, revisions: Sequence[SkillRevisionView],
        now: datetime, restore_epoch: int, trust_generation: int,
    ) -> None:
        record_skill_delivery_tx(
            db_of(tx), delivery_id=delivery_id, task_id=task_id, owner_id=owner_id, repo_id=repo_id,
            checkout_id=checkout_id, principal_id=principal_id, harness_id=harness_id, os_name=os_name,
            session_ref=session_ref, selector_mode=selector_mode, query_text=query_text,
            revisions=revisions, now=now, restore_epoch=restore_epoch, trust_generation=trust_generation,
        )

    def read_delivered_skill_items(self, delivery_id: str, *, owner_id: str) -> tuple[SkillRevisionRow, ...]:
        conn = self._read_conn()
        try:
            return read_delivered_skill_items_sql(conn, delivery_id, owner_id=owner_id)
        finally:
            conn.close()

    def read_skill_delivery_item(self, *, delivery_id: str, ref: SkillRef) -> SkillDeliveryHeaderRow | None:
        conn = self._read_conn()
        try:
            return read_skill_delivery_item_sql(conn, delivery_id=delivery_id, ref=ref)
        finally:
            conn.close()

    def tx_record_skill_get_result(
        self, tx: KernelTx, *, result_id: str, task_id: str, delivery_id: str | None,
        owner_id: str, repo_id: str, principal_id: str, ref: SkillRef,
        level: str, read_mode: str, status: str, reason: str | None, now: datetime,
    ) -> None:
        record_skill_get_result_tx(
            db_of(tx), result_id=result_id, task_id=task_id, delivery_id=delivery_id,
            owner_id=owner_id, repo_id=repo_id, principal_id=principal_id,
            ref=ref, level=level, read_mode=read_mode, status=status, reason=reason, now=now,
        )

    def read_skill_get_result(self, result_id: str, *, owner_id: str) -> SkillGetResultRow | None:
        conn = self._read_conn()
        try:
            return read_skill_get_result_sql(conn, result_id, owner_id=owner_id)
        finally:
            conn.close()
