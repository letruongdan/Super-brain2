"""Owner-approved upgrade rule (2026-11-28): a fallback gap whose id is derived from its slot, replayed onto a
producer gap an earlier binary committed with a random id at the same (producer_stream, sequence, repo_id,
checkout_id), is a dedup. The stored gap stays, the sequence is acknowledged as a gap, and Events keep their own
conflict check. Without it the hook (which cannot recover a random id after the old frame was ACKed and deleted)
would poison the stream's drain with IDEMPOTENCY_CONFLICT."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application.capture_ingest import CaptureIngestService
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.composition.migrate_entry import migrate_offline
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import CaptureBatchCommand, DaemonConfig, Principal, RepoPolicy
from superbrain.domain.capture.outbox_rules import partition_pending_for_batch
from superbrain.ports.capture import (
    CaptureBatchAck,
    CaptureEventRecord,
    ProducerCaptureGap,
    StagedCaptureEvent,
)
from superbrain.ports.capture_slots import fallback_gap_id
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.kernel_schema import KERNEL_POLICY_MIGRATIONS, KERNEL_STORE_MIGRATIONS
from superbrain.storage.outbox import OutboxSpool
from superbrain.storage.runtime import Runtime, open_runtime
from tests.storage.test_outbox_r10_ack_durability import _repo_root_with_36bf08d9
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime, reopen_kernel_job_runtime

_STREAM, _REPO, _CHK, _PRINCIPAL = "stream-legacy-gap", "repo-legacy-gap", "chk-legacy-gap", "principal-legacy-gap"
_AT = "2026-11-28T08:00:00Z"
_NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def _gap(gap_id: str, seq: int = 1, reason: str = "hook_timeout") -> ProducerCaptureGap:
    return ProducerCaptureGap(gap_id=gap_id, producer_stream=_STREAM, sequence=seq, reason=reason, recorded_at=_AT,
                              estimated_count=1, duration_ms=5)


def _event(seq: int, note: str = "ok") -> StagedCaptureEvent:
    payload: dict[str, JsonValue] = {"cmd": "pytest", "note": note}
    body = canonical_json(payload)
    return StagedCaptureEvent(
        record=CaptureEventRecord(event_id=f"ev-legacy-gap-{seq}", producer_stream=_STREAM, sequence=seq,
                                  harness_id="claude-code", kind="tool_post", recorded_at=_AT, payload=payload),
        payload_bytes=body, payload_digest=digest_bytes(body), source="unknown", source_verification="unverified",
    )


def _commit(
    rt: Runtime, *, events: tuple[StagedCaptureEvent, ...] = (), gaps: tuple[ProducerCaptureGap, ...] = (),
    checkout_id: str = _CHK,
) -> CaptureBatchAck:
    return KernelCaptureStore(rt.store).commit_staged_batch(
        producer_stream=_STREAM, repo_id=_REPO, checkout_id=checkout_id, principal_id=_PRINCIPAL,
        events=events, gaps=gaps, now=_NOW,
    )


def _stored_gap(rt: Runtime, seq: int) -> tuple[str, str]:
    row = rt.store._db.execute(
        "SELECT gap_id, checkout_id FROM capture_gaps WHERE producer_stream = ? AND sequence = ? "
        "AND gap_origin = 'producer'", (_STREAM, seq),
    ).fetchone()
    return str(row[0]), str(row[1])


_LEGACY_SCRIPT = """
import json, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from superbrain.adapters.os import os_adapters
from superbrain.composition.kernel_projections import kernel_store_extensions
from superbrain.core.ids import new_id
from superbrain.ports.capture import ProducerCaptureGap
from superbrain.storage.capture_events import KernelCaptureStore
from superbrain.storage.runtime import admit_existing_pair, open_runtime_under_lease
root, store_id, stream, repo, chk, principal, at = sys.argv[2:9]
os_ = os_adapters()
handlers, kinds = kernel_store_extensions()
rt = open_runtime_under_lease(admit_existing_pair(Path(root), store_id, os_, purpose="serve"),
                              handlers=handlers, kinds=kinds)
