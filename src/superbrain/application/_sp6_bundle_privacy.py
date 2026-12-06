"""SP1 PrivacyFilter helpers covering outbound public bundle files, paths, and manifest records.

Path privacy enforces SP1 D6 strictly per-input without ad-hoc split-token heuristics or fail-open caps:
- Non-entropy SP1 rules (fixed secret prefixes, credentials, URL userinfo, ``<private>``,
  and blocked paths) are checked in ``O(N)`` across the full path, contiguous ``/``-collapsed
  spans, normalized ``/./`` segments, and unlimited dot-peel extensions via linear trigger and
  blocked-component matching (with exotic multi-wildcard globs failing closed above bounded size).
- Full SP1 policy (including Shannon entropy thresholds) is evaluated on each individual ``/``
  segment alongside extension-stripped segment variants.

Known D6 boundary: manually fragmenting a prefixless secret across ``/`` into sub-threshold
chunks (or diluting it with low-entropy decoy segments) falls outside automated D6 detection and is
mitigated by owner-signed ``HIGH``-risk ``skill_publish`` manifest review.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable, Iterator
from dataclasses import replace

from superbrain.application import _privacy_rules as _pr
from superbrain.application.privacy import PrivacyFilter, _json_bytes_within_cap, _Run, project_manual_submission
from superbrain.core._kernel_workspace import FilterPolicy, blocked_path_components
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.public_bundle import (
    PUBLIC_ARCHIVE_VERSION,
    PUBLIC_MANIFEST_VERSION,
    PublicBundleArchive,
    PublicBundleError,
    PublicFilterFn,
    RejectCode,
)

_MAX_BATCH_ITEMS = 128
_MAX_BATCH_BYTES = 256 * 1024
_MAX_EXT_STRIPS = 4
_MAX_EXOTIC_GLOB_SEGS = 128
_MAX_EXOTIC_GLOB_CHARS = 4096
_WORD_CHAR_RE = re.compile(r"\w")
_FIXED_TRIGGER_RE = re.compile(
    r"github_pat_|gh[pousr]_|sk-|AKIA|ASIA|xox[baprs]-|AIza|eyJ|"
    r"(?i:authorization|proxy-authorization|bearer|basic|token|"
    r"password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|auth[_-]?token|private[_-]?key)"
)
_TOKEN_PREFIX_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_pat_", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("gh", re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}")),
    ("sk-", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("xox", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("AIza", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
)
_JWT_RUN_RE = re.compile(r"[A-Za-z0-9_.-]+")
_AKIA_AT = re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}")
_AUTH_HEADER_AT = re.compile(r"(?i)(?:authorization|proxy-authorization)[ \t]{0,16}[:=][ \t]{0,16}[^\r\n,;]+")
_AUTH_SCHEME_AT = re.compile(r"(?i)(?:bearer|basic|token)[ \t]{1,16}[A-Za-z0-9._~+/=-]{8,}")
_KV_SECRET_AT = re.compile(
    r"(?i)(?:password|passwd|pwd|passphrase|secret|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|auth[_-]?token|private[_-]?key)"
    r"[ \t]{0,16}[=:][ \t]{0,16}(?:\"[^\"\r\n]{0,512}\"|'[^'\r\n]{0,512}'|[^\s;,&]+)"
)


def _fail(err_msg: str, code: ErrorCode = ErrorCode.INVALID_INPUT) -> PublicBundleError:
    return PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, code, err_msg)


def _decode_utf8(raw_bytes: bytes, err_msg: str) -> str:
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _fail(err_msg) from exc


def _utf8_len(text: str, err_msg: str) -> int:
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise _fail(err_msg) from exc


def make_privacy_public_filter(filter_policy: FilterPolicy | None = None) -> PublicFilterFn:
    """Build a fail-closed ``PublicFilterFn`` wired to SP1 ``PrivacyFilter`` (rejects non-UTF-8)."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)

    def apply_filter(raw_bytes: bytes, rel_path: str) -> bytes:
        if type(raw_bytes) is not bytes:
            raise _fail("non-bytes rejected")
        text = _decode_utf8(raw_bytes, "non-utf8 public resource rejected")
        _check_public_path_privacy(privacy, rel_path, policy, path_policy, "privacy filter rejected resource path")
        _apply_strict(privacy, text, policy, "privacy filter rejected resource")
        return raw_bytes

    return apply_filter


