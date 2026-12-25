"""SP6 step 1: how ``brain report`` counts (spec 12.1, 12.3), without a store."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import pytest

from superbrain.composition.report_entry import parse_args, render
from superbrain.domain.usage_report import MAX_ROWS_PER_SKILL, MAX_SKILLS, build_report
from superbrain.ports.usage_report import (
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
        "item": item, "family_id": family, "variant": "default", "revision": int(item.split(".")[2]), "title": family,
        "scope": "project", "state": "active", "author": "agent", "created_at": MONDAY, "base": None,
        "origin_repo": "home", "origin_tool": "claude-code", **change,
    })


def use(step: UseStep, task: str = "t1", *, item: str = "s1.0.1", repo: str = "home", tool: str = "claude-code",
        at: dt.datetime = MONDAY, **more: Any) -> Use:
    return Use(step, item, task, repo, tool, at, **more)


def report(since: dt.datetime | None = None, **facts: Any) -> dict[str, Any]:
    data: dict[str, Any] = build_report(UsageFacts(**facts), now=NOW, since=since)
    json.dumps(data, allow_nan=False)
    shown = "\n".join(render({**data, "durability": {"tier": "power_loss_durable", "reasons": []}}))
    assert "correlation" in shown and "Not measured" in shown
    return data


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
    assert len(json.dumps(report(skills=versions, skill_uses=uses))) < 1_048_576 * 0.8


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
    trend = report(since=midnight, tasks=tasks)["trend"]
    assert [(item["week"], item["complete"]) for item in trend["weeks"]] == [
        ("2026-12-07", True), ("2026-12-14", True), ("2026-12-21", False)
    ]
    assert trend["status"] == "ok"
    assert report(since=MONDAY, tasks=tasks)["trend"]["status"] == "insufficient_data"
    assert report()["trend"] == {"status": "insufficient_data", "weeks": [], "omitted": 0}


def test_a_week_without_a_task_is_shown_as_empty() -> None:
    tasks = (TaskFact("a", "home", "x", MONDAY), TaskFact("b", "home", "x", MONDAY + dt.timedelta(days=14)))
    assert [item["tasks"] for item in report(tasks=tasks)["trend"]["weeks"]] == [1, 0, 1]


def test_no_captured_event_is_shown_as_missing_data() -> None:
    data = report(gaps=(GapFact(None, "open", 2, 5),), repos={"home": RepoFact(("app",), False)})
    text = "\n".join(render({**data, "durability": {"tier": "unavailable", "reasons": []}}))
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
