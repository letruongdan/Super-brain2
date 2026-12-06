"""Internal immutable DTOs and policy-epoch-pinned cache for SP5 Jev selection policy."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from superbrain.core import kernel as _k
from superbrain.core.canonical import canonical_digest, canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports import selection_eval as _p
from superbrain.ports.selection_eval import JevPolicyStopReason, JsonDictMixin


def invalid_jev_input(message: str = "invalid Jev policy input") -> BrainError:
    """Return canonical INVALID_INPUT BrainError for Jev policy domain validation."""
    return BrainError(ErrorCode.INVALID_INPUT, message)


def check_bools(*flags: bool) -> None:
    """Reject non-bool values passed for boolean flags."""
    if any(type(flag) is not bool for flag in flags):
        raise invalid_jev_input("boolean flag")


@dataclass(frozen=True)
class SelectionCandidateRecord:
    """Internal candidate record carrying lineage and local-only boundaries (never sent raw to Jev)."""

    candidate_id: str
    kind: Literal["skill", "lesson", "tool_guide", "persona"]
    title: str
    l0_text: str
    l0_tokens: int
    local_score: float
    lineage: _k.LineageSet
    l1_description: str | None = None
    unknown_source: bool = False
    local_only_reason: str | None = None
    derived_from_handoff: bool = False
    active: bool = True
    quarantined: bool = False
    pinned_selected: bool = True

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.candidate_id, label="candidate_id")
        if self.kind not in ("skill", "lesson", "tool_guide", "persona") or not isinstance(self.lineage, frozenset):
            raise invalid_jev_input("candidate kind/lineage")
        _p.require_non_empty_text(self.title, label="title", max_len=256)
        _p.require_non_empty_text(self.l0_text, label="l0_text", max_len=2048)
        _k.require_positive_int(self.l0_tokens)
        _p.require_unit_score(self.local_score, label="local_score")
        if self.l1_description is not None:
            _p.require_non_empty_text(self.l1_description, label="l1_description", max_len=16384)
        check_bools(
            self.unknown_source,
            self.derived_from_handoff,
            self.active,
            self.quarantined,
            self.pinned_selected,
        )


@dataclass(frozen=True)
class SelectionTaskInput:
    """Selection request input passed to ``JevSelectionPolicyEngine``."""

    delivery_id: str
    task_id: str
    repo_id: str
    repo_label: str
    filtered_task_description: str
    task_lineage: _k.LineageSet
    period_key: str
    candidates: tuple[SelectionCandidateRecord, ...]
    task_unknown_source: bool = False
    task_derived_from_handoff: bool = False
    candidate_count_cap: int = _p.DEFAULT_OFFLINE_CANDIDATE_CAP
    context_token_budget: int = _p.DEFAULT_OFFLINE_CONTEXT_BUDGET_TOKENS
    confidence_threshold: float = _p.JEV_DEFAULT_CONFIDENCE_THRESHOLD
    is_background: bool = False

    def __post_init__(self) -> None:
        for oid, lbl in ((self.delivery_id, "delivery_id"), (self.task_id, "task_id"), (self.repo_id, "repo_id")):
            _k.require_opaque_id(oid, label=lbl)
        _p.require_non_empty_text(self.repo_label, label="repo_label", max_len=256)
        _p.require_non_empty_text(self.filtered_task_description, label="filtered_task_description")
        _p.require_period_key(self.period_key)
        cands = self.candidates
        if (
            not isinstance(self.task_lineage, frozenset)
            or not isinstance(cands, tuple)
            or len({c.candidate_id for c in cands}) != len(cands)
        ):
            raise invalid_jev_input("invalid task_lineage or candidates")
        _k.require_positive_int(self.candidate_count_cap)
        _k.require_positive_int(self.context_token_budget)
        _p.require_unit_score(self.confidence_threshold, label="confidence_threshold")
        check_bools(self.task_unknown_source, self.task_derived_from_handoff, self.is_background)

    @property
    def state_digest(self) -> str:
        return canonical_digest(
            "jev-state-v1",
            {
                "repo_id": self.repo_id,
                "repo_label": self.repo_label,
                "filtered_task_description": self.filtered_task_description,
                "candidate_count_cap": self.candidate_count_cap,
                "context_token_budget": self.context_token_budget,
                "confidence_threshold": format(self.confidence_threshold, ".17g"),
            },
        )


@dataclass(frozen=True)
class DeliveredCandidateItem(JsonDictMixin):
    """One candidate included in a finalized ``SelectionDelivery``."""

    candidate_id: str
    kind: Literal["skill", "lesson", "tool_guide", "persona"]
    score: float
    source_path: _k.SelectorPath
    l0_tokens: int


@dataclass(frozen=True)
class SelectionDelivery(JsonDictMixin):
    """Immutable finalized Delivery snapshot (never mutated by late Jev responses)."""

    delivery_id: str
    task_id: str
    selector_path: _k.SelectorPath
    selector_reason: _k.SelectorReason
    items: tuple[DeliveredCandidateItem, ...]
    tokens_used: int
    finalized: bool = True

    @property
    def delivery_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))


@dataclass(frozen=True)
class SelectionTrace(JsonDictMixin):
    """Trace record containing IDs ONLY for local-only items (never local-only content or raw payload)."""

    delivery_id: str
    task_id: str
    selector_path: _k.SelectorPath
    selector_reason: _k.SelectorReason
    stop_reason: JevPolicyStopReason | None
    policy_epoch: int
    cache_hit: bool
    jev_sent_candidate_ids: tuple[str, ...]
    local_only_candidate_ids: tuple[str, ...]
    invocation_ids: tuple[str, ...]
    request_2_attempted: bool
    request_2_succeeded: bool


@dataclass(frozen=True)
class JevSelectionOutcome(JsonDictMixin):
    """Combined selection delivery, safe trace, and created ProviderInvocations."""

    delivery: SelectionDelivery
    trace: SelectionTrace
    invocations: tuple[_p.JevInvocationAccountingRecord, ...]


@dataclass(frozen=True)
class QueuedJevSelectRequest:
    """Enqueued selection call bound to ``submitted_policy_epoch`` for pre-dispatch re-validation."""

    queue_id: str
    task_input: SelectionTaskInput
    submitted_policy_epoch: int
    deadline_ns: int


@dataclass(frozen=True)
class LateResponseSettlement(JsonDictMixin):
    """Proof that a late Jev response settled ``ProviderInvocation`` without mutating ``SelectionDelivery``."""

    invocation: _p.JevInvocationAccountingRecord
    delivery_id: str | None
    delivery_mutated: bool
    delivery_digest_before: str | None
    delivery_digest_after: str | None


class JevResponseCache:
    """Policy-epoch-pinned Jev selection cache (§9)."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[int, tuple[str, ...], Mapping[str, float]]] = {}

    @staticmethod
    def build_key(
        *,
        model: str,
        selector_version: str,
        prompt_schema_version: str,
        policy_epoch: int,
        state_digest: str,
        candidates_digest: str,
    ) -> str:
        return canonical_digest(
            "jev-cache-key-v1",
            {
                "model": model,
                "selector_version": selector_version,
                "prompt_schema_version": prompt_schema_version,
                "policy_epoch": policy_epoch,
                "state_digest": state_digest,
                "candidates_digest": candidates_digest,
            },
        )

    def get(self, key: str, *, current_policy_epoch: int) -> tuple[tuple[str, ...], Mapping[str, float]] | None:
        entry = self._entries.get(key)
        return None if (entry is None or entry[0] != current_policy_epoch) else (entry[1], entry[2])

    def put(self, key: str, *, policy_epoch: int, selected_ids: tuple[str, ...], scores: Mapping[str, float]) -> None:
        self._entries[key] = (policy_epoch, selected_ids, MappingProxyType(dict(scores)))
