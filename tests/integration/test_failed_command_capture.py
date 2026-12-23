"""SP5 step 1: a failed command travels hook -> privacy filter -> outbox -> daemon -> store, and a retried
notification gives the same record whatever happened to the checkout in between."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.application._privacy_rules import REDACTED
from superbrain.composition import _hook_adapter_bridge
from superbrain.composition.hook_entry import run_hook
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.domain.capture.command_proof import COMMAND_OBSERVATION_KEY, SOURCE_EDIT_KEY, find_red_green_pairs
from superbrain.ports.capture import MAX_CAPTURE_ENTRY_BYTES, CaptureEventRecord, StagedCaptureEvent
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_capture_ack_and_crash_matrix import _setup_capture_and_cli
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import TransportTestDomain, open_test_loopback_transport

_SESSION = "11111111-2222-3333-4444-555555555555"
_OK = {"stdout": "check ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
_BROKEN, _FIXED = "def add(a, b):\n    return a - b\n", "def add(a, b):\n    return a + b\n"


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode())


@pytest.fixture
def repo(trusted_tmp: Path) -> Path:
    root = trusted_tmp / "checkout"
    root.mkdir()
    os_adapters().permissions.secure_directory(root)
    _write(root / "calc.py", _BROKEN)
    return root


class _Host:
    """Feeds the hook what Claude Code sends, in the order it sends it."""

    def __init__(self, repo: Path, outbox: Path, stream: str) -> None:
        self.repo, self.outbox, self.stream, self.calls = repo, outbox, stream, 0

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK)

    def send(self, name: str, body: dict[str, Any], call_id: str, *, log: Path | None = None) -> None:
        payload = {"session_id": _SESSION, "cwd": str(self.repo), "hook_event_name": name,
                   "permission_mode": "default", "tool_use_id": call_id, **body}
        assert run_hook(json.dumps(payload).encode(), outbox_dir=self.outbox, default_harness_id="claude-code",
                        checkout_root=self.repo, producer_stream=self.stream, spool_factory=lambda _d: self.spool(),
                        cap_ns=20_000_000_000, log_path=log) == 0

    def command(self, command: str, result: dict[str, Any], *, tool: str = "Bash") -> None:
        self.calls += 1
        call_id = f"toolu_01WLWYMikJ9pPB9vGH6gEet{self.calls}"
        body = {"tool_name": tool, "tool_input": {"command": command, "description": "Run the check"}}
        self.send("PreToolUse", body, call_id)
        self.send("PostToolUseFailure" if "error" in result else "PostToolUse", {**body, **result}, call_id)

    def edit(self, text: str) -> None:
        _write(self.repo / "calc.py", text)
        self.calls += 1
        self.send("PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": str(self.repo / "calc.py")},
                                  "tool_response": {"originalFile": _BROKEN}}, f"toolu_edit{self.calls}")


def test_a_red_to_green_pair_reaches_the_store_through_the_real_capture_path(trusted_tmp: Path, repo: Path) -> None:
    from superbrain.cli_api.capture_client import CaptureClient
    from superbrain.composition.capture_drain_entry import drain_outbox

    red = {"error": "Exit code 1\nAssertionError: add(2, 3) must be 5", "is_interrupt": False, "duration_ms": 600}
    host = _Host(repo, trusted_tmp / "outbox", "sp5-step1")
    host.command("python check.py | cat", {"tool_response": {**_OK, "stdout": "AssertionError"}})
    host.command("python check.py", red)
    host.edit(_FIXED)
    host.command("python check.py | cat", {"tool_response": _OK})
    host.command("python check.py", {"tool_response": _OK})

    tpl = get_shared_t7_transport_template()
    ws = tpl.ws_a
    assert ws is not None
    with open_test_loopback_transport(tpl, name="sp5-step1", domain=TransportTestDomain(ws_a=ws)) as h:
        cap, _cli = _setup_capture_and_cli(h, ws, stream=host.stream)
        ack = drain_outbox(host.spool(), client=CaptureClient(h.open_client()), target=h.make_target(),
                           producer_stream=host.stream, repo_id=ws.repo_id, checkout_id=ws.checkout_id,
                           token=cap.token)
        assert ack is not None and ack.accepted_count == 9
        stored: list[StagedCaptureEvent] = []

        def _read() -> None:
            session: Any = h.loop._session
            store = session._rt.store
            rows = store._db.execute(
                "SELECT event_id, sequence, harness_id, kind, recorded_at, payload_digest, session_ref, "
                "source_metadata_json, source, source_verification FROM capture_events "
                "WHERE producer_stream = ? ORDER BY sequence", (host.stream,)).fetchall()
            for r in rows:
                body = store.cas.read(str(r[5]))
                stored.append(StagedCaptureEvent(
                    CaptureEventRecord(event_id=r[0], producer_stream=host.stream, sequence=r[1], harness_id=r[2],
                                       kind=r[3], recorded_at=r[4], payload=json.loads(body), session_ref=r[6],
                                       source_metadata=json.loads(r[7])),
                    body, str(r[5]), r[8], r[9]))

        h.loop.run_owner_action(_read).result(timeout=20)

    [pair] = find_red_green_pairs(stored)
    assert pair.red.after.record.payload["error"] == red["error"]
    assert (pair.red.after.record.sequence, pair.green.after.record.sequence) == (4, 9)
    observed = [e.record.source_metadata.get(COMMAND_OBSERVATION_KEY) for e in stored]
    assert [o is not None for o in observed] == [True, True, True, True, False, True, True, True, True]
    assert [e.record.sequence for e in pair.edits] == [5]
    # No Claude Code hook event carries a host version today, so the daemon cannot call the host verified.
    assert not pair.host_verified
    assert _SESSION not in json.dumps([e.record.to_dict() for e in stored])


def test_a_retry_after_a_crash_completes_the_reserved_event(
    trusted_tmp: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The slot is reserved, the frame is never published, the checkout changes, and the host sends it again."""
    host = _Host(repo, trusted_tmp / "outbox", "sp5-retry")
    body = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}, "error": "Exit code 1\n",
            "is_interrupt": False}
    with monkeypatch.context() as m:
        def _die(*_a: object, **_k: object) -> None:
            raise BrainError(ErrorCode.IO_ERROR, "crash before publish")

        m.setattr(OutboxSpool, "_atomic_publish_frame", _die)
        host.send("PostToolUseFailure", body, "toolu_1")
    assert host.spool().read_pending(limit=5) == []
    _write(repo / "calc.py", _FIXED)
    log = trusted_tmp / "hook.log"
    host.send("PostToolUseFailure", body, "toolu_1", log=log)
    [entry] = host.spool().read_pending(limit=5)
    assert entry.sequence == 1
    host.send("PostToolUseFailure", body, "toolu_1", log=log)  # and once more after it was published
    assert host.spool().read_pending(limit=5) == [entry]
    assert not log.exists()  # neither retry was refused as a conflict
    host.send("PostToolUseFailure", {**body, "error": "Exit code 2\n"}, "toolu_1", log=log)
    assert "idempotency_conflict" in log.read_text()  # a different notification still is
    assert host.spool().read_pending(limit=5) == [entry]


