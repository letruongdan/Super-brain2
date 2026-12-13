"""Session activity/epoch fence helpers for SP4 skill review admission & commit (F10)."""

from __future__ import annotations

import json
import sqlite3

from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, Scope
from superbrain.ports.continuity import EVENT_KINDS_ENDING_SESSION, EVENT_KINDS_RESUMING_SESSION
from superbrain.ports.kernel import KernelTx
from superbrain.storage._skill_restore import has_table
from superbrain.storage.policy_store import PolicyStore

_LIFECYCLE_KINDS: tuple[str, ...] = tuple(sorted(EVENT_KINDS_ENDING_SESSION | EVENT_KINDS_RESUMING_SESSION))
_LIFECYCLE_PH: str = ",".join("?" for _ in _LIFECYCLE_KINDS)


def read_session_activity_fence_conn(db: sqlite3.Connection, session_ref: str) -> dict[str, JsonValue] | None:
    """Capture session state-independent lifecycle epoch (ended_at, lifecycle events, unknown checkpoints)."""
    if not has_table(db, "sessions"):
        return None
    srow = db.execute("SELECT ended_at FROM sessions WHERE session_ref = ?", (session_ref,)).fetchone()
    if srow is None:
        return None
    ended_at: JsonValue = None if srow[0] is None else str(srow[0])
    ev_cnt, ev_max = 0, 0
    if has_table(db, "capture_events"):
        erow = db.execute(
            f"SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM capture_events "
            f"WHERE session_ref = ? AND kind IN ({_LIFECYCLE_PH})",
            (session_ref, *_LIFECYCLE_KINDS),
        ).fetchone()
        if erow is not None:
            ev_cnt, ev_max = int(str(erow[0])), int(str(erow[1]))
    ckpt_cnt = 0
    if has_table(db, "session_checkpoints"):
        crow = db.execute(
            "SELECT COUNT(*) FROM session_checkpoints "
            "WHERE session_ref = ? AND checkpoint_kind = 'in_progress_unknown'",
            (session_ref,),
        ).fetchone()
        if crow is not None:
            ckpt_cnt = int(str(crow[0]))
    return {
        "ended_at": ended_at,
        "lifecycle_count": ev_cnt,
        "lifecycle_max_rowid": ev_max,
        "unknown_ckpt_count": ckpt_cnt,
    }


def tx_verify_session_fence(
    db: sqlite3.Connection, *, job_id: str, session_ref: str, tx: KernelTx | None = None
) -> bool:
    """Return True iff the session's live lifecycle fence matches the fence pinned on ``job_id``."""
    if tx is None:
        return True
    jrec = tx.read_job(job_id)
    if jrec is None:
        return True
    raw_bytes = tx.read_held_blob(jrec.payload_digest, holder_id=jrec.job_id)
    if raw_bytes is None:
        return True
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, TypeError):
        return False
    if not isinstance(payload, dict) or "session_fence" not in payload or payload["session_fence"] is None:
        return True
    pinned = payload["session_fence"]
    live = read_session_activity_fence_conn(db, session_ref)
    return isinstance(pinned, dict) and live is not None and live == pinned


def event_read_acl_ok(
    conn: sqlite3.Connection,
    policy: PolicyStore,
    principal: Principal,
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str | None,
    source_ref: ObjectRef,
) -> bool:
    """Check fresh live principal authorization, quarantine/tombstone, and event binding."""
    if principal.owner_id != owner_id or policy.is_quarantined(source_ref.digest):
        return False
    if not policy.allows(principal, Scope(repo_id, checkout_id), action="request_improvement"):
        return False
    if source_ref.kind != "event" or not has_table(conn, "capture_events"):
        return True
    rows = conn.execute(
        "SELECT repo_id, checkout_id, principal_id, cas_holder_id, session_ref "
        "FROM capture_events WHERE event_id = ? AND payload_digest = ?",
        (source_ref.id, source_ref.digest),
    ).fetchall()
    for r_repo, r_chk, r_prin, r_hid, r_sref in rows:
        if (
            str(r_repo) == repo_id
            and (checkout_id is None or str(r_chk) == checkout_id)
            and str(r_prin) == principal.principal_id
            and not policy.is_tombstoned("event", str(r_hid))
        ):
            if r_sref is None:
                return True
            try:
                b = policy.lookup_session_binding(str(r_sref))
            except BrainError:
                b = None
            if (
                b is not None
                and b.principal_id == principal.principal_id
                and b.repo_id in (None, repo_id)
                and b.checkout_id in (None, str(r_chk))
            ):
                return True
    return False


__all__ = ["event_read_acl_ok", "read_session_activity_fence_conn", "tx_verify_session_fence"]
