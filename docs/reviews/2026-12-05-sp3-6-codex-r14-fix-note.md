# SP3-6 Codex Round 14 Remediation — 3-Part Fix Notes, Verbatim Diffs & Mutation Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `77b8eac94f5aa6b292a4c8fb7428a14e9930529d`, with zero `src/` edits).

---

## 1. R14-01 · P2 · I10 — `[1, 0, 1]` 3-Candidate Dual-Split Tests & `w_candidates[1:2]` Mutation Proof (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Test suites covering multi-candidate legacy Markdown recovery must verify cases where an intermediate heading fails decomposition (`cnt == 0`) while a later candidate within `MAX_SKILL_TITLE_CHARS` yields a second valid split (`cnt > 0`), ensuring candidate scanning never stops after checking only the second candidate.
2. **Sibling sweep.**
   - Checked `src/superbrain/core/_kernel_skills.py` (`extract_sections_strict`, lines 429-488; `542` lines `<= 600`): line 470 iterates `for w_k in w_candidates[1:]` (`_eval_body_dp(...) > 0`), rejecting `[1, 0, 1]` across all `<= 8` extra candidates within `MAX_SKILL_TITLE_CHARS == 128`. Kept untouched (`git diff --name-only 77b8eac9..HEAD -- src/` empty).
   - Checked `src/superbrain/storage/skills.py` (`_derive_strict_sections_json`, `create_and_activate_revision`, `tx_create_revision`, `571` lines `<= 600`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch`, `585` lines `<= 600`): both call `extract_sections_strict` directly.
   - Strengthened `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`, lines 2774-2860):
     - Added `[1, 0, 1]` 3-candidate variants for tilde (`tl`: `"~~~\n\n## When to Use\n~~~\n\n## When to Use\nX"`), backtick (`bt`: `"```\n\n## When to Use\n```\n\n## When to Use\nX"`), and CRLF fences (`crlf`: `"~~~\r\n\n## When to Use\n~~~\r\n\n## When to Use\nX"`), asserting:
       1. `len(_filter_when_candidates(...)) == 3` and per-candidate `_eval_body_dp` counts `== [1, 0, 1]`;
       2. `extract_sections_strict` raises `BrainError(ErrorCode.REVISION_CONFLICT)`;
       3. `SkillStore.create_and_activate_revision(sections=None)` and `SkillStore.tx_create_revision(sections=None)` store `sections is None`;
       4. legacy `sections_json = NULL` `verification`-only partial `skill_patch` fails with `ErrorCode.REVISION_CONFLICT`;
       5. full 5-field replacement `skill_patch` succeeds cleanly (initially asserted on `when_to_use` at `a8e54822`; upgraded to full 5-key dictionary equality with empty/non-empty `harness_notes` and partial-patch follow-up in `docs/reviews/2026-12-05-sp3-6-codex-r15-fix-note.md`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Verified before any storage mutation; `sections=None` persisted on both `SkillStore` paths. |
| 2. Restore, rollback and migration rewind state | holds | Legacy `sections_json = NULL` rows with `[1, 0, 1]` layout fail closed on partial `skill_patch` until all 5 content fields are provided. |
| 3. Old binaries, old data, version fences | holds | Production `extract_sections_strict` already handles `w_candidates[1:]` uniformly across all `<= 8` candidates. |
| 4. Every path to the same invariant | fixed here | Tests `[1, 0, 1]` across `extract_sections_strict`, `create_and_activate_revision(sections=None)`, `tx_create_revision(sections=None)`, partial `skill_patch`, and full 5-field `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `O(N)` (`<= 9` bounded `_eval_body_dp` scans). |
| 6. Authority, identity and scope | holds | Independent of metadata fields; full privacy checks run on full-field replacement patches. |
| 7. Fail closed at limits and on the unknown | fixed here | Rejects when any `w_k in w_candidates[1:]` (specifically candidate 2 in `[1, 0, 1]`) has `_eval_body_dp(...)[0] > 0`. |
| 8. What actually left, and to whom | holds | Prevents silent boundary shift across candidates 0 and 2 on partial `skill_patch`. |
| 9. The world outside the daemon | not applicable | In-memory Markdown recovery test coverage. |
| 10. Evidence and oracles | fixed here | Confirmed `w_candidates[1:2]` mutant passes all earlier R7-R13 checks and fails specifically at the new `[1, 0, 1]` assertion (`test_sp3_skill_submission.py:2802`, `5.46s`). |
| 11. The document agrees with itself | holds | Aligns with `MAX_SKILL_TITLE_CHARS == 128` multi-candidate ambiguity rule. |

---

## 2. R14-02 · P3 — Exact Reproducible Case A Mutation Diffs & Assertion Traces (`docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md`, `tests/storage/test_sp3_skill_restore.py`)

1. **Invariant.** Mutation receipts supporting test-oracle claims must state the exact diff applied and the exact assertion line observed to fail under that diff, matching reproducible execution.
2. **Sibling sweep.**
   - Audited `tests/storage/test_sp3_skill_restore.py` (`test_codex_remediation_c1_c3_i6_i9_m2`, lines 2231-2269): confirmed Case A full-tree baseline (`:2232`), extra quarantined dir insertion (`:2235`), quarantined dir rename (`:2239`), post-restore equality (`:2241`), and post-reopen equality (`:2265`) + exact dir-list assertion (`:2266`) operate cleanly without `exclude_top_prefixes` masking `store.restoring.abandoned-*`.
   - Executed and recorded verbatim `git diff`, exact runnable `uv run pytest` commands, and **elided pytest excerpts** (full un-elided `-vv` outputs archived in `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r16.log`, updated in Round 16) for all 4 Case A mutation cases (`Mutant 2a` `:2235`, `Mutant 2b1` `:2241`, `Mutant 2b2` `:2239`, `Mutant 2c` `:2265`), restoring via `git checkout -- tests/storage/test_sp3_skill_restore.py` after each run.
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md` (line 115) with a concise factual correction pointing to the exact `:2232` + `:2235` diff and this note.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Case A crash-recovery full-tree checks remain unchanged and verified across all assertions (`:2232-:2269`). |
| 2. Restore, rollback and migration rewind state | holds | Quarantine directory insertion, rename, and reopen parity remain enforced without prefix exclusions. |
| 3. Old binaries, old data, version fences | holds | Applied on `bd4ef4b` `UNSUPPORTED_VERSION` reopen flow. |
| 4. Every path to the same invariant | holds | Insertion (`:2235`), rename (`:2239`), restore parity (`:2241`), and reopen parity (`:2265`) each have dedicated mutation verification. |
| 5. Concurrency, shutdown and cutoffs | holds | Preserves 3-field monotonic `writer.lock` checks across reopen. |
| 6. Authority, identity and scope | holds | Preserves exact `[abandoned_dirs[0].name]` quarantine directory check (`:2266`). |
| 7. Fail closed at limits and on the unknown | holds | Any added, renamed, or dropped `store.restoring.abandoned-*` entry invalidates `post_stage_a_full`. |
| 8. What actually left, and to whom | holds | Quarantined subtree bytes are verified unchanged across reopen. |
| 9. The world outside the daemon | holds | Verifies real filesystem directories via `_snapshot_root_tree`. |
| 10. Evidence and oracles | fixed here | Captured verbatim `git diff` and exact `pytest` failure traces for `:2235`, `:2241`, `:2239`, and `:2265`. |
| 11. The document agrees with itself | fixed here | Corrected `docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md:115` to match the exact `:2232`+`:2235` diff reproduced here. |

---

## 3. Verbatim Isolated Mutation Diffs & Receipts

### 3.1 Mutant 1 (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`)

