# SP3-6 Codex Round 13 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `7644b0c490e723aad95999985e75d751062847cb`).

---

## 1. R13-01 · P2 (I10) — Reject Any Second Fence-Balanced Decomposition Across `w_candidates[1:]` (`_kernel_skills.py`, `test_sp3_skill_submission.py`)

1. **Invariant.** Legacy structural section recovery must fail closed with `ErrorCode.REVISION_CONFLICT` whenever any later top-level delimiter candidate within the title budget admits a valid fence-balanced body decomposition, even if that candidate lies inside a fenced block under the first candidate.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`_eval_body_dp`, lines 377-426; `extract_sections_strict`, lines 429-488; `542` lines `<= 600`):
     - Factored the single-pass `O(N)` body fence scan (`fence = None` starting at `start_w + 1`, requiring EOF `fence is None`) and the 4-stage `O(N)` saturated suffix DP (`harness_notes -> verification -> pitfalls -> procedure`) into `_eval_body_dp(lines, start_w, next_nz, body_header_by_line, n) -> tuple[int, tuple[int, int, int, int | None] | None]`.
     - In `extract_sections_strict(md_text)`: evaluates `cnt_0, split_0 = _eval_body_dp(lines, w_0, next_nz, body_header_by_line, n)` requiring `cnt_0 == 1 and split_0 is not None`, then rejects (`BrainError(ErrorCode.REVISION_CONFLICT, ...)`) if **any** `w_k in w_candidates[1:]` (`<= 8` candidates bounded by `MAX_SKILL_TITLE_CHARS == 128`) also produces `_eval_body_dp(lines, w_k, next_nz, body_header_by_line, n)[0] > 0`.
     - Preserves `fence_t is not None and len(raw_w) > 1` fail-closed guard, R7 single-heading multi-line fence titles (`len(raw_w) == 1`), R8 closed-fence headings with a single balanced decomposition (`_eval_body_dp(..., w_1)` hits unclosed EOF fence so `cnt_w == 0`), and `> MAX_SKILL_TITLE_CHARS` boundary headings.
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, `create_and_activate_revision`, `tx_create_revision`, `571` lines `<= 600`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch`, `585` lines `<= 600`): both call `extract_sections_strict(skill_md_bytes.decode("utf-8"))` uniformly when `sections` / `sections_json` is absent, and persist/patch full 5-field inputs without calling `extract_sections_strict`.
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`, lines 2609-2625 and 2726-2770):
     - Verified fail-closed `REVISION_CONFLICT` (`sections is None` on both `SkillStore` paths, partial `skill_patch` rejected, full 5-field replacement `skill_patch` persisted cleanly) across tilde (`r13-tl`), backtick (`r13-bt`), 4-tilde (`r13-tl4`), 4-backtick (`r13-bt4`), CRLF fence (`r13-crlf`, plus whole-doc `\r\n`), and exact `128`-char prefix (`r13-b128`: `"Head"` + `"~~~\n"` + `103 * "A"`).
     - Verified `129`-char boundary positive control (`r13-b129`: `104 * "A"`) recovers cleanly across `extract_sections_strict`, both `SkillStore` `sections=None` paths, and legacy `sections_json = NULL` partial `skill_patch`, alongside existing R7/R8/R12 positive controls.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure deterministic parser runs prior to storage writes. |
