"""SP7 step 4: what OpenCode 2.6.7 and agy 1.6.7 report about a tool call becomes an event the brain can read."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness.agent_events import translate_antigravity, translate_opencode
from superbrain.adapters.harness_config.bootstrap_templates import AdapterBootstrapPlanner
from superbrain.adapters.harness_config.opencode_plugin import opencode_plugin_text
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.adapters.os.shell import shell_command
from superbrain.composition.hook_entry import run_hook
from superbrain.core.harnesses import HarnessId
from superbrain.core.hook_session import hook_producer_stream, hook_session_ref
from superbrain.domain.lessons.observed_fixes import exit_code, find_observed_fixes
from superbrain.domain.session_signals import output_digest
from superbrain.ports.capture import CaptureEventRecord
from superbrain.ports.lesson_store import CapturedCall
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_capture_drain import Client
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import open_test_loopback_transport

SESSION = "ses_0f6c1f7d2ffe5Vb3"
SAID = "please keep my secret plan to yourself"


def _opencode(repo: Path, tool: str, given: dict[str, Any], call: str, end: dict[str, Any] | None) -> dict[str, Any]:
    event: dict[str, Any] = {"tool": tool, "codemode": False, "sessionID": SESSION, "agent": "build",
                             "messageID": "msg_1", "id": call, "input": given}
    return {"hook": "execute.before" if end is None else "execute.after", "directory": str(repo),
            "time": "2027-01-01T12:00:00.000Z", "event": {**event, **(end or {})}}


def _agy(repo: Path, tool: str, given: dict[str, Any], call: str, end: dict[str, Any] | None) -> dict[str, Any]:
    return {"hookEventName": "PreToolUse" if end is None else "PostToolUse", "conversationId": SESSION,
            "rootConversationId": SESSION, "cwd": str(repo), "workspacePaths": [str(repo)], "modelName": "m",
            "lastUserInput": SAID, "transcriptPath": str(repo.parent / "t.jsonl"), "artifactDirectoryPath": "x",
            "stepIdx": 1, "toolCall": {"id": call, "name": tool, "args": given}, **(end or {})}


def _opencode_shell(text: str, code: int) -> dict[str, Any]:
    return {"status": "completed", "result": {
        "content": [{"type": "text", "text": text}], "metadata": {"exit": code},
        "output": {"output": text, "exitCode": code, "truncated": False, "wallTimeSeconds": 0.2}}}


def _agy_shell(text: str, code: int) -> dict[str, Any]:
    return {"error": "", "result": f"Command exited with code {code}.\n\nCommand output:\n{text}"}


class Tool:
    """One tool: how it words a command and an edit."""

    def __init__(self, harness: str, repo: Path, outbox: Path) -> None:
        self.harness, self.repo, self.outbox, self.calls = harness, repo, outbox, 0
        self.word: Callable[..., dict[str, Any]] = _opencode if harness == "opencode" else _agy

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK)

    def hook(self, event: dict[str, Any]) -> None:
        assert run_hook(json.dumps(event).encode(), outbox_dir=self.outbox, default_harness_id=self.harness,
                        checkout_root=self.repo, spool_factory=lambda _d: self.spool(),
                        cap_ns=20_000_000_000) == 0

    def call(self, tool: str, given: dict[str, Any], *ends: dict[str, Any]) -> None:
        self.calls += 1
        for end in (None, *ends):
            self.hook(self.word(self.repo, tool, given, f"call_{self.calls}", end))

    def command(self, command: str, text: str, code: int) -> None:
        if self.harness == "opencode":
            self.call("shell", {"command": command}, _opencode_shell(text, code))
        else:
            self.call("run_command", {"CommandLine": command}, _agy_shell(text, code))

    def edit(self, name: str) -> None:
        if self.harness == "opencode":
            self.call("edit", {"path": name, "oldString": "a", "newString": "b"},
                      {"status": "completed", "result": {"output": "ok", "content": [{"type": "text", "text": "ok"}]}})
        else:
            self.call("edit_file", {"Path": str(self.repo / name), "Target": "a", "Replacement": "b"},
                      {"error": "", "result": "Edited file."})

    def stored(self) -> list[CaptureEventRecord]:
        records = [json.loads(entry.payload_json) for entry in self.spool().read_pending()]
        return [CaptureEventRecord.from_dict(record) for record in records]


@pytest.fixture(params=["opencode", "antigravity"])
def tool(request: pytest.FixtureRequest, trusted_tmp: Path) -> Tool:
    repo = trusted_tmp / "checkout"
    repo.mkdir()
    os_adapters().permissions.secure_directory(repo)
    return Tool(request.param, repo, trusted_tmp / "outbox")


def _seen(records: list[CaptureEventRecord]) -> list[CapturedCall]:
    return [CapturedCall(r.producer_stream, r.sequence, r.session_ref, r.kind == "command_result", r.recorded_at,
                         r.payload, r.source_metadata) for r in records]


def test_a_failed_command_an_edit_and_a_pass_are_read_as_an_observed_fix(tool: Tool) -> None:
    tool.command("python check.py", "AssertionError: 5", 1)
    tool.edit("calc.py")
    tool.command("python check.py", "ok", 0)
    stored = tool.stored()
    assert [(r.sequence, r.kind) for r in stored] == [
        (1, "tool_use"), (2, "command_result"), (3, "tool_use"), (4, "command_result"), (5, "tool_use"),
        (6, "command_result")]
    assert {r.harness_id for r in stored} == {tool.harness} and len({r.session_ref for r in stored}) == 1
    (fix,) = find_observed_fixes(_seen(stored), ())
    assert (fix.command, fix.exit_code) == ("python check.py", 1) and not fix.may_be_incomplete
    text = json.dumps([r.to_dict() for r in stored])
    assert "Command output:" not in text
    assert SESSION not in text and SAID not in text and "AssertionError: 5" in text


def test_an_end_the_host_does_not_state_is_not_taken_for_a_pass(tool: Tool) -> None:
    if tool.harness == "opencode":
        stopped = {"status": "error", "error": {"_tag": "x", "message": "blocked",
                                                "error": {"_tag": "Permission.BlockedError"}}}
        silent: dict[str, Any] = {"status": "completed", "result": {"content": []}}
        tool.call("shell", {"command": "make"}, stopped)
        tool.call("shell", {"command": "make"}, silent)
    else:
        tool.call("run_command", {"CommandLine": "make"}, {"error": "user denied", "result": ""})
        tool.call("run_command", {"CommandLine": "make"}, {"error": "", "result": "Command is still running."})
    ends = [r.payload for r in tool.stored() if r.kind == "command_result"]
    assert [exit_code(payload) for payload in ends] == [None, None]
    assert "error" in ends[0] and "error" not in ends[1]


@pytest.mark.parametrize("words", ["Exit code 9", "Exit code -1\nstopped", ""])
def test_what_the_host_says_about_its_own_failure_is_no_exit_code(tool: Tool, words: str) -> None:
    if tool.harness == "opencode":
        tool.call("shell", {"command": "make"}, {"status": "error", "error": {"message": words}})
    else:
        tool.call("run_command", {"CommandLine": "make"}, {"error": words or "denied", "result": ""})
    [end] = [r.payload for r in tool.stored() if r.kind == "command_result"]
    assert exit_code(end) is None and words in str(end["error"])


def test_output_that_the_host_cut_is_not_compared(trusted_tmp: Path) -> None:
    def failed(**more: Any) -> str:
        end = _opencode_shell("AssertionError: 5", 1)
        end["result"]["output"] |= more
        event = translate_opencode(_opencode(trusted_tmp, "shell", {"command": "make"}, "1", end))
        assert event is not None and exit_code(event) == 1  # type: ignore[arg-type]
        return output_digest(str(event["error"]))

    assert failed() != "" and failed(truncated=True) == ""


def test_the_id_of_the_session_above_is_hidden_as_well(trusted_tmp: Path) -> None:
    child = Tool("antigravity", trusted_tmp / "checkout", trusted_tmp / "outbox")
    child.repo.mkdir()
    os_adapters().permissions.secure_directory(child.repo)
    root = "0b9ad3de-4f0c-4f5e-9d57-3a1f0e6f2c11"
    event = _agy(child.repo, "run_command", {"CommandLine": f"ls {root}"}, "1", _agy_shell(f"in {root}", 0))
    child.hook({**event, "rootConversationId": root})
    [record] = child.stored()
    assert root not in json.dumps(record.to_dict()) and "ls [session above]" in json.dumps(record.to_dict())


def test_an_edit_outside_the_checkout_or_one_that_failed_is_not_an_edit_inside(tool: Tool) -> None:
    failed = ({"status": "error", "error": {"message": "no match"}} if tool.harness == "opencode"
              else {"error": "no match", "result": ""})
    tool.edit(str(tool.repo.parent / "other.py"))
    tool.edit("calc.py")
    name, given = (("edit", {"path": "calc.py"}) if tool.harness == "opencode"
                   else ("edit_file", {"Path": str(tool.repo / "calc.py")}))
    tool.call(name, given, failed)
    ends = [r for r in tool.stored() if r.kind == "command_result"]
    assert [r.source_metadata.get("edit_inside") for r in ends] == [False, True, None]


def test_a_secret_in_a_command_or_its_output_is_hidden(tool: Tool) -> None:
    tool.command("login --password hunter2hunter2", "api_key=sk-abcdefghijklmnop1234567890", 0)
    text = json.dumps([r.to_dict() for r in tool.stored()])
    assert "hunter2" not in text and "sk-abcdef" not in text and "[redacted]" in text


def test_events_of_another_kind_or_folder_leave_nothing(tool: Tool) -> None:
    tool.command("ls", "", 0)
    before = len(tool.stored())
    if tool.harness == "opencode":
        tool.call("execute", {"code": "await tools.x()"}, {"status": "completed"})  # its calls come by themselves
        tool.hook({"hook": "other", "directory": str(tool.repo), "event": {}})
    else:
        tool.hook({"hookEventName": "SessionStart", "conversationId": SESSION, "cwd": str(tool.repo),
                   "lastUserInput": SAID})
    other = tool.repo.parent / "elsewhere"
    other.mkdir()
    tool.repo, home = other, tool.repo
    event = tool.word(tool.repo, "shell" if tool.harness == "opencode" else "run_command", {"command": "ls"}, "z", None)
    tool.repo = home
    tool.hook(event)
    assert len(tool.stored()) == before


@pytest.mark.parametrize("broken", [b"", b"[]", b"{}", b'{"event": 1}', b'{"toolCall": {"name": 3}}'])
def test_a_broken_event_never_fails_the_call(tool: Tool, broken: bytes) -> None:
    assert run_hook(broken, outbox_dir=tool.outbox, default_harness_id=tool.harness, checkout_root=tool.repo,
                    spool_factory=lambda _d: tool.spool(), cap_ns=20_000_000_000) == 0


def test_an_mcp_call_keeps_its_server_tool_and_arguments(trusted_tmp: Path) -> None:
    raw = _agy(trusted_tmp, "call_mcp_tool",
               {"ServerName": "super-brain", "ToolName": "prepare_task", "Arguments": {"description": "d"}}, "c", None)
    found = translate_antigravity(raw)
    assert found is not None
    assert (found["tool_name"], found["tool_input"]) == ("mcp__super-brain__prepare_task", {"description": "d"})


def test_a_command_in_another_folder_is_another_check(trusted_tmp: Path) -> None:
    folders = [None, "sub", str(trusted_tmp / "sub")]
    found = [translate_opencode(_opencode(
        trusted_tmp, "shell", {"command": "make", **({"workdir": f} if f else {})}, "c", None)) for f in folders]
    places = [os.path.normpath(str(event["cwd"])) for event in found if event is not None]
    assert places == [str(trusted_tmp), str(trusted_tmp / "sub"), str(trusted_tmp / "sub")]


# --- the plugin -------------------------------------------------------------------------------------------------------

_DRIVER = """
import plugin from "./super-brain.mjs"
const hooks = {}
await plugin.setup({ location: { directory: "/repo" }, tool: { hook: async (name, run) => { hooks[name] = run } } })
const call = { tool: "shell", sessionID: "s", id: "1", input: { command: "ls" }, agent: "build" }
await hooks["execute.before"](call)
await hooks["execute.after"]({ ...call, status: "completed", result: { content: [] } })
await hooks["execute.before"]({ ...call, tool: "execute" })
const loop = { ...call }
loop.input = loop
await hooks["execute.before"](loop)
await hooks["execute.before"](undefined)
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_plugin_hands_over_each_call_and_never_throws(trusted_tmp: Path) -> None:
    log, sink = trusted_tmp / "log", trusted_tmp / "sink & co.py"
    sink.write_text("import sys\nopen(sys.argv[1], 'ab').write(sys.stdin.buffer.read() + b'\\n')\n")
    (trusted_tmp / "driver.mjs").write_text(_DRIVER, encoding="utf-8")
    plugin = trusted_tmp / "super-brain.mjs"
    plugin.write_text(opencode_plugin_text([sys.executable, str(sink), str(log)]), encoding="utf-8")
    subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=60)
    got = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    assert [(g["hook"], g["directory"], g["event"]["id"]) for g in got] == [
        ("execute.before", "/repo", "1"), ("execute.after", "/repo", "1")]
    assert "agent" not in got[0]["event"]
    plugin.write_text(opencode_plugin_text([str(trusted_tmp / "no such program")]), encoding="utf-8")
    subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=60)


