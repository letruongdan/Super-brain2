"""The brain opens by itself for an owner who agreed to it, stays closed for one who did not, and has no window."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from superbrain.adapters.os import brain_process, os_adapters
from superbrain.adapters.os.daemon_config import read_daemon_config, replace_owner_file
from superbrain.composition import _autostart, connect_entry, control_entry, owner_entry
from superbrain.composition._autostart import BrainKeeper, hold_closed, is_held, read_autostart, write_autostart
from superbrain.composition._endpoint import build_server_ssl_context
from superbrain.core.errors import BrainError, ErrorCode
from tests.integration.test_connect_harness import Home

YES, NO = True, False


class Connected(Home):
    """One checkout of Claude Code, connected and with no brain open."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        report = self.connect("claude-code")
        self.profile, self.operator = report.harness_profile_path, report.operator_profile_path

    def choose(self, enabled: bool) -> None:
        write_autostart(self.cfg, enabled, self.os)

    def open(self) -> bool:
        return control_entry._lock_held(self.cfg, self.os)

    def health(self, *, seconds: float = 40.0) -> dict[str, Any]:
        """One session of the MCP server command: it starts, answers one call and closes."""
        request = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "get_health", "arguments": {"schema_version": "2.0"}},
        }
        hello = {
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"},
            },
        }
        lines = [hello, {"jsonrpc": "2.0", "method": "notifications/initialized"}, request]
        done = subprocess.run(
            [sys.executable, "-I", "-m", "superbrain.composition.shim_entry", "--profile", str(self.profile)],
            input="".join(json.dumps(line) + "\n" for line in lines), capture_output=True, text=True,
            cwd=self.base / "app", timeout=seconds, check=False,
        )
        answers = [json.loads(line) for line in done.stdout.splitlines()]
        [answer] = [item for item in answers if item.get("id") == 1]
        return cast(dict[str, Any], json.loads(answer["result"]["content"][0]["text"]))


@pytest.fixture
def brain(trusted_tmp: Path) -> Iterator[Connected]:
    one = Connected(trusted_tmp)
    try:
        yield one
    finally:
        control_entry.stop_brain(one.operator, one.os)


def _pid_of_brain(brain: Connected) -> int:
    log = read_daemon_config(brain.cfg / "daemon.json", brain.os).data_root / "logs" / "brain.log"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:  # the log is written off the serving threads
        ready = [json.loads(line) for line in log.read_text("utf-8").splitlines()] if log.exists() else []
        ready = [line["pid"] for line in ready if line["message"].startswith("daemon ready")]
        if ready:
            return int(ready[-1])
        time.sleep(0.05)
    raise AssertionError("no brain in the log")


