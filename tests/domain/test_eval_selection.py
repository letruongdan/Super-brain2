"""SP5 step 6: the offline evaluation counts what it says it counts.

Requirement source: docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (9, 12.2, 12.4, O5). All skills
and cases here are made up. The real ones stay on the owner's computer.
"""

from __future__ import annotations

import hashlib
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
    assert (result["found_worst"][5], result["first_worst"], result["offered_without_a_match_worst"]) == (2, 1, 1)


def test_every_worst_number_is_that_of_the_least_favourable_order() -> None:
    """Only one of the three skills is scored, so each number is 0 in some orders and 1 in others."""
    pool = [{"id": "a", "name": "alpha", "description": "alpha"}, {"id": "b", "name": "beta", "description": "beta"},
            {"id": "c", "name": "chore", "description": "chore"}]
    tasks = [{"id": "match", "en": "alpha", "vi": ""}, {"id": "needless", "en": "beta", "vi": ""}]
    labels: dict[str, Any] = {"match": {"best": ["a"]}, "needless": {"best": []}}

    def run(orders: int) -> dict[str, Any]:
        result = tool.measure(pool, tasks, labels, language="en", pool_size=3, cap=1, orders=orders, budget=1)
        del result["p95_ms"]
        return result

    zeros, ones = dict.fromkeys(tool.RETURN_COUNTS, 0), dict.fromkeys(tool.RETURN_COUNTS, 1)
    assert run(20) == {
        "language": "en", "pool_size": 3, "cap": 1, "orders": 20, "with_a_match": 1, "without_a_match": 1,
        "dropped_worst": 1, "found_worst": zeros, "first_worst": 0, "offered_without_a_match_worst": 1,
        "cut_worst": ones,
    }


def test_a_right_skill_counts_only_in_lists_long_enough_to_hold_it() -> None:
    better = [{"id": f"p{i}", "name": f"p{i}", "description": "pdf form"} for i in range(7)]
    others = [{"id": f"o{i}", "name": f"o{i}", "description": "chore"} for i in range(20)]
    pool = [*better, {"id": "right", "name": "right", "description": "pdf"}, *others]
    tasks = [{"id": "t", "en": "", "vi": "pdf form"}]
    result = tool.measure(pool, tasks, {"t": {"best": ["right"]}}, language="vi", pool_size=28, cap=28, orders=3)
    assert result["found_worst"] == {5: 0, 10: 1, 15: 1, 20: 1}
    assert (result["language"], result["orders"], result["first_worst"]) == ("vi", 3, 0)


def test_the_reported_time_is_the_p95_of_every_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []

    def fake(times: Any) -> float:
        seen.append(len(times))
        return 7.0

    monkeypatch.setattr(tool, "p95", fake)
    assert (_measure(orders=2)["p95_ms"], seen) == (7.0, [2 * len(CASES["tasks"])])


def test_the_reported_pool_size_is_the_number_of_skills_measured() -> None:
    assert _measure(pool_size=100)["pool_size"] == len(POOL)


@pytest.mark.parametrize(("count", "expected"), [(1, 1), (2, 2), (10, 10), (19, 19), (20, 19), (22, 21), (1200, 1140)])
def test_p95_is_the_smallest_time_that_covers_95_percent(count: int, expected: int) -> None:
    assert tool.p95([float(n) for n in range(count, 0, -1)]) == expected


def test_a_result_cut_by_the_budget_is_counted() -> None:
    pool = [{"id": f"p{i}", "name": f"pdf-{i}", "description": "pdf " + "word " * 60} for i in range(30)]
    tasks = [{"id": "t1", "en": "pdf", "vi": "pdf"}]
    labels = {"t1": {"best": ["p0"], "ok": []}}
    cut = tool.measure(pool, tasks, labels, language="en", pool_size=30, cap=40, orders=1, budget=300)
    whole = tool.measure(pool, tasks, labels, language="en", pool_size=30, cap=40, orders=1, budget=100_000)
    assert set(cut["cut_worst"].values()) == {1}
    assert set(whole["cut_worst"].values()) == {0}
    some = tool.measure(pool, tasks, labels, language="en", pool_size=30, cap=40, orders=1, budget=2_000)
    assert some["cut_worst"] == {5: 0, 10: 0, 15: 1, 20: 1}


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


