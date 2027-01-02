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
from tests.architecture.test_gate_receipt import (
    GREEN_STEPS,
    ClockRunner,
    clean_environment,
    scheduled_test_file_patterns,
    scheduled_test_files,
)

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
    # Pin the parallel weights this placement was derived from, so the oracle tests the algorithm, not calibration.
    def _pin_weights() -> None:
        for path, weight in (
            ("tests/integration/test_apply_backup_mode.py", 240_000),
            ("tests/integration/test_doctor_fix.py", 134_900),
            ("tests/integration/test_i4_a1_a2_job_lifecycle.py", 123_920),
            ("tests/integration/test_sp2_5_production_wiring.py", 90_483),
        ):
            monkeypatch.setitem(gate._HEAVY_FILE_COST_MS, path, weight)

    _pin_weights()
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
    _pin_weights()
    monkeypatch.setattr(gate, "_estimated_serial_cost_ms", lambda _f, _n: 0)
    assert [gate.partition_files(ids, (i, 2), shards=4) for i in range(2)] != buckets
    monkeypatch.undo()
    _pin_weights()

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



# Reference calibration (G1/G2, 2026-12-20). Provenance: the maximum over two local Windows runs, Python 3.11.9 and
# 3.14.3 each: commit b5338901 (3B, seven partitions) and commit 819ae93d, as follows. At 819ae93d: the
# JUnit of the 3B gate run of all six partitions (parallel shards and serial phase), plus a deadline-free rerun of
# partition 2/6 with its four shards concurrent and its serial node alone (the 3B run timed out there). Each entry is
# (parallel ms, parallel cases, serial ms, serial cases): the per-file JUnit time summed per phase, the maximum of the
# two Pythons rounded up to 100 ms, and the collected case counts after split_serial. A file at 0 ms ran under 50 ms.
# Exception: tests/integration/test_sp4_g2_deadline_readiness.py (added after 819ae93d) is measured standalone on
# both Pythons at its own commit (sum of call times, max 24 800 ms; 19 cases).
# Exception: tests/integration/test_sp4_review_host_profile.py and test_sp4_review_host_native_probe.py (split at
# 17e9713b for shard balance) are measured standalone on both Pythons at that commit (JUnit sum, max rounded up to
# 100 ms: 107 000 ms, 147 cases; 65 400 ms, 6 cases, the latter remeasured 2026-12-22 after its cases changed).
# Exception: tests/integration/test_apply_backup_mode.py and test_apply_backup_mode_part2.py (split 2026-12-21 for the
# hosted budget) are measured the same way (73 800 ms, 119 cases; 66 300 ms, 169 cases).
# Exception: tests/core/test_json_nesting_depth.py (added 2026-12-21) is measured the same way (300 ms, 24 cases).
# Exception: tests/integration/test_sp4_review_launch_owner_gate.py (added 2026-12-21) is measured the same way
# (17 000 ms, 33 cases).
# Exception: tests/integration/test_sp4_review_profile_off_owner.py (added 2026-12-22) is measured the same way
# (4 100 ms, 13 cases, remeasured 2026-12-22 after the review added cases).
# Exception: tests/application/test_skill_code_tokens.py (added 2026-12-22) is measured the same way
# (700 ms, 63 cases).
# Exception: tests/application/test_privacy_command_secrets.py (added 2026-12-23) is measured the same way
# (2 849 ms, 547 cases).
# Exception: tests/integration/test_cli_usage_matches_parser.py (added 2027-01-01) is measured the same way
# (2 900 ms, 5 cases, remeasured 2027-01-01 after a case was added).
# Provisional: tests/integration/test_brain_autostart.py (added 2027-01-02), 49 cases: 28 850 ms on Windows with 40
# cases, plus the share that the later ones take on Linux.
# Provisional: tests/integration/test_brain_backup.py and test_restore_with_ssh_key.py (added 2027-01-02): 2 400 and
# 1 650 ms on Linux, times 3.8.
# Provisional: tests/integration/test_capture_switched_off.py and test_hook_logs.py, tests/architecture/
# test_gate_job_drain.py and test_runbook_commands.py (added 2027-01-02): 7 600, 80, 300 and 260 ms on Linux, times 3.8.
# Exception: tests/integration/test_dashboard.py (added 2027-01-02): 12 835 ms on Windows, before cases that only draw.
# F207(7): test_i4_r7_remediation.py, 83 cases on Windows, 2027-01-01. JUnit sums were 1 924 ms
# on Python 3.11 and 2 291 ms on 3.14. Round the larger up to 2 300 ms.
# Provisional: tests/integration/test_failed_command_capture.py (added 2026-12-23) is the whole-process Windows
# median of an earlier, larger version, to be remeasured.
# Exception: tests/domain/test_lesson_lifecycle.py (added 2026-12-23) is measured the same way (2 039 ms with 148
# cases; 171 cases now, the added ones only check values).
# Provisional: tests/integration/test_incident_log.py (23 cases) and tests/architecture/
# test_failures_leave_a_record.py (32 cases), both added 2026-12-23, carry whole-process Linux times, doubled;
# to be remeasured on Windows.
# Provisional: tests/integration/test_lesson_store.py and test_lesson_approvals.py (added 2026-12-23) are
# estimates until they are measured on Windows. So are test_observed_fixes.py, test_lesson_evidence.py,
# test_lesson_delivery.py (added 2026-12-24),
# test_eval_selection.py, test_skill_catalog.py, both files named test_usage_report.py, test_session_signals.py,
# test_session_report.py, test_model_request_capture.py and test_cost_report.py (added 2026-12-25),
# test_claude_usage_capture.py and test_claude_cost_report.py (added 2026-12-26),
# test_lesson_serving.py, test_lesson_feedback.py, test_outdated_settings.py, test_recover.py and
# test_public_bundle.py and test_resume_open_work.py (added 2026-12-26), test_skill_sharing.py and
# test_opencode_and_antigravity_settings.py, test_agent_capture.py and test_agent_usage.py (added 2027-01-01),
# test_session_linking.py, test_connect_harness.py, test_capture_drain.py (added 2026-12-24) and the
# cases added to test_native_host_payload_capture.py the same day, and tests/mcp/test_call_hints.py.
# Gate weights are not derived from this table alone: scripts/gate.py states the 2026-12-21 hosted recalibration rule.
REFERENCE_TOLERANCE_MS = 2_000  # run-to-run noise allowed below a measurement; anything larger is under-estimation
REFERENCE_CALIBRATION: dict[str, tuple[int, int, int, int]] = {
    "tests/application/test_dashboard_snapshot.py": (100, 11, 0, 0),
    "tests/integration/test_dashboard.py": (13000, 29, 0, 0),
    "tests/domain/test_cost_accounting.py": (100, 4, 0, 0),
    "tests/integration/test_doctor_layer2_warning.py": (400, 1, 0, 0),
    "tests/integration/test_doctor_skills.py": (1500, 8, 0, 0),
    "tests/storage/test_doctor_partial_scans.py": (1000, 12, 0, 0),
    "tests/architecture/test_gate_job_drain.py": (1200, 4, 0, 0),
    "tests/architecture/test_runbook_commands.py": (1000, 2, 0, 0),
    "tests/integration/test_capture_switched_off.py": (29000, 11, 0, 0),
    "tests/integration/test_hook_logs.py": (300, 7, 0, 0),
    "tests/adapters/test_approval_verifiers.py": (1400, 8, 0, 0),
    "tests/adapters/test_claude_and_codex_capture_adapters.py": (900, 5, 0, 0),
    "tests/adapters/test_client_profile.py": (2400, 2, 0, 0),
    "tests/adapters/test_durable.py": (6000, 66, 0, 0),
    "tests/adapters/test_i3_2_hygiene_regressions.py": (100, 5, 0, 0),
    "tests/adapters/test_native_hook_config_schema.py": (400, 13, 0, 0),
    "tests/adapters/test_native_host_payload_capture.py": (3400, 17, 0, 0),
    "tests/adapters/test_paths.py": (200, 21, 0, 0),
    "tests/adapters/test_permissions.py": (100, 21, 0, 0),
    "tests/adapters/test_physical_fs_and_no_replace.py": (500, 8, 0, 0),
    "tests/adapters/test_shared_config_mergers.py": (100, 5, 0, 0),
    "tests/application/test_bootstrap_and_doctor.py": (8400, 4, 0, 0),
    "tests/application/test_change_proposal_and_journal.py": (2300, 5, 0, 0),
    "tests/application/test_continuity_worker_scheduling.py": (30900, 26, 0, 0),
    "tests/application/test_i3_2_journal_regressions.py": (3200, 3, 0, 0),
    "tests/application/test_i3_2_rollback_and_schema_regressions.py": (2400, 2, 0, 0),
    "tests/application/test_i3_3_r3_regressions.py": (800, 2, 0, 0),
    "tests/application/test_i3_3_review_regressions.py": (3900, 4, 0, 0),
    "tests/application/test_i3_4_accounting_regressions.py": (900, 1, 0, 0),
    "tests/application/test_i3_5_bootstrap_doctor_regressions.py": (7000, 3, 0, 0),
    "tests/application/test_kernel_daemon_worker.py": (2400, 3, 0, 0),
    "tests/application/test_kernel_deadlines.py": (3500, 29, 0, 0),
    "tests/application/test_kernel_job_worker.py": (3600, 8, 0, 0),
    "tests/application/test_kernel_lineage.py": (100, 15, 0, 0),
    "tests/application/test_kernel_privacy.py": (400, 260, 0, 0),
    "tests/application/test_kernel_send_attempts.py": (43300, 23, 0, 0),
    "tests/application/test_operator_service_and_verifiers_r2.py": (1300, 5, 0, 0),
    "tests/application/test_privacy_command_secrets.py": (3000, 547, 0, 0),
    "tests/application/test_remediation_i2_t3_privacy.py": (100, 49, 0, 0),
    "tests/application/test_remediation_i2_t4bc.py": (2200, 5, 0, 0),
    "tests/application/test_remediation_i2_t5_worker.py": (700, 2, 0, 0),
    "tests/application/test_skill_code_tokens.py": (900, 174, 0, 0),
    "tests/application/test_t8_closure_prequeue.py": (100, 13, 0, 0),
    "tests/application/test_t8_closure_privacy.py": (1500, 21, 0, 0),
    "tests/application/test_t8_closure_privacy_r2.py": (1200, 39, 0, 0),
    "tests/application/test_t8_closure_privacy_r2_gates.py": (300, 7, 0, 0),
    "tests/application/test_t8_closure_privacy_r3_casefold.py": (100, 8, 0, 0),
    "tests/application/test_t8_closure_privacy_r4_literals.py": (100, 26, 0, 0),
    "tests/application/test_t8_closure_privacy_r5_paths.py": (100, 45, 0, 0),
    "tests/application/test_t8_closure_privacy_r5_shapes.py": (200, 75, 0, 0),
    "tests/application/test_t8_privacy_performance_equivalence.py": (300, 36, 0, 0),
    "tests/application/test_t8_review_p01_n01_linear.py": (2300, 32, 0, 0),
    "tests/application/test_t8_review_p01_n01_r2_edges.py": (1200, 105, 0, 0),
    "tests/application/test_t8_review_p01_n03_edge_cost.py": (1800, 23, 0, 0),
    "tests/application/test_t8_review_p01_n03_r2_inner_literals.py": (1300, 46, 0, 0),
    "tests/application/test_t8_review_p01_n04_short_spellings.py": (2200, 52, 0, 0),
    "tests/application/test_t8_review_p01_r2_edge_globs.py": (8800, 73, 0, 0),
    "tests/application/test_t8_review_p01_r3_spellings.py": (4300, 72, 0, 0),
    "tests/application/test_t8_review_p01_r4_oracle_fixes.py": (1400, 13, 0, 0),
    "tests/application/test_t8_review_p01_wrapped_paths.py": (10500, 64, 0, 0),
    "tests/application/test_t8_review_p02_r2_rule_discovery.py": (100, 2, 0, 0),
    "tests/application/test_t8_review_p02_rule_gates.py": (100, 14, 0, 0),
    "tests/application/test_t8_review_r01_path_enforcement.py": (100, 39, 0, 0),
    "tests/application/test_t8_review_w01_canonical_reuse.py": (1000, 11, 0, 0),
    "tests/application/test_t8_review_w01_private_equivalence.py": (1000, 53, 0, 0),
    "tests/application/test_t8_review_w02_private_large_blocks.py": (1300, 14, 0, 0),
    "tests/application/test_t9_privacy_non_retention.py": (300, 25, 0, 0),
    "tests/architecture/test_failures_leave_a_record.py": (6000, 32, 0, 0),
    "tests/architecture/test_gate_receipt.py": (36000, 228, 0, 0),
    "tests/architecture/test_gate_serial_phase.py": (2200, 23, 0, 0),
    "tests/architecture/test_gate_time_budget.py": (200, 19, 0, 0),
    "tests/architecture/test_imports.py": (7100, 9, 0, 0),
    "tests/architecture/test_remediation_c06_gate_xpass.py": (5300, 2, 0, 0),
    "tests/architecture/test_remediation_c08_gate_environment.py": (200, 21, 0, 0),
    "tests/architecture/test_remediation_c08_r11_raw_path_admission.py": (1200, 11, 0, 0),
    "tests/architecture/test_remediation_c08_r13_unavailable_drive.py": (3100, 3, 0, 0),
    "tests/architecture/test_remediation_c08_r2_real_probe.py": (100, 7, 0, 0),
    "tests/architecture/test_remediation_c08_r4_preflight_failures.py": (200, 7, 0, 0),
    "tests/architecture/test_remediation_c08_r6_root_itself.py": (200, 8, 0, 0),
    "tests/architecture/test_remediation_c08_r8_root_links.py": (200, 3, 0, 0),
    "tests/architecture/test_remediation_c08_r9_missing_root_linked_parent.py": (200, 2, 0, 0),
    "tests/architecture/test_remediation_i2_os01.py": (2500, 4, 0, 0),
    "tests/architecture/test_sp3_skill_contract.py": (100, 1, 0, 0),
    "tests/architecture/test_sp4_remed_e_gate_f19.py": (37500, 8, 0, 0),
    "tests/architecture/test_t8_review_w02_canonical_payload_source.py": (4500, 3, 0, 0),
    "tests/architecture/test_t9_ci_checkout_bytes.py": (7500, 7, 0, 0),
    "tests/architecture/test_t9_ci_seal.py": (11000, 4, 0, 0),
    "tests/architecture/test_t9_gate_environment_isolation.py": (500, 14, 0, 0),
    "tests/architecture/test_t9_gate_job_drain.py": (500, 21, 0, 0),
    "tests/cli_api/test_i3_5_review_web_regressions.py": (2400, 5, 0, 0),
    "tests/cli_api/test_loopback_client.py": (1200, 9, 0, 0),
    "tests/cli_api/test_loopback_frames.py": (700, 16, 0, 0),
    "tests/cli_api/test_review_web.py": (2900, 3, 0, 0),
    "tests/cli_api/test_schema_digest_handshake.py": (3600, 18, 0, 0),
    "tests/cli_api/test_t8_closure_wire.py": (800, 16, 0, 0),
    "tests/cli_api/test_t9_tcp_latency.py": (1200, 3, 0, 0),
    "tests/composition/test_client_scope.py": (100, 3, 0, 0),
    "tests/contract/test_mcp_v2_schema.py": (12100, 9, 0, 0),
    "tests/core/test_approval_message.py": (100, 18, 0, 0),
    "tests/core/test_canonical.py": (100, 17, 0, 0),
    "tests/core/test_faults.py": (1100, 10, 0, 0),
    "tests/core/test_ids.py": (400, 5, 0, 0),
    "tests/core/test_json_nesting_depth.py": (300, 24, 0, 0),
    "tests/core/test_t8_closure_normalize.py": (100, 12, 0, 0),
    "tests/domain/test_capture_envelope_and_privacy.py": (11100, 21, 1200, 1),
    "tests/domain/test_eval_selection.py": (900, 51, 0, 0),
    "tests/domain/test_exposure_and_worker_rules.py": (600, 6, 0, 0),
    "tests/domain/test_handoff_limits_and_budget.py": (100, 5, 0, 0),
    "tests/domain/test_lesson_lifecycle.py": (2039, 179, 0, 0),
    "tests/domain/test_lesson_serving.py": (300, 24, 0, 0),
    "tests/domain/test_observed_fixes.py": (200, 37, 0, 0),
    "tests/domain/test_usage_report.py": (400, 49, 0, 0),
    "tests/domain/test_session_signals.py": (1600, 128, 0, 0),
    "tests/integration/test_agent_capture.py": (6000, 34, 0, 0),
    "tests/integration/test_agent_usage.py": (5000, 38, 0, 0),
    "tests/integration/test_apply_backup_mode.py": (73800, 119, 0, 0),  # standalone max; 119 cases
    "tests/integration/test_apply_backup_mode_part2.py": (66300, 169, 0, 0),  # standalone max; 169 cases
    "tests/integration/test_apply_journal_crash_matrix.py": (78100, 15, 0, 0),
    "tests/integration/test_apply_journal_e2e.py": (4600, 3, 0, 0),
    "tests/integration/test_capture_ack_and_crash_matrix.py": (50000, 14, 0, 0),
    "tests/integration/test_capture_mcp_coexistence.py": (3300, 4, 0, 0),
    "tests/integration/test_capture_mcp_coexistence_r2.py": (5800, 7, 0, 0),
    "tests/integration/test_cli_init_and_authority.py": (6800, 8, 0, 0),
    "tests/integration/test_deep_health_one_vocabulary.py": (4800, 7, 0, 0),
    "tests/integration/test_doctor_cli.py": (107500, 8, 0, 0),
    "tests/integration/test_doctor_fix.py": (134900, 16, 0, 0),
    "tests/integration/test_doctor_jobs.py": (21600, 7, 0, 0),
    "tests/integration/test_doctor_sp2_probes.py": (19600, 6, 4900, 1),
    "tests/integration/test_failed_command_capture.py": (4800, 1, 0, 0),
    "tests/integration/test_handoff_lifecycle_and_takeover.py": (19600, 17, 0, 0),
    "tests/integration/test_hook_deadline_gap.py": (0, 0, 5900, 5),
    "tests/integration/test_i2_close_01_canonical_compat.py": (5500, 14, 0, 0),
    "tests/integration/test_i2_close_01_transport_stdio.py": (6500, 4, 0, 0),
    "tests/integration/test_i2_close_01_wire_replay.py": (4100, 10, 0, 0),
    "tests/integration/test_i3_1_review_regressions.py": (7300, 6, 0, 0),
    "tests/integration/test_i3_2_operator_cli_regressions.py": (1400, 4, 0, 0),
    "tests/integration/test_i3_4_restore_regressions.py": (3400, 2, 0, 0),
    "tests/integration/test_i3_rereview_bootstrap_and_handoff.py": (20000, 8, 0, 0),
    "tests/integration/test_i3_rereview_init_and_accounting.py": (33600, 49, 0, 0),
    "tests/integration/test_i3_wheel_e2e.py": (49000, 1, 0, 0),
    "tests/integration/test_i4_a1_a2_job_lifecycle.py": (66600, 25, 34900, 14),
    "tests/integration/test_i4_f4_f8_remediation.py": (55100, 26, 0, 0),
    "tests/integration/test_i4_owner_thread_remediation.py": (16800, 30, 0, 0),
    "tests/integration/test_i4_r10_claim_reconciliation.py": (7900, 4, 0, 0),
    "tests/integration/test_i4_r3_remediation.py": (53900, 39, 0, 0),
    "tests/integration/test_i4_r4_remediation.py": (28500, 17, 0, 0),
    "tests/integration/test_i4_r5_legacy_job_replay.py": (36000, 24, 0, 0),
    "tests/integration/test_i4_r6_job_payload_holder.py": (20100, 16, 0, 0),
    "tests/integration/test_i4_r6_maintenance_snapshot.py": (8300, 2, 0, 0),
    "tests/integration/test_i4_r7_leased_payload_settlement.py": (20000, 20, 0, 0),
    "tests/integration/test_i4_r7_remediation.py": (2300, 83, 0, 0),
    "tests/integration/test_i4_r8_blob_verify_transient.py": (9600, 12, 0, 0),
    "tests/integration/test_i4_r8_doctor_integrity_settle.py": (13400, 9, 0, 0),
    "tests/integration/test_i4_r9_doctor_payload_fault_classification.py": (16800, 11, 0, 0),
    "tests/integration/test_i4_rereview_remediation.py": (29300, 23, 0, 0),
    "tests/integration/test_i4_review_remediation.py": (10800, 7, 0, 0),
    "tests/integration/test_i4_vanished_entry_walk.py": (1800, 27, 0, 0),
    "tests/integration/test_incident_log.py": (8400, 23, 0, 0),
    "tests/integration/test_kernel_cli.py": (35600, 3, 0, 0),
    "tests/integration/test_kernel_crash_recovery.py": (90900, 15, 11600, 1),
    "tests/integration/test_kernel_daemon.py": (36800, 36, 4900, 5),
    "tests/integration/test_kernel_native_receipt_contract.py": (49800, 37, 0, 0),
    "tests/integration/test_kernel_performance.py": (5300, 72, 0, 0),
    "tests/integration/test_kernel_privacy_persistence.py": (9300, 4, 0, 0),
    "tests/integration/test_kernel_receipts.py": (15500, 12, 0, 0),
    "tests/integration/test_kernel_serve_signal_lifecycle.py": (4200, 11, 0, 0),
    "tests/integration/test_kernel_shim.py": (21700, 13, 0, 0),
    "tests/integration/test_kernel_transport.py": (11300, 12, 1300, 1),
    "tests/integration/test_layer2_invalidation.py": (4900, 10, 0, 0),
    "tests/integration/test_layer2_runtime_intents_applied.py": (7300, 4, 0, 0),
    "tests/integration/test_lesson_approvals.py": (56000, 127, 0, 0),
    "tests/integration/test_lesson_delivery.py": (22500, 70, 0, 0),
    "tests/integration/test_connect_harness.py": (22500, 38, 0, 0),
    "tests/integration/test_codex_kept_approvals.py": (40000, 53, 0, 0),
    "tests/integration/test_rollback_undoes_an_update.py": (40000, 14, 0, 0),
    "tests/integration/test_rollback_edges.py": (35000, 13, 0, 0),
    "tests/integration/test_capture_drain.py": (8000, 18, 0, 0),
    "tests/integration/test_claude_cost_report.py": (35000, 68, 0, 0),
    "tests/integration/test_claude_usage_capture.py": (33000, 153, 0, 0),
    "tests/integration/test_cost_report.py": (15000, 32, 0, 0),
    "tests/integration/test_lesson_evidence.py": (11500, 23, 0, 0),
    "tests/integration/test_lesson_feedback.py": (9000, 33, 0, 0),
    "tests/integration/test_resume_open_work.py": (14000, 43, 0, 0),
    "tests/integration/test_opencode_and_antigravity_settings.py": (4500, 115, 0, 0),
    "tests/integration/test_outdated_settings.py": (14000, 29, 0, 0),
    "tests/integration/test_recover.py": (13000, 20, 0, 0),
    "tests/integration/test_public_bundle.py": (20000, 48, 0, 0),
    "tests/integration/test_cli_usage_matches_parser.py": (2900, 5, 0, 0),
    "tests/integration/test_brain_autostart.py": (36000, 49, 0, 0),
    "tests/integration/test_brain_backup.py": (9000, 25, 0, 0),
    "tests/integration/test_restore_with_ssh_key.py": (6500, 24, 0, 0),
    "tests/integration/test_lesson_store.py": (17300, 63, 0, 0),
    "tests/integration/test_model_request_capture.py": (4500, 64, 0, 0),
    "tests/integration/test_restore_and_migration_i3.py": (26500, 5, 0, 0),
    "tests/integration/test_review_apply_cli_and_operator.py": (3700, 1, 0, 0),
    "tests/integration/test_session_linking.py": (9200, 48, 0, 0),
    "tests/integration/test_skill_catalog.py": (24000, 81, 0, 0),
    "tests/integration/test_skill_sharing.py": (20000, 17, 0, 0),
    "tests/integration/test_sp2_5_production_wiring.py": (44700, 9, 68400, 4),
    "tests/integration/test_sp2_continuity_authority_read_errors.py": (9700, 11, 0, 0),
    "tests/integration/test_sp2_daemon_leased_attempt_retry.py": (11400, 6, 0, 0),
    "tests/integration/test_sp2_i2_wheel_compat.py": (41600, 2, 0, 0),
    "tests/integration/test_sp2_store_v7_migration.py": (9800, 4, 0, 0),
    "tests/integration/test_sp2_store_v7_shape_and_refs.py": (15300, 11, 0, 0),
    "tests/integration/test_sp3_skill_delivery.py": (5800, 7, 0, 0),
    "tests/integration/test_sp3_skill_submission.py": (40900, 6, 0, 0),
    "tests/integration/test_sp3_skill_usage.py": (7500, 6, 0, 0),
    "tests/integration/test_sp4_g2_deadline_readiness.py": (24800, 20, 0, 0),
    "tests/integration/test_sp4_m2_rehearsal.py": (50300, 30, 0, 0),
    "tests/integration/test_sp4_o9_config_store.py": (1300, 24, 0, 0),
    "tests/integration/test_sp4_remed_a_o9_daemon.py": (24400, 17, 0, 0),
    "tests/integration/test_sp4_remed_b_review_flow.py": (13800, 7, 0, 0),
    "tests/integration/test_sp4_remed_c_promotion.py": (11800, 19, 0, 0),
    "tests/integration/test_sp4_remed_d_m2.py": (227200, 17, 0, 0),
    "tests/integration/test_sp4_review_admission.py": (46300, 38, 0, 0),
    "tests/integration/test_sp4_review_commit_restore.py": (25400, 11, 0, 0),
    "tests/integration/test_sp4_review_host_native_probe.py": (65400, 6, 0, 0),  # standalone max; 6 cases
    "tests/integration/test_sp4_review_host_profile.py": (107000, 147, 0, 0),  # standalone max; 147 cases
    "tests/integration/test_sp4_review_input.py": (5800, 23, 0, 0),
    "tests/integration/test_sp4_review_launch_owner_gate.py": (17000, 33, 0, 0),
    "tests/integration/test_sp4_review_profile_off_owner.py": (4100, 13, 0, 0),
    "tests/integration/test_sp4_skill_promotion.py": (62500, 78, 0, 0),
    "tests/integration/test_sp4_skill_promotion_content_gate.py": (87500, 229, 0, 0),
    "tests/integration/test_sp4_skill_promotion_content_wrappers.py": (76500, 192, 0, 0),
    "tests/integration/test_sp4_skill_promotion_defaults.py": (64900, 58, 0, 0),
    "tests/integration/test_t8_closure_perf_probe.py": (100, 2, 0, 0),
    "tests/integration/test_t8_closure_perf_probe_r5.py": (100, 10, 0, 0),
    "tests/integration/test_t8_review_20261112_perf_attribution.py": (100, 3, 0, 0),
    "tests/integration/test_t8_review_20261112_perf_replay.py": (100, 3, 0, 0),
    "tests/integration/test_t9_benchmark_scratch.py": (4800, 2, 0, 0),
    "tests/integration/test_t9_client_sighting.py": (1200, 23, 0, 0),
    "tests/integration/test_t9_libproc_client_pid.py": (200, 19, 0, 0),
    "tests/integration/test_t9_linux_scan_budget.py": (100, 1, 0, 0),
    "tests/integration/test_t9_process_sighting.py": (100, 9, 0, 0),
    "tests/integration/test_t9_r21_shutdown_wait.py": (1100, 2, 0, 0),
    "tests/integration/test_t9_r22_stop_completion.py": (2400, 7, 0, 0),
    "tests/integration/test_t9_signal_stop_conversion.py": (25200, 15, 0, 0),
    "tests/integration/test_t9_signal_stop_guard.py": (4700, 3, 0, 0),
    "tests/integration/test_t9_socket_readiness.py": (4600, 10, 0, 0),
    "tests/integration/test_t9_startup_signal_latch.py": (1700, 6, 0, 0),
    "tests/integration/test_usage_report.py": (24000, 34, 0, 0),
    "tests/integration/test_session_report.py": (32000, 47, 0, 0),
    "tests/mcp/test_call_hints.py": (800, 53, 0, 0),
    "tests/mcp/test_stdio.py": (800, 6, 0, 0),
    "tests/storage/test_backup.py": (15200, 54, 0, 0),
    "tests/storage/test_capture_legacy_gap_replay.py": (9100, 7, 0, 0),
    "tests/storage/test_cas.py": (10000, 48, 0, 0),
    "tests/storage/test_cas_gc.py": (1200, 14, 0, 0),
    "tests/storage/test_crash_matrix.py": (21400, 23, 0, 0),
    "tests/storage/test_doctor_snapshot.py": (20000, 6, 0, 0),
    "tests/storage/test_dual_store_session_binding.py": (6500, 6, 0, 0),
    "tests/storage/test_errors.py": (1800, 25, 0, 0),
    "tests/storage/test_flush_routing.py": (700, 3, 0, 0),
    "tests/storage/test_handoff_restore_and_epochs.py": (10500, 5, 0, 0),
    "tests/storage/test_i3_3_authority_regressions.py": (500, 1, 0, 0),
    "tests/storage/test_i3_4_storage_regressions.py": (4000, 5, 0, 0),
    "tests/storage/test_kernel_idempotency.py": (8600, 17, 0, 0),
    "tests/storage/test_kernel_identity.py": (3900, 8, 0, 0),
    "tests/storage/test_kernel_jobs.py": (3900, 14, 0, 0),
    "tests/storage/test_kernel_migration.py": (16700, 10, 0, 0),
    "tests/storage/test_kernel_revocation.py": (30700, 10, 0, 0),
    "tests/storage/test_kernel_workspaces.py": (9200, 61, 0, 0),
    "tests/storage/test_kinds.py": (100, 92, 0, 0),
    "tests/storage/test_layout.py": (600, 31, 0, 0),
    "tests/storage/test_ledger.py": (13800, 62, 0, 0),
    "tests/storage/test_migrate.py": (7000, 19, 0, 0),
    "tests/storage/test_outbox_durability_and_limits.py": (9200, 30, 0, 0),
    "tests/storage/test_outbox_full_disk_mapping.py": (300, 4, 0, 0),
    "tests/storage/test_outbox_r10_ack_durability.py": (12000, 19, 0, 0),
    "tests/storage/test_outbox_r12_findings.py": (3500, 6, 0, 0),
    "tests/storage/test_outbox_r13_findings.py": (1000, 5, 0, 0),
    "tests/storage/test_outbox_r8_migration_and_limits.py": (1400, 3, 0, 0),
    "tests/storage/test_outbox_r9_ack_cursor_bounds.py": (2400, 2, 0, 0),
    "tests/storage/test_outbox_slot_ownership.py": (5800, 12, 0, 0),
    "tests/storage/test_policy_accounting.py": (4000, 4, 0, 0),
    "tests/storage/test_policy_store.py": (3400, 34, 0, 0),
    "tests/storage/test_reconcile.py": (7700, 10, 0, 0),
    "tests/storage/test_recovery_grant_and_turn_intent.py": (8200, 5, 0, 0),
    "tests/storage/test_remediation_c01_r4_reading_leftovers.py": (2600, 6, 0, 0),
    "tests/storage/test_remediation_c01_r5_policy_wal_reader.py": (1600, 2, 0, 0),
    "tests/storage/test_remediation_c01_wal_admission.py": (4100, 7, 0, 0),
    "tests/storage/test_remediation_c02_lost_main_db.py": (2900, 5, 0, 0),
    "tests/storage/test_remediation_c02_r4_intents_signal.py": (500, 2, 0, 0),
    "tests/storage/test_remediation_c02_r6_restore_marker.py": (7400, 8, 0, 0),
    "tests/storage/test_remediation_c02_r7_live_marker.py": (500, 1, 0, 0),
    "tests/storage/test_remediation_c02_r8_restore_carryover.py": (1400, 3, 0, 0),
    "tests/storage/test_remediation_c03_handler_downgrade.py": (600, 2, 0, 0),
    "tests/storage/test_remediation_c04_cas_shard_boundary.py": (1500, 8, 0, 0),
    "tests/storage/test_remediation_c04_r2_cas_siblings.py": (1200, 13, 0, 0),
    "tests/storage/test_remediation_c04_r5_backup_cas_link.py": (600, 2, 0, 0),
    "tests/storage/test_remediation_c04_r6_backup_container_perms.py": (1300, 13, 0, 0),
    "tests/storage/test_remediation_c04_r8_backup_files.py": (3800, 20, 0, 0),
    "tests/storage/test_remediation_c04_r9_imported_backup_ancestors.py": (2600, 8, 0, 0),
    "tests/storage/test_remediation_c05_r2_resync.py": (1800, 3, 0, 0),
    "tests/storage/test_remediation_c05_shard_parent_sync.py": (900, 4, 0, 0),
    "tests/storage/test_remediation_i2_os01.py": (8500, 9, 0, 0),
    "tests/storage/test_remediation_i2_t3_lineage.py": (11800, 31, 0, 0),
    "tests/storage/test_remediation_i2_t3_mirror_history.py": (5600, 1, 0, 0),
    "tests/storage/test_remediation_i2_t4a.py": (3000, 13, 0, 0),
    "tests/storage/test_remediation_i2_t5.py": (10800, 7, 0, 0),
    "tests/storage/test_remediation_i2_t5_residual.py": (1500, 3, 0, 0),
    "tests/storage/test_restore.py": (21200, 24, 0, 0),
    "tests/storage/test_restore_epoch_and_expiry.py": (6500, 14, 0, 0),
    "tests/storage/test_retention.py": (1700, 19, 0, 0),
    "tests/storage/test_runtime.py": (19200, 21, 0, 0),
    "tests/storage/test_schema.py": (2200, 45, 0, 0),
    "tests/storage/test_signer_and_layer2_authority.py": (2100, 13, 0, 0),
    "tests/storage/test_sp2_5_review_gap_ack_retry.py": (1300, 2, 0, 0),
    "tests/storage/test_sp2_5_review_gap_retry.py": (900, 1, 0, 0),
    "tests/storage/test_sp2_5_review_slot_owner.py": (200, 1, 0, 0),
    "tests/storage/test_sp3_skill_restore.py": (146500, 16, 0, 0),
    "tests/storage/test_swap.py": (2500, 39, 0, 0),
    "tests/storage/test_t9_checkout_spelling.py": (800, 11, 0, 0),
    "tests/storage/test_t9_endpoint_casefold.py": (200, 4, 0, 0),
    "tests/storage/test_t9_reserved_sibling_casefold.py": (1200, 8, 0, 0),
    "tests/storage/test_writer.py": (6300, 30, 0, 0),
    "tests/support/test_bounded_worker.py": (7200, 23, 0, 0),
    "tests/support/test_crash_harness.py": (4800, 9, 0, 0),
    "tests/support/test_fs.py": (100, 3, 0, 0),
    "tests/support/test_inc2_process_cleanup.py": (1700, 8, 0, 0),
    "tests/support/test_init_clone.py": (1300, 1, 0, 0),
}


