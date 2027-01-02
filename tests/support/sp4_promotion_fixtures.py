"""SP4-4 real runtime test backend & domain re-exports (`SP4_PROMOTION_SCOPE = 'runtime'`).

All pure promotion/content domain helpers come directly from ``superbrain.domain.skills``; all store,
policy, delivery, usage, merge, default-switch & dormant operations drive real ``SkillStore`` (v14),
``PolicyStore`` (v11), ``SkillService``, and ``SkillPromotionService`` over isolated SQLite runtimes.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import shutil
import sqlite3
import threading
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol, TypeVar, cast

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from superbrain.adapters.os import os_adapters
from superbrain.application._skill_promotion_eval import has_restricted_skill_lineage
from superbrain.application.privacy import PrivacyFilter
from superbrain.application.skill_promotion import SkillPromotionService
from superbrain.application.skills import SkillService
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.core._kernel_approval import (
    APPROVAL_TTL,
    CLI_HARNESS_ID,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    IssuedNonce,
    RiskLevel,
    SignerEnrollment,
    SignerRecord,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    FilterPolicy,
    Principal,
    RepoPolicy,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
    require_opaque_id,
)
from superbrain.domain.skills._md_commonmark import _iter_inline_blocks
from superbrain.domain.skills._md_path_scan import has_abs_posix_path as _has_abs_posix_path
from superbrain.domain.skills._project_content import check_project_content as _domain_check_project_content
from superbrain.domain.skills.promotion import (
    DEFAULT_DORMANT_IDLE_DAYS,
    DEFAULT_MIN_DISTINCT_REPOS,
    DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO,
    DEFAULT_MIN_READ_ACKS,
    MANIFEST_FIELD_TAGS,
    PROMOTION_MANIFEST_SCHEMA_VERSION,
    CanonicalPromotionItem,
    CanonicalPromotionManifest,
    DefaultSwitchEvaluation,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    ManifestFieldSpec,
    VariantMergeProposal,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_variant_merge_approval_message,
    compute_skill_closure_digests,
    compute_skill_version_digest,
    skill_ref_digest,
)
from superbrain.ports.skills import SkillDefaultProposalRecord
from superbrain.storage import _policy_approvals as approvals
from superbrain.storage._policy_skills_schema import (
    check_dr_lock_rows,
    query_dr_locks,
    query_skill_revocations,
)
from superbrain.storage._restore_epoch import read_restore_epoch, write_restore_epoch
from superbrain.storage._skill_models import DORMANT_COLS, read_owner_default_variant_sql
from superbrain.storage._skill_ops import insert_revision_and_update_head
from superbrain.storage._skill_restore import has_table
from superbrain.storage._skill_usage_store import record_skill_usage_event_in_db
from superbrain.storage.cas import HOLDERS_TABLE, blob_path
from superbrain.storage.handoffs import HandoffStore
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.kinds import RetentionClass
from superbrain.storage.layout import DataRoot, prepare_data_root, secure_subdirectories
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.runtime import Runtime
from superbrain.storage.skills import SkillStore
from superbrain.storage.store import Store
from superbrain.storage.writer import acquire_writer
from tests.support._sp4_runtime_proxies import (
    BatchPromotionResult,
    EdSshVerifier,
    EvidenceRecord,
    LineageSet,
    LiveDeliveriesProxy,
    LiveEvidencesProxy,
    LiveMergeProposalsProxy,
    LiveNonceSet,
    LiveQuarantineSet,
    LiveReceiptsProxy,
    LiveRepoPoliciesProxy,
    LiveRestrictions,
    LiveRevokedDigestsProxy,
    LiveRevokedRefsProxy,
    LiveSignersProxy,
    LiveSkillsProxy,
    PreparedSkillCandidate,
    ReadSkillResult,
    ServedReceiptRecord,
    SkillPinRecord,
    SkillResource,
    SkillStateRow,
    SkillUsageEvent,
    SkillVersionRecord,
    build_manifest_from_records,
    enroll_ed25519_signer,
    iso_utc,
    parse_utc,
    sign_approval_message,
    verify_ed25519_signature,
    verify_enrolled_signer_signature,
)
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import make_trusted_test_dir

SP4_PROMOTION_SCOPE: Literal["runtime"] = "runtime"
_OPEN_STORES: list[RuntimePromotionStore] = []
_MODULE_STORES: list[RuntimePromotionStore] = []
_CREATED_DIRS: list[Path] = []
_TEMPLATE_DIRS: list[Path] = []
_PENDING_ROOT_OWNERS: dict[Path, RuntimePromotionStore] = {}
_CREATED_DIR_IDS: dict[Path, tuple[int, int]] = {}
_ROOT_PINS: dict[Path, int] = {}
_DATASET_TEMPLATE_LOCK = threading.RLock()
_DATASET_TEMPLATE_CACHE: dict[Hashable, _PromotionDatasetTemplate] = {}
_T_DS = TypeVar("_T_DS")


class _RootReplacedError(RuntimeError):
    """A tracked root path now names a different directory; it is not deleted and no longer tracked."""


def _track_created_dir(path: Path) -> None:
    """Record the root's physical identity and keep it from being reused while it is tracked.

    POSIX: an open directory fd keeps the inode allocated, so a recreated path cannot get the same
    ``(st_dev, st_ino)``. Windows: NTFS file IDs carry a sequence number that changes on reuse.
    """
    _record_dir_id(path)
    _CREATED_DIRS.append(path)


def _record_dir_id(path: Path) -> None:
    st = os.lstat(path)
    if st.st_ino == 0:
        # Without a usable identity the root is never deleted by these helpers (left in place, untracked).
        raise RuntimeError(f"filesystem gives no usable directory identity; root left untracked: {path}")
    if hasattr(os, "O_DIRECTORY") and path not in _ROOT_PINS:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0))
        try:
            fst = os.fstat(fd)
            if (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino):
                raise RuntimeError(f"tracked root changed while being pinned: {path}")
        except BaseException:
            os.close(fd)
            raise
        _ROOT_PINS[path] = fd
    _CREATED_DIR_IDS[path] = (st.st_dev, st.st_ino)


def _dir_identity_matches(path: Path) -> bool:
    """True only if ``path`` still is the directory whose identity was recorded."""
    expected_id = _CREATED_DIR_IDS.get(path)
    if expected_id is None:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return (st.st_dev, st.st_ino) == expected_id


def _release_dir_id(path: Path) -> None:
    """Drop the identity and pin; never raises, so losing the evidence cannot skip what the caller does next."""
    _CREATED_DIR_IDS.pop(path, None)
    fd = _ROOT_PINS.pop(path, None)
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)


def _forget_created_dir(path: Path) -> None:
    _release_dir_id(path)
    while path in _CREATED_DIRS:
        _CREATED_DIRS.remove(path)


def _remove_tree(path: Path) -> None:
    """Delete ``path``; only a confirmed-absent root counts as removed (``Path.exists`` hides access errors)."""
    expected_id = _CREATED_DIR_IDS.get(path)
    if expected_id is not None:
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            _release_dir_id(path)
            return
        if (st.st_dev, st.st_ino) != expected_id:
            _forget_created_dir(path)
            raise _RootReplacedError(f"tracked root was replaced by another directory; not deleting: {path}")
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        # Python < 3.13 also raises this when a descendant vanishes mid-walk; only the root's absence counts.
        try:
            os.lstat(path)
        except FileNotFoundError:
            _release_dir_id(path)
            return
        raise
    _release_dir_id(path)


def cleanup_runtime_promotion_stores() -> None:
    """Close per-test ``RuntimePromotionStore`` instances and delete their temp roots."""
    errors: list[BaseException] = []
    failed_roots: set[Path] = set()
    for st in list(_OPEN_STORES):
        try:
            st.close()
        except Exception as exc:  # noqa: BLE001 - teardown retains failed store and collects every close error
            errors.append(exc)
            failed_roots.add(st.root_dir)
    skip_roots = failed_roots | {st.root_dir for st in _OPEN_STORES}
    for path in list(_CREATED_DIRS):
        if path in skip_roots:
            continue
        try:
            _remove_tree(path)
        except _RootReplacedError as exc:
            errors.append(exc)
            replaced_owner = _PENDING_ROOT_OWNERS.pop(path, None)
            if replaced_owner is not None:
                replaced_owner._owns_root = False
        except Exception as exc:  # noqa: BLE001 - teardown retains failed dir and collects every rmtree error
            errors.append(exc)
        else:
            owner = _PENDING_ROOT_OWNERS.pop(path, None)
            if owner is not None:
                owner._owns_root = False
            if path in _CREATED_DIRS:
                _CREATED_DIRS.remove(path)
    if errors:
        if len(errors) == 1:
            raise RuntimeError(f"cleanup_runtime_promotion_stores failed: {errors[0]}") from errors[0]
        raise RuntimeError(
            "cleanup_runtime_promotion_stores failed for "
            f"{len(errors)} item(s): " + "; ".join(str(err) for err in errors)
        ) from errors[0]


@atexit.register
def _cleanup_runtime_stores() -> None:
    with contextlib.suppress(Exception):
        cleanup_runtime_promotion_stores()
    for st in list(_MODULE_STORES):
        with contextlib.suppress(Exception):
            st.close()
    for path in list(_TEMPLATE_DIRS):
        with contextlib.suppress(Exception):
            _remove_tree(path)  # identity-checked: a replaced template path is left alone
    _TEMPLATE_DIRS.clear()


def check_project_content(
    resources: Sequence[SkillResource],
    *,
    forbidden_identifiers: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Run SP4-4 section 8.7 AST/path/privacy gate backed by real domain logic + ``PrivacyFilter``."""
    priv = PrivacyFilter()

    def _pcheck(payload: dict[str, JsonValue], _extra: dict[str, JsonValue]) -> tuple[int, int]:
        safe = priv.apply(payload, FilterPolicy())
        return safe.redacted_count, safe.stripped_keys_count

    return _domain_check_project_content(resources, forbidden_identifiers=forbidden_identifiers, privacy_check=_pcheck)


build_batch_promotion_manifest = build_manifest_from_records


