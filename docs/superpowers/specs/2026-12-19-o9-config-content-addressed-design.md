# O9 review config files: content-addressed, write-once (redesign)

Date: 2026-12-19. Branch: `sp4_review_promotion` (head `70327527`). Owner decision: approach 1 (below), 2026-12-19.
Supersedes the stage-directory cleanup design described in `docs/notes/2026-12-06-sp4-0-o9-cleanup-hardening.md` for the two staged config files only.

## Why

The post-session skill review (SP4) launches Claude Code headless with two small config files passed by path: `--settings=<settings.json>` (env derived from `~/.claude/settings.json`, may hold the provider API key) and `--mcp-config=<empty_mcp.json>` (`{"mcpServers":{}}`). Today each run creates a fresh directory `<data_root>/review_run/_o9_profile/res-<pid>-<rand>/`, stages both files into it, and deletes the directory when the run's fingerprint object is finalized; a prune pass reclaims directories left by crashed daemons.

That lifecycle is implemented in eight modules, `src/superbrain/adapters/harness/_receipt_stage*.py` (~4,800 lines), with two-phase delete-on-close reclaim, publication/reclaim/empty-scope marker files, `.foreign-*.guard` files and pending-cleanup registries. It has gone through about 82 review/fix rounds (latest: Codex R1 on `70327527`, 2 P1 + 4 P2, `docs/reviews/2026-12-19-sp4-o9-1604-codex-r1-review.md`); each round's guards produced new findings on adjacent paths. Review Lens ("when a class keeps coming back") calls for a simpler design instead of round 83.

## Goal

Replace the per-run staged directory and its cleanup machinery with immutable, content-addressed config files that are written once, verified before every use, never deleted per run, and garbage-collected by one simple sweep.

## Safety boundary (decided with approach 1)

- The files live inside the verified data root, whose strict-ACL preflight already excludes writers other than the owner user (plus SYSTEM/Administrators). A process running as the same user is treated as equivalent to the daemon: it can read `~/.claude/settings.json` and the store anyway. Defending these files against same-user tampering races is **out of scope**.
- Two invariants remain, and the design must hold them on every path:
  1. **Never launch with wrong content:** the bytes at the path passed to the host equal the bytes the daemon derived for this run, checked immediately before the argv is materialized.
  2. **Never delete what does not carry our name in our directory:** deletion touches only regular, non-reparse files in the dedicated directory whose names match our exact patterns; anything else is left untouched and reported once in the log (static code, no paths from input).

## Design

### Location and naming

- Directory: `<data_root>/review_run/o9_config/` (created with `mkdir(parents=False, exist_ok=True)` after `review_run/` exists; refuse if either is a reparse point/symlink or not a directory — reuse `is_valid_non_symlink_dir` / `is_reparse_or_symlink` from `_scratch_pin.py`).
- Final file name: `<sha256-hex-of-bytes>.json` (64 lowercase hex). The same name serves every run and every profile that derives identical bytes. `settings.json` and `empty_mcp.json` become two such files.
- Temp file name: `.tmp-<pid>-<uuid4hex>.json`.
- On POSIX, files are created `0600`; the directory inherits the data root's private mode (`0700` if created).

### Writing (`ensure_o9_config_file(dir, payload) -> Path | None`)

1. Compute `name = sha256(payload).hex() + ".json"`; `target = dir / name`.
2. If `target` exists: verify it (see "Verify"). Valid → return `target`. Invalid → return `None` (the caller fails closed; the review takes the existing fallback path) and log `o9_config_mismatch`. Do not overwrite or delete it on this path.
3. Otherwise write `payload` to a new temp file with exclusive create (`O_CREAT|O_EXCL`, binary, not inheritable), `fsync`, close.
4. Publish without overwrite: an atomic rename/link that fails if `target` exists (Windows: `os.rename`; POSIX: `os.link(tmp, target)` then unlink tmp — the builder may pick one primitive that is no-overwrite on both). On POSIX also `fsync` the directory.
5. If publish fails because `target` now exists (another run won the race): unlink our temp file, then verify `target` as in step 2.
6. Any other `OSError` → unlink our temp file if it exists (best effort) and return `None`.

### Verify (before every use)

`verify_o9_config_file(target, expected_payload) -> bool`: target is a regular file, not a symlink/reparse point (use the existing no-follow pinned read `resolve_pinned_file_and_bytes` or equivalent), its bytes equal `expected_payload`, size bounded (reuse the existing small-file limit). `materialize_o9_runtime_command_argv` calls `ensure_o9_config_file` (which verifies) for each staged item and substitutes the returned absolute path into the argv token exactly as today (`prefix + str(path)`). `match_receipt_command_argv` and the profile-config digest are unchanged: the receipt placeholders `<ISOLATED_SETTINGS_JSON>` / `<EMPTY_MCP_JSON>` still resolve to a pinned regular file, and the digest already uses fixed tokens (`staged-settings.json`, `staged-empty-mcp.json`), not the path. No new O9 native measurement is needed.

