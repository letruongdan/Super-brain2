"""An agent that calls a tool wrongly must be able to call it rightly from what it can read."""

from __future__ import annotations

import io
import json
from typing import Any, cast

import jsonschema
import pytest

from superbrain.core import _wire_hint
from superbrain.core._wire_hint import describe_refused_call
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import Principal
from superbrain.core.wire import load_catalog, make_error_envelope, normalize_call
from superbrain.mcp.stdio import run_stdio

_KEY = "k" * 16
_READ_BY_CODEX = 850  # characters of a description that Codex was seen to read before calling (2026-12-24)


def _refused(tool: str, arguments: dict[str, Any], code: ErrorCode = ErrorCode.INVALID_INPUT) -> dict[str, Any]:
    frames: list[dict[str, Any]] = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}},
    ]
    out = io.BytesIO()

    def call(_tool: str, _arguments: dict[str, Any]) -> Any:
        return make_error_envelope(BrainError(code, "invalid input"))

    assert run_stdio(io.BytesIO(b"".join(json.dumps(frame).encode() + b"\n" for frame in frames)), out, call) == 0
    result = json.loads(out.getvalue().splitlines()[-1])["result"]
    assert isinstance(result, dict)
    return result


def test_the_call_codex_made_is_answered_with_what_was_wrong() -> None:
    result = _refused("prepare_task", {"mode": "discover", "task": "run one test"})

    error = result["structuredContent"]["error"]
    assert result["isError"] is True and error["code"] == "invalid_input"
    assert "schema_version is missing" in error["hint"]
    assert "task is not a field here" in error["hint"]
    assert "run one test" not in error["hint"]
    # Codex reads structuredContent and drops the text; other hosts read the text
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    jsonschema.validate(result["structuredContent"], load_catalog().tools["prepare_task"].output_schema)


def test_no_hint_without_something_to_say() -> None:
    good = {"schema_version": "2.0", "description": "x", "idempotency_key": _KEY}
    assert "hint" not in _refused("prepare_task", good)["structuredContent"]["error"]
    assert "hint" not in _refused("prepare_task", {}, ErrorCode.NOT_FOUND)["structuredContent"]["error"]


def test_a_handoff_that_was_not_found_says_whose_task_id_to_send() -> None:
    """A session sent the task_id of its own task and was only told ``not found`` (2026-12-25)."""
    call = {"schema_version": "2.0", "workspace_id": "w", "task_id": "mine", "kind": "handoff", "artifact_id": "a",
            "revision": 1, "level": "L1", "idempotency_key": _KEY}
    result = _refused("get_artifact", call, ErrorCode.NOT_FOUND)
    assert "not that of your own task" in result["structuredContent"]["error"]["hint"]
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    jsonschema.validate(result["structuredContent"], load_catalog().tools["get_artifact"].output_schema)
    unnamed = {name: value for name, value in call.items() if name != "kind"}
    assert "hint" in _refused("get_artifact", unnamed, ErrorCode.NOT_FOUND)["structuredContent"]["error"]
    for other in ({**call, "kind": "lesson"}, {**call, "kind": "skill"}, {**unnamed, "skill_ref": {}}):
        assert "hint" not in _refused("get_artifact", other, ErrorCode.NOT_FOUND)["structuredContent"]["error"]


_EPISODE: dict[str, Any] = {
    "schema_version": "2.0", "task_id": "t1", "session_id": "s1", "evidence": [], "idempotency_key": _KEY,
}


