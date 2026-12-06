"""SP5-C pure domain tests: Conflict Review pairs, lesson merge lineage, and egress revocation.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.2-8.5, §9, §14.2, §19, §20)
- docs/superpowers/plans/2026-12-06-sp5-parallel-work.md (Section C)
- docs/design/sp5-c-lesson-lifecycle-oracle.md
"""

from __future__ import annotations

import json
from collections.abc import Callable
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
    reactivate_from_dormant,
    reactivate_from_suspended,
    resolve_conflicted_lesson,
    run_conflict_review,
    send_egress_lesson_batch,
    verify_lesson_proof,
)
from superbrain.ports.lessons import (
    ApplicabilityCondition,
    ClaimType,
    CommandObservation,
    EvidenceSource,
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
    SourceVerification,
    compute_lesson_content_digest,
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
    cond_old = ApplicabilityCondition(topic="git_worktree", os_families=("windows",), languages=("python",))
    cond_new = ApplicabilityCondition(topic="git_worktree", os_families=("windows",))
    p1 = _tool_proof(proof_id="p1", lesson_id="l-old", task_id="t1", session_ref="sha256:" + ("1" * 64), scope=cond_old)
    p2 = _tool_proof(proof_id="p2", lesson_id="l-new", task_id="t2", session_ref="sha256:" + ("2" * 64), scope=cond_new)
    old_active = _make_lesson(
        lesson_id="l-old",
        repo_id="repo-alpha",
        l0="Always run worktree prune",
        scope=cond_old,
        proofs=(p1,),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    new_cand = _make_lesson(
        lesson_id="l-new",
        repo_id="repo-beta",
        l0="Never prune worktrees mid-run",
        scope=cond_new,
        proofs=(p2,),
    )

    policy = _policy(jev_enabled=True)
    checker = FakeConflictChecker(verdicts=[JevConflictVerdict(status="ok", conflicts=True, invocation_id="inv-1")])
    _, conflicted_tr = run_conflict_review(new_cand, (old_active,), policy=policy, conflict_checker=checker)
    assert conflicted_tr is not None
    conflicted = conflicted_tr.lesson
    assert conflicted.state is LessonState.CONFLICTED

    # Narrowing within original scope + signing narrowed digest succeeds; stale/widened/wrong-action fail closed
    narrowed = ApplicabilityCondition(topic="git_worktree", os_families=("windows",), languages=("rust",))
    narrowed_digest = compute_lesson_content_digest(conflicted.l0_summary, conflicted.content, narrowed)
    stale_approval = LessonApprovalEvidence(
        approval_id="appr-stale", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="l-new", lesson_revision=1, content_digest=conflicted.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError):
        resolve_conflicted_lesson(
            conflicted, target_state=LessonState.ACTIVE, approval=stale_approval,
            policy_epoch=1, recorded_at="2026-12-06T12:00:00Z", narrowed_applicability=narrowed, policy=policy,
        )

    approval = replace(stale_approval, approval_id="appr-resolve", content_digest=narrowed_digest)
    for bad_narrow in (
        ApplicabilityCondition(topic="*"),
        ApplicabilityCondition(topic="git_worktree", os_families=("linux",)),
    ):
        bad_dig = compute_lesson_content_digest(conflicted.l0_summary, conflicted.content, bad_narrow)
        with pytest.raises(BrainError):
            resolve_conflicted_lesson(
                conflicted, target_state=LessonState.ACTIVE,
                approval=replace(approval, content_digest=bad_dig),
                policy_epoch=1, recorded_at="2026-12-06T12:00:00Z",
                narrowed_applicability=bad_narrow, policy=policy,
            )

    for bad_action in ("reject", "lesson_confirm"):
        with pytest.raises(BrainError):
            resolve_conflicted_lesson(
                conflicted, target_state=LessonState.ACTIVE,
                approval=replace(approval, action=bad_action),
                policy_epoch=1, recorded_at="2026-12-06T12:00:00Z",
                narrowed_applicability=narrowed, policy=policy,
            )

    resolved = resolve_conflicted_lesson(
        conflicted, target_state=LessonState.ACTIVE, approval=approval,
        policy_epoch=1, recorded_at="2026-12-06T12:00:00Z",
        narrowed_applicability=narrowed, policy=policy,
    ).lesson
    assert resolved.state is LessonState.ACTIVE
    assert resolved.applicability == narrowed

    # Suspended reactivation rejects wrong actions/quarantine, and routes back to pending on overlap
    susp = replace(old_active, state=LessonState.SUSPENDED)
    susp_appr = LessonApprovalEvidence(
        approval_id="appr-react", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="l-old", lesson_revision=1, content_digest=susp.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    for bad_action in ("reject", "lesson_confirm"):
        with pytest.raises(BrainError):
            reactivate_from_suspended(
                susp, active_lessons=(), approval=replace(susp_appr, action=bad_action),
                policy_epoch=1, recorded_at="2026-12-06T12:05:00Z", policy=policy,
            )
    overlapping_other = replace(
        resolved,
        applicability=cond_old,
        content_digest=compute_lesson_content_digest(resolved.l0_summary, resolved.content, cond_old),
    )
    requeued = reactivate_from_suspended(
        susp, active_lessons=(overlapping_other,), approval=susp_appr,
        policy_epoch=1, recorded_at="2026-12-06T12:05:00Z", policy=policy,
    ).lesson
    assert requeued.state is LessonState.PENDING_CONFLICT_CHECK
    direct = reactivate_from_suspended(
        susp, active_lessons=(resolved,), approval=susp_appr,
        policy_epoch=1, recorded_at="2026-12-06T12:05:00Z", policy=policy,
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
        policy=_policy(),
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
        merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:40:00Z",
        policy_epoch=1, policy=_policy(),
    )
    # Different proof_ids sharing (task_id, session_ref, source) -> independent_proof_count == 1!
    assert merged.independent_proof_count == 1

    # Conflicting proof_id with differing semantic digest raises INVALID_INPUT
    bad_p_b = replace(p_b, proof_id="pid-1", source_snapshot_id="snap-different")
    lb_conflict = replace(lb, proof_lineage=(bad_p_b,))
    with pytest.raises(BrainError) as exc_dup:
        merge_lessons(
            la, lb_conflict, merged_lesson_id="lm2", merged_l0="Combined", merged_content="Combined",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:40:00Z",
            policy_epoch=1, policy=_policy(),
        )
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT and "conflicting proof_id" in str(exc_dup.value)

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
    leak_text = "Lesson for Repo-Gamma"
    leaking_l0 = replace(
        active_twin,
        lesson_id="lleak",
        l0_summary=leak_text,
        content_digest=compute_lesson_content_digest(leak_text, active_twin.content, cond),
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

    # Duplicate lesson_id, invalid request_kind, merge approval/self-id violations fail closed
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
    with pytest.raises(BrainError):
        merge_lessons(
            la, lb, merged_lesson_id=la.lesson_id, merged_l0="Self", merged_content="Self",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:45:00Z", policy_epoch=1,
        )
    merge_dig = compute_lesson_content_digest("Approved", "Combined", cond)
    merge_appr = LessonApprovalEvidence(
        approval_id="appr-m", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="reject", lesson_id="lm-appr", lesson_revision=1, content_digest=merge_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError):
        merge_lessons(
            la, lb, merged_lesson_id="lm-appr", merged_l0="Approved", merged_content="Combined",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:45:00Z",
            policy_epoch=1, approval=merge_appr,
        )
    with pytest.raises(BrainError):
        merge_lessons(
            la, lb, merged_lesson_id="lm-appr", merged_l0="Approved", merged_content="Combined",
            merged_applicability=cond, actor="user:cli", merged_at="2026-12-06T12:45:00Z",
            policy_epoch=1, approval=replace(merge_appr, action="approve", lesson_revision=2),
        )


def test_conflict_review_policy_guards_and_outbound_applicability_leak_blocking() -> None:
    clean_scope = ApplicabilityCondition(topic="safe_ops", os_families=("windows",))
    ex_proof = _tool_proof(
        proof_id="p-ex", lesson_id="l-ex", task_id="t-ex", session_ref="sha256:" + ("1" * 64), scope=clean_scope
    )
    cand_proof = _tool_proof(
        proof_id="p-cnd", lesson_id="l-cnd", task_id="t-cnd", session_ref="sha256:" + ("2" * 64), scope=clean_scope
    )
    cand = _make_lesson(lesson_id="l-cnd", repo_id="repo-beta", l0="Safe rule", scope=clean_scope, proofs=(cand_proof,))
    base_pol = _policy(jev_enabled=True)

    # Disjoint candidate blocked by policy quarantine, tombstone, owner mismatch, or tampered digest
    q_pol = _policy(jev_enabled=True, quarantined_digests=frozenset({cand.content_digest}))
    t_pol = _policy(jev_enabled=True, tombstoned_holders=frozenset({("lesson", cand.lesson_id)}))
    o_pol = _policy(owner_id="other-owner", jev_enabled=True)
    for bad_pol, exp_code in (
        (q_pol, "ineligible_policy_quarantined"),
        (t_pol, "ineligible_tombstoned"),
        (o_pol, "ineligible_owner_mismatch"),
    ):
        res_blk, tr_blk = run_conflict_review(cand, (), policy=bad_pol)
        assert tr_blk is None
        assert res_blk.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED
        assert res_blk.reason_code == exp_code

    assert run_conflict_review(replace(cand, l0_summary="Edited"), (), policy=base_pol)[0].reason_code == (
        "ineligible_digest_mismatch"
    )
    # Positive twin: identical clean disjoint candidate activates
    ok_res, ok_tr = run_conflict_review(cand, (), policy=base_pol)
    assert ok_tr is not None and ok_tr.lesson.state is LessonState.ACTIVE and ok_res.passed is True

    # Applicability fields or mixed-case internal tokens/<private> block BOTH Jev conflict review and batch egress
    active_ex = _make_lesson(
        lesson_id="l-ex", repo_id="repo-alpha", l0="Existing guidance", scope=clean_scope,
        proofs=(ex_proof,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    checker = FakeConflictChecker()
    receiver = FakeEgressReceiver()
    for bad_scope in (
        ApplicabilityCondition(topic="safe_ops", os_families=("windows",), tags=("repo-beta",)),
        ApplicabilityCondition(topic="<PRIVATE>", os_families=("windows",)),
        ApplicabilityCondition(topic="safe_ops", os_families=("windows",), languages=("sha256:abc",)),
    ):
        p_leak = _tool_proof(
            proof_id="p-lk", lesson_id="l-lk", task_id="t-lk", session_ref="sha256:" + ("3" * 64), scope=bad_scope
        )
        cand_leak = _make_lesson(
            lesson_id="l-lk", repo_id="repo-beta", l0="Clean text", scope=bad_scope, proofs=(p_leak,)
        )
        # Overlap check against broad active lesson catches applicability leak before Jev call
        broad_ex = replace(
            active_ex,
            applicability=ApplicabilityCondition(topic="*"),
            content_digest=compute_lesson_content_digest(
                active_ex.l0_summary, active_ex.content, ApplicabilityCondition(topic="*")
            ),
        )
        rev_lk, tr_lk = run_conflict_review(cand_leak, (broad_ex,), policy=base_pol, conflict_checker=checker)
        assert tr_lk is None and rev_lk.reason_code == "rules_overlap_egress_sanitization_blocked"

        active_leak = replace(cand_leak, state=LessonState.ACTIVE, conflict_review_passed=True)
        batch_res = send_egress_lesson_batch((active_leak, active_ex), policy=base_pol, receiver=receiver)
        assert batch_res.excluded_reasons["l-lk"] == "outbound_privacy_or_ref_leak"
        assert batch_res.included_lesson_ids == ("l-ex",)
    assert checker.received_payloads == []


def test_r1_f1_active_peer_policy_admission_blocks_tombstoned_quarantined_and_corrupt_peers() -> None:
    scope = ApplicabilityCondition(topic="peer_admission", os_families=("windows",))
    ex_proof = _tool_proof(
        proof_id="p-peer", lesson_id="l-peer", task_id="t-peer", session_ref="sha256:" + ("1" * 64), scope=scope
    )
    cand_proof = _tool_proof(
        proof_id="p-cand", lesson_id="l-cand", task_id="t-cand", session_ref="sha256:" + ("2" * 64), scope=scope
    )
    cand = _make_lesson(
        lesson_id="l-cand", repo_id="repo-alpha", l0="Candidate rule", scope=scope, proofs=(cand_proof,)
    )
    peer = _make_lesson(
        lesson_id="l-peer", repo_id="repo-alpha", l0="Peer secret leak text", scope=scope,
        proofs=(ex_proof,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    checker = FakeConflictChecker()

    # Policy-quarantined digest, tombstoned holder, wrong-owner, or digest-tampered active peers are excluded
    # from overlap scanning & never sent outbound to Jev.
    for bad_peer, pol in (
        (peer, _policy(jev_enabled=True, quarantined_digests=frozenset({peer.content_digest}))),
        (peer, _policy(jev_enabled=True, tombstoned_holders=frozenset({("lesson", peer.lesson_id)}))),
        (replace(peer, l0_summary="Tampered peer"), _policy(jev_enabled=True)),
        (replace(peer, owner_id="other-owner"), _policy(jev_enabled=True)),
    ):
        res, tr = run_conflict_review(cand, (bad_peer,), policy=pol, conflict_checker=checker)
        assert res.passed is True and res.mode is ConflictReviewMode.RULES_NO_OVERLAP
        assert tr is not None and tr.lesson.state is LessonState.ACTIVE
    assert checker.received_payloads == []

    # Suspended reactivation also ignores quarantined/tombstoned active peers and reactivates directly.
    suspended = replace(cand, state=LessonState.SUSPENDED, conflict_review_passed=True)
    susp_appr = LessonApprovalEvidence(
        approval_id="appr-susp-peer", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="l-cand", lesson_revision=1, content_digest=suspended.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    for bad_peer, pol in (
        (replace(peer, quarantined=True), _policy()),
        (peer, _policy(tombstoned_holders=frozenset({("lesson", peer.lesson_id)}))),
    ):
        react = reactivate_from_suspended(
            suspended, active_lessons=(bad_peer,), approval=susp_appr, policy_epoch=1,
            recorded_at="2026-12-06T12:50:00Z", policy=pol,
        )
        assert react.lesson.state is LessonState.ACTIVE

    # Positive twin: clean active overlapping peer DOES trigger Jev Conflict Review & holds suspended reactivation.
    res_pos, tr_pos = run_conflict_review(cand, (peer,), policy=_policy(jev_enabled=True), conflict_checker=checker)
    assert tr_pos is not None and res_pos.jev_invocations == 1
    assert len(checker.received_payloads) == 1
    react_held = reactivate_from_suspended(
        suspended, active_lessons=(peer,), approval=susp_appr, policy_epoch=1,
        recorded_at="2026-12-06T12:50:00Z", policy=_policy(),
    )
    assert react_held.lesson.state is LessonState.PENDING_CONFLICT_CHECK


def test_r1_f2_merge_validates_before_superseding_preserves_user_confirmed_and_blocks_unverified_tool() -> None:
    scope = ApplicabilityCondition(topic="merge_hardening", os_families=("windows",))
    pol = _policy()

    def _pref_lesson(lid: str, appr_id: str, l0: str) -> LessonRecord:
        base = replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=l0, scope=scope, proofs=()),
            claim_type=ClaimType.PREFERENCE,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
        )
        appr = LessonApprovalEvidence(
            approval_id=appr_id, store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
            action="lesson_confirm", lesson_id=lid, lesson_revision=1, content_digest=base.content_digest,
            channel="passkey_uv", assurance="human_verified", actor="user:cli",
        )
        proof = normalize_evidence_submission(
            proof_id=f"p-{lid}", lesson_id=lid, lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
            task_id=f"t-{lid}", session_ref=None, source_snapshot_id="snap-1", claim_criterion="Pref",
            conclusion_scope=scope, approval=appr,
        )
        return replace(
            base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
            proof_lineage=(proof,), conflict_review_passed=True,
        )

    pa = _pref_lesson("pref-a", "appr-pa", "Prefer dark logs")
    pb = _pref_lesson("pref-b", "appr-pb", "Prefer structured JSON")
    merged_dig = compute_lesson_content_digest("Prefer dark structured JSON", "Combined preference", scope)
    merge_appr = LessonApprovalEvidence(
        approval_id="appr-merge-pref", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="pref-merged", lesson_revision=1, content_digest=merged_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )

    # Without merge approval binding merged content, USER_CONFIRMED merge fails closed without superseding parents.
    with pytest.raises(BrainError) as exc_no_appr:
        merge_lessons(
            pa, pb, merged_lesson_id="pref-merged", merged_l0="Prefer dark structured JSON",
            merged_content="Combined preference", merged_applicability=scope, actor="user:cli",
            merged_at="2026-12-06T12:55:00Z", policy_epoch=1, policy=pol, current_trust_generation=1,
        )
    assert exc_no_appr.value.code is ErrorCode.INVALID_INPUT

    # Positive twin: with valid merge approval, parent-bound USER_CONFIRMED lineage verifies merged child cleanly.
    ok_merge = merge_lessons(
        pa, pb, merged_lesson_id="pref-merged", merged_l0="Prefer dark structured JSON",
        merged_content="Combined preference", merged_applicability=scope, actor="user:cli",
        merged_at="2026-12-06T12:55:00Z", policy_epoch=1, approval=merge_appr,
        policy=pol, current_trust_generation=1,
    )
    assert ok_merge.merged_lesson.state is LessonState.PENDING_CONFLICT_CHECK
    assert ok_merge.merged_lesson.source is EvidenceSource.USER_CONFIRMED
    assert ok_merge.merged_lesson.measured_effective is False
    assert ok_merge.independent_proof_count == 2

    # Unverified TOOL_OBSERVED proof never stamps merged child as EvidenceSource.TOOL_OBSERVED.
    unverified_p = replace(
        _tool_proof(
            proof_id="p-unv", lesson_id="cand-a", task_id="tu1", session_ref="sha256:" + ("9" * 64), scope=scope,
        ),
        source_verification=SourceVerification.UNVERIFIED,
    )
    ca = _make_lesson(lesson_id="cand-a", repo_id="repo-alpha", l0="Cand A", scope=scope, proofs=(unverified_p,))
    ca = replace(ca, state=LessonState.ACTIVE, conflict_review_passed=True)
    cb = _make_lesson(lesson_id="cand-b", repo_id="repo-beta", l0="Cand B", scope=scope, proofs=())
    cb = replace(cb, state=LessonState.ACTIVE, conflict_review_passed=True)
    unv_merge = merge_lessons(
        ca, cb, merged_lesson_id="cand-merged", merged_l0="Unverified merged", merged_content="Combined",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T12:56:00Z", policy_epoch=1, policy=pol,
    )
    assert unv_merge.merged_lesson.state is LessonState.CANDIDATE
    assert unv_merge.merged_lesson.source is EvidenceSource.AGENT_REPORTED
    assert unv_merge.merged_lesson.measured_effective is False

    # Tampered parent digest or stale trust_generation fails closed before superseding.
    with pytest.raises(BrainError):
        merge_lessons(
            replace(pa, l0_summary="Tampered"), pb, merged_lesson_id="pref-bad",
            merged_l0="Prefer dark structured JSON", merged_content="Combined preference",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T12:56:00Z",
            policy_epoch=1, approval=merge_appr, policy=pol, current_trust_generation=1,
        )
    with pytest.raises(BrainError):
        merge_lessons(
            pa, pb, merged_lesson_id="pref-merged", merged_l0="Prefer dark structured JSON",
            merged_content="Combined preference", merged_applicability=scope, actor="user:cli",
            merged_at="2026-12-06T12:56:00Z", policy_epoch=1, approval=merge_appr,
            policy=pol, current_trust_generation=99,
        )

    # Proposed WORLD taxonomy merge respects allow_proposed_taxonomy=False (stays CANDIDATE) vs True.
    w_p1 = replace(
        _tool_proof(
            proof_id="pw1", lesson_id="w-a", task_id="tw1", session_ref="sha256:" + ("a" * 64), scope=scope
        ),
        taxonomy_kind=ProofTaxonomyKind.WORLD,
        observation_summary="Observed env fact 1",
    )
    w_p2 = replace(
        _tool_proof(
            proof_id="pw2", lesson_id="w-b", task_id="tw2", session_ref="sha256:" + ("b" * 64), scope=scope
        ),
        taxonomy_kind=ProofTaxonomyKind.WORLD,
        observation_summary="Observed env fact 2",
    )
    wa = replace(
        _make_lesson(lesson_id="w-a", repo_id="repo-alpha", l0="World A", scope=scope, proofs=(w_p1,)),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD,
        state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    wb = replace(
        _make_lesson(lesson_id="w-b", repo_id="repo-beta", l0="World B", scope=scope, proofs=(w_p2,)),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD,
        state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    w_default = merge_lessons(
        wa, wb, merged_lesson_id="w-m1", merged_l0="World merged", merged_content="World",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T12:57:00Z", policy_epoch=1, policy=pol,
    )
    assert w_default.merged_lesson.state is LessonState.CANDIDATE
    w_approved = merge_lessons(
        wa, wb, merged_lesson_id="w-m2", merged_l0="World merged", merged_content="World",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T12:57:00Z",
        policy_epoch=1, policy=pol, allow_proposed_taxonomy=True,
    )
    assert w_approved.merged_lesson.state is LessonState.PENDING_CONFLICT_CHECK
    assert w_approved.merged_lesson.source is EvidenceSource.TOOL_OBSERVED


def test_r2_f2_multi_hop_merge_preserves_origins_and_ancestor_user_confirmations() -> None:
    scope = ApplicabilityCondition(topic="multihop_merge", os_families=("windows",))
    pol = _policy()

    def _active_tool(lid: str, pid: str, tid: str, hex_ch: str, l0: str) -> LessonRecord:
        pr = _tool_proof(proof_id=pid, lesson_id=lid, task_id=tid, session_ref="sha256:" + (hex_ch * 64), scope=scope)
        ls = _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=l0, scope=scope, proofs=(pr,))
        return replace(ls, state=LessonState.ACTIVE, conflict_review_passed=True)

    a = _active_tool("leaf-a", "pa", "ta", "1", "Leaf A")
    b = _active_tool("leaf-b", "pb", "tb", "2", "Leaf B")
    c = _active_tool("leaf-c", "pc", "tc", "3", "Leaf C")
    d = _active_tool("leaf-d", "pd", "td", "4", "Leaf D")

    m1_res = merge_lessons(
        a, b, merged_lesson_id="hop-m1", merged_l0="M1", merged_content="A+B",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:00:00Z", policy_epoch=1, policy=pol,
    )
    _, m1_act_tr = run_conflict_review(m1_res.merged_lesson, (), policy=pol)
    assert m1_act_tr is not None
    m1 = m1_act_tr.lesson

    # Multi-hop merge(merge(A, B), C) must succeed and retain all direct + ancestor origins.
    m12 = merge_lessons(
        m1, c, merged_lesson_id="hop-m12", merged_l0="M12", merged_content="M1+C",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:01:00Z", policy_epoch=1, policy=pol,
    )
    assert m12.merged_lesson.state is LessonState.PENDING_CONFLICT_CHECK
    assert m12.merged_lesson.source is EvidenceSource.TOOL_OBSERVED
    assert m12.independent_proof_count == 3
    assert m12.merged_lesson.provenance.origin_lesson_ids == ("hop-m1", "leaf-a", "leaf-b", "leaf-c")

    # Diamond/tree merge(merge(A, B), merge(C, D)) must preserve all 6 origins and 4 proofs.
    m2_res = merge_lessons(
        c, d, merged_lesson_id="hop-m2", merged_l0="M2", merged_content="C+D",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:00:30Z", policy_epoch=1, policy=pol,
    )
    _, m2_act_tr = run_conflict_review(m2_res.merged_lesson, (), policy=pol)
    assert m2_act_tr is not None
    m2 = m2_act_tr.lesson
    m1234 = merge_lessons(
        m1, m2, merged_lesson_id="hop-m1234", merged_l0="M1234", merged_content="M1+M2",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:02:00Z", policy_epoch=1, policy=pol,
    )
    assert m1234.merged_lesson.provenance.origin_lesson_ids == (
        "hop-m1", "hop-m2", "leaf-a", "leaf-b", "leaf-c", "leaf-d",
    )
    assert m1234.independent_proof_count == 4

    # Reusing an ancestor lesson_id as merged_lesson_id fails closed against provenance cycles.
    with pytest.raises(BrainError) as exc_cyc:
        merge_lessons(
            m1, c, merged_lesson_id="leaf-a", merged_l0="Cycle", merged_content="Cycle",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:02:30Z", policy_epoch=1, policy=pol,
        )
    assert exc_cyc.value.code is ErrorCode.INVALID_INPUT

    # USER_CONFIRMED multi-hop lineage & ancestor approval validation
    def _pref_leaf(lid: str, appr_id: str, l0: str) -> LessonRecord:
        base = replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=l0, scope=scope, proofs=()),
            claim_type=ClaimType.PREFERENCE,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
        )
        appr = LessonApprovalEvidence(
            approval_id=appr_id, store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
            action="lesson_confirm", lesson_id=lid, lesson_revision=1, content_digest=base.content_digest,
            channel="passkey_uv", assurance="human_verified", actor="user:cli",
        )
        proof = normalize_evidence_submission(
            proof_id=f"pr-{lid}", lesson_id=lid, lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
            task_id=f"tk-{lid}", session_ref=None, source_snapshot_id="snap-1", claim_criterion="Pref",
            conclusion_scope=scope, approval=appr,
        )
        return replace(
            base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
            proof_lineage=(proof,), conflict_review_passed=True,
        )

    pa = _pref_leaf("p-a", "ap-a", "Pref A")
    pb = _pref_leaf("p-b", "ap-b", "Pref B")
    pc = _pref_leaf("p-c", "ap-c", "Pref C")
    unconfirmed_cand = replace(
        _make_lesson(lesson_id="p-cand", repo_id="repo-alpha", l0="Cand", scope=scope, proofs=()),
        claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )

    pm1_dig = compute_lesson_content_digest("Pref M1", "Pref A+B", scope)
    pm1_appr = LessonApprovalEvidence(
        approval_id="ap-pm1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="pm1", lesson_revision=1, content_digest=pm1_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pm1_res = merge_lessons(
        pa, pb, merged_lesson_id="pm1", merged_l0="Pref M1", merged_content="Pref A+B",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:03:00Z",
        policy_epoch=1, approval=pm1_appr, policy=pol, current_trust_generation=1,
    )
    _, pm1_act = run_conflict_review(pm1_res.merged_lesson, (), policy=pol, merge_approval=pm1_appr)
    assert pm1_act is not None
    pm1 = pm1_act.lesson

    pm2_only_dig = compute_lesson_content_digest("Pref M2 Only", "PM1+Cand", scope)
    pm2_only_appr = LessonApprovalEvidence(
        approval_id="ap-pm2-only", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="pm2-only", lesson_revision=1, content_digest=pm2_only_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    # Missing merge approval fails closed on multi-hop USER_CONFIRMED merge.
    with pytest.raises(BrainError) as exc_missing_appr:
        merge_lessons(
            pm1, unconfirmed_cand, merged_lesson_id="pm2-only", merged_l0="Pref M2 Only", merged_content="PM1+Cand",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:04:00Z",
            policy_epoch=1, policy=pol, current_trust_generation=1,
        )
    assert exc_missing_appr.value.code is ErrorCode.INVALID_INPUT

    # Stale ancestor trust_generation fails closed instead of accepting stale USER_CONFIRMED lineage.
    stale_merge_appr = replace(pm2_only_appr, trust_generation=2)
    with pytest.raises(BrainError) as exc_stale_anc:
        merge_lessons(
            pm1, unconfirmed_cand, merged_lesson_id="pm2-only", merged_l0="Pref M2 Only", merged_content="PM1+Cand",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:04:00Z",
            policy_epoch=1, approval=stale_merge_appr, policy=pol, current_trust_generation=2,
        )
    assert exc_stale_anc.value.code is ErrorCode.INVALID_INPUT

    # Tampered ancestor digest in merged_from fails closed against ancestor approval mismatch.
    tampered_prov = replace(
        pm1.provenance,
        merged_from=tuple((pid, rev, "sha256:" + ("0" * 64)) for pid, rev, _ in pm1.provenance.merged_from),
    )
    tampered_pm1 = replace(pm1, provenance=tampered_prov)
    with pytest.raises(BrainError):
        merge_lessons(
            tampered_pm1, unconfirmed_cand, merged_lesson_id="pm2-only", merged_l0="Pref M2 Only",
            merged_content="PM1+Cand", merged_applicability=scope, actor="user:cli",
            merged_at="2026-12-06T13:04:00Z", policy_epoch=1, approval=pm2_only_appr, policy=pol,
            current_trust_generation=1,
        )

    # Positive twin 1: ancestor USER_CONFIRMED proofs preserve USER_CONFIRMED even when merged with unconfirmed child.
    pos_only = merge_lessons(
        pm1, unconfirmed_cand, merged_lesson_id="pm2-only", merged_l0="Pref M2 Only", merged_content="PM1+Cand",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:04:00Z",
        policy_epoch=1, approval=pm2_only_appr, policy=pol, current_trust_generation=1,
    )
    assert pos_only.merged_lesson.state is LessonState.PENDING_CONFLICT_CHECK
    assert pos_only.merged_lesson.source is EvidenceSource.USER_CONFIRMED
    assert pos_only.merged_lesson.measured_effective is False
    assert pos_only.independent_proof_count == 2
    assert pos_only.merged_lesson.provenance.origin_lesson_ids == ("p-a", "p-b", "p-cand", "pm1")

    # Positive twin 2: multi-hop merge(pm1, pc) preserves all 3 independent USER_CONFIRMED proofs.
    pm2_pc_dig = compute_lesson_content_digest("Pref M2 All", "PM1+PC", scope)
    pm2_pc_appr = LessonApprovalEvidence(
        approval_id="ap-pm2-pc", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="pm2-pc", lesson_revision=1, content_digest=pm2_pc_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pos_pc = merge_lessons(
        pm1, pc, merged_lesson_id="pm2-pc", merged_l0="Pref M2 All", merged_content="PM1+PC",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T13:05:00Z",
        policy_epoch=1, approval=pm2_pc_appr, policy=pol, current_trust_generation=1,
    )
    assert pos_pc.merged_lesson.state is LessonState.PENDING_CONFLICT_CHECK
    assert pos_pc.merged_lesson.source is EvidenceSource.USER_CONFIRMED
    assert pos_pc.independent_proof_count == 3
    assert pos_pc.merged_lesson.provenance.origin_lesson_ids == ("p-a", "p-b", "p-c", "pm1")


def test_r3_lifecycle_reassessment_per_branch_authority_and_diamond_merge() -> None:
    scope = ApplicabilityCondition(topic="r3_merge_reassess", os_families=("windows",))
    pol = _policy()

    def _pref_leaf(lid: str, appr_id: str, trust_gen: int = 1) -> LessonRecord:
        base = replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=f"Pref {lid}", scope=scope, proofs=()),
            claim_type=ClaimType.PREFERENCE,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
        )
        appr = LessonApprovalEvidence(
            approval_id=appr_id, store_id="store-sp5-main", owner_id="owner-dan", trust_generation=trust_gen,
            action="lesson_confirm", lesson_id=lid, lesson_revision=1, content_digest=base.content_digest,
            channel="passkey_uv", assurance="human_verified", actor="user:cli",
        )
        proof = normalize_evidence_submission(
            proof_id=f"pr-{lid}", lesson_id=lid, lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
            task_id=f"tk-{lid}", session_ref=None, source_snapshot_id="snap-1", claim_criterion="Pref",
            conclusion_scope=scope, approval=appr,
        )
        return replace(
            base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
            proof_lineage=(proof,), conflict_review_passed=True,
        )

    pa = _pref_leaf("r3-pa", "ap-r3-a", trust_gen=1)
    pb = _pref_leaf("r3-pb", "ap-r3-b", trust_gen=1)
    pm1_dig = compute_lesson_content_digest("Pref M1", "A+B", scope)
    pm1_appr = LessonApprovalEvidence(
        approval_id="ap-r3-pm1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r3-pm1", lesson_revision=1, content_digest=pm1_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pm1_pending = merge_lessons(
        pa, pb, merged_lesson_id="r3-pm1", merged_l0="Pref M1", merged_content="A+B",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:00:00Z",
        policy_epoch=1, approval=pm1_appr, policy=pol, current_trust_generation=1,
    ).merged_lesson

    # 1. Lifecycle oracle reassessment on merged child (both pending & active) MUST verify consistently.
    reassessed_pending = evaluate_lesson_lifecycle_oracle(
        pm1_pending, active_lessons=(), policy=pol, merge_approval=pm1_appr,
    )
    assert reassessed_pending.proof_verification.verified is True
    assert reassessed_pending.proof_verification.independent_proof_count == 2
    assert reassessed_pending.serving_eligibility.eligible is True
    assert reassessed_pending.final_lesson.state is LessonState.ACTIVE

    reassessed_active = evaluate_lesson_lifecycle_oracle(
        reassessed_pending.final_lesson, active_lessons=(), policy=pol, merge_approval=pm1_appr
    )
    assert reassessed_active.proof_verification.verified is True
    assert reassessed_active.proof_verification.independent_proof_count == 2

    # Unapproved CANDIDATE merged record fails unless merge_approval is supplied; dormant reactivation succeeds.
    cand_forged = replace(pm1_pending, state=LessonState.CANDIDATE)
    cand_res = evaluate_lesson_lifecycle_oracle(cand_forged, active_lessons=(), policy=pol)
    assert cand_res.proof_verification.verified is False
    assert (
        verify_lesson_proof(
            cand_forged, cand_forged.proof_lineage, expected_store_id="store-sp5-main",
            current_trust_generation=1, merge_approval=pm1_appr,
        ).verified
        is True
    )
    dormant = replace(reassessed_pending.final_lesson, state=LessonState.DORMANT, conflict_review_passed=False)
    dorm_appr = LessonApprovalEvidence(
        approval_id="ap-r3-dorm", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r3-pm1", lesson_revision=1, content_digest=dormant.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    dorm_proof = normalize_evidence_submission(
        proof_id="pr-dorm", lesson_id="r3-pm1", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tk-dorm", session_ref=None, source_snapshot_id="snap-2", claim_criterion="Re-confirmed",
        conclusion_scope=scope, approval=dorm_appr,
    )
    dorm_requeued = reactivate_from_dormant(
        dormant, dorm_proof, policy_epoch=1, recorded_at="2026-12-06T14:05:00Z", policy=pol
    ).lesson
    assert dorm_requeued.state is LessonState.PENDING_CONFLICT_CHECK

    # 2. Missing live policy fails closed on merge_lessons; missing store_id/trust_gen fails in verify_lesson_proof.
    no_ctx_dig = compute_lesson_content_digest("Pref M1", "A+B", scope)
    no_ctx_appr = LessonApprovalEvidence(
        approval_id="ap-r3-noctx", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r3-no-ctx", lesson_revision=1, content_digest=no_ctx_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError) as exc_no_pol:
        merge_lessons(
            pa, pb, merged_lesson_id="r3-no-ctx", merged_l0="Pref M1", merged_content="A+B",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:00:00Z",
            policy_epoch=1, approval=no_ctx_appr, current_trust_generation=1, policy=None,
        )
    assert "ineligible_policy_unavailable" in str(exc_no_pol.value)
    assert (
        verify_lesson_proof(
            cand_forged, cand_forged.proof_lineage, expected_store_id=None,
            current_trust_generation=1, merge_approval=pm1_appr,
        ).reason_code
        == "rejected_missing_store_id"
    )
    assert (
        verify_lesson_proof(
            cand_forged, cand_forged.proof_lineage, expected_store_id="store-sp5-main",
            current_trust_generation=None, merge_approval=pm1_appr,
        ).reason_code
        == "rejected_missing_trust_generation"
    )

    pol_gen2 = replace(_policy(), trust_generation=2)
    pc_gen2 = _pref_leaf("r3-pc2", "ap-r3-c2", trust_gen=2)
    pm1_active_gen1 = reassessed_pending.final_lesson
    pm2_dig = compute_lesson_content_digest("Pref M2", "M1+C", scope)
    pm2_appr_gen2 = LessonApprovalEvidence(
        approval_id="ap-r3-pm2", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="approve", lesson_id="r3-pm2", lesson_revision=1, content_digest=pm2_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError):
        merge_lessons(
            pm1_active_gen1, pc_gen2, merged_lesson_id="r3-pm2", merged_l0="Pref M2", merged_content="M1+C",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:10:00Z",
            policy_epoch=1, approval=pm2_appr_gen2, policy=pol_gen2,
        )

    # 3. Empirical tool proof on WORLD lesson never bypasses owner merge approval when other parent is USER_CONFIRMED.
    w_uc_base = replace(
        _make_lesson(lesson_id="w-uc", repo_id="repo-alpha", l0="World UC", scope=scope, proofs=()),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD, claim_type=ClaimType.PREFERENCE,
    )
    w_uc_appr = LessonApprovalEvidence(
        approval_id="ap-w-uc", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="w-uc", lesson_revision=1, content_digest=w_uc_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    w_uc_proof = normalize_evidence_submission(
        proof_id="pr-w-uc", lesson_id="w-uc", lesson_revision=1, taxonomy_kind=ProofTaxonomyKind.WORLD,
        channel=IngestionChannel.APPROVAL_GATE, task_id="tk-w-uc", session_ref=None,
        source_snapshot_id="snap-w", claim_criterion="Pref world", conclusion_scope=scope, approval=w_uc_appr,
    )
    w_uc = replace(
        w_uc_base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
        proof_lineage=(w_uc_proof,), conflict_review_passed=True,
    )
    wt1 = replace(
        _tool_proof(proof_id="wt1", lesson_id="w-tool", task_id="tw1", session_ref="sha256:" + ("5" * 64), scope=scope),
        taxonomy_kind=ProofTaxonomyKind.WORLD, observation_summary="Observed 1",
    )
    wt2 = replace(
        _tool_proof(proof_id="wt2", lesson_id="w-tool", task_id="tw2", session_ref="sha256:" + ("6" * 64), scope=scope),
        taxonomy_kind=ProofTaxonomyKind.WORLD, observation_summary="Observed 2",
    )
    w_tool = replace(
        _make_lesson(lesson_id="w-tool", repo_id="repo-alpha", l0="World Tool", scope=scope, proofs=(wt1, wt2)),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD, claim_type=ClaimType.PREFERENCE,
        state=LessonState.ACTIVE, source=EvidenceSource.TOOL_OBSERVED, conflict_review_passed=True,
    )
    with pytest.raises(BrainError):
        merge_lessons(
            w_uc, w_tool, merged_lesson_id="w-mix", merged_l0="World Mix", merged_content="Mix",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:15:00Z",
            policy_epoch=1, policy=pol, allow_proposed_taxonomy=True,
        )

    # 4. Shared-ancestor diamond merge(merge(A, B), merge(A, C)) dedupes A cleanly; tampered digest fails.
    def _act_tool(lid: str, pid: str, tid: str, ch: str) -> LessonRecord:
        pr = _tool_proof(proof_id=pid, lesson_id=lid, task_id=tid, session_ref="sha256:" + (ch * 64), scope=scope)
        return replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=f"Tool {lid}", scope=scope, proofs=(pr,)),
            state=LessonState.ACTIVE, conflict_review_passed=True,
        )

    da = _act_tool("d-a", "dp-a", "dt-a", "a")
    db = _act_tool("d-b", "dp-b", "dt-b", "b")
    dc = _act_tool("d-c", "dp-c", "dt-c", "c")
    dm1 = evaluate_lesson_lifecycle_oracle(
        merge_lessons(
            da, db, merged_lesson_id="d-m1", merged_l0="DM1", merged_content="A+B",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:20:00Z", policy_epoch=1, policy=pol,
        ).merged_lesson,
        active_lessons=(),
        policy=pol,
    ).final_lesson
    dm2 = evaluate_lesson_lifecycle_oracle(
        merge_lessons(
            da, dc, merged_lesson_id="d-m2", merged_l0="DM2", merged_content="A+C",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:20:30Z", policy_epoch=1, policy=pol,
        ).merged_lesson,
        active_lessons=(),
        policy=pol,
    ).final_lesson
    diamond = merge_lessons(
        dm1, dm2, merged_lesson_id="d-top", merged_l0="Diamond", merged_content="M1+M2",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:21:00Z", policy_epoch=1, policy=pol,
    )
    assert diamond.merged_lesson.provenance.origin_lesson_ids == ("d-a", "d-b", "d-c", "d-m1", "d-m2")
    assert diamond.deduped_proof_count == 3
    assert diamond.independent_proof_count == 3

    bad_dm2_prov = replace(
        dm2.provenance,
        merged_from=tuple(
            (pid, rev, "sha256:" + ("f" * 64) if pid == "d-a" else dig) for pid, rev, dig in dm2.provenance.merged_from
        ),
    )
    with pytest.raises(BrainError) as exc_diamond:
        merge_lessons(
            dm1, replace(dm2, provenance=bad_dm2_prov), merged_lesson_id="d-bad", merged_l0="Bad",
            merged_content="Bad", merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T14:22:00Z",
            policy_epoch=1, policy=pol,
        )
    assert exc_diamond.value.code is ErrorCode.INVALID_INPUT


def test_r4_lifecycle_reassessment_mixed_lineage_and_live_egress_recheck() -> None:
    scope = ApplicabilityCondition(topic="r4_merge_guard", os_families=("windows",))
    pol_g1 = _policy(jev_enabled=True)
    pol_g2 = replace(pol_g1, trust_generation=2, policy_epoch=2)

    def _pref_leaf(lid: str, appr_id: str, trust_gen: int = 1) -> LessonRecord:
        base = replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=f"Pref {lid}", scope=scope, proofs=()),
            claim_type=ClaimType.PREFERENCE,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
        )
        appr = LessonApprovalEvidence(
            approval_id=appr_id, store_id="store-sp5-main", owner_id="owner-dan", trust_generation=trust_gen,
            action="lesson_confirm", lesson_id=lid, lesson_revision=1, content_digest=base.content_digest,
            channel="passkey_uv", assurance="human_verified", actor="user:cli",
        )
        proof = normalize_evidence_submission(
            proof_id=f"pr-{lid}", lesson_id=lid, lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
            task_id=f"tk-{lid}", session_ref=None, source_snapshot_id="snap-1", claim_criterion="Pref",
            conclusion_scope=scope, approval=appr,
        )
        return replace(
            base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
            proof_lineage=(proof,), conflict_review_passed=True,
        )

    pa = _pref_leaf("r4-pa", "ap-r4-a", trust_gen=1)
    pb = _pref_leaf("r4-pb", "ap-r4-b", trust_gen=1)
    pm1_dig = compute_lesson_content_digest("Pref R4", "A+B", scope)
    pm1_appr = LessonApprovalEvidence(
        approval_id="ap-r4-pm1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r4-pm1", lesson_revision=1, content_digest=pm1_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pm1_pending = merge_lessons(
        pa, pb, merged_lesson_id="r4-pm1", merged_l0="Pref R4", merged_content="A+B",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T15:00:00Z",
        policy_epoch=1, approval=pm1_appr, policy=pol_g1,
    ).merged_lesson

    # 1. Failed proof reassessment NEVER activates or serves via rules-no-overlap fallback, across ALL states.
    stale_oracle = evaluate_lesson_lifecycle_oracle(
        pm1_pending, active_lessons=(), policy=pol_g2, merge_approval=pm1_appr,
    )
    assert stale_oracle.proof_verification.verified is False
    assert stale_oracle.conflict_review.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED
    assert stale_oracle.serving_eligibility.eligible is False
    assert stale_oracle.final_lesson.state is LessonState.PENDING_CONFLICT_CHECK

    # Omitting merge_approval fails closed on BOTH pending and active merged USER_CONFIRMED records.
    no_receipt_pending = evaluate_lesson_lifecycle_oracle(pm1_pending, active_lessons=(), policy=pol_g1)
    assert no_receipt_pending.proof_verification.reason_code == "rejected_missing_merge_approval"
    assert no_receipt_pending.conflict_review.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED
    assert no_receipt_pending.final_lesson.state is LessonState.PENDING_CONFLICT_CHECK

    direct_no_appr, tr_no_appr = run_conflict_review(pm1_pending, (), policy=pol_g1)
    assert tr_no_appr is None and direct_no_appr.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED

    pm1_active = evaluate_lesson_lifecycle_oracle(
        pm1_pending, active_lessons=(), policy=pol_g1, merge_approval=pm1_appr,
    ).final_lesson
    assert pm1_active.state is LessonState.ACTIVE

    no_receipt_active = evaluate_lesson_lifecycle_oracle(pm1_active, active_lessons=(), policy=pol_g1)
    assert no_receipt_active.proof_verification.reason_code == "rejected_missing_merge_approval"
    assert no_receipt_active.serving_eligibility.eligible is False
    assert no_receipt_active.serving_eligibility.reason_code == "rejected_missing_merge_approval"
    assert no_receipt_active.egress_eligibility.eligible is False
    assert no_receipt_active.egress_eligibility.reason_code == "rejected_missing_merge_approval"

    with_receipt_active = evaluate_lesson_lifecycle_oracle(
        pm1_active, active_lessons=(), policy=pol_g1, merge_approval=pm1_appr,
    )
    assert with_receipt_active.serving_eligibility.eligible is True
    assert with_receipt_active.egress_eligibility.eligible is True

    # send_egress_lesson_batch enforces merge_approvals per merged USER_CONFIRMED item.
    uc_rec = FakeEgressReceiver()
    uc_batch_ok = send_egress_lesson_batch(
        (pm1_active,), policy=pol_g1, receiver=uc_rec, merge_approvals={pm1_active.lesson_id: pm1_appr},
    )
    assert uc_batch_ok.sent is True and uc_batch_ok.included_lesson_ids == (pm1_active.lesson_id,)
    uc_batch_no_appr = send_egress_lesson_batch((pm1_active,), policy=pol_g1, receiver=FakeEgressReceiver())
    assert uc_batch_no_appr.sent is False
    assert uc_batch_no_appr.excluded_reasons[pm1_active.lesson_id] == "rejected_missing_merge_approval"

    # Active gen-1 USER_CONFIRMED merge is blocked from serving & batch egress under gen-2 while L3 still sends.
    assert evaluate_serving_eligibility(pm1_active, policy=pol_g2).eligible is False
    l3_pr = _tool_proof(
        proof_id="pr-l3", lesson_id="r4-l3", task_id="tk-l3", session_ref="sha256:" + ("3" * 64), scope=scope
    )
    l3_ok = _make_lesson(
        lesson_id="r4-l3", repo_id="repo-gamma", l0="Live tool guidance", scope=scope,
        proofs=(l3_pr,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    rec = FakeEgressReceiver()
    g2_batch = send_egress_lesson_batch((pm1_active, l3_ok), policy=pol_g2, receiver=rec)
    assert g2_batch.included_lesson_ids == ("r4-l3",)
    assert g2_batch.excluded_reasons["r4-pm1"] == "rejected_stale_trust_generation"
    assert len(rec.sent_batches) == 1

    # DORMANT merged lesson: ancestor reassessment passes under gen-1 with merge_approval, fails under gen-2/missing,
    # and reactivates cleanly with a new direct gen-2 confirmation via reactivate_from_dormant.
    pm1_dorm = replace(pm1_active, state=LessonState.DORMANT, conflict_review_passed=False)
    dorm_anc_ok = evaluate_lesson_lifecycle_oracle(
        pm1_dorm, active_lessons=(), policy=pol_g1, merge_approval=pm1_appr,
    )
    assert dorm_anc_ok.proof_verification.verified is True
    assert dorm_anc_ok.proof_verification.independent_proof_count == 2
    assert (
        evaluate_lesson_lifecycle_oracle(pm1_dorm, active_lessons=(), policy=pol_g1).proof_verification.verified
        is False
    )
    assert (
        evaluate_lesson_lifecycle_oracle(pm1_dorm, active_lessons=(), policy=pol_g2, merge_approval=pm1_appr)
        .proof_verification.verified
        is False
    )
    direct_g2_appr = LessonApprovalEvidence(
        approval_id="ap-r4-d2", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="lesson_confirm", lesson_id="r4-pm1", lesson_revision=1, content_digest=pm1_dorm.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    direct_g2_proof = normalize_evidence_submission(
        proof_id="pr-r4-d2", lesson_id="r4-pm1", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tk-r4-d2", session_ref=None, source_snapshot_id="snap-2", claim_criterion="Direct gen2",
        conclusion_scope=scope, approval=direct_g2_appr,
    )
    requeued_g2 = reactivate_from_dormant(
        pm1_dorm, direct_g2_proof, policy_epoch=2, recorded_at="2026-12-06T15:05:00Z", policy=pol_g2,
    ).lesson
    react_g2_oracle = evaluate_lesson_lifecycle_oracle(requeued_g2, active_lessons=(), policy=pol_g2)
    assert react_g2_oracle.serving_eligibility.eligible is True
    assert react_g2_oracle.final_lesson.state is LessonState.ACTIVE

    # 2. Mixed WORLD merge (TOOL_OBSERVED label + retained USER_CONFIRMED ancestor) cannot smuggle stale gen-1 proofs.
    narrow_scope = ApplicabilityCondition(topic="r4_merge_guard", os_families=("windows",), harnesses=("codex",))
    w_uc_base = replace(
        _make_lesson(lesson_id="r4-wuc", repo_id="repo-alpha", l0="World UC", scope=scope, proofs=()),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD, claim_type=ClaimType.PREFERENCE,
    )
    w_uc_appr = LessonApprovalEvidence(
        approval_id="ap-wuc", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r4-wuc", lesson_revision=1, content_digest=w_uc_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    w_uc_pr = normalize_evidence_submission(
        proof_id="pr-wuc", lesson_id="r4-wuc", lesson_revision=1, taxonomy_kind=ProofTaxonomyKind.WORLD,
        channel=IngestionChannel.APPROVAL_GATE, task_id="tk-wuc", session_ref=None,
        source_snapshot_id="snap-w", claim_criterion="Pref world", conclusion_scope=scope, approval=w_uc_appr,
    )
    w_uc = replace(
        w_uc_base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED,
        proof_lineage=(w_uc_pr,), conflict_review_passed=True,
    )
    wt1 = replace(
        _tool_proof(
            proof_id="r4wt1", lesson_id="r4-wt", task_id="twt1", session_ref="sha256:" + ("7" * 64), scope=scope
        ),
        taxonomy_kind=ProofTaxonomyKind.WORLD, observation_summary="Obs 1",
    )
    wt2 = replace(
        _tool_proof(
            proof_id="r4wt2", lesson_id="r4-wt", task_id="twt2", session_ref="sha256:" + ("8" * 64), scope=scope
        ),
        taxonomy_kind=ProofTaxonomyKind.WORLD, observation_summary="Obs 2",
    )
    w_tool = replace(
        _make_lesson(lesson_id="r4-wt", repo_id="repo-alpha", l0="World Tool", scope=scope, proofs=(wt1, wt2)),
        kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD, claim_type=ClaimType.PREFERENCE,
        state=LessonState.ACTIVE, source=EvidenceSource.TOOL_OBSERVED, conflict_review_passed=True,
    )
    wmix_dig = compute_lesson_content_digest("World Mix", "Mixed content", narrow_scope)
    wmix_appr = LessonApprovalEvidence(
        approval_id="ap-wmix", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r4-wmix", lesson_revision=1, content_digest=wmix_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    w_mix_res = merge_lessons(
        w_uc, w_tool, merged_lesson_id="r4-wmix", merged_l0="World Mix", merged_content="Mixed content",
        merged_applicability=narrow_scope, actor="user:cli", merged_at="2026-12-06T15:10:00Z", policy_epoch=1,
        approval=wmix_appr, policy=pol_g1, allow_proposed_taxonomy=True,
    )
    assert w_mix_res.merged_lesson.source is EvidenceSource.TOOL_OBSERVED
    w_mix_active = evaluate_lesson_lifecycle_oracle(
        w_mix_res.merged_lesson, active_lessons=(), policy=pol_g1,
        allow_proposed_taxonomy=True, merge_approval=wmix_appr,
    ).final_lesson
    assert w_mix_active.state is LessonState.ACTIVE
    w_g2_leaf = _pref_leaf("r4-wg2", "ap-wg2", trust_gen=2)
    w_g2_leaf = replace(w_g2_leaf, kind=LessonKind.WORLD, taxonomy_kind=ProofTaxonomyKind.WORLD)
    w_top_dig = compute_lesson_content_digest("World Top", "Mixed+G2", narrow_scope)
    w_top_appr = LessonApprovalEvidence(
        approval_id="ap-wtop", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="approve", lesson_id="r4-wtop", lesson_revision=1, content_digest=w_top_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError) as exc_mixed_stale:
        merge_lessons(
            w_mix_active, w_g2_leaf, merged_lesson_id="r4-wtop", merged_l0="World Top", merged_content="Mixed+G2",
            merged_applicability=narrow_scope, actor="user:cli", merged_at="2026-12-06T15:15:00Z",
            policy_epoch=2, approval=w_top_appr, policy=pol_g2, allow_proposed_taxonomy=True,
        )
    assert "rejected_stale_trust_generation" in str(exc_mixed_stale.value)

    # 3. Live policy_provider re-check stops mid-loop Conflict Review & excludes revoked batch items before send.
    cand_ev = _make_lesson(
        lesson_id="r4-cand", repo_id="repo-alpha", l0="Live cand rule", scope=scope,
        proofs=(
            _tool_proof(
                proof_id="pr-c", lesson_id="r4-cand", task_id="tk-c", session_ref="sha256:" + ("1" * 64), scope=scope
            ),
        ),
    )
    peer1 = _make_lesson(
        lesson_id="r4-p1", repo_id="repo-alpha", l0="Peer one", scope=scope,
        proofs=(
            _tool_proof(
                proof_id="pr-p1", lesson_id="r4-p1", task_id="tk-p1", session_ref="sha256:" + ("2" * 64), scope=scope
            ),
        ),
        state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    peer2 = _make_lesson(
        lesson_id="r4-p2", repo_id="repo-beta", l0="Peer two", scope=scope,
        proofs=(
            _tool_proof(
                proof_id="pr-p2", lesson_id="r4-p2", task_id="tk-p2", session_ref="sha256:" + ("4" * 64), scope=scope
            ),
        ),
        state=LessonState.ACTIVE, conflict_review_passed=True,
    )

    class _MutatingChecker(FakeConflictChecker):
        def __init__(self, on_call: Callable[[], None]) -> None:
            super().__init__()
            self._on_call = on_call

        def check_conflict(self, payload: JevConflictPayload) -> JevConflictVerdict:
            res = super().check_conflict(payload)
            self._on_call()
            return res

    revoked_beta_pol = replace(
        _policy(jev_enabled=True, repo_egress={"repo-alpha": True, "repo-beta": False, "repo-gamma": True}),
        policy_epoch=2,
    )
    disabled_jev_pol = replace(_policy(jev_enabled=False), policy_epoch=2)
    for mode_lbl, mut_pol in (("revoke_repo_beta", revoked_beta_pol), ("disable_jev", disabled_jev_pol)):
        state_box = [pol_g1]

        def _make_updater(
            box: list[LessonEgressPolicy], target_pol: LessonEgressPolicy
        ) -> tuple[Callable[[], None], Callable[[], LessonEgressPolicy]]:
            return (lambda: box.__setitem__(0, target_pol)), (lambda: box[0])

        on_call_fn, provider_fn = _make_updater(state_box, mut_pol)
        mut_chk = _MutatingChecker(on_call_fn)
        cr_res, cr_tr = run_conflict_review(
            cand_ev, (peer1, peer2), policy=pol_g1, conflict_checker=mut_chk,
            policy_provider=provider_fn,
        )
        assert cr_tr is None, mode_lbl
        assert cr_res.passed is False, mode_lbl
        assert cr_res.jev_invocations == 1, mode_lbl
        assert len(mut_chk.received_payloads) == 1, mode_lbl

    # Positive twin: stable policy_provider clears both overlaps cleanly (2 invocations, ACTIVE).
    pos_chk = FakeConflictChecker()
    cr_ok, cr_ok_tr = run_conflict_review(
        cand_ev, (peer1, peer2), policy=pol_g1, conflict_checker=pos_chk, policy_provider=lambda: pol_g1,
    )
    assert cr_ok.passed is True and cr_ok.jev_invocations == 2 and cr_ok_tr is not None
    assert cr_ok_tr.lesson.state is LessonState.ACTIVE

    # send_egress_lesson_batch re-reads policy_provider right before send_batch: revokes peer2 while L3 still sends.
    batch_box = [pol_g1, replace(pol_g1, policy_epoch=2, repo_policies={
        "repo-alpha": RepoPolicy("repo-alpha", "owner-dan", True),
        "repo-beta": RepoPolicy("repo-beta", "owner-dan", False),
        "repo-gamma": RepoPolicy("repo-gamma", "owner-dan", True),
    })]
    batch_calls = [0]

    def _batch_provider() -> LessonEgressPolicy:
        idx = min(batch_calls[0], len(batch_box) - 1)
        batch_calls[0] += 1
        return batch_box[idx]

    rec_live = FakeEgressReceiver()
    live_res = send_egress_lesson_batch(
        (peer2, l3_ok), policy=pol_g1, receiver=rec_live, policy_provider=_batch_provider,
    )
    assert live_res.sent is True
    assert live_res.included_lesson_ids == ("r4-l3",)
    assert live_res.local_only_lesson_ids == ("r4-p2",)
    assert len(rec_live.sent_batches) == 1
    assert rec_live.sent_batches[0].policy_epoch == 2

    # Provider error fails closed with 0 receiver calls.
    rec_err = FakeEgressReceiver()

    def _err_provider() -> LessonEgressPolicy:
        raise BrainError(ErrorCode.STORE_BUSY, "policy store down")

    err_batch = send_egress_lesson_batch((l3_ok,), policy=pol_g1, receiver=rec_err, policy_provider=_err_provider)
    assert err_batch.sent is False and err_batch.excluded_reasons["r4-l3"] == "policy_unavailable"
    assert len(rec_err.sent_batches) == 0


def test_r5_conflict_review_guards_mixed_and_foreign_proofs_and_merge_approval_gates() -> None:
    """R5 twins covering Codex R5-3, R5-4, and R5-5 across conflict review, merge, and activation."""
    scope = ApplicabilityCondition(topic="r5_guards", os_families=("windows",))
    pol_g1 = _policy(policy_epoch=1, jev_enabled=True)

    # 1. Codex R5-3: unverified TOOL_OBSERVED fails Conflict Review even with 0 overlaps; positive twin activates.
    verified_tp = _tool_proof(
        proof_id="p-r5-ok", lesson_id="r5-cand", task_id="tk-r5", session_ref="sha256:" + ("1" * 64), scope=scope
    )
    unverified_tp = replace(verified_tp, source_verification=SourceVerification.UNVERIFIED)
    bad_cand = _make_lesson(
        lesson_id="r5-cand", repo_id="repo-alpha", l0="Rule R5", scope=scope, proofs=(unverified_tp,)
    )
    cr_unv, tr_unv = run_conflict_review(bad_cand, (), policy=pol_g1)
    assert tr_unv is None and cr_unv.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED
    assert cr_unv.reason_code == "not_run_proof_invalid:rejected_unverified_host"

    good_cand = replace(bad_cand, proof_lineage=(verified_tp,))
    cr_ok, tr_ok = run_conflict_review(good_cand, (), policy=pol_g1)
    assert tr_ok is not None and cr_ok.passed is True

    # Zero-overlap live policy mutation (epoch bump, same-epoch trust_generation/store_id/quarantine) fails closed.
    zero_muts = (
        replace(pol_g1, policy_epoch=2),
        replace(pol_g1, trust_generation=2),
        replace(pol_g1, store_id="other-store"),
        replace(pol_g1, quarantined_digests=frozenset({good_cand.content_digest})),
    )
    for mutated_zero in zero_muts:
        z_calls = [0]

        def _zero_prov(target: LessonEgressPolicy = mutated_zero, box: list[int] = z_calls) -> LessonEgressPolicy:
            box[0] += 1
            return pol_g1 if box[0] == 1 else target

        z_res, z_tr = run_conflict_review(good_cand, (), policy=pol_g1, policy_provider=_zero_prov)
        assert z_tr is None and z_res.outcome is ConflictReviewOutcome.NOT_RUN_UNVERIFIED

    # Same-epoch trust_generation change stops overlap loop mid-flight; final pre-activation check catches peer #1
    # quarantine applied during peer #2 check_conflict.
    p1_proof = _tool_proof(
        proof_id="pp1", lesson_id="r5-p1", task_id="tp1", session_ref="sha256:" + ("2" * 64), scope=scope
    )
    peer1 = _make_lesson(
        lesson_id="r5-p1", repo_id="repo-alpha", l0="Peer 1", scope=scope,
        proofs=(p1_proof,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    p2_proof = _tool_proof(
        proof_id="pp2", lesson_id="r5-p2", task_id="tp2", session_ref="sha256:" + ("3" * 64), scope=scope
    )
    peer2 = _make_lesson(
        lesson_id="r5-p2", repo_id="repo-beta", l0="Peer 2", scope=scope,
        proofs=(p2_proof,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )

    class _CbChecker(FakeConflictChecker):
        def __init__(self, on_call: Callable[[int], None]) -> None:
            super().__init__()
            self._cb = on_call

        def check_conflict(self, payload: JevConflictPayload) -> JevConflictVerdict:
            res = super().check_conflict(payload)
            self._cb(len(self.received_payloads))
            return res

    tg_box = [pol_g1]
    tg_chk = _CbChecker(lambda n: tg_box.__setitem__(0, replace(pol_g1, trust_generation=2)))
    tg_res, tg_tr = run_conflict_review(
        good_cand, (peer1, peer2), policy=pol_g1, conflict_checker=tg_chk, policy_provider=lambda: tg_box[0]
    )
    assert tg_tr is None and tg_res.jev_invocations == 1 and tg_res.reason_code == "rules_overlap_trust_context_changed"

    p1_rev_box = [pol_g1]
    p1_chk = _CbChecker(
        lambda n: p1_rev_box.__setitem__(0, replace(pol_g1, quarantined_digests=frozenset({peer1.content_digest})))
        if n == 2
        else None
    )
    p1_res, p1_tr = run_conflict_review(
        good_cand, (peer1, peer2), policy=pol_g1, conflict_checker=p1_chk, policy_provider=lambda: p1_rev_box[0]
    )
    assert (
        p1_tr is None and p1_res.jev_invocations == 2 and p1_res.reason_code == "rules_overlap_policy_admission_blocked"
    )

    # 2. Codex R5-4: mixed BUGFIX/WORLD lessons fail closed on stale/unapproved USER_CONFIRMED ancestor before
    #    empirical fallback, and merge_lessons rejects foreign-branch USER_CONFIRMED and empirical proofs.
    stale_uc_appr = LessonApprovalEvidence(
        approval_id="ap-stale-uc", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="anc-uc", lesson_revision=1, content_digest="sha256:" + ("a" * 64),
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    anc_uc_proof = normalize_evidence_submission(
        proof_id="pr-anc-uc", lesson_id="anc-uc", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.BUGFIX, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tk-anc", session_ref=None, source_snapshot_id="snap-a",
        claim_criterion="Anc", conclusion_scope=scope, approval=stale_uc_appr,
    )
    mix_dig = compute_lesson_content_digest("Mixed bugfix", "Mixed content", scope)
    mix_appr = LessonApprovalEvidence(
        approval_id="ap-mix-bugfix", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=2,
        action="approve", lesson_id="r5-mix-bug", lesson_revision=1, content_digest=mix_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    mix_bug = replace(
        _make_lesson(
            lesson_id="r5-mix-bug", repo_id="repo-alpha", l0="Mixed bugfix", scope=scope,
            proofs=(
                _tool_proof(
                    proof_id="pr-mt1", lesson_id="r5-mix-bug", task_id="tm1",
                    session_ref="sha256:" + ("4" * 64), scope=scope,
                ),
                anc_uc_proof,
            ),
        ),
        content="Mixed content",
        content_digest=mix_dig,
        provenance=LessonProvenance(
            origin_lesson_ids=("anc-uc", "r5-mix-bug"),
            merged_from=(("anc-uc", 1, "sha256:" + ("a" * 64)),),
            merged_from_epochs=(("anc-uc", 1, 0),),
            merge_approval_id="ap-mix-bugfix",
            merge_rule_status="owner_approved",
        ),
    )
    ver_mix_stale = verify_lesson_proof(
        mix_bug, mix_bug.proof_lineage, expected_store_id="store-sp5-main",
        current_trust_generation=2, merge_approval=mix_appr,
    )
    assert ver_mix_stale.verified is False and ver_mix_stale.reason_code == "rejected_stale_trust_generation"

    ok_mix_appr = replace(mix_appr, trust_generation=1)
    ver_mix_ok = verify_lesson_proof(
        mix_bug, mix_bug.proof_lineage, expected_store_id="store-sp5-main",
        current_trust_generation=1, merge_approval=ok_mix_appr,
    )
    assert ver_mix_ok.verified is True

    foreign_uc_p = replace(anc_uc_proof, lesson_id="foreign-uc-branch")
    bad_parent_uc = replace(peer1, proof_lineage=(*peer1.proof_lineage, foreign_uc_p))
    with pytest.raises(BrainError) as exc_for_uc:
        merge_lessons(
            bad_parent_uc, peer2, merged_lesson_id="m-for-1", merged_l0="M1", merged_content="C",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T16:00:00Z",
            policy_epoch=1, policy=pol_g1,
        )
    assert "rejected_approval_subject_mismatch" in str(exc_for_uc.value) or "rejected_foreign_branch_proof" in str(
        exc_for_uc.value
    )

    bad_dorm_uc = replace(bad_parent_uc, state=LessonState.DORMANT, conflict_review_passed=False)
    with pytest.raises(BrainError) as exc_for_dorm_uc:
        merge_lessons(
            bad_dorm_uc, peer2, merged_lesson_id="m-for-1b", merged_l0="M1b", merged_content="C",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T16:00:00Z",
            policy_epoch=1, policy=pol_g1,
        )
    assert "rejected_foreign_branch_proof" in str(exc_for_dorm_uc.value)

    foreign_tool_p = _tool_proof(
        proof_id="pr-for-t", lesson_id="foreign-tool-branch", task_id="tf",
        session_ref="sha256:" + ("5" * 64), scope=scope,
    )
    bad_parent_tool = replace(peer1, proof_lineage=(*peer1.proof_lineage, foreign_tool_p))
    with pytest.raises(BrainError) as exc_for_tool:
        merge_lessons(
            bad_parent_tool, peer2, merged_lesson_id="m-for-2", merged_l0="M2", merged_content="C",
            merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T16:00:00Z",
            policy_epoch=1, policy=pol_g1,
        )
    assert "rejected_foreign_branch_proof" in str(exc_for_tool.value)

    # 3. Codex R5-5: resolve_conflicted_lesson & reactivate_from_suspended enforce merge_approval on merged UC.
    uc_base = replace(
        _make_lesson(lesson_id="r5-uc-p1", repo_id="repo-alpha", l0="UC P1", scope=scope, proofs=()),
        claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )
    uc_ap1 = LessonApprovalEvidence(
        approval_id="ap-r5-u1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r5-uc-p1", lesson_revision=1, content_digest=uc_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_p1 = replace(
        uc_base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED, conflict_review_passed=True,
        proof_lineage=(
            normalize_evidence_submission(
                proof_id="pr-u1", lesson_id="r5-uc-p1", lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
                task_id="tu1", session_ref=None, source_snapshot_id="s1", claim_criterion="Pref",
                conclusion_scope=scope, approval=uc_ap1,
            ),
        ),
    )
    uc_base2 = replace(
        _make_lesson(lesson_id="r5-uc-p2", repo_id="repo-beta", l0="UC P2", scope=scope, proofs=()),
        claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )
    uc_ap2 = LessonApprovalEvidence(
        approval_id="ap-r5-u2", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r5-uc-p2", lesson_revision=1, content_digest=uc_base2.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_p2 = replace(
        uc_base2, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED, conflict_review_passed=True,
        proof_lineage=(
            normalize_evidence_submission(
                proof_id="pr-u2", lesson_id="r5-uc-p2", lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
                task_id="tu2", session_ref=None, source_snapshot_id="s2", claim_criterion="Pref",
                conclusion_scope=scope, approval=uc_ap2,
            ),
        ),
    )
    m_uc_dig = compute_lesson_content_digest("Merged UC", "Combined UC", scope)
    m_uc_appr = LessonApprovalEvidence(
        approval_id="ap-r5-muc", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r5-muc", lesson_revision=1, content_digest=m_uc_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    m_uc = merge_lessons(
        uc_p1, uc_p2, merged_lesson_id="r5-muc", merged_l0="Merged UC", merged_content="Combined UC",
        merged_applicability=scope, actor="user:cli", merged_at="2026-12-06T16:10:00Z",
        policy_epoch=1, approval=m_uc_appr, policy=pol_g1,
    ).merged_lesson
    m_conf = replace(m_uc, state=LessonState.CONFLICTED)
    res_appr = replace(m_uc_appr, approval_id="ap-r5-resolve")
    with pytest.raises(BrainError):
        resolve_conflicted_lesson(
            m_conf, target_state=LessonState.ACTIVE, approval=res_appr,
            policy_epoch=1, recorded_at="2026-12-06T16:12:00Z", policy=pol_g1,
        )
    resolved_uc = resolve_conflicted_lesson(
        m_conf, target_state=LessonState.ACTIVE, approval=res_appr,
        policy_epoch=1, recorded_at="2026-12-06T16:12:00Z", policy=pol_g1, merge_approval=m_uc_appr,
    ).lesson
    assert resolved_uc.state is LessonState.ACTIVE

    m_susp = replace(resolved_uc, state=LessonState.SUSPENDED)
    with pytest.raises(BrainError):
        reactivate_from_suspended(
            m_susp, active_lessons=(), approval=res_appr,
            policy_epoch=1, recorded_at="2026-12-06T16:14:00Z", policy=pol_g1,
        )
    react_uc = reactivate_from_suspended(
        m_susp, active_lessons=(), approval=res_appr,
        policy_epoch=1, recorded_at="2026-12-06T16:14:00Z", policy=pol_g1, merge_approval=m_uc_appr,
    ).lesson
    assert react_uc.state is LessonState.ACTIVE


def test_r6_resolve_conflicted_narrowing_rebinds_user_confirmed_proofs() -> None:
    """R6-3 twin: narrowing a direct or merged USER_CONFIRMED lesson requires distinct lesson_confirm binding."""
    broad = ApplicabilityCondition(topic="r6_narrow", os_families=("windows", "linux"))
    narrow = ApplicabilityCondition(topic="r6_narrow", os_families=("windows",))
    pol_g1 = _policy(policy_epoch=1, jev_enabled=True)
    pol_g2 = replace(pol_g1, trust_generation=2, policy_epoch=2)

    def _mk_uc(lid: str, aid: str, task_id: str, l0: str) -> LessonRecord:
        base = replace(
            _make_lesson(lesson_id=lid, repo_id="repo-alpha", l0=l0, scope=broad, proofs=()),
            claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
        )
        appr = LessonApprovalEvidence(
            approval_id=aid, store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
            action="lesson_confirm", lesson_id=lid, lesson_revision=1, content_digest=base.content_digest,
            channel="passkey_uv", assurance="human_verified", actor="user:cli",
        )
        pr = normalize_evidence_submission(
            proof_id=f"pr-{aid}", lesson_id=lid, lesson_revision=1,
            taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
            task_id=task_id, session_ref=None, source_snapshot_id="snap-1", claim_criterion="Pref",
            conclusion_scope=broad, approval=appr,
        )
        return replace(base, state=LessonState.CONFLICTED, source=EvidenceSource.USER_CONFIRMED, proof_lineage=(pr,))

    # 1. Direct USER_CONFIRMED conflicted lesson narrowed to `narrow`
    uc_single = _mk_uc("r6-uc-1", "ap-u1", "tk-u1", "Direct rule")
    narrow_dig = compute_lesson_content_digest(uc_single.l0_summary, uc_single.content, narrow)
    res_appr = LessonApprovalEvidence(
        approval_id="ap-res-1", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r6-uc-1", lesson_revision=1, content_digest=narrow_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    confirm_appr = replace(res_appr, approval_id="ap-conf-1", action="lesson_confirm")

    # Missing, duplicate approval_id, wrong action, or stale digest confirm_approval fails closed
    for bad_confirm in (
        None,
        replace(confirm_appr, approval_id="ap-res-1"),
        replace(confirm_appr, action="approve"),
        replace(confirm_appr, content_digest=uc_single.content_digest),
    ):
        with pytest.raises(BrainError):
            resolve_conflicted_lesson(
                uc_single, target_state=LessonState.ACTIVE, approval=res_appr,
                policy_epoch=1, recorded_at="2026-12-06T17:00:00Z", narrowed_applicability=narrow,
                policy=pol_g1, confirm_approval=bad_confirm,
            )

    # policy=None now fails closed; positive twin passes with live policy=pol_g1
    with pytest.raises(BrainError) as exc_no_pol_res:
        resolve_conflicted_lesson(
            uc_single, target_state=LessonState.ACTIVE, approval=res_appr,
            policy_epoch=1, recorded_at="2026-12-06T17:00:00Z", narrowed_applicability=narrow,
            expected_store_id="store-sp5-main", current_trust_generation=1,
            policy=None, confirm_approval=confirm_appr,
        )
    assert "ineligible_policy_unavailable" in str(exc_no_pol_res.value)

    resolved_tr = resolve_conflicted_lesson(
        uc_single, target_state=LessonState.ACTIVE, approval=res_appr,
        policy_epoch=1, recorded_at="2026-12-06T17:00:00Z", narrowed_applicability=narrow,
        policy=pol_g1, confirm_approval=confirm_appr,
    )
    resolved = resolved_tr.lesson
    assert resolved.state is LessonState.ACTIVE and resolved.applicability == narrow
    assert evaluate_serving_eligibility(resolved, policy=pol_g1).eligible is True
    assert evaluate_lesson_egress(resolved, pol_g1).eligible is True
    rec = FakeEgressReceiver()
    assert send_egress_lesson_batch((resolved,), policy=pol_g1, receiver=rec).sent is True
    re_susp = reactivate_from_suspended(
        replace(resolved, state=LessonState.SUSPENDED), active_lessons=(),
        approval=replace(res_appr, approval_id="ap-re-1"), policy_epoch=1,
        recorded_at="2026-12-06T17:01:00Z", policy=pol_g1,
    ).lesson
    assert re_susp.state is LessonState.ACTIVE
    oracle = evaluate_lesson_lifecycle_oracle(resolved, active_lessons=(), policy=pol_g1)
    assert oracle.serving_eligibility.eligible is True and oracle.egress_eligibility.eligible is True
    assert evaluate_serving_eligibility(resolved, policy=pol_g2).eligible is False

    other_uc = replace(
        _mk_uc("r6-uc-other", "ap-uo", "tk-uo", "Other rule"),
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    other_dig = compute_lesson_content_digest("Combined narrow", "Merged body", narrow)
    other_mappr = LessonApprovalEvidence(
        approval_id="ap-m-narrow", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r6-m-narrow", lesson_revision=1, content_digest=other_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    merged_after = merge_lessons(
        resolved, other_uc, merged_lesson_id="r6-m-narrow", merged_l0="Combined narrow",
        merged_content="Merged body", merged_applicability=narrow, actor="user:cli",
        merged_at="2026-12-06T17:02:00Z", policy_epoch=1, approval=other_mappr, policy=pol_g1,
    ).merged_lesson
    assert merged_after.state is LessonState.PENDING_CONFLICT_CHECK

    # 2. Merged USER_CONFIRMED lesson narrowed via resolve_conflicted_lesson
    pa = replace(_mk_uc("r6-ma", "ap-ma", "tk-ma", "Merge A"), state=LessonState.ACTIVE, conflict_review_passed=True)
    pb = replace(
        _mk_uc("r6-mb", "ap-mb", "tk-mb", "Merge B"),
        repo_id="repo-beta",
        state=LessonState.ACTIVE,
        conflict_review_passed=True,
    )
    m_broad_dig = compute_lesson_content_digest("Merged broad", "Broad body", broad)
    m_broad_appr = LessonApprovalEvidence(
        approval_id="ap-mbroad", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r6-mab", lesson_revision=1, content_digest=m_broad_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    m_conf = replace(
        merge_lessons(
            pa, pb, merged_lesson_id="r6-mab", merged_l0="Merged broad", merged_content="Broad body",
            merged_applicability=broad, actor="user:cli", merged_at="2026-12-06T17:03:00Z",
            policy_epoch=1, approval=m_broad_appr, policy=pol_g1,
        ).merged_lesson,
        state=LessonState.CONFLICTED,
    )
    m_narrow_dig = compute_lesson_content_digest("Merged broad", "Broad body", narrow)
    m_res_appr = LessonApprovalEvidence(
        approval_id="ap-mres", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r6-mab", lesson_revision=1, content_digest=m_narrow_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    m_conf_appr = replace(m_res_appr, approval_id="ap-mconf", action="lesson_confirm")

    with pytest.raises(BrainError):
        resolve_conflicted_lesson(
            m_conf, target_state=LessonState.ACTIVE, approval=m_res_appr,
            policy_epoch=1, recorded_at="2026-12-06T17:04:00Z", narrowed_applicability=narrow,
            policy=pol_g1, merge_approval=m_broad_appr,
        )
    m_resolved = resolve_conflicted_lesson(
        m_conf, target_state=LessonState.ACTIVE, approval=m_res_appr,
        policy_epoch=1, recorded_at="2026-12-06T17:04:00Z", narrowed_applicability=narrow,
        policy=pol_g1, merge_approval=m_broad_appr, confirm_approval=m_conf_appr,
    ).lesson
    assert evaluate_serving_eligibility(m_resolved, policy=pol_g1).eligible is True
    assert evaluate_lesson_egress(m_resolved, pol_g1).eligible is True
    assert send_egress_lesson_batch((m_resolved,), policy=pol_g1, receiver=FakeEgressReceiver()).sent is True
    assert (
        evaluate_lesson_lifecycle_oracle(m_resolved, active_lessons=(), policy=pol_g1).serving_eligibility.eligible
        is True
    )
    assert (
        evaluate_lesson_lifecycle_oracle(
            m_resolved, active_lessons=(), policy=pol_g1, merge_approval=m_res_appr
        ).serving_eligibility.eligible
        is True
    )
    assert (
        evaluate_lesson_lifecycle_oracle(
            m_resolved, active_lessons=(), policy=pol_g1, merge_approval=m_broad_appr
        ).proof_verification.verified
        is False
    )
    assert evaluate_serving_eligibility(m_resolved, policy=pol_g2).eligible is False


def test_r7_resolve_conflicted_narrowing_post_quarantine_fail_closed() -> None:
    """R7-4 twin: narrowing into a quarantined target_digest fails closed across tool, direct UC, and merged UC."""
    broad = ApplicabilityCondition(topic="r7_quarantine_narrow", os_families=("windows", "linux"))
    narrow = ApplicabilityCondition(topic="r7_quarantine_narrow", os_families=("windows",))
    base_pol = _policy(policy_epoch=1, jev_enabled=True)

    # 1. TOOL_OBSERVED lesson narrowed into quarantined target_digest fails; clean digest passes.
    tool_pr = _tool_proof(
        proof_id="pr-r7-t", lesson_id="r7-t1", task_id="tk-r7-t",
        session_ref="sha256:" + ("7" * 64), scope=broad,
    )
    t_conf = replace(
        _make_lesson(lesson_id="r7-t1", repo_id="repo-alpha", l0="Tool narrow", scope=broad, proofs=(tool_pr,)),
        state=LessonState.CONFLICTED,
    )
    t_narrow_dig = compute_lesson_content_digest(t_conf.l0_summary, t_conf.content, narrow)
    t_appr = LessonApprovalEvidence(
        approval_id="ap-r7-t", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r7-t1", lesson_revision=1, content_digest=t_narrow_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    q_tool_pol = replace(base_pol, quarantined_digests=frozenset({t_narrow_dig}))
    with pytest.raises(BrainError) as exc_qt:
        resolve_conflicted_lesson(
            t_conf, target_state=LessonState.ACTIVE, approval=t_appr, policy_epoch=1,
            recorded_at="2026-12-06T18:10:00Z", narrowed_applicability=narrow, policy=q_tool_pol,
        )
    assert "ineligible_policy_quarantined" in str(exc_qt.value)
    assert (
        resolve_conflicted_lesson(
            t_conf, target_state=LessonState.ACTIVE, approval=t_appr, policy_epoch=1,
            recorded_at="2026-12-06T18:10:00Z", narrowed_applicability=narrow, policy=base_pol,
        ).lesson.state
        is LessonState.ACTIVE
    )

    # 2. Direct USER_CONFIRMED and Merged USER_CONFIRMED narrowed into quarantined target_digest also fail closed.
    uc_base = replace(
        _make_lesson(lesson_id="r7-u1", repo_id="repo-alpha", l0="UC narrow", scope=broad, proofs=()),
        claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )
    uc_init_ap = LessonApprovalEvidence(
        approval_id="ap-r7-u0", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r7-u1", lesson_revision=1, content_digest=uc_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    uc_pr = normalize_evidence_submission(
        proof_id="pr-r7-u0", lesson_id="r7-u1", lesson_revision=1,
        taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
        task_id="tk-r7-u0", session_ref=None, source_snapshot_id="s0",
        claim_criterion="Pref", conclusion_scope=broad, approval=uc_init_ap,
    )
    uc_conf = replace(
        uc_base, state=LessonState.CONFLICTED, source=EvidenceSource.USER_CONFIRMED, proof_lineage=(uc_pr,)
    )
    u_narrow_dig = compute_lesson_content_digest(uc_conf.l0_summary, uc_conf.content, narrow)
    u_res_ap = LessonApprovalEvidence(
        approval_id="ap-r7-ures", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r7-u1", lesson_revision=1, content_digest=u_narrow_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    u_cnf_ap = replace(u_res_ap, approval_id="ap-r7-ucnf", action="lesson_confirm")
    q_uc_pol = replace(base_pol, quarantined_digests=frozenset({u_narrow_dig}))
    with pytest.raises(BrainError) as exc_qu:
        resolve_conflicted_lesson(
            uc_conf, target_state=LessonState.ACTIVE, approval=u_res_ap, policy_epoch=1,
            recorded_at="2026-12-06T18:11:00Z", narrowed_applicability=narrow,
            policy=q_uc_pol, confirm_approval=u_cnf_ap,
        )
    assert "ineligible_policy_quarantined" in str(exc_qu.value)

    pa = replace(uc_conf, state=LessonState.ACTIVE, conflict_review_passed=True)
    pb_base = replace(
        _make_lesson(lesson_id="r7-u2", repo_id="repo-beta", l0="UC two", scope=broad, proofs=()),
        claim_type=ClaimType.PREFERENCE, taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION,
    )
    pb_ap = LessonApprovalEvidence(
        approval_id="ap-r7-u2", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="lesson_confirm", lesson_id="r7-u2", lesson_revision=1, content_digest=pb_base.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    pb = replace(
        pb_base, state=LessonState.ACTIVE, source=EvidenceSource.USER_CONFIRMED, conflict_review_passed=True,
        proof_lineage=(
            normalize_evidence_submission(
                proof_id="pr-r7-u2", lesson_id="r7-u2", lesson_revision=1,
                taxonomy_kind=ProofTaxonomyKind.PREFERENCE_CONFIRMATION, channel=IngestionChannel.APPROVAL_GATE,
                task_id="tk-r7-u2", session_ref=None, source_snapshot_id="s2",
                claim_criterion="Pref", conclusion_scope=broad, approval=pb_ap,
            ),
        ),
    )
    mb_dig = compute_lesson_content_digest("Merged Q", "Body Q", broad)
    mb_ap = LessonApprovalEvidence(
        approval_id="ap-r7-mb", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r7-um", lesson_revision=1, content_digest=mb_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    m_conf = replace(
        merge_lessons(
            pa, pb, merged_lesson_id="r7-um", merged_l0="Merged Q", merged_content="Body Q",
            merged_applicability=broad, actor="user:cli", merged_at="2026-12-06T18:12:00Z",
            policy_epoch=1, approval=mb_ap, policy=base_pol,
        ).merged_lesson,
        state=LessonState.CONFLICTED,
    )
    mn_dig = compute_lesson_content_digest("Merged Q", "Body Q", narrow)
    m_res_ap = LessonApprovalEvidence(
        approval_id="ap-r7-mres", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r7-um", lesson_revision=1, content_digest=mn_dig,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    m_cnf_ap = replace(m_res_ap, approval_id="ap-r7-mcnf", action="lesson_confirm")
    q_m_pol = replace(base_pol, quarantined_digests=frozenset({mn_dig}))
    with pytest.raises(BrainError) as exc_qm:
        resolve_conflicted_lesson(
            m_conf, target_state=LessonState.ACTIVE, approval=m_res_ap, policy_epoch=1,
            recorded_at="2026-12-06T18:13:00Z", narrowed_applicability=narrow,
            policy=q_m_pol, merge_approval=mb_ap, confirm_approval=m_cnf_ap,
        )
    assert "ineligible_policy_quarantined" in str(exc_qm.value)
    assert (
        resolve_conflicted_lesson(
            m_conf, target_state=LessonState.ACTIVE, approval=m_res_ap, policy_epoch=1,
            recorded_at="2026-12-06T18:13:00Z", narrowed_applicability=narrow,
            policy=base_pol, merge_approval=mb_ap, confirm_approval=m_cnf_ap,
        ).lesson.state
        is LessonState.ACTIVE
    )


def test_r9_conflict_policy_none_and_dynamic_peer_recheck() -> None:
    """Codex #6 & #8 twins: policy=None fails closed and run_conflict_review detects newly admissible peers."""
    scope = ApplicabilityCondition(topic="pytest", os_families=("windows",))
    base_pol = _policy(jev_enabled=True)

    # 1. Codex #6: resolve_conflicted_lesson(..., ACTIVE, policy=None) & reactivate_from_suspended(..., policy=None)
    t_proof = _tool_proof(
        proof_id="tp-r9-cm", lesson_id="r9-cm-cand", task_id="tk-r9-cm",
        session_ref="sha256:" + ("a" * 64), scope=scope,
    )
    cand = _make_lesson(
        lesson_id="r9-cm-cand", repo_id="repo-alpha", l0="Clean pytest guidance",
        scope=scope, proofs=(t_proof,), state=LessonState.CONFLICTED,
    )
    res_ap = LessonApprovalEvidence(
        approval_id="ap-r9-res", store_id="store-sp5-main", owner_id="owner-dan", trust_generation=1,
        action="approve", lesson_id="r9-cm-cand", lesson_revision=1, content_digest=cand.content_digest,
        channel="passkey_uv", assurance="human_verified", actor="user:cli",
    )
    with pytest.raises(BrainError) as exc_res_none:
        resolve_conflicted_lesson(
            cand, target_state=LessonState.ACTIVE, approval=res_ap, policy_epoch=1,
            recorded_at="2026-12-06T22:00:00Z", expected_store_id="store-sp5-main",
            current_trust_generation=1, policy=None,
        )
    assert "ineligible_policy_unavailable" in str(exc_res_none.value)
    resolved = resolve_conflicted_lesson(
        cand, target_state=LessonState.ACTIVE, approval=res_ap, policy_epoch=1,
        recorded_at="2026-12-06T22:00:00Z", policy=base_pol,
    ).lesson
    assert resolved.state is LessonState.ACTIVE

    susp = replace(resolved, state=LessonState.SUSPENDED)
    with pytest.raises(BrainError) as exc_susp_none:
        reactivate_from_suspended(
            susp, active_lessons=(), approval=res_ap, policy_epoch=1,
            recorded_at="2026-12-06T22:01:00Z", expected_store_id="store-sp5-main",
            current_trust_generation=1, policy=None,
        )
    assert "ineligible_policy_unavailable" in str(exc_susp_none.value)
    assert reactivate_from_suspended(
        susp, active_lessons=(), approval=res_ap, policy_epoch=1,
        recorded_at="2026-12-06T22:01:00Z", policy=base_pol,
    ).lesson.state is LessonState.ACTIVE

    # 2. Codex #8: peer quarantine/tombstone removed under fixed (epoch, store_id, trust_generation)
    pending_cand = replace(cand, state=LessonState.PENDING_CONFLICT_CHECK, conflict_review_passed=False)
    peer1_p = _tool_proof(
        proof_id="tp-r9-p1", lesson_id="r9-peer-1", task_id="tk-p1", session_ref="sha256:" + ("b" * 64), scope=scope
    )
    peer1 = _make_lesson(
        lesson_id="r9-peer-1", repo_id="repo-alpha", l0="Peer one guidance",
        scope=scope, proofs=(peer1_p,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )
    peer2_p = _tool_proof(
        proof_id="tp-r9-p2", lesson_id="r9-peer-2", task_id="tk-p2", session_ref="sha256:" + ("c" * 64), scope=scope
    )
    peer2 = _make_lesson(
        lesson_id="r9-peer-2", repo_id="repo-alpha", l0="Peer two guidance",
        scope=scope, proofs=(peer2_p,), state=LessonState.ACTIVE, conflict_review_passed=True,
    )

    # (a) Zero-overlap branch: peer1 initially quarantined under init_pol, unquarantined on live_pol same epoch!
    calls_zero = [0]

    def _unquarantine_on_second() -> LessonEgressPolicy:
        calls_zero[0] += 1
        if calls_zero[0] == 1:
            return replace(base_pol, quarantined_digests=frozenset({peer1.content_digest}))
        return base_pol

    zero_res, zero_tr = run_conflict_review(
        pending_cand, (peer1,), policy=base_pol, policy_provider=_unquarantine_on_second
    )
    assert zero_tr is None and zero_res.passed is False
    assert zero_res.reason_code == "rules_overlap_policy_peers_changed"
    assert zero_res.overlapping_lesson_ids == ("r9-peer-1",)

    # (b) Jev-cleared branch: peer2 initially tombstoned, tombstone removed right before final pre-activation check!
    calls_jev = [0]

    def _untombstone_before_final() -> LessonEgressPolicy:
        calls_jev[0] += 1
        if calls_jev[0] <= 2:
            return replace(base_pol, tombstoned_holders=frozenset({("lesson", "r9-peer-2")}))
        return base_pol

    checker = FakeConflictChecker(
        verdicts=[JevConflictVerdict(status="ok", conflicts=False, confidence=0.95, invocation_id="inv-p1")]
    )
    jev_res, jev_tr = run_conflict_review(
        pending_cand, (peer1, peer2), policy=base_pol, conflict_checker=checker,
        policy_provider=_untombstone_before_final,
    )
    assert jev_tr is None and jev_res.passed is False
    assert jev_res.reason_code == "rules_overlap_policy_peers_changed"
    assert set(jev_res.overlapping_lesson_ids) == {"r9-peer-1", "r9-peer-2"}

    # Positive twin: static overlapping clear passes cleanly
    ok_checker = FakeConflictChecker(
        verdicts=[JevConflictVerdict(status="ok", conflicts=False, confidence=0.95, invocation_id="inv-ok")]
    )
    ok_res, ok_tr = run_conflict_review(
        pending_cand, (peer1,), policy=base_pol, conflict_checker=ok_checker, policy_provider=lambda: base_pol
    )
    assert ok_tr is not None and ok_res.passed is True and ok_res.resulting_state is LessonState.ACTIVE

