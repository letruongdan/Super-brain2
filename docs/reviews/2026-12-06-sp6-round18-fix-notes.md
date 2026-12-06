# SP6 Parallel Work — Round-18 (`research` Subagent) Review Fix Notes

- **Scope / Branch:** `sp6_parallel_work`
- **Audited Baseline vs Fix Commit:** Round-18 independent `research` subagent (`7c1d8ec3`) audited Round-17 snapshot `d6191f6ebc37d548db0ebd09e12c40db27038cca` (`d6191f6`, Code Commit 1 `a1b96260`, Docs Commit 2 `d6191f6`) and closed remaining Round-17 gaps except **2 `P2` findings (`R18-P2-1`, `R18-P2-2`)**. All Round-18 code and regression test fixes landed in Commit 1 `037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4` (`037bdcb`), followed by documentation/ledger synchronization in Commit 2 (docs-only, `git diff 037bdcb3..HEAD -- src/ tests/` empty).
- **Remediated Artifacts:** [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py) (`500` lines), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py) (`199` lines), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py) (`484` lines), [`test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py) (`163` lines, `2` tests), these Round-18 notes, and [`sp6-handover-ledger.md`](../design/sp6-handover-ledger.md) (`all 40 SP6 .py files <= 500 lines`).

---

## Finding Fixes (Round-18 Independent `research` Subagent)

### `R18-P2-1`: `observed_skill_uses` Dropped `redacted_by_delivery[obs.delivery_id]` on Unbound Cross-Task Observations (`Lens #4` / `Lens #8`)

#### 1. Invariant
Any observation not validly bound to a non-redacted work nomination must fail closed into `unverified_observed_count` whenever the skill was redacted either on the observation's task or on the referenced `delivery_id`.

#### 2. Sibling Sweep
Audited [`compute_funnel`](../../src/superbrain/domain/measurement/metrics/calculator.py) across `send_receipts`, `read_acks`, `agent_claims`, `observed_skill_uses`, and `skill_patches`. Restored `obs.delivery_id is not None and _is_redacted(sid, obs.task_id, obs.delivery_id)` alongside `_is_redacted(sid, obs.task_id, None)` whenever `not ok_deliv` (`observed_skill_uses` L314-322), matching sibling `send_receipts` (`_is_redacted(..., r.delivery_id)`) and `agent_claims` (`_is_nom_bound(...)` rejecting non-matching cross-task `delivery_id`). Tested cross-task `d-other` redactions across both `work` and `discover` deliveries, both `local_only_without_delivery=False` and `True`, sibling `SkillSendReceiptRecord` / `AgentSkillClaimRecord`, and positive sibling-delivery preservation on `t-same` in [`test_r18_p2_1_cross_task_redacted_delivery_id_blocked_across_work_and_discover`](../../tests/domain/test_sp6_review_round18.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure deterministic metrics aggregation over immutable event tuples. |
| 2. Restore, rollback and migration rewind state | holds | Unredacted `sk-shared` sibling delivery on `t-same` preserves valid `epoch=0` slice independently of `d2`. |
| 3. Old binaries, old data, version fences | not applicable | Preserves existing DTO schemas and audit fields. |
| 4. Every path to the same invariant | fixed here | Aligned `observed_skill_uses` with `send_receipts` and `agent_claims` so both task-level and delivery-level redaction pools block unbound/cross-task `delivery_id` references. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear pass with `calculator.py` cleanly capped at `500 <= 500` lines. |
| 6. Authority, identity and scope | fixed here | Prevents an unbound `t-clean` observation referencing a redacted `d-other` (whether `work` or `discover`) from crediting `local_match`. |
| 7. Fail closed at limits and on the unknown | fixed here | Both `local_only_without_delivery=False` and `True` on redacted cross-task `delivery_id` fail closed to `unverified_observed_count`. |
| 8. What actually left, and to whom | fixed here | Zero `'sk-sec'` slices or local digest matches materialize in `skill_slices` or JSON while `t-same` positive `d1` observation preserves `observed=1`. |
| 9. The world outside the daemon | holds | Non-redacted unattributed local matches stay segregated from `observed`. |
| 10. Evidence and oracles | fixed here | Observed `a1b96260:src` RED (`('sk-sec', 0)` leaked into `skill_slices` at L61) and verified all variants + positive twin GREEN in `037bdcb`. |
| 11. The document agrees with itself | holds | Matches Stream A redaction privacy rules and Ledger §5.2 Lens #4 & #8. |

---

### `R18-P2-2`: Batch Evaluator Missed Cross-Task `delivery_id` Reuse, Non-Randomized Dup Field Conflicts, and Incompatible Work Buckets (`Lens #4` / `Lens #7`)

#### 1. Invariant
Every `delivery_id` in a holdout batch must bind to a single `task_id` with mutually consistent per-`(lesson_ref, delivery_id)` assignment fields, and mutually exclusive work classifications (`non_focal`, `excluded`, `skill`) must never coexist for the same `(lesson_ref, task_id)`.

#### 2. Sibling Sweep
Checked [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py), [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py), and [`simulator.py`](../../src/superbrain/domain/measurement/holdout/simulator.py) (`HoldoutSimulator` already enforced task-level arm/context consistency). Extracted [`audit_batch_delivery_consistency`](../../src/superbrain/domain/measurement/holdout/_classify.py) called by `evaluate_holdout_batch` to enforce: (1) global `delivery_id -> task_id` uniqueness (`deliv_tasks`/`deliv_refs`/`deliv_holdout`/`deliv_delivered`, flagging all affected `lesson_ref`s and emitting `"holdout_item_delivered"` if mixed `HOLDOUT` + `delivered`), (2) per-`(lesson_ref, delivery_id)` cross-bucket and non-randomized duplicate field consistency (`arm`, `delivered`, `policy_version`, `policy_mode`, `seed` -> `"inconsistent_task_assignment"`, `selection_probability`/`assignment_probability` drift `> 1e-12` -> `"inconsistent_task_propensity"`), and (3) cross-delivery incompatible work buckets `{non_focal, excluded, skill}` on `(lesson_ref, task_id)` while preserving lawful `non_focal` + `discover`, `D-H3` `SHOW`/`non_focal` + `INELIGIBLE_INACTIVE`, exact non-randomized replay duplicates, and distinct `lesson_ref`s sharing `(task_id, delivery_id)` under Option (ii). Tested all cases standalone and paired with 60-task causal cohorts in [`test_r18_p2_2_batch_delivery_task_uniqueness_non_rand_dups_and_work_bucket_conflicts`](../../tests/domain/test_sp6_review_round18.py).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Order-independent replay tolerates exact duplicate non-randomized observations while rejecting contradictory replay mutations. |
| 2. Restore, rollback and migration rewind state | holds | All `(lesson_ref, delivery_id)` and `(lesson_ref, task_id)` keys include restore-safe 4-tuple `LessonRef` (`revision_epoch`). |
| 3. Old binaries, old data, version fences | holds | Preserves all existing DTO signatures, violation strings, and Option (ii) multi-lesson shared `(task_id, delivery_id)` compatibility. |
| 4. Every path to the same invariant | fixed here | Unified `delivery_id -> task_id`, per-delivery bucket/field, and work-bucket checks inside `audit_batch_delivery_consistency` before randomized normalization. |
| 5. Concurrency, shutdown and cutoffs | holds | Linear order-independent batch audit; `_classify.py` (`199`) and `evaluator.py` (`484`) remain well under `500` lines. |
| 6. Authority, identity and scope | holds | Blocks cross-task `delivery_id` collision across identical or distinct `LessonRef`s and contradictory policy/seed/delivery records. |
| 7. Fail closed at limits and on the unknown | fixed here | Any cross-task `delivery_id`, conflicting duplicate field/propensity, or incompatible work bucket downgrades valid 60-task cohorts to `"tương quan"`. |
| 8. What actually left, and to whom | holds | Mixed `HOLDOUT` + `delivered=True` across colliding `delivery_id` tasks also emits `"holdout_item_delivered"`. |
| 9. The world outside the daemon | not applicable | Pure in-memory domain batch evaluation. |
| 10. Evidence and oracles | fixed here | Observed `a1b96260:src` RED (`pipeline_violations == ()` on same-`dx` cross-task collision at L97) and verified all negative/positive twins GREEN in `037bdcb`. |
| 11. The document agrees with itself | holds | Matches `sp6-holdout-design.md` §2 task-unit & `D-H3` contracts and Ledger §5.2 Lens #4 & #7. |

---

## Oracle Update Ledger

- **Zero pre-existing oracle assertions modified:** All `13` prior SP6 + architecture test suites passed without modification (`test_sp6_review_round7.py` remains untouched from `e4948baa`). All Round-18 regression assertions reside in new [`test_sp6_review_round18.py`](../../tests/domain/test_sp6_review_round18.py) (`163` lines, `2` tests).

---

## Verification & Mutation Receipts (`CODE_SHA = 037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4`)

- **Environment:** `Windows-11-10.0.26300-SP0 | Python 3.14.3`
- **Pre-fix RED (`git archive a1b96260:src` vs `037bdcb3:tests/domain/test_sp6_review_round18.py` + `037bdcb3:tests/fixtures/sp6`, executed via scratch harness with zero repo edits):**
  - `uv run --locked pytest -q <staged_a1b96260_src>/tests/domain/test_sp6_review_round18.py` -> **`2 failed in 0.44s`** (`2.81s` wrapper; `test_r18_p2_1` leaked `'sk-sec'` slice at L61; `test_r18_p2_2` missed cross-task `dx` violations at L97).
- **Post-Commit `037bdcb3c9adc731c9d1d2c19a7d0b054ef0f5f4` Gates (also verified identically on clean Commit 2 docs; `git diff 037bdcb3..HEAD -- src/ tests/` empty):**
  - `uv run --locked ruff check --no-cache src tests scripts`: `rc=0`, `0.60s` (`All checks passed!`)
  - `uv run --locked lint-imports --no-cache`: `rc=0`, `0.66s` (`Contracts: 2 kept, 0 broken`; `Analyzed 208 files, 1308 dependencies`)
  - `uv run --locked mypy --no-incremental --cache-dir $TEMP/sp6_r19_c1_mypy`: `rc=0`, `15.11s` (`Success: no issues found in 471 source files`)
  - `uv run --locked pytest -q -o cache_dir=$TEMP/sp6_r19_c1_pytest tests/architecture/test_imports.py tests/domain/test_sp6_holdout_oracle.py tests/domain/test_sp6_metrics_oracle.py tests/domain/test_sp6_proposal_oracle.py tests/domain/test_sp6_public_bundle_oracle.py tests/domain/test_sp6_review_remediations.py tests/domain/test_sp6_review_round2.py tests/domain/test_sp6_review_round3.py tests/domain/test_sp6_review_round4.py tests/domain/test_sp6_review_round7.py tests/domain/test_sp6_review_round11.py tests/domain/test_sp6_review_round15.py tests/domain/test_sp6_review_round16.py tests/domain/test_sp6_review_round18.py`: `rc=0`, `19.46s` wrapper (**`94 passed, 11 warnings in 17.99s`**; `0` SP6 warnings).
