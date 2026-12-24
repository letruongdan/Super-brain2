"""Ports of the lesson repository and of the policy store's part in lesson decisions (spec 8.3, 8.5, 11.3).

Every ``tx_`` call belongs to the caller's write transaction."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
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
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lessons import AgentReport, Lesson, LessonChange, LessonRef


@dataclass(frozen=True)
class StoredLesson:
    """``lesson`` is ``None`` when its text was erased or quarantined: the lesson is still known, but not readable."""

    ref: LessonRef
    lesson: Lesson | None


@dataclass(frozen=True)
class OwnedLessons:
    """``damaged`` names the lessons whose stored row or text is lost or changed. A damaged lesson that was revoked, and
    one whose text was erased or quarantined, is in neither list: nothing is left to decide about it."""

    readable: tuple[Lesson, ...]
    damaged: tuple[str, ...] = ()


class LessonStorePort(Protocol):
    def current_restore_epoch(self) -> int: ...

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
