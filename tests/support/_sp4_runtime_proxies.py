"""Runtime SQLite proxy views, Ed25519 SSH verifier, and lineage restrictions for SP4-4 tests."""

from __future__ import annotations

import base64
import json
import sqlite3
import struct
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from superbrain.application._skill_promotion_eval import (
    SourceRestrictionsCheckPort,
)
from superbrain.core._kernel_approval import (
    ApprovalChannel,
    ApprovalMessage,
    AssuranceLevel,
    SignerEnrollment,
    SignerRecord,
    assurance_for,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.kernel import (
    LineageRef,
    RepoPolicy,
    ResourceDigest,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.domain.skills.promotion import (
    PROMOTION_MANIFEST_SCHEMA_VERSION,
    CanonicalPromotionManifest,
    PromotionSkillResource,
    VariantMergeProposal,
    build_batch_promotion_manifest,
    compute_skill_closure_digests,
)
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.policy import IntentKind
from superbrain.storage._policy_skills_schema import apply_policy_v9, insert_skill_revocation
from superbrain.storage._skill_models import (
    MERGE_COLS,
    REV_COLS,
    decode_revision_row,
    decode_variant_merge_row,
)
from superbrain.storage._skill_restore import has_table
from superbrain.storage.cas import HOLDERS_TABLE, blob_path
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.ledger import utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.skills import SkillStore

LineageSet = frozenset[tuple[str, str]]
SkillResource = PromotionSkillResource


def iso_utc(ts: datetime) -> str:
    return utc_timestamp(ts)


def parse_utc(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


@dataclass(frozen=True)
class EvidenceRecord:
    """Private repo-scoped evidence record backed by ``episode_evidence`` + CAS."""

    evidence_id: str
    owner_id: str
    repo_id: str
    kind: str
    content: bytes
    digest: str

    def to_lineage_ref(self) -> tuple[str, str]:
        return (self.kind, self.evidence_id)


@dataclass(frozen=True)
class SkillVersionRecord:
    """Skill version view backed by ``skill_revisions`` & CAS in ``brain.db``."""

    ref: SkillRef
    owner_id: str
    source_repo_id: str
    group_id: str
    variant_id: str
    scope: SkillScope
    status: SkillStatus
    resources: tuple[PromotionSkillResource, ...]
    lineage: LineageSet
    evidence_ids: tuple[str, ...] = ()
    parent_refs: tuple[SkillRef, ...] = ()
    reuse_read_ack_count: int = 0
    source_label: str = "agent_reported"
    _promoted_flag: bool = False

    @property
    def promoted(self) -> bool:
        return self.scope is SkillScope.OWNER and self._promoted_flag

    def closure_digests(self) -> tuple[ResourceDigest, ...]:
        return compute_skill_closure_digests(self.resources)


@dataclass(frozen=True)
class SkillPinRecord:
    owner_id: str
    repo_id: str
    group_id: str
    pinned_ref: SkillRef


@dataclass(frozen=True)
class SkillUsageEvent:
    event_id: str
    owner_id: str
    repo_id: str
    task_id: str
    group_id: str
    variant_id: str
    skill_ref: SkillRef
    channel: Literal["mcp_delivery", "mcp_explicit", "local_file"]
    has_served_receipt: bool
    has_read_ack: bool
    task_succeeded: bool
    observed_at: datetime
    served_receipt_id: str | None = None
    read_ack_id: str | None = None
    delivery_id: str | None = None
    principal_id: str | None = None


@dataclass(frozen=True)
class PreparedSkillCandidate:
    skill_ref: SkillRef
    group_id: str
    variant_id: str
    scope: SkillScope
    source_label: str
    promoted: bool
    degraded_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ServedReceiptRecord:
    served_receipt_id: str
    delivery_id: str | None
    principal_id: str
    repo_id: str
    task_id: str | None
    skill_ref: SkillRef
    issued_after_usage_index: int
    served_at: datetime
    read_mode: Literal["delivery", "explicit"] = "delivery"
    issued_scope: SkillScope = SkillScope.OWNER
    issued_status: SkillStatus = SkillStatus.ACTIVE


@dataclass(frozen=True)
class ReadSkillResult:
    status: Literal["ok", "redacted", "no_longer_eligible"]
    skill_ref: SkillRef
    scope: SkillScope | None = None
    source_label: str | None = None
    promoted: bool | None = None
    resources: Mapping[str, bytes] = field(default_factory=dict)
    read_mode: Literal["delivery", "explicit"] = "explicit"
    served_receipt_id: str | None = None


@dataclass(frozen=True)
class BatchPromotionResult:
    manifest_digest: str
    promoted_refs: tuple[SkillRef, ...]
    owner_heads: Mapping[tuple[str, str], SkillRef]


@dataclass(frozen=True)
class SkillStateRow:
    ref: SkillRef
    owner_id: str
    source_repo_id: str
    group_id: str
    variant_id: str
    scope: SkillScope
    status: SkillStatus
    resources: tuple[PromotionSkillResource, ...]
    closure_digests: tuple[ResourceDigest, ...]
    lineage: LineageSet
    parent_refs: tuple[SkillRef, ...]
    evidence_ids: tuple[str, ...]
    reuse_read_ack_count: int
    source_label: str
    promoted: bool


class EdSshVerifier(SshApprovalVerifierPort):
    """Real Ed25519 SSH approval verifier verifying ``ssh-ed25519`` keys against ``canonical_bytes()``."""

    def verify(
        self,
        message: ApprovalMessage,
        *,
        channel: ApprovalChannel,
        public_key: str,
        signature: bytes,
    ) -> AssuranceLevel:
        if channel not in (ApprovalChannel.SSH_KEY, ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED):
            raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature")
        parts = public_key.strip().split()
        if len(parts) < 2 or parts[0] != "ssh-ed25519":
            raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature")
        try:
            blob = base64.b64decode(parts[1].encode("ascii"), validate=True)
            klen = struct.unpack(">I", blob[:4])[0]
            ktype = blob[4 : 4 + klen]
            if ktype != b"ssh-ed25519":
                raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature")
            plen = struct.unpack(">I", blob[4 + klen : 8 + klen])[0]
            raw_pub = blob[8 + klen : 8 + klen + plen]
            pub = Ed25519PublicKey.from_public_bytes(raw_pub)
            pub.verify(signature, message.canonical_bytes())
        except (ValueError, InvalidSignature, IndexError, struct.error, BrainError) as exc:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature") from exc
        return assurance_for(channel)


def enroll_ed25519_signer(owner_id: str, *, label: str = "sp4-4@runtime") -> tuple[SignerEnrollment, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(raw)) + raw
    pub_str = f"ssh-ed25519 {base64.b64encode(blob).decode('ascii')} {label}"
    return SignerEnrollment(owner_id=owner_id, channel=ApprovalChannel.SSH_KEY, public_key=pub_str), priv


def sign_approval_message(message: ApprovalMessage, private_key: Ed25519PrivateKey) -> bytes:
    return private_key.sign(message.canonical_bytes())


def verify_ed25519_signature(private_key: Ed25519PrivateKey, message: ApprovalMessage, signature: bytes) -> bool:
    try:
        private_key.public_key().verify(signature, message.canonical_bytes())
        return True
    except InvalidSignature:
        return False


def verify_enrolled_signer_signature(signer: SignerRecord, message: ApprovalMessage, signature: bytes) -> bool:
    if signer.revoked or signer.owner_id != message.owner_id or signer.channel is not ApprovalChannel.SSH_KEY:
        return False
    try:
        EdSshVerifier().verify(message, channel=signer.channel, public_key=signer.public_key, signature=signature)
    except BrainError:
        return False
    return True


def build_manifest_from_records(
    *,
    store_id: str,
    owner_id: str,
    source_repo_id: str,
    records: Sequence[SkillVersionRecord],
    expected_owner_heads: Mapping[tuple[str, str], SkillRef | None] | None = None,
    schema_version: int = PROMOTION_MANIFEST_SCHEMA_VERSION,
    target_scope: SkillScope | Literal["owner"] = SkillScope.OWNER,
) -> CanonicalPromotionManifest:
    exp_map = expected_owner_heads or {}
    entries = [(r.ref, r.group_id, r.variant_id, r.resources, exp_map.get((r.group_id, r.variant_id))) for r in records]
    manifest = build_batch_promotion_manifest(
        store_id=store_id,
        owner_id=owner_id,
        source_repo_id=source_repo_id,
        entries=entries,
        schema_version=schema_version,
        target_scope="owner" if target_scope is SkillScope.OWNER else target_scope,
    )
    return manifest


class LiveRestrictions(SourceRestrictionsCheckPort):
    """Lineage restriction check backing runtime SP4-4 tests against live policy & evidence ACLs."""

    def __init__(
        self,
        *,
        policy: PolicyStore,
        revoked_evidence_ids: set[str],
        get_evidences: Callable[[], dict[str, EvidenceRecord]],
        extra_lineage: dict[SkillRef, LineageSet],
    ) -> None:
        self._policy = policy
        self.revoked_evidence_ids = revoked_evidence_ids
        self._get_evidences = get_evidences
        self.extra_lineage = extra_lineage

    def is_restricted(self, ref: LineageRef) -> bool:
        if ref.source.kind == "evidence":
            ev = self._get_evidences().get(ref.source.id)
            if ev is None or ref.source.id in self.revoked_evidence_ids:
                return True
            if self._policy.is_quarantined(ev.digest) or self._policy.is_quarantined(ref.source.digest):
                return True
            if ev.owner_id != ref.owner_id or ev.repo_id != ref.repo_id or ev.kind != ref.source.kind:
                return True
            return bool(ref.source.digest and ev.digest != ref.source.digest)
        return self._policy.is_quarantined(ref.source.digest)

    def has_restricted_record(self, skill_ref: SkillRef, skills: SkillStore) -> bool:
        if skills.has_blocked_skill_ancestors(skill_ref):
            return True
        ev_map = self._get_evidences()
        ancs, _ = skills.list_skill_ancestors(skill_ref)
        check_refs = [skill_ref, *(a.ref for a in ancs if a.ref != skill_ref)]
        for chk_ref in check_refs:
            for kind, src_id in self.extra_lineage.get(chk_ref, frozenset()):
                if kind == "evidence":
                    ev = ev_map.get(src_id)
                    if ev is None or src_id in self.revoked_evidence_ids or self._policy.is_quarantined(ev.digest):
                        return True
        src_list, unknown = skills.skill_lineage_sources(skill_ref)
        if unknown:
            return True
        for src in src_list:
            if src.source.kind == "skill" and not skills.resolve_skill_source_for_egress(src):
                return True
            if self.is_restricted(src):
                return True
        ev_getter = getattr(skills, "read_skill_evidence_lineage", None)
        if callable(ev_getter):
            ev_res = ev_getter(skill_ref)
            if isinstance(ev_res, tuple) and len(ev_res) == 2:
                ev_list, ev_missing = ev_res
                if ev_missing:
                    return True
                if isinstance(ev_list, tuple):
                    for ev_src in ev_list:
                        if self.is_restricted(ev_src):
                            return True
        return False


class LiveNonceSet:
    """Set proxy backed directly by ``approval_nonce`` in ``policy.db``."""

    def __init__(self, policy: PolicyStore, now_fn: Callable[[], datetime]) -> None:
        self._policy = policy
        self._now = now_fn

    def _snapshot(self) -> frozenset[str]:
        rows = self._policy._query("SELECT nonce FROM approval_nonce WHERE state = 'consumed'", ())
        return frozenset(str(r[0]) for r in rows)

    def add(self, nonce: str) -> None:
        with self._policy._authority_tx() as db:
            db.execute(
                "UPDATE approval_nonce SET state = 'consumed', ended_at = ? WHERE nonce = ?",
                (iso_utc(self._now()), nonce),
            )

    def __contains__(self, item: object) -> bool:
        return item in self._snapshot()

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (set, frozenset)):
            return self._snapshot() == frozenset(other)
        return False

    def __iter__(self) -> Iterator[str]:
        return iter(self._snapshot())


class LiveQuarantineSet:
    """Set proxy backed directly by ``quarantine`` in ``policy.db``."""

    def __init__(self, policy: PolicyStore) -> None:
        self._policy = policy

    def _snapshot(self) -> frozenset[str]:
        rows = self._policy._query("SELECT digest FROM quarantine", ())
        return frozenset(str(r[0]) for r in rows)

    def add(self, digest: str) -> None:
        if not self._policy.is_quarantined(digest):
            self._policy.record_intent(IntentKind.QUARANTINE, {"digest": digest})

    def update(self, items: object) -> None:
        if isinstance(items, Iterable):
            for item in items:
                self.add(str(item))

    def __contains__(self, item: object) -> bool:
        return isinstance(item, str) and self._policy.is_quarantined(item)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (set, frozenset)):
            return self._snapshot() == frozenset(other)
        return False


class LiveRepoPoliciesProxy:
    """Dict-like proxy backed by ``repo_policy`` in ``policy.db``."""

    def __init__(self, policy: PolicyStore, now_fn: Callable[[], datetime]) -> None:
        self._policy = policy
        self._now = now_fn

    def _all(self) -> dict[str, RepoPolicy]:
        rows = self._policy._query(
            "SELECT repo_id, owner_id, provider_egress_enabled, automatic_capture_enabled, manual_submission_enabled "
            "FROM repo_policy",
            (),
        )
        return {
            str(r[0]): RepoPolicy(
                repo_id=str(r[0]),
                owner_id=str(r[1]),
                provider_egress_enabled=bool(r[2]),
                automatic_capture_enabled=bool(r[3]),
                manual_submission_enabled=bool(r[4]),
            )
            for r in rows
        }

    def __getitem__(self, repo_id: str) -> RepoPolicy:
        return self._all()[repo_id]

    def __setitem__(self, repo_id: str, rp: RepoPolicy) -> None:
        with self._policy._authority_tx() as db:
            db.execute(
                "INSERT INTO repo_policy (repo_id, owner_id, provider_egress_enabled, automatic_capture_enabled, "
                "manual_submission_enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(repo_id) DO UPDATE SET owner_id = excluded.owner_id, "
                "provider_egress_enabled = excluded.provider_egress_enabled, "
                "automatic_capture_enabled = excluded.automatic_capture_enabled, "
                "manual_submission_enabled = excluded.manual_submission_enabled, updated_at = excluded.updated_at",
                (
                    repo_id,
                    rp.owner_id,
                    1 if rp.provider_egress_enabled else 0,
                    1 if rp.automatic_capture_enabled else 0,
                    1 if rp.manual_submission_enabled else 0,
                    iso_utc(self._now()),
                ),
            )

    def snapshot(self) -> dict[str, RepoPolicy]:
        return self._all()


class LiveSignersProxy:
    """Dict-like proxy backed directly by ``signer`` in ``policy.db``."""

    def __init__(self, policy: PolicyStore) -> None:
        self._policy = policy

    def _all(self) -> dict[str, SignerRecord]:
        out: dict[str, SignerRecord] = {}
        for (raw_id,) in self._policy._query("SELECT id FROM signer", ()):
            rec = self._policy.signer(str(raw_id))
            if rec is not None:
                out[rec.signer_id] = rec
        return out

    def __getitem__(self, signer_id: str) -> SignerRecord:
        rec = self._policy.signer(signer_id)
        if rec is None:
            raise KeyError(signer_id)
        return rec

    def __setitem__(self, signer_id: str, rec: SignerRecord) -> None:
        with self._policy._authority_tx() as db:
            db.execute(
                "INSERT INTO signer (id, owner_id, channel, key_digest, public_key, credential_id, "
                "sign_count, tofu, created_at, revoked_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET owner_id = excluded.owner_id, channel = excluded.channel, "
                "key_digest = excluded.key_digest, public_key = excluded.public_key, "
                "credential_id = excluded.credential_id, sign_count = excluded.sign_count, "
                "revoked_at = excluded.revoked_at",
                (
                    signer_id,
                    rec.owner_id,
                    rec.channel.value,
                    rec.key_digest,
                    rec.public_key,
                    rec.credential_id,
                    rec.sign_count,
                    1 if rec.tofu else 0,
                    "2026-12-01T00:00:00Z",
                    "2026-12-06T00:00:00Z" if rec.revoked else None,
                ),
            )

    def snapshot(self) -> dict[str, SignerRecord]:
        return self._all()


class LiveMergeProposalsProxy:
    """Dict-like proxy backed directly by ``skill_variant_merges`` in ``brain.db``."""

    def __init__(self, rt: Runtime, now_fn: Callable[[], datetime]) -> None:
        self._rt = rt
        self._now = now_fn

    def _all(self, conn: sqlite3.Connection | None = None) -> dict[str, VariantMergeProposal]:
        own_conn = conn is None
        db: sqlite3.Connection | None = conn
        if db is None:
            st = self._rt.store
            if not st.closed and not st.in_transaction and st._owner == threading.get_ident():
                db = st._db
                own_conn = False
            else:
                db = sqlite3.connect(st.root.store_db)
        try:
            if not has_table(db, "skill_variant_merges"):
                return {}
            rows = db.execute(f"SELECT {MERGE_COLS} FROM skill_variant_merges").fetchall()
        finally:
            if own_conn:
                db.close()
        out: dict[str, VariantMergeProposal] = {}
        for r in rows:
            rec = decode_variant_merge_row(tuple(r))
            res_raw = json.loads(rec.merged_resources_json)
            res = tuple(
                PromotionSkillResource(
                    str(x["name"]),
                    (
                        base64.b64decode(str(x["content_b64"]).encode("ascii"), validate=True)
                        if "content_b64" in x
                        else str(x["content"]).encode("utf-8")
                    ),
                    bool(x.get("executable", False)),
                    bool(x.get("command_reference", False)),
                )
                for x in res_raw
            )
            lin_raw = json.loads(rec.merged_lineage_json)
            lin = frozenset((str(it["kind"]), str(it["id"])) for it in lin_raw)
            stat: Literal["pending_review", "approved", "rejected"] = (
                "approved" if rec.status == "approved" else "rejected" if rec.status == "rejected" else "pending_review"
            )
            out[rec.proposal_id] = VariantMergeProposal(
                proposal_id=rec.proposal_id,
                owner_id=rec.owner_id,
                group_id=rec.group_id,
                source_variant_a=rec.source_a_ref,
                source_variant_b=rec.source_b_ref,
                new_skill_id=rec.new_skill_id,
                new_variant_id=rec.new_variant_id,
                merged_resources=res,
                merged_ref_digest=rec.merged_ref_digest,
                closure_resource_digests=compute_skill_closure_digests(res),
                diff_vs_a=rec.diff_vs_a,
                diff_vs_b=rec.diff_vs_b,
                merged_lineage=lin,
                status=stat,
            )
        return out

    def __getitem__(self, pid: str) -> VariantMergeProposal:
        return self._all()[pid]

    def __setitem__(self, pid: str, prop: VariantMergeProposal) -> None:
        res_json = json.dumps(
            [
                {
                    "name": r.name,
                    "content_b64": base64.b64encode(r.content).decode("ascii"),
                    "executable": r.executable,
                    "command_reference": r.command_reference,
                }
                for r in prop.merged_resources
            ]
        )
        clo_json = json.dumps([d.to_dict() for d in prop.closure_resource_digests])
        lin_json = json.dumps([{"kind": k, "id": v} for k, v in sorted(prop.merged_lineage)])
        now_s = iso_utc(self._now())
        with self._rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO skill_variant_merges ("
                + MERGE_COLS
                + ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?) "
                "ON CONFLICT(proposal_id) DO UPDATE SET source_a_skill_id=excluded.source_a_skill_id, "
                "source_a_revision_epoch=excluded.source_a_revision_epoch, "
                "source_a_revision=excluded.source_a_revision, source_a_digest=excluded.source_a_digest, "
                "source_b_skill_id=excluded.source_b_skill_id, "
                "source_b_revision_epoch=excluded.source_b_revision_epoch, "
                "source_b_revision=excluded.source_b_revision, source_b_digest=excluded.source_b_digest, "
                "new_skill_id=excluded.new_skill_id, new_variant_id=excluded.new_variant_id, "
                "merged_ref_digest=excluded.merged_ref_digest, "
                "closure_resource_digests_json=excluded.closure_resource_digests_json, "
                "diff_vs_a=excluded.diff_vs_a, diff_vs_b=excluded.diff_vs_b, "
                "merged_lineage_json=excluded.merged_lineage_json, "
                "merged_resources_json=excluded.merged_resources_json, proposal_digest=excluded.proposal_digest, "
                "status=excluded.status, updated_at=excluded.updated_at",
                (
                    pid,
                    prop.owner_id,
                    prop.group_id,
                    prop.source_variant_a.skill_id,
                    prop.source_variant_a.revision_epoch,
                    prop.source_variant_a.revision,
                    prop.source_variant_a.digest,
                    prop.source_variant_b.skill_id,
                    prop.source_variant_b.revision_epoch,
                    prop.source_variant_b.revision,
                    prop.source_variant_b.digest,
                    prop.new_skill_id,
                    prop.new_variant_id,
                    prop.merged_ref_digest,
                    clo_json,
                    prop.diff_vs_a,
                    prop.diff_vs_b,
                    lin_json,
                    res_json,
                    prop.proposal_digest(),
                    prop.status,
                    now_s,
                    now_s,
                ),
            )

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Mapping) and self._all() == dict(other)

    def snapshot(self) -> dict[str, VariantMergeProposal]:
        return self._all()


