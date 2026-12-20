"""Complete, fresh bytecode caches before ``scripts/probe_o9_hosts.py`` takes its import snapshot.

The probe records every cache of every tracked source at import and treats a cache that later appears or changes as
tampering. Inside a test session other code (in-process imports, subprocesses including ``python -I``, parallel gate
shards) would write missing or stale caches after that snapshot. Writing every cache any such interpreter could write,
in a form Python accepts without rewriting, leaves nothing for them to write.
"""

import importlib.util
import py_compile
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_LOCK_WAIT_S = 120.0


def tracked_sources(root: Path = ROOT) -> list[Path]:
    """The sources whose caches the probe snapshots: every ``src/superbrain`` module and the probe itself."""
    return [*sorted((root / "src" / "superbrain").rglob("*.py")), root / "scripts" / "probe_o9_hosts.py"]


def cache_targets(src: Path) -> list[tuple[Path, int]]:
    """Caches a later interpreter may write for ``src``: local and redirected, default and current optimization.

    ``python -I`` / ``-E`` children ignore ``PYTHONPYCACHEPREFIX`` and ``PYTHONOPTIMIZE``, so the local default-level
    cache is always included.
    """
    targets: list[tuple[Path, int]] = []
    for opt in sorted({0, sys.flags.optimize}):
        suffix = f".opt-{opt}" if opt else ""
        local = src.parent / "__pycache__" / f"{src.stem}.{sys.implementation.cache_tag}{suffix}.pyc"
        redirected = Path(importlib.util.cache_from_source(str(src), optimization=opt or ""))
        for path in dict.fromkeys((local, redirected)):
            targets.append((path, opt))
    return targets


def is_fresh(src: Path, pyc: Path) -> bool:
    """True when ``pyc`` is a timestamp cache the importer accepts for ``src`` as is (magic, flags, mtime, size)."""
    try:
        header = pyc.read_bytes()[:16]
        st = src.stat()
    except OSError:
        return False
    return (
        len(header) == 16
        and header[:4] == importlib.util.MAGIC_NUMBER
        and header[4:8] == b"\0\0\0\0"
        and int.from_bytes(header[8:12], "little") == int(st.st_mtime) & 0xFFFFFFFF
        and int.from_bytes(header[12:16], "little") == st.st_size & 0xFFFFFFFF
    )


def precompile_tracked_sources(root: Path = ROOT) -> None:
    """Write every missing or stale target under a per-tree lock; fresh caches are never rewritten."""
    lock_dir = root / "src" / "superbrain" / "__pycache__"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with open(lock_dir / ".precompile.lock", "a+b") as lock:  # ignored dir: per tree, independent of TEMP
        lock.seek(0)
        deadline = time.monotonic() + _LOCK_WAIT_S
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"bytecode precompile lock not acquired within {_LOCK_WAIT_S:.0f} s") from None
                time.sleep(0.05)
        for src in tracked_sources(root):
            for pyc, opt in cache_targets(src):
                if not is_fresh(src, pyc):
                    py_compile.compile(
                        str(src),
                        cfile=str(pyc),
                        doraise=True,
                        optimize=opt,
                        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
                    )
