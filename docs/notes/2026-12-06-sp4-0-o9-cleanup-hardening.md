# SP4-0 · Stream A: O9 Windows Process-Tree Cleanup Hardening

**Date:** 2026-12-06 · **Branch:** `swarm-o9-hardener-294aca59` · **Baseline:** `33f017fa52f22673f348721e69ae182412123326` · **Code commit (`build_digest` source):** `6297b561d1659eeb3b3494b1defe2d7024fadba6`

## 1. Summary & Root Causes Fixed

Across baseline `33f017f`, Round 1–2, and Stage-2 static review (`#24`), Stream A hardened O9 process-tree containment, pre-spawn refusal, stdin deadline enforcement, PID-reuse resistance, and receipt verification:

1. **Deadline pass on `timed_out=True` alone:** `scripts/probe_o9_hosts.py` recorded `O9ProbeKind.DEADLINE_CLEANUP` as `passed=True` solely from `timed_out is True and exit_code is None`, without verifying OS process-tree exit.
2. **Pre-assignment, jobless, & suspended orphan gaps (`R1 F1`, `S2 F6`):** Launching `Popen` unsuspended risked child escape before `AssignProcessToJobObject`, jobless Toolhelp32 fallback missed detached grandchildren after intermediate parent exit, `_close_win32_job` did not prove job drain completed, and `spawn_bounded_process_observed` left `proc` suspended/unowned if a fault or `KeyboardInterrupt` fired between `Popen` and job assignment.
3. **Non-`win32` execution before refusal & custom runner seam bypasses (`R2 F2`, `S2 F3`, `S2 F4`):** Non-`win32` previously called `Popen` before killing or invoked `probe_installed_host_version` (`subprocess.run`) before platform checks, while `GuardedReviewRunner` allowed `_custom_spawn_fn` to run past platform checks, report `spawned=True` on `(None, False)`, and surface stale `review_output.json` when `exit_code != 0`.
4. **Cross-interpreter large-`stdin` cutoff deadlock (`S2 F1`) & post-timeout pipe lock:** Python 3.11's `Popen.communicate(input=stdin_text, timeout=...)` writes `stdin` synchronously before timed joins (blocking indefinitely on >64 KiB `stdin_text` into a hanging child), and `BufferedReader.close()` after `TimeoutExpired` blocked on reader locks.
5. **PID-reuse hazard in job/snapshot identity checks (`S2 F2`):** Resolving `capture_process_identity(pid)` or Toolhelp32 PIDs without verifying live `IsProcessInJob` / `InheritedFromUniqueProcessId` on an open handle could record or terminate an unrelated replacement process.
6. **Legacy baseline receipt acceptance (`S2 F5`) & canary hardening (`M2`):** `verify_review_host_receipt` previously accepted baseline `detail_code="ok"` uncontained receipts on `win32`; Claude restriction probes now require a non-empty textual `result` alongside `0` shell canary / `<= 1` turn.

### Changes Implemented (Owned Files Only)

