"""The numbers of Claude Code's model requests, read from the transcript of one session (SP6 step 3).

The transcript is an internal format of Claude Code. Only the listed facts leave this module: no line, path or error.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from superbrain.adapters.harness._common import known_count, known_model
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import require_iso_utc_timestamp
from superbrain.ports.os import OsAdapters

STOP_EVENT = "Stop"
MAIN_BYTES = 8 * 1024 * 1024
AGENT_BYTES = 16 * 1024 * 1024  # for all agent files of one Stop together
MAX_REQUESTS = 500
READ_NS = 500_000_000
_TOKENS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
_TTL_TOKENS = ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
# Why a list may lack requests or numbers. With several reasons, the first one here is stored.
_REASONS = (
    "file_unreadable", "prompt_not_found", "over_limit", "line_broken", "request_unusable", "numbers_conflict",
    "turn_without_request",
)
# The privacy filter hides a long word after "token", so this text must not have one.
_NOTE = "The model requests of the last two turns. The numbers are in source_metadata."

Request = dict[str, JsonValue]


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and value and value.isprintable() else None  # a lone surrogate is not


def _time(value: object) -> str | None:
    try:
        return require_iso_utc_timestamp(value)
    except BrainError:
        return None


def _object(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _read_end(path: Path, limit: int, os_: OsAdapters) -> tuple[list[object], int]:
    """The lines in the last ``limit`` bytes, without one that is cut, and the size of the file."""
    os_.paths.reject_unsafe_path(str(path))
    os_.paths.reject_links(path)
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise OSError
    with path.open("rb") as file:
        size = os.fstat(file.fileno()).st_size
        if size > limit:
            file.seek(size - limit - 1)
            file.readline()
        data = file.read(max(0, size - file.tell()))
    lines: list[object] = []
    for line in data.split(b"\n"):
        if line.strip():
            try:
                lines.append(json.loads(line))
            except (ValueError, RecursionError):
                lines.append(None)
    return lines, size


class _Found:
    def __init__(self, session: str) -> None:
        self.session, self.requests, self.reasons = session, dict[str, Request](), set[str]()

    def add(self, line: object, thread_kind: str) -> bool:
        """Keep the request this line reports, if any; ``False`` when there is none."""
        if not isinstance(line, dict):
            self.reasons.add("line_broken")
            return False
        # a branched session starts with lines copied from the first one, marked with the session they belong to
        if line.get("type") != "assistant" or line.get("requestSessionId") not in (None, self.session):
            return False
        message = _object(line.get("message"))
        if message.get("model") == "<synthetic>":  # written by Claude Code itself, without a request
            return False
        request, usage = _id(line.get("requestId")), message.get("usage")
        if request is None or not isinstance(usage, dict):
            self.reasons.add("request_unusable")
            return False
        ref, ttl = digest_bytes(canonical_json(["claude-code", request])), _object(usage.get("cache_creation"))
        numbers: Request = {
            "model": known_model(message.get("model")),
            **{name: known_count(usage.get(name)) for name in _TOKENS},
            **{name: known_count(ttl.get(name)) for name in _TTL_TOKENS},
        }
        kept = self.requests.setdefault(
            ref, {"usage_ref": ref, "at": _time(line.get("timestamp")), "thread_kind": thread_kind, **numbers})
        for name, value in numbers.items():
            if kept[name] != value:
                kept[name] = "unknown" if name == "model" else None
                self.reasons.add("numbers_conflict")
        return True

    def result(self) -> tuple[list[Request], str | None]:
        found = sorted(self.requests.values(), key=lambda item: (str(item["at"] or ""), str(item["usage_ref"])))
        if len(found) > MAX_REQUESTS:
            self.reasons.add("over_limit")
        for item in found:
            parts = [item[name] for name in _TTL_TOKENS]
            if None in parts or sum(part for part in parts if type(part) is int) != item["cache_creation_input_tokens"]:
                item.update(dict.fromkeys(_TTL_TOKENS))
        return found[-MAX_REQUESTS:], next((word for word in _REASONS if word in self.reasons), None)


def _agent_files(top: Path, since: float, found: _Found, os_: OsAdapters, late: Callable[[], bool]) -> list[Path]:
    """The agent files below ``top`` that changed at ``since`` or later, the newest first."""
    files: list[tuple[float, str]] = []
    folders = [top]
    while folders:
        folder = folders.pop()
        try:
            os_.paths.reject_links(folder)
            with os.scandir(folder) as entries:
                for entry in entries:
                    if late():
                        found.reasons.add("over_limit")
                        return [Path(name) for _, name in sorted(files, reverse=True)]
                    if entry.is_dir():
                        folders.append(Path(entry.path))
                    elif entry.name.startswith("agent-") and entry.name.endswith(".jsonl"):
                        changed = os.lstat(entry.path).st_mtime
                        if changed >= since:
                            files.append((changed, entry.path))
        except (BrainError, OSError) as err:
            if folder != top or not isinstance(err, FileNotFoundError):  # most sessions have no agents
                found.reasons.add("file_unreadable")
    return [Path(name) for _, name in sorted(files, reverse=True)]


def read_turn_requests(
    transcript: object, session: object, prompt: str | None, *, os_: OsAdapters, monotonic_ns: Callable[[], int],
    deadline_ns: int,
) -> tuple[list[Request], str | None]:
    """The requests of the turn ``prompt`` and of the one before, and a word for what may be missing or ``None``.

    The turn before makes up for a Stop that was lost and for lines written late, so no read position is kept.
    """
    try:
        path = Path(transcript if isinstance(transcript, str) else "")
        # not a defence: a program that could forge the path can read the file itself. It must be this session's file.
        if not isinstance(session, str) or re.fullmatch(r"[A-Za-z0-9-]+", session) is None or (
            not path.is_absolute() or path.name != f"{session}.jsonl"
        ):
            return [], "file_unreadable"
        lines, size = _read_end(path, MAIN_BYTES, os_)
    except (BrainError, OSError, ValueError):
        return [], "file_unreadable"
    starts: dict[str | None, int] = {}
    for number, line in enumerate(lines):
        if (seen := _id(_object(line).get("promptId"))) is not None:
            starts.setdefault(seen, number)
    if prompt not in starts:
        return [], "prompt_not_found"
    found, turns = _Found(session), list(starts)
    place, first = turns.index(prompt), 0
    if size > MAIN_BYTES and place < 2:  # without a third turn in front, the start of these two may be cut off
        found.reasons.add("over_limit")
    else:
        first = starts[turns[max(0, place - 1)]]
    asked = False
    for number, line in enumerate(lines[first:], first):
        asked |= found.add(line, "main") and number >= starts[prompt]
    if not asked:
        found.reasons.add("turn_without_request")

    began = next((at for line in lines[first:] if (at := _time(_object(line).get("timestamp")))), None)
    since = datetime.fromisoformat(began).timestamp() if began else 0.0
    left = AGENT_BYTES

    def late() -> bool:
        return monotonic_ns() >= deadline_ns

    for file in _agent_files(path.with_suffix("") / "subagents", since, found, os_, late):
        if left <= 0 or late():
            found.reasons.add("over_limit")
            break
        try:
            lines, size = _read_end(file, left, os_)
        except (BrainError, OSError, ValueError):
            found.reasons.add("file_unreadable")
            continue
        if size > left:
            found.reasons.add("over_limit")
        left -= size
        for line in lines:
            found.add(line, "subagent")
    return found.result()


def reduce_stop(
    raw: Mapping[str, object], *, os_: OsAdapters, hide: Callable[[Request], Request],
    monotonic_ns: Callable[[], int], deadline_ns: int | None,
) -> tuple[dict[str, object], dict[str, JsonValue]]:
    """The notification with nothing in it but what the hook needs, and the facts to store.

    Two Stops of a turn share its ``prompt_id``, so the hook tells them apart by all that was found. ``hide`` is the
    privacy filter; it gets one request at a time, so that a name it hides does not cost the others.
    """
    session, prompt = raw.get("session_id"), _id(raw.get("prompt_id"))
    read_until = monotonic_ns() + READ_NS
    found, incomplete = read_turn_requests(
        raw.get("transcript_path"), session, prompt, os_=os_, monotonic_ns=monotonic_ns,
        deadline_ns=read_until if deadline_ns is None else min(read_until, deadline_ns),
    )
    requests: list[JsonValue] = [hide(item) for item in found]
    key = digest_bytes(canonical_json([session if isinstance(session, str) else None, prompt, requests, incomplete]))
    kept = {"hook_event_name": STOP_EVENT, "cwd": raw.get("cwd"), "session_id": session, "id": key,
            "payload": {"note": _NOTE}}
    return kept, {"requests": requests, "incomplete": incomplete}


__all__ = ["AGENT_BYTES", "MAIN_BYTES", "MAX_REQUESTS", "STOP_EVENT", "read_turn_requests", "reduce_stop"]
