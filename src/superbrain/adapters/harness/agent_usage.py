"""The numbers of the model requests of OpenCode and Antigravity (SP7 step 5).

They are stored under the names of Claude Code, and so they mean: ``input_tokens`` is without the cache, and
``output_tokens`` is with the reasoning, which OpenCode also gives by itself. Only the listed
facts leave this module.

OpenCode tells the plugin about each step. Antigravity (seen: agy 1.6.7) has no numbers in its hooks, only in the
transcript that its ``Stop`` hook names: one JSON line for each step, where a line ``USER_INPUT`` starts a turn. In 36
steps 28 had more from the cache than ``input_tokens``, and the sums were those of ``--output-format json``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from superbrain.adapters.harness._common import known_count, known_model
from superbrain.adapters.harness.claude_usage import (
    MAIN_BYTES,
    MAX_REQUESTS,
    STOP_EVENT,
    Request,
    _id,
    _object,
    _read_end,
    _time,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.os import OsAdapters

__all__ = ["OPENCODE_REQUEST", "REQUEST_EVENT", "STOP_EVENT", "reduce_antigravity_stop", "reduce_opencode_request"]

REQUEST_EVENT = "ModelRequest"
OPENCODE_REQUEST = "model.request"
"""``hook`` in what the plugin sends after each step of OpenCode, which is one model request."""
_TURN = "USER_INPUT"
# The privacy filter hides a long word after "token", so this text must not have one.
_TURNS_NOTE = "The model requests of the last two turns. The numbers are in source_metadata."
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


def _is_answer(line: Mapping[str, object]) -> bool:
    return line.get("type") == "PLANNER_RESPONSE" or "input_tokens" in line


def _step_request(line: Mapping[str, object], session: str, thread_kind: str) -> Request:
    """``step_index`` names it: a session counts on over its turns, and ``response_id`` could still be missing."""
    return {
        "usage_ref": digest_bytes(canonical_json(["antigravity", session, line["step_index"]])),
        "at": _time(line.get("created_at")), "model": known_model(line.get("model")), "thread_kind": thread_kind,
        "input_tokens": known_count(line.get("input_tokens")),
        "cache_read_input_tokens": known_count(line.get("cache_read_tokens")),
        "cache_creation_input_tokens": None,  # Antigravity does not name it
        "output_tokens": known_count(line.get("output_tokens")),
        "reasoning_output_tokens": None,
    }


def _last_turns(
    transcript: object, session: object, thread_kind: str, os_: OsAdapters
) -> tuple[list[Request], str | None]:
    """The requests of the last two turns, and ``None`` if nothing is missing, else a word for people.

    The turn before makes up for a ``Stop`` that did not run, which happens when a call was denied.
    """
    try:
        path = Path(transcript if isinstance(transcript, str) else "")
        # not a defence: it must be this session's file
        if _id(session) is None or not path.is_absolute() or path.suffix != ".jsonl" or session not in path.parts:
            return [], "file_unreadable"
        lines, size = _read_end(path, 0, MAIN_BYTES, os_)
    except (BrainError, OSError, ValueError):
        return [], "file_unreadable"
    starts = [number for number, line in enumerate(lines) if _object(line).get("type") == _TURN]
    wanted = lines[starts[-2]:] if len(starts) > 1 else lines
    steps = [_object(line) for line in wanted]
    places = [step.get("step_index") for step in steps]
    found = [
        _step_request(step, str(session), thread_kind) for step in steps
        if _is_answer(step) and known_count(step.get("step_index")) is not None
    ]
    # what a tool answered goes back to the model, so a turn that ended has a request after it
    said = [step for step in steps if step.get("type") != "SYSTEM_MESSAGE"]
    first = places[0] if places else None
    answers = sum(map(_is_answer, steps))
    whole = all(type(place) is int for place in places) and len(found) == answers
    whole &= type(first) is int and places == list(range(first, first + len(places)))
    whole &= bool(said) and _is_answer(said[-1])
    whole &= all(None not in (item["at"], item["input_tokens"], item["cache_read_input_tokens"], item["output_tokens"])
                 for item in found)
    if len(found) > MAX_REQUESTS or (size > MAIN_BYTES and len(starts) < 2):
        return found[-MAX_REQUESTS:], "over_limit"
    return found, None if whole else "not_proven"


def reduce_antigravity_stop(
    raw: Mapping[str, object], *, os_: OsAdapters, hide: Callable[[Request], Request]
) -> tuple[dict[str, object], dict[str, JsonValue]]:
    """As ``reduce_opencode_request``, for a list. ``hide`` is the privacy filter and gets one request at a time."""
    session, root = raw.get("conversationId"), raw.get("rootConversationId")
    thread_kind = "other_thread" if _id(root) is None else "main" if root == session else "subagent"
    found, incomplete = _last_turns(raw.get("transcriptPath"), session, thread_kind, os_)
    requests: list[JsonValue] = [hide(item) for item in found]
    key = digest_bytes(canonical_json([session if isinstance(session, str) else None, requests, incomplete]))
    kept: dict[str, object] = {
        "hook_event_name": REQUEST_EVENT, "cwd": raw.get("cwd"), "session_id": session, "id": key,
        "payload": {"note": _TURNS_NOTE},
    }
    return kept, {"requests": requests, "incomplete": incomplete}
