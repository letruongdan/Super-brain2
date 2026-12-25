"""``brain report cost``, both sides: short answers from the brain, added up by the command line (SP6 step 3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import astuple
from datetime import datetime
from typing import Any

from superbrain.application.session_report import Ask
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.cost_report import build_cost_report
from superbrain.ports.session_report import ModelRequest, SessionFactsPort

COST_PATH = "/v2/operator/report/cost"
MAX_REQUESTS = 20_000
"""One command asks for no further part once it has this many. What is older is counted, not read."""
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
        "repos": {key: "/".join(names)[:MAX_NAME] for key, names in part.repos.items()},
        "repos_not_captured": part.repos_not_captured,
        "restored": part.restored,
    }


def collect_cost_report(ask: Ask, since: str | None) -> dict[str, Any]:
    """From the newest record to the oldest. What arrives in the meantime is for the next report."""
    period: dict[str, JsonValue] = {} if since is None else {"since": since}
    first = part = ask(COST_PATH, period)
    requests: list[ModelRequest] = []
    repos: dict[str, str] = {}
    while True:
        requests += [ModelRequest(*item) for item in part["requests"]]
        repos.update(part["repos"])
        if part["next"] is None or len(requests) >= MAX_REQUESTS:
            break
        part = ask(COST_PATH, {**period, "before": part["next"]})
    return build_cost_report(
        requests, repos, now=first["now"], since=first["since"],
        not_searched=0 if part["next"] is None else part["next"] - 1,
        repos_not_captured=part["repos_not_captured"], restored=part["restored"],
    )


__all__ = ["COST_PATH", "MAX_NAME", "MAX_REQUESTS", "collect_cost_report", "cost_reply"]
