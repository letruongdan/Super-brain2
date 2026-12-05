"""Restore of the main store and of the policy store from a verified backup (spec 5.7).

Both verify the backup and check the open handles before anything is staged, then publish the copy with
``stage_and_swap``: the current directory is kept as ``*.replaced-*`` and nothing is deleted.

A restored store is never opened here. The next ``open_runtime`` opens the published copy, and ``Store.open``
reconciles every intent of the live policy store against the snapshot's own ``applied_intents``, so tombstones and
quarantines recorded after the backup are applied again (I1-03).

A restored policy store gets a trust generation above every earlier one, ``max(hwm, backup's, live's) + 1``,
written into the staged copy before it is published; then the lock's high-water mark is raised. A crash between the
two is reconciled by ``PolicyStore.open``, which raises the mark to a generation above it. Until then the live
policy store is ahead of the mark, which is why its own generation is part of the maximum.
"""

import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.ports.os import OsAdapters
from superbrain.storage._policy_restore import (
    PolicyRestoreAuthorityDiff,
    PolicyRestoreStageHook,
    preview_policy_restore,
    stage_policy_restore_effects,
)
from superbrain.storage._policy_sessions import SessionPolicyRestoreStageHook
from superbrain.storage._policy_skills import SkillPolicyRestoreStageHook
from superbrain.storage._restore_epoch import (
    PENDING_RESTORE_TOMBSTONES_FILE,
    RESTORE_EPOCH_FILE,
    RestoreStageHook,
    drain_published_restore_effects,
    read_restore_epoch,
    stage_store_restore_effects,
    write_restore_epoch,
)
from superbrain.storage.backup import BackupManifest, copy_blobs, new_directory, verify_backup, write_new_file
from superbrain.storage.errors import sqlite_error
from superbrain.storage.layout import DataRoot
from superbrain.storage.migrate import migrate_staged_file
from superbrain.storage.policy_store import STORE_PUBLISHED, PolicyStore
from superbrain.storage.schema import POLICY_MIGRATIONS, STORE_MIGRATIONS, Migration, SchemaInfo, _meta, code_version
from superbrain.storage.sqlite import apply_durability_pragmas, db_files, open_immutable, open_readonly
from superbrain.storage.swap import stage_and_swap
from superbrain.storage.writer import WriterLease

__all__ = [
    "PENDING_RESTORE_TOMBSTONES_FILE",
    "RESTORE_EPOCH_FILE",
    "PolicyRestoreAuthorityDiff",
    "PolicyRestoreStageHook",
    "RestoreReport",
    "RestoreStageHook",
    "check_policy_restore_fences",
    "check_store_restore_fences",
    "drain_published_restore_effects",
    "preview_policy_restore",
    "read_restore_epoch",
    "restore_policy",
    "restore_store",
    "write_restore_epoch",
]


@dataclass(frozen=True)
class RestoreReport:
    restored_from: Path
    replaced_dir: Path
    """Where the previous ``store/`` or ``policy/`` was kept."""
    new_epoch: int
    trust_generation: int | None
    """The restored policy store's new trust generation; ``None`` for a store restore."""


def _check_lease(root: DataRoot, lease: WriterLease) -> None:
    if not lease.held or lease.root != root:
        raise AssertionError("a restore needs a held writer lease for this data root")


def _copy_snapshot(backup: Path, name: str, manifest: BackupManifest, dest: Path, os_: OsAdapters) -> None:
    """Copy the backup's snapshot ``name`` to the new file ``dest``, durable and owner-only, checking that its
    bytes are still the verified ones."""
    try:
        data = (backup / name).read_bytes()
    except OSError as err:
        raise BrainError(ErrorCode.IO_ERROR, f"cannot read the snapshot of {backup.name}: {err}") from err
    if digest_bytes(data) != manifest.db_digest:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"the snapshot of {backup.name} changed after verification")
    write_new_file(dest, data, os_)


