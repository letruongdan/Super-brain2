# SP4 Remediation Stream A (F01-F03 + Step 1 Prelaunch Gate)

Branch: `swarm-sp4-stream-a-1bebd25c`
Base seal: unified v5 oracle reseal (`1c97f1db4605e9cd3574ae6affbefcc5daffb87f`, digest `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`, 310 files).

## Scope & Modified Files

- `src/superbrain/composition/_daemon_handoff_factory.py`
- `src/superbrain/adapters/harness/_receipt_verify.py`
- `src/superbrain/adapters/harness/host_version.py`
- `src/superbrain/adapters/os/host_probe.py`
- `src/superbrain/adapters/harness/review_profile.py`
- `src/superbrain/adapters/harness/_profile_binding.py`
- `src/superbrain/adapters/harness/_profile_config_checks.py`
- `src/superbrain/ports/skill_review.py`

Zero edits to `tests/`, `pyproject.toml`, `.verification/task9-seal.json`, `graphify-out/`, `docs/notes/2026-12-10-sp4-remediation-ledger.md`, `SkillService` wiring (Stream C), `_strict_json.py` (Stream E), or `prepare_daemon_review_worker_run`/`finish_daemon_review_worker_run` signatures (Stream B). Every file in `src/**/*.py` remains `<= 600` LOC.

---

## F01: Default Daemon O9 Resolver & `AuthorizedProfileBinding`

### 1. Invariant
Default daemon composition must derive every runtime executable token, configuration input, account token digest, and `AuthorizedProfileBinding` exclusively from verified O9 host-receipt and workspace evidence, failing closed with zero child spawns whenever any receipt, TTL, observer, build-digest, or config-digest check fails.

### 2. Sibling Sweep
- `src/superbrain/composition/_daemon_handoff_factory.py`:
  - `default_review_profile_resolver`: verifies receipt signature, observer channel, accepted build digests, receipt kind (`NATIVE`), TTL, pinned executable (`resolve_pinned_receipt_executable`), version probe against that pinned executable, and concrete `resolve_o9_runtime_command_argv`; returns `None` on any failure.
  - `build_default_skill_review_service`: resolves default profile when `host_receipt` and `current_fingerprint` are both `None`, builds `AuthorizedProfileBinding` via `build_default_o9_profile_binding(resolved_rcpt, resolved_fp)` for the default `GuardedReviewRunner`, and uses `_unverified_profile_fingerprint()` (`"sha256:" + "0" * 64`) when unresolved so MCP fallback accounting does not raise `INVALID_INPUT` during fallback queueing. Checked `command_argv_matcher=match_receipt_command_argv` preserves `accounting_locked` enforcement.
  - `build_default_handoff_domain` and `make_default_handoff_domain_factory`: checked; route through `build_default_skill_review_service` with `probe_host_version=False` on `prepare_task` path so read/preflight paths do not spawn subprocess probes.
  - `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`: checked; all share `build_default_skill_review_service` and pass `accepted_build_digests` consistently.
- `src/superbrain/adapters/harness/_receipt_verify.py`:
  - `resolve_pinned_receipt_executable`, `resolve_o9_runtime_command_argv`, `build_default_o9_profile_binding`: resolve only approved placeholders (`<USER_HOME>/...`, `<REPO_ROOT>/...`, `<REPO_VENV_PYTHON>`, `<ISOLATED_SETTINGS_JSON>`, `<EMPTY_MCP_JSON>`), validate `~/.claude/settings.json` with `derive_profile_config_digest`, and seal `AuthorizedProfileBinding` to `resolved_rcpt` + `resolved_fp`.
- `src/superbrain/application/_skill_review_context.py` / `src/superbrain/application/_skill_review_mcp.py` (Stream B scope, cross-checked):
  - Verified `_unverified_profile_fingerprint()` `"sha256:" + "0" * 64` fallback matches Stream B `#584` without modifying Stream B files on Stream A's branch.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between durable steps | holds | Profile resolution, `AuthorizedProfileBinding` construction, and pre-spawn verification occur in memory before any review-window settlement or subprocess launch; crashes leave queued window state recoverable without orphaned launches. |
