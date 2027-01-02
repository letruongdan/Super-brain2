"""SP3-5 SkillUsage 5-level tracking & record_outcome / request_improvement helpers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import cast

from superbrain.application.send_attempts import extract_projected_read_acks, record_projected_read_acks
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactReadAck,
    Call,
    CallContext,
    ObjectRef,
    Principal,
    Scope,
    SkillRef,
    SkillStatus,
    StoredResult,
    require_opaque_id,
)
from superbrain.domain.skills.eligibility import is_readable_in_scope
from superbrain.ports._skill_ports import SkillPolicyPort, SkillStorePort
from superbrain.ports.clock import Clock
from superbrain.ports.kernel import KernelPolicyPort, KernelTx
from superbrain.ports.lesson_store import FeedbackSource
from superbrain.ports.skills import SkillUsageBreakdownDTO


def authorize_stored_outcome_scope(
    policy: SkillPolicyPort,
    principal: Principal,
    *,
    row_repo_id: str,
    row_checkout_id: str | None,
    row_principal_id: str,
    selected_scope: Scope | None,
    action: str,
    not_found_msg: str,
) -> None:
    """Require a recoverable originating checkout_id and verify policy access against it."""
    if row_principal_id != principal.principal_id or not row_checkout_id:
        raise BrainError(ErrorCode.NOT_FOUND, not_found_msg)
    if selected_scope is not None:
        if selected_scope.repo_id != row_repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, not_found_msg)
        if selected_scope.checkout_id is not None and row_checkout_id != selected_scope.checkout_id:
            raise BrainError(ErrorCode.NOT_FOUND, not_found_msg)
    if not policy.allows(principal, Scope(row_repo_id, row_checkout_id), action=action):
        raise BrainError(ErrorCode.NOT_FOUND, not_found_msg)


class SkillUsageServiceMixin:
    """Service-layer SP3-5 usage tracking & outcome handlers mixed into ``SkillService``."""

    _skills: SkillStorePort
    _policy: SkillPolicyPort
    _clock: Clock

    def prepare_record_outcome(
        self, call: Call, ctx: CallContext, *, now: datetime,
        also: Callable[[KernelTx, FeedbackSource], None] | None = None,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx], StoredResult]]:
        """``also`` runs in the transaction that stores the outcome, never when an old answer is repeated."""
        args = call.arguments
        workspace_id = require_opaque_id(args.get("workspace_id"), label="workspace_id")
        delivery_id = require_opaque_id(args.get("delivery_id"), label="delivery_id")
        outcome = str(args.get("outcome", ""))
        if outcome not in {"success", "failure", "unknown"}:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid outcome")

        deliv = self._skills.read_work_delivery_scope(delivery_id, owner_id=ctx.principal.owner_id)
        if deliv is None:
            raise BrainError(ErrorCode.NOT_FOUND, "delivery not found")
        task_id, repo_id, checkout_id, deliv_principal_id = deliv
        if repo_id != workspace_id or deliv_principal_id != ctx.principal.principal_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if call.selected_scope is not None:
            if call.selected_scope.repo_id != repo_id:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            if call.selected_scope.checkout_id is not None and call.selected_scope.checkout_id != checkout_id:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
        scope = Scope(repo_id, checkout_id)
        if not self._policy.allows(ctx.principal, scope, action="record_outcome"):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")

        if self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch()):
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill serving blocked by DR lock")

        raw_acks = args.get("read_acks")
        projected_acks = (
            extract_projected_read_acks({"read_acks": raw_acks})
            if raw_acks is not None
            else ()
        )

        applied_skill_refs: list[SkillRef] = []
        seen_applied: set[SkillRef] = set()
        raw_applied = args.get("applied_refs")
        if raw_applied is not None:
            if not isinstance(raw_applied, list):
                raise BrainError(ErrorCode.INVALID_INPUT, "invalid applied_refs")
            for item in raw_applied:
                if not isinstance(item, Mapping):
                    raise BrainError(ErrorCode.INVALID_INPUT, "invalid applied_ref")
                obj = ObjectRef.from_dict(item)
                if obj.kind == "skill":
                    if obj.revision_epoch is None:
                        raise BrainError(ErrorCode.INVALID_INPUT, "missing revision_epoch on applied skill")
                    sref = SkillRef(
                        skill_id=obj.id,
                        revision_epoch=obj.revision_epoch,
                        revision=obj.revision,
                        digest=obj.digest,
                    )
                    rev = self._skills.read_revision_by_ref(sref)
                    if rev is None or not is_readable_in_scope(
                        skill_scope=rev.scope,
                        skill_owner_id=rev.owner_id,
                        skill_repo_id=rev.repo_key,
                        caller_owner_id=ctx.principal.owner_id,
                        caller_repo_id=repo_id,
                    ):
                        raise BrainError(ErrorCode.NOT_FOUND, "applied skill not found")
                    st = self._skills.get_status_by_ref(sref)
                    blocked_states = {
                        SkillStatus.REVOKED,
                        SkillStatus.QUARANTINED,
                        SkillStatus.PENDING_APPROVAL,
                        SkillStatus.REJECTED,
                    }
                    if st in blocked_states:
                        raise BrainError(ErrorCode.NOT_FOUND, "applied skill not found")
                    if sref not in seen_applied:
                        seen_applied.add(sref)
                        applied_skill_refs.append(sref)

        outcome_id = new_id()

        def _apply(tx: KernelTx) -> StoredResult:
            recorded_acks = (
                record_projected_read_acks(
                    tx,
                    policy=cast(KernelPolicyPort, self._policy),
                    principal=ctx.principal,
                    effective_scope=scope,
                    expected_task_id=task_id,
                    acks=projected_acks,
                    action="record_outcome",
                    expected_delivery_id=delivery_id,
                )
                if projected_acks
                else ()
            )
            self._skills.tx_record_skill_outcome_usage(
                tx,
                outcome_id=outcome_id,
                delivery_id=delivery_id,
                task_id=task_id,
                owner_id=ctx.principal.owner_id,
                repo_id=repo_id,
                checkout_id=checkout_id,
                principal_id=ctx.principal.principal_id,
                harness_id=ctx.principal.harness_id,
                os_name=self._skills.os_name,
                outcome=outcome,
                recorded_acks=recorded_acks,
                applied_skill_refs=tuple(applied_skill_refs),
                now=now,
            )
            if also is not None:
                also(tx, FeedbackSource(
                    task_id=task_id, owner_id=ctx.principal.owner_id, repo_id=repo_id,
                    harness_id=ctx.principal.harness_id, source_id=outcome_id,
                ))
            return StoredResult(
                result_id=outcome_id,
                assignment_id=None,
                refs=(
                    ObjectRef(
                        kind="outcome_result",
                        id=outcome_id,
                        revision=1,
                        digest=digest_bytes(outcome_id.encode("utf-8")),
                    ),
                ),
            )

        return (), _apply

    def render_outcome_result(
        self, outcome_id: str, principal: Principal, *, selected_scope: Scope | None = None,
        after_success: Callable[[str, Scope], dict[str, JsonValue]] | None = None,
    ) -> dict[str, JsonValue]:
        """``after_success`` gives what to add for the task and scope of a success."""
        row = self._skills.read_outcome_result(outcome_id, owner_id=principal.owner_id)
        if row is None:
            raise BrainError(ErrorCode.NOT_FOUND, "outcome result not found")
        row_repo_id, row_checkout_id, row_principal_id, raw = row
        authorize_stored_outcome_scope(
            self._policy,
            principal,
            row_repo_id=row_repo_id,
            row_checkout_id=row_checkout_id,
            row_principal_id=row_principal_id,
            selected_scope=selected_scope,
            action="record_outcome",
            not_found_msg="outcome result not found",
        )
        answer: dict[str, JsonValue] = {"outcome_id": str(raw["outcome_id"]), "status": str(raw["status"])}
        task_id = raw.get("task_id")  # an old outcome may name no task
        if after_success is not None and raw.get("outcome") == "success" and isinstance(task_id, str):
            answer |= after_success(task_id, Scope(row_repo_id, row_checkout_id))
        return answer

    def tx_record_episode_skill_read_acks(
        self,
        tx: KernelTx,
        *,
        task_id: str,
        owner_id: str,
        repo_id: str,
        principal: Principal,
        recorded_acks: tuple[ArtifactReadAck, ...],
        now: datetime,
    ) -> None:
        if not recorded_acks:
            return
        self._skills.tx_record_episode_skill_read_acks(
            tx,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            principal_id=principal.principal_id,
            harness_id=principal.harness_id,
            os_name=self._skills.os_name,
            recorded_acks=recorded_acks,
            now=now,
        )

    def record_local_file_load_excluded(
        self,
        *,
        ref: SkillRef,
        principal: Principal,
        repo_id: str,
        local_digest: str,
    ) -> None:
        """Record an unserved host-local skill file load as explicitly excluded from MCP ``read_ack``."""
        self._skills.record_standalone_usage_event(
            delivery_id=None,
            principal_id=principal.principal_id,
            owner_id=principal.owner_id,
            repo_id=repo_id,
            harness_id=principal.harness_id,
            task_id=None,
            ref=ref,
            level="read_ack",
            local_file_excluded=True,
            detail={"local_file_excluded": True, "local_digest": local_digest},
            now=self._clock.now(),
        )

    def record_observed_behavior(
        self,
        *,
        ref: SkillRef,
        delivery_id: str | None,
        principal: Principal,
        repo_id: str,
        user_corrected: bool = False,
        detail: Mapping[str, object] = {},
    ) -> None:
        """Record SP3-5 level-5 ``observed_behavior`` signal separately from ``declared_applied``."""
        self._skills.record_standalone_usage_event(
            delivery_id=delivery_id,
            principal_id=principal.principal_id,
            owner_id=principal.owner_id,
            repo_id=repo_id,
            harness_id=principal.harness_id,
            task_id=None,
            ref=ref,
            level="observed_behavior",
            local_file_excluded=False,
            detail={**dict(detail), "user_corrected": user_corrected},
            now=self._clock.now(),
        )

    def get_skill_usage_breakdown(
        self,
        *,
        ref: SkillRef,
        variant_id: str,
        harness_id: str,
        repo_id: str,
        os_name: str | None = None,
    ) -> SkillUsageBreakdownDTO:
        snap = self._policy.snapshot()
        pids = tuple(p.principal_id for p in snap.principals.values() if p.harness_id == harness_id)
        return self._skills.query_usage_breakdown(
            ref=ref,
            variant_id=variant_id,
            harness_id=harness_id,
            os_name=os_name or self._skills.os_name,
            repo_id=repo_id,
            harness_principal_ids=pids,
        )
