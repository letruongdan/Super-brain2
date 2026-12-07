# SP3-6 Codex Round 21 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` on branch `execute_sprint_3_plan`, documenting Commit 1 (`86d90192969d66a2c2fb6260c8729055e8e9cc2d`, built on `aaaae356cabd5ed7ce6b8ef9d03b413057f1129f`, zero `src/` edits since `77b8eac9`) and the subsequent archived pre-mutant verification (`pre_mutant_r22.log`) and isolated detached-worktree behavioral mutation receipts (`mutants_r22.log`).

---

## 1. R21-01 · P3 — Verify Pre/Post Revision Title and All Five Section Keys Across `OperatorService` and Sibling Positive Activation Branches (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Every approval-gated and recovery activation branch under test must verify the submitted response status and read back the persisted revision before and after activation to assert `status`, `title`, all five section keys, and `harness_notes` runtime type.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py`:
     - `OperatorService` approval branch (`hi_app` / `ref_app`, `lines 1895-1896`, `1970-2033`):
       - Immediately after submission (`lines 1895-1896`), asserts `hi_app["skill_status"] == "pending_approval"` and `hi_rej["skill_status"] == "pending_approval"`.
       - Pre-approval (`lines 1970-1981`, `app_row = skills.read_revision_by_ref(ref_app)`): asserts `app_row is not None`, `app_row.status is SkillStatus.PENDING_APPROVAL`, `app_row.title == "High Risk Approve Skill"`, `dict(app_row.sections) == app_expected`, and `app_row.sections.get("harness_notes") is None`.
       - After CAS blob unlink failure (`lines 2003-2007`): replaces bare `get_status_by_ref(ref_app)` with `app_fail_row = skills.read_revision_by_ref(ref_app)` asserting `SkillStatus.PENDING_APPROVAL`, `title == "High Risk Approve Skill"`, `dict(app_fail_row.sections) == app_expected`, and `harness_notes is None`.
       - Post-approval (`lines 2028-2032`, after `/v2/operator/proposal/approve`): reads back `app_act_row = skills.read_revision_by_ref(ref_app)` asserting `app_act_row is not None`, `app_act_row.status is SkillStatus.ACTIVE`, `app_act_row.title == "High Risk Approve Skill"`, `dict(app_act_row.sections) == app_expected`, and `app_act_row.sections.get("harness_notes") is None`.
     - Sibling `ref_pend` crash-reconcile flow (`lines 841-855`, `1046-1050` in `test_skill_submit_and_activate_crash_recovery`): asserts `hr["skill_status"] == "pending_approval"` and `pend_pre` (`PENDING_APPROVAL`, `title == "Crash Activate Target"`, 5 `pend_expected` keys, `harness_notes is None`) before crash, and `pend_act` (`ACTIVE`, `title == "Crash Activate Target"`, 5 `pend_expected` keys, `harness_notes is None`) after `reconcile_skill_activations_for_runtime`.
     - Sibling `ref_p2` crash-grant-end flow (`lines 1077-1090`, `1119-1123`): asserts `hr2["skill_status"] == "pending_approval"` and `p2_pre` (`PENDING_APPROVAL`, `title == "Crash Activate Grant End Target"`, 5 `p2_expected` keys, `harness_notes is None`) before crash, and `p2_act` (`ACTIVE`, `title == "Crash Activate Grant End Target"`, 5 `p2_expected` keys, `harness_notes is None`) on reopened runtime `rt_end`.
     - Sibling `ref_d` daemon-startup reconcile flow (`lines 1340-1353`, `1446-1450` in `test_sp3_skill_activation_validation_daemon_startup_and_episode_replay_authz`): asserts `hi2["skill_status"] == "pending_approval"` and `d_pre` (`PENDING_APPROVAL`, `title == "Daemon Boot Stranded Activate"`, 5 `d_expected` keys, `harness_notes is None`) before `daemon_entry.serve`, and `d_act` (`ACTIVE`, `title == "Daemon Boot Stranded Activate"`, 5 `d_expected` keys, `harness_notes is None`) on reopened `rt_chk` after `stop_evt`.
   - Verified `git grep -n "\.sections\[" tests/` exits `1` (`0` matches in `pre_mutant_r22.log:9`).
   - Checked `src/superbrain/application/_approvals_actions.py` (`_commit_proposal_action`, `lines 193-211`): zero production changes needed (`git diff --name-only 77b8eac9..86d90192 -- src/` empty).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Zero `src/` edits; `ref_pend`, `ref_p2`, and `ref_d` read back durable SQLite revisions across crash/daemon reopen boundaries. |
