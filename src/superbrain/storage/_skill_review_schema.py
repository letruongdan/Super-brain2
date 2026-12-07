"""Store ``v14`` SP4-1..SP4-3 review slot/window/marker DDL & SP4-4 shared tables."""

from __future__ import annotations

import sqlite3

STORE_V14_REVIEW_TABLES: tuple[str, ...] = (
    "skill_review_slots",
    "skill_review_windows",
    "skill_review_markers",
    "skill_review_task_epochs",
    "skill_review_restore_state",
    "skill_review_pending",
)

SP4_4_SHARED_TABLES: tuple[str, ...] = (
    "skill_variant_merges",
    "skill_dormant_states",
    "skill_default_proposals",
)


def _existing_tables(db: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}


def _apply_sp4_review_tables(db: sqlite3.Connection, existing: set[str]) -> None:
    if "skill_review_slots" not in existing:
        db.execute(
            "CREATE TABLE skill_review_slots ("
            "task_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "checkout_id TEXT NOT NULL, "
            "session_ref TEXT NOT NULL, "
            "principal_id TEXT NOT NULL, "
            "active_job_id TEXT, "
            "active_window_no INTEGER CHECK (active_window_no IS NULL OR active_window_no IN (1, 2)), "
            "active_window_digest TEXT, "
            "last_window_no INTEGER NOT NULL DEFAULT 0 CHECK (last_window_no BETWEEN 0 AND 2), "
            "last_terminal_outcome TEXT CHECK (last_terminal_outcome IS NULL OR last_terminal_outcome IN ("
            "'succeeded_draft', 'succeeded_patch', 'succeeded_no_candidate', 'discarded', 'cancelled')), "
            "last_terminal_reason TEXT, "
            "last_window_event_refs_json TEXT NOT NULL DEFAULT '[]', "
            "last_terminal_job_id TEXT, "
            "updated_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE UNIQUE INDEX idx_srs_active_job ON skill_review_slots (active_job_id) "
            "WHERE active_job_id IS NOT NULL"
        )
        db.execute(
            "CREATE INDEX idx_srs_scope ON skill_review_slots (owner_id, repo_id, checkout_id)"
        )

    if "skill_review_windows" not in existing:
        db.execute(
            "CREATE TABLE skill_review_windows ("
            "job_id TEXT PRIMARY KEY, "
            "task_id TEXT NOT NULL, "
            "window_no INTEGER NOT NULL CHECK (window_no IN (1, 2)), "
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "checkout_id TEXT NOT NULL, "
            "session_ref TEXT NOT NULL, "
            "principal_id TEXT NOT NULL, "
            "trigger_source TEXT NOT NULL CHECK (trigger_source IN ('auto', 'manual')), "
            "source_window_digest TEXT NOT NULL, "
            "event_refs_json TEXT NOT NULL, "
            "request_payload_digest TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK (status IN ("
            "'queued', 'leased', 'running', 'succeeded_draft', 'succeeded_patch', "
            "'succeeded_no_candidate', 'discarded', 'cancelled')), "
            "terminal_reason TEXT, "
            "result_skill_id TEXT, "
            "result_revision_epoch INTEGER, "
            "result_revision INTEGER, "
            "result_digest TEXT, "
            "created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL, "
            "restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (restore_epoch >= 0), "
            "settlement_json TEXT, "
            "UNIQUE (task_id, window_no))"
        )
        db.execute(
            "CREATE INDEX idx_srw_task_status ON skill_review_windows (task_id, status)"
        )
    else:
        win_cols = {
            str(r[1]) for r in db.execute("PRAGMA table_info(skill_review_windows)").fetchall()
        }
        if "settlement_json" not in win_cols:
            db.execute("ALTER TABLE skill_review_windows ADD COLUMN settlement_json TEXT")

    if "skill_review_markers" not in existing:
        db.execute(
            "CREATE TABLE skill_review_markers ("
            "task_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "checkout_id TEXT NOT NULL, "
            "session_ref TEXT NOT NULL, "
            "principal_id TEXT NOT NULL, "
            "marker_kind TEXT NOT NULL CHECK (marker_kind IN ("
            "'succeeded_draft', 'succeeded_patch', 'succeeded_no_candidate', 'history_unknown')), "
            "job_id TEXT, "
            "result_skill_id TEXT, "
            "result_revision_epoch INTEGER, "
            "result_revision INTEGER, "
            "result_digest TEXT, "
            "source_window_digest TEXT, "
            "restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (restore_epoch >= 0), "
            "recorded_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX idx_srm_scope ON skill_review_markers (owner_id, repo_id, marker_kind)"
        )

    if "skill_review_task_epochs" not in existing:
        db.execute(
            "CREATE TABLE skill_review_task_epochs ("
            "task_id TEXT PRIMARY KEY, "
            "born_restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (born_restore_epoch >= 0), "
            "created_at TEXT NOT NULL)"
        )
        if "tasks" in existing:
            db.execute(
                "INSERT OR IGNORE INTO skill_review_task_epochs (task_id, born_restore_epoch, created_at) "
                "SELECT task_id, 0, COALESCE(created_at, '1970-01-01T00:00:00.000000Z') FROM tasks"
            )

    if "skill_review_restore_state" not in existing:
        db.execute(
            "CREATE TABLE skill_review_restore_state ("
            "id INTEGER PRIMARY KEY CHECK (id = 1), "
            "max_live_loss_epoch INTEGER NOT NULL DEFAULT 0 CHECK (max_live_loss_epoch >= 0), "
            "updated_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO skill_review_restore_state (id, max_live_loss_epoch, updated_at) "
            "VALUES (1, 0, '1970-01-01T00:00:00.000000Z')"
        )

    if "skill_review_pending" not in existing:
        db.execute(
            "CREATE TABLE skill_review_pending ("
            "task_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "checkout_id TEXT NOT NULL, "
            "session_ref TEXT NOT NULL, "
            "source_window_digest TEXT NOT NULL, "
            "reason TEXT NOT NULL CHECK (reason IN ("
            "'flag_disabled', 'profile_unverified', 'no_valid_recipient', "
            "'quota_exhausted', 'accounting_locked', 'blocked_by_policy')), "
            "material_refs_json TEXT NOT NULL DEFAULT '[]', "
            "blocked_by_policy INTEGER NOT NULL CHECK (blocked_by_policy IN (0, 1)), "
            "updated_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX idx_srp_scope ON skill_review_pending (owner_id, repo_id, checkout_id, updated_at)"
        )