| 2. Version, lease, or epoch drift | holds | `default_review_profile_resolver` enforces receipt TTL (`now`), accepted build digests, and host version match before `build_default_skill_review_service` constructs a runner binding, and `GuardedReviewRunner` re-verifies receipt TTL and binding at spawn time. |
| 3. Sibling read or write | fixed here | Aligned all daemon factory entry points (`build_default_skill_review_service`, `build_default_handoff_domain`, `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`) onto the same verified O9 resolver and `AuthorizedProfileBinding` path. |
| 4. Every path to the same invariant | fixed here | Previously `build_default_skill_review_service` did not construct `AuthorizedProfileBinding` when using default `GuardedReviewRunner` and tripped on `_unverified_profile_fingerprint()` when unresolved; now both the default daemon path and explicit profile path enforce identical binding checks. |
| 5. What an untrusted input can name | fixed here | Concrete argv and isolated settings generation reject unapproved template tokens, symlinked paths, mismatched `account_digest`, and drifted `config_digest` in `resolve_o9_runtime_command_argv` and `_receipt_verify.py`. |
| 6. Authority and scope | holds | Requires `ReviewReceiptKind.NATIVE`, registered `DEFAULT_OBSERVER_CHANNEL_ID`, and `review_accepted_build_digests.json` membership; fixture receipts and unaccepted builds resolve to `None` with `0` spawns. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing receipt, fixture receipt, expired TTL, mismatched account/config, unaccepted build digest, or invalid binding return `None` / refuse with `0` child spawns. |
| 8. What left and to whom | holds | Isolated `settings.json` / empty MCP config only materialize the verified O9 profile configuration scoped to the runner's isolated home inside `scratch_dir`; daemon credentials are never passed through fallback resolution. |
| 9. Resource lifecycle and partial cleanup | holds | Failure in resolver or `build_default_o9_profile_binding` releases no external handles and leaves zero spawned child processes. |
| 10. Evidence and oracles | fixed here | Verified against `tests/integration/test_sp4_remed_a_o9_daemon.py` F01 positive and negative twins plus isolated F01 mutant kill (`profile_binding=None` -> `rc=1`). |
| 11. Self-consistency | holds | Receipt command template, resolved argv, `AuthorizedProfileBinding`, and `GuardedReviewRunner` all derive digests using `derive_profile_config_digest` and canonical JSON without conflicting defaults. |

---

## F02: Pinned Executable Version Probe & Isolated Subprocess

### 1. Invariant
Host version probing for a resolved review profile must execute only the pinned regular executable from the verified command tuple inside an isolated, deadline-bounded subprocess environment and working directory that inherits no daemon credentials or user-profile directories.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/host_version.py`:
  - `probe_installed_host_version(..., executable_path: Path | None = None)`: when `executable_path` is provided, checks `is_pinned_regular_file(executable_path)` and probes only that executable directly via `run_host_version_command`, never falling back to `PATH` lookup or Appx discovery.
  - `probe_observed_host_versions`: checked; enumerates ambient host binaries when no pinned executable exists (`executable_path=None`), delegating each command execution to `run_host_version_command`.
- `src/superbrain/adapters/os/host_probe.py`:
  - `run_host_version_command`: enforces positive finite `timeout_s`, validates `_is_pinned_regular_exe(exe)` across file and ancestor directories (no symlinks/reparse points), creates a `TemporaryDirectory(prefix="sp4-ver-probe-")` with isolated `cwd`, `scratch`, and `home` (`APPDATA`, `LOCALAPPDATA`, `USERPROFILE`, `HOME`, `XDG_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `TMP`, `TEMP`, `TMPDIR`), strips daemon credentials via allowlisted OS runtime variables only, and runs `[str(resolved_exe), "--version"]` with `shell=False` and `encoding="utf-8"`.
  - `find_host_executable` & `probe_windows_codex_appx_version`: checked; used only when `executable_path is None` (ambient host probing), never when `executable_path` is bound from a receipt command.
