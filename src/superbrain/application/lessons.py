"""Take the lesson an agent submits with an episode into the store, once (spec 8.1, 8.5)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy, ObjectRef
from superbrain.domain.lessons.lifecycle import absorb_duplicate, propose
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lesson_store import LessonStorePort
from superbrain.ports.lessons import AgentReport, LessonConditions, LessonKind, LessonRef

LESSON_REF_KIND = "lesson"
_UNDECLARED_KIND = LessonKind.WORLD
"""The wire cannot say what kind of lesson it is. This kind needs the owner's word, so nothing verifies by accident."""

ApplyLesson = Callable[[KernelTx], ObjectRef | None]


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BrainError(ErrorCode.INVALID_INPUT, "candidate_lesson needs a title and content")
    return value


def _object_ref(ref: LessonRef) -> ObjectRef:
    return ObjectRef(
        kind=LESSON_REF_KIND, id=ref.lesson_id, revision=ref.revision, digest=ref.digest,
        revision_epoch=ref.revision_epoch,
    )


def prepare_lesson(
    store: LessonStorePort, privacy: PrivacyFilter, raw: JsonValue, *,
    policy: FilterPolicy, owner_id: str, task_id: str, session_ref: str, now: datetime,
) -> tuple[tuple[bytes, ...], ApplyLesson]:
    """The text blob to stage, if any, and what to do in the submission's transaction. ``owner_id``, ``task_id`` and
    ``session_ref`` come from the server; through the task the lesson keeps the lineage of everything served there.

    A lesson that breaks a rule is ``INVALID_INPUT``; one whose text was erased or quarantined is left out
    by ``apply``. Text that will not be stored is not staged either, so erased words do not return to the disk."""
    filtered = privacy.apply(raw, policy).value
    if not isinstance(filtered, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate_lesson")
    conditions = filtered.get("conditions", [])
    if not isinstance(conditions, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate_lesson")
    report = AgentReport(task_id, session_ref.removeprefix("sha256:"))
    change = propose(
        lesson_id=new_id(),
        revision_epoch=store.current_restore_epoch(),
        owner_id=owner_id,
        kind=_UNDECLARED_KIND,
        title=_text(filtered.get("title")),
        content=_text(filtered.get("content")),
        conditions=LessonConditions(other=tuple(_text(item) for item in conditions)),
        report=report,
    )
    proposed = change.lesson

    def apply(tx: KernelTx) -> ObjectRef | None:
        if tx.blob_restricted(proposed.body_digest):
            return None
        found = store.tx_find_identical(tx, proposed)
        if found is None:
            store.tx_add(tx, change, now=now)
            return _object_ref(proposed.ref)
        if found.lesson is None:
            return None
        if report not in found.lesson.evidence:
            store.tx_merge(tx, found.lesson, absorb_duplicate(found.lesson, proposed), now=now)
        return _object_ref(found.ref)

    return (() if store.needs_no_blob(proposed) else (proposed.body,)), apply


__all__ = ["LESSON_REF_KIND", "ApplyLesson", "prepare_lesson"]
