"""One backup a day of an open brain, made by itself. ``brain backup`` makes another whenever the owner asks."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

from superbrain.core.errors import BrainError
from superbrain.core.incidents import log_failure
from superbrain.ports.os import OsAdapters

if TYPE_CHECKING:
    from superbrain.application.approvals import OperatorHandle
    from superbrain.application.owner_loop import OwnerLoop
    from superbrain.storage.policy_store import PolicyStore

__all__ = ["BACKUP_EVERY", "BrainBackups"]

BACKUP_EVERY = timedelta(hours=24)
_FIRST_LOOK_S = 120.0
"""After opening: the tool that opened the brain is asking it something now."""
_LOOK_EVERY_S = 1800.0
_OWNER_WAIT_S = 10.0


class BrainBackups:
    """Runs on a thread of its own; only the renaming of old backups, which needs the writer lease, runs on the owner's.

    It keeps no state: the names of the backups say when the last one was made. A brain that closes in the middle of
    one leaves a folder without a manifest, which nothing takes for a backup.
    """

    def __init__(
        self, owner: OwnerLoop, operator: OperatorHandle, data_root: Path, store_id: str, os_: OsAdapters,
        *, first_look_s: float = _FIRST_LOOK_S, look_every_s: float = _LOOK_EVERY_S,
    ) -> None:
        self._owner, self._operator, self._root, self._store_id, self._os = owner, operator, data_root, store_id, os_
        self._first_look_s, self._look_every_s = first_look_s, look_every_s

    def look(self) -> None:
        """Make the backup of the day if it is missing. Then delete the old ones, also after one the owner made.

        First of all what is left of an earlier deletion goes: it may be what fills the disk. What cannot be deleted
        now, such as a file some program has open, is left for the next look and keeps no backup from being made.
        """
        from superbrain.storage.layout import DataRoot
        from superbrain.storage.live_backup import create_live_backup
        from superbrain.storage.prune import newest_backup_at

        root, now = DataRoot.at(self._root), self._os.clock.now()
        self._clean(root.backups_dir)
        newest = [newest_backup_at(root.backups_dir, kind) for kind in ("store", "policy")]
        if not all(at is not None and now - BACKUP_EVERY < at <= now for at in newest):
            create_live_backup(root, self._os, now, store_id=self._store_id)
        self._owner.run_owner_action(lambda: self._set_aside(root.backups_dir)).result(timeout=_OWNER_WAIT_S)
        self._clean(root.backups_dir)

    def _clean(self, backups_dir: Path) -> None:
        from superbrain.storage.prune import delete_set_aside

        self._os.paths.reject_links(backups_dir)  # a link put there since the brain opened leads elsewhere
        try:
            delete_set_aside(backups_dir)
        except BrainError:
            log_failure("old_backups", level=logging.WARNING)

    def _set_aside(self, backups_dir: Path) -> None:
        self._os.paths.reject_links(backups_dir)
        service = self._operator.service()
        if service is not None:
            cast("PolicyStore", service._policy).set_aside_old_backups(self._os.clock.now())

    def keep_daily(self, stop: threading.Event) -> None:
        """Start the daily backup; it ends with ``stop``."""
        threading.Thread(target=self._daily, args=(stop,), name="superbrain-backup", daemon=True).start()

    def _daily(self, stop: threading.Event) -> None:
        wait_s = self._first_look_s
        while not stop.wait(wait_s):
            wait_s = self._look_every_s
            try:
                self.look()
            except Exception:  # noqa: BLE001 - the brain goes on without it, and doctor reports an old backup
                log_failure("daily_backup", level=logging.WARNING)
