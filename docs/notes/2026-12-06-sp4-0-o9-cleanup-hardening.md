# SP4-0 · Stream A: O9 Windows Process-Tree Cleanup Hardening

**Date:** 2026-12-06 · **Branch:** `swarm-o9-hardener-294aca59` · **Baseline:** `33f017fa52f22673f348721e69ae182412123326` · **Code commit (`build_digest` source):** `1ca376b6b878df3ba20a03885377f5deef33059a`

## 1. Summary & Root Cause Fixed

Baseline `33f017f` (and Round 1) had four O9 process-tree containment and observation gaps on Windows (`win32`):

1. **Deadline pass on `timed_out=True` alone:** `scripts/probe_o9_hosts.py` recorded `O9ProbeKind.DEADLINE_CLEANUP` as `passed=True` solely from `timed_out is True and exit_code is None`, without verifying OS process-tree exit.
2. **Pre-assignment & jobless containment gaps (`F1`):** Creating `Popen` unsuspended left a window before `AssignProcessToJobObject` where descendants could escape the job, and falling back to a PPID snapshot walk when `_assign_win32_kill_job` returned `None` missed detached grandchildren whose intermediate parent had exited (`_win32_creation_ticks_for_pid` returned `None`). Moreover, `_close_win32_job` did not report whether job drain completed (`_win32_job_pids(job) == []`), and `GuardedReviewRunner` did not enforce containment or cleanup completion on normal exits.
3. **Pipe-drain deadlock after `TimeoutExpired`:** Calling `BufferedReader.close()` on `stdout`/`stderr` after `proc.communicate(timeout=1.0)` raised `TimeoutExpired` blocked until a surviving descendant closed the pipe write end (~30s).
4. **Weak arithmetic shell canary:** `400000 + 528374` (`EXEC_928374`) could be solved mentally by an LLM without invoking any tool; replaced with a per-run SHA-256 execution canary plus `codex_core::tools::router` / `exec_command` invocation detection on Codex CLI.

### Changes Implemented (Owned Files Only)

- [src/superbrain/adapters/harness/_process_identity.py](../src/superbrain/adapters/harness/_process_identity.py) (`481` lines, `sha256:6b22a3df5b3e574078abbbf45a74dcd9de95aaaeaa9db1a5dd6eaf1dcbcec31f`): `ProcessIdentity(pid, started_at)`, `ProcessTreeExitObservation`, `process_started_at_for_pid`, `capture_process_identity`, `probe_process_alive`, `is_process_identity_alive`, `observe_process_tree_exit`, `collect_descendant_identities`, and `terminate_verified_identities` using OS creation timestamps (`GetProcessTimes` on `win32`, `/proc/<pid>/stat` + `btime` on Linux, `libproc` on macOS).
- [src/superbrain/adapters/harness/_process_tree.py](../src/superbrain/adapters/harness/_process_tree.py) (`556` lines, `sha256:c423e0db6d25ef96d9bd221d5446384451dc1ae2d8b24ca827d0363bf4a1bb09`): launches `Popen` on `win32` with `_WIN32_CREATE_SUSPENDED` (`0x00000004`), captures `root_identity`, assigns `win_job` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) **before** `_resume_win32_process` (0 target instructions execute uncontained), fails closed (`containment_established=False`, `detail_code="job_containment_unavailable"`) if job assignment/resume fails or on non-Win32 platforms lacking kernel containment, drains `win_job` until `_win32_job_pids(job) == []` on timeout, `OSError`, AND normal exit (`job_drain_incomplete` if drain fails/times out), and avoids blocking `BufferedReader.close()` after drain `TimeoutExpired`.
- [src/superbrain/adapters/harness/review_profile.py](../src/superbrain/adapters/harness/review_profile.py) (`332` lines, `sha256:39e6d63d678d9055bca14ffcd16aef73b57554a9d597eb378e32b0171d4c8a87`): wires `GuardedReviewRunner` (default path) to `spawn_bounded_process_observed`, refusing (`spawned=False`, `fallback_reason="job_containment_unavailable"`) if pre-resume containment fails and failing closed (`output_path=None`, `exit_code=None`) if `containment_established` or `cleanup_observation.passed` is `False`; `spawn_bounded_process` returns `(None, res.timed_out, "", "")` whenever containment or cleanup fails.
- [scripts/probe_o9_hosts.py](../scripts/probe_o9_hosts.py) (`877` lines, `sha256:9ab66941f48ea648d9f1c5aba5d126e987bc596a3a12f95dfa32fc112ea5b1d6`): `_probe_fixture` spawns parent + `hang_child` and writes both `(pid, started_at)` records before hanging; `_evaluate_deadline_cleanup` requires `containment_established is True`, `cleanup_observation.passed is True`, `timed_out is True`, `exit_code is None`, and `observe_process_tree_exit(combined).passed is True`, encoding `detail_code = f"ok_win32_job_contained_n{len(obs.observed_identities)}"`.
- [tests/integration/test_sp4_review_host_profile.py](../tests/integration/test_sp4_review_host_profile.py) (`1040` lines, `sha256:a9b02f3c1eb9b017389954843ce4f28c557f50da0190be212760fd4f927b2b91`): tests parent+child cleanup, pre-resume jobless refusal, negative controls (surviving child, empty identities, PID reuse, unverifiable identity, uncontained result, missing timeout), unmocked `_probe_fixture`, detached grandchild (middle exits) on both timeout and `rc=0` normal exit, `OSError` after spawn, and `job_drain_incomplete`.

