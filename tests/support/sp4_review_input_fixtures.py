"""Synthetic fixture datasets, fake policy store, and fake send-point runner for SP4-2.

Scope: explicit ``fixture`` suite until SP3 skill store/usage/pin APIs and SP4-1/SP4-3
daemon orchestration integrate.
"""

from __future__ import annotations

import copy
import sys
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import LineageRef, ObjectRef, Principal, RepoPolicy
from superbrain.domain.improvement.review_input import (
    NewRecipientApproval,
    ReviewCandidateItem,
    ReviewLiveContext,
    ReviewPolicyStoreView,
    ReviewSourceKind,
)
from superbrain.ports.continuity import (
    ExposureEvidence,
    ModelExchangeProof,
    RecipientProfile,
    SessionRecord,
    SessionSegmentRecord,
    SessionState,
)
from superbrain.ports.skill_review import (
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewProfileVerdict,
    ReviewReceiptKind,
    ReviewRunRequest,
    ReviewRunResult,
)

FIXTURE_SCOPE_LABEL = "fixture"
REGISTERED_OBSERVER_CHANNEL = "sp4-o9-local-observer-v1"
BUILD_DIGEST = digest_bytes(b"sp4-2-fixture-build-v1")
CONFIG_DIGEST = digest_bytes(b"sp4-2-claude-openrouter-readonly-v1")
ALT_CONFIG_DIGEST = digest_bytes(b"sp4-2-claude-anthropic-readonly-v1")
PROVIDER_OPENROUTER = digest_bytes(b"https://openrouter.ai/api")
PROVIDER_ANTHROPIC = digest_bytes(b"https://api.anthropic.com")
MODEL_PRIMARY = digest_bytes(b"z-ai/glm-5.3-flash")
MODEL_ALT = digest_bytes(b"claude-sonnet-4-6")
ACCOUNT_PRIMARY = digest_bytes(b"account-primary-01")
ACCOUNT_SECONDARY = digest_bytes(b"account-secondary-02")

OWNER_ID = "owner-sp4-fixture"
OTHER_OWNER_ID = "owner-foreign-99"
REPO_ID = "repo-alpha"
REPO_EGRESS_OFF_ID = "repo-private-egress-off"
OTHER_REPO_ID = "repo-foreign"
CHECKOUT_ID = "chk-alpha-01"
OTHER_CHECKOUT_ID = "chk-foreign-02"
TASK_ID = "task-sp4-001"
OTHER_TASK_ID = "task-foreign-999"
SESSION_REF_A = digest_bytes(b"raw-session-a-secret-id")
SESSION_REF_B = digest_bytes(b"raw-session-b-secret-id")
BASE_TIME = datetime(2026, 12, 6, 10, 0, 0, tzinfo=UTC)


def make_principal(*, owner_id: str = OWNER_ID, harness_id: str = "claude-code") -> Principal:
    return Principal(
        principal_id="prin-sp4-01",
        owner_id=owner_id,
        harness_id=harness_id,
        machine_id="mach-win-01",
    )


def make_profile(
    *,
    harness_id: str = "claude-code",
    provider_endpoint_digest: str = PROVIDER_OPENROUTER,
    model_config_digest: str = MODEL_PRIMARY,
    account_digest: str = ACCOUNT_PRIMARY,
) -> RecipientProfile:
    return RecipientProfile(
        harness_id=harness_id,
        provider_endpoint_digest=provider_endpoint_digest,
        model_config_digest=model_config_digest,
        account_digest=account_digest,
    )


def make_fingerprint(
    *,
    profile: RecipientProfile | None = None,
    host_version: str = "2.1.337",
    command_argv: tuple[str, ...] = ("claude", "--restricted", "--tools", "", "-p"),
    profile_config_digest: str = CONFIG_DIGEST,
    os_name: str | None = None,
) -> ReviewProfileFingerprint:
    rp = profile or make_profile()
    return ReviewProfileFingerprint(
        os_name=sys.platform if os_name is None else os_name,
        harness_id=rp.harness_id if rp.harness_id != "unknown" else "claude-code",
        host_version=host_version,
        command_argv=command_argv,
        profile_config_digest=profile_config_digest,
        recipient_profile=rp,
    )