@pytest.mark.parametrize(
    ("tool", "arguments", "said"),
    [
        ("prepare_task", {"schema_version": "2.0", "description": "x"}, "idempotency_key is missing"),
        ("prepare_task", {"schema_version": "2", "description": "x", "idempotency_key": _KEY},
         'schema_version must be "2.0"'),
        ("prepare_task", {"schema_version": "2.0", "mode": "start"}, "mode must be one of work, discover"),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "note", "level": "L1",
                          "idempotency_key": _KEY},
         "kind must be one of handoff, lesson, continuity, context, gate, skill"),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "level": "L1",
                          "idempotency_key": _KEY},
         "either artifact_id is missing, revision is missing, or skill_ref is missing"),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "skill", "level": "L1",
                          "idempotency_key": _KEY}, "skill_ref is missing"),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "lesson", "level": "L1",
                          "idempotency_key": _KEY}, "artifact_id is missing; revision is missing"),
        ("prepare_task", {"schema_version": "2.0", "description": "x", "idempotency_key": "short"},
         "idempotency_key needs at least 16 characters"),
        ("prepare_task", {"schema_version": "2.0", "description": "x", "idempotency_key": _KEY,
                          "resume_ref": {"artifact_id": "a", "revision": 1, "handoff_revision": 1,
                                         "fence": {"restore_epoch": 0, "writer_generation": 0}}},
         "task_id is missing (resume_ref needs it)"),
        ("prepare_task", {"schema_version": "2.0", "mode": "discover", "workspace_id": "w"}, "checkout_id is missing"),
        ("prepare_task", {"schema_version": "2.0", "mode": "discover", "description": "x"},
         "description is not a field here"),
        ("get_health", {"schema_version": "2.0", "deep": False, "idempotency_key": _KEY},
         "idempotency_key may not be sent in this form of the call"),
        ("submit_episode", {**_EPISODE, "handoff": {"working_goal": "g"}, "base_revision": 0, "skill_pin": {},
                            "fence": {"restore_epoch": 0, "writer_generation": 0}}, "skill_pin"),
        ("submit_episode", {**_EPISODE, "evidence": "ran it"}, "evidence must be of type array"),
        ("submit_episode", {**_EPISODE, "evidence": [{"kind": "test"}]}, "evidence[0].data is missing"),
        ("submit_episode", {**_EPISODE, "evidence": [{"kind": "a b", "data": {}}]}, "evidence[0].kind must match"),
        ("submit_episode", {**_EPISODE, "evidence": [{"kind": "a", "data": {"verified": True}}]},
         "evidence[0].data.verified may not be sent"),
        ("submit_episode", {**_EPISODE, "candidate_lesson": {"title": "t", "content": "c", "kind": "fix"}},
         "candidate_lesson.kind must be one of bugfix"),
        ("submit_episode", {**_EPISODE, "handoff": {"working_goal": "g"}}, "base_revision is missing"),
        ("submit_episode", {**_EPISODE, "handoff": {}}, "handoff may not be empty"),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "lesson",
                          "artifact_id": "a", "revision": 0, "level": "L1", "idempotency_key": _KEY},
         "revision is out of range"),
        ("record_outcome", {"schema_version": "2.0", "workspace_id": "w", "delivery_id": "d", "outcome": "verified",
                            "idempotency_key": _KEY}, "outcome must be one of success"),
    ],
)
def test_the_hint_names_the_field(tool: str, arguments: dict[str, Any], said: str) -> None:
    assert said in (describe_refused_call(tool, arguments) or "")


def test_a_hint_is_short_and_leaves_values_out() -> None:
    many = {**_EPISODE, "evidence": [{"kind": "x y"}] * 1000, "n" * 5000: "value-of-a-secret"}
    hint = describe_refused_call("submit_episode", many) or ""
    assert "evidence[0].data is missing" in hint and len(hint) <= 1_200
    assert "value-of-a-secret" not in hint and "n" * 100 not in hint


_CODEX_SCHEMA_BYTES = 5_000  # over this Codex drops ``$defs`` before its model reads the schema


@pytest.mark.parametrize("tool", sorted(load_catalog().tools))
def test_the_schema_an_agent_reads_shows_every_field_at_the_top(tool: str) -> None:
    """Codex showed ``args: unknown`` for a schema that was only ``oneOf`` over ``$ref`` (2026-12-24)."""
    spec = load_catalog().tools[tool]
    shown = cast(dict[str, Any], spec.to_mcp_tool()["inputSchema"])
    jsonschema.Draft202012Validator.check_schema(shown)
    assert not {"oneOf", "anyOf", "allOf", "if"} & set(shown)

    full = cast(dict[str, Any], spec.input_schema)
    defs = full.get("$defs", {})
    forms = [full] if "properties" in full else [
        defs[form["$ref"].removeprefix("#/$defs/")] for form in full["oneOf"]
    ]
    server = {"principal_id", "owner_id", "harness_id", "machine_id"}
    assert set(shown["properties"]) == set().union(*(form["properties"] for form in forms)) - server
    assert set(shown["required"]) == set.intersection(*(set(form["required"]) for form in forms))
    without_defs = {key: value for key, value in shown.items() if key != "$defs"}
    assert len(json.dumps(without_defs, separators=(",", ":"))) <= _CODEX_SCHEMA_BYTES
    whole = {name for name, field in shown["properties"].items() if "$ref" not in json.dumps(field)}
    assert {"schema_version", "task_id", "workspace_id", "idempotency_key", "candidate_lesson"} & set(
        shown["properties"]
    ) <= whole


