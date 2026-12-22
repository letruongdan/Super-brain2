# O9 Content-Addressed Config Files Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the per-run O9 stage directory and its 8-module cleanup machinery with write-once, content-addressed config files verified before every use.

**Architecture:** A new `_o9_config_store.py` owns `<data_root>/review_run/o9_config/<sha256>.json`: ensure (temp + no-overwrite hard link), verify (pinned read, exact bytes), and a once-per-directory sweep. `_receipt_verify.materialize_o9_runtime_command_argv` and the daemon factory switch to it; `_receipt_stage*.py` and their tests are deleted.

**Tech Stack:** Python 3.11/3.14, pytest, ruff, mypy strict; Windows primary, POSIX supported.

**Spec:** `docs/superpowers/specs/2026-12-19-o9-config-content-addressed-design.md` (approved 2026-12-19).

Worktree: `C:/Users/letru/.gemini/antigravity/worktrees/Super-brain2/sp4_review_promotion`, branch `sp4_review_promotion`, base `83398d6a`.

## Global Constraints

- Every `src/` file ≤ 600 lines (`tests/architecture/test_imports.py::test_no_src_file_is_over_600_lines`); line length 120.
- Final name `<64 lowercase hex sha256 of bytes>.json`; temp name `.tmp-<pid>-<uuid4 hex>.json`; directory `<data_root>/review_run/o9_config/`.
- Never overwrite an existing target; never delete outside `o9_config/` or any name not matching the two patterns.
- Wrong/unsafe target ⇒ return `None` (caller falls back); never launch with bytes other than the derived payload.
- No markers, guards, two-phase delete or retry registries.
- Receipt format, profile-config digest tokens (`staged-settings.json`, `staged-empty-mcp.json`) and `match_receipt_command_argv` unchanged.
- Keep exporting `verify_review_host_receipt` from `_receipt_verify.py` (used by `scripts/_m2_helpers.py`).
- Windows test runs: `LOCALAPPDATA` must point at a directory whose ancestors pass the strict ACL check (e.g. `C:\Users\letru\sb2-trusted-local\<dir>`) and `PYTHONDONTWRITEBYTECODE` must be unset (environment facts found 2026-12-19, not code requirements).
- Planner call: no logging (harness adapters have no logger); outcomes surface as `None` → existing fallback.

## Review Focus

1. A directory (or junction) already at `o9_config/<digest>.json` ⇒ `None`, left untouched — test in Task 1.
2. `o9_config` or `review_run` itself is a junction/symlink ⇒ `prepare_o9_config_dir` returns `None`, nothing created through it — test in Task 1.
3. Two threads ensure the same payload at once ⇒ same path, exact bytes, no temp left — test in Task 1.
4. Settings payload changes between two runs in one process (key rotation) ⇒ second run gets a new file; the old one survives until the next process's sweep (latch already consumed) — test in Task 1.
5. A target replaced with wrong bytes after a run ⇒ next materialization returns `None` (no spawn) — test in Task 2.

---

### Task 1: `_o9_config_store.py`

**Files:**
- Create: `src/superbrain/adapters/harness/_o9_config_store.py`
- Test: `tests/integration/test_sp4_o9_config_store.py`

**Interfaces:**
- Produces:
  - `O9_CONFIG_DIR_NAME: str = "o9_config"`
  - `o9_config_name(payload: bytes) -> str` — `hashlib.sha256(payload).hexdigest() + ".json"`.
  - `prepare_o9_config_dir(review_run_root: Path) -> Path | None` — `review_run_root` must be a valid non-symlink dir (`is_valid_non_symlink_dir`, `is_reparse_or_symlink` from `_scratch_pin.py`); `mkdir(parents=False, exist_ok=True)` of `review_run_root / O9_CONFIG_DIR_NAME`; re-check it is a valid non-symlink dir; POSIX `chmod 0o700` when created; returns the dir or `None` on any failure.
  - `verify_o9_config_file(target: Path, expected_payload: bytes) -> bool` — `resolve_pinned_file_and_bytes(target, error_msg=...)` (from `_profile_config_checks.py`); `BrainError`/`OSError` ⇒ `False`; bytes must equal `expected_payload`; `len(expected_payload) <= _MAX_TEXT_FILE_BYTES` (from `_common.py`) else `False`.
  - `ensure_o9_config_file(config_dir: Path, payload: bytes) -> Path | None` — spec steps 1–6; publish = `os.link(tmp, target)` (no-overwrite on NTFS and POSIX) then `os.unlink(tmp)`; POSIX directory `fsync` after the link; `FileExistsError` from the link ⇒ unlink tmp, verify target; temp created with `os.open(..., O_WRONLY|O_CREAT|O_EXCL|O_BINARY|O_NOINHERIT, 0o600)` (`getattr(os, name, 0)` for flags absent on the OS) and `os.fsync` before close.
  - `sweep_o9_config_dir(config_dir: Path, keep_names: frozenset[str]) -> None` — spec sweep rules; regular-file test via `os.lstat` + `stat.S_ISREG` and not reparse (`is_reparse_or_symlink`); every unlink in `try/except OSError: pass`.
  - `sweep_o9_config_dir_once(config_dir: Path, keep_names: frozenset[str]) -> None` — module `threading.Lock` + `set[str]` keyed by `os.path.normcase(str(config_dir.resolve()))`; marks the key only after `sweep_o9_config_dir` returns normally. No test reset seam (latch is per directory; tests use fresh dirs).

