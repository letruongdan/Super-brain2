"""SP7 step 5: the token numbers of OpenCode and Antigravity, from the host to ``brain report cost``."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness import agent_usage
from superbrain.adapters.harness_config.opencode_plugin import opencode_plugin_text
from superbrain.application.cost_report import COST_PATH, collect_cost_report
from tests.integration.test_agent_capture import SESSION, Tool
from tests.integration.test_agent_capture import tool as tool  # the fixture
from tests.integration.test_claude_cost_report import Desk
from tests.integration.test_claude_cost_report import desk as desk  # the fixture
from tests.integration.test_cost_report import _known, _text
from tests.integration.test_session_report import _call

TOKENS = {"input": 20, "output": 7, "reasoning": 5, "cache": {"read": 300, "write": 10}}
NOTHING = {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}
NAMES = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens",
         "reasoning_output_tokens")


def _step(repo: Path, **changed: Any) -> dict[str, Any]:
    """What the plugin sends after a step."""
    event = {"id": "evt_1", "sessionID": SESSION, "model": {"id": "deepseek-v4.1-flash-free", "providerID": "opencode"},
             "tokens": TOKENS, "parentID": None, **changed}
    return {"hook": "model.request", "directory": str(repo), "time": "2027-01-01T12:00:00.000Z",
            "event": {key: value for key, value in event.items() if value != "left out"}}


only_opencode = pytest.mark.parametrize("tool", ["opencode"], indirect=True)


@only_opencode
@pytest.mark.parametrize(("changed", "numbers"), [
    ({}, [20, 300, 10, 12, 5]), ({"tokens": NOTHING}, [None] * 5), ({"tokens": "left out"}, [None] * 5),
    ({"tokens": {**TOKENS, "reasoning": -1}}, [20, 300, 10, None, None]), ({"tokens": {"input": 3}}, [3, *[None] * 4]),
])
def test_a_step_becomes_one_request_in_the_meaning_of_claude_code(
    tool: Tool, changed: dict[str, Any], numbers: list[int | None]
) -> None:
    tool.hook(_step(tool.repo, **changed))
    [record] = tool.stored()
    facts = record.source_metadata
    assert (record.kind, record.recorded_at[:19]) == ("model_request", "2027-01-01T12:00:00")
    assert [facts[name] for name in NAMES] == numbers
    assert (facts["model"], facts["thread_kind"]) == ("deepseek-v4.1-flash-free", "main")
    assert SESSION not in json.dumps(record.to_dict())


@only_opencode
def test_steps_are_told_apart_and_the_same_step_is_kept_once(tool: Tool) -> None:
    for changed in ({}, {"id": "evt_2"}, {}):
        tool.hook(_step(tool.repo, **changed))
    first, second = tool.stored()
    assert first.source_metadata["usage_ref"] != second.source_metadata["usage_ref"]


@only_opencode
def test_what_is_not_said_stays_unknown(tool: Tool) -> None:
    tool.hook(_step(tool.repo, parentID="left out", model={"id": "Some Model /x"}))
    tool.hook(_step(tool.repo, id="evt_2", parentID="ses_parent", model="left out"))
    found = [record.source_metadata for record in tool.stored()]
    assert [(facts["thread_kind"], facts["model"]) for facts in found] == [
        ("other_thread", "unknown"), ("subagent", "unknown")]


_DRIVER = """
import plugin from "./super-brain.mjs"
const model = { id: "m-1", providerID: "p" }
const at = (id, type, data) => ({ id, type, created: 1798804800000, data: { sessionID: "s", ...data } })
const tokens = { input: 1, output: 2, reasoning: 3, cache: { read: 4, write: 5 } }
const hooks = {}
let idle
const resting = new Promise((done) => (idle = done))
async function* subscribe() {
  yield at("e0", "session.step.started", { assistantMessageID: "a", model })
  yield at("e1", "session.step.ended", { assistantMessageID: "a", tokens, text: "private" })
  yield at("e2", "session.usage.updated", { tokens })
  yield { id: "e3", type: "session.step.ended" }
  yield at("e8", "session.step.started", { assistantMessageID: "b", sessionID: "child", model })
  yield at("e9", "session.step.ended", { assistantMessageID: "z", sessionID: "late", tokens })
  yield at("e4", "session.step.failed", { assistantMessageID: "b", sessionID: "child" })
  yield at("e5", "session.step.started", { assistantMessageID: "c", sessionID: "gone", model })
  yield at("e7", "session.step.started", { assistantMessageID: "d", sessionID: "busy", model })
  idle()
  await new Promise((done) => setTimeout(done, 50))
  yield at("e6", "session.step.ended", { assistantMessageID: "c", sessionID: "gone", tokens })
  await new Promise(() => setInterval(() => {}, 1000)) // the stream stays open
}
const session = {
  get: async ({ sessionID }) => {
    if (sessionID === "gone") throw new Error("no such session")
    if (sessionID === "late") await new Promise((done) => setTimeout(done, 1000)) // still asking when it rests
    return sessionID === "child" ? { parentID: "s" } : {}
  },
  hook: async (name, run) => { hooks[name] = run },
}
const tool = { hook: async () => { throw new Error("not in this version") } }
await plugin.setup({ location: { directory: "/repo" }, tool, event: { subscribe }, session })
await resting
const before = Date.now()
await hooks["experimental.idle"]({ sessionID: "gone" })
if (Date.now() - before > 7000) throw new Error("waited for the step of another session")
await Promise.all(["s", "child", "late"].map((sessionID) => hooks["experimental.idle"]({ sessionID })))
process.exit(0) // as "opencode run" does: the plugin is not told
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_plugin_sends_the_numbers_of_each_step_before_opencode_closes(trusted_tmp: Path) -> None:
    log, sink = trusted_tmp / "log", trusted_tmp / "sink.py"
    sink.write_text("import sys\nopen(sys.argv[1], 'ab').write(sys.stdin.buffer.read() + b'\\n')\n")
    (trusted_tmp / "driver.mjs").write_text(_DRIVER, encoding="utf-8")
    (trusted_tmp / "super-brain.mjs").write_text(
        opencode_plugin_text([sys.executable, str(sink), str(log)]), encoding="utf-8")
    subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=60)
    text = log.read_text("utf-8")
    got = [json.loads(line) for line in text.splitlines()]
    assert {(g["hook"], g["directory"], g["time"]) for g in got} == {
        ("model.request", "/repo", "2027-01-01T12:00:00.000Z")}
    model = {"id": "m-1", "providerID": "p"}
    tokens = next(g["event"]["tokens"] for g in got if g["event"]["id"] == "e1")  # they arrive in any order
    assert tokens == {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4, "write": 5}}
    assert sorted((g["event"] for g in got), key=lambda event: str(event["id"])) == [
        {"id": "e1", "sessionID": "s", "model": model, "parentID": None, "tokens": tokens},
        {"id": "e4", "sessionID": "child", "model": model, "parentID": "s"},
        {"id": "e6", "sessionID": "gone", "model": model, "tokens": tokens},
        {"id": "e9", "sessionID": "late", "parentID": None, "tokens": tokens},
    ]
    assert "private" not in text


