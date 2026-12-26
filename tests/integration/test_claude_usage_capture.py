"""SP6 step 3: the numbers of Claude Code's model requests, from the transcript through the ``Stop`` hook to the store.

Requirement source: docs/superpowers/specs/2026-12-25-sp6-step3-cost-design.md (1 to 4, 7, 10). All data is made up.
"""

from __future__ import annotations

import datetime as dt
import io
import itertools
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


def _kept(second: float) -> str:
    """The same time as it is stored: always with six digits, so that times sort as text."""
    return (T0 + dt.timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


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
        {"usage_ref": _ref(name), "at": _kept(second), "model": "claude-opus-5-6", "thread_kind": "main", **NUMBERS}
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


def test_requests_before_the_first_prompt_that_can_be_told_are_kept(host: Host) -> None:
    unnamed = {"type": "user", "timestamp": _at(0)}  # it may have opened the turn before
    host.write(unnamed, _asked("a"), _prompt(TWO, 10), _asked("b", 11))
    host.names("a", "b")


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
    filler = AGENT_BYTES + extra - len(small) - len(last) - len(first)
    host.agent("agent-new.jsonl", raw=small, changed=8)
    host.agent("agent-big.jsonl", raw=first + b" " * (filler - 1) + b"\n" + last, changed=3)
    host.names("m", "new", "tail", *(() if extra else ("head",)), incomplete="over_limit" if extra else None)


def test_agents_past_the_limit_are_not_opened(host: Host) -> None:
    host.write(_prompt(TWO), _asked("m"))
    line = _text([_asked("big", 8)])
    host.agent("agent-big.jsonl", raw=line + b" " * (AGENT_BYTES - len(line)), changed=8)
    host.names("m", "big")
    host.agent("agent-old.jsonl", _asked("old", 3), changed=3)
    host.names("m", "big", incomplete="over_limit")


@pytest.mark.parametrize("failing", ["agent-1.jsonl", "agent-2.jsonl", "agent-3.jsonl", "deep/agent-4.jsonl"])
@pytest.mark.parametrize("step", ["look", "open"])
@pytest.mark.parametrize("error", [FileNotFoundError, PermissionError])
def test_an_agent_file_that_fails_at_any_step_costs_only_itself_and_is_said(
    host: Host, monkeypatch: pytest.MonkeyPatch, failing: str, step: str, error: type[OSError]
) -> None:
    host.write(_prompt(TWO), _asked("m"))
    paths = {name: host.agent(name, _asked(name)) for name in (
        "agent-1.jsonl", "agent-2.jsonl", "agent-3.jsonl", "deep/agent-4.jsonl")}
    host.names("m", *paths)
    gone = paths[failing]
    real_lstat, real_open = os.lstat, Path.open

    def lstat(path: Any, **more: Any) -> os.stat_result:
        if step == "look" and Path(path) == gone:
            raise error
        return real_lstat(path, **more)

    def opened(path: Path, *args: Any, **more: Any) -> Any:
        if step == "open" and path == gone:
            raise error
        return real_open(path, *args, **more)

    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(Path, "open", opened)
    host.names("m", *(name for name in paths if name != failing), incomplete="not_proven")


@pytest.mark.parametrize(("folder", "error", "lost", "word"), [
    ("subagents", FileNotFoundError, ("top", "deep"), "not_proven"),  # it was there a moment ago
    ("subagents", PermissionError, ("top", "deep"), "not_proven"),
    ("deep", FileNotFoundError, ("deep",), "not_proven"),
])
def test_an_agent_folder_that_was_seen_and_cannot_be_listed_is_said(
    host: Host, monkeypatch: pytest.MonkeyPatch, folder: str, error: type[OSError], lost: tuple[str, ...],
    word: str | None,
) -> None:
    host.write(_prompt(TWO), _asked("m"))
    host.agent("agent-1.jsonl", _asked("top"))
    host.agent("deep/agent-2.jsonl", _asked("deep"))
    host.names("m", "top", "deep")
    real = os.listdir

    def listdir(path: Any) -> Any:
        if Path(path).name == folder:
            raise error
        return real(path)

    monkeypatch.setattr(os, "listdir", listdir)
    host.names(*({"m", "top", "deep"} - set(lost)), incomplete=word)


def test_an_agent_folder_that_cannot_be_looked_at_is_not_taken_for_missing(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.write(_prompt(TWO), _asked("m"))
    host.agent("agent-1.jsonl", _asked("a"))
    real = os.lstat

    def lstat(path: Any, **more: Any) -> os.stat_result:
        if Path(path).name == "subagents":
            raise PermissionError
        return real(path, **more)

    monkeypatch.setattr(os, "lstat", lstat)
    host.names("m", incomplete="not_proven")


@pytest.mark.parametrize("time_of_line", [None, "soon"])
def test_a_turn_without_a_start_time_reads_every_agent_and_is_incomplete(host: Host, time_of_line: object) -> None:
    host.agent("agent-1.jsonl", _asked("old", 1), changed=1)
    rest = [_asked("a", 50), _prompt(TWO, 60), _asked("b", 61)]
    host.write({**_prompt(ONE), "timestamp": time_of_line}, *rest)
    host.names("a", "b", "old", incomplete="not_proven")
    host.write(_prompt(ONE, 0), *rest)
    host.names("a", "b", "old")
    host.write(_prompt(ONE, 40), *rest)
    host.names("a", "b")


@pytest.mark.parametrize("which", ["session", "agent", "agent-before-it-is-opened"])
def test_a_file_that_is_shorter_than_when_its_size_was_seen_is_incomplete(
    host: Host, monkeypatch: pytest.MonkeyPatch, which: str
) -> None:
    host.write(_prompt(TWO), _asked("m"))
    agent = host.agent("agent-1.jsonl", _asked("a"), _asked("b"))
    host.names("m", "a", "b")
    target, more = (host.transcript if which == "session" else agent), 100
    real_fstat, real_lstat = os.fstat, os.lstat

    def longer(seen: os.stat_result) -> Any:
        return SimpleNamespace(st_size=seen.st_size + more, st_mode=seen.st_mode, st_mtime=seen.st_mtime)

    def fstat(number: int) -> Any:
        seen = real_fstat(number)
        return longer(seen) if seen.st_size == target.stat().st_size else seen

    def lstat(path: Any, **options: Any) -> Any:
        seen = real_lstat(path, **options)
        return longer(seen) if Path(path) == target else seen

    if which == "agent-before-it-is-opened":
        monkeypatch.setattr(os, "lstat", lstat)
    else:
        monkeypatch.setattr(os, "fstat", fstat)
    host.names("m", "a", "b", incomplete="not_proven")


def test_a_file_that_grows_while_it_is_read_is_read_up_to_the_size_that_was_seen(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.write(_prompt(TWO), _asked("m"))
    real = os.fstat

    def fstat(number: int) -> os.stat_result:
        seen = real(number)
        with host.transcript.open("ab") as file:
            file.write(_text([_asked("later")]))
        return seen

    monkeypatch.setattr(os, "fstat", fstat)
    host.names("m")


# --- limits of the session file ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("extra", [0, 1])
def test_the_session_file_is_read_up_to_its_limit(host: Host, extra: int) -> None:
    head, rest = _text([_prompt(ONE)]), _text([_asked("a"), _prompt(TWO, 10), _asked("b", 11)])
    host.transcript.write_bytes(head + b" " * (MAIN_BYTES + extra - len(head) - len(rest) - 1) + b"\n" + rest)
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


def test_no_file_and_no_folder_is_opened_after_the_deadline(host: Host, monkeypatch: pytest.MonkeyPatch) -> None:
    host.write(_prompt(TWO), _asked("m"))
    host.agent("agent-1.jsonl", _asked("a"))
    opened: list[str] = []
    real_open, real_listdir = Path.open, os.listdir

    def open_file(path: Path, *args: Any, **more: Any) -> Any:
        opened.append(path.name)
        return real_open(path, *args, **more)

    def listdir(path: Any) -> Any:
        opened.append(Path(path).name)
        return real_listdir(path)

    monkeypatch.setattr(Path, "open", open_file)
    monkeypatch.setattr(os, "listdir", listdir)
    steps = [host.transcript.name, "subagents", "agent-1.jsonl"]
    assert (_read(host, [0], 1), opened) == (({_ref("m"), _ref("a")}, None), steps)
    opened.clear()
    # a limit counts only when it leaves something unread: here all was read when the time ran out
    assert (_read(host, [0] * 4 + [1], 1), opened) == (({_ref("m"), _ref("a")}, None), steps)
    for checks, reached in ((0, 0), (1, 1), (2, 2), (3, 2)):  # the third check is for the entry in the folder
        opened.clear()
        found, word = _read(host, [0] * checks + [1], 1)
        assert (found, word, opened) == ({_ref("m")} if checks else set(), "over_limit", steps[:reached])


def test_a_session_without_agents_is_complete_when_the_time_runs_out_after_it_was_read(host: Host) -> None:
    host.write(_prompt(TWO), _asked("m"))
    assert _read(host, [0, 1], 1) == ({_ref("m")}, None)
    host.transcript.with_suffix("").mkdir()
    assert _read(host, [0, 1], 1) == ({_ref("m")}, None)
    (host.transcript.with_suffix("") / "subagents").mkdir()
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
    host.names("a", "b", incomplete="not_proven")


def test_a_prompt_that_is_not_in_the_file_leaves_an_empty_list(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"))
    host.agent("agent-1.jsonl", _asked("b"))
    host.names(incomplete="prompt_not_found")
    host.names(prompt=None, incomplete="prompt_not_found")
    host.names("a", "b", prompt=ONE)


def test_a_turn_without_a_request_keeps_what_the_turn_before_had(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), _asked("s", 11, model="<synthetic>"))
    host.names("a", incomplete="turn_without_request")


@pytest.mark.parametrize("own", [[], [_asked("s", 11, model="<synthetic>")], [_asked("s", 11, requestSessionId="x")]])
@pytest.mark.parametrize("later", [1, 2])
def test_a_request_of_a_later_turn_does_not_speak_for_this_one(host: Host, own: list[Line], later: int) -> None:
    """The next prompt may be in the file before the hook of this turn reads it."""
    after = [line for turn in range(later) for line in (
        _prompt(f"later-{turn}", 20 + turn * 10), _asked(f"c{turn}", 21 + turn * 10))]
    names = {f"c{turn}" for turn in range(later)}
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), *own, *after)
    host.names("a", *names, incomplete="turn_without_request")
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), *own, _asked("b", 12), *after)
    host.names("a", "b", *names)


