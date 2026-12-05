# SP3-6 Codex Round 10 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `5f95e1ef6608250034e54e2f0564887673776bdc`).

---

## 1. R10-01 · P2 (I10) — Anchor Legacy Markdown Recovery on Known `title` (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`)

1. **Invariant.** Legacy Markdown structural recovery must anchor section extraction on the known title boundary whenever supplied by the caller and reject any unclosed code fence within the resulting body rather than re-interpreting body fence markers as title closures.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`_find_anchored_when`, `extract_sections_strict`, 591 lines `<= 600`):
     - Extended signature to `extract_sections_strict(md_text: str, *, expected_title: str | None = None) -> dict[str, str]`.
     - Added `_find_anchored_when(lines, w_candidates, expected_title, n) -> int | None`: fails closed (`ErrorCode.REVISION_CONFLICT`) when `not expected_title.strip()` or `len(expected_title) > MAX_SKILL_TITLE_CHARS`; checks exact `exp_w = expected_title.count("\n") + 2` in `O(1)` first, then falls back across `w_candidates` (`<= 9` entries) comparing `.replace("\r\n", "\n").strip()` for CRLF/whitespace normalization.
     - When `anchored_w is not None`: evaluates ONLY `_eval_when_split(lines, anchored_w, next_nz, body_header_by_line, n)` with fresh `fence = None` from `anchored_w + 1` to EOF, raising `ErrorCode.REVISION_CONFLICT` whenever `body_cnt != 1 or split is None` (closing same-marker, longer-marker, and CRLF unclosed body fences even when paired with an unclosed fence in `title`).
     - When `expected_title is not None` and `anchored_w is None` (e.g. promoted revisions whose metadata `title` differs from the unchanged `SKILL.md` `# ` heading): falls back only when `len(w_candidates) == 1`, `bal_total == 1`, and `unbal_total == 0`, rejecting any fenced/ambiguous split with `ErrorCode.REVISION_CONFLICT`.
     - When `expected_title is None`: retains the two-tier `bal_total` / `unbal_total` selection across `w_candidates`.
   - Updated `src/superbrain/storage/skills.py` (573 lines `<= 600`): added `expected_title: str | None = None` to `_derive_strict_sections_json` and passed `expected_title=title` at both revision creation entrypoints (`create_and_activate_revision` and `tx_create_revision`).
   - Updated `src/superbrain/application/skills.py` (585 lines `<= 600`): passed `expected_title=parent.title` at `_prepare_skill_patch` (`sections_json IS NULL` legacy patch fallback).
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`): added tilde same-marker, backtick same-marker, longer closing fence (`~~~~` / ```` ```` ````), and CRLF (`\r\n`) unclosed body fence tests across direct `extract_sections_strict(..., expected_title=...)`, `SkillStore.create_and_activate_revision(..., sections=None)`, `SkillStore.tx_create_revision(..., sections=None)` (verifying `sections is None` rather than truncated derivation), and `verification`-only `skill_patch` on `sections_json = NULL` rows (`REVISION_CONFLICT`), alongside positive balanced-body and closed-title controls.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure in-memory markdown parsing runs before CAS/DB persistence. |
| 2. Restore, rollback and migration rewind state | fixed here | Migrated/restored `sections_json = NULL` revisions anchor on persisted `parent.title` during partial `skill_patch` calls without inheriting truncated `when_to_use`. |
| 3. Old binaries, old data, version fences | fixed here | Preserves compatibility for valid promoted rows (`len(w_candidates) == 1, bal_total == 1, unbal_total == 0`) as well as genuine unclosed-fence titles paired with balanced body fences (`same-marker`, `CRLF`, closed-fence title `## When to Use`). |
| 4. Every path to the same invariant | fixed here | All callers (`extract_sections_strict`, `_derive_strict_sections_json`, `create_and_activate_revision`, `tx_create_revision`, `_prepare_skill_patch`) pass and enforce `expected_title`. |
| 5. Concurrency, shutdown and cutoffs | holds | Anchored lookup checks `exp_w` in `O(1)` or `<= 9` candidates followed by a single `O(N)` `_eval_when_split` pass. |
| 6. Authority, identity and scope | holds | Privacy checks still inspect extracted sections prior to storage writes. |
| 7. Fail closed at limits and on the unknown | fixed here | Same-marker (`~~~`/` ``` `), longer-marker (`~~~~`/` ```` `), and CRLF unclosed fences inside `when_to_use` fail `REVISION_CONFLICT` cleanly under known `title`. |
| 8. What actually left, and to whom | holds | Recovered `when_to_use` matches original body bytes verbatim whenever balanced; ambiguous/unclosed inputs never store truncated sections. |
| 9. The world outside the daemon | not applicable | Pure in-memory markdown recovery. |
| 10. Evidence and oracles | fixed here | `tests/integration/test_sp3_skill_submission.py` verifies every negative/positive variant across direct parser, both `SkillStore` paths, and `verification`-only `skill_patch`, plus regression coverage across `test_codex_remediation_c2_i1_i2_i3_i4_i7_i10`. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and fail-closed `REVISION_CONFLICT` recovery specification. |

---

## 2. R10-02 · P2 (R9-03) — Case A Full Quarantined Subtree, Junction Classification, Broken Symlink & Isolated Nested-Lock Oracles (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Recovery and rejection tree snapshots must inspect relative paths, entry types (symlinks, mount junctions, directories, files), and contents across both intact and quarantined/moved subtrees, excluding only the root lock file checked separately by bytes.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`:
     - Added `_is_junction_entry(p: Path) -> bool` (using `Path.is_junction()` when available plus `os.lstat(p)` `st_reparse_tag` / `FILE_ATTRIBUTE_REPARSE_POINT` inspection after `is_symlink()` check, with zero `os.name` / `sys.platform` branching) and `_read_link_target(p: Path, *, fallback: str) -> str`.
     - Updated `_snapshot_root_tree` to classify every entry in strict order: `symlink:<target>`, `junction:<target>`, `dir`, `file:<sha256>`, `other`, excluding only root `rel == Path("writer.lock")` when `exclude_root_lock=True`.
     - Strengthened Case A (`bd4ef4b` interrupted staging): added nested empty directory `store.restoring/nested-empty`, captured `staged_stage_a = _snapshot_root_tree(staged_root / "store.restoring", exclude_root_lock=False)` before `open_runtime`, asserted `_snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) == staged_stage_a`, and added a negative check proving an extra empty directory inside `abandoned_dirs[0]` breaks equality. Checked all `abandoned-*` assertions in `test_sp3_skill_restore.py`: Case A is the only `store.restoring.abandoned-*` comparison.
     - Kept empty-directory checks inside `test_codex_remediation_c1_c3_i6_i9_m2` and isolated two standalone oracle tests:
       - `test_snapshot_root_tree_nested_writer_lock_isolated`: tests root `writer.lock` vs nested `store.restoring/writer.lock` independently of empty-dir checks.
       - `test_snapshot_root_tree_junction_and_broken_symlink`: tests Windows junction vs `"dir"`, junction target modification (`C:\target-a` vs `C:\target-b`), `os.lstat` reparse fallback when `is_junction` is unavailable, deterministic broken symlink (`symlink:missing/target`), and real `os.symlink` broken link when permitted.
   - Checked `tests/architecture/test_remediation_i2_os01.py`: confirmed zero `os.name` or `sys.platform` usage introduced anywhere.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Quarantined `store.restoring.abandoned-*` subtree is compared in full (`exclude_root_lock=False`) against pre-crash `store.restoring/` including empty nested directories. |
| 2. Restore, rollback and migration rewind state | fixed here | Full relative-path subtree equality now covers both Case A quarantined stages and Case B published/retired directories. |
| 3. Old binaries, old data, version fences | holds | Applied identically across frozen `bd4ef4b`, frozen `04e51fc`, and current-HEAD assertions. |
| 4. Every path to the same invariant | fixed here | All root and subtree snapshots share `_snapshot_root_tree` and `_is_junction_entry`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Classification order (`symlink` -> `junction` -> `dir` -> `file` -> `other`) ensures junctions and symlinks never collapse into `"dir"` or `"file"`. |
| 6. Authority, identity and scope | fixed here | Standalone `test_snapshot_root_tree_nested_writer_lock_isolated` verifies nested `*/writer.lock` detection independently of directory checks. |
| 7. Fail closed at limits and on the unknown | fixed here | Empty dirs inside quarantined trees, junction vs dir, junction target changes, nested `writer.lock`, and dangling symlinks each fail oracle comparisons cleanly. |
| 8. What actually left, and to whom | holds | Quarantined `abandoned_dirs[0]` matches pre-crash stage bytes and empty dirs 1:1. |
| 9. The world outside the daemon | fixed here | Handles Windows mount/junction reparse attributes and cross-platform symlink/stat queries cleanly without `os.name`/`sys.platform` branching. |
| 10. Evidence and oracles | fixed here | Case A quarantined check, standalone `test_snapshot_root_tree_nested_writer_lock_isolated`, and standalone `test_snapshot_root_tree_junction_and_broken_symlink` provide isolated, non-masking test oracles. |
| 11. The document agrees with itself | holds | Matches SP3 crash-recovery staging preservation specification. |

---

## 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits)

1. **R10-01 (`I10`, `sb2_r11_red`):** `tests/integration/test_sp3_skill_submission.py:2667` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `AssertionError` on `'same-tl'` (`title="Head\n~~~ notes"`, `when_to_use="W\n~~~\n\n## When to Use\nX"`) where `SkillStore.create_and_activate_revision(..., sections=None)` persisted truncated `sections={'when_to_use': 'X', ...}` instead of `None`.
2. **R10-02 (`I9`, `sb2_r11_red`):** `tests/storage/test_sp3_skill_restore.py:2764` (`test_snapshot_root_tree_junction_and_broken_symlink`) — `AssertionError: [('junc_dir', 'dir')]` instead of `[('junc_dir', 'junction:C:\\target-a')]` before `_is_junction_entry` was implemented.

### 3.2 Final GREEN & Static Checks (strictly after final edit `_kernel_skills.py` & restorations)

- Targeted 10-file pytest run (`task-2639`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r11_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`93 passed in 215.87s (0:03:35)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check` -> exit `0`.
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/core/_kernel_skills.py`: `591` lines; `src/superbrain/storage/skills.py`: `573` lines; `src/superbrain/application/skills.py`: `585` lines; `src/superbrain/storage/restore.py`: `599` lines).

### 3.3 4 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically on its target assertion, restored & re-verified PASS)

1. **Mutant 1 (`R10-01` `src/superbrain/storage/skills.py` — `expected_title` forwarding):** Dropped `expected_title` forwarding in `_derive_strict_sections_json` (`expected_title=None`) -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** specifically at line `2670` (`AssertionError: ('same-tl', ... sections={'when_to_use': 'X', ...})`, `4.38s`) -> restored -> **PASSED** (verified in `task-2639` `93 passed in 215.87s`).
2. **Mutant 2 (`R10-02a` `tests/storage/test_sp3_skill_restore.py` — Case A / `"dir"` entries):** Omitted `"dir"` entries (`elif p.is_dir(): pass`) in `_snapshot_root_tree` -> `test_codex_remediation_c1_c3_i6_i9_m2` **FAILED** (`task-2582`, line `2171` in Case A: `AssertionError: assert ('nested-empty', 'dir') in ...`, `15.98s`) -> restored -> **PASSED** (`task-2588`, `1 passed in 58.43s`).
3. **Mutant 3 (`R10-02b` `tests/storage/test_sp3_skill_restore.py` — nested `writer.lock` ONLY):** Changed `rel == Path("writer.lock")` to `p.name == "writer.lock"` in `_snapshot_root_tree` -> `test_snapshot_root_tree_nested_writer_lock_isolated` **FAILED** specifically at line `2779` (`AssertionError: oracle missed nested store.restoring/writer.lock`, `0.82s`) -> restored -> **PASSED** (`1 passed in 0.68s`).
4. **Mutant 4 (`R10-02c` `tests/storage/test_sp3_skill_restore.py` — junction classification ONLY):** Disabled `_is_junction_entry(p)` branch (`elif False and _is_junction_entry(p):`) in `_snapshot_root_tree` -> `test_snapshot_root_tree_junction_and_broken_symlink` **FAILED** specifically at line `2800` (`AssertionError: [('junc_dir', 'dir')]`, `0.74s`) -> restored -> **PASSED** (verified in `task-2639` `93 passed in 215.87s (0:03:35)`).
