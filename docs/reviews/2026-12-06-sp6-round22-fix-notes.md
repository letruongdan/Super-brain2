# SP6 Round-22 Independent Review Fix Notes (Streams A–D, C↔D Boundary & Documentation Errata)

**Lifecycle Status:** `fixture green` / `reviewed draft` (remediates every `P1` and `P2` finding from the 5 Round-22 parallel Codex CLI stream reviews `A`, `B1`, `B2`, `C`, and `D` audited against `6842edf292e1f210fbbd5a5e2a981b927af26623` / `b43cdbf1677ad759a5086db2c42558d697156e04`; **NOT Milestone M3 completion, real-host execution, or production storage/CLI integration** per [`2026-10-30-super-brain2-system-design.md`](../superpowers/specs/2026-10-30-super-brain2-system-design.md#175-quy-tắc-tuyên-bố)).

**Commit R22-1 (`src/` + `tests/` ONLY):** `32855fc4e758f02d6292ba4c4ff01a30c0198200` (`34` files changed in `6842edf2..32855fc4`: `1613 insertions(+), 696 deletions(-)`)
**Audited Round-22 Baseline:** `6842edf292e1f210fbbd5a5e2a981b927af26623` (`Commit R21-2`; prior code/fixtures/tests `b43cdbf1677ad759a5086db2c42558d697156e04`)
**Canonical 11-Lens Reference:** [`.agents/skills/review-lens/SKILL.md`](../../.agents/skills/review-lens/SKILL.md)
**Structural Constraint Verification:** All `49` SP6 `.py` files strictly `<= 500` lines (`OVER500: []`), `tests/domain/__init__.py` absent (`False`), and `tests/domain/test_sp6_review_round7.py`, `src/superbrain/core/`, `src/superbrain/cli/`, `src/superbrain/cli_api/`, and `schemas/` untouched (`FORBIDDEN_DIFF: ''`).

---

## Stream A Findings (`codex-review-r22-a`: `P1` + `5 P2`)

### `R22-A-P1`: Cross-Context `work` Deliveries Allowed Unlinked `discover` / Missing-Delivery Claims into Funnel

#### 1. Invariant
Eligibility for admitting an unlinked claim into the skill funnel must be determined strictly by matching a `mode == "work"` delivery in the exact `(task_id, principal_id, repo_id, harness_id, os_name)` context rather than subtracting `task_id` sets globally across contexts.

#### 2. Sibling Sweep
Checked [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py#L220-L310), [`valid_nom_task_refs`](../../src/superbrain/domain/measurement/metrics/calculator.py#L245-L345), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), and [`test_sp6_review_round22_ab.py`](../../tests/domain/test_sp6_review_round22_ab.py#L78-L117):
- Replaced `disc_only_tasks` in `calculator.py:222,302-304` with 5-tuple `work_ctx = {(d.task_id, d.principal_id, d.repo_id, d.harness_id, d.os_name) for d in work_d.values()}` and required `(c.task_id, c.principal_id, c.repo_id, c.harness_id, c.os_name) in work_ctx` for `c.delivery_id is None`, rejecting cross-principal, cross-repo, cross-harness, cross-OS, `discover`-only, and zero-delivery claims uniformly.
- Verified linked `delivery_id` branch (`_is_nom_bound`), `SkillSendReceiptRecord`, `ObservedSkillUseRecord`, and `valid_nom_task_refs` (`calculator.py:247,339`) already enforce full context scoping.
- Added per-axis negative twins + positive twin in `test_r22_a_unlinked_claims_per_axis_and_nom_ref_scope` (`test_sp6_review_round22_ab.py:78-117`) and split M8 redaction bypass lookup checks per axis (`R22_A1..R22_A4`); synced [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) and Lens #6.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure read-only funnel aggregation over recorded deliveries and claims. |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple `SkillRef` slices isolate pre- and post-restore epochs cleanly. |
| 3. Old binaries, old data, version fences | holds | Domain and application parsers enforce pinned spec metadata before funnel calculation. |
| 4. Every path to the same invariant | fixed here | Both `delivery_id is None` and linked `delivery_id` claims now require an exact 5-tuple `mode=="work"` context match. |
| 5. Concurrency, shutdown and cutoffs | holds | Set membership over `work_ctx` is deterministic regardless of input record order. |
| 6. Authority, identity and scope | fixed here | Blocks cross-principal/repo/harness/OS leakage and claims lacking any `work` delivery (`work_ctx`). |
| 7. Fail closed at limits and on the unknown | fixed here | Unmatched unlinked claims yield `0` `agent_claimed` / `agent_claimed_tasks` instead of crediting wrong slices. |
| 8. What actually left, and to whom | holds | Redacted `skill_id` exclusions and explicit non-MCP isolation remain enforced (`R22_A2..A4`). |
| 9. The world outside the daemon | holds | Local-only non-MCP observations stay segregated in `unattributed_local_digest_match_count`. |
| 10. Evidence and oracles | fixed here | Verified RED on `6842edf2:src` (`round22_ab.py:96`), GREEN on `32855fc4`, and killed by `R22_A1..A4`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-metrics-report-oracle.md:70,826` to document exact 5-tuple `work_ctx` eligibility. |

---

### `R22-A-P2-1`, `R22-A-P2-2`, `R22-A-P2-3`, `R22-A-P2-4`, `R22-A-P2-5`: `_compute_lessons` Contradiction Check, Metric Dictionary/Doc/Fixture Parity, Oracle Expectations & Receipt Alignment

#### 1. Invariant
Every metric entry point, dictionary definition, fixture policy/expectation, and verification receipt must reject contradictory `(quality_gates_passed=True, failure_reasons!=())` inputs fail-closed, preserve exact boundary conditions (`unavailable` vs `insufficient_data` vs causal), check fixture `expected` values programmatically, and report only directly proven assertions and single-site mutation kills.

#### 2. Sibling Sweep
Checked [`_compute_lessons`](../../src/superbrain/domain/measurement/metrics/__init__.py#L254-L270), [`METRIC_DICTIONARY`](../../src/superbrain/domain/measurement/metrics/__init__.py#L223-L226), [`LessonBenefitInput`](../../src/superbrain/domain/measurement/metrics/models.py), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json#L13), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) (`L30–L57`), and [`run_r22_mutations.py`](#verification-pre-fix-red--mutation-receipts-commit1_r22_sha--32855fc4e758f02d6292ba4c4ff01a30c0198200):
- Updated `_compute_lessons` (`metrics/__init__.py:257-259`) to raise `BrainError(ErrorCode.INVALID_INPUT, ...)` whenever `item.quality_gates_passed and item.failure_reasons`, covering direct domain calls, `compute_metrics_oracle`, typed `build_sp6_metrics_report`, and dict builders even when constructor checks are bypassed (`R22_A5`).
- Updated `METRIC_DICTIONARY` (`metrics/__init__.py:224-226`), `sp6-metrics-report-oracle.md:30,57,784`, and `jev_cost_approvals_durability.json:13` so `lesson_benefit_holdout` / `A-P5` consistently require `no failure_reasons` and `finite estimate+CI` (`"unavailable"` / `unavailable` when missing estimate or CI).
- Strengthened `test_sp6_metrics_oracle.py` to verify fixture `expected` blocks across `local_file`, `passive`, `jev_cost`, and policy text, and strengthened `test_sp6_review_round20_ab.py` to assert non-empty holdout cohort counts, clean/contaminated twin permutations, and multi-user >=30/arm causal downgrade for `PARTIAL`-only `conflicting_task_outcomes`.
- Addressed receipt/doc accuracy in the dedicated Errata section below.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure synchronous metrics calculation and dictionary/oracle parity checks. |
| 2. Restore, rollback and migration rewind state | holds | Lesson epochs remain separated cleanly by 4-tuple `(lesson_id, revision_epoch, revision, digest)`. |
| 3. Old binaries, old data, version fences | holds | Contradictory or missing-CI historical records fail closed rather than synthesizing causal labels. |
| 4. Every path to the same invariant | fixed here | Domain `_compute_lessons`, `compute_metrics_oracle`, `build_sp6_metrics_report`, and parser all raise `INVALID_INPUT` on contradiction. |
| 5. Concurrency, shutdown and cutoffs | holds | Output order is deterministic across sorted `lesson_ref` keys and permutation twins. |
| 6. Authority, identity and scope | holds | Single-user mode stays `"tương quan"` even when all technical gates pass. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing estimate or either CI bound stays `"unavailable"`/`unavailable`; `control_n=29` stays `"tương quan"`; contradiction raises `BrainError`. |
| 8. What actually left, and to whom | holds | Reports expose typed status/claim codes without mutating upstream state. |
| 9. The world outside the daemon | not applicable | Pure metrics aggregation and fixture/doc verification. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`PART 1A A1`, `round22_ab.py:122`), killed by `R22_A5`, and fixture `expected` / policy assertions enforced. |
| 11. The document agrees with itself | fixed here | Reconciled `METRIC_DICTIONARY`, `sp6-metrics-report-oracle.md`, `jev_cost_approvals_durability.json`, and Errata verbatim. |

---

## Stream B Findings (`codex-review-r22-b1`: `5 P1, 4 P2`; `codex-review-r22-b2`: `4 P1, 4 P2`)

### `R22-B1-P1-1` & `R22-B2-P1-1`: `DISCOVER` & `WORK` Lifecycle Alignment Across `CandidateAssignment`, `DeliveryHoldoutRecord`, and `_classify.py`

#### 1. Invariant
Every construction and evaluation boundary must enforce mode- and arm-specific lifecycle eligibility (`OUT_OF_SCOPE_DISCOVER` delivery permitted only for `ACTIVE` `CandidateKind.HANDOFF`; non-`ACTIVE` items excluded from randomized ITT arms) before counting deliveries or causal evidence.

#### 2. Sibling Sweep
Checked [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py#L75-L101), [`models.py`](../../src/superbrain/domain/measurement/holdout/models.py), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L120-L165), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L52`), and [`test_sp6_review_round22_ab.py`](../../tests/domain/test_sp6_review_round22_ab.py#L149-L190):
- Tightened `_validate.py:84-87` and `models.py` so `CandidateAssignment` rejects `OUT_OF_SCOPE_DISCOVER` with `delivered=True` unless `kind is CandidateKind.HANDOFF` and `lifecycle_state is LessonLifecycleState.ACTIVE`, and `DeliveryHoldoutRecord` rejects `WORK` assignments inside `DISCOVER` records (`R22_B1a`, `R22_B1b`).
- Updated `_classify.py:159-161` so any `SHOW`/`HOLDOUT` observation carrying an explicit non-`ACTIVE` `lifecycle_state` emits `inactive_lesson_in_randomized_arm` instead of entering `"randomized"` (`R22_B2`).
- Added positive & negative constructor/record/evaluator twins in `test_r22_b_arm_mode_lifecycle_classify_and_normalize`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Cached idempotency replay in `HoldoutSimulator` returns validated immutable `DeliveryHoldoutRecord`s. |
| 2. Restore, rollback and migration rewind state | holds | Post-restore inactive states cannot enter randomized arms across new or replayed cohorts. |
| 3. Old binaries, old data, version fences | holds | Optional `lifecycle_state=None` remains readable where tolerated for legacy rows while `DISCOVER` delivered requires explicit `ACTIVE` `HANDOFF`. |
| 4. Every path to the same invariant | fixed here | `CandidateAssignment.__post_init__`, `DeliveryHoldoutRecord.__post_init__`, `HoldoutSimulator`, and `classify_observation` enforce identical lifecycle rules. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure stateless validation on record construction and observation classification. |
| 6. Authority, identity and scope | fixed here | Prevents non-handoff or inactive `DISCOVER` assignments and non-`ACTIVE` randomized `WORK` observations from entering ITT denominators. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing/non-`ACTIVE` lifecycle fails closed with `BrainError` (at construction) or `inactive_lesson_in_randomized_arm` / `discover_unverified_or_inactive_handoff` (at evaluation). |
| 8. What actually left, and to whom | holds | Only `ACTIVE` handoffs may carry `delivered=True` in `DISCOVER`; non-eligible items remain undelivered (`INELIGIBLE_INACTIVE`). |
| 9. The world outside the daemon | not applicable | Pure domain model constructors and classifier. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`PART 1A B1`, `round22_ab.py:162`), GREEN on `32855fc4`, and killed by `R22_B1a`, `R22_B1b`, `R22_B2`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-holdout-design.md:52,111,113` with exact constructor vs evaluator checks. |

---

### `R22-B1-P1-2` & `R22-B2-P1-3`, `R22-B1-P2-1` & `R22-B2-P2-2`: Out-of-Window Outcome Preservation & Permutation Tie-Break Determinism

#### 1. Invariant
Observations arriving after the outcome cutoff must neither overwrite established in-window outcomes or secondary flags, and trial normalization must produce identical output records and violation sets under every input permutation.

#### 2. Sibling Sweep
Checked [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py#L48-L113), [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py), [`test_sp6_review_round22_ab.py`](../../tests/domain/test_sp6_review_round22_ab.py#L190-L202), and [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L54`):
- Updated `_classify.py:76-92` so `in_win_rows = [r for r in ordered if r.within_outcome_window]` determines `within_window = bool(in_win_rows)`: whenever any in-window observation exists, outcome, completeness, and secondary `repeat_error`/`user_correction` aggregate solely over `in_win_rows` (late out-of-window rows only take effect when zero in-window rows exist).
- Extended `_classify.py` normalization sort key to include `lifecycle_state` and `consistent_with_prior_task_delivery` so distinct-metadata duplicates sort deterministically in any order (`m_ab == m_ba`).
- Updated `sp6-holdout-design.md:54,112` and added two-order permutation and late-row preservation tests (`round22_ab.py:190-202`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Re-ordered or duplicate observation ingestion produces identical normalized trial outcomes. |
| 2. Restore, rollback and migration rewind state | holds | Sort key determinism spans epoch, policy version, and lifecycle metadata. |
| 3. Old binaries, old data, version fences | holds | Out-of-window fallback to `MISSING`/`UNKNOWN` remains preserved when zero in-window observations exist. |
| 4. Every path to the same invariant | fixed here | Conflict detection, secondary diagnostics, and final outcome extraction all consume `in_win_rows` when present. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Cutoff preserves valid in-window `COMPLETE` outcomes and secondary flags; sort key covers all remaining per-row fields (`m_ab == m_ba`). |
| 6. Authority, identity and scope | holds | Only in-window observations within the task's `168h` window shape complete-case ITT estimates. |
| 7. Fail closed at limits and on the unknown | holds | All-late trials stay `within_outcome_window=False` / `MISSING` / `UNKNOWN`. |
| 8. What actually left, and to whom | holds | Established `repeat_error` / `user_correction` diagnostics remain preserved under late deliveries. |
| 9. The world outside the daemon | not applicable | Pure domain trial normalizer. |
| 10. Evidence and oracles | fixed here | Tested both permutations (`r_a, r_b`), `(r_in, r_late)`, `(r_late, r_in)`, and `late_only` in `round22_ab.py:190-202`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-holdout-design.md:54,112` with exact `in_win_rows` preservation semantics. |

---

### `R22-B1-P1-3` & `R22-B2-P1-2`, `R22-B1-P1-4` & `R22-B2-P2-1`, `R22-B1-P2-4` & `R22-B2-P2-4`: Non-Randomized Deactivation Consistency, Per-`(checkout, LessonRef)` `visit_seq`, Carryover Anchor/Source & Split Mutation Isolation

#### 1. Invariant
Same-task deactivation transitions allowed by batch evaluation must agree with simulator consistency flags, cooldown carryover must measure only eligible target visits against prior delivered `SHOW` exposures of the same lesson within a checkout, and every conditional branch must be verified by an isolated single-site mutation.

#### 2. Sibling Sweep
Checked [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py#L94-L333), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L56`), and [`test_sp6_review_round22_ab.py`](../../tests/domain/test_sp6_review_round22_ab.py#L204-L255):
- Extended `_arm_ok` (`simulator.py:164-167`) so `EXCLUDED_ALWAYS_SHOW` and `NOT_ELIGIBLE_SKILL` transitions to `INELIGIBLE_INACTIVE` (`not delivered and not in_denominator`) return `consistent_with_prior_task_delivery=True`, matching evaluator chronology (`R22_B4a`).
- Replaced task-level `_task_seq_by_checkout` with per-`(checkout_key, LessonRef)` `_lesson_visit_counter` / `_lesson_task_visit_seq`, anchored `_has_cooldown_carryover` strictly after non-eligible assignment checks in `_assign_option_i` and `_assign_option_ii` (forcing `carryover_detected=False` on initial and reactivated inactive items), and recorded `_lesson_task_first_show` exclusively on `a.arm is HoldoutArm.SHOW and a.delivered` (`simulator.py:127-180,275-315`; `R22_B3`, `R22_B4b`, `R22_B4c`, `R22_B4d`).
- Added comprehensive Option (i)/(ii), `EXCLUDED`/`SKILL -> INELIGIBLE_INACTIVE`, interleaved non-matching lesson visit isolation, and Option (i)/(ii) reactivation carryover twins in `test_r22_b_simulator_visit_seq_carryover_and_first_show` (`round22_ab.py:204-255`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Cached retries replay original assignments without double-counting `_lesson_visit_counter`. |
| 2. Restore, rollback and migration rewind state | holds | `_lesson_visit_counter` keys include full 4-tuple `LessonRef` `(lesson_id, revision_epoch, revision, digest)`. |
| 3. Old binaries, old data, version fences | holds | `DeliveryHoldoutRecord` outputs retain immutable `policy_version` and `policy_mode`. |
| 4. Every path to the same invariant | fixed here | Both Option (i) and Option (ii) enforce identical post-filter cooldown anchoring, `SHOW`-only source tracking, and `_arm_ok` non-rand consistency. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Cooldown `0 < (v_seq - s_vseq) <= cooldown` isolates each `(checkout_key, LessonRef)` visit sequence against interleaved tasks. |
| 6. Authority, identity and scope | holds | Excluded (`SAFETY`) and `c6` skill items neither emit carryover sources nor advance cooldown visits for eligible lessons. |
| 7. Fail closed at limits and on the unknown | holds | Reactivated items in an already-latched task clamp to `INELIGIBLE_INACTIVE`, `carryover_detected=False`, and `consistent_with_prior_task_delivery=False`. |
| 8. What actually left, and to whom | fixed here | Only real `HoldoutArm.SHOW` deliveries record into `_lesson_task_first_show` (`R22_B4b`). |
| 9. The world outside the daemon | not applicable | Pure in-memory simulator domain logic. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`round22_ab.py:223`), and each branch killed independently by `R22_B3`, `R22_B4a`, `R22_B4b`, `R22_B4c`, `R22_B4d`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-holdout-design.md:56,111,112` and split `R20_B4b` into single-site Round-22 mutations. |

---

### `R22-B1-P1-5`, `R22-B1-P2-2` & `R22-B2-P1-4`, `R22-B1-P2-3` & `R22-B2-P2-3`: Early Peeking Enforcement, Mixed-Arm & Zero-Denominator Contamination, Strict Holdout Fixture Parsing & Isolated Harm Twin

#### 1. Invariant
Causal quality gates must never permit uncorrected early stopping on significance or hide `HOLDOUT` contamination across deduplication/zero-denominator cohorts, and fixture tests must preserve exact JSON values while isolating each blocked demotion gate.

#### 2. Sibling Sweep
Checked [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py), [`edge_invariants_restore_epoch_and_dedup.json`](../../tests/fixtures/sp6/holdout/edge_invariants_restore_epoch_and_dedup.json), [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L53–L58`), and [`test_sp6_review_round22_ab.py`](../../tests/domain/test_sp6_review_round22_ab.py#L257-L315):
- Fixed `evaluator.py:295-296` (`peeking_ok = (not peeking.stopped_early_on_significance) and (g.allow_uncorrected_peeking or not peeking.has_violation)`) so `stopped_early_on_significance=True` ALWAYS fails `peeking_violation` (`R22_B5b`).
- Tracked `mixed_holdout_leak_tasks` across mixed `HOLDOUT` + non-`HOLDOUT` / non-denominator deliveries (`evaluator.py:390-467`) and updated zero-denominator `leakage_rate` (`evaluator.py:282`) to `1.0 if leakage_cnt > 0 else 0.0` (`R22_B5a`, `R22_B5c`).
- Updated `test_sp6_holdout_oracle.py` to fail closed on missing/`"false"` JSON fields (preserving explicit `None` lifecycle), verify `expected.invariants` & `expected` leaves directly without hard-coding, and replaced `negative_harm_blocked_by_quality_gate` missingness relaxation with `round22_ab.py:285-315` confirming gate relaxation flips `dormant_recommended=True` (`R22` harm twin).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Duplicate-delivery contamination (`HOLDOUT` paired with `SHOW` or non-rand row) stays preserved across deduplication. |
| 2. Restore, rollback and migration rewind state | holds | Fixture `edge_invariants_restore_epoch_and_dedup.json` updated cleanly with exact JSON preservation. |
| 3. Old binaries, old data, version fences | fixed here | Fixture parser distinguishes JSON `null`, boolean `false`, and type errors (`"false"`) rather than coercing silently. |
| 4. Every path to the same invariant | fixed here | Mixed `SHOW`+`HOLDOUT`, `HOLDOUT`+non-rand, and zero-denominator `HOLDOUT` all feed `holdout_leakage_count`/`holdout_leakage_rate`. |
| 5. Concurrency, shutdown and cutoffs | holds | Early stopping (`stopped_early_on_significance=True`) stays blocked even if `allow_uncorrected_peeking=True`. |
| 6. Authority, identity and scope | holds | Only `MULTI_USER` batches passing all causal quality gates permit `"nhân quả"` or `dormant` demotion. |
| 7. Fail closed at limits and on the unknown | fixed here | `holdout_total == 0` with `leakage_cnt > 0` fails closed to `holdout_leakage_rate == 1.0` (`R22_B5a`); representable complement propensity (`1.0 - p != 1.0`) documented cleanly. |
| 8. What actually left, and to whom | fixed here | Any `HOLDOUT` row with `delivered=True` or exposure `!= UNKNOWN` marks `holdout_contamination` regardless of sibling rows (`R22_B5c`). |
| 9. The world outside the daemon | not applicable | Pure domain batch evaluator & fixture harness. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`PART 1A B2`, `round22_ab.py:272`), killed by `R22_B5a..B5c`, plus isolated harm relaxation twin (`round22_ab.py:308-315`). |
| 11. The document agrees with itself | fixed here | Synced `sp6-holdout-design.md:53,58,111-115` and ledger (`19` domain suites + `1` architecture = `20`). |

---

## Stream C Findings (`codex-review-r22-c`: `6 P1` + `4 P2`)

### `R22-C-P1-1` & `R22-C-P1-2`: Security Epoch Skew Re-Verification, Idempotent Revocations, Warm `o1_policy` Conflict Fail-Closed & Subject Policy Binding

#### 1. Invariant
Any security epoch regression or policy restriction across backup restores must keep public export gated until an owner-signed reconciliation binds the restored repository/O1 licensing policies and recovers missing security markers, while idempotent quarantine/revocation writes must never inflate `security_epoch`.

#### 2. Sibling Sweep
Checked [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L280-L481), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L72-L230), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`L102`), and [`test_sp6_review_round22_cd.py`](../../tests/domain/test_sp6_review_round22_cd.py#L68-L128):
- Added `o1_policy_regressed` (`_reconcile.py:72-75`, used in `_markers_regressed`), optional `repo_policies` & `o1_policy` in `reconcile_subject_id` (`_reconcile.py:182-230`), warm-restore fail-closed `O1LicensePolicy(O1DecisionStatus.UNRESOLVED, None)` whenever `live_policy.o1_policy != backup_policy.o1_policy` (`revocation.py:401-403`, `R22_C6`), and `policy.security_epoch < lock.security_epoch_hwm` inside `needs_reverify` (`revocation.py:440-451`, `R22_C7`).
- Made `quarantine_digest` (`revocation.py:282`) and `revoke_skill_id` / `revoke_skill_ref` / `revoke_distribution_rights` / `revoke_public_id` (`_update_rev_map` `revocation.py:295-335`) strictly idempotent on repeat calls (`R22_C4`, `R22_C5`).
- Verified `reconcile_subject_id` signature preserves backward compatibility for existing callers when `repo_policies`/`o1_policy` are omitted.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Policy store mutations and lock HWM advances stay atomic per state transition. |
| 2. Restore, rollback and migration rewind state | fixed here | Warm `o1_policy` divergence forces `UNRESOLVED`; epoch skew `policy.security_epoch < lock.security_epoch_hwm` triggers `needs_reverify` even with latches `False` (`R22_C6`, `R22_C7`). |
| 3. Old binaries, old data, version fences | holds | Version fences check schema constants before reading or reconciling policy records. |
| 4. Every path to the same invariant | fixed here | All five security-marker mutators (`quarantine_digest` and four `revoke_*` APIs) avoid artificial epoch bumps on idempotent replays (`R22_C4`, `R22_C5`). |
| 5. Concurrency, shutdown and cutoffs | holds | Monotonic `security_epoch` advances strictly once per net new marker transition. |
| 6. Authority, identity and scope | fixed here | Owner-signed `reconcile_subject_id` binds restored `repo_policies` and `o1_policy` whenever `needs_reverify=True`. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `security_markers_reverified=True` or altered `repo_policies`/`o1_policy` rejects with `INTEGRITY_FAILURE` / `APPROVAL_SUBJECT_MISMATCH`. |
| 8. What actually left, and to whom | holds | Re-resolved warm restores block staging with `O1_LICENSE_UNRESOLVED` until re-approved. |
| 9. The world outside the daemon | holds | External revocations stay intact even when pre-existing backups attempt warm restore. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`round22_cd.py:76`), GREEN on `32855fc4`, and killed by `R22_C4..C7`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-public-bundle-revocation.md:102,112,156`. |

---

### `R22-C-P1-3`: Intent `skills` Closure Bijection & `ExportIntentStatus.UNEMITTED_WITHDRAWN` Lifecycle

#### 1. Invariant
Every non-withdrawn export intent slot that may have left the daemon must enforce a 1-to-1 bijection between manifest entries/resources and internal `ExportedSkillRecord` mappings, while confirmed unemitted gaps must carry a distinct `UNEMITTED_WITHDRAWN` state that cannot masquerade as completed yet upgrades if a late manifest appears.

#### 2. Sibling Sweep
Checked [`ExportIntentStatus`](../../src/superbrain/domain/improvement/public_bundle/models.py#L61-L63), [`ExportIntentRecord`](../../src/superbrain/domain/improvement/public_bundle/models.py#L465-L497), [`validate_intent_skills_closure`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L49-L75), [`collect_manifest_reconciliation`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L342-L416), [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L259-L302), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) (`L101–L102`), and [`test_sp6_review_round22_cd.py`](../../tests/domain/test_sp6_review_round22_cd.py#L130-L173):
- Added `ExportIntentStatus.UNEMITTED_WITHDRAWN` in `models.py:68` rejecting `completed_at` or non-empty `skills` in `ExportIntentRecord.__post_init__` (`models.py:497-500`, `R22_C1`).
- Added `validate_intent_skills_closure(manifest, skills)` (`_reconcile.py:80-100`) enforced at `commit_export_intent` (`revocation.py:246`) and retained manifest reconciliation (`_reconcile.py:331`, `R22_C2`).
- Prevented `record_export_completed` from completing `UNEMITTED_WITHDRAWN` placeholders (`ErrorCode.REVISION_CONFLICT`, `revocation.py:270-271`, `R22_C3`), while upgrading `UNEMITTED_WITHDRAWN` cleanly to `EXPORTED` if a late manifest for that sequence arrives during subsequent reconciliation (`_reconcile.py:322-327,349-354`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Unemitted crash slots persist explicitly as `UNEMITTED_WITHDRAWN` without `completed_at`/`skills`, yet upgrade cleanly if late emission confirmation arrives. |
| 2. Restore, rollback and migration rewind state | fixed here | Retained manifest reconciliation validates `validate_intent_skills_closure` and handles late arrivals over prior `UNEMITTED_WITHDRAWN` records. |
| 3. Old binaries, old data, version fences | fixed here | `ExportIntentRecord` rejects invalid `(UNEMITTED_WITHDRAWN, completed_at/skills)` payloads and `record_export_completed` rejects completion with `REVISION_CONFLICT`. |
| 4. Every path to the same invariant | fixed here | Both forward publish (`commit_export_intent`) and recovery (`collect_manifest_reconciliation`) enforce `validate_intent_skills_closure`. |
| 5. Concurrency, shutdown and cutoffs | holds | `export_id` collision guard prevents late upgraded records from overwriting distinct slots. |
| 6. Authority, identity and scope | fixed here | Guarantees every `MAYBE_EXPORTED`/`EXPORTED` slot carries exact `ExportedSkillRecord` provenance for derived revocation (`R22_C2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Empty or tampered `skills` closures fail closed with `BrainError(INTEGRITY_FAILURE)` (`round22_cd.py:137`). |
| 8. What actually left, and to whom | holds | Complete 1-to-1 resource digest closures guarantee revocation lookup accuracy across all exported bundles. |
| 9. The world outside the daemon | holds | Late discovery of an externally published manifest upgrades `UNEMITTED_WITHDRAWN` cleanly without losing sequence history. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`round22_cd.py:137`) and killed by `R22_C1`, `R22_C2`, `R22_C3`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-public-bundle-revocation.md:101,102,113,155,157,158`. |

---

### `R22-C-P1-4`, `R22-C-P1-5`, `R22-C-P1-6`, `R22-D-P1-3` & `R22-C-P2-1..P2-4`: Mandatory Domain `archive_check_fn`, `on_export_completed` Persistence Enforcement, Post-Intent Crash Preservation, Privacy Projection Scans & Oracle Fixes

#### 1. Invariant
No outbound bundle may cross `emit_fn` without passing full archive privacy verification, no publish result may mark completed without persistent completion confirmation or drop `export_id` after entering `emit_fn`, and every outbound DTO field (readiness candidate names, ledger `export_id`s, derived policy revocations) must pass context-aware sanitization before projection.

#### 2. Sibling Sweep
Checked [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L283-L391), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L74-L254), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L107-L400), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py#L330-L497), [`test_sp6_review_round4.py`](../../tests/domain/test_sp6_review_round4.py#L102-L170), [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py), [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py), [`test_sp6_review_round20_cd.py`](../../tests/domain/test_sp6_review_round20_cd.py), [`test_sp6_review_round3.py`](../../tests/domain/test_sp6_review_round3.py), and [`test_sp6_review_remediations.py`](../../tests/domain/test_sp6_review_remediations.py):
- Required `archive_check_fn` in `publish_approved_bundle` whenever `emit_fn is not None` (`BrainError(ErrorCode.POLICY_UNAVAILABLE)`, `exporter.py:482-483`, `R22_C8`), and enforced `completed=False` when `on_export_completed is None` (`exporter.py:491`, `sp6_public_bundle.py:428-429` -> `"maybe_exported_unpersisted"`, `R22_C9`).
- Preserved committed `PublishLifecycleOutcome` (`completed=False`, `export_id` intact) in `publish_public_bundle_checked` when `(PublicBundleError, BrainError)` is raised after `commit_export_intent` (`sp6_public_bundle.py:406-420` -> `"maybe_exported_after_crash"`, `R22_C12`).
- Added `sanitize_candidate_public_name` in readiness (`_sp6_bundle_helpers.py:72-82`, `sp6_public_bundle.py:300-315`, `R22_C11`), sanitized `export_id` in `query_revocation_ledger` (`sp6_public_bundle.py:448`), and extended `are_observed_manifests_privacy_clean` to check `revocation_entries=compute_required_revocations(new_pol)` incl. `_check_public_path_privacy` (`_sp6_bundle_helpers.py:150-165`, `sp6_public_bundle.py:485-486`, `R22_C10`).
- Strengthened `test_sp6_review_round20_cd.py` (per-payload signed `unemitted` twins + exceeding HWM), `test_sp6_public_bundle_oracle.py` (exact `7` Case 104 IDs, transport callback trace on reject paths, restored `MainStoreSkillSnapshot` verification, `expected_pre_restore_approval_reject_code`), `test_sp6_proposal_oracle.py` (`["store:skill_public_publish_candidate"]`), and `test_sp6_review_round22_cd.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Missing `on_export_completed` keeps `MAYBE_EXPORTED` (`maybe_exported_unpersisted`); post-intent `(PublicBundleError, BrainError)` returns `maybe_exported_after_crash` with `export_id` preserved (`R22_C9`, `R22_C12`). |
| 2. Restore, rollback and migration rewind state | fixed here | Case 104 tests now exercise restored `MainStoreSkillSnapshot`, `expected_pre_restore_approval_reject_code`, and two-phase recovery (`104-POLICY-LOSS`). |
| 3. Old binaries, old data, version fences | holds | Unsupported versions continue mapping cleanly with `reject_code=None` and exact `ErrorCode`. |
| 4. Every path to the same invariant | fixed here | Both direct `publish_approved_bundle` and facade `publish_public_bundle_checked` gate `emit_fn` behind `archive_check_fn` + `on_intent_committed` (`R22_C8`). |
| 5. Concurrency, shutdown and cutoffs | holds | `on_intent_committed` and `archive_check_fn` run atomically prior to external emission. |
| 6. Authority, identity and scope | fixed here | Readiness (`sanitize_candidate_public_name`), ledger (`_s(rec.export_id)`), and reconciliation (`revocation_entries=revs`) never leak internal tokens (`R22_C10`, `R22_C11`). |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `archive_check_fn` or `on_export_completed` fails closed before claiming `published`. |
| 8. What actually left, and to whom | fixed here | Dirty policy-store revocations trigger `leak_scan_passed=False` and clear `revoked_public_ids` (`round22_cd.py:218`); reject paths verify empty emitter trace. |
| 9. The world outside the daemon | holds | Transport emission is impossible unless both persistence and privacy archive gates pass. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`PART 1A C1`), killed by `R22_C8..C12`; C<->D boundary verified end-to-end (`round22_cd.py:310-345`). |
| 11. The document agrees with itself | fixed here | Synced `sp6-public-bundle-revocation.md` and added Round-20 `revocation.py:246-255` Errata below. |