_STUCK = """
import plugin from "./super-brain.mjs"
const wait = new Promise(() => setInterval(() => {}, 1000))
let idle, first
const seen = new Promise((done) => (first = done))
async function* subscribe() {
  yield { id: "e0", type: "session.step.started", created: 0, data: { sessionID: "s", assistantMessageID: "a" } }
  first()
  yield { id: "e1", type: "session.step.ended", created: 0, data: { sessionID: "s", assistantMessageID: "a" } }
}
const session = { get: () => wait, hook: async (_name, run) => { idle = run } }
const settle = await plugin.setup({
  location: { directory: "/repo" }, tool: { hook: async () => {} }, event: { subscribe }, session })
await seen
const before = Date.now()
await idle()
await settle()
console.log(Date.now() - before)
process.exit(0)
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_opencode_waits_no_longer_than_the_limit_for_everything_together(trusted_tmp: Path) -> None:
    (trusted_tmp / "driver.mjs").write_text(_STUCK, encoding="utf-8")
    text = opencode_plugin_text([sys.executable, "-c", "import time; time.sleep(60)"])
    assert "const LIMIT_MS = 8000\n" in text
    (trusted_tmp / "super-brain.mjs").write_text(text.replace("= 8000", "= 1000"), encoding="utf-8")
    done = subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=60, capture_output=True)
    assert 900 <= int(done.stdout) < 1_900  # not once for the parent and once more for the hook


def _opencode(name: int, **changed: Any) -> dict[str, Any]:
    return {"usage_ref": f"sha256:{name:064x}", "model": "m-1", "thread_kind": "main", "input_tokens": 20,
            "cache_read_input_tokens": 300, "cache_creation_input_tokens": 10, "output_tokens": 12,
            "reasoning_output_tokens": 5, **changed}


def test_the_report_adds_opencode_by_itself_with_its_reasoning(desk: Desk) -> None:
    desk.put(_opencode(1), harness_id="opencode")
    desk.put(_opencode(1), harness_id="opencode")
    desk.put(_opencode(2, **dict.fromkeys(NAMES)), harness_id="opencode", minute=5)
    desk.codex(1)
    report = desk.ask()
    found = {item["tool"]: item for item in report["tools"]}
    mine = found["opencode"]
    assert (found["codex"]["requests"], mine["requests"], mine["status"], mine["money"]) == (1, 2, "ok", None)
    assert [mine[name] for name in ("new_input", "cache_read", "cache_write", "output", "reasoning_in_output")] == [
        _known(20, 1), _known(300, 1), _known(10, 1), _known(12, 1), _known(5, 1)]
    assert (mine["not_reconciled"], report["coverage"]["repeated_records"]) == (0, 1)
    assert found["antigravity"]["status"] == "no_data"
    text = _text(report)
    assert "OpenCode, all of it" in text and "ws, opencode, m-1" in text
    assert "Antigravity: no model request was captured." in text
    assert {item["tool"]: item["requests"] for item in desk.ask("2026-12-20T08:05:00.000000Z")["tools"]} == {
        "codex": 0, "claude-code": 0, "opencode": 1, "antigravity": 0}


def test_two_records_that_differ_in_the_reasoning_say_nothing(desk: Desk) -> None:
    desk.put(_opencode(1), harness_id="opencode")
    desk.put(_opencode(1, reasoning_output_tokens=4), harness_id="opencode")
    [mine] = [item for item in desk.ask()["tools"] if item["tool"] == "opencode"]
    assert {mine[name]["known_total"] for name in ("new_input", "output", "reasoning_in_output")} == {None}


# --- Antigravity ------------------------------------------------------------------------------------------------------


only_antigravity = pytest.mark.parametrize("tool", ["antigravity"], indirect=True)


class Transcript:
    """The file of one session as agy 1.6.7 writes it."""

    def __init__(self, tool: Tool) -> None:
        self.tool, self.lines = tool, list[Any]()
        self.path = tool.repo.parent / "brain" / SESSION / ".system_generated" / "logs" / "transcript_full.jsonl"
        self.path.parent.mkdir(parents=True)

    def add(self, kind: str, **more: Any) -> None:
        number = len(self.lines)
        self.lines.append({"step_index": number, "source": "MODEL", "type": kind, "status": "DONE",
                           "created_at": f"2027-01-01T12:00:{number:02}Z", **more})

    def turn(self, answers: int) -> None:
        self.add("USER_INPUT", content="private words")
        self.add("SYSTEM_MESSAGE", content="private words")
        for number in range(answers):
            if number:
                self.add("GENERIC", content="private words")
            self.add("PLANNER_RESPONSE", model="gemini-4-hydrogen-low", input_tokens=20, cache_read_tokens=300,
                     output_tokens=12, response_id=f"r{len(self.lines)}", tool_calls=[])

    def stop(self, **changed: Any) -> dict[str, Any]:
        """What the newest record says, after a Stop."""
        self.path.write_text("".join(
            (line if isinstance(line, str) else json.dumps(line)) + "\n" for line in self.lines), encoding="utf-8")
        self.tool.hook({"hookEventName": "Stop", "conversationId": SESSION, "rootConversationId": SESSION,
                        "cwd": str(self.tool.repo), "lastUserInput": "private words", "executionNum": 0,
                        "transcriptPath": str(self.path), "terminationReason": "NO_TOOL_CALL", **changed})
        record = self.tool.stored()[-1]
        assert record.kind == "model_request" and "private words" not in json.dumps(record.to_dict())
        return dict(record.source_metadata)


@only_antigravity
def test_a_stop_stores_the_requests_of_the_last_two_turns(tool: Tool) -> None:
    host = Transcript(tool)
    host.turn(2)
    first = host.stop()
    assert (len(first["requests"]), first["incomplete"]) == (2, None)
    one = first["requests"][0]
    assert [one[name] for name in NAMES] == [20, 300, None, 12, None]
    assert (one["model"], one["thread_kind"], one["at"]) == (
        "gemini-4-hydrogen-low", "main", "2027-01-01T12:00:02.000000Z")
    host.turn(1)  # its Stop did not run
    host.turn(3)
    last = host.stop(rootConversationId="another")
    assert (len(last["requests"]), last["incomplete"]) == (4, None)
    assert {item["thread_kind"] for item in last["requests"]} == {"subagent"}
    assert not {item["usage_ref"] for item in first["requests"]} & {item["usage_ref"] for item in last["requests"]}


@only_antigravity
def test_no_raw_session_id_hides_in_the_name_of_a_model(tool: Tool) -> None:
    root = "aaaaaaaa-0000-4000-8000-aaaaaaaaaaaa"  # not random enough for the privacy filter to hide it by itself
    host = Transcript(tool)
    host.turn(1)
    host.lines[-1]["model"] = f"gemini-{root}"
    assert [item["model"] for item in host.stop(rootConversationId="another")["requests"]] == [f"gemini-{root}"]
    assert [item["model"] for item in host.stop(rootConversationId=root)["requests"]] == ["unknown"]


@only_antigravity
@pytest.mark.parametrize("root", ["input", "usage", "main"])
def test_hiding_an_id_leaves_the_numbers_alone(tool: Tool, root: str) -> None:
    host = Transcript(tool)
    host.turn(1)
    [request] = host.stop(rootConversationId=root)["requests"]  # one Stop: a second would be taken for a repeat
    assert request["thread_kind"] == "subagent" and request["usage_ref"].startswith("sha256:")
    assert None not in (request["input_tokens"], request["cache_read_input_tokens"], request["output_tokens"])


@only_opencode
def test_no_raw_session_id_of_opencode_hides_in_the_name_of_a_model(tool: Tool) -> None:
    tool.hook(_step(tool.repo, parentID="parent-123", model={"id": "gemini-parent-123"}))
    [record] = tool.stored()
    assert (record.source_metadata["model"], record.source_metadata["thread_kind"]) == ("unknown", "subagent")


_REFUSING = """
import plugin from "./super-brain.mjs"
const pending = new Promise(() => setInterval(() => {}, 1000))
process.on("unhandledRejection", () => process.exit(3))
const before = Date.now()
await plugin.setup({
  location: { directory: "/repo" }, tool: { hook: () => pending }, session: { hook: () => pending },
  event: { subscribe: async () => { throw new Error("refused") } } })
