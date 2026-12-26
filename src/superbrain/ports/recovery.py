"""What unlocking needs after a restore that lost the policy store: every skill and lesson, and one signed answer."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from superbrain.core._kernel_approval import ApprovalAction, ApprovalChannel, ApprovalMessage, IssuedNonce, RiskLevel
from superbrain.core._kernel_skills import SkillRef
from superbrain.ports.lesson_store import ServingFacts
from superbrain.ports.lessons import Lesson, LessonRef


@dataclass(frozen=True)
class KnownSkill:
    """One revision, whoever owns it. ``files`` are the parts a quarantine can name, ``SKILL.md`` first."""

    ref: SkillRef
    owner_id: str
    name: str
    status: str
    files: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class KnownLesson:
    """``lesson`` is ``None`` when the text cannot be read, whatever the reason."""

    ref: LessonRef
    owner_id: str
    state: str
    lesson: Lesson | None
    text_key: str
    body_digest: str

    @property
    def title(self) -> str | None:
        return None if self.lesson is None else self.lesson.title


class LessonFate(StrEnum):
    REVOKED = "revoked"
    BLOCKED = "blocked"
    CONFIRMED = "confirmed"


@dataclass(frozen=True)
class LessonDisposition:
    """What the signed answer says about one lesson. ``BLOCKED`` is a quarantine, and ``CONFIRMED`` needs a text
    the owner could read."""

    lesson: KnownLesson
    fate: LessonFate


class RecoveryStorePort(Protocol):
    def restore_epoch(self) -> int: ...

    def skills(self) -> tuple[KnownSkill, ...]: ...

    def lessons(self) -> tuple[KnownLesson, ...]: ...

    def serving_facts(self, owner_id: str) -> ServingFacts: ...


class RecoveryPolicyPort(Protocol):
    @property
    def store_id(self) -> str: ...

    def store_owner(self) -> str | None: ...

    def policy_revision(self) -> int: ...

    def trust_generation(self) -> int: ...

    def is_skill_serving_blocked_by_dr_lock(self, live_restore_epoch: int) -> bool: ...

    def is_skill_revoked(self, *, skill_id: str, revision_epoch: int, revision: int, digest: str) -> bool: ...

    def is_lesson_revoked(self, lesson_id: str) -> bool: ...

    def is_quarantined(self, digest: str) -> bool: ...

    def published_statement_needed(self) -> bool:
        """Whether the record of what was published was lost, so the owner has to say it."""
        ...

    def issue_nonce(self, *, action: ApprovalAction, subject_id: str, risk_level: RiskLevel) -> IssuedNonce: ...

    def reconcile_digest(
        self, *, store_refs: Iterable[SkillRef], reapplied_revocations: Iterable[SkillRef],
        reapplied_quarantines: Iterable[SkillRef], reapplied_quarantined_digests: Iterable[str],
        confirmed_active_refs: Iterable[SkillRef], lessons: Sequence[LessonDisposition], shown_digest: str,
        published: Collection[str] | None,
    ) -> str:
        """What the owner signs: the whole answer and the list that was shown."""
        ...

    def reconcile_skill_blocks(
        self, *, store: object, base_policy_revision: int, base_restore_epoch: int, snapshot_coverage_digest: str,
        approval: ApprovalMessage, signer_id: str | None, channel: ApprovalChannel, new_sign_count: int | None = None,
        reapplied_revocations: Iterable[SkillRef] = (), reapplied_quarantines: Iterable[SkillRef] = (),
        reapplied_quarantined_digests: Iterable[str] = (), confirmed_active_refs: Iterable[SkillRef] = (),
        lessons: Sequence[LessonDisposition] = (), shown_digest: str | None = None,
        published: Collection[str] | None = None,
    ) -> object:
        """Spend the approval, write every block it names and open the lock, in one transaction."""
        ...


__all__ = [
    "KnownLesson",
    "KnownSkill",
    "LessonDisposition",
    "LessonFate",
    "RecoveryPolicyPort",
    "RecoveryStorePort",
]
