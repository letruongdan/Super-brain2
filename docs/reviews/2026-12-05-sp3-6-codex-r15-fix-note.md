# SP3-6 Codex Round 15 Remediation — 3-Part Fix Notes, Verbatim Diffs & Un-Elided Mutation Archive

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `a8e548226a3291e79f2db9f454eb57b837c39128`, with zero `src/` edits).

---

## 1. R15-01 · P2 — Full 5-Field `sections` Dictionary Assertions Across Positive & Partial-Patch Paths (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Positive-control assertions for structured content persistence and subsequent partial updates must verify equality across every stored field rather than checking only a single field or subset, including preserving empty strings separately from `None`.
2. **Sibling sweep.**
   - Checked `src/superbrain/storage/_skill_models.py` (`encode_sections_json`, lines 178-191; `decode_revision_row`, lines 109-116): `encode_sections_json` explicitly distinguishes `None` (`harness_notes` omitted) from `""` (`harness_notes=""` supplied) and encodes all 5 keys (`when_to_use`, `procedure`, `pitfalls`, `verification`, `harness_notes`). Kept untouched (`git diff --name-only a8e54822..HEAD -- src/` empty).
   - Checked `src/superbrain/application/skills.py` (`_prepare_skill_patch`, lines 245-263): preserves omitted fields verbatim from persisted `parent.sections` on subsequent partial `skill_patch` calls. Kept untouched.
   - Upgraded ALL 14 subset `.sections[...]` assertions in `tests/integration/test_sp3_skill_submission.py` (`test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences`) to full 5-key dictionary equality `assert dict(rev.sections) == {"when_to_use": ..., "procedure": ..., "pitfalls": ..., "verification": ..., "harness_notes": ...}`:
     - `rev_full` (line 2250), `cf_rev` (line 2378), `rev_cf_ok` (line 2398), `ml_rev` (line 2507), `rev_ml_p` (line 2527), `cf_w_rev` (line 2588), `r12_sd_rev` (line 2722), `r12_sdp_rev` (line 2742), `r13_rev129` (line 2766), `r13_dr_rev129` (line 2786), `r13_pv129` (line 2806), `r12_s_rev` (line 2990), plus every R12 (`14` variants) and R14 (`3` variants) positive-control chain via `_assert_full_and_partial_chain` (lines 2636-2683).
   - Verified BOTH empty (`harness_notes=""`, asserting `type(...) is str`) and non-empty (`harness_notes=f"Notes {tag}"`) full-field replacements, followed by real activation (or active fast-path check in `_activate_sub`, lines 2606-2634) and a subsequent `verification`-only partial `skill_patch` verifying all 4 unchanged fields remain identical and only `verification` updates.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All 5 persisted JSON keys verified after transactional commit and read-back via `SkillStore.read_revision_by_ref`. |
| 2. Restore, rollback and migration rewind state | holds | Verifies both `sections_json = NULL` full-replacement persistence and subsequent persisted-`sections` partial patches. |
| 3. Old binaries, old data, version fences | holds | `encode_sections_json` and `decode_revision_row` semantics unchanged (`0` `src/` edits). |
| 4. Every path to the same invariant | fixed here | Every positive-control and partial-patch path in `test_r4_i10_...` asserts full 5-key `sections` equality across `extract_sections_strict`, `SkillStore`, `skill_draft`, full 5-field `skill_patch` (empty and non-empty `harness_notes`), and partial `skill_patch`. |
| 5. Concurrency, shutdown and cutoffs | holds | Shared `_activate_sub` + `_assert_full_and_partial_chain` helper executes linear revision chains without head conflicts. |
| 6. Authority, identity and scope | holds | Pending revisions pass `ApprovalMessage` validation including `skill_base_ref` digest via `SkillService.activate_skill`. |
| 7. Fail closed at limits and on the unknown | fixed here | Explicit `type(...) is str` and `dict(rev.sections) == {...}` fail if empty `harness_notes` flips to `None` or any field corrupts. |
| 8. What actually left, and to whom | holds | Prevents silent truncation or field drift on full replacement or partial patch. |
| 9. The world outside the daemon | not applicable | Store-backed section JSON serialization and read-back verification. |
| 10. Evidence and oracles | fixed here | Isolated `Mutant R15-01` (`encode_sections_json` empty `harness_notes` -> `None`) failed specifically on `{'harness_notes': None} != {'harness_notes': ''}` with `-vv` un-elided diff (`mutants_r16.log:47-130`); restored cleanly via `git checkout -- src/superbrain/storage/_skill_models.py` prior to post-revert pytest GREEN (`mutants_r16.log:132-143` records the post-revert pytest run only). |
| 11. The document agrees with itself | fixed here | Test assertions match the exact 5-key `sections` contract documented in fix notes. |

