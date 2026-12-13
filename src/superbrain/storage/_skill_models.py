"""Storage row records and decoders for ``store v12`` skill tables (SP3-3)."""

from __future__ import annotations

import json
import sqlite3
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import LineageRef, ObjectRef, SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.ports.skills import (
    SkillDefaultProposalRecord,
    SkillDormantStateRecord,
    SkillVariantMergeRecord,
)
from superbrain.storage.ledger import Txn

if TYPE_CHECKING:
    from superbrain.storage._skill_delivery_store import SkillCandidateRow

REV_COLS = (
    "skill_id, revision_epoch, revision, digest, family_id, variant_key, owner_id, scope, repo_key, "
    "source, status, title, l0_summary, l1_ref, l1_holder_id, resources_json, tags_json, capabilities_json, "
    "base_skill_id, base_revision_epoch, base_revision, base_digest, high_risk, indirect_command, "
    "created_at, created_by_principal, activated_at, activated_approval_id, sections_json"
)

HEAD_COLS = (
    "family_id, variant_key, scope, repo_key, head_skill_id, head_revision_epoch, head_revision, head_digest, "
    "head_status, active_skill_id, active_revision_epoch, active_revision, active_digest, updated_at"
)


@dataclass(frozen=True)
class StoredSkillResourceMeta:
    relpath: str
    digest: str
    holder_id: str
    mime_type: str
    size_bytes: int
    executable: bool = False


@dataclass(frozen=True)
class SkillRevisionRow:
    ref: SkillRef
    family_id: str
    variant_key: str
    owner_id: str
    scope: SkillScope
    repo_key: str
    source: SkillSource
    status: SkillStatus
    title: str
    l0_summary: str
    l1_ref: str
    l1_holder_id: str
    resources: tuple[StoredSkillResourceMeta, ...]
    tags: tuple[str, ...]
    capabilities: tuple[str, ...]
    base_ref: SkillRef | None
    high_risk: bool
    indirect_command: bool
    created_at: str
    created_by_principal: str
    activated_at: str | None
    activated_approval_id: str | None
    sections: dict[str, str | None] | None = None


@dataclass(frozen=True)
class SkillHeadRow:
    family_id: str
    variant_key: str
    scope: SkillScope
    repo_key: str
    head_ref: SkillRef | None
    head_status: SkillStatus | None
    active_ref: SkillRef | None
    updated_at: str


def txn_of(tx: object) -> Txn:
    if isinstance(tx, Txn):
        return tx
    inner = getattr(tx, "_txn", None)
    if not isinstance(inner, Txn):
        raise BrainError(ErrorCode.INVALID_INPUT, "expected storage KernelTx")
    return inner


def db_of(tx: object) -> sqlite3.Connection:
    return txn_of(tx).db


def decode_revision_row(row: tuple[object, ...]) -> SkillRevisionRow:
    resources = tuple(
        StoredSkillResourceMeta(
            relpath=str(item["relpath"]),
            digest=str(item["digest"]),
            holder_id=str(item["holder_id"]),
            mime_type=str(item.get("mime_type", "application/octet-stream")),
            size_bytes=int(item.get("size_bytes", 0)),
            executable=bool(item.get("executable", False)),
        )
        for item in json.loads(str(row[15]))
    )
    sections: dict[str, str | None] | None = None
    if len(row) > 28 and row[28] is not None and isinstance(raw_sec := json.loads(str(row[28])), dict):
        sections = {str(k): (None if v is None else str(v)) for k, v in raw_sec.items()}
    return SkillRevisionRow(
        ref=SkillRef(str(row[0]), int(str(row[1])), int(str(row[2])), str(row[3])),
        family_id=str(row[4]), variant_key=str(row[5]), owner_id=str(row[6]),
        scope=SkillScope(str(row[7])), repo_key=str(row[8]), source=SkillSource(str(row[9])),
        status=SkillStatus(str(row[10])), title=str(row[11]), l0_summary=str(row[12]),
        l1_ref=str(row[13]), l1_holder_id=str(row[14]), resources=resources,
        tags=tuple(str(t) for t in json.loads(str(row[16]))),
        capabilities=tuple(str(c) for c in json.loads(str(row[17]))),
        base_ref=_opt_ref(row, 18), high_risk=bool(row[22]), indirect_command=bool(row[23]),
        created_at=str(row[24]), created_by_principal=str(row[25]),
        activated_at=None if row[26] is None else str(row[26]),
        activated_approval_id=None if row[27] is None else str(row[27]),
        sections=sections,
    )


