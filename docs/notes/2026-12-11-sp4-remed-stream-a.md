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
  - `build_default_skill_review_service`: resolves default profile when `host_receipt` and `current_fingerprint` are both `None`, builds `AuthorizedProfileBinding` via `build_default_o9_profile_binding(resolved_rcpt, resolved_fp)` for the default `GuardedReviewRunner`, and uses `_unverified_profile_fingerprint()` (`"sha256:" + "0" * 64`) when unresolved so MCP fallback accounting does not raise `INVALID_INPUT` during fallback queueing; sets `command_argv_matcher=match_receipt_command_argv` to preserve `accounting_locked` enforcement across restore/replay paths.
  - `build_default_handoff_domain` and `make_default_handoff_domain_factory`: checked; route through `build_default_skill_review_service` with `probe_host_version=False` on `prepare_task` so preflight paths do not spawn subprocess probes.
  - `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`: checked; all share `build_default_skill_review_service` and pass `accepted_build_digests` consistently.
- `src/superbrain/adapters/harness/_receipt_verify.py`:
  - `resolve_pinned_receipt_executable`, `resolve_o9_runtime_command_argv`, `build_default_o9_profile_binding`: resolve only approved placeholders (`<USER_HOME>/...`, `<REPO_ROOT>/...`, `<REPO_VENV_PYTHON>`, `<ISOLATED_SETTINGS_JSON>`, `<EMPTY_MCP_JSON>`), validate `~/.claude/settings.json` with `derive_profile_config_digest`, and seal `AuthorizedProfileBinding` to `resolved_rcpt` + `resolved_fp`.
- `src/superbrain/application/_skill_review_context.py` & `src/superbrain/application/_skill_review_mcp.py` (Stream B scope, cross-checked):
  - Verified `_unverified_profile_fingerprint()` `"sha256:" + "0" * 64` fallback matches Stream B `#584` without modifying Stream B files on Stream A's branch.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Profile resolution, `AuthorizedProfileBinding` construction, and receipt/config checks run in memory before any review-window settlement or child spawn; crashes leave queued window state recoverable on disk without partial launches. |
| 2. Restore, rollback and migration rewind state | holds | Policy store `restore_policy` accounting-lock enforcement stays intact via `command_argv_matcher=match_receipt_command_argv` (`_daemon_handoff_factory.py:281`); if on-disk `review_host_receipt.json` or `~/.claude/settings.json` fails verification after main-store restore, `default_review_profile_resolver` resolves to `None` rather than minting an unverified profile or unwinding policy accounting locks. |
| 3. Old binaries, old data, version fences | holds | `_receipt_verify.py` verifies `REVIEW_HOST_RECEIPT_SCHEMA_VERSION` and canonical JSON fields on retained `review_host_receipt.json` files without altering stored schemas; `build_default_skill_review_service` preserves explicit `host_receipt` / `current_fingerprint` caller arguments and legacy 2-arg `probe_installed_host_version` test doubles. |
| 4. Every path to the same invariant | fixed here | Aligned all daemon entry points (`build_default_skill_review_service`, `build_default_handoff_domain`, `make_default_handoff_domain_factory`, `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`) onto one verified O9 resolver and `AuthorizedProfileBinding` builder. |
| 5. Concurrency, shutdown and cutoffs | holds | Resolver and `build_default_o9_profile_binding` perform only bounded filesystem reads and in-memory digest verification without acquiring cross-thread locks; subprocess staging (`_stage_pinned_regular_file` / `acquire_run_lock`) remains confined to `GuardedReviewRunner` under its run lock and request deadline. |
| 6. Authority, identity and scope | holds | Requires `ReviewReceiptKind.NATIVE`, registered `DEFAULT_OBSERVER_CHANNEL_ID`, `review_accepted_build_digests.json` membership, and matching `account_digest` + `config_digest`; fixture receipts, mismatched tokens/models, and unaccepted builds yield `None` with `0` spawns. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing receipt, fixture receipt, expired TTL, mismatched account/config, unaccepted build digest, or invalid binding return `None` / refuse with `0` child spawns; unresolved fallback passes `_unverified_profile_fingerprint()` (`"sha256:" + "0" * 64`) with `accounting_locked`. |
| 8. What actually left, and to whom | holds | No daemon credentials leave during fallback resolution; isolated `settings.json` / empty MCP config only materialize the verified O9 profile scoped to `scratch_dir` isolated home inside `GuardedReviewRunner`. |
| 9. The world outside the daemon | fixed here | External changes to `review_host_receipt.json`, `review_accepted_build_digests.json`, `~/.claude/settings.json`, symlinked `stage_dir`, or executables between admission and launch are re-verified via `resolve_pinned_receipt_executable`, `resolve_o9_runtime_command_argv`, and `pin_and_verify_profile_for_spawn` (`open_pinned_scratch_dir` + `acquire_run_lock`). |
| 10. Evidence and oracles | fixed here | Verified against `tests/integration/test_sp4_remed_a_o9_daemon.py` F01 positive and 6 negative twins plus isolated F01 mutant kill (`profile_binding=None` -> `rc=1`). |
| 11. The document agrees with itself | holds | Receipt command template, resolved argv, `AuthorizedProfileBinding`, `match_receipt_command_argv`, and `GuardedReviewRunner` all derive digests with `derive_profile_config_digest` and canonical JSON consistently. |

