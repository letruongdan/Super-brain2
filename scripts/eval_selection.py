"""Measure offline how well skills are chosen for a task (SP5 step 6; spec 9, 12.2, 12.4, O5).

Read only: it runs the selector the daemon uses on files, never on a store, and changes no default. The report holds
counts, digests and case ids, no skill text, because the real skills stay on the owner's computer.

    python -m scripts.eval_selection --pool pool.json --cases cases.json --labels labels.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import shlex
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from superbrain.core.kernel import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.domain.selection.local import (
    DEFAULT_CONTEXT_BUDGET_TOKENS,
    LocalSelectionResult,
    SkillCandidate,
    select_local,
)
from superbrain.domain.skills.model import truncate_l0_summary

RETURN_COUNTS = (5, 10, 15, 20)
CAPS = (40, 70, 100, 200)
_OWNER, _REPO = "owner", "repo"


def _candidate(skill: Mapping[str, str], number: int, rank: int) -> SkillCandidate:
    return SkillCandidate(
        ref=SkillRef(skill_id=f"01a00000-0000-7000-8000-{number:012d}", revision_epoch=1, revision=1,
                     digest="sha256:" + "0" * 64),
        family_id=skill["id"], variant_id="default", is_head=True, is_owner_default=True, scope=SkillScope.OWNER,
        repo_id=None, owner_id=_OWNER, status=SkillStatus.ACTIVE, quarantined=False, revoked=False,
        source=SkillSource.CATALOG_IMPORTED, promoted=False, required_capabilities=(), title=skill["name"],
        summary=truncate_l0_summary(skill["description"]), tags=(), recency_rank=rank,
    )


def _pools(
    skills: Sequence[Mapping[str, str]], needed: set[str], size: int, orders: int
) -> Iterable[list[SkillCandidate]]:
    """``orders`` pools of ``size``: every right skill, random others, in a random order of creation."""
    numbered = list(enumerate(skills, start=1))
    right = [item for item in numbered if item[1]["id"] in needed]
    others = [item for item in numbered if item[1]["id"] not in needed]
    if len(right) > size:
        raise ValueError("the pool is smaller than the number of right skills")
    for seed in range(orders):
        rng = random.Random(seed)
        chosen = right + rng.sample(others, min(size - len(right), len(others)))
        rng.shuffle(chosen)
        yield [_candidate(skill, number, rank) for rank, (number, skill) in enumerate(chosen, start=1)]


def _choose(pool: Sequence[SkillCandidate], query: str, cap: int, count: int, budget: int) -> LocalSelectionResult:
    return select_local(skills=pool, owner_id=_OWNER, repo_id=_REPO, query=query, context_budget_tokens=budget,
                        max_skills=count, candidate_cap_skills=cap)


def _text(task: Mapping[str, str], language: str) -> str:
    """``vi+en`` is the request in Vietnamese and again in English, as the tools ask agents to write it."""
    return " ".join(task[part] for part in language.split("+"))


def measure(
    skills: Sequence[Mapping[str, str]], tasks: Sequence[Mapping[str, str]], labels: Mapping[str, Mapping[str, Any]],
    *, language: str, pool_size: int, cap: int, orders: int, budget: int = DEFAULT_CONTEXT_BUDGET_TOKENS,
) -> dict[str, Any]:
    """Counts per order of the pool; ``worst`` is the least favourable order. ``found``, ``first`` and ``offered``
    ignore the budget; ``cut`` counts the requests whose list the budget shortened. Only ``best`` labels are counted:
    ``ok`` is the judges' note that a skill would not be wrong."""
    matched = [task for task in tasks if labels[task["id"]]["best"]]
    unmatched = [task for task in tasks if not labels[task["id"]]["best"]]
    needed = {skill for label in labels.values() for skill in label["best"]}
    dropped, first, offered, times = [], [], [], []
    found: dict[int, list[int]] = {count: [] for count in RETURN_COUNTS}
    cut: dict[int, list[int]] = {count: [] for count in RETURN_COUNTS}
    for pool in _pools(skills, needed, pool_size, orders):
        family = {candidate.ref: candidate.family_id for candidate in pool}
        here = {"dropped": 0, "first": 0, "offered": 0}
        found_here, cut_here = dict.fromkeys(RETURN_COUNTS, 0), dict.fromkeys(RETURN_COUNTS, 0)
        for task in (*matched, *unmatched):
            started = time.perf_counter()
            whole = _choose(pool, _text(task, language), cap, max(RETURN_COUNTS), sys.maxsize)
            times.append((time.perf_counter() - started) * 1000)
            ranked = [candidate.family_id for candidate in whole.skills]
            best = set(labels[task["id"]]["best"])
            for count in RETURN_COUNTS:
                cut_here[count] += _choose(pool, _text(task, language), cap, count, budget).truncated
                found_here[count] += bool(best & set(ranked[:count]))
            if best:
                here["dropped"] += not best & {family[ref] for ref in whole.pre_scoring_skill_refs}
                here["first"] += bool(ranked) and ranked[0] in best
            else:
                here["offered"] += bool(ranked)
        dropped.append(here["dropped"])
        first.append(here["first"])
        offered.append(here["offered"])
        for count in RETURN_COUNTS:
            found[count].append(found_here[count])
            cut[count].append(cut_here[count])
    return {
        "language": language, "pool_size": min(pool_size, len(skills)), "cap": cap, "orders": orders,
        "with_a_match": len(matched), "without_a_match": len(unmatched),
        "dropped_worst": max(dropped), "dropped_mean": round(sum(dropped) / orders, 2),
        "found_worst": {count: min(values) for count, values in found.items()},
        "found_mean": {count: round(sum(values) / orders, 2) for count, values in found.items()},
        "first_worst": min(first), "first_mean": round(sum(first) / orders, 2),
        "offered_without_a_match_worst": max(offered),
        "cut_worst": {count: max(values) for count, values in cut.items()},
        "p95_ms": round(p95(times), 3),
    }


