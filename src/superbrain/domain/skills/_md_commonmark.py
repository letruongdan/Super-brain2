"""Linear-time CommonMark visual-column block splitter for SP4-4 project-content checks."""

from __future__ import annotations

import re

_ATX_BODY_RE = re.compile(r"#{1,6}(?:[ \t]|$)")
_ORD_MARKER_RE = re.compile(r"[0-9]{1,9}[.)]")
_FENCE_BODY_RE = re.compile(r"(`{3,}|~{3,})(.*)$")
_HTML_BLOCK_TYPE1_OPEN_RE = re.compile(
    r"<(?:script|pre|style|textarea)(?:[ \t]|>|(?=$))", re.IGNORECASE | re.ASCII
)
_HTML_BLOCK_TYPE1_CLOSE_RE = re.compile(r"</(?:script|pre|style|textarea)>", re.IGNORECASE | re.ASCII)
_HTML_BLOCK_TYPE2_CLOSE_RE = re.compile(r"-->")
_HTML_BLOCK_TYPE3_CLOSE_RE = re.compile(r"\?>")
_HTML_BLOCK_TYPE4_OPEN_RE = re.compile(r"<![A-Z]")
_HTML_BLOCK_TYPE4_CLOSE_RE = re.compile(r">")
_HTML_BLOCK_TYPE5_CLOSE_RE = re.compile(r"]]>")
_HTML_BLOCK_TYPE6_OPEN_RE = re.compile(
    r"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|"
    r"dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
    r"h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
    r"optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr|"
    r"track|ul)(?:[ \t]|/?>|$)",
    re.IGNORECASE | re.ASCII,
)
_COMMONMARK_LINE_SPLIT_RE = re.compile(r"\r\n|\n|\r")


def _measure_ws(text: str, idx: int, col: int, virt_sp: int) -> tuple[int, int, int]:
    """Scan consecutive horizontal whitespace using global 4-column tab stops."""
    w = virt_sp
    c = col + virt_sp
    i = idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == " ":
            w += 1
            c += 1
            i += 1
        elif ch == "\t":
            step = 4 - (c % 4)
            w += step
            c += step
            i += 1
        else:
            break
    return i, w, c


def _consume_cols(text: str, idx: int, col: int, virt_sp: int, target_cols: int) -> tuple[int, int, int]:
    """Consume exact visual columns of leading whitespace, preserving partial-tab virtual spaces."""
    rem = target_cols
    if virt_sp >= rem:
        return idx, col + rem, virt_sp - rem
    rem -= virt_sp
    col += virt_sp
    virt_sp = 0
    n = len(text)
    while rem > 0 and idx < n:
        ch = text[idx]
        if ch == " ":
            rem -= 1
            col += 1
            idx += 1
        elif ch == "\t":
            step = 4 - (col % 4)
            idx += 1
            if step > rem:
                return idx, col + rem, step - rem
            rem -= step
            col += step
        else:
            break
    return idx, col, 0


def _slice_from_cursor(text: str, idx: int, virt_sp: int) -> str:
    """Materialize the unconsumed tail of ``text``, prepending split-tab virtual spaces."""
    return (" " * virt_sp) + text[idx:] if virt_sp else text[idx:]


def _tail_min_start_for_hr(line: str, ch: str) -> int:
    """Return earliest index ``k`` such that ``line[k:]`` contains only ``ch``, spaces, and tabs."""
    idx = len(line) - 1
    while idx >= 0 and line[idx] in (ch, " ", "\t"):
        idx -= 1
    return idx + 1


def _has_at_least_n_char(line: str, start: int, ch: str, target: int) -> bool:
    """Return ``True`` once ``target`` occurrences of ``ch`` appear in ``line[start:]``."""
    count = 0
    for c_idx in range(start, len(line)):
        if line[c_idx] == ch:
            count += 1
            if count >= target:
                return True
    return False


