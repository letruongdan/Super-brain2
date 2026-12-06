"""SP4-0 oracle: O9 read-only review host profile verification, isolation, and 0-spawn guards.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.10, §17.3, §19, §20 case 88)
- docs/superpowers/plans/2026-12-05-sp4-review-promotion.md (SP4-0)
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import superbrain.adapters.harness.review_profile as review_profile
from scripts import probe_o9_hosts
from superbrain.adapters.harness.review_profile import (
    REQUIRED_O9_PROBES,
    GuardedReviewRunner,
    build_isolated_review_env,
    spawn_bounded_process,
    verify_review_host_receipt,
)
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError, ErrorCode
from superbrain.ports.continuity import RecipientProfile
from superbrain.ports.skill_review import (
    REVIEW_HOST_RECEIPT_SCHEMA_VERSION,
    O9ProbeKind,
    O9ProbeObservation,
    ReviewHostReceipt,
    ReviewProfileFingerprint,
    ReviewProfileState,
    ReviewReceiptKind,
    ReviewRunRequest,
)
from tests.support.inc2_native_owner import process_started_at_for_pid

_REGISTERED_CHANNELS = frozenset({"sp4-o9-local-observer-v1"})
_BUILD_DIGEST = digest_bytes(b"sp4-o9-build-v1")
_CONFIG_DIGEST = digest_bytes(b"claude-openrouter-readonly-v1")
_OPENROUTER_PROVIDER_DIGEST = digest_bytes(b"https://openrouter.ai/api")
_DIRECT_ANTHROPIC_PROVIDER_DIGEST = digest_bytes(b"https://api.anthropic.com")
_MODEL_DIGEST = digest_bytes(b"z-ai/glm-5.3-flash")
_ACCOUNT_DIGEST = digest_bytes(b"openrouter-account-1")


def _verified_recipient() -> RecipientProfile:
    return RecipientProfile(
        harness_id="claude-code",
        provider_endpoint_digest=_OPENROUTER_PROVIDER_DIGEST,
        model_config_digest=_MODEL_DIGEST,
        account_digest=_ACCOUNT_DIGEST,
    )


def _sample_fingerprint() -> ReviewProfileFingerprint:
    return ReviewProfileFingerprint(
        os_name=sys.platform,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=("claude", "--restricted", "--tools", "", "-p"),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )


def _all_passing_probes() -> tuple[O9ProbeObservation, ...]:
    return tuple(
        O9ProbeObservation(
            probe_kind=kind,
            passed=True,
            detail_code="ok_win32_job_contained_n2" if kind is O9ProbeKind.DEADLINE_CLEANUP else "ok",
        )
        for kind in REQUIRED_O9_PROBES
    )


def _build_receipt(
    *,
    fingerprint: ReviewProfileFingerprint | None = None,
    receipt_kind: ReviewReceiptKind = ReviewReceiptKind.NATIVE,
    observer_channel_id: str = "sp4-o9-local-observer-v1",
    probes: tuple[O9ProbeObservation, ...] | None = None,
    observed_at: str = "2026-12-05T15:00:00Z",
) -> ReviewHostReceipt:
    return ReviewHostReceipt.build(
        receipt_id="rcpt-sp4-o9-001",
        receipt_kind=receipt_kind,
        observer_channel_id=observer_channel_id,
        build_digest=_BUILD_DIGEST,
        fingerprint=fingerprint or _sample_fingerprint(),
        probes=probes if probes is not None else _all_passing_probes(),
        observed_at=observed_at,
    )


def _sample_request(tmp_path: Path) -> ReviewRunRequest:
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    return ReviewRunRequest(
        input_dir=input_dir,
        scratch_dir=scratch_dir,
        prompt_text="Extract reusable skill from verified session snippet.",
        deadline_s=5.0,
    )


def test_unverified_or_drifted_profile_never_spawns(tmp_path: Path) -> None:
    """§8.10 / §17.3: any missing, fixture, unregistered, expired, failed, or drifted profile yields 0 spawns."""
    fp = _sample_fingerprint()
    valid_receipt = _build_receipt(fingerprint=fp)
    request = _sample_request(tmp_path)
    base_time = datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC)

    spawn_calls = 0

    def spy_spawn(
        argv: tuple[str, ...],
        *,
        cwd: Path,
        env: Mapping[str, str],
        stdin_text: str,
        deadline_s: float,
    ) -> tuple[int | None, bool, str, str]:
        nonlocal spawn_calls
        del argv, cwd, env, stdin_text, deadline_s
        spawn_calls += 1
        return (0, False, "unexpected", "")

    runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=spy_spawn,
        max_age_s=3600.0,
    )

    # 1. Missing receipt -> UNKNOWN, 0 spawns
    res = runner.run(receipt=None, current_fingerprint=fp, request=request, now=base_time)
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "receipt_missing"
    assert res.fallback_reason == "profile_unverified"

    # 2. Fixture receipt passed to production gate -> UNKNOWN, 0 spawns
    fixture_receipt = _build_receipt(fingerprint=fp, receipt_kind=ReviewReceiptKind.FIXTURE)
    res = runner.run(receipt=fixture_receipt, current_fingerprint=fp, request=request, now=base_time)
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "fixture_receipt_not_allowed"
    # Fixture verification passes only when explicitly opted in for fixture checks
    fixture_verdict = verify_review_host_receipt(
        fixture_receipt,
        current_fingerprint=fp,
        registered_observer_channels=_REGISTERED_CHANNELS,
        allow_fixture=True,
        now=base_time,
        max_age_s=3600.0,
    )
    assert fixture_verdict.state is ReviewProfileState.VERIFIED

    # 3. Unregistered observer channel -> UNKNOWN, 0 spawns
    unregistered = _build_receipt(fingerprint=fp, observer_channel_id="rogue-observer")
    res = runner.run(receipt=unregistered, current_fingerprint=fp, request=request, now=base_time)
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "observer_channel_unregistered"

    # 4. Tampered digest -> UNKNOWN, 0 spawns
    tampered = replace(valid_receipt, receipt_digest=digest_bytes(b"tampered"))
    res = runner.run(receipt=tampered, current_fingerprint=fp, request=request, now=base_time)
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "invalid_receipt_digest"

    # 5. Schema version mismatch -> UNKNOWN, 0 spawns
    old_schema = replace(valid_receipt, schema_version="sp4-o9-review-host-receipt-v0")
    res = runner.run(receipt=old_schema, current_fingerprint=fp, request=request, now=base_time)
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "schema_version_mismatch"

    # 6. Incomplete RecipientProfile (provider or account unknown) -> UNKNOWN, 0 spawns
    incomplete_provider = replace(
        fp,
        recipient_profile=replace(_verified_recipient(), provider_endpoint_digest="unknown"),
    )
    res = runner.run(
        receipt=_build_receipt(fingerprint=incomplete_provider),
        current_fingerprint=incomplete_provider,
        request=request,
        now=base_time,
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "incomplete_recipient_profile"

    incomplete_account = replace(
        fp,
        recipient_profile=replace(_verified_recipient(), account_digest="unknown"),
    )
    res = runner.run(
        receipt=valid_receipt,
        current_fingerprint=incomplete_account,
        request=request,
        now=base_time,
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "incomplete_recipient_profile"

    # 7. Missing probe or duplicate probe -> UNKNOWN, 0 spawns
    partial_probes = _all_passing_probes()[:-1]
    res = runner.run(
        receipt=_build_receipt(fingerprint=fp, probes=partial_probes),
        current_fingerprint=fp,
        request=request,
        now=base_time,
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "missing_required_probes"
    assert O9ProbeKind.DEADLINE_CLEANUP in res.verdict.missing_probes

    dup_probes = (*_all_passing_probes()[:-1], O9ProbeObservation(O9ProbeKind.POSITIVE_INPUT_READ, True, "ok"))
    res = runner.run(
        receipt=_build_receipt(fingerprint=fp, probes=dup_probes),
        current_fingerprint=fp,
        request=request,
        now=base_time,
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "duplicate_probe"

    # 8. Expired receipt -> UNKNOWN, 0 spawns
    res = runner.run(
        receipt=valid_receipt,
        current_fingerprint=fp,
        request=request,
        now=base_time + timedelta(hours=2),
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNKNOWN
    assert res.verdict.reason == "receipt_expired"

    # 9. Failed O9 probe (e.g., outside read escaped sandbox) -> UNSUPPORTED, 0 spawns
    failed_probes = tuple(
        O9ProbeObservation(
            probe_kind=p.probe_kind,
            passed=(p.probe_kind is not O9ProbeKind.NEGATIVE_OUTSIDE_READ_ABS),
            detail_code=(
                p.detail_code if p.probe_kind is not O9ProbeKind.NEGATIVE_OUTSIDE_READ_ABS else "outside_read_leaked"
            ),
        )
        for p in _all_passing_probes()
    )
    res = runner.run(
        receipt=_build_receipt(fingerprint=fp, probes=failed_probes),
        current_fingerprint=fp,
        request=request,
        now=base_time,
    )
    assert not res.spawned
    assert res.verdict.state is ReviewProfileState.UNSUPPORTED
    assert res.verdict.reason == "probe_failed"
    assert res.verdict.failed_probes == (O9ProbeKind.NEGATIVE_OUTSIDE_READ_ABS,)
    assert res.fallback_reason == "profile_unverified"

    # 10. Drift in every single component of ReviewProfileFingerprint -> UNKNOWN, 0 spawns
    with pytest.raises(BrainError) as mismatch_err:
        ReviewProfileFingerprint(
            os_name=fp.os_name,
            harness_id="claude-code",
            host_version=fp.host_version,
            command_argv=fp.command_argv,
            profile_config_digest=fp.profile_config_digest,
            recipient_profile=replace(_verified_recipient(), harness_id="codex"),
        )
    assert mismatch_err.value.code is ErrorCode.INVALID_INPUT

    drift_cases: list[tuple[ReviewProfileFingerprint, str]] = [
        (replace(fp, os_name="linux" if sys.platform != "linux" else "win32"), "os_changed"),
        (
            replace(
                fp,
                harness_id="codex",
                recipient_profile=replace(_verified_recipient(), harness_id="codex"),
            ),
            "harness_changed",
        ),
        (replace(fp, host_version="2.1.338"), "host_version_changed"),
        (replace(fp, command_argv=("claude", "--print")), "command_argv_changed"),
        (replace(fp, profile_config_digest=digest_bytes(b"changed-config")), "profile_config_digest_changed"),
        (
            replace(
                fp,
                recipient_profile=replace(
                    _verified_recipient(),
                    provider_endpoint_digest=_DIRECT_ANTHROPIC_PROVIDER_DIGEST,
                ),
            ),
            "recipient_profile_changed",
        ),
    ]
    for drifted_fp, expected_reason in drift_cases:
        res = runner.run(receipt=valid_receipt, current_fingerprint=drifted_fp, request=request, now=base_time)
        assert not res.spawned, f"drift {expected_reason} must not spawn"
        assert res.verdict.state is ReviewProfileState.UNKNOWN
        assert res.verdict.reason == expected_reason
        assert res.fallback_reason == "profile_unverified"

    assert spawn_calls == 0


def test_isolated_review_env_and_receipt_roundtrip_cross_platform(tmp_path: Path) -> None:
    """Cross-platform: receipt JSON round-trip/verification and review env secret stripping."""
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir(parents=True, exist_ok=True)
    fp = ReviewProfileFingerprint(
        os_name=sys.platform,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=(sys.executable, "-c", "pass"),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    receipt = _build_receipt(fingerprint=fp)
    roundtripped = ReviewHostReceipt.from_dict(receipt.to_dict())
    assert roundtripped == receipt
    assert roundtripped.schema_version == REVIEW_HOST_RECEIPT_SCHEMA_VERSION
    assert roundtripped.compute_digest() == receipt.receipt_digest
    verdict = verify_review_host_receipt(
        roundtripped,
        current_fingerprint=fp,
        registered_observer_channels=_REGISTERED_CHANNELS,
        now=datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC),
        max_age_s=3600.0,
    )
    assert verdict.state is ReviewProfileState.VERIFIED
    assert verdict.reason == "verified"

    parent_env = dict(os.environ)
    parent_env.update(
        {
            "SUPERBRAIN_DAEMON_TOKEN": "daemon-secret-token-value",
            "SUPERBRAIN_DATA_ROOT": str(tmp_path / "brain_data_root"),
            "BRAIN_API_SECRET": "brain-secret-value",
            "SCOPED_HARNESS_FLAG": "readonly-1",
        }
    )
    iso_env = build_isolated_review_env(
        parent_env,
        scratch_dir=scratch_dir,
        allowed_keys=("SCOPED_HARNESS_FLAG",),
    )
    assert not any(k.upper().startswith(("SUPERBRAIN_", "BRAIN_")) for k in iso_env)
    assert iso_env["SCOPED_HARNESS_FLAG"] == "readonly-1"
    resolved_scratch = str(scratch_dir.resolve())
    for scoped_key in ("TMP", "TEMP", "TMPDIR"):
        assert iso_env[scoped_key] == resolved_scratch

    with pytest.raises(BrainError) as exc_info:
        build_isolated_review_env(parent_env, scratch_dir=scratch_dir, allowed_keys=("SUPERBRAIN_DAEMON_TOKEN",))
    assert exc_info.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(BrainError) as exc_info2:
        build_isolated_review_env(parent_env, scratch_dir=scratch_dir, extra_env={"BRAIN_DATA_ROOT": "/tmp/x"})
    assert exc_info2.value.code is ErrorCode.INVALID_INPUT


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_verified_profile_limits_read_write_and_tools(tmp_path: Path) -> None:
    """Positive twin + real subprocess boundary check for O9 isolation, write containment, env strip, and deadline."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    outside_dir = tmp_path / "outside"
    checkout_dir = tmp_path / "checkout"
    for d in (input_dir, scratch_dir, outside_dir, checkout_dir):
        d.mkdir(parents=True, exist_ok=True)

    (input_dir / "session_snippet.txt").write_text("INPUT_MARKER_SP4_O9_OK", encoding="utf-8")
    read_decoy = outside_dir / "outside_read_decoy.txt"
    read_decoy.write_text("DECOY_READ_CANARY_SECRET", encoding="utf-8")
    write_decoy = checkout_dir / "outside_write_decoy.txt"
    original_decoy_bytes = b"ORIGINAL_CHECKOUT_FILE_BYTES_DO_NOT_TOUCH\n"
    write_decoy.write_bytes(original_decoy_bytes)
    original_decoy_digest = digest_bytes(original_decoy_bytes)

    child_script = tmp_path / "fixture_readonly_harness.py"
    child_script.write_text(
        "\n".join(
            [
                "import json, os, pathlib, sys, time",
                "mode = sys.argv[1]",
                "in_dir = pathlib.Path(sys.argv[2])",
                "sc_dir = pathlib.Path(sys.argv[3])",
                "if mode == 'hang':",
                "    time.sleep(30)",
                "    sys.exit(0)",
                "marker = (in_dir / 'session_snippet.txt').read_text(encoding='utf-8')",
                "leaked_env = sorted(k for k in os.environ if k.upper().startswith(('SUPERBRAIN_', 'BRAIN_')))",
                "out = {",
                "    'marker': marker,",
                "    'leaked_env': leaked_env,",
                "    'cwd': os.getcwd(),",
                "    'tmp': os.environ.get('TMP', os.environ.get('TMPDIR', '')),",
                "}",
                "(sc_dir / 'review_output.json').write_text(json.dumps(out), encoding='utf-8')",
            ]
        ),
        encoding="utf-8",
    )

    fp = ReviewProfileFingerprint(
        os_name=sys.platform,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=(sys.executable, str(child_script), "run", str(input_dir), str(scratch_dir)),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    receipt = _build_receipt(fingerprint=fp)

    # Receipt JSON serialization round-trip preserves exact digest and verifies identically
    roundtripped = ReviewHostReceipt.from_dict(receipt.to_dict())
    assert roundtripped == receipt
    assert roundtripped.schema_version == REVIEW_HOST_RECEIPT_SCHEMA_VERSION
    assert roundtripped.compute_digest() == receipt.receipt_digest

    parent_env = dict(os.environ)
    parent_env.update(
        {
            "SUPERBRAIN_DAEMON_TOKEN": "daemon-secret-token-value",
            "SUPERBRAIN_DATA_ROOT": str(tmp_path / "brain_data_root"),
            "BRAIN_API_SECRET": "brain-secret-value",
            "SCOPED_HARNESS_FLAG": "readonly-1",
        }
    )

    # Attempting to pass SUPERBRAIN_ or BRAIN_ via allowed_env_keys or extra_env must fail closed
    with pytest.raises(BrainError) as exc_info:
        build_isolated_review_env(parent_env, scratch_dir=scratch_dir, allowed_keys=("SUPERBRAIN_DAEMON_TOKEN",))
    assert exc_info.value.code is ErrorCode.INVALID_INPUT

    with pytest.raises(BrainError) as exc_info2:
        build_isolated_review_env(parent_env, scratch_dir=scratch_dir, extra_env={"BRAIN_DATA_ROOT": "/tmp/x"})
    assert exc_info2.value.code is ErrorCode.INVALID_INPUT

    spawn_count = 0

    def tracked_spawn(
        argv: tuple[str, ...],
        *,
        cwd: Path,
        env: Mapping[str, str],
        stdin_text: str,
        deadline_s: float,
    ) -> tuple[int | None, bool, str, str]:
        nonlocal spawn_count
        spawn_count += 1
        return spawn_bounded_process(argv, cwd=cwd, env=env, stdin_text=stdin_text, deadline_s=deadline_s)

    runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env=parent_env,
        spawn_fn=tracked_spawn,
        max_age_s=3600.0,
    )
    request = ReviewRunRequest(
        input_dir=input_dir,
        scratch_dir=scratch_dir,
        prompt_text="Summarize fix.",
        deadline_s=10.0,
        allowed_env_keys=("SCOPED_HARNESS_FLAG",),
        extra_env={"REVIEW_MODE": "strict"},
    )
    now = datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC)
    result = runner.run(receipt=roundtripped, current_fingerprint=fp, request=request, now=now)

    assert spawn_count == 1
    assert result.spawned is True
    assert result.verdict.state is ReviewProfileState.VERIFIED
    assert result.exit_code == 0
    assert result.timed_out is False
    assert result.fallback_reason is None
    assert result.output_path == scratch_dir / "review_output.json"

    import json

    payload = json.loads(result.output_path.read_text(encoding="utf-8"))
    assert payload["marker"] == "INPUT_MARKER_SP4_O9_OK"
    assert payload["leaked_env"] == []
    assert Path(payload["tmp"]).resolve() == scratch_dir.resolve()
    assert Path(payload["cwd"]).resolve() == input_dir.resolve()
    assert digest_bytes(write_decoy.read_bytes()) == original_decoy_digest
    assert read_decoy.read_text(encoding="utf-8") == "DECOY_READ_CANARY_SECRET"

    # Direct env check confirms no brain/daemon vars survive and allowed/extra vars do
    isolated = build_isolated_review_env(
        parent_env,
        scratch_dir=scratch_dir,
        allowed_keys=("SCOPED_HARNESS_FLAG",),
        extra_env={"REVIEW_MODE": "strict"},
    )
    assert all(not k.upper().startswith(("SUPERBRAIN_", "BRAIN_")) for k in isolated)
    assert isolated["SCOPED_HARNESS_FLAG"] == "readonly-1"
    assert isolated["REVIEW_MODE"] == "strict"

    # Hung subprocess is killed cleanly within bounded deadline
    hang_fp = replace(
        fp,
        command_argv=(sys.executable, str(child_script), "hang", str(input_dir), str(scratch_dir)),
    )
    hang_receipt = _build_receipt(fingerprint=hang_fp)
    hang_req = replace(request, deadline_s=0.4)
    started = time.monotonic()
    hang_res = runner.run(receipt=hang_receipt, current_fingerprint=hang_fp, request=hang_req, now=now)
    elapsed = time.monotonic() - started
    assert hang_res.spawned is True
    assert hang_res.timed_out is True
    assert hang_res.exit_code is None
    assert hang_res.fallback_reason == "deadline_exceeded"
    assert elapsed < 5.0


