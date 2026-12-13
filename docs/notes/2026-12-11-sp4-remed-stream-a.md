# SP4 Remediation Stream A (F01-F03 + Step 1 Prelaunch Gate)

Branch: `swarm-sp4-stream-a-1bebd25c`
Base seal: unified v8 oracle reseal (`8149d27d888a380d597fab56b0906d46ae092ec2`, digest `sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`, 310 files; upgraded from v5 `1c97f1db4605e9cd3574ae6affbefcc5daffb87f` for `#636`/`#637`/`#639`).

## Scope & Modified Files

- `src/superbrain/composition/_daemon_handoff_factory.py`
- `src/superbrain/adapters/harness/_receipt_verify.py`
- `src/superbrain/adapters/harness/host_version.py`
- `src/superbrain/adapters/os/host_probe.py`
- `src/superbrain/adapters/harness/review_profile.py`
- `src/superbrain/adapters/harness/_profile_binding.py`
- `src/superbrain/adapters/harness/_profile_config_checks.py`
- `src/superbrain/ports/skill_review.py`

Zero edits to `tests/`, `pyproject.toml`, `.verification/task9-seal.json`, `graphify-out/`, `docs/notes/2026-12-10-sp4-remediation-ledger.md`, `SkillService` wiring (Stream C), `_strict_json.py` (Stream E), or `prepare_daemon_review_worker_run`/`finish_daemon_review_worker_run` signatures (Stream B). Every file in `src/**/*.py` remains `<= 600` LOC (`max=599`).

---

## F01: Default Daemon O9 Resolver & `AuthorizedProfileBinding`

### 1. Invariant
Default daemon composition must derive every runtime executable token, configuration input, account token digest, and `AuthorizedProfileBinding` exclusively from verified O9 host-receipt and workspace evidence, verifying executable and config digests before any subprocess probe or config staging and failing closed with zero child spawns whenever any receipt, TTL, observer, build-digest, or config-digest check fails.

### 2. Sibling Sweep
- `src/superbrain/composition/_daemon_handoff_factory.py`:
  - `default_review_profile_resolver`: verifies receipt signature, observer channel, accepted build digests, receipt kind (`NATIVE`), TTL, OS, and harness; calls `verify_o9_runtime_spec` to verify pinned executable bytes, `~/.claude/settings.json`, and `profile_config_digest` **before** running any `--version` probe or creating any staging files; only after digest + version probe pass, materializes staged config inside an exclusive per-resolution `review_run/_o9_profile/res-<pid>-<hex>` directory via `prepare_exclusive_o9_stage_dir` and attaches deterministic cleanup via `attach_o9_stage_cleanup(live_fp, stage_subdir)`.
  - `build_default_skill_review_service`: resolves default profile when `host_receipt` and `current_fingerprint` are both `None`, builds `AuthorizedProfileBinding` via `build_default_o9_profile_binding(resolved_rcpt, resolved_fp)` for the default `GuardedReviewRunner`, uses `_unverified_profile_fingerprint()` (`"sha256:" + "0" * 64`) when unresolved so MCP fallback accounting does not raise `INVALID_INPUT`, and keeps `command_argv_matcher=match_receipt_command_argv`.
  - `build_default_handoff_domain`, `make_default_handoff_domain_factory`, `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`: checked; all share `build_default_skill_review_service` and pass `accepted_build_digests` consistently.
- `src/superbrain/adapters/harness/_receipt_verify.py` & `_profile_config_checks.py`:
  - `resolve_pinned_file_and_bytes`: opens regular non-symlink files via pinned handle (`win_open_pinned_readonly_file` + `win_read_handle_bytes` on Win32, `O_RDONLY | O_NOFOLLOW` + `fstat` on POSIX) to prevent pathname-check-to-read TOCTOU.
  - `_build_openrouter_claude_settings_bytes`, `verify_o9_runtime_spec`, `materialize_o9_runtime_command_argv`, `build_default_o9_profile_binding`: read source configs via `resolve_pinned_file_and_bytes`, enforce `derive_profile_config_digest`, isolate staged files per resolution in `prepare_exclusive_o9_stage_dir` with `.owner.pid` + `prune_stale_o9_stage_dirs` + `attach_o9_stage_cleanup`, and release on failure (`release_o9_stage_dir`).
- `src/superbrain/application/_skill_review_context.py` & `src/superbrain/application/_skill_review_mcp.py` (Stream B scope, cross-checked):
  - Verified `_unverified_profile_fingerprint()` `"sha256:" + "0" * 64` fallback and `#584` `query_prepare_task_seam` (`skill_review_pending` at `test_sp4_remed_a_o9_daemon.py:335`) converge cleanly when Stream A and Stream B are combined.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-probe digest verification runs in memory with zero disk writes; isolated per-resolution `res-<pid>-<hex>` directories record `.owner.pid` and are swept deterministically by `prune_stale_o9_stage_dirs` after a crash, while queue/window state remains untouched until `GuardedReviewRunner` launches. |
