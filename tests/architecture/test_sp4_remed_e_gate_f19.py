"""F19 oracle: Windows Python 3.11 recursion-limit leak from ``test_durable.py`` into deep-JSON gate tests.

Requirement sources:
- docs/superpowers/plans/2026-12-10-sp4-whole-review-remediation.md (Stream E, F19)
- docs/superpowers/specs/2026-10-30-super-brain2-system-design.md (§17.2 default gate dual-Python parity)
- docs/notes/2026-12-10-sp4-remediation-ledger.md (F19)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.gate as gate

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DURABLE_TEST = "tests/adapters/test_durable.py"
_DURABLE_SELECTOR = "test_durable_typechecks_across_platforms_and_preserves_windows_move_semantics"
_GATE_RECEIPT_TEST = "tests/architecture/test_gate_receipt.py"
_GATE_RECEIPT_SELECTOR = (
    "test_r36_gate_receipt_guards_never_escape_before_terminal_receipt "
    "and aggregate_worker_receipt_recursion_error"
)


def _run_subprocess_pytest(snippet: str, *, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPYCACHEPREFIX"] = str(tmp_path / "pycache")
    return subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=_REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_deep_json_gate_receipt_isolated_positive_control(tmp_path: Path) -> None:
    """Positive twin: deep-JSON gate receipt guard passes cleanly in an unpolluted process."""
    marker = tmp_path / "isolated_marker.json"
    snippet = (
        "import json, sys, pytest\n"
        "before = sys.getrecursionlimit()\n"
        f"rc = pytest.main([{_GATE_RECEIPT_TEST!r}, '-k', {_GATE_RECEIPT_SELECTOR!r}, "
        "'-q', '-p', 'no:cacheprovider'])\n"
        "after = sys.getrecursionlimit()\n"
        f"open({str(marker)!r}, 'w', encoding='utf-8').write("
        "json.dumps({'before': before, 'after': after, 'rc': rc}))\n"
    )
    proc = _run_subprocess_pytest(snippet, tmp_path=tmp_path)
    assert proc.returncode == 0, (
        f"isolated deep-JSON subprocess crashed/failed rc={proc.returncode}\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["rc"] == 0, f"isolated deep-JSON pytest returned rc={data['rc']}\n{proc.stdout}"
    assert data["after"] == data["before"], (
        f"recursion limit changed unexpectedly: {data['before']} -> {data['after']}"
    )


def test_durable_typecheck_does_not_leak_recursion_limit_into_deep_json(tmp_path: Path) -> None:
    """F19 oracle: ``test_durable.py`` mypy check must preserve recursion limit and not crash Py 3.11."""
    marker = tmp_path / "seq_marker.json"
    snippet = (
        "import json, sys, pytest\n"
        "before = sys.getrecursionlimit()\n"
        f"rc1 = pytest.main([{_DURABLE_TEST!r}, '-k', {_DURABLE_SELECTOR!r}, '-q', '-p', 'no:cacheprovider'])\n"
        "after = sys.getrecursionlimit()\n"
        f"open({str(marker)!r}, 'w', encoding='utf-8').write("
        "json.dumps({'before': before, 'after': after, 'rc1': rc1, 'rc2': None}))\n"
        f"rc2 = pytest.main([{_GATE_RECEIPT_TEST!r}, '-k', {_GATE_RECEIPT_SELECTOR!r}, "
        "'-q', '-p', 'no:cacheprovider'])\n"
        f"open({str(marker)!r}, 'w', encoding='utf-8').write("
        "json.dumps({'before': before, 'after': after, 'rc1': rc1, 'rc2': rc2}))\n"
    )
    proc = _run_subprocess_pytest(snippet, tmp_path=tmp_path)
    marker_data = json.loads(marker.read_text(encoding="utf-8")) if marker.exists() else {}
    assert proc.returncode == 0, (
        f"sequential subprocess crashed/failed rc={proc.returncode} (0x{proc.returncode & 0xFFFFFFFF:08X}) "
        f"marker={marker_data}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    assert marker_data["rc1"] == 0, f"durable test failed rc1={marker_data['rc1']}\n{proc.stdout}"
    assert marker_data["after"] == marker_data["before"], (
        f"test_durable leaked sys.getrecursionlimit(): {marker_data['before']} -> {marker_data['after']}"
    )
    assert marker_data["rc2"] == 0, f"gate_receipt deep-JSON test failed rc2={marker_data['rc2']}\n{proc.stdout}"


def test_partition_files_is_independent_of_worker_cpu_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """Step 3A RED oracle (Codex Finding #2): partition_files must not depend on os.cpu_count()."""
    from collections.abc import Callable

    def _fixed_cpu(n: int) -> Callable[[], int]:
        return lambda: n

    four_file_ids = [
        "tests/integration/test_i4_r3_remediation.py::t1",
        "tests/storage/test_sp3_skill_restore.py::t1",
        "tests/integration/test_sp4_skill_promotion_content_gate.py::t1",
        "tests/integration/test_sp3_skill_submission.py::t1",
    ]
    all_expected_files = sorted(node.split("::", 1)[0] for node in four_file_ids)
    for count in (2, 4, 6):
        assignments_by_cpu: dict[int, list[list[str]]] = {}
        for cpus in (2, 4, 16):
            monkeypatch.setattr(os, "cpu_count", _fixed_cpu(cpus))
            buckets = [gate.partition_files(four_file_ids, (i, count)) for i in range(count)]
            flattened = [item for bucket in buckets for item in bucket]
            assert len(flattened) == len(all_expected_files)
            assert sorted(flattened) == all_expected_files
            assignments_by_cpu[cpus] = buckets
        assert assignments_by_cpu[2] == assignments_by_cpu[4] == assignments_by_cpu[16], (
            f"partition_files(count={count}) varied with os.cpu_count(): {assignments_by_cpu}"
        )

    # Also verify larger mixed parallel+serial inventory stays invariant across os.cpu_count().
    mixed_ids = [
        *four_file_ids,
        "tests/integration/test_sp2_5_production_wiring.py::test_serial_case",
        "tests/integration/test_i4_a1_a2_job_lifecycle.py::test_serial_case",
        "tests/integration/test_apply_backup_mode.py::t1",
        "tests/integration/test_sp4_remed_d_m2.py::t1",
        "tests/integration/test_sp4_review_host_profile.py::t1",
    ]
    mixed_expected = sorted({node.split("::", 1)[0] for node in mixed_ids})
    for count in (2, 6):
        mixed_by_cpu: dict[int, list[list[str]]] = {}
        for cpus in (2, 4, 16):
            monkeypatch.setattr(os, "cpu_count", _fixed_cpu(cpus))
            buckets = [gate.partition_files(mixed_ids, (i, count)) for i in range(count)]
            flattened = [item for bucket in buckets for item in bucket]
            assert sorted(flattened) == mixed_expected
            mixed_by_cpu[cpus] = buckets
        assert mixed_by_cpu[2] == mixed_by_cpu[4] == mixed_by_cpu[16], (
            f"mixed partition_files(count={count}) varied with os.cpu_count(): {mixed_by_cpu}"
        )