def _is_setext_or_hr(
    line: str,
    *,
    start: int = 0,
    col: int = 0,
    virt_sp: int = 0,
    allow_setext: bool = True,
) -> bool:
    """Detect Setext underlines and thematic breaks in strict O(N) using visual tab-stop indentation."""
    nonws_idx, ws_cols, _ = _measure_ws(line, start, col, virt_sp)
    n = len(line)
    if ws_cols > 3 or nonws_idx >= n:
        return False
    ch = line[nonws_idx]
    if ch not in ("=", "*", "-", "_"):
        return False
    count_ch = 0
    seen_ws = False
    pure_run = True
    i = nonws_idx
    while i < n:
        c = line[i]
        if c == ch:
            if seen_ws:
                pure_run = False
            count_ch += 1
        elif c in (" ", "\t"):
            seen_ws = True
        else:
            return False
        i += 1
    if allow_setext and pure_run and ch in ("=", "-"):
        return True
    if ch in ("*", "-", "_"):
        return count_ch >= 3
    return False


def _try_match_container(
    line: str,
    idx: int,
    col: int,
    virt_sp: int,
    *,
    in_paragraph: bool,
    hr_min_start: dict[str, int] | None = None,
) -> tuple[str, int, int, int, int] | None:
    """Try matching one blockquote (``>``) or list-item marker at cursor ``(idx, col, virt_sp)``."""
    nonws_idx, ws_cols, nonws_col = _measure_ws(line, idx, col, virt_sp)
    n = len(line)
    if nonws_idx >= n or ws_cols > 3:
        return None
    ch = line[nonws_idx]
    if ch == ">":
        n_idx, n_col, n_virt = nonws_idx + 1, nonws_col + 1, 0
        _, sp_after, _ = _measure_ws(line, n_idx, n_col, 0)
        if sp_after >= 1:
            n_idx, n_col, n_virt = _consume_cols(line, n_idx, n_col, 0, 1)
        return ("quote", 0, n_idx, n_col, n_virt)
    m_end = -1
    is_ord_non_one = False
    if ch in ("-", "*", "+"):
        if ch in ("-", "*"):
            if hr_min_start is not None:
                min_s = hr_min_start.get(ch)
                if min_s is None:
                    min_s = _tail_min_start_for_hr(line, ch)
                    hr_min_start[ch] = min_s
                is_hr = nonws_idx >= min_s and _has_at_least_n_char(line, nonws_idx, ch, 3)
            else:
                is_hr = _is_setext_or_hr(line, start=idx, col=col, virt_sp=virt_sp, allow_setext=False)
            if is_hr:
                return None
        m_end = nonws_idx + 1
    elif "0" <= ch <= "9" and (om := _ORD_MARKER_RE.match(line, nonws_idx)) is not None:
        m_end = om.end()
        is_ord_non_one = int(line[nonws_idx : m_end - 1]) != 1
    if m_end == -1:
        return None
    if m_end < n and line[m_end] not in (" ", "\t"):
        return None
    m_width = m_end - nonws_idx
    m_col = nonws_col + m_width
    after_idx, after_ws, _ = _measure_ws(line, m_end, m_col, 0)
    if in_paragraph and (is_ord_non_one or after_idx == n):
        return None
    spaces_after = 1 if (after_idx == n or after_ws >= 5) else after_ws
    n_idx, n_col, n_virt = _consume_cols(line, m_end, m_col, 0, spaces_after) if after_ws >= 1 else (m_end, m_col, 0)
    return ("list", ws_cols + m_width + spaces_after, n_idx, n_col, n_virt)


