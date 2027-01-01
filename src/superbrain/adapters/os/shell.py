"""One command as the string a host gives to the shell of this machine."""

from __future__ import annotations

import shlex
import subprocess
import sys
from collections.abc import Sequence

__all__ = ["shell_command"]


def shell_command(program: str, args: Sequence[str]) -> str:
    """``program`` with ``args`` for ``cmd /s /c`` on Windows and a POSIX shell elsewhere.

    On Windows the program is always quoted, so that a character like ``&`` in its path does not end the command.
    """
    if sys.platform == "win32":
        return f'"{program}" {subprocess.list2cmdline(list(args))}'
    return shlex.join([program, *args])
