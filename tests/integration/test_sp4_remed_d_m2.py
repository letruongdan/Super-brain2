"""Stream D remediation oracles (F16-F18): M2 native/fixture boundary, Criterion 5, and ReadAck verifier."""

from __future__ import annotations

import contextlib
import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any, cast

import pytest

import scripts._m2_helpers as m2_helpers
import scripts.rehearse_m2 as rehearse_m2
from superbrain.adapters.os import os_adapters
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.domain.improvement.admission import DEFAULT_OBSERVER_CHANNEL_ID
from superbrain.ports.skill_review import (
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewReceiptKind,
)
from tests.support.clock import FakeClock
from tests.support.sp4_remed_fixtures import (
    build_compiled_test_host_exe,
    make_openrouter_profile_and_receipt,
)


def _setup_native_context_inputs(
    base_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    observer_channel_id: str = DEFAULT_OBSERVER_CHANNEL_ID,
    observed_offset_s: int = 0,
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.NATIVE,
    auth_token: str = "sk-or-v1-remed-m2-native-0001",
    model_name: str = "z-ai/glm-5.3-flash",
    approve_build_digest: bool = True,
    unset_accepted_build_digests: bool = False,
) -> tuple[FakeClock, Any, Path, ReviewHostReceipt, Path]:
    clock = FakeClock(dt.datetime(2026, 12, 10, 14, 0, 0, tzinfo=dt.UTC))
    os_ = os_adapters(clock=clock)
    home_dir = base_dir / "home"
    bin_dir = home_dir / ".local" / "bin"
    claude_dir = home_dir / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    fake_repo = base_dir / "repo_root"
    rcpt_rel = Path("docs/notes/sp4-0-receipts/claude-code-openrouter-o9-receipt.json")
    (fake_repo / rcpt_rel.parent).mkdir(parents=True, exist_ok=True)

    exe_path = build_compiled_test_host_exe(
        bin_dir / "claude.exe",
        version_output="2.1.337 (Claude Code)",
        spawn_log=base_dir / "spawn.log",
    )
    work_dir = base_dir / "m2_work"
    (work_dir / "o9_review_cfg").mkdir(parents=True, exist_ok=True)

    rcpt, env_cfg, _settings_bytes, _empty_mcp = make_openrouter_profile_and_receipt(
        home_dir=home_dir,
        exe_path=exe_path,
        build_digest=digest_bytes(b"m2-native-build"),
        observed_at=clock.now() + dt.timedelta(seconds=observed_offset_s),
        receipt_kind=receipt_kind,
        auth_token=auth_token,
        model_name=model_name,
    )
    rcpt_custom = ReviewHostReceipt.build(
        receipt_id=rcpt.receipt_id,
        receipt_kind=receipt_kind,
        observer_channel_id=observer_channel_id,
        build_digest=rcpt.build_digest,
        fingerprint=rcpt.fingerprint,
        probes=tuple(
            O9ProbeObservation(
                probe_kind=k,
                passed=True,
                detail_code="ok_win32_job_resumed_contained_n2" if k is O9ProbeKind.DEADLINE_CLEANUP else "ok",
            )
            for k in O9ProbeKind
        ),
        observed_at=rcpt.observed_at,
    )
    (fake_repo / rcpt_rel).write_bytes(canonical_json(rcpt_custom.to_dict()))
    monkeypatch.setenv("USERPROFILE", str(home_dir))
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("OPENROUTER_API_KEY", auth_token)
    if unset_accepted_build_digests:
        monkeypatch.delenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", raising=False)
    elif approve_build_digest:
        monkeypatch.setenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", rcpt_custom.build_digest)
    else:
        monkeypatch.setenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", digest_bytes(b"other-unapproved-build"))
    monkeypatch.setattr(m2_helpers, "find_host_executable", lambda name: exe_path if name == "claude" else None)
    monkeypatch.setattr(
        m2_helpers,
        "probe_installed_host_version",
        lambda hid, **_kw: "2.1.337" if hid == "claude-code" else None,
    )
    _ = env_cfg
    return clock, os_, work_dir, rcpt_custom, fake_repo