def make_host_receipt(
    *,
    fingerprint: ReviewProfileFingerprint | None = None,
    receipt_id: str = "rcpt-sp4-2-host-001",
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.NATIVE,
    observer_channel_id: str = REGISTERED_OBSERVER_CHANNEL,
    observed_at: str = "2026-12-06T09:50:00Z",
    failed_probe: O9ProbeKind | None = None,
) -> ReviewHostReceipt:
    fp = fingerprint or make_fingerprint()
    probes = tuple(
        O9ProbeObservation(
            probe_kind=kind,
            passed=(kind is not failed_probe),
            detail_code=(
                "probe_failed"
                if kind is failed_probe
                else (
                    "ok_win32_job_resumed_contained_n2"
                    if (kind is O9ProbeKind.DEADLINE_CLEANUP and fp.os_name == "win32")
                    else "ok"
                )
            ),
        )
        for kind in O9ProbeKind
    )
    return ReviewHostReceipt.build(
        receipt_id=receipt_id,
        receipt_kind=receipt_kind,
        observer_channel_id=observer_channel_id,
        build_digest=BUILD_DIGEST,
        fingerprint=fp,
        probes=probes,
        observed_at=observed_at,
    )


@dataclass
class FakePolicyStore(ReviewPolicyStoreView):
    """Mutable in-memory policy store for fixture tests and live pre-send/retry mutations."""

    repo_policies: dict[str, RepoPolicy] = field(default_factory=dict)
    quarantined_digests: set[str] = field(default_factory=set)
    tombstoned_holders: set[tuple[str, str]] = field(default_factory=set)
    denied_acl_sources: set[tuple[str, str]] = field(default_factory=set)
    denied_acl_checkouts: set[tuple[str, str]] = field(default_factory=set)
    expired_digests: set[str] = field(default_factory=set)
    approvals: list[NewRecipientApproval] = field(default_factory=list)
    unfiltered_approval_override: NewRecipientApproval | None = None

    def get_repo_policy(self, repo_id: str) -> RepoPolicy | None:
        return self.repo_policies.get(repo_id)

    def is_quarantined(self, digest: str) -> bool:
        return digest in self.quarantined_digests

    def is_tombstoned(self, holder_kind: str, holder_id: str) -> bool:
        return (holder_kind, holder_id) in self.tombstoned_holders

    def has_read_acl(
        self,
        principal: Principal,
        *,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None,
        source_ref: ObjectRef,
    ) -> bool:
        if principal.owner_id != owner_id:
            return False
        if (principal.principal_id, repo_id) in self.denied_acl_checkouts:
            return False
        if checkout_id is not None and (principal.principal_id, checkout_id) in self.denied_acl_checkouts:
            return False
        return (principal.principal_id, source_ref.id) not in self.denied_acl_sources

    def is_source_expired(self, source_ref: ObjectRef) -> bool:
        return source_ref.digest in self.expired_digests

    def find_new_recipient_approval(
        self,
        *,
        owner_id: str,
        repo_id: str,
        target_profile: RecipientProfile,
    ) -> NewRecipientApproval | None:
        if self.unfiltered_approval_override is not None:
            return self.unfiltered_approval_override
        target_key = target_profile.segment_key()
        for approval in self.approvals:
            if (
                approval.owner_id == owner_id
                and approval.repo_id == repo_id
                and approval.target_profile.segment_key() == target_key
            ):
                return approval
        return None


@dataclass
class CapturedRun:
    receipt_id: str | None
    fingerprint: ReviewProfileFingerprint
    request: ReviewRunRequest
    captured_bytes: bytes
    prompt_text: str


class FakeSendPointRunner:
    """Fake ``ReviewRunnerPort`` capturing exact outbound UTF-8 bytes without spawning."""

    def __init__(self, *, exit_code: int = 0, timed_out: bool = False) -> None:
        self.calls: list[CapturedRun] = []
        self.exit_code = exit_code
        self.timed_out = timed_out

    @property
    def invocation_count(self) -> int:
        return len(self.calls)

    def run(
        self,
        *,
        receipt: ReviewHostReceipt | None,
        current_fingerprint: ReviewProfileFingerprint,
        request: ReviewRunRequest,
        now: datetime | None = None,
    ) -> ReviewRunResult:
        del now
        captured = request.prompt_text.encode("utf-8")
        self.calls.append(
            CapturedRun(
                receipt_id=None if receipt is None else receipt.receipt_id,
                fingerprint=current_fingerprint,
                request=request,
                captured_bytes=captured,
                prompt_text=request.prompt_text,
            )
        )
        verdict = ReviewProfileVerdict(ReviewProfileState.VERIFIED, "verified")
        fallback_reason: str | None = None
        if self.timed_out:
            fallback_reason = "deadline_exceeded"
        elif self.exit_code != 0:
            fallback_reason = "runner_failed"
        return ReviewRunResult(
            spawned=True,
            verdict=verdict,
            exit_code=None if self.timed_out else self.exit_code,
            timed_out=self.timed_out,
            output_path=None,
            fallback_reason=fallback_reason,
        )