def _opt_ref(row: tuple[object, ...], idx: int) -> SkillRef | None:
    if row[idx] is None or row[idx + 1] is None or row[idx + 2] is None or row[idx + 3] is None:
        return None
    return SkillRef(str(row[idx]), int(str(row[idx + 1])), int(str(row[idx + 2])), str(row[idx + 3]))


def decode_head_row(row: tuple[object, ...]) -> SkillHeadRow:
    return SkillHeadRow(
        family_id=str(row[0]), variant_key=str(row[1]), scope=SkillScope(str(row[2])), repo_key=str(row[3]),
        head_ref=_opt_ref(row, 4), head_status=None if row[8] is None else SkillStatus(str(row[8])),
        active_ref=_opt_ref(row, 9), updated_at=str(row[13]),
    )


def encode_sections_json(sections: Mapping[str, str | None] | None) -> str | None:
    """Canonical JSON encoding of the 5 structured ``SKILL.md`` sections."""
    if sections is None:
        return None
    payload: dict[str, str | None] = {
        "when_to_use": str(sections.get("when_to_use") or ""),
        "procedure": str(sections.get("procedure") or ""),
        "pitfalls": str(sections.get("pitfalls") or ""),
        "verification": str(sections.get("verification") or ""),
        "harness_notes": (
            None if sections.get("harness_notes") is None else str(sections.get("harness_notes"))
        ),
    }
    return canonical_json(payload).decode("utf-8")


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
    return row is not None


def resolve_legacy_outcome_checkout_in_db(conn: sqlite3.Connection, *, outcome_id: str) -> str | None:
    """Resolve immutable ``checkout_id`` from ``skill_usage_events`` + ``skill_usage`` when outcome row lacks one."""
    deliv_ids: set[str] = set()
    task_ids: set[str] = set()
    if _table_exists(conn, "skill_usage_events"):
        escaped = outcome_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for did, raw_det in conn.execute(
            "SELECT delivery_id, detail_json FROM skill_usage_events WHERE detail_json LIKE ? ESCAPE '\\'",
            (f"%{escaped}%",),
        ).fetchall():
            try:
                detail = json.loads(str(raw_det))
            except (ValueError, TypeError):
                continue
            if not isinstance(detail, dict) or detail.get("outcome_id") != outcome_id:
                continue
            if did:
                deliv_ids.add(str(did))
            if isinstance(tid := detail.get("task_id"), str) and tid:
                task_ids.add(tid)
    if _table_exists(conn, "skill_usage"):
        for did, tid in conn.execute(
            "SELECT delivery_id, task_id FROM skill_usage WHERE outcome_id = ?", (outcome_id,)
        ):
            if did:
                deliv_ids.add(str(did))
            if tid:
                task_ids.add(str(tid))
    found: set[str] = set()
    for did in sorted(deliv_ids):
        for tbl in ("deliveries", "skill_deliveries"):
            if _table_exists(conn, tbl):
                r = conn.execute(f"SELECT checkout_id FROM {tbl} WHERE delivery_id = ?", (did,)).fetchone()
                if r is not None and r[0]:
                    found.add(str(r[0]))
    if not found and _table_exists(conn, "tasks"):
        for tid in sorted(task_ids):
            r = conn.execute("SELECT checkout_id FROM tasks WHERE task_id = ?", (tid,)).fetchone()
            if r is not None and r[0]:
                found.add(str(r[0]))
    return next(iter(found)) if len(found) == 1 else None


