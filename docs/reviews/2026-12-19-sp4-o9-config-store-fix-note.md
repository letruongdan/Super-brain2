# SP4 O9 config store — fix note (redesign replacing stage-dir cleanup)

Range: `83398d6a..HEAD` on `sp4_review_promotion` (commits `483cc2a8`, `46c5e5f5`, `75cd9758`, plus this note).
Design: `docs/superpowers/specs/2026-12-19-o9-config-content-addressed-design.md`. Plan: `docs/superpowers/plans/2026-12-19-o9-config-content-addressed.md`.
Supersedes the #1604 fix (`70327527`, note `2026-12-19-sp4-o9-1604-fix-note.md`) and answers Codex R1 (`2026-12-19-sp4-o9-1604-codex-r1-review.md`) by removing the code it reviewed.

## What changed

- New `src/superbrain/adapters/harness/_o9_config_store.py` (~150 lines): `prepare_o9_config_dir`, `ensure_o9_config_file` (exclusive temp → `fsync` → no-overwrite `os.link` → verify), `verify_o9_config_file` (pinned no-follow read, exact bytes), `sweep_o9_config_dir` and `sweep_o9_config_dir_once` (latch per resolved directory, set only after a sweep returns).
- `_receipt_verify.materialize_o9_runtime_command_argv(..., config_dir=)` and `resolve_o9_runtime_command_argv(..., config_dir=)` use the store; stage re-exports removed (`verify_review_host_receipt` kept).
- `_daemon_handoff_factory.default_review_profile_resolver` prepares `review_run/o9_config/` instead of a per-run `_o9_profile/res-*` dir; no release, no `weakref.finalize` cleanup.
- Deleted: the eight `_receipt_stage*.py` modules, `adapters/os/_o9_dacl_win32.py` (only the stage code used it), and Win32 helpers left without callers (`register_win32_orphan_handle_sink`, `win_exclusive_create_hooks`, `win_create_exclusive_subdir[_handle]`, `win_delete_verified_regular_children`, `win_handle_matches_dir_child`, `win_open_shared_dir_handle`, `win_clear_delete_on_close`) and their re-exports. `src/` net: −4,690 / +190 lines.
- Tests: `test_sp4_review_host_profile.py` 173 → 128 tests (45 removed; each removed test body called the stage API directly; their now-unused helpers removed with them); new `test_sp4_o9_config_store.py` (9 tests); two end-to-end tests appended to `test_sp4_remed_a_o9_daemon.py` (the plan placed them in the new file; moved to reuse the compiled-host harness `_seed_admitted_review_job`).

## Invariants and how they are held

1. **Never launch with wrong content.** Every materialization calls `ensure_o9_config_file`, which returns a path only after `verify_o9_config_file` reads the target through the pinned no-follow helper and compares bytes; any existing target that is not exactly ours (other bytes, directory, junction/symlink) yields `None` → resolver `None` → existing fallback, zero spawns. Launch still re-pins and re-checks the config digests just before spawn (`build_default_o9_profile_binding`, `_profile_binding.py`), unchanged. Tests: `test_ensure_refuses_wrong_bytes_and_leaves_file`, `test_ensure_refuses_directory_or_link_at_target`, `test_o9_config_store_tampered_file_fails_closed_with_zero_spawns`.
2. **Never delete what is not ours.** Only `sweep_o9_config_dir` deletes, only inside `o9_config/`, only plain regular non-reparse files named `.tmp-<pid>-<hex>.json` or `<64hex>.json` (stale, or not hashing to their name). `ensure` never deletes a target, only its own temp. Test: `test_sweep_rules` (foreign name, subdir and link kept).

## Sibling sweep

