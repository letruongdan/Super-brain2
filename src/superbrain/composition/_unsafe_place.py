"""Tell the owner, on their own terminal, which folder the brain refuses and why."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.os import OsAdapters

__all__ = ["explain_unsafe_places"]

_ADVICE = "These must be yours alone. How to choose a folder or lock it: docs/runbooks/install.md, sections 1 and 3."


def explain_unsafe_places(error: BrainError, paths: tuple[Path, ...], os_: OsAdapters) -> None:
    """After ``insecure_permissions``: name each folder or file of the brain that other accounts can change."""
    if error.code is not ErrorCode.INSECURE_PERMISSIONS or not sys.stderr.isatty():
        return  # scripts read stderr as exactly one code, see print_failure_detail
    found: dict[Path, str] = {}
    for path in paths:
        with contextlib.suppress(BrainError, OSError):
            problems = os_.permissions.check_ancestors(path)
            if path.exists():
                problems += os_.permissions.object_problems(path)
            for problem in problems:
                found.setdefault(problem.path, problem.reason)
    if found:
        lines = [f"{path}: other accounts can read or change it ({reason})" for path, reason in found.items()]
        with contextlib.suppress(OSError):
            sys.stderr.write("\n".join([*lines, _ADVICE, ""]))
            sys.stderr.flush()
