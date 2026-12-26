"""SP6 step 3: the numbers of Claude Code's model requests, from the transcript through the ``Stop`` hook to the store.

Requirement source: docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md (1 to 4, 7, 10). All data is made up.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from superbrain.adapters.harness import claude_usage
from superbrain.adapters.harness.claude_code import CLAUDE_EVENT_KIND_MAP
from superbrain.adapters.harness.claude_usage import AGENT_BYTES, MAIN_BYTES, MAX_REQUESTS, read_turn_requests
from superbrain.adapters.os import os_adapters
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition import hook_entry
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.hook_session import declared_session_id, hook_session_ref
from superbrain.core.kernel import FilterPolicy
from tests.integration.test_lesson_store import _rig
from tests.integration.test_model_request_capture import _queued, _send, _stamp
from tests.integration.test_session_linking import Session
from tests.integration.test_session_report import RED, _ask, _call, _change, _worked
from tests.integration.test_usage_report import REPORT

RAW = "0c9e6c1e-7f0a-4a52-9d57-2f6a3f1f7c22"
OTHER = "7d1c2b3a-0f0e-4d4c-8b8a-998877665511"
ONE, TWO, THREE = (f"{n}a5b7c9d-1111-4222-8333-444455556666" for n in "123")
T0 = dt.datetime(2026, 12, 26, tzinfo=dt.UTC)
NUMBERS = {
    "input_tokens": 2, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 10, "output_tokens": 7,
    "ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10,
}
Line = dict[str, Any]


def _at(second: float) -> str:
    return (T0 + dt.timedelta(seconds=second)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _prompt(prompt: str, second: float = 0) -> Line:
    return {"type": "user", "promptId": prompt, "sessionId": RAW, "timestamp": _at(second),
            "message": {"role": "user", "content": "prompt-secret"}}


def _asked(
    name: str, second: float = 1, *, usage: object = None, model: object = "claude-opus-5-6", **more: Any
) -> Line:
    numbers = {
        "input_tokens": 2, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 100, "output_tokens": 7,
        "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 10}, "service_tier": "secret",
    }
    changed = {**numbers, **usage} if isinstance(usage, dict) else numbers
    message = {"model": model, "content": [{"text": "answer-secret"}], "usage": changed}
    return {"type": "assistant", "requestId": f"req_{name}", "sessionId": RAW, "timestamp": _at(second),
            "cwd": "secret", "message": message, **more}


def _text(lines: list[Line]) -> bytes:
    return b"".join(json.dumps(line).encode() + b"\n" for line in lines)


def _ref(name: str) -> str:
    return digest_bytes(canonical_json(["claude-code", f"req_{name}"]))


class Host:
    """One Claude Code session with its transcript and the files of its agents."""

    def __init__(self, base: Path) -> None:
        self.base, self.transcript = base, base / "home" / f"{RAW}.jsonl"
        self.transcript.parent.mkdir()

    def write(self, *lines: Line, tail: bytes = b"") -> None:
        self.transcript.write_bytes(_text(list(lines)) + tail)

    def agent(self, name: str, *lines: Line, changed: float = 5, raw: bytes | None = None) -> Path:
        path = self.transcript.with_suffix("") / "subagents" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_text(list(lines)) if raw is None else raw)
        when = (T0 + dt.timedelta(seconds=changed)).timestamp()
        os.utime(path, (when, when))
        return path

    def body(self, prompt: str | None = TWO, **changed: Any) -> dict[str, Any]:
        return {
            "session_id": RAW, "transcript_path": str(self.transcript), "cwd": str(self.base / "chk"),
            "prompt_id": prompt, "permission_mode": "default", "hook_event_name": "Stop", "stop_hook_active": False,
            "last_assistant_message": "last-secret", "background_tasks": [{"name": "task-secret"}],
            "session_crons": ["cron-secret"], **changed,
        }

    def stop(self, prompt: str | None = TWO, *, drop: tuple[str, ...] = (), **changed: Any) -> None:
        sent = {key: value for key, value in self.body(prompt, **changed).items() if key not in drop}
        printed: list[bytes] = []
        assert hook_entry.run_hook(
            json.dumps(sent).encode(), outbox_dir=self.base / "outbox", log_path=self.base / "log" / "hook.log",
            default_harness_id="claude-code", checkout_root=self.base / "chk", producer_stream="hook-one",
            cap_ns=20_000_000_000, answer=printed.append,
        ) == 0
        assert printed == []

    def records(self) -> list[dict[str, Any]]:
        return _queued(self.base)

    def facts(self, prompt: str | None = TWO, **changed: Any) -> tuple[dict[str, dict[str, Any]], str | None]:
        """What one ``Stop`` stored: the requests by their reference, and the word for what is missing."""
        before = len(self.records())
        self.stop(prompt, **changed)
        [record] = self.records()[before:]
        assert (record["kind"], record["harness_id"]) == ("model_request", "claude-code")
        found = record["source_metadata"]
        assert set(found) - {"config_digest"} == {"requests", "incomplete"}
        by_ref = {item["usage_ref"]: item for item in found["requests"]}
        assert len(by_ref) == len(found["requests"])
        return by_ref, found["incomplete"]

    def names(self, *expected: str, prompt: str | None = TWO, incomplete: str | None = None) -> None:
        found, word = self.facts(prompt)
        assert (set(found), word) == ({_ref(name) for name in expected}, incomplete)


@pytest.fixture
def host(trusted_tmp: Path) -> Host:
    (trusted_tmp / "chk").mkdir()
    return Host(trusted_tmp)


def test_the_two_last_turns_are_stored_in_exactly_this_form(host: Host) -> None:
    host.write(
        _prompt(ONE, 0), _asked("old", 1), _prompt(TWO, 10), {"type": "attachment", "promptId": TWO}, _asked("a", 11),
        _asked("a", 12), {"type": "system"}, {"type": "summary", "summary": "x"}, _asked("b", 13), _prompt(THREE, 20),
        _asked("c", 21, model="claude-opus-5-6[1m]"),
    )
    host.stop(THREE)
    [record] = host.records()
    found = record["source_metadata"]
    found.pop("config_digest", None)
    assert found == {"incomplete": None, "requests": [
        {"usage_ref": _ref(name), "at": _at(second), "model": "claude-opus-5-6", "thread_kind": "main", **NUMBERS}
        for name, second in (("a", 11), ("b", 13), ("c", 21))
    ]}
    assert record["session_ref"] == hook_session_ref("claude-code", host.base / "chk", RAW)


def test_an_earlier_turn_makes_up_for_a_lost_stop(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), _asked("b", 11))
    host.names("a", "b")
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), _asked("b", 11), _prompt(THREE, 20), _asked("c", 21))
    host.names("b", "c", prompt=THREE)


def test_the_first_turn_of_a_session_is_complete(host: Host) -> None:
    host.write({"type": "summary"}, _prompt(ONE), _asked("a"))
    host.names("a", prompt=ONE)


# --- copied lines -----------------------------------------------------------------------------------------------------


def test_only_a_line_marked_as_of_another_session_is_left_out(host: Host) -> None:
    host.write(
        _prompt(ONE), _asked("copied", requestSessionId=OTHER), _asked("own", requestSessionId=RAW),
        _asked("unmarked"), _prompt(TWO, 10), _asked("new", 11),
    )
    host.agent("agent-1.jsonl", _asked("agent-copied", requestSessionId=OTHER), _asked("agent-own"))
    host.names("own", "unmarked", "new", "agent-own")


# --- records and their keys -------------------------------------------------------------------------------------------


def test_two_turns_that_fail_alike_are_two_records_and_a_repeat_is_one(host: Host) -> None:
    for prompt in (ONE, TWO, TWO):  # there is no transcript
        host.stop(prompt)
    found = host.records()
    assert [item["source_metadata"]["incomplete"] for item in found] == ["file_unreadable"] * 2
    host.stop(None)
    host.stop(None, drop=("prompt_id",))
    assert len(host.records()) == 3  # without a prompt id equal failures cannot be told apart


def test_a_second_stop_of_a_turn_adds_what_is_new(host: Host) -> None:
    lines = [_prompt(TWO), _asked("a")]
    host.write(*lines)
    host.stop()
    host.stop()
    host.write(*lines, _asked("b", 2))
    host.stop()
    assert [[item["usage_ref"] for item in record["source_metadata"]["requests"]] for record in host.records()] == [
        [_ref("a")], [_ref("a"), _ref("b")]]


# --- sub-agents -------------------------------------------------------------------------------------------------------


def test_agents_are_found_in_sub_folders_and_by_the_time_they_changed(host: Host) -> None:
    host.write(_prompt(ONE, 0), _asked("m0"), _prompt(TWO, 10), _asked("m1", 11), _prompt(THREE, 20), _asked("m2", 21))
    host.agent("agent-1.jsonl", _asked("top", 12), changed=12)
    host.agent("workflows/wf_1/agent-2.jsonl", _asked("deep", 22), changed=22)
    host.agent("agent-3.jsonl", _asked("at-the-start", 10), changed=10)
    host.agent("agent-4.jsonl", _asked("too-old", 9), changed=9)
    host.agent("journal.jsonl", _asked("no-agent", 12), changed=12)
    found, word = host.facts(THREE)
    assert word is None
    assert {ref: item["thread_kind"] for ref, item in found.items()} == {
        _ref("m1"): "main", _ref("m2"): "main", _ref("top"): "subagent", _ref("deep"): "subagent",
        _ref("at-the-start"): "subagent",
    }


@pytest.mark.parametrize("extra", [0, 1])
def test_agent_files_are_read_newest_first_up_to_the_limit(host: Host, extra: int) -> None:
    host.write(_prompt(TWO), _asked("m"))
    small, last = _text([_asked("new", 8)]), _text([_asked("tail", 3)])
    first = _text([_asked("head", 2)])
    filler = AGENT_BYTES + extra - len(small) - len(last) - len(first) - 2
    host.agent("agent-new.jsonl", raw=small, changed=8)
    host.agent("agent-big.jsonl", raw=first + b'"' + b"x" * (filler - 1) + b'"\n' + last, changed=3)
    found, word = host.facts()
    # the filler is no object, so the whole file also reports a broken line; the limit is named first
    assert word == ("over_limit" if extra else "line_broken")
    assert set(found) == {_ref(name) for name in ("m", "new", "tail", *(() if extra else ("head",)))}


def test_agents_past_the_limit_are_not_opened(host: Host) -> None:
    host.write(_prompt(TWO), _asked("m"))
    line = _text([_asked("big", 8)])
    host.agent("agent-big.jsonl", raw=line + b"\n" * (AGENT_BYTES - len(line)), changed=8)
    host.names("m", "big")
    host.agent("agent-old.jsonl", _asked("old", 3), changed=3)
    host.names("m", "big", incomplete="over_limit")


# --- limits of the session file ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("extra", [0, 1])
def test_the_session_file_is_read_up_to_its_limit(host: Host, extra: int) -> None:
    head, rest = _text([_prompt(ONE)]), _text([_asked("a"), _prompt(TWO, 10), _asked("b", 11)])
    host.transcript.write_bytes(head + b"\n" * (MAIN_BYTES + extra - len(head) - len(rest)) + rest)
    host.names("a", "b", incomplete="over_limit" if extra else None)


@pytest.mark.parametrize(("turns", "names", "word"), [
    ([ONE, TWO, THREE], ("r1", "r2"), None),  # a third turn in front shows that the one before is whole
    ([TWO, THREE], ("early", "r0", "r1"), "over_limit"),  # the start of the turn before may be cut off
    ([THREE], ("early", "r0"), "over_limit"),  # the start of this turn is cut off
])
def test_a_turn_whose_start_may_be_cut_off_is_said_to_be_incomplete(
    host: Host, turns: list[str], names: tuple[str, ...], word: str | None
) -> None:
    lines = [_asked("early", 0)]
    for number, turn in enumerate(turns):
        lines += [_prompt(turn, 10 * number), _asked(f"r{number}", 10 * number + 1)]
    host.transcript.write_bytes(b"x" * (MAIN_BYTES + 5) + b"\n" + _text(lines))
    host.names(*names, prompt=THREE, incomplete=word)


@pytest.mark.parametrize("count", [MAX_REQUESTS, MAX_REQUESTS + 1])
def test_the_newest_requests_are_kept_up_to_the_limit(trusted_tmp: Path, count: int) -> None:
    with _rig(trusted_tmp) as rig:
        host, session = Host(trusted_tmp), Session(rig, trusted_tmp)
        host.write(_prompt(TWO), *[_asked(f"n{number}", 1 + number) for number in range(count)])
        started = time.monotonic()
        host.stop()
        assert time.monotonic() - started < 10
        session.deliver()
        [(metadata,)] = rig.rows("SELECT source_metadata_json FROM capture_events")
        found = json.loads(metadata)
        assert [item["usage_ref"] for item in found["requests"]] == [
            _ref(f"n{number}") for number in range(count - MAX_REQUESTS, count)]
        assert found["incomplete"] == ("over_limit" if count > MAX_REQUESTS else None)
        assert all(item["output_tokens"] == 7 for item in found["requests"])


def _read(host: Host, ticks: list[int], deadline: int) -> tuple[set[object], str | None]:
    """Read with a clock that shows ``ticks`` one after the other, then stays."""
    def clock() -> int:
        return ticks.pop(0) if len(ticks) > 1 else ticks[0]

    found, word = read_turn_requests(
        str(host.transcript), RAW, TWO, os_=os_adapters(), monotonic_ns=clock, deadline_ns=deadline)
    return {item["usage_ref"] for item in found}, word


def test_no_file_is_opened_after_the_deadline(host: Host) -> None:
    host.write(_prompt(TWO), _asked("m"))
    host.agent("agent-1.jsonl", _asked("a"))
    assert _read(host, [0], 1) == ({_ref("m"), _ref("a")}, None)
    assert _read(host, [1], 1) == ({_ref("m")}, "over_limit")
    assert _read(host, [0, 1], 1) == ({_ref("m")}, "over_limit")


def test_the_time_for_reading_is_within_the_time_of_the_hook(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    given: list[int] = []

    def read(*_args: object, deadline_ns: int, **_more: object) -> tuple[list[Any], None]:
        given.append(deadline_ns)
        return [], None

    monkeypatch.setattr(claude_usage, "read_turn_requests", read)
    for cap_ms in (400, 20_000):
        hook_entry.run_hook(
            json.dumps(host.body()).encode(), outbox_dir=host.base / "outbox", default_harness_id="claude-code",
            checkout_root=host.base / "chk", producer_stream="hook-one", monotonic_ns=lambda: 0,
            cap_ns=cap_ms * 1_000_000)
    assert given == [200_000_000, 500_000_000]


# --- every reason -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", [
    "relative", "missing", "folder", "other-session", "nul", "no-text", "bad-session",
])
def test_a_path_that_is_not_the_file_of_this_session_is_not_read(host: Host, name: str) -> None:
    host.write(_prompt(TWO), _asked("a"))
    host.names("a")
    other = host.transcript.with_name(f"{OTHER}.jsonl")
    other.write_bytes(host.transcript.read_bytes())
    folder = host.base / "folder" / f"{RAW}.jsonl"
    folder.mkdir(parents=True)
    cases: dict[str, dict[str, Any]] = {
        "relative": {"transcript_path": f"{RAW}.jsonl"},
        "missing": {"transcript_path": str(host.base / f"{RAW}.jsonl")},
        "folder": {"transcript_path": str(folder)}, "other-session": {"transcript_path": str(other)},
        "nul": {"transcript_path": "\0" + str(host.transcript)}, "no-text": {"transcript_path": 5},
        "bad-session": {"session_id": f"../home/{RAW}"},
    }
    assert host.facts(**cases[name]) == ({}, "file_unreadable")


def test_a_linked_transcript_or_agent_folder_is_not_read(host: Host) -> None:
    host.write(_prompt(TWO), _asked("a"))
    real = host.agent("workflows/agent-1.jsonl", _asked("b"))
    host.names("a", "b")
    link = real.parent.parent / "linked"
    if sys.platform == "win32":  # a junction needs no special right
        import _winapi

        _winapi.CreateJunction(str(real.parent), str(link))
    else:
        link.symlink_to(real.parent, target_is_directory=True)
    host.names("a", "b", incomplete="file_unreadable")


def test_a_prompt_that_is_not_in_the_file_leaves_an_empty_list(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"))
    host.agent("agent-1.jsonl", _asked("b"))
    host.names(incomplete="prompt_not_found")
    host.names(prompt=None, incomplete="prompt_not_found")
    host.names("a", "b", prompt=ONE)


def test_a_turn_without_a_request_keeps_what_the_turn_before_had(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), _asked("s", 11, model="<synthetic>"))
    host.names("a", incomplete="turn_without_request")


@pytest.mark.parametrize("bad", [
    {"requestId": None}, {"requestId": ""}, {"requestId": 5}, {"requestId": "\ud800"}, {"message": None},
    {"message": {"model": "claude-opus-5-6"}}, {"message": {"model": "claude-opus-5-6", "usage": [1]}},
])
def test_a_request_without_an_id_or_numbers_is_not_made_up(host: Host, bad: dict[str, Any]) -> None:
    host.write(_prompt(TWO), _asked("a"), {**_asked("x", 2), **bad})
    host.names("a", incomplete="request_unusable")
    host.write(_prompt(ONE, -20), {**_asked("x", -19), **bad}, _prompt(THREE, -10), _prompt(TWO), _asked("a"))
    host.names("a")  # older than the turns that are read


@pytest.mark.parametrize("broken", [b'{"type": "assistant", "requ', b"[1]\n", b"\xff\n", b"[" * 200_000 + b"\n"])
def test_a_broken_or_unfinished_line_is_reported_and_the_others_stay(host: Host, broken: bytes) -> None:
    host.write(_prompt(TWO), _asked("a"), tail=broken)
    host.names("a", incomplete="line_broken")
    host.write(_prompt(TWO), _asked("a"), tail=_text([_asked("b")]).rstrip())  # whole, only the line end is missing
    host.names("a", "b")


@pytest.mark.parametrize("turned", [False, True])
def test_lines_of_a_request_that_disagree_make_the_number_unknown(host: Host, turned: bool) -> None:
    lines = [_asked("a", 1), _asked("a", 2, usage={"output_tokens": 8})]
    if turned:
        lines.reverse()
    first = lines[0]["timestamp"]
    host.write(_prompt(TWO), *lines, _asked("a", 3), _asked("b", 4))
    found, word = host.facts()
    assert word == "numbers_conflict"
    assert found[_ref("a")] == {
        **NUMBERS, "output_tokens": None, "usage_ref": _ref("a"), "at": first, "model": "claude-opus-5-6",
        "thread_kind": "main"}
    assert found[_ref("b")]["output_tokens"] == 7


# --- the numbers ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["12", 1.5, True, -1, None, [3], 2**53])
def test_a_number_that_is_not_a_count_is_unknown_and_the_others_stay(host: Host, bad: object) -> None:
    host.write(_prompt(TWO), _asked("a", usage={"output_tokens": bad}), _asked("b", usage={"output_tokens": 2**53 - 1}))
    found, word = host.facts()
    assert word is None and found[_ref("b")]["output_tokens"] == 2**53 - 1
    assert {key: found[_ref("a")][key] for key in NUMBERS} == {**NUMBERS, "output_tokens": None}


@pytest.mark.parametrize("usage", [
    {"cache_creation": {"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 10}},
    {"cache_creation": {"ephemeral_1h_input_tokens": 10}}, {"cache_creation": None},
])
def test_parts_that_do_not_add_up_to_the_cache_written_are_unknown(host: Host, usage: dict[str, Any]) -> None:
    host.write(_prompt(TWO), _asked("a", usage=usage))
    found, _ = host.facts()
    assert {key: found[_ref("a")][key] for key in NUMBERS} == {
        **NUMBERS, "ephemeral_5m_input_tokens": None, "ephemeral_1h_input_tokens": None}


@pytest.mark.parametrize("model", [
    "us.anthropic.claude-sonnet-4-5-20250929-v1",  # the privacy filter hides it
    "C:/models/private name", "m" * 65, 5, None,
])
def test_a_model_name_that_is_hidden_costs_only_the_name_of_that_request(host: Host, model: object) -> None:
    host.write(_prompt(TWO), _asked("a", model=model), _asked("b", 2))
    found, word = host.facts()
    assert word is None
    assert [found[_ref(name)]["model"] for name in "ab"] == ["unknown", "claude-opus-5-6"]
    assert all({key: item[key] for key in NUMBERS} == NUMBERS for item in found.values())


@pytest.mark.parametrize("time_of_line", ["time-secret", 5, None, "2026-13-01T00:00:00Z"])
def test_a_time_that_is_none_is_unknown(host: Host, time_of_line: object) -> None:
    host.write(_prompt(TWO), {**_asked("a"), "timestamp": time_of_line}, _asked("b", 2))
    found, word = host.facts()
    assert (found[_ref("a")]["at"], found[_ref("b")]["at"], word) == (None, _at(2), None)


# --- nothing else leaves ----------------------------------------------------------------------------------------------


def test_nothing_but_the_listed_facts_reaches_the_queue_the_store_the_log_or_the_host(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    with _rig(trusted_tmp) as rig:
        host, session = Host(trusted_tmp), Session(rig, trusted_tmp)
        host.write(_prompt(TWO), _asked("a", extra="field-secret", error="error-secret"), tail=b'{"text": "tail-secret')
        host.agent("folder-secret/agent-name-secret.jsonl", _asked("b", agentId="agent-secret", slug="slug-secret"))
        sent = host.body(new_field={"deep": "new-secret"}, payload={"text": "payload-secret"},
                         event_id="event-secret", timestamp="not a time", record_kind="capture_gap", reason="secret",
                         tool_name="Bash", tool_use_id="tool-secret") | {"prompt": "input-secret"}
        monkeypatch.setattr(hook_entry, "HOOK_HARD_CAP_NS", 20_000_000_000)
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(sent).encode())))
        assert hook_entry.main([
            "--outbox", str(trusted_tmp / "outbox"), "--log", str(trusted_tmp / "log" / "hook.log"),
            "--harness", "claude-code", "--checkout", str(trusted_tmp / "chk"), "--producer-stream", "hook-one",
        ]) == 0
        assert tuple(capfd.readouterr()) == ("", "")
        waiting = b"".join(path.read_bytes() for path in (trusted_tmp / "outbox").rglob("*") if path.is_file())
        assert not (trusted_tmp / "log").exists()
        session.deliver()
        [(kind, metadata, digest)] = rig.rows(
            "SELECT kind, source_metadata_json, payload_digest FROM capture_events")
        text = bytes(rig.rt.store.cas.read(digest))
        stored = json.loads(metadata)
        stored.pop("config_digest", None)
        assert kind == "model_request" and stored["incomplete"] == "line_broken"
        assert [item["usage_ref"] for item in stored["requests"]] == sorted([_ref("a"), _ref("b")])
        assert all({key: item[key] for key in NUMBERS} == NUMBERS for item in stored["requests"])
        everything = waiting + text + bytes(metadata)
        assert _ref("a").encode() in waiting and _ref("b").encode() in waiting
        for hidden in (b"secret", b"req_", RAW.encode(), TWO.encode(), b"home", b"jsonl", b"subagents"):
            assert hidden not in everything
        for value in (json.loads(text), json.loads(metadata)):
            assert PrivacyFilter().apply(value, FilterPolicy(manual_submission=True)).value == value
        assert re.search(rb"token\W+\w{8,}", text, re.IGNORECASE) is None


def test_the_log_of_a_refused_notification_says_nothing_of_it(host: Host) -> None:
    host.write(_prompt(TWO), _asked("a"))
    host.stop(cwd=str(host.base / "cwd-secret"))
    assert host.records() == []
    log = (host.base / "log" / "hook.log").read_text()
    assert "identity_mismatch" in log and "secret" not in log and RAW not in log and TWO not in log


@pytest.mark.parametrize("field", ["event_name", "event_type", "type", "event", "kind"])
def test_the_name_in_any_field_is_enough_and_no_other_name_undoes_it(host: Host, field: str) -> None:
    host.write(_prompt(TWO), _asked("a"))
    other: dict[str, Any] = {field: "PostToolUse"}
    stop: dict[str, Any] = {field: "Stop", "hook_event_name": "PostToolUse"}
    host.stop(**other, tool_name="Bash", tool_use_id="t1", payload={"a": "secret"})
    host.stop(ONE, **stop, tool_name="Bash", tool_use_id="t2")
    first, second = host.records()
    for record in (first, second):
        assert record["kind"] == "model_request" and "secret" not in json.dumps(record)
    assert [item["usage_ref"] for item in first["source_metadata"]["requests"]] == [_ref("a")]


def test_the_transcript_is_read_once(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    host.write(_prompt(TWO), _asked("a"))
    real, calls = claude_usage.read_turn_requests, []

    def read(*args: Any, **more: Any) -> Any:
        calls.append(sorted(host.base.glob("outbox/**/*.lock")))
        return real(*args, **more)

    monkeypatch.setattr(claude_usage, "read_turn_requests", read)
    host.names("a")
    assert calls == [[]]  # and before the queue exists, so no lock of it is held


# --- what must not change ---------------------------------------------------------------------------------------------


def test_the_other_events_keep_their_kind(host: Host) -> None:
    assert CLAUDE_EVENT_KIND_MAP["Stop"] == "session_end"  # the reader of whole transcripts does not change
    host.stop(hook_event_name="SessionEnd")
    _send(host.base, hook_event_name="Stop", last_assistant_message="kept for Codex")
    _send(host.base, hook_event_name="SessionEnd", turn_id="turn-2")
    found = host.records()
    assert [(item["harness_id"], item["kind"]) for item in found] == [
        ("claude-code", "session_ended"), ("codex", "session_end"), ("codex", "session_ended")]
    assert found[1]["payload"]["last_assistant_message"] == "kept for Codex"


def test_a_codex_model_request_that_calls_itself_a_gap_is_still_stored(host: Host) -> None:
    _send(host.base, record_kind="capture_gap")
    assert [item["kind"] for item in host.records()] == ["model_request"]


def test_a_stop_does_not_end_the_session_and_is_no_work_of_the_task(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, session, host = rig.task("one"), Session(rig, trusted_tmp), Host(trusted_tmp)
        rig.submit(task, "one", session=declared_session_id(hook_session_ref("claude-code", trusted_tmp / "chk", RAW)))
        session.work(RAW)
        assert session.deliver() == [task]

        def ledger() -> list[Any]:
            return [session.linked(task), rig.rows("SELECT * FROM sessions"),
                    rig.rows("SELECT * FROM session_task_events")]

        before = ledger()
        host.write(_prompt(TWO), _asked("a"))
        host.stop()
        assert session.deliver() == [] and ledger() == before
        [(asked,)] = rig.rows("SELECT COUNT(*) FROM capture_events WHERE kind = 'model_request'")
        assert asked == 1
        host.stop(hook_event_name="SessionEnd")
        session.deliver()
        assert ledger() != before


def test_the_reports_say_the_same_with_and_without_stops(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, worker):
        worker.command(RED)
        host = Host(trusted_tmp)
        host.write(_prompt(TWO), _asked("a"))
        host.stop()
        host.stop(session_id="only-stops")
        worker.deliver()
        _change(bureau, "UPDATE capture_events SET recorded_at = ? WHERE kind = 'model_request'",
                _stamp(bureau.clock.now()))
        bureau.clock.advance(dt.timedelta(hours=1))

        def answers() -> list[dict[str, Any]]:
            return [_call(bureau, REPORT, {}), _ask(bureau), _ask(bureau, "2026-01-01")]

        [(asked,)] = bureau.rows("SELECT COUNT(*) FROM capture_events WHERE kind = 'model_request'")
        assert asked == 2
        with_stops = answers()
        _change(bureau, "DELETE FROM capture_events WHERE kind = 'model_request'")
        assert with_stops == answers()
        assert len(with_stops[1]["sessions"]) == 1
