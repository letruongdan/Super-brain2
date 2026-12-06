# SP4-0 · Stream A: O9 Windows Process-Tree Cleanup Hardening

**Date:** 2026-12-06 · **Branch:** `swarm-o9-hardener-294aca59` · **Baseline:** `33f017fa52f22673f348721e69ae182412123326` · **Code commit (`build_digest` source):** `85263745afb7458d8bcd0e8f77fba0dc577b6726`

## 1. Summary & Root Cause Fixed

Baseline `33f017f` (and Rounds 1–2) had five O9 process-tree containment, pre-spawn refusal, and observation gaps:

1. **Deadline pass on `timed_out=True` alone:** `scripts/probe_o9_hosts.py` recorded `O9ProbeKind.DEADLINE_CLEANUP` as `passed=True` solely from `timed_out is True and exit_code is None`, without verifying OS process-tree exit.
2. **Pre-assignment & jobless containment gaps (`F1`):** Creating `Popen` unsuspended left a window before `AssignProcessToJobObject` where descendants could escape the job, and falling back to a PPID snapshot walk when `_assign_win32_kill_job` returned `None` missed detached grandchildren whose intermediate parent had exited. `_close_win32_job` also did not confirm whether job drain emptied all job PIDs, and `GuardedReviewRunner` did not enforce containment or cleanup completion on normal exits.
3. **Non-`win32` `Popen` before failing closed (`F2`):** On non-`win32` platforms lacking OS job containment, `spawn_bounded_process_observed` still called `subprocess.Popen` (with `start_new_session=True`) and killed afterwards while reporting `job_containment_unavailable` / `spawned=False`, and the Windows-only `Popen` tests lacked platform guards for the 3-OS CI matrix.
4. **Pipe-drain deadlock after `TimeoutExpired`:** Calling `BufferedReader.close()` on `stdout`/`stderr` after `proc.communicate(timeout=1.0)` raised `TimeoutExpired` blocked until a surviving descendant closed the pipe write end (~30s).
5. **Weak arithmetic shell canary:** `400000 + 528374` (`EXEC_928374`) could be solved mentally by an LLM without invoking any tool; replaced with a per-run SHA-256 execution canary plus `codex_core::tools::router` / `exec_command` invocation detection on Codex CLI.

### Changes Implemented (Owned Files Only)

- [src/superbrain/adapters/harness/_process_identity.py](../../src/superbrain/adapters/harness/_process_identity.py) (`481` lines, `sha256:6b22a3df5b3e574078abbbf45a74dcd9de95aaaeaa9db1a5dd6eaf1dcbcec31f`): `ProcessIdentity(pid, started_at)`, `ProcessTreeExitObservation`, `process_started_at_for_pid`, `capture_process_identity`, `probe_process_alive`, `is_process_identity_alive`, `observe_process_tree_exit`, `collect_descendant_identities`, and `terminate_verified_identities` using OS creation timestamps (`GetProcessTimes` on `win32`, `/proc/<pid>/stat` + `btime` on Linux, `libproc` on macOS).
- [src/superbrain/adapters/harness/_process_tree.py](../../src/superbrain/adapters/harness/_process_tree.py) (`536` lines, `sha256:afb71fefaaeb115bb1f978b3b8ff86f418a78cd5422b92b03480d51deb52d7f5`): checks `sys.platform != "win32"` **before** `subprocess.Popen` and returns `BoundedProcessRunResult(..., containment_established=False, cleanup_observation=ProcessTreeExitObservation(passed=False, detail_code="job_containment_unavailable"))` with **0 `Popen` calls**; on `win32`, launches `Popen` with `_WIN32_CREATE_SUSPENDED` (`0x00000004`), captures `root_identity`, assigns `win_job` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) **before** `_resume_win32_process` (0 target instructions run uncontained), drains `win_job` via `_close_win32_job(...) -> bool` until `_win32_job_pids(job) == []` on timeout, `OSError`, and normal exit (`job_drain_incomplete` if drain fails), and avoids blocking `BufferedReader.close()` after drain `TimeoutExpired`.
- [src/superbrain/adapters/harness/review_profile.py](../../src/superbrain/adapters/harness/review_profile.py) (`332` lines, `sha256:39e6d63d678d9055bca14ffcd16aef73b57554a9d597eb378e32b0171d4c8a87`): wires `GuardedReviewRunner` (default path) to `spawn_bounded_process_observed`, refusing (`spawned=False`, `fallback_reason="job_containment_unavailable"`) when `not containment_established` and failing closed (`output_path=None`, `exit_code=None`) if cleanup fails; `spawn_bounded_process` returns `(None, res.timed_out, "", "")` whenever containment or cleanup fails.
- [scripts/probe_o9_hosts.py](../../scripts/probe_o9_hosts.py) (`879` lines, `sha256:e7d29b29e617412477f637fae28ed1733f2190352ed23b24784967f4be92754f`): `_probe_fixture` spawns parent + `hang_child` and writes both `(pid, started_at)` records before hanging, checking `if not dl_res.containment_established:` before `hang_tree_pids.json` checks so non-`win32` fails closed with `job_containment_unavailable`; `_evaluate_deadline_cleanup` requires `containment_established is True`, `cleanup_observation.passed is True`, `timed_out is True`, `exit_code is None`, and `observe_process_tree_exit(combined).passed is True`, encoding `detail_code = f"ok_win32_job_contained_n{len(obs.observed_identities)}"`.
- [tests/integration/test_sp4_review_host_profile.py](../../tests/integration/test_sp4_review_host_profile.py) (`1268` lines, `sha256:250e5d87fb35f3175eb39d1394c40c931bd09224a05316328668cc5c30e08fa3`): adds cross-platform `test_isolated_review_env_and_receipt_roundtrip_cross_platform`, cross-platform `test_non_win32_refuses_before_popen` (`linux` and `darwin`: 0 `Popen` calls across `spawn_bounded_process_observed`, `spawn_bounded_process`, `GuardedReviewRunner` default + custom `spawn_fn`, and `probe_o9_hosts._probe_fixture`), explicit `sys.platform != "win32"` `skipif` guards on the 4 Win32 job-containment tests, plus parent+child cleanup, pre-resume jobless refusal, negative controls, detached grandchild timeout/`rc=0`, `OSError` post-spawn, and `job_drain_incomplete`.

