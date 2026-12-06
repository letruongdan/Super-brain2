"""Typed application DTOs & canonical JSON reports for SP6 ChangeProposal oracle (spec §§8.7, 11, 19)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from superbrain.core._kernel_approval import RISK_POLICY_VERSION, ApprovalChannel
from superbrain.core.canonical import canonical_json, validate_json
from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.improvement.proposal_gen import (
    BASE_COMMIT,
    COMPONENT_ELIGIBILITY_MATRIX,
    OPEN_POLICY_DECISIONS,
    SPEC_PATH,
    SPEC_SHA256,
    EligibilityRule,
    LifecyclePhase,
    OpenPolicyDecision,
    PhaseOutcome,
    ProposalRequest,
    WorldSnapshot,
    evaluate_end_to_end_oracle,
)

__all__ = [
    "EligibilityMatrixRowDto",
    "OpenPolicyDecisionDto",
    "ProposalEvaluationDto",
    "ProposalOracleReportDto",
    "ProposalPhaseOutcomeDto",
    "SignalEligibilityReportDto",
    "SpecPinDto",
    "build_eligibility_matrix_report",
    "build_proposal_oracle_report",
    "evaluate_proposal_to_dto",
    "phase_outcome_to_dto",
]


def _encode_canonical_json(payload: dict[str, JsonValue]) -> str:
    validate_json(payload)
    return canonical_json(payload).decode("utf-8")


@dataclass(frozen=True)
class SpecPinDto:
    spec_path: str
    spec_sha256: str
    base_commit: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "spec_path": self.spec_path,
            "spec_sha256": self.spec_sha256,
            "base_commit": self.base_commit,
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class OpenPolicyDecisionDto:
    decision_id: str
    title: str
    deadline: str
    default_in_oracle: str
    impact: str
    options: tuple[str, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "decision_id": self.decision_id,
            "title": self.title,
            "deadline": self.deadline,
            "default_in_oracle": self.default_in_oracle,
            "impact": self.impact,
            "options": list(self.options),
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class EligibilityMatrixRowDto:
    row_id: str
    component: str
    component_name: str
    channel: str
    trigger_signals: tuple[str, ...]
    requires_change_proposal: bool
    bypass_reason: str | None
    default_risk_level: str | None
    risk_policy_version: int
    approval_action: str | None
    allowed_channels_summary: str
    layer2_condition: str
    q25_constraint: str
    required_evidence: str
    spec_refs: tuple[str, ...]
    open_decision_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "component": self.component,
            "component_name": self.component_name,
            "channel": self.channel,
            "trigger_signals": list(self.trigger_signals),
            "requires_change_proposal": self.requires_change_proposal,
            "bypass_reason": self.bypass_reason,
            "default_risk_level": self.default_risk_level,
            "risk_policy_version": self.risk_policy_version,
            "approval_action": self.approval_action,
            "allowed_channels_summary": self.allowed_channels_summary,
            "layer2_condition": self.layer2_condition,
            "q25_constraint": self.q25_constraint,
            "required_evidence": self.required_evidence,
            "spec_refs": list(self.spec_refs),
            "open_decision_ids": list(self.open_decision_ids),
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class SignalEligibilityReportDto:
    spec_pin: SpecPinDto
    matrix: tuple[EligibilityMatrixRowDto, ...]
    open_decisions: tuple[OpenPolicyDecisionDto, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "spec_pin": self.spec_pin.to_dict(),
            "matrix": [row.to_dict() for row in self.matrix],
            "open_decisions": [d.to_dict() for d in self.open_decisions],
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class ProposalPhaseOutcomeDto:
    phase: str
    accepted: bool
    proposal_status: str
    risk_level: str | None
    risk_policy_version: int
    approval_action: str | None
    allowed_channels: tuple[str, ...]
    assurance_level: str | None
    terminal_eligible: bool
    error_code: str | None
    error_reason: str | None
    requires_regeneration: bool
    checkout_mutated: bool
    applied_targets: tuple[str, ...]
    challenge_issued: bool
    skill_head_updated: bool
    bypassed: bool
    bypass_reason: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "phase": self.phase,
            "accepted": self.accepted,
            "proposal_status": self.proposal_status,
            "risk_level": self.risk_level,
            "risk_policy_version": self.risk_policy_version,
            "approval_action": self.approval_action,
            "allowed_channels": list(self.allowed_channels),
            "assurance_level": self.assurance_level,
            "terminal_eligible": self.terminal_eligible,
            "error_code": self.error_code,
            "error_reason": self.error_reason,
            "requires_regeneration": self.requires_regeneration,
            "checkout_mutated": self.checkout_mutated,
            "applied_targets": list(self.applied_targets),
            "challenge_issued": self.challenge_issued,
            "skill_head_updated": self.skill_head_updated,
            "bypassed": self.bypassed,
            "bypass_reason": self.bypass_reason,
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class ProposalEvaluationDto:
    case_id: str
    title: str
    component: str
    channel: str
    outcome: str
    requires_change_proposal: bool
    bypass_reason: str | None
    end_phase: str
    expected_passed: bool
    actual_passed: bool
    matched_oracle: bool
    stages: tuple[ProposalPhaseOutcomeDto, ...]
    open_decision_ids: tuple[str, ...]
    spec_refs: tuple[str, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "component": self.component,
            "channel": self.channel,
            "outcome": self.outcome,
            "requires_change_proposal": self.requires_change_proposal,
            "bypass_reason": self.bypass_reason,
            "end_phase": self.end_phase,
            "expected_passed": self.expected_passed,
            "actual_passed": self.actual_passed,
            "matched_oracle": self.matched_oracle,
            "stages": [s.to_dict() for s in self.stages],
            "open_decision_ids": list(self.open_decision_ids),
            "spec_refs": list(self.spec_refs),
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


@dataclass(frozen=True)
class ProposalOracleReportDto:
    spec_pin: SpecPinDto
    total_cases: int
    matched_cases: int
    mismatched_cases: int
    cases: tuple[ProposalEvaluationDto, ...]
    open_decisions: tuple[OpenPolicyDecisionDto, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "spec_pin": self.spec_pin.to_dict(),
            "total_cases": self.total_cases,
            "matched_cases": self.matched_cases,
            "mismatched_cases": self.mismatched_cases,
            "cases": [c.to_dict() for c in self.cases],
            "open_decisions": [d.to_dict() for d in self.open_decisions],
        }

    def to_json(self) -> str:
        return _encode_canonical_json(self.to_dict())

    def to_canonical_bytes(self) -> bytes:
        return self.to_json().encode("utf-8")


def _decision_to_dto(decision: OpenPolicyDecision) -> OpenPolicyDecisionDto:
    return OpenPolicyDecisionDto(
        decision_id=decision.decision_id,
        title=decision.title,
        deadline=decision.deadline,
        default_in_oracle=decision.default_in_oracle,
        impact=decision.impact,
        options=decision.options,
    )


def _rule_to_dto(rule: EligibilityRule) -> EligibilityMatrixRowDto:
    return EligibilityMatrixRowDto(
        row_id=rule.row_id,
        component=rule.component.value,
        component_name=rule.component_name,
        channel=rule.channel.value,
        trigger_signals=tuple(s.value for s in rule.trigger_signals),
        requires_change_proposal=rule.requires_change_proposal,
        bypass_reason=rule.bypass_reason,
        default_risk_level=rule.default_risk_level.value if rule.default_risk_level is not None else None,
        risk_policy_version=RISK_POLICY_VERSION,
        approval_action=rule.approval_action.value if rule.approval_action is not None else None,
        allowed_channels_summary=rule.allowed_channels_summary,
        layer2_condition=rule.layer2_condition,
        q25_constraint=rule.q25_constraint,
        required_evidence=rule.required_evidence,
        spec_refs=rule.spec_refs,
        open_decision_ids=rule.open_decision_ids,
    )


def phase_outcome_to_dto(outcome: PhaseOutcome) -> ProposalPhaseOutcomeDto:
    """Convert a domain ``PhaseOutcome`` into its typed application DTO."""
    return ProposalPhaseOutcomeDto(
        phase=outcome.phase.value,
        accepted=outcome.accepted,
        proposal_status=outcome.proposal_status,
        risk_level=outcome.risk_level.value if outcome.risk_level is not None else None,
        risk_policy_version=outcome.risk_policy_version,
        approval_action=outcome.approval_action.value if outcome.approval_action is not None else None,
        allowed_channels=tuple(c.value for c in outcome.allowed_channels),
        assurance_level=outcome.assurance_level.value if outcome.assurance_level is not None else None,
        terminal_eligible=outcome.terminal_eligible,
        error_code=outcome.error_code.value if outcome.error_code is not None else None,
        error_reason=outcome.error_reason,
        requires_regeneration=outcome.requires_regeneration,
        checkout_mutated=outcome.checkout_mutated,
        applied_targets=outcome.applied_targets,
        challenge_issued=outcome.challenge_issued,
        skill_head_updated=outcome.skill_head_updated,
        bypassed=outcome.bypassed,
        bypass_reason=outcome.bypass_reason,
    )


def build_eligibility_matrix_report(
    *,
    spec_path: str = SPEC_PATH,
    spec_sha256: str = SPEC_SHA256,
    base_commit: str = BASE_COMMIT,
) -> SignalEligibilityReportDto:
    """Build the typed 8-component signal eligibility matrix report with canonical JSON output."""
    return SignalEligibilityReportDto(
        spec_pin=SpecPinDto(spec_path=spec_path, spec_sha256=spec_sha256, base_commit=base_commit),
        matrix=tuple(_rule_to_dto(rule) for rule in COMPONENT_ELIGIBILITY_MATRIX),
        open_decisions=tuple(_decision_to_dto(d) for d in OPEN_POLICY_DECISIONS),
    )


def evaluate_proposal_to_dto(
    request: ProposalRequest,
    generate_world: WorldSnapshot,
    *,
    case_id: str,
    title: str,
    expected_passed: bool,
    end_phase: LifecyclePhase = LifecyclePhase.GENERATE,
    approve_world: WorldSnapshot | None = None,
    apply_world: WorldSnapshot | None = None,
    approval_channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
    signer_id: str | None = "signer-1",
    now: datetime | None = None,
    approve_at: datetime | None = None,
    grant_active: bool = True,
    grant_trust_generation: int | None = None,
    open_decision_ids: tuple[str, ...] = (),
    spec_refs: tuple[str, ...] = (),
) -> ProposalEvaluationDto:
    """Run the 3-phase proposal oracle and package the full trace into a typed canonical DTO."""
    decision, stages = evaluate_end_to_end_oracle(
        request,
        generate_world,
        end_phase=end_phase,
        approve_world=approve_world,
        apply_world=apply_world,
        approval_channel=approval_channel,
        signer_id=signer_id,
        now=now,
        approve_at=approve_at,
        grant_active=grant_active,
        grant_trust_generation=grant_trust_generation,
    )
    actual_passed = all(s.accepted for s in stages) and len(stages) > 0
    return ProposalEvaluationDto(
        case_id=case_id,
        title=title,
        component=decision.component.value,
        channel=decision.channel.value,
        outcome=decision.outcome.value,
        requires_change_proposal=decision.requires_change_proposal,
        bypass_reason=decision.bypass_reason,
        end_phase=end_phase.value,
        expected_passed=expected_passed,
        actual_passed=actual_passed,
        matched_oracle=actual_passed is expected_passed,
        stages=tuple(phase_outcome_to_dto(s) for s in stages),
        open_decision_ids=open_decision_ids,
        spec_refs=spec_refs or decision.spec_refs,
    )


def build_proposal_oracle_report(
    cases: tuple[ProposalEvaluationDto, ...],
    *,
    spec_path: str = SPEC_PATH,
    spec_sha256: str = SPEC_SHA256,
    base_commit: str = BASE_COMMIT,
) -> ProposalOracleReportDto:
    """Aggregate case evaluations into a typed SP6 proposal oracle report with canonical JSON."""
    matched = sum(1 for c in cases if c.matched_oracle)
    return ProposalOracleReportDto(
        spec_pin=SpecPinDto(spec_path=spec_path, spec_sha256=spec_sha256, base_commit=base_commit),
        total_cases=len(cases),
        matched_cases=matched,
        mismatched_cases=len(cases) - matched,
        cases=cases,
        open_decisions=tuple(_decision_to_dto(d) for d in OPEN_POLICY_DECISIONS),
    )
