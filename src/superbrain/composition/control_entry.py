"""``brain start``, ``stop`` and ``autostart``, for a brain without a window of its own, and ``brain backup``."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.brain_process import launch_serve_hidden
from superbrain.adapters.os.daemon_config import read_daemon_config
from superbrain.composition._autostart import (
    hold_closed,
    is_answering,
    is_held,
    let_open,
    read_autostart,
    wait_until_answering,
    write_autostart,
)
from superbrain.composition._operator_client import write_error_code
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import DaemonConfig
from superbrain.ports.os import LockProbePort, OsAdapters
from superbrain.storage.layout import LOCK_NAME

__all__ = ["main", "start_brain", "stop_brain"]

_START_WAIT_S = 60.0
_STOP_WAIT_S = 30.0
_ANSWER_WAIT_S = 10.0
_POLL_S = 0.1


def _lock_held(config: DaemonConfig, os_: OsAdapters) -> bool:
    """A brain holds its store's writer lock from before it opens the store until after it has closed it."""
    return cast(LockProbePort, os_.locks).probe_held(config.data_root / LOCK_NAME)


def start_brain(config_path: Path, os_: OsAdapters, *, wait_s: float = _START_WAIT_S) -> None:
    from superbrain.storage.runtime import require_store_id

    config = read_daemon_config(config_path, os_)
    deadline_ns = os_.monotonic.monotonic_ns() + int(wait_s * 1e9)
    require_store_id(config.data_root, config.expected_store_id, os_)
    let_open(config.data_root)
    launched: subprocess.Popen[bytes] | None = None

    def failed() -> bool:
        """Launch one once the store is free. Whoever holds it is a brain, or a command that lets go of it soon."""
        nonlocal launched
        ended = launched is not None and launched.poll() is not None
        if _lock_held(config, os_):
            launched = None if ended else launched  # the holder got in first: ours is no answer about the store
            return False
        if launched is None:
            launched = launch_serve_hidden(config_path)
        return ended

    if failed() or not wait_until_answering(config, os_, deadline_ns, give_up=failed):
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")


def stop_brain(config_path: Path, os_: OsAdapters, *, wait_s: float = _STOP_WAIT_S) -> bool:
    """Have the brain close itself and wait until its store is free; ``False`` if it was closed already."""
    from superbrain.storage.runtime import require_store_id

    config = read_daemon_config(config_path, os_)
    try:
        require_store_id(config.data_root, config.expected_store_id, os_)
    except BrainError as err:  # one too damaged to say which it is must still be closed, to restore it
        if err.code not in (ErrorCode.INTEGRITY_FAILURE, ErrorCode.IO_ERROR, ErrorCode.NOT_FOUND):
            raise
    hold_closed(config.data_root, os_)
    deadline_ns = os_.monotonic.monotonic_ns() + int(wait_s * 1e9)
    was_running = False
    while _lock_held(config, os_):
        was_running = True
        if os_.monotonic.monotonic_ns() >= deadline_ns:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "deadline exceeded")
        time.sleep(_POLL_S)
    return was_running


def back_up(config_path: Path, os_: OsAdapters) -> tuple[Path, Path]:
    """Made by this process, so it takes as long as it takes. Only of an open brain: it holds the writer lock, so no
    ``restore`` or ``migrate`` is replacing the stores meanwhile."""
    from superbrain.storage.layout import DataRoot
    from superbrain.storage.live_backup import create_live_backup

    config = read_daemon_config(config_path, os_)
    if not is_answering(config, os_, os_.monotonic.monotonic_ns() + int(_ANSWER_WAIT_S * 1e9)):
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")
    return create_live_backup(DataRoot.at(config.data_root), os_, os_.clock.now(), store_id=config.expected_store_id)


def _parse(args: Sequence[str]) -> tuple[str, str | None, Path] | None:
    if len(args) not in (3, 4) or args[-2] != "--config" or "\x00" in args[-1]:
        return None
    config_path = Path(args[-1])
    words = args[:-2]
    if not config_path.is_absolute() or ".." in config_path.parts:
        return None
    if len(words) == 1 and words[0] in ("start", "stop", "autostart", "backup"):
        return words[0], None, config_path
    if len(words) == 2 and words[0] == "autostart" and words[1] in ("on", "off"):
        return "autostart", words[1], config_path
    return None


def _run(command: str, choice: str | None, config_path: Path, os_: OsAdapters) -> dict[str, JsonValue]:
    """Local commands of whoever owns these files, like ``brain serve``: no credential, and no request to a brain."""
    if command == "start":
        start_brain(config_path, os_)
        return {"running": True}
    if command == "stop":
        return {"running": False, "was_running": stop_brain(config_path, os_)}
    if command == "backup":
        store, policy = back_up(config_path, os_)
        return {"store": str(store), "policy": str(policy)}
    config = read_daemon_config(config_path, os_)  # a wrong path must not create a setting beside it
    if choice is not None:
        write_autostart(config_path.parent, choice == "on", os_)
    return {"autostart": read_autostart(config_path.parent, os_), "held_by_stop": is_held(config.data_root)}


def main(argv: Sequence[str] | None = None) -> int:
    parsed = _parse(list(sys.argv[1:] if argv is None else argv))
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    command, choice, config_path = parsed
    try:
        data = _run(command, choice, config_path, os_adapters())
        sys.stdout.buffer.write(canonical_json({"ok": True, "data": data}) + b"\n")
        sys.stdout.buffer.flush()
    except BrainError as err:
        write_error_code(err.code)
        if command == "start" and err.code is ErrorCode.DAEMON_UNAVAILABLE:
            sys.stderr.write(f"The brain did not open. To see why, run: brain serve --config \"{config_path}\"\n")
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