| 2. Restore, rollback and migration rewind state | fixed here | Migrated/legacy `sections_json = NULL` rows with dual fence-balanced boundaries fail closed instead of inheriting truncated `when_to_use` across partial patches. |
| 3. Old binaries, old data, version fences | fixed here | Preserves backward recovery for `129`-char+ boundaries and single-decomposition fenced titles (`Closed WTU`, `nested4`, R7) while failing closed on ambiguous dual-split bytes. |
| 4. Every path to the same invariant | fixed here | Tested across `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, `SkillStore.tx_create_revision(sections=None)`, legacy `sections_json = NULL` partial `skill_patch`, and full 5-field `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `O(N)` (`<= 9` bounded `_eval_body_dp` scans from `MAX_SKILL_TITLE_CHARS == 128`). |
| 6. Authority, identity and scope | holds | Independent of metadata fields; full privacy checks still run on resolved sections. |
| 7. Fail closed at limits and on the unknown | fixed here | Checks all `w_candidates[1:]` up to exact `MAX_SKILL_TITLE_CHARS` (`128`), failing closed with `ErrorCode.REVISION_CONFLICT` on any second valid decomposition (`cnt_w > 0`). |
| 8. What actually left, and to whom | holds | Prevents misattributing `title` / `when_to_use` boundaries across omitted fields. |
| 9. The world outside the daemon | not applicable | In-memory UTF-8 Markdown boundary parsing. |
| 10. Evidence and oracles | fixed here | Negative fenced dual-split variants (tilde, backtick, longer markers, CRLF, `128`-char) paired with `129`-char boundary, R7/R8 positive controls, and full 5-field replacement. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`), `_ORDERED_SECTION_HEADERS`, and fail-closed `REVISION_CONFLICT` recovery specification. |

---

## 2. R13-02 · P2 (R9-03) — Propagate `os.lstat` / Entry-Classification Errors in `_classify_fs_entry` (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Filesystem tree comparison helpers used as verification oracles must fail closed whenever entry metadata classification or directory iteration raises an OS error, rather than downgrading uninspected entries to a shared placeholder type.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py` (`_classify_fs_entry`, lines 91-118):
     - Calls `st = os.lstat(p)` directly **without** catching `OSError`, so `PermissionError`, vanished-entry `FileNotFoundError` after `os.scandir`, and arbitrary `OSError` propagate immediately instead of collapsing to `"other"` or skipping child traversal.
     - Retains symlink, mount-junction (`is_junction()` / `IO_REPARSE_TAG_MOUNT_POINT`), and non-mount reparse (`FILE_ATTRIBUTE_REPARSE_POINT` / non-zero `st_reparse_tag`) classification ahead of regular type classification.
     - Uses `st_mode = getattr(st, "st_mode", None)`: classifies `stat.S_ISDIR(st_mode)` -> `"dir"`, `stat.S_ISREG(st_mode)` -> `f"file:{sha256}"`, and other `stat.S_IFMT` modes -> `f"mode:{stat.S_IFMT(st_mode):#o}"`; falls back to `p.is_dir()` / `p.is_file()` only when a mocked `stat` object omits `st_mode`, and returns `_UnreadableTarget("other", str(p))` if still unclassified (zero `os.name`/`sys.platform` branching).
   - Checked `_snapshot_root_tree` (lines 121-150) and `_read_link_or_unreadable` (lines 78-88): `_snapshot_root_tree` skips `exclude_root_lock` / `exclude_top_*` entries prior to `_classify_fs_entry` and propagates `os.scandir` errors; `_read_link_or_unreadable` already returns non-equal `_UnreadableTarget` for unreadable link/reparse targets.
   - Added standalone `test_snapshot_root_tree_lstat_and_vanished_entry_errors_fail_closed` verifying: `os.lstat` `PermissionError` at root and subdirectory, vanished-entry `FileNotFoundError` after `os.scandir` yield, mid-`os.scandir` `OSError` after yielding an initial entry, and clean exclusion / empty-directory positive controls.
   - Checked `tests/architecture/test_remediation_i2_os01.py`: passes cleanly with zero `os.name` / `sys.platform` branching.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Case A and Case B tree checks cannot mistake an inaccessible directory or entry for `"other"`. |
| 2. Restore, rollback and migration rewind state | fixed here | Both quarantined and published tree snapshots propagate metadata errors across all entry types. |
| 3. Old binaries, old data, version fences | holds | Identical `_classify_fs_entry` semantics across `bd4ef4b`, `04e51fc`, and current-HEAD checks. |
| 4. Every path to the same invariant | fixed here | Root `"."` and every discovered child call the same unhandled `os.lstat` path in `_classify_fs_entry`. |
| 5. Concurrency, shutdown and cutoffs | holds | Deterministic single-`lstat` classification per visited entry with explicit `stat.S_IFMT` fallback. |
| 6. Authority, identity and scope | holds | Excluded top-level paths are filtered before `_classify_fs_entry` while all in-scope entries require readable metadata. |
| 7. Fail closed at limits and on the unknown | fixed here | `OSError` propagates immediately; unrecognized mock metadata yields non-equal `_UnreadableTarget("other", str(p))`. |
| 8. What actually left, and to whom | holds | Prevents unreadable trees from reporting equality. |
| 9. The world outside the daemon | fixed here | Surfaces vanished-entry `FileNotFoundError` and mid-`scandir` `OSError` during live directory traversal without OS-branching. |
| 10. Evidence and oracles | fixed here | Standalone test covers root/subdir `lstat` `PermissionError`, vanished `FileNotFoundError`, mid-`scandir` `OSError`, unreadable link/reparse non-equality, and exclusion controls. |
| 11. The document agrees with itself | holds | Matches crash-recovery directory comparison invariants. |

---

## 3. R13-03 · P3 (R9-03) — Full-Tree Case A Reopen Comparison (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Crash-recovery reopen tests must verify equality across the entire subtree of quarantined and live directories rather than excluding prefixes where extra or modified entries could accumulate.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py` (`test_codex_remediation_c1_c3_i6_i9_m2`, lines 2231-2269):
     - After Case A `stage-a` recovery and `assert after_snap_a == live_snap_a`, captures `post_stage_a_full = _snapshot_root_tree(staged_root)` with **no** `exclude_top_prefixes` (covering `store/`, `backups/`, and all `store.restoring.abandoned-*` quarantined trees; excluding only root `writer.lock`).
     - Verifies negative oracles before `st_rep` reopen: creating a second `store.restoring.abandoned-extra` directory or renaming `abandoned_dirs[0]` makes `_snapshot_root_tree(staged_root) != post_stage_a_full`, then restores `== post_stage_a_full`.
     - After `st_rep` reopen, asserts `_snapshot_root_tree(staged_root) == post_stage_a_full` and `[p.name for p in staged_root.iterdir() if p.name.startswith("store.restoring.abandoned-")] == [abandoned_dirs[0].name]`, preserving 3-field monotonic `writer.lock` assertions.
   - Checked Case B (`staged_b`) immediately below in the same test: already compares full trees (`_snapshot_root_tree(staged_b)`) before/after reopen without excluding quarantined prefixes.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Reopening Case A verifies no additional `store.restoring.abandoned-*` directories or content changes occur. |
