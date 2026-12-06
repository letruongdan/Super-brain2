"""Internal DTOs, applicability overlap, lineage egress, and outbound sanitization helpers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType

from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.domain.lessons import lifecycle as _lc
from superbrain.domain.lessons._lifecycle_types import invalid_lesson_input as _invalid
from superbrain.ports import lessons as _lp
from superbrain.ports.lessons import ApplicabilityCondition, LessonEgressPolicy, LessonRecord, LessonState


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
class ConflictReviewResult(_lp.LessonJsonMixin):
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
class EgressEligibilityResult(_lp.LessonJsonMixin):
    """Live provider egress eligibility checked against current policy of every lineage source."""

    eligible: bool
    reason_code: str
    policy_epoch: int
    blocked_repo_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class LessonOracleAssessment(_lp.LessonJsonMixin):
    """Pure oracle output separating proof verification, Conflict Review, serving, and egress."""

    proof_verification: _lc.ProofVerificationResult
    conflict_review: ConflictReviewResult
    serving_eligibility: _lc.ServingEligibilityResult
    egress_eligibility: EgressEligibilityResult
    final_lesson: LessonRecord


@dataclass(frozen=True)
class LessonMergeResult(_lp.LessonJsonMixin):
    """Merged lesson output preserving full provenance, source lineage, and deduped proof lineage."""

    merged_lesson: LessonRecord
    superseded_parents: tuple[_lc.LessonTransitionResult, _lc.LessonTransitionResult]
    ledger_entry: _lp.LessonLedgerEntry
    deduped_proof_count: int
    independent_proof_count: int


@dataclass(frozen=True)
class EgressDispatchTrace(_lp.LessonJsonMixin):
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
class EgressBatchDispatchResult(_lp.LessonJsonMixin):
    """Result of dispatching an outbound egress batch via ``EgressReceiverPort``."""

    sent: bool
    included_lesson_ids: tuple[str, ...]
    local_only_lesson_ids: tuple[str, ...]
    excluded_reasons: Mapping[str, str]
    outbound_batch: _lp.OutboundEgressBatch | None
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
    return all(_dim_overlaps(x, y) for x, y in (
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
        languages=_intersect_dim(a.languages, b.languages), tags=_intersect_dim(a.tags, b.tags),
    )


def peer_identity_key(item: LessonRecord) -> tuple[str, int, int, str]:
    """Return full identity tuple ``(lesson_id, revision, revision_epoch, content_digest)`` for a peer lesson."""
    return (item.lesson_id, item.revision, item.revision_epoch, item.content_digest)


def admissible_overlapping(
    candidate: LessonRecord, active_lessons: Sequence[LessonRecord], policy: LessonEgressPolicy
) -> tuple[LessonRecord, ...]:
    """Return active peer lessons admissible under ``policy`` whose applicability overlaps ``candidate``."""
    return tuple(
        item
        for item in active_lessons
        if item.state is LessonState.ACTIVE
        and item.lesson_id != candidate.lesson_id
        and _lc.check_policy_admission(item, policy=policy, require_merge_approval=False) is None
        and conditions_overlap(candidate.applicability, item.applicability)
    )


def check_lineage_egress(lesson: LessonRecord, policy: LessonEgressPolicy) -> tuple[bool, str, tuple[str, ...]]:
    """Verify current ``provider_egress`` and restriction status across every source in ``lesson.lineage``."""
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
        if is_q or (ref.source.kind, ref.source.id) in policy.tombstoned_holders:
            return False, "egress_denied_source_restricted", (ref.repo_id,)
    return True, "egress_allowed", ()


def evaluate_lesson_egress(
    lesson: LessonRecord,
    policy: LessonEgressPolicy,
    *,
    merge_approval: _lp.LessonApprovalEvidence | None = None,
) -> EgressEligibilityResult:
    """Check current ``provider_egress`` across EVERY source in ``lesson.lineage`` (§9, §14.2)."""
    if not isinstance(lesson, LessonRecord) or not isinstance(policy, LessonEgressPolicy):
        raise _invalid()
    serving = _lc.evaluate_serving_eligibility(lesson, policy=policy, merge_approval=merge_approval)
    if not serving.eligible:
        return EgressEligibilityResult(False, serving.reason_code, policy.policy_epoch)
    ok, reason, blocked = check_lineage_egress(lesson, policy)
    return EgressEligibilityResult(ok, reason, policy.policy_epoch, blocked)


def forbidden_lows(lessons: Sequence[LessonRecord], policy: LessonEgressPolicy | None = None) -> set[str]:
    """Collect lowercased internal identifiers and lineage tokens forbidden from outbound payloads."""
    toks: set[str] = {policy.store_id, policy.owner_id, *policy.repo_policies.keys()} if policy else set()
    for ls in lessons:
        toks.update((ls.lesson_id, ls.owner_id, ls.repo_id, *ls.provenance.origin_lesson_ids))
        toks.update(pid for pid, _, _ in ls.provenance.merged_from)
        toks.update(x for ref in ls.lineage for x in (ref.repo_id, ref.source.id))
        toks.update(x for p in ls.proof_lineage for x in (p.proof_id, p.task_id, p.source_snapshot_id))
        toks.update(p.session_ref for p in ls.proof_lineage if p.session_ref)
        toks.update(x for p in ls.proof_lineage if p.approval for x in (p.approval.approval_id, p.approval.store_id))
        if ls.provenance.merge_approval_id:
            toks.add(ls.provenance.merge_approval_id)
    return {t.lower() for t in toks if t}


def validate_outbound_clean(lesson: LessonRecord, lows: set[str]) -> bool:
    """Scan ``l0_summary`` and all ``applicability`` fields case-insensitively for leaks."""
    app = lesson.applicability
    fields = (lesson.l0_summary, app.topic, *app.os_families, *app.harnesses, *app.languages, *app.tags)
    for raw in fields:
        low = raw.lower()
        if "<private>" in low or "</private>" in low or "sha256:" in low or any(t in low for t in lows):
            return False
    return True


def resolve_store_id(expected_store_id: str | None, policy: LessonEgressPolicy | None) -> str | None:
    """Resolve and cross-check ``expected_store_id`` against ``policy.store_id``."""
    if policy is None:
        return expected_store_id
    if expected_store_id is not None and expected_store_id != policy.store_id:
        raise _invalid("expected_store_id does not match policy.store_id")
    return expected_store_id or policy.store_id


def resolve_trust_generation(current_trust_generation: int | None, policy: LessonEgressPolicy | None) -> int | None:
    """Resolve and cross-check ``current_trust_generation`` against ``policy.trust_generation``."""
    if policy is None:
        return current_trust_generation
    if current_trust_generation is not None and current_trust_generation != policy.trust_generation:
        raise _invalid("current_trust_generation does not match policy.trust_generation")
    return policy.trust_generation


def not_run_result(state: LessonState, reason: str) -> ConflictReviewResult:
    """Return unverified/not-run ConflictReviewResult."""
    return ConflictReviewResult(
        ConflictReviewOutcome.NOT_RUN_UNVERIFIED, False, ConflictReviewMode.NOT_RUN, (), (), state, 0, reason
    )


def held_pending_result(
    overlap_ids: tuple[str, ...], invocations: int, reason_code: str
) -> tuple[ConflictReviewResult, None]:
    """Return fail-closed pending_conflict_check ConflictReviewResult."""
    return ConflictReviewResult(
        ConflictReviewOutcome.PENDING_RULES_OVERLAP, False, ConflictReviewMode.RULES_OVERLAP_HELD,
        overlap_ids, (), LessonState.PENDING_CONFLICT_CHECK, invocations, reason_code,
    ), None


PolicyProvider = Callable[[], LessonEgressPolicy]


def read_live_policy(
    fallback: LessonEgressPolicy, provider: PolicyProvider | None
) -> LessonEgressPolicy | None:
    """Read current live policy from ``provider`` when given, failing closed on error or invalid type."""
    if provider is None:
        return fallback
    try:
        current = provider()
    except (BrainError, RuntimeError, LookupError, OSError):
        return None
    return current if isinstance(current, LessonEgressPolicy) else None


def verify_live_review_guard(
    init_pol: LessonEgressPolicy,
    cur_pol: LessonEgressPolicy | None,
    candidate: LessonRecord,
    peers: Sequence[LessonRecord],
    *,
    merge_approval: _lp.LessonApprovalEvidence | None = None,
    require_jev_egress: bool = True,
) -> str | None:
    """Re-verify live policy epoch, trust context, admission, and optional Jev egress before side effects."""
    if cur_pol is None:
        return "rules_overlap_policy_unavailable" if require_jev_egress else "not_run_policy_unavailable"
    if cur_pol.policy_epoch != init_pol.policy_epoch:
        return "rules_overlap_policy_epoch_changed" if require_jev_egress else "not_run_policy_epoch_changed"
    if cur_pol.store_id != init_pol.store_id or cur_pol.trust_generation != init_pol.trust_generation:
        return "rules_overlap_trust_context_changed" if require_jev_egress else "not_run_trust_context_changed"
    if require_jev_egress and not cur_pol.jev_enabled:
        return "rules_overlap_jev_disabled"
    if (
        _lc.check_policy_admission(candidate, policy=cur_pol, merge_approval=merge_approval) is not None
        or any(_lc.check_policy_admission(p, policy=cur_pol, require_merge_approval=False) is not None for p in peers)
    ):
        return "rules_overlap_policy_admission_blocked" if require_jev_egress else "not_run_policy_admission_blocked"
    if require_jev_egress and (
        not check_lineage_egress(candidate, cur_pol)[0]
        or any(not check_lineage_egress(p, cur_pol)[0] for p in peers)
    ):
        return "rules_overlap_egress_denied"
    return None


def activate_checked(
    candidate: LessonRecord, *, mode: ConflictReviewMode, overlap_ids: tuple[str, ...], invocations: int,
    reason: str, actor: str, policy: LessonEgressPolicy, recorded_at: str,
    merge_approval: _lp.LessonApprovalEvidence | None = None,
) -> tuple[ConflictReviewResult, _lc.LessonTransitionResult]:
    """Enforce admission and transition ``pending_conflict_check -> active``."""
    blocked = _lc.check_policy_admission(candidate, policy=policy, merge_approval=merge_approval)
    if blocked is not None:
        raise _invalid(blocked[0])
    spec = _lc.require_transition(LessonState.PENDING_CONFLICT_CHECK, LessonState.ACTIVE, actor)
    activated = replace(
        candidate, state=LessonState.ACTIVE, conflict_review_passed=True, conflict_checked_epoch=policy.policy_epoch
    )
    entry = _lp.LessonLedgerEntry(
        spec.ledger_event, candidate.lesson_id, candidate.revision, LessonState.PENDING_CONFLICT_CHECK,
        LessonState.ACTIVE, actor, reason, (), policy.policy_epoch, recorded_at,
    )
    res = ConflictReviewResult(
        ConflictReviewOutcome.PASSED, True, mode, overlap_ids, (), LessonState.ACTIVE, invocations, reason
    )
    return res, _lc.LessonTransitionResult(activated, entry)


def rebind_narrowed_confirm_proof(
    lesson: LessonRecord,
    *,
    approval: _lp.LessonApprovalEvidence,
    confirm_approval: _lp.LessonApprovalEvidence | None,
    new_app: ApplicabilityCondition,
    target_digest: str,
    store_id: str | None,
    trust_gen: int | None,
) -> tuple[tuple[_lp.LessonProofRecord, ...], _lp.LessonProvenance, tuple[str, ...]]:
    """Require a distinct ``lesson_confirm`` approval on narrowed USER_CONFIRMED digests and re-bind lineage."""
    is_uc = lesson.source is _lp.EvidenceSource.USER_CONFIRMED or any(
        p.source is _lp.EvidenceSource.USER_CONFIRMED for p in lesson.proof_lineage
    )
    if target_digest == lesson.content_digest or not is_uc:
        return lesson.proof_lineage, lesson.provenance, (approval.approval_id,)
    if confirm_approval is None:
        raise _invalid("narrowing user_confirmed lesson requires fresh lesson_confirm approval binding narrowed digest")
    if confirm_approval.approval_id == approval.approval_id:
        raise _invalid("confirm_approval must be distinct from conflict resolution approval")
    c_err = _lc.validate_approval_tuple(
        confirm_approval, expected_actions=("lesson_confirm",), lesson=lesson,
        expected_store_id=store_id, current_trust_generation=trust_gen, expected_content_digest=target_digest,
    )
    if c_err is not None:
        raise _invalid(c_err)
    aid_hex = digest_bytes(confirm_approval.approval_id.encode("utf-8")).split(":", 1)[1][:24]
    new_confirm = _lc.normalize_evidence_submission(
        proof_id=f"confirm-{aid_hex}", lesson_id=lesson.lesson_id, lesson_revision=lesson.revision,
        taxonomy_kind=lesson.taxonomy_kind, channel=_lp.IngestionChannel.APPROVAL_GATE,
        task_id=f"conflict-resolve-{aid_hex}", session_ref=None, source_snapshot_id=confirm_approval.approval_id,
        claim_criterion="owner_confirmed_narrowed_applicability", conclusion_scope=new_app, approval=confirm_approval,
    )
    kept_proofs = tuple(
        p for p in lesson.proof_lineage
        if not (
            p.source is _lp.EvidenceSource.USER_CONFIRMED
            and (p.lesson_id, p.lesson_revision) == (lesson.lesson_id, lesson.revision)
        )
    )
    new_prov = (
        replace(lesson.provenance, merge_approval_id=approval.approval_id)
        if lesson.provenance.merge_approval_id is not None
        else lesson.provenance
    )
    return (*kept_proofs, new_confirm), new_prov, (approval.approval_id, confirm_approval.approval_id)


def filter_egress_batch(
    lessons: Sequence[LessonRecord],
    active_pol: LessonEgressPolicy,
    request_kind: str,
    merge_approvals: Mapping[str, _lp.LessonApprovalEvidence] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, str], _lp.OutboundEgressBatch | None]:
    """Filter outbound egress batch items against live serving, Jev, lineage egress, and sanitization."""
    included_ids, local_only_ids = [], []
    excluded_reasons: dict[str, str] = {}
    outbound_items: list[_lp.OutboundEgressLessonItem] = []
    for lesson in lessons:
        m_appr = None if merge_approvals is None else merge_approvals.get(lesson.lesson_id)
        serving = _lc.evaluate_serving_eligibility(lesson, policy=active_pol, merge_approval=m_appr)
        if not serving.eligible:
            excluded_reasons[lesson.lesson_id] = serving.reason_code
            continue
        if not active_pol.jev_enabled:
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = "jev_disabled"
            continue
        egress = evaluate_lesson_egress(lesson, active_pol, merge_approval=m_appr)
        if not egress.eligible:
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = egress.reason_code
            continue
        if not validate_outbound_clean(lesson, forbidden_lows((lesson,), active_pol)):
            local_only_ids.append(lesson.lesson_id)
            excluded_reasons[lesson.lesson_id] = "outbound_privacy_or_ref_leak"
            continue
        cand_ref = f"cand-{len(outbound_items)}"
        outbound_items.append(_lp.OutboundEgressLessonItem(cand_ref, lesson.l0_summary, lesson.applicability))
        included_ids.append(lesson.lesson_id)
    batch = (
        _lp.OutboundEgressBatch(active_pol.policy_epoch, tuple(outbound_items), request_kind)
        if active_pol.jev_enabled and outbound_items else None
    )
    return tuple(included_ids), tuple(local_only_ids), excluded_reasons, batch
