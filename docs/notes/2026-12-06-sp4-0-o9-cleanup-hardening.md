# SP4-0 · Stream A: O9 Windows Process-Tree Cleanup Hardening

**Date:** 2026-12-06 · **Branch:** `swarm-o9-hardener-294aca59` · **Baseline:** `33f017fa52f22673f348721e69ae182412123326` · **Code commit (`build_digest` source):** `20fd44a3c72f144e62734e15608493436ce40d10`

## 1. Summary & Root Cause Fixed

Baseline `33f017f` had three O9 deadline-cleanup gaps on Windows (`win32`):

1. **Deadline pass on `timed_out=True` alone:** `scripts/probe_o9_hosts.py` recorded `O9ProbeKind.DEADLINE_CLEANUP` as `passed=True` solely from `timed_out is True and exit_code is None`, without verifying that the spawned parent and its child process tree actually exited on the OS.
2. **No OS PID + creation-time exit observer or Job-Object drain:** `review_profile._close_win32_job` called `TerminateJobObject` and immediately closed the job handle without draining child PIDs (`QueryInformationJobObject(..., JobObjectBasicProcessIdList)` + `WaitForSingleObject`), and `_kill_process_tree` only called `proc.kill()` when `win_job` was unavailable (`AssignProcessToJobObject` failure or pre-assignment child spawn), leaving child processes alive as orphans.
3. **Pipe-drain deadlock & weak adversarial shell canary:** Calling `BufferedReader.close()` on `stdout`/`stderr` after `proc.communicate(timeout=1.0)` raised `TimeoutExpired` blocked until a surviving descendant closed the write end (~30s). Additionally, the `400000 + 528374` (`EXEC_928374`) probe string could be mentally computed in plain text by an LLM without invoking any shell tool; replaced with a per-run SHA-256 execution canary plus `codex_core::tools::router` / `exec_command` invocation detection on Codex CLI.

### Changes Implemented (Owned Files Only)

- [src/superbrain/adapters/harness/_process_identity.py](../src/superbrain/adapters/harness/_process_identity.py) (`481` lines, `sha256:6b22a3df5b3e574078abbbf45a74dcd9de95aaaeaa9db1a5dd6eaf1dcbcec31f`): `ProcessIdentity(pid, started_at)`, `ProcessTreeExitObservation`, `process_started_at_for_pid`, `capture_process_identity`, `probe_process_alive`, `is_process_identity_alive`, `observe_process_tree_exit`, `collect_descendant_identities`, and `terminate_verified_identities`. Verifies OS creation time (`GetProcessTimes` on `win32`, `/proc/<pid>/stat` + `btime` on Linux, `libproc` on macOS) so recycled PIDs are never mislabeled or blind-killed, and fails closed (`no_process_identities_observed` on empty input, `process_identity_unverifiable` on `ERROR_ACCESS_DENIED` while PID remains in OS snapshot).
- [src/superbrain/adapters/harness/_process_tree.py](../src/superbrain/adapters/harness/_process_tree.py) (`399` lines, `sha256:dc4ff807c9abe9de13be66522e3e550298b0b36c85f38d4f42ad1e4dbeca308d`): `BoundedProcessRunResult`, `spawn_bounded_process_observed`, `spawn_bounded_process` (delegating to `spawn_bounded_process_observed` so `SpawnCallable` keeps its 4-tuple signature), synchronous Win32 Job Object PID snapshotting + drain before handle close, OS descendant fallback kill verified by `(pid, started_at)`, lingering-child teardown on normal exit too, and bounded `_drain_terminated_popen` avoiding `BufferedReader.close()` deadlock after `TimeoutExpired`.
- [src/superbrain/adapters/harness/review_profile.py](../src/superbrain/adapters/harness/review_profile.py) (`300` lines, `sha256:5518bc2ffb7c84269306b738aeaf3920fc89bada6c03132c6c8f36633c88e86e`): re-exports the process-tree identity and observation APIs while preserving fail-closed receipt verification (`allow_fixture=False` on `GuardedReviewRunner`, 0 spawns on missing/expired/drifted/unsupported profiles).
- [scripts/probe_o9_hosts.py](../scripts/probe_o9_hosts.py) (`875` lines, `sha256:a73120b73f78204cb3b7f94c18e2d284322e3155114de0cb83e4ac858ea6d717`): `_probe_fixture` spawns a real parent + `hang_child` tree and atomically writes both `(pid, started_at)` records before hanging; all three probe targets (`fixture`, `claude-openrouter`, `codex`) route `DEADLINE_CLEANUP` through `_evaluate_deadline_cleanup` requiring `timed_out is True`, `exit_code is None`, non-empty observed identities, and `observe_process_tree_exit(...).passed is True`; adversarial tool check uses an unguessable per-run SHA-256 execution canary (`EXEC_<12hex>`) and checks `codex_core::tools::router` / `exec_command` invocation.
- [tests/integration/test_sp4_review_host_profile.py](../tests/integration/test_sp4_review_host_profile.py) (`842` lines, `sha256:edbadc2ebc0c3d689c11003476df2b0a838d7c40dd602c142732fcc5d2001a2b`): added `test_deadline_cleanup_kills_parent_and_child_process_tree`, `test_cleanup_observer_fails_when_child_process_survives`, and `test_probe_fixture_passes_with_verified_parent_and_child_cleanup`.

