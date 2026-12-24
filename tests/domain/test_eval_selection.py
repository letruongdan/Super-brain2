"""SP5 step 6: the offline evaluation counts what it says it counts.

Requirement source: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (9, 12.2, 12.4, O5). All skills
and cases here are made up. The real ones stay on the owner's computer.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import scripts.eval_selection as tool

NAMES = ("pdf-forms", "stage-lights", "bread-baking", "ledger-check")
TEXTS = ("fill and merge pdf forms", "dim the stage lights", "bake sourdough bread", "match a ledger to a statement")
POOL = [
    *({"id": f"s{i}", "name": NAMES[i], "description": TEXTS[i]} for i in range(len(NAMES))),
    *({"id": f"x{i}", "name": f"other-{i}", "description": f"unrelated chore number {i}"} for i in range(60)),
]
CASES: dict[str, Any] = {
    "tasks": [
        {"id": "t1", "en": "merge two pdf forms", "vi": "gộp hai biểu mẫu"},
        {"id": "t2", "en": "dim stage lights", "vi": "giảm đèn stage"},
        {"id": "t3", "en": "learn french verbs", "vi": "học động từ"},
    ],
    "chains": [],
}
LABELS: dict[str, Any] = {
    "tasks": {"t1": {"best": ["s0"], "ok": []}, "t2": {"best": ["s1"], "ok": ["s0"]}, "t3": {"best": [], "ok": []}},
    "chains": {},
}


def _measure(**changes: Any) -> dict[str, Any]:
    setting = {"language": "en", "pool_size": 64, "cap": 40, "orders": 5, **changes}
    return tool.measure(POOL, CASES["tasks"], LABELS["tasks"], **setting)


def test_a_cap_smaller_than_the_pool_loses_right_skills_before_scoring() -> None:
    small, whole = _measure(cap=40, orders=20), _measure(cap=64, orders=20)
    assert small["dropped_worst"] > 0
    assert whole["dropped_worst"] == 0
    assert whole["found_worst"] == {5: 2, 10: 2, 15: 2, 20: 2}
    assert small["found_worst"][20] < 2
    assert (whole["with_a_match"], whole["without_a_match"]) == (2, 1)


def test_a_pool_that_fits_the_cap_loses_nothing_and_always_holds_the_right_skills() -> None:
    result = _measure(pool_size=10, cap=40)
    assert (result["dropped_worst"], result["found_worst"][5], result["first_worst"]) == (0, 2, 2)


def test_languages_are_counted_apart() -> None:
    result = _measure(language="vi", cap=64)
    assert result["found_worst"][20] == 1  # only the request that shares a word with the description
    assert result["offered_without_a_match_worst"] == 0


def test_a_request_can_be_measured_in_both_languages_at_once() -> None:
    assert _measure(language="vi+en", cap=64)["found_worst"][20] == 2


def test_the_same_input_gives_the_same_result() -> None:
    first, second = _measure(), _measure()
    for result in (first, second):
        assert result.pop("p95_ms") >= 0
    assert first == second


def test_first_counts_only_a_right_skill_at_the_top_and_offered_counts_needless_lists() -> None:
    pool = [{"id": "a", "name": "alpha", "description": "gamma"}, {"id": "b", "name": "beta", "description": "beta"},
            *({"id": f"x{n}", "name": f"other{n}", "description": f"chore{n}"} for n in range(10))]
    tasks = [{"id": "top", "en": "alpha", "vi": ""}, {"id": "second", "en": "alpha gamma beta", "vi": ""},
             {"id": "needless", "en": "alpha", "vi": ""}, {"id": "nothing", "en": "delta", "vi": ""}]
    labels: dict[str, Any] = {"top": {"best": ["a"]}, "second": {"best": ["b"]}, "needless": {"best": []},
                              "nothing": {"best": []}}
    result = tool.measure(pool, tasks, labels, language="en", pool_size=12, cap=12, orders=3)
    assert (result["found_worst"][5], result["first_worst"], result["first_mean"]) == (2, 1, 1.0)
    assert (result["offered_without_a_match_worst"], result["dropped_mean"]) == (1, 0.0)


def test_the_reported_pool_size_is_the_number_of_skills_measured() -> None:
    assert _measure(pool_size=100)["pool_size"] == len(POOL)


@pytest.mark.parametrize(("count", "expected"), [(1, 1), (20, 19), (21, 20), (100, 95), (1200, 1140)])
def test_p95_is_the_smallest_time_that_covers_95_percent(count: int, expected: int) -> None:
    assert tool.p95([float(n) for n in range(count, 0, -1)]) == expected


def test_a_result_cut_by_the_budget_is_counted() -> None:
    pool = [{"id": f"p{i}", "name": f"pdf-{i}", "description": "pdf " + "word " * 60} for i in range(30)]
    tasks = [{"id": "t1", "en": "pdf", "vi": "pdf"}]
    labels = {"t1": {"best": ["p0"], "ok": []}}
    cut = tool.measure(pool, tasks, labels, language="en", pool_size=30, cap=40, orders=1, budget=300)
    whole = tool.measure(pool, tasks, labels, language="en", pool_size=30, cap=40, orders=1, budget=100_000)
    assert (cut["cut_worst"][10], whole["cut_worst"][10]) == (1, 0)


@pytest.mark.parametrize(
    ("counts", "smallest"), [({5: 27, 10: 29, 15: 30, 20: 30}, 10), ({5: 30, 10: 30, 15: 30, 20: 30}, 5),
                             ({5: 10, 10: 20, 15: 28, 20: 30}, 20)],
)
def test_the_smallest_list_that_misses_at_most_one_more(counts: dict[int, int], smallest: int) -> None:
    assert tool.smallest_return_count(counts) == smallest


# --- usefulness of a lesson (spec 12.4) ---


def _seen(task: str, useful: bool | None, revision: str = "a@1") -> dict[str, Any]:
    return {"revision": revision, "task": task, "useful": useful}


def test_usefulness_counts_each_task_once_and_missing_evidence_apart() -> None:
    seen = [_seen("t1", True), _seen("t1", True), _seen("t2", False), _seen("t3", True), _seen("t4", False),
            _seen("t5", None)]
    assert tool.usefulness(seen) == {"a@1": {"useful": 2, "judged": 4, "missing": 1, "rate": "2/4"}}


def test_usefulness_is_unknown_without_a_judged_task() -> None:
    assert tool.usefulness([_seen("t1", None)])["a@1"]["rate"] == "unknown"


def test_a_retry_that_proved_useless_and_then_useful_is_not_judged() -> None:
    assert tool.usefulness([_seen("t1", True), _seen("t1", False)])["a@1"] == {
        "useful": 0, "judged": 0, "missing": 1, "rate": "unknown"
    }


def test_revisions_are_counted_apart() -> None:
    result = tool.usefulness([_seen("t1", True), _seen("t1", False, "a@2")])
    assert (result["a@1"]["rate"], result["a@2"]["rate"]) == ("1/1", "0/1")


# --- lessons from an environment failure ---


def _steps(*steps: tuple[str, str, str]) -> list[dict[str, str]]:
    return [{"do": do, "result": result, "message": message} for do, result, message in steps]


@pytest.mark.parametrize(
    ("before", "message", "after"),
    [
        ("pytest a.py", "No module named pytest", "uv run pytest a.py"),
        ("python3 x.py", "'python3' is not recognized as an internal or external command", "python x.py"),
        ("tool-x up -d", "tool-x: command not found", "tool x up -d"),
        ("run --dir=/a job", "PermissionError: [Errno 13]", "run --dir=/b job"),
        ("pytest a.py", "No module named mine", "PYTHONPATH=src pytest a.py"),
    ],
)
def test_the_same_job_run_another_way_is_a_candidate(before: str, message: str, after: str) -> None:
    assert tool.shows_environment_lesson(_steps((before, "failed", message), (after, "passed", "")))


@pytest.mark.parametrize(
    "steps",
    [
        (("pytest a.py", "failed", "assert 3 == 4"), ("uv run pytest a.py", "passed", "")),
        (("pytest a.py", "failed", "No module named pytest"), ("uv run pytest b.py", "passed", "")),
        (("pytest a.py", "failed", "No module named pytest"), ("uv run pytest a.py", "failed", "no lock file")),
        (("pytest a.py", "failed", "No module named pytest"), ("edit a.py", "edit", ""),
         ("uv run pytest a.py", "passed", "")),
        (("pytest a.py", "failed", "No module named x"), ("pytest a.py", "passed", "")),
        (("bat f.txt", "failed", "bat: command not found"), ("rm f.txt", "passed", "")),
        (("pytest a.py", "failed", "No module named pytest"), ("uv run pytest a.py --ignore=a.py", "passed", "")),
        (("pytest a.py", "failed", "No module named pytest"),),
        (),
    ],
)
def test_anything_else_is_not_a_candidate(steps: tuple[tuple[str, str, str], ...]) -> None:
    assert not tool.shows_environment_lesson(_steps(*steps))


# --- the command ---


def _files(folder: Path, labels: dict[str, Any]) -> list[str]:
    cases = {**CASES, "chains": [
        {"id": "e1", "steps": _steps(("pytest a.py", "failed", "No module named pytest"),
                                     ("uv run pytest a.py", "passed", ""))}]}
    out = []
    for name, value in (("pool", {"skills": POOL}), ("cases", cases), ("labels", labels)):
        path = folder / f"{name}.json"
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        out += [f"--{name}", str(path)]
    return out


def test_the_command_prints_counts_and_digests_but_no_skill_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tool.main([*_files(tmp_path, {**LABELS, "chains": {"e1": True}}), "--orders", "2"]) == 0
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert set(report["digests"]) == {"pool", "cases", "labels"}
    assert report["environment"] == {"right": 1, "wrong": 0, "expected": 1, "not_expected": 0, "missed_ids": [],
                                     "wrong_ids": []}
    assert {row["pool_size"] for row in report["selection"]} == {40, 64}
    assert {row["language"] for row in report["selection"]} == {"en", "vi", "vi+en"}
    assert "sourdough" not in printed and "pdf-forms" not in printed


@pytest.mark.parametrize("kind", ["pool", "tasks", "chains"])
def test_the_command_refuses_an_id_used_twice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    args = _files(tmp_path, {**LABELS, "chains": {"e1": True}})
    path = tmp_path / ("pool.json" if kind == "pool" else "cases.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["skills" if kind == "pool" else kind]
    items.append(items[0])
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit):
        tool.main(args)
    assert "used twice" in capsys.readouterr().err


@pytest.mark.parametrize(
    "labels",
    [
        {"tasks": {"t1": {"best": ["s0"], "ok": []}}, "chains": {"e1": True}},
        {"tasks": {**LABELS["tasks"], "t3": {"best": ["nobody"], "ok": []}}, "chains": {"e1": True}},
        {"tasks": LABELS["tasks"], "chains": {}},
    ],
)
def test_the_command_refuses_labels_that_do_not_fit_the_cases(tmp_path: Path, labels: dict[str, Any]) -> None:
    with pytest.raises(SystemExit):
        tool.main(_files(tmp_path, labels))
