"""The accounting cases of TE2 (docs/superpowers/plans/2027-01-02-token-economizer.md), with the numbers of the plan."""

from __future__ import annotations

from typing import Any

from superbrain.domain.cost_report import UniqueRequests, build_cost_report
from superbrain.ports.session_report import CLAUDE_CODE, CODEX, ModelRequest


def _request(tool: str, ref: str | None, **numbers: int | None) -> ModelRequest:
    known: dict[str, Any] = {
        "input": None, "cached": None, "cache_write": None, "output": None, "reasoning": None, "total": None, **numbers,
    }
    return ModelRequest(
        tool=tool, repo_id="repo", session_ref="s", at="2027-01-02T10:00:00.000000Z", usage_ref=ref, model="m",
        thread="main", **known,
    )


def _report(*requests: ModelRequest) -> dict[str, dict[str, Any]]:
    found = UniqueRequests()
    for one in requests:
        found.add(one)
    report = build_cost_report(
        found, {"repo": "r"}, now="2027-01-02T11:00:00.000000Z", since=None, incomplete={}, incomplete_last_at={},
        not_searched=0, stopped_by=None, repos_not_captured=0, restored=False,
    )
    return {tool["tool"]: tool for tool in report["tools"]}


def _known(tool: dict[str, Any]) -> tuple[int | None, ...]:
    names = ("new_input", "cache_read", "cache_write", "output", "reasoning_in_output")
    return tuple(tool[name]["known_total"] for name in names)


def test_codex_has_the_cache_in_its_input_and_the_reasoning_in_its_output() -> None:
    codex = _report(_request(CODEX, "a", input=100, cached=40, output=20, reasoning=5, total=120))[CODEX]
    assert _known(codex) == (60, 40, None, 20, 5) and codex["not_reconciled"] == 0


def test_claude_code_has_its_cache_apart_and_what_it_wrote_once() -> None:
    claude = _report(_request(
        CLAUDE_CODE, "a", input=100, cached=40, cache_write=10, cache_write_5m=7, cache_write_1h=3, output=20,
    ))[CLAUDE_CODE]
    assert _known(claude) == (100, 40, 10, 20, None)


def test_the_same_id_counts_once_and_two_ids_with_the_same_numbers_twice() -> None:
    one = _request(CODEX, "a", input=10, cached=0, output=1)
    tools = _report(one, one, _request(CODEX, "b", input=10, cached=0, output=1),
                    _request(CLAUDE_CODE, "a", input=10, cached=0, output=1))
    assert (tools[CODEX]["requests"], tools[CLAUDE_CODE]["requests"]) == (2, 1), "an id of another tool is another one"
    assert _known(tools[CODEX])[0] == 20


def test_more_cache_than_input_is_named_and_never_negative() -> None:
    codex = _report(_request(CODEX, "a", input=10, cached=40, output=1))[CODEX]
    assert codex["new_input"] == {"known_total": None, "unknown_requests": 1} and codex["not_reconciled"] == 1
