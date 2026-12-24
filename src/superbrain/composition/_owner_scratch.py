"""Where an offline owner command keeps its scratch files: beside the store, never in the shared default folder.

The default on Windows is ``%LOCALAPPDATA%``, which packaged apps may be allowed to write to. The folder that holds
the store has to pass the same permission check for the store itself, so it is always good enough.
"""

from __future__ import annotations

import contextlib
import dataclasses
import shutil
from collections.abc import Iterator
from pathlib import Path

from superbrain.core.ids import new_id
from superbrain.ports.os import OsAdapters

__all__ = ["scratch_beside_store", "with_scratch_beside_store"]


def with_scratch_beside_store(os_: OsAdapters, data_root: Path) -> tuple[OsAdapters, Path]:
    """``os_`` with a scratch base of its own beside ``data_root``; the caller removes that folder when done."""
    scratch_base = data_root.parent / f".{data_root.name}.admit-{new_id()}"
    traits = dataclasses.replace(os_.traits, default_scratch_base=scratch_base)
    return dataclasses.replace(os_, traits=traits), scratch_base


@contextlib.contextmanager
def scratch_beside_store(os_: OsAdapters, data_root: Path) -> Iterator[OsAdapters]:
    adapters, scratch_base = with_scratch_beside_store(os_, data_root)
    try:
        yield adapters
    finally:
        shutil.rmtree(scratch_base, ignore_errors=True)