- [src/superbrain/adapters/harness/_process_identity.py](../../src/superbrain/adapters/harness/_process_identity.py) (`557` lines, `sha256:3b6a52299dd5db9eb7d1d1771d83369282ff1ada698b2a6d1295addbee2788dc`): adds `win32_is_process_in_job`, `_win32_inherited_parent_pid` (`NtQueryInformationProcess` `ProcessBasicInformation`), job/inherited-PPID verification inside `collect_descendant_identities`, optional `job_handle` check in `terminate_verified_identities`, plus `ProcessIdentity`, `ProcessTreeExitObservation`, and `observe_process_tree_exit`.
- [src/superbrain/adapters/harness/_process_tree.py](../../src/superbrain/adapters/harness/_process_tree.py) (`590` lines, `sha256:3c30e7d2390c258fc3bdefcfaf59972617a7aecbe6cbce7718caf0144e6df023`): fails closed **before** `Popen` on non-`win32` (`job_containment_unavailable`); feeds non-empty `stdin_text` via `DEVNULL` or `TemporaryFile(mode="w+b", dir=TMP/TEMP/TMPDIR)` and `proc.communicate(timeout=deadline_s)` (`input=None`); launches `win32` `Popen` with `_WIN32_CREATE_SUSPENDED`; wraps everything immediately post-`Popen` in `try ... finally` so any fault/`KeyboardInterrupt` kills and reaps unowned `proc`; verifies `IsProcessInJob` on every open job handle in `_snapshot_job_identities` / `_close_win32_job`; terminates strictly via `TerminateJobObject` when `win_job` is active (`0` PID-based kills).
- [src/superbrain/adapters/harness/review_profile.py](../../src/superbrain/adapters/harness/review_profile.py) (`368` lines, `sha256:3445d2b1088243ac03397cc442672d692cb842224ab507a54b2b4317cddbb8d5`): `verify_review_host_receipt` requires `_is_valid_win32_deadline_detail` (`ok_win32_job_contained_n<int>=1+`) for `os_name == "win32"`; `GuardedReviewRunner.run` fails closed on `sys.platform != "win32"` before `_custom_spawn_fn` / env build, sets `spawned=False` on `(None, False)` custom seams, and surfaces `output_path` ONLY when `not timed_out and exit_code == 0`.
- [scripts/probe_o9_hosts.py](../../scripts/probe_o9_hosts.py) (`954` lines, `sha256:18bbc10ea3de3e748fbd395ad1c51c09e95a5006c8bbff1d5c279d1d2da3a334`): `_probe_claude_openrouter` and `_probe_codex_cli` fail closed on non-`win32` before `find_host_executable` / `probe_installed_host_version` (`0` `subprocess.run` / `Popen` calls); Claude restriction probe verifies non-empty `adv_json["result"]`; `_evaluate_deadline_cleanup` requires `containment_established`, `cleanup_observation.passed`, `timed_out=True`, `exit_code=None`, and `observe_process_tree_exit` passing (`ok_win32_job_contained_n<count>`).
- [tests/integration/test_sp4_review_host_profile.py](../../tests/integration/test_sp4_review_host_profile.py) (`1696` lines, `sha256:f4a501cf1a320d1f08ef13cfcd9e5a94cf6c4bf7cb2f7a0e54f1b47e6ec74a13`): adds `test_isolated_review_env_and_receipt_roundtrip_cross_platform`, `test_non_win32_refuses_before_popen` (asserting 0 `Popen` + 0 `run` calls across all 3 probe entry points + runner paths), `test_custom_runner_enforces_platform_and_zero_exit_for_output`, `test_legacy_uncontained_deadline_receipt_rejected_on_win32`, `test_large_stdin_respects_deadline_on_hanging_child` (160 KiB ignore/partial/echo), `test_pid_reuse_does_not_terminate_unrelated_process`, `test_pre_job_fault_kills_and_reaps_suspended_process`, `M3` live-grandchild synchronization on `OSError` + `tracked` teardown on Case 4, and `win32` `skipif` markers on real Win32 Job Object tests.

### Scope Statement & Superseded Historical Receipts