class LiveSkillsProxy:
    """Dict-like proxy backed directly by ``skill_revisions``, ``skill_heads`` & CAS in ``brain.db``."""

    def __init__(
        self,
        rt: Runtime,
        skill_store: SkillStore,
        now_fn: Callable[[], datetime],
        meta_by_ref: dict[SkillRef, tuple[str, LineageSet, tuple[str, ...], tuple[SkillRef, ...], int, str]],
        add_cb: Callable[..., None],
    ) -> None:
        self._rt = rt
        self._skills = skill_store
        self._now = now_fn
        self._meta = meta_by_ref
        self._add_cb = add_cb

    def _all(
        self,
        conn: sqlite3.Connection | None = None,
        *,
        p_conn: sqlite3.Connection | None = None,
    ) -> dict[SkillRef, SkillVersionRecord]:
        own_p = p_conn is None
        pdb: sqlite3.Connection | None = p_conn
        if pdb is None:
            pol = self._rt.policy
            if not pol.closed and pol._owner == threading.get_ident() and not pol._db.in_transaction:
                pdb = pol._db
                own_p = False
            else:
                pdb = sqlite3.connect(pol.root.policy_db)
        try:
            p_tables = {
                str(r[0])
                for r in pdb.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            if "skill_promotion_grants" in p_tables and "skill_promotion_grant_items" in p_tables:
                promoted_rows = pdb.execute(
                    "SELECT i.skill_id, i.revision_epoch, i.revision, i.head_digest "
                    "FROM skill_promotion_grants AS g "
                    "JOIN skill_promotion_grant_items AS i ON i.grant_id = g.grant_id "
                    "WHERE g.status = 'committed' AND g.grant_action = 'skill_promote' "
                    "AND g.source_repo_id NOT IN ('', '__variant_merge__', '__default_switch__')"
                ).fetchall()
                promoted_refs = frozenset(
                    SkillRef(str(r[0]), int(r[1]), int(r[2]), str(r[3])) for r in promoted_rows
                )
            else:
                promoted_refs = frozenset()
            tombstoned_events = (
                {
                    str(r[0])
                    for r in pdb.execute(
                        "SELECT holder_id FROM tombstones WHERE holder_kind = 'event'"
                    ).fetchall()
                }
                if "tombstones" in p_tables
                else set()
            )
            quarantined_digests = (
                {str(r[0]) for r in pdb.execute("SELECT digest FROM quarantine").fetchall()}
                if "quarantine" in p_tables
                else set()
            )
        finally:
            if own_p:
                pdb.close()
        out: dict[SkillRef, SkillVersionRecord] = {}
        now_dt = self._now()
        now_iso = utc_timestamp(now_dt)
        cas = self._rt.store.cas
        blob_cache: dict[str, bytes | None] = {}

        def _read_held_cached(digest: str, holder_id: str, holders: set[tuple[str, str]]) -> bytes | None:
            if (holder_id, digest) not in holders:
                return None
            if holder_id in tombstoned_events or digest in quarantined_digests:
                return None
            if digest not in blob_cache:
                try:
                    raw = blob_path(cas._cas_dir, digest).read_bytes()
                    blob_cache[digest] = raw if digest_bytes(raw) == digest else None
                except (BrainError, OSError):
                    blob_cache[digest] = None
            return blob_cache[digest]

        own_conn = conn is None
        db: sqlite3.Connection | None = conn
        if db is None:
            st = self._rt.store
            if not st.closed and not st.in_transaction and st._owner == threading.get_ident():
                db = st._db
                own_conn = False
            else:
                db = sqlite3.connect(st.root.store_db)
        try:
            tables = {
                str(r[0])
                for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            if "skill_revisions" not in tables:
                return out
            rev_rows = [
                decode_revision_row(tuple(r))
                for r in db.execute(
                    f"SELECT {REV_COLS} FROM skill_revisions ORDER BY skill_id, revision_epoch, revision, digest"
                ).fetchall()
            ]
            active_holders: set[tuple[str, str]] = set()
            if HOLDERS_TABLE in tables:
                for hid, dig, exp in db.execute(
                    f"SELECT holder_id, digest, expires_at FROM {HOLDERS_TABLE} WHERE holder_kind = 'event'"
                ).fetchall():
                    if exp is None or str(exp) > now_iso:
                        active_holders.add((str(hid), str(dig)))
            proj_ack_counts: dict[tuple[str, str, int, int, str, str], int] = {}
            if "skill_usage" in tables:
                for oid, sid, ep, rev_n, dig, rid, cnt in db.execute(
                    "SELECT owner_id, skill_id, revision_epoch, revision, digest, repo_id, COUNT(*) "
                    "FROM skill_usage WHERE level = 'read_ack' AND read_mode = 'delivery' AND local_file_excluded = 0 "
                    "GROUP BY owner_id, skill_id, revision_epoch, revision, digest, repo_id"
                ).fetchall():
                    proj_ack_counts[(str(oid), str(sid), int(ep), int(rev_n), str(dig), str(rid))] = int(cnt)
        finally:
            if own_conn:
                db.close()

        for row in rev_rows:
            ref = row.ref
            res_list: list[PromotionSkillResource] = []
            try:
                md = _read_held_cached(row.l1_ref, row.l1_holder_id, active_holders)
                if md is not None:
                    res_list.append(PromotionSkillResource("SKILL.md", bytes(md)))
                for m in row.resources:
                    raw = _read_held_cached(m.digest, m.holder_id, active_holders)
                    if raw is not None:
                        res_list.append(PromotionSkillResource(m.relpath, bytes(raw), executable=m.executable))
            except BrainError:
                pass
            if ref in self._meta:
                src_repo, lin, ev_ids, p_refs, ack_cnt, src_lbl = self._meta[ref]
            else:
                ev_lin, _ = self._skills.read_skill_evidence_lineage(ref)
                sk_lin, _ = self._skills.skill_lineage_sources(ref)
                lin = frozenset((x.source.kind, x.source.id) for x in (*ev_lin, *sk_lin))
                ev_ids = tuple(sorted(x.source.id for x in ev_lin if x.source.kind == "evidence"))
                src_repo = row.repo_key
                p_refs = (row.base_ref,) if row.base_ref is not None else ()
                ack_cnt, src_lbl = 0, row.source.value
            if ack_cnt == 0 and row.scope is SkillScope.PROJECT and row.repo_key:
                ack_cnt = proj_ack_counts.get(
                    (row.owner_id, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest, row.repo_key),
                    0,
                )
            res_tuple = tuple(sorted(res_list, key=lambda r: r.name))
            if row.high_risk:
                res_tuple = tuple(
                    PromotionSkillResource(
                        r.name,
                        r.content,
                        executable=(
                            True
                            if r.name == "SKILL.md" and not any(x.executable for x in res_tuple)
                            else r.executable
                        ),
                        command_reference=r.command_reference,
                    )
                    for r in res_tuple
                )
            out[ref] = SkillVersionRecord(
                ref=row.ref,
                owner_id=row.owner_id,
                source_repo_id=src_repo,
                group_id=row.family_id,
                variant_id=row.variant_key,
                scope=row.scope,
                status=row.status,
                resources=res_tuple,
                lineage=lin,
                evidence_ids=ev_ids,
                parent_refs=p_refs,
                reuse_read_ack_count=ack_cnt,
                source_label=src_lbl,
                _promoted_flag=(ref in promoted_refs),
            )
        return out

    def __getitem__(self, ref: SkillRef) -> SkillVersionRecord:
        val = self._all().get(ref)
        if val is None:
            raise KeyError(ref)
        return val

    def __setitem__(self, ref: SkillRef, rec: SkillVersionRecord) -> None:
        self._meta[ref] = (
            rec.source_repo_id,
            rec.lineage,
            rec.evidence_ids,
            rec.parent_refs,
            rec.reuse_read_ack_count,
            rec.source_label,
        )
        existing = self._skills.read_revision_by_ref(ref)
        if existing is None:
            self._add_cb(rec, set_project_head=False, set_owner_head=False)
            return
        norm_res = sorted(rec.resources, key=lambda r: r.name)
        skill_md = next((r for r in norm_res if r.name == "SKILL.md"), norm_res[0])
        l1_dig = self._rt.store.cas.put(skill_md.content)
        l1_hid = new_id()
        res_meta: list[dict[str, object]] = []
        holds: list[tuple[str, str]] = [(l1_dig, l1_hid)]
        for r in norm_res:
            if r.name == "SKILL.md":
                continue
            rdig = self._rt.store.cas.put(r.content)
            rhid = new_id()
            holds.append((rdig, rhid))
            res_meta.append(
                {
                    "relpath": r.name,
                    "digest": rdig,
                    "holder_id": rhid,
                    "mime_type": "text/plain",
                    "size_bytes": len(r.content),
                    "executable": r.executable,
                }
            )
        with self._rt.store.transaction() as txn:
            for dig, hid in holds:
                txn.hold(dig, "event", hid, RetentionClass.DURABLE, None)
            hi_risk = 1 if any(r.executable or r.command_reference for r in rec.resources) else 0
            txn.db.execute(
                "UPDATE skill_revisions SET owner_id = ?, scope = ?, repo_key = ?, status = ?, "
                "source = ?, l1_ref = ?, l1_holder_id = ?, resources_json = ?, high_risk = ? "
                "WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (
                    rec.owner_id,
                    rec.scope.value,
                    "" if rec.scope is SkillScope.OWNER else rec.source_repo_id,
                    rec.status.value,
                    rec.source_label
                    if rec.source_label in {s.value for s in SkillSource}
                    else SkillSource.AGENT_REPORTED.value,
                    l1_dig,
                    l1_hid,
                    json.dumps(res_meta),
                    hi_risk,
                    *ref.as_tuple(),
                ),
            )
            txn.db.execute(
                "UPDATE skill_heads SET head_status = ? "
                "WHERE head_skill_id = ? AND head_revision_epoch = ? AND head_revision = ? AND head_digest = ?",
                (rec.status.value, *ref.as_tuple()),
            )

    def __delitem__(self, ref: SkillRef) -> None:
        with self._rt.store.transaction() as txn:
            txn.db.execute(
                "DELETE FROM skill_revisions WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                ref.as_tuple(),
            )
            txn.db.execute(
                "DELETE FROM skill_heads WHERE head_skill_id = ? AND head_revision_epoch = ? "
                "AND head_revision = ? AND head_digest = ?",
                ref.as_tuple(),
            )

    def __contains__(self, ref: object) -> bool:
        return isinstance(ref, SkillRef) and self._skills.read_revision_by_ref(ref) is not None

    def snapshot(self) -> dict[SkillRef, SkillVersionRecord]:
        return self._all()


class LiveEvidencesProxy:
    """Dict-like proxy backed by ``episode_evidence`` + CAS in ``brain.db``."""

    def __init__(self, rt: Runtime, meta: dict[str, EvidenceRecord], add_ev: Callable[[EvidenceRecord], None]) -> None:
        self._rt = rt
        self._meta = meta
        self._add_ev = add_ev

    def __getitem__(self, ev_id: str) -> EvidenceRecord:
        return self._meta[ev_id]

    def __setitem__(self, ev_id: str, ev: EvidenceRecord) -> None:
        self._meta[ev_id] = ev
        dig = self._rt.store.cas.put(ev.content)
        hid = new_id()
        with self._rt.store.transaction() as txn:
            txn.hold(dig, "event", hid, RetentionClass.DURABLE, None)
            ep_id = f"ep-ev-{ev_id}"
            task_id = f"task-ev-{ev_id}"
            txn.db.execute(
                "UPDATE tasks SET owner_id = ?, repo_id = ? WHERE task_id = ?", (ev.owner_id, ev.repo_id, task_id)
            )
            txn.db.execute(
                "UPDATE episodes SET owner_id = ?, repo_id = ? WHERE episode_id = ?", (ev.owner_id, ev.repo_id, ep_id)
            )
            txn.db.execute(
                "UPDATE episode_evidence SET digest = ?, cas_holder_id = ? WHERE evidence_id = ?",
                (ev.digest, hid, ev_id),
            )

    def snapshot(self) -> dict[str, EvidenceRecord]:
        return dict(self._meta)


class LiveRevokedRefsProxy:
    """Mutable set-like proxy backed directly by ``skill_revocation`` in ``policy.db``."""

    def __init__(self, policy: PolicyStore) -> None:
        self._policy = policy

    def _snapshot(self) -> frozenset[SkillRef]:
        return frozenset(
            SkillRef(r.skill_id, r.revision_epoch, r.revision, r.digest)
            for r in self._policy.list_skill_revocations()
            if not r.skill_id.startswith("digest-")
        )

    def add(self, ref: SkillRef) -> None:
        self._policy.revoke_skill(
            skill_id=ref.skill_id,
            revision_epoch=ref.revision_epoch,
            revision=ref.revision,
            digest=ref.digest,
        )

    def clear(self) -> None:
        with self._policy._authority_tx() as db:
            apply_policy_v9(db)
            db.execute("DELETE FROM skill_revocations")

    def __contains__(self, item: object) -> bool:
        return isinstance(item, SkillRef) and item in self._snapshot()

    def __iter__(self) -> Iterator[SkillRef]:
        return iter(self._snapshot())

    def __len__(self) -> int:
        return len(self._snapshot())

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (set, frozenset)):
            return self._snapshot() == frozenset(other)
        return False


