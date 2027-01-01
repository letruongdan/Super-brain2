"""One command as the string a host gives to the shell of this machine."""

from __future__ import annotations

import shlex
import sys
from collections.abc import Sequence

__all__ = ["shell_command"]


def shell_command(program: str, args: Sequence[str]) -> str:
    """``program`` with ``args`` for ``cmd /s /c`` on Windows and a POSIX shell elsewhere.

    On Windows every word is quoted, so that a character like ``&`` in a path does not end the command. No path there
    holds a quote or ends with a backslash here; ``%NAME%`` is still replaced by ``cmd``, which has no escape for it.
    """
    if sys.platform == "win32":
        return " ".join(f'"{word}"' for word in (program, *args))
    return shlex.join([program, *args])
