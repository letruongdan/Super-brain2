"""Linear-time POSIX/Windows/UNC absolute path & identifier scanner for SP4-4 project content."""

from __future__ import annotations

import re

from superbrain.domain.skills._md_commonmark import _iter_inline_blocks

_ABS_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'`]+")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+[\\/][^\s\"'`]+")
_POSIX_SEG_CHARS = r"[\w\u0300-\u036f\u1dc0-\u1dff.%~+-]+"
_POSIX_LEFT_CHARS = frozenset("([\"'=,:`")
_ABS_POSIX_MULTI_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_ROOT_RE = re.compile(
    rf"(?:^|(?<=[\s(\[\"'=,:`]))/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<>])"
)
_ABS_POSIX_AT_START_MULTI_RE = re.compile(
    rf"/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<])"
)
_ABS_POSIX_AT_START_ROOT_RE = re.compile(
    rf"/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<])"
)


def _compile_inline_spec(
    token: str, adj_char: str, pre_chars: str, post_chars: str
) -> tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    escaped_tok = re.escape(token)
    escaped_adj = re.escape(adj_char)
    return (
        adj_char,
        re.compile(rf"(?<!{escaped_adj}){escaped_tok}(?!{escaped_adj})"),
        re.compile(rf"[{pre_chars}]"),
        re.compile(rf"[{post_chars}]"),
    )


