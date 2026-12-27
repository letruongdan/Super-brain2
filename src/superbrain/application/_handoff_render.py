"""Stored-result rendering (artifact, delivery, episode) for ``handoff_service.HandoffKernelDomain``."""

from __future__ import annotations

from superbrain.application import handoff_service as _m
from superbrain.application._handoff_continue import (
    AFTER_RESUME,
    HANDOFF_NOT_STORED,
    LOST_HANDOFF,
    NEW_WORK_BESIDE_OPEN,
    NO_SUCH_TASK,
    NO_SUCH_TASK_CODE,
    NOT_THE_LATEST_TEXT,
    l1_resources,
    next_write,
    open_handoff_items,
    read_call,
    write_guidance,
)
from superbrain.application._lessons_delivery import render_offered
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    Principal,
    Scope,
)
from superbrain.domain.continuity.budget import utf8_byte_v1_tokens
from superbrain.domain.continuity.handoff_model import HandoffFence
from superbrain.domain.continuity.rendering import (
    render_handoff_l0,
    render_handoff_l2,
    select_discover_items,
)
from superbrain.ports.handoff import (
    DeliveryOutcomeRecord,
    DiscoverEntry,
    HandoffHeaderState,
)


def _render_artifact(
    self: _m.HandoffKernelDomain,
    result_id: str,
    principal: Principal,
    *,
    selected_scope: Scope | None,
) -> dict[str, JsonValue]:
    rec = self._handoffs.read_artifact_get(
        result_id,
        owner_id=principal.owner_id,
        principal_id=principal.principal_id,
        selected_scope=selected_scope,
    )
    scope = Scope(rec.repo_id, rec.checkout_id)
    if not self._policy.allows(principal, scope, action="get_artifact"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    bundle = self._handoffs.read_handoff_content_bundle(
        artifact_id=rec.artifact_id,
        revision_epoch=rec.revision_epoch,
        revision=rec.revision,
        task_id=rec.task_id,
        principal_id=principal.principal_id,
        scope=scope,
        now=self._clock.now(),
        include_history=(rec.level == "L2"),
    )
    if bundle.goal_status != "ok" or bundle.agent_status != "ok":
        reason = bundle.goal_status if bundle.goal_status != "ok" else bundle.agent_status
        return {
            "artifact_id": rec.artifact_id,
            "revision_epoch": rec.revision_epoch,
            "revision": rec.revision,
            "level": rec.level,
            "status": "redacted",
            "reason": reason,
            "resources": [],
        }
    resources: list[dict[str, JsonValue]]
    if rec.level == "L0":
        l0 = render_handoff_l0(
            task_goal=bundle.task_goal or "",
            state=bundle.agent_state,
            handoff_revision=bundle.header.handoff_revision,
            session_state=bundle.session_state,
            agent_updated_at=bundle.header.agent_updated_at,
            observed_through=bundle.header.observed_through,
            other_active_warning=bundle.other_active_warning,
        )
        resources = [
            {
                "name": "handoff_l0",
                "digest": digest_bytes(l0.encode("utf-8")),
                "encoding": "utf-8",
                "content": l0,
            }
        ]
    else:
        main_text = l1_resources(bundle)
        if rec.level == "L1":
            resources = main_text
        else:
            hist_headers = bundle.revision_history or (bundle.header,)
            rev_hist: list[dict[str, JsonValue]] = [
                {
                    "artifact_id": h.artifact_id,
                    "revision_epoch": h.revision_epoch,
                    "revision": h.revision,
                    "handoff_revision": h.handoff_revision,
                    "task_state": h.task_state,
                    "task_state_source": h.task_state_source,
                    "fence": h.fence.to_dict(),
                    "agent_ref": h.agent_ref,
                    "observed_ref": h.observed_ref,
                    "agent_updated_at": h.agent_updated_at,
                    "observed_through": h.observed_through,
                    "events_since_agent": h.events_since_agent,
                }
                for h in hist_headers
            ]
            resources = render_handoff_l2(
                l1_resources=main_text,
                full_task_goal=bundle.task_goal or "",
                state=bundle.agent_state,
                revision_history=rev_hist,
                conversation_excerpts=bundle.conversation_sources,
            )
    # whoever writes over the latest words has been given them; a newer revision may only add what hooks saw
    after: dict[str, JsonValue] = {"next_step": NOT_THE_LATEST_TEXT}
    if rec.level != "L0" and bundle.header.agent_ref == bundle.live.agent_ref:
        after = write_guidance(self._handoffs, bundle.live, now=self._clock.now())
    return {
        "artifact_id": rec.artifact_id,
        "revision_epoch": rec.revision_epoch,
        "revision": rec.revision,
        "level": rec.level,
        "status": "ok",
        "resources": list(resources),
        "handoff_live": bundle.live.handoff_live.to_dict(),
        **after,
    }


def _render_delivery(
    self: _m.HandoffKernelDomain,
    delivery_id: str,
    principal: Principal,
    *,
    selected_scope: Scope | None,
) -> dict[str, JsonValue]:
    rec = self._handoffs.read_delivery_outcome(
        delivery_id,
        owner_id=principal.owner_id,
        principal_id=principal.principal_id,
        selected_scope=selected_scope,
    )
    scope = Scope(rec.repo_id, rec.checkout_id)
    if not self._policy.allows(principal, scope, action="prepare_task"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    hdr = self._handoffs.resolve_task_scope(rec.task_id, principal_id=principal.principal_id, scope=scope)
    entries: tuple[DiscoverEntry, ...] = ()
    if rec.handoff_served_rev is not None and rec.handoff_served_epoch is not None:
        entries = (
            self._handoffs.render_delivery_handoff_l0(
                task_id=rec.task_id,
                owner_id=rec.owner_id,
                repo_id=rec.repo_id,
                checkout_id=rec.checkout_id,
                revision_epoch=rec.handoff_served_epoch,
                revision=rec.handoff_served_rev,
                served_digest=rec.handoff_served_digest,
                now=self._clock.now(),
                render_l0=render_handoff_l0,
            ),
        )
    continuity_items: list[JsonValue] = []
    for entry in entries:
        if entry.status == "redacted":
            continuity_items.append(
                {
                    "kind": "handoff",
                    "id": entry.artifact_id,
                    "status": "redacted",
                    "reason": entry.reason or "redacted",
                }
            )
        else:
            continuity_items.append(
                {
                    "kind": "handoff",
                    "id": entry.artifact_id,
                    "revision_epoch": entry.revision_epoch,
                    "revision": entry.revision,
                    "digest": entry.digest,
                    "summary": entry.summary,
                    "status": "ok",
                }
            )
    degraded_codes: list[JsonValue] = list(rec.degraded_codes)
    if self._skills is None:
        skill_items: list[JsonValue] = []
    elif self._skills.is_dr_locked():
        skill_items = []
        if "skill_revocation_history_unknown" not in degraded_codes:
            degraded_codes.append("skill_revocation_history_unknown")
    else:
        skill_items = self._skills.read_delivered_l0_items(delivery_id, owner_id=principal.owner_id)
        extra_fn = getattr(self._skills, "delivery_degraded_codes", None)
        if callable(extra_fn):
            for code in extra_fn(delivery_id, owner_id=principal.owner_id, repo_id=rec.repo_id):
                if code not in degraded_codes:
                    degraded_codes.append(code)
    lesson_items = [] if self._lessons is None else render_offered(self._lessons, delivery_id)
    effective_budget = (
        rec.context_budget_tokens if rec.context_budget_tokens is not None else _m._DEFAULT_BUDGET_TOKENS
    )
    if continuity_items:
        skill_bytes = sum(len(canonical_json(item)) for item in skill_items)
        cont_bytes = sum(len(canonical_json(item)) for item in continuity_items)
        if (
            utf8_byte_v1_tokens(cont_bytes) > effective_budget
            or utf8_byte_v1_tokens(cont_bytes + skill_bytes) > effective_budget
        ):
            continuity_items = []
            if _m._CONTINUITY_TRUNCATED_CODE not in degraded_codes:
                degraded_codes.append(_m._CONTINUITY_TRUNCATED_CODE)
    chain = _work_chain(
        self, rec, hdr, principal, effective_budget,
        spent_bytes=sum(len(canonical_json(item)) for item in (*skill_items, *lesson_items)),
        degraded_codes=degraded_codes,
    )
    review_seam: dict[str, JsonValue] | None = None
    if self._skill_review is not None:
        review_codes, review_seam = self._skill_review.query_prepare_task_seam(
            owner_id=principal.owner_id,
            repo_id=rec.repo_id,
            checkout_id=rec.checkout_id,
            task_id=rec.task_id,
            now=self._clock.now(),
            principal=principal,
        )
        for code in review_codes:
            if code not in degraded_codes:
                degraded_codes.append(code)
    result: dict[str, JsonValue] = {
        "workspace_id": rec.repo_id,
        "checkout_id": rec.checkout_id,
        "source_snapshot_id": rec.source_snapshot_id,
        "snapshot_status": rec.snapshot_status,
        "degraded_codes": degraded_codes,
        "task_id": rec.task_id,
        "delivery_id": rec.delivery_id,
        "assignment_id": rec.assignment_id,
        "handoff_live": hdr.handoff_live.to_dict(),
        "skills": skill_items,
        "lessons": lesson_items,
        "continuity": continuity_items,
        "context": [],
        "finishing_gates": [],
        **chain,
    }
    if review_seam is not None:
        result["skill_review"] = review_seam
    return result


def _work_chain(
    self: _m.HandoffKernelDomain,
    rec: DeliveryOutcomeRecord,
    hdr: HandoffHeaderState,
    principal: Principal,
    budget_tokens: int,
    *,
    spent_bytes: int,
    degraded_codes: list[JsonValue],
) -> dict[str, JsonValue]:
    """What the caller does next: read the handoff of this task, or choose one of those it did not name."""
    now = self._clock.now()
    if hdr.handoff_live.revision is not None and self._handoffs.render_delivery_handoff_l0(
        task_id=rec.task_id, owner_id=rec.owner_id, repo_id=rec.repo_id, checkout_id=rec.checkout_id,
        revision_epoch=hdr.revision_epoch, revision=hdr.revision, served_digest=None, now=now,
        render_l0=render_handoff_l0,
    ).status == "ok":
        return {"handoff": {"read_call": read_call(hdr)}, "next_step": AFTER_RESUME}
    chain: dict[str, JsonValue] = write_guidance(self._handoffs, hdr, now=now)
    if NO_SUCH_TASK_CODE in rec.degraded_codes:
        chain["next_step"] = NO_SUCH_TASK
    elif _m._OPEN_HANDOFFS_PRESENT_CODE in rec.degraded_codes:
        found = self._handoffs.list_discover(
            principal_id=principal.principal_id, owner_id=rec.owner_id, repo_id=rec.repo_id,
            checkout_id=rec.checkout_id, now=now, render_l0=render_handoff_l0,
        )
        items, truncated = select_discover_items(
            open_handoff_items([entry for entry in found if entry.task_id != rec.task_id]),
            budget_tokens=max(0, budget_tokens - utf8_byte_v1_tokens(spent_bytes)),
        )
        if truncated and _m._CONTINUITY_TRUNCATED_CODE not in degraded_codes:
            degraded_codes.append(_m._CONTINUITY_TRUNCATED_CODE)
        if items:
            chain["open_handoffs"] = list(items)
            chain["next_step"] = NEW_WORK_BESIDE_OPEN
    return chain


def _render_episode(
    self: _m.HandoffKernelDomain,
    episode_id: str,
    principal: Principal,
    *,
    selected_scope: Scope | None,
) -> dict[str, JsonValue]:
    ep = self._handoffs.read_episode_outcome(
        episode_id,
        owner_id=principal.owner_id,
        principal_id=principal.principal_id,
        selected_scope=selected_scope,
    )
    scope = Scope(ep.repo_id, ep.checkout_id)
    if not self._policy.allows(principal, scope, action="submit_episode"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if not ep.has_handoff_op:
        return {
            "episode_id": ep.episode_id,
            "evidence_ids": list(ep.evidence_ids),
        }
    is_holder, live_fence = self._handoffs.read_live_holder_status(
        ep.task_id,
        principal_id=principal.principal_id,
        session_ref=ep.session_ref,
        scope=scope,
    )
    if ep.committed_restore_epoch is not None and ep.committed_writer_generation is not None:
        ep_fence = HandoffFence(
            restore_epoch=ep.committed_restore_epoch,
            writer_generation=ep.committed_writer_generation,
        )
        writer_is_live_holder = is_holder and ep.principal_id == principal.principal_id and ep_fence == live_fence
    else:
        ep_fence = live_fence
        writer_is_live_holder = False
    status = ep.handoff_status or "not_stored_policy"
    after: dict[str, JsonValue]
    if status == "not_stored_policy":
        after = {"next_step": HANDOFF_NOT_STORED}
    elif writer_is_live_holder:
        live = self._handoffs.resolve_task_scope(ep.task_id, principal_id=principal.principal_id, scope=scope)
        after = {"continue_with": next_write(live, caller_holds=True)}
    else:
        after = {"next_step": LOST_HANDOFF}
    return {
        "episode_id": ep.episode_id,
        "evidence_ids": list(ep.evidence_ids),
        "handoff_revision": ep.committed_handoff_revision,
        "handoff_status": status,
        "fence": ep_fence.to_dict(),
        "writer_status": "holder" if writer_is_live_holder else "not_holder",
        **after,
    }
