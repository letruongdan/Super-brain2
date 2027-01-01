"""The numbers of OpenCode's model requests (SP7 step 5).

They are stored under the names of Claude Code, and so they mean: ``input_tokens`` is without the cache, and
``output_tokens`` is with the reasoning, which is also given by itself. Only the listed facts leave this module.
"""

from __future__ import annotations

from collections.abc import Mapping

from superbrain.adapters.harness._common import known_count, known_model
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue

__all__ = ["OPENCODE_REQUEST", "REQUEST_EVENT", "reduce_opencode_request"]

REQUEST_EVENT = "ModelRequest"
OPENCODE_REQUEST = "model.request"
"""``hook`` in what the plugin sends after each step of OpenCode, which is one model request."""
# The privacy filter hides a long word after "token", so this text must not have one.
_NOTE = "One model request. The numbers are in source_metadata."


def _numbers(tokens: object) -> dict[str, JsonValue]:
    """OpenCode gives five numbers that do not overlap, and writes 0 for one that the provider did not state."""
    given = tokens if isinstance(tokens, Mapping) else {}
    cache = given.get("cache")
    parts = cache if isinstance(cache, Mapping) else {}
    fresh, said, thought = (known_count(given.get(name)) for name in ("input", "output", "reasoning"))
    read, written = known_count(parts.get("read")), known_count(parts.get("write"))
    if not any((fresh, said, thought, read, written)):  # no request is free of tokens: nothing was stated
        fresh = said = thought = read = written = None
    return {
        "input_tokens": fresh, "cache_read_input_tokens": read, "cache_creation_input_tokens": written,
        "output_tokens": None if said is None or thought is None else said + thought,
        "reasoning_output_tokens": thought,
    }


def reduce_opencode_request(raw: Mapping[str, object]) -> tuple[dict[str, object], dict[str, JsonValue]]:
    """The notification with nothing in it but what the hook needs, and the facts to store."""
    given = raw.get("event")
    event: Mapping[str, object] = given if isinstance(given, Mapping) else {}
    session, request, model = event.get("sessionID"), event.get("id"), event.get("model")
    usage_ref = digest_bytes(canonical_json(["opencode", request])) if isinstance(request, str) and request else None
    thread_kind = "other_thread"  # the plugin could not ask whether the session has a parent
    if "parentID" in event:
        thread_kind = "main" if event["parentID"] is None else "subagent"
    facts: dict[str, JsonValue] = {
        "usage_ref": usage_ref, "model": known_model(model.get("id") if isinstance(model, Mapping) else None),
        "thread_kind": thread_kind, **_numbers(event.get("tokens")),
    }
    kept: dict[str, object] = {
        "hook_event_name": REQUEST_EVENT, "cwd": raw.get("directory"), "session_id": session, "id": usage_ref,
        "timestamp": raw.get("time"), "payload": {"note": _NOTE},
    }
    return kept, facts
