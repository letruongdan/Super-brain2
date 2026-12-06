# SP6 Holdout Design & Simulator Oracle (Stream B)

- **`spec_path`:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md`
- **`spec_sha256`:** `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`
- **`base_commit`:** `ea38307d415a539d7c2194e62f6ecb25585cb760`
- **Relevant Spec Clauses:** `§§12.2, 12.3, 15, 19` (with dependencies `§§5.3, 5.7, 6.1, 6.3, 7.2, 7.4, 8.3, 8.4, 8.8, 8.11, 14.2, 20#4/#36`)
- **Implementation & Oracle Scope:**
  - Domain package: `src/superbrain/domain/measurement/holdout/{__init__,_classify,_validate,models,simulator,evaluator}.py`
  - Typed application DTOs (canonical JSON): `src/superbrain/application/sp6_holdout_report.py`
  - Synthetic fixtures: `tests/fixtures/sp6/holdout/*.json`
  - Oracle test suite: `tests/domain/test_sp6_holdout_oracle.py`

---

## 1. Side-by-Side Comparison: §12.2 Option (i) vs Option (ii)

Rev 1 of the system spec carried an internal conflict (`§12.2`): `$p = 10\%$ per (Delivery, lesson)` vs `at most 1 held-out lesson per session`. Two candidate resolutions were left for SP6:

- **Option (i) (`option_i_focal_per_task`):** Select at most **one** focal holdout-eligible lesson per `task_id` according to a documented policy (`top_rank_deterministic` or `uniform_eligible`), then randomize `show` (`1 - p`) vs `holdout` (`p`) for that focal lesson. Non-focal eligible lessons in that task are shown unconditionally (`assignment_probability = 1.0`, `in_denominator = False`) so unrandomized candidates never pollute the randomized ITT denominator.
- **Option (ii) (`option_ii_independent_per_lesson`):** Randomize every holdout-eligible lesson independently per `(task_id, lesson_ref)` with probability `p` (`in_denominator = True`), dropping the per-task holdout cap.

### Shared Multi-Lesson & Multi-Delivery Fixture Results

Executed on [`option_comparison_multi_lesson_multi_delivery.json`](../../tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json) (`seed = 20261206`, `holdout_probability = 0.30`, `11` requests = `10` work Deliveries including `1` idempotent retry and `2` multi-Delivery tasks + `1` `mode=discover` call, plus safety/security/data-loss/user-confirmed/handoff exclusions, a `c6` skill, and a `dormant` lesson):

| Metric | Option (i) `top_rank_deterministic` | Option (i) `uniform_eligible` | Option (ii) `independent_per_lesson` |
|---|---:|---:|---:|
| Work Deliveries / `discover` / Replays | 10 / 1 / 1 | 10 / 1 / 1 | 10 / 1 / 1 |
| Randomized assignments (`in_denominator`) | 8 | 8 | 34 |
| Distinct tasks randomized | 7 | 7 | 7 |
| Distinct lessons randomized | 1 | 3 | 4 |
| `show` / `holdout` randomized assignments | 6 / 2 | 5 / 3 | 24 / 10 |
| `max_holdouts_per_task` | **1** | **1** | **3** |
| `tasks_with_multiple_holdouts` | **0** | **0** | **3** |
| Excluded items held out / Skills held out | 0 / 0 (8 excluded, 2 skill shown) | 0 / 0 (8 excluded, 2 skill shown) | 0 / 0 (8 excluded, 2 skill shown) |
| Multi-Delivery consistency within task | `True` | `True` | `True` |

### Trade-offs & Recommendation (`D-H1`)

- **Option (i) strengths:** Eliminates intra-task multi-lesson withholding (`max_holdouts_per_task <= 1`), preserves clean task-level causal attribution without clustering/interference bias across multiple held-out lessons in the same task, and minimizes disruption to live agent runs. Using `uniform_eligible` (or documented propensity-weighted selection with recorded `selection_probability`) avoids starving lessons ranked `#2..#K` (3 distinct lessons vs 1 in the fixture above).
- **Option (ii) risks:** In multi-lesson tasks (`max_holdouts_per_task = 3`, `3/7` tasks had multiple holdouts), withholding multiple lessons simultaneously degrades task success compoundingly and forces task-clustered variance estimation because all `K` lessons share one task outcome.
- **Recommendation (pending owner sign-off `D-H1`):** Adopt **Option (i)** (`option_i_focal_per_task`) with **`uniform_eligible`** (or explicit propensity weights recorded in `selection_probability`) as production default.

