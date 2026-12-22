"""Shared pytest fixtures."""

import os
import shutil
import sys
import uuid
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.pyc_precompile import precompile_tracked_sources

# Before any test, plugin or subprocess can write a cache the probe's import snapshot would later call tampering.
precompile_tracked_sources()

pytest_plugins = ["tests.support.inc2_fixture"]

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".github" / "diag"))
pytest_plugins.append("stall_trace")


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