**Exact `git diff`:**
```diff
diff --git a/src/superbrain/core/_kernel_skills.py b/src/superbrain/core/_kernel_skills.py
index 252731e..9c7b6eb 100644
--- a/src/superbrain/core/_kernel_skills.py
+++ b/src/superbrain/core/_kernel_skills.py
@@ -467,7 +467,7 @@ def extract_sections_strict(md_text: str) -> dict[str, str]:
             ErrorCode.REVISION_CONFLICT,
             "ambiguous legacy skill markdown; supply all content fields in skill_patch",
         )
-    if any(_eval_body_dp(lines, w_k, next_nz, body_header_by_line, n)[0] > 0 for w_k in w_candidates[1:]):
+    if any(_eval_body_dp(lines, w_k, next_nz, body_header_by_line, n)[0] > 0 for w_k in w_candidates[1:2]):
         raise BrainError(
             ErrorCode.REVISION_CONFLICT,
             "ambiguous legacy skill markdown; supply all content fields in skill_patch",
```

**Exact command:** `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut1" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` *(re-verified un-elided FAIL run with `-vv` in `mutants_r16.log:1-33`)*

**Full un-elided FAIL output (`sb2_r15_mut1`):**
```text
F                                                                        [100%]
================================== FAILURES ===================================
_ test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences _
tests\integration\test_sp3_skill_submission.py:2802: in test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences
    with pytest.raises(BrainError) as exc_r14:
         ^^^^^^^^^^^^^^^^^^^^^^^^^
E   Failed: DID NOT RAISE BrainError
=========================== short test summary info ===========================
FAILED tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences
1 failed in 5.46s
```
**Post-revert pytest (`task-3074`; `-vv` pytest run recorded in `mutants_r16.log:34-45`):** After running `git checkout -- src/superbrain/core/_kernel_skills.py` cleanly prior to the test run, `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut1_ok" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> `1 passed in 10.55s` (`mutants_r16.log:34-45` records the `-vv` pytest command and `1 passed in 13.42s` output only).

---

### 3.2 Mutant 2a (`R14-02` — Case A insertion check `:2232` & `:2235`)

**Exact `git diff`:**
```diff
diff --git a/tests/storage/test_sp3_skill_restore.py b/tests/storage/test_sp3_skill_restore.py
index b6c4a56..0cdf4dc 100644
--- a/tests/storage/test_sp3_skill_restore.py
+++ b/tests/storage/test_sp3_skill_restore.py
@@ -2229,10 +2229,10 @@ def test_codex_remediation_c1_c3_i6_i9_m2(trusted_tmp: Path) -> None:
     after_snap_a = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     assert after_snap_a == live_snap_a
     # Codex R13-03: Capture full root tree including all quarantined store.restoring.abandoned-* directories.