---

## 2. Explicit Holdout Design Dossier (§12.2, §12.3, §19)

| Design Dimension | Pinned Contract / Rule | Failure / Edge Handling |
|---|---|---|
| **Assignment Unit** | **`task_id`** (not `session_ref`, not `delivery_id`, §7.2 / §12.2): keyed by `(task_id, focal_lesson_ref)` in Option (i) or `(task_id, lesson_ref)` in Option (ii). | Retries with same `(principal_id, idempotency_key)` + same `request_digest` replay exact assignment (`replayed_from_idempotency=True`); same key + altered payload raises `IDEMPOTENCY_CONFLICT`. Multi-Delivery within the same `task_id` reuses exact initial arm and fixes Delivery-1 `selection_probability` (even if pool size changes or focal turns inactive), dynamically populating `consistent_with_prior_task_delivery`. Batch evaluation enforces `<= 1` lesson/task under Option (i) (`option_i_multiple_lessons_in_task`) and forbids mixed task policy modes (`mixed_task_policy_modes`). |
| **Exact Lesson Reference** | Restore-safe 4-tuple **`LessonRef(lesson_id, revision_epoch, revision, digest)`** (§8.8 / Lens #2). | Same `(lesson_id, revision, digest)` across different `revision_epoch`s (post-restore) are isolated into separate evaluation cohorts and never merged. |
| **Exclusions & Out-of-Scope** | **Never held out (`EXCLUDED_ALWAYS_SHOW`, `in_denominator=False`):** `safety`, `security`, `data_loss`, `user_confirmed_convention`, `user_confirmed_preference`, `handoff_ledger` (`CandidateKind.HANDOFF`). **Skills (`c6`):** `NOT_ELIGIBLE_SKILL` in rev 17 (`in_denominator=False`). **Inactive/quarantined/dormant:** `INELIGIBLE_INACTIVE` (`delivered=False`, `in_denominator=False`). **`prepare_task(mode=discover)`:** `OUT_OF_SCOPE_DISCOVER` (`in_denominator=False`; `delivered=True` strictly requires `CandidateKind.HANDOFF` and `lifecycle_state=LessonLifecycleState.ACTIVE`). | Every path (`CandidateAssignment`, `DeliveryHoldoutRecord`, `classify_observation`, `evaluate_holdout_batch`) fails closed (`BrainError` / `pipeline_violations`) if `discover` (`discover_mode_in_denominator_or_held_out`, `discover_unverified_or_inactive_handoff`), excluded/`HANDOFF` (`excluded_lesson_held_out`, `excluded_lesson_in_denominator`), `c6` skill (`skill_held_out_in_rev17`, `skill_in_denominator_in_rev17`), non-`ACTIVE` randomized `SHOW`/`HOLDOUT` (`inactive_lesson_in_randomized_arm`), or non-denominator `HOLDOUT` (`holdout_excluded_from_denominator`) attempts to pollute holdout or ITT denominators. |
| **Estimand** | **Primary (ITT):** $\tau_{\text{ITT}}(L) = \mathbb{E}[Y(Z=1) - Y(Z=0) \mid \text{eligible}(L)]$ by **assigned arm** (`show` vs `holdout`), retaining all assigned tasks regardless of `ReadAck` compliance. **Supplementary:** Exposure-tier breakdown (`read_ack` vs `served_only` vs `unknown`), strictly post-randomization and non-causal. | `exposure_evidence` is strictly in `{read_ack, served_only, unknown}`. `served_only` proves only `ServedReceipt` transmission, NEVER client ingestion, and is **never** merged with `read_ack`. Holdout records with `delivered=True` OR non-`unknown` exposure—even when mixed with non-`HOLDOUT` deliveries on the same task—count toward `holdout_leakage_count` / `holdout_contamination`; if `holdout_total == 0` and `holdout_leakage_count > 0`, `holdout_leakage_rate` fails closed at `1.0`, and `QualityGateConfig.max_holdout_exposure_leakage_rate` strictly enforces `== 0.0`. |
| **Outcome Window** | **`168` hours (7 days)** from the first `work` Delivery of `task_id`, joining `record_outcome` and terminal `Episode` / observed passive outcome. | Tasks still open/`in_progress_unknown` or arriving outside `outcome_window_hours` (`within_outcome_window=False`) stay `unknown`; `COMPLETE` requires `success`/`failure` while `partial`/`pending`/`missing` enforce `unknown`. [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py) prefers `within_outcome_window=True` rows whenever any exist on the task so late arrivals never erase valid in-window `COMPLETE` outcomes or secondary flags (falling back to out-of-window `missing`/`unknown` only when zero in-window rows exist), sorts deterministically across all fields including `lifecycle_state` and `consistent_with_prior_task_delivery`, and fails closed on propensity drift, duplicate `(task_id, delivery_sequence)`, or conflicting `COMPLETE` outcomes (propagating `conflicting_task_outcomes` to all `WORK` refs on `task_id` incl. `MISSING`/`PARTIAL`). |
| **Missing Data** | Missing observations keep `outcome=unknown` (never `"no error"`, §12.1 / §12.2). Evaluated over complete cases alongside explicit per-arm `missing_rate`, differential attrition, and **Manski worst-case bounds** (`[manski_worst_case_low, manski_worst_case_high]`). | If `max(show_missing_rate, holdout_missing_rate) > 0.20` (`excessive_missingness`) OR `\|show_missing_rate - holdout_missing_rate\| > 0.10` (`differential_missingness`), causal claim is forbidden (`tương quan`). |
| **Carryover Handling** | Task-level assignment eliminates intra-task arm flipping. `HoldoutPolicyConfig.carryover_cooldown_tasks > 0` tracks per-`(checkout_key, lesson_ref)` lesson visits (`_lesson_visit_counter` / `_lesson_task_visit_seq`) and `HoldoutArm.SHOW and delivered` sources (`_lesson_task_first_show`) against eligible `_lesson_task_first_eval` (anchored strictly after non-eligible filtering) as `carryover_detected`. | Multi-Delivery `carryover_detected` is sticky (OR across active randomized WORK Deliveries; `INELIGIBLE_INACTIVE` forces `False` on initial and reactivated rows). Same-task non-randomized (`EXCLUDED_ALWAYS_SHOW`, `NOT_ELIGIBLE_SKILL`) -> `INELIGIBLE_INACTIVE` stays consistent in both simulator and evaluator. If `carryover_rate > 0.05`, `carryover_bound` gate fails (`carryover_violation`) -> NO `nhân quả`. |
| **Primary Metric & CI** | Primary metric: **`task_success_rate`** (`success=1, failure=0, unknown=excluded from complete count`), with 95% **Newcombe-Wilson score CI** for difference of proportions and pooled two-proportion z-test. Secondary diagnostics: `repeat_error`, `user_correction`. | Requires `>= 30` complete records per arm as the spec minimum floor (§12.2), plus Sample Ratio Mismatch (`arm_balance_srm` $\chi^2$ `df=1`, `srm_p >= 0.001` against declared `assignment_probability`). |
| **Multiple Comparisons & Peeking** | **Benjamini-Hochberg (BH) FDR** across all $K$ batch lessons that yield a finite `raw_p_value` (`num_hypotheses_tested`, $\alpha = 0.05$; lessons without a finite `raw_p_value` are excluded from the $K$-hypothesis BH family). **Peeking:** unadjusted multiple looks (`peek_count > allowed_peeks` without `sequential_alpha_spent`) or `stopped_early_on_significance=True` (even if `allow_uncorrected_peeking=True`) fail `peeking_discipline`. | Borderline `raw_p < 0.05` adjusted to `adjusted_p > 0.05` under $K$-lesson BH cannot claim causal benefit (`causal_inconclusive_neutral`). |
| **`dormant` Demotion Rule (§8.4)** | **Symmetric causal bar:** Demote a lesson to `dormant` ONLY when **all** causal gates pass (`n >= 30/arm`, `MULTI_USER`, SRM/missingness/coverage/carryover/peeking clean), `adjusted_p <= 0.05`, AND 95% CI upper bound `< -harm_margin` (`< 0.0`). | Harmful observed point estimate when quality gates fail (e.g., high missingness) MUST NOT recommend `dormant` (`dormant_recommended=False`, labeled `tương quan`). |

### Separating Pipeline Validity from Causal Benefit (§12.3)

| State (`CausalConclusion`) | `pipeline_has_valid_assignments` | `causal_claim_permitted` | `evidence_label` | `causal_benefit_supported` / `dormant_recommended` |
|---|---|---|---|---|
| `pipeline_invalid_assignments` | `False` | `False` | `tương quan` | `False` / `False` |
| `q7_single_user_deferred` | `True` | `False` | `tương quan` | `False` / `False` |
| `insufficient_sample` (`< 30` complete/arm) | `True` | `False` | `tương quan` | `False` / `False` |
| `pipeline_valid_quality_failed` (`>= 30`/arm, gate failed) | `True` | `False` | `tương quan` | `False` / `False` |
| `causal_inconclusive_neutral` (gates pass, CI straddles or touches `0` [`ci_95_low <= 0 <= ci_95_high`], or BH `adjusted_p > 0.05`) | `True` | `True` | `nhân quả` | `False` / `False` |
| `causal_benefit_supported` (gates pass, `ci_95_low > 0`, `adj_p <= 0.05`) | `True` | `True` | `nhân quả` | `True` / `False` |
| `causal_harm_dormant_recommended` (gates pass, `ci_95_high < 0`, `adj_p <= 0.05`) | `True` | `True` | `nhân quả` | `False` / `True` |

---

## 3. Open Policy Decisions Requiring Project Owner Sign-Off (§12.2, §19)

| ID | Topic | Status | Recommendation / Options |
|---|---|---|---|
| **D-H1** | §12.2 Option (i) vs Option (ii) & focal selection rule | `open_owner_signoff` | Option (i) `uniform_eligible` (or propensity-weighted focal) to cap holdouts at 1/task without starving rank >= 2 lessons. |
| **D-H2** | Skill (`c6`) holdout policy (rev 17 §12.2) | `open_owner_signoff` | Keep `skill_holdout_enabled = False` in SP6 Phase 1; measure skills via §12.1 reuse/patch/repeat metrics instead of withholding workflows. |
| **D-H3** | Focal lesson invalidated before Delivery 2 of same task | `recommended_pending_signoff` | Withhold/redact invalidated item; never reassign a 2nd focal lesson mid-task. |
| **D-H4** | Outcome window & late outcome cutoff | `recommended_pending_signoff` | Pin `168h` (7 days) from initial work Delivery; open/late outcomes remain `unknown`. |
| **D-H5** | Cross-task carryover washout vs gate | `recommended_pending_signoff` | Track checkout cooldown/lineage carryover via `carryover_cooldown_tasks`; fail causal gate above `5%`. |
| **D-H6** | Causal quality-gate thresholds | `recommended_pending_signoff` | `min_records_per_arm = 30`, `srm_p >= 0.001`, `max_missing <= 0.20`, `diff_miss <= 0.10`, `min_read_ack_coverage >= 0.50`, `carryover <= 0.05`, `holdout_leakage_count = 0`, `inactive_leakage_count = 0`. |
| **D-H7** | Primary metric: pure success vs composite no-repeat-error | `open_owner_signoff` | Pin binary `task_success_rate` primary ITT with `repeat_error` / `user_correction` secondary diagnostics. |
| **D-H8** | Multiplicity & peeking governance | `recommended_pending_signoff` | BH FDR across $K$ batch lessons with finite `raw_p_value` (`alpha = 0.05`); disallow unadjusted optional stopping. |
| **D-H9** | `dormant` auto-demotion vs owner confirmation | `open_owner_signoff` | Require full quality gates + `adj_p <= 0.05` + `ci_95_high < -harm_margin` (`0.0`); confirm whether transition to `dormant` posts notice or requires manual sign-off. |
| **D-H10** | Q7 `single_user` vs `multi_user` unlock | `spec_pinned` | `single_user` forces `tương quan`; `nhân quả` unlocks only under `multi_user` + passing gates. |

---

## 4. Typed Application Contract & SP3/SP4/SP5 Integration Bridge

All report and comparison outputs live in [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) as typed frozen dataclasses (`HoldoutStudyReportDto`, `LessonHoldoutReportDto`, `HoldoutIttSummaryDto`, `HoldoutExposureSummaryDto`, `SecondaryDiagnosticsDto`, `ExposureTierDto`, `QualityCheckDto`, `DenominatorExclusionsDto`, `OptionComparisonReportDto`, `OptionComparisonPolicyDto`) implementing `to_dict()`, `to_json_bytes()`, and `to_json()` backed by `superbrain.core.canonical.canonical_json` + `validate_json`.

**Real-Pipeline Prerequisites (SP3/SP4/SP5/SP6 wiring):**
1. Persist `HoldoutPolicyConfig` version, `seed`, `selection_probability`, `assignment_probability`, and exact `LessonRef` `(lesson_id, revision_epoch, revision, digest)` in `Delivery` (`prepare_task(mode=work)`).
2. Enforce idempotency lookup in `prepare_task` **before** assignment so lost-response retries return the identical assignment (`§6.3`, `§20#4`).
3. Derive `exposure_evidence` strictly from verified server `ServedReceipt` / `ArtifactReadAck` rows (`§8.11`, `§20#36`), never from client-claimed flags.
4. Join task-level `record_outcome` + `Episode` / capture outcomes bounded to `outcome_window_hours`, feeding `evaluate_holdout_batch` before `brain report` CLI formatting.

---

## 5. 11-Lens Self-Check & Positive/Negative Test Twins

| Lens | Status | Verification & Positive/Negative Twins |
|---|---|---|
| **1. Crash between two durable steps** | `fixed here` | Lost-response retry after Delivery commit uses `(principal_id, idempotency_key)` + `request_digest`: positive replay preserves exact assignment (`test_idempotent_retry_and_conflict`); negative altered payload with same key—and any reuse of an emitted `delivery_id` across distinct `WORK` or `DISCOVER` requests (`_emitted_delivery_ids`)—raises `IDEMPOTENCY_CONFLICT`. |
| **2. Restore, rollback and migration rewind** | `fixed here` | `LessonRef` binds `(lesson_id, revision_epoch, revision, digest)` so post-restore epoch `1` is isolated from epoch `0` even with identical `lesson_id`, `revision`, and `digest` (`test_edge_invariants_fixture`). |
| **3. Old binaries, old data, version fences** | `fixed here` | Every record carries explicit `policy_version`; mixed policy versions or propensities in one evaluation cohort fail `pipeline_assignment_integrity` (`mixed_policy_versions`) rather than silently pooling (`test_evaluator_rejects_mixed_policies`). |
| **4. Every path to the same invariant** | `fixed here` | Exact retry (`(principal_id, idempotency_key)`) returns the historical assignment with `replayed_from_idempotency=True`, while every new Delivery enforces sticky `_task_inactive_refs` clamping reactivated `(task_id, lesson_ref)` candidates to `INELIGIBLE_INACTIVE` (`delivered=False, in_denominator=False, consistent_with_prior_task_delivery=False, carryover_detected=False`) in both Option (i) & (ii); `_arm_ok` permits non-randomized (`EXCLUDED_ALWAYS_SHOW`, `NOT_ELIGIBLE_SKILL`) -> `INELIGIBLE_INACTIVE` consistently with evaluator `audit_inactive_chronology` across BOTH randomized (`by_lesson_task`) & non-randomized (`non_rand_rows`) WORK rows. `audit_batch_delivery_consistency` enforces global per-`delivery_id` envelope `(task_id, seed, policy_version, policy_mode, prepare_task_mode, delivery_sequence)`, unique `(task_id, delivery_sequence)`, global `WORK COMPLETE` agreement propagated to all `WORK` refs on `task_id` (incl. `MISSING`/`PARTIAL`), and excludes `"discover"` from randomized `non_rand_rows`; `CandidateAssignment`, `DeliveryHoldoutRecord`, and `classify_observation` enforce `OUT_OF_SCOPE_DISCOVER` (`delivered=True` iff `HANDOFF` & `ACTIVE`) and flag `inactive_lesson_in_randomized_arm`. |
| **5. Concurrency, shutdown and cutoffs** | `fixed here` | Whenever `within_outcome_window=True` observations exist on a trial, `normalize_task_trial` preserves in-window outcomes, conflict detection, and secondary diagnostics untouched by late `within_outcome_window=False` rows (reverting to `missing`/`unknown` only when zero in-window rows exist); `carryover_cooldown_tasks` uses per-`(checkout, lesson_ref)` `_lesson_task_visit_seq`, eligible-only `_lesson_task_first_eval`, and strictly `HoldoutArm.SHOW and delivered` `_lesson_task_first_show`; `normalize_task_trial` sorts deterministically across all envelope + `lifecycle_state`/`consistent_with_prior_task_delivery` fields and rejects per-row propensity violations identically regardless of input order. |
| **6. Authority, identity and scope** | `fixed here` | Idempotency keys are scoped by `principal_id`; cross-principal/repo/checkout `task_id` reuse raises `BrainError(ErrorCode.IDENTITY_MISMATCH)` on first call in **both** `DISCOVER` and `WORK`; `DISCOVER` delivers ONLY `ACTIVE` `CandidateKind.HANDOFF` (`CandidateAssignment.__post_init__`, `DeliveryHoldoutRecord`, and evaluator reject non-`HANDOFF`/non-`ACTIVE` delivered items via `discover_unverified_or_inactive_handoff`); `skill_holdout_enabled=True` fails closed in rev 17. |
| **7. Fail closed at limits and on the unknown** | `fixed here` | Strict `type(...) is not int` rejects `bool`/`float`/`str` `seed` and `num_tasks`; `deterministic_unit_float` maps `(digest >> 11) / 2**53` strictly in `[0.0, 1.0)`; `format_probability_or_rate` preserves `1e-7`/`1-1e-7`; `COMPLETE` requires terminal `success`/`failure` while `partial`/`pending`/`missing` require `unknown` (`BrainError` otherwise); per-raw-row `(0, 1)` propensity + `selection_probability` checks require finite `0 < p < 1` with representable float64 complement (`1.0 - p != 1.0`, accepting `1.0 - 5e-13` / `1e-13` while rejecting boundary `0.0`/`1.0` and underflowing `1e-20`); `stopped_early_on_significance=True` always fails `peeking_violation`; `Q7 single_user` fails closed to `tương quan`; `<30` complete/arm or failing gates refuse `nhân quả`. |
| **8. What actually left, and to whom** | `fixed here` | `HoldoutArm.HOLDOUT` enforces `delivered=False` and `QualityGateConfig` enforces `max_holdout_exposure_leakage_rate == 0.0`; `served_only` is never merged with `read_ack`; `holdout_contamination` flags BOTH non-`unknown` exposure AND `t.delivered=True` on `HOLDOUT` (`mixed_holdout_leak_tasks` incl. mixed-arm & non-denominator `HOLDOUT`, reporting `holdout_leakage_rate = 1.0` when `holdout_total == 0` and `leakage_cnt > 0`), while `inactive_leakage_count` stays separated from `holdout_leakage_rate` (`causal_gates` checks `holdout_leakage_count == 0 and inactive_leakage_count == 0`, with near-1 rate formatting falling back to `.17g`). |
| **9. The world outside the daemon** | `not applicable` | Pure domain simulator & evaluator perform zero filesystem, OS-process, or harness directory I/O; SP3/SP4/SP5 wiring connects real MCP/SQLite receipts. |
| **10. Evidence and oracles** | `fixed here` | Positive/negative twins across `causal_gates_positive_and_negative_twins.json`, Round-15..19 suites, and Round-20 witnesses (`test_sp6_review_round20_ab.py`: zero leakage floor, delivered `UNKNOWN` holdout, non-randomized `WORK` inactive chronology, duplicate sequence, `MISSING`/`PARTIAL` conflict propagation, interleaved per-lesson carryover, inactive handover rejection, post-window merge, and permutation invariance). |
| **11. The document agrees with itself** | `fixed here` | Automated parity test verifies `D-H1`..`D-H10` IDs & canonical statuses (`open_owner_signoff`, `recommended_pending_signoff`, `spec_pinned`), pinned SHA-256 `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`, base commit `ea38307d415a539d7c2194e62f6ecb25585cb760`, and schema enum contracts across `docs/design/sp6-holdout-design.md`, `default_open_policy_decisions()`, domain models, and all JSON fixtures. |