MERGE_COLS = (
    "proposal_id, owner_id, group_id, source_a_skill_id, source_a_revision_epoch, "
    "source_a_revision, source_a_digest, source_b_skill_id, source_b_revision_epoch, "
    "source_b_revision, source_b_digest, new_skill_id, new_variant_id, merged_ref_digest, "
    "closure_resource_digests_json, diff_vs_a, diff_vs_b, merged_lineage_json, "
    "merged_resources_json, proposal_digest, status, approval_id, created_at, updated_at"
)
DORMANT_COLS = (
    "owner_id, group_id, variant_key, status, last_activity_at, "
    "marked_dormant_at, recovered_at, recovered_by, updated_at"
)
DEFAULT_PROP_COLS = (
    "proposal_id, owner_id, group_id, current_default_variant, current_default_skill_id, "
    "current_default_revision_epoch, current_default_revision, current_default_digest, "
    "candidate_variant, candidate_skill_id, candidate_revision_epoch, candidate_revision, "
    "candidate_digest, candidate_closure_digests_json, valid_read_ack_count, distinct_repos, "
    "distinct_tasks, candidate_succeeded_count, candidate_total_count, default_succeeded_count, "
    "default_total_count, proposal_digest, status, approval_id, created_at, updated_at"
)


def variant_merge_params(rec: SkillVariantMergeRecord) -> tuple[object, ...]:
    """Pack ``SkillVariantMergeRecord`` into exact 24-column SQLite parameter tuple."""
    return (
        rec.proposal_id, rec.owner_id, rec.group_id, *rec.source_a_ref.as_tuple(), *rec.source_b_ref.as_tuple(),
        rec.new_skill_id, rec.new_variant_id, rec.merged_ref_digest, rec.closure_resource_digests_json,
        rec.diff_vs_a, rec.diff_vs_b, rec.merged_lineage_json, rec.merged_resources_json, rec.proposal_digest,
        rec.status, rec.approval_id, rec.created_at, rec.updated_at,
    )


def default_proposal_params(rec: SkillDefaultProposalRecord) -> tuple[object, ...]:
    """Pack ``SkillDefaultProposalRecord`` into exact 26-column SQLite parameter tuple."""
    cur = rec.current_default_ref
    return (
        rec.proposal_id, rec.owner_id, rec.group_id, rec.current_default_variant,
        *((None, None, None, None) if cur is None else cur.as_tuple()),
        rec.candidate_variant, *rec.candidate_ref.as_tuple(), rec.candidate_closure_digests_json,
        rec.valid_read_ack_count, rec.distinct_repos, rec.distinct_tasks,
        rec.candidate_succeeded_count, rec.candidate_total_count, rec.default_succeeded_count,
        rec.default_total_count, rec.proposal_digest, rec.status, rec.approval_id, rec.created_at, rec.updated_at,
    )


def decode_variant_merge_row(row: tuple[object, ...]) -> SkillVariantMergeRecord:
    """Decode one ``skill_variant_merges`` row."""
    return SkillVariantMergeRecord(
        str(row[0]), str(row[1]), str(row[2]),
        SkillRef(str(row[3]), int(str(row[4])), int(str(row[5])), str(row[6])),
        SkillRef(str(row[7]), int(str(row[8])), int(str(row[9])), str(row[10])),
        str(row[11]), str(row[12]), str(row[13]), str(row[14]), str(row[15]), str(row[16]),
        str(row[17]), str(row[18]), str(row[19]), str(row[20]),
        None if row[21] is None else str(row[21]), str(row[22]), str(row[23]),
    )