---

## 2. R15-02 · P3 — Exact Runnable Commands, Honest Excerpt Labeling & Un-Elided Raw Archive (`mutants_r16.log`, `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md`)

1. **Invariant.** Review and mutation receipts must provide exact runnable commands, un-elided outputs (or explicitly labeled excerpts tied to an un-elided archive), and post-revert verification commands matching every tested change.
2. **Sibling sweep.**
   - Archived full un-elided `-vv --tb=short` stdout+stderr (including exact runnable commands, `git diff`, exit codes, and full post-revert GREEN outputs) to `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r16.log` (`110,742` bytes, `924` lines) for ALL 6 isolated mutations (`Mutant 1`, `Mutant R15-01`, `Mutant 2a`, `Mutant 2b1`, `Mutant 2b2`, `Mutant 2c`).
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md` (`:19, :43, :84, :99, :126, :163, :208, :245`): added exact runnable `uv run pytest` commands for every mutant and post-revert GREEN run, labeled every shortened snippet **`Elided pytest excerpt`**, aligned line 19 with full 5-field `sections` checks, and cross-referenced exact line ranges inside `mutants_r16.log`.
   - Checked `docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md:115`: already cross-references `codex-r14-fix-note.md` cleanly.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All Case A (`2a`, `2b1`, `2b2`, `2c`) crash-recovery assertions verified unchanged after restoration. |
| 2. Restore, rollback and migration rewind state | holds | Complete Case A full-tree diffs recorded verbatim in `mutants_r16.log:145-911`. |
| 3. Old binaries, old data, version fences | holds | Applied on `bd4ef4b` `UNSUPPORTED_VERSION` Case A reopen checks. |
| 4. Every path to the same invariant | fixed here | Same exact command + verbatim `git diff` + `-vv` raw log + post-revert GREEN standard applied across parser (`Mutant 1`), serialization (`Mutant R15-01`), and Case A tree checks (`2a`/`2b1`/`2b2`/`2c`). |
| 5. Concurrency, shutdown and cutoffs | holds | Every mutant restored cleanly via `git checkout --` immediately after failure capture. |
| 6. Authority, identity and scope | holds | `git diff --name-only a8e54822..HEAD -- src/` verified empty (`0` `src/` edits). |
| 7. Fail closed at limits and on the unknown | holds | Full `-vv` outputs preserve every failing dict/list element without `...` truncation in `mutants_r16.log`. |
| 8. What actually left, and to whom | holds | Receipts expose exact failure location and full diff for every mutation. |
| 9. The world outside the daemon | holds | Commands run directly on the local Windows repository environment via `uv run pytest`. |
| 10. Evidence and oracles | fixed here | Archived `mutants_r16.log` (`110,742` B, `924` lines) with exact commands and exit codes for all 6 runs + 3 post-revert GREEN runs. |
| 11. The document agrees with itself | fixed here | Relabeled shortened snippets in `codex-r14-fix-note.md` as `Elided pytest excerpt` and aligned line 19 with `R15-01`. |

---

## 3. Isolated Mutation Receipts & Exact Runnable Commands (Full Un-Elided Logs in `mutants_r16.log`)

Raw archive: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r16.log` (`110,742` bytes, `924` lines).

### 3.1 `Mutant 1` (`R14-01` — `src/superbrain/core/_kernel_skills.py:470` `w_candidates[1:]` -> `w_candidates[1:2]`)

