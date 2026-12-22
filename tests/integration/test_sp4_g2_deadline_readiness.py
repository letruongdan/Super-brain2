"""G2 oracle: O9 deadline-cleanup probes never fail a target that was not yet running at the deadline.

A deadline run that fires before the target is running does not exercise cleanup. The fixture, which has no external
effect, retries with a longer deadline (1, 5, 20 s) when its tree was not created, not resumed in full, or had not
recorded its identities. A real host is retried, at the same 0.25 s deadline and at most three times, only when
nothing was created (``deadline_before_spawn``). Any process that was created may already have sent a request, so
that run is conclusive and is never repeated; a deadline probe that ran may therefore have issued one request. A
cleanup failure, spawn failure, missing containment, early exit, unenforced deadline, or present but unreadable or
foreign identity evidence stays conclusive.

Requirement source: docs/reviews/2026-12-20-sp4-g2-deadline-readiness-fix-note.md.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import tests.support.pyc_ready  # noqa: F401  # precompile before the probe's import snapshot

# isort: split
import superbrain.adapters.harness.review_profile as review_profile
from scripts import probe_o9_hosts
from superbrain.adapters.harness._claude_account import (
    FIRST_PARTY_BASE_URL,
    FIRST_PARTY_PROVIDER_DIGEST,
    OAUTH_TOKEN_KEY,
)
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
    """G2 oracle: a real host retries only when nothing was created; the fixture also before full readiness."""
    not_ready = probe_o9_hosts._deadline_target_not_ready
    partial = _dl_result(resumed=True, fully=False)
    # Retry-safe for every caller: nothing was created.
    for fixture in (False, True):
        assert not_ready(_pre_spawn_result("deadline_before_spawn"), side_effect_free=fixture) is True
    # A created process may have run (even one reported "not resumed"): conclusive for a real host.
    for created in (_dl_result(resumed=False), partial, _dl_result()):
        assert not_ready(created, identities_ready=False) is False, created
    # The side-effect-free fixture is not ready until resumed in full with its identities recorded.
    assert not_ready(_dl_result(resumed=False), side_effect_free=True) is True
    assert not_ready(partial, side_effect_free=True) is True
    assert not_ready(_dl_result(), identities_ready=False, side_effect_free=True) is True
    assert not_ready(_dl_result(), side_effect_free=True) is False
    for conclusive in (
        _dl_result(resumed=False, cleanup_passed=False),
        _dl_result(resumed=False, contained=False),
        _dl_result(resumed=False, timed_out=False),
        _pre_spawn_result("spawn_failed"),
    ):
        for fixture in (False, True):
            assert not_ready(conclusive, identities_ready=False, side_effect_free=fixture) is False, conclusive


def test_identity_state_is_missing_only_when_absence_is_proven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """G2: only proven absence is missing; uninspectable, unreadable or replaced-after-inspection evidence is unsafe."""
    load = probe_o9_hosts._load_fixture_tree_identities_with_state
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    assert load(scratch / "absent.json")[2] == "missing"
    (scratch / "garbage.json").write_text("{not json", encoding="utf-8")
    assert load(scratch / "garbage.json")[2] == "invalid"
    (scratch / "a_directory.json").mkdir()
    assert load(scratch / "a_directory.json")[2] == "unsafe"

    def no_pin(*_a: Any, **_kw: Any) -> Any:
        raise OSError("sharing violation")

    (scratch / "good.json").write_text(
        json.dumps(
            {"parent": {"pid": 1, "started_at": _EARLY.started_at}, "child": {"pid": 2, "started_at": _LATE.started_at}}
        ),
        encoding="utf-8",
    )
    assert load(scratch / "good.json")[2] == "valid"
    real_read = probe_o9_hosts._read_pinned_scratch_text_verified

    def read_replacement(*a: Any, **kw: Any) -> Any:
        phys, text, ok = real_read(*a, **kw)
        assert phys is not None
        return replace(phys, object_id=phys.object_id + "-replaced"), text, ok  # another file, same bytes

    monkeypatch.setattr(probe_o9_hosts, "_read_pinned_scratch_text_verified", read_replacement)
    assert load(scratch / "good.json")[2] == "unsafe"
    monkeypatch.setattr(probe_o9_hosts, "open_pinned_scratch_dir", no_pin)
    assert load(scratch / "absent.json")[2] == "unsafe"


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


_EARLY = review_profile.ProcessIdentity(4321, "2026-12-20T00:00:01.000000Z")
_LATE = review_profile.ProcessIdentity(4322, "2026-12-20T00:00:02.000000Z")
_EARLY_TWIN = review_profile.ProcessIdentity(4323, _EARLY.started_at)  # same creation time as _EARLY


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


def _exited_pair() -> tuple[review_profile.ProcessIdentity, review_profile.ProcessIdentity]:
    """Two real processes, both alive while captured (distinct PIDs), the second created strictly later; then reaped."""
    import subprocess
    import time

    from tests.support.inc2_native_owner import process_started_at_for_pid

    argv = [sys.executable, "-c", "import sys; sys.stdin.read()"]
    procs: list[subprocess.Popen[bytes]] = []

    def spawn() -> review_profile.ProcessIdentity:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE)
        procs.append(proc)
        return review_profile.ProcessIdentity(pid=proc.pid, started_at=process_started_at_for_pid(proc.pid))

    try:
        first = spawn()
        for _ in range(5):  # bounded: a later creation time is the norm; a same-tick twin is replaced
            second = spawn()
            if second.started_at > first.started_at:
                break
            time.sleep(0.01)
        else:
            raise AssertionError("no strictly later creation time in 5 spawns")
    finally:
        errors: list[BaseException] = []
        for proc in procs:  # every process gets its whole cleanup, even when another one's cleanup fails
            try:
                try:
                    proc.communicate(input=b"", timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=10)
            except Exception as exc:  # noqa: BLE001 - kept and raised once every process was attempted
                errors.append(exc)
        if errors:
            raise errors[0]
    assert first.pid != second.pid
    return first, second


def _write_pair(
    scratch: Path, name: str, parent: review_profile.ProcessIdentity, child: review_profile.ProcessIdentity
) -> None:
    payload = {
        "parent": {"pid": parent.pid, "started_at": parent.started_at},
        "child": {"pid": child.pid, "started_at": child.started_at},
    }
    (scratch / name).write_text(json.dumps(payload), encoding="utf-8")


def _write_ids(scratch: Path, name: str, ident: review_profile.ProcessIdentity) -> None:
    _write_pair(scratch, name, ident, review_profile.ProcessIdentity(ident.pid + 1, ident.started_at))


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 Job Object containment only verified on win32")
def test_probe_fixture_recovers_from_not_ready_attempts_with_a_real_final_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2 RED: deterministic not-ready first attempts are retried; the conclusive attempt is a real, verified tree.

    The not-ready forms are a target never resumed, a resumed target whose tree identities are unrecorded, and a
    partly resumed target that already published its own, well-formed identities (the next attempt must not read
    them; it reads its own file).
    """
    real_spawn_obs = review_profile.spawn_bounded_process_observed
    pair = _exited_pair()  # what the partly resumed attempt observed in its own job and published
    # Short rungs for the faked attempts keep the test fast; spare rungs absorb a loaded host on the real attempt.
    monkeypatch.setattr(probe_o9_hosts, "_FIXTURE_DEADLINE_LADDER_S", (0.5, 0.75, 5.0, 20.0))
    registered: list[str] = []
    real_register = probe_o9_hosts._ProbeTempTree.record_verified_child_file_id

    def spy_register(self: Any, parent: Path, name: str, physical_id: Any) -> None:
        registered.append(name)
        real_register(self, parent, name, physical_id)

    monkeypatch.setattr(probe_o9_hosts._ProbeTempTree, "record_verified_child_file_id", spy_register)
    for label, fakes in (
        ("never_resumed", [_dl_result(resumed=False)]),
        (
            "ids_unrecorded_then_partial_with_published_ids",
            [_dl_result(), _dl_result(resumed=True, fully=False, identities=pair)],
        ),
    ):
        requested: list[float] = []
        registered.clear()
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
                        _write_pair(Path(argv[4]), ids_name, *pair)  # published, then the deadline fired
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
        # every attempt that published a valid identity file is registered for workspace cleanup (stale ones too)
        published = {"hang_tree_pids-2.json"} if label.endswith("published_ids") else set()
        final_name = "hang_tree_pids.json" if len(requested) == 1 else f"hang_tree_pids-{len(requested)}.json"
        assert published | {final_name} <= set(registered), (label, registered)


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 _probe_fixture scratch pinning requires win32")
def test_probe_fixture_deadline_retries_are_bounded_and_never_mask_a_conclusive_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: unrecorded identities exhaust the ladder; cleanup failure, unreadable or stale identities never retry."""
    real_spawn_obs = review_profile.spawn_bounded_process_observed
    stale = _exited_identity()
    cases: tuple[tuple[str, review_profile.BoundedProcessRunResult, str | None, list[float], str | None], ...] = (
        ("never_ready", _dl_result(), None, [1.0, 5.0, 20.0], "missing_fixture_tree_identities"),
        ("cleanup_failed", _dl_result(cleanup_passed=False), None, [1.0], "process_tree_survived"),
        ("cleanup_failed_with_ids", _dl_result(cleanup_passed=False), "stale", [1.0], "process_tree_survived"),
        ("not_resumed_cleanup_failed", _dl_result(resumed=False, cleanup_passed=False), None, [1.0], None),
        ("unreadable_ids", _dl_result(resumed=True, fully=False), "garbage", [1.0], "missing_fixture_tree_identities"),
        ("stale_ids", _dl_result(), "stale", [1.0], "fixture_tree_identity_mismatch"),
        (
            "foreign_ids_partly_resumed",
            _dl_result(resumed=True, fully=False),
            "stale",
            [1.0],
            "fixture_tree_identity_mismatch",
        ),
        (
            "equal_timestamps",
            _dl_result(identities=(_EARLY, _EARLY_TWIN)),
            "twins",
            [1.0],
            "fixture_tree_identity_mismatch",
        ),
        ("current_parent_stale_child", _dl_result(), "stale_child", [1.0], "fixture_tree_identity_mismatch"),
        ("swapped_roles", _dl_result(identities=(_EARLY, _LATE)), "swapped", [1.0], "fixture_tree_identity_mismatch"),
        ("uninspectable_ids", _dl_result(resumed=True, fully=False), "directory", [1.0], None),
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
                scratch = Path(argv[4])
                if _ids_kind == "garbage":
                    (scratch / ids_name).write_text("{not json", encoding="utf-8")
                elif _ids_kind == "stale":
                    _write_ids(scratch, ids_name, stale)
                elif _ids_kind == "stale_child":  # the attempt's own observed parent with a foreign, exited child
                    _write_pair(scratch, ids_name, _result.observed_identities[0], stale)
                elif _ids_kind == "swapped":  # both observed, but the "parent" was created after the "child"
                    _write_pair(scratch, ids_name, _LATE, _EARLY)
                elif _ids_kind == "twins":  # both observed, but neither was created first
                    _write_pair(scratch, ids_name, _EARLY, _EARLY_TWIN)
                elif _ids_kind == "directory":
                    (scratch / ids_name).mkdir()
                return _result  # nothing real is spawned
            return real_spawn_obs(argv, **kw)

        monkeypatch.setattr(probe_o9_hosts, "spawn_bounded_process_observed", fake_hang)
        receipt, state, _ = probe_o9_hosts._probe_fixture(tmp_path / f"{label}.json", _BUILD_DIGEST)
        dl_probe = next(p for p in receipt.probes if p.probe_kind is O9ProbeKind.DEADLINE_CLEANUP)
        assert state is ReviewProfileState.UNSUPPORTED and dl_probe.passed is False, label
        assert requested == expected_deadlines, (label, requested)
        if expected_detail is not None:
            assert dl_probe.detail_code == expected_detail, (label, dl_probe.detail_code)


def test_host_deadline_probes_retry_only_when_nothing_was_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: host probes retry only when nothing was created, at 0.25 s, at most 3 times; a created process is final."""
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
            ("ready_on_third", [_pre_spawn_result("deadline_before_spawn")] * 2 + [_dl_result()], None),
            ("never_spawned", [_pre_spawn_result("deadline_before_spawn")] * 4, "deadline_before_spawn"),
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
            expected_calls = {"ready_on_third": 3, "never_spawned": 3}.get(case, 1)
            assert requested == [0.25] * expected_calls, (label, case, requested)
            if expected_detail is None:
                assert dl_probe.passed is True, (label, case, dl_probe.detail_code)
            else:
                assert (dl_probe.passed, dl_probe.detail_code) == (False, expected_detail), (label, case)