def _apply_sp4_4_shared_tables(db: sqlite3.Connection, existing: set[str]) -> None:
    if "skill_variant_merges" not in existing:
        db.execute(
            "CREATE TABLE skill_variant_merges ("
            "proposal_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "group_id TEXT NOT NULL, "
            "source_a_skill_id TEXT NOT NULL, "
            "source_a_revision_epoch INTEGER NOT NULL CHECK (source_a_revision_epoch >= 0), "
            "source_a_revision INTEGER NOT NULL CHECK (source_a_revision >= 1), "
            "source_a_digest TEXT NOT NULL, "
            "source_b_skill_id TEXT NOT NULL, "
            "source_b_revision_epoch INTEGER NOT NULL CHECK (source_b_revision_epoch >= 0), "
            "source_b_revision INTEGER NOT NULL CHECK (source_b_revision >= 1), "
            "source_b_digest TEXT NOT NULL, "
            "new_skill_id TEXT NOT NULL, "
            "new_variant_id TEXT NOT NULL, "
            "merged_ref_digest TEXT NOT NULL, "
            "closure_resource_digests_json TEXT NOT NULL, "
            "diff_vs_a TEXT NOT NULL, "
            "diff_vs_b TEXT NOT NULL, "
            "merged_lineage_json TEXT NOT NULL, "
            "merged_resources_json TEXT NOT NULL, "
            "proposal_digest TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK (status IN ('pending_review', 'approved', 'rejected')), "
            "approval_id TEXT, "
            "created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX idx_svm_owner_group ON skill_variant_merges (owner_id, group_id, status)"
        )

    if "skill_dormant_states" not in existing:
        db.execute(
            "CREATE TABLE skill_dormant_states ("
            "owner_id TEXT NOT NULL, "
            "group_id TEXT NOT NULL, "
            "variant_key TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK (status IN ('active', 'dormant')), "
            "last_activity_at TEXT NOT NULL, "
            "marked_dormant_at TEXT, "
            "recovered_at TEXT, "
            "recovered_by TEXT, "
            "updated_at TEXT NOT NULL, "
            "PRIMARY KEY (owner_id, group_id, variant_key))"
        )
        db.execute(
            "CREATE INDEX idx_sds_status ON skill_dormant_states (owner_id, status)"
        )

    if "skill_default_proposals" not in existing:
        db.execute(
            "CREATE TABLE skill_default_proposals ("
            "proposal_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "group_id TEXT NOT NULL, "
            "current_default_variant TEXT, "
            "current_default_skill_id TEXT, "
            "current_default_revision_epoch INTEGER, "
            "current_default_revision INTEGER, "
            "current_default_digest TEXT, "
            "candidate_variant TEXT NOT NULL, "
            "candidate_skill_id TEXT NOT NULL, "
            "candidate_revision_epoch INTEGER NOT NULL CHECK (candidate_revision_epoch >= 0), "
            "candidate_revision INTEGER NOT NULL CHECK (candidate_revision >= 1), "
            "candidate_digest TEXT NOT NULL, "
            "candidate_closure_digests_json TEXT NOT NULL, "
            "valid_read_ack_count INTEGER NOT NULL CHECK (valid_read_ack_count >= 0), "
            "distinct_repos INTEGER NOT NULL CHECK (distinct_repos >= 0), "
            "distinct_tasks INTEGER NOT NULL CHECK (distinct_tasks >= 0), "
            "candidate_succeeded_count INTEGER NOT NULL CHECK (candidate_succeeded_count >= 0), "
            "candidate_total_count INTEGER NOT NULL CHECK (candidate_total_count >= 0), "
            "default_succeeded_count INTEGER NOT NULL CHECK (default_succeeded_count >= 0), "
            "default_total_count INTEGER NOT NULL CHECK (default_total_count >= 0), "
            "proposal_digest TEXT NOT NULL, "
            "status TEXT NOT NULL CHECK (status IN ('pending_review', 'approved', 'rejected')), "
            "approval_id TEXT, "
            "created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE INDEX idx_sdp_owner_group ON skill_default_proposals (owner_id, group_id, status)"
        )


def record_task_born_epoch_in_tx(
    db: sqlite3.Connection,
    *,
    task_id: str,
    born_restore_epoch: int,
    created_at: str,
) -> None:
    """Record a newly created task's birth ``restore_epoch`` in ``skill_review_task_epochs`` (if v14+)."""
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_review_task_epochs'"
    ).fetchone()
    if row is None:
        return
    db.execute(
        "INSERT OR IGNORE INTO skill_review_task_epochs (task_id, born_restore_epoch, created_at) "
        "VALUES (?, ?, ?)",
        (task_id, max(0, int(born_restore_epoch)), created_at),
    )


def apply_store_v14(db: sqlite3.Connection) -> None:
    """Apply store ``v14`` additive DDL for SP4-1..3 skill review and SP4-4 promotion/dormancy."""
    existing = _existing_tables(db)
    _apply_sp4_review_tables(db, existing)
    _apply_sp4_4_shared_tables(db, existing)


__all__ = [
    "SP4_4_SHARED_TABLES",
    "STORE_V14_REVIEW_TABLES",
    "apply_store_v14",
    "record_task_born_epoch_in_tx",
]
