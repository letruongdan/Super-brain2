# SP3-6 Codex Round 12 Remediation — 3-Part Fix Notes, RED->GREEN & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `5383667a93fa37b3d1c4083b8f8242194e87b06f`).

---

## 1. R12-01 · P2 (I10) — Fail-Closed Single-Boundary `## When to Use` Recovery Without Metadata Title Anchoring (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py`)

1. **Invariant.** Legacy structural section recovery from rendered Markdown without persisted `sections_json` must rely solely on unambiguous structural delimiters inside the rendered document rather than mutable metadata anchors, and must fail closed with `ErrorCode.REVISION_CONFLICT` whenever an unclosed fence before the first top-level delimiter coexists with any subsequent section delimiter.
2. **Sibling sweep.**
   - Updated `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`, lines 377-478; `532` lines `<= 600`):
     - Removed `_find_anchored_when`, `_eval_when_split`, and the `expected_title` keyword parameter from `extract_sections_strict(md_text: str) -> dict[str, str]`, eliminating metadata-title disambiguation over byte-identical legacy Markdown.
     - Computes `raw_w` (`\n\n## When to Use`) and `w_candidates = _filter_when_candidates(lines, raw_w)`, requiring non-empty matches with `w_candidates[0] == raw_w[0]`, and locks strictly to `w_0 = raw_w[0]`.
     - Scans the rendered title span `[lines[0][2:], *lines[1 : w_0 - 1]]` for fence balance `fence_t` via `_strip_single_fence_marker`. Whenever `fence_t is not None and len(raw_w) > 1`, raises `BrainError(ErrorCode.REVISION_CONFLICT, ...)` immediately — rejecting cross-boundary open/closed fence ambiguities while preserving unambiguous `len(raw_w) == 1` multi-line fence titles.
     - Executes a single-pass `O(N)` body fence scan starting at `w_0 + 1` with fresh `fence = None` collecting all 5 section keys from `_ORDERED_SECTION_HEADERS` outside fences, requiring EOF `fence is None`.
     - Runs the 4-stage `O(N)` suffix DP (`harness_notes -> verification -> pitfalls -> procedure`), requires `cnt_w == 1`, and rejects any unfenced duplicate `## When to Use` within `MAX_SKILL_TITLE_CHARS` admitting a valid downstream split (`extra_w = _filter_when_candidates(lines, body_cands["when_to_use"])` with `proc_suf_cnt[next_nz[w_k + 1] + 2] > 0`).
   - Updated `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, lines 68-81; `create_and_activate_revision`, line 259; `tx_create_revision`, line 341; `571` lines `<= 600`): removed `expected_title` forwarding so storage-layer `sections_json` derivation matches `extract_sections_strict(skill_md_bytes.decode("utf-8"))` identically across `create_and_activate_revision` and `tx_create_revision`.
   - Updated `src/superbrain/application/skills.py` (`_prepare_skill_patch`, lines 250-254; `585` lines `<= 600`): removed `expected_title=parent.title` on legacy `sections_json = NULL` partial patches while continuing full-field replacement (`when_to_use`, `procedure`, `pitfalls`, `verification`, `harness_notes`) without calling `extract_sections_strict`.
   - Checked `src/superbrain/core/_kernel_skills.py` (`extract_sections` legacy non-strict helper): checked untouched for non-patch callers; strict `sections_json` derivation and partial `skill_patch` recovery share `extract_sections_strict` exclusively.
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`, lines 2589-2719):
     - Verified fail-closed `REVISION_CONFLICT` (`sections is None` in both `create_and_activate_revision` and `tx_create_revision`, partial `skill_patch` rejected with `REVISION_CONFLICT`, full 5-field replacement `skill_patch` persisted cleanly) across all 14 cross-boundary/fence-balance/duplicate-header variants: `same-tl-match`, `same-tl-prom`, `same-bt-match`, `same-bt-prom`, `long-tl-prom`, `long-bt-match`, `crlf-tl-prom`, `crlf-bt-match`, `cf-t-plain`, `cf-t-prom`, `cf-t-fenced`, `unbal-t-cf-w`, `unbal-t-bal-w`, `mis-anchor`.
     - Added positive controls: persisted `sections_json` from normal `skill_draft` -> real `svc.activate_skill` -> verification-only partial `skill_patch` preserves closed-fence `## When to Use` in `title` cleanly; simple single-boundary promoted/matching titles recover cleanly across all paths.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure deterministic parser runs prior to durable persistence writes. |
