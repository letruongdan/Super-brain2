"""``brain backup`` and the daily backup of an open brain (F190)."""

from __future__ import annotations

import shutil
import subprocess
import sys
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
from superbrain.core.ids import new_id
from superbrain.storage import backup, live_backup, prune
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
    left = root.backups_dir / (_old(home, "store", timedelta(days=6)) + f".deleting-{new_id()}")  # cut short last time
    (root.backups_dir / left.name.partition(".")[0]).rename(left)
    foreign = root.backups_dir / "mine.deleting-1"
    foreign.mkdir()
    renamed = root.backups_dir / _old(home, "store", timedelta(days=7))  # the owner keeps this one
    renamed = renamed.rename(renamed.with_name(renamed.name + ".deleting-keep"))
    with acquire_writer(root, home.os) as lease:
        store = PolicyStore.open(root, lease, home.os, migrations=KERNEL_POLICY_MIGRATIONS)
        try:
            operator = SimpleNamespace(service=lambda: SimpleNamespace(_policy=store))
            _backups(home, _Owner(), operator).look()
        finally:
            store.close()
    assert _names(home) == sorted([*kept, foreign.name, renamed.name])


def test_a_closed_brain_says_so(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    with pytest.raises(BrainError) as err:
        control_entry._run("backup", None, home.config, home.os)
    assert err.value.code in (ErrorCode.DAEMON_UNAVAILABLE, ErrorCode.NOT_FOUND)


@pytest.mark.parametrize("step", ["snapshot_live_db_pair", "_integrity", "copy_blobs"])
def test_a_backup_that_fails_leaves_nothing(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    home = Connected(trusted_tmp)
    before = _names(home)

    def broken(*_args: Any, **_options: Any) -> Any:
        raise BrainError(ErrorCode.IO_ERROR, "the disk is full")

    monkeypatch.setattr(live_backup if step == "snapshot_live_db_pair" else backup, step, broken)
    with pytest.raises(BrainError, match="disk is full"):
        _make(home)
    assert _names(home) == before


def test_a_folder_becomes_a_backup_only_after_every_check(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed at any step before its manifest, a folder counts neither as the newest backup nor against the seven."""
    home, seen = Connected(trusted_tmp), list[str]()
    steps: dict[str, Any] = {name: getattr(backup, name) for name in ("_integrity", "copy_blobs", "_write_manifest")}

    def watch(name: str) -> Callable[..., Any]:
        def step(*args: Any, **options: Any) -> Any:
            seen.append(name)
            if name != "_write_manifest":
                assert not list(_root(home).backups_dir.glob("*/manifest.json"))
            return steps[name](*args, **options)

        return step

    for name in steps:
        monkeypatch.setattr(backup, name, watch(name))
    _make(home)
    assert seen == ["_integrity", "_integrity", "copy_blobs", "_write_manifest", "_write_manifest"]


def test_a_backup_of_another_store_is_refused(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    before = _names(home)
    with pytest.raises(BrainError) as err:
        create_live_backup(_root(home), home.os, home.os.clock.now(), store_id=new_id())
    assert err.value.code is ErrorCode.INTEGRITY_FAILURE and _names(home) == before


@pytest.mark.parametrize("which", ["store_db", "policy_db"])
def test_a_store_replaced_meanwhile_is_copied_again(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    """What a restore does: another file takes the place of a database between the two copies."""
    home, copies = Connected(trusted_tmp), list[Path]()
    live, take = getattr(_root(home), which), backup._snapshot_db
    ids = backup._file_ids

    def moved(*paths: Path) -> list[tuple[int, int]]:
        # Windows does not let an open database be replaced, so there only the answer changes
        found = ids(*paths)
        return [(dev, ino + (path == live and len(copies) >= 2)) for path, (dev, ino) in zip(paths, found, strict=True)]

    def counted(source: Any, dest: Path, os_: Any) -> None:
        copies.append(dest)
        take(source, dest, os_)

    monkeypatch.setattr(backup, "_snapshot_db", counted)
    monkeypatch.setattr(backup, "_file_ids", moved)
    _make(home)
    assert len(copies) == 4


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
    ("ages", "missing", "due"),
    [([], None, True), ([timedelta(hours=1)], None, False), ([timedelta(hours=25)], None, True),
     ([timedelta(days=-2)], None, True), ([timedelta(hours=25), timedelta(hours=2)], None, False),
     ([timedelta(hours=1)], "store", True), ([timedelta(hours=1)], "policy", True)],
)
def test_one_backup_a_day(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, ages: list[timedelta], missing: str | None, due: bool
) -> None:
    home = Connected(trusted_tmp)
    for age in ages:
        for kind in {"store", "policy"} - {missing}:
            _old(home, kind, age)
    made: list[str] = []
    monkeypatch.setattr(live_backup, "create_live_backup", lambda *_, store_id: made.append(store_id))
    with pytest.raises(BrainError, match="closing"):
        _backups(home, _ClosingOwner()).look()
    assert made == [home.report.store_id] * due


def test_what_an_earlier_deletion_left_goes_also_when_no_backup_can_be_made(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Connected(trusted_tmp)
    before = _names(home)
    left = _root(home).backups_dir / _old(home, "store", timedelta(days=6))
    left.rename(left.with_name(f"{left.name}.deleting-{new_id()}"))

    def full(*_args: Any, **_options: Any) -> None:
        raise BrainError(ErrorCode.STORAGE_FULL, "no space left")

    monkeypatch.setattr(live_backup, "create_live_backup", full)
    with pytest.raises(BrainError, match="no space left"):
        _backups(home, _ClosingOwner()).look()  # an old backup is renamed only after a new one
    assert _names(home) == before


def test_a_deletion_that_fails_keeps_no_backup_from_being_made(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Connected(trusted_tmp)
    left = []
    for days in (7, 6):
        old = _root(home).backups_dir / _old(home, "store", timedelta(days=days))
        left.append(old.rename(old.with_name(f"{old.name}.deleting-{new_id()}")))
    remove = prune._delete

    def locked(path: Path) -> None:
        if path == left[0]:
            raise BrainError(ErrorCode.IO_ERROR, "a program has a file of it open")
        remove(path)

    monkeypatch.setattr(prune, "_delete", locked)
    _backups(home, _Owner(), SimpleNamespace(service=lambda: None)).look()
    assert newest_backup_at(_root(home).backups_dir, "store") is not None
    assert [path.exists() for path in left] == [True, False]
    monkeypatch.undo()
    _backups(home, _Owner(), SimpleNamespace(service=lambda: None)).look()
    assert not left[0].exists()


@pytest.mark.parametrize("when", ["before", "while it is made", "while old ones are deleted"])
def test_backups_moved_away_behind_a_link_are_left_alone(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    home = Connected(trusted_tmp)
    folder, away = _root(home).backups_dir, trusted_tmp / "archive"
    left = folder / _old(home, "store", timedelta(days=6))
    left = left.rename(left.with_name(f"{left.name}.deleting-{new_id()}"))

    def move(*_args: Any, **_options: Any) -> None:
        folder.rename(away)
        (away / left.name).mkdir(exist_ok=True)
        if sys.platform == "win32":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(folder), str(away)], check=True, capture_output=True)
        else:
            folder.symlink_to(away, target_is_directory=True)

    if when == "before":
        move()
    if when == "while old ones are deleted":  # and the other place has backups of today, so none is made
        for kind in ("store", "policy"):
            _old(home, kind, timedelta(hours=1))
        monkeypatch.setattr(prune, "_delete", move)
    renamed: list[datetime] = []
    policy = SimpleNamespace(set_aside_old_backups=renamed.append)
    monkeypatch.setattr(live_backup, "create_live_backup", move)
    with pytest.raises(BrainError) as err:
        _backups(home, _Owner(), SimpleNamespace(service=lambda: SimpleNamespace(_policy=policy))).look()
    assert renamed == []
    assert err.value.code is ErrorCode.UNSAFE_PATH
    assert (away / left.name).is_dir()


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
