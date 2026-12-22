"""The daemon owner thread never waits for the review profile: it reads and runs a host binary of any size."""

from __future__ import annotations

import datetime as dt
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

import superbrain.adapters.harness._profile_config_checks as profile_config_checks_mod
import superbrain.adapters.harness._receipt_verify as receipt_verify_mod
import superbrain.adapters.harness.host_version as host_version_mod
import superbrain.adapters.os.host_probe as host_probe_mod
from superbrain.adapters.harness.review_profile import derive_profile_config_digest
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.tls_material import create_store_tls
from superbrain.cli_api.loopback import LoopbackClient, LoopbackTarget
from superbrain.composition import daemon_entry
from superbrain.composition._daemon_review_profile import CheckedReviewProfile, ReviewProfileChecker
from superbrain.composition._daemon_session import DaemonTestHooks
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import DaemonConfig, Ready, Scope, ToolCommand
from superbrain.core.wire import SCHEMA_VERSION
from superbrain.ports.skill_review import ReviewHostReceipt
from superbrain.storage.backup import create_store_backup
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.inc2_transport import FakeMonotonicClock
from tests.support.kernel_auth import make_bootstrap_auth
from tests.support.sp4_remed_fixtures import (
    SpyReviewRunner,
    end_review_session,
    load_sample_openrouter_receipt,
    record_exposed_event,
    seed_review_workspace,
)
from tests.support.sp4_review_input_fixtures import BUILD_DIGEST, make_fingerprint, make_host_receipt

_NOW = dt.datetime(2026, 12, 8, 12, 0, tzinfo=dt.UTC)
_WAIT_S = 10.0
_ANSWER_LIMIT_S = 1.0


@dataclass
class _Daemon:
    ready: Ready
    call: Callable[..., dict[str, Any]]
    stop: threading.Event
    thread: threading.Thread
    task_id: str
    restore: Callable[[], None]
    clock: FakeClock
    exits: list[int] = field(default_factory=list)


@contextmanager
def _daemon(
    base: Path, rcpt: ReviewHostReceipt, *, before_serve: Callable[[Path], None] = lambda _root: None, **hooks: Any
) -> Iterator[_Daemon]:
    """A real daemon whose store holds one ended session that is waiting for an automatic review."""
    clock, mono = FakeClock(_NOW), FakeMonotonicClock()
    adapters = os_adapters(clock=clock, monotonic=mono)
    root, tls_dir = base / "brain", base / "tls"
    rt = open_kernel_job_runtime(root, adapters)
    try:
        cred, ws, sref, tid, seg = seed_review_workspace(rt, clock, base / "chk", rcpt.fingerprint.recipient_profile)
        ids: dict[str, Any] = {
            "repo_id": ws.repo_id, "checkout_id": ws.checkout_id, "session_ref": sref, "task_id": tid
        }
        record_exposed_event(
            rt, clock, **ids, principal_id=cred.principal.principal_id, segment_id=seg, stream="s", seq=1,
            payload={"command": "pytest", "exit_code": 0, "signal": "error_fixed"},
        )
        end_review_session(rt, clock, **ids)
        store_id = rt.store.store_id
        auth = make_bootstrap_auth(
            store_id=store_id, owner_id="dan", action="provision_tls", subject_id=store_id, trust_generation=1,
            expires_at=clock.now() + dt.timedelta(hours=4), destination=tls_dir,
        )
        tls = create_store_tls(store_id, tls_dir, auth, clock, adapters)
        backup = create_store_backup(rt.store, adapters, clock.now())
        before_serve(rt.root.root)
    finally:
        rt.close()

    box: list[Ready] = []
    loops: list[Any] = []
    ready_evt, stop = threading.Event(), threading.Event()
    exits: list[int] = []

    def on_ready(ready: Ready, loop: Any) -> None:
        box.append(ready)
        loops.append(loop)
        ready_evt.set()

    thread = threading.Thread(
        target=lambda: exits.append(
            daemon_entry.serve(
                DaemonConfig(1, root, store_id, tls.cert_path, tls.key_path), os_=adapters, clock=clock,
                monotonic_clock=mono, stop_event=stop, shutdown_grace_s=2.0, on_ready=on_ready,
                hooks=DaemonTestHooks(**hooks),
            )
        ),
        daemon=True,
    )
    thread.start()
    try:
        assert ready_evt.wait(_WAIT_S), f"daemon did not become ready: exits={exits}"
        client = LoopbackClient(monotonic_ns=mono.monotonic_ns)

        def restore() -> None:
            """The daemon's own store restore on its owner thread, from the approved step onwards."""

            def on_owner() -> None:
                session = loops[0]._session
                handler = session._operator.service()._restore_handler
                session.begin_restore_doctor_fence()
                handler._execute_store_restore(session.rt, backup, clock.now())
                box[0] = session.ready

            loops[0].run_owner_action(on_owner).result(timeout=_WAIT_S)

        def call(tool: str, **arguments: Any) -> dict[str, Any]:
            target = LoopbackTarget(
                endpoint=box[0].endpoint, expected_store_id=store_id,
                ca_pem=tls.ca_cert_path.read_text(encoding="utf-8"), leaf_cert_sha256=box[0].leaf_cert_sha256,
            )
            scope = Scope(ws.repo_id, ws.checkout_id) if arguments else None
            if arguments:
                arguments["workspace_id"] = ws.repo_id
            if tool == "prepare_task":
                arguments["checkout_id"] = ws.checkout_id
            command = ToolCommand(
                tool, {"schema_version": SCHEMA_VERSION, **arguments}, token=cred.token, selected_scope=scope
            )
            return dict(client.call(target, command))

        yield _Daemon(box[0], call, stop, thread, tid, restore, clock, exits)
    finally:
        stop.set()
        thread.join(_WAIT_S)
    assert exits == [0]


