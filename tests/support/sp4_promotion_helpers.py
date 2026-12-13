"""Shared helpers and cached dataset builders for SP4-4 skill promotion integration suites."""

from __future__ import annotations

import base64
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Literal

from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RiskResource,
    classify_proposal_risk,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.kernel import CallContext, Identity, Principal, PrivateRequestAuth, RepoPolicy
from superbrain.core.wire import SCHEMA_VERSION, normalize_call
from tests.support.sp4_promotion_fixtures import (
    DEFAULT_MIN_READ_ACKS,
    CanonicalPromotionManifest,
    DatasetRefs,
    DefaultSwitchProposal,
    DefaultThresholdConfig,
    EvidenceRecord,
    FixturePromotionStore,
    SkillPinRecord,
    SkillRef,
    SkillResource,
    SkillScope,
    SkillStatus,
    SkillUsageEvent,
    SkillVersionRecord,
    VariantMergeProposal,
    build_batch_promotion_manifest,
    build_default_switch_approval_message,
    build_promotion_approval_message,
    build_repo_xy_batch_dataset,
    build_variant_merge_approval_message,
    clone_cached_promotion_dataset,
    compute_skill_version_digest,
    sign_approval_message,
)


def _issue_challenge_nonce(
    store: FixturePromotionStore,
    *,
    action: ApprovalAction,
    subject_id: str,
    now: datetime,
    ttl: timedelta,
    issue_nonce: bool,
    nonce_override: str | None,
) -> tuple[str, datetime]:
    if issue_nonce and nonce_override is None:
        issued = store.issue_nonce(
            action=action,
            subject_id=subject_id,
            risk_level=classify_proposal_risk((RiskResource("c6"),)),
            now=now,
            ttl=ttl,
        )
        return issued.nonce, issued.expires_at
    return nonce_override or "unissued-nonce-001", now + ttl


