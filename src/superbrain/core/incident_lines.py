"""Telling the incident log's own lines apart from anything else that may stand in a log file (spec 13)."""

from __future__ import annotations

import json
import re

__all__ = ["unproven_log_text"]

_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_LOCATION = re.compile(r"[A-Za-z_?][A-Za-z0-9_.]* line [0-9]+ in [A-Za-z0-9_.<>]+")
_ERROR = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?: (?:errno|winerror)=-?[0-9]+)*(?: SQLITE_[A-Z_]+)?")
_TEXT_FIELDS = {
    "time": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}\.[0-9]{3}Z"),
    "level": re.compile(r"DEBUG|INFO|WARNING|ERROR|CRITICAL"),
    "logger": re.compile(r"superbrain[a-z0-9_.]*"),
    "tool": re.compile(r"[a-z_]{1,64}"),
    "request": re.compile(_UUID),
    "job": re.compile(_UUID),
    "job_kind": re.compile(r"[a-z0-9_.]{1,64}"),
    "thread": re.compile(r"MainThread|superbrain-[a-z0-9-]{1,60}|doctor-worker-[0-9a-f]{8}"),
    "correlation": re.compile(rf"{_UUID}|sha256:[0-9a-f]{{12}}"),
}
_NUMBER_FIELDS = frozenset({"pid", "count"})


def _is_locations(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and _LOCATION.fullmatch(v) for v in value)


def _is_failure(value: object, *, nested: bool = False) -> bool:
    if not isinstance(value, dict) or value.keys() != ({"error", "frames"} | (set() if nested else {"causes"})):
        return False
    if not (isinstance(value["error"], str) and _ERROR.fullmatch(value["error"]) and _is_locations(value["frames"])):
        return False
    causes = value.get("causes", [])
    return isinstance(causes, list) and all(_is_failure(item, nested=True) for item in causes)


def _free_text(line: bytes) -> str | None:
    """The message of an incident record whose other parts each match a strict pattern; ``None`` for any other line."""
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(record, dict):
        return None
    for key, value in record.items():
        if key in _TEXT_FIELDS:
            known = isinstance(value, str) and _TEXT_FIELDS[key].fullmatch(value) is not None
        elif key in _NUMBER_FIELDS:
            known = type(value) is int
        elif key == "failure":
            known = _is_failure(value)
        elif key == "logged_from":
            known = _is_locations(value)
        else:
            known = key == "message" and isinstance(value, str)
        if not known:
            return None
    # A repeated key would show the parser one value and the reader of the file another.
    if json.dumps(record, ensure_ascii=True).encode("ascii") != line:
        return None
    return str(record.get("message", ""))


def unproven_log_text(data: bytes) -> bytes:
    """What the privacy rescan must read in a log: every foreign line whole, and the messages of our own records.

    Code locations and exception names look like random secrets to it, and are neither input nor content.
    """
    foreign: list[bytes] = []
    own: dict[str, None] = {}
    for line in data.split(b"\n"):
        text = _free_text(line)
        if text is None:
            foreign.append(line)
        else:
            own[text] = None
    return b"\n".join([*foreign, *(text.encode("utf-8", errors="replace") for text in own)]).strip(b"\n")
