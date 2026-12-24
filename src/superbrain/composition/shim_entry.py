"""Bound MCP stdio shim entrypoint (`T7b.2`)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import read_client_profile
from superbrain.composition._capture_drainer import CaptureDrainer
from superbrain.composition._stderr_incidents import stderr_incidents
from superbrain.composition.client_entry import build_tool_caller
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import (
    codex_session_id,
    declared_session_id,
    declared_session_ref,
    hook_session_ref,
)
from superbrain.core.incidents import print_failure_detail
from superbrain.core.jsonvalue import JsonValue
from superbrain.mcp.stdio import ArgumentAmender, run_stdio

__all__ = ["declare_codex_session", "main"]


def _write_stderr(code: str) -> None:
    try:
        sys.stderr.write(f"{code}\n")
        sys.stderr.flush()
    except OSError:
        pass


def _parse_shim_profile_arg(args: list[str]) -> Path | None:
    if len(args) == 2 and args[0] == "--profile":
        raw = args[1]
    elif len(args) == 3 and args[0] == "mcp" and args[1] == "--profile":
        raw = args[2]
    else:
        return None
    if not raw or "\x00" in raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else None


def declare_codex_session(checkout: Path) -> ArgumentAmender:
    """Submit an episode of Codex under the session its hooks record. Claude Code sends no id; its hook does this."""

    def amend(tool: str, arguments: dict[str, JsonValue], meta: JsonValue) -> dict[str, JsonValue]:
        raw = codex_session_id(meta) if tool == "submit_episode" else None
        chosen = arguments.get("session_id")
        if raw is None or (isinstance(chosen, str) and declared_session_ref(chosen) is not None):
            return arguments
        return {**arguments, "session_id": declared_session_id(hook_session_ref("codex", checkout, raw))}

    return amend


def main(argv: Sequence[str] | None = None) -> int:
    """Run ``brain-mcp --profile <abs>`` or ``brain mcp --profile <abs>`` over stdio."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    profile_path = _parse_shim_profile_arg(raw_args)
    if profile_path is None:
        _write_stderr(ErrorCode.INVALID_INPUT.value)
        return 2

    try:
        launch_cwd = Path.cwd()
        adapters = os_adapters()
        caller = build_tool_caller(profile_path, launch_cwd, adapters)
        profile = read_client_profile(profile_path, adapters)
    except BrainError as err:
        _write_stderr(err.code.value)
        print_failure_detail(always=True)
        return 1
    except OSError:
        _write_stderr(ErrorCode.IO_ERROR.value)
        print_failure_detail(always=True)
        return 1

    with stderr_incidents(), CaptureDrainer(profile_path, profile, adapters):
        workspace = profile.workspace
        amend = None if workspace is None else declare_codex_session(workspace.checkout_path)
        return run_stdio(sys.stdin.buffer, sys.stdout.buffer, caller, amend)


if __name__ == "__main__":
    raise SystemExit(main())