def reference_parallel_inventory() -> list[str]:
    """Node IDs with the reference parallel case count per file, for scheduling contracts on a realistic inventory."""
    return [
        f"{path}::case_{i}" for path, (_, cases, _, _) in sorted(REFERENCE_CALIBRATION.items()) for i in range(cases)
    ]


def _estimates_below_reference() -> dict[str, tuple[str, int, int]]:
    low: dict[str, tuple[str, int, int]] = {}
    for path, (par_ms, par_cases, ser_ms, ser_cases) in REFERENCE_CALIBRATION.items():
        if par_cases and gate._estimated_file_cost_ms(path, par_cases) < par_ms - REFERENCE_TOLERANCE_MS:
            low[path] = ("parallel", gate._estimated_file_cost_ms(path, par_cases), par_ms)
        if ser_cases and gate._estimated_serial_cost_ms(path, ser_cases) < ser_ms - REFERENCE_TOLERANCE_MS:
            low[path] = ("serial", gate._estimated_serial_cost_ms(path, ser_cases), ser_ms)
    return low


def test_shard_cost_estimates_cover_the_reference_measurements(monkeypatch: pytest.MonkeyPatch) -> None:
    """G1 oracle: an estimate below a file's measured time overloads its shard past the 300 s slow-job mark.

    Checks the effective estimates (heavy table or default per-case cost, serial table or default), so a lowered,
    deleted or renamed weight is caught as well as a raised measurement; a test file without a reference entry must be
    measured before it is scheduled.
    """
    on_disk = {p.relative_to(_REPO_ROOT).as_posix() for p in scheduled_test_files(_REPO_ROOT / "tests")}
    assert on_disk == set(REFERENCE_CALIBRATION), (
        f"measure and add (or remove) reference entries: missing={sorted(on_disk - set(REFERENCE_CALIBRATION))} "
        f"stale={sorted(set(REFERENCE_CALIBRATION) - on_disk)}"
    )
    low = _estimates_below_reference()
    assert not low, f"cost estimates below reference measurements (phase, estimate, measured): {low}"
    # Oracle strength: a heavy weight taken from a failed-fast run, or a deleted entry, is rejected.
    for heavy in ("tests/integration/test_sp4_review_host_profile.py", "tests/integration/test_sp4_remed_d_m2.py"):
        with monkeypatch.context() as mp:
            mp.setitem(gate._HEAVY_FILE_COST_MS, heavy, 43_000)
            assert heavy in _estimates_below_reference(), heavy
        with monkeypatch.context() as mp:
            mp.delitem(gate._HEAVY_FILE_COST_MS, heavy)
            assert heavy in _estimates_below_reference(), heavy
    serial_heavy = "tests/integration/test_kernel_crash_recovery.py"
    with monkeypatch.context() as mp:
        mp.setitem(gate._SERIAL_FILE_COST_MS, serial_heavy, 5_100)
        assert _estimates_below_reference().get(serial_heavy, ("",))[0] == "serial"


