# SP6 Round-33 Fix Notes

- **Baseline (R32):** `7ce355e0e51fe21bb41817c7c8bb44fa1dfe19c3`
- **Commit R33-1 (`src/`, `tests/`, `tests/fixtures/` ONLY, `47` files):** `7aef02914e2831a7aaf0fe0be6d8a5e671cb9828` (tree `ed4dcb745339be0f061cabe79f363e9e024f8f16`)
- **Commit R33-2 (`docs/` ONLY, `16` files):** This docs-only commit (`git diff 7aef02914e2831a7aaf0fe0be6d8a5e671cb9828..HEAD -- src/ tests/` is empty; see `git log -1 --stat`)
- **Findings Closed:** `61` total (`57` across `7` Codex CLI R32 bundles + `4` from Round-33 workspace reviewer `e705c587`)
- **Contract Tightenings Explicitly Disclosed:** `4` (`round18.py`/`round23_ab.py`, `round31_ab.py`, `round32_ab.py`, `13` C-stream tests for mandatory `dispatch_now_fn`)

## 1. Round-33 Closure Matrix (`61` Findings)

| # | Source Finding | Sev | Finding Summary | Group | Primary Code/Doc Target | Verification / Witness |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | codex-r32-a `P2-1` | P2 | `redacted_by_delivery` matched foreign `WorkCtx` or non-`WORK` deliveries | `R33-A` | `is_redacted_in_work_ctx` + `compute_funnel` | `test_r33_a_p2_1_fallback_delivery_redaction_six_variants` |
| 2 | codex-r32-a `P2-2` | P2 | Oracle markdown validator missed row/header/nested dup checks & `LessonRef` duplicate IDs | `R33-A` | `_compute_lessons` + `compute_skill_loop` | `test_r33_a_p2_2_markdown_json_structure_and_multi_lesson_refs` |
| 3 | codex-r32-a `P2-3` | P2 | `A-P2` formula parity partial-string check & missing 10-key `get_metric_dictionary()` completeness | `R33-A` | `METRIC_DICTIONARY` + `get_metric_dictionary` | `test_r33_a_p2_3_ap2_full_parity_and_dictionary_keys` |
| 4 | codex-r32-a `P2-4` | P2 | `error_signature` per-task dedup & `task_observed_outcomes` numerator missing `capture_tier != unavailable` | `R33-A` | `compute_funnel` + `sp6-metrics-report-oracle.md` | `test_r33_a_p2_4_error_signature_dedup_and_capture_tiers` |
| 5 | codex-r32-a `P2-5` | P2 | Handover ledger & historical fix notes lacked full gate/mutation provenance | `R33-Doc` | `sp6-handover-ledger.md` + `round27/30/31-fix-notes.md` | Doc portability + `sp6-handover-ledger.md` errata |
| 6 | codex-r32-a `P2-6` | P2 | Commit R32-2 file list (`15` docs) & Codex bundle byte/completeness provenance omitted | `R33-Doc` | `round32-fix-notes.md` + `sp6-handover-ledger.md` | Verified `15`-doc R32-2 manifest & R33 bundle manifest |
| 7 | codex-r32-b1 `P1-1` | P1 | Sequential plan swap across looks allowed alpha-spending manipulation | `R33-B1` | `AlphaSpendingLedger` + `compute_alpha_plan_digest` | `test_r33_b_alpha_ledger_and_override_preservation` |
| 8 | codex-r32-b1 `P1-2` | P1 | `allow_uncorrected_peeking` override discarded valid adjusted alpha instead of explicit flag control | `R33-B1` | `evaluate_peeking_alpha` + `resolve_peeking_for_batch` | `test_r33_b_alpha_ledger_and_override_preservation` |
| 9 | codex-r32-b1 `P2-1` | P2 | Fixture `expected.dormant_recommended`, `29/30`, read-ack, SRM, and 1-row flip boundaries lacked oracle assertions | `R33-B2` | `evaluate_holdout_batch` + `round33_b.py` | `test_r33_b_inactive_work_drift_and_option_oracles` |
| 10 | codex-r32-b1 `P2-2` | P2 | Peeking & policy-drift paths lacked mutation-backed boundary witnesses | `R33-B1` | `_stats.py` + `round33_b.py` | Mutations `R33_B1..R33_B12` killed |
| 11 | codex-r32-b1 `P2-3` | P2 | `peeking_threshold_label` returned legacy multi-look label without explicit plan alignment | `R33-B1` | `peeking_threshold_label` | `test_r33_b_alpha_ledger_and_override_preservation` |
| 12 | codex-r32-b2 `P1-1` | P1 | Multi-look alpha spending not enforced durably across sequential calls | `R33-B1` | `AlphaSpendingLedger` | `test_r33_b_alpha_ledger_and_override_preservation` |
| 13 | codex-r32-b2 `P1-2` | P1 | Subnormal BH p-values underflowed to `0.0`, producing false positive `740/740 vs 0/741` rejections | `R33-B1` | `log_two_sided_p_upper` + `bh_significance_map` | `test_r33_b_subnormal_logspace_bh_and_ci_p_separation` |
| 14 | codex-r32-b2 `P1-3` | P1 | Inactive-only `WORK` deliveries bypassed task mode/policy-ref drift detection | `R33-B2` | `evaluate_holdout_batch` + `round31_ab.py` | `test_r33_b_inactive_work_drift_and_option_oracles` |
| 15 | codex-r32-b2 `P2-1` | P2 | `OptionComparisonReportDto` expected dict lacked independent seeded assignment-swap oracle | `R33-B2` | `option_comparison_to_dto` + `round33_b.py` | `test_r33_b_inactive_work_drift_and_option_oracles` |
| 16 | codex-r32-b2 `P2-2` | P2 | `LessonRef.from_dict` missed `require_str_keys` & `_resolve_open_decisions` mutated in multi-pass | `R33-B2` | `LessonRef.from_dict` + `_resolve_open_decisions` | `test_r33_b_nested_validation_open_decisions_and_bounds` |
| 17 | codex-r32-b2 `P2-3` | P2 | `peeking_threshold_label` & inactive-WORK exclusion docs disagreed with implementation | `R33-B1` | `peeking_threshold_label` + `sp6-holdout-design.md` | `sp6-holdout-design.md` synced |
| 18 | codex-r32-b2 `P2-4` | P2 | R32 closure matrix and test/mutation receipt counts lacked full precision | `R33-Doc` | `round32-fix-notes.md` + `sp6-handover-ledger.md` | R32 errata & R33 closure matrix |
| 19 | codex-r32-b2 `P2-5` | P2 | Derived twins baseline comparison, CI-only vs adj-p-only, and Manski boundary lacked witnesses | `R33-B2` | `evaluator.py` + `round33_b.py` | `test_r33_b_subnormal_logspace_bh_and_ci_p_separation` |
| 20 | codex-r32-b2 `P2-6` | P2 | `require_nominal_alpha` and `has_violation_for` accepted non-bool ints or out-of-range floats | `R33-B1` | `require_nominal_alpha` + `has_violation_for` | `test_r33_b_nested_validation_open_decisions_and_bounds` |
| 21 | codex-r32-b3 `P1-1` | P1 | Multi-look budget across calls omitted mandatory `planned_look_alphas` when `peek_count > 1 or allowed_peeks > 1` | `R33-B1` | `evaluate_peeking_alpha` + `round32_ab.py` | `test_r33_b_alpha_ledger_and_override_preservation` |
| 22 | codex-r32-b3 `P1-2` | P1 | `int(str)` conversion on huge `peek_count` hit CPython 4300-digit `ValueError` DoS | `R33-B1` | `MAX_PEEK_COUNT` + `require_peek_int` | `test_r33_b_nested_validation_open_decisions_and_bounds` |
| 23 | codex-r32-b3 `P2-1` | P2 | Decision CI and display 95% CI conflated on benefit and harm evaluations | `R33-B1` | `_evaluate_lesson_preliminary` + `_finalize_lesson_eval` | `test_r33_b_subnormal_logspace_bh_and_ci_p_separation` |
| 24 | codex-r32-b3 `P2-2` | P2 | Option (i)/(ii) assignment oracle & multi-epoch restore exposure tuples lacked coverage | `R33-B2` | `CandidateAssignment` + `evaluate_holdout_batch` | `test_r33_b_inactive_work_drift_and_option_oracles` |
| 25 | codex-r32-b3 `P2-3` | P2 | `LessonRef.from_dict` allowed nested non-string keys | `R33-B2` | `require_str_keys` + `LessonRef.from_dict` | `test_r33_b_nested_validation_open_decisions_and_bounds` |
| 26 | codex-r32-b3 `P2-4` | P2 | Peeking diagnostics & assignment docs mismatched `evaluate_peeking_alpha` / Option (i)/(ii) | `R33-B2` | `sp6-holdout-design.md` + `_stats.py` | `sp6-holdout-design.md` updated |
| 27 | codex-r32-b3 `P2-5` | P2 | R32 fix notes overclaimed unexecuted negative-control scopes | `R33-Doc` | `round32-fix-notes.md` | `round32-fix-notes.md` Round-33 Errata |
| 28 | codex-r32-c1 `P1-1` | P1 | Optional `dispatch_now_fn` + lack of post-clock re-read equality allowed stale dispatch completion | `R33-C1` | `verify_post_commit_dispatch` + `publish_approved_bundle` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 29 | codex-r32-c1 `P1-2` | P1 | CAS handler returning `False` or non-`bool` still marked `completed=True` | `R33-C1` | `publish_approved_bundle` + `PublishLifecycleOutcome` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 30 | codex-r32-c1 `P1-3` | P1 | Shallow `_monotonic_pol_lock` missed sibling intents, revocation values, latch-clear nonce, `o1`/`repo`, `used_nonces` | `R33-C1` | `_monotonic_pol_lock` + `refresh_monotonic_post_commit_state` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 31 | codex-r32-c1 `P1-4` | P1 | Warm restore checked coarse counts instead of `_skills_closure_signature` / `_revs_signature` | `R33-C1` | `_skills_closure_signature` + `merge_export_intents_on_restore` | `test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine` |
| 32 | codex-r32-c1 `P2-1` | P2 | Nested `LineageRef` inside `SkillCandidate` bypassed source/cap validation | `R33-C2` | `validate_skill_candidate_lineage` + `SkillCandidate` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 33 | codex-r32-c1 `P2-2` | P2 | `ExternalPublishedRegistry` lacked `validate_archive_bijection` 1-to-1 integrity check | `R33-C2` | `validate_archive_bijection` + `ExternalPublishedRegistry` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 34 | codex-r32-c1 `P2-3` | P2 | Filtered quarantine, positive `revoked_public_ids`, and warm `orig_side.created_at` needed strict preservation | `R33-C1` | `_merge_same_seq_intents` + `record_received` | `test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine` |
| 35 | codex-r32-c1 `P2-4` | P2 | Phase-3 recovery grant C<->D boundary matrix incomplete | `R33-D` | `round33_d.py` + `oracle.py` | `test_r33_d_world_validation_order_and_boundary_c_d_matrix` |
| 36 | codex-r32-c1 `P2-5` | P2 | CAS & reader gate mutation witnesses absent | `R33-C1` | `_publish_verify.py` + `round33_c.py` | Mutations `R33_C1..R33_C17` killed |
| 37 | codex-r32-c1 `P2-6` | P2 | Design/ledger/fix-notes lifecycle hook order out of sync with C1 code | `R33-Doc` | `sp6-public-bundle-revocation.md` + `sp6-handover-ledger.md` | 4-hook order & post-clock re-read documented |
| 38 | codex-r32-c2 `P1-1` | P1 | Dispatch clock check & post-clock binding not verified against `verified_state` | `R33-C1` | `verify_post_commit_dispatch` + `read_post_emit_state_for_completion` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 39 | codex-r32-c2 `P1-2` | P1 | Post-commit monotonic state not refreshed atomically on CAS/dispatch verification | `R33-C1` | `refresh_monotonic_post_commit_state` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 40 | codex-r32-c2 `P1-3` | P1 | Post-commit IO error leaked fields in `_op_result` / `reconcile` left `approval_subject_id` set | `R33-C2` | `_op_result` + `publish_public_bundle_checked` + `reconcile_public_bundle_history` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 41 | codex-r32-c2 `P2-1` | P2 | Nested `LineageRef.source` guard diverged from top-level candidate guard | `R33-C2` | `validate_skill_candidate_lineage` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 42 | codex-r32-c2 `P2-2` | P2 | `are_observed_manifests_privacy_clean` checked manifests before validating `FilterPolicy` | `R33-C2` | `are_observed_manifests_privacy_clean` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 43 | codex-r32-c2 `P2-3` | P2 | `snapshot_bounded` risked OOM/infinite iteration on `_FailIterTuple`/`_GrowSeq` past 257 | `R33-C2` | `snapshot_bounded` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 44 | codex-r32-c2 `P2-4` | P2 | `validate_archive_bijection` missing on duplicate bundle/candidate mappings | `R33-C2` | `validate_archive_bijection` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 45 | codex-r32-c2 `P2-5` | P2 | Warm restore could overwrite `orig_side.created_at` | `R33-C1` | `_merge_same_seq_intents` | `test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine` |
| 46 | codex-r32-c2 `P2-6` | P2 | Isolated C<->D boundary matrix risked shared side effects | `R33-D` | `round33_d.py` | `test_r33_d_world_validation_order_and_boundary_c_d_matrix` |
| 47 | codex-r32-c2 `P2-7` | P2 | `DEFAULT_OPEN_POLICY_DECISIONS` key/value parity across docs & helpers unchecked | `R33-C2` | `_sp6_bundle_dtos.py` + `sp6_public_bundle.py` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 48 | codex-r32-c2 `P2-8` | P2 | Isolated R33 C-stream negative-control witnesses & mutations missing | `R33-C2` | `round33_c.py` | Mutations `R33_C1..R33_C17` killed |
| 49 | codex-r32-c2 `P2-9` | P2 | Design/fix-notes hook order and lifecycle state transitions out of sync | `R33-Doc` | `sp6-public-bundle-revocation.md` | `sp6-public-bundle-revocation.md` synced |
| 50 | codex-r32-d `P1-1` | P1 | Legacy `LOW`-risk `c1`/`c4` `RAW`/unsliced records accepted past policy check in drift & grant paths | `R33-D` | `check_record_risk_policy` + `detect_policy_and_target_drift` + `validate_apply_grant_binding` | `test_r33_d_legacy_static_low_risk_policy_and_format_twins` |
| 51 | codex-r32-d `P1-2` | P1 | `_monotonic_pol_lock` missed sibling intent state changes across policy locks | `R33-C1` | `_monotonic_pol_lock` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 52 | codex-r32-d `P1-3` | P1 | `dispatch_now_fn` optional + post-clock re-read skipped before completion | `R33-C1` | `verify_post_commit_dispatch` + `publish_approved_bundle` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 53 | codex-r32-d `P1-4` | P1 | `stage_public_bundle_for_approval` mutated caller batch list when `dest=None` | `R33-C2` | `stage_public_bundle_for_approval` | `test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions` |
| 54 | codex-r32-d `P2-1` | P2 | World snapshot target/resource validation ran before post-cap bounds or skipped envelope upfront | `R33-D` | `validate_world_envelope` + `validate_world_targets` + `validate_world_skill_resources` | `test_r33_d_world_validation_order_and_boundary_c_d_matrix` |
| 55 | codex-r32-d `P2-2` | P2 | Complete C<->D Phase-2/Phase-3/`CONTINUE`/`CONTINUE_OR_ROLLBACK`/post-Phase2-drift/`D->C` matrix missing | `R33-D` | `oracle.py` + `_drift.py` + `round33_d.py` | `test_r33_d_world_validation_order_and_boundary_c_d_matrix` |
| 56 | codex-r32-d `P2-3` | P2 | `c1`/`c4` `MARKDOWN` `LOW` vs `RAW` `HIGH` vs missing-slice and `q25_constraint`/`layer2_condition`/`allowed_channels_summary` parity gaps | `R33-D` | `check_record_risk_policy` + `sp6-change-proposal-oracle.md` | `test_r33_d_legacy_static_low_risk_policy_and_format_twins` |
| 57 | codex-r32-d `P2-4` | P2 | Handover ledger/design provenance & `STATIC` R32 errata incomplete | `R33-Doc` | `sp6-change-proposal-oracle.md` + `sp6-handover-ledger.md` | `sp6-change-proposal-oracle.md` + ledger synced |
| 58 | `e705c587` `P2-1` | P2 | `on_export_completed` returning `False` still left bundle completion ambiguous | `R33-C1` | `publish_approved_bundle` + `verify_post_commit_dispatch` | `test_r33_c_dispatch_clock_cas_false_and_deep_monotonic` |
| 59 | `e705c587` `P2-2` | P2 | Stream B lacked independent option map, `ext_base`, and `9/9` `dormant_recommended` coverage | `R33-B2` | `evaluate_holdout_batch` + `round33_b.py` | `test_r33_b_inactive_work_drift_and_option_oracles` |
| 60 | `e705c587` `P2-3` | P2 | `round32-fix-notes.md` §3 recorded raw working-tree SHA-1s instead of Git Blob SHA-1s at `9d89797c` | `R33-Doc` | `round32-fix-notes.md` §3 | All `42` Git Blob SHA-1s verified via `git rev-parse` |
| 61 | `e705c587` `P2-4` | P2 | `STATIC` recovery `RecoveryScope.CONTINUE` and `CONTINUE_OR_ROLLBACK` grants untested end-to-end | `R33-D` | `_generate_static` + `validate_apply_grant_binding` | `test_r33_d_legacy_static_low_risk_policy_and_format_twins` |

