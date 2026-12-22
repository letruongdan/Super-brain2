"""Policy v11 atomic promotion grant, quarantine/revocation & identifier guards for SP4-4."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol, cast

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    parse_ssh_public_key,
)
from superbrain.core._kernel_skills import SkillRef
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.ports.os import OsAdapters
from superbrain.ports.skills import SkillPromotionGrantItemRecord, SkillPromotionGrantRecord
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage import _policy_layer2 as layer2
from superbrain.storage._policy_skills_schema import check_dr_lock_rows, query_dr_locks
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.ledger import utc_timestamp

_PROMOTION_GRANT_COLS = (
    "grant_id, owner_id, source_repo_id, target_scope, grant_action, manifest_digest, "
    "approval_id, signer_id, trust_generation, restore_epoch, status, opened_at, ended_at"
)
_PROMOTION_ITEM_COLS = (
    "item_order, skill_id, revision_epoch, revision, head_digest, closure_digest, "
    "expected_owner_head_skill_id, expected_owner_head_epoch, "
    "expected_owner_head_revision, expected_owner_head_digest"
)


class _PolicyHost(Protocol):
    _store_id: str
    _schema_version: int
    _root: object
    _os: OsAdapters

    def _authority_tx(self) -> AbstractContextManager[sqlite3.Connection]: ...
    def _read(self) -> sqlite3.Connection: ...
    def _now(self) -> datetime: ...
    def trust_generation(self) -> int: ...
    def is_quarantined(self, digest: str) -> bool: ...
    def is_skill_revoked(
        self, *, skill_id: str, revision_epoch: int, revision: int, digest: str
    ) -> bool: ...
    def repo_policy_flags(self, repo_id: str) -> tuple[str | None, bool, bool]: ...


def _decode_grant_item(row: tuple[object, ...]) -> SkillPromotionGrantItemRecord:
    exp_id = None if row[6] is None else str(row[6])
    exp_ref: SkillRef | None = None
    if exp_id is not None and row[7] is not None and row[8] is not None and row[9] is not None:
        exp_ref = SkillRef(
            skill_id=exp_id,
            revision_epoch=int(str(row[7])),
            revision=int(str(row[8])),
            digest=str(row[9]),
        )
    return SkillPromotionGrantItemRecord(
        item_order=int(str(row[0])),
        skill_id=str(row[1]),
        revision_epoch=int(str(row[2])),
        revision=int(str(row[3])),
        head_digest=str(row[4]),
        closure_digest=str(row[5]),
        expected_owner_head=exp_ref,
    )


def _decode_grant(
    row: tuple[object, ...], items: tuple[SkillPromotionGrantItemRecord, ...]
) -> SkillPromotionGrantRecord:
    return SkillPromotionGrantRecord(
        grant_id=str(row[0]),
        owner_id=str(row[1]),
        source_repo_id=str(row[2]),
        target_scope=str(row[3]),
        grant_action=str(row[4]),
        manifest_digest=str(row[5]),
        approval_id=str(row[6]),
        signer_id=str(row[7]),
        trust_generation=int(str(row[8])),
        restore_epoch=int(str(row[9])),
        status=str(row[10]),
        opened_at=str(row[11]),
        ended_at=None if row[12] is None else str(row[12]),
        items=items,
    )


def _read_grant_items_in_db(db: sqlite3.Connection, grant_id: str) -> tuple[SkillPromotionGrantItemRecord, ...]:
    rows = db.execute(
        f"SELECT {_PROMOTION_ITEM_COLS} FROM skill_promotion_grant_items WHERE grant_id = ? ORDER BY item_order ASC",
        (grant_id,),
    ).fetchall()
    return tuple(_decode_grant_item(tuple(r)) for r in rows)


def _parse_iso_utc(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return parsed


def _check_ssh_key_digest(signer: object) -> None:
    public_key = str(getattr(signer, "public_key", ""))
    key_digest = str(getattr(signer, "key_digest", ""))
    channel = getattr(signer, "channel", None)
    if channel not in (ApprovalChannel.SSH_KEY, ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED):
        return
    cred = str(getattr(signer, "credential_id", None) or "")
    try:
        kt, blob_b64 = parse_ssh_public_key(public_key)
        computed = digest_bytes(f"{kt} {blob_b64}\n{cred}".encode())
    except BrainError:
        computed = ""
    if key_digest != computed:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: signer public key digest mismatch")


def _as_host(obj: object) -> _PolicyHost:
    return cast(_PolicyHost, obj)


class PolicySkillPromotionMixin:
    """Mixin extending ``PolicySkillMixin`` with atomic SP4-4 ``skill_promotion_grants`` authority."""

    def live_restore_epoch(self) -> int:
        """Read current live ``restore_epoch`` bound to this policy store's data root."""
        host = _as_host(self)
        root = host._root
        expected_root = root if hasattr(root, "restore_epoch_path") else None
        return (
            read_restore_epoch(expected_root, schema_version=host._schema_version, os_=host._os)  # type: ignore[arg-type]
            if expected_root is not None
            else 0
        )

    def consume_approval_and_open_skill_promotion_grant(
        self,
        *,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        grant_id: str | None = None,
        source_repo_id: str,
        target_scope: str = "owner",
        grant_action: str = "skill_promote",
        manifest_digest: str,
        expected_restore_epoch: int,
        expected_subject_revision: int = 1,
        items: Sequence[SkillPromotionGrantItemRecord],
        now: datetime | None = None,
    ) -> SkillPromotionGrantRecord:
        """Atomically verify signer/nonce/restore_epoch/DR-lock, consume approval, and open promotion grant."""
        if target_scope != "owner" or grant_action not in {"skill_promote", "skill_activate", "reject"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid promotion grant action or scope")
        if grant_action == "skill_promote" and approval.action is not ApprovalAction.SKILL_PROMOTE:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval action does not match skill_promote grant")
        if approval.risk_policy_version != RISK_POLICY_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch")
        if approval.subject_revision != expected_subject_revision:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch")
        host = _as_host(self)
        eff_grant_id = grant_id or new_id()
        with host._authority_tx() as db:
            live_epoch = PolicySkillPromotionMixin.live_restore_epoch(self)
            if expected_restore_epoch != live_epoch:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "stale restore_epoch")
            if check_dr_lock_rows(query_dr_locks(db), live_epoch):
                raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
            cur_now = now or host._now()
            signer = approvals.read_signer(db, signer_id)
            if signer is None:
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unknown signer")
            if signer.owner_id != approval.owner_id:
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "signer owner mismatch")
            if signer.revoked:
                raise BrainError(ErrorCode.UNAUTHENTICATED, "signer_revoked")
            if signer.channel is not channel:
                raise BrainError(ErrorCode.UNAUTHENTICATED, "signer channel mismatch")
            _check_ssh_key_digest(signer)

            nonce_row = db.execute(
                "SELECT owner_id, action, subject_id, risk_level, trust_generation, issued_at, expires_at, state "
                "FROM approval_nonce WHERE nonce = ?",
                (approval.nonce,),
            ).fetchone()
            if nonce_row is None:
                raise BrainError(ErrorCode.UNAUTHENTICATED, "unissued_nonce")
            n_owner, n_action, n_subj, n_risk, n_gen, n_iss_raw, n_exp_raw, n_state = nonce_row
            if str(n_state) == "consumed":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_already_consumed")
            if str(n_state) != "pending":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_not_pending")
            live_trust_gen = host.trust_generation()
            if int(n_gen) != live_trust_gen or approval.trust_generation != live_trust_gen:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "trust_generation_mismatch")
            if (
                str(n_owner) != approval.owner_id
                or str(n_action) != approval.action.value
                or str(n_subj) != approval.subject_id
                or str(n_risk) != approval.risk_level.value
            ):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch")
            if cur_now < _parse_iso_utc(str(n_iss_raw)):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_not_yet_valid")
            if cur_now >= _parse_iso_utc(str(n_exp_raw)):
                raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_expired")

            receipt = approvals.consume_approval(
                db,
                approval,
                signer_id=signer_id,
                channel=channel,
                store_id=host._store_id,
                trust_generation=live_trust_gen,
                now=cur_now,
                new_sign_count=new_sign_count,
                terminal_eligible=layer2.terminal_channel_eligible(db, None),
            )
            opened_at = utc_timestamp(cur_now)
            db.execute(
                f"INSERT INTO skill_promotion_grants ({_PROMOTION_GRANT_COLS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    eff_grant_id,
                    approval.owner_id,
                    source_repo_id,
                    target_scope,
                    grant_action,
                    manifest_digest,
                    receipt.approval_id,
                    signer_id,
                    live_trust_gen,
                    live_epoch,
                    "open",
                    opened_at,
                    None,
                ),
            )
            norm_items: list[SkillPromotionGrantItemRecord] = []
            for idx, item in enumerate(items):
                exp = item.expected_owner_head
                db.execute(
                    f"INSERT INTO skill_promotion_grant_items (grant_id, {_PROMOTION_ITEM_COLS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        eff_grant_id,
                        idx,
                        item.skill_id,
                        item.revision_epoch,
                        item.revision,
                        item.head_digest,
                        item.closure_digest,
                        None if exp is None else exp.skill_id,
                        None if exp is None else exp.revision_epoch,
                        None if exp is None else exp.revision,
                        None if exp is None else exp.digest,
                    ),
                )
                norm_items.append(
                    SkillPromotionGrantItemRecord(
                        item_order=idx,
                        skill_id=item.skill_id,
                        revision_epoch=item.revision_epoch,
                        revision=item.revision,
                        head_digest=item.head_digest,
                        closure_digest=item.closure_digest,
                        expected_owner_head=exp,
                    )
                )
            return SkillPromotionGrantRecord(
                grant_id=eff_grant_id,
                owner_id=approval.owner_id,
                source_repo_id=source_repo_id,
                target_scope=target_scope,
                grant_action=grant_action,
                manifest_digest=manifest_digest,
                approval_id=receipt.approval_id,
                signer_id=signer_id,
                trust_generation=live_trust_gen,
                restore_epoch=live_epoch,
                status="open",
                opened_at=opened_at,
                ended_at=None,
                items=tuple(norm_items),
            )

    def end_skill_promotion_grant(
        self,
        grant_id: str,
        *,
        status: str,
        ended_at: str | None = None,
    ) -> SkillPromotionGrantRecord:
        """Transition an ``open`` promotion grant to ``committed``, ``aborted``, or ``invalidated_by_restore``."""
        if status not in {"committed", "aborted", "invalidated_by_restore"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid promotion grant terminal status")
        host = _as_host(self)
        with host._authority_tx() as db:
            row = db.execute(
                f"SELECT {_PROMOTION_GRANT_COLS} FROM skill_promotion_grants WHERE grant_id = ?",
                (grant_id,),
            ).fetchone()
            if row is None:
                raise BrainError(ErrorCode.NOT_FOUND, "skill promotion grant not found")
            items = _read_grant_items_in_db(db, grant_id)
            cur = _decode_grant(tuple(row), items)
            if cur.status == "invalidated_by_restore" and status == "committed":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion grant invalidated by restore")
            if cur.status == status:
                return cur
            if cur.status != "open":
                raise BrainError(ErrorCode.REVISION_CONFLICT, f"promotion grant already in status {cur.status}")
            stamp = ended_at or utc_timestamp(host._now())
            cur_res = db.execute(
                "UPDATE skill_promotion_grants SET status = ?, ended_at = ? WHERE grant_id = ? AND status = 'open'",
                (status, stamp, grant_id),
            )
            if cur_res.rowcount != 1:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "promotion grant transition conflict")
            updated = db.execute(
                f"SELECT {_PROMOTION_GRANT_COLS} FROM skill_promotion_grants WHERE grant_id = ?",
                (grant_id,),
            ).fetchone()
            assert updated is not None
            return _decode_grant(tuple(updated), items)

    def read_skill_promotion_grant(self, grant_id: str) -> SkillPromotionGrantRecord | None:
        """Return one ``SkillPromotionGrantRecord`` by ``grant_id`` or ``None``."""
        db = _as_host(self)._read()
        row = db.execute(
            f"SELECT {_PROMOTION_GRANT_COLS} FROM skill_promotion_grants WHERE grant_id = ?",
            (grant_id,),
        ).fetchone()
        if row is None:
            return None
        return _decode_grant(tuple(row), _read_grant_items_in_db(db, grant_id))

    def list_open_skill_promotion_grants(self) -> tuple[SkillPromotionGrantRecord, ...]:
        """List all ``open`` ``skill_promotion_grants`` awaiting completion or recovery."""
        db = _as_host(self)._read()
        rows = db.execute(
            f"SELECT {_PROMOTION_GRANT_COLS} FROM skill_promotion_grants "
            "WHERE status = 'open' ORDER BY opened_at ASC, grant_id ASC"
        ).fetchall()
        return tuple(_decode_grant(tuple(r), _read_grant_items_in_db(db, str(r[0]))) for r in rows)

    def list_committed_promoted_skill_refs(self, owner_id: str | None = None) -> frozenset[SkillRef]:
        """Return all ``SkillRef``s committed via batch ``skill_promote`` grants."""
        db = _as_host(self)._read()
        sql = (
            "SELECT i.skill_id, i.revision_epoch, i.revision, i.head_digest "
            "FROM skill_promotion_grants AS g "
            "JOIN skill_promotion_grant_items AS i ON i.grant_id = g.grant_id "
            "WHERE g.status = 'committed' AND g.grant_action = 'skill_promote' "
            "AND g.source_repo_id NOT IN ('', '__variant_merge__', '__default_switch__')"
        )
        params: tuple[object, ...] = ()
        if owner_id is not None:
            sql += " AND g.owner_id = ?"
            params = (owner_id,)
        rows = db.execute(sql, params).fetchall()
        return frozenset(SkillRef(str(r[0]), int(r[1]), int(r[2]), str(r[3])) for r in rows)

    def owner_forbidden_identifiers(self, owner_id: str) -> frozenset[str]:
        """Return store, repo, principal, machine, and checkout IDs that must not leak cross-repo."""
        host = _as_host(self)
        db = host._read()
        idents: set[str] = {host._store_id}
        for (repo_id,) in db.execute("SELECT repo_id FROM repo_policy").fetchall():
            idents.add(str(repo_id))
        for pid, mid in db.execute("SELECT id, machine_id FROM principal WHERE owner_id = ?", (owner_id,)).fetchall():
            idents.add(str(pid))
            idents.add(str(mid))
        for (cid,) in db.execute(
            "SELECT checkout_id FROM workspace_checkout WHERE owner_id = ?", (owner_id,)
        ).fetchall():
            idents.add(str(cid))
        return frozenset(idents)

    def check_principal_repo_active(self, *, principal_id: str, owner_id: str, repo_id: str) -> None:
        """Verify live owner repo policy, unrevoked principal/credential, and active ``repo_grant``."""
        db = _as_host(self)._read()
        rp = db.execute("SELECT owner_id FROM repo_policy WHERE repo_id = ?", (repo_id,)).fetchone()
        if rp is None or str(rp[0]) != owner_id:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "repo ownership mismatch or repo unregistered")
        pr = db.execute("SELECT owner_id FROM principal WHERE id = ?", (principal_id,)).fetchone()
        if pr is None or str(pr[0]) != owner_id:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "principal not registered for owner")
        grant = db.execute(
            "SELECT 1 FROM repo_grant WHERE principal_id = ? AND repo_id = ?",
            (principal_id, repo_id),
        ).fetchone()
        if grant is None:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "principal lacks active grant for repo")
