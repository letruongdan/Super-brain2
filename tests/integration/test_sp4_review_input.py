"""SP4-2 oracle: provenance filtering, outbound canonical bytes, pre-send/retry recheck, and runtime integration.

Scope: ``runtime`` suite verifying pure provenance rules, live SQLite provenance/policy
rehydration, ``skill_review_prompt_v1``/``skill_review_output_v1``, and daemon/runner wiring.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§7.2, §7.4, §8.10, §14.2, §20 cases 88-89, 98)
- docs/notes/2026-12-07-sp4-decisions-locked.md (§2 decisions #1-#4, §3.3)
"""

from __future__ import annotations

import copy
import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import LineageRef, ObjectRef, Principal, RepoPolicy
from superbrain.domain.improvement._review_models import (
    build_internal_metadata,
    dedup_event_refs,
)
from superbrain.domain.improvement.review_input import (
    ExclusionReason,
    NewRecipientApproval,
    OutboundReviewItem,
    ReviewCandidateItem,
    ReviewJobInternalMetadata,
    ReviewPolicyStoreView,
    ReviewSendBranch,
    ReviewSourceKind,
    SelectedReviewItem,
    SkillReviewFallback,
    build_skill_review_fallback,
    compute_review_window_digest,
    execute_prepared_review,
    prepare_review_job,
    recheck_before_send,
    verify_review_profile_receipt,
)
from superbrain.ports.continuity import ExposureEvidence, RecipientProfile, SessionState
from superbrain.ports.skill_review import (
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewReceiptKind,
    ReviewRunRequest,
    ReviewRunResult,
)
from tests.support.sp4_review_input_fixtures import (
    ACCOUNT_PRIMARY,
    ACCOUNT_SECONDARY,
    ALT_CONFIG_DIGEST,
    BASE_TIME,
    BUILD_DIGEST,
    CHECKOUT_ID,
    CONFIG_DIGEST,
    FIXTURE_SCOPE_LABEL,
    MODEL_ALT,
    MODEL_PRIMARY,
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
    FakePolicyStore,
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

SP4_REVIEW_INPUT_SCOPE = "runtime"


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
    big_text = "X" * (32 * 1024 + 1024)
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
        reason="profile_unverified",
        manual_submission_enabled=False,
        principal=ctx_ok.principal,
        candidates=candidates,
        policy_view=store_unk,
    )
    assert fb_manual_off.reason == "blocked_by_policy"
    assert fb_manual_off.source_window_digest == compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(candidates[0].source_ref,)
    )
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

    # Retry/recheck_before_send also refuses each malformed proof (keeping item_digest valid) with 0 spawns.
    for bad in bad_items:
        single_prep = prepare_review_job(live=ctx, candidates=[base_items[0]])
        assert single_prep.job is not None
        assert bad.model_exchange is not None
        single_cand = single_prep.job.selected_items[0].candidate
        bad_mx = replace(bad.model_exchange, item_digest=single_cand.content_digest)
        tampered_cand = replace(single_cand, model_exchange=bad_mx)
        tampered_job = replace(
            single_prep.job,
            selected_items=(SelectedReviewItem(tampered_cand, ReviewSendBranch.RESEND),),
        )
        gate_out = execute_prepared_review(job=tampered_job, live=ctx, runner=runner, request_template=req)
        assert gate_out.invoked is False
        assert gate_out.gate_outcome.blocked_reason == "source_unavailable"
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
    # Also test cross-owner secondary lineage repo fail on retry (keeping REPO_ID owner valid so it is unshadowed)
    sec_owner_repo = "repo-secondary-owner-drift"
    store2.repo_policies[sec_owner_repo] = RepoPolicy(
        repo_id=sec_owner_repo,
        owner_id=OWNER_ID,
        provider_egress_enabled=True,
    )
    sec_owner_ref = ObjectRef(kind="lesson", id="lesson-sec-owner-retry", revision=1, digest=digest_bytes(b"sec-own"))
    sec_owner_item = make_candidate(
        item_id="retry-sec-owner-cand",
        sequence=6,
        recorded_at="2026-12-06T09:20:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "Secondary lineage repo owner drift check"},
        profile=items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile,
        segment_id="seg-src-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=sec_owner_repo, source=sec_owner_ref),),
    )
    prep_retry_owner = prepare_review_job(live=ctx2, candidates=[sec_owner_item])
    assert prep_retry_owner.job is not None
    store2.repo_policies[sec_owner_repo] = replace(store2.repo_policies[sec_owner_repo], owner_id=OTHER_OWNER_ID)
    retry_owner = execute_prepared_review(job=prep_retry_owner.job, live=ctx2, runner=runner, request_template=req)
    assert retry_owner.invoked is False
    assert retry_owner.fallback is not None
    assert retry_owner.fallback.reason == "source_unavailable"
    assert retry_owner.fallback.material_refs == (sec_owner_item.source_ref,)
    store2.repo_policies[sec_owner_repo] = replace(store2.repo_policies[sec_owner_repo], owner_id=OWNER_ID)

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


def test_stage2_pre_send_byte_integrity_and_lineage_policy_invariants(tmp_path: Path) -> None:
    """Stage-2 F1 + F2: canonical outbound byte integrity and source/lineage RepoPolicy enforcement."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    # F1a: tampered canonical_bytes with recomputed payload_digest and matching window_digest/item count must fail
    tampered_raw = canonical_json({
        "schema_version": "skill_review_input_v1",
        "prompt_version": "skill_review_prompt_v1",
        "items": [
            {"content_kind": "filtered_turn", "summary_kind": "user_correction", "content": {"text": "X"}},
            {"content_kind": "observed_handoff_item", "summary_kind": "command_exit", "content": {"exit_code": 1}},
        ],
    })
    bad_bytes_payload = replace(
        prep.job.outbound_payload,
        canonical_bytes=tampered_raw,
        payload_digest=digest_bytes(tampered_raw),
    )
    job_bad_bytes = replace(prep.job, outbound_payload=bad_bytes_payload)
    with pytest.raises(BrainError) as exc_bytes:
        execute_prepared_review(job=job_bad_bytes, live=ctx, runner=runner, request_template=req)
    assert exc_bytes.value.code is ErrorCode.INVALID_INPUT

    # F1b: tampered items tuple (matching item count & payload digest, altered item text) must fail
    bad_items = (
        OutboundReviewItem("filtered_turn", "user_correction", {"role": "user", "text": "TAMPERED"}),
        prep.job.outbound_payload.items[1],
    )
    job_bad_items = replace(prep.job, outbound_payload=replace(prep.job.outbound_payload, items=bad_items))
    with pytest.raises(BrainError) as exc_items:
        recheck_before_send(job=job_bad_items, live=ctx)
    assert exc_items.value.code is ErrorCode.INVALID_INPUT

    # F1c: tampered schema_version / prompt_version / item count with matching canonical_bytes fails
    job_bad_schema = replace(
        prep.job, outbound_payload=replace(prep.job.outbound_payload, schema_version="skill_review_input_v0")
    )
    with pytest.raises(BrainError):
        recheck_before_send(job=job_bad_schema, live=ctx)
    job_bad_count = replace(
        prep.job, outbound_payload=replace(prep.job.outbound_payload, items=(prep.job.outbound_payload.items[0],))
    )
    with pytest.raises(BrainError):
        recheck_before_send(job=job_bad_count, live=ctx)
    assert runner.invocation_count == 0

    # F1d: retry attempt 2 after exit_code=1 also blocks tampered canonical_bytes with recomputed digest
    retry_runner = FakeSendPointRunner(exit_code=1)
    assert execute_prepared_review(job=prep.job, live=ctx, runner=retry_runner, request_template=req).invoked is True
    with pytest.raises(BrainError):
        execute_prepared_review(job=job_bad_bytes, live=ctx, runner=retry_runner, request_template=req)
    assert retry_runner.invocation_count == 1

    # Positive twin sends exact bytes
    pos = execute_prepared_review(job=prep.job, live=ctx, runner=runner, request_template=req)
    assert pos.invoked is True and runner.calls[0].captured_bytes == expected_bytes

    # F2a: APPROVED_NEW_RECIPIENT item in REPO_EGRESS_OFF_ID whose lineage omits REPO_EGRESS_OFF_ID
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    store2.repo_policies[REPO_EGRESS_OFF_ID] = RepoPolicy(
        repo_id=REPO_EGRESS_OFF_ID,
        owner_id=OWNER_ID,
        provider_egress_enabled=False,
        manual_submission_enabled=True,
        post_session_review_enabled=True,
    )
    store2.approvals.append(
        NewRecipientApproval("appr-egress-off-repo", OWNER_ID, REPO_EGRESS_OFF_ID, ctx2.target_profile)
    )
    ctx_off = replace(
        ctx2,
        repo_id=REPO_EGRESS_OFF_ID,
        session_record=replace(ctx2.session_record, repo_id=REPO_EGRESS_OFF_ID),
    )
    src_profile = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    forged_lin_ref = ObjectRef(kind="lesson", id="lesson-from-egress-on", revision=1, digest=digest_bytes(b"lin-on"))
    omits_own_repo = make_candidate(
        item_id="omits-own-repo-in-lineage",
        repo_id=REPO_EGRESS_OFF_ID,
        sequence=5,
        recorded_at="2026-12-06T09:19:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "Candidate in egress-off repo claiming only egress-on repo lineage"},
        profile=src_profile,
        segment_id="seg-src-01",
        lineage_override=frozenset({LineageRef(owner_id=OWNER_ID, repo_id=REPO_ID, source=forged_lin_ref)}),
    )
    prep_omits = prepare_review_job(live=ctx_off, candidates=[omits_own_repo])
    assert prep_omits.job is None
    assert [(e.item_id, e.reason) for e in prep_omits.exclusions] == [
        ("omits-own-repo-in-lineage", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE)
    ]

    # F2b: RESEND rejects missing own-repo in lineage, missing RepoPolicy, and cross-owner RepoPolicy,
    # while allowing known-lineage REPO_ID and inherited REPO_EGRESS_OFF_ID with provider_egress_enabled=False.
    extra_egress_repo = "repo-other-egress-on"
    store.repo_policies[extra_egress_repo] = RepoPolicy(extra_egress_repo, OWNER_ID, provider_egress_enabled=True)
    resend_omits_own = make_candidate(
        item_id="resend-omits-own",
        sequence=6,
        recorded_at="2026-12-06T09:21:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "RESEND omitting own repo from lineage"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        lineage_override=frozenset({LineageRef(owner_id=OWNER_ID, repo_id=extra_egress_repo, source=forged_lin_ref)}),
    )
    missing_lin_ref = ObjectRef(kind="lesson", id="lesson-missing-policy", revision=1, digest=digest_bytes(b"mp"))
    resend_missing_pol = make_candidate(
        item_id="resend-missing-policy",
        sequence=7,
        recorded_at="2026-12-06T09:22:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "RESEND referencing repo without RepoPolicy"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id="repo-does-not-exist", source=missing_lin_ref),),
    )
    cross_pol_repo = "repo-cross-owner-resend"
    store.repo_policies[cross_pol_repo] = RepoPolicy(cross_pol_repo, OTHER_OWNER_ID, provider_egress_enabled=False)
    cross_lin_ref = ObjectRef(kind="lesson", id="lesson-cross-resend", revision=1, digest=digest_bytes(b"cr"))
    resend_cross_pol = make_candidate(
        item_id="resend-cross-owner-policy",
        sequence=8,
        recorded_at="2026-12-06T09:23:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "RESEND referencing cross-owner RepoPolicy"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=cross_pol_repo, source=cross_lin_ref),),
    )
    # Positive RESEND with own REPO_ID (egress=False) + inherited REPO_EGRESS_OFF_ID (egress=False) is allowed!
    allowed_lin_ref = ObjectRef(kind="lesson", id="lesson-resend-egress-off", revision=1, digest=digest_bytes(b"ro"))
    resend_with_egress_off_lin = replace(
        items[0],
        lineage=items[0].lineage
        | frozenset({LineageRef(owner_id=OWNER_ID, repo_id=REPO_EGRESS_OFF_ID, source=allowed_lin_ref)}),
    )
    prep_resend_mix = prepare_review_job(
        live=ctx,
        candidates=[resend_with_egress_off_lin, items[1], resend_omits_own, resend_missing_pol, resend_cross_pol],
    )
    assert prep_resend_mix.job is not None
    assert [(e.item_id, e.reason) for e in prep_resend_mix.exclusions] == [
        ("resend-omits-own", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
        ("resend-missing-policy", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
        ("resend-cross-owner-policy", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE),
    ]
    assert prep_resend_mix.job.outbound_payload.canonical_bytes == expected_bytes
    # Retry on RESEND fails closed if secondary lineage policy disappears after prepare
    prep_resend_sec = prepare_review_job(
        live=ctx,
        candidates=[replace(
            resend_with_egress_off_lin,
            lineage=resend_with_egress_off_lin.lineage
            | frozenset({LineageRef(owner_id=OWNER_ID, repo_id=extra_egress_repo, source=forged_lin_ref)}),
        )],
    )
    assert prep_resend_sec.job is not None
    del store.repo_policies[extra_egress_repo]
    retry_missing_lin = recheck_before_send(job=prep_resend_sec.job, live=ctx)
    assert retry_missing_lin.allowed_to_send is False
    assert retry_missing_lin.fallback is not None
    assert retry_missing_lin.fallback.reason == "source_unavailable"
    assert runner.invocation_count == 1


def test_stage2_live_sibling_tokens_quota_fallback_policy_and_digest_atomicity(tmp_path: Path) -> None:
    """Stage-2 F3 + F4 + F5 + M1: live/sibling tokens, quota=None fail-closed, direct fallback policy, 1-pass M1."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    # F3: Live context identifiers and sibling provenance tokens excluded in summary_kind and nested content
    sib_lin_ref = ObjectRef(kind="lesson", id="lesson-sib-unique-99", revision=1, digest=digest_bytes(b"sib-lin"))
    sib_item = make_candidate(
        item_id="sibling-host",
        sequence=3,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "Sibling item that legitimately sends or sits in pool"},
        profile=ctx.target_profile,
        segment_id="seg-sib-unique",
        model_call_id="mcall-sib-unique",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=REPO_ID, source=sib_lin_ref),),
    )
    assert ctx.host_receipt is not None
    smuggled_specs: list[tuple[str, str, dict[str, str]]] = [
        ("smug-owner-summary", f"s-{OWNER_ID}", {"text": "clean"}),
        ("smug-repo-content", "user", {"repo": f"from-{REPO_ID}"}),
        ("smug-principal", "user", {"who": ctx.principal.principal_id}),
        ("smug-machine", f"host-{ctx.principal.machine_id}", {"text": "clean"}),
        ("smug-receipt", "user", {"r": ctx.host_receipt.receipt_id}),
        ("smug-channel", f"ch-{ctx.host_receipt.observer_channel_id}", {"text": "clean"}),
        ("smug-sib-ref", "user", {"nested": items[0].source_ref.id}),
        ("smug-sib-seg", "seg-sib-unique", {"text": "clean"}),
        ("smug-sib-mcall", "user", {"m": "mcall-sib-unique"}),
        ("smug-sib-lin", "user", {"l": "lesson-sib-unique-99"}),
    ]
    smugglers = [
        make_candidate(
            item_id=iid,
            sequence=20 + idx,
            recorded_at="2026-12-06T09:20:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind=s_kind,
            content=dict(c_dict),
            profile=ctx.target_profile,
            segment_id="seg-01",
        )
        for idx, (iid, s_kind, c_dict) in enumerate(smuggled_specs)
    ]
    # Keep last_verified_model_call_seq high enough so F3 triggers unshadowed!
    ctx_hi = replace(ctx, last_verified_model_call_seq=50)
    prep_f3 = prepare_review_job(live=ctx_hi, candidates=[*items, sib_item, *smugglers])
    assert prep_f3.job is not None
    assert [(e.item_id, e.reason) for e in prep_f3.exclusions] == [
        (iid, ExclusionReason.DERIVED_FIELD_CARRYING_REF) for iid, _, _ in smuggled_specs
    ]
    # Recheck on a job carrying smuggled sibling token (with valid digests/metadata) fails closed via fallback_pool
    clean_prep = prepare_review_job(live=ctx_hi, candidates=[*items, sib_item])
    assert clean_prep.job is not None
    bad_sib_cand = replace(smugglers[-2], sequence=6)  # smuggles sib_item's mcall-sib-unique
    raw_f3 = canonical_json({
        "schema_version": "skill_review_input_v1",
        "prompt_version": "skill_review_prompt_v1",
        "items": [{"content_kind": "filtered_turn", "summary_kind": "user", "content": bad_sib_cand.content}],
    })
    win_f3 = compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_sib_cand.source_ref,)
    )
    tampered_job_f3 = replace(
        clean_prep.job,
        internal_metadata=replace(
            clean_prep.job.internal_metadata,
            source_refs=(bad_sib_cand.source_ref,),
            lineage=bad_sib_cand.lineage,
            branch=ReviewSendBranch.RESEND,
            internal_receipt_ids=bad_sib_cand.internal_receipt_ids,
            item_lineages=((bad_sib_cand.source_ref, bad_sib_cand.lineage),),
            window_digest=win_f3,
        ),
        selected_items=(SelectedReviewItem(bad_sib_cand, ReviewSendBranch.RESEND),),
        outbound_payload=replace(
            clean_prep.job.outbound_payload,
            items=(OutboundReviewItem("filtered_turn", bad_sib_cand.summary_kind, bad_sib_cand.content),),
            canonical_bytes=raw_f3,
            payload_digest=digest_bytes(raw_f3),
        ),
    )
    recheck_f3 = recheck_before_send(job=tampered_job_f3, live=ctx_hi)
    assert recheck_f3.allowed_to_send is False
    assert recheck_f3.blocked_reason == "source_unavailable"

    # F4: quota_remaining=None must fail closed as "quota_exhausted" at both prepare and retry
    ctx_quota_none = replace(ctx, quota_remaining=None)
    prep_q_none = prepare_review_job(live=ctx_quota_none, candidates=items)
    assert prep_q_none.job is None
    assert prep_q_none.blocked_reason == "quota_exhausted"
    assert prep_q_none.fallback is not None and prep_q_none.fallback.reason == "quota_exhausted"

    prep_valid = prepare_review_job(live=ctx, candidates=items)
    assert prep_valid.job is not None
    out_q_none = execute_prepared_review(
        job=prep_valid.job, live=ctx_quota_none, runner=runner, request_template=req
    )
    assert out_q_none.invoked is False
    assert out_q_none.gate_outcome.blocked_reason == "quota_exhausted"
    assert out_q_none.fallback is not None and out_q_none.fallback.reason == "quota_exhausted"

    # F5: build_skill_review_fallback must enforce live policy_view manual_submission_enabled & owner_id
    for mut_desc, pol_override in (
        ("manual_off", replace(store.repo_policies[REPO_ID], manual_submission_enabled=False)),
        ("owner_mismatch", replace(store.repo_policies[REPO_ID], owner_id=OTHER_OWNER_ID)),
        ("missing_policy", None),
    ):
        saved = store.repo_policies.get(REPO_ID)
        if pol_override is None:
            store.repo_policies.pop(REPO_ID, None)
        else:
            store.repo_policies[REPO_ID] = pol_override
        fb_direct = build_skill_review_fallback(
            owner_id=OWNER_ID,
            repo_id=REPO_ID,
            checkout_id=CHECKOUT_ID,
            task_id=TASK_ID,
            session_ref=SESSION_REF_B,
            reason="profile_unverified",
            manual_submission_enabled=True,
            principal=ctx.principal,
            candidates=items,
            policy_view=store,
        )
        assert fb_direct.reason == "blocked_by_policy", mut_desc
        assert fb_direct.material_refs is None, mut_desc
        assert fb_direct.requires_agent_submission is False, mut_desc
        assert "material_refs" not in fb_direct.to_dict(), mut_desc
        if saved is not None:
            store.repo_policies[REPO_ID] = saved
    fb_pos = build_skill_review_fallback(
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        reason="profile_unverified",
        manual_submission_enabled=True,
        principal=ctx.principal,
        candidates=items,
        policy_view=store,
    )
    assert fb_pos.reason == "profile_unverified" and fb_pos.requires_agent_submission is True
    assert fb_pos.material_refs == (items[1].source_ref, items[0].source_ref)
    assert fb_pos.source_window_digest == compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=fb_pos.material_refs
    )

    # M1: prepare_review_job computes _readable_binding_refs ONCE so window_digest & material_refs never diverge
    class FlappingAclPolicyView(ReviewPolicyStoreView):
        def __init__(self, inner: ReviewPolicyStoreView, flip_after_refs: int) -> None:
            self._inner = inner
            self._flip_after_refs = flip_after_refs
            self._acl_calls = 0

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            return self._inner.get_repo_policy(repo_id)

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            self._acl_calls += 1
            if self._acl_calls > self._flip_after_refs and source_ref.id == items[0].source_ref.id:
                return False
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    # Each item in Dataset 1 has 2 ACL checks (primary ref + 1 lineage ref) -> 4 ACL calls total on first pass.
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], post_session_review_enabled=False)
    flapping = FlappingAclPolicyView(store, flip_after_refs=4)
    prep_m1 = prepare_review_job(live=replace(ctx, policy_view=flapping), candidates=items)
    assert prep_m1.job is None and prep_m1.fallback is not None and prep_m1.fallback.material_refs is not None
    expected_m1_dig = compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=prep_m1.fallback.material_refs
    )
    assert prep_m1.window_digest == expected_m1_dig
    assert prep_m1.fallback.source_window_digest == prep_m1.window_digest
    assert runner.invocation_count == 0

    # Positive twin after policy restoration sends exact expected bytes
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], post_session_review_enabled=True)
    pos_run = execute_prepared_review(job=prep_valid.job, live=ctx, runner=runner, request_template=req)
    assert pos_run.invoked is True and runner.calls[0].captured_bytes == expected_bytes


