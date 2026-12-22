"""The gate receipt accepts only a complete, source-bound, fully-accounted run."""

import ast
import builtins
import contextlib
import ctypes
import difflib
import errno
import importlib
import inspect
import io
import itertools
import json
import math
import ntpath
import os
import platform
import posixpath
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from ctypes import wintypes
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from scripts import gate
from scripts.gate import (
    REQUIRED_PHASES,
    InterpreterInfo,
    PhaseResult,
    SourceIdentity,
    build_receipt,
    parse_collected,
    parse_junit,
)
from superbrain.core.canonical import canonical_json, digest_bytes
from tests.architecture.test_remediation_c08_gate_environment import facts as clean_facts

CLEAN = SourceIdentity("c" * 40, True, "sha256:" + "1" * 64, "sha256:" + "2" * 64, "sha256:" + "3" * 64)
WORKTREE = str(Path(tempfile.gettempdir()) / "superbrain-gate-fixture")
GOOD_INTERPRETER = InterpreterInfo(
    executable=str(Path(WORKTREE) / ".venv" / "python"),
    version="3.14.3 (main, Feb  3 2026)",
    implementation="cpython",
    package_file=str(Path(WORKTREE) / "src" / "superbrain" / "__init__.py"),
)
PHASES = tuple(PhaseResult(name, 0, 1.0) for name in REQUIRED_PHASES)


def ok(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "start": CLEAN,
        "end": CLEAN,
        "phases": PHASES,
        "collected_ids": ["a", "b"],
        "junit_ids": ["a", "b"],
        "junit_outcomes": {"a": "passed", "b": "passed"},
        "python": "3.14.3",
        "implementation": "cpython",
        "platform": "win32",
        "interpreter": GOOD_INTERPRETER,
        "worktree": WORKTREE,
        "requested_python": "3.14",
    }
    # T8.5: ``test_job_seconds`` becomes a required keyword. The complete-run fixture supplies a value well inside the
    # budget once the gate exposes the parameter, so the pre-T8.5 tests above keep judging exactly what they judged.
    if "test_job_seconds" in inspect.signature(build_receipt).parameters:
        args["test_job_seconds"] = 10.0
    args.update(overrides)
    return args


def accepted(**overrides: Any) -> bool:
    return bool(build_receipt(**ok(**overrides))["accepted"])


def with_pytest(**changes: Any) -> tuple[PhaseResult, ...]:
    return tuple(replace(p, **changes) if p.name == "pytest" else p for p in PHASES)


def test_clean_complete_run_is_accepted() -> None:
    receipt = build_receipt(**ok())
    assert receipt["accepted"] is True
    assert receipt["reasons"] == []


def test_dirty_tree_is_not_accepted() -> None:
    dirty = replace(CLEAN, tree_clean=False)
    assert not accepted(start=dirty, end=dirty)


def test_source_change_during_run_is_not_accepted() -> None:
    assert not accepted(end=replace(CLEAN, tracked_digest="sha256:" + "9" * 64))
    assert not accepted(end=replace(CLEAN, commit="d" * 40))
    assert not accepted(end=replace(CLEAN, lock_digest="sha256:" + "9" * 64))
    assert not accepted(end=replace(CLEAN, config_digest="sha256:" + "9" * 64))


def test_missing_phase_is_not_accepted() -> None:
    assert not accepted(phases=tuple(p for p in PHASES if p.name != "mypy"))


def test_duplicate_phase_is_not_accepted() -> None:
    assert not accepted(phases=(*PHASES, PhaseResult("ruff", 0, 1.0)))


def test_unknown_phase_is_not_accepted() -> None:
    assert not accepted(phases=(*PHASES, PhaseResult("extra", 0, 1.0)))


def test_failed_phase_is_not_accepted() -> None:
    assert not accepted(phases=tuple(replace(p, exit_code=1) if p.name == "ruff" else p for p in PHASES))


def test_timeout_is_not_accepted() -> None:
    assert not accepted(phases=with_pytest(exit_code=None))


def test_over_budget_is_not_accepted() -> None:
    assert accepted(phases=with_pytest(duration_s=1200.0))
    assert not accepted(phases=with_pytest(duration_s=1201))


def test_junit_not_matching_inventory_is_not_accepted() -> None:
    assert not accepted(junit_ids=["a"])


def test_duplicate_test_ids_are_not_accepted() -> None:
    assert not accepted(collected_ids=["a", "a"], junit_ids=["a", "a"], junit_outcomes={"a": "passed"})


def test_failure_is_not_accepted() -> None:
    assert not accepted(junit_outcomes={"a": "failed", "b": "passed"})
    assert not accepted(junit_outcomes={"a": "error", "b": "passed"})
    assert not accepted(junit_outcomes={"a": "xpassed", "b": "passed"})


def test_missing_outcome_is_not_accepted() -> None:
    assert not accepted(junit_outcomes={"a": "passed"})


def test_empty_outcomes_are_not_accepted() -> None:
    assert not accepted(collected_ids=["a"], junit_ids=["a"], junit_outcomes={})


def test_extra_outcome_id_is_not_accepted() -> None:
    assert not accepted(collected_ids=["a"], junit_ids=["a"], junit_outcomes={"a": "passed", "z": "passed"})


def test_unknown_outcome_value_is_not_accepted() -> None:
    assert not accepted(junit_outcomes={"a": "maybe", "b": "passed"})


def test_empty_inventory_is_not_accepted() -> None:
    assert not accepted(collected_ids=[], junit_ids=[], junit_outcomes={})


def test_every_refusal_carries_a_reason() -> None:
    receipt = build_receipt(**ok(junit_outcomes={"a": "failed", "b": "passed"}))
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and reasons and all(isinstance(r, str) and r for r in reasons)


def test_skips_are_reported() -> None:
    receipt = build_receipt(**ok(junit_outcomes={"a": "passed", "b": "skipped"}))
    assert receipt["accepted"] is True
    counts = receipt["counts"]
    assert isinstance(counts, dict) and counts["skipped"] == 1 and counts["passed"] == 1


def test_inventory_digest_is_order_independent() -> None:
    one = build_receipt(**ok(collected_ids=["a", "b"], junit_ids=["b", "a"]))
    two = build_receipt(**ok(collected_ids=["b", "a"], junit_ids=["a", "b"]))
    assert one["test_inventory_digest"] == two["test_inventory_digest"]
    assert one["test_inventory_digest"] == digest_bytes(canonical_json(["a", "b"]))


def test_receipt_binds_source_phases_and_platform() -> None:
    receipt = build_receipt(**ok())
    assert receipt["start"] == receipt["end"]
    assert receipt["python"] == "3.14.3" and receipt["implementation"] == "cpython" and receipt["platform"] == "win32"
    phases = receipt["phases"]
    assert isinstance(phases, list)
    phase_names: list[Any] = []
    for p in phases:
        assert isinstance(p, dict), phases
        phase_names.append(p["name"])
    assert phase_names == list(REQUIRED_PHASES)


def interpreter(tmp_path: Path, **changes: str) -> InterpreterInfo:
    base = InterpreterInfo(
        executable=str(tmp_path / ".venv" / "python"),
        version="3.14.3 (main, Feb  3 2026)",
        implementation="cpython",
        package_file=str(tmp_path / "src" / "superbrain" / "__init__.py"),
    )
    return replace(base, **changes)


def test_interpreter_in_worktree_with_matching_version_is_accepted(tmp_path: Path) -> None:
    assert accepted(interpreter=interpreter(tmp_path), worktree=str(tmp_path), requested_python="3.14")


def test_package_outside_worktree_src_is_not_accepted(tmp_path: Path) -> None:
    other = str(tmp_path.parent / "other" / "src" / "superbrain" / "__init__.py")
    info = interpreter(tmp_path, package_file=other)
    assert not accepted(interpreter=info, worktree=str(tmp_path), requested_python="3.14")
    sibling = str(tmp_path / "srcx" / "superbrain" / "__init__.py")
    info = interpreter(tmp_path, package_file=sibling)
    assert not accepted(interpreter=info, worktree=str(tmp_path), requested_python="3.14")


def test_interpreter_version_mismatch_is_not_accepted(tmp_path: Path) -> None:
    assert not accepted(interpreter=interpreter(tmp_path), worktree=str(tmp_path), requested_python="3.11")
    # "3.1" must not match "3.14"
    assert not accepted(interpreter=interpreter(tmp_path), worktree=str(tmp_path), requested_python="3.1")


def test_missing_interpreter_when_required_is_not_accepted(tmp_path: Path) -> None:
    assert not accepted(interpreter=None, worktree=str(tmp_path), requested_python="3.14")


def test_cleanup_failure_is_not_accepted() -> None:
    receipt = build_receipt(**ok(cleanup_error="could not remove worktree"))
    assert receipt["accepted"] is False
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and any("could not remove worktree" in str(r) for r in reasons)


def test_extra_reasons_make_the_receipt_not_accepted() -> None:
    assert not accepted(extra_reasons=("uv sync failed",))


# --- JUnit parsing against a real pytest-produced file -------------------------------------------------


def write_junit(tmp_path: Path, cases: list[tuple[str, str]]) -> Path:
    body = []
    for name, kind in cases:
        child = "" if kind == "passed" else f"<{kind} message='m'/>"
        body.append(f'<testcase classname="t" name="{name}">{child}</testcase>')
    path = tmp_path / "junit.xml"
    path.write_text(f'<testsuites><testsuite name="x">{"".join(body)}</testsuite></testsuites>', encoding="utf-8")
    return path


def test_parse_junit_rejects_duplicate_testcase(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        parse_junit(write_junit(tmp_path, [("a", "passed"), ("a", "failure")]))


SAMPLE_PROJECT = """
import pytest


@pytest.mark.parametrize("value", ["a.b", "x/y", "p::q", 3])
def test_param(value):
    pass


def test_plain():
    pass


class TestGroup:
    def test_method(self):
        pass

    class TestNested:
        def test_deep(self):
            pass


@pytest.mark.skip(reason="no")
def test_skipped():
    pass


@pytest.mark.xfail(reason="known")
def test_xfail():
    assert False


@pytest.mark.xfail(reason="odd")
def test_xpass():
    pass


def test_fails():
    assert False


def test_errors(missing_fixture):
    pass
"""


def test_parse_junit_maps_real_pytest_output_to_collected_node_ids(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    (project / "pkg").mkdir(parents=True)
    (project / "pkg" / "test_sample.py").write_text(textwrap.dedent(SAMPLE_PROJECT), encoding="utf-8")
    junit = tmp_path / "junit.xml"
    base = [sys.executable, "-I", "-m", "pytest", "-p", "no:cacheprovider", "--rootdir", str(project)]
    collected = subprocess.run(
        [*base, "--collect-only", "-q"], cwd=project, capture_output=True, text=True, check=False, timeout=120
    )
    ids = parse_collected(collected.stdout)
    subprocess.run([*base, f"--junitxml={junit}"], cwd=project, capture_output=True, check=False, timeout=120)
    junit_ids, outcomes = parse_junit(junit, root=project)
    assert sorted(junit_ids) == sorted(ids)
    assert set(outcomes) == set(ids)
    p = "pkg/test_sample.py::"
    assert outcomes[p + "test_param[a.b]"] == "passed"
    assert outcomes[p + "test_param[x/y]"] == "passed"
    assert outcomes[p + "test_param[p::q]"] == "passed"
    assert outcomes[p + "test_param[3]"] == "passed"
    assert outcomes[p + "test_plain"] == "passed"
    assert outcomes[p + "TestGroup::test_method"] == "passed"
    assert outcomes[p + "TestGroup::TestNested::test_deep"] == "passed"
    assert outcomes[p + "test_skipped"] == "skipped"
    assert outcomes[p + "test_xfail"] == "xfailed"
    assert outcomes[p + "test_fails"] == "failed"
    assert outcomes[p + "test_errors"] == "error"
    assert outcomes[p + "test_xpass"] == "passed"


def test_parse_collected_ignores_summary_lines_and_checks_the_count() -> None:
    text = "a/test_x.py::test_a\na/test_x.py::T::test_b[1-2]\n\n2 tests collected in 0.01s\n"
    assert parse_collected(text) == ["a/test_x.py::test_a", "a/test_x.py::T::test_b[1-2]"]
    with pytest.raises(ValueError):
        parse_collected("a/test_x.py::test_a\n\n5 tests collected in 0.01s\n")


def test_junit_inventory_digest_is_reported_and_tracks_junit_ids() -> None:
    receipt = build_receipt(**ok())
    assert receipt["junit_inventory_digest"] == receipt["test_inventory_digest"]
    other = build_receipt(**ok(junit_ids=["a", "z"]))
    assert other["junit_inventory_digest"] != other["test_inventory_digest"]


def test_interpreter_is_a_required_argument() -> None:
    args = ok()
    del args["interpreter"]
    with pytest.raises(TypeError):
        build_receipt(**args)


# --- orchestration: run_gate with a fake command runner ------------------------------------------------

SYNC_KEY = "sync"
JUNIT_XML = '<testsuites><testsuite><testcase classname="t.test_a" name="test_a"/></testsuite></testsuites>'


class FakeRunner:
    """Stands in for ``gate.run``: records commands, creates and removes the worktree directory."""

    def __init__(self, tmp_path: Path, *, codes: dict[str, int | None], remove_fails: bool = False) -> None:
        self.tmp_path = tmp_path
        self.codes = codes
        self.remove_fails = remove_fails
        self.calls: list[list[str]] = []
        self.removed: list[str] = []
        self.worktree: Path | None = None

    @staticmethod
    def key(cmd: list[str]) -> str:
        if cmd[:2] == ["uv", "sync"]:
            return SYNC_KEY
        if cmd[0] == "git":
            return "git"
        tool = cmd[cmd.index("--python") + 2 :]
        if tool[:1] == ["python"]:
            return "preflight"
        if tool[:1] == ["pytest"] and "--collect-only" in tool:
            return "collect"
        return tool[0]

    def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        argv = list(cmd)
        self.calls.append(argv)
        key = self.key(argv)
        if key == "git":
            sub = argv[3:]
            if sub[:2] == ["worktree", "add"]:
                self.worktree = Path(sub[3])
                (self.worktree / "src" / "superbrain").mkdir(parents=True)
                (self.worktree / "t").mkdir()
                (self.worktree / "t" / "test_a.py").write_text("")
                (self.worktree / "uv.lock").write_text("lock")
                (self.worktree / "pyproject.toml").write_text("cfg")
                return 0, "", 0.0
            if sub[:2] == ["worktree", "remove"]:
                if self.remove_fails:
                    return 1, "locked", 0.0
                self.removed.append(sub[3])
                shutil.rmtree(sub[3])
                return 0, "", 0.0
            if sub[0] == "rev-parse":
                return 0, "a" * 40 + "\n", 0.0
            return 0, "", 0.0  # status --porcelain (clean) and ls-files -s
        if key == "preflight":
            assert self.worktree is not None
            info = {
                "executable": str(self.worktree / ".venv" / "python"),
                "version": "3.14.3 (main)",
                "implementation": "cpython",
                "package_file": str(self.worktree / "src" / "superbrain" / "__init__.py"),
            }
            return self.codes.get(key, 0), json.dumps(info) + "\n", 0.0
        if key == "collect":
            return self.codes.get(key, 0), "t/test_a.py::test_a\n\n1 test collected in 0.01s\n", 0.0
        if key == "pytest":
            junit = next(a for a in argv if a.startswith("--junitxml=")).split("=", 1)[1]
            Path(junit).write_text(JUNIT_XML)
        return self.codes.get(key, 0), "output", 1.0


def run_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeRunner) -> dict[str, Any]:
    monkeypatch.setattr(gate, "run", fake)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    receipt, _ = gate.run_gate(tmp_path / "repo", "3.14")
    return dict(receipt)


def test_run_gate_all_green_with_fakes_is_accepted_and_removes_the_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRunner(tmp_path, codes={})
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is True, receipt["reasons"]
    assert len(fake.removed) == 1 and not Path(fake.removed[0]).exists()


def test_phase_failure_is_not_accepted_and_worktree_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRunner(tmp_path, codes={"mypy": 1})
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is False
    assert any("mypy" in r for r in receipt["reasons"])
    assert len(fake.removed) == 1


def test_phase_timeout_is_recorded_as_none_and_worktree_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRunner(tmp_path, codes={"pytest": None})
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is False
    pytest_phase = next(p for p in receipt["phases"] if p["name"] == "pytest")
    assert pytest_phase["exit_code"] is None
    assert any("timed out" in r for r in receipt["reasons"])
    assert len(fake.removed) == 1


def test_failed_worktree_removal_is_reported_and_not_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRunner(tmp_path, codes={}, remove_fails=True)
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is False
    assert any("not removed" in r for r in receipt["reasons"])


def test_failed_uv_sync_is_not_accepted_and_worktree_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRunner(tmp_path, codes={SYNC_KEY: 1})
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is False
    assert any("uv sync" in r for r in receipt["reasons"])
    assert len(fake.removed) == 1
    assert not any(fake.key(c) == "ruff" for c in fake.calls)


def test_failed_preflight_is_not_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRunner(tmp_path, codes={"preflight": 3})
    receipt = run_with(tmp_path, monkeypatch, fake)
    assert receipt["accepted"] is False
    assert any("preflight exited with 3" in r for r in receipt["reasons"])


def test_junit_temp_file_is_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_with(tmp_path, monkeypatch, FakeRunner(tmp_path, codes={"pytest": None}))
    assert not list(tmp_path.glob("*-junit.xml"))


def _win32_creation_ticks_for_handle(handle: int) -> int | None:
    if sys.platform != "win32":  # Windows-only helper; lets mypy check it on every platform
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel32.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times)):
        return None
    return (int(times[0].dwHighDateTime) << 32) | int(times[0].dwLowDateTime)


def _read_started_identity(path: Path, *, deadline: float | None = None) -> tuple[int, str]:
    while True:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            break
        except PermissionError:
            if deadline is None:
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.01, remaining))
            if time.monotonic() >= deadline:
                raise
    assert len(lines) == 2 and lines[0].isdigit() and lines[1], f"malformed started identity at {path}: {lines!r}"
    return int(lines[0]), lines[1]


def _collect_started_identities(*paths: Path) -> list[tuple[int, str]]:
    """Read every valid ``(pid, token)`` identity already published by started child/descendant probes."""
    found: list[tuple[int, str]] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        if len(lines) >= 2 and lines[0].isdigit() and lines[1]:
            found.append((int(lines[0]), lines[1]))
    return found


def _is_exact_process_alive(pid: int, expected_token: str) -> bool:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        ctypes.set_last_error(0)
        handle = kernel32.OpenProcess(0x00101000, False, pid)  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            err = ctypes.get_last_error()
            if err in (87, 5):  # ERROR_INVALID_PARAMETER (exited) or protected/recycled owner
                return False
            raise OSError(err, f"OpenProcess failed for pid={pid}")
        try:
            ticks = _win32_creation_ticks_for_handle(int(handle))
            if ticks is None:
                return True
            if str(ticks) != expected_token:
                return False
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) and exit_code.value != 259:
                return False
            return bool(kernel32.WaitForSingleObject(handle, 0) != 0)
        finally:
            kernel32.CloseHandle(handle)

    stat_path = Path(f"/proc/{pid}/stat")
    if Path("/proc").is_dir():
        try:
            raw = stat_path.read_text(encoding="ascii", errors="replace")
        except OSError:
            return False
        _, _, tail = raw.rpartition(")")
        fields = tail.split()
        if len(fields) <= 19:
            return False
        return fields[0] != "Z" and fields[19] == expected_token

    out = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True, check=False)
    if out.returncode != 0 or not out.stdout.strip():
        return False
    parts = out.stdout.strip().split()
    if len(parts) < 2 or parts[0].startswith("Z"):
        return False
    return "_".join(parts[1:]) == expected_token


def _wait_process_tree_terminated(identities: Sequence[tuple[int, str]], *, deadline: float) -> list[tuple[int, str]]:
    while True:
        alive = [(pid, token) for pid, token in identities if _is_exact_process_alive(pid, token)]
        if not alive or time.monotonic() >= deadline:
            return alive
        time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))


def _cleanup_exact_processes(identities: Sequence[tuple[int, str]]) -> None:
    for pid, token in identities:
        if not _is_exact_process_alive(pid, token):
            continue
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
                    if str(_win32_creation_ticks_for_handle(int(handle))) == token:
                        kernel32.TerminateProcess(handle, 1)
                finally:
                    kernel32.CloseHandle(handle)
        else:
            sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
            try:
                if _is_exact_process_alive(pid, token):
                    os.kill(pid, sigkill)
            except OSError:
                pass


def _process_tree_probe_script(
    child_started: Path, grand_started: Path, child_marker: Path, grand_marker: Path, *, sleep_s: float
) -> str:
    token_fn = textwrap.dedent(
        """\
        def _token():
            if sys.platform == 'win32':
                import ctypes
                from ctypes import wintypes
                k32 = ctypes.WinDLL('kernel32', use_last_error=True)
                k32.GetCurrentProcess.restype = wintypes.HANDLE
                k32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
                k32.GetProcessTimes.restype = wintypes.BOOL
                ts = [wintypes.FILETIME() for _ in range(4)]
                assert k32.GetProcessTimes(k32.GetCurrentProcess(), *(ctypes.byref(t) for t in ts))
                return str((ts[0].dwHighDateTime << 32) | ts[0].dwLowDateTime)
            sp = Path('/proc/self/stat')
            if sp.exists():
                return sp.read_text(encoding='ascii').rpartition(')')[2].split()[19]
            cmd = ['ps', '-o', 'lstart=', '-p', str(os.getpid())]
            out = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return '_'.join(out.stdout.split())
        def _write_id(target):
            tmp = target.with_suffix('.tmp')
            tmp.write_text(f'{os.getpid()}\\n{_token()}\\n', encoding='utf-8')
            os.replace(tmp, target)
        """
    )
    grand_code = (
        "import os, subprocess, sys, time; from pathlib import Path\n"
        + token_fn
        + f"_write_id(Path({str(grand_started)!r}))\n"
        + f"time.sleep({sleep_s!r})\n"
        + f"Path({str(grand_marker)!r}).write_text('x', encoding='utf-8')\n"
    )
    return (
        "import os, subprocess, sys, time; from pathlib import Path\n"
        + token_fn
        + f"gp = subprocess.Popen([sys.executable, '-I', '-c', {grand_code!r}], stdin=subprocess.DEVNULL)\n"
        + f"gs = Path({str(grand_started)!r})\n"
        + "t_wait = time.monotonic() + 4.0\n"
        + "while not gs.is_file() and time.monotonic() < t_wait: time.sleep(0.01)\n"
        + "assert gs.is_file()\n"
        + f"_write_id(Path({str(child_started)!r}))\n"
        + "print('STARTED', flush=True)\n"
        + f"time.sleep({sleep_s!r})\n"
        + f"Path({str(child_marker)!r}).write_text('x', encoding='utf-8')\n"
        + "gp.wait()\n"
    )


def test_run_kills_a_process_that_exceeds_its_timeout(tmp_path: Path) -> None:
    child_started = tmp_path / "child.started"
    grand_started = tmp_path / "grand.started"
    marker = tmp_path / "survived.txt"
    grand_marker = tmp_path / "grand_survived.txt"
    code = _process_tree_probe_script(child_started, grand_started, marker, grand_marker, sleep_s=6.0)
    identities: list[tuple[int, str]] = []
    began = time.monotonic()
    try:
        exit_code, _, _ = gate.run([sys.executable, "-I", "-c", code], cwd=tmp_path, timeout_s=1.0)
        cutoff_at = began + 2.5
        assert exit_code is None
        assert time.monotonic() < cutoff_at
        assert child_started.is_file() and grand_started.is_file(), "child process tree never started before timeout"
        child_pid, child_token = _read_started_identity(child_started, deadline=cutoff_at)
        grand_pid, grand_token = _read_started_identity(grand_started, deadline=cutoff_at)
        assert child_pid != os.getpid() and grand_pid not in (os.getpid(), child_pid)
        identities.extend([(child_pid, child_token), (grand_pid, grand_token)])
        alive = _wait_process_tree_terminated(identities, deadline=cutoff_at)
        assert alive == [], f"timed-out process tree still alive before cutoff: {alive}"
        assert time.monotonic() < cutoff_at
        assert not marker.exists() and not grand_marker.exists()
    finally:
        published = _collect_started_identities(child_started, grand_started)
        _cleanup_exact_processes(list(dict.fromkeys([*identities, *published])))


def test_read_started_identity_retries_transient_permission_error_within_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R28-07: Retries transient PermissionError within deadline; fails closed on timeout or malformed identity."""
    child_started = tmp_path / "job_child.started"
    grand_started = tmp_path / "job_grand.started"
    child_started.write_text("4123\ntoken-child\n", encoding="utf-8")
    grand_started.write_text("5124\ntoken-grand\n", encoding="utf-8")

    real_read_text = Path.read_text
    attempts: dict[Path, int] = {}

    def _flaky_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        attempts[self] = attempts.get(self, 0) + 1
        if self in (child_started, grand_started) and attempts[self] <= 2:
            raise PermissionError(errno.EACCES, "transient sharing violation")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _flaky_read_text)
    deadline = time.monotonic() + 1.0
    assert _read_started_identity(child_started, deadline=deadline) == (4123, "token-child")
    assert _read_started_identity(grand_started, deadline=deadline) == (5124, "token-grand")
    assert attempts[child_started] == 3 and attempts[grand_started] == 3

    def _always_denied(self: Path, *args: Any, **kwargs: Any) -> str:
        raise PermissionError(errno.EACCES, "persistent denial")

    monkeypatch.setattr(Path, "read_text", _always_denied)
    with pytest.raises(PermissionError, match="persistent denial"):
        _read_started_identity(child_started, deadline=time.monotonic() + 0.03)

    malformed = tmp_path / "malformed.started"
    malformed.write_text("not-a-pid\n", encoding="utf-8")
    monkeypatch.setattr(Path, "read_text", real_read_text)
    malformed_calls = 0

    def _spy_malformed(self: Path, *args: Any, **kwargs: Any) -> str:
        nonlocal malformed_calls
        malformed_calls += 1
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _spy_malformed)
    with pytest.raises(AssertionError, match="malformed started identity"):
        _read_started_identity(malformed, deadline=time.monotonic() + 1.0)
    assert malformed_calls == 1

    # R29-07: strict retry budget (deterministic fake clock: before / exact cutoff / overshoot / budget exhausted).
    clock = [0.0]
    sleeps: list[float] = []
    read_calls = [0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])

    def _advancing_sleep(dt: float) -> None:
        sleeps.append(dt)
        clock[0] += dt

    monkeypatch.setattr(time, "sleep", _advancing_sleep)

    # (a) Recovery before cutoff: fails at t=0.0, sleeps <=0.01, succeeds at t=0.01 < 0.025.
    def _before_cutoff_read(self: Path, *args: Any, **kwargs: Any) -> str:
        read_calls[0] += 1
        if read_calls[0] == 1:
            raise PermissionError(errno.EACCES, "before-cutoff transient")
        return "4123\ntoken-child\n"

    monkeypatch.setattr(Path, "read_text", _before_cutoff_read)
    assert _read_started_identity(child_started, deadline=0.025) == (4123, "token-child")
    assert read_calls[0] == 2 and clock[0] < 0.025

    # (b) Recovery AT exact cutoff (1 ms deadline): retry must NOT start after sleep hits 0.001 >= 0.001.
    clock[0] = 0.0
    sleeps.clear()
    read_calls[0] = 0

    def _at_cutoff_read(self: Path, *args: Any, **kwargs: Any) -> str:
        read_calls[0] += 1
        if read_calls[0] == 1:
            raise PermissionError(errno.EACCES, "cutoff sharing violation")
        return "4123\ntoken-child\n"

    monkeypatch.setattr(Path, "read_text", _at_cutoff_read)
    with pytest.raises(PermissionError, match="cutoff sharing violation"):
        _read_started_identity(child_started, deadline=0.001)
    assert read_calls[0] == 1, f"must not start read after deadline reached: calls={read_calls[0]}"
    assert all(s <= 0.001 + 1e-9 for s in sleeps)

    # (c) Sleep overshoot (sleeps 0.010s on 0.001s deadline): must NOT start read #2 after wakeup.
    clock[0] = 0.0
    read_calls[0] = 0
    monkeypatch.setattr(time, "sleep", lambda _dt: clock.__setitem__(0, clock[0] + 0.010))
    with pytest.raises(PermissionError, match="cutoff sharing violation"):
        _read_started_identity(child_started, deadline=0.001)
    assert read_calls[0] == 1, f"must not retry after sleep overshoot: calls={read_calls[0]}"

    # (d) Shared deadline exhausted by child: grandchild fails immediately on attempt #1 without sleeping.
    clock[0] = 0.0
    grand_calls = [0]
    grand_sleeps: list[float] = []

    def _sleep_d(dt: float) -> None:
        grand_sleeps.append(dt)
        clock[0] += dt

    monkeypatch.setattr(time, "sleep", _sleep_d)

    def _child_uses_budget(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == child_started:
            clock[0] = 0.010
            return "4123\ntoken-child\n"
        grand_calls[0] += 1
        raise PermissionError(errno.EACCES, "grandchild past shared deadline")

    monkeypatch.setattr(Path, "read_text", _child_uses_budget)
    assert _read_started_identity(child_started, deadline=0.010) == (4123, "token-child")
    with pytest.raises(PermissionError, match="grandchild past shared deadline"):
        _read_started_identity(grand_started, deadline=0.010)
    assert grand_calls[0] == 1 and grand_sleeps == []


def test_run_does_not_wait_forever_for_a_killed_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Hung:
        pid = 0
        returncode = None

        def communicate(self, timeout: float | None = None) -> tuple[str, str]:
            raise subprocess.TimeoutExpired("cmd", timeout or 0)

        def kill(self) -> None:
            pass

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: Hung())
    monkeypatch.setattr(gate, "_kill_tree", lambda proc: None)
    monkeypatch.setattr(gate, "KILL_GRACE_S", 0.01)
    exit_code, output, _ = gate.run(["x"], cwd=tmp_path, timeout_s=0.01)
    assert exit_code is None and gate.KILL_HANG_MARKER in output


# =========================================================================================================
# T8.5 - aggregate budget, locked environment, attempt evidence and CI
#
# Requirement: plan 2026-11-11-sp1-increment2-task8 section 8.5 and Global Constraints ("from interpreter preflight
# to the end of pytest is < 300 s"; the owner decision of 2026-12-21 made it 1200 s),
# review T8-P04, spec 17.2-17.5. Oracle derived from that text, not from the
# current gate. Seams this suite fixes (test author's rulings where the plan leaves the shape open):
#
# * ``gate.run(cmd, *, cwd, timeout_s) -> (exit | None, output, seconds)`` stays the only process seam (every older
#   fake uses it). ``uv run`` commands keep ``--python X`` immediately before the tool, so ``--locked`` goes earlier.
# * The aggregate clock is ``time.monotonic()`` read through the module-level ``time`` import of ``scripts/gate.py``.
# * ``main`` derives the repository from ``__file__`` at call time (lets the CLI run against a fake repository).
# * With an evidence dir, each attempt gets exactly one new subdirectory holding every artifact plus one terminal
#   receipt (the only JSON file there with an ``accepted`` key). Its fields: ``evidence.manifest`` maps each other
#   file's POSIX path relative to the attempt dir to ``digest_bytes`` of its bytes; ``receipt_digest`` is
#   ``digest_bytes(canonical_json(receipt without receipt_digest))``; ``steps`` is a list of step records with at
#   least ``STEP_KEYS`` whose string values that name manifest paths hold the step output; ``timing`` has
#   ``setup_s``, ``test_job_s``, ``teardown_s``, ``total_s``; ``host``; ``outcomes`` maps every collected node ID to
#   its terminal outcome.
# =========================================================================================================

BUDGET_S = 1200.0  # owner decision 2026-12-21: stops a hang only; 300 s and more is a warning
SLOW_S = 300.0
STEP_KEYS = {"command", "cwd", "pid", "started_at", "exit_code", "duration_s"}
BUDGET_WORDS = ("budget", "deadline", "skip", "not started", "cutoff")


# --- build_receipt: aggregate test-job budget --------------------------------------------------------------


@pytest.mark.parametrize(
    ("test_job_seconds", "accepted"),
    [(BUDGET_S - 0.001, True), (BUDGET_S, False), (BUDGET_S + 0.001, False)],
)
def test_gate_rejects_aggregate_budget_at_and_above_limit(test_job_seconds: float, accepted: bool) -> None:
    receipt = build_receipt(**ok(test_job_seconds=test_job_seconds))
    assert receipt["accepted"] is accepted


@pytest.mark.parametrize(("seconds", "warned"), [(SLOW_S - 0.001, False), (SLOW_S, True), (BUDGET_S - 0.001, True)])
def test_gate_warns_about_a_slow_job_without_refusing_it(seconds: float, warned: bool) -> None:
    receipt = build_receipt(**ok(test_job_seconds=seconds))
    assert receipt["accepted"] is True, receipt["reasons"]
    warnings = receipt["warnings"]
    assert isinstance(warnings, list) and bool(warnings) is warned, warnings
    assert all("300s slow-job mark" in str(w) for w in warnings)


@pytest.mark.parametrize(
    "value", [None, math.nan, math.inf, -math.inf, -1.0], ids=["none", "nan", "inf", "minus-inf", "negative"]
)
def test_gate_refuses_unknown_or_invalid_test_job_time_with_a_reason(value: float | None) -> None:
    receipt = build_receipt(**ok(test_job_seconds=value))
    assert receipt["accepted"] is False
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and reasons and all(isinstance(r, str) and r for r in reasons)
    canonical_json(receipt)  # an unknown time still yields a writable (finite, canonical) refused receipt


def test_test_job_seconds_is_a_required_keyword() -> None:
    args = ok()
    args.pop("test_job_seconds", None)
    with pytest.raises(TypeError):
        build_receipt(**args)


@pytest.mark.parametrize("missing", ["start", "end"])
def test_receipt_without_a_source_probe_is_refused_and_records_null(missing: str) -> None:
    receipt = build_receipt(**ok(**{missing: None}))
    assert receipt["accepted"] is False
    assert receipt[missing] is None
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and any("source" in str(r) for r in reasons), reasons


# --- fakes: monotonic clock and a runner that spends it ------------------------------------------------------


class FakeClock:
    """Replaces ``gate.time``: ``monotonic()`` reads ``now``; everything else is the real ``time`` module."""

    def __init__(self, start: float = 1024.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def tool_key(argv: list[str]) -> str:
    if argv[:2] == ["uv", "sync"]:
        return SYNC_KEY
    if argv[0] == "git":
        return "git"
    tool = argv[argv.index("--python") + 2 :]
    if gate.PREFLIGHT_CODE in tool:
        return "preflight"
    if tool[:1] == ["pytest"] and "--collect-only" in tool:
        return "collect"
    return tool[0]


@dataclass
class Call:
    key: str
    argv: list[str]
    cwd: Path
    timeout_s: float
    clock: float


class ClockRunner:
    """Stands in for ``gate.run``. Each call may advance a fake clock (``steps[key] = (gap, duration)``), may spend
    its whole timeout (``hog``), may end exactly ``finish_short[key]`` seconds before its timeout, and may delete the
    worktree (``vanish_at``). A call whose cwd is the deleted worktree raises what ``Popen`` raises."""

    def __init__(
        self,
        *,
        clock: FakeClock | None = None,
        steps: dict[str, tuple[float, float]] | None = None,
        codes: dict[str, int | None] | None = None,
        hog: str | None = None,
        finish_short: dict[str, float] | None = None,
        vanish_at: str | None = None,
        junit: str | bytes | None = JUNIT_XML,
        sync_output: str = "OUT-sync",
        fail_rev_parse: bool = False,
        on_call: Callable[[str], None] | None = None,
    ) -> None:
        self.clock = clock or FakeClock()
        self.steps = steps or {}
        self.codes = codes or {}
        self.hog = hog
        self.finish_short = finish_short or {}
        self.vanish_at = vanish_at
        self.junit = junit
        self.sync_output = sync_output
        self.fail_rev_parse = fail_rev_parse
        self.on_call = on_call
        self.calls: list[Call] = []
        self.worktree: Path | None = None

    def keys(self) -> list[str]:
        return [c.key for c in self.calls]

    def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        argv = list(cmd)
        key = tool_key(argv)
        self.calls.append(Call(key, argv, Path(cwd), timeout_s, self.clock.now))
        if self.on_call is not None:
            self.on_call(key)
        if self.worktree is not None and not self.worktree.exists() and Path(cwd) == self.worktree:
            raise FileNotFoundError(2, "No such file or directory", str(cwd))
        gap, duration = self.steps.get(key, (0.0, 0.0))
        self.clock.now += gap
        if key == self.hog:
            self.clock.now += timeout_s
            return None, f"OUT-{key}", gap + timeout_s
        if key in self.finish_short:
            duration = timeout_s - self.finish_short[key]
        self.clock.now += duration
        seconds = gap + duration
        code = self.codes.get(key, 0)
        if key == "git":
            return self._git(argv[3:], seconds)
        if key == self.vanish_at and self.worktree is not None:
            shutil.rmtree(self.worktree)
        if key == SYNC_KEY:
            return code, self.sync_output, seconds
        if key == "preflight":
            assert self.worktree is not None
            info = {
                "executable": str(self.worktree / ".venv" / "python"),
                "version": "3.14.3 (main)",
                "implementation": "cpython",
                "package_file": str(self.worktree / "src" / "superbrain" / "__init__.py"),
            }
            return code, json.dumps(info) + "\n", seconds
        if key == "collect":
            return code, "t/test_a.py::test_a\n\n1 test collected in 0.01s\n", seconds
        if key == "pytest" and self.junit is not None:
            junit = Path(next(a for a in argv if a.startswith("--junitxml=")).split("=", 1)[1])
            if isinstance(self.junit, bytes):
                junit.write_bytes(self.junit)
            else:
                junit.write_text(self.junit, encoding="utf-8")
        return code, f"OUT-{key}", seconds

    def _git(self, sub: list[str], seconds: float) -> tuple[int | None, str, float]:
        if sub[:2] == ["worktree", "add"]:
            self.worktree = Path(sub[3])
            (self.worktree / "src" / "superbrain").mkdir(parents=True)
            (self.worktree / "t").mkdir()
            (self.worktree / "t" / "test_a.py").write_text("")
            (self.worktree / "uv.lock").write_text("lock")
            (self.worktree / "pyproject.toml").write_text("cfg")
            return 0, "", seconds
        if sub[:2] == ["worktree", "remove"]:
            if not Path(sub[3]).exists():
                return 128, f"fatal: '{sub[3]}' is not a working tree", seconds
            shutil.rmtree(sub[3])
            return 0, "", seconds
        if sub[:1] == ["rev-parse"]:
            if self.fail_rev_parse:
                return 128, "fatal: not a git repository", seconds
            return 0, "a" * 40 + "\n", seconds
        return 0, "", seconds  # status --porcelain (clean) and ls-files -s


def clean_environment(*args: object, **kwargs: object) -> Any:
    """A clean acceptance environment: these tests judge timing/evidence, the host ACL is judged by the C08 suite."""
    return clean_facts()


def gate_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    runner: ClockRunner,
    *,
    use_clock: bool = False,
    evidence_dir: Path | None = None,
) -> dict[str, Any]:
    monkeypatch.setattr(gate, "run", runner)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gate, "collect_environment", clean_environment)
    if use_clock:
        monkeypatch.setattr(gate, "time", runner.clock)
    kwargs: dict[str, Any] = {} if evidence_dir is None else {"evidence_dir": evidence_dir}
    receipt, _ = gate.run_gate(tmp_path / "repo", "3.14", **kwargs)
    return dict(receipt)


def gate_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    runner: Any,
    *extra: str,
    python: str = "3.14",
) -> tuple[int, str, str]:
    """``scripts/gate.py --python X *extra`` against a fake repository ``tmp_path/repo``; returns (exit, out, err)."""
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    (tmp_path / "wt").mkdir(exist_ok=True)
    monkeypatch.setattr(gate, "run", runner)
    monkeypatch.setattr(gate, "__file__", str(repo / "scripts" / "gate.py"))
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "wt"))
    monkeypatch.setattr(gate, "collect_environment", clean_environment)
    try:
        code = gate.main(["--python", python, *extra])
    except SystemExit as exit_:
        code = exit_.code if isinstance(exit_.code, int) else 2
    out = capsys.readouterr()
    return code, out.out, out.err


GREEN_STEPS: dict[str, tuple[float, float]] = {
    "git": (0.0, 3.0),
    SYNC_KEY: (5.0, 45.0),
    "preflight": (1.0, 2.0),
    "collect": (1.0, 20.0),
    "ruff": (1.0, 10.0),
    "mypy": (1.0, 150.0),
    "lint-imports": (1.0, 10.0),
    "pytest": (1.0, 50.0),
}
JOB_KEYS = ("preflight", "collect", *REQUIRED_PHASES)


def budget_reason(receipt: dict[str, Any], phase: str) -> bool:
    return any(phase in str(r) and any(w in str(r).lower() for w in BUDGET_WORDS) for r in receipt["reasons"])


# --- run_gate: one monotonic deadline from interpreter preflight to the end of pytest ------------------------


def test_run_gate_measures_the_test_job_and_bounds_each_phase_by_the_remaining_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ClockRunner(steps=GREEN_STEPS)
    receipt = gate_run(tmp_path, monkeypatch, runner, use_clock=True)
    calls = {c.key: c for c in runner.calls if c.key != "git"}
    start = calls["preflight"].clock
    caps: dict[str, float] = {**gate.PHASE_TIMEOUTS_S}
    caps |= {k: BUDGET_S for k in ("collect", "pytest")}  # these two may use the whole budget
    timeouts = {k: calls[k].timeout_s for k in caps}
    expected = {k: min(caps[k], BUDGET_S - (calls[k].clock - start)) for k in caps}
    assert timeouts == pytest.approx(expected), f"timeout per phase must be min(cap, remaining): {timeouts}"
    # preflight..pytest spends gap+duration per step, inter-phase gaps included; uv sync and git are outside it
    job = sum(sum(GREEN_STEPS[k]) for k in JOB_KEYS)
    assert job == 248.0
    timing = receipt.get("timing")
    assert isinstance(timing, dict), f"the receipt has no timing section: {sorted(receipt)}"
    assert timing.get("test_job_s") == pytest.approx(job)
    assert timing["setup_s"] >= sum(GREEN_STEPS[SYNC_KEY])
    assert timing["teardown_s"] >= GREEN_STEPS["git"][1]
    assert timing["total_s"] >= timing["setup_s"] + timing["test_job_s"] + timing["teardown_s"]
    assert receipt["accepted"] is True, receipt["reasons"]


@pytest.mark.parametrize("hog", ["collect", "mypy"])
def test_run_gate_starts_no_phase_after_the_budget_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hog: str
) -> None:
    # mypy has its own 300 s cap, so it can only spend the budget after a long collect.
    steps = GREEN_STEPS if hog == "collect" else {**GREEN_STEPS, "collect": (1.0, 1000.0)}
    runner = ClockRunner(steps=steps, hog=hog)
    receipt = gate_run(tmp_path, monkeypatch, runner, use_clock=True)
    later = REQUIRED_PHASES[REQUIRED_PHASES.index(hog) + 1 :] if hog in REQUIRED_PHASES else REQUIRED_PHASES
    started = [k for k in later if k in runner.keys()]
    assert not started, f"phases {started} were started after the {BUDGET_S}s budget was spent"
    assert receipt["accepted"] is False
    missing = [p for p in later if not budget_reason(receipt, p)]
    assert not missing, f"no budget/skip reason names {missing}: {receipt['reasons']}"


@pytest.mark.parametrize(("short_by", "accepted"), [(0.0, False), (0.5, True)])
def test_run_gate_refuses_a_test_job_that_ends_at_the_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, short_by: float, accepted: bool
) -> None:
    runner = ClockRunner(steps={**GREEN_STEPS, "pytest": (0.0, 0.0)}, finish_short={"pytest": short_by})
    receipt = gate_run(tmp_path, monkeypatch, runner, use_clock=True)
    timing = receipt.get("timing")
    assert isinstance(timing, dict) and timing.get("test_job_s") == pytest.approx(BUDGET_S - short_by), timing
    assert receipt["accepted"] is accepted, receipt["reasons"]


# --- locked environment ----------------------------------------------------------------------------------------


def test_run_gate_syncs_and_runs_every_tool_locked_with_the_selected_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ClockRunner()
    receipt = gate_run(tmp_path, monkeypatch, runner)
    assert receipt["accepted"] is True, receipt["reasons"]
    uv_calls = [c.argv for c in runner.calls if c.argv[0] == "uv"]
    assert {tool_key(a) for a in uv_calls} >= {SYNC_KEY, *JOB_KEYS}
    for argv in uv_calls:
        head = argv if argv[1] == "sync" else argv[: argv.index("--python") + 2]
        assert "--locked" in head, f"not locked: {argv}"
        assert head[head.index("--python") + 1] == "3.14", f"not the selected interpreter: {argv}"


def test_locked_drift_is_refused_and_its_output_is_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    drift = "error: The lockfile at `uv.lock` needs to be updated, but `--locked` was provided."
    runner = ClockRunner(codes={SYNC_KEY: 2}, sync_output=drift)
    evidence = tmp_path / "ev"
    receipt = gate_run(tmp_path, monkeypatch, runner, evidence_dir=evidence)
    assert receipt["accepted"] is False
    assert any("uv sync" in str(r) for r in receipt["reasons"]), receipt["reasons"]
    assert not any(k in runner.keys() for k in REQUIRED_PHASES)
    attempt, _, on_disk = load_attempt(evidence)
    assert any(drift.encode() in (attempt / rel).read_bytes() for rel in on_disk["evidence"]["manifest"])


# --- attempt evidence ------------------------------------------------------------------------------------------


def load_attempt(evidence: Path) -> tuple[Path, Path, dict[str, Any]]:
    """The single attempt dir under ``evidence``, its terminal receipt file and that receipt, all checked."""
    attempts = [p for p in evidence.iterdir() if p.is_dir()] if evidence.is_dir() else []
    assert len(attempts) == 1, f"expected one attempt dir under {evidence}, found {attempts}"
    attempt = attempts[0]
    receipts: list[tuple[Path, dict[str, Any]]] = []
    for path in attempt.rglob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and "accepted" in data:
            receipts.append((path, data))
    assert len(receipts) == 1, f"expected one terminal receipt in {attempt}, found {[p for p, _ in receipts]}"
    path, receipt = receipts[0]
    payload = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    assert receipt.get("receipt_digest") == digest_bytes(canonical_json(payload)), "receipt digest mismatch"
    evidence_section = receipt.get("evidence")
    manifest = evidence_section.get("manifest") if isinstance(evidence_section, dict) else None
    assert isinstance(manifest, dict) and manifest, f"no evidence manifest in {sorted(receipt)}"
    for rel, digest in manifest.items():
        artifact = attempt / rel
        assert artifact.resolve().is_relative_to(attempt.resolve()), rel
        assert digest_bytes(artifact.read_bytes()) == digest, f"manifest digest does not match {rel}"
    files = {p.relative_to(attempt).as_posix() for p in attempt.rglob("*") if p.is_file()}
    assert files - {path.relative_to(attempt).as_posix()} == set(manifest), "unlisted or missing artifacts"
    return attempt, path, receipt


def step_bytes(attempt: Path, manifest: dict[str, str], step: dict[str, Any]) -> bytes:
    return b"".join((attempt / v).read_bytes() for v in step.values() if isinstance(v, str) and v in manifest)


def test_attempt_evidence_records_every_step_source_host_and_outcomes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ClockRunner()
    evidence = tmp_path / "ev"
    receipt = gate_run(tmp_path, monkeypatch, runner, evidence_dir=evidence)
    assert receipt["accepted"] is True, receipt["reasons"]
    attempt, _, on_disk = load_attempt(evidence)
    assert runner.worktree is not None and not attempt.resolve().is_relative_to(runner.worktree.resolve())
    manifest = on_disk["evidence"]["manifest"]
    steps = on_disk.get("steps")
    assert isinstance(steps, list) and steps, "no step records"
    for call in runner.calls:
        if call.key == "git":
            continue
        step = next((s for s in steps if isinstance(s, dict) and s.get("command") == call.argv), None)
        assert step is not None, f"no step record for {call.argv}"
        assert STEP_KEYS <= set(step), f"step {call.key} lacks {STEP_KEYS - set(step)}"
        assert step["exit_code"] == 0 and isinstance(step["cwd"], str) and step["cwd"]
        if call.key not in ("preflight", "collect"):
            assert f"OUT-{call.key}".encode() in step_bytes(attempt, manifest, step), f"{call.key} output not kept"
    assert on_disk["start"]["commit"] == "a" * 40 and on_disk["end"] == on_disk["start"]
    assert {"lock_digest", "config_digest", "tracked_digest"} <= set(on_disk["start"])
    assert on_disk["interpreter"]["implementation"] == "cpython" and on_disk["interpreter"]["version"]
    assert platform.node() in json.dumps(on_disk.get("host")), on_disk.get("host")
    assert on_disk.get("outcomes") == {"t/test_a.py::test_a": "passed"}
    assert any((attempt / rel).read_bytes() == JUNIT_XML.encode() for rel in manifest), "raw JUnit not copied"
    assert isinstance(on_disk.get("timing"), dict)


def test_each_run_gets_its_own_attempt_dir_and_a_legacy_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    for _ in range(2):
        code, _, err = gate_cli(tmp_path, monkeypatch, capsys, ClockRunner(), "--evidence-dir", str(evidence))
        assert code == 0, err
    attempts = [p for p in evidence.iterdir() if p.is_dir()]
    assert len(attempts) == 2
    legacy = list((tmp_path / "repo" / ".gate").glob("receipt-" + "a" * 12 + "*.json"))
    assert legacy, "legacy .gate/ receipt named by source was not written"


@pytest.mark.parametrize("junit", [None, b"<testsuites><testcase"], ids=["missing", "unparseable"])
def test_missing_or_unparseable_junit_keeps_a_reason_and_raw_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, junit: bytes | None
) -> None:
    evidence = tmp_path / "ev"
    receipt = gate_run(tmp_path, monkeypatch, ClockRunner(junit=junit), evidence_dir=evidence)
    assert receipt["accepted"] is False
    assert any("junit" in str(r).lower() for r in receipt["reasons"]), receipt["reasons"]
    attempt, _, on_disk = load_attempt(evidence)
    kept = [rel for rel in on_disk["evidence"]["manifest"] if (attempt / rel).read_bytes() == junit]
    assert bool(kept) == (junit is not None), "raw JUnit bytes must be kept exactly when pytest wrote any"


def test_missing_and_unparseable_junit_have_different_reasons(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    found: list[set[str]] = []
    for i, junit in enumerate((None, b"<testsuites><testcase")):
        root = tmp_path / str(i)
        root.mkdir()
        receipt = gate_run(root, monkeypatch, ClockRunner(junit=junit), evidence_dir=root / "ev")
        found.append({str(r) for r in receipt["reasons"] if "junit" in str(r).lower()})
    assert found[0] and found[1] and found[0] != found[1], found


def test_gate_preserves_failed_attempt_after_worktree_disappears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    runner = ClockRunner(vanish_at="mypy")
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence))
    assert code == 1, err
    assert runner.worktree is not None and not runner.worktree.exists()
    attempt, _, on_disk = load_attempt(evidence)
    assert on_disk["end"] is None
    assert on_disk["accepted"] is False and on_disk["reasons"]
    manifest = on_disk["evidence"]["manifest"]
    assert any(b"OUT-ruff" in (attempt / rel).read_bytes() for rel in manifest), "phase output before the loss lost"


@pytest.mark.parametrize("project", ["control", "xpass"])
def test_full_real_pytest_attempt_is_judged_and_its_manifest_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project: str
) -> None:
    from tests.architecture.test_remediation_c06_gate_xpass import (
        CONTROL_PROJECT,
        PROBE,
        PYTHON,
        XPASS_PROJECT,
        RealPytestRunner,
    )

    evidence = tmp_path / "ev"
    evidence.mkdir()
    runner = RealPytestRunner(CONTROL_PROJECT if project == "control" else XPASS_PROJECT)
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence), python=PYTHON)
    attempt, _, on_disk = load_attempt(evidence)
    outcomes = on_disk.get("outcomes")
    assert isinstance(outcomes, dict) and outcomes.get(f"{PROBE}::test_plain") == "passed", outcomes
    junit_kept = [rel for rel in on_disk["evidence"]["manifest"] if b"<testcase" in (attempt / rel).read_bytes()]
    assert junit_kept, "the real JUnit report was not copied into the attempt dir"
    if project == "control":
        assert outcomes[f"{PROBE}::test_expected_failure"] == "xfailed"
        assert code == 0 and on_disk["accepted"] is True, (err, on_disk["reasons"])
    else:  # a non-strict XPASS is never an ordinary pass
        assert outcomes[f"{PROBE}::test_unexpectedly_passes"] in ("xpassed", "failed")
        assert code == 1 and on_disk["accepted"] is False


def test_unreadable_start_identity_still_writes_a_refused_unverified_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    runner = ClockRunner(fail_rev_parse=True)
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence))
    assert code == 1, err
    _, _, on_disk = load_attempt(evidence)
    assert on_disk["start"] is None and on_disk["accepted"] is False
    assert any("source" in str(r) for r in on_disk["reasons"]), on_disk["reasons"]


@pytest.mark.parametrize("when", ["before", "during"])
def test_evidence_write_failure_exits_non_zero_with_a_reason_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], when: str
) -> None:
    evidence = tmp_path / "ev"
    if when == "before":
        evidence.write_text("not a directory")
    else:
        evidence.mkdir()

    def sabotage(key: str) -> None:  # the evidence root turns into a file while pytest runs
        if when == "during" and key == "pytest" and evidence.is_dir():
            shutil.rmtree(evidence)
            evidence.write_text("not a directory")

    runner = ClockRunner(on_call=sabotage)
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence))
    assert code != 0
    assert "unrecognized arguments" not in err, err  # --evidence-dir itself must be understood
    assert "evidence" in err.lower(), err
    if when == "during":
        assert "pytest" in runner.keys(), "the run never reached the sabotaged step"


def test_evidence_dir_must_be_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = ClockRunner()
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", "relative/ev")
    assert code == 2 and "absolute" in err.lower(), err
    assert runner.worktree is None, "a refused input must not start a run"
    absolute = tmp_path / "ev"
    absolute.mkdir()
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, ClockRunner(), "--evidence-dir", str(absolute))
    assert code == 0, err


# --- preflight / collect timeouts ------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["preflight", "collect"])
def test_preflight_and_collect_timeouts_are_refused_as_timeouts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    receipt = gate_run(tmp_path, monkeypatch, ClockRunner(codes={key: None}))
    assert receipt["accepted"] is False
    assert any(key in str(r) and "timed out" in str(r) for r in receipt["reasons"]), receipt["reasons"]


# --- CI workflow -----------------------------------------------------------------------------------------------

CI_FILE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
MATRIX_PY = r"\$\{\{\s*matrix\.python\s*\}\}"


def ci_jobs() -> dict[str, dict[str, Any]]:
    """Parse top-level jobs from .github/workflows/ci.yml using stdlib without external yaml dependency."""
    text = CI_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    job_starts: list[tuple[str, int]] = []
    in_jobs = False
    for i, line in enumerate(lines):
        if line.strip() == "jobs:":
            in_jobs = True
            continue
        if in_jobs:
            m = re.match(r"^  ([a-zA-Z0-9_-]+):\s*$", line)
            if m:
                job_starts.append((m.group(1), i))
            elif line and not line.startswith(" "):
                in_jobs = False

    jobs: dict[str, dict[str, Any]] = {}
    for idx, (name, s_line) in enumerate(job_starts):
        e_line = job_starts[idx + 1][1] if idx + 1 < len(job_starts) else len(lines)
        job_lines = lines[s_line:e_line]
        job_dict: dict[str, Any] = {}
        for line_item in job_lines:
            m_runs = re.match(r"^\s+runs-on:\s*(\S+)", line_item)
            if m_runs:
                job_dict["runs-on"] = m_runs.group(1).strip("'\"")
            m_needs = re.match(r"^\s+needs:\s*\[(.*?)\]", line_item)
            if m_needs:
                job_dict["needs"] = [v.strip().strip("'\"") for v in m_needs.group(1).split(",") if v.strip()]
            elif re.match(r"^\s+needs:\s*(\S+)", line_item):
                m_need = re.match(r"^\s+needs:\s*(\S+)", line_item)
                if m_need:
                    job_dict["needs"] = [m_need.group(1).strip("'\"")]
            m_if = re.match(r"^\s+if:\s*(.*)$", line_item)
            if m_if and "if" not in job_dict:
                job_dict["if"] = m_if.group(1).strip()
        jobs[name] = job_dict
    return jobs


def ci_steps(job: str | None = None) -> list[str]:
    """Each step of a job as raw text (the ``- `` items directly under ``steps:``).

    If ``job`` is None, defaults to the Ubuntu worker job.
    """
    target_job = job if job is not None else "gate-ubuntu-worker"
    text = CI_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    job_starts: list[tuple[str, int]] = []
    in_jobs = False
    for i, line in enumerate(lines):
        if line.strip() == "jobs:":
            in_jobs = True
            continue
        if in_jobs:
            m = re.match(r"^  ([a-zA-Z0-9_-]+):\s*$", line)
            if m:
                job_starts.append((m.group(1), i))
            elif line and not line.startswith(" "):
                in_jobs = False

    idx = next((i for i, (name, _) in enumerate(job_starts) if name == target_job), None)
    if idx is None:
        raise KeyError(f"Job {target_job!r} not found in {CI_FILE}; known jobs: {[n for n, _ in job_starts]}")
    s_line = job_starts[idx][1]
    e_line = job_starts[idx + 1][1] if idx + 1 < len(job_starts) else len(lines)

    job_lines = lines[s_line:e_line]
    at = next((i for i, line_item in enumerate(job_lines) if line_item.strip() == "steps:"), None)
    if at is None:
        return []
    items = [i for i in range(at + 1, len(job_lines)) if job_lines[i].lstrip().startswith("- ")]
    if not items:
        return []
    indent = len(job_lines[items[0]]) - len(job_lines[items[0]].lstrip())
    starts = [i for i in items if len(job_lines[i]) - len(job_lines[i].lstrip()) == indent]
    ends = [*starts[1:], len(job_lines)]
    return ["\n".join(job_lines[s:e]) for s, e in zip(starts, ends, strict=True)]


def ci_matrix_list(name: str, job: str = "gate-ubuntu-worker") -> list[str]:
    text = CI_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    job_starts: list[tuple[str, int]] = []
    in_jobs = False
    for i, line in enumerate(lines):
        if line.strip() == "jobs:":
            in_jobs = True
            continue
        if in_jobs:
            m = re.match(r"^  ([a-zA-Z0-9_-]+):\s*$", line)
            if m:
                job_starts.append((m.group(1), i))
            elif line and not line.startswith(" "):
                in_jobs = False

    idx = next((i for i, (n, _) in enumerate(job_starts) if n == job), None)
    if idx is None:
        raise KeyError(f"Job {job!r} not found in {CI_FILE}")
    s_line = job_starts[idx][1]
    e_line = job_starts[idx + 1][1] if idx + 1 < len(job_starts) else len(lines)
    job_text = "\n".join(lines[s_line:e_line])
    match = re.search(rf"^\s*{name}:\s*\[(.*?)\]", job_text, re.M)
    assert match, f"matrix.{name} is not an inline list in job {job}"
    return [v.strip().strip("'\"") for v in match.group(1).split(",")]


def test_ci_three_jobs_workflow_contract() -> None:
    """CI workflow: partitioned workers plus an aggregate for Ubuntu, for Windows and for macOS."""
    jobs = ci_jobs()
    expected_jobs = {
        "gate-ubuntu-worker",
        "gate-ubuntu-aggregate",
        "gate-windows-worker",
        "gate-windows-aggregate",
        "gate-macos-worker",
        "gate-macos-aggregate",
    }
    assert set(jobs.keys()) == expected_jobs, f"Expected jobs {expected_jobs}, found {set(jobs.keys())}"

    # 1. POSIX partitioned workers and aggregates
    # Owner decision 2026-11-28: macOS moved to its own partitioned workers (serial deadline phase, 300 s budget).
    # Owner decision 2026-12-21 (SP4 closure, first hosted run over budget): Ubuntu moved to two partitioned workers
    # plus an aggregate, and macOS to three.
    posix_workers = (("ubuntu", "ubuntu-latest", ["0", "1"]), ("macos", "macos-latest", ["0", "1", "2"]))
    for os_name, job_os, parts in posix_workers:
        assert jobs[f"gate-{os_name}-worker"].get("runs-on") == job_os
        assert ci_matrix_list("partition", f"gate-{os_name}-worker") == parts
        assert ci_matrix_list("python", f"gate-{os_name}-worker") == ["3.11", "3.14"]
        m_worker = next(s for s in ci_steps(f"gate-{os_name}-worker") if "scripts/gate.py" in s)
        locked_gate = rf"uv run --locked --python {MATRIX_PY} python scripts/gate\.py --python {MATRIX_PY}"
        assert re.search(locked_gate, m_worker), m_worker
        assert f"--partition ${{{{ matrix.partition }}}}/{len(parts)}" in m_worker, m_worker
        assert "--evidence-dir" in m_worker and "runner.temp" in m_worker
        m_agg_job = jobs[f"gate-{os_name}-aggregate"]
        assert m_agg_job.get("runs-on") == job_os and "always()" in str(m_agg_job.get("if", ""))
        assert ci_matrix_list("python", f"gate-{os_name}-aggregate") == ["3.11", "3.14"]
        m_agg_steps = ci_steps(f"gate-{os_name}-aggregate")
        m_agg = next(s for s in m_agg_steps if "scripts/gate.py aggregate" in s)
        assert f"--partition-count {len(parts)}" in m_agg, m_agg
        m_downloads = [s for s in m_agg_steps if "download-artifact" in s and f"gate-worker-{os_name}-" in s]
        assert len(m_downloads) == len(parts)
        named = [
            str(n)
            for n in range(100)
            for s in m_downloads
            if _ci_line(s, "name", f"gate-worker-{os_name}-${{{{ matrix.python }}}}-part-{n}")
        ]
        assert named == parts, named
        m_bench = next(i for i, s in enumerate(m_agg_steps) if "tests.integration.test_kernel_performance" in s)
        assert m_bench > m_agg_steps.index(m_agg)

    # 2. Windows partitioned worker job
    worker_job = jobs["gate-windows-worker"]
    assert worker_job.get("runs-on") == "windows-2022"
    assert ci_matrix_list("python", "gate-windows-worker") == ["3.11", "3.14"]
    # Owner decision 2026-11-26 (I4 handoff section C) set four hosted Windows workers; owner decision 2026-11-28
    # (SP2-5 integration, serial deadline phase) raised it to six so each cell stays under the 300 s budget; owner
    # decision 2026-12-20 (SP4 G1, measured host_profile weight) raised it to seven for the same budget; owner decision
    # 2026-12-21 (SP4 closure, first hosted run over budget on windows-2022) raised it to nine, and the
    # owner decision of 2026-12-21 after the second hosted run (289-290 s on two 3.11 cells) raised it to eleven.
    assert ci_matrix_list("partition", "gate-windows-worker") == [str(i) for i in range(11)]
    worker_steps = ci_steps("gate-windows-worker")
    w_gate_at = next((i for i, s in enumerate(worker_steps) if "scripts/gate.py" in s), None)
    assert w_gate_at is not None
    w_step = worker_steps[w_gate_at]
    assert "--partition ${{ matrix.partition }}/11" in w_step, w_step
    w_uploads = [s for s in worker_steps if "upload-artifact" in s]
    assert any("gate-worker-windows-" in s and "if: always()" in s for s in w_uploads), (
        "Windows worker must upload partition evidence artifact unconditionally"
    )

    # 3. Windows aggregate job
    agg_job = jobs["gate-windows-aggregate"]
    assert agg_job.get("runs-on") == "windows-2022"
    assert agg_job.get("needs") == ["gate-windows-worker"] or agg_job.get("needs") == "gate-windows-worker"
    assert "always()" in str(agg_job.get("if", ""))
    assert ci_matrix_list("python", "gate-windows-aggregate") == ["3.11", "3.14"]
    agg_steps = ci_steps("gate-windows-aggregate")
    agg_at = next((i for i, s in enumerate(agg_steps) if "scripts/gate.py aggregate" in s), None)
    assert agg_at is not None
    agg_step = agg_steps[agg_at]
    assert "--partition-count 11" in agg_step, agg_step
    worker_downloads = [s for s in agg_steps if "download-artifact" in s and "gate-worker-windows-" in s]
    parts = [
        str(n)
        for n in range(100)
        for s in worker_downloads
        if _ci_line(s, "name", f"gate-worker-windows-${{{{ matrix.python }}}}-part-{n}")
        and _ci_line(s, "path", f"${{{{ runner.temp }}}}/agg-workers-${{{{ matrix.python }}}}/part-{n}")
    ]
    assert parts == [str(i) for i in range(11)] and len(worker_downloads) == 11, (
        f"aggregate must download exactly the eleven worker partitions: parts={parts}, steps={len(worker_downloads)}"
    )
    agg_bench_at = next((i for i, s in enumerate(agg_steps) if "tests.integration.test_kernel_performance" in s), None)
    assert agg_bench_at is not None and agg_bench_at > agg_at
    agg_uploads = [s for s in agg_steps if "upload-artifact" in s]
    assert any(".gate/" in s for s in agg_uploads), "Aggregate job must upload .gate/ receipt"
    assert any("gate-evidence" in s for s in agg_uploads), "Aggregate job must upload gate-evidence"


# Canonical gate jobs (owner decisions 2026-12-21: Ubuntu 2, Windows 11, macOS 3 partitions), kept in ci_gate_jobs.txt.
# Every platform's worker and aggregate job must equal them once the placeholders are filled and full-line comments
# and blank lines are dropped, so a disabled, soft-failing, redirected or reordered step anywhere fails the contract.
_CI_GATE_JOBS_FILE = Path(__file__).with_name("ci_gate_jobs.txt")


def _ci_template(section: str) -> str:
    """One section of ci_gate_jobs.txt (the canonical gate jobs), without its header line."""
    text = _CI_GATE_JOBS_FILE.read_text(encoding="utf-8")
    sections = re.split(r"^=== (\w+) ===\n", text, flags=re.M)
    found = dict(zip(sections[1::2], sections[2::2], strict=True))
    assert set(found) == {"header", "worker", "aggregate", "download", "windows_m1"}, sorted(found)
    return found[section]

_CI_PLATFORMS = (("ubuntu", "ubuntu-latest", 2), ("windows", "windows-2022", 11), ("macos", "macos-latest", 3))
_CI_CELL_GUARD = (
    "(github.head_ref != 'sp2-5-integration' || github.event.pull_request.head.repo.full_name != github.repository)"
)
# Owner decision 2026-12-22 (Windows first): pull requests skip the macOS cells. They run on every push the workflow
# listens to (main included) and on a manual workflow_dispatch run.
_CI_MACOS_GUARD = "(github.event_name != 'pull_request')"
_CI_GUARDS = {"ubuntu": _CI_CELL_GUARD, "windows": _CI_CELL_GUARD, "macos": _CI_MACOS_GUARD}


def _ci_significant(text: str) -> list[str]:
    """Lines that carry meaning, for comparison with the canonical jobs.

    Lines are split on ``\\n`` only, and only the ASCII space counts as YAML indentation or padding. On YAML structure
    lines, blank lines, full-line ``#`` comments and trailing spaces carry no meaning and are dropped. Inside a block
    scalar (``run: |`` and the like) every character can matter to the shell, so its lines are kept verbatim (only
    space-only lines at the block's end are dropped, as YAML clips them). Any other whitespace survives into the
    comparison, and the jobs-section test also requires that section to be printable ASCII.
    """
    out: list[str] = []
    block_indent: int | None = None  # indentation of the key that opened the current block scalar
    pending_blank: list[str] = []
    for line in text.split("\n"):
        body = line.lstrip(" ")
        indent = len(line) - len(body)
        blank = not line.strip(" ")
        if block_indent is not None:
            if blank:
                pending_blank.append(line)
                continue
            if indent > block_indent:
                out.extend(pending_blank)
                pending_blank = []
                out.append(line)
                continue
            block_indent, pending_blank = None, []
        if blank or body.startswith("#"):
            continue
        out.append(line.rstrip(" "))
        if re.search(r":[ ]*[|>][-+0-9]*[ ]*$", line):
            block_indent = indent
    return out


def _ci_job_text(job: str) -> str:
    lines = CI_FILE.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"  {job}:")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^  [A-Za-z0-9_-]+:\s*$", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def _ci_render(template: str, os_name: str, runs_on: str, count: int) -> str:
    downloads = "".join(_ci_template("download").replace("@P@", str(i)) for i in range(count))
    parts = "[" + ", ".join(f'"{i}"' for i in range(count)) + "]"
    guard = _CI_GUARDS[os_name]
    for key, value in (("@DOWNLOADS@", downloads), ("@PARTS@", parts), ("@N@", str(count)), ("@GUARD@", guard)):
        template = template.replace(key, value)
    return template.replace("@OS@", os_name).replace("@RUNS@", runs_on)


@pytest.mark.parametrize(("os_name", "runs_on", "count"), _CI_PLATFORMS)
def test_ci_gate_jobs_equal_the_canonical_contract(os_name: str, runs_on: str, count: int) -> None:
    """Structured contract: each gate job is exactly the canonical job for its platform (comments aside)."""
    pairs = (
        (_ci_template("worker"), f"gate-{os_name}-worker"),
        (_ci_template("aggregate"), f"gate-{os_name}-aggregate"),
    )
    for template, job in pairs:
        expected = _ci_significant(_ci_render(template, os_name, runs_on, count))
        actual = _ci_significant(_ci_job_text(job))
        assert actual == expected, "\n".join(difflib.unified_diff(expected, actual, "canonical", job, lineterm=""))


def test_windows_m1_workflow_is_canonical() -> None:
    """The whole Windows M1 workflow (triggers, permissions, its external SEAL digest, every step) is canonical."""
    text = (CI_FILE.parent / "windows-m1.yml").read_text(encoding="utf-8")
    odd = sorted({f"U+{ord(c):04X}" for c in text if not (c == "\n" or " " <= c <= "~")})
    assert not odd, f"windows-m1.yml must be printable ASCII; found {odd}"
    expected = _ci_significant(_ci_template("windows_m1"))
    actual = _ci_significant(text)
    diff = difflib.unified_diff(expected, actual, "canonical", "windows-m1.yml", lineterm="")
    assert actual == expected, "\n".join(diff)
    assert "      SEAL: ${{ vars.SP2_M1_TEST_SEAL_SHA256 }}" in expected


def test_ci_jobs_section_is_exactly_the_six_canonical_gate_jobs() -> None:
    """The whole ``jobs:`` section, from its first line to the end of the file, is the six canonical jobs in order.

    Nothing may precede, follow or sit between them, whatever its key spelling (quoted, commented, flow style), and
    the header before ``jobs:`` (triggers, workflow env, the external seal digest) equals the canonical header.
    """
    text = CI_FILE.read_text(encoding="utf-8")
    head, sep, body = text.partition("\njobs:\n")
    odd = sorted({f"U+{ord(c):04X}" for c in text if not (c == "\n" or " " <= c <= "~")})
    assert not odd, f"the workflow must be printable ASCII; found {odd}"
    assert sep and "\njobs:" not in body, "exactly one top-level jobs: section"
    top_level = [line.split(":", 1)[0] for line in head.splitlines() if line and not line.startswith((" ", "#"))]
    assert top_level == ["name", "on", "env"], f"top-level keys before jobs: {top_level}"
    # The header (triggers, workflow env and the externally supplied seal digest) is canonical too.
    expected_head = _ci_significant(_ci_template("header"))
    actual_head = _ci_significant(head)
    assert actual_head == expected_head, "\n".join(
        difflib.unified_diff(expected_head, actual_head, "canonical", "header", lineterm="")
    )
    assert "  T9_TEST_SEAL_R19_SHA256: ${{ vars.T9_TEST_SEAL_R19_SHA256 }}" in expected_head
    assert all(not line or line.startswith((" ", "#")) for line in body.splitlines()), "jobs: must be the last key"
    expected = [
        line
        for os_name, runs_on, count in _CI_PLATFORMS
        for kind in ("worker", "aggregate")
        for line in _ci_significant(_ci_render(_ci_template(kind), os_name, runs_on, count))
    ]
    actual = _ci_significant(body)
    assert actual == expected, "\n".join(difflib.unified_diff(expected, actual, "canonical", "jobs:", lineterm=""))


def _ci_job_block(job: str, key: str) -> list[str]:
    """The stripped lines of a job's top-level ``key:`` block (e.g. strategy), excluding the key line itself."""
    lines = CI_FILE.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"  {job}:")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^  [A-Za-z0-9_-]+:\s*$", lines[i])), len(lines))
    head = next(i for i in range(start, end) if lines[i] == f"    {key}:")
    block = []
    for line in lines[head + 1 : end]:
        if line.strip() and not line.startswith("      "):
            break
        if line.strip() and not line.lstrip().startswith("#"):
            block.append(line.strip())
    return block


def _ci_line(step: str, key: str, value: str) -> bool:
    return re.search(rf"^\s+{re.escape(key)}:\s*{re.escape(value)}\s*$", step, re.M) is not None


@pytest.mark.parametrize(
    ("os_name", "runs_on", "count"),
    [("ubuntu", "ubuntu-latest", 2), ("windows", "windows-2022", 11), ("macos", "macos-latest", 3)],
)
def test_ci_worker_aggregate_wiring_is_exact_on_every_platform(os_name: str, runs_on: str, count: int) -> None:
    """Each aggregate depends on its own workers and downloads exactly their artifacts, one per partition and path."""
    jobs = ci_jobs()
    worker_name, agg_name = f"gate-{os_name}-worker", f"gate-{os_name}-aggregate"
    worker, agg = jobs[worker_name], jobs[agg_name]
    assert worker.get("runs-on") == runs_on and agg.get("runs-on") == runs_on
    assert worker.get("if") == _CI_GUARDS[os_name], worker.get("if")
    assert agg.get("needs") == [worker_name], agg.get("needs")
    assert agg.get("if") == f"always() && {_CI_GUARDS[os_name]}", agg.get("if")
    parts = [str(i) for i in range(count)]
    assert ci_matrix_list("partition", worker_name) == parts
    assert ci_matrix_list("python", worker_name) == ["3.11", "3.14"] == ci_matrix_list("python", agg_name)

    py, part = "${{ matrix.python }}", "${{ matrix.partition }}"
    worker_steps = ci_steps(worker_name)
    gate_step = next(s for s in worker_steps if "scripts/gate.py" in s)
    assert f"--python {py} --partition {part}/{count} --evidence-dir" in gate_step, gate_step
    uploads = [s for s in worker_steps if "upload-artifact" in s and f"gate-worker-{os_name}-" in s]
    assert len(uploads) == 1, uploads
    assert _ci_line(uploads[0], "name", f"gate-worker-{os_name}-{py}-part-{part}"), uploads[0]
    assert _ci_line(uploads[0], "path", "${{ runner.temp }}/gate-evidence"), uploads[0]
    assert _ci_line(uploads[0], "if", "always()"), uploads[0]

    agg_steps = ci_steps(agg_name)
    downloads = [s for s in agg_steps if "download-artifact" in s]
    assert len(downloads) == count, downloads
    for n in parts:
        matching = [
            s
            for s in downloads
            if _ci_line(s, "name", f"gate-worker-{os_name}-{py}-part-{n}")
            and _ci_line(s, "path", f"${{{{ runner.temp }}}}/agg-workers-{py}/part-{n}")
        ]
        assert len(matching) == 1, (n, downloads)
    agg_step = next(s for s in agg_steps if "scripts/gate.py aggregate" in s)
    assert f'workers="${{{{ runner.temp }}}}/agg-workers-{py}"' in agg_step, agg_step

    # Every cell runs, and every acceptance step runs in it: the matrix is exactly the declared one (no include/
    # exclude), only uploads and the after-seal check carry a condition (always()), only downloads may soft-fail
    # (the aggregate itself refuses a missing partition), and each evidence dir is assigned once and uploaded.
    for job_name, matrix_lines in (
        (worker_name, ['python: ["3.11", "3.14"]', f"partition: {json.dumps(parts)}".replace("'", '"')]),
        (agg_name, ['python: ["3.11", "3.14"]']),
    ):
        strategy = _ci_job_block(job_name, "strategy")
        assert strategy == ["fail-fast: false", "matrix:", *matrix_lines], (job_name, strategy)
        for step in ci_steps(job_name):
            name = re.search(r"^\s*-\s*name:\s*(.+)$", step, re.M)
            label = name.group(1).strip() if name else step
            conditions = re.findall(r"^\s+if:\s*(.*?)\s*$", step, re.M)
            soft = re.findall(r"^\s+continue-on-error:\s*(.*?)\s*$", step, re.M)
            may_be_conditional = label.startswith(("Upload ", "Verify sealed test oracle after"))
            assert conditions == (["always()"] if may_be_conditional else []), (job_name, label, conditions)
            assert soft == (["true"] if label.startswith("Download worker partition") else []), (job_name, label)
    for steps, step in ((worker_steps, gate_step), (agg_steps, agg_step)):
        assert re.findall(r"^\s+ev=.*$", step, re.M) == ['          ev="${{ runner.temp }}/gate-evidence"'], step
        assert step.count('--evidence-dir "$ev"') == 1, step
        assert sum("${{ runner.temp }}/gate-evidence" in s and "upload-artifact" in s for s in steps) == 1
    assert (
        f'--python {py} --partition-count {count} --workers-dir "$workers" --expected-commit "${{{{ github.sha }}}}"'
        in agg_step
    ), agg_step


@pytest.mark.parametrize("os_name", ["ubuntu", "windows", "macos"])
def test_ci_runs_the_locked_gate_with_evidence_and_uploads_it_always(os_name: str) -> None:
    steps = ci_steps(f"gate-{os_name}-worker")
    gate_at = next((i for i, s in enumerate(steps) if "scripts/gate.py" in s), None)
    assert gate_at is not None
    step = steps[gate_at]
    assert re.search(rf"uv run --locked --python {MATRIX_PY} python scripts/gate\.py --python {MATRIX_PY}", step), step
    assert "--evidence-dir" in step and "runner.temp" in step, step
    assert re.search(r"mkdir|New-Item", step), "the evidence dir is not created"
    assert re.search(r"2>(?!&)\s*\S", step) and re.search(r"(?<![0-9&>])>(?!&)\s*\S", step), "stdout/stderr not saved"
    assert re.search(r"(>|Out-File|Set-Content|tee)[^\n]*exit", step, re.I), "the outer exit code is not saved"
    assert re.search(r"^\s*exit\s+\S", step, re.M), "the saved exit code is not returned"
    uploads = [s for s in steps if "upload-artifact" in s]
    assert uploads and all(re.search(r"if:\s*always\(\)", s) for s in uploads), uploads
    assert any("runner.temp" in s and "gate-evidence" in s for s in uploads), uploads
    agg_steps = ci_steps(f"gate-{os_name}-aggregate")
    agg_at = next((i for i, s in enumerate(agg_steps) if "scripts/gate.py aggregate" in s), None)
    assert agg_at is not None
    agg_uploads = [s for s in agg_steps if "upload-artifact" in s]
    assert agg_uploads and all(re.search(r"if:\s*always\(\)", s) for s in agg_uploads), agg_uploads
    assert any(".gate/" in s for s in agg_uploads), agg_uploads
    bench_at = next((i for i, s in enumerate(agg_steps) if "tests.integration.test_kernel_performance" in s), None)
    assert bench_at is not None and bench_at > agg_at, "no benchmark step after the aggregate"
    bench = agg_steps[bench_at]
    assert re.search(r"python -m tests\.integration\.test_kernel_performance --evidence-dir", bench), bench
    assert "--locked" in bench and not re.search(r"always\(\)|failure\(\)|cancelled\(\)", bench), bench


# =========================================================================================================
# T8.5 review round 1 (review-8.5.md, R85-01..R85-05)
#
# * R85-01: once an attempt dir exists, every way out of the gate ends with exactly one terminal receipt, refused
#   with a reason, and exit 1 (exit 2 is only for input refused before anything ran). A step that started and then
#   failed (its kill failed, its runner raised mid-step) is never reported as "could not start".
# * R85-02: every receipt written (attempt or legacy ``.gate/``) carries a ``receipt_digest`` of its own payload.
# * R85-03: only a measured number (int/float, not bool) can be the test-job time.
# * R85-04: one artifact that cannot be written refuses the attempt with a reason naming it, while the attempt dir
#   and the terminal receipt stay writable.
# * R85-05: the outcome keys must be exactly the JUnit IDs, even when the counts agree.
# =========================================================================================================

NOT_STARTED_WORDS = ("could not start", "not started")
NOTHING_RAN_WORDS = ("nothing ran", "could not be prepared")


def cli_or_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], runner: Any, evidence: Path
) -> tuple[int, str, str]:
    """``gate_cli`` with an evidence dir; an exception escaping ``main`` is itself the failure under test."""
    try:
        return gate_cli(tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence))
    except Exception as err:  # noqa: BLE001 - the oracle: nothing may escape once the attempt dir exists
        receipts = list(evidence.rglob("receipt.json"))
        pytest.fail(f"{type(err).__name__} escaped the gate: {err}; terminal receipts: {receipts}")


def assert_refused_attempt(code: int, err: str, evidence: Path) -> dict[str, Any]:
    assert code == 1, f"exit {code}, expected 1 (attempted, refused); stderr:\n{err}"
    assert not any(w in err for w in NOTHING_RAN_WORDS), f"stderr claims nothing ran:\n{err}"
    _, _, receipt = load_attempt(evidence)  # exactly one terminal receipt, digest and manifest checked
    assert receipt["accepted"] is False
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and reasons and all(isinstance(r, str) and r for r in reasons), reasons
    return receipt


class TimedOutProcess:
    """A ``Popen`` stand-in that exceeds its timeout once, then returns its output after the kill attempt."""

    pid = 4242
    returncode = None

    def __init__(self, output: str = "OUT-killed") -> None:
        self.output = output
        self.calls = 0

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        self.calls += 1
        if self.calls == 1:
            raise subprocess.TimeoutExpired("cmd", timeout or 0)
        return self.output, ""

    def kill(self) -> None:
        pass


def test_junit_read_error_after_pytest_still_ends_with_a_refused_terminal_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    real = Path.read_bytes

    def locked(self: Path) -> bytes:  # the temp JUnit report is locked (AV/indexer) after pytest wrote it
        if self.name.endswith("-junit.xml"):
            raise PermissionError(13, "locked by another process", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    runner = ClockRunner()
    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, runner, evidence)
    monkeypatch.undo()
    assert "pytest" in runner.keys(), "the run never reached pytest"
    receipt = assert_refused_attempt(code, err, evidence)
    assert any("junit" in r.lower() for r in receipt["reasons"]), receipt["reasons"]


@pytest.mark.parametrize(
    "raised",
    [subprocess.TimeoutExpired(["taskkill"], 60), RuntimeError("unexpected runner failure")],
    ids=["kill-helper-timeout", "unexpected-exception"],
)
def test_runner_exception_mid_step_still_ends_with_a_refused_terminal_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], raised: Exception
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    base = ClockRunner()

    def runner(cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        if tool_key(list(cmd)) == "mypy":
            base.calls.append(Call("mypy", list(cmd), Path(cwd), timeout_s, base.clock.now))
            raise raised
        return base(cmd, cwd=cwd, timeout_s=timeout_s)

    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, runner, evidence)
    receipt = assert_refused_attempt(code, err, evidence)
    named = [r for r in receipt["reasons"] if "mypy" in r]
    assert named, f"no reason names the failed step: {receipt['reasons']}"
    if isinstance(raised, subprocess.TimeoutExpired):  # the step had started; only its kill hung
        assert not any(w in r for r in named for w in NOT_STARTED_WORDS), named


@pytest.mark.parametrize(
    "kill_error",
    [PermissionError(1, "Operation not permitted"), subprocess.TimeoutExpired(["taskkill"], 60)],
    ids=["oserror", "kill-timeout"],
)
def test_run_reports_a_timeout_when_killing_the_timed_out_process_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kill_error: Exception
) -> None:
    def failing_kill(proc: Any) -> None:
        raise kill_error

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: TimedOutProcess())
    monkeypatch.setattr(gate, "_kill_tree", failing_kill)
    monkeypatch.setattr(gate, "KILL_GRACE_S", 0.01)
    try:
        exit_code, output, _ = gate.run(["x"], cwd=tmp_path, timeout_s=0.01)
    except Exception as err:  # noqa: BLE001 - the oracle: a failed kill must not escape run()
        pytest.fail(f"{type(err).__name__} escaped run() after the timeout: {err}")
    assert exit_code is None, "a process that exceeded its timeout is a timeout, whatever the kill did"
    assert isinstance(output, str)


def test_failed_kill_of_a_started_phase_is_not_reported_as_could_not_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_kill(proc: Any) -> None:
        raise PermissionError(1, "Operation not permitted")

    real_run = gate.run
    base = ClockRunner()

    def runner(cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        if tool_key(list(cmd)) == "pytest":  # the real run() on a process that times out and cannot be killed
            base.calls.append(Call("pytest", list(cmd), Path(cwd), timeout_s, base.clock.now))
            return real_run(cmd, cwd=cwd, timeout_s=timeout_s)
        return base(cmd, cwd=cwd, timeout_s=timeout_s)

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: TimedOutProcess("OUT-pytest-killed"))
    monkeypatch.setattr(gate, "_kill_tree", failing_kill)
    monkeypatch.setattr(gate, "KILL_GRACE_S", 0.01)
    evidence = tmp_path / "ev"
    evidence.mkdir()
    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, runner, evidence)
    receipt = assert_refused_attempt(code, err, evidence)
    named = [r for r in receipt["reasons"] if "pytest" in r and "junit" not in r.lower()]
    assert named, f"no reason names the timed-out pytest phase: {receipt['reasons']}"
    assert not any(w in r for r in named for w in NOT_STARTED_WORDS), named
    pytest_steps = [s for s in receipt["steps"] if isinstance(s, dict) and s.get("name") == "pytest"]
    assert len(pytest_steps) == 1 and pytest_steps[0]["pid"] == TimedOutProcess.pid, pytest_steps  # it did start
    assert pytest_steps[0]["exit_code"] is None, pytest_steps


def test_legacy_receipt_digest_matches_its_payload_after_the_terminal_receipt_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    real = os.replace

    def failing(src: Any, dst: Any) -> None:
        if Path(dst).name == "receipt.json":
            raise PermissionError(13, "denied", str(dst))
        real(src, dst)

    monkeypatch.setattr(os, "replace", failing)  # gate.py calls os.replace
    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, ClockRunner(), evidence)
    assert code == 1, err
    (legacy,) = (tmp_path / "repo" / ".gate").glob("receipt-*.json")
    data = json.loads(legacy.read_text(encoding="utf-8"))
    payload = {k: v for k, v in data.items() if k != "receipt_digest"}
    assert data["receipt_digest"] == digest_bytes(canonical_json(payload)), "legacy receipt digest is stale"
    assert data["accepted"] is False
    assert any("receipt" in str(r).lower() for r in data["reasons"]), data["reasons"]


@pytest.mark.parametrize("value", [True, False], ids=["true", "false"])
def test_gate_refuses_a_bool_test_job_time_with_a_reason(value: bool) -> None:
    receipt = build_receipt(**ok(test_job_seconds=value))
    assert receipt["accepted"] is False, "a bool is not a measured time"
    reasons = receipt["reasons"]
    assert isinstance(reasons, list) and reasons and all(isinstance(r, str) and r for r in reasons)


def _step_log(name: str) -> Callable[[Path], bool]:
    return lambda p: p.parent.name == "steps" and p.name.endswith(f"-{name}.log")


def _named(name: str) -> Callable[[Path], bool]:
    return lambda p: p.name == name


@pytest.mark.parametrize(
    ("artifact", "matches"),
    [
        (None, None),
        ("ruff.log", _step_log("ruff")),
        ("junit.xml", _named("junit.xml")),
        ("source.json", _named("source.json")),
    ],
    ids=["control", "step-log", "junit-copy", "source"],
)
def test_one_artifact_write_failure_is_refused_with_a_reason_naming_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    artifact: str | None,
    matches: Callable[[Path], bool] | None,
) -> None:
    """Only that artifact fails (no space); the attempt dir and the terminal receipt stay writable."""
    evidence = tmp_path / "ev"
    evidence.mkdir()
    real = Path.write_bytes
    hit: list[Path] = []

    def no_space(self: Path, data: Any) -> int:
        if matches is not None and self.is_relative_to(evidence) and matches(self):
            hit.append(self)
            raise OSError(28, "No space left on device", str(self))
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", no_space)
    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, ClockRunner(), evidence)
    monkeypatch.undo()
    if artifact is None:  # positive twin: the same run with every write succeeding is accepted
        assert code == 0, err
        _, _, receipt = load_attempt(evidence)
        assert receipt["accepted"] is True, receipt["reasons"]
        return
    assert hit, f"the run never tried to write {artifact}"
    receipt = assert_refused_attempt(code, err, evidence)
    assert any(artifact in r for r in receipt["reasons"]), receipt["reasons"]
    assert artifact in err, err


def test_outcome_key_swapped_for_an_unknown_id_with_equal_counts_is_not_accepted() -> None:
    receipt = build_receipt(**ok(junit_outcomes={"a": "passed", "x": "passed"}))
    assert receipt["accepted"] is False
    assert receipt["reasons"], "a refusal carries a reason"


@pytest.mark.parametrize(
    ("key", "label", "skipped"),
    [
        ("preflight", "interpreter preflight", ("collect", *REQUIRED_PHASES)),
        ("collect", "pytest --collect-only", REQUIRED_PHASES),
        ("mypy", "phase mypy", ("lint-imports", "pytest")),
    ],
)
@pytest.mark.parametrize(
    "raised",
    [subprocess.TimeoutExpired(["taskkill"], 60), RuntimeError("unexpected runner failure")],
    ids=["kill-helper-timeout", "unexpected-exception"],
)
def test_started_runner_exception_keeps_its_step_and_reasons_for_every_later_step(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str,
    label: str,
    skipped: tuple[str, ...],
    raised: Exception,
) -> None:
    base = ClockRunner()
    evidence = tmp_path / "ev"
    evidence.mkdir()

    def runner(cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        if tool_key(list(cmd)) == key:
            base.calls.append(Call(key, list(cmd), cwd, timeout_s, base.clock.now))
            raise raised
        return base(cmd, cwd=cwd, timeout_s=timeout_s)

    code, _, err = cli_or_fail(tmp_path, monkeypatch, capsys, runner, evidence)
    receipt = assert_refused_attempt(code, err, evidence)
    (call,) = [call for call in base.calls if call.key == key]
    records = [step for step in receipt["steps"] if step["name"] == key]
    assert len(records) == 1, f"started {key} did not leave exactly one step: {records}"
    (record,) = records
    assert record["command"] == call.argv and record["cwd"] == str(call.cwd)
    assert record["exit_code"] is None
    assert record["error"].startswith(f"failed while running: {type(raised).__name__}")
    assert record["output"] in receipt["evidence"]["manifest"]
    assert any(reason.startswith(f"{label} failed while running") for reason in receipt["reasons"])
    recorded_names = {step["name"] for step in receipt["steps"]}
    assert not (set(skipped) & recorded_names)
    for name in skipped:
        step_label = "pytest --collect-only" if name == "collect" else f"phase {name}"
        assert any(reason.startswith(f"{step_label} not started") for reason in receipt["reasons"]), name


# --- T8.5s: split by file, run concurrently, bind the raw reports to the unchanged inventory --------------------

SHARD_FILES = ("t/test_a.py", "t/test_b.py")
SHARD_IDS = {
    "t/test_a.py": ("t/test_a.py::test_a", "t/test_a.py::test_param[with::colon]"),
    "t/test_b.py": ("t/test_b.py::test_b",),
}
ALL_SHARD_IDS = [node for nodes in SHARD_IDS.values() for node in nodes]


@pytest.mark.parametrize("shards", [-1, 1, 2, 4, 20])
def test_shard_file_partition_is_complete_disjoint_and_deterministic(shards: int) -> None:
    inventory = [*ALL_SHARD_IDS, "t/nested/test_c.py::TestClass::test_case", "tests/test_d.py::test_d"]
    files = {node.split("::", 1)[0] for node in inventory}
    partition = getattr(gate, "shard_files", None)
    assert callable(partition), "gate has no deterministic file partition"
    groups = partition(inventory, shards)
    assert groups == partition(inventory, shards)
    assert 1 <= len(groups) <= min(max(shards, 1), len(files))
    assert all(groups)
    selected = [path for group in groups for path in group]
    assert set(selected) == files and len(selected) == len(files)


@pytest.mark.parametrize(
    ("platform_name", "cpu_count", "expected"),
    [
        ("win32", 1, 1),
        ("win32", 2, 2),
        ("win32", 4, 4),
        ("win32", 8, 4),
        ("win32", 16, 4),
        ("win32", None, 1),
        ("win32", 0, 1),
        ("linux", 1, 1),
        ("linux", 4, 4),
        ("linux", 8, 4),
        ("darwin", 3, 3),
        ("darwin", 8, 4),
    ],
)
def test_gate_defaults_to_expected_platform_shard_cap(
    platform_name: str, cpu_count: int | None, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    default_shards = getattr(gate, "default_pytest_shards", None)
    assert callable(default_shards), "scripts.gate must define default_pytest_shards"
    assert getattr(gate, "PYTEST_SHARDS", None) == default_shards(sys.platform)
    if cpu_count is not None:
        assert default_shards(platform_name, cpu_count) == expected
    monkeypatch.setattr(os, "cpu_count", lambda: cpu_count)
    assert default_shards(platform_name, cpu_count) == expected
    assert default_shards(platform_name) == expected


def _junit_for_shard(ids: Sequence[str]) -> bytes:
    cases = []
    for node in ids:
        path, name = node.split("::", 1)
        module = path.removesuffix(".py").replace("/", ".")
        cases.append(f'<testcase classname="{module}" name="{name}"/>')
    return ("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>").encode()


def _selected_pytest_files(argv: Sequence[str], cwd: Path) -> list[str]:
    files = [Path(arg) for arg in argv if arg.endswith(".py")]
    return [(path.relative_to(cwd) if path.is_absolute() else path).as_posix() for path in files]


class ShardRunner(ClockRunner):
    """Synthetic subprocess results at the gate's command seam, with two files in the same collected inventory."""

    def __init__(self, *, behavior: str = "ok", measure_overlap: bool = False, spent: bool = False) -> None:
        steps = {"collect": (0.0, 1000.0), "mypy": (0.0, 200.0)} if spent else {}
        if measure_overlap:
            steps = {"preflight": (0.0, 2.0), "collect": (0.0, 1100.0), "lint-imports": (0.0, 90.0)}
        super().__init__(steps=steps)
        self.behavior = behavior
        self.overlap = threading.Barrier(2, timeout=3.0) if measure_overlap else None
        self.lock = threading.Lock()
        self.run_process: Callable[..., tuple[int | None, str, float]] | None = None

    def _git(self, sub: list[str], seconds: float) -> tuple[int | None, str, float]:
        result = super()._git(sub, seconds)
        if sub[:2] == ["worktree", "add"]:
            assert self.worktree is not None
            (self.worktree / SHARD_FILES[1]).touch()
        return result

    def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
        argv = list(cmd)
        key = tool_key(argv)
        if key == "collect":
            code, _, seconds = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
            inventory = "\n".join(ALL_SHARD_IDS)
            return code, f"{inventory}\n\n{len(ALL_SHARD_IDS)} tests collected in 0.01s\n", seconds
        if key != "pytest":
            return super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
        with self.lock:
            start = self.clock.now
            self.calls.append(Call(key, argv, cwd, timeout_s, start))
        files = _selected_pytest_files(argv, cwd)
        if files and self.run_process is not None:
            return self.run_process(cmd, cwd=cwd, timeout_s=timeout_s)
        duration = 0.0
        if files and self.overlap is not None:
            self.overlap.wait()
            duration = 7.0 if SHARD_FILES[1] in files else 2.0
            with self.lock:
                self.clock.now = max(self.clock.now, start + duration)
        behavior = self.behavior if files == [SHARD_FILES[1]] else "ok"
        exit_code, output = self.report(argv, files or list(SHARD_FILES), behavior)
        return exit_code, output, duration

    @staticmethod
    def report(argv: list[str], files: list[str], behavior: str) -> tuple[int | None, str]:
        ids = [node for path in files for node in SHARD_IDS[path]]
        report = Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--junitxml=")))
        if behavior == "omitted":
            ids = []
        elif behavior == "duplicate":
            ids.extend(SHARD_IDS[SHARD_FILES[0]])
        if behavior != "missing":
            report.write_bytes(b"<testsuites" if behavior == "unparseable" else _junit_for_shard(ids))
        label = ",".join(files)
        if behavior in ("xpass", "foreign-xpass"):
            node = SHARD_IDS[SHARD_FILES[1 if behavior == "xpass" else 0]][0]
            return 0, f"OUT-{label}\nXPASS {node} - reason\n1 xpassed in 0.01s\n"
        return {"failed": 1, "timed-out": None}.get(behavior, 0), f"OUT-{label}"


def _run_shards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: ShardRunner) -> tuple[Path, dict[str, Any]]:
    monkeypatch.setattr(gate, "run", runner)
    monkeypatch.setattr(gate, "time", runner.clock)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gate, "collect_environment", clean_environment)
    evidence = tmp_path / "ev"
    kwargs: dict[str, Any] = {"evidence_dir": evidence}
    # On the original gate, exercise its real serial behavior and judge the receipt rather than raising TypeError.
    if "shards" in inspect.signature(gate.run_gate).parameters:
        kwargs["shards"] = 2
    receipt, _ = gate.run_gate(tmp_path / "repo", "3.14", **kwargs)
    attempt, _, on_disk = load_attempt(evidence)
    assert on_disk == receipt
    return attempt, on_disk


def _pytest_calls(runner: ShardRunner) -> list[Call]:
    return [call for call in runner.calls if call.key == "pytest"]


def _shard_steps(receipt: dict[str, Any]) -> list[dict[str, Any]]:
    steps = [step for step in receipt["steps"] if step["name"].startswith("pytest-shard-")]
    assert {step["name"] for step in steps} == {"pytest-shard-0", "pytest-shard-1"}, receipt["steps"]
    assert len(steps) == 2
    return steps


def _pytest_phase(receipt: dict[str, Any]) -> dict[str, Any]:
    phases: list[dict[str, Any]] = receipt["phases"]
    (phase,) = [phase for phase in phases if phase["name"] == "pytest"]
    return phase


class StartedShard:
    """Only returns after both worker PIDs exist, so a single global PID cannot identify both steps."""

    returncode = 0

    def __init__(self, pid: int, output: str, started: threading.Barrier) -> None:
        self.pid = pid
        self.output = output
        self.started = started

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        self.started.wait()
        return self.output, ""


def test_gate_binds_each_overlapping_shard_command_pid_output_and_raw_junit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ShardRunner()
    runner.run_process = gate.run
    started = threading.Barrier(2, timeout=3.0)
    pid_by_file = dict(zip(SHARD_FILES, (4242, 5252), strict=True))
    start_by_file: dict[str, datetime] = {}

    def popen(argv: list[str], *, cwd: Path, **kwargs: Any) -> StartedShard:
        files = _selected_pytest_files(argv, cwd)
        (file,) = files
        with runner.lock:
            start_by_file[file] = datetime.now(UTC)
        _, output = runner.report(argv, files, "ok")
        return StartedShard(pid_by_file[file], output, started)

    monkeypatch.setattr(subprocess, "Popen", popen)
    before = datetime.now(UTC)
    attempt, receipt = _run_shards(tmp_path, monkeypatch, runner)
    assert receipt["accepted"] is True, receipt["reasons"]
    steps = _shard_steps(receipt)
    calls = _pytest_calls(runner)
    assert len(calls) == 2
    assert len({step["output"] for step in steps}) == 2
    manifest = receipt["evidence"]["manifest"]
    observed_files = []
    for call in calls:
        (file,) = _selected_pytest_files(call.argv, call.cwd)
        observed_files.append(file)
        assert "--locked" in call.argv and call.argv[call.argv.index("--python") + 1] == "3.14"
        (step,) = [step for step in steps if step["command"] == call.argv]
        assert step["cwd"] == str(call.cwd) and step["exit_code"] == 0
        assert step["pid"] == pid_by_file[file], f"incorrect process attribution for {file}: {step}"
        assert before <= datetime.fromisoformat(step["started_at"]) <= start_by_file[file]
        assert step["duration_s"] >= 0
        assert step_bytes(attempt, manifest, step) == f"OUT-{file}".encode()
        index = step["name"].removeprefix("pytest-shard-")
        assert (attempt / f"junit-shard-{index}.xml").read_bytes() == _junit_for_shard(SHARD_IDS[file])
        report_path = Path(next(arg.split("=", 1)[1] for arg in call.argv if arg.startswith("--junitxml=")))
        assert not report_path.exists(), f"temporary JUnit still exists: {report_path}"
    assert sorted(observed_files) == list(SHARD_FILES)
    assert receipt["test_count"] == len(ALL_SHARD_IDS)
    assert receipt["outcomes"] == dict.fromkeys(ALL_SHARD_IDS, "passed")
    assert _pytest_phase(receipt)["exit_code"] == 0


@pytest.mark.parametrize("behavior", ["failed", "timed-out", "missing", "unparseable", "omitted", "duplicate"])
def test_one_bad_shard_refuses_the_attempt_and_preserves_the_other_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, behavior: str
) -> None:
    attempt, receipt = _run_shards(tmp_path, monkeypatch, ShardRunner(behavior=behavior))
    assert receipt["accepted"] is False, f"shard failure went undetected: {behavior}"
    steps = _shard_steps(receipt)
    (bad,) = [step for step in steps if SHARD_FILES[1] in _selected_pytest_files(step["command"], Path(step["cwd"]))]
    (good,) = [step for step in steps if step is not bad]
    assert any(bad["name"] in reason or "shard" in reason.lower() for reason in receipt["reasons"]), receipt["reasons"]
    for node in SHARD_IDS[SHARD_FILES[0]]:
        assert receipt["outcomes"][node] == "passed"
    expected_exit = {"failed": 1, "timed-out": None}.get(behavior, 0)
    assert bad["exit_code"] == expected_exit
    assert _pytest_phase(receipt)["exit_code"] == expected_exit
    good_index = good["name"].removeprefix("pytest-shard-")
    assert (attempt / f"junit-shard-{good_index}.xml").read_bytes() == _junit_for_shard(SHARD_IDS[SHARD_FILES[0]])
    bad_index = bad["name"].removeprefix("pytest-shard-")
    bad_xml = attempt / f"junit-shard-{bad_index}.xml"
    if behavior == "missing":
        assert not bad_xml.exists()
    elif behavior == "unparseable":
        assert bad_xml.read_bytes() == b"<testsuites"


@pytest.mark.parametrize("behavior", ["xpass", "foreign-xpass"])
def test_xpass_is_validated_against_only_that_shards_junit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, behavior: str
) -> None:
    _, receipt = _run_shards(tmp_path, monkeypatch, ShardRunner(behavior=behavior))
    assert receipt["accepted"] is False, "a zero-exit pytest shard with an XPASS was accepted"
    _shard_steps(receipt)
    expected = dict.fromkeys(ALL_SHARD_IDS, "passed")
    if behavior == "xpass":
        expected[SHARD_IDS[SHARD_FILES[1]][0]] = "xpassed"
    else:
        assert any("xpass" in reason.lower() for reason in receipt["reasons"])
    assert receipt["outcomes"] == expected
    assert receipt["counts"]["xpassed"] == (1 if behavior == "xpass" else 0)


def test_shards_share_the_remaining_deadline_and_measure_wall_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ShardRunner(measure_overlap=True)
    _, receipt = _run_shards(tmp_path, monkeypatch, runner)
    assert receipt["accepted"] is True, receipt["reasons"]
    _shard_steps(receipt)
    calls = _pytest_calls(runner)
    assert len(calls) == 2 and all(call.timeout_s == 8.0 for call in calls)
    assert _pytest_phase(receipt)["duration_s"] == 7.0
    assert receipt["timing"]["test_job_s"] == 1199.0


def test_no_shard_starts_when_the_preceding_phases_spend_the_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ShardRunner(spent=True)
    _, receipt = _run_shards(tmp_path, monkeypatch, runner)
    assert receipt["accepted"] is False
    assert not _pytest_calls(runner)
    assert budget_reason(receipt, "pytest")
    assert receipt["timing"]["test_job_s"] == BUDGET_S


def test_cli_shards_one_retains_the_serial_attempt_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    runner = ShardRunner()
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--shards", "1", "--evidence-dir", str(evidence))
    assert code == 0, err
    attempt, _, receipt = load_attempt(evidence)
    assert receipt["accepted"] is True, receipt["reasons"]
    (call,) = _pytest_calls(runner)
    assert not _selected_pytest_files(call.argv, call.cwd)
    assert [step["name"] for step in receipt["steps"] if step["name"].startswith("pytest")] == ["pytest"]
    assert (attempt / "junit.xml").read_bytes() == _junit_for_shard(ALL_SHARD_IDS)
    assert receipt["outcomes"] == dict.fromkeys(ALL_SHARD_IDS, "passed")


def test_cli_rejects_a_zero_shard_count_before_starting_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = ShardRunner()
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, runner, "--shards", "0")
    assert code == 2 and "shards" in err
    assert not runner.calls


def test_shard_thread_start_failure_preserves_every_finished_shard_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ShardRunner()
    first_running = threading.Event()
    finish = threading.Event()
    start = threading.Thread.start
    starts = 0

    def report(argv: list[str], files: list[str], behavior: str) -> tuple[int | None, str]:
        first_running.set()
        assert finish.wait(timeout=5.0), "the second worker did not reach the fault boundary"
        return ShardRunner.report(argv, files, behavior)

    def fail_second_start(thread: threading.Thread) -> None:
        nonlocal starts
        starts += 1
        if starts == 2:
            assert first_running.wait(timeout=5.0), "no healthy shard started before the launch fault"
            finish.set()
            raise RuntimeError("synthetic thread start failure")
        start(thread)

    monkeypatch.setattr(runner, "report", report)
    monkeypatch.setattr(threading.Thread, "start", fail_second_start)
    try:
        attempt, receipt = _run_shards(tmp_path, monkeypatch, runner)
    finally:
        finish.set()
    assert starts >= 2
    assert receipt["accepted"] is False
    calls = _pytest_calls(runner)
    assert calls, "the launch fault was never tested against a started shard"
    expected: dict[str, str] = {}
    # A callable queued before the failed Thread.start can run when the first worker drains its queue.
    # Require evidence for each invocation observed at the process seam, independently of that scheduling choice.
    for call in calls:
        (file,) = _selected_pytest_files(call.argv, call.cwd)
        (step,) = [step for step in receipt["steps"] if step["command"] == call.argv]
        assert step["exit_code"] == 0
        index = step["name"].removeprefix("pytest-shard-")
        xml = attempt / f"junit-shard-{index}.xml"
        assert xml.is_file(), f"completed {step['name']} lost its raw JUnit after another worker failed to start"
        assert xml.read_bytes() == _junit_for_shard(SHARD_IDS[file])
        expected.update(dict.fromkeys(SHARD_IDS[file], "passed"))
    assert receipt["outcomes"] == expected
    assert any(
        "pytest" in reason.lower()
        and "shard" in reason.lower()
        and any(word in reason.lower() for word in ("launch", "start", "thread"))
        for reason in receipt["reasons"]
    ), receipt["reasons"]


def test_unknown_junit_encoding_keeps_its_raw_bytes_and_later_shard_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = ShardRunner()
    bad_xml = b'<?xml version="1.0" encoding="x-no-such-encoding"?><testsuites/>'
    (bad_file,), (healthy_file,) = gate.shard_files(ALL_SHARD_IDS, 2)

    def report(argv: list[str], files: list[str], behavior: str) -> tuple[int | None, str]:
        result = ShardRunner.report(argv, files, behavior)
        if files == [bad_file]:
            path = Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--junitxml=")))
            path.write_bytes(bad_xml)
        return result

    monkeypatch.setattr(runner, "report", report)
    attempt, receipt = _run_shards(tmp_path, monkeypatch, runner)
    assert receipt["accepted"] is False
    assert all(step["exit_code"] == 0 for step in _shard_steps(receipt))
    assert (attempt / "junit-shard-0.xml").read_bytes() == bad_xml
    healthy_xml = attempt / "junit-shard-1.xml"
    assert healthy_xml.is_file(), "the encoding error discarded the healthy shard's raw JUnit"
    assert healthy_xml.read_bytes() == _junit_for_shard(SHARD_IDS[healthy_file])
    assert receipt["outcomes"] == dict.fromkeys(SHARD_IDS[healthy_file], "passed")
    assert any(
        "pytest-shard-0" in reason and any(word in reason.lower() for word in ("encoding", "parse"))
        for reason in receipt["reasons"]
    ), receipt["reasons"]


def test_shard_files_colocates_wheel_fixture_files_into_shard_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    expected_wheel_files = sorted(
        {
            "tests/contract/test_mcp_v2_schema.py",
            "tests/integration/test_kernel_cli.py",
            "tests/integration/test_kernel_crash_recovery.py",
            "tests/integration/test_kernel_native_receipt_contract.py",
            "tests/integration/test_kernel_privacy_persistence.py",
            "tests/integration/test_kernel_receipts.py",
            "tests/integration/test_kernel_shim.py",
            "tests/integration/test_t9_benchmark_scratch.py",
        }
    )
    non_wheel_files = [
        "tests/integration/test_kernel_daemon.py",
        "tests/storage/test_backup.py",
        "tests/storage/test_kernel_revocation.py",
        "tests/storage/test_restore.py",
        "tests/storage/test_retention.py",
        "tests/storage/test_cas.py",
        "tests/storage/test_runtime.py",
        "tests/core/test_canonical.py",
        "tests/core/test_faults.py",
    ]
    inventory = [f"{path}::test_case_{idx}" for path in (*expected_wheel_files, *non_wheel_files) for idx in range(3)]

    # Regime 1 (low wheel share): wheel_total + setup <= (total + setup) // shards -> all wheel files co-locate on 0.
    low_weights = dict.fromkeys(expected_wheel_files, 1_000)
    low_weights.update(dict.fromkeys(non_wheel_files, 15_000))
    monkeypatch.setattr(gate, "_HEAVY_FILE_COST_MS", low_weights)
    for shards in (2, 4, 8):
        groups = gate.shard_files(inventory, shards)
        assert len(groups) == shards and all(groups)
        assert set(expected_wheel_files) <= set(groups[0]), (
            f"low wheel share must co-locate all wheel files onto shard 0: {groups[0]}"
        )
        for other_shard in groups[1:]:
            assert not (set(expected_wheel_files) & set(other_shard)), groups
        if shards == 2:
            assert set(groups[0]) - set(expected_wheel_files), (
                f"shard 0 must accept non-wheel overflow when lighter than other shards: {groups[0]}"
            )

    # Degenerate subsets never emit empty shard groups.
    wheel_only = [f"{path}::test_case" for path in expected_wheel_files]
    wheel_only_groups = gate.shard_files(wheel_only, 4)
    assert wheel_only_groups and all(wheel_only_groups)
    assert sorted(f for g in wheel_only_groups for f in g) == expected_wheel_files
    assert gate.shard_files([], 4) == []
    small_groups = gate.shard_files(
        [f"{expected_wheel_files[0]}::test_a", f"{expected_wheel_files[1]}::test_b", "tests/core/test_x.py::test_c"], 4
    )
    assert small_groups and all(small_groups)
    assert sorted(f for g in small_groups for f in g) == sorted(
        [expected_wheel_files[0], expected_wheel_files[1], "tests/core/test_x.py"]
    )

    # Regime 2 (high wheel share): distribute wheel files across prefix 0..needed-1, leaving needed..3 wheel-free.
    high_wheel = expected_wheel_files[:4]
    high_non_wheel = non_wheel_files[:8]
    high_weights = dict.fromkeys(high_wheel, 8_000)
    high_weights.update(dict.fromkeys(high_non_wheel, 10_000))
    monkeypatch.setattr(gate, "_HEAVY_FILE_COST_MS", high_weights)
    high_inv = [f"{path}::test_case" for path in (*high_wheel, *high_non_wheel)]
    wheel_total = len(high_wheel) * 8_000
    total_cost = wheel_total + len(high_non_wheel) * 10_000
    needed = min(
        4,
        len(high_wheel),
        math.ceil((wheel_total + gate._WHEEL_SETUP_COST_MS) / max(1, (total_cost + gate._WHEEL_SETUP_COST_MS) // 4)),
    )
    assert needed == 2
    high_groups = gate.shard_files(high_inv, 4)
    assert len(high_groups) == 4 and all(high_groups)
    wheel_shards = [idx for idx, g in enumerate(high_groups) if set(high_wheel) & set(g)]
    assert wheel_shards == list(range(needed)), (needed, high_groups)
    for idx in range(needed, 4):
        assert not (set(high_wheel) & set(high_groups[idx])), high_groups[idx]


def test_shard_files_balances_heavy_low_case_storage_files_by_millisecond_cost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Low-case heavy storage files must balance across shards rather than stack behind high-case fast files.
    heavy_low_case = [
        "tests/storage/test_backup.py",
        "tests/storage/test_kernel_revocation.py",
        "tests/storage/test_restore.py",
        "tests/storage/test_crash_matrix.py",
        "tests/storage/test_remediation_i2_t3_lineage.py",
        "tests/storage/test_kernel_idempotency.py",
    ]
    fast_high_case = ["tests/core/test_fast_a.py", "tests/core/test_fast_b.py", "tests/core/test_fast_c.py"]
    # Scheduling behavior is independent of the platform's periodically recalibrated measurements.
    weights = dict.fromkeys(heavy_low_case, 6_000)
    weights.update(dict.fromkeys(fast_high_case, 1_000))
    monkeypatch.setattr(gate, "_HEAVY_FILE_COST_MS", weights)
    inventory = [f"{path}::test_{i}" for path in heavy_low_case for i in range(4)] + [
        f"{path}::test_{i}" for path in fast_high_case for i in range(60)
    ]
    groups = gate.shard_files(inventory, 4)
    assert len(groups) == 4
    per_shard_heavy_counts = [sum(1 for f in group if f in heavy_low_case) for group in groups]
    assert max(per_shard_heavy_counts) <= 2, f"heavy low-case files stacked unevenly: {groups}"
    assert min(per_shard_heavy_counts) >= 1, f"a shard received zero heavy files while others stacked: {groups}"
    assert gate.shard_files(ALL_SHARD_IDS, 2) == [["t/test_a.py"], ["t/test_b.py"]]


def test_shard_files_staggers_storage_vs_non_storage_io(monkeypatch: pytest.MonkeyPatch) -> None:
    wheel_files = sorted(gate._WHEEL_FIXTURE_FILES)[:2]
    storage_files = [
        "tests/storage/test_remediation_i2_t3_lineage.py",
        "tests/storage/test_crash_matrix.py",
        "tests/storage/test_kernel_migration.py",
        "tests/storage/test_ledger.py",
        "tests/storage/test_backup.py",
        "tests/storage/test_cas.py",
    ]
    non_storage_files = [
        "tests/architecture/test_gate_receipt.py",
        "tests/application/test_kernel_send_attempts.py",
        "tests/application/test_kernel_deadlines.py",
        "tests/application/test_t8_review_p01_wrapped_paths.py",
        "tests/application/test_doctor.py",
        "tests/application/test_bootstrap.py",
    ]
    inventory = [f"{path}::test_case" for path in (*wheel_files, *storage_files, *non_storage_files)]

    # 1. Single-wheel-shard (needed == 1): 0 wheel->non-storage->storage; 1 storage-first; 2/3 non-storage-first.
    w1 = dict.fromkeys(wheel_files, 500)
    w1.update(dict.fromkeys((*storage_files, *non_storage_files), 5_000))
    monkeypatch.setattr(gate, "_HEAVY_FILE_COST_MS", w1)
    groups = gate.shard_files(inventory, 4)
    assert len(groups) == 4
    assert [f for f in groups[0] if f in set(wheel_files)] == wheel_files
    assert groups[0][: len(wheel_files)] == wheel_files
    assert groups[1][0].startswith("tests/storage/"), groups[1]
    assert not groups[2][0].startswith("tests/storage/"), groups[2]
    assert not groups[3][0].startswith("tests/storage/"), groups[3]
    g0_non_wheel = [f for f in groups[0] if f not in set(wheel_files)]
    assert [f.startswith("tests/storage/") for f in g0_non_wheel] == sorted(
        f.startswith("tests/storage/") for f in g0_non_wheel
    ), groups[0]
    assert [not f.startswith("tests/storage/") for f in groups[1]] == sorted(
        not f.startswith("tests/storage/") for f in groups[1]
    ), groups[1]
    for shard_idx in (2, 3):
        assert not (set(wheel_files) & set(groups[shard_idx])), groups[shard_idx]
        assert [f.startswith("tests/storage/") for f in groups[shard_idx]] == sorted(
            f.startswith("tests/storage/") for f in groups[shard_idx]
        ), groups[shard_idx]

    # 2. Two-wheel-shard (needed == 2): 0 wheel first; 1 storage->non-storage->wheel LAST; 2/3 non-wheel.
    w2: dict[str, int] = {wheel_files[0]: 16_000, wheel_files[1]: 14_000}
    w2.update(dict.fromkeys(storage_files, 9_000))
    w2.update(dict.fromkeys(non_storage_files, 5_000))
    monkeypatch.setattr(gate, "_HEAVY_FILE_COST_MS", w2)
    groups2 = gate.shard_files(inventory, 4)
    assert len(groups2) == 4
    wheel_set = set(wheel_files)
    assert wheel_set & set(groups2[0]) and groups2[0][0] in wheel_set, groups2[0]
    g2_0_nw = [f for f in groups2[0] if f not in wheel_set]
    assert [f.startswith("tests/storage/") for f in g2_0_nw] == sorted(
        f.startswith("tests/storage/") for f in g2_0_nw
    ), groups2[0]
    assert wheel_set & set(groups2[1]) and groups2[1][-1] in wheel_set, groups2[1]
    assert groups2[1][0].startswith("tests/storage/"), groups2[1]
    cats1 = [2 if f in wheel_set else (0 if f.startswith("tests/storage/") else 1) for f in groups2[1]]
    assert cats1 == sorted(cats1) and {0, 1, 2} <= set(cats1), (cats1, groups2[1])
    for shard_idx in (2, 3):
        assert not (wheel_set & set(groups2[shard_idx])), groups2[shard_idx]
        assert [f.startswith("tests/storage/") for f in groups2[shard_idx]] == sorted(
            f.startswith("tests/storage/") for f in groups2[shard_idx]
        ), groups2[shard_idx]


def _extract_usefixtures_names(node: ast.Call) -> Iterator[str]:
    for arg in node.args:
        items = (
            arg.value.elts
            if isinstance(arg, ast.Starred) and isinstance(arg.value, (ast.Tuple, ast.List))
            else [arg]
        )
        for item in items:
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                yield item.value


def scheduled_test_file_patterns(pyproject: Path | None = None) -> list[str]:
    """pytest ``python_files`` patterns; the repository must pin them (pytest's default also collects *_test.py)."""
    import tomllib

    path = pyproject if pyproject is not None else Path(__file__).resolve().parents[2] / "pyproject.toml"
    options = tomllib.loads(path.read_text(encoding="utf-8")).get("tool", {}).get("pytest", {}).get("ini_options", {})
    patterns = options.get("python_files")
    if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) and p for p in patterns):
        raise AssertionError(f"{path}: [tool.pytest.ini_options] python_files must be pinned to a non-empty list")
    if options.get("testpaths") != ["tests"]:
        testpaths = options.get("testpaths")
        raise AssertionError(f"{path}: scheduled discovery assumes testpaths == ['tests'], got {testpaths}")
    return list(patterns)


def _is_linked_directory(path: Path) -> bool:
    """A symlink, or on Windows any reparse point (junctions included), that pytest would traverse and rglob not."""
    if path.is_symlink():
        return True
    attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def scheduled_test_files(tests_root: Path, patterns: Sequence[str] | None = None) -> list[Path]:
    """Every file under ``tests_root`` pytest collects as a test module, sorted and without duplicates.

    Linked directories are refused: pytest follows them while ``rglob`` does not, so a suite behind one would be
    collected and scheduled without being calibrated.
    """
    # Raise on the first link, before os.walk resumes: it would descend into a junction (not islink) and a linked root.
    if _is_linked_directory(tests_root):
        raise AssertionError(f"linked directory in the scheduled test tree: {tests_root}")
    for dirpath, dirnames, _ in os.walk(tests_root, followlinks=False):
        for name in dirnames:
            if _is_linked_directory(Path(dirpath, name)):
                raise AssertionError(f"linked directory in the scheduled test tree: {Path(dirpath, name)}")
    found = {path for pattern in (patterns or scheduled_test_file_patterns()) for path in tests_root.rglob(pattern)}
    return sorted(found)


def _discover_wheel_fixture_files(tests_root: Path, *, repo_root: Path | None = None) -> set[str]:
    base = repo_root if repo_root is not None else tests_root.parent
    discovered: set[str] = set()
    for path in scheduled_test_files(tests_root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(base).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]
                if "inc2_installed_env" in args:
                    discovered.add(rel)
            elif isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Attribute) and node.func.attr == "usefixtures")
                or (isinstance(node.func, ast.Name) and node.func.id == "usefixtures")
            ):
                if "inc2_installed_env" in _extract_usefixtures_names(node):
                    discovered.add(rel)
    return discovered


def _assert_wheel_fixture_files_aligned(
    configured: set[str], tests_root: Path, *, repo_root: Path | None = None
) -> set[str]:
    discovered = _discover_wheel_fixture_files(tests_root, repo_root=repo_root)
    assert configured == discovered, (
        f"_WHEEL_FIXTURE_FILES out of sync with tests using inc2_installed_env: "
        f"missing={sorted(discovered - configured)}, stale={sorted(configured - discovered)}"
    )
    return discovered


def test_gate_wheel_fixture_files_and_weights_stay_aligned_with_tests(tmp_path: Path) -> None:
    assert (gate.TEST_JOB_BUDGET_S, gate.SLOW_JOB_WARNING_S) == (BUDGET_S, SLOW_S)
    repo_root = Path(__file__).resolve().parents[2]
    tests_root = repo_root / "tests"
    wheel_cfg = getattr(gate, "_WHEEL_FIXTURE_FILES", None)
    assert wheel_cfg is not None, "scripts.gate must define _WHEEL_FIXTURE_FILES"
    configured = set(wheel_cfg)
    _assert_wheel_fixture_files_aligned(configured, tests_root, repo_root=repo_root)

    # Guard against raw-text substring prefilters skipping valid normalized Python literals or aliases.
    syn_root = tmp_path / "syn"
    syn_tests = syn_root / "tests"
    syn_tests.mkdir(parents=True)
    (syn_tests / "test_adj_literal.py").write_text(
        'import pytest\n\n@pytest.mark.usefixtures("inc2_installed_" "env")\ndef test_adj() -> None:\n    pass\n',
        encoding="utf-8",
    )
    (syn_tests / "test_direct_usefixtures.py").write_text(
        'from pytest import mark\nusefixtures = mark.usefixtures\npytestmark = usefixtures("inc2_installed_" "env")\n\n'
        "def test_mod() -> None:\n    pass\n",
        encoding="utf-8",
    )
    (syn_tests / "test_param.py").write_text(
        "def test_p(inc2_installed_env: object) -> None:\n    pass\n",
        encoding="utf-8",
    )
    (syn_tests / "test_comment_only.py").write_text(
        "# inc2_installed_env\ndef test_c() -> None:\n    pass\n",
        encoding="utf-8",
    )
    assert _discover_wheel_fixture_files(syn_tests, repo_root=syn_root) == {
        "tests/test_adj_literal.py",
        "tests/test_direct_usefixtures.py",
        "tests/test_param.py",
    }
    with pytest.raises(AssertionError, match=r"tests/test_adj_literal\.py"):
        _assert_wheel_fixture_files_aligned(set(), syn_tests, repo_root=syn_root)
    heavy_cfg = getattr(gate, "_HEAVY_FILE_COST_MS", None)
    assert isinstance(heavy_cfg, dict) and heavy_cfg, "scripts.gate must define _HEAVY_FILE_COST_MS"
    for rel_path in configured | set(heavy_cfg):
        assert (repo_root / rel_path).is_file(), f"stale gate shard config entry: {rel_path}"

    # Verify the full-repository 4-shard adaptive LPT plan on a synthetic one-case-per-file inventory and on the
    # reference parallel case counts: wheel suites fill exactly the minimal prefix _wheel_shard_count derives from the
    # estimates (a consequence of measured costs, not a pinned shard count), top-2 wheel and non-wheel files are spread,
    # shard 0 accepts overflow, I/O is staggered, and loads stay within 5_000 ms.
    from tests.architecture.test_sp4_remed_e_gate_f19 import reference_parallel_inventory

    one_case_per_file = [
        f"{path.relative_to(repo_root).as_posix()}::test_case" for path in scheduled_test_files(tests_root)
    ]
    for label, inventory in (("one case per file", one_case_per_file), ("reference", reference_parallel_inventory())):
        counts = Counter(node.split("::", 1)[0] for node in inventory)
        costs = {rel_path: gate._estimated_file_cost_ms(rel_path, n) for rel_path, n in counts.items()}
        wheel_total = sum(cost for rel_path, cost in costs.items() if rel_path in configured)
        # Independent statement of the minimal-prefix rule: wheel suites share one shard while they and the session
        # wheel setup fit a single shard's fair share, else they take just enough shards to fit it.
        fair_share = (sum(costs.values()) + gate._WHEEL_SETUP_COST_MS) // 4
        wheel_need = wheel_total + gate._WHEEL_SETUP_COST_MS
        prefix = 1 if wheel_need <= fair_share else min(4, len(configured & set(costs)), -(-wheel_need // fair_share))
        four_groups = gate.shard_files(inventory, 4)
        assert len(four_groups) == 4 and all(four_groups), label
        allocated = Counter(rel_path for group in four_groups for rel_path in group)
        expected_files = Counter(set(counts))
        assert allocated == expected_files, (label, allocated - expected_files, expected_files - allocated)
        wheel_shard_indices = [idx for idx, g in enumerate(four_groups) if configured & set(g)]
        assert wheel_shard_indices == list(range(prefix)), (label, wheel_shard_indices, prefix)
        assert set(four_groups[0]) - configured, f"{label}: shard 0 must accept non-wheel overflow"
        ranked_wheel = sorted(((p, costs[p]) for p in configured if p in costs), key=lambda item: (-item[1], item[0]))
        top_two_wheel = {rel_path for rel_path, _cost in ranked_wheel[:2]}
        ranked_non_wheel = sorted(
            ((p, cost) for p, cost in costs.items() if p not in configured), key=lambda item: (-item[1], item[0])
        )
        top_two_non_wheel = {rel_path for rel_path, _cost in ranked_non_wheel[:2]}
        for worker_group in four_groups:
            if prefix >= 2:  # a one-shard prefix holds every wheel suite by construction
                assert len(set(worker_group) & top_two_wheel) <= 1, f"{label}: top-2 wheel stacked: {worker_group}"
            assert len(set(worker_group) & top_two_non_wheel) <= 1, f"{label}: top-2 non-wheel stacked: {worker_group}"
        loads = [
            sum(costs[rel_path] for rel_path in group)
            + (gate._WHEEL_SETUP_COST_MS if idx in wheel_shard_indices else 0)
            for idx, group in enumerate(four_groups)
        ]
        assert max(loads) - min(loads) <= 5_000, f"{label}: 4-shard LPT load imbalance > 5_000 ms: loads={loads}"
        assert four_groups[0][0] in configured, (label, four_groups[0][:3])
        assert four_groups[1][0].startswith("tests/storage/"), (label, four_groups[1][:3])
        if prefix >= 2:
            assert four_groups[1][-1] in configured, (label, four_groups[1][-3:])
        assert not four_groups[2][0].startswith("tests/storage/"), (label, four_groups[2][:3])
        assert not four_groups[3][0].startswith("tests/storage/"), (label, four_groups[3][:3])
    assert gate.shard_files(ALL_SHARD_IDS, 2) == [["t/test_a.py"], ["t/test_b.py"]]


def _init_temp_git_repo(repo: Path) -> str:
    """Create a tiny local git repository and return its HEAD commit SHA."""
    repo.mkdir(parents=True, exist_ok=True)
    for args in (
        ("init", "-q"),
        ("config", "core.autocrlf", "false"),
        ("config", "commit.gpgSign", "false"),
        ("config", "user.name", "Gate Cleanup Test"),
        ("config", "user.email", "cleanup@example.invalid"),
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, timeout=20)
    (repo / "tracked.txt").write_text("baseline\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True, capture_output=True, timeout=20)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-qm", "init"],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, timeout=20).strip()


def test_remove_gate_worktree_drops_real_owned_checkout_and_preserves_sentinels(tmp_path: Path) -> None:
    """Ordinary cleanup removes owned physical worktree + git registration while leaving siblings untouched."""
    remove_fn = getattr(gate, "_remove_gate_worktree", None)
    identity_fn = getattr(gate, "_worktree_identity", None)
    assert callable(remove_fn) and callable(identity_fn)

    base = tmp_path.resolve(strict=True)
    repo = base / "repo"
    allocator = base / "allocator"
    outside = base / "outside"
    allocator.mkdir()
    outside.mkdir()
    head_sha = _init_temp_git_repo(repo)

    sibling = allocator / "sibling-worktree"
    sibling.mkdir()
    sentinels = (sibling / "sibling.txt", outside / "outside.txt")
    for p in sentinels:
        p.write_bytes(b"preserve me\n")
    before = {p: (p.read_bytes(), p.stat().st_ino) for p in sentinels}

    wt = allocator / "gate-owned-wt"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "--detach", str(wt), head_sha],
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    wt_id = identity_fn(wt, allocator)
    remove_fn(repo, wt, allocator, wt_id)

    assert not wt.exists()
    listed = subprocess.check_output(
        ["git", "-C", str(repo), "worktree", "list", "--porcelain"],
        text=True,
        timeout=20,
    )
    paths = [
        Path(line.removeprefix("worktree ")).resolve() for line in listed.splitlines() if line.startswith("worktree ")
    ]
    assert paths == [repo]
    for p, (content, inode) in before.items():
        assert p.read_bytes() == content and p.stat().st_ino == inode


@pytest.mark.parametrize("err_kind", ["permission_error", "winerror_5", "winerror_32"])
def test_remove_gate_worktree_unregistered_win32_orphan_retries_transient_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, err_kind: str
) -> None:
    """Recoverable unregistered win32 leftover removes cleanly after bounded transient retries."""
    remove_fn = getattr(gate, "_remove_gate_worktree", None)
    identity_fn = getattr(gate, "_worktree_identity", None)
    assert callable(remove_fn) and callable(identity_fn)

    class _WinAccessDeniedError(OSError):
        winerror = 5

    class _WinSharingViolationError(OSError):
        winerror = 32

    base = tmp_path.resolve(strict=True)
    repo = base / "repo"
    repo.mkdir()
    allocator = base / "allocator"
    allocator.mkdir()
    wt = allocator / "orphan-wt"
    wt.mkdir()
    (wt / "held.txt").write_text("transient lock\n", encoding="utf-8")
    sibling = allocator / "sibling"
    sibling.mkdir()
    (sibling / "ok.txt").write_text("intact\n", encoding="utf-8")
    wt_id = identity_fn(wt, allocator)

    def _fake_run(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "remove"]:
            return 255, "fatal: failed to remove worktree", 0.01
        if argv[3:5] == ["worktree", "list"]:
            return 0, f"worktree {repo}\x00HEAD deadbeef\x00\x00", 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    real_rmtree = shutil.rmtree
    attempts = 0

    def _flaky_rmtree(path: str | Path, *args: Any, **kwargs: Any) -> None:
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            if err_kind == "winerror_5":
                raise _WinAccessDeniedError(errno.EACCES, "Access is denied")
            if err_kind == "winerror_32":
                raise _WinSharingViolationError(errno.EACCES, "The process cannot access the file")
            raise PermissionError(errno.EACCES, "sharing violation")
        real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(gate, "run", _fake_run)
    monkeypatch.setattr(shutil, "rmtree", _flaky_rmtree)

    t0 = time.monotonic()
    remove_fn(repo, wt, allocator, wt_id)
    elapsed = time.monotonic() - t0

    assert attempts == 3
    assert elapsed < 0.5
    assert not wt.exists()
    assert (sibling / "ok.txt").read_text(encoding="utf-8") == "intact\n"


def test_remove_gate_worktree_persistent_lock_fails_fast_and_preserves_phase_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Persistent lock refuses acceptance cleanly within 0.2s retry budget and preserves failed phase receipt."""
    remove_fn = getattr(gate, "_remove_gate_worktree", None)
    identity_fn = getattr(gate, "_worktree_identity", None)
    assert callable(remove_fn) and callable(identity_fn)

    base = tmp_path.resolve(strict=True)
    repo = base / "repo"
    repo.mkdir()
    allocator = base / "allocator"
    allocator.mkdir()
    wt = allocator / "locked-wt"
    wt.mkdir()
    (wt / "locked.txt").write_text("still locked\n", encoding="utf-8")
    wt_id = identity_fn(wt, allocator)

    def _fake_run(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "remove"]:
            return 255, "fatal: cannot delete locked worktree", 0.01
        if argv[3:5] == ["worktree", "list"]:
            return 0, f"worktree {repo}\x00HEAD deadbeef\x00\x00", 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    attempts = 0
    sleep_delays: list[float] = []

    def _always_locked(_path: str | Path, *args: Any, **kwargs: Any) -> None:
        nonlocal attempts
        attempts += 1
        raise PermissionError(errno.EACCES, "persistent lock")

    with monkeypatch.context() as mp:
        mp.setattr(sys, "platform", "win32")
        mp.setattr(gate, "run", _fake_run)
        mp.setattr(shutil, "rmtree", _always_locked)
        mp.setattr(time, "sleep", sleep_delays.append)

        with pytest.raises(
            RuntimeError,
            match="fatal: cannot delete locked worktree.*fallback rmtree failed: .*persistent lock",
        ):
            remove_fn(repo, wt, allocator, wt_id)

    assert attempts == 5
    assert sum(sleep_delays) <= 0.20 + 1e-9
    assert (wt / "locked.txt").read_text(encoding="utf-8") == "still locked\n"

    # End-to-end receipt guard: persistent cleanup error does not hide failed phase outcome.
    e2e_base = (base / "e2e").resolve()
    e2e_base.mkdir()
    fake = FakeRunner(e2e_base, codes={"pytest": 1}, remove_fails=True)
    receipt = run_with(e2e_base, monkeypatch, fake)
    assert receipt["accepted"] is False
    pytest_phase = next(p for p in receipt["phases"] if p["name"] == "pytest")
    assert pytest_phase["exit_code"] == 1
    reasons = [str(r) for r in receipt["reasons"]]
    assert any("phase pytest exited with 1" in r for r in reasons)
    assert any("not removed" in r for r in reasons)


def test_remove_gate_worktree_refuses_replaced_reparse_outside_or_registered_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Safety guards block rmtree on replaced inode, mid-fallback swap, reparse/outside path, or registered dir."""
    remove_fn = getattr(gate, "_remove_gate_worktree", None)
    identity_fn = getattr(gate, "_worktree_identity", None)
    registered_fn = getattr(gate, "_is_worktree_registered", None)
    assert callable(remove_fn) and callable(identity_fn) and callable(registered_fn)

    base = tmp_path.resolve(strict=True)
    repo = base / "repo"
    repo.mkdir()
    allocator = base / "allocator"
    outside = base / "outside"
    allocator.mkdir()
    outside.mkdir()

    rmtree_calls: list[Path] = []
    monkeypatch.setattr(shutil, "rmtree", lambda p, *_a, **_kw: rmtree_calls.append(Path(p)))
    monkeypatch.setattr(sys, "platform", "win32")

    # 1. Replaced directory at exact same spelling BEFORE git worktree remove runs.
    wt = allocator / "wt-replaced"
    wt.mkdir()
    orig_id = identity_fn(wt, allocator)
    retained = allocator / "wt-retained"
    wt.rename(retained)
    wt.mkdir()
    (wt / "new-owner.txt").write_text("unrelated\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="refused to remove replaced or unverified worktree"):
        remove_fn(repo, wt, allocator, orig_id)
    assert (wt / "new-owner.txt").read_text(encoding="utf-8") == "unrelated\n"
    assert retained.is_dir() and rmtree_calls == []

    # 2. Replaced directory between failed `git worktree remove` and fallback `rmtree`.
    wt_swap = allocator / "wt-swap"
    wt_swap.mkdir()
    swap_id = identity_fn(wt_swap, allocator)
    swapped_to = allocator / "wt-swapped-orig"

    def _swap_during_remove(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "remove"]:
            wt_swap.rename(swapped_to)
            wt_swap.mkdir()
            (wt_swap / "victim.txt").write_text("must survive\n", encoding="utf-8")
            return 255, "fatal: remove failed", 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    with monkeypatch.context() as mp:
        mp.setattr(gate, "run", _swap_during_remove)
        with pytest.raises(RuntimeError, match="refused fallback removal of replaced worktree"):
            remove_fn(repo, wt_swap, allocator, swap_id)
    assert (wt_swap / "victim.txt").read_text(encoding="utf-8") == "must survive\n"
    assert swapped_to.is_dir() and rmtree_calls == []

    # 2b. Replaced directory between transient rmtree attempt 1 and attempt 2.
    wt_swap_retry = allocator / "wt-swap-retry"
    wt_swap_retry.mkdir()
    retry_swap_id = identity_fn(wt_swap_retry, allocator)
    retry_swapped_to = allocator / "wt-swapped-retry-orig"
    retry_rmtree_calls: list[Path] = []

    def _run_unregistered_swap(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "remove"]:
            return 255, "fatal: remove failed", 0.01
        if argv[3:6] == ["worktree", "list", "--porcelain"]:
            return 0, f"worktree {repo.resolve()}\nHEAD {'0' * 40}\n", 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    def _rmtree_swap_after_attempt_1(path: os.PathLike[str] | str, *_a: object, **_kw: object) -> None:
        retry_rmtree_calls.append(Path(path))
        if len(retry_rmtree_calls) == 1:
            wt_swap_retry.rename(retry_swapped_to)
            wt_swap_retry.mkdir()
            (wt_swap_retry / "victim.txt").write_text("must survive retry\n", encoding="utf-8")
            raise PermissionError(13, "transient access denied", str(path))
        raise AssertionError(f"unexpected second rmtree call on replaced path: {path}")

    with monkeypatch.context() as mp:
        mp.setattr(gate, "run", _run_unregistered_swap)
        mp.setattr(shutil, "rmtree", _rmtree_swap_after_attempt_1)
        with pytest.raises(RuntimeError, match="refused fallback removal of replaced worktree"):
            remove_fn(repo, wt_swap_retry, allocator, retry_swap_id)
    assert (wt_swap_retry / "victim.txt").read_text(encoding="utf-8") == "must survive retry\n"
    assert retry_swapped_to.is_dir() and len(retry_rmtree_calls) == 1

    # 3. Outside directory and reparse-point attribute rejected by _worktree_identity.
    outside_wt = outside / "escape"
    outside_wt.mkdir()
    with pytest.raises(OSError, match="escaped allocator"):
        identity_fn(outside_wt, allocator)

    wt_rep = allocator / "reparse-wt"
    wt_rep.mkdir()
    orig_lstat = wt_rep.lstat()

    class _FakeReparseStat:
        st_mode = orig_lstat.st_mode
        st_dev = orig_lstat.st_dev
        st_ino = orig_lstat.st_ino
        st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT

    with monkeypatch.context() as mp:
        mp.setattr(Path, "lstat", lambda self: _FakeReparseStat() if self == wt_rep else os.lstat(self))
        with pytest.raises(OSError, match="reparse point"):
            identity_fn(wt_rep, allocator)

    # 4. Empty/non-porcelain worktree list fails closed (still registered -> no rmtree fallback).
    wt_reg = allocator / "still-reg"
    wt_reg.mkdir()
    reg_id = identity_fn(wt_reg, allocator)

    def _run_empty_list(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "remove"]:
            return 255, "remove refused", 0.01
        if argv[3:5] == ["worktree", "list"]:
            return 0, "", 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    with monkeypatch.context() as mp:
        mp.setattr(gate, "run", _run_empty_list)
        assert registered_fn(repo, wt_reg) is True
        with pytest.raises(RuntimeError, match="remove refused"):
            remove_fn(repo, wt_reg, allocator, reg_id)
    assert rmtree_calls == [] and wt_reg.is_dir()


def test_is_worktree_registered_tolerates_broken_unrelated_worktree_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unrelated broken entry in `git worktree list` never crashes cleanup check for the owned checkout."""
    registered_fn = getattr(gate, "_is_worktree_registered", None)
    assert callable(registered_fn)

    base = tmp_path.resolve(strict=True)
    repo = base / "repo"
    repo.mkdir()
    broken = base / "missing-worktree-entry"
    owned = base / "allocator" / "owned-wt"
    owned.parent.mkdir()
    owned.mkdir()

    def _run_with_broken(argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "list"]:
            payload = (
                f"worktree {repo}\x00HEAD aaa\x00\x00"
                f"worktree {broken}\x00HEAD bbb\x00prunable gitdir file points to non-existent location\x00\x00"
            )
            return 0, payload, 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    monkeypatch.setattr(gate, "run", _run_with_broken)
    assert registered_fn(repo, owned) is False

    def _run_with_broken_and_owned(
        argv: Sequence[str], *, cwd: Path, timeout_s: float = 120.0
    ) -> tuple[int, str, float]:
        if argv[3:5] == ["worktree", "list"]:
            payload = (
                f"worktree {repo}\x00HEAD aaa\x00\x00"
                f"worktree {broken}\x00HEAD bbb\x00prunable\x00\x00"
                f"worktree {owned}\x00HEAD ccc\x00\x00"
            )
            return 0, payload, 0.01
        raise AssertionError(f"unexpected git command: {argv}")

    monkeypatch.setattr(gate, "run", _run_with_broken_and_owned)
    assert registered_fn(repo, owned) is True


def test_win32_job_object_lifecycle_and_non_win32_graceful_noop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Windows Job Object assigns tree, terminates all members before cutoff, and POSIX exercises killpg path."""
    assign_fn = getattr(gate, "_win32_assign_job", None)
    close_fn = getattr(gate, "_win32_close_job", None)
    kill_tree_fn = getattr(gate, "_kill_tree", None)
    assert callable(assign_fn) and callable(close_fn) and callable(kill_tree_fn)

    # 1. Non-win32 platform returns None, closes cleanly, and uses start_new_session + os.killpg in _kill_tree.
    with monkeypatch.context() as mp:
        mp.setattr(sys, "platform", "linux")
        fake_proc = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
        try:
            assert assign_fn(fake_proc) is None
            close_fn(None, terminate=True)
            close_fn(12345, terminate=True)
        finally:
            fake_proc.wait()

        pg_calls: list[tuple[int, int]] = []
        proc_kills: list[int] = []
        popen_sessions: list[bool] = []

        class _FakePosixProc:
            pid = 42424

            def communicate(self, timeout: float | None = None) -> tuple[str, str]:
                if len(proc_kills) == 0:
                    raise subprocess.TimeoutExpired("cmd", timeout or 0)
                return "", ""

            def kill(self) -> None:
                proc_kills.append(self.pid)

        def _fake_killpg(pid: int, sig: int) -> None:
            pg_calls.append((pid, sig))

        def _fake_popen(*_a: Any, **kw: Any) -> _FakePosixProc:
            popen_sessions.append(bool(kw.get("start_new_session")))
            return _FakePosixProc()

        mp.setattr(signal, "SIGKILL", 9, raising=False)
        mp.setattr(os, "killpg", _fake_killpg, raising=False)
        mp.setattr(subprocess, "Popen", _fake_popen)
        exit_code, _, _ = gate.run(["x"], cwd=tmp_path, timeout_s=0.05)
        assert exit_code is None
        assert popen_sessions == [True]
        assert pg_calls == [(42424, 9)] and proc_kills == [42424]

        # A vanished process group (ProcessLookupError) still finishes proc.kill().
        mp.setattr(os, "killpg", lambda *_a: (_ for _ in ()).throw(ProcessLookupError()), raising=False)
        proc_kills.clear()
        kill_tree_fn(_FakePosixProc())
        assert proc_kills == [42424]

    # 2. None job is a safe no-op.
    close_fn(None, terminate=False)
    close_fn(None, terminate=True)

    # 3. On Windows, assigning a real tree returns a job handle and closing terminates parent + grandchild in time.
    if sys.platform == "win32":
        child_started = tmp_path / "job_child.started"
        grand_started = tmp_path / "job_grand.started"
        child_marker = tmp_path / "job_child.survived"
        grand_marker = tmp_path / "job_grand.survived"
        code = _process_tree_probe_script(child_started, grand_started, child_marker, grand_marker, sleep_s=10.0)
        proc = subprocess.Popen([sys.executable, "-I", "-c", code], cwd=tmp_path)
        job = None
        identities: list[tuple[int, str]] = []
        proc_ticks = _win32_creation_ticks_for_handle(int(cast(Any, proc)._handle))
        if proc_ticks is not None:
            identities.append((proc.pid, str(proc_ticks)))
        try:
            job = assign_fn(proc)
            assert isinstance(job, int) and job != 0
            wait_start = time.monotonic() + 3.0
            while (not child_started.is_file() or not grand_started.is_file()) and time.monotonic() < wait_start:
                assert proc.poll() is None, f"child exited unexpectedly before starting tree (rc={proc.returncode})"
                time.sleep(0.01)
            assert child_started.is_file() and grand_started.is_file(), "Job Object tree did not start"
            child_pid, child_token = _read_started_identity(child_started, deadline=wait_start)
            grand_pid, grand_token = _read_started_identity(grand_started, deadline=wait_start)
            assert child_pid != os.getpid() and grand_pid not in (os.getpid(), child_pid, proc.pid)
            identities.extend([(child_pid, child_token), (grand_pid, grand_token)])

            began = time.monotonic()
            close_fn(job, terminate=True)
            job = None
            cutoff_at = began + 2.5
            alive = _wait_process_tree_terminated(identities, deadline=cutoff_at)
            assert alive == [], f"Win32 Job Object left member(s) alive: {alive}"
            proc.wait(timeout=max(0.1, cutoff_at - time.monotonic()))
            assert proc.poll() is not None and time.monotonic() < cutoff_at
            assert not child_marker.exists() and not grand_marker.exists()
        finally:
            if job is not None:
                try:
                    close_fn(job, terminate=True)
                except RuntimeError:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
            published = _collect_started_identities(child_started, grand_started)
            _cleanup_exact_processes(list(dict.fromkeys([*identities, *published])))

        # Boolean handles and invalid handles refuse assignment cleanly.
        class _MockProcBool:
            _handle = True

        assert assign_fn(_MockProcBool()) is None


# =========================================================================================================
# Branch B (2-runner Windows CI + aggregate receipt)
# =========================================================================================================


def test_parse_partition_valid_and_invalid() -> None:
    parse_partition = getattr(gate, "parse_partition", None)
    assert parse_partition is not None, "scripts.gate must export parse_partition"
    assert parse_partition("0/2") == (0, 2)
    assert parse_partition("1/2") == (1, 2)
    assert parse_partition("0/1") == (0, 1)
    assert parse_partition("2/5") == (2, 5)
    for bad in ("2/2", "3/2", "-1/2", "0/0", "0/-1", "abc", "0/2/3", "", "0/", "/2", "0:2"):
        with pytest.raises(ValueError):
            parse_partition(bad)


def test_gate_cli_rejects_invalid_partition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = gate_cli(tmp_path, monkeypatch, capsys, ClockRunner(), "--partition", "2/2")
    assert code == 2, f"CLI must exit 2 on invalid partition arg; got {code}, stderr:\n{err}"
    assert "unrecognized arguments" not in err.lower(), f"CLI must support --partition option; got: {err}"
    assert "argument --partition" in err.lower() or "invalid partition" in err.lower(), (
        f"CLI must report partition validation error; got: {err}"
    )
    code_bad, _, err_bad = gate_cli(tmp_path, monkeypatch, capsys, ClockRunner(), "--partition", "invalid")
    assert code_bad == 2, f"CLI must exit 2 on unparseable partition arg; got {code_bad}, stderr:\n{err_bad}"
    assert "unrecognized arguments" not in err_bad.lower()


def test_partition_files_disjoint_union_and_deterministic() -> None:
    partition_files = getattr(gate, "partition_files", None)
    assert partition_files is not None, "scripts.gate must export partition_files"
    file_list = [
        "tests/core/test_canonical.py",
        "tests/core/test_faults.py",
        "tests/storage/test_cas.py",
        "tests/storage/test_backup.py",
        "tests/storage/test_restore.py",
        "tests/integration/test_kernel_cli.py",
        "tests/integration/test_mcp_v2_schema.py",
        "tests/integration/test_kernel_crash_recovery.py",
        "tests/integration/test_kernel_daemon.py",
        "tests/application/test_kernel_deadlines.py",
    ]
    ids = [f"{f}::test_{i}" for f in file_list for i in range(5)]
    # 2 partitions
    p0 = partition_files(ids, (0, 2))
    p1 = partition_files(ids, (1, 2))
    assert isinstance(p0, list) and isinstance(p1, list)
    assert set(p0).isdisjoint(set(p1)), f"Partitions must be disjoint: intersection={set(p0) & set(p1)}"
    assert set(p0) | set(p1) == set(file_list), (
        f"Union must match all files: missing={set(file_list) - (set(p0) | set(p1))}"
    )
    assert all(f in file_list for f in p0)
    assert all(f in file_list for f in p1)
    # Determinism
    assert partition_files(ids, (0, 2)) == p0
    assert partition_files(ids, (1, 2)) == p1

    # 3 partitions
    parts_3 = [partition_files(ids, (i, 3)) for i in range(3)]
    for i in range(3):
        for j in range(i + 1, 3):
            assert set(parts_3[i]).isdisjoint(set(parts_3[j]))
    assert set().union(*parts_3) == set(file_list)


def test_partition_files_balances_wheel_suites_across_partitions() -> None:
    partition_files = getattr(gate, "partition_files", None)
    assert partition_files is not None, "scripts.gate must export partition_files"
    wheel_files = [
        "tests/contract/test_mcp_v2_schema.py",
        "tests/integration/test_kernel_cli.py",
        "tests/integration/test_kernel_crash_recovery.py",
        "tests/integration/test_kernel_native_receipt_contract.py",
    ]
    other_files = [
        "tests/storage/test_cas.py",
        "tests/storage/test_restore.py",
        "tests/storage/test_backup.py",
        "tests/core/test_canonical.py",
    ]
    ids = [f"{f}::test_{i}" for f in (*wheel_files, *other_files) for i in range(4)]
    p0 = partition_files(ids, (0, 2))
    p1 = partition_files(ids, (1, 2))
    w0 = set(p0) & set(wheel_files)
    w1 = set(p1) & set(wheel_files)
    assert w0 and w1, f"Wheel suites must be balanced across partitions, got w0={w0}, w1={w1}"


def test_worker_partition_records_partition_evidence_and_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence = tmp_path / "ev"
    evidence.mkdir()
    runner = ClockRunner()
    code, _, err = gate_cli(
        tmp_path, monkeypatch, capsys, runner, "--evidence-dir", str(evidence), "--partition", "0/2"
    )
    assert code == 0, f"Worker partition run failed with code {code}, stderr:\n{err}"
    attempt, receipt_p, receipt = load_attempt(evidence)
    assert (attempt / "collected-full.json").is_file(), "Worker must write collected-full.json"
    assert (attempt / "collected-partition.json").is_file(), "Worker must write collected-partition.json"
    manifest = receipt["evidence"]["manifest"]
    assert "collected-full.json" in manifest, "collected-full.json must be in evidence manifest"
    assert "collected-partition.json" in manifest, "collected-partition.json must be in evidence manifest"

    assert "partition" in receipt, "Worker receipt must include partition payload"
    part_data = receipt["partition"]
    assert part_data["index"] == 0
    assert part_data["count"] == 2
    assert isinstance(part_data["files"], list)
    assert isinstance(part_data["full_collected_count"], int)
    assert isinstance(part_data["full_collected_digest"], str)
    raw_digest = receipt.get("receipt_digest")
    assert raw_digest is not None
    stripped = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    assert raw_digest == digest_bytes(canonical_json(stripped))


def _make_worker_attempt(
    base_dir: Path,
    part_idx: int,
    part_count: int,
    test_job_s: float,
    testcases: list[str],
    *,
    accepted: bool = True,
    commit: str = "c" * 40,
    full_inventory: list[str] | None = None,
    tamper_junit: bool = False,
    tamper_digest: bool = False,
) -> Path:
    worker_part_dir = base_dir / f"part-{part_idx}"
    attempt_dir = worker_part_dir / f"attempt-mock-{part_idx}"
    attempt_dir.mkdir(parents=True, exist_ok=True)
    full = sorted(full_inventory if full_inventory is not None else testcases)
    full_digest = digest_bytes(canonical_json(full))
    files = sorted({t.split("::")[0] for t in testcases})

    (attempt_dir / "source.json").write_text(json.dumps({"commit": commit, "clean": True}), encoding="utf-8")
    (attempt_dir / "collected-full.json").write_text(json.dumps(full), encoding="utf-8")
    (attempt_dir / "collected-partition.json").write_text(json.dumps(sorted(testcases)), encoding="utf-8")

    junit_lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<testsuites>",
        f'  <testsuite name="part_{part_idx}" tests="{len(testcases)}" time="{test_job_s:.3f}">',
    ]
    for tc in testcases:
        parts = tc.split("::")
        name = parts[-1]
        classname = ".".join(parts[:-1]).replace("/", ".")
        junit_lines.append(f'    <testcase classname="{classname}" file="{parts[0]}" name="{name}" time="0.010" />')
    junit_lines.extend(["  </testsuite>", "</testsuites>"])
    junit_content = "\n".join(junit_lines).encode("utf-8")
    junit_path = attempt_dir / "junit-shard-0.xml"
    junit_path.write_bytes(junit_content)

    manifest: dict[str, str] = {
        "source.json": digest_bytes((attempt_dir / "source.json").read_bytes()),
        "collected-full.json": digest_bytes((attempt_dir / "collected-full.json").read_bytes()),
        "collected-partition.json": digest_bytes((attempt_dir / "collected-partition.json").read_bytes()),
        "junit-shard-0.xml": digest_bytes(junit_content),
    }

    if tamper_junit:
        junit_path.write_bytes(junit_content + b"<!-- tampered -->")

    source_id = {
        "commit": commit,
        "clean": True,
        "tree": "sha256:" + "1" * 64,
        "tracked": "sha256:" + "2" * 64,
        "untracked": "sha256:" + "3" * 64,
    }

    receipt: dict[str, Any] = {
        "schema_version": "1.0",
        "start": source_id,
        "end": source_id,
        "resolved_commit": commit,
        "platform": "win32",
        "requested_python": "3.14",
        "python": "3.14.10",
        "implementation": "cpython",
        "environment": {"accepted": True, "problems": []},
        "phases": [{"name": n, "exit_code": 0, "duration_s": 1.0} for n in REQUIRED_PHASES],
        "accepted": accepted,
        "test_job_seconds": test_job_s,
        "total_junit_seconds": test_job_s * 0.9,
        "counts": {
            "passed": len(testcases),
            "failed": 0,
            "skipped": 0,
            "error": 0,
            "xfailed": 0,
            "xpassed": 0,
        },
        "outcomes": {tc: "passed" for tc in testcases},
        "partition": {
            "index": part_idx,
            "count": part_count,
            "files": files,
            "full_collected_count": len(full),
            "full_collected_digest": full_digest,
        },
        "evidence": {
            "attempt_dir": str(attempt_dir),
            "manifest": manifest,
        },
    }
    if not accepted:
        receipt["reasons"] = ["worker failed under test"]
    digest = digest_bytes(canonical_json(receipt))
    if tamper_digest:
        digest = "sha256:" + "0" * 64
    receipt["receipt_digest"] = digest
    (attempt_dir / "receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return worker_part_dir


def test_aggregate_partition_receipts_success_and_approved_timing_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_dir = tmp_path / "workers"
    tc_part0 = [f"tests/storage/test_cas.py::test_case_{i}" for i in range(10)]
    tc_part1 = [f"tests/storage/test_backup.py::test_case_{i}" for i in range(10)]
    full_inventory = tc_part0 + tc_part1

    _make_worker_attempt(workers_dir, 0, 2, 120.5, tc_part0, full_inventory=full_inventory)
    _make_worker_attempt(workers_dir, 1, 2, 145.0, tc_part1, full_inventory=full_inventory)

    evidence_dir = tmp_path / "agg_evidence"
    evidence_dir.mkdir()
    receipt, digest = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=evidence_dir
    )
    assert receipt["accepted"] is True
    assert receipt["test_job_seconds"] == 145.0, "Aggregate test_job_seconds must be max(w0, w1)"
    assert receipt["timing_contract"] == "parallel_max_per_worker_bounded_1200s"
    assert receipt["worker_test_job_seconds"] == [120.5, 145.0]
    assert receipt["worker_sum_seconds"] == 265.5
    assert receipt["counts"]["passed"] == 20
    assert sum(receipt["counts"].values()) == 20
    assert len(receipt["workers"]) == 2
    assert digest == receipt["receipt_digest"]
    stripped = {k: v for k, v in receipt.items() if k != "receipt_digest"}
    assert digest == digest_bytes(canonical_json(stripped))

    agg_attempt, _, on_disk_receipt = load_attempt(evidence_dir)
    assert on_disk_receipt["receipt_digest"] == digest
    assert (agg_attempt / "receipt.json").is_file()

    # CLI positive invocation
    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "scripts").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(gate, "__file__", str(fake_repo / "scripts" / "gate.py"))
    cli_evidence = tmp_path / "cli_agg_ev"
    cli_evidence.mkdir()
    cli_code = gate.main(
        [
            "aggregate",
            "--python",
            "3.14",
            "--partition-count",
            "2",
            "--workers-dir",
            str(workers_dir),
            "--evidence-dir",
            str(cli_evidence),
        ]
    )
    assert cli_code == 0, f"CLI aggregate must exit 0 on valid inputs; got {cli_code}"


def test_aggregate_partition_receipts_refuses_missing_or_duplicate_partition(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_dir = tmp_path / "workers_missing"
    tc_part0 = [f"tests/storage/test_cas.py::test_case_{i}" for i in range(10)]
    _make_worker_attempt(workers_dir, 0, 2, 100.0, tc_part0)

    receipt, _ = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev1"
    )
    assert receipt["accepted"] is False
    assert any("missing" in r.lower() and "partition" in r.lower() for r in receipt.get("reasons", []))

    workers_dup = tmp_path / "workers_dup"
    _make_worker_attempt(workers_dup / "a", 0, 2, 100.0, tc_part0)
    _make_worker_attempt(workers_dup / "b", 0, 2, 105.0, tc_part0)
    receipt_dup, _ = aggregate_partition_receipts(
        workers_dup, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev2"
    )
    assert receipt_dup["accepted"] is False
    assert any("duplicate" in r.lower() and "partition" in r.lower() for r in receipt_dup.get("reasons", []))


def test_aggregate_partition_receipts_refuses_missing_or_duplicate_testcase(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_missing_tc = tmp_path / "workers_missing_tc"
    tc0 = ["tests/test_a.py::t0"]
    tc1 = ["tests/test_b.py::t1"]
    full = ["tests/test_a.py::t0", "tests/test_b.py::t1", "tests/test_c.py::t_missing"]
    _make_worker_attempt(workers_missing_tc, 0, 2, 50.0, tc0, full_inventory=full)
    _make_worker_attempt(workers_missing_tc, 1, 2, 60.0, tc1, full_inventory=full)
    receipt_m, _ = aggregate_partition_receipts(
        workers_missing_tc, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_m"
    )
    assert receipt_m["accepted"] is False
    assert any(
        "missing" in r.lower() and ("testcase" in r.lower() or "node" in r.lower() or "test" in r.lower())
        for r in receipt_m.get("reasons", [])
    )

    workers_dup_tc = tmp_path / "workers_dup_tc"
    tc0_dup = ["tests/test_a.py::t0", "tests/test_shared.py::t_dup"]
    tc1_dup = ["tests/test_b.py::t1", "tests/test_shared.py::t_dup"]
    full_dup = ["tests/test_a.py::t0", "tests/test_b.py::t1", "tests/test_shared.py::t_dup"]
    _make_worker_attempt(workers_dup_tc, 0, 2, 50.0, tc0_dup, full_inventory=full_dup)
    _make_worker_attempt(workers_dup_tc, 1, 2, 60.0, tc1_dup, full_inventory=full_dup)
    receipt_d, _ = aggregate_partition_receipts(
        workers_dup_tc, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_d"
    )
    assert receipt_d["accepted"] is False
    assert any(
        "duplicate" in r.lower() and ("testcase" in r.lower() or "node" in r.lower() or "test" in r.lower())
        for r in receipt_d.get("reasons", [])
    )


def test_aggregate_partition_receipts_refuses_budget_exceeded(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_dir = tmp_path / "workers_budget"
    tc0 = ["tests/test_a.py::t0"]
    tc1 = ["tests/test_b.py::t1"]
    full = tc0 + tc1
    _make_worker_attempt(workers_dir, 0, 2, 150.0, tc0, full_inventory=full)
    _make_worker_attempt(workers_dir, 1, 2, 1200.5, tc1, full_inventory=full)
    receipt, _ = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_b"
    )
    assert receipt["accepted"] is False
    assert receipt["test_job_seconds"] == 1200.5
    assert any("1200.0s budget" in r for r in receipt["reasons"]), receipt["reasons"]


def test_aggregate_accepts_a_slow_worker_with_a_warning(tmp_path: Path) -> None:
    tc0, tc1 = ["tests/test_a.py::t0"], ["tests/test_b.py::t1"]
    _make_worker_attempt(tmp_path / "w", 0, 2, 299.9, tc0, full_inventory=tc0 + tc1)
    _make_worker_attempt(tmp_path / "w", 1, 2, 300.5, tc1, full_inventory=tc0 + tc1)
    receipt, _ = gate.aggregate_partition_receipts(
        tmp_path / "w", python="3.14", partition_count=2, evidence_dir=tmp_path / "ev"
    )
    assert receipt["accepted"] is True, receipt["reasons"]
    assert receipt["warnings"] == ["partition 1 took 300.500s, at or over the 300s slow-job mark"]


def test_aggregate_partition_receipts_refuses_mismatched_commit_or_inventory(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_dir = tmp_path / "workers_mismatch_commit"
    tc0 = ["tests/test_a.py::t0"]
    tc1 = ["tests/test_b.py::t1"]
    full = tc0 + tc1
    _make_worker_attempt(workers_dir, 0, 2, 50.0, tc0, commit="1" * 40, full_inventory=full)
    _make_worker_attempt(workers_dir, 1, 2, 50.0, tc1, commit="2" * 40, full_inventory=full)
    receipt_c, _ = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_c"
    )
    assert receipt_c["accepted"] is False
    assert any(
        "commit" in r.lower() or "source" in r.lower() or "mismatch" in r.lower() for r in receipt_c.get("reasons", [])
    )

    workers_inv = tmp_path / "workers_mismatch_inv"
    _make_worker_attempt(workers_inv, 0, 2, 50.0, tc0, full_inventory=["tests/test_a.py::t0"])
    _make_worker_attempt(workers_inv, 1, 2, 50.0, tc1, full_inventory=["tests/test_b.py::t1"])
    receipt_i, _ = aggregate_partition_receipts(
        workers_inv, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_i"
    )
    assert receipt_i["accepted"] is False
    assert any(
        "inventory" in r.lower() or "digest" in r.lower() or "mismatch" in r.lower()
        for r in receipt_i.get("reasons", [])
    )


def test_aggregate_partition_receipts_refuses_tampered_junit_or_receipt_digest(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_junit = tmp_path / "workers_tampered_junit"
    tc0 = ["tests/test_a.py::t0"]
    tc1 = ["tests/test_b.py::t1"]
    full = tc0 + tc1
    _make_worker_attempt(workers_junit, 0, 2, 50.0, tc0, full_inventory=full, tamper_junit=True)
    _make_worker_attempt(workers_junit, 1, 2, 50.0, tc1, full_inventory=full)
    receipt_j, _ = aggregate_partition_receipts(
        workers_junit, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_j"
    )
    assert receipt_j["accepted"] is False
    assert any(
        "tamper" in r.lower() or "manifest" in r.lower() or "digest" in r.lower() or "sha" in r.lower()
        for r in receipt_j.get("reasons", [])
    )

    workers_rd = tmp_path / "workers_tampered_rd"
    _make_worker_attempt(workers_rd, 0, 2, 50.0, tc0, full_inventory=full, tamper_digest=True)
    _make_worker_attempt(workers_rd, 1, 2, 50.0, tc1, full_inventory=full)
    receipt_r, _ = aggregate_partition_receipts(
        workers_rd, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_rd"
    )
    assert receipt_r["accepted"] is False
    assert any(
        "digest" in r.lower() or "tamper" in r.lower() or "invalid" in r.lower() for r in receipt_r.get("reasons", [])
    )


def test_aggregate_partition_receipts_refuses_failed_worker(tmp_path: Path) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"
    workers_dir = tmp_path / "workers_failed"
    tc0 = ["tests/test_a.py::t0"]
    tc1 = ["tests/test_b.py::t1"]
    full = tc0 + tc1
    _make_worker_attempt(workers_dir, 0, 2, 50.0, tc0, accepted=False, full_inventory=full)
    _make_worker_attempt(workers_dir, 1, 2, 50.0, tc1, accepted=True, full_inventory=full)
    receipt, _ = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=tmp_path / "ev_f"
    )
    assert receipt["accepted"] is False
    assert any("worker" in r.lower() or "failed" in r.lower() for r in receipt.get("reasons", []))


def test_worker_partition_sharded_pytest_avoids_sibling_key_error_and_aggregates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1: Both partition workers run real sharded pytest (shards=2, len(groups)>=2) without sibling KeyError."""
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"

    repo = tmp_path / "test_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=repo, capture_output=True, check=True)
    (repo / "pyproject.toml").write_text("[project]\nname = 'test'\nversion = '0.1.0'\n", encoding="utf-8")
    (repo / "uv.lock").write_text("", encoding="utf-8")

    test_files = ["t/test_p0_a.py", "t/test_p0_b.py", "t/test_p1_a.py", "t/test_p1_b.py"]
    for tf in test_files:
        p = repo / tf
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("def test_0(): pass\ndef test_1(): pass\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, capture_output=True, check=True)

    all_ids = [f"{tf}::test_{i}" for tf in test_files for i in range(2)]

    class ShardedPartitionRunner(ClockRunner):
        def _git(self, sub: list[str], seconds: float) -> tuple[int | None, str, float]:
            res = super()._git(sub, seconds)
            if sub[:2] == ["worktree", "add"]:
                assert self.worktree is not None
                for tf in test_files:
                    target = self.worktree / tf
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch()
            return res

        def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
            argv = list(cmd)
            key = tool_key(argv)
            if key == "collect":
                code, _, seconds = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
                return code, "\n".join(all_ids) + f"\n\n{len(all_ids)} tests collected in 0.01s\n", seconds
            if key == "pytest":
                selected = _selected_pytest_files(argv, cwd)
                shard_ids = [nid for nid in all_ids if nid.split("::", 1)[0] in set(selected)]
                report = Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--junitxml=")))
                report.write_bytes(_junit_for_shard(shard_ids))
                return 0, f"OUT-{','.join(selected)}", 0.01
            return super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)

    runner = ShardedPartitionRunner()
    monkeypatch.setattr(gate, "run", runner)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gate, "collect_environment", clean_environment)

    ev0 = tmp_path / "ev_w0"
    ev0.mkdir()
    receipt_0_raw, _ = gate.run_gate(repo, "3.14", shards=2, partition=(0, 2), evidence_dir=ev0)
    receipt_0 = cast(dict[str, Any], receipt_0_raw)
    assert not any("KeyError" in r for r in receipt_0.get("reasons", [])), (
        f"Worker 0 raised KeyError: {receipt_0.get('reasons')}"
    )
    assert receipt_0["accepted"] is True, f"Worker 0 refused: {receipt_0.get('reasons')}"
    assert receipt_0["reasons"] == []
    assert any(p["name"] == "pytest" and p["exit_code"] == 0 for p in receipt_0["phases"])

    ev1 = tmp_path / "ev_w1"
    ev1.mkdir()
    receipt_1_raw, _ = gate.run_gate(repo, "3.14", shards=2, partition=(1, 2), evidence_dir=ev1)
    receipt_1 = cast(dict[str, Any], receipt_1_raw)
    assert not any("KeyError" in r for r in receipt_1.get("reasons", [])), (
        f"Worker 1 raised KeyError: {receipt_1.get('reasons')}"
    )
    assert receipt_1["accepted"] is True, f"Worker 1 refused: {receipt_1.get('reasons')}"
    assert receipt_1["reasons"] == []
    assert any(p["name"] == "pytest" and p["exit_code"] == 0 for p in receipt_1["phases"])

    # Verify per-partition collected-partition.json and junit-shard-*.xml parity
    attempt_0, _, _ = load_attempt(ev0)
    part0_collected = json.loads((attempt_0 / "collected-partition.json").read_text(encoding="utf-8"))
    part0_junit: list[str] = []
    root_0 = repo
    for j_path in sorted(attempt_0.glob("junit-shard-*.xml")):
        j_ids, _ = gate._parse_junit(j_path.read_bytes(), root=root_0)
        part0_junit.extend(j_ids)
    assert sorted(part0_junit) == sorted(part0_collected), (
        "Worker 0 JUnit testcases must match collected-partition.json"
    )

    attempt_1, _, _ = load_attempt(ev1)
    part1_collected = json.loads((attempt_1 / "collected-partition.json").read_text(encoding="utf-8"))
    part1_junit: list[str] = []
    root_1 = repo
    for j_path in sorted(attempt_1.glob("junit-shard-*.xml")):
        j_ids, _ = gate._parse_junit(j_path.read_bytes(), root=root_1)
        part1_junit.extend(j_ids)
    assert sorted(part1_junit) == sorted(part1_collected), (
        "Worker 1 JUnit testcases must match collected-partition.json"
    )

    # Partitions must be disjoint and form complete union of all testcases
    assert set(part0_collected).isdisjoint(set(part1_collected))
    assert set(part0_collected) | set(part1_collected) == set(all_ids)

    # Aggregate must accept the real worker artifacts with 0 missing and 0 duplicate nodeids
    workers_dir = tmp_path / "workers_real"
    part0_dest = workers_dir / "part-0" / attempt_0.name
    part1_dest = workers_dir / "part-1" / attempt_1.name
    shutil.copytree(attempt_0, part0_dest)
    shutil.copytree(attempt_1, part1_dest)

    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "scripts").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(gate, "__file__", str(fake_repo / "scripts" / "gate.py"))

    agg_ev = tmp_path / "agg_ev_real"
    agg_ev.mkdir()
    agg_receipt_raw, _ = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=agg_ev
    )
    agg_receipt = cast(dict[str, Any], agg_receipt_raw)
    assert agg_receipt["accepted"] is True, f"Aggregate refused real worker outputs: {agg_receipt.get('reasons')}"
    assert agg_receipt["reasons"] == []
    assert agg_receipt["counts"]["passed"] == len(all_ids)
    assert sum(agg_receipt["counts"].values()) == len(all_ids)


def test_aggregate_partition_receipts_refuses_when_evidence_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    aggregate_partition_receipts = getattr(gate, "aggregate_partition_receipts", None)
    assert aggregate_partition_receipts is not None, "scripts.gate must export aggregate_partition_receipts"

    workers_dir = tmp_path / "workers"
    tc_part0 = [f"tests/storage/test_cas.py::test_case_{i}" for i in range(5)]
    tc_part1 = [f"tests/storage/test_backup.py::test_case_{i}" for i in range(5)]
    full_inventory = tc_part0 + tc_part1

    _make_worker_attempt(workers_dir, 0, 2, 50.0, tc_part0, full_inventory=full_inventory)
    _make_worker_attempt(workers_dir, 1, 2, 60.0, tc_part1, full_inventory=full_inventory)

    orig_write_bytes = Path.write_bytes

    def faulty_write_bytes(self: Path, data: bytes) -> int:
        if self.name == "source.json" and self.parent.name.startswith("attempt-"):
            raise OSError(errno.EIO, "Injected disk write failure for source.json")
        return orig_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", faulty_write_bytes)

    agg_ev = tmp_path / "agg_ev"
    agg_ev.mkdir()
    receipt, digest = aggregate_partition_receipts(
        workers_dir, python="3.14", partition_count=2, evidence_dir=agg_ev
    )

    assert receipt["accepted"] is False
    assert any(r.startswith("evidence: could not write source.json") for r in receipt.get("reasons", []))
    assert receipt["evidence"]["manifest"] == {}

    attempts = [p for p in agg_ev.iterdir() if p.is_dir() and p.name.startswith("attempt-")]
    assert len(attempts) == 1, f"expected one attempt dir under {agg_ev}, found {attempts}"
    agg_attempt = attempts[0]
    on_disk_path = agg_attempt / "receipt.json"
    assert on_disk_path.is_file()
    on_disk_receipt = json.loads(on_disk_path.read_text(encoding="utf-8"))
    assert on_disk_receipt["accepted"] is False
    assert any(r.startswith("evidence: could not write source.json") for r in on_disk_receipt.get("reasons", []))
    assert on_disk_receipt["evidence"]["manifest"] == {}
    assert on_disk_receipt["receipt_digest"] == digest
    payload = {k: v for k, v in on_disk_receipt.items() if k != "receipt_digest"}
    assert digest_bytes(canonical_json(payload)) == digest
    files = {p.relative_to(agg_attempt).as_posix() for p in agg_attempt.rglob("*") if p.is_file()}
    assert files == {"receipt.json"}, f"unexpected artifact files on disk: {files}"

    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "scripts").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(gate, "__file__", str(fake_repo / "scripts" / "gate.py"))
    cli_ev = tmp_path / "cli_agg_ev"
    cli_ev.mkdir()

    cli_code = gate.main(
        [
            "aggregate",
            "--python",
            "3.14",
            "--partition-count",
            "2",
            "--workers-dir",
            str(workers_dir),
            "--evidence-dir",
            str(cli_ev),
        ]
    )
    assert cli_code == 1

    gate_dir = fake_repo / ".gate"
    assert gate_dir.is_dir()
    legacy_receipts = list(gate_dir.glob("*.json"))
    assert len(legacy_receipts) == 1
    cli_disk_receipt = json.loads(legacy_receipts[0].read_text(encoding="utf-8"))
    assert cli_disk_receipt["accepted"] is False
    assert any(r.startswith("evidence: could not write source.json") for r in cli_disk_receipt.get("reasons", []))


@pytest.mark.parametrize(
    "case",
    [
        "unknown_and_multi_outcome_children",
        "suite_summary_and_orphan_mismatches",
        "duplicate_nodeid_in_local_and_aggregate",
        "nested_parent_suite_and_root_counter_mismatches",
        "deep_nesting_limit_and_wide_shallow_trees",
        "unknown_encoding_terminal_receipt_in_local_and_aggregate",
        "positive_allowed_metadata_and_exact_counts",
    ],
)
def test_r31_junit_parser_rejects_unknown_outcomes_multi_outcomes_and_suite_count_mismatches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R31 (R30-3/R30-4): Reject unknown JUnit children, multi-outcomes, duplicates, and suite mismatches."""

    def _tc(name: str, inner: str = "", extra_attr: str = "") -> str:
        return f'<testcase classname="t.mod" name="{name}"{extra_attr}>{inner}</testcase>'

    def _wrap(suite_attrs: str, body: str) -> str:
        return f"<testsuites><testsuite {suite_attrs}>{body}</testsuite></testsuites>"

    fail_el = '<failure message="f">E x</failure>'
    skip_el = '<skipped type="pytest.skip">s</skipped>'

    if case == "unknown_and_multi_outcome_children":
        for label, xml_body in (
            (
                "unknown_on_pass",
                _wrap('name="pytest" tests="1" failures="0" errors="0"', _tc("test_a", "<unexpected-outcome/>")),
            ),
            (
                "unknown_with_failure",
                _wrap('name="pytest" tests="1" failures="1" errors="0"', _tc("test_a", fail_el + "<bogus/>")),
            ),
            (
                "multi_outcome",
                _wrap('name="pytest" tests="1" failures="1" errors="0"', _tc("test_a", fail_el + "<skipped/>")),
            ),
        ):
            raw = xml_body.encode("utf-8")
            xml_file = tmp_path / f"{label}.xml"
            xml_file.write_bytes(raw)
            with pytest.raises(ValueError, match=r"unsupported JUnit|multiple JUnit outcome") as exc_unk:
                gate.parse_junit(xml_file)
            assert exc_unk.value is not None
            with pytest.raises(ValueError, match=r"unsupported JUnit|multiple JUnit outcome"):
                gate._parse_junit_items(raw)
        return

    if case == "suite_summary_and_orphan_mismatches":
        for label, xml_body in (
            ("tests_mismatch", _wrap('name="pytest" tests="2" failures="0" errors="0"', _tc("test_a"))),
            (
                "failures_mismatch",
                _wrap('name="pytest" tests="1" failures="0" errors="0"', _tc("test_a", fail_el)),
            ),
            ("errors_mismatch", _wrap('name="pytest" tests="1" failures="0" errors="1"', _tc("test_a"))),
            (
                "skipped_mismatch",
                _wrap('name="pytest" tests="1" failures="0" errors="0" skipped="0"', _tc("test_a", skip_el)),
            ),
            (
                "compensating_suites",
                "<testsuites>"
                f'<testsuite name="s1" tests="2" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                f'<testsuite name="s2" tests="1" failures="0" errors="0">{_tc("test_b")}{_tc("test_c")}</testsuite>'
                "</testsuites>",
            ),
            (
                "orphan_testcase",
                "<testsuites>"
                f'<testsuite name="s1" tests="1" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                f'{_tc("test_orphan")}</testsuites>',
            ),
        ):
            raw = xml_body.encode("utf-8")
            xml_file = tmp_path / f"{label}.xml"
            xml_file.write_bytes(raw)
            with pytest.raises(ValueError, match=r"disagrees with observed|orphan/nested") as exc_suite:
                gate.parse_junit(xml_file)
            assert exc_suite.value is not None
            with pytest.raises(ValueError, match=r"disagrees with observed|orphan/nested"):
                gate._parse_junit_items(raw)
        return

    if case == "duplicate_nodeid_in_local_and_aggregate":
        dup_xml = _wrap('name="s1" tests="2" failures="0" errors="0"', _tc("test_dup") + _tc("test_dup"))
        dup_raw = dup_xml.encode("utf-8")
        dup_file = tmp_path / "duplicate_node.xml"
        dup_file.write_bytes(dup_raw)
        with pytest.raises(ValueError, match=r"duplicate testcase in JUnit report"):
            gate.parse_junit(dup_file)
        with pytest.raises(ValueError, match=r"duplicate testcase in JUnit report") as exc_dup:
            gate._parse_junit_items(dup_raw)
        assert exc_dup.value is not None
        return

    if case == "nested_parent_suite_and_root_counter_mismatches":
        for label, xml_body in (
            (
                "outer_suite_failures_mismatch",
                "<testsuites>"
                '<testsuite name="outer" tests="1" failures="1" errors="0">'
                f'<testsuite name="inner" tests="1" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                "</testsuite>"
                "</testsuites>",
            ),
            (
                "outer_suite_tests_mismatch",
                "<testsuites>"
                '<testsuite name="outer" tests="2" failures="0" errors="0">'
                f'<testsuite name="inner" tests="1" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                "</testsuite>"
                "</testsuites>",
            ),
            (
                "root_testsuites_counter_mismatch",
                '<testsuites tests="2" failures="0" errors="0">'
                f'<testsuite name="inner" tests="1" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                "</testsuites>",
            ),
            (
                "compensating_nested_parent_and_child",
                "<testsuites>"
                '<testsuite name="outer1" tests="2" failures="0" errors="0">'
                f'<testsuite name="inner1" tests="1" failures="0" errors="0">{_tc("test_a")}</testsuite>'
                "</testsuite>"
                '<testsuite name="outer2" tests="1" failures="0" errors="0">'
                f'<testsuite name="inner2" tests="2" failures="0" errors="0">{_tc("test_b")}{_tc("test_c")}</testsuite>'
                "</testsuite>"
                "</testsuites>",
            ),
        ):
            raw = xml_body.encode("utf-8")
            xml_file = tmp_path / f"{label}.xml"
            xml_file.write_bytes(raw)
            with pytest.raises(ValueError, match=r"disagrees with observed") as exc_nested:
                gate.parse_junit(xml_file)
            assert exc_nested.value is not None
            with pytest.raises(ValueError, match=r"disagrees with observed"):
                gate._parse_junit_items(raw)
        return

    if case == "deep_nesting_limit_and_wide_shallow_trees":
        def _deep_suite_xml(
            depth: int, *, classname: str = "t.mod", name: str = "test_d", tc_file: str = "t/mod.py"
        ) -> bytes:
            open_tags = "".join(f'<testsuite name="s{i}" tests="1" failures="0" errors="0">' for i in range(depth))
            close_tags = "</testsuite>" * depth
            tc_el = f'<testcase classname="{classname}" file="{tc_file}" name="{name}" time="0.01"/>'
            return f'<testsuites tests="1" failures="0" errors="0">{open_tags}{tc_el}{close_tags}</testsuites>'.encode()

        for ok_depth in (63, 64):
            ok_raw = _deep_suite_xml(ok_depth)
            ok_file = tmp_path / f"deep_ok_{ok_depth}.xml"
            ok_file.write_bytes(ok_raw)
            ok_ids, ok_out = gate.parse_junit(ok_file)
            assert ok_ids == ["t/mod.py::test_d"]
            assert ok_out == {"t/mod.py::test_d": "passed"}
            ok_items, _ = gate._parse_junit_items(ok_raw)
            assert ok_items == [("t/mod.py::test_d", "passed")]

        wide_suites = "".join(
            f'<testsuite name="w{i}" tests="1" failures="0" errors="0">{_tc(f"test_w{i}")}</testsuite>'
            for i in range(100)
        )
        wide_raw = f'<testsuites tests="100" failures="0" errors="0">{wide_suites}</testsuites>'.encode()
        wide_file = tmp_path / "wide_100.xml"
        wide_file.write_bytes(wide_raw)
        wide_ids, wide_out = gate.parse_junit(wide_file)
        assert len(wide_ids) == 100 and len(wide_out) == 100
        wide_items, _ = gate._parse_junit_items(wide_raw)
        assert len(wide_items) == 100

        for bad_depth in (65, sys.getrecursionlimit() + 50):
            bad_raw = _deep_suite_xml(bad_depth)
            bad_file = tmp_path / f"deep_bad_{bad_depth}.xml"
            bad_file.write_bytes(bad_raw)
            with pytest.raises(ValueError, match=r"exceeds limit") as exc_depth:
                gate.parse_junit(bad_file)
            assert exc_depth.value is not None
            with pytest.raises(ValueError, match=r"exceeds limit"):
                gate._parse_junit_items(bad_raw)

        # Terminal receipt rejection via local run_gate and aggregate_partition_receipts.
        local_tmp = tmp_path / "local_gate"
        local_tmp.mkdir()
        deep_local_xml = _deep_suite_xml(65, classname="t.test_a", name="test_a", tc_file="t/test_a.py").decode("utf-8")

        class _DeepJunitRunner(FakeRunner):
            def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
                rc, out, secs = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
                if self.key(list(cmd)) == "pytest":
                    junit_arg = next(a for a in cmd if a.startswith("--junitxml=")).split("=", 1)[1]
                    Path(junit_arg).write_text(deep_local_xml, encoding="utf-8")
                return rc, out, secs

        local_receipt = run_with(local_tmp, monkeypatch, _DeepJunitRunner(local_tmp, codes={}))
        assert local_receipt["accepted"] is False
        assert any("exceeds limit" in r for r in local_receipt.get("reasons", [])), local_receipt.get("reasons")

        workers_dir = tmp_path / "agg_deep_workers"
        tc0 = ["tests/test_a.py::t0"]
        _make_worker_attempt(workers_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
        att_dir = workers_dir / "part-0" / "attempt-mock-0"
        deep_agg_bytes = _deep_suite_xml(65, classname="tests.test_a", name="t0", tc_file="tests/test_a.py")
        (att_dir / "junit-shard-0.xml").write_bytes(deep_agg_bytes)
        w_rcpt = json.loads((att_dir / "receipt.json").read_text(encoding="utf-8"))
        w_rcpt["evidence"]["manifest"]["junit-shard-0.xml"] = digest_bytes(deep_agg_bytes)
        del w_rcpt["receipt_digest"]
        w_rcpt["receipt_digest"] = digest_bytes(canonical_json(w_rcpt))
        (att_dir / "receipt.json").write_text(json.dumps(w_rcpt, indent=2), encoding="utf-8")
        agg_receipt, _ = gate.aggregate_partition_receipts(
            workers_dir, python="3.14", partition_count=1, evidence_dir=tmp_path / "agg_deep_ev"
        )
        assert agg_receipt["accepted"] is False
        agg_reasons = agg_receipt.get("reasons")
        assert isinstance(agg_reasons, list) and any(
            isinstance(r, str) and "exceeds limit" in r for r in agg_reasons
        ), agg_reasons
        return

    if case == "unknown_encoding_terminal_receipt_in_local_and_aggregate":
        def _enc_xml(enc: str, *, classname: str, tc_file: str, name: str) -> bytes:
            return (
                f'<?xml version="1.0" encoding="{enc}"?>'
                f'<testsuites tests="1" failures="0" errors="0">'
                f'<testsuite name="s" tests="1" failures="0" errors="0">'
                f'<testcase classname="{classname}" file="{tc_file}" name="{name}" time="0.01"/>'
                f"</testsuite></testsuites>"
            ).encode("ascii")

        bad_agg_bytes = _enc_xml("unknown-encoding", classname="tests.test_a", tc_file="tests/test_a.py", name="t0")
        good_agg_bytes = _enc_xml("utf-8", classname="tests.test_a", tc_file="tests/test_a.py", name="t0")
        bad_file = tmp_path / "bad_enc.xml"
        bad_file.write_bytes(bad_agg_bytes)
        with pytest.raises(LookupError, match=r"unknown encoding"):
            gate.parse_junit(bad_file)
        with pytest.raises(LookupError, match=r"unknown encoding"):
            gate._parse_junit_items(bad_agg_bytes)
        good_file = tmp_path / "good_enc.xml"
        good_file.write_bytes(good_agg_bytes)
        assert gate.parse_junit(good_file) == (["tests/test_a.py::t0"], {"tests/test_a.py::t0": "passed"})
        assert gate._parse_junit_items(good_agg_bytes)[0] == [("tests/test_a.py::t0", "passed")]

        class _EncJunitRunner(FakeRunner):
            def __init__(self, root_dir: Path, payload: bytes) -> None:
                super().__init__(root_dir, codes={})
                self._payload = payload

            def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
                rc, out, secs = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
                if self.key(list(cmd)) == "pytest":
                    junit_arg = next(a for a in cmd if a.startswith("--junitxml=")).split("=", 1)[1]
                    Path(junit_arg).write_bytes(self._payload)
                return rc, out, secs

        bad_local_bytes = _enc_xml("unknown-encoding", classname="t.test_a", tc_file="t/test_a.py", name="test_a")
        good_local_bytes = _enc_xml("utf-8", classname="t.test_a", tc_file="t/test_a.py", name="test_a")
        monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))

        local_bad_tmp = tmp_path / "local_bad_enc"
        local_bad_tmp.mkdir()
        local_bad_ev = tmp_path / "local_bad_ev"
        monkeypatch.setattr(gate, "run", _EncJunitRunner(local_bad_tmp, bad_local_bytes))
        local_bad_rcpt, _ = gate.run_gate(local_bad_tmp / "repo", "3.14", evidence_dir=local_bad_ev)
        assert local_bad_rcpt["accepted"] is False
        assert any("unknown encoding" in r for r in cast(list[str], local_bad_rcpt["reasons"]))
        local_bad_attempts = list(local_bad_ev.glob("attempt-*/receipt.json"))
        assert len(local_bad_attempts) == 1
        local_bad_disk = json.loads(local_bad_attempts[0].read_text(encoding="utf-8"))
        assert local_bad_disk["accepted"] is False
        assert any("unknown encoding" in r for r in local_bad_disk["reasons"])

        local_good_tmp = tmp_path / "local_good_enc"
        local_good_tmp.mkdir()
        local_good_ev = tmp_path / "local_good_ev"
        monkeypatch.setattr(gate, "run", _EncJunitRunner(local_good_tmp, good_local_bytes))
        local_good_rcpt, _ = gate.run_gate(local_good_tmp / "repo", "3.14", evidence_dir=local_good_ev)
        assert local_good_rcpt["accepted"] is True, local_good_rcpt.get("reasons")
        local_good_disk = json.loads(next(local_good_ev.glob("attempt-*/receipt.json")).read_text(encoding="utf-8"))
        assert local_good_disk["accepted"] is True and local_good_disk["reasons"] == []
        assert local_good_disk["counts"]["passed"] == 1

        def _write_agg_worker(base_dir: Path, payload: bytes) -> None:
            tc0 = ["tests/test_a.py::t0"]
            _make_worker_attempt(base_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
            att_dir = base_dir / "part-0" / "attempt-mock-0"
            (att_dir / "junit-shard-0.xml").write_bytes(payload)
            w_rcpt = json.loads((att_dir / "receipt.json").read_text(encoding="utf-8"))
            w_rcpt["evidence"]["manifest"]["junit-shard-0.xml"] = digest_bytes(payload)
            del w_rcpt["receipt_digest"]
            w_rcpt["receipt_digest"] = digest_bytes(canonical_json(w_rcpt))
            (att_dir / "receipt.json").write_text(json.dumps(w_rcpt, indent=2), encoding="utf-8")

        agg_bad_workers = tmp_path / "agg_bad_enc_workers"
        agg_bad_ev = tmp_path / "agg_bad_enc_ev"
        _write_agg_worker(agg_bad_workers, bad_agg_bytes)
        agg_receipt, _ = gate.aggregate_partition_receipts(
            agg_bad_workers, python="3.14", partition_count=1, evidence_dir=agg_bad_ev
        )
        assert agg_receipt["accepted"] is False
        assert any(
            isinstance(r, str) and "unknown encoding" in r for r in cast(list[object], agg_receipt["reasons"])
        ), agg_receipt.get("reasons")
        agg_bad_attempts = list(agg_bad_ev.glob("attempt-*/receipt.json"))
        assert len(agg_bad_attempts) == 1
        agg_bad_disk = json.loads(agg_bad_attempts[0].read_text(encoding="utf-8"))
        assert agg_bad_disk["accepted"] is False
        assert any("unknown encoding" in r for r in agg_bad_disk["reasons"])

        agg_good_workers = tmp_path / "agg_good_enc_workers"
        agg_good_ev = tmp_path / "agg_good_enc_ev"
        _write_agg_worker(agg_good_workers, good_agg_bytes)
        agg_good_rcpt, _ = gate.aggregate_partition_receipts(
            agg_good_workers, python="3.14", partition_count=1, evidence_dir=agg_good_ev
        )
        assert agg_good_rcpt["accepted"] is True, agg_good_rcpt.get("reasons")
        agg_good_disk = json.loads(next(agg_good_ev.glob("attempt-*/receipt.json")).read_text(encoding="utf-8"))
        assert agg_good_disk["accepted"] is True and agg_good_disk["reasons"] == []
        assert agg_good_disk["counts"]["passed"] == 1
        return

    # Positive twin: allowed metadata + pass/fail/skip/xfail + valid leaf and nested parent suite totals.
    meta_xml = (
        "<testsuites>"
        '<testsuite name="pytest" tests="4" failures="1" errors="0" skipped="2">'
        + _tc(
            "test_pass",
            '<properties><property name="k" value="v"/></properties>'
            "<system-out>ok</system-out><system-err>e</system-err>",
            extra_attr=' time="0.12"',
        )
        + _tc(
            "test_fail",
            '<failure message="boom">E boom</failure><system-err>dbg</system-err>',
            extra_attr=' time="0.25"',
        )
        + _tc("test_skip", '<skipped type="pytest.skip">skip</skipped>', extra_attr=' time="0.01"')
        + _tc("test_xfail", '<skipped type="pytest.xfail">xfail</skipped>', extra_attr=' time="0.02"')
        + "</testsuite>"
        "</testsuites>"
    )
    meta_raw = meta_xml.encode("utf-8")
    meta_file = tmp_path / "valid_meta.xml"
    meta_file.write_bytes(meta_raw)
    ids, outcomes = gate.parse_junit(meta_file)
    assert ids == ["t/mod.py::test_pass", "t/mod.py::test_fail", "t/mod.py::test_skip", "t/mod.py::test_xfail"]
    assert outcomes == {
        "t/mod.py::test_pass": "passed",
        "t/mod.py::test_fail": "failed",
        "t/mod.py::test_skip": "skipped",
        "t/mod.py::test_xfail": "xfailed",
    }
    items, total_time = gate._parse_junit_items(meta_raw)
    assert items == [(nid, outcomes[nid]) for nid in ids]
    assert total_time == pytest.approx(0.40)

    t_n1 = _tc("test_n1", extra_attr=' time="0.10"')
    t_n2 = _tc("test_n2", fail_el, extra_attr=' time="0.20"')
    nested_ok = (
        '<testsuites tests="2" failures="1" errors="0" skipped="0">'
        '<testsuite name="outer" tests="2" failures="1" errors="0" skipped="0">'
        f'<testsuite name="inner1" tests="1" failures="0" errors="0">{t_n1}</testsuite>'
        f'<testsuite name="inner2" tests="1" failures="1" errors="0">{t_n2}</testsuite>'
        "</testsuite>"
        "</testsuites>"
    )
    nested_raw = nested_ok.encode("utf-8")
    nested_file = tmp_path / "valid_nested.xml"
    nested_file.write_bytes(nested_raw)
    n_ids, n_out = gate.parse_junit(nested_file)
    assert n_ids == ["t/mod.py::test_n1", "t/mod.py::test_n2"]
    assert n_out == {"t/mod.py::test_n1": "passed", "t/mod.py::test_n2": "failed"}
    n_items, n_time = gate._parse_junit_items(nested_raw)
    assert n_items == [(nid, n_out[nid]) for nid in n_ids]
    assert n_time == pytest.approx(0.30)


@pytest.mark.parametrize(
    "case",
    [
        "junit_time_unparseable_string",
        "junit_time_negative_or_non_finite",
        "junit_time_single_report_sum_overflow",
        "aggregate_cross_partition_junit_time_overflow",
        "aggregate_worker_sum_seconds_overflow",
        "aggregate_worker_time_int_overflow",
        "aggregate_worker_phase_name_unhashable",
        "aggregate_worker_phase_order_and_duplicate_checks",
        "aggregate_worker_phase_exit_code_non_int_rejected",
        "aggregate_worker_manifest_non_dict_scalar",
        "aggregate_workers_discovery_rglob_oserror",
        "aggregate_worker_dir_resolve_oserror",
        "aggregate_manifest_inventory_rglob_oserror",
        "aggregate_collected_full_is_file_oserror",
        "aggregate_collected_partition_is_file_oserror",
        "aggregate_non_canonical_worker_receipt_json",
        "aggregate_non_canonical_collected_full_json",
        "local_read_report_oserror",
        "aggregate_manifest_artifact_read_oserror",
        "aggregate_worker_receipt_recursion_error",
        "aggregate_collected_full_recursion_error",
        "aggregate_collected_partition_recursion_error",
        "positive_finite_canonical_local_and_aggregate",
    ],
)
def test_r36_gate_receipt_guards_never_escape_before_terminal_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """R36/R37 (R34-02): Non-finite timings, worker anomalies, OSError, and RecursionError keep receipts written."""

    def _single_suite_xml(cases: list[tuple[str, str | None]]) -> bytes:
        inner = "".join(
            f'<testcase classname="tests.test_a" file="tests/test_a.py" name="{n}"'
            + (f' time="{t}"' if t is not None else "")
            + "/>"
            for n, t in cases
        )
        return (
            f'<?xml version="1.0" encoding="utf-8"?>'
            f'<testsuites tests="{len(cases)}" failures="0" errors="0">'
            f'<testsuite name="s" tests="{len(cases)}" failures="0" errors="0">{inner}</testsuite></testsuites>'
        ).encode()

    def _resign_worker_receipt(
        base_dir: Path,
        part_idx: int,
        mutator: Any,
    ) -> Path:
        att_dir = base_dir / f"part-{part_idx}" / f"attempt-mock-{part_idx}"
        w_rcpt = json.loads((att_dir / "receipt.json").read_text(encoding="utf-8"))
        mutator(w_rcpt)
        del w_rcpt["receipt_digest"]
        w_rcpt["receipt_digest"] = digest_bytes(canonical_json(w_rcpt))
        (att_dir / "receipt.json").write_text(json.dumps(w_rcpt, indent=2), encoding="utf-8")
        return att_dir

    def _rewrite_worker_file(
        base_dir: Path,
        part_idx: int,
        *,
        rel: str,
        payload: bytes,
        test_job_s: float | None = None,
        update_manifest: bool = True,
    ) -> Path:
        att_dir = base_dir / f"part-{part_idx}" / f"attempt-mock-{part_idx}"
        target = att_dir / rel
        target.write_bytes(payload)

        def _mutate(w_rcpt: dict[str, Any]) -> None:
            if update_manifest:
                w_rcpt["evidence"]["manifest"][rel] = digest_bytes(payload)
            if test_job_s is not None:
                w_rcpt["test_job_seconds"] = test_job_s

        return _resign_worker_receipt(base_dir, part_idx, _mutate)

    def _read_only_attempt_receipt(ev_dir: Path) -> dict[str, Any]:
        attempts = list(ev_dir.glob("attempt-*/receipt.json"))
        assert len(attempts) == 1, f"expected 1 attempt receipt under {ev_dir}, found {attempts}"
        disk = cast(dict[str, Any], json.loads(attempts[0].read_text(encoding="utf-8")))
        stored_digest = disk.get("receipt_digest")
        assert isinstance(stored_digest, str) and stored_digest.startswith("sha256:"), stored_digest
        body = {k: v for k, v in disk.items() if k != "receipt_digest"}
        assert stored_digest == digest_bytes(canonical_json(body)), "on-disk receipt_digest mismatch"
        return disk

    class _LocalJunitBytesRunner(FakeRunner):
        def __init__(self, root_dir: Path, payload: bytes) -> None:
            super().__init__(root_dir, codes={})
            self._payload = payload

        def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
            rc, out, secs = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
            if self.key(list(cmd)) == "pytest":
                junit_arg = next(a for a in cmd if a.startswith("--junitxml=")).split("=", 1)[1]
                Path(junit_arg).write_bytes(self._payload)
            return rc, out, secs

    if case == "junit_time_unparseable_string":
        bad_xml = _single_suite_xml([("t0", "not-a-float")])
        with pytest.raises(ValueError, match=r"invalid JUnit testcase time"):
            gate._parse_junit_items(bad_xml)

        w_dir = tmp_path / "w_bad_time_str"
        ev_dir = tmp_path / "ev_bad_time_str"
        ids = ["tests/test_a.py::t0"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        _rewrite_worker_file(w_dir, 0, rel="junit-shard-0.xml", payload=bad_xml)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("invalid JUnit" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "junit_time_negative_or_non_finite":
        for bad_t in ("-0.5", "nan", "inf", "-inf", "1e309"):
            bad_xml = _single_suite_xml([("t0", bad_t)])
            with pytest.raises(ValueError, match=r"non-finite or negative JUnit testcase time"):
                gate._parse_junit_items(bad_xml)

        for label, bad_t in (("neg", "-0.5"), ("nan", "nan")):
            w_dir = tmp_path / f"w_{label}"
            ev_dir = tmp_path / f"ev_{label}"
            ids = ["tests/test_a.py::t0"]
            _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
            _rewrite_worker_file(w_dir, 0, rel="junit-shard-0.xml", payload=_single_suite_xml([("t0", bad_t)]))
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_dir)
            assert disk["accepted"] is False
            assert any("invalid JUnit" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "junit_time_single_report_sum_overflow":
        overflow_xml = _single_suite_xml([("t0", "1e308"), ("t1", "1e308")])
        with pytest.raises(ValueError, match=r"overflowed to non-finite float"):
            gate._parse_junit_items(overflow_xml)

        w_dir = tmp_path / "w_sum_ovf_report"
        ev_dir = tmp_path / "ev_sum_ovf_report"
        ids = ["tests/test_a.py::t0", "tests/test_a.py::t1"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        _rewrite_worker_file(w_dir, 0, rel="junit-shard-0.xml", payload=overflow_xml)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("invalid JUnit" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_cross_partition_junit_time_overflow":
        w_dir = tmp_path / "w_cross_junit_ovf"
        ev_dir = tmp_path / "ev_cross_junit_ovf"
        tc0 = ["tests/test_a.py::t0"]
        tc1 = ["tests/test_b.py::t1"]
        full = tc0 + tc1
        _make_worker_attempt(w_dir, 0, 2, 10.0, tc0, full_inventory=full)
        _make_worker_attempt(w_dir, 1, 2, 10.0, tc1, full_inventory=full)
        x0 = _single_suite_xml([("t0", "1e308")])
        x1 = (
            b'<?xml version="1.0" encoding="utf-8"?><testsuites tests="1" failures="0" errors="0">'
            b'<testsuite name="s1" tests="1" failures="0" errors="0">'
            b'<testcase classname="tests.test_b" file="tests/test_b.py" name="t1" time="1e308"/>'
            b"</testsuite></testsuites>"
        )
        _rewrite_worker_file(w_dir, 0, rel="junit-shard-0.xml", payload=x0)
        _rewrite_worker_file(w_dir, 1, rel="junit-shard-0.xml", payload=x1)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=2, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert math.isfinite(float(disk["total_junit_seconds"]))
        assert any("non-finite or overflowed JUnit total time" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_sum_seconds_overflow":
        w_dir = tmp_path / "w_sum_ovf"
        ev_dir = tmp_path / "ev_sum_ovf"
        tc0 = ["tests/test_a.py::t0"]
        tc1 = ["tests/test_b.py::t1"]
        full = tc0 + tc1
        _make_worker_attempt(w_dir, 0, 2, 10.0, tc0, full_inventory=full)
        _make_worker_attempt(w_dir, 1, 2, 10.0, tc1, full_inventory=full)
        for p_idx in (0, 1):
            _resign_worker_receipt(w_dir, p_idx, lambda r: r.__setitem__("test_job_seconds", 1e308))
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=2, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert disk["worker_sum_seconds"] is None
        assert any("worker_sum_seconds overflowed" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_time_int_overflow":
        ids = ["tests/test_a.py::t0"]
        for label, bad_int in (("pos_overflow", 10**400), ("neg_overflow", -(10**400))):
            w_dir = tmp_path / f"w_time_{label}"
            ev_dir = tmp_path / f"ev_time_{label}"
            _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
            _resign_worker_receipt(w_dir, 0, lambda r, v=bad_int: r.__setitem__("test_job_seconds", v))
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_dir)
            assert disk["accepted"] is False
            assert disk["test_job_seconds"] is None
            assert disk["worker_test_job_seconds"] == []
            assert any("non-numeric or non-finite test_job_seconds" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_phase_name_unhashable":
        ids = ["tests/test_a.py::t0"]
        for label, bad_phases in (
            ("list_name", [{"name": ["lint"], "exit_code": 0}]),
            ("dict_name", [{"name": {"k": 1}, "exit_code": 0}]),
        ):
            w_dir = tmp_path / f"w_phase_{label}"
            ev_dir = tmp_path / f"ev_phase_{label}"
            _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
            _resign_worker_receipt(w_dir, 0, lambda r, v=bad_phases: r.__setitem__("phases", v))
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_dir)
            assert disk["accepted"] is False
            assert any("invalid gate phase entry" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_phase_order_and_duplicate_checks":
        ids = ["tests/test_a.py::t0"]
        w_ok = tmp_path / "w_phase_reordered"
        ev_ok = tmp_path / "ev_phase_reordered"
        _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
        reordered = [
            {"name": "pytest", "exit_code": 0},
            {"name": "lint-imports", "exit_code": 0},
            {"name": "mypy", "exit_code": 0},
            {"name": "ruff", "exit_code": 0},
        ]
        _resign_worker_receipt(w_ok, 0, lambda r: r.__setitem__("phases", reordered))
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
        assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
        disk_ok = _read_only_attempt_receipt(ev_ok)
        assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

        extra_dup = [*reordered, {"name": "pytest", "exit_code": 0}]
        dup_replacing_missing = [
            {"name": "ruff", "exit_code": 0},
            {"name": "ruff", "exit_code": 0},
            {"name": "mypy", "exit_code": 0},
            {"name": "pytest", "exit_code": 0},
        ]
        for label, bad_phases in (
            ("extra_duplicate", extra_dup),
            ("duplicate_replacing_missing", dup_replacing_missing),
        ):
            w_bad = tmp_path / f"w_phase_{label}"
            ev_bad = tmp_path / f"ev_phase_{label}"
            _make_worker_attempt(w_bad, 0, 1, 10.0, ids, full_inventory=ids)
            _resign_worker_receipt(w_bad, 0, lambda r, v=bad_phases: r.__setitem__("phases", v))
            rcpt, _ = gate.aggregate_partition_receipts(w_bad, python="3.14", partition_count=1, evidence_dir=ev_bad)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_bad)
            assert disk["accepted"] is False
            assert any("missing or duplicate required gate phases" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_phase_exit_code_non_int_rejected":
        ids = ["tests/test_a.py::t0"]
        w_ok = tmp_path / "w_exit_int_ok"
        ev_ok = tmp_path / "ev_exit_int_ok"
        _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
        assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
        disk_ok = _read_only_attempt_receipt(ev_ok)
        assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

        for label, bad_code in (("bool_false", False), ("float_zero", 0.0)):
            w_bad = tmp_path / f"w_exit_{label}"
            ev_bad = tmp_path / f"ev_exit_{label}"
            _make_worker_attempt(w_bad, 0, 1, 10.0, ids, full_inventory=ids)

            def _set_exit(r: dict[str, Any], code: object = bad_code) -> None:
                for ph in r["phases"]:
                    if ph["name"] == "pytest":
                        ph["exit_code"] = code

            _resign_worker_receipt(w_bad, 0, _set_exit)
            rcpt, _ = gate.aggregate_partition_receipts(w_bad, python="3.14", partition_count=1, evidence_dir=ev_bad)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_bad)
            assert disk["accepted"] is False
            assert any("phase pytest failed" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_manifest_non_dict_scalar":
        ids = ["tests/test_a.py::t0"]
        for label, bad_manifest, exp_reason in (
            ("int_scalar", 1, "missing evidence manifest"),
            ("str_scalar", "bad", "missing evidence manifest"),
            ("list_manifest", ["junit-shard-0.xml"], "missing evidence manifest"),
            ("nul_key", {"a\x00b": "sha256:0"}, "invalid evidence manifest entry"),
        ):
            w_dir = tmp_path / f"w_manifest_{label}"
            ev_dir = tmp_path / f"ev_manifest_{label}"
            _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
            _resign_worker_receipt(
                w_dir,
                0,
                lambda r, v=bad_manifest: r["evidence"].__setitem__("manifest", v),
            )
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_dir)
            assert disk["accepted"] is False
            assert any(exp_reason in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_workers_discovery_rglob_oserror":
        ids = ["tests/test_a.py::t0"]
        w_ok = tmp_path / "w_disc_ok"
        ev_ok = tmp_path / "ev_disc_ok"
        _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
        (w_ok / "extra_subdir").mkdir()
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
        assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
        disk_ok = _read_only_attempt_receipt(ev_ok)
        assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

        w_dir = tmp_path / "w_disc_io"
        ev_dir = tmp_path / "ev_disc_io"
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        sub = w_dir / "extra_subdir"
        sub.mkdir()
        sub_res = sub.resolve()
        orig_scandir = os.scandir
        orig_resolve = Path.resolve
        orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)
        disc_hits = 0

        def _faulty_discovery_scandir(path: Any = ".") -> Any:
            nonlocal disc_hits
            if _resolve_scandir_path(path, orig_resolve) == sub_res:
                disc_hits += 1
                raise PermissionError(errno.EACCES, "injected discovery scandir error")
            return orig_scandir(path)

        monkeypatch.setattr(os, "scandir", _faulty_discovery_scandir)
        if callable(orig_nt_query):
            nt_query_fn = orig_nt_query

            def _faulty_discovery_nt_query(file_h: Any, *args: Any) -> Any:
                nonlocal disc_hits
                if _win_handle_final_path(int(file_h)) == sub_res:
                    disc_hits += 1
                    return 0xC0000022
                return nt_query_fn(file_h, *args)

            monkeypatch.setattr(gate, "_GATE_NT_QUERY_DIR", _faulty_discovery_nt_query)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        monkeypatch.undo()
        assert disc_hits >= 1
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("unreadable workers directory" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_worker_dir_resolve_oserror":
        ids = ["tests/test_a.py::t0"]
        w_dir = tmp_path / "w_res_io"
        ev_dir = tmp_path / "ev_res_io"
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        att_dir = w_dir / "part-0" / "attempt-mock-0"
        orig_resolve = Path.resolve

        def _faulty_resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
            if self == att_dir:
                raise OSError(errno.EIO, "injected worker resolve error")
            return orig_resolve(self, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", _faulty_resolve)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        monkeypatch.undo()
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("could not resolve worker directory" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_manifest_inventory_rglob_oserror":
        ids = ["tests/test_a.py::t0"]
        w_ok = tmp_path / "w_walk_ok"
        ev_ok = tmp_path / "ev_walk_ok"
        _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
        (w_ok / "part-0" / "attempt-mock-0" / "extra_subdir").mkdir()
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
        assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
        disk_ok = _read_only_attempt_receipt(ev_ok)
        assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

        w_dir = tmp_path / "w_walk_io"
        ev_dir = tmp_path / "ev_walk_io"
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        att_dir = w_dir / "part-0" / "attempt-mock-0"
        sub = att_dir / "extra_subdir"
        sub.mkdir()
        sub_res = sub.resolve()
        orig_scandir = os.scandir
        orig_resolve = Path.resolve
        orig_validate = gate._validate_worker_fields
        orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)
        discovery_saw_sub = False
        manifest_phase = False
        manifest_hits = 0

        def _mark_manifest_phase(w_obj: dict[str, object], w_pfx: str) -> Any:
            nonlocal manifest_phase
            res = orig_validate(w_obj, w_pfx)
            manifest_phase = True
            return res

        def _faulty_manifest_scandir(path: Any = ".") -> Any:
            nonlocal discovery_saw_sub, manifest_hits
            resolved_scan = _resolve_scandir_path(path, orig_resolve)
            if resolved_scan is not None and _same_path_exact_components(resolved_scan, sub_res):
                if manifest_phase:
                    manifest_hits += 1
                    raise PermissionError(errno.EACCES, "injected manifest scandir error")
                discovery_saw_sub = True
            return orig_scandir(path)

        monkeypatch.setattr(gate, "_validate_worker_fields", _mark_manifest_phase)
        monkeypatch.setattr(os, "scandir", _faulty_manifest_scandir)
        if callable(orig_nt_query):
            nt_query_fn_m = orig_nt_query

            def _faulty_manifest_nt_query(file_h: Any, *args: Any) -> Any:
                nonlocal discovery_saw_sub, manifest_hits
                handle_path = _win_handle_final_path(int(file_h or 0))
                if handle_path is not None and _same_path_exact_components(handle_path, sub_res):
                    if manifest_phase:
                        manifest_hits += 1
                        return 0xC0000022
                    discovery_saw_sub = True
                return nt_query_fn_m(file_h, *args)

            monkeypatch.setattr(gate, "_GATE_NT_QUERY_DIR", _faulty_manifest_nt_query)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        monkeypatch.undo()
        assert discovery_saw_sub is True
        assert manifest_hits >= 1
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("unreadable worker directory" in r for r in disk["reasons"]), disk["reasons"]
        return

    def _run_inventory_read_oserror(rel_name: str) -> None:
        ids = ["tests/test_a.py::t0"]
        stem = rel_name.removesuffix(".json")
        w_dir = tmp_path / f"w_{stem}_read_io"
        ev_dir = tmp_path / f"ev_{stem}_read_io"
        _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
        target_p = w_dir / "part-0" / "attempt-mock-0" / rel_name
        if sys.platform == "win32":
            import win32con
            import win32file

            lock_handle = win32file.CreateFile(
                str(target_p),
                win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                0,
                None,
                win32con.OPEN_EXISTING,
                0,
                None,
            )
            try:
                rcpt, _ = gate.aggregate_partition_receipts(
                    w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir
                )
                assert rcpt["accepted"] is False
            finally:
                lock_handle.Close()
            allowed_errors = (
                str(PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target_p))),
                str(ctypes.WinError(32)),
                str(OSError(None, ctypes.FormatError(32), str(target_p), 32)),
            )
        else:
            orig_mode = stat.S_IMODE(target_p.stat().st_mode)
            os.chmod(target_p, 0)
            try:
                try:
                    probe_fd = os.open(target_p, os.O_RDONLY)
                except PermissionError:
                    pass
                else:
                    os.close(probe_fd)
                    pytest.skip("POSIX runner retains read access after chmod(0)")
                rcpt, _ = gate.aggregate_partition_receipts(
                    w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir
                )
                assert rcpt["accepted"] is False
            finally:
                os.chmod(target_p, orig_mode)
            allowed_errors = (str(PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(target_p))),)
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        expected_lists = [[f"partition 0: unreadable artifact {rel_name}: {err}"] for err in allowed_errors]
        assert disk["reasons"] in expected_lists, disk["reasons"]

    if case == "aggregate_collected_full_is_file_oserror":
        _run_inventory_read_oserror("collected-full.json")
        return

    if case == "aggregate_collected_partition_is_file_oserror":
        _run_inventory_read_oserror("collected-partition.json")
        return

    if case == "aggregate_non_canonical_worker_receipt_json":
        for label, raw_json_bytes in (
            ("surrogate", b'{"k": "\\ud800", "receipt_digest": "sha256:0"}'),
            ("nan", b'{"k": NaN, "receipt_digest": "sha256:0"}'),
        ):
            w_dir = tmp_path / f"w_{label}"
            ev_dir = tmp_path / f"ev_{label}"
            att = w_dir / "part-0" / "attempt-mock-0"
            att.mkdir(parents=True)
            (att / "receipt.json").write_bytes(raw_json_bytes)
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            assert rcpt["accepted"] is False
            disk = _read_only_attempt_receipt(ev_dir)
            assert disk["accepted"] is False
            assert any("non-canonical JSON" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_non_canonical_collected_full_json":
        w_dir = tmp_path / "w_noncanon_full"
        ev_dir = tmp_path / "ev_noncanon_full"
        tc0 = ["tests/test_a.py::t0"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
        raw_full = b'["tests/test_a.py::t0", "\\ud800"]'
        _rewrite_worker_file(w_dir, 0, rel="collected-full.json", payload=raw_full)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        assert any("non-canonical collected-full.json" in r for r in disk["reasons"]), disk["reasons"]
        return

    if case == "local_read_report_oserror":
        local_tmp = tmp_path / "local_io_err"
        local_tmp.mkdir()
        local_ev = tmp_path / "local_io_ev"
        good_local_xml = (
            b'<?xml version="1.0" encoding="utf-8"?><testsuites tests="1" failures="0" errors="0">'
            b'<testsuite name="s" tests="1" failures="0" errors="0">'
            b'<testcase classname="t.test_a" file="t/test_a.py" name="test_a" time="0.1"/>'
            b"</testsuite></testsuites>"
        )
        orig_read_bytes = Path.read_bytes

        def _faulty_junit_read(self: Path) -> bytes:
            if self.name.endswith("-junit.xml"):
                raise OSError(errno.EIO, "injected junit read error")
            return orig_read_bytes(self)

        monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
        monkeypatch.setattr(gate, "run", _LocalJunitBytesRunner(local_tmp, good_local_xml))
        monkeypatch.setattr(Path, "read_bytes", _faulty_junit_read)
        rcpt, _ = gate.run_gate(local_tmp / "repo", "3.14", evidence_dir=local_ev, shards=1)
        assert rcpt["accepted"] is False
        monkeypatch.undo()
        disk = _read_only_attempt_receipt(local_ev)
        assert disk["accepted"] is False
        assert any(r.startswith("junit: the report could not be read:") for r in disk["reasons"]), disk["reasons"]
        return

    if case == "aggregate_manifest_artifact_read_oserror":
        w_dir = tmp_path / "w_art_io"
        ev_dir = tmp_path / "ev_art_io"
        tc0 = ["tests/test_a.py::t0"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
        src_path = w_dir / "part-0" / "attempt-mock-0" / "source.json"
        if sys.platform == "win32":
            import win32con
            import win32file

            lock_handle = win32file.CreateFile(
                str(src_path),
                win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                0,
                None,
                win32con.OPEN_EXISTING,
                0,
                None,
            )
            try:
                rcpt, _ = gate.aggregate_partition_receipts(
                    w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir
                )
                assert rcpt["accepted"] is False
            finally:
                lock_handle.Close()
        else:
            orig_mode = stat.S_IMODE(src_path.stat().st_mode)
            os.chmod(src_path, 0)
            try:
                rcpt, _ = gate.aggregate_partition_receipts(
                    w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir
                )
                assert rcpt["accepted"] is False
            finally:
                os.chmod(src_path, orig_mode)
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False
        if sys.platform == "win32":
            allowed_errors = (
                str(PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(src_path))),
                str(ctypes.WinError(32)),
                str(OSError(None, ctypes.FormatError(32), str(src_path), 32)),
            )
        else:
            allowed_errors = (
                str(PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(src_path))),
            )
        expected_lists = [[f"partition 0: unreadable artifact source.json: {err}"] for err in allowed_errors]
        assert disk["reasons"] in expected_lists, disk["reasons"]
        return

    if case == "aggregate_worker_receipt_recursion_error":
        w_dir = tmp_path / "w_rcpt_rec"
        ev_dir = tmp_path / "ev_rcpt_rec"
        att = w_dir / "part-0" / "attempt-mock-0"
        att.mkdir(parents=True)
        depth = sys.getrecursionlimit() + 50
        (att / "receipt.json").write_bytes(b"[" * depth + b"]" * depth)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False and disk["reasons"]

        w_inj = tmp_path / "w_rcpt_rec_inj"
        ev_inj = tmp_path / "ev_rcpt_rec_inj"
        att_inj = w_inj / "part-0" / "attempt-mock-0"
        att_inj.mkdir(parents=True)
        target_bytes = b'{"sentinel": "worker_receipt"}'
        (att_inj / "receipt.json").write_bytes(target_bytes)
        target_text = target_bytes.decode("utf-8")
        orig_loads = json.loads

        def _rec_loads(s: str, *args: Any, **kwargs: Any) -> Any:
            if s == target_text:
                raise RecursionError("injected JSON recursion error")
            return orig_loads(s, *args, **kwargs)

        monkeypatch.setattr(json, "loads", _rec_loads)
        rcpt_inj, _ = gate.aggregate_partition_receipts(w_inj, python="3.14", partition_count=1, evidence_dir=ev_inj)
        assert rcpt_inj["accepted"] is False
        monkeypatch.undo()
        disk_inj = _read_only_attempt_receipt(ev_inj)
        assert disk_inj["accepted"] is False
        assert any(
            "unreadable worker receipt" in r and "RecursionError" in r for r in disk_inj["reasons"]
        ), disk_inj["reasons"]
        return

    if case == "aggregate_collected_full_recursion_error":
        w_dir = tmp_path / "w_full_rec"
        ev_dir = tmp_path / "ev_full_rec"
        tc0 = ["tests/test_a.py::t0"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
        depth = sys.getrecursionlimit() + 50
        _rewrite_worker_file(w_dir, 0, rel="collected-full.json", payload=b"[" * depth + b"]" * depth)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False and disk["reasons"]

        w_inj = tmp_path / "w_full_rec_inj"
        ev_inj = tmp_path / "ev_full_rec_inj"
        _make_worker_attempt(w_inj, 0, 1, 10.0, tc0, full_inventory=tc0)
        target_bytes = b'["sentinel/full.py::t"]'
        _rewrite_worker_file(w_inj, 0, rel="collected-full.json", payload=target_bytes)
        target_text = target_bytes.decode("utf-8")
        orig_loads = json.loads

        def _rec_loads(s: str, *args: Any, **kwargs: Any) -> Any:
            if s == target_text:
                raise RecursionError("injected JSON recursion error")
            return orig_loads(s, *args, **kwargs)

        monkeypatch.setattr(json, "loads", _rec_loads)
        rcpt_inj, _ = gate.aggregate_partition_receipts(w_inj, python="3.14", partition_count=1, evidence_dir=ev_inj)
        assert rcpt_inj["accepted"] is False
        monkeypatch.undo()
        disk_inj = _read_only_attempt_receipt(ev_inj)
        assert disk_inj["accepted"] is False
        assert any(
            "invalid collected-full.json" in r and "injected JSON recursion error" in r for r in disk_inj["reasons"]
        ), disk_inj["reasons"]
        return

    if case == "aggregate_collected_partition_recursion_error":
        w_dir = tmp_path / "w_part_rec"
        ev_dir = tmp_path / "ev_part_rec"
        tc0 = ["tests/test_a.py::t0"]
        _make_worker_attempt(w_dir, 0, 1, 10.0, tc0, full_inventory=tc0)
        depth = sys.getrecursionlimit() + 50
        _rewrite_worker_file(w_dir, 0, rel="collected-partition.json", payload=b"[" * depth + b"]" * depth)
        rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt["accepted"] is False
        disk = _read_only_attempt_receipt(ev_dir)
        assert disk["accepted"] is False and disk["reasons"]

        w_inj = tmp_path / "w_part_rec_inj"
        ev_inj = tmp_path / "ev_part_rec_inj"
        _make_worker_attempt(w_inj, 0, 1, 10.0, tc0, full_inventory=tc0)
        target_bytes = b'["sentinel/part.py::t"]'
        _rewrite_worker_file(w_inj, 0, rel="collected-partition.json", payload=target_bytes)
        target_text = target_bytes.decode("utf-8")
        orig_loads = json.loads

        def _rec_loads(s: str, *args: Any, **kwargs: Any) -> Any:
            if s == target_text:
                raise RecursionError("injected JSON recursion error")
            return orig_loads(s, *args, **kwargs)

        monkeypatch.setattr(json, "loads", _rec_loads)
        rcpt_inj, _ = gate.aggregate_partition_receipts(w_inj, python="3.14", partition_count=1, evidence_dir=ev_inj)
        assert rcpt_inj["accepted"] is False
        monkeypatch.undo()
        disk_inj = _read_only_attempt_receipt(ev_inj)
        assert disk_inj["accepted"] is False
        assert any(
            "invalid collected-partition.json" in r and "injected JSON recursion error" in r
            for r in disk_inj["reasons"]
        ), disk_inj["reasons"]
        return

    # positive_finite_canonical_local_and_aggregate
    items_zero, time_zero = gate._parse_junit_items(_single_suite_xml([("t_zero", "0"), ("t_omit", None)]))
    assert items_zero == [("tests/test_a.py::t_zero", "passed"), ("tests/test_a.py::t_omit", "passed")]
    assert time_zero == pytest.approx(0.0)

    local_tmp = tmp_path / "local_pos"
    local_tmp.mkdir()
    local_ev = tmp_path / "local_pos_ev"
    local_xml = (
        b'<?xml version="1.0" encoding="utf-8"?><testsuites tests="1" failures="0" errors="0">'
        b'<testsuite name="s" tests="1" failures="0" errors="0">'
        b'<testcase classname="t.test_a" file="t/test_a.py" name="test_a" time="0.25"/>'
        b"</testsuite></testsuites>"
    )
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(gate, "run", _LocalJunitBytesRunner(local_tmp, local_xml))
    local_rcpt, _ = gate.run_gate(local_tmp / "repo", "3.14", evidence_dir=local_ev, shards=1)
    assert local_rcpt["accepted"] is True, local_rcpt.get("reasons")
    local_disk = _read_only_attempt_receipt(local_ev)
    assert local_disk["accepted"] is True and local_disk["reasons"] == []
    assert local_disk["counts"]["passed"] == 1

    agg_w = tmp_path / "agg_pos"
    agg_ev = tmp_path / "agg_pos_ev"
    tc0 = ["tests/test_a.py::t0", "tests/test_a.py::t_zero", "tests/test_a.py::t_omit"]
    tc1 = ["tests/test_b.py::t1"]
    full = tc0 + tc1
    _make_worker_attempt(agg_w, 0, 2, 10.0, tc0, full_inventory=full)
    _make_worker_attempt(agg_w, 1, 2, 10.0, tc1, full_inventory=full)
    x0 = _single_suite_xml([("t0", "0.25"), ("t_zero", "0"), ("t_omit", None)])
    x1 = (
        b'<?xml version="1.0" encoding="utf-8"?><testsuites tests="1" failures="0" errors="0">'
        b'<testsuite name="s1" tests="1" failures="0" errors="0">'
        b'<testcase classname="tests.test_b" file="tests/test_b.py" name="t1" time="0.75"/>'
        b"</testsuite></testsuites>"
    )
    _rewrite_worker_file(agg_w, 0, rel="junit-shard-0.xml", payload=x0)
    _rewrite_worker_file(agg_w, 1, rel="junit-shard-0.xml", payload=x1)
    agg_rcpt, _ = gate.aggregate_partition_receipts(agg_w, python="3.14", partition_count=2, evidence_dir=agg_ev)
    assert agg_rcpt["accepted"] is True, agg_rcpt.get("reasons")
    agg_disk = _read_only_attempt_receipt(agg_ev)
    assert agg_disk["accepted"] is True and agg_disk["reasons"] == []
    assert agg_disk["counts"]["passed"] == 4
    assert agg_disk["total_junit_seconds"] == pytest.approx(1.0)
    assert agg_disk["worker_sum_seconds"] == pytest.approx(20.0)


@contextlib.contextmanager
def _suspend_test_scaffolding_io() -> Iterator[None]:
    global _RAW_IO_SCAFFOLD_DEPTH
    _RAW_IO_SCAFFOLD_DEPTH += 1
    try:
        yield
    finally:
        _RAW_IO_SCAFFOLD_DEPTH -= 1


def _make_dir_link(link_path: Path, target_path: Path) -> None:
    with _suspend_test_scaffolding_io():
        if sys.platform == "win32":
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            os.symlink(target_path, link_path, target_is_directory=True)


def _remove_dir_link(link_path: Path) -> None:
    if not link_path.exists() and not link_path.is_symlink():
        return
    if sys.platform == "win32":
        os.rmdir(link_path)
    else:
        link_path.unlink()


def _read_verified_attempt_receipt(ev_dir: Path) -> dict[str, Any]:
    attempts = list(ev_dir.glob("attempt-*/receipt.json"))
    assert len(attempts) == 1, f"expected 1 attempt receipt under {ev_dir}, found {attempts}"
    disk = cast(dict[str, Any], json.loads(attempts[0].read_text(encoding="utf-8")))
    stored_digest = disk.get("receipt_digest")
    assert isinstance(stored_digest, str) and stored_digest.startswith("sha256:"), stored_digest
    body = {k: v for k, v in disk.items() if k != "receipt_digest"}
    assert stored_digest == digest_bytes(canonical_json(body)), "on-disk receipt_digest mismatch"
    return disk


_RAW_IO_AUDIT_LISTENERS: list[Callable[[str, tuple[Any, ...]], None]] = []
_RAW_IO_AUDIT_INSTALLED = False
_RAW_IO_SCAFFOLD_DEPTH = 0

if sys.platform == "win32":
    import msvcrt

    _OBS_K32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _OBS_INVALID_HANDLE = ctypes.c_void_p(-1).value
    _OBS_GET_FINAL_PATH = _OBS_K32.GetFinalPathNameByHandleW
    _OBS_GET_FINAL_PATH.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    _OBS_GET_FINAL_PATH.restype = wintypes.DWORD
    _OBS_CREATE_FILE_W = _OBS_K32.CreateFileW
    _OBS_CREATE_FILE_W.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _OBS_CREATE_FILE_W.restype = wintypes.HANDLE


def _dispatch_raw_io_audit(event: str, args: tuple[Any, ...]) -> None:
    if not _RAW_IO_AUDIT_LISTENERS:
        return
    for cb in tuple(_RAW_IO_AUDIT_LISTENERS):
        cb(event, args)


def _win_handle_final_path(handle: int) -> Path | None:
    if sys.platform == "win32":
        if handle == 0 or handle == _OBS_INVALID_HANDLE:
            return None
        needed = int(_OBS_GET_FINAL_PATH(wintypes.HANDLE(handle), None, 0, 0))
        if needed == 0:
            return None
        buf = ctypes.create_unicode_buffer(needed + 1)
        written = int(_OBS_GET_FINAL_PATH(wintypes.HANDLE(handle), buf, needed + 1, 0))
        if written == 0 or written >= needed + 1:
            return None
        raw = buf.value
        if raw.startswith("\\\\?\\UNC\\"):
            raw = "\\\\" + raw[8:]
        elif raw.startswith("\\\\?\\"):
            raw = raw[4:]
        return Path(raw)
    return None


def _fd_final_path(fd: int) -> Path | None:
    if sys.platform == "win32":
        try:
            handle = msvcrt.get_osfhandle(fd)
        except OSError:
            return None
        return _win_handle_final_path(int(handle))
    if sys.platform == "darwin":
        try:
            fcntl_mod: Any = importlib.import_module("fcntl")
            buf = bytes(1024)
            res = fcntl_mod.fcntl(fd, getattr(fcntl_mod, "F_GETPATH", 50), buf)
            raw_bytes = res.split(b"\x00", 1)[0]
            return Path(os.fsdecode(raw_bytes)) if raw_bytes else None
        except OSError:
            return None
    try:
        return Path(os.readlink(f"/proc/self/fd/{fd}"))
    except OSError:
        return None


def _same_path_exact_components(lhs: Path, rhs: Path) -> bool:
    if not lhs.parts or not rhs.parts:
        return lhs == rhs
    if os.name == "nt":
        return os.path.normcase(lhs.parts[0]) == os.path.normcase(rhs.parts[0]) and lhs.parts[1:] == rhs.parts[1:]
    return lhs.parts == rhs.parts


def _is_within_exact_components(path: Path, root: Path) -> bool:
    if not path.parts or not root.parts or len(path.parts) < len(root.parts):
        return False
    if os.name == "nt":
        return (
            os.path.normcase(path.parts[0]) == os.path.normcase(root.parts[0])
            and path.parts[1 : len(root.parts)] == root.parts[1:]
        )
    return path.parts[: len(root.parts)] == root.parts


def _resolve_scandir_path(path: Any, orig_resolve: Callable[..., Path]) -> Path | None:
    if isinstance(path, int):
        return _fd_final_path(path)
    try:
        return orig_resolve(Path(os.fsdecode(path)))
    except OSError:
        return Path(os.fsdecode(path))


def _forbidden_io_events(events: list[tuple[str, Path]], outside_res: Path) -> list[tuple[str, Path]]:
    return [
        (kind, p)
        for kind, p in events
        if kind.startswith("unknown_") or _is_within_exact_components(p, outside_res)
    ]


@contextlib.contextmanager
def _observe_raw_file_io(
    monkeypatch: pytest.MonkeyPatch,
    orig_resolve: Callable[..., Path],
) -> Iterator[list[tuple[str, Path]]]:
    global _RAW_IO_AUDIT_INSTALLED
    if not _RAW_IO_AUDIT_INSTALLED:
        sys.addaudithook(_dispatch_raw_io_audit)
        _RAW_IO_AUDIT_INSTALLED = True

    events: list[tuple[str, Path]] = []
    orig_read = os.read
    orig_os_open = os.open
    orig_io_open = io.open
    orig_fdopen = os.fdopen
    orig_path_open = Path.open
    prev_scandir = os.scandir
    prev_gate_create = getattr(gate, "_GATE_CREATE_FILE_W", None)
    prev_gate_nt_create = getattr(gate, "_GATE_NT_CREATE_FILE", None)
    prev_gate_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)
    in_hook = False
    nofollow_flag = getattr(os, "O_NOFOLLOW", 0)

    def _safe_res(p: Path) -> Path:
        try:
            return orig_resolve(p)
        except OSError:
            return p

    class _ObservedReadStream:
        def __init__(self, inner: Any, fp: Path) -> None:
            self._inner = inner
            self._fp = fp

        def _record(self, size: int) -> None:
            if size > 0:
                events.append(("file_read", self._fp))

        def read(self, *args: Any, **kwargs: Any) -> Any:
            data = self._inner.read(*args, **kwargs)
            self._record(len(data))
            return data

        def read1(self, *args: Any, **kwargs: Any) -> Any:
            data = self._inner.read1(*args, **kwargs)
            self._record(len(data))
            return data

        def readline(self, *args: Any, **kwargs: Any) -> Any:
            data = self._inner.readline(*args, **kwargs)
            self._record(len(data))
            return data

        def readlines(self, *args: Any, **kwargs: Any) -> list[Any]:
            lines = self._inner.readlines(*args, **kwargs)
            self._record(sum(len(line) for line in lines))
            return cast(list[Any], lines)

        def readinto(self, buffer: Any) -> Any:
            count = self._inner.readinto(buffer)
            if isinstance(count, int):
                self._record(count)
            return count

        def readinto1(self, buffer: Any) -> Any:
            count = self._inner.readinto1(buffer)
            if isinstance(count, int):
                self._record(count)
            return count

        def readall(self) -> Any:
            data = self._inner.readall()
            self._record(len(data))
            return data

        def peek(self, *args: Any, **kwargs: Any) -> Any:
            data = self._inner.peek(*args, **kwargs)
            self._record(len(data))
            return data

        def detach(self) -> "_ObservedReadStream":
            return _ObservedReadStream(self._inner.detach(), self._fp)

        @property
        def buffer(self) -> "_ObservedReadStream":
            return _ObservedReadStream(self._inner.buffer, self._fp)

        @property
        def raw(self) -> "_ObservedReadStream":
            return _ObservedReadStream(self._inner.raw, self._fp)

        def __iter__(self) -> "_ObservedReadStream":
            return self

        def __next__(self) -> Any:
            item = next(self._inner)
            self._record(len(item))
            return item

        def __enter__(self) -> "_ObservedReadStream":
            self._inner.__enter__()
            return self

        def __exit__(self, *exc: Any) -> Any:
            return self._inner.__exit__(*exc)

        def __getattr__(self, name: str) -> Any:
            val = getattr(self._inner, name)
            if isinstance(val, io.IOBase):
                return _ObservedReadStream(val, self._fp)
            return val

    def _maybe_wrap_stream(fh: Any, mode: object, path_hint: Path | None = None) -> Any:
        if isinstance(fh, _ObservedReadStream) or _RAW_IO_SCAFFOLD_DEPTH > 0:
            return fh
        mode_s = str(mode)
        if "r" not in mode_s and "+" not in mode_s:
            return fh
        fp: Path | None = None
        has_fd = False
        fd_val = -1
        try:
            fd_val = int(fh.fileno())
            has_fd = True
        except (OSError, ValueError, AttributeError):
            has_fd = False
        if has_fd:
            fp = _fd_final_path(fd_val)
            if fp is None:
                events.append(("unknown_fd", Path(f"<unknown-fd:{fd_val}>")))
        if fp is None and path_hint is not None:
            fp = _safe_res(path_hint)
        if fp is None:
            return fh
        return _ObservedReadStream(fh, fp)

    def _wrapped_io_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        fh = orig_io_open(file, mode, *args, **kwargs)
        hint = None if isinstance(file, int) else Path(os.fsdecode(file))
        return _maybe_wrap_stream(fh, mode, hint)

    def _wrapped_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        fh = orig_fdopen(fd, mode, *args, **kwargs)
        return _maybe_wrap_stream(fh, mode)

    def _wrapped_path_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        fh = orig_path_open(self, mode, *args, **kwargs)
        return _maybe_wrap_stream(fh, mode, self)

    def _wrapped_os_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        fd = orig_os_open(path, flags, mode) if dir_fd is None else orig_os_open(path, flags, mode, dir_fd=dir_fd)
        nonlocal in_hook
        if not in_hook and _RAW_IO_SCAFFOLD_DEPTH == 0:
            in_hook = True
            try:
                fp = _fd_final_path(fd)
                if fp is None:
                    events.append(("unknown_fd", Path(f"<unknown-fd:{fd}>")))
                else:
                    events.append(("posix_open", fp))
            finally:
                in_hook = False
        return fd

    def _audit_cb(event: str, args: tuple[Any, ...]) -> None:
        nonlocal in_hook
        if in_hook or _RAW_IO_SCAFFOLD_DEPTH > 0 or event != "open" or len(args) < 3:
            return
        target, mode, flags = args[0], args[1], args[2]
        in_hook = True
        try:
            if isinstance(target, int):
                fp = _fd_final_path(target)
                if fp is None:
                    events.append(("unknown_fd", Path(f"<unknown-fd:{target}>")))
                else:
                    events.append(("open_fd", fp))
                return
            if mode is None and nofollow_flag and flags is not None and (int(flags) & nofollow_flag):
                if not os.path.isabs(os.fsdecode(target)):
                    return
            p = Path(os.fsdecode(target))
            events.append(("open_path", _safe_res(p)))
        finally:
            in_hook = False

    def _wrapped_read(fd: int, n: int) -> bytes:
        data = orig_read(fd, n)
        nonlocal in_hook
        if data and not in_hook and _RAW_IO_SCAFFOLD_DEPTH == 0:
            in_hook = True
            try:
                fp = _fd_final_path(fd)
                if fp is None:
                    events.append(("unknown_fd", Path(f"<unknown-fd:{fd}>")))
                else:
                    events.append(("file_read", fp))
            finally:
                in_hook = False
        return data

    def _wrapped_scandir(path: Any = ".") -> Any:
        nonlocal in_hook
        if not in_hook and _RAW_IO_SCAFFOLD_DEPTH == 0:
            in_hook = True
            try:
                if isinstance(path, int):
                    fp = _fd_final_path(path)
                    if fp is None:
                        events.append(("unknown_fd", Path(f"<unknown-fd:{path}>")))
                    else:
                        events.append(("scandir_fd", fp))
                else:
                    events.append(("scandir_path", _safe_res(Path(os.fsdecode(path)))))
            finally:
                in_hook = False
        return prev_scandir(path)

    def _wrapped_gate_create(*args: Any) -> Any:
        assert prev_gate_create is not None
        h = prev_gate_create(*args)
        nonlocal in_hook
        if (
            sys.platform == "win32"
            and h is not None
            and h != _OBS_INVALID_HANDLE
            and not in_hook
            and _RAW_IO_SCAFFOLD_DEPTH == 0
        ):
            in_hook = True
            try:
                fp = _win_handle_final_path(int(h))
                if fp is None:
                    events.append(("unknown_handle", Path(f"<unknown-handle:{int(h)}>")))
                else:
                    events.append(("win_create_file", fp))
            finally:
                in_hook = False
        return h

    def _wrapped_gate_nt_create(file_handle_ref: Any, *rest: Any) -> Any:
        assert prev_gate_nt_create is not None
        status = prev_gate_nt_create(file_handle_ref, *rest)
        nonlocal in_hook
        if sys.platform == "win32" and (int(status) & 0xFFFFFFFF) == 0 and not in_hook and _RAW_IO_SCAFFOLD_DEPTH == 0:
            in_hook = True
            try:
                h_val = int(ctypes.cast(file_handle_ref, ctypes.POINTER(wintypes.HANDLE)).contents.value or 0)
                if h_val:
                    fp = _win_handle_final_path(h_val)
                    if fp is None:
                        events.append(("unknown_handle", Path(f"<unknown-handle:{h_val}>")))
                    else:
                        events.append(("win_nt_create_file", fp))
            finally:
                in_hook = False
        return status

    def _wrapped_gate_nt_query(file_handle: Any, *rest: Any) -> Any:
        assert prev_gate_nt_query is not None
        nonlocal in_hook
        if sys.platform == "win32" and not in_hook and _RAW_IO_SCAFFOLD_DEPTH == 0:
            in_hook = True
            try:
                h_val = int(file_handle or 0)
                fp = _win_handle_final_path(h_val)
                if fp is None:
                    events.append(("unknown_handle", Path(f"<unknown-handle:{h_val}>")))
                else:
                    events.append(("win_nt_query_dir", fp))
            finally:
                in_hook = False
        return prev_gate_nt_query(file_handle, *rest)

    _RAW_IO_AUDIT_LISTENERS.append(_audit_cb)
    with monkeypatch.context() as mp:
        mp.setattr(io, "open", _wrapped_io_open)
        mp.setattr(builtins, "open", _wrapped_io_open)
        mp.setattr(os, "fdopen", _wrapped_fdopen)
        mp.setattr(Path, "open", _wrapped_path_open)
        mp.setattr(os, "open", _wrapped_os_open)
        mp.setattr(os, "read", _wrapped_read)
        mp.setattr(os, "scandir", _wrapped_scandir)
        if sys.platform == "win32":
            if prev_gate_create is not None:
                mp.setattr(gate, "_GATE_CREATE_FILE_W", _wrapped_gate_create)
            if prev_gate_nt_create is not None:
                mp.setattr(gate, "_GATE_NT_CREATE_FILE", _wrapped_gate_nt_create)
            if prev_gate_nt_query is not None:
                mp.setattr(gate, "_GATE_NT_QUERY_DIR", _wrapped_gate_nt_query)
        try:
            yield events
        finally:
            if _audit_cb in _RAW_IO_AUDIT_LISTENERS:
                _RAW_IO_AUDIT_LISTENERS.remove(_audit_cb)


def _assert_observed_worker_reads(events: list[tuple[str, Path]], att_dir: Path) -> None:
    att_res = att_dir.resolve()
    unknown = [(k, p) for k, p in events if k.startswith("unknown_")]
    assert unknown == [], f"raw I/O observer encountered unresolved descriptor/handle: {unknown}"
    expected_files = (
        "receipt.json",
        "source.json",
        "collected-full.json",
        "collected-partition.json",
        "junit-shard-0.xml",
    )
    expected_set = set(expected_files)
    worker_read_runs = [
        name
        for name, _ in itertools.groupby(
            p.name
            for kind, p in events
            if kind == "file_read" and _same_path_exact_components(p.parent, att_res)
        )
    ]
    read_run_counts = Counter(worker_read_runs)
    assert set(worker_read_runs) == expected_set and all(read_run_counts[n] == 1 for n in expected_files), (
        f"raw read observer mismatch on valid worker reads: runs={worker_read_runs} expected={expected_files}"
    )
    open_kind = "win_nt_create_file" if sys.platform == "win32" else "posix_open"
    open_counts = Counter(
        p.name
        for kind, p in events
        if kind == open_kind and _same_path_exact_components(p.parent, att_res)
    )
    assert expected_set.issubset(open_counts.keys()) and all(open_counts[n] == 1 for n in expected_files), (
        f"raw I/O observer missed/duplicated native {open_kind} for worker files: "
        f"counts={dict(open_counts)} expected={expected_files}"
    )
    scan_kind = "win_nt_query_dir" if sys.platform == "win32" else "scandir_fd"
    assert any(_same_path_exact_components(p, att_res) for kind, p in events if kind == scan_kind), (
        f"raw I/O observer missed {scan_kind} on {att_res}: {events}"
    )


def test_r40_gate_discovery_receipt_casing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["tests/test_a.py::t0"]

    # Control 1: standard lowercase receipt.json is accepted.
    w_ok = tmp_path / "w_case_ok"
    ev_ok = tmp_path / "ev_case_ok"
    _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
    rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
    assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
    disk_ok = _read_verified_attempt_receipt(ev_ok)
    assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

    # Variant 2 (case-insensitive discovery): receipt.json + duplicate RECEIPT.JSON on partition 0.
    monkeypatch.setattr(os.path, "normcase", ntpath.normcase)
    w_dup = tmp_path / "w_case_dup"
    ev_dup = tmp_path / "ev_case_dup"
    _make_worker_attempt(w_dup, 0, 1, 10.0, ids, full_inventory=ids)
    w_dup_src = tmp_path / "w_case_dup_src"
    _make_worker_attempt(w_dup_src, 0, 1, 10.0, ids, full_inventory=ids)
    dup_att = w_dup / "part-0" / "attempt-dup"
    shutil.copytree(w_dup_src / "part-0" / "attempt-mock-0", dup_att)
    (dup_att / "receipt.json").rename(dup_att / "RECEIPT.JSON")
    assert any(p.name == "RECEIPT.JSON" for p in dup_att.iterdir())
    rcpt_dup, _ = gate.aggregate_partition_receipts(w_dup, python="3.14", partition_count=1, evidence_dir=ev_dup)
    assert rcpt_dup["accepted"] is False
    disk_dup = _read_verified_attempt_receipt(ev_dup)
    assert disk_dup["accepted"] is False
    assert disk_dup["reasons"] == ["duplicate partition index 0 among worker receipts"], disk_dup["reasons"]

    # Variant 3 (case-insensitive discovery): only uppercase RECEIPT.JSON exists (valid vs tampered).
    w_upper_ok = tmp_path / "w_upper_ok"
    ev_upper_ok = tmp_path / "ev_upper_ok"
    _make_worker_attempt(w_upper_ok, 0, 1, 10.0, ids, full_inventory=ids)
    upper_att = w_upper_ok / "part-0" / "attempt-mock-0"
    (upper_att / "receipt.json").rename(upper_att / "RECEIPT.JSON")
    assert any(p.name == "RECEIPT.JSON" for p in upper_att.iterdir())
    rcpt_uok, _ = gate.aggregate_partition_receipts(
        w_upper_ok, python="3.14", partition_count=1, evidence_dir=ev_upper_ok
    )
    assert rcpt_uok["accepted"] is True, rcpt_uok.get("reasons")
    disk_uok = _read_verified_attempt_receipt(ev_upper_ok)
    assert disk_uok["accepted"] is True and disk_uok["reasons"] == []

    w_upper_bad = tmp_path / "w_upper_bad"
    ev_upper_bad = tmp_path / "ev_upper_bad"
    _make_worker_attempt(w_upper_bad, 0, 1, 10.0, ids, full_inventory=ids)
    upper_bad_att = w_upper_bad / "part-0" / "attempt-mock-0"
    upper_bad_rcpt = upper_bad_att / "RECEIPT.JSON"
    (upper_bad_att / "receipt.json").rename(upper_bad_rcpt)
    bad_obj = json.loads(upper_bad_rcpt.read_text(encoding="utf-8"))
    bad_obj["receipt_digest"] = "sha256:" + ("0" * 64)
    upper_bad_rcpt.write_text(json.dumps(bad_obj, indent=2), encoding="utf-8")
    rcpt_ubad, _ = gate.aggregate_partition_receipts(
        w_upper_bad, python="3.14", partition_count=1, evidence_dir=ev_upper_bad
    )
    assert rcpt_ubad["accepted"] is False
    disk_ubad = _read_verified_attempt_receipt(ev_upper_bad)
    assert disk_ubad["accepted"] is False
    assert disk_ubad["reasons"] == [
        f"worker receipt {upper_bad_rcpt} has tampered or invalid receipt_digest",
        "missing partition(s): [0]",
    ], disk_ubad["reasons"]
    monkeypatch.undo()

    # Variant 4 (case-sensitive filesystem control): only exact "receipt.json" matches.
    monkeypatch.setattr(os.path, "normcase", posixpath.normcase)
    w_cs_miss = tmp_path / "w_cs_miss"
    ev_cs_miss = tmp_path / "ev_cs_miss"
    _make_worker_attempt(w_cs_miss, 0, 1, 10.0, ids, full_inventory=ids)
    cs_att = w_cs_miss / "part-0" / "attempt-mock-0"
    (cs_att / "receipt.json").rename(cs_att / "RECEIPT.JSON")
    rcpt_csm, _ = gate.aggregate_partition_receipts(
        w_cs_miss, python="3.14", partition_count=1, evidence_dir=ev_cs_miss
    )
    assert rcpt_csm["accepted"] is False
    disk_csm = _read_verified_attempt_receipt(ev_cs_miss)
    assert disk_csm["accepted"] is False
    assert disk_csm["reasons"] == ["missing partition(s): [0]"], disk_csm["reasons"]

    w_cs_ok = tmp_path / "w_cs_ok"
    ev_cs_ok = tmp_path / "ev_cs_ok"
    _make_worker_attempt(w_cs_ok, 0, 1, 10.0, ids, full_inventory=ids)
    stray_dir = w_cs_ok / "part-0" / "attempt-stray"
    stray_dir.mkdir(parents=True)
    (stray_dir / "RECEIPT.JSON").write_text('{"invalid": true}', encoding="utf-8")
    rcpt_cso, _ = gate.aggregate_partition_receipts(
        w_cs_ok, python="3.14", partition_count=1, evidence_dir=ev_cs_ok
    )
    assert rcpt_cso["accepted"] is True, rcpt_cso.get("reasons")
    disk_cso = _read_verified_attempt_receipt(ev_cs_ok)
    assert disk_cso["accepted"] is True and disk_cso["reasons"] == []
    monkeypatch.undo()


def test_r40_gate_walk_refuses_junctions_and_cycles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_scandir = os.scandir
    orig_resolve = Path.resolve
    orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)

    @contextlib.contextmanager
    def _spy_walker_scans(
        scanned: list[tuple[Path, Path]], *, max_calls: int = 50
    ) -> Iterator[None]:
        def _wrapped_scandir(path: Any = ".") -> Any:
            p_res = _resolve_scandir_path(path, orig_resolve)
            if p_res is not None:
                raw_p = p_res if isinstance(path, int) else Path(os.fsdecode(path))
                scanned.append((raw_p, p_res))
                if len(scanned) > max_calls:
                    raise RuntimeError(f"scandir call limit {max_calls} exceeded at {raw_p}")
            return orig_scandir(path)

        def _wrapped_nt_query(file_h: Any, *args: Any) -> Any:
            assert orig_nt_query is not None
            fp = _win_handle_final_path(int(file_h or 0))
            if fp is not None:
                scanned.append((fp, fp))
                if len(scanned) > max_calls:
                    raise RuntimeError(f"NtQueryDirectoryFile call limit {max_calls} exceeded at {fp}")
            return orig_nt_query(file_h, *args)

        with monkeypatch.context() as mp:
            mp.setattr(os, "scandir", _wrapped_scandir)
            if orig_nt_query is not None:
                mp.setattr(gate, "_GATE_NT_QUERY_DIR", _wrapped_nt_query)
            yield

    # Subcase 1: normal regular subdirectories pass cleanly.
    w_ok = tmp_path / "w_junc_ok"
    ev_ok = tmp_path / "ev_junc_ok"
    _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
    (w_ok / "extra_subdir").mkdir()
    (w_ok / "part-0" / "attempt-mock-0" / "extra_nested").mkdir()
    rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
    assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
    disk_ok = _read_verified_attempt_receipt(ev_ok)
    assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

    # Subcase 2: junction pointing to a valid attempt outside workers_dir.
    outside_root = tmp_path / "outside_root"
    _make_worker_attempt(outside_root, 0, 1, 10.0, ids, full_inventory=ids)
    outside_att = outside_root / "part-0" / "attempt-mock-0"
    w_ext = tmp_path / "w_ext_junc"
    ev_ext = tmp_path / "ev_ext_junc"
    (w_ext / "part-0").mkdir(parents=True)
    ext_link = w_ext / "part-0" / "linked_attempt"
    scanned_ext: list[tuple[Path, Path]] = []
    _make_dir_link(ext_link, outside_att)
    try:
        with _spy_walker_scans(scanned_ext):
            rcpt_ext, _ = gate.aggregate_partition_receipts(
                w_ext, python="3.14", partition_count=1, evidence_dir=ev_ext
            )
            assert rcpt_ext["accepted"] is False
    finally:
        _remove_dir_link(ext_link)
    assert scanned_ext, "walker scan spy observed zero scans on subcase 2"
    outside_resolved = outside_att.resolve()
    assert not any(
        res == outside_resolved or res.is_relative_to(outside_resolved) for _, res in scanned_ext
    )
    disk_ext = _read_verified_attempt_receipt(ev_ext)
    assert disk_ext["accepted"] is False
    exp_ext_err = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {ext_link}")
    assert disk_ext["reasons"] == [
        f"unreadable workers directory {w_ext}: OSError: {exp_ext_err}",
        "missing partition(s): [0]",
    ], disk_ext["reasons"]

    # Subcase 3a: junction inside manifest tree present at discovery.
    outside_sub = tmp_path / "outside_sub_3a"
    outside_sub.mkdir()
    (outside_sub / "secret.txt").write_text("x", encoding="utf-8")
    w_man_disc = tmp_path / "w_man_disc"
    ev_man_disc = tmp_path / "ev_man_disc"
    _make_worker_attempt(w_man_disc, 0, 1, 10.0, ids, full_inventory=ids)
    man_link_3a = w_man_disc / "part-0" / "attempt-mock-0" / "junc_sub"
    scanned_3a: list[tuple[Path, Path]] = []
    _make_dir_link(man_link_3a, outside_sub)
    try:
        with _spy_walker_scans(scanned_3a):
            rcpt_3a, _ = gate.aggregate_partition_receipts(
                w_man_disc, python="3.14", partition_count=1, evidence_dir=ev_man_disc
            )
            assert rcpt_3a["accepted"] is False
    finally:
        _remove_dir_link(man_link_3a)
    assert scanned_3a, "walker scan spy observed zero scans on subcase 3a"
    outside_sub_res = outside_sub.resolve()
    assert not any(
        res == outside_sub_res or res.is_relative_to(outside_sub_res) for _, res in scanned_3a
    )
    disk_3a = _read_verified_attempt_receipt(ev_man_disc)
    assert disk_3a["accepted"] is False
    exp_3a_err = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {man_link_3a}")
    assert disk_3a["reasons"] == [
        f"unreadable workers directory {w_man_disc}: OSError: {exp_3a_err}",
        "missing partition(s): [0]",
    ], disk_3a["reasons"]

    # Subcase 3b: junction inside manifest tree planted right before manifest walk.
    outside_sub_3b = tmp_path / "outside_sub_3b"
    outside_sub_3b.mkdir()
    (outside_sub_3b / "secret.txt").write_text("x", encoding="utf-8")
    w_man_walk = tmp_path / "w_man_walk"
    ev_man_walk = tmp_path / "ev_man_walk"
    _make_worker_attempt(w_man_walk, 0, 1, 10.0, ids, full_inventory=ids)
    att_3b = w_man_walk / "part-0" / "attempt-mock-0"
    man_link_3b = att_3b / "junc_sub"
    scanned_3b: list[tuple[Path, Path]] = []
    planted_3b = False

    def _plant_junc_on_att_resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
        nonlocal planted_3b
        resolved = orig_resolve(self, *args, **kwargs)
        if not planted_3b and self == att_3b:
            _make_dir_link(man_link_3b, outside_sub_3b)
            planted_3b = True
        return resolved

    try:
        with _spy_walker_scans(scanned_3b):
            monkeypatch.setattr(Path, "resolve", _plant_junc_on_att_resolve)
            rcpt_3b, _ = gate.aggregate_partition_receipts(
                w_man_walk, python="3.14", partition_count=1, evidence_dir=ev_man_walk
            )
            assert rcpt_3b["accepted"] is False
    finally:
        monkeypatch.undo()
        _remove_dir_link(man_link_3b)
    assert planted_3b is True and scanned_3b
    outside_sub_3b_res = outside_sub_3b.resolve()
    assert not any(
        res == outside_sub_3b_res or res.is_relative_to(outside_sub_3b_res) for _, res in scanned_3b
    )
    disk_3b = _read_verified_attempt_receipt(ev_man_walk)
    assert disk_3b["accepted"] is False
    exp_3b_err = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {man_link_3b}")
    assert disk_3b["reasons"] == [
        f"partition 0: unreadable worker directory: {exp_3b_err}",
    ], disk_3b["reasons"]

    # Subcase 4: cyclic junction pointing to parent workers_dir terminates finitely and refuses.
    w_cyc = tmp_path / "w_cyc_junc"
    ev_cyc = tmp_path / "ev_cyc_junc"
    _make_worker_attempt(w_cyc, 0, 1, 10.0, ids, full_inventory=ids)
    cyc_link = w_cyc / "loop"
    scanned_cyc: list[tuple[Path, Path]] = []
    _make_dir_link(cyc_link, w_cyc)
    try:
        with _spy_walker_scans(scanned_cyc, max_calls=50):
            rcpt_cyc, _ = gate.aggregate_partition_receipts(
                w_cyc, python="3.14", partition_count=1, evidence_dir=ev_cyc
            )
            assert rcpt_cyc["accepted"] is False
    finally:
        _remove_dir_link(cyc_link)
    assert 1 <= len(scanned_cyc) <= 10, scanned_cyc
    assert all(raw != cyc_link for raw, _ in scanned_cyc)
    disk_cyc = _read_verified_attempt_receipt(ev_cyc)
    assert disk_cyc["accepted"] is False
    exp_cyc_err = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {cyc_link}")
    assert disk_cyc["reasons"] == [
        f"unreadable workers directory {w_cyc}: OSError: {exp_cyc_err}",
        "missing partition(s): [0]",
    ], disk_cyc["reasons"]


def test_r40_gate_worker_dir_containment_blocks_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve

    # Control: normal worker directory inside workers_dir is accepted and raw reads are observed.
    w_ok = tmp_path / "w_contain_ok"
    ev_ok = tmp_path / "ev_contain_ok"
    _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
    with _observe_raw_file_io(monkeypatch, orig_resolve) as ok_events:
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
    assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
    _assert_observed_worker_reads(ok_events, w_ok / "part-0" / "attempt-mock-0")
    disk_ok = _read_verified_attempt_receipt(ev_ok)
    assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

    # Escape case: post-discovery TOCTOU swap replaces attempt-mock-0 with a junction to outside/attempt-mock-0.
    w_esc = tmp_path / "w_contain_esc"
    ev_esc = tmp_path / "ev_contain_esc"
    _make_worker_attempt(w_esc, 0, 1, 10.0, ids, full_inventory=ids)
    outside_esc = tmp_path / "outside_contain_esc"
    _make_worker_attempt(outside_esc, 0, 1, 10.0, ids, full_inventory=ids)

    local_att = w_esc / "part-0" / "attempt-mock-0"
    outside_att = outside_esc / "part-0" / "attempt-mock-0"
    moved_away = tmp_path / "moved_away_att"
    orig_loads = json.loads
    orig_parse_junit = gate._parse_junit_items
    orig_scandir = os.scandir
    swapped = False
    post_swap_events: list[str] = []
    tmp_res = orig_resolve(tmp_path)
    ev_esc.mkdir(parents=True, exist_ok=True)
    ev_res = orig_resolve(ev_esc)
    pre_swap_count = 0

    def _tracking_swap_loads(s: str, *args: Any, **kwargs: Any) -> Any:
        nonlocal swapped, pre_swap_count
        obj = orig_loads(s, *args, **kwargs)
        if not swapped and isinstance(obj, dict) and "partition" in obj:
            local_att.rename(moved_away)
            _make_dir_link(local_att, outside_att)
            pre_swap_count = len(io_events)
            swapped = True
            return obj
        if swapped:
            post_swap_events.append(f"json.loads:{len(s)}")
        return obj

    def _tracking_junit(raw: bytes) -> tuple[list[tuple[str, str]], float]:
        if swapped:
            post_swap_events.append(f"parse_junit:{len(raw)}")
        return orig_parse_junit(raw)

    def _tracking_scandir(path: Any = ".") -> Any:
        if swapped:
            p_res = _resolve_scandir_path(path, orig_resolve)
            post_swap_events.append(f"scandir:{p_res}")
        return orig_scandir(path)

    io_events: list[tuple[str, Path]] = []
    try:
        monkeypatch.setattr(json, "loads", _tracking_swap_loads)
        monkeypatch.setattr(gate, "_parse_junit_items", _tracking_junit)
        monkeypatch.setattr(os, "scandir", _tracking_scandir)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as io_events:
            rcpt_esc, _ = gate.aggregate_partition_receipts(
                w_esc, python="3.14", partition_count=1, evidence_dir=ev_esc
            )
        assert rcpt_esc["accepted"] is False
    finally:
        monkeypatch.undo()
        if swapped:
            _remove_dir_link(local_att)

    assert swapped is True
    for kind, p in io_events[pre_swap_count:]:
        if kind.startswith("unknown_") or (
            (p == tmp_res or p.is_relative_to(tmp_res)) and not (p == ev_res or p.is_relative_to(ev_res))
        ):
            post_swap_events.append(f"raw_{kind}:{p}")
    outside_res = outside_att.resolve()
    assert _forbidden_io_events(io_events, outside_res) == [], (
        f"unexpected raw I/O targeting outside worker tree: {io_events}"
    )
    assert post_swap_events == [], f"unexpected post-swap outside activity: {post_swap_events}"
    disk_esc = _read_verified_attempt_receipt(ev_esc)
    assert disk_esc["accepted"] is False
    assert disk_esc["reasons"] == ["partition 0: worker directory escapes workers root"], disk_esc["reasons"]


def test_r41_gate_walker_pins_queued_dir_before_scandir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["tests/test_a.py::t0"]
    w_dir = tmp_path / "w_qpin"
    ev_dir = tmp_path / "ev_qpin"
    _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
    queued_sub = w_dir / "queued_sub"
    queued_sub.mkdir()
    moved_sub = tmp_path / "moved_qsub"
    outside_dir = tmp_path / "outside_qsub"
    outside_dir.mkdir()
    (outside_dir / "secret.txt").write_text("SECRET_QUEUED", encoding="utf-8")

    orig_scandir = os.scandir
    orig_resolve = Path.resolve
    orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)
    w_res = w_dir.resolve()
    scanned: list[tuple[Path, Path]] = []
    swapped = False

    def _swap_queued() -> None:
        nonlocal swapped
        if not swapped:
            queued_sub.rename(moved_sub)
            _make_dir_link(queued_sub, outside_dir)
            swapped = True

    class _ScandirSwapProxy:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __enter__(self) -> Any:
            return self._inner.__enter__()

        def __exit__(self, *exc: Any) -> Any:
            try:
                return self._inner.__exit__(*exc)
            finally:
                _swap_queued()

    def _spy_and_swap_scandir(path: Any = ".") -> Any:
        p_res = _resolve_scandir_path(path, orig_resolve)
        if p_res is not None:
            raw_p = p_res if isinstance(path, int) else Path(os.fsdecode(path))
            scanned.append((raw_p, p_res))
            if len(scanned) > 50:
                raise RuntimeError(f"scandir call limit exceeded at {raw_p}")
        res = orig_scandir(path)
        if not swapped and p_res == w_res:
            return _ScandirSwapProxy(res)
        return res

    def _spy_and_swap_nt_query(file_h: Any, *args: Any) -> Any:
        assert orig_nt_query is not None
        fp = _win_handle_final_path(int(file_h or 0))
        if fp is not None:
            scanned.append((fp, fp))
            if len(scanned) > 50:
                raise RuntimeError(f"NtQueryDirectoryFile call limit exceeded at {fp}")
        status = orig_nt_query(file_h, *args)
        if not swapped and fp == w_res and (int(status) & 0xFFFFFFFF) == 0x80000006:
            _swap_queued()
        return status

    io_events: list[tuple[str, Path]] = []
    try:
        monkeypatch.setattr(os, "scandir", _spy_and_swap_scandir)
        if orig_nt_query is not None:
            monkeypatch.setattr(gate, "_GATE_NT_QUERY_DIR", _spy_and_swap_nt_query)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as io_events:
            rcpt_q, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt_q["accepted"] is False
    finally:
        monkeypatch.undo()
        if swapped:
            _remove_dir_link(queued_sub)

    assert swapped is True
    assert any(res == w_res for _, res in scanned), scanned
    outside_res = outside_dir.resolve()
    assert not any(
        res == outside_res or res.is_relative_to(outside_res) for _, res in scanned
    ), scanned
    forbidden_raw = _forbidden_io_events(io_events, outside_res)
    assert forbidden_raw == [], f"unexpected raw I/O on swapped queued outside dir: {forbidden_raw}"
    disk = _read_verified_attempt_receipt(ev_dir)
    assert disk["accepted"] is False
    exp_err = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {queued_sub}")
    assert disk["reasons"] == [
        f"unreadable workers directory {w_dir}: OSError: {exp_err}",
        "missing partition(s): [0]",
    ], disk["reasons"]


def test_r41_gate_resolve_oserror_stops_worker_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve

    # Positive control: raw I/O observer captures normal worker reads when resolve succeeds.
    w_ok = tmp_path / "w_res_ok"
    ev_ok = tmp_path / "ev_res_ok"
    _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
    with _observe_raw_file_io(monkeypatch, orig_resolve) as ok_events:
        rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
    assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
    _assert_observed_worker_reads(ok_events, w_ok / "part-0" / "attempt-mock-0")
    disk_ok = _read_verified_attempt_receipt(ev_ok)
    assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

    w_dir = tmp_path / "w_res_stop"
    ev_dir = tmp_path / "ev_res_stop"
    _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
    att_dir = w_dir / "part-0" / "attempt-mock-0"
    att_res = orig_resolve(att_dir)

    orig_scandir = os.scandir
    orig_loads = json.loads
    orig_parse_junit = gate._parse_junit_items
    resolve_failed = False
    post_resolve_idx = 0
    post_resolve_activity: list[str] = []
    tmp_res = orig_resolve(tmp_path)
    ev_dir.mkdir(parents=True, exist_ok=True)
    ev_res = orig_resolve(ev_dir)
    io_events: list[tuple[str, Path]] = []

    def _faulty_resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
        nonlocal resolve_failed, post_resolve_idx
        if self == att_dir:
            if not resolve_failed:
                resolve_failed = True
                post_resolve_idx = len(io_events)
            raise OSError(errno.EIO, "injected worker resolve error")
        return orig_resolve(self, *args, **kwargs)

    def _spy_scandir(path: Any = ".") -> Any:
        if resolve_failed:
            p_res = _resolve_scandir_path(path, orig_resolve)
            if p_res is not None and (p_res == att_res or p_res.is_relative_to(att_res)):
                post_resolve_activity.append(f"scandir:{p_res}")
        return orig_scandir(path)

    def _spy_loads(s: str, *args: Any, **kwargs: Any) -> Any:
        if resolve_failed:
            post_resolve_activity.append(f"json.loads:{len(s)}")
        return orig_loads(s, *args, **kwargs)

    def _spy_junit(raw: bytes) -> tuple[list[tuple[str, str]], float]:
        if resolve_failed:
            post_resolve_activity.append(f"parse_junit:{len(raw)}")
        return orig_parse_junit(raw)

    try:
        monkeypatch.setattr(Path, "resolve", _faulty_resolve)
        monkeypatch.setattr(os, "scandir", _spy_scandir)
        monkeypatch.setattr(json, "loads", _spy_loads)
        monkeypatch.setattr(gate, "_parse_junit_items", _spy_junit)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as io_events:
            rcpt_stop, _ = gate.aggregate_partition_receipts(
                w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir
            )
        assert rcpt_stop["accepted"] is False
    finally:
        monkeypatch.undo()

    assert resolve_failed is True
    for kind, p in io_events[post_resolve_idx:]:
        if kind.startswith("unknown_") or (
            (p == tmp_res or p.is_relative_to(tmp_res)) and not (p == ev_res or p.is_relative_to(ev_res))
        ):
            post_resolve_activity.append(f"raw_{kind}:{p}")
    assert post_resolve_activity == [], f"worker still read/scanned after resolve error: {post_resolve_activity}"
    disk = _read_verified_attempt_receipt(ev_dir)
    assert disk["accepted"] is False
    assert disk["reasons"] == [
        "partition 0: could not resolve worker directory: OSError: [Errno 5] injected worker resolve error"
    ], disk["reasons"]


@pytest.mark.parametrize("target", ["receipt", "manifest_artifact", "collected_full", "collected_partition", "junit"])
def test_r41_gate_confined_reads_block_outside_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve
    if target == "receipt":
        # Observer self-check: separate positive controls for native open, directory scan,
        # byte reads (including cross-cutoff & sub-streams), and fail-closed unknown descriptor/handle.
        probe_dir = tmp_path / "obs_probe_dir"
        probe_dir.mkdir()
        probe_r = probe_dir / "obs_probe_r.txt"
        probe_w = probe_dir / "obs_probe_w.txt"
        probe_r.write_bytes(b"ab\ncd\nef\ngh\n")
        probe_r_res = orig_resolve(probe_r)
        probe_dir_res = orig_resolve(probe_dir)

        def _new_events(ev_list: list[tuple[str, Path]], start: int, kind: str) -> list[Path]:
            return [p for k, p in ev_list[start:] if k == kind]

        with _observe_raw_file_io(monkeypatch, orig_resolve) as probe_events:
            s0 = len(probe_events)
            with open(probe_r, "rb"):
                pass
            assert _new_events(probe_events, s0, "file_read") == [], probe_events[s0:]

            s1 = len(probe_events)
            with pytest.raises(FileNotFoundError):
                open(tmp_path / "obs_probe_missing.txt", "rb")
            assert _new_events(probe_events, s1, "file_read") == [], probe_events[s1:]

            s2 = len(probe_events)
            with open(probe_w, "wb") as f_w:
                f_w.write(b"written")
            assert _new_events(probe_events, s2, "file_read") == [], probe_events[s2:]

            s3 = len(probe_events)
            assert probe_r.read_bytes() == b"ab\ncd\nef\ngh\n"
            assert _new_events(probe_events, s3, "file_read") == [probe_r_res], probe_events[s3:]

            s4 = len(probe_events)
            fd_probe = os.open(str(probe_r), os.O_RDONLY)
            assert _new_events(probe_events, s4, "posix_open") == [probe_r_res], probe_events[s4:]
            try:
                s4r = len(probe_events)
                with os.fdopen(fd_probe, "rb") as f_fd:
                    assert f_fd.read() == b"ab\ncd\nef\ngh\n"
            except Exception:
                os.close(fd_probe)
                raise
            assert _new_events(probe_events, s4r, "file_read") == [probe_r_res], probe_events[s4r:]

            s_scan = len(probe_events)
            with os.scandir(probe_dir) as it_p:
                _ = list(it_p)
            assert _new_events(probe_events, s_scan, "scandir_path") == [probe_dir_res], probe_events[s_scan:]
            assert _new_events(probe_events, s_scan, "scandir_fd") == [], probe_events[s_scan:]

            s_scan_fd = len(probe_events)
            if sys.platform == "win32":
                _probe_dir_h = _OBS_CREATE_FILE_W(
                    str(probe_dir),
                    0x0001 | 0x0080 | 0x00100000,
                    0x00000007,
                    None,
                    3,
                    0x02000000,
                    None,
                )
                assert _probe_dir_h not in (0, _OBS_INVALID_HANDLE)
                _probe_dir_fd = msvcrt.open_osfhandle(int(_probe_dir_h), os.O_RDONLY)
                try:
                    try:
                        with os.scandir(_probe_dir_fd) as it_fd:
                            _ = list(it_fd)
                    except (TypeError, NotImplementedError):
                        pass
                finally:
                    os.close(_probe_dir_fd)
            else:
                _probe_dir_fd = os.open(probe_dir, os.O_RDONLY)
                try:
                    with os.scandir(_probe_dir_fd) as it_fd:
                        _ = list(it_fd)
                finally:
                    os.close(_probe_dir_fd)
            assert _new_events(probe_events, s_scan_fd, "scandir_fd") == [probe_dir_res], probe_events[s_scan_fd:]
            assert _new_events(probe_events, s_scan_fd, "scandir_path") == [], probe_events[s_scan_fd:]
            if sys.platform == "win32":
                assert _same_path_exact_components(Path(r"C:\DirA\file"), Path(r"c:\DirA\file")) is True
                assert _same_path_exact_components(Path(r"C:\dira\file"), Path(r"C:\DirA\file")) is False
                case_root = Path(r"C:\Root\DirA")
                case_events = [
                    ("file_read", Path(r"C:\Root\DirA")),
                    ("file_read", Path(r"c:\Root\DirA\sub\hit.json")),
                    ("file_read", Path(r"C:\Root\dira\ok.json")),
                    ("unknown_handle", Path(r"C:\unrelated\ok.json")),
                ]
                assert _forbidden_io_events(case_events, case_root) == [
                    ("file_read", Path(r"C:\Root\DirA")),
                    ("file_read", Path(r"c:\Root\DirA\sub\hit.json")),
                    ("unknown_handle", Path(r"C:\unrelated\ok.json")),
                ]
            else:
                assert _same_path_exact_components(Path("/dirA/file"), Path("/dirA/file")) is True
                assert _same_path_exact_components(Path("/dira/file"), Path("/dirA/file")) is False
                case_root = Path("/root/DirA")
                case_events = [
                    ("file_read", Path("/root/DirA")),
                    ("file_read", Path("/root/DirA/sub/hit.json")),
                    ("file_read", Path("/root/dira/ok.json")),
                    ("unknown_fd", Path("/unrelated/ok.json")),
                ]
                assert _forbidden_io_events(case_events, case_root) == [
                    ("file_read", Path("/root/DirA")),
                    ("file_read", Path("/root/DirA/sub/hit.json")),
                    ("unknown_fd", Path("/unrelated/ok.json")),
                ]

            if sys.platform == "win32" and hasattr(gate, "_open_confined_root"):
                gate_any = cast(Any, gate)
                s_native = len(probe_events)
                pin_dir = gate_any._open_confined_root(probe_dir)
                try:
                    assert _new_events(probe_events, s_native, "win_create_file") == [probe_dir_res]
                    s_nt = len(probe_events)
                    _ = gate_any._list_confined_dir_entries(pin_dir)
                    assert probe_dir_res in _new_events(probe_events, s_nt, "win_nt_query_dir")
                    s_nt_leaf = len(probe_events)
                    assert gate_any._read_confined_rel_bytes(pin_dir, ("obs_probe_r.txt",)) == b"ab\ncd\nef\ngh\n"
                    assert probe_r_res in _new_events(probe_events, s_nt_leaf, "win_nt_create_file")
                    assert _new_events(probe_events, s_nt_leaf, "file_read") == [probe_r_res]
                finally:
                    pin_dir.close()

            s5 = len(probe_events)
            with open(probe_r, "rb") as f_c:
                t_read = len(probe_events)
                assert f_c.read(3) == b"ab\n"
                assert _new_events(probe_events, t_read, "file_read") == [probe_r_res], probe_events[t_read:]

                cutoff = len(probe_events)
                t_peek = len(probe_events)
                assert f_c.peek(1).startswith(b"c")
                assert _new_events(probe_events, t_peek, "file_read") == [probe_r_res], probe_events[t_peek:]

                t_rl = len(probe_events)
                assert f_c.readline() == b"cd\n"
                assert _new_events(probe_events, t_rl, "file_read") == [probe_r_res], probe_events[t_rl:]

                t_ri = len(probe_events)
                buf = bytearray(3)
                assert f_c.readinto(buf) == 3 and bytes(buf) == b"ef\n"
                assert _new_events(probe_events, t_ri, "file_read") == [probe_r_res], probe_events[t_ri:]

                t_nxt = len(probe_events)
                assert next(f_c) == b"gh\n"
                assert _new_events(probe_events, t_nxt, "file_read") == [probe_r_res], probe_events[t_nxt:]

                t_eof = len(probe_events)
                assert f_c.peek(1) == b""
                assert _new_events(probe_events, t_eof, "file_read") == [], probe_events[t_eof:]
                t_close = len(probe_events)
            assert _new_events(probe_events, t_close, "file_read") == [], probe_events[t_close:]
            assert _new_events(probe_events, s5, "file_read") == [probe_r_res] * 5, probe_events[s5:]
            assert _new_events(probe_events, cutoff, "file_read") == [probe_r_res] * 4, probe_events[cutoff:]

            with open(probe_r, encoding="utf-8") as f_t:
                t_buf_get = len(probe_events)
                buf_stream = f_t.buffer
                assert _new_events(probe_events, t_buf_get, "file_read") == [], probe_events[t_buf_get:]
                t_buf_read = len(probe_events)
                assert buf_stream.read(3) == b"ab\n"
                assert _new_events(probe_events, t_buf_read, "file_read") == [probe_r_res], probe_events[t_buf_read:]
                t_buf_close = len(probe_events)
            assert _new_events(probe_events, t_buf_close, "file_read") == [], probe_events[t_buf_close:]

            with open(probe_r, "rb") as f_raw_wrap:
                t_raw_get = len(probe_events)
                raw_stream = cast(io.FileIO, f_raw_wrap.raw)
                assert _new_events(probe_events, t_raw_get, "file_read") == [], probe_events[t_raw_get:]
                t_raw_read = len(probe_events)
                assert raw_stream.readall() == b"ab\ncd\nef\ngh\n"
                assert _new_events(probe_events, t_raw_read, "file_read") == [probe_r_res], probe_events[t_raw_read:]
                t_raw_close = len(probe_events)
            assert _new_events(probe_events, t_raw_close, "file_read") == [], probe_events[t_raw_close:]

            det_owner = open(probe_r, encoding="utf-8")
            t_det_get = len(probe_events)
            det_buf = det_owner.detach()
            try:
                assert _new_events(probe_events, t_det_get, "file_read") == [], probe_events[t_det_get:]
                t_det_read = len(probe_events)
                assert det_buf.read(3) == b"ab\n"
                assert _new_events(probe_events, t_det_read, "file_read") == [probe_r_res], probe_events[t_det_read:]
                t_det_close = len(probe_events)
            finally:
                det_buf.close()
            assert _new_events(probe_events, t_det_close, "file_read") == [], probe_events[t_det_close:]

            # Fail-closed check: unresolved fd must emit an unknown_* event caught by _forbidden_io_events.
            with monkeypatch.context() as mp_unk:
                mp_unk.setattr(sys.modules[__name__], "_fd_final_path", lambda _fd: None)
                s_unk = len(probe_events)
                assert probe_r.read_bytes() == b"ab\ncd\nef\ngh\n"
                assert _forbidden_io_events(probe_events[s_unk:], tmp_path / "unrelated") != []

        w_ok = tmp_path / "w_conf_ok"
        ev_ok = tmp_path / "ev_conf_ok"
        _make_worker_attempt(w_ok, 0, 1, 10.0, ids, full_inventory=ids)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as ok_events:
            rcpt_ok, _ = gate.aggregate_partition_receipts(w_ok, python="3.14", partition_count=1, evidence_dir=ev_ok)
        assert rcpt_ok["accepted"] is True, rcpt_ok.get("reasons")
        _assert_observed_worker_reads(ok_events, w_ok / "part-0" / "attempt-mock-0")
        disk_ok = _read_verified_attempt_receipt(ev_ok)
        assert disk_ok["accepted"] is True and disk_ok["reasons"] == []

    w_dir = tmp_path / f"w_conf_{target}"
    ev_dir = tmp_path / f"ev_conf_{target}"
    _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
    outside_dir = tmp_path / f"outside_conf_{target}"
    _make_worker_attempt(outside_dir, 0, 1, 10.0, ids, full_inventory=ids)

    local_att = w_dir / "part-0" / "attempt-mock-0"
    outside_att = outside_dir / "part-0" / "attempt-mock-0"
    moved_att = tmp_path / f"moved_conf_{target}"

    art_sub = local_att / "art_sub"
    art_sub_extra = art_sub / "extra.json"
    if target == "manifest_artifact":
        art_sub.mkdir()
        art_payload = b'{"ok": true}'
        art_sub_extra.write_bytes(art_payload)
        r_obj = json.loads((local_att / "receipt.json").read_text(encoding="utf-8"))
        r_obj["evidence"]["manifest"]["art_sub/extra.json"] = digest_bytes(art_payload)
        del r_obj["receipt_digest"]
        r_obj["receipt_digest"] = digest_bytes(canonical_json(r_obj))
        (local_att / "receipt.json").write_text(json.dumps(r_obj, indent=2), encoding="utf-8")

    # Plant distinct valid-syntax sentinels inside outside_att.
    (outside_att / "extra.json").write_text('{"sentinel": "SENTINEL_ART"}', encoding="utf-8")
    (outside_att / "source.json").write_text('{"sentinel": "SENTINEL_ART"}', encoding="utf-8")
    (outside_att / "collected-full.json").write_text('["SENTINEL_FULL::t"]', encoding="utf-8")
    (outside_att / "collected-partition.json").write_text('["SENTINEL_PART::t"]', encoding="utf-8")
    (outside_att / "junit-shard-0.xml").write_bytes(
        b'<?xml version="1.0" encoding="utf-8"?><testsuites>'
        b'<testsuite name="s" tests="1" time="0.01">'
        b'<testcase classname="SENTINEL_JUNIT" file="SENTINEL_JUNIT.py" name="t0" time="0.010"/></testsuite>'
        b"</testsuites>"
    )
    out_rcpt_obj = json.loads((outside_att / "receipt.json").read_text(encoding="utf-8"))
    out_rcpt_obj["resolved_commit"] = "SENTINEL_RCPT_" + "0" * 26
    out_rcpt_obj["receipt_digest"] = digest_bytes(
        canonical_json({k: v for k, v in out_rcpt_obj.items() if k != "receipt_digest"})
    )
    (outside_att / "receipt.json").write_text(json.dumps(out_rcpt_obj, indent=2), encoding="utf-8")

    receipt_p = local_att / "receipt.json"
    full_p = local_att / "collected-full.json"
    part_p = local_att / "collected-partition.json"
    junit_p = local_att / "junit-shard-0.xml"
    w_root_top = w_dir.resolve()
    w_root_att = local_att.resolve()
    local_att_res = local_att.resolve()

    orig_normcase = os.path.normcase
    orig_loads = json.loads
    orig_digest: Callable[[bytes], str] = gate.digest_bytes  # type: ignore[attr-defined]
    orig_parse_junit = gate._parse_junit_items
    orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)

    swapped = False
    active_rename_outcomes: list[bool] = [True] if sys.platform != "win32" else []
    cleanup_link: Path | None = None
    seen_json: list[str] = []
    seen_digest: list[bytes] = []
    seen_junit: list[bytes] = []
    manifest_digest_count = 0

    def _replace_with_outside_link(target_p: Path) -> None:
        nonlocal swapped, cleanup_link
        if swapped:
            return
        if sys.platform == "win32":
            _probe_dir_rename_blocked(local_att, moved_att, active_rename_outcomes)
            target_p.unlink()
            _make_dir_link(target_p, outside_att)
        else:
            target_p.unlink()
            os.symlink(outside_att / target_p.name, target_p)
        cleanup_link = target_p
        swapped = True

    def _spy_nt_query_active(file_h: Any, *args: Any) -> Any:
        assert orig_nt_query is not None
        if target == "receipt" and _win_handle_final_path(int(file_h or 0)) == local_att_res:
            _probe_dir_rename_blocked(local_att, tmp_path / "active_rename_probe", active_rename_outcomes)
        return orig_nt_query(file_h, *args)

    def _spy_normcase(s: Any) -> Any:
        nonlocal swapped, cleanup_link
        out = orig_normcase(s)
        if target == "receipt" and not swapped and os.fspath(s) == "receipt.json":
            # After discovery closes local_att, swap local_att before reading receipt.json.
            if local_att.exists() and not local_att.is_symlink():
                local_att.rename(moved_att)
                _make_dir_link(local_att, outside_att)
                cleanup_link = local_att
                swapped = True
        return out

    def _spy_loads(s: str, *args: Any, **kwargs: Any) -> Any:
        seen_json.append(s)
        return orig_loads(s, *args, **kwargs)

    def _spy_digest(raw: bytes) -> str:
        nonlocal swapped, cleanup_link, manifest_digest_count
        seen_digest.append(raw)
        res = orig_digest(raw)
        # Only track manifest artifact digests after receipt_digest verification (starts after partition receipt read).
        if target != "receipt" and b'"source.json"' not in raw and not raw.startswith(b'{"accepted"'):
            manifest_digest_count += 1
            if not swapped:
                if target == "manifest_artifact" and manifest_digest_count == 4:
                    if sys.platform == "win32":
                        _probe_dir_rename_blocked(local_att, moved_att, active_rename_outcomes)
                    art_sub.rename(tmp_path / "moved_art_sub")
                    _make_dir_link(art_sub, outside_att)
                    cleanup_link = art_sub
                    swapped = True
                elif target == "collected_full" and manifest_digest_count == 1:
                    _replace_with_outside_link(full_p)
                elif target == "collected_partition" and manifest_digest_count == 2:
                    _replace_with_outside_link(part_p)
                elif target == "junit" and manifest_digest_count == 3:
                    _replace_with_outside_link(junit_p)
        return res

    def _spy_junit(raw: bytes) -> tuple[list[tuple[str, str]], float]:
        seen_junit.append(raw)
        return orig_parse_junit(raw)

    io_events: list[tuple[str, Path]] = []
    try:
        if orig_nt_query is not None:
            monkeypatch.setattr(gate, "_GATE_NT_QUERY_DIR", _spy_nt_query_active)
        monkeypatch.setattr(os.path, "normcase", _spy_normcase)
        monkeypatch.setattr(json, "loads", _spy_loads)
        monkeypatch.setattr(gate, "digest_bytes", _spy_digest)
        monkeypatch.setattr(gate, "_parse_junit_items", _spy_junit)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as io_events:
            rcpt_t, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
        assert rcpt_t["accepted"] is False
    finally:
        monkeypatch.undo()
        if cleanup_link is not None:
            _remove_dir_link(cleanup_link)

    assert swapped is True
    assert _all_pin_probes_blocked(active_rename_outcomes) is True, (
        f"directory rename succeeded while pinned handle should be open ({target}): {active_rename_outcomes}"
    )
    outside_res = outside_att.resolve()
    forbidden_io = _forbidden_io_events(io_events, outside_res)
    assert forbidden_io == [], f"forbidden raw I/O targeting outside worker tree ({target}): {forbidden_io}"
    assert not any("SENTINEL_RCPT_" in s for s in seen_json)
    assert not any(b"SENTINEL_ART" in b for b in seen_digest)
    assert not any("SENTINEL_FULL" in s for s in seen_json)
    assert not any("SENTINEL_PART" in s for s in seen_json)
    assert not any(b"SENTINEL_JUNIT" in b for b in seen_junit)

    disk_t = _read_verified_attempt_receipt(ev_dir)
    assert disk_t["accepted"] is False
    if target == "receipt":
        exp_r = OSError(errno.ELOOP, f"file escapes confined root {w_root_top}: {receipt_p}")
        assert disk_t["reasons"] == [
            f"unreadable worker receipt {receipt_p}: OSError: {exp_r}",
            "missing partition(s): [0]",
        ], disk_t["reasons"]
    elif target == "manifest_artifact":
        err_art = OSError(errno.ELOOP, f"file escapes confined root {w_root_att}: {art_sub_extra}")
        exp_walk = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {art_sub}")
        assert disk_t["reasons"] == [
            f"partition 0: unreadable artifact art_sub/extra.json: {err_art}",
            f"partition 0: unreadable worker directory: {exp_walk}",
        ], disk_t["reasons"]
    elif target == "collected_full":
        err_full = OSError(errno.ELOOP, f"file escapes confined root {w_root_att}: {full_p}")
        exp_walk_cf = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {full_p}")
        assert disk_t["reasons"] == [
            f"partition 0: unreadable artifact collected-full.json: {err_full}",
            f"partition 0: unreadable worker directory: {exp_walk_cf}",
        ], disk_t["reasons"]
    elif target == "collected_partition":
        err_part = OSError(errno.ELOOP, f"file escapes confined root {w_root_att}: {part_p}")
        exp_walk_cp = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {part_p}")
        assert disk_t["reasons"] == [
            f"partition 0: unreadable artifact collected-partition.json: {err_part}",
            f"partition 0: unreadable worker directory: {exp_walk_cp}",
        ], disk_t["reasons"]
    else:
        err_junit = OSError(errno.ELOOP, f"file escapes confined root {w_root_att}: {junit_p}")
        exp_walk_ju = OSError(errno.ELOOP, f"refusing link or reparse point during walk: {junit_p}")
        assert disk_t["reasons"] == [
            f"partition 0: unreadable artifact junit-shard-0.xml: {err_junit}",
            f"partition 0: unreadable worker directory: {exp_walk_ju}",
            "partition 0: JUnit nodeids do not match partition collected inventory",
            "missing testcase(s) from aggregate JUnit (1): ['tests/test_a.py::t0']",
        ], disk_t["reasons"]


@pytest.mark.parametrize("reuse_fds", [False, True])
def test_r42_posix_walker_keeps_dir_fd_open_during_entry_stat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reuse_fds: bool
) -> None:
    ids = ["tests/test_a.py::t0"]
    w_pos = tmp_path / "w_posix_twin"
    ev_pos = tmp_path / "ev_posix_twin"
    _make_worker_attempt(w_pos, 0, 1, 10.0, ids, full_inventory=ids)
    att_pos = w_pos / "part-0" / "attempt-mock-0"
    nested = att_pos / "steps"
    nested.mkdir()
    step_log = nested / "01-ruff.log"
    step_log.write_bytes(b"ok\n")
    r_pos = json.loads((att_pos / "receipt.json").read_text(encoding="utf-8"))
    r_pos["evidence"]["manifest"]["steps/01-ruff.log"] = digest_bytes(b"ok\n")
    del r_pos["receipt_digest"]
    r_pos["receipt_digest"] = digest_bytes(canonical_json(r_pos))
    (att_pos / "receipt.json").write_text(json.dumps(r_pos, indent=2), encoding="utf-8")
    rcpt_pos, _ = gate.aggregate_partition_receipts(w_pos, python="3.14", partition_count=1, evidence_dir=ev_pos)
    assert rcpt_pos["accepted"] is True, rcpt_pos.get("reasons")
    assert _read_verified_attempt_receipt(ev_pos)["reasons"] == []

    # Simulated strict POSIX dir_fd table (verifying dir_fd stays open across entry.stat and fd reuse).
    orig_open = os.open
    orig_scandir = os.scandir
    orig_lstat = os.lstat
    orig_fstat = os.fstat
    orig_stat = os.stat
    orig_fdopen = os.fdopen
    orig_close = os.close
    orig_realpath = os.path.realpath
    w_res = w_pos.resolve()

    ev_sim = tmp_path / f"ev_sim_{reuse_fds}"
    next_fd = 10_000
    free_fds: list[int] = []
    fd_table: dict[int, tuple[Path, bool]] = {}
    ebadf_violations: list[str] = []
    unexpected_path_scans: list[str] = []
    fd_scandir_calls = 0
    dir_stat_calls = 0

    def _alloc_fd(target_p: Path) -> int:
        nonlocal next_fd
        if reuse_fds and free_fds:
            fd = free_fds.pop(0)
        else:
            fd = next_fd
            next_fd += 1
        fd_table[fd] = (target_p, True)
        return fd

    class _FakePosixEntry:
        def __init__(self, name: str, dir_fd: int, bound_dir: Path) -> None:
            self.name = name
            self.path = str(bound_dir / name)
            self._dir_fd = dir_fd
            self._bound_dir = bound_dir

        def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
            nonlocal dir_stat_calls
            dir_stat_calls += 1
            entry = fd_table.get(self._dir_fd)
            if entry is None or not entry[1] or entry[0] != self._bound_dir:
                ebadf_violations.append(f"entry.stat on closed/reused dir_fd={self._dir_fd} ({self.name})")
                raise OSError(errno.EBADF, "Bad file descriptor")
            target = self._bound_dir / self.name
            return orig_stat(target) if follow_symlinks else orig_lstat(target)

    class _FakeScandirCtx:
        def __init__(self, fd: int) -> None:
            self._fd = fd
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"scandir on closed fd={fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            bound_dir = entry[0]
            self._items = [_FakePosixEntry(name, fd, bound_dir) for name in sorted(os.listdir(bound_dir))]

        def __enter__(self) -> list[_FakePosixEntry]:
            return self._items

        def __exit__(self, *exc: Any) -> None:
            return None

    def _sim_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if dir_fd is not None:
            if dir_fd < 10_000:
                ebadf_violations.append(f"open with unmanaged dir_fd={dir_fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            entry = fd_table.get(dir_fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"open with closed dir_fd={dir_fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            target = (entry[0] / os.fsdecode(path)).resolve()
            if not target.exists():
                raise FileNotFoundError(errno.ENOENT, "No such file", str(target))
            return _alloc_fd(target)
        if not isinstance(path, int):
            p_abs = Path(os.path.abspath(os.fsdecode(path)))
            if _is_within_exact_components(p_abs, w_res):
                if not p_abs.exists():
                    raise FileNotFoundError(errno.ENOENT, "No such file", str(p_abs))
                return _alloc_fd(p_abs.resolve())
        return orig_open(path, flags, mode)

    def _sim_scandir(path: Any = ".") -> Any:
        nonlocal fd_scandir_calls
        if isinstance(path, int):
            fd_scandir_calls += 1
            if path < 10_000:
                ebadf_violations.append(f"scandir on unmanaged fd={path}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            return _FakeScandirCtx(path)
        p_abs = Path(os.path.abspath(os.fsdecode(path)))
        if _is_within_exact_components(p_abs, w_res):
            unexpected_path_scans.append(os.fsdecode(path))
            raise PermissionError(errno.EACCES, "path-based os.scandir forbidden under simulated POSIX confinement")
        return orig_scandir(path)

    def _sim_lstat(path: Any, *, dir_fd: int | None = None) -> os.stat_result:
        nonlocal dir_stat_calls
        if dir_fd is not None:
            dir_stat_calls += 1
            if dir_fd < 10_000:
                ebadf_violations.append(f"lstat with unmanaged dir_fd={dir_fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            entry = fd_table.get(dir_fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"lstat with closed dir_fd={dir_fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            return orig_lstat(entry[0] / os.fsdecode(path))
        return orig_lstat(path)

    def _sim_fstat(fd: int) -> os.stat_result:
        if fd >= 10_000:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"fstat on closed fd={fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            return orig_stat(entry[0])
        return orig_fstat(fd)

    def _sim_close(fd: int) -> None:
        if fd >= 10_000:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"double close fd={fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            fd_table[fd] = (entry[0], False)
            if reuse_fds:
                free_fds.append(fd)
            return
        orig_close(fd)

    class _ClosingBytesIO(io.BytesIO):
        def __init__(self, initial: bytes, fd: int) -> None:
            super().__init__(initial)
            self._fd = fd

        def close(self) -> None:
            try:
                super().close()
            finally:
                entry = fd_table.get(self._fd)
                if entry is not None and entry[1]:
                    _sim_close(self._fd)

    def _sim_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if fd >= 10_000:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                ebadf_violations.append(f"fdopen on closed fd={fd}")
                raise OSError(errno.EBADF, "Bad file descriptor")
            return _ClosingBytesIO(entry[0].read_bytes(), fd)
        return orig_fdopen(fd, mode, *args, **kwargs)

    def _sim_realpath(path: Any, *, strict: bool = False) -> Any:
        return orig_realpath(path)

    with monkeypatch.context() as mp:
        mp.setattr(sys, "platform", "linux")
        mp.setattr(os, "open", _sim_open)
        mp.setattr(os, "scandir", _sim_scandir)
        mp.setattr(os, "lstat", _sim_lstat)
        mp.setattr(os, "fstat", _sim_fstat)
        mp.setattr(os, "fdopen", _sim_fdopen)
        mp.setattr(os, "close", _sim_close)
        mp.setattr(os.path, "realpath", _sim_realpath)
        outside_probe = tmp_path / f"outside_scan_ok_{reuse_fds}"
        outside_probe.mkdir(exist_ok=True)
        with os.scandir(outside_probe) as it_out:
            _ = list(it_out)
        case_sib = w_pos.parent / w_pos.name.swapcase()
        case_sib.mkdir(exist_ok=True)
        assert _is_within_exact_components(case_sib / "child", w_res) is False
        with os.scandir(case_sib) as it_sib:
            _ = list(it_sib)
        assert unexpected_path_scans == []
        with pytest.raises(PermissionError):
            os.scandir(w_pos)
        assert len(unexpected_path_scans) == 1
        unexpected_path_scans.clear()
        rcpt_sim, _ = gate.aggregate_partition_receipts(
            w_pos, python="3.14", partition_count=1, evidence_dir=ev_sim
        )
    assert unexpected_path_scans == [], f"path-based scandir called under POSIX sim: {unexpected_path_scans}"
    assert fd_scandir_calls >= 1, "simulated POSIX walk never called os.scandir(dir_fd)"
    assert dir_stat_calls >= 1, "simulated POSIX walk never called entry.stat on live dir_fd"
    assert ebadf_violations == [], f"POSIX dir_fd used after close (reuse={reuse_fds}): {ebadf_violations}"
    assert rcpt_sim["accepted"] is True, rcpt_sim.get("reasons")


def test_r42_single_root_pin_blocks_root_and_active_scan_rename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve
    w_single = tmp_path / "w_single_root"
    ev_single = tmp_path / "ev_single_root"
    _make_worker_attempt(w_single, 0, 1, 10.0, ids, full_inventory=ids)
    extra_sub = w_single / "extra_sub"
    extra_sub.mkdir()
    extra_res = extra_sub.resolve()
    w_res_before = w_single.resolve()
    st_before = os.stat(w_res_before)

    w_resolve_calls = 0
    probe_hit = False
    validate_probe_hit = False
    sub_rename_outcomes: list[bool] = []
    root_rename_outcomes: list[bool] = []
    between_phase_rename_outcomes: list[bool] = []
    between_phase_live_outcomes: list[bool] = []
    scan_live_outcomes: list[bool] = []
    root_opens_count = 0
    live_root_handles: dict[int, Path] = {}
    orig_nt_query = getattr(gate, "_GATE_NT_QUERY_DIR", None)
    orig_create_w = getattr(gate, "_GATE_CREATE_FILE_W", None)
    orig_close_h = getattr(gate, "_GATE_CLOSE_HANDLE", None)
    orig_validate = gate._validate_worker_fields
    orig_scandir = os.scandir
    orig_open = os.open
    orig_close = os.close

    def _has_live_root() -> bool:
        return any(_same_path_exact_components(p, w_res_before) for p in live_root_handles.values())

    def _count_root_resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
        nonlocal w_resolve_calls
        if self == w_single:
            w_resolve_calls += 1
        return orig_resolve(self, *args, **kwargs)

    def _spy_create_w(*args: Any) -> Any:
        nonlocal root_opens_count
        assert orig_create_w is not None
        h = orig_create_w(*args)
        if sys.platform == "win32" and h is not None and h != _OBS_INVALID_HANDLE:
            fp = _win_handle_final_path(int(h))
            if fp is not None and _same_path_exact_components(fp, w_res_before):
                root_opens_count += 1
                live_root_handles[int(h)] = fp
        return h

    def _spy_close_h(h: Any) -> Any:
        assert orig_close_h is not None
        live_root_handles.pop(int(h or 0), None)
        return orig_close_h(h)

    def _spy_posix_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        nonlocal root_opens_count
        fd = orig_open(path, flags, mode) if dir_fd is None else orig_open(path, flags, mode, dir_fd=dir_fd)
        fp = _fd_final_path(fd)
        if fp is not None and _same_path_exact_components(fp, w_res_before):
            root_opens_count += 1
            live_root_handles[fd] = fp
        return fd

    def _spy_posix_close(fd: int) -> None:
        live_root_handles.pop(fd, None)
        orig_close(fd)

    def _spy_validate_between_phases(w_obj: dict[str, object], w_pfx: str) -> Any:
        nonlocal validate_probe_hit
        res = orig_validate(w_obj, w_pfx)
        if not validate_probe_hit and w_pfx == "partition 0":
            validate_probe_hit = True
            between_phase_live_outcomes.append(_has_live_root())
            if sys.platform == "win32":
                _probe_dir_rename_blocked(
                    w_single, tmp_path / "w_single_between_phases", between_phase_rename_outcomes
                )
        return res

    def _probe_active_scan_win32() -> None:
        nonlocal probe_hit
        probe_hit = True
        scan_live_outcomes.append(_has_live_root())
        _probe_dir_rename_blocked(extra_sub, tmp_path / "extra_sub_renamed", sub_rename_outcomes)
        _probe_dir_rename_blocked(w_single, tmp_path / "w_single_renamed", root_rename_outcomes)

    def _probe_active_scan_nt_query(file_h: Any, *args: Any) -> Any:
        assert orig_nt_query is not None
        h_path = _win_handle_final_path(int(file_h or 0))
        if h_path is not None and _same_path_exact_components(h_path, extra_res):
            _probe_active_scan_win32()
        return orig_nt_query(file_h, *args)

    def _probe_active_scan_scandir(path: Any = ".") -> Any:
        nonlocal probe_hit
        if orig_nt_query is None:
            s_path = _resolve_scandir_path(path, orig_resolve)
            if s_path is not None and _same_path_exact_components(s_path, extra_res):
                if sys.platform == "win32":
                    _probe_active_scan_win32()
                else:
                    assert isinstance(path, int), f"expected scandir(dir_fd), got {type(path)}"
                    probe_hit = True
                    scan_live_outcomes.append(_has_live_root())
        return orig_scandir(path)

    with monkeypatch.context() as mp:
        mp.setattr(Path, "resolve", _count_root_resolve)
        mp.setattr(gate, "_validate_worker_fields", _spy_validate_between_phases)
        mp.setattr(os, "scandir", _probe_active_scan_scandir)
        if sys.platform == "win32":
            if orig_create_w is not None:
                mp.setattr(gate, "_GATE_CREATE_FILE_W", _spy_create_w)
            if orig_close_h is not None:
                mp.setattr(gate, "_GATE_CLOSE_HANDLE", _spy_close_h)
            if orig_nt_query is not None:
                mp.setattr(gate, "_GATE_NT_QUERY_DIR", _probe_active_scan_nt_query)
        else:
            mp.setattr(os, "open", _spy_posix_open)
            mp.setattr(os, "close", _spy_posix_close)
        rcpt_s, _ = gate.aggregate_partition_receipts(
            w_single, python="3.14", partition_count=1, evidence_dir=ev_single
        )
    assert rcpt_s["accepted"] is True, rcpt_s.get("reasons")
    assert validate_probe_hit is True, "_validate_worker_fields between-phase probe was not hit"
    assert _all_pin_probes_blocked(between_phase_live_outcomes) is True, (
        f"workers_root handle/fd was not held open between phases: {between_phase_live_outcomes}"
    )
    assert root_opens_count == 1, f"workers_root opened {root_opens_count} times instead of 1"
    assert probe_hit is True, "active scan directory enumeration probe was never hit"
    assert _all_pin_probes_blocked(scan_live_outcomes) is True, (
        f"workers_root handle/fd was not open during active scan: {scan_live_outcomes}"
    )
    assert w_resolve_calls <= 1, f"workers_dir resolved {w_resolve_calls} times instead of <= 1"
    st_after = os.stat(w_res_before)
    assert (st_before.st_dev, st_before.st_ino) == (st_after.st_dev, st_after.st_ino)
    if sys.platform == "win32":
        assert _all_pin_probes_blocked(between_phase_rename_outcomes) is True, (
            f"workers_root handle did not block root rename between phases: {between_phase_rename_outcomes}"
        )
        assert _all_pin_probes_blocked(sub_rename_outcomes) is True, (
            f"active scan handle did not block subdir rename: {sub_rename_outcomes}"
        )
        assert _all_pin_probes_blocked(root_rename_outcomes) is True, (
            f"pinned workers_root handle did not block root rename: {root_rename_outcomes}"
        )


def test_r42_internal_junction_inside_workers_root_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve
    w_int = tmp_path / "w_internal_junc"
    ev_int = tmp_path / "ev_internal_junc"
    _make_worker_attempt(w_int, 0, 1, 10.0, ids, full_inventory=ids)
    internal_att = w_int / "internal_alt_target"
    internal_att.mkdir()
    (internal_att / "source.json").write_text('{"sentinel": "SENTINEL_INTERNAL_JUNC"}', encoding="utf-8")
    (internal_att / "collected-full.json").write_text('["tests/test_a.py::t0"]', encoding="utf-8")
    (internal_att / "collected-partition.json").write_text('["tests/test_a.py::t0"]', encoding="utf-8")
    (internal_att / "junit-shard-0.xml").write_bytes(
        b'<?xml version="1.0" encoding="utf-8"?><testsuites>'
        b'<testsuite name="s" tests="1" time="0.01">'
        b'<testcase classname="tests.test_a" file="tests/test_a.py" name="t0" time="0.010"/></testsuite>'
        b"</testsuites>"
    )
    target_att = w_int / "part-0" / "attempt-mock-0"
    moved_int = tmp_path / "moved_int_att"
    orig_validate = gate._validate_worker_fields
    int_swapped = False
    post_swap_idx: int | None = None

    with _observe_raw_file_io(monkeypatch, orig_resolve) as int_events:
        def _swap_to_internal_junction(w_obj: dict[str, object], w_pfx: str) -> Any:
            nonlocal int_swapped, post_swap_idx
            res = orig_validate(w_obj, w_pfx)
            if not int_swapped and w_pfx == "partition 0":
                post_swap_idx = len(int_events)
                target_att.rename(moved_int)
                _make_dir_link(target_att, internal_att)
                int_swapped = True
            return res

        try:
            monkeypatch.setattr(gate, "_validate_worker_fields", _swap_to_internal_junction)
            rcpt_int, _ = gate.aggregate_partition_receipts(
                w_int, python="3.14", partition_count=1, evidence_dir=ev_int
            )
            assert rcpt_int["accepted"] is False
        finally:
            monkeypatch.undo()
            if int_swapped:
                _remove_dir_link(target_att)
    assert int_swapped is True
    assert post_swap_idx is not None
    internal_res = internal_att.resolve()
    assert _forbidden_io_events(int_events[post_swap_idx:], internal_res) == []
    disk_int = _read_verified_attempt_receipt(ev_int)
    assert disk_int["accepted"] is False
    assert disk_int["reasons"] == ["partition 0: worker directory escapes workers root"], disk_int["reasons"]


def _is_confined_posix_leaf_open(
    path: Any,
    dir_fd: int | None,
    live_dir_fds: dict[int, Path],
    expected_parent: Path,
    expected_leaf_name: str,
) -> bool:
    if isinstance(path, int):
        return False
    raw_name = os.fsdecode(path)
    if os.path.isabs(raw_name) or raw_name != expected_leaf_name:
        return False
    return (
        dir_fd is not None
        and dir_fd in live_dir_fds
        and _same_path_exact_components(live_dir_fds[dir_fd], expected_parent)
    )


def _extract_nt_object_name(oa_obj: Any) -> str | None:
    obj_ptr = getattr(oa_obj, "ObjectName", None)
    if not obj_ptr:
        return None
    un_str = getattr(obj_ptr, "contents", None)
    if un_str is None:
        return None
    buf = getattr(un_str, "Buffer", None)
    length = int(getattr(un_str, "Length", 0) or 0)
    if not buf or length <= 0:
        return ""
    return ctypes.wstring_at(buf, length // 2)


def _all_pin_probes_blocked(outcomes: Sequence[bool]) -> bool:
    return bool(outcomes) and all(outcomes)


def _probe_dir_rename_blocked(target_dir: Path, moved_dir: Path, outcomes: list[bool]) -> bool:
    try:
        target_dir.rename(moved_dir)
    except PermissionError:
        outcomes.append(True)
        return True
    moved_dir.rename(target_dir)
    outcomes.append(False)
    return False


def test_r42_ancestor_handles_retained_and_case_sensitive_nt_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]
    w_anc = tmp_path / "w_anc_retain"
    ev_anc = tmp_path / "ev_anc_retain"
    _make_worker_attempt(w_anc, 0, 1, 10.0, ids, full_inventory=ids)
    part_dir = w_anc / "part-0"
    att_anc = part_dir / "attempt-mock-0"
    mid_dir = att_anc / "mid"
    deep_dir = mid_dir / "deep"
    deep_dir.mkdir(parents=True)
    deep_file = deep_dir / "extra.json"
    deep_file.write_bytes(b'{"deep": true}')
    r_anc = json.loads((att_anc / "receipt.json").read_text(encoding="utf-8"))
    r_anc["evidence"]["manifest"]["mid/deep/extra.json"] = digest_bytes(b'{"deep": true}')
    del r_anc["receipt_digest"]
    r_anc["receipt_digest"] = digest_bytes(canonical_json(r_anc))
    (att_anc / "receipt.json").write_text(json.dumps(r_anc, indent=2), encoding="utf-8")

    orig_resolve = Path.resolve
    deep_file_res = deep_file.resolve()
    deep_res = deep_dir.resolve()
    mid_res = mid_dir.resolve()
    # Self-checks for oracle helpers must execute even before Phase 2 production helpers exist.
    assert _is_confined_posix_leaf_open("extra.json", 42, {42: deep_res}, deep_res, "extra.json") is True
    assert _is_confined_posix_leaf_open(str(deep_file_res), 42, {42: deep_res}, deep_res, "extra.json") is False
    assert _is_confined_posix_leaf_open("deep/extra.json", 41, {41: mid_res}, deep_res, "extra.json") is False
    assert _is_confined_posix_leaf_open("extra.json", None, {42: deep_res}, deep_res, "extra.json") is False
    assert _all_pin_probes_blocked([True, True]) is True
    assert _all_pin_probes_blocked([False, True]) is False
    assert _all_pin_probes_blocked([]) is False

    is_final_within = getattr(gate, "_is_final_path_within", None)
    assert is_final_within is not None, "scripts.gate must expose _is_final_path_within"

    unidentified_opens: list[str] = []
    if sys.platform == "win32":
        assert is_final_within(Path(r"C:\Root\DirA\file.txt"), Path(r"c:\Root\DirA")) is True
        assert is_final_within(Path(r"C:\Root\dira\file.txt"), Path(r"C:\Root\DirA")) is False

        prev_nt_create = getattr(gate, "_GATE_NT_CREATE_FILE", None)
        prev_create_w = getattr(gate, "_GATE_CREATE_FILE_W", None)
        prev_close_h = getattr(gate, "_GATE_CLOSE_HANDLE", None)
        assert prev_nt_create is not None, "scripts.gate must expose _GATE_NT_CREATE_FILE"
        assert prev_create_w is not None, "scripts.gate must expose _GATE_CREATE_FILE_W"
        assert prev_close_h is not None, "scripts.gate must expose _GATE_CLOSE_HANDLE"
        nt_attrs_seen: list[int] = []
        deep_rename_outcomes: list[bool] = []
        live_handles: dict[int, Path] = {}
        leaf_opens: list[tuple[str, bool, str | None, list[Path], bool]] = []
        expected_ancestor_paths = [
            ("root", w_anc.resolve()),
            ("part", part_dir.resolve()),
            ("att", att_anc.resolve()),
            ("mid", mid_res),
            ("deep", deep_res),
        ]

        with _observe_raw_file_io(monkeypatch, orig_resolve) as anc_events:
            wrapped_nt_create = getattr(gate, "_GATE_NT_CREATE_FILE", prev_nt_create)
            wrapped_create_w = getattr(gate, "_GATE_CREATE_FILE_W", prev_create_w)

            def _spy_create_w_anc(*args: Any) -> Any:
                pre_snap = list(live_handles.values())
                h = wrapped_create_w(*args)
                if h is not None and h != _OBS_INVALID_HANDLE:
                    fp = _win_handle_final_path(int(h))
                    if fp is None:
                        unidentified_opens.append(f"create_w:{int(h)}")
                    else:
                        if _same_path_exact_components(fp, deep_file_res):
                            leaf_opens.append(("win_create_file", False, None, pre_snap, False))
                        live_handles[int(h)] = fp
                return h

            def _spy_close_h_anc(h: Any) -> Any:
                assert prev_close_h is not None
                live_handles.pop(int(h or 0), None)
                return prev_close_h(h)

            def _spy_nt_create_anc(file_h_ref: Any, access: Any, oa_ptr: Any, *rest: Any) -> Any:
                oa_obj = getattr(oa_ptr, "_obj", None)
                pre_snap = list(live_handles.values())
                used_deep_root = False
                pin_blocked_here = False
                nt_rel_name: str | None = None
                if oa_obj is not None:
                    nt_attrs_seen.append(int(oa_obj.Attributes))
                    nt_rel_name = _extract_nt_object_name(oa_obj)
                    root_h = int(oa_obj.RootDirectory or 0)
                    if root_h:
                        h_path = _win_handle_final_path(root_h)
                        if h_path is None:
                            unidentified_opens.append(f"nt_root:{root_h}")
                        elif _same_path_exact_components(h_path, deep_res):
                            used_deep_root = True
                            pin_blocked_here = _probe_dir_rename_blocked(
                                deep_dir, att_anc / "mid" / "deep_moved", deep_rename_outcomes
                            )
                status = wrapped_nt_create(file_h_ref, access, oa_ptr, *rest)
                if (int(status) & 0xFFFFFFFF) == 0:
                    h_out = int(ctypes.cast(file_h_ref, ctypes.POINTER(wintypes.HANDLE)).contents.value or 0)
                    if not h_out:
                        unidentified_opens.append("nt_out:null")
                    else:
                        fp_out = _win_handle_final_path(h_out)
                        if fp_out is None:
                            unidentified_opens.append(f"nt_out:{h_out}")
                        else:
                            if _same_path_exact_components(fp_out, deep_file_res):
                                leaf_opens.append(
                                    ("win_nt_create_file", used_deep_root, nt_rel_name, pre_snap, pin_blocked_here)
                                )
                            live_handles[h_out] = fp_out
                return status

            with monkeypatch.context() as mp_nt:
                mp_nt.setattr(gate, "_GATE_CREATE_FILE_W", _spy_create_w_anc)
                mp_nt.setattr(gate, "_GATE_CLOSE_HANDLE", _spy_close_h_anc)
                mp_nt.setattr(gate, "_GATE_NT_CREATE_FILE", _spy_nt_create_anc)
                rcpt_anc, _ = gate.aggregate_partition_receipts(
                    w_anc, python="3.14", partition_count=1, evidence_dir=ev_anc
                )
        assert rcpt_anc["accepted"] is True, rcpt_anc.get("reasons")
        assert unidentified_opens == [], f"unidentified Win32 handles encountered: {unidentified_opens}"
        assert [e for e in anc_events if e[0].startswith("unknown_")] == [], anc_events
        bypass_opens = [
            (k, p)
            for k, p in anc_events
            if k in ("open_path", "posix_open") and _same_path_exact_components(p, deep_file_res)
        ]
        assert bypass_opens == [], f"leaf extra.json opened outside confined Win32 handle chain: {bypass_opens}"
        obs_leaf_nt_opens = [
            p
            for k, p in anc_events
            if k == "win_nt_create_file" and _same_path_exact_components(p, deep_file_res)
        ]
        assert leaf_opens and len(leaf_opens) == len(obs_leaf_nt_opens), (
            f"reconciliation mismatch: spy={len(leaf_opens)} obs={len(obs_leaf_nt_opens)}"
        )
        for snap_idx, (api_name, used_deep_root, nt_rel_name, snap_paths, pin_blocked) in enumerate(leaf_opens):
            assert api_name == "win_nt_create_file" and used_deep_root is True and nt_rel_name == "extra.json", (
                f"leaf open #{snap_idx} unconfined: api={api_name} used_deep_root={used_deep_root} rel={nt_rel_name!r}"
            )
            assert pin_blocked is True, f"leaf parent handle did not block directory rename at open #{snap_idx}"
            missing_live = [
                label
                for label, anc_res in expected_ancestor_paths
                if not any(_same_path_exact_components(lp, anc_res) for lp in snap_paths)
            ]
            assert missing_live == [], (
                f"ancestor handles closed before leaf open #{snap_idx}: {missing_live} live={snap_paths}"
            )
        assert _all_pin_probes_blocked(deep_rename_outcomes) is True, (
            f"leaf parent rename succeeded on at least one probe: {deep_rename_outcomes}"
        )
        assert nt_attrs_seen and all(attr == 0 for attr in nt_attrs_seen), nt_attrs_seen
    else:
        assert is_final_within(Path("/root/DirA/file.txt"), Path("/root/DirA")) is True
        assert is_final_within(Path("/root/dira/file.txt"), Path("/root/DirA")) is False
        live_dir_fds: dict[int, Path] = {}
        posix_leaf_opens: list[tuple[bool, list[Path]]] = []
        expected_ancestors = {
            w_anc.resolve(),
            part_dir.resolve(),
            att_anc.resolve(),
            mid_res,
            deep_res,
        }

        with _observe_raw_file_io(monkeypatch, orig_resolve) as anc_events:
            wrapped_open = os.open
            orig_close = os.close

            def _spy_open_anc(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
                pre_snap = list(live_dir_fds.values())
                fd = (
                    wrapped_open(path, flags, mode)
                    if dir_fd is None
                    else wrapped_open(path, flags, mode, dir_fd=dir_fd)
                )
                fp = _fd_final_path(fd)
                if fp is None:
                    unidentified_opens.append(f"posix_open:{fd}:{path!r}")
                else:
                    if _same_path_exact_components(fp, deep_file_res):
                        used_deep_fd = _is_confined_posix_leaf_open(path, dir_fd, live_dir_fds, deep_res, "extra.json")
                        posix_leaf_opens.append((used_deep_fd, pre_snap))
                    if stat.S_ISDIR(os.fstat(fd).st_mode):
                        live_dir_fds[fd] = fp
                return fd

            def _spy_close_anc(fd: int) -> None:
                live_dir_fds.pop(fd, None)
                orig_close(fd)

            with monkeypatch.context() as mp_p:
                mp_p.setattr(os, "open", _spy_open_anc)
                mp_p.setattr(os, "close", _spy_close_anc)
                rcpt_anc, _ = gate.aggregate_partition_receipts(
                    w_anc, python="3.14", partition_count=1, evidence_dir=ev_anc
                )
        assert rcpt_anc["accepted"] is True, rcpt_anc.get("reasons")
        assert unidentified_opens == [], f"unidentified POSIX fds encountered: {unidentified_opens}"
        assert [e for e in anc_events if e[0].startswith("unknown_")] == [], anc_events
        bypass_opens = [
            (k, p)
            for k, p in anc_events
            if k == "open_path" and _same_path_exact_components(p, deep_file_res)
        ]
        assert bypass_opens == [], f"leaf extra.json opened via path instead of dir_fd: {bypass_opens}"
        obs_leaf_posix_opens = [
            p
            for k, p in anc_events
            if k == "posix_open" and _same_path_exact_components(p, deep_file_res)
        ]
        assert posix_leaf_opens and len(posix_leaf_opens) == len(obs_leaf_posix_opens), (
            f"reconciliation mismatch: spy={len(posix_leaf_opens)} obs={len(obs_leaf_posix_opens)}"
        )
        for snap_idx, (used_deep_fd, snap_paths) in enumerate(posix_leaf_opens):
            assert used_deep_fd is True, f"leaf open #{snap_idx} did not use confined deep_dir dir_fd + relative name"
            missing = expected_ancestors - set(snap_paths)
            assert not missing, f"missing retained ancestor dir_fds at leaf open #{snap_idx}: {missing}"


def _build_r42_binding_fixture(w_dir: Path) -> tuple[Path, Path, list[str], bytes]:
    part0_ids = ["tests/test_a.py::t0"]
    part1_ids = ["tests/test_b.py::t1"]
    full_ids = ["tests/test_a.py::t0", "tests/test_b.py::t1"]
    _make_worker_attempt(w_dir, 0, 2, 10.0, part0_ids, full_inventory=full_ids)
    _make_worker_attempt(w_dir, 1, 2, 10.0, part1_ids, full_inventory=full_ids)
    att_0 = w_dir / "part-0" / "attempt-mock-0"
    att_1 = w_dir / "part-1" / "attempt-mock-1"
    junit_025 = (
        b'<?xml version="1.0" encoding="utf-8"?><testsuites>'
        b'<testsuite name="s0" tests="1" time="0.250">'
        b'<testcase classname="tests.test_a" file="tests/test_a.py" name="t0" time="0.250"/></testsuite>'
        b"</testsuites>"
    )
    junit_050 = (
        b'<?xml version="1.0" encoding="utf-8"?><testsuites>'
        b'<testsuite name="s1" tests="1" time="0.500">'
        b'<testcase classname="tests.test_b" file="tests/test_b.py" name="t1" time="0.500"/></testsuite>'
        b"</testsuites>"
    )
    distinct_full_bytes = b'[  "tests/test_a.py::t0", "tests/test_b.py::t1"]'
    (att_0 / "collected-full.json").write_bytes(distinct_full_bytes)
    for att_p, j_bytes in ((att_0, junit_025), (att_1, junit_050)):
        (att_p / "junit-shard-0.xml").write_bytes(j_bytes)
        r_obj = json.loads((att_p / "receipt.json").read_text(encoding="utf-8"))
        if att_p == att_0:
            r_obj["evidence"]["manifest"]["collected-full.json"] = digest_bytes(distinct_full_bytes)
        r_obj["evidence"]["manifest"]["junit-shard-0.xml"] = digest_bytes(j_bytes)
        del r_obj["receipt_digest"]
        r_obj["receipt_digest"] = digest_bytes(canonical_json(r_obj))
        (att_p / "receipt.json").write_text(json.dumps(r_obj, indent=2), encoding="utf-8")

    all_artifact_bytes = [
        (att_0 / "collected-full.json").read_bytes(),
        (att_0 / "collected-partition.json").read_bytes(),
        (att_0 / "junit-shard-0.xml").read_bytes(),
        (att_1 / "collected-full.json").read_bytes(),
        (att_1 / "collected-partition.json").read_bytes(),
        (att_1 / "junit-shard-0.xml").read_bytes(),
    ]
    assert len(set(all_artifact_bytes)) == 6
    assert len({digest_bytes(b) for b in all_artifact_bytes}) == 6
    return att_0, att_1, full_ids, junit_025


def test_r42_manifest_binding_positive_twin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    orig_resolve = Path.resolve
    w_pos = tmp_path / "w_pos_bind_twin"
    ev_pos = tmp_path / "ev_pos_bind_twin"
    att_0, att_1, _, _ = _build_r42_binding_fixture(w_pos)
    with _observe_raw_file_io(monkeypatch, orig_resolve) as pos_events:
        rcpt_pos, _ = gate.aggregate_partition_receipts(w_pos, python="3.14", partition_count=2, evidence_dir=ev_pos)
    assert rcpt_pos["accepted"] is True, rcpt_pos.get("reasons")
    _assert_observed_worker_reads(pos_events, att_0)
    _assert_observed_worker_reads(pos_events, att_1)
    disk_pos = _read_verified_attempt_receipt(ev_pos)
    assert disk_pos["total_junit_seconds"] == pytest.approx(0.75)


@pytest.mark.parametrize("consumer", ["collected_full", "collected_partition", "junit"])
@pytest.mark.parametrize("mut_mode", ["in_place", "os_replace"])
def test_r42_manifest_verified_bytes_bound_to_all_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, consumer: str, mut_mode: str
) -> None:
    orig_resolve = Path.resolve
    orig_digest: Callable[[bytes], str] = gate.digest_bytes  # type: ignore[attr-defined]
    orig_loads = json.loads
    orig_parse_junit = gate._parse_junit_items

    w_dir = tmp_path / f"w_bind_{consumer}_{mut_mode}"
    ev_dir = tmp_path / f"ev_bind_{consumer}_{mut_mode}"
    att_0, _, full_ids, junit_025 = _build_r42_binding_fixture(w_dir)

    if consumer == "collected_full":
        target_file = att_0 / "collected-full.json"
        orig_bytes = target_file.read_bytes()
        post_hash_bytes = b'["tests/test_a.py::t0", "tests/test_a.py::t_injected"]'
    elif consumer == "collected_partition":
        target_file = att_0 / "collected-partition.json"
        orig_bytes = target_file.read_bytes()
        post_hash_bytes = b'["tests/test_a.py::t0", "tests/test_a.py::t_injected"]'
    else:
        target_file = att_0 / "junit-shard-0.xml"
        orig_bytes = junit_025
        post_hash_bytes = (
            b'<?xml version="1.0" encoding="utf-8"?><testsuites>'
            b'<testsuite name="s0" tests="1" time="99.500">'
            b'<testcase classname="tests.test_a" file="tests/test_a.py" name="t0" time="99.500"/></testsuite>'
            b"</testsuites>"
        )
    orig_target_digest = orig_digest(orig_bytes)

    mutated = False
    seen_json: list[str] = []
    seen_junit: list[bytes] = []

    def _mutate_after_hash(raw: bytes) -> str:
        nonlocal mutated
        dig = orig_digest(raw)
        if not mutated and dig == orig_target_digest and raw == orig_bytes:
            with _suspend_test_scaffolding_io():
                if mut_mode == "in_place":
                    target_file.write_bytes(post_hash_bytes)
                else:
                    stg = tmp_path / f"stg_{consumer}_{mut_mode}_{target_file.name}"
                    stg.write_bytes(post_hash_bytes)
                    os.replace(stg, target_file)
            mutated = True
        return dig

    def _spy_loads(s: str, *args: Any, **kwargs: Any) -> Any:
        seen_json.append(s)
        return orig_loads(s, *args, **kwargs)

    def _spy_junit(raw: bytes) -> tuple[list[tuple[str, str]], float]:
        seen_junit.append(raw)
        return orig_parse_junit(raw)

    with monkeypatch.context() as mp:
        mp.setattr(gate, "digest_bytes", _mutate_after_hash)
        mp.setattr(json, "loads", _spy_loads)
        mp.setattr(gate, "_parse_junit_items", _spy_junit)
        with _observe_raw_file_io(monkeypatch, orig_resolve) as bind_events:
            rcpt_b, _ = gate.aggregate_partition_receipts(
                w_dir, python="3.14", partition_count=2, evidence_dir=ev_dir
            )
    assert mutated is True
    assert rcpt_b["accepted"] is True, rcpt_b.get("reasons")
    if consumer in ("collected_full", "collected_partition"):
        assert not any("t_injected" in s for s in seen_json)
    else:
        assert not any(b"99.500" in b for b in seen_junit)
    disk_b = _read_verified_attempt_receipt(ev_dir)
    assert disk_b["accepted"] is True and disk_b["reasons"] == []
    assert disk_b["total_junit_seconds"] == pytest.approx(0.75)
    assert disk_b["test_inventory_digest"] == digest_bytes(canonical_json(full_ids))
    att_0_res = att_0.resolve()
    open_kind = "win_nt_create_file" if sys.platform == "win32" else "posix_open"
    target_opens = [
        p.name
        for kind, p in bind_events
        if kind == open_kind and _same_path_exact_components(p.parent, att_0_res) and p.name == target_file.name
    ]
    assert len(target_opens) == 1, f"{consumer} ({mut_mode}) opened {len(target_opens)} times: {target_opens}"
    target_read_runs = [
        name
        for name, _ in itertools.groupby(
            p.name
            for kind, p in bind_events
            if kind == "file_read" and _same_path_exact_components(p.parent, att_0_res)
        )
        if name == target_file.name
    ]
    assert len(target_read_runs) == 1, f"{consumer} ({mut_mode}) read runs {len(target_read_runs)}: {target_read_runs}"


@pytest.mark.parametrize("leaf_name", ["receipt.json", "source.json"])
def test_r42_dir_replaces_leaf_terminal_receipt(tmp_path: Path, leaf_name: str) -> None:
    ids = ["tests/test_a.py::t0"]
    w_dir = tmp_path / f"w_dir_leaf_{leaf_name}"
    ev_dir = tmp_path / f"ev_dir_leaf_{leaf_name}"
    _make_worker_attempt(w_dir, 0, 1, 10.0, ids, full_inventory=ids)
    leaf_p = w_dir / "part-0" / "attempt-mock-0" / leaf_name
    leaf_p.unlink()
    leaf_p.mkdir()
    rcpt_d, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
    assert rcpt_d["accepted"] is False
    disk_d = _read_verified_attempt_receipt(ev_dir)
    assert disk_d["accepted"] is False and disk_d["reasons"]


def _remove_cyclic_link(link_path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        if sys.platform == "win32":
            os.rmdir(link_path)
        else:
            os.unlink(link_path)


def _create_cyclic_link_pair(link_a: Path, link_b: Path) -> None:
    with _suspend_test_scaffolding_io():
        if sys.platform == "win32":
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_a), str(link_b)],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_b), str(link_a)],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            os.symlink(str(link_b), str(link_a))
            os.symlink(str(link_a), str(link_b))


@pytest.mark.parametrize("site", ["workers_dir", "w_dir", "artifact"])
def test_r42_symlink_loop_terminal_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    ids = ["tests/test_a.py::t0"]
    orig_resolve = Path.resolve

    # 1. Genuine OS-level cyclic link (POSIX symlink cycle / Win32 mutual junction cycle) at target site.
    w_loop = tmp_path / f"w_loop_{site}"
    ev_loop = tmp_path / f"ev_loop_{site}"
    _make_worker_attempt(w_loop, 0, 1, 10.0, ids, full_inventory=ids)
    att_loop = w_loop / "part-0" / "attempt-mock-0"
    partner_link = tmp_path / f"loop_partner_{site}"
    created_pair: tuple[Path, Path] | None = None
    try:
        if site == "workers_dir":
            target_dir = tmp_path / "w_loop_entry"
            _create_cyclic_link_pair(target_dir, partner_link)
            created_pair = (target_dir, partner_link)
            rcpt_l, _ = gate.aggregate_partition_receipts(
                target_dir, python="3.14", partition_count=1, evidence_dir=ev_loop
            )
        elif site == "w_dir":
            shutil.rmtree(att_loop)
            _create_cyclic_link_pair(att_loop, partner_link)
            created_pair = (att_loop, partner_link)
            rcpt_l, _ = gate.aggregate_partition_receipts(
                w_loop, python="3.14", partition_count=1, evidence_dir=ev_loop
            )
        else:
            src_loop = att_loop / "source.json"
            src_loop.unlink()
            _create_cyclic_link_pair(src_loop, partner_link)
            created_pair = (src_loop, partner_link)
            rcpt_l, _ = gate.aggregate_partition_receipts(
                w_loop, python="3.14", partition_count=1, evidence_dir=ev_loop
            )
    finally:
        if created_pair is not None:
            _remove_cyclic_link(created_pair[0])
            _remove_cyclic_link(created_pair[1])
    assert rcpt_l["accepted"] is False
    disk_l = _read_verified_attempt_receipt(ev_loop)
    assert disk_l["accepted"] is False and disk_l["reasons"]

    # 2. For workers_dir, also verify Py3.11 RuntimeError on Path.resolve produces terminal receipt.
    if site == "workers_dir":
        w_rt = tmp_path / "w_loop_runtime"
        ev_rt = tmp_path / "ev_loop_runtime"
        _make_worker_attempt(w_rt, 0, 1, 10.0, ids, full_inventory=ids)
        resolve_raised = False

        def _loop_resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
            nonlocal resolve_raised
            if self == w_rt:
                resolve_raised = True
                raise RuntimeError(f"Symlink loop from {self}")
            return orig_resolve(self, *args, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(Path, "resolve", _loop_resolve)
            rcpt_rt, _ = gate.aggregate_partition_receipts(
                w_rt, python="3.14", partition_count=1, evidence_dir=ev_rt
            )
        assert resolve_raised is True
        assert rcpt_rt["accepted"] is False
        disk_rt = _read_verified_attempt_receipt(ev_rt)
        assert disk_rt["accepted"] is False and disk_rt["reasons"]


def test_r42_posix_nonblocking_fifo_refused_finitely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]

    # 1. Real POSIX mkfifo without writer, enforced in child process with hard parent timeout=2.0s.
    if hasattr(os, "mkfifo"):
        w_fifo_real = tmp_path / "w_fifo_real"
        ev_fifo_real = tmp_path / "ev_fifo_real"
        _make_worker_attempt(w_fifo_real, 0, 1, 10.0, ids, full_inventory=ids)
        fifo_p = w_fifo_real / "part-0" / "attempt-mock-0" / "source.json"
        fifo_p.unlink()
        os.mkfifo(fifo_p)
        child_code = textwrap.dedent(
            """
            import json, pathlib, sys
            from scripts import gate
            w_dir = pathlib.Path(sys.argv[1])
            ev_dir = pathlib.Path(sys.argv[2])
            rcpt, _ = gate.aggregate_partition_receipts(w_dir, python="3.14", partition_count=1, evidence_dir=ev_dir)
            print(json.dumps({"accepted": rcpt["accepted"], "reasons": rcpt["reasons"]}))
            """
        )
        try:
            proc = subprocess.run(
                [sys.executable, "-c", child_code, str(w_fifo_real), str(ev_fifo_real)],
                cwd=str(Path(__file__).resolve().parents[2]),
                timeout=2.0,
                capture_output=True,
                text=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            pytest.fail("aggregate_partition_receipts blocked on POSIX FIFO without writer (> 2.0s)")
        assert proc.returncode == 0, f"FIFO child exited {proc.returncode}: stderr={proc.stderr}"
        child_out = json.loads(proc.stdout.strip().splitlines()[-1])
        assert child_out["accepted"] is False
        disk_fr = _read_verified_attempt_receipt(ev_fifo_real)
        assert disk_fr["accepted"] is False and disk_fr["reasons"]

    # 2. Deterministic cross-OS POSIX O_NONBLOCK FIFO simulation.
    w_fifo = tmp_path / "w_fifo_sim"
    ev_fifo = tmp_path / "ev_fifo_sim"
    _make_worker_attempt(w_fifo, 0, 1, 10.0, ids, full_inventory=ids)
    src_fifo = (w_fifo / "part-0" / "attempt-mock-0" / "source.json").resolve()
    w_res = w_fifo.resolve()

    orig_open = os.open
    orig_scandir = os.scandir
    orig_lstat = os.lstat
    orig_fstat = os.fstat
    orig_stat = os.stat
    orig_fdopen = os.fdopen
    orig_close = os.close
    orig_realpath = os.path.realpath
    fifo_fd_base = 20_000
    fifo_table: dict[int, tuple[Path, bool]] = {}
    leaf_open_flags: list[int] = []
    unexpected_fifo_path_scans: list[str] = []
    nonblock_flag = int(getattr(os, "O_NONBLOCK", 0o4000))

    class _FakeFifoEntry:
        def __init__(self, name: str, bound_dir: Path) -> None:
            self.name = name
            self.path = str(bound_dir / name)
            self._bound_dir = bound_dir

        def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
            t_p = self._bound_dir / self.name
            return orig_stat(t_p) if follow_symlinks else orig_lstat(t_p)

    class _FakeFifoScan:
        def __init__(self, bound_dir: Path) -> None:
            self._items = [_FakeFifoEntry(name, bound_dir) for name in sorted(os.listdir(bound_dir))]

        def __enter__(self) -> list[_FakeFifoEntry]:
            return self._items

        def __exit__(self, *exc: Any) -> None:
            return None

    def _fifo_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        nonlocal fifo_fd_base
        if dir_fd is not None and dir_fd >= 20_000:
            target = (fifo_table[dir_fd][0] / os.fsdecode(path)).resolve()
            if target == src_fifo:
                leaf_open_flags.append(int(flags))
                assert int(flags) & nonblock_flag, f"POSIX leaf open must set O_NONBLOCK (got flags={flags:#x})"
            fd = fifo_fd_base
            fifo_fd_base += 1
            fifo_table[fd] = (target, True)
            return fd
        if not isinstance(path, int):
            p_abs = Path(os.path.abspath(os.fsdecode(path)))
            if _is_within_exact_components(p_abs, w_res):
                fd = fifo_fd_base
                fifo_fd_base += 1
                fifo_table[fd] = (p_abs.resolve(), True)
                return fd
        return orig_open(path, flags, mode) if dir_fd is None else orig_open(path, flags, mode, dir_fd=dir_fd)

    def _fifo_scandir(path: Any = ".") -> Any:
        if isinstance(path, int) and path >= 20_000:
            return _FakeFifoScan(fifo_table[path][0])
        if not isinstance(path, int):
            p_abs = Path(os.path.abspath(os.fsdecode(path)))
            if not _is_within_exact_components(p_abs, w_res):
                return orig_scandir(path)
        unexpected_fifo_path_scans.append(os.fsdecode(path))
        raise PermissionError(errno.EACCES, "path-based os.scandir forbidden under simulated POSIX FIFO check")

    def _fifo_lstat(path: Any, *, dir_fd: int | None = None) -> os.stat_result:
        target = (fifo_table[dir_fd][0] / os.fsdecode(path)) if (dir_fd is not None and dir_fd >= 20_000) else path
        return orig_lstat(target)

    def _fifo_fstat(fd: int) -> os.stat_result:
        if fd >= 20_000:
            p = fifo_table[fd][0]
            real_st = orig_stat(p)
            if p == src_fifo:
                vals = list(real_st)
                vals[0] = stat.S_IFIFO | 0o600
                return os.stat_result(vals)
            return real_st
        return orig_fstat(fd)

    def _fifo_close(fd: int) -> None:
        if fd >= 20_000:
            fifo_table[fd] = (fifo_table[fd][0], False)
            return
        orig_close(fd)

    class _FifoBytesIO(io.BytesIO):
        def __init__(self, initial: bytes, fd: int) -> None:
            super().__init__(initial)
            self._fd = fd

        def close(self) -> None:
            try:
                super().close()
            finally:
                if fifo_table.get(self._fd, (Path("."), False))[1]:
                    _fifo_close(self._fd)

    def _fifo_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if fd >= 20_000:
            return _FifoBytesIO(fifo_table[fd][0].read_bytes(), fd)
        return orig_fdopen(fd, mode, *args, **kwargs)

    with monkeypatch.context() as mp_fifo:
        mp_fifo.setattr(sys, "platform", "linux")
        mp_fifo.setattr(os, "O_NONBLOCK", nonblock_flag, raising=False)
        mp_fifo.setattr(os, "open", _fifo_open)
        mp_fifo.setattr(os, "scandir", _fifo_scandir)
        mp_fifo.setattr(os, "lstat", _fifo_lstat)
        mp_fifo.setattr(os, "fstat", _fifo_fstat)
        mp_fifo.setattr(os, "fdopen", _fifo_fdopen)
        mp_fifo.setattr(os, "close", _fifo_close)
        mp_fifo.setattr(os.path, "realpath", lambda p, strict=False: orig_realpath(p))
        outside_fifo_probe = tmp_path / "outside_fifo_scan_ok"
        outside_fifo_probe.mkdir(exist_ok=True)
        with os.scandir(outside_fifo_probe) as it_fifo_out:
            _ = list(it_fifo_out)
        case_sib_fifo = w_fifo.parent / w_fifo.name.swapcase()
        case_sib_fifo.mkdir(exist_ok=True)
        assert _is_within_exact_components(case_sib_fifo / "child", w_res) is False
        with os.scandir(case_sib_fifo) as it_fifo_sib:
            _ = list(it_fifo_sib)
        assert unexpected_fifo_path_scans == []
        with pytest.raises(PermissionError):
            os.scandir(w_fifo)
        assert len(unexpected_fifo_path_scans) == 1
        unexpected_fifo_path_scans.clear()
        rcpt_f, _ = gate.aggregate_partition_receipts(w_fifo, python="3.14", partition_count=1, evidence_dir=ev_fifo)
    assert unexpected_fifo_path_scans == [], unexpected_fifo_path_scans
    assert leaf_open_flags, "leaf open was not observed"
    assert rcpt_f["accepted"] is False
    disk_f = _read_verified_attempt_receipt(ev_fifo)
    assert disk_f["accepted"] is False
    assert any("unreadable artifact source.json" in r for r in disk_f["reasons"]), disk_f["reasons"]


def _clone_stat_with_dev_ino(base: os.stat_result, *, st_dev: int, st_ino: int) -> os.stat_result:
    return os.stat_result(
        (
            base.st_mode,
            st_ino,
            st_dev,
            base.st_nlink,
            base.st_uid,
            base.st_gid,
            base.st_size,
            base.st_atime,
            base.st_mtime,
            base.st_ctime,
        )
    )


@contextlib.contextmanager
def _posix_dev_ino_sim(
    monkeypatch: pytest.MonkeyPatch,
    sim_root: Path,
    *,
    open_target_override: Callable[[Path, int | None, int], Path | None] | None = None,
    fstat_override: Callable[[Path, os.stat_result], os.stat_result | None] | None = None,
    lstat_override: Callable[[Path, int], os.stat_result | None] | None = None,
) -> Iterator[dict[str, Any]]:
    """Simulate POSIX dir_fd/fstat/lstat without calling realpath/resolve inside hooks."""
    orig_open = os.open
    orig_scandir = os.scandir
    orig_lstat = os.lstat
    orig_fstat = os.fstat
    orig_stat = os.stat
    orig_fdopen = os.fdopen
    orig_close = os.close
    orig_realpath = os.path.realpath

    sim_root_res = sim_root.resolve()
    sim_root_abs = Path(os.path.normpath(os.path.abspath(str(sim_root))))
    next_fd = 30_000
    fd_table: dict[int, tuple[Path, bool]] = {}
    lstat_counts: dict[str, int] = {}
    bypass_lstat = False
    state: dict[str, Any] = {
        "open_events": [],
        "fd_scandir_calls": 0,
        "unexpected_path_scans": [],
        "fstat_calls": 0,
        "lstat_calls": 0,
        "fdopen_paths": [],
        "leaked_fds": lambda: [fd for fd, (_, is_open) in fd_table.items() if is_open],
    }

    def _lex_norm(path_like: Any) -> Path:
        p_abs = Path(os.path.normpath(os.path.abspath(os.fsdecode(path_like))))
        if sim_root_abs != sim_root_res and p_abs.parts[: len(sim_root_abs.parts)] == sim_root_abs.parts:
            return sim_root_res.joinpath(*p_abs.parts[len(sim_root_abs.parts) :])
        return p_abs

    def _alloc_fd(target_p: Path) -> int:
        nonlocal next_fd
        fd = next_fd
        next_fd += 1
        fd_table[fd] = (target_p, True)
        return fd

    class _FakePosixEntry:
        def __init__(self, name: str, dir_fd: int, bound_dir: Path) -> None:
            self.name = name
            self.path = str(bound_dir / name)
            self._dir_fd = dir_fd
            self._bound_dir = bound_dir

        def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
            entry = fd_table.get(self._dir_fd)
            if entry is None or not entry[1] or entry[0] != self._bound_dir:
                raise OSError(errno.EBADF, "Bad file descriptor")
            target = self._bound_dir / self.name
            return orig_stat(target) if follow_symlinks else orig_lstat(target)

    class _FakeScandirCtx:
        def __init__(self, fd: int) -> None:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "Bad file descriptor")
            bound_dir = entry[0]
            self._items = [_FakePosixEntry(name, fd, bound_dir) for name in sorted(os.listdir(bound_dir))]

        def __enter__(self) -> list[_FakePosixEntry]:
            return self._items

        def __exit__(self, *exc: Any) -> None:
            return None

    def _sim_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if dir_fd is not None and dir_fd >= 30_000:
            entry = fd_table.get(dir_fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "Bad file descriptor")
            logical_target = _lex_norm(entry[0] / os.fsdecode(path))
            actual_target = (
                open_target_override(logical_target, dir_fd, len(state["open_events"]))
                if open_target_override is not None
                else None
            ) or logical_target
            if not actual_target.exists():
                raise FileNotFoundError(errno.ENOENT, "No such file", str(actual_target))
            fd = _alloc_fd(actual_target)
            state["open_events"].append(("rel", logical_target, actual_target, fd))
            return fd
        if not isinstance(path, int):
            p_norm = _lex_norm(path)
            if _is_within_exact_components(p_norm, sim_root_res):
                actual_target = (
                    open_target_override(p_norm, None, len(state["open_events"]))
                    if open_target_override is not None
                    else None
                ) or p_norm
                if not actual_target.exists():
                    raise FileNotFoundError(errno.ENOENT, "No such file", str(actual_target))
                fd = _alloc_fd(actual_target)
                state["open_events"].append(("abs", p_norm, actual_target, fd))
                return fd
        return orig_open(path, flags, mode) if dir_fd is None else orig_open(path, flags, mode, dir_fd=dir_fd)

    def _sim_scandir(path: Any = ".") -> Any:
        if isinstance(path, int):
            state["fd_scandir_calls"] += 1
            if path < 30_000:
                raise OSError(errno.EBADF, "Bad file descriptor")
            return _FakeScandirCtx(path)
        p_norm = _lex_norm(path)
        if _is_within_exact_components(p_norm, sim_root_res):
            state["unexpected_path_scans"].append(os.fsdecode(path))
            raise PermissionError(errno.EACCES, "path-based os.scandir forbidden under POSIX confinement")
        return orig_scandir(path)

    def _sim_lstat(path: Any, *, dir_fd: int | None = None) -> os.stat_result:
        if bypass_lstat:
            return orig_lstat(path) if dir_fd is None else orig_lstat(path, dir_fd=dir_fd)
        if dir_fd is not None and dir_fd >= 30_000:
            entry = fd_table.get(dir_fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "Bad file descriptor")
            target_norm = _lex_norm(entry[0] / os.fsdecode(path))
        else:
            target_norm = _lex_norm(path)
        if _is_within_exact_components(target_norm, sim_root_res):
            state["lstat_calls"] += 1
            key = str(target_norm)
            nth = lstat_counts.get(key, 0)
            lstat_counts[key] = nth + 1
            if lstat_override is not None:
                ov = lstat_override(target_norm, nth)
                if ov is not None:
                    return ov
            return orig_lstat(target_norm)
        return orig_lstat(path) if dir_fd is None else orig_lstat(path, dir_fd=dir_fd)

    def _sim_fstat(fd: int) -> os.stat_result:
        if fd >= 30_000:
            state["fstat_calls"] += 1
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "Bad file descriptor")
            base_st = orig_stat(entry[0])
            if fstat_override is not None:
                ov = fstat_override(entry[0], base_st)
                if ov is not None:
                    return ov
            return base_st
        return orig_fstat(fd)

    def _sim_close(fd: int) -> None:
        if fd >= 30_000:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "double close / closed fd")
            fd_table[fd] = (entry[0], False)
            return
        orig_close(fd)

    class _SimBytesIO(io.BytesIO):
        def __init__(self, initial: bytes, fd: int) -> None:
            super().__init__(initial)
            self._fd = fd

        def close(self) -> None:
            try:
                super().close()
            finally:
                entry = fd_table.get(self._fd)
                if entry is not None and entry[1]:
                    _sim_close(self._fd)

    def _sim_fdopen(fd: int, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if fd >= 30_000:
            entry = fd_table.get(fd)
            if entry is None or not entry[1]:
                raise OSError(errno.EBADF, "Bad file descriptor")
            state["fdopen_paths"].append(entry[0])
            return _SimBytesIO(entry[0].read_bytes(), fd)
        return orig_fdopen(fd, mode, *args, **kwargs)

    def _sim_realpath(path: Any, *, strict: bool = False) -> str:
        norm_p = _lex_norm(path)
        if _is_within_exact_components(norm_p, sim_root_res):
            return str(norm_p)
        nonlocal bypass_lstat
        prev = bypass_lstat
        bypass_lstat = True
        try:
            res = orig_realpath(path, strict=strict) if strict else orig_realpath(path)
            return os.fsdecode(res)
        finally:
            bypass_lstat = prev

    with monkeypatch.context() as mp:
        mp.setattr(sys, "platform", "linux")
        mp.setattr(os, "O_NONBLOCK", getattr(os, "O_NONBLOCK", 0o4000), raising=False)
        mp.setattr(os, "open", _sim_open)
        mp.setattr(os, "scandir", _sim_scandir)
        mp.setattr(os, "lstat", _sim_lstat)
        mp.setattr(os, "fstat", _sim_fstat)
        mp.setattr(os, "fdopen", _sim_fdopen)
        mp.setattr(os, "close", _sim_close)
        mp.setattr(os.path, "realpath", _sim_realpath)
        yield state


def test_r43_posix_fd_identity_positive_twin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["tests/test_a.py::t0"]
    w_pos = tmp_path / "w_r43_pos"
    ev_pos = tmp_path / "ev_r43_pos"
    _make_worker_attempt(w_pos, 0, 1, 10.0, ids, full_inventory=ids)
    assert os.lstat(w_pos).st_ino != 0
    if sys.platform != "win32":
        ev_real = tmp_path / "ev_r43_pos_real"
        rcpt_real, _ = gate.aggregate_partition_receipts(
            w_pos, python="3.14", partition_count=1, evidence_dir=ev_real
        )
        assert rcpt_real["accepted"] is True, rcpt_real.get("reasons")
        assert _read_verified_attempt_receipt(ev_real)["accepted"] is True
    with _posix_dev_ino_sim(monkeypatch, w_pos) as sim:
        # Exercise realpath() and lstat() inside the hook context to prove zero recursion.
        assert os.path.realpath(w_pos) == str(w_pos.resolve()) or Path(os.path.realpath(w_pos)) == w_pos.resolve()
        _ = os.lstat(w_pos)
        rcpt_s, _ = gate.aggregate_partition_receipts(
            w_pos, python="3.14", partition_count=1, evidence_dir=ev_pos
        )
    assert rcpt_s["accepted"] is True, rcpt_s.get("reasons")
    assert _read_verified_attempt_receipt(ev_pos)["accepted"] is True
    assert sim["unexpected_path_scans"] == []
    assert sim["fd_scandir_calls"] >= 1
    assert sim["fstat_calls"] >= 1
    assert sim["lstat_calls"] >= 1
    assert sim["leaked_fds"]() == []


@pytest.mark.parametrize("mismatch_dim", ["diff_ino_same_dev", "diff_dev_same_ino"])
def test_r43_posix_root_fd_rejects_swap_back_dev_ino_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch_dim: str
) -> None:
    ids = ["tests/test_a.py::t0"]
    w_legit = tmp_path / f"w_r43_legit_{mismatch_dim}"
    outside_decoy = tmp_path / f"outside_r43_decoy_{mismatch_dim}"
    ev_sub1 = tmp_path / f"ev_r43_sub1_{mismatch_dim}"
    _make_worker_attempt(w_legit, 0, 1, 10.0, ids, full_inventory=ids)
    _make_worker_attempt(outside_decoy, 0, 1, 10.0, ids, full_inventory=ids)
    w_legit_res = w_legit.resolve()
    decoy_res = outside_decoy.resolve()
    legit_st = os.lstat(w_legit_res)

    if sys.platform != "win32" and mismatch_dim == "diff_ino_same_dev":
        # Genuine OS kernel descriptor swap on POSIX without simulator.
        swap_tmp = tmp_path / "swap_r43_real_tmp"
        ev_real = tmp_path / "ev_r43_real_swap"
        orig_open_real = os.open
        orig_close_real = os.close
        swapped_real = False
        tracked_real_fds: set[int] = set()

        def _real_swap_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
            nonlocal swapped_real
            if (
                not swapped_real
                and dir_fd is None
                and not isinstance(path, int)
                and os.path.normpath(os.path.abspath(os.fsdecode(path))) == str(w_legit_res)
            ):
                swapped_real = True
                w_legit.rename(swap_tmp)
                outside_decoy.rename(w_legit)
                try:
                    fd = orig_open_real(path, flags, mode)
                    tracked_real_fds.add(fd)
                    return fd
                finally:
                    w_legit.rename(outside_decoy)
                    swap_tmp.rename(w_legit)
            return (
                orig_open_real(path, flags, mode)
                if dir_fd is None
                else orig_open_real(path, flags, mode, dir_fd=dir_fd)
            )

        def _real_track_close(fd: int) -> None:
            tracked_real_fds.discard(fd)
            orig_close_real(fd)

        with monkeypatch.context() as mp_real:
            mp_real.setattr(os, "open", _real_swap_open)
            mp_real.setattr(os, "close", _real_track_close)
            rcpt_real, _ = gate.aggregate_partition_receipts(
                w_legit, python="3.14", partition_count=1, evidence_dir=ev_real
            )
        assert swapped_real is True
        assert tracked_real_fds == set()
        assert rcpt_real["accepted"] is False
        assert _read_verified_attempt_receipt(ev_real)["accepted"] is False

    def _swap_root_open(logical: Path, dir_fd: int | None, _nth: int) -> Path | None:
        if dir_fd is None and logical == w_legit_res:
            return decoy_res
        return None

    def _fstat_dim(actual: Path, base_st: os.stat_result) -> os.stat_result | None:
        if actual == decoy_res and mismatch_dim == "diff_dev_same_ino":
            return _clone_stat_with_dev_ino(base_st, st_dev=legit_st.st_dev + 999, st_ino=legit_st.st_ino)
        return None

    with _posix_dev_ino_sim(
        monkeypatch, w_legit, open_target_override=_swap_root_open, fstat_override=_fstat_dim
    ) as sim1:
        rcpt1, _ = gate.aggregate_partition_receipts(
            w_legit, python="3.14", partition_count=1, evidence_dir=ev_sub1
        )
    decoy_reads = [p for p in sim1["fdopen_paths"] if p == decoy_res or decoy_res in p.parents]
    assert decoy_reads == [], f"decoy outside root was read despite fd/root mismatch: {decoy_reads}"
    assert sim1["leaked_fds"]() == [], f"root_fd leaked after mismatch refusal: {sim1['leaked_fds']()}"
    assert rcpt1["accepted"] is False
    disk1 = _read_verified_attempt_receipt(ev_sub1)
    assert disk1["accepted"] is False and disk1["reasons"]


@pytest.mark.parametrize("mismatch_dim", ["diff_ino_same_dev", "diff_dev_same_ino"])
def test_r43_posix_root_fd_rejects_post_bound_swap_dev_ino_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch_dim: str
) -> None:
    w_legit = tmp_path / f"w_r43_pb_{mismatch_dim}"
    outside_decoy = tmp_path / f"decoy_r43_pb_{mismatch_dim}"
    w_legit.mkdir()
    outside_decoy.mkdir()
    w_legit_res = w_legit.resolve()
    decoy_res = outside_decoy.resolve()
    legit_st = os.lstat(w_legit_res)
    decoy_base_st = os.stat(decoy_res)
    swapped_stat = (
        decoy_base_st
        if mismatch_dim == "diff_ino_same_dev"
        else _clone_stat_with_dev_ino(decoy_base_st, st_dev=legit_st.st_dev + 999, st_ino=legit_st.st_ino)
    )

    def _swap_root_open(logical: Path, dir_fd: int | None, _nth: int) -> Path | None:
        if dir_fd is None and logical == w_legit_res:
            return decoy_res
        return None

    def _fstat_swapped(actual: Path, _base_st: os.stat_result) -> os.stat_result | None:
        if actual == decoy_res:
            return swapped_stat
        return None

    def _lstat_post_swap(target_norm: Path, nth: int) -> os.stat_result | None:
        if target_norm == w_legit_res and nth >= 1:
            return swapped_stat
        return None

    with _posix_dev_ino_sim(
        monkeypatch,
        w_legit,
        open_target_override=_swap_root_open,
        fstat_override=_fstat_swapped,
        lstat_override=_lstat_post_swap,
    ) as sim2:
        with pytest.raises(OSError) as exc_info:
            gate._open_confined_root(w_legit, expected_resolved=w_legit_res)
    assert exc_info.value.errno == errno.ELOOP
    assert sim2["leaked_fds"]() == [], f"root_fd leaked after post-bound mismatch: {sim2['leaked_fds']()}"


@pytest.mark.parametrize("mismatch_dim", ["diff_ino_same_dev", "diff_dev_same_ino"])
def test_r43_posix_child_dir_fd_rejects_dev_ino_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch_dim: str
) -> None:
    root_dir = tmp_path / f"root_r43_child_{mismatch_dim}"
    child_legit = root_dir / "part-0"
    decoy_dir = tmp_path / f"decoy_r43_child_{mismatch_dim}"
    child_legit.mkdir(parents=True)
    decoy_dir.mkdir()
    child_legit_res = child_legit.resolve()
    decoy_res = decoy_dir.resolve()
    child_st = os.lstat(child_legit_res)

    def _swap_child_open(logical: Path, dir_fd: int | None, _nth: int) -> Path | None:
        if dir_fd is not None and logical == child_legit_res:
            return decoy_res
        return None

    def _fstat_dim(actual: Path, base_st: os.stat_result) -> os.stat_result | None:
        if actual == decoy_res and mismatch_dim == "diff_dev_same_ino":
            return _clone_stat_with_dev_ino(base_st, st_dev=child_st.st_dev + 999, st_ino=child_st.st_ino)
        return None

    with _posix_dev_ino_sim(
        monkeypatch, root_dir, open_target_override=_swap_child_open, fstat_override=_fstat_dim
    ) as sim:
        pinned_root = gate._open_confined_root(root_dir)
        try:
            with pytest.raises(OSError) as exc_info:
                pinned_root.open_child_dir("part-0")
            assert exc_info.value.errno == errno.ELOOP
        finally:
            pinned_root.close()
    assert sim["leaked_fds"]() == [], f"child_fd leaked after dev/ino mismatch: {sim['leaked_fds']()}"


@pytest.mark.parametrize("mismatch_dim", ["diff_ino_same_dev", "diff_dev_same_ino"])
def test_r43_posix_leaf_fd_rejects_dev_ino_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mismatch_dim: str
) -> None:
    root_dir = tmp_path / f"root_r43_leaf_{mismatch_dim}"
    root_dir.mkdir()
    leaf_legit = root_dir / "source.json"
    leaf_legit.write_bytes(b'{"legit": true}')
    decoy_leaf = tmp_path / f"decoy_r43_leaf_{mismatch_dim}.json"
    decoy_leaf.write_bytes(b'{"decoy": "SECRET"}')
    leaf_legit_res = leaf_legit.resolve()
    decoy_res = decoy_leaf.resolve()
    leaf_st = os.lstat(leaf_legit_res)

    def _swap_leaf_open(logical: Path, dir_fd: int | None, _nth: int) -> Path | None:
        if dir_fd is not None and logical == leaf_legit_res:
            return decoy_res
        return None

    def _fstat_dim(actual: Path, base_st: os.stat_result) -> os.stat_result | None:
        if actual == decoy_res and mismatch_dim == "diff_dev_same_ino":
            return _clone_stat_with_dev_ino(base_st, st_dev=leaf_st.st_dev + 999, st_ino=leaf_st.st_ino)
        return None

    with _posix_dev_ino_sim(
        monkeypatch, root_dir, open_target_override=_swap_leaf_open, fstat_override=_fstat_dim
    ) as sim:
        pinned_root = gate._open_confined_root(root_dir)
        try:
            with pytest.raises(OSError) as exc_info:
                pinned_root.read_rel_bytes(("source.json",))
            assert exc_info.value.errno == errno.ELOOP
        finally:
            pinned_root.close()
    assert decoy_res not in sim["fdopen_paths"]
    assert sim["leaked_fds"]() == [], f"leaf_fd leaked after dev/ino mismatch: {sim['leaked_fds']()}"


@pytest.mark.parametrize(
    "case",
    [
        "child_enotdir_symlink",
        "child_enotdir_regular_file",
        "child_enotdir_lstat_oserror",
        "root_enotdir_symlink",
        "root_enotdir_regular_file",
        "root_enotdir_lstat_oserror",
        "leaf_eacces_preserves_full_path",
    ],
)
def test_r59_posix_confined_enotdir_and_full_path_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """POSIX confined opens classify ENOTDIR symlinks as ELOOP and preserve full logical paths on OSError."""
    root_dir = tmp_path / f"root_r59_{case}"
    root_dir.mkdir()
    root_res = root_dir.resolve()
    child_dir = root_dir / "part-0"
    child_dir.mkdir()
    leaf_file = root_dir / "source.json"
    leaf_file.write_bytes(b"{}")

    orig_open = os.open
    orig_lstat = os.lstat
    orig_fstat = os.fstat
    orig_close = os.close
    orig_realpath = os.path.realpath

    root_fd = 9001
    open_fds: set[int] = set()
    root_st = os.stat_result((stat.S_IFDIR | 0o700, 1001, 77, 2, 0, 0, 0, 0, 0, 0))
    symlink_st = os.stat_result((stat.S_IFLNK | 0o777, 1002, 77, 1, 0, 0, 0, 0, 0, 0))
    reg_st = os.stat_result((stat.S_IFREG | 0o600, 1003, 77, 1, 0, 0, 2, 0, 0, 0))

    root_lstat_calls = [0]

    def _fake_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if dir_fd is None and Path(path) == root_dir:
            if case.startswith("root_enotdir_"):
                raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path))
            open_fds.add(root_fd)
            return root_fd
        if dir_fd == root_fd and str(path) == "part-0" and case.startswith("child_enotdir_"):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path))
        if dir_fd == root_fd and str(path) == "source.json" and case == "leaf_eacces_preserves_full_path":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), "source.json")
        return orig_open(path, flags, mode)

    def _fake_lstat(path: Any, *, dir_fd: int | None = None) -> os.stat_result:
        if dir_fd == root_fd and str(path) == "part-0":
            if case == "child_enotdir_symlink":
                return symlink_st
            if case == "child_enotdir_regular_file":
                return reg_st
            if case == "child_enotdir_lstat_oserror":
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        if dir_fd is None and Path(path) in (root_dir, root_res):
            root_lstat_calls[0] += 1
            if case.startswith("root_enotdir_") and root_lstat_calls[0] == 1:
                return root_st
            if case == "root_enotdir_symlink":
                return symlink_st
            if case == "root_enotdir_regular_file":
                return reg_st
            if case == "root_enotdir_lstat_oserror":
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
            return root_st
        return orig_lstat(path)

    def _fake_fstat(fd: int) -> os.stat_result:
        if fd == root_fd:
            return root_st
        return orig_fstat(fd)

    def _fake_close(fd: int) -> None:
        if fd in open_fds:
            open_fds.remove(fd)
            return
        orig_close(fd)

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "open", _fake_open)
    monkeypatch.setattr(os, "lstat", _fake_lstat)
    monkeypatch.setattr(os, "fstat", _fake_fstat)
    monkeypatch.setattr(os, "close", _fake_close)
    monkeypatch.setattr(os.path, "realpath", lambda p: str(root_res) if Path(p) == root_dir else orig_realpath(p))

    if case.startswith("root_enotdir_"):
        with pytest.raises(OSError) as exc_info:
            gate._open_confined_root(root_dir, expected_resolved=root_res)
        if case == "root_enotdir_symlink":
            assert exc_info.value.errno == errno.ELOOP
            assert "refusing link or reparse point during walk" in str(exc_info.value)
        else:
            assert isinstance(exc_info.value, NotADirectoryError)
            assert exc_info.value.errno == errno.ENOTDIR
        assert not open_fds
        return

    pinned_root = gate._open_confined_root(root_dir, expected_resolved=root_res)
    try:
        if case.startswith("child_enotdir_"):
            with pytest.raises(OSError) as exc_info:
                pinned_root.open_child_dir("part-0")
            if case == "child_enotdir_symlink":
                assert exc_info.value.errno == errno.ELOOP
                assert "refusing link or reparse point during walk" in str(exc_info.value)
            else:
                assert isinstance(exc_info.value, NotADirectoryError)
                assert exc_info.value.errno == errno.ENOTDIR
                assert exc_info.value.filename == str(child_dir)
        else:
            with pytest.raises(PermissionError) as exc_info:
                pinned_root.read_rel_bytes(("source.json",))
            assert exc_info.value.errno == errno.EACCES
            assert exc_info.value.filename == str(leaf_file)
    finally:
        pinned_root.close()
    assert not open_fds


