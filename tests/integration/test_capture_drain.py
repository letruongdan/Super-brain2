"""Events the hooks queued reach the store through the MCP server of the harness that queued them."""

from __future__ import annotations

import io
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.daemon_config import read_client_profile
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.composition import _capture_drainer, shim_entry
from superbrain.composition._capture_drainer import CaptureDrainer
from superbrain.composition.doctor_probes_sp2_store import probe_capture_queues_readonly
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import hook_producer_stream
from superbrain.core.kernel import AuthSnapshot, CredentialRecord, Principal, WorkspaceBinding
from superbrain.ports.capture import CaptureEventRecord
from superbrain.storage.outbox import OutboxSpool
from tests.support.inc2_cli import get_shared_t7_transport_template, write_client_profile_file, write_credential_file
from tests.support.inc2_transport import TransportHarness, open_test_loopback_transport
from tests.support.kernel_auth import generate_bearer_token

HARNESS = "claude-code"


class Client:
    """One connected harness: its profile, its queue and the brain it delivers to."""

    def __init__(self, h: TransportHarness) -> None:
        workspace = get_shared_t7_transport_template().ws_a
        assert workspace is not None
        self.h, self.workspace, self.os = h, workspace, os_adapters()
        self.folder = h.base_dir / "client"
        self.stream = hook_producer_stream(HARNESS, workspace.repo_id, workspace.checkout_id)
        self.profile_path = self.profile(f"{HARNESS}.app.profile.json")
        self.queued = 0

    def profile(self, name: str) -> Path:
        path, _digest = write_client_profile_file(
            self.folder / name, endpoint_path=self.h.data_root / "endpoint.json",
            expected_store_id=self.h.store_id, ca_file=self.h.tls.ca_cert_path,
            leaf_cert_sha256=self.h.ready.leaf_cert_sha256,
            credential_file=write_credential_file(self.folder / f"{name}.credential", self.h.cred.token),
            workspace={
                "alias": self.workspace.alias, "checkout_path": str(self.workspace.checkout_path),
                "expected_workspace_id": self.workspace.repo_id, "expected_checkout_id": self.workspace.checkout_id,
            },
        )
        return path

    def queue(self, tag: str = f"{HARNESS}-0123456789ab") -> OutboxSpool:
        return OutboxSpool(
            self.folder / "capture-outbox" / tag, permissions=self.os.permissions, file_lock=OUTBOX_FILE_LOCK
        )

    def hook(self, count: int = 1, queue: OutboxSpool | None = None, stream: str | None = None) -> None:
        for _ in range(count):
            self.queued += 1
            (queue or self.queue()).enqueue_event(CaptureEventRecord(
                event_id=f"ev-{self.queued}", producer_stream=stream or self.stream, sequence=self.queued,
                harness_id=HARNESS, kind="tool_post", recorded_at="2026-12-24T10:00:00Z", payload={"n": self.queued},
            ))

    def waiting(self) -> int:
        return probe_capture_queues_readonly(self.folder).pending_event_count

    def drainer(self, profile: Path | None = None) -> CaptureDrainer:
        path = profile or self.profile_path
        return CaptureDrainer(path, read_client_profile(path, self.os), self.os)

    def on_store(self, act: Callable[[Any], Any]) -> Any:
        session: Any = self.h.loop._session
        return self.h.loop.run_owner_action(lambda: act(session._rt)).result(timeout=10.0)

    def stored(self) -> list[int]:
        rows = self.on_store(lambda rt: rt.store._db.execute(
            "SELECT sequence FROM capture_events ORDER BY sequence").fetchall())
        return [int(row[0]) for row in rows]


@pytest.fixture
def client() -> Iterator[Client]:
    with open_test_loopback_transport(get_shared_t7_transport_template(), name="drain") as h:
        yield Client(h)


def _until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20.0
    while not done():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_an_open_harness_delivers_the_backlog_and_what_comes_later(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_capture_drainer, "_INTERVAL_S", 0.05)
    client.hook(70)  # more than one batch
    with client.drainer():
        _until(lambda: client.waiting() == 0)
        client.hook()
        _until(lambda: client.waiting() == 0)
    assert client.stored() == list(range(1, 72))


def test_an_event_queued_just_before_the_harness_closes_is_delivered(client: Client) -> None:
    client.hook()
    with client.drainer():
        _until(lambda: client.waiting() == 0)
        client.hook()  # the next look at the queue would be seconds away
    assert client.stored() == [1, 2]


def test_two_windows_of_one_harness_deliver_each_event_once(client: Client) -> None:
    client.hook(130)
    with client.drainer(), client.drainer():
        _until(lambda: client.waiting() == 0)
    assert client.stored() == list(range(1, 131))


