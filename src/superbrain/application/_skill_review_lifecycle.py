"""Spec builders, provider invocation reservation, and window completion lifecycle for SP4-1."""

from __future__ import annotations

from datetime import datetime

from superbrain.application.jobs import JobService
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    JobErrorCode,
    JobLease,
    JobSpec,
    JobState,
    ObjectRef,
    SkillRef,
    UsageRecord,
    UsageReservation,
    require_decimal,
    result_descriptor,
)
from superbrain.domain.improvement.admission import (
    SKILL_REVIEW_JOB_KIND,
    map_fallback_reason_to_wire,
    session_ref_wire_id,
    utc_day_for,
)
from superbrain.ports._skill_review_store import SkillReviewPolicyPort, SkillReviewStorePort
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort
from superbrain.ports.skill_review import ReviewHostReceipt, ReviewProfileFingerprint


def build_wire_seam(
    *,
    task_id: str,
    session_ref: str,
    source_window_digest: str,
    internal_reason: str,
    material_refs: tuple[ObjectRef, ...],
) -> dict[str, JsonValue]:
    wire_reason, is_policy_blocked = map_fallback_reason_to_wire(internal_reason)
    wire_sref = session_ref_wire_id(session_ref)
    if is_policy_blocked:
        return {
            "task_id": task_id,
            "session_ref": wire_sref,
            "source_window_digest": source_window_digest,
            "reason": "blocked_by_policy",
        }
    return {
        "task_id": task_id,
        "session_ref": wire_sref,
        "source_window_digest": source_window_digest,
        "reason": wire_reason,
        "material_refs": [ref.to_dict() for ref in material_refs[:1024]],
    }


def build_review_job_spec(
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    task_id: str,
    session_ref: str,
    window_no: int,
    source_window_digest: str,
    event_ids: tuple[str, ...],
    fingerprint: ReviewProfileFingerprint,
    receipt: ReviewHostReceipt,
) -> tuple[JobSpec, bytes, str]:
    payload_obj: dict[str, JsonValue] = {
        "schema": "skill_review_job_v1",
        "task_id": task_id,
        "session_ref": session_ref,
        "window_no": window_no,
        "source_window_digest": source_window_digest,
        "event_ids": list(event_ids),
        "fingerprint_digest": fingerprint.compute_digest(),
        "receipt_digest": receipt.receipt_digest,
    }
    payload_bytes = canonical_json(payload_obj)
    req_digest = digest_bytes(
        canonical_json(
            {
                "owner_id": owner_id,
                "repo_id": repo_id,
                "checkout_id": checkout_id,
                "task_id": task_id,
                "session_ref": session_ref,
                "source_window_digest": source_window_digest,
            }
        )
    )
    spec = JobSpec(
        kind=SKILL_REVIEW_JOB_KIND,
        owner_id=owner_id,
        payload=payload_bytes,
        repo_id=repo_id,
        checkout_id=checkout_id,
    )
    return spec, payload_bytes, req_digest


def reserve_quota_for_window(
    policy: SkillReviewPolicyPort,
    *,
    job_id: str,
    attempt: int,
    task_id: str,
    owner_id: str,
    repo_id: str,
    writer_epoch: int,
    now: datetime,
) -> str:
    inv_id = new_id()
    rec = policy.reserve_skill_review_invocation(
        invocation_id=inv_id,
        job_id=job_id,
        attempt=attempt,
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        utc_day=utc_day_for(now),
        writer_epoch=writer_epoch,
        now=now,
    )
    return rec.invocation_id


def reserve_provider_invocation_and_quota(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    job_svc: JobService,
    lease: JobLease,
    max_amount: str,
    now: datetime,
) -> str:
    inv_id = job_svc.reserve_invocation(lease, UsageReservation(max_amount=require_decimal(max_amount)))
    win = review_store.read_window_by_job(lease.job_id)
    if win is not None:
        policy.reserve_skill_review_invocation(
            invocation_id=inv_id,
            job_id=lease.job_id,
            attempt=lease.attempt,
            task_id=win.task_id,
            owner_id=win.owner_id,
            repo_id=win.repo_id,
            utc_day=utc_day_for(now),
            writer_epoch=lease.writer_epoch,
            now=now,
        )
    return inv_id


def record_late_invocation_usage(
    *,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    job_svc: JobService,
    provider_invocation_id: str,
    review_invocation_id: str | None,
    cost_usd: str,
    now: datetime,
) -> None:
    amount = require_decimal(cost_usd)
    job_svc.settle_usage(provider_invocation_id, UsageRecord(amount=amount, complete=True))
    target_id = review_invocation_id
    if target_id is None:
        inv_rec = kernel_store.transact(lambda tx: tx.read_invocation(provider_invocation_id))
        if inv_rec is not None:
            target_id = policy.read_skill_review_invocation_id(inv_rec.job_id)
    if target_id is not None:
        policy.settle_skill_review_invocation(
            invocation_id=target_id,
            spawned=True,
            counted=True,
            cost_usd=amount,
            now=now,
        )


def finish_review_window_and_settle(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_id: str,
    window_status: str,
    job_state: JobState,
    terminal_reason: str | None = None,
    job_error: JobErrorCode | None = None,
    result_ref: SkillRef | None = None,
    spawned: bool,
    counted: bool,
    cost_usd: str,
    now: datetime,
) -> None:
    win = review_store.read_window_by_job(job_id)
    if win is not None:
        marker = review_store.read_marker(win.task_id)
        if marker is not None and marker.marker_kind in (
            "succeeded_draft",
            "succeeded_patch",
            "succeeded_no_candidate",
            "history_unknown",
        ):
            window_status = "cancelled"
            job_state = JobState.CANCELLED
            terminal_reason = "marker_superseded"
            result_ref = None
    if job_state is JobState.SUCCEEDED and result_ref is not None:
        refs = (
            ObjectRef(
                kind="skill",
                id=result_ref.skill_id,
                revision=result_ref.revision,
                digest=result_ref.digest,
                revision_epoch=result_ref.revision_epoch,
            ),
        )
        blob_stager.stage_blob(result_descriptor(job_id, refs))
    kernel_store.transact(
        lambda tx: review_store.tx_finish_review_window(
            tx,
            job_id=job_id,
            window_status=window_status,
            job_state=job_state,
            terminal_reason=terminal_reason,
            job_error=job_error,
            result_ref=result_ref,
            now=now,
        )
    )
    inv_id = policy.read_skill_review_invocation_id(job_id)
    if inv_id is not None:
        policy.settle_skill_review_invocation(
            invocation_id=inv_id,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now,
        )
