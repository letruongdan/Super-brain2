"""A backup of a brain that is open: both stores as one moment, without waiting for or blocking its owner thread."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import OsAdapters
from superbrain.storage import backup
from superbrain.storage.backup import snapshot_live_db_pair, verify_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.layout import DataRoot

__all__ = ["create_live_backup"]

_PAIR_ATTEMPTS = 5


def create_live_backup(root: DataRoot, os_: OsAdapters, now: datetime, *, store_id: str) -> tuple[Path, Path]:
    """Write and verify a ``store`` and a ``policy`` backup of the same moment; returns their folders.

    Nothing here needs the writer lease: it reads two databases and blobs, which never change once written, and it
    writes only folders of its own. A blob that garbage collection removes meanwhile fails the backup; it is not
    left out silently. Whatever fails, both folders are removed, so only a crash leaves one without a manifest.
    """
    made: list[Path] = []
    try:
        store_dir = backup._new_backup_dir(root.backups_dir, "store", now, os_)
        made.append(store_dir)
        policy_dir = backup._new_backup_dir(root.backups_dir, "policy", now, os_)
        made.append(policy_dir)
        store_db, policy_db = store_dir / "brain.db", policy_dir / "policy.db"
        for _ in range(_PAIR_ATTEMPTS):
            if snapshot_live_db_pair(root.store_db, root.policy_db, store_db, policy_db, os_):
                break
        else:
            raise BrainError(ErrorCode.STORE_BUSY, "store busy")
        backup._secure_snapshot(store_db, os_)
        backup._secure_snapshot(policy_db, os_)
        with backup._open_snapshot(store_db) as db:
            roots = backup._roots(db)
        backup.copy_blobs(root.cas_dir, store_dir / "cas", roots, os_)
        backup._write_manifest(policy_dir, "policy", (), now, os_)
        backup._write_manifest(store_dir, "store", sorted(roots), now, os_)
        verify_backup(
            store_dir, expected_kind="store", expected_store_id=store_id, migrations=KERNEL_STORE_MIGRATIONS, os_=os_
        )
        verify_backup(
            policy_dir, expected_kind="policy", expected_store_id=store_id, migrations=KERNEL_POLICY_MIGRATIONS, os_=os_
        )
    except BaseException:
        for folder in made:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    return store_dir, policy_dir