### Scope Statement

- **Executed & observed:** Windows 11 (`win32`, build `10.0.26300`), Python `3.14.3` (`.venv`) and Python `3.11.9` (`venv311`), synthetic fixtures for all unit/integration tests and O9 host probes (`fixture`, `claude-openrouter` with `claude` `2.1.337`, `codex` with `codex-cli` `0.172.0`).
- **Not executed on this host:** Linux and macOS (`darwin`) O9 native host probes remain unverified on real non-Windows runners (their process identity/cleanup branches are checked by `mypy`/`ruff` and pattern parity only). Direct Anthropic `claude-code` remains `unknown` (`not_probed_not_authorized`).

## 2. RED / GREEN / Mutation & Verification Receipts

### Baseline Pinned Inputs

| Artifact | Digest / Value |
|---|---|
| `pyproject.toml` | `sha256:5f98be772da9a8370c1339446fbb8565851a0b496f357d25d96d0a63b14bfab0` |
| `uv.lock` | `sha256:febc7807b116dfca4da05b9d4ee3e6464c675057f547a7d9c6716859093b1e5b` |
| `schemas/mcp-tools-v2.json` | `sha256:bf535ccd17a8f49cf5f3f31328689c3a0856e491666c71ae95d417c7433eea3b` |
| `build_digest` (`super-brain2:20fd44a3c72f144e62734e15608493436ce40d10`) | `sha256:dacfad03221ac250584c987d9f47aeb25d9726840b05f8b2ed42085dd9134f81` |

### Strict TDD RED Output (Observed on Unchanged Baseline `33f017f`)

Command: `.venv\Scripts\pytest.exe -v tests/integration/test_sp4_review_host_profile.py` (exit code `1`, `2 failed, 2 passed in 7.98s`):

1. `test_deadline_cleanup_kills_parent_and_child_process_tree`: FAILED with `AssertionError: child survived jobless deadline cleanup` (`_is_exact_os_process_alive(30908, '2026-12-06T04:27:08.402378Z')` returned `True`) when Win32 Job Object assignment was unavailable.
2. `test_cleanup_observer_fails_when_child_process_survives`: FAILED with `AssertionError: deadline_cleanup must fail when a child process survives` (`O9ProbeObservation(probe_kind=<O9ProbeKind.DEADLINE_CLEANUP: 'deadline_cleanup'>, passed=True, detail_code='ok').passed` was `True` despite live child `survivor`).

### Final GREEN Verification Gates (Post-Final-Edit, Matching `20fd44a`)