def test_a_tool_opens_the_brain_again_after_it_died_and_stop_holds_it_closed(brain: Connected) -> None:
    brain.choose(YES)
    assert brain.health()["ok"] is True
    assert brain.open()  # it outlives the session that started it
    first = _pid_of_brain(brain)

    os.kill(first, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
    deadline = time.monotonic() + 10
    while brain.open() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not brain.open()
    assert brain.health()["ok"] is True
    assert _pid_of_brain(brain) != first

    assert control_entry.stop_brain(brain.operator, brain.os) is True
    assert not brain.open() and is_held(brain.cfg)
    assert brain.health()["error"]["code"] == "daemon_unavailable"
    assert not brain.open()
    assert control_entry.stop_brain(brain.operator, brain.os) is False  # closed already

    control_entry.start_brain(brain.operator, brain.os)
    assert brain.open() and not is_held(brain.cfg) and read_autostart(brain.cfg, brain.os) is YES
    control_entry.start_brain(brain.operator, brain.os)  # once more changes nothing


@pytest.mark.parametrize(("enabled", "held"), [(None, False), (NO, False), (YES, True)])
def test_nothing_is_started_without_a_yes(trusted_tmp: Path, enabled: bool | None, held: bool) -> None:
    home = Home(trusted_tmp)
    if enabled is not None:
        write_autostart(home.cfg, enabled, home.os)
    if held:
        hold_closed(home.cfg, home.os)
    started: list[Path] = []
    keeper = BrainKeeper(home.cfg / "p.json", home.os, launch=cast(Any, started.append), wait_s=0.0)
    assert keeper.ensure() is False and started == []


@pytest.mark.parametrize(
    "content",
    [b"", b"{}", b'{"version":1,"enabled":1}', b'{"version":2,"enabled":true}'],
)
def test_a_setting_that_cannot_be_read_is_not_a_yes(trusted_tmp: Path, content: bytes) -> None:
    home = Home(trusted_tmp)
    write_autostart(home.cfg, YES, home.os)
    (home.cfg / "autostart.json").write_bytes(content)
    started: list[Path] = []
    assert BrainKeeper(home.cfg / "p.json", home.os, launch=cast(Any, started.append)).ensure() is False
    assert started == []


def _keeper(
    home: Home, monkeypatch: pytest.MonkeyPatch, answering: Callable[[], bool], started: list[Path]
) -> BrainKeeper:
    write_autostart(home.cfg, YES, home.os)
    monkeypatch.setattr(_autostart, "is_answering", lambda *_: answering())

    def launch(config: Path) -> Any:
        started.append(config)
        return SimpleNamespace(poll=lambda: 1)

    profile = home.connect("claude-code").harness_profile_path
    return BrainKeeper(profile, home.os, launch=launch, wait_s=0.0)


def test_a_brain_that_cannot_open_is_not_started_at_every_call(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, started = Home(trusted_tmp), list[Path]()
    keeper = _keeper(home, monkeypatch, lambda: False, started)
    assert [keeper.ensure() for _ in range(3)] == [False] * 3
    assert started == [home.cfg / "daemon.json"]


@pytest.mark.parametrize(("code", "asked"), [("daemon_unavailable", 2), ("deadline_exceeded", 1), ("not_found", 1)])
def test_only_a_closed_brain_is_asked_again(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: str, asked: int
) -> None:
    keeper = _keeper(Home(trusted_tmp), monkeypatch, lambda: True, [])
    calls: list[str] = []

    def caller(tool: str, _arguments: Any) -> Any:
        calls.append(tool)
        return {"ok": False, "error": {"code": code, "message": "m"}} if len(calls) == 1 else {"ok": True, "data": {}}

    assert keeper.wrap(caller)("get_health", {})["ok"] is (asked == 2)
    assert len(calls) == asked


@pytest.mark.parametrize(
    ("typed", "terminal", "recorded"),
    [("y\n", True, YES), ("yes\n", True, YES), ("\n", True, NO), ("no\n", True, NO), ("y\n", False, None)],
)
def test_the_owner_is_asked_once_when_connecting(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, typed: str, terminal: bool, recorded: bool | None
) -> None:
    os_ = os_adapters()
    asked: list[str] = []

    def readline() -> str:
        asked.append(typed)
        return typed

    stdin = SimpleNamespace(isatty=lambda: terminal, readline=readline)
    shown = SimpleNamespace(isatty=lambda: terminal, write=lambda _text: 0, flush=lambda: None)
    monkeypatch.setattr(_autostart, "sys", SimpleNamespace(stdin=stdin, stderr=shown))
    folder = trusted_tmp / "cfg"
    folder.mkdir()
    os_.permissions.secure_directory(folder)
    for _ in range(2):  # the second connection finds the answer
        assert connect_entry._settle_autostart(folder, None, os_) is (recorded is YES)
    assert read_autostart(folder, os_) == recorded
    assert len(asked) == (1 if terminal else 0)
    assert connect_entry._settle_autostart(folder, True, os_) is True  # an answer on the command line always counts
    assert read_autostart(folder, os_) is YES


@pytest.mark.parametrize("before", [None, NO, YES])
def test_only_start_ends_a_stop(trusted_tmp: Path, before: bool | None) -> None:
    """Whatever was chosen before the stop, and however often it is chosen again after it."""
    home = Connected(trusted_tmp)
    if before is not None:
        home.choose(before)
    control_entry.stop_brain(home.operator, home.os)
    for choice in ("off", "on"):
        said = control_entry._run("autostart", choice, home.operator, home.os)
        assert said == {"autostart": choice == "on", "held_by_stop": True}
    assert connect_entry._settle_autostart(home.cfg, True, home.os) is True
    started: list[Path] = []
    assert BrainKeeper(home.profile, home.os, launch=cast(Any, started.append)).ensure() is False and started == []


def test_a_damaged_setting_is_mended_by_choosing_again(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = Connected(trusted_tmp)
    monkeypatch.setattr(connect_entry, "ask_autostart", lambda: None)
    home.choose(YES)
    (home.cfg / "autostart.json").write_bytes(b"{}")
    assert connect_entry._settle_autostart(home.cfg, None, home.os) is False  # nobody at a terminal to ask
    assert connect_entry._settle_autostart(home.cfg, True, home.os) is True
    assert read_autostart(home.cfg, home.os) is YES
    (home.cfg / "autostart.json").write_bytes(b"{}")
    control_entry._run("autostart", "on", home.operator, home.os)
    assert read_autostart(home.cfg, home.os) is YES


@pytest.mark.parametrize(("command", "choice"), [("start", None), ("stop", None), ("autostart", "on")])
def test_the_profile_of_a_tool_controls_nothing(trusted_tmp: Path, command: str, choice: str | None) -> None:
    home = Connected(trusted_tmp)
    hold_closed(home.cfg, home.os)
    before = sorted(home.cfg.iterdir())
    with pytest.raises(BrainError) as err:
        control_entry._run(command, choice, home.profile, home.os)
    assert err.value.code is ErrorCode.UNAUTHENTICATED and sorted(home.cfg.iterdir()) == before
    _autostart.let_open(home.cfg)
    with pytest.raises(BrainError):
        control_entry._run(command, choice, home.profile, home.os)
    assert not is_held(home.cfg)


def test_a_no_given_while_the_brain_is_looked_for_counts(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Connected(trusted_tmp)
    home.choose(YES)

    def owner_says_no(*_args: object) -> bool:
        home.choose(NO)
        return False

    monkeypatch.setattr(_autostart, "is_answering", owner_says_no)
    started: list[Path] = []
    assert BrainKeeper(home.profile, home.os, launch=cast(Any, started.append)).ensure() is False and started == []


def test_a_launch_that_fails_is_not_tried_at_every_call(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    home.choose(YES)
    tried: list[Path] = []

    def refused(config: Path) -> Any:
        tried.append(config)
        raise PermissionError("injected")

    keeper = BrainKeeper(home.profile, home.os, launch=refused)
    assert [keeper.ensure() for _ in range(3)] == [False] * 3 and len(tried) == 1


def test_a_brain_launched_before_a_stop_cannot_open_after_it(
    trusted_tmp: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The launch and the stop overlap: this process starts serving only once the stop has said that it is done."""
    home = Connected(trusted_tmp)
    control_entry.stop_brain(home.operator, home.os)
    data = trusted_tmp / "data"

    def contents() -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in sorted(data.rglob("*")) if path.is_file()}

    before = contents()
    assert owner_entry.main(["serve", "--config", str(home.cfg / "daemon.json")]) == 1
    err = capfd.readouterr().err
    assert err.startswith("store_busy\n") and "brain start" in err
    assert contents() == before and not home.open()  # not even the writer epoch moved

    control_entry.start_brain(home.operator, home.os)
    assert home.open() and not is_held(home.cfg)
    control_entry.stop_brain(home.operator, home.os)


def test_a_stop_that_cannot_be_looked_up_counts_as_a_stop(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    home = Connected(trusted_tmp)
    home.choose(YES)
    look = Path.lstat

    def unreadable(path: Path) -> os.stat_result:
        if path.name == "brain.stopped":
            raise PermissionError("injected")
        return look(path)

    monkeypatch.setattr(Path, "lstat", unreadable)
    started: list[Path] = []
    assert BrainKeeper(home.profile, home.os, launch=cast(Any, started.append)).ensure() is False and started == []
    assert owner_entry.main(["serve", "--config", str(home.cfg / "daemon.json")]) == 1
    assert capfd.readouterr().err.startswith("io_error\n")


def test_a_busy_store_is_not_explained_by_a_stop(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def busy(_config: Path) -> int:
        raise BrainError(ErrorCode.STORE_BUSY, "store busy")

    monkeypatch.setattr(owner_entry, "_run_serve", busy)
    assert owner_entry.main(["serve", "--config", str(trusted_tmp / "daemon.json")]) == 1
    assert capfd.readouterr().err == "store_busy\n"


def test_a_tool_stops_waiting_when_the_owner_stops_the_brain(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home, asked = Connected(trusted_tmp), list[int]()
    home.choose(YES)

    def silent(*_: Any) -> bool:
        asked.append(1)
        if len(asked) == 2:
            hold_closed(home.cfg, home.os)
        return False

    monkeypatch.setattr(_autostart, "is_answering", silent)
    keeper = BrainKeeper(home.profile, home.os, launch=lambda _config: cast(Any, SimpleNamespace(poll=lambda: 1)))
    assert keeper.ensure() is False and len(asked) == 2


def test_a_profile_beside_the_configuration_of_another_brain_is_refused(trusted_tmp: Path) -> None:
    here, other = Connected(trusted_tmp / "a"), Connected(trusted_tmp / "b")
    other.choose(YES)
    before = sorted(path.name for path in other.cfg.iterdir())
    stray = other.cfg / "stray.json"
    replace_owner_file(stray, here.operator.read_bytes(), other.os)
    started: list[Path] = []
    assert BrainKeeper(stray, other.os, launch=cast(Any, started.append)).ensure() is False and started == []
    for command, choice in (("start", None), ("stop", None), ("autostart", "off"), ("autostart", None)):
        with pytest.raises(BrainError) as err:
            control_entry._run(command, choice, stray, other.os)
        assert err.value.code is ErrorCode.IDENTITY_MISMATCH, command
    assert read_autostart(other.cfg, other.os) is YES
    assert sorted(path.name for path in other.cfg.iterdir()) == sorted([*before, "stray.json"])


def test_every_question_ends_with_the_wait(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home, limits = Connected(trusted_tmp), list[int | None]()

    def unheard(_profile: Path, _os: Any, *, deadline_ns: int | None = None) -> dict[str, Any]:
        limits.append(deadline_ns)
        return {"ok": False}

    monkeypatch.setattr(_autostart, "read_status", unheard)
    began = home.os.monotonic.monotonic_ns()
    assert _autostart.wait_until_answering(home.operator, home.os, began + 300_000_000) is False
    assert home.os.monotonic.monotonic_ns() - began < 2_000_000_000
    assert len(limits) >= 2 and set(limits) == {began + 300_000_000}


def test_the_background_brain_gets_no_secret_of_the_tool_that_starts_it() -> None:
    given = {"Path": "p", "HOME": "h", "ANTHROPIC_API_KEY": "s", "OPENAI_API_KEY": "s", "PYTHONPATH": "x", "TOKEN": "s"}
    assert brain_process.background_env(given) == {"Path": "p", "HOME": "h"}


@pytest.mark.skipif(sys.platform != "win32", reason="windows and jobs are of Windows")
def test_a_job_that_cannot_be_left_still_starts_a_hidden_brain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flags: list[int] = []

    def popen(_command: Any, **options: Any) -> Any:
        flags.append(options["creationflags"])
        if len(flags) == 1:
            raise PermissionError("the job forbids it")
        return "started"

    monkeypatch.setattr(subprocess, "Popen", popen)
    assert cast(Any, brain_process.launch_serve_hidden(tmp_path / "daemon.json")) == "started"
    assert [bool(flag & subprocess.CREATE_BREAKAWAY_FROM_JOB) for flag in flags] == [True, False]  # type: ignore[attr-defined, unused-ignore]
    assert all(flag & subprocess.CREATE_NO_WINDOW for flag in flags)  # type: ignore[attr-defined, unused-ignore]


def test_start_says_when_the_brain_ends_at_once(trusted_tmp: Path) -> None:
    home = Connected(trusted_tmp)
    (home.cfg / "daemon.json").write_bytes(
        (home.cfg / "daemon.json").read_bytes().replace(b'"version":1', b'"version":9')
    )
    with pytest.raises(BrainError) as err:
        control_entry.start_brain(home.operator, home.os)
    assert err.value.code in (ErrorCode.INVALID_INPUT, ErrorCode.DAEMON_UNAVAILABLE)


def test_the_first_handshake_is_over_before_anyone_connects(trusted_tmp: Path) -> None:
    home = Home(trusted_tmp)
    context = build_server_ssl_context(read_daemon_config(home.cfg / "daemon.json", home.os))
    assert context.session_stats()["accept_good"] == 1
