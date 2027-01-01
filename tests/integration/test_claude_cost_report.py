"""SP6 step 3, PR 2: ``brain report cost`` for the requests of Claude Code, where one record holds a list of them.

Requirement source: docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md (3, 6, 10). All data is made up.
"""

from __future__ import annotations

import datetime as dt
import json
import tracemalloc
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from superbrain.application import cost_report as collecting
from superbrain.application.cost_report import COST_PATH
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import ErrorCode
from superbrain.core.wire import encode_envelope, make_success_envelope
from superbrain.ports.session_report import ModelRequest
from superbrain.storage import session_report
from tests.integration.test_claude_usage_capture import ONE, TWO, _asked, _prompt
from tests.integration.test_claude_usage_capture import Host as Claude
from tests.integration.test_cost_report import _ask, _known, _text
from tests.integration.test_model_request_capture import USAGE, _send
from tests.integration.test_session_report import _call, _change, _worked
from tests.integration.test_usage_report import Bureau, refused

T0 = dt.datetime(2026, 12, 20, 8, tzinfo=dt.UTC)
Request = dict[str, Any]


def _at(minute: float) -> str:
    return (T0 + dt.timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _one(name: int | None, **changed: Any) -> Request:
    """A request in the form that the hook stores (test_claude_usage_capture.py)."""
    return {
        "usage_ref": None if name is None else f"sha256:{name:064x}", "at": _at(0), "model": "claude-opus-5-6",
        "thread_kind": "main", "input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10,
        "output_tokens": 7, "ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10, **changed,
    }


def _many(first: int, count: int, **changed: Any) -> list[Request]:
    return [_one(name, **changed) for name in range(first, first + count)]


class Desk:
    """A store in which each record is put as a hook would have left it, the oldest first."""

    def __init__(self, bureau: Bureau, base: Path) -> None:
        self.bureau, self.count = bureau, 0
        self.columns = [row[1] for row in bureau.rows("PRAGMA table_info(capture_events)")]
        [row] = bureau.rows("SELECT * FROM capture_events")
        self.row = dict(zip(self.columns, row, strict=True))
        _change(bureau, "DELETE FROM capture_events")

    def put(self, facts: object, *, minute: float = 0, **changed: Any) -> None:
        self.count += 1
        row = {
            **self.row, "producer_stream": "made", "sequence": self.count, "event_id": f"made-{self.count}",
            "harness_id": "claude-code", "recorded_at": _at(minute), "source_metadata_json": canonical_json(facts),
            **changed,
        }
        _change(
            self.bureau, f"INSERT INTO capture_events ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            *row.values(),
        )

    def claude(self, *requests: Request, incomplete: str | None = None, **more: Any) -> None:
        self.put({"requests": list(requests), "incomplete": incomplete}, **more)

    def codex(self, name: int, **more: Any) -> None:
        facts = {**USAGE, "usage_ref": f"sha256:{name:064x}", "model": "gpt-6.3-astra", "thread_kind": "main"}
        self.put({**facts, **more.pop("facts", {})}, harness_id="codex", **more)

    def ask(self, since: str | None = None) -> dict[str, Any]:
        return _ask(self.bureau, since)

    def parts(self) -> list[int]:
        """How many requests each part has, to the end."""
        sizes, body = [], dict[str, Any]()
        while True:
            part = _call(self.bureau, COST_PATH, body)
            sizes.append(len(part["requests"]))
            if part["next"] is None:
                return sizes
            assert part["next"] < body.get("before", 2**62)
            body = {"before": part["next"]}


@pytest.fixture
def desk(trusted_tmp: Path) -> Iterator[Desk]:
    with _worked(trusted_tmp) as (bureau, host):
        _send(trusted_tmp)
        host.deliver()
        yield Desk(bureau, trusted_tmp)


def _tools(report: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    codex, claude, *_ = report["tools"]
    assert [item["tool"] for item in report["tools"]] == ["codex", "claude-code", "opencode", "antigravity"]
    return codex, claude


# --- from the hook to the screen --------------------------------------------------------------------------------------


def test_two_stops_of_a_real_hook_are_counted_once_and_shown(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, worker):
        host = Claude(trusted_tmp)
        host.write(_prompt(ONE), _asked("a"))
        host.stop(ONE)
        host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), _asked("b", 11))
        host.agent("agent-1.jsonl", _asked("c", 12), changed=12)
        host.stop(TWO)
        worker.deliver()
        store = bureau.rt.root.store_db.read_bytes()
        report = _ask(bureau)
        assert bureau.rt.root.store_db.read_bytes() == store
        codex, claude = _tools(report)
        assert (codex["status"], claude["status"], claude["requests"], claude["money"]) == ("no_data", "ok", 3, None)
        assert {name: claude[name] for name in ("new_input", "cache_read", "cache_write", "output")} == {
            "new_input": _known(6), "cache_read": _known(300), "cache_write": _known(30), "output": _known(21)}
        assert claude["reasoning_in_output"] == {"known_total": None, "unknown_requests": 3}
        assert (claude["not_reconciled"], claude["no_duplicate_check"]) == (0, 0)  # writing to the cache is normal
        assert {kind: part["requests"] for kind, part in claude["by_thread"].items()} == {"main": 2, "subagent": 1}
        [group], [session] = report["groups"], report["sessions"]
        assert (group["tool"], group["model"], session["tool"]) == ("claude-code", "claude-opus-5-6", "claude-code")
        assert (session["first_at"], session["last_at"]) == (
            "2026-12-26T00:00:01.000000Z", "2026-12-26T00:00:12.000000Z")
        assert report["coverage"]["repeated_records"] == 1
        text = _text(report)
        assert "3 requests: new input 6, cache read 300, cache write 30, output 21 (reasoning unknown)" in text
        assert "ws, claude-code, claude-opus-5-6" in text and "not reconciled" not in text
        assert "already counted: 1. Claude Code usually stores a request twice" in text
        assert "ephemeral" not in json.dumps(report) and "no data yet" not in text


