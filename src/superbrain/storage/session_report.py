"""Read what the hooks captured, for ``brain report sessions`` and ``brain report cost`` (spec 12.3, 12.4).

It writes nothing and asks no model.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.ports.capture import require_iso_utc_timestamp
from superbrain.ports.capture_slots import MODEL_REQUEST_KIND
from superbrain.ports.clock import Clock
from superbrain.ports.lesson_store import CapturedCall
from superbrain.ports.session_report import (
    ANTIGRAVITY,
    CLAUDE_CODE,
    CODEX,
    OPENCODE,
    THREAD_KINDS,
    ModelRequest,
    Origin,
    RequestPart,
    SessionHead,
    SessionOverview,
    SessionPart,
    T,
)
from superbrain.storage._restore_epoch import read_restore_epoch
from superbrain.storage.cas import read_held_blob_or_none
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import canonical_time_sql, utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store
from superbrain.storage.usage_report import UsageFactsReader

MAX_SESSIONS = 200
MAX_HOLES = 20
MAX_PART_CALLS = 100
MAX_PART_BYTES = 2 * 1024 * 1024
MAX_PART_NS = 200_000_000
"""An agent gives up after 1.5 seconds, so one part takes the owner thread for much less than that."""
NEAR = timedelta(minutes=30)
"""What is lost this long before or after a session may still belong to it."""

MAX_PART_REQUESTS = 1_000
"""One reply carries no list longer than 1,024."""
MAX_PART_PLACES = 20_000
"""Records of any kind that one part looks at."""
PART_STEP = 500
"""Of those, how many are read before the time is checked. After a list it is always checked."""

_START = "0001-01-01T00:00:00.000000Z"
_AT = canonical_time_sql("recorded_at")
_WORK = f"kind != '{MODEL_REQUEST_KIND}'"
# Only the hook of a readable tool adds a ``call_ref``, and only to a shell command or a file edit in a known session.
_USABLE = "instr(CAST(source_metadata_json AS TEXT), '\"call_ref\"') > 0"
_HEADS = (
    f"SELECT repo_id, harness_id, producer_stream, session_ref, MIN({_AT}), MAX({_AT}), SUM({_USABLE}),"
    f" MAX(sequence), SUM({_AT} >= ?)"
    f" FROM capture_events WHERE {_WORK} AND repo_id IN (SELECT value FROM json_each(?))"
    " GROUP BY repo_id, harness_id, producer_stream, session_ref"
    f" HAVING MAX({_AT}) >= ? ORDER BY MAX({_AT}) DESC, session_ref"
)
_PART = (
    f"SELECT sequence, kind, {_AT}, payload_digest, cas_holder_id, source_metadata_json FROM capture_events"
    " WHERE producer_stream = ? AND session_ref = ? AND sequence > ?"
    f" AND repo_id IN (SELECT value FROM json_each(?)) AND {_USABLE} ORDER BY sequence LIMIT ?"
)
# A ``closed`` gap is one that will never be filled, so it is still missing.
_GAPS = (
    "SELECT sequence, sequence + estimated_count - 1 FROM capture_gaps WHERE producer_stream = ? ORDER BY sequence"
)
_BESIDE = f"SELECT {_AT} FROM capture_events WHERE {_WORK} AND producer_stream = ?"
_BEFORE = f"{_BESIDE} AND sequence < ? ORDER BY sequence DESC LIMIT 1"
_AFTER = f"{_BESIDE} AND sequence > ? ORDER BY sequence LIMIT 1"
# ``rowid`` is the order in which the records were stored. A range of it bounds the work, whatever it holds.
# A list is filtered later, by the time of each request in it.
_LISTS, _SINGLE = (CLAUDE_CODE, ANTIGRAVITY), (CODEX, OPENCODE)
_REQUESTS = (
    f"SELECT rowid, harness_id, repo_id, session_ref, {_AT}, source_metadata_json FROM capture_events"
    f" WHERE rowid >= ? AND rowid < ? AND kind = '{MODEL_REQUEST_KIND}'"
    f" AND (harness_id IN {_LISTS} OR harness_id IN {_SINGLE} AND {_AT} >= ?) ORDER BY rowid DESC"
)
_SKILLS = """
SELECT r.family_id, o.repo_id, e.session_ref,
       (SELECT MIN(d.delivered_at) FROM skill_deliveries AS d JOIN skill_delivery_items AS i
        ON i.delivery_id = d.delivery_id JOIN skill_revisions AS v ON v.skill_id = i.skill_id
           AND v.revision_epoch = i.revision_epoch AND v.revision = i.revision
        WHERE d.owner_id = o.owner_id AND d.repo_id = o.repo_id AND v.family_id = r.family_id)