def test_calls_the_privacy_filter_makes_look_alike_are_still_told_apart(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-ids")
    body = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}}
    host.send("PreToolUse", body, "toolu_01WLWYMikJ9pPB9vGH6gEet1")
    host.send("PostToolUse", {**body, "tool_response": _OK}, "toolu_01WLWYMikJ9pPB9vGH6gEet2")
    records = [json.loads(e.payload_json) for e in host.spool().read_pending(limit=5)]
    assert [r["payload"]["tool_use_id"] for r in records] == [REDACTED, REDACTED]
    calls = [r["source_metadata"][COMMAND_OBSERVATION_KEY]["call_digest"] for r in records]
    assert None not in calls and len(set(calls)) == 2


def test_a_slot_reserved_by_the_hook_before_sp5_is_completed(
    trusted_tmp: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The earlier hook built the same record without an observation; its reservation must survive the upgrade."""
    host = _Host(repo, trusted_tmp / "outbox", "sp5-upgrade")
    body = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}}
    log = trusted_tmp / "hook.log"
    with monkeypatch.context() as m:
        def _die(*_a: object, **_k: object) -> None:
            raise BrainError(ErrorCode.IO_ERROR, "crash before publish")

        m.setattr(_hook_adapter_bridge, "_observations", lambda *_a, **_k: {})
        host.send("PostToolUse", {**body, "tool_response": _OK}, "toolu_0")
        m.setattr(OutboxSpool, "_atomic_publish_frame", _die)
        host.send("PreToolUse", body, "toolu_1")
    assert len(host.spool().read_pending(limit=5)) == 1
    host.send("PreToolUse", body, "toolu_1", log=log)
    host.send("PostToolUse", {**body, "tool_response": _OK}, "toolu_0", log=log)
    entries = host.spool().read_pending(limit=5)
    assert [(e.sequence, e.record_kind) for e in entries] == [(1, "event"), (2, "event")]
    assert all(json.loads(e.payload_json)["source_metadata"] == {} for e in entries)
    assert not log.exists()
    host.send("PreToolUse", {**body, "tool_input": {"command": "python other.py"}}, "toolu_1", log=log)
    assert "idempotency_conflict" in log.read_text()


@pytest.mark.parametrize("why", ["size", "session"])
def test_an_observation_that_cannot_be_stored_never_costs_the_event(
    trusted_tmp: Path, repo: Path, why: str
) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-optional")
    body: dict[str, Any] = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}}
    if why == "session":
        body["session_id"] = "before"  # the privacy gate refuses a record that holds the session id anywhere
    else:
        host.send("PreToolUse", {**body, "pad": []}, "toolu_0")
        size = len(host.spool().read_pending(limit=1)[0].payload_json)
        plain = size - len('"command_observation":') - 250
        body["pad"] = ["x" * 60_000] * ((MAX_CAPTURE_ENTRY_BYTES - plain) // 60_003)
        body["pad"].append("x" * ((MAX_CAPTURE_ENTRY_BYTES - plain) % 60_003 - 60))
    host.send("PreToolUse", body, "toolu_1")
    entry = host.spool().read_pending(limit=5)[-1]
    assert entry.record_kind == "event"
    assert COMMAND_OBSERVATION_KEY not in json.loads(entry.payload_json)["source_metadata"]


def test_a_notification_the_privacy_filter_refuses_leaves_a_gap(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-refused")
    body = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}, "is_interrupt": False}
    host.send("PostToolUseFailure", {**body, "error": "Exit code 1\n" + "x" * 65_536}, "toolu_1")
    host.send("PreToolUse", {**body, "tool_input": {"command": "python check.py"}}, "toolu_2")
    entries = host.spool().read_pending(limit=5)
    assert [(e.sequence, e.record_kind) for e in entries] == [(1, "capture_gap"), (2, "event")]
    assert json.loads(entries[0].payload_json)["reason"] == "privacy_rejected"
    assert "xxxx" not in entries[0].payload_json


def test_the_observation_describes_the_payload_that_is_stored(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-nested")
    shell = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}, "tool_response": _OK}
    host.send("PostToolUse", {**shell, "payload": {"tool_name": "Read", "tool_input": {}}}, "toolu_1")
    [entry] = host.spool().read_pending(limit=5)
    assert json.loads(entry.payload_json)["source_metadata"] == {}


def test_a_call_without_a_session_has_no_identity(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-anon")
    body = {"session_id": None, "tool_name": "Bash", "tool_input": {"command": "python check.py"}}
    host.send("PreToolUse", body, "toolu_1")
    host.send("PostToolUse", {"session_id": None, "tool_name": "Write",
                              "tool_input": {"file_path": str(repo / "a.py")}}, "toolu_2")
    command, edit = [json.loads(e.payload_json)["source_metadata"] for e in host.spool().read_pending(limit=5)]
    assert command[COMMAND_OBSERVATION_KEY]["call_digest"] is None
    assert SOURCE_EDIT_KEY not in edit


def test_only_a_file_inside_the_checkout_counts_as_an_edit(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-edits")
    sibling = Path(f"{repo}-other")
    paths = [repo / "sub" / "a.py", sibling / "a.py", Path(f"{repo}{os.sep}..{os.sep}a.py"), Path("a.py"),
             Path(f"{repo}{os.sep}a\x01.py")]
    for i, path in enumerate(paths):
        host.send("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": str(path)}}, f"toolu_{i}")
    records = [json.loads(e.payload_json) for e in host.spool().read_pending(limit=9)]
    assert [SOURCE_EDIT_KEY in r["source_metadata"] for r in records] == [True, False, False, False, False]


def test_an_event_with_a_malformed_tool_name_is_still_captured(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-odd")
    host.send("PostToolUse", {"tool_name": ["Bash"], "tool_input": {"command": "x"}}, "toolu_1")
    assert len(host.spool().read_pending(limit=5)) == 1