def decode_dormant_state_row(row: tuple[object, ...]) -> SkillDormantStateRecord:
    """Decode one ``skill_dormant_states`` row."""
    return SkillDormantStateRecord(
        str(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4]),
        None if row[5] is None else str(row[5]), None if row[6] is None else str(row[6]),
        None if row[7] is None else str(row[7]), str(row[8]),
    )


def decode_default_proposal_row(row: tuple[object, ...]) -> SkillDefaultProposalRecord:
    """Decode one ``skill_default_proposals`` row into ``SkillDefaultProposalRecord``."""
    return SkillDefaultProposalRecord(
        str(row[0]), str(row[1]), str(row[2]), None if row[3] is None else str(row[3]), _opt_ref(row, 4),
        str(row[8]), SkillRef(str(row[9]), int(str(row[10])), int(str(row[11])), str(row[12])),
        str(row[13]), int(str(row[14])), int(str(row[15])), int(str(row[16])), int(str(row[17])),
        int(str(row[18])), int(str(row[19])), int(str(row[20])), str(row[21]), str(row[22]),
        None if row[23] is None else str(row[23]), str(row[24]), str(row[25]),
    )


def _is_active_owner_explicit_ev(ev: tuple[str, str | None, str, str, str, int, str, str], owner_id: str) -> bool:
    if ev[3] not in ("", "owner") or ev[4] not in ("", "active"):
        return False
    try:
        det = json.loads(ev[6])
    except ValueError:
        return False
    return (
        isinstance(det, dict) and det.get("owner_id") in (None, owner_id)
        and det.get("dormant_at_record") is not True and det.get("channel") == "mcp_explicit"
    )


def list_scope_head_rows_sql(
    conn: sqlite3.Connection, *, owner_id: str, scope: str, repo_key: str | None = ""
) -> tuple[SkillRevisionRow, ...]:
    """Return all ``SkillRevisionRow`` heads for ``(owner_id, scope[, repo_key])``."""
    if not (_table_exists(conn, "skill_heads") and _table_exists(conn, "skill_revisions")):
        return ()
    prefixed_cols = ", ".join(f"r.{c.strip()}" for c in REV_COLS.split(","))
    repo_clause, params = (
        ("", (owner_id, scope)) if repo_key is None else (" AND h.repo_key = ?", (owner_id, scope, repo_key))
    )
    rows = conn.execute(
        f"SELECT {prefixed_cols} FROM skill_heads AS h JOIN skill_revisions AS r "
        "ON r.skill_id = h.head_skill_id AND r.revision_epoch = h.head_revision_epoch "
        "AND r.revision = h.head_revision AND r.digest = h.head_digest "
        f"WHERE r.owner_id = ? AND h.scope = ?{repo_clause}",
        params,
    ).fetchall()
    return tuple(decode_revision_row(tuple(r)) for r in rows)


def read_owner_default_variant_sql(conn: sqlite3.Connection, *, owner_id: str, group_id: str) -> str | None:
    """Return approved owner default variant from ``skill_default_proposals`` or owner head fallback."""
    if _table_exists(conn, "skill_default_proposals") and (row := conn.execute(
        "SELECT candidate_variant FROM skill_default_proposals "
        "WHERE owner_id = ? AND group_id = ? AND status = 'approved' ORDER BY updated_at DESC, rowid DESC LIMIT 1",
        (owner_id, group_id),
    ).fetchone()) is not None:
        return str(row[0])
    if _table_exists(conn, "skill_heads") and (heads := conn.execute(
        "SELECT h.variant_key FROM skill_heads AS h JOIN skill_revisions AS r ON r.skill_id = h.head_skill_id "
        "AND r.revision_epoch = h.head_revision_epoch AND r.revision = h.head_revision AND r.digest = h.head_digest "
        "WHERE h.family_id = ? AND h.scope = 'owner' AND h.repo_key = '' AND r.owner_id = ? "
        "AND h.head_skill_id IS NOT NULL AND h.active_skill_id IS NOT NULL "
        "ORDER BY CASE WHEN h.variant_key = 'default' THEN 0 ELSE 1 END, h.rowid ASC, h.variant_key ASC",
        (group_id, owner_id),
    ).fetchall()):
        return str(heads[0][0])
    return None