## 2. Grouped Review-Lens Fix Notes

### R33-A

Closes `codex-r32-a` `P2-1`, `P2-2`, `P2-3`, `P2-4`.

#### 1. Invariant

Metrics aggregation must bind each redaction event strictly to deliveries sharing the active `WorkCtx` with channel `WORK`, deduplicate `error_signature` counts per task, enforce full 10-key dictionary/formula parity (including explicit `capture_tier != unavailable` in the `task_observed_outcomes` numerator), and fail closed when oracle markdown or lesson metadata contains malformed headers or duplicate IDs.

#### 2. Sibling Sweep

- Scanned [is_redacted_in_work_ctx](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L70-L82) and [compute_funnel](../../src/superbrain/domain/measurement/metrics/calculator.py#L191-L352) (`red_local = _is_red(sid, o_ctx, None)`): confirmed foreign `WorkCtx` and `DISCOVER` redactions are excluded while same-`WorkCtx` `WORK` redactions are counted.
- Checked [METRIC_DICTIONARY](../../src/superbrain/domain/measurement/metrics/__init__.py#L151-L232), [get_metric_dictionary](../../src/superbrain/application/sp6_report.py#L428-L429), and [_validate_metrics_oracle_markdown](../../tests/domain/test_sp6_review_round33_a.py#L44-L66): verified row completeness, header integrity, nested duplicate checks, and multi-`LessonRef` duplicate ID rejection inside [_compute_lessons](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L278) and [compute_skill_loop](../../src/superbrain/domain/measurement/metrics/calculator.py#L424-L459).
- Audited [sp6-metrics-report-oracle.md](../design/sp6-metrics-report-oracle.md) alongside [test_r33_a_p2_1_fallback_delivery_redaction_six_variants](../../tests/domain/test_sp6_review_round33_a.py#L69-L132), [test_r33_a_p2_2_markdown_json_structure_and_multi_lesson_refs](../../tests/domain/test_sp6_review_round33_a.py#L135-L166), [test_r33_a_p2_3_ap2_full_parity_and_dictionary_keys](../../tests/domain/test_sp6_review_round33_a.py#L169-L200), and [test_r33_a_p2_4_error_signature_dedup_and_capture_tiers](../../tests/domain/test_sp6_review_round33_a.py#L203-L231).

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Stream A computes read-only metrics without durable writes |
| 2. Restore, rollback and migration rewind state | not applicable | Metrics are pure functions over passed records; no restore state |
| 3. Old binaries, old data, version fences | holds | Existing `WorkCtx` and `METRIC_DICTIONARY` field names remain backwards-compatible |
| 4. Every path to the same invariant | fixed here | Unified same-`WorkCtx` `WORK` redaction check and per-task `error_signature` dedup in funnel calculation |
| 5. Concurrency, shutdown and cutoffs | not applicable | Synchronous pure aggregation with no locks or threads |
| 6. Authority, identity and scope | fixed here | Scoped `redacted_by_delivery` strictly to matching `WorkCtx` `WORK` deliveries rather than foreign contexts |
| 7. Fail closed at limits and on the unknown | fixed here | Oracle validator fails closed on duplicate lesson IDs, missing header rows, and malformed cells |
| 8. What actually left, and to whom | holds | No outbound delivery payload is modified by reporting redaction/error telemetry |
| 9. The world outside the daemon | not applicable | Operates solely on in-memory DTOs and parsed oracle markdown |
| 10. Evidence and oracles | fixed here | Enforced full 10-key `get_metric_dictionary()` and exact `task_observed_outcomes` numerator parity |
| 11. The document agrees with itself | fixed here | Aligned `sp6-metrics-report-oracle.md` numerator and redaction formulas with implementation |

### R33-B1

Closes `codex-r32-b1` `P1-1`, `P1-2`, `P2-2`, `P2-3`; `codex-r32-b2` `P1-1`, `P1-2`, `P2-3`, `P2-6`; `codex-r32-b3` `P1-1`, `P1-2`, `P2-1`, `P2-4`.

#### 1. Invariant

Sequential holdout testing must pin an immutable `AlphaSpendingLedger` plan digest across looks whenever `peek_count > 1` or `allowed_peeks > 1`, reject non-boolean or DoS-sized peek inputs (`MAX_PEEK_COUNT = 10**1000`) fail-closed, compute Benjamini-Hochberg thresholds in log space without float underflow, preserve explicit override separation, and isolate decision CIs from display 95% CIs for both benefit and harm.

#### 2. Sibling Sweep

- Checked [require_peek_int](../../src/superbrain/domain/measurement/holdout/_validate.py#L20-L24), [require_nominal_alpha](../../src/superbrain/domain/measurement/holdout/_validate.py#L33-L38), [validate_peeking_fields](../../src/superbrain/domain/measurement/holdout/_validate.py#L41-L67), and [PeekingContext.has_violation_for](../../src/superbrain/domain/measurement/holdout/models.py#L453-L455) against integer bool subclasses, out-of-range nominal alpha, and huge integer string DoS.
- Inspected [AlphaSpendingLedger](../../src/superbrain/domain/measurement/holdout/_stats.py#L163-L206), [compute_alpha_plan_digest](../../src/superbrain/domain/measurement/holdout/_stats.py#L130-L144), [evaluate_peeking_alpha](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127), [peeking_threshold_label](../../src/superbrain/domain/measurement/holdout/_stats.py#L147-L153), and [resolve_peeking_for_batch](../../src/superbrain/domain/measurement/holdout/_stats.py#L218-L252) so explicit `allow_uncorrected_peeking` overrides never discard valid adjusted alpha while unpinned multi-look plans fail closed.
- Audited [log_two_sided_p_upper](../../src/superbrain/domain/measurement/holdout/_stats.py#L291-L300), [bh_significance_map](../../src/superbrain/domain/measurement/holdout/_stats.py#L303-L323), [_evaluate_lesson_preliminary](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308), and [_finalize_lesson_eval](../../src/superbrain/domain/measurement/holdout/evaluator.py#L311-L344) with [test_r33_b_alpha_ledger_and_override_preservation](../../tests/domain/test_sp6_review_round33_b.py#L73-L163) and [test_r33_b_subnormal_logspace_bh_and_ci_p_separation](../../tests/domain/test_sp6_review_round33_b.py#L166-L214).

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Spending state advances monotonically via `AlphaSpendingLedger` before acceptance decisions |
| 2. Restore, rollback and migration rewind state | fixed here | Bound `compute_alpha_plan_digest` across multi-look state so restore or plan swap cannot reset budget |
| 3. Old binaries, old data, version fences | fixed here | Required pinned `planned_look_alphas` on all multi-look configurations (`peek_count > 1` or `allowed_peeks > 1`) |
| 4. Every path to the same invariant | fixed here | Aligned `evaluate_peeking_alpha`, `resolve_peeking_for_batch`, and `_evaluate_lesson_preliminary` |
| 5. Concurrency, shutdown and cutoffs | not applicable | Deterministic sequential arithmetic without concurrent workers |
| 6. Authority, identity and scope | holds | Override flag `allow_uncorrected_peeking` is explicit and never silently discards valid adjusted alpha |
| 7. Fail closed at limits and on the unknown | fixed here | Enforced `MAX_PEEK_COUNT = 10**1000` (str-digit DoS guard), `require_nominal_alpha`, and log-space `bh_significance_map` |
| 8. What actually left, and to whom | not applicable | Holdout statistical gate computes internal promote/hold decisions only |
| 9. The world outside the daemon | not applicable | No filesystem or external daemon clock dependency inside BH/alpha math |
| 10. Evidence and oracles | fixed here | Added `R33_B1..R33_B12` mutations plus subnormal `740/740 vs 0/741` BH oracle tests |
| 11. The document agrees with itself | fixed here | Synced `peeking_threshold_label` diagnostics and multi-look contract wording in `sp6-holdout-design.md` |

### R33-B2

Closes `codex-r32-b1` `P2-1`, `P2-2`; `codex-r32-b2` `P1-3`, `P2-1`, `P2-2`, `P2-5`; `codex-r32-b3` `P2-2`, `P2-3`, `P2-4`; `e705c587` `P2-2`.

#### 1. Invariant

Holdout batch evaluation must detect policy/mode/reference drift across all `WORK` deliveries including inactive ones, validate deserialized `LessonRef` keys recursively in single-pass open-decision resolution, and agree on boundaries with independent assignment, option-comparison, Manski, SRM, exposure-tuple, and dormant-recommendation oracles.

#### 2. Sibling Sweep

- Checked [LessonRef.from_dict](../../src/superbrain/domain/measurement/holdout/models.py#L168-L175) using [require_str_keys](../../src/superbrain/domain/measurement/holdout/_validate.py#L27-L30) plus [_resolve_open_decisions](../../src/superbrain/application/sp6_holdout_report.py#L420-L430), [holdout_evaluation_to_dto](../../src/superbrain/application/sp6_holdout_report.py#L431-L449), and [option_comparison_to_dto](../../src/superbrain/application/sp6_holdout_report.py#L450-L463).
- Verified [evaluate_holdout_batch](../../src/superbrain/domain/measurement/holdout/evaluator.py#L347-L496) surfaces inactive-`WORK` drift in `task_modes`, `task_policy_sigs`, and `task_policy_refs` while excluding inactive deliveries from Option (i)/ITT/BH denominators, and cross-checked [CandidateAssignment](../../src/superbrain/domain/measurement/holdout/models.py#L271-L311) across multi-epoch restore exposure tuples.
- Cross-validated against independent tests in [test_r33_b_inactive_work_drift_and_option_oracles](../../tests/domain/test_sp6_review_round33_b.py#L217-L303) and [test_r33_b_nested_validation_open_decisions_and_bounds](../../tests/domain/test_sp6_review_round33_b.py#L306-L391) (`9/9` `dormant_recommended`, `29/30`, SRM, 1-row flip, Manski, `ext_base`).

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Batch evaluation consumes immutable assignment/observation snapshots |
| 2. Restore, rollback and migration rewind state | fixed here | Covered multi-epoch restore exposure tuples and Assignment Option (i)/(ii) consistency |
| 3. Old binaries, old data, version fences | fixed here | Enforced `require_str_keys` recursively in `LessonRef.from_dict` on deserialized payloads |
| 4. Every path to the same invariant | fixed here | Included inactive `WORK` deliveries in drift checks (`task_modes`, `task_policy_sigs`, `task_policy_refs`) |
| 5. Concurrency, shutdown and cutoffs | holds | Single-pass `_resolve_open_decisions` eliminates order-dependent multi-pass state drift |
| 6. Authority, identity and scope | holds | Option (i)/(ii) assignment oracle pins lesson scope and epoch before outcome attribution |
| 7. Fail closed at limits and on the unknown | fixed here | Bounded boundary behavior at SRM, `29/30`, 1-row flip, read-ack, Manski, and CI-only vs adj-p-only cases |
| 8. What actually left, and to whom | fixed here | Inactive `WORK` delivery policy drift is surfaced even when excluded from outcome/ITT denominators |
| 9. The world outside the daemon | not applicable | Holdout batch oracle does not interact directly with external processes |
| 10. Evidence and oracles | fixed here | Built independent seeded option-swap oracle, `ext_base`, derived twins, and `9/9` `dormant_recommended` witnesses |
| 11. The document agrees with itself | fixed here | Reconciled `sp6-holdout-design.md` Option (i)/(ii) & inactive-`WORK` clauses with tests |

### R33-C1

Closes `codex-r32-c1` `P1-1`, `P1-2`, `P1-3`, `P1-4`, `P2-3`, `P2-5`; `codex-r32-c2` `P1-1`, `P1-2`, `P2-5`, `P2-8`; `codex-r32-d` `P1-2`, `P1-3`; `e705c587` `P2-1`.

#### 1. Invariant

Public bundle publication must require a `dispatch_now_fn` whenever `emit_fn` is present, verify post-clock re-read equality, deep `_monotonic_pol_lock` invariants (covering sibling intents, revocations, latch-clear nonces, `o1`, `repo`, and `used_nonces`), and strict `True` returns from both CAS and `on_export_completed` before reporting completion, while preserving closure signatures and original creation timestamps across warm restores.

#### 2. Sibling Sweep

- Inspected the mandatory 4-hook emit lifecycle (`on_before_export_emit`, `emit_fn`, `dispatch_now_fn`, `on_export_completed`) in [publish_approved_bundle](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425), [verify_post_commit_dispatch](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L287-L322), [_monotonic_pol_lock](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L350-L403), [read_post_emit_state_for_completion](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), and [refresh_monotonic_post_commit_state](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L425-L445).
- Checked warm-restore and revocation paths in [_skills_closure_signature](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L210-L219), [_merge_same_seq_intents](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L226-L261), [merge_export_intents_on_restore](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280), and [ExternalPublishedRegistry.record_received](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L176-L183).
- Verified positive and failure-mode witnesses in [test_r33_c_dispatch_clock_cas_false_and_deep_monotonic](../../tests/domain/test_sp6_review_round33_c.py#L79-L243), [test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine](../../tests/domain/test_sp6_review_round33_c.py#L246-L326), and `R33_C5..R33_C14`, `R33_C17` mutations.

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Mandated `dispatch_now_fn`, post-clock re-read equality, and `cas_ok is True` / `on_export_completed is True` before `completed=True` |
| 2. Restore, rollback and migration rewind state | fixed here | Deepened `_monotonic_pol_lock` (sibling intents, revocations, latch-clear nonce, `o1`/`repo`, `used_nonces`) and warm closure signatures |
| 3. Old binaries, old data, version fences | fixed here | Preserved `orig_side.created_at` on warm restore merges and required strict schema signatures across epochs |
| 4. Every path to the same invariant | fixed here | Checked dispatch, CAS, `on_export_completed`, and warm-restore invariants across publish and recovery entry points |
| 5. Concurrency, shutdown and cutoffs | fixed here | Performed `refresh_monotonic_post_commit_state` atomically under post-commit verification without releasing stale lock assumptions |
| 6. Authority, identity and scope | fixed here | Bound `used_nonces`, `o1`, and `repo` identity into `_monotonic_pol_lock` and post-clock state re-read |
| 7. Fail closed at limits and on the unknown | fixed here | Treated non-`bool` or `False` CAS/`on_export_completed` return as `completed=False` fail-closed |
| 8. What actually left, and to whom | fixed here | Verified filtered quarantine and positive `revoked_public_ids` remain monotonic through warm restore |
| 9. The world outside the daemon | fixed here | Re-read storage after external `dispatch_now_fn` wall-clock advance to detect concurrent world changes |
| 10. Evidence and oracles | fixed here | Killed `R33_C5..R33_C14` and `R33_C17` mutations with positive/negative twins for every hook failure mode |
| 11. The document agrees with itself | fixed here | Aligned `sp6-public-bundle-revocation.md` and handover ledger with 4-hook emit and CAS semantics |

### R33-C2

Closes `codex-r32-c1` `P2-1`, `P2-2`; `codex-r32-c2` `P1-3`, `P2-1`, `P2-2`, `P2-3`, `P2-4`, `P2-7`, `P2-8`; `codex-r32-d` `P1-4`.

#### 1. Invariant

Bundle staging, manifest scrubbing, snapshot bounding, archive registration, and history reconciliation must validate nested lineage and `FilterPolicy` before inspecting candidate data, cap adversarial sequence traversal without state leaks or caller mutation, enforce `validate_archive_bijection`, and clear all 7 result fields plus approval subject IDs fail-closed on post-commit error or leak.

#### 2. Sibling Sweep

- Checked [validate_skill_candidate_lineage](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L81-L88) (including nested `LineageRef.source` on [SkillCandidate](../../src/superbrain/domain/improvement/public_bundle/models.py#L251-L280)), [snapshot_bounded](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L54-L69) at cap `257`, and [validate_archive_bijection](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L91-L113) invoked by [ExternalPublishedRegistry](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L159-L183).
- Inspected [are_observed_manifests_privacy_clean](../../src/superbrain/application/_sp6_bundle_helpers.py#L265-L315) (`FilterPolicy` checked before `_chk_manifests`) and [_op_result](../../src/superbrain/application/sp6_public_bundle.py#L208-L224), [stage_public_bundle_for_approval](../../src/superbrain/application/sp6_public_bundle.py#L227-L262) (`dest=None` immutability), [publish_public_bundle_checked](../../src/superbrain/application/sp6_public_bundle.py#L265-L367), and [reconcile_public_bundle_history](../../src/superbrain/application/sp6_public_bundle.py#L396-L440) (`approval_subject_id=None` on leak).
- Verified [DEFAULT_OPEN_POLICY_DECISIONS](../../src/superbrain/application/_sp6_bundle_dtos.py#L46-L57) parity and fail-closed witnesses in [test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions](../../tests/domain/test_sp6_review_round33_c.py#L329-L492).

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Cleared all 7 mutable fields on `_op_result` upon post-commit IO error so partial failure leaves zero leaked state |
| 2. Restore, rollback and migration rewind state | fixed here | Added `validate_archive_bijection` in `ExternalPublishedRegistry` and `DEFAULT_OPEN_POLICY_DECISIONS` dict parity |
| 3. Old binaries, old data, version fences | fixed here | Validated `FilterPolicy` prior to `_chk_manifests` across both fresh and restored manifests |
| 4. Every path to the same invariant | fixed here | Applied identical `validate_skill_candidate_lineage` and `LineageRef.source` checks to top-level and nested candidates |
| 5. Concurrency, shutdown and cutoffs | not applicable | Staging, snapshot bounding, and reconciliation execute sequentially without background workers |
| 6. Authority, identity and scope | fixed here | Cleared `approval_subject_id=None` on `reconcile_public_bundle_history` leak condition and avoided mutating caller batch when `dest=None` |
| 7. Fail closed at limits and on the unknown | fixed here | Stopped `snapshot_bounded` cleanly at item `257` and rejected `_FailIterTuple`/`_GrowSeq` growth bombs |
| 8. What actually left, and to whom | fixed here | Rejected nested unguarded `LineageRef.source` references before public staging or export |
| 9. The world outside the daemon | fixed here | Guarded caller-owned lists (`dest=None`) and adversarial iterables from corrupting staging snapshots |
| 10. Evidence and oracles | fixed here | Verified `R33_C1..R33_C4`, `R33_C15`, and `R33_C16` mutations (`6/6` killed) plus `round33_c.py` positive+negative pairs |
| 11. The document agrees with itself | fixed here | Updated `sp6-public-bundle-revocation.md` bijection, clearing, and `FilterPolicy`-first ordering descriptions |

### R33-D

Closes `codex-r32-c1` `P2-4`; `codex-r32-c2` `P2-6`; `codex-r32-d` `P1-1`, `P2-1`, `P2-2`, `P2-3`; `e705c587` `P2-4`.

#### 1. Invariant

Proposal generation, drift detection, and recovery grant validation must validate `WorldSnapshot` envelopes upfront and targets/resources post-cap, enforce `check_record_risk_policy` uniformly across `c1`/`c4` `RAW`/unsliced records regardless of `LOW` risk labeling, and isolate complete Stream C<->D Phase-2, Phase-3, `CONTINUE`, `CONTINUE_OR_ROLLBACK`, and post-Phase-2 drift transitions.

#### 2. Sibling Sweep

- Checked [validate_world_envelope](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L78-L82), [validate_world_targets](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L85-L88), [validate_world_skill_resources](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L91-L95), and [check_record_risk_policy](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L98-L111) across [detect_policy_and_target_drift](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L114-L188) and [validate_apply_grant_binding](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L254-L321).
- Audited [_check_targets_at_generation](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L124-L149), [_generate_static](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336), [issue_recovery_grant](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L241-L283), [approve_proposal](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L286-L336), [apply_proposal](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L339-L400), and [build_apply_challenge](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L465-L489).
- Verified channel policy parity (`q25_constraint`, `layer2_condition`, `allowed_channels_summary`), `STATIC` `CONTINUE`/`CONTINUE_OR_ROLLBACK`, and C<->D transitions in [test_r33_d_legacy_static_low_risk_policy_and_format_twins](../../tests/domain/test_sp6_review_round33_d.py#L71-L138) and [test_r33_d_world_validation_order_and_boundary_c_d_matrix](../../tests/domain/test_sp6_review_round33_d.py#L141-L266).

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Proposal approval, challenge, and apply steps pin grant/challenge hashes before applying world updates |
| 2. Restore, rollback and migration rewind state | fixed here | Verified Phase-2/Phase-3, `CONTINUE`, `CONTINUE_OR_ROLLBACK`, post-Phase2 drift, and `D->C` rollback transitions |
| 3. Old binaries, old data, version fences | fixed here | Rejected legacy `LOW`-risk `c1`/`c4` `RAW`/unsliced records via `check_record_risk_policy` in both drift and grant paths |
| 4. Every path to the same invariant | fixed here | Unified `check_record_risk_policy` enforcement in `detect_policy_and_target_drift`, `validate_apply_grant_binding`, and `_generate_static` |
| 5. Concurrency, shutdown and cutoffs | not applicable | Deterministic synchronous validation without locks or worker threads |
| 6. Authority, identity and scope | fixed here | Enforced C<->D recovery grant scope (`CONTINUE`, `CONTINUE_OR_ROLLBACK`) and target binding against world snapshots |
| 7. Fail closed at limits and on the unknown | fixed here | Validated `validate_world_envelope` upfront and `validate_world_targets`/`validate_world_skill_resources` after `>1024` caps |
| 8. What actually left, and to whom | fixed here | Prevented `c1`/`c4` `RAW` or unsliced channel records (even labeled `LOW`) from leaking into proposals |
| 9. The world outside the daemon | fixed here | Captured external world drift between Phase-2 approval and Phase-3 apply across isolated `round33_d.py` matrices |
| 10. Evidence and oracles | fixed here | Killed `R33_D1..R33_D5` mutations (`5/5`) and verified `q25_constraint`, `layer2_condition`, and `allowed_channels_summary` parity |
| 11. The document agrees with itself | fixed here | Synced `sp6-change-proposal-oracle.md` and `sp6-handover-ledger.md` with `check_record_risk_policy` and grant scopes |

### R33-Doc

Closes `codex-r32-a` `P2-5`, `P2-6`; `codex-r32-b2` `P2-4`; `codex-r32-b3` `P2-5`; `codex-r32-c1` `P2-6`; `codex-r32-c2` `P2-9`; `codex-r32-d` `P2-4`; `e705c587` `P2-3`.

#### 1. Invariant

Every design specification, handover ledger entry, historical fix-note erratum, Git Blob SHA-1 manifest, and disclosed contract tightening must match the exact committed `src/`/`tests/` state, pass portability and AST anchor checks without unverified provenance claims, and reside exclusively in Commit R33-2 `docs/` without contaminating `src/` or `tests/`.

#### 2. Sibling Sweep

- Updated all `5` design docs ([sp6-metrics-report-oracle.md](../design/sp6-metrics-report-oracle.md), [sp6-holdout-design.md](../design/sp6-holdout-design.md), [sp6-public-bundle-revocation.md](../design/sp6-public-bundle-revocation.md), [sp6-change-proposal-oracle.md](../design/sp6-change-proposal-oracle.md), [sp6-handover-ledger.md](../design/sp6-handover-ledger.md)) to `118` files / `69` `.py` / `186` tests across `33` test files.
- Reconciled historical errata in [round27](./2026-12-06-sp6-round27-fix-notes.md), [round30](./2026-12-06-sp6-round30-fix-notes.md), [round31](./2026-12-06-sp6-round31-fix-notes.md), and [round32](./2026-12-06-sp6-round32-fix-notes.md) (including replacing all `42` raw SHA-1s in R32 §3 with `git rev-parse 9d89797c:<path>` Git Blob SHA-1s and correcting R31 `37` vs `218` mypy scope).
- Resynced `181` AST anchor links across `round20..32` fix notes and recorded the `4` Disclosed Contract Tightenings below.

#### 3. Lens Table

| Lens | Status | Reason |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Documentation and provenance tables have no runtime durable commit steps |
| 2. Restore, rollback and migration rewind state | fixed here | Corrected historical Git Blob SHA-1s (`9d89797c` x `42`) and R32-2 `15`-doc list across ledger and fix notes |
| 3. Old binaries, old data, version fences | fixed here | Explicitly disclosed all 4 contract tightenings affecting prior tests (`round18`/`23_ab`, `round31_ab`, `round32_ab`, 13 C-tests) |
| 4. Every path to the same invariant | fixed here | Regenerated all `181` shifted AST line-range anchors across `round20..32` fix notes and verified all design doc links |
| 5. Concurrency, shutdown and cutoffs | not applicable | Static markdown docs with no concurrency semantics |
| 6. Authority, identity and scope | fixed here | Recorded exact commit split (`7aef0291` code/tests vs Commit R33-2 `docs/`-only) and `graphify-out/` exclusion |
| 7. Fail closed at limits and on the unknown | fixed here | Added `task_observed_outcomes` numerator & SHA-1 parity assertions to `check_docs_portability.py` |
| 8. What actually left, and to whom | holds | Sanitized workspace/file-URI paths and enforced pure LF across all `docs/` and Codex review bundles |
| 9. The world outside the daemon | holds | Rebuilt `graphify-out/` after R33-2 and left workspace dirty/temporary directories unstaged |
| 10. Evidence and oracles | fixed here | Embedded verbatim RED->GREEN, `39/39` killed mutation receipt, and C1/C2 gate receipts |
| 11. The document agrees with itself | fixed here | Audited all 5 design docs + 11 updated review fix-note docs for zero cross-clause contradictions |

## 3. Verbatim Commit R33-1 (`7aef0291`) Manifest (`47` Files)

| File | Git Blob SHA-1 (`7aef0291`) | Lines | CR |
| --- | --- | ---: | ---: |
| `src/superbrain/application/_sp6_bundle_helpers.py` | `c4dabb69cb1c9570b4effd26b50dd55fa9e76533` | 420 | 0 |
| `src/superbrain/application/sp6_holdout_report.py` | `b8f22d6b6144bd0e1a37bffa5386406447a8aa58` | 497 | 0 |
| `src/superbrain/application/sp6_public_bundle.py` | `d3eaf9b18017349b5eed63831039e7980f4b504b` | 440 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/_drift.py` | `4c3caa21c46984a8b0f7ef170517af73a43c56b5` | 372 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/generator.py` | `00b9a9d227de680a19a1cce683490318ae1c6281` | 447 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/oracle.py` | `33dab46b9c9479487646d8dee7fcee438de51480` | 489 | 0 |
| `src/superbrain/domain/improvement/public_bundle/_guards.py` | `a76364efc15e3294cb2118b7174f4492eb2c9b28` | 280 | 0 |
| `src/superbrain/domain/improvement/public_bundle/_publish_verify.py` | `532643204d1f8f1f2bea9f2052dfa4d1bb227445` | 445 | 0 |
| `src/superbrain/domain/improvement/public_bundle/exporter.py` | `bcadcccbacceb1d33e39de13d9af8c7dc39818e3` | 425 | 0 |
| `src/superbrain/domain/improvement/public_bundle/models.py` | `dca04fcc31ae8a0ef5a3b9f1b80b43bd5556ed25` | 497 | 0 |
| `src/superbrain/domain/measurement/holdout/__init__.py` | `4325aa7160680cecba2c19c257e7e7e209e466c8` | 101 | 0 |
| `src/superbrain/domain/measurement/holdout/_stats.py` | `b29e2f80e1093b96e2fb5429a710ea841eead7d4` | 344 | 0 |
| `src/superbrain/domain/measurement/holdout/_validate.py` | `14b1a914766c13cd564b8747703da5a9381868b1` | 273 | 0 |
| `src/superbrain/domain/measurement/holdout/evaluator.py` | `8ebf65585ccaa1ee8e41d169bb368bf047e3d028` | 496 | 0 |
| `src/superbrain/domain/measurement/holdout/models.py` | `4d90d0abf75375c0d9bc22113dc021f1c523aba1` | 497 | 0 |
| `src/superbrain/domain/measurement/metrics/__init__.py` | `124717205590fc8c06d262c75d4ee1ed7f2a5e17` | 406 | 0 |
| `src/superbrain/domain/measurement/metrics/_funnel_helpers.py` | `cdd7642404aa2fff0e448b6992a754cf77c41b21` | 124 | 0 |
| `src/superbrain/domain/measurement/metrics/calculator.py` | `ceabb0c58c769bc37afcdc42c2815d27e535012c` | 494 | 0 |
| `tests/domain/test_sp6_holdout_oracle.py` | `949e54cbf19153a266b4ade887ed98296b9dc2a3` | 500 | 0 |
| `tests/domain/test_sp6_public_bundle_oracle.py` | `90a8023cc5de9f606cd37155781cb0824f300b02` | 500 | 0 |
| `tests/domain/test_sp6_review_remediations.py` | `2b2b85b318505c4a8b65fa83aecbc840c59970aa` | 487 | 0 |
| `tests/domain/test_sp6_review_round15.py` | `13429ae7727f225e34f682a5158c22cb0505d681` | 471 | 0 |
| `tests/domain/test_sp6_review_round18.py` | `e071ed1665e8b32de390d325258857ee56f1e459` | 172 | 0 |
| `tests/domain/test_sp6_review_round19_cd.py` | `0ae43b487c00ff12ba24e2a6142b8cd25cc348c3` | 416 | 0 |
| `tests/domain/test_sp6_review_round2.py` | `f862593ab8a4d4559ead6313807671d02edc3d55` | 436 | 0 |
| `tests/domain/test_sp6_review_round20_cd.py` | `1019e7155acaff836a8b41c1ebe32de8463e6264` | 407 | 0 |
| `tests/domain/test_sp6_review_round22_cd.py` | `b2472d9db3307de0d5004d792a683ce296678862` | 392 | 0 |
| `tests/domain/test_sp6_review_round23_ab.py` | `828ce4f11e4452cf1ea30835c5c0ae85e606db90` | 340 | 0 |
| `tests/domain/test_sp6_review_round23_cd.py` | `5cb27b34ed064db9827630a857d477e1cb8da7e7` | 498 | 0 |
| `tests/domain/test_sp6_review_round3.py` | `3aa3b3738c1746085b38fd5af968089850078389` | 196 | 0 |
| `tests/domain/test_sp6_review_round30_cd.py` | `0e0cb8b1135a554078d50b6bf72dfbb4e8f97782` | 499 | 0 |
| `tests/domain/test_sp6_review_round31_ab.py` | `90fd55b48108156b263902b07c01971c8a2b6feb` | 425 | 0 |
| `tests/domain/test_sp6_review_round31_cd.py` | `6092b6d2d136fc9d471f45c5a563423730a65e8a` | 496 | 0 |
| `tests/domain/test_sp6_review_round32_ab.py` | `9ed11dac87f3457c992cf9c6385dc0eff4279d82` | 389 | 0 |
| `tests/domain/test_sp6_review_round32_cd.py` | `fd40369fe68f75f987cb117cbc3d1116cde6edea` | 494 | 0 |
| `tests/domain/test_sp6_review_round33_a.py` | `c209423893770f1efa10551a0b5316d8639d0a98` | 231 | 0 |
| `tests/domain/test_sp6_review_round33_b.py` | `1d4e956b7c8304d6effb68a83c97beb8716399a5` | 391 | 0 |
| `tests/domain/test_sp6_review_round33_c.py` | `221eba41e8a62fab031cecb0cd0d63b1c561a0a4` | 492 | 0 |
| `tests/domain/test_sp6_review_round33_d.py` | `9c378d580bd01aebea3c4d0fff58461174bce35d` | 266 | 0 |
| `tests/domain/test_sp6_review_round4.py` | `a5a7d92d29bfd53cea62889029b16e6d20c9688d` | 387 | 0 |
| `tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json` | `de1bbfcfa30a7095e356b8351a1b07f47d757509` | 23667 | 0 |
| `tests/fixtures/sp6/holdout/edge_invariants_restore_epoch_and_dedup.json` | `0f43fd9c89993404ffaacdda8e9a3777627b82e9` | 10231 | 0 |
| `tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json` | `d4ccd278fc0a12e9b9bf310c69c7148bc3f7c5a1` | 1866 | 0 |
| `tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json` | `827d4d9f773ac68d64671a10bb9532857a9dff21` | 327 | 0 |
| `tests/fixtures/sp6/metrics/passive_missing_capture_flags.json` | `cde17abdf397664261b4ee4009aac49124789fe2` | 269 | 0 |
| `tests/fixtures/sp6/proposal_gen/eligibility_matrix.json` | `d93df9c4a50a5af5ab6227c0a59f5ca0c878ed6b` | 424 | 0 |
| `tests/fixtures/sp6/public_bundle/revocation_crash_restore_cases.json` | `256a0490449c16329efe99f7f2a336881a1500fa` | 241 | 0 |

## 4. Disclosed Contract Tightenings & Commit R33-2 (`16`-Doc) Manifest

#### Disclosed Contract Tightenings

1. **`redacted_by_delivery` & `redacted_by_work_ctx` Scope (`test_sp6_review_round18.py`, `test_sp6_review_round23_ab.py`):** Restricted matching in [compute_funnel](../../src/superbrain/domain/measurement/metrics/calculator.py#L191-L352) (`red_local = _is_red(sid, o_ctx, None)`) strictly to same-`WorkCtx` `WORK` deliveries; pre-existing foreign-context and `DISCOVER` redaction assertions were updated with paired same-`WorkCtx` `WORK` redaction witnesses.
2. **Inactive `WORK` Delivery Drift Visibility (`test_sp6_review_round31_ab.py` lines 305-355):** Inactive `WORK` deliveries now participate in `task_modes`, `task_policy_sigs`, and `task_policy_refs` drift checks (while staying excluded from Option (i)/ITT/BH denominators); `test_sp6_review_round31_ab.py` was updated with a `seed=7` positive twin.
3. **Mandatory Pinned `planned_look_alphas` on Multi-Look (`test_sp6_review_round32_ab.py` lines 221-229):** [evaluate_peeking_alpha](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127) now mandates pinned `planned_look_alphas` for any multi-look study (`peek_count > 1 or allowed_peeks > 1`) when `allow_uncorrected_peeking=False`; updated the unpinned multi-look twin in `test_sp6_review_round32_ab.py`.
4. **Mandatory `dispatch_now_fn` When `emit_fn` Is Provided (`exporter.py`, `_publish_verify.py`, `13` pre-R33 C tests):** `dispatch_now_fn` is required whenever `emit_fn is not None`; `13` pre-R33 test suites (`test_sp6_public_bundle_oracle.py`, `test_sp6_review_remediations.py`, `test_sp6_review_round2.py`, `test_sp6_review_round3.py`, `test_sp6_review_round4.py`, `test_sp6_review_round15.py`, `test_sp6_review_round19_cd.py`, `test_sp6_review_round20_cd.py`, `test_sp6_review_round22_cd.py`, `test_sp6_review_round23_cd.py`, `test_sp6_review_round30_cd.py`, `test_sp6_review_round31_cd.py`, `test_sp6_review_round32_cd.py`) were updated to pass explicit `dispatch_now_fn`.

#### Commit R33-2 (`docs/` Only) Manifest (`16` Files)

- `docs/design/sp6-change-proposal-oracle.md`
- `docs/design/sp6-handover-ledger.md`
- `docs/design/sp6-holdout-design.md`
- `docs/design/sp6-metrics-report-oracle.md`
- `docs/design/sp6-public-bundle-revocation.md`
- `docs/reviews/2026-12-06-sp6-round20-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round21-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round22-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round23-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round27-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round28-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round29-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round30-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round31-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round32-fix-notes.md`
- `docs/reviews/2026-12-06-sp6-round33-fix-notes.md`

## 5. Verbatim Round-33 RED -> GREEN Probe Receipt (`red-green-r33.txt`)

```text
BASE_COMMIT: 7ce355e0e51fe21bb41817c7c8bb44fa1dfe19c3 (tree 49d9b3d577a5f63e5035d3312a5bf500bed7af7c)
C1_COMMIT:   7aef02914e2831a7aaf0fe0be6d8a5e671cb9828 (tree ed4dcb745339be0f061cabe79f363e9e024f8f16)

=== 1. ISOLATED BEHAVIORAL PROBES (RED ON BASE 7ce355e0 vs GREEN ON C1 7aef0291:src) ===
[RED @ 7ce355e0:src] R33_A_discover_and_foreign_ctx_redaction: RED (FAIL rc=1) |     sl = next(s for s in res.skill_slices if s.skill_ref == sk) / StopIteration
[RED @ 7ce355e0:src] R33_A_skill_loop_dedup_sigs: RED (FAIL rc=1) |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ / AssertionError: un-deduped repeat error_signatures: ErrorSignatureBeforeAfterRow(repo_id='r1', harness_id='claude', error_signature='sig-x', before_tasks=2, before_repeat_tasks=2, before_repeat_rate=1.0, after_tasks=0, after_repeat_tasks=0, after_repeat_rate=None, status=<MetricStatus.INSUFFICIENT_DATA: 'insufficient_data'>, claim_label=<ClaimLabel.CORRELATIONAL: 'tương quan'>)
[RED @ 7ce355e0:src] R33_B_multilook_unplanned_ledger_and_subnormal: RED (FAIL rc=1) |            ^^^^^^^^^^^ / AssertionError: unplanned multi-look allowed without planned_look_alphas
[RED @ 7ce355e0:src] R33_B_inactive_work_drift_and_nested_keys: RED (FAIL rc=1) |     raise Failed(msg=reason, pytrace=pytrace) / Failed: DID NOT RAISE BrainError
[RED @ 7ce355e0:src] R33_C_mandatory_clock_cas_false_warm_created_at: RED (FAIL rc=1) |     raise Failed(msg=reason, pytrace=pytrace) / Failed: DID NOT RAISE BrainError
[RED @ 7ce355e0:src] R33_D_legacy_static_raw_drift_and_cap_order: RED (FAIL rc=1) |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ / AssertionError: legacy LOW RAW bypassed drift: None

[GREEN @ working:src] R33_A_discover_and_foreign_ctx_redaction: GREEN (PASS)
[GREEN @ working:src] R33_A_skill_loop_dedup_sigs: GREEN (PASS)
[GREEN @ working:src] R33_B_multilook_unplanned_ledger_and_subnormal: GREEN (PASS)
[GREEN @ working:src] R33_B_inactive_work_drift_and_nested_keys: GREEN (PASS)
[GREEN @ working:src] R33_C_mandatory_clock_cas_false_warm_created_at: GREEN (PASS)
[GREEN @ working:src] R33_D_legacy_static_raw_drift_and_cap_order: GREEN (PASS)

=== 2. PYTEST SUITE ON BASE (7ce355e0:src) vs WORKING:src FOR ROUND-33 TESTS ===
[PYTEST RED @ 7ce355e0:src] rc=1
F..FFFFFFFFFF                                                            [100%]
================================== FAILURES ===================================
__________ test_r33_a_p2_1_fallback_delivery_redaction_six_variants ___________
tests\domain\test_sp6_review_round33_a.py:96: in test_r33_a_p2_1_fallback_delivery_redaction_six_variants
    sl = next(s for s in res.skill_slices if s.skill_ref == sk)
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   StopIteration
___________ test_r33_a_p2_4_error_signature_dedup_and_capture_tiers ___________
tests\domain\test_sp6_review_round33_a.py:222: in test_r33_a_p2_4_error_signature_dedup_and_capture_tiers
    assert by_sig["sig-x"].before_tasks == 2 and by_sig["sig-x"].before_repeat_tasks == 1
E   AssertionError: assert (3 == 2)
E    +  where 3 = ErrorSignatureBeforeAfterRow(repo_id='r1', harness_id='claude', error_signature='sig-x', before_tasks=3, before_repeat...ne, status=<MetricStatus.INSUFFICIENT_DATA: 'insufficient_data'>, claim_label=<ClaimLabel.CORRELATIONAL: 'tương quan'>).before_tasks
______________ test_r33_b_alpha_ledger_and_override_preservation ______________
tests\domain\test_sp6_review_round33_b.py:82: in test_r33_b_alpha_ledger_and_override_preservation
    ledger = ho.AlphaSpendingLedger()
             ^^^^^^^^^^^^^^^^^^^^^^
E   AttributeError: module 'superbrain.domain.measurement.holdout' has no attribute 'AlphaSpendingLedger'
____________ test_r33_b_subnormal_logspace_bh_and_ci_p_separation _____________
tests\domain\test_sp6_review_round33_b.py:173: in test_r33_b_subnormal_logspace_bh_and_ci_p_separation
    z_sub = hs.two_proportion_abs_z(740, 740, 0, 741)
            ^^^^^^^^^^^^^^^^^^^^^^^
E   AttributeError: module 'superbrain.domain.measurement.holdout._stats' has no attribute 'two_proportion_abs_z'. Did you mean: 'two_proportion_p_value'?
______________ test_r33_b_inactive_work_drift_and_option_oracles ______________
tests\domain\test_sp6_review_round33_b.py:235: in test_r33_b_inactive_work_drift_and_option_oracles
    assert ev.num_hypotheses_tested == 1 and "inconsistent_task_assignment" in ev.pipeline_violations
E   AssertionError: assert (3 == 1)
E    +  where 3 = HoldoutBatchEvaluation(deployment_mode=<DeploymentMode.MULTI_USER: 'multi_user'>, num_hypotheses_tested=3, evaluations...handoff_count=0, excluded_skill_count=0, excluded_inactive_count=1, excluded_non_focal_count=0, pipeline_violations=()).num_hypotheses_tested
___________ test_r33_b_nested_validation_open_decisions_and_bounds ____________
tests\domain\test_sp6_review_round33_b.py:312: in test_r33_b_nested_validation_open_decisions_and_bounds
    with pytest.raises(BrainError):
         ^^^^^^^^^^^^^^^^^^^^^^^^^
E   Failed: DID NOT RAISE BrainError
___________ test_r33_c_dispatch_clock_cas_false_and_deep_monotonic ____________
tests\domain\test_sp6_review_round33_c.py:88: in test_r33_c_dispatch_clock_cas_false_and_deep_monotonic
    with pytest.raises(BrainError, match="dispatch_now_fn required before emit_fn"):
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   AssertionError: Regex pattern did not match.
E     Expected regex: 'dispatch_now_fn required before emit_fn'
E     Actual message: 'invalid_input: approval_invalid'
___ test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine ____
tests\domain\test_sp6_review_round33_c.py:319: in test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine
    rest_pol, _ = pb.restore_policy_store(live_caller, pb.LockHwmState(export_sequence_hwm=1), rec_canon)
                  ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
<temp-wt>\src\superbrain\domain\improvement\public_bundle\revocation.py:416: in restore_policy_store
    merged_intents = (merge_export_intents_on_restore(live_policy.export_intents, backup_policy.export_intents)
                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
<temp-wt>\src\superbrain\domain\improvement\public_bundle\_guards.py:196: in merge_export_intents_on_restore
    chosen = _merge_same_seq_intents(live_r, bkp_r, seq) if (live_r is not None and bkp_r is not None) else (
             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
<temp-wt>\src\superbrain\domain\improvement\public_bundle\_guards.py:167: in _merge_same_seq_intents
    raise BrainError(ErrorCode.INTEGRITY_FAILURE, "duplicate bundle_sequence across restored export_intents")
E   superbrain.core.errors.BrainError: integrity_failure: duplicate bundle_sequence across restored export_intents
_____ test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions _____
tests\domain\test_sp6_review_round33_c.py:358: in test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions
    assert out_io is not None and not dto_io.leak_scan_passed and dto_io.destination is None
E   AssertionError: assert (PublishLifecycleOutcome(export_id='exp-io', policy=PolicyBundleState(store_id='st-c', owner_id='dan', trust_generation...d', content_bytes=b'# Clean\nSafe body.\n'),), archive_version='superbrain-public-bundle-archive-v1'), completed=False) is not None and not True)
E    +  where True = PublicBundleOperationResult(outcome='intent_committed_unemitted', reject_code=None, error_code='pre_emit_state_error',...C446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344', base_commit='ea38307d415a539d7c2194e62f6ecb25585cb760').leak_scan_passed
__________ test_r33_d_legacy_static_low_risk_policy_and_format_twins __________
tests\domain\test_sp6_review_round33_d.py:106: in test_r33_d_legacy_static_low_risk_policy_and_format_twins
    assert pg_drift.check_record_risk_policy(bad_rec) is not None
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   AttributeError: module 'superbrain.domain.improvement.proposal_gen._drift' has no attribute 'check_record_risk_policy'
__________ test_r33_d_world_validation_order_and_boundary_c_d_matrix __________
tests\domain\test_sp6_review_round33_d.py:156: in test_r33_d_world_validation_order_and_boundary_c_d_matrix
    pg.evaluate_proposal_generation(req_c1, w_bad_t, now=_NOW)
<temp-wt>\src\superbrain\domain\improvement\proposal_gen\generator.py:435: in evaluate_proposal_generation
    return _generate_static(request, world, norm_paths, uses_capture, evidence_keys, prop_id, msg_nonce, expiry)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
<temp-wt>\src\superbrain\domain\improvement\proposal_gen\generator.py:277: in _generate_static
    snap_code, snap_reason = _check_targets_at_generation(request.targets, norm_paths, world)
                             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
<temp-wt>\src\superbrain\domain\improvement\proposal_gen\generator.py:125: in _check_targets_at_generation
    (e.target_root, e.normalized_rel_path): e for e in world.targets
     ^^^^^^^^^^^^^
E   AttributeError: 'str' object has no attribute 'target_root'
=========================== short test summary info ===========================
FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_1_fallback_delivery_redaction_six_variants
FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_4_error_signature_dedup_and_capture_tiers
FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation
FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_subnormal_logspace_bh_and_ci_p_separation
FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_inactive_work_drift_and_option_oracles
FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_nested_validation_open_decisions_and_bounds
FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic
FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine
FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions
FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_legacy_static_low_risk_policy_and_format_twins
FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_world_validation_order_and_boundary_c_d_matrix
11 failed, 2 passed in 0.44s

[PYTEST GREEN @ working:src] rc=0
.............                                                            [100%]
13 passed in 0.58s
```

## 6. Verbatim Round-33 Mutation Receipt (`mutation-receipts-r33.txt`)

```text
MUTATION_SWEEP_ON_COMMIT: 7aef02914e2831a7aaf0fe0be6d8a5e671cb9828 (tree ed4dcb745339be0f061cabe79f363e9e024f8f16)
BASELINE_PYTEST_RC: 0 (13 passed in 0.75s)
TOTAL_MUTATIONS: 39

### R33_A1_task_observed_outcomes_def | KILLED | src/superbrain/domain/measurement/metrics/__init__.py:193 | rc=1
  - Orig: '"complete known outcomes (capture_tier != unavailable)"'
  - Mut:  '"complete verified outcomes"'
  - Fail: FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_4_error_signature_dedup_and_capture_tiers | E   AssertionError: assert 'complete verified outcomes' == 'complete kno... unavailable)'

### R33_A2_redacted_by_delivery_work_only | KILLED | src/superbrain/domain/measurement/metrics/calculator.py:204 | rc=1
  - Orig: 'redacted_by_delivery = {d.delivery_id: frozenset(d.redacted_skill_ids)\n                            for d in work_d.values() if d.redacted_skill_ids}'
  - Mut:  'redacted_by_delivery = {d.delivery_id: frozenset(d.redacted_skill_ids)\n                            for d in work_d.values() if False}'
  - Fail: FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_1_fallback_delivery_redaction_six_variants | E   assert not True

### R33_A3_is_redacted_foreign_ctx | KILLED | src/superbrain/domain/measurement/metrics/_funnel_helpers.py:80 | rc=1
  - Orig: 'if delivery_id is not None and (work_ctx_by_delivery is None or work_ctx_by_delivery.get(delivery_id) == ctx):'
  - Mut:  'if delivery_id is not None:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_1_fallback_delivery_redaction_six_variants | E   AssertionError: assert True is False

### R33_A4_red_local_check | KILLED | src/superbrain/domain/measurement/metrics/calculator.py:309 | rc=1
  - Orig: 'red_local = _is_red(sid, o_ctx, None)'
  - Mut:  'red_local = False'
  - Fail: FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_1_fallback_delivery_redaction_six_variants | E   assert not True

### R33_A5_skill_loop_dedup_sigs | KILLED | src/superbrain/domain/measurement/metrics/calculator.py:444 | rc=1
  - Orig: 'for sig in dict.fromkeys(t.error_signatures):'
  - Mut:  'for sig in t.error_signatures:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_a.py::test_r33_a_p2_4_error_signature_dedup_and_capture_tiers | E   AssertionError: assert (3 == 2)

### R33_B1_max_peek_int_bound | KILLED | src/superbrain/domain/measurement/holdout/_validate.py:22 | rc=1
  - Orig: 'if type(value) is not int or not (1 <= value <= MAX_PEEK_COUNT):'
  - Mut:  'if type(value) is not int or value < 1:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_nested_validation_open_decisions_and_bounds | E   Failed: DID NOT RAISE BrainError

### R33_B2_require_str_keys_guard | KILLED | src/superbrain/domain/measurement/holdout/_validate.py:29 | rc=1
  - Orig: 'if not isinstance(raw, Mapping) or any(type(k) is not str for k in raw):'
  - Mut:  'if not isinstance(raw, Mapping):'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_nested_validation_open_decisions_and_bounds | E   Failed: DID NOT RAISE BrainError

### R33_B3_nominal_alpha_strict_open | KILLED | src/superbrain/domain/measurement/holdout/_validate.py:36 | rc=1
  - Orig: 'if not (0.0 < alpha < 1.0):'
  - Mut:  'if not (0.0 <= alpha <= 1.0):'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_nested_validation_open_decisions_and_bounds | E   Failed: DID NOT RAISE BrainError

### R33_B4_peeking_multilook_requires_plan | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:108 | rc=1
  - Orig: 'if p_cnt > 1 or a_peeks > 1:'
  - Mut:  'if p_cnt > a_peeks:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   AssertionError: assert (False is True)

### R33_B5_allow_uncorrected_budget_guard | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:105 | rc=1
  - Orig: 'if planned is not None and not plan_budget_ok:\n            return True, nom'
  - Mut:  'if False:\n            return True, nom'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   assert (False, 0.05) == (True, 0.05)

### R33_B6_peeking_threshold_label_req | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:151 | rc=1
  - Orig: 'if peeking.peek_count > 1 or peeking.allowed_peeks > 1:\n        return "alpha_spending_plan_required"'
  - Mut:  'if False:\n        return "alpha_spending_plan_required"'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   AssertionError: assert 'within_alpha_plan' == 'alpha_spending_plan_required'

### R33_B7_ledger_plan_drift | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:193 | rc=1
  - Orig: 'if rec.plan_digest != p_dig:\n            return True, nominal_alpha, "alpha_plan_drift", rec.plan_digest'
  - Mut:  'if False:\n            return True, nominal_alpha, "alpha_plan_drift", rec.plan_digest'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   AssertionError: assert ('ledger=alpha_plan_drift' in 'peeks=2/2,spent=True,adj=0.04,eff=0.05,early=False,plan_digest=sha256:7a92b6af0cb62f8f6dfb2746300fe8f9630f9b63a0885325b72a14f6d023b183,ledger=stateless_peeking_violation')

### R33_B8_ledger_look_rewind | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:195 | rc=1
  - Orig: 'if p_cnt < rec.max_look:\n            return True, nominal_alpha, "look_order_rewind", rec.plan_digest'
  - Mut:  'if False:\n            return True, nominal_alpha, "look_order_rewind", rec.plan_digest'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   AssertionError: assert 'ledger=look_order_rewind' in 'peeks=1/2,spent=True,adj=0.01,eff=0.01,early=False,plan_digest=sha256:7a92b6af0cb62f8f6dfb2746300fe8f9630f9b63a0885325b72a14f6d023b183,ledger=replayed'

### R33_B9_ledger_look_data_conflict | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:198 | rc=1
  - Orig: 'if rec.look_digests[p_cnt] != batch_digest:\n                return True, nominal_alpha, "look_data_conflict", rec.plan_digest'
  - Mut:  'if False:\n                return True, nominal_alpha, "look_data_conflict", rec.plan_digest'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_alpha_ledger_and_override_preservation | E   AssertionError: assert 'ledger=look_data_conflict' in 'peeks=2/2,spent=True,adj=0.04,eff=0.04,early=False,plan_digest=sha256:7a92b6af0cb62f8f6dfb2746300fe8f9630f9b63a0885325b72a14f6d023b183,ledger=replayed'

### R33_B10_bh_log_subnormal_path | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:310 | rc=1
  - Orig: 'if all(rp >= thresh and ea >= thresh for _, rp, _, ea in raw_items):'
  - Mut:  'if True:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_subnormal_logspace_bh_and_ci_p_separation | E   AssertionError: assert (not True)

### R33_B11_evaluator_inactive_work_drift | KILLED | src/superbrain/domain/measurement/holdout/evaluator.py:396 | rc=1
  - Orig: 'if obs.prepare_task_mode is PrepareTaskMode.WORK:'
  - Mut:  'if not is_inact and obs.prepare_task_mode is PrepareTaskMode.WORK:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_inactive_work_drift_and_option_oracles | E   AssertionError: assert (3 == 1)

### R33_B12_evaluator_finalize_sig_ok | KILLED | src/superbrain/domain/measurement/holdout/evaluator.py:488 | rc=1
  - Orig: '_finalize_lesson_eval(item, adj_map.get(idx), config, eff_alpha, d_lo, d_hi, is_sig=sig_map.get(idx, False))'
  - Mut:  '_finalize_lesson_eval(item, adj_map.get(idx), config, eff_alpha, d_lo, d_hi)'
  - Fail: FAILED tests/domain/test_sp6_review_round33_b.py::test_r33_b_subnormal_logspace_bh_and_ci_p_separation | E   AssertionError: assert (not True)

### R33_C1_snapshot_bounded_pre_len | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:60 | rc=1
  - Orig: 'if len(seq) > limit:\n        raise (over_error_fn() if over_error_fn is not None else BrainError(\n            ErrorCode.INVALID_INPUT, f"{label} exceeds limit {limit}"))'
  - Mut:  'if False:\n        raise BrainError(ErrorCode.INVALID_INPUT, "noop")'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   AssertionError: iterated before cap

### R33_C2_snapshot_bounded_iter_cap | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:65 | rc=1
  - Orig: 'if idx >= limit:'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   Failed: DID NOT RAISE BrainError

### R33_C3_lineage_source_guard | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:86 | rc=1
  - Orig: 'if not isinstance(ref, LineageRef) or not isinstance(getattr(ref, "source", None), ObjectRef):'
  - Mut:  'if not isinstance(ref, LineageRef):'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   AssertionError: Regex pattern did not match.

### R33_C4_archive_bijection_missing | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:112 | rc=1
  - Orig: 'if len(seen_files) != len(exp_by_path):'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   Failed: DID NOT RAISE BrainError

### R33_C5_warm_restore_preserve_created_at | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:244 | rc=1
  - Orig: 'return _dc_replace(orig_side, status=rec_side.status, completed_at=min_done)'
  - Mut:  'return _dc_replace(orig_side, status=rec_side.status, created_at=min(orig_side.created_at, rec_side.created_at), completed_at=min_done)'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine | E   AssertionError: assert '2026-12-06T00:00:00.000000Z' == '2026-12-06T00:00:10.000000Z'

### R33_C6_skills_closure_perm_invariant | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:240 | rc=1
  - Orig: 'and _skills_closure_signature(rec_side.skills) == _skills_closure_signature(orig_side.skills)'
  - Mut:  'and rec_side.skills == orig_side.skills'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_warm_restore_permutation_created_at_and_filtered_quarantine | E   superbrain.core.errors.BrainError: integrity_failure: duplicate bundle_sequence across restored export_intents

### R33_C7_mandatory_dispatch_now_fn | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:302 | rc=1
  - Orig: 'if dispatch_now_fn is None:\n        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "dispatch_now_fn required before emit_fn")'
  - Mut:  'if False:\n        raise BrainError(ErrorCode.POLICY_UNAVAILABLE, "dispatch_now_fn required before emit_fn")'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   TypeError: 'NoneType' object is not callable

### R33_C8_second_live_read_after_clock | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:320 | rc=1
  - Orig: 'if (live_pol2, live_lock2, live_rights2, live_main2) != (live_pol, live_lock, live_rights, live_main):'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   assert (not [1])

### R33_C9_monotonic_sibling_intents | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:372 | rc=1
  - Orig: 'for eid, cur_s in cur_pol.export_intents.items():'
  - Mut:  'for eid, cur_s in {}:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert not True

### R33_C10_monotonic_revocation_values | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:386 | rc=1
  - Orig: 'rev_ok = all(fin_m.get(k) == v for cur_m, fin_m in rev_pairs for k, v in cur_m.items())'
  - Mut:  'rev_ok = all(k in fin_m for cur_m, fin_m in rev_pairs for k, _ in cur_m.items())'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert not True

### R33_C11_monotonic_o1_repo_guard | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:391 | rc=1
  - Orig: 'and not o1_policy_regressed(cur_pol.o1_policy, fin_pol.o1_policy)\n        and not repo_policies_regressed(cur_pol.repo_policies, fin_pol.repo_policies)'
  - Mut:  'and True'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert not True

### R33_C12_monotonic_used_nonces_union | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:395 | rc=1
  - Orig: 'and fin_pol.used_nonces >= (cur_pol.used_nonces | p_intent.used_nonces)'
  - Mut:  'and fin_pol.used_nonces >= cur_pol.used_nonces'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert True is False

### R33_C13_cas_false_completed_guard | KILLED | src/superbrain/domain/improvement/public_bundle/exporter.py:416 | rc=1
  - Orig: 'if cas_ok is False:'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert (1 == 1 and PublishLifecycleOutcome(export_id='e-cas-False', policy=PolicyBundleState(store_id='st-c', owner_id='dan', trust_gener...md', content_bytes=b'# Clean\nSafe body.\n'),), archive_version='superbrain-public-bundle-archive-v1'), completed=True) is not None and not True)

### R33_C14_cas_non_bool_guard | KILLED | src/superbrain/domain/improvement/public_bundle/exporter.py:420 | rc=1
  - Orig: 'if cas_ok is not None and type(cas_ok) is not bool:'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_dispatch_clock_cas_false_and_deep_monotonic | E   AssertionError: assert (1 == 1 and PublishLifecycleOutcome(export_id='e-cas-yes', policy=PolicyBundleState(store_id='st-c', owner_id='dan', trust_generat...md', content_bytes=b'# Clean\nSafe body.\n'),), archive_version='superbrain-public-bundle-archive-v1'), completed=True) is not None and not True)

### R33_C15_filter_policy_before_manifests | KILLED | src/superbrain/application/_sp6_bundle_helpers.py:272 | rc=1
  - Orig: 'if filter_policy is not None and not isinstance(filter_policy, FilterPolicy):\n        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_policy")\n    _chk_manifests(observed_manifests)'
  - Mut:  '_chk_manifests(observed_manifests)\n    if filter_policy is not None and not isinstance(filter_policy, FilterPolicy):\n        raise BrainError(ErrorCode.INVALID_INPUT, "invalid filter_policy")'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   AssertionError: iterated before cap

### R33_C16_reconcile_clear_subject_on_leak | KILLED | src/superbrain/application/sp6_public_bundle.py:440 | rc=1
  - Orig: 'leak_ok, is_export_reconcile_required(new_pol, new_lock), approval.subject_id if leak_ok else None)'
  - Mut:  'leak_ok, is_export_reconcile_required(new_pol, new_lock), approval.subject_id)'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   AssertionError: assert (not False and 'sha256:5c493b1ee6d02a97d403cc2010f775203ae5bc81608f50e2937dab939de605d1' is None)

### R33_C17_post_commit_verified_state | KILLED | src/superbrain/application/sp6_public_bundle.py:346 | rc=1
  - Orig: 'st_pol, st_lock = verified_state if verified_state is not None else state_pair'
  - Mut:  'st_pol, st_lock = state_pair'
  - Fail: FAILED tests/domain/test_sp6_review_round33_c.py::test_r33_c_privacy_clear_sentinels_registry_bijection_and_decisions | E   AssertionError: assert ('transport_error' == 'transport_error'

### R33_D1_drift_check_record_risk_policy | KILLED | src/superbrain/domain/improvement/proposal_gen/_drift.py:109 | rc=1
  - Orig: 'if (non_md_pinned or non_md_prop) and record.risk_level is not RiskLevel.HIGH:'
  - Mut:  'if False:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_legacy_static_low_risk_policy_and_format_twins | E   AssertionError: assert None is not None

### R33_D2_drift_validate_targets_type | KILLED | src/superbrain/domain/improvement/proposal_gen/_drift.py:87 | rc=1
  - Orig: 'if not isinstance(world.targets, tuple) or any(not isinstance(e, TargetSnapshotEntry) for e in world.targets):'
  - Mut:  'if not isinstance(world.targets, tuple):'
  - Fail: FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_world_validation_order_and_boundary_c_d_matrix | E   AttributeError: 'str' object has no attribute 'target_root'

### R33_D3_grant_check_record_risk_policy | KILLED | src/superbrain/domain/improvement/proposal_gen/_drift.py:264 | rc=1
  - Orig: 'if (risk_err := check_record_risk_policy(record)) is not None:\n        return risk_err[0], risk_err[1]'
  - Mut:  'if False:\n        return ErrorCode.REVISION_CONFLICT, ""'
  - Fail: FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_legacy_static_low_risk_policy_and_format_twins | E   AssertionError: assert (not False and 'recovery_gra...cope_mismatch' == 'policy_drift...res_high_risk'

### R33_D4_gen_validate_targets_type | KILLED | src/superbrain/domain/improvement/proposal_gen/generator.py:131 | rc=1
  - Orig: 'validate_world_targets(world)\n    snap_map:'
  - Mut:  'snap_map:'
  - Fail: FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_world_validation_order_and_boundary_c_d_matrix | E   AttributeError: 'str' object has no attribute 'target_root'

### R33_D5_gen_validate_skill_res_type | KILLED | src/superbrain/domain/improvement/proposal_gen/generator.py:424 | rc=1
  - Orig: 'validate_world_skill_resources(world)\n        exp_res ='
  - Mut:  'exp_res ='
  - Fail: FAILED tests/domain/test_sp6_review_round33_d.py::test_r33_d_world_validation_order_and_boundary_c_d_matrix | E   AttributeError: 'str' object has no attribute 'name'

TOTAL=39 KILLED=39 SURVIVORS=0
```

## 7. Commit R33-1 Gates Summary (`c1-r33-gates.txt`)

Commit R33-1 (`7aef02914e2831a7aaf0fe0be6d8a5e671cb9828`) passed `ruff=0` (`69` files), `lint-imports=0` (`218` files, `1378` deps, `2` kept), and `mypy --strict=0` (`37` SP6 `src` files), while `pytest` reported `185 passed, 1 failed` at `tests/domain/test_sp6_review_round32_ab.py:150` prior to Step A `docs/` sync (since Commit R33-1 modified `src/`/`tests/` only, leaving `docs/design/sp6-metrics-report-oracle.md` temporarily pre-R33). Immediately after Step A synced `docs/`, re-running `test_sp6_review_round32_ab.py`, `test_sp6_review_round33_a.py`, `test_sp6_holdout_oracle.py`, `test_sp6_proposal_oracle.py`, `test_sp6_metrics_oracle.py`, and `test_sp6_review_round16.py` passed `45 passed in 0.79s`. Commit R33-2 verification (`c2-r33-gates.txt`) records the full post-doc-sync `5/5` gate pass.

```text
Python: 3.14.3 (main, Feb  3 2026, 22:53:56) [MSC v.1944 64 bit (AMD64)]
ruff: ruff 0.17.3
mypy: mypy 2.4.1 (compiled: yes)
pytest: pytest 9.2.0
import-linter: import-linter 2.15

=== STRUCTURAL CHECK ===
HEAD: 7aef02914e2831a7aaf0fe0be6d8a5e671cb9828
BASE: 7ce355e0e51fe21bb41817c7c8bb44fa1dfe19c3
SP6_PY_COUNT: 69
SRC_FILES: 37
TEST_FILES: 32
OVER500: []
CRLF_PY: []
CRLF_DOCS: []
GIT_DIFF_CHECK_RC: 0
tests/domain/__init__.py exists: False
FORBIDDEN_DIFF: ''

=== GATE 1: RUFF CHECK ===
ARGV: ['uv', 'run', '--locked', 'ruff', 'check', 'src/superbrain/application/_sp6_bundle_dtos.py', 'src/superbrain/application/_sp6_bundle_helpers.py', 'src/superbrain/application/_sp6_bundle_paths.py', 'src/superbrain/application/_sp6_bundle_privacy.py', 'src/superbrain/application/sp6_holdout_report.py', 'src/superbrain/application/sp6_proposals.py', 'src/superbrain/application/sp6_public_bundle.py', 'src/superbrain/application/sp6_report.py', 'src/superbrain/domain/improvement/__init__.py', 'src/superbrain/domain/improvement/proposal_gen/__init__.py', 'src/superbrain/domain/improvement/proposal_gen/_drift.py', 'src/superbrain/domain/improvement/proposal_gen/_evidence.py', 'src/superbrain/domain/improvement/proposal_gen/_grant.py', 'src/superbrain/domain/improvement/proposal_gen/generator.py', 'src/superbrain/domain/improvement/proposal_gen/models.py', 'src/superbrain/domain/improvement/proposal_gen/oracle.py', 'src/superbrain/domain/improvement/public_bundle/__init__.py', 'src/superbrain/domain/improvement/public_bundle/_guards.py', 'src/superbrain/domain/improvement/public_bundle/_leak_scan.py', 'src/superbrain/domain/improvement/public_bundle/_publish_verify.py', 'src/superbrain/domain/improvement/public_bundle/_reconcile.py', 'src/superbrain/domain/improvement/public_bundle/_schema.py', 'src/superbrain/domain/improvement/public_bundle/exporter.py', 'src/superbrain/domain/improvement/public_bundle/models.py', 'src/superbrain/domain/improvement/public_bundle/revocation.py', 'src/superbrain/domain/measurement/__init__.py', 'src/superbrain/domain/measurement/holdout/__init__.py', 'src/superbrain/domain/measurement/holdout/_classify.py', 'src/superbrain/domain/measurement/holdout/_stats.py', 'src/superbrain/domain/measurement/holdout/_validate.py', 'src/superbrain/domain/measurement/holdout/evaluator.py', 'src/superbrain/domain/measurement/holdout/models.py', 'src/superbrain/domain/measurement/holdout/simulator.py', 'src/superbrain/domain/measurement/metrics/__init__.py', 'src/superbrain/domain/measurement/metrics/_funnel_helpers.py', 'src/superbrain/domain/measurement/metrics/calculator.py', 'src/superbrain/domain/measurement/metrics/models.py', 'tests/domain/test_sp6_holdout_oracle.py', 'tests/domain/test_sp6_metrics_oracle.py', 'tests/domain/test_sp6_proposal_oracle.py', 'tests/domain/test_sp6_public_bundle_oracle.py', 'tests/domain/test_sp6_review_remediations.py', 'tests/domain/test_sp6_review_round11.py', 'tests/domain/test_sp6_review_round15.py', 'tests/domain/test_sp6_review_round16.py', 'tests/domain/test_sp6_review_round18.py', 'tests/domain/test_sp6_review_round19_ab.py', 'tests/domain/test_sp6_review_round19_cd.py', 'tests/domain/test_sp6_review_round2.py', 'tests/domain/test_sp6_review_round20_ab.py', 'tests/domain/test_sp6_review_round20_cd.py', 'tests/domain/test_sp6_review_round22_ab.py', 'tests/domain/test_sp6_review_round22_cd.py', 'tests/domain/test_sp6_review_round23_ab.py', 'tests/domain/test_sp6_review_round23_cd.py', 'tests/domain/test_sp6_review_round27_cd.py', 'tests/domain/test_sp6_review_round3.py', 'tests/domain/test_sp6_review_round30_ab.py', 'tests/domain/test_sp6_review_round30_cd.py', 'tests/domain/test_sp6_review_round31_ab.py', 'tests/domain/test_sp6_review_round31_cd.py', 'tests/domain/test_sp6_review_round32_ab.py', 'tests/domain/test_sp6_review_round32_cd.py', 'tests/domain/test_sp6_review_round33_a.py', 'tests/domain/test_sp6_review_round33_b.py', 'tests/domain/test_sp6_review_round33_c.py', 'tests/domain/test_sp6_review_round33_d.py', 'tests/domain/test_sp6_review_round4.py', 'tests/domain/test_sp6_review_round7.py']
RC: 0
All checks passed!

=== GATE 2: LINT-IMPORTS ===
ARGV: ['uv', 'run', '--locked', 'lint-imports']
RC: 0

╔══╗─────────▶╔╗ ╔╗      ╔╗◀───┐
╚╣╠╝◀─────┐  ╔╝╚╗║║────▶╔╝╚╗   │
 ║║   ╔══╦══╦╩╗╔╝║║  ╔╦═╩╗╔╝╔═╦══╗
 ║║╔══╣╔╗║╔╗║╔╣║ ║║ ╔╬╣╔╗║║ ║│║╔═╝
╔╣╠╣║║║╚╝║╚╝║║║╚╗║╚═╝║║║║║╚╗║═╣║
╚══╩╩╩╣╔═╩══╩╝╚═╝╚═══╩╩╝╚╩═╩╩═╩╝
  └──▶║║                    ▲
      ╚╝────────────────────┘


---------
Contracts
---------

Analyzed 218 files, 1378 dependencies.
--------------------------------------

layers KEPT
forbidden KEPT

Contracts: 2 kept, 0 broken.

=== GATE 3: MYPY STRICT ===
ARGV: ['uv', 'run', '--locked', 'mypy', '--strict', 'src/superbrain/application/_sp6_bundle_dtos.py', 'src/superbrain/application/_sp6_bundle_helpers.py', 'src/superbrain/application/_sp6_bundle_paths.py', 'src/superbrain/application/_sp6_bundle_privacy.py', 'src/superbrain/application/sp6_holdout_report.py', 'src/superbrain/application/sp6_proposals.py', 'src/superbrain/application/sp6_public_bundle.py', 'src/superbrain/application/sp6_report.py', 'src/superbrain/domain/improvement/__init__.py', 'src/superbrain/domain/improvement/proposal_gen/__init__.py', 'src/superbrain/domain/improvement/proposal_gen/_drift.py', 'src/superbrain/domain/improvement/proposal_gen/_evidence.py', 'src/superbrain/domain/improvement/proposal_gen/_grant.py', 'src/superbrain/domain/improvement/proposal_gen/generator.py', 'src/superbrain/domain/improvement/proposal_gen/models.py', 'src/superbrain/domain/improvement/proposal_gen/oracle.py', 'src/superbrain/domain/improvement/public_bundle/__init__.py', 'src/superbrain/domain/improvement/public_bundle/_guards.py', 'src/superbrain/domain/improvement/public_bundle/_leak_scan.py', 'src/superbrain/domain/improvement/public_bundle/_publish_verify.py', 'src/superbrain/domain/improvement/public_bundle/_reconcile.py', 'src/superbrain/domain/improvement/public_bundle/_schema.py', 'src/superbrain/domain/improvement/public_bundle/exporter.py', 'src/superbrain/domain/improvement/public_bundle/models.py', 'src/superbrain/domain/improvement/public_bundle/revocation.py', 'src/superbrain/domain/measurement/__init__.py', 'src/superbrain/domain/measurement/holdout/__init__.py', 'src/superbrain/domain/measurement/holdout/_classify.py', 'src/superbrain/domain/measurement/holdout/_stats.py', 'src/superbrain/domain/measurement/holdout/_validate.py', 'src/superbrain/domain/measurement/holdout/evaluator.py', 'src/superbrain/domain/measurement/holdout/models.py', 'src/superbrain/domain/measurement/holdout/simulator.py', 'src/superbrain/domain/measurement/metrics/__init__.py', 'src/superbrain/domain/measurement/metrics/_funnel_helpers.py', 'src/superbrain/domain/measurement/metrics/calculator.py', 'src/superbrain/domain/measurement/metrics/models.py']
RC: 0
Success: no issues found in 37 source files

=== GATE 4: PYTEST ===
ARGV: ['uv', 'run', '--locked', 'pytest', '-q', 'tests/architecture/test_imports.py', 'tests/domain/test_sp6_holdout_oracle.py', 'tests/domain/test_sp6_metrics_oracle.py', 'tests/domain/test_sp6_proposal_oracle.py', 'tests/domain/test_sp6_public_bundle_oracle.py', 'tests/domain/test_sp6_review_remediations.py', 'tests/domain/test_sp6_review_round11.py', 'tests/domain/test_sp6_review_round15.py', 'tests/domain/test_sp6_review_round16.py', 'tests/domain/test_sp6_review_round18.py', 'tests/domain/test_sp6_review_round19_ab.py', 'tests/domain/test_sp6_review_round19_cd.py', 'tests/domain/test_sp6_review_round2.py', 'tests/domain/test_sp6_review_round20_ab.py', 'tests/domain/test_sp6_review_round20_cd.py', 'tests/domain/test_sp6_review_round22_ab.py', 'tests/domain/test_sp6_review_round22_cd.py', 'tests/domain/test_sp6_review_round23_ab.py', 'tests/domain/test_sp6_review_round23_cd.py', 'tests/domain/test_sp6_review_round27_cd.py', 'tests/domain/test_sp6_review_round3.py', 'tests/domain/test_sp6_review_round30_ab.py', 'tests/domain/test_sp6_review_round30_cd.py', 'tests/domain/test_sp6_review_round31_ab.py', 'tests/domain/test_sp6_review_round31_cd.py', 'tests/domain/test_sp6_review_round32_ab.py', 'tests/domain/test_sp6_review_round32_cd.py', 'tests/domain/test_sp6_review_round33_a.py', 'tests/domain/test_sp6_review_round33_b.py', 'tests/domain/test_sp6_review_round33_c.py', 'tests/domain/test_sp6_review_round33_d.py', 'tests/domain/test_sp6_review_round4.py', 'tests/domain/test_sp6_review_round7.py', '--tb=line']
RC: 1
........................................................................ [ 38%]
........................................................................ [ 77%]
.........F................................                               [100%]
================================== FAILURES ===================================
E   AssertionError: assert ('task_observ...k_kind)', ...) == ('task_observ...k_kind)', ...)

      At index 3 diff: 'complete verified outcomes' != 'complete known outcomes (capture_tier != unavailable)'
      Use -v to get more diff
<repo>\tests\domain\test_sp6_review_round32_ab.py:150: AssertionError: assert ('task_observ...k_kind)', ...) == ('task_observ...k_kind)', ...)
============================== warnings summary ===============================
tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\application\_privacy_rules.py has 632 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\application\approvals.py has 614 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\application\jobs.py has 640 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\application\owner_loop.py has 662 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\application\privacy.py has 679 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\cli_api\_loopback_server.py has 698 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\cli_api\loopback.py has 675 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\composition\_daemon_doctor.py has 1083 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\composition\_daemon_health.py has 713 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\core\wire.py has 611 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

tests/architecture/test_imports.py::test_report_files_over_600_lines
  <repo>\tests\architecture\test_imports.py:182: UserWarning: <repo>\src\superbrain\storage\backup.py has 639 lines (>600)
    warnings.warn(f"{path} has {count} lines (>600)", stacklevel=1)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2
1 failed, 185 passed, 11 warnings in 21.68s
```
