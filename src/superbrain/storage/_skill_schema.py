"""Store v12/v13 append-only migrations: skill loop tables & send_attempt v12 metadata (SP3-2 / SP3-6)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage._skill_models import resolve_legacy_outcome_checkout_in_db

_ALTERED_TABLES: tuple[str, ...] = ("artifact_send_attempt", "deliveries")
_NEW_V12_TABLES: tuple[str, ...] = (
    "skill_families",
    "skill_revisions",
    "skill_heads",
    "skill_pins",
    "skill_pin_losses",
    "skill_deliveries",
    "skill_delivery_items",
    "skill_usage",
    "skill_usage_events",
    "skill_submission_outcomes",
    "skill_get_results",
)
STORE_V12_TABLES: frozenset[str] = frozenset(_NEW_V12_TABLES)

_ALTER_STMTS: dict[str, tuple[str, ...]] = {
    "artifact_send_attempt": (
        "ALTER TABLE artifact_send_attempt ADD COLUMN artifact_kind TEXT NOT NULL DEFAULT 'handoff'",
        "ALTER TABLE artifact_send_attempt ADD COLUMN read_mode TEXT",
        "ALTER TABLE artifact_send_attempt ADD COLUMN delivery_id TEXT",
        "ALTER TABLE artifact_send_attempt ADD COLUMN artifact_digest TEXT",
    ),
    "deliveries": (
        "ALTER TABLE deliveries ADD COLUMN context_budget_tokens INTEGER",
    ),
}

_NEW_TABLE_STMTS: dict[str, str] = {
    "skill_families": (
        "CREATE TABLE skill_families ("
        "family_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "scope TEXT NOT NULL CHECK (scope IN ('project', 'owner', 'public')), "
        "repo_key TEXT NOT NULL, "
        "title TEXT NOT NULL, "
        "latest_revision_epoch INTEGER NOT NULL DEFAULT 0 CHECK (latest_revision_epoch >= 0), "
        "latest_revision INTEGER NOT NULL DEFAULT 0 CHECK (latest_revision >= 0), "
        "active_revision_epoch INTEGER, "
        "active_revision INTEGER, "
        "active_digest TEXT, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    ),
    "skill_revisions": (
        "CREATE TABLE skill_revisions ("
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "family_id TEXT NOT NULL, "
        "variant_key TEXT NOT NULL DEFAULT 'default', "
        "owner_id TEXT NOT NULL, "
        "scope TEXT NOT NULL CHECK (scope IN ('project', 'owner', 'public')), "
        "repo_key TEXT NOT NULL, "
        "source TEXT NOT NULL CHECK (source IN ('agent_reported', 'catalog_imported')), "
        "status TEXT NOT NULL CHECK (status IN "
        "('pending_approval', 'active', 'rejected', 'dormant', 'revoked', 'quarantined')), "
        "title TEXT NOT NULL, "
        "l0_summary TEXT NOT NULL, "
        "l1_ref TEXT NOT NULL, "
        "l1_holder_id TEXT NOT NULL, "
        "l2_ref TEXT, "
        "resources_json TEXT NOT NULL, "
        "tags_json TEXT NOT NULL, "
        "capabilities_json TEXT NOT NULL, "
        "base_skill_id TEXT, "
        "base_revision_epoch INTEGER, "
        "base_revision INTEGER, "
        "base_digest TEXT, "
        "high_risk INTEGER NOT NULL DEFAULT 0 CHECK (high_risk IN (0, 1)), "
        "indirect_command INTEGER NOT NULL DEFAULT 0 CHECK (indirect_command IN (0, 1)), "
        "created_at TEXT NOT NULL, "
        "created_by_principal TEXT NOT NULL, "
        "activated_at TEXT, "
        "activated_approval_id TEXT, "
        "superseded_at TEXT, "
        "superseded_by_digest TEXT, "
        "PRIMARY KEY (skill_id, revision_epoch, revision))"
    ),
    "skill_heads": (
        "CREATE TABLE skill_heads ("
        "family_id TEXT NOT NULL, "
        "variant_key TEXT NOT NULL, "
        "scope TEXT NOT NULL CHECK (scope IN ('project', 'owner', 'public')), "
        "repo_key TEXT NOT NULL, "
        "head_skill_id TEXT, "
        "head_revision_epoch INTEGER, "
        "head_revision INTEGER, "
        "head_digest TEXT, "
        "head_status TEXT, "
        "active_skill_id TEXT, "
        "active_revision_epoch INTEGER, "
        "active_revision INTEGER, "
        "active_digest TEXT, "
        "updated_at TEXT NOT NULL, "
        "PRIMARY KEY (family_id, variant_key, scope, repo_key))"
    ),
    "skill_pins": (
        "CREATE TABLE skill_pins ("
        "repo_id TEXT NOT NULL, "
        "family_id TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, "
        "scope TEXT NOT NULL CHECK (scope IN ('project', 'owner', 'public')), "
        "repo_key TEXT NOT NULL, "
        "variant_key TEXT NOT NULL, "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "pinned_at TEXT NOT NULL, "
        "pinned_by_principal TEXT NOT NULL, "
        "PRIMARY KEY (repo_id, family_id))"
    ),
    "skill_pin_losses": (
        "CREATE TABLE skill_pin_losses ("
        "repo_id TEXT NOT NULL, "
        "family_id TEXT NOT NULL, "
        "lost_skill_id TEXT NOT NULL, "
        "lost_revision_epoch INTEGER NOT NULL CHECK (lost_revision_epoch >= 0), "
        "lost_revision INTEGER NOT NULL CHECK (lost_revision >= 1), "
        "lost_digest TEXT NOT NULL, "
        "reason TEXT NOT NULL, "
        "detected_at TEXT NOT NULL, "
        "detected_restore_epoch INTEGER NOT NULL CHECK (detected_restore_epoch >= 0), "
        "resolved_at TEXT, "
        "resolved_by_principal TEXT, "
        "PRIMARY KEY (repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision, lost_digest))"
    ),
    "skill_deliveries": (
        "CREATE TABLE skill_deliveries ("
        "delivery_id TEXT PRIMARY KEY, "
        "task_id TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "checkout_id TEXT NOT NULL, "
        "principal_id TEXT NOT NULL, "
        "os_name TEXT NOT NULL DEFAULT '', "
        "session_ref TEXT, "
        "selector_mode TEXT NOT NULL, "
        "query_text TEXT, "
        "delivered_at TEXT NOT NULL, "
        "restore_epoch INTEGER NOT NULL CHECK (restore_epoch >= 0), "
        "trust_generation INTEGER NOT NULL CHECK (trust_generation >= 1))"
    ),
    "skill_delivery_items": (
        "CREATE TABLE skill_delivery_items ("
        "delivery_id TEXT NOT NULL REFERENCES skill_deliveries(delivery_id), "
        "item_order INTEGER NOT NULL CHECK (item_order >= 0), "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "family_id TEXT NOT NULL, "
        "scope TEXT NOT NULL CHECK (scope IN ('project', 'owner', 'public')), "
        "status_at_delivery TEXT NOT NULL, "
        "read_mode TEXT NOT NULL, "
        "PRIMARY KEY (delivery_id, item_order))"
    ),
    "skill_usage": (
        "CREATE TABLE skill_usage ("
        "usage_id TEXT PRIMARY KEY, "
        "delivery_id TEXT NOT NULL, "
        "principal_id TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "harness_id TEXT NOT NULL, "
        "os_name TEXT NOT NULL DEFAULT '', "
        "session_ref TEXT, "
        "task_id TEXT, "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "level TEXT NOT NULL CHECK (level IN "
        "('nominated', 'served_only', 'read_ack', 'declared_applied', 'observed_behavior')), "
        "read_mode TEXT, "
        "served_receipt_id TEXT, "
        "outcome_id TEXT, "
        "local_file_excluded INTEGER NOT NULL DEFAULT 0 CHECK (local_file_excluded IN (0, 1)), "
        "updated_at TEXT NOT NULL, "
        "UNIQUE (delivery_id, skill_id, revision_epoch, revision))"
    ),
    "skill_usage_events": (
        "CREATE TABLE skill_usage_events ("
        "event_id TEXT PRIMARY KEY, "
        "delivery_id TEXT, "
        "principal_id TEXT NOT NULL, "
        "harness_id TEXT NOT NULL, "
        "os_name TEXT NOT NULL DEFAULT '', "
        "repo_id TEXT NOT NULL, "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "level TEXT NOT NULL CHECK (level IN "
        "('nominated', 'served_only', 'read_ack', 'declared_applied', 'observed_behavior')), "
        "served_receipt_id TEXT, "
        "detail_json TEXT NOT NULL, "
        "recorded_at TEXT NOT NULL)"
    ),
    "skill_submission_outcomes": (
        "CREATE TABLE skill_submission_outcomes ("
        "episode_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "principal_id TEXT NOT NULL, "
        "payload_json TEXT NOT NULL, "
        "created_at TEXT NOT NULL)"
    ),
    "skill_get_results": (
        "CREATE TABLE skill_get_results ("
        "result_id TEXT PRIMARY KEY, "
        "task_id TEXT NOT NULL, "
        "delivery_id TEXT, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "principal_id TEXT NOT NULL, "
        "skill_id TEXT NOT NULL, "
        "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
        "revision INTEGER NOT NULL CHECK (revision >= 1), "
        "digest TEXT NOT NULL, "
        "level TEXT NOT NULL CHECK (level IN ('L0', 'L1', 'L2')), "
        "read_mode TEXT NOT NULL CHECK (read_mode IN ('delivery', 'explicit')), "
        "status TEXT NOT NULL, "
        "reason TEXT, "
        "created_at TEXT NOT NULL)"
    ),
}

_INDEX_STMTS: tuple[str, ...] = (
    "CREATE INDEX idx_skill_revisions_digest ON skill_revisions (digest)",
    "CREATE INDEX idx_skill_revisions_family ON skill_revisions (family_id, scope, repo_key, status)",
    "CREATE INDEX idx_skill_deliveries_repo ON skill_deliveries (repo_id, delivered_at)",
    "CREATE INDEX idx_skill_delivery_items_ref ON skill_delivery_items (skill_id, revision_epoch, revision)",
    "CREATE INDEX idx_skill_usage_repo ON skill_usage (repo_id, level, updated_at)",
    "CREATE INDEX idx_skill_usage_events_skill ON skill_usage_events (skill_id, revision_epoch, revision, recorded_at)",
    (
        "CREATE UNIQUE INDEX idx_skill_usage_events_read_ack_receipt "
        "ON skill_usage_events (served_receipt_id) WHERE level = 'read_ack' AND served_receipt_id IS NOT NULL"
    ),
)


def _upgrade_lineage_source_projection(db: sqlite3.Connection, table: str, *, key_col: str | None) -> None:
    cols = [str(r[1]) for r in db.execute(f"PRAGMA table_info({table})")]
    if not cols or "source_revision_epoch" in cols:
        return
    src_cols = "owner_id, repo_id, source_kind, source_id, source_revision, source_digest, source_revision_epoch"
    prefix_def = f"task_id TEXT NOT NULL, {key_col} TEXT NOT NULL, " if key_col else "task_id TEXT NOT NULL, "
    pk_prefix = f"task_id, {key_col}, " if key_col else "task_id, "
    copy_cols = (
        f"task_id, {key_col}, owner_id, repo_id, source_kind, source_id, source_revision, source_digest"
        if key_col
        else "task_id, owner_id, repo_id, source_kind, source_id, source_revision, source_digest"
    )
    tmp_name = f"{table}_v12_tmp"
    db.execute(
        f"CREATE TABLE {tmp_name} ({prefix_def}"
        "owner_id TEXT NOT NULL, repo_id TEXT NOT NULL, source_kind TEXT NOT NULL, source_id TEXT NOT NULL, "
        "source_revision INTEGER NOT NULL, source_digest TEXT NOT NULL, "
        "source_revision_epoch INTEGER NOT NULL DEFAULT -1, sequence INTEGER NOT NULL, "
        f"PRIMARY KEY ({pk_prefix}{src_cols}))"
    )
    db.execute(
        f"INSERT INTO {tmp_name} ({pk_prefix}{src_cols}, sequence) "
        f"SELECT {copy_cols}, -1, sequence FROM {table}"
    )
    db.execute(f"DROP TABLE {table}")
    db.execute(f"ALTER TABLE {tmp_name} RENAME TO {table}")


def apply_skill_store_v12(db: sqlite3.Connection) -> None:
    """Create store v12 skill tables, extend ``artifact_send_attempt``/``deliveries`` & epoch lineage."""
    existing_tables = {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for required_base in _ALTERED_TABLES:
        if required_base not in existing_tables:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"store v12 requires existing table {required_base}")
    for table, stmts in _ALTER_STMTS.items():
        cols = {str(r[1]) for r in db.execute(f"PRAGMA table_info({table})")}
        for stmt in stmts:
            col_name = stmt.split("ADD COLUMN ", 1)[1].split(" ", 1)[0]
            if col_name not in cols:
                db.execute(stmt)
    if "p_task_lineage_sources" in existing_tables:
        _upgrade_lineage_source_projection(db, "p_task_lineage_sources", key_col=None)
    if "p_field_lineage_sources" in existing_tables:
        _upgrade_lineage_source_projection(db, "p_field_lineage_sources", key_col="field_path_digest")
    for table in _NEW_V12_TABLES:
        if table not in existing_tables:
            db.execute(_NEW_TABLE_STMTS[table])
    for idx_stmt in _INDEX_STMTS:
        stmt = idx_stmt.replace("CREATE UNIQUE INDEX ", "CREATE UNIQUE INDEX IF NOT EXISTS ").replace(
            "CREATE INDEX ", "CREATE INDEX IF NOT EXISTS "
        )
        db.execute(stmt)


def has_skill_store_v12_tables(tables: Collection[str]) -> bool:
    """True when all store v12 skill tables exist."""
    return STORE_V12_TABLES <= set(tables)


def _backfill_skill_submission_outcome_checkouts(db: sqlite3.Connection) -> None:
    existing_tables = {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    has_episodes = "episodes" in existing_tables
    rows = db.execute(
        "SELECT episode_id, payload_json FROM skill_submission_outcomes WHERE checkout_id IS NULL"
    ).fetchall()
    for raw_ep, raw_payload in rows:
        ep_id = str(raw_ep)
        resolved: str | None = None
        try:
            parsed = json.loads(str(raw_payload))
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict) and parsed.get("_checkout_id"):
            resolved = str(parsed["_checkout_id"])
        if resolved is None and ep_id.startswith("outcome:"):
            resolved = resolve_legacy_outcome_checkout_in_db(db, outcome_id=ep_id[len("outcome:") :])
        if resolved is None and has_episodes:
            ep_row = db.execute("SELECT checkout_id FROM episodes WHERE episode_id = ?", (ep_id,)).fetchone()
            if ep_row is not None and ep_row[0]:
                resolved = str(ep_row[0])
        if resolved:
            db.execute(
                "UPDATE skill_submission_outcomes SET checkout_id = ? WHERE episode_id = ? AND checkout_id IS NULL",
                (resolved, ep_id),
            )


def apply_skill_store_v13(db: sqlite3.Connection) -> None:
    """Store v13 upgrade: deliveries budget col, v12 lineage repair, sections_json, outcome checkout_id."""
    existing_tables = {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "deliveries" in existing_tables:
        deliv_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(deliveries)")}
        if "context_budget_tokens" not in deliv_cols:
            db.execute("ALTER TABLE deliveries ADD COLUMN context_budget_tokens INTEGER")
    if "p_task_lineage_sources" in existing_tables:
        _upgrade_lineage_source_projection(db, "p_task_lineage_sources", key_col=None)
    if "p_field_lineage_sources" in existing_tables:
        _upgrade_lineage_source_projection(db, "p_field_lineage_sources", key_col="field_path_digest")
    if "skill_revisions" in existing_tables:
        rev_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(skill_revisions)")}
        if "sections_json" not in rev_cols:
            db.execute("ALTER TABLE skill_revisions ADD COLUMN sections_json TEXT")
    if "skill_submission_outcomes" in existing_tables:
        out_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(skill_submission_outcomes)")}
        if "checkout_id" not in out_cols:
            db.execute("ALTER TABLE skill_submission_outcomes ADD COLUMN checkout_id TEXT")
        _backfill_skill_submission_outcome_checkouts(db)


__all__ = [
    "STORE_V12_TABLES",
    "apply_skill_store_v12",
    "apply_skill_store_v13",
    "has_skill_store_v12_tables",
]
