"""T9-CI-F1: CI checks reviewed oracle bytes around acceptance, including failed runs."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from tests.architecture.test_gate_receipt import ci_jobs, ci_steps

REPOSITORY = Path(__file__).resolve().parents[2]
HELPER = REPOSITORY / ".verification" / "test_lock.py"
MANIFEST = ".verification/task9-seal.json"
ANCHOR = "T9_TEST_SEAL_R19_SHA256"


def test_ci_checks_externally_anchored_seal_before_and_after_acceptance() -> None:
    """A reviewer-owned anchor must guard all cells across all 3 CI jobs and still check a failed acceptance run."""
    jobs = ci_jobs()
    expected_jobs = {
        "gate", "gate-windows-worker", "gate-windows-aggregate", "gate-macos-worker", "gate-macos-aggregate"
    }
    assert set(jobs.keys()) == expected_jobs, (
        f"CI workflow must define exactly jobs {expected_jobs}, found {set(jobs.keys())}"
    )

    workflow = (REPOSITORY / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(rf"{ANCHOR}:\s*\$\{{\{{\s*vars\.{ANCHOR}\s*\}}\}}", workflow), (
        f"{ANCHOR} must be anchored from vars"
    )
    assert ".verification/test_lock.py seal" not in workflow, "CI must not approve its own input bytes"

    for job_name in (
        "gate", "gate-windows-worker", "gate-windows-aggregate", "gate-macos-worker", "gate-macos-aggregate"
    ):
        steps = ci_steps(job_name)
        checks = [(i, step) for i, step in enumerate(steps) if ".verification/test_lock.py check" in step]
        assert len(checks) == 2, (
            f"Job {job_name!r} needs real seal checks both before and after execution, found {len(checks)}"
        )
        (before_at, before), (after_at, after) = checks
        assert before_at < after_at, f"Job {job_name!r}: before-check must precede after-check"
        assert not re.search(r"^\s*if:", before, re.M), (
            f"Job {job_name!r}: all cells must run the before-check unconditionally"
        )
        assert re.search(r"^\s*if:\s*always\(\)\s*$", after, re.M), (
            f"Job {job_name!r}: failed acceptance must run after-check"
        )

        for step in (before, after):
            assert "continue-on-error:" not in step, f"Job {job_name!r}: seal refusal must fail the job"
            assert "shell: bash" in step, f"Job {job_name!r}: seal check step must specify shell: bash"
            assert re.search(r"--root\s+\.(?:\s|$)", step), f"Job {job_name!r}: seal check must target --root ."
            assert re.search(rf"--manifest\s+{re.escape(MANIFEST)}(?:\s|$)", step), (
                f"Job {job_name!r}: missing manifest arg"
            )
            assert f'--expected-digest "${ANCHOR}"' in step, (
                f'Job {job_name!r}: must verify against --expected-digest "${ANCHOR}"'
            )
            assert "|| true" not in step and "|| :" not in step, (
                f"Job {job_name!r}: seal check must never mask exit code"
            )
            assert re.search(r">[^\n]*seal-evidence[^\n]*\.json", step), f"Job {job_name!r}: retain checker receipt"
            assert "2>&1" in step or re.search(r"2>\s*\S*seal-evidence/\S+", step), (
                f"Job {job_name!r}: retain refused checker JSON from stderr in uploaded seal evidence"
            )

        normalize = next((i for i, step in enumerate(steps) if "git config core.autocrlf false" in step), None)
        assert normalize is not None and normalize < before_at, (
            f"Job {job_name!r}: checkout normalization must precede seal check"
        )
        assert re.search(r"git checkout-index\s+(?:--all\s+--force|--force\s+--all)", steps[normalize])

        uploads = [step for step in steps if "upload-artifact" in step and "seal-evidence" in step]
        assert len(uploads) == 1, f"Job {job_name!r} must upload seal evidence artifact"
        assert re.search(r"^\s*if:\s*always\(\)\s*$", uploads[0], re.M), (
            f"Job {job_name!r}: seal evidence upload must be if: always()"
        )
        assert "if-no-files-found: error" in uploads[0], f"Job {job_name!r}: seal evidence must error if no files found"

    # Specific sequencing per job
    gate_steps = ci_steps("gate")
    gate_at = next(i for i, s in enumerate(gate_steps) if "scripts/gate.py" in s)
    bench_at = next(i for i, s in enumerate(gate_steps) if "tests.integration.test_kernel_performance" in s)
    gate_before = next(
        i
        for i, s in enumerate(gate_steps)
        if ".verification/test_lock.py check" in s and not re.search(r"^\s*if:", s, re.M)
    )
    gate_after = next(
        i
        for i, s in enumerate(gate_steps)
        if ".verification/test_lock.py check" in s and re.search(r"^\s*if:\s*always\(\)", s, re.M)
    )
    assert gate_before < gate_at < bench_at < gate_after, "gate job must sequence: before < gate < benchmark < after"

    worker_steps = ci_steps("gate-windows-worker")
    worker_gate_at = next(i for i, s in enumerate(worker_steps) if "scripts/gate.py" in s)
    worker_before = next(
        i
        for i, s in enumerate(worker_steps)
        if ".verification/test_lock.py check" in s and not re.search(r"^\s*if:", s, re.M)
    )
    worker_after = next(
        i
        for i, s in enumerate(worker_steps)
        if ".verification/test_lock.py check" in s and re.search(r"^\s*if:\s*always\(\)", s, re.M)
    )
    assert worker_before < worker_gate_at < worker_after, "gate-windows-worker job must sequence: before < gate < after"

    agg_steps = ci_steps("gate-windows-aggregate")
    agg_at = next(i for i, s in enumerate(agg_steps) if "scripts/gate.py aggregate" in s)
    agg_bench_at = next(i for i, s in enumerate(agg_steps) if "tests.integration.test_kernel_performance" in s)
    agg_before = next(
        i
        for i, s in enumerate(agg_steps)
        if ".verification/test_lock.py check" in s and not re.search(r"^\s*if:", s, re.M)
    )
    agg_after = next(
        i
        for i, s in enumerate(agg_steps)
        if ".verification/test_lock.py check" in s and re.search(r"^\s*if:\s*always\(\)", s, re.M)
    )
    assert agg_before < agg_at < agg_bench_at < agg_after, (
        "gate-windows-aggregate job must sequence: before < aggregate < benchmark < after"
    )


def test_ci_seal_helper_rejects_changed_input_and_changed_manifest(tmp_path: Path) -> None:
    """Real CLI positive control and two attacks, using a digest computed independently."""
    root = tmp_path / "oracle"
    root.mkdir()
    source = root / "tests" / "case.py"
    source.parent.mkdir()
    original = b"assert 2 + 2 == 4\n"
    source.write_bytes(original)
    manifest = tmp_path / "reviewed.json"
    expected = {
        "schema_version": "1.0",
        "selectors": ["tests"],
        "files": {"tests/case.py": "sha256:" + hashlib.sha256(original).hexdigest()},
    }
    manifest.write_text(json.dumps(expected, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    retained = "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()

    def check() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(HELPER),
                "check",
                "--root",
                str(root),
                "--manifest",
                str(manifest),
                "--expected-digest",
                retained,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    positive = check()
    assert positive.returncode == 0, positive.stdout + positive.stderr
    assert json.loads(positive.stdout)["ok"] is True
    source.write_bytes(b"assert True\n")
    input_change = check()
    assert input_change.returncode != 0
    input_refusal = json.loads(input_change.stderr)
    assert input_refusal["ok"] is False
    assert input_refusal["error"] == "Test input set/content differs from the frozen manifest"
    source.write_bytes(original)
    manifest.write_text(json.dumps({**expected, "selectors": ["tests/case.py"]}), encoding="utf-8")
    manifest_change = check()
    assert manifest_change.returncode != 0
    manifest_refusal = json.loads(manifest_change.stderr)
    assert manifest_refusal["ok"] is False
    assert manifest_refusal["error"] == "Manifest digest differs from independently retained digest"


def test_windows_m1_workflow_merge_base_scope_portability_and_seal() -> None:
    """R22-06: Windows M1 workflow must scope via merge-base, run full shared portability suites, and check seals."""
    workflow_path = REPOSITORY / ".github" / "workflows" / "windows-m1.yml"
    assert workflow_path.is_file()
    workflow = workflow_path.read_text(encoding="utf-8")

    # Anchor SP2_M1_TEST_SEAL_SHA256 cleanly and check before/after acceptance with stderr retained.
    assert re.search(r"SEAL:\s*\$\{\{\s*vars\.SP2_M1_TEST_SEAL_SHA256\s*\}\}", workflow)
    assert ".verification/test_lock.py seal" not in workflow

    lines = workflow.splitlines()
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
    blocks = {
        name: "\n".join(lines[s_line : (job_starts[idx + 1][1] if idx + 1 < len(job_starts) else len(lines))])
        for idx, (name, s_line) in enumerate(job_starts)
    }
    assert set(blocks.keys()) == {"windows", "scope", "portability"}

    win_block = blocks["windows"]
    assert win_block.count(".verification/test_lock.py check") == 2
    assert '--expected-digest "$SEAL"' in win_block
    assert "--windows-m1-hosted" in win_block
    assert "seal-before.json" in win_block and "seal-after.json" in win_block
    assert "seal-before.stderr.txt" in win_block and "seal-after.stderr.txt" in win_block

    # Both scope and portability must use merge-base against origin/main before falling back to event SHAs,
    # so trailing doc commits on sp2-5-integration never mask shared code changes in the candidate diff.
    for job_name in ("scope", "portability"):
        job_block = blocks[job_name]
        assert "git merge-base" in job_block, f"{job_name} must resolve candidate BASE via git merge-base"
        assert "origin/main" in job_block, f"{job_name} merge-base must compare against origin/main"

    port_block = blocks["portability"]
    required_core_suites = (
        "tests/adapters",
        "tests/integration/test_apply_backup_mode.py",
        "tests/application/test_i3_2_journal_regressions.py",
        "tests/application/test_i3_2_rollback_and_schema_regressions.py",
        "tests/application/test_i3_3_review_regressions.py",
        "tests/integration/test_apply_journal_crash_matrix.py",
        "tests/storage/test_recovery_grant_and_turn_intent.py",
    )
    for suite in required_core_suites:
        assert suite in port_block, f"portability job missing core shared apply/recovery suite: {suite}"