# Budget-critical scheduling floor (2026-12-21 hosted recalibration, eleven Windows partitions): every file weighted
# at least 60 s, at the weight the documented rule in scripts/gate.py produced from two hosted windows-2022 CI runs
# (50712261905, 50741890732) and two local 3B runs (cf4541dd, 57f2fd9e). REFERENCE_CALIBRATION is the standalone
# floor; this table is the in-gate floor the eleven-partition budget prediction relies on.
HOSTED_SCHEDULING_FLOOR: dict[str, int] = {
    "tests/integration/test_sp4_remed_d_m2.py": 227200,
    "tests/integration/test_sp4_skill_promotion_content_gate.py": 216700,
    "tests/integration/test_apply_backup_mode.py": 215900,
    "tests/integration/test_apply_backup_mode_part2.py": 191300,
    "tests/integration/test_sp4_review_host_profile.py": 186800,
    "tests/integration/test_sp4_skill_promotion_content_wrappers.py": 183000,
    "tests/storage/test_sp3_skill_restore.py": 175200,
    "tests/integration/test_i4_f4_f8_remediation.py": 168000,
    "tests/integration/test_i4_r3_remediation.py": 157200,
    "tests/integration/test_sp4_review_admission.py": 144400,
    "tests/integration/test_sp4_skill_promotion_defaults.py": 139100,
    "tests/integration/test_doctor_fix.py": 135900,
    "tests/integration/test_sp4_review_host_native_probe.py": 135900,
    "tests/integration/test_i4_a1_a2_job_lifecycle.py": 133700,
    "tests/storage/test_kernel_migration.py": 113100,
    "tests/integration/test_sp4_skill_promotion.py": 111800,
    "tests/integration/test_doctor_cli.py": 107500,
    "tests/integration/test_apply_journal_crash_matrix.py": 104900,
    "tests/integration/test_i3_rereview_init_and_accounting.py": 98000,
    "tests/integration/test_i4_rereview_remediation.py": 98000,
    "tests/integration/test_kernel_crash_recovery.py": 91800,
    "tests/integration/test_i4_r4_remediation.py": 88600,
    "tests/integration/test_i4_r5_legacy_job_replay.py": 83300,
    "tests/integration/test_i4_r7_leased_payload_settlement.py": 79000,
    "tests/application/test_continuity_worker_scheduling.py": 73500,
    "tests/integration/test_sp3_skill_submission.py": 69200,
    "tests/integration/test_i4_r6_job_payload_holder.py": 63500,
    "tests/integration/test_kernel_daemon.py": 60200,
}


