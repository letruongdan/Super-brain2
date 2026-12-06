"""CommonMark-faithful fenced code block stripper for inert Markdown license scanning."""

from __future__ import annotations

import re

_BQ_PREFIX_RE = re.compile(r"^([ ]{0,3})>")
_LIST_MARKER_RE = re.compile(r"^([-*+]|\d{1,9}[.)])([ \t]+)")
_FENCE_CAND_RE = re.compile(r"^(`{3,}|~{3,})(.*)$")


def _expand_cols_from(text: str, start_col: int) -> int:
    col = start_col
    for ch in text:
        if ch == " ":
            col += 1
        elif ch == "\t":
            col += 4 - (col % 4)
        else:
            break
    return col


def _peel_blockquotes(line: str, max_depth: int | None = None) -> tuple[int, str]:
    depth, rest = 0, line
    while max_depth is None or depth < max_depth:
        m = _BQ_PREFIX_RE.match(rest)
        if m is None:
            break
        depth += 1
        after_gt = rest[m.end() :]
        if after_gt.startswith(" "):
            rest = after_gt[1:]
        elif after_gt.startswith("\t"):
            col_after_gt = len(m.group(1)) + 1
            tab_w = 4 - (col_after_gt % 4)
            rest = (" " * (tab_w - 1)) + after_gt[1:]
        else:
            rest = after_gt
    return depth, rest


def _leading_cols(text: str) -> tuple[int, int]:
    cols = chars = 0
    for ch in text:
        if ch == " ":
            cols += 1
            chars += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
            chars += 1
        else:
            break
    return cols, chars


def strip_markdown_fenced_blocks(text: str) -> str:
    """Strip CommonMark fenced blocks while preserving HTML comments, blockquotes, and nested-list stacks."""
    kept: list[str] = []
    fence_char: str | None = None
    fence_len = fence_bq_depth = fence_min_indent = prev_bq_depth = 0
    comment_bq_depth = comment_min_indent = 0
    list_indents: list[int] = []
    in_html_comment = False
    lines = text.splitlines(keepends=True)
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if fence_char is not None:
            bq_depth, rest = _peel_blockquotes(line, max_depth=fence_bq_depth)
            lead_cols, lead_chars = _leading_cols(rest)
            if bq_depth < fence_bq_depth or (fence_min_indent > 0 and rest.strip() and lead_cols < fence_min_indent):
                fence_char, fence_len, fence_bq_depth, fence_min_indent = None, 0, 0, 0
                continue
            close_m = _FENCE_CAND_RE.match(rest[lead_chars:].rstrip("\r\n"))
            if (
                close_m is not None
                and lead_cols <= fence_min_indent + 3
                and close_m.group(1)[0] == fence_char
                and len(close_m.group(1)) >= fence_len
                and not close_m.group(2).strip()
            ):
                fence_char, fence_len, fence_bq_depth, fence_min_indent = None, 0, 0, 0
            idx += 1
            continue

        if in_html_comment:
            c_bq, c_rest = _peel_blockquotes(line, max_depth=comment_bq_depth)
            c_cols, _ = _leading_cols(c_rest)
            if c_bq < comment_bq_depth or (
                comment_min_indent > 0 and c_rest.strip() and c_cols < comment_min_indent
            ):
                in_html_comment, comment_bq_depth, comment_min_indent = False, 0, 0
                continue
            kept.append(line)
            if "-->" in c_rest:
                in_html_comment, comment_bq_depth, comment_min_indent = False, 0, 0
            idx += 1
            continue

        bq_depth, rest = _peel_blockquotes(line)
        if bq_depth != prev_bq_depth:
            list_indents.clear()
        prev_bq_depth = bq_depth

        lead_cols, lead_chars = _leading_cols(rest)
        if rest.strip():
            while list_indents and lead_cols < list_indents[-1]:
                list_indents.pop()
            cur_base = list_indents[-1] if list_indents else 0
            list_m = _LIST_MARKER_RE.match(rest[lead_chars:]) if lead_cols - cur_base <= 3 else None
            if list_m is not None:
                after_marker_col = lead_cols + len(list_m.group(1))
                ws_cols = _expand_cols_from(list_m.group(2), after_marker_col) - after_marker_col
                after = rest[lead_chars + len(list_m.group(0)) :]
                if ws_cols >= 5:
                    new_col = after_marker_col + 1
                    after_cols, after_text = ws_cols - 1, after
                else:
                    new_col = after_marker_col + ws_cols
                    after_cols, after_chars = _leading_cols(after)
                    after_text = after[after_chars:]
                list_indents.append(new_col)
                if after_cols <= 3 and after_text.startswith("<!--"):
                    kept.append(line)
                    if "-->" not in after_text:
                        in_html_comment, comment_bq_depth, comment_min_indent = True, bq_depth, new_col
                    idx += 1
                    continue
                open_m = _FENCE_CAND_RE.match(after_text.rstrip("\r\n")) if after_cols <= 3 else None
                min_indent = new_col
            else:
                tail = rest[lead_chars:]
                if lead_cols <= cur_base + 3 and tail.startswith("<!--"):
                    kept.append(line)
                    if "-->" not in tail:
                        in_html_comment, comment_bq_depth, comment_min_indent = True, bq_depth, cur_base
                    idx += 1
                    continue
                open_m = _FENCE_CAND_RE.match(tail.rstrip("\r\n")) if lead_cols <= cur_base + 3 else None
                min_indent = cur_base
            if open_m is not None and open_m.group(1)[0] not in open_m.group(2):
                fence_char, fence_len = open_m.group(1)[0], len(open_m.group(1))
                fence_bq_depth, fence_min_indent = bq_depth, min_indent
                idx += 1
                continue
        kept.append(line)
        idx += 1
    return "".join(kept)
