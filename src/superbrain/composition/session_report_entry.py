"""``brain report sessions``: how commands ended, and which failures came back (spec 12.4).

``brain report sessions --profile <file> [--since <time>] [--json]`` asks the running brain and changes nothing.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from superbrain.adapters.os import os_adapters
from superbrain.application.session_report import Ask, collect_session_report
from superbrain.composition._operator_client import load_operator_client, write_error_code
from superbrain.composition.report_entry import ParsedReportCli, _write, parse_args
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.domain.session_signals import NOT_COMPARED
from superbrain.ports.os import OsAdapters


def parse_session_args(args: Sequence[str]) -> ParsedReportCli | None:
    """``None`` for anything that is not exactly this command."""
    return parse_args(["report", *args[2:]]) if list(args[:2]) == ["report", "sessions"] else None


def render_sessions(data: dict[str, Any]) -> Iterator[str]:
    def name(repo: str) -> str:
        return "/".join(data["repos"].get(repo, ())) or repo

    period = "everything still kept, less what is named at the end"
    if data["since"]:
        period = f"with something since {data['since']}"
    yield f"Sessions, {data['generated_at']}, {period}"
    yield "Every number is a correlation. It does not show that a skill or a lesson helped."
    yield "Exit code 0 does not show that every part of a pipe, a list of commands or a script worked."
    yield "The numbers say what was seen. Whether a session went in circles is for you to judge."
    for group in data["groups"]:
        yield ""
        yield (f"{name(group['repo'])}, {group['tool']}: {group['sessions']} ended, "
               f"{group['sessions_with_missing_records']} of them with missing records")
        yield (f"  Not among them: {group['still_open']} still open, {group['without_a_command_or_edit']} without a"
               f" command or edit, {group['not_read']} not read")
        yield (f"  Commands: {group['ended_with_0']} ended with 0, {group['failed']} failed,"
               f" {group['no_outcome']} with an unknown end")
        if group["unreadable"]:
            yield f"  Notifications that can no longer be read, so commands may be missing: {group['unreadable']}"
        rate = group["failure_rate"]
        yield "  Failure rate: " + ("unknown" if rate is None else f"{rate:.1%}, expected failures included")
        median = group["median_seconds_to_0"]
        yield (f"  Commands that failed, and ended with 0 after a file changed: {group['later_zeros']}"
               + ("" if median is None else f", median {median} s"))
    yield from _more(data["groups_omitted"], "repositories")
    yield ""
    yield ("Commands that failed several times in a row with the same output"
           + ("" if data["same_failures"] else ": none"))
    if data["same_failures"]:
        yield f"  Not compared: {NOT_COMPARED}"
    for item in data["same_failures"]:
        yield (f"  {item['times']} times, {item['after_an_edit']} of them after a file changed, {name(item['repo'])},"
               f" {item['first_at']} to {item['last_at']}")
        yield f"    {item['command']}"
        if item["error"]:
            yield f"    {item['error']}"
    yield from _more(data["same_failures_omitted"], "commands")
    yield ""
    yield ("Commands that failed, and ended with 0 the next time, after a file changed"
           + ("" if data["later_zeros"] else ": none"))
    for item in data["later_zeros"]:
        took = "the clock went back" if item["seconds"] is None else f"{item['seconds']:.0f} s after the first failure"
        yield f"  {item['failures']} failures before, {took}, {name(item['repo'])}, {item['at']}"
        yield f"    {item['command']}"
    yield from _more(data["later_zeros_omitted"], "commands")
    yield ""
    yield ("Lines that name an error, printed in more than one session (the cause may differ)"
           + ("" if data["repeated_errors"] else ": none"))
    for item in data["repeated_errors"]:
        yield f"  {item['sessions']} sessions, {name(item['repo'])}: {item['error']}"
    yield from _more(data["repeated_errors_omitted"], "errors")
    yield ""
    yield "Sessions that printed one of the error lines of the session a skill or lesson was written in"
    for item in data["before_and_after"]:
        yield f"  {item['kind']} {item['title'] or item['item']}, first offered {item['first_offered']}"
        for side in ("before", "after"):
            found = item[side]
            yield (f"    {side}: seen in {found['seen']} of {found['sessions']} sessions,"
                   f" {found['partly_read']} of them only partly read; {found['not_read']} more not read")
    yield from _more(data["before_and_after_omitted"], "skills or lessons")
    yield (f"  Not followed: {data['never_offered']} never offered, {data['without_a_known_error']} without a known"
           " error")
    coverage = data["coverage"]
    yield ""
    yield "Not included"
    yield f"  Ended sessions not read, to keep this short: {coverage['ended_sessions_not_read']}"
    yield f"  Older sessions not listed: {coverage['older_sessions_not_listed']}"
    yield f"  Notifications that name no session: {coverage['notifications_without_a_session']}"
    yield f"  Repositories with automatic capture off: {coverage['repos_not_captured']}"
    for item in coverage["unavailable"]:
        yield f"  {name(item['repo'])}, {item['tool']}: {item['sessions']} sessions; {item['reason']}"


def _more(count: int, what: str) -> Iterator[str]:
    if count:
        yield f"  {count} more {what} not shown"


def run_collected_report(
    parsed: ParsedReportCli | None, collect: Callable[[Ask, str | None], dict[str, Any]],
    render: Callable[[dict[str, Any]], Iterator[str]], *, os_: OsAdapters | None = None,
) -> int:
    """Run a report that the command line puts together from several answers."""
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        client = load_operator_client(parsed.profile_path, os_=os_ if os_ is not None else os_adapters())
        data = collect(lambda path, body: dict(unwrap_operator_data(client.call(path, body))), parsed.since)
        if parsed.as_json:  # ASCII, so any console and any program can take it
            sys.stdout.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        else:
            for line in render(data):
                _write(" ".join(line.splitlines()) if line else "")
        sys.stdout.flush()
        return 0
    except BrainError as err:
        write_error_code(err.code)
        print_failure_detail()
        return 1
    except OSError:
        write_error_code(ErrorCode.IO_ERROR)
        print_failure_detail()
        return 1


def run_session_report_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    return run_collected_report(parse_session_args(args), collect_session_report, render_sessions, os_=os_)


def main(argv: Sequence[str] | None = None) -> int:
    return run_session_report_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
