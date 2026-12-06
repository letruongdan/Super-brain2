# SP6 Parallel Work — Round-17 (`research` Subagent) Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Audited Baseline vs Fix Commit:** Round-17 independent `research` subagent (`a04ce149`) audited Round-16 snapshot `ae900e16b4c75c4962ed75da708a68f87f16eec4` (`ae900e16`, Code Commit 1 `11f12d82`, Docs Commit 2 `ae900e16`) and closed 8 of 11 Round-16 items while reporting **3 `P2` findings + 1 minor `Lens #11` phrasing nuance**. All code and test fixes landed in Commit 1 `a1b96260911389e00f2c053e8679dca0626efec4` (`a1b9626`), followed by documentation/ledger synchronization in Commit 2 (docs-only, `git diff a1b96260..HEAD -- src/ tests/` empty).
- **Remediated Artifacts:** [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) (`499` lines), [`models.py`](../../src/superbrain/domain/measurement/holdout/models.py) (`487` lines), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py) (`497` lines), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (`490` lines), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (`479` lines), [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) (`499` lines, `11` tests), these Round-17 notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`all 39 SP6 .py files <= 500 lines`).

---

## Finding Fixes (Round-17 Independent `research` Subagent)

### `R17-P2-1`: Unbound / Unnominated `ObservedSkillUseRecord` & `mode="discover"` Redactions Bypassed `redacted_by_task` (`Lens #8` / `Lens #4`)

#### 1. Invariant
A skill redacted on any delivery of a task—whether `work` or `discover`—must never materialize usage slices or local match counts from observations that are not validly bound to a non-redacted work nomination on that delivery.