class _SlowProfile:
    """A profile resolver that blocks from the moment the daemon has published its endpoint."""

    def __init__(self, rcpt: ReviewHostReceipt) -> None:
        self._rcpt = rcpt
        self.is_serving = False
        self.entered, self.release = threading.Event(), threading.Event()

    def serving(self, _endpoint: object) -> None:
        self.is_serving = True

    def __call__(self, _rt: object) -> Any:
        if self.is_serving:
            self.entered.set()
            self.release.wait(_WAIT_S)
        return self._rcpt, self._rcpt.fingerprint


def test_requests_are_answered_while_the_review_profile_is_still_being_checked(trusted_tmp: Path) -> None:
    rcpt = load_sample_openrouter_receipt(_NOW)
    profile, runner = _SlowProfile(rcpt), SpyReviewRunner()
    try:
        with _daemon(
            trusted_tmp, rcpt, review_profile_resolver=profile, review_runner=runner,
            before_endpoint_publish=profile.serving,
        ) as daemon:
            assert profile.entered.wait(_WAIT_S), "the waiting session never asked for a review profile"
            started = time.monotonic()
            health = daemon.call("get_health")
            prepared = daemon.call(
                "prepare_task", mode="work", description="next task", idempotency_key="slow-profile-prepare-0001"
            )
            elapsed = time.monotonic() - started
            assert health["ok"] is True and prepared["ok"] is True, (health, prepared)
            assert elapsed < _ANSWER_LIMIT_S, f"requests waited {elapsed:.2f}s for the review profile"
            assert runner.calls == 0, "nothing may be reviewed before the profile is verified"
            profile.release.set()
            assert runner.started_evt.wait(_WAIT_S), "the review never ran after its profile was verified"
    finally:
        profile.release.set()


def test_requested_review_gets_its_own_check_without_delaying_other_requests(trusted_tmp: Path) -> None:
    """The first check refuses, so only the queued job itself can ask for the next one."""
    rcpt = load_sample_openrouter_receipt(_NOW)
    profile, runner = _SlowProfile(rcpt), SpyReviewRunner()
    refused = threading.Event()

    def resolver(rt: object) -> Any:
        if profile.is_serving and not refused.is_set():
            refused.set()
            return None
        return profile(rt)

    try:
        with _daemon(
            trusted_tmp, rcpt, review_profile_resolver=resolver, review_runner=runner,
            before_endpoint_publish=profile.serving,
        ) as daemon:
            assert refused.wait(_WAIT_S)
            time.sleep(0.2)  # let the owner use the refusal before the job exists
            job = daemon.call(
                "request_improvement", task_id=daemon.task_id, job_kind="skill_review",
                idempotency_key="requested-review-0001",
            )
            assert job["ok"] is True, job
            assert profile.entered.wait(_WAIT_S), "the queued job never asked for a review profile"
            started = time.monotonic()
            prepared = daemon.call("prepare_task", mode="work", description="n", idempotency_key="requested-prep-0001")
            assert prepared["ok"] is True and time.monotonic() - started < _ANSWER_LIMIT_S, prepared
            assert runner.calls == 0
            profile.release.set()
            assert runner.started_evt.wait(_WAIT_S), "the requested review never ran"
    finally:
        profile.release.set()