- `src/superbrain/composition/_daemon_handoff_factory.py`:
  - `default_review_profile_resolver`: inspects `probe_fn` signature for `executable_path` compatibility (preserving legacy `test_sp4_review_input.py` 2-arg test spies) and passes `executable_path=exe_resolved` when supported; skips ambient version probing cleanly when `probe_host_version=False`.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between durable steps | not applicable | `run_host_version_command` and `probe_installed_host_version` are stateless pre-flight reads that write no durable store, ledger, or review window state. |
| 2. Version, lease, or epoch drift | fixed here | Rejects unparseable `--version` output, non-matching versions against receipt probe records, and stale/shadowed executables on `PATH` that differ from the pinned binary. |
| 3. Sibling read or write | fixed here | Both pinned probes (`executable_path` given) and ambient probes (`executable_path=None`) go through `run_host_version_command`'s isolated `TemporaryDirectory` + sanitized environment rather than inheriting daemon env/CWD. |
| 4. Every path to the same invariant | fixed here | Unified credential/profile env stripping and isolated temp `cwd`/`scratch`/`home` inside `run_host_version_command` so no version probe caller can leak daemon `SUPERBRAIN_*`, `ANTHROPIC_*`, `OPENAI_*`, `APPDATA`, `LOCALAPPDATA`, or daemon CWD. |
| 5. What an untrusted input can name | fixed here | Rejects symlinked/reparse executables or ancestor directories via `_is_pinned_regular_exe`, validates finite positive `timeout_s`, and parses only strict single-line `OPAQUE_ID_RE` version tokens via `_parse_version_line`. |
| 6. Authority and scope | holds | Subprocess probe cannot fall back to shadowed `PATH` entries or Appx packages once `executable_path` is specified, preventing an unprivileged `PATH` binary from impersonating the pinned executable. |
| 7. Fail closed at limits and on the unknown | fixed here | Returns `None` on non-zero exit code, timeout, unreadable/unparseable `--version` output, `OSError`, symlinked paths, or missing version evidence. |
| 8. What left and to whom | fixed here | Only allowlisted OS runtime variables (`SYSTEMROOT`, `WINDIR`, `COMSPEC`, `PATHEXT`, `OS`, `NUMBER_OF_PROCESSORS`, `PROCESSOR_ARCHITECTURE`, minimal system `PATH` fallback if needed) plus isolated temp dirs leave the daemon into the probe process. |
| 9. Resource lifecycle and partial cleanup | fixed here | `TemporaryDirectory(prefix="sp4-ver-probe-")` cleans up its temporary `cwd`, `scratch`, and `home` directories deterministically via `with` context exit even on timeout or `OSError`. |
| 10. Evidence and oracles | fixed here | Verified against `test_f02_side_by_side_executables_probe_pinned_exe_and_isolate_env_and_cwd`, `test_f02_rejects_mismatched_version_or_missing_probe_evidence` (3 cases), and isolated F02 mutant kill (`executable_path` bypass -> `rc=1`). |
| 11. Self-consistency | holds | Legacy `test_sp4_review_input.py` 2-arg probe spy contract and Stream A pinned `executable_path` probing both dispatch through the single `default_review_profile_resolver` callsite cleanly. |

---

## F03 & Step 1: Physical Invocation-Owned `input_dir` Binding & `prelaunch_gate`

