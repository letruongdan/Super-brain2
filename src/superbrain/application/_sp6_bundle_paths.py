"""Linear-time SP1 ``blocked_path_patterns`` glob matcher for outbound public bundle paths."""

from __future__ import annotations

import fnmatch
import re

from superbrain.core._kernel_workspace import FilterPolicy, blocked_path_components

_MAX_EXOTIC_GLOB_SEGS = 128
_MAX_EXOTIC_GLOB_CHARS = 4096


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
