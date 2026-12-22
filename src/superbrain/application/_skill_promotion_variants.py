"""Private variant merges, locked section 19 default switches & 90-day dormant state machine."""

from __future__ import annotations

import json
from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Protocol

from superbrain.application._skill_promotion_eval import (
    PromotionGrantAuthorityPort,
    PromotionPolicyReadPort,
    PromotionStoreReadPort,
    SkillRevisionLike,
    SourceRestrictionsCheckPort,
    VerifiedOperatorPromotionProof,
    abort_uncommitted_promotion_grant,
    assess_promotion_risk,
    check_scripted_risk_agreement,
    forbidden_identifiers_for_owner,
    load_verified_promotion_resources,
    privacy_filter_check,
    verify_approval_signature,
    verify_open_promotion_grant_before_commit,
    verify_restore_epoch_parity,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    CLI_HARNESS_ID,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_skills import SkillRef, SkillScope, SkillSource, SkillStatus
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.faults import crashpoint
from superbrain.core.kernel import Principal
from superbrain.domain.skills._project_content import check_project_content
from superbrain.domain.skills.promotion import (
    PromotionSkillResource,
    VariantMergeProposal,
    build_variant_merge_approval_message,
    compute_resource_diff,
    compute_skill_closure_digests,
    compute_skill_version_digest,
    lineage_to_json,
)
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.skills import (
    SkillDefaultProposalRecord,
    SkillDormantStateRecord,
    SkillPromotionGrantItemRecord,
    SkillPromotionGrantRecord,
    SkillVariantMergeRecord,
)


class _CasPort(Protocol):
    def put(self, data: bytes) -> str: ...
    def read_held(self, digest: str, *, holder_kind: str, holder_id: str, now: datetime) -> bytes: ...


class VariantStorePort(PromotionStoreReadPort, Protocol):
    def current_restore_epoch(self) -> int: ...
    def read_revision_by_ref(self, ref: SkillRef) -> SkillRevisionLike | None: ...
    def list_scope_head_rows(
        self, *, owner_id: str, scope: SkillScope, repo_key: str | None = ""
    ) -> tuple[SkillRevisionLike, ...]: ...
    def list_owner_variant_revisions(
        self, *, owner_id: str, group_id: str, variant_key: str
    ) -> tuple[SkillRevisionLike, ...]: ...
    def read_owner_default_variant(self, owner_id: str, group_id: str) -> str | None: ...
    def read_variant_merge(self, proposal_id: str) -> SkillVariantMergeRecord | None: ...
    def read_default_proposal(
        self, proposal_id: str, *, owner_id: str | None = None
    ) -> SkillDefaultProposalRecord | None: ...
    def is_default_proposal_rejected(self, *, owner_id: str, proposal_digest: str) -> bool: ...
    def list_dormant_states(self, owner_id: str) -> tuple[SkillDormantStateRecord, ...]: ...
    def tx_insert_variant_merge(self, tx: object, rec: SkillVariantMergeRecord) -> None: ...
    def tx_approve_variant_merge_status(
        self, tx: object, *, proposal_id: str, approval_id: str, now: datetime, status: str = "approved"
    ) -> None: ...
    def tx_upsert_default_proposal(self, tx: object, rec: SkillDefaultProposalRecord) -> None: ...
    def tx_record_default_rejection(self, tx: object, *, rec: SkillDefaultProposalRecord) -> None: ...
    def tx_transition_variant_dormancy(
        self,
        tx: object,
        *,
        owner_id: str,
        group_id: str,
        variant_key: str,
        from_status: str,
        to_status: str,
        last_activity_at: str,
        marked_dormant_at: str | None,
        recovered_at: str | None,
        recovered_by: str | None,
        now: datetime,
    ) -> tuple[SkillRef, ...]: ...
    def tx_create_revision(
        self,
        tx: object,
        *,
        skill_id: str,
        family_id: str,
        variant_key: str,
        owner_id: str,
        scope: SkillScope,
        repo_key: str,
        source: SkillSource,
        status: SkillStatus,
        title: str,
        l0_summary: str,
        skill_md_bytes: bytes,
        resources: Sequence[tuple[str, bytes, str, bool]],
        tags: Sequence[str],
        capabilities: Sequence[str],
        closure_digest: str,
        base_ref: SkillRef | None,
        high_risk: bool,
        indirect_command: bool,
        principal_id: str,
        now: datetime,
        fixed_revision: int | None = None,
    ) -> SkillRef: ...


class StoreCasTxPort(Protocol):
    @property
    def store_id(self) -> str: ...
    @property
    def cas(self) -> _CasPort: ...
    def transaction(self) -> AbstractContextManager[object]: ...


class PolicyVariantAuthorityPort(PromotionGrantAuthorityPort, Protocol):
    def consume_approval_and_open_skill_promotion_grant(
        self,
        *,
        approval: ApprovalMessage,
        signer_id: str,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
        grant_id: str | None = None,
        source_repo_id: str,
        target_scope: str = "owner",
        grant_action: str = "skill_promote",
        manifest_digest: str,
        expected_restore_epoch: int,
        expected_subject_revision: int = 1,
        items: Sequence[SkillPromotionGrantItemRecord],
        now: datetime | None = None,
    ) -> SkillPromotionGrantRecord: ...


def require_owner_cli(actor: Principal, owner_id: str) -> None:
    if actor.owner_id != owner_id:
        raise BrainError(ErrorCode.NOT_FOUND, "not found")
    if actor.harness_id != CLI_HARNESS_ID:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "identity mismatch")


