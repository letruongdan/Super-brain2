"""What agents said about lessons (store v17), and which lessons one repository could be offered (spec 8.3)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from datetime import datetime

from superbrain.ports.lesson_store import FeedbackSource, LessonTally, LessonVerdict, ServingFacts
from superbrain.ports.lessons import WITHDRAWN_STATES, Lesson, LessonRef, LessonState
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import utc_timestamp

# A damaged ``evidence_json`` hides its own lesson and no other.
_OFFERABLE_SQL = (
    "SELECT rowid FROM lessons WHERE owner_id = ? AND (state = ? OR (state = ? AND EXISTS ("
    "SELECT 1 FROM json_each(CASE WHEN json_valid(evidence_json) THEN evidence_json ELSE '[]' END) said "
    "JOIN tasks ON tasks.task_id = CASE WHEN said.type = 'object' THEN json_extract(said.value, '$.task_id') END "
    "WHERE tasks.repo_id = ?))) ORDER BY state != ?, updated_at DESC, rowid"
)
_TALLY_SQL = (
    "SELECT said.lesson_id, lessons.lesson_id IS NOT NULL, said.text_key, SUM(said.verdict = ?),"
    " SUM(said.verdict = ?) FROM lesson_feedback said "
    "LEFT JOIN lessons ON lessons.lesson_id = said.lesson_id AND lessons.revision_epoch = said.revision_epoch "
    "AND lessons.revision = said.revision WHERE said.owner_id = ? "
    "GROUP BY said.lesson_id, said.revision_epoch, said.revision, said.text_key"
)
_WITHDRAWN_SQL = (
    "SELECT text_key FROM lessons WHERE owner_id = ? AND text_key IS NOT NULL "
    f"AND state IN ({', '.join('?' * len(WITHDRAWN_STATES))})"
)


def _rows(db: sqlite3.Connection, sql: str, params: tuple[object, ...]) -> list[tuple[object, ...]]:
    try:
        return db.execute(sql, params).fetchall()
    except sqlite3.Error as exc:
        raise sqlite_error("cannot read what was said about lessons", exc) from exc


def offerable_rows(db: sqlite3.Connection, owner_id: str, repo_id: str) -> list[tuple[object, ...]]:
    active, candidate = LessonState.ACTIVE.value, LessonState.CANDIDATE.value
    return _rows(db, _OFFERABLE_SQL, (owner_id, active, candidate, repo_id, active))


def serving_facts(db: sqlite3.Connection, owner_id: str, revoked_texts: Iterable[str]) -> ServingFacts:
    tallies: dict[str, LessonTally] = {}
    earlier: list[LessonTally] = []
    for lesson_id, current, text_key, useful, wrong in _rows(
        db, _TALLY_SQL, (LessonVerdict.USEFUL.value, LessonVerdict.WRONG.value, owner_id)
    ):
        tally = LessonTally(str(text_key), int(str(useful)), int(str(wrong)))
        if current:
            tallies[str(lesson_id)] = tally
        else:
            earlier.append(tally)
    states = sorted(state.value for state in WITHDRAWN_STATES)
    withdrawn = {str(text_key) for (text_key,) in _rows(db, _WITHDRAWN_SQL, (owner_id, *states))}
    return ServingFacts(tallies, frozenset(withdrawn.union(revoked_texts)), tuple(earlier))


def was_handed_out(db: sqlite3.Connection, task_id: str, ref: LessonRef) -> bool:
    sql = (
        "SELECT 1 FROM artifact_get_results WHERE task_id = ? AND artifact_id = ? AND revision_epoch = ? "
        "AND revision = ? LIMIT 1"
    )
    return bool(_rows(db, sql, (task_id, ref.lesson_id, ref.revision_epoch, ref.revision)))


def handout_counts(db: sqlite3.Connection, owner_id: str) -> Mapping[str, int]:
    sql = (
        "SELECT given.artifact_id, COUNT(DISTINCT given.task_id) FROM artifact_get_results given "
        "JOIN lessons ON lessons.lesson_id = given.artifact_id WHERE given.owner_id = ? GROUP BY given.artifact_id"
    )
    return {str(lesson_id): int(str(tasks)) for lesson_id, tasks in _rows(db, sql, (owner_id,))}


def record_verdict(
    db: sqlite3.Connection, lesson: Lesson, verdict: LessonVerdict, source: FeedbackSource, now: datetime
) -> None:
    try:
        db.execute(
            "INSERT INTO lesson_feedback (lesson_id, revision_epoch, revision, task_id, verdict, text_key, owner_id,"
            " repo_id, harness_id, source_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT DO NOTHING",
            (
                lesson.lesson_id, lesson.revision_epoch, lesson.revision, source.task_id, verdict.value,
                lesson.text_key, source.owner_id, source.repo_id, source.harness_id, source.source_id,
                utc_timestamp(now),
            ),
        )
    except sqlite3.Error as exc:
        raise sqlite_error("cannot record what was said about a lesson", exc) from exc


__all__ = [
    "handout_counts",
    "offerable_rows",
    "record_verdict",
    "serving_facts",
    "was_handed_out",
]
