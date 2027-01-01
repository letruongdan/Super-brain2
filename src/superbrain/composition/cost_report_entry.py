"""``brain report cost``: the tokens of each model request that the hooks passed on (SP6 step 3).

``brain report cost --profile <file> [--since <time>] [--json]`` asks the running brain and changes nothing.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from typing import Any

from superbrain.application.cost_report import collect_cost_report
from superbrain.composition.report_entry import ParsedReportCli, _more, parse_args
from superbrain.composition.session_report_entry import run_collected_report
from superbrain.ports.session_report import ANTIGRAVITY, CLAUDE_CODE, CODEX, OPENCODE


def parse_cost_args(args: Sequence[str]) -> ParsedReportCli | None:
    """``None`` for anything that is not exactly this command."""
    return parse_args(["report", *args[2:]]) if list(args[:2]) == ["report", "cost"] else None


_NO_COMPACTION = "Tokens used to compact a conversation are not included."
_LAST_TURN = "The last turn of a session may be missing if its Stop hook did not run."
_TOOLS = {
    CODEX: ("Codex", "Money: unknown. Codex does not say what a request cost."),
    CLAUDE_CODE: (
        "Claude Code", "Money: unknown. Claude Code does not store what a request cost.", _NO_COMPACTION, _LAST_TURN),
    OPENCODE: (
        "OpenCode", "Money: unknown. What OpenCode shows is worked out from a list of prices.",
        "OpenCode writes 0 for a number that the provider did not give, so a 0 in a sum may be missing.",
        "The request that gives a session its name is not included, nor one that was cut off when OpenCode closed.",
        _NO_COMPACTION),
    ANTIGRAVITY: ("Antigravity", "Money: unknown. Antigravity does not say what a request cost.",
        "Its output includes the reasoning, and what was written to the cache is not stated.",
        "Its Stop hook does not run after a refused call. The next one makes up for one turn before it, not for more.",
        _LAST_TURN),
}


def _requests(count: int) -> str:
    return f"{count:,} request" + ("" if count == 1 else "s")


def _count(found: dict[str, Any], what: str = "") -> str:
    total, unknown = found["known_total"], found["unknown_requests"]
    if total is None:
        return "unknown"
    if not unknown:
        return f"{total:,}{what}"
    return f"at least {total:,}{what}, {_requests(unknown)} unknown" if what else (
        f"at least {total:,} ({_requests(unknown)} unknown)"
    )


def _tokens(item: dict[str, Any]) -> str:
    reasoning = _count(item["reasoning_in_output"], " of it reasoning")
    return (
        f"new input {_count(item['new_input'])}, cache read {_count(item['cache_read'])}, cache write"
        f" {_count(item['cache_write'])}, output {_count(item['output'])} "
        + ("(reasoning unknown)" if reasoning == "unknown" else f"({reasoning})")
    )


def _numbers(item: dict[str, Any]) -> Iterator[str]:
    yield f"  {_requests(item['requests'])}: {_tokens(item)}"
    for kind, part in item["by_thread"].items():
        yield f"    {kind}: {_requests(part['requests'])}: {_tokens(part)}"
    if item["not_reconciled"]:
        yield (f"    {_requests(item['not_reconciled'])} not reconciled: the numbers do not add up, or tokens were"
               " written to the cache and it is not known whether the input includes them")
    if item["no_duplicate_check"]:
        yield f"    {_requests(item['no_duplicate_check'])} cannot be checked for duplicates"


def _tool(name: str, found: dict[str, Any], searched_all: bool) -> Iterator[str]:
    if found["status"] == "ok":
        yield f"{name}, all of it"
        yield from _numbers(found)
    elif found["status"] == "unknown":
        yield f"{name}: unknown. Records were stored, but no request could be read from them."
    elif searched_all:
        yield f"{name}: no model request was captured. That is missing data, not the absence of use."
    else:
        yield f"{name}: no model request in the records that were searched."


def render_cost(data: dict[str, Any]) -> Iterator[str]:
    def name(repo: str) -> str:
        return data["repos"].get(repo) or repo

    coverage, stopped = data["coverage"], data["coverage"]["stopped_by"]
    period = f"since {data['since']}" if data["since"] else "everything still kept"
    yield f"Tokens, {data['generated_at']}, {period}, less what is named at the end"
    yield "What was lost on the way is not counted, so these numbers are a minimum, unless a request that cannot be"
    yield "checked for duplicates was stored twice."
    yield "They can be higher than what Codex shows, because they include its sub-agents and reviews."
    yield "Every number is a correlation. It does not show what a task, a skill or a lesson cost."
    yield ""
    for found in data["tools"]:
        title, *notes = _TOOLS[found["tool"]]
        yield from _tool(title, found, stopped is None)
        if count := found["incomplete_records"]:
            yield (f"  {count} record{' is' if count == 1 else 's are'} incomplete, the latest from"
                   f" {found['incomplete_last_at']}. A later record may have filled in what was missing.")
        yield from (f"  {note}" for note in notes)
    if data["groups"]:
        yield ""
        yield "By repository, tool and model, the most tokens first"
    for item in data["groups"]:
        yield f"{name(item['repo'])}, {item['tool']}, {item['model']}"
        yield from _numbers(item)
    yield from _more(data["groups_omitted"], "lines of a repository and a model")
    if data["sessions"]:
        yield ""
        yield "Sessions that used the most tokens"
        yield "Requests for which Codex named no session are shown as one session for each checkout."
    for item in data["sessions"]:
        session = item["session_ref"].removeprefix("sha256:")[:12]
        yield f"{name(item['repo'])}, {item['tool']}, session {session}, {item['first_at']} to {item['last_at']}"
        yield from _numbers(item)
    yield from _more(data["sessions_omitted"], "sessions")
    yield ""
    yield "Not included"
    yield (f"  Records of a request that was already counted: {coverage['repeated_records']}. Claude Code usually"
           " stores a request twice, and that is normal.")
    nowhere = coverage["requests_without_a_session"]
    yield f"  Requests stored without a session, so they are in no session above: {nowhere}"
    older = coverage["older_records_not_searched"]
    yield f"  Older captured records of any kind that were not searched, at most: {older}"
    if stopped is not None:
        yield (f"  Stopped at the limit of {stopped['at']:,} different requests. Older ones are not included."
               if stopped["limit"] == "requests"
               else f"  Stopped after {stopped['at']:,} parts. Older records are not included.")
    yield f"  Repositories with automatic capture off: {coverage['repos_not_captured']}"
    if coverage["restored"]:
        yield "  The store was restored from a backup, so numbers from before that may be gone"


def run_cost_report_cli(args: Sequence[str]) -> int:
    return run_collected_report(parse_cost_args(args), collect_cost_report, render_cost)


def main(argv: Sequence[str] | None = None) -> int:
    return run_cost_report_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