| 2. Restore, rollback and migration rewind state | holds | Policy store `restore_policy` accounting-lock enforcement stays intact via `command_argv_matcher=match_receipt_command_argv` (`_daemon_handoff_factory.py`); if restored `review_host_receipt.json` or `~/.claude/settings.json` mismatches, `default_review_profile_resolver` resolves to `None` with `0` spawns and zero staging writes. |
| 3. Old binaries, old data, version fences | holds | `_receipt_verify.py` enforces `REVIEW_HOST_RECEIPT_SCHEMA_VERSION` and canonical JSON fields on retained receipts; `resolve_o9_runtime_command_argv(fp, stage_dir=...)` remains backward compatible while routing through `verify_o9_runtime_spec` first. |
| 4. Every path to the same invariant | fixed here | Aligned all daemon entry points (`build_default_skill_review_service`, `build_default_handoff_domain`, `make_default_handoff_domain_factory`, `run_daemon_review_scan`, `_build_worker_review_service`, `prepare_daemon_review_worker_run`, `finish_daemon_review_worker_run`, `run_daemon_review_worker_step`) onto one pre-probe digest-verified O9 resolver and `AuthorizedProfileBinding` path. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent resolutions never overwrite a shared `_o9_profile` file: each creates an exclusive `res-<pid>-<hex>` subdir (`mkdir(exist_ok=False)`) protected by `_STAGE_LOCK` / `_LIVE_O9_STAGE_DIRS` and cleaned via `weakref.finalize` (`attach_o9_stage_cleanup`), while launch-time `pin_and_verify_profile_for_spawn` re-pins and locks those staged files inside `GuardedReviewRunner`. |
| 6. Authority, identity and scope | fixed here | Requires `ReviewReceiptKind.NATIVE`, registered `DEFAULT_OBSERVER_CHANNEL_ID`, `review_accepted_build_digests.json`, matching `account_digest` + `config_digest`, and verified executable/config digests **before** any `--version` subprocess executes. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing receipt, fixture receipt, expired TTL, mismatched account/config, unaccepted build digest, or invalid binding return `None` / refuse with `0` child spawns and `0` staging writes; unresolved fallback passes `_unverified_profile_fingerprint()` (`"sha256:" + "0" * 64`). |
| 8. What actually left, and to whom | fixed here | Drifted `~/.claude/settings.json` fails in `verify_o9_runtime_spec` with zero staged files and zero probe spawns; valid staged configs stay isolated per-resolution and are removed deterministically via `release_o9_stage_dir` on failure or owner GC. |
| 9. The world outside the daemon | fixed here | `resolve_pinned_file_and_bytes` reads `~/.claude/settings.json`, `--settings`, `--mcp-config`, and executable bytes from pinned readonly OS handles (eliminating symlink/check-then-read TOCTOU); `GuardedReviewRunner` re-verifies all pinned files under handle locks before spawn. |
| 10. Evidence and oracles | fixed here | On Stream A branch alone, `test_sp4_remed_a_o9_daemon.py` passes all 6 positive/F02/F03 tests while the 6 negative `test_f01` twins pass `spawned is False` + `0` spawns and stop at `L335` (`skill_review_pending`), which depends on Stream B `#584` (`_skill_review_mcp.py`, `99f53261`); combined A+B passes `12/12` on Py `3.14.3` and Py `3.11.9`, plus pre-probe 0-call check, concurrent staging/cleanup check, and F01 mutant kill (`rc=1`). |
| 11. The document agrees with itself | fixed here | Receipt template, `verify_o9_runtime_spec`, `materialize_o9_runtime_command_argv`, `build_default_o9_profile_binding`, and `GuardedReviewRunner` enforce one consistent digest/staging contract, matching this note. |

---

## F02: Pinned Executable Version Probe & Isolated Subprocess