_P = review_profile.ProcessIdentity(5001, "2026-12-20T00:00:01.000000Z")
_C = review_profile.ProcessIdentity(5002, "2026-12-20T00:00:02.000000Z")
_FOREIGN = review_profile.ProcessIdentity(5003, "2026-12-20T00:00:03.000000Z")
_LAUNCHER = review_profile.ProcessIdentity(5000, "2026-12-20T00:00:00.500000Z")  # observed root, never recorded


@pytest.mark.parametrize(
    ("label", "result", "recorded", "survivor", "expected"),
    [
        (
            "runner_cleanup_failed",
            _dl_result(cleanup_passed=False, identities=(_P, _C)),
            (_P, _C),
            None,
            "process_tree_survived",
        ),
        (
            "runner_uncontained_and_failed",
            _dl_result(contained=False, identities=(_P, _C)),
            (_P, _C),
            None,
            "process_tree_survived",
        ),
        (
            "runner_uncontained_cleanup_passed",
            _dl_result(contained=False, identities=(_P, _C)),
            (_P, _C),
            None,
            "job_containment_unavailable",
        ),
        (
            "survivor_runner_only",
            _dl_result(identities=(_LAUNCHER, _P, _C)),
            (_P, _C),
            _LAUNCHER,
            "process_tree_survived",
        ),
        ("missing_ids", _dl_result(identities=(_P, _C)), (), None, "missing_fixture_tree_identities"),
        ("survivor_fully_resumed", _dl_result(identities=(_P, _C)), (_P, _C), _C, "process_tree_survived"),
        ("survivor_partly_resumed", _dl_result(fully=False, identities=(_P,)), (_P, _C), _C, "process_tree_survived"),
        ("survivor_never_resumed", _dl_result(resumed=False, identities=(_P,)), (_P, _C), _C, "process_tree_survived"),
        (
            "survivor_foreign",
            _dl_result(fully=False, identities=(_P,)),
            (_P, _FOREIGN),
            _FOREIGN,
            "process_tree_survived",
        ),
        ("unenforced", _dl_result(timed_out=False, identities=(_P, _C)), (_P, _C), None, "deadline_not_enforced"),
        (
            "foreign_partly_resumed",
            _dl_result(fully=False, identities=(_P,)),
            (_P, _FOREIGN),
            None,
            "fixture_tree_identity_mismatch",
        ),
        ("own_partly_resumed", _dl_result(fully=False, identities=(_P, _C)), (_P, _C), None, "deadline_before_resume"),
        ("pass", _dl_result(identities=(_P, _C)), (_P, _C), None, "ok_win32_job_resumed_contained_n2"),
    ],
)
def test_fixture_deadline_verdict_precedence(
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    result: review_profile.BoundedProcessRunResult,
    recorded: tuple[review_profile.ProcessIdentity, ...],
    survivor: review_profile.ProcessIdentity | None,
    expected: str,
) -> None:
    """G2 R4: one decision sequence; a recorded survivor keeps its detail whatever the resume state or provenance."""
    if label == "runner_uncontained_and_failed":
        result = replace(
            result,
            cleanup_observation=review_profile.ProcessTreeExitObservation(
                passed=False, detail_code="process_tree_survived"
            ),
        )

    def fake_observe(
        identities: tuple[review_profile.ProcessIdentity, ...], *, timeout_s: float
    ) -> review_profile.ProcessTreeExitObservation:
        del timeout_s
        unique = tuple(dict.fromkeys(identities))
        if survivor is not None and survivor in unique:
            return review_profile.ProcessTreeExitObservation(
                passed=False, detail_code="process_tree_survived", observed_identities=unique
            )
        return review_profile.ProcessTreeExitObservation(passed=True, detail_code="ok", observed_identities=unique)

    monkeypatch.setattr(probe_o9_hosts, "observe_process_tree_exit", fake_observe)
    ok, detail = probe_o9_hosts._fixture_deadline_verdict(result, recorded)
    assert (ok, detail) == (expected.startswith("ok_"), expected), label