def read_dormant_and_defaults_maps(
    conn: sqlite3.Connection, *, owner_id: str
) -> tuple[set[tuple[str, str]], dict[str, str]]:
    """Return ``(dormant_keys, explicit_defaults)`` for ``owner_id``."""
    dormant: set[tuple[str, str]] = (
        {(str(g), str(v)) for g, v in conn.execute(
            "SELECT group_id, variant_key FROM skill_dormant_states WHERE owner_id = ? AND status = 'dormant'",
            (owner_id,),
        )}
        if _table_exists(conn, "skill_dormant_states") else set()
    )
    defaults: dict[str, str] = (
        {str(g): str(v) for g, v in conn.execute(
            "SELECT group_id, candidate_variant FROM skill_default_proposals "
            "WHERE owner_id = ? AND status = 'approved' ORDER BY updated_at ASC, rowid ASC",
            (owner_id,),
        )}
        if _table_exists(conn, "skill_default_proposals") else {}
    )
    return dormant, defaults


def read_raw_promotion_telemetry_sql(
    conn: sqlite3.Connection, *, owner_id: str, ref: SkillRef
) -> tuple[
    tuple[tuple[str, str, str, str, str, str, str], ...],
    tuple[tuple[str, str | None, str, str, str, int, str, str], ...],
    tuple[int, int, int],
]:
    """Fetch raw delivery-ack, usage-event & ignored-read tuples for ``ref`` for service evaluation."""
    acks: tuple[tuple[str, str, str, str, str, str, str], ...] = ()
    if all(
        _table_exists(conn, tbl)
        for tbl in ("artifact_read_ack", "artifact_send_attempt", "skill_deliveries", "skill_delivery_items")
    ):
        acks = tuple(
            (str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5]), str(r[6]))
            for r in conn.execute(
                "SELECT ack.served_receipt_id, ack.id, d.repo_id, d.task_id, d.delivered_at, "
                "di.scope, di.status_at_delivery FROM artifact_read_ack AS ack "
                "JOIN artifact_send_attempt AS a ON a.id = ack.served_receipt_id "
                "JOIN skill_deliveries AS d ON d.delivery_id = a.delivery_id "
                "JOIN skill_delivery_items AS di ON di.delivery_id = d.delivery_id "
                "AND di.skill_id = a.artifact_id AND di.revision_epoch = a.revision_epoch "
                "AND di.revision = a.revision AND di.digest = a.artifact_digest "
                "WHERE d.owner_id = ? AND a.artifact_kind = 'skill' AND a.read_mode = 'delivery' "
                "AND di.skill_id = ? AND di.revision_epoch = ? AND di.revision = ? AND di.digest = ? "
                "ORDER BY d.delivered_at ASC, ack.served_receipt_id ASC",
                (owner_id, *ref.as_tuple()),
            ).fetchall()
        )
    events: tuple[tuple[str, str | None, str, str, str, int, str, str], ...] = ()
    if _table_exists(conn, "skill_usage_events"):
        events = tuple(
            (str(r[0]), None if r[1] is None else str(r[1]), str(r[2]), str(r[3]), str(r[4]), int(str(r[5])),
             str(r[6]), str(r[7]))
            for r in conn.execute(
                "SELECT e.event_id, e.delivery_id, COALESCE(e.served_receipt_id, ''), "
                "COALESCE(di.scope, ''), COALESCE(di.status_at_delivery, ''), "
                "COALESCE(u.local_file_excluded, 0), e.detail_json, e.recorded_at "
                "FROM skill_usage_events AS e LEFT JOIN skill_deliveries AS d ON d.delivery_id = e.delivery_id "
                "LEFT JOIN skill_delivery_items AS di ON di.delivery_id = d.delivery_id AND di.skill_id = e.skill_id "
                "AND di.revision_epoch = e.revision_epoch AND di.revision = e.revision AND di.digest = e.digest "
                "LEFT JOIN skill_usage AS u ON u.delivery_id = e.delivery_id AND u.principal_id = e.principal_id "
                "AND u.skill_id = e.skill_id AND u.revision_epoch = e.revision_epoch AND u.revision = e.revision "
                "WHERE (d.owner_id = ? OR (d.owner_id IS NULL AND (u.owner_id = ? OR u.owner_id IS NULL))) "
                "AND e.skill_id = ? AND e.revision_epoch = ? AND e.revision = ? AND e.digest = ? "
                "ORDER BY e.recorded_at ASC, e.rowid ASC",
                (owner_id, owner_id, *ref.as_tuple()),
            ).fetchall()
        )
    ignored_explicit = sum(1 for ev in events if _is_active_owner_explicit_ev(ev, owner_id))
    ignored_served = ignored_local = 0
    if _table_exists(conn, "artifact_send_attempt"):
        ignored_served = int(conn.execute(
            "SELECT COUNT(*) FROM artifact_send_attempt AS a "
            "JOIN skill_deliveries AS d ON d.delivery_id = a.delivery_id "
            "JOIN skill_delivery_items AS di ON di.delivery_id = d.delivery_id AND di.skill_id = a.artifact_id "
            "AND di.revision_epoch = a.revision_epoch AND di.revision = a.revision "
            "AND di.digest = a.artifact_digest WHERE d.owner_id = ? AND a.artifact_kind = 'skill' "
            "AND a.read_mode = 'delivery' AND di.scope = 'owner' AND di.status_at_delivery = 'active' "
            "AND a.artifact_id = ? AND a.revision_epoch = ? AND a.revision = ? AND a.artifact_digest = ? "
            "AND NOT EXISTS (SELECT 1 FROM artifact_read_ack AS r WHERE r.served_receipt_id = a.id) "
            "AND NOT EXISTS (SELECT 1 FROM skill_usage_events AS ue WHERE ue.served_receipt_id = a.id "
            "AND json_extract(ue.detail_json, '$.dormant_at_record') = 1)",
            (owner_id, *ref.as_tuple()),
        ).fetchone()[0])
    if _table_exists(conn, "skill_usage"):
        ignored_local = int(conn.execute(
            "SELECT COUNT(*) FROM skill_usage WHERE owner_id = ? AND local_file_excluded = 1 "
            "AND skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (owner_id, *ref.as_tuple()),
        ).fetchone()[0])
    return acks, events, (ignored_served, ignored_local, ignored_explicit)