### 1. Invariant
Host version probing for a resolved review profile must execute only a handle-pinned, digest-verified regular executable inside an isolated, deadline-bounded subprocess environment and working directory that inherits no daemon credentials, user-writable `PATH`, user-profile directories, or ambiguous case-variant keys.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/host_version.py`:
  - `probe_installed_host_version(..., executable_path: Path | None = None, expected_sha256: str | None = None)`: when `executable_path` is provided, verifies `is_pinned_regular_file(executable_path)` and passes `expected_sha256` directly to `run_host_version_command`, never falling back to `PATH` or Appx.
  - `probe_observed_host_versions`: checked; delegates ambient host probes (`executable_path=None`) to `run_host_version_command`.
- `src/superbrain/adapters/os/host_probe.py`:
  - `run_host_version_command(exe, *, timeout_s=2.0, expected_sha256=None)`: holds `_pinned_exe_probe_handle` (`win_open_pinned_readonly_file` excluding writers/deleters + physical ID + `expected_sha256` check on Win32, `O_RDONLY | O_NOFOLLOW` + `fstat` on POSIX) across `subprocess.run`, creates a `TemporaryDirectory(prefix="sp4-ver-probe-")` with isolated `cwd`/`scratch`/`home`, rejects case-variant duplicate env keys via `reject_win32_case_duplicate_keys`, strips ambient `PATH` and replaces it with minimal non-symlink system dirs (`%SystemRoot%\System32;%SystemRoot%` on Win32, `/usr/bin:/bin` on POSIX), and executes `[str(resolved_exe), "--version"]` with `shell=False`.
- `src/superbrain/composition/_daemon_handoff_factory.py`:
  - `default_review_profile_resolver`: inspects `probe_fn` signature for `executable_path`, `expected_sha256`, and `timeout_s`, passing supported kwargs (preserving legacy 2-arg probe spies even when `timeout_s` has no default).

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | `probe_installed_host_version` and `run_host_version_command` are stateless read-only preflight checks that persist no durable store, ledger, or review-window records; crashes leave disk state unchanged modulo OS temp cleanup. |
| 2. Restore, rollback and migration rewind state | not applicable | Version probing inspects live local executables in ephemeral temp directories without persisting version, authority, or accounting state to main or policy stores. |
| 3. Old binaries, old data, version fences | fixed here | `default_review_profile_resolver` inspects `inspect.signature(probe_fn).parameters` for `executable_path`, `expected_sha256`, and `timeout_s` so legacy 2-arg spies with or without default `timeout_s` remain compatible while pinned probes validate `expected_sha256` against retained receipt `probes`. |
| 4. Every path to the same invariant | fixed here | Both pinned probes (`executable_path` set) and ambient probes (`executable_path=None`) execute through `run_host_version_command` with `_pinned_exe_probe_handle` and `_build_isolated_probe_env`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Enforces finite positive `timeout_s` (`subprocess.run(..., timeout=timeout_s)` with `TemporaryDirectory` cleanup on exit), holds no cross-thread daemon locks, and executes zero user callbacks while locked. |
| 6. Authority, identity and scope | fixed here | `_pinned_exe_probe_handle` pins the binary handle (excluding writers/deleters) and verifies `expected_sha256` before spawn, preventing `PATH` shadowing or binary substitution between check and `CreateProcess`. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-finite/non-positive `timeout_s`, case-variant env key duplicates (`BrainError` from `reject_win32_case_duplicate_keys`), non-zero rc, timeouts, `OSError`, symlinked paths, digest mismatches, or unparseable `--version` lines return `None`. |
| 8. What actually left, and to whom | fixed here | Only non-`PATH` allowlisted OS runtime keys, system-only `PATH` (`%SystemRoot%\System32;%SystemRoot%` / `/usr/bin:/bin`), and isolated temp `cwd`/`scratch`/`home` enter the probe child; daemon credentials, `APPDATA`/`LOCALAPPDATA`, and user-writable `PATH` dirs are withheld. |
| 9. The world outside the daemon | fixed here | Eliminates `check -> spawn` binary-swap races via `_pinned_exe_probe_handle`, strips user-writable `PATH` directories, rejects symlink/junction components via `_is_pinned_regular_exe`, and isolates `cwd`/profile dirs. |
| 10. Evidence and oracles | fixed here | Verified against `test_f02_*` (pos + 3 neg cases), `test_sp4_review_input.py -k sp4_2_stage2_profile_resolver`, `#621` direct checks (`PATH` strip, case-dup rejection, 2-arg required `timeout_s` spy), and isolated F02 mutant kill (`rc=1`). |
| 11. The document agrees with itself | holds | `verify_o9_runtime_spec`, `probe_installed_host_version`, `run_host_version_command`, and `default_review_profile_resolver` enforce one aligned executable SHA-256 and isolated env contract. |

---

## F03 & Step 1: Physical Invocation-Owned `input_dir` Binding & `prelaunch_gate`

### 1. Invariant
`GuardedReviewRunner` must resolve scope ownership and physically pin the exact same invocation-owned sibling directory inside `scratch_dir.parent` disjoint from `scratch_dir`, resolve `-C` CLI flags relative to that pinned input directory, verify physical identity continuously until child launch, and atomically evaluate strict-bool `prelaunch_gate() is True` immediately before process creation.

### 2. Sibling Sweep
- `src/superbrain/adapters/harness/review_profile.py`:
  - `GuardedReviewRunner.run` and `_run_inside_pinned_scratch`: binds `(scoped_input, scoped_scratch) = validate_invocation_input_dir_scope(request.input_dir, request.scratch_dir)`, opens `open_pinned_scratch_dir(scoped_scratch)` (verifying `pinned_scratch == scoped_scratch`), pins `scoped_input` via `pin_non_symlink_dir_in_stack` (preserving `open_calls == 1` and verifying `request.input_dir.resolve(strict=True) == pinned_input == scoped_input`), passes `expected_input_dir` to `pin_and_verify_profile_for_spawn`, formats `stdin_prompt` **before** `_invoke_spawn`'s final `verify_pinned_input_dir_identity` + `request.prelaunch_gate() is True` check, and spawns immediately with `cwd=pinned_input`.
- `src/superbrain/adapters/harness/_profile_config_checks.py`:
  - `validate_invocation_input_dir_scope` & `verify_pinned_input_dir_identity`: resolves any relative `-C` directory flags against `expected_resolved` (`pinned_input`, never daemon CWD) and verifies physical identity (`c_phys == expected_phys`).
