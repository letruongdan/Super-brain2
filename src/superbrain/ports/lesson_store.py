"""Ports of the lesson repository and of the policy store's part in lesson decisions (spec 8.3, 8.5, 11.3).

Every ``tx_`` call belongs to the caller's write transaction."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from superbrain.core._kernel_approval import (
    ApprovalAction,
    ApprovalChannel,
    ApprovalMessage,
    ApprovalReceipt,
    IssuedNonce,
    RiskLevel,
)
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.handoff import ArtifactGetRecord
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lessons import AgentReport, Lesson, LessonChange, LessonRef, OsFamily


@dataclass(frozen=True)
class StoredLesson:
    """``lesson`` is ``None`` when its text was erased or quarantined: the lesson is still known, but not readable."""

    ref: LessonRef
    lesson: Lesson | None


@dataclass(frozen=True)
class OwnedLessons:
    """``damaged`` names the lessons whose text file is missing or changed. A damaged lesson that was revoked, and
    one whose text was erased or quarantined, is in neither list: nothing is left to decide about it."""

    readable: tuple[Lesson, ...]
    damaged: tuple[str, ...] = ()


class LessonVerdict(StrEnum):
    """What the agent of a task said about a lesson. It is that agent's word and verifies nothing."""

    USEFUL = "useful"
    WRONG = "wrong"


@dataclass(frozen=True)
class LessonTally:
    """How many tasks said what about one revision of a lesson. ``text_key`` is that of the lesson."""

    text_key: str
    useful: int = 0
    wrong: int = 0


@dataclass(frozen=True)
class ServingFacts:
    """What decides, besides a lesson itself, whether agents may receive it; read once for all lessons of an owner."""

    tallies: Mapping[str, LessonTally]
    """By lesson ID, for the lessons somebody said something about."""
    withdrawn_texts: frozenset[str]
    """The ``text_key`` of every lesson the owner or a policy took out of use, whichever store remembers it."""
    earlier: tuple[LessonTally, ...] = ()
    """What was said about revisions the owner has narrowed since. It no longer counts for the lesson itself."""


@dataclass(frozen=True)
class FeedbackSource:
    """Who said something about a lesson, and in which outcome or episode. All of it is set by the server."""

    task_id: str
    owner_id: str
    repo_id: str
    harness_id: str
    source_id: str


class LessonStorePort(Protocol):
    """What taking lessons from agents and handing them out needs."""

    @property
    def os_family(self) -> OsFamily | None:
        """The operating system the brain and its agents run on; ``None`` when lessons have no name for it."""
        ...

    def current_restore_epoch(self) -> int: ...

    def reader(self) -> object:
        """Stands in for a transaction where nothing is written."""
        ...

    def serving_blocked(self) -> bool:
        """True while a restore left it unknown what had been revoked or quarantined."""
        ...

    def tx_readable(self, tx: object, lesson_id: str, *, owner_id: str) -> Lesson | None:
        """The lesson, or ``None`` when this owner has none by that ID or it cannot be read, whatever the reason: a
        failure to read one lesson is logged and never decides about anything else."""
        ...

    def tx_named(self, tx: object, lesson_id: str, *, owner_id: str) -> Lesson | None:
        """The lesson a caller says something about. ``None`` only when this owner has none by that ID, or its text
        was erased or quarantined; any failure to read it is raised, so that the caller is not told it was kept."""
        ...

    def tx_offerable(self, tx: object, owner_id: str, repo_id: str) -> Iterator[Lesson]:
        """The active lessons, then the candidates written in this repository, each last changed first. The rule of
        ``tx_readable`` leaves out what cannot be read. ``domain.lessons.serving`` still decides about each one."""
        ...

    def tx_serving_facts(self, tx: object, owner_id: str) -> ServingFacts: ...

    def tx_was_handed_out(self, tx: object, task_id: str, ref: LessonRef) -> bool:
        """True when this very revision was recorded as handed out in this task."""
        ...

    def tx_record_verdict(
        self, tx: object, lesson: Lesson, verdict: LessonVerdict, source: FeedbackSource, *, now: datetime
    ) -> None:
        """Remember the verdict about the current revision; the second one of the same task changes nothing."""
        ...

    def tx_task_repo(self, tx: object, task_id: str) -> str | None: ...

    def tx_record_handout(self, tx: object, record: ArtifactGetRecord, *, now: datetime) -> None:
        """Remember which revision was handed out in which task. A lesson offered by ``prepare_task`` has the ID
        of the delivery, a dot and its place in the list."""
        ...

    def handouts(self, delivery_id: str) -> tuple[ArtifactGetRecord, ...]:
        """The lessons offered with this delivery, in order."""
        ...

    def needs_no_blob(self, lesson: Lesson) -> bool:
        """True iff submitting ``lesson`` cannot store new text: an identical one exists, or its text is quarantined."""
        ...

    def tx_find_identical(self, tx: KernelTx, lesson: Lesson) -> StoredLesson | None:
        """The oldest lesson of the same owner with the same ``duplicate_key``."""
        ...

    def tx_add(self, tx: KernelTx, change: LessonChange, *, now: datetime) -> None:
        """Store a newly proposed lesson; ``Lesson.body`` must already be staged as a blob."""
        ...

    def tx_merge(self, tx: KernelTx, before: Lesson, merged: Lesson, *, now: datetime) -> None:
        """Add the origins of a duplicate to ``before``; ``REVISION_CONFLICT`` when ``before`` is not current."""
        ...