def _apply_strict_raw(privacy: PrivacyFilter, payload: JsonValue, policy: FilterPolicy, err_msg: str) -> None:
    try:
        safe = privacy.apply(payload, policy)
    except BrainError as exc:
        raise _fail(err_msg, exc.code) from exc
    if safe.redacted_count > 0 or safe.stripped_keys_count > 0 or safe.value != payload:
        raise _fail(err_msg)


def _has_sp1_eyj(text: str) -> bool:
    if text.count(".") < 2:
        return False
    return any(pos == 0 or _WORD_CHAR_RE.match(text[pos - 1]) is None for pos in _build_eyj_spans(text))


def _contains_eyj(node: object, depth: int = 1) -> bool:
    if depth > _pr.MAX_DEPTH:
        return False
    if type(node) is str:
        return "eyJ" in node
    if type(node) is list:
        return any(_contains_eyj(x, depth + 1) for x in node)
    return type(node) is dict and any(
        (type(k) is str and "eyJ" in k) or _contains_eyj(v, depth + 1) for k, v in node.items()
    )


def _mask_eyj_tree(
    node: JsonValue, run: _Run, policy: FilterPolicy, err_msg: str, extra: list[tuple[str, JsonValue]],
    depth: int = 1, key: str | None = None,
) -> JsonValue:
    if depth > _pr.MAX_DEPTH:
        raise _fail(err_msg)
    if type(node) is str:
        structural = key is not None and key in policy.structural_id_fields
        exempt = structural and _pr._exempt_structural(str(key), node, policy.entropy_min_length)
        if structural and _pr._is_structural_id(node) and exempt:
            return node
        if _utf8_len(node, err_msg) > _pr.MAX_TEXT_BYTES or ("eyJ" in node and _has_sp1_eyj(node)):
            raise _fail(err_msg)
        if run._path_scan and (not node.isascii() or run._path_prefilter.matches(node.lower())) and (
            run._path_token.sub(run._blocked_path, node) != node or run.redacted > 0
        ):
            raise _fail(err_msg)
        if not exempt and (run._entropy(node) != node or run.redacted > 0):
            raise _fail(err_msg)
        return node.replace("eyJ", "eyK") if "eyJ" in node else node
    if type(node) is list:
        if len(node) > _pr.MAX_ARRAY_ITEMS:
            raise _fail(err_msg)
        return [_mask_eyj_tree(x, run, policy, err_msg, extra, depth + 1) for x in node]
    if type(node) is dict:
        if len(node) > _pr.MAX_OBJECT_KEYS:
            raise _fail(err_msg)
        out: dict[str, JsonValue] = {}
        for k, v in node.items():
            if type(k) is not str or run._sensitive_key(k):
                raise _fail(err_msg)
            mk = _mask_eyj_tree(k, run, policy, err_msg, extra, depth)
            mv = _mask_eyj_tree(v, run, policy, err_msg, extra, depth + 1, k)
            if type(mk) is not str:
                raise _fail(err_msg)
            if mk in out:
                extra.append((mk, mv))
            else:
                out[mk] = mv
        return out
    return node


def _apply_strict(privacy: PrivacyFilter, payload: JsonValue, policy: FilterPolicy, err_msg: str) -> None:
    if not _contains_eyj(payload):
        _apply_strict_raw(privacy, payload, policy, err_msg)
        return
    if not policy.manual_submission and project_manual_submission(payload, policy) != payload:
        raise _fail(err_msg)
    run = _Run(policy, privacy._monotonic_ns, None)
    extra: list[tuple[str, JsonValue]] = []
    masked = _mask_eyj_tree(payload, run, policy, err_msg, extra)
    masked_pol = replace(policy, blocked_path_patterns=(), sensitive_keys=frozenset(),
                         entropy_min_length=4096, entropy_min_bits=8.0, manual_submission=True)
    _apply_strict_raw(privacy, masked, masked_pol, err_msg)
    if extra:
        try:
            run._measure(payload, 1)
        except (_pr._Reject, UnicodeError) as exc:
            raise _fail(err_msg) from exc
        for mk, mv in extra:
            _apply_strict_raw(privacy, {mk: mv}, masked_pol, err_msg)
        if not _json_bytes_within_cap(payload, _pr.MAX_TOTAL_BYTES):
            raise _fail(err_msg)


def _apply_strict_str_batches(privacy: PrivacyFilter, items: Iterable[str], policy: FilterPolicy, err_msg: str) -> None:
    batch: list[JsonValue] = []
    cur_bytes = 0
    for item in items:
        item_bytes = _utf8_len(item, err_msg) + 4
        if batch and (len(batch) >= _MAX_BATCH_ITEMS or cur_bytes + item_bytes > _MAX_BATCH_BYTES):
            _apply_strict(privacy, batch, policy, err_msg)
            batch, cur_bytes = [], 0
        batch.append(item)
        cur_bytes += item_bytes
    if batch:
        _apply_strict(privacy, batch, policy, err_msg)