if (Date.now() - before > 1900) process.exit(4)
await new Promise((done) => setTimeout(done, 20))
process.exit(0)
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_version_that_never_answers_or_refuses_does_not_stop_opencode(trusted_tmp: Path) -> None:
    (trusted_tmp / "driver.mjs").write_text(_REFUSING, encoding="utf-8")
    text = opencode_plugin_text(["no-such-program"]).replace("LIMIT_MS = 8000", "LIMIT_MS = 1000")
    (trusted_tmp / "super-brain.mjs").write_text(text, encoding="utf-8")
    subprocess.run(["node", "driver.mjs"], cwd=trusted_tmp, check=True, timeout=60)


@only_antigravity
@pytest.mark.parametrize("damage", ["cut line", "no answer yet", "gap", "no number", "no time", "no input"])
def test_a_transcript_that_may_lack_something_is_said_to_be_incomplete(tool: Tool, damage: str) -> None:
    host = Transcript(tool)
    host.turn(2)
    if damage == "cut line":
        host.lines.append('{"step_index": 5, "input_to')
    elif damage == "no answer yet":
        host.add("GENERIC")
    elif damage == "gap":
        del host.lines[3]
    elif damage == "no input":
        del host.lines[2]["input_tokens"]  # the first of the two: its other numbers stay
    else:
        host.lines[-1]["output_tokens" if damage == "no number" else "created_at"] = None
    found = host.stop()
    assert (len(found["requests"]), found["incomplete"]) == (2, "not_proven")