@pytest.mark.parametrize(
    ("tool", "field", "example", "asked"),
    [
        ("prepare_task", "description", "then the same in English if it was not in English>",
         "If they are not in English, repeat them in English: "),
        ("search_knowledge", "query", "also in English if they are not>",
         "If they are not in English, add the same words in English: "),
    ],
)
def test_agents_are_asked_to_repeat_the_text_in_english(tool: str, field: str, example: str, asked: str) -> None:
    """Skills are found by shared words and most are described in English: of 30 requests in Vietnamese, 9 found the
    right skill, against 18 for the same requests in English (SP5 step 6)."""
    shown = cast(dict[str, Any], load_catalog().tools[tool].to_mcp_tool())
    assert example in shown["description"]
    assert asked in shown["inputSchema"]["properties"][field]["description"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("prepare_task", {"schema_version": "2.0", "mode": "discover", "task_id": "t"}),
        ("prepare_task", {"schema_version": "2.0", "description": "x", "idempotency_key": _KEY}),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "skill", "level": "L2",
                          "skill_ref": {"skill_id": "a", "revision_epoch": 0, "revision": 1,
                                        "digest": "sha256:" + "0" * 64}, "idempotency_key": _KEY}),
        ("get_artifact", {"schema_version": "2.0", "workspace_id": "w", "task_id": "t", "kind": "lesson", "level": "L0",
                          "artifact_id": "a", "revision": 1, "idempotency_key": _KEY}),
        ("submit_episode", {"schema_version": "2.0", "task_id": "t", "session_id": "s", "idempotency_key": _KEY,
                            "evidence": [{"kind": "k", "data": {"a": [1, {"b": None}]}}], "base_revision": 0,
                            "fence": {"restore_epoch": 0, "writer_generation": 0},
                            "handoff": {"working_goal": "g", "task_state": "done"}}),
        ("get_health", {"schema_version": "2.0", "deep": True, "idempotency_key": _KEY}),
    ],
)
def test_the_schema_an_agent_reads_takes_what_the_daemon_takes(tool: str, arguments: dict[str, Any]) -> None:
    spec = load_catalog().tools[tool]
    jsonschema.validate(arguments, spec.input_schema)
    jsonschema.validate(arguments, cast(dict[str, Any], spec.to_mcp_tool()["inputSchema"]))


@pytest.mark.parametrize(
    "data", [{"v": [[0] * 1000] * 300}, {str(n): n for n in range(100_000)}, {"v": [{"x": [0] * 50}] * 5000}],
    ids=["nested", "wide", "objects"],
)
def test_a_large_call_is_explained_without_reading_all_of_it(data: dict[str, Any]) -> None:
    looked = 0

    class Counted(_wire_hint._Checker):
        def problems(self, *args: Any, **kwargs: Any) -> list[str]:
            nonlocal looked
            looked += 1
            return super().problems(*args, **kwargs)

    large = {**_EPISODE, "evidence": [{"kind": "a", "data": data}]}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_wire_hint, "_Checker", Counted)
        assert "bad is not a field here" in (describe_refused_call("submit_episode", {**large, "bad": 1}) or "")
        assert describe_refused_call("submit_episode", large) is None
    assert looked <= 25_000


@pytest.mark.parametrize("tool", sorted(load_catalog().tools))
def test_each_description_opens_with_a_call_that_works(tool: str) -> None:
    """The examples are run through the real argument check, with ``<...>`` filled in."""
    spec = load_catalog().tools[tool]
    text = spec.description
    assert len(text) <= _READ_BY_CODEX
    decoder, examples, at = json.JSONDecoder(), [], text.find('{"schema_version"')
    while at >= 0:
        example, end = decoder.raw_decode(text, at)
        examples.append(example)
        at = text.find('{"schema_version"', end)
    assert examples
    for example in examples:
        filled = {name: _fill(name, value) for name, value in example.items()}
        assert describe_refused_call(tool, filled) is None
        if tool == "prepare_task":
            filled["workspace_hint"] = "demo"  # the client profile adds it
        normalize_call(tool, filled, Principal("p", "o", "codex", "m"), selected_scope=None)


def test_the_handoff_in_the_description_works() -> None:
    text = load_catalog().tools["submit_episode"].description
    extra = json.loads("{" + text[text.index('"handoff":'):text.index(", with the numbers")] + "}")
    call = {**_EPISODE, **{name: _fill(name, value) for name, value in extra.items()}}
    assert describe_refused_call("submit_episode", call) is None
    normalize_call("submit_episode", call, Principal("p", "o", "codex", "m"), selected_scope=None)


def _fill(name: str, value: Any) -> Any:
    if isinstance(value, str) and value.startswith("<"):
        return _KEY if name == "idempotency_key" else "some-id"
    if isinstance(value, dict):
        return {key: _fill(key, item) for key, item in value.items()}
    return [_fill(name, item) for item in value] if isinstance(value, list) else value
