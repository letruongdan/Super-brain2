# SP3-6 Codex Round 9 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `bcfe07a1b401d9fe1027899d6e8398e9c79b0e2b`).

---

## 1. R9-01 · P2 (I10) — Two-Tier Balanced Title/Body Split Evaluation in `extract_sections_strict` (`_kernel_skills.py`)

1. **Invariant.** Legacy structural section recovery must keep title and body boundaries distinct, preferring uniquely fence-balanced title/body splits over unbalanced-title fallbacks and rejecting any split where a body section carries an unclosed code fence or remains ambiguous.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`_eval_when_split`, `extract_sections_strict`, 554 lines `<= 600`):
     - Collects `raw_w = [idx for idx in range(2, n) if lines[idx] == "## When to Use" and lines[idx - 1] == ""]` and `w_candidates = _filter_when_candidates(lines, raw_w)` (`len(w_candidates) <= 9` enforced by `MAX_SKILL_TITLE_CHARS == 128`), requiring `raw_w` non-empty, `w_candidates` non-empty, and `w_candidates[0] == raw_w[0]` (`ErrorCode.REVISION_CONFLICT` otherwise).
     - Extracted `_eval_when_split(lines, w_i, next_nz, body_header_by_line, n)` which checks `title_balanced` over `[lines[0][2:], *lines[1 : w_i - 1]]` via `_strip_single_fence_marker`, then runs a single `O(N)` body fence pass starting at `w_i + 1` with fresh `fence = None` (`body_header_by_line` collecting `procedure`, `pitfalls`, `verification`, `harness_notes` only when `fence is None and idx > w_i + 1 and lines[idx - 1] == ""`, returning `cnt = 0` whenever `fence is not None` at EOF) followed by the 4-stage `O(N)` suffix DP.
     - Evaluates `w_candidates` in two tiers:
       - Balanced tier (`title_balanced == True` and `body_cnt > 0`): if `bal_total == 1` and `bal_winner is not None`, accepts `bal_winner` (recovering closed-fence `## When to Use` inside `title` cleanly with plain, fenced, or CRLF `when_to_use`); if `bal_total >= 2`, breaks and raises `ErrorCode.REVISION_CONFLICT`.
       - Unbalanced-title fallback (`bal_total == 0`): accepts ONLY if `unbal_total == 1` and `unbal_w0_winner is not None` (`idx_pos == 0`, i.e., `w_candidates[0]`), preserving genuine unclosed-fence multi-line titles (including alongside fenced `when_to_use`) while rejecting unclosed body fences paired with inner `## When to Use` headings (`idx_pos > 0`).
   - Checked `src/superbrain/core/_kernel_skills.py` (`extract_sections`): non-strict read/display parser uses iterative `ignored_openers` for display recovery only and already preserves multi-line headings cleanly.
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, `SkillStore.create_and_activate_revision`, `SkillStore.tx_create_revision`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch`): all three delegate directly to `extract_sections_strict` without duplicating markdown splitting.
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`): added tests across `extract_sections_strict`, `SkillStore.create_and_activate_revision(..., sections=None)`, `SkillStore.tx_create_revision(..., sections=None)`, and legacy `sections_json = NULL` `skill_patch` covering `title="Head\n~~~md\n\n## When to Use\nExample\n~~~"` + plain `when_to_use="W"` and fenced `when_to_use="Intro\n~~~md\nsample\n~~~"` (tilde, backtick, and CRLF), genuine unclosed-fence multi-line title + closed-fence `when_to_use`, and unclosed fences in both `title` and `when_to_use` (`REVISION_CONFLICT`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure deterministic markdown parsing runs before CAS/DB persistence. |
| 2. Restore, rollback and migration rewind state | fixed here | Historical `sections_json = NULL` rows after migrations/restores recover closed-fence title `## When to Use` headings accurately across partial `skill_patch` calls. |
| 3. Old binaries, old data, version fences | fixed here | Recovers valid closed-fence titles (`~~~md`, ```` ```md ````, CRLF) with both plain and fenced `when_to_use`, while retaining legacy multi-line unclosed-fence title compatibility. |
| 4. Every path to the same invariant | fixed here | Verified via `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, `SkillStore.tx_create_revision(sections=None)`, and `submit_episode` `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `w_candidates` stays bounded (`<= 9` by `MAX_SKILL_TITLE_CHARS == 128`) and each split evaluation is `O(N)`; `800`-heading throughput stays `< 0.05s`. |
| 6. Authority, identity and scope | holds | Privacy/content policy checks run after section extraction before storage writes. |
| 7. Fail closed at limits and on the unknown | fixed here | Duplicate balanced headings (`bal_total >= 2`), empty/oversize titles (`w_candidates[0] != raw_w[0]`), and unclosed body fences paired with inner headings (`idx_pos > 0`) fail with `ErrorCode.REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Recovered `title` and `when_to_use` match original inputs verbatim without title-tail absorption. |
| 9. The world outside the daemon | not applicable | Pure in-memory markdown recovery. |
| 10. Evidence and oracles | fixed here | Test suite directly checks exact `title` and `when_to_use` equality across parser, both `SkillStore` methods (`sections=None`), and partial `skill_patch`. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and fail-closed `REVISION_CONFLICT` recovery specification. |

---

## 2. R9-02 · P2 (I9) — Execute Preflight Inside Held Writer Lease in `preview_restore` & `offline_preview_with_challenge` (`_maintenance_adapter.py`)

1. **Invariant.** Every restore preview and challenge-issuance entrypoint must execute live store schema and cross-store identity preflight checks under the same writer lease used to construct the preview and persist any nonce.
2. **Sibling sweep.**
   - Updated `src/superbrain/storage/_maintenance_adapter.py` (`StorageMaintenanceAdapter.preview_restore` lines 268-303 and `StorageMaintenanceAdapter.offline_preview_with_challenge` lines 305-348; 547 lines `<= 600`): moved `lease = acquire_writer_unbumped(root, os_)` BEFORE `manifest, _ = _preflight_restore_fences(...)`, executing preflight inside `try:` under that held `lease` before `_build_preview(...)` and `pol.issue_nonce(...)`.
   - Checked all sibling restore/preview/validation entrypoints in `src/superbrain/storage/_maintenance_adapter.py` and `src/superbrain/storage/restore.py`:
     - `online_preview_with_challenge`: already runs `_preflight_restore_fences` under the caller's held `lease` before `_build_preview` and `pol.issue_nonce`.
     - `validate_online_target`: already runs `_preflight_restore_fences` under the caller's held `lease` before `_build_preview`.
     - `execute_offline_restore`: acquires `lease = acquire_writer_unbumped(root, os_)` and re-checks `_check_live_schema_ceilings` + `_check_restore_fences` inside `try:` under `lease`.
     - `verify_offline_backup_and_ceilings` & `check_live_schema_ceilings`: read-only pre-execution diagnostics that neither issue nonces nor build/mutate challenges; `execute_offline_restore` always re-checks under `lease`.
     - `restore_store` / `restore_policy` (`restore.py`): assert `_check_lease(root, lease)` and re-check all live/backup fences under that held `lease`.
   - Strengthened `tests/storage/test_sp3_skill_restore.py` (`test_codex_remediation_c1_c3_i6_i9_m2`): wraps `superbrain.storage._maintenance_adapter.acquire_writer_unbumped` to inject state transitions right before lease acquisition (`(13, 10) -> (14, 10)` `store.db`, `store_id` mismatch at v13, and `(13, 10) -> (13, 11)` `policy.db`) across BOTH `target="store"` (`sb_v13`) and `target="policy"` (`pb_v10`) and BOTH `preview_restore` and `offline_preview_with_challenge`, verifying `UNSUPPORTED_VERSION` / `INTEGRITY_FAILURE` and `+0` `approval_nonce` rows (plus `+1` on valid `(13, 10)` controls).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Preflight rejects under lease before any `approval_nonce` insertion or WAL write. |
| 2. Restore, rollback and migration rewind state | fixed here | Concurrent/staged schema or `store_id` changes before lease acquisition cannot yield stale previews or orphan challenges. |
| 3. Old binaries, old data, version fences | fixed here | Store (`> 13`) and policy (`> 10`) version upgrades landing before lease acquisition fail `UNSUPPORTED_VERSION` deterministically. |
| 4. Every path to the same invariant | fixed here | `preview_restore`, `offline_preview_with_challenge`, `online_preview_with_challenge`, `validate_online_target`, and `execute_offline_restore` all validate under the active `WriterLease`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Closes the TOCTOU window between `_preflight_restore_fences` and `acquire_writer_unbumped` in both offline preview paths; `try ... finally: lease.release()` preserves clean lease release on errors. |
| 6. Authority, identity and scope | fixed here | `store_id` mismatch landing before lease acquisition fails `INTEGRITY_FAILURE` with `+0` `approval_nonce` rows. |
| 7. Fail closed at limits and on the unknown | fixed here | Exceeding either `store` or `policy` version ceiling under lease raises before `_build_preview` or `issue_nonce`. |
| 8. What actually left, and to whom | fixed here | Rejected calls never return a `RestorePreview` or `IssuedNonce` and add `0` rows to `approval_nonce`. |
| 9. The world outside the daemon | not applicable | Storage maintenance adapter locking and SQLite WAL visibility boundary. |
| 10. Evidence and oracles | fixed here | Tests inject DB mutations right at `acquire_writer_unbumped` for both targets, all 3 error conditions, and both methods, checking exact `approval_nonce` counts. |
| 11. The document agrees with itself | holds | Matches `execute_offline_restore` and online challenge lease contracts. |

---

## 3. R9-03 · P2 (I9) — Full Entry-Type & Root-Only `writer.lock` Tree Oracle (`test_sp3_skill_restore.py`)

1. **Invariant.** Filesystem rejection and recovery assertions must inspect every directory, symlink, and file path across the tree and exclude only the root-level lock file whose bytes are verified separately.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`:
     - Extracted shared helper `_snapshot_root_tree(root_d: Path, *, exclude_root_lock: bool = True, exclude_top_prefixes: tuple[str, ...] = (), exclude_top_exact: tuple[str, ...] = ()) -> list[tuple[str, str]]` capturing every `rglob("*")` entry with POSIX relative path and type prefix (`symlink:<target>` checked before `dir` / `file:<sha256>`), excluding ONLY `rel == Path("writer.lock")` when `exclude_root_lock=True` (plus caller-specified top-level staging exclusions where recovery intentionally moves/publishes a stage).
     - Swept and replaced every `rglob("*")` / `writer.lock` exclusion across `tests/storage/test_sp3_skill_restore.py`:
       - `_snap_hashes` (`root_path` & `bd4ef4b_seed`), `mixed_hashes_13_8`, `mixed_hashes_11_10`
       - Case A (`live_snap_a`, `after_snap_a`) using `exclude_top_exact=("store.restoring",)` and `exclude_top_prefixes=("store.restoring.abandoned-",)`
       - `_ready_tree_hashes` (`bd4ef4b` `READY` 4 layouts x 6 CLI matrix) and Case B (`retired_store_b`, `expected_store_b`, `expected_other_b`, `actual_store_b`, `actual_other_b`, passing `exclude_root_lock=False` for `store*` subtrees and `exclude_top_exact` so `"store"` never masks `"store.replaced-1"`)
       - `_full_dir_snap` (current-HEAD fence rejections) and `_cur_tree` (`04e51fc` `12/9` and `READY` 4 layouts x 6 CLI matrix).
     - Added negative oracle checks in `test_codex_remediation_c1_c3_i6_i9_m2` verifying `_snapshot_root_tree` detects added/renamed/deleted empty directories (`store.restoring.abandoned-empty/`, `store.restoring/empty-sub/`, `store.replaced-1/empty-replaced/`) and nested `store.restoring/writer.lock`, while ignoring only root `writer.lock` when `exclude_root_lock=True`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Empty abandoned/staging dirs or stray directory moves cannot escape comparison during crash-recovery assertions. |
| 2. Restore, rollback and migration rewind state | fixed here | Full recursive tree oracle covers both intact and moved-aside (`*.replaced-1/`) restore fixtures. |
| 3. Old binaries, old data, version fences | fixed here | Applied identically across frozen `bd4ef4b`, frozen `04e51fc`, and current-HEAD tree assertions. |
| 4. Every path to the same invariant | fixed here | All `rglob("*")` snapshot checks in `tests/storage/test_sp3_skill_restore.py` consolidated onto `_snapshot_root_tree`. |
| 5. Concurrency, shutdown and cutoffs | holds | `is_symlink()` is evaluated prior to `is_dir()`/`is_file()` so symlink type transitions never flatten into file hashes. |
| 6. Authority, identity and scope | fixed here | Only root `writer.lock` (checked separately byte-for-byte) is excluded when `exclude_root_lock=True`; nested `*/writer.lock` files are always hashed. |
| 7. Fail closed at limits and on the unknown | fixed here | Negative tests confirm empty dirs and nested `writer.lock` trigger inequality immediately. |
| 8. What actually left, and to whom | holds | Any filesystem side effect inside rejected subprocess/API calls fails tree equality. |
| 9. The world outside the daemon | fixed here | Real filesystem directories, empty subdirs, and lock paths verified on Windows NTFS via `Path.rglob("*")`. |
| 10. Evidence and oracles | fixed here | `test_codex_remediation_c1_c3_i6_i9_m2` and `test_r4_v12_r1_upgrade_to_v13_and_04e51fc_rejection_and_null_budget` both run `_snapshot_root_tree` across all checks. |
| 11. The document agrees with itself | holds | Matches crash-matrix full-tree preservation claims cleanly. |

---

## 4. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 4.1 Original RED (observed BEFORE corresponding fixes)

1. **R9-01 (`I10`, `task-2396`):** `tests/integration/test_sp3_skill_submission.py:2586` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `BrainError: revision_conflict` on `title="Head\n~~~md\n\n## When to Use\nExample\n~~~"`, `when_to_use="W"` before `extract_sections_strict` two-tier evaluation.
2. **R9-02 (`I9`, `task-2396`):** `tests/storage/test_sp3_skill_restore.py:2719` (`test_codex_remediation_c1_c3_i6_i9_m2`) — `Failed: DID NOT RAISE BrainError` when `store.db` transitioned `(13, 10) -> (14, 10)` right before `acquire_writer_unbumped` inside `preview_restore`.
3. **R9-03 (`I9`, `task-2405`):** `tests/storage/test_sp3_skill_restore.py:2744` (`test_codex_remediation_c1_c3_i6_i9_m2`) — `AssertionError: oracle missed empty directory` (`assert [] != []`) when running the pre-fix `_full_dir_snap` oracle on `store.restoring.abandoned-empty/`.

### 4.2 Final GREEN & Static Checks (after all fixes and mutation restorations)

- Targeted 10-file pytest run (`task-2495`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r10_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`91 passed in 219.64s (0:03:39)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check` -> exit `0`.
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/core/_kernel_skills.py`: `554` lines; `src/superbrain/storage/_maintenance_adapter.py`: `547` lines; `src/superbrain/storage/restore.py`: `599` lines).

### 4.3 Isolated Behavioral Mutation Receipts (one at a time, each restored & re-verified PASS)

1. **Mutant 1 (`R9-01` `src/superbrain/core/_kernel_skills.py`):** Replaced `if title_bal:` with `if True or title_bal:` in `extract_sections_strict` (collapsing the two-tier title balance preference) -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** at line `2527` (`Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (`1 passed in 7.02s`).
2. **Mutant 2 (`R9-02` `src/superbrain/storage/_maintenance_adapter.py`):** Moved `_preflight_restore_fences(...)` back ahead of `acquire_writer_unbumped(...)` in `offline_preview_with_challenge` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2464`, line `2684`: `Failed: DID NOT RAISE BrainError`) -> restored -> **PASSED** (`task-2471`, `1 passed in 55.90s`).
3. **Mutant 3 (`R9-03` `tests/storage/test_sp3_skill_restore.py`):** Removed directory entries (`elif p.is_dir():`) and changed root-lock exclusion to `p.name == "writer.lock"` in `_snapshot_root_tree` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2477`, line `2716`: `AssertionError: oracle missed empty dir ...\store.restoring.abandoned-empty`) -> restored -> **PASSED** (verified in `task-2495`, `91 passed in 219.64s (0:03:39)`).
