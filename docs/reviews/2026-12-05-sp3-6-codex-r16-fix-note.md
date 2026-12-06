# SP3-6 Codex Round 16 Remediation — 3-Part Fix Notes & Un-Elided Mutation Receipt

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` for independent review on branch `execute_sprint_3_plan` (on top of `6ec84566ce4b0eeda70238a3d93e72b61db9b816`, with zero `src/` edits).

---

## 1. R16-01 · P2 — Eliminate Remaining Subset `.sections` Assertions & Run Both Legacy Chains from `sections=None` (`tests/integration/test_sp3_skill_submission.py`)

1. **Invariant.** Every test oracle verifying stored or patched structured sections must assert exact equality across all five persisted keys, and every chain claiming to exercise a transformation from an unpopulated legacy state must start independently from an unpopulated revision rather than inheriting populated sections from an earlier chain step.
2. **Sibling sweep.**
   - Upgraded ALL remaining subset `.sections[...]` assertions in `tests/integration/test_sp3_skill_submission.py` (`rev_d` lines 2173-2180, `rev_p` lines 2191-2198, `rev_leg` lines 2215-2222, `rev_cf_p` lines 2299-2306) to exact 5-key dictionary equality `assert dict(rev.sections) == {"when_to_use": ..., "procedure": ..., "pitfalls": ..., "verification": ..., "harness_notes": ...}`, explicitly retaining `"harness_notes": None` on omitted-notes controls (`rev_d`, `rev_p`, `rev_leg` for `crlf_headers_and_fence`, `rev_cf_p`, `r12_sd_rev`, `r12_sdp_rev`, `r13_rev129`, `r13_dr_rev129`, `r13_pv129`, `r12_s_rev`) and `draft.get("harness_notes")` on `crlf_with_hn`.
   - Executed `git grep -n "\.sections\[" tests/` -> exit `1` (zero subset bracket `.sections[...]` assertions anywhere in `tests/`; remaining `harness_notes` type checks use `type(rev.sections.get("harness_notes")) is str`).
   - Refactored `_assert_full_and_partial_chain(base_ref_emp: SkillRef, base_ref_nonemp: SkillRef, prefix: str, tag: str, w_text: str) -> None` (lines 2652-2707):
     - Explicitly asserts BOTH `base_ref_emp` and `base_ref_nonemp` start with `sections is None` (`skills.read_revision_by_ref(leg_ref).sections is None`).
     - Executes TWO independent chains `("emp", base_ref_emp, "")` and `("nonemp", base_ref_nonemp, f"Notes {tag}")` without chaining `nonemp` onto the populated `emp` partial-patch revision:
       1. Full 5-field replacement `skill_patch` on `leg_ref` -> asserts full 5-key `dict(full_rev.sections) == {...}` and `type(full_rev.sections.get("harness_notes")) is str`;
       2. Real activation via `_activate_sub(full_sub, base_ref=leg_ref)` -> `act_full`;
       3. `verification`-only partial `skill_patch` on `act_full` -> asserts full 5-key `dict(part_rev.sections) == {...}` and `type(part_rev.sections.get("harness_notes")) is str`.
   - Seeded TWO distinct equivalent legacy (`sections=None`) active revisions (`*_act_ref` and `*_act_ref_ne`, with distinct `skill_id`, `family_id`, and `approval_id`, both verified `.sections is None`) across ALL 14 R12 variants (lines 2773-2812) and ALL 3 R14 variants (lines 2948-2986).
   - Checked `src/superbrain/application/skills.py` (`_prepare_skill_patch`, lines 245-263): verified untouched (`git diff --name-only 6ec84566..HEAD -- src/` empty).
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | holds | All persisted JSON keys verified after transactional write and store read-back (`read_revision_by_ref`). |
| 2. Restore, rollback and migration rewind state | fixed here | Both empty (`""`) and non-empty (`Notes ...`) full-replacement chains start independently from `sections_json = NULL` legacy rows. |
| 3. Old binaries, old data, version fences | holds | Zero `src/` edits; `SkillStore` and `SkillService` preserve empty vs `None` vs non-empty `harness_notes` on legacy and current rows. |
| 4. Every path to the same invariant | fixed here | Zero `.sections[...]` subset assertions remain anywhere in `tests/` (`git grep -n "\.sections\[" tests/` exit `1`); every draft, CRLF, cross-fence, R12, R13, and R14 path checks all 5 keys. |
| 5. Concurrency, shutdown and cutoffs | holds | Independent `(emp, nonemp)` legacy families prevent shared-head interference. |
| 6. Authority, identity and scope | holds | Non-auto-activated revisions pass `ApprovalMessage` validation including `skill_base_ref` digest via `SkillService.activate_skill`. |
| 7. Fail closed at limits and on the unknown | fixed here | Asserts both `leg_rev.sections is None` at chain entry and exact 5-key equality + `type(...) is str` after full replacement and partial patch. |
| 8. What actually left, and to whom | holds | Prevents unverified fields (`when_to_use`, `pitfalls`, `harness_notes`) from drifting silently across updates. |
| 9. The world outside the daemon | not applicable | Store-backed section persistence and patch read-back tests. |
| 10. Evidence and oracles | fixed here | Isolated `Mutant R16-01` (blanking `Notes *` `harness_notes` only when `parent.sections is None`) failed specifically at `_assert_full_and_partial_chain:2682` (`mutants_r17.log:1-88`); restored cleanly via `git checkout -- src/superbrain/application/skills.py` prior to post-revert pytest GREEN (`mutants_r17.log:90-101` records the post-revert pytest run only). |
| 11. The document agrees with itself | fixed here | Test assertions match exact 5-key semantics and independent legacy-root behavior described in fix notes. |

---

## 2. R16-02 · P3 — Align `codex-r15-fix-note.md` Blob IDs & Excerpt Labels with `mutants_r16.log` (`docs/reviews/2026-12-05-sp3-6-codex-r15-fix-note.md`)

1. **Invariant.** Blob identifiers, line citations, and excerpt labels recorded in fix notes must agree byte-for-byte with the cited raw command logs.
2. **Sibling sweep.**
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r15-fix-note.md` (`lines 77, 90`):
     - Replaced `index 62cf9d6..35b1707 100644` with `index a4b30ee..bf1c617 100644` matching `mutants_r16.log:50` verbatim.
     - Replaced `with exact un-elided diff:` with `(short excerpt from mutants_r16.log:84-86; Full diff block at lines 87-102):`.
   - Checked `docs/reviews/2026-12-05-sp3-6-codex-r14-fix-note.md` and `docs/reviews/2026-12-05-sp3-6-codex-r13-fix-note.md`: all blob IDs and excerpt labels match their cited raw logs.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Documentation alignment with archived verification logs. |
