"""SP5-C pure domain tests: Lesson lifecycle, proof taxonomy, transitions, and 3-assertion oracle.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.1-8.4, §11.3, §14.2, §19, §20)
- docs/superpowers/plans/2026-12-06-sp5-parallel-work.md (Section C)
- docs/design/sp5-c-lesson-lifecycle-oracle.md
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import LineageRef, ObjectRef, RepoPolicy
from superbrain.domain.lessons import (
    TERMINAL_LESSON_STATES,
    TRANSITION_TABLE,
    check_policy_admission,
    demote_to_dormant,
    evaluate_lesson_egress,
    evaluate_lesson_lifecycle_oracle,
    evaluate_serving_eligibility,
    merge_lessons,
    normalize_evidence_submission,
    reactivate_from_dormant,
    reactivate_from_suspended,
    resolve_conflicted_lesson,
    revoke_lesson,
    run_conflict_review,
    supersede_lesson,
    suspend_lesson,
    validate_approval_tuple,
    verify_and_queue_conflict_check,
    verify_lesson_proof,
)
from superbrain.domain.lessons._egress_utils import peer_identity_key
from superbrain.domain.lessons._lifecycle_types import check_user_confirmed_admission
from superbrain.domain.lessons.lifecycle import validate_approval_subject
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    ClaimType,
    CommandObservation,
    EvidenceSource,
    IngestionChannel,
    InterveningChange,
    JevConflictVerdict,
    LessonApprovalEvidence,
    LessonEgressPolicy,
    LessonKind,
    LessonProofRecord,
    LessonProvenance,
    LessonRecord,
    LessonState,
    ProofTaxonomyKind,
    SourceVerification,
    compute_lesson_content_digest,
    record_to_dict,
)

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "notes" / "sp5-fixtures" / "lesson_lifecycle_cases_v1.json"
)


def _load_fixture() -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return raw


def _cond(raw: dict[str, Any]) -> ApplicabilityCondition:
    return ApplicabilityCondition(
        topic=str(raw["topic"]),
        os_families=tuple(raw.get("os_families", ())),
        harnesses=tuple(raw.get("harnesses", ())),
        languages=tuple(raw.get("languages", ())),
        tags=tuple(raw.get("tags", ())),
    )


def _lineage(owner_id: str, repo_id: str) -> frozenset[LineageRef]:
    return frozenset({
        LineageRef(
            owner_id=owner_id,
            repo_id=repo_id,
            source=ObjectRef(
                kind="workspace_binding",
                id=f"chk-{repo_id}",
                revision=1,
                digest=digest_bytes(repo_id.encode()),
            ),
        )
    })


def _policy(
    *,
    owner_id: str = "owner-dan",
    repo_ids: tuple[str, ...] = ("repo-main",),
    jev_enabled: bool = False,
) -> LessonEgressPolicy:
    return LessonEgressPolicy(
        store_id="store-sp5-main",
        owner_id=owner_id,
        policy_epoch=1,
        jev_enabled=jev_enabled,
        repo_policies={
            rid: RepoPolicy(repo_id=rid, owner_id=owner_id, provider_egress_enabled=True) for rid in repo_ids
        },
    )


def _tool_proof(
    *,
    proof_id: str = "proof-tool-1",
    lesson_id: str = "lesson-1",
    lesson_revision: int = 1,
    task_id: str = "task-1",
    session_ref: str = "sha256:" + ("a" * 64),
    source_snapshot_id: str = "snap-1",
    scope: ApplicabilityCondition,
    command: str = "uv run --locked pytest -q",
    red_exit: int = 1,
    green_exit: int = 0,
    native_verified: bool = True,
    taxonomy_kind: ProofTaxonomyKind = ProofTaxonomyKind.BUGFIX,
    observation_summary: str | None = None,
) -> LessonProofRecord:
    snap_before = digest_bytes(b"before-tree")
    snap_after = digest_bytes(b"after-tree")
    return normalize_evidence_submission(
        proof_id=proof_id,
        lesson_id=lesson_id,
        lesson_revision=lesson_revision,
        taxonomy_kind=taxonomy_kind,
        channel=IngestionChannel.CAPTURE_ADAPTER,
        native_host_receipt_verified=native_verified,
        task_id=task_id,
        session_ref=session_ref,
        source_snapshot_id=source_snapshot_id,
        claim_criterion="Verified fix criterion",
        conclusion_scope=scope,
        red_run=CommandObservation(command, red_exit, digest_bytes(b"red-out"), "2026-12-06T10:00:00Z", snap_before),
        intervening_change=InterveningChange(digest_bytes(b"diff-1"), "2026-12-06T10:01:00Z", snap_before, snap_after),
        green_run=CommandObservation(
            command, green_exit, digest_bytes(b"green-out"), "2026-12-06T10:02:00Z", snap_after
        ),
        observation_summary=observation_summary,
    )


def _candidate_lesson(
    *,
    lesson_id: str = "lesson-1",
    owner_id: str = "owner-dan",
    repo_id: str = "repo-main",
    claim_type: ClaimType = ClaimType.TECHNICAL,
    taxonomy_kind: ProofTaxonomyKind = ProofTaxonomyKind.BUGFIX,
    scope: ApplicabilityCondition | None = None,
    proofs: tuple[LessonProofRecord, ...] = (),
) -> LessonRecord:
    app = scope or ApplicabilityCondition(
        topic="sqlite_wal", os_families=("windows",), harnesses=("claude-code",), languages=("python",)
    )
    l0 = "Enable synchronous=FULL with SQLite WAL mode"
    content = "Ensure WAL connections configure PRAGMA synchronous=FULL for crash safety."
    digest = digest_bytes(canonical_json({"applicability": app.to_dict(), "content": content, "l0_summary": l0}))
    return LessonRecord(
        lesson_id=lesson_id,
        revision=1,
        revision_epoch=0,
        owner_id=owner_id,
        repo_id=repo_id,
        kind=LessonKind.WORLD if taxonomy_kind is ProofTaxonomyKind.WORLD else LessonKind.EXPERIENCE,
        claim_type=claim_type,
        taxonomy_kind=taxonomy_kind,
        l0_summary=l0,
        content=content,
        content_digest=digest,
        applicability=app,
        state=LessonState.CANDIDATE,
        source=EvidenceSource.AGENT_REPORTED,
        lineage=_lineage(owner_id, repo_id),
        unknown_source=False,
        proof_lineage=proofs,
        provenance=LessonProvenance(origin_lesson_ids=(lesson_id,)),
    )


def test_transition_table_covers_all_nine_states_and_proposed_markers() -> None:
    fixture = _load_fixture()
    assert fixture["schema_version"] == "sp5.lesson_lifecycle.v1"
    assert fixture["jev_default_enabled"] is False
    assert set(fixture["proposed_taxonomy_pending_approval"]) == {"world", "successful_strategy"}

    seen_states: set[LessonState] = set()
    for row in TRANSITION_TABLE:
        if row.from_state is not None:
            seen_states.add(row.from_state)
        seen_states.add(row.to_state)
    assert seen_states == set(LessonState)

    proposed_rows = [r for r in TRANSITION_TABLE if "PROPOSED / pending owner approval" in r.approval_status]
    assert any(r.from_state is LessonState.CONFLICTED for r in proposed_rows)
    assert any(r.from_state is LessonState.ACTIVE and r.to_state is LessonState.DORMANT for r in proposed_rows)
    assert any(r.to_state is LessonState.SUPERSEDED for r in proposed_rows)
    assert LessonEgressPolicy(store_id="store-1", owner_id="owner-1", policy_epoch=0).jev_enabled is False


def test_contrast_cases_from_fixture_separate_three_independent_assertions() -> None:
    fixture = _load_fixture()
    policy = _policy()

    for case in fixture["contrast_cases"]:
        if "submissions" not in case:
            continue
        scope = _cond(case["applicability"])
        lesson_id = f"lesson-{case['case_id']}"
        subs: list[LessonProofRecord] = []
        for sub in case["submissions"]:
            ch = IngestionChannel(sub["channel"])
            if ch is IngestionChannel.SUBMIT_EPISODE:
                subs.append(
                    normalize_evidence_submission(
                        proof_id=sub["proof_id"],
                        lesson_id=lesson_id,
                        lesson_revision=1,
                        taxonomy_kind=ProofTaxonomyKind(case["taxonomy_kind"]),
                        channel=ch,
                        native_host_receipt_verified=sub["native_host_receipt_verified"],
                        client_claimed_source=sub.get("client_claimed_source"),
                        task_id=sub["task_id"],
                        session_ref=sub["session_ref"],
                        source_snapshot_id=sub["source_snapshot_id"],
                        claim_criterion=sub["claim_criterion"],
                        conclusion_scope=scope,
                    )
                )
            else:
                subs.append(
                    _tool_proof(
                        proof_id=sub["proof_id"],
                        lesson_id=lesson_id,
                        task_id=sub["task_id"],
                        session_ref=sub["session_ref"],
                        source_snapshot_id=sub["source_snapshot_id"],
                        scope=scope,
                        command=sub["command"],
                        red_exit=sub.get("red_exit_code", 1),
                        green_exit=sub.get("green_exit_code", 0),
                        native_verified=sub["native_host_receipt_verified"],
                    )
                )

        lesson = _candidate_lesson(
            lesson_id=lesson_id,
            claim_type=ClaimType(case["claim_type"]),
            taxonomy_kind=ProofTaxonomyKind(case["taxonomy_kind"]),
            scope=scope,
            proofs=tuple(subs),
        )
        assessment = evaluate_lesson_lifecycle_oracle(lesson, active_lessons=(), policy=policy)
        exp = case["expected"]

        if "assigned_sources" in exp:
            assert [p.source.value for p in subs] == exp["assigned_sources"]
        # Assertion (1): proof verification
        assert assessment.proof_verification.verified is exp["proof_verified"]
        assert assessment.proof_verification.independent_proof_count == exp["independent_proof_count"]
        if "proof_reason_code" in exp:
            assert assessment.proof_verification.reason_code == exp["proof_reason_code"]
        if "measured_effective" in exp:
            assert assessment.proof_verification.measured_effective is exp["measured_effective"]

        # Assertion (2): Conflict Review result
        assert assessment.conflict_review.passed is exp["conflict_review_passed"]
        if "conflict_review_outcome" in exp:
            assert assessment.conflict_review.outcome.value == exp["conflict_review_outcome"]

        # Assertion (3): serving eligibility
        assert assessment.serving_eligibility.eligible is exp["serving_eligible"]
        assert assessment.final_lesson.state.value == exp["final_state"]

        # Canonical JSON serialization succeeds on every assessment
        encoded = canonical_json(assessment.to_dict()).decode("utf-8")
        assert lesson_id in encoded


def test_bugfix_proof_mutations_fail_closed_with_positive_twin() -> None:
    scope = ApplicabilityCondition(topic="testing", os_families=("windows",), languages=("python",))
    base_lesson = _candidate_lesson(lesson_id="lesson-mut", scope=scope)
    snap_a = digest_bytes(b"snap-a")
    snap_b = digest_bytes(b"snap-b")

    valid = _tool_proof(lesson_id="lesson-mut", scope=scope)
    assert verify_lesson_proof(base_lesson, (valid,)).verified is True

    mutations: list[tuple[LessonProofRecord, str]] = [
        (_tool_proof(lesson_id="lesson-mut", scope=scope, red_exit=0), "rejected_red_not_failing"),
        (_tool_proof(lesson_id="lesson-mut", scope=scope, green_exit=2), "rejected_green_not_passing"),
        (
            LessonProofRecord(
                proof_id="p-cmd",
                lesson_id="lesson-mut",
                lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.BUGFIX,
                channel=IngestionChannel.CAPTURE_ADAPTER,
                source=EvidenceSource.TOOL_OBSERVED,
                source_verification=SourceVerification.VERIFIED_HOST,
                task_id="t1",
                session_ref="sha256:" + ("b" * 64),
                source_snapshot_id="s1",
                claim_criterion="crit",
                conclusion_scope=scope,
                red_run=CommandObservation("pytest a.py", 1, digest_bytes(b"r"), "2026-12-06T10:00:00Z", snap_a),
                intervening_change=InterveningChange(digest_bytes(b"d"), "2026-12-06T10:01:00Z", snap_a, snap_b),
                green_run=CommandObservation("pytest b.py", 0, digest_bytes(b"g"), "2026-12-06T10:02:00Z", snap_b),
            ),
            "rejected_command_mismatch",
        ),
        (
            LessonProofRecord(
                proof_id="p-time",
                lesson_id="lesson-mut",
                lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.BUGFIX,
                channel=IngestionChannel.CAPTURE_ADAPTER,
                source=EvidenceSource.TOOL_OBSERVED,
                source_verification=SourceVerification.VERIFIED_HOST,
                task_id="t1",
                session_ref="sha256:" + ("b" * 64),
                source_snapshot_id="s1",
                claim_criterion="crit",
                conclusion_scope=scope,
                red_run=CommandObservation("pytest a.py", 1, digest_bytes(b"r"), "2026-12-06T10:05:00Z", snap_a),
                intervening_change=InterveningChange(digest_bytes(b"d"), "2026-12-06T10:01:00Z", snap_a, snap_b),
                green_run=CommandObservation("pytest a.py", 0, digest_bytes(b"g"), "2026-12-06T10:06:00Z", snap_b),
            ),
            "rejected_temporal_order",
        ),
        (
            LessonProofRecord(
                proof_id="p-nochange",
                lesson_id="lesson-mut",
                lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.BUGFIX,
                channel=IngestionChannel.CAPTURE_ADAPTER,
                source=EvidenceSource.TOOL_OBSERVED,
                source_verification=SourceVerification.VERIFIED_HOST,
                task_id="t1",
                session_ref="sha256:" + ("b" * 64),
                source_snapshot_id="s1",
                claim_criterion="crit",
                conclusion_scope=scope,
                red_run=CommandObservation("pytest a.py", 1, digest_bytes(b"r"), "2026-12-06T10:00:00Z", snap_a),
                intervening_change=InterveningChange(digest_bytes(b"d"), "2026-12-06T10:01:00Z", snap_a, snap_a),
                green_run=CommandObservation("pytest a.py", 0, digest_bytes(b"g"), "2026-12-06T10:02:00Z", snap_a),
            ),
            "rejected_missing_intervening_change",
        ),
        (_tool_proof(lesson_id="other-lesson", scope=scope), "rejected_subject_mismatch"),
        (
            _tool_proof(
                lesson_id="lesson-mut",
                scope=ApplicabilityCondition(topic="other_topic", os_families=("windows",), languages=("python",)),
            ),
            "rejected_scope_mismatch",
        ),
    ]
    for bad_proof, expected_code in mutations:
        res = verify_lesson_proof(base_lesson, (bad_proof,))
        assert res.verified is False
        assert res.reason_code == expected_code

    # Narrow proof (os=("windows",)) cannot verify an unrestricted all-OS lesson (os=())
    broad_lesson = _candidate_lesson(lesson_id="lesson-broad", scope=ApplicabilityCondition(topic="testing"))
    narrow_proof = _tool_proof(
        lesson_id="lesson-broad",
        scope=ApplicabilityCondition(topic="testing", os_families=("windows",)),
    )
    narrow_res = verify_lesson_proof(broad_lesson, (narrow_proof,))
    assert narrow_res.verified is False
    assert narrow_res.reason_code == "rejected_scope_mismatch"


def test_user_confirmed_preference_vs_technical_agreement_only_and_approval_tuple() -> None:
    pref_lesson = _candidate_lesson(
        lesson_id="lesson-pref",
        claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )
    tech_lesson = _candidate_lesson(lesson_id="lesson-tech", claim_type=ClaimType.TECHNICAL)

    pref_approval = LessonApprovalEvidence(
        approval_id="appr-1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="lesson_confirm", lesson_id="lesson-pref", lesson_revision=1, content_digest=pref_lesson.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pref_proof = normalize_evidence_submission(
        proof_id="p-pref", lesson_id="lesson-pref", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-pref", session_ref=None, source_snapshot_id="snap-p", claim_criterion="Prefer uv",
        conclusion_scope=pref_lesson.applicability, approval=pref_approval,
    )
    pref_res = verify_lesson_proof(
        pref_lesson, (pref_proof,), expected_store_id="store-sp5-main", current_trust_generation=2
    )
    assert pref_res.verified is True
    assert pref_res.measured_effective is False
    assert pref_res.agreement_only is False
    assert pref_res.reason_code == "verified_user_confirmed_preference"

    # Technical user_confirmed -> agreement_only=True, measured_effective=False (§8.2)
    tech_approval = LessonApprovalEvidence(
        approval_id="appr-2", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="lesson_confirm", lesson_id="lesson-tech", lesson_revision=1, content_digest=tech_lesson.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    tech_proof = normalize_evidence_submission(
        proof_id="p-tech", lesson_id="lesson-tech", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-tech", session_ref=None, source_snapshot_id="snap-t", claim_criterion="User agreed",
        conclusion_scope=tech_lesson.applicability, approval=tech_approval,
    )
    tech_res = verify_lesson_proof(
        tech_lesson, (tech_proof,), expected_store_id="store-sp5-main", current_trust_generation=2
    )
    assert tech_res.verified is True
    assert tech_res.measured_effective is False
    assert tech_res.agreement_only is True
    assert tech_res.reason_code == "verified_user_confirmed_agreement_only"

    # Stale trust_generation or wrong store_id fails closed (Lens #6)
    stale_res = verify_lesson_proof(
        pref_lesson, (pref_proof,), expected_store_id="store-sp5-main", current_trust_generation=3
    )
    assert stale_res.verified is False
    assert stale_res.reason_code == "rejected_stale_trust_generation"

    wrong_store_res = verify_lesson_proof(
        pref_lesson, (pref_proof,), expected_store_id="other-store", current_trust_generation=2
    )
    assert wrong_store_res.verified is False
    assert wrong_store_res.reason_code == "rejected_approval_store_mismatch"


def test_proposed_world_and_successful_strategy_fail_closed_by_default() -> None:
    scope = ApplicabilityCondition(topic="env_fact", os_families=("windows",))
    for kind in (ProofTaxonomyKind.WORLD, ProofTaxonomyKind.SUCCESSFUL_STRATEGY):
        p1 = _tool_proof(
            proof_id="p1", lesson_id=f"l-{kind.value}", task_id="t1", session_ref="sha256:" + ("1" * 64),
            scope=scope, taxonomy_kind=kind, observation_summary="Observed host rule",
        )
        p2 = _tool_proof(
            proof_id="p2", lesson_id=f"l-{kind.value}", task_id="t2", session_ref="sha256:" + ("2" * 64),
            scope=scope, taxonomy_kind=kind, observation_summary="Observed host rule again",
        )
        lesson = _candidate_lesson(lesson_id=f"l-{kind.value}", taxonomy_kind=kind, scope=scope, proofs=(p1, p2))

        default_res = verify_lesson_proof(lesson, (p1, p2))
        assert default_res.verified is False
        assert default_res.reason_code == "rejected_proposed_taxonomy_unapproved"

        # With explicit opt-in, 1 episode or 2 tasks sharing one session is insufficient;
        # 2 distinct tasks & distinct sessions verify.
        one_res = verify_lesson_proof(lesson, (p1,), allow_proposed_taxonomy=True)
        assert one_res.verified is False
        same_sess = _tool_proof(
            proof_id="p-same-sess", lesson_id=f"l-{kind.value}", task_id="t3", session_ref="sha256:" + ("1" * 64),
            scope=scope, taxonomy_kind=kind, observation_summary="Same session across task t3",
        )
        assert verify_lesson_proof(lesson, (p1, same_sess), allow_proposed_taxonomy=True).verified is False
        two_res = verify_lesson_proof(lesson, (p1, p2), allow_proposed_taxonomy=True)
        assert two_res.verified is True
        assert two_res.independent_proof_count == 2


def test_dormant_suspended_revoked_superseded_and_forbidden_transitions() -> None:
    scope = ApplicabilityCondition(topic="cli_safety", os_families=("windows",))
    p1 = _tool_proof(
        proof_id="p1", lesson_id="lesson-life", task_id="t1", session_ref="sha256:" + ("a" * 64), scope=scope
    )
    cand = _candidate_lesson(lesson_id="lesson-life", scope=scope, proofs=(p1,))
    policy = _policy()

    # Cannot jump candidate -> active or create active without conflict_review_passed=True
    with pytest.raises(BrainError) as exc_active:
        LessonRecord(
            lesson_id="bad", revision=1, revision_epoch=0, owner_id="owner-dan", repo_id="repo-main",
            kind=LessonKind.EXPERIENCE, claim_type=ClaimType.TECHNICAL, taxonomy_kind=ProofTaxonomyKind.BUGFIX,
            l0_summary="bad", content="bad", content_digest=cand.content_digest, applicability=scope,
            state=LessonState.ACTIVE, source=EvidenceSource.TOOL_OBSERVED, lineage=cand.lineage,
            unknown_source=False, proof_lineage=(), provenance=LessonProvenance(origin_lesson_ids=("bad",)),
            conflict_review_passed=False,
        )
    assert exc_active.value.code is ErrorCode.INVALID_INPUT

    assessed = evaluate_lesson_lifecycle_oracle(cand, active_lessons=(), policy=policy)
    active = assessed.final_lesson
    assert active.state is LessonState.ACTIVE
    assert evaluate_serving_eligibility(active, policy=policy).eligible is True

    # Active -> Dormant clears conflict_review_passed and blocks serving
    dormant_res = demote_to_dormant(
        active, actor="system:worker:measurement", reason_code="holdout_harm",
        recorded_at="2026-12-06T12:00:00Z", policy_epoch=1,
    )
    dormant = dormant_res.lesson
    assert dormant.state is LessonState.DORMANT
    assert dormant.conflict_review_passed is False
    assert evaluate_serving_eligibility(dormant, policy=policy).eligible is False

    # Dormant cannot reuse old proof/same (task, session, source)
    dup_proof = _tool_proof(
        proof_id="p1-dup", lesson_id="lesson-life", task_id="t1", session_ref="sha256:" + ("a" * 64), scope=scope
    )
    with pytest.raises(BrainError):
        reactivate_from_dormant(dormant, dup_proof, policy=policy)

    # Dormant with genuinely new independent proof routes through pending_conflict_check -> active
    p2 = _tool_proof(
        proof_id="p2", lesson_id="lesson-life", task_id="t2", session_ref="sha256:" + ("b" * 64), scope=scope
    )
    requeued = reactivate_from_dormant(
        dormant, p2, policy_epoch=1, recorded_at="2026-12-06T12:05:00Z", policy=policy
    ).lesson
    assert requeued.state is LessonState.PENDING_CONFLICT_CHECK
    assert evaluate_serving_eligibility(requeued, policy=policy).eligible is False
    reactivated = evaluate_lesson_lifecycle_oracle(requeued, active_lessons=(), policy=policy).final_lesson
    assert reactivated.state is LessonState.ACTIVE
    assert evaluate_serving_eligibility(reactivated, policy=policy).eligible is True

    # Active -> Suspended -> Revoked (terminal) bumps policy_epoch and blocks further transitions
    suspended = suspend_lesson(
        reactivated, actor="user:cli", reason_code="audit", recorded_at="2026-12-06T12:10:00Z", policy_epoch=1
    ).lesson
    assert suspended.state is LessonState.SUSPENDED
    assert evaluate_serving_eligibility(suspended, policy=policy).eligible is False

    revoked_tr = revoke_lesson(
        suspended, actor="user:cli", reason_code="invalidated", recorded_at="2026-12-06T12:15:00Z", policy_epoch=1
    )
    assert revoked_tr.policy_epoch_incremented is True
    assert revoked_tr.ledger_entry.policy_epoch == 2
    revoked = revoked_tr.lesson
    assert revoked.state in TERMINAL_LESSON_STATES
    assert evaluate_serving_eligibility(revoked, policy=policy).eligible is False

    with pytest.raises(BrainError):
        suspend_lesson(
            revoked, actor="user:cli", reason_code="retry", recorded_at="2026-12-06T12:20:00Z", policy_epoch=2
        )

    superseded = supersede_lesson(
        reactivated,
        superseded_by="lesson-next",
        actor="user:cli",
        reason_code="replaced",
        recorded_at="2026-12-06T12:20:00Z",
        policy_epoch=2,
    ).lesson
    assert superseded.state in TERMINAL_LESSON_STATES
    with pytest.raises(BrainError):
        revoke_lesson(
            superseded, actor="user:cli", reason_code="late", recorded_at="2026-12-06T12:25:00Z", policy_epoch=2
        )

    # verify_and_queue_conflict_check refuses non-candidate
    with pytest.raises(BrainError):
        verify_and_queue_conflict_check(active)


def test_fail_closed_limits_and_malformed_values() -> None:
    with pytest.raises(BrainError):
        CommandObservation("pytest", True, digest_bytes(b"o"), "2026-12-06T10:00:00Z", digest_bytes(b"s"))
    with pytest.raises(BrainError):
        ApplicabilityCondition(topic="testing", tags=tuple(f"tag-{i}" for i in range(33)))
    with pytest.raises(BrainError):
        JevConflictVerdict(status="ok", conflicts=True, confidence=float("nan"))
    with pytest.raises(BrainError):
        JevConflictVerdict(status="ok", conflicts=True, confidence=1.5)
    with pytest.raises(BrainError):
        JevConflictVerdict(status="error", conflicts=None, confidence=float("nan"))
    with pytest.raises(BrainError):
        ApplicabilityCondition(topic="   ")


def test_approval_action_digest_integrity_and_oracle_store_binding() -> None:
    scope = ApplicabilityCondition(topic="approval_hardening", os_families=("windows",))
    base = _candidate_lesson(
        lesson_id="lesson-appr", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    confirm = LessonApprovalEvidence(
        approval_id="appr-ok", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="lesson-appr", lesson_revision=1, content_digest=base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    proof = normalize_evidence_submission(
        proof_id="p-appr", lesson_id="lesson-appr", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-appr", session_ref=None, source_snapshot_id="snap-a", claim_criterion="Pref",
        conclusion_scope=scope, approval=confirm,
    )
    with_proof = replace(base, proof_lineage=(proof,))
    policy = _policy()

    # Oracle binds policy.store_id even when expected_store_id is omitted
    ok_assessed = evaluate_lesson_lifecycle_oracle(with_proof, active_lessons=(), policy=policy)
    assert ok_assessed.proof_verification.verified is True
    assert ok_assessed.final_lesson.state is LessonState.ACTIVE

    wrong_store_confirm = replace(confirm, approval_id="appr-other", store_id="other-store")
    wrong_store_proof = normalize_evidence_submission(
        proof_id="p-appr-bad", lesson_id="lesson-appr", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-appr", session_ref=None, source_snapshot_id="snap-a", claim_criterion="Pref",
        conclusion_scope=scope, approval=wrong_store_confirm,
    )
    bad_assessed = evaluate_lesson_lifecycle_oracle(
        replace(base, proof_lineage=(wrong_store_proof,)), active_lessons=(), policy=policy
    )
    assert bad_assessed.proof_verification.verified is False
    assert bad_assessed.proof_verification.reason_code == "rejected_approval_store_mismatch"
    assert bad_assessed.serving_eligibility.eligible is False

    # Mutating l0_summary without updating content_digest fails closed across proof, approval, and serving
    tampered = replace(with_proof, l0_summary="Tampered text")
    assert verify_lesson_proof(tampered, (proof,)).reason_code == "rejected_lesson_digest_mismatch"
    assert (
        validate_approval_tuple(confirm, expected_actions=("lesson_confirm",), lesson=tampered)
        == "rejected_lesson_digest_mismatch"
    )
    assert evaluate_serving_eligibility(
        replace(ok_assessed.final_lesson, l0_summary="Tampered"), policy=policy
    ).reason_code == "ineligible_digest_mismatch"

    # revoke_lesson rejects action="approve" / "lesson_confirm", accepts "reject" / "policy_change"
    active = ok_assessed.final_lesson
    with pytest.raises(BrainError):
        revoke_lesson(
            active, actor="user:cli", reason_code="bad_action", recorded_at="2026-12-06T12:30:00Z",
            policy_epoch=1, approval=replace(confirm, action="approve"),
        )
    revoked = revoke_lesson(
        active, actor="user:cli", reason_code="owner_reject", recorded_at="2026-12-06T12:30:00Z",
        policy_epoch=1, approval=replace(confirm, action="reject"), expected_store_id="store-sp5-main",
        current_trust_generation=1,
    ).lesson
    assert revoked.state is LessonState.REVOKED

    # Self-supersession rejected
    with pytest.raises(BrainError):
        supersede_lesson(
            active, superseded_by=active.lesson_id, actor="user:cli",
            reason_code="self", recorded_at="2026-12-06T12:31:00Z", policy_epoch=1,
        )


def test_r1_f6_dormant_reactivation_rejects_technical_user_confirmed_quarantine_and_bad_digest() -> None:
    scope = ApplicabilityCondition(topic="dormant_policy", os_families=("windows",))
    policy = _policy()

    # 1. Technical lesson demoted to dormant cannot reactivate via user_confirmed (requires tool_observed).
    tech_p1 = _tool_proof(
        proof_id="p-tech-1", lesson_id="l-tech-dorm", task_id="t1", session_ref="sha256:" + ("1" * 64), scope=scope
    )
    tech_cand = _candidate_lesson(lesson_id="l-tech-dorm", scope=scope, proofs=(tech_p1,))
    tech_active = evaluate_lesson_lifecycle_oracle(tech_cand, active_lessons=(), policy=policy).final_lesson
    tech_dorm = demote_to_dormant(
        tech_active, actor="system:worker:measurement", reason_code="harm",
        recorded_at="2026-12-06T12:00:00Z", policy_epoch=1,
    ).lesson
    tech_uc_appr = LessonApprovalEvidence(
        approval_id="appr-dorm-tech", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="l-tech-dorm", lesson_revision=1, content_digest=tech_dorm.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    tech_uc_proof = normalize_evidence_submission(
        proof_id="p-dorm-uc", lesson_id="l-tech-dorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-uc", session_ref=None, source_snapshot_id="snap-u", claim_criterion="User agree",
        conclusion_scope=scope, approval=tech_uc_appr,
    )
    with pytest.raises(BrainError) as exc_tech_uc:
        reactivate_from_dormant(tech_dorm, tech_uc_proof, policy=policy)
    assert exc_tech_uc.value.code is ErrorCode.INVALID_INPUT

    # Positive twin for technical dormant: genuine new tool_observed proof succeeds.
    tech_p2 = _tool_proof(
        proof_id="p-tech-2", lesson_id="l-tech-dorm", task_id="t2", session_ref="sha256:" + ("2" * 64), scope=scope
    )
    requeued_tech = reactivate_from_dormant(tech_dorm, tech_p2, policy=policy).lesson
    assert requeued_tech.state is LessonState.PENDING_CONFLICT_CHECK

    # Quarantined or digest-tampered dormant lessons fail closed.
    with pytest.raises(BrainError):
        reactivate_from_dormant(replace(tech_dorm, quarantined=True), tech_p2, policy=policy)
    with pytest.raises(BrainError):
        reactivate_from_dormant(replace(tech_dorm, l0_summary="Tampered summary"), tech_p2, policy=policy)

    # 2. Positive twin for PREFERENCE dormant: new user_confirmed proof reactivates cleanly.
    pref_base = _candidate_lesson(
        lesson_id="l-pref-dorm", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    pref_appr1 = LessonApprovalEvidence(
        approval_id="appr-p1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="l-pref-dorm", lesson_revision=1, content_digest=pref_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pref_p1 = normalize_evidence_submission(
        proof_id="pp1", lesson_id="l-pref-dorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tp1", session_ref=None, source_snapshot_id="sp1", claim_criterion="Pref 1",
        conclusion_scope=scope, approval=pref_appr1,
    )
    pref_active = evaluate_lesson_lifecycle_oracle(
        replace(pref_base, proof_lineage=(pref_p1,)), active_lessons=(), policy=policy
    ).final_lesson
    pref_dorm = demote_to_dormant(
        pref_active, actor="user:cli", reason_code="stale", recorded_at="2026-12-06T12:10:00Z", policy_epoch=1,
    ).lesson
    pref_appr2 = replace(pref_appr1, approval_id="appr-p2")
    pref_p2 = normalize_evidence_submission(
        proof_id="pp2", lesson_id="l-pref-dorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tp2", session_ref=None, source_snapshot_id="sp2", claim_criterion="Pref 2",
        conclusion_scope=scope, approval=pref_appr2,
    )
    requeued_pref = reactivate_from_dormant(pref_dorm, pref_p2, policy=policy).lesson
    assert requeued_pref.state is LessonState.PENDING_CONFLICT_CHECK

    # Quarantined candidate also blocked at verify_and_queue_conflict_check.
    q_res, q_tr = verify_and_queue_conflict_check(replace(tech_cand, quarantined=True))
    assert q_tr is None and q_res.verified is False and q_res.reason_code == "ineligible_quarantined"


def test_r9_policy_none_fail_closed_and_foreign_user_confirmed_proofs() -> None:
    """Codex #6 & #7 twins: policy=None fails closed and foreign USER_CONFIRMED never falls back."""
    scope = ApplicabilityCondition(topic="pytest", languages=("python",))
    policy = _policy()

    # 1. Codex #6: evaluate_serving_eligibility, check_policy_admission, reactivate_from_dormant fail closed
    cand = _candidate_lesson(
        lesson_id="r9-life-1", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    appr = LessonApprovalEvidence(
        approval_id="ap-r9-1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r9-life-1", lesson_revision=1, content_digest=cand.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_p1 = normalize_evidence_submission(
        proof_id="p-r9-u1", lesson_id="r9-life-1", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-r9-1", session_ref=None, source_snapshot_id="s1", claim_criterion="Pref",
        conclusion_scope=scope, approval=appr,
    )
    active = evaluate_lesson_lifecycle_oracle(
        replace(cand, proof_lineage=(uc_p1,)), active_lessons=(), policy=policy
    ).final_lesson
    assert evaluate_serving_eligibility(active, policy=policy).eligible is True
    srv_none = evaluate_serving_eligibility(active, policy=None)
    assert srv_none.eligible is False and srv_none.reason_code == "ineligible_policy_unavailable"
    assert check_policy_admission(active, policy=None) == ("ineligible_policy_unavailable", False)

    dorm = demote_to_dormant(
        active, actor="user:cli", reason_code="stale", recorded_at="2026-12-06T21:00:00Z", policy_epoch=1
    ).lesson
    uc_p2 = replace(uc_p1, proof_id="p-r9-u2", task_id="t-r9-2", approval=replace(appr, approval_id="ap-r9-2"))
    with pytest.raises(BrainError) as exc_dorm_none:
        reactivate_from_dormant(dorm, uc_p2, policy=None)
    assert "ineligible_policy_unavailable" in str(exc_dorm_none.value)
    assert reactivate_from_dormant(dorm, uc_p2, policy=policy).lesson.state is LessonState.PENDING_CONFLICT_CHECK

    # 2. Codex #7: Unsuperseded foreign USER_CONFIRMED fails verify_lesson_proof & check_user_confirmed_admission
    tool_lesson = _candidate_lesson(
        lesson_id="r9-tool-1", claim_type=ClaimType.TECHNICAL, taxonomy_kind=ProofTaxonomyKind.BUGFIX, scope=scope
    )
    tp = _tool_proof(
        proof_id="tp-r9", lesson_id="r9-tool-1", task_id="tk-r9", session_ref="sha256:" + ("c" * 64), scope=scope
    )
    foreign_appr = replace(
        appr, lesson_id="other-lesson", content_digest=compute_lesson_content_digest("Other", "Other", scope)
    )
    foreign_uc = normalize_evidence_submission(
        proof_id="p-r9-foreign", lesson_id="other-lesson", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-r9-f", session_ref=None, source_snapshot_id="sf", claim_criterion="Foreign",
        conclusion_scope=scope, approval=foreign_appr,
    )
    ver_mix = verify_lesson_proof(replace(tool_lesson, proof_lineage=(tp, foreign_uc)), (tp, foreign_uc))
    assert ver_mix.verified is False and ver_mix.reason_code == "rejected_approval_subject_mismatch"
    assert verify_lesson_proof(tool_lesson, (tp,)).verified is True

    # Live direct confirmation + foreign USER_CONFIRMED also fails closed in verify_lesson_proof and admission
    assert (
        verify_lesson_proof(
            cand, (uc_p1, foreign_uc), expected_store_id="store-sp5-main", current_trust_generation=1
        ).reason_code
        == "rejected_approval_subject_mismatch"
    )
    bad_active = replace(active, proof_lineage=(uc_p1, foreign_uc))
    assert (
        check_user_confirmed_admission(bad_active, policy, None, validate_approval_tuple, validate_approval_tuple)
        == ("rejected_approval_subject_mismatch", False)
    )


def test_r10_inner_approval_subject_revision_epoch_and_peer_identity_key() -> None:
    """R10 twins: Codex F4 inner proof.approval mismatch, F5 revision_epoch binding, and F6 peer_identity_key."""
    scope = ApplicabilityCondition(topic="pytest", languages=("python",))
    policy = _policy(jev_enabled=True)

    # 1. Codex F4: valid direct proof + 2nd proof with matching outer (id, rev) and foreign inner proof.approval
    cand = _candidate_lesson(
        lesson_id="r10-f4", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    ok_appr = LessonApprovalEvidence(
        approval_id="ap-f4-ok", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r10-f4", lesson_revision=1, content_digest=cand.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    p_ok = normalize_evidence_submission(
        proof_id="p-f4-ok", lesson_id="r10-f4", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-f4-1", session_ref=None, source_snapshot_id="s1", claim_criterion="Pref ok",
        conclusion_scope=scope, approval=ok_appr,
    )
    other_dig = compute_lesson_content_digest("Other", "Other", scope)
    bad_inner_appr = LessonApprovalEvidence(
        approval_id="ap-f4-bad", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="other-lesson", lesson_revision=1, content_digest=other_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    p_bad_inner = normalize_evidence_submission(
        proof_id="p-f4-bad", lesson_id="r10-f4", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-f4-2", session_ref=None, source_snapshot_id="s2", claim_criterion="Pref spoof",
        conclusion_scope=scope, approval=bad_inner_appr,
    )
    ver_mix = verify_lesson_proof(
        cand, (p_ok, p_bad_inner), expected_store_id="store-sp5-main", current_trust_generation=1
    )
    assert ver_mix.verified is False and ver_mix.reason_code == "rejected_approval_subject_mismatch"
    active_f4 = evaluate_lesson_lifecycle_oracle(
        replace(cand, proof_lineage=(p_ok,)), active_lessons=(), policy=policy
    ).final_lesson
    tampered_f4 = replace(active_f4, proof_lineage=(p_ok, p_bad_inner))
    assert evaluate_serving_eligibility(tampered_f4, policy=policy).reason_code == "rejected_approval_subject_mismatch"
    assert evaluate_lesson_egress(tampered_f4, policy).reason_code == "rejected_approval_subject_mismatch"
    peer_base = _candidate_lesson(
        lesson_id="r10-f4-b", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    peer_appr = LessonApprovalEvidence(
        approval_id="ap-f4-b", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r10-f4-b", lesson_revision=1, content_digest=peer_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    peer_uc = normalize_evidence_submission(
        proof_id="p-f4-b", lesson_id="r10-f4-b", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="t-f4-b", session_ref=None, source_snapshot_id="sb", claim_criterion="Peer ok",
        conclusion_scope=scope, approval=peer_appr,
    )
    peer_act = evaluate_lesson_lifecycle_oracle(
        replace(peer_base, proof_lineage=(peer_uc,)), active_lessons=(), policy=policy
    ).final_lesson
    merge_appr = LessonApprovalEvidence(
        approval_id="ap-f4-m", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r10-f4-m", lesson_revision=1,
        content_digest=compute_lesson_content_digest("Merged", "Merged content", scope),
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError) as exc_mf4:
        merge_lessons(
            tampered_f4, peer_act, merged_lesson_id="r10-f4-m", merged_l0="Merged", merged_content="Merged content",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T22:30:00Z", policy_epoch=1,
            approval=merge_appr, policy=policy,
        )
    assert "rejected_approval_subject_mismatch" in str(exc_mf4.value)

    # 2. Codex F5: lesson_revision_epoch binding across verify, serving, resolve, reactivate, and merge
    ep_cand = replace(
        _candidate_lesson(
            lesson_id="r10-ep", claim_type=ClaimType.PREFERENCE,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
        ),
        revision_epoch=2,
    )
    ep_bad_appr = replace(ok_appr, approval_id="ap-ep-1", lesson_id="r10-ep", lesson_revision_epoch=1)
    ep_ok_appr = replace(ok_appr, approval_id="ap-ep-2", lesson_id="r10-ep", lesson_revision_epoch=2)
    ep_bad_p = replace(p_ok, proof_id="p-ep-bad", lesson_id="r10-ep", approval=ep_bad_appr)
    ep_ok_p = replace(p_ok, proof_id="p-ep-ok", lesson_id="r10-ep", approval=ep_ok_appr)
    assert verify_lesson_proof(
        ep_cand, (ep_bad_p,), expected_store_id="store-sp5-main", current_trust_generation=1
    ).reason_code == "rejected_approval_epoch_mismatch"
    assert verify_lesson_proof(
        ep_cand, (ep_ok_p,), expected_store_id="store-sp5-main", current_trust_generation=1
    ).verified is True
    ep_active = evaluate_lesson_lifecycle_oracle(
        replace(ep_cand, proof_lineage=(ep_ok_p,)), active_lessons=(), policy=policy
    ).final_lesson
    assert evaluate_serving_eligibility(
        replace(ep_active, proof_lineage=(ep_bad_p,)), policy=policy
    ).reason_code == "rejected_approval_epoch_mismatch"
    assert evaluate_serving_eligibility(ep_active, policy=policy).eligible is True
    ep_conf = replace(ep_active, state=LessonState.CONFLICTED, conflict_review_passed=False)
    with pytest.raises(BrainError) as exc_res_ep:
        resolve_conflicted_lesson(
            ep_conf, target_state=LessonState.ACTIVE,
            approval=replace(
                ok_appr, approval_id="ap-res-1", action="approve", lesson_id="r10-ep", lesson_revision_epoch=1
            ),
            policy_epoch=1, recorded_at="2026-12-06T22:30:00Z", policy=policy,
        )
    assert "rejected_approval_epoch_mismatch" in str(exc_res_ep.value)
    ep_susp = suspend_lesson(
        ep_active, actor="user:cli", reason_code="check", recorded_at="2026-12-06T22:30:00Z", policy_epoch=1
    ).lesson
    with pytest.raises(BrainError) as exc_react_ep:
        reactivate_from_suspended(
            ep_susp, active_lessons=(),
            approval=replace(
                ok_appr, approval_id="ap-re-1", action="approve", lesson_id="r10-ep", lesson_revision_epoch=1
            ),
            policy_epoch=1, recorded_at="2026-12-06T22:31:00Z", policy=policy,
        )
    assert "rejected_approval_epoch_mismatch" in str(exc_react_ep.value)
    assert reactivate_from_suspended(
        ep_susp, active_lessons=(),
        approval=replace(ok_appr, approval_id="ap-re-2", action="approve", lesson_id="r10-ep", lesson_revision_epoch=2),
        policy_epoch=1, recorded_at="2026-12-06T22:31:00Z", policy=policy,
    ).lesson.state is LessonState.ACTIVE
    m_ep_dig = compute_lesson_content_digest("Merged Ep", "Merged Ep content", scope)
    m_ep_appr = replace(merge_appr, lesson_id="r10-ep-m", content_digest=m_ep_dig, lesson_revision_epoch=3)
    m_res = merge_lessons(
        ep_active, peer_act, merged_lesson_id="r10-ep-m", merged_l0="Merged Ep", merged_content="Merged Ep content",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T22:32:00Z", policy_epoch=1,
        revision_epoch=3, approval=m_ep_appr, policy=policy,
    )
    assert (ep_active.lesson_id, ep_active.revision, 2) in m_res.merged_lesson.provenance.merged_from_epochs
    spoof_prov = replace(m_res.merged_lesson.provenance, merged_from_epochs=(("r10-ep", 1, 1), ("r10-f4-b", 1, 0)))
    spoof_anc_m = replace(m_res.merged_lesson, provenance=spoof_prov)
    assert evaluate_serving_eligibility(
        spoof_anc_m, policy=policy, merge_approval=m_ep_appr,
    ).reason_code == "rejected_approval_epoch_mismatch"

    # 3. Codex F6: peer_identity_key catches duplicate lesson_id variants becoming admissible mid-review
    tp_f6c = _tool_proof(
        proof_id="tp-f6c", lesson_id="r10-f6-cand", task_id="tf6c",
        session_ref="sha256:" + ("e" * 64), scope=scope,
    )
    f6_cand = _candidate_lesson(lesson_id="r10-f6-cand", scope=scope, proofs=(tp_f6c,))
    p_pending = verify_and_queue_conflict_check(f6_cand)[1]
    assert p_pending is not None
    tp_f61 = _tool_proof(
        proof_id="tp-f6-1", lesson_id="r10-f6-peer", task_id="tf61",
        session_ref="sha256:" + ("a" * 64), scope=scope,
    )
    peer_r1 = evaluate_lesson_lifecycle_oracle(
        _candidate_lesson(lesson_id="r10-f6-peer", scope=scope, proofs=(tp_f61,)),
        active_lessons=(), policy=policy,
    ).final_lesson
    peer_r2_dig = compute_lesson_content_digest("Peer rev2", "Peer rev2 body", scope)
    tp_f62 = replace(
        _tool_proof(
            proof_id="tp-f6-2", lesson_id=peer_r1.lesson_id, task_id="tf62",
            session_ref="sha256:" + ("f" * 64), scope=scope,
        ),
        lesson_revision=2,
    )
    peer_r2 = evaluate_lesson_lifecycle_oracle(
        replace(
            peer_r1, revision=2, state=LessonState.CANDIDATE, conflict_review_passed=False,
            l0_summary="Peer rev2", content="Peer rev2 body", content_digest=peer_r2_dig, proof_lineage=(tp_f62,),
        ),
        active_lessons=(), policy=policy,
    ).final_lesson
    assert peer_r2.state is LessonState.ACTIVE
    pol_r1_only = replace(policy, quarantined_digests=frozenset({peer_r2.content_digest}))
    calls_f6 = 0

    def _pol_provider() -> LessonEgressPolicy:
        return pol_r1_only if calls_f6 == 0 else policy

    class _MutatingChecker:
        def check_conflict(self, payload: Any) -> JevConflictVerdict:
            nonlocal calls_f6
            _ = payload
            calls_f6 += 1
            return JevConflictVerdict(status="ok", conflicts=False, invocation_id="inv-f6")

    cr_res, cr_tr = run_conflict_review(
        p_pending.lesson, (peer_r1, peer_r2), policy=pol_r1_only,
        conflict_checker=_MutatingChecker(), policy_provider=_pol_provider,
    )
    assert cr_tr is None and cr_res.reason_code == "rules_overlap_policy_peers_changed"
    # Positive twin: unchanged peer set clears and activates
    cr_ok, cr_ok_tr = run_conflict_review(
        p_pending.lesson, (peer_r1,), policy=policy,
        conflict_checker=_MutatingChecker(), policy_provider=lambda: policy,
    )
    assert cr_ok.passed is True and cr_ok_tr is not None and cr_ok_tr.lesson.state is LessonState.ACTIVE


def test_r11_lesson_lifecycle_and_conflict_hardening() -> None:
    scope = ApplicabilityCondition(topic="r11-topic", os_families=("windows",), languages=("python",))
    policy = _policy()

    # R11-3: reactivate_from_dormant validates the complete resulting proof lineage on PREFERENCE and TECHNICAL.
    pref_d_src = _candidate_lesson(
        lesson_id="r11-pdorm", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    ap_d1 = LessonApprovalEvidence(
        approval_id="ap-r11-d1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r11-pdorm", lesson_revision=1, lesson_revision_epoch=0,
        content_digest=pref_d_src.content_digest, channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_d1 = normalize_evidence_submission(
        proof_id="pr-d1", lesson_id="r11-pdorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="td1", session_ref=None, source_snapshot_id="sd1", claim_criterion="Agree 1",
        conclusion_scope=scope, approval=ap_d1,
    )
    pref_d_act = evaluate_lesson_lifecycle_oracle(
        replace(pref_d_src, proof_lineage=(uc_d1,)), active_lessons=(), policy=policy
    ).final_lesson
    pref_dorm = demote_to_dormant(
        pref_d_act, actor="user:cli", reason_code="stale", recorded_at="2026-12-06T22:50:00Z", policy_epoch=1
    ).lesson
    uc_d2_ok = normalize_evidence_submission(
        proof_id="pr-d2", lesson_id="r11-pdorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="td2", session_ref=None, source_snapshot_id="sd2", claim_criterion="Agree 2",
        conclusion_scope=scope, approval=replace(ap_d1, approval_id="ap-r11-d2"),
    )
    for bad_old_ap in (
        replace(ap_d1, content_digest=digest_bytes(b"corrupt-pref-dormant")),
        replace(ap_d1, lesson_revision_epoch=9),
    ):
        corrupt_pref = replace(pref_dorm, proof_lineage=(replace(uc_d1, approval=bad_old_ap),))
        with pytest.raises(BrainError) as exc_pref_dorm:
            reactivate_from_dormant(corrupt_pref, uc_d2_ok, policy=policy)
        assert exc_pref_dorm.value.code is ErrorCode.INVALID_INPUT
        assert "dormant reactivation lineage invalid" in str(exc_pref_dorm.value)
    # Stale trust_generation on existing proof in dormant lineage fails even with a fresh gen-2 new proof.
    pol_g2 = replace(policy, trust_generation=2)
    uc_d2_g2 = replace(uc_d2_ok, approval=replace(ap_d1, approval_id="ap-r11-d2-g2", trust_generation=2))
    with pytest.raises(BrainError) as exc_pref_tg:
        reactivate_from_dormant(pref_dorm, uc_d2_g2, policy=pol_g2)
    assert exc_pref_tg.value.code is ErrorCode.INVALID_INPUT
    assert "dormant reactivation lineage invalid" in str(exc_pref_tg.value)
    assert (
        reactivate_from_dormant(pref_dorm, uc_d2_ok, policy=policy).lesson.state is LessonState.PENDING_CONFLICT_CHECK
    )

    # Technical BUGFIX dormant with valid existing TOOL_OBSERVED + stale/corrupt USER_CONFIRMED fails closed too.
    tp1 = _tool_proof(
        proof_id="r11-tp1", lesson_id="r11-dorm", task_id="t1", session_ref="sha256:" + ("1" * 64), scope=scope
    )
    dorm_src = _candidate_lesson(lesson_id="r11-dorm", scope=scope, proofs=(tp1,))
    ap_t1 = replace(ap_d1, approval_id="ap-r11-t1", lesson_id="r11-dorm", content_digest=dorm_src.content_digest)
    uc_t1 = normalize_evidence_submission(
        proof_id="pr-t1-uc", lesson_id="r11-dorm", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tt1-uc", session_ref=None, source_snapshot_id="st1", claim_criterion="Agree tech",
        conclusion_scope=scope, approval=ap_t1,
    )
    dorm_act = evaluate_lesson_lifecycle_oracle(
        replace(dorm_src, proof_lineage=(tp1, uc_t1)), active_lessons=(), policy=policy
    ).final_lesson
    dormant = demote_to_dormant(
        dorm_act, actor="user:cli", reason_code="stale", recorded_at="2026-12-06T22:50:00Z", policy_epoch=1
    ).lesson
    tp2 = _tool_proof(
        proof_id="r11-tp2", lesson_id="r11-dorm", task_id="t2", session_ref="sha256:" + ("2" * 64), scope=scope
    )
    with pytest.raises(BrainError) as exc_dorm:
        reactivate_from_dormant(dormant, tp2, policy=pol_g2)
    assert exc_dorm.value.code is ErrorCode.INVALID_INPUT
    assert "dormant reactivation lineage invalid" in str(exc_dorm.value)
    clean_dorm = demote_to_dormant(
        evaluate_lesson_lifecycle_oracle(dorm_src, active_lessons=(), policy=policy).final_lesson,
        actor="user:cli", reason_code="stale", recorded_at="2026-12-06T22:50:00Z", policy_epoch=1,
    ).lesson
    assert reactivate_from_dormant(clean_dorm, tp2, policy=pol_g2).lesson.state is LessonState.PENDING_CONFLICT_CHECK

    # R11-4 serialization/digest proof: proof_digest changes with lesson_revision_epoch and record_to_dict preserves it.
    uc_ep0 = uc_d1
    uc_ep1 = replace(uc_d1, approval=replace(ap_d1, lesson_revision_epoch=1))
    assert uc_ep0.proof_digest() != uc_ep1.proof_digest()
    uc_dict = record_to_dict(uc_ep1)
    uc_ap_dict = uc_dict["approval"]
    assert isinstance(uc_ap_dict, dict) and uc_ap_dict["lesson_revision_epoch"] == 1
    prov_ep = LessonProvenance(
        origin_lesson_ids=("p1",), merged_from=(("p1", 1, dorm_src.content_digest),), merged_from_epochs=(("p1", 1, 2),)
    )
    assert record_to_dict(prov_ep)["merged_from_epochs"] == [["p1", 1, 2]]

    # R11-4: validate_approval_subject requires expected_lesson_revision_epoch; partial merged_from_epochs rejected.
    val_dig = compute_lesson_content_digest("R11 val", "R11 body", scope)
    val_appr = LessonApprovalEvidence(
        approval_id="ap-r11-val", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r11-val", lesson_revision=1, lesson_revision_epoch=0,
        content_digest=val_dig, channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    assert validate_approval_subject(
        val_appr, expected_actions=("lesson_confirm", "approve"), expected_owner_id="owner-dan",
        expected_lesson_id="r11-val", expected_lesson_revision=1, expected_content_digest=val_dig,
        expected_store_id="store-sp5-main", expected_lesson_revision_epoch=None,
    ) == "rejected_missing_lesson_revision_epoch"
    assert validate_approval_subject(
        val_appr, expected_actions=("lesson_confirm", "approve"), expected_owner_id="owner-dan",
        expected_lesson_id="r11-val", expected_lesson_revision=1, expected_content_digest=val_dig,
        expected_store_id="store-sp5-main", current_trust_generation=1, expected_lesson_revision_epoch=0,
    ) is None
    with pytest.raises(BrainError) as exc_part:
        LessonProvenance(
            origin_lesson_ids=("p1", "p2"),
            merged_from=(("p1", 1, val_dig), ("p2", 1, val_dig)),
            merged_from_epochs=(("p1", 1, 0),),
        )
    assert exc_part.value.code is ErrorCode.INVALID_INPUT

    # R11-8a: direct UC multi-proof rejects mismatched digest on the 2nd proof even when the 1st proof matches.
    pref_c = _candidate_lesson(
        lesson_id="r11-uc2", claim_type=ClaimType.PREFERENCE,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, scope=scope,
    )
    ap_ok1 = LessonApprovalEvidence(
        approval_id="ap-r11-u1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r11-uc2", lesson_revision=1, lesson_revision_epoch=0,
        content_digest=pref_c.content_digest, channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_p1 = normalize_evidence_submission(
        proof_id="pr-u1", lesson_id="r11-uc2", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tu1", session_ref=None, source_snapshot_id="s1", claim_criterion="Agree",
        conclusion_scope=scope, approval=ap_ok1,
    )
    bad_uc_dig = digest_bytes(b"wrong-uc-digest")
    uc_p2_bad = replace(
        uc_p1, proof_id="pr-u2",
        approval=replace(ap_ok1, approval_id="ap-r11-u2", content_digest=bad_uc_dig),
    )
    ver_u2 = verify_lesson_proof(
        replace(pref_c, proof_lineage=(uc_p1, uc_p2_bad)),
        (uc_p1, uc_p2_bad),
        expected_store_id="store-sp5-main",
        current_trust_generation=1,
    )
    assert ver_u2.verified is False and ver_u2.reason_code == "rejected_approval_digest_mismatch"

    # R11-8b: run_conflict_review catches cur_pol mid-loop mutation, final_pol mutation, and epoch-only peer swap.
    tp_rc = _tool_proof(
        proof_id="r11-rc", lesson_id="r11-cand", task_id="trc", session_ref="sha256:" + ("3" * 64), scope=scope
    )
    cand_p = verify_and_queue_conflict_check(_candidate_lesson(lesson_id="r11-cand", scope=scope, proofs=(tp_rc,)))[1]
    assert cand_p is not None
    tp_p1 = _tool_proof(
        proof_id="r11-p1", lesson_id="r11-peer-1", task_id="tp1", session_ref="sha256:" + ("4" * 64), scope=scope
    )
    tp_p2 = _tool_proof(
        proof_id="r11-p2", lesson_id="r11-peer-2", task_id="tp2", session_ref="sha256:" + ("5" * 64), scope=scope
    )
    peer1 = evaluate_lesson_lifecycle_oracle(
        _candidate_lesson(lesson_id="r11-peer-1", scope=scope, proofs=(tp_p1,)), active_lessons=(), policy=policy
    ).final_lesson
    peer2 = evaluate_lesson_lifecycle_oracle(
        _candidate_lesson(lesson_id="r11-peer-2", scope=scope, proofs=(tp_p2,)), active_lessons=(), policy=policy
    ).final_lesson

    pol_jev = _policy(jev_enabled=True)
    cur_box = [pol_jev]

    class _StepMutChecker:
        def __init__(self, mut_on_call: int, mutated: LessonEgressPolicy, box: list[LessonEgressPolicy]) -> None:
            self._calls = 0
            self._mut_on_call = mut_on_call
            self._mutated = mutated
            self._box = box

        def check_conflict(self, payload: Any) -> JevConflictVerdict:
            _ = payload
            self._calls += 1
            if self._calls == self._mut_on_call:
                self._box[0] = self._mutated
            return JevConflictVerdict(status="ok", conflicts=False, invocation_id=f"inv-{self._calls}")

    mid_res, mid_tr = run_conflict_review(
        cand_p.lesson, (peer1, peer2), policy=pol_jev,
        conflict_checker=_StepMutChecker(1, replace(pol_jev, trust_generation=2), cur_box),
        policy_provider=lambda: cur_box[0],
    )
    assert mid_tr is None and mid_res.jev_invocations == 1
    assert mid_res.reason_code == "rules_overlap_trust_context_changed"

    fin_box = [pol_jev]
    fin_res, fin_tr = run_conflict_review(
        cand_p.lesson, (peer1,), policy=pol_jev,
        conflict_checker=_StepMutChecker(1, replace(pol_jev, trust_generation=2), fin_box),
        policy_provider=lambda: fin_box[0],
    )
    assert fin_tr is None and fin_res.jev_invocations == 1
    assert fin_res.reason_code == "rules_overlap_trust_context_changed"

    # True revision_epoch-only peer swap (identical lesson_id, revision, content_digest; differs only in revision_epoch)
    sw_e1_tp = _tool_proof(
        proof_id="r11-sw1", lesson_id="r11-swap", task_id="ts1", session_ref="sha256:" + ("6" * 64), scope=scope
    )
    sw_e1 = replace(
        evaluate_lesson_lifecycle_oracle(
            _candidate_lesson(lesson_id="r11-swap", scope=scope, proofs=(sw_e1_tp,)), active_lessons=(), policy=policy
        ).final_lesson,
        revision_epoch=1,
    )
    sw_e2 = replace(sw_e1, revision_epoch=2)
    assert peer_identity_key(sw_e1) != peer_identity_key(sw_e2)
    live_peers = [sw_e1]

    class _AppendPeerChecker:
        def check_conflict(self, payload: Any) -> JevConflictVerdict:
            _ = payload
            live_peers.append(sw_e2)
            return JevConflictVerdict(status="ok", conflicts=False, invocation_id="inv-sw-ep")

    sw_res, sw_tr = run_conflict_review(
        cand_p.lesson, live_peers, policy=pol_jev,
        conflict_checker=_AppendPeerChecker(), policy_provider=lambda: pol_jev,
    )
    assert sw_tr is None and sw_res.reason_code == "rules_overlap_policy_peers_changed"

