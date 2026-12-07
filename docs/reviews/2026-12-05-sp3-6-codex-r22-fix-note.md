# SP3-6 Codex Round 22 Remediation — 3-Part Fix Note & Commit-Attribution Verification

Prepared in accordance with `skills/review-lens/SKILL.md` and `bug-proof-testing` on branch `execute_sprint_3_plan` as a strictly **doc-only** remediation on top of `487e2cb7594fc2f175ce1a15f1d47a1f4ec09ea8` (`git diff --name-only 77b8eac9..HEAD -- src/` empty; `git diff --name-only 86d90192..HEAD -- tests/` empty).

---

## 1. R22-01 · P3 — Separate Pre-Existing vs Commit-Added Inline `title` and `type(...)` Assertions Across All Eight `_activate_sub` Callers (`docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md`, `codex-r21-fix-note.md`)

1. **Invariant.** Fix notes must accurately state where assertions execute and which commit introduced or modified each assertion.
2. **Sibling sweep.**
   - Inspected `git diff 222b389e..dd49ab59 -- tests/integration/test_sp3_skill_submission.py` alongside numbered lines of `git show dd49ab59:tests/integration/test_sp3_skill_submission.py`:
     - `_activate_sub` (`dd49ab59` `lines 2703-2748`): parent `222b389e` already checked `skill_status == "pending_approval"` (`:2711`), `_cur_rev.status is SkillStatus.PENDING_APPROVAL` (`:2713`), `_cur_rev.sections` (`:2715`), `type(_cur_rev.sections.get("harness_notes"))` (`:2716`), `_act_rev.status is SkillStatus.ACTIVE` (`:2744`), `_act_rev.sections` (`:2746`), and `type(_act_rev.sections.get("harness_notes"))` (`:2747`), plus `_act_rev.title == _cur_rev.title`. Commit `dd49ab59` added `expected_title: str` (`line 2707`), pre-activation `_cur_rev.title == expected_title` (`line 2714`), and tightened post-activation `_act_rev.title == expected_title` (`line 2745`).
     - All 8 callers in `dd49ab59`:
       1. `r12_draft_sub` (`lines 2981-2994`): `222b389e` already checked `"pending_approval"`, `PENDING_APPROVAL`, and `r12_sd_rev.sections`; `dd49ab59` added inline `r12_sd_rev.title == r12_draft_title` (`line 2992`) and `expected_title=r12_draft_title` (`line 2994`); relies on `_activate_sub` (`lines 2716`, `2747`) for explicit `type(...)` checks (`harness_notes: None`).
       2. `r12_sd_patch` (`lines 2999-3013`): `222b389e` already checked `"pending_approval"`, `PENDING_APPROVAL`, inline `title` (`line 3009`), and `r12_sdp_rev.sections` (`line 3010`); `dd49ab59` added `expected_title=r12_draft_title` (`lines 3011-3013`); relies on `_activate_sub` (`lines 2716`, `2747`) for explicit `type(...)` checks (`harness_notes: None`).
       3. `r12_appr_sub` (`lines 3028-3045`): `222b389e` already checked `"pending_approval"`, `PENDING_APPROVAL`, `r12_appr_rev.sections` (`line 3041`), and inline `type(r12_appr_rev.sections.get("harness_notes")) is str` (`line 3042`); `dd49ab59` added inline `r12_appr_rev.title == "Approval Populated Transition"` (`line 3040`) and `expected_title="Approval Populated Transition"` (`lines 3043-3045`).
       4. `r12_appr_empty_part_sub` (`lines 3050-3068`): `222b389e` already checked `"pending_approval"`, `PENDING_APPROVAL`, `r12_appr_ep_pre.sections` (`line 3061`), and inline `type(r12_appr_ep_pre.sections.get("harness_notes")) is str` (`line 3062`); `dd49ab59` added inline `r12_appr_ep_pre.title == "Approval Populated Transition"` (`line 3060`) and `expected_title="Approval Populated Transition"` (`lines 3063-3068`).
       5. `r12_appr_pop_sub` (`lines 3082-3100`): `222b389e` already checked `"pending_approval"` (`line 3082`) and `PENDING_APPROVAL` (`line 3091`); `dd49ab59` added inline `title` (`line 3092`), `sections` (`line 3093`), `type(...) is str` (`line 3094`), and `expected_title` (`lines 3095-3100`).
       6. `r12_appr_part_sub` (`lines 3105-3123`): `222b389e` already checked `"pending_approval"` (`line 3105`), `PENDING_APPROVAL` (`line 3114`), and `sections` (`line 3116`); `dd49ab59` added inline `title` (`line 3115`), `type(...) is str` (`line 3117`), and `expected_title` (`lines 3118-3123`).
       7. `r12_pop_draft_sub` (`lines 3125-3156`): added whole in `dd49ab59` (inline status, `ref.revision == 1 and base_ref is None`, `title`, 5 `sections`, `type(...) is str`, plus `_activate_sub`).
       8. `r12_pop_draft_part_sub` (`lines 3157-3182`): added whole in `dd49ab59` (inline status, `title`, 5 `sections`, `type(...) is str`, plus `_activate_sub`).
   - Updated `docs/reviews/2026-12-05-sp3-6-codex-r20-fix-note.md` (`lines 12, 15`) and `docs/reviews/2026-12-05-sp3-6-codex-r21-fix-note.md` (`line 45`) to state the exact pre-existing vs Commit `dd49ab59` per-caller and helper-side assertions.
   - Checked `git diff aaaae356..86d90192 -- tests/integration/test_sp3_skill_submission.py` against `codex-r21-fix-note.md` (`lines 12-20`) and swept `codex-r14..r19-fix-note.md` via `git grep`: `0` remaining commit-attribution discrepancies.
   - Checked neutral-wording compliance (`WORD_RC=1` across `codex-r14..r22-fix-note.md`) and verified `0` ephemeral `task-*` IDs in `codex-r20..r22-fix-note.md`.
