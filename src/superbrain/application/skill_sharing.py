"""The skills agents wrote, and what the owner has to see and sign to share one with every repository (spec 8.7).

Nothing is decided here. ``preview`` prepares the manifest that ``SkillPromotionService`` checks and commits, with the
text it stands for and the reasons for which that service would refuse it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from superbrain.application._skill_promotion_batch import SkillBatchStorePort
from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    forbidden_identifiers_for_owner,
    load_verified_promotion_resources,
    privacy_filter_check,
)
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._kernel_auth import AuthSnapshot
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import SkillRef, SkillScope, SkillStatus
from superbrain.domain.selection.local import some_harness_has
from superbrain.domain.skills._project_content import check_project_content
from superbrain.domain.skills.promotion import (
    CanonicalPromotionManifest,
    build_batch_promotion_manifest,
)
from superbrain.ports._skill_ports import SkillCandidateRevisionView, SkillRevisionView
from superbrain.ports.clock import Clock


class SharingStorePort(SkillBatchStorePort, Protocol):
    def list_written_by_agents(self, owner_id: str) -> tuple[SkillRevisionView, ...]: ...

    def list_active_candidates_in_scope(
        self, *, owner_id: str, repo_id: str
    ) -> Sequence[SkillCandidateRevisionView]: ...

    def list_pins_for_repo(self, *, repo_id: str) -> Mapping[str, SkillRef]: ...

    def read_owner_default_variant(self, owner_id: str, group_id: str) -> str | None: ...

    def list_scope_head_rows(  # type: ignore[override]
        self, *, owner_id: str, scope: SkillScope, repo_key: str | None = ""
    ) -> tuple[SkillRevisionView, ...]: ...


class SharingPolicyPort(PromotionPolicyReadPort, Protocol):
    @property
    def store_id(self) -> str: ...

    def snapshot(self) -> AuthSnapshot: ...


class SkillSharing:
    """Everything runs on the owner thread and only reads."""

    def __init__(self, skills: SharingStorePort, policy: SharingPolicyPort, clock: Clock) -> None:
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._privacy = PrivacyFilter()

    def written_by_agents(self, owner_id: str) -> tuple[SkillRevisionView, ...]:
        """Every revision an agent can still be given, and the latest one where that waits or was refused."""
        return self._skills.list_written_by_agents(owner_id)

    def use(self, owner_id: str, rows: Sequence[SkillRevisionView]) -> dict[SkillRef, str]:
        """How each active revision is used, by the same rules that choose what an agent is offered."""
        shared = self._offered(owner_id, "")
        pinned = {
            ref for repo_id in self._policy.snapshot().repo_policies
            for ref in self._skills.list_pins_for_repo(repo_id=repo_id).values()
        }
        usable = {row.ref for row in rows if some_harness_has(row.capabilities)}
        local = {
            repo_id: self._offered(owner_id, repo_id)
            for repo_id in {row.repo_key for row in rows if row.scope is SkillScope.PROJECT}
        }
        return {
            row.ref: "active" if row.ref in (local[row.repo_key] if row.scope is SkillScope.PROJECT else shared)
            else "only_where_pinned" if row.ref in pinned & usable else "not_offered"
            for row in rows
        }

    def _offered(self, owner_id: str, repo_id: str) -> frozenset[SkillRef]:
        pins = self._skills.list_pins_for_repo(repo_id=repo_id) if repo_id else {}
        return frozenset(
            row.ref for row in self._skills.list_active_candidates_in_scope(owner_id=owner_id, repo_id=repo_id)
            if row.status is SkillStatus.ACTIVE and some_harness_has(row.capabilities)
            and (row.is_head or pins.get(row.family_id) == row.ref)
        )

    def repository_names(self) -> dict[str, str]:
        """What the owner called each repository when it was connected."""
        names: dict[str, set[str]] = {}
        for checkout in self._policy.snapshot().checkouts.values():
            names.setdefault(checkout.repo_id, set()).add(checkout.alias)
        return {repo_id: ", ".join(sorted(found)) for repo_id, found in names.items()}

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
        latest = {
            item.ref for item in self._skills.list_scope_head_rows(
                owner_id=owner_id, scope=SkillScope.PROJECT, repo_key=row.repo_key
            )
        }
        if row.ref not in latest:
            return _view(row, ("not_the_latest_version",))
        if self._skills.read_owner_default_variant(owner_id, row.family_id) not in (None, row.variant_key):
            return _view(row, ("another_variant_is_shared",))  # only that one would be offered
        if not some_harness_has(row.capabilities):
            return _view(row, ("needs_something_no_tool_has",))
        try:
            files, _, scripted = load_verified_promotion_resources(
                self._skills, self._policy, ref=row.ref, l1_ref=row.l1_ref, resources_meta=row.resources,
                now=self._clock.now(), forbidden_identifiers=frozenset(), privacy=self._privacy, check_content=False,
            )
        except BrainError as err:
            if err.code not in (ErrorCode.QUARANTINED, ErrorCode.REVISION_CONFLICT):
                raise
            return _view(row, (self._blocked(row) if err.code is ErrorCode.QUARANTINED else "damaged",))
        replaced = next((
            item for item in self._skills.list_scope_head_rows(owner_id=owner_id, scope=SkillScope.OWNER, repo_key="")
            if (item.family_id, item.variant_key) == (row.family_id, row.variant_key)
        ), None)
        manifest = build_batch_promotion_manifest(
            store_id=self._policy.store_id, owner_id=owner_id, source_repo_id=row.repo_key,
            entries=[(row.ref, row.family_id, row.variant_key, files, None if replaced is None else replaced.ref)],
        )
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
            "replaces": None if replaced is None else {
                "name": replaced.title, "skill_id": replaced.ref.skill_id, "summary": replaced.l0_summary,
            },
            "files": [
                {
                    "name": item.name, "digest": digest_bytes(item.content),
                    "text": item.content.decode("utf-8", "replace"),
                }
                for item in files
            ],
            "proposal_id": f"skill_promote.batch.{manifest.manifest_digest()}", "promotion": _payload(manifest),
        }

    def _blocked(self, row: SkillRevisionView) -> str:
        ref = row.ref
        withdrawn = self._policy.is_skill_revoked(
            skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
        )
        return "withdrawn" if withdrawn else "quarantined_or_made_from_something_withdrawn"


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
