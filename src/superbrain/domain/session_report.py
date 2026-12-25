"""Count what ``brain report sessions`` shows: how commands ended, and which failures came back (spec 12.4).

Everything here says what the records show and leaves the conclusion to the reader. A repeated failure is one command
that failed several times in a row with the same output. A repeated error is one error line, without what changes from
run to run, seen in two or more sessions of one repository. For a skill or a lesson, the errors of the session that
wrote it are followed: in how many sessions one of them was seen before it was first offered, and in how many
afterwards. That is a correlation, and not seen does not mean that it did not happen.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.session_signals import MIN_REPEATS, NOT_COMPARED, LaterZero, SameFailure, SessionSignals
from superbrain.ports.session_report import SessionHead, SessionOverview

QUIET = timedelta(minutes=30)
"""No hook says that a session ended. One without any notification for this long counts as ended."""
READABLE_TOOL = "claude-code"
"""The only tool of which it was checked that its notifications say how a command ended."""
MAX_SESSIONS = 50
MAX_ERRORS = 20
MAX_ITEMS = 50
MAX_GROUPS = 100

DEFINITIONS: dict[str, JsonValue] = {
    "session": f"ended when nothing came for {int(QUIET.total_seconds() // 60)} minutes; it can go on later",
    "ended_with_0": "commands that ended with exit code 0; that does not show that every part of a pipe, a list of"
    " commands or a script worked",
    "failed": "commands that ended with another exit code, also when that was expected, as in a search",
    "no_outcome": "commands without a result, or whose result does not say how they ended",
    "unreadable": "notifications whose text is no longer kept, or that lack the tool, command, directory or call; a"
    " command has two, and is counted if one can be read",
    "records_missing": "something of the session is lost or not readable, so all its numbers may be too low",
    "failure_rate": "failed, divided by all commands with an exit code",
    "same_failures": f"a command that failed {MIN_REPEATS} times or more in a row with the same exit code and output;"
    f" other commands may have run in between. Not compared: {NOT_COMPARED}",
    "after_an_edit": "how many of these runs came after a file had changed since the run before",
    "later_zeros": "a command that failed, and whose next run ended with 0 after a file had changed; seconds are"
    " counted from the first of its failures in a row",
    "repeated_errors": "a line that names an error, printed the same but for colours in two or more sessions of a"
    " repository; the cause may differ. Some of them only sum up, as `error: test failed` does. Up to 50 lines of a"
    " failed command are kept, so more can have been printed",
    "before_and_after": "sessions that ended before the skill or lesson was first offered in the repository, and"
    " those that started then or later. sessions: those with a command whose end is known. seen: in how many of"
    " them an error line of the session it was written in was printed. partly_read: how many of them have missing"
    " records. not_read: sessions that show no command with an end, but may have had one. That a line was not seen"
    " does not show that it did not happen. The"
    " session it was written in is left out",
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
    same = _listed(judged, lambda signals: signals.same_failures)
    same.sort(key=lambda item: item["times"], reverse=True)  # of those with as many, the newest session first
    zeros = _listed(judged, lambda signals: signals.later_zeros)
    others = Counter((head.repo_id, head.tool) for head in overview.sessions if head.tool != READABLE_TOOL)
    return {
        "label": "correlation",
        "generated_at": _stamp(now),
        "since": None if since is None else since.isoformat(),
        "definitions": DEFINITIONS,
        "groups": [_group(overview, judged, not_read, key, now) for key in groups[:MAX_GROUPS]],
        "groups_omitted": max(0, len(groups) - MAX_GROUPS),
        "sessions": [
            {
                "repo": item.head.repo_id, "tool": item.head.tool, "started": item.head.first_at,
                "ended": item.head.last_at, **_commands([item.signals]),
                "records_missing": item.signals.records_missing,
            }
            for item in judged[:MAX_SESSIONS]
        ],
        "sessions_omitted": max(0, len(judged) - MAX_SESSIONS),
        "same_failures": list(same[:MAX_ERRORS]),
        "same_failures_omitted": max(0, len(same) - MAX_ERRORS),
        "later_zeros": list(zeros[:MAX_ERRORS]),
        "later_zeros_omitted": max(0, len(zeros) - MAX_ERRORS),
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
                 "reason": "whether what this tool passes on says how a command ended has not been checked"}
                for (repo, tool), count in sorted(others.items())
            ],
        },
        "repos": {repo: list(names) for repo, names in (overview.repos or {}).items()},
    }


def _commands(found: Iterable[SessionSignals]) -> dict[str, JsonValue]:
    items = list(found)
    return {
        "ended_with_0": sum(item.zero for item in items),
        "failed": sum(item.failed for item in items), "no_outcome": sum(item.no_outcome for item in items),
        "unreadable": sum(item.unreadable for item in items),
    }


def _group(
    overview: SessionOverview, judged: Sequence[JudgedSession], not_read: Sequence[SessionHead], key: tuple[str, str],
    now: datetime,
) -> dict[str, JsonValue]:
    heads = [head for head in overview.sessions if (head.repo_id, head.tool) == key]
    ended = [item.signals for item in judged if (item.head.repo_id, item.head.tool) == key]
    failed = sum(item.failed for item in ended)
    known = failed + sum(item.zero for item in ended)
    zeros = [found for item in ended for found in item.later_zeros]
    times = [found.seconds for found in zeros if found.seconds is not None]
    return {
        "repo": key[0], "tool": key[1], "sessions": len(ended),
        "still_open": sum(not has_ended(head, now) for head in heads),
        "without_a_command_or_edit": sum(not head.usable and has_ended(head, now) for head in heads),
        "not_read": sum((head.repo_id, head.tool) == key for head in not_read),
        "sessions_with_missing_records": sum(item.records_missing for item in ended),
        **_commands(ended),
        "failure_rate": round(failed / known, 3) if known else None,
        "later_zeros": len(zeros),
        "median_seconds_to_0": round(statistics.median(times)) if times else None,
    }


def _listed(
    judged: Iterable[JudgedSession], what: Callable[[SessionSignals], Iterable[SameFailure | LaterZero]]
) -> list[dict[str, Any]]:
    """In the order of ``judged``, which is newest session first."""
    return [
        {"repo": item.head.repo_id, "tool": item.head.tool, "session_started": item.head.first_at, **asdict(found)}
        for item in judged for found in what(item.signals)
    ]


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

    ``in_the_dark``: ended sessions that were not read. Whether they met the error is not known.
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
            and item.head.repo_id == origin.repo_id
        ]
        dark = [
            head for head in in_the_dark if head.repo_id == origin.repo_id and head.session_ref != origin.session_ref
        ]
        at = origin.offered_at
        rows.append((origin.offered_at, {
            "kind": origin.kind, "item": origin.item, "title": origin.title[:200], "repo": origin.repo_id,
            "first_offered": origin.offered_at, "errors": len(known),
            "before": _seen(
                known, [item for item in others if item.head.last_at < at], sum(head.last_at < at for head in dark)
            ),
            "after": _seen(
                known, [item for item in others if item.head.first_at >= at], sum(head.first_at >= at for head in dark)
            ),
        }))
    rows.sort(key=lambda row: (row[0], str(row[1]["item"])), reverse=True)
    return [row for _, row in rows], {"never_offered": never, "without_a_known_error": unknown}


def _seen(known: frozenset[str], sessions: Sequence[JudgedSession], dark: int) -> dict[str, JsonValue]:
    read = [item for item in sessions if item.signals.zero or item.signals.failed]
    blank = [item for item in sessions if not (item.signals.zero or item.signals.failed)]
    return {
        "seen": sum(bool(known & item.errors) for item in read), "sessions": len(read),
        "partly_read": sum(item.signals.records_missing for item in read),
        "not_read": dark + sum(bool(item.signals.commands) or item.signals.records_missing for item in blank),
    }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


__all__ = ["DEFINITIONS", "QUIET", "READABLE_TOOL", "JudgedSession", "build_session_report", "has_ended"]
