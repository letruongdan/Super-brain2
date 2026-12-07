# SP6 Round-20 Independent Review & Codex Fix Notes (Streams A–D)

**Lifecycle Status:** `fixture green` / `reviewed draft` (remediates all findings from the Round-20 independent `research` subagent `75054a70` and Round-20 Codex CLI stream reviews `A`, `B1`, `B2`, `C`, and `D` audited against Commit 2 candidate `ac4717deaad8c0fd9d249a4650cb30069183434f` / Commit 1 `30a78e81cb9f014c324e0393737969bed4feaf74`; **NOT Milestone M3 completion or real-host execution** per [`2026-10-30-super-brain2-system-design.md`](../superpowers/specs/2026-10-30-super-brain2-system-design.md#175-quy-tắc-tuyên-bố)).

- **Commit 1 (`src/` + `tests/` ONLY):** `63b56f2432021b4df397d10eacc2a6327cb925f8` (`29` files changed in `ac4717d..63b56f24`: `1448 insertions(+), 408 deletions(-)`)
- **Audited Round-20 Baseline:** `ac4717deaad8c0fd9d249a4650cb30069183434f` (code/tests `30a78e81cb9f014c324e0393737969bed4feaf74`)
- **Canonical 11-Lens Reference:** [`.agents/skills/review-lens/SKILL.md`](../../.agents/skills/review-lens/SKILL.md)
- **Pre-existing Constraint Verification:** All `47` SP6 `.py` files strictly `<= 500` lines (`OVER500: []`), `tests/domain/__init__.py` absent (`False`), `tests/domain/test_sp6_review_round7.py`, `src/superbrain/core/`, `src/superbrain/cli/`, `src/superbrain/cli_api/`, and `schemas/` untouched (`FORBIDDEN_DIFF: ''`).

---

## Stream A Findings (`AB-R20-P1-1`, `AB-R20-P2-1`..`AB-R20-P2-4`)

### `AB-R20-P1-1`: Causal Labeling Permitted Contradictory `quality_gates_passed=True` with Non-Empty `failure_reasons`

#### 1. Invariant
A causal benefit summary or report must reject any contradictory input where `quality_gates_passed=True` coexists with non-empty `failure_reasons` and must never emit `"nhân quả"` when any mandatory gate failure reason is present.

#### 2. Sibling Sweep
Checked [`LessonBenefitInput`](../../src/superbrain/domain/measurement/metrics/models.py#L404-L432), [`_compute_lessons`](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L278), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), and [`jev_cost_approvals_durability.json`](../../tests/fixtures/sp6/metrics/jev_cost_approvals_durability.json): added `__post_init__` fail-closed invariant check at `models.py:429-432` (pre-R30 line 436) rejecting `self.quality_gates_passed and self.failure_reasons`, added `and not item.failure_reasons` defense-in-depth inside `_compute_lessons` (`metrics/__init__.py:257-268`) for non-positive/mutated direct DTO inputs, and verified `sp6_report.py` forwards both fields into `LessonBenefitInput`. Checked upstream Stream B [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L325-L355) which already derives `causal_claim_permitted` solely from `all(c.passed for c in checks)`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure benefit validation and causal label computation. |
| 2. Restore, rollback and migration rewind state | holds | Epoch and restore gates remain unchanged on `LessonBenefitInput`. |
| 3. Old binaries, old data, version fences | holds | Dict/JSON parser `build_sp6_metrics_report_from_dict` constructs `LessonBenefitInput`, triggering `__post_init__`. |
| 4. Every path to the same invariant | fixed here | Both `LessonBenefitInput.__post_init__` (`models.py:436`) and `_compute_lessons` (`metrics/__init__.py:257-258`) enforce consistency. |
| 5. Concurrency, shutdown and cutoffs | holds | Pure deterministic computation over snapshot inputs. |
| 6. Authority, identity and scope | holds | Requires verified `multi_user`, sample floor `>= 30/arm`, `quality_gates_passed`, and empty `failure_reasons`. |
| 7. Fail closed at limits and on the unknown | fixed here | Contradictory `(quality_gates_passed=True, failure_reasons=('err',))` raises `BrainError(INVALID_INPUT)`; neutral CI touching `0` remains permitted `"nhân quả"`. |
| 8. What actually left, and to whom | holds | Error output stays static enum/reason without leaking raw inputs. |
| 9. The world outside the daemon | not applicable | No OS/filesystem I/O. |
| 10. Evidence and oracles | fixed here | Tested in [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L73-L94) and isolated by mutations `R20_A1` and `R20_A2`. |
| 11. The document agrees with itself | fixed here | Sample C and [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) aligned with `quality_gates_passed=False` on `lesson-failed-gate`. |

---

### `AB-R20-P2-1`: Unlinked `AgentSkillClaim` (`delivery_id=None`) Bypassed `mode=discover` Exclusion Rule

#### 1. Invariant
Agent self-report claims without a `delivery_id` must still exclude `task_id`s whose only deliveries are `mode=discover`, while continuing to admit unlinked claims on `mode=work` and mixed `work`+`discover` tasks.

#### 2. Sibling Sweep
Checked [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py#L224-L345) across all five funnel paths: (1) `selected`, `served`, `read_ack` (`work` deliveries only), (2) `agent_claims` (`delivery_id` bound via `valid_nom_ids` / `valid_nom_task_refs`, and `delivery_id=None` checked against `disc_only_tasks` at `L224,L303`), (3) `observed_uses` (checked against 5-tuple `valid_nom_task_refs` at `L231,L249,L340`), and (4) explicit non-MCP `read_acks` / unattributed local digests (already isolated in separate counters). Updated `sp6-metrics-report-oracle.md` and added [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L96-L150).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Read-side aggregation over immutable log inputs. |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple `SkillRef` epoch isolation preserved across all funnel levels. |
| 3. Old binaries, old data, version fences | holds | Supports both linked `delivery_id` and legacy `delivery_id=None` claims safely. |
| 4. Every path to the same invariant | fixed here | Linked claims require non-discover `Delivery`; unlinked claims exclude `disc_only_tasks` (`calculator.py:224,303`). |
| 5. Concurrency, shutdown and cutoffs | holds | Mixed `work`+`discover` tasks retain `work` eligibility without order sensitivity. |
| 6. Authority, identity and scope | holds | Claims cannot manufacture `observed` or upgrade funnel tiers past unlinked claim scope. |
| 7. Fail closed at limits and on the unknown | fixed here | `discover`-only task unlinked claims yield `0` `agent_claimed` rather than creating spurious slices. |
| 8. What actually left, and to whom | holds | Explicit non-MCP reads remain separate from MCP funnel levels. |
| 9. The world outside the daemon | not applicable | Pure aggregation over delivery/claim/observation inputs. |
| 10. Evidence and oracles | fixed here | Verified on `discover`-only, `work`-only, mixed `work`+`discover`, and 5-tuple `repo`/`harness`/`os` twin tests (`R20_A3` + `M8`). |
| 11. The document agrees with itself | fixed here | [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md) §2/§7 matches exact `disc_only_tasks` rule. |

---

### `AB-R20-P2-2`, `AB-R20-P2-3`, `AB-R20-P2-4`: Stream A Doc/Fixture Boundaries, `M8` Dual-Site Mutation Precision & `PRE_FIX_RED` Receipt Hygiene

#### 1. Invariant
Metrics fixtures, handover ledger summaries, `PRE_FIX_RED` behavioral vs constructor failures, and isolated mutation receipts must accurately describe the executed boundary predicates, mutated lines, runner commands, and artifact SHAs.

#### 2. Sibling Sweep
Checked `jev_cost_approvals_durability.json`, `sp6-metrics-report-oracle.md` Sample C, `sp6-holdout-design.md:114`, and `sp6-handover-ledger.md`: fixed `jev_cost_approvals_durability.json` (`lesson-small-n` cleanly isolates `control_n=25 < 30` with explicit note distinguishing `insufficient_data` vs `unavailable` on missing estimate/CI), fixed `(0, 1)` propensity boundary text (`0.0`/`1.0` rejected, interior `1e-13`/`1.0 - 5e-13` accepted) and separated `holdout_leakage_count = 0` + `inactive_leakage_count = 0` in `D-H6`, regenerated Sample C verbatim from `build_sp6_metrics_report_from_dict` (`test_sp6_review_round16.py` passes `11/11`), updated `M8` to explicitly mutate BOTH `calculator.py:249` (5-tuple add) and `calculator.py:340` (5-tuple lookup) proving all 3 axes (`repo_id`, `harness_id`, `os_name`), and separated `PART 1A` pure behavioral RED probes on `ac4717d:src` from `PART 1B` schema-compatibility vs behavioral failures.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Documentation, fixture, and verification-receipt alignment. |
| 2. Restore, rollback and migration rewind state | holds | Sample C & fixtures match current `restore_epoch` schema verbatim. |
| 3. Old binaries, old data, version fences | fixed here | `PART 1A` runs signature-compatible probes directly against `ac4717d:src` alongside `PART 1B`. |
| 4. Every path to the same invariant | fixed here | `M8` mutates both write (`calculator.py:249`) and read (`calculator.py:340`) sites of `valid_nom_task_refs`. |
| 5. Concurrency, shutdown and cutoffs | not applicable | Reporting & receipt hygiene. |
| 6. Authority, identity and scope | holds | All `repo_id`, `harness_id`, and `os_name` mismatch twins fail `observed` attribution cleanly. |
| 7. Fail closed at limits and on the unknown | fixed here | Missing estimate/CI stays `unavailable`; `control_n < 30` isolates sample floor as `insufficient_data`. |
| 8. What actually left, and to whom | holds | Receipts use `$TEMP/...` paths with zero non-portable host leakage. |
| 9. The world outside the daemon | holds | All gate and mutation receipts record exact argv, versions, module `__file__`, and `git hash-object` SHAs. |
| 10. Evidence and oracles | fixed here | `M8` kills `2` failures (`round19_ab.py:152` + `round20_ab.py:141`); `PART 1A` + `PART 1B` + `c1-r20-gates.txt` complete. |
| 11. The document agrees with itself | fixed here | Sample C, `D-H6`, `(0, 1)` propensity rules, `M8` description, and Ledger `§1`–`§6` agree 1-to-1. |

---

## Stream B Findings (`B1-R20-P1-1`..`B1-R20-P2-4`, `B2-R20-P1-1`..`B2-R20-P2-5`, `75054a70 P2-2`)

### `B1-R20-P1-1` / `B2-R20-P1-2`: Per-Delivery Envelope `delivery_sequence` & Duplicate `(task_id, delivery_sequence)` Collisions

#### 1. Invariant
Every `DeliveryHoldoutRecord` must map to a single consistent `delivery_sequence` across all observations sharing `delivery_id`, and distinct `delivery_id`s within the same `task_id` must never share a `delivery_sequence`.

#### 2. Sibling Sweep
Checked [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L171-L240), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L443-L450), and [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py#L200-L225): added `obs.delivery_sequence` to the per-`delivery_id` envelope tuple at `_classify.py:192` and added `task_seq_delivs` collision detection at `_classify.py:195-196,221-225` marking all involved refs in `inconsistent_refs` + `inconsistent_task_assignment`; verified `HoldoutSimulator` assigns strictly monotonic `self._delivery_seq` per Delivery across `WORK` and `DISCOVER` while `replayed_from_idempotency` preserves original sequence.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Idempotent replay preserves original `delivery_sequence`. |
| 2. Restore, rollback and migration rewind state | holds | Sequence checks isolate cleanly per `LessonRef` (`4-tuple`) and `task_id`. |
| 3. Old binaries, old data, version fences | holds | `delivery_sequence: int | None` checked safely when supplied; `None` caught by chronology check when required. |
| 4. Every path to the same invariant | fixed here | Option (i) and Option (ii) multi-lesson observations share the same `delivery_id` envelope & sequence check. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Duplicate `(task_id, delivery_sequence)` across two `delivery_id`s fails closed (`_classify.py:221-225`). |
| 6. Authority, identity and scope | fixed here | `delivery_id` binds uniformly to `(task_id, seed, policy_version, policy_mode, prepare_task_mode, delivery_sequence)`. |
| 7. Fail closed at limits and on the unknown | fixed here | `delivery_sequence` validates `require_positive_int`; conflicting or missing sequences fail assignment integrity. |
| 8. What actually left, and to whom | holds | Inconsistent `HOLDOUT` + `delivered=True` rows still increment `holdout_item_delivered`. |
| 9. The world outside the daemon | not applicable | Pure domain validation. |
| 10. Evidence and oracles | fixed here | Tested across Option (ii) split-sequence & duplicate `(task_id, seq)` cases in [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L176-L233). |
| 11. The document agrees with itself | fixed here | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) §2–§5 reflects `delivery_sequence` envelope & uniqueness. |

---

### `B1-R20-P1-2` / `B2-R20-P1-3`: Task-Level `WORK COMPLETE` Outcome Conflicts Propagation & Post-Window Outcome Exclusion

#### 1. Invariant
When eligible in-window `WORK COMPLETE` observations on a `task_id` disagree on outcome, every `WORK` lesson cohort referencing that `task_id` (including `MISSING`/`PARTIAL` rows) must receive `conflicting_task_outcomes` and forfeit `"nhân quả"`, while out-of-window (`within_outcome_window=False`) observations must neither trigger outcome conflicts nor pollute secondary diagnostics.

#### 2. Sibling Sweep
Checked [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py#L72-L100), [`audit_batch_delivery_consistency`](../../src/superbrain/domain/measurement/holdout/_classify.py#L206-L232), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py): restricted `in_win_rows` inside `normalize_task_trial` (`_classify.py:75`) so out-of-window rows are excluded BEFORE computing `complete_outcomes` conflicts or `_merge_opt_bool` (`repeat_error`/`user_correction`), filtered `task_complete_outcomes` by `obs.within_outcome_window and obs.observation_completeness is ObservationCompleteness.COMPLETE` (`_classify.py:208-210`), and propagated `conflicting_task_outcomes` to ALL `task_all_work_refs[tid]` (`_classify.py:207,229-231`), independent of per-ref valid `COMPLETE` checks.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Outcome completeness `MISSING`/`PENDING`/`PARTIAL` remains non-terminal. |
| 2. Restore, rollback and migration rewind state | holds | Isolated cleanly per `task_id` and `LessonRef`. |
| 3. Old binaries, old data, version fences | holds | Existing fixtures & Round-18 twins stay green. |
| 4. Every path to the same invariant | fixed here | Both `normalize_task_trial` and `audit_batch_delivery_consistency` gate conflict checks on `within_outcome_window`. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Post-window observations (`within_outcome_window=False`) cannot poison in-window outcomes or diagnostics (`R20_B6`). |
| 6. Authority, identity and scope | holds | Conflicting `WORK` outcome invalidates all `WORK` refs on the task including `MISSING`/`PARTIAL` cohorts (`_classify.py:229-231`). |
| 7. Fail closed at limits and on the unknown | fixed here | Any conflicting cohort loses `"nhân quả"` immediately (`pipeline_assignment_invalid`). |
| 8. What actually left, and to whom | holds | Exposure & contamination gates remain intact. |
| 9. The world outside the daemon | not applicable | Pure batch evaluation logic. |
| 10. Evidence and oracles | fixed here | Verified in `test_sp6_review_round20_ab.py` and isolated by mutations `M7` and `R20_B6`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` `D-H4` and Lens `#5` table. |

---

### `B1-R20-P1-3` / `B2-R20-P1-1` / `75054a70 P2-2`: Inactive Latch Replay vs New-Delivery Clamp & `non_rand_rows` Chronology

#### 1. Invariant
Once a `(task_id, lesson_ref)` becomes `INELIGIBLE_INACTIVE` in `WORK`, every new Delivery must keep it clamped to `INELIGIBLE_INACTIVE`, `replayed_from_idempotency=True` retries must return the preserved historical record unchanged, and evaluator chronology must verify `max(work.delivery_sequence) < min(inactive.delivery_sequence)` across BOTH randomized and non-randomized (`non_focal`, `excluded`, `skill`) `WORK` observations.

#### 2. Sibling Sweep
Checked [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py#L113-L315), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L240-L289), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L435-L450), [`test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py#L140-L165), [`test_sp6_review_round15.py`](../../tests/domain/test_sp6_review_round15.py), and [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py): updated `audit_inactive_chronology` (`_classify.py:266`) and its `evaluator.py:447` caller to inspect BOTH `by_lesson_task` and `non_rand_rows` (including `non_focal`, `excluded`, `skill`, excluding `discover`), supplied lawful `delivery_sequence` ordering (`non_focal(seq=1) -> inactive(seq=2)`) in `test_sp6_review_round18.py`, verified `replayed_from_idempotency=True` vs new Delivery inactive clamping (`consistent_with_prior_task_delivery=False, carryover_detected=False`) in `simulator.py`, and clarified the historical replay vs new-delivery invariant in `sp6-holdout-design.md:111`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Idempotency retry returns historical Delivery with `replayed_from_idempotency=True` without mutating history. |
| 2. Restore, rollback and migration rewind state | holds | `_task_inactive_refs` keys full `(task_id, LessonRef)` including `revision_epoch`. |
| 3. Old binaries, old data, version fences | holds | `delivery_sequence=None` on `WORK` alongside `INELIGIBLE_INACTIVE` fails closed in evaluator. |
| 4. Every path to the same invariant | fixed here | `audit_inactive_chronology` (`_classify.py:266`, `evaluator.py:447`) covers `non_focal`, `excluded`, and `skill` alongside randomized arms (`R20_B3`). |
| 5. Concurrency, shutdown and cutoffs | holds | Chronology enforced strictly via `< min(inact.delivery_sequence)` independent of batch row order. |
| 6. Authority, identity and scope | holds | `_assign_option_i` (`L270`) and `_assign_option_ii` (`L302`) clamp reactivated items uniformly (`M6`). |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `delivery_sequence` or `seq >= min_inact` across `non_rand_rows` fails `pipeline_assignment_integrity`. |
| 8. What actually left, and to whom | holds | Any `delivered=True` or exposure on `inactive` triggers `inactive_leakage_count > 0`. |
| 9. The world outside the daemon | not applicable | Pure domain simulator & evaluator. |
| 10. Evidence and oracles | fixed here | Positive/negative twins for `non_focal`, `excluded`, `skill`, `discover`-safe ordering, and `replayed_from_idempotency` verified (`R20_B3`). |
| 11. The document agrees with itself | fixed here | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`L111`) explicitly distinguishes historical replay vs new-delivery clamp. |

---

### `B1-R20-P1-4`: Mid-Task Prior Exposure Before Lesson's First Randomization Missed by Carryover Cooldown

#### 1. Invariant
Cooldown carryover for `(task_id, lesson_ref)` must inspect prior-task `SHOW` deliveries occurring strictly before that `(task_id, lesson_ref)`'s first randomized or `SHOW` evaluation sequence, isolated per `lesson_ref`, while initial and reactivated `INELIGIBLE_INACTIVE` candidates never emit `carryover_detected=True`.

#### 2. Sibling Sweep
Checked [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py#L94-L333) across Option (i) (`_assign_option_i`), Option (ii) (`_assign_option_ii`), `_first_deliv_seq` vs `_lesson_task_first_eval`/`_lesson_task_first_show`, and `_has_carryover`: replaced task-level `first_deliv` cutoff with per-`(task_id, ref)` `_lesson_task_first_eval` / `_lesson_task_first_show` cutoff (R20 lines 137-155), passed explicit `carryover_detected=False` for both initial and reactivated `INELIGIBLE_INACTIVE` (R20 lines 79, 275, 307), and added interleaved `T1`/`T2` multi-lesson tests in `test_sp6_review_round20_ab.py:235-274`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Idempotency retries replay stored `carryover_detected` untouched. |
| 2. Restore, rollback and migration rewind state | holds | Per-ref tracking keys full `LessonRef` (`lesson_id`, `revision_epoch`, `revision`, `digest`). |
| 3. Old binaries, old data, version fences | holds | `_lesson_show_deliv_seqs` respects `checkout_id` / `principal_id` boundaries per simulator policy. |
| 4. Every path to the same invariant | fixed here | Both Option (i) and Option (ii) call `_has_carryover` against per-lesson first eval/show sequence (`R20_B4a`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Interleaved T1->T2 where T1 exposes `ref` after T2's unrelated Delivery 1 but before T2 randomizes `ref` flags carryover. |
| 6. Authority, identity and scope | holds | Carryover tracking is isolated per `LessonRef` (`R20_B4a`) and zeroed on `INELIGIBLE_INACTIVE` (`R20_B4b`). |
| 7. Fail closed at limits and on the unknown | holds | Prior-task `INELIGIBLE_INACTIVE` exposure never triggers false carryover (`R20_B4b`). |
| 8. What actually left, and to whom | holds | Only actual `SHOW` (`delivered=True`) deliveries enter `_lesson_show_deliv_seqs`. |
| 9. The world outside the daemon | not applicable | Pure domain state machine. |
| 10. Evidence and oracles | fixed here | Verified by interleaved carryover & inactive isolation tests (`R20_B4a`, `R20_B4b`). |
| 11. The document agrees with itself | fixed here | `sp6-holdout-design.md` `§2`/`§5` matches runtime `carryover_detected=False` on clamped inactive rows. |

---

### `B1-R20-P1-5` / `B2-R20-P2-1`: Zero Leakage Floor in `QualityGateConfig` & `HOLDOUT delivered=True` with `ExposureEvidence.UNKNOWN`

#### 1. Invariant
When holdout policy requires zero contamination, `QualityGateConfig` must forbid positive leakage tolerances (`max_holdout_exposure_leakage_rate > 0.0`) and `evaluate_holdout_batch` must count `HOLDOUT` rows with either non-`UNKNOWN` exposure OR `delivered=True` as holdout leakage.

#### 2. Sibling Sweep
Checked [`QualityGateConfig`](../../src/superbrain/domain/measurement/holdout/models.py#L463-L497), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L173-L350), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L198-L319), and [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py): added `self.max_holdout_exposure_leakage_rate != 0.0` guard (`models.py` `L460-L495`), updated `holdout_leak_cnt` predicate at `evaluator.py` to `(t.exposure_evidence is not ExposureEvidence.UNKNOWN or t.delivered)`, updated `leak_ok` (`evaluator.py`) to require `leakage_cnt == 0 and inactive_leak_cnt == 0` while reporting exact `format_probability_or_rate` (fixing near-`1.0` `.17g` precision at `_classify.py` `L307-L319` / `evaluator.py`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Contamination accounting is invariant to retry order. |
| 2. Restore, rollback and migration rewind state | not applicable | Statistical & gate threshold validation. |
| 3. Old binaries, old data, version fences | holds | Schema defaults remain `0.0` so valid serialized configs continue passing. |
| 4. Every path to the same invariant | fixed here | `QualityGateConfig` (`models.py:490`) and `evaluator.py:299,328` both enforce zero holdout + inactive leakage. |
| 5. Concurrency, shutdown and cutoffs | holds | Independent per-lesson evaluation preserves exact per-task `leak_tasks` count. |
| 6. Authority, identity and scope | holds | Contamination on either `HOLDOUT` (`exposure != UNKNOWN or delivered`) or `inactive` blocks `"nhân quả"`. |
| 7. Fail closed at limits and on the unknown | fixed here | Positive `max_holdout_exposure_leakage_rate` fails `BrainError`; near-1 rates (`1.0 - 2**-53`) format distinctly from `"1"`. |
| 8. What actually left, and to whom | fixed here | Physical `delivered=True` in `HOLDOUT` even with `ExposureEvidence.UNKNOWN` increments `holdout_leakage_count` (`R20_B2`). |
| 9. The world outside the daemon | not applicable | Pure evaluation math. |
| 10. Evidence and oracles | fixed here | Isolated by `R20_B1` (`QualityGateConfig(0.05)`) and `R20_B2` (`delivered=True, UNKNOWN` twin). |
| 11. The document agrees with itself | fixed here | [`sp6-holdout-design.md`](../design/sp6-holdout-design.md) (`D-H6` / `L84`) and Ledger `D-H6` state `holdout_leakage_count = 0` & `inactive_leakage_count = 0`. |

---

### `B1-R20-P2-1`..`P2-4` / `B2-R20-P1-4`, `P2-2`..`P2-5`: `DISCOVER` Handoff Lifecycle, Permutation Determinism, Strict Seed Check, Oracle Fidelity & Doc Alignment

#### 1. Invariant
`DISCOVER` delivered observations must carry `lifecycle_state == ACTIVE`, `deterministic_unit_float` must require strict `int` `seed`, `normalize_task_trial` must sort with full tie-break keys for permutation invariance, holdout parity suites must forward all fields and check `case_id` uniqueness/`deployment_mode`/`invariants`, and design/DTO/ledger must agree on exact rules.

#### 2. Sibling Sweep
Audited [`HoldoutPolicyConfig`](../../src/superbrain/domain/measurement/holdout/models.py#L214-L234), [`DeliveryHoldoutRecord`](../../src/superbrain/domain/measurement/holdout/models.py#L317-L371), [`HoldoutTrialObservation`](../../src/superbrain/domain/measurement/holdout/models.py#L375-L431), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L48-L286), [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py#L39-L329), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py#L105-L125), [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py), and [`sp6-holdout-design.md`](../design/sp6-holdout-design.md):
- Added `lifecycle_state: LessonLifecycleState | None = None` on `CandidateAssignment` and `HoldoutTrialObservation`, populated `lifecycle_state=c.lifecycle_state` in `simulator.py`, and rejected non-`ACTIVE` or `None` `lifecycle_state` on `DISCOVER` handoffs (`_classify.py:123` + `OUT_OF_SCOPE_DISCOVER` constructor guard in `models.py`).
- Added `if type(seed) is not int: raise BrainError(...)` in `deterministic_unit_float` (`simulator.py:41`) while keeping 53-bit `(digest >> 11) / float(1 << 53)` `[0.0, 1.0)` formula pinned.
- Extended `normalize_task_trial` tie-break key (`_classify.py:46-55`) with full deterministic fields (`delivery_id`, `delivery_sequence`, `arm`, `delivered`, `policy_version`, `policy_mode`, `seed`, ...).
- Synced `D-H6`/`D-H8` in `sp6_holdout_report.py` with `sp6-holdout-design.md` (`inactive_leakage_count = 0`, finite `raw_p_value` family), updated `test_sp6_holdout_oracle.py` (`_parse_observation` forwards `delivery_sequence`, `consistent_with_prior_task_delivery`, `lifecycle_state`; pre-comprehension `case_id` uniqueness across option/causal/edge fixtures; `expected.invariants`; per-case `deployment_mode`), and fixed `(0, 1)` propensity boundary text in `sp6-holdout-design.md:114`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Replay preserves `lifecycle_state` and `delivery_sequence`. |
| 2. Restore, rollback and migration rewind state | holds | Permutation order independence verified across all conflict rows. |
| 3. Old binaries, old data, version fences | holds | Strict `type(seed) is int` rejects `bool`/`str`/`float` before hashing. |
| 4. Every path to the same invariant | fixed here | Permutations yield byte-identical domain & DTO reports (`test_sp6_review_round20_ab.py`). |
| 5. Concurrency, shutdown and cutoffs | holds | Full tie-break sort eliminates arrival-order ambiguity. |
| 6. Authority, identity and scope | fixed here | `DISCOVER` delivered observations fail closed unless `kind=HANDOFF` AND `lifecycle_state=ACTIVE` (`R20_B5`). |
| 7. Fail closed at limits and on the unknown | fixed here | Missing `lifecycle_state`, `DORMANT`/`REVOKED` handoff, and `1.0 - 2**-53` near-1 formatting handled cleanly. |
| 8. What actually left, and to whom | fixed here | Only `ACTIVE` `HANDOFF`s can have `delivered=True` in `DISCOVER`; non-active handoffs fail closed (`discover_unverified_or_inactive_handoff`). |
| 9. The world outside the daemon | not applicable | Pure domain simulator & oracle. |
| 10. Evidence and oracles | fixed here | Oracle suite forwards all new fields, checks exact fixture counts (`2`, `9`, `4`) & uniqueness; `R20_B5` kills lifecycle bypass. |
| 11. The document agrees with itself | fixed here | `sp6_holdout_report.py` `D-H6`/`D-H8`, `sp6-holdout-design.md`, and Ledger §2/§5/§6 agree verbatim. |

---

## Stream C Findings (`C-R20-P1-1`..`C-R20-P2-4`, `75054a70 P2-1` & `P2-3`)

### `C-R20-P1-1` & `C-R20-P1-2`: Multi-Epoch Marker Deficit Recovery & Warm-Restore `repo_policies` Regression Merge

#### 1. Invariant
Policy-store restore must preserve `epoch_regressed = restored.security_epoch < lock.security_epoch_hwm` across multi-epoch marker deficits, require recovered markers covering at least the lost epoch delta (`added_marker_count >= required_new_markers`) before clearing `security_markers_unverified`, and merge `repo_policies` conservatively (`AND`) while latching `reconciliation_required` if backup would re-enable egress or re-introduce dropped policies.

#### 2. Sibling Sweep
Checked [`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L371-L499), [`merge_conservative_repo_policies`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L33-L47), [`validate_recovery_markers`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L129-L152), [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py), and [`test_sp6_review_round19_cd.py`](../../tests/domain/test_sp6_review_round19_cd.py): implemented `repo_policies_regressed` + `merge_conservative_repo_policies` in `_reconcile.py` & `revocation.py`, updated `restore_policy_store` ([`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L395-L442)) to keep `min(live.security_epoch, backup.security_epoch)` whenever `markers_lost`, enforced `epoch_regressed` requiring `added_marker_count >= required_new_markers` (`_reconcile.py`), and aligned multi-epoch recovery expectations in `test_sp6_review_round19_cd.py` and `test_sp6_review_round20_cd.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Latches stay set across repeated restore cycles (`warm -> warm`, `cold -> warm`). |
| 2. Restore, rollback and migration rewind state | fixed here | `sec_epoch = min(...)` preserves `epoch_regressed` across consecutive warm restores; `R20_C1` enforces multi-marker count. |
| 3. Old binaries, old data, version fences | holds | Schema version checks run before restore or merge mutations. |
| 4. Every path to the same invariant | fixed here | Both `provider_egress` and `public_export_allowed` and dropped-policy re-introduction merge conservatively via `AND`. |
| 5. Concurrency, shutdown and cutoffs | holds | `sync_lock_security_hwm` keeps `security_epoch_hwm` monotonic on `writer.lock`. |
| 6. Authority, identity and scope | fixed here | Warm backup with relaxed egress cannot reopen repo egress without owner approval (`R20_C2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Partial marker supply (`added_marker_count < required_new_markers`) keeps egress blocked (`INTEGRITY_FAILURE`). |
| 8. What actually left, and to whom | holds | No export permitted while `reconciliation_required` or `security_markers_unverified`. |
| 9. The world outside the daemon | not applicable | Policy-store recovery model. |
| 10. Evidence and oracles | fixed here | Verified by multi-epoch deficit & repo-policy regression twins (`R20_C1`, `R20_C2`). |
| 11. The document agrees with itself | fixed here | `sp6-public-bundle-revocation.md` §5.1–§5.2 and Case 104 describe both mechanisms accurately. |

---

### `C-R20-P1-3` & `C-R20-P1-4`: Sequence-Disambiguated Reconciliation Mapping, Digest Verification, `unemitted_sequences` & Duplicate Seq Guard

#### 1. Invariant
Reconciliation must disambiguate `PublicSkillId` collisions across sequences using verified raw `source_digest` / `skill_ref.digest` mappings, reject duplicate `bundle_sequence` in retained `export_intents`, and support contiguous recovery of intent-committed but unemitted sequences via explicit `unemitted_sequences` (`unemitted.invalid`/`unemitted.withdrawn`).

#### 2. Sibling Sweep
Checked [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L235-L312), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L102-L316), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L347-L390), and `exporter.py`: added `_verify_candidate_digests` (`_sp6_bundle_helpers.py` `L235-L240`) + `match_known_export_records_by_sequence` (`L286-L312`), added `known_records_by_sequence` and `unemitted_sequences` into `reconcile_subject_id` and `reconcile_policy_exports` (`_reconcile.py`), and added duplicate `bundle_sequence in by_seq` rejection at `_reconcile.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | `unemitted_sequences` allows clean contiguous gap closure (`unemitted.invalid/withdrawn`) after intent-only crashes. |
| 2. Restore, rollback and migration rewind state | fixed here | Retained intent vs unemitted sequence collisions fail closed (`INTEGRITY_FAILURE`). |
| 3. Old binaries, old data, version fences | holds | Strict positive `int` sequence keys enforced across `known_records_by_sequence` and `unemitted_sequences`. |
| 4. Every path to the same invariant | fixed here | `_verify_candidate_digests` verifies raw resource & `SkillRef` digests before reconciliation matching just like staging. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Duplicate `bundle_sequence` in `export_intents` raises `INTEGRITY_FAILURE` (`_reconcile.py:258`, `R20_C3`). |
| 6. Authority, identity and scope | fixed here | Shared `PublicSkillId` across two sequences binds each sequence independently to its exact `SkillRef`. |
| 7. Fail closed at limits and on the unknown | fixed here | Conflicts between `unemitted_sequences` and observed manifests/retained intents fail closed. |
| 8. What actually left, and to whom | holds | Revoking one sequence's `SkillRef` keeps derived `PublicSkillId` revocations accurate without cross-polluting the other. |
| 9. The world outside the daemon | not applicable | Domain reconciliation model. |
| 10. Evidence and oracles | fixed here | Verified by shared-`PublicSkillId`, dup-seq (`R20_C3`), `unemitted_sequences`, and bad-digest tests (`round20_cd.py`). |
| 11. The document agrees with itself | fixed here | `sp6-public-bundle-revocation.md` §5.1–§5.2 matches exact parameter & outcome names. |

---

### `C-R20-P1-5`, `C-R20-P1-6`, `C-R20-P2-1`..`P2-4`, `75054a70 P2-1` & `P2-3`: Publish Outcomes, Full Privacy Parity, Readiness/Dest Sanitization & Stream C Oracle/Receipt Fixes

#### 1. Invariant
Public bundle publish outcomes must accurately reflect persistence/emission/completion state (`intent_unpersisted_unemitted`, `maybe_exported_unconfirmed`, `maybe_exported_after_crash`), every manifest/ledger/readiness inspection surface must enforce archive-level strict privacy and valid destination syntax before reflection, and Case 104 tests/docs must isolate exact guards without hiding behind upstream errors or stale line citations.

#### 2. Sibling Sweep
Checked [`skill_publish_subject_id`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L127-L148), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L81-L359), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L244-L400), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), [`test_sp6_review_round20_cd.py`](../../tests/domain/test_sp6_review_round20_cd.py), and [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md):
- Updated `publish_approved_bundle` & `publish_public_bundle_checked`: boolean `emit_fn(...) is False` -> `maybe_exported_unconfirmed` (R20 pre-extraction `exporter.py:486`, `sp6_public_bundle.py:438`, `R20_C4`; HEAD [`exporter.py`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L332-L391), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L244-L329)); `emit_fn=None` without `on_intent_committed` -> `intent_unpersisted_unemitted` (R20 line `436`; superseded in R31 by mandatory `pre_emit_state_fn`); `on_export_completed` raising any `Exception` (including `BrainError` or `RuntimeError`) caught (R20 `exporter.py:490-493`; HEAD [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L348-L425)) -> `maybe_exported_after_crash` with `export_id` preserved (`R20_C6`), while direct `emit_fn` exceptions propagate with durable `MAYBE_EXPORTED` intent per existing contract (`test_sp6_review_round2.py:137-147`).
- Brought `are_observed_manifests_privacy_clean` (R20 `_sp6_bundle_helpers.py:85-136`; HEAD [`are_observed_manifests_privacy_clean`](../../src/superbrain/application/_sp6_bundle_helpers.py#L265-L315)) to full parity with `_sp6_bundle_privacy.assert_archive_privacy_clean` (`bundle_license`, `published_at`, `require_destination`, stripped `parts[2]` suffix paths, resource `license_spdx`/`attribution`, revocation `revoked_at`, `additional_revoked_public_ids`); cleared `rev_ids` alongside `pub_ids` on leak in `reconcile_public_bundle_history` (R20 line `493`; HEAD [`reconcile_public_bundle_history`](../../src/superbrain/application/sp6_public_bundle.py#L396-L440), `R20_C5`); enforced `require_destination` inside `safe_rejected_destination` ([`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L187-L203)); redacted leaked skill names in `inspect_public_bundle_readiness` (R20 line `315`; HEAD [`inspect_public_bundle_readiness`](../../src/superbrain/application/sp6_public_bundle.py#L110-L191)); unified `commit_export_intent` HWM skew error to `RejectCode.RECONCILIATION_REQUIRED` ([`revocation.py`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L259-L285); `exporter.py:140` at R20 was `_require_export_ready`).
- Added `_scenarios_by_id` pre-comprehension uniqueness check in `test_sp6_public_bundle_oracle.py`, isolated `known_candidates` in gap/conflict tests, isolated burned-nonce `APPROVAL_INVALID` test on seq 3, wired recording `emit_fn` + `trace` checks on publish cases, fixed historical R20 `exporter.py:445` citation (`M1`), and updated `sp6-public-bundle-revocation.md` §5.1–§8.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Unpersisted unemitted, unconfirmed `False`, post-emit `on_export_completed` error (`R20_C4`, `R20_C6`), and `emit_fn` crash propagation behave cleanly. |
| 2. Restore, rollback and migration rewind state | holds | HWM skew raises `RECONCILIATION_REQUIRED` consistently across staging, readiness, pre-publish, and direct `commit_export_intent`. |
| 3. Old binaries, old data, version fences | holds | Schema version fences checked before any mutation. |
| 4. Every path to the same invariant | fixed here | `_sp6_bundle_helpers.are_observed_manifests_privacy_clean` matches `assert_archive_privacy_clean` field-for-field (`75054a70 P2-1`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Burned nonce replay isolated on seq 3 (`APPROVAL_INVALID`), and duplicate-free `_scenarios_by_id` enforced before dict comprehension (`75054a70 P2-3`). |
| 6. Authority, identity and scope | fixed here | `safe_rejected_destination` validates syntax + privacy; readiness redacts blocked internal names (`<redacted-skill>`). |
| 7. Fail closed at limits and on the unknown | fixed here | Non-bool `emit_fn` `False`, missing persistence hook, HWM skew, and malformed paths all fail closed. |
| 8. What actually left, and to whom | fixed here | Leaking manifests suppress `destination`, `public_skill_ids`, AND `revoked_public_ids` (`R20_C5`); ledger sanitizes every displayed field. |
| 9. The world outside the daemon | holds | External emission outcomes accurately report unconfirmed vs crash vs published. |
| 10. Evidence and oracles | fixed here | Isolated tests & mutations `M1`, `M9` (`_sp6_bundle_privacy.py:188`), `R20_C4`..`C6` verify every branch cleanly; `exporter.py:445` citation verified. |
| 11. The document agrees with itself | fixed here | [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md) §5.1–§8 aligned with code & Case 104 tests. |

---

## Stream D Findings (`D-R20-P1-1`, `D-R20-P1-2`, `D-R20-P2-1`..`D-R20-P2-5`, `75054a70 P2-3`)

### `D-R20-P1-1` & `D-R20-P1-2`: Authoritative `PolicySnapshot.active_recovery_grants`, `approval_receipt_id`, and Full Payload Binding on `RecoveryGrant`

#### 1. Invariant
Phase-3 recovery authorization must bind the approved proposal's full payload and verified `approval_receipt_id` (store, owner, revision, resource closure incl. `skill_scope`, targets, action, scope, trust generation, active flag) AND validate that the `RecoveryGrant` exists in `live.policy.active_recovery_grants`, never trusting caller-minted or ended grants.

#### 2. Sibling Sweep
Checked [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py#L14-L55), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L184-L248), [`PolicySnapshot`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L331-L369), [`GeneratedProposalRecord`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L451-L478) & [`PhaseOutcome`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L480-L498), [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L248-L469), and [`sp6_proposals.py`](../../src/superbrain/application/sp6_proposals.py): added `approval_receipt_id` minted at Phase-2 `approve_proposal`, expanded `RecoveryGrant` ([`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py#L14-L55)) with `store_id`, `owner_id`, `subject_revision`, `resource_digests`, `target_files`, `approval_receipt_id`, added `active_recovery_grants: tuple[RecoveryGrant, ...]` on `PolicySnapshot`, updated `validate_apply_grant_binding` ([`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L184-L248)) to enforce full field binding + `recovery_grant in live.policy.active_recovery_grants`, updated `evaluate_end_to_end_oracle` ([`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L410-L469)) to exercise real `apply_approval` directly on both static and dynamic proposals when using normal Phase-3 apply, and updated [`test_sp6_review_round20_cd.py`](../../tests/domain/test_sp6_review_round20_cd.py#L241-L299) & `test_sp6_review_round19_cd.py` / `round2.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Scoped `RecoveryGrant` enables resume/rollback across Phase-3 crash without downgrading authority. |
| 2. Restore, rollback and migration rewind state | holds | `trust_generation` + `active_recovery_grants` fence stale grants across policy restore. |
| 3. Old binaries, old data, version fences | holds | `approval_receipt_id` & grant fields validated fail-closed on missing/empty values. |
| 4. Every path to the same invariant | fixed here | Static and dynamic (`c6`) Phase-3 `apply` both require signed `apply_approval` OR live `active_recovery_grants` entry (`R20_D1`). |
| 5. Concurrency, shutdown and cutoffs | holds | Ended grants removed from `active_recovery_grants` or marked `active=False` fail closed immediately. |
| 6. Authority, identity and scope | fixed here | Forged `RecoveryGrant`, tampered `approval_receipt_id` (`R20_D2`), swapped revision/digests/targets/`skill_scope`, and foreign `store_id`/`owner_id` are rejected. |
| 7. Fail closed at limits and on the unknown | fixed here | Empty `active_recovery_grants` or `approval_receipt_id=None` fails `UNAUTHENTICATED` / `REVISION_CONFLICT`. |
| 8. What actually left, and to whom | holds | Static apply never mints implicit grants in normal flow (`evaluate_end_to_end_oracle` signs `apply_approval`). |
| 9. The world outside the daemon | holds | Target physical identity and digest drift re-verified before accepting either `apply_approval` or `RecoveryGrant`. |
| 10. Evidence and oracles | fixed here | Positive/negative twins for live registry, forged grant, receipt mismatch, revision/scope swap, and `apply_approval` verified (`R20_D1`, `R20_D2`). |
| 11. The document agrees with itself | fixed here | `sp6-change-proposal-oracle.md` §1/§3/§6 updated with full `RecoveryGrant` and `active_recovery_grants` contract. |

---

### `D-R20-P2-1`..`D-R20-P2-5` & `75054a70 P2-3`: `project_content_clean=False` Default, Stream C/D Egress Split, Stream D Parity Predicate & Phase-3 Simulation Clarification

#### 1. Invariant
`SkillRevisionSpec.project_content_clean` must fail closed (`False`) by default with strict `bool` validation; Stream D representations must model `c6-dynamic-publish-public` strictly as a store-head candidate update (`store:skill_public_publish_candidate`, zero direct public egress) distinct from Stream C egress; and parity tests/documents must enforce and state the exact verified predicate across all 61 cases and 12 matrix rows.

#### 2. Sibling Sweep
Checked [`models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L284-L296), [`oracle.py`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L197-L206), [`sp6_proposals.py`](../../src/superbrain/application/sp6_proposals.py), [`eligibility_matrix.json`](../../tests/fixtures/sp6/proposal_gen/eligibility_matrix.json#L209-L225), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py#L289-L355), and [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md) (`L32`, `L48`):
- Changed `SkillRevisionSpec.project_content_clean` default from `True` to `False` (`models.py:284`, `R20_D3`) and verified strict `bool` check (`L296`).
- Updated `c6-dynamic-publish-public` across `oracle.py:197-206`, `eligibility_matrix.json` (`affected_resources: ["store:skill_public_publish_candidate"]` plus all 12 rows carrying exact `q25_constraint` and `required_evidence`), and `sp6-change-proposal-oracle.md:32,48` (`skill_publish` store-head mutation, zero direct public egress).
- Upgraded `test_sp6_proposal_oracle.py`: verifies `q25_constraint` + `required_evidence` + `"public_bundle:manifest"` absence on matrix rows; parses `sp6-change-proposal-oracle.md` §4 markdown table for exact `DEC-SP6-P01..P06` order and `deadline` equality; asserts exact `36 + 25 = 61` cases, `len == 61` unique IDs, `report.total_cases == 61`, non-empty `open_decision_ids` on all `pos_*` cases (`51` non-empty total, `10` empty scope/Q25/hard-ban/symlink rejections), `pos_c6_publish_public_clean_high_risk` & `neg_c6_publish_public_unclean` `== ["DEC-SP6-P03"]`, exact `dto.open_decision_ids == tuple(...)`, and union `== {DEC-SP6-P01..P06}`.
- Clarified Phase-3 oracle simulation (`checkout_mutated`/`skill_head_updated` flags) vs real `ReviewApplyService` integration tests (`test_sp6_proposal_oracle.py:381-422`), and corrected the Round-19 fix-notes reference (`test_sp6_review_round18.py` vs `test_sp6_review_round16.py:349-350`) in Ledger §5–§6.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Clarified Phase-3 oracle flags vs `ReviewApplyService` / `ApplyJournal` adapter boundary (`sp6-change-proposal-oracle.md:101`). |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple `skill.full_ref` and `restore_epoch` checks unchanged. |
| 3. Old binaries, old data, version fences | holds | Strict `bool` enforcement rejects `"true"`/`1` on `project_content_clean`. |
| 4. Every path to the same invariant | fixed here | Omitting `project_content_clean` on `SkillRevisionSpec` fails closed on both owner promotion and public publish (`R20_D3`). |
| 5. Concurrency, shutdown and cutoffs | holds | Deterministic pure domain checks with `<= 1024` bounded target/resource caps. |
| 6. Authority, identity and scope | fixed here | Clean separation: Stream D binds store candidate & `skill_scope`; Stream C owns manifest/O1/revocation egress. |
| 7. Fail closed at limits and on the unknown | fixed here | Default `project_content_clean=False` ensures missing project cleanliness scan blocks owner/public egress (`R20_D3`). |
| 8. What actually left, and to whom | fixed here | Unclean or default-constructed `SkillRevisionSpec` cannot pass `skill_promote` / `skill_publish` (`round20_cd.py:300-356`). |
| 9. The world outside the daemon | holds | Checkout mutation vs oracle Phase-3 simulation clearly bounded and verified (`digest_tree`). |
| 10. Evidence and oracles | fixed here | `test_sp6_proposal_oracle.py` verifies exact 12 matrix rows, §4 table deadlines, and exact 61-case predicates; `R20_D3` kills default `True`. |
| 11. The document agrees with itself | fixed here | `sp6-change-proposal-oracle.md`, `eligibility_matrix.json`, `proposal_gen/oracle.py`, `sp6_proposals.py`, and Ledger §2/§5/§6 agree verbatim. |

---

## Verification, Pre-Fix RED & Mutation Receipts (`COMMIT1_R20_SHA = 63b56f2432021b4df397d10eacc2a6327cb925f8`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3 | ruff 0.17.3 | mypy 2.4.1 | pytest 9.2.0 | import-linter 2.15`
- **Pinned Design Document Blob SHAs (`git hash-object` at Commit 2):**
  - `docs/design/sp6-change-proposal-oracle.md`: `e3170322df6e5537637d25b886b833be0abfd25e` (`111` lines)
  - `docs/design/sp6-holdout-design.md`: `57494c0c98944b1bef2afd84095685ca9b59338d` (`118` lines)
  - `docs/design/sp6-metrics-report-oracle.md`: `75d370d1b249f9d96e5ecc948ad432dcff8f7613` (`831` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `3ae7da9aedf8f8534cd2c26088684b56f7ea993c` (`182` lines)
- **Pinned JSON Fixture Blob SHAs (`git hash-object` at Commit 1 `63b56f24`):**
  - `holdout/causal_gates_positive_and_negative_twins.json`: `a085d5ab6d75d2d6aff13b12ce1732713ae56a94` (`20738` lines)
  - `holdout/edge_invariants_restore_epoch_and_dedup.json`: `b0cc05ec0197070a2e9ca5c93bf6e815b2156d75` (`10221` lines)
  - `holdout/option_comparison_multi_lesson_multi_delivery.json`: `425535e772d339bf9f295e7f588059d817b9fa5a` (`1866` lines)
  - `metrics/funnel_retries_and_dups.json`: `361a8b9b29540de69005970ecd6c02e6aed114a4` (`469` lines)
  - `metrics/jev_cost_approvals_durability.json`: `5af98315d60a8f342fd6e518aab8c9b044b1d1da` (`327` lines)
  - `metrics/local_file_pin_restore_epochs.json`: `95ae1fdfee029ddfd625f8cf057a9f46b629823f` (`451` lines)
  - `metrics/passive_missing_capture_flags.json`: `9f8551aeada0a3e8faf21652f307a8801997601e` (`269` lines)
  - `proposal_gen/drift_and_q25_cases.json`: `ef6423f79931b0a46fa155df737e884ae1538c91` (`759` lines)
  - `proposal_gen/eligibility_matrix.json`: `c7f1b3e756c9290c43702dfd8f46a5cf0b244d8f` (`287` lines)
  - `proposal_gen/valid_and_evidence_cases.json`: `5c94e3435a1f7441b110b0c678724df06d366107` (`1146` lines)
  - `public_bundle/manifest_and_rights_cases.json`: `9c56f021fb1dbd2fa04bb124924e78fdb53feb18` (`2514` lines)
  - `public_bundle/revocation_crash_restore_cases.json`: `c0032f3824337ab49cbcb2420b8277eefb6b9a42` (`241` lines)
- **`PRE_FIX_RED` on `ac4717d:src` (`git archive ac4717deaad8c0fd9d249a4650cb30069183434f src` -> `$TEMP/sp6_r20_mut_work/base_ac4717d/src`, zero repo edits):**
  - `PART 1A` (signature-compatible behavioral RED probes on `ac4717d:src`, importing verified `$TEMP/...` modules): `RC: 0` confirming all 6 behavioral bugs on `ac4717d`: `A1` (`quality_gates_passed=True` + `failure_reasons=('err',)`), `B1` (`QualityGateConfig(max_holdout_exposure_leakage_rate=0.25)`), `B2` (`HOLDOUT delivered=True` + `UNKNOWN` -> `leakage_count=0`), `C1` (`emit_fn=None, on_intent_committed=None` -> `'intent_committed_unemitted'`), `C2` (`commit_export_intent` HWM skew -> `'approval_invalid'`), `D1` (`SkillRevisionSpec().project_content_clean` defaulted to `True`).
  - `PART 1B` (`PYTHONPATH=$TEMP/sp6_r20_mut_work/base_ac4717d/src uv run --locked pytest -q --tb=line tests/domain/test_sp6_review_round20_ab.py tests/domain/test_sp6_review_round20_cd.py`): **exit=1 (`4.29s`), `11 failed in 0.47s`** (`8` direct behavioral `AssertionError`/`Failed: DID NOT RAISE` failures at `round20_ab.py:75,112,155,263,278` & `round20_cd.py:79,191,323`, plus `3` new-schema attribute/keyword `TypeError`/`AttributeError` at `round20_ab.py:55` `lifecycle_state`, `round20_cd.py:151` `match_known_export_records_by_sequence`, and `round20_cd.py:283` `approval_receipt_id`, whose underlying behaviors are also proven RED in `PART 1A`).
- **`22/22` Isolated Single-Guard Mutations on `63b56f24:src` (`$TEMP/sp6_r20_mut_work/mut_<ID>/src`, zero survivors `survived=[]`):**
  1. `M1` (`exporter.py:445`, `{r.public_id for r in expected_revs}` -> `policy.revoked_public_ids`): `round19_cd.py -k direct_vs_derived` -> `rc=1` (`4.71s`, `1 failed`).
  2. `M8` (`calculator.py:249,340`, collapsing 5-tuple `(task_id, pk, repo_id, harness_id, os_name)` to 2-tuple `(task_id, pk)`): `round19_ab.py round20_ab.py -k slice_scope` -> `rc=1` (`4.13s`, `2 failed`).
  3. `M9` (`_sp6_bundle_privacy.py:188`, `extra[:512]`): `round11.py` -> `rc=1` (`12.75s`, `1 failed`).
  4. `R20_A1` (`metrics/models.py:436`, removing `self.failure_reasons` check): `round20_ab.py -k test_r20_ab_p1_1` -> `rc=1` (`4.11s`, `1 failed`).
  5. `R20_A2` (`metrics/__init__.py:257`, removing `and not item.failure_reasons`): `round20_ab.py -k test_r20_ab_p1_1` -> `rc=1` (`4.26s`, `1 failed`).
  6. `R20_A3` (`calculator.py:304`, removing `c.task_id in disc_only_tasks`): `round20_ab.py -k test_r20_ab_p2_1` -> `rc=1` (`4.74s`, `1 failed`).
  7. `R20_B1` (`holdout/models.py:490`, allowing positive `max_holdout_exposure_leakage_rate`): `round20_ab.py -k test_r20_b_p1_leakage` -> `rc=1` (`4.38s`, `1 failed`).
  8. `R20_B2` (`evaluator.py:299`, dropping `or t.delivered`): `round20_ab.py -k test_r20_b_p1_leakage` -> `rc=1` (`4.59s`, `1 failed`).
  9. `R20_B3` (`_classify.py:266`, skipping `non_rand` inactive chronology): `round20_ab.py -k test_r20_b_p1_inactive` -> `rc=1` (`4.14s`, `1 failed`).
  10. `R20_B4a` (`simulator.py:137`, using task-level `first_deliv` in carryover): `round20_ab.py -k test_r20_b_p1_4` -> `rc=1` (`4.29s`, `1 failed`).
  11. `R20_B4b` (`simulator.py:79,275,307`, leaking carryover onto inactive clamp): `round20_ab.py -k test_r20_b_p1_4` -> `rc=1` (`4.00s`, `1 failed`).
  12. `R20_B5` (`_classify.py:123`, skipping `DISCOVER` handoff `ACTIVE` check): `round20_ab.py -k test_r20_b_p2` -> `rc=1` (`3.93s`, `1 failed`).
  13. `R20_B6` (`_classify.py:74`, merging out-of-window outcomes): `round20_ab.py -k test_r20_b_p2` -> `rc=1` (`3.85s`, `1 failed`).
  14. `R20_C1` (`_reconcile.py:362`, skipping `added_marker_count < required_new_markers`): `round20_cd.py -k test_r20_c_p1_1_2` -> `rc=1` (`4.28s`, `1 failed`).
  15. `R20_C2` (`revocation.py:369`, skipping `repo_policies_regressed`): `round20_cd.py -k test_r20_c_p1_1_2` -> `rc=1` (`4.70s`, `1 failed`).
  16. `R20_C3` (`_reconcile.py:258`, skipping duplicate `bundle_sequence` in `export_intents`): `round20_cd.py -k test_r20_c_p1_3_4` -> `rc=1` (`4.54s`, `1 failed`).
  17. `R20_C4` (`exporter.py:486`, dropping `or confirmed is False`): `round20_cd.py -k test_r20_c_p1_5` -> `rc=1` (`4.86s`, `1 failed`).
  18. `R20_C5` (`sp6_public_bundle.py:493`, leaking `rev_ids` when `leak_ok=False`): `round20_cd.py -k test_r20_c_p1_5` -> `rc=1` (`4.98s`, `1 failed`).
  19. `R20_C6` (`exporter.py:491`, narrowing `except Exception:` on `on_export_completed`): `round20_cd.py -k test_r20_c_p1_5` -> `rc=1` (`5.74s`, `1 failed`).
  20. `R20_D1` (`_drift.py:157`, dropping `recovery_grant not in live.policy.active_recovery_grants`): `round20_cd.py -k test_r20_d_p1_1` -> `rc=1` (`6.49s`, `1 failed`).
  21. `R20_D2` (`_drift.py:149`, dropping `recovery_grant.approval_receipt_id != record.approval_receipt_id`): `round20_cd.py -k test_r20_d_p1_1` -> `rc=1` (`4.85s`, `1 failed`).
  22. `R20_D3` (`proposal_gen/models.py:284`, flipping `project_content_clean` default back to `True`): `round20_cd.py -k test_r20_d_p2` -> `rc=1` (`4.94s`, `1 failed`).
- **Commit 1 (`63b56f2432021b4df397d10eacc2a6327cb925f8`) 4-Gate Check (`OVER500=[]`, `INIT_ABSENT=True`, `FORBIDDEN_DIFF=''`):**
  - `uv run --locked ruff check ...`: `rc=0`
  - `uv run --locked lint-imports`: `rc=0` (`Contracts: 2 kept, 0 broken`; `Analyzed 211 files, 1327 dependencies`)
  - `uv run --locked mypy ...`: `rc=0` (`Success: no issues found in 30 source files`)
  - `uv run --locked pytest -q tests/architecture/test_imports.py <17 test_sp6_*.py>`: `rc=0` (**`114 passed, 11 warnings in 20.51s`**; `0` SP6 warnings)
- **Post-Commit-2 Re-Gate:** Re-verified on clean Commit 2 (`git diff 63b56f2432021b4df397d10eacc2a6327cb925f8..HEAD -- src/ tests/` empty, exact doc/fixture blob SHAs verified, `ruff=0`, `lint-imports=0`, `mypy=0`, `pytest` `114 passed`).
