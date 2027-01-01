"""One command as the string a host gives to the shell of this machine."""

from __future__ import annotations

import shlex
import sys
from collections.abc import Sequence

__all__ = ["shell_command"]


def shell_command(program: str, args: Sequence[str]) -> str:
    """``program`` with ``args`` for ``cmd /s /c`` on Windows and a POSIX shell elsewhere.

    On Windows every word is quoted, so that a character like ``&`` in a path does not end the command. A
    backslash at the end is doubled, or the program would read it as part of the closing quote. No path there holds a
    quote; ``%NAME%`` is still replaced by ``cmd``, which has no escape for it.
    """
    if sys.platform == "win32":
        ends = (len(word) - len(word.rstrip("\\")) for word in (program, *args))
        return " ".join(f'"{word}{chr(92) * end}"' for word, end in zip((program, *args), ends, strict=True))
    return shlex.join([program, *args])