- [ ] **Step 1: Write the failing tests** in `tests/integration/test_sp4_o9_config_store.py` (root from the `trusted_tmp` fixture; create `review_run` under it):
  - `test_ensure_writes_digest_named_file_and_reuses_it`: `p1 = ensure(...)`; `p1.name == hashlib.sha256(b).hexdigest() + ".json"`; `p1.read_bytes() == b`; `os.stat(p1)` (`st_ino`, `st_mtime_ns`) unchanged after `p2 = ensure(...)`; `p2 == p1`; no `.tmp-*` in the dir.
  - `test_ensure_refuses_wrong_bytes_and_leaves_file`: pre-write target with `b"x"` ⇒ `ensure(...) is None`, target still `b"x"`; positive twin with correct bytes returns the path.
  - `test_ensure_refuses_directory_or_link_at_target`: (a) `mkdir` at the target name ⇒ `None`, still a dir; (b) symlink (POSIX) / junction (Windows, `mklink /J`) at the target ⇒ `None`, link untouched.
  - `test_prepare_refuses_linked_dirs`: `review_run` as a junction/symlink ⇒ `prepare_o9_config_dir` is `None` and nothing is created in the link target; `o9_config` pre-existing as a link ⇒ `None`; positive twin returns `review_run/o9_config`.
  - `test_ensure_concurrent_same_payload`: 8 threads behind a `threading.Barrier` ⇒ all return the same path, bytes exact, no temp left.
  - `test_ensure_crash_after_temp_write_then_sweep`: monkeypatch `os.link` to raise `KeyboardInterrupt` once ⇒ the call raises, target absent, one `.tmp-*` present; `sweep_o9_config_dir(dir, frozenset())` removes it; a following `ensure` succeeds.
  - `test_sweep_rules`: dir with the current file (kept), an old-digest file (removed), a current-named file with corrupt bytes (removed), `.tmp-1-abc.json` (removed), `notes.txt` (kept), subdir `sub/` (kept), a link named `<64hex>.json` (kept) ⇒ the exact remaining set is asserted.
  - `test_sweep_once_per_directory`: monkeypatch `sweep_o9_config_dir` to count calls; two `sweep_o9_config_dir_once` on dir A ⇒ 1 call; on dir B ⇒ 1 more; an exception inside the first call on dir C leaves the latch unset (the second call runs).
  - `test_payload_change_in_same_process_keeps_old_file`: ensure payload A, `sweep_once` keep {A}, ensure payload B, `sweep_once` again ⇒ both files exist (latch consumed).

- [ ] **Step 2: Run to verify they fail**
  Run: `uv run --locked python -m pytest -q -p no:cacheprovider tests/integration/test_sp4_o9_config_store.py`
  Expected: ImportError for `_o9_config_store`.

- [ ] **Step 3: Implement** the functions above in `_o9_config_store.py` (target < 200 lines).

- [ ] **Step 4: Run to verify they pass** (same command) — all PASS; `uv run --locked ruff check src tests` and `uv run --locked mypy src/superbrain/adapters/harness tests/integration/test_sp4_o9_config_store.py` clean.

- [ ] **Step 5: Commit**
  `git add -- src/superbrain/adapters/harness/_o9_config_store.py tests/integration/test_sp4_o9_config_store.py && git commit -m "feat(o9): content-addressed write-once config store"`

### Task 2: Wire the store into materialization and the daemon factory

