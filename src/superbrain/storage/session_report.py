"""Read what the hooks captured, for ``brain report sessions`` (spec 12.4). It writes nothing and asks no model."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime

from superbrain.ports.clock import Clock
from superbrain.ports.lesson_store import CapturedCall, CapturedGap
from superbrain.ports.session_report import CapturedSession, Origin, SessionFacts
from superbrain.storage.cas import read_held_blob_or_none
from superbrain.storage.errors import sqlite_error
from superbrain.storage.ledger import canonical_time_sql, utc_timestamp
from superbrain.storage.policy_store import PolicyStore
from superbrain.storage.sqlite import open_readonly
from superbrain.storage.store import Store

MAX_CALLS = 3_000
MAX_TEXT_BYTES = 16 * 1024 * 1024
"""One notification is below 1 MiB, so this is passed by less than that. All of it is read on the owner thread."""

_START = "0001-01-01T00:00:00.000000Z"
_AT = canonical_time_sql("recorded_at")
# Only the hook of Claude Code adds a ``call_ref``, and only to a shell command or a file edit in a known session.
_USABLE = "instr(CAST(source_metadata_json AS TEXT), '\"call_ref\"') > 0"
_WHERE = (
    f"FROM capture_events WHERE harness_id = 'claude-code' AND {_USABLE} AND session_ref IS NOT NULL AND {_AT} >= ?"
)
_CALLS = (
    f"SELECT producer_stream, sequence, session_ref, kind, {_AT}, payload_digest, cas_holder_id, source_metadata_json,"
    f" repo_id {_WHERE} AND repo_id IN (SELECT value FROM json_each(?)) ORDER BY {_AT} DESC, sequence DESC LIMIT ?"
)
_COUNT = f"SELECT COUNT(*) {_WHERE} AND repo_id IN (SELECT value FROM json_each(?))"
_UNUSABLE = (
    "SELECT repo_id, harness_id, COUNT(DISTINCT session_ref) FROM capture_events WHERE harness_id <> 'claude-code'"
    f" AND {_AT} >= ? AND repo_id IN (SELECT value FROM json_each(?)) GROUP BY repo_id, harness_id"
)
_STORED = (
    f"SELECT sequence FROM capture_events WHERE producer_stream = ? AND sequence > ? AND {_USABLE} ORDER BY sequence"
)
_GAPS = (
    "SELECT sequence, estimated_count FROM capture_gaps WHERE producer_stream = ? AND status != 'closed'"
    " AND sequence + estimated_count > ? ORDER BY sequence"
)
_SKILLS = """
SELECT r.family_id, r.title, o.repo_id, e.session_ref, o.created_at,
       (SELECT json_group_array(h.active_digest) FROM skill_heads AS h
        WHERE h.family_id = r.family_id AND h.active_skill_id IS NOT NULL)
FROM skill_submission_outcomes AS o JOIN episodes AS e ON e.episode_id = o.episode_id
JOIN skill_revisions AS r ON r.owner_id = o.owner_id
     AND r.skill_id = json_extract(o.payload_json, '$.skill_ref.skill_id')
     AND r.revision_epoch = json_extract(o.payload_json, '$.skill_ref.revision_epoch')
     AND r.revision = json_extract(o.payload_json, '$.skill_ref.revision')
WHERE o.owner_id = ? ORDER BY o.created_at, o.episode_id
"""
_LESSONS = """
SELECT l.lesson_id, e.repo_id, e.session_ref, e.created_at
FROM lessons AS l JOIN json_each(l.evidence_json) AS v
JOIN episodes AS e ON e.owner_id = l.owner_id AND e.task_id = json_extract(v.value, '$.task_id')
     AND e.session_ref = 'sha256:' || json_extract(v.value, '$.session_id')