# Reviewed membership of the scheduling floor (2026-12-21, second hosted recalibration), kept apart from the floor
# values so that dropping a row cannot also drop its protection: the floor rows must be exactly these files, and every
# file the gate weighs at 60 s or more must be among them.
REVIEWED_CRITICAL_FILES: frozenset[str] = frozenset(
    {
        "tests/application/test_continuity_worker_scheduling.py",
        "tests/integration/test_apply_backup_mode.py",
        "tests/integration/test_apply_backup_mode_part2.py",
        "tests/integration/test_apply_journal_crash_matrix.py",
        "tests/integration/test_doctor_cli.py",
        "tests/integration/test_doctor_fix.py",
        "tests/integration/test_i3_rereview_init_and_accounting.py",
        "tests/integration/test_i4_a1_a2_job_lifecycle.py",
        "tests/integration/test_i4_f4_f8_remediation.py",
        "tests/integration/test_i4_r3_remediation.py",
        "tests/integration/test_i4_r4_remediation.py",
        "tests/integration/test_i4_r5_legacy_job_replay.py",
        "tests/integration/test_i4_r6_job_payload_holder.py",
        "tests/integration/test_i4_r7_leased_payload_settlement.py",
        "tests/integration/test_i4_rereview_remediation.py",
        "tests/integration/test_kernel_crash_recovery.py",
        "tests/integration/test_kernel_daemon.py",
        "tests/integration/test_sp3_skill_submission.py",
        "tests/integration/test_sp4_remed_d_m2.py",
        "tests/integration/test_sp4_review_admission.py",
        "tests/integration/test_sp4_review_host_native_probe.py",
        "tests/integration/test_sp4_review_host_profile.py",
        "tests/integration/test_sp4_skill_promotion.py",
        "tests/integration/test_sp4_skill_promotion_content_gate.py",
        "tests/integration/test_sp4_skill_promotion_content_wrappers.py",
        "tests/integration/test_sp4_skill_promotion_defaults.py",
        "tests/storage/test_kernel_migration.py",
        "tests/storage/test_sp3_skill_restore.py",
    }
)
CRITICAL_WEIGHT_MS = 60_000


