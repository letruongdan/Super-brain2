# SP3-6 Codex Round 20 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` on branch `execute_sprint_3_plan`, documenting Commit 1 (`dd49ab592fcd8cf6af1ebea196329943fb13be0d`, built on `222b389e6d6da280925c77bee51b4fa1feec49fb`, zero `src/` edits since `77b8eac9`) and the subsequent isolated detached-worktree behavioral mutation receipts (`mutants_r21.log`).

---

## 1. R20-01 · P2 — Add Original Approval Draft With Non-Empty `harness_notes` and Enforce Pre/Post Title + 5-Section Verification (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Both original approval-required skill drafts (`base_ref is None`, `revision == 1`) and inherited follow-up patches must assert status, title, all five persisted section keys, and `harness_notes` runtime type before and after activation across `None`, `""`, and non-empty strings.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py` inside `test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`:
     - Upgraded `_activate_sub` (`lines 2703-2748` on Commit `dd49ab59`) by adding keyword-only `expected_title: str` (`line 2707`), adding pre-activation `_cur_rev.title == expected_title` (`line 2714`), and tightening post-activation `_act_rev.title == _cur_rev.title` to `_act_rev.title == expected_title` (`line 2745`); pre/post status, `expected_sections`, and `type(...harness_notes)` checks (`lines 2711, 2713, 2715-2716, 2744, 2746-2747`) were retained from parent `222b389e`:
       - Pre-activation: asserts `sub_payload.get("skill_status") == "pending_approval"`, `_cur_rev is not None`, `_cur_rev.status is SkillStatus.PENDING_APPROVAL`, `_cur_rev.title == expected_title`, `_cur_rev.sections is not None and dict(_cur_rev.sections) == dict(expected_sections)`, and `type(_cur_rev.sections.get("harness_notes")) is type(expected_sections["harness_notes"])`.
       - Post-activation: reads back `_act_rev = skills.read_revision_by_ref(_sub_ref)` and asserts `_act_rev is not None`, `_act_rev.status is SkillStatus.ACTIVE`, `_act_rev.title == expected_title`, `_act_rev.sections is not None and dict(_act_rev.sections) == dict(expected_sections)`, and `type(_act_rev.sections.get("harness_notes")) is type(expected_sections["harness_notes"])`.
     - Updated all 6 existing `_activate_sub` calls (`r12_draft_sub` at `line 2994`, `r12_sd_patch` at `lines 3011-3013`, `r12_appr_sub` at `lines 3043-3045`, `r12_appr_empty_part_sub` at `lines 3063-3068`, `r12_appr_pop_sub` at `lines 3095-3100`, `r12_appr_part_sub` at `lines 3118-3123`) to supply `expected_title=...`. Helper-side assertions inside `_activate_sub` (`lines 2714-2716`, `2745-2747`) verify `title`, all 5 `sections`, and `type(...harness_notes)` for all 8 callers. On inline caller-side pre-activation read-backs (`222b389e..dd49ab59`): parent `222b389e` already checked inline `title` on `r12_sd_patch` (`line 3009`) and inline `type(...) is str` on `r12_appr_sub` (`line 3042`) and `r12_appr_empty_part_sub` (`line 3062`); Commit `dd49ab59` added inline `title` on `r12_draft_sub` (`line 2992`), `r12_appr_sub` (`line 3040`), `r12_appr_empty_part_sub` (`line 3060`), `r12_appr_pop_sub` (`line 3092`), and `r12_appr_part_sub` (`line 3115`), added inline `sections` (`line 3093`) + `type(...) is str` on `r12_appr_pop_sub` (`line 3094`) and `r12_appr_part_sub` (`line 3117`), and added `r12_pop_draft_sub` and `r12_pop_draft_part_sub` in full; `r12_draft_sub` and `r12_sd_patch` (`harness_notes: None`) check `title` and `dict(sections) == ...` inline and rely on `_activate_sub` (`lines 2716`, `2747`) for explicit `type(...)` checks.
     - Added `r12_pop_draft_sub` (`lines 3125-3156`): original approval-required `skill_draft` (`title="Approval Non-Empty Original Draft"`, `procedure="Run bash -c 'true'"`, `harness_notes="PopDraft notes"`), verifying `"pending_approval"`, `SkillStatus.PENDING_APPROVAL`, `ref.revision == 1`, `base_ref is None`, `title`, all 5 sections (`harness_notes="PopDraft notes"`), and `type(...) is str`, then activating via `_activate_sub(...)` (`ACTIVE`, `title`, 5 keys, `str`).
     - Added `r12_pop_draft_part_sub` (`lines 3157-3182`): direct inherited `verification`-only `skill_patch` on `r12_pop_draft_ref` (`verification="V_pd2"`), verifying `"pending_approval"`, `SkillStatus.PENDING_APPROVAL`, inherited `title`, all 5 sections (`harness_notes="PopDraft notes"`, `type is str`), and activating via `_activate_sub(..., base_ref=r12_pop_draft_ref, ...)` (`ACTIVE`, `title`, 5 keys, `str`).
   - Verified `git grep -n "\.sections\[" tests/` exits `1` (`0` matches).
   - Checked `src/superbrain/storage/_skill_ops.py` (`activate_pending_in_tx`, `lines 216-263`) and `src/superbrain/domain/skills/classifier.py` (`lines 95-143`): zero production changes needed (`0` `src/` edits since `77b8eac9`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Zero `src/` changes; `_activate_sub` reads persisted SQLite revision state after activation commit. |
| 2. Restore, rollback and migration rewind state | holds | Legacy `sections is None` recovery assertions remain intact alongside the new draft and patch checks. |
| 3. Old binaries, old data, version fences | holds | `SkillRef`, SQLite revision columns, and JSON section decoding are unchanged. |
| 4. Every path to the same invariant | fixed here | Original drafts AND inherited `verification`-only patches now both verify `{None, "", non-empty}` `harness_notes` across pre/post activation. |
| 5. Concurrency, shutdown and cutoffs | holds | Preserves nonce binding and `skill_base_ref` resource digests on patched revisions. |
| 6. Authority, identity and scope | fixed here | `_activate_sub` enforces `expected_title` and `expected_sections` in addition to `PENDING_APPROVAL -> ACTIVE`. |
| 7. Fail closed at limits and on the unknown | fixed here | Dropping/modifying `sections_json` during first-revision non-empty draft activation (`Mutant R20-01a`) fails immediately at `_activate_sub`. |
| 8. What actually left, and to whom | holds | Submitted payload fields, persisted pre-activation row, and persisted post-activation row all match lockstep. |
| 9. The world outside the daemon | not applicable | In-process test assertions against `BridgeService`, `SkillService`, and `SkillStore`. |
| 10. Evidence and oracles | fixed here | Verified against `Mutant R20-01a` (`mutants_r21.log:10-74`) on Commit 1 (`dd49ab59`). |
| 11. The document agrees with itself | holds | Coverage claims distinguish original drafts vs patches accurately (`r20` and updated `r19` fix notes). |

---

## 2. R20-02 · P3 — Verify Pre/Post Title and All Five Section Keys on Executable and Sibling Approval Branches (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Every approval-gated branch under test must read back the persisted skill revision both before and after activation and assert `status`, `title`, all five section keys, and `harness_notes` type.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py`:
     - `exec_txt_res` / `ref_exec` (`lines 588-601`, `643-648`): added pre-activation `exec_pre_rev = skills.read_revision_by_ref(ref_exec)` asserting `SkillStatus.PENDING_APPROVAL`, `title == "Exec Txt Skill"`, all 5 `exec_expected` keys, and `harness_notes is None`; added `assert exec_act_rev.title == "Exec Txt Skill"` post-activation.
     - `text_patch_on_exec` / `ref_patch_exec` (`lines 649-688`): added `patch_exec_pre.title == "Exec Txt Skill"` + `patch_exec_pre.sections.get("harness_notes") is None` pre-activation, and `patch_exec_act.title == "Exec Txt Skill"` + `patch_exec_act.sections.get("harness_notes") is None` post-activation.
     - Sibling `hr_res` / `ref_hr` (`lines 523-570`): replaced bare `get_status_by_ref` calls with `read_revision_by_ref(ref_hr)` before and after `svc.activate_skill`, asserting `PENDING_APPROVAL -> ACTIVE`, `title == "Auto Setup Helper"`, all 5 `hr_expected` keys, and `harness_notes is None`.
     - Sibling `p_dis` / `ref_pol_dis` -> `act_pol_ok` (`lines 2060-2111`): added pre-activation `p_dis["skill_status"] == "pending_approval"`, `rev_pol_dis.status is SkillStatus.PENDING_APPROVAL`, `rev_pol_dis.title == "Repo Policy Gated"`, all 5 `pol_expected` keys, and `harness_notes is None`; added post-activation `pol_act_rev = skills.read_revision_by_ref(ref_pol_dis)` asserting `ACTIVE`, `title == "Repo Policy Gated"`, all 5 `pol_expected` keys, and `harness_notes is None`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Pre/post `read_revision_by_ref` checks inspect the durable SQLite revision row on both sides of activation. |
| 2. Restore, rollback and migration rewind state | holds | No production or storage schema changes (`0` `src/` edits). |
| 3. Old binaries, old data, version fences | holds | Existing `ApprovalMessage` and `SkillRef` formats unchanged. |
| 4. Every path to the same invariant | fixed here | Executable draft (`ref_exec`), inherited executable patch (`text_patch_on_exec`), high-risk script draft (`ref_hr`), and repo-policy-gated draft (`ref_pol_dis`) all verify status, title, and 5 sections before and after activation. |
| 5. Concurrency, shutdown and cutoffs | holds | `p_dis` preserves nonce non-consumption when `manual_submission_enabled=False` and succeeds upon re-enable. |
| 6. Authority, identity and scope | fixed here | Prevents silent title or section mutation during signed activation across executable and policy-gated branches. |
| 7. Fail closed at limits and on the unknown | fixed here | Both `Mutant R20-02a` (`ref_exec` draft) and `Mutant R20-02b` (`text_patch_on_exec` patch) fail immediately on `title` mismatch. |
| 8. What actually left, and to whom | holds | Persisted `title`, `status`, and 5 `sections` keys match submitted/inherited values after activation. |
| 9. The world outside the daemon | not applicable | In-process `SkillStore` / `SkillService` integration assertions. |
| 10. Evidence and oracles | fixed here | Verified against `Mutant R20-02a` (`mutants_r21.log:76-140`) and `Mutant R20-02b` (`mutants_r21.log:142-206`). |
| 11. The document agrees with itself | holds | Cited line ranges and sibling behaviors match Commit 1 (`dd49ab59`). |

---

## 3. R20-03 · P3 — Align R19 Fix Note Coverage Claims With Exact Submission Payloads (`docs/reviews/2026-12-05-sp3-6-codex-r19-fix-note.md`)

1. **Invariant.** Review documentation must report only the exact submission payloads and coverage sets actually exercised in the referenced commit.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r19-fix-note.md` (`lines 19` and `30`): replaced the overbroad summary with the exact Round 19 coverage (`{None, ""}` on original drafts `r12_draft_sub`, `r12_appr_sub`, `ref_exec`; non-empty `skill_patch` `r12_appr_pop_sub`; `{None, "", non-empty}` on inherited `verification`-only patches `r12_sd_patch`, `r12_appr_empty_part_sub`, `r12_appr_part_sub`, `text_patch_on_exec`), and noted factually that `r12_pop_draft_sub` (non-empty original draft) was added in Round 21 (`docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`).
   - Audited all lines of `docs/reviews/2026-12-05-sp3-6-codex-r19-fix-note.md` (`1-116`) and `docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md` against the actual test payloads in `tests/integration/test_sp3_skill_submission.py`.
   - Verified neutral-wording compliance across `docs/reviews/2026-12-05-sp3-6-codex-r1[4-9]-fix-note.md` and this R20 note (`WORD_RC=1`, `0` hits).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation accuracy fix only. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation-only edit. |
| 3. Old binaries, old data, version fences | not applicable | Documentation-only edit. |
| 4. Every path to the same invariant | fixed here | Both sibling sweep (`line 19`) and Lens 4 (`line 30`) in `r19-fix-note.md` updated together, and `r20-fix-note.md` audited against exact payloads. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation-only edit. |
| 6. Authority, identity and scope | not applicable | Documentation-only edit. |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation-only edit. |
| 8. What actually left, and to whom | holds | Claims match the exact submissions executed in each round. |
| 9. The world outside the daemon | not applicable | Local markdown files under `docs/reviews/`. |
| 10. Evidence and oracles | fixed here | Round 19 vs Round 21 coverage boundaries explicitly cross-referenced. |
| 11. The document agrees with itself | fixed here | `r19-fix-note.md:19,30` match Round 19 (`76035bb`) test submissions while this note documents Round 21 (`dd49ab59`). |

---

## 4. Verification Summary & Detached-Worktree Mutation Receipts

### 4.1 Pre-Mutant Static Checks & Suite Run (Working-Tree Pre-Commit `dd49ab59`, Superseded by Archived Clean-HEAD Log `verifier_r21_44target.log`)

- **Static checks:**
  - `git grep -n "\.sections\[" tests/` -> `GREP_RC=1` (`0` matches).
  - Neutral-wording regex scan across `docs/reviews/2026-12-05-sp3-6-codex-r1[4-9]-fix-note.md` -> `WORD_RC=1` (`0` matches).
  - `uv run ruff check src/ tests/` -> exit `0` (`"All checks passed!"`).
  - `uv run mypy src/` -> exit `0` (`"Success: no issues found in 300 source files"`).
  - `uv run lint-imports` -> exit `0` (`"Analyzed 300 files, 2061 dependencies. Contracts: 2 kept, 0 broken."`).
  - `git diff --name-only -- src/` empty (clean working tree) and `git diff --name-only 77b8eac9..dd49ab59 -- src/` empty (`0` `src/` edits since `77b8eac9`).
  - `OVER600: []` across `src/**/*.py`.
- **Affected suite:**
  - Unarchived pre-commit working-tree `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r21_pre" tests/integration/test_sp3_skill_submission.py` -> exit `0` (`6 passed in 28.04s`; superseded by clean-HEAD `verifier_r21_44target.log` with `1140 passed, 7 skipped`, `0` warnings).

### 4.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r21.log`)

Archive path: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r21.log` (`207` lines).

- **Provenance (`mutants_r21.log:1-8`):**
  - `BASE_SHA: dd49ab592fcd8cf6af1ebea196329943fb13be0d`
  - `ISO_WORKTREE_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r21_iso_mut`
  - `ISO_STATUS_BEFORE: <clean>`
  - `TEST_FILE_BLOB: db715ff4a59d961bfb9f9f42d589ed10eef84937 (tests/integration/test_sp3_skill_submission.py)`
  - `CONFIG_FILE_BLOB: 3cb5a3efd8e5b837d2096fa38ef37893744782c0 (pyproject.toml)`
  - `ORIG_SKILL_OPS_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0 (src/superbrain/storage/_skill_ops.py)`
  - `IMPORTED_SKILL_OPS_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r21_iso_mut\src\superbrain\storage\_skill_ops.py`

- **Mutant R20-01a — Clear `sections_json = NULL` During `activate_pending_in_tx` on First-Revision Non-Empty `harness_notes` Drafts:**
  - **Target:** `src/superbrain/storage/_skill_ops.py` original lines `260-261` -> mutated lines `260-265` inside `activate_pending_in_tx` (diff hunk `@@ -257,8 +257,12 @@`, condition `rev.base_ref is None and rev.ref.revision == 1 and rev.sections is not None and bool(rev.sections.get("harness_notes"))`, `index 54d6e5a..48d8f9e`, `MUTATED_SRC_BLOB: 48d8f9eca84ad24748766c785f69acb94693b42e`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/storage/_skill_ops.py`).
  - **Command & RED FAIL (`mutants_r21.log:10-55`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_01a" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
    - `EXIT_CODE: 1` (`1 failed in 15.17s`): fails at `tests\integration\test_sp3_skill_submission.py:3152` (`r12_pop_draft_ref = _activate_sub(...)`) inside `_activate_sub` (`line 2746`, `AssertionError: assert (None is not None)` on `_act_rev.sections`).
  - **Revert & Clean Verification (`mutants_r21.log:57-61`):**
    - `COMMAND: git checkout -- src/superbrain/storage/_skill_ops.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0`.
  - **Post-Revert GREEN (`mutants_r21.log:63-74`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_01a_ok"` -> `EXIT_CODE: 0` (`1 passed in 21.01s`).

- **Mutant R20-02a — Alter `title` During `activate_pending_in_tx` on Original Executable-Resource Draft (`base_ref is None`):**
  - **Note on risk flags:** `classify_skill_risk` (`src/superbrain/domain/skills/classifier.py:116-119`) sets both `high_risk=True` and `indirect_command=True` whenever `res.executable` is `True`, whereas `hr_res` has `executable=False`; thus `any(r.executable for r in rev.resources) and rev.base_ref is None` targets `ref_exec` specifically.
  - **Target:** `src/superbrain/storage/_skill_ops.py` original lines `260-261` -> mutated lines `260-265` inside `activate_pending_in_tx` (diff hunk `@@ -257,8 +257,12 @@`, `index 54d6e5a..d0d58a5`, `MUTATED_SRC_BLOB: d0d58a5b0ee4591d6914a614720724c8c69df167`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/storage/_skill_ops.py`).
  - **Command & RED FAIL (`mutants_r21.log:76-121`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_02a" "tests/integration/test_sp3_skill_submission.py::test_high_risk_classifier_skill_activate_and_proposals_guard"`
    - `EXIT_CODE: 1` (`1 failed in 2.13s`): fails at `tests\integration\test_sp3_skill_submission.py:646` (`assert exec_act_rev.title == "Exec Txt Skill"`, `AssertionError: assert 'Altered Title' == 'Exec Txt Skill'`).
  - **Revert & Clean Verification (`mutants_r21.log:123-127`):**
    - `COMMAND: git checkout -- src/superbrain/storage/_skill_ops.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0`.
  - **Post-Revert GREEN (`mutants_r21.log:129-140`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_02a_ok"` -> `EXIT_CODE: 0` (`1 passed in 1.86s`).

- **Mutant R20-02b — Alter `title` During `activate_pending_in_tx` on Inherited Executable-Resource Patch (`base_ref is not None`):**
  - **Target:** `src/superbrain/storage/_skill_ops.py` original lines `260-261` -> mutated lines `260-265` inside `activate_pending_in_tx` (diff hunk `@@ -257,8 +257,12 @@`, condition `any(r.executable for r in rev.resources) and rev.base_ref is not None`, `index 54d6e5a..9ee8a8e`, `MUTATED_SRC_BLOB: 9ee8a8eb3694fae740e67e3093cf1bfb6a2b4c67`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/storage/_skill_ops.py`).
  - **Command & RED FAIL (`mutants_r21.log:142-187`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_02b" "tests/integration/test_sp3_skill_submission.py::test_high_risk_classifier_skill_activate_and_proposals_guard"`
    - `EXIT_CODE: 1` (`1 failed in 2.24s`): fails at `tests\integration\test_sp3_skill_submission.py:686` (`assert patch_exec_act.title == "Exec Txt Skill"`, `AssertionError: assert 'Altered Title' == 'Exec Txt Skill'`).
  - **Revert & Clean Verification (`mutants_r21.log:189-193`):**
    - `COMMAND: git checkout -- src/superbrain/storage/_skill_ops.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0`.
  - **Post-Revert GREEN (`mutants_r21.log:195-206`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r21_mut_02b_ok"` -> `EXIT_CODE: 0` (`1 passed in 1.88s`).