**Files:**
- Modify: `src/superbrain/adapters/harness/_receipt_verify.py`
- Modify: `src/superbrain/composition/_daemon_handoff_factory.py`
- Test: `tests/integration/test_sp4_o9_config_store.py` (append)

**Interfaces:**
- Consumes: Task 1 `prepare_o9_config_dir`, `ensure_o9_config_file`, `sweep_o9_config_dir_once`, `o9_config_name`.
- Produces:
  - `materialize_o9_runtime_command_argv(fp: ReviewProfileFingerprint, spec: O9PreparedRuntimeSpec, *, config_dir: Path | None) -> tuple[str, ...] | None` — if `spec.staged_items`: `config_dir` is required; `sweep_o9_config_dir_once(config_dir, frozenset(o9_config_name(p) for _, _, p, _ in spec.staged_items))`; for each item `ensure_o9_config_file(config_dir, payload)` (None ⇒ return None); token = `f"{prefix}{path}"`; the final `match_receipt_command_argv` check is unchanged.
  - `resolve_o9_runtime_command_argv(fp, *, config_dir: Path) -> tuple[str, ...] | None` (renamed keyword).
  - Remove from imports, re-exports and `__all__` every name imported from `_receipt_stage` (lines ~30–58), including `attach_o9_stage_cleanup`, `prepare_exclusive_o9_stage_dir`, `release_o9_stage_dir`, `prune_stale_o9_stage_dirs`, `stage_o9_runtime_file`, `_prune_stale_o9_stage_dirs_locked`.
  - Factory (`_daemon_handoff_factory.py` ~lines 186–212): keep the `rt.root.root` / `review_run` checks and `mkdir`; replace `prepare_exclusive_o9_stage_dir(...)` with `config_dir = prepare_o9_config_dir(review_run_root)` (None ⇒ return None); call `materialize_o9_runtime_command_argv(..., config_dir=config_dir)`; delete the `release_o9_stage_dir` call and `attach_o9_stage_cleanup(live_fp, ...)`.

- [ ] **Step 1: Write the failing tests** (append):
  - `test_materialize_points_argv_at_o9_config`: build the fingerprint/spec the way the existing O9 tests do (reuse the receipt fixture helper in `tests/integration/test_sp4_remed_a_o9_daemon.py` or `test_sp4_review_host_profile.py` that produces a claude-code/OpenRouter `ReviewProfileFingerprint` with `<ISOLATED_SETTINGS_JSON>` and `<EMPTY_MCP_JSON>` tokens); assert the settings/mcp tokens equal `--settings=<config_dir>/<sha(settings)>.json` and `--mcp-config=<config_dir>/<sha(b'{"mcpServers":{}}')>.json` (or the bare forms when the receipt uses bare placeholders), the files hold exact bytes, `match_receipt_command_argv(fp.command_argv, argv)` is True, and the profile-config digest checked by `verify_o9_runtime_spec` still matches the receipt's `profile_config_digest`.
  - `test_materialize_refuses_tampered_config_file`: after one materialization, overwrite the settings file with other bytes ⇒ the second materialization returns `None`; through the default daemon factory path (as used in `test_sp4_remed_a_o9_daemon.py`) no binding is produced and a counting runner records 0 spawns.
  - `test_factory_no_longer_creates_o9_profile_dir`: after a successful factory resolve, `review_run/_o9_profile` does not exist and `review_run/o9_config` holds exactly the two digest files.

- [ ] **Step 2: Run to verify they fail** — `uv run --locked python -m pytest -q -p no:cacheprovider tests/integration/test_sp4_o9_config_store.py -k "materialize or factory"`; expected FAIL (`TypeError` on `config_dir`, `_o9_profile` exists).

- [ ] **Step 3: Implement** the `_receipt_verify.py` and factory changes above.

- [ ] **Step 4: Run** the new tests plus `tests/integration/test_sp4_remed_a_o9_daemon.py tests/integration/test_sp4_review_input.py` — PASS (stage tests in `test_sp4_review_host_profile.py` may now fail; Task 3 removes them).

- [ ] **Step 5: Commit**
  `git add -- src/superbrain/adapters/harness/_receipt_verify.py src/superbrain/composition/_daemon_handoff_factory.py tests/integration/test_sp4_o9_config_store.py && git commit -m "refactor(o9): materialize review config via content-addressed store"`

### Task 3: Delete the stage machinery and its tests

