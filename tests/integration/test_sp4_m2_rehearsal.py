"""Integration tests for SP4-5 M2 two-host rehearsal harness and receipt sanitization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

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
    """Receipt sanitizer masks mixed-case Windows/POSIX paths and secret bearer tokens."""
    replacements = [
        (r"C:\Users\ExampleUser", "<USER_HOME>"),
        ("secret-token-value-1234", "<CRED_TOKEN>"),
    ]
    payload = {
        "win_path": r"c:\users\exampleuser\repo\state.json",
        "posix_path": "C:/Users/ExampleUser/nested",
        "nested": ["Bearer secret-token-value-1234", 42, True],
    }
    sanitized = cast(dict[str, Any], sanitize_json(payload, replacements))
    assert sanitized["win_path"] == r"<USER_HOME>\repo\state.json"
    assert sanitized["posix_path"] == "<USER_HOME>/nested"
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

    alt = cast(dict[str, Any], receipt["fixture_alternate_review_branch"])
    assert alt["receipt_kind"] == "fixture"
    assert alt["branch_taken"] == "skill_review_pending_fallback"
    assert alt["cancelled_window_reason"] == "profile_unverified"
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
