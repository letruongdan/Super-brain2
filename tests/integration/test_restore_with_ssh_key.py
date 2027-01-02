"""``brain restore --offline --ssh-key`` (F191), and the lessons it puts back in use (F107)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import find_ssh_keygen
from superbrain.composition import owner_entry
from superbrain.core._kernel_approval import ApprovalChannel, SignerEnrollment
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.maintenance import RevivedLesson
from superbrain.storage._restore_preview import restore_signers, revived_lessons
from superbrain.storage.layout import DataRoot
from superbrain.storage.live_backup import create_live_backup
from superbrain.storage.sqlite import open_readonly
from tests.integration import test_connect_harness
from tests.integration.test_connect_harness import Home


class Signed(Home):
    """A store whose signer is a real key file without a passphrase, and one backup of it."""

    def __init__(self, base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        keygen = find_ssh_keygen()
        assert keygen is not None, "this test needs OpenSSH"
        self.key = base / "key"
        subprocess.run([str(keygen), "-q", "-t", "ed25519", "-N", "", "-f", str(self.key)], check=True, timeout=30)
        public = Path(f"{self.key}.pub").read_text("utf-8").strip()
        monkeypatch.setattr(
            test_connect_harness, "ssh_enrollment",
            lambda owner: SignerEnrollment(owner_id=owner, channel=ApprovalChannel.SSH_KEY, public_key=public),
        )
        super().__init__(base)
        self.root = DataRoot.at(base / "data")
        self.store, self.policy = create_live_backup(
            self.root, self.os, self.os.clock.now(), store_id=self.report.store_id
        )

    def restore(self, kind: str, *how: str) -> int:
        backup = self.store if kind == "store" else self.policy
        return owner_entry.main([
            "restore", "--offline", "--kind", kind, "--backup", str(backup), *(how or ("--ssh-key", str(self.key))),
            "--config", str(self.cfg / "daemon.json"),
        ])

    def generation(self) -> int:
        with closing(open_readonly(self.root.policy_db)) as db:
            return int(db.execute("SELECT generation FROM trust").fetchone()[0])


@pytest.fixture
def home(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Signed:
    return Signed(trusted_tmp, monkeypatch)


def test_one_command_shows_signs_and_restores(home: Signed, capfd: pytest.CaptureFixture[str]) -> None:
    home.connect("codex")
    assert home.restore("store") == 0
    out, err = capfd.readouterr()
    assert json.loads(out)["data"]["target"] == "store"
    assert '"lessons_in_use_again": []' in err and "Your signature starts the restore" in err
    assert home.restore("policy") == 0
    assert json.loads(capfd.readouterr().out)["data"]["trust_generation"] > 1


def _garbage(path: Path) -> None:
    path.write_bytes(b"this is no database")


def _empty(path: Path) -> None:
    path.write_bytes(b"")


def _cut(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:4096])


def _torn(path: Path) -> None:
    """The header and the schema are whole, every other page is not."""
    raw = bytearray(path.read_bytes())
    raw[8192:] = b"\xff" * (len(raw) - 8192)
    path.write_bytes(raw)


def _one_table(path: Path) -> None:
    """All but one table can still be read, so the store looks whole at first sight."""
    with closing(open_readonly(path)) as db:
        size = db.execute("PRAGMA page_size").fetchone()[0]
        page = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'lesson_revocations'").fetchone()[0]
    raw = bytearray(path.read_bytes())
    raw[(page - 1) * size : page * size] = b"\xff" * size
    path.write_bytes(raw)


def _gone(path: Path) -> None:
    path.unlink()


@pytest.mark.parametrize("damage", [_garbage, _empty, _cut, _torn, _one_table, _gone])
def test_a_broken_policy_store_is_restored_where_it_lies(
    home: Signed, capfd: pytest.CaptureFixture[str], damage: Callable[[Path], None]
) -> None:
    damage(home.root.policy_db)
    assert home.restore("policy") == 0, capfd.readouterr().err
    assert home.generation() > 1


def _without_signers(backup: Path) -> None:
    with closing(sqlite3.connect(backup / "policy.db")) as db:
        db.execute("DROP TABLE signer")
        db.commit()


@pytest.mark.parametrize("broken_live", [True, False])
@pytest.mark.parametrize("damage", ["wrong-folder", "garbage", "no-signers"])
def test_a_folder_that_is_no_policy_backup_is_refused_and_left_as_it_is(
    home: Signed, capfd: pytest.CaptureFixture[str], damage: str, broken_live: bool
) -> None:
    if broken_live:
        _garbage(home.root.policy_db)
    right = home.policy
    if damage == "wrong-folder":
        home.policy = home.store
    elif damage == "garbage":
        _garbage(home.policy / "policy.db")
    else:
        _without_signers(home.policy)
    before = {path: path.read_bytes() for path in home.policy.rglob("*") if path.is_file()}
    assert home.restore("policy") == 1
    assert capfd.readouterr().err.startswith("integrity_failure")
    assert {path: path.read_bytes() for path in home.policy.rglob("*") if path.is_file()} == before
    if damage == "wrong-folder":
        home.policy = right
        assert home.restore("policy") == 0 and home.restore("store") == 0


def test_signers_that_cannot_be_read_are_an_error_not_a_crash(home: Signed) -> None:
    _garbage(home.root.policy_db)
    _without_signers(home.policy)
    with pytest.raises(BrainError) as err:
        restore_signers(home.root, home.policy)
    assert err.value.code is ErrorCode.IO_ERROR
    (home.policy / "policy.db").unlink()
    with pytest.raises(BrainError):
        restore_signers(home.root, home.policy)
    assert not (home.policy / "policy.db").exists()


def test_a_store_restore_says_when_the_policy_store_comes_first(
    home: Signed, capfd: pytest.CaptureFixture[str]
) -> None:
    _garbage(home.root.policy_db)
    for how in ((), ("--preview",)):
        capfd.readouterr()
        code = home.restore("store", *how)
        err = capfd.readouterr().err
        assert code == 1 and err.startswith("integrity_failure") and "--kind policy" in err


def test_a_key_that_is_not_enrolled_changes_nothing(home: Signed, capfd: pytest.CaptureFixture[str]) -> None:
    keygen = find_ssh_keygen()
    stranger = home.base / "stranger"
    subprocess.run([str(keygen), "-q", "-t", "ed25519", "-N", "", "-f", str(stranger)], check=True, timeout=30)
    before = home.state()
    assert home.restore("store", "--ssh-key", str(stranger)) == 1
    assert capfd.readouterr().err.startswith("unauthenticated")
    assert home.state() == before


@pytest.mark.parametrize("extra", [("--preview",), ("--approval-file", "/x"), ("--ssh-key", "/y")])
def test_one_way_to_approve_at_a_time(home: Signed, extra: tuple[str, ...]) -> None:
    assert home.restore("store", "--ssh-key", str(home.key), *extra) == 2


def _lessons(path: Path, rows: dict[str, str]) -> None:
    with closing(sqlite3.connect(path)) as db:
        columns = [row[1] for row in db.execute("PRAGMA table_info(lessons)") if row[3]]
        for lesson_id, state in rows.items():
            values: dict[str, Any] = {name: 1 if name.startswith("revision") else "x" for name in columns}
            values |= {"lesson_id": lesson_id, "state": state}
            marks = ", ".join("?" for _ in values)
            db.execute(f"INSERT INTO lessons ({', '.join(values)}) VALUES ({marks})", tuple(values.values()))
        db.commit()


def test_the_lessons_that_come_back_are_named_before_the_signature(home: Signed) -> None:
    states = ("active", "suspended", "superseded", "conflicted", "revoked")
    _lessons(home.store / "brain.db", {**{f"was-{state}": "active" for state in states}, "new": "active"})
    _lessons(home.store / "brain.db", {"not-then": "suspended"})
    _lessons(home.root.store_db, {**{f"was-{state}": state for state in states}, "not-then": "active"})
    assert revived_lessons(home.root, home.store) == tuple(
        RevivedLesson(f"was-{state}", state) for state in ("conflicted", "superseded", "suspended")
    )
    whole = home.root.store_db.read_bytes()
    for damage in (_garbage, _empty, _torn, _gone):
        home.root.store_db.write_bytes(whole)
        damage(home.root.store_db)
        assert revived_lessons(home.root, home.store) is None, damage.__name__


def test_a_backup_from_before_lessons_brings_none_back(home: Signed) -> None:
    with closing(sqlite3.connect(home.store / "brain.db")) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("DROP TABLE lessons")
        db.commit()
    assert revived_lessons(home.root, home.store) == ()


@pytest.mark.parametrize(
    ("again", "said"),
    [([], None), (None, "cannot be read"), ([{"lesson_id": "a", "state_now": "suspended"}], "1 lesson(s)")],
)
def test_the_warning_stands_beside_the_signature(
    capsys: pytest.CaptureFixture[str], again: Any, said: str | None
) -> None:
    owner_entry._show_before_signing({"restore": {"target": "store", "lessons_in_use_again": again}, "signing": {}})
    err = capsys.readouterr().err
    assert ("lesson" in err.split("}\n", 1)[-1].split("Your signature")[0]) is (said is not None)
    assert said is None or said in err
