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
_NUMBERS = (*_TOKENS, *_TTL_TOKENS)
# The privacy filter hides a long word after "token", so this text must not have one.
_NOTE = "The model requests of the last two turns. The numbers are in source_metadata."

Request = dict[str, JsonValue]
_File = tuple[float, str, int]


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and value and value.isprintable() else None  # a lone surrogate is not


def _time(value: object) -> str | None:
    """Always with six digits, so that times sort as text."""
    try:
        at = datetime.fromisoformat(require_iso_utc_timestamp(value))
    except BrainError:
        return None
    return at.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _object(value: object) -> Mapping[str, object]:
    return value if isinstance(value, dict) else {}


def _read_end(path: Path, seen: int, limit: int, os_: OsAdapters) -> tuple[list[object], int]:
    """The lines in the last ``limit`` bytes, without one that is cut, and the size of the file.

    What is no line in JSON is ``None``, and so is what is missing of the size that was ``seen`` before.
    """
    os_.paths.reject_unsafe_path(str(path))
    os_.paths.reject_links(path)
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise OSError
    with path.open("rb") as file:
        size = max(seen, os.fstat(file.fileno()).st_size)
        start = max(0, size - limit - 1)
        file.seek(start)
        data = file.read(size - start)
    lines: list[object] = [None] if len(data) < size - start else []
    for line in (data.partition(b"\n")[2] if size > limit else data).split(b"\n"):
        if line.strip():
            try:
                lines.append(json.loads(line))
            except (ValueError, RecursionError):
                lines.append(None)
    return lines, size


def _request(line: object, session: str, thread_kind: str) -> tuple[Request | None, bool]:
    """The request that this line reports, if any, and whether the line is understood."""
    if not isinstance(line, dict) or line.get("type") != "assistant":
        return None, isinstance(line, dict)
    owner, message = line.get("requestSessionId"), _object(line.get("message"))
    # a branched session starts with lines copied from the first one, marked with the session they belong to
    if owner not in (None, session):
        return None, _id(owner) is not None
    if message.get("model") == "<synthetic>":  # written by Claude Code itself, without a request
        return None, True
    request, usage, at = _id(line.get("requestId")), message.get("usage"), _time(line.get("timestamp"))
    if request is None or not isinstance(usage, dict):
        return None, False
    ttl = _object(usage.get("cache_creation"))
    numbers = [known_count(usage.get(name)) for name in _TOKENS]
    parts = [known_count(ttl.get(name)) for name in _TTL_TOKENS]
    if None in parts or sum(part or 0 for part in parts) != known_count(usage.get("cache_creation_input_tokens")):
        parts = [None, None]
    return {
        "usage_ref": digest_bytes(canonical_json(["claude-code", request])), "at": at,
        "model": known_model(message.get("model")), "thread_kind": thread_kind,
        **dict(zip(_NUMBERS, numbers + parts, strict=True)),
    }, at is not None and None not in numbers


class _Reading:
    """``seen`` goes up before a line, a folder or an agent file is looked at, ``done`` when it is understood to its
    end. So a failure on any path leaves them apart, and no path has to report it."""

    def __init__(self, session: str) -> None:
        self.session, self.requests = session, dict[str, Request]()
        self.seen = self.done = 0

    def line(self, line: object, thread_kind: str) -> str | None:
        """The reference of the request it reports, if any. That is kept once, without numbers if two lines differ."""
        item, understood = _request(line, self.session, thread_kind)
        self.seen += 1
        ref = None if item is None else str(item["usage_ref"])
        if item is not None and ref is not None:
            kept = self.requests.setdefault(ref, item)
            if any(kept[name] != item[name] for name in ("model", *_NUMBERS)):
                model = kept["model"] if kept["model"] == item["model"] else "unknown"
                kept.update(dict.fromkeys(_NUMBERS), model=model)
                understood = False
        self.done += understood
        return ref

    def agent_files(self, top: Path, since: float, os_: OsAdapters, late: Callable[[], bool]) -> list[_File]:
        """Time, path and size of the agent files below ``top`` that changed at ``since`` or later, newest first."""
        files, paths = list[_File](), [top]
        try:
            os.lstat(top)
        except FileNotFoundError:
            return []  # most sessions have no agents
        except OSError:
            pass  # it is there, and will fail again below
        self.seen += 1
        while paths and not late():
            path = paths.pop()
            try:
                found = os.lstat(path)
                if stat.S_ISDIR(found.st_mode) or stat.S_ISLNK(found.st_mode):
                    os_.paths.reject_links(path)
                    inside = [path / name for name in os.listdir(path)]
                    self.seen += len(inside)
                    paths += inside
                elif path.match("agent-*.jsonl") and found.st_mtime >= since:
                    files.append((found.st_mtime, str(path), found.st_size))
                    continue  # it is done when it has been read
                self.done += 1
            except (BrainError, OSError):
                continue
        return sorted(files, reverse=True)


