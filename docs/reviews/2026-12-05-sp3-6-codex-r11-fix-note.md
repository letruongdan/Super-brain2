# SP3-6 Codex Round 11 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `53b1a92a64d5f7e138242b50d9a6c31aeed161d2`).

---

## 1. R11-01 · P2 (I10) — Evaluate All Candidates Before `expected_title` Anchoring in `extract_sections_strict` (`_kernel_skills.py`)

1. **Invariant.** Legacy structural section recovery must verify that balanced top-level headings do not admit multiple splits before accepting a caller-supplied title anchor, and must fall back cleanly to structural fence-balance resolution when a promoted metadata title differs from the rendered Markdown title.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`, lines 458-537; 591 lines `<= 600`):
     - Always evaluates all `w_i in w_candidates` once via `_eval_when_split(lines, w_i, next_nz, body_header_by_line, n)` into `eval_by_w[w_i] = (title_bal, body_cnt, split)` while computing `bal_total`, `bal_winner`, `unbal_total`, and `unbal_w0_winner` (short-circuiting at `bal_total >= 2`).
     - Evaluates `if bal_total >= 2:` **first**, unconditionally raising `ErrorCode.REVISION_CONFLICT` before considering `expected_title` — preventing a metadata `title` from anchoring past a nested top-level `## When to Use` heading inside `when_to_use`.
     - When `bal_total < 2` and `expected_title is not None`: resolves `anchored_w = _find_anchored_when(lines, w_candidates, expected_title, n)`.
       - If `anchored_w is not None`: reads `(a_bal, a_cnt, a_split)` from `eval_by_w[anchored_w]` and requires `a_cnt == 1 and a_split is not None and (a_bal or anchored_w == w_candidates[0])`, raising `ErrorCode.REVISION_CONFLICT` otherwise (preserving R10-01 unclosed-body-fence rejection across same-marker, longer-marker, and CRLF variants).
       - If `anchored_w is None` (e.g., promoted metadata `title` over unchanged rendered Markdown): resolves via the structural two-tier rule (`bal_total == 1 and bal_winner is not None` -> `bal_winner`; `elif bal_total == 0 and unbal_total == 1 and unbal_w0_winner is not None` -> `unbal_w0_winner`; else `ErrorCode.REVISION_CONFLICT`), restoring recovery when rendered titles contain closed-fence `## When to Use` headings alongside promoted metadata titles.
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, `create_and_activate_revision`, `tx_create_revision`, 573 lines `<= 600`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch`, 585 lines `<= 600`): both pass the stored/caller `title` cleanly via `expected_title` and delegate all section extraction to `extract_sections_strict`.
   - Strengthened `tests/integration/test_sp3_skill_submission.py`:
     - Added R11-01 mis-anchoring negative test (`title="Head"`, `when_to_use="W\n\n## When to Use\nX"`, metadata `title="Head\n\n## When to Use\nW"`) verifying `REVISION_CONFLICT` / `sections is None` across `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, `SkillStore.tx_create_revision(sections=None)`, and legacy `sections_json = NULL` partial `skill_patch`.
     - Added R11-01 reverse-regression and simple-structure tests (`title="Head\n~~~md\n\n## When to Use\nEx\n~~~"` with metadata `"Promoted title"`, plus `"Simple Head"` with `"Simple Head"` / `"Promoted Simple"`) recovering `"when_to_use"` cleanly across all 4 paths while keeping all 6 reject + 5 accept R10-01 cases passing.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure deterministic markdown extraction completes prior to persistence writes. |