def test_stop_does_not_wait_for_a_profile_that_is_still_being_checked(trusted_tmp: Path) -> None:
    rcpt = load_sample_openrouter_receipt(_NOW)
    profile, runner = _SlowProfile(rcpt), SpyReviewRunner()
    try:
        with _daemon(
            trusted_tmp, rcpt, review_profile_resolver=profile, review_runner=runner,
            before_endpoint_publish=profile.serving,
        ) as daemon:
            assert profile.entered.wait(_WAIT_S)
            daemon.stop.set()
            daemon.thread.join(_WAIT_S / 2)
            assert daemon.exits == [0], "the stop was held up or ended uncleanly"
        profile.release.set()
        time.sleep(0.1)
        assert runner.calls == 0, "a profile that arrives after the stop must not start a review"
    finally:
        profile.release.set()


def test_serving_owner_thread_never_reads_the_host_binary(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The default wiring: a real receipt file and a real binary, with every read of that binary recorded."""
    exe = trusted_tmp / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"host-binary")
    argv = (str(exe), "--restricted", "--tools", "", "-p")
    rcpt = make_host_receipt(
        fingerprint=make_fingerprint(
            command_argv=argv,
            profile_config_digest=derive_profile_config_digest(
                harness_id="claude-code", command_argv=argv, executable_path=exe,
                executable_sha256=digest_bytes(b"host-binary"),
            ),
        ),
        observed_at=(_NOW - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    monkeypatch.delenv("SUPERBRAIN_REVIEW_RECEIPT_PATH", raising=False)
    monkeypatch.delenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", raising=False)
    monkeypatch.setattr(host_probe_mod, "find_host_executable", lambda _name: exe)

    serving = threading.Event()
    readers: list[str] = []
    probed = threading.Event()
    real_read = profile_config_checks_mod.resolve_pinned_file_and_bytes

    def recorded_read(path: Path, **kwargs: Any) -> Any:
        if serving.is_set() and Path(path).name == exe.name:
            readers.append(threading.current_thread().name)
        return real_read(path, **kwargs)

    def recorded_probe(_harness_id: str, *, timeout_s: float = 2.0) -> str:
        del timeout_s
        readers.append(threading.current_thread().name)
        probed.set()
        return str(rcpt.fingerprint.host_version)

    monkeypatch.setattr(receipt_verify_mod, "resolve_pinned_file_and_bytes", recorded_read)
    monkeypatch.setattr(host_version_mod, "probe_installed_host_version", recorded_probe)

    def write_receipt(root: Path) -> None:
        (root / "review_host_receipt.json").write_bytes(canonical_json(rcpt.to_dict()))
        (root / "review_accepted_build_digests.json").write_bytes(canonical_json([BUILD_DIGEST]))

    runner = SpyReviewRunner()
    with _daemon(
        trusted_tmp, rcpt, before_serve=write_receipt, review_runner=runner,
        host_version_resolver=lambda _harness: rcpt.fingerprint.host_version,
        before_endpoint_publish=lambda _endpoint: serving.set(),
    ) as daemon:
        prepared = daemon.call("prepare_task", mode="work", description="first", idempotency_key="binary-reads-0001")
        assert prepared["ok"] is True, prepared
        assert runner.started_evt.wait(_WAIT_S), "the default profile was not accepted, so nothing was measured"
        daemon.restore()
        prepared = daemon.call("prepare_task", mode="work", description="next", idempotency_key="binary-reads-0002")
        assert prepared["ok"] is True, prepared
    assert probed.is_set() and readers
    assert set(readers) == {"superbrain-review-profile"}


def test_a_restore_drops_the_check_that_was_running_and_asks_for_a_new_one(trusted_tmp: Path) -> None:
    rcpt = load_sample_openrouter_receipt(_NOW)
    runner = SpyReviewRunner()
    serving = threading.Event()
    entered, release = (threading.Event(), threading.Event()), (threading.Event(), threading.Event())
    checks: list[int] = []

    def resolver(_rt: object) -> Any:
        if serving.is_set():
            turn = min(len(checks), 1)
            checks.append(turn)
            entered[turn].set()
            release[turn].wait(_WAIT_S)
        return rcpt, rcpt.fingerprint

    try:
        with _daemon(
            trusted_tmp, rcpt, review_profile_resolver=resolver, review_runner=runner,
            before_endpoint_publish=lambda _endpoint: serving.set(),
        ) as daemon:
            assert entered[0].wait(_WAIT_S)
            daemon.restore()
            release[0].set()
            deadline = time.monotonic() + _WAIT_S
            while not entered[1].is_set() and time.monotonic() < deadline:
                daemon.clock.advance(dt.timedelta(seconds=1))
                daemon.call("get_health")
                time.sleep(0.02)
            assert entered[1].is_set(), "the restored daemon never asked for a new check"
            assert runner.calls == 0, "a profile checked before the restore started a review"
            release[1].set()
            assert runner.started_evt.wait(_WAIT_S), "the review never ran after the restore"
    finally:
        for event in release:
            event.set()


@pytest.mark.parametrize("error", [BrainError(ErrorCode.IO_ERROR, "secret-path"), OSError("secret-path")])
def test_a_failing_startup_check_leaves_the_daemon_serving(
    trusted_tmp: Path, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    def resolver(_rt: object) -> Any:
        raise error

    runner = SpyReviewRunner()
    with _daemon(
        trusted_tmp, load_sample_openrouter_receipt(_NOW), review_profile_resolver=resolver, review_runner=runner
    ) as daemon:
        prepared = daemon.call("prepare_task", mode="work", description="n", idempotency_key="startup-error-0001")
        assert prepared["ok"] is True, prepared
    assert runner.calls == 0
    assert "startup review profile check failed" in caplog.text and "secret-path" not in caplog.text


class _Checks:
    """A checker with a hand-driven clock, whose checks each last ``cost`` seconds."""

    def __init__(self) -> None:
        self.now, self.cost, self.started = 0.0, 0.0, 0
        self.result = CheckedReviewProfile(None, SpyReviewRunner())
        self.checker = ReviewProfileChecker(monotonic=lambda: self.now)

    def check(self) -> CheckedReviewProfile:
        self.started += 1
        self.now += self.cost
        return self.result

    def request(self, check: Callable[[], CheckedReviewProfile] | None = None) -> None:
        self.checker.request(self.check if check is None else check)
        for thread in threading.enumerate():
            if thread.name == "superbrain-review-profile":
                thread.join(_WAIT_S)


def test_a_finished_check_is_used_once_and_an_expensive_one_is_not_repeated_at_once() -> None:
    checks = _Checks()
    checks.cost = 6.0
    checks.request()
    checks.request()
    assert checks.started == 1, "a waiting result must be used before another check runs"
    assert checks.checker.take() is checks.result
    assert checks.checker.take() is None
    checks.now += 59.0
    checks.request()
    assert checks.started == 1, "a task that stays refused must not keep the disk and a core busy"
    checks.now += 1.0
    checks.request()
    assert checks.started == 2


def test_a_check_that_seems_to_last_hours_does_not_switch_reviews_off() -> None:
    """A laptop that sleeps during a check makes the check look as long as the sleep."""
    checks = _Checks()
    checks.cost = 8 * 3600.0
    checks.request()
    assert checks.checker.take() is checks.result
    checks.now += 299.0
    checks.request()
    assert checks.started == 1
    checks.now += 1.0
    checks.request()
    assert checks.started == 2


@pytest.mark.parametrize("when", ["while_running", "while_waiting"])
def test_a_check_from_before_a_restore_or_stop_is_never_used(when: str) -> None:
    checks = _Checks()
    checks.cost = 6.0

    def check() -> CheckedReviewProfile:
        checks.now += checks.cost
        if when == "while_running":
            checks.checker.discard()
        return checks.result

    checks.request(check)
    if when == "while_waiting":
        checks.checker.discard()
    assert checks.checker.take() is None
    checks.request()
    assert checks.checker.take() is checks.result, "later work still gets its own check"


@pytest.mark.parametrize("failure", ["check_raises", "thread_cannot_start"])
def test_a_failed_check_gives_no_profile_and_does_not_block_the_next(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    checks = _Checks()

    def raises() -> CheckedReviewProfile:
        raise OSError("disk error")

    def no_thread(_self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    if failure == "check_raises":
        checks.request(raises)
    else:
        with monkeypatch.context() as patch:
            patch.setattr(threading.Thread, "start", no_thread)
            checks.request()
    assert checks.checker.take() is None
    checks.request()
    assert checks.checker.take() is checks.result
