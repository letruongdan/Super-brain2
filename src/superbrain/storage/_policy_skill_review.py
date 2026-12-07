"""Policy ``v11`` SP4-1 daily review quota/accounting locks, SP4-4 promotion grants, & restore stage hook."""

from __future__ import annotations

import sqlite3
from contextlib import AbstractContextManager
from datetime import datetime

from superbrain.core._kernel_base import is_strict_int, require_opaque_id
from superbrain.core._kernel_jobs import require_decimal
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports._skill_review_store import (
    SkillReviewInvocationRecord,
    SkillReviewQuotaStatus,
)
from superbrain.storage._policy_skill_review_restore import (
    _INV_COLS,
    _RESTORE_CONFLICTS_TABLE,
    SkillReviewPolicyRestoreStageHook,
    _ensure_restore_conflicts_table,
    _table_set,
    with_default_policy_restore_hooks,
)
from superbrain.storage._policy_skills_schema import _ACT_GRANT_COLS
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import utc_timestamp

DEFAULT_MAX_SKILL_REVIEWS_PER_DAY = 20


def _require_utc_day(utc_day: str) -> str:
    if not isinstance(utc_day, str) or len(utc_day) != 10:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid utc_day")
    try:
        datetime.strptime(utc_day, "%Y-%m-%d")
    except ValueError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid utc_day") from err
    return utc_day


def _decode_invocation(row: tuple[object, ...]) -> SkillReviewInvocationRecord:
    return SkillReviewInvocationRecord(
        invocation_id=str(row[0]),
        job_id=str(row[1]),
        attempt=int(str(row[2])),
        task_id=str(row[3]),
        owner_id=str(row[4]),
        repo_id=str(row[5]),
        utc_day=str(row[6]),
        writer_epoch=int(str(row[7])),
        state=str(row[8]),
        counted=bool(int(str(row[9]))),
        spawned=bool(int(str(row[10]))),
        cost_usd=str(row[11]),
        reserved_at=str(row[12]),
        settled_at=None if row[13] is None else str(row[13]),
    )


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
        db.execute(
            "CREATE INDEX idx_spg_owner_status ON skill_promotion_grants (owner_id, status)"
        )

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
            "UNIQUE (job_id, attempt))"
        )
        db.execute(
            "CREATE INDEX idx_sri_scope_day ON skill_review_invocations (owner_id, repo_id, utc_day, counted)"
        )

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


def _query_quota_status_conn(
    db: sqlite3.Connection, *, owner_id: str, repo_id: str, utc_day: str
) -> SkillReviewQuotaStatus:
    cfg = db.execute(
        "SELECT enabled, max_reviews_per_day FROM skill_review_quota_configs WHERE owner_id = ? AND repo_id = ?",
        (owner_id, repo_id),
    ).fetchone()
    enabled = cfg is not None and int(str(cfg[0])) == 1
    cap = int(str(cfg[1])) if (cfg is not None and enabled) else 0
    used_row = db.execute(
        "SELECT COUNT(*) FROM skill_review_invocations "
        "WHERE owner_id = ? AND repo_id = ? AND utc_day = ? AND counted = 1",
        (owner_id, repo_id, utc_day),
    ).fetchone()
    used_today = int(str(used_row[0])) if used_row is not None else 0
    if _RESTORE_CONFLICTS_TABLE in _table_set(db):
        conf_row = db.execute(
            f"SELECT COUNT(*) FROM {_RESTORE_CONFLICTS_TABLE} "
            "WHERE owner_id = ? AND repo_id = ? AND utc_day = ? AND counted = 1",
            (owner_id, repo_id, utc_day),
        ).fetchone()
        if conf_row is not None:
            used_today += int(str(conf_row[0]))
    lock_row = db.execute(
        "SELECT lock_state, reason FROM skill_review_accounting_locks "
        "WHERE owner_id = ? AND repo_id = ? AND utc_day = ?",
        (owner_id, repo_id, utc_day),
    ).fetchone()
    locked = lock_row is not None and str(lock_row[0]) == "locked"
    lock_reason = None if not locked or lock_row is None else str(lock_row[1])
    remaining = 0 if locked else max(0, cap - used_today)
    return SkillReviewQuotaStatus(
        owner_id=owner_id,
        repo_id=repo_id,
        utc_day=utc_day,
        enabled=enabled,
        max_reviews_per_day=cap,
        used_today=used_today,
        remaining=remaining,
        locked=locked,
        lock_reason=lock_reason,
    )


