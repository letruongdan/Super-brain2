"""SP3-3 SkillService: submit_episode skill flows, privacy P1-P5, high-risk gating & activation."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import cast

from superbrain.application._skills_activate import (
    activate_skill_op,
    apply_skill_privacy_op,
    guess_mime,
    inherit_parent_resources,
    parse_skill_proposal_ref,
    prepare_skill_pin_op,
    reconcile_pending_activations_op,
    reject_skill_op,
)
from superbrain.application._skills_delivery import SkillDeliveryServiceMixin
from superbrain.application._skills_usage import SkillUsageServiceMixin, authorize_stored_outcome_scope
from superbrain.application.privacy import PrivacyFilter, filter_policy_for
from superbrain.application.skill_promotion import SkillPromotionDeliveryMixin
from superbrain.core._kernel_approval import (
    ApprovalChannel,
    ApprovalMessage,
)
from superbrain.core._kernel_skills import extract_sections_strict
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    FilterPolicy,
    LineageRef,
    Principal,
    RepoFlags,
    Scope,
    SkillRef,
    SkillScope,
    SkillSource,
    SkillStatus,
    compute_skill_closure_digest,
    render_skill_md,
    truncate_l0_summary,
)
from superbrain.domain.skills.classifier import (
    classify_skill_risk,
    derive_family_id,
    derive_variant_id,
    detect_project_content_p1_p5,
    find_similar_heads,
)
from superbrain.domain.skills.eligibility import is_readable_in_scope
from superbrain.domain.skills.model import (
    SkillNotStoredPolicyResult,
    SkillPinState,
    SkillResourceInput,
    SkillStoredSubmissionResult,
    parse_skill_draft,
    parse_skill_patch,
)
from superbrain.ports._skill_ports import SkillPolicyPort, SkillRevisionView, SkillStorePort
from superbrain.ports.clock import Clock
from superbrain.ports.kernel import KernelTx


def _resource_bytes_tuples(resources: Sequence[SkillResourceInput]) -> tuple[tuple[str, bytes, str, bool], ...]:
    return tuple((r.name, r.decoded_bytes(), guess_mime(r.name), r.executable) for r in resources)


class SkillService(SkillPromotionDeliveryMixin, SkillDeliveryServiceMixin, SkillUsageServiceMixin):
    """Orchestrates SP3 skill submissions, privacy/risk gating, activation approvals & reconciliation."""

    def __init__(
        self,
        *,
        skills: SkillStorePort,
        policy: SkillPolicyPort,
        clock: Clock,
        privacy_filter: PrivacyFilter | None = None,
    ) -> None:
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._privacy = privacy_filter if privacy_filter is not None else PrivacyFilter()

    def _apply_privacy(self, *, title: str, when_to_use: str, procedure: str, pitfalls: str,
                       verification: str, harness_notes: str | None, tags: tuple[str, ...],
                       capabilities: tuple[str, ...], resources: tuple[SkillResourceInput, ...],
                       fpolicy: FilterPolicy) -> None:
        apply_skill_privacy_op(
            self._privacy, title=title, when_to_use=when_to_use, procedure=procedure,
            pitfalls=pitfalls, verification=verification, harness_notes=harness_notes,
            tags=tags, capabilities=capabilities, resources=resources, fpolicy=fpolicy,
        )

    def prepare_skill_episode(
        self, *, args: Mapping[str, JsonValue], episode_id: str, owner_id: str, repo_id: str,
        checkout_id: str | None = None, principal: Principal, flags: RepoFlags,
        workspace_identifiers: Sequence[str], checkout_paths: Sequence[str], now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx, tuple[str, ...]], None]]:
        """Validate and stage blobs for a ``submit_episode`` skill branch, returning CAS blobs + TX callback."""
        if not flags.manual_submission:
            policy_res = SkillNotStoredPolicyResult()

            def _apply_disabled(tx: KernelTx, evidence_ids: tuple[str, ...]) -> None:
                _ = evidence_ids
                self._skills.tx_record_submission_outcome(
                    tx, episode_id=episode_id, owner_id=owner_id, repo_id=repo_id,
                    principal_id=principal.principal_id, payload_json=json.dumps(policy_res.to_dict()),
                    now=now, checkout_id=checkout_id,
                )

            return (), _apply_disabled

        if self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch()):
            raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "skill serving blocked by DR lock")

        fpolicy = filter_policy_for(flags)
        if "skill_pin" in args:
            return prepare_skill_pin_op(
                skills=self._skills,
                require_readable_fn=lambda ref, oid, rid: self._require_readable_revision(
                    ref, owner_id=oid, repo_id=rid
                ),
                raw_pin=args["skill_pin"], episode_id=episode_id, owner_id=owner_id,
                repo_id=repo_id, checkout_id=checkout_id, principal=principal, now=now,
            )

        if "skill_draft" in args:
            return self._prepare_skill_draft(
                raw_draft=args["skill_draft"], episode_id=episode_id, owner_id=owner_id, repo_id=repo_id,
                checkout_id=checkout_id, principal=principal, fpolicy=fpolicy,
                workspace_identifiers=workspace_identifiers, checkout_paths=checkout_paths, now=now,
            )

        if "skill_patch" in args:
            return self._prepare_skill_patch(
                raw_patch=args["skill_patch"], episode_id=episode_id, owner_id=owner_id, repo_id=repo_id,
                checkout_id=checkout_id, principal=principal, fpolicy=fpolicy,
                workspace_identifiers=workspace_identifiers, checkout_paths=checkout_paths, now=now,
            )

        raise BrainError(ErrorCode.INVALID_INPUT, "expected skill submission payload")

    def _prepare_skill_draft(
        self,
        *,
        raw_draft: JsonValue,
        episode_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None = None,
        principal: Principal,
        fpolicy: FilterPolicy,
        workspace_identifiers: Sequence[str],
        checkout_paths: Sequence[str],
        now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx, tuple[str, ...]], None]]:
        if not isinstance(raw_draft, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_draft")
        draft = parse_skill_draft(raw_draft)
        self._apply_privacy(
            title=draft.title,
            when_to_use=draft.when_to_use,
            procedure=draft.procedure,
            pitfalls=draft.pitfalls,
            verification=draft.verification,
            harness_notes=draft.harness_notes,
            tags=draft.tags,
            capabilities=draft.capabilities,
            resources=draft.resources,
            fpolicy=fpolicy,
        )
        family_id = derive_family_id(draft.title)
        variant_key = "default"
        base_ref: SkillRef | None = None
        expected_base_scope: SkillScope | None = None
        expected_base_repo_key: str | None = None
        expected_base_variant_key: str | None = None
        if draft.variant_of is not None:
            parent = self._require_readable_revision(draft.variant_of, owner_id=owner_id, repo_id=repo_id)
            if parent.status is SkillStatus.DORMANT:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot branch variant from dormant skill revision")
            if parent.status is not SkillStatus.ACTIVE:
                raise BrainError(ErrorCode.NOT_FOUND, "skill revision not active")
            family_id = parent.family_id
            variant_key = derive_variant_id(draft.variant_of)
            base_ref = parent.ref
            expected_base_scope = parent.scope
            expected_base_repo_key = parent.repo_key
            expected_base_variant_key = parent.variant_key

        return self._build_revision_effect(
            episode_id=episode_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            principal=principal,
            scope=SkillScope.PROJECT,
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
            adopt=draft.adopt,
            client_risk_hint=draft.client_risk_hint,
            workspace_identifiers=workspace_identifiers,
            checkout_paths=checkout_paths,
            now=now,
        )

    def _prepare_skill_patch(
        self,
        *,
        raw_patch: JsonValue,
        episode_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None = None,
        principal: Principal,
        fpolicy: FilterPolicy,
        workspace_identifiers: Sequence[str],
        checkout_paths: Sequence[str],
        now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx, tuple[str, ...]], None]]:
        if not isinstance(raw_patch, Mapping):
            raise BrainError(ErrorCode.INVALID_INPUT, "invalid skill_patch")
        patch = parse_skill_patch(raw_patch)
        parent = self._require_readable_revision(patch.base_ref, owner_id=owner_id, repo_id=repo_id)
        if parent.status is SkillStatus.DORMANT:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "cannot patch dormant skill revision")
        if parent.status is not SkillStatus.ACTIVE:
            raise BrainError(ErrorCode.NOT_FOUND, "skill revision not active")
        md_bytes, parent_res_map = self._skills.read_revision_content(parent.ref, now=now)
        raw_sections: Mapping[str, str | None] | None = parent.sections
        if raw_sections is None:
            all_fields = (
                patch.when_to_use, patch.procedure, patch.pitfalls, patch.verification, patch.harness_notes
            )
            raw_sections = (
                {}
                if all(v is not None for v in all_fields)
                else extract_sections_strict(md_bytes.decode("utf-8"))
            )

        title = patch.title if patch.title is not None else parent.title
        when_to_use = patch.when_to_use if patch.when_to_use is not None else str(raw_sections.get("when_to_use") or "")
        procedure = patch.procedure if patch.procedure is not None else str(raw_sections.get("procedure") or "")
        pitfalls = patch.pitfalls if patch.pitfalls is not None else str(raw_sections.get("pitfalls") or "")
        ver_raw = raw_sections.get("verification")
        verification = patch.verification if patch.verification is not None else str(ver_raw or "")
        harness_notes = patch.harness_notes if patch.harness_notes is not None else raw_sections.get("harness_notes")
        tags = patch.tags if patch.tags is not None else parent.tags
        capabilities = patch.capabilities if patch.capabilities is not None else parent.capabilities
        resources = patch.resources if patch.resources is not None else inherit_parent_resources(
            parent.resources, parent_res_map
        )

        self._apply_privacy(
            title=title,
            when_to_use=when_to_use,
            procedure=procedure,
            pitfalls=pitfalls,
            verification=verification,
            harness_notes=harness_notes,
            tags=tags,
            capabilities=capabilities,
            resources=resources,
            fpolicy=fpolicy,
        )
        return self._build_revision_effect(
            episode_id=episode_id,
            owner_id=owner_id,
            repo_id=repo_id,
            checkout_id=checkout_id,
            principal=principal,
            scope=SkillScope.PROJECT,
            family_id=parent.family_id,
            variant_key=parent.variant_key,
            base_ref=parent.ref,
            expected_base_scope=parent.scope,
            expected_base_repo_key=parent.repo_key,
            title=title,
            when_to_use=when_to_use,
            procedure=procedure,
            pitfalls=pitfalls,
            verification=verification,
            harness_notes=harness_notes,
            tags=tags,
            capabilities=capabilities,
            resources=resources,
            adopt=patch.adopt,
            client_risk_hint=patch.client_risk_hint,
            workspace_identifiers=workspace_identifiers,
            checkout_paths=checkout_paths,
            now=now,
        )

    def _build_revision_effect(
        self,
        *,
        episode_id: str,
        owner_id: str,
        repo_id: str,
        checkout_id: str | None = None,
        principal: Principal,
        scope: SkillScope,
        family_id: str,
        variant_key: str,
        base_ref: SkillRef | None,
        expected_base_scope: SkillScope | None = None,
        expected_base_repo_key: str | None = None,
        expected_base_variant_key: str | None = None,
        title: str,
        when_to_use: str,
        procedure: str,
        pitfalls: str,
        verification: str,
        harness_notes: str | None,
        tags: tuple[str, ...],
        capabilities: tuple[str, ...],
        resources: tuple[SkillResourceInput, ...],
        adopt: bool,
        client_risk_hint: str | None,
        workspace_identifiers: Sequence[str],
        checkout_paths: Sequence[str],
        now: datetime,
    ) -> tuple[tuple[bytes, ...], Callable[[KernelTx, tuple[str, ...]], None]]:
        skill_md_bytes = render_skill_md(
            title=title,
            when_to_use=when_to_use,
            procedure=procedure,
            pitfalls=pitfalls,
            verification=verification,
            harness_notes=harness_notes,
        )
        res_tuples = _resource_bytes_tuples(resources)
        closure_digest, _ = compute_skill_closure_digest(
            skill_md_bytes,
            tuple((name, data) for name, data, _, _ in res_tuples),
        )
        warnings = detect_project_content_p1_p5(
            title=title,
            when_to_use=when_to_use,
            procedure=procedure,
            pitfalls=pitfalls,
            verification=verification,
            harness_notes=harness_notes,
            resources=resources,
            workspace_identifiers=workspace_identifiers,
            checkout_paths=checkout_paths,
            internal_identifiers=(episode_id,),
        )
        effective_scope = SkillScope.PROJECT if warnings else scope
        assessment = classify_skill_risk(
            skill_md_text=skill_md_bytes.decode("utf-8"),
            resources=resources,
            client_risk_hint=client_risk_hint,
        )
        needs_approval = assessment.high_risk or assessment.indirect_command
        db_status = SkillStatus.PENDING_APPROVAL if needs_approval else SkillStatus.ACTIVE
        wire_status = "pending_approval" if needs_approval else "stored"
        l0_summary = truncate_l0_summary(f"{when_to_use}. {procedure}")
        similar_refs = find_similar_heads(
            candidate_text=f"{title} {l0_summary}",
            candidates=self._skills.list_heads_in_scope(owner_id=owner_id, repo_id=repo_id),
            exclude_family_id=family_id,
        )
        blobs = (skill_md_bytes, *(data for _, data, _, _ in res_tuples))

        def _apply(tx: KernelTx, evidence_ids: tuple[str, ...]) -> None:
            skill_id = new_id()
            prev_pin = self._skills.tx_get_pin(tx, repo_id=repo_id, family_id=family_id)
            prev_pin_ref = prev_pin.ref if prev_pin is not None else None
            ref = self._skills.tx_create_revision(
                tx,
                skill_id=skill_id,
                family_id=family_id,
                variant_key=variant_key,
                owner_id=owner_id,
                scope=effective_scope,
                repo_key=repo_id,
                source=SkillSource.AGENT_REPORTED,
                status=db_status,
                title=title,
                l0_summary=l0_summary,
                skill_md_bytes=skill_md_bytes,
                resources=res_tuples,
                tags=tags,
                capabilities=capabilities,
                closure_digest=closure_digest,
                base_ref=base_ref,
                high_risk=assessment.high_risk,
                indirect_command=assessment.indirect_command,
                principal_id=principal.principal_id,
                now=now,
                expected_base_head_ref=base_ref if expected_base_scope is not None else None,
                expected_base_scope=expected_base_scope,
                expected_base_repo_key=expected_base_repo_key,
                expected_base_variant_key=expected_base_variant_key,
                sections={
                    "when_to_use": when_to_use,
                    "procedure": procedure,
                    "pitfalls": pitfalls,
                    "verification": verification,
                    "harness_notes": harness_notes,
                },
            )
            proposal_ref = (
                f"skill_activate.{ref.skill_id}.{ref.revision_epoch}.{ref.revision}" if needs_approval else None
            )
            if needs_approval:
                pin_state = SkillPinState(
                    pinned_ref=prev_pin_ref,
                    pin_changed=False,
                    adopt_ignored_reason="pending_approval" if adopt else None,
                )
            elif adopt:
                self._skills.tx_pin_family_for_repo(
                    tx,
                    repo_id=repo_id,
                    family_id=family_id,
                    ref=ref,
                    owner_id=owner_id,
                    scope=effective_scope,
                    repo_key=repo_id,
                    variant_key=variant_key,
                    principal_id=principal.principal_id,
                    now=now,
                )
                pin_state = SkillPinState(pinned_ref=ref, pin_changed=(prev_pin_ref != ref))
            else:
                pin_state = SkillPinState(pinned_ref=prev_pin_ref, pin_changed=False)

            result = SkillStoredSubmissionResult(
                episode_id=episode_id,
                evidence_ids=evidence_ids,
                candidate_lesson_id=None,
                skill_status=wire_status,
                skill_ref=ref,
                skill_scope=effective_scope,
                family_id=family_id,
                variant_id=variant_key,
                pin_state=pin_state,
                similar_skill_refs=similar_refs,
                project_content_warnings=warnings,
                proposal_ref=proposal_ref,
            )
            self._skills.tx_record_submission_outcome(
                tx,
                episode_id=episode_id,
                owner_id=owner_id,
                repo_id=repo_id,
                principal_id=principal.principal_id,
                payload_json=json.dumps(result.to_dict()),
                now=now,
                checkout_id=checkout_id,
            )

        return blobs, _apply

    def _require_readable_revision(
        self, ref: SkillRef, *, owner_id: str, repo_id: str
    ) -> SkillRevisionView:
        rev = self._skills.read_revision_by_ref(ref)
        if rev is None:
            raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
        if not is_readable_in_scope(
            skill_scope=rev.scope,
            skill_owner_id=rev.owner_id,
            skill_repo_id=rev.repo_key,
            caller_owner_id=owner_id,
            caller_repo_id=repo_id,
        ):
            raise BrainError(ErrorCode.NOT_FOUND, "skill revision not found")
        status = self._skills.get_status_by_ref(ref)
        if status in {SkillStatus.REVOKED, SkillStatus.QUARANTINED}:
            raise BrainError(ErrorCode.NOT_FOUND, "skill revision is revoked or quarantined")
        return rev

    def render_episode_outcome(
        self, episode_id: str, principal: Principal, *, selected_scope: Scope | None = None
    ) -> dict[str, JsonValue]:
        row = self._skills.read_submission_outcome(episode_id, owner_id=principal.owner_id)
        if row is None:
            raise BrainError(ErrorCode.NOT_FOUND, "skill submission outcome not found")
        row_repo_id, row_checkout_id, row_principal_id, payload = row
        authorize_stored_outcome_scope(
            self._policy,
            principal,
            row_repo_id=row_repo_id,
            row_checkout_id=row_checkout_id,
            row_principal_id=row_principal_id,
            selected_scope=selected_scope,
            action="submit_episode",
            not_found_msg="skill submission outcome not found",
        )
        return cast(dict[str, JsonValue], payload)

    def skill_lineage_for_submission(self, args: Mapping[str, JsonValue]) -> tuple[frozenset[LineageRef], bool]:
        raw_patch = args.get("skill_patch")
        if isinstance(raw_patch, Mapping) and isinstance(base_raw := raw_patch.get("base_ref"), Mapping):
            return self._skills.skill_lineage_sources(SkillRef.from_dict(base_raw))
        raw_draft = args.get("skill_draft")
        if isinstance(raw_draft, Mapping) and isinstance(var_raw := raw_draft.get("variant_of"), Mapping):
            return self._skills.skill_lineage_sources(SkillRef.from_dict(var_raw))
        return frozenset(), False

    def find_proposal_revision(self, proposal_ref: str, *, owner_id: str) -> SkillRevisionView | None:
        if proposal_ref.startswith("skill_activate.") and len(parts := proposal_ref.split(".")) == 2:
            matches = [r for r in self._skills.list_pending_revisions(owner_id=owner_id) if r.ref.skill_id == parts[1]]
            if not matches:
                matches = list(self._skills.list_revisions_by_skill_id(parts[1], owner_id=owner_id))
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise BrainError(ErrorCode.REVISION_CONFLICT, "ambiguous skill proposal ref")
            raise BrainError(ErrorCode.NOT_FOUND, "skill proposal not found")
        parsed = parse_skill_proposal_ref(proposal_ref)
        if parsed is None:
            return None
        sid, ep, rev_num = parsed
        rev = self._skills.read_revision_by_epoch_num(
            skill_id=sid, revision_epoch=ep, revision=rev_num, owner_id=owner_id
        )
        if rev is None:
            raise BrainError(ErrorCode.NOT_FOUND, "skill proposal not found")
        return rev

    def list_pending_proposals(self, *, owner_id: str) -> tuple[SkillRevisionView, ...]:
        return self._skills.list_pending_revisions(owner_id=owner_id)

    def activate_skill(
        self,
        *,
        ref: SkillRef,
        approval: ApprovalMessage,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
    ) -> SkillRevisionView:
        """Consume HIGH ``SKILL_ACTIVATE`` approval, open grant, activate head, and close grant cleanly."""
        return activate_skill_op(
            skills=self._skills,
            policy=self._policy,
            clock=self._clock,
            ref=ref,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            new_sign_count=new_sign_count,
        )

    def reject_skill(
        self,
        *,
        ref: SkillRef,
        approval: ApprovalMessage,
        signer_id: str | None,
        channel: ApprovalChannel,
        new_sign_count: int | None = None,
    ) -> SkillRevisionView:
        """Consume HIGH ``REJECT`` approval and mark pending skill ``REJECTED``."""
        return reject_skill_op(
            skills=self._skills,
            policy=self._policy,
            clock=self._clock,
            ref=ref,
            approval=approval,
            signer_id=signer_id,
            channel=channel,
            new_sign_count=new_sign_count,
        )

    def reconcile_pending_activations(self) -> int:
        """Complete any interrupted ``skill_activate`` grants after crash between policy.db and brain.db."""
        return reconcile_pending_activations_op(
            skills=self._skills,
            policy=self._policy,
            clock=self._clock,
        )


__all__ = ["SkillService"]
