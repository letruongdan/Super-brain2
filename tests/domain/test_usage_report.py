"""SP6 step 1: how ``brain report`` counts (spec 12.1, 12.3), without a store."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import pytest

from superbrain.composition.report_entry import parse_args, render
from superbrain.domain.usage_report import MAX_APPROVALS, MAX_ROWS_PER_SKILL, MAX_SKILLS, build_report
from superbrain.ports.usage_report import (
    ApprovalFact,
    CaptureFact,
    CostFact,
    GapFact,
    RepoFact,
    SkillVersion,
    TaskFact,
    UsageFacts,
    Use,
    UseStep,
)

MONDAY = dt.datetime(2026, 12, 7, 9, tzinfo=dt.UTC)
NOW = MONDAY + dt.timedelta(days=16)


def version(item: str = "s1.0.1", family: str = "fam", **change: Any) -> SkillVersion:
    return SkillVersion(**{
        "item": item, "family_id": family, "variant": "default", "revision": int(item.rsplit(".", 1)[1]),
        "title": family, "scope": "project", "state": "active", "author": "agent", "created_at": MONDAY,
        "base": None, "origin_repo": "home", "origin_tool": "claude-code", **change,
    })


def use(step: UseStep, task: str = "t1", *, item: str = "s1.0.1", repo: str = "home", tool: str = "claude-code",
        at: dt.datetime = MONDAY, **more: Any) -> Use:
    return Use(step, item, task, repo, tool, at, **more)


def report(since: dt.datetime | None = None, **facts: Any) -> dict[str, Any]:
    data: dict[str, Any] = build_report(UsageFacts(**facts), now=NOW, since=since)
    json.dumps(data, allow_nan=False)
    shown = "\n".join(render({**data, "durability": {"tier": "power_loss_durable", "reasons": [], "basis": "b"}}))
    assert "correlation" in shown and "Not measured" in shown
    return data


def shown_text(data: dict[str, Any]) -> str:
    return "\n".join(render({**data, "durability": {"tier": "unavailable", "reasons": [], "basis": "b"}}))


def test_a_task_counts_once_in_each_step_however_often_it_happened() -> None:
    uses = (use(UseStep.OFFERED), use(UseStep.OFFERED), use(UseStep.SENT), use(UseStep.SENT, direct=True),
            use(UseStep.SENT, "t2", direct=True), use(UseStep.ACKNOWLEDGED, "t2"))
    [skill] = report(skills=(version(),), skill_uses=uses)["skills"]["items"]
    assert (skill["offered"], skill["sent"], skill["sent_without_offer_id"], skill["acknowledged"]) == (1, 2, 2, 1)
    assert skill["declared"] == 0


def test_a_task_shared_by_two_tools_is_not_counted_twice_in_the_total() -> None:
    uses = (use(UseStep.SENT), use(UseStep.SENT, tool="codex-cli"))
    data = report(skills=(version(),), skill_uses=uses)
    [skill] = data["skills"]["items"]
    assert [row["sent"] for row in skill["by_version_repo_and_tool"]] == [1, 1]
    assert skill["sent"] == 1 and data["skills"]["all"]["sent"] == 1


def test_reuse_is_counted_against_the_place_the_first_version_was_written() -> None:
    versions = (version(), version("s2.0.2", base="s1.0.1", origin_repo="away", origin_tool="codex-cli",
                                   created_at=MONDAY + dt.timedelta(days=1)))
    uses = (use(UseStep.SENT), use(UseStep.SENT, "t2", item="s2.0.2", repo="away", tool="codex-cli"),
            use(UseStep.ACKNOWLEDGED, "t2", item="s2.0.2", repo="away", tool="codex-cli"),
            use(UseStep.SENT, "t3", tool="codex-cli"))
    [skill] = report(skills=versions, skill_uses=uses)["skills"]["items"]
    assert skill["versions"] == 2
    assert skill["reused_in_another_repo"] == {"sent": 1, "acknowledged": 1}
    assert skill["reused_in_another_tool"] == {"sent": 2, "acknowledged": 1}


def test_reuse_of_a_skill_with_no_known_origin_is_unknown_and_not_zero() -> None:
    imported = version(author="import", origin_repo=None, origin_tool=None)
    [skill] = report(skills=(imported,), skill_uses=(use(UseStep.SENT),))["skills"]["items"]
    assert skill["reused_in_another_repo"] is None and skill["reused_in_another_tool"] is None


def test_a_tool_that_is_not_known_is_not_taken_for_another_tool() -> None:
    [skill] = report(skills=(version(),), skill_uses=(use(UseStep.SENT, tool="unknown"),))["skills"]["items"]
    assert skill["reused_in_another_tool"] == {"sent": 0, "acknowledged": 0}
    assert [row["tool"] for row in skill["by_version_repo_and_tool"]] == ["unknown"]


def test_what_an_agent_says_is_kept_apart_with_its_outcome() -> None:
    uses = (use(UseStep.DECLARED, outcome="success"), use(UseStep.DECLARED, outcome="failure"),
            use(UseStep.DECLARED, "t2", outcome="unknown"))
    [skill] = report(skills=(version(),), skill_uses=uses)["skills"]["items"]
    assert skill["declared"] == 2 and skill["declared_outcomes"] == {"success": 1, "failure": 1, "unknown": 1}
    assert skill["sent"] == skill["acknowledged"] == 0


@pytest.mark.parametrize(("days", "patched"), [(1, 1), (-1, 0)])
def test_only_a_version_written_after_the_text_was_sent_is_a_patch_after_use(days: int, patched: int) -> None:
    later = version("s2.0.2", base="s1.0.1", created_at=MONDAY + dt.timedelta(days=days))
    skills = report(skills=(version(created_at=MONDAY - dt.timedelta(days=9)), later),
                    skill_uses=(use(UseStep.SENT),))["skills"]
    assert (skills["versions_sent"], skills["versions_sent_and_then_patched"]) == (1, patched)


def test_a_later_reading_does_not_hide_the_patch_after_the_first_one() -> None:
    later = version("s2.0.2", base="s1.0.1", created_at=MONDAY + dt.timedelta(days=1))
    uses = (use(UseStep.SENT), use(UseStep.SENT, "t2", at=MONDAY + dt.timedelta(days=2)))
    assert report(skills=(version(), later), skill_uses=uses)["skills"]["versions_sent_and_then_patched"] == 1


@pytest.mark.parametrize("state", ["pending_approval", "rejected", "revoked", "quarantined"])
def test_a_version_that_is_not_in_use_does_not_speak_for_the_skill(state: str) -> None:
    later = version("s2.0.2", base="s1.0.1", title="other", state=state,
                    created_at=MONDAY + dt.timedelta(days=1))
    skills = report(skills=(version(scope="owner"), later), skill_uses=(use(UseStep.SENT),))["skills"]
    [skill] = skills["items"]
    assert (skill["skill_id"], skill["title"], skill["scope"], skill["state"]) == ("s1", "fam", "owner", "active")
    assert skill["versions_by_state"] == {"active": 1, state: 1}
    assert skills["versions_sent_and_then_patched"] == 0


def test_the_shared_version_speaks_for_the_skill_before_the_copy_of_one_repository() -> None:
    copy = version("s2.0.2", base="s1.0.1", created_at=MONDAY + dt.timedelta(days=1))
    skills = report(skills=(version(scope="owner"), copy), skill_uses=(use(UseStep.SENT),))["skills"]
    assert (skills["items"][0]["skill_id"], skills["items"][0]["scope"]) == ("s1", "owner")
    assert skills["versions_sent_and_then_patched"] == 1


@pytest.mark.parametrize(("states", "shown"), [
    (("replaced", "active"), "active"), (("active", "revoked"), "active"), (("dormant", "pending_approval"), "dormant"),
    (("dormant", "revoked"), "dormant"), (("dormant", "quarantined"), "dormant"), (("replaced", "revoked"), "replaced"),
    (("dormant", "replaced"), "dormant"), (("replaced", "pending_approval"), "replaced"),
    (("pending_approval", "rejected"), "pending_approval"), (("revoked", "rejected"), "revoked"),
])
def test_a_version_that_can_be_used_less_does_not_hide_the_other(states: tuple[str, str], shown: str) -> None:
    for order in (states, states[::-1]):
        versions = tuple(
            version(f"s{n}.0.{n}", state=state, variant=f"v{n}", created_at=MONDAY + dt.timedelta(days=n))
            for n, state in enumerate(order, 1)
        )
        assert report(skills=versions)["skills"]["items"][0]["state"] == shown


def test_another_way_of_doing_it_is_neither_the_name_of_the_skill_nor_a_patch() -> None:
    other = version("s2.0.2", base="s1.0.1", title="Another way", variant="v2", scope="owner",
                    created_at=MONDAY + dt.timedelta(days=1))
    better = version("s3.0.3", base="s2.0.2", variant="v2", created_at=MONDAY + dt.timedelta(days=2))
    uses = (use(UseStep.SENT), use(UseStep.SENT, "t2", item=other.item, at=other.created_at))
    skills = report(skills=(version(), other), skill_uses=uses)["skills"]
    assert (skills["items"][0]["skill_id"], skills["items"][0]["title"]) == ("s1", "fam")
    assert (skills["versions_sent"], skills["versions_sent_and_then_patched"]) == (2, 0)
    skills = report(skills=(version(), other, better), skill_uses=uses)["skills"]
    assert skills["versions_sent_and_then_patched"] == 1, "a new version of the other way is a patch of it"


def test_versions_of_the_same_moment_are_ordered_by_their_number() -> None:
    versions = (version("s1.0.2", origin_repo="away"), version("s9.0.1"))
    [skill] = report(skills=versions)["skills"]["items"]
    assert skill["origin"]["repo"] == "home" and skill["skill_id"] == "s1"


def test_an_id_with_dots_is_kept_whole() -> None:
    dotted = version("org.hash.v2.0.1", revision=1)
    [skill] = report(skills=(dotted,), skill_uses=(use(UseStep.SENT, item=dotted.item),))["skills"]["items"]
    assert skill["skill_id"] == skill["by_version_repo_and_tool"][0]["skill_id"] == "org.hash.v2"


def test_a_skill_that_is_gone_is_named_and_an_idle_one_is_listed_with_zeros() -> None:
    skills = report(skills=(version(),), skill_uses=(use(UseStep.SENT, item="gone.0.1"),))["skills"]
    assert skills["used_but_no_longer_stored"] == 1 and skills["all"]["sent"] == 1
    assert [item["sent"] for item in skills["items"]] == [0]


def test_what_does_not_fit_is_counted_and_the_most_used_come_first() -> None:
    versions = tuple(version(f"s{n}.0.1", f"fam-{n:03d}") for n in range(MAX_SKILLS + 3))
    uses = tuple(use(UseStep.SENT, item="s102.0.1", repo=f"r{n}") for n in range(MAX_ROWS_PER_SKILL + 2))
    skills = report(skills=versions, skill_uses=uses)["skills"]
    assert skills["total"] == MAX_SKILLS + 3 and len(skills["items"]) == MAX_SKILLS and skills["omitted"] == 3
    assert skills["items"][0]["title"] == "fam-102" and skills["items"][0]["rows_omitted"] == 2


def test_the_largest_report_still_fits_in_one_reply() -> None:
    title = "\u1ebf" * 128
    versions = tuple(version(f"{n:036d}.0.1", f"fam-{n:03d}", title=title) for n in range(MAX_SKILLS))
    uses = tuple(
        use(step, f"{t:036d}", item=v.item, repo=f"{t:036d}", tool="t" * 32)
        for v in versions for t in range(MAX_ROWS_PER_SKILL) for step in (UseStep.SENT, UseStep.DECLARED)
    )
    data = report(skills=versions, skill_uses=uses)
    assert len(json.dumps(data)) < 1_048_576 * 0.9 and data["skills"]["omitted"] == 0


def _longest_list(value: Any) -> int:
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return max([len(value) if isinstance(value, list) else 0, *map(_longest_list, children)])


def test_a_report_with_very_long_names_and_many_repositories_is_cut_and_says_so() -> None:
    def name(kind: str, number: int) -> str:
        return f"{kind}{number:04d}".ljust(128, "x")

    title = "\U0001f600" * 128
    versions = tuple(version(f"{name('s', n)}.0.1", name("f", n), title=title) for n in range(150))
    uses = tuple(use(UseStep.SENT, item=v.item, repo=name("r", n), tool=name("t", n)) for v in versions
                 for n in range(12))
    data = report(
        skills=versions, skill_uses=uses,
        approvals=tuple(ApprovalFact(NOW, name("a", n), title, "high", name("c", n), "x") for n in range(1100)),
        capture=tuple(CaptureFact(name("r", n), "x", "v", n, 1) for n in range(1100)),
        gaps=tuple(GapFact(name("r", n), "open", 1, 1) for n in range(1100)),
        repos={name("r", n): RepoFact(tuple(name("w", k) for k in range(1100)), True) for n in range(300)},
    )
    assert len(json.dumps(data)) < 1_048_576 * 0.9 and _longest_list(data) <= 1024
    assert data["skills"]["total"] == 150 == len(data["skills"]["items"]) + data["skills"]["omitted"]
    assert data["repos_omitted"] + len(data["repos"]) == 300
    [repo, *_] = data["repos"].values()
    assert repo["names_omitted"] + len(repo["names"]) == 1100
    cover, signed = data["coverage"], data["approvals"]
    assert cover["events_omitted"] + len(cover["events"]) == cover["gaps_omitted"] + len(cover["gaps"]) == 1100
    assert cover["events"][0]["events"] == 1099, "the largest come first"
    assert signed["groups_omitted"] + len(signed["groups"]) == signed["omitted"] + len(signed["latest"]) == 1100


def test_each_of_the_latest_approvals_is_shown_and_the_rest_is_counted() -> None:
    signed = tuple(
        ApprovalFact(MONDAY + dt.timedelta(minutes=n), "lesson_confirm", f"subject-{n:03d}" + "z" * 300, "low",
                     "ssh_key", "strong") for n in range(MAX_APPROVALS + 10)
    )
    data = report(approvals=signed)
    assert data["approvals"]["omitted"] == 10 and data["approvals"]["latest"][0]["subject"].startswith("subject-059")
    assert data["approvals"]["latest"][0]["subject"].endswith("z...")
    text = shown_text(data)
    assert "subject-059" in text and "subject-010" in text and "subject-009" not in text
    assert "ssh_key, strong, risk low" in text and "10 more older approvals not shown" in text


def test_the_lines_by_week_show_what_agents_said() -> None:
    data = report(skills=(version(),), skill_uses=(use(UseStep.DECLARED, outcome="success"),))
    [week] = [line for line in shown_text(data).splitlines() if line.startswith("  2026-12-07")]
    assert "declared 1" in week


def test_an_unknown_cost_stays_out_of_the_sum_and_is_counted() -> None:
    costs = (CostFact("jev", NOW, "0.10"), CostFact("jev", NOW, "0.20"), CostFact("jev", NOW, None),
             CostFact("session_review", NOW, None))
    cost = report(costs=costs)["cost"]
    assert cost["jev"] == {"calls": 3, "known_calls": 2, "unknown_calls": 1, "known_total": "0.30"}
    assert cost["session_review"]["known_total"] is None


def test_weeks_that_are_cut_do_not_make_a_trend() -> None:
    week = dt.timedelta(days=7)
    midnight = MONDAY.replace(hour=0)
    tasks = tuple(TaskFact(f"t{n}", "home", "claude-code", MONDAY + week * n) for n in range(3))
    trend = report(since=midnight, tasks=tasks, first_task=midnight)["trend"]
    assert [(item["week"], item["complete"]) for item in trend["weeks"]] == [
        ("2026-12-07", True), ("2026-12-14", True), ("2026-12-21", False)
    ]
    assert trend["status"] == "ok"
    assert report(since=MONDAY, tasks=tasks)["trend"]["status"] == "insufficient_data"
    assert report()["trend"] == {"status": "insufficient_data", "weeks": [], "omitted": 0}


def test_weeks_without_a_task_at_either_end_of_the_period_are_shown() -> None:
    midnight = MONDAY.replace(hour=0)
    first = MONDAY - dt.timedelta(days=30)
    middle = (TaskFact("a", "home", "x", MONDAY + dt.timedelta(days=7)),)
    trend = report(since=midnight, tasks=middle, first_task=first)["trend"]
    assert trend["status"] == "ok"
    assert [(week["tasks"], week["complete"]) for week in trend["weeks"]] == [(0, True), (1, True), (0, False)]
    assert [week["tasks"] for week in report(since=midnight, first_task=first)["trend"]["weeks"]] == [0, 0, 0]


def test_the_time_before_the_first_task_ever_is_not_shown_as_empty_weeks() -> None:
    trend = report(since=MONDAY - dt.timedelta(days=300), tasks=(TaskFact("a", "home", "x", MONDAY),),
                   first_task=MONDAY)["trend"]
    assert [week["complete"] for week in trend["weeks"]] == [False, True, False] and trend["omitted"] == 0


def test_a_week_without_a_task_is_shown_as_empty() -> None:
    tasks = (TaskFact("a", "home", "x", MONDAY), TaskFact("b", "home", "x", MONDAY + dt.timedelta(days=14)))
    assert [item["tasks"] for item in report(tasks=tasks)["trend"]["weeks"]] == [1, 0, 1]


def test_no_captured_event_is_shown_as_missing_data() -> None:
    data = report(gaps=(GapFact(None, "open", 2, 5),), repos={"home": RepoFact(("app",), False)})
    text = "\n".join(render({**data, "durability": {"tier": "unavailable", "reasons": [], "basis": "b"}}))
    assert "missing data, not the absence of errors" in text
    assert "app: automatic capture off" in text and "unknown repository: 2 open gaps" in text
    assert {"observed_use", "lesson_benefit"} <= {item["name"] for item in data["not_measured"]}


@pytest.mark.parametrize("args", [
    [], ["report"], ["report", "--profile"], ["report", "--profile", "rel.json"], ["report", "--profile", "{p}", "x"],
    ["report", "--profile", "{p}", "--since", "yesterday"], ["report", "--profile", "{p}", "--json", "--json"],
    ["report", "--profile", "{p}", "--since", "2026-12-25T10:00"], ["report", "--profile", "{p}", "--profile", "{p}"],
])
def test_anything_else_on_the_command_line_is_refused(args: list[str], tmp_path: Any) -> None:
    assert parse_args([arg.format(p=tmp_path / "p.json") for arg in args]) is None


def test_the_command_line_takes_a_day_or_a_moment(tmp_path: Any) -> None:
    path = str(tmp_path / "p.json")
    for since in ("2026-12-25", "2026-12-25T10:36:00+07:00", "2026-12-25T03:36:00Z"):
        parsed = parse_args(["report", "--profile", path, "--since", since, "--json"])
        assert parsed is not None and (parsed.since, parsed.as_json) == (since, True)