@dataclass(frozen=True)
class LessonRevocation:
    ref: LessonRef
    text_key: str


@dataclass(frozen=True)
class CapturedCall:
    """One captured notification about a shell command or a file edit, as the hook saw it."""

    producer_stream: str
    sequence: int
    session_ref: str | None
    finished: bool
    """False for the start of a call, True for its result."""
    recorded_at: str
    """Always with six digits, so comparing two of these as text compares the times."""
    payload: Mapping[str, JsonValue] | None
    """``None`` when the text is no longer kept."""
    facts: Mapping[str, JsonValue]


@dataclass(frozen=True)
class CapturedGap:
    """Notifications known to be missing from a stream, from ``sequence`` on."""

    producer_stream: str
    sequence: int
    count: int


@dataclass(frozen=True)
class CapturedStretch:
    """One stretch of work. What lies between two stretches was not read, so they are never joined."""

    calls: tuple[CapturedCall, ...]
    gaps: tuple[CapturedGap, ...]


class LessonDecisionStorePort(Protocol):
    """What deciding about lessons needs from the main store."""

    def current_restore_epoch(self) -> int: ...

    def serving_blocked(self) -> bool:
        """True after a disaster restore of the policy store, until the owner has reconciled it."""
        ...

    def transaction(self) -> AbstractContextManager[object]: ...

    def tx_check_new_text(self, tx: object, lesson: Lesson) -> None:
        """Refuse a new revision whose text is quarantined, or that repeats another lesson, readable or not."""
        ...

    def stage_body(self, lesson: Lesson) -> None:
        """Write the text blob of a new revision before the transaction that stores it."""
        ...

    def tx_owned(self, tx: object, owner_id: str) -> OwnedLessons:
        """Every lesson of the owner, oldest first."""
        ...

    def tx_serving_facts(self, tx: object, owner_id: str) -> ServingFacts: ...

    def tx_handout_counts(self, tx: object, owner_id: str) -> Mapping[str, int]:
        """In how many tasks each lesson was handed out, whatever the revision."""
        ...

    def tx_apply(self, tx: object, before: Lesson, change: LessonChange, *, now: datetime) -> None:
        """Store the result of a decision; ``REVISION_CONFLICT`` when ``before`` is not current."""
        ...

    def tx_work_on(
        self, tx: object, reports: Sequence[AgentReport], owner_id: str
    ) -> tuple[CapturedStretch, ...]:
        """What the hook captured in the checkout of each report's task, from the start of the task to the last
        submission of that session. Only the newest part when there is a lot. Anything stored but left out inside a
        stretch counts as a gap."""
        ...


class LessonPolicyPort(Protocol):
    @property
    def store_id(self) -> str: ...

    def issue_nonce(self, *, action: ApprovalAction, subject_id: str, risk_level: RiskLevel) -> IssuedNonce: ...

    def revoked_with_text(self, owner_id: str, text_key: str) -> tuple[LessonRef, ...]:
        """Revoked lessons with this claim, also when the main store no longer has them."""
        ...

    def consume_lesson_approval(
        self, approval: ApprovalMessage, *, signer_id: str | None, channel: ApprovalChannel,
        new_sign_count: int | None = None, revocation: LessonRevocation | None = None,
    ) -> ApprovalReceipt:
        """Spend the approval once; ``revocation`` is recorded in the same transaction."""
        ...