class LiveRevokedDigestsProxy:
    """Mutable set-like proxy backed by ``skill_revocation`` digest entries in ``policy.db``."""

    def __init__(self, policy: PolicyStore, now_fn: Callable[[], datetime]) -> None:
        self._policy = policy
        self._now = now_fn

    def _snapshot(self) -> frozenset[str]:
        return frozenset(r.digest for r in self._policy.list_skill_revocations())

    def add(self, digest: str) -> None:
        with self._policy._authority_tx() as db:
            apply_policy_v9(db)
            insert_skill_revocation(
                db,
                skill_id=f"digest-{digest.replace(':', '-')[:24]}",
                revision_epoch=0,
                revision=1,
                digest=digest,
                reason="revoked_digest",
                approval_id=None,
                now=self._now(),
            )

    def clear(self) -> None:
        with self._policy._authority_tx() as db:
            apply_policy_v9(db)
            db.execute("DELETE FROM skill_revocations")

    def __contains__(self, item: object) -> bool:
        return isinstance(item, str) and item in self._snapshot()

    def __iter__(self) -> Iterator[str]:
        return iter(self._snapshot())

    def __len__(self) -> int:
        return len(self._snapshot())

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (set, frozenset)):
            return self._snapshot() == frozenset(other)
        return False


class LiveDeliveriesProxy:
    """Dict-like proxy syncing synthetic/live deliveries into ``skill_deliveries`` in ``brain.db``."""

    def __init__(
        self,
        rt: Runtime,
        skills: SkillStore,
        meta: dict[str, tuple[str, str, str, tuple[SkillRef, ...]]],
        now_fn: Callable[[], datetime],
    ) -> None:
        self._rt = rt
        self._skills = skills
        self._meta = meta
        self._now = now_fn

    def __getitem__(self, dlv_id: str) -> tuple[str, str, str, tuple[SkillRef, ...]]:
        return self._meta[dlv_id]

    def __setitem__(self, dlv_id: str, val: tuple[str, str, str, tuple[SkillRef, ...]]) -> None:
        principal_id, repo_id, task_id, skill_refs = val
        self._meta[dlv_id] = val
        owner_rows = self._rt.policy._query("SELECT owner_id FROM repo_policy WHERE repo_id = ?", (repo_id,))
        owner_id = str(owner_rows[0][0]) if owner_rows else ""
        with self._rt.store.transaction() as txn:
            txn.db.execute("DELETE FROM skill_delivery_items WHERE delivery_id = ?", (dlv_id,))
            txn.db.execute("DELETE FROM skill_deliveries WHERE delivery_id = ?", (dlv_id,))
            txn.db.execute(
                "INSERT INTO skill_deliveries (delivery_id, task_id, owner_id, repo_id, checkout_id, "
                "principal_id, os_name, session_ref, selector_mode, query_text, delivered_at, "
                "restore_epoch, trust_generation) VALUES (?, ?, ?, ?, 'chk-proxy', ?, 'win32', NULL, "
                "'local', '', ?, 1, 1)",
                (dlv_id, task_id, owner_id, repo_id, principal_id, iso_utc(self._now())),
            )
            for idx, ref in enumerate(skill_refs):
                rev = self._skills.read_revision_by_ref(ref)
                fam = rev.family_id if rev is not None else "unknown"
                scp = rev.scope.value if rev is not None else "owner"
                st = rev.status.value if rev is not None else "active"
                txn.db.execute(
                    "INSERT INTO skill_delivery_items (delivery_id, item_order, skill_id, revision_epoch, "
                    "revision, digest, family_id, scope, status_at_delivery, read_mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'delivery')",
                    (dlv_id, idx, *ref.as_tuple(), fam, scp, st),
                )

    def __delitem__(self, dlv_id: str) -> None:
        del self._meta[dlv_id]
        with self._rt.store.transaction() as txn:
            txn.db.execute("DELETE FROM skill_delivery_items WHERE delivery_id = ?", (dlv_id,))
            txn.db.execute("DELETE FROM skill_deliveries WHERE delivery_id = ?", (dlv_id,))

    def __contains__(self, dlv_id: object) -> bool:
        return dlv_id in self._meta

    def __iter__(self) -> Iterator[str]:
        return iter(self._meta)

    def __len__(self) -> int:
        return len(self._meta)

    def get(
        self, dlv_id: str, default: tuple[str, str, str, tuple[SkillRef, ...]] | None = None
    ) -> tuple[str, str, str, tuple[SkillRef, ...]] | None:
        return self._meta.get(dlv_id, default)