- `src/superbrain/adapters/harness/_profile_binding.py` & `src/superbrain/ports/skill_review.py`:
  - `pin_and_verify_profile_for_spawn` verifies `expected_input_dir` pre- and post-lock; `ReviewRunRequest` exposes optional `prelaunch_gate: Callable[[], bool] | None = None`.

### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pre-launch `input_dir` pinning, identity verification, prompt formatting, and `prelaunch_gate()` all run before child process spawn; refusal returns `ReviewRunResult(spawned=False, ...)` with zero child processes. |
| 2. Restore, rollback and migration rewind state | holds | Evaluating `request.prelaunch_gate() is True` right before spawn allows policy/main-store lease, quota, and fence checks to block stale or rewound jobs immediately prior to process launch. |
| 3. Old binaries, old data, version fences | holds | `ReviewRunRequest.prelaunch_gate` defaults to `None` and `pin_and_verify_profile_for_spawn` defaults `expected_input_dir=None`, preserving backward compatibility with all existing callers and test doubles. |
| 4. Every path to the same invariant | fixed here | Scope resolution (`scoped_input`), stack pinning (`pinned_input`), `_profile_binding` lock checks, and relative `-C` evaluation all bind the exact same physical `expected_resolved` / `input_phys` object across direct and daemon paths. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `stdin_prompt` formatting runs **before** final `verify_pinned_input_dir_identity` and `request.prelaunch_gate()`, placing the gate directly adjacent to `spawn_bounded_process_observed(..., deadline_s=request.deadline_s)` inside the per-run lock window. |
| 6. Authority, identity and scope | fixed here | Rejects out-of-scope dirs, `input_dir == scratch_dir` overlaps, relative `-C ..` escapes from `pinned_input`, and directory identity swaps. |
| 7. Fail closed at limits and on the unknown | fixed here | Invalid scope, symlink/junction detection, handle/identity drift, or any non-`True` `prelaunch_gate()` return (`False`, truthy non-bool strings/ints, or `BrainError`) refuses with `0` spawns (`unsafe_input_dir` / `prelaunch_gate_blocked`). |
| 8. What actually left, and to whom | holds | Child process `cwd` is bound strictly to verified `pinned_input`, never to daemon CWD, `scratch_dir`, or arbitrary workspace paths, and refusals emit static reason codes. |
| 9. The world outside the daemon | fixed here | Eliminates swap gap between scope resolution and handle pinning via `scoped_input == pinned_input == request.input_dir.resolve()`, rejects Win32 junctions/symlinks, and anchors relative `-C` paths to `pinned_input` instead of ambient daemon CWD. |
| 10. Evidence and oracles | fixed here | Verified against `test_f03_*`, full O9 suite (`test_sp4_review_host_profile.py`), `#621` direct checks (relative `-C .` vs `-C ..`, truthy non-bool `prelaunch_gate`), and isolated F03 + Step 1 mutant kills (`rc=1`). |
| 11. The document agrees with itself | holds | `ReviewRunRequest`, `GuardedReviewRunner`, `_profile_binding`, and `_profile_config_checks` enforce one matching `input_dir` ownership and strict `is True` `prelaunch_gate` contract. |

---

## Stage-2 Codex `#621` Remediation Summary

### 1. Invariant
Verified executable/config authorization must precede every probe launch and isolated staging write (backed by pinned file handles, exclusive cleaned staging directories, minimal non-user `PATH`, strict case-duplicate failure, exact scoped/pinned `input_dir` & `-C` binding, and strict `is True` prompt-post `prelaunch_gate`), with documentation matching the exact diff.

### 2. Sibling Sweep
Audited `default_review_profile_resolver`, `verify_o9_runtime_spec`, `materialize_o9_runtime_command_argv`, `resolve_o9_runtime_command_argv`, `build_default_o9_profile_binding`, `_build_openrouter_claude_settings_bytes`, `resolve_pinned_file_and_bytes`, `probe_installed_host_version`, `run_host_version_command`, `GuardedReviewRunner.run`, `_run_inside_pinned_scratch`, `verify_pinned_input_dir_identity`, and `docs/notes/2026-12-11-sp4-remed-stream-a.md`.

