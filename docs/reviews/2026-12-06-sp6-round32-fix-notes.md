# SP6 Round-32 Remediation Fix Notes (Closing All 56 Findings: `52` Codex CLI + `4` Subagent `c8ead18c`)

- **Baseline Commit:** `dd6c54166f7e15fee05dcbe95d7d782c87b16b5c` (Round-31 Commit R31-2 docs-only snapshot over `3f24ca54b1cfc372b0c5fe98fcd1c77a2e5a3c0f`)
- **Commit R32-1 (`src/` + `tests/` + `tests/fixtures/` ONLY):** `9d89797c42a32be8e99251d4439b66a95413c386` (`42` files changed/added vs `dd6c5416`; `65` SP6 `.py` files = `37` source + `28` test suites, all `<= 500` lines, pure LF `cr=0`; `tests/domain/__init__.py` absent; `src/superbrain/cli/` untouched)
- **Commit R32-2 (`docs/` ONLY, `15` docs at `7ce355e0`):** docs-only sync (`sp6-metrics-report-oracle.md`, `sp6-holdout-design.md`, `sp6-public-bundle-revocation.md`, `sp6-change-proposal-oracle.md`, `sp6-handover-ledger.md`, and `2026-12-06-sp6-round{20,21,22,23,27,28,29,30,31,32}-fix-notes.md`; `113` total SP6 files)
- **Review Inputs Closed (`56` Total Findings):**
  - `codex-review-r31-a.md`: `7` (`P2-1..P2-7`)
  - `codex-review-r31-b1.md`: `5` (`P1-1`, `P2-1..P2-4`)
  - `codex-review-r31-b2.md`: `8` (`P1-1`, `P1-2`, `P2-1..P2-6`)
  - `codex-review-r31-b3.md`: `7` (`P1`, six unnumbered `P2`s indexed below as `P2-1..P2-6`)
  - `codex-review-r31-c1.md`: `8` (`P1-1..P1-3`, `P2-1..P2-5`)
  - `codex-review-r31-c2.md`: `9` (`P1-1..P1-3`, `P2-1..P2-6`)
  - `codex-review-r31-d.md`: `8` (`P1-1..P1-4`, `P2-1..P2-4`)
  - Workspace Subagent `c8ead18c-baad-4cd9-ae46-8a57b0f9feef`: `4` (`P2-1..P2-4`)

---

## 1. Complete 56-Finding Closure Matrix

