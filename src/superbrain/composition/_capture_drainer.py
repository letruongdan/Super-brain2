"""Delivers what the capture hooks queued to the brain while a harness has its MCP server open (spec 7.1).

A hook only writes to the queue on disk, because it has little time and the brain may be closed. The MCP server is the
part of the brain that lives as long as the harness does, so it delivers the queue: when it starts, every few seconds,
and once more when the harness closes. A harness closes its MCP server before its last hook is done, so the hook that
reports the end of a session delivers too (F198). What could not be delivered stays queued for the next session.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from superbrain.adapters.harness_config.bootstrap_templates import CAPTURE_OUTBOX_DIR
from superbrain.adapters.os.daemon_config import read_client_ca, read_client_credential, read_client_endpoint
from superbrain.core.client_profile import ClientProfile
from superbrain.core.errors import BrainError
from superbrain.core.hook_session import HOOK_HARNESSES, hook_producer_stream
from superbrain.core.incidents import log_failure

if TYPE_CHECKING:
    from types import TracebackType

    from superbrain.ports.os import OsAdapters

_INTERVAL_S = 5.0
_EXIT_WAIT_S = 2.0  # the harness is closing: what is not delivered by then waits for its next session
_BATCH_PAUSE_S = 0.05  # between looks: reading and clearing hold the queue's lock, and a hook may be waiting for it
_READ_EVENTS = 64  # one look into the queue
_BATCH_EVENTS = 16  # one store transaction: it must fit the daemon's 1.5 seconds for a request on a busy machine


def harness_of_profile(profile_path: Path) -> str | None:
    """``brain init --connect`` names a profile ``<harness>.<name>.profile.json``; any other profile has no hooks."""
    harness = profile_path.name.split(".", 1)[0]
    return harness if harness in HOOK_HARNESSES else None


class CaptureDrainer:
    """Background delivery of the queues of one harness; it never fails or delays the harness's own calls."""

    def __init__(self, profile_path: Path, profile: ClientProfile, os_: OsAdapters) -> None:
        self._profile, self._os = profile, os_
        self._harness = harness_of_profile(profile_path)
        self._queues = profile_path.parent / CAPTURE_OUTBOX_DIR
        self._stop = threading.Event()
        self._reported: set[str] = set()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> CaptureDrainer:
        if self._harness is not None and self._profile.workspace is not None:
            thread = threading.Thread(target=self._run, name="superbrain-capture-drain", daemon=True)
            with self._left_queued(set()):  # no thread to be had: the harness still gets its brain
                thread.start()
                self._thread = thread
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(_EXIT_WAIT_S)

    def deliver_now(self) -> None:
        """One look at the queues, for the hook that reports the end of a session; the caller bounds the time."""
        self._stop.set()  # nobody else is waiting for the queue's lock: no pause between batches
        if self._harness is not None and self._profile.workspace is not None:
            self._deliver()

    def _run(self) -> None:
        while True:
            closing = self._stop.is_set()
            self._deliver()
            if closing:
                return
            self._stop.wait(_INTERVAL_S)

    def _deliver(self) -> None:
        failed: set[str] = set()
        queues: list[Path] = []
        with self._left_queued(failed):
            queues = sorted(self._queues.glob(f"{self._harness}-*"))
        for queue in queues:  # each on its own: one that cannot be read must not hold back the others
            with self._left_queued(failed):
                self._drain(queue, failed)
        self._reported = failed

    @contextmanager
    def _left_queued(self, failed: set[str]) -> Iterator[None]:
        try:
            yield
        except Exception as err:  # noqa: BLE001 - the events stay queued, and the harness must not notice
            reason = err.code.value if isinstance(err, BrainError) else type(err).__name__
            # one line for a brain that stays closed, not one per queue every few seconds
            log_failure("capture_drain", level=self._level(reason, failed))

    def _level(self, reason: str, failed: set[str]) -> int:
        known = reason in self._reported or reason in failed
        failed.add(reason)
        return logging.DEBUG if known else logging.WARNING

    def _drain(self, queue: Path, failed: set[str]) -> None:
        from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
        from superbrain.cli_api.capture_client import CaptureClient
        from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
        from superbrain.composition.capture_drain_entry import drain_outbox
        from superbrain.storage._outbox_io import _STREAMS_DIR, stream_dir_key
        from superbrain.storage.outbox import OutboxSpool

        workspace = self._profile.workspace
        assert workspace is not None and self._harness is not None
        repo_id, checkout_id = workspace.expected_workspace_id, workspace.expected_checkout_id
        stream = hook_producer_stream(self._harness, repo_id, checkout_id)
        try:
            os.lstat(queue / _STREAMS_DIR / stream_dir_key(stream))
        except FileNotFoundError:
            return  # another checkout's queue: opening it would lock and scan it under that checkout's hooks
        spool = OutboxSpool(queue, permissions=self._os.permissions, file_lock=OUTBOX_FILE_LOCK)
        if not spool.read_pending(limit=1, producer_stream=stream):
            return
        target = LoopbackTarget(
            endpoint=read_client_endpoint(self._profile.endpoint_path, self._os),
            expected_store_id=self._profile.expected_store_id,
            ca_pem=read_client_ca(self._profile.ca_file, self._os),
            leaf_cert_sha256=self._profile.leaf_cert_sha256,
        )
        token = read_client_credential(self._profile.credential_file, self._os)
        client = CaptureClient(LoopbackClient(monotonic_ns=self._os.monotonic.monotonic_ns))
        while True:
            ack = drain_outbox(
                spool, client=client, target=target, producer_stream=stream, repo_id=repo_id, checkout_id=checkout_id,
                token=token, limit=_READ_EVENTS, batch_events=_BATCH_EVENTS,
                on_refused=lambda err: log_failure("capture_drain", level=self._level(err.code.value, failed)),
            )
            if ack is None or not (ack.committed_event_sequences or ack.acked_producer_gap_sequences):
                return  # nothing left, or capture is switched off for this repository
            self._stop.wait(_BATCH_PAUSE_S)


__all__ = ["CaptureDrainer", "harness_of_profile"]
