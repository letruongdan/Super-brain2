"""Integration tests for SP4-5 M2 two-host rehearsal harness and receipt sanitization."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, cast

import pytest

from scripts import _m2_helpers as m2_helpers
from scripts._m2_helpers import redact_text, sanitize_json
from scripts.rehearse_m2 import main, run_m2_rehearsal


def test_rehearse_m2_native_refuses_without_owner_approval(
    tmp_path: Path,
    capsys: Any,
) -> None:
    """Native M2 mode fails closed unless ``--owner-approved`` is explicitly supplied."""
    rc = main(["--mode", "native", "--work-dir", str(tmp_path / "m2-native-gate")])
    captured = capsys.readouterr()
    assert rc == 2
    assert "native_rehearsal_requires_owner_approval" in captured.err


def test_redact_text_and_sanitize_json_masks_windows_paths_and_tokens() -> None:
    """Receipt sanitizer masks mixed-case Windows/POSIX paths, arbitrary home dirs, and API/bearer tokens."""
    replacements = [
        (r"C:\Users\ExampleUser", "<USER_HOME>"),
        ("secret-token-value-1234", "<CRED_TOKEN>"),
    ]
    payload = {
        "win_path": r"c:\users\exampleuser\repo\state.json",
        "win_space_path": r"C:\Users\First Last\secret\file.txt",
        "posix_path": "C:/Users/ExampleUser/nested",
        "posix_space_path": "/home/first last/dev/x",
        "agent_messages": [r"Read C:\Users\AnotherUser\secret\file.txt and /home/alice/dev/x"],
        "stdout": (
            "auth sk-or-v1-abc1234567890xyz sk-proj-1234567890abcdef1234 "
            "Bearer my-live-jwt-token-99 Bearer abc123+/def456=="
        ),
        "nested": ["Bearer secret-token-value-1234", 42, True],
    }
    sanitized = cast(dict[str, Any], sanitize_json(payload, replacements))
    assert sanitized["win_path"] == r"<USER_HOME>\repo\state.json"
    assert sanitized["win_space_path"] == r"<USER_HOME>\secret\file.txt"
    assert sanitized["posix_path"] == "<USER_HOME>/nested"
    assert sanitized["posix_space_path"] == "<USER_HOME>/dev/x"
    msg = cast(list[str], sanitized["agent_messages"])[0]
    assert "AnotherUser" not in msg and "alice" not in msg and "<USER_HOME>" in msg
    out_s = str(sanitized["stdout"])
    assert (
        "sk-or-v1-" not in out_s
        and "sk-proj-" not in out_s
        and "my-live-jwt-token-99" not in out_s
        and "abc123+/def456==" not in out_s
    )
    assert sanitized["nested"] == ["Bearer <CRED_TOKEN>", 42, True]
    assert "ExampleUser" not in redact_text("C:/Users/ExampleUser/x", replacements)


def test_rehearse_m2_fixture_all_criteria_and_redaction(trusted_tmp: Path) -> None:
    """Deterministic ``--mode fixture`` proves all 5 M2 criteria, controls, and sanitization."""
    work_dir = trusted_tmp / "m2_fixture_run"
    out_path = trusted_tmp / "receipts" / "fixture-m2-receipt.json"
    receipt = run_m2_rehearsal(work_dir, mode="fixture", output_path=out_path)

    assert receipt["passed"] is True
    assert receipt["receipt_kind"] == "fixture"
    assert "does not establish general skill utility" in str(receipt["claim_scope"])

    criteria = cast(dict[str, Any], receipt["criteria"])
    c1 = cast(dict[str, Any], criteria["1_repo_x_creation_and_availability"])
    pre = cast(dict[str, Any], c1["repo_y_pre_approval_denied"])
    assert pre["omitted_from_prepare_task"] is True
    assert pre["direct_get_artifact_error_code"] == "not_found"

    promo = cast(dict[str, Any], c1["real_skill_promote_approval"])
    assert promo["status"] == "committed"
    repo_x_ref = cast(dict[str, Any], cast(dict[str, Any], c1["repo_x_creation"])["skill_ref"])
    owner_ref = cast(dict[str, Any], promo["owner_skill_ref"])
    assert owner_ref["skill_id"] == repo_x_ref["skill_id"]

    levels = cast(dict[str, Any], c1["repo_y_5_level_evidence"])
    assert cast(dict[str, Any], levels["1_selected"])["nominated_skill_ref"] == owner_ref
    assert cast(dict[str, Any], levels["2_served"])["skill_id"] == owner_ref["skill_id"]
    ack = cast(dict[str, Any], levels["3_read_ack"])
    assert ack["matched_exact_delivery"] is True
    assert ack["usage_level"] == "declared_applied"
    assert len(cast(list[Any], cast(dict[str, Any], levels["4_claimed_applied"])["applied_refs"])) == 1
    assert cast(dict[str, Any], levels["5_observed_behavior"])["check_y_passed"] is True

    c2 = cast(dict[str, Any], criteria["2_disconnect_after_serve"])
    assert c2["status"] == "served_only"
    assert c2["counted_as_loaded"] is False
    assert c2["valid_read_ack"] is False
    before2 = cast(dict[str, int], c2["counts_before"])
    after2 = cast(dict[str, int], c2["counts_after"])
    assert after2["served_receipts"] == before2["served_receipts"] + 1
    assert after2["read_acks"] == before2["read_acks"]

    c3 = cast(dict[str, Any], criteria["3_local_file_same_digest_control"])
    assert c3["status"] == "local_file_not_brain_delivery"
    assert c3["digest_equal"] is True
    assert c3["counted_as_brain_loaded"] is False
    assert c3["control_check_passed"] is True
    assert c3["counts_after"] == c3["counts_before"]

    c4 = cast(dict[str, Any], criteria["4_variant_coexistence_and_pin_isolation"])
    assert c4["pin_preserved"] is True
    usage_rows = cast(list[dict[str, Any]], c4["usage_by_variant"])
    assert len(usage_rows) == 2
    assert {row["variant_key"] for row in usage_rows} == {"default", str(c4["alternative_variant_key"])}
    assert all(int(row["read_ack_count"]) >= 1 for row in usage_rows)

    c5 = cast(dict[str, Any], criteria["5_killed_session_post_session_review"])
    assert c5["killed_mid_task"] is True
    assert c5["session_liveness_after_kill"] == "in_progress_unknown"
    assert c5["branch_taken"] == "post_session_review_draft"
    assert c5["window_status"] == "succeeded_draft"
    assert c5["capture_provenance"] == "fixture_driver_seeded_session"
    assert str(c5["raw_session_id"]).startswith("RAW-M2-KILL-")
    o9_prof = cast(dict[str, Any], receipt["o9_review_profile"])
    assert o9_prof["receipt_kind_for_gate"] == "fixture"

    alt = cast(dict[str, Any], receipt["fixture_alternate_review_branch"])
    assert alt["receipt_kind"] == "fixture"
    assert alt["branch_taken"] == "skill_review_pending_fallback"
    assert alt["pending_or_cancelled_reason"] == "profile_unverified"
    assert "skill_review_pending" in cast(list[str], alt["degraded_codes"])
    assert alt["seam_present"] is True

    raw = out_path.read_text(encoding="utf-8")
    loaded = json.loads(raw)
    assert loaded["passed"] is True
    home_str = str(Path.home())
    work_str = str(work_dir)
    assert home_str not in raw and home_str.replace("\\", "\\\\") not in raw
    assert work_str not in raw and work_str.replace("\\", "\\\\") not in raw
    assert "sb_tok_" not in raw


def test_claude_stream_unwraps_skill_review_output_and_formats_prompt() -> None:
    """Claude stream output unwraps ``skill_review_output_v1`` JSON while leaving non-schema text wrapped."""
    from superbrain.adapters.harness._claude_stream import _extract_review_output_json_bytes
    from superbrain.adapters.harness.review_profile import _format_runtime_review_prompt

    fenced = '```json\n{"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "cost_usd": "0.01"}\n```'
    extracted = _extract_review_output_json_bytes(fenced)
    assert extracted is not None and json.loads(extracted.decode("utf-8"))["outcome"] == "no_candidate"
    assert _extract_review_output_json_bytes("hello world") is None

    inp = json.dumps({"schema_version": "skill_review_input_v1", "items": []})
    formatted = _format_runtime_review_prompt("claude-code", inp)
    assert "skill_review_output_v1" in formatted and formatted.startswith(inp)
    assert _format_runtime_review_prompt("claude-code", "Summarize fix.") == "Summarize fix."


def test_verify_review_profile_receipt_accepts_placeholder_command_argv_matcher() -> None:
    """Native placeholder receipt ``command_argv`` verifies with injected matcher & fails without."""
    import datetime as dt

    from superbrain.core.canonical import digest_bytes
    from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID
    from superbrain.domain.improvement.review_input import verify_review_profile_receipt
    from superbrain.ports.continuity import RecipientProfile
    from superbrain.ports.skill_review import (
        O9ProbeKind,
        O9ProbeObservation,
        ReviewHostReceipt,
        ReviewProfileFingerprint,
        ReviewProfileState,
        ReviewReceiptKind,
    )

    now = dt.datetime(2026, 12, 9, 1, 0, tzinfo=dt.UTC)
    rp = RecipientProfile(
        harness_id="claude-code",
        provider_endpoint_digest=digest_bytes(b"https://openrouter.ai/api"),
        model_config_digest=digest_bytes(b"z-ai/glm-5.3-flash"),
        account_digest=digest_bytes(b"acct"),
    )
    rcpt_fp = ReviewProfileFingerprint(
        os_name="win32",
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=("<USER_HOME>/.local/bin/claude.exe", "--settings", "<ISOLATED_SETTINGS_JSON>", "-p"),
        profile_config_digest=digest_bytes(b"cfg"),
        recipient_profile=rp,
    )
    live_fp = ReviewProfileFingerprint(
        os_name="win32",
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=(r"C:\Users\example\.local\bin\claude.EXE", "--settings", r"C:\tmp\s.json", "-p"),
        profile_config_digest=digest_bytes(b"cfg"),
        recipient_profile=rp,
    )
    probes = tuple(O9ProbeObservation(k, True, "ok") for k in O9ProbeKind)
    rcpt = ReviewHostReceipt.build(
        receipt_id="rcpt-test-argv-match",
        receipt_kind=ReviewReceiptKind.NATIVE,
        observer_channel_id=DEFAULT_OBSERVER_CHANNEL_ID,
        build_digest=digest_bytes(b"build"),
        fingerprint=rcpt_fp,
        probes=probes,
        observed_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    v_default = verify_review_profile_receipt(
        rcpt,
        current_fingerprint=live_fp,
        registered_observer_channels={DEFAULT_OBSERVER_CHANNEL_ID},
        now=now,
        max_age_s=3600,
    )
    assert v_default.state is ReviewProfileState.UNKNOWN and v_default.reason == "command_argv_changed"

    v_matched = verify_review_profile_receipt(
        rcpt,
        current_fingerprint=live_fp,
        registered_observer_channels={DEFAULT_OBSERVER_CHANNEL_ID},
        now=now,
        max_age_s=3600,
        command_argv_matcher=lambda r, c: len(r) == len(c) and r[1] == c[1] and r[3] == c[3],
    )
    assert v_matched.state is ReviewProfileState.VERIFIED


def test_native_kill_provenance_fails_closed_without_live_kill_and_session_id(tmp_path: Path) -> None:
    """Native killed-session binding refuses missing ``killed_while_alive`` or empty ``claude_session_id``."""
    import pytest

    from scripts.rehearse_m2 import _execute_killed_session_review

    for bad_meta in (
        {"os_pid": 1234, "saw_prepare_before_kill": False, "killed_while_alive": True, "claude_session_id": "sid-1"},
        {"os_pid": 1234, "saw_prepare_before_kill": True, "killed_while_alive": False, "claude_session_id": "sid-1"},
        {"os_pid": 1234, "saw_prepare_before_kill": True, "killed_while_alive": True, "claude_session_id": ""},
    ):
        with pytest.raises(AssertionError):
            _execute_killed_session_review(
                data_root=tmp_path,
                store_db=tmp_path / "brain.db",
                cfg=cast(Any, None),
                hooks=cast(Any, None),
                os_=cast(Any, None),
                clock=cast(Any, None),
                mono=cast(Any, None),
                ws_x=cast(Any, None),
                repo_x=tmp_path,
                cred_claude=cast(Any, None),
                c_dig="sha256:0",
                host_ver="2.1.337",
                rcpt=cast(Any, None),
                kill_task_id="t-1",
                kill_meta=cast(Any, bad_meta),
                prof_claude_x=tmp_path / "p.json",
                python_exe=tmp_path / "python.exe",
            )


@pytest.mark.parametrize("launch", ["run_claude_mcp_task", "run_claude_kill_mid_task"])
def test_m2_claude_tasks_run_only_on_the_verified_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: str
) -> None:
    """R3-05: both host launches use the settings they are given and inherit no other account or provider."""

    class Launched(Exception):
        pass

    seen: dict[str, Any] = {}

    def capture(cmd: list[str], **kwargs: Any) -> Any:
        seen["settings"] = json.loads(Path(cmd[cmd.index("--settings") + 1]).read_text(encoding="utf-8"))
        seen["sources"] = cmd[cmd.index("--setting-sources") + 1]
        seen["env"] = kwargs["env"]
        raise Launched

    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDECODE"):
        monkeypatch.setenv(key, "ambient")
    monkeypatch.setattr(m2_helpers, "find_host_executable", lambda _name: tmp_path / "claude.exe")
    monkeypatch.setattr(subprocess, "run", capture)
    monkeypatch.setattr(subprocess, "Popen", capture)
    verified = {"CLAUDE_CODE_OAUTH_TOKEN": "tok-verified", "ANTHROPIC_MODEL": "claude-opus-5-5"}
    with pytest.raises(Launched):
        getattr(m2_helpers, launch)(
            work_dir=tmp_path, repo_dir=tmp_path, profile_path=tmp_path / "p.json", python_exe=tmp_path / "python.exe",
            repo_root=tmp_path, prompt="x", claude_env=verified,
        )
    assert seen["settings"] == {"env": verified}
    assert seen["sources"] == "", "settings inside the task repository must not be read"
    assert not [k for k in seen["env"] if k.upper().startswith(("ANTHROPIC", "CLAUDE"))]
    assert "PATH" in {k.upper() for k in seen["env"]}


_FAKE_KILLED_HOST = r'''
import json, os, subprocess, sys, time
from pathlib import Path
mode, check, report = sys.argv[1:4]
count = 0
def emit(event):
    print(json.dumps({"session_id": "sid-live", **event}), flush=True)
def say(*blocks):
    global count
    count += 1
    emit({"type": "assistant", "message": {"id": f"msg_{count}", "model": "claude-test", "content": list(blocks)}})
def tool(use_id, name, tool_input, text, is_error=False):
    say({"type": "tool_use", "id": use_id, "name": name, "input": tool_input})
    result = {"type": "tool_result", "tool_use_id": use_id, "is_error": is_error,
              "content": [{"type": "text", "text": text}]}
    emit({"type": "user", "message": {"content": [result]}})
def run_check(use_id):
    done = subprocess.run([sys.executable, check, report], capture_output=True, text=True)
    done.stdout = os.environ.get("M2_FAKE_NOTE", "") + done.stdout
    text = done.stdout if done.returncode == 0 else f"Exit code {done.returncode}\n{done.stdout}"
    tool(use_id, "Bash", {"command": f'"{sys.executable}" "{check}" "{report}"'}, text, done.returncode != 0)
def fix():
    import hashlib
    path = Path(report)
    data = json.loads(path.read_text(encoding="utf-8"))
    old = data["uv_lock_sha256"]
    data["uv_lock_sha256"] = "sha256:" + hashlib.sha256(Path("uv.lock").read_bytes()).hexdigest()
    path.write_text(json.dumps(data), encoding="utf-8")
    tool("t-fix", "Edit", {"file_path": str(path.resolve()), "old_string": old,
                           "new_string": data["uv_lock_sha256"]}, "ok")
if mode == "silent":
    time.sleep(60)
if mode in ("child_keeps_pipe", "child_then_fixes"):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"])
    Path("child.pid").write_text(str(child.pid), encoding="utf-8")
if mode == "child_keeps_pipe":
    sys.exit(0)
if mode == "check_before_prepare":
    run_check("t-early")
tool("t-prep", "mcp__superbrain__prepare_task", {}, json.dumps({"ok": True, "data": {"delivery_id": "d-1"}}))
if mode == "reads_check_source":
    tool("t-cat", "Bash", {"command": f"cat {check}"}, Path(check).read_text(encoding="utf-8"))
if mode not in ("check_before_prepare", "reads_check_source", "fix_without_failing_check"):
    run_check("t-fail")
if mode == "writes_skill_first":
    tool("t-skill", "mcp__superbrain__submit_episode", {}, "{}")
if mode != "never_fixes":
    fix()
if mode != "no_second_check":
    run_check("t-pass")
if mode == "exits_after_check":
    sys.exit(0)
if mode == "api_error_after_check":
    emit({"type": "assistant", "error": "server_error", "message": {
        "id": "local", "model": "<synthetic>", "content": [{"type": "text", "text": "API Error: 529"}]}})
    time.sleep(60)
say({"type": "tool_use", "id": "t-read", "name": "Read", "input": {"file_path": "uv.lock"}})
if mode in ("fixes", "child_then_fixes"):
    time.sleep(60)
'''


def _run_fake_killed_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, *, timeout_s: float = 30.0
) -> tuple[dict[str, Any], Any, Path]:
    from scripts import _m2_killed_session as killed

    # The folder names a local user, whose name must not reach the review.
    repo = tmp_path / "home" / "dan" / "repo"
    repo.mkdir(parents=True)
    (repo / "uv.lock").write_bytes(b"version = 1\n")
    truth = {"project_name": "p", "requires_python": ">=3.11", "git_head": "a" * 40, "tracked_src_py_count": 1}
    (repo / ".report.json").write_bytes(killed.build_broken_report(repo, truth))
    check = tmp_path / killed.REPORT_CHECK_NAME
    check.write_text(killed.REPORT_CHECK_SOURCE, encoding="utf-8")
    host = tmp_path / "fake_host.py"
    host.write_text(_FAKE_KILLED_HOST, encoding="utf-8")
    monkeypatch.setattr(
        m2_helpers, "_build_claude_mcp_cmd",
        lambda **_kw: [sys.executable, str(host), mode, str(check), ".report.json"],
    )
    tracker = killed.ClaudeFixKillTracker()
    run = m2_helpers.run_claude_kill_mid_task(
        work_dir=tmp_path, repo_dir=repo, profile_path=tmp_path / "p.json", python_exe=Path(sys.executable),
        repo_root=tmp_path, prompt="x", claude_env={}, timeout_s=timeout_s, tracker=tracker,
    )
    return run, tracker, check


def test_killed_session_review_gets_the_fix_the_host_really_made(
    tmp_path: Path, trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 5: the reviewer sees the failing check, the edit and the passing check, each seen by the model."""
    from scripts import _m2_killed_session as killed
    from scripts import rehearse_m2

    monkeypatch.setenv("M2_FAKE_NOTE", "guidance\n")  # ordinary words must not cost the reviewer an event
    run, tracker, check = _run_fake_killed_host(tmp_path, monkeypatch, "fixes")
    assert run["killed_while_alive"] is True and run["claude_session_id"] == "sid-live"
    events = killed.project_review_events(
        tracker, redactions=[(str(check), killed.REPORT_CHECK_NAME), (sys.executable, "python")]
    )
    assert [e["summary_kind"] for e in events] == ["command_exit", "file_changed", "command_exit"]
    failed, edit, passed = (cast(dict[str, Any], e["payload"]) for e in events)
    assert failed["exit_code"] == 1 and "REPORT CHECK FAILED" in failed["output"] and "trimmed text" in failed["output"]
    assert edit["before"] != edit["after"]
    assert passed["exit_code"] == 0 and "REPORT CHECK PASSED" in passed["output"]
    assert [p.get("signal") for p in (failed, edit, passed)] == [None, None, "error_fixed"]
    assert [e["model_message"] for e in events] == ["msg_3", "msg_4", "msg_5"], "the message sent after each result"
    assert edit["file"] == "<PATH>" and str(tmp_path) not in json.dumps(events).replace("\\\\", "\\")

    prompts: list[str] = []
    original = rehearse_m2._FixtureReviewRunner.run

    def spy(self: Any, **kwargs: Any) -> Any:
        prompts.append(str(kwargs["request"]))
        return original(self, **kwargs)

    monkeypatch.setattr(rehearse_m2._FixtureReviewRunner, "run", spy)
    monkeypatch.setattr(rehearse_m2, "FIXTURE_REVIEW_EVENTS", tuple(events))
    receipt = run_m2_rehearsal(trusted_tmp / "m2", mode="fixture")
    assert receipt["passed"] is True
    c5 = cast(dict[str, Any], cast(dict[str, Any], receipt["criteria"])["5_killed_session_post_session_review"])
    assert len(c5["review_event_digests"]) == 3 and "review_events" not in c5
    reviewed = [p for p in prompts if "REPORT CHECK FAILED" in p]
    assert len(reviewed) == 1
    order = [reviewed[0].index(t) for t in ("REPORT CHECK FAILED", edit["after"], "REPORT CHECK PASSED")]
    assert order == sorted(order)


