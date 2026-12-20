"""G2 oracle: O9 deadline-cleanup probes never fail a target that was not yet running at the deadline.

A deadline run that fires before the target is resumed (or, for the fixture, before its process tree records its
identities) does not exercise cleanup. The fixture retries with a longer deadline (1, 5, 20 s); real hosts retry at
the same 0.25 s deadline, at most three times, so a model call can never start inside the probe. A cleanup failure,
missing containment, early exit or unenforced deadline stays conclusive and is never retried.

Requirement source: docs/reviews/2026-12-20-sp4-g2-deadline-readiness-fix-note.md.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

import tests.support.pyc_ready  # noqa: F401  # precompile before the probe's import snapshot

# isort: split
import superbrain.adapters.harness.review_profile as review_profile
from scripts import probe_o9_hosts
from superbrain.core.canonical import digest_bytes
from superbrain.ports.skill_review import O9ProbeKind, ReviewProfileState

_BUILD_DIGEST = digest_bytes(b"sp4-o9-build-v1")
_OPENROUTER_PROVIDER_DIGEST = digest_bytes(b"https://openrouter.ai/api")
_MODEL_DIGEST = digest_bytes(b"z-ai/glm-5.3-flash")


def _real_fake_exe(base: Path, name: str) -> Path:
    d = base / "_fake_bins"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.exe"
    if not p.exists():
        p.write_bytes(f"FAKE_{name}".encode())
    return p


def _dl_result(
    *,
    resumed: bool = True,
    fully: bool | None = None,
    cleanup_passed: bool = True,
    timed_out: bool = True,
    contained: bool = True,
    identities: tuple[review_profile.ProcessIdentity, ...] = (
        review_profile.ProcessIdentity(1234, "2026-12-20T00:00:00.000000Z"),
    ),
) -> review_profile.BoundedProcessRunResult:
    return review_profile.BoundedProcessRunResult(
        exit_code=None if timed_out else 0,
        timed_out=timed_out,
        stdout="",
        stderr="",
        observed_identities=identities,
        cleanup_observation=review_profile.ProcessTreeExitObservation(
            passed=cleanup_passed,
            detail_code="ok" if cleanup_passed else "process_tree_survived",
            observed_identities=identities,
        ),
        containment_established=contained,
        process_resumed=resumed,
        process_fully_resumed=resumed if fully is None else fully,
    )


def _pre_spawn_result(detail: str) -> review_profile.BoundedProcessRunResult:
    return review_profile.BoundedProcessRunResult(
        exit_code=None,
        timed_out=False,
        stdout="",
        stderr="",
        observed_identities=(),
        cleanup_observation=review_profile.ProcessTreeExitObservation(passed=False, detail_code=detail),
        containment_established=False,
    )


def test_deadline_target_not_ready_is_only_a_clean_deadline_before_the_target_could_act() -> None:
    """G2 oracle: retry only what provably did not run; a real host that may have run at all is conclusive."""
    not_ready = probe_o9_hosts._deadline_target_not_ready
    partial = _dl_result(resumed=True, fully=False)
    # Retry-safe for every caller: nothing started, or no thread resumed.
    assert not_ready(_pre_spawn_result("deadline_before_spawn")) is True
    assert not_ready(_dl_result(resumed=False)) is True
    # A partly resumed target may already have acted: conclusive for a real host, not ready for the fixture.
    assert not_ready(partial) is False
    assert not_ready(partial, allow_partial_resume=True) is True
    # Unrecorded fixture identities after a full resume: not ready only on the fixture path.
    assert not_ready(_dl_result(), identities_ready=False) is False
    assert not_ready(_dl_result(), identities_ready=False, allow_partial_resume=True) is True
    assert not_ready(_dl_result(), allow_partial_resume=True) is False
    for conclusive in (
        _dl_result(resumed=False, cleanup_passed=False),
        _dl_result(resumed=False, contained=False),
        _dl_result(resumed=False, timed_out=False),
        _pre_spawn_result("spawn_failed"),
    ):
        for allow in (False, True):
            assert not_ready(conclusive, identities_ready=False, allow_partial_resume=allow) is False, conclusive


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object containment only verified on win32")
def test_a_deadline_spent_before_popen_is_reported_as_deadline_before_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: when stdin preparation outlasts the deadline, nothing starts and the result says so, not spawn_failed."""
    import subprocess
    import time

    import superbrain.adapters.harness._process_tree as proc_tree_mod

    input_dir = tmp_path / "input"
    scratch_dir = tmp_path / "scratch"
    input_dir.mkdir()
    scratch_dir.mkdir()
    iso_env = review_profile.build_isolated_review_env({"PATH": os.environ.get("PATH", "")}, scratch_dir=scratch_dir)
    real_prepare = proc_tree_mod._prepare_stdin_source

    def slow_prepare(*a: Any, **kw: Any) -> Any:
        result = real_prepare(*a, **kw)
        time.sleep(0.3)  # a loaded host: the 0.1 s deadline is spent before Popen
        return result

    def no_popen(*a: Any, **kw: Any) -> Any:
        raise AssertionError("nothing may start once the deadline is spent")

    monkeypatch.setattr(proc_tree_mod, "_prepare_stdin_source", slow_prepare)
    monkeypatch.setattr(subprocess, "Popen", no_popen)
    res = review_profile.spawn_bounded_process_observed(
        (sys.executable, "-c", "pass"), cwd=input_dir, env=iso_env, stdin_text="x", deadline_s=0.1
    )
    assert res.cleanup_observation.detail_code == "deadline_before_spawn"
    assert (res.exit_code, res.timed_out, res.observed_identities) == (None, False, ())
    assert probe_o9_hosts._deadline_target_not_ready(res) is True