| 2. Restore, rollback and migration rewind state | holds | Existing CAS-failure rollback check on `ref_app` now asserts intact `title` and all 5 `sections` alongside `PENDING_APPROVAL`. |
| 3. Old binaries, old data, version fences | holds | `SkillRef`, proposal records, and SQLite revision schemas remain unchanged. |
| 4. Every path to the same invariant | fixed here | Covers `OperatorService` approval (`ref_app`), CAS-failure negative control (`app_fail_row`), crash-reconcile activation (`ref_pend`, `ref_p2`), and daemon-startup activation (`ref_d`). |
| 5. Concurrency, shutdown and cutoffs | holds | `ref_d` asserts post-activation `title` and 5 `sections` on freshly reopened `rt_chk` after `stop_evt`. |
| 6. Authority, identity and scope | fixed here | Prevents silent title or section changes during `/v2/operator/proposal/approve` skill activation (`Mutant R21-01a`, `Mutant R21-01b`). |
| 7. Fail closed at limits and on the unknown | fixed here | Both title corruption and dropped `sections_json` during `OperatorService` approval fail immediately at `lines 2030-2031`. |
| 8. What actually left, and to whom | holds | Proposal status (`"active"`) and persisted `SkillRevisionRow` (`status`, `title`, 5 `sections`) match lockstep. |
| 9. The world outside the daemon | not applicable | In-process `OperatorService`, `KernelBridge`, and `daemon_entry.serve` loopback test checks. |
| 10. Evidence and oracles | fixed here | Verified against `Mutant R21-01a` (`mutants_r22.log:10-77`) and `Mutant R21-01b` (`mutants_r22.log:79-142`) on committed `86d90192`. |
| 11. The document agrees with itself | holds | All line ranges and assertions match Commit 1 (`86d90192`). |

---

## 2. R21-02 · P3 — Separate Helper-Side vs Caller-Side Assertions, Commit-Range Diffs, and Archived Logs (`docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`, `r14..r17-fix-note.md`)

