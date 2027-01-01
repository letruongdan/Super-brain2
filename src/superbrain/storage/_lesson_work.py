"""What the hook captured while a lesson was worked on, read back for the owner (spec 8.2). Read only."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence

from superbrain.ports.capture_slots import READABLE_TOOLS
from superbrain.ports.lesson_store import CapturedCall, CapturedGap, CapturedStretch
from superbrain.ports.lessons import AgentReport
from superbrain.storage.ledger import Txn, canonical_time_sql

MAX_REPORTS = 3
MAX_CALLS = 400
MAX_TEXT_BYTES = 16 * 1024 * 1024
"""One notification is below 1 MiB, so this is passed by less than that. All of it is read on the owner thread."""

_WINDOW_SQL = (
    "SELECT t.repo_id, t.checkout_id, t.created_at, MAX(e.created_at) FROM tasks t "
    "JOIN episodes e ON e.task_id = t.task_id AND e.owner_id = t.owner_id "
    "WHERE t.task_id = ? AND t.owner_id = ? AND e.session_ref = ? GROUP BY t.task_id"
)
# An event is stored after it happened, so ``committed_at`` lets the index skip what is older than the task. Only the
# notifications the finder can use carry a ``call_ref``.
_AT = canonical_time_sql("recorded_at")
_CALLS_SQL = (
    f"SELECT producer_stream, sequence, session_ref, kind, {_AT}, payload_digest, cas_holder_id, "
    "source_metadata_json FROM capture_events WHERE repo_id = ? AND checkout_id = ? AND committed_at >= ? "
    f"AND {_AT} >= ? AND {_AT} <= ? AND harness_id IN {READABLE_TOOLS} "
    "AND kind IN ('tool_use', 'command_result') AND instr(CAST(source_metadata_json AS TEXT), '\"call_ref\"') > 0 "
    f"ORDER BY {_AT} DESC, sequence DESC LIMIT ?"
)
_STORED_SQL = (
    "SELECT sequence FROM capture_events WHERE producer_stream = ? AND sequence > ? AND sequence < ? "
    "AND instr(CAST(source_metadata_json AS TEXT), '\"call_ref\"') > 0"
)
_GAPS_SQL = (
    "SELECT sequence, estimated_count FROM capture_gaps WHERE producer_stream = ? AND status != 'closed' "
    "AND sequence <= ? AND sequence + estimated_count > ?"
)


def captured_work(txn: Txn, reports: Sequence[AgentReport], owner_id: str) -> tuple[CapturedStretch, ...]:
    """Newest report first, so that is what the size limit keeps."""
    found: list[CapturedStretch] = []
    room = MAX_TEXT_BYTES
    for report in reversed(reports[-MAX_REPORTS:]):
        window = txn.db.execute(_WINDOW_SQL, (report.task_id, owner_id, f"sha256:{report.session_id}")).fetchone()
        if window is None:
            continue
        repo_id, checkout_id, start, end = window
        rows = txn.db.execute(_CALLS_SQL, (repo_id, checkout_id, start, start, end, MAX_CALLS)).fetchall()
        calls: list[CapturedCall] = []
        for stream, sequence, session_ref, kind, recorded_at, digest, holder, metadata in rows:
            if room <= 0:
                break
            text = txn.read_held_blob(digest, holder_id=holder)
            room -= len(text or b"")
            calls.append(
                CapturedCall(
                    producer_stream=stream, sequence=sequence, session_ref=session_ref,
                    finished=kind == "command_result", recorded_at=recorded_at,
                    payload=None if text is None else json.loads(text), facts=json.loads(metadata),
                )
            )
        found.append(CapturedStretch(tuple(calls), tuple(_missing(txn, calls))))
    return tuple(found)


def _missing(txn: Txn, calls: Sequence[CapturedCall]) -> Iterator[CapturedGap]:
    """What the stream lost, and what it holds but was not read, for example because the clock was set back."""
    read: dict[str, set[int]] = {}
    for call in calls:
        read.setdefault(call.producer_stream, set()).add(call.sequence)
    for stream, sequences in read.items():
        low, high = min(sequences), max(sequences)
        for sequence, count in txn.db.execute(_GAPS_SQL, (stream, high, low)):
            yield CapturedGap(stream, sequence, count)
        for (sequence,) in txn.db.execute(_STORED_SQL, (stream, low, high)):
            if sequence not in sequences:
                yield CapturedGap(stream, sequence, 1)


__all__ = ["MAX_CALLS", "MAX_REPORTS", "MAX_TEXT_BYTES", "captured_work"]