| 2. Restore, rollback and migration rewind state | fixed here | Legacy/migrated `sections_json = NULL` rows with unclosed or closed multi-delimiter titles fail closed until all 5 content fields are explicitly supplied, while persisted `sections_json` rows remain exact across partial patches. |
| 3. Old binaries, old data, version fences | fixed here | Simple unambiguous legacy rows (`len(raw_w) == 1` or balanced titles with no duplicate header in `MAX_SKILL_TITLE_CHARS`) recover cleanly without requiring `sections_json`, while byte-identical ambiguous rows fail closed regardless of metadata `title`. |
| 4. Every path to the same invariant | fixed here | Verified across `extract_sections_strict`, `SkillStore.create_and_activate_revision(sections=None)`, `SkillStore.tx_create_revision(sections=None)`, `SkillService` partial `skill_patch` (`sections_json = NULL`), full 5-field `skill_patch`, and persisted `sections_json` partial `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | Single `O(N)` title scan + single `O(N)` body scan + single 4-stage `O(N)` suffix DP; removed multi-candidate re-scan. |
| 6. Authority, identity and scope | holds | Mutable metadata `title` has zero influence on Markdown section boundary selection; full privacy checks continue running on resolved fields before DB commit. |
| 7. Fail closed at limits and on the unknown | fixed here | Any `fence_t is not None and len(raw_w) > 1` or ambiguous `extra_w` within `MAX_SKILL_TITLE_CHARS` (`128`) or unclosed body fence raises `ErrorCode.REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Prevents silent content misattribution or truncation between `title` and `when_to_use` on partial patches. |
| 9. The world outside the daemon | not applicable | In-memory UTF-8 Markdown section recovery. |
| 10. Evidence and oracles | fixed here | 14 negative variants paired with persisted `sections_json` closed-fence `skill_draft -> activate_skill -> partial patch`, full 5-field replacement patch, and simple promoted/matching controls. |
| 11. The document agrees with itself | holds | Matches `MAX_SKILL_TITLE_CHARS` (`128`), `_ORDERED_SECTION_HEADERS`, and fail-closed `REVISION_CONFLICT` recovery contract. |

---

## 2. R12-02 · P2 (R9-03) — Fail-Closed Explicit `os.scandir` Traversal in `_snapshot_root_tree` (`tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Filesystem subtree snapshot utilities used as test oracles must surface every directory enumeration error immediately rather than silently skipping unreadable subtrees.
2. **Sibling sweep.**
   - Updated `tests/storage/test_sp3_skill_restore.py` (`_snapshot_root_tree`, lines 118-147):
     - Replaced `root_d.rglob("*")` (which silently ignores `PermissionError` from internal `os.scandir` in Python 3.14) with an explicit iterative `os.scandir` stack walk starting after `root_kind = _classify_fs_entry(root_d)` and `if root_kind != "dir": return entries`.
     - Never catches `PermissionError` or `OSError` during `os.scandir(cur_dir)` or entry iteration at root or any subdirectory.
     - Filters `exclude_root_lock` (`child_parts == ("writer.lock",)`) and `exclude_top_exact` / `exclude_top_prefixes` before classifying `child_p = Path(child.path)` via `_classify_fs_entry(child_p)`, preserving all existing `monkeypatch` probes (`Path.is_symlink`, `Path.is_junction`, `os.lstat`, `os.readlink`) and descending only when `kind == "dir"`.
   - Strengthened `tests/storage/test_sp3_skill_restore.py`:
     - Added post-reopen Case A verification (`st_rep` vs `pre_abandoned` snapshot check) inside `test_codex_remediation_c1_c3_i6_i9_m2`.
     - Added `test_snapshot_root_tree_enumeration_errors_fail_closed` verifying: `PermissionError` propagated on unreadable root directory, `PermissionError` propagated on unreadable nested subdirectory, readable empty directory positive control, and `PermissionError` propagation on both Case A (`abandoned_dirs`) and Case B (`store/`) snapshots.
   - Checked `tests/architecture/test_remediation_i2_os01.py`: passes cleanly with zero `os.name` / `sys.platform` usage.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | fixed here | Crash-recovery tree preservation checks in Case A and Case B can no longer miss uninspected subtrees on enumeration errors. |
