# SP3-6 Codex Round 18 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` on branch `execute_sprint_3_plan`, documenting Commit 1 (`3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca`, built on `8bd2be69`, zero `src/` edits) and the subsequent isolated detached-worktree behavioral mutation receipts (`mutants_r19.log`).

---

## 1. R18-01 · P2 — Require Explicit Pre- and Post-Activation Status Assertions Across Auto-Activated and Approval-Gated Paths (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Test helpers and integration assertions that exercise an approval gate or an auto-activation path must assert the exact expected pre- and post-transition status rather than silently skipping the step when the observed state already matches the target state.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py` inside `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`:
     - Tightened `_activate_sub` (`lines 2619-2652`): removed the early return when `_cur_rev.status is SkillStatus.ACTIVE` and instead asserted `sub_payload.get("skill_status") == "pending_approval"` and `_cur_rev.status is SkillStatus.PENDING_APPROVAL` before calling `svc.activate_skill(...)`, followed by `_act_rev.status is SkillStatus.ACTIVE` afterward.
     - Updated `_assert_full_and_partial_chain` (`lines 2654-2766`) across both independent legacy `sections is None` roots (`emp` and `nonemp`) and the populated transition (`pop_sub`, `pop_part_sub`), asserting `skill_status == "stored"` and `SkillStatus.ACTIVE` alongside all 5 expected `sections` keys directly after each `_call_submit` without calling `_activate_sub`.
     - Updated the approval-required populated `harness_notes` transition branch (`r12_appr_sub`, `r12_appr_pop_sub`, `r12_appr_part_sub`, `lines 2911-2992`) to assert `"pending_approval"` / `SkillStatus.PENDING_APPROVAL` before `_activate_sub` and `SkillStatus.ACTIVE` plus all 5 `sections` keys after each activation.
     - Verified the remaining `_activate_sub` call site (`r12_draft_sub` at `line 2895`, which carries `procedure="Run bash -c 'true'"`) still exercises the `pending_approval` -> `activate_skill` -> `ACTIVE` path, and verified zero `.sections[` subscripting remains across `tests/` (`git grep -n "\.sections\[" tests/` exit `1`).
   - Checked `src/superbrain/application/skills.py` (`_build_revision_effect`, `line 370`): zero production changes needed (`0` `src/` edits from `8bd2be69`); low-risk non-indirect revisions persist `"stored"` / `SkillStatus.ACTIVE` directly while `indirect_command` revisions route through `"pending_approval"` / `SkillStatus.PENDING_APPROVAL`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | No production storage or state-machine changes; pre- and post-activation assertions match the persisted status at each step. |
| 2. Restore, rollback and migration rewind state | holds | Legacy `sections is None` roots (`emp`, `nonemp`) retain strict recovery coverage while requiring exact auto-activated `"stored"` / `ACTIVE` status. |
| 3. Old binaries, old data, version fences | holds | Covers legacy `sections is None` migration baselines without changing schema or `SkillRef` contracts. |
| 4. Every path to the same invariant | fixed here | Both low-risk auto-activated chains (`_assert_full_and_partial_chain`) and high-risk approval-gated submissions (`_activate_sub`, `r12_appr_*`, `r12_draft_sub`) enforce their exact expected initial status. |
| 5. Concurrency, shutdown and cutoffs | holds | Sequential test assertions preserve existing concurrency and approval-nonce checks. |
| 6. Authority, identity and scope | fixed here | Removing the early-return prevents a low-risk path from acting as an approval-gated test or skipping `svc.activate_skill(...)` signature enforcement. |
| 7. Fail closed at limits and on the unknown | fixed here | Any unexpected status transition (`stored` where `pending_approval` is expected, or vice versa) now fails immediately inside `_activate_sub` or the caller assertions. |
| 8. What actually left, and to whom | holds | Returned `skill_status` and persisted `SkillStatus` are asserted in lockstep for every submission and activation step. |
| 9. The world outside the daemon | not applicable | In-process test harness assertions over `BridgeService` / `SkillStore` fixtures. |
| 10. Evidence and oracles | fixed here | Strengthened oracles caught both synthetic risk-routing mutations (`Mutant R18-01a` and `Mutant R18-01b`) on Commit 1 (`3e45bad1`). |
| 11. The document agrees with itself | holds | Test comments and assertions match the low-risk auto-activation vs `indirect_command` approval-gating behavior. |

---

## 2. R18-02 · P3 — Separate Restore Statements from Pytest-Only Archive Line Ranges (`docs/reviews/2026-12-05-sp3-6-codex-r14..r16-fix-note.md`)

