"""A backup of a brain that is open: both stores as one moment, without waiting for or blocking its owner thread."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import OsAdapters
from superbrain.storage import backup
from superbrain.storage.backup import snapshot_live_db_pair
from superbrain.storage.layout import DataRoot

__all__ = ["create_live_backup"]

_PAIR_ATTEMPTS = 5


def create_live_backup(root: DataRoot, os_: OsAdapters, now: datetime, *, store_id: str) -> tuple[Path, Path]:
    """Write a ``store`` and a ``policy`` backup of the same moment; returns their folders.

    Nothing here needs the writer lease: it reads two databases and blobs, which never change once written, and it
    writes only folders of its own. A blob that garbage collection removes meanwhile fails the backup; it is not
    left out silently. The copied databases are checked, and each blob is as it is copied; a manifest, which makes
    a folder a backup, comes only after all of that. The files are not read a second time here: ``doctor`` does that
    with the newest backup and ``restore`` with the one it is given. Whatever fails, both folders are removed, so
    only a crash leaves one without a manifest.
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
        for snapshot in (store_db, policy_db):
            if backup._schema_info(snapshot).store_id != store_id:
                raise backup._fail("store_id", f"{snapshot.name} belongs to another store")
            with backup._open_snapshot(snapshot) as db:
                backup._integrity(db)
        with backup._open_snapshot(store_db) as db:
            roots = backup._roots(db)
        backup.copy_blobs(root.cas_dir, store_dir / "cas", roots, os_)
        backup._write_manifest(policy_dir, "policy", (), now, os_)
        backup._write_manifest(store_dir, "store", sorted(roots), now, os_)
    except BaseException:
        for folder in made:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    return store_dir, policy_dir
