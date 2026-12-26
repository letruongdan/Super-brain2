"""Unlock skills and lessons after a restore that lost the policy store, with one signature (spec 5.7, 8.7).

Such a restore may have lost records of what was revoked or quarantined, so nothing is served until the owner has seen
everything the main store holds. The answer names every revision and every lesson. It is worked out again from the
stores when the signature arrives, so whatever changed since the list was printed makes the signature useless.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from superbrain.core._json_parse import MAX_WIRE_ARRAY_LEN
from superbrain.core._kernel_approval import (
    RISK_POLICY_VERSION,
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    RecoveryScope,
    RiskLevel,
    classify_policy_change_risk,
    policy_change_subject_id,
)
from superbrain.core.canonical import canonical_digest, canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ResourceDigest, SkillRef, SkillStatus
from superbrain.domain.lessons.serving import ServingRule
from superbrain.domain.public_bundle import checked_public_ids
from superbrain.ports.lessons import LessonState
from superbrain.ports.recovery import (
    KnownLesson,
    KnownSkill,
    LessonDisposition,
    LessonFate,
    RecoveryPolicyPort,
    RecoveryStorePort,
)

MAX_PAGE_BYTES = 800_000
"""Below the 1 MiB limit of one message."""
ACTIVE_AGAIN, COULD_LATER, STILL_BLOCKED, DROPPED = "active_again", "could_later", "still_blocked", "dropped"
_READABLE_SKILLS = (SkillStatus.ACTIVE, SkillStatus.DORMANT)
_CLOSED_SKILLS = (SkillStatus.REVOKED, SkillStatus.REJECTED)


@dataclass(frozen=True)
class _Plan:
    rows: tuple[dict[str, JsonValue], ...]
    revoked: tuple[SkillRef, ...]
    quarantined: tuple[SkillRef, ...]
    confirmed: tuple[SkillRef, ...]
    digests: tuple[str, ...]
    lessons: tuple[LessonDisposition, ...]
    published: frozenset[str] | None

    @property
    def shown_digest(self) -> str:
        return canonical_digest("recovery_list", {
            "rows": list(self.rows), "quarantine": list(self.digests),
            "published": None if self.published is None else [*sorted(self.published)],
        })

    @property
    def counts(self) -> dict[str, JsonValue]:
        groups = [str(row["group"]) for row in self.rows]
        return {name: groups.count(name) for name in (ACTIVE_AGAIN, COULD_LATER, STILL_BLOCKED, DROPPED)}


class Recovery:
    """Everything runs on the owner thread."""

    def __init__(self, store: object, reader: RecoveryStorePort, policy: RecoveryPolicyPort) -> None:
        self._store = store
        self._reader = reader
        self._policy = policy

    def show(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        """One page of the list, from row ``start``. Every page says which list it belongs to."""
        self._check_owner(owner_id)
        if set(body) - {"drop", "quarantine", "published", "start"}:
            raise _invalid()
        if not self._locked():
            return {"locked": False}
        start = body.get("start", 0)
        if type(start) is not int or start < 0:
            raise _invalid()
        plan = self._plan(body)
        page: list[JsonValue] = []
        size = 0
        for row in plan.rows[start:]:
            size += len(canonical_json(row))
            if page and (size > MAX_PAGE_BYTES or len(page) == MAX_WIRE_ARRAY_LEN):
                break
            page.append(row)
        end = start + len(page)
        return {
            "locked": True, "rows": page, "next": end if end < len(plan.rows) else None, "counts": plan.counts,
            "quarantine": list(plan.digests), "list_digest": plan.shown_digest,
            "published_needed": self._policy.published_statement_needed(),
        }

    def status(self, owner_id: str) -> dict[str, JsonValue]:
        self._check_owner(owner_id)
        return {"locked": self._locked()}

    def challenge(self, owner_id: str, body: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
        self._check_owner(owner_id)
        plan = self._plan(self._locked_body(body))
        subject, digest, _revision, _epoch = self._subject(plan)
        risk = _risk()
        issued = self._policy.issue_nonce(action=ApprovalAction.POLICY_CHANGE, subject_id=subject, risk_level=risk)
        message = ApprovalMessage(
            store_id=self._policy.store_id,
            owner_id=owner_id,
            trust_generation=issued.trust_generation,
            action=ApprovalAction.POLICY_CHANGE,
            subject_id=subject,
            subject_revision=1,
            resource_digests=(ResourceDigest("policy_diff", digest),),
            target_files=(),
            risk_level=risk,
            risk_policy_version=RISK_POLICY_VERSION,
            recovery_scope=RecoveryScope.NONE,
            nonce=issued.nonce,
            expires_at=issued.expires_at,
        )
        return {
            "challenge": message.to_dict(),
            "proposal": {
                "unlock": plan.counts, "quarantine": list(plan.digests), "list_digest": plan.shown_digest,
                "published": len(plan.published or ()),
            },
        }

    def commit(
        self, owner_id: str, body: Mapping[str, JsonValue], message: ApprovalMessage, *, signer_id: str | None,
        channel: ApprovalChannel, new_sign_count: int | None,
    ) -> dict[str, JsonValue]:
        self._check_owner(owner_id)
        plan = self._plan(self._locked_body(body))
        _subject, digest, revision, epoch = self._subject(plan)
        self._policy.reconcile_skill_blocks(
            store=self._store, base_policy_revision=revision, base_restore_epoch=epoch,
            snapshot_coverage_digest=digest, approval=message, signer_id=signer_id, channel=channel,
            new_sign_count=new_sign_count, reapplied_revocations=plan.revoked,
            reapplied_quarantines=plan.quarantined, reapplied_quarantined_digests=plan.digests,
            confirmed_active_refs=plan.confirmed, lessons=plan.lessons, shown_digest=plan.shown_digest,
            published=plan.published,
        )
        return {"locked": self._locked(), "counts": plan.counts}

    # --- internals ---------------------------------------------------------------------------------------------------

    def _check_owner(self, owner_id: str) -> None:
        """The list holds the skills and lessons of every owner of this store."""
        if self._policy.store_owner() != owner_id:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")

    def _locked(self) -> bool:
        return self._policy.is_skill_serving_blocked_by_dr_lock(self._reader.restore_epoch())

    def _locked_body(self, body: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
        if set(body) - {"drop", "quarantine", "published"}:
            raise _invalid()
        if not self._locked():
            raise BrainError(ErrorCode.REVISION_CONFLICT, "nothing is locked")
        if self._policy.published_statement_needed() != ("published" in body):
            raise BrainError(ErrorCode.INVALID_INPUT, "what was published before the loss has to be stated")
        return body

    def _subject(self, plan: _Plan) -> tuple[str, str, int, int]:
        revision, epoch = self._policy.policy_revision(), self._reader.restore_epoch()
        digest = self._policy.reconcile_digest(
            store_refs=(*plan.revoked, *plan.quarantined, *plan.confirmed), reapplied_revocations=plan.revoked,
            reapplied_quarantines=plan.quarantined, reapplied_quarantined_digests=plan.digests,
            confirmed_active_refs=plan.confirmed, lessons=plan.lessons, shown_digest=plan.shown_digest,
            published=plan.published,
        )
        subject = policy_change_subject_id(
            repo_id_or_global="global", base_policy_revision=revision,
            base_trust_generation=self._policy.trust_generation(), base_restore_epoch=epoch, policy_diff_digest=digest,
        )
        return subject, digest, revision, epoch

    def _plan(self, body: Mapping[str, JsonValue]) -> _Plan:
        drop, digests = _names(body.get("drop")), _names(body.get("quarantine"))
        skills, lessons = self._reader.skills(), self._reader.lessons()
        known = {item.ref.skill_id for item in skills} | {item.ref.lesson_id for item in lessons}
        parts = {digest for item in skills for digest in _digests(item)} | {item.body_digest for item in lessons}
        if not drop <= known or not digests <= parts:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        # The brain refuses every revision with the digest of a revoked one, so dropping a skill drops its copies.
        dropped = {item.ref.digest for item in skills if item.ref.skill_id in drop}
        gone = dropped | {item.ref.digest for item in skills if self._revoked(item)}
        revoked = {item.ref for item in skills if item.ref.digest in gone}
        quarantined = self._quarantined(skills, revoked, digests)
        rows = [_skill_row(item, _group(item, dropped, revoked, quarantined)) for item in skills]
        answers = tuple(self._answer(item, drop, digests) for item in lessons)
        groups = self._lesson_groups(answers, drop)
        rows += [_lesson_row(answer, group) for answer, group in zip(answers, groups, strict=True)]
        return _Plan(
            tuple(rows), tuple(item.ref for item in skills if item.ref in revoked),
            tuple(item.ref for item in skills if item.ref in quarantined),
            tuple(item.ref for item in skills if item.ref not in revoked | quarantined), tuple(sorted(digests)),
            answers, checked_public_ids(body["published"]) if "published" in body else None,
        )

    def _revoked(self, item: KnownSkill) -> bool:
        ref = item.ref
        return item.status == SkillStatus.REVOKED or self._policy.is_skill_revoked(
            skill_id=ref.skill_id, revision_epoch=ref.revision_epoch, revision=ref.revision, digest=ref.digest
        )

    def _quarantined(
        self, skills: tuple[KnownSkill, ...], revoked: set[SkillRef], digests: frozenset[str]
    ) -> set[SkillRef]:
        """A quarantine covers bytes, so it reaches every revision that holds them. Keeping a revision quarantined
        also quarantines the digest of the whole skill, which another revision may share."""
        blocked = {digest for item in skills for digest in _digests(item) if self._policy.is_quarantined(digest)}
        blocked |= digests | {item.ref.digest for item in skills if item.status == SkillStatus.QUARANTINED}
        blocked |= {item.ref.digest for item in skills if item.ref not in revoked and blocked & set(_digests(item))}
        return {item.ref for item in skills if item.ref not in revoked and blocked & set(_digests(item))}

    def _answer(self, item: KnownLesson, drop: frozenset[str], digests: frozenset[str]) -> LessonDisposition:
        if item.ref.lesson_id in drop or self._known_revoked(item):
            return LessonDisposition(item, LessonFate.REVOKED)
        if item.body_digest in digests or self._policy.is_quarantined(item.body_digest):
            return LessonDisposition(item, LessonFate.BLOCKED)
        # A text that was erased or lost may come back with a later restore, and the owner would never have seen it.
        return LessonDisposition(item, LessonFate.REVOKED if item.lesson is None else LessonFate.CONFIRMED)

    def _known_revoked(self, item: KnownLesson) -> bool:
        return item.state == LessonState.REVOKED or self._policy.is_lesson_revoked(item.ref.lesson_id)

    def _lesson_groups(self, answers: tuple[LessonDisposition, ...], drop: frozenset[str]) -> list[str]:
        """What agents can get, by the rule that decides it (``ServingRule``) and the revocations of this answer. The
        conditions of a lesson are left out: they depend on the task that asks."""
        closed = {answer.lesson.text_key for answer in answers if answer.fate is LessonFate.REVOKED}
        rules: dict[str, ServingRule] = {}
        groups: list[str] = []
        for answer in answers:
            item = answer.lesson
            if answer.fate is LessonFate.CONFIRMED and item.lesson is not None:
                if item.owner_id not in rules:
                    facts = self._reader.serving_facts(item.owner_id)
                    rules[item.owner_id] = ServingRule(
                        replace(facts, withdrawn_texts=facts.withdrawn_texts | closed)
                    )
                refused = rules[item.owner_id].refusal(item.lesson, written_here=True)
                groups.append(COULD_LATER if refused else ACTIVE_AGAIN)
            elif item.ref.lesson_id in drop or not (answer.fate is LessonFate.BLOCKED or self._known_revoked(item)):
                groups.append(DROPPED)
            else:
                groups.append(STILL_BLOCKED)
        return groups


def _digests(item: KnownSkill) -> tuple[str, ...]:
    return (item.ref.digest, *(digest for _name, digest in item.files))


def _group(item: KnownSkill, dropped: set[str], revoked: set[SkillRef], quarantined: set[SkillRef]) -> str:
    if item.ref.digest in dropped:
        return DROPPED
    if item.ref in revoked or item.ref in quarantined or item.status in _CLOSED_SKILLS:
        return STILL_BLOCKED
    return ACTIVE_AGAIN if item.status in _READABLE_SKILLS else COULD_LATER


def _skill_row(item: KnownSkill, group: str) -> dict[str, JsonValue]:
    ref = item.ref
    return {
        "group": group, "kind": "skill", "id": ref.skill_id, "name": item.name, "status": item.status,
        "owner_id": item.owner_id, "revision": ref.revision, "revision_epoch": ref.revision_epoch,
        "digest": ref.digest, "files": [{"name": name, "digest": digest} for name, digest in item.files],
    }


def _lesson_row(answer: LessonDisposition, group: str) -> dict[str, JsonValue]:
    item = answer.lesson
    ref = item.ref
    return {
        "group": group, "kind": "lesson", "id": ref.lesson_id, "name": item.title, "status": item.state,
        "owner_id": item.owner_id, "revision": ref.revision, "revision_epoch": ref.revision_epoch,
        "digest": ref.digest, "files": [{"name": "text", "digest": item.body_digest}],
    }


def _names(value: JsonValue) -> frozenset[str]:
    if value is None:
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise _invalid()
    return frozenset(str(item) for item in value)


def _risk() -> RiskLevel:
    return classify_policy_change_risk(
        widens_capture_or_egress=False, sets_review_harness_or_command=False, reconcile_accounting=False,
        reconcile_skill_blocks=True,
    )


def _invalid() -> BrainError:
    return BrainError(ErrorCode.INVALID_INPUT, "invalid input")


__all__ = ["Recovery"]
