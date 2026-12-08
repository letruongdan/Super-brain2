"""Policy ``v11`` SP4-1 daily review quota/accounting locks, SP4-4 promotion grants, & restore stage hook."""

from __future__ import annotations

import sqlite3
from contextlib import AbstractContextManager
from datetime import datetime

from superbrain.core._kernel_base import is_strict_int, require_opaque_id
from superbrain.core._kernel_jobs import require_decimal
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports._skill_review_store import (
    NewRecipientApprovalRecord,
    SkillReviewInvocationRecord,
    SkillReviewQuotaStatus,
)
from superbrain.ports.continuity import RecipientProfile
from superbrain.storage._policy_skill_review_restore import (
    SkillReviewPolicyRestoreStageHook,
    with_default_policy_restore_hooks,
)
from superbrain.storage._policy_skill_review_schema import (
    _INV_COLS,
    _RESTORE_CONFLICTS_TABLE,
    DEFAULT_MAX_SKILL_REVIEWS_PER_DAY,
    _ensure_recipient_approvals_table,
    _ensure_rollover_cols,
    _inv_select_cols,
    _table_set,
    apply_policy_v11,
    is_nonzero_decimal_cost,
    require_utc_day,
)
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import utc_timestamp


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
        pending_rollover_utc_day=None if (len(row) <= 14 or row[14] is None) else str(row[14]),
        pending_rollover_writer_epoch=None if (len(row) <= 15 or row[15] is None) else int(str(row[15])),
    )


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
        day = require_utc_day(utc_day)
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
        day = require_utc_day(utc_day)
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            _ensure_rollover_cols(db)
            cols = _inv_select_cols(db)
            existing = db.execute(
                f"SELECT {cols} FROM skill_review_invocations WHERE job_id = ? AND attempt = ?",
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
                    "UPDATE skill_review_invocations "
                    "SET utc_day = ?, writer_epoch = ?, "
                    "pending_rollover_utc_day = COALESCE(pending_rollover_utc_day, ?), "
                    "pending_rollover_writer_epoch = COALESCE(pending_rollover_writer_epoch, ?) "
                    "WHERE invocation_id = ?",
                    (day, writer_epoch, rec.utc_day, rec.writer_epoch, rec.invocation_id),
                )
                moved = db.execute(
                    f"SELECT {cols} FROM skill_review_invocations WHERE invocation_id = ?",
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
            _ensure_rollover_cols(db)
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
                if (eff_spawned or eff_unknown or was_committed_count or is_nonzero_decimal_cost(eff_cost))
                else (prev.counted and counted)
            )
            eff_state = "outcome_unknown" if eff_unknown else "settled"
            db.execute(
                "UPDATE skill_review_invocations "
                "SET state = ?, counted = ?, spawned = ?, cost_usd = ?, settled_at = COALESCE(settled_at, ?), "
                "pending_rollover_utc_day = NULL, pending_rollover_writer_epoch = NULL "
                "WHERE invocation_id = ?",
                (eff_state, 1 if eff_counted else 0, 1 if eff_spawned else 0, eff_cost, stamp, invocation_id),
            )
            updated = db.execute(
                f"SELECT {_inv_select_cols(db)} FROM skill_review_invocations WHERE invocation_id = ?",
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
        day = require_utc_day(prev_utc_day)
        if not is_strict_int(prev_writer_epoch) or prev_writer_epoch < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid prev_writer_epoch")
        with self._immediate() as db:
            _ensure_rollover_cols(db)
            cur = db.execute(
                "UPDATE skill_review_invocations SET utc_day = COALESCE(pending_rollover_utc_day, ?), "
                "writer_epoch = COALESCE(pending_rollover_writer_epoch, ?), "
                "pending_rollover_utc_day = NULL, pending_rollover_writer_epoch = NULL "
                "WHERE invocation_id = ? AND state = 'reserved' AND spawned = 0 AND cost_usd = 'unknown'",
                (day, prev_writer_epoch, invocation_id),
            )
            return cur.rowcount == 1

    def confirm_skill_review_rollover(self, *, invocation_id: str) -> bool:
        """Clear pending rollover origin once ``store.db`` ``ProviderInvocation`` reservation has committed."""
        self._require_v11_review_tables()
        require_opaque_id(invocation_id, label="invocation_id")
        with self._immediate() as db:
            _ensure_rollover_cols(db)
            cur = db.execute(
                "UPDATE skill_review_invocations SET pending_rollover_utc_day = NULL, "
                "pending_rollover_writer_epoch = NULL WHERE invocation_id = ? AND pending_rollover_utc_day IS NOT NULL",
                (invocation_id,),
            )
            return cur.rowcount == 1

    def list_pending_rollover_invocations(self) -> tuple[SkillReviewInvocationRecord, ...]:
        """List all ``skill_review_invocations`` rows currently holding an unconfirmed UTC rollover."""
        self._check()
        if self._schema_version < 11:
            return ()
        cols = _inv_select_cols(self._db)
        if "pending_rollover_utc_day" not in cols:
            return ()
        rows = self._db.execute(
            f"SELECT {cols} FROM skill_review_invocations WHERE pending_rollover_utc_day IS NOT NULL"
        ).fetchall()
        return tuple(_decode_invocation(tuple(r)) for r in rows)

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
            f"SELECT {_inv_select_cols(self._db)} FROM skill_review_invocations WHERE job_id = ? AND attempt = ?",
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
            f"SELECT {_inv_select_cols(self._db)} FROM skill_review_invocations WHERE job_id = ? ORDER BY attempt ASC",
            (job_id,),
        ).fetchall()
        return tuple(_decode_invocation(tuple(r)) for r in rows)

    def recover_stale_skill_review_invocations(self, writer_epoch: int, now: datetime) -> int:
        """Restore unbacked ``attempt=1`` rollovers and convert stale ``reserved`` epochs to ``outcome_unknown``."""
        self._require_v11_review_tables()
        if not is_strict_int(writer_epoch) or writer_epoch < 1:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid writer_epoch")
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            _ensure_rollover_cols(db)
            if "accounting_invocations" in _table_set(db):
                db.execute(
                    "UPDATE skill_review_invocations "
                    "SET utc_day = pending_rollover_utc_day, writer_epoch = pending_rollover_writer_epoch, "
                    "pending_rollover_utc_day = NULL, pending_rollover_writer_epoch = NULL "
                    "WHERE state = 'reserved' AND attempt = 1 AND writer_epoch < ? "
                    "AND pending_rollover_utc_day IS NOT NULL "
                    "AND NOT EXISTS ("
                    "SELECT 1 FROM accounting_invocations AS a WHERE a.job_id = skill_review_invocations.job_id)",
                    (writer_epoch,),
                )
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
        day = require_utc_day(utc_day)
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

    def set_skill_review_recipient_approval(
        self,
        *,
        approval_id: str,
        owner_id: str,
        repo_id: str,
        target_profile: RecipientProfile,
        approved: bool = True,
        revoked: bool = False,
        expires_at: datetime | None = None,
        now: datetime,
    ) -> None:
        """Persist or update an explicit SP4-2 new-recipient approval row in ``policy.db``."""
        self._require_v11_review_tables()
        require_opaque_id(approval_id, label="approval_id")
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        if not isinstance(target_profile, RecipientProfile) or not target_profile.is_complete:
            raise BrainError(ErrorCode.INVALID_INPUT, "target_profile must be a complete RecipientProfile")
        exp_text = None if expires_at is None else utc_timestamp(expires_at)
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            _ensure_recipient_approvals_table(db)
            existing = db.execute(
                "SELECT revoked FROM skill_review_recipient_approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            if existing is not None and int(str(existing[0])) == 1 and not revoked:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot unrevoke recipient approval")
            db.execute(
                "INSERT INTO skill_review_recipient_approvals ("
                "approval_id, owner_id, repo_id, harness_id, provider_endpoint_digest, "
                "model_config_digest, account_digest, approved, revoked, expires_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (approval_id) DO UPDATE SET "
                "owner_id = excluded.owner_id, repo_id = excluded.repo_id, "
                "harness_id = excluded.harness_id, "
                "provider_endpoint_digest = excluded.provider_endpoint_digest, "
                "model_config_digest = excluded.model_config_digest, "
                "account_digest = excluded.account_digest, "
                "approved = excluded.approved, revoked = excluded.revoked, "
                "expires_at = excluded.expires_at, updated_at = excluded.updated_at",
                (
                    approval_id, owner_id, repo_id, target_profile.harness_id,
                    target_profile.provider_endpoint_digest, target_profile.model_config_digest,
                    target_profile.account_digest, 1 if approved else 0, 1 if revoked else 0,
                    exp_text, stamp,
                ),
            )

    def revoke_skill_review_recipient_approval(
        self, *, approval_id: str, owner_id: str, repo_id: str, now: datetime
    ) -> bool:
        """Revoke an existing new-recipient approval row in ``policy.db``."""
        self._require_v11_review_tables()
        require_opaque_id(approval_id, label="approval_id")
        require_opaque_id(owner_id, label="owner_id")
        require_opaque_id(repo_id, label="repo_id")
        stamp = utc_timestamp(now)
        with self._immediate() as db:
            if "skill_review_recipient_approvals" not in _table_set(db):
                return False
            cur = db.execute(
                "UPDATE skill_review_recipient_approvals SET revoked = 1, updated_at = ? "
                "WHERE approval_id = ? AND owner_id = ? AND repo_id = ?",
                (stamp, approval_id, owner_id, repo_id),
            )
            return cur.rowcount > 0

    def find_skill_review_recipient_approval(
        self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
    ) -> NewRecipientApprovalRecord | None:
        """Read matching approved (non-revoked prioritized, latest updated) recipient approval row."""
        self._require_v11_review_tables()
        if not target_profile.is_complete or "skill_review_recipient_approvals" not in _table_set(self._db):
            return None
        row = self._db.execute(
            "SELECT approval_id, owner_id, repo_id, harness_id, provider_endpoint_digest, "
            "model_config_digest, account_digest, approved, revoked, expires_at "
            "FROM skill_review_recipient_approvals "
            "WHERE owner_id = ? AND repo_id = ? AND harness_id = ? AND provider_endpoint_digest = ? "
            "AND model_config_digest = ? AND account_digest = ? "
            "AND approved = 1 AND revoked = 0 ORDER BY updated_at DESC LIMIT 1",
            (
                owner_id, repo_id, target_profile.harness_id,
                target_profile.provider_endpoint_digest,
                target_profile.model_config_digest,
                target_profile.account_digest,
            ),
        ).fetchone()
        if row is None:
            return None
        return NewRecipientApprovalRecord(
            approval_id=str(row[0]),
            owner_id=str(row[1]),
            repo_id=str(row[2]),
            target_profile=RecipientProfile(
                harness_id=str(row[3]),
                provider_endpoint_digest=str(row[4]),
                model_config_digest=str(row[5]),
                account_digest=str(row[6]),
            ),
            approved=int(str(row[7])) == 1,
            revoked=int(str(row[8])) == 1,
            expires_at=None if row[9] is None else str(row[9]),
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
