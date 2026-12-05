"""Core kernel skill types, immutable SkillRef, UTF-8 byte limits, and path safety checks (SP3-1)."""

from __future__ import annotations

import base64
import binascii
import posixpath
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from superbrain.core._kernel_base import (
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
    require_sha256_digest,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

MAX_SKILL_MD_BYTES = 16_384
MAX_WHEN_TO_USE_BYTES = 2_048
MAX_L0_SUMMARY_BYTES = 600
MAX_RESOURCE_BYTES = 32_768
MAX_RESOURCE_COUNT = 16
MAX_CLOSURE_BYTES = 131_072
MAX_RESOURCE_PATH_BYTES = 256
MAX_SKILL_TITLE_CHARS = 128
MAX_SKILL_TAGS = 16
MAX_SKILL_CAPABILITIES = 16
MAX_SIMILAR_SKILL_REFS = 5

_WIN32_DEVICE_NAMES: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)
_DRIVE_OR_COLON_RE = re.compile(r"(?:^[A-Za-z]:|:)")


class SkillScope(StrEnum):
    """Skill visibility scope (``public`` is reserved for SP6 export boundary)."""

    PROJECT = "project"
    OWNER = "owner"
    PUBLIC = "public"


AGENT_SKILL_SCOPES: frozenset[SkillScope] = frozenset({SkillScope.PROJECT, SkillScope.OWNER})


class SkillStatus(StrEnum):
    """Lifecycle status of a skill revision (§19 status table)."""

    PENDING_APPROVAL = "pending_approval"
    ACTIVE = "active"
    REJECTED = "rejected"
    DORMANT = "dormant"
    REVOKED = "revoked"
    QUARANTINED = "quarantined"


class SkillSource(StrEnum):
    """Server-assigned provenance of a skill revision (§8.2, §8.6, §8.7)."""

    AGENT_REPORTED = "agent_reported"
    CATALOG_IMPORTED = "catalog_imported"


def check_utf8_strict(value: object, *, max_bytes: int | None = None, allow_empty: bool = False) -> str:
    """Validate strict UTF-8 string without NUL bytes or unpaired surrogates."""
    if not isinstance(value, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if "\x00" in value:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if not allow_empty and not value.strip():
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    try:
        raw = value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "unpaired surrogate") from err
    if max_bytes is not None and len(raw) > max_bytes:
        raise BrainError(ErrorCode.INVALID_INPUT, "string exceeds size limit")
    return value


def truncate_l0_summary(text: str, *, max_bytes: int = MAX_L0_SUMMARY_BYTES) -> str:
    """Truncate ``text`` cleanly on UTF-8 codepoint boundary, appending ``…`` when trimmed."""
    check_utf8_strict(text, allow_empty=True)
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    ellipsis = "…"
    ellipsis_bytes = ellipsis.encode("utf-8")
    if max_bytes <= len(ellipsis_bytes):
        return raw[:max_bytes].decode("utf-8", errors="ignore")
    limit = max_bytes - len(ellipsis_bytes)
    prefix = raw[:limit].decode("utf-8", errors="ignore")
    return prefix + ellipsis


def validate_resource_relpath(name: object) -> str:
    """Validate a skill resource relative POSIX path (§19 table 3.1)."""
    if not isinstance(name, str) or not name:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    try:
        encoded = name.encode("utf-8", errors="strict")
    except UnicodeEncodeError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "unpaired surrogate") from err
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    if name.startswith("\\\\") or "\\" in name or name.startswith("/") or _DRIVE_OR_COLON_RE.search(name):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        if ".." in parts:
            raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    for part in parts:
        stem = part.split(".", 1)[0].rstrip(" ").casefold()
        if stem in _WIN32_DEVICE_NAMES:
            raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    normalized = posixpath.normpath(name)
    if normalized != name or normalized.startswith(".."):
        raise BrainError(ErrorCode.UNSAFE_PATH, "unsafe path")
    if len(encoded) > MAX_RESOURCE_PATH_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "string exceeds size limit")
    if name.casefold() == "skill.md":
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    return name


_STRICT_BASE64_RE = re.compile(r"\A(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?\Z")


