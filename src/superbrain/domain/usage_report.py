"""Count what ``brain report`` shows (spec 12.1, 12.3).

The unit is a task: however often one task was offered, sent or told about a skill, it counts once in each step. Totals
are counted again from the records, never added up, because one task can be worked on in two tools. Every number is a
correlation, and what cannot be measured is named instead of shown as zero.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TypeVar

from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.usage_report import UNKNOWN_TOOL, SkillVersion, UsageFacts, Use, UseStep

# One reply carries at most 1 MiB and no list longer than 1,024. Every list that can grow is cut to one of these, and
# what is left out is counted next to it. When the names are so long that this is not enough, all of them are halved.
MAX_SKILLS = 100
MAX_ROWS_PER_SKILL = 10
MAX_LESSONS = 200
MAX_APPROVALS = 50
MAX_COVERAGE = 200
MAX_REPOS = 200
MAX_REPO_NAMES = 5
MAX_WEEKS = 26
MAX_SUBJECT = 200
MAX_BYTES = 900_000
_MAX_HALVINGS = 5
_WEEK = timedelta(days=7)
_T = TypeVar("_T")
_MOST_USABLE = ("active", "dormant", "replaced", "pending_approval", "quarantined", "revoked", "rejected")

DEFINITIONS: dict[str, JsonValue] = {
    "unit": "distinct tasks, dated by when the task was prepared or the text was asked for",
    "offered": "the brain put it in the short list of the task",
    "sent": "the brain finished sending the main or full text; a summary alone does not count",
    "sent_without_offer_id": "part of sent: the tool read it without naming the offer, so it is not tied to one",
    "send_unknown": "sending started and the brain does not know that it finished",
    "acknowledged": "the tool confirmed what it received; it does not mean that it was used",
    "declared": "the agent said that it applied it, with the outcome the agent gave the task; this is not evidence",
    "reused": "tasks in another repository or tool than the one that wrote it",
    "skill_state": "name, scope and state of one version: the first there is of active, dormant, replaced, waiting,"
    " blocked and refused, and of those the original variant; versions_by_state has all of them",
    "replaced": "still allowed, but not the version of its variant that is in use",
    "patched": "a version of the same variant, written from the one that was sent, later than that, and approved",
}
NOT_MEASURED: tuple[tuple[str, str], ...] = (
    ("observed_use", "no signal ties what a tool does to a skill it was given"),
    ("lesson_benefit", "needs a comparison between tasks with and without the lesson"),
    ("user_corrections", "the hooks do not pass on what the user writes"),
    ("repeated_errors", "see brain report sessions"),
    ("tool_error_rate", "for commands, see brain report sessions; no tool passes on the others in a usable form"),
    ("time_to_green_tests", "for any check, see brain report sessions"),
    ("handoff_quality", "not computed yet"),
    ("tokens_and_time_per_session", "for the tokens of Codex, see brain report cost; time is not computed"),
    ("price_drift", "no price list is stored to compare with"),
    ("tasks_worth_a_skill", "nothing records that a task had something to write down"),
)


def build_report(facts: UsageFacts, *, now: datetime, since: datetime | None) -> dict[str, JsonValue]:
    for halvings in range(_MAX_HALVINGS):
        report = _build(facts, now, since, 2**halvings)
        if len(json.dumps(report)) <= MAX_BYTES:
            return report
    return _build(facts, now, since, 2**_MAX_HALVINGS)


def _cut(items: Sequence[_T], most: int, share: int) -> tuple[Sequence[_T], int]:
    """What is shown, and how many are not."""
    shown = items[:max(1, most // share)]
    return shown, len(items) - len(shown)


def _build(facts: UsageFacts, now: datetime, since: datetime | None, share: int) -> dict[str, JsonValue]:
    repos, repos_omitted = _repos(facts, share)
    return {
        "label": "correlation",
        "generated_at": _stamp(now),
        "since": None if since is None else _stamp(since),
        "definitions": DEFINITIONS,
        "tasks": {
            "total": len({fact.task_id for fact in facts.tasks}),
            "by_tool": {**_distinct((fact.tool, fact.task_id) for fact in facts.tasks)},
        },
        "skills": _skills(facts, since, share),
        "lessons": _lessons(facts, share),
        "approvals": _approvals(facts, share),
        "cost": {source: _cost(facts, source) for source in ("jev", "session_review")},
        "coverage": _coverage(facts, share),
        "trend": _trend(facts, now, since),
        "repos": repos,
        "repos_omitted": repos_omitted,
        "not_measured": [{"name": name, "reason": reason} for name, reason in NOT_MEASURED],
    }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _distinct(pairs: Iterable[tuple[str, str]]) -> dict[str, int]:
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


def _split(item: str) -> tuple[str, int, int]:
    """The id of a skill may have dots of its own."""
    skill_id, epoch, revision = item.rsplit(".", 2)
    return skill_id, int(epoch), int(revision)


def _oldest_first(versions: Sequence[SkillVersion]) -> list[SkillVersion]:
    return sorted(versions, key=lambda item: (item.created_at, *_split(item.item)[1:], item.item))


def _skills(facts: UsageFacts, since: datetime | None, share: int) -> dict[str, JsonValue]:
    families: dict[str, list[SkillVersion]] = {}
    for version in _oldest_first(facts.skills):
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
    shown, omitted = _cut(ranked, MAX_SKILLS, share)
    return {
        "total": len(families),
        "items": [_skill(families[key], uses[key], share) for key in shown],
        "omitted": omitted,
        "used_but_no_longer_stored": len(unlisted),
        "all": _skill_steps(facts.skill_uses),
        "versions_written_by": {author: created[author] for author in ("agent", "review", "import")},
        "versions_sent": len(sent),
        "versions_sent_and_then_patched": len(sent & _patched(facts)),
    }


def _rank(uses: Sequence[Use]) -> tuple[int, ...]:
    return tuple(_tasks(uses, step) for step in (UseStep.ACKNOWLEDGED, UseStep.SENT, UseStep.OFFERED))


def _patched(facts: UsageFacts) -> set[str]:
    """Versions that a task was sent and that were then patched. A proposal that waits or was refused is no patch."""
    first_sent: dict[str, datetime] = {}
    for use in facts.skill_uses:
        if use.step is UseStep.SENT:
            first_sent[use.item] = min(use.at, first_sent.get(use.item, use.at))
    variants = {version.item: version.variant for version in facts.skills}
    return {
        version.base for version in facts.skills
        if version.base in first_sent and variants.get(version.base) == version.variant
        and version.created_at >= first_sent[version.base]
        and version.state in ("active", "replaced", "dormant")
    }


def _current(versions: Sequence[SkillVersion]) -> SkillVersion:
    """The version that speaks for the skill: the most usable one, then the original variant, because each repository
    pins its own, then the shared one, then the newest."""
    return min(enumerate(versions), key=lambda pair: (
        _MOST_USABLE.index(pair[1].state), pair[1].variant != versions[0].variant, pair[1].scope != "owner", -pair[0],
    ))[1]


def skills_in_use(versions: Sequence[SkillVersion]) -> dict[str, str]:
    """The title of each skill with an active version, by family, for another report that has to say the same."""
    families: dict[str, list[SkillVersion]] = {}
    for version in _oldest_first(versions):
        families.setdefault(version.family_id, []).append(version)
    named = {key: _current(found) for key, found in families.items()}
    return {key: version.title for key, version in named.items() if version.state == "active"}


def _skill(versions: Sequence[SkillVersion], uses: Sequence[Use], share: int) -> dict[str, JsonValue]:
    """``versions``, oldest first: the first one says where the skill was written."""
    first, current = versions[0], _current(versions)
    states = Counter(version.state for version in versions)
    rows: dict[tuple[str, str, str], list[Use]] = {}
    for use in uses:
        rows.setdefault((use.item, use.repo_id, use.tool), []).append(use)
    ranked = sorted(rows, key=lambda key: (*(-count for count in _rank(rows[key])), key))
    shown, omitted = _cut(ranked, MAX_ROWS_PER_SKILL, share)
    by_item = {version.item: version for version in versions}
    return {
        "skill_id": _split(current.item)[0], "title": current.title, "scope": current.scope, "state": current.state,
        "versions": len(versions), "versions_by_state": {state: states[state] for state in sorted(states)},
        "written_by": first.author,
        "origin": {"repo": first.origin_repo, "tool": first.origin_tool},
        **_skill_steps(uses),
        "reused_in_another_repo": _reused(uses, first.origin_repo, lambda use: use.repo_id),
        "reused_in_another_tool": _reused(uses, first.origin_tool, lambda use: use.tool),
        "by_version_repo_and_tool": [
            {
                "skill_id": _split(item)[0], "revision": by_item[item].revision, "variant": by_item[item].variant,
                "state": by_item[item].state, "repo": repo, "tool": tool, **_skill_steps(rows[item, repo, tool]),
            }
            for item, repo, tool in shown
        ],
        "rows_omitted": omitted,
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


def _lessons(facts: UsageFacts, share: int) -> dict[str, JsonValue]:
    uses: dict[str, list[Use]] = {fact.lesson_id: [] for fact in facts.lessons}
    for use in facts.lesson_uses:
        uses[use.item].append(use)
    ranked = sorted(facts.lessons, key=lambda fact: (*(-n for n in _rank(uses[fact.lesson_id])), fact.lesson_id))
    states = Counter(fact.state for fact in facts.lessons)
    shown, omitted = _cut(ranked, MAX_LESSONS, share)
    return {
        "total": len(facts.lessons),
        "by_state": {state: states[state] for state in sorted(states)},
        "items": [
            {
                "lesson_id": fact.lesson_id, "kind": fact.kind, "state": fact.state,
                **_lesson_steps(uses[fact.lesson_id]), "benefit": "not_measured",
            }
            for fact in shown
        ],
        "omitted": omitted,
        "all": _lesson_steps(facts.lesson_uses),
    }


def _lesson_steps(uses: Sequence[Use]) -> dict[str, JsonValue]:
    """An agent has no way to name the offer of a lesson, or to say that it applied one."""
    return {
        step.value: _tasks(uses, step)
        for step in (UseStep.OFFERED, UseStep.SENT, UseStep.SEND_UNKNOWN, UseStep.ACKNOWLEDGED)
    }


def _approvals(facts: UsageFacts, share: int) -> dict[str, JsonValue]:
    groups = Counter((fact.action, fact.channel, fact.assurance, fact.risk) for fact in facts.approvals)
    shown_groups, groups_omitted = _cut(sorted(groups, key=lambda key: (-groups[key], key)), MAX_APPROVALS, share)
    ordered = sorted(facts.approvals, key=lambda fact: (fact.at, fact.action, fact.subject), reverse=True)
    latest, omitted = _cut(ordered, MAX_APPROVALS, share)
    return {
        "total": len(facts.approvals),
        "groups": [
            {"action": action, "channel": channel, "assurance": assurance, "risk": risk, "count": groups[key]}
            for key in shown_groups for action, channel, assurance, risk in (key,)
        ],
        "groups_omitted": groups_omitted,
        "latest": [
            {
                "at": _stamp(fact.at), "action": fact.action, "subject": _short(fact.subject), "risk": fact.risk,
                "channel": fact.channel, "assurance": fact.assurance,
            }
            for fact in latest
        ],
        "omitted": omitted,
    }


def _short(text: str) -> str:
    return text if len(text) <= MAX_SUBJECT else text[:MAX_SUBJECT] + "..."


def _cost(facts: UsageFacts, source: str) -> dict[str, JsonValue]:
    amounts = [fact.amount for fact in facts.costs if fact.source == source]
    known = [Decimal(amount) for amount in amounts if amount is not None]
    return {
        "calls": len(amounts), "known_calls": len(known), "unknown_calls": len(amounts) - len(known),
        "known_total": format(sum(known, Decimal(0)), "f") if known else None,
    }


def _coverage(facts: UsageFacts, share: int) -> dict[str, JsonValue]:
    captures = sorted(facts.capture, key=lambda fact: (-fact.events, fact.repo_id, fact.tool, fact.verification))
    events, events_omitted = _cut(captures, MAX_COVERAGE, share)
    found = sorted(facts.gaps, key=lambda fact: (-fact.gaps, fact.repo_id or "", fact.status))
    gaps, gaps_omitted = _cut(found, MAX_COVERAGE, share)
    return {
        "comparable_between_tools": False,
        "events": [
            {
                "repo": fact.repo_id, "tool": fact.tool, "verification": fact.verification, "events": fact.events,
                "sessions": fact.sessions,
            }
            for fact in events
        ],
        "events_omitted": events_omitted,
        "gaps": [
            {"repo": fact.repo_id, "status": fact.status, "gaps": fact.gaps, "estimated_events": fact.events}
            for fact in gaps
        ],
        "gaps_omitted": gaps_omitted,
    }


def _repos(facts: UsageFacts, share: int) -> tuple[dict[str, JsonValue], int]:
    """The ones with the most tasks first."""
    known = facts.repos or {}
    tasks = _distinct((fact.repo_id, fact.task_id) for fact in facts.tasks)
    shown, omitted = _cut(sorted(known, key=lambda key: (-tasks.get(key, 0), key)), MAX_REPOS, share)
    out: dict[str, JsonValue] = {}
    for key in shown:
        names, names_omitted = _cut(known[key].names, MAX_REPO_NAMES, share)
        out[key] = {
            "names": list(names), "names_omitted": names_omitted, "automatic_capture": known[key].automatic_capture,
        }
    return out, omitted


def _trend(facts: UsageFacts, now: datetime, since: datetime | None) -> dict[str, JsonValue]:
    """Every week from the start of the period, or from the first task ever if that is later, until today: a week
    without a task is a number too. Weeks start on Monday, UTC. One that is cut at either end is not a whole week."""
    moments = [fact.at for fact in facts.tasks] + [use.at for use in facts.skill_uses]
    if facts.first_task is not None:
        moments.append(facts.first_task)
    if not moments:
        return {"status": "insufficient_data", "weeks": [], "omitted": 0}
    begin = min(moments) if since is None else max(since, min(moments))
    first, last = _monday(begin), _monday(max(now, *moments))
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


__all__ = [
    "DEFINITIONS", "MAX_LESSONS", "MAX_ROWS_PER_SKILL", "MAX_SKILLS", "NOT_MEASURED", "build_report", "skills_in_use",
]
