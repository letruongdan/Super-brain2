"""Policy v9 skill authority reconcile logic and ``PolicySkillMixin`` (SP3-2)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Collection, Iterable, Sequence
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
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.recovery import LessonDisposition
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage._policy_exports import settle_published
from superbrain.storage._policy_lessons import apply_lesson_answers, check_lessons_unchanged
from superbrain.storage._policy_skill_promotion import PolicySkillPromotionMixin
from superbrain.storage._policy_skills_schema import (
    POLICY_V9_TABLES,
    SkillActivationGrantRecord,
    SkillBlockReconcileLockRecord,
    SkillRevocationRecord,
    apply_policy_v9,
    apply_policy_v10,
    carry_forward_skill_policy_from_live,
    check_dr_lock_rows,
    end_skill_activation_grant_in_tx,
    extract_live_store_snapshot_from_conn,
    hold_live_store_snapshot_lock,
    insert_skill_revocation,
    list_skill_activation_grants_in_db,
    open_skill_activation_grant_in_tx,
    query_dr_locks,
    query_skill_revocations,
    query_skill_revoked,
    read_live_store_snapshot_details,
    resolve_canonical_live_store_db,
    stage_skill_dr_lock_if_needed,
)
from superbrain.storage.backup import BackupManifest
from superbrain.storage.ledger import utc_timestamp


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


def compute_skill_reconcile_manifest_digest(
    *,
    store_refs: Iterable[SkillRef] = (),
    reapplied_revocations: Iterable[SkillRef] = (),
    reapplied_quarantines: Iterable[SkillRef] = (),
    reapplied_quarantined_digests: Iterable[str] = (),
    confirmed_active_refs: Iterable[SkillRef] = (),
    lessons: Iterable[LessonDisposition] = (),
    shown_digest: str | None = None,
    published: Iterable[str] | None = None,
) -> str:
    """Canonical digest binding 100% snapshot coverage AND per-ref DR dispositions, and the list the owner saw."""

    def _sort_refs(refs: Iterable[SkillRef]) -> list[dict[str, JsonValue]]:
        uniq = sorted(set(refs), key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest))
        return [r.to_dict() for r in uniq]

    digs = sorted({require_sha256_digest(d) for d in reapplied_quarantined_digests})
    payload = {
        "snapshot_coverage_digest": compute_snapshot_skill_coverage_digest(store_refs),
        "reapplied_revocations": _sort_refs(reapplied_revocations),
        "reapplied_quarantines": _sort_refs(reapplied_quarantines),
        "reapplied_quarantined_digests": digs,
        "confirmed_active_refs": _sort_refs(confirmed_active_refs),
        "lessons": [
            [r.lesson_id, r.revision_epoch, r.revision, r.digest, answer.lesson.text_key, answer.fate.value]
            for answer in sorted(lessons, key=lambda item: item.lesson.ref.lesson_id) for r in (answer.lesson.ref,)
        ],
        "shown_digest": shown_digest,
        "published": None if published is None else sorted(published),
    }
    return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()


def apply_reconcile_skill_blocks_in_tx(
    db: sqlite3.Connection,
    *,
    store_refs: tuple[SkillRef, ...],
    digests_by_ref: dict[SkillRef, tuple[str, tuple[str, ...]]] | None = None,
    reapplied_revocations: tuple[SkillRef, ...] = (),
    reapplied_quarantines: tuple[SkillRef, ...] = (),
    reapplied_quarantined_digests: tuple[str, ...] = (),
    confirmed_active_refs: tuple[SkillRef, ...] = (),
    lessons: Sequence[LessonDisposition] = (),
    published: Collection[str] | None = None,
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
    """Consume verified HIGH ``POLICY_CHANGE`` approval, persist dispositions, and unlock DR locks atomically."""
    apply_policy_v9(db)
    rev_check = db.execute("SELECT value FROM meta WHERE key = 'policy_revision'").fetchone()
    live_rev = int(rev_check[0]) if rev_check is not None else 0
    trust_row = db.execute("SELECT generation FROM trust WHERE id = 1").fetchone()
    live_trust = int(trust_row[0]) if trust_row is not None else 1
    if live_trust != trust_generation:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "stale trust_generation")
    receipt = approvals.consume_approval(
        db,
        approval,
        store_id=store_id,
        trust_generation=live_trust,
        signer_id=signer_id,
        channel=channel,
        now=now,
        new_sign_count=new_sign_count,
        terminal_eligible=False,
    )
    _ = live_rev
    stamp = utc_timestamp(now)
    for ref in reapplied_revocations:
        insert_skill_revocation(
            db,
            skill_id=ref.skill_id,
            revision_epoch=ref.revision_epoch,
            revision=ref.revision,
            digest=ref.digest,
            reason="dr_reconcile",
            approval_id=receipt.approval_id,
            now=now,
        )
    quarantine_digs = sorted({r.digest for r in reapplied_quarantines} | set(reapplied_quarantined_digests))
    for q_dig in quarantine_digs:
        if db.execute("SELECT 1 FROM quarantine WHERE digest = ?", (q_dig,)).fetchone() is None:
            q_intent_id = new_id()
            db.execute(
                "INSERT INTO intents (intent_id, kind, payload, created_at) VALUES (?, 'quarantine', ?, ?)",
                (q_intent_id, canonical_json({"digest": q_dig}), stamp),
            )
            db.execute(
                "INSERT OR IGNORE INTO quarantine (digest, intent_id) VALUES (?, ?)",
                (q_dig, q_intent_id),
            )

    apply_lesson_answers(db, lessons, approval_id=receipt.approval_id, stamp=stamp)
    settle_published(db, approval.owner_id, published, stamp=stamp)
    details = digests_by_ref or {}
    for ref in confirmed_active_refs:
        if query_skill_revoked(
            db,
            skill_id=ref.skill_id,
            revision_epoch=ref.revision_epoch,
            revision=ref.revision,
            digest=ref.digest,
        ) or db.execute("SELECT 1 FROM skill_revocations WHERE digest = ?", (ref.digest,)).fetchone() is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "confirmed active skill is revoked in policy")
        l1_d, r_digs = details.get(ref, ("", ()))
        check_digs = [ref.digest, *([l1_d] if l1_d else []), *r_digs]
        for dig in check_digs:
            if db.execute("SELECT 1 FROM quarantine WHERE digest = ?", (dig,)).fetchone() is not None:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "confirmed active skill digest is quarantined in policy")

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
        l1_d, r_digs = details.get(ref, ("", ()))
        check_digs = [ref.digest, *([l1_d] if l1_d else []), *r_digs]
        if any(
            db.execute("SELECT 1 FROM quarantine WHERE digest = ?", (d,)).fetchone() is not None for d in check_digs
        ):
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


class PolicySkillMixin(PolicySkillPromotionMixin):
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
        db = self._read()  # type: ignore[attr-defined]
        if query_skill_revoked(db, skill_id=skill_id, revision_epoch=revision_epoch, revision=revision, digest=digest):
            return True
        return any(r.digest == digest for r in query_skill_revocations(db))

    def list_skill_revocations(self: object) -> tuple[SkillRevocationRecord, ...]:
        return query_skill_revocations(self._read())  # type: ignore[attr-defined]

    def list_skill_block_reconcile_locks(self: object) -> tuple[SkillBlockReconcileLockRecord, ...]:
        return query_dr_locks(self._read())  # type: ignore[attr-defined]

    def is_skill_serving_blocked_by_dr_lock(self: object, live_restore_epoch: int) -> bool:
        locks = query_dr_locks(self._read())  # type: ignore[attr-defined]
        return check_dr_lock_rows(locks, live_restore_epoch)

    reconcile_digest = staticmethod(compute_skill_reconcile_manifest_digest)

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
        reapplied_revocations: Iterable[SkillRef] = (),
        reapplied_quarantines: Iterable[SkillRef] = (),
        reapplied_quarantined_digests: Iterable[str] = (),
        confirmed_active_refs: Iterable[SkillRef] = (),
        lessons: Sequence[LessonDisposition] = (),
        shown_digest: str | None = None,
        published: Collection[str] | None = None,
    ) -> tuple[SkillBlockReconcileLockRecord, ...]:
        if not is_strict_int(base_restore_epoch) or base_restore_epoch < 0:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        if expected_restore_epoch is not None and base_restore_epoch != expected_restore_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale restore_epoch")
        if base_policy_revision != self.policy_revision():  # type: ignore[attr-defined]
            raise BrainError(ErrorCode.REVISION_CONFLICT, "stale policy_revision")
        require_sha256_digest(snapshot_coverage_digest)
        policy_root = getattr(self, "_root", None)
        expected_store_db = getattr(policy_root, "store_db", None)
        expected_db_path = expected_store_db if isinstance(expected_store_db, Path) else None
        expected_root = policy_root if hasattr(policy_root, "restore_epoch_path") else None
        canon_db = resolve_canonical_live_store_db(store, expected_store_db=expected_db_path)
        live_epoch, store_refs, digests_by_ref = read_live_store_snapshot_details(
            store,
            expected_store_id=self._store_id,  # type: ignore[attr-defined]
            expected_store_db=expected_db_path,
            expected_root=expected_root,
        )
        if base_restore_epoch != live_epoch:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "base_restore_epoch does not match live store")
        def _su(items: Iterable[SkillRef]) -> tuple[SkillRef, ...]:
            return tuple(sorted(set(items), key=lambda r: (r.skill_id, r.revision_epoch, r.revision, r.digest)))

        rev_tup, quar_tup, act_tup = _su(reapplied_revocations), _su(reapplied_quarantines), _su(confirmed_active_refs)
        qdig_tup = tuple(sorted({require_sha256_digest(d) for d in reapplied_quarantined_digests}))
        rev_s, quar_s, act_s = set(rev_tup), set(quar_tup), set(act_tup)
        if (rev_s & quar_s) or (rev_s & act_s) or (quar_s & act_s):
            raise BrainError(ErrorCode.INVALID_INPUT, "reconcile dispositions must be disjoint")
        if (rev_s | quar_s | act_s) != set(store_refs):
            raise BrainError(
                ErrorCode.REVISION_CONFLICT,
                "reconcile dispositions must classify 100% of snapshot skill refs",
            )
        all_known_digs = {r.digest for r in store_refs}
        for l1_d, r_digs in digests_by_ref.values():
            all_known_digs.add(l1_d)
            all_known_digs.update(r_digs)
        all_known_digs.update(answer.lesson.body_digest for answer in lessons)
        if not set(qdig_tup).issubset(all_known_digs):
            raise BrainError(ErrorCode.INVALID_INPUT, "quarantined digest does not belong to the snapshot")
        expected_cov = compute_skill_reconcile_manifest_digest(
            store_refs=store_refs,
            reapplied_revocations=rev_tup,
            reapplied_quarantines=quar_tup,
            reapplied_quarantined_digests=qdig_tup,
            confirmed_active_refs=act_tup,
            lessons=lessons,
            shown_digest=shown_digest,
            published=published,
        )
        if snapshot_coverage_digest != expected_cov:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "snapshot_coverage_digest does not match reconcile manifest")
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
        epoch_root = expected_root if expected_root is not None else canon_db.parent
        with hold_live_store_snapshot_lock(canon_db) as snap_conn:
            with self._authority_tx() as db:  # type: ignore[attr-defined]
                c_intents = int(db.execute("SELECT COUNT(*) FROM intents").fetchone()[0])
                c_signers = int(db.execute("SELECT COUNT(*) FROM signer").fetchone()[0])
                c_locks = int(db.execute("SELECT COUNT(*) FROM accounting_locks").fetchone()[0])
                acct_row = db.execute("SELECT value FROM meta WHERE key = 'accounting_revision'").fetchone()
                cur_rev = c_intents + c_signers + c_locks + (int(acct_row[0]) if acct_row is not None else 0)
                if cur_rev != base_policy_revision:
                    raise BrainError(ErrorCode.REVISION_CONFLICT, "stale policy_revision")
                tx_epoch, tx_refs, tx_digests = extract_live_store_snapshot_from_conn(
                    snap_conn,
                    expected_store_id=self._store_id,  # type: ignore[attr-defined]
                    epoch_root=epoch_root,
                )
                if tx_epoch != live_epoch or tx_refs != store_refs or tx_digests != digests_by_ref:
                    raise BrainError(
                        ErrorCode.REVISION_CONFLICT,
                        "live store snapshot changed before skill DR reconcile commit",
                    )
                check_lessons_unchanged(snap_conn, lessons)
                return apply_reconcile_skill_blocks_in_tx(
                    db,
                    store_refs=store_refs,
                    digests_by_ref=digests_by_ref,
                    reapplied_revocations=rev_tup,
                    reapplied_quarantines=quar_tup,
                    reapplied_quarantined_digests=qdig_tup,
                    confirmed_active_refs=act_tup,
                    lessons=lessons,
                    published=published,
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

    def consume_approval_and_open_skill_activation_grant(
        self: object,
        *,
        approval: ApprovalMessage,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        scope: str,
        repo_key: str,
        expected_restore_epoch: int,
        base_ref: SkillRef | None,
        intent_id: str,
        grant_action: str = "skill_activate",
    ) -> SkillActivationGrantRecord:
        if grant_action == "skill_activate" and approval.action is not ApprovalAction.SKILL_ACTIVATE:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval action does not match skill_activate grant")
        if grant_action == "reject" and approval.action is not ApprovalAction.REJECT:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval action does not match reject grant")
        if grant_action not in {"skill_activate", "reject"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "grant_action must be 'skill_activate' or 'reject'")
        with self._authority_tx() as db:  # type: ignore[attr-defined]
            now = self._now()  # type: ignore[attr-defined]
            receipt = approvals.consume_approval(
                db,
                approval,
                store_id=self._store_id,  # type: ignore[attr-defined]
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                signer_id=signer_id,
                channel=channel,
                now=now,
                new_sign_count=new_sign_count,
                terminal_eligible=False,
            )
            return open_skill_activation_grant_in_tx(
                db,
                approval_id=receipt.approval_id,
                ref=ref,
                family_id=family_id,
                variant_key=variant_key,
                scope=scope,
                repo_key=repo_key,
                trust_generation=self.trust_generation(),  # type: ignore[attr-defined]
                expected_restore_epoch=expected_restore_epoch,
                signer_id=signer_id,
                base_ref=base_ref,
                intent_id=intent_id,
                now=now,
                grant_action=grant_action,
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
        expected_restore_epoch: int,
        signer_id: str | None,
        base_ref: SkillRef | None,
        intent_id: str,
        grant_action: str = "skill_activate",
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
                expected_restore_epoch=expected_restore_epoch,
                signer_id=signer_id,
                base_ref=base_ref,
                intent_id=intent_id,
                now=self._now(),  # type: ignore[attr-defined]
                grant_action=grant_action,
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

    def is_signer_active(self: object, signer_id: str) -> bool:
        rec = approvals.read_signer(self._read(), signer_id)  # type: ignore[attr-defined]
        return rec is not None and not rec.revoked


__all__ = [
    "POLICY_V9_TABLES",
    "PolicySkillMixin",
    "SkillActivationGrantRecord",
    "SkillBlockReconcileLockRecord",
    "SkillPolicyRestoreStageHook",
    "SkillRevocationRecord",
    "apply_policy_v10",
    "apply_policy_v9",
    "apply_reconcile_skill_blocks_in_tx",
    "carry_forward_skill_policy_from_live",
    "check_dr_lock_rows",
    "compute_skill_reconcile_manifest_digest",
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
