"""SP5-C pure domain tests: Conflict Review pairs, lesson merge lineage, and egress revocation.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.2-8.5, §9, §14.2, §19, §20)
- docs/superpowers/plans/2026-12-06-sp5-parallel-work.md (Section C)
- docs/design/sp5-c-lesson-lifecycle-oracle.md
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import LineageRef, ObjectRef, RepoPolicy
from superbrain.domain.lessons import (
    MERGE_RULE_PROPOSED_STATUS,
    ConflictReviewMode,
    ConflictReviewOutcome,
    conditions_overlap,
    evaluate_lesson_egress,
    evaluate_lesson_lifecycle_oracle,
    evaluate_serving_eligibility,
    intersect_conditions,
    merge_lessons,
    normalize_evidence_submission,
    reactivate_from_suspended,
    resolve_conflicted_lesson,
    run_conflict_review,
    send_egress_lesson_batch,
)
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    ClaimType,
    CommandObservation,
    IngestionChannel,
    InterveningChange,
    JevConflictPayload,
    JevConflictVerdict,
    LessonApprovalEvidence,
    LessonEgressPolicy,
    LessonKind,
    LessonProofRecord,
    LessonProvenance,
    LessonRecord,
    LessonState,
    OutboundEgressBatch,
    ProofTaxonomyKind,
)

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "docs" / "notes" / "sp5-fixtures" / "lesson_lifecycle_cases_v1.json"
)


def _load_fixture() -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return raw


@dataclass
class FakeConflictChecker:
    """Test double implementing ``ConflictCheckerPort`` with call recording and configurable verdicts."""

    verdicts: list[JevConflictVerdict] = field(default_factory=list)
    raise_error: BrainError | None = None
    received_payloads: list[JevConflictPayload] = field(default_factory=list)

    def check_conflict(self, payload: JevConflictPayload) -> JevConflictVerdict:
        self.received_payloads.append(payload)
        if self.raise_error is not None:
            raise self.raise_error
        if self.verdicts:
            return self.verdicts.pop(0)
        return JevConflictVerdict(status="ok", conflicts=False, confidence=0.95, invocation_id="inv-default")


@dataclass
class FakeEgressReceiver:
    """Injected fake receiver implementing ``EgressReceiverPort`` to inspect exact outbound batches."""

    sent_batches: list[OutboundEgressBatch] = field(default_factory=list)
    sent_json_strings: list[str] = field(default_factory=list)

    def send_batch(self, batch: OutboundEgressBatch) -> None:
        self.sent_batches.append(batch)
        self.sent_json_strings.append(canonical_json(batch.to_dict()).decode("utf-8"))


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
    policy_epoch: int = 1,
    jev_enabled: bool = False,
    repo_egress: dict[str, bool] | None = None,
    quarantined_digests: frozenset[str] = frozenset(),
    tombstoned_holders: frozenset[tuple[str, str]] = frozenset(),
) -> LessonEgressPolicy:
    repos = repo_egress or {"repo-alpha": True, "repo-beta": True, "repo-gamma": True}
    return LessonEgressPolicy(
        store_id="store-sp5-main",
        owner_id=owner_id,
        policy_epoch=policy_epoch,
        jev_enabled=jev_enabled,
        repo_policies={
            rid: RepoPolicy(repo_id=rid, owner_id=owner_id, provider_egress_enabled=en) for rid, en in repos.items()
        },
        quarantined_digests=quarantined_digests,
        tombstoned_holders=tombstoned_holders,
    )


def _tool_proof(
    *,
    proof_id: str,
    lesson_id: str,
    task_id: str,
    session_ref: str,
    scope: ApplicabilityCondition,
    command: str = "uv run --locked pytest -q",
) -> LessonProofRecord:
    snap_a = digest_bytes(f"before-{proof_id}".encode())
    snap_b = digest_bytes(f"after-{proof_id}".encode())
    return normalize_evidence_submission(
        proof_id=proof_id,
        lesson_id=lesson_id,
        lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX,
        channel=IngestionChannel.CAPTURE_ADAPTER,
        native_host_receipt_verified=True,
        task_id=task_id,
        session_ref=session_ref,
        source_snapshot_id=f"snap-{proof_id}",
        claim_criterion="Verified deterministic rule",
        conclusion_scope=scope,
        red_run=CommandObservation(command, 1, digest_bytes(b"red"), "2026-12-06T10:00:00Z", snap_a),
        intervening_change=InterveningChange(digest_bytes(b"diff"), "2026-12-06T10:01:00Z", snap_a, snap_b),
        green_run=CommandObservation(command, 0, digest_bytes(b"green"), "2026-12-06T10:02:00Z", snap_b),
    )


def _make_lesson(
    *,
    lesson_id: str,
    repo_id: str,
    l0: str,
    scope: ApplicabilityCondition,
    proofs: tuple[LessonProofRecord, ...],
    state: LessonState = LessonState.PENDING_CONFLICT_CHECK,
    conflict_review_passed: bool = False,
    unknown_source: bool = False,
) -> LessonRecord:
    content = f"Detailed guidance: {l0}"
    digest = digest_bytes(canonical_json({"applicability": scope.to_dict(), "content": content, "l0_summary": l0}))
    return LessonRecord(
        lesson_id=lesson_id,
        revision=1,
        revision_epoch=0,
        owner_id="owner-dan",
        repo_id=repo_id,
        kind=LessonKind.EXPERIENCE,
        claim_type=ClaimType.TECHNICAL,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX,
        l0_summary=l0,
        content=content,
        content_digest=digest,
        applicability=scope,
        state=state,
        source=proofs[0].source if proofs else normalize_evidence_submission(
            proof_id=f"p-fallback-{lesson_id}",
            lesson_id=lesson_id,
            lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.BUGFIX,
            channel=IngestionChannel.SUBMIT_EPISODE,
            task_id="t-fb",
            session_ref="sha256:" + ("f" * 64),
            source_snapshot_id="s-fb",
            claim_criterion="fallback",
            conclusion_scope=scope,
        ).source,
        lineage=_lineage("owner-dan", repo_id),
        unknown_source=unknown_source,
        proof_lineage=proofs,
        provenance=LessonProvenance(origin_lesson_ids=(lesson_id,)),
        conflict_review_passed=conflict_review_passed,
        measured_effective=True,
    )


def test_conflict_cases_from_fixture_same_vs_disjoint_and_jev_off_fallback() -> None:
    fixture = _load_fixture()
    for case in fixture["conflict_cases"]:
        existing_cond = _cond(case["existing_condition"])
        candidate_cond = _cond(case["candidate_condition"])

        existing_proof = _tool_proof(
            proof_id=f"p-ex-{case['case_id']}",
            lesson_id="lesson-existing",
            task_id="t-ex",
            session_ref="sha256:" + ("1" * 64),
            scope=existing_cond,
        )
        existing_active = _make_lesson(
            lesson_id="lesson-existing",
            repo_id="repo-alpha",
            l0="Use file lock with exclusive writer lease",
            scope=existing_cond,
            proofs=(existing_proof,),
            state=LessonState.ACTIVE,
            conflict_review_passed=True,
        )
        candidate_proof = _tool_proof(
            proof_id=f"p-cand-{case['case_id']}",
            lesson_id="lesson-candidate",
            task_id="t-cand",
            session_ref="sha256:" + ("2" * 64),
            scope=candidate_cond,
        )
        candidate = _make_lesson(
            lesson_id="lesson-candidate",
            repo_id="repo-beta",
            l0="Skip file lock and rely on retry loop",
            scope=candidate_cond,
            proofs=(candidate_proof,),
            state=LessonState.PENDING_CONFLICT_CHECK,
        )

        policy = _policy(jev_enabled=case["jev_enabled"])
        checker = FakeConflictChecker(
            verdicts=[
                JevConflictVerdict(
                    status="ok",
                    conflicts=case.get("jev_verdict_conflicts", False),
                    confidence=0.92,
                    invocation_id="inv-conflict-1",
                )
            ]
        )
        assessment = evaluate_lesson_lifecycle_oracle(
            candidate,
            active_lessons=(existing_active,),
            policy=policy,
            conflict_checker=checker if case["jev_enabled"] else None,
        )
        exp = case["expected"]

        assert assessment.final_lesson.state.value == exp["candidate_final_state"]
        assert assessment.conflict_review.outcome.value == exp["conflict_review_outcome"]
        assert assessment.conflict_review.passed is exp["conflict_review_passed"]
        assert assessment.conflict_review.jev_invocations == exp["jev_invocations"]
        assert assessment.serving_eligibility.eligible is exp["candidate_serving_eligible"]

        # Existing active lesson MUST remain active and serving-eligible in every case!
        assert existing_active.state.value == exp["existing_final_state"]
        assert evaluate_serving_eligibility(existing_active, policy=policy).eligible is exp["existing_serving_eligible"]

        # When Jev was invoked, check allowlist payload never leaks internal refs/lineage (Lens #8)
        if exp["jev_invocations"] > 0:
            payload_json = canonical_json(checker.received_payloads[0].to_dict()).decode("utf-8")
            forbidden_tokens = (
                "lesson-existing", "lesson-candidate", "repo-alpha", "repo-beta", "owner-dan", "t-cand", "t-ex"
            )
            for forbidden in forbidden_tokens:
                assert forbidden not in payload_json


def test_case_normalization_and_jev_error_egress_fallback_cannot_bypass() -> None:
    cond_a = ApplicabilityCondition(topic="SQLite_WAL", os_families=("Windows",), languages=("Python",))
    cond_b = ApplicabilityCondition(topic=" sqlite_wal ", os_families=(" windows ",), languages=(" python ",))
    assert conditions_overlap(cond_a, cond_b) is True
    assert intersect_conditions(cond_a, cond_b) == cond_a

    p_a = _tool_proof(proof_id="pa", lesson_id="l-a", task_id="ta", session_ref="sha256:" + ("a" * 64), scope=cond_a)
    p_b = _tool_proof(proof_id="pb", lesson_id="l-b", task_id="tb", session_ref="sha256:" + ("b" * 64), scope=cond_b)
    active_a = _make_lesson(
        lesson_id="l-a",
        repo_id="repo-alpha",
        l0="Keep WAL sync FULL",
        scope=cond_a,
        proofs=(p_a,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    cand_b = _make_lesson(lesson_id="l-b", repo_id="repo-beta", l0="Turn WAL sync OFF", scope=cond_b, proofs=(p_b,))

    # Egress denied on existing active lesson blocks Jev even when jev_enabled=True -> stays pending_conflict_check
    egress_denied_policy = _policy(jev_enabled=True, repo_egress={"repo-alpha": False, "repo-beta": True})
    checker = FakeConflictChecker()
    rev_denied, tr_denied = run_conflict_review(
        cand_b, (active_a,), policy=egress_denied_policy, conflict_checker=checker
    )
    assert tr_denied is None
    assert rev_denied.outcome is ConflictReviewOutcome.PENDING_RULES_OVERLAP
    assert rev_denied.mode is ConflictReviewMode.RULES_OVERLAP_HELD
    assert rev_denied.jev_invocations == 0
    assert checker.received_payloads == []

    # Jev error or timeout/invalid falls back fail-closed to pending_conflict_check
    ok_policy = _policy(jev_enabled=True)
    err_checker = FakeConflictChecker(raise_error=BrainError(ErrorCode.DEADLINE_EXCEEDED, "timeout"))
    rev_err, tr_err = run_conflict_review(cand_b, (active_a,), policy=ok_policy, conflict_checker=err_checker)
    assert tr_err is None
    assert rev_err.resulting_state is LessonState.PENDING_CONFLICT_CHECK
    assert rev_err.reason_code == "jev_error_fallback_pending"

    bad_verdict_checker = FakeConflictChecker(verdicts=[JevConflictVerdict(status="timeout")])
    rev_bad, tr_bad = run_conflict_review(cand_b, (active_a,), policy=ok_policy, conflict_checker=bad_verdict_checker)
    assert tr_bad is None
    assert rev_bad.resulting_state is LessonState.PENDING_CONFLICT_CHECK
    assert rev_bad.reason_code == "jev_invalid_fallback_pending"


def test_conflicted_resolution_and_suspended_reactivation() -> None:
    cond = ApplicabilityCondition(topic="git_worktree", os_families=("windows",))
    p1 = _tool_proof(proof_id="p1", lesson_id="l-old", task_id="t1", session_ref="sha256:" + ("1" * 64), scope=cond)
    p2 = _tool_proof(proof_id="p2", lesson_id="l-new", task_id="t2", session_ref="sha256:" + ("2" * 64), scope=cond)
    old_active = _make_lesson(
        lesson_id="l-old",
        repo_id="repo-alpha",
        l0="Always run worktree prune",
        scope=cond,
        proofs=(p1,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    new_cand = _make_lesson(
        lesson_id="l-new",
        repo_id="repo-beta",
        l0="Never prune worktrees mid-run",
        scope=cond,
        proofs=(p2,),
    )

    policy = _policy(jev_enabled=True)
    checker = FakeConflictChecker(verdicts=[JevConflictVerdict(status="ok", conflicts=True, invocation_id="inv-1")])
    _, conflicted_tr = run_conflict_review(new_cand, (old_active,), policy=policy, conflict_checker=checker)
    assert conflicted_tr is not None
    conflicted = conflicted_tr.lesson
    assert conflicted.state is LessonState.CONFLICTED

    # Owner resolves conflict by narrowing applicability -> active
    narrowed = ApplicabilityCondition(topic="git_worktree", os_families=("linux",))
    approval = LessonApprovalEvidence(
        approval_id="appr-resolve", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="l-new", lesson_revision=1, content_digest=conflicted.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    resolved = resolve_conflicted_lesson(
        conflicted, target_state=LessonState.ACTIVE, approval=approval,
        policy_epoch=1, recorded_at="2026-12-06T12:00:00Z", narrowed_applicability=narrowed,
    ).lesson
    assert resolved.state is LessonState.ACTIVE
    assert resolved.applicability == narrowed

    # Suspended reactivation routes back to pending_conflict_check if overlapping active lesson now exists
    susp = replace(old_active, state=LessonState.SUSPENDED)
    susp_appr = LessonApprovalEvidence(
        approval_id="appr-react", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="l-old", lesson_revision=1, content_digest=susp.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    overlapping_other = replace(resolved, applicability=cond)
    requeued = reactivate_from_suspended(
        susp,
        active_lessons=(overlapping_other,),
        approval=susp_appr,
        policy_epoch=1,
        recorded_at="2026-12-06T12:05:00Z",
    ).lesson
    assert requeued.state is LessonState.PENDING_CONFLICT_CHECK
    direct = reactivate_from_suspended(
        susp,
        active_lessons=(resolved,),
        approval=susp_appr,
        policy_epoch=1,
        recorded_at="2026-12-06T12:05:00Z",
    ).lesson
    assert direct.state is LessonState.ACTIVE


def test_merge_lineage_proof_dedupe_and_egress_revocation_with_positive_twin() -> None:
    fixture = _load_fixture()
    case = fixture["merge_and_egress_case"]
    src = case["sources"]
    l_cfg = case["lessons"]

    cond_merge = ApplicabilityCondition(topic="cas_atomic_rename", os_families=("windows",))
    cond_twin = ApplicabilityCondition(topic="sqlite_wal_checkpoint", os_families=("windows",))

    # Shared proof between A and B + distinct proof in A (raw=3 proofs, deduped=2)
    shared_proof_a = _tool_proof(
        proof_id="proof-shared",
        lesson_id=l_cfg["lesson_a_id"],
        task_id="task-shared",
        session_ref="sha256:" + ("a" * 64),
        scope=cond_merge,
    )
    shared_proof_b_copy = replace(shared_proof_a, proof_id="proof-shared-copy")
    distinct_proof_a = _tool_proof(
        proof_id="proof-a-only",
        lesson_id=l_cfg["lesson_a_id"],
        task_id="task-extra-a",
        session_ref="sha256:" + ("b" * 64),
        scope=cond_merge,
    )
    twin_proof = _tool_proof(
        proof_id="proof-twin-c",
        lesson_id=l_cfg["positive_twin_id"],
        task_id="task-twin-c",
        session_ref="sha256:" + ("c" * 64),
        scope=cond_twin,
    )

    lesson_a = _make_lesson(
        lesson_id=l_cfg["lesson_a_id"],
        repo_id=src["repo_1"],
        l0="Atomic rename A",
        scope=cond_merge,
        proofs=(shared_proof_a, distinct_proof_a),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    lesson_b = _make_lesson(
        lesson_id=l_cfg["lesson_b_id"], repo_id=src["repo_2"], l0="Atomic rename B",
        scope=cond_merge, proofs=(shared_proof_b_copy,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    positive_twin = _make_lesson(
        lesson_id=l_cfg["positive_twin_id"], repo_id=src["positive_twin_repo"], l0=l_cfg["positive_twin_l0"],
        scope=cond_twin, proofs=(twin_proof,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )

    merged_res = merge_lessons(
        lesson_a,
        lesson_b,
        merged_lesson_id=l_cfg["merged_lesson_id"],
        merged_l0=l_cfg["merged_l0"],
        merged_content="Use MoveFileExW with MOVEFILE_WRITE_THROUGH after flushing target file.",
        merged_applicability=cond_merge,
        actor="user:cli",
        merged_at="2026-12-06T12:30:00Z",
        policy_epoch=1,
    )
    assert merged_res.superseded_parents[0].lesson.state is LessonState.SUPERSEDED
    assert merged_res.superseded_parents[1].lesson.state is LessonState.SUPERSEDED
    assert merged_res.deduped_proof_count == case["shared_proof_dedup"]["expected_deduped_proof_count"]
    assert merged_res.independent_proof_count == case["shared_proof_dedup"]["expected_independent_proof_count"]

    merged = merged_res.merged_lesson
    assert merged.provenance.merge_rule_status == MERGE_RULE_PROPOSED_STATUS
    assert merged.provenance.origin_lesson_ids == tuple(sorted([l_cfg["lesson_a_id"], l_cfg["lesson_b_id"]]))
    assert {ref.repo_id for ref in merged.lineage} == {src["repo_1"], src["repo_2"]}
    assert merged.state is LessonState.PENDING_CONFLICT_CHECK

    # Activate merged lesson via Conflict Review against unaffected positive twin
    policy_before = _policy(
        policy_epoch=case["before_revocation"]["policy_epoch"],
        jev_enabled=True,
        repo_egress=case["before_revocation"]["repo_egress"],
    )
    _, activated_tr = run_conflict_review(merged, (positive_twin,), policy=policy_before)
    assert activated_tr is not None
    active_merged = activated_tr.lesson
    assert active_merged.state is LessonState.ACTIVE

    receiver = FakeEgressReceiver()
    dispatch_before = send_egress_lesson_batch((active_merged, positive_twin), policy=policy_before, receiver=receiver)
    assert dispatch_before.sent is True
    assert set(dispatch_before.included_lesson_ids) == {l_cfg["merged_lesson_id"], l_cfg["positive_twin_id"]}
    actual_before_l0s = [item.l0_text for item in receiver.sent_batches[0].items]
    assert actual_before_l0s == case["before_revocation"]["expected_outbound_l0s"]

    # Revoke provider_egress ONLY on repo-beta (one merged source) -> merged lesson excluded, twin included!
    after_cfg = case["after_revocation_on_repo_beta"]
    policy_after = _policy(
        policy_epoch=after_cfg["policy_epoch"], jev_enabled=True, repo_egress=after_cfg["repo_egress"]
    )
    egress_merged_after = evaluate_lesson_egress(active_merged, policy_after)
    assert egress_merged_after.eligible is False
    assert egress_merged_after.reason_code == "egress_denied_provider_egress_disabled"
    assert egress_merged_after.blocked_repo_ids == (src["repo_2"],)

    # Local serving still works even though provider_egress was revoked (Lens #11 / §9 separation!)
    assert evaluate_serving_eligibility(active_merged, policy=policy_after).eligible is True

    dispatch_after = send_egress_lesson_batch((active_merged, positive_twin), policy=policy_after, receiver=receiver)
    assert dispatch_after.sent is True
    assert dispatch_after.included_lesson_ids == tuple(after_cfg["expected_included_lesson_ids"])
    assert dispatch_after.local_only_lesson_ids == tuple(after_cfg["expected_local_only_lesson_ids"])
    assert dispatch_after.excluded_reasons[l_cfg["merged_lesson_id"]] == "egress_denied_provider_egress_disabled"

    assert len(receiver.sent_batches) == 2
    latest_batch = receiver.sent_batches[-1]
    latest_json = receiver.sent_json_strings[-1]
    assert [item.l0_text for item in latest_batch.items] == after_cfg["expected_outbound_l0s"]
    for excluded_l0 in after_cfg["expected_excluded_l0s"]:
        assert excluded_l0 not in latest_json
    for forbidden in after_cfg["forbidden_outbound_tokens"]:
        assert forbidden not in latest_json


def test_merge_same_independence_key_never_double_counts_and_egress_fail_closed() -> None:
    cond = ApplicabilityCondition(topic="dedupe_check", os_families=("windows",))
    p_a = _tool_proof(
        proof_id="pid-1", lesson_id="la", task_id="same-task", session_ref="sha256:" + ("7" * 64), scope=cond
    )
    p_b = _tool_proof(
        proof_id="pid-2", lesson_id="lb", task_id="same-task", session_ref="sha256:" + ("7" * 64), scope=cond
    )
    la = _make_lesson(
        lesson_id="la",
        repo_id="repo-alpha",
        l0="Rule A",
        scope=cond,
        proofs=(p_a,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    lb = _make_lesson(
        lesson_id="lb",
        repo_id="repo-beta",
        l0="Rule B",
        scope=cond,
        proofs=(p_b,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )

    merged = merge_lessons(
        la, lb, merged_lesson_id="lm", merged_l0="Combined safe rule", merged_content="Combined",
        merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:40:00Z", policy_epoch=1,
    )
    # Different proof_ids sharing (task_id, session_ref, source) -> independent_proof_count == 1!
    assert merged.independent_proof_count == 1

    # Conflicting proof_id with differing semantic digest raises INVALID_INPUT
    bad_p_b = replace(p_b, proof_id="pid-1", source_snapshot_id="snap-different")
    lb_conflict = replace(lb, proof_lineage=(bad_p_b,))
    with pytest.raises(BrainError) as exc_dup:
        merge_lessons(
            la, lb_conflict, merged_lesson_id="lm2", merged_l0="Combined", merged_content="Combined",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:40:00Z", policy_epoch=1,
        )
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT

    # Jev default OFF -> 0 calls to FakeEgressReceiver
    receiver = FakeEgressReceiver()
    twin_proof = _tool_proof(
        proof_id="pt", lesson_id="ltwin", task_id="tt", session_ref="sha256:" + ("8" * 64), scope=cond
    )
    active_twin = _make_lesson(
        lesson_id="ltwin",
        repo_id="repo-gamma",
        l0="Safe independent guidance",
        scope=cond,
        proofs=(twin_proof,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    off_res = send_egress_lesson_batch((active_twin,), policy=_policy(jev_enabled=False), receiver=receiver)
    assert off_res.sent is False
    assert receiver.sent_batches == []

    # Unknown source, empty lineage, missing repo policy, quarantined, or L0 leaking internal ID -> excluded (0 sends)
    unk = replace(
        active_twin,
        lesson_id="lunk",
        unknown_source=True,
        provenance=LessonProvenance(origin_lesson_ids=("lunk",)),
    )
    empty_lin = replace(
        active_twin,
        lesson_id="lemp",
        lineage=frozenset(),
        provenance=LessonProvenance(origin_lesson_ids=("lemp",)),
    )
    missing_repo = replace(
        active_twin,
        lesson_id="lmis",
        lineage=_lineage("owner-dan", "repo-unknown"),
        provenance=LessonProvenance(origin_lesson_ids=("lmis",)),
    )
    leaking_l0 = replace(
        active_twin,
        lesson_id="lleak",
        l0_summary="Lesson for repo-gamma",
        provenance=LessonProvenance(origin_lesson_ids=("lleak",)),
    )

    jev_on_policy = _policy(jev_enabled=True)
    for bad_lesson, exp_reason in (
        (unk, "egress_denied_unknown_source"),
        (empty_lin, "egress_denied_empty_lineage"),
        (missing_repo, "egress_denied_missing_repo_policy"),
        (leaking_l0, "outbound_privacy_or_ref_leak"),
    ):
        res_bad = send_egress_lesson_batch((bad_lesson,), policy=jev_on_policy, receiver=receiver)
        assert res_bad.sent is False
        assert res_bad.excluded_reasons[bad_lesson.lesson_id] == exp_reason
    assert receiver.sent_batches == []

    # Duplicate lesson_id, invalid request_kind, quarantined activation, or claim_type merge mismatch fail closed
    with pytest.raises(BrainError):
        send_egress_lesson_batch((active_twin, active_twin), policy=jev_on_policy, receiver=receiver)
    with pytest.raises(BrainError):
        send_egress_lesson_batch((), policy=jev_on_policy, receiver=receiver, request_kind="unknown_kind")
    pref_lb = replace(lb, claim_type=ClaimType.PREFERENCE)
    with pytest.raises(BrainError):
        merge_lessons(
            la, pref_lb, merged_lesson_id="lm-mix", merged_l0="Mixed", merged_content="Mixed",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:45:00Z", policy_epoch=1,
        )
