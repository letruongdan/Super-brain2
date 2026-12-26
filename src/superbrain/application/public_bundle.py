"""The owner publishes skills as one file that strangers may use (spec 8.7, 14.2).

A skill with private content is refused, never edited: what leaves is byte for byte what the store holds. The record of
the export is written once, before the bytes are handed over, and never changes. From then on they count as published.

Everything is worked out again when the signature arrives. This process alone writes the two stores, on one thread, so
nothing changes between that and the record.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from superbrain.application._skill_promotion_eval import (
    PromotionPolicyReadPort,
    PromotionStoreReadPort,
    has_restricted_skill_lineage,
)
from superbrain.application._skills_activate import apply_skill_privacy_op
from superbrain.application.privacy import PrivacyFilter
from superbrain.core._json_parse import parse_json
from superbrain.core._kernel_approval import (
    APPROVAL_TTL,
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    canonical_utc,
)
from superbrain.core.canonical import canonical_digest, canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy, ResourceDigest, SkillScope, SkillSource, SkillStatus
from superbrain.domain.catalog import LICENSE_FILE, LICENSES, ORIGIN_FILE
from superbrain.domain.public_bundle import (
    BUNDLE_LICENSE_FILE,
    MANIFEST_FILE,
    MAX_BUNDLE_FILES,
    MAX_PUBLIC_IDS,
    MAX_PUBLISHED_SKILLS,
    OWN_LICENSE,
    STATEMENT,
    PublicSkill,
    build_manifest,
    bundle_license,
    internal_reference,
    is_public_address,
    public_name,
    readings,
    text_parts,
)
from superbrain.domain.skills.classifier import classify_skill_risk, detect_project_content_p1_p5
from superbrain.ports._skill_ports import SkillRevisionView
from superbrain.ports.clock import Clock
from superbrain.ports.public_bundle import BundlePolicyPort, BundleStorePort, ExportedFile, PublicRevocations
from superbrain.ports.skills import SkillResourceInput

MAX_BUNDLE_BYTES = 700_000
"""Of all files together, as JSON. The answer has to fit in one message of 1 MiB."""
MAX_NAME_CHARS = 256
_SCRIPT = (
    "skill_md_script_or_binary", "executable_resource:", "base64_resource:", "non_plaintext_extension:",
    "shebang_script:", "non_utf8_binary:", "binary_nul_byte:", "binary_magic_header:",
)


class _SkillsPort(PromotionStoreReadPort, Protocol):
    def current_restore_epoch(self) -> int: ...


class _PolicyPort(BundlePolicyPort, PromotionPolicyReadPort, Protocol):
    pass


@dataclass(frozen=True)
class _Examined:
    row: SkillRevisionView
    skill: PublicSkill | None
    reasons: tuple[str, ...]
    warnings: tuple[str, ...] = ()

    def view(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {
            "skill_id": self.row.ref.skill_id, "title": self.row.title,
            "status": "refused" if self.reasons else "ready",
            "reasons": list(self.reasons), "warnings": list(self.warnings),
        }
        if self.skill is None or self.reasons:
            return out
        return {
            **out, "public_id": self.skill.public_id, "summary": self.skill.summary, "license": self.skill.license,
            "files": [
                {"name": name, "digest": digest_bytes(data), "text": data.decode("utf-8")}
                for name, data in self.skill.files
            ],
        }


@dataclass(frozen=True)
class _Plan:
    recipient: str
    restore_epoch: int
    found: tuple[_Examined, ...]
    revoked: frozenset[str]
    problems: tuple[str, ...]
    """What is wrong with the bundle as a whole."""

    @property
    def skills(self) -> tuple[PublicSkill, ...]:
        return tuple(item.skill for item in self.found if item.skill is not None)

    @property
    def can_publish(self) -> bool:
        return not self.problems and not any(item.reasons for item in self.found)

    @property
    def subject_id(self) -> str:
        """All that the owner saw, with the full reference of each skill: two revisions may hold the same bytes."""
        subject = canonical_digest("skill_publish", {
            "recipient": self.recipient, "restore_epoch": self.restore_epoch, "statement": STATEMENT,
            "revoked": [*sorted(self.revoked)],
            "skills": [
                [item.row.ref.to_dict(), item.skill.name, item.skill.summary, item.skill.license,
                 [[name, digest_bytes(data)] for name, data in item.skill.files]]
                for item in self.found if item.skill is not None
            ],
        })
        return f"skill_publish.{subject.removeprefix('sha256:')}"

    def manifest(self, created_at: str) -> bytes:
        return build_manifest(
            recipient=self.recipient, created_at=created_at, skills=self.skills, revoked=self.revoked
        )

    def files(self, created_at: str) -> tuple[tuple[str, bytes], ...]:
        return (
            (MANIFEST_FILE, self.manifest(created_at)), (BUNDLE_LICENSE_FILE, bundle_license(created_at)),
            *((skill.path(name), data) for skill in self.skills for name, data in skill.files),
        )


class PublicBundle:
    """Everything runs on the owner thread."""

    def __init__(self, reader: BundleStorePort, skills: _SkillsPort, policy: _PolicyPort, clock: Clock) -> None:
        self._reader = reader
        self._skills = skills
        self._policy = policy
        self._clock = clock
        self._privacy = PrivacyFilter()

    def preview(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        plan = self._plan(owner_id, body)
        return {
            "can_publish": plan.can_publish, "problems": list(plan.problems), "recipient": plan.recipient,
            "skills": [item.view() for item in plan.found], "revoked": [*sorted(plan.revoked)], "statement": STATEMENT,
            "subject_id": plan.subject_id,
        }

    def challenge(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        plan = self._publishable(owner_id, body)
        issued = self._policy.issue_nonce(
            action=ApprovalAction.SKILL_PUBLISH, subject_id=plan.subject_id, risk_level=RiskLevel.HIGH
        )
        files = plan.files(canonical_utc(issued.expires_at - APPROVAL_TTL))
        message = ApprovalMessage(
            store_id=self._policy.store_id,
            owner_id=owner_id,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.SKILL_PUBLISH,
            subject_id=plan.subject_id,
            subject_revision=1,
            resource_digests=_signed(files),
            target_files=(),
            risk_level=RiskLevel.HIGH,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        proposal: dict[str, JsonValue] = {
            "recipient": plan.recipient, "statement": STATEMENT, "revoked": len(plan.revoked),
            "skills": [skill.public_id for skill in plan.skills], "subject_id": plan.subject_id,
        }
        return {"challenge": message.to_dict(), "proposal": proposal}

    def commit(
        self, owner_id: str, body: Mapping[str, JsonValue], message: ApprovalMessage, *, signer_id: str | None,
        channel: ApprovalChannel, new_sign_count: int | None,
    ) -> dict[str, JsonValue]:
        plan = self._publishable(owner_id, body)
        files = plan.files(canonical_utc(message.expires_at - APPROVAL_TTL))
        signed = (
            message.action, message.subject_id, message.subject_revision, message.target_files, message.risk_level,
            message.risk_policy_version, message.recovery_scope, frozenset(message.resource_digests),
        )
        current = (
            ApprovalAction.SKILL_PUBLISH, plan.subject_id, 1, (), RiskLevel.HIGH, RISK_POLICY_VERSION,
            RecoveryScope.NONE, frozenset(_signed(files)),
        )
        if signed != current:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "this is not what was signed")
        self._policy.record_skill_export(
            message, signer_id=signer_id, channel=channel, new_sign_count=new_sign_count, recipient=plan.recipient,
            manifest=files[0][1], files=_records(plan), revoked=plan.revoked,
        )
        return {"files": [{"name": name, "parts": text_parts(data.decode("utf-8"))} for name, data in files]}

    # --- internals ---------------------------------------------------------------------------------------------------

    def _publishable(self, owner_id: str, body: Mapping[str, JsonValue]) -> _Plan:
        plan = self._plan(owner_id, body)
        if not plan.can_publish:
            raise BrainError(ErrorCode.REVISION_CONFLICT, "this cannot be published")
        return plan

    def _plan(self, owner_id: str, body: Mapping[str, JsonValue]) -> _Plan:
        recipient, skill_ids = _request(body)
        epoch = self._skills.current_restore_epoch()
        if self._policy.is_skill_serving_blocked_by_dr_lock(epoch):
            raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "policy_locked")
        names = self._policy.private_names()
        blocked = self._reader.revocations(owner_id)
        found = _refuse_shared_names([self._examine(owner_id, item, names, blocked) for item in skill_ids])
        problems = []
        if not is_public_address(recipient):
            problems.append("recipient_not_a_public_https_address")
        marks = {mark for text in readings(recipient) for mark in _project_marks(text)} - {"P1_ABSOLUTE_PATH"}
        marks.update(*map(_project_marks, readings(recipient.partition("://")[2])))  # "s:/" looks like a drive
        if (
            marks or any(internal_reference(text, names) for text in readings(recipient))
            or not self._clean([("recipient", recipient)])
        ):
            problems.append("recipient_names_something_private")
        plan = _Plan(recipient, epoch, found, blocked.public_ids, ())
        files = plan.files(canonical_utc(self._clock.now()))
        if len(files) > MAX_BUNDLE_FILES:
            problems.append("too_many_files")
        # one list has to hold them all when the owner states after a loss what was ever published
        if len(blocked.public_ids | blocked.exported | {skill.public_id for skill in plan.skills}) > MAX_PUBLIC_IDS:
            problems.append("too_many_published")
        if len(canonical_json([data.decode("utf-8") for _, data in files])) > MAX_BUNDLE_BYTES:
            problems.append("bundle_too_large")
        if any(len(name) > MAX_NAME_CHARS for name, _ in files):
            problems.append("file_name_too_long")
        if not found and not plan.revoked:
            problems.append("nothing_to_publish")
        return _Plan(recipient, epoch, found, blocked.public_ids, tuple(problems))

    def _examine(
        self, owner_id: str, skill_id: str, names: frozenset[str], blocked: PublicRevocations
    ) -> _Examined:
        found = self._reader.serving_revision(skill_id, owner_id)
        if found is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        row, is_served = found
        if row.family_id in blocked.families:
            return _Examined(row, None, ("withdrawn",))
        if not is_served or row.scope is not SkillScope.OWNER or row.status is not SkillStatus.ACTIVE:
            return _Examined(row, None, ("not_in_use_in_every_repository",))
        try:
            text, others = self._skills.read_revision_content(row.ref, now=self._clock.now())
            files = (("SKILL.md", text), *sorted(others.items()))
            texts = [(name, data.decode("utf-8")) for name, data in files]
        except (BrainError, UnicodeDecodeError):
            log_failure("publish_skill_content")
            return _Examined(row, None, ("content_not_readable_text",))
        reasons, warnings = self._script(row, texts)
        licence, source, problems = _rights(row, dict(texts))
        reasons += problems
        reasons += self._origin(row)
        skill = PublicSkill(public_name(row.title), row.ref.digest, row.l0_summary, licence, files)
        if not skill.name:
            reasons.append("title_gives_no_name")
        if skill.public_id in blocked.public_ids:
            reasons.append("withdrawn")
        if len({name.casefold() for name, _ in files}) != len(files):
            reasons.append("file_names_differ_only_in_case")
        if internal_reference(skill.name, [public_name(item) for item in names]):
            reasons.append("names_something_private:public_name")
        # the name of a file is published as well
        parts = [("title", row.title), ("summary", row.l0_summary), ("public_name", skill.name)]
        parts += [(name, f"{name}\n{text}") for name, text in texts]
        for name, part in parts:
            if any(internal_reference(text, names) for text in readings(part)):
                reasons.append(f"names_something_private:{name}")
            # the origin of an import names the digest of its text, which looks like a key and is in the manifest anyway
            if not self._clean([(name, _without(part, "text_digest"))]):
                reasons.append(f"secret_found:{name}")
            if name != LICENSE_FILE or row.source is not SkillSource.CATALOG_IMPORTED:
                # the address of the author is meant to be there
                looked_at = readings(_without(part, "source"))
                reasons += [f"{mark}:{name}" for text in looked_at for mark in _project_marks(text)]
        return _Examined(row, skill, tuple(dict.fromkeys(reasons)), warnings)

    def _script(self, row: SkillRevisionView, texts: Sequence[tuple[str, str]]) -> tuple[list[str], tuple[str, ...]]:
        runnable = {item.relpath for item in row.resources if item.executable}
        try:
            others = tuple(
                SkillResourceInput(name=name, encoding="utf-8", content=text, executable=name in runnable)
                for name, text in texts[1:]
            )
            main_text = SkillResourceInput(name="main.md", encoding="utf-8", content=texts[0][1], executable=False)
        except BrainError:
            return ["file_not_allowed"], ()
        found = classify_skill_risk(skill_md_text=texts[0][1].lstrip("\ufeff"), resources=others).reasons
        # what counts as binary is only looked for in the other files
        as_file = classify_skill_risk(skill_md_text="", resources=(main_text,)).reasons
        is_script = any(reason.startswith(_SCRIPT) for reason in (*found, *as_file))
        return (["has_a_script"] if is_script else []), tuple(item for item in found if not item.startswith(_SCRIPT))

    def _origin(self, row: SkillRevisionView) -> list[str]:
        """Not known counts as not allowed.

        ``provider_egress`` of the source repositories is not asked: it is about what the brain sends by itself, and
        here the owner read every byte and signed it for this one recipient.
        """
        found = self._reader.provenance(row.ref)
        reasons = [f"origin_unknown:{item}" for item in found.unknown]
        if row.source is SkillSource.CATALOG_IMPORTED:
            return reasons
        if found.third_party:
            reasons.append("derived_from_third_party")
        restrictions = self._reader.restrictions()
        repos = self._policy.snapshot().repo_policies
        known = all(
            (repo := repos.get(source.repo_id)) is not None and repo.owner_id == source.owner_id
            and not restrictions.is_restricted(source)
            for source in found.sources
        )
        if not found.sources or not known or has_restricted_skill_lineage(
            self._skills, row.ref, policy=self._policy, restrictions=restrictions
        ):
            reasons.append("origin_may_not_leave")
        return reasons

    def _clean(self, parts: Sequence[tuple[str, str]]) -> bool:
        for _name, text in parts:
            try:
                apply_skill_privacy_op(
                    self._privacy, title="", when_to_use="", procedure=text, pitfalls="", verification="",
                    harness_notes=None, tags=(), capabilities=(), resources=(), fpolicy=FilterPolicy(),
                )
            except BrainError as err:
                if err.code is not ErrorCode.INVALID_INPUT:
                    raise
                return False
        return True


def _request(body: Mapping[str, JsonValue]) -> tuple[str, tuple[str, ...]]:
    recipient, raw = body.get("to"), body.get("skill_ids")
    if set(body) != {"to", "skill_ids"} or not isinstance(recipient, str) or not isinstance(raw, list):
        raise _invalid()
    skill_ids = tuple(item for item in raw if isinstance(item, str) and item)
    if len(skill_ids) != len(raw) or len(set(skill_ids)) != len(raw) or len(raw) > MAX_PUBLISHED_SKILLS:
        raise _invalid()
    return recipient, skill_ids


def _refuse_shared_names(found: Sequence[_Examined]) -> tuple[_Examined, ...]:
    names = [item.skill.name for item in found if item.skill is not None]
    return tuple(
        _Examined(item.row, item.skill, (*item.reasons, "name_used_twice"), item.warnings)
        if item.skill is not None and names.count(item.skill.name) > 1 else item
        for item in found
    )


def _rights(row: SkillRevisionView, files: Mapping[str, str]) -> tuple[str, str, list[str]]:
    """The licence, the address it came from, and why it may not be given away."""
    if row.source is not SkillSource.CATALOG_IMPORTED:
        # the bundle gives a meaning to these two names; what any other file says is for the owner to read
        named = not {LICENSE_FILE.casefold(), ORIGIN_FILE.casefold()}.isdisjoint(name.casefold() for name in files)
        return OWN_LICENSE, "", ["has_a_licence_or_origin_file"] if named else []
    try:
        origin = parse_json(files[ORIGIN_FILE].encode("utf-8"))
        licence, source, digest = (str(origin[key]) for key in ("license", "source", "text_digest"))  # type: ignore[index,call-overload]
    except (KeyError, TypeError, BrainError):
        return "", "", ["licence_or_origin_missing"]
    wrong = []
    if licence not in LICENSES or not files.get(LICENSE_FILE, "").strip():
        wrong.append("licence_or_origin_missing")
    if digest != digest_bytes(files["SKILL.md"].encode("utf-8")):
        wrong.append("origin_of_another_text")
    if not is_public_address(source):
        wrong.append("source_not_a_public_https_address")
    return licence, source, wrong


def _without(part: str, key: str) -> str:
    """``part`` without this one field, when it is the ``ORIGIN.json`` of an import."""
    name, _, text = part.partition("\n")
    if name != ORIGIN_FILE:
        return part
    try:
        origin = parse_json(text.encode("utf-8"))
    except BrainError:
        return part
    if not isinstance(origin, dict):
        return part
    return f"{name}\n{canonical_json({**origin, key: ''}).decode('utf-8')}"


def _project_marks(text: str) -> tuple[str, ...]:
    return detect_project_content_p1_p5(
        title="", when_to_use="", procedure=text, pitfalls="", verification="", harness_notes=None, resources=()
    )


def _signed(files: Sequence[tuple[str, bytes]]) -> tuple[ResourceDigest, ...]:
    return tuple(ResourceDigest(name, digest_bytes(data)) for name, data in files)


def _records(plan: _Plan) -> tuple[ExportedFile, ...]:
    return tuple(
        ExportedFile(item.skill.public_id, item.row.family_id, item.row.ref, name, digest_bytes(data))
        for item in plan.found if item.skill is not None for name, data in item.skill.files
    )


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


__all__ = ["PublicBundle"]