def test_a_turn_that_goes_on_after_compaction_has_its_request(host: Host) -> None:
    host.write(_prompt(ONE), _asked("a"), _prompt(TWO, 10), {"type": "system", "subtype": "compact_boundary"},
               _prompt(TWO, 12), _asked("b", 13))
    host.names("a", "b")


NOT_UNDERSTOOD: list[dict[str, Any]] = [
    {"requestId": None}, {"requestId": ""}, {"requestId": 5}, {"requestId": "\ud800"}, {"message": None},
    {"message": {"model": "claude-opus-5-6"}}, {"message": {"model": "claude-opus-5-6", "usage": [1]}},
    {"requestSessionId": 5},
]


@pytest.mark.parametrize("bad", NOT_UNDERSTOOD)
def test_a_request_without_an_id_or_numbers_is_not_made_up(host: Host, bad: dict[str, Any]) -> None:
    host.write(_prompt(TWO), _asked("a"), {**_asked("x", 2), **bad})
    host.names("a", incomplete="not_proven")
    host.write(_prompt(TWO), _asked("a"))
    host.agent("agent-1.jsonl", {**_asked("x", 2), **bad}, _asked("b", 3))
    host.names("a", "b", incomplete="not_proven")


BROKEN = [b'{"type": "assistant", "requ', b"[1]\n", b"\xff\n", b"[" * 200_000 + b"\n", b"\0\0\n"]