-    post_stage_a_full = _snapshot_root_tree(staged_root)
+    post_stage_a_full = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     _ab_extra_dir = staged_root / "store.restoring.abandoned-extra"
     _ab_extra_dir.mkdir()
-    assert _snapshot_root_tree(staged_root) != post_stage_a_full
+    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) != post_stage_a_full
     _ab_extra_dir.rmdir()
     _ab_renamed = staged_root / "store.restoring.abandoned-renamed"
     abandoned_dirs[0].rename(_ab_renamed)
```

**Exact command:** `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut2a" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` *(re-verified un-elided with `-vv` in `mutants_r16.log:145-182`)*

**Elided pytest excerpt (`task-3082`, `sb2_r15_mut2a`; see `mutants_r16.log:145-182` for complete `-vv` diff):**
```text
F                                                                        [100%]
================================== FAILURES ===================================
____________________ test_codex_remediation_c1_c3_i6_i9_m2 ____________________
tests\storage\test_sp3_skill_restore.py:2235: in test_codex_remediation_c1_c3_i6_i9_m2
    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) != post_stage_a_full
E   AssertionError: assert ... != ...
=========================== short test summary info ===========================
FAILED tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2
1 failed in 17.68s
```
**Reverted:** Executed `git checkout -- tests/storage/test_sp3_skill_restore.py` prior to subsequent runs (un-elided Case A post-revert pytest run recorded separately in `mutants_r16.log:913-924`).