- **Command:** `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut1" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
- **Diff:** `- w_candidates[1:]` / `+ w_candidates[1:2]` (`mutants_r16.log:1-33`).
- **Result:** Exit `1` (`9.97s`) at `tests\integration\test_sp3_skill_submission.py:2918` (`E   Failed: DID NOT RAISE BrainError`, un-elided).
- **Post-revert pytest (`mutants_r16.log:34-45`):** After running `git checkout -- src/superbrain/core/_kernel_skills.py` cleanly (`mutants_r16.log:34-45` records the post-revert pytest command and output only):
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut1_ok" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> Exit `0` (`1 passed in 13.42s`).

### 3.2 `Mutant R15-01` (`src/superbrain/storage/_skill_models.py:188` empty `harness_notes` `""` -> `None`)

- **Command:** `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut_r15_01" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
- **Exact `git diff`:**
```diff
diff --git a/src/superbrain/storage/_skill_models.py b/src/superbrain/storage/_skill_models.py
index a4b30ee..bf1c617 100644
--- a/src/superbrain/storage/_skill_models.py
+++ b/src/superbrain/storage/_skill_models.py
@@ -185,7 +185,7 @@ def encode_sections_json(sections: Mapping[str, str | None] | None) -> str | Non
         "pitfalls": str(sections.get("pitfalls") or ""),
         "verification": str(sections.get("verification") or ""),
         "harness_notes": (
-            None if sections.get("harness_notes") is None else str(sections.get("harness_notes"))
+            None if not sections.get("harness_notes") else str(sections.get("harness_notes"))
         ),
     }
     return canonical_json(payload).decode("utf-8")
```
- **Result (`mutants_r16.log:47-130`):** Exit `1` (`3.96s`) at `tests\integration\test_sp3_skill_submission.py:2785` -> `_assert_full_and_partial_chain:2659` (short excerpt from `mutants_r16.log:84-86`; `Full diff` block at lines `87-102`):
```text
E     Differing items:
E     {'harness_notes': None} != {'harness_notes': ''}
```
- **Post-revert pytest (`mutants_r16.log:132-143`):** After running `git checkout -- src/superbrain/storage/_skill_models.py` cleanly (`mutants_r16.log:132-143` records the post-revert pytest command and output only):
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut_r15_01_ok" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> Exit `0` (`1 passed in 14.96s`).

### 3.3 Case A `Mutant 2a`, `2b1`, `2b2`, `2c` (`mutants_r16.log:145-911`) & Post-Revert Pytest GREEN (`mutants_r16.log:913-924`)

- **Mutant 2a (`:2232 + :2235` `exclude_top_prefixes`):**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut2a" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> Exit `1` (`18.22s`) at `:2235` (`mutants_r16.log:145-182`).
- **Mutant 2b1 (`:2232` only `exclude_top_prefixes`):**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut2b1" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> Exit `1` (`16.75s`) at `:2241` (`mutants_r16.log:184-525`).
- **Mutant 2b2 (`:2232 + :2239` `exclude_top_prefixes`):**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut2b2" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> Exit `1` (`17.56s`) at `:2239` (`mutants_r16.log:527-568`).
- **Mutant 2c (`:2265` `exclude_top_prefixes`):**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut2c" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> Exit `1` (`17.52s`) at `:2265` (`mutants_r16.log:570-911`).
- **Case A post-revert pytest (`mutants_r16.log:913-924`):** After restoring `git checkout -- tests/storage/test_sp3_skill_restore.py` cleanly (`mutants_r16.log:913-924` records the post-revert pytest command and output only):
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_mut2_ok" "tests/storage/test_sp3_skill_restore.py::test_codex_remediation_c1_c3_i6_i9_m2"` -> Exit `0` (`1 passed in 59.32s`).

---

## 4. Final GREEN & Static Checks (strictly after final code/test edit & all restorations)

- Targeted 10-file pytest run (`task-3252`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r16_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`96 passed in 220.85s (0:03:40)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --name-only -- src/` empty (clean working tree) and `git diff --name-only a8e54822..HEAD -- src/` empty (zero `src/` modifications).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`**.
