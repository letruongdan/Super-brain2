"""Tool calls of OpenCode and Antigravity in the field names of a Claude Code hook (SP7 step 4).

Everything that reads stored events knows one shape: ``tool_name``, ``tool_input``, ``tool_use_id`` and a
``tool_response`` or an ``error``. So the host's own event is put into that shape here, and nothing else of it goes on:
Antigravity adds the user's last message to every event, and that is not what this hook was installed for.

Seen in OpenCode 2.6.7 and agy 1.6.7. A shell is called ``Bash`` whichever it is, since neither host says. Antigravity
states 1 for every exit code that is not 0. What a host does not state stays unknown.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path

from superbrain.adapters.harness._checkout_config import compute_checkout_config_digest
from superbrain.adapters.harness._common import (
    AdaptedCaptureEvent,
    HarnessCaptureContext,
    HarnessConfigInspection,
    adapt_harness_event,
)
from superbrain.adapters.harness.agent_usage import REQUEST_EVENT
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.capture_slots import MODEL_REQUEST_KIND
from superbrain.ports.os import OsAdapters

__all__ = ["AGENT_TRANSLATORS", "AgentCaptureAdapter", "translate_antigravity", "translate_opencode"]

_EVENT_KINDS = {"PreToolUse": "tool_use", "PostToolUse": "command_result", "PostToolUseFailure": "command_result",
                REQUEST_EVENT: MODEL_REQUEST_KIND}
_OUTPUT = re.compile(r"\A\s*(?:Command output:\r?\n)?")
_EXITED = re.compile(r"Command exited with code (-?[0-9]{1,10})\.(?:\r?\n|\Z)")


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _required(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return value


def _failed(message: object) -> dict[str, object]:
    """What the host itself says about a call that did not run to its end. Its words never state an exit code."""
    return {"error": f"The tool failed: {_text(message)}", "is_interrupt": False}


def _ended(code: int | None, text: str) -> dict[str, object]:
    """How a shell command ended, as Claude Code says it."""
    if code is None:
        return {"tool_response": {"output": text}}
    if code == 0:
        return {"tool_response": {
            "stdout": text, "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}}
    return {"error": f"Exit code {code}\n{text}", "is_interrupt": False}


def _event(finished: bool, outcome: Mapping[str, object], **fields: object) -> dict[str, object]:
    name = "PreToolUse" if not finished else "PostToolUseFailure" if "error" in outcome else "PostToolUse"
    return {"hook_event_name": name, **fields, **outcome}


# --- OpenCode ---------------------------------------------------------------------------------------------------------

_OPENCODE_FIELDS = {"oldString": "old_string", "newString": "new_string", "replaceAll": "replace_all"}


def translate_opencode(raw: Mapping[str, object]) -> dict[str, object] | None:
    """What the plugin sends: ``hook``, ``directory``, ``time`` and the host's own ``event``."""
    hook, event, directory = raw.get("hook"), _mapping(raw.get("event")), _required(raw.get("directory"))
    if hook not in ("execute.before", "execute.after"):
        return None
    tool, given = _required(event.get("tool")), _mapping(event.get("input"))
    if tool == "execute":  # a script that calls tools; each of these calls has its own events
        return None
    cwd, outcome = directory, dict[str, object]()
    finished = hook == "execute.after"
    result = _mapping(event.get("result"))
    content = result.get("content")
    said = "\n".join(
        _text(_mapping(part).get("text")) for part in (content if isinstance(content, Sequence) else ())
    )
    failed = finished and event.get("status") != "completed"
    if failed:
        outcome = _failed(_mapping(event.get("error")).get("message"))
    if tool == "shell":
        name = "Bash"
        tool_input: dict[str, object] = {"command": given.get("command")}
        cwd = os.path.join(directory, _text(given.get("workdir")) or ".")
        if finished and not failed:
            output = _mapping(result.get("output"))
            code = output.get("exitCode", _mapping(result.get("metadata")).get("exit"))
            shown = _text(output.get("output")) or said
            if output.get("truncated") not in (None, False):
                shown += "\n(the rest of the lines truncated by OpenCode)"  # so that nobody compares it as a whole
            outcome = _ended(code if type(code) is int else None, shown)
    elif tool in ("write", "edit"):
        name = tool.capitalize()
        tool_input = {_OPENCODE_FIELDS.get(key, key): value for key, value in given.items() if key != "path"}
        tool_input["file_path"] = os.path.join(directory, _required(given.get("path")))
        if finished and not failed:
            outcome = {"tool_response": {"output": said}}
    else:
        name, tool_input = tool, dict(given)
        if finished and not failed:
            outcome = {"tool_response": {"output": said}}
    return _event(
        finished, outcome, session_id=event.get("sessionID"), cwd=cwd, tool_name=name, tool_input=tool_input,
        tool_use_id=event.get("id"), timestamp=raw.get("time"),
    )