# --- one request in several records -----------------------------------------------------------------------------------


COUNTED = ("new_input", "cache_read", "cache_write", "output")
UNKNOWN: Request = dict.fromkeys(name for name in _one(1) if name.endswith("_tokens"))


@pytest.mark.parametrize("per_part", [1, 1_000])
@pytest.mark.parametrize("changed", [
    {"input_tokens": 3}, {"cache_read_input_tokens": 3}, {"cache_creation_input_tokens": 3}, {"output_tokens": 8},
    {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 0}, {"ephemeral_1h_input_tokens": None},
    {"output_tokens": None}, {"model": "claude-other"}, UNKNOWN,
])
def test_records_that_differ_in_anything_make_all_numbers_unknown_in_any_order(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, per_part: int, changed: Request
) -> None:
    monkeypatch.setattr(session_report, "MAX_PART_REQUESTS", per_part)
    monkeypatch.setattr(session_report, "MAX_PART_NS", 60_000_000_000)  # a busy machine must not split a part
    for order in ((0, 1), (1, 0), (0, 0, 1), (0, 1, 0), (1, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 0)):
        _change(desk.bureau, "DELETE FROM capture_events")
        for which in order:
            desk.claude(_one(1, **(changed if which else {})))
        assert desk.parts() == ([1] * len(order) if per_part == 1 else [len(order)])
        report = desk.ask()
        claude = _tools(report)[1]
        assert (claude["requests"], report["coverage"]["repeated_records"]) == (1, len(order) - 1)
        assert [claude[name] for name in COUNTED] == [{"known_total": None, "unknown_requests": 1}] * 4, order
        assert [group["model"] for group in report["groups"]] == [
            "unknown" if "model" in changed else "claude-opus-5-6"]


def test_records_that_agree_keep_their_numbers_whatever_else_differs(desk: Desk) -> None:
    desk.claude(_one(1), minute=1)
    desk.claude(_one(1, at=_at(5), thread_kind="subagent"), minute=2, session_ref="sha256:" + "a" * 64)
    desk.claude(_one(1), incomplete="not_proven", minute=3)
    report = desk.ask()
    claude = _tools(report)[1]
    assert [claude[name] for name in COUNTED] == [_known(2), _known(100), _known(10), _known(7)]
    assert (claude["requests"], report["coverage"]["repeated_records"]) == (1, 2)