---

## F02: Pinned Executable Version Probe & Isolated Subprocess

### 1. Invariant
Host version probing for a resolved review profile must execute only the pinned regular executable from the verified command tuple inside an isolated, deadline-bounded subprocess environment and working directory that inherits no daemon credentials or user-profile directories.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/host_version.py`:
  - `probe_installed_host_version(..., executable_path: Path | None = None)`: when `executable_path` is provided, checks `is_pinned_regular_file(executable_path)` and probes only that executable directly via `run_host_version_command`, never falling back to `PATH` lookup or Appx discovery.
  - `probe_observed_host_versions`: checked; enumerates ambient host binaries when no pinned executable is supplied (`executable_path=None`), delegating each command execution to `run_host_version_command`.
- `src/superbrain/adapters/os/host_probe.py`:
  - `run_host_version_command`: enforces positive finite `timeout_s`, validates `_is_pinned_regular_exe(exe)` across file and ancestor directories (no symlinks/reparse points), creates a `TemporaryDirectory(prefix="sp4-ver-probe-")` with isolated `cwd`, `scratch`, and `home` (`APPDATA`, `LOCALAPPDATA`, `USERPROFILE`, `HOME`, `XDG_*`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `TMP`, `TEMP`, `TMPDIR`), strips daemon credentials via allowlisted OS runtime variables only, and runs `[str(resolved_exe), "--version"]` with `shell=False` and `encoding="utf-8"`.
  - `find_host_executable` & `probe_windows_codex_appx_version`: checked; used only when `executable_path is None` (ambient host probing), never when `executable_path` is bound from a receipt command.
- `src/superbrain/composition/_daemon_handoff_factory.py`:
  - `default_review_profile_resolver`: inspects `probe_fn` signature for `executable_path` compatibility (preserving legacy `test_sp4_review_input.py` 2-arg probe spies) and passes `executable_path=exe_resolved` when supported; skips ambient version probing cleanly when `probe_host_version=False`.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | `probe_installed_host_version` and `run_host_version_command` are stateless read-only preflight checks that persist no durable store, ledger, or review-window artifacts; a crash leaves disk state unchanged except OS temp cleanup on restart. |
| 2. Restore, rollback and migration rewind state | not applicable | Host version probing reads live local executables in ephemeral temp directories and stores no version/authority/accounting records inside main or policy stores, so store restore/rollback leaves probing invariant. |
| 3. Old binaries, old data, version fences | fixed here | `default_review_profile_resolver` inspects `inspect.signature(probe_fn).parameters` so legacy 2-arg `probe_installed_host_version(harness_id, *, timeout_s=...)` callers/test spies continue to work while pinned `executable_path` probing enforces strict version matching against retained receipt `probes` records. |
| 4. Every path to the same invariant | fixed here | Both pinned probes (`executable_path` set) and ambient probes (`executable_path=None`) route through `run_host_version_command`, guaranteeing identical credential stripping, isolated `cwd`/`home`/`scratch`, and bounded subprocess timeouts. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Enforces finite positive `timeout_s` (`subprocess.run(..., timeout=timeout_s)` with `TemporaryDirectory(prefix="sp4-ver-probe-")` cleanup in `with` exit), runs outside daemon state locks, and runs zero external user callbacks under lock. |
| 6. Authority, identity and scope | fixed here | Binding `executable_path` prevents lower-trust `PATH` entries or Appx aliases from shadowing the pinned receipt binary. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-finite/non-positive `timeout_s`, non-zero return codes, timeouts, `OSError`, symlinked binaries/ancestors, unparseable multi-line/malformed `--version` output (`_parse_version_line`), or missing probe evidence return `None`. |
| 8. What actually left, and to whom | fixed here | Only allowlisted OS runtime env vars (`SYSTEMROOT`, `WINDIR`, `COMSPEC`, `PATHEXT`, `OS`, `NUMBER_OF_PROCESSORS`, `PROCESSOR_ARCHITECTURE`, `PATH` fallback) plus temp-scoped `cwd`/`scratch`/`home` cross into the subprocess; daemon `SUPERBRAIN_*`, `ANTHROPIC_*`, `OPENAI_*`, `APPDATA`, `LOCALAPPDATA`, and daemon CWD are withheld. |
| 9. The world outside the daemon | fixed here | Rejects side-by-side `PATH` shadowing when `executable_path` is set, rejects symlink/reparse/junction path segments via `_is_pinned_regular_exe`, and isolates subprocess CWD/profile dirs from ambient host directories on disk. |
| 10. Evidence and oracles | fixed here | Verified against `test_f02_side_by_side_executables_probe_pinned_exe_and_isolate_env_and_cwd`, `test_f02_rejects_mismatched_version_or_missing_probe_evidence` (3 cases), `test_sp4_review_input.py -k sp4_2_stage2_profile_resolver`, and isolated F02 mutant kill (`executable_path` ignored -> `rc=1`). |
| 11. The document agrees with itself | holds | Pinned executable selection in `_receipt_verify.resolve_pinned_receipt_executable`, version probe binding in `host_version.py`/`host_probe.py`, and resolver signature dispatch in `_daemon_handoff_factory.py` enforce one consistent executable identity contract. |

---

## F03 & Step 1: Physical Invocation-Owned `input_dir` Binding & `prelaunch_gate`

### 1. Invariant
`GuardedReviewRunner` must physically bind `input_dir` to an unaliased, invocation-owned sibling directory inside `scratch_dir.parent` that is disjoint from `scratch_dir`, verify its physical identity continuously until child launch, and atomically evaluate `prelaunch_gate` immediately prior to process creation.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/review_profile.py`:
  - `GuardedReviewRunner.run` and `_run_inside_pinned_scratch`: verifies `validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir)` before scratch locking, pins `request.input_dir` via `pin_non_symlink_dir_in_stack` (preserving `open_pinned_scratch_dir` `open_calls == 1`), re-verifies `verify_pinned_input_dir_identity(...)` before and inside `_invoke_spawn` right before `prelaunch_gate()` + spawn, passes `expected_input_dir=pinned_input` to `pin_and_verify_profile_for_spawn`, and spawns with `cwd=pinned_input`. Dispatches cleanly whether tests monkeypatch `review_profile.pin_and_verify_profile_for_spawn` or `_profile_binding.pin_and_verify_profile_for_spawn`.