| 2. Restore, rollback and migration rewind state | fixed here | Both quarantined `abandoned-*` and published `store/` post-restore tree comparisons propagate `os.scandir` errors. |
| 3. Old binaries, old data, version fences | holds | Same fail-closed walker applies across `bd4ef4b`, `04e51fc`, and current-HEAD recovery assertions. |
| 4. Every path to the same invariant | fixed here | Root directory and every descended `"dir"` child share the same unhandled `os.scandir` loop inside `_snapshot_root_tree`. |
| 5. Concurrency, shutdown and cutoffs | holds | Uses explicit bounded iterative `stack` with context-managed `with os.scandir(cur_dir) as it:` descriptor cleanup. |
| 6. Authority, identity and scope | holds | Exclusions apply strictly to root `writer.lock` and explicitly excluded top-level directories while hashing nested lock files. |
| 7. Fail closed at limits and on the unknown | fixed here | Unreadable directories at root or nested depths raise `PermissionError` / `OSError` instead of returning truncated tree lists. |
| 8. What actually left, and to whom | holds | No silent partial snapshots are accepted as equivalent trees. |
| 9. The world outside the daemon | fixed here | Relies directly on `os.scandir` + `_classify_fs_entry` without `os.name`/`sys.platform` branching or `Path.rglob("*")` error suppression. |
| 10. Evidence and oracles | fixed here | `test_snapshot_root_tree_enumeration_errors_fail_closed` covers root `PermissionError`, subdir `PermissionError`, Case A/B scandir failures, and readable empty-dir positive control. |
| 11. The document agrees with itself | holds | Matches crash-recovery directory preservation oracle requirements. |

---

## 3. Observed RED -> GREEN & Isolated Behavioral Mutation Receipts

### 3.1 Original RED (observed BEFORE `src/` and `_snapshot_root_tree` edits)

1. **R12-01 (`I10`, `sb2_r13_red`):** `tests/integration/test_sp3_skill_submission.py:2606` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) — `Failed: DID NOT RAISE BrainError` (`expected_title` / multi-candidate recovery accepted `same-tl-prom`).
2. **R12-02 (`R9-03`, `sb2_r13_red`):** `tests/storage/test_sp3_skill_restore.py:2994` (`test_snapshot_root_tree_enumeration_errors_fail_closed`) — `Failed: DID NOT RAISE PermissionError` (`Path.rglob("*")` silently ignored `PermissionError`).

### 3.2 Final GREEN & Static Checks (strictly after final edit & all restorations)

- Targeted 10-file pytest run (`task-2902`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r13_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`95 passed in 238.07s (0:03:58)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check -- src/ tests/ docs/` -> exit `0`.
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`** (`src/superbrain/core/_kernel_skills.py`: `532` lines; `src/superbrain/storage/skills.py`: `571` lines; `src/superbrain/application/skills.py`: `585` lines).

### 3.3 3 Separate Isolated Behavioral Mutation Receipts (one at a time, each failing specifically at its target assertion, restored & re-verified PASS)

1. **Mutant 1 (`R12-01` `src/superbrain/core/_kernel_skills.py` — `fence_t is not None and len(raw_w) > 1` guard):** Temporarily gated out the `if fence_t is not None and len(raw_w) > 1:` fail-closed guard (`if False and ...`) inside `extract_sections_strict` -> `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences` **FAILED** specifically at line `2606` (`Failed: DID NOT RAISE BrainError`, `5.21s`) -> restored -> **PASSED** (`task-2868`, `1 passed in 9.21s`).
2. **Mutant 2 (`R12-02a` `tests/storage/test_sp3_skill_restore.py` — root `PermissionError`):** Reverted `_snapshot_root_tree` directory walk from explicit `os.scandir` to `root_d.rglob("*")` -> `test_snapshot_root_tree_enumeration_errors_fail_closed` **FAILED** specifically at line `2994` (`Failed: DID NOT RAISE PermissionError`, `0.90s`) -> restored -> **PASSED** (`1 passed in 0.70s`).
3. **Mutant 3 (`R12-02b` `tests/storage/test_sp3_skill_restore.py` — subdirectory `PermissionError`):** Kept `os.scandir` strict at `root_d` while catching `PermissionError` on subdirectories (`cur_dir != root_d`) -> `test_snapshot_root_tree_enumeration_errors_fail_closed` passed root checks and **FAILED** specifically at line `3023` (`Failed: DID NOT RAISE PermissionError`, `0.87s`) -> restored -> **PASSED** (verified in `task-2902`, `95 passed in 238.07s (0:03:58)`).
