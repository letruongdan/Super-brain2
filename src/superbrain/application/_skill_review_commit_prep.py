"""Candidate validation, privacy filtering, risk/P1-P5 classification, & staging prep for SP4-3 review commits."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from superbrain.application._skills_activate import apply_skill_privacy_op, guess_mime, inherit_parent_resources
from superbrain.application.privacy import PrivacyFilter, filter_policy_for
from superbrain.core._kernel_skills import extract_sections_strict
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    RepoFlags,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
)
from superbrain.domain.improvement import PreparedReviewJob
from superbrain.domain.improvement.review_output import ParsedReviewOutput
from superbrain.domain.skills.classifier import (
    classify_skill_risk,
    derive_family_id,
    derive_variant_id,
    detect_project_content_p1_p5,
    find_similar_heads,
)
from superbrain.domain.skills.eligibility import is_readable_in_scope
from superbrain.domain.skills.model import (
    MAX_SKILL_MD_BYTES,
    SkillDraft,
    SkillPatch,
    SkillResourceInput,
    compute_skill_closure_digest,
    render_skill_md,
    truncate_l0_summary,
)
from superbrain.ports._skill_ports import SkillRevisionView, SkillStorePort
from superbrain.ports._skill_review_store import (
    ReviewSkillCommitPayload,
    SkillReviewPolicyPort,
    SkillReviewStorePort,
    SkillReviewWindowRow,
)


@dataclass(frozen=True)
class _ExtractedSkillFields:
    family_id: str
    variant_key: str
    base_ref: SkillRef | None
    expected_base_scope: SkillScope | None
    expected_base_repo_key: str | None
    expected_base_variant_key: str | None
    title: str
    when_to_use: str
    procedure: str
    pitfalls: str
    verification: str
    harness_notes: str | None
    tags: tuple[str, ...]
    capabilities: tuple[str, ...]
    resources: tuple[SkillResourceInput, ...]
    client_risk_hint: str | None


def _require_parent_revision(
    skill_store: SkillStorePort,
    policy: SkillReviewPolicyPort,
    *,
    ref: SkillRef,
    owner_id: str,
    repo_id: str,
) -> SkillRevisionView:
    parent = skill_store.read_revision_by_ref(ref)
    if parent is None:
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
    if not is_readable_in_scope(
        skill_scope=parent.scope,
        skill_owner_id=parent.owner_id,
        skill_repo_id=parent.repo_key,
        caller_owner_id=owner_id,
        caller_repo_id=repo_id,
    ):
        raise BrainError(ErrorCode.NOT_FOUND, "skill revision not readable in repo")
    if policy.is_quarantined(parent.ref.digest) or policy.is_quarantined(parent.l1_ref):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "base skill revision is quarantined")
    if parent.status is SkillStatus.DORMANT:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot derive from dormant skill revision")
    if parent.status is not SkillStatus.ACTIVE:
        raise BrainError(ErrorCode.INVALID_INPUT, "base skill revision is not active")
    return parent


def _extract_draft_fields(
    *,
    draft: SkillDraft,
    skill_store: SkillStorePort,
    policy: SkillReviewPolicyPort,
    owner_id: str,
    repo_id: str,
) -> _ExtractedSkillFields:
    family_id = derive_family_id(draft.title)
    variant_key = "default"
    base_ref: SkillRef | None = None
    expected_base_scope: SkillScope | None = None
    expected_base_repo_key: str | None = None
    expected_base_variant_key: str | None = None
    if draft.variant_of is not None:
        parent = _require_parent_revision(
            skill_store, policy, ref=draft.variant_of, owner_id=owner_id, repo_id=repo_id
        )
        family_id = parent.family_id
        variant_key = derive_variant_id(draft.variant_of)
        base_ref = parent.ref
        expected_base_scope = parent.scope
        expected_base_repo_key = parent.repo_key
        expected_base_variant_key = parent.variant_key
    return _ExtractedSkillFields(
        family_id=family_id,
        variant_key=variant_key,
        base_ref=base_ref,
        expected_base_scope=expected_base_scope,
        expected_base_repo_key=expected_base_repo_key,
        expected_base_variant_key=expected_base_variant_key,
        title=draft.title,
        when_to_use=draft.when_to_use,
        procedure=draft.procedure,
        pitfalls=draft.pitfalls,
        verification=draft.verification,
        harness_notes=draft.harness_notes,
        tags=draft.tags,
        capabilities=draft.capabilities,
        resources=draft.resources,
        client_risk_hint=draft.client_risk_hint,
    )


def _extract_patch_fields(
    *,
    patch: SkillPatch,
    skill_store: SkillStorePort,
    policy: SkillReviewPolicyPort,
    owner_id: str,
    repo_id: str,
    now: datetime,
) -> _ExtractedSkillFields:
    parent = _require_parent_revision(
        skill_store, policy, ref=patch.base_ref, owner_id=owner_id, repo_id=repo_id
    )
    md_bytes, parent_res_map = skill_store.read_revision_content(parent.ref, now=now)
    raw_sections: Mapping[str, str | None] | None = parent.sections
    if raw_sections is None:
        all_fields = (
            patch.when_to_use,
            patch.procedure,
            patch.pitfalls,
            patch.verification,
            patch.harness_notes,
        )
        raw_sections = (
            {}
            if all(v is not None for v in all_fields)
            else extract_sections_strict(md_bytes.decode("utf-8"))
        )
    return _ExtractedSkillFields(
        family_id=parent.family_id,
        variant_key=parent.variant_key,
        base_ref=parent.ref,
        expected_base_scope=parent.scope,
        expected_base_repo_key=parent.repo_key,
        expected_base_variant_key=parent.variant_key,
        title=patch.title if patch.title is not None else parent.title,
        when_to_use=patch.when_to_use if patch.when_to_use is not None else str(raw_sections.get("when_to_use") or ""),
        procedure=patch.procedure if patch.procedure is not None else str(raw_sections.get("procedure") or ""),
        pitfalls=patch.pitfalls if patch.pitfalls is not None else str(raw_sections.get("pitfalls") or ""),
        verification=(
            patch.verification if patch.verification is not None else str(raw_sections.get("verification") or "")
        ),
        harness_notes=patch.harness_notes if patch.harness_notes is not None else raw_sections.get("harness_notes"),
        tags=patch.tags if patch.tags is not None else parent.tags,
        capabilities=patch.capabilities if patch.capabilities is not None else parent.capabilities,
        resources=(
            patch.resources
            if patch.resources is not None
            else inherit_parent_resources(parent.resources, parent_res_map)
        ),
        client_risk_hint=patch.client_risk_hint,
    )


def prepare_candidate_commit_payload(
    *,
    parsed: ParsedReviewOutput,
    win: SkillReviewWindowRow,
    prepared_job: PreparedReviewJob,
    skill_store: SkillStorePort,
    review_store: SkillReviewStorePort,
    policy: SkillReviewPolicyPort,
    privacy_filter: PrivacyFilter,
    now: datetime,
) -> tuple[str, ReviewSkillCommitPayload]:
    """Validate draft/patch against live repo policy, privacy filter, & P1-P5 and return commit payload."""
    snapshot = policy.snapshot()
    rpol = snapshot.repo_policies.get(win.repo_id)
    if rpol is None or rpol.owner_id != win.owner_id or not rpol.manual_submission_enabled:
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "blocked_by_policy")
    flags = RepoFlags(
        automatic_capture=rpol.automatic_capture_enabled,
        manual_submission=rpol.manual_submission_enabled,
        indexing=rpol.indexing_enabled,
        provider_egress=rpol.provider_egress_enabled,
    )
    fpolicy = filter_policy_for(flags)

    if parsed.draft is not None:
        ext = _extract_draft_fields(
            draft=parsed.draft, skill_store=skill_store, policy=policy, owner_id=win.owner_id, repo_id=win.repo_id
        )
    else:
        assert parsed.patch is not None
        ext = _extract_patch_fields(
            patch=parsed.patch,
            skill_store=skill_store,
            policy=policy,
            owner_id=win.owner_id,
            repo_id=win.repo_id,
            now=now,
        )

    apply_skill_privacy_op(
        privacy_filter,
        title=ext.title,
        when_to_use=ext.when_to_use,
        procedure=ext.procedure,
        pitfalls=ext.pitfalls,
        verification=ext.verification,
        harness_notes=ext.harness_notes,
        tags=ext.tags,
        capabilities=ext.capabilities,
        resources=ext.resources,
        fpolicy=fpolicy,
    )
    skill_md_bytes = render_skill_md(
        title=ext.title,
        when_to_use=ext.when_to_use,
        procedure=ext.procedure,
        pitfalls=ext.pitfalls,
        verification=ext.verification,
        harness_notes=ext.harness_notes,
    )
    if len(skill_md_bytes) > MAX_SKILL_MD_BYTES:
        raise BrainError(ErrorCode.INVALID_INPUT, "skill markdown exceeds size limit")
    res_tuples = tuple((r.name, r.decoded_bytes(), guess_mime(r.name), r.executable) for r in ext.resources)
    closure_digest, _ = compute_skill_closure_digest(
        skill_md_bytes, tuple((name, data) for name, data, _, _ in res_tuples)
    )

    ws_binding = snapshot.checkouts.get(win.checkout_id)
    ws_idents = (win.repo_id, ws_binding.alias) if ws_binding is not None else (win.repo_id,)
    chk_paths = (ws_binding.checkout_path,) if ws_binding is not None else ()
    episode_id = new_id()
    warnings = detect_project_content_p1_p5(
        title=ext.title,
        when_to_use=ext.when_to_use,
        procedure=ext.procedure,
        pitfalls=ext.pitfalls,
        verification=ext.verification,
        harness_notes=ext.harness_notes,
        resources=ext.resources,
        workspace_identifiers=ws_idents,
        checkout_paths=chk_paths,
        internal_identifiers=(win.task_id, win.session_ref, episode_id),
    )
    assessment = classify_skill_risk(
        skill_md_text=skill_md_bytes.decode("utf-8"),
        resources=ext.resources,
        client_risk_hint=ext.client_risk_hint,
    )
    needs_approval = assessment.high_risk or assessment.indirect_command
    db_status = SkillStatus.PENDING_APPROVAL if needs_approval else SkillStatus.ACTIVE
    l0_summary = truncate_l0_summary(f"{ext.when_to_use}. {ext.procedure}")
    similar_refs = find_similar_heads(
        candidate_text=f"{ext.title} {l0_summary}",
        candidates=skill_store.list_heads_in_scope(owner_id=win.owner_id, repo_id=win.repo_id),
        exclude_family_id=ext.family_id,
    )
    skill_id = new_id()
    expected_ep, expected_rev = review_store.next_skill_revision_numbers(family_id=ext.family_id)

    evidence_items: list[tuple[str, bytes]] = []
    for sel in prepared_job.selected_items:
        ev_doc: dict[str, JsonValue] = {
            "kind": "skill_review_provenance",
            "source": SkillSource.AGENT_REPORTED.value,
            "task_id": win.task_id,
            "job_id": win.job_id,
            "content_kind": sel.candidate.source_kind.value,
            "summary_kind": sel.candidate.summary_kind,
            "source_ref": sel.candidate.source_ref.to_dict(),
            "digest": sel.candidate.content_digest,
        }
        ev_safe = privacy_filter.apply(ev_doc, fpolicy)
        evidence_items.append((new_id(), canonical_json(ev_safe.value)))

    payload = ReviewSkillCommitPayload(
        skill_id=skill_id,
        family_id=ext.family_id,
        variant_key=ext.variant_key,
        owner_id=win.owner_id,
        scope=SkillScope.PROJECT,
        repo_key=win.repo_id,
        source=SkillSource.AGENT_REPORTED,
        status=db_status,
        title=ext.title,
        l0_summary=l0_summary,
        skill_md_bytes=skill_md_bytes,
        resources=res_tuples,
        tags=ext.tags,
        capabilities=ext.capabilities,
        closure_digest=closure_digest,
        base_ref=ext.base_ref,
        high_risk=assessment.high_risk,
        indirect_command=assessment.indirect_command,
        sections={
            "when_to_use": ext.when_to_use,
            "procedure": ext.procedure,
            "pitfalls": ext.pitfalls,
            "verification": ext.verification,
            "harness_notes": ext.harness_notes,
        },
        expected_base_head_ref=ext.base_ref if ext.expected_base_scope is not None else None,
        expected_base_scope=ext.expected_base_scope,
        expected_base_repo_key=ext.expected_base_repo_key,
        expected_base_variant_key=ext.expected_base_variant_key,
        similar_skill_refs=similar_refs,
        project_content_warnings=warnings,
        evidence_items=tuple(evidence_items),
        expected_revision=expected_rev,
        expected_revision_epoch=expected_ep,
    )
    return episode_id, payload
