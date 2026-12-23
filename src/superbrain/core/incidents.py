"""Failure records that say where to fix, without repeating what the failing code was handling (spec 13, 14.2).

A record carries exception types, stable codes, and code locations (module, line, function) along the cause chain.
It never carries exception text, arguments or local values: those may hold paths, prompts or secrets. The source line a
location names holds the message.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import sys
import uuid
from collections import deque
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from types import FrameType, TracebackType

from superbrain.core.errors import BrainError, ErrorCode, describe_exception
from superbrain.core.jsonvalue import JsonValue

__all__ = [
    "PACKAGE_LOGGER",
    "code_location",
    "current_scope",
    "describe_failure",
    "failure_summary",
    "incident_scope",
    "log_failure",
    "logged_suppress",
    "note_error_reply",
    "note_settled_reply",
    "print_failure_detail",
    "safe_reference",
    "without_code_locations",
]

PACKAGE_LOGGER = "superbrain"
_LOGGER = logging.getLogger(__name__)
# Without a sink (client processes) these records go nowhere, instead of to logging's bare stderr fallback.
_LOGGER.addHandler(logging.NullHandler())

_MAX_FRAMES = 24
_MAX_CAUSES = 8
_MAX_CALLERS = 8
_FAULT_CODES = frozenset({
    ErrorCode.COMMIT_OUTCOME_UNKNOWN, ErrorCode.INSECURE_PERMISSIONS, ErrorCode.INTEGRITY_FAILURE,
    ErrorCode.IO_ERROR, ErrorCode.POLICY_UNAVAILABLE, ErrorCode.STORAGE_FULL,
})
"""Refusals that point at the brain or its host rather than at the caller's request."""

# Exactly what ``_frame_label`` and the logger name produce: identifiers from this program, never data.
_LOCATION_RE = re.compile(
    rb'"[A-Za-z_][A-Za-z0-9_.]* line [0-9]+ in [A-Za-z0-9_.<>]+"'
    rb'|"logger": "' + PACKAGE_LOGGER.encode() + rb'[a-z0-9_.]*"'
)

_scope: ContextVar[Mapping[str, str] | None] = ContextVar("superbrain_incident_scope", default=None)


def _frame_label(frame: FrameType, lineno: int | None) -> str:
    module = frame.f_globals.get("__name__")
    return f"{module if isinstance(module, str) else '?'} line {lineno or 0} in {frame.f_code.co_qualname}"


def _frames(tb: TracebackType | None) -> list[JsonValue]:
    kept: deque[JsonValue] = deque(maxlen=_MAX_FRAMES)
    while tb is not None:
        kept.append(_frame_label(tb.tb_frame, tb.tb_lineno))
        tb = tb.tb_next
    return list(kept)


def _next_cause(exc: BaseException) -> BaseException | None:
    if isinstance(exc, BaseExceptionGroup):
        first: BaseException = exc.exceptions[0]
        return first
    # ``raise ... from None`` hides the context from readers of the message; the location is still the lead.
    return exc.__cause__ or exc.__context__


def describe_failure(exc: BaseException) -> dict[str, JsonValue]:
    """``{"error", "frames", "causes"}`` for ``exc``: outermost call first, then each underlying exception."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    link: BaseException | None = exc
    while link is not None and id(link) not in seen and len(chain) <= _MAX_CAUSES:
        seen.add(id(link))
        chain.append(link)
        link = _next_cause(link)
    parts: list[dict[str, JsonValue]] = [
        {"error": describe_exception(item), "frames": _frames(item.__traceback__)} for item in chain
    ]
    return {**parts[0], "causes": list(parts[1:])}


def failure_summary(exc: BaseException) -> str:
    """One line for a console: the error, where it was raised, and the deepest cause with its place."""
    details = describe_failure(exc)
    causes = details["causes"]
    picked = [details]
    if isinstance(causes, list) and causes and isinstance(causes[-1], dict):
        picked.append(causes[-1])
    texts: list[str] = []
    for item in picked:
        frames = item["frames"]
        texts.append(f"{item['error']} at {frames[-1] if isinstance(frames, list) and frames else 'unknown'}")
    return " caused by ".join(texts)


def print_failure_detail(*, always: bool = False) -> None:
    """Add where the error being handled came from below its stable code, for a person at a terminal.

    Scripts read stderr as exactly one code, so a redirected stderr gets the detail only with ``always``.
    """
    failure = sys.exc_info()[1]
    if failure is not None:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            if not always and not sys.stderr.isatty():
                return
            sys.stderr.write(f"detail: {failure_summary(failure)}\n")
            sys.stderr.flush()


def code_location(depth: int = 1) -> list[JsonValue]:
    """The package's own callers of this function, outermost first, skipping ``depth`` frames and this module."""
    kept: deque[JsonValue] = deque(maxlen=_MAX_CALLERS)
    frame: FrameType | None = sys._getframe(depth)
    while frame is not None and len(kept) < _MAX_CALLERS:
        module = frame.f_globals.get("__name__")
        if isinstance(module, str) and module.startswith(f"{PACKAGE_LOGGER}.") and module != __name__:
            kept.appendleft(_frame_label(frame, frame.f_lineno))
        frame = frame.f_back
    return list(kept)


def without_code_locations(data: bytes) -> bytes:
    """``data`` with the locations blanked: long code names look like random secrets to the privacy rescan."""
    return _LOCATION_RE.sub(b'"location"', data)


def safe_reference(value: str) -> str:
    """A caller-chosen id as it may be logged: itself when it is a UUID, else a short digest that can be matched."""
    with contextlib.suppress(ValueError):
        return str(uuid.UUID(value))
    return "sha256:" + hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]


@contextlib.contextmanager
def incident_scope(**fields: str | None) -> Iterator[None]:
    """Attach static or id-only ``fields`` to every record this thread logs inside the block."""
    token = _scope.set({**current_scope(), **{k: v for k, v in fields.items() if v is not None}})
    try:
        yield
    finally:
        _scope.reset(token)


def current_scope() -> Mapping[str, str]:
    return _scope.get() or {}


def log_failure(phase: str, *, level: int = logging.ERROR) -> None:
    """Record the exception being handled right now; ``phase`` is a static name for what was being attempted."""
    _LOGGER.log(level, "failure handled (phase=%s)", phase)


@contextlib.contextmanager
def logged_suppress(phase: str) -> Iterator[None]:
    """``contextlib.suppress(Exception)`` that leaves a record."""
    try:
        yield
    except Exception:  # noqa: BLE001 - recorded, then dropped like the caller asked
        log_failure(phase)


def note_error_reply(error: BrainError) -> None:
    """Record an error envelope at the moment it is built, with the original exception when one is being handled."""
    active = sys.exc_info()[1]
    if active is not None and not isinstance(active, BrainError):
        level = logging.ERROR
    else:
        level = logging.WARNING if error.code in _FAULT_CODES else logging.INFO
    _LOGGER.log(level, "error reply built (code=%s)", error.code.value)


def note_settled_reply(request: str, response: Mapping[str, JsonValue]) -> None:
    """Record the error a waiting caller was actually given, including one chosen by the deadline arbiter."""
    error = response.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if code is not None:
        with incident_scope(request=request):
            _LOGGER.info("request settled with an error (code=%s)", code)
