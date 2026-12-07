"""Store ``v14`` restore stage hook: preserve review markers, history_unknown fences, & pre-queue cancellation."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.storage._restore_epoch import RestoreStageHook
from superbrain.storage._skill_restore import SkillRestoreStageHook, has_table
from superbrain.storage.errors import sqlite_error
from superbrain.storage.layout import DataRoot
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly

MARKER_COLS = (
    "task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
    "marker_kind, job_id, result_skill_id, result_revision_epoch, result_revision, "
    "result_digest, source_window_digest, restore_epoch, recorded_at"
)
_MARKER_TABLE = "skill_review_markers"
_STATE_TABLE = "skill_review_restore_state"
_EPOCHS_TABLE = "skill_review_task_epochs"
_WINDOWS_TABLE = "skill_review_windows"
_SLOTS_TABLE = "skill_review_slots"
_PENDING_TABLE = "skill_review_pending"
_SUCCEEDED_MARKER_KINDS: frozenset[str] = frozenset(
    {"succeeded_draft", "succeeded_patch", "succeeded_no_candidate"}
)


TaskBindingTuple = tuple[str, str, str, str | None, str | None, str | None, str | None]


def _collect_task_bindings(db: sqlite3.Connection) -> dict[str, TaskBindingTuple]:
    """Collect authoritative ``tasks`` bindings without ``slots``/``windows`` overwrite or ``NULL -> ''`` coercion."""
    bindings: dict[str, TaskBindingTuple] = {}
    has_ste = has_table(db, "session_task_events")
    has_sess = has_table(db, "sessions")
    if has_table(db, "tasks"):
        for r in db.execute(
            "SELECT task_id, owner_id, repo_id, checkout_id, holder_session_ref, holder_principal FROM tasks"
        ).fetchall():
            tid = str(r[0])
            raw_sref = None if r[4] is None else str(r[4])
            eff_sref = raw_sref
            if eff_sref is None and has_ste:
                erows = db.execute(
                    "SELECT DISTINCT session_ref FROM session_task_events WHERE task_id = ? LIMIT 2", (tid,)
                ).fetchall()
                if len(erows) == 1:
                    eff_sref = str(erows[0][0])
            raw_prin = None if r[5] is None else str(r[5])
            eff_prin = raw_prin
            if eff_prin is None and eff_sref is not None and has_sess:
                srow = db.execute("SELECT principal_id FROM sessions WHERE session_ref = ?", (eff_sref,)).fetchone()
                if srow is not None:
                    eff_prin = str(srow[0])
            bindings[tid] = (str(r[1]), str(r[2]), str(r[3]), raw_sref, raw_prin, eff_sref, eff_prin)
    return bindings


def _is_resolved_binding(b: TaskBindingTuple | None) -> bool:
    """Return True iff authoritative ``tasks``/unique event records unambiguously resolve session and principal."""
    return b is not None and bool(b[5]) and bool(b[6])


def _collect_slot_window_task_meta(db: sqlite3.Connection) -> dict[str, tuple[str, str, str, str, str]]:
    """Collect fallback display metadata for orphan slot/window rows absent from ``tasks``."""
    meta: dict[str, tuple[str, str, str, str, str]] = {}
    if has_table(db, _SLOTS_TABLE):
        for r in db.execute(
            f"SELECT task_id, owner_id, repo_id, checkout_id, session_ref, principal_id FROM {_SLOTS_TABLE}"
        ).fetchall():
            meta[str(r[0])] = (str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5]))
    if has_table(db, _WINDOWS_TABLE):
        for r in db.execute(
            f"SELECT task_id, owner_id, repo_id, checkout_id, session_ref, principal_id "
            f"FROM {_WINDOWS_TABLE} ORDER BY window_no DESC"
        ).fetchall():
            meta.setdefault(str(r[0]), (str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5])))
    return meta


def _read_live_review_state(
    live_db_path: Path | None,
) -> tuple[
    bool,
    dict[str, tuple[object, ...]],
    dict[str, int],
    int,
    dict[str, TaskBindingTuple],
]:
    """Return ``(live_lost, markers_by_task, task_born_epochs, max_live_loss_epoch, live_bindings)``."""
    if live_db_path is None or not os.path.lexists(live_db_path):
        return True, {}, {}, 0, {}
    try:
        live_db = open_readonly(live_db_path)
    except (BrainError, sqlite3.DatabaseError):
        return True, {}, {}, 0, {}
    try:
        markers: dict[str, tuple[object, ...]] = {}
        epochs: dict[str, int] = {}
        max_loss = 0
        if has_table(live_db, _MARKER_TABLE):
            for row in live_db.execute(f"SELECT {MARKER_COLS} FROM {_MARKER_TABLE}").fetchall():
                markers[str(row[0])] = tuple(row)
        if has_table(live_db, _STATE_TABLE):
            r = live_db.execute(f"SELECT max_live_loss_epoch FROM {_STATE_TABLE} WHERE id = 1").fetchone()
            if r is not None:
                max_loss = int(str(r[0]))
        if has_table(live_db, _EPOCHS_TABLE):
            for r in live_db.execute(f"SELECT task_id, born_restore_epoch FROM {_EPOCHS_TABLE}").fetchall():
                epochs[str(r[0])] = int(str(r[1]))
        elif has_table(live_db, "tasks"):
            for r in live_db.execute("SELECT task_id FROM tasks").fetchall():
                epochs[str(r[0])] = 0
        live_bindings = _collect_task_bindings(live_db)
        return False, markers, epochs, max_loss, live_bindings
    except sqlite3.DatabaseError:
        return True, {}, {}, 0, {}
    finally:
        live_db.close()


def _merge_marker_row(
    staged_db: sqlite3.Connection, row: tuple[object, ...]
) -> None:
    staged_db.execute(
        f"INSERT INTO {_MARKER_TABLE} ({MARKER_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (task_id) DO UPDATE SET "
        "owner_id = excluded.owner_id, repo_id = excluded.repo_id, checkout_id = excluded.checkout_id, "
        "session_ref = excluded.session_ref, principal_id = excluded.principal_id, "
        "marker_kind = excluded.marker_kind, job_id = excluded.job_id, "
        "result_skill_id = excluded.result_skill_id, result_revision_epoch = excluded.result_revision_epoch, "
        "result_revision = excluded.result_revision, result_digest = excluded.result_digest, "
        "source_window_digest = excluded.source_window_digest, restore_epoch = excluded.restore_epoch, "
        "recorded_at = excluded.recorded_at",
        row,
    )


def _cancel_pending_jobs_for_marked_tasks(
    staged_db: sqlite3.Connection, *, restore_epoch: int, stamp: str
) -> None:
    if not (has_table(staged_db, _WINDOWS_TABLE) and has_table(staged_db, _MARKER_TABLE)):
        return
    marked = {str(r[0]) for r in staged_db.execute(f"SELECT task_id FROM {_MARKER_TABLE}").fetchall()}
    if not marked:
        return
    pending_windows = staged_db.execute(
        f"SELECT job_id, task_id, owner_id FROM {_WINDOWS_TABLE} WHERE status IN ('queued', 'leased', 'running')"
    ).fetchall()
    has_jobs = has_table(staged_db, "p_jobs_state")
    has_ledger = has_table(staged_db, "ledger")
    writer_ep = max(1, restore_epoch)

    for raw_job_id, raw_task_id, raw_owner_id in pending_windows:
        task_id = str(raw_task_id)
        if task_id not in marked:
            continue
        job_id = str(raw_job_id)
        owner_id = str(raw_owner_id)
        staged_db.execute(
            f"UPDATE {_WINDOWS_TABLE} SET status = 'cancelled', terminal_reason = 'restore_superseded', "
            "updated_at = ? WHERE job_id = ?",
            (stamp, job_id),
        )
        if has_table(staged_db, _SLOTS_TABLE):
            staged_db.execute(
                f"UPDATE {_SLOTS_TABLE} SET active_job_id = NULL, active_window_no = NULL, "
                "active_window_digest = NULL, last_terminal_outcome = 'cancelled', "
                "last_terminal_reason = 'restore_superseded', last_terminal_job_id = ?, updated_at = ? "
                "WHERE task_id = ? AND active_job_id = ?",
                (job_id, stamp, task_id, job_id),
            )
        if has_jobs:
            jrow = staged_db.execute(
                "SELECT state, attempt, writer_epoch, lease_id FROM p_jobs_state WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if jrow is not None and str(jrow[0]) in ("queued", "leased", "running"):
                prior_state = str(jrow[0])
                attempt = int(str(jrow[1]))
                j_epoch = None if jrow[2] is None else int(str(jrow[2]))
                j_lease = None if jrow[3] is None else str(jrow[3])
                if has_ledger:
                    meta: dict[str, JsonValue] = {
                        "job_id": job_id,
                        "attempt": attempt,
                        "writer_epoch": j_epoch,
                        "lease_id": j_lease,
                        "state": "cancelled",
                        "prior_state": prior_state,
                        "reason": None,
                        "result_digest": None,
                        "finished_at": stamp,
                    }
                    cur = staged_db.execute(
                        "INSERT INTO ledger "
                        "(entry_id, kind, schema_version, handler_version, writer_epoch, actor, owner_id, "
                        "recorded_at, meta, refs) VALUES (?, 'job.terminal', 1, 1, ?, 'system:restore', ?, ?, ?, ?)",
                        (new_id(), writer_ep, owner_id, stamp, canonical_json(meta), b"[]"),
                    )
                    seq = cur.lastrowid
                    if seq is None:
                        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "failed to allocate restore terminal sequence")
                    staged_db.execute(
                        "UPDATE p_jobs_state SET state = 'cancelled', reason = NULL, result_digest = NULL, "
                        "finished_at = ?, sequence = ? WHERE job_id = ?",
                        (stamp, int(seq), job_id),
                    )
    if has_table(staged_db, _PENDING_TABLE):
        has_pending_del = (
            staged_db.execute(
                f"SELECT 1 FROM {_PENDING_TABLE} WHERE task_id IN (SELECT task_id FROM {_MARKER_TABLE}) LIMIT 1"
            ).fetchone()
            is not None
        )
        if has_pending_del:
            staged_db.execute(
                f"DELETE FROM {_PENDING_TABLE} WHERE task_id IN (SELECT task_id FROM {_MARKER_TABLE})"
            )


class SkillReviewRestoreStageHook:
    """Restore hook carrying durable SP4-1 review markers & ``history_unknown`` across ``brain.db`` swaps."""

    def __init__(self, policy: PolicyStore | None = None) -> None:
        self._policy = policy

    def on_stage_store(
        self,
        stage_dir: Path,
        staged_db: sqlite3.Connection,
        *,
        now: datetime,
        restore_epoch: int,
        expired_holders: tuple[tuple[str, str], ...],
        live_db_path: Path | None = None,
    ) -> None:
        _ = stage_dir, expired_holders
        if not (has_table(staged_db, _MARKER_TABLE) and has_table(staged_db, _STATE_TABLE)):
            return
        stamp = utc_timestamp(now)
        try:
            live_lost, live_markers, live_epochs, live_max_loss, live_bindings = _read_live_review_state(
                live_db_path
            )

            staged_loss_row = staged_db.execute(
                f"SELECT max_live_loss_epoch FROM {_STATE_TABLE} WHERE id = 1"
            ).fetchone()
            staged_max_loss = int(str(staged_loss_row[0])) if staged_loss_row is not None else 0
            new_max_loss = max(live_max_loss, staged_max_loss, restore_epoch if live_lost else 0)
            if new_max_loss > staged_max_loss:
                staged_db.execute(
                    f"INSERT INTO {_STATE_TABLE} (id, max_live_loss_epoch, updated_at) VALUES (1, ?, ?) "
                    "ON CONFLICT (id) DO UPDATE SET max_live_loss_epoch = excluded.max_live_loss_epoch, "
                    "updated_at = excluded.updated_at",
                    (new_max_loss, stamp),
                )

            # Collect staged markers and staged task birth epochs
            staged_markers: dict[str, tuple[object, ...]] = {
                str(r[0]): tuple(r)
                for r in staged_db.execute(f"SELECT {MARKER_COLS} FROM {_MARKER_TABLE}").fetchall()
            }
            staged_epochs: dict[str, int] = (
                {
                    str(r[0]): int(str(r[1]))
                    for r in staged_db.execute(f"SELECT task_id, born_restore_epoch FROM {_EPOCHS_TABLE}").fetchall()
                }
                if has_table(staged_db, _EPOCHS_TABLE)
                else {}
            )

            # Merge live & staged markers strictly enforcing succeeded_* > history_unknown (§8.10:903)
            merged_markers: dict[str, tuple[object, ...]] = dict(staged_markers)
            for tid, lrow in live_markers.items():
                lkind = str(lrow[6])
                srow = merged_markers.get(tid)
                if srow is None:
                    merged_markers[tid] = lrow
                elif lkind in _SUCCEEDED_MARKER_KINDS:
                    merged_markers[tid] = lrow
                elif str(srow[6]) in _SUCCEEDED_MARKER_KINDS:
                    continue
                elif str(srow[1]) == "unknown" and str(lrow[1]) != "unknown":
                    merged_markers[tid] = lrow

            for tid, row in merged_markers.items():
                if staged_markers.get(tid) != row:
                    _merge_marker_row(staged_db, row)

            # Mark history_unknown whenever unmarked snapshot task (tid, binding) is unverified in live DB (§8.10:905)
            bindings = _collect_task_bindings(staged_db)
            extra_meta = _collect_slot_window_task_meta(staged_db)
            all_staged_tasks = sorted(set(bindings) | set(staged_epochs) | set(extra_meta))
            for tid in all_staged_tasks:
                cur_m = merged_markers.get(tid)
                if cur_m is not None and str(cur_m[6]) in (
                    "succeeded_draft",
                    "succeeded_patch",
                    "succeeded_no_candidate",
                    "history_unknown",
                ):
                    continue
                staged_b = bindings.get(tid)
                verified_in_live = (
                    not live_lost
                    and _is_resolved_binding(staged_b)
                    and live_bindings.get(tid) == staged_b
                )
                born_epoch = live_epochs.get(tid, staged_epochs.get(tid, 0))
                need_unknown = (not verified_in_live) or (new_max_loss > 0 and born_epoch < new_max_loss)
                if need_unknown:
                    if staged_b is not None:
                        owner_id, repo_id, checkout_id = staged_b[0], staged_b[1], staged_b[2]
                        session_ref = "" if staged_b[5] is None else staged_b[5]
                        principal_id = "" if staged_b[6] is None else staged_b[6]
                    else:
                        owner_id, repo_id, checkout_id, session_ref, principal_id = extra_meta.get(
                            tid, ("unknown", "unknown", "unknown", "", "")
                        )
                    row_unk = (
                        tid,
                        owner_id,
                        repo_id,
                        checkout_id,
                        session_ref,
                        principal_id,
                        "history_unknown",
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                        restore_epoch,
                        stamp,
                    )
                    _merge_marker_row(staged_db, row_unk)

            # Preserve live clean task birth epochs when present in both live and staged (non-loss restore)
            if has_table(staged_db, _EPOCHS_TABLE):
                for tid in all_staged_tasks:
                    if tid in live_epochs and tid not in staged_epochs:
                        staged_db.execute(
                            f"INSERT OR IGNORE INTO {_EPOCHS_TABLE} (task_id, born_restore_epoch, created_at) "
                            "VALUES (?, ?, ?)",
                            (tid, live_epochs[tid], stamp),
                        )

            _cancel_pending_jobs_for_marked_tasks(staged_db, restore_epoch=restore_epoch, stamp=stamp)
        except sqlite3.Error as exc:
            raise sqlite_error("cannot stage skill_review restore effects", exc) from exc

    def on_drain_store(
        self,
        root: DataRoot,
        policy: PolicyStore,
        *,
        restore_epoch: int,
        expired_holders: tuple[tuple[str, str], ...],
        now: datetime,
    ) -> None:
        """All SP4-1 marker/history_unknown transitions commit atomically inside ``on_stage_store``."""
        _ = root, policy, restore_epoch, expired_holders, now


def with_default_store_restore_hooks(
    target: int,
    policy: PolicyStore,
    stage_hooks: Sequence[RestoreStageHook],
) -> tuple[RestoreStageHook, ...]:
    """Attach default SP3 skill pin & SP4 skill-review restore stage hooks for ``target``."""
    hooks: list[RestoreStageHook] = []
    if target >= 12 and not any(isinstance(h, SkillRestoreStageHook) for h in stage_hooks):
        hooks.append(SkillRestoreStageHook(policy))
    hooks.extend(stage_hooks)
    if target >= 14 and not any(isinstance(h, SkillReviewRestoreStageHook) for h in hooks):
        hooks.append(SkillReviewRestoreStageHook(policy))
    return tuple(hooks)


__all__ = [
    "MARKER_COLS",
    "SkillReviewRestoreStageHook",
    "with_default_store_restore_hooks",
]
