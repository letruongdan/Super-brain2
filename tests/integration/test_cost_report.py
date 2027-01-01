"""SP6 step 3: ``brain report cost`` from the hook to the lines on the screen, and what it says it does not know."""

from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application import cost_report as collecting
from superbrain.application.cost_report import COST_PATH, collect_cost_report
from superbrain.cli.main import _parse_cli_args
from superbrain.composition.cost_report_entry import parse_cost_args, render_cost
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import ErrorCode
from superbrain.core.wire import encode_envelope, make_success_envelope
from superbrain.domain import cost_report
from superbrain.storage import session_report
from tests.integration.test_connect_harness import _keypair, _run
from tests.integration.test_lesson_evidence import Host
from tests.integration.test_model_request_capture import THREAD, USAGE, _send, _stamp
from tests.integration.test_session_report import RED, _call, _change, _worked
from tests.integration.test_usage_report import Bureau, refused
from tests.support.inc2_cli import InstalledServeProcess

NEW = USAGE["input_tokens"] - USAGE["cached_input_tokens"]
MAIN: dict[str, Any] = {}
AGENT: dict[str, Any] = {"agent_id": "a1", "thread_id": THREAD}
REVIEW: dict[str, Any] = {"thread_id": THREAD}


def _ask(bureau: Bureau, since: str | None = None) -> dict[str, Any]:
    return collect_cost_report(lambda path, body: _call(bureau, path, body), since)


def _text(report: dict[str, Any]) -> str:
    return "\n".join(render_cost(report))


def _known(total: int, unknown: int = 0) -> dict[str, int | None]:
    return {"known_total": total, "unknown_requests": unknown}


def _used(bureau: Bureau, host: Host, base: Path, *sent: dict[str, Any]) -> None:
    """Each one a request of its own, unless it names its request, at the time of the test."""
    [(stored,)] = bureau.rows("SELECT COUNT(*) FROM capture_events")
    for number, item in enumerate(sent):
        _send(base, **{"request_id": f"request-{stored}-{number}", **item})
    host.deliver()
    _change(bureau, "UPDATE capture_events SET recorded_at = ? WHERE kind = 'model_request' AND"
            " recorded_at NOT LIKE '%.000000Z'", _stamp(bureau.clock.now()))


def _fill(bureau: Bureau, count: int, **changed: str) -> None:
    """``count`` copies of the last record, each a request of its own, without a file for each."""
    columns = [row[1] for row in bureau.rows("PRAGMA table_info(capture_events)")]
    made = {
        "producer_stream": "'filled'", "sequence": "n", "event_id": "'filled-' || n",
        "source_metadata_json": "CAST(json_set(CAST(source_metadata_json AS TEXT), '$.usage_ref',"
        " 'sha256:' || printf('%064x', n)) AS BLOB)", **changed,
    }
    _change(
        bureau, f"WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < {count})"
        f" INSERT INTO capture_events ({', '.join(columns)}) SELECT {', '.join(made.get(c, c) for c in columns)}"
        " FROM c, (SELECT * FROM capture_events ORDER BY rowid DESC LIMIT 1)",
    )