def _max_ledger_hv(db: sqlite3.Connection, kinds: tuple[str, ...]) -> int | None:
    placeholders = ", ".join("?" for _ in kinds)
    row = db.execute(f"SELECT MAX(handler_version) FROM ledger WHERE kind IN ({placeholders})", kinds).fetchone()
    max_hv = row[0] if row is not None else None
    if max_hv is not None and (type(max_hv) is not int or max_hv < 1):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "corrupt ledger handler_version")
    return max_hv


def _check_journal_hv_fence(
    db: sqlite3.Connection, *, source_label: str, min_hv: int, req_desc: str
) -> None:
    hv = _max_ledger_hv(db, ("journal.recorded", "journal.updated"))
    if hv is not None and hv >= min_hv:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, f"{source_label} records journal v{hv}, {req_desc}")


def check_store_restore_fences(
    root: DataRoot,
    backup: Path,
    *,
    store_id: str,
    policy_schema: int | None,
    target: int,
) -> None:
    """Refuse store restore when ``migrations`` is older than the policy store, backup history, or live store."""
    if policy_schema is not None and target < 3 and policy_schema > target:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the open policy store has schema {policy_schema}, which exceeds store code version {target}",
        )
    if policy_schema is not None and (
        (target < 9 and policy_schema >= 6)
        or (target < 10 and policy_schema >= 7)
        or (target < 11 and policy_schema >= 8)
        or (target < 12 and policy_schema >= 9)
        or (target < 13 and policy_schema >= 10)
    ):
        req_s = (
            13
            if policy_schema >= 10
            else (12 if policy_schema >= 9 else (11 if policy_schema >= 8 else (10 if policy_schema >= 7 else 9)))
        )
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the open policy store has schema {policy_schema}, requiring store schema >= {req_s}",
        )
    if policy_schema is not None and target >= 13 and policy_schema > target - 3:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the open policy store has schema {policy_schema}, requiring store schema >= {policy_schema + 3}",
        )
    if target >= 13 and os.path.lexists(root.policy_db):
        try:
            pdb = open_readonly(root.policy_db)
            try:
                p_info = _meta(pdb, root.policy_db)
            finally:
                pdb.close()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the live policy store before restoring the data store", exc) from exc
        if p_info.store_id != store_id:
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE,
                f"the live policy store belongs to store {p_info.store_id!r}, expected {store_id!r}",
            )
        p_max = max(p_info.schema_version, p_info.min_reader_version)
        if p_max > target - 3:
            raise BrainError(
                ErrorCode.UNSUPPORTED_VERSION,
                f"the live policy store has schema {p_info.schema_version} "
                f"(min_reader {p_info.min_reader_version}), requiring store schema >= {p_max + 3}",
            )
    if target < 11:
        snapshot = backup / "brain.db"
        try:
            snap_db = open_immutable(snapshot)
            try:
                if target < 3:
                    snap_hv = _max_ledger_hv(snap_db, ("policy.workspace_register",))
                    if snap_hv is not None and snap_hv >= 2:
                        raise BrainError(
                            ErrorCode.UNSUPPORTED_VERSION,
                            f"the backup {backup.name} records policy.workspace_register v{snap_hv}, "
                            "requiring store schema >= 3",
                        )
                if target < 9:
                    _check_journal_hv_fence(
                        snap_db,
                        source_label=f"the backup {backup.name}",
                        min_hv=2,
                        req_desc="requiring store schema >= 9",
                    )
                if target < 10:
                    _check_journal_hv_fence(
                        snap_db,
                        source_label=f"the backup {backup.name}",
                        min_hv=3,
                        req_desc="requiring store schema >= 10",
                    )
                _check_journal_hv_fence(
                    snap_db,
                    source_label=f"the backup {backup.name}",
                    min_hv=4,
                    req_desc="requiring store schema >= 11",
                )
            finally:
                snap_db.close()
        except sqlite3.Error as exc:
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE, f"cannot read the backup snapshot {snapshot}: {exc}"
            ) from exc
    path = root.store_db
    if not os.path.lexists(path):
        return
    live_ws_hv: int | None = None
    live_j_hv: int | None = None
    try:
        db = open_readonly(path)
        try:
            store_info: SchemaInfo = _meta(db, path)
            if target < 3:
                live_ws_hv = _max_ledger_hv(db, ("policy.workspace_register",))
            if target < 11:
                live_j_hv = _max_ledger_hv(db, ("journal.recorded", "journal.updated"))
        finally:
            db.close()
    except BrainError as err:
        if target < 3 or err.code is not ErrorCode.INTEGRITY_FAILURE:
            raise
        return
    except sqlite3.OperationalError as exc:
        raise sqlite_error("cannot read the live data store before restoring it", exc) from exc
    except sqlite3.DatabaseError as exc:
        if target < 3:
            raise BrainError(
                ErrorCode.INTEGRITY_FAILURE, f"cannot read the live data store before restoring it: {exc}"
            ) from exc
        return
    except sqlite3.Error as exc:
        raise sqlite_error("cannot read the live data store before restoring it", exc) from exc
    if store_info.store_id != store_id:
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE,
            f"the live data store belongs to store {store_info.store_id!r}, expected {store_id!r}",
        )
    if store_info.schema_version > target or store_info.min_reader_version > target:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the live data store has schema {store_info.schema_version} "
            f"(min_reader {store_info.min_reader_version}), which exceeds code version {target}",
        )
    if target < 3 and live_ws_hv is not None and live_ws_hv >= 2:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the live data store records policy.workspace_register v{live_ws_hv}, "
            "requiring store schema >= 3",
        )
    if live_j_hv is not None and (
        (target < 9 and live_j_hv >= 2)
        or (target < 10 and live_j_hv >= 3)
        or (target < 11 and live_j_hv >= 4)
    ):
        req_s = 11 if live_j_hv >= 4 else (10 if live_j_hv >= 3 else 9)
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the live data store records journal v{live_j_hv}, requiring store schema >= {req_s}",
        )


