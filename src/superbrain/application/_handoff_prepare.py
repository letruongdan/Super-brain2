"""Mutation preparation (submit_episode, work task, get_artifact) for ``handoff_service.HandoffKernelDomain``."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from superbrain.application import handoff_service as _m
from superbrain.application._lessons_delivery import offer_lessons, prepare_get_lesson
from superbrain.application.dispatch import PreparedEffect, submit_episode_scope
from superbrain.application.lessons import prepare_lesson
from superbrain.application.lineage import admit_source_snapshot, record_task_lineage, resolve_binding
from superbrain.application.privacy import filter_policy_for
from superbrain.application.send_attempts import (
    ProjectedReadAck,
    extract_projected_read_acks,
    record_projected_read_acks,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    Call,
    CallContext,
    FilterPolicy,
    ObjectRef,
    Scope,
    StoredResult,
    require_non_negative_int,
    require_opaque_id,
    require_positive_int,
)
from superbrain.domain.continuity.budget import utf8_byte_v1_tokens, validate_handoff_write_limits
from superbrain.domain.continuity.handoff_model import HandoffFence, parse_handoff_patch
from superbrain.domain.continuity.merge_rules import apply_handoff_patch
from superbrain.domain.continuity.rendering import render_handoff_l0
from superbrain.ports.kernel import KernelTx


def _record_episode_acks(
    self: _m.HandoffKernelDomain,
    tx: KernelTx,
    *,
    ctx: CallContext,
    scope: Scope,
    task_id: str,
    repo_id: str,
    projected_acks: tuple[ProjectedReadAck, ...],
    now: datetime,
) -> None:
    if not projected_acks:
        return
    recorded_acks = record_projected_read_acks(
        tx,
        policy=self._policy,
        principal=ctx.principal,
        effective_scope=scope,
        expected_task_id=task_id,
        acks=projected_acks,
        action="submit_episode",
    )
    if self._skills is not None and recorded_acks:
        self._skills.tx_record_episode_skill_read_acks(
            tx,
            task_id=task_id,
            owner_id=ctx.principal.owner_id,
            repo_id=repo_id,
            principal=ctx.principal,
            recorded_acks=recorded_acks,
            now=now,
        )


def _prepare_lesson(
    self: _m.HandoffKernelDomain, args: Mapping[str, JsonValue], ctx: CallContext, *,
    stored: bool, fpolicy: FilterPolicy, task_id: str, session_ref: str, now: datetime,
) -> tuple[tuple[bytes, ...], Callable[[KernelTx], tuple[ObjectRef, ...]]]:
    """Blobs to stage and the extra result refs: none unless a lesson came in and the repo lets it be stored.

    An unusable lesson is left out and the rest of the submission is kept (owner's decision, spec 8.5).
    """
    if self._lessons is None or not stored or "candidate_lesson" not in args:
        return (), lambda _tx: ()
    try:
        blobs, apply_lesson = prepare_lesson(
            self._lessons, self._privacy, args["candidate_lesson"], policy=fpolicy,
            owner_id=ctx.principal.owner_id, task_id=task_id, session_ref=session_ref, now=now,
        )
    except BrainError as exc:
        if exc.code is not ErrorCode.INVALID_INPUT:
            raise
        return (), lambda _tx: ()

    def _refs(tx: KernelTx) -> tuple[ObjectRef, ...]:
        ref = apply_lesson(tx)
        return () if ref is None else (ref,)

    return blobs, _refs


def _prepare_submit_episode(
    self: _m.HandoffKernelDomain, call: Call, ctx: CallContext, *, now: datetime
) -> PreparedEffect:
    args = call.arguments
    task_id = require_opaque_id(args.get("task_id"), label="task_id")
    raw_session_id = args.get("session_id")
    if not isinstance(raw_session_id, str) or not raw_session_id:
        raise BrainError(ErrorCode.INVALID_INPUT, "session_id required")

    hdr = self._handoffs.read_task_header_scoped(
        task_id,
        owner_id=ctx.principal.owner_id,
        selected_scope=submit_episode_scope(call, self._policy.snapshot),
    )
    scope = Scope(hdr.repo_id, hdr.checkout_id)
    if not self._policy.allows(ctx.principal, scope, action="submit_episode"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    flags = self._repo_flags(hdr.repo_id)
    fpolicy = filter_policy_for(flags)

    raw_evidence = args.get("evidence", [])
    if not isinstance(raw_evidence, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid evidence")

    evidence_items: list[tuple[str, bytes]] = []
    if flags.manual_submission:
        for item in raw_evidence:
            filtered_item = self._privacy.apply(item, fpolicy).value
            evidence_items.append((new_id(), canonical_json(filtered_item)))

    raw_acks = args.get("read_acks")
    projected_acks = (
        extract_projected_read_acks({"read_acks": raw_acks})
        if flags.manual_submission and raw_acks is not None
        else ()
    )

    has_skill_op = any(k in args for k in ("skill_draft", "skill_patch", "skill_pin"))
    if has_skill_op:
        if self._skills is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        snap = self._policy.snapshot()
        ws_ids = tuple(
            v
            for b in snap.checkouts.values()
            if b.repo_id == hdr.repo_id
            for v in (b.alias, b.repo_id, b.checkout_id)
        )
        chk_paths = tuple(b.checkout_path for b in snap.checkouts.values() if b.repo_id == hdr.repo_id)
        episode_id = new_id()
        skill_blobs, apply_skill_fn = self._skills.prepare_skill_episode(
            args=args,
            episode_id=episode_id,
            owner_id=ctx.principal.owner_id,
            repo_id=hdr.repo_id,
            checkout_id=hdr.checkout_id,
            principal=ctx.principal,
            flags=flags,
            workspace_identifiers=ws_ids,
            checkout_paths=chk_paths,
            now=now,
        )
        parent_lineage, parent_unknown = (
            self._skills.skill_lineage_for_submission(args)
            if flags.manual_submission
            else (frozenset(), False)
        )
        all_blobs = tuple(b for _, b in evidence_items) + skill_blobs
        session_ref = self._handoffs.bind_session_for_episode(
            principal_id=ctx.principal.principal_id,
            repo_id=hdr.repo_id,
            checkout_id=hdr.checkout_id,
            harness_id=ctx.principal.harness_id,
            raw_session_id=raw_session_id,
            now=now,
        )
        lesson_blobs, apply_lesson = _prepare_lesson(
            self, args, ctx, stored=flags.manual_submission, fpolicy=fpolicy, task_id=task_id,
            session_ref=session_ref, now=now,
        )
        all_blobs += lesson_blobs

        def _apply_skill(tx: KernelTx) -> StoredResult:
            _record_episode_acks(
                self,
                tx,
                ctx=ctx,
                scope=scope,
                task_id=task_id,
                repo_id=hdr.repo_id,
                projected_acks=projected_acks,
                now=now,
            )
            if parent_lineage or parent_unknown:
                record_task_lineage(tx, task_id, parent_lineage, unknown=parent_unknown)
            mut_res = self._handoffs.tx_commit_handoff_mutation(
                tx,
                task_id=task_id,
                owner_id=ctx.principal.owner_id,
                repo_id=hdr.repo_id,
                checkout_id=hdr.checkout_id,
                principal_id=ctx.principal.principal_id,
                harness_id=ctx.principal.harness_id,
                session_ref=session_ref,
                episode_id=episode_id,
                base_revision=None,
                expected_fence=None,
                takeover=False,
                takeover_acknowledge_active=False,
                has_patch=False,
                new_agent_bytes=None,
                next_task_state=None,
                evidence_items=evidence_items if flags.manual_submission else [],
                manual_submission_enabled=flags.manual_submission,
                now=now,
            )
            apply_skill_fn(tx, tuple(mut_res.evidence_ids))
            return StoredResult(
                result_id=episode_id,
                assignment_id=None,
                refs=(
                    ObjectRef(
                        kind="skill_episode_result",
                        id=episode_id,
                        revision=max(1, mut_res.revision or 1),
                        digest=digest_bytes(episode_id.encode("utf-8")),
                    ),
                    *apply_lesson(tx),
                ),
            )

        return PreparedEffect(blobs=all_blobs, apply=_apply_skill)

    raw_patch = args.get("handoff")
    raw_base_rev = args.get("base_revision")
    raw_fence = args.get("fence")
    raw_takeover = args.get("takeover")
    has_patch = raw_patch is not None
    takeover = raw_takeover is not None
    takeover_ack_active = (
        bool(raw_takeover.get("acknowledge_active", False)) if isinstance(raw_takeover, Mapping) else False
    )
    base_revision = require_non_negative_int(raw_base_rev) if raw_base_rev is not None else None
    expected_fence: HandoffFence | None = None
    if raw_fence is not None:
        if not isinstance(raw_fence, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid fence")
        expected_fence = HandoffFence(
            restore_epoch=require_non_negative_int(raw_fence.get("restore_epoch")),
            writer_generation=require_non_negative_int(raw_fence.get("writer_generation")),
        )

    agent_bytes: bytes | None = None
    next_task_state: str | None = None
    if flags.manual_submission and has_patch:
        filtered_patch_val = self._privacy.apply(raw_patch, fpolicy).value
        if not isinstance(filtered_patch_val, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid handoff patch")
        parsed_patch = parse_handoff_patch(dict(filtered_patch_val))
        prev_state = self._handoffs.load_agent_state_scoped(
            task_id=task_id,
            principal_id=ctx.principal.principal_id,
            scope=scope,
            now=now,
        )
        next_state = apply_handoff_patch(prev_state, parsed_patch)
        validate_handoff_write_limits(prev_state, next_state, filtered_patch_val)
        agent_bytes = canonical_json(next_state.to_dict())
        next_task_state = next_state.task_state

    episode_id = new_id()
    blobs_list: list[bytes] = [b for _, b in evidence_items]
    if agent_bytes is not None:
        blobs_list.append(agent_bytes)
    session_ref = self._handoffs.bind_session_for_episode(
        principal_id=ctx.principal.principal_id,
        repo_id=hdr.repo_id,
        checkout_id=hdr.checkout_id,
        harness_id=ctx.principal.harness_id,
        raw_session_id=raw_session_id,
        now=now,
    )
    lesson_blobs, apply_lesson = _prepare_lesson(
        self, args, ctx, stored=flags.manual_submission, fpolicy=fpolicy, task_id=task_id,
        session_ref=session_ref, now=now,
    )

    def _apply(tx: KernelTx) -> StoredResult:
        _record_episode_acks(
            self,
            tx,
            ctx=ctx,
            scope=scope,
            task_id=task_id,
            repo_id=hdr.repo_id,
            projected_acks=projected_acks,
            now=now,
        )
        mut_res = self._handoffs.tx_commit_handoff_mutation(
            tx,
            task_id=task_id,
            owner_id=ctx.principal.owner_id,
            repo_id=hdr.repo_id,
            checkout_id=hdr.checkout_id,
            principal_id=ctx.principal.principal_id,
            harness_id=ctx.principal.harness_id,
            session_ref=session_ref,
            episode_id=episode_id,
            base_revision=base_revision,
            expected_fence=expected_fence,
            takeover=takeover,
            takeover_acknowledge_active=takeover_ack_active,
            has_patch=has_patch,
            new_agent_bytes=agent_bytes,
            next_task_state=next_task_state,
            evidence_items=evidence_items,
            manual_submission_enabled=flags.manual_submission,
            now=now,
        )
        return StoredResult(
            result_id=episode_id,
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="episode_result",
                    id=episode_id,
                    revision=max(1, mut_res.revision or 1),
                    digest=digest_bytes(episode_id.encode("utf-8")),
                ),
                *apply_lesson(tx),
            ),
        )

    return PreparedEffect(blobs=(*blobs_list, *lesson_blobs), apply=_apply)


def _prepare_work_task(self: _m.HandoffKernelDomain, call: Call, ctx: CallContext, *, now: datetime) -> PreparedEffect:
    args = call.arguments
    if args.get("mode", "work") != "work":
        raise BrainError(ErrorCode.INVALID_INPUT, "expected prepare_task work mode")
    binding = resolve_binding(
        ctx.principal,
        _m._selector_from_args(args),
        self._policy,
        selected_scope=call.selected_scope,
    )
    resume_spec = _m._parse_resume_ref(args.get("resume_ref"))
    seen_specs = _m._parse_seen_refs(args.get("seen_handoff_refs"))
    raw_tid = args.get("task_id")
    if raw_tid is not None:
        task_id = require_opaque_id(raw_tid, label="task_id")
        existing = self._handoffs.try_read_task_header_scoped(
            task_id,
            owner_id=ctx.principal.owner_id,
            selected_scope=Scope(binding.repo_id, binding.checkout_id),
        )
        if existing is None:
            if resume_spec is not None:
                raise BrainError(ErrorCode.NOT_FOUND, "not found")
            create_task = True
        else:
            create_task = False
    else:
        if resume_spec is not None:
            raise BrainError(ErrorCode.INVALID_INPUT, "resume_ref requires task_id")
        task_id = new_id()
        create_task = True

    description = args.get("description")
    if not isinstance(description, str) or not description:
        raise BrainError(ErrorCode.INVALID_INPUT, "description required")
    flags = self._repo_flags(binding.repo_id)
    fpolicy = filter_policy_for(flags)
    filtered_payload = self._privacy.apply({"description": description}, fpolicy).value
    raw_filtered_desc = filtered_payload.get("description") if isinstance(filtered_payload, Mapping) else None
    filtered_desc: str = raw_filtered_desc if isinstance(raw_filtered_desc, str) else ""
    goal_bytes: bytes | None = filtered_desc.encode("utf-8") if create_task and flags.manual_submission else None
    raw_snap_id = args.get("source_snapshot_id")
    source_snapshot_id = (
        require_opaque_id(raw_snap_id, label="source_snapshot_id") if raw_snap_id is not None else None
    )
    if source_snapshot_id is not None:
        snapshot_status = "available"
        base_codes: list[str] = list(_m._UNAVAILABLE_SECTION_CODES)
    else:
        snapshot_status = "unavailable"
        base_codes = [_m._SNAPSHOT_UNAVAILABLE_CODE, *_m._UNAVAILABLE_SECTION_CODES]
    raw_budget = args.get("context_budget_tokens", _m._DEFAULT_BUDGET_TOKENS)
    budget_tokens = raw_budget if type(raw_budget) is int and raw_budget >= 1 else _m._DEFAULT_BUDGET_TOKENS
    continuity_tokens = 0
    omit_continuity = False
    if (
        not create_task
        and existing is not None
        and existing.handoff_live.revision_epoch is not None
        and existing.handoff_live.revision is not None
    ):
        cont_entry = self._handoffs.render_delivery_handoff_l0(
            task_id=task_id,
            owner_id=ctx.principal.owner_id,
            repo_id=binding.repo_id,
            checkout_id=binding.checkout_id,
            revision_epoch=existing.handoff_live.revision_epoch,
            revision=existing.handoff_live.revision,
            served_digest=None,
            now=now,
            render_l0=render_handoff_l0,
        )
        cont_item: dict[str, JsonValue] = (
            {
                "kind": "handoff",
                "id": cont_entry.artifact_id,
                "status": "redacted",
                "reason": cont_entry.reason or "redacted",
            }
            if cont_entry.status == "redacted"
            else {
                "kind": "handoff",
                "id": cont_entry.artifact_id,
                "revision_epoch": cont_entry.revision_epoch,
                "revision": cont_entry.revision,
                "digest": cont_entry.digest,
                "summary": cont_entry.summary,
                "status": "ok",
            }
        )
        measured_cont = utf8_byte_v1_tokens(len(canonical_json(cont_item)))
        if measured_cont > budget_tokens:
            omit_continuity = True
            continuity_tokens = 0
        else:
            continuity_tokens = measured_cont
    skill_budget_tokens = max(0, budget_tokens - continuity_tokens)
    skill_nom = None
    if self._skills is not None:
        base_codes = [c for c in base_codes if c != "skills_unavailable"]
        skill_nom = self._skills.nominate_for_work_task(
            owner_id=ctx.principal.owner_id,
            repo_id=binding.repo_id,
            harness_id=ctx.principal.harness_id,
            description=filtered_desc,
            context_budget_tokens=skill_budget_tokens,
        )
        if skill_nom.pin_lost and "skill_pin_lost" not in base_codes:
            base_codes.append("skill_pin_lost")
        if skill_nom.dr_blocked and "skill_revocation_history_unknown" not in base_codes:
            base_codes.append("skill_revocation_history_unknown")
        skill_budget_tokens -= utf8_byte_v1_tokens(sum(len(canonical_json(item)) for item in skill_nom.wire_items))
    if self._lessons is not None:
        base_codes = [c for c in base_codes if c != "lessons_unavailable"]
    degraded_codes = tuple(base_codes)
    delivery_id = new_id()
    blobs = (goal_bytes,) if goal_bytes is not None else ()

    def _apply(tx: KernelTx) -> StoredResult:
        if source_snapshot_id is not None:
            admit_source_snapshot(tx, binding, source_snapshot_id)
        work_res = self._handoffs.tx_record_work_delivery(
            tx,
            delivery_id=delivery_id,
            task_id=task_id,
            owner_id=ctx.principal.owner_id,
            repo_id=binding.repo_id,
            checkout_id=binding.checkout_id,
            principal_id=ctx.principal.principal_id,
            session_ref=None,
            description_bytes=goal_bytes,
            create_task=create_task,
            task_id_provided=raw_tid is not None,
            source_snapshot_id=source_snapshot_id,
            snapshot_status=snapshot_status,
            assignment_id=None,
            resume_ref=resume_spec,
            seen_handoff_refs=seen_specs,
            exposure_evidence="none",
            degraded_codes=degraded_codes,
            now=now,
            omit_continuity=omit_continuity,
            context_budget_tokens=budget_tokens,
        )
        if self._skills is not None and skill_nom is not None:
            self._skills.tx_record_work_delivery(
                tx,
                delivery_id=delivery_id,
                task_id=task_id,
                owner_id=ctx.principal.owner_id,
                repo_id=binding.repo_id,
                checkout_id=binding.checkout_id,
                principal=ctx.principal,
                query_text=(filtered_desc if flags.manual_submission else ""),
                selected_revisions=skill_nom.selected_revisions,
                now=now,
            )
        if self._lessons is not None:
            offer_lessons(
                self._lessons, tx, delivery_id=delivery_id, task_id=task_id, principal=ctx.principal,
                repo_id=binding.repo_id, checkout_id=binding.checkout_id, query=filtered_desc,
                budget_tokens=max(0, skill_budget_tokens), now=now,
            )
        return StoredResult(
            result_id=delivery_id,
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="delivery_result",
                    id=delivery_id,
                    revision=max(1, work_res.handoff_live.revision or 1),
                    digest=work_res.goal_digest,
                ),
            ),
        )

    return PreparedEffect(blobs=blobs, apply=_apply)


def _prepare_get_artifact(
    self: _m.HandoffKernelDomain, call: Call, ctx: CallContext, *, now: datetime
) -> PreparedEffect:
    args = call.arguments
    if "skill_ref" in args or "delivery_id" in args or args.get("kind") == "skill":
        if self._skills is None:
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
        blobs, apply_fn = self._skills.prepare_get_artifact(
            handoffs=self._handoffs,
            args=dict(args),
            ctx=ctx,
            selected_scope=call.selected_scope,
            result_id=new_id(),
            now=now,
        )
        return PreparedEffect(blobs=blobs, apply=apply_fn)
    workspace_id = require_opaque_id(args.get("workspace_id"), label="workspace_id")
    task_id = require_opaque_id(args.get("task_id"), label="task_id")
    artifact_id = require_opaque_id(args.get("artifact_id"), label="artifact_id")
    revision = require_positive_int(args.get("revision"))
    raw_level = args.get("level")
    if raw_level not in {"L0", "L1", "L2"}:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid artifact level")
    level = str(raw_level)
    raw_epoch = args.get("revision_epoch")
    req_epoch = require_non_negative_int(raw_epoch) if raw_epoch is not None else None

    sel_chk = call.selected_scope.checkout_id if call.selected_scope is not None else None
    hdr = self._handoffs.read_task_header_scoped(
        task_id,
        owner_id=ctx.principal.owner_id,
        selected_scope=Scope(workspace_id, sel_chk),
    )
    scope = Scope(hdr.repo_id, hdr.checkout_id)
    if not self._policy.allows(ctx.principal, scope, action="get_artifact"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if args.get("kind") == "lesson":
        return prepare_get_lesson(
            self._lessons, task_id=task_id, lesson_id=artifact_id, revision=revision, revision_epoch=req_epoch,
            level=level, principal=ctx.principal, scope=scope, now=now,
        )
    if hdr.artifact_id != artifact_id:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    resolved_epoch = self._handoffs.resolve_artifact_revision_epoch(
        task_id=task_id,
        artifact_id=artifact_id,
        revision=revision,
        revision_epoch=req_epoch,
        principal_id=ctx.principal.principal_id,
        scope=scope,
    )
    result_id = new_id()

    def _apply(tx: KernelTx) -> StoredResult:
        self._handoffs.tx_record_artifact_get(
            tx,
            result_id=result_id,
            task_id=task_id,
            artifact_id=artifact_id,
            revision_epoch=resolved_epoch,
            revision=revision,
            level=level,
            owner_id=ctx.principal.owner_id,
            repo_id=hdr.repo_id,
            checkout_id=hdr.checkout_id,
            principal_id=ctx.principal.principal_id,
            now=now,
        )
        return StoredResult(
            result_id=result_id,
            assignment_id=None,
            refs=(
                ObjectRef(
                    kind="artifact_result",
                    id=result_id,
                    revision=revision,
                    digest=hdr.agent_ref or hdr.goal_ref or digest_bytes(result_id.encode("utf-8")),
                ),
            ),
        )

    return PreparedEffect(blobs=(), apply=_apply)