def test_stage2_round3_codex_boundaries_metadata_cutoffs_and_policy_invariants(tmp_path: Path) -> None:
    """Stage-2 Round-3 F1-F8 + M1: token pool invariance, summary_kind allowlist, metadata, cutoffs, policy, quota."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    runner = FakeSendPointRunner()
    req = make_run_request(tmp_path)

    # F1: Optional fallback_candidates=[] or partial list must NOT drop job.fallback_pool sibling tokens
    sib_item = make_candidate(
        item_id="sib-f1-host",
        sequence=3,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "Sibling host item"},
        profile=ctx.target_profile,
        segment_id="seg-sib-r3",
        model_call_id="mcall-sib-r3",
    )
    ctx_hi = replace(ctx, last_verified_model_call_seq=50)
    prep_f1_pool = prepare_review_job(live=ctx_hi, candidates=[*items, sib_item])
    assert prep_f1_pool.job is not None
    leaking_cand = make_candidate(
        item_id="leaking-sib-f1",
        sequence=6,
        recorded_at="2026-12-06T09:18:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"leak": "mcall-sib-r3"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    raw_leak = expected_outbound_bytes([
        {"content_kind": "filtered_turn", "summary_kind": "user", "content": leaking_cand.content}
    ])
    win_leak = compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(leaking_cand.source_ref,)
    )
    job_f1_leak = replace(
        prep_f1_pool.job,
        internal_metadata=replace(
            prep_f1_pool.job.internal_metadata,
            source_refs=(leaking_cand.source_ref,),
            lineage=leaking_cand.lineage,
            branch=ReviewSendBranch.RESEND,
            internal_receipt_ids=leaking_cand.internal_receipt_ids,
            item_lineages=((leaking_cand.source_ref, leaking_cand.lineage),),
            window_digest=win_leak,
        ),
        selected_items=(SelectedReviewItem(leaking_cand, ReviewSendBranch.RESEND),),
        outbound_payload=replace(
            prep_f1_pool.job.outbound_payload,
            items=(OutboundReviewItem("filtered_turn", "user", leaking_cand.content),),
            canonical_bytes=raw_leak,
            payload_digest=digest_bytes(raw_leak),
        ),
    )
    for override_fc in ([], [items[0]]):
        gate_fc = recheck_before_send(job=job_f1_leak, live=ctx_hi, fallback_candidates=override_fc)
        assert gate_fc.allowed_to_send is False
        assert gate_fc.blocked_reason == "source_unavailable"
        exec_fc = execute_prepared_review(
            job=job_f1_leak, live=ctx_hi, runner=runner, request_template=req, fallback_candidates=override_fc
        )
        assert exec_fc.invoked is False
        assert exec_fc.fallback is not None and exec_fc.fallback.reason == "source_unavailable"
    assert runner.invocation_count == 0
    # Clean positive job with fallback_candidates=[] still sends
    assert recheck_before_send(job=prep_f1_pool.job, live=ctx_hi, fallback_candidates=[]).allowed_to_send is True

    # F2: Caller-supplied untrusted summary_kind outside schema allowlist rejected on RESEND, NEW_RECIPIENT, & recheck
    untrusted_summary = make_candidate(
        item_id="untrusted-summary-resend",
        sequence=6,
        recorded_at="2026-12-06T09:19:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="system",
        content={"role": "user", "text": "Clean digest-verified content with relabeled summary_kind"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    prep_f2_resend = prepare_review_job(live=ctx, candidates=[*items, untrusted_summary])
    assert prep_f2_resend.job is not None
    assert [(e.item_id, e.reason) for e in prep_f2_resend.exclusions] == [
        ("untrusted-summary-resend", ExclusionReason.DISALLOWED_CONTENT_KIND)
    ]
    ctx2, _store2, items2, _ = build_dataset_2_new_recipient()
    src_prof2 = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    untrusted_new = make_candidate(
        item_id="untrusted-summary-new",
        sequence=5,
        recorded_at="2026-12-06T09:17:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="prompt_override",
        content={"role": "user", "text": "Relabeled on new recipient"},
        profile=src_prof2,
        segment_id="seg-src-01",
    )
    prep_f2_new = prepare_review_job(live=ctx2, candidates=[items2[0], untrusted_new])
    assert prep_f2_new.job is not None
    assert [(e.item_id, e.reason) for e in prep_f2_new.exclusions] == [
        ("untrusted-summary-new", ExclusionReason.DISALLOWED_CONTENT_KIND)
    ]
    # Tampering selected_items[0].candidate.summary_kind directly at recheck_before_send fails closed
    prep_single = prepare_review_job(live=ctx, candidates=[items[0]])
    assert prep_single.job is not None
    relabel_cand = replace(prep_single.job.selected_items[0].candidate, summary_kind="system")
    recheck_relabel = recheck_before_send(
        job=replace(prep_single.job, selected_items=(SelectedReviewItem(relabel_cand, ReviewSendBranch.RESEND),)),
        live=ctx,
    )
    assert recheck_relabel.allowed_to_send is False and recheck_relabel.blocked_reason == "source_unavailable"

    # F3: Tampered internal_metadata (source_refs, lineage, branch, internal_receipt_ids) raises INVALID_INPUT
    prep_meta = prepare_review_job(live=ctx, candidates=items)
    assert prep_meta.job is not None
    bad_meta_cases = [
        replace(prep_meta.job.internal_metadata, source_refs=(items[0].source_ref,)),
        replace(prep_meta.job.internal_metadata, lineage=frozenset()),
        replace(prep_meta.job.internal_metadata, branch=ReviewSendBranch.APPROVED_NEW_RECIPIENT),
        replace(prep_meta.job.internal_metadata, internal_receipt_ids=()),
    ]
    retry_meta_runner = FakeSendPointRunner(exit_code=1)
    assert execute_prepared_review(
        job=prep_meta.job, live=ctx, runner=retry_meta_runner, request_template=req
    ).invoked is True
    for bad_meta in bad_meta_cases:
        tampered_meta_job = replace(prep_meta.job, internal_metadata=bad_meta)
        with pytest.raises(BrainError) as exc_meta:
            recheck_before_send(job=tampered_meta_job, live=ctx)
        assert exc_meta.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError):
            execute_prepared_review(job=tampered_meta_job, live=ctx, runner=retry_meta_runner, request_template=req)
    assert retry_meta_runner.invocation_count == 1

    # F4: max_receipt_age_s None / NaN / inf / <= 0 / bool fail closed; exact boundary age == max_age_s allowed
    assert ctx.host_receipt is not None
    bad_ages: tuple[float | None, ...] = (None, float("nan"), float("inf"), 0.0, -5.0, True)
    for bad_age in bad_ages:
        v = verify_review_profile_receipt(
            ctx.host_receipt,
            current_fingerprint=ctx.current_fingerprint,
            registered_observer_channels=ctx.registered_observer_channels,
            now=ctx.now,
            max_age_s=bad_age,
        )
        assert v.state is ReviewProfileState.UNKNOWN and v.reason == "receipt_expired"
        ctx_bad_ttl = replace(ctx, max_receipt_age_s=bad_age)
        p_ttl = prepare_review_job(live=ctx_bad_ttl, candidates=items)
        assert p_ttl.job is None and p_ttl.blocked_reason == "profile_unverified"
        g_ttl = recheck_before_send(job=prep_meta.job, live=ctx_bad_ttl)
        assert g_ttl.allowed_to_send is False and g_ttl.blocked_reason == "profile_unverified"
    # Receipt observed_at in fixture is 09:50:00Z vs BASE_TIME 10:00:00Z -> age == 600.0s
    exact_age_ctx = replace(ctx, max_receipt_age_s=600.0)
    over_age_ctx = replace(ctx, max_receipt_age_s=599.9)
    assert prepare_review_job(live=exact_age_ctx, candidates=items).job is not None
    assert prepare_review_job(live=over_age_ctx, candidates=items).blocked_reason == "profile_unverified"
    assert recheck_before_send(job=prep_meta.job, live=exact_age_ctx).allowed_to_send is True
    assert recheck_before_send(job=prep_meta.job, live=over_age_ctx).blocked_reason == "profile_unverified"

    # F5: Missing last_verified_model_call_seq or last_verified_model_call_at fails closed on prepare & retry
    for cutoff_ctx in (
        replace(ctx, last_verified_model_call_seq=None),
        replace(ctx, last_verified_model_call_at=None),
        replace(ctx, last_verified_model_call_seq=None, last_verified_model_call_at=None),
        replace(ctx, last_verified_model_call_seq=0),
    ):
        prep_cut = prepare_review_job(live=cutoff_ctx, candidates=items)
        assert prep_cut.job is None and prep_cut.blocked_reason == "no_eligible_material"
        assert all(e.reason is ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL for e in prep_cut.exclusions)
        retry_cut = execute_prepared_review(job=prep_meta.job, live=cutoff_ctx, runner=runner, request_template=req)
        assert retry_cut.invoked is False and retry_cut.gate_outcome.blocked_reason == "source_unavailable"
    # Positive exact-boundary cutoff match passes
    exact_cut_ctx = replace(
        ctx,
        last_verified_model_call_seq=max(i.sequence for i in items),
        last_verified_model_call_at=max(i.recorded_at for i in items),
    )
    assert prepare_review_job(live=exact_cut_ctx, candidates=items).job is not None

    # F6: Live manual_submission_enabled revocation during _readable_binding_refs suppresses material_refs
    class RevokingDuringRefsPolicyView(ReviewPolicyStoreView):
        def __init__(self, inner: FakePolicyStore, *, revoke_on_call: int = 1, post_review: bool = True) -> None:
            self._inner = inner
            self._revoke_on_call = revoke_on_call
            self._post_review = post_review
            self._acl_calls = 0

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            return self._inner.get_repo_policy(repo_id)

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            self._acl_calls += 1
            if self._acl_calls >= self._revoke_on_call and REPO_ID in self._inner.repo_policies:
                self._inner.repo_policies[REPO_ID] = replace(
                    self._inner.repo_policies[REPO_ID],
                    manual_submission_enabled=False,
                    post_session_review_enabled=self._post_review,
                )
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    # (1) gate_reason path (post_session_review_enabled=False) + manual revoked during prelim collection
    store.repo_policies[REPO_ID] = replace(
        store.repo_policies[REPO_ID], post_session_review_enabled=False, manual_submission_enabled=True
    )
    p_rev_gate = prepare_review_job(
        live=replace(ctx, policy_view=RevokingDuringRefsPolicyView(store, revoke_on_call=1, post_review=False)),
        candidates=items,
    )
    assert p_rev_gate.fallback is not None and p_rev_gate.fallback.reason == "blocked_by_policy"
    assert p_rev_gate.fallback.material_refs is None and p_rev_gate.blocked_reason == "blocked_by_policy"
    # (2) zero-eligible path (all unapproved with matching receipt) + manual revoked during prelim collection
    store.repo_policies[REPO_ID] = replace(
        store.repo_policies[REPO_ID], post_session_review_enabled=True, manual_submission_enabled=True
    )
    diff_acc = make_profile(account_digest=ACCOUNT_SECONDARY)
    fp_unapp = make_fingerprint(profile=diff_acc)
    ctx_unapp = replace(
        ctx,
        target_profile=diff_acc,
        current_fingerprint=fp_unapp,
        host_receipt=make_host_receipt(fingerprint=fp_unapp, receipt_id="rcpt-unapp-f6"),
        policy_view=RevokingDuringRefsPolicyView(store, revoke_on_call=5),
    )
    p_rev_zero = prepare_review_job(live=ctx_unapp, candidates=items)
    assert p_rev_zero.fallback is not None and p_rev_zero.fallback.reason == "blocked_by_policy"
    assert p_rev_zero.fallback.material_refs is None and p_rev_zero.blocked_reason == "blocked_by_policy"
    # (3) input_too_large path + manual revoked during _fb's _readable_binding_refs pass (after _evaluate_candidate)
    store.repo_policies[REPO_ID] = replace(
        store.repo_policies[REPO_ID], post_session_review_enabled=True, manual_submission_enabled=True
    )
    big_cand_rev = make_candidate(
        item_id="big-rev-f6",
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": "Z" * (32 * 1024 + 64)},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    rev_big_pv = RevokingDuringRefsPolicyView(store, revoke_on_call=5)
    p_rev_big = prepare_review_job(
        live=replace(ctx, policy_view=rev_big_pv),
        candidates=[big_cand_rev],
    )
    assert p_rev_big.fallback is not None and p_rev_big.fallback.reason == "blocked_by_policy"
    assert p_rev_big.fallback.material_refs is None and p_rev_big.blocked_reason == "blocked_by_policy"
    assert rev_big_pv._acl_calls == 6  # 2 eval + 2 post-scan confirm + 2 inside _fb after input_too_large
    # (4) direct build_skill_review_fallback with manual revoked during _readable_binding_refs
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], manual_submission_enabled=True)
    fb_rev_direct = build_skill_review_fallback(
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        reason="profile_unverified",
        manual_submission_enabled=True,
        principal=ctx.principal,
        candidates=items,
        policy_view=RevokingDuringRefsPolicyView(store, revoke_on_call=1),
    )
    assert fb_rev_direct.reason == "blocked_by_policy" and fb_rev_direct.material_refs is None
    # (5) execute_prepared_review post-spawn failure _fb with manual revoked during _readable_binding_refs
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], manual_submission_enabled=True)
    fail_runner_f6 = FakeSendPointRunner(exit_code=1)
    post_rev_pv = RevokingDuringRefsPolicyView(store, revoke_on_call=9)
    post_rev_out = execute_prepared_review(
        job=prep_meta.job,
        live=replace(ctx, policy_view=post_rev_pv),
        runner=fail_runner_f6,
        request_template=req,
    )
    assert post_rev_out.invoked is True and post_rev_out.fallback is not None
    assert post_rev_out.fallback.reason == "blocked_by_policy" and post_rev_out.fallback.material_refs is None
    assert post_rev_pv._acl_calls == 12  # 4 eval + 4 post-scan confirm + 4 inside post-spawn _fb
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], manual_submission_enabled=True)

    # F7: Mismatched RepoPolicy.repo_id (same owner_id, wrong repo_id) fails closed on manual & lineage checks
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], repo_id=OTHER_REPO_ID)
    prep_wrong_rp_id = prepare_review_job(live=ctx, candidates=items)
    assert prep_wrong_rp_id.job is None and prep_wrong_rp_id.blocked_reason == "blocked_by_policy"
    assert prep_wrong_rp_id.fallback is not None and prep_wrong_rp_id.fallback.material_refs is None
    fb_wrong_rp = build_skill_review_fallback(
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        reason="profile_unverified",
        manual_submission_enabled=True,
        principal=ctx.principal,
        candidates=items,
        policy_view=store,
    )
    assert fb_wrong_rp.reason == "blocked_by_policy" and fb_wrong_rp.material_refs is None
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], repo_id=REPO_ID)
    miskeyed_sec_repo = "repo-miskeyed-sec"
    store.repo_policies[miskeyed_sec_repo] = RepoPolicy(
        repo_id=OTHER_REPO_ID, owner_id=OWNER_ID, provider_egress_enabled=True
    )
    miskeyed_ref = ObjectRef(kind="lesson", id="lesson-miskeyed", revision=1, digest=digest_bytes(b"mk"))
    miskeyed_item = replace(
        items[0],
        item_id="miskeyed-sec-resend",
        sequence=6,
        lineage=items[0].lineage | frozenset({LineageRef(OWNER_ID, miskeyed_sec_repo, miskeyed_ref)}),
    )
    prep_miskeyed = prepare_review_job(live=ctx, candidates=[items[1], miskeyed_item])
    assert prep_miskeyed.job is not None
    assert [(e.item_id, e.reason) for e in prep_miskeyed.exclusions] == [
        ("miskeyed-sec-resend", ExclusionReason.FORBIDDEN_LINEAGE_SOURCE)
    ]

    # F8: Non-integer quota_remaining (0.5, nan, inf, True, False) fails closed as quota_exhausted
    for bad_quota in (0.5, float("nan"), float("inf"), True, False):
        ctx_bad_q = replace(ctx, quota_remaining=bad_quota)  # type: ignore[arg-type]
        prep_q = prepare_review_job(live=ctx_bad_q, candidates=items)
        assert prep_q.job is None and prep_q.blocked_reason == "quota_exhausted"
        retry_q = execute_prepared_review(job=prep_meta.job, live=ctx_bad_q, runner=runner, request_template=req)
        assert retry_q.invoked is False and retry_q.gate_outcome.blocked_reason == "quota_exhausted"

    # M1 (Minor): Exact canonical payload UTF-8 byte boundary (32768 allowed vs 32769 input_too_large, with "é")
    base_bytes = expected_outbound_bytes([
        {"content_kind": "filtered_turn", "summary_kind": "user", "content": {"role": "user", "text": ""}}
    ])
    pad_len = 32 * 1024 - len(base_bytes)
    exact_32768_text = "é" + ("A" * (pad_len - 2))
    over_32769_text = "é" + ("A" * (pad_len - 1))
    assert len(exact_32768_text) < pad_len  # char count < byte pad due to 2-byte UTF-8 "é"
    exact_cand = make_candidate(
        item_id="exact-32k-item",
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": exact_32768_text},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    over_cand = make_candidate(
        item_id="over-32k-item",
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": over_32769_text},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    prep_exact_32k = prepare_review_job(live=ctx, candidates=[exact_cand])
    assert prep_exact_32k.job is not None
    assert len(prep_exact_32k.job.outbound_payload.canonical_bytes) == 32 * 1024
    pos_32k_runner = FakeSendPointRunner()
    assert execute_prepared_review(
        job=prep_exact_32k.job, live=ctx, runner=pos_32k_runner, request_template=req
    ).invoked is True
    assert len(pos_32k_runner.calls[0].captured_bytes) == 32 * 1024
    prep_over_32k = prepare_review_job(live=ctx, candidates=[over_cand])
    assert prep_over_32k.job is None and prep_over_32k.blocked_reason == "input_too_large"
    assert runner.invocation_count == 0


def test_stage2_round4_policy_toctou_lineage_tokens_job_id_and_ttl_overflow(tmp_path: Path) -> None:
    """Round-4 F1-F3 + M4: mid-eval policy revocation, lineage owner/repo tokens, job_id binding, huge TTL int."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    req = make_run_request(tmp_path)
    runner = FakeSendPointRunner()
    prep_valid = prepare_review_job(live=ctx, candidates=items)
    assert prep_valid.job is not None

    # F1: Policy revocation during candidate evaluation (_evaluate_candidate) blocks BOTH prepare & recheck
    class MidEvalRevokingPolicyView(ReviewPolicyStoreView):
        def __init__(self, inner: FakePolicyStore, *, manual_enabled: bool, post_review: bool) -> None:
            self._inner = inner
            self._manual = manual_enabled
            self._post_review = post_review

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            return self._inner.get_repo_policy(repo_id)

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            if REPO_ID in self._inner.repo_policies:
                self._inner.repo_policies[REPO_ID] = replace(
                    self._inner.repo_policies[REPO_ID],
                    manual_submission_enabled=self._manual,
                    post_session_review_enabled=self._post_review,
                )
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    for desc, man_val, post_val, expected_reason in (
        ("post_review_off_mid_eval", True, False, "post_session_review_disabled"),
        ("manual_off_mid_eval", False, True, "blocked_by_policy"),
    ):
        store.repo_policies[REPO_ID] = replace(
            store.repo_policies[REPO_ID], manual_submission_enabled=True, post_session_review_enabled=True
        )
        p_mid = prepare_review_job(
            live=replace(
                ctx, policy_view=MidEvalRevokingPolicyView(store, manual_enabled=man_val, post_review=post_val)
            ),
            candidates=items,
        )
        assert p_mid.job is None, desc
        assert p_mid.blocked_reason == expected_reason, desc
        assert p_mid.fallback is not None and p_mid.fallback.reason == expected_reason, desc
        if not man_val:
            assert p_mid.fallback.material_refs is None, desc
        else:
            assert p_mid.fallback.material_refs is not None, desc

        store.repo_policies[REPO_ID] = replace(
            store.repo_policies[REPO_ID], manual_submission_enabled=True, post_session_review_enabled=True
        )
        out_mid = execute_prepared_review(
            job=prep_valid.job,
            live=replace(
                ctx, policy_view=MidEvalRevokingPolicyView(store, manual_enabled=man_val, post_review=post_val)
            ),
            runner=runner,
            request_template=req,
        )
        assert out_mid.invoked is False, desc
        assert out_mid.gate_outcome.blocked_reason == expected_reason, desc
        assert out_mid.fallback is not None and out_mid.fallback.reason == expected_reason, desc
        assert runner.invocation_count == 0, desc

    store.repo_policies[REPO_ID] = replace(
        store.repo_policies[REPO_ID], manual_submission_enabled=True, post_session_review_enabled=True
    )

    # F2: Inherited LineageRef owner_id and repo_id excluded from outbound keys/values/summary_kind on both branches
    inh_owner = "owner-inherited-77"
    inh_repo = "repo-inherited-77"
    store.repo_policies[inh_repo] = RepoPolicy(inh_repo, OWNER_ID, provider_egress_enabled=True)
    inh_ref = ObjectRef(kind="lesson", id="lesson-inh-77", revision=1, digest=digest_bytes(b"inh-77"))
    sib_inh_host = make_candidate(
        item_id="sib-inh-host",
        sequence=3,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "Clean sibling carrying inherited lineage repo"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=inh_repo, source=inh_ref),),
    )
    sib_foreign_lin = make_candidate(
        item_id="sib-foreign-lin",
        sequence=4,
        recorded_at="2026-12-06T09:13:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "Sibling carrying cross-owner lineage"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        extra_lineage=(LineageRef(owner_id=inh_owner, repo_id=inh_repo, source=inh_ref),),
    )
    smug_inh_items = [
        make_candidate(
            item_id="smug-inh-owner-val",
            sequence=6,
            recorded_at="2026-12-06T09:18:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"note": f"from {inh_owner}"},
            profile=ctx.target_profile,
            segment_id="seg-01",
        ),
        make_candidate(
            item_id="smug-inh-repo-key",
            sequence=7,
            recorded_at="2026-12-06T09:19:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={inh_repo: "leaked"},
            profile=ctx.target_profile,
            segment_id="seg-01",
        ),
    ]
    prep_inh_resend = prepare_review_job(live=ctx, candidates=[*items, sib_inh_host, sib_foreign_lin, *smug_inh_items])
    assert prep_inh_resend.job is not None
    assert [(e.item_id, e.reason) for e in prep_inh_resend.exclusions] == [
        ("sib-foreign-lin", ExclusionReason.READ_ACL_DENIED),
        ("smug-inh-owner-val", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        ("smug-inh-repo-key", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
    ]
    # Also test self-lineage leak on APPROVED_NEW_RECIPIENT
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    store2.repo_policies[inh_repo] = RepoPolicy(inh_repo, OWNER_ID, provider_egress_enabled=True)
    src_prof2 = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    new_rec_inh_leak = make_candidate(
        item_id="new-rec-inh-leak",
        sequence=5,
        recorded_at="2026-12-06T09:17:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"repo": inh_repo},
        profile=src_prof2,
        segment_id="seg-src-01",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=inh_repo, source=inh_ref),),
    )
    prep_inh_new = prepare_review_job(live=ctx2, candidates=[items2[0], new_rec_inh_leak])
    assert prep_inh_new.job is not None
    assert [(e.item_id, e.reason) for e in prep_inh_new.exclusions] == [
        ("new-rec-inh-leak", ExclusionReason.DERIVED_FIELD_CARRYING_REF)
    ]
    assert prep_inh_new.job.outbound_payload.canonical_bytes == expected2
    # And at recheck_before_send even when fallback_candidates=[]
    raw_inh = expected_outbound_bytes([
        {"content_kind": "filtered_turn", "summary_kind": "user", "content": smug_inh_items[1].content}
    ])
    win_inh = compute_review_window_digest(
        task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(smug_inh_items[1].source_ref,)
    )
    job_inh_recheck = replace(
        prep_inh_resend.job,
        internal_metadata=replace(
            prep_inh_resend.job.internal_metadata,
            source_refs=(smug_inh_items[1].source_ref,),
            lineage=smug_inh_items[1].lineage,
            branch=ReviewSendBranch.RESEND,
            internal_receipt_ids=smug_inh_items[1].internal_receipt_ids,
            item_lineages=((smug_inh_items[1].source_ref, smug_inh_items[1].lineage),),
            window_digest=win_inh,
        ),
        selected_items=(SelectedReviewItem(smug_inh_items[1], ReviewSendBranch.RESEND),),
        outbound_payload=replace(
            prep_inh_resend.job.outbound_payload,
            items=(OutboundReviewItem("filtered_turn", "user", smug_inh_items[1].content),),
            canonical_bytes=raw_inh,
            payload_digest=digest_bytes(raw_inh),
        ),
    )
    gate_inh = recheck_before_send(job=job_inh_recheck, live=ctx, fallback_candidates=[])
    assert gate_inh.allowed_to_send is False and gate_inh.blocked_reason == "source_unavailable"

    # F3: Mismatched job_id fails closed with binding_mismatch & 0 spawns
    gate_job_mismatch = recheck_before_send(job=prep_valid.job, live=replace(ctx, job_id="job-sp4-other"))
    assert (gate_job_mismatch.allowed_to_send, gate_job_mismatch.blocked_reason,
            gate_job_mismatch.discarded, gate_job_mismatch.fallback) == (False, "binding_mismatch", True, None)
    out_job_mismatch = execute_prepared_review(
        job=prep_valid.job, live=replace(ctx, job_id="job-sp4-other"), runner=runner, request_template=req
    )
    assert out_job_mismatch.invoked is False and runner.invocation_count == 0

    # M4: Huge ints like +/-10**400 fail closed as receipt_expired / profile_unverified without OverflowError
    assert ctx.host_receipt is not None
    for huge_ttl in (10**400, -(10**400)):
        ver = verify_review_profile_receipt(
            ctx.host_receipt,
            current_fingerprint=ctx.current_fingerprint,
            registered_observer_channels=ctx.registered_observer_channels,
            now=ctx.now,
            max_age_s=huge_ttl,
        )
        assert ver.state is ReviewProfileState.UNKNOWN and ver.reason == "receipt_expired"
        p_huge = prepare_review_job(live=replace(ctx, max_receipt_age_s=huge_ttl), candidates=items)
        assert p_huge.job is None and p_huge.blocked_reason == "profile_unverified"
        out_huge = execute_prepared_review(
            job=prep_valid.job, live=replace(ctx, max_receipt_age_s=huge_ttl), runner=runner, request_template=req
        )
        assert out_huge.invoked is False and out_huge.gate_outcome.blocked_reason == "profile_unverified"
    assert runner.invocation_count == 0
    # Positive twin runs cleanly
    pos_r4 = execute_prepared_review(job=prep_valid.job, live=ctx, runner=runner, request_template=req)
    assert pos_r4.invoked is True and runner.calls[0].captured_bytes == expected_bytes


