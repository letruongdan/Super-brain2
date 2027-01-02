"""Policy v4 harness layer-2 state, terminal-channel eligibility, recovery grants and signer reset (spec 11.2, 11.3)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime

from superbrain.core._kernel_approval import (
    CLI_HARNESS_ID,
    ApprovalAction,
    Layer2State,
    RecoveryGrant,
    RecoveryScope,
)
from superbrain.core._kernel_base import OPAQUE_ID_RE, require_sha256_digest
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.policy import Intent, IntentKind
from superbrain.storage._policy_approvals import OWNER_META_KEY, _integrity, record_intent_row, refused
from superbrain.storage.kinds import is_uuid
from superbrain.storage.ledger import utc_timestamp

SIGNER_RESET_META_KEY = "signer_reset_recorded"
LAYER2_STALE_THROUGH_SEQ_KEY = "layer2_stale_through_seq"
LAYER2_CONFIGURED_CHECKOUTS_KEY = "layer2_configured_checkouts"
_GRANT_ACTIONS = frozenset({ApprovalAction.APPLY.value, ApprovalAction.ROLLBACK.value})
_GRANT_COLUMNS = "grant_id, approval_id, journal_id, subject_id, recovery_scope, trust_generation, state, end_reason"


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


def set_layer2_state(
    db: sqlite3.Connection, *, harness_id: str, host_version: str, config_digest: str, state: Layer2State, now: datetime
) -> Intent:
    """Record one ``(harness, host version, config digest) -> state`` tuple; the latest per harness is current."""
    if not isinstance(state, Layer2State):
        raise _invalid()
    for text in (harness_id, host_version):
        if not isinstance(text, str) or not OPAQUE_ID_RE.fullmatch(text):
            raise _invalid()
    require_sha256_digest(config_digest)
    intent = record_intent_row(
        db,
        IntentKind.LAYER2_STATE_SET,
        {
            "harness_id": harness_id,
            "host_version": host_version,
            "config_digest": config_digest,
            "state": state.value,
        },
        now,
    )
    db.execute(
        "INSERT INTO harness_layer2_state (harness_id, host_version, config_digest, state, intent_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (harness_id, host_version, config_digest, state.value, intent.intent_id, intent.created_at),
    )
    return intent


def _stale_through_seq(db: sqlite3.Connection) -> int:
    has_meta = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
    if has_meta is None:
        return 0
    row = db.execute("SELECT value FROM meta WHERE key = ?", (LAYER2_STALE_THROUGH_SEQ_KEY,)).fetchone()
    if row is None or not isinstance(row[0], str):
        return 0
    try:
        val = int(row[0])
    except ValueError as err:
        raise _integrity("layer2_stale_through_seq") from err
    if val < 0:
        raise _integrity("layer2_stale_through_seq")
    return val


def layer2_stale_through_seq(db: sqlite3.Connection) -> int:
    """Return the highest ``harness_layer2_state.seq`` invalidated by ``restore_policy`` (0 if none)."""
    return _stale_through_seq(db)


def layer2_ever_verified(db: sqlite3.Connection, harness_id: str) -> bool:
    """Whether the owner once set Layer 2 up for this tool, also when that no longer holds."""
    row = db.execute(
        "SELECT 1 FROM harness_layer2_state WHERE harness_id = ? AND state = ? LIMIT 1",
        (harness_id, Layer2State.VERIFIED.value),
    ).fetchone()
    return row is not None


def connected_harnesses(db: sqlite3.Connection, machine_id: str | None = None) -> list[str]:
    """Every tool but the command line with an active credential, on ``machine_id`` or on every machine."""
    rows = db.execute(
        "SELECT DISTINCT p.harness_id FROM principal AS p WHERE p.harness_id != ? AND (? IS NULL OR p.machine_id = ?) "
        "AND EXISTS (SELECT 1 FROM credential AS c WHERE c.principal_id = p.id AND c.revoked_intent_id IS NULL)",
        (CLI_HARNESS_ID, machine_id, machine_id),
    ).fetchall()
    return [str(row[0]) for row in rows]


def _verified_now(db: sqlite3.Connection, harness_id: str, stale_seq: int) -> bool:
    current = db.execute(
        "SELECT seq, state FROM harness_layer2_state WHERE harness_id = ? ORDER BY seq DESC LIMIT 1", (harness_id,)
    ).fetchone()
    return current is not None and current[1] == Layer2State.VERIFIED.value and int(current[0]) > stale_seq


def layer2_lost(db: sqlite3.Connection) -> bool:
    """Whether a connected tool was verified before and is not now. One that never was verified lost nothing."""
    stale_seq = _stale_through_seq(db)
    return any(
        layer2_ever_verified(db, harness_id) and not _verified_now(db, harness_id, stale_seq)
        for harness_id in connected_harnesses(db)
    )


def configured_layer2_checkouts(db: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    """Return persisted ``{harness_id: (norm_checkout_path, ...)}`` observed as configured."""
    has_meta = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
    if has_meta is None:
        return {}
    row = db.execute("SELECT value FROM meta WHERE key = ?", (LAYER2_CONFIGURED_CHECKOUTS_KEY,)).fetchone()
    if row is None or not isinstance(row[0], str):
        return {}
    try:
        raw = json.loads(row[0])
    except ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for k, vals in raw.items():
        if isinstance(k, str) and isinstance(vals, list):
            clean = sorted({os.path.normcase(os.path.abspath(str(v))) for v in vals if isinstance(v, str) and v})
            if clean:
                out[k] = tuple(clean)
    return out


def record_configured_layer2_checkout(
    db: sqlite3.Connection,
    *,
    harness_id: str,
    checkout_path: str,
) -> None:
    """Persist ``(harness_id, checkout_path)`` in ``meta`` so restarts detect deleted harness configs."""
    has_meta = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
    if has_meta is None or not checkout_path:
        return
    norm = os.path.normcase(os.path.abspath(checkout_path))
    cur = configured_layer2_checkouts(db)
    existing = set(cur.get(harness_id, ()))
    if norm in existing:
        return
    merged: dict[str, JsonValue] = {hid: list(paths) for hid, paths in cur.items()}
    next_paths: list[JsonValue] = []
    next_paths.extend(sorted(existing | {norm}))
    merged[harness_id] = next_paths
    db.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        (LAYER2_CONFIGURED_CHECKOUTS_KEY, canonical_json(merged).decode("utf-8")),
    )


def mark_restored_layer2_stale(db: sqlite3.Connection) -> None:
    """Invalidate any pre-restore ``VERIFIED`` rows in restored ``policy.db`` until re-verified."""
    has_l2 = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'harness_layer2_state'"
    ).fetchone()
    has_meta = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
    if has_l2 is None or has_meta is None:
        return
    row = db.execute("SELECT COALESCE(MAX(seq), 0) FROM harness_layer2_state").fetchone()
    max_seq = int(row[0]) if row is not None and row[0] is not None else 0
    db.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        (LAYER2_STALE_THROUGH_SEQ_KEY, str(max_seq)),
    )


def read_latest_layer2_state(
    db: sqlite3.Connection, *, harness_id: str
) -> tuple[str, str, str, Layer2State] | None:
    """Return latest ``(harness_id, host_version, config_digest, state)`` row for ``harness_id``, or ``None``."""
    if not isinstance(harness_id, str) or not OPAQUE_ID_RE.fullmatch(harness_id):
        raise _invalid()
    row = db.execute(
        "SELECT seq, host_version, config_digest, state FROM harness_layer2_state "
        "WHERE harness_id = ? ORDER BY seq DESC LIMIT 1",
        (harness_id,),
    ).fetchone()
    if row is None:
        return None
    row_seq, host_ver, cfg_dig, state_raw = row
    if not isinstance(host_ver, str) or not isinstance(cfg_dig, str) or not isinstance(state_raw, str):
        raise _integrity("harness_layer2_state row")
    try:
        state_val = Layer2State(state_raw)
    except ValueError as err:
        raise _integrity("harness_layer2_state state") from err
    if state_val is Layer2State.VERIFIED and int(str(row_seq)) <= _stale_through_seq(db):
        state_val = Layer2State.UNKNOWN
    return (harness_id, host_ver, cfg_dig, state_val)


def reconcile_layer2_binding(
    db: sqlite3.Connection,
    *,
    harness_id: str,
    current_host_version: str | None,
    current_config_digest: str | None,
    now: datetime,
) -> tuple[Layer2State, bool]:
    """Downgrade a ``VERIFIED`` harness row to ``UNKNOWN`` if ``(host_version, config_digest)`` drifted."""
    latest = read_latest_layer2_state(db, harness_id=harness_id)
    if latest is None:
        return Layer2State.UNKNOWN, False
    _, recorded_ver, recorded_dig, cur_state = latest
    if cur_state is not Layer2State.VERIFIED:
        return cur_state, False
    if recorded_ver == current_host_version and recorded_dig == current_config_digest:
        return Layer2State.VERIFIED, False
    eff_ver = (
        current_host_version
        if isinstance(current_host_version, str) and OPAQUE_ID_RE.fullmatch(current_host_version)
        else recorded_ver
    )
    eff_dig = recorded_dig
    if isinstance(current_config_digest, str):
        try:
            require_sha256_digest(current_config_digest)
            eff_dig = current_config_digest
        except BrainError:
            eff_dig = recorded_dig
    set_layer2_state(
        db,
        harness_id=harness_id,
        host_version=eff_ver,
        config_digest=eff_dig,
        state=Layer2State.UNKNOWN,
        now=now,
    )
    return Layer2State.UNKNOWN, True


def set_repo_policy_flags(
    db: sqlite3.Connection,
    *,
    repo_id: str,
    automatic_capture_enabled: bool | None = None,
    manual_submission_enabled: bool | None = None,
    indexing_enabled: bool | None = None,
    provider_egress_enabled: bool | None = None,
    post_session_review_enabled: bool | None = None,
    now: datetime,
) -> Intent:
    """Update per-repo policy flags atomically and record ``REPO_POLICY_SET`` intent."""
    if not isinstance(repo_id, str) or not OPAQUE_ID_RE.fullmatch(repo_id):
        raise _invalid()
    for val in (
        automatic_capture_enabled,
        manual_submission_enabled,
        indexing_enabled,
        provider_egress_enabled,
        post_session_review_enabled,
    ):
        if val is not None and not isinstance(val, bool):
            raise _invalid()
    row = db.execute(
        "SELECT owner_id, automatic_capture_enabled, manual_submission_enabled, indexing_enabled, "
        "provider_egress_enabled, post_session_review_enabled FROM repo_policy WHERE repo_id = ?",
        (repo_id,),
    ).fetchone()
    if row is None:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    owner_id_raw, cur_auto, cur_manual, cur_idx, cur_egress, cur_review = row
    if not isinstance(owner_id_raw, str):
        raise _integrity("repo_policy owner_id")
    for col in (cur_auto, cur_manual, cur_idx, cur_egress, cur_review):
        if type(col) is not int or col not in (0, 1):
            raise _integrity("repo_policy flag")
    next_auto = (cur_auto == 1) if automatic_capture_enabled is None else automatic_capture_enabled
    next_manual = (cur_manual == 1) if manual_submission_enabled is None else manual_submission_enabled
    next_idx = (cur_idx == 1) if indexing_enabled is None else indexing_enabled
    next_egress = (cur_egress == 1) if provider_egress_enabled is None else provider_egress_enabled
    next_review = (cur_review == 1) if post_session_review_enabled is None else post_session_review_enabled
    intent = record_intent_row(
        db,
        IntentKind.REPO_POLICY_SET,
        {
            "repo_id": repo_id,
            "owner_id": owner_id_raw,
            "automatic_capture_enabled": next_auto,
            "manual_submission_enabled": next_manual,
            "indexing_enabled": next_idx,
            "provider_egress_enabled": next_egress,
            "post_session_review_enabled": next_review,
        },
        now,
    )
    db.execute(
        "UPDATE repo_policy SET automatic_capture_enabled = ?, manual_submission_enabled = ?, "
        "indexing_enabled = ?, provider_egress_enabled = ?, post_session_review_enabled = ?, updated_at = ? "
        "WHERE repo_id = ?",
        (
            1 if next_auto else 0,
            1 if next_manual else 0,
            1 if next_idx else 0,
            1 if next_egress else 0,
            1 if next_review else 0,
            utc_timestamp(now),
            repo_id,
        ),
    )
    return intent


def capture_switches(db: sqlite3.Connection, repo_id: str) -> tuple[tuple[datetime, bool], ...]:
    """``(when, on)`` of every time the policy of the repository was set, oldest first; an intent is never removed."""
    switches: list[tuple[datetime, bool]] = []
    for raw, created_at in db.execute(
        "SELECT payload, created_at FROM intents WHERE kind = ? ORDER BY rowid", (IntentKind.REPO_POLICY_SET.value,)
    ):
        try:
            payload = json.loads(raw)
            if payload["repo_id"] == repo_id:
                when = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                switches.append((when, payload["automatic_capture_enabled"] is True))
        except (ValueError, KeyError, TypeError) as exc:
            raise _integrity("repo_policy switch") from exc
    return tuple(switches)


def terminal_channel_eligible(db: sqlite3.Connection, machine_id: str | None) -> bool:
    """``True`` iff there is at least one connected harness and every one of them has a ``verified`` layer 2.

    The connected set is every principal with an active credential and ``harness_id != "cli"`` (on ``machine_id``,
    or on every machine when it is ``None``). An empty set is never eligible: ``all([])`` is ``True``.
    """
    harnesses = connected_harnesses(db, machine_id)
    stale_seq = _stale_through_seq(db) if harnesses else 0
    return bool(harnesses) and all(_verified_now(db, harness_id, stale_seq) for harness_id in harnesses)


def _decode_grant(row: tuple[object, ...]) -> RecoveryGrant:
    grant_id, approval_id, journal_id, subject_id, scope, generation, state, reason = row
    try:
        return RecoveryGrant(
            grant_id=str(grant_id),
            approval_id=str(approval_id),
            journal_id=str(journal_id),
            subject_id=str(subject_id),
            recovery_scope=RecoveryScope(str(scope)),
            trust_generation=int(generation) if isinstance(generation, int) else 0,
            state=str(state),
            end_reason=None if reason is None else str(reason),
        )
    except ValueError as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the policy store has a malformed recovery grant") from exc


def read_recovery_grant(db: sqlite3.Connection, grant_id: str) -> RecoveryGrant:
    row = db.execute(f"SELECT {_GRANT_COLUMNS} FROM recovery_grant WHERE grant_id = ?", (grant_id,)).fetchone()
    if row is None:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    return _decode_grant(tuple(row))


def end_recovery_grant(
    db: sqlite3.Connection,
    *,
    grant_id: str,
    reason: str = "journal_closed",
    trust_generation: int,
    now: datetime,
) -> RecoveryGrant:
    """Close an active ``recovery_grant`` and record ``RECOVERY_GRANT_ENDED`` in one transaction."""
    if not isinstance(grant_id, str) or not is_uuid(grant_id) or reason not in ("trust_reset", "journal_closed"):
        raise _invalid()
    current = read_recovery_grant(db, grant_id)
    if current.state != "active":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    stamp = utc_timestamp(now)
    intent = record_intent_row(
        db,
        IntentKind.RECOVERY_GRANT_ENDED,
        {"grant_id": grant_id, "reason": reason, "trust_generation": trust_generation},
        now,
    )
    cursor = db.execute(
        "UPDATE recovery_grant SET state = 'ended', end_reason = ?, ended_intent_id = ?, ended_at = ? "
        "WHERE grant_id = ? AND state = 'active'",
        (reason, intent.intent_id, stamp, grant_id),
    )
    if cursor.rowcount != 1:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    return read_recovery_grant(db, grant_id)


def open_recovery_grant(
    db: sqlite3.Connection, *, approval_id: str, journal_id: str, trust_generation: int, now: datetime
) -> RecoveryGrant:
    """Open the recovery grant of an ``apply``/``rollback`` approval of the current trust generation (once)."""
    if (
        not isinstance(approval_id, str)
        or not approval_id
        or not isinstance(journal_id, str)
        or not is_uuid(journal_id)
    ):
        raise _invalid()
    row = db.execute(
        "SELECT action, subject_id, trust_generation, recovery_scope FROM approval_receipt_meta WHERE approval_id = ?",
        (approval_id,),
    ).fetchone()
    if row is None:
        raise refused()
    action, subject_id, generation, scope = row
    if action not in _GRANT_ACTIONS:
        raise _invalid()
    if generation != trust_generation:
        raise refused()
    if db.execute("SELECT 1 FROM recovery_grant WHERE approval_id = ?", (approval_id,)).fetchone() is not None:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "revision conflict")
    grant_id = new_id()
    subject_digest = "sha256:" + hashlib.sha256(str(subject_id).encode("utf-8")).hexdigest()
    intent = record_intent_row(
        db,
        IntentKind.RECOVERY_GRANT_OPENED,
        {
            "grant_id": grant_id,
            "approval_id": approval_id,
            "journal_id": journal_id,
            "subject_digest": subject_digest,
            "recovery_scope": str(scope),
            "trust_generation": trust_generation,
        },
        now,
    )
    db.execute(
        "INSERT INTO recovery_grant (grant_id, approval_id, journal_id, subject_id, recovery_scope, trust_generation, "
        "state, opened_intent_id, opened_at) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
        (grant_id, approval_id, journal_id, subject_id, scope, trust_generation, intent.intent_id, intent.created_at),
    )
    return read_recovery_grant(db, grant_id)


def reset_signers(db: sqlite3.Connection, *, previous_generation: int, new_generation: int, now: datetime) -> None:
    """Offline ``--reset-signers`` as one policy transaction: raise the generation, revoke every signer, cancel every
    pending nonce, end every active recovery grant with ``trust_reset``, set the durable flag and record one
    ``SIGNER_RESET`` intent. The caller raises the ``writer.lock`` high-water mark right after the commit.
    """
    stamp = utc_timestamp(now)
    cursor = db.execute("UPDATE trust SET generation = ? WHERE id = 1", (new_generation,))
    if cursor.rowcount != 1:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the policy store has no trust row")
    revoked = db.execute("UPDATE signer SET revoked_at = ? WHERE revoked_at IS NULL", (stamp,)).rowcount
    cancelled = db.execute(
        "UPDATE approval_nonce SET state = 'cancelled', ended_at = ?, end_reason = 'trust_reset' "
        "WHERE state = 'pending'",
        (stamp,),
    ).rowcount
    active = db.execute("SELECT grant_id FROM recovery_grant WHERE state = 'active' ORDER BY rowid").fetchall()
    for (grant_id,) in active:
        ended: dict[str, JsonValue] = {
            "grant_id": str(grant_id),
            "reason": "trust_reset",
            "trust_generation": new_generation,
        }
        intent = record_intent_row(db, IntentKind.RECOVERY_GRANT_ENDED, ended, now)
        db.execute(
            "UPDATE recovery_grant SET state = 'ended', end_reason = 'trust_reset', ended_intent_id = ?, ended_at = ? "
            "WHERE grant_id = ? AND state = 'active'",
            (intent.intent_id, stamp, grant_id),
        )
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, '1')", (SIGNER_RESET_META_KEY,))
    db.execute("UPDATE apply_turn_intent SET state = 'recovery_required' WHERE state = 'active'")
    has_skill_grants = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_activation_grants'"
    ).fetchone()
    if has_skill_grants is not None:
        db.execute(
            "UPDATE skill_activation_grants SET state = 'ended', end_reason = 'trust_reset', ended_at = ? "
            "WHERE state = 'active'",
            (stamp,),
        )
    record_intent_row(
        db,
        IntentKind.SIGNER_RESET,
        {
            "previous_generation": previous_generation,
            "new_generation": new_generation,
            "signers_revoked": revoked,
            "nonces_cancelled": cancelled,
            "grants_ended": len(active),
        },
        now,
    )


def signer_reset_recorded(db: sqlite3.Connection) -> bool:
    row = db.execute("SELECT value FROM meta WHERE key = ?", (SIGNER_RESET_META_KEY,)).fetchone()
    return row is not None and row[0] == "1"


__all__ = [
    "OWNER_META_KEY",
    "SIGNER_RESET_META_KEY",
    "end_recovery_grant",
    "open_recovery_grant",
    "read_recovery_grant",
    "reconcile_layer2_binding",
    "reset_signers",
    "set_layer2_state",
    "signer_reset_recorded",
    "terminal_channel_eligible",
]
