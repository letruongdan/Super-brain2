"""SP6 step 3: the numbers of each Codex model request, from the hook to the store, and who must not see them."""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness.codex import CODEX_EVENT_KIND_MAP
from superbrain.adapters.os import os_adapters
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition.hook_entry import run_hook
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.hook_session import declared_session_id, hook_session_ref
from superbrain.core.kernel import FilterPolicy
from superbrain.storage.outbox import OutboxSpool
from superbrain.storage.sessions import capture_continuity_hooks
from tests.integration.test_lesson_store import _rig
from tests.integration.test_session_linking import Session
from tests.integration.test_session_report import RED, _ask, _call, _change, _worked
from tests.integration.test_usage_report import REPORT

RAW = "0c9e6c1e-7f0a-4a52-9d57-2f6a3f1f7c22"
THREAD = "7d1c2b3a-0f0e-4d4c-8b8a-998877665511"
REQUEST = "3a5b7c9d-1111-4222-8333-444455556666"
USAGE = {
    "input_tokens": 20655, "cached_input_tokens": 11392, "cache_write_input_tokens": 0, "output_tokens": 42,
    "reasoning_output_tokens": 7, "total_tokens": 20697,
}
UNKNOWN = dict.fromkeys(USAGE)


def _ref(request: str = REQUEST, attempt: int = 1, session: str = RAW) -> str:
    return digest_bytes(canonical_json([session, request, attempt]))


def _send(base: Path, *, drop: tuple[str, ...] = (), harness: str = "codex", **changed: Any) -> None:
    """A notification in the shape Codex 0.180.0 sent on 2026-12-25, with made-up values."""
    body = {
        "kind": "sampling", "request_id": REQUEST, "attempt_number": 1, "session_id": RAW, "thread_id": RAW,
        "turn_id": "turn-secret-1", "cwd": str(base / "chk"), "transcript_path": str(base / "home" / "rollout.jsonl"),
        "model": "gpt-6.3-astra", "hook_event_name": "PostModelRequest", "status": "completed", "error": None,
        "token_usage": USAGE, "response_id": "resp_secret_1", **changed,
    }
    assert run_hook(
        json.dumps({key: value for key, value in body.items() if key not in drop}).encode(),
        outbox_dir=base / "outbox", default_harness_id=harness, checkout_root=base / "chk",
        producer_stream="hook-one", cap_ns=20_000_000_000,
    ) == 0


def _queued(base: Path) -> list[dict[str, Any]]:
    (base / "chk").mkdir(exist_ok=True)
    spool = OutboxSpool(base / "outbox", permissions=os_adapters().permissions)
    return [json.loads(entry.payload_json) for entry in spool.read_pending(limit=50)]


@pytest.fixture
def base(trusted_tmp: Path) -> Path:
    (trusted_tmp / "chk").mkdir()
    return trusted_tmp


def _facts(base: Path, **sent: Any) -> dict[str, Any]:
    _send(base, **sent)
    [record] = _queued(base)
    assert (record["record_kind"], record["kind"]) == ("event", "model_request")
    metadata: dict[str, Any] = record["source_metadata"]
    return metadata