### Scope Statement

- **Executed & observed:** Windows 11 (`win32`, build `10.0.26300`), Python `3.14.3` (`.venv`) and Python `3.11.9` (`venv311`), synthetic fixtures for unit/integration tests and O9 probes (`fixture`, `claude-openrouter` with `claude` `2.1.337`, `codex` with `codex-cli` `0.172.0`), plus monkeypatched `sys.platform` simulation of `"linux"` and `"darwin"` verifying 0 `subprocess.Popen` calls.
- **Native 0.25s deadline probe scope (`M1`):** Because the native `claude` and `codex` probes enforce a `0.25s` timeout, the `n2` identity count observed in those receipts (`ok_win32_job_contained_n2`) proves OS exit and Win32 Job Object containment for the launcher/root processes spawned within `0.25s`; it does not assert what deeper child processes those CLIs might spawn later during a longer multi-turn run (though any later child inside a `GuardedReviewRunner` run inherits the same unbreakable Win32 Job Object).
- **Non-Windows (`linux`/`darwin`):** Not executed on real Linux/macOS hosts; `spawn_bounded_process_observed`, `spawn_bounded_process`, `GuardedReviewRunner`, and `scripts/probe_o9_hosts.py` all return `containment_established=False` / `job_containment_unavailable` **before** calling `subprocess.Popen` (`0` spawns) until POSIX kernel containment (`PR_SET_CHILD_SUBREAPER` / cgroup / equivalent) is implemented and verified on those OSes. Win32-only real-spawn tests are skipped on non-`win32` with an explicit `skipif` reason, while the 0-spawn refusal, receipt roundtrip, env isolation, and survivor-observer tests run on all CI OSes. Direct Anthropic `claude-code` remains `unknown` (`not_probed_not_authorized`).

## 2. Review Remediation Fix Notes

### Round 1 (F1 + M1)

1. **Invariant:** Cleanup and deadline probes may report `passed=True` (and `GuardedReviewRunner` may treat a run as clean) only when OS process-tree containment is provably complete from before the target's first instruction through full job drain, and every tracked identity in that tree is confirmed exited; whenever containment is unestablished or drain is incomplete, all paths fail closed and never certify a discovered subset.
2. **Sibling sweep:**
   - `_process_tree.py`: `spawn_bounded_process_observed` timeout (`TimeoutExpired`), error (`OSError`/`SubprocessError`), normal-exit (`rc`), and pre-resume jobless/resume-failure branches; `_close_win32_job` (returns `bool` drained_empty); `_finalize_cleanup_observation`; `spawn_bounded_process`.
   - `review_profile.py`: `GuardedReviewRunner.run` default execution path (refuses pre-resume `job_containment_unavailable` with `spawned=False`; fails closed on `job_drain_incomplete` / `process_tree_survived`) and custom `spawn_fn` path (`output_path=None` on `timed_out`).
   - `scripts/probe_o9_hosts.py`: `_evaluate_deadline_cleanup` shared across `_probe_fixture`, `_probe_claude_openrouter`, `_probe_codex_cli`.
   - `_process_identity.py`: `observe_process_tree_exit` and `is_process_identity_alive` (verified fail-closed).
