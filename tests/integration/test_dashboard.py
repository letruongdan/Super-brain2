"""``brain dashboard``: a page that shows what the running brain answers, lets nobody else in, and changes nothing."""

from __future__ import annotations

import http.client
import json
import re
import sqlite3
import subprocess
import sys
import time
from base64 import b64encode
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.dashboard_snapshot import (
    CaptureView,
    CostView,
    ModelCost,
    Part,
    SessionsView,
    StatusView,
    Steps,
    Tokens,
    ToolSessions,
    UseView,
    view_use,
)
from superbrain.application.usage_report import REPORT_PATH, STATUS_PATH
from superbrain.cli_api.operator import OPERATOR_PATHS
from superbrain.composition import _brain_status
from superbrain.composition._daemon_health import RecentDoctorRun
from superbrain.composition.dashboard_reader import PERIODS, READ_PATHS, SECTIONS, DashboardReader
from superbrain.composition.dashboard_render import CSP, render_page
from superbrain.composition.dashboard_server import DashboardServer
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.cost_report import COUNTS
from tests.integration.test_connect_harness import _keypair, _run
from tests.integration.test_usage_report import _bureau
from tests.support.inc2_cli import InstalledServeProcess

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
NONE = Steps(0, 0, 0, None)
QUIET = CaptureView(queued=0, oldest_queued_at=None, queue_readable=True, hook_errors=0, log_readable=True)
USE = UseView(
    tasks=1234, tasks_by_tool=(("codex", 1234),), weeks=(("2026-12-21", True, 3), ("2026-12-28", False, 0)), skills=9,
    skills_read=1, skills_read_at_least=False, skill_steps=Steps(5, 3, 2, 1),
    top_skills=(("<script>alert(1)</script> & \"bạn\"", Steps(5, 3, 2, 1)),), lessons=2,
    lessons_by_state=(("active", 2),),
    lesson_steps=NONE, gaps=0, gaps_at_least=False, repos_off=0,
)
SESSIONS = SessionsView((ToolSessions("claude-code", True, 4), ToolSessions("codex", False, 5)), 0, 0, 0)
COST = CostView((ModelCost("codex", "m<1>", 3, {
    **dict.fromkeys(COUNTS, Tokens(None, 3)), "output": Tokens(100, 1), "new_input": Tokens(0, 0)}),), (), 0, False)
STATUS = StatusView(None, (), (), NOW, None, 0, 0)


def _page(**parts: Part) -> str:
    whole = {"use": Part(USE, NOW), "sessions": Part(SESSIONS, NOW), "cost": Part(COST, NOW),
             "status": Part(STATUS, NOW)}
    return render_page({**whole, **parts}, QUIET, now=NOW, period="30", live=True)


# --- the page --------------------------------------------------------------------------------------------------------


def test_names_from_agents_cannot_become_markup_and_the_page_has_no_script() -> None:
    page = _page()
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;bạn&quot;" in page and "m&lt;1&gt;" in page
    assert not re.search(r"<script|<form|<img|<link|<iframe|\son\w+=|\sstyle=|javascript:|https?:", page)
    [style] = re.findall(r"<style>(.*?)</style>", page, re.S)
    assert f"'sha256-{b64encode(sha256(style.encode()).digest()).decode()}'" in CSP


def test_what_is_not_known_is_not_shown_as_zero() -> None:
    page = _page()
    sessions = _between(page, 'id="phien"', "</section>")
    ended, other = sessions.split("Chưa biết phiên đã kết thúc hay chưa")
    assert "Claude Code" in ended and "Codex" not in ended and ">Codex</th><td class=\"num\">5<" in other
    cost = _between(page, 'id="token"', "</section>").split(">Codex</th>")[1]
    assert cost.count(">chưa có<") == 3 and ">≥ 100<" in cost and ">0<" in cost
    assert "không thấy lần kiểm nào dùng được" in page and "⚠ thiếu ít nhất một bản" in page and "1.234" in page
    assert "Cần biết khi đọc số liệu" not in page


def _between(page: str, start: str, end: str) -> str:
    return page.split(start, 1)[1].split(end, 1)[0]


