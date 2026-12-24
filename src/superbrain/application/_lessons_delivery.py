"""Hand active lessons to agents: ``prepare_task``, ``search_knowledge`` and ``get_artifact`` (spec 6.1, 8.3, 9).

Only the current revision of an ``active`` lesson is ever rendered, and that is checked again on every reply, also
when an agent repeats an old request. What was handed out in which task stays recorded.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime

from superbrain.application._skills_delivery_tx import encode_artifact_resource
from superbrain.application.dispatch import PreparedEffect
from superbrain.application.lineage import record_task_lineage
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.incidents import log_failure
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import (
    ArtifactSendSpec,
    LineageRef,
    ObjectRef,
    Principal,
    ResourceDigest,
    Scope,
    SkillScope,
    StoredResult,
)
from superbrain.core.wire import MAX_WIRE_TEXT_BYTES
from superbrain.domain.continuity.budget import utf8_byte_v1_tokens
from superbrain.domain.selection.local import (
    DEFAULT_CANDIDATE_CAP_LESSONS,
    DEFAULT_CONTEXT_BUDGET_TOKENS,
    DEFAULT_RETURN_CAP_LESSONS,
    LESSON_LABEL,
    LessonCandidate,
    select_local,
)
from superbrain.ports.handoff import ArtifactGetRecord
from superbrain.ports.kernel import KernelTx
from superbrain.ports.lesson_store import LessonStorePort
from superbrain.ports.lessons import AgentReport, Lesson, LessonState

LESSON_RESULT_KIND = "lesson_artifact_result"
_LESSON_KIND = "lesson"
_SUMMARY_CHARS = 400
_CONDITION_CHARS = 200
_CUT_NOTE = " Cut short: get_artifact with kind=lesson and level=L1 returns all of it."


def _cut(text: str, limit: int) -> tuple[str, bool]:
    line = " ".join(text.split())
    return (line, False) if len(line) <= limit else (line[:limit] + "…", True)


def _conditions_text(lesson: Lesson) -> str:
    said = lesson.conditions
    parts = {
        "repository": () if said.repo_id is None else (said.repo_id,),
        "os": tuple(family.value for family in said.os_families),
        "tools": said.tools,
        "topics": said.topics,
        "other": said.other,
    }
    return "; ".join(f"{name}: {', '.join(values)}" for name, values in parts.items() if values)


def _candidate(lesson: Lesson, rank: int = 1) -> LessonCandidate:
    summary, summary_cut = _cut(lesson.content, _SUMMARY_CHARS)
    where, where_cut = _cut(_conditions_text(lesson), _CONDITION_CHARS)
    repo_id = lesson.conditions.repo_id
    return LessonCandidate(
        lesson_id=lesson.lesson_id,
        revision_epoch=lesson.revision_epoch,
        revision=lesson.revision,
        digest=lesson.ref.digest,
        scope=SkillScope.OWNER if repo_id is None else SkillScope.PROJECT,
        repo_id=repo_id,
        owner_id=lesson.owner_id,
        status=lesson.state.value,
        quarantined=False,  # the store never returns a lesson whose text is quarantined
        revoked=False,  # nor an active one that the policy store lists as revoked
        required_capabilities=(),
        title=" ".join(lesson.title.split()),
        summary=summary,
        tags=(*lesson.conditions.tools, *lesson.conditions.topics),
        recency_rank=rank,
        note=(f" Applies to: {where}." if where else "") + (_CUT_NOTE if summary_cut or where_cut else ""),
    )


def _whole(lesson: Lesson) -> str:
    where = _conditions_text(lesson)
    applies = f"Applies to: {where}\n" if where else ""
    return f"# {lesson.title}\n\n{LESSON_LABEL}\nKind: {lesson.kind.value}\n{applies}\n{lesson.content}\n"


def _applies(store: LessonStorePort, lesson: Lesson, repo_id: str) -> bool:
    """What a condition says about the repository and the operating system is checked here. Tools, topics and free
    conditions are shown to the agent, which knows what it is working with."""
    said = lesson.conditions
    return said.repo_id in (None, repo_id) and (not said.os_families or store.os_family in said.os_families)


def _refusal(store: LessonStorePort, lesson: Lesson | None, record: ArtifactGetRecord) -> str:
    """Why this revision may not be shown in this repository now; empty when it may."""
    if lesson is None:
        return "unavailable"
    if lesson.state is LessonState.REVOKED:
        return "revoked"
    if (lesson.revision_epoch, lesson.revision) != (record.revision_epoch, record.revision):
        return "changed"
    if lesson.state is not LessonState.ACTIVE:
        return "not_active"
    return "" if _applies(store, lesson, record.repo_id) else "not_applicable"


def _select(
    store: LessonStorePort, tx: object, *, owner_id: str, repo_id: str, query: str, budget_tokens: int, limit: int
) -> tuple[list[LessonCandidate], dict[str, Lesson]]:
    applicable: dict[str, Lesson] = {}
    if not store.serving_blocked():
        for lesson in store.tx_active(tx, owner_id):
            if _applies(store, lesson, repo_id):
                applicable[lesson.lesson_id] = lesson
                if len(applicable) == DEFAULT_CANDIDATE_CAP_LESSONS:
                    break
    chosen = select_local(
        skills=(),
        lessons=[_candidate(lesson, rank) for rank, lesson in enumerate(applicable.values(), start=1)],
        owner_id=owner_id,
        repo_id=repo_id,
        query=query,
        context_budget_tokens=budget_tokens,
        max_lessons=limit,
    )
    return list(chosen.lessons), applicable


def _record_sources(store: LessonStorePort, tx: KernelTx, task_id: str, lessons: Iterable[Lesson]) -> None:
    """The task now carries the origin of every lesson it received, and of what those origins had received
    (spec 14.2). An origin that is no longer known makes the task's lineage unknown."""
    sources: set[LineageRef] = set()
    unknown = False
    for lesson in lessons:
        ref = ObjectRef(
            kind=_LESSON_KIND, id=lesson.lesson_id, revision=lesson.revision, digest=lesson.ref.digest,
            revision_epoch=lesson.revision_epoch,
        )
        for report in lesson.evidence:
            if not isinstance(report, AgentReport):
                continue
            repo_id = store.tx_task_repo(tx, report.task_id)
            inherited, inherited_unknown = tx.read_task_lineage(report.task_id)
            sources |= inherited
            unknown = unknown or inherited_unknown or repo_id is None
            if repo_id is not None:
                sources.add(LineageRef(owner_id=lesson.owner_id, repo_id=repo_id, source=ref))
    if sources or unknown:
        record_task_lineage(tx, task_id, frozenset(sources), unknown=unknown)


