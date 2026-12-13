"""Policy ``v11`` SP4 restore stage hooks & helper constants."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.storage._policy_restore import PolicyRestoreStageHook
from superbrain.storage._policy_sessions import SessionPolicyRestoreStageHook
from superbrain.storage._policy_skill_review_schema import (
    _CONFLICT_COLS,
    _INV_COLS,
    _RESTORE_CONFLICTS_TABLE,
    _ensure_recipient_approvals_table,
    _ensure_restore_conflicts_table,
    _ensure_rollover_cols,
    _table_set,
    carry_forward_recipient_approvals,
    revoke_all_staged_recipient_approvals,
)
from superbrain.storage._policy_skills import SkillPolicyRestoreStageHook
from superbrain.storage.backup import BackupManifest
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.sqlite import open_readonly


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


def _add_configured_quota_scopes(
    db: sqlite3.Connection, tables: set[str], scopes: set[tuple[str, str, str]], today_utc: str
) -> None:
    if "skill_review_quota_configs" in tables:
        for o_id, r_id in db.execute("SELECT owner_id, repo_id FROM skill_review_quota_configs").fetchall():
            scopes.add((str(o_id), str(r_id), today_utc))


def _lock_staged_scopes(
    staged_policy_db: sqlite3.Connection,
    staged_tables: set[str],
    *,
    today_utc: str,
    reason: str,
    restore_epoch: int,
    stamp: str,
) -> None:
    scopes_to_lock: set[tuple[str, str, str]] = set()
    for o_id, r_id, day in staged_policy_db.execute(
        "SELECT DISTINCT owner_id, repo_id, utc_day FROM skill_review_invocations"
    ).fetchall():
        scopes_to_lock.add((str(o_id), str(r_id), str(day)))
    _add_configured_quota_scopes(staged_policy_db, staged_tables, scopes_to_lock, today_utc)
    if _RESTORE_CONFLICTS_TABLE in staged_tables:
        for o_id, r_id, day in staged_policy_db.execute(
            f"SELECT DISTINCT owner_id, repo_id, utc_day FROM {_RESTORE_CONFLICTS_TABLE}"
        ).fetchall():
            scopes_to_lock.add((str(o_id), str(r_id), str(day)))
    for o_id, r_id, day in sorted(scopes_to_lock):
        _lock_scope_in_db(
            staged_policy_db,
            owner_id=o_id,
            repo_id=r_id,
            utc_day=day,
            reason=reason,
            restore_epoch=restore_epoch,
            stamp=stamp,
        )


def _canonical_conflict_id(
    *,
    orig_invocation_id: str,
    job_id: str,
    attempt: int,
    task_id: str,
    owner_id: str,
    repo_id: str,
    utc_day: str,
) -> str:
    return digest_bytes(
        canonical_json(
            {
                "orig_invocation_id": orig_invocation_id,
                "job_id": job_id,
                "attempt": attempt,
                "task_id": task_id,
                "owner_id": owner_id,
                "repo_id": repo_id,
                "utc_day": utc_day,
            }
        )
    )


def _merge_conflict_evidence(
    existing: tuple[object, ...],
    *,
    state: str,
    counted: int,
    spawned: int,
    cost_usd: str,
    writer_epoch: int,
    settled_at: object,
) -> tuple[int, str, int, int, str, object]:
    """Compute monotonic merged ``(writer_epoch, state, counted, spawned, cost_usd, settled_at)``."""
    c_state, c_cnt, c_sp, c_cost, c_ep, c_set = (
        str(existing[0]),
        int(str(existing[1])),
        int(str(existing[2])),
        str(existing[3]),
        int(str(existing[4])),
        existing[5],
    )
    m_sp = max(c_sp, spawned)
    if c_state == "settled" and c_cost != "unknown":
        if state == "settled" and cost_usd != "unknown" and writer_epoch > c_ep:
            m_state, m_cost = "settled", cost_usd
            m_set = settled_at if settled_at is not None else c_set
        else:
            m_state, m_cost = "settled", c_cost
            m_set = c_set if c_set is not None else settled_at
    elif state == "settled" and cost_usd != "unknown":
        m_state, m_cost = "settled", cost_usd
        m_set = settled_at if settled_at is not None else c_set
    elif c_state == "outcome_unknown" or state == "outcome_unknown":
        m_state = "outcome_unknown"
        if c_state == "outcome_unknown" and c_cost != "unknown":
            if state == "outcome_unknown" and cost_usd != "unknown" and writer_epoch > c_ep:
                m_cost = cost_usd
                m_set = settled_at if settled_at is not None else c_set
            else:
                m_cost = c_cost
                m_set = c_set if c_set is not None else settled_at
        elif state == "outcome_unknown" and cost_usd != "unknown":
            m_cost = cost_usd
            m_set = settled_at if settled_at is not None else c_set
        else:
            m_cost = c_cost if c_cost != "unknown" else cost_usd
            m_set = c_set if c_set is not None else settled_at
    elif c_state == "settled" or state == "settled":
        m_state = "settled"
        m_cost = c_cost if c_cost != "unknown" else cost_usd
        m_set = (
            (c_set if c_set is not None else settled_at)
            if c_state == "settled"
            else (settled_at if settled_at is not None else c_set)
        )
    else:
        m_state = c_state
        m_cost = c_cost if c_cost != "unknown" else cost_usd
        m_set = c_set if c_set is not None else settled_at
    m_cnt = 1 if (m_state == "outcome_unknown" or m_sp == 1 or m_cost != "unknown") else max(c_cnt, counted)
    m_ep = max(c_ep, writer_epoch)
    return m_ep, m_state, m_cnt, m_sp, m_cost, m_set


def _upsert_conflict_row(
    staged_policy_db: sqlite3.Connection,
    *,
    orig_invocation_id: str,
    job_id: str,
    attempt: int,
    task_id: str,
    owner_id: str,
    repo_id: str,
    utc_day: str,
    writer_epoch: int,
    state: str,
    counted: int,
    spawned: int,
    cost_usd: str,
    reserved_at: str,
    settled_at: object,
    conflict_reason: str,
) -> bool:
    """Merge stronger evidence into an equivalent 7-tuple canonical row, or upsert conflict cleanly.

    Returns True iff merged into a canonical ``skill_review_invocations`` row.
    """
    canon = staged_policy_db.execute(
        "SELECT state, counted, spawned, cost_usd, writer_epoch, settled_at FROM skill_review_invocations "
        "WHERE invocation_id = ? AND job_id = ? AND attempt = ? "
        "AND task_id = ? AND owner_id = ? AND repo_id = ? AND utc_day = ?",
        (orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day),
    ).fetchone()
    if canon is not None:
        merged = _merge_conflict_evidence(
            tuple(canon),
            state=state,
            counted=counted,
            spawned=spawned,
            cost_usd=cost_usd,
            writer_epoch=writer_epoch,
            settled_at=settled_at,
        )
        staged_policy_db.execute(
            "UPDATE skill_review_invocations SET writer_epoch = ?, state = ?, counted = ?, "
            "spawned = ?, cost_usd = ?, settled_at = ? WHERE invocation_id = ?",
            (*merged, orig_invocation_id),
        )
        return True

    cid = _canonical_conflict_id(
        orig_invocation_id=orig_invocation_id,
        job_id=job_id,
        attempt=attempt,
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        utc_day=utc_day,
    )
    existing_conflict = staged_policy_db.execute(
        f"SELECT state, counted, spawned, cost_usd, writer_epoch, settled_at "
        f"FROM {_RESTORE_CONFLICTS_TABLE} WHERE conflict_id = ?",
        (cid,),
    ).fetchone()
    if existing_conflict is not None:
        merged = _merge_conflict_evidence(
            tuple(existing_conflict),
            state=state,
            counted=counted,
            spawned=spawned,
            cost_usd=cost_usd,
            writer_epoch=writer_epoch,
            settled_at=settled_at,
        )
        staged_policy_db.execute(
            f"UPDATE {_RESTORE_CONFLICTS_TABLE} SET writer_epoch = ?, state = ?, counted = ?, "
            "spawned = ?, cost_usd = ?, settled_at = ? WHERE conflict_id = ?",
            (*merged, cid),
        )
        return False

    staged_policy_db.execute(
        f"INSERT INTO {_RESTORE_CONFLICTS_TABLE} ({_CONFLICT_COLS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            cid, orig_invocation_id, job_id, attempt, task_id, owner_id, repo_id, utc_day,
            writer_epoch, state, counted, spawned, cost_usd, reserved_at, settled_at, conflict_reason,
        ),
    )
    return False


def _replay_conflict_rows(
    staged_policy_db: sqlite3.Connection,
    rows: list[tuple[object, ...]],
    scopes_to_lock: set[tuple[str, str, str]],
) -> None:
    for crow in rows:
        _upsert_conflict_row(
            staged_policy_db,
            orig_invocation_id=str(crow[1]),
            job_id=str(crow[2]),
            attempt=int(str(crow[3])),
            task_id=str(crow[4]),
            owner_id=str(crow[5]),
            repo_id=str(crow[6]),
            utc_day=str(crow[7]),
            writer_epoch=int(str(crow[8])),
            state=str(crow[9]),
            counted=int(str(crow[10])),
            spawned=int(str(crow[11])),
            cost_usd=str(crow[12]),
            reserved_at=str(crow[13]),
            settled_at=crow[14],
            conflict_reason=str(crow[15]),
        )
        scopes_to_lock.add((str(crow[5]), str(crow[6]), str(crow[7])))


def _merge_live_invocation_row(
    staged_policy_db: sqlite3.Connection,
    lrow: tuple[object, ...],
    *,
    staged_by_id: dict[str, tuple[object, ...]],
    staged_by_key: dict[tuple[str, int], tuple[object, ...]],
    staged_reserved_ids: set[str],
    matched_staged_ids: set[str],
    scopes_to_lock: set[tuple[str, str, str]],
    stamp: str,
) -> None:
    inv_id = str(lrow[0])
    job_id = str(lrow[1])
    attempt = int(str(lrow[2]))
    task_id = str(lrow[3])
    owner_id, repo_id, utc_day = str(lrow[4]), str(lrow[5]), str(lrow[6])
    live_was_reserved = str(lrow[8]) == "reserved"
    eff_state = "outcome_unknown" if live_was_reserved else str(lrow[8])
    eff_spawned = int(str(lrow[10]))
    eff_counted = 1 if (eff_state == "outcome_unknown" or eff_spawned == 1) else int(str(lrow[9]))
    eff_cost = str(lrow[11])
    eff_settled = lrow[13] if lrow[13] is not None else (stamp if eff_state == "outcome_unknown" else None)
    merged: tuple[object, ...] = (
        inv_id, job_id, attempt, task_id, owner_id, repo_id, utc_day,
        int(str(lrow[7])), eff_state, eff_counted, eff_spawned, eff_cost, str(lrow[12]), eff_settled,
    )
    key_match = staged_by_key.get((job_id, attempt))
    same_identity_entity = (
        key_match is not None
        and str(key_match[0]) == inv_id
        and (str(key_match[4]), str(key_match[5]), str(key_match[3])) == (owner_id, repo_id, task_id)
    )
    valid_rollover_merge = (
        same_identity_entity
        and key_match is not None
        and str(key_match[6]) != utc_day
        and str(key_match[0]) in staged_reserved_ids
        and int(str(key_match[10])) == 0
        and str(key_match[11]) == "unknown"
    )
    if key_match is not None and (str(key_match[6]) == utc_day and same_identity_entity or valid_rollover_merge):
        ex_id = str(key_match[0])
        old_day = str(key_match[6])
        matched_staged_ids.add(ex_id)
        ex_state = str(key_match[8])
        ex_settled = key_match[13]
        next_state = (
            ex_state
            if (ex_state == "settled" and live_was_reserved)
            else ("outcome_unknown" if (eff_state == "outcome_unknown" or ex_state == "outcome_unknown") else eff_state)
        )
        next_spawned = max(int(str(key_match[10])), eff_spawned)
        next_counted = (
            1
            if next_state == "outcome_unknown"
            else max(int(str(key_match[9])), eff_counted, next_spawned)
        )
        # Concrete live cost takes precedence over stale snapshot cost
        next_cost = eff_cost if eff_cost != "unknown" else str(key_match[11])
        next_epoch = max(int(str(key_match[7])), int(str(lrow[7])))
        next_settled = ex_settled if ex_settled is not None else eff_settled
        if (
            live_was_reserved
            or valid_rollover_merge
            or key_match != merged
            or next_cost != str(key_match[11])
        ):
            scopes_to_lock.add((owner_id, repo_id, utc_day))
            if old_day != utc_day:
                scopes_to_lock.add((owner_id, repo_id, old_day))
        updated_row: tuple[object, ...] = (
            ex_id, job_id, attempt, task_id, owner_id, repo_id, utc_day,
            next_epoch, next_state, next_counted, next_spawned, next_cost, str(key_match[12]), next_settled,
        )
        staged_by_id[ex_id] = updated_row
        staged_by_key[(job_id, attempt)] = updated_row
        staged_policy_db.execute(
            "UPDATE skill_review_invocations SET utc_day = ?, writer_epoch = ?, state = ?, counted = ?, "
            "spawned = ?, cost_usd = ?, settled_at = ? WHERE invocation_id = ?",
            (utc_day, next_epoch, next_state, next_counted, next_spawned, next_cost, next_settled, ex_id),
        )
        return

    id_match = staged_by_id.get(inv_id)
    if key_match is None and id_match is None:
        # Clean live-only row: preserve exact original (invocation_id, job_id, attempt) and original scope!
        scopes_to_lock.add((owner_id, repo_id, utc_day))
        carry_row: tuple[object, ...] = (
            inv_id, job_id, attempt, task_id, owner_id, repo_id, utc_day,
            int(str(lrow[7])), eff_state, eff_counted, eff_spawned, eff_cost, str(lrow[12]), eff_settled,
        )
        staged_policy_db.execute(
            f"INSERT INTO skill_review_invocations ({_INV_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            carry_row,
        )
        staged_by_id[inv_id] = carry_row
        staged_by_key[(job_id, attempt)] = carry_row
        return

    # Collision across scopes or invocation_id/key mismatch: record deduplicated conflict & lock all involved scopes!
    scopes_to_lock.add((owner_id, repo_id, utc_day))
    if key_match is not None:
        scopes_to_lock.add((str(key_match[4]), str(key_match[5]), str(key_match[6])))
    if id_match is not None:
        scopes_to_lock.add((str(id_match[4]), str(id_match[5]), str(id_match[6])))
    reason = (
        "invocation_id_mismatch"
        if (key_match is not None and str(key_match[0]) != inv_id)
        else "key_or_id_collision"
    )
    _upsert_conflict_row(
        staged_policy_db,
        orig_invocation_id=inv_id,
        job_id=job_id,
        attempt=attempt,
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        utc_day=utc_day,
        writer_epoch=int(str(lrow[7])),
        state=eff_state,
        counted=eff_counted,
        spawned=eff_spawned,
        cost_usd=eff_cost,
        reserved_at=str(lrow[12]),
        settled_at=eff_settled,
        conflict_reason=reason,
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
        _ = manifest
        staged_tables = _table_set(staged_policy_db)
        if "skill_promotion_grants" in staged_tables:
            staged_policy_db.execute(
                "UPDATE skill_promotion_grants SET status = 'invalidated_by_restore', ended_at = ? "
                "WHERE status = 'open'",
                (utc_timestamp(now),),
            )
        if not {"skill_review_invocations", "skill_review_accounting_locks"} <= staged_tables:
            return
        _ensure_restore_conflicts_table(staged_policy_db)
        _ensure_recipient_approvals_table(staged_policy_db)
        _ensure_rollover_cols(staged_policy_db)
        staged_tables = _table_set(staged_policy_db)
        staged_conflicts = [
            tuple(r)
            for r in staged_policy_db.execute(
                f"SELECT {_CONFLICT_COLS} FROM {_RESTORE_CONFLICTS_TABLE}"
            ).fetchall()
        ]
        if staged_conflicts:
            staged_policy_db.execute(f"DELETE FROM {_RESTORE_CONFLICTS_TABLE}")
        stamp = utc_timestamp(now)
        today_utc = now.astimezone(UTC).strftime("%Y-%m-%d")
        lock_epoch = max(1, trust_generation)
        staged_reserved_rows = staged_policy_db.execute(
            "SELECT invocation_id, owner_id, repo_id, utc_day, pending_rollover_utc_day "
            "FROM skill_review_invocations WHERE state = 'reserved'"
        ).fetchall()
        staged_reserved_ids: set[str] = {str(r[0]) for r in staged_reserved_rows}
        staged_reserved_scopes: set[tuple[str, str, str]] = {
            (str(r[1]), str(r[2]), str(r[3])) for r in staged_reserved_rows
        }
        for r in staged_reserved_rows:
            if r[4] is not None:
                staged_reserved_scopes.add((str(r[1]), str(r[2]), str(r[4])))

        # Mark any reserved invocation in restored snapshot as outcome_unknown (unknown crash point)
        staged_policy_db.execute(
            "UPDATE skill_review_invocations "
            "SET state = 'outcome_unknown', counted = 1, cost_usd = 'unknown', settled_at = COALESCE(settled_at, ?), "
            "pending_rollover_utc_day = NULL, pending_rollover_writer_epoch = NULL "
            "WHERE state = 'reserved'",
            (stamp,),
        )

        if live_policy_db is None or not os.path.lexists(live_policy_db):
            revoke_all_staged_recipient_approvals(staged_policy_db, stamp=stamp)
            _replay_conflict_rows(staged_policy_db, staged_conflicts, set())
            _lock_staged_scopes(
                staged_policy_db, staged_tables, today_utc=today_utc,
                reason="policy_restore_live_missing", restore_epoch=lock_epoch, stamp=stamp,
            )
            return

        live_rows: list[tuple[object, ...]] | None = None
        live_tables: set[str] = set()
        live_conflicts: list[tuple[object, ...]] = []
        live_locks: list[tuple[object, ...]] = []
        live_db: sqlite3.Connection | None = None
        try:
            live_db = open_readonly(live_policy_db)
            live_tables = _table_set(live_db)
            live_rows = (
                [tuple(r) for r in live_db.execute(f"SELECT {_INV_COLS} FROM skill_review_invocations").fetchall()]
                if "skill_review_invocations" in live_tables
                else []
            )
            if _RESTORE_CONFLICTS_TABLE in live_tables:
                live_conflicts = [
                    tuple(r)
                    for r in live_db.execute(f"SELECT {_CONFLICT_COLS} FROM {_RESTORE_CONFLICTS_TABLE}").fetchall()
                ]
            if "skill_review_accounting_locks" in live_tables:
                live_locks = [
                    tuple(r)
                    for r in live_db.execute(
                        "SELECT owner_id, repo_id, utc_day, lock_state "
                        "FROM skill_review_accounting_locks WHERE lock_state = 'locked'"
                    ).fetchall()
                ]
            carry_forward_recipient_approvals(live_db, staged_policy_db, live_tables=live_tables, stamp=stamp)
        except (BrainError, sqlite3.DatabaseError):
            revoke_all_staged_recipient_approvals(staged_policy_db, stamp=stamp)
            _replay_conflict_rows(staged_policy_db, staged_conflicts, set())
            _lock_staged_scopes(
                staged_policy_db, staged_tables, today_utc=today_utc,
                reason="policy_restore_live_corrupt", restore_epoch=lock_epoch, stamp=stamp,
            )
            return
        finally:
            if live_db is not None:
                live_db.close()

        staged_all = [
            tuple(r) for r in staged_policy_db.execute(f"SELECT {_INV_COLS} FROM skill_review_invocations").fetchall()
        ]
        staged_by_id: dict[str, tuple[object, ...]] = {str(r[0]): r for r in staged_all}
        staged_by_key: dict[tuple[str, int], tuple[object, ...]] = {(str(r[1]), int(str(r[2]))): r for r in staged_all}
        matched_staged_ids: set[str] = set()
        scopes_to_lock: set[tuple[str, str, str]] = set(staged_reserved_scopes)
        for lrow in live_rows:
            _merge_live_invocation_row(
                staged_policy_db,
                lrow,
                staged_by_id=staged_by_id,
                staged_by_key=staged_by_key,
                staged_reserved_ids=staged_reserved_ids,
                matched_staged_ids=matched_staged_ids,
                scopes_to_lock=scopes_to_lock,
                stamp=stamp,
            )
        # Replay both pre-existing staged conflicts & live conflicts onto canonical SHA-256 keys,
        # merging equivalent 7-tuple conflicts with stronger evidence into skill_review_invocations.
        _replay_conflict_rows(staged_policy_db, staged_conflicts, scopes_to_lock)
        _replay_conflict_rows(staged_policy_db, live_conflicts, scopes_to_lock)
        # Lock scopes for any snapshot-only rows absent from live_db (history divergence)
        for srow in staged_all:
            if str(srow[0]) not in matched_staged_ids:
                scopes_to_lock.add((str(srow[4]), str(srow[5]), str(srow[6])))
        for lck in live_locks:
            scopes_to_lock.add((str(lck[0]), str(lck[1]), str(lck[2])))
        _add_configured_quota_scopes(staged_policy_db, staged_tables, scopes_to_lock, today_utc)
        for o_id, r_id, day in sorted(scopes_to_lock):
            _lock_scope_in_db(
                staged_policy_db,
                owner_id=o_id,
                repo_id=r_id,
                utc_day=day,
                reason="policy_restore_reconcile",
                restore_epoch=lock_epoch,
                stamp=stamp,
            )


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
    "SkillReviewPolicyRestoreStageHook",
    "with_default_policy_restore_hooks",
]
