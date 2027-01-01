"""Add up the numbers of the model requests for ``brain report cost`` (SP6 step 3).

``input_tokens`` of Codex includes what was read from the cache, and its output includes the reasoning. The input of
the other tools includes no cache. So no two tools are added together. A number that is missing is counted as missing
and never as zero.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, TypeVar

from superbrain.ports.session_report import CODEX, COST_TOOLS, THREAD_KINDS, ModelRequest

MAX_GROUPS = 50
MAX_SESSIONS = 20
_NO_NUMBERS: dict[str, Any] = dict.fromkeys(
    ("input", "cached", "cache_write", "cache_write_5m", "cache_write_1h", "output", "reasoning"))
_K = TypeVar("_K", bound=Hashable)


class UniqueRequests:
    """Each request once, while the records arrive from the newest to the oldest. The newest one names the session."""

    def __init__(self) -> None:
        self.requests: dict[Hashable, ModelRequest] = {}
        self.repeated = 0

    def add(self, item: ModelRequest) -> None:
        # without a reference it cannot be recognized, so it gets a key of its own
        key: Hashable = len(self.requests) if item.usage_ref is None else (item.tool, item.usage_ref)
        kept = self.requests.setdefault(key, item)
        if kept is item:
            return
        self.repeated += 1
        # Two that differ in anything say nothing. No numbers differ from any number, so that stays, in any order.
        if item.tool != CODEX and any(getattr(kept, name) != getattr(item, name) for name in ("model", *_NO_NUMBERS)):
            model = kept.model if kept.model == item.model else "unknown"
            self.requests[key] = replace(kept, model=model, **_NO_NUMBERS)


def _new_input(item: ModelRequest) -> int | None:
    if item.tool != CODEX:
        return item.input
    if item.input is None or item.cached is None or item.cached > item.input:
        return None
    return item.input - item.cached


COUNTS: dict[str, Callable[[ModelRequest], int | None]] = {
    "new_input": _new_input,
    "cache_read": lambda item: item.cached,
    "cache_write": lambda item: item.cache_write,
    "output": lambda item: item.output,
    "reasoning_in_output": lambda item: item.reasoning,
}


def _does_not_fit(item: ModelRequest) -> bool:
    if item.tool != CODEX:  # its numbers are apart from each other, and it has no total to compare them with
        return False
    if item.cache_write:  # not seen yet with Codex, so nobody knows whether the input includes it
        return True
    if item.reasoning is not None and item.output is not None and item.reasoning > item.output:
        return True
    if item.input is None:
        return False
    if item.cached is not None and item.cached > item.input:
        return True
    return item.output is not None and item.total is not None and item.total != item.input + item.output


def _sums(requests: Sequence[ModelRequest]) -> dict[str, Any]:
    out: dict[str, Any] = {"requests": len(requests), "money": None}
    for name, read in COUNTS.items():
        known = [value for value in map(read, requests) if value is not None]
        out[name] = {"known_total": sum(known) if known else None, "unknown_requests": len(requests) - len(known)}
    out["not_reconciled"] = sum(map(_does_not_fit, requests))
    out["no_duplicate_check"] = sum(item.usage_ref is None for item in requests)
    return out


def _split(requests: Sequence[ModelRequest]) -> dict[str, Any]:
    threads = _by(requests, lambda item: item.thread)
    return {**_sums(requests), "by_thread": {kind: _sums(threads[kind]) for kind in THREAD_KINDS if kind in threads}}


def _by(requests: Iterable[ModelRequest], key: Callable[[ModelRequest], _K]) -> dict[_K, list[ModelRequest]]:
    out: dict[_K, list[ModelRequest]] = {}
    for item in requests:
        out.setdefault(key(item), []).append(item)
    return out


def _most_first(groups: Mapping[_K, list[ModelRequest]]) -> list[_K]:
    """By the known tokens: input with the cache, and output."""
    def cache(item: ModelRequest) -> int:  # Codex has it in the input
        return 0 if item.tool == CODEX else (item.cached or 0) + (item.cache_write or 0)

    def used(key: _K) -> int:
        return sum((item.input or 0) + cache(item) + (item.output or 0) for item in groups[key])
    return sorted(groups, key=lambda key: (-used(key), -len(groups[key]), key))


def build_cost_report(
    found: UniqueRequests, repos: Mapping[str, str], *, now: str, since: str | None,
    incomplete: Mapping[str, int], incomplete_last_at: Mapping[str, str], not_searched: int,
    stopped_by: Mapping[str, Any] | None, repos_not_captured: int, restored: bool,
) -> dict[str, Any]:
    requests = list(found.requests.values())
    tools = _by(requests, lambda item: item.tool)
    groups = _by(requests, lambda item: (item.repo_id, item.tool, item.model))
    sessions = _by(
        (item for item in requests if item.session_ref is not None),
        lambda item: (item.repo_id, item.tool, item.session_ref or ""),
    )

    def status(tool: str) -> str:
        return "ok" if tool in tools else "unknown" if incomplete.get(tool) else "no_data"

    ranked, busiest = _most_first(groups), _most_first(sessions)
    shown = {key[0] for key in (*ranked[:MAX_GROUPS], *busiest[:MAX_SESSIONS])}
    return {
        "label": "correlation", "generated_at": now, "since": since,
        "tools": [
            {
                "tool": tool, "status": status(tool), **_split(tools.get(tool, [])),
                "incomplete_records": incomplete.get(tool, 0), "incomplete_last_at": incomplete_last_at.get(tool),
            }
            for tool in COST_TOOLS
        ],
        "groups": [
            {"repo": repo, "tool": tool, "model": model, **_split(groups[repo, tool, model])}
            for repo, tool, model in ranked[:MAX_GROUPS]
        ],
        "groups_omitted": len(ranked[MAX_GROUPS:]),
        "sessions": [
            {
                "repo": repo, "tool": tool, "session_ref": session,
                "first_at": min(item.at for item in sessions[repo, tool, session]),
                "last_at": max(item.at for item in sessions[repo, tool, session]),
                **_split(sessions[repo, tool, session]),
            }
            for repo, tool, session in busiest[:MAX_SESSIONS]
        ],
        "sessions_omitted": len(busiest[MAX_SESSIONS:]),
        "repos": {key: name for key, name in repos.items() if key in shown},
        "coverage": {
            "repeated_records": found.repeated,
            "incomplete_records": sum(incomplete.values()),
            "incomplete_last_at": max(incomplete_last_at.values(), default=None),
            "requests_without_a_session": sum(item.session_ref is None for item in requests),
            "older_records_not_searched": not_searched,
            "stopped_by": stopped_by,
            "repos_not_captured": repos_not_captured,
            "restored": restored,
        },
    }


__all__ = ["COUNTS", "MAX_GROUPS", "MAX_SESSIONS", "UniqueRequests", "build_cost_report"]
