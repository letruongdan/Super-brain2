"""Count what ``brain report sessions`` shows: failed commands, sessions by result, errors that came back (spec 12.4).

The unit is a session. A repeated error is one error line, without what changes from run to run, seen in two or more
sessions of one repository. Before and after a skill or lesson compares the sessions that started before it was written
with those that started later, for the errors of the session that wrote it. That is a correlation: the later sessions
need not have been given it.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.session_signals import MIN_REPEATS, SessionSignals, read_session
from superbrain.ports.session_report import SessionFacts

QUIET = timedelta(minutes=30)
"""No hook says that a session ended. One without a notification for this long counts as ended."""
MAX_SESSIONS = 50
MAX_ERRORS = 20
MAX_ITEMS = 50
MAX_GROUPS = 100
MAX_NAMES = 5
MAX_BYTES = 900_000

DEFINITIONS: dict[str, JsonValue] = {
    "session": f"ended when nothing came for {int(QUIET.total_seconds() // 60)} minutes; it can go on later",
    "failed": "commands that ended with an exit code other than 0, also when that was expected, as in a search",
    "failure_rate": "failed divided by the commands whose end is known",
    "no_outcome": "commands without a result, or whose result does not say how they ended",
    "stuck": f"at its end a check failed the same way {MIN_REPEATS} times or more, with a file changed before each new"
    " try, and nothing else moved forward. Tests of a mutation can look like this",
    "productive": "a failed check passed, or failed with only some of its errors, after a file was changed",
    "unknown": "neither was seen; this does not mean that all went well",
    "seconds_to_pass": "from the first failure of a check to its next pass after a change",
    "repeated_error": "the same error line in two or more sessions of a repository",
    "before_and_after": "sessions that met an error of the session the skill or lesson was written in; that session"
    " itself is left out, and the later ones need not have been given it",
}


def build_session_report(facts: SessionFacts, *, now: datetime, since: datetime | None) -> dict[str, JsonValue]:
    ended: list[tuple[str, str, SessionSignals]] = []
    still_open: Counter[tuple[str, str]] = Counter()
    for found in facts.sessions:
        signals = read_session(found.calls, found.gaps)
        if now - datetime.fromisoformat(signals.last_at) < QUIET:
            still_open[found.repo_id, found.tool] += 1
        else:
            ended.append((found.repo_id, found.tool, signals))
    ended.sort(key=lambda item: (item[2].last_at, item[2].session_ref), reverse=True)
    share = 1
    while True:
        report = _build(facts, ended, still_open, now, since, share)
        if share >= 32 or len(json.dumps(report)) <= MAX_BYTES:
            return report
        share *= 2


def _build(
    facts: SessionFacts, ended: Sequence[tuple[str, str, SessionSignals]], still_open: Counter[tuple[str, str]],
    now: datetime, since: datetime | None, share: int,
) -> dict[str, JsonValue]:
    unusable = facts.unusable or {}
    keys = sorted({(repo, tool) for repo, tool, _ in ended} | set(still_open))
    shown = keys[:max(1, MAX_GROUPS // share)]
    recent = ended[:max(1, MAX_SESSIONS // share)]
    lost = sorted(unusable)[:max(1, MAX_GROUPS // share)]
    repos = {repo for repo, _ in shown} | {repo for repo, _, _ in recent} | {repo for repo, _ in lost}
    repeated, repeated_total = _repeated(ended, max(1, MAX_ERRORS // share))
    items, items_total, without = _before_and_after(facts, ended, max(1, MAX_ITEMS // share))
    repos |= {str(item["repo"]) for item in (*repeated, *items)}
    return {
        "label": "correlation",
        "generated_at": _stamp(now),
        "since": None if since is None else _stamp(since),
        "definitions": DEFINITIONS,
        "groups": [
            {
                "repo": repo, "tool": tool, "still_open": still_open[repo, tool],
                **_group([item for at, by, item in ended if (at, by) == (repo, tool)]),
            }
            for repo, tool in shown
        ],
        "groups_omitted": len(keys) - len(shown),
        "sessions": [
            {
                "repo": repo, "tool": tool, "started": item.first_at, "ended": item.last_at,
                "result": item.result.value, "why": item.why.value, "passed": item.passed, "failed": item.failed,
                "no_outcome": item.no_outcome,
            }
            for repo, tool, item in recent
        ],
        "sessions_omitted": len(ended) - len(recent),
        "repeated_errors": list(repeated),
        "repeated_errors_omitted": repeated_total - len(repeated),
        "before_and_after": list(items),
        "before_and_after_omitted": items_total - len(items),
        "without_a_known_error": without,
        "coverage": {
            "notifications_not_read": facts.not_read,
            "repos_not_captured": facts.repos_not_captured,
            "unavailable": [
                {"repo": repo, "tool": tool, "sessions": unusable[repo, tool],
                 "reason": "what this tool passes on does not say how a command ended"}
                for repo, tool in lost
            ],
            "unavailable_omitted": len(unusable) - len(lost),
        },
        "repos": {repo: list((facts.repos or {}).get(repo, ())[:MAX_NAMES]) for repo in sorted(repos)},
    }


def _group(sessions: Sequence[SessionSignals]) -> dict[str, JsonValue]:
    results = Counter(item.result.value for item in sessions)
    passed, failed = sum(item.passed for item in sessions), sum(item.failed for item in sessions)
    times = [seconds for item in sessions for seconds in item.seconds_to_pass]
    return {
        "sessions": len(sessions),
        "results": {name: results[name] for name in ("stuck", "productive", "unknown")},
        "passed": passed, "failed": failed, "no_outcome": sum(item.no_outcome for item in sessions),
        "failure_rate": round(failed / (passed + failed), 3) if passed + failed else None,
        "fixed_checks": len(times),
        "median_seconds_to_pass": round(statistics.median(times)) if times else None,
    }


def _errors(item: SessionSignals) -> frozenset[str]:
    return frozenset(line for failure in item.failures for line in failure.errors)


def _repeated(
    ended: Iterable[tuple[str, str, SessionSignals]], most: int
) -> tuple[list[dict[str, JsonValue]], int]:
    seen: dict[tuple[str, str], list[SessionSignals]] = {}
    for repo, _, item in ended:  # newest first
        for line in _errors(item):
            seen.setdefault((repo, line), []).append(item)
    often = sorted(
        ((key, found) for key, found in seen.items() if len(found) > 1), key=lambda pair: (-len(pair[1]), pair[0])
    )
    return [
        {"repo": repo, "error": line, "sessions": len(found), "first": found[-1].last_at, "last": found[0].last_at}
        for (repo, line), found in often[:most]
    ], len(often)


def _before_and_after(
    facts: SessionFacts, ended: Sequence[tuple[str, str, SessionSignals]], most: int
) -> tuple[list[dict[str, JsonValue]], int, int]:
    """Newest first. Also how many skills and lessons have no error to follow."""
    errors: Mapping[tuple[str, str], frozenset[str]] = {
        (repo, item.session_ref): _errors(item) for repo, _, item in ended
    }
    rows: list[dict[str, JsonValue]] = []
    without = 0
    for origin in sorted(facts.origins, key=lambda item: (item.at, item.item), reverse=True):
        known = errors.get((origin.repo_id, origin.session_ref), frozenset())
        if not known:
            without += 1
            continue
        sides: dict[bool, list[bool]] = {False: [], True: []}
        for repo, _, item in ended:
            if repo == origin.repo_id and item.session_ref != origin.session_ref and item.passed + item.failed:
                later = datetime.fromisoformat(item.first_at) > origin.at
                sides[later].append(bool(known & _errors(item)))
        rows.append({
            "kind": origin.kind, "item": origin.item, "title": origin.title[:200], "repo": origin.repo_id,
            "written": _stamp(origin.at), "errors": len(known),
            "before": _share(sides[False]), "after": _share(sides[True]),
        })
    return rows[:most], len(rows), without


def _share(met: Sequence[bool]) -> dict[str, JsonValue]:
    return {
        "sessions": len(met), "met_an_error_again": sum(met),
        "rate": round(sum(met) / len(met), 3) if met else None,
    }


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


__all__ = ["DEFINITIONS", "MAX_BYTES", "QUIET", "build_session_report"]