### 3. Lens Table (`#621` Fixes)

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Added `.owner.pid` + `prune_stale_o9_stage_dirs` + failure `release_o9_stage_dir` so crashed/aborted resolutions leave zero orphaned staging files. |
| 2. Restore, rollback and migration rewind state | holds | Verified `match_receipt_command_argv`, `restore_policy` accounting locks, and post-restore receipt/config rejection still trigger 0 spawns and 0 staging writes. |
| 3. Old binaries, old data, version fences | fixed here | Preserved 2-arg legacy probe spies with required `timeout_s` via signature inspection and preserved `resolve_o9_runtime_command_argv` compatibility. |
| 4. Every path to the same invariant | fixed here | Unified source reads onto pinned-handle `resolve_pinned_file_and_bytes` and bound `scoped_input` / `pinned_input` / relative `-C` to one directory object. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Eliminated concurrent `_o9_profile` races via unique `res-<pid>-<hex>` subdirs + `_STAGE_LOCK` and moved `prelaunch_gate` after `stdin_prompt` formatting. |
| 6. Authority, identity and scope | fixed here | Enforced `verify_o9_runtime_spec` digest verification before `--version` probe and held `_pinned_exe_probe_handle` across spawn. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejected case-variant env duplicates in `host_probe.py` (`reject_win32_case_duplicate_keys`) and enforced strict `gate_res is True` in `GuardedReviewRunner`. |
| 8. What actually left, and to whom | fixed here | Stripped ambient `PATH` from `_build_isolated_probe_env` (system dirs only) and gated staging writes behind digest admission. |
| 9. The world outside the daemon | fixed here | Closed check-to-read and check-to-probe TOCTOU windows via pinned handles (`resolve_pinned_file_and_bytes`, `_pinned_exe_probe_handle`) and relative `-C` anchoring to `pinned_input`. |
| 10. Evidence and oracles | fixed here | Added targeted `#621` edge checks (`ALL_CODEX_621_EDGE_CHECKS_OK`), `m4_step1_truthy_gate` mutant kill (`rc=1`), and re-ran full dual-Python + combined A+B (`99f53261`) suites. |
| 11. The document agrees with itself | fixed here | Corrected `F01` Lens 5 (`res-<pid>-<hex>` + `GuardedReviewRunner` lock pins) and `F01` Lens 10 (`test_f01` `L335` Step 4 A+B convergence note) to match the exact diff and test receipts. |

---

## Stage-2 Codex `#635` Remediation Summary

### 1. Invariant
Every concrete or placeholder O9 profile must pass unconditional pre-probe executable/config digest verification (preserving `=` inside separate CLI flag values), serialize staging creation and pruning under one lock without deleting unacquired `FileExistsError` targets, keep `@contextmanager` error handlers strictly outside `yield True`, and preserve physical directory identities from scope admission through handle pinning.

### 2. Sibling Sweep
Audited `verify_o9_runtime_spec`, `materialize_o9_runtime_command_argv`, `prepare_exclusive_o9_stage_dir`, `prune_stale_o9_stage_dirs`, `_pinned_exe_probe_handle`, `dir_physical_identity`, `verify_pinned_input_dir_identity`, and `GuardedReviewRunner.run`. Verified `has_cfg_or_placeholder` removal enforces unconditional `_match_profile_config_digest_iso`, aligned `tests/integration/test_sp4_review_input.py:4972` in unified v8 seal `8149d27d888a380d597fab56b0906d46ae092ec2`, and confirmed no other caller constructs a concrete O9 receipt without `derive_profile_config_digest`.

### 3. Lens Table (`#635` Fixes)

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Serialized `prune` + `mkdir` + `.owner.pid` + `_LIVE_O9_STAGE_DIRS` registration under `_STAGE_LOCK`, ensuring crashes leave clean reclaimable dirs without orphan leaks. |
| 2. Restore, rollback and migration rewind state | holds | Unconditional digest check on concrete 0-flag argv blocks stale/rewound receipt executables even when no config flags exist. |
| 3. Old binaries, old data, version fences | fixed here | Updated legacy `test_sp4_review_input.py:4972` receipt fixture via joint-approved v8 reseal (`8149d27d888a380d597fab56b0906d46ae092ec2`) so all concrete receipts carry valid `derive_profile_config_digest`. |
| 4. Every path to the same invariant | fixed here | Removed `has_cfg_or_placeholder` bypass in `verify_o9_runtime_spec` and unified physical identity checks (`dir_physical_identity`) across `GuardedReviewRunner.run` and `verify_pinned_input_dir_identity`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Held `_STAGE_LOCK` continuously across `_prune_stale_o9_stage_dirs_locked`, `mkdir(exist_ok=False)`, `.owner.pid` write, and `_LIVE_O9_STAGE_DIRS.add`, preventing same-PID pruner races. |
| 6. Authority, identity and scope | fixed here | Enforced unconditional pre-probe `derive_profile_config_digest` verification and physical identity continuity (`scoped_in_phys`, `scoped_sc_phys`) from scope check into pinned handles. |
| 7. Fail closed at limits and on the unknown | fixed here | Fixed `_pinned_exe_probe_handle` so `except (BrainError, OSError)` guards acquisition only, letting body `OSError` propagate cleanly instead of raising `RuntimeError`; skipped deletion on `FileExistsError`. |
| 8. What actually left, and to whom | fixed here | Split-form `--settings` / `--mcp-config` path extraction only strips `=` on `--settings=` / `--mcp-config=` tokens, keeping filenames containing `=` (e.g. `path=with=eq.json`) intact and verified before any probe. |
| 9. The world outside the daemon | fixed here | Closed directory swap window between `validate_invocation_input_dir_scope` and `pin_non_symlink_dir_in_stack` via `dir_physical_identity` equality checks on both `scoped_input` and `scoped_scratch`. |
| 10. Evidence and oracles | fixed here | Verified via `A3_DIRECT_635_OK` (0-flag digest rejection, `path=with=eq.json`, 8-thread concurrent staging/prune, body `OSError` propagation), `m5_635_skip_0flag_digest` mutant kill (`rc=1`), and v8 dual-Python + combined A+B suites. |
| 11. The document agrees with itself | fixed here | Updated verification receipts and base seal metadata to reflect unified v8 (`8149d27d`) and `5/5` killed mutants accurately. |