1. **Invariant.** Fix notes must report the exact execution site of each assertion and cite self-sufficient commit-range commands and archived log files rather than working-tree-only checks or ephemeral references.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`:
     - `lines 12, 15`: separated helper-side assertions inside `_activate_sub` (`lines 2714-2716`, `2745-2747` on Commit `dd49ab59`, executing for all 8 callers) from inline caller-side pre-activation assertions (`222b389e..dd49ab59`): parent `222b389e` already checked inline `title` on `r12_sd_patch` (`:3009`) and inline `type(...) is str` on `r12_appr_sub` (`:3042`) and `r12_appr_empty_part_sub` (`:3062`), whereas Commit `dd49ab59` added inline `title` on `r12_draft_sub` (`:2992`), `r12_appr_sub` (`:3040`), `r12_appr_empty_part_sub` (`:3060`), `r12_appr_pop_sub` (`:3092`), and `r12_appr_part_sub` (`:3115`), added inline `sections` (`:3093`) + `type(...) is str` on `r12_appr_pop_sub` (`:3094`) and `r12_appr_part_sub` (`:3117`), and added `r12_pop_draft_sub` / `r12_pop_draft_part_sub` in full, with `r12_draft_sub` and `r12_sd_patch` relying on `_activate_sub` (`:2716`, `:2747`) for explicit `type(...)` checks.
     - `lines 92, 100, 103`: removed the ephemeral runner identifier, clarified that the pre-commit working-tree `6 passed in 28.04s` check was superseded by archived clean-HEAD log `verifier_r21_44target.log` (`1140 passed, 7 skipped`, `0` warnings), and replaced bare `git diff --name-only -- src/` with BOTH `git diff --name-only -- src/` (clean working tree) AND `git diff --name-only 77b8eac9..dd49ab59 -- src/` (commit-range proof of zero `src/` edits since `77b8eac9`).
   - Updated footer lines across `docs/reviews/2026-12-05-sp3-6-codex-r14..r17-fix-note.md` (`r14:273`, `r15:121`, `r16:110`, `r17:132`) so each distinguishes clean working-tree `git diff --name-only -- src/` from commit-range `git diff --name-only <PRIOR_SHA>..HEAD -- src/`.
   - Checked `docs/reviews/2026-12-05-sp3-6-codex-r18-fix-note.md` and `codex-r19-fix-note.md`: both already cite explicit commit ranges (`8bd2be69`, `77b8eac9`, `6104d702`), and this Round 22 remediation archives all Commit 1 pre-mutant checks directly to `pre_mutant_r22.log` with zero ephemeral `task-*` IDs in `codex-r21-fix-note.md`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation precision alignment only. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation-only edits. |
| 3. Old binaries, old data, version fences | not applicable | Documentation-only edits. |
| 4. Every path to the same invariant | fixed here | Audited `r14`–`r20` footers/assertions alongside `r21`: helper vs caller, pre-existing vs added, and working-tree vs commit-range diffs are all explicit. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation-only edits. |
| 6. Authority, identity and scope | not applicable | Documentation-only edits. |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation-only edits. |
| 8. What actually left, and to whom | holds | Commit-range commands prove the exact committed repository delta from `77b8eac9`. |
| 9. The world outside the daemon | not applicable | Local markdown documentation in `docs/reviews/`. |
| 10. Evidence and oracles | fixed here | Every Commit 1 verification check on `86d90192` is archived in `pre_mutant_r22.log` (`54` lines). |
| 11. The document agrees with itself | fixed here | All line numbers, diff hunks, blob hashes, and log spans match archived logs verbatim across `r14`–`r21`. |

---

## 3. Verification Summary & Detached-Worktree Mutation Receipts

### 3.1 Clean Commit 1 Gate Archived in `pre_mutant_r22.log` (`86d90192969d66a2c2fb6260c8729055e8e9cc2d`)

Archive path: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\pre_mutant_r22.log` (`54` lines).

- **Git & static gates (`pre_mutant_r22.log:1-37`):**
  - `COMMIT1_SHA: 86d90192969d66a2c2fb6260c8729055e8e9cc2d` (`GIT_STATUS: <clean>`).
  - `GIT_DIFF_NAME_ONLY_77B8EAC9_SRC: <empty>` (`0` `src/` edits since `77b8eac9`).
  - `GIT_DIFF_CHECK_EXIT: 0`, `OVER600_EXIT: 0` (`OVER600: []`).
  - `GREP_SECTIONS_BRACKET_EXIT: 1`, `NEUTRAL_WORDING_GREP_EXIT: 1`.
  - `RUFF_EXIT: 0` (`"All checks passed!"`), `MYPY_EXIT: 0` (`"Success: no issues found in 300 source files"`), `LINT_IMPORTS_EXIT: 0` (`"Contracts: 2 kept, 0 broken."`).
- **Affected suite (`pre_mutant_r22.log:39-54`):**
  - `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r22_pre_commit1" "tests/integration/test_sp3_skill_submission.py"` -> `PYTEST_EXIT_CODE: 0` (`6 passed in 22.92s`).

### 3.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r22.log`)