@pytest.mark.parametrize("broken", BROKEN)
def test_a_broken_or_unfinished_line_is_reported_and_the_others_stay(host: Host, broken: bytes) -> None:
    host.write(_prompt(TWO), _asked("a"), tail=broken)
    host.names("a", incomplete="not_proven")
    host.write(_prompt(TWO), _asked("a"), tail=_text([_asked("b")]).rstrip())  # whole, only the line end is missing
    host.names("a", "b")


@pytest.mark.parametrize("bad", [
    *(broken.rstrip(b"\n") + b"\n" for broken in BROKEN),
    *(_text([{**_asked("x", -19), **bad}]) for bad in NOT_UNDERSTOOD),
])
def test_a_line_before_the_two_turns_that_is_not_understood_counts_too(host: Host, bad: bytes) -> None:
    """It may have been the start of one of the two turns."""
    turns = _text([_prompt(THREE, -10), _asked("c", -9), _prompt(TWO), _asked("a")])
    host.transcript.write_bytes(_text([_prompt(ONE, -20)]) + bad + turns)
    host.names("c", "a", incomplete="not_proven")
    host.transcript.write_bytes(_text([_prompt(ONE, -20), _asked("x", -19)]) + turns)
    host.names("c", "a")


def test_a_broken_start_of_the_turn_before_is_not_said_to_be_complete(host: Host) -> None:
    lines = [_prompt(ONE, 0), _asked("a"), _prompt(THREE, 10), _asked("b", 11), _prompt(TWO, 20), _asked("c", 21)]
    host.write(*lines)
    host.names("b", "c")
    text = _text(lines).split(b"\n")
    host.transcript.write_bytes(b"\n".join([*text[:2], text[2][:-9], *text[3:]]))
    found, word = host.facts()
    assert word == "not_proven" and {_ref("b"), _ref("c")} <= set(found)


