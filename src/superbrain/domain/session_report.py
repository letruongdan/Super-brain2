"""Count what ``brain report sessions`` shows: failed commands, sessions by result, errors that came back (spec 12.4).

The unit is a session. A repeated error is one error line, without what changes from run to run, seen in two or more
sessions of one repository. For a skill or a lesson, the errors of the session that wrote it are followed: which
sessions met one of them before it was first offered, and which afterwards. That is a correlation. A session that did
not meet one counts as such only if all of it could be read; otherwise it is not known.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.session_signals import MIN_REPEATS, SessionClass, SessionSignals
from superbrain.ports.session_report import SessionHead, SessionOverview

QUIET = timedelta(minutes=30)
"""No hook says that a session ended. One without any notification for this long counts as ended."""
READABLE_TOOL = "claude-code"
"""The only tool whose notifications say how a command ended."""
MAX_SESSIONS = 50
MAX_ERRORS = 20
MAX_ITEMS = 50
MAX_GROUPS = 100

DEFINITIONS: dict[str, JsonValue] = {
    "session": f"ended when nothing came for {int(QUIET.total_seconds() // 60)} minutes; it can go on later",
    "passed": "commands that ended with exit code 0 and could not hide a failure",
    "may_hide_a_failure": "commands that ended with 0, but with a pipe or several parts, so a part may have failed",
    "failed": "commands that ended with another exit code, also when that was expected, as in a search",
    "no_outcome": "commands without a result, or whose result does not say how they ended",
    "failure_rate": "between failed, and failed with may_hide_a_failure, divided by all commands with an exit code",
    "stuck": f"it ended on a check whose last {MIN_REPEATS} tries failed with the same output, with a file changed"
    " before each new try; every command since the first of them is known, and no other check changed how it ended",
    "productive": "a check failed, and its next run after a changed file passed",
    "unknown": "neither was seen; this does not mean that all went well",
    "seconds_to_pass": "from the first failure of a check to its next pass after a change",
    "repeated_error": "the same error line in two or more sessions of a repository",
    "before_and_after": "sessions before the skill or lesson was first offered in the repository, and those that"
    " started later, that met an error of the session it was written in; that session itself is left out",
}


def has_ended(head: SessionHead, now: datetime) -> bool:
    return now - datetime.fromisoformat(head.last_at) >= QUIET


@dataclass(frozen=True)
class JudgedSession:
    head: SessionHead
    signals: SessionSignals

    @property
    def errors(self) -> frozenset[str]:
        return frozenset(line for failure in self.signals.failures for line in failure.errors)


def build_session_report(
    overview: SessionOverview, judged: Sequence[JudgedSession], *, not_read: Sequence[SessionHead],
    now: datetime, since: datetime | None,
) -> dict[str, JsonValue]:
    """``judged``: the ended sessions with a command or an edit, newest first. ``not_read``: those left out of it."""
    groups = sorted({(head.repo_id, head.tool) for head in overview.sessions if head.tool == READABLE_TOOL})
    repeated = _repeated(judged)
    in_the_dark = [*not_read, *(head for head in overview.sessions if head.tool == READABLE_TOOL and not head.usable
                                and head.holes and has_ended(head, now))]
    items, without = _before_and_after(overview, judged, in_the_dark)
    stuck_first = sorted(judged, key=lambda item: item.signals.result is not SessionClass.STUCK)
    others = Counter((head.repo_id, head.tool) for head in overview.sessions if head.tool != READABLE_TOOL)
    return {
        "label": "correlation",
        "generated_at": _stamp(now),
        "since": None if since is None else _stamp(since),
        "definitions": DEFINITIONS,
        "groups": [_group(overview, judged, not_read, key, now) for key in groups[:MAX_GROUPS]],
        "groups_omitted": max(0, len(groups) - MAX_GROUPS),
        "sessions": [
            {
                "repo": item.head.repo_id, "tool": item.head.tool, "started": item.head.first_at,
                "ended": item.head.last_at, "result": item.signals.result.value, "why": item.signals.why.value,
                "complete": item.signals.complete, **_commands([item.signals]),
            }
            for item in stuck_first[:MAX_SESSIONS]
        ],
        "sessions_omitted": max(0, len(judged) - MAX_SESSIONS),
        "repeated_errors": list(repeated[:MAX_ERRORS]),
        "repeated_errors_omitted": max(0, len(repeated) - MAX_ERRORS),
        "before_and_after": list(items[:MAX_ITEMS]),
        "before_and_after_omitted": max(0, len(items) - MAX_ITEMS),
        **without,
        "coverage": {
            "ended_sessions_not_read": len(not_read),
            "older_sessions_not_listed": overview.older_sessions,
            "notifications_without_a_session": overview.without_session,
            "repos_not_captured": overview.repos_not_captured,
            "unavailable": [
                {"repo": repo, "tool": tool, "sessions": count,
                 "reason": "what this tool passes on does not say how a command ended"}
                for (repo, tool), count in sorted(others.items())
            ],
        },
        "repos": {repo: list(names) for repo, names in (overview.repos or {}).items()},
    }


def _commands(found: Iterable[SessionSignals]) -> dict[str, JsonValue]:
    items = list(found)
    return {
        "passed": sum(item.passed for item in items), "may_hide_a_failure": sum(item.may_hide for item in items),
        "failed": sum(item.failed for item in items), "no_outcome": sum(item.no_outcome for item in items),
    }


def _group(
    overview: SessionOverview, judged: Sequence[JudgedSession], not_read: Sequence[SessionHead], key: tuple[str, str],
    now: datetime,
) -> dict[str, JsonValue]:
    heads = [head for head in overview.sessions if (head.repo_id, head.tool) == key]
    ended = [item.signals for item in judged if (item.head.repo_id, item.head.tool) == key]
    results = Counter(item.result.value for item in ended)
    failed, hidden = sum(item.failed for item in ended), sum(item.may_hide for item in ended)
    known = failed + hidden + sum(item.passed for item in ended)
    times = [seconds for item in ended for seconds in item.seconds_to_pass]
    return {
        "repo": key[0], "tool": key[1], "sessions": len(ended),
        "still_open": sum(not has_ended(head, now) for head in heads),
        "without_a_command_or_edit": sum(not head.usable and has_ended(head, now) for head in heads),
        "not_read": sum((head.repo_id, head.tool) == key for head in not_read),
        "results": {name: results[name] for name in ("stuck", "productive", "unknown")},
        **_commands(ended),
        "failure_rate": [round(failed / known, 3), round((failed + hidden) / known, 3)] if known else None,
        "fixed_checks": len(times),
        "median_seconds_to_pass": round(statistics.median(times)) if times else None,
    }


def _repeated(judged: Iterable[JudgedSession]) -> list[dict[str, JsonValue]]:
    seen: dict[tuple[str, str], dict[str, list[str]]] = {}
    for item in judged:
        for failure in item.signals.failures:
            for line in failure.errors:
                sessions = seen.setdefault((item.head.repo_id, line), {})
                sessions.setdefault(item.head.session_ref, []).append(failure.at)
    often = [(key, found) for key, found in seen.items() if len(found) > 1]
    return [
        {
            "repo": repo, "error": line, "sessions": len(found),
            "first": min(at for times in found.values() for at in times),
            "last": max(at for times in found.values() for at in times),
        }
        for (repo, line), found in sorted(often, key=lambda pair: (-len(pair[1]), pair[0]))
    ]


def _before_and_after(
    overview: SessionOverview, judged: Sequence[JudgedSession], in_the_dark: Sequence[SessionHead]
) -> tuple[list[dict[str, JsonValue]], dict[str, JsonValue]]:
    """Latest offer first. Also how many skills and lessons cannot be followed.

    ``in_the_dark``: ended sessions of which nothing could be read. Whether they met the error is not known.
    """
    written_in = {(item.head.repo_id, item.head.session_ref): item for item in judged}
    rows: list[tuple[str, dict[str, JsonValue]]] = []
    never, unknown = 0, 0
    for origin in overview.origins:
        source = written_in.get((origin.repo_id, origin.session_ref))
        known = frozenset() if source is None else source.errors
        if origin.offered_at is None:
            never += 1
            continue
        if source is None or not known:
            unknown += 1
            continue
        others = [
            item for item in judged
            if (item.head.repo_id, item.head.session_ref) != (origin.repo_id, origin.session_ref)
            and item.head.repo_id == origin.repo_id and _counts(item.signals)
        ]
        dark = [
            head for head in in_the_dark if head.repo_id == origin.repo_id and head.session_ref != origin.session_ref
        ]
        at = origin.offered_at
        rows.append((origin.offered_at, {
            "kind": origin.kind, "item": origin.item, "title": origin.title[:200], "repo": origin.repo_id,
            "first_offered": origin.offered_at, "errors": len(known),
            "all_errors_known": source.signals.complete,
            "before": _met(
                source, [item for item in others if item.head.last_at < at], sum(head.last_at < at for head in dark)
            ),
            "after": _met(
                source, [item for item in others if item.head.first_at >= at], sum(head.first_at >= at for head in dark)
            ),
        }))
    rows.sort(key=lambda row: (row[0], str(row[1]["item"])), reverse=True)
    return [row for _, row in rows], {"never_offered": never, "without_a_known_error": unknown}


def _counts(item: SessionSignals) -> bool:
    """False only for a session that surely ran no command, so it had no chance to meet an error."""
    return not item.complete or bool(item.passed + item.failed + item.may_hide + item.no_outcome)


def _met(source: JudgedSession, sessions: Sequence[JudgedSession], dark: int) -> dict[str, JsonValue]:
    """No error in common is only known when all errors are known on both sides."""
    met = [item for item in sessions if source.errors & item.errors]
    clear = [
        item for item in sessions
        if source.signals.complete and item.signals.complete and not source.errors & item.errors
    ]
    return {"met": len(met), "not_met": len(clear), "not_known": len(sessions) - len(met) - len(clear) + dark}


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


__all__ = ["DEFINITIONS", "QUIET", "READABLE_TOOL", "JudgedSession", "build_session_report", "has_ended"]
