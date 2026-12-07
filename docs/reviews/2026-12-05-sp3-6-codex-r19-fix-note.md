# SP3-6 Codex Round 19 Remediation — 3-Part Fix Notes, Verification & Isolated Detached-Worktree Mutant Receipts

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` on branch `execute_sprint_3_plan`, documenting Commit 1 (`76035bb240bb1545c8522a5e6589fc969f654e66`, built on `6104d7021a2134d4fc144509e566a0706be73d65`, zero `src/` edits since `77b8eac9`) and the subsequent isolated detached-worktree behavioral mutation receipts (`mutants_r20.log`).

---

## 1. R19-01 · P2 — Verify Both Expected Approval Status and All Five Section Keys Across Activated Drafts and Inherited Patches (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Every integration test path that creates or activates an approval-gated submission must verify both the pre-activation and post-activation status as well as all five persisted section keys on the activated revision and any inherited follow-up patch.
2. **Sibling sweep.**
   - Updated `tests/integration/test_sp3_skill_submission.py`:
     - Upgraded `_activate_sub` (`lines 2662-2705`) with a required keyword-only `expected_sections: Mapping[str, str | None]` parameter (imported `collections.abc.Mapping` at `line 19`):
       - Pre-activation: asserts `skill_status == "pending_approval"`, `_cur_rev.status is SkillStatus.PENDING_APPROVAL`, `_cur_rev.sections is not None and dict(_cur_rev.sections) == dict(expected_sections)`, and `type(_cur_rev.sections.get("harness_notes")) is type(expected_sections["harness_notes"])`.
       - Post-activation: reads back `_act_rev = skills.read_revision_by_ref(_sub_ref)` and asserts `_act_rev.status is SkillStatus.ACTIVE`, `_act_rev.title == _cur_rev.title`, `_act_rev.sections is not None and dict(_act_rev.sections) == dict(expected_sections)`, and `type(_act_rev.sections.get("harness_notes")) is type(expected_sections["harness_notes"])`.
     - Updated `r12_draft_sub` (`lines 2925-2950`, `harness_notes: None`, `procedure: "Run bash -c 'true'"`) to assert `"pending_approval"` / `SkillStatus.PENDING_APPROVAL` and call `r12_sd_ref = _activate_sub(r12_draft_sub, expected_sections=r12_sd_expected)` so the activated draft verifies `ACTIVE` and all 5 keys.
     - Updated `r12_sd_patch` (`lines 2951-2967`, `verification`-only patch inheriting `"Run bash -c 'true'"`, `harness_notes: None`) to assert `"pending_approval"`, `SkillStatus.PENDING_APPROVAL`, matching `title`, and call `_activate_sub(r12_sd_patch, base_ref=r12_sd_ref, expected_sections=r12_sdp_expected)` so the inherited patch verifies `pending_approval -> activate_skill -> ACTIVE` and all 5 keys.
     - Updated `r12_appr_sub` (`lines 2969-2996`, `harness_notes: ""`) to call `r12_appr_ref = _activate_sub(r12_appr_sub, expected_sections=r12_appr_expected)`.
     - Added `r12_appr_empty_part_sub` (`lines 2997-3015`, `verification`-only patch on `r12_appr_ref` inheriting `"Run bash -c 'true'"` and preserving `harness_notes=""`) verifying `"pending_approval"` / `SkillStatus.PENDING_APPROVAL` -> `_activate_sub(...)` -> `SkillStatus.ACTIVE` + all 5 keys (`""`, `type is str`).
     - Chained `r12_appr_pop_sub` (`lines 3016-3041`) off `r12_appr_empty_part_ref` (`"" -> "PopNotes approval"`, a non-empty `skill_patch` on an activated revision) and kept `r12_appr_part_sub` (`lines 3042-3057`) chained off `r12_appr_pop_ref`, passing `expected_sections` to `_activate_sub` at every step (covering `{None, ""}` on original drafts `r12_draft_sub`, `r12_appr_sub`, `ref_exec`, non-empty `skill_patch` `r12_appr_pop_sub`, and `{None, "", non-empty}` on inherited `verification`-only patches `r12_sd_patch`, `r12_appr_empty_part_sub`, `r12_appr_part_sub`, `text_patch_on_exec`; the non-empty original draft `r12_pop_draft_sub` was added in Round 21, recorded in `docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`).
     - Tightened sibling executable-resource inheritance checks on `ref_exec` and `text_patch_on_exec` (`lines 616-663`): after `svc.activate_skill(ref=ref_exec, ...)`, reads back `exec_act_rev` asserting `ACTIVE` and all 5 keys (`harness_notes is None`); on `text_patch_on_exec`, asserts persisted `PENDING_APPROVAL` and all 5 keys, activates `text_patch_on_exec` with `base_ref=ref_exec`, and reads back `ACTIVE` and all 5 keys.
   - Verified `git grep -n "\.sections\[" tests/` exits `1` (`0` matches).
   - Checked `src/superbrain/storage/_skill_ops.py` (`activate_pending_in_tx`, `lines 259-263`) and `src/superbrain/application/skills.py` (`_prepare_skill_patch` / `_build_revision_effect`, `lines 281-372`): zero production changes needed (`0` `src/` edits since `77b8eac9`).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | Zero `src/` changes; post-activation reads inspect the durable SQLite revision state after `activate_skill`. |
| 2. Restore, rollback and migration rewind state | holds | Existing `sections is None` legacy recovery assertions remain intact alongside the new activated-section assertions. |
| 3. Old binaries, old data, version fences | holds | `SkillRef` and SQLite revision row decoding remain unchanged across old and new drafts. |
| 4. Every path to the same invariant | fixed here | Covers activated original drafts (`r12_draft_sub` with `None`, `r12_appr_sub` with `""`, `ref_exec` with `None`), non-empty `skill_patch` (`r12_appr_pop_sub`), and inherited `verification`-only patches (`r12_sd_patch`, `r12_appr_empty_part_sub`, `r12_appr_part_sub`, `text_patch_on_exec`) across `harness_notes` in `{None, "", non-empty}` (non-empty original draft `r12_pop_draft_sub` added in Round 21, `docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`). |
| 5. Concurrency, shutdown and cutoffs | holds | Preserves sequential activation nonce binding including `skill_base_ref` digests on patched revisions. |
| 6. Authority, identity and scope | fixed here | Every approval-gated draft and inherited patch verifies explicit `pending_approval` gating, signed `SKILL_ACTIVATE` nonce verification, and `ACTIVE` post-activation state. |
| 7. Fail closed at limits and on the unknown | fixed here | Any dropped/modified section field during activation (`Mutant R19-01a`) or missing approval gate on an inherited patch (`Mutant R19-01b`) fails immediately. |
| 8. What actually left, and to whom | holds | Wire `skill_status` and persisted `SkillRevisionRow.status` + `sections` are asserted in lockstep at every transition. |
| 9. The world outside the daemon | not applicable | In-process test assertions against `BridgeService`, `SkillService`, and `SkillStore`. |
| 10. Evidence and oracles | fixed here | Verified against both isolated detached-worktree mutations (`Mutant R19-01a` and `Mutant R19-01b`) on Commit 1 (`76035bb`). |
| 11. The document agrees with itself | holds | Test cases match the documented approval policy across `indirect_command`, `executable=True`, and `harness_notes` variants. |

---

## 2. R19-02 · P3 — Pinpoint Exact FAIL Ranges and Modified Source Line Numbers Across R14–R19 Review Notes (`codex-r14-fix-note.md`, `codex-r18-fix-note.md`)

1. **Invariant.** Every citation in review notes must reference the exact execution span of the cited log and the exact modified lines rather than neighboring post-revert runs or diff-hunk header offsets.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md` (`line 84`): narrowed `mutants_r16.log:1-45` to `mutants_r16.log:1-33` (FAIL only, keeping post-revert GREEN `:34-45` exclusively at `:99`).
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r18-fix-note.md` (`lines 16, 110, 121`): replaced `line 367` / `src/superbrain/application/skills.py:367` with the exact modified line `line 370` / `src/superbrain/application/skills.py:370` (explicitly noting `diff hunk @@ -367,7 +367,7 @@` while pinpointing modified line `370`).
   - Audited all `mutants_r*.log:<range>` citations and `src/...:<line>` / `line NNN` citations across `docs/reviews/2026-12-05-sp3-6-codex-r14..r18-fix-note.md` via Python script against the archived log files (`mutants_r16.log` `924` lines, `mutants_r17.log` `101` lines, `mutants_r18.log` `122` lines, `mutants_r19.log` `134` lines) and source files (`_kernel_skills.py:470`, `_skill_models.py:188`, `application/skills.py:370`) with `0` remaining mismatches.
   - Checked neutral-wording compliance across `docs/reviews/2026-12-05-sp3-6-codex-r14..r18-fix-note.md` (`git grep` regex scan exit `1`, `0` matches).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation citation alignment only. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation-only edit; no state changes. |
| 3. Old binaries, old data, version fences | not applicable | Documentation-only edit. |
| 4. Every path to the same invariant | fixed here | Programmatic Python audit checked every log range and `src/` line reference (including word-form `line NNN`) across `r14`–`r18` and verified `r19` citations directly. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation-only edit. |
| 6. Authority, identity and scope | not applicable | Documentation-only edit. |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation-only edit. |
| 8. What actually left, and to whom | holds | Citations point exclusively to the exact FAIL, revert/status, GREEN, or modified source lines claimed. |
| 9. The world outside the daemon | not applicable | Local markdown documentation in `docs/reviews/`. |
| 10. Evidence and oracles | fixed here | `r14:84` cites `mutants_r16.log:1-33`; `r18:16,110,121` cite `skills.py:370`; Section 3 below cites exact original -> mutated `src/` lines (`_skill_ops.py:260-261 -> 260-265`; `skills.py` mutated `307` after orig `306`, mutated `339` after orig `337`, orig `370` -> mutated `372`) and distinct `mutants_r20.log` ranges. |
| 11. The document agrees with itself | fixed here | All line numbers, diff hunks, blob hashes, and log spans align across `r14`–`r19`. |

---

## 3. Verification Summary & Detached-Worktree Mutation Receipts

### 3.1 Pre-Mutant Static Checks & Suite Run on Commit 1 (`76035bb240bb1545c8522a5e6589fc969f654e66`)

- **Static checks (`task-3640`):**
  - `git grep -n "\.sections\[" tests/` -> `GREP_RC=1` (`0` matches).
  - Neutral-wording regex scan across `docs/reviews/2026-12-05-sp3-6-codex-r1[4-8]-fix-note.md` -> `WORD_RC=1` (`0` matches).
  - `uv run ruff check src/ tests/` -> exit `0` (`"All checks passed!"`).
  - `uv run mypy src/` -> exit `0` (`"Success: no issues found in 300 source files"`).
  - `uv run lint-imports` -> exit `0` (`"Analyzed 300 files, 2061 dependencies. Contracts: 2 kept, 0 broken."`).
  - `OVER600: []` across `src/**/*.py`.
- **Affected suite (`task-3640`):**
  - `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r20_pre" tests/integration/test_sp3_skill_submission.py` -> exit `0` (`6 passed in 29.81s`).

