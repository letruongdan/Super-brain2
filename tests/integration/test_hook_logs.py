"""What the capture hooks write down about their failures: one file a day, read for a day, deleted within 30 days."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.composition._doctor_sp2_merge import capture_problems
from superbrain.composition._hook_logs import HookErrorStatus, delete_old_hook_logs, probe_hook_errors_readonly
from superbrain.composition.doctor_entry import run_doctor
from superbrain.composition.doctor_probes_sp2_store import Sp2OutboxStatus
from superbrain.composition.hook_entry import _write_static_log, run_hook
from superbrain.ports.hook_logs import CAPTURE_LOG_DIR, MAX_HOOK_LOG_BYTES, daily_hook_log
from tests.integration.test_doctor_cli import _call_operator_json, _init_store_with_tls, _running_serve
from tests.support.clock import FakeClock

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)
TAG = "0123456789ab"
NO_QUEUES = Sp2OutboxStatus(False, 0, 0, 0, 0)


def _line(age: timedelta, code: str = "io_error", phase: str = "hook") -> str:
    return f"phase={phase} error.code={code} time={(NOW - age).isoformat().replace('+00:00', 'Z')} failure=x\n"


def _log(cfg: Path, name: str, *lines: str, age: timedelta = timedelta(0)) -> Path:
    path = cfg / CAPTURE_LOG_DIR / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(lines), "utf-8")
    os.utime(path, ((NOW - age).timestamp(),) * 2)
    return path


def test_doctor_reads_them_with_and_without_a_running_brain(trusted_tmp: Path) -> None:
    clock = FakeClock(datetime.now(UTC))
    os_ = os_adapters(clock=clock, monotonic=os_adapters().monotonic)
    rep, cfg, _key, ca, leaf, token, os_ = _init_store_with_tls(trusted_tmp / "a", clock, os_=os_)
    folder = rep.daemon_config_path.parent / CAPTURE_LOG_DIR
    folder.mkdir()
    os_.permissions.secure_directory(folder)
    (folder / "x.log").write_text("password=hunter2-canary-value\n", "utf-8")

    offline = {one.name: one for one in run_doctor(rep.daemon_config_path, os_=os_).checks}["privacy.rescan"]
    assert offline.status == "FAIL" and "log:x.log" in offline.detail
    mono = os_adapters().monotonic
    path = rep.daemon_config_path
    with _running_serve(cfg, os_=os_, clock=clock, mono=mono, config_path=path) as (ready, loop):
        assert loop.wait_doctor_settled(timeout=20)
        reply = _call_operator_json(
            ready.endpoint, store_id=rep.store_id, ca_pem=ca, leaf_sha256=leaf, token=token,
            path="/v2/operator/doctor/report", body={"wait_timeout_ms": 5000}, monotonic_ns=mono.monotonic_ns,
        )
    [online] = [one for one in reply["data"]["checks"] if one["name"] == "privacy.rescan"]
    assert online["status"] == "FAIL" and "log:x.log" in online["detail"]


def test_the_time_of_a_failure_is_not_taken_for_a_secret(trusted_tmp: Path) -> None:
    own = trusted_tmp / CAPTURE_LOG_DIR / f"codex-{TAG}.log"
    try:
        raise TimeoutError
    except TimeoutError:
        _write_static_log(own, phase="hook", code="io_error")
    [written] = own.parent.iterdir()
    line = written.read_text("utf-8")
    [stamp] = [word.removeprefix("time=") for word in line.split() if word.startswith("time=")]
    start = datetime(2027, 1, 1, tzinfo=UTC)
    times = [start + timedelta(milliseconds=n * 86_413_579) for n in range(300)]
    stamps = [one.isoformat(timespec="milliseconds").replace("+00:00", "Z") for one in times]
    scanner = KernelPrivacyScanner()
    assert not scanner.scan_stored_bytes("".join(line.replace(stamp, one) for one in stamps).encode())

    for secret in ("password=hunter2-canary-value", "q8Zk3Lw9Xv2Bn7Rt5Yp1Df6Hg4Jm0Sc"):
        assert scanner.scan_stored_bytes(f"{line.strip()} {secret}\n".encode()), secret
    assert scanner.scan_stored_bytes(line.replace(stamp, f"{stamp}q8Zk3Lw9Xv2Bn7Rt5Yp1").encode())


def test_a_hook_starts_a_new_file_each_day_in_the_folder_of_the_brain_only(trusted_tmp: Path) -> None:
    own = trusted_tmp / CAPTURE_LOG_DIR / f"codex-{TAG}.log"
    late = datetime(2027, 1, 2, 1, 0, tzinfo=UTC).astimezone(tz=None)
    assert daily_hook_log(own, late).name == f"codex-{TAG}.2027-01-02.log"
    assert daily_hook_log(trusted_tmp / "mine.log", late) == trusted_tmp / "mine.log"

    assert run_hook(b"{", outbox_dir=trusted_tmp / "outbox", log_path=own) == 0
    (written,) = own.parent.iterdir()
    now = datetime.now(UTC)
    assert written in {daily_hook_log(own, now), daily_hook_log(own, now - timedelta(minutes=5))}
    found = probe_hook_errors_readonly(trusted_tmp, now)
    assert (found.codes, found.errors) == ((("invalid_input", 1),), ())


def test_a_full_file_takes_no_more_failures_that_day(trusted_tmp: Path) -> None:
    own = trusted_tmp / CAPTURE_LOG_DIR / f"codex-{TAG}.log"
    run_hook(b"{", outbox_dir=trusted_tmp / "outbox", log_path=own)
    (written,) = own.parent.iterdir()
    with open(written, "ab") as fh:
        fh.write(b"x" * (MAX_HOOK_LOG_BYTES - written.stat().st_size - 1))
    run_hook(b"{", outbox_dir=trusted_tmp / "outbox", log_path=own)
    assert written.stat().st_size == MAX_HOOK_LOG_BYTES - 1


def test_what_the_brain_does_not_collect_leaves_room_for_failures(trusted_tmp: Path) -> None:
    own = trusted_tmp / CAPTURE_LOG_DIR / f"claude-code-{TAG}.log"

    def hook(sent: bytes) -> int:
        assert run_hook(sent, outbox_dir=trusted_tmp / "outbox", log_path=own, default_harness_id="claude-code",
                        checkout_root=trusted_tmp, producer_stream="hook-one") == 0
        return own.with_name(daily_hook_log(own, datetime.now(UTC)).name).read_bytes().count(b"phase=")

    unknown = b'{"hook_event_name": "SomethingNew", "session_id": "one"}'
    assert hook(unknown) == 1
    (written,) = own.parent.iterdir()
    with open(written, "ab") as fh:
        fh.write(b"x" * (MAX_HOOK_LOG_BYTES // 2 - written.stat().st_size) + b"\n")
    assert (hook(unknown), hook(b"{")) == (1, 2)
    assert probe_hook_errors_readonly(trusted_tmp, datetime.now(UTC)).codes == (("invalid_input", 1),)


def test_only_failures_of_the_last_day_are_reported(tmp_path: Path) -> None:
    hour = timedelta(hours=1)
    _log(tmp_path, f"codex-{TAG}.2027-01-02.log", _line(3 * hour), _line(hour),
         "phase=hook error.code=io_error time=x\n")
    _log(tmp_path, f"claude-code-{TAG}.2027-01-01.log", _line(25 * hour, "invalid_input"),
         _line(23 * hour, "storage_full"), age=23 * hour)
    _log(tmp_path, f"opencode-{TAG}.log", _line(hour, "unavailable", "hook_adapter"))  # nothing to collect: no failure
    _log(tmp_path, "notes.log", _line(hour, "other"))
    found = probe_hook_errors_readonly(tmp_path, NOW)
    assert found.codes == (("io_error", 2), ("storage_full", 1))
    assert found.last_at == "2027-01-02T11:00:00Z" and found.errors == ()
    assert capture_problems(NO_QUEUES, found, NOW) == {"sp2.capture_hook_errors": "capture_hook_failed"}
    later = probe_hook_errors_readonly(tmp_path, NOW + 24 * hour)
    assert later == HookErrorStatus() and capture_problems(NO_QUEUES, later, NOW) == {}


@pytest.mark.parametrize("cfg", [None, "absent"])
def test_no_connected_checkout_means_no_failure(tmp_path: Path, cfg: str | None) -> None:
    folder = None if cfg is None else tmp_path / cfg
    assert probe_hook_errors_readonly(folder, NOW) == HookErrorStatus()
    delete_old_hook_logs(folder, NOW)


def test_a_log_that_cannot_be_read_is_reported_and_nothing_is_deleted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    old = _log(tmp_path, f"codex-{TAG}.2026-11-01.log", age=timedelta(days=60))
    (tmp_path / CAPTURE_LOG_DIR / f"codex-{TAG}.2026-11-02.log").mkdir()  # not what a hook leaves
    found = probe_hook_errors_readonly(tmp_path, NOW)
    assert len(found.errors) == 1 and str(tmp_path) not in found.errors[0]
    assert capture_problems(NO_QUEUES, found, NOW) == {"sp2.capture_hook_errors": "capture_hook_log_unreadable"}
    with caplog.at_level(logging.WARNING, logger="superbrain"):
        delete_old_hook_logs(tmp_path, NOW)
    assert "hook_log_cleanup" in caplog.text and old.exists()


def test_old_logs_are_deleted_and_nothing_else(tmp_path: Path) -> None:
    gone = [_log(tmp_path, name, age=timedelta(days=28, minutes=1))
            for name in (f"codex-{TAG}.2026-12-05.log", f"antigravity-{TAG}.log")]
    kept = [_log(tmp_path, f"codex-{TAG}.2026-12-06.log", age=timedelta(days=27, hours=23)),
            _log(tmp_path, "notes.log", age=timedelta(days=400)),
            _log(tmp_path, f"codex-{TAG}.log.bak", age=timedelta(days=400))]
    delete_old_hook_logs(tmp_path, NOW)
    assert not any(path.exists() for path in gone) and all(path.exists() for path in kept)