def test_an_ordinary_session_is_complete(host: Host) -> None:
    """Agents, a compaction, lines of an unknown kind, copied lines and lines that Claude Code wrote itself."""
    host.write(
        {"type": "summary", "summary": "x"}, {"type": "new-kind", "deep": [1]}, {"no": "type"},
        _prompt(ONE), _asked("copied", requestSessionId=OTHER, message=None), _asked("first", 1),
        _asked("s", 2, model="<synthetic>", usage={"input_tokens": None}, requestId=None),
        _prompt(THREE, 10), _asked("a", 11), {"type": "system", "subtype": "compact_boundary"},
        {**_prompt(THREE, 12), "isCompactSummary": True}, _asked("b", 13), {"type": "attachment", "timestamp": None},
        _prompt(TWO, 20), _asked("c", 21), _asked("c", 22), {"type": "file-history-snapshot"}, tail=b"\n  \n",
    )
    host.agent("agent-1.jsonl", {**_prompt(TWO, 21), "isSidechain": True}, _asked("d", 22), changed=22)
    host.agent("workflows/wf_1/agent-2.jsonl", _asked("e", 12), {"type": "new-kind"}, changed=12)
    host.agent("workflows/wf_1/notes.txt", raw=b"no json", changed=12)
    host.agent("agent-3.jsonl", raw=b"broken, but older than the two turns", changed=9)
    host.agent("agent-4.jsonl", raw=b"", changed=22)
    host.names("a", "b", "c", "d", "e")


UNKNOWN = dict.fromkeys(NUMBERS)
OTHER_TTL = {"cache_creation": {"ephemeral_5m_input_tokens": 10, "ephemeral_1h_input_tokens": 0}}


@pytest.mark.parametrize("changed", [
    {"usage": {"input_tokens": 3}}, {"usage": {"cache_read_input_tokens": 3}}, {"usage": {"output_tokens": 8}},
    {"usage": {"cache_creation_input_tokens": 3}}, {"usage": OTHER_TTL}, {"usage": {"output_tokens": None}},
    {"model": "claude-other"},
])
def test_lines_of_a_request_that_differ_in_anything_make_all_its_numbers_unknown(
    host: Host, changed: dict[str, Any]
) -> None:
    for order, files in itertools.product(((0, 1), (1, 0), (0, 1, 1), (1, 0, 0), (0, 1, 0), (0, 0, 1)), (1, 2)):
        lines = [_asked("a", 1 + number, **(changed if which else {})) for number, which in enumerate(order)]
        split = len(lines) if files == 1 else 1
        host.write(_prompt(TWO), *lines[:split], _asked("b", 4))
        host.agent("agent-1.jsonl", *lines[split:])
        (first, second), word = read_turn_requests(
            str(host.transcript), RAW, TWO, os_=os_adapters(), monotonic_ns=lambda: 0, deadline_ns=1)
        assert word == "not_proven"
        assert first == {
            **UNKNOWN, "usage_ref": _ref("a"), "at": _kept(1), "thread_kind": "main",
            "model": "unknown" if "model" in changed else "claude-opus-5-6"}, (order, files)
        assert {key: second[key] for key in NUMBERS} == NUMBERS