def _segment_entropy_variants(segs: list[str]) -> list[str]:
    """Return deduplicated path segments plus extension-stripped variants across all segments."""
    out: dict[str, None] = {}
    for seg in segs:
        if seg:
            out[seg] = None
        if "." in seg:
            head = seg
            for _ in range(_MAX_EXT_STRIPS):
                head, dot, _ext = head.rpartition(".")
                if not (dot and head):
                    break
                out[head] = None
            for part in seg.split("."):
                if part:
                    out[part] = None
    return list(out)


def _has_glob_meta(pat: str) -> bool:
    return any(ch in pat for ch in ("*", "?", "["))


def _classify_comp(pat: str) -> tuple[str, str, str]:
    norm = re.sub(r"\*+", "*", pat)
    if norm == "*":
        return ("star", "", "")
    if not _has_glob_meta(norm):
        return ("lit", norm, "")
    if norm.startswith("*") and not _has_glob_meta(norm[1:]):
        return ("suf", norm[1:], "")
    if norm.endswith("*") and not _has_glob_meta(norm[:-1]):
        return ("pre", norm[:-1], "")
    if norm.startswith("*") and norm.endswith("*") and len(norm) > 2 and not _has_glob_meta(norm[1:-1]):
        return ("sub", norm[1:-1], "")
    if norm.count("*") == 1 and "?" not in norm and "[" not in norm:
        pre, _, suf = norm.partition("*")
        return ("pre_suf", pre, suf)
    return ("glob", norm, "")


def _match_blocked_linear(segs: list[str], policy: FilterPolicy) -> bool:
    """Linear-time ``blocked_path_patterns`` matcher with unlimited dot-peels (fails closed on exotic globs)."""
    if not segs or not policy.blocked_path_patterns:
        return False
    n = len(segs)
    lows = [s.lower() for s in segs]
    joined = "".join(lows)
    total = len(joined)
    starts, ends = [0] * n, [0] * n
    end_to_next: dict[int, int] = {}
    seg_at = [0] * (total + 1)
    off = 0
    for idx, seg in enumerate(lows):
        starts[idx] = off
        nxt = off + len(seg)
        ends[idx] = nxt
        end_to_next[nxt] = idx + 1
        for pos in range(off + 1, nxt + 1):
            seg_at[pos] = idx
        off = nxt

    def is_final_end(pos: int) -> bool:
        return 0 < pos <= total and (pos in end_to_next or (pos < total and joined[pos] == "."))

    for pat in policy.blocked_path_patterns:
        chain = blocked_path_components(pat)
        if not chain:
            continue
        kinds = [_classify_comp(comp) for comp in chain]
        reachable: set[int] = set(range(n))
        for ci, (kind, arg, arg2) in enumerate(kinds):
            if not reachable:
                break
            is_last = ci == len(kinds) - 1
            nxt_reach: set[int] = set()
            if kind == "star":
                if valid := [seg_i for seg_i in reachable if seg_i < n]:
                    if is_last:
                        return True
                    nxt_reach = set(range(min(valid) + 1, n + 1))
            elif kind == "lit":
                alen = len(arg)
                for seg_i in reachable:
                    if seg_i < n and joined.startswith(arg, starts[seg_i]):
                        ep = starts[seg_i] + alen
                        if is_last:
                            if is_final_end(ep):
                                return True
                        elif ep in end_to_next:
                            nxt_reach.add(end_to_next[ep])
            elif kind == "pre":
                alen = len(arg)
                min_s = next((i for i in sorted(reachable) if i < n and joined.startswith(arg, starts[i])), None)
                if min_s is not None:
                    if is_last:
                        return True
                    ep = starts[min_s] + alen
                    first_j = seg_at[ep] if ep > starts[min_s] else min_s
                    nxt_reach = set(range(first_j + 1, n + 1))
            elif kind == "suf":
                alen = len(arg)
                valid = [seg_i for seg_i in reachable if seg_i < n]
                if valid:
                    cur = starts[min(valid)]
                    while (hit := joined.find(arg, cur)) != -1:
                        ep = hit + alen
                        if is_last:
                            if is_final_end(ep):
                                return True
                        elif ep in end_to_next:
                            nxt_reach.add(end_to_next[ep])
                        cur = hit + 1
            elif kind == "sub":
                alen = len(arg)
                valid = [seg_i for seg_i in reachable if seg_i < n]
                if valid and (hit := joined.find(arg, starts[min(valid)])) != -1:
                    if is_last:
                        return True
                    nxt_reach = set(range(seg_at[hit + alen] + 1, n + 1))
            elif kind == "pre_suf":
                alen, a2len = len(arg), len(arg2)
                min_s = next((i for i in sorted(reachable) if i < n and joined.startswith(arg, starts[i])), None)
                if min_s is not None:
                    cur = starts[min_s] + alen
                    while (hit := joined.find(arg2, cur)) != -1:
                        ep = hit + a2len
                        if is_last:
                            if is_final_end(ep):
                                return True
                        elif ep in end_to_next:
                            nxt_reach.add(end_to_next[ep])
                        cur = hit + 1
            else:
                if n > _MAX_EXOTIC_GLOB_SEGS or total > _MAX_EXOTIC_GLOB_CHARS:
                    return True
                for seg_i in reachable:
                    if seg_i >= n:
                        continue
                    for end_i in range(seg_i + 1, n + 1):
                        if fnmatch.fnmatchcase(joined[starts[seg_i]:ends[end_i - 1]], arg):
                            if is_last:
                                return True
                            nxt_reach.add(end_i)
                        elif is_last and "." in lows[end_i - 1]:
                            dot_p = joined.find(".", starts[end_i - 1], ends[end_i - 1])
                            while dot_p != -1:
                                if dot_p > starts[seg_i] and fnmatch.fnmatchcase(joined[starts[seg_i]:dot_p], arg):
                                    return True
                                dot_p = joined.find(".", dot_p + 1, ends[end_i - 1])
            reachable = nxt_reach
    return False