def _signed_batch(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    records: tuple[SkillVersionRecord, ...],
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    expected_owner_heads: dict[tuple[str, str], SkillRef | None] | None = None,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
    source_repo_id: str | None = None,
) -> tuple[CanonicalPromotionManifest, bytes, ApprovalMessage]:
    cur_now = now or store.now
    manifest = build_batch_promotion_manifest(
        store_id=refs.store_id,
        owner_id=refs.owner_id,
        source_repo_id=source_repo_id or refs.repo_x,
        records=records,
        expected_owner_heads=expected_owner_heads,
    )
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or manifest.manifest_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_promotion_approval_message(
        manifest,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    sig = sign_approval_message(msg, refs.signer_key)
    return manifest, sig, msg


def _signed_merge(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    proposal: VariantMergeProposal,
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
) -> tuple[bytes, ApprovalMessage]:
    cur_now = now or store.now
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or proposal.proposal_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_variant_merge_approval_message(
        refs.store_id,
        proposal,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    return sign_approval_message(msg, refs.signer_key), msg


def _signed_default_switch(
    store: FixturePromotionStore,
    refs: DatasetRefs,
    proposal: DefaultSwitchProposal,
    *,
    now: datetime | None = None,
    ttl: timedelta = timedelta(minutes=10),
    action: ApprovalAction = ApprovalAction.SKILL_PROMOTE,
    risk_policy_version: int = RISK_POLICY_VERSION,
    subject_revision: int = 1,
    issue_nonce: bool = True,
    nonce_override: str | None = None,
    nonce_subject_override: str | None = None,
) -> tuple[bytes, ApprovalMessage]:
    cur_now = now or store.now
    nonce_val, expires_at = _issue_challenge_nonce(
        store,
        action=action,
        subject_id=nonce_subject_override or proposal.proposal_digest(),
        now=cur_now,
        ttl=ttl,
        issue_nonce=issue_nonce,
        nonce_override=nonce_override,
    )
    msg = build_default_switch_approval_message(
        refs.store_id,
        proposal,
        trust_generation=store.trust_generation,
        nonce=nonce_val,
        expires_at=expires_at,
        action=action,
        risk_policy_version=risk_policy_version,
        subject_revision=subject_revision,
    )
    return sign_approval_message(msg, refs.signer_key), msg


def _seed_deploy_merge_fixture() -> tuple[
    FixturePromotionStore, tuple[DatasetRefs, SkillVersionRecord, SkillVersionRecord]
]:
    store, refs = build_repo_xy_batch_dataset()
    ev_var_a = EvidenceRecord("ev-var-a", refs.owner_id, refs.repo_x, "evidence", b"EVID_A", digest_bytes(b"EVID_A"))
    ev_var_b = EvidenceRecord("ev-var-b", refs.owner_id, refs.repo_y, "evidence", b"EVID_B", digest_bytes(b"EVID_B"))
    store.add_evidence(ev_var_a)
    store.add_evidence(ev_var_b)
    # Disable egress on repo_y to verify taint lineage union inheritance (§20 case 97)
    store.repo_policies[refs.repo_y] = RepoPolicy(refs.repo_y, refs.owner_id, provider_egress_enabled=False)

    res_a = (SkillResource("SKILL.md", b"# Deploy\nApproach A: use blue-green.\nVerify healthcheck.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Deploy\nApproach B: use canary 10%.\nVerify metrics.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-deploy-a", 1, 1, compute_skill_version_digest("skill-deploy-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-deploy",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset({ev_var_a.to_lineage_ref()}),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-deploy-b", 1, 1, compute_skill_version_digest("skill-deploy-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-deploy",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset({ev_var_b.to_lineage_ref()}),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-deploy", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-deploy", var_a.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_y, "grp-deploy", var_b.ref))
    return store, (refs, var_a, var_b)


def _setup_deploy_merge_fixture() -> tuple[
    FixturePromotionStore, DatasetRefs, SkillVersionRecord, SkillVersionRecord
]:
    store, (refs, var_a, var_b) = clone_cached_promotion_dataset(("deploy_merge",), _seed_deploy_merge_fixture)
    return store, refs, var_a, var_b


def _record_delivery_usage(
    store: FixturePromotionStore,
    principal: Principal,
    repo_id: str,
    rec: SkillVersionRecord,
    *,
    event_id: str,
    task_id: str,
    observed_at: datetime,
    has_read_ack: bool,
    task_succeeded: bool,
    served_receipt_id: str | None = None,
    read_ack_id: str | None = None,
    expect_status: str = "ok",
) -> tuple[str, str]:
    """Issue a real Delivery, verify get_artifact status, and record the resulting usage event."""
    dlv_id = store.create_delivery(principal, repo_id, task_id, (rec.ref,))
    read_res = store.get_artifact(
        principal, repo_id, rec.ref, delivery_id=dlv_id, task_id=task_id, now=observed_at
    )
    assert read_res.status == expect_status
    actual_receipt_id = (
        read_res.served_receipt_id
        if read_res.served_receipt_id is not None
        else (served_receipt_id or "refused-receipt")
    )
    store.record_usage(
        SkillUsageEvent(
            event_id=event_id,
            owner_id=rec.owner_id,
            repo_id=repo_id,
            task_id=task_id,
            group_id=rec.group_id,
            variant_id=rec.variant_id,
            skill_ref=rec.ref,
            channel="mcp_delivery",
            has_served_receipt=True,
            has_read_ack=has_read_ack,
            task_succeeded=task_succeeded,
            observed_at=observed_at,
            served_receipt_id=actual_receipt_id,
            read_ack_id=read_ack_id,
            delivery_id=dlv_id,
            principal_id=principal.principal_id,
        ),
        principal=principal,
    )
    return dlv_id, actual_receipt_id


def _seed_default_group_with_evidence(
    threshold_n: int, ack_count: int
) -> tuple[FixturePromotionStore, tuple[DatasetRefs, SkillVersionRecord, SkillVersionRecord]]:
    store, refs = build_repo_xy_batch_dataset()
    principal_z = Principal("p-z-codex", refs.owner_id, "codex", "mac-z-def")
    principal_cand1 = Principal("p-cand-1", refs.owner_id, "codex", "mac-cand-1")
    principal_cand2 = Principal("p-cand-2", refs.owner_id, "codex", "mac-cand-2")
    store.register_repo(
        RepoPolicy("repo-z", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_z,),
        checkout_ids=("chk-z-def",),
    )
    store.register_repo(
        RepoPolicy("repo-cand-1", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_cand1,),
        checkout_ids=("chk-cand-1",),
    )
    store.register_repo(
        RepoPolicy("repo-cand-2", refs.owner_id, provider_egress_enabled=True),
        principals=(principal_cand2,),
        checkout_ids=("chk-cand-2",),
    )
    res_a = (SkillResource("SKILL.md", b"# Default A\nClean.\n"),)
    res_b = (SkillResource("SKILL.md", b"# Candidate B\nClean.\n"),)
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-def-a", 1, 1, compute_skill_version_digest("skill-def-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-def",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-def-b", 1, 1, compute_skill_version_digest("skill-def-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-def",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-def", "var-a")
    store.set_pin(SkillPinRecord(refs.owner_id, refs.repo_x, "grp-def", var_a.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-cand-1", "grp-def", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-cand-2", "grp-def", var_b.ref))

    for i in range(2):
        _record_delivery_usage(
            store,
            refs.principal_x if i == 0 else refs.principal_y,
            refs.repo_x if i == 0 else refs.repo_y,
            var_a,
            event_id=f"u-def-{i}",
            task_id=f"task-def-{i}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-def-{i}",
            read_ack_id=f"ack-def-{i}",
        )

    for j in range(threshold_n):
        _record_delivery_usage(
            store,
            principal_cand1,
            "repo-cand-1",
            var_b,
            event_id=f"u-served-only-{j}",
            task_id=f"task-noise-s-{j}",
            observed_at=store.now,
            has_read_ack=False,
            task_succeeded=True,
            served_receipt_id=f"sr-noise-{j}",
        )
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-local-{j}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_x,
                task_id=f"task-noise-l-{j}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="local_file",
                has_served_receipt=False,
                has_read_ack=False,
                task_succeeded=True,
                observed_at=store.now,
            )
        )
        assert store.get_artifact(refs.principal_y, refs.repo_y, var_b.ref).read_mode == "explicit"
        store.record_usage(
            SkillUsageEvent(
                event_id=f"u-explicit-{j}",
                owner_id=refs.owner_id,
                repo_id=refs.repo_y,
                task_id=f"task-noise-e-{j}",
                group_id="grp-def",
                variant_id="var-b",
                skill_ref=var_b.ref,
                channel="mcp_explicit",
                has_served_receipt=True,
                has_read_ack=True,
                task_succeeded=True,
                observed_at=store.now,
                served_receipt_id=f"sr-exp-{j}",
                read_ack_id=f"ack-exp-{j}",
                principal_id=refs.principal_y.principal_id,
            ),
            principal=refs.principal_y,
        )

    # Round-6 F1: var_b ReadAcks come from pinned candidate-consumer repos so repo-y stays unpinned
    for k in range(ack_count):
        _record_delivery_usage(
            store,
            principal_cand1 if k % 2 == 0 else principal_cand2,
            "repo-cand-1" if k % 2 == 0 else "repo-cand-2",
            var_b,
            event_id=f"u-ack-{k}",
            task_id=f"task-cand-{k}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-cand-{k}",
            read_ack_id=f"ack-cand-{k}",
        )
    return store, (refs, var_a, var_b)


def _setup_default_group_with_evidence(
    threshold_n: int, ack_count: int
) -> tuple[FixturePromotionStore, DatasetRefs, SkillVersionRecord, SkillVersionRecord]:
    store, (refs, var_a, var_b) = clone_cached_promotion_dataset(
        ("default_group", int(threshold_n), int(ack_count)),
        lambda: _seed_default_group_with_evidence(threshold_n, ack_count),
    )
    return store, refs, var_a, var_b


def _run_clean_content_through_gate(
    gate: Literal["batch", "merge", "default_switch"],
    body: bytes,
    suffix: str,
    *,
    use_batch_ack_seed: bool = False,
) -> None:
    """Verify clean skill resources commit successfully through the requested gate."""
    if gate == "batch":
        store, refs = build_repo_xy_batch_dataset()
        rel_res = (
            refs.beta_v1.resources[0],
            refs.beta_v1.resources[1],
            SkillResource("examples.md", body),
        )
        rel_beta = replace(
            refs.beta_v1,
            ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", rel_res)),
            resources=rel_res,
        )
        del store.skills[refs.beta_v1.ref]
        store.add_skill(rel_beta, set_project_head=True)
        manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, rel_beta))
        b_res = store.commit_batch_promotion(
            refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now
        )
        assert rel_beta.ref in b_res.promoted_refs
        return

    if gate == "merge":
        m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
        prop = m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id=f"merge-clean-{suffix}",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id=f"skill-deploy-{suffix}",
            new_variant_id=f"var-{suffix}",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean merged guide.\n"),
                SkillResource("examples.md", body),
            ),
        )
        m_sig, m_msg = _signed_merge(m_store, m_refs, prop)
        merged = m_store.approve_variant_merge(
            m_refs.operator_cli, prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
        )
        assert merged.scope is SkillScope.OWNER
        return

    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    d_res = (
        SkillResource("SKILL.md", b"# Clean Def Rel\nClean heading.\n"),
        SkillResource("examples.md", body),
    )
    cand_sid = f"skill-def-{suffix}"
    d_cand = SkillVersionRecord(
        ref=SkillRef(cand_sid, 1, 1, compute_skill_version_digest(cand_sid, d_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id=f"var-{suffix}",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=d_res,
        lineage=frozenset(),
    )
    d_store.add_skill(d_cand, set_project_head=False, set_owner_head=True)
    p_c1 = d_store.registered_principals["p-cand-1"]
    p_c2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", d_cand.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", d_cand.ref))
    if use_batch_ack_seed:
        d_store.seed_admitted_delivery_acks_batch(
            [
                (
                    p_c1 if idx % 2 == 0 else p_c2,
                    "repo-cand-1" if idx % 2 == 0 else "repo-cand-2",
                    d_cand,
                    f"u-clean-{suffix}-{idx}",
                    f"task-clean-{suffix}-{idx}",
                    d_store.now,
                    f"ack-clean-{suffix}-{idx}",
                )
                for idx in range(DEFAULT_MIN_READ_ACKS)
            ]
        )
    else:
        for idx in range(DEFAULT_MIN_READ_ACKS):
            _record_delivery_usage(
                d_store,
                p_c1 if idx % 2 == 0 else p_c2,
                "repo-cand-1" if idx % 2 == 0 else "repo-cand-2",
                d_cand,
                event_id=f"u-clean-{suffix}-{idx}",
                task_id=f"task-clean-{suffix}-{idx}",
                observed_at=d_store.now,
                has_read_ack=True,
                task_succeeded=True,
                read_ack_id=f"ack-clean-{suffix}-{idx}",
            )
    d_ev = d_store.evaluate_default_switch(
        d_refs.owner_id, "grp-def", f"var-{suffix}", config=DefaultThresholdConfig()
    )
    assert d_ev.eligible is True and d_ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, d_ev.proposal)
    assert (
        d_store.apply_default_switch(
            d_refs.operator_cli, d_ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
        == f"var-{suffix}"
    )


def _op_dispatch(
    bridge: Any,
    rt: Any,
    cred: Any,
    tool: str,
    args: dict[str, Any],
    *,
    scope: Any,
) -> dict[str, Any]:
    call = normalize_call(tool, {"schema_version": SCHEMA_VERSION, **args}, cred.principal, selected_scope=scope)
    ctx = CallContext(
        principal=cred.principal,
        identity=Identity(rt.store.store_id, rt.lease.epoch, "c1"),
        deadline_ns=9_999_999_999_999,
        selected_scope=scope,
    )
    auth = PrivateRequestAuth(credential_id=cred.credential_id, principal=cred.principal, token=cred.token)
    res: dict[str, Any] = bridge.dispatch(call, ctx, auth=auth)
    assert res.get("ok") is True, res
    data: dict[str, Any] = res["data"]
    return data


def _op_approve_3phase(
    op_svc: Any,
    cli_actor: Principal,
    *,
    proposal_ref: str,
    signer_id: str,
    signer_key: Any,
    promotion_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    chal_body: dict[str, Any] = {"proposal_id": proposal_ref}
    if promotion_payload is not None:
        chal_body["promotion"] = promotion_payload
    chal_prep = op_svc.prepare_call("/v2/operator/proposal/approve", cli_actor, chal_body)
    assert chal_prep.immediate is not None
    raw_chal = chal_prep.immediate["challenge"]
    assert isinstance(raw_chal, dict)
    chal_msg = ApprovalMessage.from_dict(raw_chal)
    sig = sign_approval_message(chal_msg, signer_key)
    apr_body: dict[str, Any] = {
        "proposal_id": proposal_ref,
        "approval": {
            "message": chal_msg.to_dict(),
            "channel": ApprovalChannel.SSH_KEY.value,
            "signer_id": signer_id,
            "signature": base64.b64encode(sig).decode("ascii"),
        },
    }
    if promotion_payload is not None:
        apr_body["promotion"] = promotion_payload
    pending_prep = op_svc.prepare_call("/v2/operator/proposal/approve", cli_actor, apr_body)
    assert pending_prep.pending is not None
    nsc = op_svc.verify_pending(pending_prep.pending)
    return dict(op_svc.commit_call(pending_prep.pending, new_sign_count=nsc))


def _default_proposal_payload(prop: DefaultSwitchProposal) -> dict[str, Any]:
    return {
        "proposal_id": prop.proposal_id,
        "owner_id": prop.owner_id,
        "group_id": prop.group_id,
        "current_default_variant": prop.current_default_variant,
        "current_default_ref": None if prop.current_default_ref is None else prop.current_default_ref.to_dict(),
        "candidate_variant": prop.candidate_variant,
        "candidate_ref": prop.candidate_ref.to_dict(),
        "candidate_closure_digests": [d.to_dict() for d in prop.candidate_closure_digests],
        "valid_read_ack_count": prop.valid_read_ack_count,
        "distinct_repos": prop.distinct_repos,
        "distinct_tasks": prop.distinct_tasks,
        "candidate_succeeded_count": prop.candidate_succeeded_count,
        "candidate_total_count": prop.candidate_total_count,
        "default_succeeded_count": prop.default_succeeded_count,
        "default_total_count": prop.default_total_count,
        "threshold_config": {
            "min_read_acks": prop.threshold_config.min_read_acks,
            "min_distinct_repos": prop.threshold_config.min_distinct_repos,
            "min_distinct_tasks_single_repo": prop.threshold_config.min_distinct_tasks_single_repo,
            "require_non_inferior_success_rate": prop.threshold_config.require_non_inferior_success_rate,
        },
    }


def _manifest_payload(manifest: CanonicalPromotionManifest) -> dict[str, Any]:
    return {
        "schema_version": manifest.schema_version,
        "store_id": manifest.store_id,
        "owner_id": manifest.owner_id,
        "source_repo_id": manifest.source_repo_id,
        "target_scope": "owner",
        "items": [item.to_dict() for item in manifest.items],
    }


__all__ = [
    "_default_proposal_payload",
    "_issue_challenge_nonce",
    "_manifest_payload",
    "_op_approve_3phase",
    "_op_dispatch",
    "_record_delivery_usage",
    "_run_clean_content_through_gate",
    "_setup_default_group_with_evidence",
    "_setup_deploy_merge_fixture",
    "_signed_batch",
    "_signed_default_switch",
    "_signed_merge",
]