_PAIRED_INLINE_SPECS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str]], ...] = (
    _compile_inline_spec("***", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("**", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("*", "*", r"\s(\[\"'=,:<>~", r"\s)\]}}\"'.,;!?:<>~"),
    _compile_inline_spec("___", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("__", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("_", "_", r"\s(\[\"'=,:<>~*", r"\s)\]}}\"'.,;!?:<>~*"),
    _compile_inline_spec("~~", "~", r"\s(\[\"'=,:<>_*", r"\s)\]}}\"'.,;!?:<>_*"),
)
_HTML_VOID_TAGS = frozenset({
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
})
_HTML_BLOCK_OR_VOID_TAGS = frozenset({
    "address",
    "article",
    "aside",
    "basefont",
    "blockquote",
    "body",
    "caption",
    "center",
    "colgroup",
    "dd",
    "details",
    "dialog",
    "dir",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "footer",
    "form",
    "frame",
    "frameset",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "head",
    "header",
    "hgroup",
    "html",
    "iframe",
    "legend",
    "li",
    "main",
    "menu",
    "menuitem",
    "nav",
    "noframes",
    "ol",
    "optgroup",
    "option",
    "p",
    "pre",
    "script",
    "search",
    "section",
    "style",
    "summary",
    "table",
    "tbody",
    "td",
    "textarea",
    "tfoot",
    "th",
    "thead",
    "title",
    "tr",
    "ul",
}) | _HTML_VOID_TAGS
_HTML_INLINE_CLOSE_TAGS = frozenset({
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "big",
    "button",
    "cite",
    "code",
    "del",
    "dfn",
    "em",
    "font",
    "i",
    "ins",
    "kbd",
    "label",
    "mark",
    "q",
    "rp",
    "rt",
    "ruby",
    "s",
    "samp",
    "select",
    "small",
    "span",
    "strike",
    "strong",
    "sub",
    "sup",
    "template",
    "tt",
    "u",
})
_HTML_SAFE_UNMATCHED_CLOSE_TAGS = _HTML_BLOCK_OR_VOID_TAGS | _HTML_INLINE_CLOSE_TAGS
_ASCII_HTML_WS = frozenset(" \t\n\f\r")
_HTML_TAG_START_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[ \t\n\f\r/>])", re.ASCII)
_HTML_CLOSE_TAG_END_RE = re.compile(r"[ \t\n\f\r]*>", re.ASCII)
_HTML_TAG_DELIM_RE = re.compile(r"""[<>"']""")
_MAX_WRAPPER_PASSES = 6


def _has_candidate_abs_slash(text: str) -> bool:
    """Fast O(N) C-accelerated prefilter checking if any ``/`` has a candidate left boundary."""
    pos = text.find("/")
    if pos == -1:
        return False
    n = len(text)
    while pos != -1:
        if (
            (pos == 0 or (prev := text[pos - 1]) in _POSIX_LEFT_CHARS or prev.isspace())
            and pos + 1 < n
            and text[pos + 1] != "/"
        ):
            return True
        pos = text.find("/", pos + 1)
    return False


def _has_raw_abs_posix(text: str) -> bool:
    if not _has_candidate_abs_slash(text):
        return False
    return bool(_ABS_POSIX_MULTI_RE.search(text) or _ABS_POSIX_ROOT_RE.search(text))


def _mask_balanced_inline_pairs(
    cur: str,
    keep: list[bool],
    adj_char: str,
    run_re: re.Pattern[str],
    pre_re: re.Pattern[str],
    post_re: re.Pattern[str],
) -> bool:
    """Drop balanced inline wrapper delimiters via ``keep`` in O(N) without phantom spaces or slices."""
    if adj_char not in cur:
        return False
    changed = False
    stack: list[tuple[int, int]] = []
    text_len = len(cur)
    for match in run_re.finditer(cur):
        start, end = match.start(), match.end()
        prev_ch = cur[start - 1] if start > 0 else ""
        next_ch = cur[end] if end < text_len else ""
        can_open = (
            (start == 0 or bool(pre_re.fullmatch(prev_ch)))
            and end < text_len
            and not next_ch.isspace()
            and next_ch != adj_char
        )
        can_close = (
            start > 0
            and not prev_ch.isspace()
            and prev_ch != adj_char
            and (end == text_len or bool(post_re.fullmatch(next_ch)))
        )
        if can_open and not can_close:
            stack.append((start, end))
        elif can_close and stack:
            o_start, o_end = stack.pop()
            for idx in range(o_start, o_end):
                keep[idx] = False
            for idx in range(start, end):
                keep[idx] = False
            changed = True
        elif can_open:
            stack.append((start, end))
    return changed


def _find_html_tag_end(
    text: str, start: int, last_gt: int, unclosed_quotes: set[str]
) -> int | None:
    """Scan an HTML tag header linearly in O(N), skipping ``>``/``<`` inside quoted attribute values."""
    quote: str | None = None
    pos = start
    limit = min(len(text), last_gt + 1)
    while pos < limit:
        if quote is not None:
            close_q = text.find(quote, pos, limit)
            if close_q == -1:
                unclosed_quotes.add(quote)
                return None
            quote = None
            pos = close_q + 1
            continue
        m = _HTML_TAG_DELIM_RE.search(text, pos, limit)
        if m is None:
            return None
        ch = m.group(0)
        if ch == ">":
            return m.start()
        if ch == "<":
            return None
        if ch not in unclosed_quotes:
            quote = ch
        pos = m.end()
    return None


def _extract_html_attr_values(attrs: str) -> list[str]:
    """Extract quoted and unquoted HTML attribute values (plus bare tokens) linearly in O(N)."""
    values: list[str] = []
    idx = 0
    length = len(attrs)
    while idx < length:
        while idx < length and attrs[idx] in _ASCII_HTML_WS:
            idx += 1
        if idx >= length:
            break
        tok_start = idx
        while idx < length and attrs[idx] not in _ASCII_HTML_WS and attrs[idx] not in ("=", '"', "'"):
            idx += 1
        token = attrs[tok_start:idx]
        while idx < length and attrs[idx] in _ASCII_HTML_WS:
            idx += 1
        if idx < length and attrs[idx] == "=":
            idx += 1
            while idx < length and attrs[idx] in _ASCII_HTML_WS:
                idx += 1
            if idx < length and attrs[idx] in ('"', "'"):
                q = attrs[idx]
                idx += 1
                close_q = attrs.find(q, idx)
                if close_q == -1:
                    values.append(attrs[idx:])
                    break
                values.append(attrs[idx:close_q])
                idx = close_q + 1
            else:
                val_start = idx
                while idx < length and attrs[idx] not in _ASCII_HTML_WS:
                    idx += 1
                if val_start < idx:
                    values.append(attrs[val_start:idx])
        elif idx < length and attrs[idx] in ('"', "'"):
            if token:
                values.append(token)
            q = attrs[idx]
            idx += 1
            close_q = attrs.find(q, idx)
            if close_q == -1:
                values.append(attrs[idx:])
                break
            values.append(attrs[idx:close_q])
            idx = close_q + 1
        elif token:
            values.append(token)
    return values


def _html_attrs_have_abs_posix(attrs: str, *, _depth: int) -> bool:
    if _has_raw_abs_posix(attrs):
        return True
    return any(has_abs_posix_path(val, _depth=_depth) for val in _extract_html_attr_values(attrs))


def _peel_markdown_and_boundaries(cur: str) -> tuple[str, bool, set[int], set[int]]:
    """Peel balanced inline Markdown wrappers while recording adjacent ``<``/``>`` wrapper boundaries."""
    keep = [True] * len(cur)
    md_changed = False
    for adj_char, run_re, pre_re, post_re in _PAIRED_INLINE_SPECS:
        if _mask_balanced_inline_pairs(cur, keep, adj_char, run_re, pre_re, post_re):
            md_changed = True
    if not md_changed:
        sep_before: set[int] = set()
        pos = 0
        while (lt := cur.find("<", pos)) != -1:
            if lt == 0 or not (cur[lt - 1].isalnum() or cur[lt - 1] in "._-"):
                sep_before.add(lt)
            pos = lt + 1
        return cur, False, sep_before, set()
    out: list[str] = []
    sep_before = set()
    sep_after: set[int] = set()
    text_len = len(cur)
    for idx, ch in enumerate(cur):
        if not keep[idx]:
            continue
        out_idx = len(out)
        if ch == "<":
            if idx == 0 or not keep[idx - 1] or not (cur[idx - 1].isalnum() or cur[idx - 1] in "._-"):
                sep_before.add(out_idx)
        elif ch == ">":
            if idx + 1 < text_len and not keep[idx + 1]:
                sep_after.add(out_idx + 1)
        out.append(ch)
    return "".join(out), True, sep_before, sep_after


def _starts_with_abs_posix(text: str, pos: int) -> bool:
    return bool(_ABS_POSIX_AT_START_MULTI_RE.match(text, pos) or _ABS_POSIX_AT_START_ROOT_RE.match(text, pos))


def _strip_tags_and_scan_attrs(
    block: str, sep_before: set[int], sep_after: set[int], *, _depth: int = 0
) -> tuple[str, bool, bool]:
    """Scan comments, quoted-attr HTML tags, and angle wrappers linearly without O(N^2) slicing."""
    if _depth > _MAX_WRAPPER_PASSES:
        return "", True, True
    open_counts: dict[str, int] = {}
    open_depth = 0
    chunks: list[str] = []
    cursor = 0
    html_changed = False
    prev_open_end = -1
    prev_open_sep = False
    prev_close_end = -1
    text_len = len(block)
    last_gt = block.rfind(">")
    last_comment_end = block.rfind("-->")
    unclosed_quotes: set[str] = set()
    while last_gt != -1:
        lt = block.find("<", cursor)
        if lt == -1 or lt > last_gt:
            break
        chunks.append(block[cursor:lt])
        if block.startswith("<!--", lt):
            end_c = (
                block.find("-->", lt + 4, last_comment_end + 3)
                if last_comment_end != -1 and lt + 4 <= last_comment_end
                else -1
            )
            if end_c != -1:
                if has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(
                    block, end_c + 3
                ):
                    return "", True, True
                prev_open_end = -1
                prev_close_end = end_c + 3
                chunks.append(" ")
                cursor = end_c + 3
                html_changed = True
                continue
        hdr = _HTML_TAG_START_RE.match(block, lt)
        if hdr is not None:
            raw_name = hdr.group(2)
            tag = raw_name.lower()
            if hdr.group(1):
                close_end = _HTML_CLOSE_TAG_END_RE.match(block, hdr.end())
                if close_end is not None:
                    gt = close_end.end() - 1
                    prev_open_end = -1
                    prev_close_end = gt + 1
                    if open_counts.get(tag, 0) > 0:
                        open_counts[tag] -= 1
                        open_depth = max(0, open_depth - 1)
                        if tag in _HTML_BLOCK_OR_VOID_TAGS or (gt + 1) in sep_after:
                            if _starts_with_abs_posix(block, gt + 1):
                                return "", True, True
                            chunks.append(" ")
                    else:
                        if _starts_with_abs_posix(block, gt + 1):
                            return "", True, True
                        chunks.append(" " if tag in _HTML_SAFE_UNMATCHED_CLOSE_TAGS else f" /{raw_name} ")
                    cursor = gt + 1
                    html_changed = True
                    continue
            else:
                gt_open = _find_html_tag_end(block, hdr.end(), last_gt, unclosed_quotes)
                if gt_open is not None:
                    raw_rest = block[hdr.end() : gt_open]
                    if raw_rest == "" or raw_rest == "/" or raw_rest[0] in _ASCII_HTML_WS:
                        self_close = raw_rest.endswith("/") and (
                            len(raw_rest) == 1
                            or raw_rest[-2] in _ASCII_HTML_WS
                            or raw_rest[-2] in ('"', "'")
                        )
                        attrs = raw_rest[:-1] if self_close else raw_rest
                        if attrs and _html_attrs_have_abs_posix(attrs, _depth=_depth + 1):
                            return "", True, True
                        if tag in _HTML_BLOCK_OR_VOID_TAGS or self_close:
                            effective_sep_before = True
                        elif lt == prev_open_end:
                            effective_sep_before = prev_open_sep
                        elif lt == prev_close_end:
                            effective_sep_before = True
                        else:
                            effective_sep_before = lt in sep_before
                        if (effective_sep_before or (gt_open + 1) in sep_after) and _starts_with_abs_posix(
                            block, gt_open + 1
                        ):
                            return "", True, True
                        if not self_close and tag not in _HTML_VOID_TAGS:
                            open_depth += 1
                            if open_depth > _MAX_WRAPPER_PASSES:
                                return "", True, True
                            open_counts[tag] = open_counts.get(tag, 0) + 1
                            if tag in _HTML_BLOCK_OR_VOID_TAGS:
                                prev_open_end = -1
                                prev_close_end = gt_open + 1
                            else:
                                prev_open_end = gt_open + 1
                                prev_open_sep = effective_sep_before
                                prev_close_end = -1
                        else:
                            prev_open_end = -1
                            prev_close_end = gt_open + 1
                        if tag in _HTML_BLOCK_OR_VOID_TAGS or effective_sep_before or (gt_open + 1) in sep_after:
                            chunks.append(" ")
                        cursor = gt_open + 1
                        html_changed = True
                        continue
        if lt + 1 < text_len and not block[lt + 1].isspace():
            search_end = min(text_len, last_gt + 1)
            next_lt = block.find("<", lt + 1, search_end)
            gt_end = next_lt if next_lt != -1 else search_end
            gt = block.find(">", lt + 1, gt_end)
            if gt != -1 and gt > lt + 1:
                inner = block[lt + 1 : gt]
                chunks.append(f" {inner} ")
                cursor = gt + 1
                html_changed = True
                continue
        chunks.append("<")
        cursor = lt + 1
    chunks.append(block[cursor:])
    return "".join(chunks), False, html_changed


def _block_has_abs_posix_path(block: str, *, _depth: int = 0) -> bool:
    if _depth > _MAX_WRAPPER_PASSES:
        return True
    if _has_raw_abs_posix(block):
        return True
    cur = block
    for pass_idx in range(_MAX_WRAPPER_PASSES + 1):
        md_cur, md_changed, sep_before, sep_after = _peel_markdown_and_boundaries(cur)
        if md_changed and _has_raw_abs_posix(md_cur):
            return True
        next_cur, blocked, html_changed = _strip_tags_and_scan_attrs(
            md_cur, sep_before, sep_after, _depth=_depth
        )
        if blocked:
            return True
        if _has_raw_abs_posix(next_cur):
            return True
        if not md_changed and not html_changed:
            return False
        if pass_idx >= _MAX_WRAPPER_PASSES:
            return True
        cur = next_cur
    return True


def has_abs_posix_path(text: str, *, _depth: int = 0) -> bool:
    """Return True if ``text`` embeds any absolute POSIX path outside relative references."""
    if _depth > _MAX_WRAPPER_PASSES:
        return True
    return any(_block_has_abs_posix_path(block, _depth=_depth) for block in _iter_inline_blocks(text))


def scan_text_for_paths_and_idents(
    label: str, text: str, forbidden_identifiers: frozenset[str]
) -> list[str]:
    """Scan ``text`` labeled ``label`` for Windows/UNC/POSIX absolute paths and forbidden project IDs."""
    hits: list[str] = []
    if _ABS_WIN_PATH_RE.search(text) or _UNC_PATH_RE.search(text) or has_abs_posix_path(text):
        hits.append(f"{label}:absolute_path")
    lowered = text.casefold()
    for ident in sorted(forbidden_identifiers):
        if ident and re.search(rf"(?<![A-Za-z0-9_-]){re.escape(ident.casefold())}(?![A-Za-z0-9_-])", lowered):
            hits.append(f"{label}:forbidden_identifier:{ident}")
    return hits
