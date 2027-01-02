"""What ``brain dashboard`` lets through: the listed fields, and never a 0 for a number nobody knows."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

import pytest

from superbrain.application import dashboard_snapshot as shot
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.cost_report import COUNTS

CANARY = "canary-password-hunter2"
STEPS = {"offered": 5, "sent": 3, "acknowledged": 2, "declared": 1, "send_unknown": 0}
LESSON_STEPS = {"offered": 4, "sent": 2, "acknowledged": 1, "send_unknown": 2}


def _use() -> dict[str, Any]:
    return {
        "tasks": {"total": 7, "by_tool": {"codex": 3, "claude-code": 4}},
        "skills": {
            "total": 9, "omitted": 0, "all": dict(STEPS),
            "items": [{"title": "Read <b>first</b>", "skill_id": CANARY, **STEPS},
                      {"title": "Idle", **dict.fromkeys(STEPS, 0)}],
        },
        "lessons": {"total": 2, "by_state": {"active": 1, "candidate": 1}, "all": dict(LESSON_STEPS),
                    "items": [CANARY]},
        "coverage": {
            "gaps": [{"repo": CANARY, "status": "open", "gaps": 6, "estimated_events": 9},
                     {"repo": CANARY, "status": "producer", "gaps": 2, "estimated_events": 2},
                     {"repo": CANARY, "status": "closed", "gaps": 50, "estimated_events": 9}],
            "gaps_omitted": 0,
        },
        "trend": {"weeks": [{"week": "2026-12-28", "complete": False, "tasks": 7, "skills": {}}]},
        "repos": {CANARY: {"names": [CANARY], "automatic_capture": False}}, "repos_omitted": 4,
    }


def _sessions() -> dict[str, Any]:
    group = {
        "repo": CANARY, "sessions": 2, "still_open": 1, "ended_with_0": 10, "failed": 3, "no_outcome": 4,
        "sessions_with_missing_records": 1, "not_read": 1, "unreadable": 2,
    }
    return {
        "groups": [{**group, "tool": "claude-code"}, {**group, "tool": "claude-code"}, {**group, "tool": "opencode"}],
        "groups_omitted": 0, "same_failures": [{"command": CANARY, "error": CANARY}],
        "repeated_errors": [{"error": CANARY, "sessions": 2}], "repeated_errors_omitted": 1,
        "coverage": {"older_sessions_not_listed": 0, "notifications_without_a_session": 7,
                     "unavailable": [{"repo": CANARY, "tool": "codex", "sessions": 5}]},
    }


def _numbers(known: int | None, unknown: int) -> dict[str, Any]:
    return {**{name: {"known_total": known, "unknown_requests": unknown} for name in COUNTS},
            "not_reconciled": 1, "no_duplicate_check": 2}


def _cost() -> dict[str, Any]:
    return {
        "groups": [{"repo": CANARY, "tool": "codex", "model": "m", "requests": 2, **_numbers(100, 0)},
                   {"repo": "other", "tool": "codex", "model": "m", "requests": 1, **_numbers(None, 1)},
                   {"repo": "other", "tool": "opencode", "model": "m", "requests": 1, **_numbers(None, 1)}],
        "groups_omitted": 0, "sessions": [{"session_ref": CANARY}],
        "tools": [{"tool": "codex", "incomplete_records": 3}, {"tool": "opencode", "incomplete_records": 0}],
        "coverage": {"stopped_by": None, "restored": False},
    }


def _status() -> dict[str, Any]:
    return {
        "doctor": {"recorded_at": "2027-01-02T10:00:00.000Z", "checks": [
            {"name": "privacy.rescan", "status": "FAIL", "detail": CANARY},
            {"name": "skill.status", "status": "PASS"}]},
        "backups": {"store": "2027-01-02T09:00:00.000Z", "policy": None}, "waiting": {"settings": 1, "skills": 2},
    }


CASES: list[tuple[Callable[[Any], Any], Callable[[], dict[str, Any]]]] = [
    (shot.view_use, _use), (shot.view_sessions, _sessions), (shot.view_cost, _cost), (shot.view_status, _status)]


@pytest.mark.parametrize(("view", "make"), CASES)
def test_only_listed_fields_come_through_and_the_answer_stays_as_it_was(view: Any, make: Any) -> None:
    answer = make()
    before = copy.deepcopy(answer)
    assert CANARY not in str(asdict(view({**answer, "command": CANARY, "later": {"deep": [CANARY]}})))
    assert answer == before


def _places(value: Any, path: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return [place for key, item in items for place in ((*path, key), *_places(item, (*path, key)))]


@pytest.mark.parametrize(("view", "make"), CASES)
def test_a_field_that_is_missing_or_wrong_is_never_read_as_zero(view: Any, make: Any) -> None:
    """Every field is taken out, and every number made negative, one at a time: the same view or a refusal."""
    whole = view(make())
    for place in _places(make()):
        for change in ("drop", "negative"):
            answer = make()
            holder = answer
            for key in place[:-1]:
                holder = holder[key]
            if change == "negative" and type(holder[place[-1]]) is not int:
                continue
            if change == "drop" and isinstance(holder, list):
                continue
            if change == "drop":
                del holder[place[-1]]
            else:
                holder[place[-1]] = -1
            try:
                found = view(answer)
            except BrainError as err:
                assert err.code is ErrorCode.INTEGRITY_FAILURE
            else:
                # a tool, a state or a repository that is not there at all is not a missing number of it
                listed = len(place) == 3 and place[1] in ("by_tool", "by_state") or place == ("repos", CANARY)
                assert found == whole or listed, (place, change)


def test_numbers_are_added_as_the_reports_mean_them() -> None:
    use, sessions, cost = shot.view_use(_use()), shot.view_sessions(_sessions()), shot.view_cost(_cost())
    assert (use.gaps, use.repos_off, use.skills_read, use.skills_read_at_least) == (8, 1, 1, False)
    assert [title for title, _ in use.top_skills] == ["Read <b>first</b>"]
    assert use.lesson_steps.declared is None and use.skill_steps.declared == 1
    assert use.repos_omitted == 4 and (use.lesson_steps.send_unknown, use.skill_steps.send_unknown) == (2, 0)
    assert sessions.without_a_session == 7 and (cost.not_reconciled, cost.no_duplicate_check) == (3, 6)
    claude, opencode, codex = sessions.tools
    assert (claude.not_read, claude.unreadable) == (2, 4)
    assert (claude.sessions, claude.ended_with_0, opencode.sessions) == (4, 20, 2)
    assert (codex.tool, codex.known, codex.sessions) == ("codex", False, 5) and sessions.repeated_errors == 2
    first, second = cost.models
    assert first.requests == 3 and first.tokens["output"] == shot.Tokens(100, 1)
    assert second.tokens["output"] == shot.Tokens(None, 1) and cost.incomplete_by_tool == (("codex", 3),)
    status = shot.view_status(_status())
    assert status.backup_policy_at is None and status.doctor_not_passed == (("privacy.rescan", "FAIL"),)
    assert shot.view_status({**_status(), "doctor": None}).doctor_at is None
    strange = _status()
    strange["doctor"]["checks"][1]["status"] = "LATER"
    assert shot.view_status(strange).doctor_not_passed[1] == ("skill.status", "LATER")


def test_the_number_of_skills_read_says_when_it_is_a_minimum() -> None:
    answer = _use()
    answer["skills"].update(omitted=3, items=[{"title": "Read", **STEPS}])
    assert shot.view_use(answer).skills_read_at_least is True
    answer["skills"]["items"].append({"title": "Idle", **dict.fromkeys(STEPS, 0)})
    assert shot.view_use(answer).skills_read_at_least is False


def test_a_long_or_hidden_name_is_cut_and_shown() -> None:
    answer = _use()
    answer["skills"]["items"][0]["title"] = "a\u202eb\n" + "x" * 200
    [(title, _)] = shot.view_use(answer).top_skills
    assert title.startswith("a\\u202eb\\u000a") and len(title) == shot.MAX_NAME and title.endswith("…")