def test_stage2_round5_post_scan_freeze_tokens_exposure_and_cutoffs(tmp_path: Path) -> None:
    """Round-5 F1-F3 + M1/M3: post-scan confirmation, immutable content snapshot, extra tokens, exposure, cutoffs."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    req = make_run_request(tmp_path)
    runner = FakeSendPointRunner()
    prep_valid = prepare_review_job(live=ctx, candidates=items)
    assert prep_valid.job is not None

    # F1: Validating item 2 revokes item 1 (ACL, quarantine, tombstone, expiry) -> blocks BOTH prepare & recheck
    class CrossItemRevokingPolicyView(ReviewPolicyStoreView):
        def __init__(
            self, inner: FakePolicyStore, *, trigger_on_call: int, action: str, target_item: ReviewCandidateItem
        ) -> None:
            self._inner = inner
            self._trigger_on_call = trigger_on_call
            self._action = action
            self._target = target_item
            self._calls = 0

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            return self._inner.get_repo_policy(repo_id)

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            self._calls += 1
            if self._calls == self._trigger_on_call:
                ref0 = self._target.source_ref
                if self._action == "acl":
                    self._inner.denied_acl_sources.add((principal.principal_id, ref0.id))
                elif self._action == "quarantine":
                    self._inner.quarantined_digests.add(ref0.digest)
                elif self._action == "tombstone":
                    self._inner.tombstoned_holders.add((self._target.holder_kind, ref0.id))
                elif self._action == "expire":
                    self._inner.expired_digests.add(ref0.digest)
                elif self._action == "egress_off":
                    self._inner.repo_policies[REPO_ID] = replace(
                        self._inner.repo_policies[REPO_ID], provider_egress_enabled=False
                    )
                elif self._action == "revoke_approval":
                    self._inner.approvals[:] = [replace(a, revoked=True) for a in self._inner.approvals]
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    pair1 = sorted(items, key=lambda c: c.sequence)
    for action in ("acl", "quarantine", "tombstone", "expire"):
        _, s_f1, _, _ = build_dataset_1_resend()
        pv_prep = CrossItemRevokingPolicyView(s_f1, trigger_on_call=3, action=action, target_item=pair1[0])
        p_f1 = prepare_review_job(live=replace(ctx, policy_view=pv_prep), candidates=pair1)
        assert p_f1.job is None, action
        assert p_f1.fallback is not None, action
        if action == "acl":
            assert pair1[0].source_ref not in (p_f1.fallback.material_refs or ()), action

        _, s_f1_rec, _, _ = build_dataset_1_resend()
        pv_rec = CrossItemRevokingPolicyView(s_f1_rec, trigger_on_call=3, action=action, target_item=pair1[0])
        out_f1 = execute_prepared_review(
            job=prep_valid.job, live=replace(ctx, policy_view=pv_rec), runner=runner, request_template=req
        )
        assert out_f1.invoked is False, action
        assert out_f1.gate_outcome.blocked_reason == "source_unavailable", action
        assert runner.invocation_count == 0, action

    # F1 APPROVED_NEW_RECIPIENT variants: egress disabled or approval revoked while validating item 2
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    sec_prof = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    clean2_item2 = make_candidate(
        item_id="eligible-turn-2",
        sequence=2,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "pytest -q", "exit_code": 0},
        profile=sec_prof,
        segment_id="seg-src-01",
    )
    pair2 = [items2[0], clean2_item2]
    prep2_valid = prepare_review_job(live=ctx2, candidates=pair2)
    assert prep2_valid.job is not None
    for action in ("egress_off", "revoke_approval"):
        _, s2_prep, _, _ = build_dataset_2_new_recipient()
        pv2_p = CrossItemRevokingPolicyView(s2_prep, trigger_on_call=3, action=action, target_item=items2[0])
        p2_rev = prepare_review_job(live=replace(ctx2, policy_view=pv2_p), candidates=pair2)
        assert p2_rev.job is None, action

        _, s2_rec, _, _ = build_dataset_2_new_recipient()
        pv2_r = CrossItemRevokingPolicyView(s2_rec, trigger_on_call=3, action=action, target_item=items2[0])
        out2_rev = execute_prepared_review(
            job=prep2_valid.job, live=replace(ctx2, policy_view=pv2_r), runner=runner, request_template=req
        )
        assert out2_rev.invoked is False and out2_rev.gate_outcome.blocked_reason == "source_unavailable", action
    assert runner.invocation_count == 0
    pos_f1_runner = FakeSendPointRunner()
    assert execute_prepared_review(
        job=prep2_valid.job, live=ctx2, runner=pos_f1_runner, request_template=req
    ).invoked is True

    # F2: Mutable item.content / caller dict aliasing + mid-call dict/list mutation during has_read_acl
    nested_src: dict[str, object] = {"role": "user", "text": "Immutable snapshot text", "steps": ["step-1"]}
    cand_mut = make_candidate(
        item_id="mut-snap-item",
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content=nested_src,  # type: ignore[arg-type]
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    nested_src["text"] = "LEAK_CALLER_TOP"
    assert isinstance(nested_src["steps"], list)
    nested_src["steps"].append("LEAK_CALLER_NESTED")
    out_item_src: dict[str, object] = {"role": "user", "steps": ["s1"]}
    out_item_obj = OutboundReviewItem("filtered_turn", "user", out_item_src)  # type: ignore[arg-type]
    assert isinstance(out_item_src["steps"], list)
    out_item_src["steps"].append("LEAK_OUTBOUND_ALIAS")
    assert out_item_obj.content == {"role": "user", "steps": ["s1"]}

    prep_detached = prepare_review_job(live=ctx, candidates=[cand_mut])
    assert prep_detached.job is not None
    assert b"LEAK_CALLER" not in prep_detached.job.outbound_payload.canonical_bytes

    class ContentMutatingPolicyView(ReviewPolicyStoreView):
        def __init__(
            self,
            inner: FakePolicyStore,
            *,
            target_cand: ReviewCandidateItem,
            mutate_nested: bool,
            outbound_mirror: dict[str, JsonValue] | None = None,
        ) -> None:
            self._inner = inner
            self._cand = target_cand
            self._nested = mutate_nested
            self._mirror = outbound_mirror

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            return self._inner.get_repo_policy(repo_id)

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            for target in (self._cand.content, self._mirror):
                if isinstance(target, dict):
                    steps = target.get("steps")
                    if self._nested and isinstance(steps, list):
                        steps.append("LEAK_DURING_ACL_NESTED")
                    else:
                        target["injected"] = "LEAK_DURING_ACL_TOP"
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    for mut_nested in (False, True):
        c_p = replace(cand_mut)
        pv_m_p = ContentMutatingPolicyView(store, target_cand=c_p, mutate_nested=mut_nested)
        p_mut = prepare_review_job(live=replace(ctx, policy_view=pv_m_p), candidates=[c_p])
        assert p_mut.job is None and p_mut.blocked_reason == "source_unavailable", mut_nested

        # Re-check mutating candidate content alone fails closed (source_unavailable)
        c_only = replace(cand_mut)
        p_clean_only = prepare_review_job(live=ctx, candidates=[c_only])
        assert p_clean_only.job is not None
        pv_only_r = ContentMutatingPolicyView(store, target_cand=c_only, mutate_nested=mut_nested)
        out_only_r = execute_prepared_review(
            job=p_clean_only.job, live=replace(ctx, policy_view=pv_only_r), runner=runner, request_template=req
        )
        assert out_only_r.invoked is False and out_only_r.gate_outcome.blocked_reason == "source_unavailable"

        # Lockstep mutation of candidate & outbound mirror fails closed (INVALID_INPUT or source_unavailable)
        c_r = replace(cand_mut)
        p_clean_r = prepare_review_job(live=ctx, candidates=[c_r])
        assert p_clean_r.job is not None
        out_c = p_clean_r.job.outbound_payload.items[0].content
        mirror_dict = out_c if isinstance(out_c, dict) else None
        pv_m_r = ContentMutatingPolicyView(
            store, target_cand=c_r, mutate_nested=mut_nested, outbound_mirror=mirror_dict
        )
        try:
            out_mut_r = execute_prepared_review(
                job=p_clean_r.job, live=replace(ctx, policy_view=pv_m_r), runner=runner, request_template=req
            )
            assert out_mut_r.invoked is False, mut_nested
        except BrainError as exc_mut:
            assert exc_mut.code is ErrorCode.INVALID_INPUT
        assert runner.invocation_count == 0, mut_nested

    # F3: host_receipt.build_digest and unpooled session_record.active_segment_id excluded across both branches
    unpooled_seg = "seg-unpooled-active-99"
    ctx_seg = replace(ctx, session_record=replace(ctx.session_record, active_segment_id=unpooled_seg))
    ctx2_seg = replace(ctx2, session_record=replace(ctx2.session_record, active_segment_id=unpooled_seg))
    leak_specs_r5 = [
        ("leak-build-val", {"note": f"built={BUILD_DIGEST}"}, ctx.target_profile, "seg-01"),
        ("leak-build-key", {BUILD_DIGEST: "v"}, ctx.target_profile, "seg-01"),
        ("leak-activeseg-val", {"note": f"seg={unpooled_seg}"}, ctx.target_profile, "seg-01"),
        ("leak-activeseg-key", {unpooled_seg: "v"}, ctx.target_profile, "seg-01"),
    ]
    leak_cands_r5 = [
        make_candidate(
            item_id=iid,
            sequence=10 + idx,
            recorded_at="2026-12-06T09:15:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content=c_dict,  # type: ignore[arg-type]
            profile=prof,
            segment_id=seg_id,
        )
        for idx, (iid, c_dict, prof, seg_id) in enumerate(leak_specs_r5)
    ]
    p_r5_tok = prepare_review_job(
        live=replace(ctx_seg, last_verified_model_call_seq=30), candidates=[*items, *leak_cands_r5]
    )
    assert p_r5_tok.job is not None
    assert [(e.item_id, e.reason) for e in p_r5_tok.exclusions] == [
        (iid, ExclusionReason.DERIVED_FIELD_CARRYING_REF) for iid, _, _, _ in leak_specs_r5
    ]
    assert p_r5_tok.job.outbound_payload.canonical_bytes == expected_bytes

    new_leak_b = make_candidate(
        item_id="new-leak-build",
        sequence=5,
        recorded_at="2026-12-06T09:16:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"meta": BUILD_DIGEST, unpooled_seg: "x"},
        profile=sec_prof,
        segment_id="seg-src-01",
    )
    p_new_tok = prepare_review_job(live=ctx2_seg, candidates=[items2[0], new_leak_b])
    assert p_new_tok.job is not None
    assert [(e.item_id, e.reason) for e in p_new_tok.exclusions] == [
        ("new-leak-build", ExclusionReason.DERIVED_FIELD_CARRYING_REF)
    ]
    assert p_new_tok.job.outbound_payload.canonical_bytes == expected2

    # Recheck also excludes build_digest / active_segment_id tokens
    for bad_tok_cand in (leak_cands_r5[0], leak_cands_r5[2]):
        raw_t5 = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": bad_tok_cand.content}
        ])
        win_t5 = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_tok_cand.source_ref,)
        )
        job_t5 = replace(
            p_r5_tok.job,
            internal_metadata=replace(
                p_r5_tok.job.internal_metadata,
                source_refs=(bad_tok_cand.source_ref,),
                lineage=bad_tok_cand.lineage,
                branch=ReviewSendBranch.RESEND,
                internal_receipt_ids=bad_tok_cand.internal_receipt_ids,
                item_lineages=((bad_tok_cand.source_ref, bad_tok_cand.lineage),),
                window_digest=win_t5,
            ),
            selected_items=(SelectedReviewItem(bad_tok_cand, ReviewSendBranch.RESEND),),
            outbound_payload=replace(
                p_r5_tok.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", bad_tok_cand.content),),
                canonical_bytes=raw_t5,
                payload_digest=digest_bytes(raw_t5),
            ),
        )
        g_t5 = recheck_before_send(job=job_t5, live=replace(ctx_seg, last_verified_model_call_seq=30))
        assert g_t5.allowed_to_send is False and g_t5.blocked_reason == "source_unavailable"

    # M1: plain-string declared_exposure ("local_only", "unknown", etc.) rejected at construction
    for bad_exp in ("local_only", "unknown", "sent_to_recipient"):
        with pytest.raises(BrainError) as exc_exp:
            make_candidate(
                item_id=f"bad-exp-{bad_exp}",
                sequence=1,
                recorded_at="2026-12-06T09:10:00Z",
                source_kind=ReviewSourceKind.FILTERED_TURN,
                summary_kind="user",
                content={"text": "bad exposure type"},
                profile=ctx.target_profile,
                declared_exposure=bad_exp,  # type: ignore[arg-type]
            )
        assert exc_exp.value.code is ErrorCode.INVALID_INPUT

    # Even if declared_exposure were bypassed via object.__setattr__, evaluation fails closed
    bypassed = replace(items[0], item_id="bypassed-exp")
    object.__setattr__(bypassed, "declared_exposure", "local_only")
    p_bypass = prepare_review_job(live=ctx, candidates=[bypassed])
    assert p_bypass.job is None and p_bypass.exclusions[0].reason is ExclusionReason.UNKNOWN_EXPOSURE

    # M3: Independent sequence-only overrun and timestamp-only overrun with valid model_io proofs
    seq_over = make_candidate(
        item_id="after-seq-only",
        sequence=11,
        recorded_at="2026-12-06T09:15:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_SEQ_ONLY_OVERRUN"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    time_over = make_candidate(
        item_id="after-time-only",
        sequence=10,
        recorded_at="2026-12-06T09:40:01Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_TIME_ONLY_OVERRUN"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    at_boundary = make_candidate(
        item_id="at-exact-boundary",
        sequence=10,
        recorded_at="2026-12-06T09:40:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "BOUNDARY_ALLOWED_BYTES"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    p_cut = prepare_review_job(live=ctx, candidates=[at_boundary, seq_over, time_over])
    assert p_cut.job is not None
    assert [s.candidate.item_id for s in p_cut.job.selected_items] == ["at-exact-boundary"]
    assert [(e.item_id, e.reason) for e in p_cut.exclusions] == [
        ("after-time-only", ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL),
        ("after-seq-only", ExclusionReason.AFTER_LAST_VERIFIED_MODEL_CALL),
    ]
    for over_cand in (seq_over, time_over):
        raw_ov = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": over_cand.content}
        ])
        win_ov = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(over_cand.source_ref,)
        )
        job_ov = replace(
            p_cut.job,
            internal_metadata=replace(
                p_cut.job.internal_metadata,
                source_refs=(over_cand.source_ref,),
                lineage=over_cand.lineage,
                branch=ReviewSendBranch.RESEND,
                internal_receipt_ids=over_cand.internal_receipt_ids,
                item_lineages=((over_cand.source_ref, over_cand.lineage),),
                window_digest=win_ov,
            ),
            selected_items=(SelectedReviewItem(over_cand, ReviewSendBranch.RESEND),),
            outbound_payload=replace(
                p_cut.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", over_cand.content),),
                canonical_bytes=raw_ov,
                payload_digest=digest_bytes(raw_ov),
            ),
        )
        g_ov = recheck_before_send(job=job_ov, live=ctx)
        assert g_ov.allowed_to_send is False and g_ov.blocked_reason == "source_unavailable"
        o_ov = execute_prepared_review(job=job_ov, live=ctx, runner=runner, request_template=req)
        assert o_ov.invoked is False and runner.invocation_count == 0
    pos_r5_runner = FakeSendPointRunner()
    assert execute_prepared_review(
        job=p_cut.job, live=ctx, runner=pos_r5_runner, request_template=req
    ).invoked is True


def test_stage2_round6_event_refs_digest_tokens_strenum_and_clone(tmp_path: Path) -> None:
    """Round-6 F1-F2 + M1/M2/M4: event ObjectRef check, digest/item_id tokens, StrEnum, direct clone."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    req = make_run_request(tmp_path)
    runner = FakeSendPointRunner()
    prep_valid = prepare_review_job(live=ctx, candidates=items)
    assert prep_valid.job is not None

    # F1: Non-"event" source_ref.kind rejected on allowed sources, fallback, digest, metadata, & recheck
    bad_lesson_turn = replace(
        items[1],
        item_id="bad-lesson-turn",
        source_ref=ObjectRef("lesson", "lesson-not-event", 1, items[1].content_digest),
    )
    bad_skill_obs = replace(
        items[0],
        item_id="bad-skill-obs",
        source_ref=ObjectRef("skill", "skill-not-event", 1, items[0].content_digest),
    )
    # Mixed pool: non-event refs excluded cleanly while valid sibling items still send!
    p_f1_mix = prepare_review_job(live=ctx, candidates=[*items, bad_lesson_turn, bad_skill_obs])
    assert p_f1_mix.job is not None
    assert p_f1_mix.job.outbound_payload.canonical_bytes == expected_bytes
    assert [(e.item_id, e.reason) for e in p_f1_mix.exclusions] == [
        ("bad-lesson-turn", ExclusionReason.DISALLOWED_CONTENT_KIND),
        ("bad-skill-obs", ExclusionReason.DISALLOWED_CONTENT_KIND),
    ]
    assert all(r.kind == "event" for r in p_f1_mix.job.internal_metadata.source_refs)

    # Zero-eligible & pre-job / direct fallback must never admit non-event source_ref into material_refs or event_refs
    p_f1_only_bad = prepare_review_job(live=ctx, candidates=[bad_lesson_turn, bad_skill_obs])
    assert p_f1_only_bad.job is None and p_f1_only_bad.blocked_reason == "no_eligible_material"
    assert p_f1_only_bad.fallback is not None and p_f1_only_bad.fallback.material_refs == ()
    fb_f1_direct = build_skill_review_fallback(
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        reason="profile_unverified",
        manual_submission_enabled=True,
        principal=ctx.principal,
        candidates=[bad_lesson_turn, bad_skill_obs, items[1]],
        policy_view=store,
    )
    assert fb_f1_direct.material_refs == (items[1].source_ref,)

    # Direct sinks compute_review_window_digest, ReviewJobInternalMetadata, & SkillReviewFallback reject non-event refs
    with pytest.raises(BrainError) as exc_dig:
        compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_lesson_turn.source_ref,)
        )
    assert exc_dig.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_meta_ref:
        ReviewJobInternalMetadata(
            job_id=ctx.job_id,
            owner_id=OWNER_ID,
            repo_id=REPO_ID,
            checkout_id=CHECKOUT_ID,
            task_id=TASK_ID,
            session_ref=SESSION_REF_B,
            branch=ReviewSendBranch.RESEND,
            target_profile=ctx.target_profile,
            pinned_fingerprint=ctx.current_fingerprint,
            window_digest=prep_valid.window_digest,
            source_refs=(bad_lesson_turn.source_ref,),
            lineage=bad_lesson_turn.lineage,
            internal_receipt_ids=(),
        )
    assert exc_meta_ref.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_fb_ref:
        SkillReviewFallback(
            degraded_code="skill_review_pending",
            task_id=TASK_ID,
            session_ref=SESSION_REF_B,
            source_window_digest=prep_valid.window_digest,
            reason="profile_unverified",
            material_refs=(bad_skill_obs.source_ref,),
            requires_agent_submission=True,
        )
    assert exc_fb_ref.value.code is ErrorCode.INVALID_INPUT

    # recheck_before_send & execute_prepared_review reject non-event SelectedReviewItem upfront (INVALID_INPUT)
    raw_bad_ref = expected_outbound_bytes([
        {"content_kind": "filtered_turn", "summary_kind": "user_correction", "content": bad_lesson_turn.content}
    ])
    job_bad_ref = replace(
        prep_valid.job,
        selected_items=(SelectedReviewItem(bad_lesson_turn, ReviewSendBranch.RESEND),),
        outbound_payload=replace(
            prep_valid.job.outbound_payload,
            items=(OutboundReviewItem("filtered_turn", "user_correction", bad_lesson_turn.content),),
            canonical_bytes=raw_bad_ref,
            payload_digest=digest_bytes(raw_bad_ref),
        ),
    )
    with pytest.raises(BrainError) as exc_bad_ref:
        recheck_before_send(job=job_bad_ref, live=ctx)
    assert exc_bad_ref.value.code is ErrorCode.INVALID_INPUT
    with pytest.raises(BrainError) as exc_bad_exec:
        execute_prepared_review(job=job_bad_ref, live=ctx, runner=runner, request_template=req)
    assert exc_bad_exec.value.code is ErrorCode.INVALID_INPUT
    assert runner.invocation_count == 0

    # F2: profile_config_digest, RecipientProfile digests, & sibling item_id excluded across both branches & recheck
    src_prof2 = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    sib_id_tok = "sib-secret-item-88"
    sib_r6 = make_candidate(
        item_id=sib_id_tok,
        sequence=3,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "Clean sibling"},
        profile=ctx.target_profile,
        segment_id="seg-01",
    )
    leak_f2_specs = [
        ("leak-cfg-digest", {"note": f"cfg={CONFIG_DIGEST}"}),
        ("leak-prov-key", {PROVIDER_OPENROUTER: "v"}),
        ("leak-model-val", {"note": f"m={MODEL_PRIMARY}"}),
        ("leak-acct-key", {ACCOUNT_PRIMARY: "v"}),
        ("leak-sib-itemid", {"note": f"ref={sib_id_tok}"}),
    ]
    leak_f2_cands = [
        make_candidate(
            item_id=iid,
            sequence=10 + idx,
            recorded_at="2026-12-06T09:15:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content=c_dict,  # type: ignore[arg-type]
            profile=ctx.target_profile,
            segment_id="seg-01",
        )
        for idx, (iid, c_dict) in enumerate(leak_f2_specs)
    ]
    p_r6_tok = prepare_review_job(
        live=replace(ctx, last_verified_model_call_seq=30), candidates=[*items, sib_r6, *leak_f2_cands]
    )
    assert p_r6_tok.job is not None
    assert [(e.item_id, e.reason) for e in p_r6_tok.exclusions] == [
        (iid, ExclusionReason.DERIVED_FIELD_CARRYING_REF) for iid, _ in leak_f2_specs
    ]

    # APPROVED_NEW_RECIPIENT branch isolates one token per candidate (ALT_CONFIG_DIGEST, MODEL_ALT, etc.)
    new_f2_specs = [
        ("new-leak-cfg", {"cfg": ALT_CONFIG_DIGEST}),
        ("new-leak-model", {"model": MODEL_ALT}),
        ("new-leak-acct", {"acct": ACCOUNT_SECONDARY}),
        ("new-leak-sib-id", {items2[0].item_id: "k"}),
    ]
    new_f2_leaks = [
        make_candidate(
            item_id=iid,
            sequence=5 + idx,
            recorded_at="2026-12-06T09:16:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content=c_dict,  # type: ignore[arg-type]
            profile=src_prof2,
            segment_id="seg-src-01",
        )
        for idx, (iid, c_dict) in enumerate(new_f2_specs)
    ]
    ctx2_hi = replace(ctx2, last_verified_model_call_seq=30)
    p_new_r6 = prepare_review_job(live=ctx2_hi, candidates=[items2[0], *new_f2_leaks])
    assert p_new_r6.job is not None
    assert [(e.item_id, e.reason) for e in p_new_r6.exclusions] == [
        (iid, ExclusionReason.DERIVED_FIELD_CARRYING_REF) for iid, _ in new_f2_specs
    ]
    assert p_new_r6.job.outbound_payload.canonical_bytes == expected2
    # Recheck also rejects isolated ALT_CONFIG_DIGEST / MODEL_ALT / ACCOUNT_SECONDARY / sibling item_id leaks
    for new_c in new_f2_leaks:
        raw_n = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": new_c.content}
        ])
        win_n = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(new_c.source_ref,)
        )
        job_n = replace(
            p_new_r6.job,
            internal_metadata=replace(
                p_new_r6.job.internal_metadata,
                source_refs=(new_c.source_ref,),
                lineage=new_c.lineage,
                branch=ReviewSendBranch.APPROVED_NEW_RECIPIENT,
                internal_receipt_ids=new_c.internal_receipt_ids,
                item_lineages=((new_c.source_ref, new_c.lineage),),
                window_digest=win_n,
            ),
            selected_items=(SelectedReviewItem(new_c, ReviewSendBranch.APPROVED_NEW_RECIPIENT),),
            outbound_payload=replace(
                p_new_r6.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", new_c.content),),
                canonical_bytes=raw_n,
                payload_digest=digest_bytes(raw_n),
            ),
        )
        g_n = recheck_before_send(job=job_n, live=ctx2_hi, fallback_candidates=[])
        assert g_n.allowed_to_send is False and g_n.blocked_reason == "source_unavailable"

    # Recheck with fallback_candidates=[] also catches profile/config/sibling item_id leaks
    for bad_c in (leak_f2_cands[0], leak_f2_cands[2], leak_f2_cands[4]):
        raw_r6 = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": bad_c.content}
        ])
        win_r6 = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_c.source_ref,)
        )
        job_r6 = replace(
            p_r6_tok.job,
            internal_metadata=replace(
                p_r6_tok.job.internal_metadata,
                source_refs=(bad_c.source_ref,),
                lineage=bad_c.lineage,
                branch=ReviewSendBranch.RESEND,
                internal_receipt_ids=bad_c.internal_receipt_ids,
                item_lineages=((bad_c.source_ref, bad_c.lineage),),
                window_digest=win_r6,
            ),
            selected_items=(SelectedReviewItem(bad_c, ReviewSendBranch.RESEND),),
            outbound_payload=replace(
                p_r6_tok.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", bad_c.content),),
                canonical_bytes=raw_r6,
                payload_digest=digest_bytes(raw_r6),
            ),
        )
        g_r6 = recheck_before_send(
            job=job_r6, live=replace(ctx, last_verified_model_call_seq=30), fallback_candidates=[]
        )
        assert g_r6.allowed_to_send is False and g_r6.blocked_reason == "source_unavailable"

    # M1: Bypassed plain-string "sent_to_recipient" (StrEnum == str trap) & plain-string SessionState fail closed
    for raw_exp in ("local_only", "sent_to_recipient", "unknown"):
        byp = replace(items[0], item_id=f"byp-{raw_exp}")
        object.__setattr__(byp, "declared_exposure", raw_exp)
        p_byp = prepare_review_job(live=ctx, candidates=[byp])
        assert p_byp.job is None and p_byp.exclusions[0].reason is ExclusionReason.UNKNOWN_EXPOSURE
        # Also test recheck_before_send on a clean copied candidate bypassed post-prepare
        cand_rec = replace(items[0])
        p_single = prepare_review_job(live=ctx, candidates=[cand_rec])
        assert p_single.job is not None
        object.__setattr__(p_single.job.selected_items[0].candidate, "declared_exposure", raw_exp)
        g_byp = recheck_before_send(job=p_single.job, live=ctx)
        assert g_byp.allowed_to_send is False and g_byp.blocked_reason == "source_unavailable"

    byp_sr = replace(ctx.session_record)
    object.__setattr__(byp_sr, "state", "ended")
    p_sr_byp = prepare_review_job(live=replace(ctx, session_record=byp_sr), candidates=items)
    assert p_sr_byp.job is None and p_sr_byp.blocked_reason == "session_still_active"

    # M2: Direct ReviewCandidateItem(...) instantiation (without make_candidate deepcopy) detaches nested_src
    direct_dict: dict[str, object] = {"role": "user", "text": "Direct detach", "steps": ["step-a"]}
    direct_bytes = canonical_json(direct_dict)
    direct_dig = digest_bytes(direct_bytes)
    direct_ref = ObjectRef("event", "src-direct-m2", 1, direct_dig)
    direct_cand = ReviewCandidateItem(
        item_id="direct-alias-m2",
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=SESSION_REF_B,
        sequence=1,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        source_ref=direct_ref,
        content=direct_dict,  # type: ignore[arg-type]
        content_digest=direct_dig,
        channel_kind="model_io",
        source_segment=items[1].source_segment,
        model_exchange=replace(items[1].model_exchange, item_digest=direct_dig)
        if items[1].model_exchange is not None
        else None,
        lineage=frozenset({LineageRef(OWNER_ID, REPO_ID, direct_ref)}),
        declared_exposure=ExposureEvidence.SENT_TO_RECIPIENT,
    )
    direct_dict["text"] = "LEAK_DIRECT_TOP"
    assert isinstance(direct_dict["steps"], list)
    direct_dict["steps"].append("LEAK_DIRECT_NESTED")
    assert direct_cand.content == {"role": "user", "text": "Direct detach", "steps": ["step-a"]}
    p_direct = prepare_review_job(live=ctx, candidates=[direct_cand])
    assert p_direct.job is not None
    assert b"LEAK_DIRECT" not in p_direct.job.outbound_payload.canonical_bytes
    assert execute_prepared_review(
        job=p_direct.job, live=ctx, runner=runner, request_template=req
    ).invoked is True

    # M4: Late own-repo egress disablement caught at final _post_scan_confirm policy read
    _, store2_m4, items2_m4, _ = build_dataset_2_new_recipient()

    class LateEgressOffView(ReviewPolicyStoreView):
        def __init__(self, inner: FakePolicyStore) -> None:
            self._inner = inner
            self._repo_reads = 0

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            self._repo_reads += 1
            pol = self._inner.get_repo_policy(repo_id)
            if pol is not None and repo_id == REPO_ID and self._repo_reads >= 10:
                return replace(pol, provider_egress_enabled=False)
            return pol

        def is_quarantined(self, digest: str) -> bool:
            return self._inner.is_quarantined(digest)

        def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
            return self._inner.is_tombstoned(holder_kind, holder_id)

        def has_read_acl(
            self, principal: Principal, *, owner_id: str, repo_id: str, checkout_id: str | None, source_ref: ObjectRef
        ) -> bool:
            return self._inner.has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

        def is_source_expired(self, source_ref: ObjectRef) -> bool:
            return self._inner.is_source_expired(source_ref)

        def find_new_recipient_approval(
            self, *, owner_id: str, repo_id: str, target_profile: RecipientProfile
        ) -> NewRecipientApproval | None:
            return self._inner.find_new_recipient_approval(
                owner_id=owner_id, repo_id=repo_id, target_profile=target_profile
            )

    p_late_m4 = prepare_review_job(
        live=replace(ctx2, policy_view=LateEgressOffView(store2_m4)), candidates=[items2_m4[0]]
    )
    assert p_late_m4.job is None and p_late_m4.blocked_reason == "source_unavailable"


