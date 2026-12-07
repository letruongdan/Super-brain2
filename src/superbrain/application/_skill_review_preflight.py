"""Pre-flight eligibility, O9 profile, recipient, & quota gate logic for SP4-1 skill review."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from superbrain.application import _skill_review_lifecycle as slife
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobState,
    ObjectRef,
    Principal,
    RepoPolicy,
    Scope,
    require_opaque_id,
    require_sha256_digest,
)
from superbrain.domain.improvement.admission import (
    MAX_REVIEW_WINDOWS_PER_TASK,
    SKILL_REVIEW_JOB_KIND,
    has_w2_qualifying_signal,
    map_fallback_reason_to_wire,
    utc_day_for,
)
from superbrain.domain.improvement.review_input import (
    compute_review_window_digest,
    verify_review_profile_receipt,
)
from superbrain.ports._skill_review_store import (
    ExposedReviewEvent,
    SkillReviewSlotRow,
    SkillReviewStorePort,
    TaskBindingInfo,
)
from superbrain.ports.continuity import RecipientProfile, SessionState
from superbrain.ports.kernel import KernelTx

if TYPE_CHECKING:
    from superbrain.application.skill_review import SkillReviewService


@dataclass(frozen=True)
class SkillReviewAdmissionResult:
    """Typed outcome of unified automatic or manual ``skill_review`` admission."""

    admitted: bool
    status: Literal[
        "admitted",
        "reused_active",
        "reused_terminal",
        "already_succeeded",
        "result_lost",
        "blocked_history_unknown",
        "blocked_discarded",
        "pending_fallback",
        "slot_busy",
    ]
    reason_code: str
    job_id: str | None = None
    job_state: JobState | None = None
    window_no: int | None = None
    window_digest: str | None = None
    fallback: dict[str, JsonValue] | None = None


def gate_o9_profile(svc: SkillReviewService, now: datetime) -> str | None:
    if svc._current_fingerprint is None or svc._host_receipt is None:
        return "profile_unverified"
    verdict = verify_review_profile_receipt(
        svc._host_receipt,
        current_fingerprint=svc._current_fingerprint,
        registered_observer_channels=svc._observer_channels,
        now=now,
        max_age_s=svc._max_receipt_age_s,
    )
    return None if verdict.state.value == "verified" else "profile_unverified"


def verify_matching_recipient(svc: SkillReviewService, segments: tuple[RecipientProfile, ...]) -> bool:
    if not segments or svc._current_fingerprint is None:
        return False
    tp = svc._current_fingerprint.recipient_profile
    if not tp.is_complete:
        return False
    return all(seg.is_complete and seg.segment_key() == tp.segment_key() for seg in segments)


def evaluate_blocking_reason(
    svc: SkillReviewService,
    *,
    owner_id: str,
    repo_id: str,
    repo_policy: RepoPolicy | None,
    segment_profiles: tuple[RecipientProfile, ...],
    now: datetime,
) -> str | None:
    if repo_policy is None or repo_policy.owner_id != owner_id or not repo_policy.manual_submission_enabled:
        return "blocked_by_policy"
    if not repo_policy.post_session_review_enabled:
        return "post_session_review_disabled"
    if not repo_policy.provider_egress_enabled:
        return "no_valid_recipient"
    live_epoch = svc._review_store.current_restore_epoch()
    if svc._policy.is_skill_serving_blocked_by_dr_lock(live_epoch):
        return "accounting_locked"
    q_stat = svc._policy.read_skill_review_quota_status(
        owner_id=owner_id, repo_id=repo_id, utc_day=utc_day_for(now)
    )
    if q_stat.locked:
        return "accounting_locked"
    if not q_stat.enabled or q_stat.remaining <= 0:
        return "quota_exhausted"
    if gate_o9_profile(svc, now) is not None:
        return "profile_unverified"
    if not verify_matching_recipient(svc, segment_profiles):
        return "no_valid_recipient"
    return None


def _match_active_slot_outcome(
    *,
    slot: SkillReviewSlotRow,
    active_job_kind: str,
    active_job_scope: tuple[str, str | None, str | None],
    active_job_state: JobState,
    active_job_id: str,
    active_win_binding: tuple[str, str, str, str, str] | None,
    active_win_digest: str | None,
    trigger_source: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    expected_binding: tuple[str, str, str, str, str],
    win_digest: str,
) -> tuple[bool, SkillReviewAdmissionResult | None]:
    """Return ``(binding_ok, admission_result_or_none)`` enforcing identical active-slot invariants."""
    binding_ok = (
        active_job_kind == SKILL_REVIEW_JOB_KIND
        and active_job_scope == (owner_id, repo_id, checkout_id)
        and active_win_binding == expected_binding
        and active_win_digest == slot.active_window_digest
    )
    if not binding_ok:
        return False, None
    if trigger_source == "manual" or slot.active_window_digest == win_digest:
        return True, SkillReviewAdmissionResult(
            admitted=False,
            status="reused_active",
            reason_code="active_slot_reused",
            job_id=active_job_id,
            job_state=active_job_state,
            window_no=slot.active_window_no,
            window_digest=slot.active_window_digest,
        )
    return True, SkillReviewAdmissionResult(
        admitted=False,
        status="slot_busy",
        reason_code="active_slot_occupied",
        job_id=active_job_id,
        job_state=active_job_state,
        window_no=slot.active_window_no,
        window_digest=slot.active_window_digest,
    )


def resolve_admission_revision_conflict(
    review_store: SkillReviewStorePort,
    tx: KernelTx,
    *,
    trigger_source: Literal["auto", "manual"],
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    task_id: str,
    binding: TaskBindingInfo,
    win_digest: str,
) -> SkillReviewAdmissionResult | None:
    """Resolve concurrent ``REVISION_CONFLICT`` identically for direct service and MCP ``_apply`` paths."""
    expected_binding = (
        binding.owner_id,
        binding.repo_id,
        binding.checkout_id,
        binding.session_ref,
        binding.principal_id,
    )
    marker = review_store.tx_read_marker(tx, task_id)
    if marker is not None:
        if marker.marker_kind == "history_unknown":
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_history_unknown", reason_code="skill_review_history_unknown"
            )
        m_job = None if marker.job_id is None else tx.read_job(marker.job_id)
        m_win = None if marker.job_id is None else review_store.tx_read_window_by_job(tx, marker.job_id)
        if (
            m_job is not None
            and m_job.state is JobState.SUCCEEDED
            and m_win is not None
            and m_win.status == marker.marker_kind
        ):
            return SkillReviewAdmissionResult(
                admitted=False,
                status="already_succeeded",
                reason_code=marker.marker_kind,
                job_id=marker.job_id,
                job_state=JobState.SUCCEEDED,
                window_no=m_win.window_no,
                window_digest=marker.source_window_digest,
            )
        return SkillReviewAdmissionResult(
            admitted=False,
            status="result_lost",
            reason_code="skill_review_result_lost",
            job_id=marker.job_id,
            job_state=None if m_job is None else m_job.state,
            window_digest=marker.source_window_digest,
        )

    slot = review_store.tx_read_slot_for_reuse(tx, task_id)
    if slot is None:
        return None
    slot_binding = (slot.owner_id, slot.repo_id, slot.checkout_id, slot.session_ref, slot.principal_id)
    if slot_binding != expected_binding:
        return None
    if slot.active_job_id is not None:
        active_job = tx.read_job(slot.active_job_id)
        active_win = review_store.tx_read_window_by_job(tx, slot.active_job_id)
        if active_job is not None and active_job.state in (JobState.QUEUED, JobState.LEASED, JobState.RUNNING):
            win_binding = (
                None
                if active_win is None
                else (
                    active_win.owner_id,
                    active_win.repo_id,
                    active_win.checkout_id,
                    active_win.session_ref,
                    active_win.principal_id,
                )
            )
            ok, res = _match_active_slot_outcome(
                slot=slot,
                active_job_kind=active_job.kind,
                active_job_scope=(active_job.owner_id, active_job.repo_id, active_job.checkout_id),
                active_job_state=active_job.state,
                active_job_id=active_job.job_id,
                active_win_binding=win_binding,
                active_win_digest=None if active_win is None else active_win.source_window_digest,
                trigger_source=trigger_source,
                owner_id=owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                expected_binding=expected_binding,
                win_digest=win_digest,
            )
            return res if ok else None
    if slot.last_terminal_job_id is not None and slot.last_terminal_outcome in ("discarded", "cancelled"):
        last_win = review_store.tx_read_window_by_job(tx, slot.last_terminal_job_id)
        if (
            last_win is not None
            and last_win.source_window_digest == win_digest
            and (last_win.owner_id, last_win.repo_id, last_win.checkout_id, last_win.session_ref, last_win.principal_id)
            == expected_binding
        ):
            term_job = tx.read_job(last_win.job_id)
            if (
                term_job is not None
                and term_job.kind == SKILL_REVIEW_JOB_KIND
                and (term_job.owner_id, term_job.repo_id, term_job.checkout_id) == (owner_id, repo_id, checkout_id)
            ):
                return SkillReviewAdmissionResult(
                    admitted=False,
                    status="reused_terminal",
                    reason_code=f"terminal_{slot.last_terminal_outcome}",
                    job_id=term_job.job_id,
                    job_state=term_job.state,
                    window_no=last_win.window_no,
                    window_digest=win_digest,
                )
    return None


def record_and_build_fallback(
    svc: SkillReviewService,
    *,
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    session_ref: str,
    win_digest: str,
    internal_reason: str,
    material_refs: tuple[ObjectRef, ...],
    now: datetime,
) -> SkillReviewAdmissionResult:
    _, blocked_by_policy = map_fallback_reason_to_wire(internal_reason)
    wire_seam = slife.build_wire_seam(
        task_id=task_id,
        session_ref=session_ref,
        source_window_digest=win_digest,
        internal_reason=internal_reason,
        material_refs=material_refs,
    )
    svc._review_store.upsert_pending_review(
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        session_ref=session_ref,
        source_window_digest=win_digest,
        reason=str(wire_seam["reason"]),
        material_refs=material_refs,
        blocked_by_policy=blocked_by_policy,
        now=now,
    )
    return SkillReviewAdmissionResult(
        admitted=False,
        status="pending_fallback",
        reason_code=internal_reason,
        window_digest=win_digest,
        fallback=wire_seam,
    )


def preflight_review(
    svc: SkillReviewService,
    *,
    trigger_source: Literal["auto", "manual"],
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    task_id: str,
    session_ref: str | None,
    principal: Principal,
    now: datetime,
) -> tuple[
    SkillReviewAdmissionResult | None,
    tuple[TaskBindingInfo, int, tuple[ExposedReviewEvent, ...], str] | None,
]:
    require_opaque_id(owner_id, label="owner_id")
    require_opaque_id(repo_id, label="repo_id")
    require_opaque_id(checkout_id, label="checkout_id")
    require_opaque_id(task_id, label="task_id")
    if session_ref is not None:
        require_sha256_digest(session_ref)

    if (
        principal.owner_id != owner_id
        or not svc._policy.allows(principal, Scope(repo_id, checkout_id), action="request_improvement")
    ):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    binding = svc._review_store.resolve_task_session_binding(task_id=task_id)
    if binding is None:
        if trigger_source == "manual" and svc._review_store.read_slot(task_id) is None:
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_discarded", reason_code="no_review_material"
            ), None
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
        ), None

    if (binding.owner_id, binding.repo_id, binding.checkout_id, binding.principal_id) != (
        owner_id,
        repo_id,
        checkout_id,
        principal.principal_id,
    ):
        if trigger_source == "manual":
            raise BrainError(ErrorCode.REVISION_CONFLICT, "task binding conflict")
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
        ), None
    if session_ref is not None and binding.session_ref != session_ref:
        if trigger_source == "manual":
            raise BrainError(ErrorCode.REVISION_CONFLICT, "session_ref conflict against task binding")
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
        ), None

    # 1. Check durable §8.10 markers FIRST before slot, window, or quota!
    marker = svc._review_store.read_marker(task_id)
    if marker is not None:
        if (marker.owner_id, marker.repo_id, marker.checkout_id, marker.session_ref, marker.principal_id) != (
            binding.owner_id,
            binding.repo_id,
            binding.checkout_id,
            binding.session_ref,
            binding.principal_id,
        ):
            if trigger_source == "manual":
                raise BrainError(ErrorCode.REVISION_CONFLICT, "marker binding conflict")
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
            ), None
        if marker.marker_kind == "history_unknown":
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_history_unknown", reason_code="skill_review_history_unknown"
            ), None
        intact, j_state = svc._review_store.verify_marker_intact(marker)
        if intact:
            return SkillReviewAdmissionResult(
                admitted=False,
                status="already_succeeded",
                reason_code=marker.marker_kind,
                job_id=marker.job_id,
                job_state=j_state,
                window_digest=marker.source_window_digest,
            ), None
        return SkillReviewAdmissionResult(
            admitted=False,
            status="result_lost",
            reason_code="skill_review_result_lost",
            job_id=marker.job_id,
            job_state=j_state,
            window_digest=marker.source_window_digest,
        ), None

    if svc._review_store.has_agent_submitted_skill(task_id=task_id, owner_id=owner_id):
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="agent_already_submitted_skill"
        ), None

    # 2. Check existing slot & active W1 job (enforce full 5-tuple binding & window parity)
    slot = svc._review_store.read_slot(task_id)
    expected_binding = (
        binding.owner_id,
        binding.repo_id,
        binding.checkout_id,
        binding.session_ref,
        binding.principal_id,
    )
    if slot is not None and (
        slot.owner_id,
        slot.repo_id,
        slot.checkout_id,
        slot.session_ref,
        slot.principal_id,
    ) != expected_binding:
        if trigger_source == "manual":
            raise BrainError(ErrorCode.REVISION_CONFLICT, "slot binding conflict")
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
        ), None

    target_profile = svc._current_fingerprint.recipient_profile if svc._current_fingerprint is not None else None
    exposed = svc._review_store.list_eligible_exposed_events(
        task_id=task_id, session_ref=binding.session_ref, now=now, target_profile=target_profile
    )
    source_refs = tuple(item.source_ref for item in exposed)
    win_digest = compute_review_window_digest(
        task_id=task_id, session_ref=binding.session_ref, source_refs=source_refs
    )

    if slot is not None and slot.active_job_id is not None:
        ks, _ = svc._ensure_kernel()
        active_job = ks.transact(lambda tx: tx.read_job(slot.active_job_id or ""))
        active_win = svc._review_store.read_window_by_job(slot.active_job_id)
        if active_job is not None and active_job.state in (JobState.QUEUED, JobState.LEASED, JobState.RUNNING):
            win_binding = (
                None
                if active_win is None
                else (
                    active_win.owner_id,
                    active_win.repo_id,
                    active_win.checkout_id,
                    active_win.session_ref,
                    active_win.principal_id,
                )
            )
            ok, outcome = _match_active_slot_outcome(
                slot=slot,
                active_job_kind=active_job.kind,
                active_job_scope=(active_job.owner_id, active_job.repo_id, active_job.checkout_id),
                active_job_state=active_job.state,
                active_job_id=active_job.job_id,
                active_win_binding=win_binding,
                active_win_digest=None if active_win is None else active_win.source_window_digest,
                trigger_source=trigger_source,
                owner_id=owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                expected_binding=expected_binding,
                win_digest=win_digest,
            )
            if not ok:
                if trigger_source == "manual":
                    raise BrainError(ErrorCode.REVISION_CONFLICT, "active review job binding conflict")
                return SkillReviewAdmissionResult(
                    admitted=False, status="blocked_discarded", reason_code="binding_mismatch"
                ), None
            return outcome, None

    if binding.session_state not in (SessionState.ENDED, SessionState.IN_PROGRESS_UNKNOWN):
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="session_still_active"
        ), None

    if not exposed:
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="no_review_material"
        ), None

    # 3. Same-window terminal retry (§8.10:901), else W1 or W2 after W1 discarded + delta signal
    window_no = 1
    if slot is not None and slot.last_terminal_outcome is not None:
        if slot.last_terminal_job_id is not None and slot.last_terminal_outcome in ("discarded", "cancelled"):
            last_win = svc._review_store.read_window_by_job(slot.last_terminal_job_id)
            if (
                last_win is not None
                and last_win.source_window_digest == win_digest
                and (
                    last_win.owner_id,
                    last_win.repo_id,
                    last_win.checkout_id,
                    last_win.session_ref,
                    last_win.principal_id,
                )
                == expected_binding
            ):
                ks, _ = svc._ensure_kernel()
                term_job = ks.transact(lambda tx: tx.read_job(last_win.job_id))
                if term_job is not None:
                    return SkillReviewAdmissionResult(
                        admitted=False,
                        status="reused_terminal",
                        reason_code=f"terminal_{slot.last_terminal_outcome}",
                        job_id=term_job.job_id,
                        job_state=term_job.state,
                        window_no=last_win.window_no,
                        window_digest=win_digest,
                    ), None
        if slot.last_window_no >= MAX_REVIEW_WINDOWS_PER_TASK:
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_discarded", reason_code="max_windows_reached"
            ), None
        if slot.last_terminal_outcome != "discarded":
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_discarded", reason_code="w1_not_discarded"
            ), None
        prev_ids = set(slot.last_window_event_refs)
        delta_events = [item.event for item in exposed if item.event.event_id not in prev_ids]
        if not delta_events or not has_w2_qualifying_signal(delta_events):
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_discarded", reason_code="no_new_signal_for_w2"
            ), None
        window_no = 2
    elif trigger_source == "auto" and not has_w2_qualifying_signal([item.event for item in exposed]):
        return SkillReviewAdmissionResult(
            admitted=False, status="blocked_discarded", reason_code="no_qualifying_signal"
        ), None

    # 4. Pre-send policy, quota, O9 & recipient verification gates
    repo_policy = svc._policy.snapshot().repo_policies.get(repo_id)
    block_reason = evaluate_blocking_reason(
        svc,
        owner_id=owner_id,
        repo_id=repo_id,
        repo_policy=repo_policy,
        segment_profiles=tuple(item.segment.profile for item in exposed),
        now=now,
    )
    if block_reason is not None:
        fb_res = record_and_build_fallback(
            svc,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            session_ref=binding.session_ref,
            win_digest=win_digest,
            internal_reason=block_reason,
            material_refs=source_refs,
            now=now,
        )
        return fb_res, None

    return None, (binding, window_no, exposed, win_digest)