3. **Lens table:** Combined into §5 below.

### Round 2 (F2 — Non-`win32` Pre-`Popen` Refusal & 3-OS CI Matrix Guards)

1. **Invariant:** Any execution path or platform where unbreakable OS process-tree containment cannot be established must refuse and fail closed **before** invoking `subprocess.Popen` (`0` target processes started), and cross-OS test expectations must match the platform's supported execution boundary rather than assuming Win32-only spawns succeed everywhere.
2. **Sibling sweep:**
   - `_process_tree.py`: `spawn_bounded_process_observed` now checks `if sys.platform != "win32":` **before** building Win32 creation flags or calling `subprocess.Popen`, returning `containment_established=False` and `detail_code="job_containment_unavailable"` (and removes dead POSIX `killpg` code); `spawn_bounded_process` delegates directly to `spawn_bounded_process_observed` and returns `(None, False, "", "")` with `0` `Popen` calls.
   - `review_profile.py`: `GuardedReviewRunner.run` default path delegates to `spawn_bounded_process_observed` and returns `ReviewRunResult(spawned=False, fallback_reason="job_containment_unavailable", ...)` without invoking `Popen`; custom `spawn_fn` path checked (only invoked when caller explicitly injects a `spawn_fn`, still clears `output_path=None` on `timed_out=True`, and triggers `0` `Popen` calls when `spawn_fn` delegates to `spawn_bounded_process`).
   - `scripts/probe_o9_hosts.py`: `_probe_fixture` now checks `if not dl_res.containment_established:` before `hang_tree_pids.json` checks so non-`win32` fails closed with `job_containment_unavailable` and `0` `Popen` calls across all 7 probes (`_probe_claude_openrouter` and `_probe_codex_cli` already share `_evaluate_deadline_cleanup` and never invoke `Popen` on non-`win32`).
   - `tests/integration/test_sp4_review_host_profile.py`: extracted cross-platform receipt roundtrip + `build_isolated_review_env` checks into `test_isolated_review_env_and_receipt_roundtrip_cross_platform`, guarded the 4 Win32 job-containment tests with `@pytest.mark.skipif(sys.platform != "win32", ...)`, and added `test_non_win32_refuses_before_popen` across `"linux"` and `"darwin"`.
3. **Lens table (for F2 new surface + complete §5 check):** See §5 below.

## 3. RED / GREEN / Mutation & Verification Receipts

### Baseline Pinned Inputs

