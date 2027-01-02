"""Starts ``brain serve`` in the background: no window to close by mistake, and nothing of its parent kept."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from superbrain.core.errors import BrainError, ErrorCode

__all__ = ["background_env", "launch_serve_hidden"]

_CREATE_NEW_PROCESS_GROUP = 0x0000_0200
_CREATE_BREAKAWAY_FROM_JOB = 0x0100_0000
_CREATE_NO_WINDOW = 0x0800_0000

# What the brain and the host tools it probes need. A coding tool's own environment can hold its API keys.
_KEPT = frozenset(
    {
        "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "OS", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "COMPUTERNAME", "USERDOMAIN",
        "USERNAME", "USER", "LOGNAME", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
        "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
    }
)


def background_env(source: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in source.items() if name.upper() in _KEPT}


def launch_serve_hidden(config_path: Path) -> subprocess.Popen[bytes]:
    """Start the brain of ``config_path`` so that it outlives this process, the tool that started it and its window.

    It gets a console that is never shown instead of none at all: the programs it runs would otherwise each open a
    visible one. Its working folder is the brain's own, because Windows cannot delete a folder a process works in.
    """
    command = [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config", str(config_path)]
    # A tool may end every process of its job when it closes. Codex does, and lets nothing leave: a brain it opened
    # closes with it, and the next call of any tool opens the brain again.
    breakaway = (_CREATE_BREAKAWAY_FROM_JOB, 0) if sys.platform == "win32" else (0,)
    for attempt, leave_job in enumerate(breakaway):
        flags = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP | leave_job if sys.platform == "win32" else 0
        try:
            return subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, cwd=config_path.parent, env=background_env(os.environ), creationflags=flags,
                start_new_session=sys.platform != "win32",
            )
        except PermissionError as err:
            if attempt + 1 == len(breakaway):
                raise BrainError(ErrorCode.IO_ERROR, "I/O error") from err
        except OSError as err:
            raise BrainError(ErrorCode.IO_ERROR, "I/O error") from err
    raise AssertionError("unreachable")