CHAINS = {"e1": True, "e2": False, "e3": True, "e4": False}


def _files(folder: Path, labels: dict[str, Any]) -> list[str]:
    solved = _steps(("pytest a.py", "failed", "No module named pytest"), ("uv run pytest a.py", "passed", ""))
    chains = [{"id": "e1", "steps": solved}, {"id": "e2", "steps": solved}, {"id": "e3", "steps": []},
              {"id": "e4", "steps": []}]
    cases = {**CASES, "chains": chains}
    out = []
    for name, value in (("pool", {"skills": POOL}), ("cases", cases), ("labels", labels)):
        path = folder / f"{name}.json"
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        out += [f"--{name}", str(path)]
    return out


def test_the_command_prints_counts_and_digests_but_no_skill_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _files(tmp_path, {**LABELS, "chains": CHAINS})
    assert tool.main([*args, "--orders", "2"]) == 0
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert report["digests"] == {
        name: "sha256:" + hashlib.sha256((tmp_path / f"{name}.json").read_bytes()).hexdigest()
        for name in ("pool", "cases", "labels")
    }
    assert report["environment"] == {"right": 1, "wrong": 1, "expected": 2, "not_expected": 2, "missed_ids": ["e3"],
                                     "wrong_ids": ["e2"]}
    expected = []
    for size, cap in ((40, 40), (64, 40), (64, 64)):
        for language in ("en", "vi", "vi+en"):
            row = _measure(language=language, pool_size=size, cap=cap, orders=2)
            expected.append({**row, "smallest_return_count": tool.smallest_return_count(row["found_worst"])})
    for row in (*report["selection"], *expected):
        del row["p95_ms"]
    assert report["selection"] == json.loads(json.dumps(expected))
    assert "sourdough" not in printed and "pdf-forms" not in printed


@pytest.mark.parametrize("kind", ["pool", "tasks", "chains"])
def test_the_command_refuses_an_id_used_twice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str
) -> None:
    args = _files(tmp_path, {**LABELS, "chains": CHAINS})
    path = tmp_path / ("pool.json" if kind == "pool" else "cases.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data["skills" if kind == "pool" else kind]
    items.append(items[0])
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit):
        tool.main(args)
    assert "used twice" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("labels", "said"),
    [
        ({"tasks": {"t1": {"best": ["s0"], "ok": []}}, "chains": CHAINS}, "exactly the tasks"),
        ({"tasks": {**LABELS["tasks"], "t3": {"best": ["nobody"], "ok": []}}, "chains": CHAINS}, "not in the pool"),
        ({"tasks": {**LABELS["tasks"], "t3": {"best": [], "ok": ["nobody"]}}, "chains": CHAINS}, "not in the pool"),
        ({"tasks": LABELS["tasks"], "chains": {}}, "exactly the chains"),
    ],
)
def test_the_command_refuses_labels_that_do_not_fit_the_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], labels: dict[str, Any], said: str
) -> None:
    with pytest.raises(SystemExit):
        tool.main(_files(tmp_path, labels))
    assert said in capsys.readouterr().err


@pytest.mark.parametrize("orders", ["0", "-1"])
def test_the_command_refuses_to_measure_no_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], orders: str
) -> None:
    with pytest.raises(SystemExit):
        tool.main([*_files(tmp_path, {**LABELS, "chains": CHAINS}), "--orders", orders])
    assert "at least 1" in capsys.readouterr().err


@pytest.mark.parametrize("empty", ["pool", "tasks"])
def test_the_command_refuses_to_measure_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], empty: str
) -> None:
    args = _files(tmp_path, {"tasks": {}, "chains": CHAINS} if empty == "tasks" else {**LABELS, "chains": CHAINS})
    path = tmp_path / ("pool.json" if empty == "pool" else "cases.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["skills" if empty == "pool" else "tasks"] = []
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit):
        tool.main(args)
    assert "to measure" in capsys.readouterr().err