def p95(times: Sequence[float]) -> float:
    """The smallest time that at least 95 % of ``times`` do not exceed."""
    return sorted(times)[(95 * len(times) + 99) // 100 - 1]


def smallest_return_count(found: Mapping[int, int]) -> int:
    """The shortest list that finds at most one task fewer than the longest one."""
    return min(count for count, tasks in found.items() if tasks >= found[max(found)] - 1)


def usefulness(seen: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per lesson revision: judged tasks with evidence that it helped. A task counts once, however often it was
    retried; one with no evidence, or with evidence both ways, is missing and not judged (spec 12.4)."""
    verdicts: dict[str, dict[str, set[bool]]] = {}
    for item in seen:
        task = verdicts.setdefault(item["revision"], {}).setdefault(item["task"], set())
        if item["useful"] is not None:
            task.add(item["useful"])
    out = {}
    for revision, tasks in verdicts.items():
        judged = [next(iter(said)) for said in tasks.values() if len(said) == 1]
        out[revision] = {
            "useful": sum(judged), "judged": len(judged), "missing": len(tasks) - len(judged),
            "rate": f"{sum(judged)}/{len(judged)}" if judged else "unknown",
        }
    return out


_ENVIRONMENT = re.compile(
    r"command not found|is not recognized|No module named|invalid option|unknown option|unrecognized argument"
    r"|externally-managed-environment|Unsupported URL Type|UNKNOWN_FILE_EXTENSION|PermissionError|Permission denied",
    re.IGNORECASE,
)
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _parts(command: str) -> tuple[str, list[str]]:
    """The tool, and what it was asked to do. The value of a ``--name=value`` option says how, not what."""
    try:
        words = shlex.split(command)
    except ValueError:
        return "", []
    while words and _ASSIGNMENT.match(words[0]):
        words = words[1:]
    return (words[0], [re.sub(r"^(--[^=]+)=.*", r"\1", word) for word in words[1:]]) if words else ("", [])


def _same_job(before: str, after: str) -> bool:
    tool, asked = _parts(before)
    other, rest = _parts(after)
    if len(tool) < 3 or not asked or before == after or rest[-len(asked):] != asked:
        return False
    runner = [other, *rest[: -len(asked)]]
    return any(tool in word or (len(word) >= 3 and word in tool) for word in runner)


def shows_environment_lesson(steps: Sequence[Mapping[str, str]]) -> bool:
    """A command failed because of how it was run, and the very next one did the same job another way and passed."""
    return any(
        before["result"] == "failed" and after["result"] == "passed"
        and _ENVIRONMENT.search(before["message"]) is not None and _same_job(before["do"], after["do"])
        for before, after in zip(steps, steps[1:], strict=False)
    )


def _environment(chains: Sequence[Mapping[str, Any]], labels: Mapping[str, bool]) -> dict[str, Any]:
    said = {chain["id"]: shows_environment_lesson(chain["steps"]) for chain in chains}
    expected = [chain for chain, lesson in labels.items() if lesson]
    wrong = [chain for chain, lesson in said.items() if lesson and not labels[chain]]
    missed = [chain for chain in expected if not said[chain]]
    return {"right": len(expected) - len(missed), "wrong": len(wrong), "expected": len(expected),
            "not_expected": len(labels) - len(expected), "missed_ids": missed, "wrong_ids": wrong}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    for name in ("pool", "cases", "labels"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--orders", type=int, default=20)
    args = parser.parse_args(argv)
    raw = {name: getattr(args, name).read_bytes() for name in ("pool", "cases", "labels")}
    skills, cases, labels = (json.loads(raw[name]) for name in ("pool", "cases", "labels"))
    skills = skills["skills"]
    for kind, items in (("skills", skills), ("tasks", cases["tasks"]), ("chains", cases["chains"])):
        if len({item["id"] for item in items}) != len(items):
            parser.error(f"an id is used twice in the {kind}")
    known = {skill["id"] for skill in skills}
    for kind in ("tasks", "chains"):
        if {case["id"] for case in cases[kind]} != set(labels[kind]):
            parser.error(f"the labels do not cover exactly the {kind}")
    if any(not set(label["best"]) | set(label["ok"]) <= known for label in labels["tasks"].values()):
        parser.error("a label names a skill that is not in the pool")
    if args.orders < 1:
        parser.error("--orders must be at least 1")

    rows = []
    for size in sorted({min(size, len(skills)) for size in (40, 70, len(skills))}):
        for cap in [cap for cap in CAPS if cap < size] + [min(cap for cap in (*CAPS, len(skills)) if cap >= size)]:
            for language in ("en", "vi", "vi+en"):
                row = measure(skills, cases["tasks"], labels["tasks"], language=language, pool_size=size, cap=cap,
                              orders=args.orders)
                row["smallest_return_count"] = smallest_return_count(row["found_worst"])
                rows.append(row)
    print(json.dumps({
        "digests": {name: "sha256:" + hashlib.sha256(data).hexdigest() for name, data in raw.items()},
        "selection": rows,
        "environment": _environment(cases["chains"], labels["chains"]),
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