def test_events_wait_while_the_brain_is_closed_and_one_line_says_so(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(_capture_drainer, "_INTERVAL_S", 0.01)
    endpoint, aside = client.h.data_root / "endpoint.json", client.h.data_root / "endpoint.aside"
    looks: list[int] = []
    deliver = CaptureDrainer._deliver

    def _counted(self: CaptureDrainer) -> None:
        deliver(self)
        looks.append(1)

    monkeypatch.setattr(CaptureDrainer, "_deliver", _counted)
    client.hook(3)
    os.replace(endpoint, aside)
    with caplog.at_level(logging.WARNING, "superbrain"), client.drainer():
        _until(lambda: len(looks) >= 5)
        assert client.waiting() == 3
        assert [r.getMessage() for r in caplog.records if "capture_drain" in r.getMessage()] == [
            "failure handled (phase=capture_drain)"
        ]
        os.replace(aside, endpoint)
        _until(lambda: client.waiting() == 0)
    assert client.stored() == [1, 2, 3]


def test_a_repository_with_capture_switched_off_gets_nothing(client: Client) -> None:
    client.hook(2)
    client.on_store(lambda rt: rt.policy.set_repo_policy(
        client.workspace.repo_id, automatic_capture_enabled=False))
    with client.drainer():
        pass
    assert (client.stored(), client.waiting()) == ([], 2)


def test_only_the_queue_of_this_harness_and_checkout_is_delivered(client: Client) -> None:
    client.hook(1, client.queue("codex-0123456789ab"))
    client.hook(1, stream=hook_producer_stream(HARNESS, client.workspace.repo_id, "another-checkout"))
    with client.drainer(), client.drainer(client.profile("hand-made.profile.json")):
        pass
    assert (client.stored(), client.waiting()) == ([], 2)


def test_a_queue_that_cannot_be_read_does_not_hold_back_the_others(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(_capture_drainer, "_INTERVAL_S", 0.05)
    client.hook(2)
    for tag in ("000000000000", "000000000001"):  # both are looked at before the good one
        (client.folder / "capture-outbox" / f"{HARNESS}-{tag}").write_bytes(b"not a queue")
    with caplog.at_level(logging.WARNING, "superbrain"), client.drainer():
        _until(lambda: client.stored() == [1, 2])
        client.hook()
        _until(lambda: client.stored() == [1, 2, 3])
    assert [r.getMessage() for r in caplog.records if "capture_drain" in r.getMessage()] == [
        "failure handled (phase=capture_drain)"
    ]


def test_a_brain_that_does_not_answer_holds_the_closing_harness_for_a_moment_only(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_capture_drainer, "_EXIT_WAIT_S", 0.2)
    stuck = threading.Event()
    monkeypatch.setattr(CaptureDrainer, "_drain", lambda self, queue: stuck.wait(30.0))
    client.hook()
    monkeypatch.chdir(client.workspace.checkout_path)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"")))
    started = time.monotonic()
    try:
        assert shim_entry.main(["--profile", str(client.profile_path)]) == 0
        assert time.monotonic() - started < 10.0
    finally:
        stuck.set()


def _snapshot() -> tuple[AuthSnapshot, str]:
    cred_id, token, digest, _raw = generate_bearer_token()
    who = Principal("p-1", "dan", HARNESS, "pc")
    return AuthSnapshot(
        "store-1", 1, credentials={cred_id: CredentialRecord(cred_id, who, digest)}, principals={"p-1": who},
        grants=frozenset({("p-1", "repo-1")}),
        checkouts={"chk-1": WorkspaceBinding("dan", "repo-1", "chk-1", "pc", "app", "/app"),
                   "chk-2": WorkspaceBinding("dan", "repo-2", "chk-2", "pc", "other", "/other")},
    ), token


def _authorize(snap: AuthSnapshot, token: str, harness: str = HARNESS, repo: str = "repo-1", chk: str = "chk-1",
               stream: str | None = None) -> Principal:
    return snap.authorize_capture_producer(
        token, producer_stream=stream or hook_producer_stream(harness, repo, chk), repo_id=repo, checkout_id=chk)


def test_a_harness_credential_delivers_its_own_hooks_and_nothing_else() -> None:
    snap, token = _snapshot()
    (cred_id, record), = snap.credentials.items()
    assert _authorize(snap, token).principal_id == "p-1"

    def _as(**changed: str) -> AuthSnapshot:
        who = replace(record.principal, **changed)
        return replace(snap, credentials={cred_id: replace(record, principal=who)}, principals={"p-1": who})

    refused: list[Callable[[], object]] = [
        lambda: _authorize(snap, token, harness="codex"),
        lambda: _authorize(snap, token, stream="hook-anything"),
        lambda: _authorize(snap, token, repo="repo-2", chk="chk-2"),  # no grant
        lambda: _authorize(snap, token, chk="chk-2"),  # a checkout of another repository
        lambda: _authorize(snap, token, chk="chk-9"),
        lambda: _authorize(_as(harness_id="cli"), token, harness="cli"),  # the owner's own commands have no hooks
        lambda: _authorize(_as(owner_id="eve"), token),
        lambda: _authorize(_as(machine_id="laptop"), token),
        lambda: _authorize(replace(snap, credentials={cred_id: replace(record, revoked=True)}), token),
    ]
    codes = []
    for attempt in refused:
        with pytest.raises(BrainError) as err:
            attempt()
        codes.append(err.value.code)
    assert codes == [ErrorCode.IDENTITY_MISMATCH] * 8 + [ErrorCode.UNAUTHENTICATED]
