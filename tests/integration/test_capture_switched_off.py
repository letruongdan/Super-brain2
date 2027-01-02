"""What the hooks queue while the owner has capture switched off never reaches the store (F169)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.composition.doctor_probes_sp2_store import probe_sp2_store_readonly
from superbrain.domain.capture.off_periods import off_periods, recorded_while_off
from superbrain.ports.capture import CaptureBatchAck, CaptureEventRecord
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_capture_drain import HARNESS, Client
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import open_test_loopback_transport

_T = datetime(2027, 1, 2, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def client() -> Iterator[Client]:
    with open_test_loopback_transport(get_shared_t7_transport_template(), name="switched-off") as h:
        yield Client(h)


def _hook(client: Client, at: datetime) -> None:
    client.queued += 1
    client.queue().enqueue_event(CaptureEventRecord(
        event_id=f"ev-{client.queued}", producer_stream=client.stream, sequence=client.queued, harness_id=HARNESS,
        kind="tool_post", recorded_at=at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"), payload={"n": client.queued},
    ))


def _switch(client: Client, on: bool) -> datetime:
    """Returns when the brain says it happened."""
    def act(rt: Any) -> datetime:
        intent = rt.policy.set_repo_policy(client.workspace.repo_id, automatic_capture_enabled=on)
        return datetime.fromisoformat(intent.created_at)
    found = client.on_store(act)
    assert isinstance(found, datetime)
    return found


def _gaps(client: Client) -> list[tuple[int, str]]:
    return [(int(a), str(b)) for a, b in client.on_store(lambda rt: rt.store._db.execute(
        "SELECT sequence, reason FROM capture_gaps ORDER BY sequence").fetchall())]


def test_only_what_was_queued_while_capture_was_off_is_dropped(client: Client) -> None:
    off = _switch(client, False)
    _hook(client, off - timedelta(milliseconds=1))  # A: before the owner switched it off
    _hook(client, off)  # B: while it is off
    client.drainer()._deliver()
    assert (client.stored(), client.waiting()) == ([], 2)
    client.on_store(lambda rt: rt.policy._os.clock.advance(timedelta(minutes=1)))
    on = _switch(client, True)
    _hook(client, on - timedelta(milliseconds=1))  # B
    _hook(client, on)  # C: on again
    client.drainer()._deliver()
    assert (client.stored(), client.waiting()) == ([1, 4], 0)
    assert _gaps(client) == [(2, "policy_disabled"), (3, "policy_disabled")]
    held = client.on_store(lambda rt: [
        rt.store._db.execute("SELECT COUNT(*) FROM capture_events WHERE event_id IN ('ev-2', 'ev-3')").fetchone()[0]])
    assert held == [0]


def test_a_dropped_event_that_is_sent_again_is_answered_the_same_way(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    off = _switch(client, False)
    client.on_store(lambda rt: rt.policy._os.clock.advance(timedelta(minutes=1)))
    _switch(client, True)
    _hook(client, off)
    apply_ack, answers = OutboxSpool.apply_ack, list[CaptureBatchAck]()

    def _first_answer_lost(self: OutboxSpool, ack: CaptureBatchAck, **kwargs: Any) -> int:
        answers.append(ack)
        return 0 if len(answers) == 1 else apply_ack(self, ack, **kwargs)

    monkeypatch.setattr(OutboxSpool, "apply_ack", _first_answer_lost)
    client.drainer()._deliver()
    assert [(a.committed_event_sequences, a.accepted_count, a.deduped_count) for a in answers] == [
        ((1,), 1, 0), ((1,), 0, 1)]
    assert (client.stored(), client.waiting(), _gaps(client)) == ([], 0, [(1, "policy_disabled")])


def test_dropping_on_purpose_is_not_reported_as_a_loss(client: Client, tmp_path: Path) -> None:
    off = _switch(client, False)
    client.on_store(lambda rt: rt.policy._os.clock.advance(timedelta(minutes=1)))
    _switch(client, True)
    _hook(client, off)
    client.drainer()._deliver()
    assert _gaps(client) == [(1, "policy_disabled")]
    assert client.on_store(lambda rt: KernelCaptureStore(rt.store).has_gaps()) is False
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    gaps, _sessions = probe_sp2_store_readonly(
        client.h.data_root / "brain.db", scratch, now=datetime.now(UTC), errors=[])
    assert (gaps.open_daemon_gaps, gaps.producer_gaps) == (0, 0)


@pytest.mark.parametrize("recorded_at,dropped", [
    ("2027-01-02T09:59:59.999999Z", False), ("2027-01-02T10:00:00.000000Z", True),
    ("2027-01-02T10:00:59.999Z", True), ("2027-01-02T10:01:00.000000Z", False),
    ("2027-01-02T10:04:59Z", False), ("2027-01-02T10:05:00Z", True),  # half of this second capture was on
    ("2027-01-02T12:00:00+02:00", True), ("2027-01-02T12:00:00.000Z", True),  # still off
])
def test_the_edges_of_an_off_period(recorded_at: str, dropped: bool) -> None:
    periods = off_periods([
        (_T - timedelta(hours=1), True), (_T, False), (_T + timedelta(seconds=30), False),
        (_T + timedelta(minutes=1), True), (_T + timedelta(minutes=5, milliseconds=500), False),
    ])
    assert recorded_while_off(recorded_at, periods) is dropped