def make_candidate(
    *,
    item_id: str,
    sequence: int,
    recorded_at: str,
    source_kind: ReviewSourceKind,
    summary_kind: str,
    content: JsonValue,
    profile: RecipientProfile | None = None,
    segment_id: str = "seg-01",
    segment_index: int = 1,
    session_ref: str = SESSION_REF_B,
    owner_id: str = OWNER_ID,
    repo_id: str = REPO_ID,
    checkout_id: str = CHECKOUT_ID,
    task_id: str = TASK_ID,
    channel_kind: str = "model_io",
    completed_exchange: bool = True,
    attach_exchange: bool = True,
    content_digest: str | None = None,
    source_ref_digest: str | None = None,
    exchange_digest: str | None = None,
    exchange_profile: RecipientProfile | None = None,
    exchange_segment_id: str | None = None,
    model_call_id: str = "mcall-001",
    lineage_repo_id: str | None = None,
    extra_lineage: tuple[LineageRef, ...] = (),
    lineage_override: frozenset[LineageRef] | None = None,
    unknown_lineage: bool = False,
    declared_exposure: ExposureEvidence | None = ExposureEvidence.SENT_TO_RECIPIENT,
    internal_receipt_ids: tuple[str, ...] = ("served-rcpt-001",),
    carries_internal_ref: bool = False,
    source_ref_id: str | None = None,
) -> ReviewCandidateItem:
    actual_digest = digest_bytes(canonical_json(content))
    c_digest = actual_digest if content_digest is None else content_digest
    ref_digest = actual_digest if source_ref_digest is None else source_ref_digest
    ex_digest = actual_digest if exchange_digest is None else exchange_digest
    ref_id = source_ref_id or f"src-{item_id}"
    source_ref = ObjectRef(kind="event", id=ref_id, revision=1, digest=ref_digest)

    seg_profile = profile or make_profile()
    seg = (
        SessionSegmentRecord(
            segment_id=segment_id,
            session_ref=session_ref,
            segment_index=segment_index,
            profile=seg_profile,
            opened_at="2026-12-06T09:00:00Z",
        )
        if profile is not None or segment_id
        else None
    )
    exchange = (
        ModelExchangeProof(
            item_digest=ex_digest,
            segment_id=exchange_segment_id or segment_id,
            completed_model_call_id=model_call_id,
            completed=completed_exchange,
            recipient_profile=exchange_profile or seg_profile,
        )
        if attach_exchange
        else None
    )

    base_lineage_repo = repo_id if lineage_repo_id is None else lineage_repo_id
    lineage = (
        lineage_override
        if lineage_override is not None
        else frozenset(
            (
                LineageRef(owner_id=owner_id, repo_id=base_lineage_repo, source=source_ref),
                *extra_lineage,
            )
        )
    )
    return ReviewCandidateItem(
        item_id=item_id,
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        task_id=task_id,
        session_ref=session_ref,
        sequence=sequence,
        recorded_at=recorded_at,
        source_kind=source_kind,
        summary_kind=summary_kind,
        source_ref=source_ref,
        content=copy.deepcopy(content),
        content_digest=c_digest,
        channel_kind=channel_kind,
        source_segment=seg,
        model_exchange=exchange,
        lineage=lineage,
        unknown_lineage=unknown_lineage,
        holder_kind="event",
        holder_id=ref_id,
        declared_exposure=declared_exposure,
        internal_receipt_ids=internal_receipt_ids,
        carries_internal_ref=carries_internal_ref,
    )