---

## Stage-2 Codex `#653` Remediation Summary

### 1. Invariant
Cross-process staging creation must write its ownership marker privately before publishing into the shared staging root (with missing-marker age grace in pruning), scope validation must capture physical directory identities directly alongside resolved paths and verify `scratch_pin` physical identity prior to acquiring the run lock, and `@contextmanager` failure yields must stay outside acquisition `except` blocks.

### 2. Sibling Sweep
Audited `prepare_exclusive_o9_stage_dir`, `_prune_stale_o9_stage_dirs_locked`, `validate_invocation_input_dir_scope`, `GuardedReviewRunner.run`, and `_pinned_exe_probe_handle`. Verified no external caller unpacks `validate_invocation_input_dir_scope` as a 2-tuple.

### 3. Lens Table (`#653` Fixes)

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Abandoned `.tmp-<pid>-<hex>` and unreferenced missing-marker `res-*` dirs older than `60s` are cleaned deterministically by `_prune_stale_o9_stage_dirs_locked`. |
| 2. Restore, rollback and migration rewind state | holds | Staging dirs and directory handles carry no durable store state; policy/main-store restore behavior is unchanged. |
| 3. Old binaries, old data, version fences | holds | Public `GuardedReviewRunner`, `ReviewRunRequest`, and `probe_installed_host_version` signatures remain unchanged; only internal `validate_invocation_input_dir_scope` gained physical ID tuple members. |
| 4. Every path to the same invariant | fixed here | Both Win32 (`USE_WIN32_HANDLES`) and POSIX branches of `_pinned_exe_probe_handle` share the exact single outside-`except` `if not ok: yield False; return` pattern. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Private `.tmp-<pid>-<hex>` creation writes `.owner.pid` and registers `cand` in `_LIVE_O9_STAGE_DIRS` before atomic `os.replace(..., cand)`, with a `60s` grace window in `_prune_stale_o9_stage_dirs_locked` closing cross-process pruning races; `scratch_pin.physical_id` check runs before `acquire_run_lock()`. |
| 6. Authority, identity and scope | fixed here | `validate_invocation_input_dir_scope` captures `(in_phys, sc_phys)` directly alongside `(resolved_in, resolved_sc)`, closing the swap gap before `open_pinned_scratch_dir`. |
| 7. Fail closed at limits and on the unknown | fixed here | `_pinned_exe_probe_handle` sets `ok = False` on `BrainError`/`OSError` and closes handles cleanly before yielding `False` outside `except`. |
| 8. What actually left, and to whom | holds | Isolated temp `.tmp-` staging never exposes unowned credential directories to other processes or children. |
| 9. The world outside the daemon | fixed here | Eliminates both cross-process `.owner.pid` race in `_o9_profile` and scope-to-handle dir swap between `validate_invocation_input_dir_scope` and `open_pinned_scratch_dir`. |
| 10. Evidence and oracles | fixed here | Verified via `A4_DIRECT_653_OK` (`.tmp-` and `<60s` missing-marker preservation, `>60s` pruning, 4-tuple physical IDs, missing-exe `False`), full dual-Python + combined A+B (`6b354a1b`) suites, and `3/3` core mutant kills (`rc=1`). |
| 11. The document agrees with itself | fixed here | Verification receipts below updated to match the exact Round-4 post-final-edit test runs. |

---

## Verification Receipts (Post Final `src/` Edits, Unified v8 Seal)

- **v8 Oracle Seal Check (`test_lock.py check` vs `sp4-remediation-test-seal.json` / `sha256:b8e1fbffc7b96d0e73fc5ac13b97dddbdb41d122c901f906275f3f3273df0094`):** `{"ok": true, "files": 310}` before and after verification.
- **Static & Hygiene Gates:**
  - `ruff check src/` -> `All checks passed!`
  - `mypy --strict src/` -> `Success: no issues found in 361 source files`
  - `lint-imports` -> `Contracts: 2 kept, 0 broken.` (`361` files analyzed, `2597` dependencies)
  - `src/**/*.py` `> 600` LOC check -> `[]` (`max owned LOC = 599`)
