"""Storage row records and decoders for ``store v12`` skill tables (SP3-3)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.storage.ledger import Txn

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
    inner = getattr(tx, "_txn", None)
    if not isinstance(inner, Txn):
        raise BrainError(ErrorCode.INVALID_INPUT, "expected storage KernelTx")
    return inner


def db_of(tx: object) -> sqlite3.Connection:
    return txn_of(tx).db


def decode_revision_row(row: tuple[object, ...]) -> SkillRevisionRow:
    res_raw = json.loads(str(row[15]))
    resources = tuple(
        StoredSkillResourceMeta(
            relpath=str(item["relpath"]),
            digest=str(item["digest"]),
            holder_id=str(item["holder_id"]),
            mime_type=str(item.get("mime_type", "application/octet-stream")),
            size_bytes=int(item.get("size_bytes", 0)),
            executable=bool(item.get("executable", False)),
        )
        for item in res_raw
    )
    base_ref: SkillRef | None = None
    if row[18] is not None and row[19] is not None and row[20] is not None and row[21] is not None:
        base_ref = SkillRef(
            skill_id=str(row[18]),
            revision_epoch=int(str(row[19])),
            revision=int(str(row[20])),
            digest=str(row[21]),
        )
    sections: dict[str, str | None] | None = None
    if len(row) > 28 and row[28] is not None:
        raw_sec = json.loads(str(row[28]))
        if isinstance(raw_sec, dict):
            sections = {
                str(k): (None if v is None else str(v))
                for k, v in raw_sec.items()
            }
    return SkillRevisionRow(
        ref=SkillRef(
            skill_id=str(row[0]),
            revision_epoch=int(str(row[1])),
            revision=int(str(row[2])),
            digest=str(row[3]),
        ),
        family_id=str(row[4]),
        variant_key=str(row[5]),
        owner_id=str(row[6]),
        scope=SkillScope(str(row[7])),
        repo_key=str(row[8]),
        source=SkillSource(str(row[9])),
        status=SkillStatus(str(row[10])),
        title=str(row[11]),
        l0_summary=str(row[12]),
        l1_ref=str(row[13]),
        l1_holder_id=str(row[14]),
        resources=resources,
        tags=tuple(str(t) for t in json.loads(str(row[16]))),
        capabilities=tuple(str(c) for c in json.loads(str(row[17]))),
        base_ref=base_ref,
        high_risk=bool(row[22]),
        indirect_command=bool(row[23]),
        created_at=str(row[24]),
        created_by_principal=str(row[25]),
        activated_at=None if row[26] is None else str(row[26]),
        activated_approval_id=None if row[27] is None else str(row[27]),
        sections=sections,
    )


def decode_head_row(row: tuple[object, ...]) -> SkillHeadRow:
    head_ref: SkillRef | None = None
    if row[4] is not None and row[5] is not None and row[6] is not None and row[7] is not None:
        head_ref = SkillRef(
            skill_id=str(row[4]),
            revision_epoch=int(str(row[5])),
            revision=int(str(row[6])),
            digest=str(row[7]),
        )
    active_ref: SkillRef | None = None
    if row[9] is not None and row[10] is not None and row[11] is not None and row[12] is not None:
        active_ref = SkillRef(
            skill_id=str(row[9]),
            revision_epoch=int(str(row[10])),
            revision=int(str(row[11])),
            digest=str(row[12]),
        )
    return SkillHeadRow(
        family_id=str(row[0]),
        variant_key=str(row[1]),
        scope=SkillScope(str(row[2])),
        repo_key=str(row[3]),
        head_ref=head_ref,
        head_status=None if row[8] is None else SkillStatus(str(row[8])),
        active_ref=active_ref,
        updated_at=str(row[13]),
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
    return (
        conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        is not None
    )


def resolve_legacy_outcome_checkout_in_db(conn: sqlite3.Connection, *, outcome_id: str) -> str | None:
    """Resolve immutable ``checkout_id`` from ``skill_usage_events`` + ``skill_usage`` when outcome row lacks one."""
    deliv_ids: set[str] = set()
    task_ids: set[str] = set()
    if _table_exists(conn, "skill_usage_events"):
        escaped = outcome_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        for r in conn.execute(
            "SELECT delivery_id, detail_json FROM skill_usage_events WHERE detail_json LIKE ? ESCAPE '\\'",
            (f"%{escaped}%",),
        ).fetchall():
            try:
                detail = json.loads(str(r[1]))
            except (ValueError, TypeError):
                continue
            if not isinstance(detail, dict) or detail.get("outcome_id") != outcome_id:
                continue
            if r[0]:
                deliv_ids.add(str(r[0]))
            tid = detail.get("task_id")
            if isinstance(tid, str) and tid:
                task_ids.add(tid)
    if _table_exists(conn, "skill_usage"):
        for r in conn.execute(
            "SELECT delivery_id, task_id FROM skill_usage WHERE outcome_id = ?",
            (outcome_id,),
        ).fetchall():
            if r[0]:
                deliv_ids.add(str(r[0]))
            if r[1]:
                task_ids.add(str(r[1]))
    found_checkouts: set[str] = set()
    for did in sorted(deliv_ids):
        for tbl in ("deliveries", "skill_deliveries"):
            if _table_exists(conn, tbl):
                row = conn.execute(f"SELECT checkout_id FROM {tbl} WHERE delivery_id = ?", (did,)).fetchone()
                if row is not None and row[0]:
                    found_checkouts.add(str(row[0]))
    if not found_checkouts and task_ids and _table_exists(conn, "tasks"):
        for tid in sorted(task_ids):
            row = conn.execute("SELECT checkout_id FROM tasks WHERE task_id = ?", (tid,)).fetchone()
            if row is not None and row[0]:
                found_checkouts.add(str(row[0]))
    return next(iter(found_checkouts)) if len(found_checkouts) == 1 else None
