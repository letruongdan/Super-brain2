"""What an agent says about lessons it received: useful in ``record_outcome``, wrong in ``submit_episode`` (spec 8.3).

A verdict that does not count (an unknown lesson, one this task never received, a revision that is no longer current)
is left out without a word, so the reply does not tell which lessons exist. A lesson that cannot be read is another
matter: the call fails and nothing is stored, because a reply of "stored" would lose the report for good.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime

from superbrain.application._lessons_delivery import LessonGate
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import ObjectRef, require_opaque_id
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lesson_store import FeedbackSource, LessonStorePort, LessonVerdict
from superbrain.ports.lessons import AgentReport, Lesson

LESSON_WRONG_KIND = "lesson_wrong"
"""The evidence kind that reports a lesson as wrong; every lesson says how to use it."""


def _written_by(lesson: Lesson, task_id: str) -> bool:
    return any(isinstance(item, AgentReport) and item.task_id == task_id for item in lesson.evidence)


def record_useful(
    store: LessonStorePort, tx: KernelTx, applied: Iterable[ObjectRef], source: FeedbackSource, *, now: datetime
) -> None:
    """Count the lessons a successful task names. The task that wrote a lesson does not count for it, and a lesson
    that is no longer served cannot be brought back this way."""
    gate = LessonGate(store, tx, owner_id=source.owner_id, repo_id=source.repo_id)
    for ref in applied:
        lesson = store.tx_named(tx, ref.id, owner_id=source.owner_id)
        if (
            lesson is not None
            and (ref.revision, ref.digest) == (lesson.revision, lesson.ref.digest)
            and ref.revision_epoch in (None, lesson.revision_epoch)
            and not _written_by(lesson, source.task_id)
            and store.tx_was_handed_out(tx, source.task_id, lesson.ref)
            and not gate.refusal(lesson)
        ):
            store.tx_record_verdict(tx, lesson, LessonVerdict.USEFUL, source, now=now)


def lessons_called_wrong(evidence: Iterable[JsonValue]) -> tuple[str, ...]:
    """The lesson IDs named as wrong, each once. Nothing else is taken from evidence before the privacy filter."""
    named: dict[str, None] = {}
    for item in evidence:
        if not isinstance(item, Mapping) or item.get("kind") != LESSON_WRONG_KIND:
            continue
        data = item.get("data")
        try:
            named[require_opaque_id(data.get("lesson_id") if isinstance(data, Mapping) else None)] = None
        except BrainError:
            continue
    return tuple(named)


def record_wrong(
    store: LessonStorePort, tx: KernelTx, lesson_ids: Iterable[str], source: FeedbackSource, *, now: datetime
) -> None:
    """Count the lessons this task calls wrong: those it received as they are now, and those it wrote itself."""
    for lesson_id in lesson_ids:
        lesson = store.tx_named(tx, lesson_id, owner_id=source.owner_id)
        if lesson is not None and (
            _written_by(lesson, source.task_id) or store.tx_was_handed_out(tx, source.task_id, lesson.ref)
        ):
            store.tx_record_verdict(tx, lesson, LessonVerdict.WRONG, source, now=now)


__all__ = ["LESSON_WRONG_KIND", "lessons_called_wrong", "record_useful", "record_wrong"]
