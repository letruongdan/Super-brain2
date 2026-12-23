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
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.physical_fs import atomic_append_no_follow
from superbrain.application._log_rotate import rotate_logs
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.composition import _incident_log, owner_entry
from superbrain.composition._incident_log import IncidentLog
from superbrain.composition.daemon_entry import serve
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.ids import new_id
from superbrain.core.incidents import (
    code_location,
    describe_failure,
    incident_scope,
    log_failure,
    logged_suppress,
    safe_reference,
)
from superbrain.core.kernel import TOTAL_REQUEST_BUDGET_NS, JobErrorCode, JobLease, JobSpec, Scope, ToolCommand
from superbrain.core.wire import make_error_envelope
from superbrain.ports.doctor import DoctorScanLimits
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
def _bound(logs: Path, **options: Any) -> Iterator[IncidentLog]:
    with IncidentLog(os_adapters(), **options) as sink:
        sink.bind(logs, writer_epoch=7)
        yield sink


def _handler_with_a_new_bug() -> None:
    try:
        raise KeyError(SECRET)
    except KeyError as err:
        raise RuntimeError(f"while reading {SECRET}") from err


def test_an_unforeseen_tool_failure_is_traceable_without_its_text(
    trusted_tmp: Path, _daemon_template: _DaemonTemplate,  # noqa: F811
    capfd: pytest.CaptureFixture[str],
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

    codes.append(serve(
        cfg, os_=os_adapters(clock=_Clock()), clock=_Clock(), domain=domain, stop_event=stop, on_ready=_on_ready,
    ))
    assert codes == [0]
    assert [r["ok"] for r in results] == [True, False, False]
    assert results[1]["error"] == {"code": "integrity_failure", "message": "integrity failure"}

    lines = _lines(root / "logs")
    assert lines[0]["message"].startswith("daemon ready") and lines[-1]["message"] == "daemon stopped"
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
            sink.offer(b'{"message":"x"}\n')
        sink.bind(logs_dir, writer_epoch=1)
        assert _until(logs_dir, "log records lost")["count"] == 17  # 16 above, and the full queue's "daemon ready"


def test_the_log_rotates_itself_expires_old_files_and_yields_to_doctor(logs_dir: Path) -> None:
    old, recent, foreign = logs_dir / "brain.log.3", logs_dir / "brain.log.2", logs_dir / "notes.txt"
    for path in (old, recent, foreign):
        path.write_text("{}\n", encoding="ascii")
        os_adapters().permissions.secure_file(path)
    month_ago = time.time() - _incident_log.LOG_RETENTION_S - 60
    os.utime(old, (month_ago, month_ago))
    os.utime(foreign, (month_ago, month_ago))
    with _bound(logs_dir, max_bytes=2000) as sink:
        _until(logs_dir, "daemon ready")
        assert not old.exists() and recent.exists() and foreign.exists()
        for _ in range(12):
            with logged_suppress("filler"):
                _handler_with_a_new_bug()
        deadline = time.monotonic() + WAIT_S
        while not (logs_dir / "brain.log.1").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (logs_dir / "brain.log.1").exists()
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
        from superbrain.core.incidents import current_scope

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