| 2. Restore, rollback and migration rewind state | fixed here | Migrated/promoted `sections_json = NULL` revisions with renamed metadata `title` and closed-fence rendered headings patch safely without losing omitted sections. |
| 3. Old binaries, old data, version fences | fixed here | Preserves compatibility for promoted metadata titles (`anchored_w is None` -> structural fence-balance fallback) alongside R10-01 unclosed-title anchoring. |
| 4. Every path to the same invariant | fixed here | Verified identically via `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, `SkillStore.tx_create_revision(sections=None)`, and `_prepare_skill_patch` on `sections_json = NULL`. |
| 5. Concurrency, shutdown and cutoffs | holds | `eval_by_w` evaluates each `w_i in w_candidates` (`<= 9` bounded by `MAX_SKILL_TITLE_CHARS == 128`) at most once in `O(N)`. |
| 6. Authority, identity and scope | holds | Content policy checks run on extracted fields before storage transactions commit. |
| 7. Fail closed at limits and on the unknown | fixed here | `bal_total >= 2` raises `REVISION_CONFLICT` ahead of `anchored_w` so metadata `title` cannot mask a second balanced `## When to Use` heading. |
| 8. What actually left, and to whom | holds | Partial patches never truncate inherited `when_to_use` fields when ambiguous. |
| 9. The world outside the daemon | not applicable | In-memory markdown recovery boundary. |
| 10. Evidence and oracles | fixed here | Covers mis-anchor negative, reverse promoted-title closed-fence control, simple match/renamed controls, and all R10-01 positive/negative cases across all 4 paths. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`) and fail-closed `REVISION_CONFLICT` recovery specification. |

---

## 2. R11-02 · P2 (R9-03) — Root Entry-Type Snapshot, `_UnreadableTarget`, & Non-Mount Reparse Classification (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Filesystem tree snapshots must record the entry type of the compared subtree root itself, distinguish mount junctions and non-mount reparse points from plain directories, and ensure unreadable link or reparse targets never compare equal.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py`:
     - Defined `@dataclass(frozen=True, eq=False) class _UnreadableTarget` (`kind: str`, `detail: str = ""`, `__eq__` unconditionally returning `False`, `__lt__` ordering deterministically) so unreadable link/reparse entries fail `snap1 == snap2` and satisfy `snap1 != snap2`.
     - Replaced `_is_junction_entry` and `_read_link_target` with `_read_link_or_unreadable` and `_classify_fs_entry(p: Path) -> str | _UnreadableTarget` (zero `os.name`/`sys.platform` branching) classifying in strict order:
       1. `if p.is_symlink():` -> `symlink:<target>` or `_UnreadableTarget("symlink")`
       2. Mount/junction (`is_junction()` or `st_reparse_tag == IO_REPARSE_TAG_MOUNT_POINT`) -> `junction:<target>` or `_UnreadableTarget("junction")`
       3. Non-mount reparse (`(st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT)` or `st_reparse_tag != 0`) -> `reparse:<tag:#x>:<target>` or `_UnreadableTarget("reparse", f"tag={tag:#x}")`
       4. `if p.is_dir():` -> `"dir"`
       5. `if p.is_file():` -> `f"file:{sha256}"`
       6. Else `"other"`.
     - Updated `_snapshot_root_tree(root_d, ...)` to ALWAYS record `(".", _classify_fs_entry(root_d))` before iterating `root_d.rglob("*")`, catching Case A quarantined `abandoned_dirs[0]` or Case B published `store/` root replacement by a symlink or junction pointing to an identical child tree.
     - Updated exact-list assertions in `test_snapshot_root_tree_junction_and_broken_symlink` to include leading `(".", "dir")`.
     - Added standalone `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse` verifying: root directory vs symlink/junction over identical child trees, two unreadable junctions (`snap_ua != snap_ub and not (snap_ua == snap_ub)`), non-mount reparse tag `0x80000018` (readable and unreadable), alongside readable broken symlink equality preservation.
   - Checked `tests/architecture/test_remediation_i2_os01.py`: passes with zero `os.name` / `sys.platform` usage.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Subtree root entry type (`"."`) prevents symlink/junction root substitution from passing Case A or Case B subtree equality. |
