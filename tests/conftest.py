"""Shared pytest fixtures."""

import compileall
import hashlib
import os
import shutil
import sys
import tempfile
import uuid
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest


def _precompile_tracked_sources() -> None:
    """Write fresh default-level pycs before any test imports ``scripts/probe_o9_hosts.py``.

    The probe snapshots every ``src/superbrain`` cache at import and treats a cache that later appears or changes as
    tampering, so no import later in the session (here, in a subprocess, or in a parallel shard) may write one.
    """
    root = Path(__file__).resolve().parents[1]
    key = hashlib.sha256(str(root).encode()).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"superbrain-precompile-{key}.lock"
    with open(lock_path, "a+b") as lock:  # serialize concurrent sessions on one tree: marshal output may differ
        if sys.platform == "win32":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        ok = compileall.compile_dir(root / "src" / "superbrain", quiet=1)
        ok = compileall.compile_file(root / "scripts" / "probe_o9_hosts.py", quiet=1) and ok
    if not ok:
        raise RuntimeError("could not precompile tracked sources")


_precompile_tracked_sources()

pytest_plugins = ["tests.support.inc2_fixture"]


@pytest.fixture
def trusted_tmp(tmp_path: Path) -> Iterator[Path]:
    """A directory whose whole ancestor chain passes ``check_ancestors``.

    POSIX: ``tmp_path``. Windows: a protected directory under ``%LOCALAPPDATA%``, because the system temp
    directory may carry ACEs for other accounts.
    """
    if sys.platform == "win32":
        from superbrain.adapters.os.permissions import WindowsPermissionGuard

        root = Path(os.environ["LOCALAPPDATA"]) / "superbrain-tests" / str(uuid.uuid4())
        root.mkdir(parents=True)
        WindowsPermissionGuard().secure_directory(root)
        try:
            yield root
        finally:
            try:
                shutil.rmtree(root)
            except OSError as err:
                warnings.warn(f"could not remove test directory {root}: {err}", stacklevel=1)
    else:
        yield tmp_path


@pytest.fixture(autouse=True)
def _cleanup_sp4_promotion_stores() -> Iterator[None]:
    """Close per-test SP4 promotion stores/FDs immediately after each test instead of leaking until exit."""
    yield
    mod = sys.modules.get("tests.support.sp4_promotion_fixtures")
    if mod is not None:
        cleanup = getattr(mod, "cleanup_runtime_promotion_stores", None)
        if callable(cleanup):
            cleanup()