- **Dual-Python Suite Results on Stream A Branch:**
  - `tests/integration/test_sp4_review_host_profile.py`:
    - Python `3.14.3`: **`126 passed in 118.08s`**
    - Python `3.11.9`: **`126 passed in 169.84s`**
  - `tests/integration/test_sp4_review_input.py -k sp4_2_stage2_profile_resolver`:
    - Python `3.14.3`: **`1 passed, 22 deselected in 2.58s`**
    - Python `3.11.9`: **`1 passed, 22 deselected in 2.01s`**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py -k "not test_f01_default_daemon_wiring_rejects_invalid_profiles_with_zero_spawns"`:
    - Python `3.14.3`: **`6 passed, 6 deselected in 12.08s`**
    - Python `3.11.9`: **`6 passed, 6 deselected in 8.84s`**
  - *(Step 4 note: the 6 deselected `test_f01` negative cases verify `spawned is False` and `0` spawns and expect `"skill_review_pending"` at `L335`, implemented in Stream B `#584` `6b354a1b` `[done]`.)*
- **Combined A + B Verification (isolated `$TEMP/sp4-a-ab-verify-r5` combining Stream A `src/` with Stream B `6b354a1b` `src/`, `PYTHONDONTWRITEBYTECODE=1`):**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.14.3`: **`12 passed in 15.22s`** (`rc=0`)
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` Python `3.11.9`: **`12 passed in 12.36s`** (`rc=0`)
- **Stage-2 `#662` (`A5_DIRECT_662_OK`) & `#653` (`A4_DIRECT_653_OK`) Edge Checks (`rc=0`):**
  - `_prune_stale_o9_stage_dirs_locked` checks `.tmp-*` `<60s` age grace BEFORE touching `.owner.pid`, preserving young `.tmp-*` dirs with absent, empty, or invalid/unreadable `.owner.pid` while pruning abandoned `>=60s` `.tmp-*` dirs; private `.tmp-<pid>-<hex>` + `.owner.pid` staged before atomic `os.replace(..., res-<pid>-<hex>)`, 4-tuple physical ID capture inside `validate_invocation_input_dir_scope`, `scratch_pin.physical_id` checked before `acquire_run_lock()`, `_pinned_exe_probe_handle` returning `False` cleanly outside `except`.
- **Isolated Single-Fault Behavioral Mutants (`5/5` killed `rc=1` in Round-5, `PYTHONDONTWRITEBYTECODE=1`):**
  1. `m1_f01_drop_profile_binding` (`profile_binding=binding,` -> `profile_binding=None,`): killed (`rc=1`).
  2. `m2_f02_ignore_executable_path` (`if executable_path is not None:` -> `if False and executable_path is not None:`): killed (`rc=1`).
  3. `m3_f03_bypass_input_scope` (`if scope_info is None:` -> `if False:`): killed (`rc=1`).
  4. `m4_step1_truthy_gate` (`if gate_res is not True:` -> `if not gate_res:`): killed (`rc=1`).
  5. `m5_662_tmp_empty_pid_prune` (`if is_tmp:` -> `if False and is_tmp:`): killed (`rc=1`).

---

## Step 5.2 `#721` Architecture Boundary Fix (`I2-OS-01` & Package Acyclicity)

Merged `sp4_review_promotion` (`701afb5e8e6e0962a3af042bb47a75ec2a31f0da`) into `swarm-sp4-stream-a-1bebd25c` and relocated OS-level process/handle logic out of `adapters.harness` and reverse imports out of `adapters.os`.

### 1. Invariant
OS-specific FFI/platform probes (`ctypes`, `sys.platform`) and Win32 handle primitives must live exclusively inside `adapters.os`, with `adapters.harness` depending strictly downward on `adapters.os` and zero reverse `adapters.os -> adapters.harness` imports.

### 2. Sibling Sweep
- Audited `src/superbrain/adapters/os/host_probe.py` and `src/superbrain/adapters/harness/_receipt_verify.py` alongside `tests/architecture/test_remediation_i2_os01.py`, `tests/architecture/test_imports.py`, and `lint-imports` (`2 kept, 0 broken`).
- Relocated OS process-liveness probing into `pid_is_alive_os(pid: int) -> bool` inside `src/superbrain/adapters/os/host_probe.py` (preserving `pid <= 0` / `pid == os.getpid()` short-circuits and Win32 `OpenProcess`/`GetExitCodeProcess` + `ERROR_ACCESS_DENIED == 5` handling, while hardening POSIX `os.kill(pid, 0)` so `PermissionError` fails closed as `True` instead of returning `False`); updated `src/superbrain/adapters/harness/_receipt_verify.py` (`_prune_stale_o9_stage_dirs_locked`) to import and call `pid_is_alive_os`, removing `ctypes` and `_pid_is_alive`.
- Switched `_pinned_exe_probe_handle` in `src/superbrain/adapters/os/host_probe.py` to import Win32 handle helpers directly from `superbrain.adapters.os._o9_scratch_win32` instead of `superbrain.adapters.harness._scratch_win32`, breaking the `adapters.os -> adapters.harness -> adapters.os` cycle.
- Checked all sibling Stream A modules (`_scratch_win32.py`, `_scratch_pin.py`, `_profile_binding.py`, `_profile_seal.py`, `_profile_config_checks.py`, `_process_identity.py`, `host_version.py`, `review_profile.py`, `_o9_*.py`) via full `tests/architecture/` on both Python `3.14.3` and Python `3.11.9`; `sys.executable` in `_receipt_verify.py` is explicitly permitted by `I2-OS-01`, and zero remaining `adapters.harness` OS leaks or `adapters.os -> adapters.harness` imports exist.