class PolicySkillReviewMixin:
    """``PolicyStore`` SP4-1 daily ``skill_review`` quota, reservation, settlement & DR lock API."""

    _db: sqlite3.Connection
    _schema_version: int

    def _check(self) -> None:
        raise NotImplementedError

    def _immediate(self) -> AbstractContextManager[sqlite3.Connection]:
        raise NotImplementedError

    def _now(self) -> datetime:
        raise NotImplementedError

    def _require_v11_review_tables(self) -> None:
        self._check()
        if self._schema_version < 11:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")

    def set_skill_review_quota_config(
        self,
        *,
        owner_id: str,
        repo_id: str,
        enabled: bool,
        max_reviews_per_day: int = DEFAULT_MAX_SKILL_REVIEWS_PER_DAY,
    ) -> None:
        """Configure per-``(owner_id, repo_id)`` UTC daily skill review quota (capped at 20)."""
        self._require_v11_review_tables()
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        if type(enabled) is not bool or not is_strict_int(max_reviews_per_day):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid quota config")
        if max_reviews_per_day < 0 or max_reviews_per_day > DEFAULT_MAX_SKILL_REVIEWS_PER_DAY:
            raise BrainError(ErrorCode.INVALID_INPUT, "max_reviews_per_day exceeds rollout limit")
        now_dt = self._now()
        stamp = utc_timestamp(now_dt)
        with self._immediate() as db:
            db.execute(
                "INSERT INTO skill_review_quota_configs (owner_id, repo_id, enabled, max_reviews_per_day, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (owner_id, repo_id) DO UPDATE SET "
                "enabled = excluded.enabled, max_reviews_per_day = excluded.max_reviews_per_day, "
                "updated_at = excluded.updated_at",
                (owner_id, repo_id, 1 if enabled else 0, max_reviews_per_day, stamp),
            )

    def read_skill_review_quota_status(
        self, *, owner_id: str, repo_id: str, utc_day: str
    ) -> SkillReviewQuotaStatus:
        """Return effective UTC-day quota status; unconfigured repos fail closed at ``0``."""
        self._require_v11_review_tables()
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        day = _require_utc_day(utc_day)
        try:
            return _query_quota_status_conn(self._db, owner_id=owner_id, repo_id=repo_id, utc_day=day)
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read skill_review quota status", exc) from exc

    def reserve_skill_review_invocation(
        self,
        *,
        invocation_id: str,
        job_id: str,
        attempt: int,
        task_id: str,
        owner_id: str,
        repo_id: str,
        utc_day: str,
        writer_epoch: int,
        now: datetime,
    ) -> SkillReviewInvocationRecord:
        """Atomically reserve one daily review quota unit in ``policy.db`` (idempotent per ``(job_id, attempt)``)."""
        self._require_v11_review_tables()
        require_opaque_id(invocation_id, label="invocation_id")
        require_opaque_id(job_id, label="job_id")
        require_opaque_id(task_id, label="task_id")
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        if not is_strict_int(attempt) or attempt < 1 or not is_strict_int(writer_epoch) or writer_epoch < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid invocation reservation parameters")
        day = _require_utc_day(utc_day)
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            existing = db.execute(
                f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE job_id = ? AND attempt = ?",
                (job_id, attempt),
            ).fetchone()
            if existing is not None:
                rec = _decode_invocation(tuple(existing))
                if (rec.owner_id, rec.repo_id, rec.task_id) != (owner_id, repo_id, task_id):
                    raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "invocation reservation scope mismatch")
                if writer_epoch < rec.writer_epoch:
                    raise BrainError(ErrorCode.REVISION_CONFLICT, "stale writer_epoch for invocation reservation")
                if rec.state != "reserved" or not rec.counted:
                    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review reservation no longer live")
                status = _query_quota_status_conn(db, owner_id=owner_id, repo_id=repo_id, utc_day=day)
                if status.locked:
                    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review accounting locked")
                if not status.enabled:
                    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota disabled")
                if rec.utc_day == day:
                    if status.used_today > status.max_reviews_per_day:
                        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota exhausted")
                    if writer_epoch > rec.writer_epoch:
                        db.execute(
                            "UPDATE skill_review_invocations SET writer_epoch = ? WHERE invocation_id = ?",
                            (writer_epoch, rec.invocation_id),
                        )
                        refreshed = db.execute(
                            f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE invocation_id = ?",
                            (rec.invocation_id,),
                        ).fetchone()
                        assert refreshed is not None
                        return _decode_invocation(tuple(refreshed))
                    return rec
                old_status = _query_quota_status_conn(db, owner_id=owner_id, repo_id=repo_id, utc_day=rec.utc_day)
                acct_started = (
                    rec.attempt == 1
                    and "accounting_invocations" in _table_set(db)
                    and db.execute(
                        "SELECT 1 FROM accounting_invocations WHERE job_id = ? LIMIT 1", (job_id,)
                    ).fetchone()
                    is not None
                )
                if old_status.locked or rec.spawned or rec.cost_usd != "unknown" or acct_started:
                    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota rollover unavailable")
                if status.remaining <= 0:
                    raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota exhausted")
                db.execute(
                    "UPDATE skill_review_invocations SET utc_day = ?, writer_epoch = ? WHERE invocation_id = ?",
                    (day, writer_epoch, rec.invocation_id),
                )
                moved = db.execute(
                    f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE invocation_id = ?",
                    (rec.invocation_id,),
                ).fetchone()
                assert moved is not None
                return _decode_invocation(tuple(moved))
            status = _query_quota_status_conn(db, owner_id=owner_id, repo_id=repo_id, utc_day=day)
            if status.locked:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review accounting locked")
            if not status.enabled or status.remaining <= 0:
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota exhausted")
            db.execute(
                f"INSERT INTO skill_review_invocations ({_INV_COLS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'reserved', 1, 0, 'unknown', ?, NULL)",
                (invocation_id, job_id, attempt, task_id, owner_id, repo_id, day, writer_epoch, stamp),
            )
            created = db.execute(
                f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE invocation_id = ?",
                (invocation_id,),
            ).fetchone()
            assert created is not None
            return _decode_invocation(tuple(created))

    def settle_skill_review_invocation(
        self,
        *,
        invocation_id: str,
        spawned: bool,
        counted: bool,
        cost_usd: str = "unknown",
        outcome_unknown: bool = False,
        now: datetime,
    ) -> SkillReviewInvocationRecord:
        """Settle a review invocation preserving ``cost_usd='unknown'`` & monotonic ``counted`` once spawned."""
        self._require_v11_review_tables()
        require_opaque_id(invocation_id, label="invocation_id")
        if type(spawned) is not bool or type(counted) is not bool or type(outcome_unknown) is not bool:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid settle booleans")
        if cost_usd != "unknown":
            cost_usd = require_decimal(cost_usd)
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            row = db.execute(
                f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE invocation_id = ?",
                (invocation_id,),
            ).fetchone()
            if row is None:
                raise BrainError(ErrorCode.NOT_FOUND, "skill review invocation not found")
            prev = _decode_invocation(tuple(row))
            already_settled_concrete = prev.state == "settled" and prev.cost_usd != "unknown"
            eff_spawned = prev.spawned or spawned
            eff_unknown = (
                False
                if prev.state == "settled"
                else (outcome_unknown or (prev.state == "outcome_unknown" and cost_usd == "unknown"))
            )
            eff_cost = (
                prev.cost_usd
                if already_settled_concrete
                else (cost_usd if cost_usd != "unknown" else prev.cost_usd)
            )
            was_committed_count = prev.state != "reserved" and prev.counted
            eff_counted = (
                True
                if (eff_spawned or eff_unknown or was_committed_count or eff_cost != "unknown")
                else (prev.counted and counted)
            )
            eff_state = "outcome_unknown" if eff_unknown else "settled"
            db.execute(
                "UPDATE skill_review_invocations "
                "SET state = ?, counted = ?, spawned = ?, cost_usd = ?, settled_at = COALESCE(settled_at, ?) "
                "WHERE invocation_id = ?",
                (eff_state, 1 if eff_counted else 0, 1 if eff_spawned else 0, eff_cost, stamp, invocation_id),
            )
            updated = db.execute(
                f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE invocation_id = ?",
                (invocation_id,),
            ).fetchone()
            assert updated is not None
            return _decode_invocation(tuple(updated))

    def rollback_skill_review_rollover(
        self,
        *,
        invocation_id: str,
        prev_utc_day: str,
        prev_writer_epoch: int,
    ) -> bool:
        """Roll back an unspawned UTC-day rollover in ``policy.db`` when paired ``store.db`` reservation fails."""
        self._require_v11_review_tables()
        require_opaque_id(invocation_id, label="invocation_id")
        day = _require_utc_day(prev_utc_day)
        if not is_strict_int(prev_writer_epoch) or prev_writer_epoch < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid prev_writer_epoch")
        with self._immediate() as db:
            cur = db.execute(
                "UPDATE skill_review_invocations SET utc_day = ?, writer_epoch = ? "
                "WHERE invocation_id = ? AND state = 'reserved' AND spawned = 0 AND cost_usd = 'unknown'",
                (day, prev_writer_epoch, invocation_id),
            )
            return cur.rowcount == 1

    def read_skill_review_invocation_id(self, job_id: str, attempt: int | None = None) -> str | None:
        """Look up latest ``skill_review_invocations.invocation_id`` for ``job_id`` (optionally scoped by attempt)."""
        require_opaque_id(job_id, label="job_id")
        if attempt is not None and (not is_strict_int(attempt) or attempt < 1):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid attempt")
        self._check()
        if self._schema_version < 11:
            return None
        db = self._db
        if attempt is None:
            row = db.execute(
                "SELECT invocation_id FROM skill_review_invocations "
                "WHERE job_id = ? ORDER BY attempt DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT invocation_id FROM skill_review_invocations "
                "WHERE job_id = ? AND attempt = ? LIMIT 1",
                (job_id, attempt),
            ).fetchone()
        return None if row is None else str(row[0])

    def read_skill_review_invocation(
        self, job_id: str, attempt: int
    ) -> SkillReviewInvocationRecord | None:
        """Look up full ``skill_review_invocations`` record for ``(job_id, attempt)``."""
        require_opaque_id(job_id, label="job_id")
        if not is_strict_int(attempt) or attempt < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid attempt")
        self._check()
        if self._schema_version < 11:
            return None
        row = self._db.execute(
            f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE job_id = ? AND attempt = ?",
            (job_id, attempt),
        ).fetchone()
        return None if row is None else _decode_invocation(tuple(row))

    def list_skill_review_invocation_attempts(
        self, job_id: str
    ) -> tuple[SkillReviewInvocationRecord, ...]:
        """List all ``skill_review_invocations`` rows for ``job_id`` ordered by ``attempt``."""
        require_opaque_id(job_id, label="job_id")
        self._check()
        if self._schema_version < 11:
            return ()
        rows = self._db.execute(
            f"SELECT {_INV_COLS} FROM skill_review_invocations WHERE job_id = ? ORDER BY attempt ASC",
            (job_id,),
        ).fetchall()
        return tuple(_decode_invocation(tuple(r)) for r in rows)

    def recover_stale_skill_review_invocations(self, writer_epoch: int, now: datetime) -> int:
        """Move pre-crash ``reserved`` review invocations from older epochs to ``outcome_unknown`` (counted=1)."""
        self._require_v11_review_tables()
        if not is_strict_int(writer_epoch) or writer_epoch < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid writer_epoch")
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            cur = db.execute(
                "UPDATE skill_review_invocations "
                "SET state = 'outcome_unknown', counted = 1, cost_usd = 'unknown', "
                "settled_at = COALESCE(settled_at, ?) "
                "WHERE state = 'reserved' AND writer_epoch < ?",
                (stamp, writer_epoch),
            )
            return int(cur.rowcount)

    def unlock_skill_review_accounting_lock(
        self, *, owner_id: str, repo_id: str, utc_day: str, actor: str
    ) -> None:
        """Unlock post-restore ``skill_review_accounting_locks`` keeping carried-forward counts intact."""
        self._require_v11_review_tables()
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        day = _require_utc_day(utc_day)
        if not isinstance(actor, str) or not actor.strip():
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid actor")
        stamp = utc_timestamp(self._now())
        with self._immediate() as db:
            db.execute(
                "UPDATE skill_review_accounting_locks "
                "SET lock_state = 'unlocked', unlocked_at = ?, unlocked_by = ? "
                "WHERE owner_id = ? AND repo_id = ? AND utc_day = ?",
                (stamp, actor.strip(), owner_id, repo_id, day),
            )


__all__ = [
    "DEFAULT_MAX_SKILL_REVIEWS_PER_DAY",
    "PolicySkillReviewMixin",
    "SkillReviewInvocationRecord",
    "SkillReviewPolicyRestoreStageHook",
    "SkillReviewQuotaStatus",
    "apply_policy_v11",
    "with_default_policy_restore_hooks",
]