def _tile(page: str, label: str) -> tuple[str, str]:
    [(value, more)] = re.findall(
        f'<p class="soft">{label}</p><p class="big">(.*?)</p><p class="soft">(.*?)</p>', page)
    return value, more


@pytest.mark.parametrize(("tools", "older", "value", "said"), [
    ((ToolSessions("claude-code", True, 4),), 0, "4", ()),
    ((ToolSessions("claude-code", True, 4, still_open=2, missing_records=1),), 0, "4", ("2 phiên còn mở", "1 phiên")),
    ((ToolSessions("claude-code", True, 15, not_read=13), ToolSessions("codex", False, 21)), 0, "≥ 15",
     ("13 phiên nữa chưa đọc", "21 phiên Codex chưa biết")),
    ((ToolSessions("codex", False, 21),), 0, "chưa biết", ("21 phiên Codex chưa biết",)),
    ((ToolSessions("claude-code", True, 0, still_open=3),), 0, "0", ("3 phiên còn mở",)),
    ((), 0, "0", ()), ((), 6, "chưa biết", ("6 phiên cũ hơn",)),
])
def test_ended_sessions_are_not_called_all_of_them_when_some_were_not_judged(
    tools: tuple[ToolSessions, ...], older: int, value: str, said: tuple[str, ...]
) -> None:
    shown, more = _tile(_page(sessions=Part(SessionsView(tools, 0, 0, older), NOW)), "Phiên đã kết thúc")
    assert shown == value and all(text in more for text in said), more


def test_every_tile_has_the_time_and_the_failure_of_its_own_source() -> None:
    old, closed = NOW - timedelta(days=1), ErrorCode.DAEMON_UNAVAILABLE.value
    page = _page(sessions=Part(SESSIONS, old, closed))
    assert "⚠ số cũ, lúc 01/01/2027" in _tile(page, "Phiên đã kết thúc")[1]
    assert "số cũ" not in _tile(page, "Việc đã chuẩn bị")[1] + _tile(page, "Skill được đọc")[1]
    page = _page(use=Part(error=closed))
    assert _tile(page, "Việc đã chuẩn bị") == ("chưa biết", "chưa đọc được: brain đang tắt hoặc không trả lời")
    assert _tile(page, "Phiên đã kết thúc")[0] == "≥ 4" and _tile(page, "Lỗi của hook, 24 giờ")[0] == "0"


def test_failures_of_the_hooks_are_shown_while_the_brain_is_closed() -> None:
    closed = dict.fromkeys(SECTIONS, Part(error=ErrorCode.DAEMON_UNAVAILABLE.value))
    for errors, readable, value in ((3, True, "3"), (3, False, "≥ 3"), (0, False, "chưa biết"), (0, True, "0")):
        page = render_page(closed, CaptureView(0, None, True, errors, readable), now=NOW, period="30", live=True)
        assert _tile(page, "Lỗi của hook, 24 giờ")[0] == value
        assert ("nhật ký của hook" in page) is not readable and "hàng đợi của hook" not in page


def test_what_a_report_left_out_or_did_not_know_is_told() -> None:
    use = replace(USE, repos_off=1, repos_omitted=7, skill_steps=Steps(5, 3, 2, 1, 4))
    page = _page(use=Part(use, NOW), cost=Part(replace(COST, not_reconciled=2, restored=True), NOW))
    assert "Ít nhất 1 dự án đang tắt" in page and "không liệt kê 7 dự án" in page
    assert "3 (+4 không rõ)" in page and "2 lượt gọi có các số không khớp" in page and "được khôi phục từ" in page
    assert "không liệt kê" not in _page() and "không rõ)" not in _page()