3. **Lens table.**

| Lens | Status | Notes |
|---|---|---|
| 1. Crash between two durable steps | not applicable | Doc-only fix (`77b8eac9..HEAD -- src/` empty; `86d90192..HEAD -- tests/` empty). |
| 2. Restore, rollback and migration rewind state | not applicable | Doc-only fix; no storage or recovery edits. |
| 3. Old binaries, old data, version fences | not applicable | Doc-only fix. |
| 4. Every path to the same invariant | fixed here | Cross-checked `_activate_sub`, all 8 callers in `222b389e..dd49ab59`, `aaaae356..86d90192`, and `codex-r14..r21-fix-note.md`. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Doc-only fix. |
| 6. Authority, identity and scope | not applicable | Doc-only fix; `.verification/task9-seal.json` and `sp3_skill_loop` untouched. |
| 7. Fail closed at limits and on the unknown | not applicable | Doc-only fix. |
| 8. What actually left, and to whom | holds | Attributions distinguish helper-side vs caller-side and parent vs commit additions accurately. |
| 9. The world outside the daemon | not applicable | Local markdown documentation in `docs/reviews/`. |
| 10. Evidence and oracles | fixed here | Grounded directly in `git diff 222b389e..dd49ab59`, numbered `git show dd49ab59`, `git diff aaaae356..86d90192`, and archived `pre_mutant_r22.log` / `mutants_r22.log` / `verifier_r22_44target.log`. |
| 11. The document agrees with itself | fixed here | `r20:12,15`, `r21:45`, and `r22` align line-for-line with the Git commit history. |

---

## 2. Doc-Only Scope & Hygiene Checks

- `git diff --name-only 77b8eac9..HEAD -- src/` -> empty (`0` `src/` edits; `OVER600: []`).
- `git diff --name-only 86d90192..HEAD -- tests/` -> empty (`0` `tests/` edits since `pre_mutant_r22.log` and `mutants_r22.log`, preserving identical test/source blobs verified by `verifier_r22_44target.log` `1140 passed, 7 skipped`).
- Neutral-wording regex scan across `docs/reviews/2026-12-05-sp3-6-codex-r14..r22-fix-note.md` -> exit `1` (`0` matches); `0` ephemeral `task-*` IDs in `codex-r20..r22-fix-note.md`.
- `git diff --check` -> exit `0`; `git status --short` clean after commit; clean-HEAD 44-target verification re-run on this commit recorded separately by verifier.
