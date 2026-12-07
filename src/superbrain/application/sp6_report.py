"""Typed application layer queries, JSON parser, and canonical SP6 report builders."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from typing import TypeVar

import superbrain.domain.measurement.metrics as m
from superbrain.core._kernel_approval import ApprovalAction, ApprovalChannel, AssuranceLevel, RiskLevel
from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import InvocationState, ResourceDigest, SelectorPath, is_strict_int
from superbrain.ports.os import DurabilityTier

PINNED_SPEC_PATH = m.PINNED_SPEC_PATH
PINNED_SPEC_SHA256 = m.PINNED_SPEC_SHA256
PINNED_BASE_COMMIT = m.PINNED_BASE_COMMIT
_ALLOWED_INPUT_KEYS = frozenset({
    "spec_path", "spec_sha256", "base_commit", "repo_configs", "skill_versions", "deliveries",
    "send_receipts", "read_acks", "agent_claims", "observed_skill_uses", "skill_patches", "tasks",
    "sessions", "rehearsals", "invocations", "approvals", "durability", "lesson_benefits",
    "cost_ceiling", "price_drift_tolerance_ratio", "unresolved_accounting_locks_count",
})
_E = TypeVar("_E", bound=Enum)
_T = TypeVar("_T")


def _bad(msg: str) -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, msg)


def _map(val: object, label: str) -> Mapping[str, JsonValue]:
    if not isinstance(val, Mapping):
        raise _bad(f"{label} must be an object")
    for k in val:
        if not isinstance(k, str):
            raise _bad(f"{label} keys must be strings")
    return val


def _opt(obj: Mapping[str, JsonValue], key: str, fn: Callable[[Mapping[str, JsonValue], str], _T]) -> _T | None:
    return None if obj.get(key) is None else fn(obj, key)


def _s(obj: Mapping[str, JsonValue], key: str, default: str | None = None) -> str:
    val = obj.get(key, default)
    if not isinstance(val, str):
        raise _bad(f"{key} must be str")
    return val


def _i(obj: Mapping[str, JsonValue], key: str, default: int | None = None) -> int:
    val = obj.get(key, default)
    if not is_strict_int(val):
        raise _bad(f"{key} must be strict int")
    assert isinstance(val, int)
    return val


def _b(obj: Mapping[str, JsonValue], key: str, default: bool | None = None) -> bool:
    val = obj.get(key, default)
    if type(val) is not bool:
        raise _bad(f"{key} must be bool")
    return val


def _onum(obj: Mapping[str, JsonValue], key: str) -> float | None:
    val = obj.get(key)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise _bad(f"{key} must be finite float or null")
    try:
        out = float(val)
    except OverflowError as exc:
        raise _bad(f"{key} must be finite float or null") from exc
    if not math.isfinite(out):
        raise _bad(f"{key} must be finite float or null")
    return out


def _en(obj: Mapping[str, JsonValue], key: str, cls: type[_E], default: _E | None = None) -> _E:
    if key not in obj and default is not None:
        return default
    val = obj.get(key)
    if not isinstance(val, str):
        raise _bad(f"{key} must be {cls.__name__} string")
    try:
        return cls(val)
    except ValueError as exc:
        raise _bad(f"invalid {cls.__name__}: {val}") from exc


def _os(obj: Mapping[str, JsonValue], key: str) -> str | None:
    return _opt(obj, key, _s)


def _oi(obj: Mapping[str, JsonValue], key: str) -> int | None:
    return _opt(obj, key, _i)


def _ob(obj: Mapping[str, JsonValue], key: str) -> bool | None:
    return _opt(obj, key, _b)


def _oen(obj: Mapping[str, JsonValue], key: str, cls: type[_E]) -> _E | None:
    return None if obj.get(key) is None else _en(obj, key, cls)


def _arr(obj: Mapping[str, JsonValue], key: str, check: Callable[[object], bool], label: str) -> tuple[object, ...]:
    val = obj.get(key, ())
    if not isinstance(val, (list, tuple)) or not all(check(x) for x in val):
        raise _bad(f"{key} must be array of {label}")
    return tuple(val)


def _strs(obj: Mapping[str, JsonValue], key: str) -> tuple[str, ...]:
    return tuple(x for x in _arr(obj, key, lambda v: isinstance(v, str), "strings") if isinstance(x, str))


def _ints(obj: Mapping[str, JsonValue], key: str) -> tuple[int, ...]:
    return tuple(x for x in _arr(obj, key, is_strict_int, "ints") if isinstance(x, int))


def _seq(obj: Mapping[str, JsonValue], key: str, parser: Callable[[Mapping[str, JsonValue]], _T]) -> tuple[_T, ...]:
    val = obj.get(key, ())
    if not isinstance(val, (list, tuple)):
        raise _bad(f"{key} must be array")
    return tuple(parser(_map(item, f"{key}[]")) for item in val)


def _skill_ref(val: object) -> m.SkillRef:
    o = _map(val, "skill_ref")
    return m.SkillRef(_s(o, "skill_id"), _i(o, "revision_epoch"), _i(o, "revision"), _s(o, "digest"))


def _skill_refs(obj: Mapping[str, JsonValue], key: str) -> tuple[m.SkillRef, ...]:
    return _seq(obj, key, _skill_ref)


def _resources(obj: Mapping[str, JsonValue], key: str) -> tuple[ResourceDigest, ...]:
    return _seq(obj, key, lambda r: ResourceDigest(_s(r, "name"), _s(r, "digest")))


def parse_metrics_input(raw: Mapping[str, JsonValue]) -> m.MetricsOracleInput:
    """Parse canonical JSON input into a validated ``MetricsOracleInput``."""
    r = _map(raw, "metrics_input")
    unknown_keys = set(r) - _ALLOWED_INPUT_KEYS
    if unknown_keys:
        raise _bad(f"unknown input keys: {sorted(unknown_keys)}")
    spec_path, spec_sha, base_commit = _s(r, "spec_path"), _s(r, "spec_sha256"), _s(r, "base_commit")
    if (spec_path, spec_sha, base_commit) != (PINNED_SPEC_PATH, PINNED_SPEC_SHA256, PINNED_BASE_COMMIT):
        raise BrainError(ErrorCode.UNSUPPORTED_VERSION, "spec pin mismatch")
    dur = _map(r.get("durability"), "durability")
    dur_tier = _os(dur, "tier")
    try:
        tier_enum = None if dur_tier is None else DurabilityTier(dur_tier)
    except ValueError as exc:
        raise _bad(f"invalid durability tier: {dur_tier}") from exc
    return m.MetricsOracleInput(
        spec_path=spec_path,
        spec_sha256=spec_sha,
        base_commit=base_commit,
        repo_configs=_seq(r, "repo_configs", lambda o: m.RepoObservationConfig(
            _s(o, "repo_id"), _b(o, "automatic_capture", True), _b(o, "manual_submission", True),
            _b(o, "provider_egress", True),
        )),
        skill_versions=_seq(r, "skill_versions", lambda o: m.SkillVersionMeta(
            _skill_ref(o.get("ref")), _s(o, "family_id"), _s(o, "variant_id"), _s(o, "scope"),
            _s(o, "origin_repo_id"), _s(o, "origin_harness_id"), _en(o, "author_kind", m.SkillAuthorKind),
        )),
        deliveries=_seq(r, "deliveries", lambda o: m.SkillDeliveryRecord(
            _s(o, "delivery_id"), _s(o, "task_id"), _s(o, "mode"), _s(o, "repo_id"), _s(o, "harness_id"),
            _s(o, "os_name"), _s(o, "principal_id"), _en(o, "selector_path", SelectorPath),
            _skill_refs(o, "nominated_skills"), _strs(o, "redacted_skill_ids"),
            _b(o, "replayed", False), _s(o, "period_id", "default"),
        )),
        send_receipts=_seq(r, "send_receipts", lambda o: m.SkillSendReceiptRecord(
            _s(o, "served_receipt_id"), _os(o, "delivery_id"), _s(o, "task_id"), _s(o, "principal_id"),
            _s(o, "repo_id"), _s(o, "harness_id"), _s(o, "os_name"), _skill_ref(o.get("skill_ref")),
            _en(o, "read_mode", m.ReadMode), _en(o, "state", m.SendStatus),
            _resources(o, "required_resources"), _os(o, "block_reason"),
        )),
        read_acks=_seq(r, "read_acks", lambda o: m.SkillReadAckRecord(
            _s(o, "ack_id"), _s(o, "served_receipt_id"), _s(o, "task_id"), _s(o, "principal_id"),
            _skill_ref(o.get("skill_ref")), _resources(o, "resource_digests"), _oi(o, "event_seq"),
        )),
        agent_claims=_seq(r, "agent_claims", lambda o: m.AgentSkillClaimRecord(
            _s(o, "claim_id"), _s(o, "task_id"), _os(o, "delivery_id"), _s(o, "repo_id"), _s(o, "harness_id"),
            _s(o, "os_name"), _s(o, "principal_id"), _skill_ref(o.get("skill_ref")),
        )),
        observed_skill_uses=_seq(r, "observed_skill_uses", lambda o: m.ObservedSkillUseRecord(
            _s(o, "observation_id"), _s(o, "task_id"), _os(o, "delivery_id"), _s(o, "repo_id"), _s(o, "harness_id"),
            _s(o, "os_name"), _s(o, "principal_id"), _skill_ref(o.get("skill_ref")),
            _resources(o, "resource_digests"), _en(o, "source_verification", m.CaptureTier),
            _b(o, "local_only_without_delivery", False),
        )),
        skill_patches=_seq(r, "skill_patches", lambda o: m.SkillPatchEventRecord(
            _s(o, "patch_id"), _s(o, "task_id"), _s(o, "repo_id"), _s(o, "harness_id"), _s(o, "os_name"),
            _skill_ref(o.get("base_ref")), _skill_ref(o.get("target_ref")), _en(o, "actor_kind", m.SkillAuthorKind),
            _os(o, "principal_id"), _oi(o, "event_seq"),
        )),
        tasks=_seq(r, "tasks", lambda o: m.TaskObservationRecord(
            _s(o, "task_id"), _s(o, "repo_id"), _s(o, "harness_id"), _s(o, "os_name"), _s(o, "task_kind"),
            _s(o, "period_id"), _en(o, "capture_tier", m.CaptureTier),
            _i(o, "capture_gaps_count", 0), _i(o, "capture_gaps_estimated_events", 0),
            _oen(o, "declared_outcome", m.OutcomeValue), _oen(o, "observed_outcome", m.OutcomeValue),
            _en(o, "observation_completeness", m.ObservationCompleteness, m.ObservationCompleteness.COMPLETE),
            _i(o, "user_correction_count", 0), _ob(o, "repeat_error_after_lesson"), _strs(o, "error_signatures"),
            _skill_refs(o, "related_skill_refs"), _b(o, "has_skill_material", False),
            _oen(o, "skill_authored_by", m.SkillAuthorKind),
            _i(o, "tool_calls_success", 0), _i(o, "tool_calls_failed", 0), _i(o, "tool_calls_unknown", 0),
            _oi(o, "time_to_green_ms"), _i(o, "handoff_agent_updates", 0), _i(o, "handoff_worker_refreshes", 0),
            _ints(o, "handoff_takeover_staleness_s"), _i(o, "handoff_no_agent_takeovers", 0),
            _i(o, "user_constraint_change_proposals", 0),
        )),
        sessions=_seq(r, "sessions", lambda o: m.SessionTelemetryRecord(
            _s(o, "session_ref"), _s(o, "task_id"), _s(o, "repo_id"), _s(o, "harness_id"), _s(o, "os_name"),
            _s(o, "period_id"), _oi(o, "turns"), _oi(o, "tokens"), _oi(o, "duration_ms"),
        )),
        rehearsals=_seq(r, "rehearsals", lambda o: m.HandoffRehearsalRecord(
            _s(o, "rehearsal_id"), _s(o, "direction"), _en(o, "outcome", m.RehearsalOutcome),
            _s(o, "evidence_kind"), _s(o, "from_harness"), _s(o, "to_harness"),
        )),
        invocations=_seq(r, "invocations", lambda o: m.JevInvocationRecord(
            _s(o, "invocation_id"), _s(o, "invocation_kind"), _en(o, "state", InvocationState),
            _s(o, "reserved_max_amount"), _os(o, "actual_amount"), _oi(o, "input_tokens"),
            _oi(o, "output_tokens"), _os(o, "pinned_expected_amount"), _s(o, "period_id", "default"),
        )),
        approvals=_seq(r, "approvals", lambda o: m.ApprovalAuditRecord(
            _s(o, "approval_id"), _en(o, "action", ApprovalAction), _en(o, "channel", ApprovalChannel),
            _en(o, "assurance", AssuranceLevel), _en(o, "risk_level", RiskLevel),
        )),
        durability=m.DurabilityObservation(tier_enum, _strs(dur, "reasons")),
        lesson_benefits=_seq(r, "lesson_benefits", lambda o: m.LessonBenefitInput(
            _s(o, "lesson_id"), _i(o, "revision_epoch"), _i(o, "revision"), _s(o, "digest"),
            _i(o, "control_n"), _i(o, "treatment_n"), _onum(o, "control_rate"), _onum(o, "treatment_rate"),
            _onum(o, "effect_estimate"), _onum(o, "ci_low"), _onum(o, "ci_high"),
            _b(o, "quality_gates_passed"), _strs(o, "failure_reasons"), _s(o, "deployment_mode", "single_user"))),
        cost_ceiling=_os(r, "cost_ceiling"),
        price_drift_tolerance_ratio=_s(r, "price_drift_tolerance_ratio", "0.05"),
        unresolved_accounting_locks_count=_i(r, "unresolved_accounting_locks_count", 0),
    )


def _to_json(val: object) -> JsonValue:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, Enum):
        return str(val.value)
    if isinstance(val, (list, tuple)):
        return [_to_json(x) for x in val]
    if isinstance(val, Mapping):
        return {str(k): _to_json(v) for k, v in val.items()}
    if is_dataclass(val) and not isinstance(val, type):
        return {f.name: _to_json(getattr(val, f.name)) for f in fields(val)}
    raise _bad(f"unserializable value: {type(val).__name__}")


def _to_dict(obj: object) -> dict[str, JsonValue]:
    res = _to_json(obj)
    assert isinstance(res, dict)
    return res


class _Canonical:
    __slots__ = ()

    def to_dict(self) -> dict[str, JsonValue]:
        return _to_dict(self)

    def to_json(self) -> str:
        payload = self.to_dict()
        validate_json(payload)
        return canonical_json(payload).decode("utf-8")


@dataclass(frozen=True, slots=True)
class ReportPinMetadata(_Canonical):
    spec_path: str = PINNED_SPEC_PATH
    spec_sha256: str = PINNED_SPEC_SHA256
    base_commit: str = PINNED_BASE_COMMIT


@dataclass(frozen=True, slots=True)
class OpenPolicyDecision(_Canonical):
    decision_id: str
    topic: str
    policy: str
    status: str = "locked_default"


DEFAULT_OPEN_POLICY_DECISIONS: tuple[OpenPolicyDecision, ...] = (
    OpenPolicyDecision("A-P1", "Funnel unit & discover exclusion",
                       "Deduplicate deliveries by (delivery_id, skill_ref) alongside task_id; "
                       "exclude mode=discover and enforce 5-tuple work_ctx for unlinked claims and redactions."),
    OpenPolicyDecision("A-P2", "Local-file digest attribution",
                       "VERIFIED_HOST local files with non-empty resource_digests and not red_local "
                       "without a matching MCP Delivery count only in unattributed_local_digest_match_count."),
    OpenPolicyDecision("A-P3", "Missing outcomes & disabled capture",
                       "Missing outcomes stay unknown; automatic_capture=false yields status=unavailable, never 0."),
    OpenPolicyDecision("A-P4", "Jev cost split & price-drift tolerance",
                       "Split known, unknown, unreconciled_reservation; default drift ratio 0.05 vs pinned price."),
    OpenPolicyDecision("A-P5", "Claim labeling threshold",
                       "Passive/funnel/skill-loop/trends stay 'tương quan'; "
                       "'nhân quả' requires multi_user, quality_gates_passed, no failure_reasons, "
                       "finite estimate+CI (unavailable if missing), and n>=30 per arm."),
    OpenPolicyDecision("A-P6", "Trend windowing & cross-harness warning",
                       "Sort period_id buckets; warn when capture_tier or capture_gaps differ across harnesses."),
)


def _ser_slice(s: m.SkillSliceUsage) -> dict[str, JsonValue]:
    d = _to_dict(s)
    d["selector_breakdown"] = {"rules": s.rules_selected, "jev": s.jev_selected}
    return d


def _ser_passive(p: m.PassiveSliceMetrics) -> dict[str, JsonValue]:
    return {
        "repo_id": p.repo_id, "harness_id": p.harness_id, "task_kind": p.task_kind,
        "automatic_capture_enabled": p.automatic_capture_enabled,
        "manual_submission_enabled": p.manual_submission_enabled,
        "status": p.status.value, "reason": p.reason, "claim_label": p.claim_label.value,
        "outcomes": {"task_count": p.task_count, "known_outcome_count": p.known_outcome_count,
                     "unknown_outcome_count": p.unknown_outcome_count, "success_count": p.success_count,
                     "failure_count": p.failure_count},
        "user_correction_rate": p.user_correction_rate, "user_correction_events": p.user_correction_events,
        "repeat_error_after_lesson_rate": p.repeat_error_after_lesson_rate,
        "repeat_error_known_tasks": p.repeat_error_known_tasks,
        "tool_error_rate": p.tool_error_rate, "tool_calls_success": p.tool_calls_success,
        "tool_calls_failed": p.tool_calls_failed, "tool_calls_unknown": p.tool_calls_unknown,
        "time_to_green_mean_ms": p.time_to_green_mean_ms, "time_to_green_tasks": p.time_to_green_tasks,
        "handoffs": {"agent_updates_per_task": p.handoff_agent_updates_per_task,
                     "worker_refreshes_per_task": p.handoff_worker_refreshes_per_task,
                     "staleness_mean_s": p.handoff_staleness_mean_s,
                     "no_agent_takeovers": p.handoff_no_agent_takeovers,
                     "constraint_proposals": p.user_constraint_change_proposals},
        "sessions": {"session_count": p.session_count, "turns_mean": p.turns_mean,
                     "turns_unavailable_count": p.turns_unavailable_count, "tokens_mean": p.tokens_mean,
                     "tokens_unavailable_count": p.tokens_unavailable_count, "duration_mean_ms": p.duration_mean_ms,
                     "duration_unavailable_count": p.duration_unavailable_count},
        "coverage": {"capture_tier": p.capture_tier, "capture_gaps_count": p.capture_gaps_count,
                     "capture_gaps_estimated_events": p.capture_gaps_estimated_events,
                     "denominator": p.denominator, "unknown_count": p.unknown_count,
                     "unavailable_count": p.unavailable_count},
    }


@dataclass(frozen=True, slots=True)
class MetricDictionaryReport(_Canonical):
    pins: ReportPinMetadata
    entries: tuple[m.MetricDefinition, ...] = m.METRIC_DICTIONARY
    open_policy_decisions: tuple[OpenPolicyDecision, ...] = DEFAULT_OPEN_POLICY_DECISIONS


@dataclass(frozen=True, slots=True)
class SkillUsageQueryResult(_Canonical):
    pins: ReportPinMetadata
    slices: tuple[m.SkillSliceUsage, ...]
    funnel_audit: m.FunnelAuditCounts
    status: m.MetricStatus
    claim_label: m.ClaimLabel = m.ClaimLabel.CORRELATIONAL

    def to_dict(self) -> dict[str, JsonValue]:
        return {"pins": self.pins.to_dict(), "status": self.status.value, "claim_label": self.claim_label.value,
                "funnel_audit": _to_dict(self.funnel_audit), "slices": [_ser_slice(s) for s in self.slices]}


@dataclass(frozen=True, slots=True)
class PassiveSignalsQueryResult(_Canonical):
    pins: ReportPinMetadata
    slices: tuple[m.PassiveSliceMetrics, ...]
    cross_harness_comparability_warning: bool
    comparability_reasons: tuple[str, ...]
    status: m.MetricStatus
    claim_label: m.ClaimLabel

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "pins": self.pins.to_dict(), "status": self.status.value, "claim_label": self.claim_label.value,
            "cross_harness_comparability_warning": self.cross_harness_comparability_warning,
            "comparability_reasons": list(self.comparability_reasons), "slices": [_ser_passive(p) for p in self.slices],
        }


@dataclass(frozen=True, slots=True)
class JevCostQueryResult(_Canonical):
    pins: ReportPinMetadata
    summary: m.JevCostSummary
    status: m.MetricStatus


@dataclass(frozen=True, slots=True)
class Sp6MetricsReport(_Canonical):
    pins: ReportPinMetadata
    open_policy_decisions: tuple[OpenPolicyDecision, ...]
    skill_usage: SkillUsageQueryResult
    passive_signals: PassiveSignalsQueryResult
    skill_loop: m.SkillLoopAggregate
    jev_cost: JevCostQueryResult
    approval_assurance: m.ApprovalAssuranceSummary
    durability: m.DurabilitySummary
    lesson_benefits: tuple[m.LessonBenefitSummary, ...]
    lesson_benefits_status: m.MetricStatus
    trends: tuple[m.TrendBucket, ...]
    trends_status: m.MetricStatus

    def to_dict(self) -> dict[str, JsonValue]:
        d = _to_dict(self)
        d["skill_usage"] = self.skill_usage.to_dict()
        d["passive_signals"] = self.passive_signals.to_dict()
        d["approval_assurance"] = {
            "total_approvals": self.approval_assurance.total_approvals,
            "by_assurance": dict(self.approval_assurance.by_assurance),
            "by_channel": dict(self.approval_assurance.by_channel),
            "by_risk": dict(self.approval_assurance.by_risk),
            "high_risk_key_authorization_count": self.approval_assurance.high_risk_key_authorization_count,
            "confirm_only_count": self.approval_assurance.confirm_only_count,
        }
        return d


def get_metric_dictionary(pins: ReportPinMetadata | None = None) -> MetricDictionaryReport:
    return MetricDictionaryReport(pins=pins or ReportPinMetadata())


def _passive_status(slices: tuple[m.PassiveSliceMetrics, ...]) -> tuple[m.MetricStatus, m.ClaimLabel]:
    if any(p.status is m.MetricStatus.OK for p in slices):
        return m.MetricStatus.OK, m.ClaimLabel.CORRELATIONAL
    if any(p.status is m.MetricStatus.UNKNOWN for p in slices):
        return m.MetricStatus.UNKNOWN, m.ClaimLabel.UNAVAILABLE
    return m.MetricStatus.UNAVAILABLE, m.ClaimLabel.UNAVAILABLE


def _from_result(
    pins: ReportPinMetadata, res: m.MetricsOracleResult, decisions: tuple[OpenPolicyDecision, ...]
) -> Sp6MetricsReport:
    p_st, p_cl = _passive_status(res.passive_slices)
    u_st = m.MetricStatus.OK if res.skill_slices else m.MetricStatus.INSUFFICIENT_DATA
    j_st = m.MetricStatus.OK if res.jev_cost.invocation_count > 0 else m.MetricStatus.UNAVAILABLE
    return Sp6MetricsReport(
        pins, decisions, SkillUsageQueryResult(pins, res.skill_slices, res.funnel_audit, u_st),
        PassiveSignalsQueryResult(pins, res.passive_slices, res.cross_harness_comparability_warning,
                                  res.comparability_reasons, p_st, p_cl),
        res.skill_loop, JevCostQueryResult(pins, res.jev_cost, j_st), res.approval_assurance,
        res.durability, res.lesson_benefits, res.lesson_benefits_status, res.trends, res.trends_status,
    )


def _pins(inp: m.MetricsOracleInput) -> ReportPinMetadata:
    return ReportPinMetadata(inp.spec_path, inp.spec_sha256, inp.base_commit)


def build_sp6_metrics_report(
    inp: m.MetricsOracleInput, *, open_policy_decisions: tuple[OpenPolicyDecision, ...] = DEFAULT_OPEN_POLICY_DECISIONS,
) -> Sp6MetricsReport:
    return _from_result(_pins(inp), m.compute_metrics_oracle(inp), open_policy_decisions)


def build_sp6_metrics_report_from_dict(raw: Mapping[str, JsonValue]) -> Sp6MetricsReport:
    return build_sp6_metrics_report(parse_metrics_input(raw))


def query_skill_usage(
    inp: m.MetricsOracleInput, *, skill_id: str | None = None, variant_id: str | None = None,
    repo_id: str | None = None, harness_id: str | None = None, os_name: str | None = None,
) -> SkillUsageQueryResult:
    res = m.compute_metrics_oracle(inp)
    filtered = tuple(
        s for s in res.skill_slices
        if (skill_id is None or s.skill_ref.skill_id == skill_id) and (variant_id is None or s.variant_id == variant_id)
        and (repo_id is None or s.repo_id == repo_id) and (harness_id is None or s.harness_id == harness_id)
        and (os_name is None or s.os_name == os_name))
    return SkillUsageQueryResult(_pins(inp), filtered, res.funnel_audit,
                                 m.MetricStatus.OK if filtered else m.MetricStatus.INSUFFICIENT_DATA)


def query_passive_signals(
    inp: m.MetricsOracleInput, *, repo_id: str | None = None,
    harness_id: str | None = None, task_kind: str | None = None,
) -> PassiveSignalsQueryResult:
    res = m.compute_metrics_oracle(inp)
    filtered = tuple(p for p in res.passive_slices
                     if (repo_id is None or p.repo_id == repo_id) and (harness_id is None or p.harness_id == harness_id)
                     and (task_kind is None or p.task_kind == task_kind))
    st, cl = _passive_status(filtered)
    return PassiveSignalsQueryResult(_pins(inp), filtered, res.cross_harness_comparability_warning,
                                     res.comparability_reasons, st, cl)


def query_jev_cost(inp: m.MetricsOracleInput) -> JevCostQueryResult:
    res = m.compute_metrics_oracle(inp)
    return JevCostQueryResult(_pins(inp), res.jev_cost,
                              m.MetricStatus.OK if res.jev_cost.invocation_count > 0 else m.MetricStatus.UNAVAILABLE)