### Lifetime and garbage collection

- No per-run cleanup. `attach_o9_stage_cleanup` and its `weakref.finalize` binding go away.
- `sweep_o9_config_dir(dir, keep_names)` runs **once per resolved `o9_config` directory per process** (latch keyed by the directory's resolved path; in production there is one data root per daemon, so this is once per daemon process; tests with several data roots need no reset seam), at the first materialization for that directory, before any file is ensured, under a module-level lock (the data-root single-owner lock already excludes a second daemon). The latch is set only when the sweep actually runs: a resolve that fails earlier (e.g. `verify_o9_runtime_spec` returns `None`) does not consume it. `keep_names` = the names derived for that run. *(Builder-check call, 2026-12-19.)*
- The sweep lists `dir` once and, for each entry:
  - name matches `.tmp-<pid>-<hex>.json` and is a regular non-reparse file → unlink;
  - name matches `<64 hex>.json`, is a regular non-reparse file, and is not in `keep_names` → unlink (old key/config; these bytes are reproducible derivations, not user data);
  - name matches `<64 hex>.json`, is in `keep_names`, but its bytes do not hash to its name (e.g. power loss before the data was durable) → unlink so the next ensure rewrites it;
  - anything else (other names, directories, links, reparse points) → leave untouched, log `o9_config_unexpected_entry` once per sweep.
- Unlink failures are ignored (logged once); the next daemon start retries. Nothing else retries, and there is no pending registry.

#### Amendment after review (independent IR1, Codex CX2; 2026-12-19) — supersedes the sweep bullets and log codes above

- **Deletion needs positive evidence; inconclusive keeps.** A temp is removed only when its writer pid is another process the OS confirms is gone (`pid_confirmed_dead_os`: Windows `ERROR_INVALID_PARAMETER` or an exited process; POSIX `ProcessLookupError`). Temps of this process's own pid are never removed while it lives. A kept digest is removed only on a confirmed mismatch: it reads back (bounded) and does not hash to its name, or its size exceeds the payload limit (we never write one that large). A read failure keeps it.
- **Bounded reads.** Every read of an existing config file (verify and sweep) is bounded by the payload limit (`resolve_pinned_file_and_bytes(..., max_bytes=)`).
- **Retry and keep set.** The sweep reports failure (directory not listable, kept digest unreadable, unlink failed) and the latch is set only after a successful sweep, so a later materialization retries. Retries cannot hurt live work: the keep set is the union of every name this process has requested for that directory, and own-pid temps are kept.
- **One store lock per process.** `ensure`, `verify` and the sweep run under one module lock, so no reader of the store holds the published file between a publisher's link and its temp unlink (on Windows such a reader would block the unlink). Launch-time readers get a path only after `ensure` returns. Metadata that cannot be read (`lstat` error other than not-found) is inconclusive: the entry is kept and the sweep reports failure. A writer pid outside `1..2**31-1` is never treated as dead.
- **Directory identity.** The keep set and the latch are keyed by the directory's physical identity (`st_dev`, `st_ino` from `os.stat`), so every spelling of the same directory (junction, symlink, Windows extended-length path) shares them. If the identity cannot be read, nothing is deleted, the latch is untouched, and `ensure` fails closed (it cannot protect the path it would return). *(Supersedes the "resolved path" key in the sweep bullet above.)*
- **No logging.** The implementation plan chose no log output for the store (planner call); the log codes named above are not emitted. Outcomes are visible through the resolver's fallback.

### Legacy directory

`<data_root>/review_run/_o9_profile/` from earlier builds is no longer written. The new code does not touch it (no reclaim of old marker/guard files). Documented as known residue; the owner can delete it by hand. *(The builder may propose a one-shot best-effort removal of only our known legacy names; not required.)*

### Code changes

- New module `src/superbrain/adapters/harness/_o9_config_store.py` (target well under 200 lines): `ensure_o9_config_file`, `verify_o9_config_file`, `sweep_o9_config_dir`, the once-per-process latch.
- `_receipt_verify.py`: `materialize_o9_runtime_command_argv` (and `resolve_o9_runtime_command_argv`, which has no outside caller) takes the config directory instead of `stage_dir` and uses the new module; keep exporting `verify_review_host_receipt` (used by `scripts/_m2_helpers.py`); remove the re-exports of the stage API (`prepare_exclusive_o9_stage_dir`, `release_o9_stage_dir`, `prune_stale_o9_stage_dirs`, `stage_o9_runtime_file`, `attach_o9_stage_cleanup`, `_prune_stale_o9_stage_dirs_locked`, etc.) and their `__all__` entries.
- `composition/_daemon_handoff_factory.py`: replace `prepare_exclusive_o9_stage_dir(review_run_root / "_o9_profile")`, the `release_o9_stage_dir` on failure and `attach_o9_stage_cleanup` with: create `review_run/o9_config/`, run the sweep latch, materialize. Keep the existing root checks and the `None` → fallback behaviour.
- Delete `_receipt_stage.py`, `_receipt_stage_ops.py`, `_receipt_stage_registry.py`, `_receipt_stage_win32.py`, `_receipt_stage_win32_absent.py`, `_receipt_stage_win32_child.py`, `_receipt_stage_win32_handles.py`, `_receipt_stage_win32_ops.py`. Keep `_scratch_pin.py` / `_scratch_win32.py` (used by other modules); remove only helpers that become unused, and only after grep shows no other caller.
- Commit `70327527` (#1604 fix) is superseded; its code disappears with the deleted modules. Its fix note and the Codex R1 review stay as history.

### Tests

- Remove tests in `tests/integration/test_sp4_review_host_profile.py` that exercise the deleted stage machinery (tests importing `_receipt_stage*` or calling `prepare_exclusive_o9_stage_dir` / `release_o9_stage_dir` / `prune_stale_o9_stage_dirs` / `stage_o9_runtime_file`, including the v1–v81 `#NNNN` stage tests and their helpers). Tests of other O9 behaviour in that file (process tree, receipts, profile digest, isolated home, argv matching) stay.
- New test file `tests/integration/test_sp4_o9_config_store.py`, each negative with a positive twin:
  - first ensure writes `<digest>.json` with exact bytes and returns that path; second ensure reuses it (no rewrite: same physical id and mtime);
  - existing target with wrong bytes → `None`, file untouched; a symlink/reparse point or directory at the target name → `None`, untouched;
  - concurrent ensure from two threads → both return the same valid path, no temp left;
  - simulated crash after the temp write (temp left) → sweep removes it; the target is never partially visible;
  - sweep keeps current names, removes old-digest and corrupt-current files, leaves foreign names, subdirectories and links, and runs once per process;
  - end-to-end through `materialize_o9_runtime_command_argv` and the default daemon factory: argv tokens point at `o9_config/<digest>.json`, `match_receipt_command_argv` accepts, the profile-config digest is unchanged versus the current receipt; a mismatching file → factory returns `None` (fallback), no spawn.
- Seals: `.verification/task9-seal.json` (the only in-repo seal; add the new test file to both `files` and `selectors`) and the out-of-repo remediation seal kept by the SP4 reviewer workflow (`~/.gemini/antigravity/brain/c3b9a06f-88c1-428c-8aa7-b2fc16923deb/scratch/sp4-remediation-test-seal.json`) change with the test files; reseal only after the independent review approves. Update the test-name references in `scripts/gate.py` (`_HEAVY_FILE_COST_MS`) and `tests/architecture/test_sp4_remed_e_gate_f19.py` if file names or costs change.
- Independent of the stage API, launch already re-pins and re-checks the config-file digests just before spawn (`build_default_o9_profile_binding`, `_profile_binding.py`); that stays and keeps invariant 1 for late spawns.
- Gates: `tests/architecture/test_imports.py` (600-line limit, import rules), ruff, mypy strict, and the SP4 regression files (`test_sp4_review_host_profile.py`, `test_sp4_review_admission.py`, `test_sp4_review_input.py`, `test_sp4_review_commit_restore.py`, `test_sp4_m2_rehearsal.py`) on Windows with Python 3.11 and 3.14.

## Non-goals

- No change to the O9 host receipt format, profile digest, process-tree containment, isolated home or INPUT_DIR/SCRATCH_OUTPUT handling.
- No defence against same-user processes editing the data root.
- No inline JSON on the command line (it would expose the API key in the process command line).
- No migration of the legacy `_o9_profile/` directory.

## Anti-goals

- Reintroducing markers, guards, two-phase delete or retry registries for these files.
- Deleting anything in `o9_config/` whose name is not one of the two patterns above.

## Approaches considered

1. **Content-addressed write-once files (chosen).** Removes the cleanup state machine; correctness reduces to "verify bytes before use" and "delete only our names". Trade-off: a copy of the settings env (possibly an API key) stays in the private data root until a sweep after the key changes; the original is already on disk in `~/.claude/settings.json`.
2. **Per-run directory with one retry-state record of pinned identities** (Codex R1 suggestion). Keeps the existing tests partly, but keeps conditional deletion, crash reclaim and prune — the class that produced 82 rounds.
3. **Inline JSON in argv.** No files at all, but leaks the key through the process command line and needs a new native O9 receipt. Rejected.

## Left to the builder

- Exact no-overwrite publish primitive per OS, and which existing file-size limit constant to reuse.
- Log code names (static), and whether the once-per-process latch lives in the module or in the factory.
- Whether to offer the optional legacy-directory cleanup (default: no).