---

### 3.3 Mutant 2b1 (`R14-02` — Case A baseline `:2232` only; `:2235` & `:2239` pass, `:2241` fails)

**Exact `git diff`:**
```diff
diff --git a/tests/storage/test_sp3_skill_restore.py b/tests/storage/test_sp3_skill_restore.py
index b6c4a56..5f69016 100644
--- a/tests/storage/test_sp3_skill_restore.py
+++ b/tests/storage/test_sp3_skill_restore.py
@@ -2229,7 +2229,7 @@ def test_codex_remediation_c1_c3_i6_i9_m2(trusted_tmp: Path) -> None:
     after_snap_a = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     assert after_snap_a == live_snap_a
     # Codex R13-03: Capture full root tree including all quarantined store.restoring.abandoned-* directories.
-    post_stage_a_full = _snapshot_root_tree(staged_root)
+    post_stage_a_full = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     _ab_extra_dir = staged_root / "store.restoring.abandoned-extra"
     _ab_extra_dir.mkdir()
     assert _snapshot_root_tree(staged_root) != post_stage_a_full
```

**Exact command:** `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut2b1" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` *(re-verified un-elided with `-vv` in `mutants_r16.log:184-525`)*

**Elided pytest excerpt (`task-3090`, `sb2_r15_mut2b1`; see `mutants_r16.log:184-525` for complete `-vv` diff):**
```text
F                                                                        [100%]
================================== FAILURES ===================================
____________________ test_codex_remediation_c1_c3_i6_i9_m2 ____________________
tests\storage\test_sp3_skill_restore.py:2241: in test_codex_remediation_c1_c3_i6_i9_m2
    assert _snapshot_root_tree(staged_root) == post_stage_a_full
E   AssertionError: assert [('.', 'dir')..., 'dir'), ...] == [('.', 'dir')..., 'dir'), ...]
E     At index 29 diff: ('store.restoring.abandoned-...', 'dir') != ('store/READY', 'file:...')
=========================== short test summary info ===========================
FAILED tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2
1 failed in 16.61s
```
**Reverted:** Executed `git checkout -- tests/storage/test_sp3_skill_restore.py` prior to subsequent runs (un-elided Case A post-revert pytest run recorded separately in `mutants_r16.log:913-924`).

---

### 3.4 Mutant 2b2 (`R14-02` — Case A rename `:2232` & `:2239`; `:2235` passes, `:2239` fails)

**Exact `git diff`:**
```diff
diff --git a/tests/storage/test_sp3_skill_restore.py b/tests/storage/test_sp3_skill_restore.py
index b6c4a56..d539456 100644
--- a/tests/storage/test_sp3_skill_restore.py
+++ b/tests/storage/test_sp3_skill_restore.py
@@ -2229,14 +2229,14 @@ def test_codex_remediation_c1_c3_i6_i9_m2(trusted_tmp: Path) -> None:
     after_snap_a = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     assert after_snap_a == live_snap_a
     # Codex R13-03: Capture full root tree including all quarantined store.restoring.abandoned-* directories.
-    post_stage_a_full = _snapshot_root_tree(staged_root)
+    post_stage_a_full = _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",))
     _ab_extra_dir = staged_root / "store.restoring.abandoned-extra"
     _ab_extra_dir.mkdir()
     assert _snapshot_root_tree(staged_root) != post_stage_a_full
     _ab_extra_dir.rmdir()
     _ab_renamed = staged_root / "store.restoring.abandoned-renamed"
     abandoned_dirs[0].rename(_ab_renamed)
-    assert _snapshot_root_tree(staged_root) != post_stage_a_full
+    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) != post_stage_a_full
     _ab_renamed.rename(abandoned_dirs[0])
     assert _snapshot_root_tree(staged_root) == post_stage_a_full
```