def read_private_evidence_sql(
    conn: sqlite3.Connection, *, owner_id: str, repo_id: str, evidence_id: str
) -> tuple[str, str, str, str, str] | None:
    """Read repo-private evidence metadata only when ``(owner_id, repo_id)`` matches source episode."""
    if not _table_exists(conn, "episode_evidence") or not _table_exists(conn, "episodes"):
        return None
    row = conn.execute(
        "SELECT e.evidence_id, e.episode_id, e.task_id, e.digest, e.cas_holder_id "
        "FROM episode_evidence AS e JOIN episodes AS ep ON ep.episode_id = e.episode_id "
        "WHERE e.evidence_id = ? AND ep.owner_id = ? AND ep.repo_id = ?",
        (evidence_id, owner_id, repo_id),
    ).fetchone()
    return None if row is None else (str(row[0]), str(row[1]), str(row[2]), str(row[3]), str(row[4]))


def read_evidence_ids_for_owner_sql(conn: sqlite3.Connection, owner_id: str) -> frozenset[str]:
    """Return every ``episode_evidence.evidence_id`` created by ``owner_id``."""
    if not (_table_exists(conn, "episode_evidence") and _table_exists(conn, "episodes")):
        return frozenset()
    rows = conn.execute(
        "SELECT e.evidence_id FROM episode_evidence AS e JOIN episodes AS ep ON ep.episode_id = e.episode_id "
        "WHERE ep.owner_id = ?", (owner_id,),
    ).fetchall()
    return frozenset(str(r[0]) for r in rows)


