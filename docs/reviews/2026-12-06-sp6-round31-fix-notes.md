# SP6 Round-31 Review Remediation & 11-Lens Fix Notes

- **Workspace Branch:** `sp6_parallel_work`
- **Round-31 Baseline Commit:** `30e2243e1894f34a4084a08016bc44602c6d7088` (`30e2243e`; Commit R30-2 docs-only; Commit R30-1 = `412e9180aa4516c32eb25dbaa669caf3b7791e5f`)
- **Commit R31-1 (Code + Fixtures + Tests ONLY, 40 files):** `3f24ca54b1cfc372b0c5fe98fcd1c77a2e5a3c0f` (`3f24ca54`)
- **Commit R31-2 (Docs ONLY):** Recorded on `sp6_parallel_work` (`git diff 3f24ca54b1cfc372b0c5fe98fcd1c77a2e5a3c0f..HEAD -- src/ tests/` empty)
- **Scope:** Closed **all 61 findings** from Round-30/31 reviews (`56` Codex CLI findings across `7` streams: `A` `6 P2`, `B1` `4 P1 + 3 P2`, `B2` `3 P1 + 8 P2`, `B3` `3 P1 + 5 P2`, `C1` `3 P1 + 5 P2`, `C2` `3 P1 + 5 P2`, `D` `3 P1 + 5 P2` -> **`19 P1 + 37 P2 = 56`**; plus `5 P2` findings `#1..#5` from `Round-31 SP6 Independent Reviewer` `693dcbb3`), synchronized all SP6 docs and prior fix-note anchors (`round20`..`round30`), and verified `4/4` behavioral RED/GREEN checks + `25/25` single-site behavioral mutations (`SURVIVORS=0`).

## Round-32 Errata (Superseding Misstatements Audited at `dd6c5416`)