---

## Stream D Findings (`codex-review-r22-d`: `3 P1` + `3 P2`)

### `R22-D-P1-1` & `R22-D-P1-2`: Verified Phase-3 `apply_approval` Recovery Grant Issuance (`apply-rcpt-...`), Unique Active `journal_id`, and Drift Separation

#### 1. Invariant
Every Phase-3 `RecoveryGrant` must be derived from a live policy/target drift check and a verified Phase-3 `apply_approval` receipt distinct from Phase-2 approval receipts (`apply-rcpt-...` vs `apr-rcpt-...`), and each `journal_id` in `PolicySnapshot.active_recovery_grants` must identify a unique grant state.

#### 2. Sibling Sweep
Checked [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py#L14-L55), [`models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L331-L369), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L184-L248), [`issue_recovery_grant`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L241-L283) & [`approve_proposal`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L286-L336), [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L403-L462), [`test_sp6_review_round2.py`](../../tests/domain/test_sp6_review_round2.py#L280), [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py#L295-L325), [`test_sp6_review_round20_cd.py`](../../tests/domain/test_sp6_review_round20_cd.py#L311-L315), and [`test_sp6_review_round22_cd.py`](../../tests/domain/test_sp6_review_round22_cd.py#L253-L283):
- Extracted shared `_verify_apply_approval` (`oracle.py:242-265`) and replaced `issue_recovery_grant` (`oracle.py:267-298`) to require `record.approval_receipt_id.startswith("apr-rcpt-")`, live `WorldSnapshot`, `detect_policy_and_target_drift`, allowed channel check, and verified Phase-3 `apply_approval` (nonce, expiry, scope, payload match), minting `apply-rcpt-...` (`R22_D7`).
- Enforced unique `journal_id` across `PolicySnapshot.active_recovery_grants` (`models.py:362`, `R22_D2`) and updated `_drift.py:150-166` to require `record.approval_receipt_id.startswith("apr-rcpt-")`, `recovery_grant.approval_receipt_id.startswith("apply-rcpt-")`, inequality between them (`R22_D5`), and unique active `same_j` lookup (`len(same_j) != 1`, `R22_D6`) before `same_j[0].active`.
- Added negative twins covering Phase-2 receipt injection, foreign `apr-rcpt-other-proposal`, expired/replayed/mismatched `apply_approval`, unregistered grant, and bypassed `PolicySnapshot` duplicate `journal_id` (`round22_cd.py:255-282`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Phase-3 `apply-rcpt-...` recovery grants bind the actual apply turn cleanly while Phase-2 `apr-rcpt-...` receipts cannot replay as recovery grants. |
| 2. Restore, rollback and migration rewind state | holds | `trust_generation` + `active_recovery_grants` fence restored snapshots; duplicate `journal_id` is rejected across active+ended combinations. |
| 3. Old binaries, old data, version fences | holds | `SUPPORTED_RISK_POLICY_VERSIONS` and receipt prefix checks fail closed before apply. |
| 4. Every path to the same invariant | fixed here | Direct `apply_approval` apply and `issue_recovery_grant` share `_verify_apply_approval` (`oracle.py:242-265`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Unique `journal_id` constraint (`PolicySnapshot.__post_init__` + `_drift.py`) eliminates conflicting dual active/ended entries for a turn (`R22_D2`, `R22_D6`). |
| 6. Authority, identity and scope | fixed here | Blocks Phase-2 receipt reuse (`apr-rcpt-*`, `R22_D5`), wrong scope, expired/replayed nonces, and drift before minting `apply-rcpt-...` (`R22_D7`). |
| 7. Fail closed at limits and on the unknown | fixed here | Unregistered grants, ended grants, bypassed duplicate-journal snapshots, and missing Phase-3 approvals fail closed with typed errors. |
| 8. What actually left, and to whom | holds | Domain oracle returns structured simulation outcome without mutating checkout files. |
| 9. The world outside the daemon | holds | Target physical identity and digest drift run before issuing or consuming recovery grants. |
| 10. Evidence and oracles | fixed here | Proven RED on `6842edf2:src` (`PART 1A D1`, `round22_cd.py:257`) and killed by `R22_D2`, `R22_D5`, `R22_D6`, `R22_D7`. |
| 11. The document agrees with itself | fixed here | Synced `sp6-change-proposal-oracle.md:30,66,106,110`. |

---

### `R22-D-P2-1`, `R22-D-P2-2`, `R22-D-P2-3`: Closure-Inclusive `<= 1024` Bounds, Semantic Matrix/61-Case Parity & Phase-3 Simulation Clarity

#### 1. Invariant
Resource and grant limits must enforce `<= 1024` over the full server-assembled closure (including synthesized proposal/root and `skill_scope` digests), fixture/matrix parity tests must assert exact expected resources/deadlines/relationships rather than exclusion-only checks, and design documentation must accurately distinguish domain Phase-3 oracle flags from host persistence/checkout writes.

#### 2. Sibling Sweep
Checked [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py#L15-L55), [`models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L361), [`_generate_c6_skill`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L214-L262), [`_generate_static`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L265-L336), [`evaluate_proposal_generation`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L339-L447), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L119-L120), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) (`L29–32, L66, L101–112`), and [`test_sp6_review_round22_cd.py`](../../tests/domain/test_sp6_review_round22_cd.py#L283-L345):
- Added `_MAX_GRANT_ITEMS = 1024` in `_grant.py` (`R22_D1`), `<= 1024` grants check in `PolicySnapshot` (`models.py:361`) and `_drift.py:119-120`, and `+1 > _MAX_RESOURCES` closure checks across `evaluate_proposal_generation` (`generator.py:399`, `R22_D3a`), `_generate_c6_skill` (`generator.py:233`, `R22_D3b`), and `_generate_static` (`generator.py:283`, `R22_D4`).
- Updated `test_sp6_proposal_oracle.py` and `round22_cd.py:283-345` to assert `1023 OK / 1024 resource_limit_exceeded / 1025 target_limit_exceeded` across static and C6 (direct `_generate_c6_skill` + `world.skill_resource_digests`), grant `1024 OK / 1025 fail`, exact `["store:skill_public_publish_candidate"]`, JSON `open_decisions` deadline parity, and C<->D cross-approval rejection.
- Updated `sp6-change-proposal-oracle.md` (`L29-32,66,101,106,110,111`) to document `12 rows across 9 (component, channel) keys` accurately and separate domain Phase-3 simulation flags (`checkout_mutated`, `skill_head_updated`) from real checkout/journal wiring.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Clearly separates in-memory oracle Phase-3 simulation flags from `ApplyJournal` host persistence (`sp6-change-proposal-oracle.md:30-32,101`). |
| 2. Restore, rollback and migration rewind state | holds | Bounds apply equally across restored snapshots and live grant lists. |
| 3. Old binaries, old data, version fences | holds | Oversized serialized grants fail construction with `BrainError(INVALID_INPUT)`. |
| 4. Every path to the same invariant | fixed here | `evaluate_proposal_generation`, `_generate_c6_skill`, `_generate_static`, `RecoveryGrant`, `PolicySnapshot`, and `validate_apply_grant_binding` all bound closures `<= 1024`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Prevents 1025-element assembled closures (`+1` `skill_scope` / root digest) and unbounded `active_recovery_grants` (`R22_D1`, `R22_D3a`, `R22_D3b`, `R22_D4`). |
| 6. Authority, identity and scope | fixed here | C<->D boundary twin verifies Stream C rejects Stream D C6 approvals (`APPROVAL_SUBJECT_MISMATCH`) while publishing only Stream C manifest approvals (`round22_cd.py:310-345`). |
| 7. Fail closed at limits and on the unknown | fixed here | `1024` input digests -> `resource_limit_exceeded` cleanly before digest assembly (`1025` targets -> `target_limit_exceeded`). |
| 8. What actually left, and to whom | holds | C6 public publish updates store candidate metadata only (`["store:skill_public_publish_candidate"]`, zero egress). |
| 9. The world outside the daemon | holds | `ReviewApplyService` integration tests document zero checkout file modifications cleanly (`sp6-change-proposal-oracle.md:101,110`). |
| 10. Evidence and oracles | fixed here | Boundary twins + matrix/JSON deadline parity verified and killed by `R22_D1`, `R22_D3a`, `R22_D3b`, `R22_D4`. |
| 11. The document agrees with itself | fixed here | Replaced imprecise `"1-for-1"` matrix prose (`L111`) and aligned Phase-3 simulation claims (`L29-32,101,110`). |

---

## Errata on Round-20 & Round-21 Fix Notes and Design Docs (Audited in Round 22)

1. **`2026-12-06-sp6-round20-fix-notes.md:72` (`control_n=25` vs `29`):** Line `72` wrote `control_n=25 < 30`; the actual fixture [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json), Sample C (`sp6-metrics-report-oracle.md:505`), and `test_sp6_review_round20_ab.py:93` all use `control_n=29`.
2. **`2026-12-06-sp6-round20-fix-notes.md:316` (`commit_export_intent` HWM guard line):** `commit_export_intent`'s HWM skew guard lives at [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L259-L285) (`revocation.py`), whereas `exporter.py:140` (historical R20 line prior to `_publish_verify.py` extraction) was `_require_export_ready`'s readiness guard.
3. **`2026-12-06-sp6-round20-fix-notes.md:416-425` (`M8`, `R20_B4b`, `PART 1A` vs `PART 1B`):** `M8` modified two 5-tuple expressions (not 2-tuple) and ran with `-k 'test_ab_r19_p1_3 or test_r20_ab_p2_1'` (now isolated per axis in `R22_A2..A4`); `R20_B4b` touched 3 sites failing first on initial inactive (now split into single-site `R22_B4c`/`B4d`); `PART 1A` covered the 6 original behavioral probes (and in `run_r22_mutations.py` `PART 1A` covers `A1`, `B1`, `B2`, `C1`, `D1`), while helper-key/receipt-ID compatibility checks (`lifecycle_state`, `match_known_export_records_by_sequence`, `approval_receipt_id`) broke by schema mismatch in `PART 1B` alongside behavioral assertions.
4. **`2026-12-06-sp6-round21-fix-notes.md:121-124` (`PART 1C` & Ledger `299`):** `PART 1C` on `191a7d52:src` proved pre-fix RED strictly for `0f1f4caf P2-1`, whereas `0f1f4caf P2-2` and `P2-3` were mutation RED receipts against `b43cdbf1:src`; unified diffs and `module.__file__` provenance lines live in the session mutation receipt artifact rather than inline in `round21-fix-notes.md`.
5. **`sp6-metrics-report-oracle.md:70`, `sp6-holdout-design.md:54,111-114`, `sp6-public-bundle-revocation.md:112`, `sp6-change-proposal-oracle.md:29-32,101,111`, `sp6-handover-ledger.md:24`:** All clarified and reconciled directly in this Round-22 documentation commit (`19` domain suites + `1` architecture file = `20` test files total).

---

## Verification, Pre-Fix RED & Mutation Receipts (`COMMIT1_R22_SHA = 32855fc4e758f02d6292ba4c4ff01a30c0198200`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3 | ruff 0.17.3 | mypy 2.4.1 | pytest 9.2.0 | import-linter 2.15`
- **Pinned Design Doc & JSON Fixture Blob SHAs (`git hash-object` at `32855fc4` + Round-22 docs):**
  - `docs/design/sp6-change-proposal-oracle.md`: `ac4c5fdc1a25db45e3f6d418196c41b38d89f473` (`111` lines)
  - `docs/design/sp6-holdout-design.md`: `991c749b9fefad394add4457d0c883235769de6d` (`118` lines)
  - `docs/design/sp6-metrics-report-oracle.md`: `4c31dde383421a3116efdd55078edd020a1dab83` (`831` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `c5bec4c3207846eca4ec7df3f2db27acf363c641` (`182` lines)
  - `12` JSON fixtures at `32855fc4` (`git hash-object`):
    - `causal_gates_positive_and_negative_twins.json`: `a085d5ab6d75d2d6aff13b12ce1732713ae56a94` (`20738` lines)
    - `edge_invariants_restore_epoch_and_dedup.json`: `a578928c6a6b0edb6d04630a6ad7784db368aeea` (`10231` lines)
    - `option_comparison_multi_lesson_multi_delivery.json`: `425535e772d339bf9f295e7f588059d817b9fa5a` (`1866` lines)
    - `funnel_retries_and_dups.json`: `361a8b9b29540de69005970ecd6c02e6aed114a4` (`469` lines)
    - `jev_cost_approvals_durability.json`: `77d0f12fd15f36de88f766ae82787dfdda74edea` (`327` lines)
    - `local_file_pin_restore_epochs.json`: `95ae1fdfee029ddfd625f8cf057a9f46b629823f` (`451` lines)
    - `passive_missing_capture_flags.json`: `9f8551aeada0a3e8faf21652f307a8801997601e` (`269` lines)
    - `drift_and_q25_cases.json`: `ef6423f79931b0a46fa155df737e884ae1538c91` (`759` lines)
    - `eligibility_matrix.json`: `c7f1b3e756c9290c43702dfd8f46a5cf0b244d8f` (`287` lines)
    - `valid_and_evidence_cases.json`: `5c94e3435a1f7441b110b0c678724df06d366107` (`1146` lines)
    - `manifest_and_rights_cases.json`: `9c56f021fb1dbd2fa04bb124924e78fdb53feb18` (`2514` lines)
    - `revocation_crash_restore_cases.json`: `c0032f3824337ab49cbcb2420b8277eefb6b9a42` (`241` lines)
- **`PRE_FIX_RED` Receipts (`6842edf2:src` copied to `$TEMP/sp6_r22_mut_work/`, zero repo edits):**
  - `PART 1A` (isolated behavioral RED probes `A1`, `B1`, `B2`, `C1`, `D1`): `RC_BEHAVIORAL_RED: 0` (all 5 confirmed pre-fix defects on `6842edf2:src` with verified temp `module.__file__` provenance).
  - `PART 1B` (`6842edf2:src` on `test_sp6_review_round22_ab.py` and `test_sp6_review_round22_cd.py` separately): `round22_ab.py` **exit=1 (`4.97s`), `5 failed in 0.45s`**; `round22_cd.py` **exit=1 (`3.94s`), `3 failed in 0.50s`**.
  - `PART 1C` (`32855fc4:src` clean baseline on both files): **exit=0 (`5.70s`), `8 passed in 1.01s`**.
- **`36/36` Strict Single-Site Mutations on `32855fc4:src` (`cnt == 1` enforced per file, `$TEMP/sp6_r22_mut_work/mut_<ID>/src`, `survived=[]`):**
  - **Stream A (`5/5`):** `R22_A1_work_ctx_unlinked_claim` (`4.22s`), `R22_A2_nom_ref_lookup_repo` (`3.00s`), `R22_A3_nom_ref_lookup_harness` (`3.28s`), `R22_A4_nom_ref_lookup_os` (`2.71s`), `R22_A5_compute_lessons_contradiction` (`3.18s`).
  - **Stream B (`11/11`):** `R22_B1a_discover_handoff_only` (`3.98s`), `R22_B1b_discover_active_only` (`2.56s`), `R22_B2_classify_inactive_rand` (`3.07s`), `R22_B3_simulator_visit_seq` (`3.27s`), `R22_B4a_simulator_arm_ok_nonrand` (`3.32s`), `R22_B4b_simulator_first_show_only_show` (`3.42s`), `R22_B4c_simulator_opt1_react_carryover` (`3.25s`), `R22_B4d_simulator_opt2_react_carryover` (`3.52s`), `R22_B5a_evaluator_zero_holdout_leak_rate` (`3.86s`), `R22_B5b_evaluator_early_peeking` (`4.28s`), `R22_B5c_evaluator_mixed_holdout_leak` (`3.89s`).
  - **Stream C (`12/12`):** `R22_C1_models_unemitted_withdrawn_guard` (`3.20s`), `R22_C2_reconcile_skills_closure` (`3.94s`), `R22_C3_revocation_unemitted_complete` (`3.11s`), `R22_C4_revocation_idempotent_quarantine` (`2.39s`), `R22_C5_revocation_idempotent_rev_map` (`4.12s`), `R22_C6_revocation_warm_o1_conflict` (`3.70s`), `R22_C7_revocation_sec_epoch_hwm` (`3.12s`), `R22_C8_exporter_mandatory_archive_check` (`3.37s`), `R22_C9_app_unpersisted_outcome` (`3.73s`), `R22_C10_app_reconcile_revocation_entries` (`3.74s`), `R22_C11_app_candidate_name_sanitize` (`3.69s`), `R22_C12_app_post_intent_crash_return` (`4.36s`).
  - **Stream D (`8/8`):** `R22_D1_grant_items_limit` (`3.51s`), `R22_D2_models_unique_journal_id` (`3.52s`), `R22_D3a_eval_world_skill_1024` (`3.59s`), `R22_D3b_generate_c6_skill_1024` (`3.61s`), `R22_D4_generator_static_closure_limit` (`3.58s`), `R22_D5_drift_apply_rcpt_prefix` (`3.31s`), `R22_D6_drift_unique_journal_lookup` (`3.40s`), `R22_D7_oracle_issue_grant_verify_apply` (`3.58s`).
- **Commit R22-1 (`32855fc4e758f02d6292ba4c4ff01a30c0198200`) 4-Gate Check (`OVER500=[]`, `INIT_ABSENT=True`, `FORBIDDEN_DIFF=''`):**
  - `uv run --locked ruff check ...` (SP6 `src` + `19` `test_sp6_*.py` suites): `rc=0` (`All checks passed!`)
  - `uv run --locked lint-imports`: `rc=0` (`Contracts: 2 kept, 0 broken`; `Analyzed 211 files, 1327 dependencies`)
  - `uv run --locked mypy ...`: `rc=0` (`Success: no issues found in 30 source files`)
  - `uv run --locked pytest -q tests/architecture/test_imports.py <19 test_sp6_*.py>` (`20` test files total): `rc=0` (**`122 passed, 11 warnings in 25.95s`**; `0` SP6 warnings)
- **Post-Commit-2 Re-Gate:** Re-verified cleanly after `docs/` commit (`git diff 32855fc4e758f02d6292ba4c4ff01a30c0198200..HEAD -- src/ tests/` empty).
