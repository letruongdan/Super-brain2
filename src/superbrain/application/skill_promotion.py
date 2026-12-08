"""SP4-4 application facade orchestrating batch promotion, merges, defaults, dormant, queue & ACL."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Protocol

from superbrain.application._skill_promotion_batch import (
    PolicyBatchAuthorityPort,
    SkillBatchStorePort,
    StoreTxRunnerPort,
    commit_batch_promotion_op,
    reconcile_pending_promotions_op,
)
from superbrain.application._skill_promotion_defaults import (
    apply_default_switch_op,
    evaluate_default_switch_op,
)
from superbrain.application._skill_promotion_dormant import (
    restore_dormant_variant_op,
    sweep_dormant_variants_op,
)
from superbrain.application._skill_promotion_eval import (
    SkillRevisionLike,
    SourceRestrictionsCheckPort,
    count_verified_project_read_acks,
    has_restricted_skill_lineage,
)
from superbrain.application._skill_promotion_operator import (
    augment_nomination_with_pinned_dormant,
    commit_operator_promotion_op,
    is_pinned_dormant_eligible,
    merge_proposal_view,
    prepare_promotion_view_op,
    record_work_delivery_with_dormant_pins,
    render_pinned_dormant_artifact_ok,
)
from superbrain.application._skill_promotion_variants import (
    PolicyVariantAuthorityPort,
    StoreCasTxPort,
    VariantStorePort,
    approve_variant_merge_op,
    propose_variant_merge_op,
)
from superbrain.application._skills_delivery import SkillNominationResult
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import ApprovalChannel, ApprovalMessage
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillStatus
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    CallContext,
    Principal,
    Scope,
    StoredResult,
    require_opaque_id,
)
from superbrain.domain.selection.local import SkillCandidate
from superbrain.domain.skills.promotion import (
    CanonicalPromotionManifest,
    DefaultSwitchEvaluation,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    DormantThresholdConfig,
    PromotionSkillResource,
    VariantMergeProposal,
)
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.clock import Clock
from superbrain.ports.handoff import HandoffStorePort
from superbrain.ports.kernel import KernelTx
from superbrain.ports.skills import (
    SkillDefaultProposalRecord,
    SkillPromotionGrantRecord,
    SkillVariantMergeRecord,
)


class PromotionFullStorePort(SkillBatchStorePort, VariantStorePort, Protocol):
    """Combined ``SkillStore`` protocol required by ``SkillPromotionService``."""

    def read_private_evidence(
        self, *, owner_id: str, repo_id: str, evidence_id: str
    ) -> tuple[str, str, str, str, str] | None: ...

    def list_pins_for_repo(self, *, repo_id: str) -> dict[str, SkillRef]: ...
    def read_default_proposal(self, proposal_id: str) -> SkillDefaultProposalRecord | None: ...
    def list_pending_variant_merges(self, owner_id: str) -> tuple[SkillVariantMergeRecord, ...]: ...


class PromotionFullPolicyPort(PolicyBatchAuthorityPort, PolicyVariantAuthorityPort, Protocol):
    """Combined ``PolicyStore`` protocol required by ``SkillPromotionService``."""

    def list_committed_promoted_skill_refs(self, owner_id: str | None = None) -> frozenset[SkillRef]: ...
    def check_principal_repo_active(self, *, principal_id: str, owner_id: str, repo_id: str) -> None: ...


class PromotionAppStorePort(StoreCasTxPort, StoreTxRunnerPort, Protocol):
    """Combined main store protocol required by ``SkillPromotionService``."""


class SkillPromotionService:
    """Application orchestrator for SP4-4 promotion, variant merge, default switch & dormancy."""

    def __init__(
        self,
        *,
        store: PromotionAppStorePort,
        skills: PromotionFullStorePort,
        policy: PromotionFullPolicyPort,
        clock: Clock,
        ssh_verifier: SshApprovalVerifierPort | None = None,
        restrictions: SourceRestrictionsCheckPort | None = None,
        default_threshold_policy: DefaultThresholdConfig | None = None,
        privacy_filter: PrivacyFilter | None = None,
    ) -> None:
        self._store = store
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._ssh_verifier = ssh_verifier
        self._restrictions = restrictions
        self._default_threshold_policy = default_threshold_policy or DefaultThresholdConfig()
        self._privacy = privacy_filter or PrivacyFilter()

    def set_default_threshold_policy(self, config: DefaultThresholdConfig) -> None:
        """Update live store-enforced minimum threshold policy."""
        self._default_threshold_policy = config

    def promotion_queue(self, owner_id: str, source_repo_id: str) -> tuple[SkillRef, ...]:
        """Rank active project-scoped skill heads eligible for promotion by verified project ReadAck count."""
        heads = self._skills.list_scope_head_rows(
            owner_id=owner_id, scope=SkillScope.PROJECT, repo_key=source_repo_id
        )
        ranked: list[tuple[int, str, str, int, int, str, SkillRef]] = []
        for rev in heads:
            ref = rev.ref
            if rev.status is not SkillStatus.ACTIVE:
                continue
            if self._policy.is_skill_revoked(
                skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
            ) or self._policy.is_quarantined(ref.digest) or self._policy.is_quarantined(rev.l1_ref):
                continue
            if any(self._policy.is_quarantined(m.digest) for m in rev.resources):
                continue
            if has_restricted_skill_lineage(self._skills, ref, policy=self._policy, restrictions=self._restrictions):
                continue
            acks = count_verified_project_read_acks(
                self._skills, owner_id=owner_id, ref=ref, repo_id=source_repo_id
            )
            ranked.append(
                (-acks, rev.created_at, ref.skill_id, ref.revision_epoch, ref.revision, ref.digest, ref)
            )
        ranked.sort()
        return tuple(item[-1] for item in ranked)

    def commit_batch_promotion(
        self,
        *,
        actor: Principal,
        manifest: CanonicalPromotionManifest,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
        signature: bytes | None = None,
        now: datetime | None = None,
        new_sign_count: int | None = None,
    ) -> tuple[SkillPromotionGrantRecord, tuple[SkillRef, ...]]:
        """Execute single-transaction atomic batch promotion across policy and main store."""
        return commit_batch_promotion_op(
            self._store,
            self._skills,
            self._policy,
            actor=actor,
            manifest=manifest,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            signature=signature,
            ssh_verifier=self._ssh_verifier,
            now=now or self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
            new_sign_count=new_sign_count,
        )

    def reconcile_pending_promotions(self) -> tuple[SkillPromotionGrantRecord, ...]:
        """Reconcile interrupted ``skill_promotion_grants`` on startup or after restore."""
        return reconcile_pending_promotions_op(self._skills, self._policy)

    def propose_variant_merge(
        self,
        *,
        actor: Principal,
        proposal_id: str,
        owner_id: str,
        group_id: str,
        variant_a_ref: SkillRef,
        variant_b_ref: SkillRef,
        new_skill_id: str,
        new_variant_id: str,
        merged_resources: Sequence[PromotionSkillResource],
        now: datetime | None = None,
    ) -> VariantMergeProposal:
        return propose_variant_merge_op(
            self._store,
            self._skills,
            self._policy,
            actor=actor,
            proposal_id=proposal_id,
            owner_id=owner_id,
            group_id=group_id,
            variant_a_ref=variant_a_ref,
            variant_b_ref=variant_b_ref,
            new_skill_id=new_skill_id,
            new_variant_id=new_variant_id,
            merged_resources=merged_resources,
            now=now or self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
        )

    def approve_variant_merge(
        self,
        *,
        actor: Principal,
        proposal_id: str,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
        signature: bytes | None = None,
        now: datetime | None = None,
        new_sign_count: int | None = None,
    ) -> SkillRevisionLike:
        return approve_variant_merge_op(
            self._store,
            self._skills,
            self._policy,
            actor=actor,
            proposal_id=proposal_id,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            signature=signature,
            ssh_verifier=self._ssh_verifier,
            now=now or self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
            new_sign_count=new_sign_count,
        )

    def evaluate_default_switch(
        self,
        *,
        owner_id: str,
        group_id: str,
        candidate_variant: str,
        config: DefaultThresholdConfig | None = None,
        proposal_id: str | None = None,
        cutoff: datetime | None = None,
        now: datetime | None = None,
    ) -> DefaultSwitchEvaluation:
        return evaluate_default_switch_op(
            self._skills,
            self._policy,
            owner_id=owner_id,
            group_id=group_id,
            candidate_variant=candidate_variant,
            config=config,
            store_policy=self._default_threshold_policy,
            proposal_id=proposal_id,
            cutoff=cutoff,
            now=now or self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
        )

    def apply_default_switch(
        self,
        *,
        actor: Principal,
        proposal: DefaultSwitchProposal,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
        signature: bytes | None = None,
        now: datetime | None = None,
        new_sign_count: int | None = None,
    ) -> str:
        return apply_default_switch_op(
            self._store,
            self._skills,
            self._policy,
            actor=actor,
            proposal=proposal,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            signature=signature,
            ssh_verifier=self._ssh_verifier,
            store_policy=self._default_threshold_policy,
            now=now or self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
            new_sign_count=new_sign_count,
        )

    def sweep_dormant_variants(
        self, *, owner_id: str, now: datetime | None = None, config: DormantThresholdConfig | None = None
    ) -> tuple[SkillRef, ...]:
        return sweep_dormant_variants_op(
            self._store,
            self._skills,
            owner_id=owner_id,
            now=now or self._clock.now(),
            config=config,
            policy=self._policy,
        )

    def restore_dormant_variant(
        self, *, actor: Principal, owner_id: str, group_id: str, variant_key: str, now: datetime | None = None
    ) -> SkillRef:
        return restore_dormant_variant_op(
            self._store,
            self._skills,
            self._policy,
            actor=actor,
            owner_id=owner_id,
            group_id=group_id,
            variant_key=variant_key,
            now=now or self._clock.now(),
            restrictions=self._restrictions,
        )

    def read_private_evidence(
        self, *, principal: Principal, repo_id: str, evidence_id: str
    ) -> tuple[str, str, str, str, bytes]:
        """Read private episode evidence strictly within the source ``(owner_id, repo_id)`` ACL."""
        self._policy.check_principal_repo_active(
            principal_id=principal.principal_id, owner_id=principal.owner_id, repo_id=repo_id
        )
        row = self._skills.read_private_evidence(
            owner_id=principal.owner_id, repo_id=repo_id, evidence_id=evidence_id
        )
        if row is None:
            raise BrainError(ErrorCode.NOT_FOUND, "evidence not found")
        ev_id, ep_id, task_id, dig, holder_id = row
        if self._policy.is_quarantined(dig):
            raise BrainError(ErrorCode.QUARANTINED, "evidence_quarantined")
        cas_bytes = self._store.cas.read_held(
            dig, holder_kind="event", holder_id=holder_id, now=self._clock.now()
        )
        return ev_id, ep_id, task_id, dig, bytes(cas_bytes)

    def list_pending_promotion_views(self, *, owner_id: str) -> tuple[dict[str, JsonValue], ...]:
        """List pending ``skill_promote.*`` proposals visible to ``OperatorService``."""
        sid = self._store.store_id
        return tuple(merge_proposal_view(sid, row) for row in self._skills.list_pending_variant_merges(owner_id))

    def find_promotion_proposal_view(
        self,
        proposal_ref: str,
        *,
        owner_id: str,
        payload: Mapping[str, JsonValue] | None = None,
    ) -> dict[str, JsonValue] | None:
        """Resolve challenge metadata for ``skill_promote.<kind>.<id>`` proposals."""
        return prepare_promotion_view_op(
            self._store.store_id, self._skills, proposal_ref=proposal_ref, owner_id=owner_id, payload=payload
        )

    def commit_operator_promotion(
        self,
        *,
        proposal_ref: str,
        owner_id: str,
        actor: Principal,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel,
        payload: Mapping[str, JsonValue],
        new_sign_count: int | None = None,
        verified_proof: object | None = None,
    ) -> dict[str, JsonValue]:
        """Commit an off-owner verified ``skill_promote.*`` proposal on the owner thread."""
        return commit_operator_promotion_op(
            self._store,
            self._skills,
            self._policy,
            proposal_ref=proposal_ref,
            owner_id=owner_id,
            actor=actor,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            payload=payload,
            now=self._clock.now(),
            privacy=self._privacy,
            restrictions=self._restrictions,
            default_threshold_policy=self._default_threshold_policy,
            new_sign_count=new_sign_count,
            ssh_verifier=self._ssh_verifier,
            verified_proof=verified_proof,
        )


def _mark_wire_promoted(
    items: Sequence[dict[str, JsonValue]], promoted_refs: frozenset[SkillRef]
) -> tuple[dict[str, JsonValue], ...]:
    out: list[dict[str, JsonValue]] = []
    for item in items:
        copy_it = dict(item)
        rid = copy_it.get("id") or copy_it.get("artifact_id")
        if (
            promoted_refs
            and isinstance(rid, str)
            and isinstance(ep := copy_it.get("revision_epoch"), int)
            and isinstance(rv := copy_it.get("revision"), int)
            and isinstance(dig := copy_it.get("digest"), str)
        ):
            ref = SkillRef(skill_id=rid, revision_epoch=ep, revision=rv, digest=dig)
            if ref in promoted_refs:
                copy_it["promoted"] = True
        out.append(copy_it)
    return tuple(out)


class SkillPromotionDeliveryMixin:
    """Mixin placed before ``SkillDeliveryServiceMixin`` in ``SkillService`` to surface SP4-4 promoted state."""

    def _committed_promoted_refs(self, owner_id: str) -> frozenset[SkillRef]:
        fn = getattr(self, "_policy", None)
        getter = None if fn is None else getattr(fn, "list_committed_promoted_skill_refs", None)
        if not callable(getter):
            return frozenset()
        res: object = getter(owner_id)
        return res if isinstance(res, frozenset) else frozenset()

    def nominate_for_work_task(
        self,
        *,
        owner_id: str,
        repo_id: str,
        harness_id: str = "claude-code",
        description: str,
        context_budget_tokens: int,
    ) -> SkillNominationResult:
        res: SkillNominationResult = super().nominate_for_work_task(  # type: ignore[misc]
            owner_id=owner_id, repo_id=repo_id, harness_id=harness_id,
            description=description, context_budget_tokens=context_budget_tokens,
        )
        res = augment_nomination_with_pinned_dormant(
            res,
            skills=self._skills,  # type: ignore[attr-defined]
            policy=self._policy,  # type: ignore[attr-defined]
            owner_id=owner_id,
            repo_id=repo_id,
            harness_id=harness_id,
            description=description,
            context_budget_tokens=context_budget_tokens,
        )
        promoted_refs = self._committed_promoted_refs(owner_id)
        if promoted_refs:
            new_sel = tuple(
                replace(c, promoted=True) if isinstance(c, SkillCandidate) and c.ref in promoted_refs else c
                for c in res.selected_revisions
            )
            new_wire = _mark_wire_promoted(res.wire_items, promoted_refs)
            return replace(res, selected_revisions=new_sel, wire_items=new_wire)
        return res

    def tx_record_work_delivery(
        self,
        tx: KernelTx,
        *,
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
        record_work_delivery_with_dormant_pins(
            skills=self._skills,  # type: ignore[attr-defined]
            policy=self._policy,  # type: ignore[attr-defined]
            tx=tx,
            delivery_id=delivery_id,
            task_id=task_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            principal=principal,
            query_text=query_text,
            selected_revisions=selected_revisions,
            now=now,
        )

    def prepare_get_artifact(
        self,
        *,
        handoffs: HandoffStorePort,
        args: dict[str, JsonValue],
        ctx: CallContext,
        selected_scope: Scope | None,
        result_id: str,
        now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx], StoredResult]]:
        blobs, base_apply = super().prepare_get_artifact(  # type: ignore[misc]
            handoffs=handoffs, args=args, ctx=ctx, selected_scope=selected_scope, result_id=result_id, now=now
        )
        if "delivery_id" not in args or args["delivery_id"] is None:
            return blobs, base_apply
        delivery_id = require_opaque_id(args["delivery_id"], label="delivery_id")
        repo_id = require_opaque_id(args.get("workspace_id"), label="workspace_id")
        task_id = require_opaque_id(args.get("task_id"), label="task_id")
        ref = SkillRef.from_dict(args["skill_ref"])  # type: ignore[arg-type]
        rev = self._skills.read_revision_by_ref(ref)  # type: ignore[attr-defined]
        if rev is None or not is_pinned_dormant_eligible(
            self._skills,  # type: ignore[attr-defined]
            self._policy,  # type: ignore[attr-defined]
            rev=rev,
            owner_id=ctx.principal.owner_id,
            repo_id=repo_id,
            harness_id=ctx.principal.harness_id,
        ):
            return blobs, base_apply
        level = str(args.get("level"))

        def _apply_pinned_dormant(tx: KernelTx) -> StoredResult:
            res: StoredResult = base_apply(tx)
            self._skills.tx_record_skill_get_result(  # type: ignore[attr-defined]
                tx,
                result_id=result_id,
                task_id=task_id,
                delivery_id=delivery_id,
                owner_id=ctx.principal.owner_id,
                repo_id=repo_id,
                principal_id=ctx.principal.principal_id,
                ref=ref,
                level=level,
                read_mode="delivery",
                status="ok",
                reason=None,
                now=now,
            )
            return res

        return blobs, _apply_pinned_dormant

    def render_get_artifact(
        self, result_id: str, principal: Principal, *, selected_scope: Scope | None
    ) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = super().render_get_artifact(  # type: ignore[misc]
            result_id, principal, selected_scope=selected_scope
        )
        if out.get("status") == "no_longer_eligible" and out.get("reason") == "not_eligible":
            override = render_pinned_dormant_artifact_ok(
                skills=self._skills,  # type: ignore[attr-defined]
                policy=self._policy,  # type: ignore[attr-defined]
                clock=self._clock,  # type: ignore[attr-defined]
                result_id=result_id,
                principal=principal,
            )
            if override is not None:
                return override
        return out

    def search_knowledge(
        self, *, owner_id: str, repo_id: str, harness_id: str = "claude-code", query: str, limit: int
    ) -> dict[str, JsonValue]:
        res: dict[str, JsonValue] = super().search_knowledge(  # type: ignore[misc]
            owner_id=owner_id, repo_id=repo_id, harness_id=harness_id, query=query, limit=limit
        )
        promoted_refs = self._committed_promoted_refs(owner_id)
        raw_items = res.get("items")
        if promoted_refs and isinstance(raw_items, list):
            dict_items = [it for it in raw_items if isinstance(it, dict)]
            res["items"] = list(_mark_wire_promoted(dict_items, promoted_refs))
        return res

    def read_delivered_l0_items(self, delivery_id: str, *, owner_id: str) -> list[JsonValue]:
        items: list[JsonValue] = super().read_delivered_l0_items(delivery_id, owner_id=owner_id)  # type: ignore[misc]
        promoted_refs = self._committed_promoted_refs(owner_id)
        if promoted_refs:
            dict_items = [it for it in items if isinstance(it, dict)]
            return list(_mark_wire_promoted(dict_items, promoted_refs))
        return items