**Files:**
- Delete: `src/superbrain/adapters/harness/_receipt_stage.py`, `_receipt_stage_ops.py`, `_receipt_stage_registry.py`, `_receipt_stage_win32.py`, `_receipt_stage_win32_absent.py`, `_receipt_stage_win32_child.py`, `_receipt_stage_win32_handles.py`, `_receipt_stage_win32_ops.py`
- Modify: `tests/integration/test_sp4_review_host_profile.py`
- Modify (only if now unused): `src/superbrain/adapters/harness/_scratch_pin.py`, `src/superbrain/adapters/harness/_scratch_win32.py`
- Modify (only if needed): `scripts/gate.py` (`_HEAVY_FILE_COST_MS`), `tests/architecture/test_sp4_remed_e_gate_f19.py`

**Interfaces:**
- Consumes: Task 2 (nothing in `src/` imports `_receipt_stage*` any more).

- [ ] **Step 1: Delete the 8 modules**; `git grep -n "_receipt_stage" -- src scripts tests` must list only `tests/integration/test_sp4_review_host_profile.py`.
- [ ] **Step 2: Remove stage tests and helpers** from `test_sp4_review_host_profile.py`: delete every top-level `def test_*` and `def _*` helper whose body references `_receipt_stage`, `prepare_exclusive_o9_stage_dir`, `release_o9_stage_dir`, `prune_stale_o9_stage_dirs`, `stage_o9_runtime_file`, `attach_o9_stage_cleanup`, `_PENDING_WIN32`, `_LIVE_O9` or `_o9_profile` (43 tests and ~58 helpers on base `83398d6a`); then delete helpers left with no caller, repeating until none; remove imports ruff reports unused. Record the test count before and after in the commit message.
- [ ] **Step 3: Remove newly unused helpers** in `_scratch_pin.py` / `_scratch_win32.py` only when `git grep -nw <name> -- src scripts tests` finds no caller (with their `__all__` entries).
- [ ] **Step 4: Verify**
  Run: `uv run --locked ruff check src tests scripts`, `uv run --locked mypy src tests/integration/test_sp4_review_host_profile.py tests/integration/test_sp4_o9_config_store.py`, `uv run --locked python -m pytest -q -p no:cacheprovider tests/architecture tests/integration/test_sp4_review_host_profile.py tests/integration/test_sp4_o9_config_store.py` (Windows env per Global Constraints) — clean / 0 failed; adjust the heavy-file cost entry only if `test_sp4_remed_e_gate_f19.py` or `test_gate_time_budget.py` requires it.
- [ ] **Step 5: Commit**
  `git add -A -- src/superbrain/adapters/harness tests/integration/test_sp4_review_host_profile.py scripts/gate.py tests/architecture && git commit -m "refactor(o9): remove stage-dir cleanup machinery and its tests (kept N of M tests)"`

### Task 4: Regression, reviews, seals

**Files:**
- Create: `docs/reviews/2026-12-19-sp4-o9-config-store-fix-note.md` (invariants, sibling sweep, 11-lens table per `skills/review-lens/SKILL.md`; how removal closes Codex R1 CX1-1..6)
- Modify after approvals: `.verification/task9-seal.json`; out-of-repo `~/.gemini/antigravity/brain/c3b9a06f-88c1-428c-8aa7-b2fc16923deb/scratch/sp4-remediation-test-seal.json`

- [ ] **Step 1: Regression on Windows, Python 3.11 and 3.14** (`uv run --locked --python 3.11 ...` and `--python 3.14`): `tests/integration/test_sp4_review_host_profile.py test_sp4_o9_config_store.py test_sp4_review_admission.py test_sp4_review_input.py test_sp4_review_commit_restore.py test_sp4_m2_rehearsal.py test_sp4_remed_a_o9_daemon.py` and `tests/architecture` — 0 failed.
- [ ] **Step 2: Write the fix note** and commit it.
- [ ] **Step 3: Independent review** (fresh read-only subagent) of `83398d6a..HEAD` against the spec and review lens; fix each finding with a note entry; repeat until no P1/P2.
- [ ] **Step 4: Codex CLI review** (`codex exec -s read-only`) of the same range; save it verbatim to `docs/reviews/2026-12-19-sp4-o9-config-store-codex-r<N>-review.md`; fix and repeat until `VERDICT: APPROVE`.
- [ ] **Step 5: Reseal** both seals for the changed/added test files (add `test_sp4_o9_config_store.py` to `files` and `selectors` of `task9-seal.json`) with `python .verification/test_lock.py`; verify with `check --expected-digest`; commit.
