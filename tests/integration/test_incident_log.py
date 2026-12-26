"""``logs/brain.log`` names the place of a failure nobody foresaw, and never repeats what the code was handling."""

from __future__ import annotations

import ast
import contextlib
import datetime as dt
import json
import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.physical_fs import atomic_append_no_follow
from superbrain.application import deadlines
from superbrain.application._log_rotate import rotate_logs
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.composition import _incident_log, _stderr_incidents, owner_entry
from superbrain.composition._incident_log import IncidentLog
from superbrain.composition._line_drain import LineDrain
from superbrain.composition.daemon_entry import serve
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.incidents import (
    code_location,
    current_scope,
    describe_failure,
    incident_scope,
    log_failure,
    logged_suppress,
    safe_reference,
)
from superbrain.core.kernel import TOTAL_REQUEST_BUDGET_NS, JobErrorCode, JobLease, JobSpec, Scope, ToolCommand
from superbrain.core.wire import make_error_envelope
from superbrain.ports.doctor import DoctorScanLimits, PrivacyRescanSummary
from superbrain.storage._doctor_probes import run_privacy_rescan
from superbrain.storage.layout import DataRoot
from superbrain.workers.executor import JobExecutor, WorkItem
from tests.integration.test_kernel_daemon import (  # noqa: F401 - the template is a module fixture
    _daemon_template,
    _DaemonTemplate,
    _DaemonTestDomain,
    _episode_args,
    _instantiate_case,
)

SECRET = "sb_live_canary_C:/Users/someone/secret.txt"
WAIT_S = 10.0


def _lines(logs: Path) -> list[dict[str, Any]]:
    path = logs / "brain.log"
    return [json.loads(raw) for raw in path.read_text(encoding="ascii").splitlines()] if path.exists() else []


def _until(logs: Path, message: str) -> dict[str, Any]:
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        for line in _lines(logs):
            if message in line["message"]:
                return line
        time.sleep(0.01)
    raise AssertionError(f"no record with {message!r}: {_lines(logs)}")


@pytest.fixture
def logs_dir(trusted_tmp: Path) -> Path:
    path = trusted_tmp / "logs"
    path.mkdir(mode=0o700)
    os_adapters().permissions.secure_directory(path)
    return path


@contextlib.contextmanager
def _bound(logs: Path, *, holds_lease: Callable[[], bool] = lambda: True, **options: Any) -> Iterator[IncidentLog]:
    with IncidentLog(os_adapters(), **options) as sink:
        sink.bind(logs, writer_epoch=7, holds_lease=holds_lease)
        yield sink


def _handler_with_a_new_bug() -> None:
    try:
        raise KeyError(SECRET)
    except KeyError as err:
        raise RuntimeError(f"while reading {SECRET}") from err


