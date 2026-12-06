# SP3-6 Codex Round 17 Remediation — 3-Part Fix Notes & Full-Provenance Mutation Receipt

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `bb5e0c58ee0bafd5c19c7ad026b5bbd03df82b23`, with zero `src/` edits).

---

## 1. R17-01 · P2 — Restore Populated-to-Populated `harness_notes` Transition Across Auto-Activated & Approval-Required Paths (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Expanding test coverage to isolate one starting state must preserve existing coverage for subsequent state transitions across all entry-point and approval modes.
2. **Sibling sweep.**
   - Checked `src/superbrain/application/skills.py` (`_prepare_skill_patch`, lines 245-263): untouched (`git diff --name-only bb5e0c58..HEAD -- src/` empty).
   - Updated `tests/integration/test_sp3_skill_submission.py`:
     - In `_assert_full_and_partial_chain(base_ref_emp, base_ref_nonemp, prefix, tag, w_text)` (lines 2653-2767):
       - Retained BOTH independent `sections is None` legacy roots (`emp` -> `""`, `nonemp` -> `f"Notes {tag}"`) with exact 5-key dictionary equality.
       - On the `emp` chain (`procedure="P"`, auto-activated `skill_status == "stored"`), after verifying `part_rev` (`verification`-only partial patch with `harness_notes == ""` on `sections != None`), restored the populated-to-populated transition:
         1. Activates `part_sub` via `act_emp_part = _activate_sub(part_sub, base_ref=act_full)` and asserts all 5 keys with `harness_notes == ""` (`type(...) is str`);
         2. Submits full replacement `skill_patch` on `act_emp_part` updating `harness_notes=""` -> `f"PopNotes {tag}"`, asserting all 5 keys (`type(...) is str`);
         3. Activates `pop_sub` (`act_pop = _activate_sub(pop_sub, base_ref=act_emp_part)`) and runs a `verification`-only partial `skill_patch` (`PopPart-{tag}`), asserting all 5 keys (`harness_notes == f"PopNotes {tag}"`, `type(...) is str`).
     - Added explicit **approval-required** (`skill_status == "pending_approval"`, `procedure="Run bash -c 'true'"`, `indirect_command=True`) populated transition right after `r12_sd_patch` (lines 2911-2976): submits `skill_draft` with `harness_notes=""`, verifies `PENDING_APPROVAL`, activates via real `SkillService.activate_skill` (`_activate_sub`), updates `""` -> `"PopNotes approval"` via `skill_patch` (`PENDING_APPROVAL`), activates via `SkillService.activate_skill`, and runs `verification`-only partial `skill_patch` (`"V3"`), verifying exact 5-key equality at every step while retaining the `harness_notes=None` omitted control (`r12_draft_sub` -> `r12_sd_patch`).
   - Verified `git grep -n "\.sections\[" tests/` -> exit `1` (`0` subset bracket assertions in `tests/`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All persisted 5-key JSON structures read back from `SkillStore.read_revision_by_ref` after commit. |
| 2. Restore, rollback and migration rewind state | fixed here | Preserves independent legacy (`sections is None`) `""` / non-empty full+partial chains AND populated (`sections != None`) `""` -> non-empty full+partial follow-up chains. |
| 3. Old binaries, old data, version fences | holds | Zero `src/` changes (`_kernel_skills.py`, `storage/skills.py`, `application/skills.py` unmodified). |
| 4. Every path to the same invariant | fixed here | Exercises both auto-activated (`stored`) and approval-required (`pending_approval` -> `SkillService.activate_skill`) paths plus omitted `None` controls across 5-key assertions. |
| 5. Concurrency, shutdown and cutoffs | holds | Independent `(emp, nonemp)` families prevent cross-head conflicts across all 14 R12 + 3 R14 cases. |
| 6. Authority, identity and scope | holds | Pending approval revisions validate signed `ApprovalMessage` digests (including `skill_base_ref`) before activating. |
| 7. Fail closed at limits and on the unknown | fixed here | Asserts `type(...get("harness_notes")) is str` alongside exact 5-key equality across both empty and populated transitions. |
| 8. What actually left, and to whom | holds | Prevents silent loss or mis-handling of populated `harness_notes` updates. |
| 9. The world outside the daemon | not applicable | Store-backed section persistence and approval-gated `submit_episode` patch flow. |
| 10. Evidence and oracles | fixed here | Isolated `Mutant R17-01` (blanking non-empty `harness_notes` only when `parent.sections.get("harness_notes") == ""`) failed specifically at `_assert_full_and_partial_chain:2739` (`mutants_r18.log:1-98`); logged revert and clean status recorded in `mutants_r18.log:100-109`; post-revert pytest GREEN recorded in `mutants_r18.log:111-122`. |
| 11. The document agrees with itself | holds | Matches every claimed state transition in `R16-01` and `R17-01`. |

---

## 2. R17-02 · P3 — Separate Revert Receipts Cleanly from Post-Revert Pytest Citations Across R14/R15/R16/R17 Fix Notes

1. **Invariant.** Every receipt citation in review notes must distinguish git working-tree restoration commands from subsequent pytest runs and never attribute an unlogged command to a pytest log range.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r16-fix-note.md` (line 96): explicitly states `git checkout -- src/superbrain/application/skills.py` ran before post-revert pytest and that `mutants_r17.log:90-101` records the pytest command and `1 passed in 15.36s` output only.
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r15-fix-note.md` (lines 68, 95, 108): explicitly separates `git checkout -- ...` execution from `mutants_r16.log:34-45`, `:132-143`, and `:913-924` (each cited solely for its pytest command and output).
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md` (lines 99, 140, 178, 222, 260): explicitly notes `git checkout -- ...` occurred prior to subsequent runs, separating it from `mutants_r16.log:34-45` and `:913-924`.
   - Archived full provenance (`BASE_SHA`, file blob hashes, mutation FAIL run, logged `git checkout` + `git status --short` + restored blob hash, and post-revert pytest GREEN run) in distinct line ranges inside `mutants_r18.log` (detailed in Section 3 below).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation and command-receipt provenance audit. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation and command-receipt provenance audit. |
| 3. Old binaries, old data, version fences | not applicable | Documentation and command-receipt provenance audit. |
| 4. Every path to the same invariant | fixed here | Audited and updated all post-revert citations across R14, R15, R16, and R17 fix notes uniformly. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Static markdown documentation. |
| 6. Authority, identity and scope | holds | `git diff --name-only bb5e0c58..HEAD -- src/` verified empty (`0` `src/` edits). |
| 7. Fail closed at limits and on the unknown | fixed here | Every archive citation specifies exact line bounds matching only the commands/outputs recorded in that range. |
| 8. What actually left, and to whom | holds | Preserves complete reproducible provenance (`BASE_SHA`, test/config/source blob hashes). |
| 9. The world outside the daemon | not applicable | Local repository documentation. |
| 10. Evidence and oracles | fixed here | `mutants_r18.log` records separate sections for mutation FAIL (`:1-98`), `git checkout` + `git status` (`:100-109`), and post-revert GREEN (`:111-122`). |
| 11. The document agrees with itself | fixed here | Eliminated bundled revert + pytest citations across all fix notes. |

---

## 3. Isolated `Mutant R17-01` Full-Provenance Receipt (`mutants_r18.log`)

Raw archive: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r18.log` (`7,045` bytes, `122` lines).

### 3.1 Provenance & Mutation FAIL Run (`mutants_r18.log:1-98`)

- `BASE_SHA`: `bb5e0c58ee0bafd5c19c7ad026b5bbd03df82b23`
- `TEST_FILE_BLOB`: `c5975a8ab9e2bafc3ec30ccc5b3694110f4c5568` (`tests/integration/test_sp3_skill_submission.py`)
- `CONFIG_FILE_BLOB`: `3cb5a3efd8e5b837d2096fa38ef37893744782c0` (`pyproject.toml`)
- `MUTATED_SRC_BLOB`: `2e38db88a70c94beda02b559997730c32194015b` (`src/superbrain/application/skills.py`)
- **Exact runnable command:**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r18_mut1" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
- **Exact `git diff` (`mutants_r18.log:7-29`):**
```diff
diff --git a/src/superbrain/application/skills.py b/src/superbrain/application/skills.py
index 9c1a1cc..2e38db8 100644
--- a/src/superbrain/application/skills.py
+++ b/src/superbrain/application/skills.py
@@ -259,7 +259,17 @@ class SkillService(SkillDeliveryServiceMixin, SkillUsageServiceMixin):
         pitfalls = patch.pitfalls if patch.pitfalls is not None else str(raw_sections.get("pitfalls") or "")
         ver_raw = raw_sections.get("verification")
         verification = patch.verification if patch.verification is not None else str(ver_raw or "")
-        harness_notes = patch.harness_notes if patch.harness_notes is not None else raw_sections.get("harness_notes")
+        harness_notes = (
+            (
+                ""
+                if parent.sections is not None
+                and parent.sections.get("harness_notes") == ""
+                and patch.harness_notes
+                else patch.harness_notes
+            )
+            if patch.harness_notes is not None
+            else raw_sections.get("harness_notes")
+        )
         tags = patch.tags if patch.tags is not None else parent.tags
         capabilities = patch.capabilities if patch.capabilities is not None else parent.capabilities
         resources = patch.resources if patch.resources is not None else inherit_parent_resources(
```
- **FAIL Result (`mutants_r18.log:30-98`):** Exit `1` (`4.06s`) at `tests\integration\test_sp3_skill_submission.py:2869` -> `_assert_full_and_partial_chain:2739` (short excerpt from `mutants_r18.log:79-80`; `Full diff` block at lines `82-97`):
```text
  Differing items:
  {'harness_notes': ''} != {'harness_notes': 'PopNotes same-tl-match'}
```

### 3.2 Logged Revert & Status Verification (`mutants_r18.log:100-109`)

- `COMMAND: git checkout -- src/superbrain/application/skills.py` -> `REVERT_EXIT_CODE: 0`
- `COMMAND: git status --short` -> `STATUS_EXIT_CODE: 0` (lists only modified `codex-r14/r15/r16` fix notes and `test_sp3_skill_submission.py`; zero `src/` changes)
- `RESTORED_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b` (`src/superbrain/application/skills.py`)

### 3.3 Post-Revert Pytest GREEN Run (`mutants_r18.log:111-122`)

- **Exact runnable command:**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r18_mut1_ok" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
- **Result (`mutants_r18.log:113-122`):** `EXIT_CODE: 0`, `1 passed in 18.37s`.

---

## 4. Final GREEN & Static Checks (strictly after final code/test edit & restoration)

- `git grep -n "\.sections\[" tests/` -> exit `1` (`0` subset bracket `.sections[...]` matches in `tests/`).
- Targeted 10-file pytest run (`task-3413`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r18_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`96 passed in 228.44s (0:03:48)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --name-only -- src/` empty (clean working tree) and `git diff --name-only bb5e0c58..HEAD -- src/` empty (zero `src/` modifications).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`**.
