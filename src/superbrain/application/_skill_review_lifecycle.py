"""Spec builders, provider invocation reservation, and window completion lifecycle for SP4-1."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

from superbrain.application.jobs import JobService
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    InvocationState,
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
from superbrain.ports.kernel import KernelBlobStagePort, KernelStorePort, KernelTx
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
    source_refs: tuple[ObjectRef, ...] = (),
    session_fence: dict[str, JsonValue] | None = None,
) -> tuple[JobSpec, bytes, str]:
    payload_obj: dict[str, JsonValue] = {
        "schema": "skill_review_job_v1",
        "task_id": task_id,
        "session_ref": session_ref,
        "window_no": window_no,
        "source_window_digest": source_window_digest,
        "event_ids": list(event_ids),
        "event_refs": [ref.to_dict() for ref in source_refs],
        "session_fence": session_fence,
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


def release_unused_quota_reservation(
    policy: SkillReviewPolicyPort, *, invocation_id: str, now: datetime
) -> None:
    """Release an uncommitted pre-send ``skill_review_invocations`` row when admission fails before commit."""
    policy.settle_skill_review_invocation(
        invocation_id=invocation_id,
        spawned=False,
        counted=False,
        cost_usd="unknown",
        now=now,
    )


def resolve_quota_block_reason(
    policy: SkillReviewPolicyPort, *, owner_id: str, repo_id: str, now: datetime
) -> str:
    """Return ``accounting_locked`` if ``skill_review_accounting_locks`` blocks execution, else ``quota_exhausted``."""
    q_stat = policy.read_skill_review_quota_status(owner_id=owner_id, repo_id=repo_id, utc_day=utc_day_for(now))
    return "accounting_locked" if q_stat.locked else "quota_exhausted"


def is_running_lease(kernel_store: KernelStorePort, lease: JobLease) -> bool:
    def _op(tx: KernelTx) -> bool:
        row = tx.read_job(lease.job_id)
        return row is not None and row.matches(lease, JobState.RUNNING)

    return kernel_store.transact(_op)


def reserve_provider_invocation_and_quota(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    job_svc: JobService,
    lease: JobLease,
    max_amount: str,
    now: datetime,
    kernel_store: KernelStorePort | None = None,
) -> str:
    req_amount = require_decimal(max_amount)
    win = review_store.read_window_by_job(lease.job_id)
    if win is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill review window not found")
    ks: KernelStorePort | None = kernel_store if kernel_store is not None else getattr(job_svc, "_store", None)
    if ks is not None and not is_running_lease(ks, lease):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "job lease is not running")

    today_utc = utc_day_for(now)
    existing = policy.read_skill_review_invocation(lease.job_id, lease.attempt)
    if (
        existing is not None
        and existing.pending_rollover_utc_day is not None
        and existing.pending_rollover_writer_epoch is not None
        and not any(
            att == lease.attempt for _pid, att, _st, _ud in review_store.read_provider_invocations_for_job(lease.job_id)
        )
    ):
        policy.rollback_skill_review_rollover(
            invocation_id=existing.invocation_id,
            prev_utc_day=existing.pending_rollover_utc_day,
            prev_writer_epoch=existing.pending_rollover_writer_epoch,
        )
        existing = policy.read_skill_review_invocation(lease.job_id, lease.attempt)

    rolled_from: tuple[str, str, int] | None = None
    if existing is not None and existing.utc_day != today_utc:
        prov_invs = review_store.read_provider_invocations_for_job(lease.job_id)
        if any(att == lease.attempt for _pid, att, _st, _ud in prov_invs):
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill review quota rollover unavailable")
        rolled_from = (existing.invocation_id, existing.utc_day, existing.writer_epoch)

    created_new_inv: str | None = None
    rec = policy.reserve_skill_review_invocation(
        invocation_id=new_id(),
        job_id=lease.job_id,
        attempt=lease.attempt,
        task_id=win.task_id,
        owner_id=win.owner_id,
        repo_id=win.repo_id,
        utc_day=today_utc,
        writer_epoch=lease.writer_epoch,
        now=now,
    )
    if existing is None:
        created_new_inv = rec.invocation_id
    try:
        prov_inv_id = job_svc.reserve_invocation(lease, UsageReservation(max_amount=req_amount))
        if rolled_from is not None:
            policy.confirm_skill_review_rollover(invocation_id=rec.invocation_id)
        return prov_inv_id
    except BaseException:
        has_store_inv = any(
            att == lease.attempt for _pid, att, _st, _ud in review_store.read_provider_invocations_for_job(lease.job_id)
        )
        if not has_store_inv:
            if created_new_inv is not None:
                release_unused_quota_reservation(policy, invocation_id=created_new_inv, now=now)
            elif rolled_from is not None:
                policy.rollback_skill_review_rollover(
                    invocation_id=rolled_from[0],
                    prev_utc_day=rolled_from[1],
                    prev_writer_epoch=rolled_from[2],
                )
        raise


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
    inv_rec = kernel_store.transact(lambda tx: tx.read_invocation(provider_invocation_id))
    if inv_rec is None:
        raise BrainError(ErrorCode.NOT_FOUND, "provider invocation not found")
    expected_review_id = policy.read_skill_review_invocation_id(inv_rec.job_id, inv_rec.attempt)
    if review_invocation_id is not None:
        if expected_review_id is None or review_invocation_id != expected_review_id:
            raise BrainError(ErrorCode.IDEMPOTENCY_CONFLICT, "review_invocation_id mismatch")
        target_id: str | None = review_invocation_id
    else:
        target_id = expected_review_id
    job_svc.settle_usage(provider_invocation_id, UsageRecord(amount=amount, complete=True))
    if target_id is not None:
        policy.settle_skill_review_invocation(
            invocation_id=target_id,
            spawned=True,
            counted=True,
            cost_usd=amount,
            now=now,
        )


def _read_blob_bytes(ks: KernelStorePort, digest: str, holder_id: str) -> bytes | None:
    def _op(tx: KernelTx) -> bytes | None:
        return tx.read_held_blob(digest, holder_id=holder_id)

    return ks.transact(_op)


def _read_settled_provider_cost(
    ks: KernelStorePort | None,
    all_invs: tuple[tuple[str, int, InvocationState, str | None], ...],
    *,
    target_attempt: int,
) -> str | None:
    if ks is None:
        return None
    for prov_inv_id, inv_attempt, inv_state, usage_digest in all_invs:
        if inv_attempt == target_attempt and inv_state is InvocationState.SETTLED and usage_digest is not None:
            raw = _read_blob_bytes(ks, usage_digest, prov_inv_id)
            if raw is None:
                continue
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict):
                amt = parsed.get("amount")
                if isinstance(amt, str) and amt != "unknown":
                    return require_decimal(amt)
    return None


def _settle_provider_and_policy_attempt(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    job_svc: JobService | None,
    job_id: str,
    target_attempt: int,
    spawned: bool,
    counted: bool,
    cost_usd: str,
    now: datetime,
    kernel_store: KernelStorePort | None = None,
) -> None:
    ks: KernelStorePort | None = kernel_store if kernel_store is not None else getattr(job_svc, "_store", None)
    all_invs = review_store.read_provider_invocations_for_job(job_id)
    if job_svc is not None:
        for prov_inv_id, inv_attempt, inv_state, _ud in all_invs:
            if inv_state not in (InvocationState.RESERVED, InvocationState.OUTCOME_UNKNOWN):
                continue
            if inv_attempt == target_attempt:
                if cost_usd != "unknown":
                    job_svc.settle_usage(
                        prov_inv_id, UsageRecord(amount=require_decimal(cost_usd), complete=True)
                    )
                elif not spawned:
                    job_svc.settle_usage(prov_inv_id, UsageRecord(amount="0", complete=True))
                elif inv_state is InvocationState.RESERVED:
                    job_svc.settle_usage(prov_inv_id, UsageRecord(amount=None, complete=False))
            elif inv_attempt < target_attempt and inv_state is InvocationState.RESERVED:
                job_svc.settle_usage(prov_inv_id, UsageRecord(amount=None, complete=False))
        all_invs = review_store.read_provider_invocations_for_job(job_id)

    settled_prov_cost = _read_settled_provider_cost(ks, all_invs, target_attempt=target_attempt)
    has_prov_charge = settled_prov_cost is not None and Decimal(settled_prov_cost) != Decimal(0)
    eff_cost = settled_prov_cost if has_prov_charge and settled_prov_cost is not None else cost_usd
    eff_spawned = spawned or has_prov_charge
    eff_counted = counted or has_prov_charge

    for prec in policy.list_skill_review_invocation_attempts(job_id):
        if prec.attempt < target_attempt and prec.state == "reserved":
            policy.settle_skill_review_invocation(
                invocation_id=prec.invocation_id,
                spawned=prec.spawned,
                counted=True,
                cost_usd="unknown",
                outcome_unknown=True,
                now=now,
            )
        elif prec.attempt == target_attempt:
            policy.settle_skill_review_invocation(
                invocation_id=prec.invocation_id,
                spawned=eff_spawned,
                counted=eff_counted,
                cost_usd=eff_cost,
                now=now,
            )


def _decode_settlement(
    settlement_json: str | None, *, fallback_attempt: int, spawned: bool, counted: bool, cost_usd: str
) -> tuple[int, bool, bool, str]:
    if not settlement_json:
        return fallback_attempt, spawned, counted, cost_usd
    raw = json.loads(settlement_json)
    return (
        int(raw["attempt"]),
        bool(raw["spawned"]),
        bool(raw["counted"]),
        str(raw["cost_usd"]),
    )


def finish_review_window_and_settle(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    kernel_store: KernelStorePort,
    blob_stager: KernelBlobStagePort,
    job_svc: JobService | None = None,
    job_id: str,
    window_status: str,
    job_state: JobState,
    terminal_reason: str | None = None,
    job_error: JobErrorCode | None = None,
    result_ref: SkillRef | None = None,
    spawned: bool,
    counted: bool,
    cost_usd: str,
    expected_writer_epoch: int | None = None,
    expected_lease: JobLease | None = None,
    now: datetime,
) -> None:
    win = review_store.read_window_by_job(job_id)
    stage_ref = result_ref
    if win is not None:
        marker = review_store.read_marker(win.task_id)
        if marker is not None and marker.marker_kind in (
            "succeeded_draft",
            "succeeded_patch",
            "succeeded_no_candidate",
            "history_unknown",
        ):
            stage_ref = None
    if job_state is JobState.SUCCEEDED and stage_ref is not None:
        refs = (
            ObjectRef(
                kind="skill",
                id=stage_ref.skill_id,
                revision=stage_ref.revision,
                digest=stage_ref.digest,
                revision_epoch=stage_ref.revision_epoch,
            ),
        )
        blob_stager.stage_blob(result_descriptor(job_id, refs))
    finished_win = kernel_store.transact(
        lambda tx: review_store.tx_finish_review_window(
            tx,
            job_id=job_id,
            window_status=window_status,
            job_state=job_state,
            terminal_reason=terminal_reason,
            job_error=job_error,
            result_ref=stage_ref,
            expected_writer_epoch=expected_writer_epoch,
            expected_lease=expected_lease,
            spawned=spawned,
            counted=counted,
            cost_usd=cost_usd,
            now=now,
        )
    )
    fallback_att = expected_lease.attempt if expected_lease is not None else 1
    t_attempt, t_spawned, t_counted, t_cost = _decode_settlement(
        finished_win.settlement_json,
        fallback_attempt=fallback_att,
        spawned=spawned,
        counted=counted,
        cost_usd=cost_usd,
    )
    _settle_provider_and_policy_attempt(
        review_store=review_store,
        policy=policy,
        job_svc=job_svc,
        job_id=job_id,
        target_attempt=t_attempt,
        spawned=t_spawned,
        counted=t_counted,
        cost_usd=t_cost,
        now=now,
        kernel_store=kernel_store,
    )


def _reconcile_pending_rollovers(
    *, review_store: SkillReviewStorePort, policy: SkillReviewPolicyPort
) -> int:
    reconciled = 0
    for rec in policy.list_pending_rollover_invocations():
        prov_invs = review_store.read_provider_invocations_for_job(rec.job_id)
        backed = any(att == rec.attempt for _pid, att, _st, _ud in prov_invs)
        if backed:
            if policy.confirm_skill_review_rollover(invocation_id=rec.invocation_id):
                reconciled += 1
        elif rec.pending_rollover_utc_day is not None and rec.pending_rollover_writer_epoch is not None:
            if policy.rollback_skill_review_rollover(
                invocation_id=rec.invocation_id,
                prev_utc_day=rec.pending_rollover_utc_day,
                prev_writer_epoch=rec.pending_rollover_writer_epoch,
            ):
                reconciled += 1
    return reconciled


def reconcile_pending_review_settlements(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    job_svc: JobService,
    now: datetime,
) -> int:
    """Finish unbacked crash rollovers and stranded settlements after crash or terminal commit."""
    reconciled = _reconcile_pending_rollovers(review_store=review_store, policy=policy)
    for win in review_store.list_terminal_windows_with_settlement():
        if not win.settlement_json:
            continue
        t_attempt, t_spawned, t_counted, t_cost = _decode_settlement(
            win.settlement_json, fallback_attempt=1, spawned=False, counted=False, cost_usd="unknown"
        )
        all_prov = review_store.read_provider_invocations_for_job(win.job_id)
        needs_prov = any(
            (
                att == t_attempt
                and (
                    st is InvocationState.RESERVED
                    or (st is InvocationState.OUTCOME_UNKNOWN and t_cost != "unknown")
                )
            )
            or (att < t_attempt and st is InvocationState.RESERVED)
            for _pid, att, st, _ud in all_prov
        )
        has_settled_prov = any(
            att == t_attempt and st is InvocationState.SETTLED for _pid, att, st, _ud in all_prov
        )
        pol_rec = policy.read_skill_review_invocation(win.job_id, t_attempt)
        needs_pol = pol_rec is not None and (
            pol_rec.state == "reserved"
            or (has_settled_prov and (pol_rec.state != "settled" or pol_rec.cost_usd == "unknown"))
            or any(
                r.attempt < t_attempt and r.state == "reserved"
                for r in policy.list_skill_review_invocation_attempts(win.job_id)
            )
        )
        if not (needs_prov or needs_pol):
            continue
        _settle_provider_and_policy_attempt(
            review_store=review_store,
            policy=policy,
            job_svc=job_svc,
            job_id=win.job_id,
            target_attempt=t_attempt,
            spawned=t_spawned,
            counted=t_counted,
            cost_usd=t_cost,
            now=now,
        )
        reconciled += 1
    return reconciled
