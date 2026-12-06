"""Internal immutable transition table specs and result DTOs for SP5 Stream C lessons."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    CommandObservation,
    EvidenceSource,
    IngestionChannel,
    InterveningChange,
    LessonApprovalEvidence,
    LessonEgressPolicy,
    LessonJsonMixin,
    LessonLedgerEntry,
    LessonProofRecord,
    LessonRecord,
    LessonState,
    ProofTaxonomyKind,
    SourceVerification,
)


def invalid_lesson_input(message: str = "invalid lesson transition") -> BrainError:
    """Return canonical INVALID_INPUT BrainError for lesson lifecycle validation."""
    return BrainError(ErrorCode.INVALID_INPUT, message)


@dataclass(frozen=True)
class TransitionSpec(LessonJsonMixin):
    """One row of the §8.3/§19 lesson lifecycle transition table."""

    from_state: LessonState | None
    to_state: LessonState
    allowed_actors: tuple[str, ...]
    evidence_rule: str
    applicability_rule: str
    ledger_event: str
    result_summary: str
    approval_status: str


_S = LessonState
_TRANSITION_ROWS: tuple[tuple[_S | None, _S, tuple[str, ...], str, str, str, str, str], ...] = (
    (None, _S.CANDIDATE, ("principal", "system:worker:reflection", "system:worker:skill-review"),
     "privacy-filtered text, server-assigned source, task lineage",
     "non-empty normalized applicability condition", "lesson.created",
     "stored as candidate; unverified; not serving", "pinned"),
    (_S.CANDIDATE, _S.VERIFIED, ("system:verifier", "user:cli", "review_web"),
     "verified_host tool_observed red->green proof OR lesson_confirm ApprovalReceipt",
     "conclusion_scope covers lesson applicability", "lesson.verified",
     "verified (measured_effective only for tool_observed); not conflict-checked", "pinned"),
    (_S.VERIFIED, _S.PENDING_CONFLICT_CHECK, ("system:worker:conflict-review",),
     "verified state with intact proof/approval binding",
     "canonical applicability condition ready for overlap scan", "lesson.conflict_check_queued",
     "queued for Conflict Review before first serving", "pinned"),
    (_S.PENDING_CONFLICT_CHECK, _S.ACTIVE, ("system:worker:conflict-review",),
     "rules zero overlap OR Jev ON + dual egress allowed + Jev conflicts=False",
     "disjoint from active lessons OR Jev-cleared on overlap C", "lesson.activated",
     "active and eligible for local serving", "pinned"),
    (_S.PENDING_CONFLICT_CHECK, _S.CONFLICTED, ("system:worker:conflict-review",),
     "Jev ON + dual egress allowed + Jev conflicts=True on overlap C",
     "overlaps >= 1 active lesson on condition C", "lesson.conflicted",
     "new lesson awaits review; existing active lesson stays active", "pinned"),
    (_S.CONFLICTED, _S.ACTIVE, ("user:cli", "review_web"),
     "owner ApprovalReceipt resolving conflict",
     "applicability narrowed or owner overrides conflict", "lesson.conflict_resolved_activated",
     "conflict resolved; active and eligible to serve", "PROPOSED / pending owner approval"),
    (_S.CONFLICTED, _S.SUSPENDED, ("user:cli", "review_web", "system:policy"),
     "owner hold decision or policy hold", "any", "lesson.suspended",
     "suspended; not eligible to serve", "PROPOSED / pending owner approval"),
    (_S.ACTIVE, _S.SUSPENDED, ("user:cli", "review_web", "system:policy"),
     "owner suspend approval or temporary policy hold", "any", "lesson.suspended",
     "temporarily withdrawn; not eligible to serve", "PROPOSED / pending owner approval"),
    (_S.SUSPENDED, _S.ACTIVE, ("user:cli", "review_web"),
     "owner reactivation ApprovalReceipt with intact conflict clearance",
     "applicability unchanged and no unreviewed overlapping active lesson", "lesson.reactivated",
     "reactivated; eligible to serve", "PROPOSED / pending owner approval"),
    (_S.SUSPENDED, _S.PENDING_CONFLICT_CHECK, ("user:cli", "review_web", "system:worker:conflict-review"),
     "owner reactivation request when active corpus or condition changed",
     "re-checked against current active lessons", "lesson.conflict_check_queued",
     "re-queued for Conflict Review; not serving yet", "PROPOSED / pending owner approval"),
    (_S.ACTIVE, _S.DORMANT, ("system:worker:measurement", "user:cli"),
     "holdout harm detection or staleness demotion", "any", "lesson.demoted_dormant",
     "demoted; conflict_review_passed cleared; not serving", "PROPOSED / pending owner approval"),
    (_S.DORMANT, _S.PENDING_CONFLICT_CHECK, ("system:verifier", "user:cli"),
     "new independent proof (tool_observed or user_confirmed for preference)",
     "valid conclusion_scope covering applicability", "lesson.reactivation_queued",
     "must re-pass Conflict Review before returning to active", "pinned"),
    *(
        (src, _S.SUPERSEDED, ("user:cli", "review_web", "system:worker:merge"),
         "replacement or merged lesson id + approval where required",
         "replacement covers or merges scope", "lesson.superseded",
         "terminal; replaced by superseded_by; never serves again", "PROPOSED / pending owner approval")
        for src in (_S.VERIFIED, _S.PENDING_CONFLICT_CHECK, _S.ACTIVE, _S.CONFLICTED, _S.SUSPENDED, _S.DORMANT)
    ),
    *(
        (src, _S.REVOKED, ("user:cli", "review_web", "system:policy"),
         "owner revocation ApprovalReceipt or privacy/quarantine enforcement", "any",
         "lesson.revoked", "terminal; policy_epoch increments; never serves again", "pinned")
        for src in (
            _S.CANDIDATE, _S.VERIFIED, _S.PENDING_CONFLICT_CHECK, _S.ACTIVE,
            _S.CONFLICTED, _S.SUSPENDED, _S.DORMANT,
        )
    ),
)

TRANSITION_TABLE: tuple[TransitionSpec, ...] = tuple(TransitionSpec(*row) for row in _TRANSITION_ROWS)
ALLOWED_TRANSITIONS: Mapping[tuple[LessonState | None, LessonState], TransitionSpec] = MappingProxyType(
    {(spec.from_state, spec.to_state): spec for spec in TRANSITION_TABLE}
)
TERMINAL_LESSON_STATES: frozenset[LessonState] = frozenset({LessonState.SUPERSEDED, LessonState.REVOKED})


@dataclass(frozen=True)
class ProofVerificationResult(LessonJsonMixin):
    """Assertion (1): whether evidence satisfies §8.2 verification criteria."""

    verified: bool
    reason_code: str
    independent_proof_count: int
    unique_independence_keys: tuple[tuple[str, str, str], ...]
    measured_effective: bool
    agreement_only: bool
    resulting_state_hint: LessonState


@dataclass(frozen=True)
class ServingEligibilityResult(LessonJsonMixin):
    """Assertion (3): whether the lesson is eligible for local serving right now."""

    eligible: bool
    reason_code: str
    lesson_state: LessonState
    conflict_review_passed: bool
    quarantined: bool


@dataclass(frozen=True)
class LessonTransitionResult(LessonJsonMixin):
    """Atomic state-transition output pairing updated ``LessonRecord`` and ``LessonLedgerEntry``."""

    lesson: LessonRecord
    ledger_entry: LessonLedgerEntry
    policy_epoch_incremented: bool = False


def normalize_evidence_submission(
    *,
    proof_id: str,
    lesson_id: str,
    lesson_revision: int,
    taxonomy_kind: ProofTaxonomyKind,
    channel: IngestionChannel,
    task_id: str,
    session_ref: str | None,
    source_snapshot_id: str,
    claim_criterion: str,
    conclusion_scope: ApplicabilityCondition,
    native_host_receipt_verified: bool = False,
    client_claimed_source: str | None = None,
    red_run: CommandObservation | None = None,
    intervening_change: InterveningChange | None = None,
    green_run: CommandObservation | None = None,
    approval: LessonApprovalEvidence | None = None,
    observation_summary: str | None = None,
) -> LessonProofRecord:
    """Assign ``source`` and ``source_verification`` strictly from channel/receipts; ignore client claims."""
    _ = client_claimed_source  # Untrusted client claims are never honored (§8.2).
    if type(native_host_receipt_verified) is not bool:
        raise invalid_lesson_input("boolean native_host_receipt_verified required")
    if channel is IngestionChannel.SUBMIT_EPISODE:
        if session_ref is None:
            raise invalid_lesson_input("submit_episode requires session_ref")
        source, verification = EvidenceSource.AGENT_REPORTED, SourceVerification.UNAVAILABLE
    elif channel is IngestionChannel.CAPTURE_ADAPTER:
        if session_ref is None:
            raise invalid_lesson_input("capture_adapter requires session_ref")
        source = EvidenceSource.TOOL_OBSERVED
        verification = (
            SourceVerification.VERIFIED_HOST if native_host_receipt_verified else SourceVerification.UNVERIFIED
        )
    elif channel is IngestionChannel.APPROVAL_GATE:
        if approval is None or approval.action != "lesson_confirm":
            raise invalid_lesson_input("approval_gate submission requires lesson_confirm approval")
        source, verification = EvidenceSource.USER_CONFIRMED, SourceVerification.VERIFIED_HOST
    else:
        raise invalid_lesson_input("invalid ingestion channel")

    is_gate = channel is IngestionChannel.APPROVAL_GATE
    return LessonProofRecord(
        proof_id=proof_id,
        lesson_id=lesson_id,
        lesson_revision=lesson_revision,
        taxonomy_kind=taxonomy_kind,
        channel=channel,
        source=source,
        source_verification=verification,
        task_id=task_id,
        session_ref=session_ref,
        source_snapshot_id=source_snapshot_id,
        claim_criterion=claim_criterion,
        conclusion_scope=conclusion_scope,
        red_run=None if is_gate else red_run,
        intervening_change=None if is_gate else intervening_change,
        green_run=None if is_gate else green_run,
        approval=approval,
        observation_summary=observation_summary,
    )


def merged_target_map(lesson: LessonRecord) -> dict[tuple[str, int], tuple[str, int]]:
    """Build ``(lesson_id, revision) -> (content_digest, revision_epoch)`` from merged provenance."""
    epochs: dict[tuple[str, int], int] = {}
    for pid, prev, pepoch in lesson.provenance.merged_from_epochs:
        prev_ep = epochs.get((pid, prev))
        if prev_ep is not None and prev_ep != pepoch:
            raise invalid_lesson_input("conflicting merged parent epoch")
        epochs[(pid, prev)] = pepoch
    targets: dict[tuple[str, int], tuple[str, int]] = {}
    for pid, prev, pdigest in lesson.provenance.merged_from:
        if (pid, prev) not in epochs:
            raise invalid_lesson_input("missing merged parent epoch")
        ep = epochs[(pid, prev)]
        cur = targets.get((pid, prev))
        if cur is not None and cur != (pdigest, ep):
            raise invalid_lesson_input("conflicting merged parent digest")
        targets[(pid, prev)] = (pdigest, ep)
    return targets


def uc_proof_subject_error(
    proof: LessonProofRecord,
    lesson: LessonRecord,
    merged_targets: Mapping[tuple[str, int], tuple[str, int]],
) -> str | None:
    """Validate outer proof subject and inner approval subject/revision/epoch before fallback checks."""
    key = (proof.lesson_id, proof.lesson_revision)
    direct = key == (lesson.lesson_id, lesson.revision)
    if not direct and key not in merged_targets:
        return "rejected_approval_subject_mismatch"
    if proof.approval is None:
        return "rejected_missing_approval"
    if (proof.approval.lesson_id, proof.approval.lesson_revision) != key:
        return "rejected_approval_subject_mismatch"
    expected_epoch = lesson.revision_epoch if direct else merged_targets[key][1]
    if proof.approval.lesson_revision_epoch != expected_epoch:
        return "rejected_approval_epoch_mismatch"
    return None


def check_user_confirmed_admission(
    lesson: LessonRecord,
    policy: LessonEgressPolicy,
    merge_approval: LessonApprovalEvidence | None,
    validate_tuple_fn: Callable[..., str | None],
    validate_subject_fn: Callable[..., str | None],
    *,
    require_merge_approval: bool = True,
) -> tuple[str, bool] | None:
    """Enforce live owner/store/trust-generation binding and merge approval for USER_CONFIRMED admission."""
    uc_proofs = [p for p in lesson.proof_lineage if p.source is EvidenceSource.USER_CONFIRMED]
    if lesson.state in (LessonState.CANDIDATE, LessonState.DORMANT):
        return None
    if lesson.source is not EvidenceSource.USER_CONFIRMED and not uc_proofs:
        return None
    if not uc_proofs:
        return "rejected_missing_approval", False
    try:
        merged_targets = merged_target_map(lesson)
    except BrainError:
        return "rejected_approval_subject_mismatch", False
    for uc_p in uc_proofs:
        if (subj_err := uc_proof_subject_error(uc_p, lesson, merged_targets)) is not None:
            return subj_err, False
    has_live_direct = False
    for uc_p in uc_proofs:
        if (uc_p.lesson_id, uc_p.lesson_revision) == (lesson.lesson_id, lesson.revision):
            err = validate_tuple_fn(
                uc_p.approval,
                expected_actions=("lesson_confirm",),
                lesson=lesson,
                expected_store_id=policy.store_id,
                current_trust_generation=policy.trust_generation,
            )
            if err is not None:
                return err, False
            has_live_direct = True
    if has_live_direct:
        return None
    has_ancestor_uc = False
    for uc_p in uc_proofs:
        target = merged_targets.get((uc_p.lesson_id, uc_p.lesson_revision))
        if target is None:
            return "rejected_approval_subject_mismatch", False
        has_ancestor_uc = True
        target_digest, target_epoch = target
        err = validate_subject_fn(
            uc_p.approval,
            expected_actions=("lesson_confirm",),
            expected_owner_id=lesson.owner_id,
            expected_lesson_id=uc_p.lesson_id,
            expected_lesson_revision=uc_p.lesson_revision,
            expected_content_digest=target_digest,
            expected_store_id=policy.store_id,
            current_trust_generation=policy.trust_generation,
            expected_lesson_revision_epoch=target_epoch,
        )
        if err is not None:
            return err, False
    if has_ancestor_uc:
        if lesson.provenance.merge_rule_status != "owner_approved" or lesson.provenance.merge_approval_id is None:
            return "rejected_missing_merge_approval", False
        if require_merge_approval:
            if merge_approval is None:
                return "rejected_missing_merge_approval", False
            m_err = validate_tuple_fn(
                merge_approval,
                expected_actions=("approve",),
                lesson=lesson,
                expected_store_id=policy.store_id,
                current_trust_generation=policy.trust_generation,
            )
            if m_err is not None:
                return m_err, False
            if merge_approval.approval_id != lesson.provenance.merge_approval_id:
                return "rejected_merge_approval_id_mismatch", False
    return None