def expected_outbound_bytes(entries: list[dict[str, JsonValue]]) -> bytes:
    """Compute exact expected canonical UTF-8 JSON bytes from requirement specification literals."""
    items_json: list[JsonValue] = [dict(entry) for entry in entries]
    payload: dict[str, JsonValue] = {
        "schema_version": "skill_review_input_v1",
        "prompt_version": "skill_review_prompt_v1",
        "items": items_json,
    }
    return canonical_json(payload)


def make_run_request(tmp_path: Path) -> ReviewRunRequest:
    in_dir = tmp_path / "input"
    sc_dir = tmp_path / "scratch"
    in_dir.mkdir(parents=True, exist_ok=True)
    sc_dir.mkdir(parents=True, exist_ok=True)
    return ReviewRunRequest(
        input_dir=in_dir,
        scratch_dir=sc_dir,
        prompt_text="placeholder-overwritten-by-domain",
        deadline_s=10.0,
    )


def make_live_context(
    *,
    policy_store: FakePolicyStore | None = None,
    target_profile: RecipientProfile | None = None,
    current_fingerprint: ReviewProfileFingerprint | None = None,
    host_receipt: ReviewHostReceipt | None = None,
    session_state: SessionState = SessionState.ENDED,
    session_ref: str = SESSION_REF_B,
    last_verified_model_call_seq: int | None = 10,
    last_verified_model_call_at: str | None = "2026-12-06T09:40:00Z",
    agent_submitted_skill: bool = False,
    review_success_marker_set: bool = False,
    history_unknown_marker_set: bool = False,
    has_review_material: bool = True,
    accounting_locked: bool = False,
    quota_remaining: int | None = 20,
    now: datetime = BASE_TIME,
) -> tuple[ReviewLiveContext, FakePolicyStore]:
    store = policy_store or FakePolicyStore()
    store.repo_policies.setdefault(
        REPO_ID,
        RepoPolicy(
            repo_id=REPO_ID,
            owner_id=OWNER_ID,
            provider_egress_enabled=True,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        ),
    )
    store.repo_policies.setdefault(
        REPO_EGRESS_OFF_ID,
        RepoPolicy(
            repo_id=REPO_EGRESS_OFF_ID,
            owner_id=OWNER_ID,
            provider_egress_enabled=False,
            automatic_capture_enabled=True,
            manual_submission_enabled=True,
            indexing_enabled=True,
            post_session_review_enabled=True,
        ),
    )
    t_profile = target_profile or make_profile()
    fp = current_fingerprint or make_fingerprint(profile=t_profile)
    rcpt = make_host_receipt(fingerprint=fp) if host_receipt is None else host_receipt
    session_record = SessionRecord(
        session_ref=session_ref,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        principal_id="prin-sp4-01",
        harness_id=t_profile.harness_id if t_profile.harness_id != "unknown" else "claude-code",
        state=session_state,
        last_event_at="2026-12-06T09:45:00Z",
        active_segment_id="seg-01",
        ended_at="2026-12-06T09:45:00Z" if session_state is SessionState.ENDED else None,
    )
    ctx = ReviewLiveContext(
        job_id="job-sp4-review-001",
        principal=make_principal(),
        owner_id=OWNER_ID,
        repo_id=REPO_ID,
        checkout_id=CHECKOUT_ID,
        task_id=TASK_ID,
        session_ref=session_ref,
        session_record=session_record,
        target_profile=t_profile,
        current_fingerprint=fp,
        host_receipt=rcpt,
        registered_observer_channels=frozenset({REGISTERED_OBSERVER_CHANNEL}),
        policy_view=store,
        now=now,
        has_review_material=has_review_material,
        agent_submitted_skill=agent_submitted_skill,
        review_success_marker_set=review_success_marker_set,
        history_unknown_marker_set=history_unknown_marker_set,
        last_verified_model_call_seq=last_verified_model_call_seq,
        last_verified_model_call_at=last_verified_model_call_at,
        max_receipt_age_s=3600.0,
        accounting_locked=accounting_locked,
        quota_remaining=quota_remaining,
    )
    return ctx, store


