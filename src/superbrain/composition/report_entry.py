"""``brain report``: show what the brain recorded about its own use (spec 12.3).

``brain report --profile <file> [--since <time>] [--json]`` asks the running brain and changes nothing. ``--json``
prints everything. The lines shown without it leave out ids and where a skill was
written, and say how many entries are not shown.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from superbrain.adapters.os import os_adapters
from superbrain.application.usage_report import REPORT_PATH, parse_since
from superbrain.composition._operator_client import load_operator_client, write_error_code
from superbrain.composition.review_web_entry import unwrap_operator_data
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import print_failure_detail
from superbrain.core.visible_text import visible_text
from superbrain.ports.os import OsAdapters


@dataclass(frozen=True)
class ParsedReportCli:
    profile_path: Path
    since: str | None = None
    as_json: bool = False


def parse_args(args: Sequence[str]) -> ParsedReportCli | None:
    """``None`` for anything that is not exactly this command."""
    if not args or args[0] != "report":
        return None
    given: dict[str, str] = {}
    rest = iter(args[1:])
    for token in rest:
        if token in given or token not in ("--profile", "--since", "--json"):
            return None
        given[token] = "yes" if token == "--json" else next(rest, "")
        if not given[token]:
            return None
    profile = Path(given.get("--profile", ""))
    if not profile.is_absolute() or ".." in profile.parts or "\x00" in str(profile):
        return None
    since = given.get("--since")
    if since is not None:
        try:
            parse_since(since)
        except BrainError:
            return None
    return ParsedReportCli(profile, since, "--json" in given)


# --- text ------------------------------------------------------------------------------------------------------------


def render(data: dict[str, Any]) -> Iterator[str]:
    """The report as lines. Every number comes from ``data``; only entries without any use are counted here."""
    period = f"since {data['since']}" if data["since"] else "everything recorded"
    yield f"Brain report, {data['generated_at']}, {period}"
    yield "Every number is a correlation. It does not show that a skill or a lesson helped."
    yield "Numbers are tasks, counted once each. Declared is what the agent said, not evidence."
    yield ""
    yield f"Tasks prepared: {data['tasks']['total']}{_by(data['tasks']['by_tool'])}"
    yield from _skills(data)
    yield from _lessons(data["lessons"])
    yield ""
    yield f"Approvals: {data['approvals']['total']}"
    for item in data["approvals"]["groups"]:
        yield f"  {item['count']} x {item['action']}, {item['channel']}, {item['assurance']}, risk {item['risk']}"
    yield from _more(data["approvals"]["groups_omitted"], "kinds of approval")
    if data["approvals"]["latest"]:
        yield "  Latest"
    for item in data["approvals"]["latest"]:
        level = f"{item['channel']}, {item['assurance']}, risk {item['risk']}"
        yield f"    {item['at']} {item['action']} {item['subject']}: {level}"
    yield from _more(data["approvals"]["omitted"], "older approvals")
    yield ""
    yield "Cost"
    for name, title in (("jev", "Jev"), ("session_review", "Reviews after a session")):
        cost = data["cost"][name]
        known = "nothing known" if cost["known_total"] is None else f"{cost['known_total']} known"
        yield f"  {title}: {cost['calls']} calls, {known}, cost unknown for {cost['unknown_calls']}"
    yield from _coverage(data)
    yield ""
    tier = data["durability"]
    yield f"Durability: {tier['tier']}" + "".join(f"; {reason}" for reason in tier["reasons"]) + f" ({tier['basis']})"
    yield from _trend(data["trend"])
    yield ""
    yield "Not measured"
    for item in data["not_measured"]:
        yield f"  {item['name'].replace('_', ' ')}: {item['reason']}"


def _more(count: int, what: str) -> Iterator[str]:
    if count:
        yield f"  {count} more {what} not shown"


def _by(counts: dict[str, int]) -> str:
    return f" ({', '.join(f'{name} {count}' for name, count in counts.items())})" if counts else ""


def _steps(item: dict[str, Any]) -> str:
    text = f"offered {item['offered']}, sent {item['sent']}"
    if item.get("sent_without_offer_id"):
        text += f" ({item['sent_without_offer_id']} without naming an offer)"
    if item["send_unknown"]:
        text += f", sending unknown {item['send_unknown']}"
    text += f", acknowledged {item['acknowledged']}"
    if "declared" in item:
        said = ", ".join(f"{name} {count}" for name, count in item.get("declared_outcomes", {}).items() if count)
        text += f", declared {item['declared']}" + (f" ({said})" if said else "")
    return text


def _repo(data: dict[str, Any], repo_id: str | None) -> str:
    if repo_id is None:
        return "unknown repository"
    return "/".join(data["repos"].get(repo_id, {}).get("names", [])) or repo_id


def _reuse(value: dict[str, int] | None) -> str:
    return "unknown" if value is None else f"sent {value['sent']}, acknowledged {value['acknowledged']}"


def _skills(data: dict[str, Any]) -> Iterator[str]:
    skills = data["skills"]
    yield ""
    yield f"Skills: {skills['total']}; {_steps(skills['all'])}"
    written = skills["versions_written_by"]
    yield f"  Versions written: agent {written['agent']}, review {written['review']}, import {written['import']}"
    yield f"  Versions sent: {skills['versions_sent']}, patched afterwards: {skills['versions_sent_and_then_patched']}"
    if skills["used_but_no_longer_stored"]:
        yield f"  Used but no longer stored: {skills['used_but_no_longer_stored']}"
    idle = 0
    for item in skills["items"]:
        if not item["by_version_repo_and_tool"]:
            idle += 1
            continue
        yield f"  {item['title']} [{item['scope']}, {item['state']}, by {item['written_by']}]"
        yield f"    versions: {item['versions']}{_by(item['versions_by_state'])}"
        yield f"    {_steps(item)}"
        yield f"    in another repository: {_reuse(item['reused_in_another_repo'])}"
        yield f"    in another tool: {_reuse(item['reused_in_another_tool'])}"
        for row in item["by_version_repo_and_tool"]:
            version = f"version {row['revision']} ({row['variant']}, {row['state']})"
            yield f"    - {_repo(data, row['repo'])}, {row['tool']}, {version}: {_steps(row)}"
        if item["rows_omitted"]:
            yield f"    ({item['rows_omitted']} more rows not shown)"
    if idle:
        yield f"  {idle} skills were not offered or read"
    if skills["omitted"]:
        yield f"  {skills['omitted']} more skills not shown"


def _lessons(lessons: dict[str, Any]) -> Iterator[str]:
    yield ""
    yield f"Lessons: {lessons['total']}{_by(lessons['by_state'])}; {_steps(lessons['all'])}"
    idle = 0
    for item in lessons["items"]:
        if not (item["offered"] or item["sent"] or item["send_unknown"]):
            idle += 1
            continue
        yield f"  {item['lesson_id']} [{item['kind']}, {item['state']}]: {_steps(item)}, benefit not measured"
    if idle:
        yield f"  {idle} lessons were not offered or read"
    if lessons["omitted"]:
        yield f"  {lessons['omitted']} more lessons not shown"


def _coverage(data: dict[str, Any]) -> Iterator[str]:
    yield ""
    yield "Coverage (tools report different things, so do not compare them)"
    for repo_id, fact in data["repos"].items():
        more = f" and {fact['names_omitted']} more names" if fact["names_omitted"] else ""
        yield f"  {_repo(data, repo_id)}{more}: automatic capture {'on' if fact['automatic_capture'] else 'off'}"
    yield from _more(data["repos_omitted"], "repositories")
    for item in data["coverage"]["events"]:
        place = f"{_repo(data, item['repo'])}, {item['tool']}, {item['verification']}"
        yield f"  {place}: {item['events']} events in {item['sessions']} sessions"
    for item in data["coverage"]["gaps"]:
        yield (
            f"  {_repo(data, item['repo'])}: {item['gaps']} {item['status']} gaps, "
            f"about {item['estimated_events']} events"
        )
    yield from _more(data["coverage"]["events_omitted"], "lines of events")
    yield from _more(data["coverage"]["gaps_omitted"], "lines of gaps")
    if not data["coverage"]["events"]:
        yield "  No event was captured. That is missing data, not the absence of errors."


def _trend(trend: dict[str, Any]) -> Iterator[str]:
    yield ""
    enough = "" if trend["status"] == "ok" else " (fewer than two whole weeks, too little for a trend)"
    yield f"By week, from Monday, UTC{enough}"
    for week in trend["weeks"]:
        mark = "" if week["complete"] else ", not a whole week"
        yield f"  {week['week']}{mark}: {week['tasks']} tasks; skills {_steps(week['skills'])}"
    if trend["omitted"]:
        yield f"  {trend['omitted']} older weeks not shown"


# --- command ---------------------------------------------------------------------------------------------------------


def _write(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(visible_text(text).encode(encoding, "backslashreplace").decode(encoding) + "\n")


def run_report_cli(args: Sequence[str], *, os_: OsAdapters | None = None) -> int:
    parsed = parse_args(args)
    if parsed is None:
        write_error_code(ErrorCode.INVALID_INPUT)
        return 2
    try:
        client = load_operator_client(parsed.profile_path, os_=os_ if os_ is not None else os_adapters())
        body: dict[str, object] = {} if parsed.since is None else {"since": parsed.since}
        data = dict(unwrap_operator_data(client.call(REPORT_PATH, body)))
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


def main(argv: Sequence[str] | None = None) -> int:
    return run_report_cli(list(sys.argv[1:] if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