def test_every_kind_of_token_is_added_by_repository_model_and_thread(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN, MAIN, AGENT, REVIEW, {"model": "gpt-6.3-mini"})
        store = bureau.rt.root.store_db.read_bytes()
        report = _ask(bureau)
        assert bureau.rt.root.store_db.read_bytes() == store
        big, small = report["groups"]
        assert (big["repo"], big["tool"], big["model"]) == (bureau.scope.repo_id, "codex", "gpt-6.3-astra")
        assert (small["model"], small["requests"]) == ("gpt-6.3-mini", 1)
        assert {key: big[key] for key in ("requests", "money", "new_input", "cache_read", "cache_write", "output",
                                          "reasoning_in_output")} == {
            "requests": 4, "money": None, "new_input": _known(4 * NEW), "cache_read": _known(4 * 11392),
            "cache_write": _known(0), "output": _known(4 * 42), "reasoning_in_output": _known(4 * 7),
        }
        assert {kind: item["requests"] for kind, item in big["by_thread"].items()} == {
            "main": 2, "subagent": 1, "other_thread": 1,
        }
        assert big["by_thread"]["subagent"]["new_input"] == _known(NEW)
        codex, claude, *_ = report["tools"]
        assert (codex["tool"], codex["requests"], codex["output"], codex["money"]) == ("codex", 5, _known(210), None)
        assert (claude["tool"], claude["status"], claude["money"]) == ("claude-code", "no_data", None)
        text = _text(report)
        assert "ws, codex, gpt-6.3-astra" in text and f"new input {4 * NEW:,}, cache read 45,568" in text
        assert "output 168 (28 of it reasoning)" in text and "subagent: 1 request" in text
        assert "Claude Code: no model request was captured" in text and "Money: unknown" in text


def test_the_sessions_that_used_most_come_first_and_the_rest_is_counted(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, {"session_id": "small", "thread_id": "small"})
        bureau.clock.advance(dt.timedelta(minutes=5))
        _used(bureau, host, trusted_tmp, MAIN, AGENT)
        first, second = _ask(bureau)["sessions"]
        assert (first["requests"], first["by_thread"]["subagent"]["requests"], second["requests"]) == (2, 1, 1)
        assert first["session_ref"] != second["session_ref"] and first["first_at"] > second["last_at"]
        _used(bureau, host, trusted_tmp, {"model": "gpt-6.3-mini"})
        monkeypatch.setattr(cost_report, "MAX_SESSIONS", 1)
        monkeypatch.setattr(cost_report, "MAX_GROUPS", 1)
        report = _ask(bureau)
        assert (len(report["sessions"]), report["sessions_omitted"]) == (1, 1)
        assert (len(report["groups"]), report["groups_omitted"], report["tools"][0]["requests"]) == (1, 1, 4)
        text = _text(report)
        assert "1 more sessions not shown" in text
        assert "1 more lines of a repository and a model not shown" in text


def test_a_record_that_is_there_twice_counts_once_and_one_without_a_reference_is_named(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN)
        _fill(bureau, 1, source_metadata_json="source_metadata_json")
        assert bureau.rows("SELECT COUNT(DISTINCT rowid) FROM capture_events") == [(2,)]
        report = _ask(bureau)
        assert (report["groups"][0]["requests"], report["coverage"]["repeated_records"]) == (1, 1)
        nameless = {"request_id": None}
        _used(bureau, host, trusted_tmp, nameless, nameless)
        report = _ask(bureau)
        [group] = report["groups"]
        assert (group["requests"], group["no_duplicate_check"], group["output"]) == (3, 2, _known(126))
        assert "2 requests cannot be checked for duplicates" in _text(report)
        assert "conflict" not in json.dumps(report)


def test_what_is_not_known_is_never_zero(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, {"token_usage": None})
        report = _ask(bureau)
        [group] = report["groups"]
        nothing = {"known_total": None, "unknown_requests": 1}
        assert [group[name] for name in cost_report.COUNTS] == [nothing] * len(cost_report.COUNTS)
        assert group["not_reconciled"] == 0
        assert "new input unknown, cache read unknown, cache write unknown, output unknown (reasoning unknown)" in (
            _text(report)
        )
        _used(bureau, host, trusted_tmp, MAIN, {"token_usage": {**USAGE, "cached_input_tokens": None}})
        report = _ask(bureau)
        [group] = report["groups"]
        assert (group["new_input"], group["cache_read"]) == (_known(NEW, 2), _known(11392, 2))
        assert group["output"] == _known(84, 1)
        assert f"new input at least {NEW:,} (2 requests unknown)" in _text(report)
        assert "output at least 84 (1 request unknown) (at least 14 of it reasoning, 1 request unknown)" in (
            _text(report)
        )