def build_dataset_1_resend() -> tuple[ReviewLiveContext, FakePolicyStore, list[ReviewCandidateItem], bytes]:
    """Dataset 1 (fixture): resend to exact same verified recipient."""
    profile = make_profile()
    ctx, store = make_live_context(target_profile=profile)
    # Resend does not depend on provider_egress being enabled on source repo.
    store.repo_policies[REPO_ID] = replace(store.repo_policies[REPO_ID], provider_egress_enabled=False)

    item1 = make_candidate(
        item_id="turn-1",
        sequence=2,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user_correction",
        content={"role": "user", "text": "Always run uv run --locked pytest before reporting."},
        profile=profile,
        segment_id="seg-01",
        model_call_id="mcall-internal-01",
        internal_receipt_ids=("served-rcpt-secret-01", "read-ack-secret-01"),
    )
    item2 = make_candidate(
        item_id="obs-2",
        sequence=5,
        recorded_at="2026-12-06T09:20:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "uv run --locked pytest -q", "exit_code": 0},
        profile=profile,
        segment_id="seg-01",
        model_call_id="mcall-internal-02",
        internal_receipt_ids=("served-rcpt-secret-02",),
    )
    expected_bytes = expected_outbound_bytes(
        [
            {
                "content_kind": "filtered_turn",
                "summary_kind": "user_correction",
                "content": {"role": "user", "text": "Always run uv run --locked pytest before reporting."},
            },
            {
                "content_kind": "observed_handoff_item",
                "summary_kind": "command_exit",
                "content": {"command": "uv run --locked pytest -q", "exit_code": 0},
            },
        ]
    )
    assert len(expected_bytes) <= 32 * 1024
    return ctx, store, [item2, item1], expected_bytes


def build_dataset_2_new_recipient() -> tuple[ReviewLiveContext, FakePolicyStore, list[ReviewCandidateItem], bytes]:
    """Dataset 2 (fixture): new approved recipient with one eligible item and one blocked item."""
    source_profile = make_profile(
        harness_id="claude-code",
        provider_endpoint_digest=PROVIDER_OPENROUTER,
        model_config_digest=MODEL_PRIMARY,
        account_digest=ACCOUNT_PRIMARY,
    )
    target_profile = make_profile(
        harness_id="claude-code",
        provider_endpoint_digest=PROVIDER_ANTHROPIC,
        model_config_digest=MODEL_ALT,
        account_digest=ACCOUNT_SECONDARY,
    )
    fp = make_fingerprint(profile=target_profile, profile_config_digest=ALT_CONFIG_DIGEST)
    rcpt = make_host_receipt(fingerprint=fp, receipt_id="rcpt-sp4-2-anthropic-001")
    ctx, store = make_live_context(
        target_profile=target_profile,
        current_fingerprint=fp,
        host_receipt=rcpt,
    )
    store.approvals.append(
        NewRecipientApproval(
            approval_id="appr-new-recipient-001",
            owner_id=OWNER_ID,
            repo_id=REPO_ID,
            target_profile=target_profile,
            approved=True,
            revoked=False,
            expires_at=(BASE_TIME + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    )

    eligible_item = make_candidate(
        item_id="eligible-turn",
        sequence=3,
        recorded_at="2026-12-06T09:15:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user_correction",
        content={"role": "user", "text": "Pin revision_epoch in SkillRef lookups."},
        profile=source_profile,
        segment_id="seg-src-01",
        model_call_id="mcall-new-01",
        internal_receipt_ids=("served-rcpt-new-01",),
    )
    blocked_egress_ref = ObjectRef(kind="lesson", id="lesson-egress-off-1", revision=1, digest=digest_bytes(b"l1"))
    blocked_item = make_candidate(
        item_id="blocked-egress-item",
        sequence=4,
        recorded_at="2026-12-06T09:18:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="error",
        content={"error_signature": "PRIVATE_REPO_SECRET_TRACE_EXCLUDED"},
        profile=source_profile,
        segment_id="seg-src-01",
        model_call_id="mcall-new-02",
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=REPO_EGRESS_OFF_ID, source=blocked_egress_ref),),
        internal_receipt_ids=("served-rcpt-new-02",),
    )
    expected_bytes = expected_outbound_bytes(
        [
            {
                "content_kind": "filtered_turn",
                "summary_kind": "user_correction",
                "content": {"role": "user", "text": "Pin revision_epoch in SkillRef lookups."},
            }
        ]
    )
    return ctx, store, [eligible_item, blocked_item], expected_bytes