try:
    gap_id = f"gap-{new_id()}"  # the id the 4e33772 hook mints for its timeout gap (hook_entry._gap_for)
    gap = ProducerCaptureGap(gap_id=gap_id, producer_stream=stream, sequence=1, reason="hook_timeout",
                             recorded_at=at, estimated_count=1, duration_ms=5)
    ack = KernelCaptureStore(rt.store).commit_staged_batch(
        producer_stream=stream, repo_id=repo, checkout_id=chk, principal_id=principal, events=(), gaps=(gap,),
        now=datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc))
    print(json.dumps({"acked": list(ack.acked_producer_gap_sequences), "gap_id": gap_id}))
finally:
    rt.close()
"""


def _legacy_commit_gap(tmp: Path, root: Path, store_id: str) -> tuple[list[int], str]:
    """Run 4e33772 (from git) against the same DB: it commits the gap its hook would mint and returns (ACK, gap id)."""
    repo_root = _repo_root_with_36bf08d9()
    if repo_root is None:
        pytest.skip("4e33772 is not reachable from this checkout")
    legacy = tmp / "legacy-src-4e33772"
    legacy.mkdir()
    tar_bytes = subprocess.check_output(["git", "-C", str(repo_root), "archive", "--format=tar", "4e33772", "src"])
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
        tf.extractall(legacy, filter="data")
    proc = subprocess.run(
        [sys.executable, "-I", "-c", _LEGACY_SCRIPT, str(legacy / "src"), str(root), store_id, _STREAM, _REPO, _CHK,
         _PRINCIPAL, _AT],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    return list(out["acked"]), str(out["gap_id"])


_LEGACY_SHAPE = re.compile(r"gap-[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def _legacy_store(tmp: Path) -> tuple[Path, str, str]:
    os_ = os_adapters()
    root = tmp / "store"
    handlers, kinds = kernel_store_extensions()
    rt = open_runtime(
        root,
        os_,
        handlers=handlers,
        kinds=kinds,
        store_migrations=KERNEL_STORE_MIGRATIONS[:8],
        policy_migrations=KERNEL_POLICY_MIGRATIONS[:5],
    )
    store_id = rt.store.store_id
    rt.close()
    acked, legacy_id = _legacy_commit_gap(tmp, root, store_id)
    assert acked == [1]
    assert _LEGACY_SHAPE.fullmatch(legacy_id), legacy_id
    migrate_offline(
        DaemonConfig(
            version=1,
            data_root=root,
            expected_store_id=store_id,
            cert_path=tmp / "unused.pem",
            key_path=tmp / "unused.key",
        ),
        os_,
    )
    return root, store_id, legacy_id


def test_upgrade_replays_a_slot_derived_gap_onto_an_acked_legacy_gap(trusted_tmp: Path) -> None:
    os_ = os_adapters()
    root, store_id, legacy_id = _legacy_store(trusted_tmp)
    new_gap = _gap(fallback_gap_id(_STREAM, 1), reason="outbox_full")
    for _restart in range(2):  # upgraded daemon on the same DB, then once more after a restart
        rt = reopen_kernel_job_runtime(root, store_id, os_)
        try:
            ack = _commit(rt, events=(_event(2),), gaps=(new_gap,))
            assert ack.acked_producer_gap_sequences == (1,)  # gap ACK
            assert ack.committed_event_sequences == (2,)  # Event ACK
            assert _stored_gap(rt, 1) == (legacy_id, _CHK)  # the stored gap is kept as it was
        finally:
            rt.close()
    rt = reopen_kernel_job_runtime(root, store_id, os_)
    try:
        assert 1 in _commit(rt, events=(_event(1),)).committed_event_sequences  # a late Event still lands
        with pytest.raises(BrainError) as other_content:
            _commit(rt, events=(_event(2, note="different"),))
        assert other_content.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
        with pytest.raises(BrainError) as contradicting_batch:  # one batch, two different gaps at the slot
            _commit(rt, gaps=(new_gap, _gap(legacy_id)))
        assert contradicting_batch.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
        assert _commit(rt, gaps=(_gap(legacy_id),)).acked_producer_gap_sequences == (1,)  # same identity: dedup
    finally:
        rt.close()


def test_real_drain_after_upgrade_does_not_stall_on_the_legacy_gap(trusted_tmp: Path) -> None:
    """The upgraded hook writes its slot fallback plus a new Event into the outbox; the drain sends them through the
    daemon's ingest path, applies both ACKs and leaves nothing pending, also across a restart."""
    os_ = os_adapters()
    root, store_id, legacy_id = _legacy_store(trusted_tmp)
    box = trusted_tmp / "outbox"
    spool = OutboxSpool(box, permissions=os_.permissions)
    assert spool.enqueue_fallback_gap(producer_stream=_STREAM, sequence=1, dedup_key=None, reason="outbox_full",
                                      recorded_at=_AT, duration_ms=9) is not None
    spool.enqueue_event(_event(2).record)
    principal = Principal(principal_id=_PRINCIPAL, owner_id="owner-legacy-gap", harness_id="claude-code",
                          machine_id="box-legacy-gap")
    drains = 0
    for _restart in range(2):
        pending = OutboxSpool(box, permissions=os_.permissions).read_pending(limit=10, producer_stream=_STREAM)
        if not pending:
            break
        drains += 1
        assert [(e.record_kind, e.sequence) for e in pending] == [("capture_gap", 1), ("event", 2)]
        rt = reopen_kernel_job_runtime(root, store_id, os_)
        try:
            ingest = CaptureIngestService(capture_store=KernelCaptureStore(rt.store), privacy_filter=PrivacyFilter(),
                                          clock=FakeClock(_NOW))
            for batch in partition_pending_for_batch(pending):
                ack = ingest.ingest_batch(
                    CaptureBatchCommand(producer_stream=_STREAM, repo_id=_REPO, checkout_id=_CHK,
                                        events=tuple(json.loads(e.payload_json) for e in batch), token="tok-drain"),
                    principal=principal, repo_policy=RepoPolicy(repo_id=_REPO, owner_id="owner-legacy-gap"),
                    layer2_lookup=lambda _h: None,
                )
                assert ack.acked_producer_gap_sequences == (1,) and ack.committed_event_sequences == (2,)
                spool.apply_ack(ack)
            assert _stored_gap(rt, 1) == (legacy_id, _CHK)
        finally:
            rt.close()
    assert drains == 1
    assert OutboxSpool(box, permissions=os_.permissions).read_pending(limit=10) == []