# --- prepare_task ----------------------------------------------------------------------------------------------------


def offer_lessons(
    store: LessonStorePort, tx: KernelTx, *, delivery_id: str, task_id: str, principal: Principal, repo_id: str,
    checkout_id: str, query: str, budget_tokens: int, now: datetime,
) -> None:
    """Choose lessons for this delivery and record them. It happens inside the transaction of the delivery, so
    nothing can be withdrawn between the choice and the record."""
    owner_id = principal.owner_id
    chosen, lessons = _select(
        store, tx, owner_id=owner_id, repo_id=repo_id, query=query, budget_tokens=budget_tokens,
        limit=DEFAULT_RETURN_CAP_LESSONS,
    )
    for order, item in enumerate(chosen):
        store.tx_record_handout(
            tx,
            ArtifactGetRecord(
                result_id=f"{delivery_id}.{order}", task_id=task_id, artifact_id=item.lesson_id,
                revision_epoch=item.revision_epoch, revision=item.revision, level="L0", owner_id=owner_id,
                repo_id=repo_id, checkout_id=checkout_id, principal_id=principal.principal_id,
            ),
            now=now,
        )
    _record_sources(store, tx, task_id, [lessons[item.lesson_id] for item in chosen])


def _servable(store: LessonStorePort, record: ArtifactGetRecord) -> tuple[Lesson | None, str]:
    """The lesson when exactly this revision may be shown now, else the reason why not."""
    if store.serving_blocked():
        return None, "revocation_history_unknown"
    try:
        lesson = store.read(record.artifact_id, owner_id=record.owner_id)
    except BrainError as exc:
        if exc.code is not ErrorCode.INTEGRITY_FAILURE:
            raise
        log_failure("lesson_not_readable")
        return None, "unavailable"
    reason = _refusal(store, lesson, record)
    return (None, reason) if reason else (lesson, "")


def render_offered(store: LessonStorePort, delivery_id: str) -> list[JsonValue]:
    """The lessons recorded for this delivery, each as it may be shown now."""
    items: list[JsonValue] = []
    for record in store.handouts(delivery_id):
        lesson, reason = _servable(store, record)
        if lesson is None:
            items.append({"kind": _LESSON_KIND, "id": record.artifact_id, "status": "redacted", "reason": reason})
        else:
            items.append(_candidate(lesson).to_l0_wire_dict())
    return items


# --- search_knowledge ------------------------------------------------------------------------------------------------


def _tokens(items: Iterable[JsonValue]) -> int:
    return utf8_byte_v1_tokens(sum(len(canonical_json(item)) for item in items))