def record_skill_submission(
    db: sqlite3.Connection,
    ref: SkillRef,
    *,
    owner_id: str,
    repo_id: str,
    stamp: str,
    evidence_ids: Sequence[str] = (),
    expected_evidence: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """What the brain writes when an agent submits a skill: the task, its episode and the outcome. Returns the task."""
    task_id, episode_id = f"task-sub-{new_id()}", f"ep-sub-{new_id()}"
    db.execute(
        "INSERT INTO tasks (task_id, owner_id, repo_id, checkout_id, task_state, task_state_source, created_at, "
        "updated_at) VALUES (?, ?, ?, 'chk-seed', 'completed', 'agent_reported', ?, ?)",
        (task_id, owner_id, repo_id, stamp, stamp),
    )
    db.execute(
        "INSERT INTO episodes (episode_id, task_id, owner_id, repo_id, checkout_id, principal_id, session_ref, "
        "has_handoff_op, evidence_ids_json, created_at) "
        "VALUES (?, ?, ?, ?, 'chk-seed', 'seed-op', 's-seed', 0, '[]', ?)",
        (episode_id, task_id, owner_id, repo_id, stamp),
    )
    payload = {
        "skill_ref": ref.to_dict(), "evidence_ids": list(evidence_ids),
        "expected_evidence": {key: dict(value) for key, value in (expected_evidence or {}).items()},
    }
    db.execute(
        "INSERT INTO skill_submission_outcomes (episode_id, owner_id, repo_id, principal_id, payload_json, created_at, "
        "checkout_id) VALUES (?, ?, ?, 'seed-op', ?, ?, NULL)",
        (episode_id, owner_id, repo_id, json.dumps(payload), stamp),
    )
    return task_id


@dataclass(frozen=True)
class PromotionStateSnapshot:
    skills: Mapping[SkillRef, SkillStateRow]
    project_heads: Mapping[tuple[str, str, str, str], SkillRef]
    owner_heads: Mapping[tuple[str, str, str], SkillRef]
    owner_defaults: Mapping[tuple[str, str], str]
    repo_pins: Mapping[tuple[str, str, str], SkillRef]
    variant_activity: Mapping[tuple[str, str, str], datetime]
    issued_nonces: Mapping[str, tuple[IssuedNonce, datetime]]
    consumed_nonces: frozenset[str]
    evidences: Mapping[str, EvidenceRecord]
    revoked_evidence_ids: frozenset[str]
    evidence_acl: Mapping[tuple[str, str], Literal["allowed", "not_found", "quarantined"]]
    quarantined_digests: frozenset[str]
    revoked_skill_refs: frozenset[SkillRef]
    revoked_skill_digests: frozenset[str]
    merge_proposals: Mapping[str, VariantMergeProposal]
    usage_events: tuple[SkillUsageEvent, ...]
    deliveries: Mapping[str, tuple[str, str, str, tuple[SkillRef, ...]]]
    issued_served_receipts: Mapping[str, ServedReceiptRecord]
    dormancy_refreshed_receipts: frozenset[str]
    repo_policies: Mapping[str, RepoPolicy]
    grants: frozenset[tuple[str, str]]
    registered_principals: Mapping[str, Principal]
    checkout_ids: frozenset[str]
    signers: Mapping[str, SignerRecord]
    trust_generation: int
    restore_epoch: int
    policy_locked: bool
    default_threshold_config: DefaultThresholdConfig
    consumed_project_ack_receipts: frozenset[str]
    consumed_project_ack_ids: frozenset[str]
    authenticated_usage_indices: frozenset[int]
    admitted_owner_delivery_indices: frozenset[int]
    recorded_usage_event_keys: frozenset[tuple[str, str, str, str]]
    delivery_seq: int
    receipt_seq: int


class PromotionBackendProtocol(Protocol):
    scope_label: Literal["runtime"]

    def capture_state(self, *, repo_principals: Mapping[str, Principal]) -> PromotionStateSnapshot: ...
    def issue_nonce(
        self, *, action: ApprovalAction, subject_id: str, risk_level: RiskLevel, now: datetime
    ) -> IssuedNonce: ...
    def commit_batch_promotion(
        self,
        principal: Principal,
        manifest: CanonicalPromotionManifest,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> BatchPromotionResult: ...
    def prepare_task(
        self, principal: Principal, repo_id: str, *, group_id: str | None = None
    ) -> list[PreparedSkillCandidate]: ...
    def get_artifact(
        self,
        principal: Principal,
        repo_id: str,
        skill_ref: SkillRef | None = None,
        *,
        delivery_id: str | None = None,
        task_id: str | None = None,
    ) -> ReadSkillResult: ...
    def read_evidence(self, principal: Principal, repo_id: str, evidence_id: str) -> EvidenceRecord: ...


def assert_promotion_state_unchanged(before: PromotionStateSnapshot, after: PromotionStateSnapshot) -> None:
    """Assert every store, policy, CAS, ACL, usage, and authority slice remained identical across failure."""
    pairs = (
        ("skills table", before.skills, after.skills),
        ("project_heads", before.project_heads, after.project_heads),
        ("owner_heads", before.owner_heads, after.owner_heads),
        ("owner_defaults", before.owner_defaults, after.owner_defaults),
        ("repo_pins", before.repo_pins, after.repo_pins),
        ("variant_activity", before.variant_activity, after.variant_activity),
        ("issued_nonces", before.issued_nonces, after.issued_nonces),
        ("consumed_nonces", before.consumed_nonces, after.consumed_nonces),
        ("evidences", before.evidences, after.evidences),
        ("revoked_evidence_ids", before.revoked_evidence_ids, after.revoked_evidence_ids),
        ("evidence_acl", before.evidence_acl, after.evidence_acl),
        ("quarantined_digests", before.quarantined_digests, after.quarantined_digests),
        ("revoked_skill_refs", before.revoked_skill_refs, after.revoked_skill_refs),
        ("revoked_skill_digests", before.revoked_skill_digests, after.revoked_skill_digests),
        ("merge_proposals", before.merge_proposals, after.merge_proposals),
        ("usage_events", before.usage_events, after.usage_events),
        ("deliveries", before.deliveries, after.deliveries),
        ("issued_served_receipts", before.issued_served_receipts, after.issued_served_receipts),
        ("dormancy_refreshed_receipts", before.dormancy_refreshed_receipts, after.dormancy_refreshed_receipts),
        ("repo_policies", before.repo_policies, after.repo_policies),
        ("grants", before.grants, after.grants),
        ("registered_principals", before.registered_principals, after.registered_principals),
        ("checkout_ids", before.checkout_ids, after.checkout_ids),
        ("signers", before.signers, after.signers),
        ("trust_generation", before.trust_generation, after.trust_generation),
        ("restore_epoch", before.restore_epoch, after.restore_epoch),
        ("policy_locked", before.policy_locked, after.policy_locked),
        ("default_threshold_config", before.default_threshold_config, after.default_threshold_config),
        ("consumed_project_ack_receipts", before.consumed_project_ack_receipts, after.consumed_project_ack_receipts),
        ("consumed_project_ack_ids", before.consumed_project_ack_ids, after.consumed_project_ack_ids),
        ("authenticated_usage_indices", before.authenticated_usage_indices, after.authenticated_usage_indices),
        (
            "admitted_owner_delivery_indices",
            before.admitted_owner_delivery_indices,
            after.admitted_owner_delivery_indices,
        ),
        ("recorded_usage_event_keys", before.recorded_usage_event_keys, after.recorded_usage_event_keys),
        ("delivery_seq", before.delivery_seq, after.delivery_seq),
        ("receipt_seq", before.receipt_seq, after.receipt_seq),
    )
    for label, b_val, a_val in pairs:
        assert a_val == b_val, f"{label} changed unexpectedly"


def assert_batch_promotion_transition(
    before: PromotionStateSnapshot,
    after: PromotionStateSnapshot,
    *,
    promoted_refs: Sequence[SkillRef],
    owner_id: str,
    source_repo_id: str,
    reader_repo_id: str,
    expected_unchanged_pins: Mapping[tuple[str, str, str], SkillRef],
    private_evidence_ids: Sequence[str],
) -> None:
    promoted_set = set(promoted_refs)
    for ref in promoted_refs:
        b_row = before.skills[ref]
        a_row = after.skills[ref]
        assert b_row.scope is SkillScope.PROJECT
        assert b_row.promoted is False
        assert a_row.scope is SkillScope.OWNER
        assert a_row.promoted is True
        assert a_row.ref == b_row.ref
        assert a_row.closure_digests == b_row.closure_digests
        assert a_row.lineage == b_row.lineage
        assert after.owner_heads[(owner_id, a_row.group_id, a_row.variant_id)] == ref
    for ref, row in before.skills.items():
        if ref not in promoted_set:
            assert after.skills[ref] == row, f"unpromoted skill {ref} was modified"
    for pin_key, pin_ref in expected_unchanged_pins.items():
        assert after.repo_pins[pin_key] == pin_ref, f"pin {pin_key} shifted!"
    for ev_id in private_evidence_ids:
        assert before.evidence_acl[(source_repo_id, ev_id)] == "allowed"
        assert after.evidence_acl[(source_repo_id, ev_id)] == "allowed"
        assert before.evidence_acl[(reader_repo_id, ev_id)] == "not_found"
        assert after.evidence_acl[(reader_repo_id, ev_id)] == "not_found"
    assert after.evidences == before.evidences


@dataclass(frozen=True)
class DatasetRefs:
    store_id: str
    owner_id: str
    other_owner_id: str
    repo_x: str
    repo_y: str
    repo_other: str
    principal_x: Principal
    principal_y: Principal
    principal_other: Principal
    operator_cli: Principal
    signer: SignerRecord
    signer_key: Ed25519PrivateKey
    alpha_v1: SkillVersionRecord
    alpha_v2: SkillVersionRecord
    beta_v1: SkillVersionRecord
    gamma_v1: SkillVersionRecord
    ev_alpha_1: EvidenceRecord
    ev_alpha_2: EvidenceRecord
    ev_beta_1: EvidenceRecord
    ev_gamma_1: EvidenceRecord
    pin_x_alpha: SkillPinRecord


class _ProxyDictView(dict[object, object]):
    """Readonly snapshot view supporting ``==`` and key lookup over DB-backed proxies."""


_T_NOW = TypeVar("_T_NOW")


@dataclass(frozen=True)
class _StoreTemplateSnapshot:
    now: datetime
    restore_epoch: int
    default_threshold_config: DefaultThresholdConfig
    revoked_evidence_ids: tuple[str, ...]
    evidences_meta: dict[str, EvidenceRecord]
    skill_meta: dict[SkillRef, tuple[str, LineageSet, tuple[str, ...], tuple[SkillRef, ...], int, str]]
    extra_lineage: dict[SkillRef, LineageSet]
    checkout_ids: frozenset[str]
    deliveries_meta: dict[str, tuple[str, str, str, tuple[SkillRef, ...]]]
    issued_receipts: dict[str, ServedReceiptRecord]
    dormancy_refreshed_receipts: frozenset[str]
    usage_events: tuple[SkillUsageEvent, ...]
    consumed_project_ack_receipts: frozenset[str]
    consumed_project_ack_ids: frozenset[str]
    authenticated_usage_indices: frozenset[int]
    admitted_owner_delivery_indices: frozenset[int]
    recorded_usage_event_keys: frozenset[tuple[str, str, str, str]]
    delivery_seq: int
    receipt_seq: int


@dataclass(frozen=True)
class _PromotionDatasetTemplate:
    tpl_dir: Path
    owner_id: str
    trust_generation: int
    snapshot: _StoreTemplateSnapshot
    payload: object


def _copy_cas_tree(src_cas: Path, dst_cas: Path) -> None:
    if not src_cas.is_dir():
        return
    for shard in src_cas.iterdir():
        if shard.is_dir():
            dst_shard = dst_cas / shard.name
            dst_shard.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                os.chmod(dst_shard, 0o700)
            for blob in shard.iterdir():
                if blob.is_file():
                    dst_blob = dst_shard / blob.name
                    shutil.copyfile(blob, dst_blob)
                    if os.name != "nt":
                        os.chmod(dst_blob, 0o600)


class _SecureFilePort(Protocol):
    def secure_file(self, path: Path) -> None: ...


def _rotate_store_identity_and_checkpoint(
    root: DataRoot,
    perms: _SecureFilePort,
    *,
    rotate_ids: bool,
    checkpoint: bool,
) -> str | None:
    """Assign a fresh ``store_id`` and ``request_digest_key`` on closed DBs and/or checkpoint WAL."""
    new_sid = new_id() if rotate_ids else None
    for db_p in (root.policy_db, root.store_db):
        conn = sqlite3.connect(db_p, timeout=5.0)
        try:
            if not checkpoint:
                conn.execute("PRAGMA synchronous = OFF")
            if new_sid is not None:
                cur = conn.execute("UPDATE meta SET value = ? WHERE key = 'store_id'", (new_sid,))
                assert cur.rowcount == 1
                if db_p == root.policy_db:
                    has_digest_key = (
                        conn.execute(
                            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'request_digest_key'"
                        ).fetchone()
                        is not None
                    )
                    if has_digest_key:
                        cur_k = conn.execute(
                            "UPDATE request_digest_key SET id = ?, key_bytes = ?",
                            (new_id(), os.urandom(32)),
                        )
                        assert cur_k.rowcount == 1
                conn.commit()
            if checkpoint:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("PRAGMA journal_mode = DELETE")
        finally:
            conn.close()
        assert not os.path.lexists(str(db_p) + "-wal")
        assert not os.path.lexists(str(db_p) + "-shm")
        perms.secure_file(db_p)
    if os.path.lexists(root.restore_epoch_path):
        perms.secure_file(root.restore_epoch_path)
    return new_sid


def _checkpoint_closed_template_dbs(root: DataRoot) -> None:
    _rotate_store_identity_and_checkpoint(root, os_adapters().permissions, rotate_ids=False, checkpoint=True)


def _with_now_ctx(clock: FakeClock, now: datetime, fn: Callable[[], _T_NOW]) -> _T_NOW:
    prev = clock.now()
    clock.set(now)
    try:
        return fn()
    finally:
        clock.set(prev)


class RuntimePromotionStore:
    """Real SQLite-backed SP4-4 runtime harness over ``SkillStore v14`` + ``PolicyStore v11``."""

    scope_label: Literal["runtime"] = SP4_PROMOTION_SCOPE

    def __init__(
        self,
        *,
        store_id: str = "",
        owner_id: str,
        trust_generation: int = 1,
        restore_epoch: int = 1,
        now: datetime | None = None,
        default_threshold_config: DefaultThresholdConfig | None = None,
    ) -> None:
        self.owner_id = owner_id
        self.clock = FakeClock(now or datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
        from superbrain.adapters.os import os_adapters

        self.adapters = os_adapters(clock=self.clock)
        self.root_dir = make_trusted_test_dir("sp4-promo")
        _track_created_dir(self.root_dir)
        self.rt = open_kernel_job_runtime(
            self.root_dir,
            self.adapters,
            role="sp4-promo",
        )
        _ = store_id
        self.store_id = self.rt.store.store_id
        self.skill_store = SkillStore(self.rt.store, self.rt.policy)
        self.handoffs = HandoffStore(self.rt.store, self.rt.policy)
        self.ssh_verifier = EdSshVerifier()
        self.skill_service = SkillService(skills=self.skill_store, policy=self.rt.policy, clock=self.clock)
        self.revoked_evidence_ids: set[str] = set()
        self._evidences_meta: dict[str, EvidenceRecord] = {}
        self._skill_meta: dict[SkillRef, tuple[str, LineageSet, tuple[str, ...], tuple[SkillRef, ...], int, str]] = {}
        self._extra_lineage: dict[SkillRef, LineageSet] = {}
        self._restrictions = LiveRestrictions(
            policy=self.rt.policy,
            revoked_evidence_ids=self.revoked_evidence_ids,
            get_evidences=lambda: self._evidences_meta,
            extra_lineage=self._extra_lineage,
        )
        self.default_threshold_config = default_threshold_config or DefaultThresholdConfig()
        self.promotion_service = SkillPromotionService(
            store=self.rt.store,
            skills=self.skill_store,
            policy=self.rt.policy,
            clock=self.clock,
            ssh_verifier=self.ssh_verifier,
            restrictions=self._restrictions,
            default_threshold_policy=self.default_threshold_config,
        )
        write_restore_epoch(self.rt.store.root.store_dir, restore_epoch, self.adapters)
        if trust_generation != 1:
            self.rt.policy._write_generation(trust_generation)
        with self.rt.policy._authority_tx() as db:
            db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('store_owner', ?)", (owner_id,))

        self._checkout_ids: set[str] = set()
        self._deliveries_meta: dict[str, tuple[str, str, str, tuple[SkillRef, ...]]] = {}
        self._issued_receipts: dict[str, ServedReceiptRecord] = {}
        self._dormancy_refreshed_receipts: set[str] = set()
        self._usage_events: list[SkillUsageEvent] = []
        self._consumed_project_ack_receipts: set[str] = set()
        self._consumed_project_ack_ids: set[str] = set()
        self._authenticated_usage_indices: set[int] = set()
        self._admitted_owner_delivery_indices: set[int] = set()
        self._recorded_usage_event_keys: set[tuple[str, str, str, str]] = set()
        self._delivery_seq = 0
        self._receipt_seq = 0
        self._closed = False
        self._owns_root = True

        self.consumed_nonces = LiveNonceSet(self.rt.policy, self.clock.now)
        self.quarantined_digests = LiveQuarantineSet(self.rt.policy)
        self.revoked_skill_refs = LiveRevokedRefsProxy(self.rt.policy)
        self.revoked_skill_digests = LiveRevokedDigestsProxy(self.rt.policy, self.clock.now)
        self.deliveries = LiveDeliveriesProxy(self.rt, self.skill_store, self._deliveries_meta, self.clock.now)
        self.issued_served_receipts = LiveReceiptsProxy(self.rt, self._issued_receipts)
        self.repo_policies = LiveRepoPoliciesProxy(self.rt.policy, self.clock.now)
        self.signers = LiveSignersProxy(self.rt.policy)
        self.merge_proposals = LiveMergeProposalsProxy(self.rt, self.clock.now)
        self.skills = LiveSkillsProxy(
            self.rt,
            self.skill_store,
            self.clock.now,
            self._skill_meta,
            lambda r, **kw: self.add_skill(r, **kw),
        )
        self.evidences = LiveEvidencesProxy(self.rt, self._evidences_meta, self.add_evidence)
        _OPEN_STORES.append(self)

    def _init_runtime_proxies(self) -> None:
        self.skill_store = SkillStore(self.rt.store, self.rt.policy)
        self.handoffs = HandoffStore(self.rt.store, self.rt.policy)
        self.ssh_verifier = EdSshVerifier()
        self.skill_service = SkillService(skills=self.skill_store, policy=self.rt.policy, clock=self.clock)
        self._restrictions = LiveRestrictions(
            policy=self.rt.policy,
            revoked_evidence_ids=self.revoked_evidence_ids,
            get_evidences=lambda: self._evidences_meta,
            extra_lineage=self._extra_lineage,
        )
        self.promotion_service = SkillPromotionService(
            store=self.rt.store,
            skills=self.skill_store,
            policy=self.rt.policy,
            clock=self.clock,
            ssh_verifier=self.ssh_verifier,
            restrictions=self._restrictions,
            default_threshold_policy=self.default_threshold_config,
        )
        self.consumed_nonces = LiveNonceSet(self.rt.policy, self.clock.now)
        self.quarantined_digests = LiveQuarantineSet(self.rt.policy)
        self.revoked_skill_refs = LiveRevokedRefsProxy(self.rt.policy)
        self.revoked_skill_digests = LiveRevokedDigestsProxy(self.rt.policy, self.clock.now)
        self.deliveries = LiveDeliveriesProxy(self.rt, self.skill_store, self._deliveries_meta, self.clock.now)
        self.issued_served_receipts = LiveReceiptsProxy(self.rt, self._issued_receipts)
        self.repo_policies = LiveRepoPoliciesProxy(self.rt.policy, self.clock.now)
        self.signers = LiveSignersProxy(self.rt.policy)
        self.merge_proposals = LiveMergeProposalsProxy(self.rt, self.clock.now)
        self.skills = LiveSkillsProxy(
            self.rt,
            self.skill_store,
            self.clock.now,
            self._skill_meta,
            lambda r, **kw: self.add_skill(r, **kw),
        )
        self.evidences = LiveEvidencesProxy(self.rt, self._evidences_meta, self.add_evidence)

    @classmethod
    def _from_cloned_template(cls, tpl: _PromotionDatasetTemplate) -> RuntimePromotionStore:
        snap = tpl.snapshot
        clock = FakeClock(snap.now)
        adapters = os_adapters(clock=clock)
        root_dir = make_trusted_test_dir("sp4-promo")
        _track_created_dir(root_dir)
        tpl_root = DataRoot.at(tpl.tpl_dir)
        data_root = prepare_data_root(root_dir, adapters)
        lease = acquire_writer(data_root, adapters)
        handlers, kinds_obj = kernel_store_extensions()
        policy: PolicyStore | None = None
        store: Store | None = None
        try:
            secure_subdirectories(data_root, lease, adapters)
            shutil.copyfile(tpl_root.policy_db, data_root.policy_db)
            shutil.copyfile(tpl_root.store_db, data_root.store_db)
            if os.path.lexists(tpl_root.restore_epoch_path):
                shutil.copyfile(tpl_root.restore_epoch_path, data_root.restore_epoch_path)
            _rotate_store_identity_and_checkpoint(
                data_root, adapters.permissions, rotate_ids=True, checkpoint=False
            )
            _copy_cas_tree(tpl_root.cas_dir, data_root.cas_dir)
            if not _dir_identity_matches(tpl.tpl_dir):
                raise RuntimeError(f"cached template directory was replaced during clone: {tpl.tpl_dir}")
            policy = PolicyStore.open(data_root, lease, adapters, migrations=KERNEL_POLICY_MIGRATIONS)
            store = Store.open(
                data_root, lease, adapters, policy, handlers, kinds_obj, migrations=KERNEL_STORE_MIGRATIONS
            )
            policy.mark_store_published()
        except BaseException as err:
            try:
                if store is not None and not store.closed:
                    store.close()
            except BrainError as cleanup:
                err.add_note(f"closing the store after the failure also failed: {cleanup}")
            try:
                if policy is not None and not policy.closed:
                    policy.close()
            except BrainError as cleanup:
                err.add_note(f"closing the policy store after the failure also failed: {cleanup}")
            finally:
                if lease.open_handles():
                    err.add_note(f"the writer lock stays held: {sorted(lease.open_handles())} could not be closed")
                else:
                    lease.release()
            raise

        inst = cls.__new__(cls)
        inst.owner_id = tpl.owner_id
        inst.clock = clock
        inst.adapters = adapters
        inst.root_dir = root_dir
        inst.rt = Runtime(root=data_root, lease=lease, policy=policy, store=store, os_=adapters)
        inst.store_id = inst.rt.store.store_id
        inst.revoked_evidence_ids = set(snap.revoked_evidence_ids)
        inst._evidences_meta = dict(snap.evidences_meta)
        inst._skill_meta = dict(snap.skill_meta)
        inst._extra_lineage = dict(snap.extra_lineage)
        inst.default_threshold_config = snap.default_threshold_config
        inst._checkout_ids = set(snap.checkout_ids)
        inst._deliveries_meta = dict(snap.deliveries_meta)
        inst._issued_receipts = dict(snap.issued_receipts)
        inst._dormancy_refreshed_receipts = set(snap.dormancy_refreshed_receipts)
        inst._usage_events = list(snap.usage_events)
        inst._consumed_project_ack_receipts = set(snap.consumed_project_ack_receipts)
        inst._consumed_project_ack_ids = set(snap.consumed_project_ack_ids)
        inst._authenticated_usage_indices = set(snap.authenticated_usage_indices)
        inst._admitted_owner_delivery_indices = set(snap.admitted_owner_delivery_indices)
        inst._recorded_usage_event_keys = set(snap.recorded_usage_event_keys)
        inst._delivery_seq = snap.delivery_seq
        inst._receipt_seq = snap.receipt_seq
        inst._closed = False
        inst._owns_root = True
        inst._init_runtime_proxies()
        _OPEN_STORES.append(inst)
        return inst

    def _capture_template_snapshot(self) -> _StoreTemplateSnapshot:
        return _StoreTemplateSnapshot(
            now=self.clock.now(),
            restore_epoch=self.restore_epoch,
            default_threshold_config=self.default_threshold_config,
            revoked_evidence_ids=tuple(sorted(self.revoked_evidence_ids)),
            evidences_meta=dict(self._evidences_meta),
            skill_meta=dict(self._skill_meta),
            extra_lineage=dict(self._extra_lineage),
            checkout_ids=frozenset(self._checkout_ids),
            deliveries_meta=dict(self._deliveries_meta),
            issued_receipts=dict(self._issued_receipts),
            dormancy_refreshed_receipts=frozenset(self._dormancy_refreshed_receipts),
            usage_events=tuple(self._usage_events),
            consumed_project_ack_receipts=frozenset(self._consumed_project_ack_receipts),
            consumed_project_ack_ids=frozenset(self._consumed_project_ack_ids),
            authenticated_usage_indices=frozenset(self._authenticated_usage_indices),
            admitted_owner_delivery_indices=frozenset(self._admitted_owner_delivery_indices),
            recorded_usage_event_keys=frozenset(self._recorded_usage_event_keys),
            delivery_seq=self._delivery_seq,
            receipt_seq=self._receipt_seq,
        )

    def retain_across_tests(self) -> None:
        """Move store out of per-test ``cleanup_runtime_promotion_stores`` tracking for module fixtures."""
        if self in _OPEN_STORES:
            _OPEN_STORES.remove(self)
        if self.root_dir in _CREATED_DIRS:
            _CREATED_DIRS.remove(self.root_dir)
        if self not in _MODULE_STORES:
            _MODULE_STORES.append(self)

    def close(self) -> None:
        if not self._closed:
            self.rt.close()
            self._closed = True
        if self in _OPEN_STORES:
            _OPEN_STORES.remove(self)
        if self in _MODULE_STORES:
            _MODULE_STORES.remove(self)
        if not self._owns_root:
            return  # removal already completed, or the root was handed over as a template
        try:
            _remove_tree(self.root_dir)
        except _RootReplacedError:
            self._owns_root = False
            _PENDING_ROOT_OWNERS.pop(self.root_dir, None)
            raise
        except BaseException:
            if self.root_dir not in _CREATED_DIRS:
                _CREATED_DIRS.append(self.root_dir)
            _PENDING_ROOT_OWNERS[self.root_dir] = self
            raise
        self._owns_root = False
        _PENDING_ROOT_OWNERS.pop(self.root_dir, None)
        if self.root_dir in _CREATED_DIRS:
            _CREATED_DIRS.remove(self.root_dir)

    @property
    def now(self) -> datetime:
        return self.clock.now()

    @now.setter
    def now(self, val: datetime) -> None:
        self.clock.set(val)

    @property
    def restore_epoch(self) -> int:
        return read_restore_epoch(self.rt.store.root, schema_version=self.rt.store.schema_version, os_=self.adapters)

    @restore_epoch.setter
    def restore_epoch(self, value: int) -> None:
        write_restore_epoch(self.rt.store.root.store_dir, value, self.adapters)

    @property
    def trust_generation(self) -> int:
        return self.rt.policy.trust_generation()

    @trust_generation.setter
    def trust_generation(self, value: int) -> None:
        self.rt.policy._write_generation(value)

    @property
    def policy_locked(self) -> bool:
        return self.rt.policy.is_skill_serving_blocked_by_dr_lock(self.restore_epoch)

    @policy_locked.setter
    def policy_locked(self, value: bool) -> None:
        with self.rt.policy._authority_tx() as db:
            db.execute("DELETE FROM skill_block_reconcile_locks")
            if value:
                db.execute(
                    "INSERT INTO skill_block_reconcile_locks (lock_id, state, trigger_reason, created_at, "
                    "created_trust_generation, approved_restore_epoch) VALUES (?, 'locked', 'test_lock', ?, ?, NULL)",
                    (new_id(), iso_utc(self.now), self.trust_generation),
                )

    @property
    def grants(self) -> set[tuple[str, str]]:
        rows = self.rt.policy._query("SELECT principal_id, repo_id FROM repo_grant", ())
        return {(str(r[0]), str(r[1])) for r in rows}

    @property
    def registered_principals(self) -> dict[str, Principal]:
        rows = self.rt.policy._query("SELECT id, owner_id, harness_id, machine_id FROM principal", ())
        return {str(r[0]): Principal(str(r[0]), str(r[1]), str(r[2]), str(r[3])) for r in rows}

    @property
    def checkout_ids(self) -> frozenset[str]:
        rows = self.rt.policy._query("SELECT checkout_id FROM workspace_checkout", ())
        return frozenset(str(r[0]) for r in rows) | frozenset(self._checkout_ids)

    @property
    def repo_pins(self) -> dict[tuple[str, str, str], SkillRef]:
        return {(p.owner_id, p.repo_id, p.family_id): p.ref for p in self.skill_store.list_pins()}

    @property
    def owner_defaults(self) -> dict[tuple[str, str], str]:
        heads = self.skill_store.list_scope_head_rows(owner_id=self.owner_id, scope=SkillScope.OWNER, repo_key="")
        fams = {r.family_id for r in heads}
        conn = sqlite3.connect(self.rt.store.root.store_db)
        try:
            if has_table(conn, "skill_default_proposals"):
                for (g,) in conn.execute(
                    "SELECT DISTINCT group_id FROM skill_default_proposals WHERE owner_id = ?", (self.owner_id,)
                ).fetchall():
                    fams.add(str(g))
        finally:
            conn.close()
        out: dict[tuple[str, str], str] = {}
        for fam in sorted(fams):
            dv = self.skill_store.read_owner_default_variant(self.owner_id, fam)
            if dv is not None:
                out[(self.owner_id, fam)] = dv
        return out

    @property
    def project_heads(self) -> dict[tuple[str, str, str, str], SkillRef]:
        conn = sqlite3.connect(self.rt.store.root.store_db)
        try:
            res = conn.execute(
                "SELECT r.owner_id, h.repo_key, h.family_id, h.variant_key, "
                "h.head_skill_id, h.head_revision_epoch, h.head_revision, h.head_digest "
                "FROM skill_heads AS h JOIN skill_revisions AS r ON r.skill_id = h.head_skill_id "
                "AND r.revision_epoch = h.head_revision_epoch AND r.revision = h.head_revision "
                "AND r.digest = h.head_digest "
                "WHERE h.scope = 'project' AND h.head_status != 'pending_approval'"
            ).fetchall()
            return {
                (str(r[0]), str(r[1]), str(r[2]), str(r[3])): SkillRef(str(r[4]), int(r[5]), int(r[6]), str(r[7]))
                for r in res
            }
        finally:
            conn.close()

    @property
    def variant_activity(self) -> dict[tuple[str, str, str], datetime]:
        return {
            (d.owner_id, d.group_id, d.variant_key): parse_utc(d.last_activity_at)
            for d in self.skill_store.list_dormant_states(self.owner_id)
        }

    @property
    def usage_events(self) -> list[SkillUsageEvent]:
        return self._usage_events

    @property
    def dormancy_refreshed_receipts(self) -> set[str]:
        return self._dormancy_refreshed_receipts

    @property
    def consumed_project_ack_receipts(self) -> set[str]:
        return self._consumed_project_ack_receipts

    @property
    def consumed_project_ack_ids(self) -> set[str]:
        return self._consumed_project_ack_ids

    @property
    def authenticated_usage_indices(self) -> set[int]:
        return self._authenticated_usage_indices

    @property
    def admitted_owner_delivery_indices(self) -> set[int]:
        return self._admitted_owner_delivery_indices

    @property
    def recorded_usage_event_keys(self) -> set[tuple[str, str, str, str]]:
        return self._recorded_usage_event_keys

    def set_default_threshold_config(self, config: DefaultThresholdConfig) -> None:
        self.default_threshold_config = config
        self.promotion_service.set_default_threshold_policy(config)

    def register_repo(
        self,
        policy: RepoPolicy,
        *,
        principals: Sequence[Principal] = (),
        checkout_ids: Sequence[str] = (),
    ) -> None:
        validated_chks = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        for p in principals:
            if p.owner_id != policy.owner_id:
                raise BrainError(ErrorCode.IDENTITY_MISMATCH, "principal owner_id mismatch for repo policy")
            require_opaque_id(p.principal_id, label="principal_id")
        require_opaque_id(policy.repo_id, label="repo_id")
        now_s = iso_utc(self.now)
        with self.rt.policy._authority_tx() as db:
            db.execute(
                "INSERT INTO repo_policy (repo_id, owner_id, provider_egress_enabled, automatic_capture_enabled, "
                "manual_submission_enabled, updated_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(repo_id) DO UPDATE SET owner_id = excluded.owner_id, "
                "provider_egress_enabled = excluded.provider_egress_enabled, "
                "automatic_capture_enabled = excluded.automatic_capture_enabled, "
                "manual_submission_enabled = excluded.manual_submission_enabled, updated_at = excluded.updated_at",
                (
                    policy.repo_id,
                    policy.owner_id,
                    1 if policy.provider_egress_enabled else 0,
                    1 if policy.automatic_capture_enabled else 0,
                    1 if policy.manual_submission_enabled else 0,
                    now_s,
                ),
            )
            db.execute(
                "DELETE FROM repo_grant WHERE repo_id = ? AND principal_id IN "
                "(SELECT id FROM principal WHERE owner_id != ?)",
                (policy.repo_id, policy.owner_id),
            )
            for p in principals:
                db.execute(
                    "INSERT OR IGNORE INTO principal (id, owner_id, harness_id, machine_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (p.principal_id, p.owner_id, p.harness_id, p.machine_id, now_s),
                )
                db.execute(
                    "INSERT OR IGNORE INTO repo_grant (principal_id, repo_id, granted_intent_id, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (p.principal_id, policy.repo_id, new_id(), now_s),
                )
            db.execute("DELETE FROM workspace_checkout WHERE repo_id = ?", (policy.repo_id,))
            existing_mach = db.execute(
                "SELECT machine_id FROM principal WHERE owner_id = ? LIMIT 1", (policy.owner_id,)
            ).fetchone()
            mach = (
                principals[0].machine_id
                if principals
                else (str(existing_mach[0]) if existing_mach is not None else f"mac-{policy.repo_id}")
            )
            for cid in validated_chks:
                db.execute(
                    "INSERT OR REPLACE INTO workspace_checkout "
                    "(checkout_id, owner_id, repo_id, machine_id, alias, checkout_path, path_identity, "
                    "registered_intent_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (cid, policy.owner_id, policy.repo_id, mach, cid, f"/chk/{cid}", cid, f"int-{cid}", now_s),
                )
        for cid in validated_chks:
            self._checkout_ids.add(cid)

    def add_signer(
        self, enrollment: SignerEnrollment, key: Ed25519PrivateKey | None = None, *, signer_id: str = "signer-1"
    ) -> SignerRecord:
        _ = key
        rec = SignerRecord(
            signer_id=signer_id,
            owner_id=enrollment.owner_id,
            channel=enrollment.channel,
            key_digest=enrollment.key_digest,
            public_key=enrollment.public_key,
            credential_id=enrollment.credential_id,
            sign_count=0,
            tofu=True,
            revoked=False,
        )
        self.signers[signer_id] = rec
        return self.signers[signer_id]

    def revoke_signer(self, signer_id: str) -> None:
        with self.rt.policy._authority_tx() as db:
            db.execute("UPDATE signer SET revoked_at = ? WHERE id = ?", (iso_utc(self.now), signer_id))

    def bump_trust_generation(self) -> int:
        next_gen = self.trust_generation + 1
        self.trust_generation = next_gen
        return next_gen

    def issue_nonce(
        self,
        *,
        action: ApprovalAction,
        subject_id: str,
        risk_level: RiskLevel,
        now: datetime,
        ttl: timedelta = APPROVAL_TTL,
    ) -> IssuedNonce:
        self.clock.set(now)
        issued = self.rt.policy.issue_nonce(action=action, subject_id=subject_id, risk_level=risk_level)
        if ttl != APPROVAL_TTL:
            new_exp = iso_utc(now + ttl)
            with self.rt.policy._authority_tx() as db:
                db.execute("UPDATE approval_nonce SET expires_at = ? WHERE nonce = ?", (new_exp, issued.nonce))
            return IssuedNonce(
                nonce=issued.nonce,
                action=action,
                subject_id=subject_id,
                risk_level=risk_level,
                trust_generation=issued.trust_generation,
                expires_at=now + ttl,
            )
        return issued

    def add_evidence(self, ev: EvidenceRecord) -> None:
        self._evidences_meta[ev.evidence_id] = ev
        dig = self.rt.store.cas.put(ev.content)
        hid = new_id()
        now_s = iso_utc(self.now)
        task_id = f"task-ev-{ev.evidence_id}"
        ep_id = f"ep-ev-{ev.evidence_id}"
        with self.rt.store.transaction() as txn:
            txn.hold(dig, "event", hid, RetentionClass.DURABLE, None)
            txn.db.execute(
                "INSERT OR IGNORE INTO tasks (task_id, owner_id, repo_id, checkout_id, current_revision, "
                "current_revision_epoch, task_state, task_state_source, holder_principal, holder_session_ref, "
                "created_at, updated_at, goal_ref, goal_holder_id) "
                "VALUES (?, ?, ?, ?, 1, 1, 'open', 'test', NULL, NULL, ?, ?, NULL, NULL)",
                (task_id, ev.owner_id, ev.repo_id, f"chk-{ev.repo_id}", now_s, now_s),
            )
            txn.db.execute(
                "INSERT OR REPLACE INTO episodes (episode_id, task_id, owner_id, repo_id, checkout_id, "
                "principal_id, session_ref, has_handoff_op, handoff_status, handoff_artifact_id, "
                "committed_handoff_revision, committed_revision, committed_restore_epoch, "
                "committed_writer_generation, evidence_ids_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'sess-ev', 0, NULL, NULL, NULL, NULL, 1, 1, ?, ?)",
                (
                    ep_id,
                    task_id,
                    ev.owner_id,
                    ev.repo_id,
                    f"chk-{ev.repo_id}",
                    "p-ev",
                    json.dumps([ev.evidence_id]),
                    now_s,
                ),
            )
            txn.db.execute(
                "INSERT OR REPLACE INTO episode_evidence "
                "(evidence_id, episode_id, task_id, idx, digest, cas_holder_id, created_at) "
                "VALUES (?, ?, ?, 0, ?, ?, ?)",
                (ev.evidence_id, ep_id, task_id, ev.digest, hid, now_s),
            )

    def add_skill(
        self, rec: SkillVersionRecord, *, set_project_head: bool = True, set_owner_head: bool = False
    ) -> None:
        self._skill_meta[rec.ref] = (
            rec.source_repo_id,
            rec.lineage,
            rec.evidence_ids,
            rec.parent_refs,
            rec.reuse_read_ack_count,
            rec.source_label,
        )
        all_lin: set[tuple[str, str]] = set(rec.lineage)
        for ev_id in rec.evidence_ids:
            all_lin.add(("evidence", ev_id))
        if all_lin:
            self._extra_lineage[rec.ref] = frozenset(all_lin)

        norm_res = sorted(rec.resources, key=lambda r: r.name)
        skill_md = next((r for r in norm_res if r.name == "SKILL.md"), norm_res[0])
        l1_dig = self.rt.store.cas.put(skill_md.content)
        l1_hid = new_id()
        holds: list[tuple[str, str]] = [(l1_dig, l1_hid)]
        res_meta: list[dict[str, object]] = []
        for r in norm_res:
            if r.name == "SKILL.md":
                continue
            rdig = self.rt.store.cas.put(r.content)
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
        src_enum = (
            SkillSource(rec.source_label)
            if rec.source_label in {s.value for s in SkillSource}
            else SkillSource.AGENT_REPORTED
        )
        now_s = iso_utc(self.now)
        repo_key = "" if rec.scope is SkillScope.OWNER else rec.source_repo_id
        update_head = (rec.scope is SkillScope.PROJECT and set_project_head) or (
            rec.scope is SkillScope.OWNER and set_owner_head
        )
        with self.rt.store.transaction() as txn:
            for dig, hid in holds:
                txn.hold(dig, "event", hid, RetentionClass.DURABLE, None)
            if update_head:
                insert_revision_and_update_head(
                    txn.db,
                    ref=rec.ref,
                    family_id=rec.group_id,
                    variant_key=rec.variant_id,
                    owner_id=rec.owner_id,
                    scope=rec.scope,
                    repo_key=repo_key,
                    source=src_enum,
                    status=rec.status,
                    title=rec.ref.skill_id,
                    l0_summary=f"Skill {rec.ref.skill_id} ({rec.group_id} {rec.variant_id})",
                    l1_ref=l1_dig,
                    l1_holder_id=l1_hid,
                    res_meta=res_meta,
                    tags=(rec.group_id, rec.variant_id, rec.scope.value),
                    capabilities=(),
                    base_ref=rec.parent_refs[0] if rec.parent_refs else None,
                    high_risk=any(r.executable or r.command_reference for r in rec.resources),
                    indirect_command=False,
                    principal_id="seed-op",
                    approval_id="seed-apr" if rec.status is SkillStatus.ACTIVE else None,
                    stamp=now_s,
                    sections_json=None,
                )
            else:
                txn.db.execute(
                    "INSERT INTO skill_families (family_id, owner_id, scope, repo_key, title, "
                    "latest_revision_epoch, latest_revision, active_revision_epoch, active_revision, "
                    "active_digest, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?) "
                    "ON CONFLICT(family_id) DO NOTHING",
                    (
                        rec.group_id,
                        rec.owner_id,
                        rec.scope.value,
                        repo_key,
                        rec.ref.skill_id,
                        rec.ref.revision_epoch,
                        rec.ref.revision,
                        now_s,
                        now_s,
                    ),
                )
                txn.db.execute(
                    "INSERT INTO skill_revisions (skill_id, revision_epoch, revision, digest, family_id, "
                    "variant_key, owner_id, scope, repo_key, source, status, title, l0_summary, l1_ref, "
                    "l1_holder_id, resources_json, tags_json, capabilities_json, base_skill_id, "
                    "base_revision_epoch, base_revision, base_digest, high_risk, indirect_command, "
                    "created_at, created_by_principal, activated_at, activated_approval_id, sections_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', NULL, NULL, NULL, "
                    "NULL, ?, 0, ?, 'seed-op', ?, ?, NULL)",
                    (
                        rec.ref.skill_id,
                        rec.ref.revision_epoch,
                        rec.ref.revision,
                        rec.ref.digest,
                        rec.group_id,
                        rec.variant_id,
                        rec.owner_id,
                        rec.scope.value,
                        repo_key,
                        src_enum.value,
                        rec.status.value,
                        rec.ref.skill_id,
                        f"Skill {rec.ref.skill_id} ({rec.group_id} {rec.variant_id})",
                        l1_dig,
                        l1_hid,
                        json.dumps(res_meta),
                        json.dumps([rec.group_id, rec.variant_id]),
                        1 if any(r.executable or r.command_reference for r in rec.resources) else 0,
                        now_s,
                        now_s if rec.status is SkillStatus.ACTIVE else None,
                        "seed-apr" if rec.status is SkillStatus.ACTIVE else None,
                    ),
                )
            if rec.scope is SkillScope.OWNER and rec.status in {SkillStatus.ACTIVE, SkillStatus.DORMANT}:
                marked = now_s if rec.status is SkillStatus.DORMANT else None
                txn.db.execute(
                    f"INSERT INTO skill_dormant_states ({DORMANT_COLS}) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?) "
                    "ON CONFLICT(owner_id, group_id, variant_key) DO UPDATE SET "
                    "status = excluded.status, "
                    "marked_dormant_at = COALESCE(excluded.marked_dormant_at, "
                    "skill_dormant_states.marked_dormant_at)",
                    (rec.owner_id, rec.group_id, rec.variant_id, rec.status.value, now_s, marked, now_s),
                )
            ev_ids_linked = sorted({*rec.evidence_ids, *(eid for kind, eid in rec.lineage if kind == "evidence")})
            metas = {ev_id: self._evidences_meta.get(ev_id) for ev_id in ev_ids_linked}
            record_skill_submission(
                txn.db, rec.ref, owner_id=rec.owner_id, repo_id=rec.source_repo_id, stamp=now_s,
                evidence_ids=ev_ids_linked,
                expected_evidence={
                    ev_id: {
                        "owner_id": em.owner_id, "repo_id": em.repo_id, "kind": em.kind, "digest": em.digest,
                    }
                    for ev_id, em in metas.items() if em is not None
                },
            )
            for idx in range(rec.reuse_read_ack_count):
                dlv_id = f"dlv-seed-{new_id()}"
                rcpt_id = f"rcpt-seed-{new_id()}"
                ack_id = f"ack-seed-{new_id()}"
                tsk_id = f"task-seed-{rec.ref.skill_id}-{idx}"
                txn.db.execute(
                    "INSERT INTO skill_deliveries (delivery_id, task_id, owner_id, repo_id, checkout_id, "
                    "principal_id, os_name, session_ref, selector_mode, query_text, delivered_at, "
                    "restore_epoch, trust_generation) VALUES (?, ?, ?, ?, 'chk-seed', 'p-seed', 'win32', "
                    "NULL, 'local', '', ?, ?, 1)",
                    (dlv_id, tsk_id, rec.owner_id, rec.source_repo_id, now_s, rec.ref.revision_epoch),
                )
                txn.db.execute(
                    "INSERT INTO skill_delivery_items (delivery_id, item_order, skill_id, revision_epoch, "
                    "revision, digest, family_id, scope, status_at_delivery, read_mode) "
                    "VALUES (?, 0, ?, ?, ?, ?, ?, ?, 'active', 'delivery')",
                    (dlv_id, *rec.ref.as_tuple(), rec.group_id, rec.scope.value),
                )
                txn.db.execute(
                    "INSERT INTO artifact_send_attempt (id, logical_result_id, principal_id, task_id, "
                    "artifact_id, revision, digests_json, state, artifact_kind, revision_epoch, "
                    "artifact_digest, delivery_id, read_mode) VALUES (?, ?, 'p-seed', ?, ?, ?, '[]', "
                    "'served_only', 'skill', ?, ?, ?, 'delivery')",
                    (
                        rcpt_id,
                        f"res-{new_id()}",
                        tsk_id,
                        rec.ref.skill_id,
                        rec.ref.revision,
                        rec.ref.revision_epoch,
                        rec.ref.digest,
                        dlv_id,
                    ),
                )
                txn.db.execute(
                    "INSERT INTO artifact_read_ack "
                    "(id, served_receipt_id, principal_id, task_id, revision, digests_json, "
                    "artifact_id, revision_epoch) VALUES (?, ?, 'p-seed', ?, ?, '[]', ?, ?)",
                    (ack_id, rcpt_id, tsk_id, rec.ref.revision, rec.ref.skill_id, rec.ref.revision_epoch),
                )

    def set_pin(self, pin: SkillPinRecord) -> None:
        rev = self.skill_store.read_revision_by_ref(pin.pinned_ref)
        scope = SkillScope.OWNER if rev is None else rev.scope
        repo_key = "" if scope is SkillScope.OWNER else (rev.repo_key if rev is not None else pin.repo_id)
        var_key = "default" if rev is None else rev.variant_key
        self.skill_store.pin_family(
            repo_id=pin.repo_id,
            family_id=pin.group_id,
            ref=pin.pinned_ref,
            owner_id=pin.owner_id,
            scope=scope,
            repo_key=repo_key,
            variant_key=var_key,
            principal_id="seed-op",
            now=self.now,
        )

    def set_owner_default(self, owner_id: str, group_id: str, variant_id: str) -> None:
        heads = [
            r
            for r in self.skill_store.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
            if r.family_id == group_id and r.variant_key == variant_id
        ]
        if not heads:
            raise BrainError(ErrorCode.NOT_FOUND, "owner variant head not found")
        h = heads[0]
        now_s = iso_utc(self.now)
        rec = SkillDefaultProposalRecord(
            proposal_id=f"seed-def-{owner_id}-{group_id}-{new_id()}",
            owner_id=owner_id,
            group_id=group_id,
            current_default_variant=None,
            current_default_ref=None,
            candidate_variant=variant_id,
            candidate_ref=h.ref,
            candidate_closure_digests_json="[]",
            valid_read_ack_count=5,
            distinct_repos=2,
            distinct_tasks=2,
            candidate_succeeded_count=1,
            candidate_total_count=1,
            default_succeeded_count=0,
            default_total_count=0,
            proposal_digest=digest_bytes(f"seed-def:{owner_id}:{group_id}:{variant_id}".encode()),
            status="approved",
            approval_id="seed-def-apr",
            created_at=now_s,
            updated_at=now_s,
        )
        with self.rt.store.transaction() as txn:
            self.skill_store.tx_upsert_default_proposal(txn, rec)

    def quarantine_digest(self, digest: str) -> None:
        self.quarantined_digests.add(digest)

    def revoke_skill(self, skill_ref: SkillRef) -> None:
        self.rt.policy.revoke_skill(
            skill_id=skill_ref.skill_id,
            revision_epoch=skill_ref.revision_epoch,
            revision=skill_ref.revision,
            digest=skill_ref.digest,
        )

    def _is_blocked(self, ref: SkillRef) -> bool:
        rev = self.skill_store.read_revision_by_ref(ref)
        if rev is None:
            return True
        if self.rt.policy.is_skill_revoked(
            skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
        ):
            return True
        if self.rt.policy.is_quarantined(ref.digest) or self.rt.policy.is_quarantined(rev.l1_ref):
            return True
        if any(self.rt.policy.is_quarantined(r.digest) for r in rev.resources):
            return True
        return has_restricted_skill_lineage(self.skill_store, ref, restrictions=self._restrictions)

    def promotion_queue(self, owner_id: str, source_repo_id: str) -> list[SkillVersionRecord]:
        raw = self.promotion_service.promotion_queue(owner_id, source_repo_id)
        return [self.skills[ref] for ref in raw if not self._is_blocked(ref)]

    def prepare_task(
        self,
        principal: Principal,
        repo_id: str,
        *,
        group_id: str | None = None,
        _only_ref: SkillRef | None = None,
        _skip_block_check: bool = False,
    ) -> list[PreparedSkillCandidate]:
        rp_map = self.repo_policies.snapshot()
        rp = rp_map.get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            return []
        res = self.skill_service.nominate_for_work_task(
            owner_id=principal.owner_id,
            repo_id=repo_id,
            harness_id=principal.harness_id,
            description=group_id or "",
            context_budget_tokens=64000,
        )
        wire_by_ref = {
            SkillRef(str(w["id"]), ep, rv, str(w["digest"])): bool(w.get("promoted", False))
            for w in res.wire_items
            if isinstance(ep := w.get("revision_epoch"), int) and isinstance(rv := w.get("revision"), int)
        }
        out: list[PreparedSkillCandidate] = []
        for rev in res.selected_revisions:
            if _only_ref is not None and rev.ref != _only_ref:
                continue
            if group_id is not None and rev.family_id != group_id:
                continue
            if not _skip_block_check and self._is_blocked(rev.ref):
                continue
            degraded: tuple[str, ...] = ("pinned_variant_dormant",) if rev.status is SkillStatus.DORMANT else ()
            out.append(
                PreparedSkillCandidate(
                    skill_ref=rev.ref,
                    group_id=rev.family_id,
                    variant_id=rev.variant_key,
                    scope=rev.scope,
                    source_label=rev.source.value,
                    promoted=wire_by_ref.get(rev.ref, False),
                    degraded_codes=degraded,
                )
            )
        return out

    def create_delivery(self, principal: Principal, repo_id: str, task_id: str, skill_refs: Sequence[SkillRef]) -> str:
        rp = self.repo_policies.snapshot().get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            raise BrainError(ErrorCode.NOT_FOUND, "unauthorized repo access")
        if not skill_refs:
            raise BrainError(ErrorCode.INVALID_INPUT, "empty skill_refs")
        require_opaque_id(task_id, label="task_id")
        if self.policy_locked:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
        pins = self.skill_store.list_pins_for_repo(repo_id=repo_id)
        cands = self.skill_store.list_active_candidates_in_scope(owner_id=principal.owner_id, repo_id=repo_id)
        cand_refs = {c.ref for c in cands if c.is_head or c.family_id in pins}
        for _fam, pref in pins.items():
            if pref in skill_refs and self.skill_store.read_revision_by_ref(pref) is not None:
                cand_refs.add(pref)
        selected_revs = []
        for ref in skill_refs:
            rev = self.skill_store.read_revision_by_ref(ref)
            if rev is None or rev.owner_id != principal.owner_id or (
                rev.scope is SkillScope.PROJECT and rev.repo_key != repo_id
            ):
                raise BrainError(ErrorCode.NOT_FOUND, f"skill_not_found:{ref.skill_id}")
            if ref not in cand_refs or self._is_blocked(ref):
                raise BrainError(ErrorCode.INVALID_INPUT, f"skill_ref_not_nominated:{ref.skill_id}")
            selected_revs.append(rev)
        self._delivery_seq += 1
        dlv_id = f"dlv-{self._delivery_seq}"
        with self.rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO skill_deliveries (delivery_id, task_id, owner_id, repo_id, checkout_id, "
                "principal_id, os_name, session_ref, selector_mode, query_text, delivered_at, "
                "restore_epoch, trust_generation) VALUES (?, ?, ?, ?, 'chk-dlv', ?, 'win32', NULL, "
                "'local', '', ?, ?, ?)",
                (
                    dlv_id,
                    task_id,
                    principal.owner_id,
                    repo_id,
                    principal.principal_id,
                    iso_utc(self.now),
                    self.restore_epoch,
                    self.trust_generation,
                ),
            )
            for idx, rev in enumerate(selected_revs):
                txn.db.execute(
                    "INSERT INTO skill_delivery_items (delivery_id, item_order, skill_id, revision_epoch, "
                    "revision, digest, family_id, scope, status_at_delivery, read_mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'delivery')",
                    (dlv_id, idx, *rev.ref.as_tuple(), rev.family_id, rev.scope.value, rev.status.value),
                )
        self._deliveries_meta[dlv_id] = (principal.principal_id, repo_id, task_id, tuple(skill_refs))
        return dlv_id

    def search_knowledge(self, principal: Principal, repo_id: str, query: str = "") -> list[PreparedSkillCandidate]:
        rp = self.repo_policies.snapshot().get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            return []
        res = self.skill_service.search_knowledge(
            owner_id=principal.owner_id,
            repo_id=repo_id,
            harness_id=principal.harness_id,
            query=query,
            limit=50,
        )
        out: list[PreparedSkillCandidate] = []
        raw_items = res.get("items")
        if raw_items is None:
            return []
        assert isinstance(raw_items, (list, tuple))
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            ep_raw = item["revision_epoch"]
            rev_raw = item["revision"]
            assert isinstance(ep_raw, int) and isinstance(rev_raw, int)
            ref = SkillRef(str(item["artifact_id"]), ep_raw, rev_raw, str(item["digest"]))
            if self._is_blocked(ref):
                continue
            out.append(
                PreparedSkillCandidate(
                    skill_ref=ref,
                    group_id=str(item["family_id"]),
                    variant_id=str(item["variant_id"]),
                    scope=SkillScope(str(item["scope"])),
                    source_label=str(item["source"]),
                    promoted=bool(item.get("promoted", False)),
                )
            )
        return out

    def get_artifact(
        self,
        principal: Principal,
        repo_id: str,
        skill_ref: SkillRef | None = None,
        *,
        delivery_id: str | None = None,
        task_id: str | None = None,
        now: datetime | None = None,
    ) -> ReadSkillResult:
        eff_now = now or self.now
        rp = self.repo_policies.snapshot().get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if self.policy_locked:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "policy_locked")
        if skill_ref is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing skill_ref")
        read_mode: Literal["delivery", "explicit"] = "delivery" if delivery_id is not None else "explicit"
        rev = self.skill_store.read_revision_by_ref(skill_ref)
        if rev is None or rev.owner_id != principal.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if rev.scope is SkillScope.PROJECT and rev.repo_key != repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if delivery_id is not None:
            dlv = self.skill_store.read_skill_delivery_item(delivery_id=delivery_id, ref=skill_ref)
            if (
                dlv is None
                or dlv.repo_id != repo_id
                or dlv.principal_id != principal.principal_id
                or dlv.task_id != task_id
            ):
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if (
            self.rt.policy.is_skill_revoked(
                skill_id=skill_ref.skill_id,
                revision_epoch=skill_ref.revision_epoch,
                revision=skill_ref.revision,
                digest=skill_ref.digest,
            )
            or self.rt.policy.is_quarantined(skill_ref.digest)
            or self.rt.policy.is_quarantined(rev.l1_ref)
            or any(self.rt.policy.is_quarantined(m.digest) for m in rev.resources)
            or self._restrictions.has_restricted_record(skill_ref, self.skill_store)
            or has_restricted_skill_lineage(self.skill_store, skill_ref, restrictions=self._restrictions)
        ):
            return ReadSkillResult(status="redacted", skill_ref=skill_ref, read_mode=read_mode)
        if rev.status in {SkillStatus.PENDING_APPROVAL, SkillStatus.REJECTED}:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if read_mode == "delivery":
            eligible_now = {
                c.skill_ref for c in self.prepare_task(principal, repo_id, _only_ref=skill_ref, _skip_block_check=True)
            }
            if skill_ref not in eligible_now:
                return ReadSkillResult(status="no_longer_eligible", skill_ref=skill_ref, read_mode="delivery")
        md_bytes, res_map = self.skill_store.read_revision_content(skill_ref, now=eff_now, include_resources=True)
        payload: dict[str, bytes] = {"SKILL.md": md_bytes, **res_map}
        self._receipt_seq += 1
        rcpt_id = f"rcpt-{self._receipt_seq}"
        resolved_task = task_id or (
            self._deliveries_meta[delivery_id][2] if delivery_id in self._deliveries_meta else None
        )
        with self.rt.store.transaction() as txn:
            txn.db.execute(
                "INSERT INTO artifact_send_attempt (id, logical_result_id, principal_id, task_id, artifact_id, "
                "revision, digests_json, state, artifact_kind, revision_epoch, artifact_digest, "
                "delivery_id, read_mode) "
                "VALUES (?, ?, ?, ?, ?, ?, '[]', 'served_only', 'skill', ?, ?, ?, ?)",
                (
                    rcpt_id,
                    f"get-{new_id()}",
                    principal.principal_id,
                    resolved_task or "task-explicit",
                    skill_ref.skill_id,
                    skill_ref.revision,
                    skill_ref.revision_epoch,
                    skill_ref.digest,
                    delivery_id,
                    read_mode,
                ),
            )
            if read_mode == "delivery" and rev.scope is SkillScope.OWNER and rev.status is SkillStatus.ACTIVE:
                now_s = iso_utc(eff_now)
                txn.db.execute(
                    f"INSERT INTO skill_dormant_states ({DORMANT_COLS}) "
                    "VALUES (?, ?, ?, 'active', ?, NULL, NULL, NULL, ?) "
                    "ON CONFLICT(owner_id, group_id, variant_key) DO UPDATE SET "
                    "last_activity_at = CASE WHEN excluded.last_activity_at > "
                    "skill_dormant_states.last_activity_at "
                    "THEN excluded.last_activity_at ELSE skill_dormant_states.last_activity_at END, "
                    "updated_at = excluded.updated_at "
                    "WHERE skill_dormant_states.status = 'active'",
                    (rev.owner_id, rev.family_id, rev.variant_key, now_s, now_s),
                )
                self._dormancy_refreshed_receipts.add(rcpt_id)
        self._issued_receipts[rcpt_id] = ServedReceiptRecord(
            served_receipt_id=rcpt_id,
            delivery_id=delivery_id,
            principal_id=principal.principal_id,
            repo_id=repo_id,
            task_id=resolved_task,
            skill_ref=skill_ref,
            issued_after_usage_index=len(self._usage_events) - 1,
            served_at=eff_now,
            read_mode=read_mode,
            issued_scope=rev.scope,
            issued_status=rev.status,
        )
        promoted = skill_ref in self.rt.policy.list_committed_promoted_skill_refs(rev.owner_id)
        return ReadSkillResult(
            status="ok",
            skill_ref=skill_ref,
            scope=rev.scope,
            source_label=rev.source.value,
            promoted=promoted,
            resources=payload,
            read_mode=read_mode,
            served_receipt_id=rcpt_id,
        )

    def read_evidence(self, principal: Principal, repo_id: str, evidence_id: str) -> EvidenceRecord:
        rp = self.repo_policies.snapshot().get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if evidence_id in self.revoked_evidence_ids:
            raise BrainError(ErrorCode.QUARANTINED, "evidence_revoked")
        ev_id, _ep, _tsk, dig, _cas_bytes = self.promotion_service.read_private_evidence(
            principal=principal, repo_id=repo_id, evidence_id=evidence_id
        )
        if self.rt.policy.is_quarantined(dig):
            raise BrainError(ErrorCode.QUARANTINED, "evidence_quarantined")
        ev = self._evidences_meta.get(ev_id)
        if ev is None:
            raise BrainError(ErrorCode.NOT_FOUND, "evidence not found")
        return ev

    def commit_batch_promotion(
        self,
        principal: Principal,
        manifest: CanonicalPromotionManifest,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> BatchPromotionResult:
        _grant, refs = _with_now_ctx(
            self.clock,
            now,
            lambda: self.promotion_service.commit_batch_promotion(
                actor=principal,
                manifest=manifest,
                approval=approval,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
                signature=signature,
                now=now,
            ),
        )
        heads = {
            (r.family_id, r.variant_key): r.ref
            for r in self.skill_store.list_scope_head_rows(
                owner_id=manifest.owner_id, scope=SkillScope.OWNER, repo_key=""
            )
        }
        return BatchPromotionResult(
            manifest_digest=manifest.manifest_digest(),
            promoted_refs=refs,
            owner_heads=heads,
        )

    def propose_variant_merge(
        self,
        principal: Principal,
        *,
        proposal_id: str,
        owner_id: str,
        group_id: str,
        variant_a_ref: SkillRef,
        variant_b_ref: SkillRef,
        new_skill_id: str,
        new_variant_id: str,
        merged_resources: Sequence[SkillResource],
    ) -> VariantMergeProposal:
        return self.promotion_service.propose_variant_merge(
            actor=principal,
            proposal_id=proposal_id,
            owner_id=owner_id,
            group_id=group_id,
            variant_a_ref=variant_a_ref,
            variant_b_ref=variant_b_ref,
            new_skill_id=new_skill_id,
            new_variant_id=new_variant_id,
            merged_resources=merged_resources,
            now=self.now,
        )

    def approve_variant_merge(
        self,
        principal: Principal,
        proposal_id: str,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> SkillVersionRecord:
        rev_row = _with_now_ctx(
            self.clock,
            now,
            lambda: self.promotion_service.approve_variant_merge(
                actor=principal,
                proposal_id=proposal_id,
                approval=approval,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
                signature=signature,
                now=now,
            ),
        )
        return self.skills[rev_row.ref]

    def record_usage(self, event: SkillUsageEvent, *, principal: Principal | None = None) -> bool:
        rp = self.repo_policies.snapshot().get(event.repo_id)
        reg_p = self.registered_principals.get(principal.principal_id) if principal is not None else None
        auth_principal_id: str | None = (
            principal.principal_id
            if (
                principal is not None
                and bool(event.principal_id)
                and event.principal_id == principal.principal_id
                and reg_p == principal
                and principal.owner_id == event.owner_id
                and rp is not None
                and rp.owner_id == principal.owner_id
                and (principal.principal_id, event.repo_id) in self.grants
            )
            else None
        )
        local_observer_ok = (
            event.channel == "local_file"
            and principal is None
            and event.principal_id is None
            and rp is not None
            and rp.owner_id == event.owner_id
        )
        if auth_principal_id is not None:
            ev_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
            if ev_key in self._recorded_usage_event_keys:
                return False
            self._recorded_usage_event_keys.add(ev_key)
        idx = len(self._usage_events)
        self._usage_events.append(event)
        rev = self.skill_store.read_revision_by_ref(event.skill_ref)
        if rev is None:
            return False
        if auth_principal_id is None or principal is None:
            if not local_observer_ok:
                return False
            with self.rt.store.transaction() as txn:
                txn.db.execute(
                    "INSERT INTO skill_usage (usage_id, delivery_id, principal_id, owner_id, repo_id, harness_id, "
                    "os_name, session_ref, task_id, skill_id, revision_epoch, revision, digest, level, read_mode, "
                    "served_receipt_id, outcome_id, local_file_excluded, updated_at) "
                    "VALUES (?, ?, '__local_file__', ?, ?, 'local', 'win32', NULL, ?, ?, ?, ?, ?, "
                    "'declared_applied', 'local_file', NULL, NULL, 1, ?)",
                    (
                        new_id(),
                        event.delivery_id or f"local-{new_id()}",
                        event.owner_id,
                        event.repo_id,
                        event.task_id,
                        *event.skill_ref.as_tuple(),
                        iso_utc(event.observed_at),
                    ),
                )
            return False

        dormant_at_record = rev.status is not SkillStatus.ACTIVE or self._is_blocked(event.skill_ref)
        admitted_delivery = False
        admitted_project_ack = False
        rcpt: ServedReceiptRecord | None = None
        if event.channel == "mcp_delivery":
            self._authenticated_usage_indices.add(idx)
            rcpt = self._issued_receipts.get(event.served_receipt_id or "")
            dlv = self._deliveries_meta.get(event.delivery_id or "") if event.delivery_id is not None else None
            dlv_valid = (event.delivery_id is None and (rcpt is None or rcpt.delivery_id is None)) or (
                dlv is not None
                and dlv[0] == auth_principal_id
                and dlv[1] == event.repo_id
                and dlv[2] == event.task_id
                and event.skill_ref in dlv[3]
            )
            receipt_ok = (
                not dormant_at_record
                and isinstance(event.task_id, str)
                and bool(event.task_id.strip())
                and event.has_served_receipt
                and rcpt is not None
                and rcpt.read_mode == "delivery"
                and rcpt.issued_status is SkillStatus.ACTIVE
                and rcpt.principal_id == auth_principal_id
                and rcpt.repo_id == event.repo_id
                and rcpt.skill_ref == event.skill_ref
                and rcpt.issued_after_usage_index < idx
                and event.observed_at >= rcpt.served_at
                and (rcpt.delivery_id is None or event.delivery_id == rcpt.delivery_id)
                and (rcpt.task_id is None or event.task_id == rcpt.task_id)
                and dlv_valid
            )
            if receipt_ok and rcpt is not None:
                if rcpt.issued_scope is SkillScope.OWNER and rev.scope is SkillScope.OWNER:
                    self._admitted_owner_delivery_indices.add(idx)
                    if rcpt.served_receipt_id not in self._dormancy_refreshed_receipts:
                        self._dormancy_refreshed_receipts.add(rcpt.served_receipt_id)
                    if (
                        event.has_read_ack
                        and isinstance(event.read_ack_id, str)
                        and event.read_ack_id
                        and not self.rt.store._query_ack_seen(rcpt.served_receipt_id, event.read_ack_id)
                        if hasattr(self.rt.store, "_query_ack_seen")
                        else (event.has_read_ack and isinstance(event.read_ack_id, str) and bool(event.read_ack_id))
                    ):
                        admitted_delivery = True
                elif rcpt.issued_scope is SkillScope.PROJECT and rev.scope is SkillScope.PROJECT:
                    proj_head = self.project_heads.get((rev.owner_id, rev.repo_key, rev.family_id, rev.variant_key))
                    if (
                        event.repo_id == rev.repo_key
                        and proj_head == rev.ref
                        and event.has_read_ack
                        and isinstance(event.read_ack_id, str)
                        and event.read_ack_id
                        and event.task_succeeded
                        and rcpt.served_receipt_id not in self._consumed_project_ack_receipts
                        and event.read_ack_id not in self._consumed_project_ack_ids
                    ):
                        self._consumed_project_ack_receipts.add(rcpt.served_receipt_id)
                        self._consumed_project_ack_ids.add(event.read_ack_id)
                        admitted_project_ack = True
                        admitted_delivery = True
                        if event.skill_ref in self._skill_meta:
                            sr, ln, ei, pr, ac, sl = self._skill_meta[event.skill_ref]
                            self._skill_meta[event.skill_ref] = (sr, ln, ei, pr, ac + 1, sl)

        det: dict[str, object] = {
            "channel": event.channel,
            "read_mode": "explicit" if event.channel == "mcp_explicit" else "delivery",
            "outcome": "success" if event.task_succeeded else "failure",
            "task_id": event.task_id,
            "has_read_ack": admitted_delivery,
            "admitted": admitted_delivery,
            "dormant_at_record": dormant_at_record,
        }
        with self.rt.store.transaction() as txn:
            if admitted_delivery and rcpt is not None and event.read_ack_id is not None:
                existing_ack = txn.db.execute(
                    "SELECT 1 FROM artifact_read_ack WHERE served_receipt_id = ? OR id = ?",
                    (rcpt.served_receipt_id, event.read_ack_id),
                ).fetchone()
                if existing_ack is None:
                    txn.db.execute(
                        "INSERT INTO artifact_read_ack "
                        "(id, served_receipt_id, principal_id, task_id, revision, digests_json, "
                        "artifact_id, revision_epoch) VALUES (?, ?, ?, ?, ?, '[]', ?, ?)",
                        (
                            event.read_ack_id,
                            rcpt.served_receipt_id,
                            principal.principal_id,
                            event.task_id,
                            rev.ref.revision,
                            rev.ref.skill_id,
                            rev.ref.revision_epoch,
                        ),
                    )
            if (
                rcpt is not None
                and rcpt.issued_scope is SkillScope.OWNER
                and rev.scope is SkillScope.OWNER
                and idx in self._admitted_owner_delivery_indices
            ):
                now_s = iso_utc(rcpt.served_at)
                txn.db.execute(
                    f"INSERT INTO skill_dormant_states ({DORMANT_COLS}) "
                    "VALUES (?, ?, ?, 'active', ?, NULL, NULL, NULL, ?) "
                    "ON CONFLICT(owner_id, group_id, variant_key) DO UPDATE SET "
                    "last_activity_at = CASE WHEN excluded.last_activity_at > skill_dormant_states.last_activity_at "
                    "THEN excluded.last_activity_at ELSE skill_dormant_states.last_activity_at END, "
                    "updated_at = excluded.updated_at WHERE skill_dormant_states.status = 'active'",
                    (rev.owner_id, rev.family_id, rev.variant_key, now_s, now_s),
                )
            elif event.channel == "local_file":
                txn.db.execute(
                    "INSERT INTO skill_usage (usage_id, delivery_id, principal_id, owner_id, repo_id, harness_id, "
                    "os_name, session_ref, task_id, skill_id, revision_epoch, revision, digest, level, read_mode, "
                    "served_receipt_id, outcome_id, local_file_excluded, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'win32', NULL, ?, ?, ?, ?, ?, 'declared_applied', "
                    "'local_file', NULL, NULL, 1, ?)",
                    (
                        new_id(),
                        event.delivery_id or f"local-{new_id()}",
                        principal.principal_id,
                        event.owner_id,
                        event.repo_id,
                        principal.harness_id,
                        event.task_id,
                        *event.skill_ref.as_tuple(),
                        iso_utc(event.observed_at),
                    ),
                )
            if (
                event.channel != "mcp_delivery"
                or (not dormant_at_record and idx in self._admitted_owner_delivery_indices)
                or admitted_project_ack
                or dormant_at_record
            ):
                record_skill_usage_event_in_db(
                    txn.db,
                    delivery_id=event.delivery_id,
                    principal_id=principal.principal_id,
                    owner_id=event.owner_id,
                    repo_id=event.repo_id,
                    harness_id=principal.harness_id,
                    os_name="win32",
                    task_id=event.task_id,
                    ref=event.skill_ref,
                    level="read_ack" if admitted_delivery else "declared_applied",
                    read_mode=None
                    if event.channel == "local_file"
                    else ("explicit" if event.channel == "mcp_explicit" else "delivery"),
                    served_receipt_id=event.served_receipt_id,
                    outcome_id=event.event_id,
                    local_file_excluded=(event.channel == "local_file"),
                    detail=det,
                    now=event.observed_at,
                )
        return admitted_delivery

    def seed_admitted_delivery_acks_batch(
        self,
        specs: Sequence[tuple[Principal, str, SkillVersionRecord, str, str, datetime, str]],
    ) -> None:
        """Seed N admitted owner-delivery read-acks across delivery, artifact, and usage tables in ONE txn.

        Each tuple is ``(principal, repo_id, skill, event_id, task_id, observed_at, read_ack_id)``.
        Preconditions match ``create_delivery`` + ``get_artifact(delivery)`` + ``record_usage(read_ack)``
        for an active, unblocked OWNER skill revision on authorized repos.
        """
        if not specs:
            return
        grants = self.grants
        rp_map = self.repo_policies.snapshot()
        reg_map = self.registered_principals
        pins = self.repo_pins
        checked_skills: set[SkillRef] = set()
        now_iso = iso_utc(self.now)
        restore_epoch = self.restore_epoch
        trust_generation = self.trust_generation
        with self.rt.store.transaction() as txn:
            for principal, repo_id, rec, event_id, task_id, observed_at, read_ack_id in specs:
                require_opaque_id(task_id, label="task_id")
                require_opaque_id(read_ack_id, label="read_ack_id")
                rp = rp_map.get(repo_id)
                if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in grants:
                    raise BrainError(ErrorCode.NOT_FOUND, "unauthorized repo access")
                if reg_map.get(principal.principal_id) != principal:
                    raise BrainError(ErrorCode.NOT_FOUND, "principal_not_registered")
                if rec.ref not in checked_skills:
                    rev = self.skill_store.read_revision_by_ref(rec.ref)
                    if rev is None or rev.owner_id != principal.owner_id:
                        raise BrainError(ErrorCode.NOT_FOUND, f"skill_not_found:{rec.ref.skill_id}")
                    if rev.scope is not SkillScope.OWNER or rev.status is not SkillStatus.ACTIVE:
                        raise BrainError(ErrorCode.INVALID_INPUT, f"skill_not_owner_active:{rec.ref.skill_id}")
                    if self._is_blocked(rec.ref):
                        raise BrainError(ErrorCode.INVALID_INPUT, f"skill_ref_blocked:{rec.ref.skill_id}")
                    checked_skills.add(rec.ref)
                if pins.get((rec.owner_id, repo_id, rec.group_id)) != rec.ref:
                    raise BrainError(ErrorCode.INVALID_INPUT, f"skill_ref_not_nominated:{rec.ref.skill_id}")
                ev_key = (rec.owner_id, repo_id, principal.principal_id, event_id)
                if ev_key in self._recorded_usage_event_keys:
                    raise BrainError(ErrorCode.INVALID_INPUT, f"duplicate_usage_event:{event_id}")

                self._delivery_seq += 1
                dlv_id = f"dlv-{self._delivery_seq}"
                self._receipt_seq += 1
                rcpt_id = f"rcpt-{self._receipt_seq}"

                txn.db.execute(
                    "INSERT INTO skill_deliveries (delivery_id, task_id, owner_id, repo_id, checkout_id, "
                    "principal_id, os_name, session_ref, selector_mode, query_text, delivered_at, "
                    "restore_epoch, trust_generation) VALUES (?, ?, ?, ?, 'chk-dlv', ?, 'win32', NULL, "
                    "'local', '', ?, ?, ?)",
                    (
                        dlv_id,
                        task_id,
                        principal.owner_id,
                        repo_id,
                        principal.principal_id,
                        now_iso,
                        restore_epoch,
                        trust_generation,
                    ),
                )
                txn.db.execute(
                    "INSERT INTO skill_delivery_items (delivery_id, item_order, skill_id, revision_epoch, "
                    "revision, digest, family_id, scope, status_at_delivery, read_mode) "
                    "VALUES (?, 0, ?, ?, ?, ?, ?, ?, ?, 'delivery')",
                    (dlv_id, *rec.ref.as_tuple(), rec.group_id, rec.scope.value, rec.status.value),
                )
                txn.db.execute(
                    "INSERT INTO artifact_send_attempt (id, logical_result_id, principal_id, task_id, artifact_id, "
                    "revision, digests_json, state, artifact_kind, revision_epoch, artifact_digest, "
                    "delivery_id, read_mode) "
                    "VALUES (?, ?, ?, ?, ?, ?, '[]', 'served_only', 'skill', ?, ?, ?, 'delivery')",
                    (
                        rcpt_id,
                        f"get-{new_id()}",
                        principal.principal_id,
                        task_id,
                        rec.ref.skill_id,
                        rec.ref.revision,
                        rec.ref.revision_epoch,
                        rec.ref.digest,
                        dlv_id,
                    ),
                )
                txn.db.execute(
                    "INSERT INTO artifact_read_ack "
                    "(id, served_receipt_id, principal_id, task_id, revision, digests_json, "
                    "artifact_id, revision_epoch) VALUES (?, ?, ?, ?, ?, '[]', ?, ?)",
                    (
                        read_ack_id,
                        rcpt_id,
                        principal.principal_id,
                        task_id,
                        rec.ref.revision,
                        rec.ref.skill_id,
                        rec.ref.revision_epoch,
                    ),
                )
                eff_s = iso_utc(observed_at)
                txn.db.execute(
                    f"INSERT INTO skill_dormant_states ({DORMANT_COLS}) "
                    "VALUES (?, ?, ?, 'active', ?, NULL, NULL, NULL, ?) "
                    "ON CONFLICT(owner_id, group_id, variant_key) DO UPDATE SET "
                    "last_activity_at = CASE WHEN excluded.last_activity_at > skill_dormant_states.last_activity_at "
                    "THEN excluded.last_activity_at ELSE skill_dormant_states.last_activity_at END, "
                    "updated_at = excluded.updated_at WHERE skill_dormant_states.status = 'active'",
                    (rec.owner_id, rec.group_id, rec.variant_id, eff_s, eff_s),
                )
                det: dict[str, object] = {
                    "channel": "mcp_delivery",
                    "read_mode": "delivery",
                    "outcome": "success",
                    "task_id": task_id,
                    "has_read_ack": True,
                    "admitted": True,
                    "dormant_at_record": False,
                }
                record_skill_usage_event_in_db(
                    txn.db,
                    delivery_id=dlv_id,
                    principal_id=principal.principal_id,
                    owner_id=rec.owner_id,
                    repo_id=repo_id,
                    harness_id=principal.harness_id,
                    os_name="win32",
                    task_id=task_id,
                    ref=rec.ref,
                    level="read_ack",
                    read_mode="delivery",
                    served_receipt_id=rcpt_id,
                    outcome_id=event_id,
                    local_file_excluded=False,
                    detail=det,
                    now=observed_at,
                )

                self._deliveries_meta[dlv_id] = (principal.principal_id, repo_id, task_id, (rec.ref,))
                idx = len(self._usage_events)
                self._issued_receipts[rcpt_id] = ServedReceiptRecord(
                    served_receipt_id=rcpt_id,
                    delivery_id=dlv_id,
                    principal_id=principal.principal_id,
                    repo_id=repo_id,
                    task_id=task_id,
                    skill_ref=rec.ref,
                    issued_after_usage_index=idx - 1,
                    served_at=observed_at,
                    read_mode="delivery",
                    issued_scope=rec.scope,
                    issued_status=rec.status,
                )
                self._dormancy_refreshed_receipts.add(rcpt_id)
                self._recorded_usage_event_keys.add(ev_key)
                self._usage_events.append(
                    SkillUsageEvent(
                        event_id=event_id,
                        owner_id=rec.owner_id,
                        repo_id=repo_id,
                        task_id=task_id,
                        group_id=rec.group_id,
                        variant_id=rec.variant_id,
                        skill_ref=rec.ref,
                        channel="mcp_delivery",
                        has_served_receipt=True,
                        has_read_ack=True,
                        task_succeeded=True,
                        observed_at=observed_at,
                        served_receipt_id=rcpt_id,
                        read_ack_id=read_ack_id,
                        delivery_id=dlv_id,
                        principal_id=principal.principal_id,
                    )
                )
                self._authenticated_usage_indices.add(idx)
                self._admitted_owner_delivery_indices.add(idx)

    def evaluate_default_switch(
        self,
        owner_id: str,
        group_id: str,
        candidate_variant: str,
        *,
        config: DefaultThresholdConfig | None = None,
    ) -> DefaultSwitchEvaluation:
        return self.promotion_service.evaluate_default_switch(
            owner_id=owner_id,
            group_id=group_id,
            candidate_variant=candidate_variant,
            config=config,
            now=self.now,
        )

    def apply_default_switch(
        self,
        principal: Principal,
        proposal: DefaultSwitchProposal,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> str:
        return _with_now_ctx(
            self.clock,
            now,
            lambda: self.promotion_service.apply_default_switch(
                actor=principal,
                proposal=proposal,
                approval=approval,
                signer_id=signer_id,
                channel=ApprovalChannel.SSH_KEY,
                signature=signature,
                now=now,
            ),
        )

    def sweep_dormant_variants(
        self, owner_id: str, *, now: datetime, config: DormantThresholdConfig
    ) -> tuple[SkillRef, ...]:
        return _with_now_ctx(
            self.clock,
            now,
            lambda: self.promotion_service.sweep_dormant_variants(owner_id=owner_id, now=now, config=config),
        )

    def restore_dormant_variant(
        self, principal: Principal, owner_id: str, group_id: str, variant_id: str, *, now: datetime
    ) -> SkillVersionRecord:
        ref = _with_now_ctx(
            self.clock,
            now,
            lambda: self.promotion_service.restore_dormant_variant(
                actor=principal, owner_id=owner_id, group_id=group_id, variant_key=variant_id, now=now
            ),
        )
        return self.skills[ref]

    def capture_state(self, *, repo_principals: Mapping[str, Principal]) -> PromotionStateSnapshot:
        now_iso = iso_utc(self.clock.now())
        restore_epoch = self.restore_epoch
        owner_heads: dict[tuple[str, str, str], SkillRef] = {}
        project_heads: dict[tuple[str, str, str, str], SkillRef] = {}
        owner_defaults: dict[tuple[str, str], str] = {}
        repo_pins: dict[tuple[str, str, str], SkillRef] = {}
        variant_activity: dict[tuple[str, str, str], datetime] = {}
        ep_ev_rows: dict[tuple[str, str, str], tuple[str, str]] = {}
        active_holders: set[tuple[str, str]] = set()

        ident = threading.get_ident()
        st = self.rt.store
        pol = self.rt.policy
        own_s = st.closed or st.in_transaction or st._owner != ident
        own_p = pol.closed or pol._owner != ident or pol._db.in_transaction
        s_conn = sqlite3.connect(st.root.store_db) if own_s else st._db
        p_conn = sqlite3.connect(pol.root.policy_db) if own_p else pol._db
        try:
            skill_snap = (
                self.skills._all(conn=s_conn, p_conn=p_conn)
                if type(self.skills).snapshot is LiveSkillsProxy.snapshot
                else self.skills.snapshot()
            )
            merge_proposals = (
                self.merge_proposals._all(conn=s_conn)
                if type(self.merge_proposals).snapshot is LiveMergeProposalsProxy.snapshot
                else self.merge_proposals.snapshot()
            )
            s_tables = {
                str(r[0])
                for r in s_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            if "skill_heads" in s_tables:
                oh_rows = s_conn.execute(
                    "SELECT r.owner_id, h.family_id, h.variant_key, h.head_skill_id, "
                    "h.head_revision_epoch, h.head_revision, h.head_digest "
                    "FROM skill_heads AS h JOIN skill_revisions AS r ON r.skill_id = h.head_skill_id "
                    "AND r.revision_epoch = h.head_revision_epoch AND r.revision = h.head_revision "
                    "AND r.digest = h.head_digest "
                    "WHERE h.scope = 'owner' AND h.repo_key = '' AND r.owner_id = ?",
                    (self.owner_id,),
                ).fetchall()
                owner_heads = {
                    (str(r[0]), str(r[1]), str(r[2])): SkillRef(str(r[3]), int(r[4]), int(r[5]), str(r[6]))
                    for r in oh_rows
                }
                if "skill_revisions" in s_tables:
                    ph_rows = s_conn.execute(
                        "SELECT r.owner_id, h.repo_key, h.family_id, h.variant_key, "
                        "h.head_skill_id, h.head_revision_epoch, h.head_revision, h.head_digest "
                        "FROM skill_heads AS h JOIN skill_revisions AS r ON r.skill_id = h.head_skill_id "
                        "AND r.revision_epoch = h.head_revision_epoch AND r.revision = h.head_revision "
                        "AND r.digest = h.head_digest "
                        "WHERE h.scope = 'project' AND h.head_status != 'pending_approval'"
                    ).fetchall()
                    project_heads = {
                        (str(r[0]), str(r[1]), str(r[2]), str(r[3])): SkillRef(
                            str(r[4]), int(r[5]), int(r[6]), str(r[7])
                        )
                        for r in ph_rows
                    }
            fams = {k[1] for k in owner_heads}
            if "skill_default_proposals" in s_tables:
                for (g,) in s_conn.execute(
                    "SELECT DISTINCT group_id FROM skill_default_proposals WHERE owner_id = ?", (self.owner_id,)
                ).fetchall():
                    fams.add(str(g))
            for fam in sorted(fams):
                dv = read_owner_default_variant_sql(s_conn, owner_id=self.owner_id, group_id=fam)
                if dv is not None:
                    owner_defaults[(self.owner_id, fam)] = dv
            if "skill_pins" in s_tables:
                for p_own, p_rep, p_fam, p_sid, p_ep, p_rev, p_dig in s_conn.execute(
                    "SELECT owner_id, repo_id, family_id, skill_id, revision_epoch, revision, digest FROM skill_pins"
                ).fetchall():
                    repo_pins[(str(p_own), str(p_rep), str(p_fam))] = SkillRef(
                        str(p_sid), int(p_ep), int(p_rev), str(p_dig)
                    )
            if "skill_dormant_states" in s_tables:
                for d_own, d_fam, d_var, d_act in s_conn.execute(
                    "SELECT owner_id, group_id, variant_key, last_activity_at "
                    "FROM skill_dormant_states WHERE owner_id = ?",
                    (self.owner_id,),
                ).fetchall():
                    variant_activity[(str(d_own), str(d_fam), str(d_var))] = parse_utc(str(d_act))
            if type(self).read_evidence is RuntimePromotionStore.read_evidence and self._evidences_meta:
                if "episode_evidence" in s_tables and "episodes" in s_tables:
                    for ev_id_r, ep_own, ep_rep, ee_dig, ee_hid in s_conn.execute(
                        "SELECT ee.evidence_id, ep.owner_id, ep.repo_id, ee.digest, ee.cas_holder_id "
                        "FROM episode_evidence AS ee JOIN episodes AS ep ON ep.episode_id = ee.episode_id"
                    ).fetchall():
                        ep_ev_rows[(str(ep_own), str(ep_rep), str(ev_id_r))] = (str(ee_dig), str(ee_hid))
                if HOLDERS_TABLE in s_tables:
                    for h_id, h_dig, h_exp in s_conn.execute(
                        f"SELECT holder_id, digest, expires_at FROM {HOLDERS_TABLE} WHERE holder_kind = 'event'"
                    ).fetchall():
                        if h_exp is None or str(h_exp) > now_iso:
                            active_holders.add((str(h_id), str(h_dig)))

            # Consolidated policy.db reads (1 connection vs ~15 separate PolicyStore roundtrips)
            repo_policies = {
                str(r[0]): RepoPolicy(
                    repo_id=str(r[0]),
                    owner_id=str(r[1]),
                    provider_egress_enabled=bool(r[2]),
                    automatic_capture_enabled=bool(r[3]),
                    manual_submission_enabled=bool(r[4]),
                )
                for r in p_conn.execute(
                    "SELECT repo_id, owner_id, provider_egress_enabled, automatic_capture_enabled, "
                    "manual_submission_enabled FROM repo_policy"
                ).fetchall()
            }
            grants = frozenset(
                (str(r[0]), str(r[1]))
                for r in p_conn.execute("SELECT principal_id, repo_id FROM repo_grant").fetchall()
            )
            registered_principals = {
                str(r[0]): Principal(str(r[0]), str(r[1]), str(r[2]), str(r[3]))
                for r in p_conn.execute("SELECT id, owner_id, harness_id, machine_id FROM principal").fetchall()
            }
            checkout_ids = frozenset(
                str(r[0]) for r in p_conn.execute("SELECT checkout_id FROM workspace_checkout").fetchall()
            ) | frozenset(self._checkout_ids)
            quarantined_digests = frozenset(
                str(r[0]) for r in p_conn.execute("SELECT digest FROM quarantine").fetchall()
            )
            tombstoned_events = frozenset(
                str(r[0])
                for r in p_conn.execute(
                    "SELECT holder_id FROM tombstones WHERE holder_kind = 'event'"
                ).fetchall()
            )
            nonces_raw = p_conn.execute(
                "SELECT nonce, action, subject_id, risk_level, trust_generation, expires_at, state FROM approval_nonce"
            ).fetchall()
            issued_nonces: dict[str, tuple[IssuedNonce, datetime]] = {}
            consumed_nonces_set: set[str] = set()
            for r in nonces_raw:
                nonce_s = str(r[0])
                exp_dt = parse_utc(str(r[5]))
                issued_nonces[nonce_s] = (
                    IssuedNonce(
                        nonce=nonce_s,
                        action=ApprovalAction(str(r[1])),
                        subject_id=str(r[2]),
                        risk_level=RiskLevel(str(r[3])),
                        trust_generation=int(str(r[4])),
                        expires_at=exp_dt,
                    ),
                    exp_dt,
                )
                if str(r[6]) == "consumed":
                    consumed_nonces_set.add(nonce_s)
            consumed_nonces = frozenset(consumed_nonces_set)
            skill_revocations = query_skill_revocations(p_conn)
            revoked_skill_refs = frozenset(
                SkillRef(r.skill_id, r.revision_epoch, r.revision, r.digest)
                for r in skill_revocations
                if not r.skill_id.startswith("digest-")
            )
            revoked_skill_digests = frozenset(r.digest for r in skill_revocations)
            signers = {}
            for (raw_id,) in p_conn.execute("SELECT id FROM signer").fetchall():
                s_rec = approvals.read_signer(p_conn, str(raw_id))
                if s_rec is not None:
                    signers[s_rec.signer_id] = s_rec
            trust_rows = p_conn.execute("SELECT id, generation FROM trust").fetchall()
            if (
                len(trust_rows) != 1
                or type(trust_rows[0][0]) is not int
                or trust_rows[0][0] != 1
                or type(trust_rows[0][1]) is not int
                or trust_rows[0][1] < 1
            ):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the policy store has no valid trust generation")
            trust_generation = int(trust_rows[0][1])
            policy_locked = check_dr_lock_rows(query_dr_locks(p_conn), restore_epoch)
        finally:
            if own_p:
                p_conn.close()
            if own_s:
                s_conn.close()

        state_rows = {
            ref: SkillStateRow(
                ref=row.ref,
                owner_id=row.owner_id,
                source_repo_id=row.source_repo_id,
                group_id=row.group_id,
                variant_id=row.variant_id,
                scope=row.scope,
                status=row.status,
                resources=row.resources,
                closure_digests=row.closure_digests(),
                lineage=row.lineage,
                parent_refs=row.parent_refs,
                evidence_ids=row.evidence_ids,
                reuse_read_ack_count=row.reuse_read_ack_count,
                source_label=row.source_label,
                promoted=row.promoted,
            )
            for ref, row in skill_snap.items()
        }

        acl: dict[tuple[str, str], Literal["allowed", "not_found", "quarantined"]] = {}
        if type(self).read_evidence is RuntimePromotionStore.read_evidence:
            ev_blob_ok: dict[str, bool] = {}
            for ev_id in sorted(self._evidences_meta):
                for repo_id, prin in repo_principals.items():
                    rp = repo_policies.get(repo_id)
                    p_rec = registered_principals.get(prin.principal_id)
                    if (
                        rp is None
                        or p_rec is None
                        or rp.owner_id != prin.owner_id
                        or p_rec.owner_id != prin.owner_id
                        or (prin.principal_id, repo_id) not in grants
                    ):
                        acl[(repo_id, ev_id)] = "not_found"
                        continue
                    row_ev = ep_ev_rows.get((prin.owner_id, repo_id, ev_id))
                    if row_ev is None:
                        acl[(repo_id, ev_id)] = "not_found"
                        continue
                    dig, hid = row_ev
                    if dig in quarantined_digests:
                        acl[(repo_id, ev_id)] = "quarantined"
                        continue
                    if (hid, dig) not in active_holders or hid in tombstoned_events:
                        acl[(repo_id, ev_id)] = "not_found"
                        continue
                    if dig not in ev_blob_ok:
                        try:
                            raw = blob_path(self.rt.store.cas._cas_dir, dig).read_bytes()
                            ev_blob_ok[dig] = digest_bytes(raw) == dig
                        except (BrainError, OSError):
                            ev_blob_ok[dig] = False
                    acl[(repo_id, ev_id)] = "allowed" if ev_blob_ok[dig] else "not_found"
        else:
            for ev_id in sorted(self._evidences_meta):
                for repo_id, prin in repo_principals.items():
                    try:
                        self.read_evidence(prin, repo_id, ev_id)
                        acl[(repo_id, ev_id)] = "allowed"
                    except BrainError as err:
                        if err.code is ErrorCode.QUARANTINED:
                            acl[(repo_id, ev_id)] = "quarantined"
                        elif err.code is ErrorCode.NOT_FOUND:
                            acl[(repo_id, ev_id)] = "not_found"
                        else:
                            raise
        return PromotionStateSnapshot(
            skills=state_rows,
            project_heads=project_heads,
            owner_heads=owner_heads,
            owner_defaults=owner_defaults,
            repo_pins=repo_pins,
            variant_activity=variant_activity,
            issued_nonces=issued_nonces,
            consumed_nonces=consumed_nonces,
            evidences=self.evidences.snapshot(),
            revoked_evidence_ids=frozenset(self.revoked_evidence_ids),
            evidence_acl=acl,
            quarantined_digests=quarantined_digests,
            revoked_skill_refs=revoked_skill_refs,
            revoked_skill_digests=revoked_skill_digests,
            merge_proposals=merge_proposals,
            usage_events=tuple(self._usage_events),
            deliveries=dict(self._deliveries_meta),
            issued_served_receipts=dict(self._issued_receipts),
            dormancy_refreshed_receipts=frozenset(self._dormancy_refreshed_receipts),
            repo_policies=repo_policies,
            grants=grants,
            registered_principals=registered_principals,
            checkout_ids=checkout_ids,
            signers=signers,
            trust_generation=trust_generation,
            restore_epoch=restore_epoch,
            policy_locked=policy_locked,
            default_threshold_config=self.default_threshold_config,
            consumed_project_ack_receipts=frozenset(self._consumed_project_ack_receipts),
            consumed_project_ack_ids=frozenset(self._consumed_project_ack_ids),
            authenticated_usage_indices=frozenset(self._authenticated_usage_indices),
            admitted_owner_delivery_indices=frozenset(self._admitted_owner_delivery_indices),
            recorded_usage_event_keys=frozenset(self._recorded_usage_event_keys),
            delivery_seq=self._delivery_seq,
            receipt_seq=self._receipt_seq,
        )


FixturePromotionStore = RuntimePromotionStore


def _default_update_cloned_payload(payload: _T_DS, new_store_id: str) -> _T_DS:
    if isinstance(payload, DatasetRefs):
        return cast(_T_DS, replace(payload, store_id=new_store_id))
    if isinstance(payload, tuple) and payload and isinstance(payload[0], DatasetRefs):
        updated_refs = replace(payload[0], store_id=new_store_id)
        return cast(_T_DS, (updated_refs, *payload[1:]))
    return payload


def clone_cached_promotion_dataset(
    cache_key: Hashable,
    seed_fn: Callable[[], tuple[RuntimePromotionStore, _T_DS]],
    *,
    update_payload: Callable[[_T_DS, str], _T_DS] | None = None,
) -> tuple[RuntimePromotionStore, _T_DS]:
    """Return an isolated ``RuntimePromotionStore`` cloned from a closed per-process template."""
    with _DATASET_TEMPLATE_LOCK:
        tpl = _DATASET_TEMPLATE_CACHE.get(cache_key)
        # Reuse a cached template only while its directory is still the recorded generation.
        if tpl is None or not _dir_identity_matches(tpl.tpl_dir):
            seed_store, seed_payload = seed_fn()
            snap = seed_store._capture_template_snapshot()
            trust_gen = seed_store.trust_generation
            owner_id = seed_store.owner_id
            tpl_dir = seed_store.root_dir
            seed_root = seed_store.rt.root
            seed_store.rt.close()
            seed_store._closed = True
            seed_store._owns_root = False
            if seed_store in _OPEN_STORES:
                _OPEN_STORES.remove(seed_store)
            if seed_store.root_dir in _CREATED_DIRS:
                _CREATED_DIRS.remove(seed_store.root_dir)
            # The template keeps its recorded identity: exit cleanup deletes only that directory.
            if seed_store.root_dir not in _TEMPLATE_DIRS:
                _TEMPLATE_DIRS.append(seed_store.root_dir)
            _checkpoint_closed_template_dbs(seed_root)
            tpl = _PromotionDatasetTemplate(
                tpl_dir=tpl_dir,
                owner_id=owner_id,
                trust_generation=trust_gen,
                snapshot=snap,
                payload=seed_payload,
            )
            _DATASET_TEMPLATE_CACHE[cache_key] = tpl
    clone = RuntimePromotionStore._from_cloned_template(tpl)
    updater = update_payload or _default_update_cloned_payload
    payload = updater(cast(_T_DS, tpl.payload), clone.store_id)
    return clone, payload


def _seed_repo_xy_batch_dataset(
    *,
    now: datetime | None = None,
    restore_epoch: int = 1,
) -> tuple[RuntimePromotionStore, DatasetRefs]:
    base_now = now or datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    owner_id = "owner-dan"
    other_owner_id = "owner-mallory"
    repo_x = "repo-x"
    repo_y = "repo-y"
    repo_other = "repo-other"

    principal_x = Principal("p-x-claude", owner_id, "claude-code", "mac-x")
    principal_y = Principal("p-y-codex", owner_id, "codex", "mac-y")
    principal_other = Principal("p-other-claude", other_owner_id, "claude-code", "mac-z")
    operator_cli = Principal("user-cli", owner_id, CLI_HARNESS_ID, "mac-x")

    store = RuntimePromotionStore(owner_id=owner_id, restore_epoch=restore_epoch, now=base_now)
    store.register_repo(
        RepoPolicy(repo_x, owner_id, provider_egress_enabled=True), principals=(principal_x,), checkout_ids=("chk-x-1",)
    )
    store.register_repo(
        RepoPolicy(repo_y, owner_id, provider_egress_enabled=True), principals=(principal_y,), checkout_ids=("chk-y-1",)
    )
    store.register_repo(
        RepoPolicy(repo_other, other_owner_id, provider_egress_enabled=True),
        principals=(principal_other,),
        checkout_ids=("chk-z-1",),
    )
    enr, signer_key = enroll_ed25519_signer(owner_id, label="dan@workstation")
    signer = store.add_signer(enr, signer_key, signer_id="signer-dan-1")

    ev_alpha_1 = EvidenceRecord(
        "ev-alpha-1", owner_id, repo_x, "evidence", b"LOG_X_PRIVATE_ALPHA_1", digest_bytes(b"LOG_X_PRIVATE_ALPHA_1")
    )
    ev_alpha_2 = EvidenceRecord(
        "ev-alpha-2", owner_id, repo_x, "evidence", b"LOG_X_PRIVATE_ALPHA_2", digest_bytes(b"LOG_X_PRIVATE_ALPHA_2")
    )
    ev_beta_1 = EvidenceRecord(
        "ev-beta-1", owner_id, repo_x, "evidence", b"LOG_X_PRIVATE_BETA_1", digest_bytes(b"LOG_X_PRIVATE_BETA_1")
    )
    ev_gamma_1 = EvidenceRecord(
        "ev-gamma-1", owner_id, repo_x, "evidence", b"LOG_X_PRIVATE_GAMMA_1", digest_bytes(b"LOG_X_PRIVATE_GAMMA_1")
    )
    for ev in (ev_alpha_1, ev_alpha_2, ev_beta_1, ev_gamma_1):
        store.add_evidence(ev)

    alpha_v1_res = (
        SkillResource("SKILL.md", b"# Alpha Skill v1\nWhen: lint fails.\nSteps: check cache.\n"),
        SkillResource("notes.md", b"Alpha v1 reference notes.\n"),
    )
    alpha_v1 = SkillVersionRecord(
        ref=SkillRef("skill-alpha", restore_epoch, 1, compute_skill_version_digest("skill-alpha", alpha_v1_res)),
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-alpha",
        variant_id="var-alpha-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=alpha_v1_res,
        lineage=frozenset({ev_alpha_1.to_lineage_ref()}),
        evidence_ids=(ev_alpha_1.evidence_id,),
    )
    alpha_v2_res = (
        SkillResource("SKILL.md", b"# Alpha Skill v2\nWhen: lint fails.\nSteps: clear cache and re-run.\n"),
        SkillResource("checklist.md", b"1. Verify clean lock\n2. Re-run checks\n"),
    )
    alpha_v2 = SkillVersionRecord(
        ref=SkillRef("skill-alpha", restore_epoch, 2, compute_skill_version_digest("skill-alpha", alpha_v2_res)),
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-alpha",
        variant_id="var-alpha-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=alpha_v2_res,
        lineage=frozenset({ev_alpha_2.to_lineage_ref()}),
        evidence_ids=(ev_alpha_2.evidence_id,),
        parent_refs=(alpha_v1.ref,),
        reuse_read_ack_count=5,
    )
    beta_v1_res = (
        SkillResource("SKILL.md", b"# Beta Skill v1\nWhen: schema drift.\nSteps: regenerate lock.\n"),
        SkillResource("checklist.md", b"- Check schema digest\n"),
        SkillResource("examples.md", b"Example clean command usage.\n"),
    )
    beta_v1 = SkillVersionRecord(
        ref=SkillRef("skill-beta", restore_epoch, 1, compute_skill_version_digest("skill-beta", beta_v1_res)),
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-beta",
        variant_id="var-beta-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=beta_v1_res,
        lineage=frozenset({ev_beta_1.to_lineage_ref()}),
        evidence_ids=(ev_beta_1.evidence_id,),
        reuse_read_ack_count=2,
    )
    gamma_v1_res = (SkillResource("SKILL.md", b"# Gamma Skill v1\nWhen: unused draft.\nSteps: verify output.\n"),)
    gamma_v1 = SkillVersionRecord(
        ref=SkillRef("skill-gamma", restore_epoch, 1, compute_skill_version_digest("skill-gamma", gamma_v1_res)),
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-gamma",
        variant_id="var-gamma-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=gamma_v1_res,
        lineage=frozenset({ev_gamma_1.to_lineage_ref()}),
        evidence_ids=(ev_gamma_1.evidence_id,),
        reuse_read_ack_count=0,
    )
    store.add_skill(alpha_v1, set_project_head=True)
    store.add_skill(alpha_v2, set_project_head=True)
    store.add_skill(beta_v1, set_project_head=True)
    store.add_skill(gamma_v1, set_project_head=True)

    pin_x_alpha = SkillPinRecord(owner_id=owner_id, repo_id=repo_x, group_id="grp-alpha", pinned_ref=alpha_v1.ref)
    store.set_pin(pin_x_alpha)

    refs = DatasetRefs(
        store_id=store.store_id,
        owner_id=owner_id,
        other_owner_id=other_owner_id,
        repo_x=repo_x,
        repo_y=repo_y,
        repo_other=repo_other,
        principal_x=principal_x,
        principal_y=principal_y,
        principal_other=principal_other,
        operator_cli=operator_cli,
        signer=signer,
        signer_key=signer_key,
        alpha_v1=alpha_v1,
        alpha_v2=alpha_v2,
        beta_v1=beta_v1,
        gamma_v1=gamma_v1,
        ev_alpha_1=ev_alpha_1,
        ev_alpha_2=ev_alpha_2,
        ev_beta_1=ev_beta_1,
        ev_gamma_1=ev_gamma_1,
        pin_x_alpha=pin_x_alpha,
    )
    return store, refs


def build_repo_xy_batch_dataset(
    *,
    now: datetime | None = None,
    restore_epoch: int = 1,
) -> tuple[RuntimePromotionStore, DatasetRefs]:
    """Construct canonical Repo X / Repo Y batch dataset on a real ``SkillStore`` + ``PolicyStore`` runtime."""
    if now is None and restore_epoch == 1:
        return clone_cached_promotion_dataset(
            ("repo_xy_batch", 1),
            lambda: _seed_repo_xy_batch_dataset(now=None, restore_epoch=1),
        )
    return _seed_repo_xy_batch_dataset(now=now, restore_epoch=restore_epoch)


__all__ = [
    "_has_abs_posix_path",
    "_iter_inline_blocks",
    "DEFAULT_DORMANT_IDLE_DAYS",
    "DEFAULT_MIN_DISTINCT_REPOS",
    "DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO",
    "DEFAULT_MIN_READ_ACKS",
    "MANIFEST_FIELD_TAGS",
    "PROMOTION_MANIFEST_SCHEMA_VERSION",
    "SP4_PROMOTION_SCOPE",
    "BatchPromotionResult",
    "CanonicalPromotionItem",
    "CanonicalPromotionManifest",
    "DatasetRefs",
    "DefaultSwitchEvaluation",
    "DefaultSwitchProposal",
    "DefaultThresholdConfig",
    "DormantThresholdConfig",
    "EvidenceRecord",
    "FixturePromotionStore",
    "ManifestFieldSpec",
    "PreparedSkillCandidate",
    "PromotionBackendProtocol",
    "PromotionStateSnapshot",
    "ReadSkillResult",
    "RuntimePromotionStore",
    "ServedReceiptRecord",
    "SkillPinRecord",
    "SkillRef",
    "SkillResource",
    "SkillScope",
    "SkillStateRow",
    "SkillStatus",
    "SkillUsageEvent",
    "SkillVersionRecord",
    "VariantMergeProposal",
    "assert_batch_promotion_transition",
    "assert_promotion_state_unchanged",
    "build_batch_promotion_manifest",
    "build_default_switch_approval_message",
    "build_promotion_approval_message",
    "build_repo_xy_batch_dataset",
    "build_variant_merge_approval_message",
    "check_project_content",
    "cleanup_runtime_promotion_stores",
    "clone_cached_promotion_dataset",
    "compute_skill_closure_digests",
    "compute_skill_version_digest",
    "enroll_ed25519_signer",
    "sign_approval_message",
    "skill_ref_digest",
    "verify_ed25519_signature",
    "verify_enrolled_signer_signature",
]
