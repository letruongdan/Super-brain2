"""SP4-2 oracle: provenance filtering, outbound canonical bytes, pre-send/retry recheck, and fallback.

Scope: explicit ``fixture`` suite until SP3 skill store/usage/pin APIs and SP4-1/SP4-3
daemon orchestration integrate.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§7.2, §7.4, §8.10, §14.2, §20 cases 88-89, 98)
- docs/notes/2026-12-05-sp4-0-o9-and-decisions.md (§3 proposals #1-#4, §4)
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from superbrain.core.canonical import digest_bytes
from superbrain.core.kernel import LineageRef, ObjectRef, RepoPolicy
from superbrain.domain.improvement.review_input import (
    MAX_REVIEW_OUTBOUND_BYTES,
    ExclusionReason,
    NewRecipientApproval,
    ReviewSendBranch,
    ReviewSourceKind,
    SelectedReviewItem,
    build_skill_review_fallback,
    compute_review_window_digest,
    execute_prepared_review,
    prepare_review_job,
    recheck_before_send,
)
from superbrain.ports.continuity import ExposureEvidence, SessionState
from superbrain.ports.skill_review import ReviewReceiptKind
from tests.support.sp4_review_input_fixtures import (
    ACCOUNT_PRIMARY,
    ACCOUNT_SECONDARY,
    BASE_TIME,
    CHECKOUT_ID,
    FIXTURE_SCOPE_LABEL,
    MODEL_ALT,
    OTHER_CHECKOUT_ID,
    OTHER_OWNER_ID,
    OTHER_REPO_ID,
    OTHER_TASK_ID,
    OWNER_ID,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENROUTER,
    REPO_EGRESS_OFF_ID,
    REPO_ID,
    SESSION_REF_A,
    SESSION_REF_B,
    TASK_ID,
    FakeSendPointRunner,
    build_dataset_1_resend,
    build_dataset_2_new_recipient,
    build_dataset_3_missing_target_or_zero_eligible,
    build_exclusion_matrix_dataset,
    contains_any_forbidden_marker,
    expected_outbound_bytes,
    make_candidate,
    make_fingerprint,
    make_host_receipt,
    make_live_context,
    make_profile,
    make_run_request,
)


def _assert_no_internal_metadata(captured_bytes: bytes, items_source_refs: list[object]) -> None:
    ref_strings: list[str] = []
    for ref in items_source_refs:
        ref_id = getattr(ref, "id", "")
        ref_digest = getattr(ref, "digest", "")
        if ref_id:
            ref_strings.append(str(ref_id))
        if ref_digest:
            ref_strings.append(str(ref_digest))
    forbidden = [
        TASK_ID,
        SESSION_REF_A,
        SESSION_REF_B,
        OWNER_ID,
        REPO_ID,
        REPO_EGRESS_OFF_ID,
        CHECKOUT_ID,
        "seg-01",
        "seg-src-01",
        "mcall-",
        "served-rcpt-",
        "read-ack-",
        "rcpt-",
        "lineage",
        "source_ref",
        "internal_receipt",
        *ref_strings,
    ]
    leaked = contains_any_forbidden_marker(captured_bytes, forbidden)
    assert leaked == [], f"internal metadata leaked into outbound payload: {leaked}"


def test_resend_requires_exact_recipient_and_exposure(tmp_path: Path) -> None:
    """§8.10 / §14.2 / case 89: Dataset 1 resend requires exact verified recipient and sent_to_recipient exposure."""
    assert FIXTURE_SCOPE_LABEL == "fixture"
    ctx, _store, items, expected_bytes = build_dataset_1_resend()
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    assert prep.fallback is None
    assert prep.exclusions == ()
    assert prep.job.internal_metadata.branch is ReviewSendBranch.RESEND
    assert prep.job.outbound_payload.canonical_bytes == expected_bytes

    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)
    outcome = execute_prepared_review(job=prep.job, live=ctx, runner=runner, request_template=req)
    assert outcome.invoked is True
    assert runner.invocation_count == 1
    assert runner.calls[0].captured_bytes == expected_bytes
    _assert_no_internal_metadata(runner.calls[0].captured_bytes, [item.source_ref for item in items])

    # Negative twin 1: changing account or model_config without approval is NOT a valid resend (0 invocations).
    different_account = make_profile(account_digest=ACCOUNT_SECONDARY)
    ctx_diff_acct, _ = make_live_context(
        target_profile=different_account,
        current_fingerprint=make_fingerprint(profile=different_account),
    )
    prep_diff = prepare_review_job(live=ctx_diff_acct, candidates=items)
    assert prep_diff.job is None
    assert prep_diff.fallback is not None
    assert prep_diff.fallback.reason == "no_eligible_recipient"
    assert all(e.reason is ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED for e in prep_diff.exclusions)
    assert runner.invocation_count == 1

    # Negative twin 2: same verified recipient but only local_only / unknown exposure -> 0 invocations.
    local_only_items = [
        make_candidate(
            item_id="only-local",
            sequence=1,
            recorded_at="2026-12-06T09:10:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "Never sent to provider"},
            profile=ctx.target_profile,
            channel_kind="local_capture",
            attach_exchange=False,
            declared_exposure=ExposureEvidence.LOCAL_ONLY,
        ),
        make_candidate(
            item_id="forged-client-claim",
            sequence=2,
            recorded_at="2026-12-06T09:12:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "Client lied about exposure"},
            profile=ctx.target_profile,
            channel_kind="model_io",
            completed_exchange=False,
            declared_exposure=ExposureEvidence.SENT_TO_RECIPIENT,
        ),
    ]
    prep_unexposed = prepare_review_job(live=ctx, candidates=local_only_items)
    assert prep_unexposed.job is None
    assert [e.reason for e in prep_unexposed.exclusions] == [
        ExclusionReason.LOCAL_ONLY_EXPOSURE,
        ExclusionReason.UNKNOWN_EXPOSURE,
    ]
    assert runner.invocation_count == 1


def test_approved_new_recipient_filters_each_source_lineage(tmp_path: Path) -> None:
    """§8.10 / §14.2 / case 89: Dataset 2 approved new recipient checks exact approval & per-source egress."""
    ctx, store, items, expected_bytes = build_dataset_2_new_recipient()
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    assert prep.job.internal_metadata.branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT
    assert [(e.item_id, e.reason) for e in prep.exclusions] == [
        ("blocked-egress-item", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE)
    ]

    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)
    outcome = execute_prepared_review(job=prep.job, live=ctx, runner=runner, request_template=req)
    assert outcome.invoked is True
    assert runner.invocation_count == 1
    assert runner.calls[0].captured_bytes == expected_bytes
    assert b"PRIVATE_REPO_SECRET_TRACE_EXCLUDED" not in runner.calls[0].captured_bytes
    _assert_no_internal_metadata(runner.calls[0].captured_bytes, [item.source_ref for item in items])

    # Incomplete source profile ("unknown" account or provider) is excluded even with approved target B.
    incomplete_src_item = make_candidate(
        item_id="incomplete-src",
        sequence=5,
        recorded_at="2026-12-06T09:19:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "UNKNOWN_SOURCE_PROFILE_EXCLUDED"},
        profile=make_profile(provider_endpoint_digest=PROVIDER_OPENROUTER, account_digest="unknown"),
        segment_id="seg-unk-src",
    )
    # Unknown lineage item is treated conservatively as provider_egress=False -> excluded on new recipient.
    unknown_lineage_item = make_candidate(
        item_id="unknown-lineage",
        sequence=6,
        recorded_at="2026-12-06T09:19:30Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "UNKNOWN_LINEAGE_EXCLUDED"},
        profile=make_profile(provider_endpoint_digest=PROVIDER_OPENROUTER, account_digest=ACCOUNT_PRIMARY),
        segment_id="seg-unk-lin",
        unknown_lineage=True,
    )
    prep_with_extra = prepare_review_job(
        live=ctx,
        candidates=[*items, incomplete_src_item, unknown_lineage_item],
    )
    assert prep_with_extra.job is not None
    assert [(e.item_id, e.reason) for e in prep_with_extra.exclusions] == [
        ("blocked-egress-item", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
        ("incomplete-src", ExclusionReason.INCOMPLETE_SOURCE_PROFILE),
        ("unknown-lineage", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
    ]
    assert prep_with_extra.job.outbound_payload.canonical_bytes == expected_bytes

    # Approval for a DIFFERENT repo or DIFFERENT target account/provider does NOT authorize target_profile.
    store.approvals.clear()
    store.approvals.append(
        NewRecipientApproval(
            approval_id="appr-wrong-repo",
            owner_id=OWNER_ID,
            repo_id=OTHER_REPO_ID,
            target_profile=ctx.target_profile,
        )
    )
    store.approvals.append(
        NewRecipientApproval(
            approval_id="appr-wrong-provider",
            owner_id=OWNER_ID,
            repo_id=REPO_ID,
            target_profile=make_profile(provider_endpoint_digest=PROVIDER_OPENROUTER, account_digest=ACCOUNT_SECONDARY),
        )
    )
    prep_unapproved = prepare_review_job(live=ctx, candidates=[items[0]])
    assert prep_unapproved.job is None
    assert [(e.item_id, e.reason) for e in prep_unapproved.exclusions] == [
        ("eligible-turn", ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED)
    ]

    # Expired (including exact expiry boundary now == expires_at) or revoked approval fails closed.
    for exp_delta in (timedelta(seconds=0), timedelta(seconds=-1)):
        store.approvals.clear()
        store.approvals.append(
            NewRecipientApproval(
                approval_id="appr-expired",
                owner_id=OWNER_ID,
                repo_id=REPO_ID,
                target_profile=ctx.target_profile,
                approved=True,
                revoked=False,
                expires_at=(BASE_TIME + exp_delta).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )
        prep_expired_appr = prepare_review_job(live=ctx, candidates=[items[0]])
        assert prep_expired_appr.job is None
        assert prep_expired_appr.exclusions[0].reason is ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED


def test_exclusion_matrix_and_positive_twin_capture_exact_bytes(tmp_path: Path) -> None:
    """§8.10 / §14.2 / case 89: full exclusion matrix from one dataset + positive twin exact bytes."""
    ctx, store, items, expected_bytes = build_exclusion_matrix_dataset()
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    assert prep.fallback is None
    assert [(s.candidate.item_id, s.branch) for s in prep.job.selected_items] == [
        ("valid-turn", ReviewSendBranch.RESEND),
        ("valid-obs", ReviewSendBranch.RESEND),
    ]
    assert {e.item_id: e.reason for e in prep.exclusions} == {
        "excl-cross-session": ExclusionReason.CROSS_SESSION_EVENT,
        "excl-account-switch": ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED,
        "excl-egress-off-switch": ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED,
        "excl-digest-mismatch": ExclusionReason.DIGEST_MISMATCH,
        "excl-after-last-call": ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL,
        "excl-local-only": ExclusionReason.LOCAL_ONLY_EXPOSURE,
        "excl-unknown-send": ExclusionReason.UNKNOWN_EXPOSURE,
        "excl-brain-patch": ExclusionReason.BRAIN_ONLY_HANDOFF_PATCH,
        "excl-derived-ref": ExclusionReason.DERIVED_FIELD_CARRYING_REF,
        "excl-smuggled-ref": ExclusionReason.DERIVED_FIELD_CARRYING_REF,
    }

    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)
    outcome = execute_prepared_review(job=prep.job, live=ctx, runner=runner, request_template=req)
    assert outcome.invoked is True
    assert runner.invocation_count == 1
    captured = runner.calls[0].captured_bytes
    assert captured == expected_bytes

    forbidden_excluded = [
        "FORBIDDEN_CROSS_SESSION_A_BYTES",
        "FORBIDDEN_ACCOUNT_SWITCH_BYTES",
        "FORBIDDEN_EGRESS_OFF_SWITCH_BYTES",
        "FORBIDDEN_DIGEST_MISMATCH_BYTES",
        "FORBIDDEN_AFTER_LAST_MODEL_CALL",
        "FORBIDDEN_LOCAL_ONLY_BYTES",
        "FORBIDDEN_UNKNOWN_SEND_BYTES",
        "FORBIDDEN_BRAIN_ONLY_HANDOFF_PATCH",
        "FORBIDDEN_DERIVED_FIELD",
        "FORBIDDEN_SMUGGLED_REF",
    ]
    assert contains_any_forbidden_marker(captured, forbidden_excluded) == []
    _assert_no_internal_metadata(captured, [item.source_ref for item in items])

    # Same dataset with exact new-recipient approval for target_profile:
    # eligible switched-account item now sends alongside valid resend items, while
    # forbidden lineage source (provider_egress off) is excluded!
    store.approvals.append(
        NewRecipientApproval(
            approval_id="appr-same-data-new-recipient",
            owner_id=OWNER_ID,
            repo_id=REPO_ID,
            target_profile=ctx.target_profile,
        )
    )
    prep_approved = prepare_review_job(live=ctx, candidates=items)
    assert prep_approved.job is not None
    assert prep_approved.job.internal_metadata.branch is ReviewSendBranch.APPROVED_NEW_RECIPIENT
    assert [(s.candidate.item_id, s.branch) for s in prep_approved.job.selected_items] == [
        ("valid-turn", ReviewSendBranch.RESEND),
        ("excl-account-switch", ReviewSendBranch.APPROVED_NEW_RECIPIENT),
        ("valid-obs", ReviewSendBranch.RESEND),
    ]
    assert {e.item_id: e.reason for e in prep_approved.exclusions}["excl-egress-off-switch"] is (
        ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    )
    outcome_approved = execute_prepared_review(job=prep_approved.job, live=ctx, runner=runner, request_template=req)
    assert outcome_approved.invoked is True
    assert runner.invocation_count == 2
    expected_approved_bytes = expected_outbound_bytes(
        [
            {
                "content_kind": "filtered_turn",
                "summary_kind": "user_correction",
                "content": {"role": "user", "text": "Valid correction turn that must send."},
            },
            {
                "content_kind": "filtered_turn",
                "summary_kind": "assistant",
                "content": {"text": "FORBIDDEN_ACCOUNT_SWITCH_BYTES"},
            },
            {
                "content_kind": "observed_handoff_item",
                "summary_kind": "command_exit",
                "content": {"command": "pytest -q tests/integration/test_sp4_review_input.py", "exit_code": 0},
            },
        ]
    )
    assert runner.calls[1].captured_bytes == expected_approved_bytes
    assert b"FORBIDDEN_EGRESS_OFF_SWITCH_BYTES" not in runner.calls[1].captured_bytes


def test_runner_drift_before_send_does_not_spawn(tmp_path: Path) -> None:
    """§8.10 / §17.3 / §20 cases 88, 98: mutating conditions between prep and send/retry yields 0 spawns."""
    ctx, store, resend_items, _ = build_dataset_1_resend()
    # Add a second readable valid item plus foreign-binding & unreadable decoys for fallback verification.
    readable_item_2 = make_candidate(
        item_id="turn-extra-readable",
        sequence=6,
        recorded_at="2026-12-06T09:22:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": "Second readable item in same binding."},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    wrong_owner = make_candidate(
        item_id="wrong-owner",
        sequence=7,
        recorded_at="2026-12-06T09:23:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "wrong owner"},
        owner_id=OTHER_OWNER_ID,
    )
    wrong_repo = make_candidate(
        item_id="wrong-repo",
        sequence=8,
        recorded_at="2026-12-06T09:24:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "wrong repo"},
        repo_id=OTHER_REPO_ID,
    )
    wrong_checkout = make_candidate(
        item_id="wrong-checkout",
        sequence=9,
        recorded_at="2026-12-06T09:25:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "wrong checkout"},
        checkout_id=OTHER_CHECKOUT_ID,
    )
    wrong_task = make_candidate(
        item_id="wrong-task",
        sequence=10,
        recorded_at="2026-12-06T09:26:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "wrong task"},
        task_id=OTHER_TASK_ID,
    )

    all_candidates = [*resend_items, readable_item_2, wrong_owner, wrong_repo, wrong_checkout, wrong_task]
    prep = prepare_review_job(live=ctx, candidates=[*resend_items, readable_item_2])
    assert prep.job is not None
    job = prep.job
    req = make_run_request(tmp_path)

    # 1. Profile fingerprint drift before send -> 0 spawns, skill_review_pending
    runner = FakeSendPointRunner()
    drifted_fp = replace(ctx.current_fingerprint, profile_config_digest=digest_bytes(b"drifted-config"))
    ctx_drifted = replace(ctx, current_fingerprint=drifted_fp)
    out_drift = execute_prepared_review(
        job=job, live=ctx_drifted, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_drift.invoked is False
    assert runner.invocation_count == 0
    assert out_drift.fallback is not None
    assert out_drift.fallback.reason == "profile_unverified"
    assert out_drift.fallback.material_refs == (
        resend_items[1].source_ref,
        resend_items[0].source_ref,
        readable_item_2.source_ref,
    )

    # 2. Fixture receipt passed to live send recheck -> 0 spawns
    fixture_rcpt = make_host_receipt(
        fingerprint=ctx.current_fingerprint,
        receipt_kind=ReviewReceiptKind.FIXTURE,
    )
    out_fixture = execute_prepared_review(
        job=job,
        live=replace(ctx, host_receipt=fixture_rcpt),
        runner=runner,
        request_template=req,
        fallback_candidates=all_candidates,
    )
    assert out_fixture.invoked is False
    assert runner.invocation_count == 0
    assert out_fixture.fallback is not None
    assert out_fixture.fallback.reason == "profile_unverified"

    # 3. Revoke read ACL on one prepared item before send -> 0 spawns, fallback keeps ONLY still-readable refs
    acl_revoked_id = resend_items[0].source_ref.id  # obs-2
    store.denied_acl_sources.add((ctx.principal.principal_id, acl_revoked_id))
    out_acl = execute_prepared_review(
        job=job, live=ctx, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_acl.invoked is False
    assert runner.invocation_count == 0
    assert out_acl.fallback is not None
    assert out_acl.fallback.reason == "source_unavailable"
    assert out_acl.fallback.material_refs == (resend_items[1].source_ref, readable_item_2.source_ref)
    store.denied_acl_sources.clear()

    # 4. Quarantine one prepared item before send -> 0 spawns, fallback excludes quarantined ref
    quarantined_digest = resend_items[1].source_ref.digest  # turn-1
    store.quarantined_digests.add(quarantined_digest)
    out_quar = execute_prepared_review(
        job=job, live=ctx, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_quar.invoked is False
    assert runner.invocation_count == 0
    assert out_quar.fallback is not None
    assert out_quar.fallback.reason == "source_unavailable"
    assert out_quar.fallback.material_refs == (resend_items[0].source_ref, readable_item_2.source_ref)
    store.quarantined_digests.clear()

    # 4b. Tombstone one prepared item before send -> 0 spawns, fallback excludes tombstoned ref
    tomb_id = resend_items[0].source_ref.id
    store.tombstoned_holders.add(("event", tomb_id))
    out_tomb = execute_prepared_review(
        job=job, live=ctx, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_tomb.invoked is False
    assert runner.invocation_count == 0
    assert out_tomb.fallback is not None
    assert out_tomb.fallback.reason == "source_unavailable"
    assert out_tomb.fallback.material_refs == (resend_items[1].source_ref, readable_item_2.source_ref)
    store.tombstoned_holders.clear()

    # 5. Disable post_session_review -> 0 spawns, skill_review_pending with readable material_refs
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], post_session_review_enabled=False)
    out_post_off = execute_prepared_review(
        job=job, live=ctx, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_post_off.invoked is False
    assert runner.invocation_count == 0
    assert out_post_off.fallback is not None
    assert out_post_off.fallback.reason == "post_session_review_disabled"
    assert out_post_off.fallback.material_refs == (
        resend_items[1].source_ref,
        resend_items[0].source_ref,
        readable_item_2.source_ref,
    )
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], post_session_review_enabled=True)

    # 6. Disable manual_submission -> 0 spawns, blocked_by_policy with material_refs ABSENT
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], manual_submission_enabled=False)
    out_manual_off = execute_prepared_review(
        job=job, live=ctx, runner=runner, request_template=req, fallback_candidates=all_candidates
    )
    assert out_manual_off.invoked is False
    assert runner.invocation_count == 0
    assert out_manual_off.fallback is not None
    assert out_manual_off.fallback.reason == "blocked_by_policy"
    assert out_manual_off.fallback.material_refs is None
    assert out_manual_off.fallback.requires_agent_submission is False
    fallback_dict = out_manual_off.fallback.to_dict()
    assert fallback_dict["reason"] == "blocked_by_policy"
    assert "material_refs" not in fallback_dict
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], manual_submission_enabled=True)

    # 7. Agent already submitted skill OR success marker set -> 0 spawns, discarded, no pending fallback
    out_submitted = execute_prepared_review(
        job=job,
        live=replace(ctx, agent_submitted_skill=True),
        runner=runner,
        request_template=req,
        fallback_candidates=all_candidates,
    )
    assert out_submitted.invoked is False
    assert out_submitted.gate_outcome.discarded is True
    assert out_submitted.fallback is None
    assert runner.invocation_count == 0

    out_marked = execute_prepared_review(
        job=job,
        live=replace(ctx, review_success_marker_set=True),
        runner=runner,
        request_template=req,
        fallback_candidates=all_candidates,
    )
    assert out_marked.invoked is False
    assert out_marked.gate_outcome.discarded is True
    assert out_marked.fallback is None
    assert runner.invocation_count == 0

    # 8. Retry recheck: attempt 1 succeeds/runs, then new-recipient approval revoked before retry -> 0 retry spawns
    ctx2, store2, items2, _ = build_dataset_2_new_recipient()
    prep2 = prepare_review_job(live=ctx2, candidates=items2)
    assert prep2.job is not None
    retry_runner = FakeSendPointRunner(exit_code=1)
    first_try = execute_prepared_review(job=prep2.job, live=ctx2, runner=retry_runner, request_template=req)
    assert first_try.invoked is True
    assert retry_runner.invocation_count == 1

    # Revoke approval before retry attempt 2 -> 0 retry spawns.
    store2.approvals[0] = replace(store2.approvals[0], revoked=True)
    second_try = execute_prepared_review(job=prep2.job, live=ctx2, runner=retry_runner, request_template=req)
    assert second_try.invoked is False
    assert retry_runner.invocation_count == 1
    assert second_try.fallback is not None
    assert second_try.fallback.reason == "source_unavailable"

    # M4: Disable lineage provider_egress_enabled (with active approval) before retry attempt 2 -> 0 retry spawns.
    ctx2_egress, store2_egress, items2_egress, _ = build_dataset_2_new_recipient()
    prep2_egress = prepare_review_job(live=ctx2_egress, candidates=items2_egress)
    assert prep2_egress.job is not None
    egress_retry_runner = FakeSendPointRunner(exit_code=1)
    assert execute_prepared_review(
        job=prep2_egress.job, live=ctx2_egress, runner=egress_retry_runner, request_template=req
    ).invoked is True
    store2_egress.repo_policies[REPO_ID] = replace(store2_egress.repo_policies[REPO_ID], provider_egress_enabled=False)
    second_try_egress = execute_prepared_review(
        job=prep2_egress.job, live=ctx2_egress, runner=egress_retry_runner, request_template=req
    )
    assert second_try_egress.invoked is False
    assert egress_retry_runner.invocation_count == 1
    assert second_try_egress.fallback is not None
    assert second_try_egress.fallback.reason == "source_unavailable"


def test_missing_target_profile_and_zero_eligible_fallback_contract(tmp_path: Path) -> None:
    """§8.10 / §14.2: Dataset 3 unknown target profile, zero eligible items, active session, quota/cap fallbacks."""
    ctx_unk, store_unk, candidates = build_dataset_3_missing_target_or_zero_eligible()
    prep = prepare_review_job(live=ctx_unk, candidates=candidates)
    assert prep.job is None
    assert prep.blocked_reason == "profile_unverified"
    assert prep.fallback is not None
    assert prep.fallback.degraded_code == "skill_review_pending"
    assert prep.fallback.reason == "profile_unverified"
    # Only readable material_ref from exact binding (excludes foreign_task_item)
    assert prep.fallback.material_refs == (candidates[0].source_ref,)
    rendered = prep.fallback.to_dict()
    assert rendered["task_id"] == TASK_ID
    assert rendered["session_ref"] == SESSION_REF_B
    assert rendered["source_window_digest"] == prep.window_digest
    assert len(rendered["material_refs"]) == 1  # type: ignore[arg-type]

    # 1b. Unknown provider or account alone also blocks target profile fail-closed.
    _ = PROVIDER_ANTHROPIC
    for bad_profile in (
        make_profile(harness_id="unknown"),
        make_profile(provider_endpoint_digest="unknown"),
        make_profile(model_config_digest="unknown"),
        make_profile(account_digest="unknown"),
    ):
        ctx_bad, _ = make_live_context(
            target_profile=bad_profile,
            current_fingerprint=make_fingerprint(profile=bad_profile),
        )
        res_bad = prepare_review_job(live=ctx_bad, candidates=candidates)
        assert res_bad.job is None
        assert res_bad.blocked_reason == "profile_unverified"

    # Active session cannot run post-session review.
    ctx_active, _ = make_live_context(session_state=SessionState.ACTIVE)
    prep_active = prepare_review_job(live=ctx_active, candidates=candidates)
    assert prep_active.job is None
    assert prep_active.blocked_reason == "session_still_active"

    # Quota exhausted / accounting locked -> 0 invocations and exact fallback reason.
    ctx_ok, _store_ok, items_ok, _ = build_dataset_1_resend()
    prep_ok = prepare_review_job(live=ctx_ok, candidates=items_ok)
    assert prep_ok.job is not None
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    out_quota = execute_prepared_review(
        job=prep_ok.job,
        live=replace(ctx_ok, quota_remaining=0),
        runner=runner,
        request_template=req,
    )
    assert out_quota.invoked is False
    assert out_quota.fallback is not None
    assert out_quota.fallback.reason == "quota_exhausted"

    out_acct = execute_prepared_review(
        job=prep_ok.job,
        live=replace(ctx_ok, accounting_locked=True),
        runner=runner,
        request_template=req,
    )
    assert out_acct.invoked is False
    assert out_acct.fallback is not None
    assert out_acct.fallback.reason == "accounting_locked"
    assert runner.invocation_count == 0

    # Oversize outbound payload (> 32 KiB) fails closed with input_too_large and 0 invocations.
    big_text = "X" * (MAX_REVIEW_OUTBOUND_BYTES + 1024)
    big_item = make_candidate(
        item_id="oversize-item",
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": big_text},
        profile=ctx_ok.target_profile,
        segment_id="seg-01",
    )
    prep_big = prepare_review_job(live=ctx_ok, candidates=[big_item])
    assert prep_big.job is None
    assert prep_big.blocked_reason == "input_too_large"
    assert prep_big.fallback is not None
    assert prep_big.fallback.reason == "input_too_large"

    # Direct fallback builder when manual_submission=False strips material_refs completely.
    store_unk.repo_policies[REPO_ID] = RepoPolicy(
        repo_id=REPO_ID,
        owner_id=OWNER_ID,
        provider_egress_enabled=False,
        manual_submission_enabled=False,
        post_session_review_enabled=False,
    )
    gate_manual_off = recheck_before_send(job=prep_ok.job, live=replace(ctx_ok, policy_view=store_unk))
    assert gate_manual_off.allowed_to_send is False
    assert gate_manual_off.fallback is not None
    assert gate_manual_off.fallback.reason == "blocked_by_policy"
    assert "material_refs" not in gate_manual_off.fallback.to_dict()

    fb_manual_off = build_skill_review_fallback(
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        source_window_digest=digest_bytes(b"window"),
        reason="profile_unverified",
        manual_submission_enabled=False,
        principal=ctx_ok.principal,
        candidates=candidates,
        policy_view=store_unk,
    )
    assert fb_manual_off.reason == "blocked_by_policy"
    assert fb_manual_off.material_refs is None
    assert json.loads(json.dumps(fb_manual_off.to_dict())).get("material_refs") is None
    assert "material_refs" not in fb_manual_off.to_dict()

    # Check expected outbound helper sanity
    assert expected_outbound_bytes([]) != b""


def test_model_exchange_binding_checked_at_prepare_and_retry(tmp_path: Path) -> None:
    """F1 (Lens 8 + Lens 10): ModelExchangeProof must match source segment_id and full recipient segment_key."""
    ctx, _store, base_items, expected_bytes = build_dataset_1_resend()
    primary = ctx.target_profile
    bad_items = [
        make_candidate(
            item_id="mx-other-seg",
            sequence=6,
            recorded_at="2026-12-06T09:21:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "FORBIDDEN_MX_OTHER_SEG"},
            profile=primary,
            segment_id="seg-01",
            exchange_segment_id="seg-other-09",
        ),
        make_candidate(
            item_id="mx-diff-acct",
            sequence=7,
            recorded_at="2026-12-06T09:22:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "FORBIDDEN_MX_DIFF_ACCT"},
            profile=primary,
            segment_id="seg-01",
            exchange_profile=make_profile(account_digest=ACCOUNT_SECONDARY),
        ),
        make_candidate(
            item_id="mx-diff-model",
            sequence=8,
            recorded_at="2026-12-06T09:23:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "FORBIDDEN_MX_DIFF_MODEL"},
            profile=primary,
            segment_id="seg-01",
            exchange_profile=make_profile(model_config_digest=MODEL_ALT),
        ),
        make_candidate(
            item_id="mx-incomplete",
            sequence=9,
            recorded_at="2026-12-06T09:24:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"text": "FORBIDDEN_MX_INCOMPLETE"},
            profile=primary,
            segment_id="seg-01",
            exchange_profile=make_profile(account_digest="unknown"),
        ),
    ]
    prep = prepare_review_job(live=ctx, candidates=[*base_items, *bad_items])
    assert prep.job is not None
    assert [(e.item_id, e.reason) for e in prep.exclusions] == [
        ("mx-other-seg", ExclusionReason.UNKNOWN_EXPOSURE),
        ("mx-diff-acct", ExclusionReason.UNKNOWN_EXPOSURE),
        ("mx-diff-model", ExclusionReason.UNKNOWN_EXPOSURE),
        ("mx-incomplete", ExclusionReason.UNKNOWN_EXPOSURE),
    ]
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)
    assert execute_prepared_review(job=prep.job, live=ctx, runner=runner, request_template=req).invoked is True
    assert runner.calls[0].captured_bytes == expected_bytes

    # Retry/recheck_before_send also refuses each malformed proof with 0 spawns and source_unavailable.
    for bad in bad_items:
        single_prep = prepare_review_job(live=ctx, candidates=[base_items[0]])
        assert single_prep.job is not None
        assert bad.model_exchange is not None
        tampered_cand = replace(single_prep.job.selected_items[0].candidate, model_exchange=bad.model_exchange)
        tampered_job = replace(
            single_prep.job,
            selected_items=(SelectedReviewItem(tampered_cand, ReviewSendBranch.RESEND),),
        )
        gate_out = execute_prepared_review(job=tampered_job, live=ctx, runner=runner, request_template=req)
        assert gate_out.invoked is False
        assert gate_out.fallback is not None
        assert gate_out.fallback.reason == "source_unavailable"
    assert runner.invocation_count == 1


def test_discard_authority_and_lineage_acl_guards_unshadowed(tmp_path: Path) -> None:
    """F2 (Lens 6 + 10): discard gates, mismatched approval, cross-owner lineage repo, and lineage ACL."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    prep_ok = prepare_review_job(live=ctx, candidates=items)
    assert prep_ok.job is not None
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    # 1. has_review_material=False -> discarded ("no_review_material") at both prepare and retry
    ctx_no_mat = replace(ctx, has_review_material=False)
    prep_no_mat = prepare_review_job(live=ctx_no_mat, candidates=items)
    assert (prep_no_mat.job, prep_no_mat.blocked_reason, prep_no_mat.fallback) == (None, "no_review_material", None)
    retry_no_mat = execute_prepared_review(job=prep_ok.job, live=ctx_no_mat, runner=runner, request_template=req)
    assert (retry_no_mat.invoked, retry_no_mat.gate_outcome.discarded, retry_no_mat.gate_outcome.blocked_reason) == (
        False, True, "no_review_material"
    )

    # 2. history_unknown_marker_set=True -> discarded ("skill_review_history_unknown") at both prepare and retry
    ctx_hist_unk = replace(ctx, history_unknown_marker_set=True)
    prep_hist_unk = prepare_review_job(live=ctx_hist_unk, candidates=items)
    assert (prep_hist_unk.job, prep_hist_unk.blocked_reason, prep_hist_unk.fallback) == (
        None, "skill_review_history_unknown", None
    )
    retry_hist_unk = execute_prepared_review(job=prep_ok.job, live=ctx_hist_unk, runner=runner, request_template=req)
    assert (retry_hist_unk.invoked, retry_hist_unk.gate_outcome.discarded,
            retry_hist_unk.gate_outcome.blocked_reason) == (False, True, "skill_review_history_unknown")

    # 3. SessionRecord binding/principal mismatch -> discarded ("binding_mismatch") at prepare and retry
    for sr_override in (
        replace(ctx.session_record, session_ref=SESSION_REF_A),
        replace(ctx.session_record, repo_id=OTHER_REPO_ID),
        replace(ctx.session_record, checkout_id=OTHER_CHECKOUT_ID),
        replace(ctx.session_record, principal_id="prin-foreign-99"),
    ):
        ctx_sr_bad = replace(ctx, session_record=sr_override)
        prep_sr = prepare_review_job(live=ctx_sr_bad, candidates=items)
        assert (prep_sr.job, prep_sr.blocked_reason, prep_sr.fallback) == (None, "binding_mismatch", None)
        retry_sr = execute_prepared_review(job=prep_ok.job, live=ctx_sr_bad, runner=runner, request_template=req)
        assert (retry_sr.invoked, retry_sr.gate_outcome.discarded, retry_sr.gate_outcome.blocked_reason) == (
            False, True, "binding_mismatch"
        )

    # 4. Unfiltered approval store returning wrong-owner or wrong-repo approval is rejected at prepare and retry
    ctx2, store2, items2, _ = build_dataset_2_new_recipient()
    prep2 = prepare_review_job(live=ctx2, candidates=items2)
    assert prep2.job is not None
    for bad_appr in (
        NewRecipientApproval("appr-wrong-owner", OTHER_OWNER_ID, REPO_ID, ctx2.target_profile),
        NewRecipientApproval("appr-wrong-repo", OWNER_ID, OTHER_REPO_ID, ctx2.target_profile),
    ):
        store2.unfiltered_approval_override = bad_appr
        prep_bad_appr = prepare_review_job(live=ctx2, candidates=[items2[0]])
        assert [(e.item_id, e.reason) for e in prep_bad_appr.exclusions] == [
            ("eligible-turn", ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED)
        ]
        retry_bad_appr = execute_prepared_review(job=prep2.job, live=ctx2, runner=runner, request_template=req)
        assert (retry_bad_appr.invoked, retry_bad_appr.fallback.reason if retry_bad_appr.fallback else None) == (
            False, "source_unavailable"
        )
    store2.unfiltered_approval_override = None

    # 5. Cross-owner lineage repo (ACL passes for OWNER_ID, RepoPolicy owner_id is OTHER_OWNER_ID, egress=True)
    foreign_egress_repo = "repo-owner-mismatch-egress-on"
    store2.repo_policies[foreign_egress_repo] = RepoPolicy(
        repo_id=foreign_egress_repo,
        owner_id=OTHER_OWNER_ID,
        provider_egress_enabled=True,
    )
    cross_owner_ref = ObjectRef(kind="lesson", id="lesson-cross-owner", revision=1, digest=digest_bytes(b"co"))
    cross_owner_item = make_candidate(
        item_id="cross-owner-lineage",
        sequence=5,
        recorded_at="2026-12-06T09:19:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "CROSS_OWNER_LINEAGE_EXCLUDED"},
        profile=items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile,
        segment_id="seg-src-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=foreign_egress_repo, source=cross_owner_ref),),
    )
    prep_cross = prepare_review_job(live=ctx2, candidates=[items2[0], cross_owner_item])
    assert prep_cross.job is not None
    assert {e.item_id: e.reason for e in prep_cross.exclusions} == {
        "cross-owner-lineage": ExclusionReason.FORBIDDEN_LINEAGE_SOURCE
    }
    prep_cross_only = prepare_review_job(live=ctx2, candidates=[cross_owner_item])
    assert prep_cross_only.job is None
    # Also test cross-owner lineage fail on retry when repo owner changes after prepare
    prep_retry_owner = prepare_review_job(live=ctx2, candidates=[items2[0]])
    assert prep_retry_owner.job is not None
    store2.repo_policies[REPO_ID] = replace(store2.repo_policies[REPO_ID], owner_id=OTHER_OWNER_ID)
    retry_owner = execute_prepared_review(job=prep_retry_owner.job, live=ctx2, runner=runner, request_template=req)
    assert retry_owner.invoked is False
    store2.repo_policies[REPO_ID] = replace(store2.repo_policies[REPO_ID], owner_id=OWNER_ID)

    # 6. Per-lineage-source read ACL denied while primary item ACL is allowed -> READ_ACL_DENIED & 0 spawns on retry
    denied_lin_ref = ObjectRef(kind="lesson", id="lesson-acl-denied", revision=1, digest=digest_bytes(b"la"))
    lin_acl_item = make_candidate(
        item_id="lin-acl-denied-item",
        sequence=8,
        recorded_at="2026-12-06T09:21:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_LINEAGE_ACL_ITEM"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=REPO_ID, source=denied_lin_ref),),
    )
    store.denied_acl_sources.add((ctx.principal.principal_id, "lesson-acl-denied"))
    prep_lin_acl = prepare_review_job(live=ctx, candidates=[*items, lin_acl_item])
    assert prep_lin_acl.job is not None
    assert [(e.item_id, e.reason) for e in prep_lin_acl.exclusions] == [
        ("lin-acl-denied-item", ExclusionReason.READ_ACL_DENIED)
    ]
    # Positive twin still sends clean bytes while lineage-denied sibling is excluded;
    # retry after revoking lineage ACL blocks.
    store.denied_acl_sources.clear()
    prep_lin_retry = prepare_review_job(live=ctx, candidates=[lin_acl_item])
    assert prep_lin_retry.job is not None
    store.denied_acl_sources.add((ctx.principal.principal_id, "lesson-acl-denied"))
    retry_lin_acl = execute_prepared_review(job=prep_lin_retry.job, live=ctx, runner=runner, request_template=req)
    assert (retry_lin_acl.invoked, retry_lin_acl.fallback.reason if retry_lin_acl.fallback else None) == (
        False, "source_unavailable"
    )
    store.denied_acl_sources.clear()
    assert runner.invocation_count == 0

    # Verify positive twin runs cleanly when guards pass
    assert execute_prepared_review(job=prep_lin_acl.job, live=ctx, runner=runner, request_template=req).invoked is True
    assert runner.calls[0].captured_bytes == expected_bytes