@only_antigravity
def test_a_request_keeps_its_name_when_the_response_gets_an_id(tool: Tool) -> None:
    host = Transcript(tool)
    host.turn(1)
    del host.lines[-1]["response_id"]
    [early] = host.stop()["requests"]
    host.lines[-1]["response_id"] = "r1"
    host.turn(1)
    found = host.stop()["requests"]
    assert found[0] == early and found[1]["usage_ref"] != early["usage_ref"]


@only_antigravity
@pytest.mark.parametrize("place", [None, float, str, lambda _place: 2**60])
def test_answers_without_a_place_are_not_taken_for_one_request(
    tool: Tool, place: Callable[[int], object] | None
) -> None:
    host = Transcript(tool)
    host.turn(3)
    for line in host.lines[2], host.lines[4]:
        if place is None:
            del line["step_index"]
        else:
            line["step_index"] = place(line["step_index"])
    found = host.stop()
    assert (len(found["requests"]), found["incomplete"]) == (1, "not_proven")


@only_antigravity
@pytest.mark.parametrize("kind", [None, "SYSTEM_MESSAGE", "USER_INPUT"])
def test_a_transcript_without_an_answer_is_incomplete(tool: Tool, kind: str | None) -> None:
    host = Transcript(tool)
    if kind is not None:
        host.add(kind)
    found = host.stop()
    assert (found["requests"], found["incomplete"]) == ([], "not_proven")