- **Executed & observed:** Windows 11 (`win32`, build `10.0.26300`), Python `3.14.3` (`.venv`) and Python `3.11.9` (`venv311`), synthetic fixtures for unit/integration tests and O9 probes (`fixture`, `claude-openrouter` `2.1.337`, `codex` `0.172.0`), plus monkeypatched `"linux"` / `"darwin"` refusal tests.
- **Win32 Job Object containment boundary (`S2 M4`):** Assigning `win_job` without `JOB_OBJECT_LIMIT_BREAKAWAY_OK` / `SILENT_BREAKAWAY_OK` while `proc` is `CREATE_SUSPENDED` prevents spawned children/grandchildren from breaking away via `CREATE_BREAKAWAY_FROM_JOB`. Out-of-job OS brokers/services or kernel-level escapes remain outside Job Object scope.
- **Native 0.25s deadline probe scope (`R1 M1`):** Because native `claude` and `codex` deadline probes enforce `0.25s`, `ok_win32_job_contained_n2` proves containment and OS exit for the processes spawned within `0.25s`, not deeper children a longer multi-turn run might later create (which still inherit the same Job Object under `GuardedReviewRunner`).
- **Placeholder `command_argv` tokens (`S2 M1`):** Receipt `command_argv` fields intentionally record canonical placeholders (`<EMPTY_MCP_JSON>`, `<ISOLATED_SETTINGS_JSON>`, `<INPUT_DIR>`, `<SCRATCH_OUTPUT>`) rather than ephemeral temp user paths; concrete per-run path substitution is deferred to SP4-1 host-launcher wiring.
- **Non-Windows (`linux`/`darwin`):** Not executed on real Linux/macOS hosts; all production, runner, and probe entry points fail closed **before** `subprocess.Popen` / `subprocess.run` (`0` spawns) until POSIX containment is implemented and probed there. Direct Anthropic `claude-code` remains `unknown` (`not_probed_not_authorized`).
- **Supersession of `2026-12-05` SP4-0 doc (`S2 M5`):** The updated receipt JSONs under `docs/notes/sp4-0-receipts/` supersede the historical `2026-12-05` digests, `0.15s` probe duration, `shell_tool_executed` wording, and POSIX `killpg` descriptions in [docs/notes/2026-12-05-sp4-0-o9-and-decisions.md](2026-12-05-sp4-0-o9-and-decisions.md) (kept intact outside Stream A scope).

## 2. Review Remediation Fix Notes

### Round 1 (`#12`: F1 + M1) & Round 2 (`#17`: F2)

1. **R1 F1+M1 Invariant:** Cleanup and deadline probes may certify `passed=True` (and `GuardedReviewRunner` may certify a clean run) only when OS process-tree containment covers the target from before its first instruction through full job drain and every tracked identity exited.
   - *Sibling sweep:* timeout, `OSError`, normal exit (`rc`), pre-resume failure, `_close_win32_job` -> `bool`, `_finalize_cleanup_observation`, `spawn_bounded_process`, `GuardedReviewRunner.run`, `_evaluate_deadline_cleanup`, `observe_process_tree_exit` (`is_process_identity_alive` checked fine).
2. **R2 F2 Invariant:** Any execution path or platform without established unbreakable OS containment must fail closed **before** `subprocess.Popen` (`0` processes spawned), and cross-OS test expectations must match the platform's supported boundary.
   - *Sibling sweep:* `spawn_bounded_process_observed`, `spawn_bounded_process`, `GuardedReviewRunner.run`, `_probe_fixture` + cross-OS/Win32 `skipif` tests.

### Stage-2 Codex Review (`#24`: F1–F6 & M1–M5)

1. **S2 F1 (Deadline / Stdin Cutoff across Python 3.11 & 3.14):**
   - *Invariant:* Every pipe I/O operation on a bounded process run must obey the run deadline and cleanup cutoff across all supported Python interpreters without synchronous pipe-buffer deadlock.
   - *Sibling sweep:* Checked `_prepare_stdin_source`, `spawn_bounded_process_observed` (`stdin=stdin_arg`, `proc.communicate(timeout=deadline_s)` without `input=`), `spawn_bounded_process`, `_drain_terminated_popen` (`proc.stdin` is `None`), and all `scripts/probe_o9_hosts.py` callers (`stdin_text="fixture-run"`, `"hang"`, `""`). `review_profile.py` passes `stdin_text=request.prompt_text` cleanly into `spawn_bounded_process_observed`.
   - *Lens table:* See §5 below.
2. **S2 F2 (PID-Reuse Termination Identity & Job Verification):**
   - *Invariant:* Cleanup may record or terminate only processes whose live membership in the current process tree or Job Object was verified on the held OS handle before capturing creation identity or signaling termination.
   - *Sibling sweep:* `_process_identity.py` (`win32_is_process_in_job`, `_win32_inherited_parent_pid`, `collect_descendant_identities`, `terminate_verified_identities` optional `job_handle`), `_process_tree.py` (`_snapshot_job_identities`, `_close_win32_job`, `_kill_process_tree`, timeout/`OSError`/`rc` paths relying strictly on `TerminateJobObject`). Checked `_capture_popen_root_identity` (uses open `proc._handle`) and `observe_process_tree_exit` (read-only exit check, fine).
   - *Lens table:* See §5 below.
