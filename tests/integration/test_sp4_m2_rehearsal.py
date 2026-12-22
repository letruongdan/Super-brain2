"""Integration tests for SP4-5 M2 two-host rehearsal harness and receipt sanitization."""

from __future__ import annotations

import json
import subprocess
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
