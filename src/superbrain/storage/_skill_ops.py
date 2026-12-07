"""Low-level SQLite write helpers for ``SkillStore`` (SP3-3)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.storage._skill_models import (
    HEAD_COLS,
    REV_COLS,
    SkillHeadRow,
    SkillRevisionRow,
    decode_head_row,
    decode_revision_row,
)
from superbrain.storage._skill_restore import PIN_COLS, SkillPinRecord, decode_pin


def read_head_row_in_tx(
    db: sqlite3.Connection,
    *,
    family_id: str,
    variant_key: str,
    scope: SkillScope,
    repo_key: str,
) -> SkillHeadRow | None:
    row = db.execute(
        f"SELECT {HEAD_COLS} FROM skill_heads WHERE family_id = ? AND variant_key = ? AND scope = ? AND repo_key = ?",
        (family_id, variant_key, scope.value, repo_key),
    ).fetchone()
    return None if row is None else decode_head_row(tuple(row))


def read_revision_by_ref_in_tx(db: sqlite3.Connection, ref: SkillRef) -> SkillRevisionRow | None:
    row = db.execute(
        f"SELECT {REV_COLS} FROM skill_revisions "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    ).fetchone()
    return None if row is None else decode_revision_row(tuple(row))


def get_pin_in_tx(db: sqlite3.Connection, *, repo_id: str, family_id: str) -> SkillPinRecord | None:
    row = db.execute(
        f"SELECT {PIN_COLS} FROM skill_pins WHERE repo_id = ? AND family_id = ?",
        (repo_id, family_id),
    ).fetchone()
    return None if row is None else decode_pin(tuple(row))


def next_revision_number_in_tx(db: sqlite3.Connection, family_id: str) -> int:
    row = db.execute(
        "SELECT COALESCE(MAX(revision), 0) FROM skill_revisions WHERE family_id = ?",
        (family_id,),
    ).fetchone()
    assert row is not None
    return int(str(row[0])) + 1


def is_intent_applied_in_tx(db: sqlite3.Connection, intent_id: str) -> bool:
    return db.execute("SELECT 1 FROM applied_intents WHERE intent_id = ?", (intent_id,)).fetchone() is not None


def insert_revision_and_update_head(
    db: sqlite3.Connection,
    *,
    ref: SkillRef,
    family_id: str,
    variant_key: str,
    owner_id: str,
    scope: SkillScope,
    repo_key: str,
    source: SkillSource,
    status: SkillStatus,
    title: str,
    l0_summary: str,
    l1_ref: str,
    l1_holder_id: str,
    res_meta: Sequence[dict[str, object]],
    tags: Sequence[str],
    capabilities: Sequence[str],
    base_ref: SkillRef | None,
    high_risk: bool,
    indirect_command: bool,
    principal_id: str,
    approval_id: str | None,
    stamp: str,
    sections_json: str | None = None,
    expected_base_head_ref: SkillRef | None = None,
    expected_base_scope: SkillScope | None = None,
    expected_base_repo_key: str | None = None,
    expected_base_variant_key: str | None = None,
) -> None:
    if expected_base_head_ref is not None and expected_base_scope is not None:
        base_rk = expected_base_repo_key if expected_base_repo_key is not None else expected_base_scope.value
        base_var = expected_base_variant_key if expected_base_variant_key is not None else variant_key
        base_head = read_head_row_in_tx(
            db, family_id=family_id, variant_key=base_var, scope=expected_base_scope, repo_key=base_rk
        )
        if base_head is None or base_head.active_ref != expected_base_head_ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "base_ref is not current serving head")
        if (expected_base_scope, base_rk, base_var) != (scope, repo_key, variant_key):
            fork_head = read_head_row_in_tx(
                db, family_id=family_id, variant_key=variant_key, scope=scope, repo_key=repo_key
            )
            if fork_head is not None and fork_head.active_ref is not None:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "derived head already exists for base_ref")
    db.execute(
        "INSERT INTO skill_families "
        "(family_id, owner_id, scope, repo_key, title, latest_revision_epoch, latest_revision, "
        "active_revision_epoch, active_revision, active_digest, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (family_id) DO UPDATE SET title = excluded.title, "
        "latest_revision_epoch = excluded.latest_revision_epoch, latest_revision = excluded.latest_revision, "
        "active_revision_epoch = COALESCE(excluded.active_revision_epoch, skill_families.active_revision_epoch), "
        "active_revision = COALESCE(excluded.active_revision, skill_families.active_revision), "
        "active_digest = COALESCE(excluded.active_digest, skill_families.active_digest), "
        "updated_at = excluded.updated_at",
        (
            family_id,
            owner_id,
            scope.value,
            repo_key,
            title,
            ref.revision_epoch,
            ref.revision,
            ref.revision_epoch if status is SkillStatus.ACTIVE else None,
            ref.revision if status is SkillStatus.ACTIVE else None,
            ref.digest if status is SkillStatus.ACTIVE else None,
            stamp,
            stamp,
        ),
    )
    db.execute(
        "INSERT INTO skill_revisions "
        "(skill_id, revision_epoch, revision, digest, family_id, variant_key, owner_id, scope, repo_key, "
        "source, status, title, l0_summary, l1_ref, l1_holder_id, l2_ref, resources_json, tags_json, "
        "capabilities_json, base_skill_id, base_revision_epoch, base_revision, base_digest, high_risk, "
        "indirect_command, created_at, created_by_principal, activated_at, activated_approval_id, "
        "superseded_at, superseded_by_digest, sections_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, "
        "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
        (
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            family_id,
            variant_key,
            owner_id,
            scope.value,
            repo_key,
            source.value,
            status.value,
            title,
            l0_summary,
            l1_ref,
            l1_holder_id,
            json.dumps(list(res_meta)),
            json.dumps(list(tags)),
            json.dumps(list(capabilities)),
            None if base_ref is None else base_ref.skill_id,
            None if base_ref is None else base_ref.revision_epoch,
            None if base_ref is None else base_ref.revision,
            None if base_ref is None else base_ref.digest,
            1 if high_risk else 0,
            1 if indirect_command else 0,
            stamp,
            principal_id,
            stamp if status is SkillStatus.ACTIVE else None,
            approval_id if status is SkillStatus.ACTIVE else None,
            sections_json,
        ),
    )
    act_sid = ref.skill_id if status is SkillStatus.ACTIVE else None
    act_ep = ref.revision_epoch if status is SkillStatus.ACTIVE else None
    act_rev = ref.revision if status is SkillStatus.ACTIVE else None
    act_dig = ref.digest if status is SkillStatus.ACTIVE else None
    db.execute(
        "INSERT INTO skill_heads "
        "(family_id, variant_key, scope, repo_key, head_skill_id, head_revision_epoch, head_revision, "
        "head_digest, head_status, active_skill_id, active_revision_epoch, active_revision, "
        "active_digest, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (family_id, variant_key, scope, repo_key) DO UPDATE SET "
        "head_skill_id = excluded.head_skill_id, head_revision_epoch = excluded.head_revision_epoch, "
        "head_revision = excluded.head_revision, head_digest = excluded.head_digest, "
        "head_status = excluded.head_status, "
        "active_skill_id = COALESCE(excluded.active_skill_id, skill_heads.active_skill_id), "
        "active_revision_epoch = COALESCE(excluded.active_revision_epoch, skill_heads.active_revision_epoch), "
        "active_revision = COALESCE(excluded.active_revision, skill_heads.active_revision), "
        "active_digest = COALESCE(excluded.active_digest, skill_heads.active_digest), "
        "updated_at = excluded.updated_at",
        (
            family_id,
            variant_key,
            scope.value,
            repo_key,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            status.value,
            act_sid,
            act_ep,
            act_rev,
            act_dig,
            stamp,
        ),
    )


def activate_pending_in_tx(
    db: sqlite3.Connection,
    *,
    ref: SkillRef,
    approval_id: str,
    stamp: str,
    intent_id: str | None = None,
    expected_base_ref: SkillRef | None = None,
) -> SkillRevisionRow:
    rev = read_revision_by_ref_in_tx(db, ref)
    if rev is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    if intent_id is not None and is_intent_applied_in_tx(db, intent_id) and rev.status is SkillStatus.ACTIVE:
        return rev
    if rev.status is SkillStatus.ACTIVE:
        if intent_id is not None:
            db.execute(
                "INSERT INTO applied_intents (intent_id, applied_sequence) "
                "SELECT ?, COALESCE(MAX(sequence), 0) FROM ledger WHERE true ON CONFLICT (intent_id) DO NOTHING",
                (intent_id,),
            )
        return rev
    if rev.status is not SkillStatus.PENDING_APPROVAL:
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"cannot activate skill from status {rev.status.value}")
    if expected_base_ref is not None:
        cur_head = read_head_row_in_tx(
            db, family_id=rev.family_id, variant_key=rev.variant_key, scope=rev.scope, repo_key=rev.repo_key
        )
        if cur_head is not None and cur_head.active_ref is not None and cur_head.active_ref != expected_base_ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "base_ref is no longer active head")
        base_rev = read_revision_by_ref_in_tx(db, expected_base_ref)
        if base_rev is None or base_rev.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "base_ref is no longer active")
        if (base_rev.scope, base_rev.repo_key, base_rev.variant_key) != (rev.scope, rev.repo_key, rev.variant_key):
            parent_head = read_head_row_in_tx(
                db,
                family_id=base_rev.family_id,
                variant_key=base_rev.variant_key,
                scope=base_rev.scope,
                repo_key=base_rev.repo_key,
            )
            if parent_head is None or parent_head.active_ref != expected_base_ref:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "base_ref is no longer current serving head")
    db.execute(
        "UPDATE skill_revisions SET status = 'active', activated_at = ?, activated_approval_id = ? "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (stamp, approval_id, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    )
    if intent_id is not None:
        db.execute(
            "INSERT INTO applied_intents (intent_id, applied_sequence) "
            "SELECT ?, COALESCE(MAX(sequence), 0) FROM ledger WHERE true ON CONFLICT (intent_id) DO NOTHING",
            (intent_id,),
        )
    db.execute(
        "UPDATE skill_families SET active_revision_epoch = ?, active_revision = ?, active_digest = ?, "
        "updated_at = ? WHERE family_id = ?",
        (ref.revision_epoch, ref.revision, ref.digest, stamp, rev.family_id),
    )
    db.execute(
        "UPDATE skill_heads SET head_status = 'active', active_skill_id = ?, active_revision_epoch = ?, "
        "active_revision = ?, active_digest = ?, updated_at = ? "
        "WHERE family_id = ? AND variant_key = ? AND scope = ? AND repo_key = ?",
        (
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            stamp,
            rev.family_id,
            rev.variant_key,
            rev.scope.value,
            rev.repo_key,
        ),
    )
    updated = db.execute(
        f"SELECT {REV_COLS} FROM skill_revisions "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    ).fetchone()
    assert updated is not None
    return decode_revision_row(tuple(updated))


def reject_pending_in_tx(
    db: sqlite3.Connection,
    *,
    ref: SkillRef,
    stamp: str,
    intent_id: str | None = None,
) -> SkillRevisionRow:
    """Reject a ``pending_approval`` revision without disturbing the live active head or pins."""
    rev = read_revision_by_ref_in_tx(db, ref)
    if rev is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    if intent_id is not None and is_intent_applied_in_tx(db, intent_id) and rev.status is SkillStatus.REJECTED:
        return rev
    if rev.status is not SkillStatus.PENDING_APPROVAL:
        raise BrainError(ErrorCode.REVISION_CONFLICT, f"cannot reject skill from status {rev.status.value}")
    db.execute(
        "UPDATE skill_revisions SET status = 'rejected' "
        "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
        (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
    )
    if intent_id is not None:
        db.execute(
            "INSERT INTO applied_intents (intent_id, applied_sequence) "
            "SELECT ?, COALESCE(MAX(sequence), 0) FROM ledger WHERE true ON CONFLICT (intent_id) DO NOTHING",
            (intent_id,),
        )
    db.execute(
        "UPDATE skill_heads SET head_status = 'rejected', updated_at = ? "
        "WHERE family_id = ? AND variant_key = ? AND scope = ? AND repo_key = ? "
        "AND head_skill_id = ? AND head_revision_epoch = ? AND head_revision = ? AND head_digest = ?",
        (
            stamp,
            rev.family_id,
            rev.variant_key,
            rev.scope.value,
            rev.repo_key,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
        ),
    )
    updated = read_revision_by_ref_in_tx(db, ref)
    assert updated is not None
    return updated


def upsert_pin_in_tx(
    db: sqlite3.Connection,
    *,
    repo_id: str,
    family_id: str,
    ref: SkillRef,
    owner_id: str,
    scope: SkillScope,
    repo_key: str,
    variant_key: str,
    principal_id: str,
    stamp: str,
) -> SkillPinRecord:
    db.execute(
        f"INSERT INTO skill_pins ({PIN_COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (repo_id, family_id) DO UPDATE SET "
        "owner_id = excluded.owner_id, scope = excluded.scope, repo_key = excluded.repo_key, "
        "variant_key = excluded.variant_key, skill_id = excluded.skill_id, "
        "revision_epoch = excluded.revision_epoch, revision = excluded.revision, "
        "digest = excluded.digest, pinned_at = excluded.pinned_at, "
        "pinned_by_principal = excluded.pinned_by_principal",
        (
            repo_id,
            family_id,
            owner_id,
            scope.value,
            repo_key,
            variant_key,
            ref.skill_id,
            ref.revision_epoch,
            ref.revision,
            ref.digest,
            stamp,
            principal_id,
        ),
    )
    db.execute(
        "UPDATE skill_pin_losses SET resolved_at = ?, resolved_by_principal = ? "
        "WHERE repo_id = ? AND family_id = ? AND resolved_at IS NULL",
        (stamp, principal_id, repo_id, family_id),
    )
    row = db.execute(
        f"SELECT {PIN_COLS} FROM skill_pins WHERE repo_id = ? AND family_id = ?",
        (repo_id, family_id),
    ).fetchone()
    assert row is not None
    return decode_pin(tuple(row))


def delete_pin_in_tx(
    db: sqlite3.Connection, *, repo_id: str, family_id: str, principal_id: str, stamp: str
) -> SkillRef | None:
    prev = db.execute(
        f"SELECT {PIN_COLS} FROM skill_pins WHERE repo_id = ? AND family_id = ?",
        (repo_id, family_id),
    ).fetchone()
    prev_ref = None if prev is None else decode_pin(tuple(prev)).ref
    db.execute("DELETE FROM skill_pins WHERE repo_id = ? AND family_id = ?", (repo_id, family_id))
    db.execute(
        "UPDATE skill_pin_losses SET resolved_at = ?, resolved_by_principal = ? "
        "WHERE repo_id = ? AND family_id = ? AND resolved_at IS NULL",
        (stamp, principal_id, repo_id, family_id),
    )
    return prev_ref
