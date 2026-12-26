"""Take what an episode says about lessons into the store: a new one, once, and reports about others (spec 8.1, 8.5)."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from datetime import datetime

from superbrain.application._lessons_feedback import lessons_called_wrong, record_wrong
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy, ObjectRef
from superbrain.domain.lessons.lifecycle import absorb_duplicate, propose
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lesson_store import FeedbackSource, LessonStorePort
from superbrain.ports.lessons import AgentReport, LessonConditions, LessonKind, LessonRef, OsFamily

LESSON_REF_KIND = "lesson"
_UNDECLARED_KIND = LessonKind.WORLD
"""For an agent that did not say. This kind needs the owner's word, so nothing verifies by accident."""

ApplyLesson = Callable[[KernelTx], ObjectRef | None]


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BrainError(ErrorCode.INVALID_INPUT, "candidate_lesson needs a title and content")
    return value


def _texts(raw: Mapping[str, JsonValue], name: str) -> tuple[str, ...]:
    values = raw.get(name, [])
    if not isinstance(values, list):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate_lesson")
    return tuple(_text(value) for value in values)


def _declared(raw: Mapping[str, JsonValue]) -> tuple[LessonKind, LessonConditions]:
    """What the agent says the lesson is and where it applies. It is only a claim and verifies
    nothing."""
    try:
        kind = LessonKind(_text(raw["kind"])) if "kind" in raw else _UNDECLARED_KIND
        families = tuple(OsFamily(item) for item in _texts(raw, "os_families"))
    except ValueError as err:
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate_lesson") from err
    return kind, LessonConditions(
        os_families=families, tools=_texts(raw, "tools"), topics=_texts(raw, "topics"), other=_texts(raw, "conditions")
    )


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
    # names of functions and files are what a lesson is about, so it keeps them as skill text does
    filtered = privacy.apply(raw, dataclasses.replace(policy, allow_code_tokens=True)).value
    if not isinstance(filtered, Mapping):
        raise BrainError(ErrorCode.INVALID_INPUT, "invalid candidate_lesson")
    kind, conditions = _declared(filtered)
    report = AgentReport(task_id, session_ref.removeprefix("sha256:"))
    change = propose(
        lesson_id=new_id(),
        revision_epoch=store.current_restore_epoch(),
        owner_id=owner_id,
        kind=kind,
        title=_text(filtered.get("title")),
        content=_text(filtered.get("content")),
        conditions=conditions,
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


def prepare_episode_lessons(
    store: LessonStorePort | None, privacy: PrivacyFilter, args: Mapping[str, JsonValue], *,
    stored: bool, policy: FilterPolicy, source: FeedbackSource, session_ref: str, now: datetime,
) -> tuple[tuple[bytes, ...], Callable[[KernelTx], tuple[ObjectRef, ...]]]:
    """Blobs to stage, and what to do in the submission's transaction. It returns the extra result refs. Nothing is
    done when the repository does not let agents store anything (``stored``).

    An unusable lesson is left out and the rest of the submission is kept (owner's decision, spec 8.5).
    """
    if store is None or not stored:
        return (), lambda _tx: ()
    lessons, evidence = store, args.get("evidence")
    wrong = lessons_called_wrong(evidence if isinstance(evidence, list) else ())
    blobs: tuple[bytes, ...] = ()
    add: ApplyLesson | None = None
    if "candidate_lesson" in args:
        try:
            blobs, add = prepare_lesson(
                lessons, privacy, args["candidate_lesson"], policy=policy, owner_id=source.owner_id,
                task_id=source.task_id, session_ref=session_ref, now=now,
            )
        except BrainError as exc:
            if exc.code is not ErrorCode.INVALID_INPUT:
                raise

    def apply(tx: KernelTx) -> tuple[ObjectRef, ...]:
        record_wrong(lessons, tx, wrong, source, now=now)
        ref = None if add is None else add(tx)
        return () if ref is None else (ref,)

    return blobs, apply


__all__ = ["LESSON_REF_KIND", "ApplyLesson", "prepare_episode_lessons", "prepare_lesson"]