@pytest.mark.parametrize(("usage", "new_input", "flagged"), [
    ({}, _known(NEW), 0),
    ({"cached_input_tokens": 20656}, {"known_total": None, "unknown_requests": 1}, 1),
    ({"cached_input_tokens": 20655}, _known(0), 0),  # all of it was read from the cache: a zero that is known
    ({"total_tokens": 20698}, _known(NEW), 1),
    ({"total_tokens": None}, _known(NEW), 0),
    ({"reasoning_output_tokens": 43}, _known(NEW), 1),
    ({"reasoning_output_tokens": 42}, _known(NEW), 0),
    ({"cache_write_input_tokens": 1}, _known(NEW), 1),  # nobody has seen yet whether input includes it
])
def test_numbers_that_do_not_fit_are_marked(
    trusted_tmp: Path, usage: dict[str, Any], new_input: dict[str, Any], flagged: int
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, {"token_usage": {**USAGE, **usage}})
        report = _ask(bureau)
        [group] = report["groups"]
        assert (group["new_input"], group["not_reconciled"]) == (new_input, flagged)
        assert ("1 request not reconciled" in _text(report)) is bool(flagged)


def test_nothing_captured_is_missing_data(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        for _ in range(2):
            report = _ask(bureau)
            assert (report["groups"], report["sessions"], report["tools"][0]["status"]) == ([], [], "no_data")
            assert report["tools"][0]["output"] == {"known_total": None, "unknown_requests": 0}
            text = _text(report)
            assert "Codex: no model request was captured. That is missing data, not the absence of use." in text
            for line in ("numbers are a minimum, unless", "sub-agents and reviews", "Every number is a correlation"):
                assert text.count(line) == 1
            host.command(RED)  # work of Claude Code is no model request
            host.deliver()


def test_since_leaves_out_what_is_older(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN)
        bureau.clock.advance(dt.timedelta(hours=2))
        middle = bureau.clock.now().isoformat()
        _used(bureau, host, trusted_tmp, MAIN, MAIN)
        assert [_ask(bureau, since)["groups"][0]["requests"] for since in (None, middle)] == [3, 2]
        with refused(ErrorCode.INVALID_INPUT):
            _ask(bureau, "2999-01-01")


@pytest.mark.parametrize("body", [
    {"before": 0}, {"before": True}, {"before": "9"}, {"before": 2**63}, {"before": None}, {"since": 5}, {"more": 1},
])
def test_a_wrong_question_is_refused(trusted_tmp: Path, body: dict[str, Any]) -> None:
    with _worked(trusted_tmp) as (bureau, _host), refused(ErrorCode.INVALID_INPUT):
        _call(bureau, COST_PATH, body)


def test_the_answer_is_the_same_in_parts_of_any_size(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN, AGENT, REVIEW)
        host.command(RED)
        _used(bureau, host, trusted_tmp, MAIN, MAIN)
        whole = _ask(bureau)
        assert whole["tools"][0]["requests"] == 5 and _call(bureau, COST_PATH, {})["next"] is None
        monkeypatch.setattr(session_report, "PART_STEP", 2)
        for name, limit in (("MAX_PART_REQUESTS", 2), ("MAX_PART_PLACES", 2), ("MAX_PART_NS", 0)):
            with monkeypatch.context() as patch:
                patch.setattr(session_report, name, limit)
                part = _call(bureau, COST_PATH, {})
                assert (len(part["requests"]), part["next"]) == (2, 6)
                assert _ask(bureau) == whole
        monkeypatch.setattr(session_report, "MAX_PART_PLACES", 2)
        monkeypatch.setattr(collecting, "MAX_REQUESTS", 2)
        report = _ask(bureau)
        assert (report["tools"][0]["requests"], report["coverage"]["older_records_not_searched"]) == (2, 5)
        assert "Older captured records of any kind that were not searched, at most: 5" in _text(report)


def test_what_arrives_while_it_is_read_is_left_for_the_next_time(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN, MAIN, MAIN)
        monkeypatch.setattr(session_report, "PART_STEP", 1)
        monkeypatch.setattr(session_report, "MAX_PART_PLACES", 1)
        asked: list[Any] = []

        def ask(path: str, body: dict[str, Any]) -> dict[str, Any]:
            asked.append(body)
            if len(asked) == 2:
                _used(bureau, host, trusted_tmp, AGENT)
            return _call(bureau, path, body)

        assert collect_cost_report(ask, None)["tools"][0]["requests"] == len(asked) == 3
        assert _ask(bureau)["tools"][0]["requests"] == 4


def test_the_largest_part_fits_the_wire_and_is_quick(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        most = 2**53 - 1
        _used(bureau, host, trusted_tmp, {"model": "m" * 64, "token_usage": dict.fromkeys(USAGE, most), **REVIEW})
        _fill(bureau, 3_000, repo_id="'r' || printf('%0127d', n)")
        assert bureau.reports._usage_report is not None
        reader: Any = bureau.reports._usage_report._sessions
        repos = [f"r{number:0127d}" for number in range(1, 3_001)]
        monkeypatch.setattr(reader, "_repos", lambda _owner: (repos, 0))
        started = time.perf_counter()
        reply: Any = bureau.reports.handle(COST_PATH, bureau.cli.principal, {}, token=bureau.cli.token)
        took = time.perf_counter() - started
        assert len(reply["requests"]) == session_report.MAX_PART_REQUESTS and took < 2
        named = {**reply, "repos": dict.fromkeys(repos[:1_000], "n" * collecting.MAX_NAME)}
        assert len(encode_envelope(make_success_envelope(named))) < 900_000
        report = _ask(bureau)
        assert (report["tools"][0]["requests"], len(report["groups"])) == (3_000, cost_report.MAX_GROUPS)
        assert report["tools"][0]["output"] == _known(3_000 * most) and len(report["repos"]) <= 100


def test_a_stored_fact_in_another_form_is_unknown(trusted_tmp: Path) -> None:
    """The hook writes the right form, but the store takes any fact a tool sends, of any length."""
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN)
        _change(bureau, "UPDATE capture_events SET source_metadata_json = ?", canonical_json({
            "usage_ref": "r" * 9_000, "model": "M" * 9_000, "thread_kind": [1], "input_tokens": True,
            "cached_input_tokens": -1, "output_tokens": 2**60, "total_tokens": "5",
        }))
        [group] = _ask(bureau)["groups"]
        assert (group["model"], group["no_duplicate_check"], list(group["by_thread"])) == (
            "unknown", 1, ["other_thread"]
        )
        assert {group[name]["known_total"] for name in cost_report.COUNTS} == {None}


def test_a_record_of_another_tool_a_long_name_and_a_place_that_is_gone(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN, MAIN)
        whole = _call(bureau, COST_PATH, {})
        assert len(whole["requests"]) == 2
        assert _call(bureau, COST_PATH, {"before": 2**62}) == whole  # the store was replaced by an older one
        _change(bureau, "UPDATE p_workspace_registry_checkouts SET alias = ?", "n" * 128)
        assert _call(bureau, COST_PATH, {})["repos"] == {bureau.scope.repo_id: "n" * collecting.MAX_NAME}
        _change(bureau, "UPDATE capture_events SET harness_id = 'claude-code' WHERE rowid = 1")
        assert _ask(bureau)["tools"][0]["requests"] == 1  # its input would mean something else


@pytest.mark.parametrize("change", ["source_metadata_json = 'no json'", "recorded_at = 'no time'"])
def test_a_damaged_record_is_named_as_such(trusted_tmp: Path, change: str) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN)
        _change(bureau, f"UPDATE capture_events SET {change}")
        with refused(ErrorCode.INTEGRITY_FAILURE):
            _ask(bureau)