def test_only_the_listed_facts_reach_the_store_and_the_real_filter_keeps_them(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        host = Session(rig, trusted_tmp, harness="codex")
        _send(
            trusted_tmp, agent_id="agent-secret", agent_type="type-secret", thread_id=THREAD,
            error={"message": "error-secret"}, prompt="prompt-secret", new_field={"deep": "new-secret"},
            payload={"text": "payload-secret"}, event_id="event-secret", timestamp="not a time",
            token_usage={**USAGE, "new_count": 5, "note": "usage-secret"},
        )
        waiting = b"".join(path.read_bytes() for path in (trusted_tmp / "outbox").rglob("*") if path.is_file())
        host.deliver()
        [(kind, session_ref, metadata, digest)] = rig.rows(
            "SELECT kind, session_ref, source_metadata_json, payload_digest FROM capture_events"
        )
        stored = json.loads(metadata)
        stored.pop("config_digest", None)  # what the hook adds to every event
        assert (kind, session_ref) == ("model_request", hook_session_ref("codex", trusted_tmp / "chk", RAW))
        assert stored == {
            **USAGE, "usage_ref": _ref(), "model": "gpt-6.3-astra", "request_kind": "sampling",
            "request_status": "completed", "attempt_number": 1, "thread_kind": "subagent",
        }
        text = rig.rt.store.cas.read(digest)
        everything = waiting + bytes(text) + canonical_json(json.loads(metadata))
        assert _ref().encode() in waiting and b"20697" in waiting
        for hidden in (b"secret", b"rollout", RAW.encode(), THREAD.encode(), REQUEST.encode()):
            assert hidden not in everything
        for value in (json.loads(text), json.loads(metadata)):
            assert PrivacyFilter().apply(value, FilterPolicy(manual_submission=True)).value == value
        assert re.search(rb"token\W+\w{8,}", bytes(text), re.IGNORECASE) is None


@pytest.mark.parametrize("field", ["event_name", "event_type", "type", "event", "kind"])
@pytest.mark.parametrize("name", ["PostToolUse", "PreToolUse", "NewEvent", {"deep": "x"}])
def test_another_name_in_the_notification_does_not_let_the_content_through(
    base: Path, field: str, name: object
) -> None:
    named: dict[str, Any] = {field: name}
    _send(base, **named, prompt="prompt-secret", tool_name="Bash", tool_use_id="t1", payload={"a": "secret"})
    [record] = _queued(base)
    assert record["kind"] == "model_request" and record["source_metadata"]["usage_ref"] == _ref()
    assert "secret" not in json.dumps(record) and REQUEST not in json.dumps(record)


def test_the_name_in_another_field_is_the_same_event(base: Path) -> None:
    _send(base, event_name="PostModelRequest", hook_event_name="PostToolUse", prompt="prompt-secret")
    [record] = _queued(base)
    assert record["kind"] == "model_request" and "secret" not in json.dumps(record)


def test_each_request_and_each_attempt_counts_once(base: Path) -> None:
    _send(base)
    _send(base)  # the same notification again
    _send(base, request_id="another", token_usage=USAGE)  # the same turn and the same numbers
    _send(base, attempt_number=2)
    found = _queued(base)
    assert [item["source_metadata"]["usage_ref"] for item in found] == [_ref(), _ref("another"), _ref(attempt=2)]
    assert len({canonical_json(item["payload"]) for item in found}) == 1


@pytest.mark.parametrize(("sent", "kind"), [
    ({}, "main"),
    ({"agent_id": "a1", "thread_id": THREAD}, "subagent"),
    ({"thread_id": THREAD}, "other_thread"),
    ({"drop": ("thread_id",)}, "other_thread"),
    ({"drop": ("thread_id", "session_id")}, "other_thread"),
])
def test_a_request_belongs_to_its_session_whatever_its_thread(base: Path, sent: dict[str, Any], kind: str) -> None:
    assert _facts(base, **sent)["thread_kind"] == kind
    [record] = _queued(base)
    session = "anonymous" if "session_id" in sent.get("drop", ()) else RAW
    assert record["session_ref"] == hook_session_ref("codex", base / "chk", session)


def test_any_other_event_with_another_thread_is_still_refused(base: Path) -> None:
    tool: dict[str, Any] = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": "t1"}
    _send(base, **tool, thread_id=THREAD)
    assert _queued(base) == []
    _send(base, **tool)
    assert [item["kind"] for item in _queued(base)] == ["command_result"]


@pytest.mark.parametrize("bad", ["12", 1.5, True, False, -1, None, [3], 2**53])
def test_a_number_that_is_not_a_count_is_unknown_and_the_others_stay(base: Path, bad: object) -> None:
    facts = _facts(base, token_usage={**USAGE, "input_tokens": bad})
    assert {key: facts[key] for key in USAGE} == {**USAGE, "input_tokens": None}


@pytest.mark.parametrize("sent", [
    {"token_usage": None}, {"token_usage": {}}, {"token_usage": 5}, {"token_usage": [1]}, {"drop": ("token_usage",)},
])
def test_no_numbers_means_unknown_and_never_zero(base: Path, sent: dict[str, Any]) -> None:
    facts = _facts(base, **sent)
    assert {key: facts[key] for key in USAGE} == UNKNOWN
    assert (facts["usage_ref"], facts["model"]) == (_ref(), "gpt-6.3-astra")


@pytest.mark.parametrize("sent", [
    {"drop": ("request_id",)}, {"request_id": ""}, {"request_id": 5}, {"drop": ("attempt_number",)},
    {"attempt_number": True}, {"attempt_number": "1"}, {"drop": ("session_id",)},
])
def test_requests_that_cannot_be_told_apart_are_all_kept_without_a_reference(base: Path, sent: dict[str, Any]) -> None:
    _send(base, **sent)
    _send(base, **sent)
    first, second = _queued(base)
    assert first["source_metadata"]["usage_ref"] is second["source_metadata"]["usage_ref"] is None
    assert first["source_metadata"]["input_tokens"] == USAGE["input_tokens"]


@pytest.mark.parametrize(("field", "stored", "sent", "kept"), [
    ("model", "model", "gpt-6.3-astra[1m]", "gpt-6.3-astra"),
    ("model", "model", "C:/models/private name", "unknown"),
    ("model", "model", "m" * 65, "unknown"),
    ("model", "model", "gpt-6.3-astra\n", "unknown"),
    ("model", "model", 5, "unknown"),
    ("model", "model", "us.anthropic.claude-sonnet-4-5-20250929-v1", "unknown"),  # the privacy filter hides it
    ("kind", "request_kind", "compaction", "compaction"),
    ("kind", "request_kind", "id 0c9e6c1e", "unknown"),
    ("status", "request_status", "failed", "failed"),
    ("status", "request_status", {"code": 1}, "unknown"),
    ("status", "request_status", None, "unknown"),
])
def test_a_word_of_the_host_is_kept_only_in_the_expected_form(
    base: Path, field: str, stored: str, sent: object, kept: str
) -> None:
    facts = _facts(base, **{field: sent})
    assert (facts[stored], facts["input_tokens"]) == (kept, USAGE["input_tokens"])


def test_only_the_codex_hook_knows_the_event(base: Path) -> None:
    assert "PostModelRequest" not in CODEX_EVENT_KIND_MAP  # a transcript line is not reduced, so it is not read
    _send(base, harness="claude-code")
    assert _queued(base) == []


def test_the_reports_say_the_same_with_and_without_model_requests(trusted_tmp: Path) -> None:
    with _worked(trusted_tmp) as (bureau, host):

        def requests(*sessions: str | None) -> None:
            for number, session in enumerate(sessions):
                _send(trusted_tmp, session_id=session, request_id=f"{bureau.clock.now()}-{number}")
            host.deliver()
            _change(bureau, "UPDATE capture_events SET recorded_at = ? WHERE kind = 'model_request' AND"
                    " recorded_at NOT LIKE '%.000000Z'", _stamp(bureau.clock.now()))

        tool: dict[str, Any] = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_use_id": "t1"}
        host.command(RED)
        _send(trusted_tmp, **tool, timestamp=bureau.clock.now().isoformat())
        requests("only-asks", RAW, None)
        bureau.clock.advance(dt.timedelta(hours=2))
        requests(RAW)
        [(last,)] = bureau.rows("SELECT MAX(sequence) FROM capture_events")
        _change(bureau, "INSERT INTO capture_gaps (gap_id, producer_stream, sequence, gap_origin, status, reason,"
                " recorded_at) VALUES ('g', 'hook-one', ?, 'daemon', 'closed', 'test', ?)",
                last + 1, _stamp(bureau.clock.now()))
        _change(bureau, "UPDATE producer_watermarks SET high_seq = high_seq + 1")
        bureau.clock.advance(dt.timedelta(minutes=10))

        def answers() -> list[dict[str, Any]]:
            return [_call(bureau, REPORT, {}), _ask(bureau), _ask(bureau, "2026-01-01")]

        [(asked,)] = bureau.rows("SELECT COUNT(*) FROM capture_events WHERE kind = 'model_request'")
        assert asked == 4
        with_requests = answers()
        _change(bureau, "DELETE FROM capture_events WHERE kind = 'model_request'")
        assert with_requests == answers()
        assert len(with_requests[1]["sessions"]) == 1 and with_requests[1]["sessions"][0]["records_missing"] is True


def _stamp(at: dt.datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def test_a_request_is_no_work_of_the_task_and_no_sign_of_life(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        task, host = rig.task("one"), Session(rig, trusted_tmp, harness="codex")
        session_ref = hook_session_ref("codex", trusted_tmp / "chk", RAW)
        rig.submit(task, "one", session=declared_session_id(session_ref))
        host.work(RAW)
        assert host.deliver() == [task]
        before = (host.linked(task), rig.rows("SELECT * FROM sessions"), rig.rows("SELECT * FROM session_task_events"))
        assert before[0] == 1

        _send(trusted_tmp)
        _send(trusted_tmp, session_id="only-asks", thread_id="only-asks")
        assert host.deliver() == []
        assert (
            host.linked(task), rig.rows("SELECT * FROM sessions"), rig.rows("SELECT * FROM session_task_events")
        ) == before
        [(asked,)] = rig.rows("SELECT COUNT(*) FROM capture_events WHERE kind = 'model_request'")
        assert asked == 2


def test_a_request_under_the_session_of_someone_else_is_still_refused(trusted_tmp: Path) -> None:
    with _rig(trusted_tmp) as rig:
        host = Session(rig, trusted_tmp, harness="codex")
        host.work(RAW)
        host.deliver()
        _send(trusted_tmp)
        [record] = host.spool().read_pending(limit=5)
        assert rig.scope.checkout_id is not None

        class Staged:
            def __init__(self) -> None:
                body = json.loads(record.payload_json)
                self.record = type("Record", (), {key: body[key] for key in ("session_ref", "kind", "harness_id")})

        def bind(principal_id: str) -> None:
            assert rig.scope.checkout_id is not None
            capture_continuity_hooks(
                rig.rt.store, rig.rt.policy, principal_id=principal_id, repo_id=rig.scope.repo_id,
                checkout_id=rig.scope.checkout_id, now=rig.clock.now(),
            )[0]([Staged()])

        bind(rig.cred.principal.principal_id)
        with pytest.raises(BrainError) as refused:
            bind("someone-else")
        assert refused.value.code is ErrorCode.IDENTITY_MISMATCH
