"""What the store already keeps for the places of a producer's stream."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator

_SQL_CHUNK = 200


def _chunk_ints(values: Iterable[int], size: int = _SQL_CHUNK) -> Iterator[list[int]]:
    buf: list[int] = []
    for val in values:
        buf.append(val)
        if len(buf) >= size:
            yield buf
            buf = []
    if buf:
        yield buf


def query_existing_events(
    db: sqlite3.Connection, producer_stream: str, seqs: Iterable[int]
) -> dict[int, tuple[str, str, str, str, str, str, str, str | None]]:
    out: dict[int, tuple[str, str, str, str, str, str, str, str | None]] = {}
    for chunk in _chunk_ints(seqs):
        placeholders = ",".join("?" for _ in chunk)
        rows = db.execute(
            "SELECT sequence, event_id, payload_digest, kind, recorded_at, harness_id, "
            f"repo_id, checkout_id, session_ref FROM capture_events "
            f"WHERE producer_stream = ? AND sequence IN ({placeholders})",
            (producer_stream, *chunk),
        ).fetchall()
        for row in rows:
            out[int(row[0])] = (
                str(row[1]), str(row[2]), str(row[3]), str(row[4]),
                str(row[5]), str(row[6]), str(row[7]), None if row[8] is None else str(row[8]),
            )
    return out


def query_existing_prod_gaps(
    db: sqlite3.Connection, producer_stream: str, seqs: Iterable[int]
) -> dict[int, tuple[tuple[str, str, str], str, str]]:
    """Stored producer gap per sequence: ``(identity, repo_id, checkout_id)``."""
    out: dict[int, tuple[tuple[str, str, str], str, str]] = {}
    for chunk in _chunk_ints(seqs):
        placeholders = ",".join("?" for _ in chunk)
        rows = db.execute(
            "SELECT sequence, gap_id, reason, recorded_at, repo_id, checkout_id FROM capture_gaps "
            f"WHERE producer_stream = ? AND gap_origin = 'producer' AND sequence IN ({placeholders})",
            (producer_stream, *chunk),
        ).fetchall()
        for row in rows:
            out[int(row[0])] = ((str(row[1]), str(row[2]), str(row[3])), str(row[4]), str(row[5]))
    return out


__all__ = ["query_existing_events", "query_existing_prod_gaps"]
