"""Content-addressed, write-once O9 review config files (design 2026-12-19-o9-config-content-addressed)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

import superbrain.adapters.harness._o9_config_store as store
from superbrain.adapters.harness._profile_config_checks import resolve_pinned_file_and_bytes
from superbrain.adapters.harness._scratch_pin import is_reparse_or_symlink

PAYLOAD = b'{"env":{"K":"v"}}'


def _name(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest() + ".json"


def _config_dir(tmp_path: Path) -> Path:
    review_run = (tmp_path / "review_run").resolve()
    review_run.mkdir()
    cfg = store.prepare_o9_config_dir(review_run)
    assert cfg == review_run / "o9_config" and cfg.is_dir()
    return cfg


def _link_dir(link: Path, target: Path) -> None:
    """Create a directory junction (Windows) or symlink (POSIX) at ``link``."""
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def _temps(cfg: Path) -> list[str]:
    return [n for n in os.listdir(cfg) if n.startswith(".tmp-")]


def test_ensure_writes_digest_named_file_and_reuses_it(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    p1 = store.ensure_o9_config_file(cfg, PAYLOAD)
    assert p1 is not None and p1 == cfg / _name(PAYLOAD)
    assert store.o9_config_name(PAYLOAD) == _name(PAYLOAD)
    assert p1.read_bytes() == PAYLOAD
    st1 = os.stat(p1)
    p2 = store.ensure_o9_config_file(cfg, PAYLOAD)
    st2 = os.stat(p1)
    assert p2 == p1 and (st1.st_ino, st1.st_mtime_ns) == (st2.st_ino, st2.st_mtime_ns)
    assert _temps(cfg) == []
    assert store.verify_o9_config_file(p1, PAYLOAD) is True
    assert store.verify_o9_config_file(p1, PAYLOAD + b" ") is False


def test_ensure_refuses_wrong_bytes_and_leaves_file(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    target = cfg / _name(PAYLOAD)
    target.write_bytes(b"x")
    assert store.ensure_o9_config_file(cfg, PAYLOAD) is None
    assert target.read_bytes() == b"x" and _temps(cfg) == []
    other = b'{"mcpServers":{}}'
    good = store.ensure_o9_config_file(cfg, other)  # positive twin
    assert good == cfg / _name(other) and good.read_bytes() == other


def test_ensure_refuses_directory_or_link_at_target(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    target = cfg / _name(PAYLOAD)
    target.mkdir()
    assert store.ensure_o9_config_file(cfg, PAYLOAD) is None
    assert target.is_dir() and _temps(cfg) == []
    target.rmdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _link_dir(target, elsewhere)
    assert store.ensure_o9_config_file(cfg, PAYLOAD) is None
    assert is_reparse_or_symlink(target) and list(elsewhere.iterdir()) == []


def test_prepare_refuses_linked_dirs(tmp_path: Path) -> None:
    real = (tmp_path / "real").resolve()
    real.mkdir()
    linked_run = tmp_path / "linked_run"
    _link_dir(linked_run, real)
    assert store.prepare_o9_config_dir(linked_run.absolute()) is None
    assert list(real.iterdir()) == []
    review_run = (tmp_path / "review_run").resolve()
    review_run.mkdir()
    _link_dir(review_run / "o9_config", real)
    assert store.prepare_o9_config_dir(review_run) is None
    assert list(real.iterdir()) == []
    ok_run = (tmp_path / "ok_run").resolve()  # positive twin
    ok_run.mkdir()
    assert store.prepare_o9_config_dir(ok_run) == ok_run / "o9_config"
    assert store.prepare_o9_config_dir((tmp_path / "missing_run").resolve()) is None


def test_ensure_concurrent_same_payload(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    barrier = threading.Barrier(8)
    results: list[Path | None] = []
    lock = threading.Lock()

    def _worker() -> None:
        barrier.wait()
        res = store.ensure_o9_config_file(cfg, PAYLOAD)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [cfg / _name(PAYLOAD)] * 8
    assert (cfg / _name(PAYLOAD)).read_bytes() == PAYLOAD and _temps(cfg) == []


def test_ensure_crash_after_temp_write_then_sweep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)

    def _crash(*_a: object, **_kw: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "link", _crash)
    with pytest.raises(KeyboardInterrupt):
        store.ensure_o9_config_file(cfg, PAYLOAD)
    monkeypatch.undo()
    assert not (cfg / _name(PAYLOAD)).exists() and len(_temps(cfg)) == 1
    store.sweep_o9_config_dir(cfg, frozenset())
    assert len(_temps(cfg)) == 1  # our own pid: never removed while this process lives
    monkeypatch.setattr(store, "pid_confirmed_dead_os", lambda pid: True)  # the next process sees a dead writer
    store.sweep_o9_config_dir(cfg, frozenset())
    assert _temps(cfg) == []
    assert store.ensure_o9_config_file(cfg, PAYLOAD) == cfg / _name(PAYLOAD)


def test_sweep_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "pid_confirmed_dead_os", lambda pid: pid == 1)
    cfg = _config_dir(tmp_path)
    current = store.ensure_o9_config_file(cfg, PAYLOAD)
    assert current is not None
    (cfg / _name(b"old")).write_bytes(b"old")
    corrupt = cfg / _name(b"corrupt-current")
    corrupt.write_bytes(b"truncated")
    (cfg / ".tmp-1-abc.json").write_bytes(b"t")
    (cfg / "notes.txt").write_bytes(b"keep")
    (cfg / "sub").mkdir()
    linked = cfg / _name(b"link")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _link_dir(linked, elsewhere)
    assert store.sweep_o9_config_dir(cfg, frozenset({current.name, corrupt.name})) is True
    assert sorted(os.listdir(cfg)) == sorted([current.name, "notes.txt", "sub", linked.name])
    assert current.read_bytes() == PAYLOAD


def test_sweep_once_per_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Path] = []
    fail_next = {"c": True}

    def _count(config_dir: Path, keep_names: frozenset[str]) -> bool:
        calls.append(config_dir)
        if config_dir.name == "c" and fail_next["c"]:
            fail_next["c"] = False
            raise OSError("boom")
        if config_dir.name == "d" and fail_next.get("d", True):
            fail_next["d"] = False
            return False  # e.g. listdir failed: latch must stay unset
        return True

    monkeypatch.setattr(store, "_sweep_locked", _count)
    dirs: dict[str, Path] = {}
    for n in ("a", "b", "c", "d"):
        dirs[n] = (tmp_path / n).resolve()
        dirs[n].mkdir()
    store.sweep_o9_config_dir_once(dirs["a"], frozenset())
    store.sweep_o9_config_dir_once(dirs["a"], frozenset())
    assert calls == [dirs["a"]]
    store.sweep_o9_config_dir_once(dirs["b"], frozenset())
    assert calls == [dirs["a"], dirs["b"]]
    with pytest.raises(OSError):
        store.sweep_o9_config_dir_once(dirs["c"], frozenset())
    store.sweep_o9_config_dir_once(dirs["c"], frozenset())
    store.sweep_o9_config_dir_once(dirs["c"], frozenset())
    assert calls == [dirs["a"], dirs["b"], dirs["c"], dirs["c"]]
    store.sweep_o9_config_dir_once(dirs["d"], frozenset())
    store.sweep_o9_config_dir_once(dirs["d"], frozenset())
    store.sweep_o9_config_dir_once(dirs["d"], frozenset())
    assert calls[-2:] == [dirs["d"], dirs["d"]]


def test_sweep_keeps_temps_unless_writer_confirmed_dead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    live = cfg / ".tmp-4242-aa.json"
    dead = cfg / ".tmp-4343-bb.json"
    unknown = cfg / ".tmp-4444-dd.json"
    own = cfg / f".tmp-{os.getpid()}-cc.json"
    huge = cfg / (".tmp-" + "9" * 40 + "-ee.json")
    for p in (live, dead, unknown, own, huge):
        p.write_bytes(b"t")

    def _dead(pid: int) -> bool:
        if pid == 4444:
            raise OSError("query failed")
        return pid == 4343

    monkeypatch.setattr(store, "pid_confirmed_dead_os", _dead)
    assert store.sweep_o9_config_dir(cfg, frozenset()) is True
    assert sorted(os.listdir(cfg)) == sorted([live.name, unknown.name, own.name, huge.name])
    assert store.sweep_o9_config_dir(tmp_path / "missing", frozenset()) is False


def test_pid_confirmed_dead_os_is_conservative() -> None:
    from superbrain.adapters.os.host_probe import pid_confirmed_dead_os

    assert pid_confirmed_dead_os(os.getpid()) is False
    assert pid_confirmed_dead_os(0) is False
    assert pid_confirmed_dead_os(-5) is False
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    assert proc.wait(timeout=60) == 0
    assert pid_confirmed_dead_os(proc.pid) is True


def test_sweep_keeps_kept_digest_it_cannot_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    current = store.ensure_o9_config_file(cfg, PAYLOAD)
    corrupt = cfg / _name(b"x")
    corrupt.write_bytes(b"y")
    real = resolve_pinned_file_and_bytes

    def _flaky(path: Path, **kw: object) -> tuple[Path, bytes]:
        raise PermissionError(32, "sharing violation")

    monkeypatch.setattr(store, "resolve_pinned_file_and_bytes", _flaky)
    assert current is not None
    keep = frozenset({current.name, corrupt.name})
    assert store.sweep_o9_config_dir(cfg, keep) is False  # inconclusive: kept, sweep reports failure
    assert sorted(os.listdir(cfg)) == sorted([current.name, corrupt.name])
    monkeypatch.setattr(store, "resolve_pinned_file_and_bytes", real)
    assert store.sweep_o9_config_dir(cfg, keep) is True  # positive twin: confirmed mismatch removed
    assert sorted(os.listdir(cfg)) == [current.name]


def test_oversize_files_are_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    monkeypatch.setattr(store, "_MAX_TEXT_FILE_BYTES", 64)
    at_limit = b"a" * 64
    assert store.ensure_o9_config_file(cfg, at_limit) == cfg / _name(at_limit)
    assert store.ensure_o9_config_file(cfg, b"a" * 65) is None
    big_payload = b"b" * 64
    big = cfg / _name(big_payload)
    big.write_bytes(b"b" * 200_000)  # named like an in-limit payload, far over the limit
    calls: list[object] = []
    real = resolve_pinned_file_and_bytes

    def _spy(path: Path, **kw: object) -> tuple[Path, bytes]:
        calls.append(kw.get("max_bytes"))
        return real(path, error_msg="spy", max_bytes=kw.get("max_bytes"))  # type: ignore[arg-type]

    monkeypatch.setattr(store, "resolve_pinned_file_and_bytes", _spy)
    assert store.verify_o9_config_file(big, big_payload) is False
    assert calls == [64]
    assert store.sweep_o9_config_dir(cfg, frozenset({big.name, _name(at_limit)})) is True
    assert sorted(os.listdir(cfg)) == [_name(at_limit)]


def test_resolve_pinned_file_and_bytes_honours_max_bytes(tmp_path: Path) -> None:
    from superbrain.core.errors import BrainError

    f = (tmp_path / "f.json").resolve()
    f.write_bytes(b"x" * 100)
    assert resolve_pinned_file_and_bytes(f, error_msg="e", max_bytes=100)[1] == b"x" * 100
    with pytest.raises(BrainError):
        resolve_pinned_file_and_bytes(f, error_msg="e", max_bytes=99)


def test_retry_sweep_keeps_every_digest_this_process_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    a, b = b'{"env":{"K":"a"}}', b'{"env":{"K":"b"}}'
    fails = {"n": 1}
    real = store._sweep_locked

    def _first_fails(config_dir: Path, keep_names: frozenset[str]) -> bool:
        done = real(config_dir, keep_names)
        if fails["n"]:
            fails["n"] -= 1
            return False
        return done

    monkeypatch.setattr(store, "_sweep_locked", _first_fails)
    store.sweep_o9_config_dir_once(cfg, frozenset({_name(a)}))  # fails: latch stays unset
    assert store.ensure_o9_config_file(cfg, a) is not None
    store.sweep_o9_config_dir_once(cfg, frozenset({_name(b)}))  # retry with another payload must keep a
    assert (cfg / _name(a)).read_bytes() == a


def test_payload_change_in_same_process_keeps_old_file(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    a, b = b'{"env":{"K":"a"}}', b'{"env":{"K":"b"}}'
    store.sweep_o9_config_dir_once(cfg, frozenset({_name(a)}))
    assert store.ensure_o9_config_file(cfg, a) is not None
    store.sweep_o9_config_dir_once(cfg, frozenset({_name(b)}))
    assert store.ensure_o9_config_file(cfg, b) is not None
    assert sorted(os.listdir(cfg)) == sorted([_name(a), _name(b)])


def test_out_of_range_writer_pid_is_kept_by_the_real_helper(tmp_path: Path) -> None:
    from superbrain.adapters.os.host_probe import pid_confirmed_dead_os

    for pid in (2**31, 2**32, 2**32 + os.getpid(), 10**40):
        assert pid_confirmed_dead_os(pid) is False
    cfg = _config_dir(tmp_path)
    current = store.ensure_o9_config_file(cfg, PAYLOAD)
    assert current is not None
    odd = [cfg / f".tmp-{pid}-ee.json" for pid in ("9" * 40, str(2**32 + os.getpid()), "0")]
    for p in odd:
        p.write_bytes(b"t")
    assert store.sweep_o9_config_dir(cfg, frozenset({current.name})) is True  # completes, nothing raised
    assert sorted(os.listdir(cfg)) == sorted([current.name, *(p.name for p in odd)])


def test_metadata_failure_keeps_file_and_leaves_latch_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    corrupt = cfg / _name(PAYLOAD)
    corrupt.write_bytes(b"truncated by power loss")
    real_lstat = os.lstat

    def _denied(path: object, *a: object, **kw: object) -> os.stat_result:
        if Path(str(path)).name == corrupt.name:
            raise PermissionError(13, "denied")
        return real_lstat(path, *a, **kw)  # type: ignore[arg-type]

    keep = frozenset({corrupt.name})
    monkeypatch.setattr(os, "lstat", _denied)
    store.sweep_o9_config_dir_once(cfg, keep)
    monkeypatch.undo()
    assert corrupt.read_bytes() == b"truncated by power loss"  # inconclusive: kept
    assert store.ensure_o9_config_file(cfg, PAYLOAD) is None  # still corrupt: fail closed
    store.sweep_o9_config_dir_once(cfg, keep)  # latch was left unset, so this retries and repairs
    assert store.ensure_o9_config_file(cfg, PAYLOAD) == corrupt
    assert corrupt.read_bytes() == PAYLOAD


class _CountingLock:
    """A lock that reports how many threads are waiting to enter it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cv = threading.Condition()
        self.waiting = 0

    def __enter__(self) -> _CountingLock:
        with self._cv:
            self.waiting += 1
            self._cv.notify_all()
        self._lock.acquire()
        with self._cv:
            self.waiting -= 1
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()

    def wait_for_waiters(self, n: int, timeout: float) -> bool:
        with self._cv:
            return self._cv.wait_for(lambda: self.waiting >= n, timeout)