def test_budget_critical_weights_cover_the_in_gate_scheduling_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hosted budget oracle: a budget-critical weight may not drop below the in-gate time the partitions rely on."""

    def _low() -> dict[str, tuple[int, int]]:
        return {
            path: (gate._estimated_file_cost_ms(path, REFERENCE_CALIBRATION[path][1]), floor)
            for path, floor in HOSTED_SCHEDULING_FLOOR.items()
            if gate._estimated_file_cost_ms(path, REFERENCE_CALIBRATION[path][1]) < floor  # deterministic: no tolerance
        }

    assert set(HOSTED_SCHEDULING_FLOOR) <= set(REFERENCE_CALIBRATION)
    floor_rows = set(HOSTED_SCHEDULING_FLOOR)
    assert floor_rows == REVIEWED_CRITICAL_FILES, floor_rows ^ REVIEWED_CRITICAL_FILES
    heavy = {path for path, ms in gate._HEAVY_FILE_COST_MS.items() if ms >= CRITICAL_WEIGHT_MS}
    assert heavy <= REVIEWED_CRITICAL_FILES, f"needs a reviewed floor row: {heavy - REVIEWED_CRITICAL_FILES}"
    assert not _low(), f"weights below the in-gate scheduling floor (estimate, floor): {_low()}"
    # Oracle strength: the standalone reference alone, or a deleted entry, falls below the in-gate floor.
    split = "tests/integration/test_apply_backup_mode.py"
    with monkeypatch.context() as mp:
        mp.setitem(gate._HEAVY_FILE_COST_MS, split, REFERENCE_CALIBRATION[split][0])
        assert split in _low()
        assert not _estimates_below_reference(), "G1 alone accepts the standalone reference"
    with monkeypatch.context() as mp:
        mp.delitem(gate._HEAVY_FILE_COST_MS, split)
        assert split in _low()
    # Boundaries: one millisecond under any floor fails; so does a uniform 2 s cut that G1's tolerance would absorb.
    for path, floor in HOSTED_SCHEDULING_FLOOR.items():
        with monkeypatch.context() as mp:
            mp.setitem(gate._HEAVY_FILE_COST_MS, path, floor - 1)
            assert set(_low()) == {path}
    with monkeypatch.context() as mp:
        for path, floor in HOSTED_SCHEDULING_FLOOR.items():
            mp.setitem(gate._HEAVY_FILE_COST_MS, path, floor - REFERENCE_TOLERANCE_MS)
        assert set(_low()) == set(HOSTED_SCHEDULING_FLOOR)


def test_calibration_discovery_follows_the_pinned_pytest_file_patterns(tmp_path: Path) -> None:
    """G1 oracle: the calibration file set is pytest's own discovery, so no collectable module escapes calibration."""
    assert scheduled_test_file_patterns() == ["test_*.py"]
    tree = tmp_path / "tests" / "integration"
    tree.mkdir(parents=True)
    for name in ("test_prefix.py", "suffix_test.py", "helper.py"):
        (tree / name).write_text("def test_x() -> None:\n    pass\n", encoding="utf-8")
    found = {p.name for p in scheduled_test_files(tmp_path / "tests", ["test_*.py", "*_test.py"])}
    assert found == {"test_prefix.py", "suffix_test.py"}, found
    assert {p.name for p in scheduled_test_files(tmp_path / "tests")} == {"test_prefix.py"}
    # Unpinned discovery (pytest's default would also collect *_test.py) is refused rather than assumed.
    unpinned = tmp_path / "pyproject.toml"
    unpinned.write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")
    with pytest.raises(AssertionError, match="python_files must be pinned"):
        scheduled_test_file_patterns(unpinned)