| 2. Restore, rollback and migration rewind state | fixed here | Both quarantined `store.restoring.abandoned-*` and live `store/`/`backups/` are verified byte-for-byte after `st_rep`. |
| 3. Old binaries, old data, version fences | holds | Applied on `bd4ef4b` reopen (`UNSUPPORTED_VERSION` preflight rejection). |
| 4. Every path to the same invariant | fixed here | Case A now matches Case B by asserting full-tree equality (`post_stage_a_full`) across reopen. |
| 5. Concurrency, shutdown and cutoffs | holds | Preserves 3-field monotonic `writer.lock` invariants across `stage-a` and `stage-a-rep`. |
| 6. Authority, identity and scope | holds | Checks exact `[abandoned_dirs[0].name]` quarantine identity list alongside full tree snapshot. |
| 7. Fail closed at limits and on the unknown | fixed here | Any added, removed, or renamed `store.restoring.abandoned-*` directory invalidates `== post_stage_a_full`. |
| 8. What actually left, and to whom | holds | All quarantined bytes remain untouched and accounted for on reopen. |
| 9. The world outside the daemon | holds | Uses `_snapshot_root_tree` full physical classification across reopen. |
| 10. Evidence and oracles | fixed here | Negative oracles (`abandoned-extra` directory insertion and `abandoned-renamed` rename) explicitly fail before `st_rep` and recover equality cleanly. |
| 11. The document agrees with itself | holds | Matches Case A/Case B idempotent quarantine invariants. |

---

## 4. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 4.1 Original RED (observed BEFORE `src/_kernel_skills.py` and `_classify_fs_entry` edits)

1. **R13-01 (`I10`, `sb2_r14_red`):** `tests/integration/test_sp3_skill_submission.py:2618` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `Failed: DID NOT RAISE BrainError` on fenced dual-split variants.
2. **R13-02 (`R9-03`, `sb2_r14_red`):** `tests/storage/test_sp3_skill_restore.py:3078` (`test_snapshot_root_tree_lstat_and_vanished_entry_errors_fail_closed`) — `Failed: DID NOT RAISE PermissionError` (`_classify_fs_entry` caught `OSError` on `os.lstat`).

### 4.2 Final GREEN & Static Checks (strictly after final edit & all restorations)

- Targeted 10-file pytest run (`task-3020`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r14_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`96 passed in 215.42s (0:03:35)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check -- src/ tests/ docs/` -> exit `0`.
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/core/_kernel_skills.py`: `542` lines).

### 4.3 3 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically at its target assertion, restored & re-verified PASS)

1. **Mutant 1 (`R13-01` `src/superbrain/core/_kernel_skills.py`):** Gated out `if any(_eval_body_dp(lines, w_k, next_nz, body_header_by_line, n)[0] > 0 for w_k in w_candidates[1:]):` inside `extract_sections_strict` (`if False and ...`) -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** (`Failed: DID NOT RAISE BrainError`, `2.91s`), and direct `extract_sections_strict` probe on `r13-tl` (`Head` / `~~~\n\n## When to Use\n~~~ md\n~~~`) returned `MUTANT1_ACCEPTED_DUAL_SPLIT` -> restored -> **PASSED** (`task-2991`, `1 passed in 8.96s`).
2. **Mutant 2 (`R13-02` `tests/storage/test_sp3_skill_restore.py`):** Wrapped `st = os.lstat(p)` in `try ... except OSError: return "other"` inside `_classify_fs_entry` -> `test_snapshot_root_tree_lstat_and_vanished_entry_errors_fail_closed` **FAILED** specifically at line `3083` (`Failed: DID NOT RAISE PermissionError`, `0.80s`) -> restored -> **PASSED** (`1 passed in 0.63s`).
3. **Mutant 3 (`R13-03` `tests/storage/test_sp3_skill_restore.py`):** Added `exclude_top_prefixes=("store.restoring.abandoned-",)` to **both** Case A `post_stage_a_full` (`:2232`) and the post-insertion check (`:2235`) -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** specifically at line `2235` (`AssertionError` when `store.restoring.abandoned-extra` was created, `task-3011`, `17.18s`) -> restored -> **PASSED** (verified in `task-3020`, `96 passed in 215.42s (0:03:35)`). *(Correction noted in `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md`: excluding only baseline `:2232` fails at line `2241`, while excluding both `:2232` and `:2235` fails at line `2235`; full verbatim `git diff` and assertion traces for `:2235`, `:2239`, `:2241`, and `:2265` are recorded there.)*
