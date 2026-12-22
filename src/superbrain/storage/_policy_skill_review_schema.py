"""Policy ``v11`` DDL schema & idempotent column/table helpers for SP4-1 & SP4-4."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from decimal import Decimal

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage._policy_skills_schema import _ACT_GRANT_COLS

DEFAULT_MAX_SKILL_REVIEWS_PER_DAY = 20

_INV_COLS = (
    "invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
    "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at"
)
_RESTORE_CONFLICTS_TABLE = "skill_review_restore_conflicts"
_CONFLICT_COLS = (
    "conflict_id, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
    "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason"
)


def _table_set(db: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}


def require_utc_day(utc_day: str) -> str:
    """Validate and return a strict ``YYYY-MM-DD`` UTC day key."""
    if not isinstance(utc_day, str) or len(utc_day) != 10:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid utc_day")
    try:
        datetime.strptime(utc_day, "%Y-%m-%d")
    except ValueError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid utc_day") from err
    return utc_day


def is_nonzero_decimal_cost(cost_usd: str) -> bool:
    """Return True when ``cost_usd`` represents a concrete nonzero spend."""
    return cost_usd != "unknown" and Decimal(cost_usd) != Decimal(0)


def _ensure_restore_conflicts_table(db: sqlite3.Connection) -> None:
    """Create ``skill_review_restore_conflicts`` if missing so collisions stay out of ``skill_review_invocations``."""
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {_RESTORE_CONFLICTS_TABLE} ("
        "conflict_id TEXT PRIMARY KEY, "
        "orig_invocation_id TEXT NOT NULL, "
        "job_id TEXT NOT NULL, "
        "attempt INTEGER NOT NULL, "
        "task_id TEXT NOT NULL, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "utc_day TEXT NOT NULL, "
        "writer_epoch INTEGER NOT NULL, "
        "state TEXT NOT NULL, "
        "counted INTEGER NOT NULL, "
        "spawned INTEGER NOT NULL, "
        "cost_usd TEXT NOT NULL, "
        "reserved_at TEXT NOT NULL, "
        "settled_at TEXT, "
        "conflict_reason TEXT NOT NULL)"
    )
    db.execute(
        f"CREATE INDEX IF NOT EXISTS idx_srrc_scope_day "
        f"ON {_RESTORE_CONFLICTS_TABLE} (owner_id, repo_id, utc_day, counted)"
    )


def _ensure_recipient_approvals_table(db: sqlite3.Connection) -> None:
    """Create ``skill_review_recipient_approvals`` if missing for SP4-2 approved new recipients."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS skill_review_recipient_approvals ("
        "approval_id TEXT PRIMARY KEY, "
        "owner_id TEXT NOT NULL, "
        "repo_id TEXT NOT NULL, "
        "harness_id TEXT NOT NULL, "
        "provider_endpoint_digest TEXT NOT NULL, "
        "model_config_digest TEXT NOT NULL, "
        "account_digest TEXT NOT NULL, "
        "approved INTEGER NOT NULL CHECK (approved IN (0, 1)), "
        "revoked INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)), "
        "expires_at TEXT, "
        "updated_at TEXT NOT NULL)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_srra_scope_target "
        "ON skill_review_recipient_approvals "
        "(owner_id, repo_id, harness_id, provider_endpoint_digest, model_config_digest, account_digest)"
    )


def _ensure_rollover_cols(db: sqlite3.Connection) -> None:
    """Ensure ``skill_review_invocations`` carries durable pending-rollover origin columns."""
    cols = {str(r[1]) for r in db.execute("PRAGMA table_info(skill_review_invocations)").fetchall()}
    if "pending_rollover_utc_day" not in cols:
        db.execute("ALTER TABLE skill_review_invocations ADD COLUMN pending_rollover_utc_day TEXT")
    if "pending_rollover_writer_epoch" not in cols:
        db.execute("ALTER TABLE skill_review_invocations ADD COLUMN pending_rollover_writer_epoch INTEGER")


