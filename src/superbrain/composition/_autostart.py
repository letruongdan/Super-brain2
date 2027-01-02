"""Starting the brain for the owner: what they agreed to, and the part of a coding tool's session that acts on it.

Two files, each with one meaning and never read to write the other:

- ``autostart.json`` beside ``daemon.json``: what the owner answered. Without it nothing starts by itself.
- ``brain.stopped`` in the data root, beside ``writer.lock``: the store is to be closed and stay closed, for an
  update say. Its existence is all it says. An open brain that sees it closes itself, and none opens over it, by
  whichever configuration it was started.
"""

from __future__ import annotations

import hashlib
import logging
import os
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.adapters.os.brain_process import launch_serve_hidden
from superbrain.adapters.os.daemon_config import (
    read_client_ca,
    read_client_endpoint,
    read_client_profile,
    read_daemon_config,
    read_owner_json_object,
    replace_owner_file,
)
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters
from superbrain.storage.errors import os_error
from superbrain.storage.layout import ENDPOINT_NAME

if TYPE_CHECKING:
    from superbrain.core.kernel import CallResult, DaemonConfig
    from superbrain.mcp.stdio import ToolCaller
    from superbrain.storage.runtime import AdmittedWriter

__all__ = [
    "BrainKeeper",
    "admit_unless_held",
    "ask_autostart",
    "config_beside",
    "hold_closed",
    "is_answering",
    "is_held",
    "let_open",
    "read_autostart",
    "wait_until_answering",
    "watch_for_stop",
    "write_autostart",
]

AUTOSTART_NAME = "autostart.json"
HELD_NAME = "brain.stopped"
CA_NAME = "ca.pem"
CONFIG_NAME = "daemon.json"
HELD_MESSAGE = "`brain stop` holds the brain closed. To open it, run `brain start`."
START_WAIT_S = 15.0
"""How long a tool call waits for a brain that is starting."""
_RETRY_AFTER_S = 60.0
_POLL_S = 0.2
_LOOK_FOR_STOP_S = 0.25
_LOGGER = logging.getLogger(__name__)