### 1. Invariant
`GuardedReviewRunner` must physically bind `input_dir` to an unaliased, invocation-owned sibling directory inside `scratch_dir.parent` that is disjoint from `scratch_dir`, verify its physical identity continuously until child launch, and atomically evaluate `prelaunch_gate` immediately prior to process creation.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/review_profile.py`:
  - `GuardedReviewRunner.run` and `_run_inside_pinned_scratch`: checks `validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir)` before scratch locking, pins `request.input_dir` via `pin_non_symlink_dir_in_stack` (preserving `open_pinned_scratch_dir` `open_calls == 1` invariant), re-verifies `verify_pinned_input_dir_identity(...)` before and inside `_invoke_spawn` right before `prelaunch_gate()` + spawn, passes `expected_input_dir=pinned_input` to `pin_and_verify_profile_for_spawn`, and runs `cwd=pinned_input`. Supports monkeypatching `pin_and_verify_profile_for_spawn` on either `review_profile` or `_profile_binding`.
- `src/superbrain/adapters/harness/_profile_config_checks.py`:
  - `validate_invocation_input_dir_scope` & `verify_pinned_input_dir_identity`: reject symlinks/reparse points, `input_dir == scratch_dir` or ancestor/descendant overlap, out-of-scope directories outside `scratch_dir.parent`, or directory identity swaps between pre-check and launch.
- `src/superbrain/adapters/harness/_profile_binding.py`:
  - `pin_and_verify_profile_for_spawn`: accepts `expected_input_dir` and verifies `expected_input_dir` matches the pinned input identity both before and after acquiring file locks.
- `src/superbrain/ports/skill_review.py`:
  - `ReviewRunRequest`: adds optional `prelaunch_gate: Callable[[], bool] | None = None` validated via `callable(...)` in `__post_init__`, preserving backward compatibility for all callers.
- `src/superbrain/application/_skill_review_exec.py` & `src/superbrain/adapters/harness/_scratch_pin.py`: checked; `_skill_review_exec.py` stages `input_dir` as `run_root / "input"` alongside `run_root / "scratch"` under `review_workspace_root`, satisfying `validate_invocation_input_dir_scope` for both daemon worker execution and direct `GuardedReviewRunner` calls.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between durable steps | holds | Pre-launch `input_dir` verification and `prelaunch_gate()` run strictly before process spawn; refusal returns `ReviewRunResult(spawned=False, ...)` with zero child launches and no partial output promotion. |
| 2. Version, lease, or epoch drift | fixed here | `prelaunch_gate` executes atomically inside the lock-protected `_invoke_spawn` window right after final `verify_pinned_input_dir_identity` and immediately before `spawn_bounded_process_observed`, letting Stream B enforce lease/fence validity at launch. |
| 3. Sibling read or write | fixed here | Both `GuardedReviewRunner` direct calls (`_custom_spawn_fn` and default `spawn_bounded_process_observed`) and daemon `execute_op` runs pass through the same `validate_invocation_input_dir_scope`, `pin_non_symlink_dir_in_stack`, `verify_pinned_input_dir_identity`, and `pin_and_verify_profile_for_spawn` pipeline. |
| 4. Every path to the same invariant | fixed here | Checked `review_profile.py` (pre-lock, inside pinned scratch, and inside `_invoke_spawn`) and `_profile_binding.py` (`pin_and_verify_profile_for_spawn` pre-lock and post-lock), closing swap windows across direct and monkeypatched runners. |
| 5. What an untrusted input can name | fixed here | `validate_invocation_input_dir_scope`, `pin_non_symlink_dir_in_stack`, and `verify_pinned_input_dir_identity` reject symlinks, Win32 junctions/reparse points, `input_dir == scratch_dir` overlaps, parent escapes, and non-matching directory handles. |
| 6. Authority and scope | fixed here | Enforces physical ownership inside `scratch_dir.parent` disjoint from `scratch_dir` on every `ReviewRunRequest`, preventing a caller from pointing review execution at arbitrary repository or host directories. |
| 7. Fail closed at limits and on the unknown | fixed here | Unpinned/swapped `input_dir` returns `ReviewRunResult(spawned=False, fallback_reason="unsafe_input_dir")` and blocked `prelaunch_gate` returns `fallback_reason="prelaunch_gate_blocked"` with `0` spawns; non-callable `prelaunch_gate` raises `BrainError(INVALID_INPUT)`. |
| 8. What left and to whom | holds | Child process `cwd` is bound strictly to `pinned_input`, never to daemon CWD, `scratch_dir`, or arbitrary workspace paths. |
| 9. Resource lifecycle and partial cleanup | holds | `input_stack = contextlib.ExitStack()` deterministically closes pinned directory handles on every early refusal, gate block, or exception path without perturbing `open_pinned_scratch_dir` (`open_calls == 1`). |
| 10. Evidence and oracles | fixed here | Verified against `test_f03_guarded_runner_and_execute_op_enforce_input_dir_ownership`, existing O9 suite (`test_sp4_review_host_profile.py`), and isolated F03 mutant kill (`validate_invocation_input_dir_scope` bypass -> `rc=1`). |
| 11. Self-consistency | holds | `ReviewRunRequest` preserves default `prelaunch_gate=None`, keeping `ReviewRunnerPort.run(...)` backward-compatible across all existing callers and test doubles. |

---

## Verification Receipts

- **v5 Oracle Seal Check (`test_lock.py check` vs `sp4-remediation-test-seal.v5.json` / `sha256:b95680e71dfb488db5c4e1a230013182c63b8e5d8c340dca541c1069f00db784`):** `{"ok": true, "files": 310}` before and after verification.
- **Static & Hygiene Gates:**
  - `ruff check src/` -> `All checks passed!`
  - `mypy --strict src/` -> `Success: no issues found in 361 source files`
  - `lint-imports` -> `Contracts: 2 kept, 0 broken.` (`361` files analyzed)
  - `src/**/*.py` `> 600` LOC check -> `[]` (all files `<= 600` LOC)
- **Dual-Python Suite Results on Stream A Branch:**
  - `tests/integration/test_sp4_review_host_profile.py`:
    - Python `3.14.3` (uncontended): **`126 passed in 172.34s`**
    - Python `3.11.9`: **`126 passed`**
  - `tests/integration/test_sp4_review_input.py -k sp4_2_stage2_profile_resolver`:
    - Python `3.14.3`: **`1 passed in 2.00s`**
    - Python `3.11.9`: **`1 passed in 1.73s`**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` standalone on Stream A branch: `6 passed, 6 failed` — all F01 positive/binding, F02, F03, and Step 1 tests pass; the 6 parametrized `test_f01_default_daemon_wiring_rejects_invalid_profiles_with_zero_spawns` cases verify `outcome.spawned is False` and `0` spawns and stop at `L335` (`"skill_review_pending" in degraded_codes`), which depends on Stream B `#584` (`_skill_review_mcp.py`).
