"""Port contracts and DTOs for SP5 Stream A offline eval and Jev selector (§9, §12.2, §14.2)."""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, Protocol

from superbrain.core import kernel as _k
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue

EVAL_CORPUS_SCHEMA_VERSION = "sp5-eval-corpus-v1"
SYNTHETIC_EVAL_SCHEMA_VERSION = "sp5-eval-synthetic-v1"
EVALUATOR_VERSION = "offline-eval-v1"
SELECTOR_EVAL_PROMPT_SCHEMA_VERSION = "jev-eval-prompt-v1"
JEV_PINNED_MODEL = "jev-1.14.0"
JEV_INPUT_PRICE_PER_MILLION_USD = "0.042"
JEV_MAX_REQUEST_TOKENS = 64_000
JEV_MAX_QUESTION_TOKENS = 32_000
JEV_MAX_REQUEST_COST_USD = "0.002688"
JEV_DEFAULT_CONFIDENCE_THRESHOLD = 0.30
JEV_RERANK_MAX_SKILLS = 3
JEV_CLASSIFY_MAX_PRIOR_TURNS = 2
JEV_BUDGET_BACKGROUND_CUTOFF_RATIO = Decimal("0.80")
JEV_BUDGET_HARD_CUTOFF_RATIO = Decimal("1.00")
DEFAULT_OFFLINE_CANDIDATE_CAP = 10
DEFAULT_OFFLINE_CONTEXT_BUDGET_TOKENS = 4_000
_PERIOD_KEY_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _invalid(message: str = "invalid selection eval input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


def _to_json_value(value: object) -> JsonValue:
    if isinstance(value, StrEnum):
        return value.value
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dc_to_dict(value)
    if isinstance(value, Mapping):
        return {str(k): _to_json_value(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, (tuple, list)):
        return [_to_json_value(item) for item in value]
    raise _invalid("non-JSON dataclass field")


def dc_to_dict(obj: object) -> dict[str, JsonValue]:
    """Serialize any frozen selection/eval dataclass deterministically into canonical JSON dicts."""
    if not dataclasses.is_dataclass(obj) or isinstance(obj, type):
        raise _invalid("expected dataclass instance")
    return {f.name: _to_json_value(getattr(obj, f.name)) for f in dataclasses.fields(obj)}


class JsonDictMixin:
    """Provide canonical ``to_dict()`` serialization for frozen DTO dataclasses."""

    def to_dict(self) -> dict[str, JsonValue]:
        return dc_to_dict(self)


def require_non_empty_text(value: object, *, label: str = "text", max_len: int = 8192) -> str:
    """Validate a non-empty UTF-8 string within ``max_len`` characters."""
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise _invalid(f"invalid {label}")
    return value


def require_finite_score(value: object, *, label: str = "score") -> float:
    """Validate any finite numeric score (rejecting bool, NaN, Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _invalid(f"invalid {label}")
    score = float(value)
    if not math.isfinite(score):
        raise _invalid(f"non-finite {label}")
    return score


def require_unit_score(value: object, *, label: str = "score") -> float:
    """Validate a finite numeric score in ``[0.0, 1.0]`` (rejecting bool, NaN, Inf)."""
    score = require_finite_score(value, label=label)
    if score < 0.0 or score > 1.0:
        raise _invalid(f"out-of-range {label}")
    return score


def require_period_key(value: object) -> str:
    """Validate UTC calendar month accounting period ``YYYY-MM``."""
    if not isinstance(value, str) or _PERIOD_KEY_RE.fullmatch(value) is None:
        raise _invalid("invalid period_key")
    return value


class EvalTaskStratum(StrEnum):
    """Required offline evaluation corpus strata (§12.2, §20 case 103)."""
    NEVER_SERVED_BY_LEGACY = "never_served_by_legacy"
    NO_MATCH = "no_match"
    MULTI_CANDIDATE_SAME_TOPIC = "multi_candidate_same_topic"
    STANDARD_SERVED = "standard_served"


class DisagreementResolution(StrEnum):
    """Annotation disagreement state recorded in blind labeling artifacts."""
    AGREED = "agreed"
    RESOLVED_BY_ADJUDICATION = "resolved_by_adjudication"
    UNRESOLVED_DISAGREEMENT = "unresolved_disagreement"


class ThresholdApprovalStatus(StrEnum):
    """Governance status of offline evaluation metrics and thresholds (§12.2, §19 R17-12)."""
    PROPOSED_PENDING_OWNER = "PROPOSED / pending owner approval"
    APPROVED = "APPROVED"


class JevRequestKind(StrEnum):
    """Allowlisted Jev outbound request kinds (§14.2 table)."""
    SELECT = "select"
    RERANK = "rerank"
    CLASSIFY_CORRECTION = "classify_correction"
    CONFLICT_REVIEW = "conflict_review"


class JevTransportStatus(StrEnum):
    """Normalized Jev transport response outcome."""
    OK = "ok"
    RATE_LIMITED = "rate_limited"
    OVERLOADED = "overloaded"
    ERROR = "error"
    TIMEOUT = "timeout"
    INVALID_RESPONSE = "invalid_response"


class JevPolicyStopReason(StrEnum):
    """Static domain codes explaining why Jev was skipped or fell back to rules."""
    JEV_DISABLED = "jev_disabled"
    POLICY_UNAVAILABLE = "policy_unavailable"
    EGRESS_INELIGIBLE = "egress_ineligible"
    POLICY_EPOCH_CHANGED = "policy_epoch_changed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    BACKGROUND_CUTOFF_80PCT = "background_cutoff_80pct"
    CONCURRENCY_OR_QUEUE_FULL = "concurrency_or_queue_full"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    TRANSPORT_ERROR = "transport_error"
    INVALID_RESPONSE = "invalid_response"


@dataclass(frozen=True)
class ReplayBudgetConfig(JsonDictMixin):
    """Identical candidate cap and context-token budget enforced on both selectors (§12.2)."""
    candidate_count_cap: int = DEFAULT_OFFLINE_CANDIDATE_CAP
    context_token_budget: int = DEFAULT_OFFLINE_CONTEXT_BUDGET_TOKENS
    tokenizer: Literal["utf8-byte-v1"] = "utf8-byte-v1"
    confidence_threshold: float = JEV_DEFAULT_CONFIDENCE_THRESHOLD

    def __post_init__(self) -> None:
        _k.require_positive_int(self.candidate_count_cap)
        _k.require_positive_int(self.context_token_budget)
        if self.tokenizer != "utf8-byte-v1":
            raise _invalid("tokenizer")
        require_unit_score(self.confidence_threshold, label="confidence_threshold")


@dataclass(frozen=True)
class EvalCandidateView(JsonDictMixin):
    """Blinded candidate view passed to selectors during replay (never exposes labels or serving history)."""
    candidate_id: str
    version: str
    kind: Literal["skill", "lesson", "tool_guide", "persona"]
    topic: str
    title: str
    l0_summary: str
    l0_tokens: int
    scope: Literal["project", "owner", "public"]
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.candidate_id, label="candidate_id")
        require_non_empty_text(self.version, label="version", max_len=128)
        if self.kind not in ("skill", "lesson", "tool_guide", "persona"):
            raise _invalid("candidate kind")
        require_non_empty_text(self.topic, label="topic", max_len=128)
        require_non_empty_text(self.title, label="title", max_len=256)
        require_non_empty_text(self.l0_summary, label="l0_summary", max_len=2048)
        _k.require_positive_int(self.l0_tokens)
        if self.scope not in ("project", "owner", "public"):
            raise _invalid("candidate scope")
        if not isinstance(self.tags, tuple) or not all(isinstance(t, str) and t.strip() for t in self.tags):
            raise _invalid("candidate tags")


@dataclass(frozen=True)
class EvalTaskPrompt(JsonDictMixin):
    """Blinded task input passed to selectors during offline replay (excludes serving history and labels)."""
    task_id: str
    version: str
    repo_id: str
    harness_id: str
    task_description: str
    candidates: tuple[EvalCandidateView, ...]

    def __post_init__(self) -> None:
        for val, lbl in ((self.task_id, "task_id"), (self.repo_id, "repo_id"), (self.harness_id, "harness_id")):
            _k.require_opaque_id(val, label=lbl)
        require_non_empty_text(self.version, label="version", max_len=128)
        require_non_empty_text(self.task_description, label="task_description", max_len=8192)
        if not isinstance(self.candidates, tuple) or not self.candidates:
            raise _invalid("task candidates")
        if len({c.candidate_id for c in self.candidates}) != len(self.candidates):
            raise _invalid("duplicate candidate_id in task prompt")


@dataclass(frozen=True)
class RankedCandidate(JsonDictMixin):
    """One ranked candidate emitted by a selector."""
    candidate_id: str
    score: float

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.candidate_id, label="candidate_id")
        require_finite_score(self.score, label="candidate score")


@dataclass(frozen=True)
class SelectorRanking(JsonDictMixin):
    """Complete ordered output from one selector for one task."""
    task_id: str
    ranked: tuple[RankedCandidate, ...]
    latency_ms: float = 0.0

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.task_id, label="task_id")
        if not isinstance(self.ranked, tuple) or not all(isinstance(r, RankedCandidate) for r in self.ranked):
            raise _invalid("ranked candidates")
        if len({r.candidate_id for r in self.ranked}) != len(self.ranked):
            raise _invalid("duplicate candidate_id in selector ranking")
        if require_finite_score(self.latency_ms, label="latency_ms") < 0.0:
            raise _invalid("negative latency_ms")


class EvalSelectorPort(Protocol):
    """Protocol implemented by any selector evaluated by the offline replay harness."""
    @property
    def selector_id(self) -> str: ...
    def rank(self, prompt: EvalTaskPrompt, budget: ReplayBudgetConfig) -> SelectorRanking: ...


@dataclass(frozen=True)
class JevAllowlistedCandidate(JsonDictMixin):
    """Allowlisted L0 candidate representation for Jev Request 1 (§14.2)."""
    candidate_id: str
    kind: Literal["skill", "lesson"]
    l0_text: str

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.candidate_id, label="candidate_id")
        if self.kind not in ("skill", "lesson"):
            raise _invalid("jev candidate kind")
        require_non_empty_text(self.l0_text, label="l0_text", max_len=2048)


@dataclass(frozen=True)
class JevAllowlistedSkillL1(JsonDictMixin):
    """Allowlisted full L1 skill entry for Jev Request 2 rerank (§14.2, <= 3 skills)."""
    skill_id: str
    l1_description: str

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.skill_id, label="skill_id")
        require_non_empty_text(self.l1_description, label="l1_description", max_len=16384)


@dataclass(frozen=True)
class JevAllowlistedLessonPair(JsonDictMixin):
    """Allowlisted L0 + applicability conditions for two lessons in Jev Conflict Review (§14.2)."""
    lesson_a_l0: str
    lesson_a_conditions: str
    lesson_b_l0: str
    lesson_b_conditions: str

    def __post_init__(self) -> None:
        for val, lbl in (
            (self.lesson_a_l0, "lesson_a_l0"), (self.lesson_a_conditions, "lesson_a_conditions"),
            (self.lesson_b_l0, "lesson_b_l0"), (self.lesson_b_conditions, "lesson_b_conditions"),
        ):
            require_non_empty_text(val, label=lbl, max_len=2048)


_JEV_ALLOWED_FIELDS: dict[JevRequestKind, frozenset[str]] = {
    JevRequestKind.SELECT: frozenset({"filtered_task_description", "repo_label", "candidates"}),
    JevRequestKind.RERANK: frozenset({"filtered_task_description", "rerank_skills"}),
    JevRequestKind.CLASSIFY_CORRECTION: frozenset({"filtered_user_message", "prior_turns"}),
    JevRequestKind.CONFLICT_REVIEW: frozenset({"conflict_pair"}),
}
_JEV_OPTIONAL_FIELDS = (
    "filtered_task_description", "repo_label", "candidates", "rerank_skills",
    "filtered_user_message", "prior_turns", "conflict_pair",
)


@dataclass(frozen=True)
class JevOutboundPayload:
    """Strictly allowlisted outbound Jev request payload (§14.2); excludes L2, evidence, handoff, lineage."""
    request_kind: JevRequestKind
    model: str = JEV_PINNED_MODEL
    filtered_task_description: str | None = None
    repo_label: str | None = None
    candidates: tuple[JevAllowlistedCandidate, ...] = ()
    rerank_skills: tuple[JevAllowlistedSkillL1, ...] = ()
    filtered_user_message: str | None = None
    prior_turns: tuple[str, ...] = ()
    conflict_pair: JevAllowlistedLessonPair | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request_kind, JevRequestKind):
            raise _invalid("request_kind")
        require_non_empty_text(self.model, label="model", max_len=128)
        k = self.request_kind
        for fname in _JEV_OPTIONAL_FIELDS:
            empty_default = () if fname in {"candidates", "rerank_skills", "prior_turns"} else None
            if fname not in _JEV_ALLOWED_FIELDS[k] and getattr(self, fname) != empty_default:
                raise _invalid(f"disallowed field {fname} for {k.value}")
        if k is JevRequestKind.SELECT:
            require_non_empty_text(self.filtered_task_description, label="filtered_task_description")
            require_non_empty_text(self.repo_label, label="repo_label", max_len=256)
            if not self.candidates or any(not isinstance(c, JevAllowlistedCandidate) for c in self.candidates):
                raise _invalid("select candidates")
            if len({c.candidate_id for c in self.candidates}) != len(self.candidates):
                raise _invalid("duplicate candidate_id")
        elif k is JevRequestKind.RERANK:
            require_non_empty_text(self.filtered_task_description, label="filtered_task_description")
            if not (1 <= len(self.rerank_skills) <= JEV_RERANK_MAX_SKILLS) or any(
                not isinstance(s, JevAllowlistedSkillL1) for s in self.rerank_skills
            ):
                raise _invalid("rerank_skills must contain 1..3 skills")
            if len({s.skill_id for s in self.rerank_skills}) != len(self.rerank_skills):
                raise _invalid("duplicate skill_id")
        elif k is JevRequestKind.CLASSIFY_CORRECTION:
            require_non_empty_text(self.filtered_user_message, label="filtered_user_message")
            if len(self.prior_turns) > JEV_CLASSIFY_MAX_PRIOR_TURNS or any(
                not isinstance(t, str) or not t.strip() for t in self.prior_turns
            ):
                raise _invalid("prior_turns must contain <= 2 non-empty turns")
        elif not isinstance(self.conflict_pair, JevAllowlistedLessonPair):
            raise _invalid("conflict_pair required")
        if self.estimated_tokens() > JEV_MAX_REQUEST_TOKENS:
            raise _invalid("payload exceeds JEV_MAX_REQUEST_TOKENS")

    def estimated_tokens(self) -> int:
        return max(1, (len(canonical_json(self.to_dict())) + 3) // 4)

    def to_dict(self) -> dict[str, JsonValue]:
        base: dict[str, JsonValue] = {"request_kind": self.request_kind.value, "model": self.model}
        if self.request_kind is JevRequestKind.SELECT:
            base.update({
                "filtered_task_description": self.filtered_task_description,
                "repo_label": self.repo_label,
                "candidates": [c.to_dict() for c in self.candidates],
            })
        elif self.request_kind is JevRequestKind.RERANK:
            base.update({
                "filtered_task_description": self.filtered_task_description,
                "rerank_skills": [s.to_dict() for s in self.rerank_skills],
            })
        elif self.request_kind is JevRequestKind.CLASSIFY_CORRECTION:
            base.update({"filtered_user_message": self.filtered_user_message, "prior_turns": list(self.prior_turns)})
        elif self.conflict_pair is not None:
            base["conflict_pair"] = self.conflict_pair.to_dict()
        return base

    @property
    def payload_digest(self) -> str:
        return digest_bytes(canonical_json(self.to_dict()))


@dataclass(frozen=True)
class JevUsageReport:
    """Reported provider token/cost accounting; ``input_tokens=None`` marks cost ``unknown`` (never 0)."""
    input_tokens: int | None
    output_tokens: int | None = None
    reported_cost_usd: str | None = None

    def __post_init__(self) -> None:
        for tok in (self.input_tokens, self.output_tokens):
            if tok is not None:
                _k.require_non_negative_int(tok)
        if self.reported_cost_usd is not None:
            _k.require_decimal(self.reported_cost_usd)

    @property
    def is_known(self) -> bool:
        return self.input_tokens is not None

    def to_dict(self) -> dict[str, JsonValue]:
        return {**dc_to_dict(self), "is_known": self.is_known}


@dataclass(frozen=True)
class JevTransportResponse(JsonDictMixin):
    """Typed response returned by ``JevTransportPort`` (stub or provider adapter)."""
    invocation_id: str
    status: JevTransportStatus
    http_status: int | None = None
    selected_candidate_ids: tuple[str, ...] = ()
    candidate_confidences: Mapping[str, float] = field(default_factory=dict)
    need_skill: bool | None = None
    need_procedure: bool | None = None
    text_only_sufficient: bool | None = None
    classification_label: str | None = None
    conflict_verdict: str | None = None
    usage: JevUsageReport | None = None
    retry_after_ns: int | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.invocation_id, label="invocation_id")
        if not isinstance(self.status, JevTransportStatus):
            raise _invalid("transport status")
        if self.http_status is not None and (not _k.is_strict_int(self.http_status) or self.http_status < 100):
            raise _invalid("http_status")
        if self.retry_after_ns is not None:
            _k.require_non_negative_int(self.retry_after_ns)
        clean_scores = {
            _k.require_opaque_id(k, label="candidate_id"): (
                float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else float("nan")
            )
            for k, v in self.candidate_confidences.items()
        }
        object.__setattr__(self, "candidate_confidences", MappingProxyType(clean_scores))


@dataclass(frozen=True)
class JevPolicySnapshot:
    """Point-in-time Jev policy authority snapshot (Jev defaults to OFF)."""
    policy_epoch: int
    jev_enabled: bool = False
    repo_policies: Mapping[str, _k.RepoPolicy] = field(default_factory=dict)
    monthly_cap_usd: str | None = None
    max_concurrent: int = 2
    max_queue_depth: int = 8
    pinned_model: str = JEV_PINNED_MODEL
    pinned_price_per_million_usd: str = JEV_INPUT_PRICE_PER_MILLION_USD

    def __post_init__(self) -> None:
        _k.require_positive_int(self.policy_epoch)
        if type(self.jev_enabled) is not bool:
            raise _invalid("jev_enabled must be bool")
        object.__setattr__(self, "repo_policies", MappingProxyType(dict(self.repo_policies)))
        if self.monthly_cap_usd is not None:
            _k.require_decimal(self.monthly_cap_usd)
            if Decimal(self.monthly_cap_usd) <= Decimal("0"):
                raise _invalid("monthly_cap_usd must be positive")
        _k.require_positive_int(self.max_concurrent)
        _k.require_positive_int(self.max_queue_depth)
        require_non_empty_text(self.pinned_model, label="pinned_model", max_len=128)
        _k.require_decimal(self.pinned_price_per_million_usd)
        if Decimal(self.pinned_price_per_million_usd) <= Decimal("0"):
            raise _invalid("pinned_price_per_million_usd must be positive")
        for repo_key, rp in self.repo_policies.items():
            if not isinstance(rp, _k.RepoPolicy) or rp.repo_id != repo_key:
                raise _invalid("repo_policies key mismatch")

    def to_dict(self) -> dict[str, JsonValue]:
        repo_ids: list[JsonValue] = [*sorted(self.repo_policies)]
        return {
            "policy_epoch": self.policy_epoch, "jev_enabled": self.jev_enabled, "repo_ids": repo_ids,
            "monthly_cap_usd": self.monthly_cap_usd, "max_concurrent": self.max_concurrent,
            "max_queue_depth": self.max_queue_depth, "pinned_model": self.pinned_model,
            "pinned_price_per_million_usd": self.pinned_price_per_million_usd,
        }


@dataclass(frozen=True)
class JevInvocationAccountingRecord(JsonDictMixin):
    """Durable-shape accounting record for one outbound Jev ``ProviderInvocation`` (§5.3, §5.7, §9)."""
    invocation_id: str
    delivery_id: str | None
    request_kind: JevRequestKind
    period_key: str
    policy_epoch: int
    state: _k.InvocationState
    reserved_cost_usd: str
    settled_cost_usd: str | None
    cost_status: Literal["reserved", "known", "unknown"]
    input_tokens: int | None
    output_tokens: int | None
    outcome: Literal["pending", "ok", "failed", "outcome_unknown", "cancelled_unsent"]
    late_response_recorded: bool = False
    price_drift_detected: bool = False
    attempt_number: int = 1

    def __post_init__(self) -> None:
        _k.require_opaque_id(self.invocation_id, label="invocation_id")
        if self.delivery_id is not None:
            _k.require_opaque_id(self.delivery_id, label="delivery_id")
        if not isinstance(self.request_kind, JevRequestKind) or not isinstance(self.state, _k.InvocationState):
            raise _invalid("request_kind/state")
        require_period_key(self.period_key)
        _k.require_positive_int(self.policy_epoch)
        _k.require_decimal(self.reserved_cost_usd)
        if self.settled_cost_usd is not None:
            _k.require_decimal(self.settled_cost_usd)
        if self.cost_status not in ("reserved", "known", "unknown"):
            raise _invalid("cost_status")
        for tok in (self.input_tokens, self.output_tokens):
            if tok is not None:
                _k.require_non_negative_int(tok)
        if self.outcome not in ("pending", "ok", "failed", "outcome_unknown", "cancelled_unsent"):
            raise _invalid("outcome")
        if type(self.late_response_recorded) is not bool or type(self.price_drift_detected) is not bool:
            raise _invalid("boolean flag")
        _k.require_positive_int(self.attempt_number)
        if self.state is _k.InvocationState.OUTCOME_UNKNOWN and Decimal(self.reserved_cost_usd) <= Decimal("0"):
            raise _invalid("outcome_unknown must retain non-zero reservation")


@dataclass(frozen=True)
class JevPeriodAccountingSummary(JsonDictMixin):
    """UTC calendar month accounting summary including reserved + unknown obligations."""
    period_key: str
    settled_cost_usd: str
    active_reserved_cost_usd: str
    committed_total_usd: str
    invocation_count: int
    unknown_count: int

    def __post_init__(self) -> None:
        require_period_key(self.period_key)
        for dec in (self.settled_cost_usd, self.active_reserved_cost_usd, self.committed_total_usd):
            _k.require_decimal(dec)
        _k.require_non_negative_int(self.invocation_count)
        _k.require_non_negative_int(self.unknown_count)


class JevTransportPort(Protocol):
    """Outbound Jev transport boundary (implemented by stub transport in SP5; no live network here)."""
    def send(self, payload: JevOutboundPayload, *, invocation_id: str, deadline_ns: int) -> JevTransportResponse: ...


class JevPolicyStatePort(Protocol):
    """Policy authority port read before every Jev cache lookup, dispatch, and retry."""
    def current_snapshot(self) -> JevPolicySnapshot: ...
    def is_restricted(self, ref: _k.LineageRef) -> bool: ...


class JevAccountingPort(Protocol):
    """Accounting authority port recording pre-send reservations and usage settlements."""
    def reserve_invocation(
        self, *, invocation_id: str, delivery_id: str | None, request_kind: JevRequestKind,
        period_key: str, policy_epoch: int, max_reservation_usd: str, attempt_number: int = 1,
    ) -> JevInvocationAccountingRecord: ...
    def cancel_unsent_reservation(self, invocation_id: str) -> JevInvocationAccountingRecord: ...
    def settle_invocation(
        self, invocation_id: str, *, outcome: Literal["ok", "failed"], usage: JevUsageReport | None,
        pinned_price_per_million_usd: str, late: bool = False,
    ) -> JevInvocationAccountingRecord: ...
    def mark_outcome_unknown(self, invocation_id: str, *, late: bool = False) -> JevInvocationAccountingRecord: ...
    def reconcile_invocation(
        self, invocation_id: str, *, input_tokens: int, output_tokens: int = 0,
        reported_cost_usd: str | None = None, pinned_price_per_million_usd: str = JEV_INPUT_PRICE_PER_MILLION_USD,
    ) -> JevInvocationAccountingRecord: ...
    def period_summary(self, period_key: str) -> JevPeriodAccountingSummary: ...
    def list_invocations(self) -> tuple[JevInvocationAccountingRecord, ...]: ...
    def commit_budget_admission(
        self, invocation_id: str, *, monthly_cap_usd: str, is_background: bool,
    ) -> JevPolicyStopReason | None: ...


def require_corpus_digest(value: object) -> str:
    """Validate a pinned SHA-256 corpus/snapshot digest."""
    return _k.require_sha256_digest(value)


__all__ = [
    "DEFAULT_OFFLINE_CANDIDATE_CAP", "DEFAULT_OFFLINE_CONTEXT_BUDGET_TOKENS", "DisagreementResolution",
    "EVALUATOR_VERSION", "EVAL_CORPUS_SCHEMA_VERSION", "EvalCandidateView", "EvalSelectorPort", "EvalTaskPrompt",
    "EvalTaskStratum", "JEV_BUDGET_BACKGROUND_CUTOFF_RATIO", "JEV_BUDGET_HARD_CUTOFF_RATIO",
    "JEV_CLASSIFY_MAX_PRIOR_TURNS", "JEV_DEFAULT_CONFIDENCE_THRESHOLD", "JEV_INPUT_PRICE_PER_MILLION_USD",
    "JEV_MAX_QUESTION_TOKENS", "JEV_MAX_REQUEST_COST_USD", "JEV_MAX_REQUEST_TOKENS", "JEV_PINNED_MODEL",
    "JEV_RERANK_MAX_SKILLS", "JevAccountingPort", "JevAllowlistedCandidate", "JevAllowlistedLessonPair",
    "JevAllowlistedSkillL1", "JevInvocationAccountingRecord", "JevOutboundPayload", "JevPeriodAccountingSummary",
    "JevPolicySnapshot", "JevPolicyStatePort", "JevPolicyStopReason", "JevRequestKind", "JevTransportPort",
    "JevTransportResponse", "JevTransportStatus", "JevUsageReport", "JsonDictMixin", "RankedCandidate",
    "ReplayBudgetConfig", "SELECTOR_EVAL_PROMPT_SCHEMA_VERSION", "SYNTHETIC_EVAL_SCHEMA_VERSION",
    "SelectorRanking", "ThresholdApprovalStatus", "dc_to_dict", "require_corpus_digest", "require_finite_score",
    "require_non_empty_text", "require_period_key", "require_unit_score",
]