**Exact command:** `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut2b2" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` *(re-verified un-elided with `-vv` in `mutants_r16.log:527-568`)*

**Elided pytest excerpt (`task-3098`, `sb2_r15_mut2b2`; see `mutants_r16.log:527-568` for complete `-vv` diff):**
```text
F                                                                        [100%]
================================== FAILURES ===================================
____________________ test_codex_remediation_c1_c3_i6_i9_m2 ____________________
tests\storage\test_sp3_skill_restore.py:2239: in test_codex_remediation_c1_c3_i6_i9_m2
    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) != post_stage_a_full
E   AssertionError: assert ... != ...
=========================== short test summary info ===========================
FAILED tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2
1 failed in 16.76s
```
**Reverted:** Executed `git checkout -- tests/storage/test_sp3_skill_restore.py` prior to subsequent runs (un-elided Case A post-revert pytest run recorded separately in `mutants_r16.log:913-924`).

---

### 3.5 Mutant 2c (`R14-02` — Case A post-reopen `:2265`)

**Exact `git diff`:**
```diff
diff --git a/tests/storage/test_sp3_skill_restore.py b/tests/storage/test_sp3_skill_restore.py
index b6c4a56..a43c8a4 100644
--- a/tests/storage/test_sp3_skill_restore.py
+++ b/tests/storage/test_sp3_skill_restore.py
@@ -2262,7 +2262,7 @@ def test_codex_remediation_c1_c3_i6_i9_m2(trusted_tmp: Path) -> None:
     assert st_rep.returncode == 0 and "OK:stage-a-rep" in st_rep.stdout, st_rep.stderr + st_rep.stdout
     assert _snapshot_root_tree(abandoned_dirs[0], exclude_root_lock=False) == staged_stage_a
     assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) == live_snap_a
-    assert _snapshot_root_tree(staged_root) == post_stage_a_full
+    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) == post_stage_a_full
     assert [p.name for p in staged_root.iterdir() if p.name.startswith("store.restoring.abandoned-")] == [
         abandoned_dirs[0].name
     ]
```

**Exact command:** `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_mut2c" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` *(re-verified un-elided with `-vv` in `mutants_r16.log:570-911`)*

**Elided pytest excerpt (`task-3106`, `sb2_r15_mut2c`; see `mutants_r16.log:570-911` for complete `-vv` diff):**
```text
F                                                                        [100%]
================================== FAILURES ===================================
____________________ test_codex_remediation_c1_c3_i6_i9_m2 ____________________
tests\storage\test_sp3_skill_restore.py:2265: in test_codex_remediation_c1_c3_i6_i9_m2
    assert _snapshot_root_tree(staged_root, exclude_top_prefixes=("store.restoring.abandoned-",)) == post_stage_a_full
E   AssertionError: assert [('.', 'dir')..., 'dir'), ...] == [('.', 'dir')..., 'dir'), ...]
E     At index 29 diff: ('store/READY', 'file:...') != ('store.restoring.abandoned-...', 'dir')
=========================== short test summary info ===========================
FAILED tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2
1 failed in 18.60s
```
**Reverted:** Executed `git checkout -- tests/storage/test_sp3_skill_restore.py` prior to subsequent runs (un-elided Case A post-revert pytest run recorded separately in `mutants_r16.log:913-924`).

---

## 4. Final GREEN & Static Checks (after final edit & all restorations)

- Targeted 10-file pytest run (`task-3122`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r15_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`96 passed in 217.08s (0:03:37)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --check -- src/ tests/ docs/` -> exit `0`.
- `git diff --name-only -- src/` empty (clean working tree) and `git diff --name-only 77b8eac9..HEAD -- src/` empty (zero `src/` modifications).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`**.