### Scope Statement

- **Executed & observed:** Windows 11 (`win32`, build `10.0.26300`), Python `3.14.3` (`.venv`) and Python `3.11.9` (`venv311`), synthetic fixtures for unit/integration tests and O9 probes (`fixture`, `claude-openrouter` with `claude` `2.1.337`, `codex` with `codex-cli` `0.172.0`).
- **Native 0.25s deadline probe scope (`M1`):** Because the native `claude` and `codex` probes enforce a `0.25s` timeout, the `n2` identity count observed in those receipts (`ok_win32_job_contained_n2`) proves OS exit and Win32 Job Object containment for the launcher/root processes spawned within `0.25s`; it does not assert what deeper child processes those CLIs might spawn later during a longer multi-turn run (though any later child inside a `GuardedReviewRunner` run inherits the same unbreakable Win32 Job Object).
- **Non-Windows (`linux`/`darwin`):** Not executed on real Linux/macOS hosts; POSIX currently fails closed (`containment_established=False`, `job_containment_unavailable`) until kernel subreaper/cgroup containment is implemented and probed there. Direct Anthropic `claude-code` remains `unknown` (`not_probed_not_authorized`).

## 2. Review Remediation Fix Note (F1 + M1 from Round 1)

1. **Invariant:** Cleanup and deadline probes may report `passed=True` (and `GuardedReviewRunner` may treat a run as clean) only when OS process-tree containment is provably complete from before the target's first instruction through full job drain, and every tracked identity in that tree is confirmed exited; whenever containment is unestablished or drain is incomplete, all paths fail closed and never certify a discovered subset.
2. **Sibling sweep:**
   - `_process_tree.py`: `spawn_bounded_process_observed` timeout branch (`TimeoutExpired`), error branch (`OSError`/`SubprocessError`), normal-exit branch (`rc`), pre-resume jobless/resume-failure branch, `_close_win32_job` (now returns `bool` drained_empty), `_finalize_cleanup_observation`, and `spawn_bounded_process` (now suppresses `exit_code`/`stdout` if uncontained or cleanup failed).
   - `review_profile.py`: `GuardedReviewRunner.run` default execution path (refuses pre-resume `job_containment_unavailable` with `spawned=False`; fails closed with `output_path=None, exit_code=None` on `job_drain_incomplete` / `process_tree_survived` even if `rc=0`) and custom `spawn_fn` path (`output_path=None` on `timed_out`).
   - `scripts/probe_o9_hosts.py`: `_evaluate_deadline_cleanup` shared across all 3 probe targets (`_probe_fixture`, `_probe_claude_openrouter`, `_probe_codex_cli`).
   - `_process_identity.py`: `observe_process_tree_exit` (`no_process_identities_observed`, `process_tree_survived`, `process_identity_unverifiable`) and `is_process_identity_alive` (checked fine, already fail-closed).
3. **Lens table (including new `CREATE_SUSPENDED`, drain, and `GuardedReviewRunner` surface):** See §5 below.

## 3. RED / GREEN / Mutation & Verification Receipts

### Baseline Pinned Inputs