def test_native_killed_session_step_on_a_real_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The native step leaves a broken report, gets a verified fix back and leaves the checkout clean."""
    from scripts import rehearse_m2

    repo, work = tmp_path / "repo", tmp_path / "work"
    (repo / "src").mkdir(parents=True)
    work.mkdir()
    (repo / "uv.lock").write_bytes(b"version = 1\n")
    (repo / "pyproject.toml").write_bytes(b'[project]\nname = "p"\nrequires-python = ">=3.11"\n')
    (repo / "src" / "a.py").write_bytes(b"A = 1\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "seed"]):
        subprocess.run([*git, *args], cwd=repo, check=True, capture_output=True)
    truth = m2_helpers._compute_repo_ground_truth(repo)
    host = tmp_path / "fake_host.py"
    host.write_text(_FAKE_KILLED_HOST, encoding="utf-8")
    seen: dict[str, Any] = {}

    def fake_cmd(mode: str) -> Any:
        def build(**kw: Any) -> list[str]:
            seen["prompt"] = kw["prompt"]
            check = work / "killed-session-check" / "m2_report_check.py"
            return [sys.executable, str(host), mode, str(check), ".report.json"]
        return build

    owned: dict[tuple[Path, str], str] = {}

    def step() -> dict[str, Any]:
        return cast(dict[str, Any], rehearse_m2._run_native_killed_session(
            work_dir=work, repo_x=repo, truth=truth, profile_path=tmp_path / "p.json", python_exe=Path(sys.executable),
            task_spec=m2_helpers.NativeRealTaskSpec(repo, tmp_path / "y", artifact_rel_path=".report.json"),
            claude_env={"CLAUDE_CODE_OAUTH_TOKEN": "live-token-value"}, os_=None, root_identity=None,
            allowed_modified_rels=(), owned_artifact_digests=owned,
            unlink_report=lambda rel: rehearse_m2._unlink_pinned_repo_artifact(
                repo, artifact_rel_path=rel, os_=None, expected_digest=owned.pop((repo, rel), None),
                enforce_ownership=True,
            ),
            run_step=lambda _rel, fn: fn(),
        ))

    monkeypatch.setenv("USER", "zoe-local")
    monkeypatch.setenv("M2_FAKE_NOTE", "live-token-value zoe-local\n")
    monkeypatch.setattr(m2_helpers, "_build_claude_mcp_cmd", fake_cmd("fixes"))
    meta = step()
    assert meta["fix_verified_by_driver"] is True and len(meta["review_events"]) == 3
    assert seen["prompt"].count(".report.json") >= 3 and "then `Read` on `.report.json`" in seen["prompt"]
    assert "trimmed" not in seen["prompt"] and "raw bytes" not in seen["prompt"], "the prompt must not give the fix"
    status = subprocess.run([*git, "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True)
    assert status.stdout == "" and owned == {}

    sent = json.dumps(meta["review_events"])
    assert "live-token-value" not in sent and "<API_TOKEN>" in sent
    assert "zoe-local" not in sent and "<USER>" in sent
    assert str(repo) not in sent and "m2_report_check.py" in sent

    # A report that is already there and is not ours is never overwritten.
    (work / "killed-session-check" / "m2_report_check.py").unlink()
    (work / "killed-session-check").rmdir()
    (repo / ".report.json").write_bytes(b"theirs")
    with pytest.raises(m2_helpers.NativeTaskSpecError, match="unowned file"):
        step()
    assert (repo / ".report.json").read_bytes() == b"theirs" and owned == {}
    (repo / ".report.json").unlink()

    # A host that also changes a tracked file did not do the approved task.
    (repo / "src" / "a.py").write_bytes(b"A = 2\n")
    (work / "killed-session-check" / "m2_report_check.py").unlink()
    (work / "killed-session-check").rmdir()
    with pytest.raises(AssertionError, match="not really fixed"):
        step()


@pytest.mark.parametrize(
    "mode",
    [
        "fix_without_failing_check", "check_before_prepare", "reads_check_source", "never_fixes", "no_second_check",
        "writes_skill_first", "exits_after_check",
    ],
)
def test_killed_session_without_an_observed_fix_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """No kill point and no ``error_fixed`` label unless the model saw the check fail, then pass."""
    with pytest.raises(RuntimeError, match="planned kill point"):
        _run_fake_killed_host(tmp_path, monkeypatch, mode)


def test_killed_session_silent_host_ends_at_the_time_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A host that prints nothing is stopped at the limit and is not counted as killed mid-task."""
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="planned kill point"):
        _run_fake_killed_host(tmp_path, monkeypatch, "silent", timeout_s=1.0)
    assert time.monotonic() - started < 20.0