def filter_candidates_for_promotion_sql(
    conn: sqlite3.Connection, base_rows: tuple[SkillCandidateRow, ...], *,
    owner_id: str, pinned_families: dict[str, SkillRef],
) -> tuple[SkillCandidateRow, ...]:
    """Overlay dormant states and explicit owner-default filtering over active candidate rows."""
    dormant, defaults = read_dormant_and_defaults_maps(conn, owner_id=owner_id)
    out: list[SkillCandidateRow] = []
    for cand in base_rows:
        row, pin_ref = cand.row, pinned_families.get(cand.row.family_id)
        if pin_ref is not None and row.ref != pin_ref:
            continue
        if (row.scope is SkillScope.OWNER and row.status is SkillStatus.ACTIVE
                and (row.family_id, row.variant_key) in dormant):
            row = replace(row, status=SkillStatus.DORMANT)
        exp_def = defaults.get(row.family_id)
        if exp_def is None and row.scope is SkillScope.OWNER:
            if (exp_def := read_owner_default_variant_sql(conn, owner_id=owner_id, group_id=row.family_id)) is not None:
                defaults[row.family_id] = exp_def
        if row.scope is SkillScope.OWNER and exp_def is not None and pin_ref is None and row.variant_key != exp_def:
            continue
        is_def = cand.is_head and row.scope is SkillScope.OWNER and (
            row.variant_key == exp_def if exp_def is not None else cand.is_owner_default
        )
        out.append(replace(cand, row=row, is_owner_default=is_def))
    return tuple(out)


def insert_variant_merge_sql(db: sqlite3.Connection, rec: SkillVariantMergeRecord) -> None:
    """Persist pending ``skill_variant_merges`` proposal after checking collisions."""
    if db.execute("SELECT 1 FROM skill_revisions WHERE skill_id = ? LIMIT 1", (rec.new_skill_id,)).fetchone():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_skill_id_already_exists")
    if db.execute(
        "SELECT 1 FROM skill_revisions WHERE owner_id = ? AND family_id = ? AND variant_key = ? LIMIT 1",
        (rec.owner_id, rec.group_id, rec.new_variant_id),
    ).fetchone():
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
    db.execute(
        f"INSERT INTO skill_variant_merges ({MERGE_COLS}) VALUES ({', '.join('?' * 24)})",
        variant_merge_params(rec),
    )


def _resolve_evidence_ref(
    conn: sqlite3.Connection, ev_id: str, fallback: tuple[str, str] | None = None
) -> LineageRef | None:
    if _table_exists(conn, "episodes") and (ev_r := conn.execute(
        "SELECT ep.owner_id, ep.repo_id, e.digest FROM episode_evidence AS e "
        "JOIN episodes AS ep ON ep.episode_id = e.episode_id WHERE e.evidence_id = ?", (ev_id,),
    ).fetchone()) is not None:
        return LineageRef(str(ev_r[0]), str(ev_r[1]), ObjectRef("evidence", ev_id, revision=1, digest=str(ev_r[2])))
    if fallback is not None and (raw_ev := conn.execute(
        "SELECT digest FROM episode_evidence WHERE evidence_id = ?", (ev_id,)
    ).fetchone()) is not None:
        return LineageRef(fallback[0], fallback[1], ObjectRef("evidence", ev_id, revision=1, digest=str(raw_ev[0])))
    return None