def test_stage2_round7_token_digests_item_lineages_and_branch_identity(tmp_path: Path) -> None:
    """Round-7 F2-F4: content_digest/item_digest pool tokens, per-item lineage map, StrEnum branch identity."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    req = make_run_request(tmp_path)
    runner = FakeSendPointRunner()
    prep_valid = prepare_review_job(live=ctx, candidates=items)
    assert prep_valid.job is not None

    # F2: Excluded sibling's distinct content_digest and model_exchange.item_digest filtered on prepare & recheck
    excl_content_dig = digest_bytes(b"distinct-excl-content-digest-r7")
    excl_mx_dig = digest_bytes(b"distinct-excl-mx-digest-r7")
    sib_bad_dig = make_candidate(
        item_id="excl-bad-digests-r7",
        sequence=3,
        recorded_at="2026-12-06T09:12:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "tampered sibling digests"},
        profile=ctx.target_profile,
        segment_id="seg-01",
        content_digest=excl_content_dig,
        exchange_digest=excl_mx_dig,
    )
    leak_dig_cands = [
        make_candidate(
            item_id="leak-sib-content-dig",
            sequence=10,
            recorded_at="2026-12-06T09:15:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={"dig": excl_content_dig},
            profile=ctx.target_profile,
            segment_id="seg-01",
        ),
        make_candidate(
            item_id="leak-sib-mx-dig",
            sequence=11,
            recorded_at="2026-12-06T09:16:00Z",
            source_kind=ReviewSourceKind.FILTERED_TURN,
            summary_kind="user",
            content={excl_mx_dig: "leaked"},
            profile=ctx.target_profile,
            segment_id="seg-01",
        ),
    ]
    p_f2_r7 = prepare_review_job(
        live=replace(ctx, last_verified_model_call_seq=30), candidates=[*items, sib_bad_dig, *leak_dig_cands]
    )
    assert p_f2_r7.job is not None
    assert [(e.item_id, e.reason) for e in p_f2_r7.exclusions] == [
        ("excl-bad-digests-r7", ExclusionReason.DIGEST_MISMATCH),
        ("leak-sib-content-dig", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        ("leak-sib-mx-dig", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
    ]
    assert p_f2_r7.job.outbound_payload.canonical_bytes == expected_bytes

    # Also test recheck_before_send(..., fallback_candidates=[]) for excluded sibling digest leaks
    for bad_d in leak_dig_cands:
        raw_d = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": bad_d.content}
        ])
        win_d = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_d.source_ref,)
        )
        job_d = replace(
            p_f2_r7.job,
            internal_metadata=replace(
                p_f2_r7.job.internal_metadata,
                source_refs=(bad_d.source_ref,),
                lineage=bad_d.lineage,
                branch=ReviewSendBranch.RESEND,
                internal_receipt_ids=bad_d.internal_receipt_ids,
                item_lineages=((bad_d.source_ref, bad_d.lineage),),
                window_digest=win_d,
            ),
            selected_items=(SelectedReviewItem(bad_d, ReviewSendBranch.RESEND),),
            outbound_payload=replace(
                p_f2_r7.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", bad_d.content),),
                canonical_bytes=raw_d,
                payload_digest=digest_bytes(raw_d),
            ),
        )
        g_d = recheck_before_send(
            job=job_d, live=replace(ctx, last_verified_model_call_seq=30), fallback_candidates=[]
        )
        assert g_d.allowed_to_send is False and g_d.blocked_reason == "source_unavailable"

    # Also test APPROVED_NEW_RECIPIENT with isolated single-digest candidates (prepare + recheck) & positive twin
    src_prof2 = items2[0].source_segment.profile if items2[0].source_segment else ctx2.target_profile
    leak_new_content_dig = make_candidate(
        item_id="new-leak-content-dig",
        sequence=5,
        recorded_at="2026-12-06T09:17:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"c": excl_content_dig},
        profile=src_prof2,
        segment_id="seg-src-01",
    )
    leak_new_mx_dig = make_candidate(
        item_id="new-leak-mx-dig",
        sequence=6,
        recorded_at="2026-12-06T09:18:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"m": excl_mx_dig},
        profile=src_prof2,
        segment_id="seg-src-01",
    )
    p2_f2_r7 = prepare_review_job(
        live=ctx2, candidates=[items2[0], sib_bad_dig, leak_new_content_dig, leak_new_mx_dig]
    )
    assert p2_f2_r7.job is not None
    assert p2_f2_r7.job.outbound_payload.canonical_bytes == expected2
    assert [(e.item_id, e.reason) for e in p2_f2_r7.exclusions] == [
        ("excl-bad-digests-r7", ExclusionReason.DIGEST_MISMATCH),
        ("new-leak-content-dig", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
        ("new-leak-mx-dig", ExclusionReason.DERIVED_FIELD_CARRYING_REF),
    ]
    for bad_new_d in (leak_new_content_dig, leak_new_mx_dig):
        raw_new_d = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user", "content": bad_new_d.content}
        ])
        win_new_d = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_new_d.source_ref,)
        )
        job_new_d = replace(
            p2_f2_r7.job,
            internal_metadata=replace(
                p2_f2_r7.job.internal_metadata,
                source_refs=(bad_new_d.source_ref,),
                lineage=bad_new_d.lineage,
                branch=ReviewSendBranch.APPROVED_NEW_RECIPIENT,
                internal_receipt_ids=bad_new_d.internal_receipt_ids,
                item_lineages=((bad_new_d.source_ref, bad_new_d.lineage),),
                window_digest=win_new_d,
            ),
            selected_items=(SelectedReviewItem(bad_new_d, ReviewSendBranch.APPROVED_NEW_RECIPIENT),),
            outbound_payload=replace(
                p2_f2_r7.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user", bad_new_d.content),),
                canonical_bytes=raw_new_d,
                payload_digest=digest_bytes(raw_new_d),
            ),
        )
        g_new_d = recheck_before_send(
            job=job_new_d, live=replace(ctx2, last_verified_model_call_seq=30), fallback_candidates=[]
        )
        assert g_new_d.allowed_to_send is False and g_new_d.blocked_reason == "source_unavailable"

    # F3: Moving inherited LineageRef between two selected items preserving union must fail recheck
    repo_lin_a = "repo-lin-a-r7"
    repo_lin_b = "repo-lin-b-r7"
    store.repo_policies[repo_lin_a] = RepoPolicy(repo_lin_a, OWNER_ID, provider_egress_enabled=True)
    store.repo_policies[repo_lin_b] = RepoPolicy(repo_lin_b, OWNER_ID, provider_egress_enabled=True)
    lref_a = LineageRef(OWNER_ID, repo_lin_a, ObjectRef("lesson", "l-a-r7", 1, digest_bytes(b"la-r7")))
    lref_b = LineageRef(OWNER_ID, repo_lin_b, ObjectRef("lesson", "l-b-r7", 1, digest_bytes(b"lb-r7")))
    cand_a = replace(items[1], lineage=items[1].lineage | frozenset({lref_a}))
    cand_b = replace(items[0], lineage=items[0].lineage | frozenset({lref_b}))
    p_pair_lin = prepare_review_job(live=ctx, candidates=[cand_a, cand_b])
    assert p_pair_lin.job is not None
    swapped_cand_a = replace(cand_a, lineage=items[1].lineage | frozenset({lref_b}))
    swapped_cand_b = replace(cand_b, lineage=items[0].lineage | frozenset({lref_a}))
    swapped_job = replace(
        p_pair_lin.job,
        selected_items=(
            SelectedReviewItem(swapped_cand_a, ReviewSendBranch.RESEND),
            SelectedReviewItem(swapped_cand_b, ReviewSendBranch.RESEND),
        ),
    )
    assert frozenset(r for s in swapped_job.selected_items for r in s.candidate.lineage) == (
        p_pair_lin.job.internal_metadata.lineage
    )
    with pytest.raises(BrainError) as exc_swap:
        recheck_before_send(job=swapped_job, live=ctx)
    assert exc_swap.value.code is ErrorCode.INVALID_INPUT

    # F4: SelectedReviewItem and ReviewJobInternalMetadata reject plain-string ReviewSendBranch (construction & bypass)
    for bad_branch in ("resend", "approved_new_recipient", "unknown"):
        with pytest.raises(BrainError) as exc_sb:
            SelectedReviewItem(items[0], bad_branch)  # type: ignore[arg-type]
        assert exc_sb.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as exc_mb:
            replace(prep_valid.job.internal_metadata, branch=bad_branch)  # type: ignore[arg-type]
        assert exc_mb.value.code is ErrorCode.INVALID_INPUT

    byp_sel = SelectedReviewItem(prep_valid.job.selected_items[0].candidate, ReviewSendBranch.RESEND)
    object.__setattr__(byp_sel, "branch", "resend")
    job_byp_branch = replace(prep_valid.job, selected_items=(byp_sel, prep_valid.job.selected_items[1]))
    g_byp_b = recheck_before_send(job=job_byp_branch, live=ctx)
    assert g_byp_b.allowed_to_send is False and g_byp_b.blocked_reason == "source_unavailable"
    p_single_new = prepare_review_job(live=ctx2, candidates=[items2[0]])
    assert p_single_new.job is not None
    byp_new = SelectedReviewItem(items2[0], ReviewSendBranch.APPROVED_NEW_RECIPIENT)
    object.__setattr__(byp_new, "branch", "approved_new_recipient")
    job_byp_new = replace(p_single_new.job, selected_items=(byp_new,))
    g_byp_new = recheck_before_send(job=job_byp_new, live=ctx2)
    assert g_byp_new.allowed_to_send is False and g_byp_new.blocked_reason == "source_unavailable"

    # Mixed RESEND + APPROVED_NEW_RECIPIENT item_lineages + meta.branch bypass tests
    store2.repo_policies[repo_lin_a] = RepoPolicy(repo_lin_a, OWNER_ID, provider_egress_enabled=True)
    store2.repo_policies[repo_lin_b] = RepoPolicy(repo_lin_b, OWNER_ID, provider_egress_enabled=True)
    mix_resend = make_candidate(
        item_id="mix-resend-r7",
        sequence=2,
        recorded_at="2026-12-06T09:13:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "pytest -q", "exit_code": 0},
        profile=ctx2.target_profile,
        segment_id="seg-tgt-01",
        extra_lineage=(lref_a,),
    )
    mix_new = replace(items2[0], item_id="mix-new-r7", sequence=1, lineage=items2[0].lineage | frozenset({lref_b}))
    p_mix_r7 = prepare_review_job(live=ctx2, candidates=[mix_new, mix_resend])
    assert p_mix_r7.job is not None
    assert p_mix_r7.job.internal_metadata.item_lineages == (
        (mix_new.source_ref, mix_new.lineage),
        (mix_resend.source_ref, mix_resend.lineage),
    )
    swapped_meta_mix = replace(
        p_mix_r7.job,
        internal_metadata=replace(
            p_mix_r7.job.internal_metadata,
            item_lineages=(
                (mix_new.source_ref, mix_resend.lineage),
                (mix_resend.source_ref, mix_new.lineage),
            ),
        ),
    )
    with pytest.raises(BrainError) as exc_mix_swap:
        recheck_before_send(job=swapped_meta_mix, live=ctx2)
    assert exc_mix_swap.value.code is ErrorCode.INVALID_INPUT
    omitted_lin_job = replace(
        p_mix_r7.job,
        internal_metadata=replace(p_mix_r7.job.internal_metadata, item_lineages=()),
    )
    with pytest.raises(BrainError) as exc_omit:
        recheck_before_send(job=omitted_lin_job, live=ctx2)
    assert exc_omit.value.code is ErrorCode.INVALID_INPUT

    byp_meta = replace(p_single_new.job.internal_metadata)
    object.__setattr__(byp_meta, "branch", "approved_new_recipient")
    with pytest.raises(BrainError) as exc_bm:
        recheck_before_send(job=replace(p_single_new.job, internal_metadata=byp_meta), live=ctx2)
    assert exc_bm.value.code is ErrorCode.INVALID_INPUT
    assert runner.invocation_count == 0
    assert execute_prepared_review(
        job=p_mix_r7.job, live=ctx2, runner=runner, request_template=req
    ).invoked is True


def test_stage2_round8_post_run_snapshot_tombstone_and_early_window_digest(tmp_path: Path) -> None:
    """Round-8 F1/F2/M1: fresh post-run snapshot, canonical event tombstone, and early window_digest."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    turn_cand = next(i for i in items if i.item_id == "turn-1")
    obs_cand = next(i for i in items if i.item_id == "obs-2")
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    req = make_run_request(tmp_path)

    # F1: post-run fallback in execute_prepared_review uses post_run_policy_view_factory, not frozen view
    def snapshot_copy(src: FakePolicyStore) -> FakePolicyStore:
        return copy.deepcopy(src)

    class HookedRunner(FakeSendPointRunner):
        def __init__(
            self,
            *,
            spawned: bool = True,
            timed_out: bool = False,
            exit_code: int = 0,
            on_run: Callable[[], None] | None = None,
        ) -> None:
            super().__init__(exit_code=exit_code, timed_out=timed_out)
            self._spawned = spawned
            self._on_run = on_run

        def run(
            self,
            *,
            receipt: ReviewHostReceipt | None,
            current_fingerprint: ReviewProfileFingerprint,
            request: ReviewRunRequest,
            now: datetime | None = None,
        ) -> ReviewRunResult:
            res = super().run(receipt=receipt, current_fingerprint=current_fingerprint, request=request, now=now)
            if self._on_run is not None:
                self._on_run()
            if not self._spawned:
                return replace(res, spawned=False, exit_code=None, fallback_reason="runner_not_spawned")
            return res

    # (a) exit_code=1 + ACL revoked on obs-2 during runner.run (pre-run snapshot stays frozen permissive)
    frozen_pre_a = snapshot_copy(store)
    live_post_a = snapshot_copy(store)
    calls_a: list[int] = []

    def revoke_obs_acl_during_run() -> None:
        live_post_a.denied_acl_sources.add((ctx.principal.principal_id, obs_cand.source_ref.id))

    def factory_a() -> FakePolicyStore:
        calls_a.append(1)
        return snapshot_copy(live_post_a)

    out_a = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=frozen_pre_a),
        runner=HookedRunner(exit_code=1, on_run=revoke_obs_acl_during_run),
        request_template=req,
        post_run_policy_view_factory=factory_a,
    )
    assert out_a.invoked is True and len(calls_a) == 1
    assert out_a.fallback is not None and out_a.fallback.reason == "runner_failed"
    assert out_a.fallback.material_refs == (turn_cand.source_ref,)

    # (b) timed_out=True + turn-1 quarantined & obs-2 expired/tombstoned during runner.run
    frozen_pre_b = snapshot_copy(store)
    live_post_b = snapshot_copy(store)
    out_b = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=frozen_pre_b),
        runner=HookedRunner(
            timed_out=True,
            on_run=lambda: live_post_b.quarantined_digests.add(turn_cand.source_ref.digest),
        ),
        request_template=req,
        post_run_policy_view_factory=lambda: snapshot_copy(live_post_b),
    )
    assert out_b.invoked is True and out_b.fallback is not None
    assert out_b.fallback.reason == "deadline_exceeded"
    assert out_b.fallback.material_refs == (obs_cand.source_ref,)

    frozen_pre_b2 = snapshot_copy(store)
    live_post_b2 = snapshot_copy(store)

    def tombstone_and_expire_during_run() -> None:
        live_post_b2.tombstoned_holders.add((turn_cand.source_ref.kind, turn_cand.source_ref.id))
        live_post_b2.expired_digests.add(obs_cand.source_ref.digest)

    out_b2 = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=frozen_pre_b2),
        runner=HookedRunner(timed_out=True, on_run=tombstone_and_expire_during_run),
        request_template=req,
        post_run_policy_view_factory=lambda: snapshot_copy(live_post_b2),
    )
    assert out_b2.invoked is True and out_b2.fallback is not None and out_b2.fallback.material_refs == ()

    # (c) spawned=False + manual_submission_enabled=False toggled during runner.run -> blocked_by_policy
    frozen_pre_c = snapshot_copy(store)
    live_post_c = snapshot_copy(store)

    def disable_manual_during_run() -> None:
        pol = live_post_c.repo_policies[REPO_ID]
        live_post_c.repo_policies[REPO_ID] = replace(pol, manual_submission_enabled=False)

    out_c = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=frozen_pre_c),
        runner=HookedRunner(spawned=False, on_run=disable_manual_during_run),
        request_template=req,
        post_run_policy_view_factory=lambda: snapshot_copy(live_post_c),
    )
    assert out_c.invoked is True and out_c.fallback is not None
    assert out_c.fallback.reason == "blocked_by_policy"
    assert out_c.fallback.material_refs is None and "material_refs" not in out_c.fallback.to_dict()
    assert out_c.fallback.requires_agent_submission is False

    # (d) Positive twins: clean success does NOT invoke post_run_policy_view_factory; clean fail keeps all refs
    calls_ok: list[int] = []

    def factory_ok() -> FakePolicyStore:
        calls_ok.append(1)
        return snapshot_copy(store)

    out_ok = execute_prepared_review(
        job=prep.job,
        live=ctx,
        runner=FakeSendPointRunner(),
        request_template=req,
        post_run_policy_view_factory=factory_ok,
    )
    assert out_ok.invoked is True and out_ok.fallback is None and calls_ok == []
    calls_fail_clean: list[int] = []

    def factory_fail_clean() -> FakePolicyStore:
        calls_fail_clean.append(1)
        return snapshot_copy(store)

    out_fail_clean = execute_prepared_review(
        job=prep.job,
        live=ctx,
        runner=FakeSendPointRunner(exit_code=1),
        request_template=req,
        post_run_policy_view_factory=factory_fail_clean,
    )
    assert out_fail_clean.invoked is True and len(calls_fail_clean) == 1
    assert out_fail_clean.fallback is not None
    assert out_fail_clean.fallback.material_refs == (turn_cand.source_ref, obs_cand.source_ref)

    # F2: _source_access_error must check canonical (source_ref.kind, source_ref.id) even when holder & lineage differ
    sep_lin = LineageRef(OWNER_ID, REPO_ID, ObjectRef("event", "evt-separate-lin-r8", 1, digest_bytes(b"sep-lin-r8")))
    alt_holder_cand = replace(
        turn_cand,
        item_id="turn-alt-holder-r8",
        holder_kind="handoff_holder",
        holder_id="holder-separate-r8",
        lineage=frozenset({sep_lin}),
    )
    store.tombstoned_holders.add((alt_holder_cand.source_ref.kind, alt_holder_cand.source_ref.id))
    p_tomb_prep = prepare_review_job(live=ctx, candidates=[alt_holder_cand])
    assert p_tomb_prep.job is None
    assert [(e.item_id, e.reason) for e in p_tomb_prep.exclusions] == [
        ("turn-alt-holder-r8", ExclusionReason.SOURCE_TOMBSTONED)
    ]
    fb_tomb = build_skill_review_fallback(
        owner_id=OWNER_ID, repo_id=REPO_ID, checkout_id=CHECKOUT_ID, task_id=TASK_ID, session_ref=SESSION_REF_B,
        reason="profile_unverified", manual_submission_enabled=True, principal=ctx.principal,
        candidates=[alt_holder_cand, obs_cand], policy_view=store,
    )
    assert fb_tomb.material_refs == (obs_cand.source_ref,)
    store.tombstoned_holders.remove((alt_holder_cand.source_ref.kind, alt_holder_cand.source_ref.id))
    p_alt_live = prepare_review_job(live=ctx, candidates=[alt_holder_cand])
    assert p_alt_live.job is not None
    store.tombstoned_holders.add((alt_holder_cand.source_ref.kind, alt_holder_cand.source_ref.id))
    r_tomb_retry = FakeSendPointRunner()
    exec_tomb_retry = execute_prepared_review(job=p_alt_live.job, live=ctx, runner=r_tomb_retry, request_template=req)
    assert exec_tomb_retry.invoked is False and exec_tomb_retry.gate_outcome.blocked_reason == "source_unavailable"
    assert r_tomb_retry.invocation_count == 0
    store.tombstoned_holders.remove((alt_holder_cand.source_ref.kind, alt_holder_cand.source_ref.id))
    assert (
        execute_prepared_review(job=p_alt_live.job, live=ctx, runner=r_tomb_retry, request_template=req).invoked is True
    )

    # M1: Tampered meta.window_digest fails with INVALID_INPUT BEFORE early fail(...) fallbacks fire
    tampered_win_job = replace(
        prep.job,
        internal_metadata=replace(prep.job.internal_metadata, window_digest=digest_bytes(b"tampered-window-r8")),
    )
    store_post_off = snapshot_copy(store)
    store_post_off.repo_policies[REPO_ID] = replace(
        store_post_off.repo_policies[REPO_ID], post_session_review_enabled=False
    )
    store_manual_off = snapshot_copy(store)
    store_manual_off.repo_policies[REPO_ID] = replace(
        store_manual_off.repo_policies[REPO_ID], manual_submission_enabled=False
    )
    store_acl_rev = snapshot_copy(store)
    store_acl_rev.denied_acl_sources.add((ctx.principal.principal_id, obs_cand.source_ref.id))
    early_tamper_contexts = (
        replace(ctx, quota_remaining=0),
        replace(ctx, host_receipt=None),
        replace(ctx, policy_view=store_post_off),
        replace(ctx, policy_view=store_manual_off),
        replace(ctx, policy_view=store_acl_rev),
    )
    r_m1 = FakeSendPointRunner()
    for bad_ctx in early_tamper_contexts:
        with pytest.raises(BrainError) as exc_win:
            execute_prepared_review(job=tampered_win_job, live=bad_ctx, runner=r_m1, request_template=req)
        assert exc_win.value.code is ErrorCode.INVALID_INPUT
    assert r_m1.invocation_count == 0
    # Positive twin: untampered job under quota_remaining=0 cleanly returns pinned window_digest in fallback
    g_quota_ok = recheck_before_send(job=prep.job, live=replace(ctx, quota_remaining=0))
    assert g_quota_ok.allowed_to_send is False and g_quota_ok.blocked_reason == "quota_exhausted"
    assert g_quota_ok.fallback is not None and g_quota_ok.fallback.source_window_digest == prep.window_digest
    assert execute_prepared_review(
        job=prep.job, live=ctx, runner=r_m1, request_template=req
    ).run_result is not None and r_m1.calls[0].captured_bytes == expected_bytes


