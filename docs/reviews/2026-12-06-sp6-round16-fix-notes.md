# SP6 Parallel Work — Round-16 (Codex `[AB]` & Subagent) Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Audited Baseline vs Fix Commit:** Round-16 independent reviews (`research` subagent `eea3e68e` and Codex CLI `[AB]`) audited Round-15 candidate `f3b8501ceee5e6a5d3621a1c618be06b914d3f30` (`f3b8501c`, code `8fa25533`). All Round-16 code, fixture, and regression-test remediations landed in Commit 1 `11f12d824e31d8e4a5c4e550614987df42fa62d2` (`11f12d82`), followed by documentation/ledger synchronization in Commit 2 (docs-only, `git diff 11f12d82..HEAD -- src/ tests/` empty). *(Note: Codex CLI `[CD]` hit the Codex usage quota limit until 21:26 +07:00 after trimming bundle size under 1 MiB; updated `< 950 KB` `[AB]` and `[CD]` bundles were generated at Commit 2 for follow-up review.)*
- **Remediated Artifacts:** [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) (`500` lines), [`models.py`](../../src/superbrain/domain/measurement/holdout/models.py) (`492` lines), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py) (`496` lines), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (`485` lines), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (`483` lines), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) (`352` lines, `8` tests), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (`833` lines), [`2026-12-06-sp6-round14-fix-notes.md`](2026-12-06-sp6-round14-fix-notes.md), [`2026-12-06-sp6-round15-fix-notes.md`](2026-12-06-sp6-round15-fix-notes.md), these Round-16 notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`all 39 SP6 .py files <= 500 lines`).

---

## Finding Fixes (Round-16 Codex `[AB]` + Subagent)

### `AB-R16-P1-1`: Per-Delivery Redaction Lost Sibling Delivery Evidence & Missed `skill_patches.target_ref` (`Lens #8`)

#### 1. Invariant
Redaction applied to a specific delivery must isolate suppression to records bound to that delivery while still blocking unbound task-level records, redacted `target_ref` patches, and same-`task_id` redacted skill projections.

