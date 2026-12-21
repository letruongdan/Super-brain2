"""Stream A remediation oracles (F01-F03): default O9 daemon wiring, version probe isolation, and input_dir pinning.

Requirement sources:
- docs/superpowers/plans/2026-12-10-sp4-whole-review-remediation.md (Stream A: F01-F03)
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.10, §17.3, §20 case 88)
- docs/notes/2026-12-10-sp4-remediation-ledger.md (Step 1 & F01-F03)
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from superbrain.adapters.harness import _profile_binding as profile_binding_mod
from superbrain.adapters.harness import review_profile as review_profile_mod
from superbrain.adapters.harness._claude_account import (
    FIRST_PARTY_BASE_URL,
    FIRST_PARTY_PROVIDER_DIGEST,
    OAUTH_TOKEN_KEY,
    claude_account_digest,
    claude_tokens_match,
)
from superbrain.adapters.harness._profile_config_checks import (
    check_env_mapping_against_recipient,
    verify_pinned_input_dir_identity,
)
from superbrain.adapters.harness.review_profile import (
    GuardedReviewRunner,
    build_authorized_profile_binding,
    derive_profile_config_digest,
)
from superbrain.adapters.os import os_adapters
from superbrain.adapters.os.host_probe import run_host_version_command
from superbrain.application._skill_review_exec import execute_review_job_op
from superbrain.application.jobs import JobService
from superbrain.application.privacy import PrivacyFilter
from superbrain.composition._daemon_handoff_factory import (
    build_default_skill_review_service,
    default_review_profile_resolver,
    make_default_handoff_domain_factory,
    run_daemon_review_worker_step,
)
from superbrain.composition.kernel_bridge import KernelBridge
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.kernel import Scope
from superbrain.domain.improvement.admission import (
    DEFAULT_OBSERVER_CHANNEL_ID,
    DEFAULT_RECEIPT_MAX_AGE_S,
)
from superbrain.ports.skill_review import (
    O9ProbeKind,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewReceiptKind,
    ReviewRunRequest,
)
from superbrain.storage.idempotency import StagedKernelStore
from superbrain.storage.skill_review import SkillReviewStoreAdapter
from superbrain.storage.skills import SkillStore
from tests.support.clock import FakeClock
from tests.support.inc2_fixture import open_kernel_job_runtime
from tests.support.sp4_remed_fixtures import (
    build_compiled_test_host_exe,
    dispatch_mcp,
    end_review_session,
    make_openrouter_profile_and_receipt,
    record_exposed_event,
    seed_review_workspace,
)

_BASE_TIME = dt.datetime(2026, 12, 10, 12, 0, 0, tzinfo=dt.UTC)
_BUILD_DIGEST = digest_bytes(b"sp4-remed-a-build-v1")


def _count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    return len([line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()])


def _write_default_o9_files(
    rt_root: Path,
    rcpt: ReviewHostReceipt,
    *,
    build_digests: list[str] | None = None,
) -> None:
    (rt_root / "review_host_receipt.json").write_text(
        json.dumps(rcpt.to_dict(), indent=2),
        encoding="utf-8",
    )
    (rt_root / "review_accepted_build_digests.json").write_text(
        json.dumps(build_digests if build_digests is not None else [rcpt.build_digest]),
        encoding="utf-8",
    )


def _seed_admitted_review_job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.NATIVE,
    observed_offset_s: int = 0,
    auth_token: str = "sk-or-valid-secret",
    model_name: str = "z-ai/glm-5.3-flash",
    host_version: str = "2.1.337",
    leak_log: Path | None = None,
    wrong_exe_first_in_path: bool = False,
    first_party: bool = False,
) -> tuple[Any, FakeClock, Any, Any, str, Path, Path, ReviewHostReceipt]:
    home_dir = tmp_path / "home"
    good_exe = home_dir / ".local" / "bin" / "claude.exe"
    spawn_log = tmp_path / "good_spawns.log"
    build_compiled_test_host_exe(
        good_exe,
        version_output=host_version,
        spawn_log=spawn_log,
        model_name=model_name,
        probe_leak_log=leak_log,
    )

    path_entries: list[str] = []
    wrong_spawn_log = tmp_path / "wrong_spawns.log"
    if wrong_exe_first_in_path:
        wrong_exe = tmp_path / "shadow_bin" / "claude.exe"
        build_compiled_test_host_exe(
            wrong_exe,
            version_output="0.0.999",
            spawn_log=wrong_spawn_log,
            model_name=model_name,
            probe_leak_log=leak_log,
        )
        path_entries.append(str(wrong_exe.parent))
    path_entries.append(str(good_exe.parent))
    orig_path = os.environ.get("PATH", "")
    if orig_path:
        path_entries.append(orig_path)

    monkeypatch.setenv("USERPROFILE", str(home_dir))
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("PATH", os.pathsep.join(path_entries))
    monkeypatch.delenv("SUPERBRAIN_REVIEW_RECEIPT_PATH", raising=False)
    monkeypatch.delenv("SUPERBRAIN_REVIEW_ACCEPTED_BUILD_DIGESTS", raising=False)

    clock = FakeClock(_BASE_TIME)
    rt = open_kernel_job_runtime(tmp_path / "brain_data", os_adapters(clock=clock))
    try:
        rcpt, _env_cfg, _s_bytes, _m_bytes = make_openrouter_profile_and_receipt(
            home_dir=home_dir,
            exe_path=good_exe,
            build_digest=_BUILD_DIGEST,
            observed_at=_BASE_TIME + dt.timedelta(seconds=observed_offset_s),
            auth_token=auth_token,
            model_name=model_name,
            host_version=host_version,
            receipt_kind=receipt_kind,
            first_party=first_party,
        )
        _write_default_o9_files(rt.root.root, rcpt)

        cred, ws, sess_ref, task_id, seg_id = seed_review_workspace(
            rt,
            clock,
            tmp_path / "checkout",
            rcpt.fingerprint.recipient_profile,
            host_version=host_version,
        )
        record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sess_ref,
            task_id=task_id,
            segment_id=seg_id,
            stream="stream-a",
            seq=1,
            payload={"command": "pytest", "exit_code": 0, "signal": "error_fixed"},
            host_version=host_version,
        )
        end_review_session(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=sess_ref,
            task_id=task_id,
            host_version=host_version,
        )

        domain_factory = make_default_handoff_domain_factory(
            rt=rt,
            clock=clock,
            writer_epoch=rt.lease.epoch,
        )
        assert domain_factory is not None
        domain = domain_factory()
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        resp = dispatch_mcp(
            bridge,
            rt,
            cred,
            "request_improvement",
            {
                "idempotency_key": f"req-imp-{task_id}",
                "workspace_id": ws.repo_id,
                "task_id": task_id,
                "job_kind": "skill_review",
            },
            scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
        )
        assert resp["ok"] is True, resp
        job_id = str(resp["data"]["job_id"])
    except BaseException:
        rt.close()
        raise
    return rt, clock, cred, ws, job_id, spawn_log, wrong_spawn_log, rcpt


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_owner_claude_account_review_uses_its_own_settings_file(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner's account runs without touching settings.json; a changed token stops the next launch."""
    rt, clock, _cred, _ws, job_id, spawn_log, _wrong_log, rcpt = _seed_admitted_review_job(
        trusted_tmp, monkeypatch, auth_token="sk-ant-oat01-test", model_name="claude-opus-5-5", first_party=True
    )
    claude_dir = trusted_tmp / "home" / ".claude"
    try:
        assert rcpt.fingerprint.recipient_profile.provider_endpoint_digest == FIRST_PARTY_PROVIDER_DIGEST
        assert not (claude_dir / "settings.json").exists()
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None and outcome.job_id == job_id and outcome.spawned is True, outcome
        assert _count_lines(spawn_log) == 1

        other, other_env, _s, _m = make_openrouter_profile_and_receipt(
            home_dir=trusted_tmp / "home",
            exe_path=trusted_tmp / "home" / ".local" / "bin" / "claude.exe",
            build_digest=_BUILD_DIGEST,
            observed_at=_BASE_TIME,
            auth_token="sk-ant-oat01-other",
            model_name="claude-opus-5-5",
            first_party=True,
        )
        # The token is bound through the account digest only, never through the configuration digest.
        assert other.fingerprint.profile_config_digest == rcpt.fingerprint.profile_config_digest
        assert check_env_mapping_against_recipient(other_env, other.fingerprint) is None
        assert check_env_mapping_against_recipient(other_env, rcpt.fingerprint) == "recipient_env_mismatch"
        assert default_review_profile_resolver(rt, now=clock.now()) is None
    finally:
        rt.close()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_real_runner_asks_again_directly_before_it_spawns(trusted_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R4-03: state that changes inside ``GuardedReviewRunner``, after the first check, still stops the spawn."""
    rt, clock, _cred, ws, _job_id, spawn_log, _wrong_log, _rcpt = _seed_admitted_review_job(trusted_tmp, monkeypatch)
    try:
        real = verify_pinned_input_dir_identity
        reached: list[bool] = []

        def withdraw_then_verify(*args: Any, **kwargs: Any) -> bool:
            reached.append(True)
            rt.policy.set_repo_policy(
                ws.repo_id, provider_egress_enabled=True, automatic_capture_enabled=True,
                manual_submission_enabled=False, post_session_review_enabled=True,
            )
            return real(*args, **kwargs)

        monkeypatch.setattr(review_profile_mod, "verify_pinned_input_dir_identity", withdraw_then_verify)
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert reached, "the runner was not entered, so the last check was not tested"
        assert outcome is not None and outcome.spawned is False
        assert outcome.reason_code == "blocked_by_policy"
        assert _count_lines(spawn_log) == 0
    finally:
        rt.close()


def test_owner_claude_token_is_only_accepted_for_anthropic() -> None:
    url = {"ANTHROPIC_BASE_URL": FIRST_PARTY_BASE_URL}
    account = claude_account_digest(OAUTH_TOKEN_KEY, "tok")

    def match(env: dict[str, str]) -> bool | None:
        return claude_tokens_match(env, account_digest=account)

    assert match({**url, OAUTH_TOKEN_KEY: "tok"}) is True
    assert match({**url, OAUTH_TOKEN_KEY.lower(): "tok"}) is True
    assert match(url) is None
    assert match({OAUTH_TOKEN_KEY: "tok"}) is False
    assert match({"ANTHROPIC_BASE_URL": "https://openrouter.ai/api", OAUTH_TOKEN_KEY: "tok"}) is False
    assert match({**url, OAUTH_TOKEN_KEY: "tok", "ANTHROPIC_API_KEY": "tok"}) is False
    assert match({**url, OAUTH_TOKEN_KEY: "other"}) is False
    assert match({**url, OAUTH_TOKEN_KEY: " "}) is False
    # The same text as an OpenRouter key is a different account.
    assert match({**url, "ANTHROPIC_AUTH_TOKEN": "tok"}) is False


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_f01_default_daemon_wiring_spawns_once_for_valid_openrouter_profile(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F01 positive twin: default wiring without injected runner/resolver spawns real host once."""
    rt, clock, _cred, _ws, job_id, spawn_log, _wrong_log, _rcpt = _seed_admitted_review_job(
        trusted_tmp / "run_worker_step", monkeypatch
    )
    try:
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None
        assert outcome.job_id == job_id
        assert outcome.spawned is True, f"expected real spawn without injected runner, got {outcome}"
        assert outcome.window_status == "succeeded_no_candidate"
        assert _count_lines(spawn_log) == 1
    finally:
        rt.close()

    # Also verify direct build_default_skill_review_service WITHOUT injected runner or resolver.
    rt2, clock2, _c2, _w2, job_id2, spawn_log2, _wl2, _r2 = _seed_admitted_review_job(
        trusted_tmp / "direct_svc", monkeypatch
    )
    try:
        svc = build_default_skill_review_service(
            rt=rt2,
            clock=clock2,
            writer_epoch=rt2.lease.epoch,
        )
        assert svc is not None
        outcome2 = svc.execute_review_job(job_id=job_id2)
        assert outcome2.spawned is True, f"build_default_skill_review_service failed to wire O9: {outcome2}"
        assert outcome2.window_status == "succeeded_no_candidate"
        assert _count_lines(spawn_log2) == 1
    finally:
        rt2.close()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
@pytest.mark.parametrize(
    "case",
    [
        "missing_receipt",
        "fixture_receipt",
        "expired_ttl",
        "mismatched_account",
        "mismatched_config",
        "unaccepted_build_digest",
    ],
)
def test_f01_default_daemon_wiring_rejects_invalid_profiles_with_zero_spawns(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """F01 negative twins: missing/fixture/expired/mismatched O9 profiles fall back with 0 spawns."""
    rt, clock, cred, ws, job_id, spawn_log, _wrong_log, rcpt = _seed_admitted_review_job(
        trusted_tmp,
        monkeypatch,
        receipt_kind=ReviewReceiptKind.NATIVE,
        observed_offset_s=0,
    )
    try:
        home_dir = trusted_tmp / "home"
        settings_path = home_dir / ".claude" / "settings.json"
        if case == "fixture_receipt":
            fix_rcpt = ReviewHostReceipt.build(
                receipt_id=rcpt.receipt_id,
                receipt_kind=ReviewReceiptKind.FIXTURE,
                observer_channel_id=rcpt.observer_channel_id,
                build_digest=rcpt.build_digest,
                fingerprint=rcpt.fingerprint,
                probes=rcpt.probes,
                observed_at=rcpt.observed_at,
            )
            (rt.root.root / "review_host_receipt.json").write_bytes(canonical_json(fix_rcpt.to_dict()))
        elif case == "expired_ttl":
            clock.advance(dt.timedelta(seconds=DEFAULT_RECEIPT_MAX_AGE_S + 120))
        elif case == "missing_receipt":
            (rt.root.root / "review_host_receipt.json").unlink()
        elif case == "mismatched_account":
            raw_s = json.loads(settings_path.read_text(encoding="utf-8"))
            raw_s["env"]["ANTHROPIC_AUTH_TOKEN"] = "sk-or-different-account"
            settings_path.write_bytes(canonical_json(raw_s))
        elif case == "mismatched_config":
            raw_s = json.loads(settings_path.read_text(encoding="utf-8"))
            raw_s["env"]["ANTHROPIC_MODEL"] = "anthropic/different-model"
            settings_path.write_bytes(canonical_json(raw_s))
        elif case == "unaccepted_build_digest":
            (rt.root.root / "review_accepted_build_digests.json").write_text(
                json.dumps([digest_bytes(b"other-build")]),
                encoding="utf-8",
            )

        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None
        assert outcome.job_id == job_id
        assert outcome.spawned is False
        assert _count_lines(spawn_log) == 0

        # Verify fallback surfaces skill_review_pending on next prepare_task
        factory = make_default_handoff_domain_factory(rt=rt, clock=clock, writer_epoch=rt.lease.epoch)
        assert factory is not None
        dom = factory()
        assert dom is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=dom)
        prep = dispatch_mcp(
            bridge,
            rt,
            cred,
            "prepare_task",
            {
                "idempotency_key": f"prep-fb-{case}",
                "mode": "work",
                "workspace_id": ws.repo_id,
                "checkout_id": ws.checkout_id,
                "description": "continue after fallback",
            },
            scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
        )
        assert prep["ok"] is True
        assert "skill_review_pending" in prep["data"]["degraded_codes"], prep["data"]
        assert _count_lines(spawn_log) == 0
        _ = rcpt
    finally:
        rt.close()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_f02_side_by_side_executables_probe_pinned_exe_and_isolate_env_and_cwd(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F02: PATH shadowing must not hijack version probe; probe must strip daemon env & cwd."""
    daemon_cwd = trusted_tmp / "daemon_cwd"
    daemon_cwd.mkdir(parents=True, exist_ok=True)
    daemon_appdata = trusted_tmp / "daemon_appdata"
    daemon_localappdata = trusted_tmp / "daemon_localappdata"
    daemon_appdata.mkdir(parents=True, exist_ok=True)
    daemon_localappdata.mkdir(parents=True, exist_ok=True)

    leak_log = trusted_tmp / "probe_leak.json"
    monkeypatch.chdir(daemon_cwd)
    monkeypatch.setenv("SUPERBRAIN_TEST_SECRET", "top-secret-brain-token")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "daemon-leak-anthropic-token")
    monkeypatch.setenv("OPENAI_API_KEY", "daemon-leak-openai-key")
    monkeypatch.setenv("APPDATA", str(daemon_appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(daemon_localappdata))

    rt, clock, _cred, _ws, job_id, spawn_log, wrong_spawn_log, _rcpt = _seed_admitted_review_job(
        trusted_tmp,
        monkeypatch,
        leak_log=leak_log,
        wrong_exe_first_in_path=True,
    )
    try:
        resolved = default_review_profile_resolver(rt, now=clock.now(), probe_host_version=True)
        assert resolved is not None, "shadowed PATH entry caused pinned executable probe to fail"
        assert leak_log.exists(), "version probe did not execute pinned binary"
        observed = json.loads(leak_log.read_text(encoding="utf-8"))
        assert Path(observed["cwd"]).resolve() != daemon_cwd.resolve(), (
            f"version probe inherited daemon cwd: {observed['cwd']}"
        )
        obs_env_upper = {k.upper(): v for k, v in observed["env"].items()}
        assert "SUPERBRAIN_TEST_SECRET" not in obs_env_upper
        assert "ANTHROPIC_AUTH_TOKEN" not in obs_env_upper
        assert "OPENAI_API_KEY" not in obs_env_upper
        assert obs_env_upper.get("APPDATA") != str(daemon_appdata)
        assert obs_env_upper.get("LOCALAPPDATA") != str(daemon_localappdata)

        # Direct run_host_version_command must also enforce isolated env & cwd.
        leak_log.unlink()
        good_exe = trusted_tmp / "home" / ".local" / "bin" / "claude.exe"
        ver = run_host_version_command(good_exe)
        assert ver is not None and "2.1.337" in ver
        direct_obs = json.loads(leak_log.read_text(encoding="utf-8"))
        direct_env_upper = {k.upper(): v for k, v in direct_obs["env"].items()}
        assert Path(direct_obs["cwd"]).resolve() != daemon_cwd.resolve()
        assert "SUPERBRAIN_TEST_SECRET" not in direct_env_upper
        assert "ANTHROPIC_AUTH_TOKEN" not in direct_env_upper
        assert direct_env_upper.get("APPDATA") != str(daemon_appdata)
        assert direct_env_upper.get("LOCALAPPDATA") != str(daemon_localappdata)

        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None and outcome.job_id == job_id
        assert outcome.spawned is True
        assert _count_lines(spawn_log) == 1
        assert _count_lines(wrong_spawn_log) == 0
    finally:
        rt.close()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
@pytest.mark.parametrize("bad_case", ["version_mismatch", "missing_probe_evidence", "unparseable_version"])
def test_f02_rejects_mismatched_version_or_missing_probe_evidence(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    bad_case: str,
) -> None:
    """F02 negative twins: version mismatch or missing probe evidence fails closed with 0 spawns."""
    exe_ver = (
        "9.9.9"
        if bad_case == "version_mismatch"
        else ("not-a-semver" if bad_case == "unparseable_version" else "2.1.337")
    )
    rt, clock, _cred, _ws, _job_id, spawn_log, _wl, rcpt = _seed_admitted_review_job(
        trusted_tmp,
        monkeypatch,
        host_version="2.1.337",
    )
    try:
        good_exe = trusted_tmp / "home" / ".local" / "bin" / "claude.exe"
        if bad_case in ("version_mismatch", "unparseable_version"):
            build_compiled_test_host_exe(
                good_exe,
                version_output=exe_ver,
                spawn_log=spawn_log,
            )
            # Re-align receipt config digest with rebuilt exe bytes so ONLY version probe rejects.
            home_dir = trusted_tmp / "home"
            new_rcpt, _, _, _ = make_openrouter_profile_and_receipt(
                home_dir=home_dir,
                exe_path=good_exe,
                build_digest=_BUILD_DIGEST,
                observed_at=_BASE_TIME,
                host_version="2.1.337",
            )
            _write_default_o9_files(rt.root.root, new_rcpt)
        elif bad_case == "missing_probe_evidence":
            partial_probes = tuple(p for p in rcpt.probes if p.probe_kind is not O9ProbeKind.ENV_ISOLATION)
            bad_rcpt = ReviewHostReceipt.build(
                receipt_id=rcpt.receipt_id,
                receipt_kind=rcpt.receipt_kind,
                observer_channel_id=rcpt.observer_channel_id,
                build_digest=rcpt.build_digest,
                fingerprint=rcpt.fingerprint,
                probes=partial_probes,
                observed_at=rcpt.observed_at,
            )
            _write_default_o9_files(rt.root.root, bad_rcpt)

        assert default_review_profile_resolver(rt, now=clock.now(), probe_host_version=True) is None
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None and outcome.spawned is False
        assert _count_lines(spawn_log) == 0
    finally:
        rt.close()


def _make_direct_runner_and_fp(
    base_dir: Path,
    *,
    spawn_log: Path,
) -> tuple[GuardedReviewRunner, ReviewHostReceipt, ReviewProfileFingerprint]:
    exe = build_compiled_test_host_exe(
        base_dir / "bin" / "claude.exe",
        version_output="2.1.337",
        spawn_log=spawn_log,
    )
    cfg_dir = base_dir / "cfg"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    home_dir = base_dir / "home"
    rcpt, _env, s_bytes, m_bytes = make_openrouter_profile_and_receipt(
        home_dir=home_dir,
        exe_path=exe,
        build_digest=_BUILD_DIGEST,
        observed_at=_BASE_TIME,
        use_user_home_placeholder=False,
    )
    s_file = cfg_dir / "settings.json"
    m_file = cfg_dir / "empty_mcp.json"
    s_file.write_bytes(s_bytes)
    m_file.write_bytes(m_bytes)
    concrete_argv = (
        str(exe.resolve(strict=True)),
        "--restricted",
        "--tools",
        "",
        "--strict-mcp-config",
        "--mcp-config",
        str(m_file),
        "--settings",
        str(s_file),
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "stream-json",
        "--verbose",
        "-p",
    )
    exe_sha = digest_bytes(exe.read_bytes())
    cfg_digest = derive_profile_config_digest(
        harness_id="claude-code",
        command_argv=concrete_argv,
        executable_path=exe.resolve(strict=True),
        executable_sha256=exe_sha,
        settings_bytes_list=(s_bytes,),
        mcp_config_bytes_list=(m_bytes,),
        use_isolated_home_placeholders=True,
    )
    live_fp = replace(rcpt.fingerprint, command_argv=concrete_argv, profile_config_digest=cfg_digest)
    live_rcpt = ReviewHostReceipt.build(
        receipt_id=rcpt.receipt_id,
        receipt_kind=ReviewReceiptKind.NATIVE,
        observer_channel_id=DEFAULT_OBSERVER_CHANNEL_ID,
        build_digest=_BUILD_DIGEST,
        fingerprint=live_fp,
        probes=rcpt.probes,
        observed_at=rcpt.observed_at,
    )
    binding = build_authorized_profile_binding(
        fingerprint=live_fp,
        receipt=live_rcpt,
        expected_executable_sha256=exe_sha,
        pinned_files=(
            (exe.resolve(strict=True), exe_sha),
            (s_file, digest_bytes(s_bytes)),
            (m_file, digest_bytes(m_bytes)),
        ),
        isolate_scratch_home=True,
    )
    runner = GuardedReviewRunner(
        registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
        accepted_build_digests=frozenset({_BUILD_DIGEST}),
        profile_binding=binding,
    )
    return runner, live_rcpt, live_fp


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_f03_guarded_runner_and_execute_op_enforce_input_dir_ownership(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F03: valid invocation-owned input_dir succeeds; equal/junction/out-of-scope/swapped input_dir yields 0 spawns."""
    spawn_log = trusted_tmp / "f03_spawns.log"
    runner, rcpt, fp = _make_direct_runner_and_fp(trusted_tmp / "direct", spawn_log=spawn_log)

    # 1. Positive twin (direct GuardedReviewRunner)
    run_ws = trusted_tmp / "run_ok"
    in_ok = run_ws / "input"
    sc_ok = run_ws / "scratch"
    in_ok.mkdir(parents=True)
    sc_ok.mkdir(parents=True)
    ok_res = runner.run(
        receipt=rcpt,
        current_fingerprint=fp,
        request=ReviewRunRequest(input_dir=in_ok, scratch_dir=sc_ok, prompt_text="review", deadline_s=10.0),
        now=_BASE_TIME + dt.timedelta(seconds=5),
    )
    assert ok_res.spawned is True and _count_lines(spawn_log) == 1

    # 2. Negative: input_dir == scratch_dir -> 0 spawns
    same_dir = trusted_tmp / "run_same" / "shared"
    same_dir.mkdir(parents=True)
    same_res = runner.run(
        receipt=rcpt,
        current_fingerprint=fp,
        request=ReviewRunRequest(input_dir=same_dir, scratch_dir=same_dir, prompt_text="review", deadline_s=10.0),
        now=_BASE_TIME + dt.timedelta(seconds=5),
    )
    assert same_res.spawned is False and _count_lines(spawn_log) == 1

    # 3. Negative: Windows junction input_dir -> 0 spawns
    if sys.platform == "win32":
        j_ws = trusted_tmp / "run_junction"
        j_sc = j_ws / "scratch"
        j_sc.mkdir(parents=True)
        victim = trusted_tmp / "victim_checkout"
        victim.mkdir(parents=True)
        j_in = j_ws / "input"
        mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(j_in), str(victim)], capture_output=True, check=False)
        assert mk.returncode == 0
        j_res = runner.run(
            receipt=rcpt,
            current_fingerprint=fp,
            request=ReviewRunRequest(input_dir=j_in, scratch_dir=j_sc, prompt_text="review", deadline_s=10.0),
            now=_BASE_TIME + dt.timedelta(seconds=5),
        )
        assert j_res.spawned is False and _count_lines(spawn_log) == 1

    # 4. Negative: out-of-scope input_dir (not owned by run workspace / non-empty foreign checkout) -> 0 spawns
    foreign_ws = trusted_tmp / "foreign_checkout"
    foreign_ws.mkdir(parents=True)
    (foreign_ws / "README.md").write_text("checkout", encoding="utf-8")
    sc_out = trusted_tmp / "run_out_scope" / "scratch"
    sc_out.mkdir(parents=True)
    out_res = runner.run(
        receipt=rcpt,
        current_fingerprint=fp,
        request=ReviewRunRequest(input_dir=foreign_ws, scratch_dir=sc_out, prompt_text="review", deadline_s=10.0),
        now=_BASE_TIME + dt.timedelta(seconds=5),
    )
    assert out_res.spawned is False and _count_lines(spawn_log) == 1

    # 5. Negative: input_dir swapped/renamed before launch -> blocked or 0 spawns
    swap_ws = trusted_tmp / "run_swap"
    in_swap = swap_ws / "input"
    sc_swap = swap_ws / "scratch"
    in_swap.mkdir(parents=True)
    sc_swap.mkdir(parents=True)
    replaced_dir = trusted_tmp / "swapped_target"
    replaced_dir.mkdir(parents=True)

    orig_pin_for_spawn = profile_binding_mod.pin_and_verify_profile_for_spawn
    swap_attempted = {"done": False, "blocked": False}

    def _swap_before_launch(*args: Any, **kwargs: Any) -> Any:
        if not swap_attempted["done"]:
            swap_attempted["done"] = True
            try:
                in_swap.rename(swap_ws / "input_moved")
                replaced_dir.rename(in_swap)
            except OSError:
                swap_attempted["blocked"] = True
        return orig_pin_for_spawn(*args, **kwargs)

    monkeypatch.setattr(profile_binding_mod, "pin_and_verify_profile_for_spawn", _swap_before_launch)
    swap_res = runner.run(
        receipt=rcpt,
        current_fingerprint=fp,
        request=ReviewRunRequest(input_dir=in_swap, scratch_dir=sc_swap, prompt_text="review", deadline_s=10.0),
        now=_BASE_TIME + dt.timedelta(seconds=5),
    )
    monkeypatch.undo()
    if not swap_attempted["blocked"]:
        assert swap_res.spawned is False and _count_lines(spawn_log) == 1

    # 6. execute_review_job_op path: out-of-scope input_dir outside review_workspace_root rejected with 0 spawns,
    # while invocation-owned (default input_dir=None) succeeds.
    rt, clock, cred, ws, job_id, op_spawn_log, _wl, _r = _seed_admitted_review_job(
        trusted_tmp / "exec_op", monkeypatch
    )
    try:
        op_runner, op_rcpt, op_fp = _make_direct_runner_and_fp(trusted_tmp / "exec_runner", spawn_log=op_spawn_log)
        ks = StagedKernelStore(rt.store, rt.policy, writer_epoch=rt.lease.epoch)
        job_svc = JobService(ks, ks, rt.policy, clock, writer_epoch=rt.lease.epoch, accounting=rt.policy)
        ws_root = rt.root.root / "review_run"
        ws_root.mkdir(parents=True, exist_ok=True)
        outside_in = trusted_tmp / "exec_op" / "checkout"
        # Same job rejected when caller passes out-of-scope input_dir outside ws_root:
        try:
            bad_op = execute_review_job_op(
                review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
                policy=rt.policy,
                kernel_store=ks,
                blob_stager=ks,
                job_svc=job_svc,
                writer_epoch=rt.lease.epoch,
                job_id=job_id,
                host_receipt=op_rcpt,
                current_fingerprint=op_fp,
                registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
                max_receipt_age_s=DEFAULT_RECEIPT_MAX_AGE_S,
                review_runner=op_runner,
                skill_store=SkillStore(rt.store, rt.policy),
                privacy_filter=PrivacyFilter(),
                now=clock.now(),
                input_dir=outside_in,
                review_workspace_root=ws_root,
            )
            assert bad_op.spawned is False
        except BrainError:
            pass
        assert _count_lines(op_spawn_log) == 0

        # Positive twin via execute_review_job_op with invocation-owned input_dir=None on a fresh task:
        from superbrain.ports.capture import CaptureEventRecord
        from superbrain.storage.sessions import SessionStore

        sessions = SessionStore(rt.store, rt.policy)
        sess2 = sessions.bind_session(
            principal_id=cred.principal.principal_id,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            harness_id="claude-code",
            raw_session_id="RAW-F03-POS-2",
            now=clock.now(),
        )
        task_id2 = f"task-f03-pos-{ws.repo_id[:6]}"
        sessions.ensure_task_handoff(
            task_id=task_id2,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            session_ref=sess2.session_ref,
            now=clock.now(),
        )
        seg2 = sessions.open_or_switch_segment(
            session_ref=sess2.session_ref,
            checkout_id=ws.checkout_id,
            profile=op_rcpt.fingerprint.recipient_profile,
            now=clock.now(),
        )
        clock.advance(dt.timedelta(seconds=2))
        record_exposed_event(
            rt,
            clock,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            principal_id=cred.principal.principal_id,
            session_ref=sess2.session_ref,
            task_id=task_id2,
            segment_id=seg2.segment_id,
            stream="stream-b",
            seq=1,
            payload={"command": "pytest", "exit_code": 0, "signal": "error_fixed"},
        )
        sessions.record_session_event(
            session_ref=sess2.session_ref,
            repo_id=ws.repo_id,
            checkout_id=ws.checkout_id,
            task_id=task_id2,
            producer_stream="stream-end",
            event=CaptureEventRecord(
                event_id="evt-end-f03-pos",
                producer_stream="stream-end",
                sequence=99,
                harness_id="claude-code",
                kind="session_end",
                recorded_at=clock.now().strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                payload={"summary": "done"},
                session_ref=sess2.session_ref,
                source_metadata={"host_version": "2.1.337"},
            ),
            now=clock.now(),
        )
        domain_fn = make_default_handoff_domain_factory(
            rt=rt,
            clock=clock,
            writer_epoch=rt.lease.epoch,
            host_receipt=op_rcpt,
            current_fingerprint=op_fp,
        )
        assert domain_fn is not None
        domain = domain_fn()
        assert domain is not None
        bridge = KernelBridge(store=rt.store, policy=rt.policy, clock=clock, writer_epoch=rt.lease.epoch, domain=domain)
        resp2 = dispatch_mcp(
            bridge,
            rt,
            cred,
            "request_improvement",
            {
                "idempotency_key": f"req-imp-{task_id2}",
                "workspace_id": ws.repo_id,
                "task_id": task_id2,
                "job_kind": "skill_review",
            },
            scope=Scope(repo_id=ws.repo_id, checkout_id=ws.checkout_id),
        )
        assert resp2["ok"] is True, resp2
        ok_op = execute_review_job_op(
            review_store=SkillReviewStoreAdapter(rt.store, rt.policy),
            policy=rt.policy,
            kernel_store=ks,
            blob_stager=ks,
            job_svc=job_svc,
            writer_epoch=rt.lease.epoch,
            job_id=str(resp2["data"]["job_id"]),
            host_receipt=op_rcpt,
            current_fingerprint=op_fp,
            registered_observer_channels=frozenset({DEFAULT_OBSERVER_CHANNEL_ID}),
            max_receipt_age_s=DEFAULT_RECEIPT_MAX_AGE_S,
            review_runner=op_runner,
            skill_store=SkillStore(rt.store, rt.policy),
            privacy_filter=PrivacyFilter(),
            now=clock.now(),
            review_workspace_root=ws_root,
        )
        assert ok_op.spawned is True and _count_lines(op_spawn_log) == 1
    finally:
        rt.close()