def _active_owner_head_for_ref(
    skills: VariantStorePort,
    policy: PromotionPolicyReadPort,
    *,
    owner_id: str,
    group_id: str,
    ref: SkillRef,
    now: datetime,
    privacy: PrivacyFilter,
    forbidden: frozenset[str],
    restrictions: SourceRestrictionsCheckPort | None,
) -> tuple[SkillRevisionLike, tuple[PromotionSkillResource, ...], tuple[ResourceDigest, ...], bool]:
    heads = {
        r.ref: r
        for r in skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
        if r.family_id == group_id
    }
    rev = heads.get(ref)
    if rev is None:
        raw = skills.read_revision_by_ref(ref)
        if raw is None or raw.owner_id != owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, f"variant {ref.skill_id} not found")
        if raw.scope is not SkillScope.OWNER or raw.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner")
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_head_changed")
    if rev.status is not SkillStatus.ACTIVE:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_source_not_active_owner")
    try:
        res_tuple, closure, scripted = load_verified_promotion_resources(
            skills, policy, ref=ref, l1_ref=rev.l1_ref, resources_meta=rev.resources, now=now,
            forbidden_identifiers=forbidden, privacy=privacy, restrictions=restrictions,
        )
    except BrainError as err:
        if err.code is ErrorCode.QUARANTINED:
            raise BrainError(ErrorCode.QUARANTINED, f"merge_source_quarantined_or_restricted:{err.message}") from err
        raise
    return rev, res_tuple, closure, scripted