def collect_transitive_ancestors_sql(
    conn: sqlite3.Connection, ref: SkillRef
) -> tuple[tuple[SkillRevisionRow, ...], bool, tuple[SkillVariantMergeRecord, ...]]:
    """Walk ``base_ref`` and approved ``skill_variant_merges`` sources transitively in BFS order."""
    if not _table_exists(conn, "skill_revisions"):
        return (), True, ()
    has_merges = _table_exists(conn, "skill_variant_merges")
    queue, seen, chain, merges, missing = deque([ref]), set(), [], [], False
    while queue:
        cur = queue.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        r_raw = conn.execute(
            f"SELECT {REV_COLS} FROM skill_revisions WHERE skill_id=? AND revision_epoch=? AND revision=? AND digest=?",
            cur.as_tuple(),
        ).fetchone()
        if r_raw is None:
            missing = True
            continue
        rev = decode_revision_row(tuple(r_raw))
        chain.append(rev)
        if rev.base_ref is not None:
            queue.append(rev.base_ref)
        if has_merges and rev.scope is SkillScope.OWNER:
            m_raw = conn.execute(
                f"SELECT {MERGE_COLS} FROM skill_variant_merges WHERE owner_id=? AND group_id=? AND new_skill_id=? "
                "AND new_variant_id=? AND merged_ref_digest=? AND status='approved' LIMIT 1",
                (rev.owner_id, rev.family_id, rev.ref.skill_id, rev.variant_key, rev.ref.digest),
            ).fetchone()
            if m_raw is not None:
                m_rec = decode_variant_merge_row(tuple(m_raw))
                merges.append(m_rec)
                queue.extend((m_rec.source_a_ref, m_rec.source_b_ref))
    return tuple(chain), missing, tuple(merges)


def read_skill_evidence_lineage_sql(conn: sqlite3.Connection, ref: SkillRef) -> tuple[tuple[LineageRef, ...], bool]:
    """Return ``(evidence LineageRefs, missing_anchor)`` for ``ref`` across submissions & transitive merges."""
    out: dict[str, LineageRef] = {}
    missing = False
    chain, _, merges = collect_transitive_ancestors_sql(conn, ref)
    target_dicts = [r.ref.to_dict() for r in chain] or [ref.to_dict()]

    def _add_ev(
        ev_id: str,
        fb: tuple[str, str] | None = None,
        exp: dict[str, object] | None = None,
        exp_owner: str | None = None,
    ) -> None:
        nonlocal missing
        res = _resolve_evidence_ref(conn, ev_id, fb)
        if res is None or (exp_owner is not None and res.owner_id != exp_owner):
            missing = True
        elif exp is not None:
            eo, er = str(exp["owner_id"]), str(exp["repo_id"])
            ek, ed = str(exp.get("kind", "evidence")), str(exp["digest"])
            if (res.owner_id, res.repo_id, res.source.digest) != (eo, er, ed):
                missing = True
            out[ev_id] = LineageRef(eo, er, ObjectRef(ek, ev_id, revision=1, digest=ed))
        else:
            out[ev_id] = res

    if _table_exists(conn, "skill_submission_outcomes") and _table_exists(conn, "episode_evidence"):
        for owner_id, repo_id, raw_p in conn.execute(
            "SELECT owner_id, repo_id, payload_json FROM skill_submission_outcomes"
        ):
            try:
                p = json.loads(str(raw_p))
            except ValueError:
                continue
            if p.get("skill_ref") in target_dicts:
                exp_map = p.get("expected_evidence") if isinstance(p.get("expected_evidence"), dict) else {}
                for ev_id in p.get("evidence_ids") or ():
                    raw_exp = exp_map.get(str(ev_id))
                    _add_ev(str(ev_id), (str(owner_id), str(repo_id)), raw_exp if isinstance(raw_exp, dict) else None)
    if _table_exists(conn, "episode_evidence"):
        for m_rec in merges:
            for item in json.loads(m_rec.merged_lineage_json):
                if item.get("kind") == "evidence" and isinstance(ev_id := item.get("id"), str) and ev_id not in out:
                    _add_ev(ev_id, exp_owner=m_rec.owner_id)
    return tuple(out[k] for k in sorted(out)), missing

