"""The page of ``brain dashboard`` as HTML, without a script, a form or anything from the network.

Every section says when its numbers were read. What is not known is written as such and never as 0.
"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import datetime
from html import escape
from typing import Any

from superbrain.application.dashboard_snapshot import (
    CaptureView,
    CostView,
    Part,
    SessionsView,
    StatusView,
    Steps,
    Tokens,
    UseView,
)
from superbrain.core.errors import ErrorCode

REFRESH_S, FIRST_REFRESH_S = 30, 3
UNKNOWN = "chưa có"
_PERIODS = (("7", "7 ngày"), ("30", "30 ngày"), ("all", "tất cả"))
_TOOLS = {"claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "antigravity": "Antigravity"}
_LESSON_STATES = {
    "active": "đang dùng", "candidate": "chờ xác minh", "verified": "đã xác minh",
    "pending_conflict_check": "chờ kiểm mâu thuẫn", "conflicted": "mâu thuẫn", "suspended": "tạm dừng",
    "superseded": "đã thay", "revoked": "đã thu hồi",
}
_STYLE = """
:root{--bg:#f6f6f5;--card:#fff;--ink:#191919;--soft:#666;--line:#e7e7e7;--base:#c2c2c2;--bar:#257de0;--link:#1b5fb0}
@media(prefers-color-scheme:dark){:root{--bg:#111;--card:#191919;--ink:#efefef;--soft:#9c9c9c;--line:#303030;
--base:#474747;--bar:#257de0;--link:#8ab8f0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,"Segoe UI",sans-serif}
main{max-width:1080px;margin:auto;padding:24px 20px 60px}h1{font-size:22px;margin:0}h2{font-size:17px;margin:0}
p{margin:0}a{color:var(--link)}.soft{color:var(--soft);font-size:13px}.note{margin-top:10px}
.row{display:flex;justify-content:space-between;gap:4px 16px;flex-wrap:wrap;align-items:baseline}
nav{display:flex;gap:6px 16px;flex-wrap:wrap;margin:14px 0 18px;font-size:14px}
section{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:18px 20px;margin-bottom:16px}
section>.row{margin-bottom:12px}.alert{border-left:4px solid #fbb315}.alert ul{margin:4px 0 0;padding-left:20px}
.two{display:grid;grid-template-columns:1fr 280px;gap:28px}.tiles{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.big{font-size:26px;font-weight:600;line-height:1.25}.wide{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:7px 14px 7px 0;border-bottom:1px solid var(--line);font-weight:400;vertical-align:top}
thead th{color:var(--soft);font-size:13px}tbody th{font-weight:500;min-width:96px}td,th{overflow-wrap:break-word}
.num{text-align:right;font-variant-numeric:tabular-nums}td.num{white-space:nowrap}
svg{display:block;width:100%;height:auto}svg text{font-size:12px;text-anchor:middle;fill:var(--ink)}
svg .soft{fill:var(--soft)}svg rect{fill:var(--bar)}svg line{stroke:var(--base)}
@media(max-width:700px){.two{grid-template-columns:1fr}main{padding:16px 12px 40px}section{padding:14px}}
"""
CSP = (
    "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; style-src 'sha256-"
    + base64.b64encode(hashlib.sha256(_STYLE.encode("utf-8")).digest()).decode("ascii") + "'"
)


def render_page(parts: Mapping[str, Part], capture: CaptureView, *, now: datetime, period: str, live: bool) -> str:
    """``parts``: the sections of the reader by name. ``now``: the time of this page, in any time zone."""
    waiting = any(part.view is None and part.error is None for part in parts.values())
    wait_s = FIRST_REFRESH_S if waiting else REFRESH_S
    refresh = f'<meta http-equiv="refresh" content="{wait_s}">' if live else ""
    switch = (f'tự làm mới mỗi {REFRESH_S} giây · <a href="?days={period}&amp;live=0">Tạm dừng</a>' if live
              else f'đang dừng, số liệu không đổi · <a href="?days={period}">Tiếp tục</a>')
    keep = "" if live else "&amp;live=0"
    periods = " · ".join(
        f"<strong>{label}</strong>" if key == period else f'<a href="?days={key}{keep}">{label}</a>'
        for key, label in _PERIODS)
    body = "".join((
        _alerts(parts, capture),
        _section("tong-quan", "Tổng quan", parts["use"], lambda view: _overview(view, parts["sessions"], capture), now),
        _section("phien", "Phiên theo công cụ", parts["sessions"], _sessions, now),
        _section("skill", "Skill và bài học", parts["use"], _skills, now),
        _section("token", "Token", parts["cost"], _cost, now),
        _section("van-hanh", "Vận hành", parts["status"], lambda view: _status(view, now), now),
    ))
    return (
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><title>Super-brain2</title>{refresh}'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><style>{_STYLE}</style></head>'
        '<body><main><div class="row"><h1>Super-brain2</h1>'
        f'<p class="soft">Trang dựng lúc {_clock(now, now, seconds=True)} · '
        f"{switch}</p></div>"
        '<nav><a href="#tong-quan">Tổng quan</a><a href="#phien">Phiên</a><a href="#skill">Skill và bài học</a>'
        '<a href="#token">Token</a><a href="#van-hanh">Vận hành</a>'
        f'<span class="soft">Khoảng đo: {periods}</span></nav>'
        f'{body}<p class="soft">Trang này chỉ để xem. Mọi con số là tương quan, chưa chứng minh skill hay bài học '
        "có ích.</p></main></body></html>"
    )


# --- pieces ----------------------------------------------------------------------------------------------------------


def _section(
    name: str, title: str, part: Part, show: Callable[[Any], Iterator[str] | str], now: datetime
) -> str:
    if part.view is None:
        when = ""
        inside = f"<p>{'Đang đọc…' if part.error is None else 'Chưa đọc được: ' + _reason(part.error)}</p>"
    else:
        assert part.read_at is not None
        when = f"số liệu lúc {_clock(part.read_at, now)}"
        if part.error is not None:
            when = f"⚠ số cũ, lúc {_clock(part.read_at, now)}. Lần đọc mới bị lỗi: {_reason(part.error)}"
        inside = "".join(show(part.view))
    return (f'<section id="{name}"><div class="row"><h2>{title}</h2><p class="soft">{when}</p></div>{inside}</section>')


def _reason(code: str) -> str:
    known = {
        ErrorCode.DAEMON_UNAVAILABLE.value: "brain đang tắt hoặc không trả lời",
        ErrorCode.DEADLINE_EXCEEDED.value: "brain trả lời quá chậm",
        ErrorCode.NOT_FOUND.value: "bản brain đang chạy chưa có mục này, hãy mở lại brain",
        ErrorCode.INTEGRITY_FAILURE.value: "câu trả lời không đúng dạng đã biết",
    }
    return known.get(code, f"mã lỗi {escape(code)}")


def _clock(moment: datetime, now: datetime, *, seconds: bool = False) -> str:
    """In the time zone of this computer, with the day when it is not today."""
    local, today = moment.astimezone(), now.astimezone().date()
    return local.strftime(("" if local.date() == today else "%d/%m/%Y ") + ("%H:%M:%S" if seconds else "%H:%M"))


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _tool(name: str) -> str:
    return escape(_TOOLS.get(name, name))


def _table(heads: Sequence[str], rows: Sequence[Sequence[str]], *, text_columns: int = 1) -> str:
    """Cells are HTML already. The first column names the row; the numbers stand to the right."""
    def kind(at: int) -> str:
        return ' class="num"' if at >= text_columns else ""

    head = "".join(f'<th scope="col"{kind(at)}>{text}</th>' for at, text in enumerate(heads))
    lines = "".join(
        "<tr>" + "".join(
            f'<th scope="row">{cell}</th>' if at == 0 else f"<td{kind(at)}>{cell}</td>" for at, cell in enumerate(row)
        ) + "</tr>" for row in rows)
    # a focus stop, so that a table wider than a small screen can be scrolled from the keyboard
    return f'<div class="wide" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{lines}</tbody></table></div>'


def _note(text: str) -> str:
    return f'<p class="soft note">{text}</p>'


def _tile(label: str, value: str, more: str) -> str:
    return f'<div><p class="soft">{label}</p><p class="big">{value}</p><p class="soft">{more}</p></div>'


# --- sections --------------------------------------------------------------------------------------------------------


def _alerts(parts: Mapping[str, Part], capture: CaptureView) -> str:
    found: list[str] = []
    if any(part.error == ErrorCode.DAEMON_UNAVAILABLE.value for part in parts.values()):
        found.append("Brain đang tắt hoặc không trả lời. Các số bên dưới là của lần đọc trước, nếu có.")
    use = parts["use"].view
    if isinstance(use, UseView):
        if use.gaps or use.gaps_at_least:
            least = "Ít nhất " if use.gaps_at_least else ""
            found.append(f"{least}{_number(use.gaps)} khoảng sự kiện bị thiếu: "
                         "số phiên và số lệnh có thể thấp hơn thật.")
        if use.repos_off:
            found.append(f"{_number(use.repos_off)} dự án đang tắt tự động thu, nên không có số liệu phiên.")
    elif parts["use"].error is not None:
        found.append("Chưa biết dữ liệu có thiếu hay không, vì chưa đọc được báo cáo.")
    if capture.queued:
        found.append(f"{_number(capture.queued)} sự kiện đang chờ vào kho.")
    if not capture.readable:
        found.append("Không đọc được hết hàng đợi hoặc nhật ký của hook.")
    if not found:
        return ""
    lines = "".join(f"<li>{line}</li>" for line in found)
    return f'<section class="alert"><strong>⚠ Cần biết khi đọc số liệu</strong><ul>{lines}</ul></section>'


def _overview(use: UseView, sessions: Part, capture: CaptureView) -> Iterator[str]:
    tools = ", ".join(f"{_tool(name)} {_number(count)}" for name, count in use.tasks_by_tool)
    ended, missing = UNKNOWN, "đang đọc" if sessions.error is None else "chưa đọc được"
    if isinstance(sessions.view, SessionsView):
        known = [tool for tool in sessions.view.tools if tool.known]
        ended = _number(sum(tool.sessions for tool in known))
        missing = f"{_number(sum(tool.missing_records for tool in known))} phiên thiếu bản ghi"
    least = "ít nhất " if use.skills_read_at_least else ""
    yield '<div class="two"><div class="tiles">'
    yield _tile("Việc đã chuẩn bị", _number(use.tasks), tools or "chưa có việc nào")
    yield _tile("Phiên đã kết thúc", ended, missing)
    yield _tile("Skill được đọc", least + _number(use.skills_read), f"trong {_number(use.skills)} skill")
    yield _tile("Lỗi của hook, 24 giờ", _number(capture.hook_errors) + ("" if capture.readable else "+"),
                "không phụ thuộc khoảng đo")
    yield f"</div>{_weeks(use.weeks)}</div>"


def _weeks(weeks: Sequence[tuple[str, bool, int]]) -> str:
    if not weeks:
        return '<p class="soft">Chưa có việc nào để vẽ theo tuần.</p>'
    most, step = max(max(count for _, _, count in weeks), 1), 280 / len(weeks)
    marks = []
    for at, (week, complete, count) in enumerate(weeks):
        middle, height = step * (at + 0.5), round(count / most * 90, 1)
        day = f"{week[8:10]}/{week[5:7]}" + ("" if complete else "*")
        marks.append(
            f'<rect x="{middle - 9:.1f}" y="{112 - height:.1f}" width="18" height="{height}" rx="2"></rect>'
            f'<text x="{middle:.1f}" y="{106 - height:.1f}">{_number(count)}</text>'
            f'<text class="soft" x="{middle:.1f}" y="130">{escape(day)}</text>')
    said = ", ".join(f"{week}: {count}" for week, _, count in weeks)
    part = "* Tuần chưa trọn. " if any(not complete for _, complete, _ in weeks) else ""
    return (f'<div><p class="soft">Số việc theo tuần</p><svg viewBox="0 0 280 136" role="img" '
            f'aria-label="Số việc theo tuần, {escape(said)}"><line x1="0" y1="112" x2="280" y2="112"></line>'
            f"{''.join(marks)}</svg><p class=\"soft\">{part}Tuần bắt đầu từ thứ Hai, giờ UTC.</p></div>")


def _sessions(view: SessionsView) -> Iterator[str]:
    if not view.tools:
        yield "<p>Chưa thu được phiên nào trong khoảng này.</p>"
        return
    yield _table(
        ("Công cụ", "Đã kết thúc", "Còn mở", "Lệnh xong", "Lệnh lỗi", "Không rõ", "Thiếu bản ghi", "Chưa đọc"),
        [(
            _tool(tool.tool),
            *map(_number, (tool.sessions, tool.still_open, tool.ended_with_0, tool.failed, tool.no_outcome,
                           tool.missing_records, tool.not_read)),
        ) if tool.known else (_tool(tool.tool), f"{_number(tool.sessions)} phiên", *("chưa biết",) * 6)
            for tool in view.tools])
    notes = [
        "Đã kết thúc: chỉ tính phiên có chạy lệnh hoặc sửa file. Lệnh xong nghĩa là kết thúc với mã 0, chưa chắc "
        "việc đã đúng.",
        f"Dòng lỗi gặp ở nhiều phiên: {_number(view.repeated_errors)}. Xem chi tiết bằng brain report sessions.",
    ]
    if any(not tool.known for tool in view.tools):
        notes.append("Công cụ ghi “chưa biết”: brain chưa kiểm được công cụ đó báo kết quả lệnh ra sao.")
    if view.older_not_listed:
        notes.append(f"{_number(view.older_not_listed)} phiên cũ hơn không tính vào đây.")
    if view.groups_omitted:
        notes.append(f"Còn {_number(view.groups_omitted)} dự án chưa tính vào bảng này.")
    yield _note(" ".join(notes))


def _steps(steps: Steps) -> tuple[str, ...]:
    declared = "không đo" if steps.declared is None else _number(steps.declared)
    return (_number(steps.offered), _number(steps.sent), _number(steps.acknowledged), declared)


def _skills(view: UseView) -> Iterator[str]:
    heads = ("", "Được gợi ý", "Đã gửi", "Đã nhận", "Agent nói đã dùng")
    yield _table(heads, [("Mọi skill", *_steps(view.skill_steps)), ("Mọi bài học", *_steps(view.lesson_steps))])
    yield _note("Đếm theo số việc. Agent nói đã dùng thì chưa phải bằng chứng. Quan sát được là đã dùng: chưa đo.")
    if view.top_skills:
        yield '<p class="soft note">Skill dùng nhiều nhất</p>'
        yield _table(heads, [(escape(title), *_steps(steps)) for title, steps in view.top_skills])
    states = ", ".join(
        f"{escape(_LESSON_STATES.get(state, state))} {_number(count)}" for state, count in view.lessons_by_state)
    yield _note(f"Bài học đang có: {_number(view.lessons)}" + (f" ({states})." if states else "."))


def _tokens(found: Tokens) -> str:
    if found.known is None:
        return UNKNOWN
    return ("≥ " if found.missing else "") + _number(found.known)


def _cost(view: CostView) -> Iterator[str]:
    if view.models:
        yield _table(
            ("Công cụ", "Model", "Lượt gọi", "Đầu vào mới", "Đọc từ cache", "Ghi vào cache", "Đầu ra",
             "Trong đó suy luận"),
            [(
                _tool(item.tool), escape(item.model), _number(item.requests),
                *(_tokens(item.tokens[name]) for name in (
                    "new_input", "cache_read", "cache_write", "output", "reasoning_in_output")),
            ) for item in view.models], text_columns=2)
    else:
        yield "<p>Chưa thu được lượt gọi model nào trong khoảng này. Đó là thiếu dữ liệu, không phải là không dùng.</p>"
    notes = ["Dấu ≥: có lượt gọi không cho biết số này. Không cộng các công cụ với nhau, vì mỗi công cụ đếm một kiểu. "
             "Brain không biết giá tiền."]
    if view.incomplete_by_tool:
        said = ", ".join(f"{_tool(name)} {_number(count)}" for name, count in view.incomplete_by_tool)
        notes.append(f"Bản ghi chưa đủ số: {said}.")
    if view.stopped_early:
        notes.append("Có quá nhiều bản ghi nên phần cũ nhất chưa được đọc.")
    if view.groups_omitted:
        notes.append(f"Còn {_number(view.groups_omitted)} nhóm ít token hơn chưa tính vào bảng này.")
    yield _note(" ".join(notes))


def _status(view: StatusView, now: datetime) -> Iterator[str]:
    counts = dict(view.doctor_checks)
    fails, warns = counts.get("FAIL", 0), counts.get("WARN", 0)
    if view.doctor_at is None:
        doctor, when = "chưa có lần kiểm nào", "–"
    else:
        when = _clock(view.doctor_at, now)
        doctor = f"{'⚠' if fails or warns else '✓'} {fails} lỗi, {warns} cảnh báo, {counts.get('PASS', 0)} mục đạt"
        if not counts:
            doctor = "có kết quả nhưng không kèm chi tiết"
    both = view.backup_store_at is not None and view.backup_policy_at is not None
    times = [at for at in (view.backup_store_at, view.backup_policy_at) if at is not None]
    yield _table(("Mục", "Tình trạng", "Lúc"), [
        ("Doctor, lần kiểm gần nhất", doctor, when),
        ("Sao lưu kho và quyền", "✓ có cả hai bản" if both else "⚠ thiếu ít nhất một bản",
         _clock(min(times), now) if times else "–"),
        ("Khôi phục thử từ bản sao lưu", "chưa có dữ liệu", "–"),
        ("Chờ bạn duyệt", f"{_number(view.waiting_settings)} thay đổi cấu hình, {_number(view.waiting_skills)} skill",
         ""),
    ], text_columns=3)
    if view.doctor_not_passed:
        yield '<p class="soft note">Mục doctor chưa đạt</p>'
        yield _table(("Mục kiểm", "Kết quả"), [
            (escape(name), "✕ lỗi" if status == "FAIL" else "⚠ cảnh báo") for name, status in view.doctor_not_passed
        ], text_columns=2)
    yield _note("Trang không tự chạy doctor. Muốn kiểm lại thì chạy brain doctor.")


__all__ = ["CSP", "FIRST_REFRESH_S", "REFRESH_S", "render_page"]