def utc_iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def parse_iso_utc(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _resources_to_json(
    resources: Sequence[PromotionSkillResource], *, proposed_scripted: bool | None = None
) -> str:
    import base64

    return json.dumps([
        {
            "name": r.name,
            "content_b64": base64.b64encode(r.content).decode("ascii"),
            "executable": r.executable,
            "command_reference": r.command_reference,
            **({"proposed_scripted": proposed_scripted} if idx == 0 and proposed_scripted is not None else {}),
        }
        for idx, r in enumerate(resources)
    ])


def _proposed_scripted_flag(raw: str) -> bool | None:
    items = json.loads(raw)
    if isinstance(items, list):
        for it in items:
            if isinstance(it, dict) and "proposed_scripted" in it:
                return bool(it["proposed_scripted"])
    return None


def _assess_merged_scripted(merged_res: Sequence[PromotionSkillResource]) -> tuple[bool, bool, bool]:
    skill_md_res = next(r for r in merged_res if r.name == "SKILL.md")
    other_res = [r for r in merged_res if r.name != "SKILL.md"]
    hi_risk, ind_cmd, any_exec = assess_promotion_risk(
        skill_md_res.content.decode("utf-8", errors="replace"),
        tuple((r.name, r.content, r.executable) for r in other_res),
    )
    any_flag = any(r.executable or r.command_reference for r in merged_res)
    return hi_risk or any_flag, ind_cmd or any(r.command_reference for r in merged_res), any_exec or any_flag


def resources_from_json(raw: str) -> tuple[PromotionSkillResource, ...]:
    import base64

    items = json.loads(raw)
    return tuple(
        PromotionSkillResource(
            name=str(it["name"]),
            content=(
                base64.b64decode(str(it["content_b64"]).encode("ascii"), validate=True)
                if "content_b64" in it
                else str(it["content"]).encode("utf-8")
            ),
            executable=bool(it.get("executable", False)),
            command_reference=bool(it.get("command_reference", False)),
        )
        for it in items
    )


def _resources_from_json(raw: str) -> tuple[PromotionSkillResource, ...]:
    return resources_from_json(raw)


def propose_variant_merge_op(
    store: StoreCasTxPort,
    skills: VariantStorePort,
    policy: PromotionPolicyReadPort,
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
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
) -> VariantMergeProposal:
    """Create pending merge proposal with diffs and union lineage without altering variants/pins/defaults."""
    require_owner_cli(actor, owner_id)
    if new_variant_id == "default":
        raise BrainError(ErrorCode.INVALID_INPUT, "merge_target_variant_reserved_default")
    if variant_a_ref == variant_b_ref:
        raise BrainError(ErrorCode.INVALID_INPUT, "cannot merge identical variants")
    if not merged_resources or not any(r.name == "SKILL.md" for r in merged_resources):
        raise BrainError(ErrorCode.INVALID_INPUT, "merged_resources must include SKILL.md")
    forbidden = forbidden_identifiers_for_owner(skills, policy, owner_id)
    hits = check_project_content(
        merged_resources,
        forbidden_identifiers=forbidden,
        privacy_check=lambda p, e: privacy_filter_check(privacy, p, e),
    )
    if hits:
        raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")

    rev_a, res_a, _, _ = _active_owner_head_for_ref(
        skills, policy, owner_id=owner_id, group_id=group_id, ref=variant_a_ref,
        now=now, privacy=privacy, forbidden=forbidden, restrictions=restrictions,
    )
    rev_b, res_b, _, _ = _active_owner_head_for_ref(
        skills, policy, owner_id=owner_id, group_id=group_id, ref=variant_b_ref,
        now=now, privacy=privacy, forbidden=forbidden, restrictions=restrictions,
    )
    if rev_a.variant_key == rev_b.variant_key:
        raise BrainError(ErrorCode.INVALID_INPUT, "sources share variant_id")
    all_heads = (
        *skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key=""),
        *skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.PROJECT, repo_key=None),
    )
    if new_variant_id in {rev_a.variant_key, rev_b.variant_key} or any(
        h.family_id == group_id and h.variant_key == new_variant_id for h in all_heads
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
    if any(h.ref.skill_id == new_skill_id for h in all_heads):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_skill_id_already_exists")

    lin_a, _ = skills.skill_lineage_sources(variant_a_ref)
    lin_b, _ = skills.skill_lineage_sources(variant_b_ref)
    ev_getter = getattr(skills, "read_skill_evidence_lineage", None)
    ev_a = ev_getter(variant_a_ref)[0] if callable(ev_getter) else ()
    ev_b = ev_getter(variant_b_ref)[0] if callable(ev_getter) else ()
    merged_lineage = frozenset(
        (src.source.kind, src.source.id) for src in (*lin_a, *lin_b, *ev_a, *ev_b)
    )
    norm_res = tuple(sorted(merged_resources, key=lambda r: r.name))
    closure = compute_skill_closure_digests(norm_res)
    merged_digest = compute_skill_version_digest(new_skill_id, norm_res)
    if policy.is_quarantined(merged_digest) or any(policy.is_quarantined(digest_bytes(r.content)) for r in norm_res):
        raise BrainError(ErrorCode.QUARANTINED, "merged_output_quarantined")
    _hi_m, _ind_m, proposed_scripted = _assess_merged_scripted(norm_res)
    prop = VariantMergeProposal(
        proposal_id=proposal_id,
        owner_id=owner_id,
        group_id=group_id,
        source_variant_a=variant_a_ref,
        source_variant_b=variant_b_ref,
        new_skill_id=new_skill_id,
        new_variant_id=new_variant_id,
        merged_resources=norm_res,
        merged_ref_digest=merged_digest,
        closure_resource_digests=closure,
        diff_vs_a=compute_resource_diff(res_a, norm_res, label="variant_a"),
        diff_vs_b=compute_resource_diff(res_b, norm_res, label="variant_b"),
        merged_lineage=merged_lineage,
    )
    now_iso = utc_iso(now)
    rec = SkillVariantMergeRecord(
        proposal_id=prop.proposal_id,
        owner_id=owner_id,
        group_id=group_id,
        source_a_ref=variant_a_ref,
        source_b_ref=variant_b_ref,
        new_skill_id=new_skill_id,
        new_variant_id=new_variant_id,
        merged_ref_digest=merged_digest,
        closure_resource_digests_json=json.dumps([d.to_dict() for d in closure]),
        diff_vs_a=prop.diff_vs_a,
        diff_vs_b=prop.diff_vs_b,
        merged_lineage_json=json.dumps(lineage_to_json(merged_lineage)),
        merged_resources_json=_resources_to_json(norm_res, proposed_scripted=proposed_scripted),
        proposal_digest=prop.proposal_digest(),
        status="pending_review",
        approval_id=None,
        created_at=now_iso,
        updated_at=now_iso,
    )
    with store.transaction() as tx:
        skills.tx_insert_variant_merge(tx, rec)
    return prop


def _load_pending_merge_row(
    skills: VariantStorePort,
    policy: PolicyVariantAuthorityPort,
    *,
    actor: Principal,
    proposal_id: str,
) -> tuple[SkillVariantMergeRecord, tuple[PromotionSkillResource, ...], VariantMergeProposal]:
    row = skills.read_variant_merge(proposal_id)
    if row is None:
        raise BrainError(ErrorCode.NOT_FOUND, "merge proposal not found")
    require_owner_cli(actor, row.owner_id)
    if row.new_variant_id == "default":
        raise BrainError(ErrorCode.INVALID_INPUT, "merge_target_variant_reserved_default")
    if row.status != "pending_review":
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_proposal_not_pending")
    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
    merged_res = _resources_from_json(row.merged_resources_json)
    expected_closure = tuple(
        ResourceDigest(name=str(it["name"]), digest=str(it["digest"]))
        for it in json.loads(row.closure_resource_digests_json)
    )
    if (
        compute_skill_closure_digests(merged_res) != expected_closure
        or compute_skill_version_digest(row.new_skill_id, merged_res) != row.merged_ref_digest
    ):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "merged_closure_mismatch")
    lineage_raw = json.loads(row.merged_lineage_json)
    prop = VariantMergeProposal(
        proposal_id=row.proposal_id, owner_id=row.owner_id, group_id=row.group_id,
        source_variant_a=row.source_a_ref, source_variant_b=row.source_b_ref,
        new_skill_id=row.new_skill_id, new_variant_id=row.new_variant_id,
        merged_resources=merged_res, merged_ref_digest=row.merged_ref_digest,
        closure_resource_digests=expected_closure, diff_vs_a=row.diff_vs_a, diff_vs_b=row.diff_vs_b,
        merged_lineage=frozenset((str(it["kind"]), str(it["id"])) for it in lineage_raw),
        status="pending_review",
    )
    return row, merged_res, prop