def test_every_public_store_entry_point_waits_for_a_publish(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    target = cfg / _name(PAYLOAD)
    lock = _CountingLock()
    monkeypatch.setattr(store, "_STORE_LOCK", lock)
    real_link = os.link
    results: dict[str, object] = {}
    errors: dict[str, BaseException] = {}
    workers: list[threading.Thread] = []
    calls: dict[str, Callable[[], object]] = {
        "ensure": lambda: store.ensure_o9_config_file(cfg, PAYLOAD),
        "verify": lambda: store.verify_o9_config_file(target, PAYLOAD),
        "sweep": lambda: store.sweep_o9_config_dir(cfg, frozenset({target.name})),
        "sweep_once": lambda: store.sweep_o9_config_dir_once(cfg, frozenset({target.name})),
    }

    def _run(name: str) -> None:
        try:
            results[name] = calls[name]()
        except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
            errors[name] = exc

    def _link_then_race(src: object, dst: object, *a: object, **kw: object) -> None:
        real_link(src, dst, *a, **kw)  # type: ignore[arg-type]
        for name in calls:
            t = threading.Thread(target=_run, args=(name,))
            workers.append(t)
            t.start()
        results["all_waiting"] = lock.wait_for_waiters(len(calls), 30)  # each reached the lock and is excluded
        results["none_done"] = not any(n in results for n in calls)

    monkeypatch.setattr(os, "link", _link_then_race)
    assert store.ensure_o9_config_file(cfg, PAYLOAD) == target
    for t in workers:
        t.join(30)
    assert [t.is_alive() for t in workers] == [False] * len(calls)
    assert errors == {}
    assert results["all_waiting"] is True and results["none_done"] is True
    assert results["ensure"] == target
    assert results["verify"] is True
    assert results["sweep"] is True
    assert results["sweep_once"] is None
    assert target.read_bytes() == PAYLOAD
    assert _temps(cfg) == []


def test_direct_sweep_keeps_digests_this_process_requested(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    a, b = b'{"env":{"K":"a"}}', b'{"env":{"K":"b"}}'
    store.sweep_o9_config_dir_once(cfg, frozenset({_name(a)}))
    assert store.ensure_o9_config_file(cfg, a) is not None
    assert store.sweep_o9_config_dir(cfg, frozenset({_name(b)})) is True  # disjoint keep set
    assert (cfg / _name(a)).read_bytes() == a


def test_direct_ensure_protects_the_digest_it_returns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    fresh, reused, lost = b'{"env":{"K":"fresh"}}', b'{"env":{"K":"reused"}}', b'{"env":{"K":"lost"}}'
    unused = cfg / _name(b"never requested")
    unused.write_bytes(b"never requested")  # positive control: an unrelated digest is still removed
    (cfg / _name(reused)).write_bytes(reused)  # valid file left by an earlier process
    assert store.ensure_o9_config_file(cfg, fresh) == cfg / _name(fresh)  # publishes
    assert store.ensure_o9_config_file(cfg, reused) == cfg / _name(reused)  # verifies and reuses
    real_link = os.link

    def _lose_race(src: object, dst: object, *a: object, **kw: object) -> None:
        Path(str(dst)).write_bytes(lost)  # another writer publishes the same bytes first
        real_link(src, dst, *a, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "link", _lose_race)
    assert store.ensure_o9_config_file(cfg, lost) == cfg / _name(lost)  # losing publisher verifies the winner
    monkeypatch.undo()
    other = frozenset({_name(b"something else")})
    assert store.sweep_o9_config_dir(cfg, other) is True
    store.sweep_o9_config_dir_once(cfg, other)
    assert sorted(os.listdir(cfg)) == sorted(_name(p) for p in (fresh, reused, lost))


def _aliases(tmp_path: Path, cfg: Path) -> list[Path]:
    """Other spellings of ``cfg``: a junction/symlink, plus the extended-length form on Windows."""
    link = tmp_path / "cfg_alias"
    _link_dir(link, cfg)
    out = [link]
    if sys.platform == "win32":
        out.append(Path("\\\\?\\" + str(cfg)))
    return out


def test_directory_aliases_share_protection_and_latch(tmp_path: Path) -> None:
    cfg = _config_dir(tmp_path)
    for i, alias in enumerate(_aliases(tmp_path, cfg)):
        assert alias.samefile(cfg)
        payload = b'{"env":{"K":"%d"}}' % i
        control = cfg / _name(b"unrequested %d" % i)
        control.write_bytes(b"unrequested %d" % i)
        assert store.ensure_o9_config_file(cfg, payload) == cfg / _name(payload)
        swept = store.sweep_o9_config_dir(alias, frozenset({_name(b"other")}))
        # Through a junction/symlink the pinned reader refuses to read the kept digest: inconclusive, so it is kept
        # and the sweep reports failure (retry later); the extended-length spelling is a plain path and succeeds.
        assert swept is (alias.name != "cfg_alias")
        assert (cfg / _name(payload)).read_bytes() == payload  # protected through the alias
        assert not control.exists()  # positive control: unrequested digest removed
    other = (tmp_path / "other_cfg").resolve()
    other.mkdir()
    assert store._dir_identity(other) != store._dir_identity(cfg)  # distinct directories keep separate state


def test_ensure_through_alias_and_once_sweep_both_directions(tmp_path: Path) -> None:
    for kind in ("link", "extended") if sys.platform == "win32" else ("link",):
        base = tmp_path / kind
        base.mkdir()
        cfg = _config_dir(base)
        alias = _aliases(base, cfg)[0 if kind == "link" else 1]  # each case gets its own unswept directory
        linked = kind == "link"
        if linked:
            assert store.ensure_o9_config_file(alias, PAYLOAD) is None  # pinned reader refuses a linked parent
            assert store.ensure_o9_config_file(cfg, PAYLOAD) is not None
        else:
            assert store.ensure_o9_config_file(alias, PAYLOAD) is not None  # extended-length: plain path
        store.sweep_o9_config_dir_once(alias if linked else cfg, frozenset({_name(b"other")}))
        assert (cfg / _name(PAYLOAD)).read_bytes() == PAYLOAD


def test_once_sweep_latch_is_shared_by_every_spelling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    store.sweep_o9_config_dir_once(cfg, frozenset())  # consumes the latch for this physical directory
    late = cfg / _name(b"late stale")
    late.write_bytes(b"late stale")
    for alias in _aliases(tmp_path, cfg):
        store.sweep_o9_config_dir_once(alias, frozenset())
        assert late.exists()  # latch shared: no second sweep through another spelling
    (tmp_path / "second").mkdir()
    fresh = _config_dir(tmp_path / "second")
    stale = fresh / _name(b"stale")
    stale.write_bytes(b"stale")
    monkeypatch.setattr(store, "_dir_identity", lambda d: None)
    store.sweep_o9_config_dir_once(fresh, frozenset())  # unknown identity: no sweep, latch untouched
    assert stale.exists()
    monkeypatch.undo()
    store.sweep_o9_config_dir_once(fresh, frozenset())  # identity restored: the sweep runs now
    assert not stale.exists()


def test_unknown_directory_identity_deletes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _config_dir(tmp_path)
    stale = cfg / _name(b"stale")
    stale.write_bytes(b"stale")
    monkeypatch.setattr(store, "_dir_identity", lambda d: None)
    assert store.sweep_o9_config_dir(cfg, frozenset()) is False
    store.sweep_o9_config_dir_once(cfg, frozenset())
    assert store.ensure_o9_config_file(cfg, PAYLOAD) is None  # cannot protect what it would return
    assert stale.exists()