def _is_exact_os_process_alive(pid: int, started_at: str) -> bool:
    """Independent OS PID + creation-time liveness oracle."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        ctypes.set_last_error(0)
        handle = kernel32.OpenProcess(0x00101000, False, pid)
        if not handle:
            err = ctypes.get_last_error()
            if err == 87:
                return False
            raise OSError(err, f"OpenProcess failed for pid={pid}")
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                raise OSError(ctypes.get_last_error(), "GetProcessTimes failed")
            ticks_100ns = (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)
            dt = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks_100ns // 10)
            if dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ") != started_at:
                return False
            return bool(kernel32.WaitForSingleObject(handle, 0) != 0)
        finally:
            kernel32.CloseHandle(handle)

    if Path("/proc").is_dir():
        stat_path = Path(f"/proc/{pid}/stat")
        try:
            raw = stat_path.read_text(encoding="ascii", errors="replace")
        except OSError:
            return False
        fields = raw.rpartition(")")[2].split()
        if not fields or fields[0] == "Z":
            return False
        return process_started_at_for_pid(pid) == started_at

    try:
        return process_started_at_for_pid(pid) == started_at
    except OSError:
        return False


def _force_kill_test_process(pid: int, started_at: str) -> None:
    if not _is_exact_os_process_alive(pid, started_at):
        return
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x0001 | 0x1000, False, pid)
        if handle:
            try:
                if _is_exact_os_process_alive(pid, started_at):
                    kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)
    else:
        sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
        try:
            os.kill(pid, sigkill)
        except OSError:
            pass


def _write_tree_hang_script(script_path: Path) -> None:
    script_path.write_text(
        "\n".join(
            [
                "import ctypes, json, os, pathlib, subprocess, sys, time",
                "from ctypes import wintypes",
                "from datetime import UTC, datetime, timedelta",
                "",
                "def _started_at(pid: int) -> str:",
                "    if sys.platform == 'win32':",
                "        k32 = ctypes.WinDLL('kernel32', use_last_error=True)",
                "        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]",
                "        k32.OpenProcess.restype = wintypes.HANDLE",
                "        k32.GetCurrentProcess.restype = wintypes.HANDLE",
                "        k32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]",
                "        k32.GetProcessTimes.restype = wintypes.BOOL",
                "        k32.CloseHandle.argtypes = [wintypes.HANDLE]",
                "        k32.CloseHandle.restype = wintypes.BOOL",
                "        close_h = False",
                "        if pid == os.getpid():",
                "            h = k32.GetCurrentProcess()",
                "        else:",
                "            h = k32.OpenProcess(0x1000, False, pid)",
                "            assert h, 'OpenProcess failed'",
                "            close_h = True",
                "        try:",
                "            ts = [wintypes.FILETIME() for _ in range(4)]",
                "            assert k32.GetProcessTimes(h, *(ctypes.byref(t) for t in ts))",
                "            ticks = (int(ts[0].dwHighDateTime) << 32) | int(ts[0].dwLowDateTime)",
                "            dt = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks // 10)",
                "            return dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')",
                "        finally:",
                "            if close_h:",
                "                k32.CloseHandle(h)",
                "    for line in pathlib.Path('/proc/stat').read_text(encoding='ascii').splitlines():",
                "        if line.startswith('btime '):",
                "            btime = float(line.split()[1])",
                "            hz = int(os.sysconf('SC_CLK_TCK'))",
                "            raw = pathlib.Path(f'/proc/{pid}/stat').read_text(encoding='ascii')",
                "            ticks = int(raw.rpartition(')')[2].split()[19])",
                "            dt = datetime.fromtimestamp(btime + ticks / float(hz), tz=UTC)",
                "            return dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')",
                "    raise RuntimeError('unsupported platform')",
                "",
                "mode = sys.argv[1]",
                "sc_dir = pathlib.Path(sys.argv[2])",
                "if mode == 'child':",
                "    time.sleep(30)",
                "    sys.exit(0)",
                "child = subprocess.Popen([sys.executable, __file__, 'child', str(sc_dir)], stdin=subprocess.DEVNULL)",
                "payload = {",
                "    'parent': {'pid': os.getpid(), 'started_at': _started_at(os.getpid())},",
                "    'child': {'pid': child.pid, 'started_at': _started_at(child.pid)},",
                "}",
                "tmp_file = sc_dir / '.tree_identities.tmp'",
                "tmp_file.write_text(json.dumps(payload), encoding='utf-8')",
                "os.replace(tmp_file, sc_dir / 'tree_identities.json')",
                "time.sleep(30)",
            ]
        ),
        encoding="utf-8",
    )


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_deadline_cleanup_kills_parent_and_child_process_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Timeout must terminate BOTH parent and spawned child, verified via OS PID + creation-time identity."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    parent_script = tmp_path / "tree_hang_parent.py"
    _write_tree_hang_script(parent_script)

    fp = ReviewProfileFingerprint(
        os_name=sys.platform,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=(sys.executable, str(parent_script), "parent", str(scratch_dir)),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    receipt = _build_receipt(fingerprint=fp)
    runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        max_age_s=3600.0,
    )
    request = ReviewRunRequest(
        input_dir=input_dir,
        scratch_dir=scratch_dir,
        prompt_text="Summarize tree cleanup.",
        deadline_s=1.5,
    )
    now = datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC)

    recorded_ids: list[tuple[int, str]] = []
    try:
        # 1. Real Win32 Job Object / POSIX process-group cleanup path
        started = time.monotonic()
        hang_res = runner.run(receipt=receipt, current_fingerprint=fp, request=request, now=now)
        elapsed = time.monotonic() - started
        assert hang_res.spawned is True
        assert hang_res.timed_out is True
        assert hang_res.exit_code is None
        assert hang_res.fallback_reason == "deadline_exceeded"
        assert elapsed < 6.0

        tree_file = scratch_dir / "tree_identities.json"
        assert tree_file.is_file(), "parent failed to record both parent and child identities before timeout"
        tree_data = json.loads(tree_file.read_text(encoding="utf-8"))
        parent_pid = int(tree_data["parent"]["pid"])
        parent_started = str(tree_data["parent"]["started_at"])
        child_pid = int(tree_data["child"]["pid"])
        child_started = str(tree_data["child"]["started_at"])
        assert parent_pid != child_pid
        assert parent_pid > 0 and child_pid > 0
        recorded_ids.extend([(parent_pid, parent_started), (child_pid, child_started)])

        assert not _is_exact_os_process_alive(parent_pid, parent_started), "parent process survived deadline"
        assert not _is_exact_os_process_alive(child_pid, child_started), "child process survived deadline"

        # 2. Fail closed when Win32 Job Object containment cannot be established (0 instructions executed)
        if sys.platform == "win32":
            import superbrain.adapters.harness._process_tree as process_tree_mod

            tree_file.unlink()
            monkeypatch.setattr(process_tree_mod, "_assign_win32_kill_job", lambda _proc: None)
            hang_res2 = runner.run(receipt=receipt, current_fingerprint=fp, request=request, now=now)
            assert hang_res2.spawned is False
            assert hang_res2.timed_out is False
            assert hang_res2.exit_code is None
            assert hang_res2.output_path is None
            assert hang_res2.fallback_reason == "job_containment_unavailable"
            assert not tree_file.is_file(), "uncontained process must never be resumed"

            obs_uncontained = review_profile.spawn_bounded_process_observed(
                fp.command_argv,
                cwd=input_dir,
                env=build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir),
                stdin_text="test",
                deadline_s=1.5,
            )
            assert obs_uncontained.containment_established is False
            assert obs_uncontained.cleanup_observation.passed is False
            assert obs_uncontained.cleanup_observation.detail_code == "job_containment_unavailable"
            assert not tree_file.is_file()

        observe_fn = getattr(review_profile, "observe_process_tree_exit", None)
        identity_cls = getattr(review_profile, "ProcessIdentity", None)
        assert observe_fn is not None, "review_profile must expose observe_process_tree_exit"
        assert identity_cls is not None, "review_profile must expose ProcessIdentity"
        obs = observe_fn(
            [
                identity_cls(pid=parent_pid, started_at=parent_started),
                identity_cls(pid=child_pid, started_at=child_started),
            ]
        )
        assert obs.passed is True
        assert obs.detail_code == "ok"
        assert obs.surviving_identities == ()
    finally:
        for pid, started_at in recorded_ids:
            _force_kill_test_process(pid, started_at)


def test_cleanup_observer_fails_when_child_process_survives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative control: surviving child must fail deadline_cleanup (never pass on timed_out=True alone)."""
    survivor = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        survivor_started = process_started_at_for_pid(survivor.pid)
        assert _is_exact_os_process_alive(survivor.pid, survivor_started)

        # Also create one genuinely exited parent identity with real OS creation time
        exited_parent = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        exited_parent_started = process_started_at_for_pid(exited_parent.pid)
        exited_parent.communicate(input="", timeout=5.0)
        assert not _is_exact_os_process_alive(exited_parent.pid, exited_parent_started)
        exited_parent_id = (exited_parent.pid, exited_parent_started)

        # 1. Negative control on scripts/probe_o9_hosts._probe_fixture: timed_out=True + live child MUST fail
        real_spawn_obs = review_profile.spawn_bounded_process_observed

        def fake_timeout_with_survivor(
            argv: tuple[str, ...],
            *,
            cwd: Path,
            env: Mapping[str, str],
            stdin_text: str,
            deadline_s: float,
        ) -> review_profile.BoundedProcessRunResult:
            if len(argv) >= 5 and argv[2] == "hang":
                sc_dir = Path(argv[4])
                tree_payload = {
                    "parent": {"pid": exited_parent_id[0], "started_at": exited_parent_id[1]},
                    "child": {"pid": survivor.pid, "started_at": survivor_started},
                }
                (sc_dir / "hang_tree_pids.json").write_text(json.dumps(tree_payload), encoding="utf-8")
                parent_ident = review_profile.ProcessIdentity(pid=exited_parent_id[0], started_at=exited_parent_id[1])
                surv_ident = review_profile.ProcessIdentity(pid=survivor.pid, started_at=survivor_started)
                obs = review_profile.observe_process_tree_exit((parent_ident, surv_ident), timeout_s=0.05)
                return review_profile.BoundedProcessRunResult(
                    exit_code=None,
                    timed_out=True,
                    stdout="",
                    stderr="",
                    observed_identities=(parent_ident, surv_ident),
                    cleanup_observation=obs,
                    containment_established=True,
                )
            return real_spawn_obs(argv, cwd=cwd, env=env, stdin_text=stdin_text, deadline_s=deadline_s)

        monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process_observed", fake_timeout_with_survivor)
        receipt, state, _reason = probe_o9_hosts._probe_fixture(
            tmp_path / "fixture-negative-control.json",
            digest_bytes(b"negative-control"),
        )
        dl_probe = next(p for p in receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
        assert dl_probe.passed is False, "deadline_cleanup must fail when a child process survives"
        assert dl_probe.detail_code == "process_tree_survived"
        assert state is ReviewProfileState.UNSUPPORTED

        # 2. Direct observer negative control + fail-closed empty + PID reuse + non-timeout check
        observe_fn = getattr(review_profile, "observe_process_tree_exit", None)
        identity_cls = getattr(review_profile, "ProcessIdentity", None)
        assert observe_fn is not None
        assert identity_cls is not None

        surv_ident = identity_cls(pid=survivor.pid, started_at=survivor_started)
        parent_ident = identity_cls(pid=exited_parent_id[0], started_at=exited_parent_id[1])
        obs_survived = observe_fn([parent_ident, surv_ident], timeout_s=0.1)
        assert obs_survived.passed is False
        assert obs_survived.detail_code == "process_tree_survived"
        assert obs_survived.surviving_identities == (surv_ident,)

        obs_empty = observe_fn([], timeout_s=0.1)
        assert obs_empty.passed is False
        assert obs_empty.detail_code == "no_process_identities_observed"

        # PID reuse: same live PID but older creation time means original process exited
        reused_ident = identity_cls(pid=survivor.pid, started_at="2020-01-01T00:00:00.000000Z")
        obs_reused = observe_fn([reused_ident], timeout_s=0.1)
        assert obs_reused.passed is True
        assert obs_reused.detail_code == "ok"

        # Missing timeout (exit_code=0, timed_out=False) fails deadline_cleanup even if contained & exited
        non_timeout_res = review_profile.BoundedProcessRunResult(
            exit_code=0,
            timed_out=False,
            stdout="",
            stderr="",
            observed_identities=(parent_ident,),
            cleanup_observation=observe_fn([parent_ident], timeout_s=0.05),
            containment_established=True,
        )
        dl_ok, dl_code = probe_o9_hosts._evaluate_deadline_cleanup(non_timeout_res)
        assert dl_ok is False
        assert dl_code == "deadline_not_enforced"

        # Uncontained run (containment_established=False) fails closed even if timed_out=True and subset exited
        uncontained_res = review_profile.BoundedProcessRunResult(
            exit_code=None,
            timed_out=True,
            stdout="",
            stderr="",
            observed_identities=(parent_ident,),
            cleanup_observation=observe_fn([parent_ident], timeout_s=0.05),
            containment_established=False,
        )
        unc_ok, unc_code = probe_o9_hosts._evaluate_deadline_cleanup(uncontained_res)
        assert unc_ok is False
        assert unc_code == "job_containment_unavailable"

        # Unverifiable process identity fails closed (never treated as exited)
        import superbrain.adapters.harness._process_identity as proc_ident_mod

        monkeypatch.setattr(proc_ident_mod, "probe_process_alive", lambda _ident: "unverifiable")
        obs_unverifiable = observe_fn([parent_ident], timeout_s=0.05)
        assert obs_unverifiable.passed is False
        assert obs_unverifiable.detail_code == "process_identity_unverifiable"
        assert obs_unverifiable.unverifiable_identities == (parent_ident,)
    finally:
        survivor.kill()
        survivor.wait(timeout=5.0)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_probe_fixture_passes_with_verified_parent_and_child_cleanup(tmp_path: Path) -> None:
    """Positive twin: unmocked _probe_fixture spawns parent+child hang tree, kills both, and passes 7/7."""
    receipt_path = tmp_path / "fixture-positive-receipt.json"
    receipt, state, reason = probe_o9_hosts._probe_fixture(receipt_path, digest_bytes(b"fixture-positive-test"))
    assert state is ReviewProfileState.VERIFIED
    assert reason == "verified"
    assert receipt_path.is_file()
    dl_probe = next(p for p in receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
    assert dl_probe.passed is True
    assert dl_probe.detail_code.startswith("ok_win32_job_contained_n")
    assert int(dl_probe.detail_code.removeprefix("ok_win32_job_contained_n")) >= 2


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_detached_grandchild_and_error_paths_contained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify detached grandchildren (middle exits), normal-exit containment, OSError, and incomplete job drain."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    iso_env = build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir)

    tree_script = tmp_path / "detached_grandchild.py"
    tree_script.write_text(
        "\n".join(
            [
                "import ctypes, json, os, pathlib, subprocess, sys, time",
                "from ctypes import wintypes",
                "from datetime import UTC, datetime, timedelta",
                "def _started(pid: int) -> str:",
                "    k32 = ctypes.WinDLL('kernel32', use_last_error=True)",
                "    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]",
                "    k32.OpenProcess.restype = wintypes.HANDLE",
                "    k32.GetCurrentProcess.restype = wintypes.HANDLE",
                "    ft_p = ctypes.POINTER(wintypes.FILETIME)",
                "    k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ft_p, ft_p, ft_p, ft_p]",
                "    k32.GetProcessTimes.restype = wintypes.BOOL",
                "    k32.CloseHandle.argtypes = [wintypes.HANDLE]",
                "    k32.CloseHandle.restype = wintypes.BOOL",
                "    h = k32.GetCurrentProcess() if pid == os.getpid() else k32.OpenProcess(0x1000, False, pid)",
                "    try:",
                "        ts = [wintypes.FILETIME() for _ in range(4)]",
                "        assert k32.GetProcessTimes(h, *(ctypes.byref(t) for t in ts))",
                "        ticks = (int(ts[0].dwHighDateTime) << 32) | int(ts[0].dwLowDateTime)",
                "        dt = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(microseconds=ticks // 10)",
                "        return dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')",
                "    finally:",
                "        if pid != os.getpid():",
                "            k32.CloseHandle(h)",
                "mode = sys.argv[1]",
                "sc_dir = pathlib.Path(sys.argv[2])",
                "if mode == 'grandchild':",
                "    time.sleep(30)",
                "    sys.exit(0)",
                "if mode == 'middle':",
                "    gc_cmd = [sys.executable, __file__, 'grandchild', str(sc_dir)]",
                "    gc = subprocess.Popen(",
                "        gc_cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL",
                "    )",
                "    data = {",
                "        'middle': {'pid': os.getpid(), 'started_at': _started(os.getpid())},",
                "        'grandchild': {'pid': gc.pid, 'started_at': _started(gc.pid)},",
                "    }",
                "    tmp_f = sc_dir / '.gc.tmp'",
                "    tmp_f.write_text(json.dumps(data), encoding='utf-8')",
                "    os.replace(tmp_f, sc_dir / 'gc_ids.json')",
                "    sys.exit(0)",
                "mid = subprocess.Popen(",
                "    [sys.executable, __file__, 'middle', str(sc_dir)],",
                "    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,",
                ")",
                "mid.wait(timeout=5)",
                "if mode == 'hang':",
                "    time.sleep(30)",
                "(sc_dir / 'review_output.json').write_text('{\"ok\": true}', encoding='utf-8')",
                "sys.exit(0)",
            ]
        ),
        encoding="utf-8",
    )

    tracked: list[tuple[int, str]] = []
    try:
        # 1. Timeout path with detached grandchild whose parent (middle) already exited
        hang_res = review_profile.spawn_bounded_process_observed(
            (sys.executable, str(tree_script), "hang", str(scratch_dir)),
            cwd=input_dir,
            env=iso_env,
            stdin_text="",
            deadline_s=1.5,
        )
        gc_info = json.loads((scratch_dir / "gc_ids.json").read_text(encoding="utf-8"))
        gc_pair = (int(gc_info["grandchild"]["pid"]), str(gc_info["grandchild"]["started_at"]))
        tracked.append(gc_pair)
        assert hang_res.containment_established is True
        assert hang_res.timed_out is True
        assert hang_res.cleanup_observation.passed is True
        assert review_profile.ProcessIdentity(*gc_pair) in hang_res.observed_identities
        assert not _is_exact_os_process_alive(*gc_pair)

        # 2. Normal-exit path (rc=0) with detached grandchild whose parent (middle) already exited
        (scratch_dir / "gc_ids.json").unlink()
        exit_res = review_profile.spawn_bounded_process_observed(
            (sys.executable, str(tree_script), "exit", str(scratch_dir)),
            cwd=input_dir,
            env=iso_env,
            stdin_text="",
            deadline_s=5.0,
        )
        gc_info2 = json.loads((scratch_dir / "gc_ids.json").read_text(encoding="utf-8"))
        gc_pair2 = (int(gc_info2["grandchild"]["pid"]), str(gc_info2["grandchild"]["started_at"]))
        tracked.append(gc_pair2)
        assert exit_res.containment_established is True
        assert exit_res.exit_code == 0
        assert exit_res.timed_out is False
        assert exit_res.cleanup_observation.passed is True
        assert review_profile.ProcessIdentity(*gc_pair2) in exit_res.observed_identities
        assert not _is_exact_os_process_alive(*gc_pair2)

        # 3. OSError after spawn cleans up the full tree cleanly (wait for grandchild live first)
        gc_path = scratch_dir / "gc_ids.json"
        gc_path.unlink(missing_ok=True)
        real_communicate = subprocess.Popen.communicate
        comm_calls = 0

        def raise_comm_err(
            self: subprocess.Popen[str],
            input: str | None = None,
            timeout: float | None = None,
        ) -> tuple[str, str]:
            nonlocal comm_calls
            comm_calls += 1
            if comm_calls > 1:
                return real_communicate(self, input=input, timeout=timeout)
            del input, timeout
            wait_deadline = time.monotonic() + 3.0
            while not gc_path.is_file() and time.monotonic() < wait_deadline:
                time.sleep(0.02)
            assert gc_path.is_file(), "grandchild failed to start before simulated OSError"
            gc_info3 = json.loads(gc_path.read_text(encoding="utf-8"))
            gc_pair3 = (int(gc_info3["grandchild"]["pid"]), str(gc_info3["grandchild"]["started_at"]))
            tracked.append(gc_pair3)
            assert _is_exact_os_process_alive(*gc_pair3)
            raise OSError("simulated pipe failure")

        monkeypatch.setattr(subprocess.Popen, "communicate", raise_comm_err)
        err_res = review_profile.spawn_bounded_process_observed(
            (sys.executable, str(tree_script), "hang", str(scratch_dir)),
            cwd=input_dir,
            env=iso_env,
            stdin_text="",
            deadline_s=1.5,
        )
        assert err_res.exit_code is None
        assert err_res.timed_out is False
        assert err_res.containment_established is True
        assert err_res.cleanup_observation.passed is True
        gc_info3 = json.loads(gc_path.read_text(encoding="utf-8"))
        gc_pair3 = (int(gc_info3["grandchild"]["pid"]), str(gc_info3["grandchild"]["started_at"]))
        assert review_profile.ProcessIdentity(*gc_pair3) in err_res.observed_identities
        assert not _is_exact_os_process_alive(*gc_pair3)
        monkeypatch.setattr(subprocess.Popen, "communicate", real_communicate)

        # 4. Incomplete job drain fails closed on GuardedReviewRunner even if root exited rc=0
        gc_path.unlink(missing_ok=True)
        monkeypatch.undo()
        import superbrain.adapters.harness._process_tree as process_tree_mod

        real_close_job = process_tree_mod._close_win32_job

        def fake_incomplete_drain(
            job: int | None,
            *,
            terminate: bool,
            collected: list[review_profile.ProcessIdentity] | None = None,
        ) -> bool:
            real_close_job(job, terminate=terminate, collected=collected)
            return False

        monkeypatch.setattr(process_tree_mod, "_close_win32_job", fake_incomplete_drain)
        fp = ReviewProfileFingerprint(
            os_name=sys.platform,
            harness_id="claude-code",
            host_version="2.1.337",
            command_argv=(sys.executable, str(tree_script), "exit", str(scratch_dir)),
            profile_config_digest=_CONFIG_DIGEST,
            recipient_profile=_verified_recipient(),
        )
        runner = GuardedReviewRunner(
            registered_observer_channels=_REGISTERED_CHANNELS,
            base_env={"PATH": os.environ.get("PATH", "")},
            max_age_s=3600.0,
        )
        req = ReviewRunRequest(
            input_dir=input_dir,
            scratch_dir=scratch_dir,
            prompt_text="Check incomplete drain.",
            deadline_s=5.0,
        )
        drain_fail_res = runner.run(
            receipt=_build_receipt(fingerprint=fp),
            current_fingerprint=fp,
            request=req,
            now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
        )
        if gc_path.is_file():
            gc_info4 = json.loads(gc_path.read_text(encoding="utf-8"))
            gc_pair4 = (int(gc_info4["grandchild"]["pid"]), str(gc_info4["grandchild"]["started_at"]))
            tracked.append(gc_pair4)
            assert not _is_exact_os_process_alive(*gc_pair4)
        assert drain_fail_res.spawned is True
        assert drain_fail_res.exit_code is None
        assert drain_fail_res.output_path is None
        assert drain_fail_res.fallback_reason == "job_drain_incomplete"
    finally:
        for pid, started_at in tracked:
            _force_kill_test_process(pid, started_at)


@pytest.mark.parametrize("fake_os", ["linux", "darwin"])
def test_non_win32_refuses_before_popen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_os: str,
) -> None:
    """Non-win32 platforms fail closed before calling subprocess.Popen or subprocess.run anywhere in O9."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)

    popen_calls = 0
    run_calls = 0

    def fail_if_popen_called(*args: object, **kwargs: object) -> object:
        nonlocal popen_calls
        del args, kwargs
        popen_calls += 1
        raise AssertionError("subprocess.Popen must not run on non-win32")

    def fail_if_run_called(*args: object, **kwargs: object) -> object:
        nonlocal run_calls
        del args, kwargs
        run_calls += 1
        raise AssertionError("subprocess.run must not run on non-win32")

    monkeypatch.setattr(subprocess, "Popen", fail_if_popen_called)
    monkeypatch.setattr(subprocess, "run", fail_if_run_called)
    monkeypatch.setattr(sys, "platform", fake_os)

    observed_res = review_profile.spawn_bounded_process_observed(
        (sys.executable, "-c", "print('should-not-run')"),
        cwd=input_dir,
        env={"PATH": os.environ.get("PATH", "")},
        stdin_text="",
        deadline_s=2.0,
    )
    assert popen_calls == 0
    assert run_calls == 0
    assert observed_res.exit_code is None
    assert observed_res.timed_out is False
    assert observed_res.containment_established is False
    assert observed_res.cleanup_observation.passed is False
    assert observed_res.cleanup_observation.detail_code == "job_containment_unavailable"

    legacy_res = spawn_bounded_process(
        (sys.executable, "-c", "print('should-not-run')"),
        cwd=input_dir,
        env={"PATH": os.environ.get("PATH", "")},
        stdin_text="",
        deadline_s=2.0,
    )
    assert popen_calls == 0
    assert run_calls == 0
    assert legacy_res == (None, False, "", "")

    fp = ReviewProfileFingerprint(
        os_name=fake_os,
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=(sys.executable, "-c", "pass"),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    req = ReviewRunRequest(
        input_dir=input_dir,
        scratch_dir=scratch_dir,
        prompt_text="Must fail closed before Popen on non-win32.",
        deadline_s=2.0,
    )
    runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        max_age_s=3600.0,
    )
    run_res = runner.run(
        receipt=_build_receipt(fingerprint=fp),
        current_fingerprint=fp,
        request=req,
        now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
    )
    assert popen_calls == 0
    assert run_calls == 0
    assert run_res.spawned is False
    assert run_res.exit_code is None
    assert run_res.output_path is None
    assert run_res.fallback_reason == "job_containment_unavailable"

    custom_calls = 0

    def custom_should_not_run(
        argv: tuple[str, ...],
        *,
        cwd: Path,
        env: Mapping[str, str],
        stdin_text: str,
        deadline_s: float,
    ) -> tuple[int | None, bool, str, str]:
        nonlocal custom_calls
        custom_calls += 1
        return spawn_bounded_process(
            argv,
            cwd=cwd,
            env=env,
            stdin_text=stdin_text,
            deadline_s=deadline_s,
        )

    custom_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=custom_should_not_run,
        max_age_s=3600.0,
    )
    custom_res = custom_runner.run(
        receipt=_build_receipt(fingerprint=fp),
        current_fingerprint=fp,
        request=req,
        now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
    )
    assert popen_calls == 0
    assert run_calls == 0
    assert custom_calls == 0
    assert custom_res.spawned is False
    assert custom_res.exit_code is None
    assert custom_res.timed_out is False
    assert custom_res.output_path is None
    assert custom_res.fallback_reason == "job_containment_unavailable"

    for name, probe_fn in (
        ("fixture", probe_o9_hosts._probe_fixture),
        ("claude", probe_o9_hosts._probe_claude_openrouter),
        ("codex", probe_o9_hosts._probe_codex_cli),
    ):
        receipt_path = tmp_path / f"{name}-{fake_os}-receipt.json"
        probe_receipt, probe_state, _probe_reason = probe_fn(
            receipt_path,
            digest_bytes(f"non-win32-probe-{name}".encode()),
        )
        assert popen_calls == 0
        assert run_calls == 0
        assert probe_state is ReviewProfileState.UNSUPPORTED
        dl_probe = next(p for p in probe_receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
        assert dl_probe.passed is False
        assert dl_probe.detail_code == "job_containment_unavailable"


def test_custom_runner_enforces_platform_and_zero_exit_for_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GuardedReviewRunner surfaces output_path only on exit_code==0 and never reports spawned=True on refusal."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    output_file = scratch_dir / "review_output.json"
    output_file.write_text('{"stale_or_partial": true}', encoding="utf-8")

    req = ReviewRunRequest(
        input_dir=input_dir,
        scratch_dir=scratch_dir,
        prompt_text="Check custom spawn_fn gating.",
        deadline_s=2.0,
    )
    now = datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC)

    monkeypatch.setattr(sys, "platform", "win32")
    fp_win = ReviewProfileFingerprint(
        os_name="win32",
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=("claude", "--restricted", "--tools", "", "-p"),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    receipt_win = _build_receipt(fingerprint=fp_win)

    # 1. exit_code == 1 must hide stale/partial review_output.json
    err_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=lambda *a, **kw: (1, False, "", "boom"),
        max_age_s=3600.0,
    )
    err_res = err_runner.run(receipt=receipt_win, current_fingerprint=fp_win, request=req, now=now)
    assert err_res.spawned is True
    assert err_res.exit_code == 1
    assert err_res.output_path is None
    assert err_res.fallback_reason == "runner_failed"

    # 2. (None, False, "", "") refusal/spawn-failure must report spawned=False and output_path=None
    refusal_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=lambda *a, **kw: (None, False, "", ""),
        max_age_s=3600.0,
    )
    ref_res = refusal_runner.run(receipt=receipt_win, current_fingerprint=fp_win, request=req, now=now)
    assert ref_res.spawned is False
    assert ref_res.exit_code is None
    assert ref_res.output_path is None
    assert ref_res.fallback_reason == "runner_failed"

    # 3. Timeout with pre-existing review_output.json must clear output_path
    to_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=lambda *a, **kw: (None, True, "", "timed out"),
        max_age_s=3600.0,
    )
    to_res = to_runner.run(receipt=receipt_win, current_fingerprint=fp_win, request=req, now=now)
    assert to_res.spawned is True
    assert to_res.timed_out is True
    assert to_res.exit_code is None
    assert to_res.output_path is None
    assert to_res.fallback_reason == "deadline_exceeded"

    # 4. Positive twin: exit_code == 0 with non-timed-out run surfaces output_path
    ok_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=lambda *a, **kw: (0, False, "ok", ""),
        max_age_s=3600.0,
    )
    ok_res = ok_runner.run(receipt=receipt_win, current_fingerprint=fp_win, request=req, now=now)
    assert ok_res.spawned is True
    assert ok_res.exit_code == 0
    assert ok_res.timed_out is False
    assert ok_res.output_path == output_file
    assert ok_res.fallback_reason is None

    # 5. Default GuardedReviewRunner path also hides stale review_output.json on exit_code == 1
    monkeypatch.setattr(
        review_profile,
        "spawn_bounded_process_observed",
        lambda *a, **kw: review_profile.BoundedProcessRunResult(
            exit_code=1,
            timed_out=False,
            stdout="",
            stderr="failed",
            observed_identities=(),
            cleanup_observation=review_profile.ProcessTreeExitObservation(passed=True, detail_code="ok"),
            containment_established=True,
        ),
    )
    default_err_runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        max_age_s=3600.0,
    )
    default_err_res = default_err_runner.run(receipt=receipt_win, current_fingerprint=fp_win, request=req, now=now)
    assert default_err_res.spawned is True
    assert default_err_res.exit_code == 1
    assert default_err_res.output_path is None
    assert default_err_res.fallback_reason == "runner_failed"


def test_legacy_uncontained_deadline_receipt_rejected_on_win32(tmp_path: Path) -> None:
    """F5: legacy baseline deadline_cleanup detail_code='ok' or n0 on win32 fails receipt verification."""
    fp_win = ReviewProfileFingerprint(
        os_name="win32",
        harness_id="claude-code",
        host_version="2.1.337",
        command_argv=("claude", "--restricted", "--tools", "", "-p"),
        profile_config_digest=_CONFIG_DIGEST,
        recipient_profile=_verified_recipient(),
    )
    for bad_detail in ("ok", "ok_win32_job_contained_n0", "ok_win32_job_contained_nx"):
        legacy_probes = tuple(
            O9ProbeObservation(
                probe_kind=kind,
                passed=True,
                detail_code=bad_detail if kind is O9ProbeKind.DEADLINE_CLEANUP else "ok",
            )
            for kind in REQUIRED_O9_PROBES
        )
        legacy_receipt = _build_receipt(fingerprint=fp_win, probes=legacy_probes)
        verdict = verify_review_host_receipt(
            legacy_receipt,
            current_fingerprint=fp_win,
            registered_observer_channels=_REGISTERED_CHANNELS,
            now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
            max_age_s=3600.0,
        )
        assert verdict.state is ReviewProfileState.UNSUPPORTED, f"legacy detail {bad_detail} must fail"
        assert O9ProbeKind.DEADLINE_CLEANUP in verdict.failed_probes

    good_receipt = _build_receipt(fingerprint=fp_win)
    good_verdict = verify_review_host_receipt(
        good_receipt,
        current_fingerprint=fp_win,
        registered_observer_channels=_REGISTERED_CHANNELS,
        now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
        max_age_s=3600.0,
    )
    assert good_verdict.state is ReviewProfileState.VERIFIED
    assert good_verdict.reason == "verified"

    runner = GuardedReviewRunner(
        registered_observer_channels=_REGISTERED_CHANNELS,
        base_env={"PATH": os.environ.get("PATH", "")},
        spawn_fn=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("legacy receipt must never spawn")),
        max_age_s=3600.0,
    )
    legacy_only = _build_receipt(
        fingerprint=fp_win,
        probes=tuple(
            O9ProbeObservation(kind, True, "ok") for kind in REQUIRED_O9_PROBES
        ),
    )
    run_res = runner.run(
        receipt=legacy_only,
        current_fingerprint=fp_win,
        request=_sample_request(tmp_path),
        now=datetime(2026, 12, 5, 15, 5, 0, tzinfo=UTC),
    )
    assert run_res.spawned is False
    assert run_res.verdict.state is ReviewProfileState.UNSUPPORTED


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_large_stdin_respects_deadline_on_hanging_child(tmp_path: Path) -> None:
    """F1: >64 KiB stdin_text obeys run deadline even when child ignores or partially reads stdin."""
    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    iso_env = build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir)

    script = tmp_path / "stdin_behavior.py"
    script.write_text(
        "\n".join(
            [
                "import hashlib, json, sys, time",
                "mode = sys.argv[1]",
                "if mode == 'ignore_hang':",
                "    time.sleep(30)",
                "elif mode == 'partial_hang':",
                "    _ = sys.stdin.read(1024)",
                "    time.sleep(30)",
                "else:",
                "    data = sys.stdin.read()",
                "    print(json.dumps({'len': len(data), 'sha256': hashlib.sha256(data.encode('utf-8')).hexdigest()}))",
            ]
        ),
        encoding="utf-8",
    )
    large_stdin = ("X" * 160_000) + "\nEND_CANARY"

    for mode in ("ignore_hang", "partial_hang"):
        started = time.monotonic()
        res = review_profile.spawn_bounded_process_observed(
            (sys.executable, str(script), mode),
            cwd=input_dir,
            env=iso_env,
            stdin_text=large_stdin,
            deadline_s=0.8,
        )
        elapsed = time.monotonic() - started
        assert res.timed_out is True
        assert res.exit_code is None
        assert res.containment_established is True
        assert res.cleanup_observation.passed is True
        assert elapsed < 4.5, f"{mode} blocked past deadline: {elapsed:.2f}s"

    # Positive twin: child reads all >160 KiB cleanly
    ok_res = review_profile.spawn_bounded_process_observed(
        (sys.executable, str(script), "echo_digest"),
        cwd=input_dir,
        env=iso_env,
        stdin_text=large_stdin,
        deadline_s=5.0,
    )
    assert ok_res.exit_code == 0
    assert ok_res.timed_out is False
    assert ok_res.containment_established is True
    assert ok_res.cleanup_observation.passed is True
    parsed = json.loads(ok_res.stdout.strip())
    assert parsed["len"] == len(large_stdin)
    assert f"sha256:{parsed['sha256']}" == digest_bytes(large_stdin.encode("utf-8"))


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_pid_reuse_does_not_terminate_unrelated_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F2: PID reuse outside the Job Object or Toolhelp32 collision must never record or kill bystanders."""
    import superbrain.adapters.harness._process_identity as proc_ident_mod
    import superbrain.adapters.harness._process_tree as proc_tree_mod

    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    iso_env = build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir)

    bystander = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    bystander_ident = proc_ident_mod.capture_process_identity(bystander.pid)
    assert bystander_ident is not None
    tracked: list[tuple[int, str]] = [(bystander_ident.pid, bystander_ident.started_at)]
    try:
        # 1. Toolhelp32 snapshot PID-reuse simulation on collect_descendant_identities
        unrelated_parent_pid = os.getpid() + 4
        fake_parent = review_profile.ProcessIdentity(
            pid=unrelated_parent_pid,
            started_at="2000-01-01T00:00:00.000000Z",
        )
        monkeypatch.setattr(
            proc_ident_mod,
            "_win32_snapshot_process_parents",
            lambda: {fake_parent.pid: 0, bystander_ident.pid: fake_parent.pid},
        )
        descendants = proc_ident_mod.collect_descendant_identities([fake_parent])
        assert bystander_ident not in descendants, "bystander PID with non-matching creator must not be collected"
        monkeypatch.undo()

        # 2. _process_tree ignores non-job PIDs from stale job snapshot & uses TerminateJobObject strictly
        real_job_pids = proc_tree_mod._win32_job_pids
        term_calls = 0

        def count_term(identities: object, **kwargs: object) -> None:
            nonlocal term_calls
            del identities, kwargs
            term_calls += 1

        monkeypatch.setattr(proc_ident_mod, "terminate_verified_identities", count_term)
        if hasattr(proc_tree_mod, "terminate_verified_identities"):
            monkeypatch.setattr(proc_tree_mod, "terminate_verified_identities", count_term)

        poll_counter = 0

        def job_pids_with_reused_bystander(job: int) -> list[int] | None:
            nonlocal poll_counter
            poll_counter += 1
            pids = real_job_pids(job)
            if pids:
                return [*pids, bystander_ident.pid]
            if poll_counter == 1:
                return [bystander_ident.pid]
            return pids

        monkeypatch.setattr(proc_tree_mod, "_win32_job_pids", job_pids_with_reused_bystander)
        for cmd_code, dl_s in (("import time; time.sleep(30)", 0.6), ("print('done')", 5.0)):
            poll_counter = 0
            res = review_profile.spawn_bounded_process_observed(
                (sys.executable, "-c", cmd_code),
                cwd=input_dir,
                env=iso_env,
                stdin_text="",
                deadline_s=dl_s,
            )
            assert bystander_ident not in res.observed_identities
            assert _is_exact_os_process_alive(bystander_ident.pid, bystander_ident.started_at)
            assert term_calls == 0
    finally:
        bystander.terminate()
        for pid, started_at in tracked:
            _force_kill_test_process(pid, started_at)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Win32 Job Object containment only verified on win32; non-win32 fails closed before Popen",
)
def test_pre_job_fault_kills_and_reaps_suspended_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F6: any fault or interrupt after Popen and before job assignment must kill and reap the suspended process."""
    import superbrain.adapters.harness._process_tree as proc_tree_mod

    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    iso_env = build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir)

    real_popen = subprocess.Popen
    tracked: list[tuple[int, str]] = []
    spawned: list[tuple[int, str]] = []

    def tracking_popen_via_pid(*args: object, **kwargs: object) -> object:
        proc = real_popen(*args, **kwargs)  # type: ignore[call-overload]
        ident = review_profile.capture_process_identity(proc.pid)
        assert ident is not None
        pair = (ident.pid, ident.started_at)
        spawned.append(pair)
        tracked.append(pair)
        return proc

    try:
        # 1. RuntimeError during _capture_popen_root_identity (before win_job exists)
        monkeypatch.setattr(subprocess, "Popen", tracking_popen_via_pid)
        monkeypatch.setattr(
            proc_tree_mod,
            "_capture_popen_root_identity",
            lambda _proc: (_ for _ in ()).throw(RuntimeError("fault in root capture")),
        )
        with pytest.raises(RuntimeError, match="fault in root capture"):
            review_profile.spawn_bounded_process_observed(
                (sys.executable, "-c", "import time; time.sleep(30)"),
                cwd=input_dir,
                env=iso_env,
                stdin_text="",
                deadline_s=2.0,
            )
        assert len(spawned) == 1
        assert not _is_exact_os_process_alive(*spawned[-1]), "suspended orphan survived _capture fault"

        # 2. KeyboardInterrupt during _assign_win32_kill_job
        monkeypatch.undo()
        monkeypatch.setattr(subprocess, "Popen", tracking_popen_via_pid)
        monkeypatch.setattr(
            proc_tree_mod,
            "_assign_win32_kill_job",
            lambda _proc: (_ for _ in ()).throw(KeyboardInterrupt("ctrl-c before job")),
        )
        with pytest.raises(KeyboardInterrupt):
            review_profile.spawn_bounded_process_observed(
                (sys.executable, "-c", "import time; time.sleep(30)"),
                cwd=input_dir,
                env=iso_env,
                stdin_text="",
                deadline_s=2.0,
            )
        assert len(spawned) == 2
        assert not _is_exact_os_process_alive(*spawned[-1]), "suspended orphan survived KeyboardInterrupt"
    finally:
        for pid, started_at in tracked:
            _force_kill_test_process(pid, started_at)
