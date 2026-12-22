"""Shared slot, marker & terminal conflict-resolution helpers for SP4-1 admission."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobRecord,
    JobState,
)
from superbrain.domain.improvement.admission import SKILL_REVIEW_JOB_KIND
from superbrain.ports._skill_review_store import (
    SkillReviewSlotRow,
    SkillReviewStorePort,
    SkillReviewWindowRow,
    TaskBindingInfo,
)
from superbrain.ports.kernel import KernelTx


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


def _match_active_slot_outcome(
    *,
    slot: SkillReviewSlotRow,
    active_job_kind: str,
    active_job_scope: tuple[str, str | None, str | None],
    active_job_state: JobState,
    active_job_id: str,
    active_win_task_id: str | None,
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
        and active_win_task_id == slot.task_id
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


def _match_terminal_slot_outcome(
    *,
    slot: SkillReviewSlotRow,
    last_win: SkillReviewWindowRow | None,
    term_job: JobRecord | None,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    expected_binding: tuple[str, str, str, str, str],
    win_digest: str,
) -> SkillReviewAdmissionResult | None:
    expected_states = (
        (JobState.CANCELLED,)
        if slot.last_terminal_outcome == "discarded"
        else (JobState.CANCELLED, JobState.FAILED)
    )
    if (
        last_win is None
        or term_job is None
        or slot.last_terminal_outcome not in ("discarded", "cancelled")
        or last_win.task_id != slot.task_id
        or last_win.status != slot.last_terminal_outcome
        or last_win.source_window_digest != win_digest
        or (
            last_win.owner_id,
            last_win.repo_id,
            last_win.checkout_id,
            last_win.session_ref,
            last_win.principal_id,
        )
        != expected_binding
        or term_job.kind != SKILL_REVIEW_JOB_KIND
        or (term_job.owner_id, term_job.repo_id, term_job.checkout_id) != (owner_id, repo_id, checkout_id)
        or term_job.state not in expected_states
    ):
        return None
    return SkillReviewAdmissionResult(
        admitted=False,
        status="reused_terminal",
        reason_code=f"terminal_{slot.last_terminal_outcome}",
        job_id=term_job.job_id,
        job_state=term_job.state,
        window_no=last_win.window_no,
        window_digest=win_digest,
    )


def _eval_active_slot(
    *,
    slot: SkillReviewSlotRow,
    active_job: JobRecord | None,
    active_win: SkillReviewWindowRow | None,
    trigger_source: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    expected_binding: tuple[str, str, str, str, str],
    win_digest: str,
) -> tuple[bool, SkillReviewAdmissionResult | None]:
    if active_job is None or active_job.state not in (JobState.QUEUED, JobState.LEASED, JobState.RUNNING):
        return False, None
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
    return _match_active_slot_outcome(
        slot=slot,
        active_job_kind=active_job.kind,
        active_job_scope=(active_job.owner_id, active_job.repo_id, active_job.checkout_id),
        active_job_state=active_job.state,
        active_job_id=active_job.job_id,
        active_win_task_id=None if active_win is None else active_win.task_id,
        active_win_binding=win_binding,
        active_win_digest=None if active_win is None else active_win.source_window_digest,
        trigger_source=trigger_source,
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        expected_binding=expected_binding,
        win_digest=win_digest,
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
        m_bind = (marker.owner_id, marker.repo_id, marker.checkout_id, marker.session_ref, marker.principal_id)
        if marker.task_id != task_id or m_bind != expected_binding:
            return None
        if marker.marker_kind == "history_unknown":
            return SkillReviewAdmissionResult(
                admitted=False, status="blocked_history_unknown", reason_code="skill_review_history_unknown"
            )
        intact, m_state = review_store.tx_verify_marker_intact(tx, marker)
        if intact and marker.job_id is not None:
            m_win = review_store.tx_read_window_by_job(tx, marker.job_id)
            return SkillReviewAdmissionResult(
                admitted=False,
                status="already_succeeded",
                reason_code=marker.marker_kind,
                job_id=marker.job_id,
                job_state=m_state,
                window_no=None if m_win is None else m_win.window_no,
                window_digest=marker.source_window_digest,
            )
        return SkillReviewAdmissionResult(
            admitted=False,
            status="result_lost",
            reason_code="skill_review_result_lost",
            job_id=marker.job_id,
            job_state=m_state,
            window_digest=marker.source_window_digest,
        )

    slot = review_store.tx_read_slot_for_reuse(tx, task_id)
    if slot is None or slot.task_id != task_id:
        return None
    slot_binding = (slot.owner_id, slot.repo_id, slot.checkout_id, slot.session_ref, slot.principal_id)
    if slot_binding != expected_binding:
        return None
    if slot.active_job_id is not None:
        active_job = tx.read_job(slot.active_job_id)
        active_win = review_store.tx_read_window_by_job(tx, slot.active_job_id)
        if active_job is not None and active_job.state in (JobState.QUEUED, JobState.LEASED, JobState.RUNNING):
            ok, res = _eval_active_slot(
                slot=slot,
                active_job=active_job,
                active_win=active_win,
                trigger_source=trigger_source,
                owner_id=owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                expected_binding=expected_binding,
                win_digest=win_digest,
            )
            return res if ok else None
    if slot.last_terminal_job_id is not None:
        last_win = review_store.tx_read_window_by_job(tx, slot.last_terminal_job_id)
        term_job = None if last_win is None else tx.read_job(last_win.job_id)
        return _match_terminal_slot_outcome(
            slot=slot,
            last_win=last_win,
            term_job=term_job,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            expected_binding=expected_binding,
            win_digest=win_digest,
        )
    return None


__all__ = [
    "SkillReviewAdmissionResult",
    "_eval_active_slot",
    "_match_terminal_slot_outcome",
    "resolve_admission_revision_conflict",
]
