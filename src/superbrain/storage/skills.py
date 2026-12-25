"""SP3-2 / SP3-3 skill storage adapter over ``store v12``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import cast

from superbrain.core._kernel_skills import extract_sections_strict
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.ids import new_id
from superbrain.core.kernel import (
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.ports.kernel import KernelTx
from superbrain.storage._policy_skills import (
    compute_skill_reconcile_manifest_digest,
    compute_snapshot_skill_coverage_digest,
)
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage._skill_delivery_store import SkillDeliveryMixin
from superbrain.storage._skill_models import (
    HEAD_COLS,
    REV_COLS,
    SkillHeadRow,
    SkillRevisionRow,
    StoredSkillResourceMeta,
    db_of,
    decode_head_row,
    decode_revision_row,
    encode_sections_json,
    txn_of,
)
from superbrain.storage._skill_ops import (
    activate_pending_in_tx,
    delete_pin_in_tx,
    get_pin_in_tx,
    insert_revision_and_update_head,
    is_intent_applied_in_tx,
    next_revision_number_in_tx,
    read_revision_by_ref_in_tx,
    reject_pending_in_tx,
    upsert_pin_in_tx,
)
from superbrain.storage._skill_queries import SkillPromotionStoreMixin, SkillQueryMixin, verify_closure_blobs_in_tx
from superbrain.storage._skill_restore import (
    PIN_COLS,
    SkillPinLossRecord,
    SkillPinRecord,
    SkillRestoreStageHook,
    decode_pin,
    has_table,
    is_skill_serving_blocked_by_dr_lock,
)
from superbrain.storage._skill_usage_store import SkillUsageMixin, record_skill_usage_event_in_db
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store


def _derive_strict_sections_json(
    skill_md_bytes: bytes,
    sections: Mapping[str, str | None] | None,
) -> str | None:
    """Derive ``sections_json`` strictly when ``sections`` is omitted, returning ``None`` on ambiguity."""
    if sections is not None:
        return encode_sections_json(sections)
    try:
        parsed = extract_sections_strict(skill_md_bytes.decode("utf-8"))
    except BrainError as exc:
        if exc.code is ErrorCode.REVISION_CONFLICT:
            return None
        raise
    return encode_sections_json(parsed)


class SkillStore(SkillPromotionStoreMixin, SkillDeliveryMixin, SkillUsageMixin, SkillQueryMixin):
    """Storage repository for skill families, immutable revisions, heads, pins & outcomes over ``store v12``."""

    def __init__(self, store: Store, policy: PolicyStore) -> None:
        self._store = store
        self._policy = policy

    def current_restore_epoch(self) -> int:
        return read_restore_epoch(self._store.root, schema_version=self._store.schema_version)

    def _read_conn(self) -> sqlite3.Connection:
        self._store._check()
        return open_readonly(self._store.root.store_db)

    def list_all_refs(self) -> tuple[SkillRef, ...]:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_revisions"):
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
            conn.close()

    def get_status_by_ref(self, ref: SkillRef) -> SkillStatus | None:
        if self._policy.is_skill_revoked(
            skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
        ):
            return SkillStatus.REVOKED
        if self._policy.is_quarantined(ref.digest):
            return SkillStatus.QUARANTINED
        conn = self._read_conn()
        try:
            row = conn.execute(
                "SELECT status, l1_ref, resources_json FROM skill_revisions "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
            ).fetchone()
            if row is None:
                return None
            if self._policy.is_quarantined(str(row[1])) or any(
                self._policy.is_quarantined(str(item.get("digest", ""))) for item in json.loads(str(row[2]))
            ):
                return SkillStatus.QUARANTINED
            return SkillStatus(str(row[0]))
        finally:
            conn.close()

    def tx_read_revision_by_ref(self, tx: KernelTx, ref: SkillRef) -> SkillRevisionRow | None:
        return read_revision_by_ref_in_tx(db_of(tx), ref)

    def tx_get_pin(self, tx: KernelTx, *, repo_id: str, family_id: str) -> SkillPinRecord | None:
        return get_pin_in_tx(db_of(tx), repo_id=repo_id, family_id=family_id)

    def read_revision_by_ref(self, ref: SkillRef) -> SkillRevisionRow | None:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_revisions"):
                return None
            row = conn.execute(
                f"SELECT {REV_COLS} FROM skill_revisions "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
            ).fetchone()
            return None if row is None else decode_revision_row(tuple(row))
        finally:
            conn.close()

    def read_revision_content(
        self, ref: SkillRef, *, now: datetime, include_resources: bool = True
    ) -> tuple[bytes, dict[str, bytes]]:
        """Read ``SKILL.md`` and (optionally) held resource blobs for ``ref`` via ``cas.read_held``."""
        rev = self.read_revision_by_ref(ref)
        if rev is None:
            raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
        if (
            self._policy.is_skill_revoked(
                skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
            )
            or self._policy.is_quarantined(ref.digest)
            or self._policy.is_quarantined(rev.l1_ref)
            or any(self._policy.is_quarantined(r.digest) for r in rev.resources)
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "skill SKILL.md blob missing or redacted")
        with self._store.transaction() as txn:
            skill_md_bytes = txn.read_held_blob(rev.l1_ref, holder_kind="event", holder_id=rev.l1_holder_id, now=now)
            if skill_md_bytes is None:
                raise BrainError(ErrorCode.NOT_FOUND, "skill SKILL.md blob missing or redacted")
            res_bytes: dict[str, bytes] = {}
            if include_resources:
                for res in rev.resources:
                    raw_res = txn.read_held_blob(res.digest, holder_kind="event", holder_id=res.holder_id, now=now)
                    if raw_res is None:
                        raise BrainError(ErrorCode.NOT_FOUND, "skill resource blob missing or redacted")
                    res_bytes[res.relpath] = raw_res
            return skill_md_bytes, res_bytes

    def tx_next_revision_number(self, tx: KernelTx, *, family_id: str) -> int:
        return next_revision_number_in_tx(db_of(tx), family_id)

    def next_revision_number(self, db: sqlite3.Connection, *, family_id: str) -> int:
        return next_revision_number_in_tx(db, family_id)

    def list_heads_in_scope(
        self, *, owner_id: str, repo_id: str
    ) -> tuple[tuple[SkillRef, str, str], ...]:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_revisions"):
                return ()
            rows = conn.execute(
                "SELECT r.skill_id, r.revision_epoch, r.revision, r.digest, r.family_id, "
                "r.title, r.l0_summary, r.l1_ref, r.resources_json "
                "FROM skill_heads AS h "
                "JOIN skill_revisions AS r "
                "  ON r.skill_id = h.head_skill_id AND r.revision_epoch = h.head_revision_epoch "
                " AND r.revision = h.head_revision AND r.digest = h.head_digest "
                "WHERE r.owner_id = ? AND (r.scope = 'owner' OR (r.scope = 'project' AND r.repo_key = ?)) "
                "  AND r.status = 'active'",
                (owner_id, repo_id),
            ).fetchall()
            out: list[tuple[SkillRef, str, str]] = []
            for r in rows:
                sref = SkillRef(
                    skill_id=str(r[0]),
                    revision_epoch=int(str(r[1])),
                    revision=int(str(r[2])),
                    digest=str(r[3]),
                )
                if self._policy.is_skill_revoked(
                    skill_id=sref.skill_id, revision_epoch=sref.revision_epoch,
                    revision=sref.revision, digest=sref.digest,
                ) or self._policy.is_quarantined(sref.digest) or self._policy.is_quarantined(str(r[7])):
                    continue
                if any(self._policy.is_quarantined(str(it.get("digest", ""))) for it in json.loads(str(r[8]))):
                    continue
                out.append((sref, str(r[4]), f"{r[5]} {r[6]}"))
            return tuple(out)
        finally:
            conn.close()

    def create_and_activate_revision(
        self,
        *,
        ref: SkillRef,
        family_id: str,
        variant_key: str,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        source: SkillSource,
        title: str,
        l0_summary: str,
        skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str]],
        tags: Sequence[str],
        capabilities: Sequence[str],
        principal_id: str,
        approval_id: str,
        now: datetime,
        base_ref: SkillRef | None = None,
        sections: Mapping[str, str | None] | None = None,
    ) -> None:
        stamp = utc_timestamp(now)
        sections_json = _derive_strict_sections_json(skill_md_bytes, sections)
        self._store.cas.put(skill_md_bytes)
        l1_ref = digest_bytes(skill_md_bytes)
        l1_holder_id = new_id()
        res_meta: list[dict[str, object]] = []
        res_blobs: list[tuple[str, str]] = []
        for item in resources:
            relpath, raw_res, mime = item[0], item[1], item[2]
            is_exec = bool(item[3]) if len(item) > 3 else False
            self._store.cas.put(raw_res)
            rdig = digest_bytes(raw_res)
            rhid = new_id()
            res_meta.append(
                {
                    "relpath": relpath, "digest": rdig, "holder_id": rhid,
                    "mime_type": mime, "size_bytes": len(raw_res), "executable": is_exec,
                }
            )
            res_blobs.append((rdig, rhid))

        with self._store.transaction() as txn:
            txn.hold(l1_ref, "event", l1_holder_id, RetentionClass.DURABLE, None)
            for rdig, rhid in res_blobs:
                txn.hold(rdig, "event", rhid, RetentionClass.DURABLE, None)
            insert_revision_and_update_head(
                txn.db,
                ref=ref,
                family_id=family_id,
                variant_key=variant_key,
                owner_id=owner_id,
                scope=scope,
                repo_key=repo_key,
                source=source,
                status=SkillStatus.ACTIVE,
                title=title,
                l0_summary=l0_summary,
                l1_ref=l1_ref,
                l1_holder_id=l1_holder_id,
                res_meta=res_meta,
                tags=tags,
                capabilities=capabilities,
                base_ref=base_ref,
                high_risk=False,
                indirect_command=False,
                principal_id=principal_id,
                approval_id=approval_id,
                stamp=stamp,
                sections_json=sections_json,
            )

    def _hold_revision_blob(self, tx: object, raw: bytes, *, holder_id: str) -> str:
        if hasattr(tx, "hold_blob"):
            return cast(KernelTx, tx).hold_blob(raw, holder_id=holder_id, retention=RetentionClass.DURABLE)
        dig = self._store.cas.put(raw)
        txn_of(tx).hold(dig, "event", holder_id, RetentionClass.DURABLE, None)
        return dig

    def tx_create_revision(
        self,
        tx: object,
        *,
        skill_id: str,
        family_id: str,
        variant_key: str,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        source: SkillSource,
        status: SkillStatus,
        title: str,
        l0_summary: str,
        skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str, bool]] | Sequence[tuple[str, bytes, str]],
        tags: Sequence[str],
        capabilities: Sequence[str],
        closure_digest: str,
        base_ref: SkillRef | None,
        high_risk: bool,
        indirect_command: bool,
        principal_id: str,
        now: datetime,
        fixed_revision: int | None = None,
        expected_base_head_ref: SkillRef | None = None,
        expected_base_scope: SkillScope | None = None,
        expected_base_repo_key: str | None = None, expected_base_variant_key: str | None = None,
        sections: Mapping[str, str | None] | None = None, approval_id: str | None = None,
    ) -> SkillRef:
        """Hold pre-staged CAS blobs inside ``tx`` and insert skill revision + head."""
        db = db_of(tx)
        sections_json = _derive_strict_sections_json(skill_md_bytes, sections)
        l1_holder_id = new_id()
        l1_ref = self._hold_revision_blob(tx, skill_md_bytes, holder_id=l1_holder_id)
        res_meta: list[dict[str, object]] = []
        for item in resources:
            relpath, raw_res, mime = item[0], item[1], item[2]
            is_exec = bool(item[3]) if len(item) > 3 else False
            rhid = new_id()
            rdig = self._hold_revision_blob(tx, raw_res, holder_id=rhid)
            res_meta.append(
                {
                    "relpath": relpath, "digest": rdig, "holder_id": rhid,
                    "mime_type": mime, "size_bytes": len(raw_res), "executable": is_exec,
                }
            )
        crashpoint("skill.after_cas_stage_before_commit")
        epoch = self.current_restore_epoch()
        rev_num = fixed_revision if fixed_revision is not None else next_revision_number_in_tx(db, family_id)
        ref = SkillRef(skill_id=skill_id, revision_epoch=epoch, revision=rev_num, digest=closure_digest)
        insert_revision_and_update_head(
            db,
            ref=ref,
            family_id=family_id,
            variant_key=variant_key,
            owner_id=owner_id,
            scope=scope,
            repo_key=repo_key,
            source=source,
            status=status,
            title=title,
            l0_summary=l0_summary,
            l1_ref=l1_ref,
            l1_holder_id=l1_holder_id,
            res_meta=res_meta,
            tags=tags,
            capabilities=capabilities,
            base_ref=base_ref,
            high_risk=high_risk,
            indirect_command=indirect_command,
            principal_id=principal_id,
            approval_id=approval_id,
            stamp=utc_timestamp(now),
            sections_json=sections_json,
            expected_base_head_ref=expected_base_head_ref,
            expected_base_scope=expected_base_scope,
            expected_base_repo_key=expected_base_repo_key, expected_base_variant_key=expected_base_variant_key,
        )
        return ref

    def activate_pending_revision(
        self,
        *,
        ref: SkillRef,
        approval_id: str,
        now: datetime,
        intent_id: str | None = None,
        expected_base_ref: SkillRef | None = None,
    ) -> SkillRevisionRow:
        """Verify live CAS closure & promote ``pending_approval`` revision to ``active`` atomically."""
        stamp = utc_timestamp(now)
        with self._store.transaction() as txn:
            rev = read_revision_by_ref_in_tx(txn.db, ref)
            if rev is None:
                raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
            already_committed = (
                intent_id is not None
                and is_intent_applied_in_tx(txn.db, intent_id)
                and rev.status is SkillStatus.ACTIVE
            )
            if not already_committed:
                verify_closure_blobs_in_tx(txn, rev=rev, expected_digest=ref.digest, now=now)
            return activate_pending_in_tx(
                txn.db, ref=ref, approval_id=approval_id, stamp=stamp,
                intent_id=intent_id, expected_base_ref=expected_base_ref,
            )

    def reject_pending_revision(
        self, *, ref: SkillRef, now: datetime, intent_id: str | None = None
    ) -> SkillRevisionRow:
        with self._store.transaction() as txn:
            return reject_pending_in_tx(txn.db, ref=ref, stamp=utc_timestamp(now), intent_id=intent_id)

    def tx_is_intent_applied(self, tx: KernelTx, intent_id: str) -> bool:
        return is_intent_applied_in_tx(db_of(tx), intent_id)

    def is_intent_applied(self, intent_id: str) -> bool:
        conn = self._read_conn()
        try:
            return has_table(conn, "applied_intents") and is_intent_applied_in_tx(conn, intent_id)
        finally:
            conn.close()

    def tx_pin_family_for_repo(
        self,
        tx: KernelTx,
        *,
        repo_id: str,
        family_id: str,
        ref: SkillRef,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        variant_key: str,
        principal_id: str,
        now: datetime,
    ) -> SkillPinRecord:
        return upsert_pin_in_tx(
            db_of(tx),
            repo_id=repo_id,
            family_id=family_id,
            ref=ref,
            owner_id=owner_id,
            scope=scope,
            repo_key=repo_key,
            variant_key=variant_key,
            principal_id=principal_id,
            stamp=utc_timestamp(now),
        )

    def tx_unpin_family_for_repo(
        self, tx: KernelTx, *, repo_id: str, family_id: str, principal_id: str, now: datetime
    ) -> SkillRef | None:
        return delete_pin_in_tx(
            db_of(tx),
            repo_id=repo_id,
            family_id=family_id,
            principal_id=principal_id,
            stamp=utc_timestamp(now),
        )

    def tx_acknowledge_pin_loss_for_repo(
        self, tx: KernelTx, *, repo_id: str, family_id: str, principal_id: str, now: datetime
    ) -> SkillRef | None:
        return delete_pin_in_tx(
            db_of(tx),
            repo_id=repo_id,
            family_id=family_id,
            principal_id=principal_id,
            stamp=utc_timestamp(now),
        )

    def pin_family(
        self,
        *,
        repo_id: str,
        family_id: str,
        ref: SkillRef,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        variant_key: str,
        principal_id: str,
        now: datetime,
    ) -> SkillPinRecord:
        stamp = utc_timestamp(now)
        with self._store.transaction() as txn:
            return upsert_pin_in_tx(
                txn.db,
                repo_id=repo_id,
                family_id=family_id,
                ref=ref,
                owner_id=owner_id,
                scope=scope,
                repo_key=repo_key,
                variant_key=variant_key,
                principal_id=principal_id,
                stamp=stamp,
            )

    def list_pins(self, *, repo_id: str | None = None) -> tuple[SkillPinRecord, ...]:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_pins"):
                return ()
            if repo_id is None:
                rows = conn.execute(f"SELECT {PIN_COLS} FROM skill_pins ORDER BY repo_id, family_id").fetchall()
            else:
                rows = conn.execute(
                    f"SELECT {PIN_COLS} FROM skill_pins WHERE repo_id = ? ORDER BY family_id",
                    (repo_id,),
                ).fetchall()
            return tuple(decode_pin(tuple(r)) for r in rows)
        finally:
            conn.close()

    def get_pin(self, *, repo_id: str, family_id: str) -> SkillPinRecord | None:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_pins"):
                return None
            row = conn.execute(
                f"SELECT {PIN_COLS} FROM skill_pins WHERE repo_id = ? AND family_id = ?",
                (repo_id, family_id),
            ).fetchone()
            return None if row is None else decode_pin(tuple(row))
        finally:
            conn.close()

    def record_standalone_usage_event(
        self, *, delivery_id: str | None, principal_id: str, owner_id: str, repo_id: str,
        harness_id: str, task_id: str | None, ref: SkillRef, level: str,
        local_file_excluded: bool, detail: dict[str, object], now: datetime,
    ) -> None:
        with self._store.transaction() as txn:
            record_skill_usage_event_in_db(
                txn.db, delivery_id=delivery_id, principal_id=principal_id, owner_id=owner_id,
                repo_id=repo_id, harness_id=harness_id, os_name=self.os_name, task_id=task_id, ref=ref, level=level,
                read_mode=None, served_receipt_id=None, outcome_id=None,
                local_file_excluded=local_file_excluded, detail=detail, now=now,
            )

    @property
    def os_name(self) -> str:
        return self._store._os.traits.platform

    def list_owner_variant_revisions(
        self, *, owner_id: str, group_id: str, variant_key: str
    ) -> tuple[SkillRevisionRow, ...]:
        conn = self._read_conn()
        try:
            if not has_table(conn, "skill_revisions"):
                return ()
            rows = conn.execute(
                f"SELECT {REV_COLS} FROM skill_revisions "
                "WHERE owner_id = ? AND family_id = ? AND variant_key = ? AND scope = 'owner' "
                "ORDER BY revision_epoch ASC, revision ASC",
                (owner_id, group_id, variant_key),
            ).fetchall()
            return tuple(decode_revision_row(tuple(r)) for r in rows)
        finally:
            conn.close()


__all__ = [
    "HEAD_COLS",
    "SkillHeadRow",
    "SkillPinLossRecord",
    "SkillPinRecord",
    "SkillRestoreStageHook",
    "SkillRevisionRow",
    "SkillStore",
    "StoredSkillResourceMeta",
    "compute_skill_reconcile_manifest_digest",
    "compute_snapshot_skill_coverage_digest",
    "db_of",
    "decode_head_row",
    "is_skill_serving_blocked_by_dr_lock",
]