FROM skill_submission_outcomes AS o JOIN episodes AS e ON e.episode_id = o.episode_id
JOIN skill_revisions AS r ON r.owner_id = o.owner_id
     AND r.skill_id = json_extract(o.payload_json, '$.skill_ref.skill_id')
     AND r.revision_epoch = json_extract(o.payload_json, '$.skill_ref.revision_epoch')
     AND r.revision = json_extract(o.payload_json, '$.skill_ref.revision')
WHERE o.owner_id = ? ORDER BY o.created_at, o.episode_id
"""
_LESSONS = """
SELECT l.lesson_id, e.repo_id, e.session_ref,
       (SELECT MIN(g.created_at) FROM artifact_get_results AS g WHERE g.owner_id = l.owner_id
        AND g.repo_id = e.repo_id AND g.artifact_id = l.lesson_id AND instr(g.result_id, '.') > 0), l.body_digest
FROM lessons AS l JOIN json_each(l.evidence_json) AS v
JOIN episodes AS e ON e.owner_id = l.owner_id AND e.task_id = json_extract(v.value, '$.task_id')
     AND e.session_ref = 'sha256:' || json_extract(v.value, '$.session_id')
WHERE l.owner_id = ? ORDER BY e.created_at, e.episode_id
"""


class SessionFactsReader:
    """Runs on the owner thread, like every reader of a live store."""

    def __init__(
        self, store: Store, policy: PolicyStore, usage: UsageFactsReader, clock: Clock,
        monotonic_ns: Callable[[], int],
    ) -> None:
        self._store = store
        self._policy = policy
        self._usage = usage
        self._clock = clock
        self._monotonic_ns = monotonic_ns

    def list_sessions(self, owner_id: str, since: datetime | None) -> SessionOverview:
        start = _START if since is None else utc_timestamp(since)
        captured, not_captured = self._repos(owner_id)
        with self._reading() as db:
            rows = db.execute(_HEADS, (start, json.dumps(captured), start)).fetchall()
            named = [row for row in rows if row[3] is not None]
            names: dict[str, list[str]] = {key: [] for key in captured}
            for repo_id, alias in db.execute(
                "SELECT repo_id, alias FROM p_workspace_registry_checkouts ORDER BY alias"
            ):
                if repo_id in names:
                    names[repo_id].append(alias)
            origins = (*self._skills(db, owner_id), *self._lessons(db, owner_id))
            return SessionOverview(
                sessions=tuple(_heads(db, named[:MAX_SESSIONS])),
                older_sessions=len(named[MAX_SESSIONS:]),
                without_session=sum(row[8] for row in rows if row[3] is None),
                origins=tuple(item for item in origins if item.repo_id in names),
                skills=self._usage.read_versions(db, owner_id),
                repos={key: tuple(found) for key, found in names.items()},
                repos_not_captured=not_captured,
            )

    def read_part(
        self, owner_id: str, stream: str, session_ref: str, after: int, reduce: Callable[[CapturedCall], T]
    ) -> SessionPart[T]:
        captured, _ = self._repos(owner_id)
        calls: list[T] = []
        until, room, now = self._monotonic_ns() + MAX_PART_NS, MAX_PART_BYTES, self._clock.now()
        with self._reading() as db:
            rows = db.execute(_PART, (stream, session_ref, after, json.dumps(captured), MAX_PART_CALLS + 1)).fetchall()
            for sequence, kind, recorded_at, digest, holder, metadata in rows[:MAX_PART_CALLS]:
                if calls and (room <= 0 or self._monotonic_ns() >= until):
                    break
                text = read_held_blob_or_none(
                    db, self._store.cas, self._policy, digest, holder_kind="event", holder_id=holder, now=now
                )
                _moment(recorded_at)
                room -= len(text or b"")
                calls.append(reduce(CapturedCall(
                    producer_stream=stream, sequence=sequence, session_ref=session_ref,
                    finished=kind == "command_result", recorded_at=recorded_at,
                    payload=None if text is None else _object(text), facts=_object(metadata),
                )))
        return SessionPart(tuple(calls), more=len(calls) < len(rows))

    def read_requests(self, owner_id: str, since: datetime | None, before: int | None) -> RequestPart:
        until, start = self._monotonic_ns() + MAX_PART_NS, _START if since is None else utc_timestamp(since)
        captured, not_captured = self._repos(owner_id)
        repos, found, incomplete = set(captured), list[ModelRequest](), dict[str, list[str]]()
        with self._reading() as db:
            [(newest,)] = db.execute("SELECT COALESCE(MAX(rowid), 0) FROM capture_events")
            place = newest + 1 if before is None else min(before, newest + 1)
            lowest = place - MAX_PART_PLACES
            more = place > 1
            while more:
                low = max(1, place - PART_STEP)
                # one row at a time: a list can take 160 KB
                for rowid, tool, repo_id, session_ref, at, metadata in db.execute(_REQUESTS, (low, place, start)):
                    if repo_id not in repos:
                        continue
                    _moment(at)
                    facts = _object(metadata)
                    requests, whole = _listed(tool, repo_id, session_ref, at, facts, start) if tool in _LISTS else (
                        [_request(tool, repo_id, session_ref, at, facts)], True)
                    if len(found) + len(requests) > MAX_PART_REQUESTS:
                        place, more = rowid + 1, False  # the next part starts with this record
                        break
                    found += requests
                    if not whole and at >= start:
                        incomplete.setdefault(tool, []).append(at)
                    if tool in _LISTS and self._monotonic_ns() >= until:
                        place, more = rowid, False
                        break
                else:
                    place = low
                    more = place > max(1, lowest) and len(found) < MAX_PART_REQUESTS and self._monotonic_ns() < until
            names: dict[str, tuple[str, ...]] = {}
            for repo_id, alias in db.execute(
                "SELECT repo_id, alias FROM p_workspace_registry_checkouts"
                " WHERE repo_id IN (SELECT value FROM json_each(?)) ORDER BY alias",
                (json.dumps(sorted({item.repo_id for item in found})),),
            ):
                names[repo_id] = (*names.get(repo_id, ()), alias)
        epoch = read_restore_epoch(self._store.root, schema_version=self._store.schema_version)
        return RequestPart(
            tuple(found), place if place > 1 else None, {tool: len(times) for tool, times in incomplete.items()},
            {tool: max(times) for tool, times in incomplete.items()}, names, not_captured, epoch > 0,
        )

    @contextmanager
    def _reading(self) -> Iterator[sqlite3.Connection]:
        self._store._check()
        try:
            db = open_readonly(self._store.root.store_db)
            try:
                db.execute("BEGIN")  # everything one call reads is of the same moment
                yield db
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the captured sessions", exc, busy=True) from exc

    def _repos(self, owner_id: str) -> tuple[list[str], int]:
        policies = self._policy.snapshot().repo_policies
        owned = [(key, item) for key, item in policies.items() if item.owner_id == owner_id]
        captured = sorted(key for key, item in owned if item.automatic_capture_enabled)
        return captured, len(owned) - len(captured)

    def _skills(self, db: sqlite3.Connection, owner_id: str) -> Iterator[Origin]:
        """By family, where its first version was written."""
        seen = set()
        for family_id, repo_id, session_ref, offered_at in db.execute(_SKILLS, (owner_id,)):
            if family_id not in seen:
                seen.add(family_id)
                yield Origin("skill", family_id, "", repo_id, session_ref, _valid(offered_at))

    def _lessons(self, db: sqlite3.Connection, owner_id: str) -> Iterator[Origin]:
        active = {item.lesson_id for item in self._usage.read_lessons(db, owner_id) if item.state == "active"}
        for lesson_id, repo_id, session_ref, offered_at, body in db.execute(_LESSONS, (owner_id,)):
            if lesson_id in active and not self._policy.is_quarantined(body):
                active.remove(lesson_id)
                yield Origin("lesson", lesson_id, "", repo_id, session_ref, _valid(offered_at))


def _object(raw: bytes | str) -> dict[str, JsonValue]:
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a captured notification is not JSON") from exc
    if not isinstance(value, dict):
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a captured notification is not an object")
    return value


def _listed(
    tool: str, repo_id: str, session_ref: str | None, recorded_at: str, facts: Mapping[str, JsonValue], start: str,
) -> tuple[list[ModelRequest], bool]:
    """The requests since ``start`` in one record with a list, the newest first, and whether nothing is missing."""
    stored = facts.get("requests")
    found, whole = list[ModelRequest](), facts.get("incomplete", "") is None
    for entry in reversed(stored if isinstance(stored, list) else [None]):
        item = entry if isinstance(entry, dict) else {}
        try:
            at = utc_timestamp(_moment(require_iso_utc_timestamp(item.get("at"))))
        except BrainError:
            at = recorded_at
        request = _request(tool, repo_id, session_ref, at, item)
        whole &= request.usage_ref is not None  # the hook always gives one, so without it this is no request
        if request.usage_ref is not None and at >= start:
            found.append(request)
    return found[:MAX_PART_REQUESTS], whole and len(found) <= MAX_PART_REQUESTS  # the hook stores 500 at most


def _request(
    tool: str, repo_id: str, session_ref: str | None, at: str, facts: Mapping[str, JsonValue]
) -> ModelRequest:
    """A stored fact that is not in the form the hook gives it is not known. That also keeps a reply small."""
    def word(name: str, form: str) -> str | None:
        value = facts.get(name)
        return value if isinstance(value, str) and re.fullmatch(form, value) else None

    def count(name: str) -> int | None:
        value = facts.get(name)
        return value if type(value) is int and 0 <= value < 2**53 else None

    cached, cache_write = ("cached_input_tokens", "cache_write_input_tokens") if tool == CODEX else (
        "cache_read_input_tokens", "cache_creation_input_tokens")
    return ModelRequest(
        tool, repo_id, session_ref, at, word("usage_ref", "sha256:[0-9a-f]{64}"),
        word("model", "[a-z0-9.-]{1,64}") or "unknown", word("thread_kind", "|".join(THREAD_KINDS)) or "other_thread",
        count("input_tokens"), count(cached), count(cache_write), count("output_tokens"),
        None if tool == CLAUDE_CODE else count("reasoning_output_tokens"),
        count("total_tokens") if tool == CODEX else None,
        count("ephemeral_5m_input_tokens"), count("ephemeral_1h_input_tokens"),
    )


def _moment(at: str) -> datetime:
    try:
        return datetime.fromisoformat(at).astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a record has no valid time") from exc


def _moved(at: str, by: timedelta) -> str:
    try:
        return utc_timestamp(_moment(at) + by)
    except OverflowError as exc:
        raise BrainError(ErrorCode.INTEGRITY_FAILURE, "a captured notification has no valid time") from exc


def _valid(at: str | None) -> str | None:
    if at is not None:
        _moment(at)
    return at


def _heads(db: sqlite3.Connection, rows: Iterable[Sequence[Any]]) -> Iterator[SessionHead]:
    lost: dict[str, list[tuple[int, int, str | None, str | None]]] = {}
    for repo_id, tool, stream, session_ref, first_at, last_at, usable, last_place, _in_period in rows:
        if stream not in lost:
            lost[stream] = [
                (first, last, _time(db, _BEFORE, stream, first), _time(db, _AFTER, stream, last))
                for first, last in db.execute(_GAPS, (stream,)).fetchall()
            ]
        begin, end = _moved(first_at, -NEAR), _moved(last_at, NEAR)
        holes = [
            (first, last) for first, last, before, after in lost[stream]
            if (before is None or before <= end) and (after is None or after >= begin)
        ]
        if len(holes) > MAX_HOLES:  # one that covers all of them can only make the answer more careful
            holes = [(holes[0][0], max(last for _, last in holes))]
        yield SessionHead(repo_id, tool, stream, session_ref, first_at, last_at, usable, last_place, tuple(holes))


def _time(db: sqlite3.Connection, sql: str, stream: str, sequence: int) -> str | None:
    """Of the stored notification next to a gap. The gap itself is dated by when somebody noticed it."""
    row = db.execute(sql, (stream, sequence)).fetchone()
    return None if row is None else _valid(row[0])


__all__ = ["MAX_PART_CALLS", "MAX_SESSIONS", "SessionFactsReader"]
