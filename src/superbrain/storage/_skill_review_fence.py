"""Session fence, exact event ACL/expiry, submission parse & worker barrier helpers (F04/F06/F07/F10)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime

from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, Scope
from superbrain.ports.continuity import EVENT_KINDS_ENDING_SESSION, EVENT_KINDS_RESUMING_SESSION
from superbrain.ports.kernel import KernelTx
from superbrain.storage._policy_authority import policy_allows
from superbrain.storage._policy_skill_review import _decode_invocation, _query_quota_status_conn
from superbrain.storage._policy_skill_review_schema import _inv_select_cols
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage._skill_restore import has_table, is_skill_serving_blocked_by_dr_lock
from superbrain.storage.cas import HOLDERS_TABLE
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.layout import DataRoot
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly

_LIFECYCLE_KINDS: tuple[str, ...] = tuple(sorted(EVENT_KINDS_ENDING_SESSION | EVENT_KINDS_RESUMING_SESSION))
_LIFECYCLE_PH: str = ",".join("?" for _ in _LIFECYCLE_KINDS)
_MAX_STORAGE_JSON_DEPTH = 32


def exceed_json_depth(text: str, *, max_depth: int = _MAX_STORAGE_JSON_DEPTH) -> bool:
    """Iterative lexical nesting-depth check prior to calling ``json.loads``."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                return True
        elif ch in "}]" and depth > 0:
            depth -= 1
    return False


_NON_SUBMISSION_SKILL_STATUSES: frozenset[str] = frozenset({"pin_changed", "not_stored_policy", "pin_only"})


def is_agent_skill_submission_payload(raw_json: object) -> bool:
    """Canonical fail-closed predicate for SP3 ``submit_episode`` skill creation (F07)."""
    text = str(raw_json)
    if exceed_json_depth(text):
        return True
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return True
    if not isinstance(parsed, dict):
        return True
    if "skill_status" in parsed:
        skill_status = parsed["skill_status"]
        if not isinstance(skill_status, str):
            return True
        if skill_status in ("stored", "pending_approval"):
            return True
        if skill_status in _NON_SUBMISSION_SKILL_STATUSES:
            legacy_status = parsed.get("status")
            if legacy_status is None:
                return False
            return not (isinstance(legacy_status, str) and legacy_status in _NON_SUBMISSION_SKILL_STATUSES)
        return True
    legacy_status = parsed.get("status")
    if isinstance(legacy_status, str) and legacy_status in _NON_SUBMISSION_SKILL_STATUSES:
        return False
    return True


def has_agent_submitted_skill_in_db(db: sqlite3.Connection, *, task_id: str, owner_id: str) -> bool:
    """Shared DB check across admission, pre-send, fallback, commit, and worker barrier."""
    if not (has_table(db, "skill_submission_outcomes") and has_table(db, "episodes")):
        return False
    rows = db.execute(
        "SELECT s.payload_json FROM skill_submission_outcomes AS s "
        "JOIN episodes AS e ON e.episode_id = s.episode_id "
        "WHERE e.task_id = ? AND s.owner_id = ? AND s.principal_id != 'system:worker:skill-review'",
        (task_id, owner_id),
    ).fetchall()
    return any(is_agent_skill_submission_payload(raw_json) for (raw_json,) in rows)


def has_terminal_review_marker_in_db(db: sqlite3.Connection, *, task_id: str) -> str | None:
    """Return blocking reason iff ``skill_review_markers`` already holds a terminal or history-unknown marker."""
    if not has_table(db, "skill_review_markers"):
        return None
    row = db.execute("SELECT marker_kind FROM skill_review_markers WHERE task_id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    kind = str(row[0])
    if kind == "history_unknown":
        return "skill_review_history_unknown"
    if kind in ("succeeded_draft", "succeeded_patch", "succeeded_no_candidate"):
        return "review_success_marker_set"
    return None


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
    """Fail closed unless ``job_id`` carries a valid ``session_fence`` matching live session lifecycle."""
    if tx is None:
        return False
    jrec = tx.read_job(job_id)
    if jrec is None:
        return False
    raw_bytes = tx.read_held_blob(jrec.payload_digest, holder_id=jrec.job_id)
    if raw_bytes is None:
        return False
    try:
        text = raw_bytes.decode("utf-8")
        if exceed_json_depth(text):
            return False
        payload = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError):
        return False
    if not isinstance(payload, dict):
        return False
    pinned = payload.get("session_fence")
    if not isinstance(pinned, dict):
        return False
    live = read_session_activity_fence_conn(db, session_ref)
    return live is not None and live == pinned


