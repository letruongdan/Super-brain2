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
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

import pytest

import scripts.gate as gate
from tests.architecture.test_gate_receipt import GREEN_STEPS, ClockRunner, clean_environment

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
        "tests/integration/test_sp2_5_production_wiring.py::"
        "test_p1_finding2_bootstrap_and_installed_hook_adapters_end_to_end",
        "tests/integration/test_i4_a1_a2_job_lifecycle.py::test_p2_5_end_to_end_job_lifecycle",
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


def test_partition_files_and_run_gate_explicit_shards_contracts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Step 3D RED oracle (Codex F2): explicit shards flow through partition_files/run_gate/main."""

    def _fixed_cpu(n: int) -> Callable[[], int]:
        return lambda: n

    serial_mix_ids = [
        "tests/storage/test_sp3_skill_restore.py::t1",
        "tests/integration/test_i4_r3_remediation.py::t1",
        "tests/integration/test_i4_f4_f8_remediation.py::t1",
        (
            "tests/integration/test_sp2_5_production_wiring.py::"
            "test_p1_finding2_bootstrap_and_installed_hook_adapters_end_to_end"
        ),
        "tests/integration/test_i4_a1_a2_job_lifecycle.py::test_p2_5_end_to_end_job_lifecycle",
    ]
    expected_files = sorted({nid.split("::", 1)[0] for nid in serial_mix_ids})

    # 1. shards=1 disables serial split; shards=8 runs deterministically and differs from shards=1.
    for cpus in (2, 4, 16):
        monkeypatch.setattr(os, "cpu_count", _fixed_cpu(cpus))
        b1 = [cast(Any, gate.partition_files)(serial_mix_ids, (i, 2), shards=1) for i in range(2)]
        b8 = [cast(Any, gate.partition_files)(serial_mix_ids, (i, 2), shards=8) for i in range(2)]
        assert sorted(f for bucket in b1 for f in bucket) == expected_files
        assert sorted(f for bucket in b8 for f in bucket) == expected_files
        assert b1 != b8, f"shards=1 should disable serial split and differ from shards=8: b1={b1} b8={b8}"
    monkeypatch.setattr(os, "cpu_count", _fixed_cpu(2))
    b8_cpu2 = [cast(Any, gate.partition_files)(serial_mix_ids, (i, 2), shards=8) for i in range(2)]
    monkeypatch.setattr(os, "cpu_count", _fixed_cpu(16))
    b8_cpu16 = [cast(Any, gate.partition_files)(serial_mix_ids, (i, 2), shards=8) for i in range(2)]
    assert b8_cpu2 == b8_cpu16

    # 2. Invalid shards < 1 raises ValueError in partition_files and exits 2 in CLI.
    for bad_shards in (0, -1, True, 1.5, 2.0, "4"):
        with pytest.raises(ValueError, match="shards"):
            cast(Any, gate.partition_files)(serial_mix_ids, (0, 2), shards=bad_shards)
    cli_bad_rc = gate.main(["--python", "3.14", "--shards", "0"])
    assert cli_bad_rc == 2
    assert "gate refused: --shards must be at least 1" in capsys.readouterr().err

    # 3. CLI main() forwards explicit --shards 8 while omitting --shards keeps shards=None for run_gate.
    recorded_cli_kwargs: list[dict[str, Any]] = []

    def _spy_run_gate(_repo: Path, _python: str, **kwargs: Any) -> tuple[dict[str, Any], str]:
        recorded_cli_kwargs.append(kwargs)
        raise gate.EvidenceDirError("stop after recording run_gate kwargs")

    monkeypatch.setattr(gate, "tree_is_clean", lambda _repo: True)
    monkeypatch.setattr(gate, "run_gate", _spy_run_gate)
    monkeypatch.setattr(os, "cpu_count", _fixed_cpu(2))
    assert gate.main(["--python", "3.14", "--partition", "0/2", "--shards", "8"]) == 2
    assert recorded_cli_kwargs[-1]["shards"] == 8
    assert gate.main(["--python", "3.14", "--partition", "0/2"]) == 2
    assert recorded_cli_kwargs[-1]["shards"] is None
    monkeypatch.undo()

    # 4. run_gate() forwards explicit shards=8; omitted/None uses _PARTITION_SHARDS (4) & default_pytest_shards().
    class _CollectMixRunner(ClockRunner):
        def __call__(self, cmd: Sequence[str], *, cwd: Path, timeout_s: float) -> tuple[int | None, str, float]:
            code, output, seconds = super().__call__(cmd, cwd=cwd, timeout_s=timeout_s)
            if self.calls[-1].key == "collect":
                output = "\n".join(serial_mix_ids) + f"\n\n{len(serial_mix_ids)} tests collected in 0.01s\n"
            return code, output, seconds

    real_partition_files = gate.partition_files
    real_shard_files = gate.shard_files

    def _run_drive(work_sub: str, cpu_n: int, **rg_kwargs: Any) -> tuple[list[dict[str, Any]], list[int]]:
        part_calls: list[dict[str, Any]] = []
        exec_shard_counts: list[int] = []

        def _spy_partition(ids: Sequence[str], part: tuple[int, int], **kw: Any) -> list[str]:
            part_calls.append({"ids": list(ids), "part": part, "kw": dict(kw)})
            return real_partition_files(ids, part, **kw)

        def _spy_shard(ids: Sequence[str], shards: int) -> list[list[str]]:
            exec_shard_counts.append(shards)
            return real_shard_files(ids, shards)

        sub_tmp = tmp_path / work_sub
        sub_tmp.mkdir(parents=True, exist_ok=True)
        runner = _CollectMixRunner(steps=GREEN_STEPS)
        with monkeypatch.context() as mp:
            mp.setattr(os, "cpu_count", _fixed_cpu(cpu_n))
            mp.setattr(gate, "run", runner)
            mp.setattr(gate, "time", runner.clock)
            mp.setattr(tempfile, "gettempdir", lambda: str(sub_tmp))
            mp.setattr(gate, "collect_environment", clean_environment)
            mp.setattr(gate, "partition_files", _spy_partition)
            mp.setattr(gate, "shard_files", _spy_shard)
            gate.run_gate(sub_tmp / "repo", "3.14", partition=(0, 2), **rg_kwargs)
        return part_calls, exec_shard_counts

    p_calls_8, exec_8 = _run_drive("rg_explicit_8", 2, shards=8)
    assert len(p_calls_8) == 1 and p_calls_8[0]["kw"].get("shards") == 8
    assert exec_8 == [8]

    p_calls_none, exec_none = _run_drive("rg_default_none", 2, shards=None)
    assert len(p_calls_none) == 1
    assert p_calls_none[0]["kw"].get("shards") in (None, 4)
    assert exec_none == [2]

    p_calls_omit, exec_omit = _run_drive("rg_omitted", 2)
    assert len(p_calls_omit) == 1
    assert p_calls_omit[0]["kw"].get("shards") in (None, 4)
    assert exec_omit == [2]

    # 5. Discriminating shards=1 serial-split bypass oracle (kills m4a unconditional split_serial mutant):
    #    sp2_5 has heavy weight 90,483 and serial weight 108,500; with shards=1 it has ser_cost=0 (placed AFTER
    #    i4_r3=139,102 & sp4_promo=97,015 into bucket 1), whereas unconditional split_serial gives 90,483+108,500=
    #    198,983 (sorting first into bucket 0 alone).
    m4a_ids = [
        "tests/integration/test_i4_r3_remediation.py::t1",
        "tests/integration/test_sp4_skill_promotion.py::t1",
        (
            "tests/integration/test_sp2_5_production_wiring.py::"
            "test_p1_finding2_bootstrap_and_installed_hook_adapters_end_to_end"
        ),
        "tests/integration/test_sp2_5_production_wiring.py::test_par",
    ]
    b1_m4a = [cast(Any, gate.partition_files)(m4a_ids, (i, 2), shards=1) for i in range(2)]
    assert b1_m4a == [
        ["tests/integration/test_i4_r3_remediation.py"],
        [
            "tests/integration/test_sp2_5_production_wiring.py",
            "tests/integration/test_sp4_skill_promotion.py",
        ],
    ], f"shards=1 did not bypass split_serial(collected_ids): got {b1_m4a}"


def test_swarm9_partition_files_counts_serial_tail_on_multi_shard_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """SW9-7: serial-only files are placed by their serial cost; ignoring serial accounting changes the buckets."""
    ids = [
        "tests/integration/test_sp2_5_production_wiring.py::"
        "test_p1_finding2_bootstrap_and_installed_hook_adapters_end_to_end",
        "tests/integration/test_i4_a1_a2_job_lifecycle.py::test_p2_5_end_to_end_job_lifecycle",
        "tests/integration/test_apply_backup_mode.py::t1",
        "tests/integration/test_doctor_fix.py::t1",
    ]
    assert len(gate.split_serial(ids)[1]) == 2, "the inventory must really contain serial nodes"
    buckets = [gate.partition_files(ids, (i, 2), shards=4) for i in range(2)]
    # Wheel files are placed first; the two serial-only files then share the bucket without a parallel peak.
    assert buckets == [
        ["tests/integration/test_apply_backup_mode.py", "tests/integration/test_doctor_fix.py"],
        ["tests/integration/test_i4_a1_a2_job_lifecycle.py", "tests/integration/test_sp2_5_production_wiring.py"],
    ], buckets
    # Oracle strength: the same inventory with serial accounting removed is placed differently.
    monkeypatch.setattr(gate, "split_serial", lambda nodes: (list(nodes), []))
    assert [gate.partition_files(ids, (i, 2), shards=4) for i in range(2)] != buckets
    monkeypatch.undo()
    monkeypatch.setattr(gate, "_estimated_serial_cost_ms", lambda _f, _n: 0)
    assert [gate.partition_files(ids, (i, 2), shards=4) for i in range(2)] != buckets
    monkeypatch.undo()

    # A file with both parallel and serial nodes carries its serial cost too (multi-shard path).
    sp2_5 = "tests/integration/test_sp2_5_production_wiring.py"
    mixed = [*ids, f"{sp2_5}::test_par"]
    mixed_buckets = [gate.partition_files(mixed, (i, 2), shards=4) for i in range(2)]
    assert mixed_buckets == buckets, mixed_buckets
    real_serial_cost = gate._estimated_serial_cost_ms
    monkeypatch.setattr(
        gate,
        "_estimated_serial_cost_ms",
        lambda f, n: 0 if f == sp2_5 else real_serial_cost(f, n),
    )
    assert [gate.partition_files(mixed, (i, 2), shards=4) for i in range(2)] != mixed_buckets


# Per-file wall time (ms, max of Python 3.11 and 3.14, rounded up to 100 ms) measured on 2026-12-20 at 819ae93d on
# local Windows: the 3B gate JUnit of all six partitions plus a deadline-free rerun of partition 2/6 with its four
# shards concurrent. Only files measured more than 2 s above their former weight are listed.
_REFERENCE_MEASURED_MS: dict[str, int] = {
    "tests/integration/test_sp4_review_host_profile.py": 215400,
    "tests/architecture/test_gate_receipt.py": 33300,
    "tests/architecture/test_sp4_remed_e_gate_f19.py": 29100,
    "tests/integration/test_t9_signal_stop_conversion.py": 21400,
    "tests/architecture/test_t9_ci_seal.py": 10800,
    "tests/storage/test_outbox_r10_ack_durability.py": 12000,
    "tests/architecture/test_t9_ci_checkout_bytes.py": 7500,
    "tests/architecture/test_remediation_c06_gate_xpass.py": 5300,
    "tests/adapters/test_durable.py": 6000,
    "tests/storage/test_remediation_c02_r6_restore_marker.py": 7400,
    "tests/support/test_bounded_worker.py": 7100,
    "tests/architecture/test_imports.py": 7100,
    "tests/storage/test_runtime.py": 18500,
    "tests/integration/test_kernel_native_receipt_contract.py": 49800,
    "tests/integration/test_t9_signal_stop_guard.py": 3900,
    "tests/storage/test_outbox_durability_and_limits.py": 6900,
}


def test_shard_weights_are_not_below_the_reference_measured_wall_time() -> None:
    """G1 oracle: a weight below a file's measured wall time overloads its shard past the 300 s job budget."""
    low = {
        path: (gate._HEAVY_FILE_COST_MS.get(path), measured)
        for path, measured in _REFERENCE_MEASURED_MS.items()
        if gate._HEAVY_FILE_COST_MS.get(path, 0) < measured
    }
    assert not low, f"shard weights below reference measurements (weight, measured): {low}"