def restore_store(
    root: DataRoot,
    lease: WriterLease,
    os_: OsAdapters,
    backup: Path,
    policy: PolicyStore,
    now: datetime,
    *,
    migrations: Sequence[Migration] = STORE_MIGRATIONS,
    stage_hooks: Sequence[RestoreStageHook] = (),
) -> RestoreReport:
    """Replace ``store/`` with the ``store`` or ``store_full`` backup at ``backup``.

    The backup must verify against ``policy.store_id`` (``INTEGRITY_FAILURE`` otherwise), be logically verified and
    no newer than ``migrations`` (``UNSUPPORTED_VERSION``). An open ``store`` handle is ``STORE_BUSY``, and a live
    store or open policy store whose schema/history exceeds ``migrations`` is ``UNSUPPORTED_VERSION``; all checked
    before anything is staged. An older backup snapshot is migrated in the stage to ``code_version(migrations)``
    (same-version snapshots are copied byte-for-byte untouched). The stage receives ``brain.db``, every listed blob
    under ``cas/`` and an empty ``staging/``; reconciliation happens when the next ``open_runtime`` opens the store.
    """
    _check_lease(root, lease)
    target = code_version(migrations)
    kinds = frozenset({"store", "store_full"})
    manifest = verify_backup(
        backup, expected_kind=kinds, expected_store_id=policy.store_id, migrations=migrations, os_=os_
    )
    if not manifest.logical_verified:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the backup {backup.name} has schema {manifest.schema_version}, which this version cannot verify",
        )
    if manifest.schema_version > target:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the backup {backup.name} has schema {manifest.schema_version}, which exceeds code version {target}",
        )
    if "store" in lease.open_handles():
        raise BrainError(ErrorCode.STORE_BUSY, "the store is open; close it before restoring it")
    check_store_restore_fences(
        root, backup, store_id=policy.store_id, policy_schema=policy.schema_version, target=target
    )
    pending = [m for m in migrations if m.to_version > manifest.schema_version]
    new_restore_epoch = lease.epoch + 1

    def build(stage: Path) -> None:
        staged = stage / "brain.db"
        _copy_snapshot(backup, "brain.db", manifest, staged, os_)
        if pending:
            try:
                migrate_staged_file(staged, pending, os_, flush=True)
            except sqlite3.Error as exc:
                raise sqlite_error("cannot migrate the staged data store", exc) from exc
        copy_blobs(backup / "cas", stage / "cas", manifest.blobs, os_)
        new_directory(stage / "staging", os_)
        if target >= 5:
            from superbrain.storage.skills import SkillRestoreStageHook

            effective_store_hooks: Sequence[RestoreStageHook] = stage_hooks
            if target >= 12 and not any(isinstance(h, SkillRestoreStageHook) for h in stage_hooks):
                effective_store_hooks = (SkillRestoreStageHook(policy), *stage_hooks)
            live_store_path = root.store_db if os.path.lexists(root.store_db) else None
            write_restore_epoch(stage, new_restore_epoch, os_)
            stage_store_restore_effects(
                stage,
                staged,
                policy=policy,
                restore_epoch=new_restore_epoch,
                target_schema=target,
                now=now,
                os_=os_,
                stage_hooks=effective_store_hooks,
                live_db_path=live_store_path,
            )

    replaced = stage_and_swap(root, lease, os_, target="store", purpose="restoring", build=build, now=now)
    crashpoint("restoring.store.after_swap_before_effect_drain")
    if target >= 5:
        drain_published_restore_effects(
            root, lease, os_, policy, now=now, target_schema=target, stage_hooks=stage_hooks
        )
    return RestoreReport(restored_from=backup, replaced_dir=replaced, new_epoch=lease.epoch, trust_generation=None)