- **Combined A + B Verification (isolated `$TEMP/sp4-a-ab-verify` combining Stream A `src/` with Stream B uncommitted `src/` `#584`, `PYTHONDONTWRITEBYTECODE=1`):**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.14.3`: **`12 passed in 20.27s`** (`rc=0`)
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.11.9`: **`12 passed in 20.34s`** (`rc=0`)
- **Isolated Single-Fault Behavioral Mutants (temp copies of `src/`, `PYTHONDONTWRITEBYTECODE=1`):**
  1. `m1_f01_drop_profile_binding` (`_daemon_handoff_factory.py`: `profile_binding=binding,` -> `profile_binding=None,`): killed (`rc=1`, `6.00s`) by `test_f01_default_daemon_wiring_spawns_once_for_valid_openrouter_profile` (`reason_code='unverified_profile_binding'`).
  2. `m2_f02_ignore_executable_path` (`host_version.py`: `if executable_path is not None:` -> `if False and executable_path is not None:`): killed (`rc=1`, `6.10s`) by `test_f02_side_by_side_executables_probe_pinned_exe_and_isolate_env_and_cwd` (`shadowed PATH entry caused pinned executable probe to fail`).
  3. `m3_f03_bypass_input_scope` (`review_profile.py`: `if validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir) is None:` -> `if False:`): killed (`rc=1`, `5.09s`) by `test_f03_guarded_runner_and_execute_op_enforce_input_dir_ownership` (`assert (True is False)` on `out_res.spawned`).