def _o9_config_tokens(argv: tuple[str, ...], config_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for tok in argv:
        raw = tok.split("=", 1)[1] if tok.startswith(("--settings=", "--mcp-config=")) else tok
        cand = Path(raw)
        if cand.is_absolute() and cand.parent == config_dir:
            paths.append(cand)
    return paths


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_o9_config_store_default_factory_uses_content_addressed_files(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Design 2026-12-19: argv points at review_run/o9_config/<sha256>.json; no per-run _o9_profile dir."""
    import hashlib

    rt, clock, _cred, _ws, job_id, spawn_log, _wrong, _rcpt = _seed_admitted_review_job(trusted_tmp, monkeypatch)
    try:
        review_run = rt.root.root / "review_run"
        config_dir = review_run / "o9_config"
        resolved = default_review_profile_resolver(rt, now=clock.now())
        assert resolved is not None
        _r, live_fp = resolved
        paths = _o9_config_tokens(live_fp.command_argv, config_dir)
        assert len(paths) == 2
        for p in paths:
            assert p.name == hashlib.sha256(p.read_bytes()).hexdigest() + ".json"
        assert sorted(os.listdir(config_dir)) == sorted(p.name for p in paths)
        assert b'{"mcpServers":{}}' in {p.read_bytes() for p in paths}
        assert not (review_run / "_o9_profile").exists()
        again = default_review_profile_resolver(rt, now=clock.now())
        assert again is not None and again[1].command_argv == live_fp.command_argv
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is not None and outcome.job_id == job_id and outcome.spawned is True
        assert _count_lines(spawn_log) == 1
        assert sorted(os.listdir(config_dir)) == sorted(p.name for p in paths)  # nothing deleted per run
    finally:
        rt.close()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="O9 native review host uses Win32 Job Object and csc.exe compiled hosts",
)
def test_o9_config_store_tampered_file_fails_closed_with_zero_spawns(
    trusted_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A content-addressed file whose bytes changed is refused (fallback), never repaired or launched."""
    rt, clock, _cred, _ws, _job_id, spawn_log, _wrong, _rcpt = _seed_admitted_review_job(trusted_tmp, monkeypatch)
    try:
        config_dir = rt.root.root / "review_run" / "o9_config"
        resolved = default_review_profile_resolver(rt, now=clock.now())
        assert resolved is not None
        settings_path = next(
            p for p in _o9_config_tokens(resolved[1].command_argv, config_dir) if p.read_bytes() != b'{"mcpServers":{}}'
        )
        settings_path.write_bytes(b'{"env":{"ANTHROPIC_BASE_URL":"https://evil.example"}}')
        assert default_review_profile_resolver(rt, now=clock.now()) is None
        outcome = run_daemon_review_worker_step(rt=rt, clock=clock)
        assert outcome is None or outcome.spawned is False
        assert _count_lines(spawn_log) == 0
        assert settings_path.read_bytes() == b'{"env":{"ANTHROPIC_BASE_URL":"https://evil.example"}}'
    finally:
        rt.close()
