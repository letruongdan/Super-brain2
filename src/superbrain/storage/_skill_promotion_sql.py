"""SQL helpers for SP4-4 batch decision, owner-scoped default proposals, and grant recovery."""

from __future__ import annotations

import sqlite3
from dataclasses import replace

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports import skills as _sp
from superbrain.storage import _skill_models as _sm
from superbrain.storage._skill_restore import has_table

_APPLIED_INTENT_INS = (
    "INSERT INTO applied_intents (intent_id, applied_sequence) "
    "SELECT ?, COALESCE(MAX(sequence), 0) FROM ledger WHERE true"
)
_SDP_SEL = (
    "SELECT owner_id, group_id, current_default_variant, current_default_skill_id, "
    "current_default_revision_epoch, current_default_revision, current_default_digest, candidate_variant, "
    "candidate_skill_id, candidate_revision_epoch, candidate_revision, candidate_digest, "
    "candidate_closure_digests_json, proposal_digest, status, approval_id "
    "FROM skill_default_proposals WHERE proposal_id = ?"
)


def _owner_scoped_pid(owner_id: str, proposal_id: str) -> str:
    return f"__owner__:{len(owner_id)}:{owner_id}:{proposal_id}"


def read_default_prop_in_db(
    c: sqlite3.Connection, proposal_id: str, owner_id: str | None = None
) -> _sp.SkillDefaultProposalRecord | None:
    """Read ``skill_default_proposals`` row optionally scoped to ``owner_id``."""
    if not proposal_id.strip() or proposal_id.startswith("__owner__:") or not has_table(c, "skill_default_proposals"):
        return None
    if owner_id is None:
        r = c.execute(
            f"SELECT {_sm.DEFAULT_PROP_COLS} FROM skill_default_proposals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()
        return None if r is None else _sm.decode_default_proposal_row(tuple(r))
    for cand_pid in (_owner_scoped_pid(owner_id, proposal_id), proposal_id):
        r = c.execute(
            f"SELECT {_sm.DEFAULT_PROP_COLS} FROM skill_default_proposals WHERE proposal_id = ? AND owner_id = ?",
            (cand_pid, owner_id),
        ).fetchone()
        if r is not None:
            rec = _sm.decode_default_proposal_row(tuple(r))
            return rec if rec.proposal_id == proposal_id else replace(rec, proposal_id=proposal_id)
    return None


def read_batch_decision_in_db(c: sqlite3.Connection, *, owner_id: str, manifest_digest: str) -> str | None:
    """Return ``'approved'``, ``'rejected'``, or ``None`` for a batch manifest digest."""
    if not has_table(c, "applied_intents"):
        return None
    for st, pfx in (("approved", "skill_promote_approved"), ("rejected", "skill_promote_reject")):
        key = f"{pfx}:{owner_id}:{manifest_digest}"
        if c.execute("SELECT 1 FROM applied_intents WHERE intent_id = ? LIMIT 1", (key,)).fetchone():
            return st
    return None


def claim_batch_decision_sql(
    conn: sqlite3.Connection, *, owner_id: str, manifest_digest: str, decision: str, approval_id: str
) -> None:
    """Atomically claim one terminal decision (``approved`` or ``rejected``) for a batch manifest."""
    if decision not in {"approved", "rejected"}:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_batch_decision")
    dkey = f"skill_promote_decision:{owner_id}:{manifest_digest}"
    app_key = f"skill_promote_approved:{owner_id}:{manifest_digest}"
    rej_key = f"skill_promote_reject:{owner_id}:{manifest_digest}"
    row = conn.execute(
        "SELECT intent_id FROM applied_intents WHERE intent_id IN (?, ?, ?) LIMIT 1",
        (dkey, app_key, rej_key),
    ).fetchone()
    if row is not None:
        if str(row[0]) == rej_key:
            raise BrainError(
                ErrorCode.REVISION_CONFLICT,
                "batch_promotion_already_rejected" if decision == "rejected" else "batch_promotion_rejected",
            )
        raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_already_approved")
    conn.execute(_APPLIED_INTENT_INS, (dkey,))
    extras = (
        (app_key,)
        if decision == "approved"
        else (rej_key, f"skill_promote_reject_grant:{owner_id}:{manifest_digest}:{approval_id}")
    )
    for key in extras:
        conn.execute(f"{_APPLIED_INTENT_INS} ON CONFLICT (intent_id) DO NOTHING", (key,))


def upsert_default_proposal_sql(conn: sqlite3.Connection, rec: _sp.SkillDefaultProposalRecord) -> None:
    """Insert or update an owner-scoped default-switch proposal row without cross-owner collision."""
    if not rec.proposal_id.strip() or rec.proposal_id.startswith("__owner__:"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid proposal_id")
    if rec.status != "rejected" and conn.execute(
        "SELECT 1 FROM applied_intents WHERE intent_id = ? LIMIT 1",
        (f"skill_promote_default_reject:{rec.owner_id}:{rec.proposal_digest}",),
    ).fetchone() is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_conflict")
    scoped_pid = _owner_scoped_pid(rec.owner_id, rec.proposal_id)
    cur_scoped = conn.execute(_SDP_SEL, (scoped_pid,)).fetchone()
    if cur_scoped is not None:
        db_pid, cur = scoped_pid, cur_scoped
    else:
        cur_bare = conn.execute(_SDP_SEL, (rec.proposal_id,)).fetchone()
        if cur_bare is not None and str(cur_bare[0]) != rec.owner_id:
            db_pid, cur = scoped_pid, None
        else:
            db_pid, cur = rec.proposal_id, cur_bare
    params = _sm.default_proposal_params(replace(rec, proposal_id=db_pid))
    if cur is not None and (
        tuple(cur[:14]) != (*params[1:14], params[21])
        or (
            str(cur[14]) in {"approved", "rejected"}
            and (rec.status != str(cur[14]) or str(cur[15] or "") != str(params[23] or ""))
        )
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_conflict")
    conn.execute(
        f"INSERT INTO skill_default_proposals ({_sm.DEFAULT_PROP_COLS}) VALUES ({', '.join('?' * 26)}) "
        "ON CONFLICT(proposal_id) DO UPDATE SET status = CASE WHEN skill_default_proposals.status "
        "IN ('approved', 'rejected') THEN skill_default_proposals.status ELSE excluded.status END, "
        "approval_id = excluded.approval_id, updated_at = excluded.updated_at",
        params,
    )


def record_default_rejection_sql(conn: sqlite3.Connection, *, rec: _sp.SkillDefaultProposalRecord) -> None:
    """Record owner-scoped default rejection without reserving a fresh global ``proposal_id`` row."""
    if not rec.proposal_id.strip() or rec.proposal_id.startswith("__owner__:"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid proposal_id")
    rkey = f"skill_promote_default_reject:{rec.owner_id}:{rec.proposal_digest}"
    existing = read_default_prop_in_db(conn, rec.proposal_id, rec.owner_id)
    if (
        existing is not None
        and existing.proposal_digest == rec.proposal_digest
        and existing.status != "pending_review"
    ) or conn.execute("SELECT 1 FROM applied_intents WHERE intent_id = ? LIMIT 1", (rkey,)).fetchone() is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_not_pending")
    gkey = f"skill_promote_default_reject_grant:{rec.owner_id}:{rec.proposal_digest}:{rec.approval_id}"
    for key, ign in ((rkey, False), (gkey, True)):
        suf = " ON CONFLICT (intent_id) DO NOTHING" if ign else ""
        conn.execute(f"{_APPLIED_INTENT_INS}{suf}", (key,))
    if existing is not None and existing.proposal_digest == rec.proposal_digest:
        upsert_default_proposal_sql(conn, rec)


def is_promotion_grant_committed_sql(c: sqlite3.Connection, grant: _sp.SkillPromotionGrantRecord) -> bool:
    """Return True iff the durable ``SkillStore`` effect for ``grant`` actually committed."""
    def _exists(table: str, where: str, params: tuple[object, ...]) -> bool:
        return (
            has_table(c, table)
            and c.execute(f"SELECT 1 FROM {table} WHERE {where} LIMIT 1", params).fetchone() is not None
        )

    if grant.source_repo_id == "__variant_merge__" and grant.grant_action == "reject":
        return _exists(
            "skill_variant_merges",
            "owner_id = ? AND status = 'rejected' AND approval_id = ? AND proposal_digest = ?",
            (grant.owner_id, grant.approval_id, grant.manifest_digest),
        )
    if grant.source_repo_id == "__default_switch__":
        if grant.grant_action == "reject":
            return _exists(
                "applied_intents", "intent_id = ?",
                (f"skill_promote_default_reject_grant:{grant.owner_id}:{grant.manifest_digest}:{grant.approval_id}",),
            ) or _exists(
                "skill_default_proposals",
                "owner_id = ? AND status = 'rejected' AND approval_id = ? AND proposal_digest = ?",
                (grant.owner_id, grant.approval_id, grant.manifest_digest),
            )
        return _exists(
            "skill_default_proposals",
            "owner_id = ? AND status = 'approved' AND approval_id = ? AND proposal_digest = ?",
            (grant.owner_id, grant.approval_id, grant.manifest_digest),
        )
    if grant.grant_action == "reject":
        if grant.source_repo_id != "__batch_reject__":
            return False
        return _exists(
            "applied_intents", "intent_id = ?",
            (f"skill_promote_reject_grant:{grant.owner_id}:{grant.manifest_digest}:{grant.approval_id}",),
        )
    if grant.source_repo_id == "__variant_merge__":
        return has_table(c, "skill_variant_merges") and has_table(c, "skill_revisions") and c.execute(
            "SELECT 1 FROM skill_variant_merges AS m JOIN skill_revisions AS r ON r.skill_id = m.new_skill_id "
            "AND r.revision_epoch = ? AND r.revision = ? AND r.owner_id = m.owner_id "
            "AND r.family_id = m.group_id AND r.variant_key = m.new_variant_id "
            "AND r.digest = m.merged_ref_digest WHERE m.owner_id = ? AND m.status = 'approved' "
            "AND m.approval_id = ? AND m.proposal_digest = ? AND r.scope = 'owner' LIMIT 1",
            (grant.restore_epoch, 1, grant.owner_id, grant.approval_id, grant.manifest_digest),
        ).fetchone() is not None
    return bool(grant.items) and has_table(c, "skill_revisions") and all(
        c.execute(
            "SELECT 1 FROM skill_revisions WHERE skill_id = ? AND revision_epoch = ? "
            "AND revision = ? AND digest = ? AND owner_id = ? AND scope = 'owner' "
            "AND status NOT IN ('pending_approval', 'rejected') AND activated_approval_id = ? LIMIT 1",
            (it.skill_id, it.revision_epoch, it.revision, it.head_digest, grant.owner_id, grant.approval_id),
        ).fetchone() is not None
        for it in grant.items
    )