def _is_quarantined(policy: PolicyStore | sqlite3.Connection, digest: str) -> bool:
    if isinstance(policy, sqlite3.Connection):
        return policy.execute("SELECT 1 FROM quarantine WHERE digest = ?", (digest,)).fetchone() is not None
    return policy.is_quarantined(digest)


def _is_tombstoned(policy: PolicyStore | sqlite3.Connection, kind: str, entity_id: str) -> bool:
    if isinstance(policy, sqlite3.Connection):
        return (
            policy.execute(
                "SELECT 1 FROM tombstones WHERE holder_kind = ? AND holder_id = ?", (kind, entity_id)
            ).fetchone()
            is not None
        )
    return policy.is_tombstoned(kind, entity_id)


def _allows_req(policy: PolicyStore | sqlite3.Connection, principal: Principal, scope: Scope) -> bool:
    if isinstance(policy, sqlite3.Connection):
        try:
            return policy_allows(policy, principal, scope, action="request_improvement")
        except BrainError:
            return False
    return policy.allows(principal, scope, action="request_improvement")


def _binding_triple(policy: PolicyStore | sqlite3.Connection, sref: str) -> tuple[str, str, str] | None:
    if isinstance(policy, sqlite3.Connection):
        row = policy.execute(
            "SELECT principal_id, repo_id, checkout_id FROM session_ref_bindings WHERE session_ref = ?", (sref,)
        ).fetchone()
        return None if row is None else (str(row[0]), str(row[1]), str(row[2]))
    try:
        b = policy.lookup_session_binding(sref)
    except BrainError:
        return None
    if b is None or b.repo_id is None or b.checkout_id is None:
        return None
    return (b.principal_id, b.repo_id, b.checkout_id)


def _select_event_rows(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    digest: str,
    task_id: str | None,
    session_ref: str | None,
) -> list[tuple[object, ...]] | None:
    if not has_table(conn, "capture_events"):
        return None
    if task_id is not None:
        if not has_table(conn, "session_task_events"):
            return None
        sql = (
            "SELECT ce.repo_id, ce.checkout_id, ce.principal_id, ce.cas_holder_id, ce.session_ref "
            "FROM capture_events AS ce "
            "JOIN session_task_events AS ste ON ste.event_id = ce.event_id "
            "AND ste.producer_stream = ce.producer_stream AND ste.sequence = ce.sequence "
            "WHERE ce.event_id = ? AND ce.payload_digest = ? AND ste.task_id = ?"
        )
        params: tuple[str, ...] = (event_id, digest, task_id)
        if session_ref is not None:
            sql += " AND ste.session_ref = ?"
            params = (event_id, digest, task_id, session_ref)
        return [tuple(r) for r in conn.execute(sql, params).fetchall()]
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT repo_id, checkout_id, principal_id, cas_holder_id, session_ref "
            "FROM capture_events WHERE event_id = ? AND payload_digest = ?",
            (event_id, digest),
        ).fetchall()
    ]


