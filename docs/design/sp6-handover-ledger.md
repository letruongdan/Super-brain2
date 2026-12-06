# SP6 Handover Ledger: Integrated Oracles, Open Policy Decisions & M3 Bridge

**Lifecycle Status:** `fixture green` / `reviewed draft` (synthetic fixture oracles, architecture contracts, strict typing, and lint checks pass across all 4 integrated SP6 streams on `sp6_parallel_work`; **explicitly NOT Milestone M3 completion, NOT real-host execution, and NOT production storage/CLI integration** per [system design §17.5](../superpowers/specs/2026-10-30-super-brain2-system-design.md#175-quy-tắc-tuyên-bố)).

---

## 1. Pinned Baseline, Merge Provenance & File Inventory

### 1.1 Spec & Baseline Pin

- **`spec_path`:** `docs/superpowers/specs/2026-10-30-super-brain2-system-design.md` ([spec rev 22](../superpowers/specs/2026-10-30-super-brain2-system-design.md))
- **`spec_sha256`:** `46DC446FC0B7427EA2E14751AB10340E2A872400EE1F82753276CB12091DD344`
- **`base_commit`:** `ea38307d415a539d7c2194e62f6ecb25585cb760` (`sp6_parallel_work`)
- **Plan Sources (repo-relative identifiers):** `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md`, `docs/superpowers/plans/2026-12-06-sp6-parallel-work.md` (committed outside this `sp6_parallel_work` base snapshot; no broken hyperlinks added).

### 1.2 Stream Merge Provenance

| Stream | Role | Source Branch | Verified Source Commit | Merge Commit on `sp6_parallel_work` | Owned Files | Python Line Range | Pytest Cases (Standalone / Paired w/ Arch) |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| **A** | Metrics & Report Oracle | `swarm-metrics-oracle-62163427` | `6e2b69ed106de9da06e0b1612af49d2edef4a2fd` | `53092056569862ca28c7dc09a62861f5f3a1f6ff` | 11 *(1 shared w/ B)* | `1..498` | `11` (`20` w/ `test_imports.py`) |
| **B** | Holdout Design & Simulator Oracle | `swarm-holdout-sim-184f63fe` | `d2d930126997d9fe71e5793fdaec0091c86b5436` | `630b4241b975441eef64635da5d0dbb4d53f8584` | 11 *(1 shared w/ A)* | `1..500` | `10` (`19` w/ `test_imports.py`); 15 fixture scenarios |
| **C** | Public Skill Bundle & Revocation Oracle | `swarm-public-bundle-df54f10a` | `5ba7a7c044075560a2565d36dfe25e5bdd223a32` | `bae6b9c312e2f72c5d2ef30b9011dba1bd4e47cb` | 10 *(1 shared w/ D)* | `1..500` | `6` (`15` w/ `test_imports.py`); 27 rights cases + 7 Case 104 scenarios |
| **D** | Auto-Generated `ChangeProposal` Oracle | `swarm-proposal-oracle-dd38b44b` | `63c41ac31cd7b3ea6ad1fc41c490c51300f567a2` | `9f5d8051e3831cfaae490d6fb94f83918eae2665` | 11 *(1 shared w/ C)* | `1..500` | `4` (`13` w/ `test_imports.py`); 12 matrix rows + 61 fixture cases |
| **Integrator + Round-1..18 Fix** | Cross-stream merge, ledger & Round-1..18 remediations | `sp6_parallel_work` | `037bdcb3` *(Round-18 Code+Tests)* | *(docs commit)* | 34 added (`6` helpers, `9` tests, `18` fix-notes, `1` ledger) | `1..500` | Integrated suite: **`94 passed`** (`9` arch + `85` domain) |

### 1.3 Integrated File & Line-Count Verification

Across Streams A–D plus Round-1..Round-18 remediations, `75` distinct files exist on `sp6_parallel_work`: `40` Python files (`25` original + `6` extracted helpers `_leak_scan.py`, `_sp6_bundle_privacy.py`, `_reconcile.py`, `_evidence.py`, `_classify.py`, `_validate.py` + `9` remediation suites), `12` JSON fixtures, `4` stream design docs, [`docs/design/sp6-handover-ledger.md`](sp6-handover-ledger.md), and `18` review fix-note docs ([`2026-12-06-sp6-round1-fix-notes.md`](../reviews/2026-12-06-sp6-round1-fix-notes.md), [`2026-12-06-sp6-round2-fix-notes.md`](../reviews/2026-12-06-sp6-round2-fix-notes.md), [`2026-12-06-sp6-round3-fix-notes.md`](../reviews/2026-12-06-sp6-round3-fix-notes.md), [`2026-12-06-sp6-round4-fix-notes.md`](../reviews/2026-12-06-sp6-round4-fix-notes.md), [`2026-12-06-sp6-round5-fix-notes.md`](../reviews/2026-12-06-sp6-round5-fix-notes.md), [`2026-12-06-sp6-round6-fix-notes.md`](../reviews/2026-12-06-sp6-round6-fix-notes.md), [`2026-12-06-sp6-round7-fix-notes.md`](../reviews/2026-12-06-sp6-round7-fix-notes.md), [`2026-12-06-sp6-round8-fix-notes.md`](../reviews/2026-12-06-sp6-round8-fix-notes.md), [`2026-12-06-sp6-round9-fix-notes.md`](../reviews/2026-12-06-sp6-round9-fix-notes.md), [`2026-12-06-sp6-round10-fix-notes.md`](../reviews/2026-12-06-sp6-round10-fix-notes.md), [`2026-12-06-sp6-round11-fix-notes.md`](../reviews/2026-12-06-sp6-round11-fix-notes.md), [`2026-12-06-sp6-round12-fix-notes.md`](../reviews/2026-12-06-sp6-round12-fix-notes.md), [`2026-12-06-sp6-round13-fix-notes.md`](../reviews/2026-12-06-sp6-round13-fix-notes.md), [`2026-12-06-sp6-round14-fix-notes.md`](../reviews/2026-12-06-sp6-round14-fix-notes.md), [`2026-12-06-sp6-round15-fix-notes.md`](../reviews/2026-12-06-sp6-round15-fix-notes.md), [`2026-12-06-sp6-round16-fix-notes.md`](../reviews/2026-12-06-sp6-round16-fix-notes.md), [`2026-12-06-sp6-round17-fix-notes.md`](../reviews/2026-12-06-sp6-round17-fix-notes.md), [`2026-12-06-sp6-round18-fix-notes.md`](../reviews/2026-12-06-sp6-round18-fix-notes.md)). All `40` Python files satisfy the `<= 500` line limit (gate warns `> 600`), `tests/domain/__init__.py` does not exist, `src/superbrain/cli/` is untouched, and both shared package markers are exact 1-line docstrings:

- [`src/superbrain/domain/measurement/__init__.py`](../../src/superbrain/domain/measurement/__init__.py) — `1` line (`50` bytes): `"""SP6 measurement domain package (spec §12)."""`
- [`src/superbrain/domain/improvement/__init__.py`](../../src/superbrain/domain/improvement/__init__.py) — `1` line (`57` bytes): `"""SP6 improvement domain package (spec §§8.7, 11)."""`

| Stream | Domain / Application / Test / Doc / Fixture File | Lines / Items |
| --- | --- | --- |
| **A** | [`src/superbrain/domain/measurement/metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py) | 397 lines |
| **A** | [`src/superbrain/domain/measurement/metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py) | 496 lines |
| **A** | [`src/superbrain/domain/measurement/metrics/calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) | 500 lines |
| **A** | [`src/superbrain/application/sp6_report.py`](../../src/superbrain/application/sp6_report.py) | 498 lines |
| **A** | [`tests/domain/test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py) | 494 lines (11 tests) |
| **A** | [`docs/design/sp6-metrics-report-oracle.md`](sp6-metrics-report-oracle.md) | 833 lines |
| **A** | Fixtures: [`funnel_retries_and_dups.json`](../../tests/fixtures/sp6/metrics/funnel_retries_and_dups.json), [`local_file_pin_restore_epochs.json`](../../tests/fixtures/sp6/metrics/local_file_pin_restore_epochs.json), [`passive_missing_capture_flags.json`](../../tests/fixtures/sp6/metrics/passive_missing_capture_flags.json), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json) | 4 fixtures |
| **B** | [`src/superbrain/domain/measurement/holdout/__init__.py`](../../src/superbrain/domain/measurement/holdout/__init__.py) | 99 lines |
| **B** | [`src/superbrain/domain/measurement/holdout/_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py) | 199 lines |
| **B** | [`src/superbrain/domain/measurement/holdout/_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py) | 68 lines |
| **B** | [`src/superbrain/domain/measurement/holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py) | 487 lines |
| **B** | [`src/superbrain/domain/measurement/holdout/simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py) | 497 lines |
| **B** | [`src/superbrain/domain/measurement/holdout/evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) | 484 lines |
| **B** | [`src/superbrain/application/sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py) | 479 lines |
| **B** | [`tests/domain/test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py) | 499 lines (10 tests) |
| **B** | [`docs/design/sp6-holdout-design.md`](sp6-holdout-design.md) | 118 lines |
| **B** | Fixtures: [`option_comparison_multi_lesson_multi_delivery.json`](../../tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json) (2 cases), [`causal_gates_positive_and_negative_twins.json`](../../tests/fixtures/sp6/holdout/causal_gates_positive_and_negative_twins.json) (9 cases), [`edge_invariants_restore_epoch_and_dedup.json`](../../tests/fixtures/sp6/holdout/edge_invariants_restore_epoch_and_dedup.json) (4 cases) | 3 fixtures (15 cases) |
| **C** | [`src/superbrain/domain/improvement/public_bundle/__init__.py`](../../src/superbrain/domain/improvement/public_bundle/__init__.py) | 155 lines |
| **C** | [`src/superbrain/domain/improvement/public_bundle/_leak_scan.py`](../../src/superbrain/domain/improvement/public_bundle/_leak_scan.py) | 203 lines |
| **C** | [`src/superbrain/domain/improvement/public_bundle/_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py) | 154 lines |
| **C** | [`src/superbrain/domain/improvement/public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py) | 496 lines |
| **C** | [`src/superbrain/domain/improvement/public_bundle/exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) | 497 lines |
| **C** | [`src/superbrain/domain/improvement/public_bundle/revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py) | 496 lines |
| **C** | [`src/superbrain/application/_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py) | 498 lines |
| **C** | [`src/superbrain/application/sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py) | 494 lines |
| **C** | [`tests/domain/test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py) | 491 lines (6 tests) |
| **C** | [`docs/design/sp6-public-bundle-revocation.md`](sp6-public-bundle-revocation.md) | 182 lines |
| **C** | Fixtures: [`manifest_and_rights_cases.json`](../../tests/fixtures/sp6/public_bundle/manifest_and_rights_cases.json) (27 cases, 16 resources), [`revocation_crash_restore_cases.json`](../../tests/fixtures/sp6/public_bundle/revocation_crash_restore_cases.json) (7 scenarios) | 2 fixtures |
| **D** | [`src/superbrain/domain/improvement/proposal_gen/__init__.py`](../../src/superbrain/domain/improvement/proposal_gen/__init__.py) | 91 lines |
| **D** | [`src/superbrain/domain/improvement/proposal_gen/_evidence.py`](../../src/superbrain/domain/improvement/proposal_gen/_evidence.py) | 130 lines |
| **D** | [`src/superbrain/domain/improvement/proposal_gen/models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py) | 487 lines |
| **D** | [`src/superbrain/domain/improvement/proposal_gen/generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py) | 416 lines |
| **D** | [`src/superbrain/domain/improvement/proposal_gen/oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py) | 500 lines |
| **D** | [`src/superbrain/application/sp6_proposals.py`](../../src/superbrain/application/sp6_proposals.py) | 414 lines |
| **D** | [`tests/domain/test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py) | 500 lines (4 tests) |
| **D** | [`docs/design/sp6-change-proposal-oracle.md`](sp6-change-proposal-oracle.md) | 111 lines |
| **D** | Fixtures: [`eligibility_matrix.json`](../../tests/fixtures/sp6/proposal_gen/eligibility_matrix.json) (12 rows), [`valid_and_evidence_cases.json`](../../tests/fixtures/sp6/proposal_gen/valid_and_evidence_cases.json) (36 cases), [`drift_and_q25_cases.json`](../../tests/fixtures/sp6/proposal_gen/drift_and_q25_cases.json) (25 cases) | 3 fixtures (61 cases) |
| **All** | [`tests/domain/test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py) | 457 lines (7 regression suites) |
| **All** | [`tests/domain/test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py) | 420 lines (5 Round-2 suites) |
| **All** | [`tests/domain/test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py) | 187 lines (4 Round-3 suites) |
| **All** | [`tests/domain/test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py) | 357 lines (4 Round-4..6 suites) |
| **All** | [`tests/domain/test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py) | 498 lines (8 Round-7..10 suites) |
| **All** | [`tests/domain/test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py) | 310 lines (4 Round-11..14 suites) |
| **All** | [`tests/domain/test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py) | 432 lines (9 Round-15 regression suites) |
| **All** | [`tests/domain/test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py) | 499 lines (11 Round-16/17 regression suites) |
| **All** | [`tests/domain/test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py) | 163 lines (2 Round-18 regression suites) |
| **All** | [`docs/reviews/2026-12-06-sp6-round1-fix-notes.md`](../reviews/2026-12-06-sp6-round1-fix-notes.md) | Round-1 3-part fix notes (`P1-1..P1-4`, `P2-1..P2-3`) |
| **All** | [`docs/reviews/2026-12-06-sp6-round2-fix-notes.md`](../reviews/2026-12-06-sp6-round2-fix-notes.md) | Round-2 3-part fix notes (`R2-1..R2-5`) |
| **All** | [`docs/reviews/2026-12-06-sp6-round3-fix-notes.md`](../reviews/2026-12-06-sp6-round3-fix-notes.md) | Round-3 3-part fix notes (`P1-1`, `P1-2`, `P2-1`, `P2-2`) |
| **All** | [`docs/reviews/2026-12-06-sp6-round4-fix-notes.md`](../reviews/2026-12-06-sp6-round4-fix-notes.md) | Round-4 3-part fix notes (`P1`, `P2`) |
| **All** | [`docs/reviews/2026-12-06-sp6-round5-fix-notes.md`](../reviews/2026-12-06-sp6-round5-fix-notes.md) | Round-5 3-part fix notes (`P1`, `P2` + Oracle Update Ledger) |
| **All** | [`docs/reviews/2026-12-06-sp6-round6-fix-notes.md`](../reviews/2026-12-06-sp6-round6-fix-notes.md) | Round-6 3-part fix notes (`P1`, `P2(a)` surrogates, `P2(b)` extensions) |
| **All** | [`docs/reviews/2026-12-06-sp6-round7-fix-notes.md`](../reviews/2026-12-06-sp6-round7-fix-notes.md) | Round-7 3-part fix notes (Findings `1..4`: dot-peel parity, `O(N)` zero fail-open, full surrogate closure, `/./` dest) |
| **All** | [`docs/reviews/2026-12-06-sp6-round8-fix-notes.md`](../reviews/2026-12-06-sp6-round8-fix-notes.md) | Round-8 3-part fix notes (Findings `1..5`: cursor trigger scan, SP1 `O(N)` regexes, `norm_segs` blocked match, trailing `/*`, `validate_json` parity) |
| **All** | [`docs/reviews/2026-12-06-sp6-round9-fix-notes.md`](../reviews/2026-12-06-sp6-round9-fix-notes.md) | Round-9 3-part fix notes (Findings `1..3`: Unicode `(?i)` regex dispatch, linear `_build_eyj_spans`, `holdout`/`proposal_gen` `validate_json`) |
| **All** | [`docs/reviews/2026-12-06-sp6-round10-fix-notes.md`](../reviews/2026-12-06-sp6-round10-fix-notes.md) | Round-10 3-part fix notes (Findings `1..2`: `O(N)` `eyJ`/JWT across `_leak_scan.py` & `_sp6_bundle_privacy.py`, unmutated blocked-path/entropy isolation) |
| **All** | [`docs/reviews/2026-12-06-sp6-round11-fix-notes.md`](../reviews/2026-12-06-sp6-round11-fix-notes.md) | Round-11 3-part fix notes (Findings `1..2`: Unicode-safe `_leak_scan` prefilters for `1 MiB` stability & recursive `_mask_eyj_tree` / `manual_submission=False` SP1 parity) |
| **All** | [`docs/reviews/2026-12-06-sp6-round12-fix-notes.md`](../reviews/2026-12-06-sp6-round12-fix-notes.md) | Round-12 3-part fix notes (Finding `1`: colliding `"eyJ"`/`"eyK"` SP1 `_Run._input_bytes <= MAX_TOTAL_BYTES` enforcement) |
| **All** | [`docs/reviews/2026-12-06-sp6-round13-fix-notes.md`](../reviews/2026-12-06-sp6-round13-fix-notes.md) | Round-13 3-part fix notes (Finding `1`: per-entry `{mk: mv}` isolation eliminating `+2` list `_NODE_OVERHEAD` on multi-colliding keys; coverage note superseded by Round-14) |
| **All** | [`docs/reviews/2026-12-06-sp6-round14-fix-notes.md`](../reviews/2026-12-06-sp6-round14-fix-notes.md) | Round-14 3-part fix notes (Finding `1`: colliding-entry cap oracle strengthened in `test_sp6_review_round11.py`; see Round-15 for `d_esc` & snapshot pin clarifications) |
| **All** | [`docs/reviews/2026-12-06-sp6-round15-fix-notes.md`](../reviews/2026-12-06-sp6-round15-fix-notes.md) | Round-15 (Codex CLI) 3-part fix notes closing all `13` unique defect topics (`CD-P1-1..P2-2`, `AB-P1-1..P2-5`) with per-finding 11-lens tables and `8fa25533` receipts |
| **All** | [`docs/reviews/2026-12-06-sp6-round16-fix-notes.md`](../reviews/2026-12-06-sp6-round16-fix-notes.md) | Round-16 3-part fix notes closing all Round-16 Codex `[AB]` (`AB-R16-P1-1..P1-4`, `AB-R16-P2-1..P2-5`) and Subagent (`Subagent-R16-P2-1..P2-2`) findings with per-finding 11-lens tables and `11f12d82` receipts |
| **All** | [`docs/reviews/2026-12-06-sp6-round17-fix-notes.md`](../reviews/2026-12-06-sp6-round17-fix-notes.md) | Round-17 3-part fix notes closing all Round-17 Subagent `P2` findings (`R17-P2-1..3`, `R17-Doc-Nuance`) with per-finding 11-lens tables and `a1b96260` receipts |
| **All** | [`docs/reviews/2026-12-06-sp6-round18-fix-notes.md`](../reviews/2026-12-06-sp6-round18-fix-notes.md) | Round-18 3-part fix notes closing Round-18 Subagent `P2` findings (`R18-P2-1`, `R18-P2-2`) with per-finding 11-lens tables and `037bdcb3` receipts |

---

## 2. Consolidated Open Policy Decisions Table (Project Owner Sign-Off)

Field-level parity across Streams A–D (distinguishing fixture-level checks, per-case checks, and stream schemas):
- **Stream A (`A-P1..A-P6`):** `decision_id` and `status` (`locked_default`) match verbatim between `DEFAULT_OPEN_POLICY_DECISIONS` DTOs and [`sp6-metrics-report-oracle.md`](sp6-metrics-report-oracle.md) §7, and `test_sp6_metrics_oracle.py` verifies per-fixture `decision_id` sets; Stream A fixtures store `decision_id` and normalized `policy` text without a `status` field.
- **Stream B (`D-H1..D-H10`):** `decision_id` and `status` match verbatim across DTOs, [`sp6-holdout-design.md`](sp6-holdout-design.md) §3, and fixture-level `open_policy_decisions` lists (`test_sp6_holdout_oracle.py`), AND exact per-case `open_policy_decisions` ID sets across all `15` cases match [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py).
- **Stream C (`O1`, `O6`, `SP6-*`):** `decision_id` and `status` match verbatim across `DEFAULT_OPEN_POLICY_DECISIONS` DTOs, [`sp6-public-bundle-revocation.md`](sp6-public-bundle-revocation.md) §7.2, and both Stream C JSON fixtures (while `blocking_for_real_api` is stored as JSON/DTO `bool` and formatted in §7.2 as `Yes` / `No (confirm)` / `No (packaging)`), and `test_sp6_public_bundle_oracle.py` automates fixture-level `decision_id` set parity plus non-empty per-case `open_policy_decisions` (not `status` equality or exact per-case ID sets).
- **Stream D (`DEC-SP6-P01..P06`):** `decision_id` and `deadline` match across `OPEN_POLICY_DECISIONS` DTOs, [`sp6-change-proposal-oracle.md`](sp6-change-proposal-oracle.md) §4, and `eligibility_matrix.json` (while DTO/JSON/matrix `title` aligns semantically with §4 summarized `Decision` prose rather than verbatim string equality), and `test_sp6_proposal_oracle.py` checks doc/matrix `decision_id` presence plus typed non-empty per-case `open_decision_ids`; Stream D DTOs, fixtures, and §2.4 below use `deadline` rather than a `status` field.

### 2.1 Stream B Holdout Decisions (`D-H1..D-H10`, §12.2 & §19) & §12.2 Option (i) vs Option (ii)

In `tests/fixtures/sp6/holdout/option_comparison_multi_lesson_multi_delivery.json` (`seed=20261206`, `holdout_probability=0.30`, `11` total requests = `10` work Deliveries [`9` unique + `1` retry] + `1` `discover` call):
- **Option (i) `top_rank_deterministic`:** `8` randomized assignments (`6` show / `2` holdout), `7` distinct tasks, `1` distinct lesson, `max_holdouts_per_task = 1`, `tasks_with_multiple_holdouts = 0`.
- **Option (i) `uniform_eligible`:** `8` randomized assignments (`5` show / `3` holdout), `7` distinct tasks, `3` distinct lessons, `max_holdouts_per_task = 1`, `tasks_with_multiple_holdouts = 0`.
- **Option (ii) `independent_per_lesson`:** `34` randomized assignments (`24` show / `10` holdout), `7` distinct tasks, `4` distinct lessons, `max_holdouts_per_task = 3`, `tasks_with_multiple_holdouts = 3`.

| Decision ID | Stream | DTO `topic` / Doc Title | Status | Default / Recommendation / Options | Spec Ref |
| --- | --- | --- | --- | --- | --- |
| `D-H1` | B | `section_12_2_option_i_vs_option_ii` *(§12.2 Option (i) vs Option (ii) & focal selection rule)* | `open_owner_signoff` | `Use Option (i) max-1 focal lesson per task to prevent multi-lesson interference.` (Doc recommends `option_i_focal_per_task` with `uniform_eligible` or documented propensity weights vs `option_ii_independent_per_lesson`.) | `§12.2, §19` |
| `D-H2` | B | `skill_holdout_policy` *(Skill (`c6`) holdout policy (rev 17 §12.2))* | `open_owner_signoff` | `Keep c6 skills excluded from holdout in SP6 Phase 1 per rev 17.` (`skill_holdout_enabled = False`; `True` fails closed). | `§12.2, §19` |
| `D-H3` | B | `focal_lesson_invalidated_mid_task` *(Focal lesson invalidated before Delivery 2 of same task)* | `recommended_pending_signoff` | `Withhold invalidated focal item on Delivery 2; never reassign a second focal lesson mid-task.` | `§12.2, §19` |
| `D-H4` | B | `outcome_window_hours` *(Outcome window & late outcome cutoff)* | `recommended_pending_signoff` | `Pin 168h (7-day) outcome window from initial work Delivery; open/late outcomes remain unknown.` | `§12.2, §19` |
| `D-H5` | B | `cross_task_carryover_washout` *(Cross-task carryover washout vs gate)* | `recommended_pending_signoff` | `Track checkout cooldown/lineage carryover via carryover_cooldown_tasks; fail causal gate > 5%.` | `§12.2, §19` |
| `D-H6` | B | `causal_quality_gate_thresholds` *(Causal quality-gate thresholds)* | `recommended_pending_signoff` | `Require n>=30/arm, SRM p>=0.001, missing<=0.20, diff_miss<=0.10, read_ack>=0.50, carryover<=0.05.` (+ `leakage = 0.0`). | `§12.2, §12.3, §19` |
| `D-H7` | B | `primary_metric_success_vs_composite` *(Primary metric: pure success vs composite no-repeat-error)* | `open_owner_signoff` | `Pin binary task_success_rate primary ITT with repeat_error and user_correction secondary diagnostics.` | `§12.1, §12.2, §19` |
| `D-H8` | B | `multiplicity_and_peeking_governance` *(Multiplicity & peeking governance)* | `recommended_pending_signoff` | `Apply Benjamini-Hochberg FDR across K batch lessons (alpha=0.05) and disallow uncorrected peeking.` | `§12.2, §19` |
| `D-H9` | B | `dormant_demotion_rule` *(`dormant` auto-demotion vs owner confirmation)* | `open_owner_signoff` | `Demote to dormant only when all quality gates pass, adjusted p<=0.05, and 95% CI upper bound < 0.` (Confirm whether `dormant` transition auto-posts notice or requires manual owner sign-off.) | `§8.4, §12.2, §19` |
| `D-H10` | B | `q7_single_user_vs_multi_user_unlock` *(Q7 `single_user` vs `multi_user` unlock)* | `spec_pinned` | `Defer causal claims (tương quan only) in single_user mode; unlock nhân quả only in multi_user mode.` | `§12.2, §19` |

### 2.2 Stream A Metrics Defaults (`A-P1..A-P6`, `sp6_report.py` & `sp6-metrics-report-oracle.md` §7)

| Decision ID | Stream | Topic | Status | Default Policy Implemented |
| --- | --- | --- | --- | --- |
| `A-P1` | A | `Funnel unit & discover exclusion` | `locked_default` | `Deduplicate deliveries by (delivery_id, skill_ref) alongside task_id; exclude mode=discover.` |
| `A-P2` | A | `Local-file digest attribution` | `locked_default` | `Local files matching SHA-256 without MCP Delivery count only in unattributed_local_digest_match_count.` |
| `A-P3` | A | `Missing outcomes & disabled capture` | `locked_default` | `Missing outcomes stay unknown; automatic_capture=false yields status=unavailable, never 0.` |
| `A-P4` | A | `Jev cost split & price-drift tolerance` | `locked_default` | `Split known, unknown, unreconciled_reservation; default drift ratio 0.05 vs pinned price.` |
| `A-P5` | A | `Claim labeling threshold` | `locked_default` | `Passive/funnel/skill-loop/trends stay 'tương quan'; 'nhân quả' requires multi_user, gates, and n>=30 per arm.` |
| `A-P6` | A | `Trend windowing & cross-harness warning` | `locked_default` | `Sort period_id buckets; warn when capture_tier or capture_gaps differ across harnesses.` |

### 2.3 Stream C Public Bundle Decisions (`O1`, `O6`, `SP6-*`, `sp6_public_bundle.py` & `sp6-public-bundle-revocation.md` §7.2)

| Decision ID | Stream | Status | Blocking Real API? | Summary |
| --- | --- | --- | --- | --- |
| `O1` | C | `open_before_first_github_public_release` | `True` | `Project and public bundle license must be approved by owner before release.` (`UNRESOLVED` blocks staging; fixtures also test `FIXTURE_PROVISIONAL` `Apache-2.0`). |
| `O6` | C | `open_until_sp5_local_skill_import` | `True` | `Local skill licenses (~70) stay unverified until SP5; unverified blocks export.` |
| `SP6-PUBLIC-EGRESS-FLAG` | C | `provisional_fail_closed` | `False` | `Checks provider_egress (§14.2) and public_export_allowed; confirm 6th flag.` |
| `SP6-REVOCATION-GRANULARITY` | C | `provisional_dual_key` | `False` | `Supports skill_id, immutable SkillRef, and component digest revocation.` |
| `SP6-BUNDLE-WIRE-PACKAGING` | C | `provisional_canonical_json_archive` | `False` | `Domain emits JSON archive; release transport wraps archive+sig.` |

### 2.4 Stream D §19 Auto-Generated Proposal Decisions (`DEC-SP6-P01..DEC-SP6-P06`, `proposal_gen/oracle.py` & `sp6-change-proposal-oracle.md` §4)

| Decision ID | Stream | Exact Title | Deadline | Default in Oracle | Options |
| --- | --- | --- | --- | --- | --- |
| `DEC-SP6-P01` | D | `Minimum independent observations for auto-generated proposals` | `SP6 (§19)` | `2 independent (task_id, session_ref, proof_digest) proofs` | `2 independent proofs`; `2 for c1/c4, 3 for c2/c5/c7/c8`; `Configurable per repo` |
| `DEC-SP6-P02` | D | `User-confirmed receipts for c1/c4 preference rules without tool_observed` | `SP6 (§8.2, §19)` | `Allowed only for ClaimType.PREFERENCE on c1/c4; never technical or c2/c5/c7/c8` | `Allow user_confirmed for c1/c4 preference`; `Require tool_observed for all proposals` |
| `DEC-SP6-P03` | D | `Repo policy flag drift invalidation scope on pending proposals` | `SP6 (§14.2, §19)` | `Any change to repo_flags or post_session_review invalidates pending proposals` | `Invalidate on any repo flag drift`; `Invalidate only on lineage/signal-linked flags` |
| `DEC-SP6-P04` | D | `Pending auto-generated proposal TTL and deduplication key` | `SP6 (§19)` | `No auto-expiry during generation; deduplicate by (repo_id, component, target/slice)` | `Deduplicate per (repo_id, component, slice_id) with 14d TTL`; `Keep latest draft only` |
| `DEC-SP6-P05` | D | `Layer-2 terminal eligibility when active harness set is empty or mixed` | `SP6 (§11.3, §19)` | `Require >=1 shell harness and ALL shell harnesses in Layer2State.VERIFIED` | `All shell harnesses VERIFIED (>=1)`; `All registered harnesses VERIFIED` |
| `DEC-SP6-P06` | D | `Auto-generation daily cap and review queue priority vs post-session review` | `SP6 (§8.7, §8.10, §19)` | `Prioritize reused-skill / high-evidence items ahead of cold drafts` | `Shared daily budget with post-session review`; `Separate proposal generation quota` |

---

## 3. SP3 / SP4 / SP5 Integration Contract Checklist & Dashboard Boundary

### 3.1 Already-Wired Kernel Contracts on `sp6_parallel_work` (`main`)

- `core/kernel.py`: `SelectorPath`, `ResourceDigest`, `InvocationState`, `require_opaque_id`, `require_sha256_digest`, `require_decimal`.
- `core/_kernel_workspace.py`: `RepoFlags`, `FilterPolicy`, `SafePayload`, `require_canonical_timestamp`.
- `core/_kernel_approval.py`: `ApprovalAction`, `ApprovalChannel`, `AssuranceLevel`, `Layer2State`, `RiskLevel`, `ApprovalMessage`, `RecoveryScope`, `SIGNER_CHANNELS`, `RISK_POLICY_VERSION`, `assurance_for`, `required_channels`.
- `core/_kernel_base.py`: `LineageRef`, `LineageSet`.
- `core/proposals.py`: `ChangeProposal`, `ManagedFormat`, `ProposalStatus`, `assert_not_skill_or_internal_target` (Q25 ban), `normalize_proposal_rel_path`.
- `core/canonical.py`: `canonical_json`, `digest_bytes`, `validate_json`.
- `application/privacy.py` (`PrivacyFilter`, `filter_policy_for`), `application/_reservation.py` (`ReservationTable`), `application/doctor.py` (`DoctorReport`, `format_doctor_text`), `ports/os.py` (`DurabilityTier`, `DurabilityReport`).

### 3.2 Sibling-Branch Contracts Verified for Post-Merge Wiring

1. **SP3 Usage, Continuity & Provenance (`sp3_skill_loop` branch):**
   - **Verified DTOs:**
     - `sp3_skill_loop:src/superbrain/core/skills.py`: `SkillRef`, `SkillRefWire`, `SkillResourceInput`, `SkillDraft`, `SkillPatch`, `SkillPinTarget`, `SkillPinClear`, `SkillStoredResult`, `SkillPendingResult`, `SkillPinResult`, `SkillNotStoredPolicyResult` (plus `domain/skills/model.py`: `SkillPinChange`, `SkillSubmissionResult`).
     - `sp3_skill_loop:src/superbrain/ports/continuity.py`: `ExposureEvidence` (`sent_to_recipient`, `local_only`, `unknown`), `RecipientProfile`, `SessionRecord`, `SessionSegmentRecord`, `ObservedSummary`, `ErrorSignatureSignal`, `TestRunSignal`, `TaskHandoffRecord`, `ContinuityEventRow`.
     - `sp3_skill_loop:src/superbrain/ports/capture.py`: `CaptureEventRecord`, `ProducerCaptureGap`, `CaptureBatchAck`.
   - **Checklist:**
     - [ ] Bind `prepare_task(mode="work")` -> `SkillDeliveryRecord`, `get_artifact` `ServedReceipt` -> `SkillSendReceiptRecord`, `ArtifactReadAck` -> `SkillReadAckRecord`, and host file-digest observations -> `ObservedSkillUseRecord` (`local_only_without_delivery` isolated from `observed`).
     - [ ] Persist Stream B's `HoldoutPolicyConfig.policy_version`, `seed`, `selection_probability`, `assignment_probability`, and 4-tuple `LessonRef(lesson_id, revision_epoch, revision, digest)` in `Delivery`, checking idempotency **before** assignment and mapping `ServedReceipt` + `ReadAck` into Stream B `ExposureEvidence` (`read_ack` vs `served_only` vs `unknown`).
     - [ ] Bind Stream C `SkillCandidate` / `MainStoreSkillSnapshot` and Stream D `SkillRevisionSpec` to authoritative SP3 4-tuple `SkillRef`s and live `RepoFlags`.

2. **SP4 Post-Session Review & Promotion (`sp4_review_promotion` & `swarm-provenance-builder-9dbcddfb`):**
   - **Verified DTOs:**
     - `sp4_review_promotion:src/superbrain/ports/skill_review.py`: `ReviewHostReceipt`, `ReviewRunResult`, `ReviewProfileState`, `ReviewProfileFingerprint`, `ReviewRunRequest`, `ReviewRunnerPort`.
     - `sp4_review_promotion:src/superbrain/application/review_session.py`: `ReviewSession`.
     - `swarm-provenance-builder-9dbcddfb:src/superbrain/domain/improvement/review_input.py`: `ReviewSourceKind`, `ReviewSendBranch`, `PreparedReviewJob`, `ReviewLiveContext`, `prepare_review_job`, `recheck_before_send`, `execute_prepared_review`.
   - **Checklist:**
     - [ ] **Merge-collision guard:** Both `swarm-provenance-builder-9dbcddfb` (SP4-2) and `sp6_parallel_work` (Streams C/D) define [`src/superbrain/domain/improvement/__init__.py`](../../src/superbrain/domain/improvement/__init__.py). Assign one merge owner to preserve `review_input`, `public_bundle`, and `proposal_gen` cleanly without circular imports.
     - [ ] Export `ReviewRunResult` / `ReviewSession` reservations into Stream A `JevInvocationRecord(invocation_kind="skill_review")`.
     - [ ] Route `post_session_review`-derived proposals into Stream D with `from_post_session_review=True` and enforce `DEC-SP6-P03` / `DEC-SP6-P06`.

3. **SP5 Standalone Lessons, `O6` License Inventory & Jev (`swarm-lesson-builder-6ff906cb`, `swarm-catalog-builder-b7ec7ce5`, `swarm-eval-builder-5e0fc9ef`):**
   - **Verified Lesson Lifecycle DTOs (`swarm-lesson-builder-6ff906cb`):** `ports/lessons.py` (`LessonState`, `LessonRecord`, `LessonProofRecord`, `LessonProvenance`, `LessonEgressPolicy`, `CommandObservation`, `LessonApprovalEvidence`), `domain/lessons/` (`verify_lesson_proof`, `verify_and_queue_conflict_check`, `run_conflict_review` -> `ConflictReviewResult`, `demote_to_dormant`, `revoke_lesson`, `merge_lessons`, `evaluate_lesson_egress`).
     - [ ] Map `LessonState.ACTIVE` (excluding `safety`/`security`/`data_loss`/`user_confirmed_*`/handoff) into Stream B holdout candidates; wire Stream B's symmetric causal harm outcome (`causal_harm_dormant_recommended`) to SP5 `demote_to_dormant` per owner sign-off `D-H9`.
     - [ ] Wire `c3-dynamic-lesson` in Stream D (`BYPASS_NO_PROPOSAL`) to SP5 `candidate -> verified -> conflict_check -> active`.
   - **Verified License Inventory DTOs (`swarm-catalog-builder-b7ec7ce5`):** `ports/catalog_import.py` (`CatalogKind`, `LicenseInfo`, `LicenseStatus`, `ProvenanceRecord`, `BundledResourceSpec`, `RightClassification`, `DecisionStatus`), `domain/catalog/__init__.py` (`InventoryEntry`, `CatalogInventoryReport`, `DecisionNeededEntry`, `DecisionsNeededReport`).
     - SP5-B scanned `448` agency-agent entries (all `cross_referenced_unverified` / `unknown_fail_closed` pending upstream `LICENSE` pinning) and `190` local skill entries (`MIT`: `65`, `Apache-2.0`: `58`, `unknown`: `53`, `Proprietary`: `10`, `Apache-2.0 / MIT (conflict)`: `3`, `CC-BY-NC-4.0`: `1`; `internal_import_right`: `123` `allowed`, `56` `unknown_fail_closed`, `11` `restricted`), yielding `13` pending `DecisionNeededEntry` groups (including `dec:local:unknown:9d32cb82` for `repo_local_skills:review-lens` on `O1`).
     - [ ] Implement an explicit adapter converting each `InventoryEntry` and `BundledResourceSpec` into Stream C's [`Sp5InventoryRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L223-L257) (`catalog_entry_id`, `resource_digest`, `source_kind`, `origin_verified`, `license_spdx`, `license_verified`, `redistribution_allowed`, `attribution`) -> `.to_distribution_entry()`, ensuring `unknown_fail_closed` / `restricted` / missing-license entries fail closed with `RIGHTS_UNVERIFIED` / `RIGHTS_DISALLOWED`.
   - **Verified Jev Accounting DTOs (`swarm-eval-builder-5e0fc9ef`):** `ports/selection_eval.py` (`JevInvocationAccountingRecord`, `JevPeriodAccountingSummary`, `JevPolicySnapshot`, `JevUsageReport`).
     - [ ] Map `JevInvocationAccountingRecord` into Stream A `JevInvocationRecord` (`known_cost`, `unknown_cost_reserved_exposure`, `unreconciled_reservation_amount`, and price-drift detection).

### 3.3 Typed `application/` JSON Layer Boundary for Future Read-Only Web Dashboard

- All 4 SP6 application modules ([`sp6_report.py`](../../src/superbrain/application/sp6_report.py), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), [`sp6_proposals.py`](../../src/superbrain/application/sp6_proposals.py)) return **frozen dataclasses** with `.to_dict()` and `.to_json() -> str` backed by [`canonical_json`](../../src/superbrain/core/canonical.py).
- `src/superbrain/cli/` remains untouched: future CLI commands (`brain report`, `brain holdout`, `brain export-public`, `brain proposals`) only format these application DTOs.
- **Dashboard Boundary (SP1–SP6 Plan Guideline):** The future read-only Web Dashboard consumes these `application/` JSON outputs over a dedicated read-only / `open_readonly` connection without write-lock contention and **strictly separated** from `review_web` (single-task, ephemeral Passkey/WebAuthn approval UI).

---

## 4. M3 Acceptance Bridge & Windows -> macOS/Linux Full-Gate Unlock Checklist

Aligned with [spec §15 (M3)](../superpowers/specs/2026-10-30-super-brain2-system-design.md#15-các-dự-án-con-và-thứ-tự), `docs/superpowers/plans/2026-11-10-super-brain2-parallel-development.md` (Dec 1, 2026 Windows internal milestone rules), and `docs/superpowers/plans/2026-12-06-sp6-parallel-work.md`:

### 4.1 M3 Real-Pipeline Acceptance Bridge (Pending SP3–SP6 Storage/CLI Wiring)

- [ ] **Real Windows Skill Reuse (`brain report`):** Execute live `prepare_task(mode="work") -> get_artifact (ServedReceipt) -> read_ack -> verified_host observation` across real repos/harnesses; verify `brain report` prints real skill reuse metrics labeled `"tương quan"` and keeps `served_only`, `explicit`, and unattributed local files isolated from `read_ack` and `observed`.
- [ ] **Standalone SP5 Lesson Verification & Cross-Harness Delivery:** Verify >= 1 standalone lesson via `tool_observed` proof, pass it through SP5 Conflict Review, and deliver it to another harness; log Jev offline comparison (`not_run` if Jev is disabled).
- [ ] **Missing Data, Durability & Cost Honesty:** Missing/partial/`unavailable` capture stays `unknown` (`null` means, never `0`) while `automatic_capture=false` and orphan-only slices with `0` observed tasks yield `status=unavailable` (`null` session/passive means); `DurabilityObservation` sets `power_loss_claim_allowed=True` only when `DoctorReport` confirms `power_loss_durable`; Jev cost preserves `Decimal` split across `known`, `unknown`, and `unreconciled_reservation`.
- [ ] **Holdout Causal Gate Discipline:** Emit `"nhân quả"` (and consider `dormant` demotion under `D-H9`, which additionally requires `adjusted_p <= 0.05` and `ci_95_high < 0`) **only** when `deployment_mode == multi_user`, `control_n >= 30`, `treatment_n >= 30`, and every quality gate (SRM `p >= 0.001`, missing `<= 0.20`, diff missingness `<= 0.10`, `read_ack >= 0.50`, leakage `0.0`, carryover `<= 0.05`, peeking clean) passes; BH FDR separates `causal_benefit_supported` / `causal_harm_dormant_recommended` (`adjusted_p <= 0.05` and CI strictly non-zero) from `causal_inconclusive_neutral` (`adjusted_p > 0.05` or 95% CI straddles 0, still permitted `"nhân quả"` once all quality gates pass).

### 4.2 Windows -> macOS/Linux Full-Gate Unlock Checklist (End of SP6)

- [ ] **Live Windows Dogfooding:** Super-brain2 MCP operates formally on Windows and is used to develop **Super-brain2 itself**.
- [ ] **`>= 3` Distinct Real Tasks & `>= 2` Distinct Skills:** Log at least `3` successful real-task reuses across `>= 3` distinct tasks in Super-brain2 using `>= 2` distinct skills (multiple attempts on the same task contribute at most `1` successful case).
- [ ] **Complete Attempt Accounting (Successes + Failures):** Record **every** reuse attempt—including failed, `served_only`, `no_longer_eligible`, and local-only non-MCP attempts—with `(task_id, skill_ref, ServedReceipt/ReadAck, observed tool/test outcome)`.
- [ ] **Unlock Decision:** Only after M3 real Usage/Conflict Review/cross-harness verification AND the `>= 3` tasks / `>= 2` skills Windows reuse log pass owner review, unlock the macOS/Linux CI matrix gates and process platform backlog findings.

---

## 5. Cross-Stream Lens #11 Parity Check & Integrated 11-Lens Summary

### 5.1 Cross-Stream Lens #11 Parity Findings (Audited Across Integrated Code, Docs & Fixtures)

| Check Area | Cross-Stream Parity Verification | Integration / Adapter Notes |
| --- | --- | --- |
| **Spec & Baseline Pins** | All 4 streams' domain constants, application DTO headers, design docs, and all 12 JSON fixtures pin identical full 3-pin values (`spec_path`, `spec_sha256`=`46DC446...DD344`, `base_commit`=`ea38307...cb760`). | **Exact match.** |
| **Portable Link Hygiene** | Audited all 4 stream docs + this ledger: zero `file:` URI links, zero drive-letter absolute paths, zero ephemeral worktree links, and all relative markdown links resolve to existing files in this repository. | **Exact match.** |
| **Open Policy Decisions** | All 27 policy decision IDs (`A-P1..A-P6`, `D-H1..D-H10`, `O1`/`O6`/`SP6-*`, `DEC-SP6-P01..P06`) match across DTOs and docs; automated fixture-level ID sets are asserted in Stream A (`decision_id`), Stream B (`decision_id` + `status`), Stream C (`decision_id`), and Stream D (`decision_id` in matrix + doc), while Stream B also enforces exact per-case `open_policy_decisions` set parity across all `15` cases (`test_sp6_review_round16.py`). | **Field-level scope:** Exact automated equality covers `decision_id` (`A–D` fixture-level, `B` per-case `15/15`), Stream A `status` (`locked_default` DTO vs §7 doc), and Stream B `status` (`D-H1..D-H10` DTO vs doc vs JSON). Stream C `status` (`O1`/`O6`/`SP6-*`) aligns across DTO/doc/JSON without automated `status` assertions; Stream D DTOs/fixtures/docs carry `deadline` rather than `status`, and Stream A `policy` + ledger summaries paraphrase prose. |
| **Stream A <-> Stream B Bridge** | Both use 4-tuple `(lesson_id, revision_epoch, revision, digest)`, `min_records_per_arm = 30`, explicit `multi_user` requirement, and exact `"tương quan"` / `"nhân quả"` labels. | **Adapter note:** Stream B sets `num_hypotheses_tested` to the count of BH-tested hypotheses with finite `raw_p_value`, preserves unrounded floats across BOTH domain `.to_dict()` (`IttEstimate`, `ExposureSubgroupStats`, `SupplementaryExposureAnalysis`, `SecondaryDiagnostics`) and application DTOs (`HoldoutIttSummaryDto`, `ExposureTierDto`, `HoldoutExposureSummaryDto`, `SecondaryDiagnosticsDto`) so boundary checks (`adjusted_p <= 0.05`, `1e-7` leakage) never suffer 6-decimal rounding collapse, and permits `"nhân quả"` whenever `deployment_mode == MULTI_USER`, complete `n >= 30/arm`, and all quality gates pass (`causal_benefit_supported` / `causal_harm_dormant_recommended` with `adjusted_p <= 0.05` vs `causal_inconclusive_neutral` with `adjusted_p > 0.05` or CI straddling 0). Stream A [`_compute_lessons`](../../src/superbrain/domain/measurement/metrics/__init__.py) emits `"nhân quả"` when `deployment_mode == "multi_user"`, `quality_gates_passed == True`, and `n >= 30/arm` with finite estimate/CI: adapters MUST pass `deployment_mode` from the holdout summary into `LessonBenefitInput(..., deployment_mode=...)`. |
| **Stream C <-> Stream D (`c6` Public Publish)** | Both Stream D row [`c6-dynamic-publish-public`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py) and Stream C [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) share `ApprovalAction.SKILL_PUBLISH`, `RiskLevel.HIGH`, `RecoveryScope.NONE`, and `SIGNER_CHANNELS` (`terminal` forbidden), **but enforce distinct subjects and acceptance contracts**. | **Adapter boundary note (not identical):** Stream D [`generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py) / [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py) binds `ApprovalMessage.subject_id` to `(skill.full_ref, sorted resource digests, skill_scope)`, checks Q25 `assert_not_skill_or_internal_target` and boolean `project_content_clean=True`, and emits `skill_head_updated=True` across dynamic branches. Stream C [`verify_pre_publish`](../../src/superbrain/domain/improvement/public_bundle/exporter.py) binds `subject_id` via `skill_publish_subject_id` to `(target_destination, manifest_digest, sorted source SkillRefs, sorted filtered ResourceDigests)`, verifies distribution rights/`O1`/revocations/`PrivacyFilter`+leak-scan and relative bundle paths (with NO `project_content_clean` field or Q25 target helper); any change to destination, manifest, filtered bytes, or revocations requires re-signing Stream C's approval. |
| **Application JSON Method Shape** | All 4 `sp6_*.py` modules expose `.to_dict() -> dict` and `.to_json() -> str` via `canonical_json`. | **Facade wrapper note:** `sp6_holdout_report` and `sp6_public_bundle` also expose `.to_json_bytes() -> bytes`, `sp6_proposals` exposes `.to_canonical_bytes() -> bytes`, and pin objects use `"pins"` (A), `"spec"` (B), top-level keys (C), or `"spec_pin"` (D). Normalize in the unified dashboard/CLI adapter. |
| **Exposure Vocabulary (SP2/SP3 vs SP6)** | SP2/SP3 `sp3_skill_loop:src/superbrain/ports/continuity.py` uses `ExposureEvidence` (`sent_to_recipient`, `local_only`, `unknown`). Stream A separates 5 funnel levels (`selected`, `served`, `read_ack`, `agent_claimed`, `observed`); Stream B uses `ExposureEvidence` (`read_ack`, `served_only`, `unknown`). | **Adapter rule:** Drive both Stream A funnel and Stream B `ExposureEvidence` solely from server `ServedReceipt` + `ArtifactReadAck` (never merging `served_only` with `read_ack`). |

### 5.2 Integrated 11-Lens Summary (`skills/review-lens/SKILL.md`)

| # | Canonical Lens | Status | Integrated Verification Across Streams A–D |
| --- | --- | --- | --- |
| 1 | **Crash between two durable steps** | `holds` | Stream A/B/D keep pure phase-separated or idempotent replayable evaluations (`generate`/`approve` write zero checkout files; retry dedup keys preserved); Stream C writes durable `MAYBE_EXPORTED` intent, advances sequence, burns nonce, and sets `lock.export_sequence_hwm` before `emit_fn`. |
| 2 | **Restore, rollback and migration rewind state** | `holds` | All streams key knowledge artifacts by restore-safe 4-tuples `(id, revision_epoch, revision, digest)`; Stream C unions live security markers (`used_nonces`, `quarantined_digests`, revocations, rights withdrawals), tracks `security_epoch_hwm`, latches `security_markers_unverified` across cold `live_policy=None` marker-loss restores (`security_markers_reverified=True` + recovered markers bound into `reconcile_subject_id`), advances `trust_generation`, and latches `reconciliation_required` across repeated restores; Stream D pins `trust_generation` + `restore_epoch`. |
| 3 | **Old binaries, old data, version fences** | `holds` | Stream A enforces `(spec_path, spec_sha256, base_commit) == (PINNED_SPEC_PATH, PINNED_SPEC_SHA256, PINNED_BASE_COMMIT)` (`UNSUPPORTED_VERSION`, `"spec pin mismatch"`) and defaults `LessonBenefitInput.deployment_mode="single_user"`; Stream B enforces single `policy_version` and `policy_mode` per evaluation cohort; Stream C enforces `POLICY_SCHEMA_VERSION`/`LOCK_SCHEMA_VERSION`/`EXPORT_INTENT_SCHEMA_VERSION`/manifest/archive versions + HWM fences; Stream D enforces `SUPPORTED_RISK_POLICY_VERSIONS`. |
| 4 | **Every path to the same invariant** | `holds` | `CaptureTier.UNAVAILABLE` isolated identically across passive/skill-loop/trends and shared `_is_nom_bound` + `work`/`discover` `redacted_by_task` + `redacted_by_delivery[obs.delivery_id]` parity enforced across nominations, receipts, claims, `local_only`/unnominated/cross-task observed uses, and `skill_patches` (A); Option (i) cap, exclusions, skills, `discover` context + `ACTIVE` gating, canonical `request_digest`, irreversible `INELIGIBLE_INACTIVE` deactivation + `audit_batch_delivery_consistency` (`delivery_id -> task_id` uniqueness, per-`(lesson_ref, delivery_id)` bucket & non-randomized dup field checks, incompatible `{non_focal, excluded, skill}` work-bucket checks), `run_policy_stream` `multi_delivery_consistent`, unrounded domain+DTO `.to_dict()`, and order-independent multi-delivery normalization enforced across simulator, model, classifier, evaluator, and DTOs (B); revoked `PublicSkillId` checks across staging/pre-publish, UTF-8 + `extra` > 512 privacy checks, and reconcile matching (C); Q25, matrix, bypass evidence, and full `apply_approval` checks enforced across static and `c6` paths (D). |
| 5 | **Concurrency, shutdown and cutoffs** | `holds` | Pure deterministic domain evaluations across A/B/C/D with zero background threads or blocking locks; bounded caps (`_MAX_DIAGNOSTIC_IDS=32`, `MAX_BUNDLE_SKILLS=256`, `MAX_RESOURCE_BYTES=1 MiB`, `<=1024` proposal targets/resources); outcome window (`168h`), cooldown carryover, and `writer.lock` HWM monotonicity enforced; all `40` SP6 `.py` files checked `<= 500` lines. |
| 6 | **Authority, identity and scope** | `holds` | Server derives evidence source and risk levels (ignoring `client_risk_hint` / `client_claimed_source`); `HoldoutSimulator` rejects cross-principal/repo/checkout `task_id` reuse with `IDENTITY_MISMATCH` before BOTH `WORK` assignment/counter mutation and `DISCOVER` handoff delivery (which also requires `LessonLifecycleState.ACTIVE`); `skill_publish` & `c6` `skill_activate` bind `store_id`, `owner_id`, `trust_generation`, `risk_policy_version`, `SIGNER_CHANNELS`, `skill_scope`, and full resource digests; idempotency keys & cooldowns scoped by `principal_id`. |
| 7 | **Fail closed at limits and on the unknown** | `holds` | `unknown`/missing/partial/`unavailable` outcomes never become `0` or `"no error"`; `OverflowError` (`10**400`) converts to `BrainError(INVALID_INPUT)` including `simulate_trial_observations(true_effect=...)`; open-interval `(0, 1)` propensity + `1 - p` complement validation rejects `2**-54` collapse, scaled propensity tolerance + `:.6g` SRM `p` preserve `1e-7`, and both domain `.to_dict()` and application DTO `.to_dict()` / `.to_json()` preserve unrounded floats at `adjusted_p == 0.05` / `0.0500001` and `1e-7`; batch `audit_batch_delivery_consistency` fails closed on cross-task `delivery_id` collisions, non-randomized duplicate field/propensity conflicts, and incompatible work buckets; non-UTF-8 bytes, unresolved `O1`, unverified `O6`, empty/gapped/unreverified cold reconciliations, `Q7 single_user` default (Holdout + Stream A), `<30` complete/arm or failed causal gates, unknown `Layer2State`, and limit+1 / `514`-key payloads fail closed. |
| 8 | **What actually left, and to whom** | `holds` | Delivery-scoped `redacted_skill_ids`, `_is_nom_bound`-gated `observed_skill_uses` (blocking both task-level and `delivery_id`-level redactions on `local_only_without_delivery`, unnominated, missing, and cross-task `work`/`discover` observations), `mode="discover"` task redactions, and `target_ref` patch filtering suppress redacted artifacts without erasing sibling non-redacted deliveries, while keeping slices count-only & SHA-256 `session_ref` (A); `HoldoutArm.HOLDOUT` `delivered=False` + inactive-only exposure violations, `holdout_leakage_count` tracking, and `SHOW` exposure isolation (B); `PrivacyFilter` + `scan_for_internal_leaks` + zero internal IDs in `PublicSkillId`/manifests (C); static error codes + `project_content_clean=True` on promote/publish (D). |
| 9 | **The world outside the daemon** | `holds` | Local files without MCP Delivery never count as `observed` (A); external public bundles use append-only revocations and immutable `MainStoreSkillSnapshot` CAS verification before commit/emit (C); static proposals pin `parent_physical_id`, `base_physical_id`, `base_digest`, `managed_slice_digest`, and reject `parent_is_link`/`target_is_link` + identical-byte inode swaps (D). |
| 10 | **Evidence and oracles** | `holds` | Integrated gate runs `tests/architecture/test_imports.py` + all `13` SP6 test files (**94 passed** on `037bdcb3`: `9` arch + `85` domain including [`test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py), [`test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py), [`test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py), [`test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py), [`test_sp6_review_round7.py`](../../tests/domain/test_sp6_review_round7.py), [`test_sp6_review_round11.py`](../../tests/domain/test_sp6_review_round11.py), [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py), [`test_sp6_review_round16.py`](../../tests/domain/test_sp6_review_round16.py), and [`test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py)), `ruff`, strict `mypy` (`471` files), and `lint-imports` cleanly, backed by Round-14/15/16/17/18 `a1b96260:src`, `11f12d82:src`, `8fa25533:src`, `e4948baa:src`, `c12b4a9a:src`, `adj_p < alpha`, and `extra[:512]` RED/GREEN mutation witnesses (`num_hypotheses_tested = len(raw_p_values)`). |
| 11 | **The document agrees with itself** | `holds` | Cross-stream parity audit in §5.1 + Round-1..18 remediations verify pins, portable links, verbatim `A-P1..P6` (`status=locked_default`), `D-H1..H10` (`status` + per-case `15/15`), `O1`/`O6`/`SP6-*` (`status` + `blocking_for_real_api` bool vs §7.2 `Yes`/`No (...)`), and `DEC-SP6-P01..P06` (`deadline` + semantic §4 titles), `sp6-metrics-report-oracle.md` `multi_user` parity + `jev_cost_approvals_durability.json`, BH vs causal-permission parity (`adjusted_p == 0.05` / CI straddling `0`), distinct C vs D `skill_publish` boundaries, and verified `75`-file / `40`-`.py` / `94`-test counts. |

---

## 6. Integrated Verification Receipts & Remediation Provenance (`sp6_parallel_work`)

Executed post-commit on code/fixture/test snapshot **`037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4`** (`037bdcb3`) under `Windows-11-10.0.26300-SP0 | Python 3.14.3` (Commit 2 modifies `.md` documentation only: `git diff 037bdcb3..HEAD -- src/ tests/` is empty; see [`2026-12-06-sp6-round1-fix-notes.md`](../reviews/2026-12-06-sp6-round1-fix-notes.md) through [`2026-12-06-sp6-round18-fix-notes.md`](../reviews/2026-12-06-sp6-round18-fix-notes.md)):

- `uv run --locked ruff check --no-cache src tests scripts` (`037bdcb3`) -> **rc=0, `0.60s`, All checks passed!**
- `uv run --locked lint-imports --no-cache` (`037bdcb3`) -> **rc=0, `0.66s`, Contracts: 2 kept, 0 broken** (`Analyzed 208 files, 1308 dependencies`)
- `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r19_c1_mypy` (`037bdcb3`) -> **rc=0, `15.11s`, Success: no issues found in 471 source files**
- `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r19_c1_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py tests/domain/test_sp6_review_round16.py tests/domain/test_sp6_review_round18.py` (`037bdcb3`) -> **rc=0, `19.46s` wrapper (`94 passed, 11 warnings in 17.99s`; `0` SP6 warnings)**.
- **Round-18 Pre-fix RED Receipt (`zero` repo edits, `Windows-11-10.0.26300-SP0 | Python 3.14.3`):**
  - `git archive a1b96260:src` vs `037bdcb3:tests/domain/test_sp6_review_round18.py` + `037bdcb3:tests/fixtures/sp6` -> **`2 failed in 0.44s`** (`2.81s` wrapper; `test_r18_p2_1` leaked `'sk-sec'` slice at L61; `test_r18_p2_2` missed cross-task `dx` violations at L97).
- **Historical Round-14..17 Receipts (`zero` repo edits, `Windows-11-10.0.26300-SP0 | Python 3.14.3`):**
  - `a1b96260` / `d6191f6` 13-file integrated gate (`92 passed, 11 warnings in 19.85s` on clean Commit 2 `d6191f6`; `ruff 0.65s`, `lint-imports 1.17s`, `mypy 20.62s`), backed by `11f12d82:src` pre-fix RED (`3 failed, 8 deselected in 0.99s` / `4.33s` wrapper).
  - `11f12d82` / `ae900e16` 13-file integrated gate (`89 passed, 11 warnings in 16.58s` on clean Commit 2 `ae900e16`; `ruff 0.5s`, `mypy 16.07s`, `lint-imports 0.71s`), backed by `8fa25533:src` pre-fix RED (`7 failed, 1 passed in 0.31s` / `3.46s` wrapper) and `adj_p < config.alpha` mutation RED (`1 failed, 7 deselected in 0.36s` / `1.79s` wrapper).
  - `8fa25533` 12-file integrated gate (**81 passed, 11 warnings in 18.80s**; `ruff 0.58s`, `mypy 18.63s` `469` files, `lint-imports 0.73s`), backed by `e4948baa:src` RED (`8 failed, 1 passed in 0.42s`), `c12b4a9a:src` RED (`1 failed in 1.50s`), and `_apply_strict` `extra[:512]` mutation RED (`1 failed in 7.03s`).
