"""SP5 step 1: a failed command travels hook -> privacy filter -> outbox -> daemon -> store, with a source snapshot
that sees content changes and nothing else."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.locks import OUTBOX_FILE_LOCK
from superbrain.adapters.os.source_snapshot import source_snapshot
from superbrain.composition.hook_entry import run_hook
from superbrain.domain.capture.command_proof import COMMAND_OBSERVATION_KEY, find_red_green_pairs
from superbrain.ports.capture import CaptureEventRecord, StagedCaptureEvent
from superbrain.storage.outbox import OutboxSpool
from tests.integration.test_capture_ack_and_crash_matrix import _setup_capture_and_cli
from tests.support.inc2_cli import get_shared_t7_transport_template
from tests.support.inc2_transport import TransportTestDomain, open_test_loopback_transport

_SESSION = "11111111-2222-3333-4444-555555555555"
_OK = {"stdout": "check ok", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False}
_BROKEN, _FIXED = "def add(a, b):\n    return a - b\n", "def add(a, b):\n    return a + b\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=repo, check=True,
                   capture_output=True, timeout=30)


def _write(path: Path, text: str) -> None:
    path.write_bytes(text.encode())


@pytest.fixture
def repo(trusted_tmp: Path) -> Path:
    root = trusted_tmp / "checkout"
    root.mkdir()
    os_adapters().permissions.secure_directory(root)
    _write(root / ".gitignore", "ignored.txt\n")
    _write(root / "calc.py", _BROKEN)
    _write(root / "other.py", "x = 1\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "fixture")
    return root


def _snap(root: Path, budget_s: float = 20.0) -> tuple[str | None, str | None]:
    return source_snapshot(root, deadline_ns=time.monotonic_ns() + int(budget_s * 1e9))


def test_the_snapshot_follows_content_and_not_git_bookkeeping(repo: Path) -> None:
    start, error = _snap(repo)
    assert start is not None and error is None
    _write(repo / "ignored.txt", "noise\n")
    os.utime(repo / "other.py", (1, 1))
    assert _snap(repo) == (start, None)

    _write(repo / "calc.py", _FIXED)
    _write(repo / "new.py", "y = 2\n")
    fixed, _ = _snap(repo)
    assert fixed not in (None, start)
    _git(repo, "add", "-A")
    assert _snap(repo) == (fixed, None)  # staging and committing change no content
    _git(repo, "commit", "-qm", "fix")
    assert _snap(repo) == (fixed, None)

    (repo / "new.py").unlink()
    without_new, _ = _snap(repo)
    assert without_new not in (None, fixed)
    _write(repo / "calc.py", _BROKEN)
    assert _snap(repo) == (start, None)  # the same content again has the same digest


def test_committing_a_crlf_file_under_autocrlf_changes_nothing(repo: Path) -> None:
    _git(repo, "config", "core.autocrlf", "true")
    _write(repo / "calc.py", _FIXED.replace("\n", "\r\n"))
    dirty, error = _snap(repo)
    assert dirty is not None and error is None
    _git(repo, "commit", "-qam", "fix")
    assert _snap(repo) == (dirty, None)


def test_content_that_cannot_be_read_exactly_gives_a_reason_and_no_digest(repo: Path, trusted_tmp: Path) -> None:
    assert _snap(repo, budget_s=-1) == (None, "timeout")
    plain = trusted_tmp / "not-a-repo"
    plain.mkdir()
    assert _snap(plain) == (None, "git_failed")
    nested = repo / "vendored"
    nested.mkdir()
    _write(nested / "a.txt", "a\n")
    _git(nested, "init", "-q")
    _git(nested, "add", "-A")
    _git(nested, "commit", "-qm", "nested")
    assert _snap(repo) == (None, "nested_repository")


def test_git_is_never_taken_from_the_checkout_or_from_inherited_git_variables(
    repo: Path, trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _snap(repo)
    planted = repo / ("git.exe" if sys.platform == "win32" else "git")
    _write(repo / ".gitignore", f"ignored.txt\n{planted.name}\n")
    expected = _snap(repo)
    _write(planted, "#!/bin/sh\nexit 0\n")
    planted.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(repo), ".", "", os.environ["PATH"]]))
    monkeypatch.setenv("GIT_DIR", str(trusted_tmp / "elsewhere"))
    monkeypatch.chdir(repo)
    assert expected[0] is not None
    assert _snap(repo) == expected
    monkeypatch.setenv("PATH", str(repo))
    assert _snap(repo) == (None, "git_unavailable")


@pytest.mark.skipif(sys.platform == "win32", reason="creating a symlink needs a privilege on Windows")
def test_an_untracked_link_is_hashed_as_a_link(repo: Path, trusted_tmp: Path) -> None:
    outside = trusted_tmp / "outside.txt"
    _write(outside, "one\n")
    (repo / "link").symlink_to(outside)
    linked, error = _snap(repo)
    assert linked is not None and error is None
    _write(outside, "two\n")
    assert _snap(repo) == (linked, None)
    _git(repo, "add", "-A")
    assert _snap(repo) == (linked, None)


class _Host:
    """Feeds the hook what Claude Code sends, in the order it sends it."""

    def __init__(self, repo: Path, outbox: Path, stream: str) -> None:
        self.repo, self.outbox, self.stream, self.calls = repo, outbox, stream, 0

    def spool(self) -> OutboxSpool:
        return OutboxSpool(self.outbox, permissions=os_adapters().permissions, file_lock=OUTBOX_FILE_LOCK)

    def send(self, name: str, body: dict[str, Any], call_id: str) -> None:
        payload = {"session_id": _SESSION, "cwd": str(self.repo), "hook_event_name": name,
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
    assert [o is not None for o in observed] == [False, False, True, True, False, False, False, True, True]
    # No Claude Code hook event carries a host version today, so the daemon cannot call the host verified.
    assert not pair.host_verified
    assert _SESSION not in json.dumps([e.record.to_dict() for e in stored])


def test_a_retried_notification_keeps_its_first_observation(trusted_tmp: Path, repo: Path) -> None:
    host = _Host(repo, trusted_tmp / "outbox", "sp5-retry")
    body = {"tool_name": "Bash", "tool_input": {"command": "python check.py"}, "error": "Exit code 1\n",
            "is_interrupt": False}
    host.send("PostToolUseFailure", body, "toolu_1")
    _write(repo / "calc.py", _FIXED)
    host.send("PostToolUseFailure", body, "toolu_1")
    [entry] = host.spool().read_pending(limit=5)
    observation = json.loads(entry.payload_json)["source_metadata"][COMMAND_OBSERVATION_KEY]
    _write(repo / "calc.py", _BROKEN)
    assert observation["source_snapshot"] == _snap(repo)[0]


def test_a_snapshot_that_runs_out_of_time_still_captures_the_failure(
    trusted_tmp: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from superbrain.composition import _hook_adapter_bridge as bridge

    monkeypatch.setattr(bridge, "_SNAPSHOT_BUDGET_NS", 0)
    host = _Host(repo, trusted_tmp / "outbox", "sp5-slow")
    host.command("python check.py", {"error": "Exit code 1\n", "is_interrupt": False})
    entries = host.spool().read_pending(limit=5)
    assert [e.record_kind for e in entries] == ["event", "event"]
    observation = json.loads(entries[1].payload_json)["source_metadata"][COMMAND_OBSERVATION_KEY]
    assert (observation["outcome"], observation["exit_code"]) == ("failed", 1)
    assert (observation["source_snapshot"], observation["snapshot_error"]) == (None, "timeout")


def test_the_snapshot_never_uses_the_time_kept_for_the_durable_write(repo: Path) -> None:
    from superbrain.composition._hook_adapter_bridge import _SNAPSHOT_RESERVE_NS, prepare_native_hook

    payload = {"session_id": _SESSION, "cwd": str(repo), "hook_event_name": "PreToolUse", "tool_use_id": "toolu_1",
               "tool_name": "Bash", "tool_input": {"command": "python check.py"}}

    def _observed(left_ns: int) -> Any:
        prep = prepare_native_hook(payload, os_=os_adapters(), default_harness_id="claude-code", checkout_root=repo,
                                   deadline_ns=time.monotonic_ns() + left_ns)
        assert prep.build_record is not None
        record = prep.build_record(1, "ev-1", prep.fallback_recorded_at)
        assert isinstance(record, CaptureEventRecord)
        return record.source_metadata[COMMAND_OBSERVATION_KEY]

    assert _observed(_SNAPSHOT_RESERVE_NS)["snapshot_error"] == "timeout"
    assert _observed(60_000_000_000)["snapshot_error"] is None
