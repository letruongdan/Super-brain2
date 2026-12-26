import os
import stat
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from superbrain.adapters.os.clock import SystemClock
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import PermissionGuard, PermissionProbe
from tests.support.clock import FakeClock
from tests.support.platform import posix_only, windows_only
from tests.support.winacl import fake_owner, fake_unsupported_ace, grant, like_a_second_drive, set_only


@pytest.fixture
def guard() -> PermissionGuard:
    if sys.platform == "win32":
        from superbrain.adapters.os.permissions import WindowsPermissionGuard

        return WindowsPermissionGuard()
    else:
        from superbrain.adapters.os.permissions import PosixPermissionGuard

        return PosixPermissionGuard()


def secured_file(tmp_path: Path, guard: PermissionGuard) -> Path:
    d = tmp_path / "root"
    d.mkdir()
    guard.secure_directory(d)
    f = d / "x.db"
    f.write_bytes(b"x")
    guard.secure_file(f)
    return f


def test_secured_tree_has_no_problems(tmp_path: Path, guard: PermissionGuard) -> None:
    d = tmp_path / "root"
    d.mkdir()
    guard.secure_directory(d)
    f = d / "x.db"
    f.write_bytes(b"x")
    guard.secure_file(f)
    assert guard.problems(d) == []


def test_unsecured_nested_entry_is_found_recursively(tmp_path: Path, guard: PermissionGuard) -> None:
    f = secured_file(tmp_path, guard)
    sub = f.parent / "sub"
    sub.mkdir()
    guard.secure_directory(sub)
    inner = sub / "y.db"
    inner.write_bytes(b"y")
    if sys.platform != "win32":
        os.chmod(inner, 0o644)
    else:
        grant(inner, "S-1-1-0", 0x120089)  # FILE_GENERIC_READ
    assert [p.path for p in guard.problems(f.parent)] == [inner]


def test_securing_a_missing_path_raises_brain_error(tmp_path: Path, guard: PermissionGuard) -> None:
    with pytest.raises(BrainError) as err:
        guard.secure_directory(tmp_path / "missing")
    assert err.value.code is ErrorCode.INSECURE_PERMISSIONS


@posix_only
def test_posix_secure_modes(tmp_path: Path, guard: PermissionGuard) -> None:
    f = secured_file(tmp_path, guard)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert stat.S_IMODE(f.parent.stat().st_mode) == 0o700


@posix_only
def test_group_readable_file_is_reported(tmp_path: Path, guard: PermissionGuard) -> None:
    f = secured_file(tmp_path, guard)
    os.chmod(f, 0o640)
    assert [p.path for p in guard.problems(f.parent)] == [f]


@windows_only
def test_everyone_ace_is_reported(tmp_path: Path, guard: PermissionGuard) -> None:
    import ntsecuritycon

    f = secured_file(tmp_path, guard)
    grant(f, "S-1-1-0", ntsecuritycon.FILE_GENERIC_READ)
    assert [p.path for p in guard.problems(f.parent)] == [f]