| 2. Restore, rollback and migration rewind state | not applicable | Documentation alignment with archived verification logs. |
| 3. Old binaries, old data, version fences | not applicable | Documentation alignment with archived verification logs. |
| 4. Every path to the same invariant | holds | Checked `codex-r14-fix-note.md` and `codex-r15-fix-note.md` against `mutants_r16.log` and `mutants_r17.log`. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Static markdown files. |
| 6. Authority, identity and scope | holds | `git diff --name-only 6ec84566..HEAD -- src/` verified empty (`0` `src/` edits). |
| 7. Fail closed at limits and on the unknown | holds | All excerpts cite exact raw archive paths and line numbers. |
| 8. What actually left, and to whom | holds | Receipts report exact git blob IDs and un-elided outputs cleanly. |
| 9. The world outside the daemon | not applicable | Local repository documentation. |
| 10. Evidence and oracles | fixed here | Blob IDs (`a4b30ee..bf1c617`, `9c1a1cc..32fe050`) verified verbatim against `mutants_r16.log` and `mutants_r17.log`. |
| 11. The document agrees with itself | fixed here | Eliminated the blob-ID and excerpt-label mismatch in `codex-r15-fix-note.md:77,90`. |

---

## 3. Isolated `Mutant R16-01` Receipt & Verbatim `git diff` (`mutants_r17.log`)

