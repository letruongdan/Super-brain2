"""What ``brain report sessions`` reads from the stores, in short calls (spec 12.4).

The text of a notification is one file each, and opening thousands of them takes too long for the thread that every
agent waits for. So one call lists the sessions, and one more call each time reads a part of one session.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Generic, Protocol, TypeVar

from superbrain.ports.lesson_store import CapturedCall
from superbrain.ports.usage_report import SkillVersion

T = TypeVar("T")


@dataclass(frozen=True)
class SessionHead:
    repo_id: str
    tool: str
    stream: str
    session_ref: str
    first_at: str
    last_at: str
    """Of any notification, also one that is not usable."""
    usable: int
    """Notifications about a shell command or a file edit, when the sessions were listed."""
    last_place: int
    """Place in the stream of its last notification. What comes later was not there when the sessions were listed."""
    holes: tuple[tuple[int, int], ...]
    """First and last place in the stream of what is lost and may belong to this session."""


@dataclass(frozen=True)
class Origin:
    """A skill or lesson in use, and the session it was first written in."""

    kind: str
    """``skill`` or ``lesson``."""
    item: str
    title: str
    """Empty for a lesson, and for a skill until it is looked up in ``SessionOverview.skills``."""
    repo_id: str
    session_ref: str
    offered_at: str | None
    """When it was first offered in that repository. Before that it could not have helped."""


@dataclass(frozen=True)
class SessionOverview:
    sessions: tuple[SessionHead, ...] = ()
    """Newest first, whole sessions that had a notification in the period."""
    older_sessions: int = 0
    without_session: int = 0
    """Notifications that name no session."""
    origins: tuple[Origin, ...] = ()
    """Of every skill, also one no longer in use, and of the lessons in use."""
    skills: tuple[SkillVersion, ...] = ()
    repos: Mapping[str, tuple[str, ...]] | None = None
    repos_not_captured: int = 0


@dataclass(frozen=True)
class SessionPart(Generic[T]):
    calls: tuple[T, ...]
    """In order. Fewer than there are when time runs out, but at least one if there is one."""
    more: bool


class SessionFactsPort(Protocol):
    def list_sessions(self, owner_id: str, since: datetime | None) -> SessionOverview:
        """Only repositories of the owner that are captured now."""
        ...

    def read_part(
        self, owner_id: str, stream: str, session_ref: str, after: int, reduce: Callable[[CapturedCall], T]
    ) -> SessionPart[T]:
        """The usable notifications of one session after a place in its stream, each one as ``reduce`` leaves it. The
        time that ``reduce`` takes counts against the limit."""
        ...


__all__ = ["Origin", "SessionFactsPort", "SessionHead", "SessionOverview", "SessionPart"]
