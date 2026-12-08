"""Fast single-connection checkout seam candidate loader for SP4-2/SP4-3 ``prepare_task``."""

from __future__ import annotations

import contextlib
import json
from datetime import datetime

from superbrain.core.kernel import ObjectRef
from superbrain.ports._skill_review_store import (
    PendingSeamCandidate,
    SkillReviewPendingRow,
    SkillReviewSlotRow,
)
from superbrain.ports.continuity import RecipientProfile, SessionState
from superbrain.storage._skill_restore import has_table
from superbrain.storage._skill_review_store import _decode_slot, _ro_conn, list_eligible_exposed_events
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store

__all__ = ["query_checkout_pending_seam_candidates"]


def query_checkout_pending_seam_candidates(
    store: Store,
    policy: PolicyStore,
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    now: datetime,
    target_profile: RecipientProfile | None = None,
    principal_id: str | None = None,
) -> tuple[PendingSeamCandidate, ...]:
    """Single-connection batch scan returning checkout tasks needing fallback ``prepare_task`` evaluation."""
    with contextlib.closing(_ro_conn(store)) as conn:
        if not (has_table(conn, "tasks") and has_table(conn, "sessions")):
            return ()
        has_markers = has_table(conn, "skill_review_markers")
        has_slots = has_table(conn, "skill_review_slots")
        has_pending = has_table(conn, "skill_review_pending")

        pending_map: dict[str, SkillReviewPendingRow] = {}
        ordered_tids: list[str] = []
        if has_pending:
            for r in conn.execute(
                "SELECT task_id, owner_id, repo_id, checkout_id, session_ref, source_window_digest, "
                "reason, material_refs_json, blocked_by_policy, updated_at "
                "FROM skill_review_pending WHERE owner_id = ? AND repo_id = ? AND checkout_id = ? "
                "ORDER BY updated_at DESC",
                (owner_id, repo_id, checkout_id),
            ).fetchall():
                tid = str(r[0])
                raw_refs = json.loads(str(r[7]))
                refs = tuple(ObjectRef.from_dict(x) for x in raw_refs) if isinstance(raw_refs, list) else ()
                pending_map[tid] = SkillReviewPendingRow(
                    task_id=tid,
                    owner_id=str(r[1]),
                    repo_id=str(r[2]),
                    checkout_id=str(r[3]),
                    session_ref=str(r[4]),
                    source_window_digest=str(r[5]),
                    reason=str(r[6]),
                    material_refs=refs,
                    blocked_by_policy=int(str(r[8])) == 1,
                )
                if tid not in ordered_tids:
                    ordered_tids.append(tid)

        not_marked_sql = (
            " AND NOT EXISTS (SELECT 1 FROM skill_review_markers m WHERE m.task_id = tasks.task_id)"
            if has_markers
            else ""
        )
        prin_sql = " AND (holder_principal IS NULL OR holder_principal = ?)" if principal_id is not None else ""
        task_params: tuple[object, ...] = (
            (owner_id, repo_id, checkout_id, principal_id)
            if principal_id is not None
            else (owner_id, repo_id, checkout_id)
        )
        for (tid,) in conn.execute(
            f"SELECT task_id FROM tasks WHERE owner_id = ? AND repo_id = ? AND checkout_id = ?"
            f"{not_marked_sql}{prin_sql} ORDER BY updated_at DESC LIMIT 32",
            task_params,
        ).fetchall():
            if str(tid) not in ordered_tids:
                ordered_tids.append(str(tid))
        if not ordered_tids:
            return ()

        ph = ",".join("?" for _ in ordered_tids)
        marked_set = (
            {
                str(r[0])
                for r in conn.execute(
                    f"SELECT task_id FROM skill_review_markers WHERE task_id IN ({ph})", ordered_tids
                ).fetchall()
            }
            if has_markers
            else set()
        )
        slot_map: dict[str, SkillReviewSlotRow] = {}
        if has_slots:
            for sr in conn.execute(
                "SELECT task_id, owner_id, repo_id, checkout_id, session_ref, principal_id, "
                "active_job_id, active_window_no, active_window_digest, last_window_no, "
                "last_terminal_outcome, last_terminal_reason, last_window_event_refs_json, "
                f"last_terminal_job_id FROM skill_review_slots WHERE task_id IN ({ph})",
                ordered_tids,
            ).fetchall():
                slot_map[str(sr[0])] = _decode_slot(tuple(sr))

        task_rows: dict[str, tuple[str | None, str | None]] = {
            str(r[0]): (None if r[1] is None else str(r[1]), None if r[2] is None else str(r[2]))
            for r in conn.execute(
                f"SELECT task_id, holder_session_ref, holder_principal FROM tasks WHERE task_id IN ({ph})",
                ordered_tids,
            ).fetchall()
        }
        ste_sessions: dict[str, set[str]] = {}
        if has_table(conn, "session_task_events"):
            for tid_r, sref_r in conn.execute(
                f"SELECT DISTINCT task_id, session_ref FROM session_task_events WHERE task_id IN ({ph})",
                ordered_tids,
            ).fetchall():
                ste_sessions.setdefault(str(tid_r), set()).add(str(sref_r))
        # Fail closed when holder_session_ref is NULL and >1 distinct sessions touched the task.
        ste_sess: dict[str, str] = {
            tid_k: next(iter(srefs)) for tid_k, srefs in ste_sessions.items() if len(srefs) == 1
        }

        sess_refs = sorted({
            s for tid in ordered_tids if (s := (task_rows.get(tid, (None, None))[0] or ste_sess.get(tid))) is not None
        })
        sess_info: dict[str, tuple[str, SessionState, str, str]] = {}
        if sess_refs:
            sph = ",".join("?" for _ in sess_refs)
            for sref, prin, st, r_id, c_id in conn.execute(
                f"SELECT session_ref, principal_id, state, repo_id, checkout_id "
                f"FROM sessions WHERE session_ref IN ({sph})",
                sess_refs,
            ).fetchall():
                sess_info[str(sref)] = (str(prin), SessionState(str(st)), str(r_id), str(c_id))

    out: list[PendingSeamCandidate] = []
    for tid in ordered_tids:
        if tid in marked_set:
            continue
        slot = slot_map.get(tid)
        if slot is not None and slot.active_job_id is not None:
            continue
        h_sref, h_prin = task_rows.get(tid, (None, None))
        sref = h_sref or ste_sess.get(tid)
        if sref is None or sref not in sess_info:
            continue
        s_prin, s_state, s_repo, s_chk = sess_info[sref]
        if s_repo != repo_id or s_chk != checkout_id:
            continue
        prin = h_prin if h_prin is not None else s_prin
        if prin != s_prin or s_state not in (SessionState.ENDED, SessionState.IN_PROGRESS_UNKNOWN):
            continue
        if principal_id is not None and prin != principal_id:
            continue
        exposed = list_eligible_exposed_events(
            store, policy, task_id=tid, session_ref=sref, now=now, target_profile=target_profile
        )
        pending_row = pending_map.get(tid)
        if not exposed and pending_row is None:
            continue
        out.append(
            PendingSeamCandidate(
                task_id=tid,
                owner_id=owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                session_ref=sref,
                principal_id=prin,
                session_state=s_state,
                slot=slot,
                exposed_events=exposed,
                pending_row=pending_row,
            )
        )
    return tuple(out)
