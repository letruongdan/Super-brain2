"""Starting the brain for the owner: what they agreed to, and the part of a coding tool's session that acts on it.

``autostart.json`` lies beside ``daemon.json``. Without it nobody was asked, and nothing starts by itself.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.adapters.os.brain_process import launch_serve_hidden
from superbrain.adapters.os.daemon_config import read_owner_json_object, replace_owner_file
from superbrain.composition.client_entry import read_status
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue

if TYPE_CHECKING:
    from superbrain.core.kernel import CallResult
    from superbrain.mcp.stdio import ToolCaller
    from superbrain.ports.os import OsAdapters

__all__ = [
    "AutostartSettings",
    "BrainKeeper",
    "ask_autostart",
    "is_answering",
    "read_autostart",
    "wait_until_answering",
    "write_autostart",
]

AUTOSTART_NAME = "autostart.json"
START_WAIT_S = 15.0
"""How long a tool call waits for a brain that is starting."""
_RETRY_AFTER_S = 60.0
_POLL_S = 0.2
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AutostartSettings:
    enabled: bool
    """The owner agreed that a coding tool may start the brain."""
    stopped: bool = False
    """``brain stop`` holds it closed, for an update say, until ``brain start``."""


def read_autostart(config_dir: Path, os_: OsAdapters) -> AutostartSettings | None:
    """What the owner chose, ``None`` if nobody asked them yet."""
    path = config_dir / AUTOSTART_NAME
    if not os.path.lexists(path):
        return None
    raw = read_owner_json_object(path, os_)
    enabled, stopped = raw.get("enabled"), raw.get("stopped")
    if set(raw) != {"version", "enabled", "stopped"} or raw["version"] != 1 or isinstance(raw["version"], bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not isinstance(enabled, bool) or not isinstance(stopped, bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return AutostartSettings(enabled=enabled, stopped=stopped)


def write_autostart(config_dir: Path, settings: AutostartSettings, os_: OsAdapters) -> None:
    payload: dict[str, JsonValue] = {"version": 1, "enabled": settings.enabled, "stopped": settings.stopped}
    replace_owner_file(config_dir / AUTOSTART_NAME, canonical_json(payload), os_)


def ask_autostart() -> bool | None:
    """Ask at the terminal, ``None`` if nobody is there to answer. Only a typed yes is a yes."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return None
    sys.stderr.write(
        "Start the brain by itself when a connected coding tool opens?\n"
        "It runs in the background without a window, so nobody closes it by mistake, and stays open until\n"
        "`brain stop` or until this computer is turned off. `brain autostart off` takes this back. [y/N] "
    )
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def is_answering(profile_path: Path, os_: OsAdapters) -> bool:
    return read_status(profile_path, os_).get("ok") is True


def wait_until_answering(
    profile_path: Path, os_: OsAdapters, wait_s: float, *, give_up: Callable[[], bool] = lambda: False
) -> bool:
    deadline = time.monotonic() + wait_s
    while not is_answering(profile_path, os_):
        if give_up() or time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_S)
    return True


class BrainKeeper:
    """Opens the brain when a coding tool starts, and again when a call finds it closed.

    Two sessions may both start one: the writer lock lets a single brain in, and the other process ends by itself.
    """

    def __init__(
        self, profile_path: Path, os_: OsAdapters, *,
        launch: Callable[[Path], subprocess.Popen[bytes]] = launch_serve_hidden, wait_s: float = START_WAIT_S,
    ) -> None:
        # ``brain init`` writes the daemon's configuration into the folder of the profiles
        self._profile, self._config, self._os = profile_path, profile_path.parent / "daemon.json", os_
        self._launch, self._wait_s = launch, wait_s
        self._lock = threading.Lock()
        self._started: subprocess.Popen[bytes] | None = None
        self._not_before = 0.0

    def start(self) -> None:
        """Look once, off the thread that answers the tool."""
        try:
            threading.Thread(target=self.ensure, name="superbrain-keeper", daemon=True).start()
        except RuntimeError:  # no thread to be had: the first call opens the brain instead
            log_failure("brain_autostart", level=logging.WARNING)

    def ensure(self) -> bool:
        """Whether the brain answers now, after starting it if the owner agreed to that. Never raises."""
        try:
            with self._lock:
                return self._ensure()
        except Exception:  # noqa: BLE001 - the tool gets the answer it would have had without this
            log_failure("brain_autostart", level=logging.WARNING)
            return False

    def _ensure(self) -> bool:
        settings = read_autostart(self._profile.parent, self._os)
        if settings is None or not settings.enabled or settings.stopped:
            return False
        if is_answering(self._profile, self._os):
            return True
        if time.monotonic() < self._not_before:
            return False
        if self._started is None or self._started.poll() is not None:
            self._started = self._launch(self._config)
        if wait_until_answering(self._profile, self._os, self._wait_s):
            return True
        self._not_before = time.monotonic() + _RETRY_AFTER_S
        _LOGGER.warning("the brain did not open in time; `brain start` says why")
        return False

    def wrap(self, caller: ToolCaller) -> ToolCaller:
        """Ask again after opening the brain. ``daemon_unavailable`` means that the first request did not run."""

        def call(tool: str, arguments: dict[str, JsonValue]) -> CallResult:
            result = caller(tool, arguments)
            error = result.get("error")
            closed = isinstance(error, dict) and error.get("code") == ErrorCode.DAEMON_UNAVAILABLE.value
            return caller(tool, arguments) if closed and self.ensure() else result

        return call
