"""What ``brain report sessions`` reads from the stores: captured commands by session, not yet judged (spec 12.4)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from superbrain.ports.lesson_store import CapturedCall, CapturedGap


@dataclass(frozen=True)
class CapturedSession:
    repo_id: str
    tool: str
    calls: tuple[CapturedCall, ...]
    gaps: tuple[CapturedGap, ...]


@dataclass(frozen=True)
class Origin:
    """The session a skill or a lesson was first written in."""

    kind: str
    """``skill`` or ``lesson``."""
    item: str
    title: str
    """Empty for a lesson."""
    repo_id: str
    session_ref: str
    at: datetime


@dataclass(frozen=True)
class SessionFacts:
    sessions: tuple[CapturedSession, ...] = ()
    not_read: int = 0
    """Notifications in the period, older than those in ``sessions``, that were left out to keep the answer quick."""
    unusable: Mapping[tuple[str, str], int] | None = None
    """By repository and tool: sessions whose notifications do not say how a command ended."""
    origins: tuple[Origin, ...] = ()
    repos: Mapping[str, tuple[str, ...]] | None = None
    """The names of each repository of the owner that is captured now."""
    repos_not_captured: int = 0


class SessionFactsPort(Protocol):
    def read_sessions(self, owner_id: str, since: datetime | None) -> SessionFacts:
        """The newest notifications of one owner. A repository that is not captured now is left out."""
        ...


__all__ = ["CapturedSession", "Origin", "SessionFacts", "SessionFactsPort"]