@windows_only
def test_foreign_owner_is_reported_even_with_safe_dacl(
    tmp_path: Path, guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = secured_file(tmp_path, guard)
    fake_owner(monkeypatch, f, "S-1-5-21-1-2-3-1001")
    assert [p.path for p in guard.problems(f.parent)] == [f]


@windows_only
@pytest.mark.parametrize("right", ["FILE_DELETE_CHILD", "DELETE"])
def test_ancestor_with_takeover_right_for_users_is_reported(
    trusted_tmp: Path, guard: PermissionGuard, right: str
) -> None:
    import ntsecuritycon

    parent = trusted_tmp / "p"
    parent.mkdir()
    guard.secure_directory(parent)
    assert [x for x in guard.check_ancestors(parent / "root") if x.path == parent] == []  # baseline
    grant(parent, "S-1-5-32-545", getattr(ntsecuritycon, right))
    assert [x.path for x in guard.check_ancestors(parent / "root") if x.path == parent] == [parent]


def test_what_the_user_owns_can_be_secured_with_no_right_beyond_modify(
    trusted_tmp: Path, guard: PermissionGuard
) -> None:
    shared = trusted_tmp / "shared"
    shared.mkdir()
    if sys.platform == "win32":
        like_a_second_drive(shared)
    folder, file = shared / "folder", shared / "file"
    folder.mkdir()
    file.write_bytes(b"x")
    assert isinstance(guard, PermissionProbe) and guard.can_secure(file)
    guard.secure_file(file)
    guard.secure_directory(folder)
    assert guard.object_problems(file) == guard.object_problems(folder) == []
    assert not guard.can_secure(shared / "missing")


@posix_only
def test_a_file_of_another_account_cannot_be_secured(
    tmp_path: Path, guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "file"
    file.write_bytes(b"x")
    monkeypatch.setattr(os, "geteuid", lambda: file.stat().st_uid + 1)
    assert isinstance(guard, PermissionProbe) and not guard.can_secure(file)


@posix_only
def test_root_cannot_make_a_file_of_another_account_its_own_with_a_mode(
    tmp_path: Path, guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "file"
    file.write_bytes(b"x")
    theirs = SimpleNamespace(st_uid=1000)
    assert isinstance(guard, PermissionProbe)
    with monkeypatch.context() as patch:
        patch.setattr(os, "geteuid", lambda: 0)
        patch.setattr(os, "lstat", lambda path: theirs)
        assert not guard.can_secure(file)


def test_whether_a_folder_takes_new_files(tmp_path: Path, guard: PermissionGuard) -> None:
    assert isinstance(guard, PermissionProbe)
    for a_folder in (False, True):
        assert guard.can_add_to(tmp_path, a_folder=a_folder)
        assert not guard.can_add_to(tmp_path / "missing", a_folder=a_folder)


@windows_only
def test_the_rights_to_add_a_file_and_a_folder_are_told_apart(tmp_path: Path, guard: PermissionGuard) -> None:
    """The answer is compared with what Windows then does: an elevated account can pass a DACL that refuses it."""
    folder = tmp_path / "read-only"
    folder.mkdir()
    assert isinstance(guard, PermissionProbe)

    def _done(action: Callable[[], object]) -> bool:
        try:
            action()
        except PermissionError:
            return False
        return True

    read = 0x1200A9
    for mask in (read, read | 0x2, read | 0x4, 0x1301BF):  # read, plus "add file", plus "add folder", Modify
        set_only(folder, mask)
        file = tmp_path / f"{mask:x}"
        file.write_bytes(b"x")
        may_add_file, may_add_folder = (guard.can_add_to(folder, a_folder=kind) for kind in (False, True))
        assert may_add_file is _done(lambda file=file: os.rename(file, folder / file.name))  # type: ignore[misc]
        assert may_add_folder is _done((folder / f"{mask:x}-folder").mkdir)
        assert may_add_file or not mask & 0x2
        assert may_add_folder or not mask & 0x4


@windows_only
@pytest.mark.parametrize(
    ("mask", "real_volume", "refused"),
    [
        (0x1301BF, True, False),  # "Modify" for every account: the Windows default on the root of a second drive
        (0x1301BF, False, True),  # a subst drive: its root is a folder that DELETE lets others rename
        (0x1301BF, None, True),
        (0x1301BF | 0x40, True, True),  # FILE_DELETE_CHILD: others can rename what is directly below the root
        (0x1301BF | 0x40000, True, True),  # WRITE_DAC
    ],
)
def test_right_to_delete_a_volume_root_is_no_takeover(
    guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch, mask: int, real_volume: bool | None, refused: bool
) -> None:
    from superbrain.adapters.os import permissions

    root = Path(Path.cwd().anchor)
    monkeypatch.setattr(permissions, "_owner_and_allowed_aces", lambda _path: ("S-1-5-18", [(0, mask, "S-1-5-11")]))
    if real_volume is None:  # it cannot be told whether it is one

        def _unknown(_path: Path, *, strict: bool = False) -> str:
            if strict:
                raise PermissionError(5, "Access is denied")
            return str(root)

        monkeypatch.setattr(os.path, "realpath", _unknown)
    elif not real_volume:
        monkeypatch.setattr(os.path, "realpath", lambda _path, **_kw: "D:\\some\\folder")
    assert [x.path for x in guard.check_ancestors(root / "store")] == ([root] if refused else [])


@windows_only
def test_unsupported_ace_type_becomes_brain_error(
    tmp_path: Path, guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = secured_file(tmp_path, guard)
    fake_unsupported_ace(monkeypatch)
    with pytest.raises(BrainError) as err:
        guard.problems(f.parent)
    assert err.value.code is ErrorCode.INSECURE_PERMISSIONS
    assert isinstance(err.value.__cause__, NotImplementedError)
    with pytest.raises(BrainError) as err2:
        guard.check_ancestors(f.parent / "root")
    assert err2.value.code is ErrorCode.INSECURE_PERMISSIONS


@windows_only
def test_ancestor_with_only_add_file_for_users_is_accepted(tmp_path: Path, guard: PermissionGuard) -> None:
    import ntsecuritycon

    parent = tmp_path / "p"
    parent.mkdir()
    guard.secure_directory(parent)
    grant(parent, "S-1-5-32-545", ntsecuritycon.FILE_ADD_FILE | ntsecuritycon.FILE_ADD_SUBDIRECTORY)
    assert [x for x in guard.check_ancestors(parent / "root") if x.path == parent] == []


@windows_only
def test_foreign_owned_ancestor_with_safe_looking_dacl_is_reported(
    tmp_path: Path, guard: PermissionGuard, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = tmp_path / "p"
    parent.mkdir()
    guard.secure_directory(parent)
    fake_owner(monkeypatch, parent, "S-1-5-21-1-2-3-1001")  # owner is another account; DACL is still user + SYSTEM
    assert [x.path for x in guard.check_ancestors(parent / "root") if x.path == parent] == [parent]


@windows_only
def test_inherit_only_ace_does_not_count_for_the_ancestor_itself(tmp_path: Path, guard: PermissionGuard) -> None:
    import ntsecuritycon

    parent = tmp_path / "p"
    parent.mkdir()
    guard.secure_directory(parent)
    inherit_only = (
        ntsecuritycon.INHERIT_ONLY_ACE | ntsecuritycon.OBJECT_INHERIT_ACE | ntsecuritycon.CONTAINER_INHERIT_ACE
    )
    grant(parent, "S-1-5-32-545", ntsecuritycon.FILE_DELETE_CHILD | ntsecuritycon.DELETE, inherit_only)
    assert [x for x in guard.check_ancestors(parent / "root") if x.path == parent] == []


@windows_only
def test_trusted_owner_chain_is_accepted(trusted_tmp: Path, guard: PermissionGuard) -> None:
    assert guard.check_ancestors(trusted_tmp / "root") == []


@windows_only
def test_protected_subtree_chain_is_accepted(tmp_path: Path, guard: PermissionGuard) -> None:
    # Hermetic: whatever ACEs the machine's temp directory carries must not influence the part below ``base``.
    base = tmp_path / "base"
    base.mkdir()
    guard.secure_directory(base)
    nested = base / "a"
    nested.mkdir()
    problems = guard.check_ancestors(nested / "root")
    assert [x for x in problems if x.path.is_relative_to(base)] == []


@posix_only
def test_world_writable_ancestor_without_sticky_is_reported(tmp_path: Path, guard: PermissionGuard) -> None:
    p = tmp_path / "open"
    p.mkdir()
    os.chmod(p, 0o777)
    assert guard.check_ancestors(p / "root") != []


@posix_only
def test_sticky_world_writable_ancestor_is_accepted(tmp_path: Path, guard: PermissionGuard) -> None:
    p = tmp_path / "tmpdir"
    p.mkdir()
    os.chmod(p, 0o1777)
    assert [x for x in guard.check_ancestors(p / "root") if x.path == p] == []


def test_system_clock_is_utc_aware() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None and now.utcoffset() == timedelta(0)


def test_fake_clock_advances_and_sets() -> None:
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    clock.advance(timedelta(seconds=5))
    assert clock.now() == datetime(2026, 1, 1, 0, 0, 5, tzinfo=UTC)
    clock.set(datetime(2027, 1, 1, tzinfo=timezone(timedelta(hours=7))))
    assert clock.now() == datetime(2026, 12, 31, 17, tzinfo=UTC)
    assert clock.now().tzinfo is UTC


def test_fake_clock_refuses_naive_datetimes() -> None:
    with pytest.raises(AssertionError):
        FakeClock(datetime(2026, 1, 1))
    clock = FakeClock(datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(AssertionError):
        clock.set(datetime(2026, 1, 1))


def test_object_problems_checks_only_the_object_itself(tmp_path: Path, guard: PermissionGuard) -> None:
    f = secured_file(tmp_path, guard)
    if sys.platform != "win32":
        os.chmod(f, 0o644)
    else:
        grant(f, "S-1-1-0", 0x120089)  # FILE_GENERIC_READ
    assert guard.object_problems(f.parent) == []
    assert [p.path for p in guard.object_problems(f)] == [f]
    assert [p.path for p in guard.problems(f.parent)] == [f]


@pytest.mark.parametrize(
    ("sddl", "inherited"),
    [
        ("D:AI(A;ID;FA;;;SY)", True),
        ("D:PAI(A;;FA;;;SY)(A;OICIID;FR;;;BU)", True),
        ('D:AI(A;;FA;;;SY)(XA;ID;FR;;;WD;(@USER.department == "x"))', True),
        ("D:P(A;;FA;;;SY)", False),
        ("D:(A;OICI;FA;;;SY)", False),
        ('D:P(XA;;FR;;;WD;(@USER.department == "fixture"))', False),
        ("D:", False),
    ],
)
def test_inherited_entries_are_recognised_in_every_kind_of_entry(sddl: str, inherited: bool) -> None:
    from superbrain.adapters.os._pinned_perm_check import _INHERITED_ACE

    assert (_INHERITED_ACE.search(sddl) is not None) is inherited
