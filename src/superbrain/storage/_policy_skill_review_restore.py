"""Policy ``v11`` SP4 restore stage hooks & helper constants."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from superbrain.core.errors import BrainError
from superbrain.storage._policy_restore import PolicyRestoreStageHook
from superbrain.storage._policy_sessions import SessionPolicyRestoreStageHook
from superbrain.storage._policy_skills import SkillPolicyRestoreStageHook
from superbrain.storage.backup import BackupManifest
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.sqlite import open_readonly

_INV_COLS = (
    "invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day, "
    "writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at"
)


def _table_set(db: sqlite3.Connection) -> set[str]:
    return {str(r[0]) for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}


def _lock_scope_in_db(
    db: sqlite3.Connection,
    *,
    owner_id: str,
    repo_id: str,
    utc_day: str,
    reason: str,
    restore_epoch: int,
    stamp: str,
) -> None:
    db.execute(
        "INSERT INTO skill_review_accounting_locks "
        "(owner_id, repo_id, utc_day, lock_state, reason, restore_epoch, locked_at, unlocked_at, unlocked_by) "
        "VALUES (?, ?, ?, 'locked', ?, ?, ?, NULL, NULL) "
        "ON CONFLICT (owner_id, repo_id, utc_day) DO UPDATE SET "
        "lock_state = 'locked', reason = excluded.reason, restore_epoch = excluded.restore_epoch, "
        "locked_at = excluded.locked_at, unlocked_at = NULL, unlocked_by = NULL",
        (owner_id, repo_id, utc_day, reason, restore_epoch, stamp),
    )


def _lock_staged_scopes(
    staged_policy_db: sqlite3.Connection,
    staged_tables: set[str],
    *,
    today_utc: str,
    reason: str,
    stamp: str,
) -> None:
    scopes_to_lock: set[tuple[str, str, str]] = set()
    for o_id, r_id, day in staged_policy_db.execute(
        "SELECT DISTINCT owner_id, repo_id, utc_day FROM skill_review_invocations"
    ).fetchall():
        scopes_to_lock.add((str(o_id), str(r_id), str(day)))
    if "skill_review_quota_configs" in staged_tables:
        for o_id, r_id in staged_policy_db.execute(
            "SELECT owner_id, repo_id FROM skill_review_quota_configs"
        ).fetchall():
            scopes_to_lock.add((str(o_id), str(r_id), today_utc))
    for o_id, r_id, day in sorted(scopes_to_lock):
        _lock_scope_in_db(
            staged_policy_db,
            owner_id=o_id,
            repo_id=r_id,
            utc_day=day,
            reason=reason,
            restore_epoch=0,
            stamp=stamp,
        )


class SkillReviewPolicyRestoreStageHook:
    """Carry forward ``skill_review_invocations`` / locks & enforce fail-closed lock on divergent restore."""

    def on_stage_policy(
        self,
        live_policy_db: Path | None,
        staged_policy_db: sqlite3.Connection,
        *,
        manifest: BackupManifest,
        now: datetime,
        trust_generation: int,
    ) -> None:
        _ = manifest, trust_generation
        staged_tables = _table_set(staged_policy_db)
        if "skill_promotion_grants" in staged_tables:
            staged_policy_db.execute(
                "UPDATE skill_promotion_grants SET status = 'invalidated_by_restore', ended_at = ? "
                "WHERE status = 'open'",
                (utc_timestamp(now),),
            )
        if not {"skill_review_invocations", "skill_review_accounting_locks"} <= staged_tables:
            return
        stamp = utc_timestamp(now)
        today_utc = now.astimezone(UTC).strftime("%Y-%m-%d")

        # Mark any reserved invocation in restored snapshot as outcome_unknown (unknown crash point)
        staged_policy_db.execute(
            "UPDATE skill_review_invocations "
            "SET state = 'outcome_unknown', counted = 1, cost_usd = 'unknown', settled_at = COALESCE(settled_at, ?) "
            "WHERE state = 'reserved'",
            (stamp,),
        )

        if live_policy_db is None or not os.path.lexists(live_policy_db):
            _lock_staged_scopes(
                staged_policy_db, staged_tables, today_utc=today_utc, reason="policy_restore_live_missing", stamp=stamp
            )
            return

        live_db: sqlite3.Connection | None = None
        scopes_to_lock: set[tuple[str, str, str]] = set()
        try:
            live_db = open_readonly(live_policy_db)
            live_tables = _table_set(live_db)
            staged_invs = {
                str(r[0]): tuple(r)
                for r in staged_policy_db.execute(f"SELECT {_INV_COLS} FROM skill_review_invocations").fetchall()
            }
            if "skill_review_invocations" in live_tables:
                for lrow in live_db.execute(f"SELECT {_INV_COLS} FROM skill_review_invocations").fetchall():
                    inv_id = str(lrow[0])
                    eff_state = "outcome_unknown" if str(lrow[8]) == "reserved" else str(lrow[8])
                    eff_counted = (
                        1 if (eff_state == "outcome_unknown" or int(str(lrow[10])) == 1) else int(str(lrow[9]))
                    )
                    eff_settled = (
                        lrow[13] if lrow[13] is not None else (stamp if eff_state == "outcome_unknown" else None)
                    )
                    merged = (
                        inv_id,
                        str(lrow[1]),
                        int(str(lrow[2])),
                        str(lrow[3]),
                        str(lrow[4]),
                        str(lrow[5]),
                        str(lrow[6]),
                        int(str(lrow[7])),
                        eff_state,
                        eff_counted,
                        int(str(lrow[10])),
                        str(lrow[11]),
                        str(lrow[12]),
                        eff_settled,
                    )
                    s_existing = staged_invs.get(inv_id)
                    if s_existing is None or s_existing != merged:
                        scopes_to_lock.add((str(lrow[4]), str(lrow[5]), str(lrow[6])))
                    staged_policy_db.execute(
                        f"INSERT INTO skill_review_invocations ({_INV_COLS}) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT (invocation_id) DO UPDATE SET "
                        "state = CASE WHEN skill_review_invocations.state = 'settled' AND excluded.state = 'reserved' "
                        "THEN skill_review_invocations.state ELSE excluded.state END, "
                        "counted = MAX(skill_review_invocations.counted, excluded.counted), "
                        "spawned = MAX(skill_review_invocations.spawned, excluded.spawned), "
                        "cost_usd = CASE WHEN skill_review_invocations.cost_usd = 'unknown' THEN excluded.cost_usd "
                        "ELSE skill_review_invocations.cost_usd END, "
                        "settled_at = COALESCE(skill_review_invocations.settled_at, excluded.settled_at)",
                        merged,
                    )

            if "skill_review_accounting_locks" in live_tables:
                for lck in live_db.execute(
                    "SELECT owner_id, repo_id, utc_day, lock_state, reason, restore_epoch, locked_at, "
                    "unlocked_at, unlocked_by FROM skill_review_accounting_locks"
                ).fetchall():
                    if str(lck[3]) == "locked":
                        scopes_to_lock.add((str(lck[0]), str(lck[1]), str(lck[2])))

            for o_id, r_id, day in sorted(scopes_to_lock):
                _lock_scope_in_db(
                    staged_policy_db,
                    owner_id=o_id,
                    repo_id=r_id,
                    utc_day=day,
                    reason="policy_restore_reconcile",
                    restore_epoch=0,
                    stamp=stamp,
                )
        except (BrainError, sqlite3.DatabaseError):
            _lock_staged_scopes(
                staged_policy_db, staged_tables, today_utc=today_utc, reason="policy_restore_live_corrupt", stamp=stamp
            )
        finally:
            if live_db is not None:
                live_db.close()


def with_default_policy_restore_hooks(
    target: int,
    *,
    live_carry_forward: bool,
    allow_corrupt_live: bool,
    stage_hooks: Sequence[PolicyRestoreStageHook],
) -> tuple[PolicyRestoreStageHook, ...]:
    """Attach default session, SP3 skill, and SP4 review policy restore stage hooks for ``target``."""
    hooks: list[PolicyRestoreStageHook] = []
    if (
        target >= 5
        and live_carry_forward
        and not allow_corrupt_live
        and not any(isinstance(h, SessionPolicyRestoreStageHook) for h in stage_hooks)
    ):
        hooks.append(SessionPolicyRestoreStageHook())
    hooks.extend(stage_hooks)
    if target >= 9 and not any(isinstance(h, SkillPolicyRestoreStageHook) for h in hooks):
        hooks.append(SkillPolicyRestoreStageHook())
    if target >= 11 and not any(isinstance(h, SkillReviewPolicyRestoreStageHook) for h in hooks):
        hooks.append(SkillReviewPolicyRestoreStageHook())
    return tuple(hooks)


__all__ = [
    "_INV_COLS",
    "_table_set",
    "SkillReviewPolicyRestoreStageHook",
    "with_default_policy_restore_hooks",
]