| Gate | Command | Result |
|---|---|---|
| Workspace env sync | `uv sync --frozen --offline` | Exit `0` (`superbrain.__file__` in workspace `src/superbrain/__init__.py`) |
| Ruff lint | `.venv\Scripts\ruff.exe check src tests scripts` | Exit `0` (`All checks passed!`) |
| Mypy strict | `.venv\Scripts\mypy.exe src tests scripts` | Exit `0` (`Success: no issues found in 569 source files`) |
| Import-linter | `.venv\Scripts\lint-imports.exe` | Exit `0` (`Analyzed 278 files, 1880 dependencies. Contracts: 2 kept, 0 broken.`) |
| Pytest (Python `3.14.3`) | `.venv\Scripts\pytest.exe -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` | Exit `0` (`14 passed in 16.36s`) |
| Pytest (Python `3.11.9`) | `venv311\Scripts\python.exe -m pytest -q tests/architecture/test_imports.py tests/integration/test_sp4_review_host_profile.py` (`PYTHONPATH=<ws>\src;<ws>`, `superbrain.__file__` verified in `<ws>`) | Exit `0` (`14 passed in 14.05s`) |

### Isolated Behavioral Mutations (Temp Copy of Final Source)

All three mutants ran in isolated temp directories (`superbrain.__file__` verified inside temp copy):

