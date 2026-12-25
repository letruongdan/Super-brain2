"""Add up the numbers of the model requests for ``brain report cost`` (SP6 step 3).

``input_tokens`` of Codex includes what was read from the cache, and its output includes the reasoning. A number that is
missing is counted as missing and never as zero.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from typing import Any, TypeVar

from superbrain.ports.session_report import THREAD_KINDS, ModelRequest

MAX_GROUPS = 50
MAX_SESSIONS = 20
_K = TypeVar("_K", bound=Hashable)


def _new_input(item: ModelRequest) -> int | None:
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
    def used(key: _K) -> int:
        return sum((item.input or 0) + (item.output or 0) for item in groups[key])
    return sorted(groups, key=lambda key: (-used(key), -len(groups[key]), key))


def build_cost_report(
    records: Sequence[ModelRequest], repos: Mapping[str, str], *, now: str, since: str | None, not_searched: int,
    repos_not_captured: int, restored: bool,
) -> dict[str, Any]:
    requests: list[ModelRequest] = []
    seen: set[str] = set()
    for item in records:
        if item.usage_ref is None or item.usage_ref not in seen:
            requests.append(item)
        if item.usage_ref is not None:
            seen.add(item.usage_ref)
    groups = _by(requests, lambda item: (item.repo_id, item.model))
    sessions = _by(
        (item for item in requests if item.session_ref is not None), lambda item: (item.repo_id, item.session_ref or "")
    )
    ranked, busiest = _most_first(groups), _most_first(sessions)
    shown = {key[0] for key in (*ranked[:MAX_GROUPS], *busiest[:MAX_SESSIONS])}
    return {
        "label": "correlation", "generated_at": now, "since": since,
        "tools": [
            {"tool": "codex", "status": "ok" if requests else "no_data", **_split(requests)},
            {"tool": "claude-code", "status": "no_data", "money": None},
        ],
        "groups": [
            {"repo": repo, "tool": "codex", "model": model, **_split(groups[repo, model])}
            for repo, model in ranked[:MAX_GROUPS]
        ],
        "groups_omitted": len(ranked[MAX_GROUPS:]),
        "sessions": [
            {
                "repo": repo, "tool": "codex", "session_ref": session,
                "first_at": min(item.at for item in sessions[repo, session]),
                "last_at": max(item.at for item in sessions[repo, session]), **_split(sessions[repo, session]),
            }
            for repo, session in busiest[:MAX_SESSIONS]
        ],
        "sessions_omitted": len(busiest[MAX_SESSIONS:]),
        "repos": {key: name for key, name in repos.items() if key in shown},
        "coverage": {
            "repeated_records": len(records) - len(requests),
            "requests_without_a_session": sum(item.session_ref is None for item in requests),
            "older_records_not_searched": not_searched,
            "repos_not_captured": repos_not_captured,
            "restored": restored,
        },
    }


__all__ = ["COUNTS", "MAX_GROUPS", "MAX_SESSIONS", "build_cost_report"]
