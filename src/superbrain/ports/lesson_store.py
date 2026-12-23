"""Port of the lesson repository (spec 8.5). Every ``tx_`` call belongs to the caller's write transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from superbrain.ports.kernel import KernelTx
from superbrain.ports.lessons import Lesson, LessonChange, LessonRef


@dataclass(frozen=True)
class StoredLesson:
    """``lesson`` is ``None`` when its text was erased or quarantined: the lesson is still known, but not readable."""

    ref: LessonRef
    lesson: Lesson | None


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
