"""``brain report cost``, both sides: short answers from the brain, added up by the command line (SP6 step 3)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import astuple
from datetime import datetime
from typing import Any

from superbrain.application.session_report import Ask
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.cost_report import UniqueRequests, build_cost_report
from superbrain.ports.session_report import CLAUDE_CODE, ModelRequest, SessionFactsPort

COST_PATH = "/v2/operator/report/cost"
MAX_REQUESTS = 20_000
"""One command asks for no further part once it has this many different ones. What is older is counted, not read."""
MAX_PARTS = 100
"""Nor after this many parts, also when they hold no request."""
MAX_NAME = 100
"""Of the names of one repository, so that a part with many repositories stays below 1 MiB."""


def cost_reply(
    facts: SessionFactsPort, owner_id: str, now: datetime, since: datetime | None, body: Mapping[str, JsonValue]
) -> dict[str, Any]:
    before = body.get("before")
    if "before" in body and (type(before) is not int or not 1 <= before < 2**63):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    part = facts.read_requests(owner_id, since, before if type(before) is int else None)
    return {
        "now": now.isoformat(), "since": None if since is None else since.isoformat(),
        "requests": [list(astuple(item)) for item in part.requests],
        "next": part.next,
        # the first two are about Claude Code only, as a command line from before SP7 takes them
        "incomplete": part.incomplete.get(CLAUDE_CODE, 0),
        "incomplete_last_at": part.incomplete_last_at.get(CLAUDE_CODE),
        "incomplete_by_tool": {tool: [count, part.incomplete_last_at[tool]] for tool, count in part.incomplete.items()},
        "repos": {key: "/".join(names)[:MAX_NAME] for key, names in part.repos.items()},
        "repos_not_captured": part.repos_not_captured,
        "restored": part.restored,
    }


def collect_cost_report(ask: Ask, since: str | None) -> dict[str, Any]:
    """From the newest record to the oldest. What arrives in the meantime is for the next report."""
    period: dict[str, JsonValue] = {} if since is None else {"since": since}
    first = part = ask(COST_PATH, period)
    found, repos, parts = UniqueRequests(), dict[str, str](), 1
    incomplete, last, stopped_by = Counter[str](), dict[str, str](), None
    while True:
        for item in part["requests"]:
            found.add(ModelRequest(*item))
        repos.update(part["repos"])
        # a brain from before SP7 knows only records of Claude Code that are incomplete
        before = {CLAUDE_CODE: [part["incomplete"], part["incomplete_last_at"]]} if part["incomplete"] else {}
        for tool, (count, at) in part.get("incomplete_by_tool", before).items():
            incomplete[tool] += count
            last[tool] = max(at, last.get(tool, at))
        if part["next"] is None:
            break
        if len(found.requests) >= MAX_REQUESTS:
            stopped_by = {"limit": "requests", "at": MAX_REQUESTS}
            break
        if parts >= MAX_PARTS:
            stopped_by = {"limit": "parts", "at": MAX_PARTS}
            break
        part, parts = ask(COST_PATH, {**period, "before": part["next"]}), parts + 1
    return build_cost_report(
        found, repos, now=first["now"], since=first["since"], incomplete=incomplete,
        incomplete_last_at=last,
        not_searched=0 if part["next"] is None else part["next"] - 1, stopped_by=stopped_by,
        repos_not_captured=part["repos_not_captured"], restored=part["restored"],
    )


__all__ = ["COST_PATH", "MAX_NAME", "MAX_PARTS", "MAX_REQUESTS", "collect_cost_report", "cost_reply"]