@only_antigravity
@pytest.mark.parametrize("path", [None, "transcript.jsonl", "/nowhere/else.jsonl"])
def test_a_file_that_is_not_of_this_session_is_not_read(tool: Tool, path: str | None) -> None:
    found = Transcript(tool).stop(transcriptPath=path)
    assert (found["requests"], found["incomplete"]) == ([], "file_unreadable")


@only_antigravity
def test_a_long_transcript_is_read_from_its_end(tool: Tool, monkeypatch: pytest.MonkeyPatch) -> None:
    host = Transcript(tool)
    for _ in range(4):
        host.turn(2)
    monkeypatch.setattr(agent_usage, "MAIN_BYTES", 3_200)
    assert [len(host.stop()["requests"]), host.stop()["incomplete"]] == [4, None]
    monkeypatch.setattr(agent_usage, "MAIN_BYTES", 900)
    assert host.stop()["incomplete"] == "over_limit"


def test_a_brain_and_a_command_line_from_before_sp7_still_understand_each_other(desk: Desk) -> None:
    desk.claude(incomplete="file_unreadable", minute=1)
    desk.put({"requests": [], "incomplete": "not_proven"}, harness_id="antigravity", minute=2)
    part = _call(desk.bureau, COST_PATH, {})
    assert (part["incomplete"], part["incomplete_last_at"]) == (1, "2026-12-20T08:01:00.000000Z")
    del part["incomplete_by_tool"]
    report = collect_cost_report(lambda _path, _body: part, None)
    assert [item["incomplete_records"] for item in report["tools"]] == [0, 1, 0, 0]
    part |= {"incomplete": 0, "incomplete_last_at": None}
    assert collect_cost_report(lambda _path, _body: part, None)["coverage"]["incomplete_last_at"] is None


def test_the_report_counts_a_request_of_antigravity_once(desk: Desk) -> None:
    def one(name: int) -> dict[str, Any]:
        return _opencode(name, reasoning_output_tokens=None, cache_creation_input_tokens=None,
                         at=f"2026-12-20T08:0{name}:00Z")

    desk.put({"requests": [one(1)], "incomplete": None}, harness_id="antigravity")
    desk.put({"requests": [one(1), one(2)], "incomplete": "not_proven"}, harness_id="antigravity")
    report = desk.ask()
    mine = report["tools"][3]
    assert (mine["tool"], mine["requests"], mine["incomplete_records"]) == ("antigravity", 2, 1)
    assert [mine[name] for name in ("new_input", "cache_read", "output")] == [_known(40), _known(600), _known(24)]
    assert mine["cache_write"] == mine["reasoning_in_output"] == {"known_total": None, "unknown_requests": 2}
    assert report["tools"][1]["incomplete_records"] == 0 and report["coverage"]["repeated_records"] == 1