- Callers of the old stage API in `src/`, `scripts/`, `tests/`: only `_receipt_verify.py`, the factory and `test_sp4_review_host_profile.py` — all updated (`git grep _receipt_stage` is empty). `scripts/probe_o9_hosts.py` uses its own `_ProbeTempTree`; `scripts/_m2_helpers.py` imports only `verify_review_host_receipt` (kept).
- Other users of `PinnedScratchDir` / `_scratch_win32` (`_isolated_home_pin.py`, `_env_isolation.py`, `review_profile.py`, `host_probe.py`, the probe script): unchanged; only names with no remaining caller were removed.
- **Known limit (documented, not changed):** `win_create_exclusive_regular_file` (still used by `_isolated_home_pin.py` and the probe script) retains a handle it could not close or verify. The deleted stage module registered a sink that queued such handles for a later drain; without it they stay in `_FALLBACK_ORPHAN_HANDLES` until the process exits. This happens only after a failed close in an error path, holds a handle (deletes nothing), and the design forbids reintroducing retry registries.
- Test isolation: `test_s2_r11_f2_preimport_bytecode_and_pinning` failed only when run after `tests/architecture` (passes alone and on base). The probe script snapshots loaded repo modules at import; the deleted stage chain used to preload `adapters/os/environment` → `token`, so a later lazy import now differed. The test now re-snapshots at its start (and after its internal `monkeypatch.undo()`); its two fail-closed assertions are unchanged.
- Architecture rule `test_no_os_branching_outside_os_adapters`: the store has no `sys.platform` branches (`chmod 0o700` is a no-op on Windows; the directory `fsync` is attempted and skipped where a directory cannot be opened).

## Codex R1 findings — disposition

| ID | Finding | Disposition |
|---|---|---|
| CX1-1 | failed pub revoke lost the pinned identity | closed by removal: no pub markers or revoke exist |
| CX1-2 | deferred prune could delete a replacement child | closed by removal: nothing is pruned per run; a replaced file is refused, never deleted by `ensure` |
| CX1-3 | transient 2PC prune could orphan pub markers | closed by removal: no markers |
| CX1-4 | non-2PC release deleted after a transient classification | closed by removal |
| CX1-5 | transient owner/revoke failures guarded as foreign | closed by removal: no guards |
| CX1-6 | tests did not prove preservation across deferral | replaced: new tests pin write-once reuse (same inode/mtime), refusal without mutation, crash-left temp swept, sweep keep/remove set, per-directory latch |

## Lens table

| # | Lens | Status |
|---|---|---|
| 1 | Crash between durable steps | holds — temp is `fsync`ed before the link; a crash leaves either no target plus a temp (swept), or a complete target; a target corrupted by power loss fails verify (fallback) and is removed by the next process's sweep |
| 2 | Restore/rollback/migration | not applicable — files derive from current settings, not store state; a restored data root re-derives them |
| 3 | Old binaries / version fences | holds — old builds wrote `_o9_profile/`, which the new code never reads or deletes (legacy residue; removed by hand on this machine 2026-12-19); receipt/digest formats unchanged |
| 4 | Every path | holds — the only production path is the factory resolver (scan, worker prepare, handoff domain); `resolve_o9_runtime_command_argv` follows the same code |
| 5 | Concurrency/shutdown | holds — concurrent `ensure` converges via the no-overwrite link (8-thread test); the sweep latch is under a lock and runs before the first ensure for that directory; nothing to clean at shutdown |
| 6 | Authority/identity | holds — a config file's identity is its content digest, verified on every use; same-user writers are inside the declared trust boundary |
| 7 | Fail closed at limits / unknown | holds — over-size payload, unreadable/odd target, link errors ⇒ `None` (fallback); on a volume without hard-link support (FAT, some ReFS) every run falls back — fail-closed, noted as a limit |
| 8 | What left | holds — the settings env (may include the API key) is written only inside the owner-only data root and passed by path, never on the command line; it persists until a sweep after it changes (accepted in the design) |
| 9 | World outside the daemon | holds — a junction/symlink at `review_run`, `o9_config` or the target is refused (tests) |
| 10 | Evidence/oracles | holds — each negative has a positive twin; e2e tests use the compiled host and count spawns; RED observed before implementation (ImportError; argv still pointing at `_o9_profile`) |
| 11 | Document agrees | holds — design, plan and this note agree; the plan's test-placement deviation is recorded above |

