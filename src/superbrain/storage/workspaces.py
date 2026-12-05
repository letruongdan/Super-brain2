"""Event-sourced workspace projections (registry mirror, source snapshots, task and field lineage) and the
``KernelTx``/``KernelStorePort`` adapters over ``Store.transaction()`` (Task 3).

Every table here is a reducer over typed ledger entries: ``Store.rebuild_projections()`` recreates it exactly from
the ledger, with no observer, filesystem, network or ID generation. Reducers ignore policy on purpose: a quarantined
or tombstoned source keeps its lineage restriction instead of disappearing from the record.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from functools import partial
from typing import TypeVar

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactReadAck,
    ArtifactSendAttempt,
    FieldLineage,
    IdempotencyRow,
    KernelRecord,
    LineageRef,
    LineageSet,
    MirrorCandidate,
    ObjectRef,
    RetentionClass,
    SelectorPath,
    SelectorReason,
    SnapshotStatus,
    SourceSnapshot,
    TaskBinding,
    binding_identity_digest,
)
from superbrain.ports.kernel import KernelTx
from superbrain.ports.policy import PolicyView
from superbrain.storage._idempotency_sql import read_idempotency_row, write_idempotency_row
from superbrain.storage._workspace_projections import FieldLineageProjection as FieldLineageProjection
from superbrain.storage._workspace_projections import SnapshotProjection as SnapshotProjection
from superbrain.storage._workspace_projections import TaskLineageProjection as TaskLineageProjection
from superbrain.storage._workspace_projections import (
    WorkspaceRegistryMirrorProjection as WorkspaceRegistryMirrorProjection,
)
from superbrain.storage.cas import ContentStore, held_digests
from superbrain.storage.errors import sqlite_error
from superbrain.storage.jobs import JobKernelTxReads
from superbrain.storage.kernel_schema import KERNEL_WORKSPACE_KINDS
from superbrain.storage.kinds import KindRegistry, is_uuid
from superbrain.storage.ledger import LedgerEntry, ProjectionHandler, Txn, normalize_hold_args
from superbrain.storage.send_attempts import insert_read_ack_row, read_read_ack_by_receipt_row, read_send_attempt_row
from superbrain.storage.store import Store

_T = TypeVar("_T")
_HOLDER_KIND = "event"
_REGISTER_V1_KEYS = frozenset(
    {"intent_id", "repo_id", "checkout_id", "principal_id", "machine_id", "alias", "locator_digest"}
)
_REGISTER_V2_KEYS = _REGISTER_V1_KEYS | {"subject_id"}
_SOURCE_COLUMNS = (
    "owner_id, repo_id, source_kind, source_id, source_revision, source_digest, source_revision_epoch"
)
_SOURCE_KEYS = (
    "owner_id",
    "repo_id",
    "source_kind",
    "source_id",
    "source_revision",
    "source_digest",
    "source_revision_epoch",
)

MIRROR_TABLE = "p_workspace_registry_checkouts"
SNAPSHOTS_TABLE = "p_source_snapshots_snapshots"
TASK_BINDINGS_TABLE = "p_task_lineage_bindings"
TASK_SOURCES_TABLE = "p_task_lineage_sources"
TASK_UNKNOWN_TABLE = "p_task_lineage_unknown"
FIELD_SOURCES_TABLE = "p_field_lineage_sources"
FIELD_UNKNOWN_TABLE = "p_field_lineage_unknown"


def _corrupt(entry: LedgerEntry | None, what: str) -> BrainError:
    where = f"ledger entry {entry.sequence}" if entry is not None else "projection row"
    return BrainError(ErrorCode.INTEGRITY_FAILURE, f"{where}: {what}")


def _text(entry: LedgerEntry, name: str, *, nullable: bool = False) -> str | None:
    value = entry.meta.get(name)
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value:
        raise _corrupt(entry, f"{name} is not text")
    return value


def _req(entry: LedgerEntry, name: str) -> str:
    value = _text(entry, name)
    assert value is not None
    return value


def _source_values(entry: LedgerEntry) -> tuple[object, ...]:
    revision = entry.meta.get("source_revision")
    if type(revision) is not int or revision < 1:
        raise _corrupt(entry, "source_revision is not a positive integer")
    raw_epoch = entry.meta.get("source_revision_epoch")
    if raw_epoch is None:
        epoch = -1
    elif type(raw_epoch) is not int or raw_epoch < 0:
        raise _corrupt(entry, "source_revision_epoch is not a non-negative integer")
    else:
        epoch = raw_epoch
    return (*(_req(entry, key) for key in _SOURCE_KEYS[:4]), revision, _req(entry, "source_digest"), epoch)


def kernel_workspace_extensions() -> tuple[tuple[ProjectionHandler, ...], KindRegistry]:
    """The Task 3 projection handlers and entry kinds a kernel store is opened with."""
    handlers: tuple[ProjectionHandler, ...] = (
        WorkspaceRegistryMirrorProjection(),
        SnapshotProjection(),
        TaskLineageProjection(),
        FieldLineageProjection(),
    )
    return handlers, KindRegistry(KERNEL_WORKSPACE_KINDS)


# --- row decoding -------------------------------------------------------------------------------------------------


def _decoded(build: Callable[[], _T]) -> _T:
    try:
        return build()
    except (BrainError, ValueError, TypeError) as err:
        raise _corrupt(None, "malformed workspace projection row") from err


def _lineage_ref(row: Sequence[object]) -> LineageRef:
    owner, repo, kind, ident, revision, digest, epoch = row
    if type(revision) is not int or type(epoch) is not int:
        raise ValueError("source_revision")
    return LineageRef(
        owner_id=str(owner),
        repo_id=str(repo),
        source=ObjectRef(
            kind=str(kind),
            id=str(ident),
            revision=revision,
            digest=str(digest),
            revision_epoch=None if epoch < 0 else epoch,
        ),
    )


def _snapshot(row: Sequence[object]) -> SourceSnapshot:
    snapshot_id, owner, repo, checkout, kind, dirty, digest, observed_at = row
    if type(dirty) is not int or dirty not in (0, 1):
        raise ValueError("dirty")
    return SourceSnapshot(
        snapshot_id=str(snapshot_id),
        owner_id=str(owner),
        repo_id=str(repo),
        checkout_id=str(checkout),
        kind=str(kind),
        dirty=dirty == 1,
        descriptor_digest=str(digest),
        observed_at=str(observed_at),
    )


def _mirror_candidate(row: Sequence[object]) -> MirrorCandidate:
    checkout, repo, principal, machine, alias, locator, subject, intent, version = row
    if type(version) is not int:
        raise ValueError("handler_version")
    return MirrorCandidate(
        checkout_id=str(checkout),
        repo_id=str(repo),
        principal_id=str(principal),
        machine_id=str(machine),
        alias=str(alias),
        locator_digest=None if locator is None else str(locator),
        subject_id=None if subject is None else str(subject),
        intent_id=str(intent),
        handler_version=version,
    )


_SNAPSHOT_COLUMNS = "snapshot_id, owner_id, repo_id, checkout_id, kind, dirty, descriptor_digest, observed_at"


class StoreKernelTx(JobKernelTxReads):
    """``KernelTx`` over one ``Txn``: typed appends, publish-before-hold blobs and projection reads."""

    def __init__(self, txn: Txn, cas: ContentStore, policy: PolicyView) -> None:
        self._txn = txn
        self._cas = cas
        self._policy = policy

    def append_record(self, record: KernelRecord) -> None:
        if not isinstance(record, KernelRecord):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        meta: dict[str, JsonValue] = dict(record.meta)
        self._txn.append(record.kind, actor=record.actor, owner_id=None, meta=meta, refs=record.refs)

    def hold_blob(
        self, data: bytes, *, holder_id: str,
        retention: RetentionClass = RetentionClass.DURABLE, expires_at: datetime | str | None = None,
    ) -> str:
        norm_ret, norm_exp = normalize_hold_args(retention, expires_at)
        if not is_uuid(holder_id):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        digest = self._cas.put(data)
        self._txn.hold(digest, _HOLDER_KIND, holder_id, norm_ret, norm_exp)
        return digest

    def blob_restricted(self, digest: str) -> bool:
        return self._policy.is_quarantined(digest)

    def holder_tombstoned(self, holder_id: str) -> bool:
        return is_uuid(holder_id) and self._policy.is_tombstoned(_HOLDER_KIND, holder_id)

    def blob_present(self, digest: str) -> bool:
        return self._cas.blob_intact(digest)

    def snapshot_held(self, snapshot_id: str, descriptor_digest: str) -> bool:
        return is_uuid(snapshot_id) and descriptor_digest in held_digests(self._txn.db, _HOLDER_KIND, snapshot_id)

    def _query(self, sql: str, params: tuple[object, ...]) -> list[tuple[object, ...]]:
        try:
            return self._txn.db.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the workspace projections", exc) from exc

    def find_source_snapshots(self, checkout_id: str, descriptor_digest: str) -> tuple[SourceSnapshot, ...]:
        rows = self._query(
            f"SELECT {_SNAPSHOT_COLUMNS} FROM {SNAPSHOTS_TABLE} WHERE checkout_id = ? AND descriptor_digest = ?"
            " ORDER BY sequence",
            (checkout_id, descriptor_digest),
        )
        return tuple(_decoded(partial(_snapshot, row)) for row in rows)

    def read_source_snapshot(self, snapshot_id: str) -> SourceSnapshot | None:
        rows = self._query(f"SELECT {_SNAPSHOT_COLUMNS} FROM {SNAPSHOTS_TABLE} WHERE snapshot_id = ?", (snapshot_id,))
        return _decoded(lambda: _snapshot(rows[0])) if rows else None

    def read_task_binding(self, task_id: str) -> TaskBinding | None:
        rows = self._query(
            "SELECT task_id, owner_id, repo_id, checkout_id, delivery_id, assignment_id, source_snapshot_id,"
            f" snapshot_status, selector_path, selector_reason FROM {TASK_BINDINGS_TABLE} WHERE task_id = ?",
            (task_id,),
        )
        if not rows:
            return None
        row = rows[0]

        def build() -> TaskBinding:
            return TaskBinding(
                task_id=str(row[0]),
                owner_id=str(row[1]),
                repo_id=str(row[2]),
                checkout_id=str(row[3]),
                delivery_id=str(row[4]),
                assignment_id=None if row[5] is None else str(row[5]),
                source_snapshot_id=None if row[6] is None else str(row[6]),
                snapshot_status=SnapshotStatus(str(row[7])),
                selector_path=SelectorPath(str(row[8])),
                selector_reason=SelectorReason(str(row[9])),
            )

        return _decoded(build)

    def read_task_scope(self, task_id: str) -> tuple[str, str, str] | None:
        """Return ``(owner_id, repo_id, checkout_id)`` from ``p_task_lineage_bindings`` or v8 ``tasks``."""
        bound = self.read_task_binding(task_id)
        bound_scope = None if bound is None else (bound.owner_id, bound.repo_id, bound.checkout_id)
        has_tasks = self._query("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'tasks'", ())
        task_scope: tuple[str, str, str] | None = None
        if has_tasks:
            rows = self._query("SELECT owner_id, repo_id, checkout_id FROM tasks WHERE task_id = ?", (task_id,))
            if rows:
                row = rows[0]
                task_scope = (str(row[0]), str(row[1]), str(row[2]))
        if bound_scope is not None and task_scope is not None and bound_scope != task_scope:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "task scope mismatch between lineage and tasks")
        return bound_scope if bound_scope is not None else task_scope

    def read_task_lineage(self, task_id: str) -> tuple[LineageSet, bool]:
        rows = self._query(f"SELECT {_SOURCE_COLUMNS} FROM {TASK_SOURCES_TABLE} WHERE task_id = ?", (task_id,))
        sources = _decoded(lambda: frozenset(_lineage_ref(row) for row in rows))
        unknown = bool(self._query(f"SELECT 1 FROM {TASK_UNKNOWN_TABLE} WHERE task_id = ?", (task_id,)))
        return sources, unknown

    def read_field_lineage(self, task_id: str) -> Mapping[str, FieldLineage]:
        source_rows = self._query(
            f"SELECT field_path_digest, {_SOURCE_COLUMNS} FROM {FIELD_SOURCES_TABLE} WHERE task_id = ?", (task_id,)
        )
        unknown_rows = self._query(f"SELECT field_path_digest FROM {FIELD_UNKNOWN_TABLE} WHERE task_id = ?", (task_id,))
        grouped: dict[str, set[LineageRef]] = {}
        for row in source_rows:
            grouped.setdefault(str(row[0]), set()).add(_decoded(partial(_lineage_ref, row[1:])))
        unknown = {str(row[0]) for row in unknown_rows}
        result: dict[str, FieldLineage] = {}
        for digest in sorted(set(grouped) | unknown):
            sources = frozenset(grouped.get(digest, set()))
            result[digest] = _decoded(partial(FieldLineage, digest, sources, digest in unknown))
        return result

    def read_idempotency(self, principal_id: str, tool: str, key_hash: str) -> IdempotencyRow | None:
        return read_idempotency_row(self._txn.db, principal_id, tool, key_hash)

    def save_idempotency(self, row: IdempotencyRow) -> None:
        write_idempotency_row(self._txn.db, row)

    def read_send_attempt(self, send_attempt_id: str) -> ArtifactSendAttempt | None:
        return read_send_attempt_row(self._txn.db, send_attempt_id)

    def read_read_ack_by_receipt(self, served_receipt_id: str) -> ArtifactReadAck | None:
        return read_read_ack_by_receipt_row(self._txn.db, served_receipt_id)

    def save_read_ack(self, ack: ArtifactReadAck) -> None:
        insert_read_ack_row(self._txn.db, ack)


class KernelWorkspaceStore:
    """``KernelStorePort`` over an open ``Store``: one ``Store.transaction()`` per ``transact``."""

    def __init__(self, store: Store, policy: PolicyView) -> None:
        self._store = store
        self._policy = policy

    def transact(self, operation: Callable[[KernelTx], _T]) -> _T:
        with self._store.transaction() as txn:
            return operation(StoreKernelTx(txn, self._store.cas, self._policy))


@contextmanager
def _reading(store: Store) -> Iterator[sqlite3.Connection]:
    with store.transaction() as txn:
        yield txn.db


class StoreWorkspaceMirror:
    """``WorkspaceMirrorReadPort``: reads the non-authoritative registry mirror for audit/preview only."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def mirror_candidates(
        self, *, alias: str | None = None, checkout_id: str | None = None
    ) -> tuple[MirrorCandidate, ...]:
        clauses, params = [], []
        if alias is not None:
            clauses.append("alias = ?")
            params.append(alias)
        if checkout_id is not None:
            clauses.append("checkout_id = ?")
            params.append(checkout_id)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with _reading(self._store) as db:
            try:
                rows = db.execute(
                    "SELECT checkout_id, repo_id, principal_id, machine_id, alias, locator_digest, subject_id,"
                    f" intent_id, handler_version FROM {MIRROR_TABLE}{where} ORDER BY sequence, checkout_id",
                    params,
                ).fetchall()
            except sqlite3.Error as exc:
                raise sqlite_error("cannot read the workspace registry mirror", exc) from exc
        return tuple(_decoded(partial(_mirror_candidate, row)) for row in rows)