def _write_generation(path: Path, generation: int, os_: OsAdapters, *, published: bool) -> None:
    """Set the trust generation of the closed policy database ``path`` and, if ``published``, its
    ``meta.store_published`` marker (C02); then make the file durable (``os_.publisher.flush_file``). A marker the
    copy already has is kept either way: a restore never clears it."""
    try:
        db = sqlite3.connect(path, isolation_level=None)
    except sqlite3.Error as exc:
        raise sqlite_error("cannot open the staged policy store", exc) from exc
    try:
        try:
            apply_durability_pragmas(db, os_.traits, foreign_keys=False)
            rows = db.execute("UPDATE trust SET generation = ? WHERE id = 1", (generation,)).rowcount
            if published:
                db.execute(
                    "INSERT INTO meta (key, value) VALUES (?, '1') ON CONFLICT (key) DO UPDATE SET value = '1'",
                    (STORE_PUBLISHED,),
                )
        except sqlite3.Error as exc:
            raise sqlite_error("cannot write the staged trust generation", exc) from exc
        if rows != 1:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the staged policy store has no trust row")
    finally:
        db.close()
    companions = (*db_files(path)[1:], path.with_name(f"{path.name}-journal"))
    leftovers = [p.name for p in companions if p.exists()]
    if leftovers:
        raise BrainError(ErrorCode.IO_ERROR, f"the staged policy store kept {leftovers} after closing")
    os_.publisher.flush_file(path)


def _live_policy(root: DataRoot, *, store_id: str, target: int) -> tuple[int, bool]:
    """The trust generation of the closed live ``policy.db`` and whether it holds store history: the
    ``meta.store_published`` marker or ANY intent (C02, ruling S5). Read without creating or changing any file;
    ``(0, False)`` if there is none. A ``policy.db`` that cannot be read or belongs to another store is
    ``INTEGRITY_FAILURE``; one whose schema or reader version exceeds ``target`` is ``UNSUPPORTED_VERSION``."""
    path = root.policy_db
    if not os.path.lexists(path):
        return 0, False
    try:
        db = open_readonly(path)
        try:
            info = _meta(db, path)
            if info.store_id != store_id:
                raise BrainError(
                    ErrorCode.INTEGRITY_FAILURE,
                    f"the live policy store belongs to store {info.store_id!r}, expected {store_id!r}",
                )
            if info.schema_version > target or info.min_reader_version > target:
                raise BrainError(
                    ErrorCode.UNSUPPORTED_VERSION,
                    f"the live policy store has schema {info.schema_version} "
                    f"(min_reader {info.min_reader_version}), which exceeds code version {target}",
                )
            rows = db.execute("SELECT id, generation FROM trust").fetchall()
            marked = "SELECT 1 FROM meta WHERE key = ? AND value = '1'"
            published = db.execute(marked, (STORE_PUBLISHED,)).fetchone() is not None
            published = published or db.execute("SELECT 1 FROM intents LIMIT 1").fetchone() is not None
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, f"cannot read the trust generation of the live policy store: {exc}"
        ) from exc
    if (
        len(rows) != 1
        or type(rows[0][0]) is not int
        or rows[0][0] != 1
        or type(rows[0][1]) is not int
        or rows[0][1] < 1
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "the live policy store has no valid trust generation")
    return rows[0][1], published