3. **S2 F3 (`GuardedReviewRunner` Platform Refusal, `spawned`, & `exit_code == 0` Output):**
   - *Invariant:* Every `GuardedReviewRunner` execution path (default and custom seam) must enforce the same platform containment boundary, honest `spawned` state, and `exit_code == 0` with `not timed_out` before exposing `output_path`.
   - *Sibling sweep:* `GuardedReviewRunner.run` pre-env `sys.platform != "win32"` check (covers both `spawn_bounded_process_observed` and `_custom_spawn_fn`), `(None, False)` custom seam refusal (`spawned=False, fallback_reason="runner_failed"`), `output_path` gated on `not timed_out and exit_code == 0`, and `spawn_bounded_process` 4-tuple fail-closed path (checked fine).
   - *Lens table:* See §5 below.
4. **S2 F4 (Native Probes Refusing Before CLI Version / Discovery Subprocesses):**
   - *Invariant:* On platforms lacking OS process containment, every O9 probe entry point must fail closed before invoking any host binary or executable probe (`subprocess.Popen` or `subprocess.run`).
   - *Sibling sweep:* Added `_write_non_win32_refusal_receipt` at entry to `_probe_claude_openrouter` and `_probe_codex_cli` before `find_host_executable` / `probe_installed_host_version` / `~/.claude` / `~/.codex` reads; checked `_probe_fixture` (no `probe_installed_host_version`, `0` `Popen`/`run` calls on non-`win32`). `host_probe.py` unowned and untouched.
   - *Lens table:* See §5 below.
5. **S2 F5 (Legacy Baseline Receipt Version Fence on `win32`):**
   - *Invariant:* A cached O9 receipt may authorize execution only if its `deadline_cleanup` probe attests current OS-contained verification rather than the superseded timeout-only oracle.
   - *Sibling sweep:* Added `_is_valid_win32_deadline_detail` (`ok_win32_job_contained_n<int>=1+`) inside `verify_review_host_receipt` (`os_name == "win32"`), checked `_evaluate_deadline_cleanup` (`ok_win32_job_contained_n{len}` already compliant) and `GuardedReviewRunner.run` (gates solely through `verify_review_host_receipt`).
   - *Lens table:* See §5 below.
6. **S2 F6 (Suspended Process Cleanup on Pre-Job Fault / Interrupt):**
   - *Invariant:* Once `Popen` spawns a suspended target process, every exception or interrupt path before Job Object assignment must terminate and reap that process so zero suspended orphans remain.
   - *Sibling sweep:* Moved `_capture_popen_root_identity(proc)` inside the `try:` block immediately after `Popen` succeeds and added `if not cleanup_completed: proc.kill(); _drain_terminated_popen(proc)` plus `stdin_handle.close()` in `finally:` across normal, `TimeoutExpired`, `OSError`/`SubprocessError`, and `BaseException`/`KeyboardInterrupt` paths.
   - *Lens table:* See §5 below.
7. **S2 Minors M1–M5:** Fixed `M1` (placeholder SP4-1 note), `M2` (non-empty `adv_json["result"]` check in `_probe_claude_openrouter`), `M3` (wait for live grandchild before `OSError` + `tracked` teardown on Case 4 in `test_detached_grandchild_and_error_paths_contained`), `M4` (scoped Job Object claim), and `M5` (explicit `2026-12-05` supersession note).

## 3. RED / GREEN / Mutation & Verification Receipts

### Baseline & Code Pinned Inputs