def test_stage2_round9_execution_accounting_empty_dedup_and_bool(tmp_path: Path) -> None:
    """Round-9 F1/M1/M2/M3: preserve run_result on fallback error, empty window digest, dedup sel_refs, bool check."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    turn_cand = next(i for i in items if i.item_id == "turn-1")
    obs_cand = next(i for i in items if i.item_id == "obs-2")
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    req = make_run_request(tmp_path)

    # F1: execute_prepared_review preserves run_result when post_run_policy_view_factory or _fb reads fail
    class FailingPolicyReadStore(FakePolicyStore):
        def __init__(self, src: FakePolicyStore, *, fail_in: str) -> None:
            copied = copy.deepcopy(src)
            super().__init__(
                repo_policies=copied.repo_policies,
                quarantined_digests=copied.quarantined_digests,
                tombstoned_holders=copied.tombstoned_holders,
                denied_acl_sources=copied.denied_acl_sources,
                denied_acl_checkouts=copied.denied_acl_checkouts,
                expired_digests=copied.expired_digests,
                approvals=copied.approvals,
                unfiltered_approval_override=copied.unfiltered_approval_override,
            )
            self._fail_in = fail_in

        def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
            if self._fail_in == "get_repo_policy":
                raise sqlite3.OperationalError("database is locked")
            return super().get_repo_policy(repo_id)

        def has_read_acl(
            self,
            principal: Principal,
            *,
            owner_id: str,
            repo_id: str,
            checkout_id: str | None,
            source_ref: ObjectRef,
        ) -> bool:
            if self._fail_in == "has_read_acl":
                raise OSError("acl read i/o failure")
            return super().has_read_acl(
                principal, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id, source_ref=source_ref
            )

    class OutcomeRunner(FakeSendPointRunner):
        def __init__(self, *, spawned: bool = True, timed_out: bool = False, exit_code: int = 0) -> None:
            super().__init__(exit_code=exit_code, timed_out=timed_out)
            self._spawned = spawned

        def run(
            self,
            *,
            receipt: ReviewHostReceipt | None,
            current_fingerprint: ReviewProfileFingerprint,
            request: ReviewRunRequest,
            now: datetime | None = None,
        ) -> ReviewRunResult:
            res = super().run(receipt=receipt, current_fingerprint=current_fingerprint, request=request, now=now)
            if not self._spawned:
                return replace(res, spawned=False, exit_code=None, fallback_reason="runner_not_spawned")
            return res

    def _raise_sqlite() -> ReviewPolicyStoreView:
        raise sqlite3.OperationalError("snapshot open locked")

    def _return_none() -> ReviewPolicyStoreView:
        return None  # type: ignore[return-value]

    def _fail_repo_view() -> ReviewPolicyStoreView:
        return FailingPolicyReadStore(store, fail_in="get_repo_policy")

    def _fail_acl_view() -> ReviewPolicyStoreView:
        return FailingPolicyReadStore(store, fail_in="has_read_acl")

    runner_specs: tuple[
        tuple[str, Callable[[], OutcomeRunner], Callable[[ReviewRunResult], bool]], ...
    ] = (
        ("exit_code", lambda: OutcomeRunner(exit_code=1), lambda r: r.spawned is True and r.exit_code == 1),
        ("timed_out", lambda: OutcomeRunner(timed_out=True), lambda r: r.spawned is True and r.timed_out is True),
        ("non_spawn", lambda: OutcomeRunner(spawned=False), lambda r: r.spawned is False and r.exit_code is None),
    )
    failure_factories: tuple[Callable[[], ReviewPolicyStoreView], ...] = (
        _return_none,
        _raise_sqlite,
        _fail_repo_view,
        _fail_acl_view,
    )
    for _, mk_runner, check_res in runner_specs:
        for bad_factory in failure_factories:
            r_fail = mk_runner()
            out_f1 = execute_prepared_review(
                job=prep.job,
                live=ctx,
                runner=r_fail,
                request_template=req,
                post_run_policy_view_factory=bad_factory,
            )
            assert out_f1.invoked is True and r_fail.invocation_count == 1
            assert out_f1.run_result is not None and check_res(out_f1.run_result)
            assert out_f1.diagnostic_code == "post_run_policy_read_failed"
            assert out_f1.fallback is not None and out_f1.fallback.reason == "policy_read_failed"
            assert out_f1.fallback.material_refs is None
            assert "material_refs" not in out_f1.fallback.to_dict()
            assert out_f1.fallback.requires_agent_submission is False

    # Also protect when default live.policy_view fails post-run without factory override (+ clean positive twin)
    switch_store = FailingPolicyReadStore(store, fail_in="none")

    class ToggleFailRunner(OutcomeRunner):
        def run(
            self,
            *,
            receipt: ReviewHostReceipt | None,
            current_fingerprint: ReviewProfileFingerprint,
            request: ReviewRunRequest,
            now: datetime | None = None,
        ) -> ReviewRunResult:
            res = super().run(receipt=receipt, current_fingerprint=current_fingerprint, request=request, now=now)
            switch_store._fail_in = "get_repo_policy"
            return res

    out_direct_err = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=switch_store),
        runner=ToggleFailRunner(timed_out=True),
        request_template=req,
    )
    assert out_direct_err.invoked is True and out_direct_err.run_result is not None
    assert out_direct_err.run_result.timed_out is True and out_direct_err.fallback is not None
    assert out_direct_err.diagnostic_code == "post_run_policy_read_failed"
    assert out_direct_err.fallback.reason == "policy_read_failed"
    assert out_direct_err.fallback.material_refs is None

    out_direct_ok = execute_prepared_review(
        job=prep.job,
        live=replace(ctx, policy_view=copy.deepcopy(store)),
        runner=OutcomeRunner(exit_code=1),
        request_template=req,
        post_run_policy_view_factory=lambda: copy.deepcopy(store),
    )
    assert out_direct_ok.invoked is True and out_direct_ok.diagnostic_code is None
    assert out_direct_ok.fallback is not None
    assert out_direct_ok.fallback.material_refs == (turn_cand.source_ref, obs_cand.source_ref)

    # M1: Empty selected_items=() validates meta.window_digest upfront against empty window
    empty_win = compute_review_window_digest(task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=())
    empty_tampered_job = replace(
        prep.job,
        selected_items=(),
        internal_metadata=replace(
            prep.job.internal_metadata,
            source_refs=(),
            item_lineages=(),
            window_digest=digest_bytes(b"tampered-empty-window-r9"),
        ),
    )
    r_m1 = FakeSendPointRunner()
    for empty_ctx in (ctx, replace(ctx, quota_remaining=0)):
        with pytest.raises(BrainError) as exc_emp:
            recheck_before_send(job=empty_tampered_job, live=empty_ctx)
        assert exc_emp.value.code is ErrorCode.INVALID_INPUT
        with pytest.raises(BrainError) as exc_emp_exec:
            execute_prepared_review(job=empty_tampered_job, live=empty_ctx, runner=r_m1, request_template=req)
        assert exc_emp_exec.value.code is ErrorCode.INVALID_INPUT
    assert r_m1.invocation_count == 0
    empty_valid_job = replace(
        empty_tampered_job,
        internal_metadata=replace(empty_tampered_job.internal_metadata, window_digest=empty_win),
    )
    g_empty_ok = recheck_before_send(job=empty_valid_job, live=ctx)
    assert g_empty_ok.allowed_to_send is False and g_empty_ok.blocked_reason == "no_eligible_material"
    assert g_empty_ok.fallback is not None and g_empty_ok.fallback.source_window_digest == empty_win

    # M2: Duplicate eligible candidates / shared source_ref deduplicate sel_refs like _readable_binding_refs
    dup_turn = replace(turn_cand, item_id="turn-1-dup")
    p_dup_fail = prepare_review_job(live=replace(ctx, host_receipt=None), candidates=[turn_cand, dup_turn, obs_cand])
    p_dup_ok = prepare_review_job(live=ctx, candidates=[turn_cand, dup_turn, obs_cand])
    assert p_dup_ok.job is not None
    assert p_dup_ok.window_digest == p_dup_fail.window_digest
    assert p_dup_ok.job.internal_metadata.source_refs == (turn_cand.source_ref, obs_cand.source_ref)
    g_dup = recheck_before_send(job=p_dup_ok.job, live=ctx)
    assert g_dup.allowed_to_send is True and g_dup.outbound_bytes == p_dup_ok.job.outbound_payload.canonical_bytes
    assert execute_prepared_review(job=p_dup_ok.job, live=ctx, runner=r_m1, request_template=req).invoked is True

    # M3: mx.completed is not True rejects truthy non-bool strings/ints (aligned with exposure.py:60)
    for bad_completed in ("yes", 1):
        assert turn_cand.model_exchange is not None
        bad_mx_cand = replace(
            turn_cand,
            item_id="bad-mx-bool-r9",
            declared_exposure=None,
            model_exchange=replace(turn_cand.model_exchange),
        )
        assert bad_mx_cand.model_exchange is not None
        object.__setattr__(bad_mx_cand.model_exchange, "completed", bad_completed)
        p_bool = prepare_review_job(live=ctx, candidates=[bad_mx_cand, obs_cand])
        assert p_bool.job is not None
        assert [(e.item_id, e.reason) for e in p_bool.exclusions] == [
            ("bad-mx-bool-r9", ExclusionReason.UNKNOWN_EXPOSURE)
        ]
        raw_bm = expected_outbound_bytes([
            {"content_kind": "filtered_turn", "summary_kind": "user_correction", "content": bad_mx_cand.content}
        ])
        win_bm = compute_review_window_digest(
            task_id=TASK_ID, session_ref=SESSION_REF_B, source_refs=(bad_mx_cand.source_ref,)
        )
        job_bm = replace(
            prep.job,
            internal_metadata=replace(
                prep.job.internal_metadata,
                source_refs=(bad_mx_cand.source_ref,),
                lineage=bad_mx_cand.lineage,
                branch=ReviewSendBranch.RESEND,
                internal_receipt_ids=bad_mx_cand.internal_receipt_ids,
                item_lineages=((bad_mx_cand.source_ref, bad_mx_cand.lineage),),
                window_digest=win_bm,
            ),
            selected_items=(SelectedReviewItem(bad_mx_cand, ReviewSendBranch.RESEND),),
            outbound_payload=replace(
                prep.job.outbound_payload,
                items=(OutboundReviewItem("filtered_turn", "user_correction", bad_mx_cand.content),),
                canonical_bytes=raw_bm,
                payload_digest=digest_bytes(raw_bm),
            ),
        )
        g_bm = recheck_before_send(job=job_bm, live=ctx)
        assert g_bm.allowed_to_send is False and g_bm.blocked_reason == "source_unavailable"
    assert execute_prepared_review(
        job=prep.job, live=ctx, runner=r_m1, request_template=req
    ).run_result is not None and r_m1.calls[-1].captured_bytes == expected_bytes


def test_stage2_round10_policy_read_diagnostic_unhashable_and_approval_bools(tmp_path: Path) -> None:
    """Round-10 F1/M1/M2: policy_read_failed vs blocked_by_policy, unhashable refs, approval bool identity."""
    ctx, store, items, expected_bytes = build_dataset_1_resend()
    turn_cand = next(i for i in items if i.item_id == "turn-1")
    obs_cand = next(i for i in items if i.item_id == "obs-2")
    prep = prepare_review_job(live=ctx, candidates=items)
    assert prep.job is not None
    req = make_run_request(tmp_path)

    # F1 controls: genuine manual_submission_enabled=False and missing RepoPolicy keep blocked_by_policy + None code
    store_manual_off = copy.deepcopy(store)
    store_manual_off.repo_policies[REPO_ID] = replace(
        store_manual_off.repo_policies[REPO_ID], manual_submission_enabled=False
    )
    out_manual_off = execute_prepared_review(
        job=prep.job,
        live=ctx,
        runner=FakeSendPointRunner(exit_code=1),
        request_template=req,
        post_run_policy_view_factory=lambda: store_manual_off,
    )
    assert out_manual_off.invoked is True and out_manual_off.run_result is not None
    assert out_manual_off.diagnostic_code is None
    assert out_manual_off.fallback is not None and out_manual_off.fallback.reason == "blocked_by_policy"
    assert out_manual_off.fallback.material_refs is None and out_manual_off.fallback.requires_agent_submission is False

    store_missing_repo = copy.deepcopy(store)
    del store_missing_repo.repo_policies[REPO_ID]
    out_missing_repo = execute_prepared_review(
        job=prep.job,
        live=ctx,
        runner=FakeSendPointRunner(timed_out=True),
        request_template=req,
        post_run_policy_view_factory=lambda: store_missing_repo,
    )
    assert out_missing_repo.invoked is True and out_missing_repo.run_result is not None
    assert out_missing_repo.diagnostic_code is None
    assert out_missing_repo.fallback is not None and out_missing_repo.fallback.reason == "blocked_by_policy"
    assert out_missing_repo.fallback.material_refs is None

    # F1 additional read error in is_quarantined
    class QuarantineErrStore(FakePolicyStore):
        def is_quarantined(self, digest: str) -> bool:
            raise sqlite3.OperationalError("quarantine table corrupt")

    q_err_store = QuarantineErrStore(repo_policies=copy.deepcopy(store.repo_policies))
    out_q_err = execute_prepared_review(
        job=prep.job,
        live=ctx,
        runner=FakeSendPointRunner(exit_code=1),
        request_template=req,
        post_run_policy_view_factory=lambda: q_err_store,
    )
    assert out_q_err.invoked is True and out_q_err.run_result is not None and out_q_err.run_result.exit_code == 1
    assert out_q_err.diagnostic_code == "post_run_policy_read_failed"
    assert out_q_err.fallback is not None and out_q_err.fallback.reason == "policy_read_failed"
    assert out_q_err.fallback.material_refs is None and "material_refs" not in out_q_err.fallback.to_dict()

    # M1: Unhashable/malformed source_ref raises BrainError(INVALID_INPUT), never TypeError
    assert dedup_event_refs([turn_cand.source_ref, turn_cand.source_ref, obs_cand.source_ref]) == (
        turn_cand.source_ref,
        obs_cand.source_ref,
    )
    for bad_ref in ({"kind": "event", "id": "bad"}, ["event", "bad"]):
        with pytest.raises(BrainError) as exc_dd:
            dedup_event_refs([bad_ref])  # type: ignore[list-item]
        assert exc_dd.value.code is ErrorCode.INVALID_INPUT

        bad_ref_cand = replace(turn_cand)
        object.__setattr__(bad_ref_cand, "source_ref", bad_ref)
        with pytest.raises(BrainError) as exc_meta_dd:
            build_internal_metadata(
                ctx, [SelectedReviewItem(bad_ref_cand, ReviewSendBranch.RESEND)], prep.window_digest
            )
        assert exc_meta_dd.value.code is ErrorCode.INVALID_INPUT

        bad_ref_job = replace(prep.job, selected_items=(SelectedReviewItem(bad_ref_cand, ReviewSendBranch.RESEND),))
        r_unh = FakeSendPointRunner()
        for ctx_unh in (ctx, replace(ctx, quota_remaining=0)):
            with pytest.raises(BrainError) as exc_rc_dd:
                recheck_before_send(job=bad_ref_job, live=ctx_unh)
            assert exc_rc_dd.value.code is ErrorCode.INVALID_INPUT
            with pytest.raises(BrainError) as exc_ex_dd:
                execute_prepared_review(job=bad_ref_job, live=ctx_unh, runner=r_unh, request_template=req)
            assert exc_ex_dd.value.code is ErrorCode.INVALID_INPUT
        assert r_unh.invocation_count == 0

    # M2: Strict bool identity checks on appr.approved is not True & appr.revoked is not False
    ctx2, store2, items2, expected2 = build_dataset_2_new_recipient()
    p2_valid = prepare_review_job(live=ctx2, candidates=[items2[0]])
    assert p2_valid.job is not None
    job2 = p2_valid.job
    mix_resend = make_candidate(
        item_id="mix-resend-r10",
        sequence=2,
        recorded_at="2026-12-06T09:13:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "pytest -q", "exit_code": 0},
        profile=ctx2.target_profile,
        segment_id="seg-tgt-01",
    )
    expected_mix = expected_outbound_bytes([
        {"content_kind": "observed_handoff_item", "summary_kind": "command_exit", "content": mix_resend.content}
    ])

    def check_approval_bypass(field_name: str, bad_val: object) -> None:
        s_bad = copy.deepcopy(store2)
        assert len(s_bad.approvals) == 1
        object.__setattr__(s_bad.approvals[0], field_name, bad_val)
        ctx_bad = replace(ctx2, policy_view=s_bad)
        p_only = prepare_review_job(live=ctx_bad, candidates=[items2[0]])
        assert p_only.job is None and p_only.blocked_reason == "no_eligible_recipient"
        assert [(e.item_id, e.reason) for e in p_only.exclusions] == [
            (items2[0].item_id, ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED)
        ]
        p_mix = prepare_review_job(live=ctx_bad, candidates=[items2[0], mix_resend])
        assert p_mix.job is not None and p_mix.job.outbound_payload.canonical_bytes == expected_mix
        assert [(e.item_id, e.reason) for e in p_mix.exclusions] == [
            (items2[0].item_id, ExclusionReason.RECIPIENT_MISMATCH_UNAPPROVED)
        ]
        r_ap = FakeSendPointRunner()
        ex_ap = execute_prepared_review(job=job2, live=ctx_bad, runner=r_ap, request_template=req)
        assert ex_ap.invoked is False and ex_ap.gate_outcome.blocked_reason == "source_unavailable"
        assert r_ap.invocation_count == 0

    for bad_approved in ("yes", 1):
        check_approval_bypass("approved", bad_approved)
    for bad_revoked in (0, "", None):
        check_approval_bypass("revoked", bad_revoked)

    r_pos2 = FakeSendPointRunner()
    ex_pos2 = execute_prepared_review(job=job2, live=ctx2, runner=r_pos2, request_template=req)
    assert ex_pos2.invoked is True and ex_pos2.diagnostic_code is None and r_pos2.calls[0].captured_bytes == expected2


def test_sp4_2_runtime_provenance_prompt_output_v1_and_no_candidate_marker(trusted_tmp: Path) -> None:
    """SP4-2 runtime: real SQLite provenance, derived OBSERVED_HANDOFF_ITEM, metadata suppression, output v1."""
    import datetime as dt

    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_handoff_factory import build_default_skill_review_service
    from superbrain.core.ids import new_id
    from superbrain.domain.improvement.admission import REVIEW_OUTPUT_VERSION
    from superbrain.domain.improvement.review_output import parse_review_output_v1
    from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
    from superbrain.ports.continuity import ExposureEvidence, RecipientProfile
    from superbrain.ports.kernel import KernelTx
    from superbrain.ports.skill_review import ReviewProfileVerdict
    from superbrain.storage.capture_events import KernelCaptureStore
    from superbrain.storage.idempotency import StagedKernelStore
    from superbrain.storage.sessions import SessionStore
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    model_io_channel = "model_io"

    assert SP4_REVIEW_INPUT_SCOPE == "runtime"
    assert REVIEW_OUTPUT_VERSION == "skill_review_output_v1"

    clock = FakeClock(dt.datetime(2026, 12, 7, 10, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_dir = trusted_tmp / "sp4-2-rt"
    chk_dir = trusted_tmp / "sp4-2-chk"
    chk_dir.mkdir(parents=True)
    rt = open_kernel_job_runtime(root_dir, os_, role="sp4-2-runtime")
    try:
        fp = make_fingerprint()
        rcpt = make_host_receipt(
            fingerprint=fp,
            observed_at=(clock.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        cred = seed_principal_and_credential(
            rt.policy, owner_id=OWNER_ID, harness_id=fp.harness_id, machine_id="mach-sp4-2"
        )
        ws = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-sp4-2",
            checkout_dir=chk_dir,
            remote="https://github.example/dan/repo-sp4-2.git",
        )
        rt.policy.set_repo_policy(
            ws.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=OWNER_ID, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        sessions = SessionStore(rt.store, rt.policy)
        task_id = f"task-{new_id()}"
        raw_sid = f"RAW-SP4-2-{new_id()[:6]}"
        sess = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=fp.harness_id,
            raw_session_id=raw_sid,
            now=clock.now(),
        )
        other_sess = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=fp.harness_id,
            raw_session_id=f"RAW-OTHER-{new_id()[:6]}",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=sess.session_ref,
            now=clock.now(),
        )
        seg_ok = sessions.open_or_switch_segment(
            session_ref=sess.session_ref, checkout_id=ws.checkout_id, profile=fp.recipient_profile, now=clock.now()
        )
        seg_unk = sessions.open_or_switch_segment(
            session_ref=sess.session_ref,
            checkout_id=ws.checkout_id,
            profile=RecipientProfile(
                harness_id=fp.harness_id,
                provider_endpoint_digest="unknown",
                model_config_digest=fp.recipient_profile.model_config_digest,
                account_digest=fp.recipient_profile.account_digest,
            ),
            now=clock.now(),
        )
        cap = KernelCaptureStore(rt.store)

        def _commit_ev(
            *,
            ev_id: str,
            sref: str,
            stream: str,
            seq: int,
            kind: str,
            payload: dict[str, JsonValue],
            meta: dict[str, JsonValue] | None = None,
            segment_id: str | None = None,
            exposure: ExposureEvidence | None = None,
            model_call_id: str | None = None,
        ) -> tuple[str, str]:
            clock.advance(dt.timedelta(seconds=1))
            rec = CaptureEventRecord(
                event_id=ev_id,
                producer_stream=stream,
                sequence=seq,
                harness_id=fp.harness_id,
                kind=kind,
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload=payload,
                session_ref=sref,
                source_metadata=dict(meta or {"channel_kind": model_io_channel}),
            )
            body = canonical_json(payload)
            dig = digest_bytes(body)
            staged = StagedCaptureEvent(
                record=rec,
                payload_bytes=body,
                payload_digest=dig,
                source="tool_observed",
                source_verification="verified_host",
            )
            def _link_tx(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
                sessions.link_committed_event_in_tx(
                    db,
                    event=r.record,
                    payload_digest=r.payload_digest,
                    repo_id=ws.repo_id,
                    checkout_id=ws.checkout_id,
                )

            cap.commit_staged_batch(
                producer_stream=stream,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id,
                events=(staged,),
                gaps=(),
                now=clock.now(),
                on_event_committed_in_tx=_link_tx,
            )
            if segment_id is not None and exposure is not None:
                sessions.record_capture_exposure(
                    event_id=ev_id, item_ref=ev_id, item_digest=dig, segment_id=segment_id,
                    exposure_evidence=exposure, completed_model_call_id=model_call_id, recorded_at=clock.now(),
                )
            return ev_id, dig

        # Eligible turn 1 & 2 (canonically ordered by sequence / event_id)
        e1_id, e1_dig = _commit_ev(
            ev_id="evt-rt-002", sref=sess.session_ref, stream="st-main", seq=2, kind="tool_post",
            payload={"command": "pytest -q", "exit_code": 0, "signal": "error_fixed"},
            meta={"channel_kind": model_io_channel, "summary_kind": "command_exit"},
            segment_id=seg_ok.segment_id, exposure=ExposureEvidence.SENT_TO_RECIPIENT, model_call_id="mc-1",
        )
        e2_id, _e2_dig = _commit_ev(
            ev_id="evt-rt-001", sref=sess.session_ref, stream="st-main", seq=1, kind="user_prompt",
            payload={"text": "No, always check pinned handle first"},
            meta={"channel_kind": model_io_channel, "summary_kind": "user_correction"},
            segment_id=seg_ok.segment_id, exposure=ExposureEvidence.SENT_TO_RECIPIENT, model_call_id="mc-1",
        )
        # Disqualified events:
        _commit_ev(
            ev_id="evt-local", sref=sess.session_ref, stream="st-main", seq=3, kind="tool_post",
            payload={"text": "EXCLUDED_LOCAL_ONLY"}, meta={"channel_kind": "local_capture", "summary_kind": "user"},
            segment_id=seg_ok.segment_id, exposure=ExposureEvidence.LOCAL_ONLY, model_call_id=None,
        )
        _commit_ev(
            ev_id="evt-unk-prof", sref=sess.session_ref, stream="st-main", seq=4, kind="user_prompt",
            payload={"text": "EXCLUDED_INCOMPLETE_PROFILE"},
            meta={"channel_kind": model_io_channel, "summary_kind": "user"},
            segment_id=seg_unk.segment_id, exposure=ExposureEvidence.SENT_TO_RECIPIENT, model_call_id="mc-unk",
        )
        _commit_ev(
            ev_id="evt-after-cutoff", sref=sess.session_ref, stream="st-main", seq=5, kind="user_prompt",
            payload={"text": "EXCLUDED_AFTER_MODEL_CALL"},
            meta={"channel_kind": "local_capture", "summary_kind": "user"},
        )
        _commit_ev(
            ev_id="evt-cross-sess", sref=other_sess.session_ref, stream="st-other", seq=1, kind="user_prompt",
            payload={"text": "EXCLUDED_CROSS_SESSION"}, meta={"channel_kind": model_io_channel, "summary_kind": "user"},
        )
        _commit_ev(
            ev_id="evt-leak-meta", sref=sess.session_ref, stream="st-leak", seq=2, kind="user_prompt",
            payload={"text": f"leak {task_id} forbidden"},
            meta={"channel_kind": model_io_channel, "summary_kind": "user"},
            segment_id=seg_ok.segment_id, exposure=ExposureEvidence.SENT_TO_RECIPIENT, model_call_id="mc-1",
        )
        # Also record derived observed handoff item + brain-only agent handoff patch
        obs_payload = canonical_json({
            "item_count": 1,
            "source_events": [["st-main", 2, e1_id, e1_dig]],
            "items": [["command_exit", e1_id, e1_dig]],
            "test_runs": [{"command": "pytest -q", "exit_code": 0, "recorded_at": "2026-12-07T10:00:01Z"}],
            "error_signatures": [],
            "modified_files": [],
            "user_corrections": [],
            "last_event_at": clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "long_running": None,
            "long_running_source": None,
        })
        obs_dig = digest_bytes(obs_payload)
        obs_hid = new_id()
        rt.store.cas.put(obs_payload)
        ks_tmp = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        ks_tmp.stage_blob(obs_payload)

        def _seed_handoff(tx: KernelTx) -> None:
            tx.hold_blob(obs_payload, holder_id=obs_hid)

        ks_tmp.transact(_seed_handoff)
        with rt.store._db:
            rt.store._db.execute(
                "UPDATE task_handoffs SET observed_ref = ? WHERE task_id = ?", (obs_dig, task_id)
            )
            rt.store._db.execute(
                "INSERT INTO handoff_revisions "
                "(task_id, handoff_revision, source_kind, agent_ref, observed_ref, recorded_at) "
                "VALUES (?, 1, 'observed', NULL, ?, ?)",
                (task_id, obs_dig, clock.now().strftime("%Y-%m-%dT%H:%M:%SZ")),
            )
            rt.store._db.execute(
                "INSERT INTO handoff_revisions "
                "(task_id, handoff_revision, source_kind, agent_ref, observed_ref, recorded_at) "
                "VALUES (?, 2, 'agent', ?, NULL, ?)",
                (task_id, digest_bytes(b"agent-patch-only"), clock.now().strftime("%Y-%m-%dT%H:%M:%SZ")),
            )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            producer_stream="st-end",
            event=CaptureEventRecord(
                event_id="evt-rt-end",
                producer_stream="st-end",
                sequence=90,
                harness_id=fp.harness_id,
                kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done"},
                session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )

        # Strict JSON output parser negative controls + no_candidate parse
        for bad_json in (
            b"not-json",
            b"{}",
            b'{"schema_version": "wrong", "outcome": "no_candidate"}',
            b'{"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "candidate": {"kind": "draft"}}',
            b'{"schema_version": "skill_review_output_v1", "outcome": "candidate", "cost_usd": NaN}',
            canonical_json({
                "schema_version": "skill_review_output_v1",
                "outcome": "candidate",
                "candidate": {
                    "kind": "draft",
                    "title": "Forbid adopt",
                    "when_to_use": "When testing",
                    "procedure": "1. Do step.",
                    "pitfalls": "None",
                    "verification": "pytest",
                    "adopt": True,
                },
            }),
        ):
            with pytest.raises(BrainError):
                parse_review_output_v1(bad_json)

        ok_nc = parse_review_output_v1(
            canonical_json({"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "cost_usd": "0.11"})
        )
        assert ok_nc.outcome == "no_candidate" and ok_nc.cost_usd == "0.11"

        captured_prompts: list[bytes] = []

        class _MockRuntimeRunner:
            def __init__(self, responses: list[bytes]) -> None:
                self._responses = list(responses)

            def run(
                self,
                *,
                receipt: ReviewHostReceipt | None,
                current_fingerprint: ReviewProfileFingerprint,
                request: ReviewRunRequest,
                now: dt.datetime | None = None,
            ) -> ReviewRunResult:
                del receipt, current_fingerprint, now
                payload_bytes = request.prompt_text.encode("utf-8")
                captured_prompts.append(payload_bytes)
                out_file = request.scratch_dir / f"review_output_{len(captured_prompts)}.json"
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(self._responses.pop(0))
                return ReviewRunResult(
                    spawned=True,
                    verdict=ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified"),
                    exit_code=0,
                    timed_out=False,
                    output_path=out_file,
                    fallback_reason=None,
                )

        # First attempt returns parse_error -> cancelled/discarded(parse_error) retaining accounting;
        # Second attempt (W2 on error_fixed/user_correction signal) -> no_candidate -> durable marker result_ref=None.
        runner = _MockRuntimeRunner([
            b"{invalid json from host",
            canonical_json({"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "cost_usd": "0.09"}),
        ])
        svc = build_default_skill_review_service(
            rt=rt,
            clock=clock,
            writer_epoch=rt.lease.epoch,
            host_receipt=rcpt,
            current_fingerprint=fp,
            review_runner=runner,
        )
        assert svc is not None
        adm = svc.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None

        in_dir = trusted_tmp / "run_in_1"
        sc_dir = trusted_tmp / "run_sc_1"
        in_dir.mkdir()
        sc_dir.mkdir()
        exec_bad = svc.execute_review_job(
            job_id=adm.job_id,
            scratch_dir=sc_dir,
            input_dir=in_dir,
            deadline_s=5.0,
        )
        assert exec_bad.spawned is True
        assert exec_bad.window_status == "discarded" and exec_bad.reason_code == "parse_error"
        assert len(captured_prompts) == 1
        assert len(captured_prompts[0]) <= 32 * 1024
        decoded_prompt = json.loads(captured_prompts[0].decode("utf-8"))
        assert decoded_prompt["prompt_version"] == "skill_review_prompt_v1"
        assert [i["summary_kind"] for i in decoded_prompt["items"]] == [
            "user_correction",
            "command_exit",
            "command_exit",
        ]
        assert [i["content_kind"] for i in decoded_prompt["items"]] == [
            "filtered_turn", "filtered_turn", "observed_handoff_item"
        ]
        assert contains_any_forbidden_marker(
            captured_prompts[0],
            [
                task_id,
                raw_sid,
                sess.session_ref,
                ws.repo_id,
                ws.checkout_id,
                seg_ok.segment_id,
                "mc-1",
                e1_id,
                e2_id,
                "EXCLUDED_LOCAL_ONLY",
                "EXCLUDED_INCOMPLETE_PROFILE",
                "EXCLUDED_AFTER_MODEL_CALL",
                "EXCLUDED_CROSS_SESSION",
            ],
        ) == []

        # New delta signal opens W2 -> second invocation returns no_candidate & writes durable marker
        _commit_ev(
            ev_id="evt-rt-w2", sref=sess.session_ref, stream="st-main", seq=6, kind="tool_post",
            payload={"command": "pytest tests/integration", "exit_code": 0, "signal": "error_fixed"},
            meta={"channel_kind": model_io_channel, "summary_kind": "command_exit"},
            segment_id=seg_ok.segment_id, exposure=ExposureEvidence.SENT_TO_RECIPIENT, model_call_id="mc-2",
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id,
            producer_stream="st-end-2",
            event=CaptureEventRecord(
                event_id="evt-rt-end-2",
                producer_stream="st-end-2",
                sequence=91,
                harness_id=fp.harness_id,
                kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done w2"},
                session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )
        adm2 = svc.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm2.admitted and adm2.job_id is not None and adm2.job_id != adm.job_id
        exec_nc = svc.execute_review_job(job_id=adm2.job_id, scratch_dir=sc_dir, input_dir=in_dir, deadline_s=5.0)
        assert exec_nc.spawned is True and exec_nc.window_status == "succeeded_no_candidate"
        assert exec_nc.result_ref is None
        marker = svc._review_store.read_marker(task_id)
        assert marker is not None and marker.marker_kind == "succeeded_no_candidate" and marker.result_ref is None
        qstat = rt.policy.read_skill_review_quota_status(
            owner_id=OWNER_ID, repo_id=ws.repo_id, utc_day=clock.now().strftime("%Y-%m-%d")
        )
        assert qstat.used_today == 2  # Both parse_error and no_candidate counted!
    finally:
        rt.close()


def test_sp4_2_runtime_pre_send_and_retry_reverification_and_case88_89(trusted_tmp: Path) -> None:
    """SP4-2 runtime (§20 cases 88, 89): O9 GuardedReviewRunner + daemon resolver + pre-send/retry recheck."""
    import datetime as dt

    from superbrain.adapters.harness.review_profile import GuardedReviewRunner
    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_handoff_factory import (
        build_default_skill_review_service,
        default_review_profile_resolver,
    )
    from superbrain.core.ids import new_id
    from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID
    from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
    from superbrain.ports.continuity import ExposureEvidence
    from superbrain.ports.policy import IntentKind
    from superbrain.ports.skill_review import ReviewProfileVerdict
    from superbrain.storage.capture_events import KernelCaptureStore
    from superbrain.storage.sessions import SessionStore
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import make_bootstrap_auth, seed_principal_and_credential

    model_io_channel = "model_io"
    clock = FakeClock(dt.datetime(2026, 12, 7, 11, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_dir = trusted_tmp / "sp4-2-recheck"
    chk_dir = trusted_tmp / "sp4-2-recheck-chk"
    chk_dir.mkdir(parents=True)
    rt = open_kernel_job_runtime(root_dir, os_, role="sp4-2-recheck")
    try:
        # Unconfigured host receipt on runtime resolves fail-closed -> None & fixture receipt rejected
        assert default_review_profile_resolver(rt) is None
        bad_rcpt_path = rt.root.root / "review_host_receipt.json"
        bad_rcpt_path.write_text(
            canonical_json(
                make_host_receipt(
                    fingerprint=make_fingerprint(), receipt_kind=ReviewReceiptKind.FIXTURE
                ).to_dict()
            ).decode("utf-8"),
            encoding="utf-8",
        )
        assert default_review_profile_resolver(rt) is None
        bad_rcpt_path.unlink()

        src_profile = make_profile(provider_endpoint_digest=PROVIDER_OPENROUTER, account_digest=ACCOUNT_PRIMARY)
        tgt_profile = make_profile(provider_endpoint_digest=PROVIDER_ANTHROPIC, account_digest=ACCOUNT_SECONDARY)
        fp_tgt = make_fingerprint(profile=tgt_profile)
        rcpt_tgt = make_host_receipt(
            fingerprint=fp_tgt,
            observed_at=(clock.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        cred = seed_principal_and_credential(
            rt.policy, owner_id=OWNER_ID, harness_id=src_profile.harness_id, machine_id="mach-89"
        )
        ws = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-sp4-2-r",
            checkout_dir=chk_dir,
            remote="https://github.example/dan/repo-sp4-2-r.git",
        )
        rt.policy.set_repo_policy(
            ws.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=OWNER_ID, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        sessions = SessionStore(rt.store, rt.policy)
        task_id = f"task-{new_id()}"
        sess = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=src_profile.harness_id,
            raw_session_id="RAW-SP4-2-CASE89",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=sess.session_ref,
            now=clock.now(),
        )
        seg = sessions.open_or_switch_segment(
            session_ref=sess.session_ref, checkout_id=ws.checkout_id, profile=src_profile, now=clock.now()
        )
        ev_id = "evt-case89-1"
        payload: dict[str, JsonValue] = {"command": "pytest", "exit_code": 0, "signal": "error_fixed"}
        dig = digest_bytes(canonical_json(payload))
        rec = CaptureEventRecord(
            event_id=ev_id, producer_stream="st-89", sequence=1, harness_id=src_profile.harness_id,
            kind="tool_post", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            payload=payload, session_ref=sess.session_ref,
            source_metadata={"channel_kind": model_io_channel, "summary_kind": "command_exit"},
        )
        def _link_89(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
            sessions.link_committed_event_in_tx(
                db,
                event=r.record,
                payload_digest=r.payload_digest,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
            )

        KernelCaptureStore(rt.store).commit_staged_batch(
            producer_stream="st-89", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            events=(StagedCaptureEvent(rec, canonical_json(payload), dig, "tool_observed", "verified_host"),),
            gaps=(), now=clock.now(),
            on_event_committed_in_tx=_link_89,
        )
        sessions.record_capture_exposure(
            event_id=ev_id, item_ref=ev_id, item_digest=dig, segment_id=seg.segment_id,
            exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id="mc-89",
            recorded_at=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=task_id,
            producer_stream="st-89-end",
            event=CaptureEventRecord(
                event_id="evt-89-end", producer_stream="st-89-end", sequence=90,
                harness_id=src_profile.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "ended"}, session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )

        # Case 89 negative: unapproved new recipient refuses with 0 spawns and fallback
        svc_unapp = build_default_skill_review_service(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch,
            host_receipt=rcpt_tgt, current_fingerprint=fp_tgt,
            review_runner=GuardedReviewRunner(
                registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}), base_env={}
            ),
        )
        assert svc_unapp is not None
        adm_unapp = svc_unapp.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm_unapp.admitted is False and adm_unapp.status == "pending_fallback"
        assert adm_unapp.reason_code == "no_valid_recipient"

        # Case 89 positive: grant NewRecipientApproval in policy.db -> admitted
        rt.policy.set_skill_review_recipient_approval(
            approval_id="appr-case89", owner_id=OWNER_ID, repo_id=ws.repo_id,
            target_profile=tgt_profile, approved=True, revoked=False, now=clock.now(),
        )
        spy_spawn_calls: list[bytes] = []

        class _CountingRunner:
            def run(
                self,
                *,
                receipt: ReviewHostReceipt | None,
                current_fingerprint: ReviewProfileFingerprint,
                request: ReviewRunRequest,
                now: dt.datetime | None = None,
            ) -> ReviewRunResult:
                del receipt, current_fingerprint, now
                spy_spawn_calls.append(request.prompt_text.encode("utf-8"))
                return ReviewRunResult(
                    spawned=True, verdict=ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified"),
                    exit_code=1, timed_out=False, output_path=None, fallback_reason="runner_failed",
                )

        svc_app = build_default_skill_review_service(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch,
            host_receipt=rcpt_tgt, current_fingerprint=fp_tgt, review_runner=_CountingRunner(),
        )
        assert svc_app is not None
        adm_ok = svc_app.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm_ok.admitted and adm_ok.job_id is not None

        # Pre-send drift with real GuardedReviewRunner must stop spawn with 0 calls
        in_d = trusted_tmp / "r88_in"
        sc_d = trusted_tmp / "r88_sc"
        in_d.mkdir()
        sc_d.mkdir()
        guarded = GuardedReviewRunner(
            registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
            base_env={},
            spawn_fn=lambda *_a, **_kw: (_ for _ in ()).throw(
                AssertionError("GuardedReviewRunner spawned on drifted/fixture")
            ),
        )
        drifted_rcpt = make_host_receipt(
            fingerprint=fp_tgt,
            receipt_kind=ReviewReceiptKind.FIXTURE,
            observed_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        svc_drift = build_default_skill_review_service(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch,
            host_receipt=drifted_rcpt, current_fingerprint=fp_tgt, review_runner=guarded,
        )
        assert svc_drift is not None
        res_drift = svc_drift.execute_review_job(
            job_id=adm_ok.job_id, scratch_dir=sc_d, input_dir=in_d, deadline_s=5.0
        )
        assert res_drift.spawned is False and res_drift.reason_code == "profile_unverified"
        assert spy_spawn_calls == []

        # Retry with flag disabled -> 0 spawns + fallback
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, indexing_enabled=True, post_session_review_enabled=False,
        )
        adm_retry_flag = svc_app.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm_retry_flag.admitted is False and adm_retry_flag.fallback is not None

        # Re-enable flag, quarantine source, verify retry -> 0 spawns + fallback;
        # Also test read ACL revocation on a fresh queued job right before execute_review_job!
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, indexing_enabled=True, post_session_review_enabled=True,
        )
        rt.policy.record_intent(IntentKind.QUARANTINE, {"digest": dig})
        rt.store.reconcile_policy()
        adm_retry_quar = svc_app.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm_retry_quar.admitted is False and adm_retry_quar.fallback is not None

        # Separate task testing pre-send credential/read-ACL revocation right before execute_review_job
        task_acl = f"task-acl-{new_id()[:6]}"
        cred_acl = seed_principal_and_credential(
            rt.policy, owner_id=OWNER_ID, harness_id=tgt_profile.harness_id, machine_id="mach-acl"
        )
        chk_acl_dir = trusted_tmp / "sp4-2-recheck-acl-chk"
        chk_acl_dir.mkdir(parents=True)
        ws_acl = register_workspace_direct(
            rt,
            clock,
            cred_acl.principal,
            alias="repo-sp4-acl",
            checkout_dir=chk_acl_dir,
            remote="https://github.example/dan/repo-sp4-acl.git",
        )
        rt.policy.set_repo_policy(
            ws_acl.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=OWNER_ID, repo_id=ws_acl.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        sess_acl = sessions.bind_session(
            principal_id=cred_acl.principal.principal_id,
            repo_id=ws_acl.repo_id,
            checkout_id=ws_acl.checkout_id,
            harness_id=tgt_profile.harness_id,
            raw_session_id="RAW-ACL-REVOKE",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_acl,
            repo_id=ws_acl.repo_id,
            checkout_id=ws_acl.checkout_id,
            session_ref=sess_acl.session_ref,
            now=clock.now(),
        )
        seg_acl = sessions.open_or_switch_segment(
            session_ref=sess_acl.session_ref, checkout_id=ws_acl.checkout_id, profile=tgt_profile, now=clock.now()
        )
        pay_acl: dict[str, JsonValue] = {"command": "pytest -k acl", "exit_code": 0, "signal": "error_fixed"}
        dig_acl = digest_bytes(canonical_json(pay_acl))
        rec_acl = CaptureEventRecord(
            event_id="evt-acl-1", producer_stream="st-acl", sequence=1, harness_id=tgt_profile.harness_id,
            kind="tool_post", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            payload=pay_acl, session_ref=sess_acl.session_ref,
            source_metadata={"channel_kind": model_io_channel, "summary_kind": "command_exit"},
        )

        def _link_acl(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
            sessions.link_committed_event_in_tx(
                db,
                event=r.record,
                payload_digest=r.payload_digest,
                repo_id=ws_acl.repo_id,
                checkout_id=ws_acl.checkout_id,
            )

        KernelCaptureStore(rt.store).commit_staged_batch(
            producer_stream="st-acl", repo_id=ws_acl.repo_id, checkout_id=ws_acl.checkout_id,
            principal_id=cred_acl.principal.principal_id,
            events=(StagedCaptureEvent(rec_acl, canonical_json(pay_acl), dig_acl, "tool_observed", "verified_host"),),
            gaps=(), now=clock.now(),
            on_event_committed_in_tx=_link_acl,
        )
        sessions.record_capture_exposure(
            event_id="evt-acl-1", item_ref="evt-acl-1", item_digest=dig_acl, segment_id=seg_acl.segment_id,
            exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id="mc-acl",
            recorded_at=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess_acl.session_ref, repo_id=ws_acl.repo_id, checkout_id=ws_acl.checkout_id, task_id=task_acl,
            producer_stream="st-acl-end",
            event=CaptureEventRecord(
                event_id="evt-acl-end", producer_stream="st-acl-end", sequence=90,
                harness_id=tgt_profile.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "ended"}, session_ref=sess_acl.session_ref,
            ),
            now=clock.now(),
        )
        adm_acl = svc_app.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws_acl.repo_id, checkout_id=ws_acl.checkout_id,
            task_id=task_acl, session_ref=sess_acl.session_ref, principal=cred_acl.principal,
        )
        assert adm_acl.admitted and adm_acl.job_id is not None
        rev_proof = make_bootstrap_auth(
            store_id=rt.policy.store_id,
            owner_id=OWNER_ID,
            action="credential_revoke",
            subject_id=cred_acl.credential_id,
            trust_generation=rt.policy.snapshot().trust_generation,
            expires_at=clock.now() + dt.timedelta(minutes=5),
        )
        rt.policy.record_authorized_revocation(cred_acl.credential_id, rev_proof)
        rt.store.reconcile_policy()
        res_acl = svc_app.execute_review_job(job_id=adm_acl.job_id, scratch_dir=sc_d, input_dir=in_d, deadline_s=5.0)
        assert res_acl.spawned is False and res_acl.fallback is not None
        assert spy_spawn_calls == []

        # Drift between prepare_review_job and pre-send recheck_before_send must stop BEFORE ProviderInvocation reserve
        import unittest.mock as _mock

        from superbrain.ports._skill_review_store import TaskProvenanceSnapshot

        task_mid = "task-sp4-2-mid-drift"
        sess_mid = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=tgt_profile.harness_id,
            raw_session_id="RAW-SP4-2-MID-DRIFT",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_mid, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess_mid.session_ref, now=clock.now(),
        )
        seg_mid = sessions.open_or_switch_segment(
            session_ref=sess_mid.session_ref, checkout_id=ws.checkout_id, profile=tgt_profile, now=clock.now()
        )
        ev_mid = "evt-mid-001"
        pay_mid: dict[str, JsonValue] = {"command": "pytest -q mid", "exit_code": 0, "signal": "error_fixed"}
        raw_mid = canonical_json(pay_mid)
        dig_mid = digest_bytes(raw_mid)
        rec_mid = CaptureEventRecord(
            event_id=ev_mid, producer_stream="st-mid", sequence=1, harness_id=tgt_profile.harness_id,
            kind="tool_post", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            payload=pay_mid, session_ref=sess_mid.session_ref,
            source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
        )
        def _link_mid(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
            sessions.link_committed_event_in_tx(
                db, event=r.record, payload_digest=r.payload_digest, repo_id=ws.repo_id, checkout_id=ws.checkout_id
            )

        KernelCaptureStore(rt.store).commit_staged_batch(
            producer_stream="st-mid", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            events=(StagedCaptureEvent(rec_mid, raw_mid, dig_mid, "tool_observed", "verified_host"),),
            gaps=(), now=clock.now(),
            on_event_committed_in_tx=_link_mid,
        )
        sessions.record_capture_exposure(
            event_id=ev_mid, item_ref=ev_mid, item_digest=dig_mid, segment_id=seg_mid.segment_id,
            exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id="mc-mid",
            recorded_at=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess_mid.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=task_mid,
            producer_stream="st-mid-end",
            event=CaptureEventRecord(
                event_id="evt-mid-end", producer_stream="st-mid-end", sequence=91,
                harness_id=tgt_profile.harness_id, kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "ended"}, session_ref=sess_mid.session_ref,
            ),
            now=clock.now(),
        )
        adm_mid = svc_app.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_mid, session_ref=sess_mid.session_ref, principal=cred.principal,
        )
        assert adm_mid.admitted and adm_mid.job_id is not None
        orig_load_prov = svc_app._review_store.load_task_provenance
        prov_calls = {"n": 0}

        def _flip_policy_before_send(
            *,
            task_id: str,
            session_ref: str,
            owner_id: str,
            repo_id: str,
            checkout_id: str,
            now: dt.datetime,
        ) -> TaskProvenanceSnapshot:
            prov_calls["n"] += 1
            if prov_calls["n"] == 2:
                rt.policy.set_repo_policy(
                    ws.repo_id,
                    provider_egress_enabled=True,
                    manual_submission_enabled=False,
                    post_session_review_enabled=False,
                )
            return orig_load_prov(
                task_id=task_id, session_ref=session_ref, owner_id=owner_id,
                repo_id=repo_id, checkout_id=checkout_id, now=now,
            )

        with _mock.patch.object(svc_app._review_store, "load_task_provenance", side_effect=_flip_policy_before_send):
            res_mid = svc_app.execute_review_job(
                job_id=adm_mid.job_id, scratch_dir=sc_d, input_dir=in_d, deadline_s=5.0
            )
        assert prov_calls["n"] == 2
        assert res_mid.spawned is False and res_mid.reason_code == "blocked_by_policy"
        assert res_mid.fallback is not None
        prov_rows = rt.store._db.execute(
            "SELECT COUNT(*) FROM p_provider_invocations_state WHERE job_id = ?", (adm_mid.job_id,)
        ).fetchone()[0]
        assert int(prov_rows) == 0 and spy_spawn_calls == []
    finally:
        rt.close()


def test_sp4_2_stage2_json_depth_and_duplicate_keys_fail_closed(trusted_tmp: Path) -> None:
    """Stage-2 F5+Minor1: reject deeply nested JSON (RecursionError) & duplicate JSON keys as BrainError."""
    import datetime as dt

    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_handoff_factory import build_default_skill_review_service
    from superbrain.core.ids import new_id
    from superbrain.domain.improvement.review_output import MAX_REVIEW_OUTPUT_BYTES, parse_review_output_v1
    from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
    from superbrain.ports.continuity import ExposureEvidence
    from superbrain.ports.skill_review import ReviewProfileVerdict
    from superbrain.storage.capture_events import KernelCaptureStore
    from superbrain.storage.sessions import SessionStore
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    # F5: Deeply nested JSON within MAX_REVIEW_OUTPUT_BYTES -> BrainError(INVALID_INPUT), NOT RecursionError
    deep_json = (b'{"a":' * 15000) + b"1" + (b"}" * 15000)
    assert len(deep_json) < MAX_REVIEW_OUTPUT_BYTES
    with pytest.raises(BrainError) as exc_deep:
        parse_review_output_v1(deep_json)
    assert exc_deep.value.code is ErrorCode.INVALID_INPUT

    # Minor 1: Duplicate key overwriting invalid branch with valid branch MUST be rejected
    dup_json = (
        b'{"schema_version": "skill_review_output_v1", '
        b'"outcome": "candidate", "outcome": "no_candidate", "cost_usd": "0.05"}'
    )
    with pytest.raises(BrainError) as exc_dup:
        parse_review_output_v1(dup_json)
    assert exc_dup.value.code is ErrorCode.INVALID_INPUT

    # Worker step receiving deep JSON from host settles discarded(parse_error) retaining accounting
    clock = FakeClock(dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "sp4-2-s2-f5", os_, role="sp4-2-s2-f5")
    try:
        fp = make_fingerprint()
        rcpt = make_host_receipt(
            fingerprint=fp, observed_at=(clock.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        cred = seed_principal_and_credential(
            rt.policy, owner_id=OWNER_ID, harness_id=fp.harness_id, machine_id="mach-s2-f5"
        )
        chk = trusted_tmp / "sp4-2-s2-f5-chk"
        chk.mkdir(parents=True)
        ws = register_workspace_direct(
            rt, clock, cred.principal, alias="repo-sp4-s2-f5",
            checkout_dir=chk, remote="https://github.example/dan/repo-sp4-s2-f5.git",
        )
        rt.policy.set_repo_policy(
            ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
            manual_submission_enabled=True, indexing_enabled=True, post_session_review_enabled=True,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=OWNER_ID, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        sessions = SessionStore(rt.store, rt.policy)
        task_id = f"task-s2-f5-{new_id()[:6]}"
        sess = sessions.bind_session(
            principal_id=cred.principal.principal_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            harness_id=fp.harness_id, raw_session_id=f"RAW-S2-F5-{new_id()[:6]}", now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess.session_ref, now=clock.now(),
        )
        seg = sessions.open_or_switch_segment(
            session_ref=sess.session_ref, checkout_id=ws.checkout_id, profile=fp.recipient_profile, now=clock.now()
        )
        pay: dict[str, JsonValue] = {"command": "pytest -q", "exit_code": 0, "signal": "error_fixed"}
        raw = canonical_json(pay)
        dig = digest_bytes(raw)
        rec = CaptureEventRecord(
            event_id="evt-s2-f5", producer_stream="st-s2-f5", sequence=1, harness_id=fp.harness_id,
            kind="tool_post", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            payload=pay, session_ref=sess.session_ref,
            source_metadata={"channel_kind": "model_io", "summary_kind": "command_exit"},
        )
        def _link_f5(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
            sessions.link_committed_event_in_tx(
                db, event=r.record, payload_digest=r.payload_digest, repo_id=ws.repo_id, checkout_id=ws.checkout_id
            )

        KernelCaptureStore(rt.store).commit_staged_batch(
            producer_stream="st-s2-f5", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            events=(StagedCaptureEvent(rec, raw, dig, "tool_observed", "verified_host"),),
            gaps=(), now=clock.now(),
            on_event_committed_in_tx=_link_f5,
        )
        sessions.record_capture_exposure(
            event_id="evt-s2-f5", item_ref="evt-s2-f5", item_digest=dig, segment_id=seg.segment_id,
            exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id="mc-f5",
            recorded_at=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=task_id,
            producer_stream="st-s2-f5-end",
            event=CaptureEventRecord(
                event_id="evt-s2-f5-end", producer_stream="st-s2-f5-end", sequence=99, harness_id=fp.harness_id,
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done"}, session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )

        class _DeepJsonRunner:
            def run(
                self, *, receipt: ReviewHostReceipt | None, current_fingerprint: ReviewProfileFingerprint,
                request: ReviewRunRequest, now: dt.datetime | None = None,
            ) -> ReviewRunResult:
                del receipt, current_fingerprint, now
                out_f = request.scratch_dir / "deep.json"
                out_f.parent.mkdir(parents=True, exist_ok=True)
                out_f.write_bytes(deep_json)
                return ReviewRunResult(
                    spawned=True, verdict=ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified"),
                    exit_code=0, timed_out=False, output_path=out_f, fallback_reason=None,
                )

        svc = build_default_skill_review_service(
            rt=rt, clock=clock, writer_epoch=rt.lease.epoch,
            host_receipt=rcpt, current_fingerprint=fp, review_runner=_DeepJsonRunner(),
        )
        assert svc is not None
        adm = svc.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm.admitted and adm.job_id is not None
        in_d = trusted_tmp / "s2_f5_in"
        sc_d = trusted_tmp / "s2_f5_sc"
        in_d.mkdir()
        sc_d.mkdir()
        out = svc.execute_review_job(job_id=adm.job_id, scratch_dir=sc_d, input_dir=in_d, deadline_s=5.0)
        assert out.spawned is True and out.window_status == "discarded" and out.reason_code == "parse_error"
        qstat = rt.policy.read_skill_review_quota_status(
            owner_id=OWNER_ID, repo_id=ws.repo_id, utc_day=clock.now().strftime("%Y-%m-%d")
        )
        assert qstat.used_today == 1 and qstat.remaining == 19
        adm_retry = svc.trigger_post_session_review(
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            task_id=task_id, session_ref=sess.session_ref, principal=cred.principal,
        )
        assert adm_retry.admitted is False and adm_retry.job_id == adm.job_id
        with pytest.raises(BrainError) as exc_term:
            svc.execute_review_job(job_id=adm.job_id, scratch_dir=sc_d, input_dir=in_d, deadline_s=5.0)
        assert exc_term.value.code is ErrorCode.REVISION_CONFLICT
        qstat2 = rt.policy.read_skill_review_quota_status(
            owner_id=OWNER_ID, repo_id=ws.repo_id, utc_day=clock.now().strftime("%Y-%m-%d")
        )
        assert qstat2.used_today == 1
    finally:
        rt.close()


def test_sp4_2_stage2_observed_handoff_bound_fail_closed(trusted_tmp: Path) -> None:
    """Stage-2 F1: bind OBSERVED_HANDOFF_ITEM strictly to backing event content & digest."""
    import datetime as dt

    from superbrain.adapters.os import os_adapters
    from superbrain.application._skill_review_context import (
        build_live_context,
        to_review_candidate_item,
    )
    from superbrain.core.ids import new_id
    from superbrain.domain.improvement.review_input import prepare_review_job
    from superbrain.ports._skill_review_store import SkillReviewWindowRow
    from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
    from superbrain.ports.continuity import ExposureEvidence
    from superbrain.storage.capture_events import KernelCaptureStore
    from superbrain.storage.idempotency import StagedKernelStore
    from superbrain.storage.sessions import SessionStore
    from superbrain.storage.skill_review import SkillReviewStoreAdapter
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime
    from tests.support.inc2_transport import register_workspace_direct
    from tests.support.kernel_auth import seed_principal_and_credential

    clock = FakeClock(dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    root_dir = trusted_tmp / "sp4-2-s2-obs"
    chk_dir = trusted_tmp / "sp4-2-s2-chk"
    chk_dir.mkdir(parents=True)
    rt = open_kernel_job_runtime(root_dir, os_, role="sp4-2-s2-obs")
    try:
        fp = make_fingerprint()
        rcpt = make_host_receipt(
            fingerprint=fp,
            observed_at=(clock.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        cred = seed_principal_and_credential(
            rt.policy, owner_id=OWNER_ID, harness_id=fp.harness_id, machine_id="mach-s2-obs"
        )
        ws = register_workspace_direct(
            rt,
            clock,
            cred.principal,
            alias="repo-sp4-s2-obs",
            checkout_dir=chk_dir,
            remote="https://github.example/dan/repo-sp4-s2-obs.git",
        )
        rt.policy.set_repo_policy(
            ws.repo_id,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        )
        rt.policy.set_skill_review_quota_config(
            owner_id=OWNER_ID, repo_id=ws.repo_id, enabled=True, max_reviews_per_day=20
        )
        rt.store.reconcile_policy()
        sessions = SessionStore(rt.store, rt.policy)
        task_id = f"task-s2-obs-{new_id()[:6]}"
        sess = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id=fp.harness_id,
            raw_session_id=f"RAW-S2-OBS-{new_id()[:6]}",
            now=clock.now(),
        )
        sessions.ensure_task_handoff(
            task_id=task_id, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
            session_ref=sess.session_ref, now=clock.now(),
        )
        seg = sessions.open_or_switch_segment(
            session_ref=sess.session_ref, checkout_id=ws.checkout_id, profile=fp.recipient_profile, now=clock.now()
        )
        cap = KernelCaptureStore(rt.store)

        def _commit(
            *, ev_id: str, seq: int, kind: str, payload: dict[str, JsonValue],
            meta: dict[str, JsonValue], exposed: bool,
        ) -> tuple[str, str]:
            clock.advance(dt.timedelta(seconds=1))
            rec = CaptureEventRecord(
                event_id=ev_id, producer_stream="st-s2", sequence=seq, harness_id=fp.harness_id,
                kind=kind, recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload=payload, session_ref=sess.session_ref, source_metadata=meta,
            )
            raw = canonical_json(payload)
            dig = digest_bytes(raw)
            def _link_obs(db: sqlite3.Connection, r: StagedCaptureEvent) -> None:
                sessions.link_committed_event_in_tx(
                    db, event=r.record, payload_digest=r.payload_digest,
                    repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                )

            cap.commit_staged_batch(
                producer_stream="st-s2", repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                principal_id=cred.principal.principal_id,
                events=(StagedCaptureEvent(rec, raw, dig, "tool_observed", "verified_host"),),
                gaps=(), now=clock.now(),
                on_event_committed_in_tx=_link_obs,
            )
            if exposed:
                sessions.record_capture_exposure(
                    event_id=ev_id, item_ref=ev_id, item_digest=dig, segment_id=seg.segment_id,
                    exposure_evidence=ExposureEvidence.SENT_TO_RECIPIENT, completed_model_call_id="mc-s2",
                    recorded_at=clock.now(),
                )
            return ev_id, dig

        e_cmd, d_cmd = _commit(
            ev_id="evt-s2-cmd", seq=1, kind="tool_post",
            payload={"command": "pytest -q tests/pub.py", "exit_code": 0, "signal": "error_fixed"},
            meta={"channel_kind": "model_io", "summary_kind": "command_exit"}, exposed=True,
        )
        e_usr, d_usr = _commit(
            ev_id="evt-s2-usr", seq=2, kind="user_prompt",
            payload={"text": "Always pin handle before write"},
            meta={"channel_kind": "model_io", "summary_kind": "user_correction"}, exposed=True,
        )
        e_err, d_err = _commit(
            ev_id="evt-s2-err", seq=3, kind="error",
            payload={"error_signature": "IntegrityError: UNIQUE failed"},
            meta={"channel_kind": "model_io", "summary_kind": "error"}, exposed=True,
        )
        e_file, d_file = _commit(
            ev_id="evt-s2-file", seq=4, kind="file_edit",
            payload={"tool_name": "edit", "file_path": "src/pub/pin.py"},
            meta={"channel_kind": "model_io", "summary_kind": "file_changed"}, exposed=True,
        )
        e_cmd_text, d_cmd_text = _commit(
            ev_id="evt-s2-cmd-text", seq=5, kind="tool_post",
            payload={"command": "echo hi", "exit_code": 0, "text": "FORGED_COMMAND_TEXT_INJECTION"},
            meta={"channel_kind": "model_io", "summary_kind": "command_exit"}, exposed=True,
        )
        e_plain_usr, d_plain_usr = _commit(
            ev_id="evt-s2-plain-usr", seq=6, kind="user_prompt",
            payload={"text": "ORDINARY_USER_MSG_NOT_CORRECTION"},
            meta={"channel_kind": "model_io", "summary_kind": "user"}, exposed=True,
        )
        _commit(
            ev_id="evt-s2-loc", seq=7, kind="user_prompt",
            payload={"text": "SECRET_LOCAL_ONLY_CORRECTION"},
            meta={"channel_kind": "local_capture", "summary_kind": "user_correction"}, exposed=False,
        )

        # Seed observed summary whose task-wide lists include forged / local-only entries + bogus item kind
        obs_payload = canonical_json({
            "item_count": 7,
            "source_events": [["st-s2", 1, e_cmd, d_cmd]],
            "items": [
                ["command_exit", e_cmd, d_cmd],
                ["user_message", e_usr, d_usr],
                ["error", e_err, d_err],
                ["file_changed", e_file, d_file],
                ["user_message", e_cmd_text, d_cmd_text],  # mismatch kind: command_exit with text field!
                ["user_correction", e_plain_usr, d_plain_usr],  # spoofing user -> user_correction via obs_summary!
                ["command_exit", e_usr, d_usr],  # mismatch kind: user_prompt
                ["error", e_cmd, d_cmd],  # mismatch kind: command_exit
                ["file_changed", e_usr, d_usr],  # mismatch kind: user_prompt
                ["command_exit", e_cmd, digest_bytes(b"wrong-digest")],  # mismatch digest!
            ],
            "test_runs": [{"command": "SECRET_FORGED_TEST_RUN", "exit_code": 1, "recorded_at": "2026-12-07T12:00:01Z"}],
            "user_corrections": ["SECRET_LOCAL_ONLY_CORRECTION"],
            "error_signatures": [{"signature": "SECRET_FORGED_SIG", "count": 9}],
            "modified_files": ["SECRET_FORGED_FILE.py"],
            "last_event_at": clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "long_running": None,
            "long_running_source": None,
        })
        obs_dig = digest_bytes(obs_payload)
        rt.store.cas.put(obs_payload)
        ks_tmp = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        ks_tmp.stage_blob(obs_payload)
        ks_tmp.transact(lambda tx: tx.hold_blob(obs_payload, holder_id=new_id()))
        with rt.store._db:
            rt.store._db.execute("UPDATE task_handoffs SET observed_ref = ? WHERE task_id = ?", (obs_dig, task_id))
            rt.store._db.execute(
                "INSERT INTO handoff_revisions "
                "(task_id, handoff_revision, source_kind, agent_ref, observed_ref, recorded_at) "
                "VALUES (?, 1, 'observed', NULL, ?, ?)",
                (task_id, obs_dig, clock.now().strftime("%Y-%m-%dT%H:%M:%SZ")),
            )
        clock.advance(dt.timedelta(seconds=2))
        sessions.record_session_event(
            session_ref=sess.session_ref, repo_id=ws.repo_id, checkout_id=ws.checkout_id, task_id=task_id,
            producer_stream="st-s2-end",
            event=CaptureEventRecord(
                event_id="evt-s2-end", producer_stream="st-s2-end", sequence=99, harness_id=fp.harness_id,
                kind="session_end", recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                payload={"summary": "done"}, session_ref=sess.session_ref,
            ),
            now=clock.now(),
        )

        adapter = SkillReviewStoreAdapter(rt.store, rt.policy)
        snap = adapter.load_task_provenance(
            task_id=task_id, session_ref=sess.session_ref,
            owner_id=OWNER_ID, repo_id=ws.repo_id, checkout_id=ws.checkout_id, now=clock.now(),
        )
        obs_items = [c for c in snap.candidates if c.source_kind == ReviewSourceKind.OBSERVED_HANDOFF_ITEM]
        assert len(obs_items) == 4  # invalid/mismatched items excluded
        obs_contents = canonical_json([c.content for c in obs_items])
        for forbidden in (
            b"SECRET_FORGED_TEST_RUN",
            b"SECRET_LOCAL_ONLY_CORRECTION",
            b"SECRET_FORGED_SIG",
            b"SECRET_FORGED_FILE.py",
            b"FORGED_COMMAND_TEXT_INJECTION",
            b"ORDINARY_USER_MSG_NOT_CORRECTION",
        ):
            assert forbidden not in obs_contents
        assert b"pytest -q tests/pub.py" in obs_contents
        assert b"Always pin handle before write" in obs_contents
        assert b"IntegrityError: UNIQUE failed" in obs_contents
        assert b"src/pub/pin.py" in obs_contents

        assert snap.session_record is not None
        live = build_live_context(
            win=SkillReviewWindowRow(
                job_id="job-s2",
                task_id=task_id,
                window_no=1,
                owner_id=OWNER_ID,
                repo_id=ws.repo_id,
                checkout_id=ws.checkout_id,
                session_ref=sess.session_ref,
                principal_id=cred.principal.principal_id,
                trigger_source="post_session",
                source_window_digest=digest_bytes(b"w1"),
                event_refs=(),
                request_payload_digest=digest_bytes(b"req-s2"),
                status="queued",
                terminal_reason=None,
                result_ref=None,
            ),
            snap=snap, session_record=snap.session_record, principal=cred.principal,
            policy=rt.policy, review_store=adapter, host_receipt=rcpt, current_fingerprint=fp,
            registered_observer_channels=frozenset({"sp4-o9-local-observer-v1"}),
            max_receipt_age_s=7 * 86_400, now=clock.now(),
        )
        prep = prepare_review_job(live=live, candidates=tuple(to_review_candidate_item(c) for c in snap.candidates))
        assert prep.job is not None
        assert b"SECRET_FORGED_TEST_RUN" not in prep.job.outbound_payload.canonical_bytes
        assert b"SECRET_LOCAL_ONLY_CORRECTION" not in prep.job.outbound_payload.canonical_bytes
    finally:
        rt.close()


def test_sp4_2_stage2_profile_resolver_authorizes_before_probe_and_skips_prepare_task_probe(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage-2 F2: default_review_profile_resolver verifies O9 receipt BEFORE probing & prepare_task avoids probing."""
    import datetime as dt

    import superbrain.adapters.harness.host_version as hv_mod
    import superbrain.adapters.os.host_probe as hp_mod
    from superbrain.adapters.harness.review_profile import derive_profile_config_digest
    from superbrain.adapters.os import os_adapters
    from superbrain.composition._daemon_handoff_factory import (
        default_review_profile_resolver,
        make_default_handoff_domain_factory,
    )
    from superbrain.ports.skill_review import O9ProbeKind
    from tests.support.clock import FakeClock
    from tests.support.inc2_fixture import open_kernel_job_runtime

    now_utc = dt.datetime.now(dt.UTC)
    clock = FakeClock(now_utc)
    os_ = os_adapters(clock=clock)
    rt = open_kernel_job_runtime(trusted_tmp / "sp4-2-s2-res", os_, role="sp4-2-s2-res")
    try:
        probe_calls: list[str] = []

        def _spy_probe(harness_id: str, *, timeout_s: float = 2.0) -> str | None:
            del timeout_s
            probe_calls.append(harness_id)
            return "2.1.337"

        fake_exe = trusted_tmp / "bin" / "claude.exe"
        fake_exe.parent.mkdir(parents=True)
        fake_exe.write_bytes(b"fake-host")
        monkeypatch.setattr(hv_mod, "probe_installed_host_version", _spy_probe)
        monkeypatch.setattr(hp_mod, "find_host_executable", lambda _name: fake_exe)

        cmd_argv = (str(fake_exe), "--restricted", "--tools", "", "-p")
        fp = make_fingerprint(
            command_argv=cmd_argv,
            profile_config_digest=derive_profile_config_digest(
                harness_id="claude-code",
                command_argv=cmd_argv,
                executable_path=fake_exe,
                executable_sha256=digest_bytes(b"fake-host"),
            ),
        )
        rcpt_path = rt.root.root / "review_host_receipt.json"
        allow_path = rt.root.root / "review_accepted_build_digests.json"
        allow_path.write_text(canonical_json([BUILD_DIGEST]).decode("utf-8"), encoding="utf-8")

        now_iso = (now_utc - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        # 1. Failed O9 probe, unregistered channel, expired receipt, untrusted build_digest -> None with 0 probes!
        for bad_rcpt in (
            make_host_receipt(
                fingerprint=fp, observed_at=now_iso, failed_probe=O9ProbeKind.TOOL_RESTRICTION
            ),
            make_host_receipt(fingerprint=fp, observed_at=now_iso, observer_channel_id="rogue-observer"),
            make_host_receipt(fingerprint=fp, observed_at="2026-11-01T00:00:00Z"),
        ):
            rcpt_path.write_text(canonical_json(bad_rcpt.to_dict()).decode("utf-8"), encoding="utf-8")
            assert default_review_profile_resolver(rt) is None
            assert probe_calls == []

        # Untrusted build_digest rejected BEFORE probe
        good_rcpt = make_host_receipt(fingerprint=fp, observed_at=now_iso)
        rcpt_path.write_text(canonical_json(good_rcpt.to_dict()).decode("utf-8"), encoding="utf-8")
        allow_path.write_text(
            canonical_json([digest_bytes(b"other-build")]).decode("utf-8"), encoding="utf-8"
        )
        assert default_review_profile_resolver(rt) is None
        assert probe_calls == []

        # 2. Matching build allowlist: prepare_task lazy domain factory resolves receipt state with 0 host probes!
        from superbrain.application.handoff_service import HandoffKernelDomain

        allow_path.write_text(canonical_json([BUILD_DIGEST]).decode("utf-8"), encoding="utf-8")
        dom_factory = make_default_handoff_domain_factory(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert dom_factory is not None
        dom = dom_factory()
        assert isinstance(dom, HandoffKernelDomain)
        assert dom._skill_review is not None
        assert dom._skill_review._host_receipt == good_rcpt
        assert dom._skill_review._current_fingerprint == fp
        assert probe_calls == []

        # 3. Direct default_review_profile_resolver (used by scan/worker) DOES verify + probe live host once
        resolved = default_review_profile_resolver(rt)
        assert resolved is not None and resolved[0] == good_rcpt
        assert probe_calls == ["claude-code"]
    finally:
        rt.close()