def _build_eyj_spans(joined: str) -> dict[int, int]:
    """Map every valid SP1 JWT start offset in ``joined`` to its match end in strictly ``O(N)`` time."""
    spans: dict[int, int] = {}
    for run in _JWT_RUN_RE.finditer(joined):
        s, e = run.start(), run.end()
        if joined.count(".", s, e) < 2 or "eyJ" not in joined[s:e]:
            continue
        parts = joined[s:e].split(".")
        starts = [s]
        for part in parts[:-1]:
            starts.append(starts[-1] + len(part) + 1)
        for j in range(len(parts) - 2):
            p0, p1, p2 = parts[j], parts[j + 1], parts[j + 2]
            if len(p1) < 4 or len(p2) < 4 or "eyJ" not in p0:
                continue
            p0_base, p0_end, end2 = starts[j], starts[j] + len(p0), starts[j + 2] + len(p2)
            idx = 0
            while (hit := p0.find("eyJ", idx)) != -1:
                if p0_end - (p0_base + hit) >= 7:
                    spans[p0_base + hit] = end2
                idx = hit + 1
    return spans


def _iter_trigger_snippets(segs: list[str]) -> Iterator[str]:
    """Yield SP1-exact trigger substrings lazily in ``O(N)`` without casefold or shadowing drift."""
    if not segs:
        return
    joined = "".join(segs)
    total = len(joined)
    start_set, end_set, off = set(), set(), 0
    for seg in segs:
        start_set.add(off)
        off += len(seg)
        end_set.add(off)
    seen: set[str] = set()
    eyj_spans: dict[int, int] | None = None
    cursor = 0
    while (match := _FIXED_TRIGGER_RE.search(joined, cursor)) is not None:
        pos = match.start()
        cursor = pos + 1
        if pos not in start_set and pos > 0 and _WORD_CHAR_RE.match(joined[pos - 1]) is not None:
            continue
        tok = match.group(0)
        snip = ""
        if tok in ("AKIA", "ASIA"):
            if (
                pos + 20 <= total
                and (pos + 20 in end_set or _WORD_CHAR_RE.match(joined[pos + 20]) is None)
                and _AKIA_AT.match(joined, pos) is not None
            ):
                snip = joined[pos:pos + 20]
        elif tok == "eyJ":
            eyj_spans = eyj_spans if eyj_spans is not None else _build_eyj_spans(joined)
            if (end_pos := eyj_spans.get(pos)) is not None:
                snip = joined[pos:end_pos]
        elif (pref_rx := next((rx for pfx, rx in _TOKEN_PREFIX_RES if tok.startswith(pfx)), None)) is not None:
            if (tok_m := pref_rx.match(joined, pos)) is not None:
                snip = tok_m.group(0)
        elif (tok_m := (_AUTH_HEADER_AT.match(joined, pos) or _AUTH_SCHEME_AT.match(joined, pos)
                        or _KV_SECRET_AT.match(joined, pos))) is not None:
            snip = tok_m.group(0)
        if snip and snip not in seen:
            seen.add(snip)
            yield snip


