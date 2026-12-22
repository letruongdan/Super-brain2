"""Complete, fresh bytecode caches before ``scripts/probe_o9_hosts.py`` takes its import snapshot.

The probe records every cache of every tracked source at import and treats a cache that later appears or changes as
tampering. Inside a test session other code (in-process imports, subprocesses including ``python -I``, parallel gate
shards) would write missing or stale caches after that snapshot. Writing every cache such an interpreter could write,
in a form the importer loads without rewriting, leaves nothing for them to write.

Scope: one run (one pytest invocation, or one gate run with its shards) per tree at a time, at optimization level 0
(pytest under ``-O`` strips every ``assert``; an optimized session is refused). Within that scope the only caches an
interpreter writes are level-0 caches, so those are created; an optimization-level cache that already exists is
rewritten when stale, because the probe validates every existing candidate. Another run started concurrently on the
same tree, like a source edited mid-run, is outside the scope.
"""

import errno
import importlib.util
import io
import marshal
import py_compile
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE_MODULE = "scripts.probe_o9_hosts"
_LOCK_WAIT_S = 120.0
_CONTENTION_ERRNOS = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}


def tracked_sources(root: Path = ROOT) -> list[Path]:
    """The sources whose caches the probe snapshots: every ``src/superbrain`` module and the probe itself."""
    return [*sorted((root / "src" / "superbrain").rglob("*.py")), root / "scripts" / "probe_o9_hosts.py"]


def cache_targets(src: Path) -> list[Path]:
    """Level-0 caches a later interpreter may write for ``src``: the local one (``python -I``/``-E`` children ignore
    ``PYTHONPYCACHEPREFIX``) and the one ``cache_from_source`` names (which follows the prefix)."""
    local = src.parent / "__pycache__" / f"{src.stem}.{sys.implementation.cache_tag}.pyc"
    return list(dict.fromkeys((local, Path(importlib.util.cache_from_source(str(src), optimization="")))))


def existing_optimized_caches(src: Path) -> list[tuple[Path, int]]:
    """Level-1/2 caches for ``src`` that already exist (local or redirected); nothing in scope creates new ones."""
    found: list[tuple[Path, int]] = []
    for opt in (1, 2):
        local = src.parent / "__pycache__" / f"{src.stem}.{sys.implementation.cache_tag}.opt-{opt}.pyc"
        for path in dict.fromkeys((local, Path(importlib.util.cache_from_source(str(src), optimization=opt)))):
            if path.exists():
                found.append((path, opt))
    return found


def is_fresh(src: Path, pyc: Path) -> bool:
    """Conservative importer readiness plus structural payload validity: magic, flags 0, source mtime and size, and a
    body consumed entirely by one code object (the probe's ``bio.tell()`` rule). Stricter than the importer (flags must
    be 0), so a cache it would accept is at worst rewritten once before any snapshot. It does not prove the code equals
    the source: a cache compiled under other settings still fails the probe's own code comparison, by design."""
    try:
        data = pyc.read_bytes()
        st = src.stat()
    except OSError:
        return False
    if not (
        len(data) > 16
        and data[:4] == importlib.util.MAGIC_NUMBER
        and data[4:8] == b"\0\0\0\0"
        and int.from_bytes(data[8:12], "little") == int(st.st_mtime) & 0xFFFFFFFF
        and int.from_bytes(data[12:16], "little") == st.st_size & 0xFFFFFFFF
    ):
        return False
    body = io.BytesIO(data[16:])
    try:
        code = marshal.load(body)
    except (EOFError, ValueError, TypeError):
        return False
    return isinstance(code, types.CodeType) and body.tell() == len(data) - 16


def _acquire(lock_fd: int) -> None:
    deadline = time.monotonic() + _LOCK_WAIT_S
    while True:
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in _CONTENTION_ERRNOS:
                raise  # a permanent locking failure must not consume the deadline
            if time.monotonic() >= deadline:
                raise RuntimeError(f"bytecode precompile lock not acquired within {_LOCK_WAIT_S:.0f} s") from None
            time.sleep(0.05)


def precompile_tracked_sources(root: Path = ROOT, *, voids_live_probe_snapshot: bool = False) -> None:
    """Write every missing or stale level-0 target under a per-tree lock; fresh caches are never rewritten.

    Refuses an optimized session and a relative ``PYTHONPYCACHEPREFIX`` (its cache paths change meaning after a chdir).
    Refuses whenever a probe loaded from ``root`` is already imported: its snapshot predates this preparation and may
    already be void (a cache written in between), whether or not anything is left to write. Only a caller that
    re-captures the snapshot afterwards passes ``voids_live_probe_snapshot``.
    """
    if sys.flags.optimize:
        raise RuntimeError("test sessions must run at optimization level 0 (unset PYTHONOPTIMIZE, drop -O)")
    if sys.pycache_prefix is not None and not Path(sys.pycache_prefix).is_absolute():
        # A relative prefix names another physical cache after any chdir, so a recorded cache path would drift.
        raise RuntimeError("PYTHONPYCACHEPREFIX must be absolute for test sessions")
    probe_file = getattr(sys.modules.get(PROBE_MODULE), "__file__", None)
    if isinstance(probe_file, str) and not voids_live_probe_snapshot:
        if Path(probe_file).resolve().is_relative_to(root.resolve()):
            raise RuntimeError(f"{PROBE_MODULE} was imported before bytecode preparation; its snapshot may be void")
    lock_dir = root / "src" / "superbrain" / "__pycache__"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with open(lock_dir / ".precompile.lock", "a+b") as lock:  # ignored dir: per tree, independent of TEMP
        lock.seek(0)
        _acquire(lock.fileno())
        stale = [
            (src, pyc, opt)
            for src in tracked_sources(root)
            for pyc, opt in [*((t, 0) for t in cache_targets(src)), *existing_optimized_caches(src)]
            if not is_fresh(src, pyc)
        ]
        for src, pyc, opt in stale:
            py_compile.compile(
                str(src),
                cfile=str(pyc),
                doraise=True,
                optimize=opt,
                invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
            )