@pytest.mark.parametrize(("checks", "text"), [
    ((("PASS", 3),), "✓ 0 lỗi, 0 cảnh báo, 3 mục đạt"), ((), "⚠ có kết quả nhưng không kèm chi tiết"),
    ((("LATER", 1),), "⚠ 0 lỗi, 0 cảnh báo, 0 mục đạt, 1 mục có kết quả lạ"),
    ((("LATER", 1), ("PASS", 3)), "⚠ 0 lỗi, 0 cảnh báo, 3 mục đạt, 1 mục có kết quả lạ"),
])
def test_only_checks_known_to_have_passed_look_good(checks: tuple[tuple[str, int], ...], text: str) -> None:
    page = _page(status=Part(replace(STATUS, doctor_at=NOW, doctor_checks=checks,
                                     doctor_not_passed=(("a.check", "LATER"),)), NOW))
    assert f"<td>{text}</td>" in page and "kết quả lạ: LATER" in page


def test_an_old_number_says_that_it_is_old_and_why() -> None:
    page = _page(use=Part(USE, NOW - timedelta(days=1), ErrorCode.DAEMON_UNAVAILABLE.value), cost=Part())
    assert "⚠ số cũ, lúc 01/01/2027" in page and "1.234" in page
    assert "Brain đang tắt hoặc không trả lời. Các số bên dưới" in page and "Đang đọc…" in page
    assert 'content="3"' in page and 'content="30"' in _page()
    nothing = _page(**dict.fromkeys(("use", "sessions", "cost", "status"), Part(error="unknown<code>")))
    assert "mã lỗi unknown&lt;code&gt;" in nothing and "Chưa biết dữ liệu có thiếu hay không" in nothing


def test_missing_events_are_told_first() -> None:
    parts = {"use": Part(replace(USE, gaps=21, repos_off=1), NOW), "sessions": Part(SESSIONS, NOW),
             "cost": Part(COST, NOW), "status": Part(STATUS, NOW)}
    page = render_page(parts, CaptureView(2, NOW, False, 1, False), now=NOW, period="all", live=False)
    head = page.split('id="tong-quan"')[0]
    for text in ("21 khoảng sự kiện bị thiếu", "1 dự án đang tắt", "≥ 2 sự kiện đang chờ", "Không đọc được hết"):
        assert text in head
    assert "http-equiv" not in page and "?days=7&amp;live=0" in page


# --- who gets in -----------------------------------------------------------------------------------------------------


def _get(where: str, path: str, *, host: str | None = None, method: str = "GET") -> tuple[int, dict[str, str], str]:
    with closing(http.client.HTTPConnection(where, timeout=10)) as link:
        link.putrequest(method, path, skip_host=True)
        link.putheader("Host", where if host is None else host)
        link.endheaders()
        reply = link.getresponse()
        return reply.status, dict(reply.getheaders()), reply.read().decode("utf-8")


def test_only_the_browser_that_was_opened_sees_the_page() -> None:
    asked: list[tuple[str, bool]] = []

    def show(period: str, live: bool) -> str:
        asked.append((period, live))
        return "trang"

    with DashboardServer(show, periods=frozenset(PERIODS), first_period="30", csp=CSP) as server:
        link = urlsplit(server.launch_url)
        where = link.netloc
        assert where.startswith("127.0.0.1:")
        port = where.split(":")[1]
        for host in (f"localhost:{port}", "evil.example", f"evil.example:{port}", ""):
            assert _get(where, link.path, host=host)[0] == 403
        for path in ("/", "/open/", "/open/wrong", "/open/%C3%A9", "/favicon.ico"):
            assert _get(where, path)[0] in (403, 404)
        status, headers, _ = _get(where, link.path)
        place = headers["Location"]
        assert status == 303 and len(place) > 40 and link.path.split("/")[2] not in place
        assert _get(where, link.path)[0] == 403, "the code works once"
        assert not asked

        status, headers, text = _get(where, place)
        assert (status, text) == (200, "trang") and headers["Content-Security-Policy"] == CSP
        assert headers["Cache-Control"] == "no-store" and headers["Referrer-Policy"] == "no-referrer"
        assert headers["Cross-Origin-Resource-Policy"] == "same-origin" and "Set-Cookie" not in headers
        assert _get(where, place, host="evil.example")[0] == 403
        assert _get(where, f"{place}?days=7&live=0")[0] == 200 and _get(where, f"{place}?days=8")[0] == 404
        assert asked == [("30", True), ("7", False)]
        for method in ("POST", "PUT", "DELETE", "OPTIONS", "HEAD"):
            assert _get(where, place, method=method)[0] == 501
    with pytest.raises(OSError):
        _get(where, place)