@pytest.mark.parametrize("changed", [
    {"usage": {"input_tokens": 3}}, {"usage": OTHER_TTL}, {"usage": {"output_tokens": None}}, {"model": "claude-other"},
    {},
])
@pytest.mark.parametrize("where", ["main", "agent"])
@pytest.mark.parametrize("near", [0, 1])
def test_a_line_from_a_far_turn_is_compared_too(host: Host, changed: dict[str, Any], where: str, near: int) -> None:
    """Every line that was read takes part, however far before the two turns it is."""
    first, second = ({}, changed) if near else (changed, {})
    again = _asked("r", 31, **second)
    host.write(_prompt("far", 0), _asked("r", 1, **first), _asked("only-far", 2), _prompt(ONE, 10), _asked("a", 11),
               _prompt(TWO, 30), _asked("b", 32), *([again] if where == "main" else []))
    if where == "agent":
        host.agent("agent-1.jsonl", again, changed=40)
    found, word = host.facts()
    assert set(found) == {_ref("r"), _ref("a"), _ref("b")}
    assert {key: found[_ref("r")][key] for key in NUMBERS} == (UNKNOWN if changed else NUMBERS)
    assert word == ("not_proven" if changed else None)


def test_far_lines_that_differ_are_said_even_when_their_request_is_not_stored(host: Host) -> None:
    host.write(_prompt("far", 0), _asked("r", 1), _asked("r", 2, usage={"input_tokens": 3}), _prompt(ONE, 10),
               _asked("a", 11), _prompt(TWO, 30), _asked("b", 32))
    host.names("a", "b", incomplete="not_proven")


def test_lines_of_a_request_that_agree_are_one_also_with_another_time_or_file(host: Host) -> None:
    host.write(_prompt(TWO), _asked("a", 1), _asked("a", 2, model="claude-opus-5-6[1m]"))
    host.agent("agent-1.jsonl", _asked("a", 3))
    found, word = host.facts()
    assert word is None and {key: found[_ref("a")][key] for key in NUMBERS} == NUMBERS


# --- the numbers ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["12", 1.5, True, -1, None, [3], 2**53])
def test_a_number_that_is_not_a_count_is_unknown_and_the_others_stay(host: Host, bad: object) -> None:
    host.write(_prompt(TWO), _asked("a", usage={"output_tokens": bad}), _asked("b", usage={"output_tokens": 2**53 - 1}))
    found, word = host.facts()
    assert word == "not_proven" and found[_ref("b")]["output_tokens"] == 2**53 - 1
    assert {key: found[_ref("a")][key] for key in NUMBERS} == {**NUMBERS, "output_tokens": None}


@pytest.mark.parametrize("usage", [
    {"cache_creation": {"ephemeral_5m_input_tokens": 1, "ephemeral_1h_input_tokens": 10}},
    {"cache_creation": {"ephemeral_1h_input_tokens": 10}}, {"cache_creation": None},
])
def test_parts_that_do_not_add_up_to_the_cache_written_are_unknown(host: Host, usage: dict[str, Any]) -> None:
    host.write(_prompt(TWO), _asked("a", usage=usage))
    found, word = host.facts()
    assert word is None and {key: found[_ref("a")][key] for key in NUMBERS} == {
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
    assert (found[_ref("a")]["at"], found[_ref("b")]["at"], word) == (None, _kept(2), "not_proven")


def test_requests_are_in_the_order_of_their_time_however_it_is_written(host: Host) -> None:
    times = {"a": "2026-12-26T00:00:01Z", "b": "2026-12-26T00:00:01.05Z", "c": "2026-12-26T00:00:01.5Z"}
    host.write(_prompt(TWO), *({**_asked(name), "timestamp": times[name]} for name in "cab"))
    host.stop()
    [record] = host.records()
    assert [(item["usage_ref"], item["at"]) for item in record["source_metadata"]["requests"]] == [
        (_ref("a"), _kept(1)), (_ref("b"), _kept(1.05)), (_ref("c"), _kept(1.5))]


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
        assert kind == "model_request" and stored["incomplete"] == "not_proven"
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
