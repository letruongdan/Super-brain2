"""SP6 passive/skill-loop metrics and report oracle domain subpackage (spec §§8.8, 12.1-12.3)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from superbrain.core._kernel_approval import ApprovalChannel, AssuranceLevel, RiskLevel
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import InvocationState
from superbrain.domain.measurement.metrics.calculator import (
    ErrorSignatureBeforeAfterRow,
    FunnelLevelCounts,
    JevCostSummary,
    PassiveSliceMetrics,
    SkillLoopAggregate,
    SkillSliceUsage,
    compute_funnel,
    compute_jev_cost,
    compute_passive,
    compute_skill_loop,
    dedup_by_key,
    fmt_decimal,
    outcome_known,
)
from superbrain.domain.measurement.metrics.models import (
    PINNED_BASE_COMMIT,
    PINNED_SPEC_PATH,
    PINNED_SPEC_SHA256,
    AgentSkillClaimRecord,
    ApprovalAuditRecord,
    CaptureTier,
    ClaimLabel,
    DurabilityObservation,
    FunnelAuditCounts,
    HandoffRehearsalRecord,
    JevInvocationRecord,
    LessonBenefitInput,
    MetricsOracleInput,
    MetricStatus,
    ObservationCompleteness,
    ObservedSkillUseRecord,
    OutcomeValue,
    ReadMode,
    RehearsalOutcome,
    RepoObservationConfig,
    SendStatus,
    SessionTelemetryRecord,
    SkillAuthorKind,
    SkillDeliveryRecord,
    SkillPatchEventRecord,
    SkillReadAckRecord,
    SkillRef,
    SkillSendReceiptRecord,
    SkillVersionMeta,
    TaskObservationRecord,
)
from superbrain.ports.os import DurabilityTier

_MIN_CAUSAL_ARM_N = 30


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    """Formal dictionary row for one SP6 metric (§12.1-12.3)."""

    metric_id: str
    category: str
    definition: str
    numerator: str
    denominator: str
    scope: str
    dedup_key: str
    filter_conditions: str
    coverage_fields: tuple[str, ...]
    claim_label: ClaimLabel


@dataclass(frozen=True, slots=True)
class ApprovalAssuranceSummary:
    total_approvals: int
    by_assurance: tuple[tuple[str, int], ...]
    by_channel: tuple[tuple[str, int], ...]
    by_risk: tuple[tuple[str, int], ...]
    high_risk_key_authorization_count: int
    confirm_only_count: int


@dataclass(frozen=True, slots=True)
class DurabilitySummary:
    active_tier: str
    reasons: tuple[str, ...]
    power_loss_claim_allowed: bool


@dataclass(frozen=True, slots=True)
class LessonBenefitSummary:
    lesson_id: str
    revision_epoch: int
    revision: int
    digest: str
    control_n: int
    treatment_n: int
    effect_estimate: float | None
    ci_low: float | None
    ci_high: float | None
    quality_gates_passed: bool
    failure_reasons: tuple[str, ...]
    status: MetricStatus
    claim_label: ClaimLabel


@dataclass(frozen=True, slots=True)
class TrendBucket:
    period_id: str
    work_deliveries: int
    delivery_read_acks: int
    served_only: int
    tasks_observed: int
    unknown_outcomes: int
    tool_error_rate: float | None
    user_correction_rate: float | None
    jev_known_cost: str
    jev_unreconciled_or_unknown: int
    claim_label: ClaimLabel


@dataclass(frozen=True, slots=True)
class MetricsOracleResult:
    skill_slices: tuple[SkillSliceUsage, ...]
    funnel_audit: FunnelAuditCounts
    passive_slices: tuple[PassiveSliceMetrics, ...]
    cross_harness_comparability_warning: bool
    comparability_reasons: tuple[str, ...]
    skill_loop: SkillLoopAggregate
    jev_cost: JevCostSummary
    approval_assurance: ApprovalAssuranceSummary
    durability: DurabilitySummary
    lesson_benefits: tuple[LessonBenefitSummary, ...]
    lesson_benefits_status: MetricStatus
    trends: tuple[TrendBucket, ...]
    trends_status: MetricStatus


_SC = ("denominator", "served_only_count", "explicit_served_count", "unattributed_local_digest_match_count")
_PC = ("capture_tier", "capture_gaps_count", "capture_gaps_estimated_events", "denominator", "unknown_count")
_C = ClaimLabel.CORRELATIONAL

METRIC_DICTIONARY: tuple[MetricDefinition, ...] = (
    MetricDefinition("skill_selected", "skill_funnel", "L1 nominations in prepare_task(mode=work)",
                     "nominated skill_refs", "work deliveries", "(skill_ref, variant, repo, harness, os, selector)",
                     "(delivery_id, skill_ref)", "mode=='work'; excludes discover/redacted", _SC, _C),
    MetricDefinition("skill_served_delivery", "skill_funnel", "L2 flushed Delivery ServedReceipts",
                     "delivery served_only receipts", "nominated deliveries", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "read_mode=='delivery' & state=='served_only'", _SC, _C),
    MetricDefinition("skill_read_ack", "skill_funnel", "L3 client-confirmed ReadAcks bound to Delivery receipt",
                     "valid ReadAcks", "delivery served receipts", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "matching task/principal/ref/resource_digests", _SC, _C),
    MetricDefinition("skill_served_only", "skill_funnel", "Delivery ServedReceipts without valid ReadAck",
                     "unacked delivery receipts", "delivery served receipts", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "never promoted to read_ack/observed", _SC, _C),
    MetricDefinition("skill_explicit_served", "skill_funnel", "Explicit out-of-band reads isolated from delivery",
                     "explicit served receipts", "explicit read attempts", "(skill_ref, repo, harness, os)",
                     "served_receipt_id", "read_mode=='explicit' & state=='served_only'", _SC, _C),
    MetricDefinition("skill_agent_claimed", "skill_funnel", "L4 agent-reported applied_refs claims",
                     "agent_reported claims", "tasks/deliveries", "(skill_ref, variant, repo, harness, os)",
                     "(task_id, delivery_id, skill_ref)",
                     "agent-declared only; unlinked requires 5-tuple work_ctx & non-redacted", _SC, _C),
    MetricDefinition("skill_observed", "skill_funnel", "L5 verified_host observations bound to Delivery",
                     "verified_host delivery obs", "delivery tasks", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "excludes local_only_without_delivery & unverified", _SC, _C),
    MetricDefinition("skill_cross_repo_reuse", "skill_loop", "Valid Delivery ReadAck loads outside origin_repo_id",
                     "ReadAcks where repo != origin_repo", "valid ReadAcks", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "excludes served_only/explicit/local", _SC, _C),
    MetricDefinition("skill_cross_harness_reuse", "skill_loop", "Valid Delivery ReadAck loads outside origin_harness",
                     "ReadAcks where harness != origin", "valid ReadAcks", "(skill_ref, variant, repo, harness, os)",
                     "(delivery_id, skill_ref)", "excludes served_only/explicit/local", _SC, _C),
    MetricDefinition("skill_post_use_patch_rate", "skill_loop", "Skill patch rate after ReadAck delivery use",
                     "tasks patching base_ref after ReadAck", "tasks with ReadAck", "(skill_ref, repo, harness, os)",
                     "(task_id, base_ref)", "denominator>0 else insufficient_data", _SC, _C),
    MetricDefinition("error_signature_repeat_before_after", "skill_loop", "Repeat error rate before vs after skill",
                     "repeat tasks in cohort", "observed cohort tasks", "(repo, harness, error_signature)",
                     "(task_id, error_signature)", "automatic_capture==true", _PC, _C),
    MetricDefinition("agent_vs_review_skill_rate", "skill_loop", "Agent-authored vs review-authored skill rate",
                     "tasks authored per actor", "tasks with skill material", "(repo, harness)",
                     "task_id", "automatic_capture==true & has_skill_material", _PC, _C),
    MetricDefinition("handoff_rehearsal_results", "skill_loop", "Handoff rehearsals by outcome & native/fixture",
                     "rehearsal counts", "total rehearsals", "(direction, evidence_kind)",
                     "rehearsal_id", "fixture never counted as native", ("denominator",), _C),
    MetricDefinition("task_observed_outcomes", "passive_signal", "Known success/failure vs explicit unknown outcomes",
                     "complete known outcomes (capture_tier != unavailable)", "all tasks in slice",
                     "(repo, harness, task_kind)", "task_id", "missing/partial/unavailable stays unknown", _PC, _C),
    MetricDefinition("user_correction_rate", "passive_signal", "Observed tasks with user corrections",
                     "tasks with corrections > 0", "observed tasks", "(repo, harness, task_kind)",
                     "task_id", "automatic_capture==true; unavailable->excluded", _PC, _C),
    MetricDefinition("repeat_error_after_lesson_rate", "passive_signal", "Tasks with repeat error after lesson",
                     "tasks with repeat==true", "tasks with non-null flag", "(repo, harness, task_kind)",
                     "task_id", "automatic_capture==true; None->unknown", _PC, _C),
    MetricDefinition("tool_error_rate", "passive_signal", "Failed tool calls over known-outcome calls",
                     "sum(failed)", "sum(success + failed)", "(repo, harness, task_kind)",
                     "task_id", "automatic_capture==true; unknown never success", _PC, _C),
    MetricDefinition("session_turns_tokens_duration", "passive_signal", "Per-session turns, tokens, and duration",
                     "sum(available values)", "sessions providing field", "(repo, harness)",
                     "session_ref", "automatic_capture==true; None->unavailable",
                     ("capture_tier", "denominator", "unavailable_count"), _C),
    MetricDefinition("time_to_green_test_ms", "passive_signal", "Mean ms to first green test",
                     "sum(time_to_green_ms)", "tasks reaching green", "(repo, harness, task_kind)",
                     "task_id", "automatic_capture==true; None->unavailable", _PC, _C),
    MetricDefinition("handoff_updates_staleness_constraints", "passive_signal",
                     "Handoff updates, takeover staleness, proposals", "updates/staleness/proposals",
                     "tasks/takeovers", "(repo, harness, task_kind)", "task_id", "automatic_capture==true", _PC, _C),
    MetricDefinition("jev_cost_split", "cost", "Jev cost split: known, unknown, unreconciled + drift",
                     "Decimal sum per state", "Jev invocations", "owner/store", "invocation_id",
                     "unknown never 0; drift vs pinned price",
                     ("denominator", "unknown_count", "unreconciled_reservation_count"), _C),
    MetricDefinition("approval_assurance_distribution", "governance", "Approvals by AssuranceLevel, channel, risk",
                     "approval count", "all approvals", "owner/store", "approval_id", "assurance matches channel",
                     ("denominator",), _C),
    MetricDefinition("active_durability_tier", "storage", "Published OS/filesystem durability tier",
                     "active tier", "1 active store", "data_root", "store", "power_loss_durable only if confirmed",
                     ("active_tier",), _C),
    MetricDefinition("lesson_benefit_holdout", "holdout", "Standalone lesson ITT benefit + CI",
                     "treatment - control", "enrolled tasks per arm", "(lesson_ref)", "task_id",
                     ("causal iff multi_user & quality_gates_passed & no failure_reasons"
                      " & n>=30/arm & finite estimate+CI"),
                     ("control_n", "treatment_n", "quality_gates_passed"), ClaimLabel.CAUSAL),
    MetricDefinition("sp6_period_trends", "trends", "Period buckets for work deliveries, errors, Jev cost",
                     "period-scoped counts & sums", "period records", "period_id", "(period_id, entity_id)",
                     "insufficient_data when <2 periods", ("denominator", "unknown_count"), _C),
)


def _compute_approvals(inp: MetricsOracleInput) -> ApprovalAssuranceSummary:
    by_id, _ = dedup_by_key(inp.approvals, lambda a: a.approval_id, "approval_id")
    by_ass, by_chan, by_risk = (
        {x.value: 0 for x in AssuranceLevel}, {x.value: 0 for x in ApprovalChannel}, {x.value: 0 for x in RiskLevel}
    )
    high_key = 0
    for a in by_id.values():
        by_ass[a.assurance.value] += 1
        by_chan[a.channel.value] += 1
        by_risk[a.risk_level.value] += 1
        high_key += int(a.risk_level is RiskLevel.HIGH and a.assurance is AssuranceLevel.KEY_AUTHORIZATION)
    return ApprovalAssuranceSummary(
        len(by_id), tuple(sorted(by_ass.items())), tuple(sorted(by_chan.items())),
        tuple(sorted(by_risk.items())), high_key, by_ass[AssuranceLevel.CONFIRM_ONLY.value],
    )


def _compute_lessons(items: Sequence[LessonBenefitInput]) -> tuple[tuple[LessonBenefitSummary, ...], MetricStatus]:
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes, bytearray, memoryview)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid lesson_benefits")
    for item in items:
        if not isinstance(item, LessonBenefitInput):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid lesson benefit entry")
        item.__post_init__()
    deduped, _ = dedup_by_key(items, lambda x: (x.lesson_id, x.revision_epoch, x.revision, x.digest), "lesson_benefit")
    if not deduped:
        return (), MetricStatus.UNAVAILABLE
    rows: list[LessonBenefitSummary] = []
    for item in sorted(deduped.values(), key=lambda x: (x.lesson_id, x.revision_epoch, x.revision, x.digest)):
        has_est = item.effect_estimate is not None and item.ci_low is not None and item.ci_high is not None
        causal_ok = (item.deployment_mode == "multi_user" and item.quality_gates_passed
                     and not item.failure_reasons
                     and item.control_n >= _MIN_CAUSAL_ARM_N and item.treatment_n >= _MIN_CAUSAL_ARM_N and has_est)
        label = ClaimLabel.CAUSAL if causal_ok else (
            ClaimLabel.CORRELATIONAL if has_est else ClaimLabel.UNAVAILABLE
        )
        st = MetricStatus.OK if causal_ok else (
            MetricStatus.INSUFFICIENT_DATA if has_est else MetricStatus.UNAVAILABLE
        )
        rows.append(LessonBenefitSummary(
            item.lesson_id, item.revision_epoch, item.revision, item.digest, item.control_n, item.treatment_n,
            item.effect_estimate, item.ci_low, item.ci_high, item.quality_gates_passed, item.failure_reasons, st, label,
        ))
    return tuple(rows), MetricStatus.OK


def _compute_trends(
    repo_cfg: dict[str, RepoObservationConfig],
    work_deliveries: dict[str, SkillDeliveryRecord],
    valid_rcpts: dict[str, SkillSendReceiptRecord],
    valid_acks: dict[str, SkillReadAckRecord],
    tasks_by_id: dict[str, TaskObservationRecord],
    invocations_by_id: dict[str, JevInvocationRecord],
) -> tuple[tuple[TrendBucket, ...], MetricStatus]:
    deliv_periods = {d.delivery_id: d.period_id for d in work_deliveries.values()}
    periods = set(deliv_periods.values()) | {t.period_id for t in tasks_by_id.values()} | {
        i.period_id for i in invocations_by_id.values() if i.invocation_kind == "jev"
    }
    if not periods:
        return (), MetricStatus.UNAVAILABLE
    srv_u: dict[str, set[tuple[str, tuple[str, int, int, str]]]] = defaultdict(set)
    ack_u: dict[str, set[tuple[str, tuple[str, int, int, str]]]] = defaultdict(set)
    for r in valid_rcpts.values():
        assert r.delivery_id is not None
        pid, unit = deliv_periods[r.delivery_id], (r.delivery_id, r.skill_ref.key())
        srv_u[pid].add(unit)
        if r.served_receipt_id in valid_acks:
            ack_u[pid].add(unit)
    buckets: list[TrendBucket] = []
    for pid in sorted(periods):
        obs_c = unk_o = tc_f = tc_k = uc_t = uc_obs = jev_unk = 0
        for t in tasks_by_id.values():
            if t.period_id != pid:
                continue
            cfg = repo_cfg.get(t.repo_id)
            if cfg is None or not cfg.automatic_capture or t.capture_tier is CaptureTier.UNAVAILABLE:
                unk_o += 1
                continue
            obs_c += 1
            unk_o += int(not outcome_known(t))
            tc_f, tc_k = tc_f + t.tool_calls_failed, tc_k + t.tool_calls_success + t.tool_calls_failed
            uc_obs, uc_t = uc_obs + 1, uc_t + int(t.user_correction_count > 0)
        cost = Decimal(0)
        jev_settled = 0
        for inv in invocations_by_id.values():
            if inv.invocation_kind == "jev" and inv.period_id == pid:
                if inv.state is InvocationState.SETTLED and inv.actual_amount is not None:
                    cost += Decimal(inv.actual_amount)
                    jev_settled += 1
                else:
                    jev_unk += 1
        work_p = sum(1 for p in deliv_periods.values() if p == pid)
        has_signal = obs_c > 0 or work_p > 0 or len(srv_u[pid]) > 0 or jev_settled > 0
        buckets.append(TrendBucket(
            pid, work_p, len(ack_u[pid]), len(srv_u[pid] - ack_u[pid]),
            obs_c, unk_o, (tc_f / tc_k) if tc_k > 0 else None, (uc_t / uc_obs) if uc_obs > 0 else None,
            fmt_decimal(cost), jev_unk, ClaimLabel.CORRELATIONAL if has_signal else ClaimLabel.UNAVAILABLE,
        ))
    return tuple(buckets), (MetricStatus.OK if len(buckets) >= 2 else MetricStatus.INSUFFICIENT_DATA)


def compute_metrics_oracle(inp: MetricsOracleInput) -> MetricsOracleResult:
    """Evaluate all SP6 metric definitions deterministically across ``inp``."""
    if not isinstance(inp, MetricsOracleInput):
        raise BrainError(ErrorCode.INVALID_INPUT, "expected MetricsOracleInput")
    repo_cfg = dedup_by_key(inp.repo_configs, lambda c: c.repo_id, "repo_id")[0]
    tasks_by_id = dedup_by_key(inp.tasks, lambda t: t.task_id, "task_id")[0]
    sessions_by_id = dedup_by_key(inp.sessions, lambda s: s.session_ref, "session_ref")[0]
    invocations_by_id = dedup_by_key(inp.invocations, lambda i: i.invocation_id, "invocation_id")[0]
    work_d, valid_r, valid_a, slices, audit = compute_funnel(inp)
    passive, comp_warn, comp_reasons = compute_passive(repo_cfg, tasks_by_id, sessions_by_id)
    lessons, lessons_status = _compute_lessons(inp.lesson_benefits)
    trends, trends_status = _compute_trends(repo_cfg, work_d, valid_r, valid_a, tasks_by_id, invocations_by_id)
    dur = (DurabilitySummary("unknown", inp.durability.reasons or ("not_probed",), False)
           if inp.durability.tier is None
           else DurabilitySummary(inp.durability.tier.value, inp.durability.reasons,
                                  inp.durability.tier is DurabilityTier.POWER_LOSS))
    return MetricsOracleResult(
        slices, audit, passive, comp_warn, comp_reasons,
        compute_skill_loop(repo_cfg, tasks_by_id, inp.rehearsals),
        compute_jev_cost(invocations_by_id, inp.price_drift_tolerance_ratio,
                         inp.cost_ceiling, inp.unresolved_accounting_locks_count),
        _compute_approvals(inp), dur, lessons, lessons_status, trends, trends_status,
    )


__all__ = [
    "METRIC_DICTIONARY",
    "PINNED_BASE_COMMIT",
    "PINNED_SPEC_PATH",
    "PINNED_SPEC_SHA256",
    "AgentSkillClaimRecord",
    "ApprovalAssuranceSummary",
    "ApprovalAuditRecord",
    "CaptureTier",
    "ClaimLabel",
    "DurabilityObservation",
    "DurabilitySummary",
    "ErrorSignatureBeforeAfterRow",
    "FunnelAuditCounts",
    "FunnelLevelCounts",
    "HandoffRehearsalRecord",
    "JevCostSummary",
    "JevInvocationRecord",
    "LessonBenefitInput",
    "LessonBenefitSummary",
    "MetricDefinition",
    "MetricStatus",
    "MetricsOracleInput",
    "MetricsOracleResult",
    "ObservationCompleteness",
    "ObservedSkillUseRecord",
    "OutcomeValue",
    "PassiveSliceMetrics",
    "ReadMode",
    "RehearsalOutcome",
    "RepoObservationConfig",
    "SendStatus",
    "SessionTelemetryRecord",
    "SkillAuthorKind",
    "SkillDeliveryRecord",
    "SkillLoopAggregate",
    "SkillPatchEventRecord",
    "SkillReadAckRecord",
    "SkillRef",
    "SkillSendReceiptRecord",
    "SkillSliceUsage",
    "SkillVersionMeta",
    "TaskObservationRecord",
    "TrendBucket",
    "compute_metrics_oracle",
]