def test_summary_kind_resend_lineage_default_pool_and_digest_consistency(tmp_path: Path) -> None:
    """M1, M2, M3, M5: fallback digest consistency, default fallback_pool, summary_kind scan, resend unknown_lineage."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    # M3 + M5: summary_kind leaking internal token/key AND RESEND with unknown_lineage / empty lineage excluded
    leak_summary_key = make_candidate(
        item_id="leak-summary-key",
        sequence=6,
        recorded_at="2026-12-06T09:21:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="source_ref",
        content={"text": "Clean text but summary_kind is forbidden key"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    leak_summary_tok = make_candidate(
        item_id="leak-summary-tok",
        sequence=7,
        recorded_at="2026-12-06T09:22:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind=f"note-{TASK_ID}",
        content={"text": "Clean text but summary_kind embeds task_id"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    resend_unknown_lin = make_candidate(
        item_id="resend-unknown-lineage",
        sequence=8,
        recorded_at="2026-12-06T09:23:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "Resend unknown lineage must fail closed"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        unknown_lineage=True,
    )
    resend_empty_lin = make_candidate(
        item_id="resend-empty-lineage",
        sequence=9,
        recorded_at="2026-12-06T09:24:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "Resend empty lineage must fail closed"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        lineage_override=frozenset(),
    )
    prep_m35 = prepare_review_job(
        live=ctx,
        candidates=[*items, leak_summary_key, leak_summary_tok, resend_unknown_lin, resend_empty_lin],
    )
    assert prep_m35.job is not None
    assert [(e.item_id, e.reason) for e in prep_m35.exclusions] == [
        ("leak-summary-key", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        ("leak-summary-tok", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        ("resend-unknown-lineage", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
        ("resend-empty-lineage", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
    ]
    assert prep_m35.job.outbound_payload.canonical_bytes == expected_bytes

    # M2: Default fallback pool (without passing fallback_candidates) preserves unselected readable local items
    local_readable = make_candidate(
        item_id="local-readable-extra",
        sequence=20,
        recorded_at="2026-12-06T09:25:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "echo local", "exit_code": 0},
        channel_kind="local_capture",
        attach_exchange=False,
        declared_exposure=ExposureEvidence.LOCAL_ONLY,
    )
    prep_with_local = prepare_review_job(live=ctx, candidates=[*items, local_readable])
    assert prep_with_local.job is not None
    assert prep_with_local.job.outbound_payload.canonical_bytes == expected_bytes
    drifted_fp = replace(ctx.current_fingerprint, profile_config_digest=digest_bytes(b"drift-m2"))
    out_default_pool = execute_prepared_review(
        job=prep_with_local.job,
        live=replace(ctx, current_fingerprint=drifted_fp),
        runner=runner,
        request_template=req,
    )
    assert out_default_pool.invoked is False
    assert out_default_pool.fallback is not None
    assert out_default_pool.fallback.material_refs == (
        items[1].source_ref,
        items[0].source_ref,
        local_readable.source_ref,
    )

    # M1: Prepare-fail and send-fail emit consistent window_digest over readable binding refs when job selection matches
    prep_ok = prepare_review_job(live=ctx, candidates=items)
    assert prep_ok.job is not None
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], post_session_review_enabled=False)
    prep_fail_digest = prepare_review_job(live=ctx, candidates=items)
    send_fail_digest = recheck_before_send(job=prep_ok.job, live=ctx)
    assert prep_fail_digest.fallback is not None and send_fail_digest.fallback is not None
    assert prep_fail_digest.fallback.source_window_digest == send_fail_digest.fallback.source_window_digest
    # Tampered/disallowed items in Exclusion Matrix never enter pre-job fallback window_digest
    ctx_m, store_m, items_m, _ = build_exclusion_matrix_dataset()
    store_m.repo_policies[REPO_ID] = replace(store_m.repo_policies[REPO_ID], post_session_review_enabled=False)
    prep_m_blocked = prepare_review_job(live=ctx_m, candidates=items_m)
    assert prep_m_blocked.fallback is not None and prep_m_blocked.fallback.material_refs is not None
    expected_mat_digest = compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=prep_m_blocked.fallback.material_refs
    )
    assert prep_m_blocked.window_digest == expected_mat_digest
    assert runner.invocation_count == 0