## Verification

Windows, `uv.lock` environment, `LOCALAPPDATA` on a trusted directory, `PYTHONDONTWRITEBYTECODE` unset: ruff clean; `mypy src tests` clean (674 files); `tests/architecture` + `test_sp4_review_host_profile.py` + `test_sp4_o9_config_store.py` + `test_sp4_remed_a_o9_daemon.py`: 548 passed, 4 skipped. Full SP4 set at `4ae2e966` (`tests/architecture` + host_profile, o9_config_store, review_admission, review_input, review_commit_restore, m2_rehearsal, remed_a_o9_daemon): Python 3.11.9 (separate worktree, own `.venv` from `uv sync --locked --python 3.11`) 627 passed, 4 skipped; Python 3.14.3 627 passed, 4 skipped.

Unexplained observation (not reproduced): one earlier run of the same set at `09819bdc`, made while two other test runs and a reviewer agent loaded the machine, failed nine `test_s2_r9..r19` probe-script tests in `test_sp4_review_host_profile.py` (`pytest.raises` regex mismatches, a `timeout` cleanup observation). Each passes alone, the file passes alone, and `tests/architecture` + the file pass on 3.11; the full set passed on both versions on a quiet machine. Recorded as a possible load-sensitive flake for the reviewer to weigh.

## Independent review round 1 (subagent, 2026-12-19) — no blocking findings

| ID | Sev | Finding | Disposition |
|---|---|---|---|
| IR1-1 | P2 | sweep keep-set is per call: a second process sharing `o9_config/` with another payload could delete the first process's live file or in-flight temp | **Premise checked:** every caller of the resolver is inside the daemon process (`daemon_entry`, `_daemon_session*`, `_daemon_restore`), and the data-root single-owner lock excludes a second daemon. Hardened anyway: a temp is removed only if its writer pid is ours (no ensure for the directory can precede its sweep) or no longer alive (`pid_is_alive_os`, unknown ⇒ keep). Documented limit: one settings payload per data root at a time; after a key change a still-running old process is not expected (single owner). Test: `test_sweep_keeps_live_writers_temp_and_reports_failure` |
| IR1-2 | P3 | latch set even when the sweep failed (errors swallowed) | fixed — `sweep_o9_config_dir` returns `False` when listing or an intended unlink fails; the latch is set only on `True`. Test: `test_sweep_once_per_directory` (dir `d`) |
| IR1-3 | P3 | a wrong-bytes target is never healed within a process | accepted, documented: `ensure` never deletes a target; such a file means fallback for every run until the next process's sweep removes it (if it carries our name and fails its digest) — fail-closed by design |
| IR1-4 | P3 | dead orphan-sink state in `_o9_scratch_win32.py` | fixed — the sink list and unreachable branch are removed; retained handles go to `_FALLBACK_ORPHAN_HANDLES` with a comment stating they are held until exit. The thread-local create-hook seam is kept (still read by `_scratch_pin.create_exclusive_regular_child`; it has no setter today and returns `None`s) |
| IR1-5 | P3 | `test_s2_r11_f2` no longer incidentally checks "module loaded after the probe import" | holds — its step 1 removes a loaded module (`review_profile`) from the snapshot and expects the fail-closed `RuntimeError`, which is exactly the "loaded but unrecorded" case; only the incidental ordering dependency was removed |

## Codex review round 1 of the redesign (CX2, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r1-review.md`) — CHANGES REQUESTED

One rule closes CX2-1, CX2-2 and CX2-6 together (they are one class, the CX1-4 class in a new form): **the sweep deletes only on positive evidence that the entry is not live work; anything inconclusive is kept.** The design gained an amendment section stating this (`docs/superpowers/specs/2026-12-19-o9-config-content-addressed-design.md`, "Amendment after review").

