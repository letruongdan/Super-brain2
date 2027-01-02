"""Events the hooks queued reach the store through the MCP server of the harness that queued them."""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness_config import hook_events
from superbrain.adapters.os import daemon_config, os_adapters
from superbrain.adapters.os.daemon_config import read_client_profile
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.cli_api.capture_client import CaptureClient
from superbrain.composition import _capture_drainer, hook_entry, shim_entry
from superbrain.composition._capture_drainer import CaptureDrainer
from superbrain.composition._doctor_sp2_merge import queue_problem
from superbrain.composition.doctor_probes_sp2_store import probe_capture_queues_readonly
from superbrain.composition.hook_entry import run_hook
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import HOOK_HARNESSES, hook_producer_stream
from superbrain.core.kernel import (
    CAPABILITY_CAPTURE_PRODUCER,
    AuthSnapshot,
    CredentialRecord,
    Principal,
    WorkspaceBinding,
)
from superbrain.ports.capture import CaptureEventRecord
from superbrain.storage._outbox_io import stream_dir_key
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


def test_a_repository_with_capture_switched_off_gets_nothing(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.hook(2)
    client.on_store(lambda rt: rt.policy.set_repo_policy(
        client.workspace.repo_id, automatic_capture_enabled=False))
    posts = _count_posts(monkeypatch)
    client.drainer()._deliver()
    assert (posts, client.stored(), client.waiting()) == ([2], [], 2)


def test_only_the_queue_of_this_harness_and_checkout_is_delivered(client: Client) -> None:
    others = [client.queue("codex-0123456789ab"), client.queue(f"{HARNESS}-ba9876543210")]
    client.hook(1, others[0])
    client.hook(1, others[1], stream=hook_producer_stream(HARNESS, client.workspace.repo_id, "another-checkout"))
    for queue in others:
        (queue.root / ".spool.lock").unlink()  # opening a queue makes this file: nobody opened them since
    client.drainer()._deliver()
    with client.drainer(client.profile("hand-made.profile.json")):
        pass
    assert (client.stored(), client.waiting()) == ([], 2)
    assert not any((queue.root / ".spool.lock").exists() for queue in others)


def test_a_queue_that_cannot_be_read_does_not_hold_back_the_others(
    client: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(_capture_drainer, "_INTERVAL_S", 0.05)
    client.hook(2)
    for tag in ("000000000000", "000000000001"):  # both are looked at before the good one
        streams = client.folder / "capture-outbox" / f"{HARNESS}-{tag}" / "streams"
        streams.mkdir(parents=True)
        (streams / stream_dir_key(client.stream)).write_bytes(b"not a queue")
    with caplog.at_level(logging.WARNING, "superbrain"), client.drainer():
        _until(lambda: client.stored() == [1, 2])
        client.hook()
        _until(lambda: client.stored() == [1, 2, 3])
    assert [r.getMessage() for r in caplog.records if "capture_drain" in r.getMessage()] == [
        "failure handled (phase=capture_drain)"
    ]


def _bad_hook(client: Client) -> None:
    """An event the wire refuses, as a hook of an older version could have queued it."""
    client.queued += 1
    client.queue().enqueue_event(CaptureEventRecord(
        event_id=f"ev-{client.queued}", producer_stream=client.stream, sequence=client.queued, harness_id=HARNESS,
        kind="tool_post", recorded_at="2026-12-24T10:00:00Z", payload={"text": "x" * 65_537}))


def test_an_event_the_brain_refuses_stays_alone(client: Client, caplog: pytest.LogCaptureFixture) -> None:
    for _ in range(2):
        client.hook(3)
        _bad_hook(client)
    client.hook(3)
    with caplog.at_level(logging.WARNING, "superbrain"), client.drainer():
        _until(lambda: client.waiting() == 2)
    assert client.stored() == [1, 2, 3, 5, 6, 7, 9, 10, 11]
    assert "failure handled (phase=capture_drain)" in [r.getMessage() for r in caplog.records]


def test_an_event_of_a_session_that_belongs_elsewhere_stays_alone(client: Client) -> None:
    session = "sha256:" + "5" * 64
    client.on_store(lambda rt: rt.policy.bind_or_verify_session_ref(
        session, principal_id="somebody-else", now=datetime.now(UTC)))
    client.hook()
    client.queued += 1
    client.queue().enqueue_event(CaptureEventRecord(
        event_id="ev-2", producer_stream=client.stream, sequence=2, harness_id=HARNESS, kind="tool_post",
        recorded_at="2026-12-24T10:00:00Z", payload={}, session_ref=session))
    client.hook()
    client.drainer()._deliver()
    assert (client.stored(), client.waiting()) == ([1, 3], 1)


def test_a_queue_that_starts_over_delivers_what_the_brain_does_not_have_and_reports_the_rest(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    client.hook(3)
    client.drainer()._deliver()
    shutil.rmtree(client.queue().root)  # the numbers start again at 1
    client.queued = 0
    for _ in range(5):
        client.queued += 1
        client.queue().enqueue_event(CaptureEventRecord(
            event_id=f"again-{client.queued}", producer_stream=client.stream, sequence=client.queued,
            harness_id=HARNESS, kind="tool_post", recorded_at="2026-12-24T11:00:00Z", payload={"again": client.queued}))
    with caplog.at_level(logging.WARNING, "superbrain"):
        client.drainer()._deliver()
    assert (client.stored(), client.waiting()) == ([1, 2, 3, 4, 5], 0)
    assert [r.getMessage() for r in caplog.records if "capture_drain" in r.getMessage()] == [
        "failure handled (phase=capture_drain)"
    ]


def _count_posts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    posts: list[int] = []
    post = CaptureClient.post_batch

    def _counted(self: CaptureClient, target: Any, command: Any, **more: Any) -> Any:
        posts.append(len(command.events))
        return post(self, target, command, **more)

    monkeypatch.setattr(CaptureClient, "post_batch", _counted)
    return posts


def test_a_brain_that_is_busy_is_not_asked_event_by_event(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[int] = []

    def _busy(self: CaptureClient, target: Any, command: Any, **more: Any) -> Any:
        asked.append(len(command.events))
        raise BrainError(ErrorCode.DAEMON_UNAVAILABLE, "daemon unavailable")

    monkeypatch.setattr(CaptureClient, "post_batch", _busy)
    client.hook(5)
    client.drainer()._deliver()
    assert (asked, client.waiting()) == ([5], 5)


def test_one_look_takes_the_whole_backlog(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    posts = _count_posts(monkeypatch)
    client.hook(130)
    client.drainer()._deliver()
    assert (posts, client.waiting()) == ([16] * 8 + [2], 0)


def test_a_harness_works_without_the_delivery(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    def _no_thread(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    client.hook()
    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", _no_thread)
        with client.drainer():
            pass
    assert client.waiting() == 1


def test_a_brain_that_does_not_answer_holds_the_closing_harness_for_a_moment_only(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_capture_drainer, "_EXIT_WAIT_S", 0.2)
    stuck = threading.Event()
    monkeypatch.setattr(CaptureDrainer, "_drain", lambda self, queue, failed: stuck.wait(30.0))
    client.hook()
    monkeypatch.chdir(client.workspace.checkout_path)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"")))
    started = time.monotonic()
    try:
        assert shim_entry.main(["--profile", str(client.profile_path)]) == 0
        assert time.monotonic() - started < 10.0
    finally:
        stuck.set()


def _close(client: Client, event: str = "SessionEnd", **more: str) -> tuple[float, bytes]:
    """What the harness runs when a session ends, with its MCP server gone already; returns seconds and output."""
    client.queue()
    command = [sys.executable, "-I", "-m", "superbrain.composition.hook_entry",
               "--outbox", str(client.queue().root), "--harness", HARNESS,
               "--checkout", str(client.workspace.checkout_path), "--profile", str(client.profile_path)]
    body = {"session_id": "raw-one", "cwd": str(client.workspace.checkout_path), "hook_event_name": event, **more}
    started = time.monotonic()
    done = subprocess.run(command, input=json.dumps(body).encode(), capture_output=True, timeout=60, check=True)
    return time.monotonic() - started, done.stdout + done.stderr


def _sessions(client: Client) -> list[str]:
    rows = client.on_store(lambda rt: rt.store._db.execute("SELECT state FROM sessions").fetchall())
    return [str(row[0]) for row in rows]


def test_the_end_of_a_session_reaches_the_brain_while_every_harness_is_closed(client: Client) -> None:
    """F198: a harness closes its MCP server before this hook is done, so the hook delivers what is queued."""
    _, said = _close(client, "PostToolUse", tool_name="Bash", tool_use_id="t1", tool_response="ok")
    assert (said, client.stored(), client.waiting()) == (b"", [], 1)
    _, said = _close(client, reason="other")
    assert (said, client.stored(), client.waiting(), _sessions(client)) == (b"", [1, 2], 0, ["ended"])


def test_the_end_of_a_session_waits_in_the_queue_while_the_brain_is_closed(client: Client) -> None:
    os.replace(client.h.data_root / "endpoint.json", client.h.data_root / "endpoint.aside")
    _, said = _close(client, reason="other")
    assert (said, client.waiting()) == (b"", 1)


def test_a_delivery_that_cannot_start_leaves_a_line_in_the_log_of_the_hooks(
    client: Client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def _refused(*_: object) -> None:
        raise BrainError(ErrorCode.INSECURE_PERMISSIONS, "others can read it")

    said: list[tuple[str, str]] = []
    monkeypatch.setattr(CaptureDrainer, "deliver_now", _refused)
    monkeypatch.setattr(hook_entry, "_write_static_log", lambda _, *, phase, code: said.append((phase, code)))
    hook_entry._deliver_queue(client.profile_path, tmp_path / "hook.log", time.monotonic_ns())
    assert said == [("hook_deliver", "insecure_permissions")]

    def _no_thread(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", _no_thread)
        hook_entry._deliver_queue(client.profile_path, tmp_path / "hook.log", time.monotonic_ns())
    assert said[1:] == [("hook_deliver", "io_error")]


@pytest.mark.parametrize("slow", ["the profile", "the brain"])
def test_the_last_hook_is_held_for_a_moment_only(
    client: Client, monkeypatch: pytest.MonkeyPatch, slow: str
) -> None:
    """Codex ends this hook after 3 seconds; every step of the delivery has to fit."""
    stuck = threading.Event()
    asked: list[int] = []

    def _stuck(*_: object) -> None:
        asked.append(1)
        stuck.wait(60.0)

    if slow == "the brain":
        monkeypatch.setattr(CaptureDrainer, "_drain", _stuck)
    else:
        deliver = hook_entry._deliver_queue

        def _then_slow(*args: Any) -> None:  # the hook itself read the profile before
            with monkeypatch.context() as patched:
                patched.setattr(daemon_config, "read_client_profile", _stuck)
                deliver(*args)

        monkeypatch.setattr(hook_entry, "_deliver_queue", _then_slow)
    monkeypatch.setattr(hook_entry, "_DELIVERY_CAP_NS", 30_000_000_000)
    body = {"session_id": "raw-one", "cwd": str(client.workspace.checkout_path), "hook_event_name": "SessionEnd"}

    def _hook(ran_s: float) -> float:
        started = time.monotonic()
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(body).encode())))
        assert hook_entry.main(
            ["--outbox", str(client.queue().root), "--harness", HARNESS, "--profile", str(client.profile_path),
             "--checkout", str(client.workspace.checkout_path)],
            start_ns=time.monotonic_ns() - int(ran_s * 1e9)) == 0
        return time.monotonic() - started

    monkeypatch.setattr(hook_entry, "HOOK_HARD_CAP_NS", 60_000_000_000)
    try:
        _hook(31.0)  # no time left
        assert asked == []
        assert 0.5 < _hook(28.0) < 10.0
        assert asked == [1]
    finally:
        stuck.set()
    assert client.waiting() == 2


def test_the_delivery_of_the_last_hook_ends_before_codex_ends_the_hook() -> None:
    assert hook_entry._DELIVERY_CAP_NS / 1e9 <= hook_events._HOOK_TIMEOUTS_S["codex", "SessionEnd"] - 0.5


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

    for harness in HOOK_HARNESSES:
        assert _authorize(_as(harness_id=harness), token, harness=harness).principal_id == "p-1"

    refused: list[Callable[[], object]] = [
        lambda: _authorize(snap, token, harness="codex"),
        lambda: _authorize(snap, token, stream="hook-anything"),
        lambda: _authorize(snap, token, repo="repo-2", chk="chk-2"),  # no grant
        lambda: _authorize(snap, token, chk="chk-2"),  # a checkout of another repository
        lambda: _authorize(snap, token, chk="chk-9"),
        lambda: _authorize(_as(harness_id="cli"), token, harness="cli"),  # the owner's own commands have no hooks
        lambda: _authorize(replace(snap, credentials={
            cred_id: replace(record, capabilities=frozenset({CAPABILITY_CAPTURE_PRODUCER}))}), token),
        lambda: _authorize(_as(owner_id="eve"), token),
        lambda: _authorize(_as(machine_id="laptop"), token),
        lambda: _authorize(replace(snap, credentials={cred_id: replace(record, revoked=True)}), token),
    ]
    codes = []
    for attempt in refused:
        with pytest.raises(BrainError) as err:
            attempt()
        codes.append(err.value.code)
    assert codes == [ErrorCode.IDENTITY_MISMATCH] * 9 + [ErrorCode.UNAUTHENTICATED]


def test_a_hook_queues_nothing_the_wire_refuses(tmp_path: Path) -> None:
    """Hiding a secret makes text longer, and the batch around an event takes levels of nesting."""
    deep: Any = "x"
    for _ in range(29):
        deep = {"d": deep}
    streams = tmp_path / "outbox"
    for number, tool_input in enumerate(({"command": "password=ab1 " * 5000}, {"deep": deep}, {"command": "ls"})):
        event = {
            "record_kind": "event", "event_id": f"ev-{number}", "producer_stream": "s", "sequence": number + 1,
            "harness_id": HARNESS, "kind": "tool_post", "recorded_at": "2026-12-24T10:00:00Z", "payload": tool_input,
        }
        assert run_hook(json.dumps(event).encode(), outbox_dir=streams, cap_ns=20_000_000_000) == 0
    spool = OutboxSpool(streams, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK)
    kept = [json.loads(entry.payload_json) for entry in spool.read_pending()]
    assert [k["event_id"] for k in kept if k["record_kind"] == "event"] == ["ev-2"]


def test_doctor_says_so_when_it_cannot_look_into_a_queue(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    client.hook()
    now = datetime.now(UTC)
    assert queue_problem(probe_capture_queues_readonly(client.folder), now) is None

    def _denied(path: object) -> None:
        raise PermissionError("access denied")

    with monkeypatch.context() as patched:
        patched.setattr(os, "scandir", _denied)
        unread = probe_capture_queues_readonly(client.folder)
    assert (unread.pending_event_count, queue_problem(unread, now)) == (0, "capture_queue_unreadable")
    (client.folder / "capture-outbox" / "codex-0123456789ab").write_bytes(b"not a folder")
    found = probe_capture_queues_readonly(client.folder)
    assert (found.pending_event_count, queue_problem(found, now)) == (1, "capture_queue_unreadable")
    if sys.platform != "win32":  # making a link needs a privilege there
        elsewhere = client.folder / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "capture-outbox").symlink_to(client.h.data_root)
        assert queue_problem(probe_capture_queues_readonly(elsewhere), now) == "capture_queue_unreadable"


def test_doctor_is_not_misled_by_a_delivery_that_is_under_way(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.hook(60)
    seen = []
    with client.drainer():
        while (found := probe_capture_queues_readonly(client.folder)).pending_event_count:
            seen.append(found.errors)
    assert set(seen) <= {()}
    scandir, staged = os.scandir, client.queue().root / "streams" / ".sbstage-1"
    staged.mkdir()

    def _renamed_meanwhile(path: Any) -> Any:
        if Path(path) == staged:
            staged.rmdir()
        return scandir(path)

    monkeypatch.setattr(os, "scandir", _renamed_meanwhile)
    assert probe_capture_queues_readonly(client.folder).errors == ()
    assert not staged.exists()
