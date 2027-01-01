"""The skills agents wrote, and what the owner has to see and sign to share one with every repository (spec 8.7).

Nothing is decided here. ``preview`` prepares the manifest that ``SkillPromotionService`` checks and commits, with the
text it stands for and the reasons for which that service would refuse it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from superbrain.application._skill_promotion_batch import SkillBatchStorePort
from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    forbidden_identifiers_for_owner,
    load_verified_promotion_resources,
    privacy_filter_check,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import SkillScope, SkillSource, SkillStatus
from superbrain.domain.skills._project_content import check_project_content
from superbrain.domain.skills.promotion import (
    CanonicalPromotionManifest,
    PromotionSkillResource,
    build_batch_promotion_manifest,
)
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.clock import Clock


class SharingStorePort(SkillBatchStorePort, Protocol):
    def list_scope_head_rows(  # type: ignore[override]
        self, *, owner_id: str, scope: SkillScope, repo_key: str | None = ""
    ) -> tuple[SkillRevisionView, ...]: ...


class SharingPolicyPort(PromotionPolicyReadPort, Protocol):
    @property
    def store_id(self) -> str: ...


class SkillSharing:
    """Everything runs on the owner thread and only reads."""

    def __init__(self, skills: SharingStorePort, policy: SharingPolicyPort, clock: Clock) -> None:
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._privacy = PrivacyFilter()

    def written_by_agents(self, owner_id: str) -> tuple[SkillRevisionView, ...]:
        """The latest revision of each, the shared ones first."""
        rows = [
            row for scope in (SkillScope.OWNER, SkillScope.PROJECT)
            for row in self._skills.list_scope_head_rows(owner_id=owner_id, scope=scope, repo_key=None)
            if row.source is SkillSource.AGENT_REPORTED
        ]
        return tuple(sorted(rows, key=lambda row: (row.scope is SkillScope.PROJECT, row.title, row.ref.skill_id)))

    def preview(self, owner_id: str, skill_id: str) -> dict[str, JsonValue]:
        row = next((item for item in self.written_by_agents(owner_id) if item.ref.skill_id == skill_id), None)
        if row is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        if row.scope is not SkillScope.PROJECT:
            return _view(row, ("shared_already",))
        if row.status is not SkillStatus.ACTIVE:
            return _view(row, ("not_in_use",))
        if self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch()):
            return _view(row, ("blocked_until_recovery",))
        if not self._policy.repo_policy_flags(row.repo_key)[2]:
            return _view(row, ("repository_is_turned_off",))
        try:
            files, _, scripted = load_verified_promotion_resources(
                self._skills, self._policy, ref=row.ref, l1_ref=row.l1_ref, resources_meta=row.resources,
                now=self._clock.now(), forbidden_identifiers=frozenset(), privacy=self._privacy, check_content=False,
            )
        except BrainError as err:
            if err.code not in (ErrorCode.QUARANTINED, ErrorCode.REVISION_CONFLICT):
                raise
            return _view(row, ("withdrawn" if err.code is ErrorCode.QUARANTINED else "damaged",))
        manifest = self._manifest(owner_id, row, files)
        reasons = list(check_project_content(
            files, forbidden_identifiers=forbidden_identifiers_for_owner(self._skills, self._policy, owner_id),
            privacy_check=lambda payload, extra: privacy_filter_check(self._privacy, payload, extra),
        ))
        decided = self._skills.read_batch_promotion_decision(
            owner_id=owner_id, manifest_digest=manifest.manifest_digest()
        )
        if decided is not None:
            reasons.append(f"{decided}_before")
        return {
            **_view(row, reasons), "has_a_script": scripted,
            "files": [
                {
                    "name": item.name, "digest": digest_bytes(item.content),
                    "text": item.content.decode("utf-8", "replace"),
                }
                for item in files
            ],
            "proposal_id": f"skill_promote.batch.{manifest.manifest_digest()}", "promotion": _payload(manifest),
        }

    def _manifest(
        self, owner_id: str, row: SkillRevisionView, files: Sequence[PromotionSkillResource]
    ) -> CanonicalPromotionManifest:
        shared = {
            (item.family_id, item.variant_key): item.ref
            for item in self._skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
        }
        return build_batch_promotion_manifest(
            store_id=self._policy.store_id, owner_id=owner_id, source_repo_id=row.repo_key,
            entries=[(
                row.ref, row.family_id, row.variant_key, files, shared.get((row.family_id, row.variant_key))
            )],
        )


def _view(row: SkillRevisionView, reasons: Sequence[str]) -> dict[str, JsonValue]:
    return {
        "can_share": not reasons, "reasons": list(reasons), "name": row.title, "summary": row.l0_summary,
        "skill_id": row.ref.skill_id,
    }


def _payload(manifest: CanonicalPromotionManifest) -> dict[str, JsonValue]:
    return {
        "schema_version": manifest.schema_version, "store_id": manifest.store_id, "owner_id": manifest.owner_id,
        "source_repo_id": manifest.source_repo_id, "target_scope": "owner",
        "items": [item.to_dict() for item in manifest.items],
    }


__all__ = ["SkillSharing"]
