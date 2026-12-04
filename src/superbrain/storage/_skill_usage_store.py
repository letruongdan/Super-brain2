"""SQLite persistence & query helpers for SP3-5 5-level SkillUsage and outcome recording."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime

from superbrain.core.ids import new_id
from superbrain.core.kernel import ArtifactReadAck, SkillRef
from superbrain.ports.kernel import KernelTx
from superbrain.ports.skills import SkillUsageBreakdownDTO
from superbrain.storage._skill_models import db_of
from superbrain.storage._skill_restore import has_table
from superbrain.storage.ledger import utc_timestamp


def read_work_delivery_scope_sql(
    conn: sqlite3.Connection, *, delivery_id: str, owner_id: str
) -> tuple[str, str, str, str] | None:
    """Return ``(task_id, repo_id, checkout_id, principal_id)`` from ``deliveries`` for ``record_outcome``."""
    row = conn.execute(
        "SELECT task_id, repo_id, checkout_id, principal_id "
        "FROM deliveries WHERE delivery_id = ? AND owner_id = ?",
        (delivery_id, owner_id),
    ).fetchone()
    if row is None:
        return None
    return (str(row[0]), str(row[1]), str(row[2]), str(row[3]))


def record_skill_usage_event_in_db(
    db: sqlite3.Connection,
    *,
    delivery_id: str | None,
    principal_id: str,
    owner_id: str,
    repo_id: str,
    harness_id: str,
    task_id: str | None,
    ref: SkillRef,
    level: str,
    read_mode: str | None,
    served_receipt_id: str | None,
    outcome_id: str | None,
    local_file_excluded: bool,
    detail: dict[str, object],
    now: datetime,
) -> None:
    stamp = utc_timestamp(now)
    db.execute(
        "INSERT INTO skill_usage_events "
        "(event_id, delivery_id, principal_id, harness_id, repo_id, skill_id, revision_epoch, "
        "revision, digest, level, detail_json, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            new_id(),
            delivery_id,
            principal_id,
            harness_id,
            repo_id,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            level,
            json.dumps(detail),
            stamp,
        ),
    )
    if delivery_id is not None and not local_file_excluded:
        db.execute(
            "INSERT INTO skill_usage "
            "(usage_id, delivery_id, principal_id, owner_id, repo_id, harness_id, session_ref, task_id, "
            "skill_id, revision_epoch, revision, digest, level, read_mode, served_receipt_id, "
            "outcome_id, local_file_excluded, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?) "
            "ON CONFLICT (delivery_id, skill_id, revision_epoch, revision) DO UPDATE SET "
            "level = excluded.level, "
            "read_mode = COALESCE(excluded.read_mode, skill_usage.read_mode), "
            "served_receipt_id = COALESCE(excluded.served_receipt_id, skill_usage.served_receipt_id), "
            "outcome_id = COALESCE(excluded.outcome_id, skill_usage.outcome_id), "
            "updated_at = excluded.updated_at",
            (
                new_id(),
                delivery_id,
                principal_id,
                owner_id,
                repo_id,
                harness_id,
                task_id,
                ref.skill_id,
                ref.revision_epoch,
                ref.revision,
                ref.digest,
                level,
                read_mode,
                served_receipt_id,
                outcome_id,
                stamp,
            ),
        )


def query_skill_usage_breakdown_sql(
    conn: sqlite3.Connection,
    *,
    ref: SkillRef,
    variant_id: str,
    harness_id: str,
    os_name: str,
    repo_id: str,
    harness_principal_ids: Iterable[str],
) -> SkillUsageBreakdownDTO:
    if not has_table(conn, "skill_usage_events"):
        return SkillUsageBreakdownDTO(
            skill_ref=ref,
            variant_id=variant_id,
            harness_id=harness_id,
            os_name=os_name,
            repo_id=repo_id,
        )
    rev_row = conn.execute(
        "SELECT variant_key FROM skill_revisions "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    ).fetchone()
    if rev_row is None or str(rev_row[0]) != variant_id:
        return SkillUsageBreakdownDTO(
            skill_ref=ref,
            variant_id=variant_id,
            harness_id=harness_id,
            os_name=os_name,
            repo_id=repo_id,
        )

    rows = conn.execute(
        "SELECT level, detail_json FROM skill_usage_events "
        "WHERE repo_id = ? AND harness_id = ? AND skill_id = ? AND revision_epoch = ? "
        "AND revision = ? AND digest = ?",
        (repo_id, harness_id, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    ).fetchall()

    counts = {
        "nominated": 0,
        "served_only": 0,
        "read_ack": 0,
        "declared_applied": 0,
        "observed_behavior": 0,
    }
    task_success = 0
    task_failure = 0
    task_unknown = 0
    user_corrections = 0
    for lvl_raw, det_raw in rows:
        lvl = str(lvl_raw)
        det = json.loads(str(det_raw)) if det_raw else {}
        if bool(det.get("local_file_excluded", False)):
            continue
        if lvl == "read_ack" and det.get("read_mode") == "explicit":
            continue
        if lvl in counts:
            counts[lvl] += 1
        outcome_val = det.get("outcome")
        if lvl == "declared_applied":
            if outcome_val == "success":
                task_success += 1
            elif outcome_val == "failure":
                task_failure += 1
            elif outcome_val == "unknown":
                task_unknown += 1
        if lvl == "observed_behavior" and bool(det.get("user_corrected", False)):
            user_corrections += 1

    # Count real finalized send attempts (`state='served_only'` & `read_mode='delivery'`) directly from
    # `artifact_send_attempt` so both `KernelBridge.finalize_send_attempt` and mTLS daemon flushes count once.
    pids = tuple(sorted(set(harness_principal_ids)))
    if pids and has_table(conn, "artifact_send_attempt"):
        placeholders = ", ".join("?" for _ in pids)
        served_cnt = int(
            conn.execute(
                f"SELECT COUNT(*) FROM artifact_send_attempt AS a "
                "JOIN deliveries AS d ON d.delivery_id = a.delivery_id "
                "WHERE a.artifact_kind = 'skill' AND a.read_mode = 'delivery' AND a.state = 'served_only' "
                "AND a.artifact_id = ? AND a.revision_epoch = ? AND a.revision = ? AND a.artifact_digest = ? "
                f"AND d.repo_id = ? AND a.principal_id IN ({placeholders})",
                (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest, repo_id, *pids),
            ).fetchone()[0]
        )
        counts["served_only"] = max(counts["served_only"], served_cnt)

    return SkillUsageBreakdownDTO(
        skill_ref=ref,
        variant_id=variant_id,
        harness_id=harness_id,
        os_name=os_name,
        repo_id=repo_id,
        nominated=counts["nominated"],
        served_only=counts["served_only"],
        read_ack=counts["read_ack"],
        declared_applied=counts["declared_applied"],
        observed_behavior=counts["observed_behavior"],
        task_success=task_success,
        task_failure=task_failure,
        task_unknown=task_unknown,
        user_corrections=user_corrections,
    )


class SkillUsageMixin:
    """Mixin adding SP3-5 5-level SkillUsage and outcome persistence to ``SkillStore``."""

    def _read_conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def _read_write_conn_tx(self, operation: object) -> object:
        raise NotImplementedError

    def read_work_delivery_scope(self, delivery_id: str, *, owner_id: str) -> tuple[str, str, str, str] | None:
        conn = self._read_conn()
        try:
            return read_work_delivery_scope_sql(conn, delivery_id=delivery_id, owner_id=owner_id)
        finally:
            conn.close()

    def read_attempt_meta_in_tx(
        self, tx: KernelTx, served_receipt_id: str
    ) -> tuple[str, str | None, str | None, str | None] | None:
        row = db_of(tx).execute(
            "SELECT artifact_kind, read_mode, delivery_id, artifact_digest "
            "FROM artifact_send_attempt WHERE id = ?",
            (served_receipt_id,),
        ).fetchone()
        if row is None:
            return None
        return (
            str(row[0]),
            None if row[1] is None else str(row[1]),
            None if row[2] is None else str(row[2]),
            None if row[3] is None else str(row[3]),
        )

    def tx_record_skill_outcome_usage(
        self,
        tx: KernelTx,
        *,
        outcome_id: str,
        delivery_id: str,
        task_id: str,
        owner_id: str,
        repo_id: str,
        principal_id: str,
        harness_id: str,
        outcome: str,
        recorded_acks: Sequence[ArtifactReadAck],
        applied_skill_refs: Sequence[SkillRef],
        now: datetime,
    ) -> None:
        db = db_of(tx)
        for ack in recorded_acks:
            meta = self.read_attempt_meta_in_tx(tx, ack.served_receipt_id)
            if meta is None:
                continue
            art_kind, read_mode, ack_deliv_id, art_digest = meta
            if art_kind != "skill" or art_digest is None:
                continue
            ack_ref = SkillRef(
                skill_id=ack.artifact_id,
                revision_epoch=ack.revision_epoch,
                revision=ack.revision,
                digest=art_digest,
            )
            record_skill_usage_event_in_db(
                db,
                delivery_id=ack_deliv_id or delivery_id,
                principal_id=principal_id,
                owner_id=owner_id,
                repo_id=repo_id,
                harness_id=harness_id,
                task_id=task_id,
                ref=ack_ref,
                level="read_ack",
                read_mode=read_mode,
                served_receipt_id=ack.served_receipt_id,
                outcome_id=outcome_id,
                local_file_excluded=False,
                detail={
                    "read_mode": read_mode or "explicit",
                    "ack_id": ack.ack_id,
                    "served_receipt_id": ack.served_receipt_id,
                },
                now=now,
            )
        for sref in applied_skill_refs:
            record_skill_usage_event_in_db(
                db,
                delivery_id=delivery_id,
                principal_id=principal_id,
                owner_id=owner_id,
                repo_id=repo_id,
                harness_id=harness_id,
                task_id=task_id,
                ref=sref,
                level="declared_applied",
                read_mode="delivery",
                served_receipt_id=None,
                outcome_id=outcome_id,
                local_file_excluded=False,
                detail={"outcome": outcome, "task_id": task_id},
                now=now,
            )
        db.execute(
            "INSERT INTO skill_submission_outcomes "
            "(episode_id, owner_id, repo_id, principal_id, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                f"outcome:{outcome_id}",
                owner_id,
                repo_id,
                principal_id,
                json.dumps({"outcome_id": outcome_id, "status": "declared"}),
                utc_timestamp(now),
            ),
        )

    def read_outcome_result(self, outcome_id: str, *, owner_id: str) -> dict[str, object] | None:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_submission_outcomes"):
                return None
            row = conn.execute(
                "SELECT payload_json FROM skill_submission_outcomes WHERE episode_id = ? AND owner_id = ?",
                (f"outcome:{outcome_id}", owner_id),
            ).fetchone()
            if row is None:
                return None
            parsed = json.loads(str(row[0]))
            return parsed if isinstance(parsed, dict) else None
        finally:
            conn.close()

    def query_usage_breakdown(
        self,
        *,
        ref: SkillRef,
        variant_id: str,
        harness_id: str,
        os_name: str,
        repo_id: str,
        harness_principal_ids: Iterable[str],
    ) -> SkillUsageBreakdownDTO:
        conn = self._read_conn()
        try:
            return query_skill_usage_breakdown_sql(
                conn,
                ref=ref,
                variant_id=variant_id,
                harness_id=harness_id,
                os_name=os_name,
                repo_id=repo_id,
                harness_principal_ids=harness_principal_ids,
            )
        finally:
            conn.close()
