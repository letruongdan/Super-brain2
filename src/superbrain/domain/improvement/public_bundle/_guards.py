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


def merge_export_intents_on_restore(
    live_intents: Mapping[str, Any], backup_intents: Mapping[str, Any],
) -> dict[str, Any]:
    """Merge live and backup ``export_intents`` monotonically, preserving live export evidence on warm restore."""
    merged: dict[str, Any] = {}
    by_seq: dict[int, Any] = {}
    for eid in sorted(set(live_intents) | set(backup_intents)):
        live_r, bkp_r = live_intents.get(eid), backup_intents.get(eid)
        if live_r is not None:
            live_r.validate_header()
        if bkp_r is not None:
            bkp_r.validate_header()
        if live_r is not None and bkp_r is not None:
            l_rank, b_rank = status_evidence_rank(live_r.status.value), status_evidence_rank(bkp_r.status.value)
            if (live_r.bundle_sequence != bkp_r.bundle_sequence
                    or (min(l_rank, b_rank) == 0 and max(l_rank, b_rank) > 0)):
                raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents on warm restore")
            if l_rank == b_rank:
                if live_r != bkp_r:
                    raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents payload on warm restore")
                chosen = live_r
            else:
                higher, lower = (live_r, bkp_r) if l_rank > b_rank else (bkp_r, live_r)
                if (higher.destination != lower.destination or higher.manifest_digest != lower.manifest_digest
                        or higher.skills != lower.skills
                        or higher.revocations_included != lower.revocations_included
                        or higher.created_at != lower.created_at):
                    raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents progress on restore")
                chosen = higher
        elif live_r is not None:
            chosen = live_r
        else:
            assert bkp_r is not None
            chosen = bkp_r
        prev_seq = by_seq.get(chosen.bundle_sequence)
        if prev_seq is not None and prev_seq.export_id != chosen.export_id:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence across restored export_intents")
        by_seq[chosen.bundle_sequence] = chosen
        merged[eid] = chosen
    return merged