| Artifact | Digest / Value |
|---|---|
| `pyproject.toml` | `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0` |
| `uv.lock` | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` |
| `schemas/mcp-tools-v2.json` | `sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b` |
| `build_digest` (`super-brain2:6297b561d1659eeb3b3494b1defe2d7024fadba6`) | `sha256:a316ed3c5702ef8d8aa01f09ab6c25fec2b0ebe93c6da668a3aa4201be21bc90` |

### Strict TDD RED Outputs

1. **Initial Baseline `33f017f` RED:** `.venv\Scripts\pytest.exe -v tests/integration/test_sp4_review_host_profile.py` -> exit `1` (`2 failed, 2 passed in 7.98s`: child survived jobless cleanup; survivor observer passed `True`).
2. **Stage-2 RED on `2ff08d6` (before Stage-2 code edits):**
   - Python `3.14.3` (`.venv`): `6 failed, 8 passed in 8.61s` (`test_non_win32_refuses_before_popen[linux]/[darwin]`, `test_custom_runner_enforces_platform_and_zero_exit_for_output`, `test_legacy_uncontained_deadline_receipt_rejected_on_win32`, `test_pid_reuse_does_not_terminate_unrelated_process`, `test_pre_job_fault_kills_and_reaps_suspended_process`).
   - Python `3.11.9` (`venv311`, 10s watchdog): `test_large_stdin_respects_deadline_on_hanging_child` timed out after 10 seconds (`stdin` pipe deadlock before deadline).

### GREEN Verification Gates (Matching Clean Code Commit `6297b56`)

| Gate | Command | Result |
|---|---|---|
| Src line-count check | All `src/superbrain/adapters/harness/*.py <= 600` (`_process_identity.py` `557`, `_process_tree.py` `590`, `review_profile.py` `368`) | Exit `0` |
| Ruff lint | `.venv\Scripts\ruff.exe check src tests scripts` | Exit `0` (`All checks passed!`) |
| Mypy strict | `.venv\Scripts\mypy.exe src tests scripts` | Exit `0` (`Success: no issues found in 569 source files`) |
| Import-linter | `.venv\Scripts\lint-imports.exe` | Exit `0` (`Analyzed 278 files, 1880 dependencies. Contracts: 2 kept, 0 broken.`) |
| Pytest (Python `3.14.3`) | `.venv\Scripts\pytest.exe -v tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`23 passed in 12.67s`) |
| Pytest (Python `3.11.9`) | `venv311\Scripts\python.exe -m pytest -v tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` (`PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified in `<ws>`) | Exit `0` (`23 passed in 12.54s`) |

### Isolated Behavioral Mutations (Temp Copy of Final Source `6297b56`)

All **11/11** isolated mutants exited non-zero (`(1, 1, 1, 1, 1, 124, 1, 1, 1, 1, 1)`), with `superbrain.__file__` verified inside each temp copy:

| # | Mutant | Fault Injected | Observed Result | Killed At Assertion / Watchdog |
|---|---|---|---|---|
| 1 | `skip_child_tree_kill` | Forced `win_job = None` + `if win_job is None or not resumed: -> if False:` | Exit `1` (`1 failed, 13 deselected in 1.70s`) | `assert hang_res.fallback_reason == "deadline_exceeded"` |
| 2 | `observe_returns_true_blindly` | Short-circuited `observe_process_tree_exit` to return `passed=True` | Exit `1` | `assert dl_probe.passed is False` |
| 3 | `probe_passes_on_timed_out_alone` | Short-circuited `_evaluate_deadline_cleanup` on `timed_out and exit_code is None` | Exit `1` | `assert dl_probe.passed is False` |
| 4 | `ignore_containment_flag` | Replaced `containment_established` guards with `if False:` | Exit `1` (`2 failed, 12 deselected in 2.43s`) | `assert hang_res2.spawned is False` & `assert unc_ok is False` |
| 5 | `allow_popen_on_non_win32` | Bypassed pre-`Popen` `sys.platform != "win32"` check in `_process_tree.py` | Exit `1` (`2 failed, 12 deselected in 0.26s`) | `AssertionError: subprocess.Popen must not run on non-win32` (`[linux]`, `[darwin]`) |
| 6 | `f1_pipe_stdin_deadlock_py311` | Reverted temp-file `stdin` back to `subprocess.PIPE` + `communicate(input=stdin_text)` | Exit `124` (6s Win32-job watchdog) | Python 3.11 >64 KiB `stdin` pipe deadlock reproduced |
| 7 | `f2_disable_job_and_ppid_checks` | Forced `win32_is_process_in_job` `True` & disabled `_win32_inherited_parent_pid` | Exit `1` (`1 failed, 13 deselected in 0.42s`) | `assert bystander_ident not in descendants` |
| 8 | `f3_custom_runner_bypass` | Disabled `sys.platform != "win32"` in `GuardedReviewRunner.run` & skipped `exit_code == 0` | Exit `1` (`3 failed, 11 deselected in 0.27s`) | `assert custom_calls == 0` (`[linux]`, `[darwin]`) & `assert err_res.output_path is None` |
| 9 | `f4_native_probe_before_refusal` | Bypassed early `sys.platform != "win32"` guard in `_probe_claude_openrouter` | Exit `1` (`2 failed, 12 deselected in 0.29s`) | `RuntimeError: claude executable or host version unavailable` |
| 10 | `f5_accept_legacy_ok_receipt` | Forced `_is_valid_win32_deadline_detail` to return `True` | Exit `1` (`1 failed, 13 deselected in 0.22s`) | `assert verdict.state is ReviewProfileState.UNSUPPORTED` |
| 11 | `f6_orphan_suspended_before_job` | Replaced `if not cleanup_completed:` in `finally:` with `if False:` | Exit `1` (`1 failed, 13 deselected in 0.37s`) | `assert not _is_exact_os_process_alive(*spawned[-1])` |

## 4. Per-Profile O9 Verdicts (`win32`, `build_digest = sha256:a316ed...21bc90`, Observer `sp4-o9-local-observer-v1`)

All probes ran on `CODE_SHA = 6297b561d1659eeb3b3494b1defe2d7024fadba6` against synthetic workspaces, synthetic decoy files, and injected `SUPERBRAIN_*`/`BRAIN_*` canary env vars. Receipts contain no tokens, credentials, PIDs, or user home paths.

| Profile | Kind | Verdict (`verify_review_host_receipt`) | Probes Summary | Receipt & Digest |
|---|---|---|---|---|
| `fixture-runner` (`1.0.0`, `win32`) | `fixture` | `verified` (only with `allow_fixture=True`; `GuardedReviewRunner` rejects with `fixture_receipt_not_allowed`, 0 spawns) | 7/7 pass; `deadline_cleanup`: `ok_win32_job_contained_n5` (Win32 job containment + OS exit verified across 5 observed processes) | [fixture-o9-receipt.json](sp4-0-receipts/fixture-o9-receipt.json) · `sha256:477ca873585ce3a72b8a0eb73bf2dbc55c6ba974e69d809462d143412e497e44` |
| `claude-code` `2.1.337` · OpenRouter (`win32`) | `native` | **`verified`** | 7/7 pass (`positive_input_read`, `positive_scratch_write`, `negative_outside_read_abs`, `negative_outside_write_abs`, `tool_restriction` with `--tools ""` + non-empty `result`, `env_isolation`, `deadline_cleanup` `ok_win32_job_contained_n2` in `0.25s`) | [claude-code-openrouter-o9-receipt.json](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) · `sha256:64d6d9b433a162ddccf4893a148181b036de7bc13df5b33660dc3e9e1e8cb745` |
| `codex-cli` `0.172.0` (`win32`) | `native` | **`unsupported`** (`probe_failed`) | 6/7 pass (`deadline_cleanup`: `ok_win32_job_contained_n2` in `0.25s`); **1/7 fail**: `tool_restriction` (`shell_tool_enabled`) because `codex exec --sandbox read-only` still exposes `exec_command` in `codex_core::tools::router` with no flag to disable shell tools (`0` spawns in `GuardedReviewRunner`) | [codex-cli-o9-receipt.json](sp4-0-receipts/codex-cli-o9-receipt.json) · `sha256:325635e6c306823b06c42cba16dcf419088f1a767e29711889b7ee73a261196e` |
| `claude-code` `2.1.337` · Direct Anthropic (`win32`) | none | **`unknown`** (`not_probed_not_authorized`) | Not probed; isolated via distinct `provider_endpoint_digest` and `account_digest` (`0` spawns in `GuardedReviewRunner`) | Not issued |

## 5. Review-Lens Self-Check (All 11 Lenses)

| Lens | Status | Evidence / Justification |
|---|---|---|
| 1. Crash between two durable steps | `fixed here` | `TemporaryFile(mode="w+b")` uses OS `O_TEMPORARY` unlink-on-close; moving `_capture_popen_root_identity` inside `try:` + `if not cleanup_completed:` in `finally:` guarantees any crash/interrupt before job assignment kills & reaps `proc`; test JSON markers write atomically via `os.replace`. |
| 2. Restore, rollback and migration | `not applicable` | Containment, pre-`Popen` refusal, receipt detail verification, and probe execution are stateless runtime guards; no persistent store/policy/migration schema changed. |
| 3. Old binaries, old data, version fences | `fixed here` | `verify_review_host_receipt` retains `sp4-o9-review-host-receipt-v1` schema enforcement AND rejects legacy uncontained `win32` `deadline_cleanup` receipts (`detail_code="ok"` or `n0`) fail-closed (`UNSUPPORTED`). |
| 4. Every path to the same invariant | `fixed here` | Pre-`Popen` non-`win32` refusal holds across `spawn_bounded_process_observed`, `spawn_bounded_process`, `GuardedReviewRunner` (default AND `_custom_spawn_fn`), and all 3 `probe_o9_hosts` entry points (before CLI version subprocesses); `output_path` gated on `exit_code == 0 and not timed_out` on both runner paths. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Pre-populated anonymous temp file `stdin` removes Python 3.11 synchronous pipe-buffer hang and Python 3.14 writer-thread `BufferedWriter` close deadlock; `_WIN32_CREATE_SUSPENDED` eliminates pre-assignment race; `_close_win32_job` drains within `2.0s`. |
| 6. Authority, identity and scope | `fixed here` | `_snapshot_job_identities` / `_close_win32_job` verify `IsProcessInJob(handle, job)` on the held open handle before reading `GetProcessTimes` or signaling; `collect_descendant_identities` verifies `InheritedFromUniqueProcessId` (or `IsProcessInJob`); `_process_tree` terminates strictly via `TerminateJobObject`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | Non-`win32` (`job_containment_unavailable`), pre-resume job/resume failure, `job_drain_incomplete`, `exit_code is None`, `exit_code != 0`, legacy `"ok"`/`n0` `deadline_cleanup` detail, and empty Claude `result` all fail closed. |
| 8. What actually left, and to whom | `holds` | Non-`win32` exits before `Popen` / CLI discovery; `TemporaryFile` uses `TMP/TEMP/TMPDIR` (`scratch_dir`) when present; receipts carry only canonical placeholders (`M1`), opaque `detail_code`, and digests with zero tokens, home paths, or PIDs. |
| 9. The world outside the daemon | `fixed here` | `win_job` omits `BREAKAWAY_OK` / `SILENT_BREAKAWAY_OK` and is assigned while `proc` is `CREATE_SUSPENDED` (covering child/grandchild processes without breakaway; out-of-job OS brokers/kernel escapes noted in scope); non-`win32` fails closed before launching target binaries. |
| 10. Evidence and oracles | `fixed here` | Dual-timeline RED (`33f017f` + `2ff08d6` Py 3.14 & Py 3.11), GREEN (`23 passed` on Py 3.14.3 and Py 3.11.9), `11/11` isolated mutants killed (covering every F1–F6 guard), live grandchild verification before `OSError`, and non-empty Claude restriction response verification. |
| 11. The document agrees with itself | `holds` | `CODE_SHA` (`6297b56`), `build_digest`, line counts (`<= 600` in `src/`), file hashes, `23 passed`, `11/11` mutants, receipt digests, placeholder scoping, and `2026-12-05` supersession note all match observed outputs and JSON files. |
