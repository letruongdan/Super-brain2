"""Stream D remediation oracles (F16-F18): M2 native/fixture boundary, Criterion 5, and ReadAck verifier."""

from __future__ import annotations

import contextlib
import datetime as dt
import inspect
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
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
    auth_token: str = "sk-ant-oat01-remed-m2-native-0001",
    model_name: str = "claude-opus-5-5",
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
    rcpt_rel = Path("docs/notes/sp4-0-receipts/claude-code-o9-receipt.json")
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
        first_party=True,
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


@pytest.mark.skipif(sys.platform != "win32", reason="M2 native O9 observer test uses Win32 csc.exe compiled host")
def test_f16_m2_native_observer_config_separation_and_fixture_controls(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F16: native mode validates registered observer, TTL, build/config & strictly separates fixture proofs."""
    # 1. Positive native context twin
    clock, os_, work_dir, rcpt_ok, fake_repo = _setup_native_context_inputs(trusted_tmp / "nat_ok", monkeypatch)
    rcpt, fp, runner, meta, claude_env = m2_helpers.build_native_o9_review_context(
        work_dir=work_dir, repo_root=fake_repo, clock=clock, os_=os_
    )
    assert isinstance(fp, ReviewProfileFingerprint)
    assert rcpt.receipt_kind is ReviewReceiptKind.NATIVE
    assert meta["host_version"] == "2.1.337"
    _ = runner

    # A task launched after the owner's file changed still gets exactly the settings the receipt was checked with.
    account_file = trusted_tmp / "nat_ok" / "home" / ".claude" / "superbrain-review.json"
    changed = json.loads(account_file.read_text(encoding="utf-8"))
    changed["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "8192"
    account_file.write_text(json.dumps(changed), encoding="utf-8")
    cmd = m2_helpers._build_claude_mcp_cmd(
        work_dir=work_dir, prefix="after_change", profile_path=work_dir / "p.json", python_exe=Path(sys.executable),
        repo_root=fake_repo, prompt="x", claude_env=claude_env,
    )
    staged = Path(cmd[cmd.index("--settings") + 1]).read_bytes()
    assert staged == (work_dir / "o9_review_cfg" / "claude_review_settings.json").read_bytes()
    with pytest.raises(RuntimeError, match="profile_config_digest mismatch"):
        m2_helpers.build_native_o9_review_context(work_dir=work_dir, repo_root=fake_repo, clock=clock, os_=os_)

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


def _git(repo_dir: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def _make_real_git_repo(
    repo_dir: Path,
    *,
    project_name: str,
    requires_python: str,
    uv_lock_bytes: bytes,
    src_relpaths: Sequence[str],
    root_marker: str,
) -> tuple[str, str, str]:
    repo_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / "pyproject.toml").write_text(
        f'[project]\nname = "{project_name}"\nrequires-python = "{requires_python}"\n',
        encoding="utf-8",
    )
    (repo_dir / "uv.lock").write_bytes(uv_lock_bytes)
    (repo_dir / "README.md").write_text(f"# {project_name}\n{root_marker}\n", encoding="utf-8")
    for rel in src_relpaths:
        p = repo_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f'"""Module for {project_name}."""\nVALUE = "{root_marker}"\n', encoding="utf-8")
    _git(repo_dir, "init")
    _git(repo_dir, "config", "user.name", "M2 Oracle")
    _git(repo_dir, "config", "user.email", "m2-oracle@example.invalid")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "--no-gpg-sign", "-m", f"init {project_name} {root_marker}")
    head_sha = _git(repo_dir, "rev-parse", "HEAD")
    root_sha = _git(repo_dir, "rev-list", "--max-parents=0", "HEAD").splitlines()[0]
    return head_sha, root_sha, digest_bytes(uv_lock_bytes)


def test_f16_native_cli_and_api_fail_closed_without_real_task_spec(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F16 reopen: native CLI and run_m2_rehearsal fail closed BEFORE seeding synthetic repos."""
    seed_calls: list[Path] = []
    orig_seed = rehearse_m2._seed_synthetic_repo

    def _spy_seed(repo_dir: Path, check_name: str, *, os_: Any) -> Path:
        seed_calls.append(repo_dir)
        return orig_seed(repo_dir, check_name, os_=os_)

    monkeypatch.setattr(rehearse_m2, "_seed_synthetic_repo", _spy_seed)
    cli_work = trusted_tmp / "f16_cli_missing_spec"
    try:
        cli_rc = rehearse_m2.main(["--mode", "native", "--owner-approved", "--work-dir", str(cli_work)])
    except SystemExit as exc:
        cli_rc = exc.code if isinstance(exc.code, int) else 1
    cli_err = capsys.readouterr().err
    assert cli_rc == 2
    assert "error=native_rehearsal_requires_real_task_spec_or_repo_x_y" in cli_err
    assert seed_calls == []
    assert not (cli_work / "repo-x").exists() and not (cli_work / "repo-y").exists()

    # Even with a valid native O9 context stubbed, run_m2_rehearsal(..., mode="native") MUST reject missing spec.
    api_base = trusted_tmp / "f16_api_missing_spec"
    if sys.platform == "win32":
        clock, os_, api_work, _rcpt, repo_root = _setup_native_context_inputs(api_base, monkeypatch)
        monkeypatch.setattr(m2_helpers, "_REPO_ROOT", repo_root, raising=False)
        monkeypatch.setattr(rehearse_m2, "_REPO_ROOT", repo_root, raising=False)
        _ = clock, os_
    else:
        api_work = api_base / "m2_work"
        monkeypatch.setenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", digest_bytes(b"m2-native-build"))
    assert "native_task_spec" in inspect.signature(rehearse_m2.run_m2_rehearsal).parameters
    with pytest.raises(m2_helpers.NativeTaskSpecError, match="requires an explicit NativeRealTaskSpec"):
        cast(Any, rehearse_m2.run_m2_rehearsal)(api_work, mode="native", native_task_spec=None)
    assert seed_calls == []
    assert not (api_work / "repo-x").exists() and not (api_work / "repo-y").exists()


def _chmod_tree_writable(root: Path) -> None:
    for dirpath, _dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        with contextlib.suppress(OSError):
            dp.chmod(0o700)
        for fn in filenames:
            with contextlib.suppress(OSError):
                (dp / fn).chmod(0o600)


@pytest.fixture
def real_git_repo_factory(trusted_tmp: Path) -> Any:
    created: list[Path] = []

    def _create(repo_dir: Path, **kw: Any) -> tuple[str, str, str]:
        created.append(repo_dir)
        return _make_real_git_repo(repo_dir, **kw)

    try:
        yield _create
    finally:
        for repo in (*created, trusted_tmp / "clone_y"):
            if repo.exists():
                _chmod_tree_writable(repo)


def test_f16_real_checkout_positive_validation_and_ground_truth_artifact(
    trusted_tmp: Path, real_git_repo_factory: Any
) -> None:
    """F16 reopen positive twin: distinct clean git repos & accurate artifacts validate cleanly."""
    work_dir = trusted_tmp / "m2_work_pos"
    work_dir.mkdir(parents=True, exist_ok=True)
    repo_x, repo_y = trusted_tmp / "external" / "Super-brain2", trusted_tmp / "external" / "shared-agent-brain"
    head_x, root_x, lock_x = real_git_repo_factory(
        repo_x, project_name="Super-brain2", requires_python=">=3.14",
        uv_lock_bytes=b"version = 1\n# super-brain2 lock\n",
        src_relpaths=("src/superbrain/__init__.py", "src/superbrain/core.py"), root_marker="x-root",
    )
    head_y, root_y, lock_y = real_git_repo_factory(
        repo_y, project_name="shared-agent-brain", requires_python=">=3.11",
        uv_lock_bytes=b"version = 1\n# shared-agent-brain lock\n",
        src_relpaths=("src/shared_brain/__init__.py",), root_marker="y-root",
    )
    assert head_x != head_y and root_x != root_y

    m2_dyn = cast(Any, m2_helpers)
    spec_cls = m2_dyn.NativeRealTaskSpec
    load_fn, validate_fn, verify_fn = (
        m2_dyn.load_native_real_task_spec,
        m2_dyn.validate_native_real_task_spec,
        m2_dyn.verify_real_task_artifact,
    )
    spec_file = trusted_tmp / "native_task_spec.json"
    spec_file.write_text(
        json.dumps({
            "repo_x_dir": str(trusted_tmp / "placeholder_x"), "repo_y_dir": str(trusted_tmp / "placeholder_y"),
            "repo_x_label": "Super-brain2", "repo_y_label": "shared-agent-brain",
            "task_x_description": "Verify Super-brain2", "task_y_description": "Verify shared-agent-brain",
            "artifact_rel_path": ".m2_task_report.json", "kill_read_target_rel_path": "pyproject.toml",
        }),
        encoding="utf-8",
    )
    spec = load_fn(spec_file, repo_x_override=repo_x, repo_y_override=repo_y)
    assert spec.repo_x_dir == repo_x and spec.repo_y_dir == repo_y
    assert isinstance(spec_cls(repo_x_dir=repo_x, repo_y_dir=repo_y), spec_cls)

    prov = cast(dict[str, Any], validate_fn(spec, work_dir=work_dir, os_=os_adapters()))
    assert prov["repo_origin_kind"] == "real_git_checkout" and prov["synthetic_repos_seeded"] is False
    prov_text = canonical_json(prov).decode("utf-8")
    assert "C:\\Users" not in prov_text and "C:/Users" not in prov_text
    assert head_x in prov_text and head_y in prov_text and root_x in prov_text and root_y in prov_text

    for rp, name, r_py, l_sha, h_sha, cnt in (
        (repo_x, "Super-brain2", ">=3.14", lock_x, head_x, 2),
        (repo_y, "shared-agent-brain", ">=3.11", lock_y, head_y, 1),
    ):
        (rp / ".m2_task_report.json").write_text(
            json.dumps({
                "project_name": name, "requires_python": r_py,
                "uv_lock_sha256": l_sha, "git_head": h_sha, "tracked_src_py_count": cnt,
            }),
            encoding="utf-8",
        )
        res = cast(dict[str, Any], verify_fn(rp, artifact_rel_path=".m2_task_report.json"))
        assert res["ok"] is True and res["errors"] == [] and str(res["artifact_sha256"]).startswith("sha256:")
        obs = cast(dict[str, Any], res["observed_fields"])
        assert (obs["project_name"], obs["requires_python"], obs["uv_lock_sha256"], obs["git_head"]) == (
            name, r_py, l_sha, h_sha
        )
        assert obs["tracked_src_py_count"] == cnt


def test_f16_real_checkout_and_artifact_negative_twins(
    trusted_tmp: Path,
    real_git_repo_factory: Any,
) -> None:
    """F16 reopen negative twins: invalid checkouts and tampered task artifacts fail closed."""
    m2_dyn = cast(Any, m2_helpers)
    spec_cls = m2_dyn.NativeRealTaskSpec
    validate_fn = m2_dyn.validate_native_real_task_spec
    verify_fn = m2_dyn.verify_real_task_artifact
    os_ = os_adapters()

    base_work = trusted_tmp / "m2_work_neg"
    base_work.mkdir(parents=True, exist_ok=True)
    good_x = trusted_tmp / "good_x"
    good_y = trusted_tmp / "good_y"
    head_x, _rx, lock_x = real_git_repo_factory(
        good_x, project_name="Super-brain2", requires_python=">=3.14",
        uv_lock_bytes=b"lock-x\n", src_relpaths=("src/superbrain/__init__.py",), root_marker="x",
    )
    real_git_repo_factory(
        good_y, project_name="shared-agent-brain", requires_python=">=3.11",
        uv_lock_bytes=b"lock-y\n", src_relpaths=("src/shared_brain/__init__.py",), root_marker="y",
    )

    # (a) non-git directory
    non_git = trusted_tmp / "non_git_x"
    non_git.mkdir(parents=True, exist_ok=True)
    (non_git / "pyproject.toml").write_text('[project]\nname = "ng"\n', encoding="utf-8")
    with pytest.raises((ValueError, BrainError, RuntimeError)):
        validate_fn(spec_cls(repo_x_dir=non_git, repo_y_dir=good_y), work_dir=base_work, os_=os_)

    # (b) repo placed inside work_dir
    inside_x = base_work / "inside_x"
    real_git_repo_factory(
        inside_x, project_name="Inside-X", requires_python=">=3.14",
        uv_lock_bytes=b"lock-in\n", src_relpaths=("src/in_x/__init__.py",), root_marker="inside",
    )
    with pytest.raises((ValueError, BrainError, RuntimeError)):
        validate_fn(spec_cls(repo_x_dir=inside_x, repo_y_dir=good_y), work_dir=base_work, os_=os_)

    # (c) shared root commit, (d) dirty git checkout, (e) synthetic check_x.py/check_y.py marker
    clone_y = trusted_tmp / "clone_y"
    subprocess.run(["git", "clone", str(good_x), str(clone_y)], check=True, capture_output=True)
    with pytest.raises((ValueError, BrainError, RuntimeError)):
        validate_fn(spec_cls(repo_x_dir=good_x, repo_y_dir=clone_y), work_dir=base_work, os_=os_)

    dirty_x = trusted_tmp / "dirty_x"
    real_git_repo_factory(
        dirty_x, project_name="Dirty-X", requires_python=">=3.14",
        uv_lock_bytes=b"lock-dx\n", src_relpaths=("src/dx/__init__.py",), root_marker="dirty",
    )
    (dirty_x / "untracked.tmp").write_text("dirty\n", encoding="utf-8")
    with pytest.raises((ValueError, BrainError, RuntimeError)):
        validate_fn(spec_cls(repo_x_dir=dirty_x, repo_y_dir=good_y), work_dir=base_work, os_=os_)

    for syn_id, marker_rel in (("syn_x", "check_x.py"), ("syn_y", "check_y.py")):
        syn_dir = trusted_tmp / syn_id
        real_git_repo_factory(
            syn_dir, project_name=syn_id, requires_python=">=3.14",
            uv_lock_bytes=b"lock-syn\n", src_relpaths=("src/sx/__init__.py", marker_rel), root_marker=syn_id,
        )
        with pytest.raises((ValueError, BrainError, RuntimeError)):
            validate_fn(spec_cls(repo_x_dir=syn_dir, repo_y_dir=good_y), work_dir=base_work, os_=os_)

    # (f) traversal artifact_rel_path or untracked kill_read_target_rel_path
    for kw in ({"artifact_rel_path": "../escape.json"}, {"kill_read_target_rel_path": "missing_untracked.toml"}):
        with pytest.raises((ValueError, BrainError, RuntimeError)):
            validate_fn(spec_cls(repo_x_dir=good_x, repo_y_dir=good_y, **kw), work_dir=base_work, os_=os_)

    # (g) single-field tampering, traversal, malformed JSON, and optional symlink rejection in verify_real_task_artifact
    valid_art = {
        "project_name": "Super-brain2", "requires_python": ">=3.14",
        "uv_lock_sha256": lock_x, "git_head": head_x, "tracked_src_py_count": 1,
    }
    for bad_field, bad_val in (
        ("git_head", "0" * 40), ("uv_lock_sha256", digest_bytes(b"wrong-lock")),
        ("tracked_src_py_count", 99), ("project_name", "wrong-project"), ("requires_python", ">=3.99"),
    ):
        tampered = {**valid_art, bad_field: bad_val}
        (good_x / ".m2_task_report.json").write_text(json.dumps(tampered), encoding="utf-8")
        v_bad = cast(dict[str, Any], verify_fn(good_x, artifact_rel_path=".m2_task_report.json"))
        assert v_bad["ok"] is False and v_bad["errors"], f"F16: tampered {bad_field} accepted: {v_bad}"

    v_trav = cast(dict[str, Any], verify_fn(good_x, artifact_rel_path="../escape.json"))
    assert v_trav["ok"] is False and v_trav["errors"]
    (good_x / ".m2_task_report.json").write_text("{not-json", encoding="utf-8")
    v_mal = cast(dict[str, Any], verify_fn(good_x, artifact_rel_path=".m2_task_report.json"))
    assert v_mal["ok"] is False and v_mal["errors"]

    target_real = trusted_tmp / "outside_art.json"
    target_real.write_text(json.dumps(valid_art), encoding="utf-8")
    link_art = good_x / ".m2_symlink_report.json"
    try:
        os.symlink(target_real, link_art)
    except OSError:
        pass
    else:
        v_sym = cast(dict[str, Any], verify_fn(good_x, artifact_rel_path=".m2_symlink_report.json"))
        assert v_sym["ok"] is False and v_sym["errors"]


def test_f16_fixture_receipt_explicitly_marks_synthetic_origin(trusted_tmp: Path) -> None:
    """F16 reopen: fixture rehearsal stays green while labeling synthetic repo origin explicitly."""
    rep = rehearse_m2.run_m2_rehearsal(trusted_tmp / "f16_fix_prov", mode="fixture")
    assert rep["passed"] is True
    assert rep["receipt_kind"] == "fixture"
    prov = rep.get("real_task_provenance")
    assert isinstance(prov, dict), f"F16: fixture receipt missing real_task_provenance: {rep}"
    assert prov.get("repo_origin_kind") == "synthetic_fixture"
    assert prov.get("synthetic_repos_seeded") is True