- `src/superbrain/adapters/harness/_profile_config_checks.py`:
  - `validate_invocation_input_dir_scope` & `verify_pinned_input_dir_identity`: reject symlinks/reparse points, `input_dir == scratch_dir` or ancestor/descendant overlap, out-of-scope directories outside `scratch_dir.parent`, or directory identity swaps between pre-check and launch.
- `src/superbrain/adapters/harness/_profile_binding.py`:
  - `pin_and_verify_profile_for_spawn`: accepts `expected_input_dir` and checks `expected_input_dir` identity both before and after acquiring file locks; `stage_pinned_regular_file` / file pinning helpers reject symlinked `stage_dir` targets.
- `src/superbrain/ports/skill_review.py`:
  - `ReviewRunRequest`: adds optional `prelaunch_gate: Callable[[], bool] | None = None` validated via `callable(...)` in `__post_init__`, preserving backward compatibility for all callers.
- `src/superbrain/application/_skill_review_exec.py` & `src/superbrain/adapters/harness/_scratch_pin.py`: checked; `_skill_review_exec.py` stages `input_dir` as `run_root / "input"` alongside `run_root / "scratch"` under `review_workspace_root`, satisfying `validate_invocation_input_dir_scope` for both daemon worker execution and direct `GuardedReviewRunner` calls.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-launch `input_dir` pinning, identity re-checks, and `prelaunch_gate()` execute strictly before child process creation; refusal returns `ReviewRunResult(spawned=False, ...)` with zero child launches and leaves review output promotion untouched. |
| 2. Restore, rollback and migration rewind state | holds | Neither `GuardedReviewRunner` nor `ReviewRunRequest.prelaunch_gate` writes durable accounting or grant rows; evaluating `prelaunch_gate()` inside `_invoke_spawn` allows live policy/main-store lease, quota, and fence checks to abort restored/rewound or stale jobs right before launch. |
| 3. Old binaries, old data, version fences | holds | `ReviewRunRequest.prelaunch_gate: Callable[[], bool] \| None = None` defaults to `None` and `pin_and_verify_profile_for_spawn` defaults `expected_input_dir=None`, preserving binary/API compatibility for existing callers and test doubles without breaking older schemas. |
| 4. Every path to the same invariant | fixed here | Enforced identical `input_dir` ownership (`validate_invocation_input_dir_scope`, `pin_non_symlink_dir_in_stack`, `verify_pinned_input_dir_identity`, `expected_input_dir`) across direct `GuardedReviewRunner` calls, custom spawn functions, default `spawn_bounded_process_observed`, and daemon `execute_op` calls. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `input_dir` handle pinning and `prelaunch_gate()` run inside the per-run `scratch_pin.acquire_run_lock()` + `pin_and_verify_profile_for_spawn` lock boundary immediately before `spawn_bounded_process_observed(..., deadline_s=request.deadline_s)`; concurrent `_stage_pinned_regular_file` / run lock conflicts fail closed with `0` spawns, and `prelaunch_gate` executes bounded pre-spawn checks rather than post-cutoff callbacks. |
| 6. Authority, identity and scope | fixed here | Rejects foreign/unowned `input_dir` paths outside `scratch_dir.parent`, `input_dir == scratch_dir` overlaps, and swapped directory IDs, preventing review execution from running with daemon or foreign repository CWD. |
| 7. Fail closed at limits and on the unknown | fixed here | Invalid scope, symlink/junction detection, handle/identity drift, or `prelaunch_gate() -> False` / `BrainError` refuse with `0` spawns (`unsafe_input_dir` / `prelaunch_gate_blocked`); non-callable `prelaunch_gate` raises `BrainError(INVALID_INPUT)`. |
| 8. What actually left, and to whom | holds | Child process `cwd` is bound strictly to verified `pinned_input`, never to daemon CWD, `scratch_dir`, or arbitrary workspace paths, and refusal descriptors log only static reason codes. |
| 9. The world outside the daemon | fixed here | Symlinked `stage_dir` / `input_dir`, Win32 junctions/reparse points, and out-of-band directory swaps between preflight check and child spawn are caught via `pin_non_symlink_dir_in_stack` (`open_calls == 1` preserved on `open_pinned_scratch_dir`) and repeated `verify_pinned_input_dir_identity` up to `_invoke_spawn`. |
| 10. Evidence and oracles | fixed here | Verified against `test_f03_guarded_runner_and_execute_op_enforce_input_dir_ownership`, full O9 suite (`test_sp4_review_host_profile.py`), and isolated F03 mutant kill (`validate_invocation_input_dir_scope` bypassed -> `rc=1`). |
| 11. The document agrees with itself | holds | `ReviewRunRequest`, `GuardedReviewRunner`, `_profile_binding.pin_and_verify_profile_for_spawn`, and `_profile_config_checks` enforce one matching `input_dir` ownership and `prelaunch_gate` contract across ports and adapters. |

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
- **Combined A + B Verification (isolated `$TEMP/sp4-a-ab-verify` combining Stream A `src/` with Stream B `#584` `src/`, `PYTHONDONTWRITEBYTECODE=1`):**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.14.3`: **`12 passed in 20.27s`** (`rc=0`)
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.11.9`: **`12 passed in 20.34s`** (`rc=0`)
- **Isolated Single-Fault Behavioral Mutants (temp copies of `src/`, `PYTHONDONTWRITEBYTECODE=1`):**
  1. `m1_f01_drop_profile_binding` (`_daemon_handoff_factory.py`: `profile_binding=binding,` -> `profile_binding=None,`): killed (`rc=1`, `6.00s`) by `test_f01_default_daemon_wiring_spawns_once_for_valid_openrouter_profile` (`reason_code='unverified_profile_binding'`).
  2. `m2_f02_ignore_executable_path` (`host_version.py`: `if executable_path is not None:` -> `if False and executable_path is not None:`): killed (`rc=1`, `6.10s`) by `test_f02_side_by_side_executables_probe_pinned_exe_and_isolate_env_and_cwd` (`shadowed PATH entry caused pinned executable probe to fail`).
  3. `m3_f03_bypass_input_scope` (`review_profile.py`: `if validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir) is None:` -> `if False:`): killed (`rc=1`, `5.09s`) by `test_f03_guarded_runner_and_execute_op_enforce_input_dir_ownership` (`assert (True is False)` on `out_res.spawned`).
