"""Hand lessons to agents: ``prepare_task``, ``search_knowledge`` and ``get_artifact`` (spec 6.1, 8.3, 9).

``LessonGate`` is the one answer to "may this repository receive this lesson now". It is asked again on every reply,
also when an agent repeats an old request, and only the current revision is ever rendered. What was handed out in
which task stays recorded.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import datetime

from superbrain.application._skills_delivery_tx import encode_artifact_resource
from superbrain.application.dispatch import PreparedEffect
from superbrain.application.lineage import record_task_lineage
from superbrain.core.canonical import canonical_json
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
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
from superbrain.domain.lessons.serving import ServingRule
from superbrain.domain.selection.local import (
    DEFAULT_CONTEXT_BUDGET_TOKENS,
    DEFAULT_RETURN_CAP_LESSONS,
    LessonCandidate,
    lesson_label,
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
_REPORT_WRONG = (
    'If this lesson is wrong, say so in submit_episode evidence: '
    '{"kind":"lesson_wrong","data":{"lesson_id":"<its id>","reason":"<why>"}}'
)
"""Said with every lesson, in its short and its whole form."""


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


def _candidate(lesson: Lesson, repo_id: str, rank: int = 1) -> LessonCandidate:
    """``repo_id`` is the repository that asks: what an agent wrote there is known there only."""
    summary, summary_cut = _cut(lesson.content, _SUMMARY_CHARS)
    where, where_cut = _cut(_conditions_text(lesson), _CONDITION_CHARS)
    only_in = repo_id if lesson.state is LessonState.CANDIDATE else lesson.conditions.repo_id
    return LessonCandidate(
        lesson_id=lesson.lesson_id,
        revision_epoch=lesson.revision_epoch,
        revision=lesson.revision,
        digest=lesson.ref.digest,
        scope=SkillScope.OWNER if only_in is None else SkillScope.PROJECT,
        repo_id=only_in,
        owner_id=lesson.owner_id,
        status=lesson.state.value,
        quarantined=False,  # the store never returns a lesson whose text is quarantined
        revoked=False,  # nor one that the policy store lists as revoked as anything but revoked
        required_capabilities=(),
        title=" ".join(lesson.title.split()),
        summary=summary,
        tags=(*lesson.conditions.tools, *lesson.conditions.topics),
        recency_rank=rank,
        note=(f" Applies to: {where}." if where else "") + (_CUT_NOTE if summary_cut or where_cut else "")
        + f" {_REPORT_WRONG}",
    )


def _whole(lesson: Lesson) -> str:
    where = _conditions_text(lesson)
    applies = f"Applies to: {where}\n" if where else ""
    label = lesson_label(lesson.state.value)
    return (
        f"# {lesson.title}\n\n{label}\n{_REPORT_WRONG}\nKind: {lesson.kind.value}\n{applies}\n{lesson.content}\n"
    )


def _applies(store: LessonStorePort, lesson: Lesson, repo_id: str) -> bool:
    """What a condition says about the repository and the operating system is checked here. Tools, topics and free
    conditions are shown to the agent, which knows what it is working with."""
    said = lesson.conditions
    return said.repo_id in (None, repo_id) and (not said.os_families or store.os_family in said.os_families)


class LessonGate:
    """What decides about every lesson is read once, when the gate is built."""

    def __init__(self, store: LessonStorePort, tx: object, *, owner_id: str, repo_id: str) -> None:
        self._store = store
        self._tx = tx
        self._repo_id = repo_id
        self._rule = ServingRule(store.tx_serving_facts(tx, owner_id))

    def refusal(self, lesson: Lesson) -> str:
        """Why this repository may not receive the lesson now; empty when it may."""
        written_here = any(
            isinstance(item, AgentReport) and self._store.tx_task_repo(self._tx, item.task_id) == self._repo_id
            for item in lesson.evidence
        )
        reason = self._rule.refusal(lesson, written_here=written_here)
        return reason or ("" if _applies(self._store, lesson, self._repo_id) else "not_applicable")


def _refusal(gate: LessonGate, lesson: Lesson | None, record: ArtifactGetRecord) -> str:
    """Why this revision may not be shown in this repository now; empty when it may."""
    if lesson is None:
        return "unavailable"
    if lesson.state is not LessonState.REVOKED and (
        (lesson.revision_epoch, lesson.revision) != (record.revision_epoch, record.revision)
    ):
        return "changed"
    return gate.refusal(lesson)


def _select(
    store: LessonStorePort, tx: object, *, owner_id: str, repo_id: str, query: str, budget_tokens: int, limit: int
) -> tuple[list[LessonCandidate], dict[str, Lesson]]:
    usable: dict[str, Lesson] = {}
    if not store.serving_blocked():
        gate = LessonGate(store, tx, owner_id=owner_id, repo_id=repo_id)
        for lesson in store.tx_offerable(tx, owner_id, repo_id):
            if not gate.refusal(lesson):
                usable[lesson.lesson_id] = lesson
    chosen = select_local(
        skills=(),
        lessons=[_candidate(lesson, repo_id, rank) for rank, lesson in enumerate(usable.values(), start=1)],
        owner_id=owner_id,
        repo_id=repo_id,
        query=query,
        context_budget_tokens=budget_tokens,
        max_lessons=limit,
    )
    return list(chosen.lessons), usable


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


def _servable(store: LessonStorePort, records: Sequence[ArtifactGetRecord]) -> Iterator[tuple[Lesson | None, str]]:
    """For each record, all of one repository, the lesson when exactly this revision may be shown now, else the
    reason why not."""
    if not records:
        return
    if store.serving_blocked():
        yield from ((None, "revocation_history_unknown") for _record in records)
        return
    reads = store.reader()
    gate = LessonGate(store, reads, owner_id=records[0].owner_id, repo_id=records[0].repo_id)
    for record in records:
        lesson = store.tx_readable(reads, record.artifact_id, owner_id=record.owner_id)
        reason = _refusal(gate, lesson, record)
        yield (None, reason) if reason else (lesson, "")


def render_offered(store: LessonStorePort, delivery_id: str) -> list[JsonValue]:
    """The lessons recorded for this delivery, each as it may be shown now."""
    items: list[JsonValue] = []
    records = store.handouts(delivery_id)
    for record, (lesson, reason) in zip(records, _servable(store, records), strict=True):
        if lesson is None:
            items.append({"kind": _LESSON_KIND, "id": record.artifact_id, "status": "redacted", "reason": reason})
        else:
            items.append(_candidate(lesson, record.repo_id).to_l0_wire_dict())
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
        lesson = store.tx_readable(tx, lesson_id, owner_id=principal.owner_id)
        if lesson is None or scope.checkout_id is None:
            raise BrainError(ErrorCode.NOT_FOUND, "not found")
        epoch = lesson.revision_epoch if revision_epoch is None else revision_epoch
        record = ArtifactGetRecord(
            result_id=result_id, task_id=task_id, artifact_id=lesson_id, revision_epoch=epoch, revision=revision,
            level=level, owner_id=principal.owner_id, repo_id=scope.repo_id, checkout_id=scope.checkout_id,
            principal_id=principal.principal_id,
        )
        if _refusal(LessonGate(store, tx, owner_id=record.owner_id, repo_id=record.repo_id), lesson, record):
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
    [(lesson, reason)] = _servable(store, [record])
    out: dict[str, JsonValue] = {
        "artifact_id": record.artifact_id, "revision_epoch": record.revision_epoch, "revision": record.revision,
        "level": record.level,
    }
    if lesson is None:
        return {**out, "status": "redacted", "reason": reason, "resources": []}
    if record.level == "L0":
        resources = _resources("lesson_l0", str(_candidate(lesson, record.repo_id).to_l0_wire_dict()["summary"]))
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
    "LessonGate",
    "add_found_lessons",
    "describe_lesson_send",
    "offer_lessons",
    "prepare_get_lesson",
    "render_get_lesson",
    "render_offered",
]