def _inv_select_cols(db: sqlite3.Connection) -> str:
    cols = {str(r[1]) for r in db.execute("PRAGMA table_info(skill_review_invocations)").fetchall()}
    if "pending_rollover_utc_day" in cols and "pending_rollover_writer_epoch" in cols:
        return f"{_INV_COLS}, pending_rollover_utc_day, pending_rollover_writer_epoch"
    return _INV_COLS


def apply_policy_v11(db: sqlite3.Connection) -> None:
    """Policy ``v11``: daily review quota/invocations/locks + widen ``grant_action`` + ``skill_promotion_grants``."""
    existing = _table_set(db)

    if "skill_activation_grants" in existing:
        db.execute(
            "CREATE TABLE skill_activation_grants_v11 ("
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
            "ended_at TEXT, "
            "grant_action TEXT NOT NULL DEFAULT 'skill_activate' "
            "CHECK (grant_action IN ('skill_activate', 'reject', 'skill_promote')))"
        )
        db.execute(
            f"INSERT INTO skill_activation_grants_v11 ({_ACT_GRANT_COLS}) "
            f"SELECT {_ACT_GRANT_COLS} FROM skill_activation_grants"
        )
        db.execute("DROP TABLE skill_activation_grants")
        db.execute("ALTER TABLE skill_activation_grants_v11 RENAME TO skill_activation_grants")

    if "skill_promotion_grants" not in existing:
        db.execute(
            "CREATE TABLE skill_promotion_grants ("
            "grant_id TEXT PRIMARY KEY, "
            "owner_id TEXT NOT NULL, "
            "source_repo_id TEXT NOT NULL, "
            "target_scope TEXT NOT NULL CHECK (target_scope IN ('owner')), "
            "grant_action TEXT NOT NULL CHECK (grant_action IN ('skill_activate', 'reject', 'skill_promote')), "
            "manifest_digest TEXT NOT NULL, "
            "approval_id TEXT NOT NULL UNIQUE, "
            "signer_id TEXT NOT NULL, "
            "trust_generation INTEGER NOT NULL CHECK (trust_generation >= 1), "
            "restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (restore_epoch >= 0), "
            "status TEXT NOT NULL CHECK (status IN ('open', 'committed', 'aborted', 'invalidated_by_restore')), "
            "opened_at TEXT NOT NULL, "
            "ended_at TEXT)"
        )
        db.execute("CREATE INDEX idx_spg_owner_status ON skill_promotion_grants (owner_id, status)")

    if "skill_promotion_grant_items" not in existing:
        db.execute(
            "CREATE TABLE skill_promotion_grant_items ("
            "grant_id TEXT NOT NULL REFERENCES skill_promotion_grants(grant_id) ON DELETE CASCADE, "
            "item_order INTEGER NOT NULL CHECK (item_order >= 0), "
            "skill_id TEXT NOT NULL, "
            "revision_epoch INTEGER NOT NULL CHECK (revision_epoch >= 0), "
            "revision INTEGER NOT NULL CHECK (revision >= 1), "
            "head_digest TEXT NOT NULL, "
            "closure_digest TEXT NOT NULL, "
            "expected_owner_head_skill_id TEXT, "
            "expected_owner_head_epoch INTEGER, "
            "expected_owner_head_revision INTEGER, "
            "expected_owner_head_digest TEXT, "
            "PRIMARY KEY (grant_id, item_order))"
        )

    if "skill_review_quota_configs" not in existing:
        db.execute(
            "CREATE TABLE skill_review_quota_configs ("
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)), "
            "max_reviews_per_day INTEGER NOT NULL "
            f"CHECK (max_reviews_per_day BETWEEN 0 AND {DEFAULT_MAX_SKILL_REVIEWS_PER_DAY}), "
            "updated_at TEXT NOT NULL, "
            "PRIMARY KEY (owner_id, repo_id))"
        )

    if "skill_review_invocations" not in existing:
        db.execute(
            "CREATE TABLE skill_review_invocations ("
            "invocation_id TEXT PRIMARY KEY, "
            "job_id TEXT NOT NULL, "
            "attempt INTEGER NOT NULL CHECK (attempt >= 1), "
            "task_id TEXT NOT NULL, "
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "utc_day TEXT NOT NULL, "
            "writer_epoch INTEGER NOT NULL CHECK (writer_epoch >= 1), "
            "state TEXT NOT NULL CHECK (state IN ('reserved', 'settled', 'outcome_unknown')), "
            "counted INTEGER NOT NULL DEFAULT 1 CHECK (counted IN (0, 1)), "
            "spawned INTEGER NOT NULL DEFAULT 0 CHECK (spawned IN (0, 1)), "
            "cost_usd TEXT NOT NULL DEFAULT 'unknown', "
            "reserved_at TEXT NOT NULL, "
            "settled_at TEXT, "
            "pending_rollover_utc_day TEXT, "
            "pending_rollover_writer_epoch INTEGER, "
            "UNIQUE (job_id, attempt))"
        )
        db.execute(
            "CREATE INDEX idx_sri_scope_day ON skill_review_invocations (owner_id, repo_id, utc_day, counted)"
        )
    else:
        _ensure_rollover_cols(db)

    if "skill_review_accounting_locks" not in existing:
        db.execute(
            "CREATE TABLE skill_review_accounting_locks ("
            "owner_id TEXT NOT NULL, "
            "repo_id TEXT NOT NULL, "
            "utc_day TEXT NOT NULL, "
            "lock_state TEXT NOT NULL CHECK (lock_state IN ('locked', 'unlocked')), "
            "reason TEXT NOT NULL, "
            "restore_epoch INTEGER NOT NULL DEFAULT 0 CHECK (restore_epoch >= 0), "
            "locked_at TEXT NOT NULL, "
            "unlocked_at TEXT, "
            "unlocked_by TEXT, "
            "PRIMARY KEY (owner_id, repo_id, utc_day))"
        )
    _ensure_restore_conflicts_table(db)
    _ensure_recipient_approvals_table(db)