@pytest.mark.parametrize("disputed", [0, 1, 2])
def test_a_request_that_one_stop_saw_with_two_numbers_stays_unknown(trusted_tmp: Path, disputed: int) -> None:
    """Both steps after each other: the hook joins the lines of a file, the report joins the records."""
    with _worked(trusted_tmp) as (bureau, worker):
        host = Claude(trusted_tmp)
        for stop in range(3):
            second = [_asked("a", 2, usage={"output_tokens": 8})] if stop == disputed else []
            # another request each time, or the third Stop would be the first one again
            host.write(_prompt(ONE), _asked("a"), *second, _asked(f"b{stop}", 3))
            host.stop(ONE)
            worker.deliver()
        report = _ask(bureau)
        claude = _tools(report)[1]
        assert (claude["requests"], report["coverage"]["repeated_records"]) == (4, 2)
        assert [claude[name] for name in COUNTED] == [_known(6, 1), _known(300, 1), _known(30, 1), _known(21, 1)]
        assert report["coverage"]["incomplete_records"] == 1


def test_codex_keeps_its_newest_record(desk: Desk) -> None:
    desk.codex(1, facts={"output_tokens": 41})
    desk.codex(1, facts={"output_tokens": None})
    codex = _tools(desk.ask())[0]
    assert codex["output"] == {"known_total": None, "unknown_requests": 1}
    assert codex["cache_read"] == _known(11392)


def test_the_newest_record_of_a_request_names_its_session(desk: Desk) -> None:
    desk.claude(_one(1), session_ref="sha256:" + "a" * 64)
    desk.claude(_one(1), session_ref="sha256:" + "b" * 64)
    [session] = desk.ask()["sessions"]
    assert (session["session_ref"], session["requests"]) == ("sha256:" + "b" * 64, 1)


@pytest.mark.parametrize("other", [_one(None), _one(1, usage_ref="r" * 9), _one(1, usage_ref=5), {}, 5, None])
def test_an_entry_without_a_reference_is_no_request_and_the_record_is_incomplete(desk: Desk, other: Any) -> None:
    desk.claude(_one(1), _one(2))
    assert desk.ask()["coverage"]["incomplete_records"] == 0
    desk.claude(_one(3), other, _one(4))
    report = desk.ask()
    claude = _tools(report)[1]
    assert (claude["requests"], claude["no_duplicate_check"], claude["output"]) == (4, 0, _known(28))
    assert report["coverage"]["incomplete_records"] == 1


def test_claude_code_has_no_reasoning_and_no_total_whatever_a_record_says(desk: Desk) -> None:
    desk.claude(_one(1, reasoning_output_tokens=3, total_tokens=9))
    desk.codex(2)
    codex, claude = _tools(desk.ask())
    assert claude["reasoning_in_output"] == {"known_total": None, "unknown_requests": 1}
    assert codex["reasoning_in_output"] == _known(7)
    part = _call(desk.bureau, COST_PATH, {})
    totals = {item.tool: item.total for item in (ModelRequest(*row) for row in part["requests"])}
    assert totals["claude-code"] is None and totals["codex"] is not None


# --- parts ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("oldest_first", "parts"), [
    ([1_000], [1_000]), ([1, 1_000], [1_000, 1]), ([1_000, 1], [1, 1_000]), ([500, 500], [1_000]),
    ([500, 501], [501, 500]), ([850, 300], [300, 850]), ([300, 850], [850, 300]), ([1, 500, 500], [1_000, 1]),
    ([0], [0]), ([500, 0, 500], [1_000]),
])
def test_a_record_that_does_not_fit_is_left_whole_for_the_next_part(
    desk: Desk, oldest_first: list[int], parts: list[int]
) -> None:
    name = 1
    for count in oldest_first:
        desk.claude(*_many(name, count))
        name += count
    assert desk.parts() == parts
    report = desk.ask()
    assert _tools(report)[1]["requests"] == sum(oldest_first) and report["coverage"]["repeated_records"] == 0


def test_a_single_record_larger_than_a_part_is_cut_and_said_to_be_incomplete(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_report, "MAX_PART_REQUESTS", 2)
    desk.claude(_one(9))
    desk.claude(*_many(1, 3))
    desk.claude(_one(8))
    assert desk.parts() == [1, 2, 1]
    report = desk.ask()
    assert (_tools(report)[1]["requests"], report["coverage"]["incomplete_records"]) == (4, 1)


