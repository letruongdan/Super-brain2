"""Count what ``brain report`` shows (spec 12.1, 12.3).

The unit is a task: however often one task was offered, sent or told about a skill, it counts once in each step. Totals
are counted again from the records, never added up, because one task can be worked on in two tools. Every number is a
correlation, and what cannot be measured is named instead of shown as zero.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.usage_report import UNKNOWN_TOOL, RepoFact, SkillVersion, UsageFacts, Use, UseStep

# One reply carries at most 1 MiB. What is left out is counted in ``omitted``.
MAX_SKILLS = 100
MAX_ROWS_PER_SKILL = 10
MAX_LESSONS = 200
MAX_APPROVALS = 50
MAX_WEEKS = 26
_WEEK = timedelta(days=7)

DEFINITIONS: dict[str, JsonValue] = {
    "unit": "distinct tasks, dated by when the task was prepared or the text was asked for",
    "offered": "the brain put it in the short list of the task",
    "sent": "the brain finished sending the main or full text; a summary alone does not count",
    "sent_without_offer_id": "part of sent: the tool read it without naming the offer, so it is not tied to one",
    "send_unknown": "sending started and the brain does not know that it finished",
    "acknowledged": "the tool confirmed what it received; it does not mean that it was used",
    "declared": "the agent said that it applied it, with the outcome the agent gave the task; this is not evidence",
    "reused": "tasks in another repository or tool than the one that wrote it",
}
NOT_MEASURED: tuple[tuple[str, str], ...] = (
    ("observed_use", "no signal ties what a tool does to a skill it was given"),
    ("lesson_benefit", "needs a comparison between tasks with and without the lesson"),
    ("user_corrections", "the hooks do not pass on what the user writes"),
    ("repeated_errors", "not computed yet"),
    ("tool_error_rate", "not computed yet"),
    ("time_to_green_tests", "not computed yet"),
    ("handoff_quality", "not computed yet"),
    ("tokens_and_time_per_session", "no tool passes them on yet"),
    ("price_drift", "no price list is stored to compare with"),
    ("tasks_worth_a_skill", "nothing records that a task had something to write down"),
)


def build_report(facts: UsageFacts, *, now: datetime, since: datetime | None) -> dict[str, JsonValue]:
    return {
        "label": "correlation",
        "generated_at": _stamp(now),
        "since": None if since is None else _stamp(since),
        "definitions": DEFINITIONS,
        "tasks": {
            "total": len({fact.task_id for fact in facts.tasks}),
            "by_tool": _distinct((fact.tool, fact.task_id) for fact in facts.tasks),
        },
        "skills": _skills(facts, since),
        "lessons": _lessons(facts),
        "approvals": _approvals(facts),
        "cost": {source: _cost(facts, source) for source in ("jev", "session_review")},
        "coverage": _coverage(facts),
        "trend": _trend(facts, now, since),
        "repos": {key: _repo(fact) for key, fact in (facts.repos or {}).items()},
        "not_measured": [{"name": name, "reason": reason} for name, reason in NOT_MEASURED],
    }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _distinct(pairs: Iterable[tuple[str, str]]) -> dict[str, JsonValue]:
    """How many different second values each first value has."""
    counted = Counter(key for key, _ in set(pairs))
    return {key: counted[key] for key in sorted(counted)}


def _tasks(uses: Iterable[Use], step: UseStep, keep: Callable[[Use], bool] = lambda use: True) -> int:
    return len({use.task_id for use in uses if use.step is step and keep(use)})


def _steps(uses: Sequence[Use]) -> dict[str, JsonValue]:
    out: dict[str, JsonValue] = {step.value: _tasks(uses, step) for step in UseStep}
    out["sent_without_offer_id"] = _tasks(uses, UseStep.SENT, lambda use: use.direct)
    return out


def _skill_steps(uses: Sequence[Use]) -> dict[str, JsonValue]:
    outcomes = _distinct((use.outcome, use.task_id) for use in uses if use.step is UseStep.DECLARED)
    said: dict[str, JsonValue] = {name: outcomes.get(name, 0) for name in ("success", "failure", "unknown")}
    return {**_steps(uses), "declared_outcomes": said}


# --- skills ----------------------------------------------------------------------------------------------------------


def _skills(facts: UsageFacts, since: datetime | None) -> dict[str, JsonValue]:
    families: dict[str, list[SkillVersion]] = {}
    for version in sorted(facts.skills, key=lambda item: item.created_at):
        families.setdefault(version.family_id, []).append(version)
    family_of = {version.item: version.family_id for version in facts.skills}
    uses: dict[str, list[Use]] = {key: [] for key in families}
    unlisted = set()
    for use in facts.skill_uses:
        if use.item in family_of:
            uses[family_of[use.item]].append(use)
        else:
            unlisted.add(use.item)
    ranked = sorted(families, key=lambda key: (*(-count for count in _rank(uses[key])), families[key][0].title, key))
    sent = {use.item for use in facts.skill_uses if use.step is UseStep.SENT and use.item in family_of}
    created = Counter(version.author for version in facts.skills if since is None or version.created_at >= since)
    return {
        "total": len(families),
        "items": [_skill(families[key], uses[key]) for key in ranked[:MAX_SKILLS]],
        "omitted": max(0, len(ranked) - MAX_SKILLS),
        "used_but_no_longer_stored": len(unlisted),
        "all": _skill_steps(facts.skill_uses),
        "versions_written_by": {author: created[author] for author in ("agent", "review", "import")},
        "versions_sent": len(sent),
        "versions_sent_and_then_patched": len(sent & _patched(facts)),
    }


def _rank(uses: Sequence[Use]) -> tuple[int, ...]:
    return tuple(_tasks(uses, step) for step in (UseStep.ACKNOWLEDGED, UseStep.SENT, UseStep.OFFERED))


def _patched(facts: UsageFacts) -> set[str]:
    """Versions that somebody wrote a new version of after a task had been sent them."""
    first_sent: dict[str, datetime] = {}
    for use in facts.skill_uses:
        if use.step is UseStep.SENT:
            first_sent[use.item] = min(use.at, first_sent.get(use.item, use.at))
    return {
        version.base for version in facts.skills
        if version.base in first_sent and version.created_at >= first_sent[version.base]
    }


def _skill(versions: Sequence[SkillVersion], uses: Sequence[Use]) -> dict[str, JsonValue]:
    """``versions``, oldest first: the first one says where the skill was written."""
    first, latest = versions[0], versions[-1]
    rows: dict[tuple[str, str, str], list[Use]] = {}
    for use in uses:
        rows.setdefault((use.item, use.repo_id, use.tool), []).append(use)
    ranked = sorted(rows, key=lambda key: (*(-count for count in _rank(rows[key])), key))
    by_item = {version.item: version for version in versions}
    return {
        "skill_id": latest.item.split(".")[0], "title": latest.title, "scope": latest.scope, "state": latest.state,
        "versions": len(versions), "written_by": first.author,
        "origin": {"repo": first.origin_repo, "tool": first.origin_tool},
        **_skill_steps(uses),
        "reused_in_another_repo": _reused(uses, first.origin_repo, lambda use: use.repo_id),
        "reused_in_another_tool": _reused(uses, first.origin_tool, lambda use: use.tool),
        "by_version_repo_and_tool": [
            {
                "skill_id": item.split(".")[0], "revision": by_item[item].revision, "variant": by_item[item].variant,
                "state": by_item[item].state, "repo": repo, "tool": tool, **_skill_steps(rows[item, repo, tool]),
            }
            for item, repo, tool in ranked[:MAX_ROWS_PER_SKILL]
        ],
        "rows_omitted": max(0, len(ranked) - MAX_ROWS_PER_SKILL),
    }


def _reused(uses: Sequence[Use], origin: str | None, place: Callable[[Use], str]) -> JsonValue:
    """``None`` when it is not known where the skill was written, as for an imported one. A read by a tool that is
    not known does not count as reuse."""
    if origin is None:
        return None
    return {
        step.value: _tasks(uses, step, lambda use: place(use) not in (origin, UNKNOWN_TOOL))
        for step in (UseStep.SENT, UseStep.ACKNOWLEDGED)
    }


# --- the rest --------------------------------------------------------------------------------------------------------


def _lessons(facts: UsageFacts) -> dict[str, JsonValue]:
    uses: dict[str, list[Use]] = {fact.lesson_id: [] for fact in facts.lessons}
    for use in facts.lesson_uses:
        uses[use.item].append(use)
    ranked = sorted(facts.lessons, key=lambda fact: (*(-n for n in _rank(uses[fact.lesson_id])), fact.lesson_id))
    states = Counter(fact.state for fact in facts.lessons)
    return {
        "total": len(facts.lessons),
        "by_state": {state: states[state] for state in sorted(states)},
        "items": [
            {
                "lesson_id": fact.lesson_id, "kind": fact.kind, "state": fact.state,
                **_lesson_steps(uses[fact.lesson_id]), "benefit": "not_measured",
            }
            for fact in ranked[:MAX_LESSONS]
        ],
        "omitted": max(0, len(ranked) - MAX_LESSONS),
        "all": _lesson_steps(facts.lesson_uses),
    }


def _lesson_steps(uses: Sequence[Use]) -> dict[str, JsonValue]:
    """An agent has no way to name the offer of a lesson, or to say that it applied one."""
    return {
        step.value: _tasks(uses, step)
        for step in (UseStep.OFFERED, UseStep.SENT, UseStep.SEND_UNKNOWN, UseStep.ACKNOWLEDGED)
    }


def _approvals(facts: UsageFacts) -> dict[str, JsonValue]:
    groups = Counter((fact.action, fact.channel, fact.assurance, fact.risk) for fact in facts.approvals)
    return {
        "total": len(facts.approvals),
        "groups": [
            {"action": action, "channel": channel, "assurance": assurance, "risk": risk, "count": groups[key]}
            for key in sorted(groups) for action, channel, assurance, risk in (key,)
        ],
        "latest": [
            {
                "at": _stamp(fact.at), "action": fact.action, "subject": fact.subject[:200], "risk": fact.risk,
                "channel": fact.channel, "assurance": fact.assurance,
            }
            for fact in sorted(facts.approvals, key=lambda fact: fact.at, reverse=True)[:MAX_APPROVALS]
        ],
    }


def _cost(facts: UsageFacts, source: str) -> dict[str, JsonValue]:
    amounts = [fact.amount for fact in facts.costs if fact.source == source]
    known = [Decimal(amount) for amount in amounts if amount is not None]
    return {
        "calls": len(amounts), "known_calls": len(known), "unknown_calls": len(amounts) - len(known),
        "known_total": format(sum(known, Decimal(0)), "f") if known else None,
    }


def _coverage(facts: UsageFacts) -> dict[str, JsonValue]:
    return {
        "comparable_between_tools": False,
        "events": [
            {
                "repo": fact.repo_id, "tool": fact.tool, "verification": fact.verification, "events": fact.events,
                "sessions": fact.sessions,
            }
            for fact in facts.capture
        ],
        "gaps": [
            {"repo": fact.repo_id, "status": fact.status, "gaps": fact.gaps, "estimated_events": fact.events}
            for fact in facts.gaps
        ],
    }


def _repo(fact: RepoFact) -> dict[str, JsonValue]:
    return {"names": list(fact.names), "automatic_capture": fact.automatic_capture}


def _trend(facts: UsageFacts, now: datetime, since: datetime | None) -> dict[str, JsonValue]:
    """Weeks from Monday, in UTC. A week that the period or today cuts is marked, and is not a whole week."""
    moments = [fact.at for fact in facts.tasks] + [use.at for use in facts.skill_uses]
    if not moments:
        return {"status": "insufficient_data", "weeks": [], "omitted": 0}
    begin = min(moments) if since is None else since
    first, last = _monday(min(moments)), _monday(max(moments))
    starts = [first + _WEEK * number for number in range((last - first) // _WEEK + 1)]
    weeks: list[JsonValue] = []
    whole = 0
    for start in starts[-MAX_WEEKS:]:
        complete = begin <= start and start + _WEEK <= now
        whole += complete
        weeks.append({
            "week": start.date().isoformat(), "complete": complete,
            "tasks": len({fact.task_id for fact in facts.tasks if _monday(fact.at) == start}),
            "skills": _steps([use for use in facts.skill_uses if _monday(use.at) == start]),
        })
    return {
        "status": "ok" if whole >= 2 else "insufficient_data", "weeks": weeks,
        "omitted": max(0, len(starts) - MAX_WEEKS),
    }


def _monday(moment: datetime) -> datetime:
    day = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())


__all__ = ["DEFINITIONS", "MAX_LESSONS", "MAX_ROWS_PER_SKILL", "MAX_SKILLS", "NOT_MEASURED", "build_report"]