### 3. Lens Table (`#721` Fixes)

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | `pid_is_alive_os` preserves Win32 `.owner.pid` liveness semantics and hardens POSIX `os.kill(pid, 0)` so `PermissionError` fails closed (`True`) instead of returning `False` during `_prune_stale_o9_stage_dirs_locked`. |
| 2. Restore, rollback and migration rewind state | holds | Pure boundary move across `adapters.os` and `adapters.harness`; no policy/store/receipt schema or restore transitions changed. |
| 3. Old binaries, old data, version fences | holds | `_pinned_exe_probe_handle` imports the same Win32 handle primitives from `_o9_scratch_win32` that `_scratch_win32` re-exported; external interfaces unchanged. |
| 4. Every path to the same invariant | fixed here | Consolidated OS `ctypes`/platform probing (`pid_is_alive_os`) and Win32 handle imports (`_o9_scratch_win32`) into `adapters.os`, leaving `adapters.harness` free of `ctypes` and `sys.platform`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `_prune_stale_o9_stage_dirs_locked` retains `_STAGE_LOCK` serialization and conservative Win32 `ERROR_ACCESS_DENIED == 5` fallback, while hardening POSIX `PermissionError` to fail closed (`True`) for live foreign PIDs. |
| 6. Authority, identity and scope | holds | `_pinned_exe_probe_handle` continues pinning the executable with read-only handles and physical ID checks from `_o9_scratch_win32`. |
| 7. Fail closed at limits and on the unknown | holds | `pid_is_alive_os` returns `True` on `pid == os.getpid()`, Win32 `ERROR_ACCESS_DENIED` (`5`), and POSIX `PermissionError`, and `False` on `pid <= 0` or terminated/invalid PIDs. |
| 8. What actually left, and to whom | holds | No new env/data/logging surface added; `host_probe.py` isolated probe env and credential scrubbing are untouched. |
| 9. The world outside the daemon | fixed here | Preserves Win32 `OpenProcess`/`GetExitCodeProcess` (`ERROR_ACCESS_DENIED == 5` -> `True`) and hardens POSIX `os.kill(pid, 0)` so `PermissionError` fails closed (`True`) rather than treating un-signalable foreign OS processes as dead. |
| 10. Evidence and oracles | fixed here | Verified via `tests/architecture/` (`394 passed, 4 skipped`), `test_sp4_remed_a_o9_daemon.py` + `test_sp4_review_host_profile.py` (`138 passed`) on both Python `3.14.3` and Python `3.11.9`, plus `pid_is_alive_os` isolated mutant kill (`CONTROL rc=0`, `MUTANT_PID_ALIVE rc=1`). |
| 11. The document agrees with itself | fixed here | Updated `#721` Sibling Sweep and Lenses 1/5/9 (`#724`) so they accurately state POSIX `PermissionError` now fails closed (`True`) instead of claiming verbatim preservation, matching exact `#721` receipts. |

### Verification Receipts (Post `#721` Final `src/` Edits, Merged `sp4_review_promotion` `701afb5e`)

- **Seals (`test_lock.py check`):**
  - `.verification/task9-seal.json` (`sha256:2e84ef85877a36b7e1345e719309471f119a60374d9603d7f2509e5821e89a44`): `{"ok": true, "files": 334}`
  - `sp4-remediation-test-seal.json` (`v9`, `sha256:c8cb2fe3bb9d1a1672719311ca441367c08a3f96be18018da572b937d6d6cb2e`): `{"ok": true, "files": 314}`
- **Static & Hygiene Gates:**
  - `ruff check src tests scripts` -> `All checks passed!`
  - `mypy --strict src` -> `Success: no issues found in 363 source files`
  - `lint-imports` -> `Analyzed 363 files, 2628 dependencies. Contracts: 2 kept, 0 broken.`
  - `src/**/*.py > 600` LOC -> `[]`
- **Dual-Python Architecture & Stream A/B Suites:**
  - `tests/architecture/` Python `3.14.3`: **`394 passed, 4 skipped in 50.45s`**
  - `tests/architecture/` Python `3.11.9`: **`394 passed, 4 skipped in 46.73s`**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` + `tests/integration/test_sp4_review_host_profile.py` Python `3.14.3`: **`138 passed in 109.93s`**
  - `tests/integration/test_sp4_remed_a_o9_daemon.py` + `tests/integration/test_sp4_review_host_profile.py` Python `3.11.9`: **`138 passed in 179.75s`**
- **Isolated `pid_is_alive_os` Behavioral Mutant (`PYTHONDONTWRITEBYTECODE=1`):**
  - Control (real spawned child PID `res-<pid>-live` + young `.tmp-<pid>-y` preserved under `prune_stale_o9_stage_dirs`): **`CONTROL rc= 0`**
  - Mutant (`pid_is_alive_os` returning `False`): **`MUTANT_PID_ALIVE rc= 1`** (`ARCH_AND_PID_ALIVE_MUTANT_OK`)