def read_turn_requests(
    transcript: object, session: object, prompt: str | None, *, os_: OsAdapters, monotonic_ns: Callable[[], int],
    deadline_ns: int,
) -> tuple[list[Request], str | None]:
    """The requests of the turn ``prompt`` and of the one before, and ``None`` if nothing can be missing, else a word.

    The turn before makes up for a Stop that was lost and for lines written late, so no read position is kept.
    All that was read takes part: a line of an older turn is compared too, and a limit counts if it left something
    unread. Only the last line says that nothing is missing. The word is a hint for people; nothing depends on it.
    """
    def late() -> bool:
        return monotonic_ns() >= deadline_ns

    try:
        path = Path(transcript if isinstance(transcript, str) else "")
        # not a defence: a program that could forge the path can read the file itself. It must be this session's file.
        if not isinstance(session, str) or re.fullmatch(r"[A-Za-z0-9-]+", session) is None or (
            not path.is_absolute() or path.name != f"{session}.jsonl"
        ):
            return [], "file_unreadable"
        if late():
            return [], "over_limit"
        lines, size = _read_end(path, 0, MAIN_BYTES, os_)
    except (BrainError, OSError, ValueError):
        return [], "file_unreadable"
    starts: dict[str | None, int] = {}
    for number, line in enumerate(lines):
        if (turn := _id(_object(line).get("promptId"))) is not None:
            starts.setdefault(turn, number)
    if prompt not in starts:
        return [], "prompt_not_found"
    reading, turns = _Reading(session), list(starts)
    place = turns.index(prompt)
    cut = size > MAIN_BYTES and place < 2  # without a third turn in front, the start of these two may be cut off
    start = starts[turns[max(0, place - 1)]]
    wanted, asked, turn = set[str | None](), False, None
    for number, line in enumerate(lines):
        turn = _id(_object(line).get("promptId")) or turn
        ref = reading.line(line, "main")
        asked |= ref is not None and turn == prompt
        if place < 2 or number >= start:
            wanted.add(ref)

    began = None if cut else _time(_object(lines[start]).get("timestamp"))
    since = datetime.fromisoformat(began).timestamp() if began else 0.0
    left = AGENT_BYTES
    for _, name, seen in reading.agent_files(path.with_suffix("") / "subagents", since, os_, late):
        if left <= 0 or late():
            break
        try:
            lines, size = _read_end(Path(name), seen, left, os_)
        except (BrainError, OSError, ValueError):
            continue
        for line in lines:
            wanted.add(reading.line(line, "subagent"))
        reading.done += size <= left
        left -= size
    found = sorted((item for ref, item in reading.requests.items() if ref in wanted),
                   key=lambda item: (str(item["at"] or ""), str(item["usage_ref"])))
    whole = began is not None and asked and len(found) <= MAX_REQUESTS and reading.done == reading.seen
    word = "over_limit" if cut or left <= 0 or len(found) > MAX_REQUESTS or late() else (
        "not_proven" if asked else "turn_without_request")
    return found[-MAX_REQUESTS:], None if whole else word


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