1. **Invariant.** Citation ranges in review documentation must map strictly to the exact span of the referenced log artifact and separate repository restore receipts from test-execution log ranges.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md` (`lines 245, 247`), `docs/reviews/2026-12-05-sp3-6-codex-r15-fix-note.md` (`lines 29, 46, 66, 98`), and `docs/reviews/2026-12-05-sp3-6-codex-r16-fix-note.md` (`lines 34, 96`) so pytest-only log ranges are cited solely for pytest `GREEN` execution while failure/diff citations exclude separate post-revert runs and `git checkout` / clean-status restoration steps are stated separately rather than folded into pytest-only line citations.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation citation alignment only. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation-only edit; no state transition changes. |
| 3. Old binaries, old data, version fences | not applicable | Documentation-only edit. |
| 4. Every path to the same invariant | fixed here | Updated every affected prior fix note (`r14`, `r15`, `r16`) so only pytest execution spans cite pytest-only log lines. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation-only edit. |
| 6. Authority, identity and scope | not applicable | Documentation-only edit. |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation-only edit. |
| 8. What actually left, and to whom | holds | Reviewers reading cited line ranges see only the exact pytest output attributed to those lines. |
| 9. The world outside the daemon | not applicable | Local markdown documentation in `docs/reviews/`. |
| 10. Evidence and oracles | fixed here | Separates restore/revert commands from pytest execution citations across `r14`–`r16` and enforces explicit FAIL / revert+status / GREEN line ranges in this R18 note. |
| 11. The document agrees with itself | fixed here | Textual claims in `r14`–`r16` align with the line boundaries in the archived logs. |

---

## 3. R18-03 · P2 — Isolated Clean-Worktree Behavioral Mutations Against Committed `3e45bad1` (`mutants_r19.log`)

1. **Invariant.** Behavioral mutation verification must execute against a clean, committed baseline in an isolated worktree whose imported source and test blobs remain byte-identical across pre-mutant verification, un-elided failure, verified clean revert, and post-revert pass.
2. **Sibling sweep.**
   - Split Round 19 into Commit 1 (`3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca`, containing all `R18-01` and `R18-02` changes) and Commit 2 (this review note only, leaving every `.py` file and `pyproject.toml` untouched after `3e45bad1`).
   - Created a temporary detached clean worktree `C:\Users\letru\AppData\Local\Temp\sb2_r19_iso_mut` at `3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca` (`ISO_STATUS_BEFORE: <clean>`), verified `IMPORTED_MODULE_PATH` resolved inside `sb2_r19_iso_mut\src\superbrain\application\skills.py`, recorded exact object blob IDs before/during/after both mutations, ran un-elided `pytest -vv --tb=short` with unique `--basetemp` directories, verified clean `git checkout` revert between runs, confirmed post-revert `GREEN`, and removed the temporary worktree cleanly (`git worktree list` clean).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Detached worktree removed cleanly after recording `mutants_r19.log`; main worktree contains zero mutant edits. |
| 2. Restore, rollback and migration rewind state | fixed here | Both `Mutant R18-01a` and `Mutant R18-01b` explicitly record `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, and `RESTORED_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b` prior to post-revert `GREEN`. |
| 3. Old binaries, old data, version fences | holds | Tested on committed `3e45bad1` blobs (`TEST_FILE_BLOB`, `CONFIG_FILE_BLOB`, `ORIG_SRC_BLOB`). |
| 4. Every path to the same invariant | fixed here | Mutated both directions of `R18-01`: (`a`) routing a low-risk `skill_patch` to `PENDING_APPROVAL`, and (`b`) routing a high-risk `indirect_command` `skill_patch` to `stored` / `ACTIVE`. |
| 5. Concurrency, shutdown and cutoffs | holds | Independent `--basetemp` directories per run (`sb2_r19_mut_a`, `sb2_r19_mut_a_ok`, `sb2_r19_mut_b`, `sb2_r19_mut_b_ok`) with `tmp_path_retention_policy=none`. |
| 6. Authority, identity and scope | fixed here | Verified Python imported `skills.py` from `sb2_r19_iso_mut`, not the main worktree or an unrelated editable path. |
| 7. Fail closed at limits and on the unknown | fixed here | Both mutants failed deterministically with `EXIT_CODE: 1` on the strengthened `R18-01` assertions. |
| 8. What actually left, and to whom | holds | Commit 2 modifies only `docs/reviews/2026-12-05-sp3-6-codex-r18-fix-note.md` on top of `3e45bad1`. |
| 9. The world outside the daemon | holds | Isolated temporary detached git worktree lifecycle cleaned up completely upon completion. |
| 10. Evidence and oracles | fixed here | Full `-vv` outputs, git blob IDs, and separated FAIL / revert+status / post-revert GREEN ranges archived in `mutants_r19.log` (`134` lines, `10,529` bytes). |
| 11. The document agrees with itself | fixed here | Every SHA, blob hash, line number, exit code, and assertion failure below matches `mutants_r19.log` verbatim. |

