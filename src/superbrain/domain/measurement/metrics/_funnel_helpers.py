"""Work-context redaction, deduplication, and principal-bound patch attribution helpers for SP6 funnel metrics."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from typing import TypeVar

import superbrain.domain.measurement.metrics.models as m
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import ResourceDigest

WorkCtx = tuple[str, str, str, str, str]
SlicePKey = tuple[str, str, str, str]
NomCtxKey = tuple[str, tuple[str, int, int, str], str, str, str, str]
BindKey = tuple[str, str, str, str, str, str, tuple[str, int, int, str]]
_T = TypeVar("_T")
_K = TypeVar("_K")


@dataclass
class SliceAcc:
    sel_d: set[str] = field(default_factory=set)
    sel_t: set[str] = field(default_factory=set)
    rules_d: set[str] = field(default_factory=set)
    jev_d: set[str] = field(default_factory=set)
    srv_d: set[str] = field(default_factory=set)
    srv_t: set[str] = field(default_factory=set)
    ack_d: set[str] = field(default_factory=set)
    ack_t: set[str] = field(default_factory=set)
    ack_tp: set[tuple[str, str]] = field(default_factory=set)
    ack_seqs: dict[tuple[str, str], list[int | None]] = field(default_factory=dict)
    clm_d: set[tuple[str, str]] = field(default_factory=set)
    clm_t: set[str] = field(default_factory=set)
    obs_d: set[str] = field(default_factory=set)
    obs_t: set[str] = field(default_factory=set)
    p_ack: set[str] = field(default_factory=set)
    p_no: set[str] = field(default_factory=set)
    explicit: int = 0
    blocked: int = 0
    local_match: int = 0


def ack_rank_key(ack: m.SkillReadAckRecord) -> tuple[int, int, str]:
    """Return deterministic rank key for canonical ReadAck selection (earliest sequence first)."""
    return (0, ack.event_seq, ack.ack_id) if ack.event_seq is not None else (1, 0, ack.ack_id)


def dedup_by_key(items: Sequence[_T], key_fn: Callable[[_T], _K], label: str) -> tuple[dict[_K, _T], int]:
    """Deduplicate ``items`` by ``key_fn``, failing closed on conflicting duplicates."""
    out: dict[_K, _T] = {}
    dups = 0
    for item in items:
        k = key_fn(item)
        if (prev := out.get(k)) is None:
            out[k] = item
        elif prev != item:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, f"conflicting duplicate {label}")
        else:
            dups += 1
    return out, dups


def res_key(items: tuple[ResourceDigest, ...]) -> tuple[tuple[str, str], ...]:
    """Return canonical sorted ``(name, digest)`` key for resource comparisons."""
    return tuple(sorted((r.name, r.digest) for r in items))


def is_redacted_in_work_ctx(
    skill_id: str,
    ctx: WorkCtx,
    delivery_id: str | None,
    *,
    redacted_by_delivery: Mapping[str, frozenset[str]],
    redacted_by_work_ctx: Mapping[WorkCtx, AbstractSet[str]],
    work_ctx_by_delivery: Mapping[str, WorkCtx] | None = None,
) -> bool:
    """Return True iff ``skill_id`` is redacted for explicit same-context ``work`` delivery or ``ctx``."""
    if delivery_id is not None and (work_ctx_by_delivery is None or work_ctx_by_delivery.get(delivery_id) == ctx):
        return skill_id in redacted_by_delivery.get(delivery_id, ())
    return skill_id in redacted_by_work_ctx.get(ctx, ())


def patch_allowed_and_acked(
    p_ev: m.SkillPatchEventRecord,
    *,
    ack_tp: AbstractSet[tuple[str, str]],
    ack_seqs: Mapping[tuple[str, str], Sequence[int | None]] | None = None,
    redacted_by_work_ctx: Mapping[WorkCtx, AbstractSet[str]],
    valid_nom_ctx_refs: AbstractSet[NomCtxKey],
    work_principals_by_slice: Mapping[SlicePKey, AbstractSet[str]],
) -> tuple[bool, bool]:
    """Return ``(allowed, credited_after_read_ack)`` respecting principal, redaction, and event_seq order."""
    pk = p_ev.base_ref.key()
    if p_ev.principal_id is not None:
        p_ctx: WorkCtx = (p_ev.task_id, p_ev.principal_id, p_ev.repo_id, p_ev.harness_id, p_ev.os_name)
        red_t: AbstractSet[str] = redacted_by_work_ctx.get(p_ctx, frozenset())
        exempted = (p_ev.task_id, pk, p_ev.principal_id, p_ev.repo_id, p_ev.harness_id, p_ev.os_name) in (
            valid_nom_ctx_refs
        )
        tp_key: tuple[str, str] | None = (p_ev.task_id, p_ev.principal_id)
    else:
        pids = work_principals_by_slice.get((p_ev.task_id, p_ev.repo_id, p_ev.harness_id, p_ev.os_name), frozenset())
        red_union: set[str] = set()
        for pid in pids:
            red_union.update(
                redacted_by_work_ctx.get(
                    (p_ev.task_id, pid, p_ev.repo_id, p_ev.harness_id, p_ev.os_name), frozenset()
                )
            )
        red_t = red_union
        only_pid = next(iter(pids)) if len(pids) == 1 else None
        exempted = only_pid is not None and (
            p_ev.task_id, pk, only_pid, p_ev.repo_id, p_ev.harness_id, p_ev.os_name
        ) in valid_nom_ctx_refs
        tp_key = (p_ev.task_id, only_pid) if only_pid is not None else None
    has_ack = tp_key is not None and tp_key in ack_tp
    seqs = (ack_seqs or {}).get(tp_key, ()) if tp_key is not None else ()
    if has_ack and p_ev.event_seq is not None and any(s is not None for s in seqs):
        has_ack = any(s is not None and s < p_ev.event_seq for s in seqs)
    if p_ev.target_ref.skill_id in red_t or (p_ev.base_ref.skill_id in red_t and not exempted):
        return False, False
    return True, has_ack
