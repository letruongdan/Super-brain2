"""Shared pure fail-closed type, schema, immutability, and boundary guards for SP6 public bundles."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from types import MappingProxyType
from typing import Any, TypeVar

from superbrain.core.errors import BrainError, ErrorCode

_K = TypeVar("_K")
_V = TypeVar("_V")


def no_surrogates(value: str) -> bool:
    """Return True iff ``value`` contains no UTF-16 surrogate code points."""
    return not any("\ud800" <= ch <= "\udfff" for ch in value)


def revalidate_all(*collections: Iterable[Any]) -> None:
    """Invoke ``__post_init__`` on every item in the supplied validated collections."""
    for items in collections:
        for item in items:
            item.__post_init__()


def require_schema_version(value: object, expected: int = 2, *, label: str = "schema_version") -> int:
    """Enforce exact strict-int schema version (rejecting floats like ``2.0`` and booleans)."""
    if type(value) is not int or value != expected:
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, f"unsupported {label}")
    return value


def freeze_mapping(mapping: Mapping[_K, _V]) -> Mapping[_K, _V]:
    """Return an immutable ``MappingProxyType`` over a shallow copy of ``mapping``."""
    return MappingProxyType(dict(mapping))


def require_callable(fn: object, *, label: str) -> Callable[..., Any]:
    """Reject non-callable callback/hook inputs with structured ``INVALID_INPUT``."""
    if not callable(fn):
        raise BrainError(ErrorCode.INVALID_INPUT, f"{label} must be callable")
    return fn


def require_optional_callable(fn: object | None, *, label: str) -> Callable[..., Any] | None:
    """Reject non-None, non-callable optional hooks with ``INVALID_INPUT``."""
    return None if fn is None else require_callable(fn, label=label)


def require_aware_datetime(value: object, *, label: str = "datetime") -> datetime:
    """Validate that ``value`` is a timezone-aware ``datetime`` before ordered comparisons."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise BrainError(ErrorCode.INVALID_INPUT, f"{label} must be a timezone-aware datetime")
    return value


def require_non_str_sequence(value: object, *, label: str) -> Sequence[Any]:
    """Validate a non-string/bytes/memoryview ``Sequence``."""
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    return value


def require_str_tokens(tokens: object, *, label: str = "forbidden_tokens") -> tuple[str, ...]:
    """Validate a non-string/bytes ``Iterable`` of valid ``str`` tokens without surrogates or NUL."""
    if not isinstance(tokens, Iterable) or isinstance(tokens, (str, bytes, bytearray, memoryview, Mapping)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    out: list[str] = []
    for tok in tokens:
        if not isinstance(tok, str) or "\x00" in tok or not no_surrogates(tok):
            raise BrainError(ErrorCode.INVALID_INPUT, f"invalid token in {label}")
        out.append(tok)
    return tuple(out)


def status_evidence_rank(status_value: str) -> int:
    """Rank export intent status progression for monotone restore merge."""
    if status_value == "unemitted_withdrawn":
        return 0
    if status_value == "maybe_exported":
        return 1
    if status_value == "exported":
        return 2
    raise BrainError(ErrorCode.INVALID_INPUT, "invalid export intent status")


def repo_policies_regressed(live_policies: Mapping[str, Any], backup_policies: Mapping[str, Any]) -> bool:
    """Return True if restoring backup alone would re-enable egress or re-introduce dropped repo policies."""
    for rid, bkp_p in backup_policies.items():
        live_p = live_policies.get(rid)
        if live_p is None:
            if bkp_p.provider_egress or bkp_p.public_export_allowed:
                return True
        elif (bkp_p.provider_egress and not live_p.provider_egress) or (
            bkp_p.public_export_allowed and not live_p.public_export_allowed
        ):
            return True
    return any(rid not in backup_policies for rid in live_policies)


def o1_policy_regressed(live_o1: Any, backup_o1: Any) -> bool:
    """Return True if warm restore backup O1 licensing state diverges from or weakens live O1 policy."""
    return bool(live_o1 != backup_o1)


def validate_export_intent_state_closure(
    status_value: str, skills: Sequence[Any], completed_at: str | None,
) -> None:
    """Enforce status, timestamp, and non-empty skills closure uniformly across commit, migration, and restore."""
    ok = (
        (completed_at is None and not skills) if status_value == "unemitted_withdrawn"
        else ((completed_at is None and bool(skills)) if status_value == "maybe_exported"
              else (completed_at is not None and bool(skills)) if status_value == "exported" else False)
    )
    if not ok:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid export intent completion or skills closure mismatch")


def _index_intents_by_sequence(intents: Mapping[str, Any]) -> dict[int, Any]:
    by_seq: dict[int, Any] = {}
    for eid, rec in intents.items():
        rec.validate_header()
        if rec.export_id != eid:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "export_intent key mismatch on restore")
        if rec.bundle_sequence in by_seq:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence across restored export_intents")
        by_seq[rec.bundle_sequence] = rec
    return by_seq


def _merge_same_seq_intents(live_r: Any, bkp_r: Any, seq: int) -> Any:
    if live_r.export_id != bkp_r.export_id:
        pair = {(live_r.export_id, live_r.status.value), (bkp_r.export_id, bkp_r.status.value)}
        if pair == {(f"reconciled-unemitted-seq-{seq}", "unemitted_withdrawn"), (f"reconciled-seq-{seq}", "exported")}:
            return live_r if live_r.status.value == "exported" else bkp_r
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence across restored export_intents")
    l_rank, b_rank = status_evidence_rank(live_r.status.value), status_evidence_rank(bkp_r.status.value)
    if min(l_rank, b_rank) == 0 and max(l_rank, b_rank) > 0:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents on warm restore")
    same_base = (live_r.destination == bkp_r.destination and live_r.manifest_digest == bkp_r.manifest_digest
                 and live_r.skills == bkp_r.skills and live_r.revocations_included == bkp_r.revocations_included
                 and live_r.created_at == bkp_r.created_at)
    if l_rank == b_rank:
        if live_r == bkp_r:
            return live_r
        if l_rank == 2 and same_base:
            return live_r if (live_r.completed_at or "") <= (bkp_r.completed_at or "") else bkp_r
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents payload on warm restore")
    if not same_base:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents progress on restore")
    return live_r if l_rank > b_rank else bkp_r


def merge_export_intents_on_restore(
    live_intents: Mapping[str, Any], backup_intents: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge live and backup ``export_intents`` monotonically, preserving upgraded and live evidence."""
    live_by_seq, bkp_by_seq = _index_intents_by_sequence(live_intents), _index_intents_by_sequence(backup_intents)
    for eid in set(live_intents) & set(backup_intents):
        if live_intents[eid].bundle_sequence != backup_intents[eid].bundle_sequence:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents on warm restore")
    merged: dict[str, Any] = {}
    for seq in sorted(set(live_by_seq) | set(bkp_by_seq)):
        live_r, bkp_r = live_by_seq.get(seq), bkp_by_seq.get(seq)
        chosen = _merge_same_seq_intents(live_r, bkp_r, seq) if (live_r is not None and bkp_r is not None) else (
            live_r if live_r is not None else bkp_r
        )
        assert chosen is not None
        merged[chosen.export_id] = chosen
    return merged
