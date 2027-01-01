"""The owner imports a short list of third-party skills, lists all skills, or removes one (spec 8.7, 11.3, 14.1).

The caller sends the content of the list each time and the server keeps nothing in between: the signature covers the
digest of every new skill, so what is stored is what was shown. Importing is all or nothing. As with lessons, the
policy store commits first; if the main store then fails, nothing was imported and the owner asks again.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from superbrain.application._skills_activate import apply_skill_privacy_op
from superbrain.application.privacy import PrivacyFilter
from superbrain.application.public_bundle import PublicBundle
from superbrain.application.skill_sharing import SkillSharing
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
)
from superbrain.core.canonical import canonical_digest, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy, ResourceDigest, SkillScope, SkillSource, SkillStatus
from superbrain.domain.catalog import ORIGIN_FILE, CatalogSkill, parse_catalog
from superbrain.domain.skills.classifier import classify_skill_risk, derive_family_id, detect_project_content_p1_p5
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.clock import Clock
from superbrain.ports.skill_catalog import CatalogPolicyPort, CatalogStorePort, CatalogTransactions
from superbrain.ports.skills import SkillResourceInput

IMPORTER = "system:catalog-import"
_SCRIPT = ("skill_md_script_or_binary", "shebang_script:")


@dataclass(frozen=True)
class _Examined:
    skill: CatalogSkill
    status: str
    """``new``, ``already_imported`` or ``refused``."""
    reasons: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    high_risk: bool = False

    def view(self) -> dict[str, JsonValue]:
        item = self.skill
        return {
            "name": item.name, "status": self.status, "reasons": list(self.reasons), "warnings": list(self.warnings),
            "summary": item.summary, "source": item.source, "version": item.version, "license": item.license,
            "changes": item.changes, "bytes": len(item.text_bytes), "text_digest": digest_bytes(item.text_bytes),
            "digest": None if item.problems() else item.digest, "risk_level": self.risk.value,
        }

    @property
    def risk(self) -> RiskLevel:
        return RiskLevel.HIGH if self.high_risk else RiskLevel.LOW


MAX_LISTED = 200  # with the longest names and summaries this still fits in one reply
REMOVAL_EFFECT = (
    "This version is withdrawn for good, and so is every skill with the same content, also one written later. Other "
    "versions stay in use, but no version of this skill can be published any more, and the next bundle you publish "
    "says that a published one is withdrawn."
)
_LISTED_FIRST = {"active": 0, "only_where_pinned": 0, "removed": 2}  # what is in use is the last to be cut


@dataclass(frozen=True)
class _Request:
    subject_id: str
    digests: tuple[ResourceDigest, ...]
    risk: RiskLevel


class SkillCatalog:
    """Everything runs on the owner thread."""

    def __init__(
        self, store: CatalogTransactions, skills: CatalogStorePort, policy: CatalogPolicyPort, clock: Clock,
        *, sharing: SkillSharing, bundle: PublicBundle | None = None,
    ) -> None:
        self.sharing = sharing
        self.bundle = bundle
        self._store = store
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._privacy = PrivacyFilter()

    def list_skills(self, owner_id: str) -> dict[str, JsonValue]:
        written = self._entries(owner_id, self.sharing.written_by_agents(owner_id))
        written.sort(key=lambda item: _LISTED_FIRST.get(str(item["state"]), 1))
        return {
            "skills": list(self._entries(owner_id, self._skills.list_imported(owner_id))),
            "written_by_agents": list(written[:MAX_LISTED]), "not_shown": max(0, len(written) - MAX_LISTED),
        }

    def _entries(self, owner_id: str, rows: Sequence[SkillRevisionView]) -> list[dict[str, JsonValue]]:
        """What the owner is told about each skill, in the list and before one is removed."""
        use, names = self.sharing.use(owner_id, rows), self.sharing.repository_names()
        entries: list[dict[str, JsonValue]] = []
        for row in rows:
            if row.source is SkillSource.CATALOG_IMPORTED:
                entry = self._listed(row)
            else:
                entry = {
                    "name": row.title, "skill_id": row.ref.skill_id, "digest": row.ref.digest,
                    "summary": row.l0_summary, "state": self._state(row),
                    "repository": names.get(row.repo_key, row.repo_key) if row.scope is SkillScope.PROJECT
                    else "every repository",
                }
            if entry["state"] == "active":
                entry["state"] = use[row.ref] if row.status is SkillStatus.ACTIVE else row.status.value
            entries.append(entry)
        return entries

    # --- importing ---------------------------------------------------------------------------------------------------

    def preview(self, owner_id: str, raw: JsonValue) -> dict[str, JsonValue]:
        found = self._examine(owner_id, parse_catalog(raw))
        return {"can_import": _importable(found), "skills": [item.view() for item in found]}

    def challenge_import(self, owner_id: str, raw: JsonValue) -> dict[str, JsonValue]:
        found = self._examine(owner_id, parse_catalog(raw))
        proposal: dict[str, JsonValue] = {"skills": [item.view() for item in found]}
        return self._challenge(owner_id, _import_request(found), proposal)

    def commit_import(
        self, owner_id: str, raw: JsonValue, message: ApprovalMessage, *, signer_id: str | None,
        channel: ApprovalChannel, new_sign_count: int | None,
    ) -> dict[str, JsonValue]:
        found = self._examine(owner_id, parse_catalog(raw))
        _check_message(message, owner_id, _import_request(found))
        now = self._clock.now()
        imported: list[JsonValue] = []
        with self._store.transaction() as tx:
            receipt = self._policy.consume_catalog_approval(
                message, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count
            )
            for item in found:
                if item.status != "new":
                    continue
                skill = item.skill
                ref = self._skills.tx_create_revision(
                    tx, skill_id=new_id(), family_id=derive_family_id(skill.name), variant_key="default",
                    owner_id=owner_id, scope=SkillScope.OWNER, repo_key="", source=SkillSource.CATALOG_IMPORTED,
                    status=SkillStatus.ACTIVE, title=skill.name, l0_summary=skill.summary,
                    skill_md_bytes=skill.text_bytes,
                    resources=[(name, data, "text/plain") for name, data in skill.files],
                    tags=tuple(dict.fromkeys(skill.name.split("-")))[:16], capabilities=(),
                    closure_digest=skill.digest, base_ref=None, high_risk=item.high_risk,
                    indirect_command=item.high_risk, principal_id=IMPORTER, now=now,
                    approval_id=receipt.approval_id,
                )
                imported.append({"name": skill.name, "skill_id": ref.skill_id, "digest": ref.digest})
        return {"imported": imported}

    def _examine(self, owner_id: str, skills: Sequence[CatalogSkill]) -> tuple[_Examined, ...]:
        if self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch()):
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
        in_use = {
            row.title: row.ref.digest for row in self._skills.list_imported(owner_id) if not self._removed(row)
        }
        removed = self._policy.list_revoked_skill_digests()
        return tuple(self._examine_one(skill, in_use.get(skill.name), removed) for skill in skills)

    def _examine_one(self, skill: CatalogSkill, in_use: str | None, removed: frozenset[str]) -> _Examined:
        reasons = list(skill.problems())
        if reasons:
            return _Examined(skill, "refused", tuple(reasons))
        quarantined = any(map(self._policy.is_quarantined, (skill.digest, *map(digest_bytes, _blobs(skill)))))
        if in_use == skill.digest and not quarantined:
            return _Examined(skill, "already_imported")
        # every text an agent can be given counts; a leading BOM would hide a script
        assessed = classify_skill_risk(skill_md_text=skill.text.lstrip("\ufeff"), resources=_other_texts(skill))
        if in_use not in (None, skill.digest):
            reasons.append("name_in_use")
        if skill.digest in removed:
            reasons.append("removed_before")
        if quarantined:
            reasons.append("quarantined")
        if any(item.startswith(_SCRIPT) for item in assessed.reasons):
            reasons.append("text_is_a_script")
        if not self._clean(skill):
            reasons.append("secret_found")
        project = detect_project_content_p1_p5(
            title=skill.name, when_to_use=skill.summary, procedure=skill.text,
            pitfalls=f"{skill.version}\n{skill.changes}", verification="", harness_notes=None,
            resources=(),  # not the source and the licence: a web address or an author would always be named
        )
        warnings = (*(item for item in assessed.reasons if not item.startswith(_SCRIPT)), *project)
        return _Examined(skill, "refused" if reasons else "new", tuple(reasons), warnings, assessed.high_risk)

    def _clean(self, skill: CatalogSkill) -> bool:
        try:
            apply_skill_privacy_op(
                self._privacy, title=skill.name, when_to_use=skill.summary, procedure=skill.text, pitfalls="",
                verification="", harness_notes=None, tags=(), capabilities=(),
                resources=_other_texts(skill),
                fpolicy=FilterPolicy(),
            )
        except BrainError as err:
            if err.code is not ErrorCode.INVALID_INPUT:
                raise
            return False
        return True

    # --- removing ----------------------------------------------------------------------------------------------------

    def challenge_remove(self, owner_id: str, skill_id: str) -> dict[str, JsonValue]:
        row = self._find(owner_id, skill_id)
        known = (*self._skills.list_imported(owner_id), *self.sharing.written_by_agents(owner_id))
        same = [other.ref.skill_id for other in known if other.ref.digest == row.ref.digest and other.ref != row.ref]
        return self._challenge(owner_id, _remove_request(row), {
            "remove": self._entries(owner_id, (row,))[0], "same_content": list(same), "effect": REMOVAL_EFFECT,
        })

    def commit_remove(
        self, owner_id: str, skill_id: str, message: ApprovalMessage, *, signer_id: str | None,
        channel: ApprovalChannel, new_sign_count: int | None,
    ) -> dict[str, JsonValue]:
        """One transaction of the policy store, which every reader asks and which a restore never makes forget."""
        row = self._find(owner_id, skill_id)
        _check_message(message, owner_id, _remove_request(row))
        self._policy.consume_catalog_approval(
            message, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count, removed=row.ref
        )
        return {"removed": {"name": row.title, "skill_id": row.ref.skill_id}}

    # --- internals ---------------------------------------------------------------------------------------------------

    def _challenge(self, owner_id: str, request: _Request, proposal: dict[str, JsonValue]) -> dict[str, JsonValue]:
        issued = self._policy.issue_nonce(
            action=ApprovalAction.SKILL_PROMOTE, subject_id=request.subject_id, risk_level=request.risk
        )
        message = ApprovalMessage(
            store_id=self._policy.store_id,
            owner_id=owner_id,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.SKILL_PROMOTE,
            subject_id=request.subject_id,
            subject_revision=1,
            resource_digests=request.digests,
            target_files=(),
            risk_level=request.risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        return {"challenge": message.to_dict(), "proposal": proposal}

    def _find(self, owner_id: str, skill_id: str) -> SkillRevisionView:
        for row in (*self._skills.list_imported(owner_id), *self.sharing.written_by_agents(owner_id)):
            if row.ref.skill_id == skill_id and not self._removed(row):
                return row
        raise BrainError(ErrorCode.NOT_FOUND, "not found")

    def _removed(self, row: SkillRevisionView) -> bool:
        ref = row.ref
        return self._policy.is_skill_revoked(
            skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
        )

    def _state(self, row: SkillRevisionView) -> str:
        """``blocked``: after a disaster restore no skill is served, and which ones were removed is not known."""
        if self._policy.is_skill_serving_blocked_by_dr_lock(self._skills.current_restore_epoch()):
            return "blocked"
        if self._removed(row):
            return "removed"
        digests = (row.ref.digest, row.l1_ref, *(item.digest for item in row.resources))
        return "quarantined" if any(map(self._policy.is_quarantined, digests)) else "active"

    def _listed(self, row: SkillRevisionView) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "name": row.title, "skill_id": row.ref.skill_id, "digest": row.ref.digest, "text_digest": row.l1_ref,
            "summary": row.l0_summary, "state": self._state(row),
        }
        if out["state"] != "active":
            return out
        try:
            _, files = self._skills.read_revision_content(row.ref, now=self._clock.now())
            origin = json.loads(files[ORIGIN_FILE])
            return {**out, **{key: origin[key] for key in ("source", "version", "license", "changes")}}
        except Exception:  # noqa: BLE001 - a skill that cannot be read is still listed, so it can be removed
            log_failure("skill_catalog_origin")
            return {**out, "state": "unreadable"}


def _blobs(skill: CatalogSkill) -> tuple[bytes, ...]:
    return (skill.text_bytes, *(data for _, data in skill.files))


def _other_texts(skill: CatalogSkill) -> tuple[SkillResourceInput, ...]:
    """What the skill holds besides its main text, for the checks that read text."""
    about = "\n".join((skill.name, skill.summary, skill.source, skill.version, skill.changes))
    return tuple(
        SkillResourceInput(name=name, encoding="utf-8", content=text)
        for name, text in (("LICENSE.txt", skill.license_text), (ORIGIN_FILE, about))
    )


def _importable(found: Sequence[_Examined]) -> bool:
    states = {item.status for item in found}
    return "new" in states and "refused" not in states


def _import_request(found: Sequence[_Examined]) -> _Request:
    if not _importable(found):
        raise BrainError(ErrorCode.REVISION_CONFLICT, "this list cannot be imported")
    new = [item for item in found if item.status == "new"]
    digests = tuple(ResourceDigest(item.skill.name, item.skill.digest) for item in new)
    subject = canonical_digest("skill_import", {"skills": [[item.name, item.digest] for item in digests]})
    risk = RiskLevel.HIGH if any(item.high_risk for item in new) else RiskLevel.LOW
    return _Request(f"skill_import.{subject.removeprefix('sha256:')}", digests, risk)


def _remove_request(row: SkillRevisionView) -> _Request:
    ref = row.ref
    subject = f"skill_remove.{ref.skill_id}.{ref.revision_epoch}.{ref.revision}"
    return _Request(subject, (ResourceDigest(row.title, ref.digest),), RiskLevel.LOW)


def _check_message(message: ApprovalMessage, owner_id: str, request: _Request) -> None:
    signed = (
        message.action, message.owner_id, message.subject_id, message.subject_revision, message.target_files,
        message.risk_level, message.risk_policy_version, message.recovery_scope, frozenset(message.resource_digests),
    )
    current = (
        ApprovalAction.SKILL_PROMOTE, owner_id, request.subject_id, 1, (), request.risk, RISK_POLICY_VERSION,
        RecoveryScope.NONE, frozenset(request.digests),
    )
    if signed != current:
        raise BrainError(ErrorCode.REVISION_CONFLICT, "this is not what was signed")


__all__ = ["SkillCatalog"]
