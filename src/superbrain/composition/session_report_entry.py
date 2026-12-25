"""``brain report sessions``: failed commands, sessions that went in circles, errors that came back (spec 12.4).

``brain report sessions --profile <file> [--since <time>] [--json]`` asks the running brain and changes nothing.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator, Sequence
from typing import Any

from superbrain.adapters.os import os_adapters
from superbrain.application.usage_report import SESSIONS_PATH
from superbrain.composition._operator_client import load_operator_client, write_error_code
from superbrain.composition.report_entry import ParsedReportCli, _write, parse_args
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.ports.os import OsAdapters


def parse_session_args(args: Sequence[str]) -> ParsedReportCli | None:
    """``None`` for anything that is not exactly this command."""
    return parse_args(["report", *args[2:]]) if list(args[:2]) == ["report", "sessions"] else None


def render_sessions(data: dict[str, Any]) -> Iterator[str]:
    def name(repo: str) -> str:
        return "/".join(data["repos"].get(repo, ())) or repo

    period = f"since {data['since']}" if data["since"] else "everything still kept"
    yield f"Sessions, {data['generated_at']}, {period}"
    yield "Every number is a correlation. It does not show that a skill or a lesson helped."
    yield "Unknown means that neither progress nor a loop was seen, not that all went well."
    for group in data["groups"]:
        results = ", ".join(f"{key} {count}" for key, count in group["results"].items())
        yield ""
        yield (f"{name(group['repo'])}, {group['tool']}: {group['sessions']} ended ({results}), "
               f"open {group['still_open']}")
        rate = "unknown" if group["failure_rate"] is None else f"{group['failure_rate']:.1%}"
        yield (f"  Commands: passed {group['passed']}, failed {group['failed']}, end not known {group['no_outcome']}; "
               f"failure rate {rate}, expected failures included")
        median = group["median_seconds_to_pass"]
        yield (f"  Failed checks that passed after a change: {group['fixed_checks']}"
               + ("" if median is None else f", median {median} s"))
    yield from _more(data["groups_omitted"], "repositories")
    stuck = [item for item in data["sessions"] if item["result"] == "stuck"]
    if stuck:
        yield ""
        yield "Stuck sessions among the latest (tests of a mutation can look the same)"
        for item in stuck:
            yield f"  {item['ended']} {name(item['repo'])}: failed {item['failed']}, passed {item['passed']}"
    yield from _more(data["sessions_omitted"], "older sessions")
    yield ""
    yield "Errors seen in more than one session" + ("" if data["repeated_errors"] else ": none")
    for item in data["repeated_errors"]:
        yield f"  {item['sessions']} sessions, {name(item['repo'])}: {item['error']}"
    yield from _more(data["repeated_errors_omitted"], "errors")
    yield ""
    yield "Sessions that met an error of the session a skill or lesson was written in"
    for item in data["before_and_after"]:
        title = item["title"] or item["item"]
        yield f"  {item['kind']} {title}: before {_share(item['before'])}, after {_share(item['after'])}"
    yield from _more(data["before_and_after_omitted"], "skills or lessons")
    yield f"  {data['without_a_known_error']} without a known error to follow"
    coverage = data["coverage"]
    yield ""
    yield "Not included"
    yield f"  Older notifications not read: {coverage['notifications_not_read']}"
    yield f"  Repositories with automatic capture off: {coverage['repos_not_captured']}"
    for item in coverage["unavailable"]:
        yield f"  {name(item['repo'])}, {item['tool']}: {item['sessions']} sessions; {item['reason']}"
    yield from _more(coverage["unavailable_omitted"], "repositories")


def _share(value: dict[str, Any]) -> str:
    return "unknown" if value["rate"] is None else f"{value['met_an_error_again']} of {value['sessions']}"


def _more(count: int, what: str) -> Iterator[str]:
    if count:
        yield f"  {count} more {what} not shown"


def run_session_report_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    parsed = parse_session_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        client = load_operator_client(parsed.profile_path, os_=os_ if os_ is not None else os_adapters())
        body: dict[str, object] = {} if parsed.since is None else {"since": parsed.since}
        data = dict(unwrap_operator_data(client.call(SESSIONS_PATH, body)))
        if parsed.as_json:  # ASCII, so any console and any program can take it
            sys.stdout.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        else:
            for line in render_sessions(data):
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


def main(argv: Sequence[str] | None = None) -> int:
    return run_session_report_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
