"""CommonMark-faithful fenced code block stripper for inert Markdown license scanning."""

from __future__ import annotations

import re

_LIST_MARKER_RE = re.compile(r"^([-*+]|\d{1,9}[.)])(?=[ \t]|$)")
_FENCE_CAND_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_THEMATIC_BREAK_RE = re.compile(r"^([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_ATX_HEADING_RE = re.compile(r"^#{1,6}(?:[ \t]|$)")

_HTML_BLOCK_RULES: tuple[tuple[re.Pattern[str], re.Pattern[str] | None], ...] = (
    (
        re.compile(r"^<(?:pre|script|style|textarea)(?:[ \t>]|$)", re.IGNORECASE),
        re.compile(r"</(?:pre|script|style|textarea)>", re.IGNORECASE),
    ),
    (re.compile(r"^<!--"), re.compile(r"-->")),
    (re.compile(r"^<\?"), re.compile(r"\?>")),
    (re.compile(r"^<![A-Za-z]"), re.compile(r">")),
    (re.compile(r"^<!\[CDATA\["), re.compile(r"\]\]>")),
    (
        re.compile(
            r"^</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|"
            r"dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|"
            r"h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|"
            r"optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|"
            r"tr|track|ul)(?:[ \t]|/?>|$)",
            re.IGNORECASE,
        ),
        None,
    ),
)

_Container = tuple[str, int, bool]


def _measure_indent(line: str, pos: int, col: int, virt: int) -> tuple[int, int, int, int]:
    start_col = col
    if virt > 0:
        col += virt
        virt = 0
    n = len(line)
    while pos < n:
        ch = line[pos]
        if ch == " ":
            col += 1
            pos += 1
        elif ch == "\t":
            col += 4 - (col % 4)
            pos += 1
        else:
            break
    return col - start_col, pos, col, 0


def _advance_cols(line: str, pos: int, col: int, virt: int, count: int) -> tuple[int, int, int]:
    rem = count
    if rem > 0 and virt > 0:
        take = min(virt, rem)
        col += take
        virt -= take
        rem -= take
    n = len(line)
    while rem > 0 and pos < n:
        ch = line[pos]
        if ch == " ":
            pos += 1
            col += 1
            rem -= 1
        elif ch == "\t":
            tab_w = 4 - (col % 4)
            if tab_w <= rem:
                pos += 1
                col += tab_w
                rem -= tab_w
            else:
                pos += 1
                col += rem
                virt = tab_w - rem
                rem = 0
        else:
            break
    return pos, col, virt


def _match_containers(body: str, containers: list[_Container]) -> tuple[int, int, int, int]:
    matched = pos = col = virt = 0
    for kind, req_indent, is_empty in containers:
        indent, npos, ncol, _ = _measure_indent(body, pos, col, virt)
        is_blank = npos == len(body)
        if kind == "bq":
            if indent <= 3 and npos < len(body) and body[npos] == ">":
                pos, col, virt = npos + 1, ncol + 1, 0
                if pos < len(body) and body[pos] in (" ", "\t"):
                    pos, col, virt = _advance_cols(body, pos, col, virt, 1)
                matched += 1
            else:
                break
        elif is_blank:
            if is_empty:
                break
            pos, col, virt = npos, ncol, 0
            matched += 1
        elif indent >= req_indent:
            pos, col, virt = _advance_cols(body, pos, col, virt, req_indent)
            matched += 1
        else:
            break
    return matched, pos, col, virt


def strip_markdown_fenced_blocks(text: str) -> str:
    """Strip CommonMark fenced blocks while preserving HTML blocks and exact tab-stop containers."""
    kept: list[str] = []
    containers: list[_Container] = []
    leaf: str | None = None
    fence_char = ""
    fence_len = 0
    html_end_re: re.Pattern[str] | None = None
    in_paragraph = False
    lines = text.splitlines(keepends=True)
    idx = 0
    while idx < len(lines):
        raw_line = lines[idx]
        body = raw_line.rstrip("\r\n")

        if leaf == "fence":
            matched, pos, col, virt = _match_containers(body, containers)
            if matched < len(containers):
                containers = containers[:matched]
                leaf = None
                in_paragraph = False
                continue
            rem_indent, npos, _, _ = _measure_indent(body, pos, col, virt)
            close_m = _FENCE_CAND_RE.match(body[npos:]) if rem_indent <= 3 else None
            if (
                close_m is not None
                and close_m.group(1)[0] == fence_char
                and len(close_m.group(1)) >= fence_len
                and not close_m.group(2).strip()
            ):
                leaf = None
            idx += 1
            continue

        if leaf == "html":
            matched, pos, col, virt = _match_containers(body, containers)
            if matched < len(containers):
                containers = containers[:matched]
                leaf = None
                html_end_re = None
                in_paragraph = False
                continue
            _, npos, _, _ = _measure_indent(body, pos, col, virt)
            if html_end_re is None and npos == len(body):
                leaf = None
                kept.append(raw_line)
                idx += 1
                continue
            kept.append(raw_line)
            if html_end_re is not None and html_end_re.search(body[pos:]) is not None:
                leaf = None
                html_end_re = None
            idx += 1
            continue

        matched, pos, col, virt = _match_containers(body, containers)
        if matched < len(containers):
            containers = containers[:matched]
            in_paragraph = False

        _, npos, _, _ = _measure_indent(body, pos, col, virt)
        if npos == len(body):
            in_paragraph = False
            kept.append(raw_line)
            idx += 1
            continue

        containers = [(k, r, False) for k, r, _ in containers]
        while True:
            rem_indent, npos, ncol, _ = _measure_indent(body, pos, col, virt)
            if npos == len(body) or rem_indent > 3:
                break
            if body[npos] == ">":
                in_paragraph = False
                pos, col, virt = npos + 1, ncol + 1, 0
                if pos < len(body) and body[pos] in (" ", "\t"):
                    pos, col, virt = _advance_cols(body, pos, col, virt, 1)
                containers.append(("bq", 0, False))
                continue
            if _THEMATIC_BREAK_RE.match(body[npos:]):
                in_paragraph = False
                break
            lm = _LIST_MARKER_RE.match(body[npos:])
            if lm is not None:
                marker = lm.group(1)
                after_pos = npos + len(marker)
                after_col = ncol + len(marker)
                ws_cols, content_pos, content_col, _ = _measure_indent(body, after_pos, after_col, 0)
                is_empty = content_pos == len(body)
                if in_paragraph and (is_empty or (marker[0].isdigit() and marker not in ("1.", "1)"))):
                    break
                in_paragraph = False
                if is_empty or ws_cols >= 5:
                    req_indent = rem_indent + len(marker) + 1
                    if is_empty:
                        pos, col, virt = content_pos, content_col, 0
                    else:
                        pos, col, virt = _advance_cols(body, after_pos, after_col, 0, 1)
                else:
                    req_indent = rem_indent + len(marker) + ws_cols
                    pos, col, virt = content_pos, content_col, 0
                containers.append(("list", req_indent, is_empty))
                if is_empty:
                    break
                continue
            break

        rem_indent, npos, _, _ = _measure_indent(body, pos, col, virt)
        if npos < len(body) and rem_indent <= 3:
            tail = body[npos:]
            matched_html = False
            for start_re, end_re in _HTML_BLOCK_RULES:
                if start_re.match(tail):
                    in_paragraph = False
                    kept.append(raw_line)
                    if end_re is None or end_re.search(tail) is None:
                        leaf = "html"
                        html_end_re = end_re
                    matched_html = True
                    break
            if matched_html:
                idx += 1
                continue
            open_m = _FENCE_CAND_RE.match(tail)
            if open_m is not None and open_m.group(1)[0] not in open_m.group(2):
                in_paragraph = False
                leaf = "fence"
                fence_char = open_m.group(1)[0]
                fence_len = len(open_m.group(1))
                idx += 1
                continue
            in_paragraph = not (_ATX_HEADING_RE.match(tail) or _THEMATIC_BREAK_RE.match(tail))
        elif npos == len(body):
            in_paragraph = False

        kept.append(raw_line)
        idx += 1
    return "".join(kept)