def add_found_lessons(
    store: LessonStorePort, skills: dict[str, JsonValue], *, owner_id: str, repo_id: str, query: str, limit: int
) -> dict[str, JsonValue]:
    """Skills first, then lessons. When both do not fit in ``limit``, skills keep at least half of it."""
    found, _ = _select(
        store, store.reader(), owner_id=owner_id, repo_id=repo_id, query=query,
        budget_tokens=DEFAULT_CONTEXT_BUDGET_TOKENS, limit=limit,
    )
    raw = skills["items"]
    items = list(raw) if isinstance(raw, list) else []
    items = items[: max(limit - len(found), (limit + 1) // 2)]
    for item in found[: limit - len(items)]:
        wire = item.to_l0_wire_dict()
        del wire["status"]
        entry: dict[str, JsonValue] = {"artifact_id": wire.pop("id"), **wire}
        if _tokens([*items, entry]) > DEFAULT_CONTEXT_BUDGET_TOKENS:
            break
        items.append(entry)
    return {"items": items}


# --- get_artifact ----------------------------------------------------------------------------------------------------


def prepare_get_lesson(
    store: LessonStorePort | None, *, task_id: str, lesson_id: str, revision: int, revision_epoch: int | None,
    level: str, principal: Principal, scope: Scope, now: datetime,
) -> PreparedEffect:
    """Record that this task reads the lesson. A lesson that may not be shown now is ``not_found`` and leaves no
    record; the reply is still checked when it is built, also when the request is repeated later."""
    if store is None or store.serving_blocked():
        raise BrainError(ErrorCode.CAPABILITY_UNAVAILABLE, "capability unavailable")
    result_id = new_id()

    def apply(tx: KernelTx) -> StoredResult:
        lesson = store.tx_read(tx, lesson_id, owner_id=principal.owner_id)
        if lesson is None or scope.checkout_id is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        epoch = lesson.revision_epoch if revision_epoch is None else revision_epoch
        record = ArtifactGetRecord(
            result_id=result_id, task_id=task_id, artifact_id=lesson_id, revision_epoch=epoch, revision=revision,
            level=level, owner_id=principal.owner_id, repo_id=scope.repo_id, checkout_id=scope.checkout_id,
            principal_id=principal.principal_id,
        )
        if _refusal(store, lesson, record):
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        store.tx_record_handout(tx, record, now=now)
        _record_sources(store, tx, task_id, [lesson])
        ref = ObjectRef(
            kind=LESSON_RESULT_KIND, id=result_id, revision=revision, digest=lesson.ref.digest, revision_epoch=epoch
        )
        return StoredResult(result_id=result_id, assignment_id=None, refs=(ref,))

    return PreparedEffect(blobs=(), apply=apply)


def _resources(name: str, text: str) -> list[JsonValue]:
    """The text in as many parts as the size limit of one reply string needs, cut between characters."""
    raw, parts = text.encode(), list[bytes]()
    while raw:
        end = min(MAX_WIRE_TEXT_BYTES, len(raw))
        while end < len(raw) and raw[end] & 0xC0 == 0x80:
            end -= 1
        parts.append(raw[:end])
        raw = raw[end:]
    return [encode_artifact_resource(name if n == 1 else f"{name}.{n}", part) for n, part in enumerate(parts, start=1)]


def render_get_lesson(store: LessonStorePort, record: ArtifactGetRecord) -> dict[str, JsonValue]:
    lesson, reason = _servable(store, record)
    out: dict[str, JsonValue] = {
        "artifact_id": record.artifact_id, "revision_epoch": record.revision_epoch, "revision": record.revision,
        "level": record.level,
    }
    if lesson is None:
        return {**out, "status": "redacted", "reason": reason, "resources": []}
    if record.level == "L0":
        resources = _resources("lesson_l0", str(_candidate(lesson).to_l0_wire_dict()["summary"]))
    else:  # L2 has nothing to add: evidence and origin stay in the repository they come from (Q12)
        resources = _resources("LESSON.md", _whole(lesson))
    return {**out, "status": "ok", "resources": resources}


def describe_lesson_send(
    result: StoredResult, record: ArtifactGetRecord, rendered: Mapping[str, JsonValue]
) -> ArtifactSendSpec | None:
    resources = rendered.get("resources")
    if rendered.get("status") != "ok" or not isinstance(resources, list):
        return None
    return ArtifactSendSpec(
        logical_result_id=result.result_id,
        principal_id=record.principal_id,
        task_id=record.task_id,
        artifact_id=record.artifact_id,
        revision=record.revision,
        level=record.level,
        revision_epoch=record.revision_epoch,
        resource_digests=tuple(
            ResourceDigest(name=str(item["name"]), digest=str(item["digest"]))
            for item in resources if isinstance(item, Mapping)
        ),
        artifact_kind=_LESSON_KIND,
        artifact_digest=result.refs[0].digest,
    )


__all__ = [
    "LESSON_RESULT_KIND",
    "add_found_lessons",
    "describe_lesson_send",
    "offer_lessons",
    "prepare_get_lesson",
    "render_get_lesson",
    "render_offered",
]