SourceResolver = Callable[[LineageRef], bool]
"""Domain resolver for one source kind: True iff the exact ``(owner, repo, kind, id, revision, digest)`` exists."""


class StoreSourceRestrictions:
    """``SourceRestrictionPort``: fail closed. A source is restricted unless it resolves exactly and is readable.

    Policy quarantine of its digest or a tombstone of its holder restricts any kind. ``source_snapshot`` and
    ``workspace_binding`` resolve against the ledger projections (snapshot row plus present, unquarantined
    descriptor blob; committed task binding with the exact binding digest). Every other kind needs a domain resolver
    passed in ``resolvers``; a kind without one is unresolvable and therefore restricted.
    """

    def __init__(
        self, store: Store, policy: PolicyView, *, resolvers: Mapping[str, SourceResolver] | None = None
    ) -> None:
        self._store = store
        self._policy = policy
        self._resolvers = dict(resolvers or {})

    def is_restricted(self, ref: LineageRef) -> bool:
        if not isinstance(ref, LineageRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        source = ref.source
        if self._policy.is_quarantined(source.digest):
            return True
        if is_uuid(source.id) and (
            self._policy.is_tombstoned(_HOLDER_KIND, source.id) or self._policy.is_tombstoned(source.kind, source.id)
        ):
            return True
        if source.kind == "source_snapshot":
            return not self._snapshot_resolves(ref)
        if source.kind == "workspace_binding":
            return not self._binding_resolves(ref)
        if source.kind == "skill" and "skill" not in self._resolvers:
            return not self._skill_resolves(ref)
        resolver = self._resolvers.get(source.kind)
        return resolver is None or resolver(ref) is not True

    def _skill_resolves(self, ref: LineageRef) -> bool:
        if ref.source.revision_epoch is None:
            return False
        dr_fn = getattr(self._policy, "is_skill_serving_blocked_by_dr_lock", None)
        if callable(dr_fn):
            try:
                from superbrain.storage._restore_epoch import read_restore_epoch

                live_epoch = read_restore_epoch(self._store.root, schema_version=self._store.schema_version)
                if dr_fn(live_epoch):
                    return False
            except BrainError:
                return False
        rev_fn = getattr(self._policy, "is_skill_revoked", None)
        if callable(rev_fn) and rev_fn(
            skill_id=ref.source.id,
            revision_epoch=ref.source.revision_epoch,
            revision=ref.source.revision,
            digest=ref.source.digest,
        ):
            return False
        import json as _json

        with _reading(self._store) as db:
            has_tbl = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'skill_revisions'"
            ).fetchone()
            if has_tbl is None:
                return False
            rows = db.execute(
                "SELECT owner_id, scope, repo_key, status, l1_ref, l1_holder_id, resources_json, revision_epoch "
                "FROM skill_revisions WHERE skill_id = ? AND revision_epoch = ? AND revision = ? AND digest = ?",
                (ref.source.id, ref.source.revision_epoch, ref.source.revision, ref.source.digest),
            ).fetchall()
            if len(rows) != 1:
                return False
            owner_id, scope_val, repo_key, status_val, l1_ref, l1_hid, res_json, rev_ep = rows[0]
            if callable(rev_fn) and rev_fn(
                skill_id=ref.source.id, revision_epoch=int(str(rev_ep)),
                revision=ref.source.revision, digest=ref.source.digest,
            ):
                return False
            if str(owner_id) != ref.owner_id:
                return False
            if str(scope_val) == "project" and str(repo_key) != ref.repo_id:
                return False
            if str(status_val) in {"revoked", "quarantined", "pending_approval", "rejected"}:
                return False
            if self._policy.is_quarantined(str(l1_ref)) or self._policy.is_tombstoned(_HOLDER_KIND, str(l1_hid)):
                return False
            if not self._store.cas.blob_intact(str(l1_ref)):
                return False
            for item in _json.loads(str(res_json)):
                if isinstance(item, dict):
                    rd = str(item.get("digest", ""))
                    rh = str(item.get("holder_id", ""))
                    if self._policy.is_quarantined(rd) or self._policy.is_tombstoned(_HOLDER_KIND, rh):
                        return False
                    if not self._store.cas.blob_intact(rd):
                        return False
        return True

    def _snapshot_resolves(self, ref: LineageRef) -> bool:
        with _reading(self._store) as db:
            row = db.execute(
                f"SELECT owner_id, repo_id, descriptor_digest FROM {SNAPSHOTS_TABLE} WHERE snapshot_id = ?",
                (ref.source.id,),
            ).fetchone()
            held = row is not None and ref.source.digest in held_digests(db, _HOLDER_KIND, ref.source.id)
        if row is None or (str(row[0]), str(row[1]), str(row[2])) != (ref.owner_id, ref.repo_id, ref.source.digest):
            return False
        if not held:  # I2-T3-R04: only the exact current hold (event, snapshot_id, descriptor_digest) proves it
            return False
        return (
            ref.source.revision == 1 and not self._policy.is_quarantined(ref.source.digest)
            and self._store.cas.blob_intact(ref.source.digest)
        )

    def _binding_resolves(self, ref: LineageRef) -> bool:
        if ref.source.revision != 1:
            return False
        try:
            expected = binding_identity_digest(ref.owner_id, ref.repo_id, ref.source.id)
        except BrainError:
            return False
        if expected != ref.source.digest:
            return False
        with _reading(self._store) as db:
            row = db.execute(
                f"SELECT 1 FROM {TASK_BINDINGS_TABLE} WHERE owner_id = ? AND repo_id = ? AND checkout_id = ? LIMIT 1",
                (ref.owner_id, ref.repo_id, ref.source.id),
            ).fetchone()
        return row is not None