def test_an_unforeseen_tool_failure_is_traceable_without_its_text(
    trusted_tmp: Path, _daemon_template: _DaemonTemplate,  # noqa: F811
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, _, cfg = _instantiate_case(trusted_tmp, "incident", _daemon_template)
    ws = _daemon_template.ws_a
    domain = _DaemonTestDomain(ws_a=ws)
    stop, results, codes = threading.Event(), [], []

    def _on_ready(_ready: object, loop: Any) -> None:
        def _call(key: str, correlation: str | None, **extra: Any) -> Mapping[str, Any]:
            command = ToolCommand(
                "submit_episode", {**_episode_args(ws, key), **extra}, token=_daemon_template.cred_a.token,
                selected_scope=Scope(ws.repo_id, ws.checkout_id), correlation_id=correlation,
            )
            deadline = os_adapters().monotonic.monotonic_ns() + TOTAL_REQUEST_BUDGET_NS
            reply: Mapping[str, Any] = loop.submit(command, deadline).result(timeout=WAIT_S)
            return reply

        try:
            results.append(_call("idem-incident-works-0001", None))
            domain.on_apply_hook = lambda _key, _id: _handler_with_a_new_bug()
            results.append(_call("idem-incident-breaks-0001", SECRET))
            results.append(_call("idem-incident-refused-0001", None, unexpected_field=SECRET))
        finally:
            stop.set()

    clock_now = _daemon_template.base_time + dt.timedelta(minutes=5)

    class _Clock:
        def now(self) -> dt.datetime:
            return clock_now

    leases: list[Callable[[], bool]] = []
    bind = IncidentLog.bind

    def _bind(self: IncidentLog, logs: Path, *, writer_epoch: int, holds_lease: Callable[[], bool]) -> None:
        assert holds_lease(), "the daemon is running"
        leases.append(holds_lease)
        bind(self, logs, writer_epoch=writer_epoch, holds_lease=holds_lease)

    monkeypatch.setattr(IncidentLog, "bind", _bind)
    codes.append(serve(
        cfg, os_=os_adapters(clock=_Clock()), clock=_Clock(), domain=domain, stop_event=stop, on_ready=_on_ready,
    ))
    assert codes == [0]
    assert [lease() for lease in leases] == [False], "a stopped daemon must not move files"
    assert [r["ok"] for r in results] == [True, False, False]
    assert results[1]["error"] == {"code": "integrity_failure", "message": "integrity failure"}

    lines = _lines(root / "logs")
    assert any(x["message"].startswith("daemon ready") for x in lines) and lines[-1]["message"] == "daemon stopped"
    faults = [x for x in lines if x["level"] == "ERROR"]
    assert len(faults) == 1, faults
    fault = faults[0]
    assert fault["failure"]["error"] == "RuntimeError"
    assert "_handler_with_a_new_bug" in fault["failure"]["frames"][-1]
    assert fault["failure"]["causes"][0]["error"] == "KeyError"
    assert (fault["tool"], fault["correlation"]) == ("submit_episode", safe_reference(SECRET))
    settled = [x for x in lines if x.get("request") == fault["request"] and "settled" in x["message"]]
    assert len(settled) == 1
    refused = [x for x in lines if "(code=invalid_input)" in x["message"]]
    assert refused and refused[0]["failure"]["frames"][-1].startswith("superbrain.")
    raw = (root / "logs" / "brain.log").read_text(encoding="ascii") + capfd.readouterr().err
    assert "RuntimeError at " in raw, "the console copy also names the place"
    assert SECRET not in raw and "sb_live" not in raw and "while reading" not in raw


def test_a_daemon_refused_its_data_root_writes_nothing_there(
    trusted_tmp: Path, _daemon_template: _DaemonTemplate,  # noqa: F811
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, config_path, cfg = _instantiate_case(trusted_tmp, "refused", _daemon_template)
    raw = config_path.read_text(encoding="utf-8").replace(cfg.expected_store_id, new_id())
    config_path.write_text(raw, encoding="utf-8")
    assert owner_entry.main(["serve", "--config", str(config_path)]) == 1
    assert not (root / "logs" / "brain.log").exists()
    assert capfd.readouterr().err.splitlines() == ["identity_mismatch"], "scripts still read one code"
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    assert owner_entry.main(["serve", "--config", str(config_path)]) == 1
    code, detail = capfd.readouterr().err.splitlines()
    assert code == "identity_mismatch" and detail.startswith("detail: identity_mismatch at superbrain.")


def test_failures_outside_any_handler_are_recorded(logs_dir: Path) -> None:
    before = threading.excepthook
    chained: list[object] = []
    threading.excepthook = chained.append
    try:
        with _bound(logs_dir):
            thread = threading.Thread(target=_handler_with_a_new_bug)
            thread.start()
            thread.join()
        assert threading.excepthook == chained.append
    finally:
        threading.excepthook = before
    line = _until(logs_dir, "uncaught exception in a thread")
    assert "_handler_with_a_new_bug" in line["failure"]["frames"][-1] and len(chained) == 1


def test_a_job_handler_bug_names_the_job_and_the_place(logs_dir: Path) -> None:
    def _handler(_spec: JobSpec, _ctx: object) -> tuple[()]:
        _handler_with_a_new_bug()
        return ()

    lease = JobLease(job_id=new_id(), attempt=1, writer_epoch=1, lease_id=new_id())
    spec = JobSpec(kind="fixture.bug", payload=b"{}", owner_id="dan")
    executor = JobExecutor({"fixture.bug": _handler}, monotonic_ns=time.monotonic_ns)
    with _bound(logs_dir):
        executor.start()
        executor.submit(WorkItem(lease, spec, (), time.monotonic_ns() + 10**10))
        command = executor.next_command(WAIT_S)
        executor.close()
    assert getattr(command, "code", None) is JobErrorCode.HANDLER_FAILED
    line = _until(logs_dir, "phase=job_handler")
    assert (line["job"], line["job_kind"]) == (lease.job_id, "fixture.bug")
    assert "_handler_with_a_new_bug" in line["failure"]["frames"][-1]


def test_a_full_or_failing_disk_is_reported_and_never_reaches_the_caller(
    logs_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, broken = atomic_append_no_follow, threading.Event()
    failed = threading.Event()

    def _append(path: Path, data: bytes, **kw: Any) -> None:
        if broken.is_set():
            failed.set()
            raise OSError(28, "no space")
        real(path, data, **kw)

    monkeypatch.setattr(_incident_log, "atomic_append_no_follow", _append)
    with _bound(logs_dir):
        _until(logs_dir, "daemon ready")
        broken.set()
        with logged_suppress("first"):
            _handler_with_a_new_bug()
        assert failed.wait(WAIT_S)
        time.sleep(0.05)
        broken.clear()
        with logged_suppress("second"):
            _handler_with_a_new_bug()
    lost = _until(logs_dir, "log records lost")
    assert lost["count"] == 1
    assert "phase=second" in _until(logs_dir, "phase=second")["message"]


def test_a_flood_is_counted_instead_of_blocking(logs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_incident_log, "_QUEUE_RECORDS", 4)
    with IncidentLog(os_adapters()) as sink:
        for _ in range(20):
            sink._file.offer(b'{"message":"x"}\n')
        sink.bind(logs_dir, writer_epoch=1, holds_lease=lambda: True)
        assert _until(logs_dir, "log records lost")["count"] == 17  # 16 above, and the full queue's "daemon ready"


def test_the_log_rotates_itself_expires_old_files_and_yields_to_doctor(logs_dir: Path) -> None:
    old, recent, foreign = logs_dir / "brain.log.3", logs_dir / "brain.log.2", logs_dir / "notes.txt"
    for path in (old, recent, foreign):
        path.write_text("{}\n", encoding="ascii")
        os_adapters().permissions.secure_file(path)
    month_ago = time.time() - _incident_log.ROTATED_LOG_KEEP_S - 60
    os.utime(old, (month_ago, month_ago))
    os.utime(foreign, (month_ago, month_ago))
    with _bound(logs_dir, max_bytes=2000):
        _until(logs_dir, "daemon ready")
        assert not old.exists() and recent.exists() and foreign.exists()
        for _ in range(12):
            with logged_suppress("filler"):
                _handler_with_a_new_bug()
        deadline = time.monotonic() + WAIT_S
        # one look decides: the next rotation takes the file away for a moment
        while not (rotated_once := (logs_dir / "brain.log.1").exists()) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert rotated_once
    with _bound(logs_dir) as sink:  # a file far from its own limit, so that only doctor rotates it
        with logged_suppress("before_doctor"):
            _handler_with_a_new_bug()
        _until(logs_dir, "phase=before_doctor")
        rotated, _ = rotate_logs(logs_dir, os_adapters(), force=True, quiesce_hook=sink.quiesce)
        assert rotated
        with logged_suppress("after_doctor"):
            _handler_with_a_new_bug()
        _until(logs_dir, "phase=after_doctor")
    kept = [p for p in logs_dir.iterdir() if p.name.startswith("brain.log")]
    assert sum(p.read_text(encoding="ascii").count("phase=filler") for p in kept) == 12, "rotation lost records"


def test_the_description_covers_hidden_nested_and_circular_causes() -> None:
    def _hidden() -> None:
        try:
            _handler_with_a_new_bug()
        except RuntimeError:
            raise BrainError(ErrorCode.INVALID_INPUT, SECRET) from None

    with pytest.raises(BrainError) as hidden:
        _hidden()
    details = describe_failure(hidden.value)
    assert details["error"] == "invalid_input"
    assert [c["error"] for c in details["causes"]] == ["RuntimeError", "KeyError"]  # type: ignore[union-attr, index, call-overload]
    first, second = ValueError(SECRET), ValueError(SECRET)
    first.__cause__, second.__cause__ = second, first
    assert len(describe_failure(first)["causes"]) == 1  # type: ignore[arg-type]
    group = ExceptionGroup(SECRET, [OSError(13, SECRET, SECRET)])
    assert "errno=13" in json.dumps(describe_failure(group))

    def _deep(n: int) -> None:
        _deep(n - 1) if n else _handler_with_a_new_bug()

    with pytest.raises(RuntimeError) as deep:
        _deep(200)
    frames = describe_failure(deep.value)["frames"]
    assert isinstance(frames, list) and len(frames) == 24 and "_handler_with_a_new_bug" in str(frames[-1])
    assert SECRET not in json.dumps([details, describe_failure(first), describe_failure(group)])


def test_references_and_scopes_never_repeat_caller_text() -> None:
    known = "01a2a271-de5b-7273-a725-f817506c368d"
    assert safe_reference(known) == known
    assert safe_reference(SECRET).startswith("sha256:") and SECRET not in safe_reference(SECRET)
    assert code_location() == []  # tests are outside the package
    with incident_scope(tool="get_health"), incident_scope(request="r1", correlation=None):
        assert current_scope() == {"tool": "get_health", "request": "r1"}
    assert current_scope() == {}


def _static_messages() -> set[str]:
    """Every constant message and phase the package logs."""
    found: set[str] = set()
    for path in (Path(__file__).resolve().parents[2] / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in {"log_failure", "logged_suppress", "info", "warning", "error"}:
                    found.update(a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return found


def test_the_privacy_rescan_finds_nothing_in_our_own_log(logs_dir: Path) -> None:
    long_name = "superbrain.storage._policy_authority_api"
    code = compile("def _snapshot_every_policy_authority_row():\n    raise ValueError\n", "x", "exec")
    module: dict[str, Any] = {"__name__": long_name}
    exec(code, module)
    messages = _static_messages()
    assert "job_handler" in messages and len(messages) > 60
    names = {"request": new_id(), "job": new_id(), "job_kind": "continuity.refresh", "tool": "submit_episode"}
    with _bound(logs_dir), incident_scope(**names, correlation=safe_reference(SECRET)):
        for code_value in ErrorCode:
            try:
                raise BrainError(code_value, SECRET)
            except BrainError as err:
                make_error_envelope(err)
        for phase in sorted(messages):
            log_failure(phase, level=logging.INFO)
        with logged_suppress("rescan"):
            module["_snapshot_every_policy_authority_row"]()

    def _findings() -> tuple[object, ...]:
        root = DataRoot.at(logs_dir.parent)
        return run_privacy_rescan(root, [], DoctorScanLimits(), KernelPrivacyScanner()).findings

    path = logs_dir / "brain.log"
    assert f"{long_name} line 2 in _snapshot_every_policy_authority_row" in path.read_text(encoding="ascii")
    assert _findings() == ()
    with path.open("ab") as fh:
        fh.write(b'{"logger": "superbrain.x", "message": "password=hunter2-canary-value"}\n')
    assert len(_findings()) >= 1, "a secret that does reach the log is still found"


def _rescan(logs: Path) -> PrivacyRescanSummary:
    return run_privacy_rescan(DataRoot.at(logs.parent), [], DoctorScanLimits(), KernelPrivacyScanner())


def test_a_busy_log_is_read_whole_and_hides_no_secret(logs_dir: Path) -> None:
    line = {
        "time": "2026-12-23T10:53:13.497Z", "level": "ERROR", "message": "error reply built (code=integrity_failure)",
        "logger": "superbrain.core.incidents", "pid": 2, "thread": "superbrain-loopback-conn-7", "tool": "get_job",
        "request": new_id(), "failure": {"error": "KeyError", "frames": ["superbrain.x line 1 in f"], "causes": []},
        "logged_from": ["superbrain.core.wire line 407 in make_error_envelope"],
    }
    own = json.dumps(line).encode("ascii") + b"\n"
    path = logs_dir / "brain.log"
    path.write_bytes(own * (3 * 1024 * 1024 // len(own)))
    clean = _rescan(logs_dir)
    assert clean.findings == () and not clean.truncated, "a busy week must not leave doctor at WARN"
    secret = "password=hunter2-canary-value"
    hidden = [
        secret.encode(), json.dumps({**line, "message": secret}).encode(),
        json.dumps({**line, "extra": secret}).encode(),
        json.dumps({**line, "thread": secret}).encode(), json.dumps({**line, "tool": secret}).encode(),
        json.dumps({**line, "failure": {"error": secret, "frames": [], "causes": []}}).encode(),
        json.dumps({**line, "logged_from": [secret]}).encode(),
        b'{"message": "' + secret.encode() + b'", "message": "x"}',
        b"x" * 100 + b"\n" + secret.encode() + b" " * 70_000,
    ]
    for entry in hidden:
        path.write_bytes(own * 3000 + entry + b"\n" + own)
        assert _rescan(logs_dir).findings, entry[:200]
    path.write_bytes(b"plain words\n" * 10_000)
    assert _rescan(logs_dir).truncated, "foreign text past the cap is still announced"


def _fill(count: int) -> None:
    for _ in range(count):
        with logged_suppress("filler"):
            _handler_with_a_new_bug()


def _log_names(logs: Path) -> set[str]:
    return {p.name for p in logs.iterdir() if p.name.startswith("brain.log")}


def test_the_number_of_rotated_files_is_bounded(logs_dir: Path) -> None:
    for index in (20, 21, 300):
        (logs_dir / f"brain.log.{index}").write_text("{}\n", encoding="ascii")
    with _bound(logs_dir):
        _until(logs_dir, "daemon ready")
    assert _log_names(logs_dir) == {"brain.log", "brain.log.20"}


def test_an_active_file_is_moved_aside_before_its_lines_are_too_old(logs_dir: Path) -> None:
    path = logs_dir / "brain.log"
    old = _incident_log.ACTIVE_LOG_AGE_S
    for age, moved in ((old - 3600, False), (old + 60, True), (-60, False), (-400 * 24 * 3600, True)):
        for name in _log_names(logs_dir):
            (logs_dir / name).unlink()
        stamp = dt.datetime.fromtimestamp(time.time() - age, dt.UTC).isoformat(timespec="milliseconds")[:23] + "Z"
        path.write_text(json.dumps({"time": stamp, "message": "old"}) + "\n", encoding="ascii")
        os_adapters().permissions.secure_file(path)
        with _bound(logs_dir):
            _until(logs_dir, "daemon ready")
        assert ("brain.log.1" in _log_names(logs_dir)) is moved
    assert _incident_log.ACTIVE_LOG_AGE_S + _incident_log.ROTATED_LOG_KEEP_S == 30 * 24 * 3600, "spec 5.6"


def test_files_are_moved_or_deleted_only_under_the_lease(logs_dir: Path) -> None:
    (logs_dir / "brain.log.21").write_text("{}\n", encoding="ascii")
    with _bound(logs_dir, max_bytes=2000, holds_lease=lambda: False):
        _fill(3)
        _until(logs_dir, "phase=filler")
    assert _log_names(logs_dir) == {"brain.log", "brain.log.21"}


def test_a_log_that_cannot_be_rotated_stops_growing(logs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[int] = []

    def _refuse(*_args: Any, **_kw: Any) -> tuple[bool, str]:
        attempts.append(1)
        raise BrainError(ErrorCode.UNSAFE_PATH, SECRET)

    monkeypatch.setattr(_incident_log, "rotate_logs", _refuse)
    limit = 4000
    with _bound(logs_dir, max_bytes=limit):
        _until(logs_dir, "daemon ready")
        path, deadline = logs_dir / "brain.log", time.monotonic() + WAIT_S
        while path.stat().st_size < limit and time.monotonic() < deadline:
            _fill(1)
            time.sleep(0.01)
        assert path.stat().st_size >= limit
        _fill(60)
    assert path.stat().st_size <= 2 * limit
    assert len(attempts) == 1, "a failing rotation is retried once a minute, not on every line"
    monkeypatch.undo()
    with _bound(logs_dir, max_bytes=limit):
        _fill(1)
    assert "brain.log.1" in _log_names(logs_dir), "it recovers once rotation works"


def test_doctor_rotation_waits_for_the_writer(logs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_incident_log, "_QUIESCE_WAIT_S", 0.05)
    with _bound(logs_dir) as sink:
        _until(logs_dir, "daemon ready")
        with sink.quiesce():
            _fill(1)
            time.sleep(0.1)
            assert all("filler" not in x["message"] for x in _lines(logs_dir))
            with pytest.raises(BrainError), sink.quiesce():
                pass
        _until(logs_dir, "phase=filler")


_STANDALONE = """
import os, pathlib, sys, threading, time
from superbrain.adapters.os import os_adapters
from superbrain.composition._incident_log import IncidentLog
from superbrain.core.incidents import log_failure
logs = pathlib.Path(sys.argv[1])
class Broken:
    def __del__(self):
        raise RuntimeError(sys.argv[3])
def bug():
    raise RuntimeError(sys.argv[3])
with IncidentLog(os_adapters()) as sink:
    sink.bind(logs, writer_epoch=1, holds_lease=lambda: True)
    if sys.argv[2] == "hooks":
        thread = threading.Thread(target=bug); thread.start(); thread.join()
        Broken()
    else:
        for _ in range(3000):
            try:
                bug()
            except RuntimeError:
                log_failure("stalled")
        deadline = time.monotonic() + 30
        while sink._file._items.qsize() and time.monotonic() < deadline:
            time.sleep(0.01)
print("finished", flush=True)
"""


def _standalone(logs: Path, mode: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, "-c", _STANDALONE, str(logs), mode, SECRET], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def test_the_interpreter_hooks_name_the_place_without_the_text(logs_dir: Path) -> None:
    out, err = _standalone(logs_dir, "hooks").communicate(timeout=60)
    assert out.split() == [b"finished"] and SECRET.encode() not in err
    assert err.count(b"RuntimeError at __main__ line") == 2
    messages = [x["message"] for x in _lines(logs_dir) if x["level"] == "ERROR"]
    assert messages == ["uncaught exception in a thread", "exception that could not be raised"]


def test_a_console_nobody_reads_holds_up_nothing(logs_dir: Path) -> None:
    process = _standalone(logs_dir, "stalled")
    try:
        assert process.stdout is not None
        assert process.wait(timeout=60) == 0, "stderr is a full pipe with no reader"
        assert process.stdout.read().split() == [b"finished"]
    finally:
        process.kill()
        process.communicate()
    lines = _lines(logs_dir)
    assert sum("stalled" in x["message"] for x in lines) + sum(x.get("count", 0) for x in lines) == 3000


def test_losses_add_up_and_counting_them_may_be_re_entered() -> None:
    seen: list[tuple[int, int]] = []
    done = threading.Event()

    def _write(lines: Sequence[bytes], lost: int) -> None:
        seen.append((len(lines), lost))
        if len(seen) < 3:
            raise OSError(28, "no space")
        done.set()

    drain = LineDrain("test-drain", _write, max_records=10)
    drain.start()
    for expected in (1, 2, 3):
        drain.offer(b"x\n")
        deadline = time.monotonic() + WAIT_S
        while len(seen) < expected and time.monotonic() < deadline:
            time.sleep(0.005)
    assert done.wait(WAIT_S) and seen == [(1, 0), (1, 1), (1, 2)]

    def _finalizer_fails_while_counting() -> None:
        with drain._lost_lock:
            drain.count_lost(1)

    thread = threading.Thread(target=_finalizer_fails_while_counting, daemon=True)
    thread.start()
    thread.join(WAIT_S)
    assert not thread.is_alive()
    drain.close()
    drain.join(WAIT_S)


@pytest.mark.skipif(os.name == "nt", reason="needs a non-blocking pipe")
def test_a_console_that_refuses_a_write_is_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, writer = os.pipe()
    if sys.platform != "win32":  # always true here; mypy for Windows 3.11 does not know os.set_blocking
        os.set_blocking(writer, False)
    with os.fdopen(reader, "rb"), os.fdopen(writer, "w") as stream:
        monkeypatch.setattr(sys, "stderr", stream)
        with pytest.raises(BlockingIOError):
            _stderr_incidents._write_console([b"x" * 1024] * 4096, 0)


def test_an_unknown_tool_name_is_not_repeated() -> None:
    with deadlines._request_scope(SECRET, SECRET, None):
        scope = current_scope()
    assert scope == {"tool": "unknown", "correlation": safe_reference(SECRET)}
    with deadlines._request_scope("get_health", None, None):
        assert current_scope() == {"tool": "get_health"}


def test_a_client_process_without_a_sink_stays_quiet(capfd: pytest.CaptureFixture[str]) -> None:
    code = (
        "from superbrain.core.incidents import log_failure\n"
        "try:\n    raise RuntimeError('x')\nexcept RuntimeError:\n    log_failure('client')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True)
    assert done.stderr == ""
    logging.getLogger("superbrain").info("unused")
    assert log_failure.__module__ == "superbrain.core.incidents"


def test_the_hook_log_says_when_and_where(trusted_tmp: Path) -> None:
    from superbrain.composition.hook_entry import run_hook

    log = trusted_tmp / "hook.log"
    assert run_hook(SECRET.encode(), outbox_dir=trusted_tmp / "outbox", log_path=log) == 0
    line = log.read_text(encoding="utf-8")
    assert line.startswith("phase=hook error.code=invalid_input time=20") and SECRET not in line
