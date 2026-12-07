"""SP4-4 Skill Promotion Test Pack & Fixture (explicitly scoped ``fixture``).

Scope notice:
    Everything in this module carries ``SP4_PROMOTION_SCOPE = "fixture"``.
    SP3 skill storage tables and SP4-4 production ``application/skill_promotion.py``
    do not exist yet on baseline ``33f017f``. The protocols, canonical batch
    manifest builder, dataset factory, fake atomic promotion/variant store, and
    reusable before/after state assertion helpers here are designed so the same
    oracle can run against SP3+SP4 real transaction APIs once SP3 lands.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import re
import secrets
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    APPROVAL_TTL,
    CLI_HARNESS_ID,
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    IssuedNonce,
    RecoveryScope,
    RiskLevel,
    RiskResource,
    SignerEnrollment,
    SignerRecord,
    canonical_utc,
    classify_proposal_risk,
    effective_risk,
    parse_ssh_public_key,
    required_channels,
)
from superbrain.core._kernel_send_attempts import canonicalize_resource_digests
from superbrain.core._kernel_workspace import FilterPolicy
from superbrain.core.canonical import canonical_digest, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    LineageRef,
    LineageSet,
    ObjectRef,
    Principal,
    RepoPolicy,
    ResourceDigest,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)

SP4_PROMOTION_SCOPE: Literal["fixture"] = "fixture"

DEFAULT_MIN_READ_ACKS = 5
DEFAULT_MIN_DISTINCT_REPOS = 2
DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO = 3
DEFAULT_DORMANT_IDLE_DAYS = 90
PROMOTION_MANIFEST_SCHEMA_VERSION = 1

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
_COMMONMARK_LINE_SPLIT_RE = re.compile(r"\r\n|\n|\r")
_HTML_TAG_START_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[ \t\n\f\r/>])", re.ASCII)
_HTML_CLOSE_TAG_END_RE = re.compile(r"[ \t\n\f\r]*>", re.ASCII)
_HTML_TAG_DELIM_RE = re.compile(r"""[<>"']""")
_ABS_POSIX_AT_START_MULTI_RE = re.compile(
    rf"/(?!/)(?:{_POSIX_SEG_CHARS}/)+{_POSIX_SEG_CHARS}/?(?=$|[\s)\]}}\"'.,;!?`:<])"
)
_ABS_POSIX_AT_START_ROOT_RE = re.compile(
    rf"/(?!/)(?:{_POSIX_SEG_CHARS})(?:/?)(?=$|[\s)\]}}\"'.,;!?`:<])"
)
_MAX_WRAPPER_PASSES = 6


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
    """Try matching one blockquote (`>`) or list-item marker at cursor ``(idx, col, virt_sp)``."""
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
    """Match a CommonMark §4.6 Type 1–6 HTML block opening line and return ``(close_re,)``."""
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
    """Split Markdown text strictly on CommonMark §2.1 ASCII line endings (\\r\\n, \\n, \\r)."""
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


def _has_candidate_abs_slash(text: str) -> bool:
    """Fast O(N) C-accelerated prefilter checking if any '/' has a candidate left boundary."""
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
    """Scan an HTML tag header linearly in O(N), skipping `>`/`<` inside quoted attribute values."""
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
    return any(_has_abs_posix_path(val, _depth=_depth) for val in _extract_html_attr_values(attrs))


def _peel_markdown_and_boundaries(cur: str) -> tuple[str, bool, set[int], set[int]]:
    """Peel balanced inline Markdown wrappers while recording adjacent `<`/`>` wrapper boundaries."""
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
                if _has_abs_posix_path(block[lt + 4 : end_c], _depth=_depth + 1) or _starts_with_abs_posix(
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


class SkillScope(StrEnum):
    PROJECT = "project"
    OWNER = "owner"
    PUBLIC = "public"


class SkillStatus(StrEnum):
    ACTIVE = "active"
    PENDING_APPROVAL = "pending_approval"
    DORMANT = "dormant"
    REJECTED = "rejected"


@dataclass(frozen=True)
class ManifestFieldSpec:
    """Documents whether a promotion manifest field is spec-locked or pending §19 sign-off."""

    field_name: str
    classification: Literal["spec_locked", "pending_§19"]
    basis: str


MANIFEST_FIELD_TAGS: Mapping[str, ManifestFieldSpec] = {
    "schema_version": ManifestFieldSpec(
        "schema_version", "pending_§19", "SP4-0 §3 #5 proposed canonical manifest schema_version=1"
    ),
    "store_id": ManifestFieldSpec("store_id", "spec_locked", "§11.3 ApprovalMessage.store_id"),
    "owner_id": ManifestFieldSpec("owner_id", "spec_locked", "§8.7 & §11.3 ApprovalMessage.owner_id"),
    "source_repo_id": ManifestFieldSpec(
        "source_repo_id", "pending_§19", "SP4-0 §3 #5 proposed single source_repo_id binding per batch"
    ),
    "target_scope": ManifestFieldSpec("target_scope", "spec_locked", "§8.7 promotion target_scope='owner'"),
    "items": ManifestFieldSpec(
        "items", "spec_locked", "§8.7 batch subject of full SkillRefs (canonical sort order is pending_§19)"
    ),
    "item.skill_ref": ManifestFieldSpec(
        "item.skill_ref", "spec_locked", "§8.7 & §8.8 full (skill_id, revision_epoch, revision, digest)"
    ),
    "item.group_id": ManifestFieldSpec("item.group_id", "spec_locked", "§8.8 head key (group, variant, scope, repo)"),
    "item.variant_id": ManifestFieldSpec(
        "item.variant_id", "spec_locked", "§8.8 head key (group, variant, scope, repo)"
    ),
    "item.closure_resource_digests": ManifestFieldSpec(
        "item.closure_resource_digests", "spec_locked", "§11.3 digest of full accompanying resource closure"
    ),
    "item.expected_owner_head_ref": ManifestFieldSpec(
        "item.expected_owner_head_ref",
        "pending_§19",
        "SP4-0 §3 #5 proposed optimistic concurrency precondition on owner head",
    ),
    "envelope.action": ManifestFieldSpec(
        "envelope.action",
        "spec_locked",
        "§11.3 ApprovalAction.SKILL_PROMOTE (shared by batch/default/merge until dedicated sub-actions lock in §19)",
    ),
    "envelope.risk_level": ManifestFieldSpec(
        "envelope.risk_level", "spec_locked", "§11.3 server-classified risk (low for plain-text c6)"
    ),
    "envelope.risk_policy_version": ManifestFieldSpec(
        "envelope.risk_policy_version", "spec_locked", "§11.3 ApprovalMessage.risk_policy_version"
    ),
    "envelope.subject_revision": ManifestFieldSpec(
        "envelope.subject_revision", "spec_locked", "§11.3 ApprovalMessage.subject_revision"
    ),
    "envelope.trust_generation": ManifestFieldSpec(
        "envelope.trust_generation", "spec_locked", "§11.3 ApprovalMessage.trust_generation"
    ),
    "envelope.nonce": ManifestFieldSpec("envelope.nonce", "spec_locked", "§11.3 server-issued single-use nonce"),
    "envelope.expires_at": ManifestFieldSpec("envelope.expires_at", "spec_locked", "§11.3 approval expiry"),
}


@dataclass(frozen=True)
class SkillRef:
    """Full immutable 4-tuple skill revision reference (§8.8)."""

    skill_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        require_opaque_id(self.skill_id, label="skill_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)

    def as_tuple(self) -> tuple[str, int, int, str]:
        return (self.skill_id, self.revision_epoch, self.revision, self.digest)

    def sort_key(self) -> tuple[str, int, int, str]:
        return self.as_tuple()

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "skill_id": self.skill_id,
            "revision_epoch": self.revision_epoch,
            "revision": self.revision,
            "digest": self.digest,
        }


@dataclass(frozen=True)
class SkillResource:
    """One named resource file inside a skill closure."""

    name: str
    content: bytes
    executable: bool = False
    command_reference: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name or "/" in self.name or "\\" in self.name:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource name")
        if not isinstance(self.content, bytes):
            raise BrainError(ErrorCode.INVALID_INPUT, "resource content must be bytes")

    @property
    def digest(self) -> str:
        return digest_bytes(self.content)

    def to_resource_digest(self) -> ResourceDigest:
        return ResourceDigest(name=self.name, digest=self.digest)


def compute_skill_closure_digests(resources: Sequence[SkillResource]) -> tuple[ResourceDigest, ...]:
    ordered, _ = canonicalize_resource_digests([r.to_resource_digest() for r in resources])
    return ordered


def compute_skill_version_digest(skill_id: str, resources: Sequence[SkillResource]) -> str:
    closure = compute_skill_closure_digests(resources)
    return canonical_digest(
        "skill_version",
        {
            "skill_id": require_opaque_id(skill_id, label="skill_id"),
            "resources": [item.to_dict() for item in closure],
        },
    )


def skill_ref_digest(ref: SkillRef) -> str:
    return canonical_digest("skill_ref", ref.to_dict())


@dataclass(frozen=True)
class EvidenceRecord:
    """Private repo-scoped evidence item that must never cross repo ACLs on skill promotion."""

    evidence_id: str
    owner_id: str
    repo_id: str
    kind: str
    content: bytes
    digest: str

    def to_lineage_ref(self) -> LineageRef:
        return LineageRef(
            owner_id=self.owner_id,
            repo_id=self.repo_id,
            source=ObjectRef(kind=self.kind, id=self.evidence_id, revision=1, digest=self.digest),
        )


@dataclass(frozen=True)
class SkillVersionRecord:
    ref: SkillRef
    owner_id: str
    source_repo_id: str
    group_id: str
    variant_id: str
    scope: SkillScope
    status: SkillStatus
    resources: tuple[SkillResource, ...]
    lineage: LineageSet
    evidence_ids: tuple[str, ...] = ()
    parent_refs: tuple[SkillRef, ...] = ()
    reuse_read_ack_count: int = 0
    source_label: str = "agent_reported"

    @property
    def promoted(self) -> bool:
        return self.scope in (SkillScope.OWNER, SkillScope.PUBLIC)

    def closure_digests(self) -> tuple[ResourceDigest, ...]:
        return compute_skill_closure_digests(self.resources)


@dataclass(frozen=True)
class SkillPinRecord:
    owner_id: str
    repo_id: str
    group_id: str
    pinned_ref: SkillRef


@dataclass(frozen=True)
class CanonicalPromotionItem:
    skill_ref: SkillRef
    group_id: str
    variant_id: str
    closure_resource_digests: tuple[ResourceDigest, ...]
    expected_owner_head_ref: SkillRef | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "skill_ref": self.skill_ref.to_dict(),
            "group_id": self.group_id,
            "variant_id": self.variant_id,
            "closure_resource_digests": [item.to_dict() for item in self.closure_resource_digests],
            "expected_owner_head_ref": (
                None if self.expected_owner_head_ref is None else self.expected_owner_head_ref.to_dict()
            ),
        }


@dataclass(frozen=True)
class CanonicalPromotionManifest:
    schema_version: int
    store_id: str
    owner_id: str
    source_repo_id: str
    target_scope: SkillScope
    items: tuple[CanonicalPromotionItem, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "schema_version": self.schema_version,
            "store_id": self.store_id,
            "owner_id": self.owner_id,
            "source_repo_id": self.source_repo_id,
            "target_scope": self.target_scope.value,
            "items": [item.to_dict() for item in self.items],
        }

    def manifest_digest(self) -> str:
        return canonical_digest("skill_promote_batch", self.to_dict())


def build_batch_promotion_manifest(
    *,
    store_id: str,
    owner_id: str,
    source_repo_id: str,
    records: Sequence[SkillVersionRecord],
    expected_owner_heads: Mapping[tuple[str, str], SkillRef | None] | None = None,
    schema_version: int = PROMOTION_MANIFEST_SCHEMA_VERSION,
    target_scope: SkillScope = SkillScope.OWNER,
) -> CanonicalPromotionManifest:
    heads = expected_owner_heads or {}
    items = tuple(
        sorted(
            (
                CanonicalPromotionItem(
                    skill_ref=rec.ref,
                    group_id=rec.group_id,
                    variant_id=rec.variant_id,
                    closure_resource_digests=rec.closure_digests(),
                    expected_owner_head_ref=heads.get((rec.group_id, rec.variant_id)),
                )
                for rec in records
            ),
            key=lambda item: item.skill_ref.sort_key(),
        )
    )
    return CanonicalPromotionManifest(
        schema_version=schema_version,
        store_id=store_id,
        owner_id=owner_id,
        source_repo_id=source_repo_id,
        target_scope=target_scope,
        items=items,
    )