WHERE l.owner_id = ? AND l.state = 'active' ORDER BY e.created_at, e.episode_id
"""


class SessionFactsReader:
    """Runs on the owner thread, like every reader of a live store."""

    def __init__(self, store: Store, policy: PolicyStore, clock: Clock) -> None:
        self._store = store
        self._policy = policy
        self._clock = clock

    def read_sessions(self, owner_id: str, since: datetime | None) -> SessionFacts:
        self._store._check()
        start = _START if since is None else utc_timestamp(since)
        policies = self._policy.snapshot().repo_policies
        owned = [(key, item) for key, item in policies.items() if item.owner_id == owner_id]
        captured = sorted(key for key, item in owned if item.automatic_capture_enabled)
        chosen = json.dumps(captured)
        try:
            db = open_readonly(self._store.root.store_db)
            try:
                db.execute("BEGIN")  # everything below is of the same moment
                rows = db.execute(_CALLS, (start, chosen, MAX_CALLS)).fetchall()
                calls = self._calls(db, rows)
                [total] = db.execute(_COUNT, (start, chosen)).fetchone()
                names: dict[str, list[str]] = {key: [] for key in captured}
                for repo_id, alias in db.execute(
                    "SELECT repo_id, alias FROM p_workspace_registry_checkouts ORDER BY alias"
                ):
                    if repo_id in names:
                        names[repo_id].append(alias)
                return SessionFacts(
                    sessions=_sessions(db, calls),
                    not_read=total - len(calls),
                    unusable={(row[0], row[1]): row[2] for row in db.execute(_UNUSABLE, (start, chosen))},
                    origins=(*self._skills(db, owner_id), *self._lessons(db, owner_id)),
                    repos={key: tuple(found) for key, found in names.items()},
                    repos_not_captured=len(owned) - len(captured),
                )
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise sqlite_error("cannot read the captured sessions", exc, busy=True) from exc

    def _calls(self, db: sqlite3.Connection, rows: Iterable[Sequence[object]]) -> list[tuple[str, CapturedCall]]:
        """Newest first, so that is what the size limit keeps."""
        found: list[tuple[str, CapturedCall]] = []
        room, now = MAX_TEXT_BYTES, self._clock.now()
        for stream, sequence, session_ref, kind, recorded_at, digest, holder, metadata, repo_id in rows:
            if room <= 0:
                break
            text = read_held_blob_or_none(
                db, self._store.cas, self._policy, str(digest), holder_kind="event", holder_id=str(holder), now=now
            )
            room -= len(text or b"")
            assert isinstance(sequence, int) and isinstance(metadata, bytes | str)
            found.append((str(repo_id), CapturedCall(
                producer_stream=str(stream), sequence=sequence, session_ref=str(session_ref),
                finished=kind == "command_result", recorded_at=str(recorded_at),
                payload=None if text is None else json.loads(text), facts=json.loads(metadata),
            )))
        return found

    def _skills(self, db: sqlite3.Connection, owner_id: str) -> tuple[Origin, ...]:
        """By family, the first version, as long as one version is in use."""
        revoked = self._policy.list_revoked_skill_digests()
        first: dict[str, Origin] = {}
        for family_id, title, repo_id, session_ref, at, active in db.execute(_SKILLS, (owner_id,)):
            usable = [key for key in json.loads(active) if key not in revoked and not self._policy.is_quarantined(key)]
            if usable and family_id not in first:
                first[family_id] = Origin("skill", family_id, title, repo_id, session_ref, datetime.fromisoformat(at))
        return tuple(first.values())

    def _lessons(self, db: sqlite3.Connection, owner_id: str) -> tuple[Origin, ...]:
        revoked = {key for key, _ in self._policy.lesson_revocation_keys()}
        first: dict[str, Origin] = {}
        for lesson_id, repo_id, session_ref, at in db.execute(_LESSONS, (owner_id,)):
            if lesson_id not in first and lesson_id not in revoked:
                first[lesson_id] = Origin("lesson", lesson_id, "", repo_id, session_ref, datetime.fromisoformat(at))
        return tuple(first.values())


def _sessions(db: sqlite3.Connection, calls: Iterable[tuple[str, CapturedCall]]) -> tuple[CapturedSession, ...]:
    grouped: dict[tuple[str, str], list[CapturedCall]] = {}
    repos: dict[tuple[str, str], str] = {}
    read: dict[str, set[int]] = {}
    for repo_id, call in calls:
        key = (call.producer_stream, call.session_ref or "")
        grouped.setdefault(key, []).append(call)
        repos[key] = repo_id
        read.setdefault(call.producer_stream, set()).add(call.sequence)
    missing = {stream: list(_missing(db, stream, sequences)) for stream, sequences in read.items()}
    out = []
    for (stream, session_ref), found in grouped.items():
        first, last = min(call.sequence for call in found), max(call.sequence for call in found)
        # what is lost right after the last one kept may belong to this session, too
        end = min((at for at in read[stream] if at > last), default=None)
        out.append(CapturedSession(
            repos[stream, session_ref], "claude-code", tuple(found),
            tuple(gap for gap in missing[stream]
                  if gap.sequence + gap.count > first and (end is None or gap.sequence < end)),
        ))
    return tuple(out)


def _missing(db: sqlite3.Connection, stream: str, read: set[int]) -> Iterable[CapturedGap]:
    """What the stream lost, and what it holds but was not read, for example because the clock was set back."""
    first = min(read)
    for sequence, count in db.execute(_GAPS, (stream, first)):
        yield CapturedGap(stream, sequence, count)
    for (sequence,) in db.execute(_STORED, (stream, first)):
        if sequence not in read:
            yield CapturedGap(stream, sequence, 1)


__all__ = ["MAX_CALLS", "MAX_TEXT_BYTES", "SessionFactsReader"]