def test_a_page_that_cannot_be_made_says_so_without_details() -> None:
    def show(period: str, live: bool) -> str:
        raise RuntimeError("secret-detail")

    with DashboardServer(show, periods=frozenset(PERIODS), first_period="30", csp=CSP) as server:
        link = urlsplit(server.launch_url)
        place = _get(link.netloc, link.path)[1]["Location"]
        status, _, text = _get(link.netloc, place)
    assert status == 500 and "secret-detail" not in text


# --- what it asks ----------------------------------------------------------------------------------------------------


class _Brain:
    def __init__(self, answer: Callable[[str], Mapping[str, Any]]) -> None:
        self.answer, self.asked, self.at_once, self.most = answer, list[str](), 0, 0

    def connect(self) -> Callable[[str, Mapping[str, object]], Mapping[str, Any]]:
        def call(path: str, body: Mapping[str, object]) -> Mapping[str, Any]:
            self.at_once += 1
            self.most = max(self.most, self.at_once)
            self.asked.append(path)
            try:
                time.sleep(0.01)
                return self.answer(path)
            finally:
                self.at_once -= 1

        return call


def _refuse(path: str) -> Mapping[str, Any]:
    raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "closed")


def test_it_asks_only_while_somebody_looks_and_never_twice_at_once(tmp_path: Path) -> None:
    brain, clock = _Brain(_refuse), [NOW]
    reader = DashboardReader(brain.connect, tmp_path, now=lambda: clock[0])
    reader.start()
    try:
        time.sleep(0.05)
        assert not brain.asked
        for period in PERIODS:
            reader.look(period)
        wanted = len(SECTIONS) * len(PERIODS)
        _until(lambda: len(brain.asked) == wanted and all(
            part.error for period in PERIODS for part in reader.look(period).values()))
        time.sleep(0.05)
        assert len(brain.asked) == wanted and brain.most == 1, "nothing is due again yet"
        clock[0] += timedelta(seconds=31)
        reader.look("7")
        _until(lambda: len(brain.asked) >= 2 * wanted)  # after a failure also the slow sections
        clock[0] += timedelta(minutes=30)
        time.sleep(0.05)
        so_far = len(brain.asked)
        time.sleep(1.2)
        assert len(brain.asked) == so_far, "nobody looked for half an hour"
    finally:
        reader.stop()


def _until(done: Callable[[], bool]) -> None:
    end = time.monotonic() + 10
    while not done():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_each_section_waits_its_own_time_and_a_failure_keeps_the_last_answer(tmp_path: Path) -> None:
    status: dict[str, Any] = {
        "doctor": None, "backups": {"store": None, "policy": None}, "waiting": {"settings": 0, "skills": 0}}
    brain, clock = _Brain(lambda path: status), [NOW]
    reader = DashboardReader(brain.connect, tmp_path, now=lambda: clock[0])
    reader.read("30", "status")
    good = reader.look("30")["status"]
    assert good.error is None and good.read_at == NOW and isinstance(good.view, StatusView)
    clock[0] += timedelta(minutes=1)
    for answer, code in ((_refuse, "daemon_unavailable"), (lambda path: {"new": 1}, "integrity_failure")):
        brain.answer = answer
        reader.read("30", "status")
        bad = reader.look("30")["status"]
        assert (bad.view, bad.read_at, bad.error) == (good.view, NOW, code)


def test_the_page_can_ask_nothing_but_reading(tmp_path: Path) -> None:
    assert READ_PATHS < OPERATOR_PATHS and all(path.startswith("/v2/operator/report") for path in READ_PATHS)
    brain = _Brain(_refuse)
    ask = DashboardReader(brain.connect, tmp_path)._ask(brain.connect())
    for path in OPERATOR_PATHS - READ_PATHS:
        with pytest.raises(BrainError):
            ask(path, {})
    assert not brain.asked


