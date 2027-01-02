"""Native host payloads as the hosts really send them (observed in the 2026-11-28 real-host smoke): Claude Code and
Codex always pass a ``transcript_path`` under the user's host data directory, outside the checkout. The hook event is
captured; the transcript outside the checkout is never read."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.composition.hook_entry import run_hook
from superbrain.storage.outbox import OutboxSpool


def _setup(tmp: Path, harness: str) -> tuple[Path, Path, Path, Path]:
    perms = os_adapters().permissions
    chk = tmp / f"{harness}-checkout"
    host_home = tmp / f"{harness}-host-home"
    prof_dir = tmp / f"{harness}-profile"
    for d in (chk, host_home, prof_dir):
        d.mkdir()
        perms.secure_directory(d)
    transcript = host_home / "session.jsonl"
    transcript.write_bytes(b'{"type":"user","message":"SECRET_HOST_TRANSCRIPT"}\n')
    prof = prof_dir / "profile.json"
    prof.write_bytes(json.dumps({
        "version": 1, "endpoint_path": str(prof_dir / "endpoint.json"), "expected_store_id": "s",
        "ca_file": str(prof_dir / "ca.pem"), "leaf_cert_sha256": "0" * 64, "credential_file": str(prof_dir / "c"),
        "workspace": {"alias": "w", "expected_workspace_id": "repo-native", "expected_checkout_id": "chk-native",
                      "checkout_path": str(chk)},
    }).encode())
    perms.secure_file(prof)
    return chk, transcript, prof, tmp / f"{harness}-outbox"


@pytest.mark.parametrize("harness", ["claude-code", "codex"])
def test_real_shaped_payload_with_host_transcript_is_captured_without_reading_it(
    trusted_tmp: Path, harness: str
) -> None:
    chk, transcript, prof, outbox = _setup(trusted_tmp, harness)
    payload: dict[str, Any] = {
        "session_id": "11111111-2222-3333-4444-555555555555", "transcript_path": str(transcript), "cwd": str(chk),
        "permission_mode": "default", "hook_event_name": "PostToolUse", "tool_name": "Read",
        "tool_input": {"file_path": str(chk / "README.md")}, "tool_response": {"type": "text", "file": "ok"},
        "tool_use_id": "toolu_real_shape_1",
    }
    if harness == "codex":
        payload.update(turn_id="turn-1", model="gpt-5")
    assert run_hook(json.dumps(payload).encode(), outbox_dir=outbox, default_harness_id=harness,
                    checkout_root=chk, profile_path=prof,
                    spool_factory=lambda d: OutboxSpool(d, permissions=os_adapters().permissions)) == 0
    entries = OutboxSpool(outbox, permissions=os_adapters().permissions).read_pending(limit=5)
    assert [e.record_kind for e in entries] == ["event"]
    assert "SECRET_HOST_TRANSCRIPT" not in entries[0].payload_json
    # neither the host's transcript location nor its session id leaves with the event
    assert "transcript_path" not in entries[0].payload_json and transcript.parent.name not in entries[0].payload_json
    assert "11111111-2222-3333-4444-555555555555" not in entries[0].payload_json


def test_a_timed_out_native_event_keeps_its_explicit_event_id_through_the_fallback_gap(trusted_tmp: Path) -> None:
    """The hook reserves the slot with the producer's event_id, so retrying that notification later lands on it."""
    from superbrain.core.errors import BrainError, ErrorCode
    from superbrain.ports.capture import CaptureBatchAck, CaptureEventRecord

    chk, _transcript, prof, outbox = _setup(trusted_tmp, "claude-code")
    perms = os_adapters().permissions
    payload: dict[str, Any] = {
        "session_id": "sess-explicit", "cwd": str(chk), "hook_event_name": "PostToolUse", "tool_name": "Read",
        "tool_input": {"file_path": str(chk / "README.md")}, "tool_response": {"type": "text"},
        "event_id": "ev-native-explicit-1",
    }

    class _TimesOutBeforeBinding(OutboxSpool):
        def enqueue_hook_event(self, **kwargs: Any) -> CaptureEventRecord:
            kwargs["build_event"](1, kwargs["explicit_event_id"], kwargs["fallback_recorded_at"])
            raise BrainError(ErrorCode.DEADLINE_EXCEEDED, "deadline exceeded")

    def _hook(factory: Any) -> int:
        return run_hook(json.dumps(payload).encode(), outbox_dir=outbox, default_harness_id="claude-code",
                        checkout_root=chk, profile_path=prof, spool_factory=factory)

    assert _hook(lambda d: _TimesOutBeforeBinding(d, permissions=perms)) == 0
    spool = OutboxSpool(outbox, permissions=perms)
    [gap] = spool.read_pending(limit=5)
    assert (gap.record_kind, gap.sequence) == ("capture_gap", 1)
    spool.apply_ack(CaptureBatchAck(producer_stream=gap.producer_stream, repo_id="r", checkout_id="c",
                                    committed_event_sequences=(), contiguous_event_acked_through=0,
                                    acked_producer_gap_sequences=(1,), accepted_count=1, deduped_count=0))
    assert _hook(lambda d: OutboxSpool(d, permissions=perms)) == 0  # the retry of the same notification
    [event] = spool.read_pending(limit=5)
    assert (event.record_kind, event.sequence, event.entry_id) == ("event", 1, "ev-native-explicit-1")