def _check_public_path_privacy(
    privacy: PrivacyFilter, path: str, policy: FilterPolicy, path_policy: FilterPolicy, err_msg: str,
) -> None:
    """Validate one public path in ``O(N)`` using SP1 structural/component rules + per-segment entropy."""
    if not isinstance(path, str) or any("\ud800" <= ch <= "\udfff" for ch in path):
        raise _fail(err_msg)
    raw_segs = [seg for seg in path.split("/") if seg]
    norm_segs = [seg for seg in raw_segs if seg != "."]

    if _match_blocked_linear(norm_segs, policy):
        raise PublicBundleError(RejectCode.PRIVACY_FILTER_REJECTED, ErrorCode.INVALID_INPUT, err_msg)

    joined = "".join(norm_segs)
    if "<" in joined or "-----BEGIN " in joined:
        _apply_strict(privacy, joined, replace(path_policy, blocked_path_patterns=()), err_msg)

    def _iter_non_ent() -> Iterator[str]:
        seen_ne: set[str] = {path} if path else set()
        if path:
            yield path
        for src in (norm_segs, raw_segs) if len(norm_segs) != len(raw_segs) else (norm_segs,):
            for snip in _iter_trigger_snippets(src):
                if snip not in seen_ne:
                    seen_ne.add(snip)
                    yield snip

    _apply_strict_str_batches(privacy, _iter_non_ent(), path_policy, err_msg)
    if seg_vars := _segment_entropy_variants(norm_segs):
        _apply_strict_str_batches(privacy, seg_vars, policy, err_msg)


def assert_archive_privacy_clean(archive: PublicBundleArchive, filter_policy: FilterPolicy | None = None) -> None:
    """Enforce ``PrivacyFilter`` over all manifest metadata fields, paths, and archive files."""
    policy, privacy = filter_policy if filter_policy is not None else FilterPolicy(), PrivacyFilter()
    path_policy = replace(policy, entropy_min_length=4096, entropy_min_bits=8.0)
    manifest = archive.manifest
    if manifest.manifest_version != PUBLIC_MANIFEST_VERSION or archive.archive_version != PUBLIC_ARCHIVE_VERSION:
        raise _fail("unexpected bundle format version")

    meta_err, path_err = "privacy filter rejected manifest metadata", "privacy filter rejected manifest paths"
    seq_meta: JsonValue = {"bundle_sequence": manifest.bundle_sequence, "bundle_license": manifest.bundle_license}
    _apply_strict(privacy, seq_meta, policy, meta_err)
    for s in manifest.skills:
        s_meta: JsonValue = {"public_name": s.public_id.public_name, "license_spdx": s.license_spdx,
                             "bundle_digest": s.public_id.bundle_digest, "summary": s.summary}
        _apply_strict(privacy, s_meta, policy, meta_err)
        for r in s.resources:
            r_meta: JsonValue = {"sha256": r.sha256, "size_bytes": r.size_bytes,
                                 "license_spdx": r.license_spdx, "attribution": r.attribution}
            _apply_strict(privacy, r_meta, policy, meta_err)
    _apply_strict(privacy, manifest.published_at, path_policy, path_err)
    _check_public_path_privacy(privacy, manifest.target_destination, policy, path_policy, path_err)
    for rev in manifest.revocations:
        rev_meta: JsonValue = {"public_name": rev.public_id.public_name, "reason_code": rev.reason_code.value,
                               "bundle_digest": rev.public_id.bundle_digest}
        _apply_strict(privacy, rev_meta, policy, meta_err)
        _apply_strict(privacy, rev.revoked_at, path_policy, path_err)

    ordered_paths = list(dict.fromkeys((*(r.bundle_path for s in manifest.skills for r in s.resources),
                                        *(f.bundle_path for f in archive.files))))
    seen_paths = set(ordered_paths)
    for bp in ordered_paths:
        _check_public_path_privacy(privacy, bp, policy, path_policy, path_err)
        if bp.startswith("skills/") and len(parts := bp.split("/", 2)) == 3 and parts[2] not in seen_paths:
            seen_paths.add(parts[2])
            _check_public_path_privacy(privacy, parts[2], policy, path_policy, path_err)

    for bf in archive.files:
        _apply_strict(privacy, _decode_utf8(bf.content_bytes, "non-utf8 public bundle file"),
                      policy, "privacy filter rejected bundle file")
