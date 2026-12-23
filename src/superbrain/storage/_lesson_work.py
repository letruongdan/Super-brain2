"""What the hook captured while a lesson was worked on, read back for the owner (spec 8.2). Read only."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from superbrain.ports.lesson_store import CapturedCall, CapturedGap
from superbrain.ports.lessons import AgentReport
from superbrain.storage.ledger import Txn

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
_CALLS_SQL = (
    "SELECT producer_stream, sequence, session_ref, kind, recorded_at, payload_digest, cas_holder_id, "
    "source_metadata_json FROM capture_events WHERE repo_id = ? AND checkout_id = ? AND committed_at >= ? "
    "AND recorded_at >= ? AND recorded_at <= ? AND harness_id = 'claude-code' "
    "AND kind IN ('tool_use', 'command_result') AND instr(CAST(source_metadata_json AS TEXT), '\"call_ref\"') > 0 "
    "ORDER BY recorded_at DESC, sequence DESC LIMIT ?"
)
_GAPS_SQL = (
    "SELECT sequence, estimated_count FROM capture_gaps WHERE producer_stream = ? AND status != 'closed' "
    "AND sequence <= ? AND sequence + estimated_count > ?"
)


def captured_work(
    txn: Txn, reports: Sequence[AgentReport], owner_id: str
) -> tuple[tuple[CapturedCall, ...], tuple[CapturedGap, ...]]:
    rows: dict[tuple[str, int], tuple[Any, ...]] = {}
    for report in reports[-MAX_REPORTS:]:
        window = txn.db.execute(_WINDOW_SQL, (report.task_id, owner_id, f"sha256:{report.session_id}")).fetchone()
        if window is not None:
            repo_id, checkout_id, start, end = window
            for row in txn.db.execute(_CALLS_SQL, (repo_id, checkout_id, start, start, end, MAX_CALLS)):
                rows[(row[0], row[1])] = tuple(row)
    calls: list[CapturedCall] = []
    room = MAX_TEXT_BYTES
    for row in sorted(rows.values(), key=lambda item: (item[4], item[1]), reverse=True)[:MAX_CALLS]:
        if room <= 0:
            break
        stream, sequence, session_ref, kind, recorded_at, digest, holder, metadata = row
        text = txn.read_held_blob(digest, holder_id=holder)
        room -= len(text or b"")
        calls.append(
            CapturedCall(
                producer_stream=stream, sequence=sequence, session_ref=session_ref, finished=kind == "command_result",
                recorded_at=recorded_at, payload=None if text is None else json.loads(text),
                facts=json.loads(metadata),
            )
        )
    spans: dict[str, tuple[int, int]] = {}
    for call in calls:
        low, high = spans.get(call.producer_stream, (call.sequence, call.sequence))
        spans[call.producer_stream] = (min(low, call.sequence), max(high, call.sequence))
    gaps = [
        CapturedGap(stream, sequence, count)
        for stream, (low, high) in spans.items()
        for sequence, count in txn.db.execute(_GAPS_SQL, (stream, high, low))
    ]
    return tuple(calls), tuple(gaps)


__all__ = ["MAX_CALLS", "MAX_REPORTS", "MAX_TEXT_BYTES", "captured_work"]