### 3.2 Isolated Detached-Worktree Behavioral Mutations (`mutants_r20.log`)

Archive path: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r20.log` (`153` lines).

- **Provenance (`mutants_r20.log:1-10`):**
  - `BASE_SHA: 76035bb240bb1545c8522a5e6589fc969f654e66`
  - `ISO_WORKTREE_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r20_iso_mut`
  - `ISO_STATUS_BEFORE: <clean>`
  - `TEST_FILE_BLOB: b53cbe542ce0a0e8c292e4157aa035aa7c4efcaf (tests/integration/test_sp3_skill_submission.py)`
  - `CONFIG_FILE_BLOB: 3cb5a3efd8e5b837d2096fa38ef37893744782c0 (pyproject.toml)`
  - `ORIG_SKILL_OPS_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0 (src/superbrain/storage/_skill_ops.py)`
  - `ORIG_SKILLS_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b (src/superbrain/application/skills.py)`
  - `IMPORTED_SKILL_OPS_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r20_iso_mut\src\superbrain\storage\_skill_ops.py`
  - `IMPORTED_SKILLS_PATH: C:\Users\letru\AppData\Local\Temp\sb2_r20_iso_mut\src\superbrain\application\skills.py`

- **Mutant R19-01a — Clear `sections_json = NULL` During `activate_pending_in_tx` When `harness_notes == ""`:**
  - **Target:** `src/superbrain/storage/_skill_ops.py` original lines `260-261` -> mutated lines `260-265` inside `activate_pending_in_tx` (diff hunk `@@ -257,8 +257,12 @@`, `index 54d6e5a..8499c3f 100644`, `MUTATED_SRC_BLOB: 8499c3f87ab1ed6bfe4ff132b219c4b86fad7205`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/storage/_skill_ops.py`).
  - **Command & RED FAIL (`mutants_r20.log:12-58`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r20_mut_a" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
    - `EXIT_CODE: 1` (`1 failed in 15.37s`): fails at `tests\integration\test_sp3_skill_submission.py:2996` (`r12_appr_ref = _activate_sub(r12_appr_sub, expected_sections=r12_appr_expected)`) inside `_activate_sub` (`line 2703`, `AssertionError: assert (None is not None)` when verifying `_act_rev.sections` on the activated original draft).
  - **Revert & Clean Verification (`mutants_r20.log:60-64`):**
    - `COMMAND: git checkout -- src/superbrain/storage/_skill_ops.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 54d6e5aa85e26b168493bb364d32c56aefb5c5f0`.
  - **Post-Revert GREEN (`mutants_r20.log:66-77`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r20_mut_a_ok"`.
    - `EXIT_CODE: 0` (`1 passed in 16.21s`).

- **Mutant R19-01b — Route Inherited `verification`-Only `skill_patch` Directly to `stored` / `ACTIVE`:**
  - **Target:** `src/superbrain/application/skills.py` mutated line `307` (after orig `306`; diff hunk `@@ -304,6 +304,7 @@`), mutated line `339` (after orig `337`; diff hunk `@@ -335,6 +336,7 @@`), and orig `370` -> mutated `372` (`diff hunk @@ -367,7 +369,7 @@`, using pure condition `patch.procedure is None and patch.verification is not None`), `index 9c1a1cc..5627dff 100644`, `MUTATED_SRC_BLOB: 5627dffc7ea377f3becdee53ebb40ac7fcc2c47c`, `ISO_STATUS_DURING_MUTATION:  M src/superbrain/application/skills.py`.
  - **Command & RED FAIL (`mutants_r20.log:79-134`):**
    - `uv run --no-sync pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r20_mut_b" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
    - `EXIT_CODE: 1` (`1 failed in 11.05s`): fails directly at `tests\integration\test_sp3_skill_submission.py:2955` (`assert r12_sd_patch["skill_status"] == "pending_approval"`, `AssertionError: assert 'stored' == 'pending_approval'`).
  - **Revert & Clean Verification (`mutants_r20.log:136-140`):**
    - `COMMAND: git checkout -- src/superbrain/application/skills.py` -> `REVERT_EXIT_CODE: 0`, `ISO_STATUS_AFTER_REVERT: <clean>`, `RESTORED_SRC_BLOB: 9c1a1ccde55fc19fd76da8de7d5b6020a5a7f18b`.
  - **Post-Revert GREEN (`mutants_r20.log:142-153`):**
    - Same `-vv` command with `--basetemp="C:\Users\letru\AppData\Local\Temp\sb2_r20_mut_b_ok"`.
    - `EXIT_CODE: 0` (`1 passed in 46.54s`).