def _check_live_store_fence(root: DataRoot, *, store_id: str, target: int) -> None:
    """Refuse policy restore below v3/v6..v10+ when the live ``store.db`` requires a newer policy fence."""
    if not os.path.lexists(root.store_db):
        return
    path = root.store_db
    try:
        db = open_readonly(path)
        try:
            store_info = _meta(db, path)
            if store_info.store_id != store_id:
                raise BrainError(
                    ErrorCode.INTEGRITY_FAILURE,
                    f"the live data store belongs to store {store_info.store_id!r}, expected {store_id!r}",
                )
            if target < 3 and (store_info.schema_version >= 3 or store_info.min_reader_version >= 3):
                raise BrainError(
                    ErrorCode.UNSUPPORTED_VERSION,
                    f"the live data store has schema {store_info.schema_version} "
                    f"(min_reader {store_info.min_reader_version}), requiring policy schema >= 3",
                )
            max_sv = max(store_info.schema_version, store_info.min_reader_version)
            if (
                (target < 6 and max_sv >= 9)
                or (target < 7 and max_sv >= 10)
                or (target < 8 and max_sv >= 11)
                or (target < 9 and max_sv >= 12)
                or (target < 10 and max_sv >= 13)
                or (target >= 10 and max_sv > target + 3)
            ):
                req_p = (
                    max_sv - 3
                    if target >= 10
                    else (
                        10
                        if max_sv >= 13
                        else (9 if max_sv >= 12 else (8 if max_sv >= 11 else (7 if max_sv >= 10 else 6)))
                    )
                )
                raise BrainError(
                    ErrorCode.UNSUPPORTED_VERSION,
                    f"the live data store has schema {store_info.schema_version} "
                    f"(min_reader {store_info.min_reader_version}), requiring policy schema >= {req_p}",
                )
            ws_hv = _max_ledger_hv(db, ("policy.workspace_register",)) if target < 3 else None
            j_hv = _max_ledger_hv(db, ("journal.recorded", "journal.updated")) if target < 8 else None
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise BrainError(
            ErrorCode.INTEGRITY_FAILURE, f"cannot read the live data store before restoring policy: {exc}"
        ) from exc
    if target < 3 and ws_hv is not None and ws_hv >= 2:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the live data store records policy.workspace_register v{ws_hv}, requiring policy schema >= 3",
        )
    if j_hv is not None and ((target < 6 and j_hv >= 2) or (target < 7 and j_hv >= 3) or (target < 8 and j_hv >= 4)):
        req_p = 8 if j_hv >= 4 else (7 if j_hv >= 3 else 6)
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the live data store records journal v{j_hv}, requiring policy schema >= {req_p}",
        )


def check_policy_restore_fences(
    root: DataRoot,
    *,
    store_id: str,
    target: int,
    allow_corrupt_live: bool = False,
) -> tuple[int, bool]:
    """Validate live policy and cross-store fences before approval consumption or policy staging."""
    try:
        live_generation, live_history = _live_policy(root, store_id=store_id, target=target)
    except BrainError as err:
        if not allow_corrupt_live or err.code is not ErrorCode.INTEGRITY_FAILURE:
            raise
        live_generation, live_history = 0, os.path.lexists(root.store_db)
    try:
        _check_live_store_fence(root, store_id=store_id, target=target)
    except BrainError as err:
        if not allow_corrupt_live or err.code is not ErrorCode.INTEGRITY_FAILURE:
            raise
    return live_generation, live_history