def _match_html_block_open(line: str, start: int) -> tuple[re.Pattern[str] | None] | None:
    """Match a CommonMark section 4.6 Type 1-6 HTML block opening line and return ``(close_re,)``."""
    if _HTML_BLOCK_TYPE1_OPEN_RE.match(line, start) is not None:
        return (_HTML_BLOCK_TYPE1_CLOSE_RE,)
    if line.startswith("<!--", start):
        return (_HTML_BLOCK_TYPE2_CLOSE_RE,)
    if line.startswith("<?", start):
        return (_HTML_BLOCK_TYPE3_CLOSE_RE,)
    if _HTML_BLOCK_TYPE4_OPEN_RE.match(line, start) is not None:
        return (_HTML_BLOCK_TYPE4_CLOSE_RE,)
    if line.startswith("<![CDATA[", start):
        return (_HTML_BLOCK_TYPE5_CLOSE_RE,)
    if _HTML_BLOCK_TYPE6_OPEN_RE.match(line, start) is not None:
        return (None,)
    return None


def _split_commonmark_lines(text: str) -> list[str]:
    """Split Markdown text strictly on CommonMark section 2.1 ASCII line endings."""
    if not text:
        return []
    lines = _COMMONMARK_LINE_SPLIT_RE.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _iter_inline_blocks(text: str) -> list[str]:
    """Split Markdown text into blocks using a visual-column CommonMark container stack."""
    blocks: list[str] = []
    current: list[str] = []
    containers: list[tuple[str, int, bool]] = []
    quote_indices: list[int] = []
    open_fence: tuple[str, int, int] | None = None
    open_html: tuple[re.Pattern[str] | None, int] | None = None
    in_indented_code = False

    def _flush() -> None:
        if current:
            blocks.append("\n".join(current))
            current.clear()

    def _trim_containers(depth: int) -> None:
        del containers[depth:]
        while quote_indices and quote_indices[-1] >= depth:
            quote_indices.pop()

    for raw_line in _split_commonmark_lines(text):
        n = len(raw_line)
        idx, col, virt_sp = 0, 0, 0
        active_depth = (
            open_fence[2]
            if open_fence is not None
            else (open_html[1] if open_html is not None else len(containers))
        )
        limit = min(active_depth, len(containers))
        matched = 0
        ws_end, ws_cols, ws_end_col = _measure_ws(raw_line, idx, col, virt_sp)
        qi = 0
        n_quotes = len(quote_indices)
        while matched < limit:
            if ws_end >= n:
                next_q = quote_indices[qi] if qi < n_quotes else limit
                target = min(next_q, limit)
                if target == len(containers) and target > matched and not containers[target - 1][2]:
                    target -= 1
                matched = target
                idx, col, virt_sp = ws_end, ws_end_col, 0
                ws_cols = 0
                break
            c_kind = containers[matched][0]
            if c_kind == "list":
                run_consumed = 0
                while matched < limit and containers[matched][0] == "list":
                    need = containers[matched][1]
                    if ws_cols - run_consumed < need:
                        break
                    run_consumed += need
                    matched += 1
                if run_consumed:
                    idx, col, virt_sp = _consume_cols(raw_line, idx, col, virt_sp, run_consumed)
                    ws_cols -= run_consumed
                if matched == limit or containers[matched][0] == "list":
                    break
            if ws_cols <= 3 and raw_line[ws_end] == ">":
                idx, col, virt_sp = ws_end + 1, ws_end_col + 1, 0
                ws_end, ws_cols, ws_end_col = _measure_ws(raw_line, idx, col, 0)
                if ws_cols >= 1:
                    idx, col, virt_sp = _consume_cols(raw_line, idx, col, 0, 1)
                    ws_cols -= 1
                matched += 1
                qi += 1
            else:
                break

        all_matched = matched == len(containers)

        if open_fence is not None:
            f_char, f_len, f_depth = open_fence
            if matched < f_depth:
                _trim_containers(matched)
                _flush()
                open_fence = None
                in_indented_code = False
                all_matched = True
            else:
                if ws_end >= n:
                    _flush()
                    continue
                core = raw_line[ws_end:].rstrip(" \t")
                if ws_cols <= 3 and len(core) >= f_len and all(c == f_char for c in core):
                    _flush()
                    open_fence = None
                    continue
                current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                continue

        if open_html is not None:
            close_re, block_depth = open_html
            if matched < block_depth:
                _trim_containers(matched)
                _flush()
                open_html = None
                in_indented_code = False
                all_matched = True
            else:
                if ws_end >= n:
                    if close_re is None:
                        _flush()
                        open_html = None
                        continue
                    current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                    continue
                line_tail = _slice_from_cursor(raw_line, idx, virt_sp)
                current.append(line_tail)
                if close_re is not None and close_re.search(line_tail) is not None:
                    _flush()
                    open_html = None
                continue

        if ws_end >= n:
            _trim_containers(matched)
            _flush()
            in_indented_code = False
            continue

        for mi in range(matched - 1, -1, -1):
            mk, mneed, has_content = containers[mi]
            if has_content:
                break
            containers[mi] = (mk, mneed, True)

        if in_indented_code:
            if all_matched and ws_cols >= 4:
                idx, col, virt_sp = _consume_cols(raw_line, idx, col, virt_sp, 4)
                current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                continue
            _flush()
            in_indented_code = False

        in_paragraph = bool(current)
        new_containers: list[tuple[str, int]] = []
        hr_min_start: dict[str, int] = {}
        while (
            cont := _try_match_container(
                raw_line,
                idx,
                col,
                virt_sp,
                in_paragraph=all_matched and in_paragraph and not new_containers,
                hr_min_start=hr_min_start,
            )
        ) is not None:
            c_kind, c_need, idx, col, virt_sp = cont
            new_containers.append((c_kind, c_need))

        if new_containers:
            if not all_matched:
                _trim_containers(matched)
            _flush()
            nonws_idx, ws_cols, _ = _measure_ws(raw_line, idx, col, virt_sp)
            trailing_blank = nonws_idx >= n
            for ni, (nk, nneed) in enumerate(new_containers):
                is_last = ni == len(new_containers) - 1
                if nk == "quote":
                    quote_indices.append(len(containers))
                containers.append((nk, nneed, not (is_last and nk == "list" and trailing_blank)))
            all_matched = True
            if trailing_blank:
                continue

        nonws_idx, ws_cols, _ = _measure_ws(raw_line, idx, col, virt_sp)
        if ws_cols <= 3 and (fence_m := _FENCE_BODY_RE.match(raw_line, nonws_idx)) is not None:
            marker, info = fence_m.group(1), fence_m.group(2)
            if not (marker[0] == "`" and "`" in info):
                if not all_matched:
                    _trim_containers(matched)
                _flush()
                if info.strip(" \t"):
                    blocks.append(info)
                open_fence = (marker[0], len(marker), len(containers))
                continue

        if ws_cols <= 3 and nonws_idx < n and raw_line[nonws_idx] == "<":
            html_rule = _match_html_block_open(raw_line, nonws_idx)
            if html_rule is not None:
                if not all_matched:
                    _trim_containers(matched)
                _flush()
                close_re = html_rule[0]
                current.append(_slice_from_cursor(raw_line, idx, virt_sp))
                if close_re is None or close_re.search(raw_line, nonws_idx) is None:
                    open_html = (close_re, len(containers))
                else:
                    _flush()
                continue

        if ws_cols <= 3 and _ATX_BODY_RE.match(raw_line, nonws_idx) is not None:
            if not all_matched:
                _trim_containers(matched)
            _flush()
            blocks.append(raw_line[nonws_idx:])
            continue

        if _is_setext_or_hr(
            raw_line,
            start=idx,
            col=col,
            virt_sp=virt_sp,
            allow_setext=all_matched and in_paragraph and not new_containers,
        ):
            if not all_matched:
                _trim_containers(matched)
            _flush()
            continue

        if not all_matched and not current:
            _trim_containers(matched)

        if not current and ws_cols >= 4:
            idx, col, virt_sp = _consume_cols(raw_line, idx, col, virt_sp, 4)
            in_indented_code = True

        current.append(_slice_from_cursor(raw_line, idx, virt_sp))
    _flush()
    return blocks