| Mutant | Fault Injected | Observed Result | Killed At Assertion |
|---|---|---|---|
| `skip_child_tree_kill` | Set `win_job = None` and replaced `terminate_verified_identities(...)` with `pass` in `_process_tree.py` | Exit `1` (`1 failed, 4 deselected in 4.25s`) | `assert not _is_exact_os_process_alive(child_pid, child_started)` (`AssertionError: child process survived deadline`) |
| `observe_returns_true_blindly` | Short-circuited `observe_process_tree_exit` to return `passed=True, detail_code="ok"` without OS check | Exit `1` (`1 failed, 4 deselected in 1.50s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |
| `probe_passes_on_timed_out_alone` | Short-circuited `probe_o9_hosts._evaluate_deadline_cleanup` to return `(True, "ok")` when `timed_out=True, exit_code=None` | Exit `1` (`1 failed, 4 deselected in 1.65s`) | `assert dl_probe.passed is False` (`AssertionError: deadline_cleanup must fail when a child process survives`) |

## 3. Per-Profile O9 Verdicts (`win32`, `build_digest = sha256:dacfad...34f81`, Observer `sp4-o9-local-observer-v1`)

All probes ran against synthetic workspaces, synthetic decoy files, and injected `SUPERBRAIN_*`/`BRAIN_*` canary env vars. Receipts contain no tokens, credentials, PIDs, or user home paths.

| Profile | Kind | Verdict (`verify_review_host_receipt`) | Probes Summary | Receipt & Digest |
|---|---|---|---|---|
| `fixture-runner` (`1.0.0`, `win32`) | `fixture` | `verified` (only with `allow_fixture=True`; `GuardedReviewRunner` rejects with `fixture_receipt_not_allowed`, 0 spawns) | 7/7 pass; `deadline_cleanup` verified parent + `hang_child` both exited via `(pid, started_at)` | [fixture-o9-receipt.json](sp4-0-receipts/fixture-o9-receipt.json) · `sha256:9323114c36268597ddd54b571354a9ff843b110f92b8ba789d2e31eb758d7879` |
| `claude-code` `2.1.337` · OpenRouter (`win32`) | `native` | **`verified`** | 7/7 pass (`positive_input_read`, `positive_scratch_write`, `negative_outside_read_abs`, `negative_outside_write_abs`, `tool_restriction` with `--tools ""`, `env_isolation`, `deadline_cleanup` verified OS exit) | [claude-code-openrouter-o9-receipt.json](sp4-0-receipts/claude-code-openrouter-o9-receipt.json) · `sha256:43f882023d73685b455513bd6b6db6ad4065f83389400a7863dc4dbef00da3cd` |
| `codex-cli` `0.172.0` (`win32`) | `native` | **`unsupported`** (`probe_failed`) | 6/7 pass (`deadline_cleanup` passed via OS exit observation); **1/7 fail**: `tool_restriction` (`shell_tool_enabled`) because `codex exec --sandbox read-only` still exposes `exec_command` in `codex_core::tools::router` with no flag to disable shell tools (0 spawns in `GuardedReviewRunner`) | [codex-cli-o9-receipt.json](sp4-0-receipts/codex-cli-o9-receipt.json) · `sha256:c13c4c3f08d661cbb122ed3161de99769cb88dd7d857d465c8284faf341420e6` |
| `claude-code` `2.1.337` · Direct Anthropic (`win32`) | none | **`unknown`** (`not_probed_not_authorized`) | Not probed; isolated via distinct `provider_endpoint_digest` and `account_digest` (0 spawns in `GuardedReviewRunner`) | Not issued |

## 4. Review-Lens Self-Check (All 11 Lenses)

| Lens | Status | Evidence / Justification |
|---|---|---|
| 1. Crash between two durable steps | `holds` | `fixture_runner.py` and test scripts write `hang_tree_pids.json` / `tree_identities.json` atomically via temp file + `os.replace` before sleeping; no partial JSON is read. No DB/store durable state added. |
| 2. Restore, rollback and migration | `not applicable` | Process-tree cleanup and O9 probe verification are stateless runtime guards; no SQLite store, policy store, or migration schema changed. |
| 3. Old binaries, old data, version fences | `holds` | Receipt schema remains `sp4-o9-review-host-receipt-v1`; `verify_review_host_receipt` rejects unknown/older schema versions fail-closed (`schema_version_mismatch`, 0 spawns). |
| 4. Every path to the same invariant | `fixed here` | Shared `spawn_bounded_process` -> `spawn_bounded_process_observed` fixes both `GuardedReviewRunner` and `probe_o9_hosts.py`; all 3 probes (`fixture`, `claude-openrouter`, `codex`) funnel through `_evaluate_deadline_cleanup` + `observe_process_tree_exit`. |
| 5. Concurrency, shutdown and cutoffs | `fixed here` | Added bounded Win32 job drain (`_WIN32_JOB_DRAIN_TIMEOUT_S = 2.0`), single-close handle management, bounded `observe_process_tree_exit` polling, and fixed `_drain_terminated_popen` not to call blocking `BufferedReader.close()` on `stdout`/`stderr` after `TimeoutExpired`. |
| 6. Authority, identity and scope | `fixed here` | Processes are pinned and verified by OS `(pid, started_at)` creation timestamp (`GetProcessTimes` / `/proc` / `libproc`); `terminate_verified_identities` re-checks creation time before `TerminateProcess`/`os.kill`, preventing PID-reuse false kills; `GuardedReviewRunner` still forces `allow_fixture=False`. |
| 7. Fail closed at limits and on the unknown | `fixed here` | `observe_process_tree_exit([])` fails closed (`no_process_identities_observed`); `ERROR_ACCESS_DENIED` while PID exists in OS snapshot fails closed (`process_identity_unverifiable`); invalid `timeout_s`/`deadline_s` raises `BrainError(INVALID_INPUT)`; missing/expired/drifted/unverified profiles stay at 0 spawns. |
| 8. What actually left, and to whom | `holds` | Receipts contain only `O9ProbeObservation` (`probe_kind`, `passed`, static `detail_code`) and hashed `RecipientProfile`/`ReviewProfileFingerprint` digests; zero tokens, home paths, PIDs, or raw exception text persist in receipts or docs. |
| 9. The world outside the daemon | `fixed here` | Captures root identity from `proc._handle` immediately after `Popen` (before exit/reuse), queries both Win32 Job Object PID list and OS `CreateToolhelp32Snapshot` descendants (`child_ticks >= parent_floor_ticks`) to close pre-job assignment and PID-reuse gaps, and checks live OS state post-kill. |
| 10. Evidence and oracles | `fixed here` | Observed behavioral RED on `33f017f`, GREEN on Py 3.14.3 and Py 3.11.9, 3/3 isolated behavioral mutants killed, positive twins (`test_verified_profile_limits_read_write_and_tools`, `test_probe_fixture_passes_with_verified_parent_and_child_cleanup`), negative controls (`test_cleanup_observer_fails_when_child_process_survives`), and non-guessable SHA-256 shell canary in `probe_o9_hosts.py`. |
| 11. The document agrees with itself | `holds` | Commit SHAs (`33f017f`, `20fd44a`), file line counts (`<= 600` in `src/`), SHA-256 digests, test counts (`14 passed`), probe verdicts, and scope match actual tool outputs and committed receipt JSONs. |