def restore_policy(
    root: DataRoot,
    lease: WriterLease,
    os_: OsAdapters,
    backup: Path,
    *,
    store_id: str,
    now: datetime,
    migrations: Sequence[Migration] = POLICY_MIGRATIONS,
    live_carry_forward: bool = True,
    stage_hooks: Sequence[PolicyRestoreStageHook] = (),
    allow_corrupt_live: bool = False,
) -> RestoreReport:
    """Replace ``policy/`` with the ``policy`` backup at ``backup``, under a trust generation above every earlier one.

    An open ``store`` or ``policy`` handle is ``STORE_BUSY``, then the backup must verify against ``store_id`` and
    the live ``policy.db``, if any, must be readable (``INTEGRITY_FAILURE``) and no newer than ``migrations``
    (``UNSUPPORTED_VERSION``); all before anything is staged. An older backup snapshot is migrated in the stage to
    ``code_version(migrations)`` before setting ``trust.generation`` above the lock's mark, the backup's and the live
    store's. The staged copy also keeps ``meta.store_published`` (C02): it is set if the backup, the live policy
    store or a published ``brain.db`` shows the store was published, and never invented on a root whose store never
    was. Afterwards the caller opens a new runtime, so the store binds to the restored policy store and reconciles.
    """
    _check_lease(root, lease)
    target = code_version(migrations)
    busy = sorted({"store", "policy"} & lease.open_handles())
    if busy:
        raise BrainError(ErrorCode.STORE_BUSY, f"close {' and '.join(busy)} before restoring the policy store")
    manifest = verify_backup(backup, expected_kind="policy", expected_store_id=store_id, migrations=migrations, os_=os_)
    if manifest.schema_version > target:
        raise BrainError(
            ErrorCode.UNSUPPORTED_VERSION,
            f"the backup {backup.name} has schema {manifest.schema_version}, which exceeds code version {target}",
        )
    if manifest.trust_generation is None:  # verify_backup requires it for a policy backup
        raise AssertionError("a verified policy backup has a trust generation")
    live_generation, live_history = check_policy_restore_fences(
        root, store_id=store_id, target=target, allow_corrupt_live=allow_corrupt_live
    )
    generation = max(lease.state().trust_generation_hwm, manifest.trust_generation, live_generation) + 1
    # C02: never roll a store-history signal back. The backup's own marker is copied with it; the live policy's marker
    # or intents, or a published brain.db, set it in the stage, so it is atomic with the swap.
    published = live_history or os.path.lexists(root.store_db)
    pending = [m for m in migrations if m.to_version > manifest.schema_version]

    def build(stage: Path) -> None:
        staged = stage / "policy.db"
        _copy_snapshot(backup, "policy.db", manifest, staged, os_)
        if pending:
            try:
                migrate_staged_file(staged, pending, os_, flush=False)
            except sqlite3.Error as exc:
                raise sqlite_error("cannot migrate the staged policy store", exc) from exc
        _write_generation(staged, generation, os_, published=published)
        if target >= 4:
            effective_hooks: Sequence[PolicyRestoreStageHook] = stage_hooks
            if (
                target >= 5
                and live_carry_forward
                and not allow_corrupt_live
                and not any(isinstance(h, SessionPolicyRestoreStageHook) for h in effective_hooks)
            ):
                effective_hooks = (SessionPolicyRestoreStageHook(), *effective_hooks)
            if target >= 9 and not any(isinstance(h, SkillPolicyRestoreStageHook) for h in effective_hooks):
                effective_hooks = (*effective_hooks, SkillPolicyRestoreStageHook())
            stage_policy_restore_effects(
                root,
                staged,
                manifest=manifest,
                generation=generation,
                now=now,
                os_=os_,
                live_carry_forward=live_carry_forward and not allow_corrupt_live,
                stage_hooks=effective_hooks,
            )
        crashpoint("restoring.policy.after_generation_persist")

    replaced = stage_and_swap(root, lease, os_, target="policy", purpose="restoring", build=build, now=now)
    crashpoint("restoring.policy.before_hwm_update")
    lease.raise_trust_hwm(generation)
    return RestoreReport(
        restored_from=backup, replaced_dir=replaced, new_epoch=lease.epoch, trust_generation=generation
    )
