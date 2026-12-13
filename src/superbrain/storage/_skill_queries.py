"""Query, ancestor-lineage, closure-verification & delivery-source helpers for ``SkillStore``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TypeVar

from superbrain.core._kernel_skills import compute_skill_closure_digest
from superbrain.core.canonical import canonical_digest, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import LineageRef, ObjectRef, SkillRef, SkillScope, SkillStatus
from superbrain.ports import skills as _sp
from superbrain.ports.kernel import KernelTx
from superbrain.storage import _skill_models as _sm
from superbrain.storage import _skill_ops as _so
from superbrain.storage._skill_delivery_store import SkillCandidateRow
from superbrain.storage._skill_models import SkillRevisionRow, db_of
from superbrain.storage._skill_restore import PIN_LOSS_COLS, SkillPinLossRecord, decode_pin_loss, has_table
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.store import Store


def verify_closure_blobs_in_tx(
    txn: object,
    *,
    rev: SkillRevisionRow,
    expected_digest: str,
    now: datetime,
) -> None:
    """Verify live CAS held blobs for ``SKILL.md`` and every resource match ``expected_digest``."""
    read_held = txn.read_held_blob  # type: ignore[attr-defined]
    skill_md_bytes = read_held(rev.l1_ref, holder_kind="event", holder_id=rev.l1_holder_id, now=now)
    if skill_md_bytes is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill SKILL.md blob missing or redacted")
    res_pairs: list[tuple[str, bytes]] = []
    for res in rev.resources:
        raw_res = read_held(res.digest, holder_kind="event", holder_id=res.holder_id, now=now)
        if raw_res is None:
            raise BrainError(ErrorCode.NOT_FOUND, "skill resource blob missing or redacted")
        res_pairs.append((res.relpath, raw_res))
    computed_digest, _ = compute_skill_closure_digest(skill_md_bytes, res_pairs)
    if computed_digest != expected_digest:
        ver_entries = sorted(
            [("SKILL.md", digest_bytes(skill_md_bytes)), *((n, digest_bytes(b)) for n, b in res_pairs)]
        )
        ver_digest = canonical_digest(
            "skill_version",
            {"skill_id": rev.ref.skill_id, "resources": [{"name": n, "digest": d} for n, d in ver_entries]},
        )
        if ver_digest != expected_digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "skill closure digest mismatch")


def is_revision_head_in_db(db: sqlite3.Connection, ref: SkillRef) -> bool:
    if not has_table(db, "skill_revisions") or not has_table(db, "skill_heads"):
        return False
    rev = _so.read_revision_by_ref_in_tx(db, ref)
    if rev is None or rev.status is not SkillStatus.ACTIVE:
        return False
    head = _so.read_head_row_in_tx(
        db, family_id=rev.family_id, variant_key=rev.variant_key, scope=rev.scope, repo_key=rev.repo_key
    )
    return head is not None and head.active_ref == ref


def list_skill_ancestors_in_db(
    db: sqlite3.Connection, ref: SkillRef
) -> tuple[tuple[SkillRevisionRow, ...], bool]:
    """Walk ``ref`` across ``base_ref`` and approved ``skill_variant_merges`` sources."""
    chain, missing, _ = _sm.collect_transitive_ancestors_sql(db, ref)
    return chain, missing


def skill_lineage_sources_for_ref(
    db: sqlite3.Connection, ref: SkillRef
) -> tuple[frozenset[LineageRef], bool]:
    """Resolve provenance ``LineageRef`` set for ``ref`` and all ancestors (Case 97)."""
    chain, missing = list_skill_ancestors_in_db(db, ref)
    if not chain:
        return frozenset(), True
    sources: set[LineageRef] = set()
    unknown = missing
    for anc in chain:
        if anc.scope is SkillScope.PROJECT and anc.repo_key:
            sources.add(
                LineageRef(
                    owner_id=anc.owner_id,
                    repo_id=anc.repo_key,
                    source=ObjectRef(
                        kind="skill",
                        id=anc.ref.skill_id,
                        revision_epoch=anc.ref.revision_epoch,
                        revision=anc.ref.revision,
                        digest=anc.ref.digest,
                    ),
                )
            )
    return frozenset(sources), unknown


def read_applied_skill_read_source_in_db(
    db: sqlite3.Connection, *, delivery_id: str, task_id: str, principal_id: str, ref: SkillRef,
) -> str | None:
    """Determine how ``ref`` was actually ACKed as read for ``(delivery_id, task_id, principal_id)``."""
    has_acks = has_table(db, "artifact_read_ack") and has_table(db, "artifact_send_attempt")
    if has_table(db, "skill_delivery_items"):
        in_deliv = db.execute(
            "SELECT 1 FROM skill_delivery_items "
            "WHERE delivery_id = ? AND skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ? LIMIT 1",
            (delivery_id, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest),
        ).fetchone()
        if in_deliv is not None:
            if has_acks:
                deliv_ack = db.execute(
                    "SELECT 1 FROM artifact_read_ack AS r "
                    "JOIN artifact_send_attempt AS a ON a.id = r.served_receipt_id "
                    "WHERE r.task_id = ? AND r.principal_id = ? AND a.delivery_id = ? AND a.artifact_kind = 'skill' "
                    "AND a.read_mode = 'delivery' AND a.artifact_id = ? AND a.revision_epoch = ? "
                    "AND a.revision = ? AND a.artifact_digest = ? LIMIT 1",
                    (task_id, principal_id, delivery_id, *ref.as_tuple()),
                ).fetchone()
                if deliv_ack is not None:
                    return "delivery"
            if has_table(db, "skill_usage_events"):
                for (raw_det,) in db.execute(
                    "SELECT detail_json FROM skill_usage_events WHERE level = 'read_ack' AND delivery_id = ? "
                    "AND principal_id = ? AND skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                    (delivery_id, principal_id, *ref.as_tuple()),
                ):
                    det = json.loads(str(raw_det)) if raw_det else {}
                    if not det.get("local_file_excluded") and det.get("read_mode") == "delivery":
                        return "delivery"
    if has_acks:
        exp_ack = db.execute(
            "SELECT 1 FROM artifact_read_ack AS r JOIN artifact_send_attempt AS a ON a.id = r.served_receipt_id "
            "WHERE r.task_id = ? AND r.principal_id = ? AND a.artifact_kind = 'skill' AND a.read_mode = 'explicit' "
            "AND a.artifact_id = ? AND a.revision_epoch = ? AND a.revision = ? AND a.artifact_digest = ? LIMIT 1",
            (task_id, principal_id, *ref.as_tuple()),
        ).fetchone()
        if exp_ack is not None:
            return "explicit"
    if has_table(db, "skill_usage_events"):
        for (raw_det,) in db.execute(
            "SELECT detail_json FROM skill_usage_events WHERE level = 'read_ack' AND principal_id = ? "
            "AND skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
            (principal_id, *ref.as_tuple()),
        ):
            det = json.loads(str(raw_det)) if raw_det else {}
            if (not det.get("local_file_excluded") and det.get("task_id") == task_id
                    and det.get("read_mode") == "explicit"):
                return "explicit"
    return None


class SkillQueryMixin:
    """Read/verification/lineage helpers mixed into ``SkillStore``."""

    _store: Store
    _policy: PolicyStore

    def _read_conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def _with_read_conn(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        conn = self._read_conn()
        try:
            return fn(conn)
        finally:
            conn.close()

    def is_revision_head(self, ref: SkillRef) -> bool:
        return self._with_read_conn(lambda c: is_revision_head_in_db(c, ref))

    def tx_is_revision_head(self, tx: KernelTx, ref: SkillRef) -> bool:
        return is_revision_head_in_db(db_of(tx), ref)

    def verify_revision_closure_intact(self, ref: SkillRef, *, now: datetime) -> bool:
        with self._store.transaction() as txn:
            rev = _so.read_revision_by_ref_in_tx(txn.db, ref)
            if rev is None:
                return False
            try:
                verify_closure_blobs_in_tx(txn, rev=rev, expected_digest=ref.digest, now=now)
                return True
            except BrainError:
                return False

    def _query_revisions(self, where_sql: str, params: tuple[object, ...]) -> tuple[SkillRevisionRow, ...]:
        def _q(c: sqlite3.Connection) -> tuple[SkillRevisionRow, ...]:
            if not has_table(c, "skill_revisions"):
                return ()
            rows = c.execute(f"SELECT {_sm.REV_COLS} FROM skill_revisions WHERE {where_sql}", params).fetchall()
            return tuple(_sm.decode_revision_row(tuple(r)) for r in rows)
        return self._with_read_conn(_q)

    def list_pending_revisions(self, *, owner_id: str) -> tuple[SkillRevisionRow, ...]:
        return self._query_revisions(
            "owner_id = ? AND status = 'pending_approval' "
            "ORDER BY created_at ASC, skill_id ASC, revision_epoch ASC, revision ASC", (owner_id,),
        )

    def list_revisions_by_skill_id(self, skill_id: str, *, owner_id: str) -> tuple[SkillRevisionRow, ...]:
        return self._query_revisions(
            "skill_id = ? AND owner_id = ? ORDER BY revision_epoch ASC, revision ASC", (skill_id, owner_id)
        )

    def read_revision_by_epoch_num(
        self, *, skill_id: str, revision_epoch: int, revision: int, owner_id: str
    ) -> SkillRevisionRow | None:
        rows = self._query_revisions(
            "skill_id = ? AND revision_epoch = ? AND revision = ? AND owner_id = ?",
            (skill_id, revision_epoch, revision, owner_id),
        )
        return rows[0] if rows else None

    def list_skill_ancestors(self, ref: SkillRef) -> tuple[tuple[SkillRevisionRow, ...], bool]:
        return self._with_read_conn(lambda c: list_skill_ancestors_in_db(c, ref))

    def skill_lineage_sources(self, ref: SkillRef) -> tuple[frozenset[LineageRef], bool]:
        return self._with_read_conn(lambda c: skill_lineage_sources_for_ref(c, ref))

    def tx_read_applied_skill_read_source(
        self, tx: KernelTx, *, delivery_id: str, task_id: str, principal_id: str, ref: SkillRef
    ) -> str | None:
        return read_applied_skill_read_source_in_db(
            db_of(tx), delivery_id=delivery_id, task_id=task_id, principal_id=principal_id, ref=ref
        )

    def _is_revision_blocked_in_policy(self, rev: SkillRevisionRow) -> bool:
        blocked = {SkillStatus.REVOKED, SkillStatus.QUARANTINED, SkillStatus.PENDING_APPROVAL, SkillStatus.REJECTED}
        if rev.status in blocked or self._policy.is_skill_revoked(
            skill_id=rev.ref.skill_id, revision_epoch=rev.ref.revision_epoch,
            revision=rev.ref.revision, digest=rev.ref.digest,
        ):
            return True
        if self._policy.is_quarantined(rev.ref.digest) or any(
            self._policy.is_quarantined(d) for d in (rev.l1_ref, *(r.digest for r in rev.resources))
        ):
            return True
        holders = (rev.l1_holder_id, *(r.holder_id for r in rev.resources))
        if any(self._policy.is_tombstoned("event", h) for h in holders):
            return True
        _ = RetentionClass.DURABLE
        return not (
            self._store.cas.blob_intact(rev.l1_ref)
            and all(self._store.cas.blob_intact(r.digest) for r in rev.resources)
        )

    def has_blocked_skill_ancestors(self, ref: SkillRef) -> bool:
        """Return True iff any contributing ancestor or evidence source is missing or blocked."""
        def _chk(c: sqlite3.Connection) -> bool:
            chain, missing, _ = _sm.collect_transitive_ancestors_sql(c, ref)
            if not chain or missing:
                return True
            root_owner = chain[0].owner_id
            if any(anc.owner_id != root_owner or self._is_revision_blocked_in_policy(anc) for anc in chain[1:]):
                return True
            ev_sources, ev_missing = _sm.read_skill_evidence_lineage_sql(c, ref)
            return ev_missing or any(
                self._policy.is_quarantined(ev.source.digest)
                or self._policy.is_tombstoned("evidence", ev.source.id)
                or self._policy.is_tombstoned("event", ev.source.id)
                for ev in ev_sources
            )
        return self._with_read_conn(_chk)

    def resolve_skill_source_for_egress(self, ref: LineageRef) -> bool:
        """``SourceResolver`` for ``source_kind == 'skill'`` (used by ``StoreSourceRestrictions``)."""
        if ref.source.kind != "skill" or ref.source.revision_epoch is None:
            return False
        try:
            from superbrain.storage._restore_epoch import read_restore_epoch

            ep = read_restore_epoch(self._store.root, schema_version=self._store.schema_version)
            if self._policy.is_skill_serving_blocked_by_dr_lock(ep):
                return False
        except BrainError:
            return False
        def _q(c: sqlite3.Connection) -> bool:
            if not has_table(c, "skill_revisions"):
                return False
            rows = c.execute(
                f"SELECT {_sm.REV_COLS} FROM skill_revisions "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (ref.source.id, ref.source.revision_epoch, ref.source.revision, ref.source.digest),
            ).fetchall()
            if len(rows) != 1:
                return False
            rev = _sm.decode_revision_row(tuple(rows[0]))
            if rev.owner_id != ref.owner_id or (rev.scope is SkillScope.PROJECT and rev.repo_key != ref.repo_id):
                return False
            return not self._is_revision_blocked_in_policy(rev)
        return self._with_read_conn(_q)

    def list_pin_losses(
        self, *, repo_id: str | None = None, include_resolved: bool = False
    ) -> tuple[SkillPinLossRecord, ...]:
        def _q(c: sqlite3.Connection) -> tuple[SkillPinLossRecord, ...]:
            if not has_table(c, "skill_pin_losses"):
                return ()
            parts, params = ([], []) if repo_id is None else (["repo_id = ?"], [repo_id])
            if not include_resolved:
                parts.append("resolved_at IS NULL")
            w_sql = ("WHERE " + " AND ".join(parts)) if parts else ""
            rows = c.execute(
                f"SELECT {PIN_LOSS_COLS} FROM skill_pin_losses {w_sql} "
                "ORDER BY repo_id, family_id, lost_skill_id, lost_revision_epoch, lost_revision",
                tuple(params),
            ).fetchall()
            return tuple(decode_pin_loss(tuple(r)) for r in rows)
        return self._with_read_conn(_q)

    def resolve_pin_loss(
        self, *, repo_id: str, family_id: str, lost_ref: SkillRef, principal_id: str, now: datetime
    ) -> None:
        stamp = utc_timestamp(now)
        with self._store.transaction() as txn:
            cur = txn.db.execute(
                "UPDATE skill_pin_losses SET resolved_at = ?, resolved_by_principal = ? "
                "WHERE repo_id = ? AND family_id = ? AND lost_skill_id = ? "
                "AND lost_revision_epoch = ? AND lost_revision = ? AND lost_digest = ? AND resolved_at IS NULL",
                (stamp, principal_id, repo_id, family_id, *lost_ref.as_tuple()),
            )
            if cur.rowcount != 1:
                raise BrainError(ErrorCode.NOT_FOUND, "unresolved skill pin loss not found")

    def tx_record_submission_outcome(
        self, tx: KernelTx, *, episode_id: str, owner_id: str, repo_id: str,
        principal_id: str, payload_json: str, now: datetime, checkout_id: str | None = None,
    ) -> None:
        raw_payload = json.loads(payload_json)
        if isinstance(raw_payload, dict) and checkout_id is not None:
            raw_payload = {**raw_payload, "_checkout_id": checkout_id}
            payload_json = json.dumps(raw_payload)
        db_of(tx).execute(
            "INSERT INTO skill_submission_outcomes "
            "(episode_id, owner_id, repo_id, principal_id, payload_json, created_at, checkout_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (episode_id, owner_id, repo_id, principal_id, payload_json, utc_timestamp(now), checkout_id),
        )

    def read_submission_outcome(
        self, episode_id: str, *, owner_id: str
    ) -> tuple[str, str | None, str, dict[str, object]] | None:
        def _q(c: sqlite3.Connection) -> tuple[str, str | None, str, dict[str, object]] | None:
            if not has_table(c, "skill_submission_outcomes"):
                return None
            row = c.execute(
                "SELECT s.repo_id, COALESCE(e.checkout_id, s.checkout_id), s.principal_id, s.payload_json "
                "FROM skill_submission_outcomes AS s LEFT JOIN episodes AS e ON e.episode_id = s.episode_id "
                "WHERE s.episode_id = ? AND s.owner_id = ?",
                (episode_id, owner_id),
            ).fetchone()
            if row is None or not isinstance(parsed := json.loads(str(row[3])), dict):
                return None
            raw_chk = parsed.pop("_checkout_id", None)
            chk = str(row[1]) if row[1] is not None else (None if raw_chk is None else str(raw_chk))
            return (str(row[0]), chk, str(row[2]), parsed)
        return self._with_read_conn(_q)


_T = TypeVar("_T")


class SkillPromotionStoreMixin:
    """Mixin extending ``SkillStore`` with SP4-4 promotion, merge, default, and dormant ops."""

    _with_read_conn: Callable[[Callable[[sqlite3.Connection], _T]], _T]

    def _fetch_one_decoded(
        self, table: str, cols: str, where: str, params: tuple[object, ...], dec: Callable[[tuple[object, ...]], _T]
    ) -> _T | None:
        def _q(c: sqlite3.Connection) -> _T | None:
            if not has_table(c, table):
                return None
            row = c.execute(f"SELECT {cols} FROM {table} WHERE {where}", params).fetchone()
            return None if row is None else dec(tuple(row))
        return self._with_read_conn(_q)

    def _fetch_many_decoded(
        self, table: str, cols: str, where: str, order: str,
        params: tuple[object, ...], dec: Callable[[tuple[object, ...]], _T],
    ) -> tuple[_T, ...]:
        def _q(c: sqlite3.Connection) -> tuple[_T, ...]:
            if not has_table(c, table):
                return ()
            rows = c.execute(f"SELECT {cols} FROM {table} WHERE {where} ORDER BY {order}", params).fetchall()
            return tuple(dec(tuple(r)) for r in rows)
        return self._with_read_conn(_q)

    def list_active_candidates_in_scope(self, *, owner_id: str, repo_id: str) -> tuple[SkillCandidateRow, ...]:
        """Apply owner-default and dormant-state filters on top of base candidate enumeration."""
        base_rows: tuple[SkillCandidateRow, ...] = super().list_active_candidates_in_scope(  # type: ignore[misc]
            owner_id=owner_id, repo_id=repo_id
        )
        pinned = dict(self.list_pins_for_repo(repo_id=repo_id))  # type: ignore[attr-defined]
        return self._with_read_conn(
            lambda c: _sm.filter_candidates_for_promotion_sql(
                c, base_rows, owner_id=owner_id, pinned_families=pinned
            )
        )

    def tx_record_skill_get_result(
        self, tx: KernelTx, *, result_id: str, task_id: str, delivery_id: str | None, owner_id: str,
        repo_id: str, principal_id: str, ref: SkillRef, level: str, read_mode: str, status: str,
        reason: str | None, now: datetime,
    ) -> None:
        """Record ``get_artifact`` result and refresh dormant timer on active owner deliveries."""
        super().tx_record_skill_get_result(  # type: ignore[misc]
            tx, result_id=result_id, task_id=task_id, delivery_id=delivery_id, owner_id=owner_id,
            repo_id=repo_id, principal_id=principal_id, ref=ref, level=level, read_mode=read_mode,
            status=status, reason=reason, now=now,
        )
        if status == "ok" and read_mode == "delivery" and delivery_id is not None and level in {"L1", "L2"}:
            _so.touch_active_owner_delivery_in_tx(
                db_of(tx), delivery_id=delivery_id, owner_id=owner_id, ref=ref, now_iso=utc_timestamp(now)
            )

    def list_scope_head_rows(
        self, *, owner_id: str, scope: SkillScope, repo_key: str | None = ""
    ) -> tuple[SkillRevisionRow, ...]:
        return self._with_read_conn(
            lambda c: _sm.list_scope_head_rows_sql(c, owner_id=owner_id, scope=scope.value, repo_key=repo_key)
        )

    def read_owner_default_variant(self, owner_id: str, group_id: str) -> str | None:
        return self._with_read_conn(
            lambda c: _sm.read_owner_default_variant_sql(c, owner_id=owner_id, group_id=group_id)
        )

    def read_raw_promotion_telemetry(self, owner_id: str, ref: SkillRef) -> tuple[
        tuple[tuple[str, str, str, str, str, str, str], ...],
        tuple[tuple[str, str | None, str, str, str, int, str, str], ...],
        tuple[int, int, int],
    ]:
        return self._with_read_conn(lambda c: _sm.read_raw_promotion_telemetry_sql(c, owner_id=owner_id, ref=ref))

    def read_variant_merge(self, proposal_id: str) -> _sp.SkillVariantMergeRecord | None:
        return self._fetch_one_decoded(
            "skill_variant_merges", _sm.MERGE_COLS, "proposal_id = ?", (proposal_id,), _sm.decode_variant_merge_row
        )

    def list_pending_variant_merges(self, owner_id: str) -> tuple[_sp.SkillVariantMergeRecord, ...]:
        return self._fetch_many_decoded(
            "skill_variant_merges", _sm.MERGE_COLS, "owner_id = ? AND status = 'pending_review'",
            "created_at, proposal_id", (owner_id,), _sm.decode_variant_merge_row,
        )

    def list_dormant_states(self, owner_id: str) -> tuple[_sp.SkillDormantStateRecord, ...]:
        return self._fetch_many_decoded(
            "skill_dormant_states", _sm.DORMANT_COLS, "owner_id = ?", "group_id, variant_key",
            (owner_id,), _sm.decode_dormant_state_row,
        )

    def read_default_proposal(self, proposal_id: str) -> _sp.SkillDefaultProposalRecord | None:
        return self._fetch_one_decoded(
            "skill_default_proposals", _sm.DEFAULT_PROP_COLS, "proposal_id = ?", (proposal_id,),
            _sm.decode_default_proposal_row,
        )

    def read_private_evidence(
        self, *, owner_id: str, repo_id: str, evidence_id: str
    ) -> tuple[str, str, str, str, str] | None:
        return self._with_read_conn(
            lambda c: _sm.read_private_evidence_sql(c, owner_id=owner_id, repo_id=repo_id, evidence_id=evidence_id)
        )

    def owner_evidence_ids(self, owner_id: str) -> frozenset[str]:
        return self._with_read_conn(lambda c: _sm.read_evidence_ids_for_owner_sql(c, owner_id))
    def read_skill_evidence_lineage(self, ref: SkillRef) -> tuple[tuple[LineageRef, ...], bool]:
        return self._with_read_conn(lambda c: _sm.read_skill_evidence_lineage_sql(c, ref))

    def _row_exists(self, table: str, where: str, params: tuple[object, ...]) -> bool:
        return self._with_read_conn(
            lambda c: has_table(c, table)
            and c.execute(f"SELECT 1 FROM {table} WHERE {where} LIMIT 1", params).fetchone() is not None
        )

    def is_batch_promotion_rejected(self, *, owner_id: str, manifest_digest: str) -> bool:
        return self._row_exists(
            "applied_intents", "intent_id = ?", (f"skill_promote_reject:{owner_id}:{manifest_digest}",)
        )

    def is_default_proposal_rejected(self, *, owner_id: str, proposal_digest: str) -> bool:
        return self._row_exists(
            "skill_default_proposals", "owner_id = ? AND proposal_digest = ? AND status = 'rejected'",
            (owner_id, proposal_digest),
        )

    def tx_record_batch_promotion_rejection(
        self, tx: object, *, owner_id: str, manifest_digest: str, approval_id: str
    ) -> None:
        conn, key = db_of(tx), f"skill_promote_reject:{owner_id}:{manifest_digest}"
        if conn.execute("SELECT 1 FROM applied_intents WHERE intent_id = ? LIMIT 1", (key,)).fetchone() is not None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "batch_promotion_already_rejected")
        for intent_id in (key, f"skill_promote_reject_grant:{owner_id}:{manifest_digest}:{approval_id}"):
            conn.execute(
                "INSERT INTO applied_intents (intent_id, applied_sequence) "
                "SELECT ?, COALESCE(MAX(sequence), 0) FROM ledger WHERE true ON CONFLICT (intent_id) DO NOTHING",
                (intent_id,),
            )

    def tx_promote_batch_to_owner(
        self, tx: object, *, owner_id: str, source_repo_id: str,
        items: Sequence[tuple[SkillRef, str, str, SkillRef | None]], approval_id: str, now: datetime,
    ) -> tuple[SkillRevisionRow, ...]:
        return _so.promote_batch_to_owner_in_tx(
            db_of(tx), owner_id=owner_id, source_repo_id=source_repo_id,
            items=items, approval_id=approval_id, now_iso=utc_timestamp(now),
        )

    def tx_insert_variant_merge(self, tx: object, rec: _sp.SkillVariantMergeRecord) -> None:
        _sm.insert_variant_merge_sql(db_of(tx), rec)

    def tx_approve_variant_merge_status(
        self, tx: object, *, proposal_id: str, approval_id: str, now: datetime, status: str = "approved"
    ) -> None:
        if status not in {"approved", "rejected"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid merge status")
        cur = db_of(tx).execute(
            "UPDATE skill_variant_merges SET status = ?, approval_id = ?, updated_at = ? "
            "WHERE proposal_id = ? AND status = 'pending_review'",
            (status, approval_id, utc_timestamp(now), proposal_id),
        )
        if cur.rowcount != 1:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_proposal_not_pending")

    def tx_upsert_default_proposal(self, tx: object, rec: _sp.SkillDefaultProposalRecord) -> None:
        conn, params = db_of(tx), _sm.default_proposal_params(rec)
        cur = conn.execute(
            "SELECT owner_id, group_id, current_default_variant, current_default_skill_id, "
            "current_default_revision_epoch, current_default_revision, current_default_digest, candidate_variant, "
            "candidate_skill_id, candidate_revision_epoch, candidate_revision, candidate_digest, "
            "candidate_closure_digests_json, proposal_digest, status, approval_id "
            "FROM skill_default_proposals WHERE proposal_id = ?", (rec.proposal_id,),
        ).fetchone()
        if cur is not None and (tuple(cur[:14]) != (*params[1:14], params[21]) or (
            str(cur[14]) in {"approved", "rejected"}
            and (rec.status != str(cur[14]) or str(cur[15] or "") != str(params[23] or ""))
        )):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default_proposal_conflict")
        conn.execute(
            f"INSERT INTO skill_default_proposals ({_sm.DEFAULT_PROP_COLS}) VALUES ({', '.join('?' * 26)}) "
            "ON CONFLICT(proposal_id) DO UPDATE SET status = CASE WHEN skill_default_proposals.status "
            "IN ('approved', 'rejected') THEN skill_default_proposals.status ELSE excluded.status END, "
            "approval_id = excluded.approval_id, updated_at = excluded.updated_at", params,
        )

    def tx_transition_variant_dormancy(
        self, tx: object, *, owner_id: str, group_id: str, variant_key: str, from_status: str, to_status: str,
        last_activity_at: str, marked_dormant_at: str | None, recovered_at: str | None,
        recovered_by: str | None, now: datetime,
    ) -> tuple[SkillRef, ...]:
        return _so.transition_variant_dormancy_in_tx(
            db_of(tx), owner_id=owner_id, group_id=group_id, variant_key=variant_key, from_status=from_status,
            to_status=to_status, last_activity_at=last_activity_at, marked_dormant_at=marked_dormant_at,
            recovered_at=recovered_at, recovered_by=recovered_by, now_iso=utc_timestamp(now),
        )

    def is_promotion_grant_committed_in_store(self, grant: _sp.SkillPromotionGrantRecord) -> bool:
        """Return True iff the durable ``SkillStore`` effect for ``grant`` actually committed."""
        if grant.source_repo_id == "__variant_merge__" and grant.grant_action == "reject":
            return self._row_exists(
                "skill_variant_merges",
                "owner_id = ? AND status = 'rejected' AND approval_id = ? AND proposal_digest = ?",
                (grant.owner_id, grant.approval_id, grant.manifest_digest),
            )
        if grant.source_repo_id == "__default_switch__":
            st = "rejected" if grant.grant_action == "reject" else "approved"
            return self._row_exists(
                "skill_default_proposals", "owner_id = ? AND status = ? AND approval_id = ? AND proposal_digest = ?",
                (grant.owner_id, st, grant.approval_id, grant.manifest_digest),
            )
        if grant.grant_action == "reject":
            return self._row_exists(
                "applied_intents", "intent_id = ?",
                (f"skill_promote_reject_grant:{grant.owner_id}:{grant.manifest_digest}:{grant.approval_id}",),
            )
        def _chk(c: sqlite3.Connection) -> bool:
            if grant.source_repo_id == "__variant_merge__":
                return has_table(c, "skill_variant_merges") and has_table(c, "skill_revisions") and c.execute(
                    "SELECT 1 FROM skill_variant_merges AS m JOIN skill_revisions AS r ON r.skill_id = m.new_skill_id "
                    "AND r.revision_epoch = ? AND r.revision = ? AND r.owner_id = m.owner_id "
                    "AND r.family_id = m.group_id AND r.variant_key = m.new_variant_id "
                    "AND r.digest = m.merged_ref_digest WHERE m.owner_id = ? AND m.status = 'approved' "
                    "AND m.approval_id = ? AND m.proposal_digest = ? AND r.scope = 'owner' LIMIT 1",
                    (grant.restore_epoch, 1, grant.owner_id, grant.approval_id, grant.manifest_digest),
                ).fetchone() is not None
            return bool(grant.items) and has_table(c, "skill_revisions") and all(c.execute(
                "SELECT 1 FROM skill_revisions WHERE skill_id = ? AND revision_epoch = ? "
                "AND revision = ? AND digest = ? AND owner_id = ? AND scope = 'owner' "
                "AND status NOT IN ('pending_approval', 'rejected') AND activated_approval_id = ? LIMIT 1",
                (it.skill_id, it.revision_epoch, it.revision, it.head_digest, grant.owner_id, grant.approval_id),
            ).fetchone() is not None for it in grant.items)
        return self._with_read_conn(_chk)