class LiveReceiptsProxy:
    """Dict-like proxy syncing served receipts into ``artifact_send_attempt`` in ``brain.db``."""

    def __init__(self, rt: Runtime, meta: dict[str, ServedReceiptRecord]) -> None:
        self._rt = rt
        self._meta = meta

    def __getitem__(self, rcpt_id: str) -> ServedReceiptRecord:
        return self._meta[rcpt_id]

    def __setitem__(self, rcpt_id: str, rcpt: ServedReceiptRecord) -> None:
        self._meta[rcpt_id] = rcpt
        with self._rt.store.transaction() as txn:
            txn.db.execute("DELETE FROM artifact_send_attempt WHERE id = ?", (rcpt_id,))
            txn.db.execute(
                "INSERT INTO artifact_send_attempt (id, logical_result_id, principal_id, task_id, artifact_id, "
                "revision, digests_json, state, artifact_kind, revision_epoch, artifact_digest, delivery_id, "
                "read_mode) VALUES (?, ?, ?, ?, ?, ?, '[]', 'served_only', 'skill', ?, ?, ?, ?)",
                (
                    rcpt_id,
                    f"proxy-{rcpt_id}",
                    rcpt.principal_id,
                    rcpt.task_id or "",
                    rcpt.skill_ref.skill_id,
                    rcpt.skill_ref.revision,
                    rcpt.skill_ref.revision_epoch,
                    rcpt.skill_ref.digest,
                    rcpt.delivery_id,
                    rcpt.read_mode,
                ),
            )

    def __delitem__(self, rcpt_id: str) -> None:
        del self._meta[rcpt_id]
        with self._rt.store.transaction() as txn:
            txn.db.execute("DELETE FROM artifact_send_attempt WHERE id = ?", (rcpt_id,))

    def __contains__(self, rcpt_id: object) -> bool:
        return rcpt_id in self._meta

    def __iter__(self) -> Iterator[str]:
        return iter(self._meta)

    def __len__(self) -> int:
        return len(self._meta)

    def get(self, rcpt_id: str, default: ServedReceiptRecord | None = None) -> ServedReceiptRecord | None:
        return self._meta.get(rcpt_id, default)
