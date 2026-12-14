"""Operator approval routing and pinned-dormant delivery helpers for ``SkillService`` / ``SkillPromotionService``."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Literal, Protocol, cast

from superbrain.application._skill_promotion_batch import (
    PolicyBatchAuthorityPort,
    SkillBatchStorePort,
    StoreTxRunnerPort,
    commit_batch_promotion_op,
    reject_batch_promotion_op,
)
from superbrain.application._skill_promotion_defaults import apply_default_switch_op, reject_default_switch_op
from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    PromotionStoreReadPort,
    SourceRestrictionsCheckPort,
    VerifiedOperatorPromotionProof,
    assess_promotion_risk,
    has_restricted_skill_lineage,
)
from superbrain.application._skill_promotion_variants import (
    PolicyVariantAuthorityPort,
    StoreCasTxPort,
    VariantStorePort,
    approve_variant_merge_op,
    reject_variant_merge_op,
    resources_from_json,
)
from superbrain.application._skills_delivery import (
    SkillNominationResult,
    _delivery_eligibility_reason,
    _rev_quarantined,
    _rev_revoked,
    revision_to_l0_wire,
)
from superbrain.application._skills_delivery_tx import encode_artifact_resource, record_work_delivery_skills_tx
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_approval import (
    CLI_HARNESS_ID,
    ApprovalChannel,
    ApprovalMessage,
    RiskResource,
    classify_proposal_risk,
)
from superbrain.core._kernel_base import ResourceDigest
from superbrain.core._kernel_skills import SkillRef, SkillStatus
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, Principal, StoredResult
from superbrain.domain.continuity.budget import utf8_byte_v1_tokens
from superbrain.domain.selection.local import harness_capabilities_for
from superbrain.domain.skills.eligibility import is_readable_in_scope
from superbrain.domain.skills.promotion import (
    CanonicalPromotionItem,
    CanonicalPromotionManifest,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    VariantMergeProposal,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_variant_merge_approval_message,
    compute_skill_closure_digests,
    lineage_to_json,
    validate_promotion_resource_name,
)
from superbrain.ports._skill_ports import SkillPolicyPort, SkillRevisionView, SkillStorePort
from superbrain.ports.approval import SshApprovalVerifierPort
from superbrain.ports.clock import Clock
from superbrain.ports.kernel import KernelTx
from superbrain.ports.skills import SkillVariantMergeRecord

_PLACEHOLDER_EXPIRY = datetime(2099, 1, 1, tzinfo=UTC)


class PromotionOperatorDepsPort(SkillBatchStorePort, VariantStorePort, Protocol):
    def list_pending_variant_merges(self, owner_id: str) -> tuple[SkillVariantMergeRecord, ...]: ...


def merge_record_to_proposal(row: SkillVariantMergeRecord) -> VariantMergeProposal:
    merged_res = resources_from_json(row.merged_resources_json)
    lineage_raw = json.loads(row.merged_lineage_json)
    status: Literal["pending_review", "approved", "rejected"] = (
        "approved" if row.status == "approved" else "rejected" if row.status == "rejected" else "pending_review"
    )
    return VariantMergeProposal(
        proposal_id=row.proposal_id,
        owner_id=row.owner_id,
        group_id=row.group_id,
        source_variant_a=row.source_a_ref,
        source_variant_b=row.source_b_ref,
        new_skill_id=row.new_skill_id,
        new_variant_id=row.new_variant_id,
        merged_resources=merged_res,
        merged_ref_digest=row.merged_ref_digest,
        closure_resource_digests=compute_skill_closure_digests(merged_res),
        diff_vs_a=row.diff_vs_a,
        diff_vs_b=row.diff_vs_b,
        merged_lineage=frozenset((str(it["kind"]), str(it["id"])) for it in lineage_raw),
        status=status,
    )


def merge_proposal_view(store_id: str, row: SkillVariantMergeRecord) -> dict[str, JsonValue]:
    prop = merge_record_to_proposal(row)
    sample = build_variant_merge_approval_message(
        store_id, prop, trust_generation=1, nonce="challenge-placeholder", expires_at=_PLACEHOLDER_EXPIRY
    )
    return {
        "proposal_id": f"skill_promote.merge.{row.proposal_id}",
        "kind": "skill_promote_merge",
        "owner_id": row.owner_id,
        "status": row.status,
        "subject_id": sample.subject_id,
        "subject_revision": 1,
        "risk_level": sample.risk_level.value,
        "group_id": row.group_id,
        "new_skill_id": row.new_skill_id,
        "new_variant_id": row.new_variant_id,
        "proposal_digest": row.proposal_digest,
        "diff_vs_a": row.diff_vs_a,
        "diff_vs_b": row.diff_vs_b,
        "merged_lineage": list(lineage_to_json(prop.merged_lineage)),
        "resource_digests": [{"name": d.name, "digest": d.digest} for d in sample.resource_digests],
    }


def _parse_ref(raw: JsonValue) -> SkillRef:
    if not isinstance(raw, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_ref")
    return SkillRef.from_dict(raw)


def _parse_resource_digests(raw: JsonValue) -> tuple[ResourceDigest, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource_digests")
    seen: set[str] = set()
    out: list[ResourceDigest] = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource_digest entry")
        name = validate_promotion_resource_name(item.get("name"))
        if name in seen:
            raise BrainError(ErrorCode.INVALID_INPUT, "duplicate resource name")
        seen.add(name)
        dig = item.get("digest")
        if not isinstance(dig, str) or not dig:
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid resource_digest entry")
        out.append(ResourceDigest(name=name, digest=dig))
    return tuple(out)


def _require_non_bool_int(val: object, *, label: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {label}: expected int")
    return val


def _require_str(raw: Mapping[str, JsonValue], key: str) -> str:
    val = raw.get(key)
    if not isinstance(val, str) or not val:
        raise BrainError(ErrorCode.INVALID_INPUT, f"invalid {key}: expected non-empty str")
    return val


def manifest_from_payload(store_id: str, owner_id: str, payload: Mapping[str, JsonValue]) -> CanonicalPromotionManifest:
    if "owner_id" in payload and _require_str(payload, "owner_id") != owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "manifest owner_id mismatch")
    resolved_store_id = _require_str(payload, "store_id") if "store_id" in payload else store_id
    if not isinstance(resolved_store_id, str) or not resolved_store_id:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid store_id: expected non-empty str")
    if "target_scope" in payload and payload.get("target_scope") != "owner":
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid_target_scope")
    raw_items = payload.get("items")
    if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)) or not raw_items:
        raise BrainError(ErrorCode.INVALID_INPUT, "manifest requires non-empty items")
    items: list[CanonicalPromotionItem] = []
    for raw in raw_items:
        if not isinstance(raw, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid manifest item")
        exp = raw.get("expected_owner_head_ref")
        items.append(
            CanonicalPromotionItem(
                skill_ref=_parse_ref(raw.get("skill_ref")),
                group_id=_require_str(raw, "group_id"),
                variant_id=_require_str(raw, "variant_id"),
                expected_owner_head_ref=None if exp is None else _parse_ref(exp),
                closure_resource_digests=_parse_resource_digests(raw.get("closure_resource_digests")),
            )
        )
    src_repo = _require_str(payload, "source_repo_id")
    if src_repo.startswith("__"):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid source_repo_id")
    return CanonicalPromotionManifest(
        schema_version=_require_non_bool_int(payload.get("schema_version", 1), label="schema_version"),
        store_id=resolved_store_id, owner_id=owner_id, source_repo_id=src_repo,
        target_scope="owner", items=tuple(items),
    )


def default_proposal_from_payload(owner_id: str, payload: Mapping[str, JsonValue]) -> DefaultSwitchProposal:
    if "owner_id" in payload and _require_str(payload, "owner_id") != owner_id:
        raise BrainError(ErrorCode.IDENTITY_MISMATCH, "proposal owner_id mismatch")
    raw_cfg = payload.get("threshold_config")
    cfg = DefaultThresholdConfig()
    if isinstance(raw_cfg, Mapping):
        req_rate = raw_cfg.get("require_non_inferior_success_rate", cfg.require_non_inferior_success_rate)
        if not isinstance(req_rate, bool):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid require_non_inferior_success_rate: expected bool")
        cfg = DefaultThresholdConfig(
            min_read_acks=_require_non_bool_int(
                raw_cfg.get("min_read_acks", cfg.min_read_acks), label="min_read_acks"
            ),
            min_distinct_repos=_require_non_bool_int(
                raw_cfg.get("min_distinct_repos", cfg.min_distinct_repos), label="min_distinct_repos"
            ),
            min_distinct_tasks_single_repo=_require_non_bool_int(
                raw_cfg.get("min_distinct_tasks_single_repo", cfg.min_distinct_tasks_single_repo),
                label="min_distinct_tasks_single_repo",
            ),
            require_non_inferior_success_rate=req_rate,
        )
    raw_cur_ref = payload.get("current_default_ref")
    raw_cur_var = payload.get("current_default_variant")
    if raw_cur_var is not None and not isinstance(raw_cur_var, str):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid current_default_variant")
    return DefaultSwitchProposal(
        proposal_id=_require_str(payload, "proposal_id"),
        owner_id=owner_id,
        group_id=_require_str(payload, "group_id"),
        current_default_variant=raw_cur_var,
        current_default_ref=None if raw_cur_ref is None else _parse_ref(raw_cur_ref),
        candidate_variant=_require_str(payload, "candidate_variant"),
        candidate_ref=_parse_ref(payload.get("candidate_ref")),
        candidate_closure_digests=_parse_resource_digests(payload.get("candidate_closure_digests")),
        valid_read_ack_count=_require_non_bool_int(payload.get("valid_read_ack_count"), label="valid_read_ack_count"),
        distinct_repos=_require_non_bool_int(payload.get("distinct_repos"), label="distinct_repos"),
        distinct_tasks=_require_non_bool_int(payload.get("distinct_tasks"), label="distinct_tasks"),
        candidate_succeeded_count=_require_non_bool_int(
            payload.get("candidate_succeeded_count"), label="candidate_succeeded_count"
        ),
        candidate_total_count=_require_non_bool_int(
            payload.get("candidate_total_count"), label="candidate_total_count"
        ),
        default_succeeded_count=_require_non_bool_int(
            payload.get("default_succeeded_count"), label="default_succeeded_count"
        ),
        default_total_count=_require_non_bool_int(payload.get("default_total_count"), label="default_total_count"),
        threshold_config=cfg,
    )


def _promotion_risk_resources(skills: PromotionOperatorDepsPort, refs: Sequence[SkillRef]) -> tuple[RiskResource, ...]:
    now, hi = datetime.now(UTC), (RiskResource("c6", executable=True),)
    for ref in refs:
        rev = skills.read_revision_by_ref(ref)
        if rev is None or rev.high_risk or any(m.executable for m in rev.resources):
            return hi
        try:
            md_bytes, res_bytes = skills.read_revision_content(ref, now=now, include_resources=True)
        except BrainError:
            return hi
        if any(m.relpath not in res_bytes for m in rev.resources):
            return hi
        res_in = tuple((m.relpath, res_bytes[m.relpath], m.executable) for m in rev.resources)
        if any(assess_promotion_risk(md_bytes.decode("utf-8", errors="replace"), res_in)):
            return hi
    return (RiskResource("c6"),)


def prepare_promotion_view_op(
    store_id: str, skills: PromotionOperatorDepsPort, *, proposal_ref: str, owner_id: str,
    payload: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue] | None:
    if proposal_ref.startswith("skill_promote.merge."):
        pid = proposal_ref[len("skill_promote.merge.") :]
        row = skills.read_variant_merge(pid)
        return None if row is None or row.owner_id != owner_id else merge_proposal_view(store_id, row)
    if proposal_ref.startswith("skill_promote.batch."):
        expected_dig = proposal_ref[len("skill_promote.batch.") :]
        if payload is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "batch promotion requires manifest payload")
        manifest = manifest_from_payload(store_id, owner_id, payload)
        if manifest.manifest_digest() != expected_dig:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "manifest_digest mismatch for proposal_id")
        risk_res = _promotion_risk_resources(skills, [it.skill_ref for it in manifest.items])
        sample = build_promotion_approval_message(
            manifest, trust_generation=1, nonce="challenge-placeholder",
            expires_at=_PLACEHOLDER_EXPIRY, risk_resources=risk_res,
        )
        dec = skills.read_batch_promotion_decision(owner_id=owner_id, manifest_digest=expected_dig)
        b_status = "committed" if dec == "approved" else "rejected" if dec == "rejected" else "pending_review"
        return {
            "proposal_id": proposal_ref, "kind": "skill_promote_batch", "owner_id": owner_id, "status": b_status,
            "subject_id": sample.subject_id, "subject_revision": 1, "risk_level": sample.risk_level.value,
            "resource_digests": [{"name": d.name, "digest": d.digest} for d in sample.resource_digests],
        }
    if proposal_ref.startswith("skill_promote.default."):
        expected_dig = proposal_ref[len("skill_promote.default.") :]
        if payload is None:
            raise BrainError(ErrorCode.INVALID_INPUT, "default switch requires proposal payload")
        prop = default_proposal_from_payload(owner_id, payload)
        if prop.proposal_digest() != expected_dig:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "default proposal digest mismatch for proposal_id")
        sample = build_default_switch_approval_message(
            store_id, prop, trust_generation=1, nonce="challenge-placeholder", expires_at=_PLACEHOLDER_EXPIRY
        )
        d_risk = classify_proposal_risk(_promotion_risk_resources(skills, (prop.candidate_ref,))).value
        if skills.is_default_proposal_rejected(owner_id=owner_id, proposal_digest=expected_dig):
            d_status = "rejected"
        else:
            existing_def = skills.read_default_proposal(prop.proposal_id, owner_id=owner_id)
            d_status = (
                existing_def.status
                if existing_def is not None and existing_def.proposal_digest == expected_dig
                else "pending_review"
            )
        return {
            "proposal_id": proposal_ref, "kind": "skill_promote_default", "owner_id": owner_id, "status": d_status,
            "subject_id": sample.subject_id, "subject_revision": 1, "risk_level": d_risk,
            "resource_digests": [{"name": d.name, "digest": d.digest} for d in sample.resource_digests],
        }
    return None


def commit_operator_promotion_op(
    store: StoreTxRunnerPort, skills: PromotionOperatorDepsPort, policy: PolicyBatchAuthorityPort, *,
    proposal_ref: str, owner_id: str, actor: Principal, approval: ApprovalMessage, signer_id: str,
    channel: ApprovalChannel, payload: Mapping[str, JsonValue], now: datetime, privacy: PrivacyFilter,
    restrictions: SourceRestrictionsCheckPort | None, default_threshold_policy: DefaultThresholdConfig,
    new_sign_count: int | None = None, ssh_verifier: SshApprovalVerifierPort | None = None,
    verified_proof: object | None = None, reject: bool = False,
) -> dict[str, JsonValue]:
    if actor.harness_id != CLI_HARNESS_ID or actor.owner_id != owner_id:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "only owner CLI principal may commit promotions")
    if verified_proof is not None and type(verified_proof) is not VerifiedOperatorPromotionProof:
        raise BrainError(ErrorCode.UNAUTHENTICATED, "invalid_approval_signature: forged operator proof")
    op_proof = verified_proof if type(verified_proof) is VerifiedOperatorPromotionProof else None
    cas_store, var_policy = cast(StoreCasTxPort, store), cast(PolicyVariantAuthorityPort, policy)
    if reject:
        return _commit_operator_reject(
            store, cas_store, skills, var_policy, policy, proposal_ref=proposal_ref, owner_id=owner_id, actor=actor,
            approval=approval, signer_id=signer_id, channel=channel, payload=payload, now=now,
            new_sign_count=new_sign_count, ssh_verifier=ssh_verifier, op_proof=op_proof,
        )
    if proposal_ref.startswith("skill_promote.merge."):
        pid = proposal_ref[len("skill_promote.merge.") :]
        rev = approve_variant_merge_op(
            cas_store, skills, var_policy, actor=actor, proposal_id=pid, approval=approval, signer_id=signer_id,
            channel=channel, signature=None, ssh_verifier=ssh_verifier, now=now, privacy=privacy,
            restrictions=restrictions, new_sign_count=new_sign_count, operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "approved", "skill_ref": rev.ref.to_dict()}}
    if proposal_ref.startswith("skill_promote.batch."):
        manifest = manifest_from_payload(store.store_id, owner_id, payload)
        grant, promoted_refs = commit_batch_promotion_op(
            store, skills, policy, actor=actor, manifest=manifest, approval=approval, signer_id=signer_id,
            channel=channel, signature=None, ssh_verifier=ssh_verifier, now=now, privacy=privacy,
            restrictions=restrictions, new_sign_count=new_sign_count, operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "committed", "grant_id": grant.grant_id,
                             "promoted_refs": [r.to_dict() for r in promoted_refs]}}
    if proposal_ref.startswith("skill_promote.default."):
        prop = default_proposal_from_payload(owner_id, payload)
        new_def = apply_default_switch_op(
            cas_store, skills, var_policy, actor=actor, proposal=prop, approval=approval, signer_id=signer_id,
            channel=channel, signature=None, ssh_verifier=ssh_verifier, store_policy=default_threshold_policy,
            now=now, privacy=privacy, restrictions=restrictions, new_sign_count=new_sign_count,
            operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "approved", "default_variant": new_def}}
    raise BrainError(ErrorCode.NOT_FOUND, "unknown promotion proposal")


def _commit_operator_reject(
    store: StoreTxRunnerPort, cas_store: StoreCasTxPort, skills: PromotionOperatorDepsPort,
    var_policy: PolicyVariantAuthorityPort, policy: PolicyBatchAuthorityPort, *, proposal_ref: str,
    owner_id: str, actor: Principal, approval: ApprovalMessage, signer_id: str, channel: ApprovalChannel,
    payload: Mapping[str, JsonValue], now: datetime, new_sign_count: int | None,
    ssh_verifier: SshApprovalVerifierPort | None, op_proof: VerifiedOperatorPromotionProof | None,
) -> dict[str, JsonValue]:
    if proposal_ref.startswith("skill_promote.merge."):
        reject_variant_merge_op(
            cas_store, skills, var_policy, actor=actor, proposal_id=proposal_ref[len("skill_promote.merge.") :],
            approval=approval, signer_id=signer_id, channel=channel, signature=None, ssh_verifier=ssh_verifier,
            now=now, new_sign_count=new_sign_count, operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "rejected"}}
    if proposal_ref.startswith("skill_promote.batch."):
        manifest = manifest_from_payload(store.store_id, owner_id, payload)
        reject_batch_promotion_op(
            store, skills, policy, actor=actor, manifest=manifest,
            expected_digest=proposal_ref[len("skill_promote.batch.") :], approval=approval, signer_id=signer_id,
            channel=channel, signature=None, ssh_verifier=ssh_verifier, now=now, new_sign_count=new_sign_count,
            operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "rejected"}}
    if proposal_ref.startswith("skill_promote.default."):
        prop = default_proposal_from_payload(owner_id, payload)
        reject_default_switch_op(
            cas_store, skills, var_policy, actor=actor, proposal=prop,
            expected_digest=proposal_ref[len("skill_promote.default.") :], approval=approval, signer_id=signer_id,
            channel=channel, signature=None, ssh_verifier=ssh_verifier, now=now, new_sign_count=new_sign_count,
            operator_proof=op_proof,
        )
        return {"proposal": {"proposal_id": proposal_ref, "status": "rejected"}}
    raise BrainError(ErrorCode.NOT_FOUND, "unknown promotion proposal")


def is_pinned_dormant_eligible(
    skills: SkillStorePort,
    policy: SkillPolicyPort,
    *,
    rev: SkillRevisionView,
    owner_id: str,
    repo_id: str,
    harness_id: str,
) -> bool:
    """Return True iff ``rev`` is a non-blocked dormant variant explicitly pinned by ``repo_id``."""
    if rev.status is not SkillStatus.DORMANT:
        return False
    pin = skills.get_pin(repo_id=repo_id, family_id=rev.family_id)
    if pin is None or pin.ref != rev.ref:
        return False
    if not is_readable_in_scope(
        skill_scope=rev.scope, skill_owner_id=rev.owner_id, skill_repo_id=rev.repo_key,
        caller_owner_id=owner_id, caller_repo_id=repo_id,
    ):
        return False
    dormant_getter = getattr(skills, "list_dormant_states", None)
    if not callable(dormant_getter):
        return False
    dorm_states = dormant_getter(owner_id)
    if not isinstance(dorm_states, Sequence) or not any(
        getattr(d, "group_id", None) == rev.family_id
        and getattr(d, "variant_key", None) == rev.variant_key
        and getattr(d, "status", None) == "dormant"
        for d in dorm_states
    ):
        return False
    if _rev_revoked(rev, policy) or _rev_quarantined(rev, policy):
        return False
    if callable(getattr(skills, "skill_lineage_sources", None)) and callable(
        getattr(skills, "resolve_skill_source_for_egress", None)
    ):
        if has_restricted_skill_lineage(
            cast(PromotionStoreReadPort, skills), rev.ref, policy=cast(PromotionPolicyReadPort, policy)
        ):
            return False
    return frozenset(rev.capabilities).issubset(harness_capabilities_for(harness_id))


def augment_nomination_with_pinned_dormant(
    res: SkillNominationResult, *, skills: SkillStorePort, policy: SkillPolicyPort,
    owner_id: str, repo_id: str, harness_id: str, description: str, context_budget_tokens: int,
) -> SkillNominationResult:
    if res.dr_blocked:
        return res
    pins = skills.list_pins_for_repo(repo_id=repo_id)
    if not pins:
        return res
    selected = list(res.selected_revisions)
    wire = list(res.wire_items)
    already = {r.ref for r in selected}
    used_tokens = sum(utf8_byte_v1_tokens(len(canonical_json(item))) for item in wire)
    q_tokens = {tok.casefold() for tok in description.split() if len(tok) >= 2}
    has_query = bool(description.strip())

    for fam in sorted(pins):
        pinned_ref = pins[fam]
        if pinned_ref in already:
            continue
        rev = skills.read_revision_by_ref(pinned_ref)
        if rev is None or not is_pinned_dormant_eligible(
            skills, policy, rev=rev, owner_id=owner_id, repo_id=repo_id, harness_id=harness_id
        ):
            continue
        if has_query:
            doc = f"{rev.title} {rev.l0_summary} {' '.join(rev.tags)}".casefold()
            if not q_tokens or not any(tok in doc for tok in q_tokens):
                continue
        item_wire = revision_to_l0_wire(rev)
        cost = utf8_byte_v1_tokens(len(canonical_json(item_wire)))
        if used_tokens + cost > context_budget_tokens:
            continue
        used_tokens += cost
        selected.append(rev)
        wire.append(item_wire)
    return replace(res, selected_revisions=tuple(selected), wire_items=tuple(wire))


def record_work_delivery_with_dormant_pins(
    *, skills: SkillStorePort, policy: SkillPolicyPort, tx: KernelTx, delivery_id: str, task_id: str,
    owner_id: str, repo_id: str, checkout_id: str, principal: Principal, query_text: str,
    selected_revisions: Sequence[SkillRevisionView], now: datetime,
) -> None:
    def _eligibility(
        s: SkillStorePort,
        p: SkillPolicyPort,
        *,
        rev: SkillRevisionView,
        repo_id: str,
        owner_id: str,
        harness_id: str,
        is_head: bool | None = None,
        pin_ref: SkillRef | None = None,
        pin_loaded: bool = False,
    ) -> str | None:
        reason = _delivery_eligibility_reason(
            s, p, rev=rev, repo_id=repo_id, owner_id=owner_id, harness_id=harness_id,
            is_head=is_head, pin_ref=pin_ref, pin_loaded=pin_loaded,
        )
        if reason == "not_eligible" and is_pinned_dormant_eligible(
            s, p, rev=rev, owner_id=owner_id, repo_id=repo_id, harness_id=harness_id
        ):
            return None
        return reason

    record_work_delivery_skills_tx(
        skills=skills, policy=policy, tx=tx, delivery_id=delivery_id, task_id=task_id, owner_id=owner_id,
        repo_id=repo_id, checkout_id=checkout_id, principal=principal, query_text=query_text,
        selected_revisions=selected_revisions, eligibility_fn=_eligibility,
        is_blocked_fn=lambda r, p: _rev_revoked(r, p) or _rev_quarantined(r, p), now=now,
    )


def render_pinned_dormant_artifact_ok(
    *, skills: SkillStorePort, policy: SkillPolicyPort, clock: Clock, result_id: str, principal: Principal,
) -> dict[str, JsonValue] | None:
    rec = skills.read_skill_get_result(result_id, owner_id=principal.owner_id)
    if rec is None or rec.principal_id != principal.principal_id or rec.read_mode != "delivery" or rec.status != "ok":
        return None
    if policy.is_skill_serving_blocked_by_dr_lock(skills.current_restore_epoch()):
        return None
    rev = skills.read_revision_by_ref(rec.ref)
    if rev is None or not is_pinned_dormant_eligible(
        skills, policy, rev=rev, owner_id=principal.owner_id, repo_id=rec.repo_id, harness_id=principal.harness_id
    ):
        return None
    if rec.level == "L0":
        resources: list[JsonValue] = [encode_artifact_resource("skill_l0", rev.l0_summary.encode("utf-8"))]
    elif rec.level == "L1":
        skill_md_bytes, _ = skills.read_revision_content(rec.ref, now=clock.now(), include_resources=False)
        resources = [encode_artifact_resource("SKILL.md", skill_md_bytes)]
    else:
        skill_md_bytes, res_bytes = skills.read_revision_content(rec.ref, now=clock.now(), include_resources=True)
        resources = [encode_artifact_resource("SKILL.md", skill_md_bytes)]
        for relpath in sorted(res_bytes):
            resources.append(encode_artifact_resource(relpath, res_bytes[relpath]))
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


def dormant_pin_degraded_codes(
    *, skills: SkillStorePort, policy: SkillPolicyPort, delivery_id: str, owner_id: str, repo_id: str
) -> tuple[str, ...]:
    """Return ``('pinned_variant_dormant',)`` if delivered or repo-pinned skills include a dormant pin."""
    def _live_dormant(rev: SkillRevisionView | None) -> bool:
        return (
            rev is not None and rev.owner_id == owner_id and rev.status is SkillStatus.DORMANT
            and not (_rev_revoked(rev, policy) or _rev_quarantined(rev, policy))
        )

    if any(_live_dormant(r) for r in skills.read_delivered_skill_items(delivery_id, owner_id=owner_id)):
        return ("pinned_variant_dormant",)
    pinned = (skills.read_revision_by_ref(ref) for ref in skills.list_pins_for_repo(repo_id=repo_id).values())
    return ("pinned_variant_dormant",) if any(_live_dormant(r) for r in pinned) else ()


def apply_pinned_dormant_get_artifact(
    *, skills: SkillStorePort, tx: KernelTx, result_id: str, task_id: str, delivery_id: str,
    owner_id: str, repo_id: str, principal_id: str, ref: SkillRef, level: str, now: datetime,
) -> StoredResult:
    skills.tx_record_skill_get_result(
        tx, result_id=result_id, task_id=task_id, delivery_id=delivery_id, owner_id=owner_id,
        repo_id=repo_id, principal_id=principal_id, ref=ref, level=level, read_mode="delivery",
        status="ok", reason=None, now=now,
    )
    return StoredResult(
        result_id=result_id, assignment_id=None,
        refs=(ObjectRef(kind="skill_artifact_result", id=result_id, revision=ref.revision, digest=ref.digest),),
    )