class _Hook:
    """Claude Code notifications sent to the hook of one checkout."""

    def __init__(self, tmp: Path) -> None:
        self.checkout, _transcript, self.profile, self.outbox = _setup(tmp, "claude-code")

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions)

    def send(self, name: str, tool: str, call: str, body: dict[str, Any]) -> None:
        payload = {"session_id": "sess-facts", "cwd": str(self.checkout), "hook_event_name": name, "tool_name": tool,
                   "tool_use_id": call, "timestamp": "2026-12-23T09:00:00Z", **body}
        assert run_hook(json.dumps(payload).encode(), outbox_dir=self.outbox, default_harness_id="claude-code",
                        checkout_root=self.checkout, profile_path=self.profile, cap_ns=20_000_000_000,
                        spool_factory=lambda _d: self.spool()) == 0

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(e.payload_json) for e in self.spool().read_pending(limit=50)]


def test_a_command_and_its_result_share_a_call_reference_and_edits_say_if_they_were_inside(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    command = {"tool_input": {"command": "pytest -q"}}
    hook.send("PreToolUse", "Bash", "toolu_one", command)
    hook.send("PostToolUseFailure", "Bash", "toolu_one", {**command, "error": "Exit code 1", "is_interrupt": False})
    hook.send("PreToolUse", "PowerShell", "toolu_two", {**command, "cwd": str(hook.checkout / "sub")})
    hook.send("PostToolUse", "Edit", "toolu_3", {"tool_input": {"file_path": str(hook.checkout / "new" / "a.py")}})
    hook.send("PostToolUse", "Write", "toolu_4", {"tool_input": {"file_path": str(trusted_tmp / "b.py")}})
    hook.send("PostToolUse", "NotebookEdit", "toolu_5",
              {"tool_input": {"notebook_path": str(hook.checkout / "c.ipynb")}})
    hook.send("PostToolUse", "Edit", "toolu_6", {"tool_input": {"file_path": "relative.py"}})
    hook.send("PostToolUse", "Read", "toolu_7", {"tool_input": {"file_path": str(hook.checkout / "a.py")}})
    found = hook.records()
    facts = [r["source_metadata"] for r in found]

    assert facts[0]["call_ref"] == facts[1]["call_ref"] != facts[2]["call_ref"]
    assert facts[0]["cwd_ref"] == facts[1]["cwd_ref"] != facts[2]["cwd_ref"]
    assert [f.get("edit_inside") for f in facts] == [None, None, None, True, False, True, False, None]
    assert "call_ref" not in facts[7]
    assert all(str(f.get("call_ref", "sha256:")).startswith("sha256:") for f in facts)
    assert "toolu_one" not in json.dumps(facts) and str(hook.checkout) not in json.dumps(facts)


def test_events_without_a_session_carry_no_call_reference(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    hook.send("PreToolUse", "Bash", "toolu_one", {"tool_input": {"command": "pytest"}, "session_id": None})
    [record] = hook.records()
    assert "call_ref" not in record["source_metadata"]


@pytest.mark.parametrize("output", ["<private>never closed", "x" * 1_200_000], ids=["filter", "oversized"])
def test_a_refused_notification_leaves_a_gap_in_its_own_place(trusted_tmp: Path, output: str) -> None:
    hook = _Hook(trusted_tmp)
    hook.send("PreToolUse", "Bash", "toolu_one", {"tool_input": {"command": "pytest"}})
    for _ in range(2):  # a repeat of the same notification changes nothing
        hook.send("PostToolUse", "Bash", "toolu_one", {"tool_response": {"stdout": output}})
    hook.send("PreToolUse", "Bash", "toolu_two", {"tool_input": {"command": "pytest"}})
    found = hook.records()
    assert [(r["record_kind"], r["sequence"]) for r in found] == [("event", 1), ("capture_gap", 2), ("event", 3)]
    assert found[1]["reason"] == "privacy_rejected"
    assert "never closed" not in json.dumps(found)


def test_an_event_that_quotes_the_session_id_is_kept_without_it(trusted_tmp: Path) -> None:
    """Claude Code adds ``originSessionId`` to the notes it saves, so the result of that Write quotes it."""
    hook = _Hook(trusted_tmp)
    note = "type: project\noriginSessionId: sess-facts\n"
    hook.send("PostToolUse", "Write", "toolu_one", {
        "tool_input": {"file_path": str(hook.checkout / "sess-facts" / "note.md"), "content": "kept"},
        "tool_response": {"content": note, "lines": [{"sess-facts": ["at sess-facts"]}], "ok": True, "n": 3},
    })
    [record] = hook.records()
    said = record["payload"]["tool_response"]
    assert record["record_kind"] == "event" and record["source_metadata"]["edit_inside"] is True
    assert said["content"] == note.replace("sess-facts", "[session]")
    assert (said["lines"], said["ok"], said["n"]) == ([{"[session]": ["at [session]"]}], True, 3)
    assert not [p for p in hook.outbox.rglob("*") if p.is_file() and b"sess-facts" in p.read_bytes()]


def test_a_notification_the_brain_does_not_collect_leaves_no_gap(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    hook.send("PreCompact", "Bash", "toolu_one", {})
    assert not hook.outbox.exists() or hook.records() == []


def test_a_gap_never_carries_a_host_event_id_that_holds_the_session(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    hook.send("PreToolUse", "Bash", "toolu_one", {"tool_input": {"command": "x"}, "event_id": "ev-sess-facts-1"})
    assert [r["record_kind"] for r in hook.records()] == ["capture_gap"]
    assert not [p for p in hook.outbox.rglob("*") if p.is_file() and b"sess-facts" in p.read_bytes()]


@pytest.mark.parametrize("acknowledged", [False, True])
def test_a_repeat_after_the_settings_changed_is_the_same_notification(trusted_tmp: Path, acknowledged: bool) -> None:
    from superbrain.ports.capture import CaptureBatchAck

    hook = _Hook(trusted_tmp)
    log = trusted_tmp / "hook.log"

    def send(command: str) -> None:
        payload = {"session_id": "s-1", "cwd": str(hook.checkout), "hook_event_name": "PreToolUse",
                   "tool_name": "Bash", "tool_use_id": "toolu_one", "tool_input": {"command": command},
                   "timestamp": "2026-12-23T09:00:00Z"}
        assert run_hook(json.dumps(payload).encode(), outbox_dir=hook.outbox, default_harness_id="claude-code",
                        checkout_root=hook.checkout, profile_path=hook.profile, cap_ns=20_000_000_000, log_path=log,
                        spool_factory=lambda _d: hook.spool()) == 0

    send("pytest")
    [first] = hook.records()
    if acknowledged:
        hook.spool().apply_ack(CaptureBatchAck(
            producer_stream=first["producer_stream"], repo_id="r", checkout_id="c", committed_event_sequences=(1,),
            contiguous_event_acked_through=1, acked_producer_gap_sequences=(), accepted_count=1, deduped_count=0))
    settings = hook.checkout / ".claude"
    settings.mkdir()
    os_adapters().permissions.secure_directory(settings)
    (settings / "settings.json").write_bytes(b'{"hooks": {}}')
    send("pytest")
    assert hook.records() == ([] if acknowledged else [first])
    assert not log.exists()
    send("another command")  # the same id for something else is still refused
    assert "idempotency_conflict" in log.read_text()


def test_a_refused_notification_leaves_its_gap_when_another_hook_took_the_slot_first(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    hook.send("PreToolUse", "Bash", "toolu_one", {"tool_input": {"command": "x"}})

    class _Raced(OutboxSpool):
        def enqueue_fallback_gap(self, **kwargs: Any) -> str | None:
            hook.send("PreToolUse", "Bash", "toolu_two", {"tool_input": {"command": "y"}})
            return super().enqueue_fallback_gap(**kwargs)

    payload = {"session_id": "sess-facts", "cwd": str(hook.checkout), "hook_event_name": "PostToolUse",
               "tool_name": "Bash", "tool_use_id": "toolu_one", "tool_response": {"stdout": "<private>open"}}
    assert run_hook(json.dumps(payload).encode(), outbox_dir=hook.outbox, default_harness_id="claude-code",
                    checkout_root=hook.checkout, profile_path=hook.profile, cap_ns=20_000_000_000,
                    spool_factory=lambda d: _Raced(d, permissions=os_adapters().permissions)) == 0
    assert [(r["record_kind"], r["sequence"]) for r in hook.records()] == [
        ("event", 1), ("event", 2), ("capture_gap", 3)]


def test_nothing_a_refused_notification_said_is_kept(trusted_tmp: Path) -> None:
    hook = _Hook(trusted_tmp)
    for name in ("password=hunter2secret", "ev-valid-hunter2secret"):
        hook.send("PostToolUse", "Bash", name, {"tool_response": {"stdout": "<private>open"}, "event_id": name})
    assert [r["record_kind"] for r in hook.records()] == ["capture_gap", "capture_gap"]
    assert not [p for p in hook.outbox.rglob("*") if p.is_file() and b"hunter2secret" in p.read_bytes()]


def test_a_repeat_of_what_the_previous_version_queued_is_accepted(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """That version kept the digest of the whole record, which had no call reference and no time of the hook."""
    from superbrain.composition import _hook_adapter_bridge
    from superbrain.core.canonical import canonical_json, digest_bytes
    from superbrain.ports.capture import CaptureBatchAck
    from superbrain.storage import _outbox_io

    def whole_record(record: dict[str, Any]) -> str:
        known = {key: value for key, value in record["source_metadata"].items() if key != "hook_at"}
        return digest_bytes(canonical_json({**record, "source_metadata": known}))

    hook = _Hook(trusted_tmp)
    body = {"tool_input": {"command": "x"}}
    with monkeypatch.context() as earlier:
        earlier.setattr(_hook_adapter_bridge, "_call_facts", lambda *_a, **_k: {})
        earlier.setattr(_outbox_io, "replay_digest", whole_record)
        hook.send("PreToolUse", "Bash", "toolu_one", body)
    [first] = hook.records()
    hook.spool().apply_ack(CaptureBatchAck(
        producer_stream=first["producer_stream"], repo_id="r", checkout_id="c", committed_event_sequences=(1,),
        contiguous_event_acked_through=1, acked_producer_gap_sequences=(), accepted_count=1, deduped_count=0))
    log = trusted_tmp / "hook.log"
    payload = {"session_id": "sess-facts", "cwd": str(hook.checkout), "hook_event_name": "PreToolUse",
               "tool_name": "Bash", "tool_use_id": "toolu_one", "timestamp": "2026-12-23T09:00:00Z", **body}
    assert run_hook(json.dumps(payload).encode(), outbox_dir=hook.outbox, default_harness_id="claude-code",
                    checkout_root=hook.checkout, profile_path=hook.profile, cap_ns=20_000_000_000, log_path=log,
                    spool_factory=lambda _d: hook.spool()) == 0
    assert hook.records() == [] and not log.exists()


@pytest.mark.parametrize("code", ["DEADLINE_EXCEEDED", "STORAGE_FULL"])
def test_a_lost_event_leaves_its_gap_when_another_hook_took_the_slot_first(trusted_tmp: Path, code: str) -> None:
    from superbrain.core.errors import BrainError, ErrorCode

    hook = _Hook(trusted_tmp)

    class _Raced(OutboxSpool):
        def enqueue_hook_event(self, **kwargs: Any) -> Any:
            kwargs["build_event"](1, "ev-tried", kwargs["fallback_recorded_at"])
            hook.send("PreToolUse", "Bash", "toolu_two", {"tool_input": {"command": "y"}})
            raise BrainError(ErrorCode[code], "stopped")

    payload = {"session_id": "sess-facts", "cwd": str(hook.checkout), "hook_event_name": "PreToolUse",
               "tool_name": "Bash", "tool_use_id": "toolu_one", "tool_input": {"command": "x"}}
    assert run_hook(json.dumps(payload).encode(), outbox_dir=hook.outbox, default_harness_id="claude-code",
                    checkout_root=hook.checkout, profile_path=hook.profile, cap_ns=20_000_000_000,
                    spool_factory=lambda d: _Raced(d, permissions=os_adapters().permissions)) == 0
    assert [(r["record_kind"], r["sequence"]) for r in hook.records()] == [("event", 1), ("capture_gap", 2)]