def event_read_acl_ok(
    conn: sqlite3.Connection,
    policy: PolicyStore | sqlite3.Connection,
    principal: Principal,
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str | None,
    source_ref: ObjectRef,
    task_id: str | None = None,
    session_ref: str | None = None,
) -> bool:
    """Fail-closed live principal ACL, quarantine/tombstone, and exact event row binding."""
    if principal.owner_id != owner_id or _is_quarantined(policy, source_ref.digest):
        return False
    if not _allows_req(policy, principal, Scope(repo_id, checkout_id)):
        return False
    if source_ref.kind != "event":
        return False
    rows = _select_event_rows(
        conn, event_id=source_ref.id, digest=source_ref.digest, task_id=task_id, session_ref=session_ref
    )
    if not rows:
        return False
    for r_repo, r_chk, r_prin, r_hid, r_sref in rows:
        if (
            str(r_repo) != repo_id
            or (checkout_id is not None and str(r_chk) != checkout_id)
            or str(r_prin) != principal.principal_id
            or _is_tombstoned(policy, "event", str(r_hid))
        ):
            return False
        if r_sref is None:
            if session_ref is not None:
                return False
            continue
        if session_ref is not None and str(r_sref) != session_ref:
            return False
        bt = _binding_triple(policy, str(r_sref))
        if bt is None or bt != (principal.principal_id, repo_id, str(r_chk)):
            return False
    return True


def event_source_expired_conn(
    conn: sqlite3.Connection,
    cas_exists: Callable[[str], bool],
    *,
    source_ref: ObjectRef,
    now: datetime,
    task_id: str | None = None,
    session_ref: str | None = None,
) -> bool:
    """Return True iff CAS blob, holder metadata, or any matching exact holder is expired/missing."""
    if not cas_exists(source_ref.digest) or not has_table(conn, HOLDERS_TABLE):
        return True
    cutoff = utc_timestamp(now)
    if source_ref.kind == "event":
        rows = _select_event_rows(
            conn, event_id=source_ref.id, digest=source_ref.digest, task_id=task_id, session_ref=session_ref
        )
        if not rows:
            return True
        for row in rows:
            hid = str(row[3])
            live = conn.execute(
                f"SELECT 1 FROM {HOLDERS_TABLE} "
                "WHERE digest = ? AND holder_kind = 'event' AND holder_id = ? "
                "AND (retention_class = ? OR expires_at IS NULL OR expires_at > ?) LIMIT 1",
                (source_ref.digest, hid, RetentionClass.DURABLE.value, cutoff),
            ).fetchone()
            if live is None:
                return True
        return False
    live = conn.execute(
        f"SELECT 1 FROM {HOLDERS_TABLE} WHERE digest = ? AND holder_kind = ? AND holder_id = ? "
        "AND (retention_class = ? OR expires_at IS NULL OR expires_at > ?) LIMIT 1",
        (source_ref.digest, source_ref.kind, source_ref.id, RetentionClass.DURABLE.value, cutoff),
    ).fetchone()
    return live is None


def observed_handoff_blob_usable(
    conn: sqlite3.Connection,
    policy: PolicyStore,
    cas_exists: Callable[[str], bool],
    *,
    obs_ref: str,
    now: datetime,
) -> bool:
    """Verify ``task_handoffs.observed_ref`` has live, non-tombstoned ``event`` holder(s) and is not quarantined."""
    if not cas_exists(obs_ref) or policy.is_quarantined(obs_ref) or not has_table(conn, HOLDERS_TABLE):
        return False
    rows = conn.execute(
        f"SELECT holder_id, retention_class, expires_at FROM {HOLDERS_TABLE} "
        "WHERE digest = ? AND holder_kind = 'event'",
        (obs_ref,),
    ).fetchall()
    if not rows:
        return False
    cutoff = utc_timestamp(now)
    for h_id, ret_cls, exp_at in rows:
        hid = str(h_id)
        unexpired = str(ret_cls) == RetentionClass.DURABLE.value or exp_at is None or str(exp_at) > cutoff
        if not unexpired or policy.is_tombstoned("event", hid):
            return False
    return True