Archive path: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r22.log` (`143` lines).

- **Provenance (`mutants_r22.log:1-8`):**
  - `BASE_SHA: 86d90192969d66a2c2fb6260c8729055e8e9cc2d`
  - `ISO_WORKTREE_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r22_iso_mut`
  - `ISO_STATUS_BEFORE: <clean>`
  - `TEST_FILE_BLOB: 3b20e679111eedc5072cd8ff6f29dd14188e96bd (tests/integration/test_sp3_skill_submission.py)`
  - `CONFIG_FILE_BLOB: 3cb5a3efd8e5b837d2096fa38ef37893744782c0 (pyproject.toml)`
  - `ORIG_APPROVALS_ACTIONS_BLOB: 6fbf066982d974321c2ddb3a49e9b808377777c9 (src/superbrain/application/_approvals_actions.py)`
  - `IMPORTED_APPROVALS_ACTIONS_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r22_iso_mut\src\superbrain\application\_approvals_actions.py`

- **Mutant R21-01a — Corrupt `title` on `OperatorService` Skill Approval (`/v2/operator/proposal/approve`):**
  - **Target:** `src/superbrain/application/_approvals_actions.py` inside `_commit_proposal_action` (diff hunk `@@ -201,6 +201,17 @@`, inserting mutated lines `204-214` immediately after original line `203` prior to `return {"proposal": skill_proposal_json(updated)}` at original `204` / mutated `215`, `index 6fbf066..6496969`, `MUTATED_SRC_BLOB: 6496969655ba1e9599b83a776d23fe36623f7c77`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/application/_approvals_actions.py`).
  - **Command & RED FAIL (`mutants_r22.log:10-58`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r22_mut_01a" "tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10"`
    - `EXIT_CODE: 1` (`1 failed in 2.25s`): fails directly at `tests\integration\test_sp3_skill_submission.py:2030` (`assert app_act_row.title == "High Risk Approve Skill"`, `AssertionError: assert 'Operator Altered Title' == 'High Risk Approve Skill'`).
  - **Revert & Clean Verification (`mutants_r22.log:60-64`):**
    - `COMMAND: git checkout -- src/superbrain/application/_approvals_actions.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 6fbf066982d974321c2ddb3a49e9b808377777c9`.
  - **Post-Revert GREEN (`mutants_r22.log:66-77`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r22_mut_01a_ok"` -> `EXIT_CODE: 0` (`1 passed in 3.27s`).

- **Mutant R21-01b — Clear `sections_json = NULL` on `OperatorService` Skill Approval (`/v2/operator/proposal/approve`):**
  - **Target:** `src/superbrain/application/_approvals_actions.py` inside `_commit_proposal_action` (diff hunk `@@ -201,6 +201,17 @@`, inserting mutated lines `204-214` immediately after original line `203` prior to original `204` / mutated `215`, `index 6fbf066..08f8fc4`, `MUTATED_SRC_BLOB: 08f8fc4ffaa47c64ad3fa248ca32fcc8c576afb5`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/application/_approvals_actions.py`).
  - **Command & RED FAIL (`mutants_r22.log:79-123`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r22_mut_01b" "tests/integration/test_sp3_skill_submission.py::test_codex_remediation_c2_i1_i2_i3_i4_i7_i10"`
    - `EXIT_CODE: 1` (`1 failed in 1.23s`): fails directly at `tests\integration\test_sp3_skill_submission.py:2031` (`assert app_act_row.sections is not None and dict(app_act_row.sections) == app_expected`, `assert (None is not None)`).
  - **Revert & Clean Verification (`mutants_r22.log:125-129`):**
    - `COMMAND: git checkout -- src/superbrain/application/_approvals_actions.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 6fbf066982d974321c2ddb3a49e9b808377777c9`.
  - **Post-Revert GREEN (`mutants_r22.log:131-142`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r22_mut_01b_ok"` -> `EXIT_CODE: 0` (`1 passed in 1.57s`).