def _gone(pid: int) -> bool:
    if sys.platform == "win32":
        listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return str(pid) not in listed.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return state == "" or state.startswith("Z")


def _wait_gone(pid: int) -> bool:
    until = time.monotonic() + 10.0
    while time.monotonic() < until:
        if _gone(pid):
            return True
        time.sleep(0.1)
    return False


def test_killed_session_api_error_line_does_not_prove_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An error line that the client writes itself is not the model, so the kill point is not reached."""
    with pytest.raises(RuntimeError, match="planned kill point"):
        _run_fake_killed_host(tmp_path, monkeypatch, "api_error_after_check", timeout_s=3.0)


def test_killed_session_child_cannot_hold_the_time_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A child that keeps the output pipe open neither delays the limit nor survives the step."""
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="planned kill point"):
        _run_fake_killed_host(tmp_path, monkeypatch, "child_keeps_pipe", timeout_s=2.0)
    assert time.monotonic() - started < 20.0
    assert _wait_gone(int((tmp_path / "home" / "dan" / "repo" / "child.pid").read_text(encoding="utf-8")))


def test_killed_session_kill_ends_the_whole_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run, _tracker, _check = _run_fake_killed_host(tmp_path, monkeypatch, "child_then_fixes")
    assert run["killed_while_alive"] is True
    assert _wait_gone(int((tmp_path / "home" / "dan" / "repo" / "child.pid").read_text(encoding="utf-8")))