---

## 4. Verification Summary & Detached-Worktree Mutation Receipts

### 4.1 Pre-Mutant Static Checks & Suite Run on Commit 1 (`3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca`)

- **Static checks (`task-3494`):**
  - `git grep -n "\.sections\[" tests/` -> `GREP_RC=1` (zero matches).
  - `uv run ruff check src/ tests/` -> exit `0` (`"All checks passed!"`).
  - `uv run mypy src/` -> exit `0` (`"Success: no issues found in 300 source files"`).
  - `uv run lint-imports` -> exit `0` (`"Analyzed 300 files, 2061 dependencies. Contracts: 2 kept, 0 broken."`).
  - `OVER600: []` across `src/**/*.py`.
  - `uv run graphify update .` -> executed prior to Commit 1.
- **Targeted 10-file pytest suite (`task-3495`):**
  - `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r19_pre" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py` -> `96 passed in 238.81s (0:03:58)`.

### 4.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r19.log`)

Archive path: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r19.log` (`134` lines, `10,529` bytes).

- **Provenance (`mutants_r19.log:1-9`):**
  - `ISO_WORKTREE_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r19_iso_mut`
  - `ISO_WORKTREE_SHA: 3e45bad1c1c0f3a51f3dfc944c3f6d854bdd02ca`
  - `ISO_STATUS_BEFORE: <clean>`
  - `TEST_FILE_BLOB: b1d0e92e2854c864135b88de60616f24d1d2664f (tests/integration/test_sp3_skill_submission.py)`
  - `CONFIG_FILE_BLOB: 3cb5a3efd8e5b837d2096fa38ef37893744782c0 (pyproject.toml)`
  - `ORIG_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b (src/superbrain/application/skills.py)`
  - `IMPORTED_MODULE_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r19_iso_mut\src\superbrain\application\skills.py`

- **Mutant R18-01a — Force Low-Risk Auto-Activated `skill_patch` to `PENDING_APPROVAL`:**
  - **Target:** `src/superbrain/application/skills.py:370` (diff hunk `@@ -367,7 +367,7 @@`, `index 9c1a1cc..e83afbf 100644`, `MUTATED_SRC_BLOB: e83afbfbd3b905f8abb56fe2471eade58381e038`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/application/skills.py`).
  - **Command & RED FAIL (`mutants_r19.log:10-54`):**
    - `"C:\Users\letru\.gemini\antigravity\worktrees\Super-brain2\execute_sprint_3_plan\.venv\Scripts\python.exe" -m pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r19_mut_a" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
    - `EXIT_CODE: 1` (`1 failed in 6.54s`): fails at `tests\integration\test_sp3_skill_submission.py:2868` inside `_assert_full_and_partial_chain` (`line 2681`, `AssertionError: assert 'pending_approval' == 'stored'`).
  - **Revert & Clean Verification (`mutants_r19.log:56-60`):**
    - `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b`.
  - **Post-Revert GREEN (`mutants_r19.log:62-73`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r19_mut_a_ok"`.
    - `EXIT_CODE: 0` (`1 passed in 17.79s`).

- **Mutant R18-01b — Route `indirect_command` `skill_patch` Directly to `stored` / `ACTIVE`:**
  - **Target:** `src/superbrain/application/skills.py:370` (diff hunk `@@ -367,7 +367,7 @@`, `index 9c1a1cc..7de029b 100644`, `MUTATED_SRC_BLOB: 7de029bf1a58415415b8f77cfc3ce51d6b07192a`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/application/skills.py`).
  - **Command & RED FAIL (`mutants_r19.log:75-115`):**
    - `"C:\Users\letru\.gemini\antigravity\worktrees\Super-brain2\execute_sprint_3_plan\.venv\Scripts\python.exe" -m pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r19_mut_b" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
    - `EXIT_CODE: 1` (`1 failed in 12.92s`): fails at `tests\integration\test_sp3_skill_submission.py:2951` (`assert r12_appr_pop_sub["skill_status"] == "pending_approval"`, `AssertionError: assert 'stored' == 'pending_approval'`).
  - **Revert & Clean Verification (`mutants_r19.log:117-121`):**
    - `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b`.
  - **Post-Revert GREEN (`mutants_r19.log:123-134`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r19_mut_b_ok"`.
    - `EXIT_CODE: 0` (`1 passed in 17.20s`).