#### 2. Sibling Sweep
Audited [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) across nominations, `send_receipts`, `read_acks`, `agent_claims`, `observed_skill_uses`, and `skill_patches`. Scoped delivery-bound receipts, claims, and observations strictly via `redacted_by_delivery` (`_is_redacted`), restricted `redacted_by_task` exclusively to unbound (`delivery_id is None` / `ReadMode.EXPLICIT`) records, added `valid_nom_task_refs`, and filtered `skill_patches` on both `base_ref` and `target_ref`. Verified in both delivery orders (`(d1, d2)` and `(d2, d1)`), shared `skill_id` across `revision_epoch=0` vs `revision_epoch=1`, explicit/unbound `delivery_id=None`, `read_acks`, and `target_ref`-redacted patches in [`test_r16_p1_1_per_delivery_redaction_preserves_sibling_delivery_and_checks_patch_target`](../../tests/domain/test_sp6_review_round16.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure in-memory funnel/slice computation over recorded events. |
| 2. Restore, rollback and migration rewind state | holds | Same `skill_id` across `revision_epoch=0` (valid on `d1`) and `revision_epoch=1` (unbound redacted via `d2` on same `task_id`) stays isolated without cross-epoch bleed. |
| 3. Old binaries, old data, version fences | not applicable | Preserves existing DTO schemas and optional `delivery_id` fields. |
| 4. Every path to the same invariant | fixed here | Aligned redaction scope uniformly across nominations, `send_receipts` (`DELIVERY`/`EXPLICIT`), `read_acks`, `agent_claims`, `observed_skill_uses`, and `skill_patches` (`base_ref` + `target_ref`). |
| 5. Concurrency, shutdown and cutoffs | holds | Deterministic O(events) pass; `calculator.py` stayed `500 <= 500` lines and tests cover both input orders. |
| 6. Authority, identity and scope | holds | Delivery-bound records honor the originating delivery's redaction scope; unbound (`None`/`EXPLICIT`) records fail closed on `redacted_by_task`. |
| 7. Fail closed at limits and on the unknown | holds | Unbound records on a task with any redacted matching `skill_id` and patches touching a redacted `target_ref` both fail closed. |
| 8. What actually left, and to whom | fixed here | Valid `d1` delivery evidence (`selected`, `served`, `read_ack`, `agent_claimed`, `observed`) is preserved when sibling `d2` redacts the same `skill_id`, while redacted/unbound items never enter `skill_slices` or `query_skill_usage`. |
| 9. The world outside the daemon | holds | Unattributed local matches remain segregated from `observed` and gated identically. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED `(1, 0, 0, 0, 0) == (1, 1, 1, 1, 1)` on `test_r16_p1_1`; `11f12d82` passes across both orders and `target_ref` negative checks. |
| 11. The document agrees with itself | holds | Aligns with Stream A per-delivery redaction & count-only rules. |

---

### `AB-R16-P1-2`: Inactive Exposure Leaked Into `SHOW` Coverage and Was Dropped When Inactive-Only (`Lens #8`)

#### 1. Invariant
Exposure evidence on an `INELIGIBLE_INACTIVE` observation must be recorded as holdout leakage for that `(lesson_ref, task_id)` unit without contaminating randomized `SHOW` exposure coverage or inflating ITT counts, including when no randomized observation exists for that lesson or task.

#### 2. Sibling Sweep
Checked [`classify_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py) and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Removed merging of `inactive_rows` exposure onto randomized `SHOW` `merged` rows, introduced deduplicated `inactive_leak_tasks` per `(lesson_ref, task_id)`, included `inactive_leak_tasks` keys in `evaluated_refs` so inactive-only lessons/tasks still produce evaluation leakage diagnostics (`"inactive_lesson_exposure_recorded"`, `"holdout_contamination"`, exact per-task `holdout_leakage_count`) while clean `ExposureEvidence.UNKNOWN` inactive-only rows remain excluded, and guarded against bogus empty-trial Propensity/Policy checks when `trials == []` ([`test_r16_p1_2_inactive_exposure_leakage_isolated_from_show_and_inactive_only`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure post-hoc batch evaluator over recorded observations. |
| 2. Restore, rollback and migration rewind state | holds | `inactive_leak_tasks` and `evaluated_refs` key by full 4-tuple `LessonRef` with `revision_epoch`. |
| 3. Old binaries, old data, version fences | not applicable | Uses existing `LessonHoldoutEvaluation` DTO fields. |
| 4. Every path to the same invariant | fixed here | Handled inactive-only (`READ_ACK`/`SERVED_ONLY`), clean `UNKNOWN` twin, inactive next to another randomized task, `SHOW + UNKNOWN` sibling protection, and duplicate inactive rows on the same `(lesson_ref, task_id)`. |
| 5. Concurrency, shutdown and cutoffs | holds | Order-independent deduplicated `(lesson_ref, task_id)` accounting; `evaluator.py` is `485 <= 500` lines. |
| 6. Authority, identity and scope | fixed here | Inactive exposures never enter randomized ITT denominators (`show_n`, `holdout_n`) or inflate `SHOW` `read_ack` coverage. |
| 7. Fail closed at limits and on the unknown | fixed here | Both `READ_ACK` and `SERVED_ONLY` on `INELIGIBLE_INACTIVE` trigger `"inactive_lesson_exposure_recorded"` and `"holdout_contamination"`; `UNKNOWN` stays clean. |
| 8. What actually left, and to whom | fixed here | Preserves inactive leakage counts separately from `SHOW` exposure metrics, even on inactive-only tasks/lessons. |
| 9. The world outside the daemon | not applicable | Pure domain batch evaluator. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED `assert len(ev_only.evaluations) == 1` (`0 == 1`); `11f12d82` verifies all positive/negative twins in `test_r16_p1_2`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` §2 leakage and ITT denominator rules. |

---

### `AB-R16-P1-3`: Evaluator Ignored `INACTIVE -> SHOW/HOLDOUT` Inconsistency & Same-Delivery Mixed Statuses (`Lens #4`)

#### 1. Invariant
Both simulator and batch evaluator must reject inconsistent multi-delivery or same-delivery transitions involving `INELIGIBLE_INACTIVE` and randomized arms before permitting any causal claim.

#### 2. Sibling Sweep
Audited [`HoldoutTrialObservation`](../../src/superbrain/domain/measurement/holdout/models.py) (`consistent_with_prior_task_delivery: bool = True`), [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py) (forwarding `consistent_with_prior_task_delivery` on simulated records), and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Added `inconsistent_refs` detection covering `consistent_with_prior_task_delivery=False` on any observation, order-independent cross-delivery conflicts where a randomized observation coexists on `(lesson_ref, task_id)` with an `INELIGIBLE_INACTIVE` row marked `consistent_with_prior_task_delivery=False` (preserving lawful `D-H3` mid-task deactivation where `consistent_with_prior_task_delivery=True` and `delivered=False`), and same-`delivery_id` randomized vs inactive conflicts (`inconsistent_task_assignment`), tested across forward/reversed permutations, Option (i)/Option (ii), replay, and same-delivery conflict in [`test_r16_p1_3_evaluator_catches_inconsistent_inactive_to_active_and_same_delivery_conflict`](../../tests/domain/test_sp6_review_round16.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Same-`delivery_id` or task-level inconsistency invalidates the batch deterministically regardless of arrival order. |
| 2. Restore, rollback and migration rewind state | holds | Keyed per restore-safe `LessonRef` and `(lesson_ref, task_id)`. |
| 3. Old binaries, old data, version fences | holds | `consistent_with_prior_task_delivery: bool = True` preserves backward compatibility with existing observation constructors while rejecting conflicting same-`delivery_id` and flagged records. |
| 4. Every path to the same invariant | fixed here | Enforced parity across `HoldoutSimulator` (Option (i)/(ii), replay) -> `HoldoutTrialObservation` -> `evaluate_holdout_batch` for both forward/reversed row permutations and same-`delivery_id` conflicts while preserving lawful `D-H3` twin. |
| 5. Concurrency, shutdown and cutoffs | holds | Permutation-invariant set checks across `(lesson_ref, task_id)` and `delivery_id`. |
| 6. Authority, identity and scope | holds | Prevents mid-task eligibility resurrection from inheriting a clean randomized cohort. |
| 7. Fail closed at limits and on the unknown | fixed here | Any `"inconsistent_task_assignment"` violation forces `pipeline_has_valid_assignments=False` and `"tương quan"`. |
| 8. What actually left, and to whom | holds | Lawful `D-H3` deactivation (`delivered=False`, `UNKNOWN`, `consistent_with_prior_task_delivery=True`) remains allowed; illegal transitions fail pipeline integrity. |
| 9. The world outside the daemon | not applicable | Pure domain simulator & evaluator. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED (`TypeError` / unchecked inconsistent `INACTIVE -> SHOW`); `11f12d82` verifies both permutations, replay, Option (i)/(ii), same-`delivery_id` conflict, and lawful `D-H3` twin. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` §2 multi-delivery consistency & `D-H3`. |

---

### `AB-R16-P1-4`: `DISCOVER` Bypassed Established Task Context Check & Served Inactive Handoffs (`Lens #6`)

#### 1. Invariant
Every delivery mode—including `PrepareTaskMode.DISCOVER`—must validate established `(principal_id, repo_id, checkout_id)` task context before admitting or marking handoff candidates delivered, and must only mark `LessonLifecycleState.ACTIVE` handoffs delivered.

#### 2. Sibling Sweep
Checked [`HoldoutSimulator.assign_delivery`](../../src/superbrain/domain/measurement/holdout/simulator.py) and [`_discover_record`](../../src/superbrain/domain/measurement/holdout/simulator.py) alongside `WORK` context checks (`AB-P1-2`). Moved the `(principal_id, repo_id, checkout_id)` check (`BrainError(ErrorCode.IDENTITY_MISMATCH)`) ahead of the `PrepareTaskMode.DISCOVER` branch so cross-principal/repo/checkout `DISCOVER` calls on an existing task fail closed before reading or returning handoff records, while first-call `DISCOVER` binds task context cleanly; gated `_discover_record` `delivered` strictly on `c.lifecycle_state is LessonLifecycleState.ACTIVE` ([`test_r16_p1_4_discover_checks_task_context_and_inactive_handoff`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Task context verification precedes handoff record emission on `DISCOVER` as well as `WORK`. |
| 2. Restore, rollback and migration rewind state | holds | Task context tracks `(principal_id, repo_id, checkout_id)` immutably per `task_id`. |
| 3. Old binaries, old data, version fences | not applicable | No wire or schema changes. |
| 4. Every path to the same invariant | fixed here | Unified task-context guard before `WORK` and `DISCOVER` branches in `assign_delivery`. |
| 5. Concurrency, shutdown and cutoffs | holds | Mismatched `DISCOVER` raises before mutating `_task_context` or `WORK` delivery state. |
| 6. Authority, identity and scope | fixed here | Rejects cross-principal, cross-repo, and cross-checkout `DISCOVER` probes with `IDENTITY_MISMATCH`. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`ACTIVE` handoff candidates in `_discover_record` emit `delivered=False` rather than `delivered=True`. |
| 8. What actually left, and to whom | fixed here | Mismatched checkout/repo/principal receives zero handoff payload; inactive handoff is never marked delivered. |
| 9. The world outside the daemon | not applicable | In-memory simulator oracle (real M3 host adapter noted in Ledger §3.2). |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED (`DID NOT RAISE` on mismatched `DISCOVER`); `11f12d82` verifies first-call `DISCOVER`, matching context, all 3 mismatch axes, and inactive handoff twin. |
| 11. The document agrees with itself | holds | Matches system spec M1 checkout boundary and `sp6-holdout-design.md` Lens #6. |

---

### `AB-R16-P2-1`: Edge Propensity `1 - p` Complement Collapse (`2**-54`), SRM Formatting, and `simulate_trial_observations(true_effect=...)` Overflow (`Lens #7`)

#### 1. Invariant
Configured assignment probabilities must remain strictly inside `(0, 1)` together with their IEEE-754 complement `1.0 - p`, small SRM p-values must remain non-zero when positive, and simulation entry points must enforce finite numeric bounds via typed domain errors.

#### 2. Sibling Sweep
Audited [`HoldoutPolicyConfig`](../../src/superbrain/domain/measurement/holdout/models.py), [`QualityGateConfig`](../../src/superbrain/domain/measurement/holdout/models.py), [`simulate_trial_observations`](../../src/superbrain/domain/measurement/holdout/simulator.py), and [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py). Updated propensity validation to check `0.0 < prob < 1.0 and 0.0 < (1.0 - prob) < 1.0` (`2**-54` raises `BrainError(INVALID_INPUT)` cleanly), scaled propensity tolerance in `evaluator.py` (`max(1e-12, min(1e-9, 1e-3 * min(exp, 1.0 - exp)))`), formatted SRM `p` with `:.6g` (rendering `1e-07` instead of `0.000`), and enforced `require_finite_float(true_effect)` + strict non-`bool` positive `int` checks in `simulate_trial_observations` ([`test_r16_p2_1_extreme_propensity_srm_format_and_true_effect_overflow`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure numeric validation and diagnostic formatting. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | holds | Valid propensities such as `1e-7` continue working; extreme float-underflow values (`2**-54`) fail fast on config construction. |
| 4. Every path to the same invariant | fixed here | Applied complement guard to both `HoldoutPolicyConfig` and `QualityGateConfig`, scaled tolerance across `SHOW` and `HOLDOUT` propensity checks, and validated `true_effect`/`baseline_success_rate`/`num_tasks`/`seed` in `simulate_trial_observations`. |
| 5. Concurrency, shutdown and cutoffs | holds | O(1) float/int guards; zero extra loops or allocations on huge ints (`10**400`). |
| 6. Authority, identity and scope | not applicable | No scope/identity change. |
| 7. Fail closed at limits and on the unknown | fixed here | `2**-54`, `0.0`, `1.0`, `10**400`, `NaN`, `Inf`, and `bool` inputs fail with `BrainError(INVALID_INPUT)`; `1e-7` `SHOW`/`HOLDOUT` and `p=1e-07` SRM diagnostic preserve precision. |
| 8. What actually left, and to whom | holds | SRM gate diagnostic reports `p=1e-07` honestly instead of truncating to `p=0.000`. |
| 9. The world outside the daemon | not applicable | Pure domain computation. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED (`DID NOT RAISE` on `2**-54`); `11f12d82` verifies `2**-54`, `1e-7` `SHOW`/`HOLDOUT`, SRM `p=1e-07`, and `true_effect` `10**400`/`NaN`/`Inf`/`bool` twins. |
| 11. The document agrees with itself | holds | Synchronized with Ledger §5.2 Lens #7. |

---

### `AB-R16-P2-2` & `Subagent-R16-P2-1`: Causal Contract Parity Across Metrics Doc/Fixture, Ledger, DTO Precision, and `adjusted_p == 0.05` (`Lens #11` / `Lens #10`)

#### 1. Invariant
Policy descriptions, sample JSON fixtures, adapter contracts, serialized DTO floats, and exact-boundary assertions must agree on `deployment_mode == "multi_user"` and unrounded `adjusted_p <= 0.05` / CI criteria for causal conclusions.

#### 2. Sibling Sweep
Checked [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (`L30, L57, L547, L758` — added `deployment_mode=='multi_user'` across `METRIC_DICTIONARY["lesson_benefit_holdout"]`, Sample C JSON, `A-P5` policy table, and adapter narrative), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json) (`L13` `A-P5.policy`), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`L216` including `or 95% CI straddles 0`, `L236` adapter precision note), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) (removed `round_floats=6` in `_CanonicalJsonDto.to_dict()` and stopped `_round_opt` on `ci_95_low`, `ci_95_high`, `raw_p_value`, `adjusted_p_value`), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L59, L69-L71, L87` already aligned), and [`test_r16_p2_2_exact_alpha_boundary_dto_precision_and_metrics_doc_parity`](../../tests/domain/test_sp6_review_round16.py) (verifying exact `adjusted_p == 0.05` benefit/harm, `0.0500001` neutral unrounded in JSON, Sample C verbatim JSON parity, and doc/fixture `multi_user` parity).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | DTO serialization, doc/fixture alignment, and pure evaluator threshold check. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | holds | Same JSON field names (`ci_95_low`, `ci_95_high`, `raw_p_value`, `adjusted_p_value`), now without destructive 6-decimal rounding. |
| 4. Every path to the same invariant | fixed here | Aligned runtime, DTO JSON serialization, design docs (`sp6-metrics-report-oracle.md`, `sp6-holdout-design.md`, `sp6-handover-ledger.md`), and `jev_cost_approvals_durability.json`. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic computation. |
| 6. Authority, identity and scope | holds | Adapter narrative explicitly mandates forwarding `deployment_mode` into `LessonBenefitInput`. |
| 7. Fail closed at limits and on the unknown | fixed here | Exact `adjusted_p == 0.05` permits benefit (`ci > 0`) / harm (`ci < 0`), while `0.0500001` fails closed to `causal_inconclusive_neutral` and preserves full float value in DTO JSON. |
| 8. What actually left, and to whom | holds | Prevents serialized JSON from falsely displaying `adjusted_p_value: 0.05` on a rejected `0.0500001` neutral outcome. |
| 9. The world outside the daemon | not applicable | Pure JSON/DTO and Markdown doc sync. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED (`0.05 != 0.0500001`); in-memory mutation `adj_p < config.alpha` on `evaluator._finalize_lesson_eval` failed RED (`1 failed in 0.36s`); `11f12d82` passes all boundary & verbatim JSON/doc assertions. |
| 11. The document agrees with itself | fixed here | Closed all 4 `multi_user` clauses in `sp6-metrics-report-oracle.md`, fixture `A-P5.policy`, Sample C verbatim JSON, and Ledger §4.1 neutral CI clause. |

---

### `AB-R16-P2-3`: `num_hypotheses_tested` Counted Untested Single-Arm/Missing Lessons (`Lens #10`)

#### 1. Invariant
The batch multiplicity denominator `num_hypotheses_tested` reported on evaluation and application DTOs must equal the exact number of hypotheses whose finite `raw_p_value` entered Benjamini-Hochberg adjustment.

#### 2. Sibling Sweep
Checked [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py) and [`holdout_evaluation_to_dto`](../../src/superbrain/application/sp6_holdout_report.py). Updated `num_hypotheses_tested=len(raw_p_values)` so batches mixing testable two-arm lessons with single-arm (`SHOW`-only) or all-missing lessons report `1` (or `0` when none have a finite `raw_p_value`) consistently in both domain `HoldoutBatchEvaluation` and DTO JSON ([`test_r16_p2_3_num_hypotheses_tested_matches_bh_family`](../../tests/domain/test_sp6_review_round16.py)).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure post-batch multiplicity aggregation. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | holds | Preserves `num_hypotheses_tested: int` field on both domain and application DTOs. |
| 4. Every path to the same invariant | holds | Domain `HoldoutBatchEvaluation.num_hypotheses_tested` propagates 1:1 into `holdout_evaluation_to_dto`. |
| 5. Concurrency, shutdown and cutoffs | holds | O(K) count matching `raw_p_values`. |
| 6. Authority, identity and scope | not applicable | Statistical family count only. |
| 7. Fail closed at limits and on the unknown | fixed here | Zero-p-value batch (`SHOW`-only / all-missing) reports `num_hypotheses_tested == 0` while still retaining diagnostic entries in `evaluations`. |
| 8. What actually left, and to whom | holds | Report multiplicity metadata accurately reflects the BH family size rather than overstating $K$. |
| 9. The world outside the daemon | not applicable | Pure domain aggregation. |
| 10. Evidence and oracles | fixed here | Pre-fix `8fa25533:src` failed RED (`3 == 1`); `11f12d82` verifies mixed batch (`3` evals, `num_hypotheses_tested == 1`) and `SHOW`-only batch (`1` eval, `num_hypotheses_tested == 0`). |
| 11. The document agrees with itself | fixed here | Documented explicitly in Ledger §5.1 (`Stream A <-> Stream B Bridge`). |

---

### `AB-R16-P2-4`: Per-Case Holdout `open_policy_decisions` Parity & Stream A–D Status Scope Clarification (`Lens #10` / `Lens #11`)

#### 1. Invariant
Cross-artifact policy decision parity declarations must specify exact per-stream field and granularity scope (`decision_id` vs `status` vs `deadline`, fixture-level vs per-case), backed by automated per-case assertions wherever claimed.

#### 2. Sibling Sweep
Checked [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`L99`, `L235`). Kept immutable `test_sp6_holdout_oracle.py` (`499` lines) untouched and added exact per-case `open_policy_decisions` ID set equality across all `15` cases (`2` option comparison + `9` causal gates + `4` edge invariants) in [`test_r16_p2_4_holdout_per_case_open_policy_decisions_exact_parity`](../../tests/domain/test_sp6_review_round16.py); rewrote Ledger `L99` and `L235` to state truthfully that Stream A tests check `decision_id` + DTO/doc `status` (fixtures store `policy`), Stream B tests check `decision_id` + `status` (fixture-level) plus `15/15` exact per-case ID sets, Stream C tests check fixture `decision_id` sets while DTO/doc/JSON `status` fields align manually without test-enforced `status` equality, and Stream D DTOs/fixtures/docs carry `deadline` rather than a `status` field.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Oracle test tightening and Ledger schema documentation. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | No schema changes. |
| 4. Every path to the same invariant | fixed here | Covered all `15` cases across all `3` Stream B fixtures and audited Streams A, C, and D oracle tests/fixtures/DTOs. |
| 5. Concurrency, shutdown and cutoffs | holds | `test_sp6_review_round16.py` stays `352 <= 500` lines; `test_sp6_holdout_oracle.py` untouched at `499`. |
| 6. Authority, identity and scope | not applicable | Decision catalog verification only. |
| 7. Fail closed at limits and on the unknown | fixed here | Swapping any semantically wrong decision ID (`D-H7` for `D-H3`) or dropping a multi-ID entry in any of the `15` Holdout cases now fails exact set equality. |
| 8. What actually left, and to whom | not applicable | Internal oracle and Ledger parity check. |
| 9. The world outside the daemon | not applicable | Pure fixture/doc inspection. |
| 10. Evidence and oracles | fixed here | Enforced `got == exp_cases` over all `15` Stream B fixture cases in `test_r16_p2_4`. |
| 11. The document agrees with itself | fixed here | Removed inaccurate `"status (Stream B JSON & Stream C/D DTOs)"` claim from Ledger `L235` and documented exact per-stream field scope in `L99` & `L235`. |

---

### `AB-R16-P2-5` & `Subagent-R16-P2-2`: Two-Sided RED/Mutation Receipts, Accurate `.py` Counts, and Per-Finding 11-Lens Fix Notes (`Lens #10` / `Lens #11`)

#### 1. Invariant
Review remediation records must provide `1. Invariant`, `2. Sibling Sweep`, and a complete 11-row `3. Lens Table` per finding, report exact verified file counts, and pin both code and test/fixture snapshots plus runtime, command, elapsed duration, and outcome on every RED, mutation, and GREEN receipt.

#### 2. Sibling Sweep
Updated [`2026-12-06-sp6-round14-fix-notes.md`](2026-12-06-sp6-round14-fix-notes.md) (`L41`, `L46-L52` adding `Windows-11-10.0.26300-SP0 | Python 3.14.3` runtime, honest provenance of un-timed historical inline run vs `1.50s` re-verified `c12b4a9a:src` vs `8fa25533:tests` RED and `22.08s` `e4948baa` GREEN), rebuilt [`2026-12-06-sp6-round15-fix-notes.md`](2026-12-06-sp6-round15-fix-notes.md) (added per-finding 11-row Lens tables under all `13` findings, fixed `41` -> `38` `.py` count on `8fa25533`/`f3b8501c`, pinned both `src` and `tests/fixtures` revisions across all RED/mutation entries, and listed all 12 pytest file paths verbatim), authored these Round-16 fix notes, and synchronized [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`72` files = `39` `.py` + `12` `.json` + `21` `.md`, `89 passed`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Review receipts & Ledger audit documentation only. |
| 2. Restore, rollback and migration rewind state | not applicable | No store state changed. |
| 3. Old binaries, old data, version fences | not applicable | No wire or schema changes. |
| 4. Every path to the same invariant | holds | Synchronized receipts across Round-14, Round-15, Round-16 fix notes and Ledger §1/§6. |
| 5. Concurrency, shutdown and cutoffs | holds | Verified exact `.py` counts via `git diff --name-only ea38307d..`: `38` on `8fa25533`/`f3b8501c`, `39` on `11f12d82`, all `<= 500` lines. |
| 6. Authority, identity and scope | not applicable | Provenance & documentation only. |
| 7. Fail closed at limits and on the unknown | not applicable | Documentation provenance checks. |
| 8. What actually left, and to whom | not applicable | Portable repo-relative links only (`zero` local user/worktree/file URIs). |
| 9. The world outside the daemon | not applicable | Repository review Markdown files. |
| 10. Evidence and oracles | fixed here | Pinned `8fa25533:src` (`7 failed, 1 passed in 0.31s` / `3.46s`), `adj_p < config.alpha` (`1 failed in 0.36s` / `1.79s`), `11f12d82` 4-gate timings, and two-sided Round-14/15 receipts. |
| 11. The document agrees with itself | fixed here | Satisfies `AGENTS.md` / `skills/review-lens/SKILL.md` per-finding 3-part requirement across both Round-15 and Round-16 fix notes with matching counts across all docs. |

---

## Oracle Update Ledger

- **Zero pre-existing oracle assertions weakened or altered in `11f12d82`:** [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), and [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py) remained untouched (`test_sp6_review_round7.py` remains untouched from `e4948baa`). All Round-16 regression assertions reside in [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) (`352` lines, `8` tests).
- **Spec-aligned fixture/doc parity fixes (`AB-R16-P2-2` / `Subagent-R16-P2-1`):** Updated `A-P5.policy` in [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json) (`L13`) and [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (`L30, L57, L547, L758`) to reflect the pinned Q7 `deployment_mode == "multi_user"` requirement already enforced at runtime (`8fa25533`).

---

## Verification & Mutation Receipts (`CODE_SHA = 11f12d824e31d8e4a5c4e550614987df42fa62d2`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Pre-fix RED (`git archive 8fa25533:src` vs `11f12d82:tests/domain/test_sp6_review_round16.py` + `11f12d82:tests/fixtures/sp6` + updated `sp6-metrics-report-oracle.md`, executed via temporary scratch harness with zero repo edits):**
  - `uv run --locked pytest -q <staged_8fa25533_src>/tests/domain/test_sp6_review_round16.py` -> **`7 failed, 1 passed in 0.31s`** (`3.46s` wrapper; `test_r16_p1_1..p1_4` and `test_r16_p2_1..p2_3` failed RED with `AssertionError` / `TypeError`; `test_r16_p2_4` passed because `15`-case fixture parity is a pure oracle-tightening check).
- **In-Memory Mutation RED (`evaluator._finalize_lesson_eval` on `11f12d82:src` mutated to strict `adj_p < config.alpha` vs `11f12d82:tests/domain/test_sp6_review_round16.py::test_r16_p2_2_exact_alpha_boundary_dto_precision_and_metrics_doc_parity`):**
  - `uv run --locked pytest -q tests/domain/test_sp6_review_round16.py -k test_r16_p2_2_exact_alpha_boundary_dto_precision_and_metrics_doc_parity` (in-memory patch) -> **`1 failed, 7 deselected in 0.36s`** (`1.79s` wrapper, `AssertionError` at `test_sp6_review_round16.py:277`), vs **GREEN** unmutated on `11f12d82`.
- **Post-Commit `11f12d824e31d8e4a5c4e550614987df42fa62d2` Gates (run with updated `docs/design/sp6-metrics-report-oracle.md`; Commit 2 touches `.md` only so `git diff 11f12d82..HEAD -- src/ tests/` is empty):**
  - `uv run --locked ruff check --no-cache src tests scripts`: `rc=0`, `0.57s` (`All checks passed!`)
  - `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r16_final_mypy`: `rc=0`, `28.13s` (`Success: no issues found in 470 source files`)
  - `uv run --locked lint-imports --no-cache`: `rc=0`, `0.68s` (`Contracts: 2 kept, 0 broken`; `Analyzed 208 files, 1308 dependencies`)
  - `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r16_final_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py tests/domain/test_sp6_review_round16.py`: `rc=0`, `22.50s` wrapper (**`89 passed, 11 warnings in 20.84s`**; `0` SP6 warnings).
