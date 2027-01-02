"""What the hooks queue while the owner has capture switched off never reaches the store (F169)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.capture_ingest import CaptureIngestService
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition import hook_entry
from superbrain.composition.doctor_probes_sp2_store import probe_sp2_store_readonly
from superbrain.composition.hook_entry import run_hook
from superbrain.core.errors import BrainError
from superbrain.core.kernel import CaptureBatchCommand, Principal, RepoPolicy
from superbrain.domain.capture.off_periods import off_periods, recorded_while_off
from superbrain.ports.capture import CaptureBatchAck, CaptureEventRecord, ProducerCaptureGap, StagedCaptureEvent
from superbrain.ports.capture_slots import HOOK_FALLBACK_REASONS, fallback_gap_id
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


def _sent(client: Client, *records: CaptureEventRecord | ProducerCaptureGap, stream: str = "") -> CaptureBatchAck:
    """Straight to the service, as a queue that was copied or damaged could send it."""
    w, stream = client.workspace, stream or client.stream
    def act(rt: Any) -> CaptureBatchAck:
        bound: list[StagedCaptureEvent] = []
        ack = CaptureIngestService(
            capture_store=KernelCaptureStore(rt.store), privacy_filter=PrivacyFilter(), clock=rt.policy._os.clock,
        ).ingest_batch(
            CaptureBatchCommand(stream, w.repo_id, w.checkout_id, tuple(r.to_dict() for r in records), "token"),
            principal=Principal("one", "owner", HARNESS, "box"), repo_policy=RepoPolicy(w.repo_id, "owner"),
            layer2_lookup=lambda _h: None, before_commit=bound.extend, switches=[(_T, False), (_T + _MINUTE, True)],
        )
        assert {ev.record.sequence for ev in bound} <= set(ack.committed_event_sequences)
        return ack
    found = client.on_store(act)
    assert isinstance(found, CaptureBatchAck)
    return found


_MINUTE = timedelta(minutes=1)
_OFF, _ON = "2027-01-02T10:00:30.000000Z", "2027-01-02T10:05:00.000000Z"


def _event(at: str, sequence: int = 1, event_id: str = "ev-1", stream: str = "stream", **more: Any) -> Any:
    return CaptureEventRecord(event_id=event_id, producer_stream=stream, sequence=sequence, harness_id=HARNESS,
                              kind="tool_post", recorded_at=at, payload={"n": 1}, source_metadata=more)


def _own_gap(gap_id: str = "", reason: str = "hook_timeout") -> ProducerCaptureGap:
    return ProducerCaptureGap(gap_id=gap_id or fallback_gap_id("stream", 1), producer_stream="stream", sequence=1,
                              reason=reason, recorded_at=_OFF, estimated_count=5, duration_ms=7)


def test_a_place_that_was_dropped_stays_dropped(client: Client) -> None:
    """Whatever time a later copy carries, in the same batch or after it, before the brain restarts or after."""
    assert _sent(client, _event(_ON), _event(_OFF), stream="stream").committed_event_sequences == (1,)
    for again in (_event(_ON), _event(_OFF), _event(_ON, event_id="ev-other")):
        ack = _sent(client, again, stream="stream")
        assert (ack.committed_event_sequences, ack.accepted_count) == ((1,), 0)
    assert (client.stored(), _gaps(client)) == ([], [(1, "policy_disabled")])


def test_two_queues_may_drop_an_event_with_the_same_name(client: Client) -> None:
    for stream, sequence in (("stream", 1), ("stream", 2), ("other", 1)):
        ack = _sent(client, _event(_OFF, sequence, stream=stream), stream=stream)
        assert ack.committed_event_sequences == (sequence,)
    assert _gaps(client) == [(1, "policy_disabled"), (1, "policy_disabled"), (2, "policy_disabled")]


_BATCHES = pytest.mark.parametrize("batches", ["gap event", "event gap", "gap,event", "event,gap"])


@_BATCHES
@pytest.mark.parametrize("gap_id", ["", "gap-019a1b2c-3d4e-7f00-8a1b-2c3d4e5f6a7b"])
def test_a_gap_of_the_hook_for_the_same_place_does_not_stop_the_queue(
    client: Client, batches: str, gap_id: str
) -> None:
    """A hook that ran out of time leaves a gap, and its event may have been written all the same."""
    one = {"gap": _own_gap(gap_id), "event": _event(_OFF)}
    acks = [_sent(client, *(one[name] for name in batch.split()), stream="stream") for batch in batches.split(",")]
    assert {seq for ack in acks for seq in ack.committed_event_sequences} == {1}
    assert {seq for ack in acks for seq in ack.acked_producer_gap_sequences} == {1}
    later = _sent(client, _event(_ON), _own_gap(), stream="stream")
    assert (later.committed_event_sequences, later.acked_producer_gap_sequences) == ((1,), (1,))
    assert (client.stored(), _gaps(client)) == ([], [(1, "policy_disabled")])
    assert [tuple(row) for row in client.on_store(lambda rt: rt.store._db.execute(
        "SELECT estimated_count, duration_ms FROM capture_gaps").fetchall())] == [(1, None)]


@_BATCHES
@pytest.mark.parametrize("gap_id", ["", "gap-own"])
def test_a_loss_of_something_else_is_never_rewritten(client: Client, batches: str, gap_id: str) -> None:
    """No producer uses a place twice, so this is refused as every other second use of a place is."""
    one = {"gap": _own_gap(gap_id, "corrupted_tail"), "event": _event(_OFF)}
    with pytest.raises(BrainError, match="idempotency conflict"):
        for batch in batches.split(","):
            _sent(client, *(one[name] for name in batch.split()), stream="stream")
    first = {"gap,event": [(1, "corrupted_tail")], "event,gap": [(1, "policy_disabled")]}
    assert (client.stored(), _gaps(client)) == ([], first.get(batches, []))


def test_each_record_is_counted_once(client: Client) -> None:
    off, gap = _event(_OFF), _own_gap()
    for records, counts in (((off, off, gap), (1, 2)), ((off, off, gap, gap), (0, 4)), ((_event(_ON, 2),) * 2, (1, 1))):
        ack = _sent(client, *records, stream="stream")
        assert (ack.accepted_count, ack.deduped_count) == counts


def test_numbers_of_requests_made_while_capture_was_off_are_taken_out(client: Client) -> None:
    """A ``Stop`` names the requests of the last two turns, so it may look back into the time it was off."""
    times = ("2027-01-02T09:59:59.5Z", _OFF, None, "soon", _ON)
    _sent(client, _event(_ON, requests=[{"at": at, "output_tokens": n} for n, at in enumerate(times)], incomplete=None),
          _event(_ON, 2, requests=[{"at": _ON}], incomplete=None), _event(_ON, 3, requests="x", incomplete="cut"),
          _event(_ON, 4, requests=[{"at": _OFF}, 7], incomplete="over_limit"), stream="stream")
    kept = client.on_store(lambda rt: [json.loads(row[0]) for row in rt.store._db.execute(
        "SELECT source_metadata_json FROM capture_events ORDER BY sequence").fetchall()])
    assert [(item["requests"], item["incomplete"]) for item in kept] == [
        ([{"at": times[0], "output_tokens": 0}, {"at": _ON, "output_tokens": 4}], "capture_was_off"),
        ([{"at": _ON}], None), ("x", "cut"), ([], "over_limit")]


def test_what_was_taken_while_capture_was_on_stays_as_it_is(client: Client) -> None:
    assert _sent(client, _event(_ON), stream="stream").accepted_count == 1
    with pytest.raises(BrainError, match="idempotency conflict"):
        _sent(client, _event(_OFF), stream="stream")
    assert (client.stored(), _gaps(client)) == ([1], [])


@pytest.mark.parametrize("hook_at,stored", [(_OFF, []), (_ON, [1]), ("yesterday", [1]), (7, [1])])
def test_the_time_a_host_sends_cannot_bring_an_event_in(client: Client, hook_at: object, stored: list[int]) -> None:
    before = "2027-01-02T09:00:00Z"
    _sent(client, _event(before, hook_at=hook_at), stream="stream")
    assert client.stored() == stored


@pytest.mark.parametrize("harness,body", [
    ("codex", {"hook_event_name": "PostModelRequest", "session_id": "one", "request_id": "r", "attempt_number": 1}),
    (HARNESS, {"hook_event_name": "Stop", "session_id": "one", "prompt_id": "p"}),
    ("antigravity", {"hookEventName": "Stop", "conversationId": "one"}),
    ("opencode", {"hook": "model.request", "event": {"id": "r", "sessionID": "one"}, "time": 1_700_000_000}),
])
def test_an_event_that_keeps_only_numbers_keeps_its_time(
    trusted_tmp: Path, harness: str, body: dict[str, Any]
) -> None:
    box = OutboxSpool(trusted_tmp / "outbox", permissions=os_adapters().permissions)
    where = {"directory" if harness == "opencode" else "cwd": str(trusted_tmp)}
    sent = {**body, **where, "recorded_at": "not a time", "observed_at": "2023-11-14T22:13:20Z"}
    assert run_hook(json.dumps(sent).encode(), outbox_dir=box._root, default_harness_id=harness,
                    checkout_root=trusted_tmp, producer_stream="stream", spool_factory=lambda _d: box) == 0
    (entry,) = box.read_pending(limit=10)
    record = json.loads(entry.payload_json)
    assert (record["kind"], record["recorded_at"][:19]) == ("model_request", "2023-11-14T22:13:20")
    assert record["source_metadata"]["hook_at"] > "2024"


def test_every_reason_a_hook_gives_is_known_as_its_own() -> None:
    assert set(hook_entry._GAP_REASONS.values()) == HOOK_FALLBACK_REASONS


@pytest.mark.parametrize("key", ["recorded_at", "observed_at", "timestamp", "created_at"])
def test_a_hook_says_when_it_ran_where_the_host_gave_the_time(trusted_tmp: Path, key: str) -> None:
    def sent(**more: object) -> dict[str, Any]:
        box = OutboxSpool(trusted_tmp / f"outbox-{len(more)}", permissions=os_adapters().permissions)
        body = {"session_id": "one", "cwd": str(trusted_tmp), "hook_event_name": "PostToolUse", "tool_name": "Bash",
                "tool_use_id": "call", "tool_input": {"command": "ls"}, "tool_response": {"stdout": "a"}, **more}
        assert run_hook(json.dumps(body).encode(), outbox_dir=box._root, default_harness_id=HARNESS,
                        checkout_root=trusted_tmp, producer_stream="stream", spool_factory=lambda _d: box) == 0
        (entry,) = box.read_pending(limit=10)
        record: dict[str, Any] = json.loads(entry.payload_json)
        return record

    started = datetime.now(UTC)
    record = sent(**{key: 1_700_000_000})
    assert record["recorded_at"].startswith("2023-11-14")
    assert started <= datetime.fromisoformat(record["source_metadata"]["hook_at"]) <= datetime.now(UTC)
    record = sent()
    assert "hook_at" not in record["source_metadata"] and datetime.fromisoformat(record["recorded_at"]) >= started


@pytest.mark.parametrize("recorded_at,dropped", [
    ("2027-01-02T09:59:59.999999Z", False), ("2027-01-02T10:00:00.000000Z", True),
    ("2027-01-02T10:00:59.999Z", True), ("2027-01-02T10:01:00.000000Z", False),
    ("2027-01-02T10:04:59Z", False), ("2027-01-02T10:05:00Z", True),  # half of this second capture was on
    ("2027-01-02T12:00:00+02:00", True), ("2027-01-02T12:00:00.000Z", True),  # still off
    ("2027-01-02T10:05:00.000000Z", True), ("2027-01-02T10:05:00.499000Z", False),  # filled up by the hook
    ("2027-01-02T10:05:00.499999Z", False), ("2027-01-02T10:04:59.000000Z", False),
    ("9999-12-31T23:59:59.999999Z", True), ("9999-12-31T23:59:59Z", True), ("0001-01-01T00:00:00Z", False),
])
def test_the_edges_of_an_off_period(recorded_at: str, dropped: bool) -> None:
    periods = off_periods([
        (_T - timedelta(hours=1), True), (_T, False), (_T + timedelta(seconds=30), False),
        (_T + timedelta(minutes=1), True), (_T + timedelta(minutes=5, milliseconds=500), False),
    ])
    assert recorded_while_off(recorded_at, periods) is dropped
