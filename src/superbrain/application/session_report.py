"""``brain report sessions``, both sides: short answers from the brain, put together by the command line (spec 12.4)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, replace
from datetime import datetime
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.session_report import JudgedSession, build_session_report, has_ended
from superbrain.domain.session_signals import Step, StepKind, read_session, read_step
from superbrain.domain.usage_report import skills_in_use
from superbrain.ports.capture_slots import READABLE_TOOLS
from superbrain.ports.session_report import Origin, SessionFactsPort, SessionHead, SessionOverview

SESSIONS_PATH = "/v2/operator/report/sessions"
SESSION_PART_PATH = "/v2/operator/report/sessions/part"
MAX_NOTIFICATIONS = 3_000
"""Read by one command, newest session first, and that one always. What does not fit is left out whole and counted."""
MAX_REPLY_BYTES = 800_000
"""One reply carries at most 1 MiB. One notification alone stays far below this."""
MAX_ORIGINS = 500
Ask = Callable[[str, dict[str, JsonValue]], Mapping[str, Any]]


def overview_reply(facts: SessionFactsPort, owner_id: str, now: datetime, since: datetime | None) -> dict[str, Any]:
    found = facts.list_sessions(owner_id, since)
    titles = skills_in_use(found.skills)
    in_use = [
        replace(item, title=titles[item.item][:200]) if item.kind == "skill" else item
        for item in found.origins if item.kind != "skill" or item.item in titles
    ]
    origins = sorted(in_use, key=lambda item: item.offered_at or "", reverse=True)
    return {
        "now": now.isoformat(), "since": None if since is None else since.isoformat(),
        "sessions": [{**asdict(item), "holes": [list(hole) for hole in item.holes]} for item in found.sessions],
        "older_sessions": found.older_sessions,
        "without_session": found.without_session,
        "origins": [asdict(item) for item in origins[:MAX_ORIGINS]],
        "origins_omitted": max(0, len(origins) - MAX_ORIGINS),
        "repos": {key: list(names[:5]) for key, names in (found.repos or {}).items()},
        "repos_not_captured": found.repos_not_captured,
    }


def part_reply(facts: SessionFactsPort, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, Any]:
    stream, session_ref, after = (body.get(name) for name in ("stream", "session_ref", "after"))
    if set(body) != {"stream", "session_ref", "after"} or type(after) is not int or not 0 <= after < 2**63 or not (
        isinstance(stream, str) and isinstance(session_ref, str)
    ):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    part = facts.read_part(owner_id, stream, session_ref, after, read_step)
    steps: list[dict[str, Any]] = []
    room = MAX_REPLY_BYTES
    for found in part.calls:
        step = {**asdict(found), "errors": list(found.errors)}  # the wire takes no tuple
        room -= len(json.dumps(step))
        if steps and room < 0:
            break
        steps.append(step)
    return {"steps": steps, "more": part.more or len(steps) < len(part.calls)}


def collect_session_report(ask: Ask, since: str | None) -> dict[str, Any]:
    """Ask the running brain in small parts, so that no agent has to wait for all of it, and judge the answers here."""
    raw = ask(SESSIONS_PATH, {} if since is None else {"since": since})
    now = datetime.fromisoformat(raw["now"])
    overview = SessionOverview(
        sessions=tuple(
            SessionHead(**{**item, "holes": tuple((first, last) for first, last in item["holes"])})
            for item in raw["sessions"]
        ),
        older_sessions=raw["older_sessions"], without_session=raw["without_session"],
        origins=tuple(Origin(**item) for item in raw["origins"]),
        repos={key: tuple(names) for key, names in raw["repos"].items()},
        repos_not_captured=raw["repos_not_captured"],
    )
    judged: list[JudgedSession] = []
    not_read: list[SessionHead] = []
    room = MAX_NOTIFICATIONS
    for head in overview.sessions:
        if head.tool not in READABLE_TOOLS or not head.usable or not has_ended(head, now):
            continue
        if not_read or (judged and head.usable > room):
            not_read.append(head)
            continue
        steps = _steps(ask, head)
        room -= len(steps)
        # Fewer than were listed: capture was switched off, or the store was restored, while this was reading.
        lost = () if len(steps) == head.usable else ((0, head.last_place),)
        judged.append(JudgedSession(head, read_session(steps, (*head.holes, *lost))))
    report: dict[str, Any] = build_session_report(
        overview, judged, not_read=not_read, now=now,
        since=None if raw["since"] is None else datetime.fromisoformat(raw["since"]),
    )
    return {**report, "before_and_after_omitted": report["before_and_after_omitted"] + raw["origins_omitted"]}


def _steps(ask: Ask, head: SessionHead) -> list[Step]:
    """Up to the last place that was listed: the session may have gone on since."""
    steps: list[Step] = []
    more = True
    while more:
        after = steps[-1].sequence if steps else 0
        part = ask(SESSION_PART_PATH, {"stream": head.stream, "session_ref": head.session_ref, "after": after})
        new = [Step(**{**item, "kind": StepKind(item["kind"]), "errors": tuple(item["errors"])})
               for item in part["steps"]]
        steps += new
        more = bool(part["more"]) and bool(new) and new[-1].sequence < head.last_place
    return [step for step in steps if step.sequence <= head.last_place]


__all__ = [
    "MAX_NOTIFICATIONS", "SESSIONS_PATH", "SESSION_PART_PATH", "collect_session_report", "overview_reply", "part_reply",
]