def _verify_merge_approval_binding(
    store: StoreCasTxPort,
    row: SkillVariantMergeRecord,
    prop: VariantMergeProposal,
    approval: ApprovalMessage,
    *,
    expected_action: ApprovalAction,
) -> None:
    expected = build_variant_merge_approval_message(
        store.store_id, prop, trust_generation=approval.trust_generation, nonce=approval.nonce,
        expires_at=approval.expires_at, action=approval.action,
        risk_policy_version=approval.risk_policy_version, subject_revision=approval.subject_revision,
    )
    if approval.action is not expected_action:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "approval_action_mismatch")
    if (
        approval.store_id != store.store_id
        or approval.owner_id != row.owner_id
        or approval.subject_id != prop.proposal_digest()
        or sorted(approval.resource_digests, key=lambda d: d.name) != list(expected.resource_digests)
    ):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_approval_binding_mismatch")


def approve_variant_merge_op(
    store: StoreCasTxPort,
    skills: VariantStorePort,
    policy: PolicyVariantAuthorityPort,
    *,
    actor: Principal,
    proposal_id: str,
    approval: ApprovalMessage,
    signer_id: str,
    channel: ApprovalChannel = ApprovalChannel.SSH_KEY,
    signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None,
    now: datetime,
    privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None = None,
    new_sign_count: int | None = None,
    expected_subject_revision: int = 1,
    operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> SkillRevisionLike:
    """Approve merge proposal and create merged owner revision atomically without shifting pins/default."""
    row, merged_res, prop = _load_pending_merge_row(skills, policy, actor=actor, proposal_id=proposal_id)
    if policy.is_quarantined(row.merged_ref_digest) or any(
        policy.is_quarantined(digest_bytes(r.content)) for r in merged_res
    ):
        raise BrainError(ErrorCode.QUARANTINED, "merged_output_quarantined")
    forbidden = forbidden_identifiers_for_owner(skills, policy, row.owner_id)
    hits = check_project_content(
        merged_res, forbidden_identifiers=forbidden, privacy_check=lambda p, e: privacy_filter_check(privacy, p, e)
    )
    if hits:
        raise BrainError(ErrorCode.INVALID_INPUT, f"project_content_rejected:{hits[0]}")
    all_heads = (
        *skills.list_scope_head_rows(owner_id=row.owner_id, scope=SkillScope.OWNER, repo_key=""),
        *skills.list_scope_head_rows(owner_id=row.owner_id, scope=SkillScope.PROJECT, repo_key=None),
    )
    if any(h.family_id == row.group_id and h.variant_key == row.new_variant_id for h in all_heads):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_variant_already_exists")
    if any(h.ref.skill_id == row.new_skill_id for h in all_heads):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "merge_target_skill_id_already_exists")
    for src_ref in (row.source_a_ref, row.source_b_ref):
        _active_owner_head_for_ref(
            skills, policy, owner_id=row.owner_id, group_id=row.group_id, ref=src_ref,
            now=now, privacy=privacy, forbidden=forbidden, restrictions=restrictions,
        )
    _verify_merge_approval_binding(store, row, prop, approval, expected_action=ApprovalAction.SKILL_PROMOTE)
    hi_risk, ind_cmd, is_scripted = _assess_merged_scripted(merged_res)
    if is_scripted and _proposed_scripted_flag(row.merged_resources_json) is not True:
        check_scripted_risk_agreement(approval, merged_res, scripted=hi_risk)
    verify_approval_signature(
        policy, approval=approval, signer_id=signer_id, channel=channel, signature=signature,
        ssh_verifier=ssh_verifier, operator_proof=operator_proof,
    )
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    skill_md_res = next(r for r in merged_res if r.name == "SKILL.md")
    other_res = [r for r in merged_res if r.name != "SKILL.md"]
    store.cas.put(skill_md_res.content)
    for res in other_res:
        store.cas.put(res.content)
    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count,
        source_repo_id="__variant_merge__", target_scope="owner", grant_action="skill_promote",
        manifest_digest=prop.proposal_digest(), expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision, items=(), now=now,
    )
    store_committed = False
    try:
        verify_open_promotion_grant_before_commit(
            skills.current_restore_epoch(), policy, grant_id=grant.grant_id, approval=approval,
            signer_id=signer_id, channel=channel, signature=signature,
            ssh_verifier=ssh_verifier, operator_proof=operator_proof,
        )
        crashpoint("skill.activate.after_policy_before_head_commit")
        res_inputs = tuple(
            (r.name, r.content, "text/markdown" if r.name.endswith(".md") else "text/plain", r.executable)
            for r in other_res
        )
        with store.transaction() as tx:
            created_ref = skills.tx_create_revision(
                tx, skill_id=row.new_skill_id, family_id=row.group_id, variant_key=row.new_variant_id,
                owner_id=row.owner_id, scope=SkillScope.OWNER, repo_key="", source=SkillSource.AGENT_REPORTED,
                status=SkillStatus.PENDING_APPROVAL if is_scripted else SkillStatus.ACTIVE,
                title=row.new_skill_id,
                l0_summary=f"Merged {row.source_a_ref.skill_id} and {row.source_b_ref.skill_id}",
                skill_md_bytes=skill_md_res.content, resources=res_inputs, tags=(), capabilities=(),
                closure_digest=prop.merged_ref_digest, base_ref=None, high_risk=hi_risk, indirect_command=ind_cmd,
                principal_id=actor.principal_id, now=now, fixed_revision=1,
            )
            skills.tx_approve_variant_merge_status(tx, proposal_id=proposal_id, approval_id=grant.approval_id, now=now)
        store_committed = True
        crashpoint("skill.activate.after_head_commit_before_grant_end")
    except Exception:
        if not store_committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    policy.end_skill_promotion_grant(grant.grant_id, status="committed")
    rev = skills.read_revision_by_ref(created_ref)
    assert rev is not None
    return rev


