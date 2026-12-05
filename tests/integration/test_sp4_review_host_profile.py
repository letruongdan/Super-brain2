"""SP4-0 oracle: O9 read-only review host profile verification, isolation, and 0-spawn guards.

Requirement sources:
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§8.10, §17.3, §19, §20 case 88)
- docs/superpowers/plans/2026-12-05-sp4-review-promotion.md (SP4-0)
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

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
        O9ProbeObservation(probe_kind=kind, passed=True, detail_code="ok")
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
            detail_code="ok" if p.probe_kind is not O9ProbeKind.NEGATIVE_OUTSIDE_READ_ABS else "outside_read_leaked",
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
