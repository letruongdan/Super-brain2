"""Transactional Store-v14 mutations and runtime reconciliation for SP4-1."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Callable
from datetime import datetime

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobErrorCode,
    JobLease,
    JobRef,
    JobSpec,
    JobState,
    KernelRecord,
    ObjectRef,
    SkillRef,
    result_descriptor,
)
from superbrain.ports._skill_review_store import (
    MAX_REVIEW_WINDOWS_PER_TASK,
    SkillReviewMarkerRow,
    SkillReviewSlotRow,
    SkillReviewWindowRow,
)
from superbrain.ports.kernel import KernelTx
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage._skill_models import db_of
from superbrain.storage._skill_restore import has_table
from superbrain.storage._skill_review_restore import MARKER_COLS
from superbrain.storage._skill_review_store import _decode_slot, _ro_conn, decode_marker, decode_window
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store


def tx_read_slot_job_and_digest(tx: KernelTx, task_id: str) -> tuple[str | None, str | None]:
    row = db_of(tx).execute(
        "SELECT active_job_id, active_window_digest FROM skill_review_slots WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        return None, None
    return (None if row[0] is None else str(row[0])), (None if row[1] is None else str(row[1]))


def tx_read_slot_for_reuse(tx: KernelTx, task_id: str) -> SkillReviewSlotRow | None:
    row = db_of(tx).execute(
        "SELECT task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, active_job_id, "
        "active_window_no, active_window_digest, last_window_no, last_terminal_outcome, "
        "last_terminal_reason, last_window_event_refs_json, last_terminal_job_id "
        "FROM skill_review_slots WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    return None if row is None else _decode_slot(tuple(row))


def tx_read_window_by_job(tx: KernelTx, job_id: str) -> SkillReviewWindowRow | None:
    row = db_of(tx).execute(
        "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
        "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
        "settlement_json FROM skill_review_windows WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    return None if row is None else decode_window(tuple(row))


def tx_read_marker(tx: KernelTx, task_id: str) -> SkillReviewMarkerRow | None:
    db = db_of(tx)
    if not has_table(db, "skill_review_markers"):
        return None
    row = db.execute(f"SELECT {MARKER_COLS} FROM skill_review_markers WHERE task_id = ?", (task_id,)).fetchone()
    return None if row is None else decode_marker(tuple(row))


def tx_admit_review_window(
    tx: KernelTx,
    store: Store,
    *,
    job_id_hint_spec: JobSpec,
    enqueue_fn: Callable[[KernelTx, JobSpec], JobRef],
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    session_ref: str,
    principal_id: str,
    window_no: int,
    trigger_source: str,
    source_window_digest: str,
    event_ids: tuple[str, ...],
    request_payload_digest: str,
    now: datetime,
) -> JobRef:
    db = db_of(tx)
    stamp = utc_timestamp(now)
    restore_ep = read_restore_epoch(store.root, schema_version=store.schema_version)

    if db.execute("SELECT 1 FROM skill_review_markers WHERE task_id = ?", (task_id,)).fetchone() is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "task already has durable skill_review marker")
    srow = db.execute(
        "SELECT owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "active_job_id, last_window_no, last_terminal_outcome, last_window_event_refs_json "
        "FROM skill_review_slots WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    if srow is None:
        if window_no != 1:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot admit window 2 without discarded window 1")
    else:
        if (str(srow[0]), str(srow[1]), str(srow[2]), str(srow[3]), str(srow[4])) != (
            owner_id,
            repo_id,
            checkout_id,
            session_ref,
            principal_id,
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "task slot binding conflict")
        if srow[5] is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "task already has an active review job")
        last_wno = int(str(srow[6]))
        last_out = None if srow[7] is None else str(srow[7])
        if last_wno >= MAX_REVIEW_WINDOWS_PER_TASK:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "window transition not allowed")
        if window_no == 1:
            if last_out is not None:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "window 1 already closed")
        elif window_no == 2:
            if last_wno != 1 or last_out != "discarded":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot admit window 2 without discarded window 1")
            w1_row = db.execute(
                "SELECT status FROM skill_review_windows WHERE task_id = ? AND window_no = 1", (task_id,)
            ).fetchone()
            if w1_row is None or str(w1_row[0]) != "discarded":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "window 1 predecessor is not discarded")
            prev_refs = set(str(x) for x in json.loads(str(srow[8])))
            if not (set(event_ids) - prev_refs):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "window 2 requires non-empty new event material")
        else:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid window_no")

    job_ref = enqueue_fn(tx, job_id_hint_spec)
    refs_json = json.dumps(list(event_ids))
    db.execute(
        "INSERT INTO skill_review_slots ("
        "task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "active_job_id, active_window_no, active_window_digest, last_window_no, "
        "last_terminal_outcome, last_terminal_reason, last_window_event_refs_json, last_terminal_job_id, updated_at"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL, ?) "
        "ON CONFLICT (task_id) DO UPDATE SET "
        "active_job_id = excluded.active_job_id, active_window_no = excluded.active_window_no, "
        "active_window_digest = excluded.active_window_digest, updated_at = excluded.updated_at",
        (
            task_id,
            owner_id,
            repo_id,
            checkout_id,
            session_ref,
            principal_id,
            job_ref.job_id,
            window_no,
            source_window_digest,
            max(0, window_no - 1),
            refs_json,
            stamp,
        ),
    )
    db.execute(
        "INSERT INTO skill_review_windows ("
        "job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
        "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
        "created_at, updated_at, restore_epoch"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', NULL, NULL, NULL, NULL, NULL, ?, ?, ?)",
        (
            job_ref.job_id,
            task_id,
            window_no,
            owner_id,
            repo_id,
            checkout_id,
            session_ref,
            principal_id,
            trigger_source,
            source_window_digest,
            refs_json,
            request_payload_digest,
            stamp,
            stamp,
            restore_ep,
        ),
    )
    db.execute("DELETE FROM skill_review_pending WHERE task_id = ?", (task_id,))
    return job_ref


def _tx_check_succeed_preconditions(
    db: sqlite3.Connection, win: SkillReviewWindowRow, policy: PolicyStore | None
) -> str | None:
    """Re-verify §8.10:899 preconditions inside commit tx before writing a ``SUCCEEDED`` marker."""
    if has_table(db, "tasks"):
        trow = db.execute(
            "SELECT owner_id, repo_id, checkout_id, holder_session_ref, holder_principal FROM tasks WHERE task_id = ?",
            (win.task_id,),
        ).fetchone()
        if trow is None or (str(trow[0]), str(trow[1]), str(trow[2])) != (win.owner_id, win.repo_id, win.checkout_id):
            return "binding_mismatch"
        if trow[3] is not None:
            if str(trow[3]) != win.session_ref:
                return "binding_mismatch"
        elif has_table(db, "session_task_events"):
            ste = db.execute(
                "SELECT 1 FROM session_task_events WHERE task_id = ? AND session_ref = ? LIMIT 1",
                (win.task_id, win.session_ref),
            ).fetchone()
            if ste is None:
                return "binding_mismatch"
        if trow[4] is not None and str(trow[4]) != win.principal_id:
            return "binding_mismatch"
    if has_table(db, "sessions"):
        srow = db.execute(
            "SELECT principal_id, state, repo_id, checkout_id FROM sessions WHERE session_ref = ?",
            (win.session_ref,),
        ).fetchone()
        if srow is None or (str(srow[0]), str(srow[2]), str(srow[3])) != (
            win.principal_id,
            win.repo_id,
            win.checkout_id,
        ):
            return "binding_mismatch"
        if str(srow[1]) not in ("ended", "in_progress_unknown"):
            return "session_reopened"
    if has_table(db, "skill_submission_outcomes") and has_table(db, "episodes"):
        s_rows = db.execute(
            "SELECT s.payload_json FROM skill_submission_outcomes AS s "
            "JOIN episodes AS e ON e.episode_id = s.episode_id "
            "WHERE e.task_id = ? AND s.owner_id = ? AND s.principal_id != 'system:worker:skill-review'",
            (win.task_id, win.owner_id),
        ).fetchall()
        for (raw_json,) in s_rows:
            parsed = json.loads(str(raw_json))
            if isinstance(parsed, dict) and parsed.get("status") == "stored" and parsed.get("skill_ref") is not None:
                return "agent_already_submitted_skill"
    if policy is not None:
        rp = policy.snapshot().repo_policies.get(win.repo_id)
        if rp is None or rp.owner_id != win.owner_id or not rp.manual_submission_enabled:
            return "blocked_by_policy"
        if not rp.post_session_review_enabled:
            return "flag_disabled"
    return None


_COERCED_DISCARD_REASONS: frozenset[str] = frozenset(
    {
        "binding_mismatch",
        "session_reopened",
        "agent_already_submitted_skill",
        "blocked_by_policy",
        "flag_disabled",
    }
)


def _matches_terminal_retry(
    win: SkillReviewWindowRow,
    *,
    jstate: JobState,
    window_status: str,
    job_state: JobState,
    terminal_reason: str | None,
    result_ref: SkillRef | None,
    settlement_payload: str,
) -> bool:
    if win.settlement_json != settlement_payload:
        return False
    if win.status == window_status and win.terminal_reason == terminal_reason and jstate == job_state:
        if win.result_ref == result_ref:
            return True
    if (
        job_state is JobState.SUCCEEDED
        and jstate is JobState.CANCELLED
        and (
            (win.status == "cancelled" and win.terminal_reason == "marker_superseded")
            or (win.status == "discarded" and win.terminal_reason in _COERCED_DISCARD_REASONS)
        )
    ):
        return True
    return False


def tx_finish_review_window(
    tx: KernelTx,
    store: Store,
    *,
    job_id: str,
    window_status: str,
    job_state: JobState,
    terminal_reason: str | None = None,
    job_error: JobErrorCode | None = None,
    result_ref: SkillRef | None = None,
    expected_writer_epoch: int | None = None,
    expected_lease: JobLease | None = None,
    policy: PolicyStore | None = None,
    spawned: bool = False,
    counted: bool = False,
    cost_usd: str = "unknown",
    now: datetime,
) -> SkillReviewWindowRow:
    db = db_of(tx)
    stamp = utc_timestamp(now)
    wrow_raw = db.execute(
        "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
        "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
        "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
        "settlement_json FROM skill_review_windows WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    if wrow_raw is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill review window not found")
    win = decode_window(tuple(wrow_raw))

    jrow = tx.read_job(job_id)
    if jrow is None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "job is not active")

    restore_ep = read_restore_epoch(store.root, schema_version=store.schema_version)
    if expected_writer_epoch is not None:
        if expected_writer_epoch < restore_ep:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale writer_epoch for review window")
        if jrow.writer_epoch is not None and jrow.writer_epoch != expected_writer_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale writer_epoch for review job")
    if expected_lease is not None:
        if (
            expected_lease.job_id != job_id
            or jrow.attempt != expected_lease.attempt
            or jrow.writer_epoch != expected_lease.writer_epoch
            or jrow.lease_id != expected_lease.lease_id
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale or mismatched job lease")
        if expected_writer_epoch is not None and expected_lease.writer_epoch != expected_writer_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "lease writer_epoch mismatch")

    settlement_payload = json.dumps(
        {
            "attempt": jrow.attempt,
            "spawned": spawned,
            "counted": counted,
            "cost_usd": cost_usd,
            "req_status": window_status,
            "req_job_state": job_state.value,
            "req_reason": terminal_reason,
            "req_result": None
            if result_ref is None
            else {
                "skill_id": result_ref.skill_id,
                "revision_epoch": result_ref.revision_epoch,
                "revision": result_ref.revision,
                "digest": result_ref.digest,
            },
        },
        sort_keys=True,
    )
    if win.status not in ("queued", "leased", "running"):
        if jrow.lease_id is not None and expected_lease is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "active lease required for leased review job")
        if expected_lease is not None and jrow.lease_id is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale or mismatched job lease")
        if _matches_terminal_retry(
            win,
            jstate=jrow.state,
            window_status=window_status,
            job_state=job_state,
            terminal_reason=terminal_reason,
            result_ref=result_ref,
            settlement_payload=settlement_payload,
        ):
            return win
        raise BrainError(ErrorCode.REVISION_CONFLICT, "skill review window already terminal")

    if jrow.state not in (JobState.QUEUED, JobState.LEASED, JobState.RUNNING):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "job is not active")
    if jrow.state in (JobState.LEASED, JobState.RUNNING):
        if expected_lease is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "active lease required to finish leased/running review job")
    elif expected_lease is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "stale or mismatched job lease")

    existing_m = db.execute(
        "SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (win.task_id,)
    ).fetchone()
    if existing_m is not None and str(existing_m[0]) in (
        "succeeded_draft",
        "succeeded_patch",
        "succeeded_no_candidate",
        "history_unknown",
    ):
        window_status = "cancelled"
        job_state = JobState.CANCELLED
        terminal_reason = "marker_superseded"
        job_error = None
        result_ref = None
    elif job_state is JobState.SUCCEEDED:
        precond_fail = _tx_check_succeed_preconditions(db, win, policy)
        if precond_fail is not None:
            window_status = "discarded"
            job_state = JobState.CANCELLED
            terminal_reason = precond_fail
            job_error = None
            result_ref = None

    res_digest: str | None = None
    if job_state is JobState.SUCCEEDED and result_ref is not None:
        refs = (
            ObjectRef(
                kind="skill",
                id=result_ref.skill_id,
                revision=result_ref.revision,
                digest=result_ref.digest,
                revision_epoch=result_ref.revision_epoch,
            ),
        )
        desc = result_descriptor(job_id, refs)
        res_digest = tx.hold_blob(desc, holder_id=job_id, retention=RetentionClass.EVENT_PAYLOAD)

    meta: dict[str, JsonValue] = {
        "job_id": jrow.job_id,
        "attempt": jrow.attempt,
        "writer_epoch": jrow.writer_epoch,
        "lease_id": jrow.lease_id,
        "state": job_state.value,
        "prior_state": jrow.state.value,
        "reason": None if job_error is None else job_error.value,
        "result_digest": res_digest,
        "finished_at": stamp,
    }
    tx.append_record(KernelRecord("job.terminal", meta))

    db.execute(
        "UPDATE skill_review_windows SET status = ?, terminal_reason = ?, result_skill_id = ?, "
        "result_revision_epoch = ?, result_revision = ?, result_digest = ?, updated_at = ?, "
        "settlement_json = ? WHERE job_id = ?",
        (
            window_status,
            terminal_reason,
            None if result_ref is None else result_ref.skill_id,
            None if result_ref is None else result_ref.revision_epoch,
            None if result_ref is None else result_ref.revision,
            None if result_ref is None else result_ref.digest,
            stamp,
            settlement_payload,
            job_id,
        ),
    )
    db.execute(
        "UPDATE skill_review_slots SET active_job_id = NULL, active_window_no = NULL, active_window_digest = NULL, "
        "last_window_no = ?, last_terminal_outcome = ?, last_terminal_reason = ?, "
        "last_window_event_refs_json = ?, last_terminal_job_id = ?, updated_at = ? WHERE task_id = ?",
        (win.window_no, window_status, terminal_reason, json.dumps(list(win.event_refs)), job_id, stamp, win.task_id),
    )
    if window_status in ("succeeded_draft", "succeeded_patch", "succeeded_no_candidate"):
        restore_ep = read_restore_epoch(store.root, schema_version=store.schema_version)
        db.execute(
            f"INSERT INTO skill_review_markers ({MARKER_COLS}) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (task_id) DO UPDATE SET "
            "marker_kind = excluded.marker_kind, job_id = excluded.job_id, "
            "result_skill_id = excluded.result_skill_id, result_revision_epoch = excluded.result_revision_epoch, "
            "result_revision = excluded.result_revision, result_digest = excluded.result_digest, "
            "source_window_digest = excluded.source_window_digest, restore_epoch = excluded.restore_epoch, "
            "recorded_at = excluded.recorded_at",
            (
                win.task_id,
                win.owner_id,
                win.repo_id,
                win.checkout_id,
                win.session_ref,
                win.principal_id,
                window_status,
                job_id,
                None if result_ref is None else result_ref.skill_id,
                None if result_ref is None else result_ref.revision_epoch,
                None if result_ref is None else result_ref.revision,
                None if result_ref is None else result_ref.digest,
                win.source_window_digest,
                restore_ep,
                stamp,
            ),
        )
        db.execute("DELETE FROM skill_review_pending WHERE task_id = ?", (win.task_id,))
    return decode_window(
        tuple(
            db.execute(
                "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
                "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
                "settlement_json FROM skill_review_windows WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            or ()
        )
    )


def upsert_pending_review(
    store: Store,
    *,
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    session_ref: str,
    source_window_digest: str,
    reason: str,
    material_refs: tuple[ObjectRef, ...],
    blocked_by_policy: bool,
    now: datetime,
) -> None:
    refs_json = json.dumps([r.to_dict() for r in material_refs]) if not blocked_by_policy else "[]"
    stamp = utc_timestamp(now)
    with store._immediate() as db:
        db.execute(
            "INSERT INTO skill_review_pending ("
            "task_id, owner_id, repo_id, checkout_id, session_ref, source_window_digest, "
            "reason, material_refs_json, blocked_by_policy, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (task_id) DO UPDATE SET "
            "source_window_digest = excluded.source_window_digest, reason = excluded.reason, "
            "material_refs_json = excluded.material_refs_json, blocked_by_policy = excluded.blocked_by_policy, "
            "updated_at = excluded.updated_at",
            (
                task_id,
                owner_id,
                repo_id,
                checkout_id,
                session_ref,
                source_window_digest,
                reason,
                refs_json,
                1 if blocked_by_policy else 0,
                stamp,
            ),
        )


def reconcile_dead_review_windows(store: Store, *, now: datetime) -> int:
    """Sync active ``skill_review_windows`` / slots whose underlying Job became terminal during recovery."""
    if store.schema_version < 14:
        return 0
    with contextlib.closing(_ro_conn(store)) as conn:
        if not (has_table(conn, "skill_review_windows") and has_table(conn, "p_jobs_state")):
            return 0
        stranded = conn.execute(
            "SELECT w.job_id, w.task_id, w.window_no, w.event_refs_json, j.state "
            "FROM skill_review_windows AS w "
            "JOIN p_jobs_state AS j ON j.job_id = w.job_id "
            "WHERE w.status IN ('queued', 'leased', 'running') AND j.state IN ('failed', 'cancelled')"
        ).fetchall()
    if not stranded:
        return 0
    stamp = utc_timestamp(now)
    with store._immediate() as db:
        for job_id, task_id, win_no, refs_json, _jstate in stranded:
            db.execute(
                "UPDATE skill_review_windows SET status = 'cancelled', terminal_reason = 'recovered_terminal', "
                "updated_at = ? WHERE job_id = ? AND status IN ('queued', 'leased', 'running')",
                (stamp, str(job_id)),
            )
            db.execute(
                "UPDATE skill_review_slots SET active_job_id = NULL, active_window_no = NULL, "
                "active_window_digest = NULL, last_window_no = ?, last_terminal_outcome = 'cancelled', "
                "last_terminal_reason = 'recovered_terminal', last_window_event_refs_json = ?, "
                "last_terminal_job_id = ?, updated_at = ? WHERE task_id = ? AND active_job_id = ?",
                (int(str(win_no)), str(refs_json), str(job_id), stamp, str(task_id), str(job_id)),
            )
    return len(stranded)
