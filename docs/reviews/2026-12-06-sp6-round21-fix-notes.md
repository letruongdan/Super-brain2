# SP6 Round-21 Independent Review Fix Notes (Streams B–C & Documentation Alignment)

**Lifecycle Status:** `fixture green` / `reviewed draft` (remediates all findings from the Round-21 independent `research` subagent `0f1f4caf` audited against Round-20 Commit 2 `191a7d52551bddfd0fbd69b1c113a72e83146301` / Commit 1 `63b56f2432021b4df397d10eacc2a6327cb925f8`; **NOT Milestone M3 completion or real-host execution** per [`2026-10-30-super-brain2-system-design.md`](../superpowers/specs/2026-10-30-super-brain2-system-design.md#175-quy-tắc-tuyên-bố)).

**Commit R21-1 (`src/` + `tests/` ONLY):** `b43cdbf1677ad759a5086db2c42558d697156e04` (`3` files changed in `191a7d52..b43cdbf1`: `75 insertions(+), 11 deletions(-)`)  
**Audited Round-21 Baseline:** `191a7d52551bddfd0fbd69b1c113a72e83146301` (`Commit R20-2`; prior code/fixtures/tests `63b56f2432021b4df397d10eacc2a6327cb925f8`)  
**Canonical 11-Lens Reference:** [`.agents/skills/review-lens/SKILL.md`](../../.agents/skills/review-lens/SKILL.md)  
**Pre-existing Constraint Verification:** All `47` SP6 `.py` files strictly `<= 500` lines (`OVER500: []`), `tests/domain/__init__.py` absent (`False`), `tests/domain/test_sp6_review_round7.py`, `src/superbrain/core/`, `src/superbrain/cli/`, `src/superbrain/cli_api/`, and `schemas/` untouched (`FORBIDDEN_DIFF: ''`).

> [!NOTE]
> During Round-21 verification, the 5 parallel Codex CLI runs (`A`, `B1`, `B2`, `C`, `D`) returned external quota rate-limit errors (`try again at 11:54 PM`). Round-21 independent `research` subagent (`0f1f4caf`) returned `Verdict: CHANGES_REQUESTED` with `0 P0`, `0 P1`, and `3 P2` findings (`P2-1`, `P2-2`, `P2-3`), all closed below on `b43cdbf1`.

---

## Stream C Findings (`0f1f4caf` `P2-1`)

### `R21-P2-1`: `match_known_export_records_by_sequence` Accepted `bool` / Non-Positive Sequence Keys Before `_reconcile.py` Validation

#### 1. Invariant
Every public-bundle reconciliation entry point—including application helper adapters that map per-sequence candidate inputs—must validate strict positive `int` sequence keys (`type(seq) is int and seq >= 1`) before key coercion, lookup, or digest verification so boolean or non-positive keys fail closed with `BrainError(ErrorCode.INVALID_INPUT)` and match documented Round-20 invariants.

#### 2. Sibling Sweep
Checked [`match_known_export_records_by_sequence`](../../src/superbrain/application/_sp6_bundle_helpers.py#L376-L402), [`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`reconcile_subject_id`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py), [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L382-L426), [`test_sp6_review_round20_cd.py`](../../tests/domain/test_sp6_review_round20_cd.py#L181-L199), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), and [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md):
- Updated `match_known_export_records_by_sequence` (R21 line `190-200`; HEAD [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L333-L359)) to build `valid_by_seq` with explicit `if type(seq) is not int or seq < 1: raise BrainError(ErrorCode.INVALID_INPUT, "sequence key in known_candidates_by_sequence must be positive int")` before `_verify_candidate_digests` and `.get(...)` lookup (closing `{True: [cand]}` -> seq `1` boolean aliasing observed on `191a7d52:src`).
- Verified domain [`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py) already rejects non-positive/`bool` keys on both `known_records_by_sequence` and `unemitted_sequences`.
- Added strict negative tests across `(True, False, 0, -1, "1")` via BOTH `match_known_export_records_by_sequence` and `reconcile_public_bundle_history`, plus `unemitted_sequences` `(True, False, 0, -1)` through `reconcile_public_bundle_history` (`test_sp6_review_round20_cd.py:181-199`).
- Clarifies [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md) (`C-R20-P1-3 & C-R20-P1-4` Lens #3): strict positive-`int` sequence key enforcement now holds end-to-end across BOTH application helper mapping and domain reconciliation.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Sequence key validation runs deterministically before staging or policy state updates. |
| 2. Restore, rollback and migration rewind state | holds | Prevents `True`/`1` alias collisions during policy store cold-restore reconciliation. |
| 3. Old binaries, old data, version fences | fixed here | Rejects `bool`, `<= 0`, and `str` keys (`type(seq) is not int or seq < 1`) identically in helper and domain paths. |
| 4. Every path to the same invariant | fixed here | Direct `match_known_export_records_by_sequence`, app `reconcile_public_bundle_history`, and domain `reconcile_policy_exports` all enforce strict positive `int`. |
| 5. Concurrency, shutdown and cutoffs | holds | Validation fails before map construction with zero unbounded work. |
| 6. Authority, identity and scope | fixed here | Prevents boolean truthiness (`True == 1`) from binding candidate records to sequence `1` under `reconcile_subject_id`. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`int` and non-positive sequence keys raise `BrainError(ErrorCode.INVALID_INPUT)`. |
| 8. What actually left, and to whom | holds | Error message stays static without reflecting candidate payloads or secret identifiers. |
| 9. The world outside the daemon | not applicable | Pure in-memory reconciliation key validation. |
| 10. Evidence and oracles | fixed here | Proven RED on `191a7d52:src` (`PART 1A` `BEHAVIORAL_RED C3`, `PART 1C` `round20_cd.py:183`), green on `b43cdbf1`, and killed by `R21_P2_1_helpers_seq_key_strict_int` (`RC=1`, `4.86s`). |
| 11. The document agrees with itself | fixed here | Reconciles Round-20 Lens #3 claim with verified `_sp6_bundle_helpers.py:184-206` guard and test receipt. |

---

## Stream B Findings (`0f1f4caf` `P2-2`, `P2-3`)

### `R21-P2-2`: Unmasked `task_all_work_refs[tid]` Oracle for Non-`COMPLETE`-Only Cohorts Under `conflicting_task_outcomes`

#### 1. Invariant
When eligible in-window `WORK COMPLETE` observations on a `task_id` conflict on outcome, every `WORK` lesson cohort referencing that `task_id`—even a cohort whose only row on that `task_id` is non-`COMPLETE` (`PARTIAL`/`MISSING`) while its other tasks are clean—must receive `conflicting_task_outcomes` and forfeit `"nhân quả"`, while independent cohorts on other tasks stay unaffected.

#### 2. Sibling Sweep
Checked [`audit_batch_delivery_consistency`](../../src/superbrain/domain/measurement/holdout/_classify.py#L198-L286), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), and [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L233-L251):
- In Round-20 tests, `ref_b` on conflicting `t-c` also held a `COMPLETE` observation on `t-c`, leaving `_classify.py:229` (`task_all_work_refs[tid]`) unisolated against a mutation that restricted propagation strictly to `COMPLETE` rows on `tid`.
- Updated `test_r20_b_p1_inactive_chronology_dup_seq_and_work_partial_conflict` (`round20_ab.py:233-251`) to add `ref_c` (clean `t-c-ok` `COMPLETE` row + ONLY non-`COMPLETE` `PARTIAL` row on conflicting `t-c`) alongside clean independent `ref_d` on `t-other`, asserting per-evaluation `pipeline_has_valid_assignments`, `causal_claim_permitted`, `EvidenceLabel.CORRELATIONAL`, and `"conflicting_task_outcomes" in quality_checks[0].observed` for `(ref_a, ref_b, ref_c)` while `ref_d` remains valid.
- Confirmed isolated mutation `R21_P2_2_classify_task_all_work_refs` (`_classify.py:229`) fails cleanly on `ref_c` (`round20_ab.py:247`, `RC=1`, `4.58s`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Partial/missing outcome completeness keeps cohort ineligible for causal claims under task conflicts. |
| 2. Restore, rollback and migration rewind state | holds | Conflict flags isolate strictly by `task_id` and 4-tuple `LessonRef`. |
| 3. Old binaries, old data, version fences | holds | Existing fixtures and positive clean cohorts (`ref_d`) remain unaffected. |
| 4. Every path to the same invariant | holds | `_classify.py:229` propagates across `task_all_work_refs[tid]` regardless of completeness or denominator status. |
| 5. Concurrency, shutdown and cutoffs | holds | Single-pass deterministic conflict set propagation. |
| 6. Authority, identity and scope | holds | Independent cohorts (`ref_d` on `t-other`) never suffer false conflict contamination. |
| 7. Fail closed at limits and on the unknown | holds | Even non-`COMPLETE` `PARTIAL` observations on a conflicted `task_id` fail closed to `"tương quan"`. |
| 8. What actually left, and to whom | holds | Conflict violation attaches static code `"conflicting_task_outcomes"`. |
| 9. The world outside the daemon | not applicable | Pure domain batch consistency check. |
| 10. Evidence and oracles | fixed here | Isolated `ref_c` oracle in `round20_ab.py:234-251`; killed by `R21_P2_2_classify_task_all_work_refs` (`RC=1`, `4.58s`). |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` and Round-20 §5.2 Lens #4 documentation. |

---

### `R21-P2-3`: Option (ii) Split-Sequence Same-`delivery_id`, Direct `deterministic_unit_float`, and 2-Delivery `HOLDOUT` Merge Coverage + Doc Alignment

#### 1. Invariant
Every `delivery_sequence` consistency invariant, helper boundary check (`deterministic_unit_float` strict `int`), and order-independent trial merge rule (`HOLDOUT` `delivered=any(...)`) documented in fix notes must be backed by direct isolated tests and mutation kills rather than inferred solely from adjacent caller tests.

#### 2. Sibling Sweep
Checked [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L93-L95) / [`_classify.py#L191`](../../src/superbrain/domain/measurement/holdout/_classify.py#L191), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py#L40-L42), [`test_sp6_review_round20_ab.py#L220-L231`](../../tests/domain/test_sp6_review_round20_ab.py#L220-L231) / [`#L331-L349`](../../tests/domain/test_sp6_review_round20_ab.py#L331-L349), and [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md):
- Added Option (ii) same-`delivery_id` split-sequence `(1, 2)` and `(1, None)` negative tests plus matching `(1, 1)` positive twin (`round20_ab.py:220-231`), verifying per-evaluation `not pipeline_has_valid_assignments` and `"inconsistent_task_assignment" in quality_checks[0].observed`. Closes the documentation inaccuracy in [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md) (`B1-R20-P1-1` Lens #10).
- Added direct `deterministic_unit_float` strict-`int` test (`round20_ab.py:331-336`) rejecting `(True, False, 1.5, "3")` with `BrainError(ErrorCode.INVALID_INPUT)` and verifying `[0.0, 1.0)` on integer `7`.
- Added 2-delivery `HOLDOUT` `(delivered=False vs True, ExposureEvidence.UNKNOWN)` permutation merge test (`round20_ab.py:338-349`), asserting `holdout_leakage_count == 1`, `not causal_claim_permitted`, and `"holdout_contamination" in failed_gate_codes` regardless of row order.
- Added isolated mutations `R21_P2_3a_classify_deliv_envelope_seq` (`RC=1`, `4.39s`), `R21_P2_3b_simulator_unit_float_strict_int` (`RC=1`, `4.42s`), and `R21_P2_3c_classify_merged_delivered_any` (`RC=1`, `5.12s`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Duplicate-delivery merge preserves highest risk (`HOLDOUT` `delivered=True`) regardless of row arrival order. |
| 2. Restore, rollback and migration rewind state | holds | Option (ii) `delivery_id` binds `delivery_sequence` deterministically across lessons on the same task. |
| 3. Old binaries, old data, version fences | holds | Legacy `delivery_sequence=None` vs integer mismatch on same `delivery_id` fails closed. |
| 4. Every path to the same invariant | fixed here | Tests Option (ii) same-`delivery_id` envelope mismatch (`_classify.py:191`) directly alongside distinct-`delivery_id` duplicate sequence. |
| 5. Concurrency, shutdown and cutoffs | holds | Merge output is invariant across input permutations (`(h_false, h_true)` vs `(h_true, h_false)`). |
| 6. Authority, identity and scope | holds | `delivery_id` binds uniformly to `(task_id, seed, policy_version, policy_mode, prepare_task_mode, delivery_sequence)`. |
| 7. Fail closed at limits and on the unknown | fixed here | Direct `deterministic_unit_float` rejects `bool`/`float`/`str`; `HOLDOUT` `delivered=True` with `ExposureEvidence.UNKNOWN` counts leakage `1`. |
| 8. What actually left, and to whom | holds | Any `delivered=True` on a `HOLDOUT` task flags `holdout_contamination`. |
| 9. The world outside the daemon | not applicable | Pure domain helper, merge, and batch evaluator checks. |
| 10. Evidence and oracles | fixed here | Positive + negative twins in `round20_ab.py:220-231,331-349`; killed by `R21_P2_3a` (`4.39s`), `R21_P2_3b` (`4.42s`), and `R21_P2_3c` (`5.12s`). |
| 11. The document agrees with itself | fixed here | Aligns test suite directly with Round-20 `B1-R20-P1-1` Lens #10 and Ledger §5.2 Lens #4/#7/#10 claims. |

---

## Verification, Pre-Fix RED & Mutation Receipts (`COMMIT1_R21_SHA = b43cdbf1677ad759a5086db2c42558d697156e04`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3 | ruff 0.17.3 | mypy 2.4.1 | pytest 9.2.0 | import-linter 2.15`
- **Pinned Design Document & Fixture Blob SHAs (`git hash-object`):**
  - `docs/design/sp6-change-proposal-oracle.md`: `e3170322df6e5537637d25b886b833be0abfd25e` (`111` lines)
  - `docs/design/sp6-holdout-design.md`: `57494c0c98944b1bef2afd84095685ca9b59338d` (`118` lines)
  - `docs/design/sp6-metrics-report-oracle.md`: `75d370d1b249f9d96e5ecc948ad432dcff8f7613` (`831` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `3ae7da9aedf8f8534cd2c26088684b56f7ea993c` (`182` lines)
  - `docs/reviews/2026-12-06-sp6-round20-fix-notes.md`: `08511928960fdd79de7c4769540d3f9dea8f3ac5` (`447` lines)
  - `12` JSON fixture `git hash-object` SHAs (`b43cdbf1` == `63b56f24`): `a085d5ab6d75d2d6aff13b12ce1732713ae56a94` (`causal_gates`), `b0cc05ec0197070a2e9ca5c93bf6e815b2156d75` (`edge_invariants`), `425535e772d339bf9f295e7f588059d817b9fa5a` (`option_comparison`), `361a8b9b29540de69005970ecd6c02e6aed114a4` (`funnel`), `5af98315d60a8f342fd6e518aab8c9b044b1d1da` (`jev_cost`), `95ae1fdfee029ddfd625f8cf057a9f46b629823f` (`local_file`), `9f8551aeada0a3e8faf21652f307a8801997601e` (`passive`), `ef6423f79931b0a46fa155df737e884ae1538c91` (`drift_and_q25`), `c7f1b3e756c9290c43702dfd8f46a5cf0b244d8f` (`eligibility_matrix`), `5c94e3435a1f7441b110b0c678724df06d366107` (`valid_and_evidence`), `9c56f021fb1dbd2fa04bb124924e78fdb53feb18` (`manifest_and_rights`), `c0032f3824337ab49cbcb2420b8277eefb6b9a42` (`revocation_crash`).
- **`PRE_FIX_RED` Receipts (`$TEMP/sp6_r21_mut_work/`, zero repo edits):**
  - `PART 1A` (`ac4717d:src` `A1,B1,B2,C1,C2,D1` + `191a7d52:src` `C3` `{True: [cand]} -> keys=[1]`): `RC_AC4717D: 0`, `RC_191A7D52: 0`.
  - `PART 1B` (`ac4717d:src` on `round20_ab.py` + `round20_cd.py`): **exit=1 (`3.88s`), `11 failed in 0.47s`**.
  - `PART 1C` (`191a7d52:src` on `round20_ab.py` + `round20_cd.py`): **exit=1 (`4.23s`), `1 failed, 10 passed in 0.75s`** (`test_r20_c_p1_3_4...` at `round20_cd.py:183` `Failed: DID NOT RAISE BrainError` for `P2-1`).
- **`27/27` Isolated Single-Guard Mutations on `b43cdbf1:src` (`$TEMP/sp6_r21_mut_work/mut_<ID>/src`, `survived=[]`):**
  - Prior `22`: `M1` (`exporter.py:445`, `4.45s`), `M8` (`calculator.py:249,340`, `4.44s`), `M9` (`_sp6_bundle_privacy.py:188`, `12.27s`), `R20_A1` (`3.74s`), `R20_A2` (`4.36s`), `R20_A3` (`4.60s`), `R20_B1` (`4.08s`), `R20_B2` (`4.07s`), `R20_B3` (`4.02s`), `R20_B4a` (`5.04s`), `R20_B4b` (`4.35s`), `R20_B5` (`3.59s`), `R20_B6` (`4.62s`), `R20_C1` (`4.37s`), `R20_C2` (`4.16s`), `R20_C3` (`3.71s`), `R20_C4` (`3.75s`), `R20_C5` (`3.79s`), `R20_C6` (`3.96s`), `R20_D1` (`3.68s`), `R20_D2` (`4.51s`), `R20_D3` (`4.43s`) — all `RC=1`.
  - New `5` (`R21_P2_*`): `R21_P2_1_helpers_seq_key_strict_int` (`_sp6_bundle_helpers.py:193`, `round20_cd.py`, `RC=1`, `4.86s`), `R21_P2_2_classify_task_all_work_refs` (`_classify.py:229`, `round20_ab.py`, `RC=1`, `4.58s`), `R21_P2_3a_classify_deliv_envelope_seq` (`_classify.py:191`, `round20_ab.py`, `RC=1`, `4.39s`), `R21_P2_3b_simulator_unit_float_strict_int` (`simulator.py:40`, `round20_ab.py`, `RC=1`, `4.42s`), `R21_P2_3c_classify_merged_delivered_any` (`_classify.py:94`, `round20_ab.py`, `RC=1`, `5.12s`).
- **Commit R21-1 (`b43cdbf1677ad759a5086db2c42558d697156e04`) 4-Gate Check (`OVER500=[]`, `INIT_ABSENT=True`, `FORBIDDEN_DIFF=''`):**
  - `uv run --locked ruff check ...`: `rc=0` (`All checks passed!`)
  - `uv run --locked lint-imports`: `rc=0` (`Contracts: 2 kept, 0 broken`; `Analyzed 211 files, 1327 dependencies`)
  - `uv run --locked mypy ...`: `rc=0` (`Success: no issues found in 30 source files`)
  - `uv run --locked pytest -q tests/architecture/test_imports.py <17 test_sp6_*.py>`: `rc=0` (**`114 passed, 11 warnings in 25.90s`**; `0` SP6 warnings)
- **Post-Commit-2 Re-Gate:** Re-verified cleanly after `docs/` commit (`git diff b43cdbf1677ad759a5086db2c42558d697156e04..HEAD -- src/ tests/` empty).
