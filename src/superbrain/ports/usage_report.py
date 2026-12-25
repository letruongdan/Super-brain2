"""What ``brain report`` reads from the two stores: flat records, not yet counted (spec 12.1, 12.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

UNKNOWN_TOOL = "unknown"
"""The identity that made a call is no longer in the policy store, so neither is the name of its tool."""


class UseStep(StrEnum):
    """How far one skill or lesson got in one task. Each step is recorded by itself and none implies the next."""

    OFFERED = "offered"
    SENT = "sent"
    SEND_UNKNOWN = "send_unknown"
    """The brain started to send the text and does not know that it finished."""
    ACKNOWLEDGED = "acknowledged"
    DECLARED = "declared"


@dataclass(frozen=True)
class TaskFact:
    """The brain prepared this task for this tool, once per call."""

    task_id: str
    repo_id: str
    tool: str
    at: datetime


@dataclass(frozen=True)
class Use:
    step: UseStep
    item: str
    """``skill_id.revision_epoch.revision`` or a lesson id."""
    task_id: str
    repo_id: str
    tool: str
    at: datetime
    """When the task was prepared, or for a read, when the text was asked for."""
    direct: bool = False
    """A read that names no offer (F106), so it cannot be tied to one."""
    outcome: str = ""
    """Only ``declared``: what the agent said about the task, ``success``, ``failure`` or ``unknown``."""


@dataclass(frozen=True)
class SkillVersion:
    item: str
    family_id: str
    variant: str
    revision: int
    title: str
    scope: str
    state: str
    """As stored, except ``revoked`` and ``quarantined``, which the policy store decides, and ``replaced`` for an active
    version that is not the ``head``."""
    head: bool
    """The approved version of its variant that is in use, for the owner or for one repository."""
    author: str
    """``agent``, ``review`` or ``import``."""
    created_at: datetime
    base: str | None
    origin_repo: str | None
    """The repository it was written in, also after it was shared; ``None`` when that is not known."""
    origin_tool: str | None


@dataclass(frozen=True)
class LessonFact:
    lesson_id: str
    kind: str
    state: str


@dataclass(frozen=True)
class ApprovalFact:
    at: datetime
    action: str
    subject: str
    risk: str
    channel: str
    assurance: str


@dataclass(frozen=True)
class CostFact:
    source: str
    """``jev`` or ``session_review``."""
    at: datetime
    amount: str | None
    """A decimal number, or ``None`` when what the call cost is not known."""


@dataclass(frozen=True)
class CaptureFact:
    repo_id: str
    tool: str
    verification: str
    events: int
    sessions: int


@dataclass(frozen=True)
class GapFact:
    repo_id: str | None
    status: str
    gaps: int
    events: int
    """An estimate made by the side that saw the gap."""


@dataclass(frozen=True)
class RepoFact:
    names: tuple[str, ...]
    automatic_capture: bool


@dataclass(frozen=True)
class UsageFacts:
    tasks: tuple[TaskFact, ...] = ()
    first_task: datetime | None = None
    """When the first task ever was prepared, also when that is before ``since``."""
    skills: tuple[SkillVersion, ...] = ()
    skill_uses: tuple[Use, ...] = ()
    lessons: tuple[LessonFact, ...] = ()
    lesson_uses: tuple[Use, ...] = ()
    approvals: tuple[ApprovalFact, ...] = ()
    costs: tuple[CostFact, ...] = ()
    capture: tuple[CaptureFact, ...] = ()
    gaps: tuple[GapFact, ...] = ()
    repos: Mapping[str, RepoFact] | None = None


class UsageFactsPort(Protocol):
    def read_facts(self, owner_id: str, since: datetime | None) -> UsageFacts:
        """Everything of one owner, as one moment of each store saw it. ``skills`` and ``lessons`` are never cut by
        ``since``."""
        ...


__all__ = [
    "UNKNOWN_TOOL", "ApprovalFact", "CaptureFact", "CostFact", "GapFact", "LessonFact", "RepoFact", "SkillVersion",
    "TaskFact", "Use", "UseStep", "UsageFacts", "UsageFactsPort",
]
