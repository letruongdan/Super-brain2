"""SP5 step 1: a failed command travels hook -> privacy filter -> outbox -> daemon -> store, where the red-to-green
pair is read back."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.application._privacy_rules import REDACTED
from superbrain.composition.hook_entry import run_hook
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.domain.capture.command_proof import find_red_green_pairs
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_capture_ack_and_crash_matrix import _setup_capture_and_cli
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import TransportTestDomain, open_test_loopback_transport

_SESSION = "11111111-2222-3333-4444-555555555555"
_OK = {"stdout": "check ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
_RED = {"error": "Exit code 1\nAssertionError: add(2, 3) must be 5", "is_interrupt": False, "duration_ms": 600}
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

    def __init__(self, repo: Path, outbox: Path, stream: str, *, session: str | None = _SESSION) -> None:
        self.repo, self.outbox, self.stream, self.session, self.calls = repo, outbox, stream, session, 0

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK)

    def send(self, name: str, body: dict[str, Any], call_id: str) -> None:
        payload = {"session_id": self.session, "cwd": str(self.repo), "hook_event_name": name,
                   "permission_mode": "default", "tool_use_id": call_id, **body}
        assert run_hook(json.dumps(payload).encode(), outbox_dir=self.outbox, default_harness_id="claude-code",
                        checkout_root=self.repo, producer_stream=self.stream, spool_factory=lambda _d: self.spool(),
                        cap_ns=20_000_000_000) == 0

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

    red = _RED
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

    [pair] = find_red_green_pairs(stored, checkout_root=str(repo.resolve()))
    assert pair.red.after.record.payload["error"] == red["error"]
    assert (pair.red.after.record.sequence, pair.green.after.record.sequence) == (4, 9)
    assert all(e.record.source_metadata == {} for e in stored)  # the hook records nothing extra for the pair
    assert [e.record.sequence for e in pair.edits] == [5]
    # No Claude Code hook event carries a host version today, so the daemon cannot call the host verified.
    assert not pair.host_verified
    assert _SESSION not in json.dumps([e.record.to_dict() for e in stored])


def _staged(host: _Host) -> list[StagedCaptureEvent]:
    """The outbox frames as the store would return them, without a daemon."""
    staged = []
    for entry in host.spool().read_pending(limit=50):
        assert entry.record_kind == "event"
        raw = {k: v for k, v in json.loads(entry.payload_json).items() if k != "record_kind"}
        body = canonical_json(raw["payload"])
        staged.append(StagedCaptureEvent(CaptureEventRecord(**raw), body, digest_bytes(body), "unknown", "unverified"))
    return staged


def test_the_pair_is_read_from_what_the_hook_wrote(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-read")
    for tool in ("Bash", "PowerShell"):
        host.command("python check.py", _RED, tool=tool)
        host.edit(_FIXED)
        host.command("python check.py", {"tool_response": _OK}, tool=tool)
    staged = _staged(host)
    assert {e.record.payload["tool_use_id"] for e in staged if "command" in str(e.record.payload)} == {REDACTED}
    pairs = find_red_green_pairs(staged, checkout_root=str(repo.resolve()))
    # The filter usually hides an absolute path, and the pair then says it does not know where the edit was.
    hidden = [REDACTED in str(p.edits[0].record.payload["tool_input"]) for p in pairs]
    assert [p.edit_in_checkout for p in pairs] == [not h for h in hidden]
    assert len(pairs) == 2


def test_events_without_a_session_give_no_pair(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-anon", session=None)
    host.command("python check.py", _RED)
    host.edit(_FIXED)
    host.command("python check.py", {"tool_response": _OK})
    staged = _staged(host)
    assert len(staged) == 5
    assert find_red_green_pairs(staged, checkout_root=str(repo.resolve())) == ()