def decode_skill_resource_bytes(encoding: object, content: object) -> bytes:
    """Decode ``utf-8`` or ``base64`` resource content and enforce the 32 KiB decoded size limit."""
    if not isinstance(encoding, str) or not isinstance(content, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if encoding == "utf-8":
        try:
            raw = content.encode("utf-8", errors="strict")
        except UnicodeEncodeError as err:
            raise BrainError(ErrorCode.INVALID_INPUT, "unpaired surrogate") from err
    elif encoding == "base64":
        if _STRICT_BASE64_RE.fullmatch(content) is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        try:
            raw = base64.b64decode(content.encode("ascii"), validate=True)
        except (UnicodeEncodeError, binascii.Error, ValueError) as err:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input") from err
    else:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
    if len(raw) > MAX_RESOURCE_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")
    return raw


def render_skill_md(
    *,
    title: str,
    when_to_use: str,
    procedure: str,
    pitfalls: str,
    verification: str,
    harness_notes: str | None = None,
) -> bytes:
    """Render canonical 4-section ``SKILL.md`` markdown and verify UTF-8 byte budget (<= 16,384 B)."""
    check_utf8_strict(title)
    if len(title) > MAX_SKILL_TITLE_CHARS:
        raise BrainError(ErrorCode.INVALID_INPUT, "string exceeds size limit")
    check_utf8_strict(when_to_use, max_bytes=MAX_WHEN_TO_USE_BYTES)
    check_utf8_strict(procedure)
    check_utf8_strict(pitfalls)
    check_utf8_strict(verification)
    sections = [
        f"# {title}",
        f"## When to Use\n{when_to_use}",
        f"## Procedure\n{procedure}",
        f"## Pitfalls\n{pitfalls}",
        f"## Verification\n{verification}",
    ]
    if harness_notes is not None:
        check_utf8_strict(harness_notes, allow_empty=True)
        if harness_notes.strip():
            sections.append(f"## Harness Notes\n{harness_notes}")
    rendered = ("\n\n".join(sections) + "\n").encode("utf-8")
    if len(rendered) > MAX_SKILL_MD_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")
    return rendered


_FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_ORDERED_SECTION_HEADERS: tuple[tuple[str, str], ...] = (
    ("when_to_use", "## When to Use"),
    ("procedure", "## Procedure"),
    ("pitfalls", "## Pitfalls"),
    ("verification", "## Verification"),
    ("harness_notes", "## Harness Notes"),
)


def _strip_single_fence_marker(
    line: str, active_fence: tuple[str, int] | None
) -> tuple[str, int] | None:
    match = _FENCE_RE.match(line)
    if match is None:
        return active_fence
    marker, info = match.group(1), match.group(2)
    ch, length = marker[0], len(marker)
    if active_fence is None:
        if ch == "`" and "`" in info:
            return None
        return (ch, length)
    open_ch, open_len = active_fence
    if ch == open_ch and length >= open_len and not info.strip(" \t\r"):
        return None
    return active_fence


def _has_non_empty_body(lines: Sequence[str], start: int, end: int) -> bool:
    return any(line.strip() for line in lines[start:end])


def extract_sections(md_text: str) -> dict[str, str]:
    """Parse canonical ``render_skill_md`` markdown preserving exact bodies (including ``\\r\\n``) and fences."""
    lines = md_text[:-1].split("\n") if md_text.endswith("\n") else md_text.split("\n")
    title = ""
    start_idx = 0
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        start_idx = 1

    header_by_line = {hdr: key for key, hdr in _ORDERED_SECTION_HEADERS}
    ignored_openers: set[int] = set()
    while True:
        candidates: dict[str, list[int]] = {key: [] for key, _ in _ORDERED_SECTION_HEADERS}
        fence: tuple[str, int] | None = None
        fence_open_idx: int | None = None
        for idx in range(start_idx, len(lines)):
            if idx in ignored_openers:
                continue
            line = lines[idx]
            new_fence = _strip_single_fence_marker(line, fence)
            if new_fence != fence:
                if fence is None and new_fence is not None:
                    fence_open_idx = idx
                elif new_fence is None:
                    fence_open_idx = None
                fence = new_fence
                continue
            if fence is not None:
                continue
            key = header_by_line.get(line)
            if key is not None and (idx == start_idx or lines[idx - 1] == ""):
                candidates[key].append(idx)
        if fence is not None and fence_open_idx is not None and fence_open_idx not in ignored_openers:
            # An unclosed fence ran to EOF; treat that opener as plain text and re-scan so later
            # closed fences still protect nested headings while subsequent sections recover cleanly.
            ignored_openers.add(fence_open_idx)
            continue
        break

    found_headers: list[tuple[str, int]] = []
    when_cands = candidates["when_to_use"]
    if when_cands:
        when_idx = when_cands[0]
        upper = len(lines)
        hn_idx: int | None = None
        for idx in reversed(candidates["harness_notes"]):
            if idx > when_idx and _has_non_empty_body(lines, idx + 1, upper):
                hn_idx = idx
                upper = idx
                break
        tail: list[tuple[str, int]] = []
        if hn_idx is not None:
            tail.append(("harness_notes", hn_idx))
        for key in ("verification", "pitfalls", "procedure"):
            chosen: int | None = None
            for idx in reversed(candidates[key]):
                if idx > when_idx and idx < upper and _has_non_empty_body(lines, idx + 1, upper):
                    chosen = idx
                    upper = idx
                    break
            if chosen is not None:
                tail.append((key, chosen))
        if _has_non_empty_body(lines, when_idx + 1, upper):
            found_headers = [("when_to_use", when_idx), *reversed(tail)]
        else:
            found_headers = list(reversed(tail))

    sections: dict[str, str] = {"title": title}
    for i, (key, hdr_idx) in enumerate(found_headers):
        body_start = hdr_idx + 1
        if i + 1 < len(found_headers):
            body_end = found_headers[i + 1][1]
            if body_end > body_start and lines[body_end - 1] == "":
                body_end -= 1
        else:
            body_end = len(lines)
        sections[key] = "\n".join(lines[body_start:body_end])
    return sections


def _build_stage_suffix(stage_cnt: Mapping[int, int], n: int) -> tuple[list[int], list[int]]:
    """Build O(N) saturated ``{0, 1, 2}`` suffix counts and unique next-candidate pointers."""
    suf_cnt = [0] * (n + 1)
    suf_first = [-1] * (n + 1)
    for idx in range(n - 1, -1, -1):
        c_here = stage_cnt.get(idx, 0)
        tot = c_here + suf_cnt[idx + 1]
        if tot >= 2:
            suf_cnt[idx] = 2
        elif tot == 1:
            suf_cnt[idx] = 1
            suf_first[idx] = idx if c_here == 1 else suf_first[idx + 1]
    return suf_cnt, suf_first


def _step_stage_dp(
    candidates_idx: Sequence[int],
    next_nz: Sequence[int],
    downstream_suf_cnt: Sequence[int],
    downstream_suf_first: Sequence[int],
    n: int,
) -> tuple[list[int], list[int], dict[int, int]]:
    """Propagate O(N) saturated split counts backward from one section stage to the preceding header."""
    cnt: dict[int, int] = {}
    next_pick: dict[int, int] = {}
    for idx in candidates_idx:
        min_next = next_nz[idx + 1] + 2
        c = downstream_suf_cnt[min_next] if min_next < n else 0
        cnt[idx] = c
        if c == 1:
            next_pick[idx] = downstream_suf_first[min_next]
    suf_cnt, suf_first = _build_stage_suffix(cnt, n)
    return suf_cnt, suf_first, next_pick


def _filter_when_candidates(lines: Sequence[str], w_indices: Sequence[int]) -> list[int]:
    """Return ``when_to_use`` header indices whose stripped title prefix fits ``MAX_SKILL_TITLE_CHARS`` in O(N)."""
    if not w_indices:
        return []
    w_set = set(w_indices)
    max_w = w_indices[-1]
    out: list[int] = []
    pos = 0
    first_nw = -1
    last_nw = -1
    for k in range(max_w):
        seg = lines[0][2:] if k == 0 else lines[k]
        if k > 0:
            pos += 1
        if seg:
            lstripped = seg.lstrip()
            if lstripped:
                if first_nw < 0:
                    first_nw = pos + (len(seg) - len(lstripped))
                rstripped = seg.rstrip()
                last_nw = pos + len(rstripped) - 1
        pos += len(seg)
        cand_idx = k + 2
        if first_nw >= 0 and (last_nw - first_nw + 1) > MAX_SKILL_TITLE_CHARS:
            break
        if cand_idx in w_set and first_nw >= 0:
            out.append(cand_idx)
    return out


def _eval_when_split(
    lines: Sequence[str],
    w_i: int,
    next_nz: Sequence[int],
    body_header_by_line: Mapping[str, str],
    n: int,
) -> tuple[bool, int, tuple[int, int, int, int, int | None] | None]:
    """Evaluate title fence balance and saturated ``O(N)`` body split count for one ``## When to Use`` index."""
    fence_t: tuple[str, int] | None = _strip_single_fence_marker(lines[0][2:], None)
    for idx in range(1, w_i - 1):
        fence_t = _strip_single_fence_marker(lines[idx], fence_t)
    title_balanced = fence_t is None

    body_cands: dict[str, list[int]] = {key: [] for key in body_header_by_line.values()}
    fence: tuple[str, int] | None = None
    for idx in range(w_i + 1, n):
        line = lines[idx]
        if fence is None and idx > w_i + 1 and lines[idx - 1] == "":
            key = body_header_by_line.get(line)
            if key is not None:
                body_cands[key].append(idx)
                continue
        fence = _strip_single_fence_marker(line, fence)
    if fence is not None:
        return title_balanced, 0, None

    hn_cnt: dict[int, int] = {idx: (1 if next_nz[idx + 1] < n else 0) for idx in body_cands["harness_notes"]}
    hn_suf_cnt, hn_suf_first = _build_stage_suffix(hn_cnt, n)

    ver_cnt: dict[int, int] = {}
    ver_next_hn: dict[int, int | None] = {}
    for v_i in body_cands["verification"]:
        eof_c = 1 if next_nz[v_i + 1] < n else 0
        min_h = next_nz[v_i + 1] + 2
        h_c = hn_suf_cnt[min_h] if min_h < n else 0
        tot_v = eof_c + h_c
        ver_cnt[v_i] = 2 if tot_v >= 2 else tot_v
        if ver_cnt[v_i] == 1:
            ver_next_hn[v_i] = None if eof_c == 1 else hn_suf_first[min_h]
    ver_suf_cnt, ver_suf_first = _build_stage_suffix(ver_cnt, n)

    pit_suf_cnt, pit_suf_first, pit_next_ver = _step_stage_dp(
        body_cands["pitfalls"], next_nz, ver_suf_cnt, ver_suf_first, n
    )
    proc_suf_cnt, proc_suf_first, proc_next_pit = _step_stage_dp(
        body_cands["procedure"], next_nz, pit_suf_cnt, pit_suf_first, n
    )
    min_pr = next_nz[w_i + 1] + 2
    cnt_w = proc_suf_cnt[min_pr] if min_pr < n else 0
    if cnt_w != 1:
        return title_balanced, cnt_w, None
    pr_i = proc_suf_first[min_pr]
    pi_i = proc_next_pit[pr_i]
    v_i = pit_next_ver[pi_i]
    return title_balanced, 1, (w_i, pr_i, pi_i, v_i, ver_next_hn[v_i])


def _find_anchored_when(
    lines: Sequence[str], w_candidates: Sequence[int], expected_title: str, n: int
) -> int | None:
    """Resolve the ``## When to Use`` boundary matching ``expected_title``, or ``None`` if absent."""
    if not expected_title.strip() or len(expected_title) > MAX_SKILL_TITLE_CHARS:
        raise BrainError(
            ErrorCode.REVISION_CONFLICT,
            "ambiguous legacy skill markdown; supply all content fields in skill_patch",
        )
    exp_w = expected_title.count("\n") + 2
    if (
        2 <= exp_w < n
        and lines[exp_w] == "## When to Use"
        and lines[exp_w - 1] == ""
        and "\n".join(lines[: exp_w - 1])[2:] == expected_title
    ):
        return exp_w
    exp_norm = expected_title.replace("\r\n", "\n").strip()
    for w_i in w_candidates:
        if "\n".join(lines[: w_i - 1])[2:].replace("\r\n", "\n").strip() == exp_norm:
            return w_i
    return None


def extract_sections_strict(md_text: str, *, expected_title: str | None = None) -> dict[str, str]:
    """Fail-closed O(N) legacy section parser preserving fenced titles and rejecting unclosed body fences."""
    lines = md_text[:-1].split("\n") if md_text.endswith("\n") else md_text.split("\n")
    n = len(lines)
    if n < 3 or not lines[0].startswith("# "):
        raise BrainError(
            ErrorCode.REVISION_CONFLICT,
            "ambiguous legacy skill markdown; supply all content fields in skill_patch",
        )
    raw_w = [idx for idx in range(2, n) if lines[idx] == "## When to Use" and lines[idx - 1] == ""]
    w_candidates = _filter_when_candidates(lines, raw_w)
    if not raw_w or not w_candidates or w_candidates[0] != raw_w[0]:
        raise BrainError(
            ErrorCode.REVISION_CONFLICT,
            "ambiguous legacy skill markdown; supply all content fields in skill_patch",
        )

    next_nz = [n] * (n + 1)
    cur_nz = n
    for idx in range(n - 1, -1, -1):
        if lines[idx].strip():
            cur_nz = idx
        next_nz[idx] = cur_nz

    body_header_by_line = {hdr: key for key, hdr in _ORDERED_SECTION_HEADERS if key != "when_to_use"}
    anchored_w = _find_anchored_when(lines, w_candidates, expected_title, n) if expected_title is not None else None
    if anchored_w is not None:
        _, body_cnt, split = _eval_when_split(lines, anchored_w, next_nz, body_header_by_line, n)
        if body_cnt != 1 or split is None:
            raise BrainError(
                ErrorCode.REVISION_CONFLICT,
                "ambiguous legacy skill markdown; supply all content fields in skill_patch",
            )
        winner = split
    else:
        eval_w = w_candidates[:1] if expected_title is not None and len(w_candidates) == 1 else (
            () if expected_title is not None else w_candidates
        )
        bal_total = 0
        bal_winner: tuple[int, int, int, int, int | None] | None = None
        unbal_total = 0
        unbal_w0_winner: tuple[int, int, int, int, int | None] | None = None
        for idx_pos, w_i in enumerate(eval_w):
            title_bal, body_cnt, split = _eval_when_split(lines, w_i, next_nz, body_header_by_line, n)
            if body_cnt == 0:
                continue
            if title_bal:
                bal_total += body_cnt
                bal_winner = split if bal_total == 1 else None
                if bal_total >= 2:
                    break
            else:
                unbal_total += body_cnt
                if idx_pos == 0 and unbal_total == 1:
                    unbal_w0_winner = split
                else:
                    unbal_w0_winner = None

        if bal_total == 1 and bal_winner is not None and (expected_title is None or unbal_total == 0):
            winner = bal_winner
        elif expected_title is None and bal_total == 0 and unbal_total == 1 and unbal_w0_winner is not None:
            winner = unbal_w0_winner
        else:
            raise BrainError(
                ErrorCode.REVISION_CONFLICT,
                "ambiguous legacy skill markdown; supply all content fields in skill_patch",
            )
    w_0, pr_i, pi_i, v_i, h_i = winner
    out: dict[str, str] = {
        "title": "\n".join(lines[: w_0 - 1])[2:].strip(),
        "when_to_use": "\n".join(lines[w_0 + 1 : pr_i - 1]),
        "procedure": "\n".join(lines[pr_i + 1 : pi_i - 1]),
        "pitfalls": "\n".join(lines[pi_i + 1 : v_i - 1]),
    }
    if h_i is None:
        out["verification"] = "\n".join(lines[v_i + 1 : len(lines)])
    else:
        out["verification"] = "\n".join(lines[v_i + 1 : h_i - 1])
        out["harness_notes"] = "\n".join(lines[h_i + 1 : len(lines)])
    return out


def compute_skill_closure_digest(
    skill_md_bytes: bytes,
    resources: Sequence[tuple[str, bytes]],
) -> tuple[str, int]:
    """Compute canonical closure SHA-256 digest and total byte size across ``SKILL.md`` and resources."""
    total_bytes = len(skill_md_bytes)
    entries: list[tuple[str, str]] = [("SKILL.md", digest_bytes(skill_md_bytes))]
    for relpath, raw in sorted(resources, key=lambda item: item[0]):
        total_bytes += len(raw)
        entries.append((relpath, digest_bytes(raw)))
    if total_bytes > MAX_CLOSURE_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "payload exceeds size limit")
    manifest = "\n".join(f"{name}:{dig}" for name, dig in entries).encode("utf-8")
    return digest_bytes(manifest), total_bytes


@dataclass(frozen=True)
class SkillRef:
    """Restore-immutable full skill revision identity ``(skill_id, revision_epoch, revision, digest)``."""

    skill_id: str
    revision_epoch: int
    revision: int
    digest: str

    def __post_init__(self) -> None:
        require_opaque_id(self.skill_id, label="skill_id")
        require_non_negative_int(self.revision_epoch)
        require_positive_int(self.revision)
        require_sha256_digest(self.digest)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "skill_id": self.skill_id,
            "revision_epoch": self.revision_epoch,
            "revision": self.revision,
            "digest": self.digest,
        }

    def as_tuple(self) -> tuple[str, int, int, str]:
        return (self.skill_id, self.revision_epoch, self.revision, self.digest)

    @classmethod
    def from_dict(cls, raw: Mapping[str, JsonValue]) -> SkillRef:
        if not isinstance(raw, Mapping) or set(raw) != {"skill_id", "revision_epoch", "revision", "digest"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid input")
        return cls(
            skill_id=require_opaque_id(raw["skill_id"], label="skill_id"),
            revision_epoch=require_non_negative_int(raw["revision_epoch"]),
            revision=require_positive_int(raw["revision"]),
            digest=require_sha256_digest(raw["digest"]),
        )
