"""SP7 step 5: the token numbers of OpenCode's model requests, from the plugin to ``brain report cost``."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness_config.opencode_plugin import opencode_plugin_text
from tests.integration.test_agent_capture import SESSION, Tool
from tests.integration.test_agent_capture import tool as tool  # the fixture
from tests.integration.test_claude_cost_report import Desk
from tests.integration.test_claude_cost_report import desk as desk  # the fixture
from tests.integration.test_cost_report import _known, _text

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
async function* subscribe() {
  yield at("e0", "session.step.started", { assistantMessageID: "a", model })
  yield at("e1", "session.step.ended", { assistantMessageID: "a", tokens, text: "private" })
  yield at("e2", "session.usage.updated", { tokens })
  yield { id: "e3", type: "session.step.ended" }
  yield at("e4", "session.step.failed", { assistantMessageID: "b", sessionID: "child" })
  yield at("e5", "session.step.ended", { assistantMessageID: "c", sessionID: "gone", tokens })
}
const session = { get: async ({ sessionID }) => {
  if (sessionID === "gone") throw new Error("no such session")
  return sessionID === "child" ? { parentID: "s" } : {}
} }
const ctx = { location: { directory: "/repo" }, tool: { hook: async () => {} }, event: { subscribe }, session }
await plugin.setup(ctx)
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_plugin_sends_the_numbers_of_each_step(trusted_tmp: Path) -> None:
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
    assert [g["event"] for g in got] == [
        {"id": "e1", "sessionID": "s", "model": {"id": "m-1", "providerID": "p"}, "parentID": None,
         "tokens": {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4, "write": 5}}},
        {"id": "e4", "sessionID": "child", "parentID": "s"},
        {"id": "e5", "sessionID": "gone", "tokens": got[0]["event"]["tokens"]},
    ]
    assert "private" not in text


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