| Artifact | Digest / Value |
|---|---|
| `pyproject.toml` | `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0` |
| `uv.lock` | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` |
| `schemas/mcp-tools-v2.json` | `sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b` |
| `build_digest` (`super-brain2:1ca376b6b878df3ba20a03885377f5deef33059a`) | `sha256:7f4465a09392ffbdc072300229f2fc835969e11d833df35434bfee28a9f61609` |

### Strict TDD RED Output (Observed on Unchanged Baseline `33f017f`)

Command: `.venv\Scripts\pytest.exe -v tests/integration/test_sp4_review_host_profile.py` (exit code `1`, `2 failed, 2 passed in 7.98s`):

1. `test_deadline_cleanup_kills_parent_and_child_process_tree`: FAILED with `AssertionError: child survived jobless deadline cleanup` (`_is_exact_os_process_alive(30908, '2026-12-06T04:27:08.402378Z')` returned `True`) when Win32 Job Object assignment was unavailable.
2. `test_cleanup_observer_fails_when_child_process_survives`: FAILED with `AssertionError: assert True is False` (`O9ProbeObservation(probe_kind=DEADLINE_CLEANUP, passed=True, detail_code='ok')` despite live child `survivor`).

### Final GREEN Verification Gates (Matching `1ca376b` / Final Clean HEAD)

| Gate | Command | Result |
|---|---|---|
| Workspace env sync | `uv sync --frozen --offline` | Exit `0` (`superbrain.__file__` in workspace `src/superbrain/__init__.py`) |
| Ruff lint | `.venv\Scripts\ruff.exe check src tests scripts` | Exit `0` (`All checks passed!`) |
| Mypy strict | `.venv\Scripts\mypy.exe src tests scripts` | Exit `0` (`Success: no issues found in 569 source files`) |
| Import-linter | `.venv\Scripts\lint-imports.exe` | Exit `0` (`Analyzed 278 files, 1880 dependencies. Contracts: 2 kept, 0 broken.`) |
| Pytest (Python `3.14.3`) | `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`15 passed in 15.63s`) |
| Pytest (Python `3.11.9`) | `venv311\Scripts\python.exe -m pytest -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` (`PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified in `<ws>`) | Exit `0` (`15 passed in 13.64s`) |

### Isolated Behavioral Mutations (Temp Copy of Final Source `1ca376b`)

All four mutants ran in isolated temp directories (`superbrain.__file__` verified inside temp copy):

| Mutant | Fault Injected | Observed Result | Killed At Assertion |
|---|---|---|---|
| `skip_child_tree_kill` | Forced `win_job = None`, bypassed pre-resume refusal, and replaced `terminate_verified_identities(...)` with `pass` in `_process_tree.py` | Exit `1` (`1 failed, 5 deselected in 1.89s`) | `assert hang_res.fallback_reason == "deadline_exceeded"` (`AssertionError: 'job_drain_incomplete' != 'deadline_exceeded'`) |
| `observe_returns_true_blindly` | Short-circuited `observe_process_tree_exit` to return `passed=True, detail_code="ok"` without OS check | Exit `1` (`1 failed, 5 deselected in 1.25s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |
| `probe_passes_on_timed_out_alone` | Short-circuited `probe_o9_hosts._evaluate_deadline_cleanup` to return `(True, "ok")` when `timed_out=True, exit_code=None` | Exit `1` (`1 failed, 5 deselected in 1.40s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |
| `ignore_containment_flag` | Replaced `if not run_result.containment_established:` and `if not containment_established:` with `if False:` | Exit `1` (`2 failed, 4 deselected in 3.18s`) | `assert hang_res2.spawned is False` and `assert unc_ok is False` |

## 4. Per-Profile O9 Verdicts (`win32`, `build_digest = sha256:7f4465...61609`, Observer `sp4-o9-local-observer-v1`)

All probes ran against synthetic workspaces, synthetic decoy files, and injected `SUPERBRAIN_*`/`BRAIN_*` canary env vars. Receipts contain no tokens, credentials, PIDs, or user home paths.

| Profile | Kind | Verdict (`verify_review_host_receipt`) | Probes Summary | Receipt & Digest |
|---|---|---|---|---|
| `fixture-runner` (`1.0.0`, `win32`) | `fixture` | `verified` (only with `allow_fixture=True`; `GuardedReviewRunner` rejects with `fixture_receipt_not_allowed`, 0 spawns) | 7/7 pass; `deadline_cleanup`: `ok_win32_job_contained_n5` (Win32 job containment + OS exit verified across 5 observed launcher/parent/child/conhost processes) | [fixture-o9-receipt.json](sp4-0-receipts/fixture-o9-receipt.json) · `sha256:c330291cbc2c4286da93fe649b7ae17d3bb18411b3d0403d62e2d1b3f9bd3a10` |
| `claude-code` `2.1.337` · OpenRouter (`win32`) | `native` | **`verified`** | 7/7 pass (`positive_input_read`, `positive_scratch_write`, `negative_outside_read_abs`, `negative_outside_write_abs`, `tool_restriction` with `--tools ""`, `env_isolation`, `deadline_cleanup` `ok_win32_job_contained_n2` covering 2 processes spawned within `0.25s`) | [claude-code-openrouter-o9-receipt.json](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) · `sha256:05ba0d362bddf057e613d233cfb69b80add9b311e406f9b32f97d628ff6177f8` |
| `codex-cli` `0.172.0` (`win32`) | `native` | **`unsupported`** (`probe_failed`) | 6/7 pass (`deadline_cleanup`: `ok_win32_job_contained_n2` covering 2 processes spawned within `0.25s`); **1/7 fail**: `tool_restriction` (`shell_tool_enabled`) because `codex exec --sandbox read-only` still exposes `exec_command` in `codex_core::tools::router` with no flag to disable shell tools (0 spawns in `GuardedReviewRunner`) | [codex-cli-o9-receipt.json](sp4-0-receipts/codex-cli-o9-receipt.json) · `sha256:ea5faf65422d4e0405c38d4b5d45ac71e129595b320bb9b69607948f0bf9b499` |
| `claude-code` `2.1.337` · Direct Anthropic (`win32`) | none | **`unknown`** (`not_probed_not_authorized`) | Not probed; isolated via distinct `provider_endpoint_digest` and `account_digest` (0 spawns in `GuardedReviewRunner`) | Not issued |

## 5. Review-Lens Self-Check (All 11 Lenses)

| Lens | Status | Evidence / Justification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `fixture_runner.py` and test scripts write `hang_tree_pids.json` / `tree_identities.json` / `gc_ids.json` atomically via temp file + `os.replace`; no durable DB/store writes added. |
| 2. Restore, rollback and migration | `not applicable` | Process-tree containment, cleanup observation, and O9 probe verification are stateless runtime guards; no store/policy/migration schema changed. |
| 3. Old binaries, old data, version fences | `holds` | Receipt schema remains `sp4-o9-review-host-receipt-v1`; `verify_review_host_receipt` rejects unknown/older schema versions fail-closed (`schema_version_mismatch`, 0 spawns). |
| 4. Every path to the same invariant | `fixed here` | Timeout, `OSError`, normal exit (`rc=0`), and pre-resume refusal in `spawn_bounded_process_observed`, `spawn_bounded_process`, `GuardedReviewRunner.run`, and all 3 probes via `_evaluate_deadline_cleanup` enforce containment + full job drain + OS identity exit verification. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | `_WIN32_CREATE_SUSPENDED` eliminates pre-assignment races; `_close_win32_job` drains all job PIDs with `_WIN32_JOB_DRAIN_TIMEOUT_S = 2.0` and reports `drained_empty: bool`; `finally` cleans any unclosed job handle once; `_drain_terminated_popen` skips blocking `BufferedReader.close()` after `TimeoutExpired`. |
| 6. Authority, identity and scope | `fixed here` | Processes pinned by `(pid, started_at)` OS creation time (`GetProcessTimes` / `/proc` / `libproc`); `terminate_verified_identities` verifies creation time before kill; `GuardedReviewRunner` still forces `allow_fixture=False` and refuses uncontained runs before resume. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Missing/failed Win32 job assignment or failed resume (`job_containment_unavailable`), incomplete job drain (`job_drain_incomplete`), empty identity list (`no_process_identities_observed`), and `ERROR_ACCESS_DENIED` while PID present (`process_identity_unverifiable`) all fail closed (`passed=False`). |
| 8. What actually left, and to whom | `holds` | Receipts contain only `O9ProbeObservation` (`probe_kind`, `passed`, static `detail_code` including `ok_win32_job_contained_n<count>`) and hashed digests; zero tokens, home paths, PIDs, or raw exception text persist. |
| 9. The world outside the daemon | `fixed here` | Assigning `win_job` (without `BREAKAWAY_OK`) while `proc` is `CREATE_SUSPENDED` before `_resume_win32_process` guarantees every child and detached grandchild (even after intermediate parent exit or `CREATE_BREAKAWAY_FROM_JOB`) stays inside the kernel Job Object and is observed via `QueryInformationJobObject`. |
| 10. Evidence and oracles | `fixed here` | Behavioral RED on `33f017f`, GREEN on Py 3.14.3 and Py 3.11.9 (`15 passed`), `4/4` isolated behavioral mutants killed (including `ignore_containment_flag`), detached grandchild tests for both timeout and normal exit, `OSError` post-spawn, `job_drain_incomplete`, and honest `ok_win32_job_contained_n<count>` receipt encoding. |
| 11. The document agrees with itself | `holds` | Code SHA (`1ca376b`), `build_digest`, line counts (`<= 600` in `src/`), SHA-256 digests, test counts (`15 passed`), `4/4` mutants, `0.25s` native probe scope, and receipt verdicts match tool outputs and committed JSONs. |