def build_dataset_3_missing_target_or_zero_eligible() -> tuple[
    ReviewLiveContext, FakePolicyStore, list[ReviewCandidateItem]
]:
    """Dataset 3 (fixture): missing target profile (unknown provider/account) with readable local item."""
    unknown_target = make_profile(provider_endpoint_digest="unknown", account_digest="unknown")
    fp = make_fingerprint(profile=unknown_target)
    rcpt = make_host_receipt(fingerprint=fp, receipt_id="rcpt-sp4-2-unknown-001")
    ctx, store = make_live_context(
        target_profile=unknown_target,
        current_fingerprint=fp,
        host_receipt=rcpt,
    )
    readable_local_item = make_candidate(
        item_id="local-material-01",
        sequence=1,
        recorded_at="2026-12-06T09:05:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "pytest -q", "exit_code": 1},
        channel_kind="local_capture",
        attach_exchange=False,
        declared_exposure=ExposureEvidence.LOCAL_ONLY,
    )
    foreign_task_item = make_candidate(
        item_id="foreign-task-01",
        sequence=2,
        recorded_at="2026-12-06T09:06:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"role": "user", "text": "Foreign task material should never appear in material_refs."},
        task_id=OTHER_TASK_ID,
    )
    return ctx, store, [readable_local_item, foreign_task_item]


