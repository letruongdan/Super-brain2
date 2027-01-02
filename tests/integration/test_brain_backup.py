"""``brain backup`` and the daily backup of an open brain (F190)."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from superbrain.composition import control_entry
from superbrain.composition._backup import BrainBackups
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.storage import live_backup
from superbrain.storage.backup import verify_backup
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.layout import DataRoot
from superbrain.storage.live_backup import create_live_backup
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.prune import backup_dir_name, newest_backup_at
from superbrain.storage.writer import acquire_writer
from tests.integration.test_brain_autostart import Connected


@pytest.fixture
def brain(trusted_tmp: Path) -> Iterator[Connected]:
    one = Connected(trusted_tmp)
    control_entry.start_brain(one.config, one.os)
    try:
        yield one
    finally:
        control_entry.stop_brain(one.config, one.os)


def _root(home: Connected) -> DataRoot:
    return DataRoot.at(home.base / "data")


def _names(home: Connected) -> list[str]:
    folder = _root(home).backups_dir
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def _make(home: Connected) -> tuple[Path, Path]:
    return create_live_backup(_root(home), home.os, home.os.clock.now(), store_id=home.report.store_id)


def _old(home: Connected, kind: str, age: timedelta) -> str:
    """A finished backup of an earlier day; only its name and its manifest count here."""
    folder = _root(home).backups_dir / backup_dir_name(kind, home.os.clock.now() - age)
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_bytes(b"{}")
    return folder.name


def test_the_owner_backs_up_an_open_brain(brain: Connected) -> None:
    made = control_entry._run("backup", None, brain.config, brain.os)
    for kind, migrations in (("store", KERNEL_STORE_MIGRATIONS), ("policy", KERNEL_POLICY_MIGRATIONS)):
        verify_backup(
            Path(str(made[kind])), expected_kind=kind, expected_store_id=brain.report.store_id,  # type: ignore[arg-type]
            migrations=migrations, os_=brain.os,
        )
    assert brain.health()["ok"] is True


def test_old_backups_go_also_when_the_owner_made_the_last_one(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    root = _root(home)
    shutil.rmtree(root.backups_dir, ignore_errors=True)
    kept = [_old(home, kind, timedelta(hours=hours)) for hours in range(1, 8) for kind in ("store", "policy")]
    _old(home, "store", timedelta(days=5))
    _old(home, "policy", timedelta(days=5))
    left = root.backups_dir / (_old(home, "store", timedelta(days=6)) + ".deleting-1")  # cut short last time
    (root.backups_dir / left.name.partition(".")[0]).rename(left)
    foreign = root.backups_dir / "mine.deleting-1"
    foreign.mkdir()
    with acquire_writer(root, home.os) as lease:
        store = PolicyStore.open(root, lease, home.os, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            operator = SimpleNamespace(service=lambda: SimpleNamespace(_policy=store))
            _backups(home, _Owner(), operator).look()
        finally:
            store.close()
    assert _names(home) == sorted([*kept, foreign.name])


def test_a_closed_brain_says_so(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    with pytest.raises(BrainError) as err:
        control_entry._run("backup", None, home.config, home.os)
    assert err.value.code in (ErrorCode.DAEMON_UNAVAILABLE, ErrorCode.NOT_FOUND)


@pytest.mark.parametrize("step", ["snapshot_live_db_pair", "verify_backup"])
def test_a_backup_that_fails_leaves_nothing(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    home = Connected(trusted_tmp)
    before = _names(home)

    def broken(*_args: Any, **_options: Any) -> Any:
        raise BrainError(ErrorCode.IO_ERROR, "the disk is full")

    monkeypatch.setattr(live_backup, step, broken)
    with pytest.raises(BrainError, match="disk is full"):
        _make(home)
    assert _names(home) == before


def test_stores_that_never_hold_still_are_not_backed_up_apart(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Connected(trusted_tmp)
    before = _names(home)
    monkeypatch.setattr(live_backup, "snapshot_live_db_pair", lambda *_: False)
    with pytest.raises(BrainError) as err:
        _make(home)
    assert err.value.code is ErrorCode.STORE_BUSY and _names(home) == before


class _Owner:
    def run_owner_action(self, action: Callable[[], None]) -> Future[None]:
        done: Future[None] = Future()
        action()
        done.set_result(None)
        return done


class _ClosingOwner:
    def run_owner_action(self, _action: object) -> Future[None]:
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "closing")


def _backups(home: Connected, owner: object, operator: object = None, **waits: float) -> BrainBackups:
    return BrainBackups(
        cast(Any, owner), cast(Any, operator), home.base / "data", home.report.store_id, home.os, **waits
    )


@pytest.mark.parametrize(
    ("ages", "due"),
    [([], True), ([timedelta(hours=1)], False), ([timedelta(hours=25)], True), ([timedelta(days=-2)], True),
     ([timedelta(hours=25), timedelta(hours=2)], False)],
)
def test_one_backup_a_day(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, ages: list[timedelta], due: bool
) -> None:
    home = Connected(trusted_tmp)
    for age in ages:
        _old(home, "store", age)
    made: list[str] = []
    monkeypatch.setattr(live_backup, "create_live_backup", lambda *_, store_id: made.append(store_id))
    with pytest.raises(BrainError, match="closing"):
        _backups(home, _ClosingOwner()).look()
    assert made == [home.report.store_id] * due


def test_a_folder_without_a_manifest_is_no_backup(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    (_root(home).backups_dir / _old(home, "store", timedelta(0)) / "manifest.json").unlink()
    assert newest_backup_at(_root(home).backups_dir, "store") is None


def test_the_daily_backup_runs_by_itself_and_ends_with_the_brain(trusted_tmp: Path) -> None:
    home, stop = Connected(trusted_tmp), threading.Event()
    _backups(home, _ClosingOwner(), first_look_s=0.0, look_every_s=0.05).keep_daily(stop)
    deadline = time.monotonic() + 20
    while newest_backup_at(_root(home).backups_dir, "store") is None and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.3)  # several more looks
    stop.set()
    made = [name for name in _names(home) if name.startswith("store-")]
    assert len(made) == 1  # the owner could not delete old ones, and the backup counts all the same
    newest = newest_backup_at(_root(home).backups_dir, "store")
    assert newest is not None and datetime.now(UTC) - newest < timedelta(minutes=1)
