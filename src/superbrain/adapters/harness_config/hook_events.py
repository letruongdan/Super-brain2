"""Which events of Claude Code and Codex the capture hook is registered for, and how (spec 7.1, 11.3)."""

from __future__ import annotations

import shlex
import subprocess

from superbrain.core.jsonvalue import JsonValue

__all__ = ["HOOK_MATCHERS", "HOOK_TIMEOUT_S", "MANAGED_HOOK_EVENTS", "capture_handler", "managed_hook_events"]

# Host hook events the capture adapters map (tool use and tool result); one matcher group per event, all tools.
MANAGED_HOOK_EVENTS: tuple[str, ...] = ("PreToolUse", "PostToolUse")
# Claude Code reports a failed tool call on its own event, Codex on PostToolUse. Codex reports each model request; for
# Claude Code the hook reads their numbers at the end of a turn. A session that ended lets go of its handoff at once
# (F198); only ``session_resumed`` brings it back, so the two events belong together.
_SESSION_HOOK_EVENTS = ("SessionStart", "SessionEnd")
_EXTRA_HOOK_EVENTS = {
    "claude-code": ("PostToolUseFailure", "Stop", *_SESSION_HOOK_EVENTS),
    "codex": ("PostModelRequest", *_SESSION_HOOK_EVENTS),
}
# A new session has nothing to bring back, and the hosts wait for this hook before the first prompt.
HOOK_MATCHERS = {"SessionStart": "resume"}
HOOK_TIMEOUT_S = 10  # seconds: the hook stops itself at its 6 s hard cap; this only bounds interpreter start-up
_HOOK_TIMEOUTS_S = {("codex", "SessionEnd"): 3}  # the most Codex gives a hook of this event


def managed_hook_events(harness_id: str) -> tuple[str, ...]:
    """Every host event the managed capture hook is registered for."""
    return MANAGED_HOOK_EVENTS + _EXTRA_HOOK_EVENTS.get(harness_id, ())


def capture_handler(harness_id: str, argv: tuple[str, ...], event: str) -> dict[str, JsonValue]:
    """One ``type: command`` handler in the host's own schema."""
    timeout = _HOOK_TIMEOUTS_S.get((harness_id, event), HOOK_TIMEOUT_S)
    if harness_id == "claude-code":
        # exec form: Claude Code spawns ``command`` with ``args`` directly, no shell, so no quoting is involved
        return {"type": "command", "command": argv[0], "args": list(argv[1:]), "timeout": timeout}
    # Codex takes a command string; Windows reads ``commandWindows``
    return {"type": "command", "command": shlex.join(argv), "commandWindows": subprocess.list2cmdline(list(argv)),
            "timeout": timeout}