def test_two_tools_mixed_give_the_same_answer_in_parts_of_any_size(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(1, 6):
        desk.codex(number, minute=number)
        desk.claude(_one(100 + number), _one(101 + number), minute=number)
        desk.claude(incomplete="file_unreadable", minute=number)
    whole = desk.ask()
    codex, claude = _tools(whole)
    assert (codex["requests"], claude["requests"], desk.parts()) == (5, 6, [15])
    assert (codex["output"], claude["output"]) == (_known(5 * 42), _known(6 * 7))
    assert (whole["coverage"]["repeated_records"], whole["coverage"]["incomplete_records"]) == (4, 5)
    for step in (1, 2, 500):
        monkeypatch.setattr(session_report, "PART_STEP", step)
        for name, limit in (("MAX_PART_REQUESTS", 2), ("MAX_PART_PLACES", 1), ("MAX_PART_NS", 0)):
            with monkeypatch.context() as patch:
                patch.setattr(session_report, name, limit)
                assert len(desk.parts()) > 1 or (step, name) == (500, "MAX_PART_PLACES")
                assert desk.ask() == whole


def test_heavy_records_are_read_one_at_a_time(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(60):
        desk.claude(*_many(1, 500), minute=number)
    [(size,)] = desk.bureau.rows("SELECT SUM(length(source_metadata_json)) FROM capture_events")
    assert desk.bureau.reports._usage_report is not None
    reader = desk.bureau.reports._usage_report._sessions
    tracemalloc.start()
    try:
        assert len(reader.read_requests("dan", None, None).requests) == 1_000
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert size > 9_000_000 and peak < size / 2
    monkeypatch.setattr(session_report, "MAX_PART_NS", 0)  # the time is checked after each list, not after 500
    assert len(reader.read_requests("dan", None, None).requests) == 500


# --- the period -------------------------------------------------------------------------------------------------------


def test_since_goes_by_the_time_of_each_request_or_of_the_record_if_it_has_none(desk: Desk) -> None:
    desk.claude(_one(1, at=None), minute=9)
    desk.claude(_one(2, at=_at(9)), _one(3, at=_at(10)), _one(4, at=None), _one(5, at="soon"), minute=20)
    desk.claude(_one(6, at=_at(30)), minute=9)  # the clock of the host may be ahead
    desk.codex(7, minute=9)
    desk.codex(8, minute=10)
    codex, claude = _tools(desk.ask(_at(10)))
    assert (codex["requests"], claude["requests"]) == (1, 4)
    [session] = [item for item in desk.ask(_at(10))["sessions"] if item["tool"] == "claude-code"]
    assert (session["first_at"], session["last_at"]) == (_at(10), _at(30))
    codex, claude = _tools(desk.ask())
    assert (codex["requests"], claude["requests"]) == (2, 6)


def test_a_period_without_a_request_has_no_data(desk: Desk) -> None:
    desk.claude(*_many(1, 3), minute=5)
    assert _tools(desk.ask(_at(0)))[1]["requests"] == 3
    report = desk.ask(_at(1))  # the record is in the period, its requests are not
    assert (_tools(report)[1]["status"], report["groups"], report["sessions"]) == ("no_data", [], [])


# --- what is missing --------------------------------------------------------------------------------------------------


def test_records_that_are_incomplete_are_counted_by_their_own_time(desk: Desk) -> None:
    desk.claude(incomplete="file_unreadable", minute=1)
    desk.claude(incomplete="file_unreadable", minute=2)
    report = desk.ask()
    coverage, text = report["coverage"], _text(report)
    assert (coverage["incomplete_records"], coverage["incomplete_last_at"]) == (2, _at(2))
    assert _tools(report)[1]["status"] == "unknown" and _tools(report)[0]["status"] == "no_data"
    assert "Claude Code: unknown. Records were stored, but no request could be read from them." in text
    assert f"2 records are incomplete, the latest from {_at(2)}. A later record may have filled in" in text
    assert desk.ask(_at(2))["coverage"]["incomplete_records"] == 1
    later = desk.ask(_at(3))
    assert (later["coverage"]["incomplete_records"], later["coverage"]["incomplete_last_at"]) == (0, None)
    assert _tools(later)[1]["status"] == "no_data" and "incomplete" not in _text(later)
    desk.claude(_one(1), incomplete="line_broken", minute=3)
    report = desk.ask()
    assert (_tools(report)[1]["status"], report["coverage"]["incomplete_records"]) == ("ok", 3)


def test_an_empty_record_that_is_complete_is_no_data(desk: Desk) -> None:
    desk.claude()
    report = desk.ask()
    assert (_tools(report)[1]["status"], report["coverage"]["incomplete_records"]) == ("no_data", 0)
    text = _text(report)
    assert "Claude Code: no model request was captured. That is missing data, not the absence of use." in text


def test_the_text_names_what_claude_code_never_shows(desk: Desk) -> None:
    desk.claude(_one(1))
    text = _text(desk.ask()).partition("Claude Code, all of it")[2].partition("OpenCode: ")[0]
    for line in ("Money: unknown. Claude Code does not store what a request cost.",
                 "Tokens used to compact a conversation are not included.",
                 "The last turn of a session may be missing if its Stop hook did not run."):
        assert text.count(line) == 1


@pytest.mark.parametrize("facts", [
    {}, {"requests": 5, "incomplete": None}, {"requests": None, "incomplete": None}, {"requests": []},
])
def test_a_list_in_another_form_is_incomplete_and_the_other_records_stay(desk: Desk, facts: dict[str, Any]) -> None:
    desk.claude(_one(1))
    desk.put(facts)
    desk.codex(2)
    report = desk.ask()
    assert [tool["requests"] for tool in _tools(report)] == [1, 1]
    assert report["coverage"]["incomplete_records"] == 1


def test_a_fact_in_another_form_is_unknown(desk: Desk) -> None:
    desk.claude({"usage_ref": f"sha256:{1:064x}", "model": "M" * 9_000, "thread_kind": [1], "at": "9" * 9_000,
                 "input_tokens": True, "cache_read_input_tokens": -1, "output_tokens": 2**60})
    report = desk.ask()
    [group], [session] = report["groups"], report["sessions"]
    assert (group["model"], group["requests"], list(group["by_thread"])) == ("unknown", 1, ["other_thread"])
    assert {group[name]["known_total"] for name in ("new_input", "cache_read", "cache_write", "output")} == {None}
    assert session["first_at"] == _at(0) and "new input unknown, cache read unknown" in _text(report)


@pytest.mark.parametrize("change", ["source_metadata_json = 'no json'", "recorded_at = 'no time'"])
def test_a_damaged_record_stops_the_report_as_it_does_for_codex(desk: Desk, change: str) -> None:
    desk.claude(_one(1))
    assert _tools(desk.ask())[1]["requests"] == 1
    _change(desk.bureau, f"UPDATE capture_events SET {change}")
    with refused(ErrorCode.INTEGRITY_FAILURE):
        desk.ask()


# --- two tools --------------------------------------------------------------------------------------------------------


def test_two_tools_are_never_added_together(desk: Desk) -> None:
    session = "sha256:" + "a" * 64
    desk.codex(1, facts={"model": "same", "cache_write_input_tokens": 1}, session_ref=session)
    desk.claude(_one(1, model="same"), session_ref=session)  # even the reference is the same
    report = desk.ask()
    for item in ("groups", "sessions"):
        assert [(line["tool"], line["requests"]) for line in report[item]] == [("codex", 1), ("claude-code", 1)]
    codex, claude = _tools(report)
    assert (codex["not_reconciled"], claude["not_reconciled"]) == (1, 0)
    assert (codex["new_input"], claude["new_input"]) == (_known(20655 - 11392), _known(2))
    assert report["coverage"]["repeated_records"] == 0


@pytest.mark.parametrize("count", ["cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"])
def test_the_most_used_come_first_with_the_cache_of_claude_code(desk: Desk, count: str) -> None:
    desk.claude(_one(1, model="big", **{count: 200}), session_ref="sha256:" + "a" * 64)
    desk.claude(_one(2, model="small", input_tokens=60), session_ref="sha256:" + "b" * 64)
    report = desk.ask()
    assert [group["model"] for group in report["groups"]] == ["big", "small"]
    assert [item["session_ref"][7] for item in report["sessions"]] == ["a", "b"]


def test_a_report_with_codex_alone_keeps_its_numbers(desk: Desk) -> None:
    for number in (1, 2, 2):
        desk.codex(number)
    before = desk.ask()
    desk.claude(_one(5), incomplete="line_broken")
    after = desk.ask()
    assert before["tools"][0] == after["tools"][0]
    assert before["groups"] == [group for group in after["groups"] if group["tool"] == "codex"]
    assert (before["tools"][0]["requests"], before["tools"][0]["cache_read"]) == (2, _known(2 * 11392))
    assert (before["tools"][1]["status"], before["coverage"]["incomplete_records"]) == ("no_data", 0)


# --- where the command stops ------------------------------------------------------------------------------------------


def test_the_limit_counts_different_requests(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collecting, "MAX_REQUESTS", 3)
    monkeypatch.setattr(session_report, "MAX_PART_NS", 0)
    desk.claude(_one(9))
    for names in ((3,), (1, 2), (1, 2), (1, 2)):
        desk.claude(*map(_one, names))
    report = desk.ask()
    assert (_tools(report)[1]["requests"], report["coverage"]["repeated_records"]) == (3, 4)
    assert report["coverage"]["stopped_by"] == {"limit": "requests", "at": 3}
    assert report["coverage"]["older_records_not_searched"] == 1
    assert "Stopped at the limit of 3 different requests. Older ones are not included." in _text(report)
    _change(desk.bureau, "DELETE FROM capture_events WHERE event_id = 'made-1'")
    _change(desk.bureau, "UPDATE capture_events SET rowid = rowid - 1")
    report = desk.ask()  # exactly as many as the limit, and nothing older
    assert (_tools(report)[1]["requests"], report["coverage"]["stopped_by"]) == (3, None)
    assert "Stopped" not in _text(report)


@pytest.mark.parametrize("facts", [{"requests": [], "incomplete": None}, {"requests": [_one(1)], "incomplete": None}])
def test_the_command_stops_after_so_many_parts_also_empty_ones(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, facts: dict[str, Any]
) -> None:
    monkeypatch.setattr(session_report, "MAX_PART_NS", 0)
    for _ in range(4):
        desk.put(facts)
    for limit, stopped, older in ((4, None, 0), (3, {"limit": "parts", "at": 3}, 1)):
        monkeypatch.setattr(collecting, "MAX_PARTS", limit)
        coverage = (report := desk.ask())["coverage"]
        assert (coverage["stopped_by"], coverage["older_records_not_searched"]) == (stopped, older)
        assert ("Stopped after 3 parts. Older records are not included." in _text(report)) is bool(stopped)


def test_a_tool_that_was_not_reached_is_not_said_to_have_no_data(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_report, "MAX_PART_NS", 0)
    monkeypatch.setattr(collecting, "MAX_REQUESTS", 1)
    desk.codex(1)
    desk.claude(_one(2))
    text = _text(desk.ask())
    assert "Codex: no model request in the records that were searched." in text
    assert "Codex: no model request was captured" not in text


def test_the_limits_are_the_agreed_ones() -> None:
    assert (collecting.MAX_REQUESTS, collecting.MAX_PARTS) == (20_000, 100)
    assert (session_report.MAX_PART_REQUESTS, session_report.MAX_PART_PLACES) == (1_000, 20_000)
    assert session_report.MAX_PART_NS == 200_000_000


# --- the wire ---------------------------------------------------------------------------------------------------------


def test_the_largest_part_fits_the_wire(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    most, repos = 2**53 - 1, [f"r{number:0127d}" for number in range(2)]
    numbers = {name: most for name in _one(1) if name.endswith("_tokens")}
    for number, repo in enumerate(repos):
        desk.claude(*_many(1 + 500 * number, 500, model="m" * 64, thread_kind="other_thread", **numbers),
                    incomplete="turn_without_request", repo_id=repo)
    assert desk.bureau.reports._usage_report is not None
    reader: Any = desk.bureau.reports._usage_report._sessions
    monkeypatch.setattr(reader, "_repos", lambda _owner: (repos, 0))
    reply = _call(desk.bureau, COST_PATH, {})
    assert (len(reply["requests"]), reply["incomplete"], reply["next"]) == (
        1_000, {"claude-code": 2}, None)
    names: Any = {f"r{number:0127d}": "n" * collecting.MAX_NAME for number in range(1_000)}
    assert len(encode_envelope(make_success_envelope({**reply, "repos": names}))) < 950_000
    assert _tools(desk.ask())[1]["cache_write"] == _known(1_000 * most)
