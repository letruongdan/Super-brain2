"""Pure lesson lifecycle state machine, server source assignment, and proof verification oracle (§8.1–8.4, §19)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

from superbrain.core.jsonvalue import JsonValue
from superbrain.domain.lessons._lifecycle_types import (
    ALLOWED_TRANSITIONS,
    TERMINAL_LESSON_STATES,
    TRANSITION_TABLE,
    LessonTransitionResult,
    ProofVerificationResult,
    ServingEligibilityResult,
    TransitionSpec,
    check_user_confirmed_admission,
    merged_target_map,
    normalize_evidence_submission,
    uc_proof_subject_error,
)
from superbrain.domain.lessons._lifecycle_types import (
    invalid_lesson_input as _invalid,
)
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    ClaimType,
    EvidenceSource,
    LessonApprovalEvidence,
    LessonEgressPolicy,
    LessonLedgerEntry,
    LessonProofRecord,
    LessonRecord,
    LessonState,
    ProofTaxonomyKind,
    SourceVerification,
    compute_lesson_content_digest,
    parse_utc_timestamp,
)


def scope_covers_lesson(
    broader: ApplicabilityCondition, narrower: ApplicabilityCondition, *, allow_wildcard_parent: bool = False
) -> bool:
    """Return True iff ``broader`` covers every context matched by ``narrower``."""
    if not (allow_wildcard_parent and broader.topic == "*") and broader.topic != narrower.topic:
        return False
    dims = (
        (broader.os_families, narrower.os_families),
        (broader.harnesses, narrower.harnesses),
        (broader.languages, narrower.languages),
        (broader.tags, narrower.tags),
    )
    return not any(p_vals and (not l_vals or not set(l_vals).issubset(set(p_vals))) for p_vals, l_vals in dims)


def has_valid_content_digest(lesson: LessonRecord) -> bool:
    """Verify ``lesson.content_digest`` matches ``(l0_summary, content, applicability)``."""
    computed = compute_lesson_content_digest(lesson.l0_summary, lesson.content, lesson.applicability)
    return computed == lesson.content_digest


def check_policy_admission(
    lesson: LessonRecord,
    *,
    policy: LessonEgressPolicy | None = None,
    requesting_owner_id: str | None = None,
    merge_approval: LessonApprovalEvidence | None = None,
    require_merge_approval: bool = True,
) -> tuple[str, bool] | None:
    """Return ``(reason_code, quarantined_flag)`` if policy, ownership, quarantine, tombstone, or digest blocks."""
    if not has_valid_content_digest(lesson):
        return "ineligible_digest_mismatch", False
    if lesson.quarantined:
        return "ineligible_quarantined", True
    if policy is None:
        return "ineligible_policy_unavailable", False
    if lesson.owner_id != policy.owner_id:
        return "ineligible_owner_mismatch", False
    if lesson.content_digest in policy.quarantined_digests:
        return "ineligible_policy_quarantined", True
    if ("lesson", lesson.lesson_id) in policy.tombstoned_holders:
        return "ineligible_tombstoned", False
    if (
        uc_blocked := check_user_confirmed_admission(
            lesson, policy, merge_approval, validate_approval_tuple, validate_approval_subject,
            require_merge_approval=require_merge_approval,
        )
    ) is not None:
        return uc_blocked
    if requesting_owner_id is not None and lesson.owner_id != requesting_owner_id:
        return "ineligible_owner_mismatch", False
    return None


def _proof_matches_subject(proof: LessonProofRecord, lesson: LessonRecord) -> bool:
    if (proof.lesson_id, proof.lesson_revision) == (lesson.lesson_id, lesson.revision):
        return True
    return any(
        (proof.lesson_id, proof.lesson_revision) == (pid, prev) for pid, prev, _ in lesson.provenance.merged_from
    )


def _validate_bugfix_tool_proof(proof: LessonProofRecord, lesson: LessonRecord) -> str | None:
    if proof.source_verification is not SourceVerification.VERIFIED_HOST:
        return "rejected_unverified_host"
    if proof.red_run is None or proof.intervening_change is None or proof.green_run is None:
        return "rejected_incomplete_red_green_proof"
    if proof.red_run.exit_code == 0:
        return "rejected_red_not_failing"
    if proof.green_run.exit_code != 0:
        return "rejected_green_not_passing"
    if proof.red_run.command != proof.green_run.command:
        return "rejected_command_mismatch"
    red_dt = parse_utc_timestamp(proof.red_run.recorded_at)
    chg_dt = parse_utc_timestamp(proof.intervening_change.changed_at)
    green_dt = parse_utc_timestamp(proof.green_run.recorded_at)
    if not (red_dt < chg_dt <= green_dt):
        return "rejected_temporal_order"
    chg = proof.intervening_change
    if (
        chg.before_snapshot_digest != proof.red_run.snapshot_digest
        or chg.after_snapshot_digest != proof.green_run.snapshot_digest
        or chg.before_snapshot_digest == chg.after_snapshot_digest
    ):
        return "rejected_missing_intervening_change"
    if not scope_covers_lesson(proof.conclusion_scope, lesson.applicability):
        return "rejected_scope_mismatch"
    return None


def validate_approval_subject(
    approval: LessonApprovalEvidence | None,
    *,
    expected_actions: Collection[str],
    expected_owner_id: str,
    expected_lesson_id: str,
    expected_lesson_revision: int,
    expected_content_digest: str,
    expected_store_id: str | None = None,
    current_trust_generation: int | None = None,
    expected_lesson_revision_epoch: int | None = None,
) -> str | None:
    """Validate approval action, owner, subject identity/revision/epoch, digest, store_id, and trust_generation."""
    if isinstance(expected_actions, str) or not expected_actions:
        raise _invalid("non-empty approval action set required")
    if approval is None:
        return "rejected_missing_approval"
    checks = (
        (approval.action not in expected_actions, "rejected_approval_action_mismatch"),
        (approval.owner_id != expected_owner_id, "rejected_approval_owner_mismatch"),
        (
            approval.lesson_id != expected_lesson_id or approval.lesson_revision != expected_lesson_revision,
            "rejected_approval_subject_mismatch",
        ),
        (expected_lesson_revision_epoch is None, "rejected_missing_lesson_revision_epoch"),
        (
            expected_lesson_revision_epoch is not None
            and approval.lesson_revision_epoch != expected_lesson_revision_epoch,
            "rejected_approval_epoch_mismatch",
        ),
        (approval.content_digest != expected_content_digest, "rejected_approval_digest_mismatch"),
        (expected_store_id is None, "rejected_missing_store_id"),
        (expected_store_id is not None and approval.store_id != expected_store_id, "rejected_approval_store_mismatch"),
        (current_trust_generation is None, "rejected_missing_trust_generation"),
        (
            current_trust_generation is not None and approval.trust_generation != current_trust_generation,
            "rejected_stale_trust_generation",
        ),
    )
    return next((code for failed, code in checks if failed), None)


def validate_approval_tuple(
    approval: LessonApprovalEvidence | None,
    *,
    expected_actions: Collection[str],
    lesson: LessonRecord,
    expected_store_id: str | None = None,
    current_trust_generation: int | None = None,
    expected_content_digest: str | None = None,
) -> str | None:
    """Validate action, digest integrity, subject/epoch binding, store_id, and trust_generation."""
    if isinstance(expected_actions, str) or not expected_actions:
        raise _invalid("non-empty approval action set required")
    if approval is None:
        return "rejected_missing_approval"
    if not has_valid_content_digest(lesson):
        return "rejected_lesson_digest_mismatch"
    target_digest = expected_content_digest if expected_content_digest is not None else lesson.content_digest
    return validate_approval_subject(
        approval,
        expected_actions=expected_actions,
        expected_owner_id=lesson.owner_id,
        expected_lesson_id=lesson.lesson_id,
        expected_lesson_revision=lesson.revision,
        expected_content_digest=target_digest,
        expected_store_id=expected_store_id,
        current_trust_generation=current_trust_generation,
        expected_lesson_revision_epoch=lesson.revision_epoch,
    )


def _user_confirmed_result(lesson: LessonRecord, keys: tuple[tuple[str, str, str], ...]) -> ProofVerificationResult:
    is_tech = lesson.claim_type is ClaimType.TECHNICAL
    reason = "verified_user_confirmed_agreement_only" if is_tech else "verified_user_confirmed_preference"
    return ProofVerificationResult(True, reason, len(keys), keys, False, is_tech, LessonState.VERIFIED)


def _check_tool_proof_for_taxonomy(proof: LessonProofRecord, lesson: LessonRecord) -> str | None:
    if proof.source_verification is not SourceVerification.VERIFIED_HOST:
        return "rejected_unverified_host"
    if lesson.taxonomy_kind is ProofTaxonomyKind.BUGFIX:
        return _validate_bugfix_tool_proof(proof, lesson)
    if lesson.taxonomy_kind is ProofTaxonomyKind.WORLD:
        ok = bool(proof.observation_summary) and scope_covers_lesson(proof.conclusion_scope, lesson.applicability)
        return None if ok else "rejected_incomplete_world_observation"
    if lesson.taxonomy_kind is ProofTaxonomyKind.SUCCESSFUL_STRATEGY:
        ok = (
            proof.green_run is not None
            and proof.green_run.exit_code == 0
            and scope_covers_lesson(proof.conclusion_scope, lesson.applicability)
        )
        return None if ok else "rejected_incomplete_strategy_observation"
    return "rejected_taxonomy_source_mismatch"


def _verify_user_confirmed_proof(
    proof: LessonProofRecord,
    lesson: LessonRecord,
    *,
    merged_targets: Mapping[tuple[str, int], tuple[str, int]],
    expected_store_id: str | None,
    current_trust_generation: int | None,
    merge_approval: LessonApprovalEvidence | None,
) -> str | None:
    if (proof.lesson_id, proof.lesson_revision) == (lesson.lesson_id, lesson.revision):
        return validate_approval_tuple(
            proof.approval, expected_actions=("lesson_confirm",), lesson=lesson,
            expected_store_id=expected_store_id, current_trust_generation=current_trust_generation,
        )
    target = merged_targets.get((proof.lesson_id, proof.lesson_revision))
    if target is None:
        return "rejected_approval_subject_mismatch"
    if lesson.provenance.merge_rule_status != "owner_approved" or lesson.provenance.merge_approval_id is None:
        return "rejected_missing_merge_approval"
    if merge_approval is None:
        return "rejected_missing_merge_approval"
    m_err = validate_approval_tuple(
        merge_approval, expected_actions=("approve",), lesson=lesson,
        expected_store_id=expected_store_id, current_trust_generation=current_trust_generation,
    )
    if m_err is not None:
        return m_err
    if merge_approval.approval_id != lesson.provenance.merge_approval_id:
        return "rejected_merge_approval_id_mismatch"
    target_digest, target_epoch = target
    return validate_approval_subject(
        proof.approval, expected_actions=("lesson_confirm",), expected_owner_id=lesson.owner_id,
        expected_lesson_id=proof.lesson_id, expected_lesson_revision=proof.lesson_revision,
        expected_content_digest=target_digest, expected_store_id=expected_store_id,
        current_trust_generation=current_trust_generation, expected_lesson_revision_epoch=target_epoch,
    )


def verify_lesson_proof(
    lesson: LessonRecord,
    proofs: Sequence[LessonProofRecord],
    *,
    expected_store_id: str | None = None,
    current_trust_generation: int | None = None,
    allow_proposed_taxonomy: bool = False,
    merge_approval: LessonApprovalEvidence | None = None,
) -> ProofVerificationResult:
    """Evaluate proof verification strictly separating proof checks from Conflict Review and serving."""
    if not isinstance(lesson, LessonRecord) or type(allow_proposed_taxonomy) is not bool:
        raise _invalid()
    if not isinstance(proofs, Sequence) or not all(isinstance(p, LessonProofRecord) for p in proofs):
        raise _invalid("proofs must be a sequence of LessonProofRecord")
    if not proofs:
        return ProofVerificationResult(False, "rejected_no_evidence", 0, (), False, False, LessonState.CANDIDATE)
    if not has_valid_content_digest(lesson):
        return ProofVerificationResult(
            False, "rejected_lesson_digest_mismatch", 0, (), False, False, LessonState.CANDIDATE
        )
    merged_targets = merged_target_map(lesson)
    for p in proofs:
        if p.source is EvidenceSource.USER_CONFIRMED:
            if (uc_err := uc_proof_subject_error(p, lesson, merged_targets)) is not None:
                return ProofVerificationResult(False, uc_err, 0, (), False, False, LessonState.CANDIDATE)

    subject_proofs = [p for p in proofs if _proof_matches_subject(p, lesson)]
    if not subject_proofs:
        return ProofVerificationResult(False, "rejected_subject_mismatch", 0, (), False, False, LessonState.CANDIDATE)
    is_proposed = lesson.taxonomy_kind in (ProofTaxonomyKind.WORLD, ProofTaxonomyKind.SUCCESSFUL_STRATEGY)
    if is_proposed and not allow_proposed_taxonomy:
        return ProofVerificationResult(
            False, "rejected_proposed_taxonomy_unapproved", 0, (), False, False, LessonState.CANDIDATE
        )
    if merge_approval is not None:
        if (
            lesson.provenance.merge_approval_id is None
            or merge_approval.approval_id != lesson.provenance.merge_approval_id
        ):
            return ProofVerificationResult(
                False, "rejected_merge_approval_id_mismatch", 0, (), False, False, LessonState.CANDIDATE
            )
        m_err = validate_approval_tuple(
            merge_approval,
            expected_actions=("approve",),
            lesson=lesson,
            expected_store_id=expected_store_id,
            current_trust_generation=current_trust_generation,
        )
        if m_err is not None:
            return ProofVerificationResult(False, m_err, 0, (), False, False, LessonState.CANDIDATE)

    agent_count = sum(1 for p in subject_proofs if p.source is EvidenceSource.AGENT_REPORTED)
    qualifying_keys: set[tuple[str, str, str]] = set()
    distinct_tasks: set[str] = set()
    user_confirmed_valid = False
    direct_uc_valid = False
    direct_uc_failures: list[str] = []
    uc_failures: list[str] = []
    failures: list[str] = []

    for proof in subject_proofs:
        if proof.source is EvidenceSource.AGENT_REPORTED:
            continue
        if proof.source is EvidenceSource.USER_CONFIRMED:
            err = _verify_user_confirmed_proof(
                proof,
                lesson,
                merged_targets=merged_targets,
                expected_store_id=expected_store_id,
                current_trust_generation=current_trust_generation,
                merge_approval=merge_approval,
            )
            is_direct = (proof.lesson_id, proof.lesson_revision) == (lesson.lesson_id, lesson.revision)
            if err is None:
                user_confirmed_valid = True
                if is_direct:
                    direct_uc_valid = True
                qualifying_keys.add(proof.independence_key())
            else:
                if is_direct:
                    direct_uc_failures.append(err)
                uc_failures.append(err)
                failures.append(err)
            continue
        err = _check_tool_proof_for_taxonomy(proof, lesson)
        if err is None:
            qualifying_keys.add(proof.independence_key())
            distinct_tasks.add(proof.task_id)
        else:
            failures.append(err)

    if direct_uc_failures or (not direct_uc_valid and uc_failures):
        bad_code = direct_uc_failures[0] if direct_uc_failures else uc_failures[0]
        return ProofVerificationResult(False, bad_code, 0, (), False, False, LessonState.CANDIDATE)

    sorted_keys = tuple(sorted(qualifying_keys))
    if is_proposed:
        tool_sessions = {k[1] for k in sorted_keys if k[2] == EvidenceSource.TOOL_OBSERVED.value}
        if len(sorted_keys) >= 2 and len(distinct_tasks) >= 2 and len(tool_sessions) >= 2:
            return ProofVerificationResult(
                True, "verified_proposed_taxonomy", len(sorted_keys), sorted_keys, True, False, LessonState.VERIFIED
            )
        if lesson.taxonomy_kind is ProofTaxonomyKind.WORLD and user_confirmed_valid:
            return _user_confirmed_result(lesson, sorted_keys)
        reason = failures[0] if failures else "rejected_insufficient_independent_episodes"
        return ProofVerificationResult(
            False, reason, len(sorted_keys), sorted_keys, False, False, LessonState.CANDIDATE
        )

    tool_keys = tuple(k for k in sorted_keys if k[2] == EvidenceSource.TOOL_OBSERVED.value)
    if tool_keys:
        return ProofVerificationResult(
            True, "verified_tool_observed", len(tool_keys), tool_keys, True, False, LessonState.VERIFIED
        )
    if user_confirmed_valid:
        return _user_confirmed_result(lesson, sorted_keys)
    if failures:
        return ProofVerificationResult(False, failures[0], 0, (), False, False, LessonState.CANDIDATE)
    reason = (
        "rejected_repeated_agent_reported" if agent_count >= 2
        else ("rejected_agent_reported" if agent_count == 1 else "rejected_no_qualifying_proof")
    )
    return ProofVerificationResult(False, reason, 0, (), False, False, LessonState.CANDIDATE)


def require_transition(from_state: LessonState, to_state: LessonState, actor: str) -> TransitionSpec:
    spec = ALLOWED_TRANSITIONS.get((from_state, to_state))
    if spec is None:
        raise _invalid(f"forbidden transition {from_state.value} -> {to_state.value}")
    if not any(actor == allowed or actor.startswith(f"{allowed}:") for allowed in spec.allowed_actors):
        raise _invalid("unauthorized actor for transition")
    return spec


def _transition(
    spec_event: str, lesson: LessonRecord, updated: LessonRecord, actor: str, reason_code: str,
    recorded_at: str, policy_epoch: int, refs: tuple[str, ...] = (),
    meta: Mapping[str, JsonValue] | None = None, bump_epoch: bool = False,
) -> LessonTransitionResult:
    entry = LessonLedgerEntry(
        spec_event, lesson.lesson_id, lesson.revision, lesson.state, updated.state,
        actor, reason_code, refs, policy_epoch, recorded_at, meta or {},
    )
    return LessonTransitionResult(updated, entry, policy_epoch_incremented=bump_epoch)


def verify_and_queue_conflict_check(
    lesson: LessonRecord, *, actor: str = "system:verifier", recorded_at: str = "2026-12-06T00:00:00Z",
    policy_epoch: int = 0, expected_store_id: str | None = None, current_trust_generation: int | None = None,
    allow_proposed_taxonomy: bool = False, merge_approval: LessonApprovalEvidence | None = None,
) -> tuple[ProofVerificationResult, LessonTransitionResult | None]:
    """Verify ``candidate`` lesson and queue into ``pending_conflict_check`` on pass; else fail closed."""
    if lesson.state is not LessonState.CANDIDATE:
        raise _invalid("verify_and_queue_conflict_check requires candidate lesson")
    ver = verify_lesson_proof(
        lesson, lesson.proof_lineage, expected_store_id=expected_store_id,
        current_trust_generation=current_trust_generation, allow_proposed_taxonomy=allow_proposed_taxonomy,
        merge_approval=merge_approval,
    )
    if not ver.verified:
        return ver, None
    if lesson.quarantined:
        return ProofVerificationResult(
            False, "ineligible_quarantined", 0, (), False, False, LessonState.CANDIDATE
        ), None
    require_transition(LessonState.CANDIDATE, LessonState.VERIFIED, actor)
    require_transition(LessonState.VERIFIED, LessonState.PENDING_CONFLICT_CHECK, "system:worker:conflict-review")
    primary = EvidenceSource.TOOL_OBSERVED if ver.measured_effective else EvidenceSource.USER_CONFIRMED
    updated = replace(
        lesson, state=LessonState.PENDING_CONFLICT_CHECK, source=primary,
        measured_effective=ver.measured_effective, conflict_review_passed=False,
    )
    refs = tuple(p.proof_id for p in lesson.proof_lineage)
    meta: dict[str, JsonValue] = {
        "independent_proof_count": ver.independent_proof_count, "measured_effective": ver.measured_effective
    }
    return ver, _transition(
        "lesson.conflict_check_queued", lesson, updated, actor, ver.reason_code, recorded_at, policy_epoch, refs, meta
    )


def demote_to_dormant(
    lesson: LessonRecord, *, actor: str, reason_code: str, recorded_at: str,
    policy_epoch: int, evidence_refs: tuple[str, ...] = (),
) -> LessonTransitionResult:
    """Demote an active lesson to ``dormant``; clears conflict_review_passed so reactivation re-checks."""
    spec = require_transition(lesson.state, LessonState.DORMANT, actor)
    updated = replace(lesson, state=LessonState.DORMANT, conflict_review_passed=False)
    return _transition(spec.ledger_event, lesson, updated, actor, reason_code, recorded_at, policy_epoch, evidence_refs)


def reactivate_from_dormant(
    lesson: LessonRecord, new_proof: LessonProofRecord, *, actor: str = "system:verifier",
    recorded_at: str = "2026-12-06T00:00:00Z", policy_epoch: int = 0,
    expected_store_id: str | None = None, current_trust_generation: int | None = None,
    policy: LessonEgressPolicy | None = None, allow_proposed_taxonomy: bool = False,
    merge_approval: LessonApprovalEvidence | None = None,
) -> LessonTransitionResult:
    """Reactivate ``dormant -> pending_conflict_check`` ONLY with genuinely new independent qualifying proof."""
    spec = require_transition(lesson.state, LessonState.PENDING_CONFLICT_CHECK, actor)
    if lesson.state is not LessonState.DORMANT:
        raise _invalid("reactivate_from_dormant requires dormant lesson")
    blocked = check_policy_admission(lesson, policy=policy)
    if blocked is not None:
        raise _invalid(blocked[0])
    if policy is not None and expected_store_id is not None and expected_store_id != policy.store_id:
        raise _invalid("expected_store_id does not match policy.store_id")
    if (
        policy is not None
        and current_trust_generation is not None
        and current_trust_generation != policy.trust_generation
    ):
        raise _invalid("current_trust_generation does not match policy.trust_generation")
    store_id = expected_store_id if policy is None else (expected_store_id or policy.store_id)
    trust_gen = current_trust_generation if policy is None else policy.trust_generation
    if lesson.claim_type is ClaimType.TECHNICAL and new_proof.source is EvidenceSource.USER_CONFIRMED:
        raise _invalid("dormant technical lesson reactivation requires tool_observed evidence")
    if (
        new_proof.proof_digest() in {p.proof_digest() for p in lesson.proof_lineage}
        or new_proof.independence_key() in {p.independence_key() for p in lesson.proof_lineage}
    ):
        raise _invalid("dormant reactivation requires new independent evidence")
    ver = verify_lesson_proof(
        lesson, (new_proof,), expected_store_id=store_id, current_trust_generation=trust_gen,
        allow_proposed_taxonomy=allow_proposed_taxonomy, merge_approval=merge_approval,
    )
    if not ver.verified:
        raise _invalid(f"dormant reactivation proof invalid: {ver.reason_code}")
    lin_ver = verify_lesson_proof(
        lesson, (*lesson.proof_lineage, new_proof), expected_store_id=store_id, current_trust_generation=trust_gen,
        allow_proposed_taxonomy=allow_proposed_taxonomy, merge_approval=merge_approval,
    )
    if not lin_ver.verified:
        raise _invalid(f"dormant reactivation lineage invalid: {lin_ver.reason_code}")
    updated = replace(
        lesson, state=LessonState.PENDING_CONFLICT_CHECK, proof_lineage=(*lesson.proof_lineage, new_proof),
        conflict_review_passed=False, measured_effective=lesson.measured_effective or ver.measured_effective,
    )
    return _transition(
        spec.ledger_event, lesson, updated, actor, ver.reason_code, recorded_at, policy_epoch, (new_proof.proof_id,)
    )


def suspend_lesson(
    lesson: LessonRecord, *, actor: str, reason_code: str, recorded_at: str, policy_epoch: int
) -> LessonTransitionResult:
    """Suspend an ``active`` or ``conflicted`` lesson pending review/investigation."""
    spec = require_transition(lesson.state, LessonState.SUSPENDED, actor)
    return _transition(
        spec.ledger_event, lesson, replace(lesson, state=LessonState.SUSPENDED),
        actor, reason_code, recorded_at, policy_epoch,
    )


def supersede_lesson(
    lesson: LessonRecord, *, superseded_by: str, actor: str, reason_code: str, recorded_at: str, policy_epoch: int
) -> LessonTransitionResult:
    """Terminally supersede a lesson with ``superseded_by``."""
    if superseded_by == lesson.lesson_id:
        raise _invalid("cannot supersede lesson with itself")
    spec = require_transition(lesson.state, LessonState.SUPERSEDED, actor)
    updated = replace(lesson, state=LessonState.SUPERSEDED, superseded_by=superseded_by)
    return _transition(
        spec.ledger_event, lesson, updated, actor, reason_code, recorded_at, policy_epoch, (superseded_by,),
        {"superseded_by": superseded_by},
    )


def revoke_lesson(
    lesson: LessonRecord, *, actor: str, reason_code: str, recorded_at: str, policy_epoch: int,
    approval: LessonApprovalEvidence | None = None, expected_store_id: str | None = None,
    current_trust_generation: int | None = None, policy: LessonEgressPolicy | None = None,
) -> LessonTransitionResult:
    """Terminally revoke a lesson and signal a monotonic ``policy_epoch`` bump."""
    spec = require_transition(lesson.state, LessonState.REVOKED, actor)
    if policy is not None and expected_store_id is not None and expected_store_id != policy.store_id:
        raise _invalid("expected_store_id does not match policy.store_id")
    if (
        policy is not None
        and current_trust_generation is not None
        and current_trust_generation != policy.trust_generation
    ):
        raise _invalid("current_trust_generation does not match policy.trust_generation")
    store_id = expected_store_id if policy is None else (expected_store_id or policy.store_id)
    trust_gen = current_trust_generation if policy is None else policy.trust_generation
    if approval is not None:
        err = validate_approval_tuple(
            approval, expected_actions=("reject", "policy_change"), lesson=lesson,
            expected_store_id=store_id, current_trust_generation=trust_gen,
        )
        if err is not None:
            raise _invalid(err)
    updated = replace(lesson, state=LessonState.REVOKED, conflict_review_passed=False)
    refs = (approval.approval_id,) if approval is not None else ()
    return _transition(
        spec.ledger_event, lesson, updated, actor, reason_code, recorded_at, policy_epoch + 1, refs, bump_epoch=True
    )


def evaluate_serving_eligibility(
    lesson: LessonRecord,
    *,
    policy: LessonEgressPolicy | None = None,
    requesting_owner_id: str | None = None,
    merge_approval: LessonApprovalEvidence | None = None,
) -> ServingEligibilityResult:
    """Assertion (3): pure local serving eligibility check (independent of proof & egress checks)."""
    if not isinstance(lesson, LessonRecord):
        raise _invalid()
    blocked = check_policy_admission(
        lesson, policy=policy, requesting_owner_id=requesting_owner_id, merge_approval=merge_approval
    )
    if blocked is not None:
        return ServingEligibilityResult(False, blocked[0], lesson.state, lesson.conflict_review_passed, blocked[1])
    if lesson.state is not LessonState.ACTIVE:
        return ServingEligibilityResult(
            False, f"ineligible_state_{lesson.state.value}", lesson.state, lesson.conflict_review_passed, False
        )
    if not lesson.conflict_review_passed:
        return ServingEligibilityResult(False, "ineligible_missing_conflict_pass", lesson.state, False, False)
    return ServingEligibilityResult(True, "eligible_active", lesson.state, True, False)


__all__ = [
    "ALLOWED_TRANSITIONS", "TERMINAL_LESSON_STATES", "TRANSITION_TABLE", "LessonTransitionResult",
    "ProofVerificationResult", "ServingEligibilityResult", "TransitionSpec", "check_policy_admission",
    "demote_to_dormant", "evaluate_serving_eligibility", "has_valid_content_digest", "normalize_evidence_submission",
    "reactivate_from_dormant", "require_transition", "revoke_lesson", "scope_covers_lesson", "supersede_lesson",
    "suspend_lesson", "validate_approval_subject", "validate_approval_tuple",
    "verify_and_queue_conflict_check", "verify_lesson_proof",
]