def _make_directory_link(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))  # needs no symlink privilege
    else:
        link.symlink_to(target, target_is_directory=True)


def test_calibration_discovery_refuses_a_linked_directory_before_scanning_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G1 oracle: pytest collects through a directory link that rglob skips, so a link is refused unscanned."""
    suite = tmp_path / "elsewhere"
    (suite / "deeper").mkdir(parents=True)
    (suite / "deeper" / "test_expensive.py").write_text("def test_x() -> None:\n    pass\n", encoding="utf-8")
    tests_root = tmp_path / "tests"
    (tests_root / "nested").mkdir(parents=True)
    (tests_root / "test_plain.py").write_text("def test_y() -> None:\n    pass\n", encoding="utf-8")
    assert [p.name for p in scheduled_test_files(tests_root, ["test_*.py"])] == ["test_plain.py"]
    _make_directory_link(tests_root / "nested" / "linked_suite", suite)
    linked_root = tmp_path / "linked_tests"
    _make_directory_link(linked_root, tests_root)
    scanned: list[str] = []
    real_scandir = os.scandir

    def recording_scandir(path: Any = ".") -> Any:
        scanned.append(os.path.normcase(os.fspath(path)))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", recording_scandir)
    # Exact scan lists: the ordinary directories prove the recorder observes the walk (no vacuous pass), and no
    # link target appears; paths are compared whole, so the temporary directory's own name cannot match by accident.
    expected_by_root = {
        tests_root: [os.path.normcase(str(tests_root)), os.path.normcase(str(tests_root / "nested"))],
        linked_root: [],
    }
    for root, expected in expected_by_root.items():
        scanned.clear()
        with pytest.raises(AssertionError, match="linked director(y|ies) in the scheduled test tree"):
            scheduled_test_files(root, ["test_*.py"])
        assert scanned == expected, (root, scanned)