def build_exclusion_matrix_dataset() -> tuple[ReviewLiveContext, FakePolicyStore, list[ReviewCandidateItem], bytes]:
    """Full SP4-2 exclusion matrix on one dataset plus valid positive-twin items."""
    primary_profile = make_profile(account_digest=ACCOUNT_PRIMARY)
    switched_profile = make_profile(account_digest=ACCOUNT_SECONDARY)
    ctx, store = make_live_context(
        target_profile=primary_profile,
        last_verified_model_call_seq=12,
        last_verified_model_call_at="2026-12-06T09:40:00Z",
    )

    valid_turn = make_candidate(
        item_id="valid-turn",
        sequence=2,
        recorded_at="2026-12-06T09:10:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user_correction",
        content={"role": "user", "text": "Valid correction turn that must send."},
        profile=primary_profile,
        segment_id="seg-01",
        model_call_id="mcall-valid-01",
        internal_receipt_ids=("rcpt-valid-01",),
    )
    valid_obs = make_candidate(
        item_id="valid-obs",
        sequence=5,
        recorded_at="2026-12-06T09:20:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "pytest -q tests/integration/test_sp4_review_input.py", "exit_code": 0},
        profile=primary_profile,
        segment_id="seg-01",
        model_call_id="mcall-valid-02",
        internal_receipt_ids=("rcpt-valid-02",),
    )

    # 1. Cross-session event on same task (session A -> session B)
    cross_session = make_candidate(
        item_id="excl-cross-session",
        sequence=1,
        recorded_at="2026-12-06T09:05:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_CROSS_SESSION_A_BYTES"},
        profile=primary_profile,
        session_ref=SESSION_REF_A,
    )
    # 2. Account switch within same session (same harness & provider, different account, unapproved)
    account_switch = make_candidate(
        item_id="excl-account-switch",
        sequence=3,
        recorded_at="2026-12-06T09:15:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "FORBIDDEN_ACCOUNT_SWITCH_BYTES"},
        profile=switched_profile,
        segment_id="seg-02",
        segment_index=2,
    )
    # 3. Digest mismatch
    digest_mismatch = make_candidate(
        item_id="excl-digest-mismatch",
        sequence=6,
        recorded_at="2026-12-06T09:25:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_DIGEST_MISMATCH_BYTES"},
        profile=primary_profile,
        source_ref_digest=digest_bytes(b"tampered-different-digest"),
    )
    # 4. Event after last verified model call (valid model_io & SENT_TO_RECIPIENT so cutoff check is unshadowed)
    after_last_call = make_candidate(
        item_id="excl-after-last-call",
        sequence=13,
        recorded_at="2026-12-06T09:42:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="command_exit",
        content={"command": "FORBIDDEN_AFTER_LAST_MODEL_CALL", "exit_code": 0},
        profile=primary_profile,
        channel_kind="model_io",
        attach_exchange=True,
        declared_exposure=ExposureEvidence.SENT_TO_RECIPIENT,
    )
    # 5. Local-only capture at or before last verified model call
    local_only = make_candidate(
        item_id="excl-local-only",
        sequence=7,
        recorded_at="2026-12-06T09:26:00Z",
        source_kind=ReviewSourceKind.OBSERVED_HANDOFF_ITEM,
        summary_kind="file_changed",
        content={"path": "FORBIDDEN_LOCAL_ONLY_BYTES"},
        profile=primary_profile,
        channel_kind="local_capture",
        attach_exchange=False,
        declared_exposure=ExposureEvidence.LOCAL_ONLY,
    )
    # 6. Unknown / failed send
    unknown_send = make_candidate(
        item_id="excl-unknown-send",
        sequence=8,
        recorded_at="2026-12-06T09:27:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="user",
        content={"text": "FORBIDDEN_UNKNOWN_SEND_BYTES"},
        profile=primary_profile,
        channel_kind="model_io",
        completed_exchange=False,
        declared_exposure=ExposureEvidence.UNKNOWN,
    )
    # 7. Brain-only handoff patch (even from same session)
    brain_patch = make_candidate(
        item_id="excl-brain-patch",
        sequence=9,
        recorded_at="2026-12-06T09:28:00Z",
        source_kind=ReviewSourceKind.HANDOFF_AGENT_PATCH,
        summary_kind="decision",
        content={"text": "FORBIDDEN_BRAIN_ONLY_HANDOFF_PATCH"},
        profile=primary_profile,
    )
    # 8. Derived field carrying ref (nested ref key & explicit derived kind)
    derived_ref = make_candidate(
        item_id="excl-derived-ref",
        sequence=10,
        recorded_at="2026-12-06T09:29:00Z",
        source_kind=ReviewSourceKind.DERIVED_FIELD,
        summary_kind="derived_summary",
        content={"summary": "FORBIDDEN_DERIVED_FIELD", "source_ref": {"id": "src-valid-turn"}},
        profile=primary_profile,
        carries_internal_ref=True,
    )
    # 9. Derived ref smuggled inside an otherwise allowed FILTERED_TURN
    smuggled_ref = make_candidate(
        item_id="excl-smuggled-ref",
        sequence=11,
        recorded_at="2026-12-06T09:30:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "FORBIDDEN_SMUGGLED_REF", "lineage": ["repo-alpha:src-1"]},
        profile=primary_profile,
    )
    # 10. Switched-account item carrying a forbidden lineage source (provider_egress off)
    egress_off_ref = ObjectRef(kind="lesson", id="lesson-egress-off-matrix", revision=1, digest=digest_bytes(b"lo"))
    egress_off_switch = make_candidate(
        item_id="excl-egress-off-switch",
        sequence=4,
        recorded_at="2026-12-06T09:16:00Z",
        source_kind=ReviewSourceKind.FILTERED_TURN,
        summary_kind="assistant",
        content={"text": "FORBIDDEN_EGRESS_OFF_SWITCH_BYTES"},
        profile=switched_profile,
        segment_id="seg-02",
        segment_index=2,
        extra_lineage=(LineageRef(owner_id=OWNER_ID, repo_id=REPO_EGRESS_OFF_ID, source=egress_off_ref),),
    )

    items: list[ReviewCandidateItem] = [
        cross_session,
        valid_turn,
        account_switch,
        egress_off_switch,
        valid_obs,
        digest_mismatch,
        local_only,
        unknown_send,
        brain_patch,
        derived_ref,
        smuggled_ref,
        after_last_call,
    ]
    expected_bytes = expected_outbound_bytes(
        [
            {
                "content_kind": "filtered_turn",
                "summary_kind": "user_correction",
                "content": {"role": "user", "text": "Valid correction turn that must send."},
            },
            {
                "content_kind": "observed_handoff_item",
                "summary_kind": "command_exit",
                "content": {"command": "pytest -q tests/integration/test_sp4_review_input.py", "exit_code": 0},
            },
        ]
    )
    return ctx, store, items, expected_bytes


def contains_any_forbidden_marker(raw_bytes: bytes, markers: list[str]) -> list[str]:
    decoded = raw_bytes.decode("utf-8")
    return [m for m in markers if m in decoded]


def build_raw_snapshot(obj: Any) -> str:
    return canonical_json(obj).decode("utf-8")