def verify_worker_launch_barrier(
    *,
    data_root: DataRoot,
    schema_version: int,
    cas_exists: Callable[[str], bool],
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    task_id: str,
    session_ref: str,
    principal: Principal,
    job_id: str,
    attempt: int,
    writer_epoch: int,
    pinned_refs: tuple[ObjectRef, ...],
    session_fence: dict[str, JsonValue] | None,
    now: datetime,
) -> str | None:
    """Thread-safe full live launch-barrier verification via read-only SQLite snapshots (F04)."""
    try:
        restore_epoch = read_restore_epoch(data_root, schema_version=schema_version)
    except BrainError:
        return "accounting_locked"
    if writer_epoch < restore_epoch:
        return "accounting_locked"
    with (
        contextlib.closing(open_readonly(data_root.store_db)) as sconn,
        contextlib.closing(open_readonly(data_root.policy_db)) as pconn,
    ):
        srow = (
            sconn.execute("SELECT state FROM sessions WHERE session_ref = ?", (session_ref,)).fetchone()
            if has_table(sconn, "sessions")
            else None
        )
        if srow is None or str(srow[0]) not in ("ended", "in_progress_unknown"):
            return "session_reopened"
        if session_fence is None or read_session_activity_fence_conn(sconn, session_ref) != session_fence:
            return "session_reopened"
        marker_err = has_terminal_review_marker_in_db(sconn, task_id=task_id)
        if marker_err is not None:
            return marker_err
        if has_agent_submitted_skill_in_db(sconn, task_id=task_id, owner_id=owner_id):
            return "agent_already_submitted_skill"
        if not _allows_req(pconn, principal, Scope(repo_id, checkout_id)):
            return "blocked_by_policy"
        rp_row = pconn.execute(
            "SELECT owner_id, manual_submission_enabled, post_session_review_enabled "
            "FROM repo_policy WHERE repo_id = ?",
            (repo_id,),
        ).fetchone()
        if rp_row is None or str(rp_row[0]) != owner_id or int(str(rp_row[1])) != 1:
            return "blocked_by_policy"
        if int(str(rp_row[2])) != 1:
            return "post_session_review_disabled"
        today = now.astimezone(UTC).strftime("%Y-%m-%d")
        qstat = _query_quota_status_conn(pconn, owner_id=owner_id, repo_id=repo_id, utc_day=today)
        if qstat.locked or is_skill_serving_blocked_by_dr_lock(pconn, restore_epoch):
            return "accounting_locked"
        cols = _inv_select_cols(pconn)
        irow = pconn.execute(
            f"SELECT {cols} FROM skill_review_invocations WHERE job_id = ? AND attempt = ?", (job_id, attempt)
        ).fetchone()
        if irow is None:
            return "quota_exhausted"
        inv = _decode_invocation(tuple(irow))
        if (inv.owner_id, inv.repo_id, inv.task_id) != (owner_id, repo_id, task_id):
            return "quota_exhausted"
        if inv.state != "reserved" or not inv.counted:
            return "quota_exhausted"
        if inv.utc_day == today and (not qstat.enabled or qstat.used_today > qstat.max_reviews_per_day):
            return "quota_exhausted"
        if inv.utc_day != today:
            old_q = _query_quota_status_conn(pconn, owner_id=owner_id, repo_id=repo_id, utc_day=inv.utc_day)
            if old_q.locked:
                return "accounting_locked"
            if not qstat.enabled or qstat.remaining <= 0:
                return "quota_exhausted"
        for ref in pinned_refs:
            if not event_read_acl_ok(
                sconn, pconn, principal,
                owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id,
                source_ref=ref, task_id=task_id, session_ref=session_ref,
            ):
                return "blocked_by_policy"
            if event_source_expired_conn(
                sconn, cas_exists, source_ref=ref, now=now, task_id=task_id, session_ref=session_ref
            ):
                return "source_unavailable"
    return None


__all__ = [
    "event_read_acl_ok",
    "event_source_expired_conn",
    "exceed_json_depth",
    "has_agent_submitted_skill_in_db",
    "has_terminal_review_marker_in_db",
    "is_agent_skill_submission_payload",
    "observed_handoff_blob_usable",
    "read_session_activity_fence_conn",
    "tx_verify_session_fence",
    "verify_worker_launch_barrier",
]