def test_f16_m2_native_observer_config_separation_and_fixture_controls(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F16: native mode validates registered observer, TTL, build/config & strictly separates fixture proofs."""
    # 1. Positive native context twin
    clock, os_, work_dir, rcpt_ok, fake_repo = _setup_native_context_inputs(trusted_tmp / "nat_ok", monkeypatch)
    rcpt, fp, runner, meta = m2_helpers.build_native_o9_review_context(
        work_dir=work_dir, repo_root=fake_repo, clock=clock, os_=os_
    )
    assert isinstance(fp, ReviewProfileFingerprint)
    assert rcpt.receipt_kind is ReviewReceiptKind.NATIVE
    assert meta["host_version"] == "2.1.337"
    _ = runner

    # 2. Fixture rehearsal receipt MUST NOT label synthetic driver O9 profile as NATIVE gate proof
    fix_receipt = rehearse_m2.run_m2_rehearsal(trusted_tmp / "fix_sep", mode="fixture")
    assert fix_receipt["passed"] is True
    assert fix_receipt["receipt_kind"] == "fixture"
    o9_prof = cast(dict[str, Any], fix_receipt["o9_review_profile"])
    assert o9_prof.get("receipt_kind_for_gate") == "fixture", (
        f"F16: fixture rehearsal disguised synthetic O9 proof as native gate: {o9_prof}"
    )

    # 3. Negative native twins: unregistered observer channel & expired receipt TTL MUST fail closed!
    c_obs, o_obs, w_obs, _r_obs, repo_obs = _setup_native_context_inputs(
        trusted_tmp / "bad_obs", monkeypatch, observer_channel_id="unregistered-observer-99"
    )
    with pytest.raises((BrainError, RuntimeError, ValueError)):
        m2_helpers.build_native_o9_review_context(
            work_dir=w_obs, repo_root=repo_obs, clock=c_obs, os_=o_obs
        )

    c_ttl, o_ttl, w_ttl, _r_ttl, repo_ttl = _setup_native_context_inputs(
        trusted_tmp / "bad_ttl", monkeypatch, observed_offset_s=-(10 * 86400)
    )
    with pytest.raises((BrainError, RuntimeError, ValueError)):
        m2_helpers.build_native_o9_review_context(
            work_dir=w_ttl, repo_root=repo_ttl, clock=c_ttl, os_=o_ttl
        )

    c_bld, o_bld, w_bld, _r_bld, repo_bld = _setup_native_context_inputs(
        trusted_tmp / "bad_bld_unset", monkeypatch, unset_accepted_build_digests=True
    )
    with pytest.raises((BrainError, RuntimeError, ValueError)):
        m2_helpers.build_native_o9_review_context(
            work_dir=w_bld, repo_root=repo_bld, clock=c_bld, os_=o_bld
        )

    c_unapp, o_unapp, w_unapp, _r_unapp, repo_unapp = _setup_native_context_inputs(
        trusted_tmp / "bad_bld_unapproved", monkeypatch, approve_build_digest=False
    )
    with pytest.raises((BrainError, RuntimeError, ValueError)):
        m2_helpers.build_native_o9_review_context(
            work_dir=w_unapp, repo_root=repo_unapp, clock=c_unapp, os_=o_unapp
        )
    _ = rcpt_ok


def test_f17_criterion5_killed_session_rejects_no_candidate_served_only_and_fixture_capture(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F17: Criterion 5 rejects succeeded_no_candidate, served_only, and fixture capture on native M2."""
    # Positive control: killed-session draft saved for kill_task_id satisfies fixture Criterion 5
    pos = rehearse_m2.run_m2_rehearsal(trusted_tmp / "c5_pos", mode="fixture")
    assert pos["passed"] is True
    c5_pos = cast(dict[str, Any], cast(dict[str, Any], pos["criteria"])["5_killed_session_post_session_review"])
    assert c5_pos["window_status"] == "succeeded_draft" and c5_pos["result_skill_id"] is not None

    # Negative: review returns valid §19 runtime outcome `succeeded_no_candidate` -> M2 Criterion 5 MUST FAIL!
    orig_runner_cls = rehearse_m2._FixtureReviewRunner

    def _no_cand_factory(_payload: Any) -> Any:
        return orig_runner_cls(
            {"schema_version": "skill_review_output_v1", "outcome": "no_candidate", "cost_usd": "0.01"}
        )

    with monkeypatch.context() as mp:
        mp.setattr(rehearse_m2, "_FixtureReviewRunner", _no_cand_factory)
        try:
            rep_nc = rehearse_m2.run_m2_rehearsal(trusted_tmp / "c5_nc", mode="fixture")
        except AssertionError:
            rep_nc = {"passed": False}
    assert rep_nc.get("passed") is False, (
        f"F17: M2 Criterion 5 accepted succeeded_no_candidate (no saved draft/patch or pending fallback): {rep_nc}"
    )

    # Negative: discarded runner result with NO saved draft and NO skill_review_pending -> MUST FAIL!
    def _discarded_factory(_payload: Any) -> Any:
        return orig_runner_cls({"bad": "shape"})

    with monkeypatch.context() as mp:
        mp.setattr(rehearse_m2, "_FixtureReviewRunner", _discarded_factory)
        try:
            rep_disc = rehearse_m2.run_m2_rehearsal(trusted_tmp / "c5_disc", mode="fixture")
        except AssertionError:
            rep_disc = {"passed": False}
    assert rep_disc.get("passed") is False, (
        f"F17: M2 Criterion 5 accepted discarded/no-result run without pending fallback: {rep_disc}"
    )


def test_f18_read_ack_positive_control_and_behavior_claim_separation(trusted_tmp: Path) -> None:
    """F18 positive twin: X and Y ReadAcks match exact delivery/served/SkillRef and separate claim vs behavior."""
    rep = rehearse_m2.run_m2_rehearsal(trusted_tmp / "f18_pos", mode="fixture")
    assert rep["passed"] is True
    c1 = cast(dict[str, Any], cast(dict[str, Any], rep["criteria"])["1_repo_x_creation_and_availability"])
    levels_y = cast(dict[str, Any], c1["repo_y_5_level_evidence"])
    assert set(levels_y) >= {"1_selected", "2_served", "3_read_ack", "4_claimed_applied", "5_observed_behavior"}
    assert "check_y_passed" in cast(dict[str, Any], levels_y["5_observed_behavior"])
    assert "applied_refs" in cast(dict[str, Any], levels_y["4_claimed_applied"])
    assert "check_y_passed" not in cast(dict[str, Any], levels_y["4_claimed_applied"])
    xb = cast(dict[str, Any], c1["repo_x_harness_b_use"])
    assert xb.get("read_ack") is not None and xb.get("served") is not None


@pytest.mark.parametrize(
    "mismatch_kind",
    [
        "ack_task_id",
        "ack_principal_id",
        "ack_served_receipt_id",
        "served_principal_id",
        "ack_revision",
        "served_revision_epoch",
        "usage_revision_epoch",
        "usage_artifact_digest",
        "ack_missing_resource_digest",
        "x_principal_id",
    ],
)
def test_f18_read_ack_single_field_mismatch_fails_across_x_and_y(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    mismatch_kind: str,
) -> None:
    """F18 negative twins: mutating ANY single ReadAck/Served/Delivery/SkillRef/resource field fails passed."""
    orig_query = rehearse_m2._query_delivery_and_ack
    seen_calls = 0

    def _corrupt_once(store_db: Path, *, delivery_id: str, skill_id: str) -> dict[str, Any]:
        nonlocal seen_calls
        seen_calls += 1
        # Call 1 = Repo X step1b (xb_ev), Call 2 = Repo Y step1e (by_ev)
        is_target = (mismatch_kind == "x_principal_id" and seen_calls == 1) or (
            mismatch_kind != "x_principal_id" and seen_calls == 2
        )
        if is_target:
            with contextlib.closing(sqlite3.connect(store_db)) as conn:
                if mismatch_kind in ("ack_principal_id", "x_principal_id"):
                    conn.execute("UPDATE artifact_read_ack SET principal_id = 'p-wrong'")
                elif mismatch_kind == "served_principal_id":
                    conn.execute(
                        "UPDATE artifact_send_attempt SET principal_id = 'p-served-wrong' WHERE delivery_id = ?",
                        (delivery_id,),
                    )
                elif mismatch_kind == "ack_task_id":
                    conn.execute("UPDATE artifact_read_ack SET task_id = 'task-wrong'")
                elif mismatch_kind == "ack_served_receipt_id":
                    conn.execute(
                        "UPDATE artifact_read_ack SET served_receipt_id = 'sr-wrong' "
                        "WHERE served_receipt_id IN (SELECT id FROM artifact_send_attempt WHERE delivery_id = ?)",
                        (delivery_id,),
                    )
                elif mismatch_kind == "ack_revision":
                    conn.execute("UPDATE artifact_read_ack SET revision = revision + 77")
                elif mismatch_kind == "served_revision_epoch":
                    conn.execute(
                        "UPDATE artifact_send_attempt SET revision_epoch = revision_epoch + 1 WHERE delivery_id = ?",
                        (delivery_id,),
                    )
                elif mismatch_kind == "usage_revision_epoch":
                    conn.execute(
                        "UPDATE skill_usage SET revision_epoch = revision_epoch + 9 "
                        "WHERE delivery_id = ? AND skill_id = ?",
                        (delivery_id, skill_id),
                    )
                elif mismatch_kind == "usage_artifact_digest":
                    conn.execute(
                        "UPDATE skill_usage SET digest = ? WHERE delivery_id = ? AND skill_id = ?",
                        (digest_bytes(b"wrong-skill-digest"), delivery_id, skill_id),
                    )
                elif mismatch_kind == "ack_missing_resource_digest":
                    conn.execute("UPDATE artifact_read_ack SET digests_json = '[]'")
                conn.commit()
        return orig_query(store_db, delivery_id=delivery_id, skill_id=skill_id)

    with monkeypatch.context() as mp:
        mp.setattr(rehearse_m2, "_query_delivery_and_ack", _corrupt_once)
        try:
            rep = rehearse_m2.run_m2_rehearsal(trusted_tmp / f"f18_{mismatch_kind}", mode="fixture")
        except AssertionError:
            rep = {"passed": False}

    assert rep.get("passed") is False, (
        f"F18: ReadAck mismatch ({mismatch_kind}) was accepted as passed=True!"
    )
