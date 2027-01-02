"""What ``brain dashboard`` may show: the listed fields of the answers of the brain, and nothing else of them.

Each ``view_*`` takes one whole answer and keeps what is named here. A command, an error text, an id, a path or the
text of a skill is in no view, so it cannot reach the page. A field that is missing or has another shape makes the whole
answer unreadable: a number that nobody knows is never shown as 0.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.visible_text import visible_text
from superbrain.domain.cost_report import COUNTS

MAX_NAME = 80
MAX_TOP_SKILLS = 8
MAX_WEEKS = 8
STEPS = ("offered", "sent", "acknowledged")


def _bad() -> BrainError:
    return BrainError(ErrorCode.INTEGRITY_FAILURE, "answer with an unknown shape")


def _map(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise _bad()
    return value


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        raise _bad()
    return [_map(item) for item in value]


def _count(source: Mapping[str, Any], name: str) -> int:
    value = source.get(name)
    if type(value) is not int or value < 0:
        raise _bad()
    return value


def _given(source: Mapping[str, Any], name: str) -> Any:
    """For a field that may be ``None``: a missing one says something else."""
    if name not in source:
        raise _bad()
    return source[name]


def _name(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise _bad()
    shown = visible_text(value, keep="")
    return shown if len(shown) <= MAX_NAME else shown[: MAX_NAME - 1] + "…"


def _flag(source: Mapping[str, Any], name: str) -> bool:
    value = source.get(name)
    if type(value) is not bool:
        raise _bad()
    return value


def _moment(value: Any) -> datetime:
    try:
        found = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        found = None
    if found is None or found.tzinfo is None:
        raise _bad()
    return found


# --- use -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Steps:
    """Tasks, counted once each. ``declared`` is what an agent said; ``None`` where an agent has no way to say it.
    ``send_unknown``: sending started, and the brain does not know that it finished."""

    offered: int
    sent: int
    acknowledged: int
    declared: int | None
    send_unknown: int = 0


@dataclass(frozen=True)
class UseView:
    tasks: int
    tasks_by_tool: tuple[tuple[str, int], ...]
    weeks: tuple[tuple[str, bool, int], ...]
    skills: int
    skills_read: int
    skills_read_at_least: bool
    skill_steps: Steps
    top_skills: tuple[tuple[str, Steps], ...]
    lessons: int
    lessons_by_state: tuple[tuple[str, int], ...]
    lesson_steps: Steps
    gaps: int
    gaps_at_least: bool
    repos_off: int
    repos_omitted: int = 0


def _steps(source: Mapping[str, Any], *, declared: bool = True) -> Steps:
    offered, sent, acknowledged = (_count(source, name) for name in STEPS)
    said = _count(source, "declared") if declared else None
    return Steps(offered, sent, acknowledged, said, _count(source, "send_unknown"))


def _pairs(value: Any) -> tuple[tuple[str, int], ...]:
    counts = _map(value)
    return tuple((_name(key), _count(counts, key)) for key in counts)


def view_use(answer: Mapping[str, Any]) -> UseView:
    tasks, skills, lessons, coverage = (
        _map(answer.get(name)) for name in ("tasks", "skills", "lessons", "coverage"))
    items = [(_name(item.get("title")), _steps(item)) for item in _rows(skills.get("items"))]
    used = [item for item in items if item[1].offered or item[1].sent or item[1].send_unknown]
    return UseView(
        tasks=_count(tasks, "total"), tasks_by_tool=_pairs(tasks.get("by_tool")),
        weeks=tuple(
            (_name(week.get("week")), _flag(week, "complete"), _count(week, "tasks"))
            for week in _rows(_map(answer.get("trend")).get("weeks"))[-MAX_WEEKS:]
        ),
        skills=_count(skills, "total"),
        skills_read=sum(steps.acknowledged > 0 for _, steps in items),
        # the most used come first, so one that was left out was read only if the last one shown was used
        skills_read_at_least=_count(skills, "omitted") > 0 and len(used) == len(items),
        skill_steps=_steps(_map(skills.get("all"))), top_skills=tuple(used[:MAX_TOP_SKILLS]),
        lessons=_count(lessons, "total"), lessons_by_state=_pairs(lessons.get("by_state")),
        lesson_steps=_steps(_map(lessons.get("all")), declared=False),
        # a gap is missing until it is closed, also one that the hook itself reported
        gaps=sum(_count(gap, "gaps") for gap in _rows(coverage.get("gaps")) if _name(gap.get("status")) != "closed"),
        gaps_at_least=_count(coverage, "gaps_omitted") > 0,
        repos_off=sum(not _flag(_map(repo), "automatic_capture") for repo in _map(answer.get("repos")).values()),
        repos_omitted=_count(answer, "repos_omitted"),
    )


# --- sessions --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSessions:
    """``known``: whether the brain can tell from what this tool passes on how a command ended. If so, ``sessions`` are
    those that ended and were read; ``not_read`` ended too. If not, ``sessions`` are all it has seen."""

    tool: str
    known: bool
    sessions: int
    still_open: int = 0
    ended_with_0: int = 0
    failed: int = 0
    no_outcome: int = 0
    missing_records: int = 0
    not_read: int = 0
    unreadable: int = 0


@dataclass(frozen=True)
class SessionsView:
    tools: tuple[ToolSessions, ...]
    groups_omitted: int
    repeated_errors: int
    older_not_listed: int
    without_a_session: int = 0


_SESSION_COUNTS = {
    "sessions": "sessions", "still_open": "still_open", "ended_with_0": "ended_with_0", "failed": "failed",
    "no_outcome": "no_outcome", "missing_records": "sessions_with_missing_records", "not_read": "not_read",
    "unreadable": "unreadable",
}


def view_sessions(answer: Mapping[str, Any]) -> SessionsView:
    coverage = _map(answer.get("coverage"))
    known: dict[str, dict[str, int]] = {}
    for group in _rows(answer.get("groups")):
        sums = known.setdefault(_name(group.get("tool")), dict.fromkeys(_SESSION_COUNTS, 0))
        for field, name in _SESSION_COUNTS.items():
            sums[field] += _count(group, name)
    unknown: dict[str, int] = {}
    for item in _rows(coverage.get("unavailable")):
        tool = _name(item.get("tool"))
        unknown[tool] = unknown.get(tool, 0) + _count(item, "sessions")
    return SessionsView(
        tools=(
            *(ToolSessions(tool, True, **known[tool]) for tool in sorted(known)),
            *(ToolSessions(tool, False, unknown[tool]) for tool in sorted(unknown)),
        ),
        groups_omitted=_count(answer, "groups_omitted"),
        repeated_errors=len(_rows(answer.get("repeated_errors"))) + _count(answer, "repeated_errors_omitted"),
        older_not_listed=_count(coverage, "older_sessions_not_listed"),
        without_a_session=_count(coverage, "notifications_without_a_session"),
    )


# --- tokens ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tokens:
    """``known`` is ``None`` when no request gave the number. ``missing`` requests did not give it."""

    known: int | None
    missing: int


@dataclass(frozen=True)
class ModelCost:
    tool: str
    model: str
    requests: int
    tokens: Mapping[str, Tokens]


@dataclass(frozen=True)
class CostView:
    models: tuple[ModelCost, ...]
    incomplete_by_tool: tuple[tuple[str, int], ...]
    groups_omitted: int
    stopped_early: bool
    not_reconciled: int = 0
    no_duplicate_check: int = 0
    restored: bool = False


def view_cost(answer: Mapping[str, Any]) -> CostView:
    """The repositories of one tool and model are added up. Two tools never are: they count different things."""
    found: dict[tuple[str, str], tuple[int, dict[str, Tokens]]] = {}
    for group in _rows(answer.get("groups")):
        key = (_name(group.get("tool")), _name(group.get("model")))
        requests, sums = found.get(key, (0, dict.fromkeys(COUNTS, Tokens(None, 0))))
        sums = {name: _add(sums[name], _map(group.get(name))) for name in COUNTS}
        found[key] = (requests + _count(group, "requests"), sums)
    groups, tools, coverage = _rows(answer.get("groups")), _rows(answer.get("tools")), _map(answer.get("coverage"))
    return CostView(
        models=tuple(ModelCost(tool, model, *found[tool, model]) for tool, model in sorted(found)),
        incomplete_by_tool=tuple(
            (_name(tool.get("tool")), number) for tool in tools if (number := _count(tool, "incomplete_records"))),
        groups_omitted=_count(answer, "groups_omitted"),
        stopped_early=_given(coverage, "stopped_by") is not None,
        not_reconciled=sum(_count(group, "not_reconciled") for group in groups),
        no_duplicate_check=sum(_count(group, "no_duplicate_check") for group in groups),
        restored=_flag(coverage, "restored"),
    )


def _add(so_far: Tokens, more: Mapping[str, Any]) -> Tokens:
    missing = so_far.missing + _count(more, "unknown_requests")
    if _given(more, "known_total") is None:
        return Tokens(so_far.known, missing)
    return Tokens((so_far.known or 0) + _count(more, "known_total"), missing)


# --- the brain itself ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StatusView:
    """``doctor_checks``: how many checks ended with each status, then those that did not pass, by name."""

    doctor_at: datetime | None
    doctor_checks: tuple[tuple[str, int], ...]
    doctor_not_passed: tuple[tuple[str, str], ...]
    backup_store_at: datetime | None
    backup_policy_at: datetime | None
    waiting_settings: int
    waiting_skills: int


def view_status(answer: Mapping[str, Any]) -> StatusView:
    doctor, backups, waiting = _given(answer, "doctor"), _map(answer.get("backups")), _map(answer.get("waiting"))
    checks = [] if doctor is None else [
        (_name(check.get("name")), _name(check.get("status"))) for check in _rows(_map(doctor).get("checks"))]
    statuses = [status for _, status in checks]

    def made(kind: str) -> datetime | None:
        at = _given(backups, kind)
        return None if at is None else _moment(at)

    return StatusView(
        doctor_at=None if doctor is None else _moment(_map(doctor).get("recorded_at")),
        doctor_checks=tuple((status, statuses.count(status)) for status in sorted(set(statuses))),
        doctor_not_passed=tuple(check for check in checks if check[1] != "PASS"),
        backup_store_at=made("store"), backup_policy_at=made("policy"),
        waiting_settings=_count(waiting, "settings"), waiting_skills=_count(waiting, "skills"),
    )


# --- what the hooks left beside the brain ----------------------------------------------------------------------------


@dataclass(frozen=True)
class CaptureView:
    """Read from the folder of the owner's profile, also while the brain is closed. What is not ``readable`` may be
    more than the number beside it."""

    queued: int
    oldest_queued_at: datetime | None
    queue_readable: bool
    hook_errors: int
    log_readable: bool


@dataclass(frozen=True)
class Part:
    """The newest answer of one section, or ``None`` before the first; ``error`` is what the last try ended with."""

    view: Any = None
    read_at: datetime | None = None
    error: str | None = None


Viewer = Callable[[Mapping[str, Any]], object]

__all__ = [
    "STEPS", "CaptureView", "CostView", "ModelCost", "Part", "SessionsView", "StatusView", "Steps", "Tokens",
    "ToolSessions", "UseView", "Viewer", "view_cost", "view_sessions", "view_status", "view_use",
]