#### 2. Sibling Sweep
Checked [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py) across `all_d`, `work_d`, `send_receipts` (`DELIVERY` and `EXPLICIT`), `read_acks`, `agent_claims`, `observed_skill_uses`, and `skill_patches`. Populated `redacted_by_task` from **`all_d.values()`** (including `mode="discover"` deliveries), extracted one shared `_is_nom_bound` helper reused across `send_receipts`, `agent_claims`, and `observed_skill_uses`, and gated `observed_skill_uses` so any observation that is either `local_only_without_delivery=True` or not validly bound via `_is_nom_bound` checks `_is_redacted(obs.skill_ref.skill_id, obs.task_id, None)` before `local_match`, routing redacted/unbound records to `unverified_observed_count`. Tested all 3 adjacent variants (`local_only_without_delivery=True` with sibling `delivery_id`, unnominated/missing/cross-task `delivery_id` with `local_only_without_delivery=False`, and `mode="discover"` redaction paired with unbound `EXPLICIT`/claim/obs/patch + positive unredacted twin) in [`test_r17_p2_1_redacted_task_blocks_unnominated_local_obs_and_discover_redactions`](../../tests/domain/test_sp6_review_round16.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure deterministic metrics aggregation over recorded inputs. |
| 2. Restore, rollback and migration rewind state | holds | Valid cross-task `revision_epoch=1` slice remains isolated while sibling-task/unbound redacted entries are suppressed. |
| 3. Old binaries, old data, version fences | not applicable | Preserves all existing metrics input/output DTO fields. |
| 4. Every path to the same invariant | fixed here | Reused shared `_is_nom_bound` across `send_receipts`, `agent_claims`, and `observed_skill_uses`, and unified `work` + `discover` redaction pooling in `all_d`. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear pass with `calculator.py` tightened to `499 <= 500` lines. |
| 6. Authority, identity and scope | fixed here | Prevents an unnominated or `local_only_without_delivery=True` observation carrying a non-redacted sibling `delivery_id` from bypassing task redaction. |
| 7. Fail closed at limits and on the unknown | fixed here | Task-redacted unnominated/local observations and `discover`-redacted unbound events fail closed into `unverified_observed_count` / `invalid_send_receipt_count`. |
| 8. What actually left, and to whom | fixed here | Zero redacted `skill_id` slices or local digest matches appear in `skill_slices`, `query_skill_usage`, or JSON while unredacted local matches still increment `1` cleanly. |
| 9. The world outside the daemon | holds | Non-redacted local digest matches without MCP delivery stay segregated from `observed` in `unattributed_local_digest_match_count`. |
| 10. Evidence and oracles | fixed here | Observed `11f12d82:src` RED failure (`'sk-disc'` leaked) and verified all 3 variant families + positive twin GREEN in `a1b9626`. |
| 11. The document agrees with itself | holds | Matches Stream A redaction privacy rules and `sp6-handover-ledger.md` §5.2 Lens #8. |

---

### `R17-P2-2`: Mid-Task Inactive Irreversibility & Universal Same-`delivery_id` Cross-Bucket Conflict Checks (`Lens #4`)

#### 1. Invariant
Mid-task deactivation from a randomized arm to `INELIGIBLE_INACTIVE` must remain irreversible for the rest of the task, and any single `(lesson_ref, delivery_id)` carrying observations from multiple assignment buckets must invalidate pipeline integrity even when no randomized row exists for that task.

#### 2. Sibling Sweep
Checked [`HoldoutSimulator._finalize_work_record`](../../src/superbrain/domain/measurement/holdout/simulator.py) (both Option (i) and Option (ii)) and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Added sticky `self._task_inconsistent_refs` in `HoldoutSimulator` and replaced `prior_arms.setdefault(a.ref, a.arm)` with `prior_arms[a.ref] = a.arm` so `SHOW/HOLDOUT -> INELIGIBLE_INACTIVE -> INELIGIBLE_INACTIVE` stays `consistent=True` (`D-H3`) while `SHOW/HOLDOUT -> INELIGIBLE_INACTIVE -> SHOW/HOLDOUT` and `SHOW -> EXCLUDED -> SHOW` fail closed (`consistent=False`) across all subsequent task deliveries. In `evaluate_holdout_batch`, replaced randomized-only `rand_deliv_ids`/`inactive_rows` checks with universal `deliv_buckets[(lesson_ref, delivery_id)]`, `deliv_holdout`, and `deliv_delivered` tracking so any multi-bucket conflict on a `(lesson_ref, delivery_id)` (`INACTIVE` vs `non_focal`/`excluded`/`skill`/`discover` or distinct non-randomized buckets, standalone or paired with 60 valid randomized tasks) emits `"inconsistent_task_assignment"` (and `"holdout_item_delivered"` if delivered on `HOLDOUT`) while disjoint `delivery_id`s (`da` non-focal + `db` `discover`) stay valid ([`test_r17_p2_2_simulator_inactive_irreversible_and_evaluator_non_rand_delivery_conflicts`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Consistent transition & bucket checks are order-independent across log replay/duplicates. |
| 2. Restore, rollback and migration rewind state | holds | Keys all delivery and task transition maps by restore-safe 4-tuple `LessonRef`. |
| 3. Old binaries, old data, version fences | holds | Preserves existing DTO schemas and lawful `D-H3` mid-task deactivation compatibility. |
| 4. Every path to the same invariant | fixed here | Enforced irreversible deactivation in Option (i) & (ii) simulator and universal same-`delivery_id` bucket conflict detection across all 6 buckets in `evaluate_holdout_batch`. |
| 5. Concurrency, shutdown and cutoffs | holds | `simulator.py` (`497`) and `evaluator.py` (`490`) remain `<= 500` lines and permutation-invariant. |
| 6. Authority, identity and scope | holds | Blocks eligibility resurrection and contradictory delivery assignments within any checkout context. |
| 7. Fail closed at limits and on the unknown | fixed here | Even a valid 60-task causal batch downgrades to `"tương quan"` / `"inconsistent_task_assignment"` when any `(lesson_ref, delivery_id)` mixes buckets. |
| 8. What actually left, and to whom | holds | Mixed `HOLDOUT` + delivered conflict on the same `(lesson_ref, delivery_id)` also emits `"holdout_item_delivered"`. |
| 9. The world outside the daemon | not applicable | Pure in-memory simulator & batch evaluator. |
| 10. Evidence and oracles | fixed here | Observed `11f12d82:src` RED (`d3` reactivation `consistent=True`) and verified 3-delivery sequences + all 4 non-randomized bucket pairs + positive twin GREEN in `a1b9626`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` `D-H3` & pipeline validity rules. |

---

### `R17-P2-3`: Domain `IttEstimate` & Sibling `.to_dict()` Float Truncation Collapse (`Lens #4` / `Lens #7`)

#### 1. Invariant
Every domain and application `.to_dict()` / `.to_json()` serialization of causal p-values, confidence intervals, exposure rates, and secondary diagnostics must preserve exact boundary precision without 6-decimal rounding collapse.

#### 2. Sibling Sweep
Searched `_RoundedDictMixin` and `_round_opt` across `src/` and `tests/`; switched [`ExposureSubgroupStats`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`SupplementaryExposureAnalysis`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`IttEstimate`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`SecondaryDiagnostics`](../../src/superbrain/domain/measurement/holdout/evaluator.py) from `_RoundedDictMixin` to `_DictMixin`, removed unused `_RoundedDictMixin` from [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py), and removed `_round_opt` / `round(..., 6)` from `HoldoutIttSummaryDto`, `ExposureTierDto`, `HoldoutExposureSummaryDto`, and `SecondaryDiagnosticsDto` in [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) so domain `.to_dict()` and application DTO `.to_dict()` / `.to_json()` match 1:1 at `0.0500001`, `1e-7`, and `-1e-7` ([`test_r17_p2_3_domain_and_dto_to_dict_preserve_decision_boundary_precision`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure dict/JSON serialization projection. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | holds | Preserves identical JSON keys and numeric types across domain and application serializers. |
| 4. Every path to the same invariant | fixed here | Unified domain `.to_dict()` and application DTO `.to_dict()` / `.to_json()` unrounded float output across ITT, exposure, and secondary diagnostics. |
| 5. Concurrency, shutdown and cutoffs | holds | `evaluator.py` (`490`), `holdout/models.py` (`487`), and `sp6_holdout_report.py` (`479`) stay well under `500` lines. |
| 6. Authority, identity and scope | not applicable | Numeric precision formatting only. |
| 7. Fail closed at limits and on the unknown | fixed here | Prevents `0.0500001 -> 0.05` and `1e-7 -> 0.0` rounding distortion across both domain and application dictionaries. |
| 8. What actually left, and to whom | holds | Downstream callers inspecting domain `.to_dict()` or DTO JSON never misread rejected `0.0500001` or `1e-7` leakage as exact `0.05` / `0.0`. |
| 9. The world outside the daemon | not applicable | Pure in-memory JSON encoding. |
| 10. Evidence and oracles | fixed here | Observed `11f12d82:src` RED (`0.05 == 0.0500001` failed) and verified domain vs DTO `.to_dict()` equality across `itt`, `exposure`, and `secondary_diagnostics` in `a1b9626`. |
| 11. The document agrees with itself | holds | Synchronized in Ledger §5.1 (`Stream A <-> Stream B Bridge`) and §5.2 Lens #7. |

---

### `R17-Doc-Nuance`: Stream C `blocking_for_real_api` & Stream D `title` vs Design-Table Phrasing (`Lens #11`)

#### 1. Invariant
Cross-stream decision parity documentation must distinguish literal field equality (`decision_id`, Stream B/C `status`, Stream D `deadline`) from formatting conversions (`bool` vs `Yes`/`No (...)`) and summarized doc table text.

#### 2. Sibling Sweep
Reviewed [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) `L101-106`, [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §7.2, and [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) §4. Clarified Ledger `L104-105` so Stream C notes `blocking_for_real_api` boolean semantics map cleanly to §7.2 `Yes` / `No (confirm)` / `No (packaging)` (only DTO & JSON hold literal `bool` while §7.2 uses human labels) and Stream D notes DTO/JSON/matrix `title` aligns semantically with §4 summarized `Decision` prose rather than verbatim string equality.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Ledger wording clarification only. |
| 2. Restore, rollback and migration rewind state | not applicable | No state changed. |
| 3. Old binaries, old data, version fences | not applicable | No schema changed. |
| 4. Every path to the same invariant | holds | Consistent across Ledger §2 intro (`L104-105`) and §5.1 (`L241`). |
| 5. Concurrency, shutdown and cutoffs | not applicable | Documentation refinement only. |
| 6. Authority, identity and scope | not applicable | No permission change. |
| 7. Fail closed at limits and on the unknown | not applicable | Policy table wording only. |
| 8. What actually left, and to whom | not applicable | Portable Markdown doc update. |
| 9. The world outside the daemon | not applicable | Repository design docs only. |
| 10. Evidence and oracles | holds | Verified directly against `sp6-public-bundle-revocation.md` §7.2 and `sp6-change-proposal-oracle.md` §4. |
| 11. The document agrees with itself | fixed here | Removed overbroad verbatim implication on Stream C `blocking_for_real_api` and Stream D `title` in Ledger §2. |

---

## Oracle Update Ledger

- **Zero pre-existing oracle assertions modified:** [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), and [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py) required **zero** changes after removing `_RoundedDictMixin` and `_round_opt`. All Round-17 regression suites (`test_r17_p2_1`, `test_r17_p2_2`, `test_r17_p2_3`) were added to [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) (`499` lines, `11` total tests).

---

## Verification & Mutation Receipts (`CODE_SHA = a1b96260911389e00f2c053e8679dca0626efec4`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Pre-fix RED (`git archive 11f12d82:src` vs `a1b9626:tests/domain/test_sp6_review_round16.py` + `a1b9626:tests/fixtures/sp6`, executed via scratch harness with zero repo edits):**
  - `uv run --locked pytest -q <staged_11f12d82_src>/tests/domain/test_sp6_review_round16.py -k test_r17_` -> **`3 failed, 8 deselected in 0.99s`** (`4.33s` wrapper; `test_r17_p2_1` leaked `'sk-disc'` at `L407`, `test_r17_p2_2` returned `consistent=True` on `d3` reactivation at `L424`, `test_r17_p2_3` truncated `0.0500001 -> 0.05` at `L492`).
- **Post-Commit `a1b96260911389e00f2c053e8679dca0626efec4` Gates (also verified identically on clean Commit 2 docs; `git diff a1b96260..HEAD -- src/ tests/` empty):**
  - `uv run --locked ruff check --no-cache src tests scripts`: `rc=0`, `0.55s` (`All checks passed!`)
  - `uv run --locked lint-imports --no-cache`: `rc=0`, `0.96s` (`Contracts: 2 kept, 0 broken`; `Analyzed 208 files, 1308 dependencies`)
  - `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r18_c1_mypy`: `rc=0`, `21.6s` (`Success: no issues found in 470 source files`)
  - `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r18_c1_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py tests/domain/test_sp6_review_round16.py`: `rc=0`, `27.05s` wrapper (**`92 passed, 11 warnings in 25.44s`**; `0` SP6 warnings).
