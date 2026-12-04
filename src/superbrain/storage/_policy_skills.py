"""Policy v9 skill authority reconcile logic and ``PolicySkillMixin`` (SP3-2)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    classify_policy_change_risk,
    policy_change_subject_id,
)
from superbrain.core._kernel_base import (
    ResourceDigest,
    is_strict_int,
    require_sha256_digest,
)
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage._policy_skills_schema import (
    POLICY_V9_TABLES,
    SkillActivationGrantRecord,
    SkillBlockReconcileLockRecord,
    SkillRevocationRecord,
    apply_policy_v9,
    carry_forward_skill_policy_from_live,
    check_dr_lock_rows,
    end_skill_activation_grant_in_tx,
    insert_skill_revocation,
    list_skill_activation_grants_in_db,
    open_skill_activation_grant_in_tx,
    query_dr_locks,
    query_skill_revocations,
    query_skill_revoked,
    stage_skill_dr_lock_if_needed,
)
from superbrain.storage.backup import BackupManifest
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.sqlite import open_readonly


def compute_snapshot_skill_coverage_digest(refs: Iterable[SkillRef]) -> str:
    """Deterministic digest over 100% of ``SkillRef`` items present in a store snapshot."""
    sorted_refs = sorted(
        refs,
        key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest),
    )
    ordered = [
        {
            "skill_id": r.skill_id,
            "revision_epoch": r.revision_epoch,
            "revision": r.revision,
            "digest": r.digest,
        }
        for r in sorted_refs
    ]
    return "sha256:" + hashlib.sha256(canonical_json(ordered)).hexdigest()


def _read_store_refs(store: object) -> tuple[SkillRef, ...]:
    close_conn = False
    conn: sqlite3.Connection
    if isinstance(store, sqlite3.Connection):
        conn = store
    elif isinstance(store, Path):
        conn = open_readonly(store)
        close_conn = True
    else:
        root = getattr(store, "root", None)
        store_db_path = getattr(root, "store_db", None)
        if not isinstance(store_db_path, Path):
            raise BrainError(ErrorCode.INVALID_INPUT, "store must expose root.store_db, Path, or Connection")
        conn = open_readonly(store_db_path)
        close_conn = True
    try:
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_revisions'"
        ).fetchone()
        if has_tbl is None:
            return ()
        rows = conn.execute(
            "SELECT skill_id, revision_epoch, revision, digest FROM skill_revisions "
            "ORDER BY skill_id, revision_epoch, revision, digest"
        ).fetchall()
        return tuple(
            SkillRef(
                skill_id=str(r[0]),
                revision_epoch=int(str(r[1])),
                revision=int(str(r[2])),
                digest=str(r[3]),
            )
            for r in rows
        )
    finally:
        if close_conn:
            conn.close()


def apply_reconcile_skill_blocks_in_tx(
    db: sqlite3.Connection,
    *,
    store_refs: tuple[SkillRef, ...],
    store_id: str,
    trust_generation: int,
    base_restore_epoch: int,
    snapshot_coverage_digest: str,
    approval: ApprovalMessage,
    signer_id: str | None,
    channel: ApprovalChannel,
    now: datetime,
    new_sign_count: int | None = None,
) -> tuple[SkillBlockReconcileLockRecord, ...]:
    """Consume verified HIGH ``POLICY_CHANGE`` approval and unlock DR locks for ``base_restore_epoch``."""
    apply_policy_v9(db)
    receipt = approvals.consume_approval(
        db,
        approval,
        store_id=store_id,
        trust_generation=trust_generation,
        signer_id=signer_id,
        channel=channel,
        now=now,
        new_sign_count=new_sign_count,
        terminal_eligible=False,
    )
    stamp = utc_timestamp(now)
    rev_count = 0
    quar_count = 0
    for ref in store_refs:
        if query_skill_revoked(
            db,
            skill_id=ref.skill_id,
            revision_epoch=ref.revision_epoch,
            revision=ref.revision,
            digest=ref.digest,
        ):
            rev_count += 1
        q_row = db.execute("SELECT 1 FROM quarantine WHERE digest = ?", (ref.digest,)).fetchone()
        if q_row is not None:
            quar_count += 1

    target_ids = [
        str(r[0])
        for r in db.execute(
            "SELECT lock_id FROM skill_block_reconcile_locks "
            "WHERE state = 'locked' OR approved_restore_epoch IS NULL OR approved_restore_epoch != ? "
            "ORDER BY created_at, lock_id",
            (base_restore_epoch,),
        ).fetchall()
    ]
    if target_ids:
        db.execute(
            "UPDATE skill_block_reconcile_locks "
            "SET state = 'reconciled', approved_restore_epoch = ?, reconciled_at = ?, reconciled_approval_id = ?, "
            "reconciled_trust_generation = ?, snapshot_coverage_digest = ?, reapplied_revocations = ?, "
            "reapplied_quarantines = ? "
            "WHERE state = 'locked' OR approved_restore_epoch IS NULL OR approved_restore_epoch != ?",
            (
                base_restore_epoch,
                stamp,
                receipt.approval_id,
                trust_generation,
                snapshot_coverage_digest,
                rev_count,
                quar_count,
                base_restore_epoch,
            ),
        )
    rev_row = db.execute("SELECT value FROM meta WHERE key = 'policy_revision'").fetchone()
    next_rev = (int(rev_row[0]) if rev_row is not None else 0) + 1
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('policy_revision', ?)", (str(next_rev),))
    return query_dr_locks(db)


class SkillPolicyRestoreStageHook:
    """Explicitly named policy restore stage hook for skill authority tables (also handled atomically in stage)."""

    def on_stage_policy(
        self,
        live_policy_db: Path | None,
        staged_policy_db: sqlite3.Connection,
        *,
        manifest: BackupManifest,
        now: datetime,
        trust_generation: int,
    ) -> None:
        _ = live_policy_db, staged_policy_db, manifest, now, trust_generation


class PolicySkillMixin:
    """``PolicyStore`` skill authority methods over policy v9 tables."""

    def revoke_skill(
        self: object,
        *,
        skill_id: str,
        revision_epoch: int,
        revision: int,
        digest: str,
        reason: str = "revoked",
        approval_id: str | None = None,
    ) -> SkillRevocationRecord:
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            apply_policy_v9(db)
            return insert_skill_revocation(
                db,
                skill_id=skill_id,
                revision_epoch=revision_epoch,
                revision=revision,
                digest=digest,
                reason=reason,
                approval_id=approval_id,
                now=self._now(),  # type: ignore[attr-defined]
            )

    def is_skill_revoked(
        self: object, *, skill_id: str, revision_epoch: int, revision: int, digest: str
    ) -> bool:
        return query_skill_revoked(
            self._read(),  # type: ignore[attr-defined]
            skill_id=skill_id,
            revision_epoch=revision_epoch,
            revision=revision,
            digest=digest,
        )

    def list_skill_revocations(self: object) -> tuple[SkillRevocationRecord, ...]:
        return query_skill_revocations(self._read())  # type: ignore[attr-defined]

    def list_skill_block_reconcile_locks(self: object) -> tuple[SkillBlockReconcileLockRecord, ...]:
        return query_dr_locks(self._read())  # type: ignore[attr-defined]

    def is_skill_serving_blocked_by_dr_lock(self: object, live_restore_epoch: int) -> bool:
        locks = query_dr_locks(self._read())  # type: ignore[attr-defined]
        return check_dr_lock_rows(locks, live_restore_epoch)

    def reconcile_skill_blocks(
        self: object,
        *,
        store: object,
        base_policy_revision: int,
        base_restore_epoch: int,
        snapshot_coverage_digest: str,
        approval: ApprovalMessage,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        expected_restore_epoch: int | None = None,
        repo_id_or_global: str = "global",
    ) -> tuple[SkillBlockReconcileLockRecord, ...]:
        if expected_restore_epoch is not None and base_restore_epoch != expected_restore_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale restore_epoch")
        if base_policy_revision != self.policy_revision():  # type: ignore[attr-defined]
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale policy_revision")
        if not is_strict_int(base_restore_epoch) or base_restore_epoch < 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        require_sha256_digest(snapshot_coverage_digest)
        store_refs = _read_store_refs(store)
        expected_cov = compute_snapshot_skill_coverage_digest(store_refs)
        if snapshot_coverage_digest != expected_cov:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "snapshot_coverage_digest does not cover 100% of skills")
        trust_gen = self.trust_generation()  # type: ignore[attr-defined]
        risk = classify_policy_change_risk(
            widens_capture_or_egress=False,
            sets_review_harness_or_command=False,
            reconcile_accounting=False,
            reconcile_skill_blocks=True,
        )
        expected_subject = policy_change_subject_id(
            repo_id_or_global=repo_id_or_global,
            base_policy_revision=base_policy_revision,
            base_trust_generation=trust_gen,
            base_restore_epoch=base_restore_epoch,
            policy_diff_digest=snapshot_coverage_digest,
        )
        if (
            not isinstance(approval, ApprovalMessage)
            or approval.action is not ApprovalAction.POLICY_CHANGE
            or approval.risk_level is not risk
            or approval.risk_policy_version != RISK_POLICY_VERSION
            or tuple(approval.resource_digests) != (ResourceDigest("policy_diff", snapshot_coverage_digest),)
            or approval.subject_id != expected_subject
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval does not match skill DR reconcile subject")
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            return apply_reconcile_skill_blocks_in_tx(
                db,
                store_refs=store_refs,
                store_id=self._store_id,  # type: ignore[attr-defined]
                trust_generation=trust_gen,
                base_restore_epoch=base_restore_epoch,
                snapshot_coverage_digest=snapshot_coverage_digest,
                approval=approval,
                signer_id=signer_id,
                channel=channel,
                now=self._now(),  # type: ignore[attr-defined]
                new_sign_count=new_sign_count,
            )

    def open_skill_activation_grant(
        self: object,
        *,
        approval_id: str,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        scope: str,
        repo_key: str,
    ) -> SkillActivationGrantRecord:
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            return open_skill_activation_grant_in_tx(
                db,
                approval_id=approval_id,
                ref=ref,
                family_id=family_id,
                variant_key=variant_key,
                scope=scope,
                repo_key=repo_key,
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                now=self._now(),  # type: ignore[attr-defined]
            )

    def end_skill_activation_grant(
        self: object, *, grant_id: str, reason: str = "committed"
    ) -> SkillActivationGrantRecord:
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            return end_skill_activation_grant_in_tx(
                db,
                grant_id=grant_id,
                reason=reason,
                now=self._now(),  # type: ignore[attr-defined]
            )

    def list_skill_activation_grants(self: object) -> tuple[SkillActivationGrantRecord, ...]:
        return list_skill_activation_grants_in_db(self._read())  # type: ignore[attr-defined]


__all__ = [
    "POLICY_V9_TABLES",
    "PolicySkillMixin",
    "SkillActivationGrantRecord",
    "SkillBlockReconcileLockRecord",
    "SkillPolicyRestoreStageHook",
    "SkillRevocationRecord",
    "apply_policy_v9",
    "apply_reconcile_skill_blocks_in_tx",
    "carry_forward_skill_policy_from_live",
    "check_dr_lock_rows",
    "compute_snapshot_skill_coverage_digest",
    "end_skill_activation_grant_in_tx",
    "insert_skill_revocation",
    "list_skill_activation_grants_in_db",
    "open_skill_activation_grant_in_tx",
    "query_dr_locks",
    "query_skill_revocations",
    "query_skill_revoked",
    "stage_skill_dr_lock_if_needed",
]