def _present(path: Path) -> bool:
    """``lexists`` answers no also where it could not look; here only a missing file is a no."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError as err:
        raise os_error(f"cannot look for {path.name}", err) from err
    return True


def read_autostart(config_dir: Path, os_: OsAdapters) -> bool | None:
    """Whether the owner lets a coding tool start the brain, ``None`` if nobody asked them yet."""
    path = config_dir / AUTOSTART_NAME
    if not _present(path):
        return None
    raw = read_owner_json_object(path, os_)
    enabled = raw.get("enabled")
    if set(raw) != {"version", "enabled"} or type(raw["version"]) is not int or raw["version"] != 1:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not isinstance(enabled, bool):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return enabled


def write_autostart(config_dir: Path, enabled: bool, os_: OsAdapters) -> None:
    replace_owner_file(config_dir / AUTOSTART_NAME, canonical_json({"version": 1, "enabled": enabled}), os_)


def hold_closed(data_root: Path, os_: OsAdapters) -> None:
    """Have the brain of ``data_root`` close, and keep it closed until ``let_open``."""
    replace_owner_file(data_root / HELD_NAME, b"`brain stop` made this file. `brain start` removes it.\n", os_)


def let_open(data_root: Path) -> None:
    (data_root / HELD_NAME).unlink(missing_ok=True)


def is_held(data_root: Path) -> bool:
    return _present(data_root / HELD_NAME)


def watch_for_stop(data_root: Path) -> Callable[[], bool]:
    """For the brain that is open: a question it may ask often, which looks at the disk four times a second.

    Where it cannot look, nobody asked it to close, and it looks again soon.
    """
    look_at = 0.0

    def wanted() -> bool:
        nonlocal look_at
        if time.monotonic() < look_at:
            return False
        look_at = time.monotonic() + _LOOK_FOR_STOP_S
        try:
            return is_held(data_root)
        except BrainError:
            return False

    return wanted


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


def config_beside(profile_path: Path, os_: OsAdapters) -> DaemonConfig:
    """The daemon configuration beside a profile, refused unless both name the same brain.

    ``brain init`` writes them into one folder; a profile copied elsewhere must not act on the brain it lies beside.
    """
    profile = read_client_profile(profile_path, os_)
    config = read_daemon_config(profile_path.parent / CONFIG_NAME, os_)
    endpoint = os.path.normcase(config.data_root / ENDPOINT_NAME)
    if profile.expected_store_id != config.expected_store_id or os.path.normcase(profile.endpoint_path) != endpoint:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")
    return config


def admit_unless_held(config: DaemonConfig, os_: OsAdapters) -> AdmittedWriter:
    """Take the store for serving, unless ``brain stop`` holds it closed.

    It looks right after taking the writer lock and before writing anything. ``brain stop`` holds first and then
    waits for the lock, so either this brain sees the hold here, or it holds the lock and sees it once it is open.
    """
    from superbrain.storage.runtime import admit_existing_pair

    def refuse_if_held() -> None:
        if is_held(config.data_root):
            raise BrainError(ErrorCode.STORE_BUSY, HELD_MESSAGE)

    return admit_existing_pair(
        config.data_root, config.expected_store_id, os_, purpose="serve", under_lock=refuse_if_held
    )


def is_answering(config: DaemonConfig, os_: OsAdapters, deadline_ns: int) -> bool:
    """Whether the brain of this store, and no other program, answers at its address. Nothing secret is sent."""
    from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget, LoopbackTransportError

    leaf_pem, ca_pem = (read_client_ca(path, os_) for path in (config.cert_path, config.cert_path.parent / CA_NAME))
    try:
        leaf, _ = (ssl.PEM_cert_to_DER_cert(pem) for pem in (leaf_pem, ca_pem))
    except ValueError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid certificate") from err
    try:
        target = LoopbackTarget(
            endpoint=read_client_endpoint(config.data_root / ENDPOINT_NAME, os_),
            expected_store_id=config.expected_store_id,
            ca_pem=ca_pem,
            leaf_cert_sha256=hashlib.sha256(leaf).hexdigest(),
        )
        LoopbackClient(monotonic_ns=os_.monotonic.monotonic_ns).connect(target, deadline_ns).close()
    except (LoopbackTransportError, BrainError):
        return False
    return True


def wait_until_answering(
    config: DaemonConfig, os_: OsAdapters, deadline_ns: int, *, give_up: Callable[[], bool] = lambda: False
) -> bool:
    """Ask until ``deadline_ns`` (of ``os_.monotonic``), which bounds each question too."""
    while not is_answering(config, os_, deadline_ns):
        left_s = (deadline_ns - os_.monotonic.monotonic_ns()) / 1e9
        if left_s <= 0 or give_up():
            return False
        time.sleep(min(_POLL_S, left_s))
    return True


class BrainKeeper:
    """Opens the brain when a coding tool starts, and again when a call finds it closed.

    Two sessions may both start one: the writer lock lets a single brain in, and the other process ends by itself.
    """

    def __init__(
        self, profile_path: Path, os_: OsAdapters, *,
        launch: Callable[[Path], subprocess.Popen[bytes]] = launch_serve_hidden, wait_s: float = START_WAIT_S,
    ) -> None:
        self._profile, self._os = profile_path, os_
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
        deadline_ns = self._os.monotonic.monotonic_ns() + int(self._wait_s * 1e9)
        try:
            if not self._lock.acquire(timeout=self._wait_s):
                return False  # another call is still waiting for the same brain
            try:
                return self._ensure(deadline_ns)
            finally:
                self._lock.release()
        except Exception:  # noqa: BLE001 - the tool gets the answer it would have had without this
            log_failure("brain_autostart", level=logging.WARNING)
            return False

    def _ensure(self, deadline_ns: int) -> bool:
        if read_autostart(self._profile.parent, self._os) is not True:
            return False  # before anything else is looked at: without a yes this does nothing and reports nothing
        config = config_beside(self._profile, self._os)
        if not self._allowed(config):
            return False
        if is_answering(config, self._os, deadline_ns):
            return True
        if time.monotonic() < self._not_before:
            return False
        if not self._allowed(config):  # asking can take seconds, and the owner may have said no
            return False
        self._not_before = time.monotonic() + _RETRY_AFTER_S  # whatever goes wrong below
        if self._started is None or self._started.poll() is not None:
            self._started = self._launch(self._profile.parent / CONFIG_NAME)
        if wait_until_answering(config, self._os, deadline_ns, give_up=lambda: not self._allowed(config)):
            self._not_before = 0.0  # it may die at any time, and then opens again at once
            return True
        _LOGGER.warning("the brain did not open in time; `brain start` says why")
        return False

    def _allowed(self, config: DaemonConfig) -> bool:
        return not is_held(config.data_root) and read_autostart(self._profile.parent, self._os) is True

    def wrap(self, caller: ToolCaller) -> ToolCaller:
        """Ask again after opening the brain. ``daemon_unavailable`` means that the first request did not run."""

        def call(tool: str, arguments: dict[str, JsonValue]) -> CallResult:
            result = caller(tool, arguments)
            error = result.get("error")
            closed = isinstance(error, dict) and error.get("code") == ErrorCode.DAEMON_UNAVAILABLE.value
            return caller(tool, arguments) if closed and self.ensure() else result

        return call