def _exited_identity() -> review_profile.ProcessIdentity:
    """Identity of a real process that has already exited: stale evidence no current attempt may accept."""
    import subprocess

    from tests.support.inc2_native_owner import process_started_at_for_pid

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    try:
        ident = review_profile.ProcessIdentity(pid=proc.pid, started_at=process_started_at_for_pid(proc.pid))
    finally:
        proc.wait(timeout=10)
    return ident


def _write_ids(scratch: Path, name: str, ident: review_profile.ProcessIdentity) -> None:
    child = {"pid": ident.pid + 1, "started_at": ident.started_at}
    payload = {"parent": {"pid": ident.pid, "started_at": ident.started_at}, "child": child}
    (scratch / name).write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object containment only verified on win32")
def test_probe_fixture_recovers_from_not_ready_attempts_with_a_real_final_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2 RED: deterministic not-ready first attempts are retried; the conclusive attempt is a real, verified tree.

    The not-ready forms are a target never resumed, a resumed target whose tree identities are unrecorded, and a
    partly resumed target that already published identities (stale for the next attempt, which must not read them).
    """
    real_spawn_obs = review_profile.spawn_bounded_process_observed
    stale = _exited_identity()
    # Short rungs for the faked attempts keep the test fast; spare rungs absorb a loaded host on the real attempt.
    monkeypatch.setattr(probe_o9_hosts, "_FIXTURE_DEADLINE_LADDER_S", (0.5, 0.75, 5.0, 20.0))
    for label, fakes in (
        ("never_resumed", [_dl_result(resumed=False)]),
        ("ids_unrecorded_then_partial_with_stale_ids", [_dl_result(), _dl_result(resumed=True, fully=False)]),
    ):
        requested: list[float] = []
        queue = list(fakes)

        def hang_spawn(
            argv: tuple[str, ...],
            _q: list[review_profile.BoundedProcessRunResult] = queue,
            _r: list[float] = requested,
            **kw: Any,
        ) -> review_profile.BoundedProcessRunResult:
            if len(argv) >= 3 and argv[2] == "hang":
                _r.append(kw["deadline_s"])
                if _q:
                    fake = _q.pop(0)
                    if not fake.process_fully_resumed and fake.process_resumed:
                        ids_name = argv[5] if len(argv) > 5 else "hang_tree_pids.json"
                        _write_ids(Path(argv[4]), ids_name, stale)  # published, then the deadline fired
                    return fake
            return real_spawn_obs(argv, **kw)

        monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process_observed", hang_spawn)
        receipt, state, reason = probe_o9_hosts._probe_fixture(tmp_path / f"{label}.json", _BUILD_DIGEST)
        dl_probe = next(p for p in receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
        assert (state, reason, dl_probe.passed) == (ReviewProfileState.VERIFIED, "verified", True), (
            label,
            dl_probe.detail_code,
        )
        ladder = list(probe_o9_hosts._FIXTURE_DEADLINE_LADDER_S)
        # the fakes fix the prefix; a loaded host may legitimately need the next rung for the real attempt
        assert len(requested) > len(fakes) and requested == ladder[: len(requested)], (label, requested)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 _probe_fixture scratch pinning requires win32")
def test_probe_fixture_deadline_retries_are_bounded_and_never_mask_a_conclusive_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: unrecorded identities exhaust the ladder; cleanup failure, unreadable or stale identities never retry."""
    real_spawn_obs = review_profile.spawn_bounded_process_observed
    stale = _exited_identity()
    cases: tuple[tuple[str, review_profile.BoundedProcessRunResult, str | None, list[float], str | None], ...] = (
        ("never_ready", _dl_result(), None, [1.0, 5.0, 20.0], "missing_fixture_tree_identities"),
        ("cleanup_failed", _dl_result(cleanup_passed=False), None, [1.0], "missing_fixture_tree_identities"),
        ("not_resumed_cleanup_failed", _dl_result(resumed=False, cleanup_passed=False), None, [1.0], None),
        ("unreadable_ids", _dl_result(resumed=True, fully=False), "garbage", [1.0], "missing_fixture_tree_identities"),
        ("stale_ids", _dl_result(), "stale", [1.0], "fixture_tree_identity_mismatch"),
    )
    for label, result, ids_kind, expected_deadlines, expected_detail in cases:
        requested: list[float] = []

        def fake_hang(
            argv: tuple[str, ...],
            _result: review_profile.BoundedProcessRunResult = result,
            _requested: list[float] = requested,
            _ids_kind: str | None = ids_kind,
            **kw: Any,
        ) -> review_profile.BoundedProcessRunResult:
            if len(argv) >= 3 and argv[2] == "hang":
                _requested.append(kw["deadline_s"])
                ids_name = argv[5] if len(argv) > 5 else "hang_tree_pids.json"
                if _ids_kind == "garbage":
                    (Path(argv[4]) / ids_name).write_text("{not json", encoding="utf-8")
                elif _ids_kind == "stale":
                    _write_ids(Path(argv[4]), ids_name, stale)
                return _result  # nothing real is spawned
            return real_spawn_obs(argv, **kw)

        monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process_observed", fake_hang)
        receipt, state, _ = probe_o9_hosts._probe_fixture(tmp_path / f"{label}.json", _BUILD_DIGEST)
        dl_probe = next(p for p in receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
        assert state is ReviewProfileState.UNSUPPORTED and dl_probe.passed is False, label
        assert requested == expected_deadlines, (label, requested)
        if expected_detail is not None:
            assert dl_probe.detail_code == expected_detail, (label, dl_probe.detail_code)


def test_host_deadline_probes_retry_a_not_resumed_target_at_the_same_short_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: host probes retry only a never-resumed target, at 0.25 s, at most 3 times; a partly resumed one is final."""
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(probe_o9_hosts, "find_host_executable", lambda name: _real_fake_exe(tmp_path, name))
    monkeypatch.setattr(
        probe_o9_hosts,
        "probe_installed_host_version",
        lambda hid: "2.1.337" if hid == "claude-code" else "0.172.0",
        raising=False,
    )
    monkeypatch.setattr(
        probe_o9_hosts,
        "_load_openrouter_claude_profile",
        lambda: (
            {
                "env": {
                    "ANTHROPIC_AUTH_TOKEN": "tok-1",
                    "ANTHROPIC_BASE_URL": "https://openrouter.ai/api",
                    "ANTHROPIC_MODEL": "m",
                }
            },
            digest_bytes(b"cfg"),
            _OPENROUTER_PROVIDER_DIGEST,
            _MODEL_DIGEST,
        ),
    )
    monkeypatch.setattr(
        probe_o9_hosts, "_codex_account_digest_and_auth", lambda: (digest_bytes(b"acct"), None, "gpt-test")
    )
    monkeypatch.setattr(
        probe_o9_hosts,
        "observe_process_tree_exit",
        lambda ids, timeout_s=0.5: review_profile.ProcessTreeExitObservation(
            passed=True, detail_code="ok", observed_identities=tuple(ids)
        ),
    )

    def fake_spawn(argv: tuple[str, ...], **kw: object) -> tuple[int | None, bool, str, str]:
        del kw
        if "--version" in argv:
            return (0, False, "2.1.337 (Claude Code)" if "claude" in argv[0] else "codex-cli 0.172.0", "")
        return (0, False, "", "")

    monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process", fake_spawn)
    probes = (("claude", probe_o9_hosts._probe_claude_openrouter), ("codex", probe_o9_hosts._probe_codex_cli))
    for label, probe in probes:
        for case, results, expected_detail in (
            ("ready_on_third", [_dl_result(resumed=False), _dl_result(resumed=False), _dl_result()], None),
            ("never_resumed", [_dl_result(resumed=False)] * 4, "deadline_before_resume"),
            ("cleanup_failed", [_dl_result(resumed=False, cleanup_passed=False)] * 4, "process_tree_survived"),
            ("partly_resumed", [_dl_result(resumed=True, fully=False)] * 4, "deadline_before_resume"),
        ):
            requested: list[float] = []
            queue = list(results)

            def fake_obs(
                argv: tuple[str, ...],
                _q: list[review_profile.BoundedProcessRunResult] = queue,
                _r: list[float] = requested,
                **kw: Any,
            ) -> review_profile.BoundedProcessRunResult:
                del argv
                _r.append(kw["deadline_s"])
                return _q.pop(0)

            monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process_observed", fake_obs)
            rcpt, _state, _ = probe(tmp_path / f"{label}_{case}.json", _BUILD_DIGEST)
            dl_probe = next(p for p in rcpt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
            expected_calls = {"ready_on_third": 3, "never_resumed": 3, "cleanup_failed": 1, "partly_resumed": 1}[case]
            assert requested == [0.25] * expected_calls, (label, case, requested)
            if expected_detail is None:
                assert dl_probe.passed is True, (label, case, dl_probe.detail_code)
            else:
                assert (dl_probe.passed, dl_probe.detail_code) == (False, expected_detail), (label, case)