def build_promotion_approval_message(
    manifest: CanonicalPromotionManifest,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_resources: Sequence[RiskResource] = (RiskResource("c6"),),
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    digest = manifest.manifest_digest()
    flattened: list[ResourceDigest] = [ResourceDigest("manifest", digest)]
    for idx, item in enumerate(manifest.items):
        flattened.append(ResourceDigest(f"item:{idx}:skill_ref", skill_ref_digest(item.skill_ref)))
        for res in item.closure_resource_digests:
            flattened.append(ResourceDigest(f"item:{idx}:res:{res.name}", res.digest))
    risk = classify_proposal_risk(risk_resources)
    return ApprovalMessage(
        store_id=manifest.store_id,
        owner_id=manifest.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(flattened, key=lambda d: d.name)),
        target_files=(),
        risk_level=risk,
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


def enroll_ed25519_signer(owner_id: str, *, label: str = "sp4-4@fixture") -> tuple[SignerEnrollment, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    raw = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(raw)) + raw
    pub_line = "ssh-ed25519 " + base64.b64encode(blob).decode("ascii") + f" {label}"
    return SignerEnrollment(owner_id=owner_id, channel=ApprovalChannel.SSH_KEY, public_key=pub_line), priv


def sign_approval_message(message: ApprovalMessage, private_key: Ed25519PrivateKey) -> bytes:
    return private_key.sign(message.canonical_bytes())


def _expected_signer_key_digest(signer: SignerRecord) -> str | None:
    if signer.channel is ApprovalChannel.PASSKEY_UV:
        return None
    try:
        key_type, blob = parse_ssh_public_key(signer.public_key)
    except BrainError:
        return None
    is_sk = key_type.startswith("sk-")
    if is_sk != (signer.channel in (ApprovalChannel.SSH_SK, ApprovalChannel.SSH_SK_VERIFIED)):
        return None
    cred = signer.credential_id or ""
    return "sha256:" + hashlib.sha256(f"{key_type} {blob}\n{cred}".encode()).hexdigest()


def verify_enrolled_signer_signature(
    signer: SignerRecord, message: ApprovalMessage, signature: bytes
) -> bool:
    """Verify Ed25519 approval signature strictly against SignerRecord.public_key and key_digest."""
    expected_digest = _expected_signer_key_digest(signer)
    if expected_digest is None or signer.key_digest != expected_digest:
        return False
    try:
        key_type, blob = parse_ssh_public_key(signer.public_key)
        if key_type != "ssh-ed25519":
            return False
        wire = base64.b64decode(blob, validate=True)
        if len(wire) < 8:
            return False
        (type_len,) = struct.unpack(">I", wire[:4])
        pos = 4 + type_len
        if pos + 4 > len(wire) or wire[4:pos] != b"ssh-ed25519":
            return False
        (raw_len,) = struct.unpack(">I", wire[pos : pos + 4])
        pos += 4
        if raw_len != 32 or pos + raw_len != len(wire):
            return False
        pub_key = Ed25519PublicKey.from_public_bytes(wire[pos : pos + raw_len])
        pub_key.verify(signature, message.canonical_bytes())
        return True
    except (BrainError, ValueError, struct.error, InvalidSignature):
        return False


def verify_ed25519_signature(private_key: Ed25519PrivateKey, message: ApprovalMessage, signature: bytes) -> bool:
    try:
        private_key.public_key().verify(signature, message.canonical_bytes())
        return True
    except InvalidSignature:
        return False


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


def _has_abs_posix_path(text: str, *, _depth: int = 0) -> bool:
    if _depth > _MAX_WRAPPER_PASSES:
        return True
    return any(_block_has_abs_posix_path(block, _depth=_depth) for block in _iter_inline_blocks(text))


def _scan_text_for_paths_and_idents(
    label: str, text: str, forbidden_identifiers: frozenset[str]
) -> list[str]:
    hits: list[str] = []
    if _ABS_WIN_PATH_RE.search(text) or _UNC_PATH_RE.search(text) or _has_abs_posix_path(text):
        hits.append(f"{label}:absolute_path")
    lowered = text.casefold()
    for ident in sorted(forbidden_identifiers):
        if ident and re.search(rf"(?<![A-Za-z0-9_-]){re.escape(ident.casefold())}(?![A-Za-z0-9_-])", lowered):
            hits.append(f"{label}:forbidden_identifier:{ident}")
    return hits


def check_project_content(
    resources: Sequence[SkillResource],
    *,
    forbidden_identifiers: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Pattern-based project-content and PrivacyFilter check across resource names and bodies (§8.7, §14.2)."""
    hits: list[str] = []
    privacy = PrivacyFilter()
    payload_map: dict[str, JsonValue] = {}
    name_map: dict[str, JsonValue] = {}
    for res in resources:
        hits.extend(_scan_text_for_paths_and_idents(res.name, res.name, forbidden_identifiers))
        name_map[res.name] = res.name
        try:
            text = res.content.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            hits.append(f"{res.name}:invalid_utf8")
            continue
        payload_map[res.name] = text
        hits.extend(_scan_text_for_paths_and_idents(res.name, text, forbidden_identifiers))
    try:
        safe = privacy.apply({"resources": payload_map, "resource_names": name_map}, FilterPolicy())
    except BrainError:
        hits.append("privacy_filter_rejected")
    else:
        if safe.redacted_count > 0 or safe.stripped_keys_count > 0:
            hits.append("privacy_filter_redacted")
    return tuple(hits)


def _lineage_json(lineage: LineageSet) -> list[JsonValue]:
    entries: list[dict[str, JsonValue]] = [
        {
            "owner_id": ref.owner_id,
            "repo_id": ref.repo_id,
            "source": ref.source.to_dict(),
        }
        for ref in lineage
    ]
    ordered = sorted(
        entries,
        key=lambda e: (str(e["owner_id"]), str(e["repo_id"]), str(e["source"])),
    )
    return list(ordered)


@dataclass(frozen=True)
class VariantMergeProposal:
    proposal_id: str
    owner_id: str
    group_id: str
    source_variant_a: SkillRef
    source_variant_b: SkillRef
    new_skill_id: str
    new_variant_id: str
    merged_resources: tuple[SkillResource, ...]
    merged_ref_digest: str
    closure_resource_digests: tuple[ResourceDigest, ...]
    diff_vs_a: str
    diff_vs_b: str
    merged_lineage: LineageSet
    status: Literal["pending_review", "approved", "rejected"] = "pending_review"

    def proposal_digest(self) -> str:
        return canonical_digest(
            "skill_variant_merge",
            {
                "proposal_id": self.proposal_id,
                "owner_id": self.owner_id,
                "group_id": self.group_id,
                "source_variant_a": self.source_variant_a.to_dict(),
                "source_variant_b": self.source_variant_b.to_dict(),
                "new_skill_id": self.new_skill_id,
                "new_variant_id": self.new_variant_id,
                "merged_ref_digest": self.merged_ref_digest,
                "closure_resource_digests": [d.to_dict() for d in self.closure_resource_digests],
                "merged_lineage": _lineage_json(self.merged_lineage),
            },
        )


def build_variant_merge_approval_message(
    store_id: str,
    proposal: VariantMergeProposal,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_resources: Sequence[RiskResource] = (RiskResource("c6"),),
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    digest = proposal.proposal_digest()
    res_digests: list[ResourceDigest] = [
        ResourceDigest("merge_proposal", digest),
        ResourceDigest("source_a_ref", skill_ref_digest(proposal.source_variant_a)),
        ResourceDigest("source_b_ref", skill_ref_digest(proposal.source_variant_b)),
        ResourceDigest("merged_skill", proposal.merged_ref_digest),
    ]
    for res in proposal.closure_resource_digests:
        res_digests.append(ResourceDigest(f"merged:res:{res.name}", res.digest))
    return ApprovalMessage(
        store_id=store_id,
        owner_id=proposal.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(res_digests, key=lambda d: d.name)),
        target_files=(),
        risk_level=classify_proposal_risk(risk_resources),
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


@dataclass(frozen=True)
class SkillUsageEvent:
    event_id: str
    owner_id: str
    repo_id: str
    task_id: str
    group_id: str
    variant_id: str
    skill_ref: SkillRef
    channel: Literal["mcp_delivery", "mcp_explicit", "local_file"]
    has_served_receipt: bool
    has_read_ack: bool
    task_succeeded: bool
    observed_at: datetime
    served_receipt_id: str | None = None
    read_ack_id: str | None = None
    delivery_id: str | None = None
    principal_id: str | None = None


def _require_strict_positive_int(val: object, *, label: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid threshold {label}")
    return val


@dataclass(frozen=True)
class DefaultThresholdConfig:
    """Parameterized §19 threshold config (`pending_§19`, defaults: 5 ReadAcks, 2 repos / 3 tasks)."""

    min_read_acks: int = DEFAULT_MIN_READ_ACKS
    min_distinct_repos: int = DEFAULT_MIN_DISTINCT_REPOS
    min_distinct_tasks_single_repo: int = DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO
    require_non_inferior_success_rate: bool = True

    def __post_init__(self) -> None:
        _require_strict_positive_int(self.min_read_acks, label="min_read_acks")
        _require_strict_positive_int(self.min_distinct_repos, label="min_distinct_repos")
        _require_strict_positive_int(self.min_distinct_tasks_single_repo, label="min_distinct_tasks_single_repo")
        if not isinstance(self.require_non_inferior_success_rate, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid threshold require_non_inferior_success_rate")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "min_read_acks": self.min_read_acks,
            "min_distinct_repos": self.min_distinct_repos,
            "min_distinct_tasks_single_repo": self.min_distinct_tasks_single_repo,
            "require_non_inferior_success_rate": self.require_non_inferior_success_rate,
        }


@dataclass(frozen=True)
class DefaultSwitchProposal:
    """Immutable owner-default switch proposal binding full SkillRefs, closures, and exact counts."""

    proposal_id: str
    owner_id: str
    group_id: str
    current_default_variant: str | None
    current_default_ref: SkillRef | None
    candidate_variant: str
    candidate_ref: SkillRef
    candidate_closure_digests: tuple[ResourceDigest, ...]
    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    candidate_succeeded_count: int
    candidate_total_count: int
    default_succeeded_count: int
    default_total_count: int
    threshold_config: DefaultThresholdConfig

    @property
    def candidate_success_rate(self) -> float:
        return (self.candidate_succeeded_count / self.candidate_total_count) if self.candidate_total_count > 0 else 0.0

    @property
    def default_success_rate(self) -> float:
        return (self.default_succeeded_count / self.default_total_count) if self.default_total_count > 0 else 0.0

    def proposal_digest(self) -> str:
        return canonical_digest(
            "skill_default_switch",
            {
                "proposal_id": self.proposal_id,
                "owner_id": self.owner_id,
                "group_id": self.group_id,
                "current_default_variant": self.current_default_variant,
                "current_default_ref": None if self.current_default_ref is None else self.current_default_ref.to_dict(),
                "candidate_variant": self.candidate_variant,
                "candidate_ref": self.candidate_ref.to_dict(),
                "candidate_closure_digests": [d.to_dict() for d in self.candidate_closure_digests],
                "valid_read_ack_count": self.valid_read_ack_count,
                "distinct_repos": self.distinct_repos,
                "distinct_tasks": self.distinct_tasks,
                "candidate_succeeded_count": self.candidate_succeeded_count,
                "candidate_total_count": self.candidate_total_count,
                "default_succeeded_count": self.default_succeeded_count,
                "default_total_count": self.default_total_count,
                "threshold_config": self.threshold_config.to_dict(),
            },
        )


def build_default_switch_approval_message(
    store_id: str,
    proposal: DefaultSwitchProposal,
    *,
    trust_generation: int,
    nonce: str,
    expires_at: datetime,
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
) -> ApprovalMessage:
    digest = proposal.proposal_digest()
    res_digests: list[ResourceDigest] = [
        ResourceDigest("proposal", digest),
        ResourceDigest("candidate_ref", skill_ref_digest(proposal.candidate_ref)),
    ]
    if proposal.current_default_ref is not None:
        res_digests.append(ResourceDigest("current_default_ref", skill_ref_digest(proposal.current_default_ref)))
    for res in proposal.candidate_closure_digests:
        res_digests.append(ResourceDigest(f"candidate:res:{res.name}", res.digest))
    return ApprovalMessage(
        store_id=store_id,
        owner_id=proposal.owner_id,
        trust_generation=trust_generation,
        action=action,
        subject_id=digest,
        subject_revision=subject_revision,
        resource_digests=tuple(sorted(res_digests, key=lambda d: d.name)),
        target_files=(),
        risk_level=classify_proposal_risk((RiskResource("c6"),)),
        risk_policy_version=risk_policy_version,
        recovery_scope=RecoveryScope.NONE,
        nonce=nonce,
        expires_at=expires_at,
    )


@dataclass(frozen=True)
class DefaultSwitchEvaluation:
    eligible: bool
    reason: str
    valid_read_ack_count: int
    distinct_repos: int
    distinct_tasks: int
    ignored_served_only_count: int
    ignored_local_file_count: int
    ignored_explicit_read_count: int
    proposal: DefaultSwitchProposal | None = None


@dataclass(frozen=True)
class DormantThresholdConfig:
    """Parameterized §19 dormant idle threshold (`pending_§19`, default: 90 days)."""

    idle_days: int = DEFAULT_DORMANT_IDLE_DAYS

    def __post_init__(self) -> None:
        _require_strict_positive_int(self.idle_days, label="idle_days")


@dataclass(frozen=True)
class PreparedSkillCandidate:
    skill_ref: SkillRef
    group_id: str
    variant_id: str
    scope: SkillScope
    source_label: str
    promoted: bool
    degraded_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ServedReceiptRecord:
    """Server-issued receipt tied 1-to-1 to a single OK get_artifact load."""

    served_receipt_id: str
    delivery_id: str | None
    principal_id: str
    repo_id: str
    task_id: str | None
    skill_ref: SkillRef
    issued_after_usage_index: int
    served_at: datetime
    read_mode: Literal["delivery", "explicit"] = "delivery"
    issued_scope: SkillScope = SkillScope.OWNER
    issued_status: SkillStatus = SkillStatus.ACTIVE


@dataclass(frozen=True)
class ReadSkillResult:
    status: Literal["ok", "redacted", "no_longer_eligible"]
    skill_ref: SkillRef
    scope: SkillScope | None = None
    source_label: str | None = None
    promoted: bool | None = None
    resources: Mapping[str, bytes] = field(default_factory=dict)
    read_mode: Literal["delivery", "explicit"] = "explicit"
    served_receipt_id: str | None = None


@dataclass(frozen=True)
class BatchPromotionResult:
    manifest_digest: str
    promoted_refs: tuple[SkillRef, ...]
    owner_heads: Mapping[tuple[str, str], SkillRef]


@dataclass(frozen=True)
class SkillStateRow:
    ref: SkillRef
    owner_id: str
    source_repo_id: str
    group_id: str
    variant_id: str
    scope: SkillScope
    status: SkillStatus
    resources: tuple[SkillResource, ...]
    closure_digests: tuple[ResourceDigest, ...]
    lineage: LineageSet
    parent_refs: tuple[SkillRef, ...]
    evidence_ids: tuple[str, ...]
    reuse_read_ack_count: int
    source_label: str
    promoted: bool


@dataclass(frozen=True)
class PromotionStateSnapshot:
    skills: Mapping[SkillRef, SkillStateRow]
    project_heads: Mapping[tuple[str, str, str, str], SkillRef]
    owner_heads: Mapping[tuple[str, str, str], SkillRef]
    owner_defaults: Mapping[tuple[str, str], str]
    repo_pins: Mapping[tuple[str, str, str], SkillRef]
    variant_activity: Mapping[tuple[str, str, str], datetime]
    issued_nonces: Mapping[str, tuple[IssuedNonce, datetime]]
    consumed_nonces: frozenset[str]
    evidences: Mapping[str, EvidenceRecord]
    revoked_evidence_ids: frozenset[str]
    evidence_acl: Mapping[tuple[str, str], Literal["allowed", "not_found", "quarantined"]]
    quarantined_digests: frozenset[str]
    revoked_skill_refs: frozenset[SkillRef]
    revoked_skill_digests: frozenset[str]
    merge_proposals: Mapping[str, VariantMergeProposal]
    usage_events: tuple[SkillUsageEvent, ...]
    deliveries: Mapping[str, tuple[str, str, str, tuple[SkillRef, ...]]]
    issued_served_receipts: Mapping[str, ServedReceiptRecord]
    dormancy_refreshed_receipts: frozenset[str]
    repo_policies: Mapping[str, RepoPolicy]
    grants: frozenset[tuple[str, str]]
    registered_principals: Mapping[str, Principal]
    checkout_ids: frozenset[str]
    signers: Mapping[str, SignerRecord]
    trust_generation: int
    restore_epoch: int
    policy_locked: bool
    default_threshold_config: DefaultThresholdConfig
    consumed_project_ack_receipts: frozenset[str]
    consumed_project_ack_ids: frozenset[str]
    authenticated_usage_indices: frozenset[int]
    admitted_owner_delivery_indices: frozenset[int]
    recorded_usage_event_keys: frozenset[tuple[str, str, str, str]]
    delivery_seq: int
    receipt_seq: int


class PromotionBackendProtocol(Protocol):
    """Reusable contract for both fixture store and future SP3+SP4 production service."""

    def capture_state(self, *, repo_principals: Mapping[str, Principal]) -> PromotionStateSnapshot: ...

    def issue_nonce(
        self,
        *,
        action: ApprovalAction,
        subject_id: str,
        risk_level: RiskLevel,
        now: datetime,
    ) -> IssuedNonce: ...

    def commit_batch_promotion(
        self,
        principal: Principal,
        manifest: CanonicalPromotionManifest,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> BatchPromotionResult: ...

    def prepare_task(
        self, principal: Principal, repo_id: str, *, group_id: str | None = None
    ) -> list[PreparedSkillCandidate]: ...

    def get_artifact(
        self,
        principal: Principal,
        repo_id: str,
        skill_ref: SkillRef | None = None,
        *,
        delivery_id: str | None = None,
        task_id: str | None = None,
    ) -> ReadSkillResult: ...

    def read_evidence(self, principal: Principal, repo_id: str, evidence_id: str) -> EvidenceRecord: ...


def assert_promotion_state_unchanged(
    before: PromotionStateSnapshot, after: PromotionStateSnapshot
) -> None:
    assert after.skills == before.skills, "skills table changed unexpectedly"
    assert after.project_heads == before.project_heads, "project_heads changed unexpectedly"
    assert after.owner_heads == before.owner_heads, "owner_heads changed unexpectedly"
    assert after.owner_defaults == before.owner_defaults, "owner_defaults changed unexpectedly"
    assert after.repo_pins == before.repo_pins, "repo_pins changed unexpectedly"
    assert after.variant_activity == before.variant_activity, "variant_activity changed unexpectedly"
    assert after.issued_nonces == before.issued_nonces, "issued_nonces changed unexpectedly"
    assert after.consumed_nonces == before.consumed_nonces, "consumed_nonces changed unexpectedly"
    assert after.quarantined_digests == before.quarantined_digests, "quarantined_digests changed unexpectedly"
    assert after.revoked_skill_refs == before.revoked_skill_refs, "revoked_skill_refs changed unexpectedly"
    assert after.revoked_skill_digests == before.revoked_skill_digests, "revoked_skill_digests changed unexpectedly"
    assert after.evidences == before.evidences, "evidences changed unexpectedly"
    assert after.revoked_evidence_ids == before.revoked_evidence_ids, "revoked_evidence_ids changed unexpectedly"
    assert after.evidence_acl == before.evidence_acl, "evidence_acl changed unexpectedly"
    assert after.merge_proposals == before.merge_proposals, "merge_proposals changed unexpectedly"
    assert after.usage_events == before.usage_events, "usage_events changed unexpectedly"
    assert after.deliveries == before.deliveries, "deliveries changed unexpectedly"
    assert after.issued_served_receipts == before.issued_served_receipts, "issued_served_receipts changed unexpectedly"
    assert after.dormancy_refreshed_receipts == before.dormancy_refreshed_receipts, (
        "dormancy_refreshed_receipts changed unexpectedly"
    )
    assert after.repo_policies == before.repo_policies, "repo_policies changed unexpectedly"
    assert after.grants == before.grants, "grants changed unexpectedly"
    assert after.registered_principals == before.registered_principals, "registered_principals changed unexpectedly"
    assert after.checkout_ids == before.checkout_ids, "checkout_ids changed unexpectedly"
    assert after.signers == before.signers, "signers changed unexpectedly"
    assert after.trust_generation == before.trust_generation, "trust_generation changed unexpectedly"
    assert after.restore_epoch == before.restore_epoch, "restore_epoch changed unexpectedly"
    assert after.policy_locked == before.policy_locked, "policy_locked changed unexpectedly"
    assert after.default_threshold_config == before.default_threshold_config, (
        "default_threshold_config changed unexpectedly"
    )
    assert after.consumed_project_ack_receipts == before.consumed_project_ack_receipts, (
        "consumed_project_ack_receipts changed unexpectedly"
    )
    assert after.consumed_project_ack_ids == before.consumed_project_ack_ids, (
        "consumed_project_ack_ids changed unexpectedly"
    )
    assert after.authenticated_usage_indices == before.authenticated_usage_indices, (
        "authenticated_usage_indices changed unexpectedly"
    )
    assert after.admitted_owner_delivery_indices == before.admitted_owner_delivery_indices, (
        "admitted_owner_delivery_indices changed unexpectedly"
    )
    assert after.recorded_usage_event_keys == before.recorded_usage_event_keys, (
        "recorded_usage_event_keys changed unexpectedly"
    )
    assert after.delivery_seq == before.delivery_seq, "delivery_seq changed unexpectedly"
    assert after.receipt_seq == before.receipt_seq, "receipt_seq changed unexpectedly"


def assert_batch_promotion_transition(
    before: PromotionStateSnapshot,
    after: PromotionStateSnapshot,
    *,
    promoted_refs: Sequence[SkillRef],
    owner_id: str,
    source_repo_id: str,
    reader_repo_id: str,
    expected_unchanged_pins: Mapping[tuple[str, str, str], SkillRef],
    private_evidence_ids: Sequence[str],
) -> None:
    promoted_set = set(promoted_refs)
    for ref in promoted_refs:
        b_row = before.skills[ref]
        a_row = after.skills[ref]
        assert b_row.scope is SkillScope.PROJECT
        assert b_row.promoted is False
        assert a_row.scope is SkillScope.OWNER
        assert a_row.promoted is True
        assert a_row.ref == b_row.ref
        assert a_row.closure_digests == b_row.closure_digests
        assert a_row.lineage == b_row.lineage
        assert after.owner_heads[(owner_id, a_row.group_id, a_row.variant_id)] == ref

    for ref, b_row in before.skills.items():
        if ref not in promoted_set:
            assert after.skills[ref] == b_row, f"unpromoted skill {ref} was modified"

    for pin_key, expected_ref in expected_unchanged_pins.items():
        assert after.repo_pins[pin_key] == expected_ref, f"pin {pin_key} shifted!"

    for ev_id in private_evidence_ids:
        assert before.evidence_acl[(ev_id, source_repo_id)] == "allowed"
        assert after.evidence_acl[(ev_id, source_repo_id)] == "allowed"
        assert before.evidence_acl[(ev_id, reader_repo_id)] == "not_found"
        assert after.evidence_acl[(ev_id, reader_repo_id)] == "not_found"


@dataclass
class DatasetRefs:
    store_id: str
    owner_id: str
    other_owner_id: str
    repo_x: str
    repo_y: str
    repo_other: str
    principal_x: Principal
    principal_y: Principal
    principal_other: Principal
    operator_cli: Principal
    signer: SignerRecord
    signer_key: Ed25519PrivateKey
    alpha_v1: SkillVersionRecord
    alpha_v2: SkillVersionRecord
    beta_v1: SkillVersionRecord
    gamma_v1: SkillVersionRecord
    ev_alpha_1: EvidenceRecord
    ev_alpha_2: EvidenceRecord
    ev_beta_1: EvidenceRecord
    ev_gamma_1: EvidenceRecord
    pin_x_alpha: SkillPinRecord


def _render_resource_diff(source: SkillVersionRecord, merged: Sequence[SkillResource], label: str) -> str:
    source_map = {r.name: r.content.decode("utf-8", errors="replace").splitlines() for r in source.resources}
    merged_map = {r.name: r.content.decode("utf-8", errors="replace").splitlines() for r in merged}
    chunks: list[str] = []
    for name in sorted(set(source_map) | set(merged_map)):
        diff_lines = difflib.unified_diff(
            source_map.get(name, []),
            merged_map.get(name, []),
            fromfile=f"{label}/{name}",
            tofile=f"merged/{name}",
            lineterm="",
        )
        chunks.extend(diff_lines)
    return "\n".join(chunks)


class FixturePromotionStore:
    """In-memory atomic batch promotion and variant store for SP4-4 oracle tests (``fixture``)."""

    scope_label: Literal["fixture"] = SP4_PROMOTION_SCOPE

    def __init__(
        self,
        *,
        store_id: str,
        owner_id: str,
        trust_generation: int = 1,
        restore_epoch: int = 1,
        now: datetime | None = None,
        default_threshold_config: DefaultThresholdConfig | None = None,
    ) -> None:
        self.store_id = store_id
        self.owner_id = owner_id
        self.trust_generation = trust_generation
        self.restore_epoch = restore_epoch
        self.policy_locked = False
        self.now = now or datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
        self.default_threshold_config = default_threshold_config or DefaultThresholdConfig()
        self.repo_policies: dict[str, RepoPolicy] = {}
        self.grants: set[tuple[str, str]] = set()
        self.registered_principals: dict[str, Principal] = {}
        self.checkout_ids: set[str] = set()
        self.signers: dict[str, SignerRecord] = {}
        self.issued_nonces: dict[str, tuple[IssuedNonce, datetime]] = {}
        self.consumed_nonces: set[str] = set()
        self.quarantined_digests: set[str] = set()
        self.revoked_skill_refs: set[SkillRef] = set()
        self.revoked_skill_digests: set[str] = set()
        self.revoked_evidence_ids: set[str] = set()
        self.skills: dict[SkillRef, SkillVersionRecord] = {}
        self.project_heads: dict[tuple[str, str, str, str], SkillRef] = {}
        self.owner_heads: dict[tuple[str, str, str], SkillRef] = {}
        self.owner_defaults: dict[tuple[str, str], str] = {}
        self.repo_pins: dict[tuple[str, str, str], SkillRef] = {}
        self.evidences: dict[str, EvidenceRecord] = {}
        self.merge_proposals: dict[str, VariantMergeProposal] = {}
        self.usage_events: list[SkillUsageEvent] = []
        self.deliveries: dict[str, tuple[str, str, str, tuple[SkillRef, ...]]] = {}
        self.issued_served_receipts: dict[str, ServedReceiptRecord] = {}
        self.dormancy_refreshed_receipts: set[str] = set()
        self.consumed_project_ack_receipts: set[str] = set()
        self.consumed_project_ack_ids: set[str] = set()
        self.authenticated_usage_indices: set[int] = set()
        self.admitted_owner_delivery_indices: set[int] = set()
        self.recorded_usage_event_keys: set[tuple[str, str, str, str]] = set()
        self.variant_activity: dict[tuple[str, str, str], datetime] = {}
        self._delivery_seq = 0
        self._receipt_seq = 0

    def set_default_threshold_config(self, config: DefaultThresholdConfig) -> None:
        self.default_threshold_config = config

    def register_repo(
        self,
        policy: RepoPolicy,
        *,
        principals: Sequence[Principal] = (),
        checkout_ids: Sequence[str] = (),
    ) -> None:
        validated_checkouts = [require_opaque_id(cid, label="checkout_id") for cid in checkout_ids]
        next_grants = {
            (pid, rid)
            for pid, rid in self.grants
            if rid != policy.repo_id
            or (
                (reg := self.registered_principals.get(pid)) is not None
                and reg.owner_id == policy.owner_id
            )
        }
        next_principals = dict(self.registered_principals)
        for p in principals:
            if p.owner_id == policy.owner_id:
                next_grants.add((p.principal_id, policy.repo_id))
                next_principals[p.principal_id] = p
        self.repo_policies[policy.repo_id] = policy
        self.grants = next_grants
        self.registered_principals = next_principals
        self.checkout_ids.update(validated_checkouts)

    def add_signer(
        self,
        enrollment: SignerEnrollment,
        key: Ed25519PrivateKey | None = None,
        *,
        signer_id: str = "signer-1",
    ) -> SignerRecord:
        _ = key
        rec = SignerRecord(
            signer_id=signer_id,
            owner_id=enrollment.owner_id,
            channel=enrollment.channel,
            key_digest=enrollment.key_digest,
            tofu=True,
            revoked=False,
            public_key=enrollment.public_key,
            credential_id=enrollment.credential_id,
        )
        self.signers[signer_id] = rec
        return rec

    def revoke_signer(self, signer_id: str) -> None:
        self.signers[signer_id] = replace(self.signers[signer_id], revoked=True)

    def bump_trust_generation(self) -> None:
        self.trust_generation += 1

    def issue_nonce(
        self,
        *,
        action: ApprovalAction,
        subject_id: str,
        risk_level: RiskLevel,
        now: datetime,
        ttl: timedelta = APPROVAL_TTL,
    ) -> IssuedNonce:
        if now.tzinfo is None or now.utcoffset() is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "aware UTC datetime required")
        nonce = secrets.token_urlsafe(24)
        issued = IssuedNonce(
            nonce=nonce,
            action=action,
            subject_id=subject_id,
            risk_level=effective_risk(action, risk_level),
            trust_generation=self.trust_generation,
            expires_at=now + ttl,
        )
        self.issued_nonces[nonce] = (issued, now)
        return issued

    def add_evidence(self, ev: EvidenceRecord) -> None:
        self.evidences[ev.evidence_id] = ev

    def add_skill(
        self, rec: SkillVersionRecord, *, set_project_head: bool = True, set_owner_head: bool = False
    ) -> None:
        self.skills[rec.ref] = rec
        if set_project_head and rec.scope is SkillScope.PROJECT and rec.status is SkillStatus.ACTIVE:
            self.project_heads[(rec.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)] = rec.ref
        if set_owner_head and rec.scope is SkillScope.OWNER and rec.status is SkillStatus.ACTIVE:
            self.owner_heads[(rec.owner_id, rec.group_id, rec.variant_id)] = rec.ref
            self.variant_activity[(rec.owner_id, rec.group_id, rec.variant_id)] = self.now

    def set_pin(self, pin: SkillPinRecord) -> None:
        self.repo_pins[(pin.owner_id, pin.repo_id, pin.group_id)] = pin.pinned_ref

    def set_owner_default(self, owner_id: str, group_id: str, variant_id: str) -> None:
        self.owner_defaults[(owner_id, group_id)] = variant_id

    def quarantine_digest(self, digest: str) -> None:
        self.quarantined_digests.add(require_sha256_digest(digest))

    def revoke_skill(self, skill_ref: SkillRef) -> None:
        self.revoked_skill_refs.add(skill_ref)
        self.revoked_skill_digests.add(require_sha256_digest(skill_ref.digest))

    def _authorize_repo(self, principal: Principal, repo_id: str) -> RepoPolicy:
        rp = self.repo_policies.get(repo_id)
        if rp is None or rp.owner_id != principal.owner_id or (principal.principal_id, repo_id) not in self.grants:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        return rp

    def _require_operator(self, principal: Principal, owner_id: str) -> None:
        if principal.owner_id != owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if principal.harness_id != CLI_HARNESS_ID:
            raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")

    def _is_revoked(self, rec: SkillVersionRecord) -> bool:
        return rec.ref in self.revoked_skill_refs or rec.ref.digest in self.revoked_skill_digests

    def _is_quarantined(self, rec: SkillVersionRecord) -> bool:
        return rec.ref.digest in self.quarantined_digests or any(
            res.digest in self.quarantined_digests for res in rec.resources
        )

    def _is_quarantined_or_revoked(self, rec: SkillVersionRecord) -> bool:
        return self._is_revoked(rec) or self._is_quarantined(rec)

    def _has_restricted_lineage(self, rec: SkillVersionRecord) -> bool:
        for lin in rec.lineage:
            if lin.source.digest in self.quarantined_digests:
                return True
            if lin.source.kind == "evidence":
                ev = self.evidences.get(lin.source.id)
                if (
                    ev is None
                    or lin.source.id in self.revoked_evidence_ids
                    or ev.owner_id != lin.owner_id
                    or ev.repo_id != lin.repo_id
                    or ev.kind != lin.source.kind
                    or ev.digest != lin.source.digest
                    or ev.digest in self.quarantined_digests
                ):
                    return True
            rp = self.repo_policies.get(lin.repo_id)
            if rp is None or rp.owner_id != lin.owner_id:
                return True
        return False

    def _is_blocked(self, rec: SkillVersionRecord) -> bool:
        return self._is_quarantined_or_revoked(rec) or self._has_restricted_lineage(rec)

    def _is_visible_in_repo(self, rec: SkillVersionRecord, owner_id: str, repo_id: str) -> bool:
        if rec.owner_id != owner_id or rec.status in (SkillStatus.PENDING_APPROVAL, SkillStatus.REJECTED):
            return False
        if rec.scope is SkillScope.OWNER:
            return True
        return rec.scope is SkillScope.PROJECT and rec.source_repo_id == repo_id

    def _forbidden_identifiers(self, owner_id: str) -> frozenset[str]:
        idents = set(self.repo_policies.keys())
        idents.add(self.store_id)
        idents.update(self.checkout_ids)
        idents.update(ev_id for ev_id, ev in self.evidences.items() if ev.owner_id == owner_id)
        for p in self.registered_principals.values():
            if p.owner_id == owner_id:
                idents.add(p.principal_id)
                idents.add(p.machine_id)
        return frozenset(idents)

    def _verify_signed_approval(
        self,
        *,
        owner_id: str,
        approval: ApprovalMessage,
        expected_subject_id: str,
        expected_action: ApprovalAction,
        expected_resource_digests: tuple[ResourceDigest, ...],
        expected_risk_level: RiskLevel,
        signer_id: str,
        signature: bytes,
        now: datetime,
        expected_subject_revision: int = 1,
    ) -> None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "aware UTC datetime required")
        if approval.store_id != self.store_id or approval.owner_id != owner_id:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_store_or_owner_mismatch")
        if approval.risk_policy_version != RISK_POLICY_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "risk_policy_version_mismatch")
        if approval.subject_revision != expected_subject_revision:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "subject_revision_mismatch")
        if approval.trust_generation != self.trust_generation:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "trust_generation_mismatch")
        if approval.action is not expected_action:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_action_mismatch")
        if approval.subject_id != expected_subject_id:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_subject_mismatch")
        if approval.target_files != () or approval.recovery_scope is not RecoveryScope.NONE:
            raise BrainError(ErrorCode.INVALID_INPUT, "approval_targets_or_recovery_invalid")
        if (
            sorted(approval.resource_digests, key=lambda d: d.name)
            != sorted(expected_resource_digests, key=lambda d: d.name)
            or approval.risk_level is not expected_risk_level
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_resource_closure_or_risk_mismatch")
        if approval.nonce in self.consumed_nonces:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_already_consumed")
        issued_entry = self.issued_nonces.get(approval.nonce)
        if issued_entry is None:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unissued_nonce")
        issued, issued_at = issued_entry
        if (
            issued.action is not expected_action
            or issued.subject_id != expected_subject_id
            or issued.risk_level is not expected_risk_level
            or issued.trust_generation != self.trust_generation
            or canonical_utc(approval.expires_at) != canonical_utc(issued.expires_at)
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "nonce_binding_mismatch")
        if now < issued_at:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_not_yet_valid")
        if now >= approval.expires_at:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_expired")
        signer = self.signers.get(signer_id)
        if signer is None:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "unknown_signer")
        if signer.revoked:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "signer_revoked")
        if signer.owner_id != owner_id:
            raise BrainError(ErrorCode.UNAUTHENTICATED, "signer_unauthorized")
        allowed_channels = required_channels(expected_action, approval.risk_level, terminal_eligible=False)
        if signer.channel not in allowed_channels or not verify_enrolled_signer_signature(
            signer, approval, signature
        ):
            raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature")

    def capture_state(self, *, repo_principals: Mapping[str, Principal]) -> PromotionStateSnapshot:
        skills_view = {
            ref: SkillStateRow(
                ref=rec.ref,
                owner_id=rec.owner_id,
                source_repo_id=rec.source_repo_id,
                group_id=rec.group_id,
                variant_id=rec.variant_id,
                scope=rec.scope,
                status=rec.status,
                resources=rec.resources,
                closure_digests=rec.closure_digests(),
                lineage=rec.lineage,
                parent_refs=rec.parent_refs,
                evidence_ids=rec.evidence_ids,
                reuse_read_ack_count=rec.reuse_read_ack_count,
                source_label=rec.source_label,
                promoted=rec.promoted,
            )
            for ref, rec in self.skills.items()
        }
        ev_acl: dict[tuple[str, str], Literal["allowed", "not_found", "quarantined"]] = {}
        for ev_id in self.evidences:
            for rid, principal in repo_principals.items():
                try:
                    self.read_evidence(principal, rid, ev_id)
                except BrainError as err:
                    if err.code is ErrorCode.QUARANTINED:
                        ev_acl[(ev_id, rid)] = "quarantined"
                    elif err.code is ErrorCode.NOT_FOUND:
                        ev_acl[(ev_id, rid)] = "not_found"
                    else:
                        raise
                else:
                    ev_acl[(ev_id, rid)] = "allowed"
        return PromotionStateSnapshot(
            skills=skills_view,
            project_heads=dict(self.project_heads),
            owner_heads=dict(self.owner_heads),
            owner_defaults=dict(self.owner_defaults),
            repo_pins=dict(self.repo_pins),
            variant_activity=dict(self.variant_activity),
            issued_nonces=dict(self.issued_nonces),
            consumed_nonces=frozenset(self.consumed_nonces),
            evidences=dict(self.evidences),
            revoked_evidence_ids=frozenset(self.revoked_evidence_ids),
            evidence_acl=ev_acl,
            quarantined_digests=frozenset(self.quarantined_digests),
            revoked_skill_refs=frozenset(self.revoked_skill_refs),
            revoked_skill_digests=frozenset(self.revoked_skill_digests),
            merge_proposals=dict(self.merge_proposals),
            usage_events=tuple(self.usage_events),
            deliveries=dict(self.deliveries),
            issued_served_receipts=dict(self.issued_served_receipts),
            dormancy_refreshed_receipts=frozenset(self.dormancy_refreshed_receipts),
            repo_policies=dict(self.repo_policies),
            grants=frozenset(self.grants),
            registered_principals=dict(self.registered_principals),
            checkout_ids=frozenset(self.checkout_ids),
            signers=dict(self.signers),
            trust_generation=self.trust_generation,
            restore_epoch=self.restore_epoch,
            policy_locked=self.policy_locked,
            default_threshold_config=self.default_threshold_config,
            consumed_project_ack_receipts=frozenset(self.consumed_project_ack_receipts),
            consumed_project_ack_ids=frozenset(self.consumed_project_ack_ids),
            authenticated_usage_indices=frozenset(self.authenticated_usage_indices),
            admitted_owner_delivery_indices=frozenset(self.admitted_owner_delivery_indices),
            recorded_usage_event_keys=frozenset(self.recorded_usage_event_keys),
            delivery_seq=self._delivery_seq,
            receipt_seq=self._receipt_seq,
        )

    def promotion_queue(self, owner_id: str, source_repo_id: str) -> list[SkillVersionRecord]:
        candidates = [
            self.skills[ref]
            for (o, r, _g, _v), ref in self.project_heads.items()
            if o == owner_id and r == source_repo_id and ref in self.skills
        ]
        eligible = [
            rec
            for rec in candidates
            if rec.scope is SkillScope.PROJECT
            and rec.status is SkillStatus.ACTIVE
            and not self._is_blocked(rec)
        ]
        return sorted(
            eligible,
            key=lambda rec: (-rec.reuse_read_ack_count, rec.ref.skill_id, rec.ref.revision_epoch, rec.ref.revision),
        )

    def _candidate_for_group(
        self, owner_id: str, repo_id: str, group_id: str, *, include_dormant_pinned: bool
    ) -> PreparedSkillCandidate | None:
        pinned_ref = self.repo_pins.get((owner_id, repo_id, group_id))
        if pinned_ref is not None:
            rec = self.skills.get(pinned_ref)
            if (
                rec is None
                or not self._is_visible_in_repo(rec, owner_id, repo_id)
                or self._is_blocked(rec)
            ):
                return None
            if rec.status is SkillStatus.DORMANT:
                if not include_dormant_pinned:
                    return None
                return PreparedSkillCandidate(
                    skill_ref=rec.ref,
                    group_id=rec.group_id,
                    variant_id=rec.variant_id,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    degraded_codes=("pinned_variant_dormant",),
                )
            return PreparedSkillCandidate(
                skill_ref=rec.ref,
                group_id=rec.group_id,
                variant_id=rec.variant_id,
                scope=rec.scope,
                source_label=rec.source_label,
                promoted=rec.promoted,
            )

        proj_candidates = [
            self.skills[ref]
            for (o, r, g, _v), ref in sorted(self.project_heads.items())
            if o == owner_id and r == repo_id and g == group_id and ref in self.skills
        ]
        for rec in proj_candidates:
            if (
                rec.scope is SkillScope.PROJECT
                and rec.status is SkillStatus.ACTIVE
                and not self._is_blocked(rec)
            ):
                return PreparedSkillCandidate(
                    skill_ref=rec.ref,
                    group_id=rec.group_id,
                    variant_id=rec.variant_id,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                )

        default_var = self.owner_defaults.get((owner_id, group_id))
        if default_var is not None:
            head_ref = self.owner_heads.get((owner_id, group_id, default_var))
            if head_ref is not None:
                rec = self.skills.get(head_ref)
                if (
                    rec is not None
                    and rec.scope is SkillScope.OWNER
                    and rec.status is SkillStatus.ACTIVE
                    and not self._is_blocked(rec)
                ):
                    return PreparedSkillCandidate(
                        skill_ref=rec.ref,
                        group_id=rec.group_id,
                        variant_id=rec.variant_id,
                        scope=rec.scope,
                        source_label=rec.source_label,
                        promoted=rec.promoted,
                    )
        return None

    def prepare_task(
        self, principal: Principal, repo_id: str, *, group_id: str | None = None
    ) -> list[PreparedSkillCandidate]:
        self._authorize_repo(principal, repo_id)
        groups = (
            [group_id]
            if group_id is not None
            else sorted({rec.group_id for rec in self.skills.values() if rec.owner_id == principal.owner_id})
        )
        out: list[PreparedSkillCandidate] = []
        for grp in groups:
            cand = self._candidate_for_group(principal.owner_id, repo_id, grp, include_dormant_pinned=True)
            if cand is not None:
                out.append(cand)
        return out

    def create_delivery(
        self, principal: Principal, repo_id: str, task_id: str, skill_refs: Sequence[SkillRef]
    ) -> str:
        self._authorize_repo(principal, repo_id)
        require_opaque_id(task_id, label="task_id")
        if not skill_refs:
            raise BrainError(ErrorCode.INVALID_INPUT, "empty_delivery_refs")
        nominated = {c.skill_ref for c in self.prepare_task(principal, repo_id)}
        for ref in skill_refs:
            rec = self.skills.get(ref)
            if rec is None or not self._is_visible_in_repo(rec, principal.owner_id, repo_id):
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            if ref not in nominated:
                raise BrainError(ErrorCode.INVALID_INPUT, f"skill_ref_not_nominated:{ref.skill_id}")
        self._delivery_seq += 1
        delivery_id = f"dlv-{self._delivery_seq}"
        self.deliveries[delivery_id] = (principal.principal_id, repo_id, task_id, tuple(skill_refs))
        return delivery_id

    def search_knowledge(
        self, principal: Principal, repo_id: str, query: str = ""
    ) -> list[PreparedSkillCandidate]:
        self._authorize_repo(principal, repo_id)
        q = query.casefold()
        out: list[PreparedSkillCandidate] = []
        for rec in sorted(self.skills.values(), key=lambda r: r.ref.sort_key()):
            if not self._is_visible_in_repo(rec, principal.owner_id, repo_id):
                continue
            if rec.status is not SkillStatus.ACTIVE or self._is_blocked(rec):
                continue
            if q:
                text = b"".join(r.content for r in rec.resources).decode("utf-8", errors="replace").casefold()
                if q not in rec.ref.skill_id.casefold() and q not in text:
                    continue
            out.append(
                PreparedSkillCandidate(
                    skill_ref=rec.ref,
                    group_id=rec.group_id,
                    variant_id=rec.variant_id,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                )
            )
        return out

    def get_artifact(
        self,
        principal: Principal,
        repo_id: str,
        skill_ref: SkillRef | None = None,
        *,
        delivery_id: str | None = None,
        task_id: str | None = None,
        now: datetime | None = None,
    ) -> ReadSkillResult:
        served_at = now if now is not None else self.now
        if served_at.tzinfo is None or served_at.utcoffset() is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "aware UTC datetime required")
        self._authorize_repo(principal, repo_id)
        if skill_ref is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "missing_skill_ref")
        rec = self.skills.get(skill_ref)
        if rec is None or not self._is_visible_in_repo(rec, principal.owner_id, repo_id):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        read_mode: Literal["delivery", "explicit"] = "delivery" if delivery_id is not None else "explicit"
        if delivery_id is not None:
            dlv = self.deliveries.get(delivery_id)
            if dlv is None:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            d_principal, d_repo, d_task, nominated = dlv
            if (
                d_principal != principal.principal_id
                or d_repo != repo_id
                or task_id is None
                or d_task != task_id
                or skill_ref not in nominated
            ):
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            if self._is_blocked(rec):
                return ReadSkillResult(
                    status="redacted",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
            cand = self._candidate_for_group(principal.owner_id, repo_id, rec.group_id, include_dormant_pinned=True)
            if cand is None or cand.skill_ref != skill_ref:
                return ReadSkillResult(
                    status="no_longer_eligible",
                    skill_ref=skill_ref,
                    scope=rec.scope,
                    source_label=rec.source_label,
                    promoted=rec.promoted,
                    resources={},
                    read_mode=read_mode,
                )
        if self._is_blocked(rec):
            return ReadSkillResult(
                status="redacted",
                skill_ref=skill_ref,
                scope=rec.scope,
                source_label=rec.source_label,
                promoted=rec.promoted,
                resources={},
                read_mode=read_mode,
            )
        self._receipt_seq += 1
        served_receipt_id = f"rcpt-{self._receipt_seq}"
        self.issued_served_receipts[served_receipt_id] = ServedReceiptRecord(
            served_receipt_id=served_receipt_id,
            delivery_id=delivery_id,
            principal_id=principal.principal_id,
            repo_id=repo_id,
            task_id=task_id,
            skill_ref=skill_ref,
            issued_after_usage_index=len(self.usage_events),
            served_at=served_at,
            read_mode=read_mode,
            issued_scope=rec.scope,
            issued_status=rec.status,
        )
        if (
            read_mode == "delivery"
            and rec.scope is SkillScope.OWNER
            and rec.status is SkillStatus.ACTIVE
        ):
            self.dormancy_refreshed_receipts.add(served_receipt_id)
            key = (rec.owner_id, rec.group_id, rec.variant_id)
            prev = self.variant_activity.get(key)
            if prev is None or served_at > prev:
                self.variant_activity[key] = served_at
        return ReadSkillResult(
            status="ok",
            skill_ref=skill_ref,
            scope=rec.scope,
            source_label=rec.source_label,
            promoted=rec.promoted,
            resources={r.name: r.content for r in rec.resources},
            read_mode=read_mode,
            served_receipt_id=served_receipt_id,
        )

    def read_evidence(self, principal: Principal, repo_id: str, evidence_id: str) -> EvidenceRecord:
        self._authorize_repo(principal, repo_id)
        ev = self.evidences.get(evidence_id)
        if ev is None or ev.owner_id != principal.owner_id or ev.repo_id != repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if evidence_id in self.revoked_evidence_ids or ev.digest in self.quarantined_digests:
            raise BrainError(ErrorCode.QUARANTINED, "quarantined")
        return ev

    def _validate_promotion_item(
        self,
        item: CanonicalPromotionItem,
        manifest: CanonicalPromotionManifest,
        forbidden_idents: frozenset[str],
    ) -> SkillVersionRecord:
        sid = item.skill_ref.skill_id
        rec = self.skills.get(item.skill_ref)
        if rec is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"skill_ref_missing_or_epoch_changed:{sid}")
        if rec.owner_id != manifest.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, f"wrong_owner:{sid}")
        if rec.source_repo_id != manifest.source_repo_id:
            raise BrainError(ErrorCode.INVALID_INPUT, f"source_repo_mismatch:{sid}")
        if rec.scope is not SkillScope.PROJECT:
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid_skill_scope:{sid}")
        if rec.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"skill_not_active:{sid}")
        if rec.group_id != item.group_id or rec.variant_id != item.variant_id:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"group_or_variant_mismatch:{sid}")
        head_key = (rec.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)
        if self.project_heads.get(head_key) != rec.ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"source_head_revision_changed:{sid}")
        if any(r.executable or r.command_reference for r in rec.resources):
            raise BrainError(ErrorCode.INVALID_INPUT, f"unactivated_scripted_resource:{sid}")
        if rec.closure_digests() != item.closure_resource_digests:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"resource_closure_changed:{sid}")
        if compute_skill_version_digest(rec.ref.skill_id, rec.resources) != rec.ref.digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"resource_bytes_modified:{sid}")
        if self._is_revoked(rec):
            raise BrainError(ErrorCode.QUARANTINED, f"skill_revoked:{sid}")
        if self._is_quarantined(rec):
            raise BrainError(ErrorCode.QUARANTINED, f"resource_quarantined:{sid}")
        if self._has_restricted_lineage(rec):
            raise BrainError(ErrorCode.QUARANTINED, f"lineage_restricted:{sid}")
        cur_owner_head = self.owner_heads.get((manifest.owner_id, item.group_id, item.variant_id))
        if cur_owner_head != item.expected_owner_head_ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"owner_head_mismatch:{sid}")
        hits = check_project_content(rec.resources, forbidden_identifiers=forbidden_idents)
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")
        return rec

    def commit_batch_promotion(
        self,
        principal: Principal,
        manifest: CanonicalPromotionManifest,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> BatchPromotionResult:
        self._require_operator(principal, manifest.owner_id)
        if self.policy_locked:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
        if manifest.store_id != self.store_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "manifest_store_id_mismatch")
        if manifest.schema_version != PROMOTION_MANIFEST_SCHEMA_VERSION:
            raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "unsupported_manifest_schema_version")
        if manifest.target_scope is not SkillScope.OWNER:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid_target_scope")
        if not manifest.items:
            raise BrainError(ErrorCode.INVALID_INPUT, "empty_promotion_batch")
        if len({item.skill_ref.skill_id for item in manifest.items}) != len(manifest.items):
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate_skill_id_in_batch")
        if len({(item.group_id, item.variant_id) for item in manifest.items}) != len(manifest.items):
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate_group_variant_in_batch")

        expected_msg = build_promotion_approval_message(
            manifest,
            trust_generation=self.trust_generation,
            nonce=approval.nonce,
            expires_at=approval.expires_at,
        )
        self._verify_signed_approval(
            owner_id=manifest.owner_id,
            approval=approval,
            expected_subject_id=manifest.manifest_digest(),
            expected_action=ApprovalAction.SKILL_PROMOTE,
            expected_resource_digests=expected_msg.resource_digests,
            expected_risk_level=expected_msg.risk_level,
            signer_id=signer_id,
            signature=signature,
            now=now,
        )

        rp = self.repo_policies.get(manifest.source_repo_id)
        if rp is None or rp.owner_id != manifest.owner_id or not rp.manual_submission_enabled:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "repo_policy_disabled")

        forbidden_idents = self._forbidden_identifiers(manifest.owner_id)
        validated: list[SkillVersionRecord] = [
            self._validate_promotion_item(item, manifest, forbidden_idents) for item in manifest.items
        ]

        # Atomic commit: all validations passed, now apply all mutations together.
        self.consumed_nonces.add(approval.nonce)
        promoted_refs: list[SkillRef] = []
        updated_heads: dict[tuple[str, str], SkillRef] = {}
        for rec in validated:
            promoted_rec = replace(rec, scope=SkillScope.OWNER)
            self.skills[rec.ref] = promoted_rec
            head_key = (manifest.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id)
            if self.project_heads.get(head_key) == rec.ref:
                del self.project_heads[head_key]
            self.owner_heads[(manifest.owner_id, rec.group_id, rec.variant_id)] = rec.ref
            self.variant_activity[(manifest.owner_id, rec.group_id, rec.variant_id)] = now
            if (manifest.owner_id, rec.group_id) not in self.owner_defaults:
                self.owner_defaults[(manifest.owner_id, rec.group_id)] = rec.variant_id
            promoted_refs.append(rec.ref)
            updated_heads[(rec.group_id, rec.variant_id)] = rec.ref

        return BatchPromotionResult(
            manifest_digest=manifest.manifest_digest(),
            promoted_refs=tuple(promoted_refs),
            owner_heads=updated_heads,
        )

    def _ensure_merge_target_unused(self, owner_id: str, group_id: str, new_variant_id: str, new_skill_id: str) -> None:
        if self.owner_defaults.get((owner_id, group_id)) == new_variant_id:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
        if any(o == owner_id and g == group_id and v == new_variant_id for (o, g, v) in self.owner_heads):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
        if any(o == owner_id and g == group_id and v == new_variant_id for (o, _r, g, v) in self.project_heads):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
        if any(
            rec.owner_id == owner_id and rec.group_id == group_id and rec.variant_id == new_variant_id
            for rec in self.skills.values()
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
        if any(rec.ref.skill_id == new_skill_id for rec in self.skills.values()):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_skill_id_already_exists")

    def _validate_merge_sources(
        self,
        owner_id: str,
        group_id: str,
        ref_a: SkillRef,
        ref_b: SkillRef,
        *,
        missing_as_not_found: bool,
    ) -> tuple[SkillVersionRecord, SkillVersionRecord]:
        var_a = self.skills.get(ref_a)
        var_b = self.skills.get(ref_b)
        if (
            var_a is None
            or var_b is None
            or var_a.owner_id != owner_id
            or var_b.owner_id != owner_id
            or var_a.group_id != group_id
            or var_b.group_id != group_id
        ):
            if missing_as_not_found:
                raise BrainError(ErrorCode.NOT_FOUND, "merge source variant not found")
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner")
        if (
            var_a.scope is not SkillScope.OWNER
            or var_b.scope is not SkillScope.OWNER
            or var_a.status is not SkillStatus.ACTIVE
            or var_b.status is not SkillStatus.ACTIVE
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner")
        if (
            self.owner_heads.get((owner_id, group_id, var_a.variant_id)) != var_a.ref
            or self.owner_heads.get((owner_id, group_id, var_b.variant_id)) != var_b.ref
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_head_changed")
        if (
            self._is_quarantined_or_revoked(var_a)
            or self._is_quarantined_or_revoked(var_b)
            or self._has_restricted_lineage(var_a)
            or self._has_restricted_lineage(var_b)
        ):
            raise BrainError(ErrorCode.QUARANTINED, "merge_source_quarantined_or_restricted")
        return var_a, var_b

    def propose_variant_merge(
        self,
        principal: Principal,
        *,
        proposal_id: str,
        owner_id: str,
        group_id: str,
        variant_a_ref: SkillRef,
        variant_b_ref: SkillRef,
        new_skill_id: str,
        new_variant_id: str,
        merged_resources: Sequence[SkillResource],
    ) -> VariantMergeProposal:
        self._require_operator(principal, owner_id)
        var_a, var_b = self._validate_merge_sources(
            owner_id, group_id, variant_a_ref, variant_b_ref, missing_as_not_found=True
        )
        if var_a.variant_id == var_b.variant_id:
            raise BrainError(ErrorCode.INVALID_INPUT, "merge requires distinct variants")
        req_skill_id = require_opaque_id(new_skill_id, label="new_skill_id")
        req_variant_id = require_opaque_id(new_variant_id, label="new_variant_id")
        self._ensure_merge_target_unused(owner_id, group_id, req_variant_id, req_skill_id)
        if not merged_resources:
            raise BrainError(ErrorCode.INVALID_INPUT, "empty merged resources")
        if any(r.executable or r.command_reference for r in merged_resources):
            raise BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")
        hits = check_project_content(merged_resources, forbidden_identifiers=self._forbidden_identifiers(owner_id))
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")

        merged_tuple = tuple(merged_resources)
        merged_ref_digest = compute_skill_version_digest(req_skill_id, merged_tuple)
        self._check_merged_output_quarantined(merged_ref_digest, merged_tuple)
        proposal = VariantMergeProposal(
            proposal_id=proposal_id,
            owner_id=owner_id,
            group_id=group_id,
            source_variant_a=variant_a_ref,
            source_variant_b=variant_b_ref,
            new_skill_id=req_skill_id,
            new_variant_id=req_variant_id,
            merged_resources=merged_tuple,
            merged_ref_digest=merged_ref_digest,
            closure_resource_digests=compute_skill_closure_digests(merged_tuple),
            diff_vs_a=_render_resource_diff(var_a, merged_tuple, var_a.variant_id),
            diff_vs_b=_render_resource_diff(var_b, merged_tuple, var_b.variant_id),
            merged_lineage=frozenset(var_a.lineage | var_b.lineage),
            status="pending_review",
        )
        self.merge_proposals[proposal_id] = proposal
        return proposal

    def _check_merged_output_quarantined(
        self,
        merged_ref_digest: str,
        merged_resources: Sequence[SkillResource],
        *,
        candidate_ref: SkillRef | None = None,
    ) -> None:
        if (
            (
                candidate_ref is not None
                and (candidate_ref in self.revoked_skill_refs or candidate_ref.digest in self.revoked_skill_digests)
            )
            or merged_ref_digest in self.revoked_skill_digests
            or merged_ref_digest in self.quarantined_digests
            or any(r.digest in self.quarantined_digests for r in merged_resources)
        ):
            raise BrainError(ErrorCode.QUARANTINED, "merged_output_quarantined")

    def approve_variant_merge(
        self,
        principal: Principal,
        proposal_id: str,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> SkillVersionRecord:
        prop = self.merge_proposals.get(proposal_id)
        if prop is None or prop.owner_id != principal.owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        self._require_operator(principal, prop.owner_id)
        if self.policy_locked:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
        if prop.status != "pending_review":
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_proposal_not_pending")

        expected_msg = build_variant_merge_approval_message(
            self.store_id,
            prop,
            trust_generation=self.trust_generation,
            nonce=approval.nonce,
            expires_at=approval.expires_at,
        )
        self._verify_signed_approval(
            owner_id=prop.owner_id,
            approval=approval,
            expected_subject_id=prop.proposal_digest(),
            expected_action=ApprovalAction.SKILL_PROMOTE,
            expected_resource_digests=expected_msg.resource_digests,
            expected_risk_level=expected_msg.risk_level,
            signer_id=signer_id,
            signature=signature,
            now=now,
        )

        self._ensure_merge_target_unused(prop.owner_id, prop.group_id, prop.new_variant_id, prop.new_skill_id)
        var_a, var_b = self._validate_merge_sources(
            prop.owner_id, prop.group_id, prop.source_variant_a, prop.source_variant_b, missing_as_not_found=False
        )
        if any(r.executable or r.command_reference for r in prop.merged_resources):
            raise BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")
        if compute_skill_closure_digests(prop.merged_resources) != prop.closure_resource_digests:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_closure_mismatch")
        if compute_skill_version_digest(prop.new_skill_id, prop.merged_resources) != prop.merged_ref_digest:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_resources_tampered")
        candidate_ref = SkillRef(
            skill_id=prop.new_skill_id,
            revision_epoch=self.restore_epoch,
            revision=1,
            digest=prop.merged_ref_digest,
        )
        self._check_merged_output_quarantined(
            prop.merged_ref_digest, prop.merged_resources, candidate_ref=candidate_ref
        )
        if prop.merged_lineage != frozenset(var_a.lineage | var_b.lineage):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_lineage_mismatch")
        hits = check_project_content(
            prop.merged_resources, forbidden_identifiers=self._forbidden_identifiers(prop.owner_id)
        )
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")

        self.consumed_nonces.add(approval.nonce)
        merged_ref = SkillRef(
            skill_id=prop.new_skill_id,
            revision_epoch=self.restore_epoch,
            revision=1,
            digest=prop.merged_ref_digest,
        )
        merged_rec = SkillVersionRecord(
            ref=merged_ref,
            owner_id=prop.owner_id,
            source_repo_id=var_a.source_repo_id,
            group_id=prop.group_id,
            variant_id=prop.new_variant_id,
            scope=SkillScope.OWNER,
            status=SkillStatus.ACTIVE,
            resources=prop.merged_resources,
            lineage=prop.merged_lineage,
            parent_refs=(prop.source_variant_a, prop.source_variant_b),
        )
        self.merge_proposals[proposal_id] = replace(prop, status="approved")
        self.add_skill(merged_rec, set_project_head=False, set_owner_head=True)
        return merged_rec

    def _verify_receipt_binding(
        self, ev: SkillUsageEvent, usage_idx: int
    ) -> tuple[ServedReceiptRecord, SkillVersionRecord] | None:
        if usage_idx not in self.authenticated_usage_indices:
            return None
        if ev.channel != "mcp_delivery" or not ev.task_id.strip():
            return None
        if not ev.has_served_receipt or not ev.served_receipt_id or ev.delivery_id is None or not ev.principal_id:
            return None
        rcpt = self.issued_served_receipts.get(ev.served_receipt_id)
        if (
            rcpt is None
            or rcpt.read_mode != "delivery"
            or rcpt.delivery_id is None
            or rcpt.delivery_id != ev.delivery_id
            or rcpt.principal_id != ev.principal_id
            or rcpt.repo_id != ev.repo_id
            or rcpt.task_id != ev.task_id
            or rcpt.skill_ref != ev.skill_ref
            or usage_idx < rcpt.issued_after_usage_index
            or ev.observed_at < rcpt.served_at
        ):
            return None
        rp = self.repo_policies.get(ev.repo_id)
        if rp is None or rp.owner_id != ev.owner_id:
            return None
        rec = self.skills.get(ev.skill_ref)
        if (
            rec is None
            or rec.owner_id != ev.owner_id
            or rec.group_id != ev.group_id
            or rec.variant_id != ev.variant_id
            or rec.status is not SkillStatus.ACTIVE
            or self._is_blocked(rec)
        ):
            return None
        return rcpt, rec

    def record_usage(self, event: SkillUsageEvent, *, principal: Principal | None = None) -> None:
        rp = self.repo_policies.get(event.repo_id)
        auth_principal_id: str | None = (
            principal.principal_id
            if (
                principal is not None
                and bool(event.principal_id)
                and event.principal_id == principal.principal_id
                and self.registered_principals.get(principal.principal_id) == principal
                and principal.owner_id == event.owner_id
                and rp is not None
                and rp.owner_id == principal.owner_id
                and (principal.principal_id, event.repo_id) in self.grants
            )
            else None
        )
        if auth_principal_id is not None:
            dedup_key = (event.owner_id, event.repo_id, auth_principal_id, event.event_id)
            if dedup_key in self.recorded_usage_event_keys:
                return
            self.recorded_usage_event_keys.add(dedup_key)
        usage_idx = len(self.usage_events)
        self.usage_events.append(event)
        if event.channel != "mcp_delivery" or auth_principal_id is None:
            return
        self.authenticated_usage_indices.add(usage_idx)
        verified = self._verify_receipt_binding(event, usage_idx)
        if verified is None:
            return
        rcpt, rec = verified
        if (
            rcpt.issued_scope is SkillScope.OWNER
            and rcpt.issued_status is SkillStatus.ACTIVE
            and rec.scope is SkillScope.OWNER
        ):
            self.admitted_owner_delivery_indices.add(usage_idx)
            if rcpt.served_receipt_id not in self.dormancy_refreshed_receipts:
                self.dormancy_refreshed_receipts.add(rcpt.served_receipt_id)
                key = (event.owner_id, event.group_id, event.variant_id)
                prev = self.variant_activity.get(key)
                if prev is None or rcpt.served_at > prev:
                    self.variant_activity[key] = rcpt.served_at
        elif (
            rcpt.issued_scope is SkillScope.PROJECT
            and rcpt.issued_status is SkillStatus.ACTIVE
            and rec.scope is SkillScope.PROJECT
        ):
            proj_head = self.project_heads.get((rec.owner_id, rec.source_repo_id, rec.group_id, rec.variant_id))
            if (
                event.repo_id == rec.source_repo_id
                and proj_head == rec.ref
                and event.has_read_ack
                and event.read_ack_id
                and event.task_succeeded
                and rcpt.served_receipt_id not in self.consumed_project_ack_receipts
                and event.read_ack_id not in self.consumed_project_ack_ids
            ):
                self.consumed_project_ack_receipts.add(rcpt.served_receipt_id)
                self.consumed_project_ack_ids.add(event.read_ack_id)
                self.skills[rec.ref] = replace(rec, reuse_read_ack_count=rec.reuse_read_ack_count + 1)

    def _valid_read_ack_events(
        self, owner_id: str, group_id: str, variant_id: str, *, expected_ref: SkillRef | None = None
    ) -> list[SkillUsageEvent]:
        head_ref = expected_ref or self.owner_heads.get((owner_id, group_id, variant_id))
        if head_ref is None:
            return []
        rec = self.skills.get(head_ref)
        if rec is None or rec.scope is not SkillScope.OWNER or rec.status is not SkillStatus.ACTIVE:
            return []
        if self._is_blocked(rec):
            return []
        seen_receipts: set[str] = set()
        seen_acks: set[str] = set()
        valid: list[SkillUsageEvent] = []
        for usage_idx, ev in enumerate(self.usage_events):
            if (
                usage_idx not in self.admitted_owner_delivery_indices
                or not ev.has_read_ack
                or not ev.served_receipt_id
                or not ev.read_ack_id
            ):
                continue
            if ev.served_receipt_id in seen_receipts or ev.read_ack_id in seen_acks:
                continue
            seen_receipts.add(ev.served_receipt_id)
            seen_acks.add(ev.read_ack_id)
            if (
                ev.owner_id != owner_id
                or ev.group_id != group_id
                or ev.variant_id != variant_id
                or ev.skill_ref != head_ref
            ):
                continue
            valid.append(ev)
        return valid

    @staticmethod
    def _is_threshold_config_compatible(
        proposed: DefaultThresholdConfig, live: DefaultThresholdConfig
    ) -> bool:
        return (
            proposed.min_read_acks >= live.min_read_acks
            and proposed.min_distinct_repos >= live.min_distinct_repos
            and proposed.min_distinct_tasks_single_repo >= live.min_distinct_tasks_single_repo
            and (not live.require_non_inferior_success_rate or proposed.require_non_inferior_success_rate)
        )

    def evaluate_default_switch(
        self,
        owner_id: str,
        group_id: str,
        candidate_variant: str,
        *,
        config: DefaultThresholdConfig | None = None,
    ) -> DefaultSwitchEvaluation:
        live_cfg = self.default_threshold_config
        eff_cfg = config if config is not None else live_cfg
        cand_head_ref = self.owner_heads.get((owner_id, group_id, candidate_variant))
        cand_rec = self.skills.get(cand_head_ref) if cand_head_ref is not None else None
        ignored_served_only = 0
        ignored_local_file = 0
        ignored_explicit_read = 0
        for usage_idx, ev in enumerate(self.usage_events):
            if ev.owner_id != owner_id or ev.group_id != group_id or ev.variant_id != candidate_variant:
                continue
            if cand_head_ref is not None and ev.skill_ref != cand_head_ref:
                continue
            if ev.channel == "local_file":
                ignored_local_file += 1
            elif ev.channel == "mcp_explicit":
                ignored_explicit_read += 1
            elif not ev.has_read_ack and usage_idx in self.admitted_owner_delivery_indices:
                ignored_served_only += 1

        valid_cand = self._valid_read_ack_events(
            owner_id, group_id, candidate_variant, expected_ref=cand_head_ref
        )
        valid_count = len(valid_cand)
        distinct_repos = len({ev.repo_id for ev in valid_cand})
        distinct_tasks = len({(ev.repo_id, ev.task_id) for ev in valid_cand})

        current_default = self.owner_defaults.get((owner_id, group_id))
        current_default_ref = (
            self.owner_heads.get((owner_id, group_id, current_default)) if current_default is not None else None
        )

        def_succ = 0
        def_total = 0
        default_rate = 0.0
        if current_default is not None:
            valid_def = self._valid_read_ack_events(
                owner_id, group_id, current_default, expected_ref=current_default_ref
            )
            def_total = len(valid_def)
            if def_total > 0:
                def_succ = sum(1 for ev in valid_def if ev.task_succeeded)
                default_rate = def_succ / def_total

        cand_succ = sum(1 for ev in valid_cand if ev.task_succeeded)
        cand_rate = (cand_succ / valid_count) if valid_count > 0 else 0.0

        def _fail(reason: str) -> DefaultSwitchEvaluation:
            return DefaultSwitchEvaluation(
                eligible=False,
                reason=reason,
                valid_read_ack_count=valid_count,
                distinct_repos=distinct_repos,
                distinct_tasks=distinct_tasks,
                ignored_served_only_count=ignored_served_only,
                ignored_local_file_count=ignored_local_file,
                ignored_explicit_read_count=ignored_explicit_read,
            )

        if not self._is_threshold_config_compatible(eff_cfg, live_cfg):
            return _fail("threshold_below_store_policy")
        if cand_rec is None or cand_rec.scope is not SkillScope.OWNER or cand_rec.status is not SkillStatus.ACTIVE:
            return _fail("candidate_not_active_owner")
        if any(r.executable or r.command_reference for r in cand_rec.resources):
            return _fail("unactivated_scripted_resource")
        if self._is_blocked(cand_rec):
            return _fail("candidate_quarantined_or_restricted")
        if valid_count < eff_cfg.min_read_acks:
            return _fail("read_ack_count_below_threshold")
        if (
            distinct_repos < eff_cfg.min_distinct_repos
            and distinct_tasks < eff_cfg.min_distinct_tasks_single_repo
        ):
            return _fail("insufficient_repo_or_task_diversity")
        if eff_cfg.require_non_inferior_success_rate and cand_rate < default_rate:
            return _fail("inferior_success_rate")

        proposal = DefaultSwitchProposal(
            proposal_id=f"def-switch-{group_id}-{candidate_variant}",
            owner_id=owner_id,
            group_id=group_id,
            current_default_variant=current_default,
            current_default_ref=current_default_ref,
            candidate_variant=candidate_variant,
            candidate_ref=cand_rec.ref,
            candidate_closure_digests=cand_rec.closure_digests(),
            valid_read_ack_count=valid_count,
            distinct_repos=distinct_repos,
            distinct_tasks=distinct_tasks,
            candidate_succeeded_count=cand_succ,
            candidate_total_count=valid_count,
            default_succeeded_count=def_succ,
            default_total_count=def_total,
            threshold_config=eff_cfg,
        )
        return DefaultSwitchEvaluation(
            eligible=True,
            reason="eligible",
            valid_read_ack_count=valid_count,
            distinct_repos=distinct_repos,
            distinct_tasks=distinct_tasks,
            ignored_served_only_count=ignored_served_only,
            ignored_local_file_count=ignored_local_file,
            ignored_explicit_read_count=ignored_explicit_read,
            proposal=proposal,
        )

    def apply_default_switch(
        self,
        principal: Principal,
        proposal: DefaultSwitchProposal,
        approval: ApprovalMessage,
        signer_id: str,
        signature: bytes,
        *,
        now: datetime,
    ) -> str:
        self._require_operator(principal, proposal.owner_id)
        if self.policy_locked:
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")

        expected_msg = build_default_switch_approval_message(
            self.store_id,
            proposal,
            trust_generation=self.trust_generation,
            nonce=approval.nonce,
            expires_at=approval.expires_at,
        )
        self._verify_signed_approval(
            owner_id=proposal.owner_id,
            approval=approval,
            expected_subject_id=proposal.proposal_digest(),
            expected_action=ApprovalAction.SKILL_PROMOTE,
            expected_resource_digests=expected_msg.resource_digests,
            expected_risk_level=expected_msg.risk_level,
            signer_id=signer_id,
            signature=signature,
            now=now,
        )

        live_default = self.owner_defaults.get((proposal.owner_id, proposal.group_id))
        if live_default != proposal.current_default_variant:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default_changed_since_proposal")
        if proposal.current_default_variant is not None:
            live_default_ref = self.owner_heads.get(
                (proposal.owner_id, proposal.group_id, proposal.current_default_variant)
            )
            if live_default_ref != proposal.current_default_ref:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "current_default_head_changed")

        live_cand_ref = self.owner_heads.get((proposal.owner_id, proposal.group_id, proposal.candidate_variant))
        if live_cand_ref != proposal.candidate_ref:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_head_or_epoch_changed")
        cand_rec = self.skills.get(proposal.candidate_ref)
        if cand_rec is None or cand_rec.scope is not SkillScope.OWNER or cand_rec.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "candidate_not_active_owner")
        if any(r.executable or r.command_reference for r in cand_rec.resources):
            raise BrainError(ErrorCode.INVALID_INPUT, "unactivated_scripted_resource")
        if (
            cand_rec.closure_digests() != proposal.candidate_closure_digests
            or compute_skill_version_digest(cand_rec.ref.skill_id, cand_rec.resources) != cand_rec.ref.digest
        ):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "candidate_closure_or_bytes_changed")
        if self._is_quarantined_or_revoked(cand_rec) or self._has_restricted_lineage(cand_rec):
            raise BrainError(ErrorCode.QUARANTINED, "candidate_quarantined_or_restricted")
        hits = check_project_content(
            cand_rec.resources, forbidden_identifiers=self._forbidden_identifiers(proposal.owner_id)
        )
        if hits:
            raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")

        if not self._is_threshold_config_compatible(proposal.threshold_config, self.default_threshold_config):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "threshold_policy_changed")
        live_eval = self.evaluate_default_switch(
            proposal.owner_id,
            proposal.group_id,
            proposal.candidate_variant,
            config=proposal.threshold_config,
        )
        if not live_eval.eligible or live_eval.proposal is None:
            raise BrainError(ErrorCode.REVISION_CONFLICT, f"threshold_no_longer_met:{live_eval.reason}")
        att = live_eval.proposal
        if (
            att.valid_read_ack_count != proposal.valid_read_ack_count
            or att.distinct_repos != proposal.distinct_repos
            or att.distinct_tasks != proposal.distinct_tasks
            or att.candidate_succeeded_count != proposal.candidate_succeeded_count
            or att.candidate_total_count != proposal.candidate_total_count
            or att.default_succeeded_count != proposal.default_succeeded_count
            or att.default_total_count != proposal.default_total_count
        ):
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default_switch_evidence_drifted")

        self.consumed_nonces.add(approval.nonce)
        self.owner_defaults[(proposal.owner_id, proposal.group_id)] = proposal.candidate_variant
        return proposal.candidate_variant

    def _variant_owner_records(self, owner_id: str, group_id: str, variant_id: str) -> list[SkillVersionRecord]:
        return sorted(
            (
                rec
                for rec in self.skills.values()
                if rec.owner_id == owner_id
                and rec.group_id == group_id
                and rec.variant_id == variant_id
                and rec.scope is SkillScope.OWNER
            ),
            key=lambda rec: rec.ref.sort_key(),
        )

    def sweep_dormant_variants(
        self, owner_id: str, *, now: datetime, config: DormantThresholdConfig
    ) -> tuple[SkillRef, ...]:
        transitioned: list[SkillRef] = []
        threshold = timedelta(days=config.idle_days)
        for (o, g, v), head_ref in sorted(self.owner_heads.items()):
            if o != owner_id:
                continue
            head_rec = self.skills.get(head_ref)
            if head_rec is None or head_rec.status is not SkillStatus.ACTIVE:
                continue
            last_active = self.variant_activity.get((o, g, v), self.now)
            if (now - last_active) >= threshold:
                for rec in self._variant_owner_records(o, g, v):
                    if rec.status is SkillStatus.ACTIVE:
                        self.skills[rec.ref] = replace(rec, status=SkillStatus.DORMANT)
                        transitioned.append(rec.ref)
        return tuple(transitioned)

    def restore_dormant_variant(
        self, principal: Principal, owner_id: str, group_id: str, variant_id: str, *, now: datetime
    ) -> SkillVersionRecord:
        self._require_operator(principal, owner_id)
        head_ref = self.owner_heads.get((owner_id, group_id, variant_id))
        if head_ref is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        head_rec = self.skills[head_ref]
        if head_rec.status is not SkillStatus.DORMANT:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "variant is not dormant")
        records = self._variant_owner_records(owner_id, group_id, variant_id)
        dormant_records = [rec for rec in records if rec.status is SkillStatus.DORMANT]
        for rec in dormant_records:
            if self._is_blocked(rec):
                raise BrainError(ErrorCode.QUARANTINED, "skill_revoked_or_quarantined")
        for rec in dormant_records:
            self.skills[rec.ref] = replace(rec, status=SkillStatus.ACTIVE)
        self.variant_activity[(owner_id, group_id, variant_id)] = now
        return self.skills[head_ref]


def build_repo_xy_batch_dataset(
    *,
    now: datetime | None = None,
    restore_epoch: int = 1,
) -> tuple[FixturePromotionStore, DatasetRefs]:
    """Construct the canonical synthetic Repo X / Repo Y 2-skill batch dataset (`fixture`)."""
    base_now = now or datetime(2026, 12, 6, 10, 0, tzinfo=UTC)
    store_id = "store-sp4-4-fixture"
    owner_id = "owner-dan"
    other_owner_id = "owner-mallory"
    repo_x = "repo-x"
    repo_y = "repo-y"
    repo_other = "repo-other"

    principal_x = Principal("p-x-claude", owner_id, "claude-code", "mac-x")
    principal_y = Principal("p-y-codex", owner_id, "codex", "mac-y")
    principal_other = Principal("p-other-claude", other_owner_id, "claude-code", "mac-z")
    operator_cli = Principal("user-cli", owner_id, CLI_HARNESS_ID, "mac-x")

    store = FixturePromotionStore(store_id=store_id, owner_id=owner_id, restore_epoch=restore_epoch, now=base_now)
    store.register_repo(
        RepoPolicy(repo_x, owner_id, provider_egress_enabled=True),
        principals=(principal_x,),
        checkout_ids=("chk-x-1",),
    )
    store.register_repo(
        RepoPolicy(repo_y, owner_id, provider_egress_enabled=True),
        principals=(principal_y,),
        checkout_ids=("chk-y-1",),
    )
    store.register_repo(
        RepoPolicy(repo_other, other_owner_id, provider_egress_enabled=True),
        principals=(principal_other,),
        checkout_ids=("chk-other-1",),
    )

    enrollment, signer_key = enroll_ed25519_signer(owner_id)
    signer = store.add_signer(enrollment, signer_key)

    ev_alpha_1_bytes = b"PRIVATE_EVIDENCE_REPO_X_ALPHA_1"
    ev_alpha_1 = EvidenceRecord(
        "ev-alpha-1", owner_id, repo_x, "evidence", ev_alpha_1_bytes, digest_bytes(ev_alpha_1_bytes)
    )
    ev_alpha_2_bytes = b"PRIVATE_EVIDENCE_REPO_X_ALPHA_2"
    ev_alpha_2 = EvidenceRecord(
        "ev-alpha-2", owner_id, repo_x, "evidence", ev_alpha_2_bytes, digest_bytes(ev_alpha_2_bytes)
    )
    ev_beta_1_bytes = b"PRIVATE_EVIDENCE_REPO_X_BETA_1"
    ev_beta_1 = EvidenceRecord(
        "ev-beta-1", owner_id, repo_x, "evidence", ev_beta_1_bytes, digest_bytes(ev_beta_1_bytes)
    )
    ev_gamma_1_bytes = b"PRIVATE_EVIDENCE_REPO_X_GAMMA_1"
    ev_gamma_1 = EvidenceRecord(
        "ev-gamma-1", owner_id, repo_x, "evidence", ev_gamma_1_bytes, digest_bytes(ev_gamma_1_bytes)
    )
    for ev in (ev_alpha_1, ev_alpha_2, ev_beta_1, ev_gamma_1):
        store.add_evidence(ev)

    alpha_v1_res = (
        SkillResource("SKILL.md", b"# Alpha Skill v1\nWhen: lint fails.\nSteps: check cache.\n"),
        SkillResource("notes.md", b"Alpha v1 reference notes.\n"),
    )
    alpha_v1_ref = SkillRef("skill-alpha", restore_epoch, 1, compute_skill_version_digest("skill-alpha", alpha_v1_res))
    alpha_v1 = SkillVersionRecord(
        ref=alpha_v1_ref,
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-alpha",
        variant_id="var-alpha-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=alpha_v1_res,
        lineage=frozenset({ev_alpha_1.to_lineage_ref()}),
        evidence_ids=("ev-alpha-1",),
        reuse_read_ack_count=1,
    )

    alpha_v2_res = (
        SkillResource("SKILL.md", b"# Alpha Skill v2\nWhen: lint fails.\nSteps: clear cache and re-run.\n"),
        SkillResource("checklist.md", b"1. Verify clean lock\n2. Re-run checks\n"),
    )
    alpha_v2_ref = SkillRef("skill-alpha", restore_epoch, 2, compute_skill_version_digest("skill-alpha", alpha_v2_res))
    alpha_v2 = SkillVersionRecord(
        ref=alpha_v2_ref,
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-alpha",
        variant_id="var-alpha-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=alpha_v2_res,
        lineage=frozenset({ev_alpha_1.to_lineage_ref(), ev_alpha_2.to_lineage_ref()}),
        evidence_ids=("ev-alpha-1", "ev-alpha-2"),
        parent_refs=(alpha_v1_ref,),
        reuse_read_ack_count=4,
    )

    beta_v1_res = (
        SkillResource("SKILL.md", b"# Beta Skill v1\nWhen: schema drift.\nSteps: regenerate lock.\n"),
        SkillResource("checklist.md", b"- Check schema digest\n"),
        SkillResource("examples.md", b"Example clean command usage.\n"),
    )
    beta_v1_ref = SkillRef("skill-beta", restore_epoch, 1, compute_skill_version_digest("skill-beta", beta_v1_res))
    beta_v1 = SkillVersionRecord(
        ref=beta_v1_ref,
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-beta",
        variant_id="var-beta-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=beta_v1_res,
        lineage=frozenset({ev_beta_1.to_lineage_ref()}),
        evidence_ids=("ev-beta-1",),
        reuse_read_ack_count=2,
    )

    gamma_v1_res = (
        SkillResource("SKILL.md", b"# Gamma Skill v1\nWhen: unused draft.\nSteps: verify output.\n"),
    )
    gamma_v1_ref = SkillRef("skill-gamma", restore_epoch, 1, compute_skill_version_digest("skill-gamma", gamma_v1_res))
    gamma_v1 = SkillVersionRecord(
        ref=gamma_v1_ref,
        owner_id=owner_id,
        source_repo_id=repo_x,
        group_id="grp-gamma",
        variant_id="var-gamma-main",
        scope=SkillScope.PROJECT,
        status=SkillStatus.ACTIVE,
        resources=gamma_v1_res,
        lineage=frozenset({ev_gamma_1.to_lineage_ref()}),
        evidence_ids=("ev-gamma-1",),
        reuse_read_ack_count=0,
    )

    store.add_skill(alpha_v1, set_project_head=False)
    store.add_skill(alpha_v2, set_project_head=True)
    store.add_skill(beta_v1, set_project_head=True)
    store.add_skill(gamma_v1, set_project_head=True)

    pin_x_alpha = SkillPinRecord(owner_id=owner_id, repo_id=repo_x, group_id="grp-alpha", pinned_ref=alpha_v1_ref)
    store.set_pin(pin_x_alpha)

    refs = DatasetRefs(
        store_id=store_id,
        owner_id=owner_id,
        other_owner_id=other_owner_id,
        repo_x=repo_x,
        repo_y=repo_y,
        repo_other=repo_other,
        principal_x=principal_x,
        principal_y=principal_y,
        principal_other=principal_other,
        operator_cli=operator_cli,
        signer=signer,
        signer_key=signer_key,
        alpha_v1=alpha_v1,
        alpha_v2=alpha_v2,
        beta_v1=beta_v1,
        gamma_v1=gamma_v1,
        ev_alpha_1=ev_alpha_1,
        ev_alpha_2=ev_alpha_2,
        ev_beta_1=ev_beta_1,
        ev_gamma_1=ev_gamma_1,
        pin_x_alpha=pin_x_alpha,
    )
    return store, refs


__all__ = [
    "DEFAULT_DORMANT_IDLE_DAYS",
    "DEFAULT_MIN_DISTINCT_REPOS",
    "DEFAULT_MIN_DISTINCT_TASKS_SINGLE_REPO",
    "DEFAULT_MIN_READ_ACKS",
    "MANIFEST_FIELD_TAGS",
    "PROMOTION_MANIFEST_SCHEMA_VERSION",
    "SP4_PROMOTION_SCOPE",
    "BatchPromotionResult",
    "CanonicalPromotionItem",
    "CanonicalPromotionManifest",
    "DatasetRefs",
    "DefaultSwitchEvaluation",
    "DefaultSwitchProposal",
    "DefaultThresholdConfig",
    "DormantThresholdConfig",
    "EvidenceRecord",
    "FixturePromotionStore",
    "ManifestFieldSpec",
    "PreparedSkillCandidate",
    "PromotionBackendProtocol",
    "PromotionStateSnapshot",
    "ReadSkillResult",
    "ServedReceiptRecord",
    "SkillPinRecord",
    "SkillRef",
    "SkillResource",
    "SkillScope",
    "SkillStateRow",
    "SkillStatus",
    "SkillUsageEvent",
    "SkillVersionRecord",
    "VariantMergeProposal",
    "assert_batch_promotion_transition",
    "assert_promotion_state_unchanged",
    "build_batch_promotion_manifest",
    "build_default_switch_approval_message",
    "build_promotion_approval_message",
    "build_repo_xy_batch_dataset",
    "build_variant_merge_approval_message",
    "check_project_content",
    "compute_skill_closure_digests",
    "compute_skill_version_digest",
    "enroll_ed25519_signer",
    "sign_approval_message",
    "skill_ref_digest",
    "verify_ed25519_signature",
    "verify_enrolled_signer_signature",
]
