"""SP3-4 skill delivery, search_knowledge, and get_artifact application orchestration."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactSendSpec,
    CallContext,
    ObjectRef,
    Principal,
    ResourceDigest,
    Scope,
    SkillRef,
    SkillScope,
    SkillStatus,
    StoredResult,
    require_opaque_id,
)
from superbrain.domain.selection.local import SkillCandidate, harness_capabilities_for, select_local
from superbrain.domain.skills.eligibility import (
    effective_pin_matches,
    is_explicit_read_allowed,
    is_readable_in_scope,
    is_served_by_selection,
)
from superbrain.ports._skill_ports import (
    SkillCandidateRevisionView,
    SkillPolicyPort,
    SkillRevisionView,
    SkillStorePort,
)
from superbrain.ports.clock import Clock
from superbrain.ports.handoff import HandoffStorePort
from superbrain.ports.kernel import KernelTx


@dataclass(frozen=True)
class SkillNominationResult:
    selected_revisions: tuple[SkillRevisionView, ...]
    wire_items: tuple[dict[str, JsonValue], ...]
    pin_lost: bool
    dr_blocked: bool


def _encode_artifact_resource(name: str, raw: bytes) -> dict[str, JsonValue]:
    dig = digest_bytes(raw)
    try:
        text = raw.decode("utf-8", errors="strict")
        return {"name": name, "digest": dig, "encoding": "utf-8", "content": text}
    except UnicodeDecodeError:
        b64 = base64.b64encode(raw).decode("ascii")
        return {"name": name, "digest": dig, "encoding": "base64", "content": b64}


def _to_candidate(row: SkillCandidateRevisionView, policy: SkillPolicyPort) -> SkillCandidate:
    revoked = policy.is_skill_revoked(
        skill_id=row.ref.skill_id,
        revision_epoch=row.ref.revision_epoch,
        revision=row.ref.revision,
        digest=row.ref.digest,
    )
    quarantined = policy.is_quarantined(row.ref.digest) or any(
        policy.is_quarantined(r.digest) for r in row.resources
    )
    return SkillCandidate(
        ref=row.ref,
        family_id=row.family_id,
        variant_id=row.variant_key,
        is_head=row.is_head,
        is_owner_default=row.is_owner_default,
        scope=row.scope,
        repo_id=None if row.scope is SkillScope.OWNER else row.repo_key,
        owner_id=row.owner_id,
        status=row.status,
        quarantined=quarantined,
        revoked=revoked,
        source=row.source,
        promoted=False,
        required_capabilities=row.capabilities,
        title=row.title,
        summary=row.l0_summary,
        tags=row.tags,
        recency_rank=row.recency_rank,
    )


def revision_to_l0_wire(rev: SkillRevisionView) -> dict[str, JsonValue]:
    return {
        "kind": "skill",
        "id": rev.ref.skill_id,
        "revision_epoch": rev.ref.revision_epoch,
        "revision": rev.ref.revision,
        "digest": rev.ref.digest,
        "scope": rev.scope.value,
        "source": rev.source.value,
        "promoted": False,
        "family_id": rev.family_id,
        "variant_id": rev.variant_key,
        "summary": rev.l0_summary,
        "status": "ok",
    }


def _has_active_project_fork(
    skills: SkillStorePort, policy: SkillPolicyPort, *, owner_id: str, repo_id: str, family_id: str
) -> bool:
    for row in skills.list_active_candidates_in_scope(owner_id=owner_id, repo_id=repo_id):
        if row.scope is SkillScope.PROJECT and row.family_id == family_id and row.is_head:
            cand = _to_candidate(row, policy)
            if not cand.revoked and not cand.quarantined and is_served_by_selection(cand.status):
                return True
    return False


def _redacted_get_artifact(
    *, ref: SkillRef, level: str, read_mode: str, delivery_id: str | None, reason: str
) -> dict[str, JsonValue]:
    out: dict[str, JsonValue] = {
        "artifact_id": ref.skill_id,
        "revision_epoch": ref.revision_epoch,
        "revision": ref.revision,
        "level": level,
        "status": "redacted",
        "reason": reason,
        "resources": [],
        "skill_ref": ref.to_dict(),
        "read_mode": read_mode,
    }
    if delivery_id is not None:
        out["delivery_id"] = delivery_id
    return out


def _no_longer_eligible_get_artifact(*, delivery_id: str, ref: SkillRef, reason: str) -> dict[str, JsonValue]:
    return {"status": "no_longer_eligible", "delivery_id": delivery_id, "skill_ref": ref.to_dict(), "reason": reason}


def nominate_skills_for_work_task(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    owner_id: str,
    repo_id: str,
    harness_id: str = "claude-code",
    description: str,
    context_budget_tokens: int,
) -> SkillNominationResult:
    """Select eligible L0 skill nominations offline (0 CAS reads, respects DR lock & pins)."""
    pin_lost = skills.has_unresolved_pin_loss(repo_id=repo_id)
    epoch = skills.current_restore_epoch()
    if policy.is_skill_serving_blocked_by_dr_lock(epoch):
        return SkillNominationResult(selected_revisions=(), wire_items=(), pin_lost=pin_lost, dr_blocked=True)

    rows = skills.list_active_candidates_in_scope(owner_id=owner_id, repo_id=repo_id)
    if not rows:
        return SkillNominationResult(selected_revisions=(), wire_items=(), pin_lost=pin_lost, dr_blocked=False)

    pins = skills.list_pins_for_repo(repo_id=repo_id)
    by_ref = {r.ref: r for r in rows}
    candidates = [_to_candidate(r, policy) for r in rows]
    sel = select_local(
        skills=candidates,
        owner_id=owner_id,
        repo_id=repo_id,
        query=description,
        harness_capabilities=harness_capabilities_for(harness_id),
        pins=pins,
        context_budget_tokens=context_budget_tokens,
        require_positive_score=True,
    )
    chosen_revs: list[SkillRevisionView] = []
    wire_items: list[dict[str, JsonValue]] = []
    for item in sel.skills:
        rev_row = by_ref.get(item.ref)
        if rev_row is not None:
            chosen_revs.append(rev_row)
            wire_items.append(item.to_l0_wire_dict())
    return SkillNominationResult(
        selected_revisions=tuple(chosen_revs),
        wire_items=tuple(wire_items),
        pin_lost=pin_lost,
        dr_blocked=False,
    )


def search_skills_readonly(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    owner_id: str,
    repo_id: str,
    harness_id: str = "claude-code",
    query: str,
    limit: int,
) -> dict[str, JsonValue]:
    """Readonly ``search_knowledge`` handler for skills (0 CAS reads)."""
    epoch = skills.current_restore_epoch()
    if policy.is_skill_serving_blocked_by_dr_lock(epoch):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill serving blocked by DR lock")

    rows = skills.list_active_candidates_in_scope(owner_id=owner_id, repo_id=repo_id)
    if not rows:
        return {"items": []}

    pins = skills.list_pins_for_repo(repo_id=repo_id)
    candidates = [_to_candidate(r, policy) for r in rows]
    sel = select_local(
        skills=candidates,
        owner_id=owner_id,
        repo_id=repo_id,
        query=query,
        harness_capabilities=harness_capabilities_for(harness_id),
        pins=pins,
        max_skills=limit,
        require_positive_score=True,
    )
    items: list[JsonValue] = [
        {
            "artifact_id": s.ref.skill_id,
            "kind": "skill",
            "revision_epoch": s.ref.revision_epoch,
            "revision": s.ref.revision,
            "digest": s.ref.digest,
            "scope": s.scope.value,
            "source": s.source.value,
            "promoted": s.promoted,
            "family_id": s.family_id,
            "variant_id": s.variant_id,
            "summary": s.summary,
        }
        for s in sel.skills
    ]
    return {"items": items}


def prepare_skill_get_artifact(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    handoffs: HandoffStorePort,
    args: dict[str, JsonValue],
    ctx: CallContext,
    selected_scope: Scope | None,
    result_id: str,
    now: datetime,
) -> tuple[SkillRevisionView, str, str | None, str, str | None, ObjectRef]:
    """Validate skill ``get_artifact`` (delivery or explicit) BEFORE any CAS read."""
    workspace_id = require_opaque_id(args.get("workspace_id"), label="workspace_id")
    task_id = require_opaque_id(args.get("task_id"), label="task_id")
    level = str(args.get("level"))
    raw_ref = args.get("skill_ref")
    if not isinstance(raw_ref, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_ref")
    ref = SkillRef.from_dict(raw_ref)

    sel_chk = selected_scope.checkout_id if selected_scope is not None else None
    hdr = handoffs.read_task_header_scoped(
        task_id,
        owner_id=ctx.principal.owner_id,
        selected_scope=Scope(workspace_id, sel_chk),
    )
    scope = Scope(hdr.repo_id, hdr.checkout_id)
    if not policy.allows(ctx.principal, scope, action="get_artifact"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill serving blocked by DR lock")

    delivery_id: str | None = None
    read_mode = "explicit"
    if "delivery_id" in args and args["delivery_id"] is not None:
        delivery_id = require_opaque_id(args["delivery_id"], label="delivery_id")
        read_mode = "delivery"
        deliv = skills.read_skill_delivery_item(delivery_id=delivery_id, ref=ref)
        if (
            deliv is None
            or deliv.task_id != task_id
            or deliv.owner_id != ctx.principal.owner_id
            or deliv.repo_id != hdr.repo_id
            or deliv.checkout_id != hdr.checkout_id
            or deliv.principal_id != ctx.principal.principal_id
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")

    rev = skills.read_revision_by_ref(ref)
    if rev is None or not is_readable_in_scope(
        skill_scope=rev.scope,
        skill_owner_id=rev.owner_id,
        skill_repo_id=rev.repo_key,
        caller_owner_id=ctx.principal.owner_id,
        caller_repo_id=hdr.repo_id,
    ):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    if rev.status in {SkillStatus.PENDING_APPROVAL, SkillStatus.REJECTED}:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    status = "ok"
    reason: str | None = None
    if rev.status is SkillStatus.REVOKED or policy.is_skill_revoked(
        skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
    ):
        status, reason = "redacted", "revoked"
    elif (
        rev.status is SkillStatus.QUARANTINED
        or policy.is_quarantined(ref.digest)
        or any(policy.is_quarantined(r.digest) for r in rev.resources)
    ):
        status, reason = "redacted", "quarantined"
    elif read_mode == "delivery":
        pin = skills.get_pin(repo_id=hdr.repo_id, family_id=rev.family_id)
        if pin is not None and not effective_pin_matches(pinned_ref=pin.ref, candidate_ref=ref):
            status, reason = "no_longer_eligible", "pin_changed"
        elif not is_served_by_selection(rev.status):
            status, reason = "no_longer_eligible", "not_eligible"
        elif rev.scope is SkillScope.OWNER and pin is None and _has_active_project_fork(
            skills, policy, owner_id=ctx.principal.owner_id, repo_id=hdr.repo_id, family_id=rev.family_id
        ):
            status, reason = "no_longer_eligible", "not_eligible"
    elif not is_explicit_read_allowed(rev.status):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    obj_ref = ObjectRef(kind="skill_artifact_result", id=result_id, revision=ref.revision, digest=ref.digest)
    _ = (level, now)
    return rev, read_mode, delivery_id, status, reason, obj_ref


def render_skill_get_artifact(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    clock: Clock,
    result_id: str,
    principal: Principal,
    selected_scope: Scope | None,
) -> dict[str, JsonValue]:
    rec = skills.read_skill_get_result(result_id, owner_id=principal.owner_id)
    if rec is None or rec.principal_id != principal.principal_id:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if selected_scope is not None:
        if rec.repo_id != selected_scope.repo_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if selected_scope.checkout_id is not None and rec.checkout_id != selected_scope.checkout_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if not policy.allows(principal, Scope(rec.repo_id, rec.checkout_id), action="get_artifact"):
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    rev = skills.read_revision_by_ref(rec.ref)
    if rev is None or rev.status in {SkillStatus.PENDING_APPROVAL, SkillStatus.REJECTED}:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill serving blocked by DR lock")
    if rev.status is SkillStatus.REVOKED or policy.is_skill_revoked(
        skill_id=rec.ref.skill_id, revision_epoch=rec.ref.revision_epoch,
        revision=rec.ref.revision, digest=rec.ref.digest,
    ):
        return _redacted_get_artifact(
            ref=rec.ref, level=rec.level, read_mode=rec.read_mode, delivery_id=rec.delivery_id, reason="revoked"
        )
    if (
        rev.status is SkillStatus.QUARANTINED
        or policy.is_quarantined(rec.ref.digest)
        or any(policy.is_quarantined(r.digest) for r in rev.resources)
    ):
        return _redacted_get_artifact(
            ref=rec.ref, level=rec.level, read_mode=rec.read_mode, delivery_id=rec.delivery_id, reason="quarantined"
        )
    if rec.read_mode == "delivery":
        assert rec.delivery_id is not None
        pin = skills.get_pin(repo_id=rec.repo_id, family_id=rev.family_id)
        if pin is not None and not effective_pin_matches(pinned_ref=pin.ref, candidate_ref=rec.ref):
            return _no_longer_eligible_get_artifact(delivery_id=rec.delivery_id, ref=rec.ref, reason="pin_changed")
        if rec.status == "no_longer_eligible":
            return _no_longer_eligible_get_artifact(
                delivery_id=rec.delivery_id, ref=rec.ref, reason=rec.reason or "not_eligible"
            )
        if not is_served_by_selection(rev.status) or (
            rev.scope is SkillScope.OWNER and pin is None and _has_active_project_fork(
                skills, policy, owner_id=principal.owner_id, repo_id=rec.repo_id, family_id=rev.family_id
            )
        ):
            return _no_longer_eligible_get_artifact(delivery_id=rec.delivery_id, ref=rec.ref, reason="not_eligible")

    if rec.level == "L0":
        resources: list[JsonValue] = [_encode_artifact_resource("skill_l0", rev.l0_summary.encode("utf-8"))]
    elif rec.level == "L1":
        skill_md_bytes, _ = skills.read_revision_content(rec.ref, now=clock.now(), include_resources=False)
        resources = [_encode_artifact_resource("SKILL.md", skill_md_bytes)]
    else:
        skill_md_bytes, res_bytes = skills.read_revision_content(rec.ref, now=clock.now(), include_resources=True)
        resources = [_encode_artifact_resource("SKILL.md", skill_md_bytes)]
        for relpath in sorted(res_bytes):
            resources.append(_encode_artifact_resource(relpath, res_bytes[relpath]))

    out: dict[str, JsonValue] = {
        "artifact_id": rec.ref.skill_id,
        "revision_epoch": rec.ref.revision_epoch,
        "revision": rec.ref.revision,
        "level": rec.level,
        "status": "ok",
        "resources": resources,
        "skill_ref": rec.ref.to_dict(),
        "read_mode": rec.read_mode,
    }
    if rec.delivery_id is not None:
        out["delivery_id"] = rec.delivery_id
    return out


def describe_skill_artifact_send(
    *,
    skills: SkillStorePort,
    result: StoredResult,
    rendered: dict[str, JsonValue] | object,
    principal: Principal,
) -> ArtifactSendSpec | None:
    if not isinstance(rendered, dict) or rendered.get("status") != "ok":
        return None
    rec = skills.read_skill_get_result(result.result_id, owner_id=principal.owner_id)
    if rec is None:
        return None
    raw_resources = rendered.get("resources")
    if not isinstance(raw_resources, list) or not raw_resources:
        return None
    digests: list[ResourceDigest] = []
    for item in raw_resources:
        if isinstance(item, dict):
            rname = item.get("name")
            rdig = item.get("digest")
            if isinstance(rname, str) and isinstance(rdig, str):
                digests.append(ResourceDigest(name=rname, digest=rdig))
    if not digests:
        return None
    return ArtifactSendSpec(
        logical_result_id=result.result_id,
        principal_id=principal.principal_id,
        task_id=rec.task_id,
        artifact_id=rec.ref.skill_id,
        revision=rec.ref.revision,
        level=rec.level,
        revision_epoch=rec.ref.revision_epoch,
        resource_digests=tuple(digests),
        artifact_kind="skill",
        read_mode=rec.read_mode,
        delivery_id=rec.delivery_id,
        artifact_digest=rec.ref.digest,
    )


def record_work_delivery_skills_tx(
    *,
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    tx: KernelTx,
    delivery_id: str,
    task_id: str,
    owner_id: str,
    repo_id: str,
    checkout_id: str,
    principal: Principal,
    query_text: str,
    selected_revisions: Sequence[SkillRevisionView],
    now: datetime,
) -> None:
    skills.tx_record_skill_delivery(
        tx,
        delivery_id=delivery_id,
        task_id=task_id,
        owner_id=owner_id,
        repo_id=repo_id,
        checkout_id=checkout_id,
        principal_id=principal.principal_id,
        harness_id=principal.harness_id,
        os_name=skills.os_name,
        session_ref=None,
        selector_mode="work",
        query_text=query_text,
        revisions=selected_revisions,
        now=now,
        restore_epoch=skills.current_restore_epoch(),
        trust_generation=policy.trust_generation(),
    )


class SkillDeliveryServiceMixin:
    """Service-layer delivery, search_knowledge & get_artifact methods mixed into ``SkillService``."""

    _skills: SkillStorePort
    _policy: SkillPolicyPort
    _clock: Clock

    def is_dr_locked(self) -> bool:
        return self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch())

    def nominate_for_work_task(
        self,
        *,
        owner_id: str,
        repo_id: str,
        harness_id: str = "claude-code",
        description: str,
        context_budget_tokens: int,
    ) -> SkillNominationResult:
        return nominate_skills_for_work_task(
            skills=self._skills, policy=self._policy, owner_id=owner_id, repo_id=repo_id,
            harness_id=harness_id, description=description, context_budget_tokens=context_budget_tokens,
        )

    def tx_record_work_delivery(
        self, tx: KernelTx, *, delivery_id: str, task_id: str, owner_id: str, repo_id: str,
        checkout_id: str, principal: Principal, query_text: str,
        selected_revisions: Sequence[SkillRevisionView], now: datetime,
    ) -> None:
        record_work_delivery_skills_tx(
            skills=self._skills, policy=self._policy, tx=tx, delivery_id=delivery_id,
            task_id=task_id, owner_id=owner_id, repo_id=repo_id, checkout_id=checkout_id,
            principal=principal, query_text=query_text, selected_revisions=selected_revisions, now=now,
        )

    def read_delivered_l0_items(self, delivery_id: str, *, owner_id: str) -> list[JsonValue]:
        if self.is_dr_locked():
            return []
        revs = self._skills.read_delivered_skill_items(delivery_id, owner_id=owner_id)
        items: list[JsonValue] = []
        for rev in revs:
            if (
                rev.status is SkillStatus.REVOKED
                or rev.status is SkillStatus.QUARANTINED
                or self._policy.is_skill_revoked(
                    skill_id=rev.ref.skill_id, revision_epoch=rev.ref.revision_epoch,
                    revision=rev.ref.revision, digest=rev.ref.digest,
                )
                or self._policy.is_quarantined(rev.ref.digest)
                or any(self._policy.is_quarantined(r.digest) for r in rev.resources)
            ):
                continue
            items.append(revision_to_l0_wire(rev))
        return items

    def search_knowledge(
        self, *, owner_id: str, repo_id: str, harness_id: str = "claude-code", query: str, limit: int
    ) -> dict[str, JsonValue]:
        return search_skills_readonly(
            skills=self._skills, policy=self._policy, owner_id=owner_id,
            repo_id=repo_id, harness_id=harness_id, query=query, limit=limit,
        )

    def prepare_get_artifact(
        self, *, handoffs: HandoffStorePort, args: dict[str, JsonValue],
        ctx: CallContext, selected_scope: Scope | None, result_id: str, now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx], StoredResult]]:
        rev, read_mode, delivery_id, status, reason, obj_ref = prepare_skill_get_artifact(
            skills=self._skills, policy=self._policy, handoffs=handoffs, args=args,
            ctx=ctx, selected_scope=selected_scope, result_id=result_id, now=now,
        )
        repo_id = require_opaque_id(args.get("workspace_id"), label="workspace_id")
        task_id = require_opaque_id(args.get("task_id"), label="task_id")
        level = str(args.get("level"))

        def _apply(tx: KernelTx) -> StoredResult:
            self._skills.tx_record_skill_get_result(
                tx, result_id=result_id, task_id=task_id, delivery_id=delivery_id,
                owner_id=ctx.principal.owner_id, repo_id=repo_id,
                principal_id=ctx.principal.principal_id, ref=rev.ref,
                level=level, read_mode=read_mode, status=status, reason=reason, now=now,
            )
            return StoredResult(result_id=result_id, assignment_id=None, refs=(obj_ref,))

        return (), _apply

    def render_get_artifact(
        self, result_id: str, principal: Principal, *, selected_scope: Scope | None
    ) -> dict[str, JsonValue]:
        return render_skill_get_artifact(
            skills=self._skills, policy=self._policy, clock=self._clock,
            result_id=result_id, principal=principal, selected_scope=selected_scope,
        )

    def describe_artifact_send(
        self, result: StoredResult, rendered: dict[str, JsonValue] | object, principal: Principal
    ) -> ArtifactSendSpec | None:
        return describe_skill_artifact_send(
            skills=self._skills, result=result, rendered=rendered, principal=principal,
        )
