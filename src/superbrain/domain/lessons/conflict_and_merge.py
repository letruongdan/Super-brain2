"""Conflict Review, applicability overlap, lesson merge lineage, and egress dispatch (§8.3, §8.5, §14.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType

from superbrain.core.errors import BrainError
from superbrain.domain.lessons import lifecycle as _lc
from superbrain.domain.lessons._egress_utils import (
    ConflictReviewMode,
    ConflictReviewOutcome,
    ConflictReviewResult,
    EgressBatchDispatchResult,
    EgressDispatchTrace,
    EgressEligibilityResult,
    LessonMergeResult,
    LessonOracleAssessment,
    PolicyProvider,
    activate_checked,
    admissible_overlapping,
    check_lineage_egress,
    conditions_overlap,
    evaluate_lesson_egress,
    filter_egress_batch,
    forbidden_lows,
    held_pending_result,
    intersect_conditions,
    not_run_result,
    peer_identity_key,
    read_live_policy,
    rebind_narrowed_confirm_proof,
    resolve_store_id,
    resolve_trust_generation,
    validate_outbound_clean,
    verify_live_review_guard,
)
from superbrain.domain.lessons._lifecycle_types import (
    invalid_lesson_input as _invalid,
)
from superbrain.domain.lessons._lifecycle_types import (
    uc_proof_subject_error,
)
from superbrain.ports import lessons as _lp
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    EvidenceSource,
    LessonEgressPolicy,
    LessonRecord,
    LessonState,
)

MERGE_RULE_PROPOSED_STATUS = "proposed_pending_owner_approval"


def run_conflict_review(
    candidate: LessonRecord, active_lessons: Sequence[LessonRecord], *, policy: LessonEgressPolicy,
    conflict_checker: _lp.ConflictCheckerPort | None = None, actor: str = "system:worker:conflict-review",
    recorded_at: str = "2026-12-06T00:00:00Z", merge_approval: _lp.LessonApprovalEvidence | None = None,
    allow_proposed_taxonomy: bool = False, policy_provider: PolicyProvider | None = None,
) -> tuple[ConflictReviewResult, _lc.LessonTransitionResult | None]:
    """Run §8.3 Conflict Review for ``pending_conflict_check`` lesson without altering active lessons."""
    if not isinstance(candidate, LessonRecord) or not isinstance(policy, LessonEgressPolicy):
        raise _invalid()
    if not isinstance(active_lessons, Sequence) or not all(isinstance(x, LessonRecord) for x in active_lessons):
        raise _invalid("active_lessons must be a sequence of LessonRecord")
    if candidate.state is not LessonState.PENDING_CONFLICT_CHECK:
        return not_run_result(candidate.state, f"not_run_state_{candidate.state.value}"), None
    init_pol = read_live_policy(policy, policy_provider)
    if init_pol is None:
        return not_run_result(candidate.state, "not_run_policy_unavailable"), None
    blocked = _lc.check_policy_admission(candidate, policy=init_pol, merge_approval=merge_approval)
    if blocked is not None:
        return not_run_result(candidate.state, blocked[0]), None
    proof_res = _lc.verify_lesson_proof(
        candidate, candidate.proof_lineage, expected_store_id=init_pol.store_id,
        current_trust_generation=init_pol.trust_generation,
        allow_proposed_taxonomy=allow_proposed_taxonomy, merge_approval=merge_approval,
    )
    if not proof_res.verified:
        return not_run_result(candidate.state, f"not_run_proof_invalid:{proof_res.reason_code}"), None
    overlapping = admissible_overlapping(candidate, active_lessons, init_pol)
    overlap_ids = tuple(item.lesson_id for item in overlapping)
    init_peer_keys = {peer_identity_key(item) for item in overlapping}
    if not overlapping:
        zero_pol = read_live_policy(init_pol, policy_provider)
        if (
            zero_err := verify_live_review_guard(
                init_pol, zero_pol, candidate, (), merge_approval=merge_approval, require_jev_egress=False
            )
        ) is not None:
            return not_run_result(candidate.state, zero_err), None
        assert zero_pol is not None
        if live_overlap := admissible_overlapping(candidate, active_lessons, zero_pol):
            return held_pending_result(
                tuple(x.lesson_id for x in live_overlap), 0, "rules_overlap_policy_peers_changed"
            )
        return activate_checked(
            candidate, mode=ConflictReviewMode.RULES_NO_OVERLAP, overlap_ids=(), invocations=0,
            reason="rules_no_overlap", actor=actor, policy=zero_pol, recorded_at=recorded_at,
            merge_approval=merge_approval,
        )
    if not init_pol.jev_enabled or conflict_checker is None:
        return held_pending_result(overlap_ids, 0, "rules_overlap_jev_disabled")
    if not check_lineage_egress(candidate, init_pol)[0] or any(
        not check_lineage_egress(e, init_pol)[0] for e in overlapping
    ):
        return held_pending_result(overlap_ids, 0, "rules_overlap_egress_denied")
    invocations = 0
    for existing in overlapping:
        cur_pol = read_live_policy(init_pol, policy_provider)
        if (
            guard_err := verify_live_review_guard(
                init_pol, cur_pol, candidate, (existing,), merge_approval=merge_approval
            )
        ) is not None:
            return held_pending_result(overlap_ids, invocations, guard_err)
        assert cur_pol is not None
        live_overlap = admissible_overlapping(candidate, active_lessons, cur_pol)
        if {peer_identity_key(x) for x in live_overlap} - init_peer_keys:
            return held_pending_result(
                tuple(x.lesson_id for x in live_overlap), invocations, "rules_overlap_policy_peers_changed"
            )
        forb = forbidden_lows((candidate, existing), cur_pol)
        if not validate_outbound_clean(candidate, forb) or not validate_outbound_clean(existing, forb):
            return held_pending_result(overlap_ids, invocations, "rules_overlap_egress_sanitization_blocked")
        overlap_cond = intersect_conditions(candidate.applicability, existing.applicability)
        if overlap_cond is None:
            continue
        payload = _lp.JevConflictPayload(
            candidate.l0_summary, candidate.applicability, existing.l0_summary, existing.applicability, overlap_cond
        )
        invocations += 1
        try:
            verdict = conflict_checker.check_conflict(payload)
        except BrainError:
            return held_pending_result(overlap_ids, invocations, "jev_error_fallback_pending")
        if not isinstance(verdict, _lp.JevConflictVerdict) or verdict.status != "ok" or verdict.conflicts is None:
            return held_pending_result(overlap_ids, invocations, "jev_invalid_fallback_pending")
        if verdict.conflicts is True:
            spec = _lc.require_transition(LessonState.PENDING_CONFLICT_CHECK, LessonState.CONFLICTED, actor)
            conflicted = replace(candidate, state=LessonState.CONFLICTED, conflict_review_passed=False)
            refs = (verdict.invocation_id,) if verdict.invocation_id else ()
            entry = _lp.LessonLedgerEntry(
                spec.ledger_event, candidate.lesson_id, candidate.revision, LessonState.PENDING_CONFLICT_CHECK,
                LessonState.CONFLICTED, actor, "jev_conflict_detected", refs, cur_pol.policy_epoch, recorded_at,
                metadata={"conflicting_active_lesson_id": existing.lesson_id},
            )
            res = ConflictReviewResult(
                ConflictReviewOutcome.CONFLICTED, False, ConflictReviewMode.JEV_CONFLICT,
                overlap_ids, (existing.lesson_id,), LessonState.CONFLICTED, invocations, "jev_conflict_detected",
            )
            return res, _lc.LessonTransitionResult(conflicted, entry)
    final_pol = read_live_policy(init_pol, policy_provider)
    final_err = verify_live_review_guard(init_pol, final_pol, candidate, overlapping, merge_approval=merge_approval)
    if final_err is not None:
        return held_pending_result(overlap_ids, invocations, final_err)
    assert final_pol is not None
    final_overlap = admissible_overlapping(candidate, active_lessons, final_pol)
    if {peer_identity_key(x) for x in final_overlap} - init_peer_keys:
        return held_pending_result(
            tuple(x.lesson_id for x in final_overlap), invocations, "rules_overlap_policy_peers_changed"
        )
    return activate_checked(
        candidate, mode=ConflictReviewMode.JEV_CLEARED, overlap_ids=overlap_ids, invocations=invocations,
        reason="jev_cleared", actor=actor, policy=final_pol, recorded_at=recorded_at,
        merge_approval=merge_approval,
    )


_CONFLICT_ACTIONS: Mapping[LessonState, tuple[str, ...]] = MappingProxyType({
    LessonState.ACTIVE: ("approve",), LessonState.SUSPENDED: ("reject", "policy_change"),
    LessonState.SUPERSEDED: ("approve", "reject"), LessonState.REVOKED: ("reject", "policy_change"),
})


def resolve_conflicted_lesson(
    lesson: LessonRecord, *, target_state: LessonState, approval: _lp.LessonApprovalEvidence, policy_epoch: int,
    recorded_at: str, narrowed_applicability: ApplicabilityCondition | None = None, superseded_by: str | None = None,
    expected_store_id: str | None = None, current_trust_generation: int | None = None,
    policy: LessonEgressPolicy | None = None, merge_approval: _lp.LessonApprovalEvidence | None = None,
    confirm_approval: _lp.LessonApprovalEvidence | None = None,
) -> _lc.LessonTransitionResult:
    """Resolve a ``conflicted`` lesson under owner approval (PROPOSED / pending owner approval, §19)."""
    if lesson.state is not LessonState.CONFLICTED:
        raise _invalid("resolve_conflicted_lesson requires conflicted lesson")
    spec = _lc.require_transition(LessonState.CONFLICTED, target_state, approval.actor)
    store_id = resolve_store_id(expected_store_id, policy)
    trust_gen = resolve_trust_generation(current_trust_generation, policy)
    if target_state is LessonState.ACTIVE:
        blocked = _lc.check_policy_admission(lesson, policy=policy, merge_approval=merge_approval)
        if blocked is not None:
            raise _invalid(blocked[0])
        new_app = narrowed_applicability if narrowed_applicability is not None else lesson.applicability
        if narrowed_applicability is not None and not _lc.scope_covers_lesson(
            lesson.applicability, narrowed_applicability, allow_wildcard_parent=True
        ):
            raise _invalid("narrowed_applicability widens original scope")
        target_digest = _lp.compute_lesson_content_digest(lesson.l0_summary, lesson.content, new_app)
    else:
        target_digest = lesson.content_digest
    err = _lc.validate_approval_tuple(
        approval, expected_actions=_CONFLICT_ACTIONS[target_state], lesson=lesson, expected_store_id=store_id,
        current_trust_generation=trust_gen, expected_content_digest=target_digest,
    )
    if err is not None:
        raise _invalid(err)
    refs: tuple[str, ...] = (approval.approval_id,)
    if target_state is LessonState.ACTIVE:
        proof_lineage, provenance, refs = rebind_narrowed_confirm_proof(
            lesson, approval=approval, confirm_approval=confirm_approval, new_app=new_app,
            target_digest=target_digest, store_id=store_id, trust_gen=trust_gen,
        )
        updated = replace(
            lesson, state=LessonState.ACTIVE, applicability=new_app, content_digest=target_digest,
            proof_lineage=proof_lineage, provenance=provenance,
            conflict_review_passed=True, conflict_checked_epoch=policy_epoch,
        )
        changed = target_digest != lesson.content_digest and lesson.provenance.merge_approval_id is not None
        post_blocked = _lc.check_policy_admission(
            updated, policy=policy, merge_approval=(approval if changed else merge_approval)
        )
        if post_blocked is not None:
            raise _invalid(post_blocked[0])
    elif target_state is LessonState.SUPERSEDED:
        if superseded_by is None or superseded_by == lesson.lesson_id:
            raise _invalid("valid distinct superseded_by required")
        updated = replace(lesson, state=target_state, superseded_by=superseded_by, conflict_review_passed=False)
    else:
        updated = replace(lesson, state=target_state, conflict_review_passed=False)
    bump = target_state is LessonState.REVOKED
    entry = _lp.LessonLedgerEntry(
        spec.ledger_event, lesson.lesson_id, lesson.revision, LessonState.CONFLICTED, target_state, approval.actor,
        f"owner_resolved_{target_state.value}", refs, policy_epoch + (1 if bump else 0), recorded_at,
    )
    return _lc.LessonTransitionResult(updated, entry, policy_epoch_incremented=bump)


def reactivate_from_suspended(
    lesson: LessonRecord, *, active_lessons: Sequence[LessonRecord], approval: _lp.LessonApprovalEvidence,
    policy_epoch: int, recorded_at: str, expected_store_id: str | None = None,
    current_trust_generation: int | None = None, policy: LessonEgressPolicy | None = None,
    merge_approval: _lp.LessonApprovalEvidence | None = None,
) -> _lc.LessonTransitionResult:
    """Reactivate ``suspended`` directly to ``active`` only if conflict-safe; else ``pending_conflict_check``."""
    if lesson.state is not LessonState.SUSPENDED:
        raise _invalid("reactivate_from_suspended requires suspended lesson")
    if not isinstance(active_lessons, Sequence) or not all(isinstance(x, LessonRecord) for x in active_lessons):
        raise _invalid("active_lessons must be a sequence of LessonRecord")
    store_id = resolve_store_id(expected_store_id, policy)
    trust_gen = resolve_trust_generation(current_trust_generation, policy)
    blocked = _lc.check_policy_admission(lesson, policy=policy, merge_approval=merge_approval)
    if blocked is not None:
        raise _invalid(blocked[0])
    err = _lc.validate_approval_tuple(
        approval, expected_actions=("approve",), lesson=lesson,
        expected_store_id=store_id, current_trust_generation=trust_gen,
    )
    if err is not None:
        raise _invalid(err)
    has_overlap = any(
        item.state is LessonState.ACTIVE and item.lesson_id != lesson.lesson_id
        and item.owner_id == lesson.owner_id
        and _lc.check_policy_admission(item, policy=policy, require_merge_approval=False) is None
        and conditions_overlap(lesson.applicability, item.applicability)
        for item in active_lessons
    )
    direct = lesson.conflict_review_passed and not has_overlap
    target = LessonState.ACTIVE if direct else LessonState.PENDING_CONFLICT_CHECK
    spec = _lc.require_transition(LessonState.SUSPENDED, target, approval.actor)
    if target is LessonState.ACTIVE:
        updated = replace(lesson, state=target, conflict_review_passed=True, conflict_checked_epoch=policy_epoch)
    else:
        updated = replace(lesson, state=target, conflict_review_passed=False, conflict_checked_epoch=None)
    reason = "reactivated_conflict_free" if target is LessonState.ACTIVE else "reactivation_requires_conflict_check"
    entry = _lp.LessonLedgerEntry(
        spec.ledger_event, lesson.lesson_id, lesson.revision, LessonState.SUSPENDED, target, approval.actor,
        reason, (approval.approval_id,), policy_epoch, recorded_at,
    )
    return _lc.LessonTransitionResult(updated, entry)


def evaluate_lesson_lifecycle_oracle(
    lesson: LessonRecord, *, active_lessons: Sequence[LessonRecord], policy: LessonEgressPolicy,
    conflict_checker: _lp.ConflictCheckerPort | None = None, expected_store_id: str | None = None,
    current_trust_generation: int | None = None, allow_proposed_taxonomy: bool = False,
    recorded_at: str = "2026-12-06T00:00:00Z", merge_approval: _lp.LessonApprovalEvidence | None = None,
    policy_provider: PolicyProvider | None = None,
) -> LessonOracleAssessment:
    """Evaluate proof verification, Conflict Review, serving, and egress as independent assertions."""
    live_pol = read_live_policy(policy, policy_provider)
    if live_pol is None:
        proof_res = _lc.verify_lesson_proof(
            lesson, lesson.proof_lineage, expected_store_id=expected_store_id,
            current_trust_generation=current_trust_generation, allow_proposed_taxonomy=allow_proposed_taxonomy,
            merge_approval=merge_approval,
        )
        return LessonOracleAssessment(
            proof_res, not_run_result(lesson.state, "not_run_policy_unavailable"),
            _lc.ServingEligibilityResult(
                False, "policy_unavailable", lesson.state, lesson.conflict_review_passed, lesson.quarantined
            ),
            EgressEligibilityResult(False, "policy_unavailable", policy.policy_epoch), lesson,
        )
    store_id = resolve_store_id(expected_store_id, live_pol)
    trust_gen = resolve_trust_generation(current_trust_generation, live_pol)
    current = lesson
    if current.state is LessonState.CANDIDATE:
        proof_res, queued = _lc.verify_and_queue_conflict_check(
            current, policy_epoch=live_pol.policy_epoch, recorded_at=recorded_at, expected_store_id=store_id,
            current_trust_generation=trust_gen, allow_proposed_taxonomy=allow_proposed_taxonomy,
            merge_approval=merge_approval,
        )
        if queued is not None:
            current = queued.lesson
    else:
        proof_res = _lc.verify_lesson_proof(
            current, current.proof_lineage, expected_store_id=store_id,
            current_trust_generation=trust_gen, allow_proposed_taxonomy=allow_proposed_taxonomy,
            merge_approval=merge_approval,
        )
    if current.state is LessonState.PENDING_CONFLICT_CHECK:
        if not proof_res.verified:
            conflict_res = not_run_result(current.state, f"not_run_proof_invalid:{proof_res.reason_code}")
        else:
            conflict_res, reviewed = run_conflict_review(
                current, active_lessons, policy=live_pol, conflict_checker=conflict_checker,
                recorded_at=recorded_at, merge_approval=merge_approval,
                allow_proposed_taxonomy=allow_proposed_taxonomy, policy_provider=policy_provider,
            )
            if reviewed is not None:
                current = reviewed.lesson
    elif current.state is LessonState.ACTIVE and current.conflict_review_passed:
        conflict_res = ConflictReviewResult(
            ConflictReviewOutcome.PASSED, True, ConflictReviewMode.RULES_NO_OVERLAP, (), (),
            LessonState.ACTIVE, 0, "already_conflict_checked",
        )
    elif current.state is LessonState.CONFLICTED:
        conflict_res = ConflictReviewResult(
            ConflictReviewOutcome.CONFLICTED, False, ConflictReviewMode.JEV_CONFLICT, (), (),
            LessonState.CONFLICTED, 0, "awaiting_conflict_resolution",
        )
    else:
        conflict_res = not_run_result(current.state, f"not_run_state_{current.state.value}")
    end_pol = read_live_policy(live_pol, policy_provider)
    if end_pol is None:
        return LessonOracleAssessment(
            proof_res, conflict_res,
            _lc.ServingEligibilityResult(
                False, "policy_unavailable", current.state, current.conflict_review_passed, current.quarantined
            ),
            EgressEligibilityResult(False, "policy_unavailable", live_pol.policy_epoch), current,
        )
    serving = _lc.evaluate_serving_eligibility(current, policy=end_pol, merge_approval=merge_approval)
    egress = evaluate_lesson_egress(current, end_pol, merge_approval=merge_approval)
    if not proof_res.verified:
        if serving.eligible:
            serving = replace(serving, eligible=False, reason_code=proof_res.reason_code)
        if egress.eligible:
            egress = replace(egress, eligible=False, reason_code=proof_res.reason_code)
    return LessonOracleAssessment(proof_res, conflict_res, serving, egress, current)


def _dedupe_proof_lineage(proofs: Sequence[_lp.LessonProofRecord]) -> tuple[_lp.LessonProofRecord, ...]:
    by_digest: dict[str, _lp.LessonProofRecord] = {}
    by_id_digest: dict[str, str] = {}
    for proof in proofs:
        dig = proof.proof_digest()
        prev_dig = by_id_digest.get(proof.proof_id)
        if prev_dig is not None and prev_dig != dig:
            raise _invalid("conflicting proof_id with different proof digest")
        by_id_digest[proof.proof_id] = dig
        by_digest.setdefault(dig, proof)
    return tuple(by_digest.values())


def _collect_subject_targets(parents: Sequence[LessonRecord]) -> dict[tuple[str, int], tuple[str, int]]:
    targets: dict[tuple[str, int], tuple[str, int]] = {}
    for parent in parents:
        anc_epochs = {(pid, prev): pep for pid, prev, pep in parent.provenance.merged_from_epochs}
        if any((pid, prev) not in anc_epochs for pid, prev, _ in parent.provenance.merged_from):
            raise _invalid("missing merged parent epoch")
        entries = (
            (parent.lesson_id, parent.revision, parent.content_digest, parent.revision_epoch),
            *((pid, prev, pdig, anc_epochs[(pid, prev)]) for pid, prev, pdig in parent.provenance.merged_from),
        )
        for pid, prev, pdigest, pepoch in entries:
            prev_val = targets.get((pid, prev))
            if prev_val is not None and prev_val != (pdigest, pepoch):
                raise _invalid("conflicting merged parent digest or epoch")
            targets[(pid, prev)] = (pdigest, pepoch)
    return targets


def _parent_confirmed_keys(
    parents: tuple[LessonRecord, ...], proofs: Sequence[_lp.LessonProofRecord],
    *, store_id: str | None, trust_gen: int | None,
) -> tuple[tuple[tuple[str, str, str], ...], tuple[str, ...]]:
    owner_id, subject_targets = parents[0].owner_id, _collect_subject_targets(parents)
    keys: set[tuple[str, str, str]] = set()
    failures: list[str] = []
    for p in proofs:
        if p.source is not EvidenceSource.USER_CONFIRMED:
            continue
        target = subject_targets.get((p.lesson_id, p.lesson_revision))
        if target is None or p.approval is None or (
            p.approval.lesson_id, p.approval.lesson_revision
        ) != (p.lesson_id, p.lesson_revision):
            code = "rejected_foreign_branch_proof" if target is None else "rejected_approval_subject_mismatch"
            failures.append(code)
            continue
        target_digest, target_epoch = target
        err = _lc.validate_approval_subject(
            p.approval, expected_actions=("lesson_confirm",), expected_owner_id=owner_id,
            expected_lesson_id=p.lesson_id, expected_lesson_revision=p.lesson_revision,
            expected_content_digest=target_digest, expected_store_id=store_id,
            current_trust_generation=trust_gen, expected_lesson_revision_epoch=target_epoch,
        )
        if err is None:
            keys.add(p.independence_key())
        else:
            failures.append(err)
    return tuple(sorted(keys)), tuple(failures)


def merge_lessons(
    lesson_a: LessonRecord, lesson_b: LessonRecord, *, merged_lesson_id: str, merged_l0: str, merged_content: str,
    merged_applicability: ApplicabilityCondition, actor: str, merged_at: str, policy_epoch: int,
    revision_epoch: int = 0, approval: _lp.LessonApprovalEvidence | None = None,
    expected_store_id: str | None = None, current_trust_generation: int | None = None,
    policy: LessonEgressPolicy | None = None, allow_proposed_taxonomy: bool = False,
) -> LessonMergeResult:
    """Merge two lessons preserving provenance, source lineage, and deduped proof lineage (PROPOSED §19)."""
    if (
        not isinstance(lesson_a, LessonRecord)
        or not isinstance(lesson_b, LessonRecord)
        or type(allow_proposed_taxonomy) is not bool
    ):
        raise _invalid()
    if lesson_a.lesson_id == lesson_b.lesson_id or lesson_a.owner_id != lesson_b.owner_id:
        raise _invalid("merge requires two distinct same-owner lessons")
    if lesson_a.claim_type is not lesson_b.claim_type or lesson_a.taxonomy_kind is not lesson_b.taxonomy_kind:
        raise _invalid("merge requires matching claim_type and taxonomy_kind")
    origins = tuple(
        sorted(
            set(lesson_a.provenance.origin_lesson_ids)
            | set(lesson_b.provenance.origin_lesson_ids)
            | {lesson_a.lesson_id, lesson_b.lesson_id}
        )
    )
    if merged_lesson_id in origins:
        raise _invalid("cannot merge self-referential lesson")
    for src in (lesson_a, lesson_b):
        if (blocked := _lc.check_policy_admission(src, policy=policy, require_merge_approval=False)) is not None:
            raise _invalid(blocked[0])
        _lc.require_transition(src.state, LessonState.SUPERSEDED, actor)
    store_id = resolve_store_id(expected_store_id, policy)
    trust_gen = resolve_trust_generation(current_trust_generation, policy)
    combined_targets = _collect_subject_targets((lesson_a, lesson_b))
    for src in (lesson_a, lesson_b):
        src_targets = _collect_subject_targets((src,))
        for p in src.proof_lineage:
            if (p.lesson_id, p.lesson_revision) not in combined_targets:
                raise _invalid("rejected_foreign_branch_proof")
            if p.source is EvidenceSource.USER_CONFIRMED:
                if (err := uc_proof_subject_error(p, src, src_targets)) is not None:
                    raise _invalid(err)
    content_digest = _lp.compute_lesson_content_digest(merged_l0, merged_content, merged_applicability)
    deduped_proofs = _dedupe_proof_lineage((*lesson_a.proof_lineage, *lesson_b.proof_lineage))
    p_refs = {(ls.lesson_id, ls.revision, ls.content_digest) for ls in (lesson_a, lesson_b)}
    p_epochs = {(ls.lesson_id, ls.revision, ls.revision_epoch) for ls in (lesson_a, lesson_b)}
    parents = tuple(sorted(set(lesson_a.provenance.merged_from) | set(lesson_b.provenance.merged_from) | p_refs))
    parent_epochs = tuple(sorted(
        set(lesson_a.provenance.merged_from_epochs) | set(lesson_b.provenance.merged_from_epochs) | p_epochs
    ))
    rule_status = "owner_approved" if approval is not None else MERGE_RULE_PROPOSED_STATUS
    provenance = _lp.LessonProvenance(
        origin_lesson_ids=origins, merged_from=parents, created_by=actor, created_at=merged_at, merge_actor=actor,
        merge_approval_id=approval.approval_id if approval is not None else None, merge_rule_status=rule_status,
        merged_from_epochs=parent_epochs,
    )
    probe = LessonRecord(
        lesson_id=merged_lesson_id, revision=1, revision_epoch=revision_epoch, owner_id=lesson_a.owner_id,
        repo_id=lesson_a.repo_id, kind=lesson_a.kind, claim_type=lesson_a.claim_type,
        taxonomy_kind=lesson_a.taxonomy_kind, l0_summary=merged_l0, content=merged_content,
        content_digest=content_digest, applicability=merged_applicability, state=LessonState.CANDIDATE,
        source=EvidenceSource.AGENT_REPORTED, lineage=frozenset((*lesson_a.lineage, *lesson_b.lineage)),
        unknown_source=lesson_a.unknown_source or lesson_b.unknown_source,
        proof_lineage=deduped_proofs, provenance=provenance,
    )
    if approval is not None:
        err = _lc.validate_approval_tuple(
            approval, expected_actions=("approve",), lesson=probe,
            expected_store_id=store_id, current_trust_generation=trust_gen,
        )
        if err is not None:
            raise _invalid(err)
    proof_res = _lc.verify_lesson_proof(
        probe, deduped_proofs, expected_store_id=store_id,
        current_trust_generation=trust_gen, allow_proposed_taxonomy=allow_proposed_taxonomy,
        merge_approval=approval,
    )
    keys_a, errs_a = _parent_confirmed_keys((lesson_a,), lesson_a.proof_lineage, store_id=store_id, trust_gen=trust_gen)
    keys_b, errs_b = _parent_confirmed_keys((lesson_b,), lesson_b.proof_lineage, store_id=store_id, trust_gen=trust_gen)
    parent_uc_keys = tuple(sorted(set(keys_a) | set(keys_b)))
    any_uc_parent = False
    for src, src_keys, src_errs in ((lesson_a, keys_a, errs_a), (lesson_b, keys_b, errs_b)):
        if src_errs:
            raise _invalid(src_errs[0])
        if src.source is EvidenceSource.USER_CONFIRMED and src.state is not LessonState.CANDIDATE:
            any_uc_parent = True
            if not src_keys:
                raise _invalid("invalid or stale parent user_confirmed approval")
    if (any_uc_parent or parent_uc_keys) and approval is None:
        raise _invalid("merging user_confirmed lessons requires owner approval binding merged content")
    if proof_res.verified:
        next_state = LessonState.PENDING_CONFLICT_CHECK
        merged_source = EvidenceSource.TOOL_OBSERVED if proof_res.measured_effective else EvidenceSource.USER_CONFIRMED
        measured_eff = proof_res.measured_effective
    else:
        next_state, merged_source, measured_eff = LessonState.CANDIDATE, EvidenceSource.AGENT_REPORTED, False
    ind_count = proof_res.independent_proof_count
    sup_a, sup_b = (
        _lc.supersede_lesson(
            src, superseded_by=merged_lesson_id, actor=actor, reason_code="merged_into_replacement",
            recorded_at=merged_at, policy_epoch=policy_epoch,
        )
        for src in (lesson_a, lesson_b)
    )
    merged_lesson = replace(
        probe, state=next_state, conflict_review_passed=False, measured_effective=measured_eff, source=merged_source,
    )
    entry = _lp.LessonLedgerEntry(
        "lesson.merged", merged_lesson_id, 1, None, next_state, actor, rule_status,
        tuple(p.proof_id for p in deduped_proofs), policy_epoch, merged_at,
        metadata={
            "deduped_proof_count": len(deduped_proofs), "independent_proof_count": ind_count,
            "merged_parent_ids": [lesson_a.lesson_id, lesson_b.lesson_id],
        },
    )
    return LessonMergeResult(merged_lesson, (sup_a, sup_b), entry, len(deduped_proofs), ind_count)


def _unavail_batch(ep: int, lessons: Sequence[LessonRecord]) -> EgressBatchDispatchResult:
    ex = {lesson.lesson_id: "policy_unavailable" for lesson in lessons}
    return EgressBatchDispatchResult(False, (), (), ex, None, EgressDispatchTrace(ep, False, (), (), ex, 0))


def send_egress_lesson_batch(
    lessons: Sequence[LessonRecord], *, policy: LessonEgressPolicy, receiver: _lp.EgressReceiverPort,
    request_kind: str = "selection_lessons", policy_provider: PolicyProvider | None = None,
    merge_approvals: Mapping[str, _lp.LessonApprovalEvidence] | None = None,
) -> EgressBatchDispatchResult:
    """Filter batch against live egress policy immediately before send; never leak internal refs."""
    if not isinstance(policy, LessonEgressPolicy) or not isinstance(lessons, Sequence):
        raise _invalid()
    if merge_approvals is not None and (
        not isinstance(merge_approvals, Mapping)
        or not all(isinstance(k, str) and isinstance(v, _lp.LessonApprovalEvidence) for k, v in merge_approvals.items())
    ):
        raise _invalid("invalid merge_approvals mapping")
    if request_kind != "selection_lessons" or len(lessons) > _lp.MAX_BATCH_LESSONS:
        raise _invalid("invalid batch request_kind or length")
    if not all(isinstance(lesson, LessonRecord) for lesson in lessons):
        raise _invalid()
    if len({lesson.lesson_id for lesson in lessons}) != len(lessons):
        raise _invalid("duplicate lesson_id in egress batch")
    cur_pol = read_live_policy(policy, policy_provider)
    if cur_pol is None:
        return _unavail_batch(policy.policy_epoch, lessons)
    inc, loc, excluded_reasons, batch = filter_egress_batch(lessons, cur_pol, request_kind, merge_approvals)
    trace_pol = cur_pol
    if batch is not None:
        if policy_provider is not None:
            send_pol = read_live_policy(cur_pol, policy_provider)
            if send_pol is None:
                return _unavail_batch(cur_pol.policy_epoch, lessons)
            if send_pol != cur_pol:
                trace_pol = send_pol
                inc, loc, excluded_reasons, batch = filter_egress_batch(
                    lessons, send_pol, request_kind, merge_approvals
                )
        if batch is not None:
            receiver.send_batch(batch)
    out_count = 0 if batch is None else len(batch.items)
    trace = EgressDispatchTrace(trace_pol.policy_epoch, trace_pol.jev_enabled, inc, loc, excluded_reasons, out_count)
    return EgressBatchDispatchResult(batch is not None, inc, loc, excluded_reasons, batch, trace)


__all__ = [
    "MERGE_RULE_PROPOSED_STATUS", "ConflictReviewMode", "ConflictReviewOutcome", "ConflictReviewResult",
    "EgressBatchDispatchResult", "EgressDispatchTrace", "EgressEligibilityResult", "LessonMergeResult",
    "LessonOracleAssessment", "PolicyProvider", "conditions_overlap", "evaluate_lesson_egress",
    "evaluate_lesson_lifecycle_oracle", "intersect_conditions", "merge_lessons", "reactivate_from_suspended",
    "resolve_conflicted_lesson", "run_conflict_review", "send_egress_lesson_batch",
]