Raw archive: `C:\Users\letru\.gemini\antigravity\brain\23376fef-903b-4c91-84ac-152c15b9323f\scratch\mutants_r17.log` (`6,164` bytes, `101` lines).

- **Exact runnable command:**
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r17_mut1" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"`
- **Exact `git diff` (`mutants_r17.log:3-19`):**
```diff
diff --git a/src/superbrain/application/skills.py b/src/superbrain/application/skills.py
index 9c1a1cc..32fe050 100644
--- a/src/superbrain/application/skills.py
+++ b/src/superbrain/application/skills.py
@@ -259,7 +259,11 @@ class SkillService(SkillDeliveryServiceMixin, SkillUsageServiceMixin):
         pitfalls = patch.pitfalls if patch.pitfalls is not None else str(raw_sections.get("pitfalls") or "")
         ver_raw = raw_sections.get("verification")
         verification = patch.verification if patch.verification is not None else str(ver_raw or "")
-        harness_notes = patch.harness_notes if patch.harness_notes is not None else raw_sections.get("harness_notes")
+        harness_notes = (
+            ("" if parent.sections is None and patch.harness_notes and patch.harness_notes.startswith("Notes ") else patch.harness_notes)
+            if patch.harness_notes is not None
+            else raw_sections.get("harness_notes")
+        )
         tags = patch.tags if patch.tags is not None else parent.tags
         capabilities = patch.capabilities if patch.capabilities is not None else parent.capabilities
         resources = patch.resources if patch.resources is not None else inherit_parent_resources(
```
- **Result (`mutants_r17.log:20-88`):** Exit `1` (`3.68s`) at `tests\integration\test_sp3_skill_submission.py:2812` -> `_assert_full_and_partial_chain:2682` (short excerpt from `mutants_r17.log:69-70`; `Full diff` block at lines `72-87`):
```text
  Differing items:
  {'harness_notes': ''} != {'harness_notes': 'Notes same-tl-match'}
```
- **Post-revert pytest (`mutants_r17.log:90-101`):** Executed `git checkout -- src/superbrain/application/skills.py` cleanly prior to running post-revert pytest (`mutants_r17.log:90-101` records only the pytest command and `1 passed in 15.36s` output):
  `uv run pytest -vv --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r17_mut1_ok" "tests/integration/test_sp3_skill_submission.py::test_r4_i10_lossless_sections_concurrent_reject_activate_and_recovery_fences"` -> Exit `0` (`1 passed in 15.36s`).

---

## 4. Final GREEN & Static Checks (strictly after final code/test edit & restoration)

- `git grep -n "\.sections\[" tests/` -> exit `1` (`0` subset bracket `.sections[...]` matches in `tests/`).
- Targeted 10-file pytest run (`task-3346`):
  `uv run pytest -q --tb=short -p no:cacheprovider -o tmp_path_retention_policy=none --basetemp="$env:TEMP\sb2_r17_fix" tests/architecture/test_remediation_i2_os01.py tests/storage/test_remediation_i2_os01.py tests/architecture/test_imports.py tests/contract/test_mcp_v2_schema.py tests/application/test_kernel_send_attempts.py tests/integration/test_sp3_skill_usage.py tests/integration/test_sp3_skill_submission.py tests/storage/test_sp3_skill_restore.py tests/integration/test_sp3_skill_delivery.py tests/integration/test_i2_close_01_wire_replay.py`
  -> **`96 passed in 224.10s (0:03:44)`**.
- `uv run ruff check src/ tests/` -> **`All checks passed!`**.
- `uv run mypy src/` -> **`Success: no issues found in 300 source files`**.
- `uv run lint-imports` -> **`Contracts: 2 kept, 0 broken.`** (`Analyzed 300 files, 2061 dependencies.`).
- `git diff --name-only -- src/` empty (clean working tree) and `git diff --name-only 6ec84566..HEAD -- src/` empty (zero `src/` modifications).
- Source file line-count ceiling check (`src/**/*.py <= 600` lines) -> **`OVER600: []`**.
