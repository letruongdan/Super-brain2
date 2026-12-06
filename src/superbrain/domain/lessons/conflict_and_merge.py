"""Conflict Review, applicability overlap, lesson merge lineage, and egress dispatch (§8.3, §8.5, §14.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.lessons.lifecycle import (
    LessonTransitionResult,
    ProofVerificationResult,
    ServingEligibilityResult,
    evaluate_serving_eligibility,
    require_transition,
    supersede_lesson,
    validate_approval_tuple,
    verify_and_queue_conflict_check,
    verify_lesson_proof,
)
from superbrain.ports.lessons import (
    MAX_BATCH_LESSONS,
    ApplicabilityCondition,
    ConflictCheckerPort,
    EgressReceiverPort,
    EvidenceSource,
    JevConflictPayload,
    JevConflictVerdict,
    LessonApprovalEvidence,
    LessonEgressPolicy,
    LessonJsonMixin,
    LessonLedgerEntry,
    LessonProofRecord,
    LessonProvenance,
    LessonRecord,
    LessonState,
    OutboundEgressBatch,
    OutboundEgressLessonItem,
    compute_lesson_content_digest,
)

MERGE_RULE_PROPOSED_STATUS = "proposed_pending_owner_approval"


def _invalid(message: str = "invalid lesson conflict or merge input") -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, message)


class ConflictReviewOutcome(StrEnum):
    PASSED = "passed"
    CONFLICTED = "conflicted"
    PENDING_RULES_OVERLAP = "pending_rules_overlap"
    NOT_RUN_UNVERIFIED = "not_run_unverified"


class ConflictReviewMode(StrEnum):
    RULES_NO_OVERLAP = "rules_no_overlap"
    RULES_OVERLAP_HELD = "rules_overlap_held"
    JEV_CLEARED = "jev_cleared"
    JEV_CONFLICT = "jev_conflict"
    NOT_RUN = "not_run"


@dataclass(frozen=True)
class ConflictReviewResult(LessonJsonMixin):
    """Assertion (2): deterministic Conflict Review verdict independent of proof & serving."""

    outcome: ConflictReviewOutcome
    passed: bool
    mode: ConflictReviewMode
    overlapping_lesson_ids: tuple[str, ...]
    conflicting_lesson_ids: tuple[str, ...]
    resulting_state: LessonState
    jev_invocations: int
    reason_code: str


@dataclass(frozen=True)
class EgressEligibilityResult(LessonJsonMixin):
    """Live provider egress eligibility checked against current policy of every lineage source."""

    eligible: bool
    reason_code: str
    policy_epoch: int
    blocked_repo_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class LessonOracleAssessment(LessonJsonMixin):
    """Pure oracle output separating proof verification, Conflict Review, serving, and egress."""

    proof_verification: ProofVerificationResult
    conflict_review: ConflictReviewResult
    serving_eligibility: ServingEligibilityResult
    egress_eligibility: EgressEligibilityResult
    final_lesson: LessonRecord


@dataclass(frozen=True)
class LessonMergeResult(LessonJsonMixin):
    """Merged lesson output preserving full provenance, source lineage, and deduped proof lineage."""

    merged_lesson: LessonRecord
    superseded_parents: tuple[LessonTransitionResult, LessonTransitionResult]
    ledger_entry: LessonLedgerEntry
    deduped_proof_count: int
    independent_proof_count: int


@dataclass(frozen=True)
class EgressDispatchTrace(LessonJsonMixin):
    """Internal-only dispatch trace containing IDs, epoch, and exclusion codes (never content/lineage)."""

    policy_epoch: int
    jev_enabled: bool
    included_lesson_ids: tuple[str, ...]
    local_only_lesson_ids: tuple[str, ...]
    excluded_reasons: Mapping[str, str]
    outbound_item_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "excluded_reasons", MappingProxyType(dict(self.excluded_reasons)))


@dataclass(frozen=True)
class EgressBatchDispatchResult(LessonJsonMixin):
    """Result of dispatching an outbound egress batch via ``EgressReceiverPort``."""

    sent: bool
    included_lesson_ids: tuple[str, ...]
    local_only_lesson_ids: tuple[str, ...]
    excluded_reasons: Mapping[str, str]
    outbound_batch: OutboundEgressBatch | None
    trace: EgressDispatchTrace

    def __post_init__(self) -> None:
        object.__setattr__(self, "excluded_reasons", MappingProxyType(dict(self.excluded_reasons)))


def _dim_overlaps(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    return not a or not b or not set(a).isdisjoint(set(b))


def conditions_overlap(a: ApplicabilityCondition, b: ApplicabilityCondition) -> bool:
    """Return True iff there exists any context satisfying both ``a`` and ``b``."""
    if not isinstance(a, ApplicabilityCondition) or not isinstance(b, ApplicabilityCondition):
        raise _invalid()
    if a.topic != b.topic and "*" not in (a.topic, b.topic):
        return False
    return all(_dim_overlaps(left, right) for left, right in (
        (a.os_families, b.os_families), (a.harnesses, b.harnesses), (a.languages, b.languages), (a.tags, b.tags),
    ))


def _intersect_dim(a: tuple[str, ...], b: tuple[str, ...]) -> tuple[str, ...]:
    return b if not a else (a if not b else tuple(sorted(set(a) & set(b))))


def intersect_conditions(a: ApplicabilityCondition, b: ApplicabilityCondition) -> ApplicabilityCondition | None:
    """Return canonical intersection condition ``C`` when ``a`` and ``b`` overlap, else ``None``."""
    if not conditions_overlap(a, b):
        return None
    return ApplicabilityCondition(
        topic=b.topic if a.topic == "*" else a.topic,
        os_families=_intersect_dim(a.os_families, b.os_families),
        harnesses=_intersect_dim(a.harnesses, b.harnesses),
        languages=_intersect_dim(a.languages, b.languages),
        tags=_intersect_dim(a.tags, b.tags),
    )


def _check_lineage_egress(lesson: LessonRecord, policy: LessonEgressPolicy) -> tuple[bool, str, tuple[str, ...]]:
    if lesson.owner_id != policy.owner_id:
        return False, "egress_denied_owner_mismatch", ()
    if lesson.unknown_source:
        return False, "egress_denied_unknown_source", ()
    if not lesson.lineage:
        return False, "egress_denied_empty_lineage", ()
    for ref in sorted(lesson.lineage, key=lambda r: (r.owner_id, r.repo_id, r.source.id)):
        if ref.owner_id != policy.owner_id:
            return False, "egress_denied_owner_mismatch", (ref.repo_id,)
        repo_pol = policy.repo_policies.get(ref.repo_id)
        if repo_pol is None:
            return False, "egress_denied_missing_repo_policy", (ref.repo_id,)
        if repo_pol.owner_id != ref.owner_id:
            return False, "egress_denied_repo_owner_mismatch", (ref.repo_id,)
        if not repo_pol.provider_egress_enabled:
            return False, "egress_denied_provider_egress_disabled", (ref.repo_id,)
        is_q = ref.source.digest in policy.quarantined_digests
        is_t = (ref.source.kind, ref.source.id) in policy.tombstoned_holders
        if is_q or is_t:
            return False, "egress_denied_source_restricted", (ref.repo_id,)
    return True, "egress_allowed", ()


def evaluate_lesson_egress(lesson: LessonRecord, policy: LessonEgressPolicy) -> EgressEligibilityResult:
    """Check current ``provider_egress`` across EVERY source in ``lesson.lineage`` (§9, §14.2)."""
    if not isinstance(lesson, LessonRecord) or not isinstance(policy, LessonEgressPolicy):
        raise _invalid()
    serving = evaluate_serving_eligibility(lesson, policy=policy)
    if not serving.eligible:
        return EgressEligibilityResult(False, serving.reason_code, policy.policy_epoch)
    ok, reason, blocked = _check_lineage_egress(lesson, policy)
    return EgressEligibilityResult(ok, reason, policy.policy_epoch, blocked)


def _validate_clean_l0_for_egress(lesson: LessonRecord) -> bool:
    low = lesson.l0_summary.lower()
    if "<private>" in low or "</private>" in low:
        return False
    forbidden_tokens = {
        lesson.lesson_id, lesson.owner_id, lesson.repo_id, *lesson.provenance.origin_lesson_ids,
        *(ref.repo_id for ref in lesson.lineage), *(ref.source.id for ref in lesson.lineage),
        *(p.proof_id for p in lesson.proof_lineage), *(p.task_id for p in lesson.proof_lineage),
        *(p.source_snapshot_id for p in lesson.proof_lineage),
        *(p.session_ref for p in lesson.proof_lineage if p.session_ref),
    }
    return not any(tok in lesson.l0_summary for tok in forbidden_tokens)


def _not_run(state: LessonState, reason: str) -> ConflictReviewResult:
    return ConflictReviewResult(
        ConflictReviewOutcome.NOT_RUN_UNVERIFIED, False, ConflictReviewMode.NOT_RUN, (), (), state, 0, reason
    )


def _held_pending(
    overlap_ids: tuple[str, ...], invocations: int, reason_code: str
) -> tuple[ConflictReviewResult, None]:
    res = ConflictReviewResult(
        ConflictReviewOutcome.PENDING_RULES_OVERLAP, False, ConflictReviewMode.RULES_OVERLAP_HELD,
        overlap_ids, (), LessonState.PENDING_CONFLICT_CHECK, invocations, reason_code,
    )
    return res, None


def _activate_checked(
    candidate: LessonRecord, *, mode: ConflictReviewMode, overlap_ids: tuple[str, ...], invocations: int,
    reason: str, actor: str, policy: LessonEgressPolicy, recorded_at: str,
) -> tuple[ConflictReviewResult, LessonTransitionResult]:
    if candidate.quarantined:
        raise _invalid("cannot activate quarantined lesson")
    spec = require_transition(LessonState.PENDING_CONFLICT_CHECK, LessonState.ACTIVE, actor)
    activated = replace(
        candidate, state=LessonState.ACTIVE, conflict_review_passed=True, conflict_checked_epoch=policy.policy_epoch
    )
    entry = LessonLedgerEntry(
        spec.ledger_event, candidate.lesson_id, candidate.revision, LessonState.PENDING_CONFLICT_CHECK,
        LessonState.ACTIVE, actor, reason, (), policy.policy_epoch, recorded_at,
    )
    res = ConflictReviewResult(
        ConflictReviewOutcome.PASSED, True, mode, overlap_ids, (), LessonState.ACTIVE, invocations, reason
    )
    return res, LessonTransitionResult(activated, entry)


def run_conflict_review(
    candidate: LessonRecord, active_lessons: Sequence[LessonRecord], *, policy: LessonEgressPolicy,
    conflict_checker: ConflictCheckerPort | None = None, actor: str = "system:worker:conflict-review",
    recorded_at: str = "2026-12-06T00:00:00Z",
) -> tuple[ConflictReviewResult, LessonTransitionResult | None]:
    """Run §8.3 Conflict Review for ``pending_conflict_check`` lesson without altering active lessons."""
    if not isinstance(candidate, LessonRecord) or not isinstance(policy, LessonEgressPolicy):
        raise _invalid()
    if not isinstance(active_lessons, Sequence) or not all(isinstance(x, LessonRecord) for x in active_lessons):
        raise _invalid("active_lessons must be a sequence of LessonRecord")
    if candidate.quarantined:
        return _not_run(candidate.state, "not_run_quarantined"), None
    if candidate.state is not LessonState.PENDING_CONFLICT_CHECK:
        return _not_run(candidate.state, f"not_run_state_{candidate.state.value}"), None
    overlapping = [
        item for item in active_lessons
        if item.state is LessonState.ACTIVE
        and item.lesson_id != candidate.lesson_id and item.owner_id == candidate.owner_id
        and not item.quarantined and conditions_overlap(candidate.applicability, item.applicability)
    ]
    overlap_ids = tuple(item.lesson_id for item in overlapping)
    if not overlapping:
        return _activate_checked(
            candidate, mode=ConflictReviewMode.RULES_NO_OVERLAP, overlap_ids=(), invocations=0,
            reason="rules_no_overlap", actor=actor, policy=policy, recorded_at=recorded_at,
        )
    if not policy.jev_enabled or conflict_checker is None:
        return _held_pending(overlap_ids, 0, "rules_overlap_jev_disabled")
    if not _check_lineage_egress(candidate, policy)[0] or any(
        not _check_lineage_egress(e, policy)[0] for e in overlapping
    ):
        return _held_pending(overlap_ids, 0, "rules_overlap_egress_denied")
    if not _validate_clean_l0_for_egress(candidate) or any(not _validate_clean_l0_for_egress(e) for e in overlapping):
        return _held_pending(overlap_ids, 0, "rules_overlap_egress_sanitization_blocked")

    invocations = 0
    for existing in overlapping:
        overlap_cond = intersect_conditions(candidate.applicability, existing.applicability)
        if overlap_cond is None:
            continue
        payload = JevConflictPayload(
            candidate.l0_summary, candidate.applicability, existing.l0_summary, existing.applicability, overlap_cond
        )
        invocations += 1
        try:
            verdict = conflict_checker.check_conflict(payload)
        except BrainError:
            return _held_pending(overlap_ids, invocations, "jev_error_fallback_pending")
        if not isinstance(verdict, JevConflictVerdict) or verdict.status != "ok" or verdict.conflicts is None:
            return _held_pending(overlap_ids, invocations, "jev_invalid_fallback_pending")
        if verdict.conflicts is True:
            spec = require_transition(LessonState.PENDING_CONFLICT_CHECK, LessonState.CONFLICTED, actor)
            conflicted = replace(candidate, state=LessonState.CONFLICTED, conflict_review_passed=False)
            refs = (verdict.invocation_id,) if verdict.invocation_id else ()
            entry = LessonLedgerEntry(
                spec.ledger_event, candidate.lesson_id, candidate.revision, LessonState.PENDING_CONFLICT_CHECK,
                LessonState.CONFLICTED, actor, "jev_conflict_detected", refs, policy.policy_epoch, recorded_at,
                metadata={"conflicting_active_lesson_id": existing.lesson_id},
            )
            res = ConflictReviewResult(
                ConflictReviewOutcome.CONFLICTED, False, ConflictReviewMode.JEV_CONFLICT,
                overlap_ids, (existing.lesson_id,), LessonState.CONFLICTED, invocations, "jev_conflict_detected",
            )
            return res, LessonTransitionResult(conflicted, entry)
    return _activate_checked(
        candidate, mode=ConflictReviewMode.JEV_CLEARED, overlap_ids=overlap_ids, invocations=invocations,
        reason="jev_cleared", actor=actor, policy=policy, recorded_at=recorded_at,
    )


def resolve_conflicted_lesson(
    lesson: LessonRecord, *, target_state: LessonState, approval: LessonApprovalEvidence, policy_epoch: int,
    recorded_at: str, narrowed_applicability: ApplicabilityCondition | None = None, superseded_by: str | None = None,
    expected_store_id: str | None = None, current_trust_generation: int | None = None,
) -> LessonTransitionResult:
    """Resolve a ``conflicted`` lesson under owner approval (PROPOSED / pending owner approval, §19)."""
    if lesson.state is not LessonState.CONFLICTED:
        raise _invalid("resolve_conflicted_lesson requires conflicted lesson")
    spec = require_transition(LessonState.CONFLICTED, target_state, approval.actor)
    err = validate_approval_tuple(
        approval, expected_action=approval.action, lesson=lesson,
        expected_store_id=expected_store_id, current_trust_generation=current_trust_generation,
    )
    if err is not None:
        raise _invalid(err)
    if target_state is LessonState.ACTIVE:
        if lesson.quarantined:
            raise _invalid("cannot activate quarantined lesson")
        new_app = narrowed_applicability if narrowed_applicability is not None else lesson.applicability
        new_digest = compute_lesson_content_digest(lesson.l0_summary, lesson.content, new_app)
        updated = replace(
            lesson, state=LessonState.ACTIVE, applicability=new_app, content_digest=new_digest,
            conflict_review_passed=True, conflict_checked_epoch=policy_epoch,
        )
    elif target_state is LessonState.SUPERSEDED:
        if superseded_by is None:
            raise _invalid("superseded_by required")
        updated = replace(
            lesson, state=LessonState.SUPERSEDED, superseded_by=superseded_by, conflict_review_passed=False
        )
    else:
        updated = replace(lesson, state=target_state, conflict_review_passed=False)
    bump = target_state is LessonState.REVOKED
    entry = LessonLedgerEntry(
        spec.ledger_event, lesson.lesson_id, lesson.revision, LessonState.CONFLICTED, target_state,
        approval.actor, f"owner_resolved_{target_state.value}", (approval.approval_id,),
        policy_epoch + (1 if bump else 0), recorded_at,
    )
    return LessonTransitionResult(updated, entry, policy_epoch_incremented=bump)


def reactivate_from_suspended(
    lesson: LessonRecord, *, active_lessons: Sequence[LessonRecord], approval: LessonApprovalEvidence,
    policy_epoch: int, recorded_at: str, expected_store_id: str | None = None,
    current_trust_generation: int | None = None,
) -> LessonTransitionResult:
    """Reactivate ``suspended`` directly to ``active`` only if conflict-safe; else ``pending_conflict_check``."""
    if lesson.state is not LessonState.SUSPENDED:
        raise _invalid("reactivate_from_suspended requires suspended lesson")
    if not isinstance(active_lessons, Sequence) or not all(isinstance(x, LessonRecord) for x in active_lessons):
        raise _invalid("active_lessons must be a sequence of LessonRecord")
    err = validate_approval_tuple(
        approval, expected_action=approval.action, lesson=lesson,
        expected_store_id=expected_store_id, current_trust_generation=current_trust_generation,
    )
    if err is not None:
        raise _invalid(err)
    has_overlap = any(
        item.state is LessonState.ACTIVE and item.lesson_id != lesson.lesson_id
        and item.owner_id == lesson.owner_id and conditions_overlap(lesson.applicability, item.applicability)
        for item in active_lessons
    )
    safe_direct = lesson.conflict_review_passed and not lesson.quarantined and not has_overlap
    target = LessonState.ACTIVE if safe_direct else LessonState.PENDING_CONFLICT_CHECK
    spec = require_transition(LessonState.SUSPENDED, target, approval.actor)
    updated = replace(
        lesson, state=target, conflict_review_passed=target is LessonState.ACTIVE,
        conflict_checked_epoch=policy_epoch if target is LessonState.ACTIVE else None,
    )
    reason = "reactivated_conflict_free" if target is LessonState.ACTIVE else "reactivation_requires_conflict_check"
    entry = LessonLedgerEntry(
        spec.ledger_event, lesson.lesson_id, lesson.revision, LessonState.SUSPENDED, target,
        approval.actor, reason, (approval.approval_id,), policy_epoch, recorded_at,
    )
    return LessonTransitionResult(updated, entry)


def evaluate_lesson_lifecycle_oracle(
    lesson: LessonRecord, *, active_lessons: Sequence[LessonRecord], policy: LessonEgressPolicy,
    conflict_checker: ConflictCheckerPort | None = None, expected_store_id: str | None = None,
    current_trust_generation: int | None = None, allow_proposed_taxonomy: bool = False,
    recorded_at: str = "2026-12-06T00:00:00Z",
) -> LessonOracleAssessment:
    """Evaluate proof verification, Conflict Review, serving, and egress as independent assertions."""
    current = lesson
    if current.state is LessonState.CANDIDATE:
        proof_res, queued = verify_and_queue_conflict_check(
            current, policy_epoch=policy.policy_epoch, recorded_at=recorded_at, expected_store_id=expected_store_id,
            current_trust_generation=current_trust_generation, allow_proposed_taxonomy=allow_proposed_taxonomy,
        )
        if queued is not None:
            current = queued.lesson
    else:
        proof_res = verify_lesson_proof(
            current, current.proof_lineage, expected_store_id=expected_store_id,
            current_trust_generation=current_trust_generation, allow_proposed_taxonomy=allow_proposed_taxonomy,
        )

    if current.state is LessonState.PENDING_CONFLICT_CHECK:
        conflict_res, reviewed = run_conflict_review(
            current, active_lessons, policy=policy, conflict_checker=conflict_checker, recorded_at=recorded_at
        )
        if reviewed is not None:
            current = reviewed.lesson
    elif current.state is LessonState.ACTIVE and current.conflict_review_passed:
        conflict_res = ConflictReviewResult(
            ConflictReviewOutcome.PASSED, True, ConflictReviewMode.RULES_NO_OVERLAP,
            (), (), LessonState.ACTIVE, 0, "already_conflict_checked",
        )
    elif current.state is LessonState.CONFLICTED:
        conflict_res = ConflictReviewResult(
            ConflictReviewOutcome.CONFLICTED, False, ConflictReviewMode.JEV_CONFLICT,
            (), (), LessonState.CONFLICTED, 0, "awaiting_conflict_resolution",
        )
    else:
        conflict_res = _not_run(current.state, f"not_run_state_{current.state.value}")
    return LessonOracleAssessment(
        proof_res, conflict_res, evaluate_serving_eligibility(current, policy=policy),
        evaluate_lesson_egress(current, policy), current,
    )


def _dedupe_proof_lineage(proofs: Sequence[LessonProofRecord]) -> tuple[LessonProofRecord, ...]:
    by_digest: dict[str, LessonProofRecord] = {}
    by_id_digest: dict[str, str] = {}
    for proof in proofs:
        dig = proof.proof_digest()
        prev_dig = by_id_digest.get(proof.proof_id)
        if prev_dig is not None and prev_dig != dig:
            raise _invalid("conflicting proof_id with different proof digest")
        by_id_digest[proof.proof_id] = dig
        by_digest.setdefault(dig, proof)
    return tuple(by_digest.values())


def merge_lessons(
    lesson_a: LessonRecord, lesson_b: LessonRecord, *, merged_lesson_id: str, merged_l0: str, merged_content: str,
    merged_applicability: ApplicabilityCondition, actor: str, merged_at: str, policy_epoch: int,
    revision_epoch: int = 0, approval: LessonApprovalEvidence | None = None,
    expected_store_id: str | None = None, current_trust_generation: int | None = None,
) -> LessonMergeResult:
    """Merge two lessons preserving provenance, source lineage, and deduped proof lineage (PROPOSED §19)."""
    if not isinstance(lesson_a, LessonRecord) or not isinstance(lesson_b, LessonRecord):
        raise _invalid()
    if lesson_a.lesson_id == lesson_b.lesson_id or lesson_a.owner_id != lesson_b.owner_id:
        raise _invalid("merge requires two distinct same-owner lessons")
    if lesson_a.claim_type is not lesson_b.claim_type or lesson_a.taxonomy_kind is not lesson_b.taxonomy_kind:
        raise _invalid("merge requires matching claim_type and taxonomy_kind")
    if lesson_a.quarantined or lesson_b.quarantined:
        raise _invalid("cannot merge quarantined lessons")
    content_digest = compute_lesson_content_digest(merged_l0, merged_content, merged_applicability)
    if approval is not None:
        if (
            approval.owner_id != lesson_a.owner_id or approval.lesson_id != merged_lesson_id
            or approval.content_digest != content_digest
        ):
            raise _invalid("merge approval subject or digest mismatch")
        if expected_store_id is not None and approval.store_id != expected_store_id:
            raise _invalid("merge approval store mismatch")
        if current_trust_generation is not None and approval.trust_generation != current_trust_generation:
            raise _invalid("merge approval stale trust_generation")

    sup_a, sup_b = (
        supersede_lesson(
            src, superseded_by=merged_lesson_id, actor=actor,
            reason_code="merged_into_replacement", recorded_at=merged_at, policy_epoch=policy_epoch,
        )
        for src in (lesson_a, lesson_b)
    )
    deduped_proofs = _dedupe_proof_lineage((*lesson_a.proof_lineage, *lesson_b.proof_lineage))
    origins = tuple(sorted(set(lesson_a.provenance.origin_lesson_ids) | set(lesson_b.provenance.origin_lesson_ids)))
    parent_refs = {
        (lesson_a.lesson_id, lesson_a.revision, lesson_a.content_digest),
        (lesson_b.lesson_id, lesson_b.revision, lesson_b.content_digest),
    }
    parents = tuple(sorted(set(lesson_a.provenance.merged_from) | set(lesson_b.provenance.merged_from) | parent_refs))
    rule_status = "owner_approved" if approval is not None else MERGE_RULE_PROPOSED_STATUS
    provenance = LessonProvenance(
        origin_lesson_ids=origins, merged_from=parents, created_by=actor, created_at=merged_at,
        merge_actor=actor, merge_approval_id=approval.approval_id if approval is not None else None,
        merge_rule_status=rule_status,
    )
    has_tool = any(p.source is EvidenceSource.TOOL_OBSERVED for p in deduped_proofs)
    probe = LessonRecord(
        lesson_id=merged_lesson_id, revision=1, revision_epoch=revision_epoch, owner_id=lesson_a.owner_id,
        repo_id=lesson_a.repo_id, kind=lesson_a.kind, claim_type=lesson_a.claim_type,
        taxonomy_kind=lesson_a.taxonomy_kind, l0_summary=merged_l0, content=merged_content,
        content_digest=content_digest, applicability=merged_applicability, state=LessonState.CANDIDATE,
        source=EvidenceSource.TOOL_OBSERVED if has_tool else lesson_a.source,
        lineage=frozenset((*lesson_a.lineage, *lesson_b.lineage)),
        unknown_source=lesson_a.unknown_source or lesson_b.unknown_source,
        proof_lineage=deduped_proofs, provenance=provenance,
    )
    proof_res = verify_lesson_proof(probe, deduped_proofs)
    next_state = LessonState.PENDING_CONFLICT_CHECK if proof_res.verified else LessonState.CANDIDATE
    merged_lesson = replace(
        probe, state=next_state,
        source=EvidenceSource.TOOL_OBSERVED if proof_res.measured_effective else probe.source,
        measured_effective=proof_res.measured_effective, conflict_review_passed=False,
    )
    entry = LessonLedgerEntry(
        "lesson.merged", merged_lesson_id, 1, None, next_state, actor, rule_status,
        tuple(p.proof_id for p in deduped_proofs), policy_epoch, merged_at,
        metadata={
            "deduped_proof_count": len(deduped_proofs), "independent_proof_count": proof_res.independent_proof_count,
            "merged_parent_ids": [lesson_a.lesson_id, lesson_b.lesson_id],
        },
    )
    return LessonMergeResult(
        merged_lesson, (sup_a, sup_b), entry, len(deduped_proofs), proof_res.independent_proof_count
    )


def send_egress_lesson_batch(
    lessons: Sequence[LessonRecord], *, policy: LessonEgressPolicy, receiver: EgressReceiverPort,
    request_kind: str = "selection_lessons",
) -> EgressBatchDispatchResult:
    """Filter batch against live egress policy immediately before send; never leak internal refs."""
    if not isinstance(policy, LessonEgressPolicy) or not isinstance(lessons, Sequence):
        raise _invalid()
    if request_kind != "selection_lessons" or len(lessons) > MAX_BATCH_LESSONS:
        raise _invalid("invalid batch request_kind or length")
    if not all(isinstance(lesson, LessonRecord) for lesson in lessons):
        raise _invalid()
    if len({lesson.lesson_id for lesson in lessons}) != len(lessons):
        raise _invalid("duplicate lesson_id in egress batch")
    included_ids, local_only_ids = [], []
    excluded_reasons: dict[str, str] = {}
    outbound_items: list[OutboundEgressLessonItem] = []

    for lesson in lessons:
        serving = evaluate_serving_eligibility(lesson, policy=policy)
        if not serving.eligible:
            excluded_reasons[lesson.lesson_id] = serving.reason_code
            continue
        if not policy.jev_enabled:
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = "jev_disabled"
            continue
        egress = evaluate_lesson_egress(lesson, policy)
        if not egress.eligible:
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = egress.reason_code
            continue
        if not _validate_clean_l0_for_egress(lesson):
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = "outbound_privacy_or_ref_leak"
            continue
        cand_ref = f"cand-{len(outbound_items)}"
        outbound_items.append(OutboundEgressLessonItem(cand_ref, lesson.l0_summary, lesson.applicability))
        included_ids.append(lesson.lesson_id)

    batch = (
        OutboundEgressBatch(policy.policy_epoch, tuple(outbound_items), request_kind)
        if policy.jev_enabled and outbound_items else None
    )
    if batch is not None:
        receiver.send_batch(batch)
    inc, loc = tuple(included_ids), tuple(local_only_ids)
    trace = EgressDispatchTrace(
        policy.policy_epoch, policy.jev_enabled, inc, loc, excluded_reasons, len(outbound_items)
    )
    return EgressBatchDispatchResult(batch is not None, inc, loc, excluded_reasons, batch, trace)


__all__ = [
    "MERGE_RULE_PROPOSED_STATUS", "ConflictReviewMode", "ConflictReviewOutcome", "ConflictReviewResult",
    "EgressBatchDispatchResult", "EgressDispatchTrace", "EgressEligibilityResult", "LessonMergeResult",
    "LessonOracleAssessment", "conditions_overlap", "evaluate_lesson_egress", "evaluate_lesson_lifecycle_oracle",
    "intersect_conditions", "merge_lessons", "reactivate_from_suspended", "resolve_conflicted_lesson",
    "run_conflict_review", "send_egress_lesson_batch",
]
