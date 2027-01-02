"""``brain start``, ``brain stop`` and ``brain autostart``: the brain without a window of its own."""

from __future__ import annotations

import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.brain_process import launch_serve_hidden
from superbrain.adapters.os.daemon_config import read_daemon_config
from superbrain.cli_api.operator import DAEMON_STOP_PATH
from superbrain.composition._autostart import (
    CONFIG_NAME,
    AutostartSettings,
    config_beside,
    read_autostart,
    wait_until_answering,
    write_autostart,
)
from superbrain.composition._operator_client import call_operator_from_profile, write_error_code
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import LockProbePort, OsAdapters
from superbrain.storage.layout import LOCK_NAME

__all__ = ["main", "start_brain", "stop_brain"]

_START_WAIT_S = 60.0
_STOP_WAIT_S = 30.0
_POLL_S = 0.1


def _lock_held(config_dir: Path, os_: OsAdapters) -> bool:
    """A brain holds its store's writer lock from before it opens the store until after it has closed it."""
    root = read_daemon_config(config_dir / CONFIG_NAME, os_).data_root
    return cast(LockProbePort, os_.locks).probe_held(root / LOCK_NAME)


def _hold(config_dir: Path, *, stopped: bool, os_: OsAdapters) -> None:
    """Keep the brain closed, or end that. Where coding tools may not start it, there is nothing to keep back."""
    settings = read_autostart(config_dir, os_)
    if settings is not None and settings.stopped is not stopped and (settings.enabled or not stopped):
        write_autostart(config_dir, AutostartSettings(enabled=settings.enabled, stopped=stopped), os_)


def start_brain(profile: Path, os_: OsAdapters, *, wait_s: float = _START_WAIT_S) -> None:
    config_beside(profile, os_)
    config_dir = profile.parent
    deadline_ns = os_.monotonic.monotonic_ns() + int(wait_s * 1e9)
    _hold(config_dir, stopped=False, os_=os_)
    if _lock_held(config_dir, os_):
        launched = None  # one is open or opening
    else:
        launched = launch_serve_hidden(config_dir / CONFIG_NAME)

    def ended() -> bool:  # ours ended, and not because another one got in first
        return launched is not None and launched.poll() is not None and not _lock_held(config_dir, os_)

    if not wait_until_answering(profile, os_, deadline_ns, give_up=ended):
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")


def stop_brain(profile: Path, os_: OsAdapters, *, wait_s: float = _STOP_WAIT_S) -> bool:
    """Close the brain and wait until its store is free; ``False`` if it was closed already."""
    config_beside(profile, os_)
    config_dir = profile.parent
    _hold(config_dir, stopped=True, os_=os_)  # first: a tool would open it again at once
    deadline_ns = os_.monotonic.monotonic_ns() + int(wait_s * 1e9)
    asked = False
    while _lock_held(config_dir, os_):
        if os_.monotonic.monotonic_ns() >= deadline_ns:
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "deadline exceeded")
        if not asked:
            asked = _ask_to_stop(profile, os_, deadline_ns)
        time.sleep(_POLL_S)
    return asked


def _ask_to_stop(profile: Path, os_: OsAdapters, deadline_ns: int) -> bool:
    """Whether the brain took the request; one that is still opening, or already closing, cannot answer yet."""
    try:
        reply = call_operator_from_profile(profile, DAEMON_STOP_PATH, {}, os_=os_, deadline_ns=deadline_ns)
    except BrainError as err:
        if err.code in (ErrorCode.DAEMON_UNAVAILABLE, ErrorCode.DEADLINE_EXCEEDED, ErrorCode.COMMIT_OUTCOME_UNKNOWN):
            return False
        raise
    if reply.get("ok") is True:
        return True
    error = reply.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if code in (ErrorCode.DAEMON_UNAVAILABLE.value, ErrorCode.DEADLINE_EXCEEDED.value):
        return False
    raise BrainError(ErrorCode(str(code)), "the brain refused to stop")


def _parse(args: Sequence[str]) -> tuple[str, str | None, Path] | None:
    if len(args) not in (3, 4) or args[-2] != "--profile" or "\x00" in args[-1]:
        return None
    profile = Path(args[-1])
    words = args[:-2]
    if not profile.is_absolute() or ".." in profile.parts:
        return None
    if len(words) == 1 and words[0] in ("start", "stop", "autostart"):
        return words[0], None, profile
    if len(words) == 2 and words[0] == "autostart" and words[1] in ("on", "off"):
        return "autostart", words[1], profile
    return None


def _run(command: str, choice: str | None, profile: Path, os_: OsAdapters) -> dict[str, JsonValue]:
    config_beside(profile, os_)  # a wrong path must not create a setting beside it
    config_dir = profile.parent
    if command == "start":
        start_brain(profile, os_)
        return {"running": True}
    if command == "stop":
        return {"running": False, "was_running": stop_brain(profile, os_)}
    if choice is not None:
        try:
            known = read_autostart(config_dir, os_)
        except BrainError:  # a damaged setting is only mended by writing it again
            known = None
        held = known is not None and known.stopped  # only ``brain start`` ends a stop
        write_autostart(config_dir, AutostartSettings(enabled=choice == "on", stopped=held), os_)
    settings = read_autostart(config_dir, os_)
    return {
        "autostart": None if settings is None else settings.enabled,
        "held_by_stop": settings is not None and settings.stopped,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parsed = _parse(list(sys.argv[1:] if argv is None else argv))
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    command, choice, profile = parsed
    try:
        data = _run(command, choice, profile, os_adapters())
        sys.stdout.buffer.write(canonical_json({"ok": True, "data": data}) + b"\n")
        sys.stdout.buffer.flush()
    except BrainError as err:
        write_error_code(err.code)
        if command == "start" and err.code is ErrorCode.DAEMON_UNAVAILABLE:
            config = profile.parent / CONFIG_NAME
            sys.stderr.write(f"The brain did not open. To see why, run: brain serve --config \"{config}\"\n")
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
