"""Shared pure fail-closed type, schema, immutability, and boundary guards for SP6 public bundles."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace as _dc_replace
from datetime import datetime
from types import MappingProxyType
from typing import Any, TypeVar

from superbrain.core._kernel_base import LineageRef, ObjectRef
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


def snapshot_bounded(
    seq: object, limit: int, *, label: str = "items", over_error_fn: Callable[[], Exception] | None = None,
) -> tuple[Any, ...]:
    """Snapshot a bounded non-str ``Sequence`` enforcing cap both pre-iteration and during iteration."""
    if not isinstance(seq, Sequence) or isinstance(seq, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    if len(seq) > limit:
        raise (over_error_fn() if over_error_fn is not None else BrainError(
            ErrorCode.INVALID_INPUT, f"{label} exceeds limit {limit}"))
    out: list[Any] = []
    for idx, item in enumerate(seq):
        if idx >= limit:
            raise (over_error_fn() if over_error_fn is not None else BrainError(
                ErrorCode.INVALID_INPUT, f"{label} exceeds limit {limit}"))
        out.append(item)
    return tuple(out)


def check_bounded_tuple_cap(items: object, limit: int, *, allow_empty: bool = False, label: str = "items") -> None:
    """Validate ``tuple`` container and element count bounds before traversing items."""
    if not isinstance(items, tuple):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}")
    n = len(items)
    if (not allow_empty and n == 0) or n > limit:
        raise BrainError(ErrorCode.INVALID_INPUT, f"{label} exceeds limit {limit}")


def validate_skill_candidate_lineage(lineage: object) -> None:
    """Validate outer ``frozenset`` and nested ``LineageRef`` + ``ObjectRef`` fields."""
    if not isinstance(lineage, frozenset):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid lineage")
    for ref in lineage:
        if not isinstance(ref, LineageRef) or not isinstance(getattr(ref, "source", None), ObjectRef):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid lineage source")
        ref.__post_init__()


def validate_archive_bijection(manifest: Any, files: Sequence[Any]) -> None:
    """Enforce UTF-8 decodability and exact 1-to-1 path/SHA-256/size bijection with manifest."""
    for bf in files:
        try:
            bf.content_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BrainError(ErrorCode.INVALID_INPUT, "non-utf8 public bundle file") from exc
    exp_by_path: dict[str, tuple[str, int]] = {}
    for skill in manifest.skills:
        for res in skill.resources:
            if res.bundle_path in exp_by_path:
                raise BrainError(ErrorCode.INVALID_INPUT, "duplicate bundle_path in manifest")
            exp_by_path[res.bundle_path] = (res.sha256, res.size_bytes)
    seen_files: set[str] = set()
    for bf in files:
        if bf.bundle_path in seen_files:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate bundle_path in archive files")
        seen_files.add(bf.bundle_path)
        meta = exp_by_path.get(bf.bundle_path)
        if meta is None or bf.sha256 != meta[0] or len(bf.content_bytes) != meta[1]:
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "archive files do not match manifest resources")
    if len(seen_files) != len(exp_by_path):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "archive missing declared manifest resources")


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


def _check_intent_skill_uniqueness(skills: Sequence[Any]) -> None:
    seen_pids: set[Any] = set()
    seen_refs: set[Any] = set()
    for srec in skills:
        if (srec.public_id in seen_pids or srec.source_skill_ref in seen_refs or not srec.resource_mappings
                or len({m.bundle_path for m in srec.resource_mappings}) != len(srec.resource_mappings)):
            raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate or empty skills closure in export intent")
        seen_pids.add(srec.public_id)
        seen_refs.add(srec.source_skill_ref)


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
    if skills:
        _check_intent_skill_uniqueness(skills)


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


def _skills_closure_signature(skills: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(sorted(
        (
            s.public_id.canonical_id,
            (s.source_skill_ref.skill_id, s.source_skill_ref.revision_epoch,
             s.source_skill_ref.revision, s.source_skill_ref.digest),
            tuple(sorted((m.bundle_path, m.source_resource_digest, m.filtered_digest) for m in s.resource_mappings)),
        )
        for s in skills
    ))


def _revs_signature(revs: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(sorted((r.public_id.canonical_id, r.reason_code.value, r.revoked_at) for r in revs))


def _merge_same_seq_intents(live_r: Any, bkp_r: Any, seq: int) -> Any:
    if live_r.export_id != bkp_r.export_id:
        pair = {(live_r.export_id, live_r.status.value), (bkp_r.export_id, bkp_r.status.value)}
        if pair == {(f"reconciled-unemitted-seq-{seq}", "unemitted_withdrawn"), (f"reconciled-seq-{seq}", "exported")}:
            return live_r if live_r.status.value == "exported" else bkp_r
        recon_eid, unem_eid = f"reconciled-seq-{seq}", f"reconciled-unemitted-seq-{seq}"
        rec_side = live_r if live_r.export_id == recon_eid else (bkp_r if bkp_r.export_id == recon_eid else None)
        orig_side = bkp_r if rec_side is live_r else (live_r if rec_side is bkp_r else None)
        if (rec_side is not None and orig_side is not None
                and orig_side.export_id not in (recon_eid, unem_eid)
                and rec_side.status.value == "exported"
                and orig_side.status.value in ("exported", "maybe_exported")
                and rec_side.destination == orig_side.destination
                and rec_side.manifest_digest == orig_side.manifest_digest
                and _skills_closure_signature(rec_side.skills) == _skills_closure_signature(orig_side.skills)
                and _revs_signature(rec_side.revocations_included) == _revs_signature(orig_side.revocations_included)):
            times = [t for t in (orig_side.completed_at, rec_side.completed_at) if t is not None]
            min_done = min(times) if times else rec_side.completed_at
            return _dc_replace(orig_side, status=rec_side.status, completed_at=min_done)
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence across restored export_intents")
    l_rank, b_rank = status_evidence_rank(live_r.status.value), status_evidence_rank(bkp_r.status.value)
    if min(l_rank, b_rank) == 0 and max(l_rank, b_rank) > 0:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "conflicting export_intents on warm restore")
    same_base = (live_r.destination == bkp_r.destination and live_r.manifest_digest == bkp_r.manifest_digest
                 and _skills_closure_signature(live_r.skills) == _skills_closure_signature(bkp_r.skills)
                 and _revs_signature(live_r.revocations_included) == _revs_signature(bkp_r.revocations_included)
                 and live_r.created_at == bkp_r.created_at)
    if l_rank == b_rank:
        if same_base and live_r.completed_at == bkp_r.completed_at and live_r.status == bkp_r.status:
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