| 2. Restore, rollback and migration rewind state | fixed here | Both quarantined `abandoned-*` and published `store/` trees check root entry type plus full descendants. |
| 3. Old binaries, old data, version fences | holds | Applied identically across frozen `bd4ef4b`, `04e51fc`, and current-HEAD snapshots. |
| 4. Every path to the same invariant | fixed here | Root and child entries share `_classify_fs_entry` inside `_snapshot_root_tree`. |
| 5. Concurrency, shutdown and cutoffs | holds | Classification order keeps symlinks, mount junctions, non-mount reparse points, dirs, and files mutually distinct. |
| 6. Authority, identity and scope | holds | Root `writer.lock` exclusion remains scoped strictly to `rel == Path("writer.lock")` with nested locks always hashed. |
| 7. Fail closed at limits and on the unknown | fixed here | Unreadable link/reparse targets return `_UnreadableTarget` whose `__eq__` always returns `False` so two unreadable reparse entries never compare equal. |
| 8. What actually left, and to whom | holds | Only matching entry types with verified readable matching targets or file hashes compare equal. |
| 9. The world outside the daemon | fixed here | Uses `is_junction()` + `os.lstat` reparse attributes/tags with zero `os.name`/`sys.platform` branching. |
| 10. Evidence and oracles | fixed here | `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse` covers root symlink/junction, unreadable junctions, non-mount reparse tag `0x80000018`, plus existing junction/broken-symlink/nested-lock tests. |
| 11. The document agrees with itself | holds | Matches crash-recovery preservation invariants. |

---

## 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits)

1. **R11-01 (`I10`, `sb2_r12_red`):** `tests/integration/test_sp3_skill_submission.py:2731` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `Failed: DID NOT RAISE BrainError` when `expected_title="Head\n\n## When to Use\nW"` matched a later candidate inside Markdown rendered from `title="Head"`, `when_to_use="W\n\n## When to Use\nX"`.
2. **R11-02 (`I9`, `sb2_r12_red`):** `tests/storage/test_sp3_skill_restore.py:2861` (`test_snapshot_root_tree_root_entry_type_and_unreadable_reparse`) — `AssertionError: assert ('.', 'dir') in [('marker.txt', 'file:...')]` before `_snapshot_root_tree` classified the root directory itself.

### 3.2 Final GREEN & Static Checks (strictly after final edit & restorations)

- Targeted 10-file pytest run (`task-2740`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r12_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`94 passed in 219.02s (0:03:39)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check` -> exit `0`.
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/core/_kernel_skills.py`: `591` lines; `src/superbrain/storage/skills.py`: `573` lines; `src/superbrain/application/skills.py`: `585` lines; `src/superbrain/storage/restore.py`: `599` lines).

### 3.3 3 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically at its target assertion, restored & re-verified PASS)

1. **Mutant 1 (`R11-01` `src/superbrain/core/_kernel_skills.py` — `bal_total >= 2` precedence):** Moved `if anchored_w is not None:` ahead of `if bal_total >= 2:` inside `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** specifically at line `2731` (`Failed: DID NOT RAISE BrainError`, `4.90s`) -> restored -> **PASSED** (`task-2707`, `1 passed in 8.74s`).
2. **Mutant 2 (`R11-02a` `tests/storage/test_sp3_skill_restore.py` — root entry type `(".", ...)`):** Omitted leading `(".", _classify_fs_entry(root_d))` inside `_snapshot_root_tree` -> `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse` **FAILED** specifically at line `2877` (`AssertionError: assert ('.', 'dir') in ...`, `0.81s`) -> restored -> **PASSED** (`1 passed in 0.60s`).
3. **Mutant 3 (`R11-02b` `tests/storage/test_sp3_skill_restore.py` — unreadable link / non-mount reparse):** Collapsed unreadable targets to constant string `f"{kind}:<reparse>"` instead of `_UnreadableTarget(kind, ...)` inside `_read_link_or_unreadable` -> `test_snapshot_root_tree_root_entry_type_and_unreadable_reparse` **FAILED** specifically at line `2921` (`AssertionError: assert ([('.', 'dir'), ('j', 'junction:<reparse>')] != [('.', 'dir'), ('j', 'junction:<reparse>')])`, `0.78s`) -> restored -> **PASSED** (verified in `task-2740`, `94 passed in 219.02s (0:03:39)`).