def test_only_the_owner_sees_repositories_that_are_captured(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN)
        assert _call(bureau, COST_PATH, {})["requests"]
        with refused(ErrorCode.IDENTITY_MISMATCH):
            bureau.reports.handle(COST_PATH, bureau.cred.principal, {}, token=bureau.cred.token)
        assert bureau.reports._usage_report is not None
        reader = bureau.reports._usage_report._sessions
        assert reader.read_requests("dan", None, None).requests
        assert reader.read_requests("somebody", None, None).requests == ()
        before = _ask(bureau)["coverage"]["repos_not_captured"]
        bureau.rt.policy.set_repo_policy(bureau.scope.repo_id, automatic_capture_enabled=False)
        report = _ask(bureau)
        assert (report["groups"], report["coverage"]["repos_not_captured"]) == ([], before + 1)


def test_records_without_a_session_and_a_restored_store_are_said(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _worked(trusted_tmp) as (bureau, host):
        _used(bureau, host, trusted_tmp, MAIN, MAIN)
        assert "restored from a backup" not in _text(_ask(bureau))
        _change(bureau, "UPDATE capture_events SET session_ref = NULL WHERE rowid = 1")
        monkeypatch.setattr(session_report, "read_restore_epoch", lambda *_a, **_k: 1)
        report = _ask(bureau)
        assert (report["sessions"][0]["requests"], report["coverage"]["requests_without_a_session"]) == (1, 1)
        assert report["tools"][0]["requests"] == 2
        assert "restored from a backup" in _text(report)


def test_the_command_takes_the_same_options_as_the_report(tmp_path: Path) -> None:
    args = ["report", "cost", "--profile", str(tmp_path / "p.json"), "--since", "2026-12-25", "--json"]
    assert _parse_cli_args(args) == ("superbrain.composition.cost_report_entry", args)
    parsed = parse_cost_args(args)
    assert parsed is not None and (parsed.since, parsed.as_json) == ("2026-12-25", True)
    assert parse_cost_args(["report", *args[2:]]) is None and parse_cost_args([*args, "cost"]) is None


def test_the_command_asks_a_real_daemon(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    folders = {name: trusted_tmp / name for name in ("cfg", "app", "keys")}
    for path in folders.values():
        path.mkdir()
        os_.permissions.secure_directory(path)
    _, public_key = _keypair(folders["keys"])
    init_file = folders["cfg"] / "init.json"
    init_file.write_bytes(canonical_json({
        "version": 1, "data_root": str(trusted_tmp / "data"), "config_dir": str(folders["cfg"]), "owner_id": "dan",
        "machine_id": "m1", "signer": {"channel": "ssh_key", "public_key": public_key},
    }))
    os_.permissions.secure_file(init_file)
    assert _run("init_entry", "init", "--config", str(init_file)).returncode == 0
    made = _run(
        "connect_entry", "init", "--connect", "codex", "--config", str(init_file), "--checkout", str(folders["app"]),
        "--name", "app",
    )
    args = ["report", "cost", "--profile", json.loads(made.stdout)["data"]["operator_profile"]]
    with InstalledServeProcess(
        [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
         str(folders["cfg"] / "daemon.json")],
        data_root=trusted_tmp / "data", cwd=trusted_tmp,
    ) as serve:
        serve.wait_ready(30.0)
        shown = _run("cost_report_entry", *args)
        assert shown.returncode == 0 and "no model request was captured" in shown.stdout, (shown.stdout, shown.stderr)
        data = json.loads(_run("cost_report_entry", *args, "--since", "2026-01-01", "--json").stdout)
        assert data["label"] == "correlation" and data["tools"][0]["output"]["known_total"] is None
        assert _run("cost_report_entry", *args, "--since", "soon").returncode == 2