@pytest.mark.parametrize("harness", ["opencode", "antigravity"])
def test_the_installed_files_queue_a_call_where_the_brain_looks_for_it(
    harness: HarnessId, trusted_tmp: Path
) -> None:
    if harness == "opencode" and shutil.which("node") is None:
        pytest.skip("needs node")
    with open_test_loopback_transport(get_shared_t7_transport_template(), name=f"installed-{harness}") as h:
        client = Client(h)
        profile, place = client.profile(f"{harness}.app.profile.json"), client.workspace
        repo = Path(place.checkout_path)
        plan = AdapterBootstrapPlanner().plan_bootstrap(harness_id=harness, checkout_root=repo, profile_path=profile)
        files = {target.rel_path: target.preview_text for target in plan.targets}
        if harness == "opencode":
            (trusted_tmp / "super-brain.mjs").write_text(files[".opencode/plugins/super-brain.js"], encoding="utf-8")
            driver = _DRIVER.replace('"/repo"', json.dumps(str(repo))).replace('"s"', json.dumps(SESSION))
            (trusted_tmp / "driver.mjs").write_text(driver, encoding="utf-8")
            subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=120)
        else:
            hooks = json.loads(files[".agents/hooks.json"])["super-brain"]
            assert hooks["Stop"] == hooks["PostToolUse"][-1]["hooks"]  # without a matcher
            for name, end in (("PreToolUse", None), ("PostToolUse", _agy_shell("", 0))):
                command = hooks[name][-1]["hooks"][0]["command"]
                shell = f'cmd /s /c "{command}"' if os.name == "nt" else command
                event = json.dumps(_agy(repo, "run_command", {"CommandLine": "ls"}, "1", end))
                done = subprocess.run(shell, shell=os.name != "nt", input=event.encode(), capture_output=True,
                                      timeout=60, check=True)
                assert done.stdout == b""  # anything else would be an answer to Antigravity
        [queue] = [path for path in (client.folder / "capture-outbox").iterdir() if path.name.startswith(harness)]
        spool = OutboxSpool(queue, permissions=client.os.permissions, file_lock=OUTBOX_FILE_LOCK)
        found = [CaptureEventRecord.from_dict(json.loads(entry.payload_json)) for entry in spool.read_pending()]
        assert client.waiting() == 2
    assert [record.kind for record in found] == ["tool_use", "command_result"]
    assert {record.producer_stream for record in found} == {
        hook_producer_stream(harness, place.repo_id, place.checkout_id)}
    assert {record.session_ref for record in found} == {hook_session_ref(harness, place.checkout_path, SESSION)}


def test_a_path_that_ends_with_a_backslash_does_not_swallow_the_next_word(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert shell_command("C:\\a b\\py.exe", ["--checkout", "D:\\", "--profile", "C:\\p & q.json"]) == (
        '"C:\\a b\\py.exe" "--checkout" "D:\\\\" "--profile" "C:\\p & q.json"')