def reject_variant_merge_op(
    store: StoreCasTxPort, skills: VariantStorePort, policy: PolicyVariantAuthorityPort, *,
    actor: Principal, proposal_id: str, approval: ApprovalMessage, signer_id: str,
    channel: ApprovalChannel = ApprovalChannel.SSH_KEY, signature: bytes | None = None,
    ssh_verifier: SshApprovalVerifierPort | None = None, now: datetime, new_sign_count: int | None = None,
    expected_subject_revision: int = 1, operator_proof: VerifiedOperatorPromotionProof | None = None,
) -> None:
    """Reject a pending variant merge proposal atomically via signed ``REJECT`` approval."""
    row, _merged_res, prop = _load_pending_merge_row(skills, policy, actor=actor, proposal_id=proposal_id)
    _verify_merge_approval_binding(store, row, prop, approval, expected_action=ApprovalAction.REJECT)
    verify_approval_signature(
        policy, approval=approval, signer_id=signer_id, channel=channel, signature=signature,
        ssh_verifier=ssh_verifier, operator_proof=operator_proof,
    )
    live_epoch = skills.current_restore_epoch()
    verify_restore_epoch_parity(live_epoch, policy.live_restore_epoch())
    grant = policy.consume_approval_and_open_skill_promotion_grant(
        approval=approval, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count,
        source_repo_id="__variant_merge__", target_scope="owner", grant_action="reject",
        manifest_digest=prop.proposal_digest(), expected_restore_epoch=live_epoch,
        expected_subject_revision=expected_subject_revision, items=(), now=now,
    )
    committed = False
    try:
        verify_open_promotion_grant_before_commit(
            skills.current_restore_epoch(), policy, grant_id=grant.grant_id, approval=approval,
            signer_id=signer_id, channel=channel, signature=signature,
            ssh_verifier=ssh_verifier, operator_proof=operator_proof,
        )
        with store.transaction() as tx:
            skills.tx_approve_variant_merge_status(
                tx, proposal_id=proposal_id, approval_id=grant.approval_id, now=now, status="rejected"
            )
        committed = True
    except Exception:
        if not committed:
            abort_uncommitted_promotion_grant(policy, grant.grant_id)
        raise
    policy.end_skill_promotion_grant(grant.grant_id, status="committed")