def _parse_utc_iso(raw: str) -> datetime:
    norm = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    return datetime.fromisoformat(norm).astimezone(UTC)


def _earlier_expiry(exp_a: str | None, exp_b: str | None) -> str | None:
    if exp_a is None:
        return exp_b
    if exp_b is None:
        return exp_a
    return exp_a if _parse_utc_iso(exp_a) <= _parse_utc_iso(exp_b) else exp_b


def upsert_skill_review_recipient_approval(
    db: sqlite3.Connection,
    *,
    approval_id: str,
    owner_id: str,
    repo_id: str,
    harness_id: str,
    provider_endpoint_digest: str,
    model_config_digest: str,
    account_digest: str,
    approved: bool,
    revoked: bool,
    exp_text: str | None,
    stamp: str,
) -> None:
    """Insert or monotonically restrict an approval row, rejecting retargeting or expiry extension."""
    _ensure_recipient_approvals_table(db)
    existing = db.execute(
        "SELECT owner_id, repo_id, harness_id, provider_endpoint_digest, model_config_digest, "
        "account_digest, approved, revoked, expires_at "
        "FROM skill_review_recipient_approvals WHERE approval_id = ?",
        (approval_id,),
    ).fetchone()
    incoming_key = (
        owner_id,
        repo_id,
        harness_id,
        provider_endpoint_digest,
        model_config_digest,
        account_digest,
    )
    if existing is not None:
        existing_key = tuple(str(existing[i]) for i in range(6))
        if existing_key != incoming_key:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot retarget recipient approval")
        if int(str(existing[7])) == 1 and not revoked:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot unrevoke recipient approval")
        if int(str(existing[6])) == 0 and approved:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot re-approve disapproved recipient approval")
        if existing[8] is not None and (
            exp_text is None or _parse_utc_iso(exp_text) > _parse_utc_iso(str(existing[8]))
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot extend recipient approval expiry")
    db.execute(
        "INSERT INTO skill_review_recipient_approvals ("
        "approval_id, owner_id, repo_id, harness_id, provider_endpoint_digest, "
        "model_config_digest, account_digest, approved, revoked, expires_at, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (approval_id) DO UPDATE SET "
        "approved = excluded.approved, revoked = excluded.revoked, "
        "expires_at = excluded.expires_at, updated_at = excluded.updated_at",
        (
            approval_id,
            owner_id,
            repo_id,
            harness_id,
            provider_endpoint_digest,
            model_config_digest,
            account_digest,
            1 if approved else 0,
            1 if revoked else 0,
            exp_text,
            stamp,
        ),
    )


def carry_forward_recipient_approvals(
    live_db: sqlite3.Connection,
    staged_db: sqlite3.Connection,
    *,
    live_tables: set[str],
    stamp: str,
) -> None:
    """Carry forward revocations, disapprovals, shortened expiries, and retarget-conflict revokes."""
    if "skill_review_recipient_approvals" not in live_tables:
        return
    _ensure_recipient_approvals_table(staged_db)
    rows = live_db.execute(
        "SELECT approval_id, owner_id, repo_id, harness_id, provider_endpoint_digest, "
        "model_config_digest, account_digest, approved, revoked, expires_at, updated_at "
        "FROM skill_review_recipient_approvals"
    ).fetchall()
    for row in rows:
        appr_id = str(row[0])
        live_key = tuple(str(row[i]) for i in range(1, 7))
        live_app = int(str(row[7]))
        live_rev = int(str(row[8]))
        live_exp = None if row[9] is None else str(row[9])
        live_upd = str(row[10])
        staged = staged_db.execute(
            "SELECT owner_id, repo_id, harness_id, provider_endpoint_digest, model_config_digest, "
            "account_digest, approved, revoked, expires_at, updated_at "
            "FROM skill_review_recipient_approvals WHERE approval_id = ?",
            (appr_id,),
        ).fetchone()
        if staged is None:
            # Preserve the (approval_id -> owner/repo/target_profile, expires_at) binding fail-closed
            # with approved=0 so post-backup approvals neither authorize nor become retargetable.
            staged_db.execute(
                "INSERT INTO skill_review_recipient_approvals ("
                "approval_id, owner_id, repo_id, harness_id, provider_endpoint_digest, "
                "model_config_digest, account_digest, approved, revoked, expires_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    appr_id,
                    *live_key,
                    0,
                    live_rev,
                    live_exp,
                    max(live_upd, stamp),
                ),
            )
            continue
        staged_key = tuple(str(staged[i]) for i in range(6))
        staged_upd = str(staged[9])
        merged_upd = max(live_upd, staged_upd, stamp)
        if staged_key != live_key:
            staged_db.execute(
                "UPDATE skill_review_recipient_approvals "
                "SET approved = 0, revoked = 1, updated_at = ? WHERE approval_id = ?",
                (merged_upd, appr_id),
            )
            continue
        merged_app = 0 if (live_app == 0 or int(str(staged[6])) == 0) else 1
        merged_rev = 1 if (live_rev == 1 or int(str(staged[7])) == 1) else 0
        staged_exp = None if staged[8] is None else str(staged[8])
        merged_exp = _earlier_expiry(live_exp, staged_exp)
        staged_db.execute(
            "UPDATE skill_review_recipient_approvals "
            "SET approved = ?, revoked = ?, expires_at = ?, updated_at = ? WHERE approval_id = ?",
            (merged_app, merged_rev, merged_exp, merged_upd, appr_id),
        )


def revoke_all_staged_recipient_approvals(staged_db: sqlite3.Connection, *, stamp: str) -> None:
    """Fail-closed invalidation of staged recipient approvals when live policy DB is missing/corrupt."""
    _ensure_recipient_approvals_table(staged_db)
    staged_db.execute(
        "UPDATE skill_review_recipient_approvals SET revoked = 1, updated_at = ? WHERE revoked = 0",
        (stamp,),
    )


__all__ = [
    "DEFAULT_MAX_SKILL_REVIEWS_PER_DAY",
    "_CONFLICT_COLS",
    "_INV_COLS",
    "_RESTORE_CONFLICTS_TABLE",
    "_ensure_recipient_approvals_table",
    "_ensure_restore_conflicts_table",
    "_ensure_rollover_cols",
    "_inv_select_cols",
    "_table_set",
    "apply_policy_v11",
    "carry_forward_recipient_approvals",
    "is_nonzero_decimal_cost",
    "require_utc_day",
    "revoke_all_staged_recipient_approvals",
    "upsert_skill_review_recipient_approval",
]