# --- Antigravity ------------------------------------------------------------------------------------------------------


def translate_antigravity(raw: Mapping[str, object]) -> dict[str, object] | None:
    hook, call = raw.get("hookEventName"), _mapping(raw.get("toolCall"))
    if hook not in ("PreToolUse", "PostToolUse"):
        return None
    tool, given = _required(call.get("name")), _mapping(call.get("args"))
    finished, said, error = hook == "PostToolUse", _text(raw.get("result")), _text(raw.get("error"))
    outcome: dict[str, object] = {}
    if finished:
        outcome = _failed(error) if error else {"tool_response": {"output": said}}
    if tool == "run_command":
        name, tool_input = "Bash", {"command": given.get("CommandLine")}
        ended = _EXITED.match(said)
        if finished and not error:
            outcome = _ended(int(ended[1]) if ended else None, _OUTPUT.sub("", said[ended.end():]) if ended else said)
    elif tool == "write_file":
        name, tool_input = "Write", {"file_path": _required(given.get("Path")), "content": given.get("Content")}
    elif tool == "edit_file":
        edits = given.get("Edits")
        name, tool_input = "Edit", {"file_path": _required(given.get("Path"))}
        if isinstance(edits, Sequence) and not isinstance(edits, str):
            tool_input["edits"] = [
                {"old_string": _mapping(edit).get("Target"), "new_string": _mapping(edit).get("Replacement")}
                for edit in edits
            ]
        else:
            tool_input |= {"old_string": given.get("Target"), "new_string": given.get("Replacement")}
    elif tool == "call_mcp_tool":
        name = f"mcp__{_required(given.get('ServerName'))}__{_required(given.get('ToolName'))}"
        arguments = given.get("Arguments")
        tool_input = dict(arguments) if isinstance(arguments, Mapping) else {"arguments": arguments}
    else:
        name, tool_input = tool, dict(given)
    return _event(
        finished, outcome, session_id=raw.get("conversationId"), cwd=raw.get("cwd"), tool_name=name,
        tool_input=tool_input, tool_use_id=call.get("id"),
    )


AGENT_TRANSLATORS = {"opencode": translate_opencode, "antigravity": translate_antigravity}


class AgentCaptureAdapter:
    """Capture adapter for an event that one of the functions above has translated."""

    def __init__(self, harness_id: str, os_: OsAdapters) -> None:
        self._harness_id, self._os = harness_id, os_

    def inspect_checkout_config(self, checkout_root: Path) -> HarnessConfigInspection:
        digest, files, hooks_ok, ask_covered = compute_checkout_config_digest(
            harness_id=self._harness_id, checkout_root=checkout_root, os_=self._os)
        return HarnessConfigInspection(self._harness_id, checkout_root, hooks_ok, digest, ask_covered, files)

    def adapt_hook_event(
        self, raw_event: Mapping[str, object], *, context: HarnessCaptureContext
    ) -> AdaptedCaptureEvent:
        known = context.expected_config_digest is not None
        return adapt_harness_event(
            raw_event, harness_id=self._harness_id, context=context, event_kind_map=_EVENT_KINDS, os_=self._os,
            inspect_fn=None if known else self.inspect_checkout_config(context.checkout_root),
        )