def test_o9_probe_reads_the_owner_claude_account_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = tmp_path / ".claude" / "superbrain-review.json"
    settings.parent.mkdir()
    env = {
        "ANTHROPIC_BASE_URL": FIRST_PARTY_BASE_URL,
        OAUTH_TOKEN_KEY: "sk-ant-oat01-test",
        "ANTHROPIC_MODEL": "claude-opus-5-5",
    }
    settings.write_text(json.dumps({"env": env}), encoding="utf-8")
    isolated, config_digest, provider, _model = probe_o9_hosts._load_claude_account_profile()
    loaded = isolated["env"]
    assert isinstance(loaded, dict)
    assert loaded[OAUTH_TOKEN_KEY] == "sk-ant-oat01-test"
    assert "ANTHROPIC_AUTH_TOKEN" not in loaded
    assert provider == FIRST_PARTY_PROVIDER_DIGEST
    # The token itself does not change the published configuration digest.
    settings.write_text(json.dumps({"env": {**env, OAUTH_TOKEN_KEY: "rotated"}}), encoding="utf-8")
    assert probe_o9_hosts._load_claude_account_profile()[1] == config_digest

    refused: tuple[dict[str, object], ...] = (
        {"env": {**env, "ANTHROPIC_BASE_URL": "https://openrouter.ai/api"}},
        {"env": {**env, OAUTH_TOKEN_KEY: ""}},
        {"env": {**env, "ANTHROPIC_MODEL": ""}},
        {"env": {**env, "ANTHROPIC_MODEL": " claude-opus-5-5"}},
        {"env": {**env, "ANTHROPIC_API_KEY": "sk-ant-second"}},
        {"env": {**env, "anthropic_auth_token": "sk-ant-second"}},
        {"env": {**env, "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "0"}},
        {"env": {**env, "CLAUDE_CODE_MAX_OUTPUT_TOKENS": 5}},
        {"env": {k: v for k, v in env.items() if k != "ANTHROPIC_MODEL"}, "model": "claude-opus-5-5"},
    )
    for bad in refused:
        settings.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(RuntimeError) as err:
            probe_o9_hosts._load_claude_account_profile()
        assert "sk-ant" not in str(err.value)

    # A linked file or folder is refused, as in the product.
    settings.unlink()
    settings.parent.rmdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / settings.name).write_text(json.dumps({"env": env}), encoding="utf-8")
    if sys.platform == "win32":
        mklink = ["cmd", "/c", "mklink", "/J", str(settings.parent), str(elsewhere)]
        subprocess.run(mklink, check=True, capture_output=True)
    else:
        settings.parent.symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(RuntimeError):
        probe_o9_hosts._load_claude_account_profile()
