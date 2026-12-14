"""MCP request/render/seam handlers and daemon auto-scan for SP4-1 ``SkillReviewService``."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from superbrain.application import _skill_review_lifecycle as slife
from superbrain.application import _skill_review_preflight as spreflight
from superbrain.application.dispatch import PreparedEffect
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    Call,
    CallContext,
    ObjectRef,
    Principal,
    Scope,
    StoredResult,
    require_opaque_id,
)
from superbrain.domain.improvement.admission import (
    MAX_REVIEW_WINDOWS_PER_TASK,
    has_w2_qualifying_signal,
)
from superbrain.domain.improvement.review_input import compute_review_window_digest
from superbrain.ports._skill_review_store import SkillReviewPolicyPort, SkillReviewStorePort
from superbrain.ports.clock import Clock
from superbrain.ports.continuity import SessionState
from superbrain.ports.kernel import KernelTx

if TYPE_CHECKING:
    from superbrain.application.skill_review import SkillReviewService


def prepare_mcp_request_improvement(
    svc: SkillReviewService,
    call: Call,
    ctx: CallContext,
    *,
    selected_scope: Scope | None,
    now: datetime,
) -> PreparedEffect:
    """Prepare an atomic ``request_improvement(job_kind='skill_review')`` mutation."""
    workspace_id = require_opaque_id(call.arguments.get("workspace_id"), label="workspace_id")
    if selected_scope is not None and selected_scope.repo_id != workspace_id:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    task_id = require_opaque_id(call.arguments.get("task_id"), label="task_id")

    binding = svc._review_store.resolve_task_session_binding(task_id=task_id)
    if binding is not None:
        if binding.owner_id != ctx.principal.owner_id or binding.repo_id != workspace_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if (
            selected_scope is not None
            and selected_scope.checkout_id is not None
            and binding.checkout_id != selected_scope.checkout_id
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        target_checkout_id = binding.checkout_id
    else:
        slot = svc._review_store.read_slot(task_id)
        if slot is not None:
            if slot.owner_id != ctx.principal.owner_id or slot.repo_id != workspace_id:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            if (
                selected_scope is not None
                and selected_scope.checkout_id is not None
                and slot.checkout_id != selected_scope.checkout_id
            ):
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
        target_checkout_id = (
            selected_scope.checkout_id
            if selected_scope is not None and selected_scope.checkout_id is not None
            else (slot.checkout_id if slot is not None else "")
        )

    auth_scope = Scope(workspace_id, target_checkout_id if target_checkout_id else None)
    if not svc._policy.allows(ctx.principal, auth_scope, action="request_improvement"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if not target_checkout_id:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")

    early, prepped = svc._preflight_review(
        trigger_source="manual",
        owner_id=ctx.principal.owner_id,
        repo_id=workspace_id,
        checkout_id=target_checkout_id,
        task_id=task_id,
        session_ref=None,
        principal=ctx.principal,
        now=now,
    )
    if early is not None:
        if early.status in ("reused_active", "already_succeeded", "reused_terminal") and early.job_id is not None:
            job_id = early.job_id
            obj_ref = ObjectRef(
                kind="improvement_result", id=job_id, revision=1, digest=digest_bytes(job_id.encode("utf-8"))
            )
            return PreparedEffect(
                blobs=(),
                apply=lambda _tx: StoredResult(result_id=job_id, assignment_id=workspace_id, refs=(obj_ref,)),
            )
        if early.status == "result_lost":
            raise BrainError(
                ErrorCode.REVISION_CONFLICT,
                f"skill_review_result_lost: job_id={early.job_id or 'unknown'}",
            )
        if early.status == "blocked_history_unknown":
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill_review_history_unknown")
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, early.reason_code or "capability unavailable")

    assert prepped is not None
    binding, window_no, exposed, win_digest = prepped
    assert svc._current_fingerprint is not None and svc._host_receipt is not None
    _, job_svc = svc._ensure_kernel()
    event_ids = tuple(item.event.event_id for item in exposed)
    spec, payload_bytes, req_digest = slife.build_review_job_spec(
        owner_id=ctx.principal.owner_id,
        repo_id=workspace_id,
        checkout_id=target_checkout_id,
        task_id=task_id,
        session_ref=binding.session_ref,
        window_no=window_no,
        source_window_digest=win_digest,
        event_ids=event_ids,
        fingerprint=svc._current_fingerprint,
        receipt=svc._host_receipt,
        source_refs=tuple(item.source_ref for item in exposed),
        session_fence=svc._review_store.read_session_activity_fence(binding.session_ref),
    )
    pre_job_id = new_id()
    inv_id = slife.reserve_quota_for_window(
        svc._policy,
        job_id=pre_job_id,
        attempt=1,
        task_id=task_id,
        owner_id=ctx.principal.owner_id,
        repo_id=workspace_id,
        writer_epoch=svc._writer_epoch,
        now=now,
    )
    committed_own = False

    def _apply(tx: KernelTx) -> StoredResult:
        nonlocal committed_own
        try:
            job_ref = svc._review_store.tx_admit_review_window(
                tx,
                job_id_hint_spec=spec,
                enqueue_fn=lambda tx_, s_: job_svc.enqueue(tx_, s_, job_id=pre_job_id),
                task_id=task_id,
                owner_id=ctx.principal.owner_id,
                repo_id=workspace_id,
                checkout_id=target_checkout_id,
                session_ref=binding.session_ref,
                principal_id=binding.principal_id,
                window_no=window_no,
                trigger_source="manual",
                source_window_digest=win_digest,
                event_ids=event_ids,
                request_payload_digest=req_digest,
                now=now,
            )
            committed_own = True
            result_job_id = job_ref.job_id
        except BrainError as exc:
            if exc.code is not ErrorCode.REVISION_CONFLICT:
                raise
            resolved = spreflight.resolve_admission_revision_conflict(
                svc._review_store,
                tx,
                trigger_source="manual",
                owner_id=ctx.principal.owner_id,
                repo_id=workspace_id,
                checkout_id=target_checkout_id,
                task_id=task_id,
                binding=binding,
                win_digest=win_digest,
            )
            if resolved is None:
                raise
            if resolved.status == "result_lost":
                raise BrainError(
                    ErrorCode.REVISION_CONFLICT,
                    f"skill_review_result_lost: job_id={resolved.job_id or 'unknown'}",
                ) from exc
            if resolved.status == "blocked_history_unknown":
                raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill_review_history_unknown") from exc
            if (
                resolved.status not in ("reused_active", "already_succeeded", "reused_terminal")
                or resolved.job_id is None
            ):
                raise
            committed_own = False
            result_job_id = resolved.job_id
        obj_ref = ObjectRef(
            kind="improvement_result",
            id=result_job_id,
            revision=1,
            digest=digest_bytes(result_job_id.encode("utf-8")),
        )
        return StoredResult(result_id=result_job_id, assignment_id=workspace_id, refs=(obj_ref,))

    def _finalize(committed_fresh: bool) -> None:
        if not (committed_fresh and committed_own):
            slife.release_unused_quota_reservation(svc._policy, invocation_id=inv_id, now=now)

    return PreparedEffect(blobs=(payload_bytes,), apply=_apply, finalize=_finalize)


def render_request_improvement(
    svc: SkillReviewService, result_id: str, principal: Principal, *, selected_scope: Scope | None
) -> dict[str, JsonValue]:
    _, job_svc = svc._ensure_kernel()
    win = svc._review_store.read_window_by_job(result_id)
    effective_scope = selected_scope
    if win is not None:
        if selected_scope is not None and (
            selected_scope.repo_id != win.repo_id
            or (selected_scope.checkout_id is not None and selected_scope.checkout_id != win.checkout_id)
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        chk_scope = Scope(win.repo_id, win.checkout_id)
        if not svc._policy.allows(principal, chk_scope, action="request_improvement"):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        effective_scope = chk_scope
    job = job_svc.get_job(result_id, principal, selected_scope=effective_scope)
    return {"job_id": job.job_id, "state": job.state.value}


def query_prepare_task_seam(
    svc: SkillReviewService,
    *,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    task_id: str | None,
    now: datetime,
    principal: Principal | None = None,
) -> tuple[tuple[str, ...], dict[str, JsonValue] | None]:
    """Compute live ``degraded_codes`` and optional ``SkillReviewSeam`` for ``prepare_task``."""
    extra_codes: list[str] = []
    if task_id is not None:
        marker = svc._review_store.read_marker(task_id)
        if (
            marker is not None
            and marker.owner_id == owner_id
            and marker.repo_id == repo_id
            and marker.checkout_id == checkout_id
            and (principal is None or marker.principal_id == principal.principal_id)
        ):
            if marker.marker_kind == "history_unknown":
                extra_codes.append("skill_review_history_unknown")
            else:
                intact, _ = svc._review_store.verify_marker_intact(marker)
                if not intact:
                    extra_codes.append("skill_review_result_lost")

    seam: dict[str, JsonValue] | None = None
    repo_policy = svc._policy.snapshot().repo_policies.get(repo_id)
    target_prof = svc._current_fingerprint.recipient_profile if svc._current_fingerprint is not None else None
    eff_prin_id = None if principal is None else principal.principal_id
    candidates = svc._review_store.query_checkout_pending_seam_candidates(
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        now=now,
        target_profile=target_prof,
        principal_id=eff_prin_id,
    )
    for cand in candidates:
        if (cand.owner_id, cand.repo_id, cand.checkout_id) != (owner_id, repo_id, checkout_id):
            continue
        if eff_prin_id is not None and cand.principal_id != eff_prin_id:
            continue
        if cand.slot is not None and cand.slot.active_job_id is not None:
            continue
        if cand.session_state not in (SessionState.ENDED, SessionState.IN_PROGRESS_UNKNOWN):
            continue
        if svc._review_store.has_agent_submitted_skill(task_id=cand.task_id, owner_id=owner_id):
            continue
        readable_exposed = tuple(
            item
            for item in cand.exposed_events
            if item.segment.session_ref == cand.session_ref
            and (
                principal is None
                or svc._review_store.has_source_read_acl(
                    principal,
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=checkout_id,
                    source_ref=item.source_ref,
                )
            )
        )
        readable_pending_refs: tuple[ObjectRef, ...] = (
            ()
            if (
                readable_exposed
                or cand.pending_row is None
                or cand.pending_row.session_ref != cand.session_ref
            )
            else tuple(
                ref
                for ref in cand.pending_row.material_refs
                if principal is None
                or svc._review_store.has_source_read_acl(
                    principal,
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=checkout_id,
                    source_ref=ref,
                )
            )
        )
        if not readable_exposed and not readable_pending_refs:
            continue
        has_cancelled_pending = (
            cand.slot is not None
            and cand.slot.last_terminal_outcome == "cancelled"
            and cand.pending_row is not None
            and cand.pending_row.session_ref == cand.session_ref
        )
        if readable_exposed and not has_cancelled_pending:
            if cand.slot is not None and cand.slot.last_terminal_outcome is not None:
                if (
                    cand.slot.last_window_no >= MAX_REVIEW_WINDOWS_PER_TASK
                    or cand.slot.last_terminal_outcome != "discarded"
                ):
                    continue
                prev_ids = set(cand.slot.last_window_event_refs)
                delta_events = [item.event for item in readable_exposed if item.event.event_id not in prev_ids]
                if not delta_events or not has_w2_qualifying_signal(delta_events):
                    continue
            elif not has_w2_qualifying_signal([item.event for item in readable_exposed]):
                continue
        block_reason = svc._evaluate_blocking_reason(
            owner_id=owner_id,
            repo_id=repo_id,
            repo_policy=repo_policy,
            segment_profiles=tuple(item.segment.profile for item in readable_exposed),
            now=now,
        )
        if block_reason is None:
            continue
        source_refs = (
            tuple(item.source_ref for item in readable_exposed) if readable_exposed else readable_pending_refs
        )
        win_digest = (
            cand.pending_row.source_window_digest
            if (not source_refs and cand.pending_row is not None)
            else compute_review_window_digest(
                task_id=cand.task_id, session_ref=cand.session_ref, source_refs=source_refs
            )
        )
        seam = slife.build_wire_seam(
            task_id=cand.task_id,
            session_ref=cand.session_ref,
            source_window_digest=win_digest,
            internal_reason=block_reason,
            material_refs=source_refs,
        )
        if "skill_review_pending" not in extra_codes:
            extra_codes.append("skill_review_pending")
        break

    return tuple(extra_codes), seam


def run_automatic_review_scan(
    *,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    clock: Clock,
    writer_epoch: int,
    review_service: SkillReviewService | None,
    max_scan: int = 256,
    scan_cursor: list[tuple[str, str] | None] | None = None,
) -> int:
    """Scan newly ended / IN_PROGRESS_UNKNOWN sessions on the daemon tick and invoke shared auto admission."""
    _ = clock, writer_epoch
    if review_service is None or review_store.schema_version < 14 or policy.schema_version < 11:
        return 0
    snap = policy.snapshot()
    admitted = 0
    scanned = 0
    batch_cap = 16
    after: tuple[str, str] | None = scan_cursor[0] if scan_cursor is not None else None
    while admitted < batch_cap and scanned < max_scan:
        page_limit = min(64, max_scan - scanned)
        rows = review_store.list_pending_auto_review_tasks(limit=page_limit, after=after)
        if not rows:
            after = None
            break
        after = (rows[-1][6], rows[-1][0])
        for tid, owner_id, repo_id, chk_id, sref, prin_id, updated_at in rows:
            if admitted >= batch_cap or scanned >= max_scan:
                break
            scanned += 1
            after = (updated_at, tid)
            principal = snap.principals.get(prin_id)
            if (
                principal is None
                or principal.owner_id != owner_id
                or not policy.allows(principal, Scope(repo_id, chk_id), action="request_improvement")
            ):
                continue
            try:
                res = review_service.trigger_post_session_review(
                    owner_id=owner_id,
                    repo_id=repo_id,
                    checkout_id=chk_id,
                    task_id=tid,
                    session_ref=sref,
                    principal=principal,
                )
            except BrainError as err:
                if err.code is ErrorCode.NOT_FOUND:
                    continue
                raise
            if res.admitted:
                admitted += 1
        if len(rows) < page_limit:
            after = None
            break
    if scan_cursor is not None:
        scan_cursor[0] = after
    return admitted