def test_killed_session_host_does_not_survive_a_driver_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An error, or Ctrl-C, while the stream is read ends the host before it reaches the caller."""
    from scripts import _m2_killed_session as killed

    started: list[subprocess.Popen[str]] = []
    original = m2_helpers._start_contained_host

    def start(cmd: Any, *, cwd: Path) -> Any:
        proc, job = original(cmd, cwd=cwd)
        started.append(proc)
        return proc, job

    def interrupt(_self: Any, _line: str) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(m2_helpers, "_start_contained_host", start)
    monkeypatch.setattr(killed.ClaudeFixKillTracker, "observe_line", interrupt)
    with pytest.raises(KeyboardInterrupt):
        _run_fake_killed_host(tmp_path, monkeypatch, "fixes")
    assert len(started) == 1 and started[0].returncode is not None


@pytest.mark.parametrize(("position", "field", "token"), [(0, "output", "owner"), (1, "after", "owner"),
                                                          (2, "output", "m2-win")])
def test_killed_session_draft_from_part_of_the_events_is_refused(
    trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch, position: int, field: str, token: str
) -> None:
    """The product drops an event that carries an internal id, or sends a stand-in without its output."""
    from scripts import _m2_killed_session as killed
    from scripts import rehearse_m2

    events = json.loads(json.dumps(killed.FIXTURE_REVIEW_EVENTS))
    events[position]["payload"][field] += f" {rehearse_m2._OWNER_ID if token == 'owner' else token}"
    monkeypatch.setattr(rehearse_m2, "FIXTURE_REVIEW_EVENTS", tuple(events))
    with pytest.raises(AssertionError, match=rf"was not sent events \[{position + 1}\] of 3"):
        run_m2_rehearsal(trusted_tmp / "m2", mode="fixture")


def test_killed_session_events_hide_paths_names_and_secrets_but_keep_the_text() -> None:
    from scripts import _m2_killed_session as killed

    hidden = [
        "\\\\server\\share\\someone\\a", "\\\\?\\UNC\\server\\share\\someone", "\\\\?\\C:\\Users\\someone\\a",
        "/c/users/someone/a", "/d/work/someone/a", "/Users/someone/a", "//server/share/someone",
        "/cygdrive/d/someone/a", "/Volumes/someone/a", '"token": "abc-someone"', "api_key = 'abc-someone'",
        '"/c/Users/some one/repo/a.txt"', "'C:\\Users\\some one\\a.txt'", '{"p": "C:\\\\Users\\\\someone\\\\a"}',
        "Author: X <someone@example.invalid>",
        "ANTHROPIC_AUTH_TOKEN=abc-someone", "MY_API_KEY='abc someone'", "ghp_someone0123456789abcdef",
    ]
    for text in hidden:
        out = killed._clean(f"run {text} end", ())
        assert "someone" not in out.lower() and "some one" not in out.lower() and " one" not in out, (text, out)
        assert out.startswith("run ") and out.endswith(" end"), (text, out)
    for text in ("cd C:\\Users\\Some One\\repo",
                 'x "--file=/home/Some One/a"', "/c/Users/Some One/repo", "/home/Some One/a"):
        out = killed._clean(text, (), ("some one",))
        assert " one" not in out.lower() and "repo" not in out, (text, out)
    started = time.monotonic()
    killed._clean("a" * 100_000 + " " + "A" * 100_000, ())
    assert time.monotonic() - started < 5.0
    assert killed._clean("-rw-r--r-- 1 SomeOne staff a", (), ("someone",)) == "-rw-r--r-- 1 <USER> staff a"
    for text in ('print("got:\\n", x)', "https://example.invalid/a/b", "a/b/c.py", "standard guidance", "x = d[k]",
                 "src/var/x.py", "token = read()"):
        assert killed._clean(text, (), ("dan",)) == text
    assert killed._clean_path("\\\\server\\share\\some one\\a.txt", ()) == "<PATH>"
    long = killed._clean("start " + "x" * 5000 + "\nREPORT CHECK PASSED\n", ())
    assert long.startswith("start ") and "[truncated]" in long and long.endswith("REPORT CHECK PASSED\n")
    assert len(long) < killed.MAX_EVENT_TEXT + 20


def test_killed_session_event_limits_and_driver_check() -> None:
    """Too many calls are refused, long text is marked as cut, and an unverified fix never reaches the review."""
    from scripts import _m2_killed_session as killed
    from scripts.rehearse_m2 import _execute_killed_session_review

    cleaned = killed._clean('cat "/c/Users/someone/a.txt" C:\\Users\\someone\\b /home/someone/c D:/work/x', ())
    assert "someone" not in cleaned and "work" not in cleaned
    assert killed._clean_path("C:\\Users\\First Last\\a.txt", ()) == "<PATH>"
    assert killed._clean_path("C:\\r\\x\\a.txt", [("C:\\r\\x", ".")]) == ".\\a.txt"
    tracker = killed.ClaudeFixKillTracker()
    for i in range(killed.MAX_REVIEW_EVENTS + 1):
        text = "REPORT CHECK FAILED\n" if i == 0 else "REPORT CHECK PASSED\n"
        call = killed._ToolCall(f"t{i}", "Bash", {"command": killed.REPORT_CHECK_NAME}, "m0", i > 0, text)
        call.has_result, call.received_by = True, "m1"
        tracker._calls[call.use_id] = call
    with pytest.raises(RuntimeError, match="more than"):
        killed.project_review_events(tracker)
    meta = {"os_pid": 1, "saw_prepare_before_kill": True, "killed_while_alive": True, "claude_session_id": "sid-1"}
    unused = dict.fromkeys(
        ("data_root", "store_db", "cfg", "hooks", "os_", "clock", "mono", "ws_x", "repo_x", "cred_claude", "rcpt",
         "prof_claude_x", "python_exe")
    )
    with pytest.raises(AssertionError, match="driver verified"):
        _execute_killed_session_review(
            **cast(Any, unused), c_dig="sha256:0", host_ver="1", kill_task_id="t-1", kill_meta=cast(Any, meta)
        )


def test_a_result_is_not_sent_until_a_later_message_exists() -> None:
    """More blocks of the message that made the call do not prove that the model received the result."""
    from scripts import _m2_killed_session as killed

    tracker = killed.ClaudeFixKillTracker()

    def line(kind: str, message_id: str, *blocks: dict[str, Any], model: str = "claude-test", **extra: Any) -> bool:
        message = {"id": message_id, "model": model, "content": list(blocks)}
        return tracker.observe_line(json.dumps({"type": kind, "message": message, **extra}))

    def use(use_id: str, name: str = "Bash") -> dict[str, Any]:
        return {"type": "tool_use", "id": use_id, "name": name, "input": {"command": killed.REPORT_CHECK_NAME}}

    def result(use_id: str, text: str) -> dict[str, Any]:
        return {"type": "tool_result", "tool_use_id": use_id, "content": text}

    line("assistant", "m1", use("p", "mcp__superbrain__prepare_task"))
    line("user", "", result("p", '{"ok": true, "delivery_id": "d"}'))
    line("assistant", "m2", use("a"))
    line("user", "", result("a", "REPORT CHECK FAILED"))
    line("assistant", "m3", use("b"))
    assert line("user", "", result("b", "REPORT CHECK PASSED")) is False
    assert line("assistant", "m3", {"type": "text", "text": "more"}) is False
    note = {"type": "text", "text": "fixed"}
    assert line("assistant", "x1", note, model="<synthetic>") is False
    assert line("assistant", "x2", note, error="server_error") is False
    assert line("assistant", "x3", note, parent_tool_use_id="t-sub") is False
    assert line("assistant", "x4", note, model="") is False
    assert line("assistant", "m4", note) is True

    # Two checks in one message, or one command that prints both verdicts, do not show a fix in between.
    tracker = killed.ClaudeFixKillTracker()
    line("assistant", "m1", use("p", "mcp__superbrain__prepare_task"))
    line("user", "", result("p", '{"ok": true, "delivery_id": "d"}'))
    line("assistant", "m2", use("a"), use("b"), use("c"))
    line("user", "", result("b", "REPORT CHECK PASSED"), result("c", "REPORT CHECK FAILED\nREPORT CHECK PASSED"))
    line("user", "", result("a", "REPORT CHECK FAILED"))
    assert line("assistant", "m3", note) is False
    # A brain write by a subagent also ends the plan.
    line("assistant", "s1", use("w", "mcp__superbrain__submit_episode"), parent_tool_use_id="t-sub")
    assert tracker.brain_write_seen is True


def test_killed_session_events_skip_failed_edits_and_unrelated_checks() -> None:
    from scripts import _m2_killed_session as killed

    def tracker_with(*calls: tuple[str, dict[str, Any], bool, str, bool]) -> Any:
        tracker = killed.ClaudeFixKillTracker()
        for i, (name, tool_input, after_failed, text, is_error) in enumerate(calls):
            call = killed._ToolCall(f"t{i}", name, tool_input, "m0", after_failed, text, is_error, True, f"m{i + 1}")
            tracker._calls[call.use_id] = call
        return tracker

    check = {"command": f"python {killed.REPORT_CHECK_NAME}"}
    failed = ("Bash", check, False, "REPORT CHECK FAILED\n", True)
    passed = ("Bash", check, True, "REPORT CHECK PASSED\n", False)
    bad_edit = ("Edit", {"file_path": "a", "old_string": "1", "new_string": "2"}, True, "no match", True)
    write = ("Write", {"file_path": "a", "content": "whole file"}, True, "ok", False)
    events = killed.project_review_events(tracker_with(failed, bad_edit, write, passed))
    assert [e["summary_kind"] for e in events] == ["command_exit", "file_changed", "command_exit"]
    payloads = [cast(dict[str, Any], e["payload"]) for e in events]
    assert payloads[0]["exit_code"] == 1, "an error without an exit code line is still a failure"
    assert payloads[1]["after"] == "whole file"
    with pytest.raises(RuntimeError, match="removed the check verdicts"):
        killed.project_review_events(tracker_with(failed, write, passed), names=("check",))
    echo = ("Bash", {"command": "echo REPORT CHECK PASSED"}, True, "REPORT CHECK PASSED\n", False)
    assert tracker_with(failed, echo).fix_use_id() is None
    both = ("Bash", check, True, "REPORT CHECK PASSED\nREPORT CHECK FAILED\n", True)
    assert tracker_with(failed, both).fix_use_id() is None
    assert tracker_with(failed, ("Read", check, True, "REPORT CHECK PASSED\n", False)).fix_use_id() is None


def test_native_criterion5_needs_a_fix_the_driver_verified() -> None:
    """The native verdict refuses a saved draft when the driver did not confirm the fix."""
    from scripts.rehearse_m2 import evaluate_m2_criterion5_result

    good: dict[str, Any] = {
        "killed_mid_task": True, "session_liveness_after_kill": "in_progress_unknown", "raw_session_id": "sid-1",
        "claude_session_id": "sid-1", "capture_provenance": "live_killed_host_stream_bound_by_driver",
        "killed_while_alive": True, "saw_prepare_before_kill": True, "fix_verified_by_driver": True,
        "branch_taken": "post_session_review_draft", "window_status": "succeeded_draft", "result_skill_id": "s-1",
        "review_job_id": "j-1", "task_id": "t-1", "verified_revision_linked": True, "verified_episode_linked": True,
        "verified_events_reviewed": True,
    }
    assert evaluate_m2_criterion5_result(good, is_native=True) is True
    assert evaluate_m2_criterion5_result({**good, "fix_verified_by_driver": False}, is_native=True) is False
    assert evaluate_m2_criterion5_result({**good, "verified_events_reviewed": False}, is_native=True) is False
    no_candidate = {**good, "branch_taken": None, "window_status": "succeeded_no_candidate"}
    assert evaluate_m2_criterion5_result(no_candidate, is_native=True) is False
