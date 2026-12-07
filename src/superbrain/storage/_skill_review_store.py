"""Storage read queries for SP4-1 ``SkillReviewStoreAdapter``."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from datetime import datetime

from superbrain.core.kernel import InvocationState, JobState, ObjectRef, SkillRef
from superbrain.ports._skill_review_store import (
    ExposedReviewEvent,
    SkillReviewMarkerRow,
    SkillReviewSlotRow,
    SkillReviewWindowRow,
    TaskBindingInfo,
    canonical_event_order_key,
)
from superbrain.ports.continuity import RecipientProfile, SessionSegmentRecord, SessionState
from superbrain.storage._sessions_sources import live_event_record
from superbrain.storage._skill_restore import has_table
from superbrain.storage._skill_review_restore import MARKER_COLS
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store


def _ro_conn(store: Store) -> sqlite3.Connection:
    store._check()
    return open_readonly(store.root.store_db)


def _decode_slot(r: tuple[object, ...]) -> SkillReviewSlotRow:
    raw_refs = json.loads(str(r[12]))
    return SkillReviewSlotRow(
        task_id=str(r[0]),
        owner_id=str(r[1]),
        repo_id=str(r[2]),
        checkout_id=str(r[3]),
        session_ref=str(r[4]),
        principal_id=str(r[5]),
        active_job_id=None if r[6] is None else str(r[6]),
        active_window_no=None if r[7] is None else int(str(r[7])),
        active_window_digest=None if r[8] is None else str(r[8]),
        last_window_no=int(str(r[9])),
        last_terminal_outcome=None if r[10] is None else str(r[10]),
        last_terminal_reason=None if r[11] is None else str(r[11]),
        last_window_event_refs=tuple(str(x) for x in raw_refs),
        last_terminal_job_id=None if r[13] is None else str(r[13]),
    )


def decode_marker(r: tuple[object, ...]) -> SkillReviewMarkerRow:
    res_ref: SkillRef | None = None
    if r[8] is not None and r[9] is not None and r[10] is not None and r[11] is not None:
        res_ref = SkillRef(
            skill_id=str(r[8]),
            revision_epoch=int(str(r[9])),
            revision=int(str(r[10])),
            digest=str(r[11]),
        )
    return SkillReviewMarkerRow(
        task_id=str(r[0]),
        owner_id=str(r[1]),
        repo_id=str(r[2]),
        checkout_id=str(r[3]),
        session_ref=str(r[4]),
        principal_id=str(r[5]),
        marker_kind=str(r[6]),
        job_id=None if r[7] is None else str(r[7]),
        result_ref=res_ref,
        source_window_digest=None if r[12] is None else str(r[12]),
        restore_epoch=int(str(r[13])),
    )


def decode_window(r: tuple[object, ...]) -> SkillReviewWindowRow:
    raw_refs = json.loads(str(r[10]))
    res_ref: SkillRef | None = None
    if r[14] is not None and r[15] is not None and r[16] is not None and r[17] is not None:
        res_ref = SkillRef(
            skill_id=str(r[14]),
            revision_epoch=int(str(r[15])),
            revision=int(str(r[16])),
            digest=str(r[17]),
        )
    settlement_raw = None if (len(r) <= 18 or r[18] is None) else str(r[18])
    return SkillReviewWindowRow(
        job_id=str(r[0]),
        task_id=str(r[1]),
        window_no=int(str(r[2])),
        owner_id=str(r[3]),
        repo_id=str(r[4]),
        checkout_id=str(r[5]),
        session_ref=str(r[6]),
        principal_id=str(r[7]),
        trigger_source=str(r[8]),
        source_window_digest=str(r[9]),
        event_refs=tuple(str(x) for x in raw_refs),
        request_payload_digest=str(r[11]),
        status=str(r[12]),
        terminal_reason=None if r[13] is None else str(r[13]),
        result_ref=res_ref,
        settlement_json=settlement_raw,
    )


def resolve_task_session_binding(store: Store, *, task_id: str) -> TaskBindingInfo | None:
    with contextlib.closing(_ro_conn(store)) as conn:
        trow = conn.execute(
            "SELECT owner_id, repo_id, checkout_id, holder_session_ref, holder_principal FROM tasks WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        if trow is None:
            return None
        owner_id, repo_id, checkout_id = str(trow[0]), str(trow[1]), str(trow[2])
        sref = None if trow[3] is None else str(trow[3])
        if sref is None and has_table(conn, "session_task_events"):
            erow = conn.execute(
                "SELECT session_ref FROM session_task_events WHERE task_id = ? LIMIT 1", (task_id,)
            ).fetchone()
            if erow is not None:
                sref = str(erow[0])
        if sref is None:
            return None
        srow = conn.execute(
            "SELECT principal_id, state, repo_id, checkout_id FROM sessions WHERE session_ref = ?", (sref,)
        ).fetchone()
        if srow is None or str(srow[2]) != repo_id or str(srow[3]) != checkout_id:
            return None
        prin = str(trow[4]) if trow[4] is not None else str(srow[0])
        if prin != str(srow[0]):
            return None
        return TaskBindingInfo(
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            session_ref=sref,
            principal_id=prin,
            session_state=SessionState(str(srow[1])),
        )


def read_marker(store: Store, task_id: str) -> SkillReviewMarkerRow | None:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, "skill_review_markers"):
            return None
        row = conn.execute(f"SELECT {MARKER_COLS} FROM skill_review_markers WHERE task_id = ?", (task_id,)).fetchone()
        return None if row is None else decode_marker(tuple(row))


def verify_marker_intact(store: Store, marker: SkillReviewMarkerRow) -> tuple[bool, JobState | None]:
    """Return ``(intact, job_state)`` verifying ``marker`` against snapshot jobs, windows & ``skill_revisions``."""
    if marker.marker_kind == "history_unknown" or marker.job_id is None:
        return False, None
    with contextlib.closing(_ro_conn(store)) as conn:
        jrow = conn.execute(
            "SELECT owner_id, repo_id, state, result_digest FROM p_jobs_state WHERE job_id = ?", (marker.job_id,)
        ).fetchone()
        if jrow is None or str(jrow[0]) != marker.owner_id or str(jrow[1]) != marker.repo_id:
            return False, None
        state = JobState(str(jrow[2]))
        if state is not JobState.SUCCEEDED:
            return False, state
        wrow = (
            conn.execute(
                "SELECT status, result_skill_id, result_revision_epoch, result_revision, result_digest "
                "FROM skill_review_windows WHERE job_id = ?",
                (marker.job_id,),
            ).fetchone()
            if has_table(conn, "skill_review_windows")
            else None
        )
        if marker.marker_kind == "succeeded_no_candidate":
            ok_no_cand = (
                wrow is not None
                and str(wrow[0]) == "succeeded_no_candidate"
                and wrow[4] is None
                and marker.result_ref is None
            )
            return ok_no_cand, state
        if marker.result_ref is None or wrow is None or str(wrow[0]) != marker.marker_kind or jrow[3] is None:
            return False, state
        if (
            str(wrow[1]) != marker.result_ref.skill_id
            or int(str(wrow[2])) != marker.result_ref.revision_epoch
            or int(str(wrow[3])) != marker.result_ref.revision
            or str(wrow[4]) != marker.result_ref.digest
        ):
            return False, state
        if not has_table(conn, "skill_revisions"):
            return False, state
        rev_ok = conn.execute(
            "SELECT 1 FROM skill_revisions WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (
                marker.result_ref.skill_id,
                marker.result_ref.revision_epoch,
                marker.result_ref.revision,
                marker.result_ref.digest,
            ),
        ).fetchone()
        return (rev_ok is not None), state


def read_slot(store: Store, task_id: str) -> SkillReviewSlotRow | None:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, "skill_review_slots"):
            return None
        row = conn.execute(
            "SELECT task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, active_job_id, "
            "active_window_no, active_window_digest, last_window_no, last_terminal_outcome, "
            "last_terminal_reason, last_window_event_refs_json, last_terminal_job_id "
            "FROM skill_review_slots WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        return None if row is None else _decode_slot(tuple(row))


def read_window_by_job(store: Store, job_id: str) -> SkillReviewWindowRow | None:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, "skill_review_windows"):
            return None
        row = conn.execute(
            "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
            "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
            "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
            "settlement_json FROM skill_review_windows WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        return None if row is None else decode_window(tuple(row))


def has_agent_submitted_skill(store: Store, *, task_id: str, owner_id: str) -> bool:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not (has_table(conn, "skill_submission_outcomes") and has_table(conn, "episodes")):
            return False
        rows = conn.execute(
            "SELECT s.payload_json FROM skill_submission_outcomes AS s "
            "JOIN episodes AS e ON e.episode_id = s.episode_id "
            "WHERE e.task_id = ? AND s.owner_id = ? AND s.principal_id != 'system:worker:skill-review'",
            (task_id, owner_id),
        ).fetchall()
        for (raw_json,) in rows:
            parsed = json.loads(str(raw_json))
            if isinstance(parsed, dict) and parsed.get("status") == "stored" and parsed.get("skill_ref") is not None:
                return True
        return False


def read_provider_invocations_for_job(
    store: Store, job_id: str
) -> tuple[tuple[str, int, InvocationState, str | None], ...]:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, "p_provider_invocations_state"):
            return ()
        rows = conn.execute(
            "SELECT invocation_id, attempt, state, usage_digest FROM p_provider_invocations_state "
            "WHERE job_id = ? ORDER BY attempt ASC, invocation_id ASC",
            (job_id,),
        ).fetchall()
        return tuple(
            (str(r[0]), int(str(r[1])), InvocationState(str(r[2])), None if r[3] is None else str(r[3]))
            for r in rows
        )


def read_open_provider_invocation_ids(
    store: Store, job_id: str
) -> tuple[tuple[str, int, InvocationState], ...]:
    return tuple(
        (inv_id, att, st)
        for inv_id, att, st, _ud in read_provider_invocations_for_job(store, job_id)
        if st in (InvocationState.RESERVED, InvocationState.OUTCOME_UNKNOWN)
    )


def list_terminal_windows_with_settlement(store: Store) -> tuple[SkillReviewWindowRow, ...]:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not has_table(conn, "skill_review_windows"):
            return ()
        rows = conn.execute(
            "SELECT job_id, task_id, window_no, owner_id, repo_id, checkout_id, session_ref, principal_id, "
            "trigger_source, source_window_digest, event_refs_json, request_payload_digest, status, "
            "terminal_reason, result_skill_id, result_revision_epoch, result_revision, result_digest, "
            "settlement_json FROM skill_review_windows "
            "WHERE settlement_json IS NOT NULL AND status NOT IN ('queued', 'leased', 'running') "
            "ORDER BY updated_at ASC"
        ).fetchall()
        return tuple(decode_window(tuple(r)) for r in rows)


def list_eligible_exposed_events(
    store: Store,
    policy: PolicyStore,
    *,
    task_id: str,
    session_ref: str,
    now: datetime,
    target_profile: RecipientProfile | None = None,
) -> tuple[ExposedReviewEvent, ...]:
    """Collect canonically ordered exposed ``CaptureEventRecord``s for ``(task_id, session_ref)``."""
    with contextlib.closing(_ro_conn(store)) as conn:
        if not (has_table(conn, "session_task_events") and has_table(conn, "capture_exposure")):
            return ()
        rows = conn.execute(
            "SELECT e.producer_stream, e.sequence, e.event_id, e.payload_digest, "
            "seg.segment_id, seg.segment_index, seg.harness_id, seg.provider_endpoint_digest, "
            "seg.model_config_digest, seg.account_digest, seg.opened_at, ex.completed_model_call_id, ex.item_digest "
            "FROM session_task_events AS e "
            "JOIN capture_exposure AS ex ON ex.item_ref = e.event_id AND ex.event_id = e.event_id "
            "JOIN session_segments AS seg ON seg.segment_id = ex.segment_id AND seg.session_ref = e.session_ref "
            "WHERE e.task_id = ? AND e.session_ref = ? "
            "AND ex.exposure_evidence = 'sent_to_recipient' AND ex.completed_model_call_id IS NOT NULL "
            "ORDER BY e.sequence ASC, e.event_id ASC, e.producer_stream ASC, seg.segment_index DESC",
            (task_id, session_ref),
        ).fetchall()

    target_key = target_profile.segment_key() if (target_profile is not None and target_profile.is_complete) else None
    grouped: dict[str, list[tuple[tuple[object, ...], RecipientProfile]]] = {}
    for row in rows:
        ev_id, p_digest = str(row[2]), str(row[3])
        if str(row[12]) != p_digest:
            continue
        profile = RecipientProfile(
            harness_id=str(row[6]),
            provider_endpoint_digest=str(row[7]),
            model_config_digest=str(row[8]),
            account_digest=str(row[9]),
        )
        if not profile.is_complete:
            continue
        grouped.setdefault(ev_id, []).append((tuple(row), profile))

    selected: list[ExposedReviewEvent] = []
    for ev_id, candidates in grouped.items():
        chosen_row, chosen_prof = candidates[0]
        if target_key is not None:
            for r_cand, p_cand in candidates:
                if p_cand.segment_key() == target_key:
                    chosen_row, chosen_prof = r_cand, p_cand
                    break
        p_stream, seq, p_digest = str(chosen_row[0]), int(str(chosen_row[1])), str(chosen_row[3])
        ev = live_event_record(
            store,
            policy,
            task_id=task_id,
            producer_stream=p_stream,
            sequence=seq,
            event_id=ev_id,
            payload_digest=p_digest,
            now=now,
        )
        if ev is None:
            continue
        seg = SessionSegmentRecord(
            segment_id=str(chosen_row[4]),
            session_ref=session_ref,
            segment_index=int(str(chosen_row[5])),
            profile=chosen_prof,
            opened_at=str(chosen_row[10]),
        )
        selected.append(
            ExposedReviewEvent(
                event=ev,
                payload_digest=p_digest,
                segment=seg,
                completed_model_call_id=str(chosen_row[11]),
                source_ref=ObjectRef(kind="event", id=ev.event_id, revision=1, digest=p_digest),
            )
        )
    return tuple(sorted(selected, key=lambda x: canonical_event_order_key(x.event)))


def list_checkout_review_candidates(
    store: Store, *, owner_id: str, repo_id: str, checkout_id: str
) -> tuple[str, ...]:
    """Return task_ids on ``(owner_id, repo_id, checkout_id)`` ordered most-recent first for fallback checks."""
    with contextlib.closing(_ro_conn(store)) as conn:
        seen: list[str] = []
        if has_table(conn, "skill_review_pending"):
            for (tid,) in conn.execute(
                "SELECT task_id FROM skill_review_pending "
                "WHERE owner_id = ? AND repo_id = ? AND checkout_id = ? ORDER BY updated_at DESC",
                (owner_id, repo_id, checkout_id),
            ).fetchall():
                if str(tid) not in seen:
                    seen.append(str(tid))
        if has_table(conn, "tasks"):
            for (tid,) in conn.execute(
                "SELECT task_id FROM tasks WHERE owner_id = ? AND repo_id = ? AND checkout_id = ? "
                "ORDER BY updated_at DESC LIMIT 32",
                (owner_id, repo_id, checkout_id),
            ).fetchall():
                if str(tid) not in seen:
                    seen.append(str(tid))
        return tuple(seen)


def list_pending_auto_review_tasks(
    store: Store, *, limit: int = 16, after: tuple[str, str] | None = None
) -> tuple[tuple[str, str, str, str, str, str, str], ...]:
    with contextlib.closing(_ro_conn(store)) as conn:
        if not (has_table(conn, "skill_review_markers") and has_table(conn, "skill_review_slots")):
            return ()
        cursor_clause = "AND (t.updated_at > ? OR (t.updated_at = ? AND t.task_id > ?)) " if after is not None else ""
        params: list[object] = [after[0], after[0], after[1], limit] if after is not None else [limit]
        rows = conn.execute(
            "SELECT t.task_id, t.owner_id, t.repo_id, t.checkout_id, s.session_ref, s.principal_id, t.updated_at "
            "FROM tasks AS t "
            "JOIN sessions AS s ON s.session_ref = COALESCE(t.holder_session_ref, ("
            "SELECT ste.session_ref FROM session_task_events AS ste WHERE ste.task_id = t.task_id LIMIT 1)) "
            "LEFT JOIN skill_review_markers AS m ON m.task_id = t.task_id "
            "LEFT JOIN skill_review_slots AS sr ON sr.task_id = t.task_id "
            "WHERE s.state IN ('ended', 'in_progress_unknown') AND m.task_id IS NULL "
            "AND (sr.task_id IS NULL OR (sr.active_job_id IS NULL AND ("
            "sr.last_terminal_outcome IS NULL OR ("
            "sr.last_terminal_outcome = 'discarded' AND sr.last_window_no < 2)))) "
            "AND EXISTS (SELECT 1 FROM session_task_events AS ste "
            "JOIN capture_exposure AS ex ON ex.item_ref = ste.event_id AND ex.event_id = ste.event_id "
            "WHERE ste.task_id = t.task_id AND ste.session_ref = s.session_ref "
            "AND ex.exposure_evidence = 'sent_to_recipient' AND ex.completed_model_call_id IS NOT NULL "
            "AND (sr.task_id IS NULL OR sr.last_terminal_outcome IS NULL OR NOT EXISTS ("
            "SELECT 1 FROM json_each(sr.last_window_event_refs_json) AS jref WHERE jref.value = ste.event_id))) "
            f"{cursor_clause}"
            "ORDER BY t.updated_at ASC, t.task_id ASC LIMIT ?",
            tuple(params),
        ).fetchall()
        return tuple((str(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]), str(r[5]), str(r[6])) for r in rows)