### CX2-1 (P2) — unreadable kept digest treated as corrupt
- **Invariant:** a kept digest may be deleted only after its contents were read and shown not to hash to its name.
- **Fix:** `_digest_confirmed_corrupt` is tri-state: `True` (read back and mismatched, or size over the payload limit — we never write such a file), `None` (read failed: kept, sweep returns `False` so it is retried), `False` (matches).
- **Sibling sweep:** non-kept digests are deleted by name alone (not live: no request in this process used them, and no other process writes this directory); temps → CX2-6; `verify_o9_config_file` never deletes (a read failure only means fallback). Checked fine: `ensure` deletes only its own temp.
- **Tests:** `test_sweep_keeps_kept_digest_it_cannot_read` (simulated sharing violation keeps both files and reports failure; positive twin removes the confirmed mismatch).

### CX2-2 (P2) — sweep retry could delete a same-process writer's temp or digest
- **Invariant:** cleanup never deletes a temp or digest that live work in this process may still use.
- **Fix:** own-pid temps are never deleted while the process lives (`pid_confirmed_dead_os` returns `False` for our pid); the keep set passed to every sweep is the union of all names this process has requested for that directory (`_KEPT`), so a retry with another payload keeps the first.
- **Sibling sweep:** initial `listdir` failure + concurrent ensure (temp has our pid: kept); persistent unlink failure (retries delete only dead writers' temps and never-requested digests); interruption between temp close and link (temp kept until a later process confirms our pid dead). A temp left by a crashed process whose pid is later reused by the next daemon is kept (harmless residue, a few bytes).
- **Tests:** `test_ensure_crash_after_temp_write_then_sweep` (own temp kept; removed once the writer is confirmed dead), `test_retry_sweep_keeps_every_digest_this_process_used`.

### CX2-3 (P2) — reads of existing files not bounded
- **Invariant:** verification and corruption detection read at most the payload limit (plus one chunk) from disk.
- **Fix:** `resolve_pinned_file_and_bytes` gained `max_bytes` (Windows: `win_read_handle_bytes(max_bytes=)`; POSIX: `read(max_bytes + 1)` then refuse); the store passes `_MAX_TEXT_FILE_BYTES` for verify and sweep; the sweep classifies an over-limit kept digest by `lstat` size without reading it.
- **Sibling sweep:** the other 21 callers of `resolve_pinned_file_and_bytes` keep the default (`None`, unchanged behaviour) — they read profile/receipt inputs already size-checked by their callers; `_profile_seal.py:496` and `host_probe.py:217/247` read pinned executables/seals by design (outside this change, unchanged).
- **Tests:** `test_oversize_files_are_bounded` (exact limit accepted, limit+1 refused, oversize file named like an in-limit payload: verify reads with `max_bytes`, sweep removes it), `test_resolve_pinned_file_and_bytes_honours_max_bytes`.

### CX2-4 (P2) — removed mixed-purpose test took live receipt coverage with it
- **Invariant:** deleting obsolete lifecycle tests keeps every assertion about surviving behaviour.
- **Fix:** the Win32 deadline-detail block is ported verbatim as `test_win32_deadline_detail_codes_parse_strictly_and_drive_receipt_verdict` (positive `n1`/`n42` verified; empty, `0`, `000`, superscript, Arabic-Indic, 5,000 digits → `UNSUPPORTED`/`probe_failed`, no `ValueError`).
- **Sibling sweep:** scanned every removed test body for surviving APIs (`verify_review_host_receipt`, `rv_mod.*`, `_is_valid_*`, `probe_o9_hosts.*`, `review_profile.*`, `match_receipt_command_argv`, `build_default_o9_profile_binding`, `resolve_pinned_file_and_bytes`, `PinnedScratchDir`, `create_exclusive_regular_child`). Only this test asserted surviving behaviour; the others use `PinnedScratchDir`/`create_exclusive_regular_child` only as fixtures for stage machinery (`create_exclusive_regular_child` keeps its own direct test at `test_sp4_review_host_profile.py`, "create_exclusive_regular_child" block).

### CX2-5 (P3) — test assumed pid 1 is dead
- **Invariant:** a cleanup test controls the liveness observation its expectation depends on.
- **Fix:** every sweep test that has temps patches `pid_confirmed_dead_os`; `test_sweep_keeps_temps_unless_writer_confirmed_dead` covers live, dead, query-error, own and out-of-range pids. `test_pid_confirmed_dead_os_is_conservative` checks the real helper (own pid, 0, negative → `False`; a child that exited → `True`).

### CX2-6 (P3) — unknown process state could authorize deletion
- **Invariant:** a temp is a dead writer's only when the writer's absence is established.
- **Fix:** new `pid_confirmed_dead_os` (OS adapter) returns `True` only for Windows `ERROR_INVALID_PARAMETER` / an exited process, or POSIX `ProcessLookupError`; every other outcome is `False`. `pid_is_alive_os`, whose `False` mixed "dead" and "unknown", had no remaining caller and is removed.

### Lens table (this round's fix surface)

| # | Lens | Status |
|---|---|---|
| 1 | Crash between durable steps | holds — a crash leaves an own-pid temp, kept until a later process confirms the pid dead |
| 2 | Restore/rollback/migration | holds — a restored oversize/garbled digest is classified by size or bounded read |
| 3 | Old binaries | not applicable — no format change |
| 4 | Every path | fixed here — verify and sweep both bounded; all sweep branches require evidence |
| 5 | Concurrency/shutdown | fixed here — retries keep own temps and every requested digest (CX2-2) |
| 6 | Authority/identity | holds — liveness authority is the OS's positive answer only |
| 7 | Fail closed at limits / unknown | fixed here — inconclusive read or liveness keeps (CX2-1, CX2-6); size bounded (CX2-3) |
| 8 | What left | holds — kept residue is at most our own temps and unreadable files, inside the owner-only data root |
| 9 | World outside the daemon | holds — unchanged link/reparse refusal |
| 10 | Evidence/oracles | fixed here — controlled liveness (CX2-5), ported receipt matrix (CX2-4); the eight new or changed store tests fail against the previous source (observed) |
| 11 | Document agrees | fixed here — design amendment (sweep rules, retry, no logging) |

## Codex review round 2 (CX3, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r2-review.md`) — CHANGES REQUESTED

Codex closed CX2-1..5 and CX2-6 in part. The two P2 findings are the same rule as CX2 ("inconclusive keeps and retries"), applied at two points the round-2 fix missed: native argument conversion and metadata inspection.

### CX3-1 (P2) — an out-of-range pid escaped the Windows liveness check
- **Invariant:** an invalid or unrepresentable writer pid keeps the temp and lets the sweep continue.
- **Fix:** `pid_confirmed_dead_os` refuses any pid outside `1..2**31-1` before a native call (no `ctypes.ArgumentError`, no truncation into another pid on Windows or POSIX).
- **Sibling sweep:** the store's `int()` parse (any length, caught); POSIX `os.kill` overflow (now unreachable, range-checked); pid 0 and negative (refused). No other caller of the helper.
- **Test:** `test_out_of_range_writer_pid_is_kept_by_the_real_helper` uses the real helper (no mock): `2**31`, `2**32`, `2**32 + own pid`, `10**40` → `False`; a sweep with 40-digit, `2**32 + own pid` and `0` temps completes, returns `True` and keeps them. The mocked test from round 2 stays for the live/dead/error branches.

### CX3-2 (P2) — metadata inspection failure consumed the latch
- **Invariant:** inconclusive inspection of any entry keeps it and leaves the sweep eligible to retry.
- **Fix:** `_plain_regular_size` reads `lstat` once: not-found → `None` (gone); a confirmed non-regular or reparse entry → `None`; any other `OSError` propagates and the sweep keeps the entry and returns `False`. The reparse check uses that same `lstat` result (the old second `lstat` inside `is_reparse_or_symlink` mapped its own errors to "reparse", which the sweep treated as a confirmed skip).
- **Sibling sweep:** file vanishing between listing and inspection (`None`, fine); confirmed directories and junctions (skipped without forcing retries); read failure after metadata (round-2 tri-state, unchanged); `listdir` failure (already `False`).
- **Test:** `test_metadata_failure_keeps_file_and_leaves_latch_unset` (denied `lstat` keeps the corrupt current digest, `ensure` fails closed, the next materialization's sweep retries, repairs it and `ensure` writes the right bytes).

### CX3-3 (P3) — a concurrent Windows reader could strand the publisher's temp
- **Invariant:** a successful publish leaves no temp name behind.
- **Fix:** one process-wide store lock covers `ensure` (link, temp unlink, verify) and the sweep, so no store reader can hold the published file between a link and its temp unlink. Cross-process readers do not exist (single owner), and launch-time readers only receive a path after `ensure` returns.
- **Sibling sweep:** concurrent identical payloads (serialized; second finds the target and verifies); sweep during a publish (serialized); a failed temp unlink for another reason (temp kept; a later process removes it once our pid is confirmed dead).
- **Test:** `test_store_operations_serialize_so_publish_leaves_no_temp` starts an `ensure` and a sweep from inside the publisher's `os.link`; both stay blocked until the publisher finishes, and no temp remains.

### Lens table (this round's fix surface)

| # | Lens | Status |
|---|---|---|
| 1 | Crash between durable steps | holds — unchanged write order |
| 2 | Restore/rollback/migration | not applicable — no stored state added |
| 3 | Old binaries | not applicable — no format change |
| 4 | Every path | fixed here — both sweep inputs (pid text, metadata) now classify inconclusive explicitly |
| 5 | Concurrency/shutdown | fixed here — single store lock (CX3-3); the lock is never held while calling out of the store |
| 6 | Authority/identity | holds — pid identity never truncated (CX3-1) |
| 7 | Fail closed at limits / unknown | fixed here — out-of-range pid and metadata errors keep and retry |
| 8 | What left | fixed here — no stranded temp copy of the settings after a concurrent publish |
| 9 | World outside the daemon | holds — reparse/link classification unchanged in effect |
| 10 | Evidence/oracles | fixed here — the pid test uses the real helper; all three new tests fail on the previous source (observed) |
| 11 | Document agrees | fixed here — design amendment adds the store lock, metadata and pid-range rules |

## Codex review round 3 (CX4, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r3-review.md`) — CHANGES REQUESTED, P3 only

Codex closed CX3-1, CX3-2 and the CX2 class; CX3-3 was closed on the daemon path but not at the store interface.

### CX4-1 (P3) — direct `verify` and `sweep` bypassed the store lock and the keep set
- **Invariant:** every public store operation runs under the store lock, and every deleting operation keeps all digests this process has requested.
- **Fix:** lock-required bodies are private (`_ensure_locked`, `_verify_locked`, `_sweep_locked`, `_kept_locked`); every public entry point (`ensure_o9_config_file`, `verify_o9_config_file`, `sweep_o9_config_dir`, `sweep_o9_config_dir_once`) takes `_STORE_LOCK`, and both sweeps pass the accumulated keep set. `ensure` calls `_verify_locked` (no re-entry on the non-reentrant lock).
- **Sibling sweep:** `prepare_o9_config_dir` and `o9_config_name` read or create no config file (no lock needed); `_receipt_verify` calls only `sweep_o9_config_dir_once` and `ensure_o9_config_file`; no other module imports the store.
- **Tests:** `test_every_public_store_entry_point_waits_for_a_publish`, `test_direct_sweep_keeps_digests_this_process_requested` (disjoint keep set keeps the requested digest).

### CX4-2 (P3) — serialization test did not prove entry, exclusion or completion
- **Invariant:** a concurrency test shows each participant reached the contested lock, stayed excluded during the publish, and then finished successfully.
- **Fix:** the test swaps in a lock that counts waiting threads. From inside the publisher's `os.link` it starts `ensure`, `verify`, `sweep` and `sweep_once`, then waits until all four are waiting on the lock and none has a result. Afterwards every thread must have ended with no exception: `ensure` returns the path, `verify` is `True`, `sweep` is `True`, `sweep_once` returns. The digest holds the payload and no temp remains. The old timed-join test is replaced.
- **Evidence:** against the previous source the new test fails (verify and sweep never wait on the lock), as does the keep-set test.

### Lens table (this round's fix surface)

| # | Lens | Status |
|---|---|---|
| 1 | Crash between durable steps | not applicable — no write-order change |
| 2 | Restore/rollback/migration | not applicable |
| 3 | Old binaries | not applicable |
| 4 | Every path | fixed here — all four public entry points lock; both sweeps use the keep set |
| 5 | Concurrency/shutdown | fixed here — no unlocked reader or deleter remains; the lock is non-reentrant and never re-entered (`ensure` → `_verify_locked`) |
| 6 | Authority/identity | holds |
| 7 | Fail closed at limits / unknown | holds — unchanged classification |
| 8 | What left | holds — stranded-temp window closed at every entry point |
| 9 | World outside the daemon | holds |
| 10 | Evidence/oracles | fixed here — entry, exclusion, completion and results all asserted |
| 11 | Document agrees | holds — the design amendment already states one lock for `ensure`, `verify` and sweep; the code now matches it |

## Codex review round 4 (CX5, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r4-review.md`) — CHANGES REQUESTED, one P3

Codex closed CX4-2 and the locking half of CX4-1.

### CX5-1 (P3) — direct `ensure` did not register the digest it returned
- **Invariant:** every digest the store hands out stays protected from this process's later sweeps.
- **Fix:** `ensure_o9_config_file` records the returned name in the keep set under the same lock, for a fresh publish, a verified reuse, and a losing publisher that verified the winner. A failed `ensure` registers nothing (a bad target stays subject to the confirmed-corruption rule).
- **Sibling sweep:** the only other path that hands out a config path is `_receipt_verify.materialize_o9_runtime_command_argv`, which goes through `ensure` (and pre-registers through `sweep_o9_config_dir_once`); both sweeps read the keep set; `verify_o9_config_file` returns a boolean, not a path to keep (no registration needed).
- **Test:** `test_direct_ensure_protects_the_digest_it_returns` begins with direct `ensure` (publish, reuse, lost race), then runs a direct sweep and the first once-sweep with a disjoint keep set; all three digests remain and an unrelated, never-requested digest is removed (positive control). Fails against the previous source (observed).

### Lens table (this round's fix surface)

| # | Lens | Status |
|---|---|---|
| 1–3 | Crash / restore / old binaries | not applicable — in-memory keep set only |
| 4 | Every path | fixed here — every path that returns a config path registers it |
| 5 | Concurrency/shutdown | holds — registration happens under the store lock, before the path is returned |
| 6 | Authority/identity | holds |
| 7 | Fail closed at limits / unknown | holds — failed ensure registers nothing |
| 8 | What left | holds — the keep set grows only by names this process used; it does not outlive the process |
| 9 | World outside the daemon | holds |
| 10 | Evidence/oracles | fixed here — the test starts from direct `ensure`, covers all three success modes, with a positive control |
| 11 | Document agrees | holds — the design amendment's keep set is "every name this process has requested"; `ensure` now contributes to it |

## Codex review round 5 (CX6, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r5-review.md`) — CHANGES REQUESTED, one P3

Codex closed CX5-1 for one spelling of the directory.

### CX6-1 (P3) — Windows directory aliases bypassed the keep set and latch
- **Invariant:** protection and the once-per-directory latch belong to the physical directory, whatever path names it.
- **Fix:** `_dir_identity` keys `_KEPT` and `_SWEPT` by `os.stat` `(st_dev, st_ino)` instead of the normalized resolved path string. An identity that cannot be read (stat error, not a directory, inode 0) is inconclusive. In that case a direct sweep deletes nothing and returns `False`, the once-sweep leaves the latch untouched, and `ensure` returns `None` because it could not protect the path.
- **Sibling sweep:** every reader of `_KEPT`/`_SWEPT` goes through `_kept_locked`, the only place a key is built; `ensure`, both sweeps. Distinct directories have distinct identities (asserted). Sweeping through a junction or symlink spelling now shares protection, but the pinned reader refuses to read a kept digest through a reparse point. That digest is inconclusive: it is kept and the sweep reports `False` (retry), which is the fail-closed outcome. The extended-length spelling is a plain path and sweeps normally. The production path uses one spelling (`rt.root.root` → `prepare_o9_config_dir`), which refuses a linked `review_run` or `o9_config`.
- **Tests:** `test_directory_aliases_share_protection_and_latch` (ensure through the original, sweep through junction/symlink and extended-length aliases; requested digest kept, unrequested control removed, distinct directories differ), `test_once_sweep_through_alias_keeps_digest_ensured_through_original` (ensure via alias, first once-sweep via original), `test_unknown_directory_identity_deletes_nothing`. All three fail against the previous source (observed).

### Lens table (this round's fix surface)

| # | Lens | Status |
|---|---|---|
| 1–3 | Crash / restore / old binaries | not applicable — in-memory state only |
| 4 | Every path | fixed here — one key builder for all entry points |
| 5 | Concurrency/shutdown | holds — identity read under the store lock |
| 6 | Authority/identity | fixed here — physical identity instead of a path spelling |
| 7 | Fail closed at limits / unknown | fixed here — unknown identity deletes nothing and `ensure` fails closed |
| 8 | What left | holds |
| 9 | World outside the daemon | fixed here — junction/symlink/extended-length spellings share state; reads through reparse points stay refused |
| 10 | Evidence/oracles | fixed here — cross-alias tests with positive controls, on the real filesystem |
| 11 | Document agrees | fixed here — design amendment states the physical key |

## Codex review round 6 (CX7, `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r6-review.md`) — CHANGES REQUESTED, one P3 (test only)

Codex: CX6-1 closed as a class; zero P1/P2; no remaining defect in the production daemon path or the separately callable store API. The one finding is in the new test.

### CX7-1 (P3) — POSIX alias test expected ensure through a symlink to succeed
- **Invariant:** cross-platform tests use spellings the pinned reader supports and assert fail-closed where it refuses a linked parent.
- **Fix:** `test_ensure_through_alias_and_once_sweep_both_directions` gives each case its own unswept directory. For a junction/symlink it asserts `ensure` through the link fails closed, then ensures through the original and runs the first once-sweep through the link. On Windows it also ensures through the extended-length spelling and once-sweeps through the original. In every case the digest survives.
- **Also (coverage note in the review):** `test_once_sweep_latch_is_shared_by_every_spelling` consumes the latch through the original, adds a stale digest, and shows a once-sweep through every alias does not run again. It also shows that a once-sweep with unknown identity leaves the latch unset and the next once-sweep, with identity restored, runs and removes the stale digest.
- **Sibling sweep:** no other test ensures through a link; `test_directory_aliases_share_protection_and_latch` already treats a linked-parent read as inconclusive.
- **Evidence:** both tests fail against the store before CX6-1 (`6abea172`), run in a separate worktree. The first draft of the both-directions test passed there, because one shared directory consumed the latch in its first case, and was restructured.

### Lens table (this round)

| # | Lens | Status |
|---|---|---|
| 1–3, 5–8 | — | not applicable — test-only change |
| 4 | Every path | holds — each spelling and direction exercised separately |
| 9 | World outside the daemon | fixed here — POSIX symlink case asserts the pinned reader's refusal |
| 10 | Evidence/oracles | fixed here — per-case fresh directories; latch sharing and unknown-identity retry asserted on once-sweeps |
| 11 | Document agrees | holds |

## Codex review round 7 (`docs/reviews/2026-12-19-sp4-o9-config-store-codex-r7-review.md`) — VERDICT: APPROVE

0 P1, 0 P2, 0 P3 for `83398d6a..0082d821`. CX7-1 is closed, including the latch-coverage note. Codex found no remaining demonstrated defect in the production daemon path or the store API under the declared trust boundary. Known limits remain as documented: retained own-pid temps and Win32 orphan handles. Codex's approval does not cover the pending reseal or the full regression gates. This note does not claim owner acceptance.