@pytest.mark.parametrize(
    "variant",
    ["random-id", "other-checkout", "slot-derived-stored-other-reason", "current-explicit-custom-id",
     "legacy-shape-other-reason"],
)
def test_other_gap_mismatches_at_a_committed_slot_stay_conflicts(trusted_tmp: Path, variant: str) -> None:
    rt = open_kernel_job_runtime(trusted_tmp / "store", os_adapters())
    legacy_shaped = "gap-019a1b2c-3d4e-7f00-8a1b-2c3d4e5f6a7b"
    try:
        stored = {
            "slot-derived-stored-other-reason": _gap(fallback_gap_id(_STREAM, 1)),
            "current-explicit-custom-id": _gap("incident-gap-203", reason="corrupted_tail"),
            "legacy-shape-other-reason": _gap(legacy_shaped, reason="privacy_rejected"),
        }.get(variant, _gap(legacy_shaped))
        _commit(rt, gaps=(stored,))
        assert _commit(rt, gaps=(stored,)).acked_producer_gap_sequences == (1,)  # its own replay is a dedup
        with pytest.raises(BrainError) as err:
            if variant == "random-id":  # not a slot-derived fallback: identity mismatch is still a conflict
                _commit(rt, gaps=(_gap("gap-another-random-2"),))
            elif variant == "other-checkout":  # slot-derived, but another checkout's scope
                _commit(rt, gaps=(_gap(fallback_gap_id(_STREAM, 1)),), checkout_id="chk-someone-else")
            else:  # the stored gap is not an earlier binary's timeout gap: no exception applies
                _commit(rt, gaps=(_gap(fallback_gap_id(_STREAM, 1), reason="outbox_full"),))
        assert err.value.code is ErrorCode.IDEMPOTENCY_CONFLICT
    finally:
        rt.close()
