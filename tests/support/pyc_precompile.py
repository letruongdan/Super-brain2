"""Complete, fresh bytecode caches before ``scripts/probe_o9_hosts.py`` takes its import snapshot.

The probe records every cache of every tracked source at import and treats a cache that later appears or changes as
tampering. Inside a test session other code (in-process imports, subprocesses including ``python -I``, parallel gate
shards) would write missing or stale caches after that snapshot. Writing every cache such an interpreter could write,
in a form the importer loads without rewriting, leaves nothing for them to write.

Test sessions run at optimization level 0 (pytest under ``-O`` strips every ``assert``), so the only caches a
cooperating interpreter writes are level-0 caches; an optimized session is refused before it writes anything.
"""

import importlib.util
import marshal
import py_compile
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE_MODULE = "scripts.probe_o9_hosts"
_LOCK_WAIT_S = 120.0


def tracked_sources(root: Path = ROOT) -> list[Path]:
    """The sources whose caches the probe snapshots: every ``src/superbrain`` module and the probe itself."""
    return [*sorted((root / "src" / "superbrain").rglob("*.py")), root / "scripts" / "probe_o9_hosts.py"]


def cache_targets(src: Path) -> list[Path]:
    """Level-0 caches a later interpreter may write for ``src``: the local one (``python -I``/``-E`` children ignore
    ``PYTHONPYCACHEPREFIX``) and the one ``cache_from_source`` names (which follows the prefix)."""
    local = src.parent / "__pycache__" / f"{src.stem}.{sys.implementation.cache_tag}.pyc"
    return list(dict.fromkeys((local, Path(importlib.util.cache_from_source(str(src), optimization="")))))


def is_fresh(src: Path, pyc: Path) -> bool:
    """True when ``pyc`` is a timestamp cache the importer loads for ``src`` as is: magic, flags 0, source mtime and
    size, and a body that unmarshals to exactly one code object. Stricter than the importer (flags must be 0), so a
    cache it rejects is merely rewritten before any snapshot."""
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
    try:
        return isinstance(marshal.loads(data[16:]), types.CodeType)
    except (EOFError, ValueError, TypeError):
        return False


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
        except OSError:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"bytecode precompile lock not acquired within {_LOCK_WAIT_S:.0f} s") from None
            time.sleep(0.05)


def precompile_tracked_sources(root: Path = ROOT, *, voids_live_probe_snapshot: bool = False) -> None:
    """Write every missing or stale level-0 target under a per-tree lock; fresh caches are never rewritten.

    Refuses to write while a probe loaded from ``root`` is imported, since that would void its snapshot, unless the
    caller says it will re-capture the snapshot (``voids_live_probe_snapshot``).
    """
    if sys.flags.optimize:
        raise RuntimeError("test sessions must run at optimization level 0 (unset PYTHONOPTIMIZE, drop -O)")
    lock_dir = root / "src" / "superbrain" / "__pycache__"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with open(lock_dir / ".precompile.lock", "a+b") as lock:  # ignored dir: per tree, independent of TEMP
        lock.seek(0)
        _acquire(lock.fileno())
        stale = [(src, pyc) for src in tracked_sources(root) for pyc in cache_targets(src) if not is_fresh(src, pyc)]
        probe_file = getattr(sys.modules.get(PROBE_MODULE), "__file__", None)
        if stale and isinstance(probe_file, str) and not voids_live_probe_snapshot:
            if Path(probe_file).resolve().is_relative_to(root.resolve()):
                raise RuntimeError(f"{PROBE_MODULE} was imported before its caches were complete; its snapshot is void")
        for src, pyc in stale:
            py_compile.compile(
                str(src), cfile=str(pyc), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
            )