# --- with a real brain -----------------------------------------------------------------------------------------------


def test_a_real_report_fits_the_view(trusted_tmp: Path) -> None:
    with _bureau(trusted_tmp) as bureau:
        ref, _ = bureau.write_skill()
        work = bureau.prepare()
        bureau.get_skill(ref, work)
        report: dict[str, Any] = bureau.reports.handle(REPORT_PATH, bureau.cli.principal, {}, token=bureau.cli.token)
        view = view_use(report)
        assert view.tasks == report["tasks"]["total"] > 0 and view.skills == 1
        assert view.skill_steps.sent == report["skills"]["all"]["sent"] == 1
        with pytest.raises(BrainError):
            bureau.reports.handle(STATUS_PATH, bureau.cli.principal, {"since": "2026-01-01"}, token=bureau.cli.token)


@pytest.mark.parametrize("doc", [
    {}, {"report": {}}, {"report": {"checks": [{"name": "a", "status": "PASS"}, "cut"]}}, {"checks_summary": None}])
def test_a_doctor_run_that_cannot_be_read_whole_is_not_summed_up(doc: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    run = RecentDoctorRun(doctor_run_id="r", report_digest="d", recorded_at=NOW)
    monkeypatch.setattr(_brain_status, "find_latest_valid_doctor_run", lambda *_args, **_options: (run, doc))
    with pytest.raises(BrainError):
        _brain_status._latest_doctor(cast(Any, None), "dan", NOW)


def _rows(data: Path) -> dict[str, int]:
    """How many rows every table of the two stores has."""
    found: dict[str, int] = {}
    for file in sorted(data.rglob("*.db")):
        with closing(sqlite3.connect(f"{file.as_uri()}?mode=ro", uri=True)) as db:
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
                found[f"{file.name}:{table}"] = db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    return found


def test_the_installed_command_shows_a_running_brain_and_then_a_closed_one(trusted_tmp: Path) -> None:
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
    made = _run("connect_entry", "init", "--connect", "codex", "--config", str(init_file), "--checkout",
                str(folders["app"]), "--name", "app")
    operator = json.loads(made.stdout)["data"]["operator_profile"]
    page: subprocess.Popen[str] | None = None
    try:
        with InstalledServeProcess(
            [sys.executable, "-I", "-m", "superbrain.composition.owner_entry", "serve", "--config",
             str(folders["cfg"] / "daemon.json")], data_root=trusted_tmp / "data", cwd=trusted_tmp,
        ) as serve:
            serve.wait_ready(30.0)
            assert _run("doctor_entry", "doctor", "--profile", operator, "--json").stdout.startswith("{")
            page = subprocess.Popen(
                [sys.executable, "-I", "-m", "superbrain.composition.dashboard_entry", "dashboard", "--profile",
                 operator, "--print-url-only"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            assert page.stdout is not None
            link = urlsplit(page.stdout.readline().strip())
            place = _get(link.netloc, link.path)[1]["Location"]
            before = _rows(trusted_tmp / "data")
            assert before
            _until(lambda: "Đang đọc…" not in _get(link.netloc, place)[2])
            for period in ("30", "all"):
                _until(lambda period=period: "Đang đọc…" not in _get(  # type: ignore[misc]
                    link.netloc, f"{place}?days={period}")[2])
            text = _get(link.netloc, place)[2]
            assert "Chưa đọc được" not in text and "số cũ" not in text, text
            assert "mục đạt" in text and "Chưa thu được phiên nào" in text and "Chưa thu được lượt gọi model" in text
            assert str(trusted_tmp) not in text and "sb_" not in text
            assert _rows(trusted_tmp / "data") == before, "looking at the page writes nothing"
        _until(lambda: "Đang đọc…" not in _get(link.netloc, f"{place}?days=7")[2])
        text = _get(link.netloc, f"{place}?days=7")[2]
        assert text.count("Chưa đọc được: brain đang tắt hoặc không trả lời") == 4
        assert "mục đạt" in _get(link.netloc, place)[2], "what was read before is still there"
    finally:
        if page is not None:
            page.terminate()
            page.communicate(timeout=20)