| Source | Finding | Severity | Fix Note Group | Primary Code / Doc Evidence (`9d89797c` + Commit R32-2 Docs) | Primary Witness & Mutation IDs |
| --- | --- | --- | --- | --- | --- |
| `codex-review-r31-a.md` | `P2-1` | `P2` | `R32-A` | [`ack_rank_key`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L45-L47), [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py#L191-L350), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) | [`test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2`](../../tests/domain/test_sp6_review_round32_ab.py#L103-L172), `R32_A1`, `R32_A2` |
| `codex-review-r31-a.md` | `P2-2` | `P2` | `R32-A` | [`metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) | [`test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2`](../../tests/domain/test_sp6_review_round32_ab.py#L103-L172) |
| `codex-review-r31-a.md` | `P2-3` | `P2` | `R32-A` | [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`test_r20_b_p1_inactive_chronology_dup_seq_and_work_partial_conflict`](../../tests/domain/test_sp6_review_round20_ab.py#L188-L275) | [`test_r32_a_identical_envelope_work_partial_conflict_twin`](../../tests/domain/test_sp6_review_round32_ab.py#L175-L203) |
| `codex-review-r31-a.md` | `P2-4` | `P2` | `R32-E` | [`2026-12-06-sp6-round30-fix-notes.md`](2026-12-06-sp6-round30-fix-notes.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `red-green-r32.txt`, `mutation-receipts-r32.txt` | Separate `c1-r32-gates.txt` vs `c2-r32-gates.txt`, exact `37` src mypy scope, verbatim hunks & node failures |
| `codex-review-r31-a.md` | `P2-5` | `P2` | `R32-A` | [`DEFAULT_OPEN_POLICY_DECISIONS`](../../src/superbrain/application/sp6_report.py#L297-L314), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`local_file_pin_restore_epochs.json`](../../tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json) | [`test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2`](../../tests/domain/test_sp6_review_round32_ab.py#L103-L172), [`test_r31_a_doc_samples_a_b_c_full_json_parity`](../../tests/domain/test_sp6_review_round31_ab.py#L165-L186), `R32_A3` |
| `codex-review-r31-a.md` | `P2-6` | `P2` | `R32-E` | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`2026-12-06-sp6-round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md), [`2026-12-06-sp6-round30-fix-notes.md`](2026-12-06-sp6-round30-fix-notes.md) | [`round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103), `13/13` audit leaves, pinned `_schema.py` SHA, `5dfbfd8d` R23 timing correction |
| `codex-review-r31-a.md` | `P2-7` | `P2` | `R32-E` | `codex-r32-bundle-manifest.txt`, `build_codex_r32_bundles.py`, Section 3–6 below | All 7 bundles `< 795,000` B, pure LF `cr=0`, SHA-256 verified, full docs/fixture diffs included per stream |
| `codex-review-r31-b1.md` | `P1-1` | `P1` | `R32-B1` | [`evaluate_peeking_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127), [`PeekingContext`](../../src/superbrain/domain/measurement/holdout/models.py#L435-L461), [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B2`, `R32_B3` |
| `codex-review-r31-b1.md` | `P2-1` | `P2` | `R32-B1` | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66) (`alpha < 2.0 * sys.float_info.min`) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B1` |
| `codex-review-r31-b1.md` | `P2-2` | `P2` | `R32-B2` | [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L278) | [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320), `test_causal_quality_gates_positive_and_negative_twins` |
| `codex-review-r31-b1.md` | `P2-3` | `P2` | `R32-B2` | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), `red-green-r32.txt`, `mutation-receipts-r32.txt` | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320) |
| `codex-review-r31-b1.md` | `P2-4` | `P2` | `R32-E` | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) (Round-32 Errata) | Exact 5-term Mills-ratio + 5 Newton steps docs; R30/R31 finding ID errata |
| `codex-review-r31-b2.md` | `P1-1` | `P1` | `R32-B1` | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66) (`u..5u` odd/even subnormals) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B1` |
| `codex-review-r31-b2.md` | `P1-2` | `P1` | `R32-B1` | [`evaluate_peeking_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127), [`PeekingContext`](../../src/superbrain/domain/measurement/holdout/models.py#L435-L461) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B2`, `R32_B3` |
| `codex-review-r31-b2.md` | `P2-1` | `P2` | `R32-B2` | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491) (`task_policy_refs` + `if ref in by_lesson_task`) | [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320), `R32_B7` |
| `codex-review-r31-b2.md` | `P2-2` | `P2` | `R32-B2` | [`test_option_i_vs_option_ii_comparison_and_canonical_dto`](../../tests/domain/test_sp6_holdout_oracle.py#L78-L165) | [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389), `test_option_i_vs_option_ii_comparison_and_canonical_dto` |
| `codex-review-r31-b2.md` | `P2-3` | `P2` | `R32-B2` | [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L351-L432), [`OpenPolicyDecisionRef`](../../src/superbrain/application/sp6_holdout_report.py#L90-L102) | [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389), `R32_B6`, `R32_B9` |
| `codex-review-r31-b2.md` | `P2-4` | `P2` | `R32-E` | [`_DEFAULT_OPEN_DECISIONS`](../../src/superbrain/application/sp6_holdout_report.py#L105-L137), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) | `sp6_holdout_report.py` `D-H8` tightened & amended into `9d89797c`; design/ledger synced |
| `codex-review-r31-b2.md` | `P2-5` | `P2` | `R32-E` | [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) Errata, [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `red-green-r32.txt`, `mutation-receipts-r32.txt` | Distinct C1 vs C2 receipts, verbatim hunks/failures, fixed matrix citation to [`test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions`](../../tests/domain/test_sp6_review_round31_ab.py#L369-L425) |
| `codex-review-r31-b2.md` | `P2-6` | `P2` | `R32-B2` | [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L278), [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320) | Same `policy_version` cooldown twin, `ext_base` positive assert, single-gate twins |
| `codex-review-r31-b3.md` | `P1` | `P1` | `R32-B1` | [`evaluate_peeking_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127) (exact `Fraction`, `10**309` int-safe) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B2` |
| `codex-review-r31-b3.md` | `P2-1` *(P2 #1)* | `P2` | `R32-B1` | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66) (`alpha=3u` vs `4u` + 90-digit `Decimal` oracle) | [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253), `R32_B1` |
| `codex-review-r31-b3.md` | `P2-2` *(P2 #2)* | `P2` | `R32-B2` | [`CandidateAssignment`](../../src/superbrain/domain/measurement/holdout/models.py#L274-L313), [`classify_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L116-L197) (`non_focal` `SHOW` `1.0`) | [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320), `R32_B4`, `R32_B5` |
| `codex-review-r31-b3.md` | `P2-3` *(P2 #3)* | `P2` | `R32-B2` | [`compute_request_digest`](../../src/superbrain/domain/measurement/holdout/simulator.py#L41-L55), [`compare_option_i_vs_option_ii`](../../src/superbrain/domain/measurement/holdout/simulator.py#L430-L443) | [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389), `R32_B8` |
| `codex-review-r31-b3.md` | `P2-4` *(P2 #4)* | `P2` | `R32-B2` | [`test_edge_invariants_restore_epoch_dedup_and_bh_multiplicity`](../../tests/domain/test_sp6_holdout_oracle.py#L281-L330) | [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389) (epoch post-dedup exposure tiers) |
| `codex-review-r31-b3.md` | `P2-5` *(P2 #5)* | `P2` | `R32-E` | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) | `D-H8`/`D-H9`/`eff_alpha` doc & DTO alignment; Manski `< -harm_margin` oracle test |
| `codex-review-r31-b3.md` | `P2-6` *(P2 #6)* | `P2` | `R32-E` | [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) Errata, [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389) | Exact JSON `compare_option_i_vs_option_ii` round-trip, `BrainError` immutability, Mills-ratio doc sync |
| `codex-review-r31-c1.md` | `P1-1` | `P1` | `R32-C1` | [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284), [`verify_post_commit_dispatch`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L287-L322), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C1`, `R32_C2` |
| `codex-review-r31-c1.md` | `P1-2` | `P1` | `R32-C1` | [`_monotonic_pol_lock`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L350-L403), [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), [`refresh_monotonic_post_commit_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L425-L445), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C3`, `R32_C4` |
| `codex-review-r31-c1.md` | `P1-3` | `P1` | `R32-C1` | [`_merge_same_seq_intents`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L226-L261), [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C5` |
| `codex-review-r31-c1.md` | `P2-1` | `P2` | `R32-C2` | [`StagedPublicBundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L151-L208), [`SkillCandidate`](../../src/superbrain/domain/improvement/public_bundle/models.py#L250-L278), [`PublicManifestSkillEntry`](../../src/superbrain/domain/improvement/public_bundle/models.py#L305-L322) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342) |
| `codex-review-r31-c1.md` | `P2-2` | `P2` | `R32-C2` | [`PublicBundleArchive`](../../src/superbrain/domain/improvement/public_bundle/models.py#L407-L439), [`ExportIntentRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L465-L497), [`ExternalPublishedRegistry`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L160-L183) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342), `R32_C8` |
| `codex-review-r31-c1.md` | `P2-3` | `P2` | `R32-D` | Isolated single-field `C<->D` boundary matrix & `STATIC` `recovery_scope` | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493) |
| `codex-review-r31-c1.md` | `P2-4` | `P2` | `R32-C1` / `R32-E` | [`test_case104_crash_main_restore_and_component_quarantine`](../../tests/domain/test_sp6_public_bundle_oracle.py#L326-L396), [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342), `R32_C7` |
| `codex-review-r31-c1.md` | `P2-5` | `P2` | `R32-E` | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) Errata, [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) | 4-tuple `(pol, rights_matrix, main, lock)`, `APPROVAL_POLICY_VERSION_MISMATCH`, facade `intent_committed_unemitted`, `_guards`/`_publish_verify` §1 listing |
| `codex-review-r31-c2.md` | `P1-1` | `P1` | `R32-C1` | [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284), [`verify_post_commit_dispatch`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L287-L322) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C1`, `R32_C2` |
| `codex-review-r31-c2.md` | `P1-2` | `P1` | `R32-C1` | [`_monotonic_pol_lock`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L350-L403), [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), [`refresh_monotonic_post_commit_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L425-L445), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C3`, `R32_C4` |
| `codex-review-r31-c2.md` | `P1-3` | `P1` | `R32-C2` | [`collect_valid_candidate_tokens_with_completeness`](../../src/superbrain/application/_sp6_bundle_helpers.py#L117-L173), [`stage_public_bundle_for_approval`](../../src/superbrain/application/sp6_public_bundle.py#L227-L262), [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342), `R32_C6`, `R32_C7` |
| `codex-review-r31-c2.md` | `P2-1` | `P2` | `R32-C2` | [`are_observed_manifests_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py#L265-L315), [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py#L348-L391), [`query_revocation_ledger`](../../src/superbrain/application/sp6_public_bundle.py#L369-L393), [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L396-L440) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342) |
| `codex-review-r31-c2.md` | `P2-2` | `P2` | `R32-C2` | [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py#L109-L185), [`SkillCandidate`](../../src/superbrain/domain/improvement/public_bundle/models.py#L250-L278), [`PublicManifestSkillEntry`](../../src/superbrain/domain/improvement/public_bundle/models.py#L305-L322), [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L265-L367) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342) |
| `codex-review-r31-c2.md` | `P2-3` | `P2` | `R32-D` | Isolated `C<->D` single-field Phase-2, Phase-3, `STATIC` `recovery_scope`, & grant matrix | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493) |
| `codex-review-r31-c2.md` | `P2-4` | `P2` | `R32-C2` | [`manifest_and_rights_cases.json`](../../tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json) (`29` cases incl. 2 `ACTIVE` marker twins) | [`test_manifest_rights_matrix_and_fail_closed_twins`](../../tests/domain/test_sp6_public_bundle_oracle.py#L158-L240) |
| `codex-review-r31-c2.md` | `P2-5` | `P2` | `R32-E` | [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L265-L367) (4-tuple type annotation), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) | 4-tuple annotation + `reconciliation_required` + 7-field `_op_result` docs sync |
| `codex-review-r31-c2.md` | `P2-6` | `P2` | `R32-E` | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342), [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `mutation-receipts-r32.txt` | Real filter-induced state mutation witness + non-`None` 7-field `_op_result` witness + exact mutation hunk/fail |
| `codex-review-r31-d.md` | `P1-1` | `P1` | `R32-D` | [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L403-L462) (`issue_recovery_grant(approved_rec, fin_world, ...)`) | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493), `R32_D1` |
| `codex-review-r31-d.md` | `P1-2` | `P1` | `R32-C1` | [`_monotonic_pol_lock`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L350-L403), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) | [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238), `R32_C3`, `R32_C4` |
| `codex-review-r31-d.md` | `P1-3` | `P1` | `R32-D` | [`matches_approval_message`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L191-L243) (`expected_phase2_skill_scope_digest`) | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493), `R32_D2` |
| `codex-review-r31-d.md` | `P1-4` | `P1` | `R32-C2` | [`collect_valid_candidate_tokens_with_completeness`](../../src/superbrain/application/_sp6_bundle_helpers.py#L117-L173), [`stage_public_bundle_for_approval`](../../src/superbrain/application/sp6_public_bundle.py#L227-L262), [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342), `R32_C6`, `R32_C7` |
| `codex-review-r31-d.md` | `P2-1` | `P2` | `R32-D` / `R32-C2` | [`evaluate_proposal_generation`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L339-L447) (pre-Q25 caps), [`detect_policy_and_target_drift`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L114-L188), [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L265-L367) (`cands_snap`) | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493), `R32_D3`, `R32_D5` |
| `codex-review-r31-d.md` | `P2-2` | `P2` | `R32-D` | Isolated single-field `C<->D` matrix (`subject_id`, `resource_digests`, `action`, `STATIC` `recovery_scope`, negative grants) | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493) |
| `codex-review-r31-d.md` | `P2-3` | `P2` | `R32-D` | [`_generate_static`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336) (`c1`/`c4` `ManagedFormat.MARKDOWN` & `managed_slice_digest`), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py) | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493), `R32_D4` |
| `codex-review-r31-d.md` | `P2-4` | `P2` | `R32-E` | [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) Errata ([`compute_terminal_eligibility`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py#L29-L37), 4-tuple), `codex-r32-bundle-manifest.txt`, Section 3–6 below | Exact provenance + full receipts |
| `c8ead18c` | `P2-1` | `P2` | `R32-C2` | [`are_observed_manifests_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py#L265-L315), [`query_revocation_ledger`](../../src/superbrain/application/sp6_public_bundle.py#L369-L393), [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L396-L440) | [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342) |
| `c8ead18c` | `P2-2` | `P2` | `R32-D` | [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) | Isolated single-field `C<->D` boundary matrix & honest doc attribution |
| `c8ead18c` | `P2-3` | `P2` | `R32-E` / `R32-C1` / `R32-C2` | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) | Aligned 4-tuple `(pol, rights_matrix, main, lock)`, `APPROVAL_POLICY_VERSION_MISMATCH`, 7-field `_op_result` clear |
| `c8ead18c` | `P2-4` | `P2` | `R32-A` / `R32-E` | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) Errata | `MetricDefinition` 10 fields verified across all 25 rows, `A-P2` aligned verbatim, `_evidence.py` & `causal_gates` diff size corrected |

---

## 2. Three-Part Fix Notes & 11-Lens Tables

### R32-A · Stream A Deterministic valid_acks, 10-Column Dictionary Parity, WORK+PARTIAL Conflict Twin & A-P2 Alignment (codex-review-r31-a P2-1..P2-3, P2-5; c8ead18c P2-4)

#### 1. Invariant
Metrics attribution and parity checks must be order-invariant, exhaustive across all declared columns and JSON keys, and identical across runtime policy constants, fixtures, samples, and oracle tables: `valid_acks` in `compute_funnel` must select the deterministically earliest-sequence `SkillReadAckRecord` regardless of input permutation via a shared `ack_rank_key`; cross-lesson task outcome conflicts must propagate to cohorts represented only by `WORK` `PARTIAL` rows on the conflicted task in both delivery orders; `A-P2` policy text and `MetricDefinition`'s exact 10 fields must match verbatim across code, fixtures, design samples, and oracle tests without masking duplicate Markdown headings or duplicate JSON keys.

#### 2. Sibling Sweep
- Extracted [`ack_rank_key`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L45-L47) (`(0, ack.event_seq, ack.ack_id) if ack.event_seq is not None else (1, 0, ack.ack_id)`) so both [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py#L191-L350) (`valid_acks[rid]`) and `patch_allowed_and_acked` use identical deterministic ordering across permutations, tie sequences with distinct `ack_id`, retry duplicates, invalid ACKs with earlier sequences, equal `ack.event_seq == patch.event_seq`, and `None` vs non-`None` sequences.
- Documented the shared monotonic `event_seq` domain between `SkillReadAckRecord` and `SkillPatchEventRecord` in `sp6-metrics-report-oracle.md` §1 & §5 and `sp6-handover-ledger.md` §5.1.
- Updated `DEFAULT_OPEN_POLICY_DECISIONS` `A-P2` in [`DEFAULT_OPEN_POLICY_DECISIONS`](../../src/superbrain/application/sp6_report.py#L297-L314), [`local_file_pin_restore_epochs.json`](../../tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) §4 Sample C / §7, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §2 / §5.1 to exact text `"VERIFIED_HOST local files with non-empty resource_digests and not red_local without a matching MCP Delivery count only in unattributed_local_digest_match_count."`.
- Verified [`test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2`](../../tests/domain/test_sp6_review_round32_ab.py#L103-L172) checks all `10` fields of `MetricDefinition` (`metric_id`, `category`, `definition`, `numerator`, `denominator`, `scope`, `dedup_key`, `filter_conditions`, `claim_label`, `coverage_fields` — zero non-existent `unit`/`inclusion_criteria` fields) across all `25` rows, enforces `object_pairs_hook` unique JSON keys and unique Sample headings, and verified [`test_r32_a_identical_envelope_work_partial_conflict_twin`](../../tests/domain/test_sp6_review_round32_ab.py#L175-L203) isolates identical-envelope `WORK COMPLETE` (`success` vs `failure`) propagation into a `WORK PARTIAL`-only sibling lesson in both input orders.
- Checked `local_only` unattributed fallback rules (`VERIFIED_HOST` + non-empty `resource_digests` + `not red_local` + zero matching Deliveries); unregistered refs, empty digests, unverified sources, and `red_local` remain isolated.

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | holds | Pure synchronous computation; retry/duplicate ACKs resolve deterministically regardless of arrival order after crash replay. |
| 2. Restore, rollback and migration rewind state | holds | Same `event_seq` domain across `ReadAck` and `SkillPatchEventRecord`; restore epochs remain keyed by 4-tuple `SkillRef`. |
| 3. Old binaries, old data, version fences | holds | `event_seq=None` legacy ACKs rank `(1, 0, ack_id)` behind sequence-bearing ACKs (`0, event_seq, ack_id`) cleanly. |
| 4. Every path to the same invariant | fixed here | Shared `ack_rank_key` aligns `valid_acks` map construction and `patch_allowed_and_acked`; `A-P2` aligned across DTO, JSON fixture, design Sample C, and ledger. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `valid_acks` output and `WORK PARTIAL` conflict propagation are permutation-invariant (`R32_A_ack_perm` + `round32_ab.py`). |
| 6. Authority, identity and scope | holds | `ack_rank_key` comparison preserves principal/work-context isolation already enforced in `_funnel_helpers.py`. |
| 7. Fail closed at limits and on the unknown | fixed here | Parser duplicate-heading and duplicate-JSON-key checks fail closed; `A-P2` requires `VERIFIED_HOST` + non-empty `resource_digests` + `not red_local`. |
| 8. What actually left, and to whom | holds | Redacted `local_only` events never enter `observed` and `valid_acks` never leaks foreign-principal ACKs. |
| 9. The world outside the daemon | not applicable | Pure domain aggregation over pre-validated server receipt DTOs. |
| 10. Evidence and oracles | fixed here | Verified via `test_r32_a_*`, `R32_A_ack_perm` RED->GREEN, and mutations `R32_A1`, `R32_A2`, `R32_A3` (all killed). |
| 11. The document agrees with itself | fixed here | Synced `sp6-metrics-report-oracle.md`, `sp6-handover-ledger.md`, Sample C, and `local_file_pin_restore_epochs.json` (eliminating `unit`/`inclusion_criteria` misclaims). |

---

### R32-B1 · Stream B Subnormal Quantile Threshold, Exact Fraction Peeking & Planned Look Schedule (codex-review-r31-b1 P1-1, P2-1; b2 P1-1, P1-2; b3 P1, P2-1)

#### 1. Invariant
Holdout statistical quantile evaluation and sequential alpha-spending checks must preserve exact mathematical tail fidelity down to the smallest IEEE-754 subnormals (`u = 2**-1074`) and enforce full-schedule budget integrity without float rounding inflation or large-integer `OverflowError`. Specifically: `normal_z_for_alpha` must enter the log-space Mills-ratio Newton path whenever `alpha / 2.0` would round to subnormal (`alpha < 2.0 * sys.float_info.min`) so odd subnormals like `3u` never collapse to `4u`; and `evaluate_peeking_alpha` must evaluate sequential alpha spending using exact `Fraction` arithmetic over a pinned `planned_look_alphas` schedule (`sum(Fraction) <= Fraction(nominal_alpha)` and exact `Fraction` match to `sequential_adjusted_alpha` for extra looks), unconditionally rejecting `stopped_early_on_significance=True` even under `allow_uncorrected_peeking`.

#### 2. Sibling Sweep
- Tightened [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66) threshold from `p == 0.0` (which only triggered when `alpha / 2.0` underflowed completely to zero, causing subnormal rounding distortion on `3u`/`5u`) to `if alpha >= 2.0 * sys.float_info.min:` for `-NormalDist().inv_cdf(alpha / 2.0)` and computing `log_p = -(math.log(alpha) - math.log(2.0))` with a 5-term asymptotic Mills-ratio series + 5 Newton-Raphson iterations for all `alpha < 2.0 * sys.float_info.min`.
- Rewrote [`evaluate_peeking_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L77-L127) using exact `fractions.Fraction`:
  - `stopped_early_on_significance=True` unconditionally returns `(True, nominal_alpha)` (even if `allow_uncorrected_peeking=True`).
  - Extra looks (`peek_count > allowed_peeks`, when `not allow_uncorrected_peeking`) require `sequential_alpha_spent=True`, pinned `planned_look_alphas` (`len >= peek_count` and exact `sum(Fraction(a) for a in planned_look_alphas) <= Fraction(nominal_alpha)`), AND exact `Fraction(sequential_adjusted_alpha) == Fraction(planned_look_alphas[peek_count - 1])`.
  - Within-plan looks (`peek_count <= allowed_peeks`) enforce `planned_look_alphas` when provided (with exact `Fraction` match if `sequential_alpha_spent=True`), or exact rational `Fraction(sequential_adjusted_alpha) * peek_count <= Fraction(nominal_alpha)` when unpinned + spent (supporting arbitrary integer `peek_count = 10**309` without float overflow).
- Updated [`PeekingContext`](../../src/superbrain/domain/measurement/holdout/models.py#L435-L461) (`has_violation_for` & optional `planned_look_alphas`), `D-H8` in [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), and `_evaluate_lesson_preliminary` / `evaluate_holdout_batch` in [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (incl. `eff_alpha` driving decision `(1 - eff_alpha)` CIs while keeping reported `itt.ci_95` at 95%).
- Checked with [`test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins`](../../tests/domain/test_sp6_review_round32_ab.py#L206-L253) against an independent 90-digit `Decimal` tail oracle across `u..5u` and both sides of `2 * sys.float_info.min`.

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | holds | Pinned `planned_look_alphas` and `Fraction` peeking evaluation are stateless pure functions of observation context. |
| 2. Restore, rollback and migration rewind state | holds | Evaluation operates per cohort on pinned `QualityGateConfig` & `PeekingContext` fields cleanly. |
| 3. Old binaries, old data, version fences | fixed here | Unpinned spent looks within `allowed_peeks` stay backwards-compatible under exact `Fraction`, while extra looks require pinned `planned_look_alphas`. |
| 4. Every path to the same invariant | fixed here | Both `evaluate_peeking_alpha` and `PeekingContext.has_violation_for` execute identical rational rules; both reporting/decision CI paths use `normal_z_for_alpha`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Exact `Fraction` integer multiplication eliminates float division overflow even at `peek_count=10**309`. |
| 6. Authority, identity and scope | holds | Early-stop flag cannot be bypassed via `allow_uncorrected_peeking`. |
| 7. Fail closed at limits and on the unknown | fixed here | `u`, `2u`, `3u`, `4u`, `5u` odd/even subnormals, `3u / 2` budget overrun, missing `planned_look_alphas`, and `stopped_early_on_significance=True` all fail closed. |
| 8. What actually left, and to whom | holds | Decision `(1 - eff_alpha)` CI gates `causal_benefit_supported`/`dormant_recommended` strictly while `itt.ci_95` remains fixed at 95%. |
| 9. The world outside the daemon | not applicable | Pure domain statistics and gate evaluation without OS/network I/O. |
| 10. Evidence and oracles | fixed here | 90-digit `Decimal` oracle (`test_r32_b_normal_quantile_*`), `R32_B_3u_subnormal_z`/`R32_B_peeking_unpinned` RED->GREEN, mutations `R32_B1..R32_B3` killed. |
| 11. The document agrees with itself | fixed here | `sp6-holdout-design.md`, `sp6-handover-ledger.md`, and `sp6_holdout_report.py` `D-H8` state exact `2 * sys.float_info.min`, Mills-ratio + 5 Newton steps, and `planned_look_alphas` rules. |

---

### R32-B2 · Stream B Non-Focal Propensity, Task Policy Refs, Request Digest, Parser & Manski/Twin Oracles (codex-review-r31-b1 P2-2, P2-3; b2 P2-1..P2-3, P2-6; b3 P2-2..P2-4, P2-6)

#### 1. Invariant
Every non-focal active `SHOW` assignment in Option (i), every cohort ref participating on a drifted `WORK` task, every request digest identifier, every serialized observation key, and every causal/oracle witness must preserve its exact structural contract end-to-end: non-focal active `SHOW` (`in_denominator=False`) requires `assignment_probability == 1.0`; task policy drift on excluded/skill-only tasks must taint participating refs across other batch tasks without poisoning unrelated clean refs; `parse_holdout_observation` must reject non-`str` keys before set subtraction; `compute_request_digest` and `OpenPolicyDecisionRef` must enforce domain ID/type contracts; and oracle suites must independently verify exact assignments, isolated single gates, identical `policy_version` cooldowns, Manski `-harm_margin` boundaries, post-dedup exposure tiers, and JSON round-trips.

#### 2. Sibling Sweep
- [`CandidateAssignment`](../../src/superbrain/domain/measurement/holdout/models.py#L274-L313) (`_validate` helper) and [`classify_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L116-L197) now enforce `assignment_probability == 1.0` for active non-focal `SHOW` (`in_denominator=False`), rejecting `0.5` or other non-`1.0` propensities cleanly.
- [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491) tracks `task_policy_refs` across all `WORK` deliveries (incl. excluded/skill-only) so drifted refs lose `pipeline_has_valid_assignments` on their own cohorts (`if ref in by_lesson_task`) without poisoning unrelated clean lessons; confirmed Option (i) cross-arm union `opt1_denom_refs | opt1_held_refs` propagates per-lesson violations to both participating cohorts.
- [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L351-L432) validates `type(k) is str` for all keys before computing unknown-key set difference (`raw.keys() - ...`), blocking non-`str` objects whose `__eq__`/`__hash__` collide with valid field names.
- [`compute_request_digest`](../../src/superbrain/domain/measurement/holdout/simulator.py#L41-L55) calls `require_opaque_id` on `(task_id, principal_id, repo_id, checkout_id)`; [`compare_option_i_vs_option_ii`](../../src/superbrain/domain/measurement/holdout/simulator.py#L430-L443) validates `policy_version_prefix`; [`OpenPolicyDecisionRef`](../../src/superbrain/application/sp6_holdout_report.py#L90-L102) enforces non-empty `str` across all 5 fields; `HoldoutSimulator` raises `BrainError(ErrorCode.INVALID_INPUT)` on post-init mutation.
- [`test_option_i_vs_option_ii_comparison_and_canonical_dto`](../../tests/domain/test_sp6_holdout_oracle.py#L78-L165), [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L278), [`test_edge_invariants_restore_epoch_dedup_and_bh_multiplicity`](../../tests/domain/test_sp6_holdout_oracle.py#L281-L330), [`test_r32_b_isolated_twins_cooldown_drift_and_propensity`](../../tests/domain/test_sp6_review_round32_ab.py#L259-L320), and [`test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip`](../../tests/domain/test_sp6_review_round32_ab.py#L323-L389) verify: independent expected assignment tuples across Option (i)/Option (ii) + re-evaluated swap twin, `expected_dormant_recommended` per case, `ext_base` positive control + 5 isolated single-gate twins (incl. `stopped_early_on_significance=True` at valid peek count and single-gate harm missingness block), identical-`policy_version` cooldown twin, Manski upper-bound `-harm_margin` boundary, decision-CI vs reported-CI isolation for both benefit and harm, post-dedup exposure tiers across restore epochs, and `compare_option_i_vs_option_ii` JSON round-trip.

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | holds | `compute_request_digest` idempotency keys validate opaque IDs before hashing or replay lookup. |
| 2. Restore, rollback and migration rewind state | fixed here | Post-dedup exposure tiers (`read_ack`/`served_only`/`unknown`) verified per restore epoch (`round32_ab.py`). |
| 3. Old binaries, old data, version fences | fixed here | `allow_legacy_omitted=False` parser checks non-`str` eq-colliding keys before set diff and validates `OpenPolicyDecisionRef`. |
| 4. Every path to the same invariant | fixed here | Non-focal active `SHOW` `assignment_probability == 1.0` enforced in both `CandidateAssignment` and `classify_observation`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `task_policy_refs` violation scoping isolates drifted excluded/skill refs without poisoning unrelated clean lessons. |
| 6. Authority, identity and scope | fixed here | `compute_request_digest` validates all 4 scope/principal IDs; `HoldoutSimulator` rejects setattr with `BrainError`. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`str` parser keys, `assignment_probability=0.5` on non-focal `SHOW`, bad `policy_version_prefix`, and empty `OpenPolicyDecisionRef` fields all raise `BrainError`. |
| 8. What actually left, and to whom | fixed here | Exposure-only `HOLDOUT` contamination and single-gate missingness twins verified on clean baseline cohorts. |
| 9. The world outside the daemon | not applicable | Pure in-memory domain oracle and typed application DTO serialization. |
| 10. Evidence and oracles | fixed here | Independent expected Option (i/ii) map, pairwise/isolated causal twins, `R32_B_nonfocal_show_1_0`/`R32_B_non_str_eq_key` RED->GREEN, `R32_B4..B9` killed. |
| 11. The document agrees with itself | fixed here | Updated `sp6-holdout-design.md` Lens #4/#7/#10 and `sp6-handover-ledger.md` §1.4/§5.1/§5.2. |

---

### R32-C1 · Stream C Mandatory 4-Tuple Pre-Emit State, Dispatch Expiry, CAS Completion & Warm Restore Merge (codex-review-r31-c1 P1-1..P1-3, P2-4; c2 P1-1, P1-2, P2-4; d P1-2)

#### 1. Invariant
External public-bundle publish and restore lifecycles must never observe a stale writer lock, dispatch after approval expiry, overwrite newer policy/HWM state during completion, or spuriously reject an original caller-ID intent paired with a `reconciled-seq-N` reconstruction of the identical export sequence: `pre_emit_state_fn` must unconditionally return the 4-tuple `(policy, rights_matrix, main, lock)` verified against lock-only drift (`reconciliation_required`, `security_epoch_hwm`, etc.) and dispatch-time `dispatch_now_fn`; post-emit completion must enforce `_monotonic_pol_lock` (epochs, markers, revocations, HWMs, nonces) across live state + intent state and invoke a 2-arg CAS hook `on_export_completed(p_done, fin_pol)` (`False` keeps `completed=False`) plus `refresh_monotonic_post_commit_state` across uncompleted/error paths; and `_merge_same_seq_intents` must bidirectionally merge caller-ID <-> `reconciled-seq-N` pairs sharing destination, manifest digest, and closure.

#### 2. Sibling Sweep
- [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284) mandates a 4-tuple `(policy, rights_matrix, main, lock)` (3-tuples rejected explicitly), verifying `policy`, `rights_matrix`, `main`, AND live `lock` against `cur_pol`/`cur_lock` (capturing lock-only drift such as `reconciliation_required=True` or HWM changes) plus `APPROVAL_POLICY_VERSION_MISMATCH` on `risk_policy_version` changes.
- [`verify_post_commit_dispatch`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L287-L322) & [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) accept `dispatch_now_fn` and check `disp_now >= approval.message.expires_at` immediately before `emit_fn` (blocking filter/commit callbacks that span expiry).
- [`_monotonic_pol_lock`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L350-L403), [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), and [`refresh_monotonic_post_commit_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L425-L445) verify post-emit state against `max(cur_pol, p_intent)` & `max(cur_lock, l_intent)` (`security_epoch`, `lock.security_epoch_hwm`, quarantine markers, revocations, nonces); `on_export_completed(p_done, fin_pol)` receives expected `fin_pol` for storage CAS (returning `False` yields `completed=False`), and uncompleted/exception branches refresh monotonic state cleanly.
- [`_merge_same_seq_intents`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L226-L261) & [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280) generalize same-sequence reconciliation to merge caller-assigned `export_id <-> reconciled-seq-N` bidirectionally alongside `UNEMITTED_WITHDRAWN <-> reconciled-seq-N` when destination, manifest digest, and skill closure match (while still rejecting conflicting same-sequence digests/closures).
- Updated [`test_case104_crash_main_restore_and_component_quarantine`](../../tests/domain/test_sp6_public_bundle_oracle.py#L326-L396) & [`test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`](../../tests/domain/test_sp6_review_round32_cd.py#L110-L238) covering real filter-induced state updates, lock-only latch drift, dispatch-time expiry, regressed post-emit HWM/markers, 2-arg CAS `False` / persistence rejection, repeated caller-ID <-> `reconciled-seq-N` warm restore + post-restore source & filtered digest quarantine queries.

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | fixed here | 4-tuple `pre_emit_state_fn`, `dispatch_now_fn`, `_monotonic_pol_lock`, `on_export_completed(p_done, fin_pol)`, and `refresh_monotonic_post_commit_state` close pre-emit and post-emit crash/race gaps. |
| 2. Restore, rollback and migration rewind state | fixed here | Bidirectional caller-ID <-> `reconciled-seq-N` merge in `_guards.py` preserves original vs reconciled exports across repeated warm restores. |
| 3. Old binaries, old data, version fences | fixed here | 3-tuple `pre_emit_state_fn` callbacks fail closed (`BrainError`) rather than reusing stale lock snapshots. |
| 4. Every path to the same invariant | fixed here | Both `exporter.py` and `sp6_public_bundle.py` enforce 4-tuple `(pol, rights_matrix, main, lock)` + CAS completion uniformly. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Concurrent policy/HWM advances during `filter_fn` or `emit_fn` cannot be regressed by stale completion snapshots (`_monotonic_pol_lock`). |
| 6. Authority, identity and scope | fixed here | `dispatch_now_fn` blocks expired approvals immediately before external `emit_fn` invocation. |
| 7. Fail closed at limits and on the unknown | fixed here | Lock-only latch drift, 3-tuple reader, `disp_now >= expires_at`, regressed HWM/markers, and CAS `False` fail closed without silent overwrite. |
| 8. What actually left, and to whom | holds | Zero unverified emits on drift/expiry; reconciled export intents remain uniquely bound per sequence. |
| 9. The world outside the daemon | fixed here | Storage persistence receives exact expected snapshot `fin_pol` in `on_export_completed(p_done, fin_pol)` for optimistic CAS. |
| 10. Evidence and oracles | fixed here | `test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas`, `R32_C_4tuple_mandatory_and_overcap_dest` RED->GREEN, mutations `R32_C1..R32_C5` killed. |
| 11. The document agrees with itself | fixed here | Docs & Errata updated to exact 4-tuple `(pol, rights_matrix, main, lock)`, `APPROVAL_POLICY_VERSION_MISMATCH`, and `dispatch_now_fn`. |

---

### R32-C2 · Stream C Over-Cap Destination, 7-Field DTO Clear, FilterPolicy & Container/UTF-8 Guards (codex-review-r31-c1 P2-1, P2-2; c2 P1-3, P2-1, P2-2; d P1-4, P2-1; c8ead18c P2-1)

#### 1. Invariant
No privacy-sensitive metadata (`destination`, `public_skill_ids`, `revoked_public_ids`, `manifest_digest`, `archive_digest`, `export_id`, `approval_subject_id`) may ever be echoed when privacy scanning fails or cannot verify the full candidate batch, and every model/helper/facade boundary must validate structural types and collection limits before traversing nested fields. Specifically: over-cap staging or publishing sets `destination=None` (`scan_ok=False` when candidate traversal stops early); `_op_result` clears all 7 sensitive fields whenever `priv_rej` or `not leak_ok`; `FilterPolicy` is validated upfront in `are_observed_manifests_privacy_clean`, `query_revocation_ledger`, and `reconcile_public_bundle_history`; and container/UTF-8/uniqueness checks run pre-traversal across `SkillCandidate`, `PublicManifestSkillEntry`, `StagedPublicBundle`, `PublicBundleArchive.validate_strict`, `ExportIntentRecord.validate_header`, and `publish_public_bundle_checked`.

#### 2. Sibling Sweep
- [`collect_valid_candidate_tokens_with_completeness`](../../src/superbrain/application/_sp6_bundle_helpers.py#L117-L173) tracks completeness (`scan_ok`); when candidate batch exceeds `MAX_BUNDLE_SKILLS` or contains unverified nested items, [`stage_public_bundle_for_approval`](../../src/superbrain/application/sp6_public_bundle.py#L227-L262) and [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L265-L367) emit `destination=None` instead of unfiltered `safe_rejected_destination`.
- [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) sets `clear_meta = priv_rej or not leak_ok` and scrubs all `7` fields (`destination`, `public_skill_ids`, `revoked_public_ids`, `manifest_digest`, `archive_digest`, `export_id`, `approval_subject_id`) plus sets `leak_scan_passed=False` when `priv_rej` is true (verified with non-`None` digests/`export_id`/`subject_id` and `leak_ok=False` in `round32_cd.py`).
- [`are_observed_manifests_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py#L265-L315), [`query_revocation_ledger`](../../src/superbrain/application/sp6_public_bundle.py#L369-L393), [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L396-L440), and [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py#L348-L391) validate `FilterPolicy` upfront (`BrainError(ErrorCode.INVALID_INPUT)` even on empty ledgers/custom `filter_fn`), check `LineageRef.source`, and re-raise `BrainError` from `filter_fn` callbacks cleanly.
- [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py#L109-L185) enforces `len(candidates) <= MAX_BUNDLE_SKILLS` BEFORE traversing `rights_matrix`; [`publish_public_bundle_checked`](../../src/superbrain/application/sp6_public_bundle.py#L265-L367) freezes `cands_snap = tuple(current_candidates)` against callback mutation; [`SkillCandidate`](../../src/superbrain/domain/improvement/public_bundle/models.py#L250-L278) & [`PublicManifestSkillEntry`](../../src/superbrain/domain/improvement/public_bundle/models.py#L305-L322) check `len(resources) <= MAX_SKILL_RESOURCES` pre-traversal; [`StagedPublicBundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L151-L208) revalidates nested `ExportedSkillRecord` & `target_destination` inside guarded boundaries; [`PublicBundleArchive`](../../src/superbrain/domain/improvement/public_bundle/models.py#L407-L439) `.validate_strict()` & `ExternalPublishedRegistry` reject non-UTF-8 file bytes; [`ExportIntentRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L465-L497) `.validate_header()` enforces unique skill refs & mapping paths.
- Extended [`manifest_and_rights_cases.json`](../../tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json) from `27` to `29` cases adding two `ACTIVE` marker twins, and verified `expected_reject_code` / `expected_public_id` null/decision parity in [`test_manifest_rights_matrix_and_fail_closed_twins`](../../tests/domain/test_sp6_public_bundle_oracle.py#L158-L240) and sentinels/UTF-8/`cands_snap` in [`test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade`](../../tests/domain/test_sp6_review_round32_cd.py#L241-L342).

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | holds | `cands_snap` snapshot freeze & unique `ExportIntentRecord.validate_header` prevent mid-flight mutation or ambiguous resume closures. |
| 2. Restore, rollback and migration rewind state | fixed here | Duplicate refs/paths fail in `ExportIntentRecord.validate_header` across constructors, policy states, migration, and restore. |
| 3. Old binaries, old data, version fences | fixed here | `PublicBundleArchive.validate_strict` and `ExternalPublishedRegistry.record_received` enforce UTF-8 before archival wire acceptance. |
| 4. Every path to the same invariant | fixed here | All 4 helpers and all 4 facade functions enforce `FilterPolicy` type guards; `_op_result` scrubs all 7 metadata fields on any privacy failure. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Pre-traversal `256`-item sentinels (`257` fails cleanly via `_FailIterSeq`) prevent unbounded traversal across readiness, candidate, manifest, and publish paths. |
| 6. Authority, identity and scope | holds | Non-UTF-8 rejection preserves readiness error classification while blocking invalid external archives. |
| 7. Fail closed at limits and on the unknown | fixed here | Bad `FilterPolicy`, malformed `LineageRef.source`, non-UTF-8 archive bytes, duplicate intent paths, `257`-item sentinels, and `leak_ok=False` all fail closed (`BrainError`). |
| 8. What actually left, and to whom | fixed here | Over-cap batches yield `destination=None`; `_op_result` scrubs all 7 fields (`destination`, `public_skill_ids`, `revoked_public_ids`, `manifest_digest`, `archive_digest`, `export_id`, `approval_subject_id`). |
| 9. The world outside the daemon | fixed here | `ExternalPublishedRegistry.record_received` runs `archive.validate_strict()` rejecting non-wire-serializable non-UTF-8 bytes. |
| 10. Evidence and oracles | fixed here | `29`-case Stream C matrix (`ACTIVE` marker twins), `round32_cd.py:L241-L342` sentinels, and `R32_C6..R32_C8` killed. |
| 11. The document agrees with itself | fixed here | Updated `sp6-public-bundle-revocation.md` and `sp6-handover-ledger.md` to exact 7-field `_op_result`, `scan_ok=False -> dest=None`, and `29` cases. |

---

### R32-D · Stream D fin_world Grant Issuance, Phase-2 Scope Digest, Markdown Risk, Caps & Isolated C<->D Matrix (codex-review-r31-c1 P2-3; c2 P2-3; d P1-1, P1-3, P2-1..P2-3; c8ead18c P2-2)

#### 1. Invariant
Auto-generated proposal authority, drift validation, and cross-stream boundary checks must enforce identical strict invariants at recovery-grant issuance, Phase-2 message intake, Q25 path traversal, managed Markdown risk, and isolated single-field `C<->D` tests: `evaluate_end_to_end_oracle` must pass the final apply-time `fin_world` (never Phase-2 `app_world`) to `issue_recovery_grant`; `matches_approval_message` must recompute and verify `expected_phase2_skill_scope_digest(record)` against `record.skill_scope`; pre-Q25 target caps must execute before target normalization/iteration and `live.skill_resource_digests` must type-check `ResourceDigest` before sorting; `c1`/`c4` must hold `RiskLevel.HIGH` whenever any target is non-`MARKDOWN` or has `managed_slice_digest=None`; and the `C<->D` boundary matrix must isolate every single field independently across Phase 2, Phase 3, `STATIC` `recovery_scope`, and grant paths with exact rejection codes.

#### 2. Sibling Sweep
- [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L403-L462) now invokes [`issue_recovery_grant`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L241-L283) with `fin_world` (`issue_recovery_grant(approved_rec, fin_world, ...)`), ensuring downgraded `shell` Layer-2 state cannot mint a terminal grant after `app_world` approval (closing both direct issuance and subsequent `apply_proposal` with nonce preservation).
- [`matches_approval_message`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L191-L243) verifies `record.skill_scope` matches [`expected_phase2_skill_scope_digest`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L40-L48) whenever present (rejecting legacy R30 C6 pending records without `proposal_id`-bound scope digests at message matching prior to approval receipt acceptance or grant issuance).
- [`detect_policy_and_target_drift`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L114-L188) validates `all(isinstance(d, ResourceDigest) for d in live.skill_resource_digests)` upfront; [`evaluate_proposal_generation`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L339-L447) checks `len(request.targets) > _MAX_TARGETS` and `STATIC` `len(request.targets) + 1 > _MAX_RESOURCES` BEFORE `_check_q25_targets` iterates or normalizes `request.targets`.
- [`_generate_static`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336) enforces `RiskLevel.HIGH` (`terminal` forbidden) on `c1`/`c4` if any target has `managed_format is not ManagedFormat.MARKDOWN` or `managed_slice_digest is None`.
- [`test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown`](../../tests/domain/test_sp6_review_round32_cd.py#L345-L493) verifies: downgraded `fin_world` grant rejection (with valid grant positive control and nonce state check), legacy R30 C6 digest rejection, pre-Q25 `_FailIterSeq` sentinels at `1024`/`1025` & bad `live.skill_resource_digests`, full `c1`/`c4`/C6 `allowed_channels` & Layer-2 shell harness matrix (empty, non-shell only, mixed, all verified, and `RAW`/`slice=None` forced `HIGH` even when Layer-2 passes), and the complete isolated single-field `C<->D` boundary matrix (`C->D` Phase-2 `subject_id`/`resource_digests`/`action`/`expires_at`, Phase-3 `apply_proposal` single-field mismatches, `STATIC` `recovery_scope` `CONTINUE` vs `CONTINUE_OR_ROLLBACK`, isolated `grant_active` & `grant_trust_generation`, `D->C` isolated `action=POLICY_CHANGE` on clean message + exact `reject_code` + positive `ExternalPublishedRegistry` publish control + zero commits/uploads/head updates on rejection).

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | fixed here | `fin_world` validation runs before nonce burn in `issue_recovery_grant`; failed drift leaves nonces unconsumed and zero grants registered. |
| 2. Restore, rollback and migration rewind state | fixed here | Legacy pre-R31 C6 records fail `matches_approval_message` (`expected_phase2_skill_scope_digest`) on both direct apply and grant paths. |
| 3. Old binaries, old data, version fences | fixed here | `expected_phase2_skill_scope_digest` blocks legacy R30 C6 records across approval and grant verification paths. |
| 4. Every path to the same invariant | fixed here | Both `apply_proposal` and `issue_recovery_grant` enforce identical live `fin_world` Layer-2 & channel policy rules. |
| 5. Concurrency, shutdown and cutoffs | fixed here | `_MAX_TARGETS` (`1024`) and `STATIC` `len + 1 > _MAX_RESOURCES` execute before Q25 iteration (`_FailIterSeq` verified at `1024`/`1025`). |
| 6. Authority, identity and scope | fixed here | Isolated single-field `C<->D` tests confirm Phase-2 `proposal_id` scope binding, `STATIC` `recovery_scope`, `action=POLICY_CHANGE`, and grant trust generation/active flags. |
| 7. Fail closed at limits and on the unknown | fixed here | Bad `live.skill_resource_digests`, over-cap targets (`_FailIterSeq`), `c1`/`c4` `RAW`/`slice=None` targets, downgraded `fin_world`, and legacy C6 records all fail closed. |
| 8. What actually left, and to whom | fixed here | Every negative `C<->D` single-field mutation records zero emissions, zero registry uploads, zero committed intents, and zero simulated head updates. |
| 9. The world outside the daemon | fixed here | Managed Markdown (`ManagedFormat.MARKDOWN` + `managed_slice_digest`) gating on `c1`/`c4` keeps arbitrary/unbounded formats out of terminal low-risk auto-apply. |
| 10. Evidence and oracles | fixed here | `test_r32_d_*`, `R32_D_fin_world_and_markdown_risk` RED->GREEN, and mutations `R32_D1..R32_D5` killed (`round32_cd.py:L345-L493`). |
| 11. The document agrees with itself | fixed here | `sp6-change-proposal-oracle.md`, `sp6-handover-ledger.md`, and `2026-12-06-sp6-round31-fix-notes.md` Errata synced to `round32_cd.py` and actual rules. |

---

### R32-E · Docs Sync, Historical Errata, Honest Disclosures & Receipt/Bundle Traceability (codex-review-r31-a P2-4, P2-6, P2-7; b1 P2-4; b2 P2-4, P2-5; b3 P2-5, P2-6; c1 P2-4, P2-5; c2 P2-5, P2-6; d P2-4; c8ead18c P2-3, P2-4)

#### 1. Invariant
Every design specification, handover ledger, historical fix-note, gate receipt, and Codex review bundle must state verbatim, independently reproducible facts for the pinned commit: callback tuples, domain error codes, DTO fields cleared, statistical formulas, module inventories, `#L...` AST citations, finding IDs, and SHA-scoped test/mutation receipts must match actual source and tool output without cross-commit conflation, invented schema fields, or broken anchor references.

#### 2. Sibling Sweep
- **Stream A docs & tests parity:** Removed non-existent `unit`/`inclusion_criteria` claims from `sp6-handover-ledger.md` §2 and added `25`-row x `10`-field `MetricDefinition` parity checks in `test_sp6_review_round32_ab.py`; aligned `A-P2` across `sp6_report.py`, `sp6-metrics-report-oracle.md`, `local_file_pin_restore_epochs.json`, and `sp6-handover-ledger.md`; added `_funnel_helpers.py` and shared `event_seq` domain rules to `sp6-metrics-report-oracle.md`; corrected `13/13` audit leaves (replacing `10/10`) and extended [`test_r20_ab_p1_1_lesson_benefit_contradiction_and_fixture_durability`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103) anchor ranges.
- **Stream B docs & DTO parity:** Corrected [`_DEFAULT_OPEN_DECISIONS`](../../src/superbrain/application/sp6_holdout_report.py#L105-L137) `D-H8` (unconditional rejection of early-stop even when `allow_uncorrected_peeking`, pinned `planned_look_alphas` for extra looks), amended into `9d89797c`; updated `sp6-holdout-design.md` and `sp6-handover-ledger.md` on exact `2 * sys.float_info.min` threshold, 5-term Mills-ratio series + 5 Newton steps (eliminating `math.erfc`/survival-bracketing misstatements), `INELIGIBLE_INACTIVE` vs randomized non-`ACTIVE` bucket routing, `D-H9` Manski `< -harm_margin`, and corrected [`test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions`](../../tests/domain/test_sp6_review_round31_ab.py#L369-L425) citation.
- **Stream C/D docs & annotations:** Aligned `sp6_public_bundle.py`, `sp6-public-bundle-revocation.md`, and `sp6-handover-ledger.md` on mandatory 4-tuple `(policy, rights_matrix, main, lock)` reader signature, `APPROVAL_POLICY_VERSION_MISMATCH`, `dispatch_now_fn`, facade vs domain `intent_committed_unemitted` split, accurate `reconciliation_required` semantics, 7-field `_op_result` redaction, `_guards.py`/`_publish_verify.py` §1 inventory, and isolated `C<->D` single-field `round32_cd.py` coverage.
- **Historical Errata & Provenance:** Updated [`2026-12-06-sp6-round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md) (`d1c61cdb` `_schema.py` snapshot scope), [`2026-12-06-sp6-round30-fix-notes.md`](2026-12-06-sp6-round30-fix-notes.md) (`P05..P08` peeking & `observation_completeness=null` scope), [`2026-12-06-sp6-round31-fix-notes.md`](2026-12-06-sp6-round31-fix-notes.md) (`## Round-32 Errata` correcting [`compute_terminal_eligibility`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py#L29-L37), 4-tuple `(pol, rights_matrix, main, lock)`, `_stats.py` Mills-ratio formula, R30 finding ID attributions, and `causal_gates_positive_and_negative_twins.json` `1,663,888` B git diff / `582KB` compact JSON figures), and `sp6-handover-ledger.md` (`37` source files mypy scope, separate C1 vs C2 gate receipts, `5dfbfd8d` R23 docs-only timing correction).
- **Receipts & Codex R32 Bundles:** Recorded full isolated RED/GREEN traces + pytest node outputs (`Section 4`), `25/25` single-site mutations with exact file:line, Orig/Mut diff, and failing pytest node assertion (`Section 5`), separate `c1-r32-gates.txt` (`Section 6`) vs `c2-r32-gates.txt`, and built pure-LF `< 795,000` B Codex R32 bundles with verified `codex-r32-bundle-manifest.txt`.

#### 3. Lens Table

| Lens | Status | Rationale / Evidence |
|---|---|---|
| 1. Crash between two durable steps | holds | All docs separate domain errors from facade classifications and reflect mandatory 4-tuple crash/restart hooks. |
| 2. Restore, rollback and migration rewind state | holds | Historical fix notes & ledger pin exact commit SHAs for shifted historical line counts and restore merge behavior. |
| 3. Old binaries, old data, version fences | holds | Version-fence behaviors (`APPROVAL_POLICY_VERSION_MISMATCH`, `allow_legacy_omitted=False`, `planned_look_alphas`) match implementation. |
| 4. Every path to the same invariant | holds | `_funnel_helpers.py`, `_stats.py`, `_guards.py`, and `_publish_verify.py` helper invariants documented identically across streams. |
| 5. Concurrency, shutdown and cutoffs | holds | Codex R32 bundles enforce `< 795,000` B, `cr=0` LF hygiene, and separate SHA-pinned gate timings without conflation. |
| 6. Authority, identity and scope | holds | Facade `sp6_public_bundle.py` annotations, reader tuples, and `C<->D` Phase-2/Phase-3 bindings match actual runtime code. |
| 7. Fail closed at limits and on the unknown | holds | Over-cap `destination=None`, 7-field `_op_result`, non-`str` keys, subnormal thresholds, and exact `Fraction` peeking limits documented cleanly. |
| 8. What actually left, and to whom | holds | All docs report exact 7-field privacy scrub (`destination`, `public_skill_ids`, `revoked_public_ids`, `manifest_digest`, `archive_digest`, `export_id`, `approval_subject_id`). |
| 9. The world outside the daemon | not applicable | Documentation, receipt, and review-bundle synchronization (`Commit R32-2` docs-only commit). |
| 10. Evidence and oracles | fixed here | `red-green-r32.txt` + `mutation-receipts-r32.txt` embedded verbatim; `c1-r32-gates.txt` distinguished from post-C2 `c2-r32-gates.txt`. |
| 11. The document agrees with itself | fixed here | Verified via updated `check_docs_portability.py` (`ALL_DOCS_PORTABLE_AND_VALID=True`) + post-C2 pytest doc-parity suites (`173 passed, 0 failed`). |

---

## 3. Verbatim Commit R32-1 Manifest (`9d89797c42a32be8e99251d4439b66a95413c386`, `42` Files)

All `42` modified/added files in `git diff --name-only dd6c54166f7e15fee05dcbe95d7d782c87b16b5c..9d89797c42a32be8e99251d4439b66a95413c386` (all `.py` files `<= 500` lines, pure LF `cr=0`):

| File (`src/` / `tests/` / `tests/fixtures/`) | Git Blob SHA-1 | Lines | CR Bytes |
| --- | --- | ---: | ---: |
| `src/superbrain/application/_sp6_bundle_helpers.py` | `e53f31218d574cca8d9a318e2c1f1a9062009991` | 402 | 0 |
| `src/superbrain/application/sp6_holdout_report.py` | `e8c33c65307e568a89d46c7a04d8fbfc72cc01e1` | 496 | 0 |
| `src/superbrain/application/sp6_public_bundle.py` | `90e602ad77945290dcf3c612be76c6ad465e02fa` | 426 | 0 |
| `src/superbrain/application/sp6_report.py` | `f3a29e04fb301be522c45259be64f8236ac0491c` | 499 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/_drift.py` | `ebacea3c397066d77ed37356848a9fe51c767882` | 320 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/generator.py` | `e1b0eb9d877859cec8c9533fb9cbaf91fa0162b4` | 435 | 0 |
| `src/superbrain/domain/improvement/proposal_gen/oracle.py` | `02e584d2853923112597e112da2e520345af0f21` | 496 | 0 |
| `src/superbrain/domain/improvement/public_bundle/_guards.py` | `e0245cec10de2795bf62e3a641c1fbca7e1d3072` | 201 | 0 |
| `src/superbrain/domain/improvement/public_bundle/_publish_verify.py` | `3843fcf20a10d65999bc571277b6dc53878a27b1` | 391 | 0 |
| `src/superbrain/domain/improvement/public_bundle/exporter.py` | `36f2416cd8f70af2d90b5ccc36521ad3e59ae18e` | 401 | 0 |
| `src/superbrain/domain/improvement/public_bundle/models.py` | `0d46831ce51426a38406185002c3a905d6485da0` | 499 | 0 |
| `src/superbrain/domain/improvement/public_bundle/revocation.py` | `b18b2356122b5724f1ea0d2be13a0a292f44aebb` | 499 | 0 |
| `src/superbrain/domain/measurement/holdout/_classify.py` | `bc9892d1a96381e6021970bc1acaac48974bc5c7` | 432 | 0 |
| `src/superbrain/domain/measurement/holdout/_stats.py` | `cd2000a6a551536ed61f49a406e469e389954dd3` | 150 | 0 |
| `src/superbrain/domain/measurement/holdout/_validate.py` | `119f98cfee725824711ba92420c950962456037c` | 249 | 0 |
| `src/superbrain/domain/measurement/holdout/evaluator.py` | `79d8505391b3ada4a1fe0c7a305735efdab73bb7` | 491 | 0 |
| `src/superbrain/domain/measurement/holdout/models.py` | `83fbbd084995ef6f80d1cd46a7b07e9747e086f7` | 499 | 0 |
| `src/superbrain/domain/measurement/holdout/simulator.py` | `42a8578d4ed763f6658fbe407802032300bbbe99` | 499 | 0 |
| `src/superbrain/domain/measurement/metrics/_funnel_helpers.py` | `ceb65b51d1ed3a0f235ecfbcd4eb030628e677ed` | 123 | 0 |
| `src/superbrain/domain/measurement/metrics/calculator.py` | `d48355a03cb61c8bb6cb1fce206da485d5afb44c` | 492 | 0 |
| `tests/domain/test_sp6_holdout_oracle.py` | `8f375178b73afeb7464b242a4455c87be802d805` | 500 | 0 |
| `tests/domain/test_sp6_public_bundle_oracle.py` | `c10f9496a7b9a51dca5e6583d5471f540cd612c0` | 500 | 0 |
| `tests/domain/test_sp6_review_remediations.py` | `b4872cd27756096fd666b7b67275c66fa34b83e7` | 485 | 0 |
| `tests/domain/test_sp6_review_round15.py` | `8759113c60201c95ed8dfff65482bbc7bf9eea83` | 471 | 0 |
| `tests/domain/test_sp6_review_round16.py` | `a837ca5d6c5569100b74af7dbad5b6ad78d62c17` | 499 | 0 |
| `tests/domain/test_sp6_review_round18.py` | `86912d3b0bb81c49b3d1317c01b34ae492e6073a` | 166 | 0 |
| `tests/domain/test_sp6_review_round19_cd.py` | `657eeb7c830a7be032250bd958be6837f53f6895` | 414 | 0 |
| `tests/domain/test_sp6_review_round20_ab.py` | `9e6a678c8075cd32cb02b4ee859f1cb537d25b99` | 395 | 0 |
| `tests/domain/test_sp6_review_round20_cd.py` | `23042f369c7ea1d0981ab22eaa872c4da23520ec` | 404 | 0 |
| `tests/domain/test_sp6_review_round22_cd.py` | `d44f0ff34d0cf30fbfba0d0472e8d95bbd32f5e8` | 388 | 0 |
| `tests/domain/test_sp6_review_round23_ab.py` | `b7865e621f1e760e383d896867eb938a91a0fff2` | 338 | 0 |
| `tests/domain/test_sp6_review_round23_cd.py` | `cb35d506cb912e17cc062c9ac68fc2fa42b943ed` | 498 | 0 |
| `tests/domain/test_sp6_review_round3.py` | `e78c7ec0ccd59951ee780fe538164d5cfd5b6b17` | 195 | 0 |
| `tests/domain/test_sp6_review_round30_ab.py` | `8fb16af0d3b1ada64ee56c627020d23fa0920762` | 394 | 0 |
| `tests/domain/test_sp6_review_round30_cd.py` | `7512714838c99f049e5dd6d24b48f701bec3ff43` | 497 | 0 |
| `tests/domain/test_sp6_review_round31_ab.py` | `98c9ed52e3fb78352072e55d4ed2a49bc88c345a` | 420 | 0 |
| `tests/domain/test_sp6_review_round31_cd.py` | `eafe27d6ec47932d080d35a0331bc8ed4ac349b2` | 496 | 0 |
| `tests/domain/test_sp6_review_round32_ab.py` | `a56634d8f0e4ef3e940254afb5c7540a06e19aab` | 386 | 0 |
| `tests/domain/test_sp6_review_round32_cd.py` | `5384088425cb0de0fc8740fb58e4fd68c68416c5` | 493 | 0 |
| `tests/domain/test_sp6_review_round4.py` | `0bcb7ba33fb73d09725e9dd082977d40a2ee73ea` | 386 | 0 |
| `tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json` | `74a5acb359d9b9e694b04b636cba8159320061aa` | 451 | 0 |
| `tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json` | `5486e26c58bc814f3bf301e18f2d2fc0f9caa615` | 2678 | 0 |

---

## 4. Verbatim Behavioral RED / GREEN Receipt (`red-green-r32.txt`)

```text
BASE_COMMIT: dd6c54166f7e15fee05dcbe95d7d782c87b16b5c (tree abed7bd896d26f88d3e3e8adaf31ddbbe254c926)
C1_COMMIT:   9d89797c42a32be8e99251d4439b66a95413c386 (tree 9860211741815fe336d72487bc5ba1d2ddd65aa9)

=== 1. ISOLATED BEHAVIORAL PROBES (RED ON BASE vs GREEN ON C1) ===
[RED @ dd6c5416:src] R32_A_ack_perm: RED (FAIL rc=1) |            ^^^^^^^^^^^^^^^^^ / AssertionError: non-invariant valid_acks[rc-1]={'ack-b', 'ack-a', 'ack-z'}
[RED @ dd6c5416:src] R32_B_3u_subnormal_z: RED (FAIL rc=1) |            ^^^^^^^^^^^ / AssertionError: 3u quantile collapsed to 4u: z_3u=38.449394480875974 z_4u=38.449394480875974
[RED @ dd6c5416:src] R32_B_peeking_unpinned: RED (FAIL rc=1) |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ / AssertionError: unpinned peeking bypass: ()
[RED @ dd6c5416:src] R32_B_nonfocal_show_1_0: RED (FAIL rc=1) |     raise Failed(msg=reason, pytrace=pytrace) / Failed: DID NOT RAISE BrainError
[RED @ dd6c5416:src] R32_B_non_str_eq_key: RED (FAIL rc=1) |     raise Failed(msg=reason, pytrace=pytrace) / Failed: DID NOT RAISE BrainError
[RED @ dd6c5416:src] R32_C_4tuple_mandatory_and_overcap_dest: RED (FAIL rc=1) |     raise Failed(msg=reason, pytrace=pytrace) / Failed: DID NOT RAISE BrainError
[RED @ dd6c5416:src] R32_D_fin_world_and_markdown_risk: RED (FAIL rc=1) |            ^^^^^^^^^^^^^^^^^^^^^^^ / AssertionError: terminal grant admitted against downgraded apply_world

[GREEN @ 9d89797c:src] R32_A_ack_perm: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_B_3u_subnormal_z: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_B_peeking_unpinned: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_B_nonfocal_show_1_0: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_B_non_str_eq_key: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_C_4tuple_mandatory_and_overcap_dest: GREEN (PASS)
[GREEN @ 9d89797c:src] R32_D_fin_world_and_markdown_risk: GREEN (PASS)

=== 2. PYTEST SUITE ON BASE (dd6c5416:src) vs C1 (9d89797c:src) FOR ROUND-32 TESTS ===
[PYTEST RED @ dd6c5416:src] rc=1
F.FFFFFF                                                                 [100%]
================================== FAILURES ===================================
_______ test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2 _______
tests/domain/test_sp6_review_round32_ab.py:128: in test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2
    assert valid_acks["rc-1"].ack_id == exp_id and valid_acks["rc-1"].event_seq == exp_seq
E   AssertionError: assert ('ack-b' == 'ack-z'
E
E     - ack-z
E     ?     ^
E     + ack-b
E     ?     ^)
_____ test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins ______
tests/domain/test_sp6_review_round32_ab.py:214: in test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins
    assert abs(phi - target) / target < decimal.Decimal("1e-12")
E   AssertionError: assert (Decimal('5.405784851886747164160148814E-335') / Decimal('2.470328229206232720882843964E-324')) < Decimal('1E-12')
E    +  where Decimal('5.405784851886747164160148814E-335') = abs((Decimal('2.47032822926029056940171143564160148814384948168447295742941270320555275530089885481325682E-324') - Decimal('2.470328229206232720882843964E-324')))
E    +  and   Decimal('1E-12') = <class 'decimal.Decimal'>('1e-12')
E    +    where <class 'decimal.Decimal'> = decimal.Decimal
___________ test_r32_b_isolated_twins_cooldown_drift_and_propensity ___________
tests/domain/test_sp6_review_round32_ab.py:260: in test_r32_b_isolated_twins_cooldown_drift_and_propensity
    pk_ok = ho.PeekingContext(1, 1, 40, False, True, 0.025, (0.025, 0.025))
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   TypeError: PeekingContext.__init__() takes from 1 to 7 positional arguments but 8 were given
________ test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip ________
tests/domain/test_sp6_review_round32_ab.py:328: in test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip
    with pytest.raises(BrainError, match="non-str key rejected"):
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   Failed: DID NOT RAISE BrainError
____________ test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas _____________
tests/domain/test_sp6_review_round32_cd.py:117: in test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas
    with pytest.raises(BrainError, match="4-tuple"):
         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   AssertionError: Regex pattern did not match.
E     Expected regex: '4-tuple'
E     Actual message: 'invalid_input: approval_invalid'
______ test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade _______
tests/domain/test_sp6_review_round32_cd.py:250: in test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade
    assert st_over is None and d_st_over.destination is None and d_st_over.reject_code == "invalid_scope"
E   AssertionError: assert (None is None and 'github.com/tokhid1/repo' is None)
E    +  where 'github.com/tokhid1/repo' = PublicBundleOperationResult(outcome='rejected', reject_code='invalid_scope', error_code='invalid_input', destination='...C446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344', base_commit='ea38307d415a539d7c2194e62f6ecb25585cb760').destination
________ test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown _________
tests/domain/test_sp6_review_round32_cd.py:355: in test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown
    assert not stages_term[-1].accepted and stages_term[-1].error_reason == "channel_forbidden_for_risk_or_layer2"
E   AssertionError: assert (not True)
E    +  where True = PhaseOutcome(phase=<LifecyclePhase.APPLY: 'apply'>, accepted=True, proposal_status='applied', risk_level=<RiskLevel.LO..., applied_targets=('AGENTS.md',), challenge_issued=False, skill_head_updated=False, bypassed=False, bypass_reason=None).accepted
=========================== short test summary info ===========================
FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2
FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins
FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_isolated_twins_cooldown_drift_and_propensity
FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip
FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas
FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade
FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown
7 failed, 1 passed in 0.31s

[PYTEST GREEN @ 9d89797c:src] rc=0
........                                                                 [100%]
8 passed in 0.29s
```

*(Path separators normalized to POSIX `/` and trailing blank spaces on pytest `E` line trimmed for `git diff --check`; SHA, counts, assertions, and timings verbatim from `red-green-r32.txt`.)*

---

## 5. Verbatim 25/25 Strict Single-Site Mutation Sweep Receipt (`mutation-receipts-r32.txt`)

```text
MUTATION_SWEEP_ON_COMMIT: 9d89797c42a32be8e99251d4439b66a95413c386
BASELINE_PYTEST_RC: 0
TOTAL_MUTATIONS: 25

### R32_A1_ack_rank_key_seq | KILLED | src/superbrain/domain/measurement/metrics/_funnel_helpers.py:47 | rc=1
  - Orig: 'return (0, ack.event_seq, ack.ack_id) if ack.event_seq is not None else (1, 0, ack.ack_id)'
  - Mut:  'return (1, 0, ack.ack_id)'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2 | E   AssertionError: assert ('ack-a' == 'ack-z'

### R32_A2_calculator_ack_rank | KILLED | src/superbrain/domain/measurement/metrics/calculator.py:275 | rc=1
  - Orig: 'if ack_rank_key(ack) < ack_rank_key(prev):'
  - Mut:  'if False and ack_rank_key(ack) < ack_rank_key(prev):'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2 | E   AssertionError: assert ('ack-b' == 'ack-z'

### R32_A3_sp6_report_ap2_text | KILLED | src/superbrain/application/sp6_report.py:302 | rc=1
  - Orig: '"VERIFIED_HOST local files with non-empty resource_digests and not red_local "'
  - Mut:  '"VERIFIED_HOST local files with non-empty resource_digests "'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_a_valid_acks_permutation_dictionary_doc_parity_and_ap2 | E   assert False

### R32_B1_subnormal_3u_threshold | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:32 | rc=1
  - Orig: 'if alpha >= 2.0 * sys.float_info.min:\n        return -NormalDist().inv_cdf(alpha / 2.0)'
  - Mut:  'if alpha > 0.0:\n        return -NormalDist().inv_cdf(alpha / 2.0)'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins | E   statistics.StatisticsError: p must be in the range 0.0 < p < 1.0

### R32_B2_peeking_fraction_match | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:82 | rc=1
  - Orig: 'and adj_frac == Fraction(planned[peeking.peek_count - 1])'
  - Mut:  'and True'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins | E   assert (False, 0.039) == (True, 0.05)

### R32_B3_peeking_early_stop_guard | KILLED | src/superbrain/domain/measurement/holdout/_stats.py:62 | rc=1
  - Orig: 'if peeking.stopped_early_on_significance:\n        return True, nominal_alpha'
  - Mut:  'if False and peeking.stopped_early_on_significance:\n        return True, nominal_alpha'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_normal_quantile_subnormal_peeking_fractions_and_margins | E   assert (False, 0.025) == (True, 0.05)

### R32_B4_cand_nonfocal_show_1_0 | KILLED | src/superbrain/domain/measurement/holdout/models.py:309 | rc=1
  - Orig: 'elif self.arm is HoldoutArm.SHOW and self.assignment_probability != 1.0:\n            raise BrainError(ErrorCode.INVALID_INPUT, "invalid non-focal SHOW assignment_probability")'
  - Mut:  'elif False:\n            raise BrainError(ErrorCode.INVALID_INPUT, "invalid non-focal SHOW assignment_probability")'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_isolated_twins_cooldown_drift_and_propensity | E   Failed: DID NOT RAISE BrainError

### R32_B5_classify_nonfocal_show | KILLED | src/superbrain/domain/measurement/holdout/_classify.py:190 | rc=1
  - Orig: 'if obs.assignment_probability != 1.0:\n                viols.append("invalid_propensity_probability")'
  - Mut:  'if False:\n                viols.append("invalid_propensity_probability")'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_isolated_twins_cooldown_drift_and_propensity | E   AssertionError: assert [] == ['invalid_pro..._probability']

### R32_B6_parse_obs_non_str_before_sub | KILLED | src/superbrain/domain/measurement/holdout/_classify.py:356 | rc=1
  - Orig: 'if any(type(k) is not str for k in raw):\n        raise BrainError(ErrorCode.INVALID_INPUT, "unexpected observation fields: non-str key rejected")'
  - Mut:  'if False:\n        raise BrainError(ErrorCode.INVALID_INPUT, "unexpected observation fields: non-str key rejected")'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip | E   Failed: DID NOT RAISE BrainError

### R32_B7_eval_excl_drift_if_in_lesson | KILLED | src/superbrain/domain/measurement/holdout/evaluator.py:428 | rc=1
  - Orig: 'for ref in task_mode_refs.get(tid, ()):\n                if ref in by_lesson_task:\n                    lesson_extra_viols.setdefault(ref, []).append("mixed_task_policy_modes")'
  - Mut:  'for ref in task_mode_refs.get(tid, ()):\n                lesson_extra_viols.setdefault(ref, []).append("mixed_task_policy_modes")'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_isolated_twins_cooldown_drift_and_propensity | E   AssertionError: assert {LessonRef(le...11111111111')} == {LessonRef(le...11111111111')}

### R32_B8_sim_digest_opaque_ids | KILLED | src/superbrain/domain/measurement/holdout/simulator.py:50 | rc=1
  - Orig: 'for ident, lbl in ((task_id, "task_id"), (principal_id, "principal_id"),\n                       (repo_id, "repo_id"), (checkout_id, "checkout_id")):\n        require_opaque_id(ident, label=lbl)'
  - Mut:  'pass'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip | E   Failed: DID NOT RAISE BrainError

### R32_B9_open_decision_ref_guard | KILLED | src/superbrain/application/sp6_holdout_report.py:100 | rc=1
  - Orig: 'if any(type(v) is not str or not v.strip()\n               for v in (self.decision_id, self.topic, self.status, self.recommendation, self.spec_ref)):\n            raise BrainError(ErrorCode.INVALID_INPUT, "OpenPolicyDecisionRef fields must be non-empty strings")'
  - Mut:  'pass'
  - Fail: FAILED tests/domain/test_sp6_review_round32_ab.py::test_r32_b_oracle_guards_assignment_oracle_exposure_roundtrip | E   Failed: DID NOT RAISE BrainError

### R32_C1_pre_emit_mandatory_4tuple | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:246 | rc=1
  - Orig: 'if not isinstance(state_tuple, tuple) or len(state_tuple) != 4:\n        raise BrainError(ErrorCode.INVALID_INPUT, "pre_emit_state_fn must return 4-tuple")'
  - Mut:  'if not isinstance(state_tuple, tuple) or len(state_tuple) not in (3, 4):\n        raise BrainError(ErrorCode.INVALID_INPUT, "pre_emit_state_fn must return 4-tuple")'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas | E   ValueError: not enough values to unpack (expected 4, got 3)

### R32_C2_dispatch_now_expiry | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:311 | rc=1
  - Orig: 'if disp_now >= approval.message.expires_at:\n            raise _rv.reject(_m.RejectCode.APPROVAL_EXPIRED)'
  - Mut:  'if False:\n            raise _rv.reject(_m.RejectCode.APPROVAL_EXPIRED)'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas | E   Failed: DID NOT RAISE PublicBundleError

### R32_C3_monotonic_pol_lock_epoch | KILLED | src/superbrain/domain/improvement/public_bundle/_publish_verify.py:334 | rc=1
  - Orig: 'fin_pol.security_epoch >= max(cur_pol.security_epoch, p_intent.security_epoch)'
  - Mut:  'fin_pol.security_epoch >= 0'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas | E   AssertionError: assert (not True)

### R32_C4_cas_on_export_completed_2arg | KILLED | src/superbrain/domain/improvement/public_bundle/exporter.py:397 | rc=1
  - Orig: 'on_export_completed(p_done, fin_pol)'
  - Mut:  'on_export_completed(p_done, cur_pol)'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas | E   AssertionError: assert (PublishLifecycleOutcome(export_id='e-ok', policy=PolicyBundleState(store_id='st-pb', owner_id='dan', trust_generation=...ILL.md', content_bytes=b'# Clean\nBody.\n'),), archive_version='superbrain-public-bundle-archive-v1'), completed=False) is not None and False)

### R32_C5_merge_reconciled_seq_intents | KILLED | src/superbrain/domain/improvement/public_bundle/_guards.py:155 | rc=1
  - Orig: 'and orig_side.export_id not in (recon_eid, unem_eid)'
  - Mut:  'and False'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_4tuple_lock_drift_dispatch_expiry_and_cas | E   superbrain.core.errors.BrainError: integrity_failure: duplicate bundle_sequence across restored export_intents

### R32_C6_overcap_safe_dest_none | KILLED | src/superbrain/application/sp6_public_bundle.py:242 | rc=1
  - Orig: 'destination=(target_destination if scan_ok else None),'
  - Mut:  'destination=target_destination,'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade | E   AssertionError: assert (None is None and 'github.com/tokhid1/repo' is None)

### R32_C7_op_result_7field_clear | KILLED | src/superbrain/application/sp6_public_bundle.py:216 | rc=1
  - Orig: 'None if clear_meta else manifest_digest, None if clear_meta else archive_digest,\n        None if clear_meta else export_id, pids, rids, (False if priv_rej else leak_ok), rec_req,\n        None if clear_meta else subject_id)'
  - Mut:  'manifest_digest, archive_digest,\n        export_id, pids, rids, (False if priv_rej else leak_ok), rec_req,\n        subject_id)'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade | E   AssertionError: assert (None, (), ()... 'e-bad', ...) == (None, (), ()...ne, None, ...)

### R32_C8_archive_validate_strict_utf8 | KILLED | src/superbrain/domain/improvement/public_bundle/models.py:424 | rc=1
  - Orig: 'revalidate_all(self.files)\n        try:\n            for bf in self.files:\n                bf.content_bytes.decode("utf-8")\n        except UnicodeDecodeError as exc:\n            raise BrainError(ErrorCode.INVALID_INPUT, "non-utf8 public bundle file") from exc'
  - Mut:  'revalidate_all(self.files)\n        pass'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_c_overcap_7field_clear_sentinels_header_utf8_and_facade | E   Failed: DID NOT RAISE BrainError

### R32_D1_e2e_fin_world_grant_issue | KILLED | src/superbrain/domain/improvement/proposal_gen/oracle.py:451 | rc=1
  - Orig: 'grant = issue_recovery_grant(\n                approved_rec, fin_world,'
  - Mut:  'grant = issue_recovery_grant(\n                approved_rec, app_world,'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown | E   AssertionError: assert (not True)

### R32_D2_phase2_proposal_id_scope_check | KILLED | src/superbrain/domain/improvement/proposal_gen/_drift.py:166 | rc=1
  - Orig: 'if exp_p2_scope is None or len(scope_digs) != 1 or scope_digs[0] != exp_p2_scope:\n            return False'
  - Mut:  'if False:\n            return False'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown | E   AssertionError: assert not True

### R32_D3_generator_pre_cap_target_limit | KILLED | src/superbrain/domain/improvement/proposal_gen/generator.py:349 | rc=1
  - Orig: 'if len(request.targets) > _MAX_TARGETS:\n        return fail(EligibilityOutcome.REJECT_Q25_FORBIDDEN, ErrorCode.INVALID_INPUT, "target_limit_exceeded",\n                    "§8.11", "§20#92")\n    if channel is DeliveryChannel.STATIC and len(request.targets) + 1 > _MAX_RESOURCES:\n        return fail(r_inv, ErrorCode.INVALID_INPUT, "resource_limit_exceeded", "§11.3")'
  - Mut:  'pass'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown | E   AssertionError: unexpected iteration before cap

### R32_D4_c1_c4_managed_markdown_risk | KILLED | src/superbrain/domain/improvement/proposal_gen/generator.py:289 | rc=1
  - Orig: 'or (request.component in (ComponentId.C1, ComponentId.C4)\n                    and (t.managed_format is not ManagedFormat.MARKDOWN or t.managed_slice_digest is None))'
  - Mut:  'or False'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown | E   AssertionError: assert (GeneratedProposalRecord(proposal_id='prop-c1-0001', owner_id='dan', repo_id='repo-1', component=<ComponentId.C1: 'c1'>...skill_scope=None, skill_base_resources=(), from_post_session_review=False, uses_capture=True, approval_receipt_id=None) is not None and <RiskLevel.LOW: 'low'> is <RiskLevel.HIGH: 'high'>)

### R32_D5_drift_resource_digest_guard | KILLED | src/superbrain/domain/improvement/proposal_gen/_drift.py:130 | rc=1
  - Orig: 'if any(not isinstance(d, ResourceDigest) for d in live.skill_resource_digests):\n            raise BrainError(ErrorCode.INVALID_INPUT, "invalid_skill_resource_digest")'
  - Mut:  'if False:\n            pass'
  - Fail: FAILED tests/domain/test_sp6_review_round32_cd.py::test_r32_d_fin_world_grants_phase2_drift_matrix_and_markdown | E   AttributeError: 'str' object has no attribute 'name'

TOTAL=25 KILLED=25 SURVIVORS=0
```

---

## 6. Commit R32-1 Gate Receipt Summary (`c1-r32-gates.txt`) & Commit R32-2 Scope

Executed on **Commit R32-1 (`9d89797c42a32be8e99251d4439b66a95413c386`)** prior to Commit R32-2 `docs/` sync (`capture_r32_gates.py dd6c54166f7e15fee05dcbe95d7d782c87b16b5c c1-r32-gates.txt --allow-c1-doc-parity`):

- **Structural Check (`c1-r32-gates.txt`):** `SP6_PY_COUNT: 65` (`SRC_FILES: 37`, `TEST_FILES: 28`), `OVER500: []`, `CRLF_PY: []`, `CRLF_DOCS: []`, `GIT_DIFF_CHECK_RC: 0`, `tests/domain/__init__.py exists: False`.
- **Gate 1 (`ruff check` across all `65` SP6 `.py` files):** `RC: 0` (`All checks passed!`).
- **Gate 2 (`lint-imports`, analyzing `218` repo files / `1369` dependencies):** `RC: 0` (`Contracts: 2 kept, 0 broken`).
- **Gate 3 (`mypy --strict` across all `37` SP6 source files):** `RC: 0` (`Success: no issues found in 37 source files`).
- **Gate 4 (`pytest -q tests/architecture/test_imports.py <28 test_sp6*.py> --tb=line`, `29` test files):** `RC: 1` -> **`171 passed, 2 failed, 11 warnings in 27.62s`** (ONLY the 2 expected Sample-C `A-P2` doc-parity assertions in `tests/domain/test_sp6_review_round16.py:300` and `tests/domain/test_sp6_review_round31_ab.py:185` prior to Commit R32-2 docs update; all `11` warnings are pre-existing non-SP6 `>600`-line architecture notices; `0` SP6 warnings).

*(Post-Commit R32-2 docs-only verification across all 5 gates including `check_docs_portability.py` and full `173 passed, 0 failed` pytest suite is captured separately in `c2-r32-gates.txt` after Commit R32-2 lands with `git diff 9d89797c42a32be8e99251d4439b66a95413c386..HEAD -- src/ tests/` empty.)*

---

## Round-33 Errata (Superseding Misstatements Audited at `7ce355e0`)

1. **`R32-C1` CAS `False` Behavior & Mandatory Hook Scope (`L178, L183, L197, L199`, `exporter.py:397`):** At `9d89797c`, `publish_approved_bundle` passed `(p_done, fin_pol)` to `on_export_completed`, **without** checking a `False` / non-`bool` return (`completed=True` was returned when `cas_ok=False`), and `dispatch_now_fn` remained optional; closed in Round 33 (`7aef0291`, `exporter.py` [`L415-L421`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425), `_publish_verify.py` [`L302`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L287-L322), `R33_C7`, `R33_C13`, `R33_C14`) so `dispatch_now_fn` is mandatory when `emit_fn is not None` and `cas_ok is False` / non-`bool` non-`None` leaves `completed=False`.
2. **Stream B Fixture / Oracle / Peeking Precision (`L116-125, L148, L155`):** At `9d89797c`, `test_sp6_holdout_oracle.py` verified `option_i.to_dict()` / `option_ii.to_dict()`, `expected.dormant_recommended` across all `9` cases, `ext_base` positive control, and `peek_count=4, allowed_peeks=1` on derived `complete0` (whereas equal `peek_count` single-gate `peeking` and multi-look `planned_look_alphas` + override preservation + `AlphaSpendingLedger` were strengthened in Round 33 `7aef0291` / `round33_b.py`).
3. **Stream D `STATIC` Positive `CONTINUE` / `CONTINUE_OR_ROLLBACK` Grants (`L245`):** At `9d89797c`, `round32_cd.py` tested negative scope/approval mismatches on `STATIC`; positive grant execution across both `RecoveryScope.CONTINUE` and `RecoveryScope.CONTINUE_OR_ROLLBACK` is verified directly in [`test_sp6_review_round33_d.py`](../../tests/domain/test_sp6_review_round33_d.py#L201-L216).
4. **Commit R32-1 Manifest Hashes & Commit R32-2 File List (`L5, L299-342`):** Table §3 above previously recorded raw `sha1(file_bytes)` rather than Git Blob SHA-1s (`git rev-parse 9d89797c:<path>`); all `42` entries above are updated to true Git Blob SHA-1s (`check_docs_portability.py`), and Line 5 lists all `15` docs modified at `7ce355e0`.