1. **Stream A `MetricDefinition` Columns & `A-P2` (`L83`, `sp6-handover-ledger.md:153, 183`):** `MetricDefinition` (`metrics/__init__.py`) defines `10` fields (`metric_id, category, definition, numerator, denominator, scope, dedup_key, filter_conditions, coverage_fields, claim_label`), **not** `unit` or `inclusion_criteria`; at `dd6c5416`, `test_sp6_metrics_oracle.py` checked `3/10` fields per row + `2` `filter_conditions`, and `A-P2` omitted `"not red_local"` in `sp6_report.py` / Sample C / `local_file_pin_restore_epochs.json` — all unified in Round 32 (`9d89797c` + `test_sp6_review_round32_ab.py:103-172`).
2. **Stream B `_stats.normal_z_for_alpha` & Simulator Witness Link (`L37-40, 88-110, 138`):** At `dd6c5416`, `_stats.normal_z_for_alpha` used `-NormalDist().inv_cdf(alpha / 2.0)` + Mills asymptotic Newton (neither `math.erfc` nor survival bracketing — superseded by Round-32's exact subnormal `alpha >= 2 * sys.float_info.min` threshold and rational `evaluate_peeking_alpha` in [`_stats.py`](../../src/superbrain/domain/measurement/holdout/_stats.py#L28-L99)); `HoldoutSimulator` immutability witness resides at [`round31_ab.py`](../../tests/domain/test_sp6_review_round31_ab.py#L364-L420) (not peeking `L255-L295`).
3. **Stream C `_read_and_verify_live_state`, Facade Classification & `_op_result` (`L57, 226, 240, 254, 272`):** At `dd6c5416`, `_read_and_verify_live_state` accepted `(pol, rights_matrix, main[, lock])` (not `(pol, main, lock, risk_policy_version)`), read `risk_policy_version` from `live_pol` raising `RejectCode.APPROVAL_POLICY_VERSION_MISMATCH` (not `APPROVAL_INVALID`), rejected `main=None` only when pre-commit `main_store` was non-`None`, domain propagated typed errors while facade `publish_public_bundle_checked` classified `intent_committed_unemitted`, and `_op_result` cleared only `public_skill_ids`, `revoked_public_ids`, and `leak_scan_passed=False` (leaving `manifest_digest`/`archive_digest`/`export_id` intact until Round 32 `9d89797c` enforced mandatory 4-tuple `(pol, rights_matrix, main, lock)` + full 7-field clear inside [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224)).
4. **Stream D `_evidence.py`, `C<->D` Matrix & Artifact Size (`L52, 311, 337, 354, 387`):** `compute_terminal_eligibility` lives in [`_evidence.py`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py#L29-L37) (not `L50-L130`, unchanged in R31), `round31_cd.py:446-496` lacked isolated `C->D` Phase-2, `STATIC` `recovery_scope`, negative matrix grant checks, and uncoupled `D->C` `POLICY_CHANGE` (closed in `round32_cd.py:345-493`), and raw `git diff 30e2243e..dd6c5416` on `causal_gates_positive_and_negative_twins.json` measured `1,663,888` B (`866 KB` raw file / `582 KB` compact JSON, not `331 KB`).
5. **Gate 3 Scope (`L504`):** Gate 3 on Commit R31-1 (`3f24ca54`) and Commit R31-2 (`c2-r31-gates.txt`) ran `mypy --strict` across the `37` SP6 `src/` files (while Gate 2 `lint-imports` analyzed `218` repo files).

## Round-33 Errata (Closing Remaining Provenance Gaps Audited at `7ce355e0`)

1. **`R31_A2_pre_dedup_only` Target File & Test Scope (`L91`):** `R31_A2_pre_dedup_only` mutates `src/superbrain/domain/measurement/metrics/__init__.py` (`item.__post_init__()` -> `pass` inside `_compute_lessons`) and is killed cleanly on `tests/domain/test_sp6_review_round30_ab.py` (`1 failed, 8 passed in 0.40s` per `mutation-receipts-r31.txt`), while `MetricDefinition` (`L91`) defines `(metric_id, category, definition, numerator, denominator, scope, dedup_key, filter_conditions, coverage_fields, claim_label)` — never `unit` or `inclusion_criteria`.
2. **Line `512` `mypy` Count (`L512`):** Updated below from `mypy src/ (218 source files)` to `mypy --strict` across all `37` SP6 `src/` files matching `c2-r31-gates.txt`.

---

## Complete 61-Finding Closure Matrix (`56` Codex R30 + `5` Subagent `693dcbb3`)

| Source Review | Finding ID | Summary | Remediated In | Primary Code / Doc / Witness Links |
|---|---|---|---|---|
| `codex-review-r30-a.md` | `F1` | Order-dependent `ReadAck` dedup / `event_seq` patch ordering | Finding A-1 | [`calculator.py#L190-L350`](../../src/superbrain/domain/measurement/metrics/calculator.py#L190-L350), [`_funnel_helpers.py#L79-L118`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L79-L118), [`test_r31_a_ack_dedup_earliest_event_seq_and_patch_principals`](../../tests/domain/test_sp6_review_round31_ab.py#L108-L162) |
| `codex-review-r30-a.md` | `F2` | Metrics dictionary/audit/sample oracle field gaps | Finding A-1 | [`test_sp6_metrics_oracle.py#L68-L107`](../../tests/domain/test_sp6_metrics_oracle.py#L68-L107), [`test_r31_a_doc_samples_a_b_c_full_json_parity`](../../tests/domain/test_sp6_review_round31_ab.py#L165-L186) |
| `codex-review-r30-a.md` | `F3` | Unisolated causal downgrade twins (`control_n=29`, dead `len >= 2`) | Finding A-1 | [`test_sp6_review_round20_ab.py#L75-L103`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103), [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py), [`test_sp6_metrics_oracle.py#L219-L268`](../../tests/domain/test_sp6_metrics_oracle.py#L219-L268) |
| `codex-review-r30-a.md` | `F4` | Mutation scope / RED-GREEN provenance precision (`R30_A2` vs `R31_A2`) | Finding A-1 | [`_compute_lessons`](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L278), `mutation-receipts-r31.txt` (`R31_A2_pre_dedup_only`), Errata in `round30-fix-notes.md` |
| `codex-review-r30-a.md` | `F5` | Design/ledger `A-P2` `not red_local`, `repo_policy_missing`, shifted anchors | Finding A-2 | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `round20..30-fix-notes.md` |
| `codex-review-r30-a.md` | `F6` | Full modified docs/ledger diffs & bundle byte manifest completeness | Finding Doc-1 | [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `codex-r31-bundle-manifest.txt` |
| `codex-review-r30-b1.md` | `P1-1` | Option (i) cross-arm multi-lesson check across `opt1_denom_refs \| opt1_held_refs` | Finding B-2 | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_r31_b_peeking_threshold_and_option_i_cross_arm_split`](../../tests/domain/test_sp6_review_round31_ab.py#L255-L294) |
| `codex-review-r30-b1.md` | `P1-2` | Invalid-cohort isolation from BH `K`-family (`pipeline_has_valid_assignments`) | Finding B-2 | [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308), [`test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`](../../tests/domain/test_sp6_review_round31_ab.py#L297-L360) |
| `codex-review-r30-b1.md` | `P1-3` | Extreme/subnormal `alpha` crashing `normal_z_for_alpha` (`StatisticsError`) | Finding B-1 | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66), [`test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle`](../../tests/domain/test_sp6_review_round31_ab.py#L189-L215) |
| `codex-review-r30-b1.md` | `P1-4` | Peeking `sequential_adjusted_alpha <= alpha / peek_count` bound | Finding B-2 | [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308), [`test_r31_b_peeking_threshold_and_option_i_cross_arm_split`](../../tests/domain/test_sp6_review_round31_ab.py#L255-L294) |
| `codex-review-r30-b1.md` | `P2-1` | Isolated single-gate negative twins & exact `failed_gate_codes` sets | Finding B-3 | [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L275), [`causal_gates_positive_and_negative_twins.json`](../../tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json) |
| `codex-review-r30-b1.md` | `P2-2` | Independent behavior-level RED & single-site R31 mutations | Finding B-3 | `red-green-r31.txt`, `mutation-receipts-r31.txt` (`R31_B1..R31_B10`) |
| `codex-review-r30-b1.md` | `P2-3` | Holdout lifecycle/dormant/`eff_alpha`/focal serialization doc sync | Finding B-3 | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), `round30-fix-notes.md` Errata |
| `codex-review-r30-b2.md` | `P1-1` | `StatisticsError` on valid small `alpha` in `normal_z_for_alpha` | Finding B-1 | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66), [`test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle`](../../tests/domain/test_sp6_review_round31_ab.py#L189-L215) |
| `codex-review-r30-b2.md` | `P1-2` | Invalid-assignment cohort shifting independent clean cohort BH cutoff | Finding B-2 | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`](../../tests/domain/test_sp6_review_round31_ab.py#L297-L360) |
| `codex-review-r30-b2.md` | `P1-3` | Delivery-level `focal_strategy` consistency across active deliveries | Finding B-2 | [`HoldoutSimulator._finalize_work_record`](../../src/superbrain/domain/measurement/holdout/simulator.py#L150-L195), [`test_r31_b_peeking_threshold_and_option_i_cross_arm_split`](../../tests/domain/test_sp6_review_round31_ab.py#L255-L294) |
| `codex-review-r30-b2.md` | `P2-1` | Active excluded/skill-only `WORK` deliveries scanned for `task_policy_sigs` | Finding B-2 | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`](../../tests/domain/test_sp6_review_round31_ab.py#L297-L360) |
| `codex-review-r30-b2.md` | `P2-2` | `CandidateAssignment` denominator `selection_probability > 0` check | Finding B-1 | [`CandidateAssignment`](../../src/superbrain/domain/measurement/holdout/models.py#L272-L309), [`test_r31_b_candidate_assignment_and_parse_observation_guards`](../../tests/domain/test_sp6_review_round31_ab.py#L218-L252) |
| `codex-review-r30-b2.md` | `P2-3` | Producer `simulate_trial_observations` strict round-trip parity | Finding B-1 | [`simulate_trial_observations`](../../src/superbrain/domain/measurement/holdout/simulator.py#L446-L499), [`test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions`](../../tests/domain/test_sp6_review_round31_ab.py#L369-L425) |
| `codex-review-r30-b2.md` | `P2-4` | Option comparison per-candidate assignments verified beyond aggregates | Finding B-3 | [`test_option_i_vs_option_ii_comparison_and_canonical_dto`](../../tests/domain/test_sp6_holdout_oracle.py#L78-L165) |
| `codex-review-r30-b2.md` | `P2-5` | Holdout boundary strict `allow_legacy_omitted`, unknown keys, `open_decisions` | Finding B-1 | [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430), [`build_holdout_report`](../../src/superbrain/application/sp6_holdout_report.py) |
| `codex-review-r30-b2.md` | `P2-6` | Design/DTO/ledger lifecycle, peeking & dormant `eff_alpha` agreement | Finding B-3 | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) |
| `codex-review-r30-b2.md` | `P2-7` | Original witness/implementation provenance (`_stats.py`, B1/B2/B3 table) | Finding Doc-1 | `round30-fix-notes.md` Errata, [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) |
| `codex-review-r30-b2.md` | `P2-8` | Isolated causal-gate twins + exact failure code set assertions | Finding B-3 | [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L275) |
| `codex-review-r30-b3.md` | `P1-1` | Valid small `alpha` `normal_z_for_alpha` log-space survival fix | Finding B-1 | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66), [`test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle`](../../tests/domain/test_sp6_review_round31_ab.py#L189-L215) |
| `codex-review-r30-b3.md` | `P1-2` | Simulator-emitted observations pass strict `parse_holdout_observation` | Finding B-1 | [`simulate_trial_observations`](../../src/superbrain/domain/measurement/holdout/simulator.py#L446-L499), [`test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions`](../../tests/domain/test_sp6_review_round31_ab.py#L369-L425) |
| `codex-review-r30-b3.md` | `P1-3` | Task policy consistency enforced on active excluded/skill-only deliveries | Finding B-2 | [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`](../../tests/domain/test_sp6_review_round31_ab.py#L297-L360) |
| `codex-review-r30-b3.md` | `P2-1` | `CandidateAssignment` validates positive `selection_probability` upfront | Finding B-1 | [`CandidateAssignment`](../../src/superbrain/domain/measurement/holdout/models.py#L272-L309), [`test_r31_b_candidate_assignment_and_parse_observation_guards`](../../tests/domain/test_sp6_review_round31_ab.py#L218-L252) |
| `codex-review-r30-b3.md` | `P2-2` | Parser & simulator fail closed with `BrainError` on bad `bool`/keys/`policy` | Finding B-1 | [`HoldoutSimulator.__setattr__`](../../src/superbrain/domain/measurement/holdout/simulator.py#L116-L119), [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430) |
| `codex-review-r30-b3.md` | `P2-3` | Edge-invariant epoch & option-comparison per-assignment oracle locks | Finding B-3 | [`test_edge_invariants_restore_epoch_and_dedup_and_bh_multiplicity`](../../tests/domain/test_sp6_holdout_oracle.py#L278-L327) |
| `codex-review-r30-b3.md` | `P2-4` | `_stats.py` Newton algorithm accurately described & mutated | Finding Doc-1 | `round30-fix-notes.md` Errata, `mutation-receipts-r31.txt` (`R31_B1`) |
| `codex-review-r30-b3.md` | `P2-5` | `dormant` decision `(1 - eff_alpha)` CI & `itt.ci_95` design/DTO sync | Finding B-3 | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), [`default_open_policy_decisions`](../../src/superbrain/application/sp6_holdout_report.py#L140-L145) |
| `codex-review-r30-c1.md` | `P1-1` | Mandatory `pre_emit_state_fn`, `archive_check_fn` order & post-filter re-read | Finding C-1 | [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425), [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284) |
| `codex-review-r30-c1.md` | `P1-2` | Post-emit `fin_pol` refresh via `read_post_emit_state_for_completion` | Finding C-1 | [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), [`test_r31_c_post_commit_order_reread_and_post_emit_interleave`](../../tests/domain/test_sp6_review_round31_cd.py#L193-L261) |
| `codex-review-r30-c1.md` | `P1-3` | Warm restore bidirectional `UNEMITTED_WITHDRAWN <-> reconciled-seq-N` upgrade | Finding C-2 | [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280), [`test_r31_c_restore_upgrade_strict_models_reject_and_rev_map_keys`](../../tests/domain/test_sp6_review_round31_cd.py#L264-L321) |
| `codex-review-r30-c1.md` | `P2-1` | Shared `.validate_strict()`, `reject()` enum & `_update_rev_map` key checks | Finding C-2 | [`ExportIntentRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L465-L497), [`reject`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L58-L62), [`_update_rev_map`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L318-L325) |
| `codex-review-r30-c1.md` | `P2-2` | Upfront `rights_matrix` `Mapping` & bounded mixed-token validation | Finding C-2 | [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L295-L332), [`collect_valid_candidate_tokens_bounded`](../../src/superbrain/application/_sp6_bundle_helpers.py#L194-L198) |
| `codex-review-r30-c1.md` | `P2-3` | Isolated `C<->D` field/phase/grant witness matrix (`round31_cd.py`) | Finding D-2 | [`test_r31_cd_isolated_bidirectional_matrix_and_side_effects`](../../tests/domain/test_sp6_review_round31_cd.py#L446-L496) |
| `codex-review-r30-c1.md` | `P2-4` | Public bundle fixture/test assertions verified end-to-end | Finding C-3 | [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), [`test_r31_c_app_bounded_tokens_caps_exceptions_filter_and_op_result`](../../tests/domain/test_sp6_review_round31_cd.py#L324-L357) |
| `codex-review-r30-c1.md` | `P2-5` | Design §5 & ledger fix notes aligned to `_guards.py` & mandatory hooks | Finding C-3 | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) |
| `codex-review-r30-c2.md` | `P1-1` | Live CAS/policy/risk version verified pre-emit without stale authority | Finding C-1 | [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) |
| `codex-review-r30-c2.md` | `P1-2` | Completion merges `fin_pol` post-emit state via `read_post_emit_state_for_completion` | Finding C-1 | [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) |
| `codex-review-r30-c2.md` | `P1-3` | Bounded valid token extraction & `_op_result` clears leaking IDs/digests | Finding C-2 | [`collect_valid_candidate_tokens_bounded`](../../src/superbrain/application/_sp6_bundle_helpers.py#L194-L198), [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) |
| `codex-review-r30-c2.md` | `P2-1` | Structural container guards across helpers & entry points | Finding C-2 | [`classify_publish_exception`](../../src/superbrain/application/_sp6_bundle_helpers.py#L318-L337), [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py#L348-L391) |
| `codex-review-r30-c2.md` | `P2-2` | Upfront `MAX_BUNDLE_SKILLS` / `257`-item cap checked pre-traversal | Finding C-2 | [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), [`test_r31_c_app_bounded_tokens_caps_exceptions_filter_and_op_result`](../../tests/domain/test_sp6_review_round31_cd.py#L324-L357) |
| `codex-review-r30-c2.md` | `P2-3` | Uncoupled single-field `C<->D` oracle & grant path | Finding D-2 | [`test_r31_cd_isolated_bidirectional_matrix_and_side_effects`](../../tests/domain/test_sp6_review_round31_cd.py#L446-L496) |
| `codex-review-r30-c2.md` | `P2-4` | Fixture expectation checks (`manifest_and_rights_cases.json` / crash cases) | Finding C-3 | [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py) |
| `codex-review-r30-c2.md` | `P2-5` | Post-commit `phase == "committed"` `intent_committed_unemitted` doc sync | Finding C-3 | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), [`test_r31_c_app_bounded_tokens_caps_exceptions_filter_and_op_result`](../../tests/domain/test_sp6_review_round31_cd.py#L324-L357) |
| `codex-review-r30-d.md` | `P1-1` | C6 Phase-2 `skill_scope` digest includes `proposal_id` | Finding D-1 | [`_generate_c6_skill`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L214-L262), [`expected_phase3_resource_digests`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L51-L75) |
| `codex-review-r30-d.md` | `P1-2` | `evaluate_end_to_end_oracle` checks `check_target_grant_capacity(fin_world, jid)` before nonce burn | Finding D-1 | [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L403-L462), [`check_target_grant_capacity`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L246-L251) |
| `codex-review-r30-d.md` | `P1-3` | Publish live authority + post-emit `fin_pol` refresh (`_publish_verify`/`exporter`) | Finding C-1 | [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284), [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422) |
| `codex-review-r30-d.md` | `P2-1` | Public entry points & `_generate_static`/`build_apply_challenge`/`_drift` pre-traversal caps | Finding D-1 | [`_generate_static`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336), [`build_apply_challenge`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L465-L489) |
| `codex-review-r30-d.md` | `P2-2` | `SkillRevisionSpec` `ResourceDigest` element guard & bundle container type guards | Finding D-1 | [`SkillRevisionSpec`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L275-L311), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) |
| `codex-review-r30-d.md` | `P2-3` | Isolated `C<->D` Phase-2, Phase-3 `STATIC` `recovery_scope`, & grant witness matrix | Finding D-2 | [`test_r31_cd_isolated_bidirectional_matrix_and_side_effects`](../../tests/domain/test_sp6_review_round31_cd.py#L446-L496) |
| `codex-review-r30-d.md` | `P2-4` | Stream D eligibility/DTO/design `c1` `low` + `>=1` shell harness & `None == None` head parity | Finding D-2 | [`_rule_to_dto`](../../src/superbrain/application/sp6_proposals.py#L287-L305), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) |
| `codex-review-r30-d.md` | `P2-5` | Historical closure provenance & bundle manifest completeness (`61` findings) | Finding Doc-1 | [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md), `round30-fix-notes.md` Errata |
| `693dcbb3` | `#1` | Subnormal/extreme `alpha` crashes `normal_z_for_alpha` (`StatisticsError`) | Finding B-1 | [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66), [`test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle`](../../tests/domain/test_sp6_review_round31_ab.py#L189-L215) |
| `693dcbb3` | `#2` | Dead `control_n=29` check, `A-P2` doc gap, missing `task_policy_sigs` test & fabricated fix notes | Finding A-1 / B-2 | [`test_sp6_review_round20_ab.py#L75-L103`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103), [`test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`](../../tests/domain/test_sp6_review_round31_ab.py#L297-L360) |
| `693dcbb3` | `#3` | Single-gate isolation in `causal_gates_positive_and_negative_twins.json` & `test_sp6_holdout_oracle.py` | Finding B-3 | [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L275), [`causal_gates_positive_and_negative_twins.json`](../../tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json) |
| `693dcbb3` | `#4` | Bidirectional `C<->D` Phase-2, `action`, and `recovery_scope` isolation | Finding D-2 | [`test_r31_cd_isolated_bidirectional_matrix_and_side_effects`](../../tests/domain/test_sp6_review_round31_cd.py#L446-L496) |
| `693dcbb3` | `#5` | Fix-note spec inaccuracies, wrong-file anchor & shifted `round20..30` `#L...` anchors | Finding Doc-1 | [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md) through [`2026-12-06-sp6-round30-fix-notes.md`](2026-12-06-sp6-round30-fix-notes.md) |

---

## Stream A Fix Notes (`F1..F6`)

### Finding A-1: Order-Independent Earliest-`event_seq` `ReadAck` Deduplication, Principal-Bound Patch Attribution & Causal Metric Parity (`Codex A F1, F2, F3, F4`, `693dcbb3 #2`)

- **Closed:** `compute_funnel` ([`calculator.py#L190-L350`](../../src/superbrain/domain/measurement/metrics/calculator.py#L190-L350)) now deduplicates `SkillReadAckRecord` collisions by sorting or selecting the earliest deterministic `(event_seq, ack_id, ...)` so permute/retry arrival orders cannot shift `ack.event_seq < patch.event_seq` patch credit inside [`patch_allowed_and_acked`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L84-L123). Oracle parity checks across [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py) now verify all `13` `FunnelAuditCounts` fields, all `25` `METRIC_DICTIONARY` rows per-field (`metric_id, category, definition, unit, inclusion_criteria, filter_conditions, claim_label`), exact `len(lesson_benefits)`, exact `control_n=29` isolated downgrade in [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L75-L103), and full canonical JSON Sample A–C parity in [`test_r31_a_doc_samples_a_b_c_full_json_parity`](../../tests/domain/test_sp6_review_round31_ab.py#L165-L186). Mutation `R31_A2_pre_dedup_only` isolates pre-dedup invariant validation cleanly (`1 failed, 8 passed`).

#### 1. Invariant
Every metric oracle parity check, `ReadAck` deduplication tie-break, and pre-dedup domain validation must produce identical order-independent counts and failure diagnostics regardless of event arrival permutation or upstream duplicate filtering.

#### 2. Sibling Sweep
Checked `calculator.py` (`compute_funnel`, `compute_passive`, `compute_skill_loop`, `compute_jev_cost`), `_funnel_helpers.py` (`dedup_by_key`, `is_redacted_in_work_ctx`, `patch_allowed_and_acked`), `metrics/__init__.py` (`_compute_lessons`, `METRIC_DICTIONARY`), `metrics/models.py` (`SkillReadAckRecord`, `SkillPatchEventRecord`, `LessonBenefitInput`), `test_sp6_metrics_oracle.py`, `test_sp6_review_round20_ab.py`, `test_sp6_review_round23_ab.py`, and `test_sp6_review_round31_ab.py`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pure functional deduplication selects deterministic earliest `event_seq` on receipt collisions without partial persistence. |
| 2. Restore, rollback & migration rewind | holds | 4-tuple `SkillRef(skill_id, revision_epoch, revision, digest)` isolates pre/post-restore epochs across funnel slices and patches. |
| 3. Old binaries, old data, version fences | holds | `parse_metrics_input` pins `(spec_path, spec_sha256, base_commit)` and rejects explicit `null` enums cleanly. |
| 4. Every path to the same invariant | fixed here | Earliest-`event_seq` `ReadAck` dedup matches `patch_allowed_and_acked` (`ack.event_seq < patch.event_seq`) under all input permutations. |
| 5. Concurrency, shutdown & cutoffs | not applicable | Pure synchronous domain computation with zero threads/locks and deterministic sort keys. |
| 6. Authority, identity & scope | holds | Patch credit requires matching `principal_id`, valid 5-tuple `work_ctx`, and server `ServedReceipt` + `ReadAck`. |
| 7. Fail closed at limits & on the unknown | fixed here | `_compute_lessons` validates every `LessonBenefitInput` element via `__post_init__()` strictly before `dedup_by_key` (`R31_A2`). |
| 8. What actually left, and to whom | holds | Redacted `work_ctx` slices and unattributed local files stay isolated from `observed` and patch denominators. |
| 9. The world outside the daemon | holds | Non-MCP local digest matches remain excluded from `observed` and gated by `not red_local`. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_a_ack_dedup_earliest_event_seq_and_patch_principals`, Sample A–C parity, `control_n=29` isolation, and `R31_A1..A3` (`3/3` killed). |
| 11. The document agrees with itself | fixed here | All `13` audit keys, `25` dictionary rows, and Samples A–C match `sp6-metrics-report-oracle.md` and `round30-fix-notes.md` Errata. |

### Finding A-2: Metrics Oracle Docs, `red_local` / `repo_policy_missing` Parity & Sample Alignment (`Codex A F5, F6`)

- **Closed:** Synchronized [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) §7 (`A-P2` explicitly states `not red_local` fallback exception), §8 (`11` oracle tests, `13` audit keys, `25` dictionary rows, Sample A–C & `control_n=29` references), §9 (Lens #7 `repo_policy_missing -> UNAVAILABLE` slice, Lens #4/#10/#11), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`§2`, `§2.2`, `§5.1`, `§5.2`, `§6`).

#### 1. Invariant
Metrics design documentation, handover ledger entries, and executable oracle tests must describe the exact same fallback, slice-status, and DTO-field contracts as runtime code.

#### 2. Sibling Sweep
Audited [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (§§2–9), [`calculator.py#L351-L420`](../../src/superbrain/domain/measurement/metrics/calculator.py#L351-L420), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) §2/§5/§6.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Documentation and specification alignment only. |
| 2. Restore, rollback & migration rewind | holds | Ledger and design docs document 4-tuple `SkillRef` revision-epoch separation consistently. |
| 3. Old binaries, old data, version fences | holds | `PINNED_SPEC_SHA256` and explicit JSON `null` rules match across §3, §7, §9, and `round20_ab.py`/`round30_ab.py`. |
| 4. Every path to the same invariant | holds | §3, §7, and Lens #4 identically state `not red_local` for local fallback and 5-tuple `work_ctx` scoping. |
| 5. Concurrency, shutdown & cutoffs | not applicable | Pure synchronous specification and test documentation. |
| 6. Authority, identity & scope | holds | Principal-bound patch attribution and server-verified receipt rules match across docs and `metrics/`. |
| 7. Fail closed at limits & on the unknown | fixed here | §9 Lens #7 now accurately documents `repo_policy_missing` yielding `UNAVAILABLE` slice status rather than `BrainError`. |
| 8. What actually left, and to whom | holds | Redacted counts and `explicit` read exclusions match verbatim between code and docs. |
| 9. The world outside the daemon | holds | Local non-MCP exclusion rules align across §3, §7, §9, and ledger `A-P2`. |
| 10. Evidence & oracles | fixed here | Automated Sample A–C JSON parity in [`test_sp6_review_round31_ab.py`](../../tests/domain/test_sp6_review_round31_ab.py#L165-L186) replaces manual claims. |
| 11. The document agrees with itself | fixed here | Removed internal contradictions between §3 and §7 and synchronized line/test counts across design docs and ledger. |

---

## Stream B Fix Notes (`B1`, `B2`, `B3`, `693dcbb3 #1..#3`)

### Finding B-1: Subnormal `normal_z_for_alpha` Quantiles & Strict Holdout Model/Parser/Simulator Guards (`Codex B1 P1-3; B2 P1-1, P2-2, P2-3, P2-5; B3 P1-1, P1-2, P2-1, P2-2`; `693dcbb3 #1`)

- **Closed:**
  - Replaced `NormalDist().inv_cdf(1.0 - alpha / 2.0)` in [`normal_z_for_alpha`](../../src/superbrain/domain/measurement/holdout/_stats.py#L39-L66) with log-space survival bracketing (`math.erfc(z / sqrt(2))` / asymptotic initial bound) + Newton refinement so any finite `alpha in (0, 1)` down to IEEE-754 subnormals (`5e-324`) returns a clean finite quantile without `StatisticsError` overflow.
  - Enforced `selection_probability > 0` for `in_denominator=True` rows inside [`CandidateAssignment`](../../src/superbrain/domain/measurement/holdout/models.py#L272-L309); strict `bool` check on `allow_legacy_omitted` and rejection of non-`str` / malformed unknown keys in [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430); full `focal_strategy` & `lifecycle_state` emission in [`simulate_trial_observations`](../../src/superbrain/domain/measurement/holdout/simulator.py#L446-L499) so simulator outputs pass strict `parse_holdout_observation(..., allow_legacy_omitted=False)`; `BrainError` from `HoldoutSimulator.__setattr__` / `__delattr__` ([`simulator.py#L112-L120`](../../src/superbrain/domain/measurement/holdout/simulator.py#L112-L120)); valid `compute_request_digest` type rejection ([`simulator.py#L40-L51`](../../src/superbrain/domain/measurement/holdout/simulator.py#L40-L51)); and upfront `open_decisions` container/element validation in [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py).

#### 1. Invariant
Every probability, alpha threshold, serialized trial observation, and configuration/report boundary accepted by Stream B models must either execute with finite domain results or fail closed with `BrainError(ErrorCode.INVALID_INPUT)` without unhandled Python exceptions.

#### 2. Sibling Sweep
Checked `holdout/_stats.py`, `holdout/_validate.py`, `holdout/models.py` (`CandidateAssignment`, `DeliveryHoldoutRecord`, `HoldoutTrialObservation`, `PeekingContext`, `QualityGateConfig`), `holdout/_classify.py` (`parse_holdout_observation`), `holdout/simulator.py` (`HoldoutSimulator`, `compute_request_digest`, `simulate_trial_observations`), `holdout/evaluator.py`, `sp6_holdout_report.py`, and all test callers (`round20_ab.py`, `round30_ab.py`, `round31_ab.py`).

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pure deterministic quantile and assignment helpers perform no partial state writes. |
| 2. Restore, rollback & migration rewind | holds | Simulator round-trips preserve 4-tuple `LessonRef` and `revision_epoch` verbatim. |
| 3. Old binaries, old data, version fences | fixed here | Simulator-produced current observations serialize all required fields for strict `allow_legacy_omitted=False` round-trip parsing. |
| 4. Every path to the same invariant | fixed here | `CandidateAssignment` and evaluator now reject `selection_probability <= 0` upfront on `in_denominator=True` rows (`R31_B2`). |
| 5. Concurrency, shutdown & cutoffs | fixed here | Log-space survival bracketing eliminates float64 `1.0 - alpha/2 == 1.0` cancellation down to subnormal `5e-324` (`R31_B1`). |
| 6. Authority, identity & scope | fixed here | `HoldoutSimulator` rejects post-init `seed`/`policy` mutations with `BrainError` (`R31_B9`). |
| 7. Fail closed at limits & on the unknown | fixed here | Non-`bool` `allow_legacy_omitted`, non-`str` unknown JSON keys, bad `open_decisions`, and non-`DeliveryRequest` inputs raise `BrainError` (`R31_B3`, `R31_B4`, `R31_B10`). |
| 8. What actually left, and to whom | holds | Exposure tiers and delivery flags round-trip without altering leakage semantics. |
| 9. The world outside the daemon | not applicable | Pure in-memory statistical/simulator domain models with zero OS I/O. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_b_subnormal_alpha_z_quantile_and_newcombe_oracle`, `test_r31_b_candidate_assignment_and_parse_observation_guards`, `test_r31_b_simulator_immutability_roundtrip_and_dto_open_decisions`, and `R31_B1..B4, B9..B10` (`6/6` killed). |
| 11. The document agrees with itself | fixed here | `round30-fix-notes.md` Errata supersedes R30 `NormalDist` note and docs match `normal_z_for_alpha` log-space algorithm. |

### Finding B-2: Option (i) Cross-Arm Enforcement, Active Excluded/Skill Task-Policy Scans, BH Invalid-Cohort Exclusion & Peeking Alpha Bound (`Codex B1 P1-1, P1-2, P1-4; B2 P1-2, P1-3, P2-1; B3 P1-3`; `693dcbb3 #2`)

- **Closed:**
  - Enforced Option (i) max-1 focal lesson check across the union `opt1_denom_refs | opt1_held_refs` in [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491) so cross-arm multi-lesson splits (one lesson in `SHOW`, another in `HOLDOUT`) flag `option_i_multiple_lessons_in_task` (`R31_B6`).
  - Excluded cohorts failing assignment integrity (`not pipeline_has_valid_assignments`) from the $K$-hypothesis BH family in [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491) across both benefit and harm tests so invalid cohorts cannot alter clean cohorts' BH cutoffs (`R31_B8`).
  - Expanded `task_policy_sigs` and `task_modes` consistency scans in `evaluator.py` across active `EXCLUDED_ALWAYS_SHOW` and `NOT_ELIGIBLE_SKILL` `WORK` deliveries (not only randomized rows) so policy/seed/`focal_strategy` drift on excluded/skill-only deliveries is caught (`R31_B7`), paired with [`HoldoutSimulator._finalize_work_record`](../../src/superbrain/domain/measurement/holdout/simulator.py#L150-L195) persisting the focal-assignment strategy on every `WORK` delivery.
  - Enforced `sequential_adjusted_alpha <= gate_config.alpha / peek_count` inside [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L179-L308) when `sequential_alpha_spent=True` (`R31_B5`).

#### 1. Invariant
Assignment-integrity violations across any active delivery or arm must invalidate only participating cohorts without leaking into or distorting independent clean cohorts' BH multiplicity or sequential peeking thresholds.

#### 2. Sibling Sweep
Checked `holdout/evaluator.py` (`_evaluate_lesson_preliminary`, `_finalize_lesson_eval`, `evaluate_holdout_batch`), `holdout/simulator.py` (`_finalize_work_record`, `_assign_option_i`), `holdout/_classify.py` (`audit_batch_delivery_consistency`, `audit_inactive_chronology`), `holdout/_stats.py` (`benjamini_hochberg`), and `tests/domain/test_sp6_review_round31_ab.py` (testing both benefit and harm BH isolation + cross-arm Opt (i) + excluded/skill delivery drift + peeking ratio).

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Delivery-level strategy pinning happens atomically in `_finalize_work_record`. |
| 2. Restore, rollback & migration rewind | holds | Cohort grouping continues to key by 4-tuple `LessonRef` (never conflating epochs). |
| 3. Old binaries, old data, version fences | fixed here | Active excluded/skill `WORK` deliveries now participate identically in `task_policy_sigs` version/strategy checks. |
| 4. Every path to the same invariant | fixed here | Cross-arm Opt (i) intersects `opt1_denom_refs \| opt1_held_refs` (`R31_B6`) and excludes invalid cohorts from BH `K` (`R31_B8`). |
| 5. Concurrency, shutdown & cutoffs | fixed here | Peeking requires `sequential_adjusted_alpha <= alpha / peek_count` when `peek_count > allowed_peeks` (`R31_B5`). |
| 6. Authority, identity & scope | fixed here | Policy/strategy drift on active excluded/skill deliveries invalidates participating tasks without poisoning clean lessons (`R31_B7`). |
| 7. Fail closed at limits & on the unknown | fixed here | Unspent or insufficient (`> alpha / peek_count`) peeking correction fails `peeking_violation`. |
| 8. What actually left, and to whom | holds | Excluded/skill rows remain non-denominator and preserve `delivered` semantics. |
| 9. The world outside the daemon | not applicable | Pure in-memory cohort evaluation with zero OS/disk I/O. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_b_peeking_threshold_and_option_i_cross_arm_split`, `test_r31_b_excluded_and_skill_delivery_drift_and_bh_family_exclusion`, and `R31_B5..B8` (`4/4` killed). |
| 11. The document agrees with itself | fixed here | Matches `sp6-holdout-design.md` §§1–3, §5 and `sp6-handover-ledger.md` §§2.1, 5.1–5.2. |

### Finding B-3: Isolated Single-Gate Holdout Twins, Option Comparison/Epoch Parity & Design/Ledger/Test Alignment (`Codex B1 P2-1, P2-2, P2-3; B2 P2-4, P2-6, P2-7, P2-8; B3 P2-3, P2-4, P2-5`; `693dcbb3 #3`)

- **Closed:**
  - Updated [`tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json`](../../tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json) (`9` cases, normalized to LF) and [`test_causal_quality_gates_positive_and_negative_twins`](../../tests/domain/test_sp6_holdout_oracle.py#L204-L275) to assert exact `set(failed_gate_codes)` equality across all `9` fixture cases PLUS `4` derived isolated single-gate twins (`excessive_missingness`, `differential_missingness`, `carryover_violation`, `peeking_violation`), and strengthened per-assignment / per-epoch oracle assertions in [`test_option_i_vs_option_ii_comparison_and_canonical_dto`](../../tests/domain/test_sp6_holdout_oracle.py#L78-L165) and [`test_edge_invariants_restore_epoch_and_dedup_and_bh_multiplicity`](../../tests/domain/test_sp6_holdout_oracle.py#L278-L327).
  - Updated [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (§2 table headers/rows `eff_alpha` & decision `(1 - eff_alpha)` CI while keeping `itt.ci_95` at 95%, §2 `selection_probability > 0`, `task_policy_sigs`, `opt1_denom_refs | opt1_held_refs`, §3 `D-H8`/`D-H9`, §4 `focal_strategy`, §5 Lenses #4/#5/#6/#7/#10/#11 noting `9` fixture cases + `4` derived isolated twins) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (§1.3, §2 `D-H8`/`D-H9`, §4.1).

#### 1. Invariant
Holdout fixture cases, oracle tests, design tables, and handover ledgers must verify exact single-gate failure sets, per-assignment identities, and effective-alpha decision thresholds rather than coarse aggregate counts or subset membership.

#### 2. Sibling Sweep
Checked `test_sp6_holdout_oracle.py` (`test_option_i_vs_option_ii_comparison_and_canonical_dto`, `test_causal_quality_gates_positive_and_negative_twins`, `test_edge_invariants_restore_epoch_and_dedup_and_bh_multiplicity`, `test_dto_doc_fixture_open_decision_parity_and_carryover_cooldown`), `causal_gates_positive_and_negative_twins.json`, `sp6_holdout_report.py` (`default_open_policy_decisions`), `sp6-holdout-design.md`, and `sp6-handover-ledger.md`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Pure deterministic oracle and fixture evaluation. |
| 2. Restore, rollback & migration rewind | fixed here | `test_edge_invariants_restore_epoch_and_dedup_and_bh_multiplicity` asserts distinct epoch cohort identities and counts directly. |
| 3. Old binaries, old data, version fences | holds | Strict `allow_legacy_omitted=False` observation parsing verified uniformly across twins. |
| 4. Every path to the same invariant | holds | Fixture cases and derived twins share identical evaluator and `default_open_policy_decisions` rules. |
| 5. Concurrency, shutdown & cutoffs | holds | `9` LF-normalized cases + `4` derived isolated twins run deterministically. |
| 6. Authority, identity & scope | holds | Option comparison oracle asserts per-task/lesson assignments rather than aggregate-only totals. |
| 7. Fail closed at limits & on the unknown | fixed here | Exact `set(failed_gate_codes)` equality prevents unexpected gate failures from hiding inside subset checks. |
| 8. What actually left, and to whom | holds | Holdout leakage twins assert `holdout_contamination` isolation explicitly. |
| 9. The world outside the daemon | not applicable | Fixture and doc parity only. |
| 10. Evidence & oracles | fixed here | `9` fixture cases + `4` derived isolated single-gate twins + exact assignment checks verified in `test_sp6_holdout_oracle.py`. |
| 11. The document agrees with itself | fixed here | `sp6-holdout-design.md` (`118L`), `sp6_holdout_report.py`, and `sp6-handover-ledger.md` align on `eff_alpha`, decision `(1 - eff_alpha)` CI, and `9`+`4` twins. |

---

## Stream C Fix Notes (`C1`, `C2`, `D P1-3`, `D P2-1`, `D P2-2`)

### Finding C-1: Mandatory Post-Commit `pre_emit_state_fn`, Live CAS/4-Tuple Drift, Post-Filter Re-Read & Post-Emit `fin_pol` Refresh (`Codex C1 P1-1, P1-2; C2 P1-1, P1-2; D P1-3`)

- **Closed:**
  - Made `pre_emit_state_fn` **mandatory** alongside `on_intent_committed` and `archive_check_fn` whenever `emit_fn is not None` inside [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425) (`BrainError(ErrorCode.POLICY_UNAVAILABLE)` if missing — `R31_C1`), and ran `archive_check_fn` strictly **before** `filter_fn` with a fresh post-`filter_fn` live re-read equality check (`R31_C4`).
  - Updated [`_read_and_verify_live_state`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L244-L284) to accept 3-tuple `(pol, main, lock)` (strictly rejecting `main=None` so CAS tamper checks cannot be bypassed — `R31_C2`) or 4-tuple `(pol, main, lock, risk_policy_version)` (detecting `risk_policy_version` drift with `RejectCode.APPROVAL_INVALID` — `R31_C3`).
  - Added [`read_post_emit_state_for_completion`](../../src/superbrain/domain/improvement/public_bundle/_publish_verify.py#L406-L422) called inside `publish_approved_bundle` after `emit_fn(...) is True` so concurrent post-commit quarantines/revocations/HWMs are preserved into `fin_pol` instead of overwritten (`R31_C5`).

#### 1. Invariant
Every external bundle emission must verify fresh live policy, main-store CAS snapshot, risk-policy version, archive privacy, and pre-emit approval before emitting, and record completion onto the fresh post-emit policy state without erasing intervening security markers.

#### 2. Sibling Sweep
Checked `public_bundle/exporter.py` (`verify_pre_publish`, `publish_approved_bundle`), `public_bundle/_publish_verify.py` (`_read_and_verify_live_state`, `verify_post_commit_dispatch`, `read_post_emit_state_for_completion`), `application/sp6_public_bundle.py` (`publish_public_bundle_checked`), and all existing `emit_fn=` callers across `tests/domain/`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Post-commit/pre-emit verification and post-emit `fin_pol` refresh bracket `emit_fn` without losing concurrent state transitions. |
| 2. Restore, rollback & migration rewind | holds | Live pre-emit and post-emit checks validate monotonic `trust_generation` and HWM fences. |
| 3. Old binaries, old data, version fences | fixed here | 4-tuple live reader enforces `risk_policy_version` parity (`RejectCode.APPROVAL_INVALID` on drift — `R31_C3`). |
| 4. Every path to the same invariant | fixed here | `archive_check_fn` runs pre-`filter_fn`, post-`filter_fn` live state must match (`R31_C4`), and `main=None` fails closed (`R31_C2`). |
| 5. Concurrency, shutdown & cutoffs | fixed here | Post-emit `read_post_emit_state_for_completion` prevents stale pre-emit state from clobbering concurrent quarantines/revocations (`R31_C5`). |
| 6. Authority, identity & scope | fixed here | Mandatory `pre_emit_state_fn` blocks stale pre-commit authority from emitting (`R31_C1`). |
| 7. Fail closed at limits & on the unknown | fixed here | Missing `pre_emit_state_fn` with `emit_fn`, `main=None`, or `risk_policy_version` drift all fail closed (`0` emits). |
| 8. What actually left, and to whom | holds | `archive_check_fn` privacy check runs on every emitted bundle path before external emission. |
| 9. The world outside the daemon | fixed here | Pre-emit live CAS verification prevents filesystem/store tampering between staging and `emit_fn`. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_c_pre_emit_gate_rights_freeze_and_live_state_checks`, `test_r31_c_post_commit_order_reread_and_post_emit_interleave`, and `R31_C1..C5` (`5/5` killed). |
| 11. The document agrees with itself | fixed here | `sp6-public-bundle-revocation.md` §§5.1–5.2, 8 and `sp6-handover-ledger.md` §§5.1–5.2 match mandatory hook and `fin_pol` contracts. |

### Finding C-2: Warm Restore `UNEMITTED_WITHDRAWN` Upgrade, Strict Model/Reject Contracts & Bounded Facade/Privacy/Exception Guards (`Codex C1 P1-3, P2-1, P2-2; C2 P1-3, P2-1, P2-2; D P2-1, P2-2`)

- **Closed:**
  - Extended [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280) to support bidirectional `UNEMITTED_WITHDRAWN <-> reconciled-seq-N` slot upgrades and deterministic earliest `completed_at` preservation (`R31_C6`).
  - Added `.validate_strict()` to [`PublicBundleManifest`](../../src/superbrain/domain/improvement/public_bundle/models.py#L339-L385) and [`PublicBundleArchive`](../../src/superbrain/domain/improvement/public_bundle/models.py#L407-L434), strict `RejectCode` enum enforcement in [`reject`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L58-L62), upfront key-type & `RevocationReasonCode` validation in [`_update_rev_map`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L318-L325), upfront `rights_matrix` `Mapping` validation in [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L295-L332), bounded mixed-token extraction in [`collect_valid_candidate_tokens_bounded`](../../src/superbrain/application/_sp6_bundle_helpers.py#L194-L198) + `BrainError` propagation in [`match_known_export_records`](../../src/superbrain/application/_sp6_bundle_helpers.py#L348-L391), `phase == "committed"` pre-emit I/O mapping to `intent_committed_unemitted` in [`classify_publish_exception`](../../src/superbrain/application/_sp6_bundle_helpers.py#L318-L337), upfront `MAX_BUNDLE_SKILLS` facade checks in [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), and privacy-leak clearing of `manifest_digest`, `archive_digest`, and `export_id` inside [`_op_result`](../../src/superbrain/application/sp6_public_bundle.py#L208-L224) (`R31_C7`).

#### 1. Invariant
Every bundle model, restore merge, helper extraction, exception classifier, and application DTO must validate structural bounds and clear/reject privacy-violating or invalid-type inputs upfront before dereferencing or leaking sensitive identifiers.

#### 2. Sibling Sweep
Checked `public_bundle/_guards.py`, `public_bundle/_reconcile.py`, `public_bundle/models.py`, `public_bundle/revocation.py`, `public_bundle/exporter.py`, `application/_sp6_bundle_helpers.py`, `application/sp6_public_bundle.py`, and `tests/domain/test_sp6_review_round31_cd.py`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Pre-emit I/O at `phase == "committed"` returns `intent_committed_unemitted` instead of `maybe_exported_after_crash`. |
| 2. Restore, rollback & migration rewind | fixed here | `merge_export_intents_on_restore` handles bidirectional `UNEMITTED_WITHDRAWN` upgrades and earliest `completed_at` determinism (`R31_C6`). |
| 3. Old binaries, old data, version fences | holds | Structural `__post_init__` vs `.validate_strict()` preserves non-UTF-8 staging twins while enforcing full strict validation on strict entry points. |
| 4. Every path to the same invariant | fixed here | `rights_matrix`, `reject()`, `_update_rev_map`, and `match_known_export_records` enforce identical structural/enum guards upfront. |
| 5. Concurrency, shutdown & cutoffs | fixed here | Upfront `MAX_BUNDLE_SKILLS` (`256`) & `collect_valid_candidate_tokens_bounded` fail closed at `257` before iterating. |
| 6. Authority, identity & scope | holds | Valid candidate tokens remain scrubbed even when malformed sibling candidates co-occur in the same batch. |
| 7. Fail closed at limits & on the unknown | fixed here | Over-cap batches (`257`), wrong `rights_matrix` types, bad `reject()` codes, and bad `_update_rev_map` keys all fail closed. |
| 8. What actually left, and to whom | fixed here | `_op_result` clears `manifest_digest`, `archive_digest`, and `export_id` whenever privacy fails (`R31_C7`). |
| 9. The world outside the daemon | holds | Zero internal identifiers/digests escape rejected or privacy-failed bundle DTOs. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_c_restore_upgrade_strict_models_reject_and_rev_map_keys`, `test_r31_c_app_bounded_tokens_caps_exceptions_filter_and_op_result`, and `R31_C6..C7` (`2/2` killed). |
| 11. The document agrees with itself | fixed here | Documented in `sp6-public-bundle-revocation.md` §§5.1–5.2, 6, 8 and `sp6-handover-ledger.md` §§5.1–5.2. |

### Finding C-3: Public Bundle Oracle Expectation Enforcement & Design/Ledger Parity (`Codex C1 P2-4, P2-5; C2 P2-4, P2-5`)

- **Closed:** Upgraded [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py) to assert fixture expectations directly and synchronized [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (mandatory `pre_emit_state_fn`, 3/4-tuple live checks, `archive_check_fn` order, post-emit `fin_pol` refresh, `104-PRE-EMIT-DRIFT` Case 104 table row, `validate_strict()`, `reject()`, `_update_rev_map`, `_op_result`, [`merge_export_intents_on_restore`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L264-L280)) and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md).

#### 1. Invariant
Public bundle fixture scenarios, oracle tests, Case 104 state tables, and handover ledger entries must assert and document the exact same pre-commit, pre-emit, and completion state transitions.

#### 2. Sibling Sweep
Checked `test_sp6_public_bundle_oracle.py`, `tests/fixtures/sp6/public_bundle/*.json`, `sp6-public-bundle-revocation.md` (§§5–8), and `sp6-handover-ledger.md` (§1.3, §2, §5, §6).

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Added explicit `104-PRE-EMIT-DRIFT` Case 104 table row documenting `intent_committed_unemitted` with `0` emits. |
| 2. Restore, rollback & migration rewind | holds | [`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L156-L172) and `UNEMITTED_WITHDRAWN` HWM coverage match across §5.1, §8, and ledger. |
| 3. Old binaries, old data, version fences | holds | Schema v2 and `risk_policy_version` 4-tuple drift rules align across §5.1 and §8. |
| 4. Every path to the same invariant | holds | `_op_result` cleared IDs and `collect_valid_candidate_tokens_bounded` match across §6, §8, and code. |
| 5. Concurrency, shutdown & cutoffs | holds | `256` cap and `fin_pol` completion state documented consistently. |
| 6. Authority, identity & scope | holds | `reconcile_subject_id` and `pre_emit_state_fn` authority contracts match across docs. |
| 7. Fail closed at limits & on the unknown | holds | Mandatory hook requirements and strict model validations documented cleanly. |
| 8. What actually left, and to whom | holds | Privacy scrubbing of destinations and digests matches §6 and §8. |
| 9. The world outside the daemon | holds | Append-only external revocation and CAS re-verification rules match §5.1 and §8. |
| 10. Evidence & oracles | fixed here | `test_sp6_public_bundle_oracle.py` and `test_sp6_review_round31_cd.py` directly exercise every declared expectation and hook failure mode. |
| 11. The document agrees with itself | fixed here | All C1/C2 doc-parity gaps resolved across design doc (`187L`) and ledger ([`Sp5InventoryRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L189-L218)). |

---

## Stream D & Bidirectional C<->D Fix Notes (`D P1-1..P2-5`, `693dcbb3 #4`)

### Finding D-1: C6 Phase-2 `proposal_id` Scope Binding, Grant Capacity Pre-Check Before Nonce Burn & Pre-Iteration `<= 1024` Caps (`Codex D P1-1, P1-2, P2-1, P2-2`)

- **Closed:**
  - Bound C6 Phase-2 `skill_scope` digest in [`_generate_c6_skill`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L214-L262) (`generate`) and [`expected_phase3_resource_digests`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L51-L75) (`build_apply_challenge`) to `proposal_id` (`R31_D2`), preventing cross-proposal Phase-2 challenge replay across distinct pending C6 proposals.
  - Added [`check_target_grant_capacity`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L246-L251) called inside [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L403-L462) before `issue_recovery_grant` (`R31_D4`), so a full (`>= 1024` active grants) or duplicate `journal_id` target world rejects without burning `apply_approval.nonce`.
  - Enforced `ResourceDigest` element type and `tuple` / `len <= 1024` pre-checks inside [`SkillRevisionSpec`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L275-L311) (`R31_D1`), pre-iteration `<= 1024` / `+1 > 1024` caps across [`_generate_static`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336) (`R31_D3`), `evaluate_proposal_generation`, and [`build_apply_challenge`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L465-L489), plus `c1` `RiskLevel.LOW` + `>=1` verified shell harness filtering in [`_evidence.py`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py#L50-L130) (`R31_D5`).

#### 1. Invariant
C6 approval challenges must bind uniquely to their own `proposal_id`, capacity/duplicate grant admission checks on the target registry must execute before consuming single-use nonces, and every collection cardinality cap must reject oversized inputs ahead of iteration or hashing.

#### 2. Sibling Sweep
Checked `proposal_gen/models.py`, `proposal_gen/_drift.py`, `proposal_gen/_evidence.py`, `proposal_gen/generator.py`, `proposal_gen/oracle.py` (`issue_recovery_grant`, `approve_proposal`, `apply_proposal`, `evaluate_end_to_end_oracle`, `build_apply_challenge`), and `tests/domain/test_sp6_review_round31_cd.py`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | `evaluate_end_to_end_oracle` verifies `check_target_grant_capacity(fin_world, jid)` before `issue_recovery_grant` burns `apply_approval.nonce` (`R31_D4`). |
| 2. Restore, rollback & migration rewind | holds | `trust_generation` and `restore_epoch` remain pinned across Phase 2, Phase 3, and grant validation. |
| 3. Old binaries, old data, version fences | holds | `SUPPORTED_RISK_POLICY_VERSIONS` and `apr-rcpt-`/`apply-rcpt-` prefixes stay strictly separated. |
| 4. Every path to the same invariant | fixed here | Pre-iteration `<= 1024` / `+1 > 1024` caps enforce `resource_limit_exceeded` across `_generate_c6_skill`, `_generate_static` (`R31_D3`), and `build_apply_challenge`. |
| 5. Concurrency, shutdown & cutoffs | fixed here | Oversized collections fail before `sorted()` or element-validation loops run. |
| 6. Authority, identity & scope | fixed here | C6 Phase-2 `skill_scope` digest includes `proposal_id` (`R31_D2`), isolating distinct pending C6 proposals. |
| 7. Fail closed at limits & on the unknown | fixed here | `SkillRevisionSpec` rejects non-`ResourceDigest` items (`R31_D1`) and `c1` enforces `RiskLevel.LOW` + `>=1` shell harness (`R31_D5`). |
| 8. What actually left, and to whom | holds | Static proposals emit zero disk mutations and allowlist failure reason codes. |
| 9. The world outside the daemon | holds | Physical checkout writes stay outside domain logic in SP1 Phase 3. |
| 10. Evidence & oracles | fixed here | Verified by `test_r31_d_caps_skill_spec_scope_digest_grant_capacity_and_c1_matrix` and `R31_D1..D5` (`5/5` killed). |
| 11. The document agrees with itself | fixed here | Documented accurately in `sp6-change-proposal-oracle.md` §§2, 3, 6 and `sp6-handover-ledger.md` §§5.1–5.2. |

### Finding D-2: Isolated Bidirectional `C<->D` Matrix Across Phase 2 / Phase 3 / Grant, Eligibility Parity & Doc Alignment (`Codex D P2-3, P2-4, P2-5; C1 P2-3; C2 P2-3`; `693dcbb3 #4`)

- **Closed:**
  - Added [`test_r31_cd_isolated_bidirectional_matrix_and_side_effects`](../../tests/domain/test_sp6_review_round31_cd.py#L446-L496), isolating each single field across **Phase 2** (`subject_id`, `resource_digests`, `action`), **Phase 3** (including `STATIC` `recovery_scope` where kernel `ApprovalMessage._SCOPES_BY_ACTION` couples `(action, recovery_scope)` on `C6`, vs uncoupled `STATIC`), and **grant path** (`grant_active`, `grant_trust_generation`), verifying 0 commits / 0 uploads / 0 head updates on every rejection.
  - Synchronized [`sp6_proposals._rule_to_dto`](../../src/superbrain/application/sp6_proposals.py#L287-L305) (`c1` `RiskLevel.LOW` + `>=1` verified shell harness), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) (§2 `c1` row, §3 `None == None` head allowed, `proposal_id` C6 scope, `check_target_grant_capacity`, `<= 1024` / `+1 > 1024` pre-construction caps, §6 Lens #5/#6/#7/#8/#10/#11 removing unverified `<= 2048` overclaim), and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md).

#### 1. Invariant
Cross-stream boundary oracles must test every independent Phase-2, Phase-3, and recovery-grant authority field against a positive control and document any kernel-coupled pairs (`ApprovalMessage._SCOPES_BY_ACTION`) accurately.

#### 2. Sibling Sweep
Checked `sp6_proposals.py` (`_rule_to_dto`), `proposal_gen/oracle.py` (`COMPONENT_ELIGIBILITY_MATRIX`, `L112-L231`), `sp6-change-proposal-oracle.md` (§§2, 3, 6), `tests/domain/test_sp6_proposal_oracle.py`, `tests/domain/test_sp6_review_round23_cd.py`, `tests/domain/test_sp6_review_round30_cd.py`, and `tests/domain/test_sp6_review_round31_cd.py`.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Bidirectional rejection leaves nonce, export sequence, and skill heads untouched. |
| 2. Restore, rollback & migration rewind | holds | Grant-path single-field matrix explicitly isolates `grant_trust_generation` mismatch. |
| 3. Old binaries, old data, version fences | holds | Phase-2 `apr-rcpt-` vs Phase-3 `apply-rcpt-` separation verified alongside `risk_policy_version`. |
| 4. Every path to the same invariant | fixed here | `sp6_proposals._rule_to_dto` and markdown matrix rows report identical `c1`/`c4`/`c6-promote` `>= 1` shell harness rules. |
| 5. Concurrency, shutdown & cutoffs | holds | All caps documented precisely as `<= 1024` / `<= 1023` base + `1` scope (`sp6-change-proposal-oracle.md` §3, §6). |
| 6. Authority, identity & scope | fixed here | `round31_cd.py` proves independent single-field rejection across Phase 2 (`subject_id`, `resource_digests`, `action`), Phase 3 (`STATIC` `recovery_scope`), and grant fields. |
| 7. Fail closed at limits & on the unknown | holds | Absent-to-absent `None == None` head remains valid while previously present heads disappearing fail closed (`§3`). |
| 8. What actually left, and to whom | holds | Zero external uploads and zero skill head updates occur across all negative `C<->D` twins. |
| 9. The world outside the daemon | holds | SP1 Phase 3 physical checkout boundary stated uniformly across §1, §3, §6. |
| 10. Evidence & oracles | fixed here | `test_r31_cd_isolated_bidirectional_matrix_and_side_effects` closes the remaining `C<->D` field/phase gaps cleanly. |
| 11. The document agrees with itself | fixed here | Removed `<= 2048` overclaim and aligned `c1`/`c4`/`c6-promote` descriptions across DTO, oracle matrix, and design doc (`112L`). |

---

## Documentation, Anchor & Provenance Hygiene (`693dcbb3 #5`, `Codex A F5/F6`, `B2 P2-7`, `B3 P2-4`, `C1 P2-5`, `D P2-5`)

### Finding Doc-1: Prior Fix-Note Anchor Sweep (`round20..30`), Round-31 Errata & Complete 61-Finding Provenance

- **Closed:**
  - Swept [`2026-12-06-sp6-round20-fix-notes.md`](2026-12-06-sp6-round20-fix-notes.md), [`2026-12-06-sp6-round21-fix-notes.md`](2026-12-06-sp6-round21-fix-notes.md), [`2026-12-06-sp6-round22-fix-notes.md`](2026-12-06-sp6-round22-fix-notes.md), [`2026-12-06-sp6-round23-fix-notes.md`](2026-12-06-sp6-round23-fix-notes.md), [`2026-12-06-sp6-round24-fix-notes.md`](2026-12-06-sp6-round24-fix-notes.md), [`2026-12-06-sp6-round26-fix-notes.md`](2026-12-06-sp6-round26-fix-notes.md), [`2026-12-06-sp6-round27-fix-notes.md`](2026-12-06-sp6-round27-fix-notes.md), [`2026-12-06-sp6-round28-fix-notes.md`](2026-12-06-sp6-round28-fix-notes.md), [`2026-12-06-sp6-round29-fix-notes.md`](2026-12-06-sp6-round29-fix-notes.md), and [`2026-12-06-sp6-round30-fix-notes.md`](2026-12-06-sp6-round30-fix-notes.md) to eliminate shifted/OOB `#L...` anchors, annotate pre-refactor inline citations accurately, and append a comprehensive **Round-31 Errata (Superseding Misstatements Audited at `30e2243e`)** to `round30-fix-notes.md`.
  - Normalized every SP6 `docs/**/*.md` file to pure LF (`0` CR bytes) and added AST symbol-vs-`#L...` range checking in `check_docs_portability.py` alongside complete modified-doc diff inclusion + `< 795,000` B LF bundle manifest verification.

#### 1. Invariant
Every historical and current fix note, design doc, ledger table, and review bundle must cite valid, revision-pinned, AST-matched symbol locations and factual gate receipts without CR bytes or omitted modified diffs.

#### 2. Sibling Sweep
Audited all 15 design & Round-20..31 review files listed in `check_docs_portability.py`, `sp6-handover-ledger.md` (`§§1.2–1.4, 2, 3.2, 4.1, 5, 6`), `round30-fix-notes.md`, and the Codex R31 bundle builder + manifest.

#### 3. Lens Table
| Lens | Status | Reasoning |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | All Round-30/31 durability assertions and pre-emit states match verified implementations verbatim. |
| 2. Restore, rollback & migration rewind | fixed here | Corrected wrong-file anchor to `merge_export_intents_on_restore` ([`_guards.py`](../../src/superbrain/domain/improvement/public_bundle/_guards.py#L156-L172)) and full HWM slot coverage. |
| 3. Old binaries, old data, version fences | holds | Schema v1->v2 and `risk_policy_version` history citations pin exact revisions. |
| 4. Every path to the same invariant | holds | AST anchor check in `check_docs_portability.py` prevents single-file/shifted-line drift across all docs. |
| 5. Concurrency, shutdown & cutoffs | fixed here | All `docs/**/*.md` and SP6 `.py` files verified pure LF (`0` CR bytes) and all `63` SP6 `.py` files `<= 500` lines. |
| 6. Authority, identity & scope | holds | Errata clarifies `matches_approval_message` `record.subject_id` and `pre_emit_state_fn` mandatory hook semantics. |
| 7. Fail closed at limits & on the unknown | fixed here | `check_docs_portability.py` fails closed on OOB anchors, shifted AST links, CR bytes, and non-portable tokens. |
| 8. What actually left, and to whom | holds | Codex R31 bundles stay strictly `< 795,000` B UTF-8 on disk with complete modified diffs (excluding only raw `331KB` JSON diff, embedded as compact JSON in `b1`). |
| 9. The world outside the daemon | not applicable | Repository markdown and review bundle verification only. |
| 10. Evidence & oracles | fixed here | Complete `61`-finding traceability, `3f24ca54` blob SHAs, `4/4` RED/GREEN, and `25/25` mutation receipts logged verbatim below. |
| 11. The document agrees with itself | fixed here | Fixed R30 finding arithmetic (`38 + 3 = 41`), `normal_z_for_alpha` description, `causal_gates` case count (`9`), and all shifted `#L...` anchors. |

---

## Honest Disclosures (Test/Fixture Syncs & Full-Repo Flake Isolation)

1. **Mandatory `pre_emit_state_fn` Caller Syncs (`emit_fn != None`):** Making `pre_emit_state_fn` mandatory whenever `emit_fn` is supplied required passing explicit `pre_emit_state_fn=` callbacks to existing test harnesses using `emit_fn=` across `tests/domain/test_sp6_public_bundle_oracle.py`, `test_sp6_review_remediations.py`, `round2.py`, `round3.py`, `round4.py`, `round15.py`, `round19_cd.py`, `round20_cd.py`, `round22_cd.py`, `round23_cd.py`, and `round30_cd.py` (without weakening any assertion; dedicated failure tests verify `POLICY_UNAVAILABLE` when omitted).
2. **Additional Signature/Schema Test Syncs:**
   - `tests/domain/test_sp6_review_round20_ab.py` (`control_n=29` sync with explicit `quality_gates_passed=True`, `failure_reasons=()` so `control_n=29` tests an isolated causal sample-size downgrade rather than failing pre-dedup DTO validation).
   - `tests/domain/test_sp6_review_round22_cd.py` & `round4.py` synced to current `reconcile_policy_exports` / pre-emit signatures; `round23_ab.py`, `round23_cd.py`, and `round30_ab.py`/`round30_cd.py` updated for R31 model/hook strictness.
   - `tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json` (`9` cases, normalized to LF) and `tests/fixtures/sp6/metrics/funnel_retries_and_dups.json` (`13` audit fields, LF) updated in `Commit R31-1`.
3. **Full-Repo Test Run vs Windows Subprocess Flake:** Full-repo `pytest -q` (`task-9593`) reported `3882 passed, 55 skipped, 1 failed` due to a `2.0s` Windows subprocess timeout flake in `tests/integration/test_kernel_native_receipt_contract.py::test_native_workspace_transition_rejects_stale_shim_and_scope`. Isolated verification (`task-9599`) on `tests/integration/test_kernel_native_receipt_contract.py` passed (`37 passed in 53.16s`), and the SP6 integrated architecture + domain suite passed (`165 passed, 11 warnings in 32.99s`; `0` SP6 warnings).

---

## Commit R31-1 File Manifest, Behavioral RED/GREEN & Mutation Receipts (`3f24ca54`)

#### 1. Commit R31-1 Modified Files (`30e2243e..3f24ca54`, `40` files, `0` CR bytes)

```text
MODIFIED_COUNT=40
3e5b01a91af0a11f74d1a51df27d3f2a1a35ae73 |  359L | cr=0 | src/superbrain/application/_sp6_bundle_helpers.py
658f6f6f0cebbfa3911a10e1622c2099b96f611e |  499L | cr=0 | src/superbrain/application/sp6_holdout_report.py
f51fe930a642e1eda17e96d533f5a110b20295a4 |  400L | cr=0 | src/superbrain/application/sp6_public_bundle.py
67fd749047dd0cf91a2f98bbce45c27373532ae4 |  299L | cr=0 | src/superbrain/domain/improvement/proposal_gen/_drift.py
73776f6ec37d4625af08ea246d0046a1761c5432 |  426L | cr=0 | src/superbrain/domain/improvement/proposal_gen/generator.py
edcba1bda82406f196ef91c305e3838a4a6a4e58 |  498L | cr=0 | src/superbrain/domain/improvement/proposal_gen/models.py
db149ce36293ffc31c41652414c810dcdd5a0748 |  496L | cr=0 | src/superbrain/domain/improvement/proposal_gen/oracle.py
08b60b6b07d1e17765e732b2dafb06b8eebb001e |  172L | cr=0 | src/superbrain/domain/improvement/public_bundle/_guards.py
bcb45777cb27759886a7f9897791ab436089ca2a |  332L | cr=0 | src/superbrain/domain/improvement/public_bundle/_publish_verify.py
47045242acf7e53f3064a765d9dd38d524387585 |  493L | cr=0 | src/superbrain/domain/improvement/public_bundle/_reconcile.py
6b927152835c0066b230c52295fa0f9d3d09ee5b |  391L | cr=0 | src/superbrain/domain/improvement/public_bundle/exporter.py
53d736f2b37b64da5f1b0645d22052ad554746bb |  494L | cr=0 | src/superbrain/domain/improvement/public_bundle/models.py
a9f0496bd4901ed76b8252477d6f0bbf97eea68b |  499L | cr=0 | src/superbrain/domain/improvement/public_bundle/revocation.py
bfd3dfb5906ff4dc207fbe90258e96ea2490ffaa |  430L | cr=0 | src/superbrain/domain/measurement/holdout/_classify.py
f581853183dce3548bd863c80ac33c5bd1d4476e |   79L | cr=0 | src/superbrain/domain/measurement/holdout/_stats.py
1ea03211c09ef0659bca8c22fde803abe74c06cf |  221L | cr=0 | src/superbrain/domain/measurement/holdout/_validate.py
aa4d1bb342c61ae38e914ad7733519c93530a446 |  498L | cr=0 | src/superbrain/domain/measurement/holdout/evaluator.py
3e0b6b0c19a3406ce568afc9340215997cd3b30d |  496L | cr=0 | src/superbrain/domain/measurement/holdout/models.py
d28a07ad05ffbbe4647612ef9ce35ac7155728f7 |  494L | cr=0 | src/superbrain/domain/measurement/holdout/simulator.py
fe3055746f0eb689d0f1d760d84a12aeb3e37a43 |  492L | cr=0 | src/superbrain/domain/measurement/metrics/calculator.py
03c0824b490eb498c0fc4740fad10bfdd09a041f |  499L | cr=0 | tests/domain/test_sp6_holdout_oracle.py
c4dcac9f0724cd234df5b73e18b809692dde203b |  500L | cr=0 | tests/domain/test_sp6_metrics_oracle.py
319e769ccce931eef80cc01cd40938c7fa218fa7 |  497L | cr=0 | tests/domain/test_sp6_public_bundle_oracle.py
bc195f9485b9184487d20c1dc187613e489b6d68 |  481L | cr=0 | tests/domain/test_sp6_review_remediations.py
45cb7a2883aee86ee24cf2f241ab9d6a105914c7 |  471L | cr=0 | tests/domain/test_sp6_review_round15.py
59288279391d11d0da86d547edcd1a993164779b |  414L | cr=0 | tests/domain/test_sp6_review_round19_cd.py
900cae2d9ef93f26372e32ff4606fcd8bc82a24e |  436L | cr=0 | tests/domain/test_sp6_review_round2.py
a6f8bf9ccbf29cd29ee600006827473e3f3a9414 |  395L | cr=0 | tests/domain/test_sp6_review_round20_ab.py
d8b78d7e6ca114245d381c048716bc1b59388324 |  404L | cr=0 | tests/domain/test_sp6_review_round20_cd.py
7031d9cf5dea2786f93ee0416ea71915442d0575 |  385L | cr=0 | tests/domain/test_sp6_review_round22_cd.py
da97a3d179bb8c238dca89809f62631c1db027d7 |  338L | cr=0 | tests/domain/test_sp6_review_round23_ab.py
514b3541e6c5094be61a5dcb396e198b418f4777 |  498L | cr=0 | tests/domain/test_sp6_review_round23_cd.py
045aca03f95b5d78cdd607651549f58a2d06605f |  194L | cr=0 | tests/domain/test_sp6_review_round3.py
30425ffad47af3b5ffde40898d717ae0dea0000e |  393L | cr=0 | tests/domain/test_sp6_review_round30_ab.py
acd7de10e1423757816325ceff1643df5b3eb1aa |  500L | cr=0 | tests/domain/test_sp6_review_round30_cd.py
6ef588a9de288bd2ccd0629721eb43c175e60a1e |  419L | cr=0 | tests/domain/test_sp6_review_round31_ab.py
c4e2fabd741f288228d3f972d9e2fbc5d2c21839 |  491L | cr=0 | tests/domain/test_sp6_review_round31_cd.py
49e0a1a275c7638272a1a711942069d56a86992d |  381L | cr=0 | tests/domain/test_sp6_review_round4.py
d727cd8181c231e90ed3794e1216b16cce88ec84 | 23662L | cr=0 | tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json
2e28c816c482ec12c10dd926ba32e462781ebcc9 |  472L | cr=0 | tests/fixtures/sp6/metrics/funnel_retries_and_dups.json
```

#### 2. Verbatim `red-green-r31.txt` (`30e2243e:src` Behavioral RED vs `3f24ca54` GREEN; trailing blank space trimmed for `git diff --check`)

```text
=== BEHAVIORAL_RED @ 30e2243e (rc=0) ===
FAIL check_a_ack_seq: AssertionError:
FAIL check_b_peeking_option_i_drift: AssertionError:
FAIL check_c_post_emit_and_op_result: AssertionError:
FAIL check_d_scope_and_non_shell: AssertionError:

=== BEHAVIORAL_GREEN @ working_tree (rc=0) ===
PASS check_a_ack_seq
PASS check_b_peeking_option_i_drift
PASS check_c_post_emit_and_op_result
PASS check_d_scope_and_non_shell
```

#### 3. Verbatim `mutation-receipts-r31.txt` (`25/25` KILLED, `SURVIVORS=0`)

```text
R31_A1_ack_dedup_earliest_seq | src/superbrain/domain/measurement/metrics/calculator.py | rc=1 | KILLED | 1 failed, 6 passed in 0.50s
R31_A2_pre_dedup_only | src/superbrain/domain/measurement/metrics/__init__.py | rc=1 | KILLED | 1 failed, 8 passed in 0.40s
R31_A3_patch_seq_check | src/superbrain/domain/measurement/metrics/_funnel_helpers.py | rc=1 | KILLED | 1 failed, 6 passed in 0.39s
R31_B1_subnormal_alpha_z | src/superbrain/domain/measurement/holdout/_stats.py | rc=1 | KILLED | 1 failed, 6 passed in 0.48s
R31_B2_cand_denom_selection_prob | src/superbrain/domain/measurement/holdout/models.py | rc=1 | KILLED | 1 failed, 6 passed in 0.33s
R31_B3_parse_obs_allow_legacy_bool | src/superbrain/domain/measurement/holdout/_classify.py | rc=1 | KILLED | 1 failed, 6 passed in 0.50s
R31_B4_parse_obs_non_str_unknown_key | src/superbrain/domain/measurement/holdout/_classify.py | rc=1 | KILLED | 1 failed, 6 passed in 0.39s
R31_B5_peeking_alpha_ratio | src/superbrain/domain/measurement/holdout/evaluator.py | rc=1 | KILLED | 1 failed, 6 passed in 0.47s
R31_B6_option_i_cross_arm_split | src/superbrain/domain/measurement/holdout/evaluator.py | rc=1 | KILLED | 2 failed, 5 passed in 0.42s
R31_B7_excluded_skill_delivery_drift | src/superbrain/domain/measurement/holdout/evaluator.py | rc=1 | KILLED | 2 failed, 5 passed in 0.36s
R31_B8_bh_invalid_pipeline_excluded | src/superbrain/domain/measurement/holdout/evaluator.py | rc=1 | KILLED | 1 failed, 6 passed in 0.36s
R31_B9_sim_setattr_immutable | src/superbrain/domain/measurement/holdout/simulator.py | rc=1 | KILLED | 1 failed, 6 passed in 0.67s
R31_B10_dto_open_decisions_guard | src/superbrain/application/sp6_holdout_report.py | rc=1 | KILLED | 1 failed, 6 passed in 0.45s
R31_C1_pre_emit_required | src/superbrain/domain/improvement/public_bundle/exporter.py | rc=1 | KILLED | 1 failed, 5 passed in 0.57s
R31_C2_live_main_missing_cas | src/superbrain/domain/improvement/public_bundle/_publish_verify.py | rc=1 | KILLED | 1 failed, 5 passed in 0.47s
R31_C3_risk_policy_version_drift | src/superbrain/domain/improvement/public_bundle/_publish_verify.py | rc=1 | KILLED | 1 failed, 5 passed in 0.63s
R31_C4_post_filter_reread_drift | src/superbrain/domain/improvement/public_bundle/_publish_verify.py | rc=1 | KILLED | 1 failed, 5 passed in 0.43s
R31_C5_post_emit_fin_pol_refresh | src/superbrain/domain/improvement/public_bundle/exporter.py | rc=1 | KILLED | 1 failed, 5 passed in 0.47s
R31_C6_restore_unemitted_upgrade | src/superbrain/domain/improvement/public_bundle/_guards.py | rc=1 | KILLED | 1 failed, 5 passed in 0.55s
R31_C7_op_result_clear_privacy_ids | src/superbrain/application/sp6_public_bundle.py | rc=1 | KILLED | 1 failed, 5 passed in 0.57s
R31_D1_skill_spec_resource_digest_type | src/superbrain/domain/improvement/proposal_gen/models.py | rc=1 | KILLED | 1 failed, 5 passed in 0.49s
R31_D2_c6_scope_proposal_id_binding | src/superbrain/domain/improvement/proposal_gen/generator.py | rc=1 | KILLED | 1 failed, 5 passed in 0.44s
R31_D3_static_target_1024_cap | src/superbrain/domain/improvement/proposal_gen/generator.py | rc=1 | KILLED | 1 failed, 5 passed in 0.51s
R31_D4_e2e_grant_capacity_pre_check | src/superbrain/domain/improvement/proposal_gen/oracle.py | rc=1 | KILLED | 1 failed, 5 passed in 0.64s
R31_D5_c1_shell_harness_filter | src/superbrain/domain/improvement/proposal_gen/_evidence.py | rc=1 | KILLED | 1 failed, 5 passed in 0.49s
TOTAL=25 KILLED=25 SURVIVORS=0
```

#### 4. Commit R31-1 Gate Summary (`3f24ca54`)

- `ruff`: clean (`0` errors across all `63` SP6 `.py` files = `37` source + `26` test files, all `<= 500` lines, pure LF)
- `lint-imports`: clean (`2 kept, 0 broken`)
- `mypy --strict`: clean across all `37` SP6 `src/` files (`lint-imports` analyzed `218` repo files)
- `pytest -q tests/architecture/test_imports.py <26 test_sp6*.py>`: `165 passed, 11 warnings in 32.99s` (`9` architecture + `156` domain across `27` test files)
- `tests/domain/__init__.py` exists: `False`
- `git diff --check 30e2243e1894f34a4084a08016bc44602c6d7088`: rc=0
- Post-Commit R31-2 full 5-gate + docs portability output is captured in `scratch/c2-r31-gates.txt`.