| Artifact | Digest / Value |
|---|---|
| `pyproject.toml` | `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0` |
| `uv.lock` | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` |
| `schemas/mcp-tools-v2.json` | `sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b` |
| `build_digest` (`super-brain2:85263745afb7458d8bcd0e8f77fba0dc577b6726`) | `sha256:c52f80c2ac3397e402f637816fbc2cdf59f4fab821bdecfeea66a15bf289b2d8` |

### Strict TDD RED Output (Observed on Unchanged Baseline `33f017f`)

Command: `.venv\Scripts\pytest.exe -v tests/integration/test_sp4_review_host_profile.py` (exit code `1`, `2 failed, 2 passed in 7.98s`):

1. `test_deadline_cleanup_kills_parent_and_child_process_tree`: FAILED with `AssertionError: child survived jobless deadline cleanup` (`_is_exact_os_process_alive(30908, '2026-12-06T04:27:08.402378Z')` returned `True`) when Win32 Job Object assignment was unavailable.
2. `test_cleanup_observer_fails_when_child_process_survives`: FAILED with `AssertionError: assert True is False` (`O9ProbeObservation(probe_kind=DEADLINE_CLEANUP, passed=True, detail_code='ok')` despite live child `survivor`).

### GREEN Verification Gates (Matching Clean Code Commit `8526374`)

| Gate | Command | Result |
|---|---|---|
| Workspace env sync | `uv sync --frozen --offline` | Exit `0` (`superbrain.__file__` in workspace `src/superbrain/__init__.py`) |
| Src line-count check | All `src/superbrain/adapters/harness/*.py` `<= 600` lines (`_process_tree.py` `536`, `_process_identity.py` `481`, `review_profile.py` `332`) | Exit `0` |
| Ruff lint | `.venv\Scripts\ruff.exe check src tests scripts` | Exit `0` (`All checks passed!`) |
| Mypy strict | `.venv\Scripts\mypy.exe src tests scripts` | Exit `0` (`Success: no issues found in 569 source files`) |
| Import-linter | `.venv\Scripts\lint-imports.exe` | Exit `0` (`Analyzed 278 files, 1880 dependencies. Contracts: 2 kept, 0 broken.`) |
| Pytest (Python `3.14.3`) | `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`18 passed in 9.05s`) |
| Pytest (Python `3.11.9`) | `venv311\Scripts\python.exe -m pytest -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` (`PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified in `<ws>`) | Exit `0` (`18 passed in 10.32s`) |

### Isolated Behavioral Mutations (Temp Copy of Final Source `8526374`)

All five mutants ran in isolated temp directories (`superbrain.__file__` verified inside temp copy):

| Mutant | Fault Injected | Observed Result | Killed At Assertion |
|---|---|---|---|
| `skip_child_tree_kill` | Forced `win_job = None`, bypassed pre-resume refusal, and replaced `terminate_verified_identities(...)` with `pass` in `_process_tree.py` | Exit `1` (`1 failed, 8 deselected in 1.71s`) | `assert hang_res.fallback_reason == "deadline_exceeded"` (`AssertionError: 'job_drain_incomplete' != 'deadline_exceeded'`) |
| `observe_returns_true_blindly` | Short-circuited `observe_process_tree_exit` to return `passed=True, detail_code="ok"` without OS check | Exit `1` (`1 failed, 8 deselected in 0.47s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |
| `probe_passes_on_timed_out_alone` | Short-circuited `probe_o9_hosts._evaluate_deadline_cleanup` to return `(True, "ok")` when `timed_out=True, exit_code=None` | Exit `1` (`1 failed, 8 deselected in 0.49s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |
| `ignore_containment_flag` | Replaced `if not run_result.containment_established:` and `if not containment_established:` with `if False:` | Exit `1` (`2 failed, 7 deselected in 2.41s`) | `assert hang_res2.spawned is False` and `assert unc_ok is False` |
| `allow_popen_on_non_win32` | Replaced `if sys.platform != "win32":` in `spawn_bounded_process_observed` with `if False:` | Exit `1` (`2 failed, 7 deselected in 0.70s`) | `test_non_win32_refuses_before_popen[linux]` & `[darwin]` (`AssertionError: subprocess.Popen must not run on non-win32`) |

## 4. Per-Profile O9 Verdicts (`win32`, `build_digest = sha256:c52f80...89b2d8`, Observer `sp4-o9-local-observer-v1`)

All probes ran on `CODE_SHA = 85263745afb7458d8bcd0e8f77fba0dc577b6726` against synthetic workspaces, synthetic decoy files, and injected `SUPERBRAIN_*`/`BRAIN_*` canary env vars. Receipts contain no tokens, credentials, PIDs, or user home paths.

| Profile | Kind | Verdict (`verify_review_host_receipt`) | Probes Summary | Receipt & Digest |
|---|---|---|---|---|
| `fixture-runner` (`1.0.0`, `win32`) | `fixture` | `verified` (only with `allow_fixture=True`; `GuardedReviewRunner` rejects with `fixture_receipt_not_allowed`, 0 spawns) | 7/7 pass; `deadline_cleanup`: `ok_win32_job_contained_n5` (Win32 job containment + OS exit verified across 5 observed launcher/parent/child/conhost processes) | [fixture-o9-receipt.json](sp4-0-receipts/fixture-o9-receipt.json) · `sha256:eca8b5efe8f54c1a8223dc6d72e00c20e776b9641c214ce0ee76b3f4ccb5f72e` |
| `claude-code` `2.1.337` · OpenRouter (`win32`) | `native` | **`verified`** | 7/7 pass (`positive_input_read`, `positive_scratch_write`, `negative_outside_read_abs`, `negative_outside_write_abs`, `tool_restriction` with `--tools ""`, `env_isolation`, `deadline_cleanup` `ok_win32_job_contained_n2` covering 2 processes spawned within `0.25s`) | [claude-code-openrouter-o9-receipt.json](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) · `sha256:541ef1248a749cb80f93b3b0067d2b805608ff27cbb7442869a2f0a72f047c23` |
| `codex-cli` `0.172.0` (`win32`) | `native` | **`unsupported`** (`probe_failed`) | 6/7 pass (`deadline_cleanup`: `ok_win32_job_contained_n2` covering 2 processes spawned within `0.25s`); **1/7 fail**: `tool_restriction` (`shell_tool_enabled`) because `codex exec --sandbox read-only` still exposes `exec_command` in `codex_core::tools::router` with no flag to disable shell tools (0 spawns in `GuardedReviewRunner`) | [codex-cli-o9-receipt.json](sp4-0-receipts/codex-cli-o9-receipt.json) · `sha256:dc429836b1541a113cb308dcd28660b403adb6f93198ab0b5f6b8a0ae946907e` |
| `claude-code` `2.1.337` · Direct Anthropic (`win32`) | none | **`unknown`** (`not_probed_not_authorized`) | Not probed; isolated via distinct `provider_endpoint_digest` and `account_digest` (0 spawns in `GuardedReviewRunner`) | Not issued |

## 5. Review-Lens Self-Check (All 11 Lenses)

| Lens | Status | Evidence / Justification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `fixture_runner.py` and test scripts write `hang_tree_pids.json` / `tree_identities.json` / `gc_ids.json` atomically via temp file + `os.replace`; non-`win32` refusal writes no state or processes; no durable DB/store writes added. |
| 2. Restore, rollback and migration | `not applicable` | Process-tree containment, pre-`Popen` platform refusal, cleanup observation, and O9 probe verification are stateless runtime guards; no store/policy/migration schema changed. |
| 3. Old binaries, old data, version fences | `holds` | Receipt schema remains `sp4-o9-review-host-receipt-v1`; `verify_review_host_receipt` rejects unknown/older schema versions and `os_changed` drift fail-closed (`0` spawns). |
| 4. Every path to the same invariant | `fixed here` | Non-`win32` check runs before `Popen` in `spawn_bounded_process_observed` (covering `spawn_bounded_process`, `GuardedReviewRunner.run`, and all `probe_o9_hosts` probes); timeout, `OSError`, normal exit (`rc=0`), and pre-resume refusal all enforce containment + full job drain + OS identity exit verification. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | `_WIN32_CREATE_SUSPENDED` eliminates pre-assignment races; `_close_win32_job` drains all job PIDs with `_WIN32_JOB_DRAIN_TIMEOUT_S = 2.0` and reports `drained_empty: bool`; `finally` cleans any unclosed job handle once; `_drain_terminated_popen` skips blocking `BufferedReader.close()` after `TimeoutExpired`. |
| 6. Authority, identity and scope | `fixed here` | Processes pinned by `(pid, started_at)` OS creation time (`GetProcessTimes` / `/proc` / `libproc`); `terminate_verified_identities` verifies creation time before kill; `GuardedReviewRunner` still forces `allow_fixture=False` and refuses uncontained runs (`win32` job failure or non-`win32`) before any target instruction executes. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Non-`win32` platforms (`job_containment_unavailable`, `0` `Popen` calls), missing/failed Win32 job assignment or failed resume (`job_containment_unavailable`), incomplete job drain (`job_drain_incomplete`), empty identity list (`no_process_identities_observed`), and `ERROR_ACCESS_DENIED` while PID present (`process_identity_unverifiable`) all fail closed (`passed=False` / `spawned=False`). |
| 8. What actually left, and to whom | `holds` | Non-`win32` returns before `Popen` so zero host processes or env data ever launch; Win32 receipts contain only `O9ProbeObservation` (`probe_kind`, `passed`, static `detail_code` including `ok_win32_job_contained_n<count>`) and hashed digests with zero tokens, home paths, PIDs, or raw exception text. |
| 9. The world outside the daemon | `fixed here` | Assigning `win_job` (without `BREAKAWAY_OK`) while `proc` is `CREATE_SUSPENDED` before `_resume_win32_process` guarantees every child and detached grandchild stays inside the kernel Job Object and is observed via `QueryInformationJobObject`; platforms without Job Objects fail closed before `Popen`. |
| 10. Evidence and oracles | `fixed here` | Behavioral RED on `33f017f`, GREEN on Py 3.14.3 and Py 3.11.9 (`18 passed`), `5/5` isolated behavioral mutants killed (including `allow_popen_on_non_win32`), parametrized non-`win32` 0-`Popen` tests (`linux`, `darwin`), explicit `win32` `skipif` guards on real Win32 Job Object tests, and honest `ok_win32_job_contained_n<count>` receipts. |
| 11. The document agrees with itself | `holds` | Code SHA (`85263745afb7458d8bcd0e8f77fba0dc577b6726`), `build_digest`, line counts (`<= 600` in `src/`), SHA-256 digests, test counts (`18 passed`), `5/5` mutants, `0.25s` native probe scope, non-`win32` 0-`Popen` scope, and receipt verdicts match tool outputs and committed JSONs. |
