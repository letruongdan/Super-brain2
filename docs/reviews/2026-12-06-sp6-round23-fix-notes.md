# SP6 Round-23 Review Remediation & Fix Notes (`sp6_parallel_work`)

**Commits on `sp6_parallel_work`:**
- **Baseline (Round-22 Code/Tests):** `32855fc4e758f02d6292ba4c4ff01a30c0198200` (Round-22 Docs `HEAD`: `bc2a88efa174ae6e61da3a305b7cead0cb7690e9`)
- **Commit R23-1 (Code, Fixtures, Tests & Stream-A Parity Doc):** `102dfb156f960408e71f9ce949a4b597b72848c2`
- **Commit R23-2 (Design Docs, Handover Ledger & Round-23 Fix Notes Only):** `git diff 102dfb156f960408e71f9ce949a4b597b72848c2..HEAD -- src/ tests/` empty

This document closes every `P1` and `P2` finding returned across all six Round-23 independent reviewers (Codex CLI `A`, `B1`, `B2`, `C`, `D` and fresh `research` subagent `de9fb05f` `P2-1`, `P2-2`), following `skills/review-lens/SKILL.md` (`1. Invariant`, `2. Sibling Sweep`, `3. 11-Lens Table`).

---

## Stream A Findings (`codex-review-r23-a.md`)

### `R23-A-P1-1` & `R23-A-P1-2`: Exact 5-Tuple `work_ctx` Redaction Isolation & Principal-Bound Patch Attribution

#### 1. Invariant
Delivery redactions may suppress unlinked claims, explicit send receipts, unattributed local observations, or skill patches only within the exact 5-tuple `work` context (`(task_id, principal_id, repo_id, harness_id, os_name)`) or explicit `delivery_id` authorized for that evidence, and a skill patch may exempt a redacted `base_ref` or credit `patches_after_read_ack` only using nominations and `ReadAck`s belonging to the patch's attributable principal within that context.

#### 2. Sibling Sweep
Checked [`_funnel_helpers.py`](../../src/superbrain/domain/measurement/metrics/_funnel_helpers.py#L14-L112), [`calculator.py`](../../src/superbrain/domain/measurement/metrics/calculator.py#L200-L342), [`metrics/models.py`](../../src/superbrain/domain/measurement/metrics/models.py#L267-L283), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py), and [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L92-L163):
- Extracted shared funnel helpers into `_funnel_helpers.py` (keeping all Stream A files `<= 499` lines): replaced task-wide `redacted_by_task` pooling with `is_redacted_in_work_ctx(...)` (`_funnel_helpers.py:64-75`) over `work_d`-only `redacted_by_work_ctx: dict[WorkCtx, set[str]]` when `delivery_id is None`, while keeping `redacted_by_delivery` over `all_d.values()` strictly when an explicit `delivery_id` is supplied (`calculator.py:201-238,284-303`).
- Added optional `principal_id: str | None = None` on `SkillPatchEventRecord` (`models.py:277`) parsed safely via `sp6_report.py`; implemented `patch_allowed_and_acked(...)` (`_funnel_helpers.py:78-112`) tracking `ack_tp: set[tuple[str, str]]` (`(task_id, principal_id)`), `valid_nom_ctx_refs` (`(task_id, ref.key(), principal_id, repo_id, harness_id, os_name)`), and `work_principals_by_slice`, denying foreign-principal `ReadAck` borrowing and attributing `principal_id=None` patches only when a slice has `len(pids) == 1` (`only_pid`) with unioned slice redactions failing closed.
- Verified with `test_r23_a_discover_foreign_redaction_isolation_and_patch_principal` (`round23_ab.py:92-163`, incl. same-context `DISCOVER` isolation, independent variation of `principal`/`repo`/`harness`/`os`, standalone `obs_dd` without `dw_red`, unredacted `p_u2` on `(d_u1, d_u2_clean)`, deterministic symmetric both-ACK `p_amb`, and `R23_A1..A7`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure deterministic aggregation over snapshot funnel inputs (`WORK`/`DISCOVER`). |
| 2. Restore, rollback and migration rewind state | holds | Keys all nominations, ACKs, claims, observations, and patches by 4-tuple `SkillRef` + context. |
| 3. Old binaries, old data, version fences | holds | `SkillPatchEventRecord.principal_id` defaults `None` cleanly for legacy single-principal inputs (`len(pids) == 1`). |
| 4. Every path to the same invariant | fixed here | Unlinked claims, `ReadMode.EXPLICIT` send receipts, local/delivery observations, and `base_ref`/`target_ref` patch paths share `is_redacted_in_work_ctx` + `patch_allowed_and_acked` (`R23_A1..A5`). |
| 5. Concurrency, shutdown and cutoffs | holds | `calculator.py` (`484L`) and `_funnel_helpers.py` (`112L`) stay synchronous and permutation-invariant. |
| 6. Authority, identity and scope | fixed here | Foreign principals can never borrow `ReadAck` or nominate exemptions, and multi-principal `principal_id=None` ambiguity stays uncredited (`R23_A6`, `R23_A7`). |
| 7. Fail closed at limits and on the unknown | fixed here | Ambiguous `len(pids) != 1` with `principal_id=None` never guesses a principal; missing `work_ctx` rejects unlinked claims. |
| 8. What actually left, and to whom | fixed here | `DISCOVER` redactions suppress only explicit `delivery_id` pointers to that delivery (`obs_dd`) without hiding clean `WORK` deliveries (`A4`, `A5`). |
| 9. The world outside the daemon | holds | Local host files without MCP Delivery stay strictly in `unattributed_local_digest_match_count`. |
| 10. Evidence and oracles | fixed here | `round23_ab.py:92-163` exercises every positive/negative axis independently (`R23_A1..A7` killed). |
| 11. The document agrees with itself | fixed here | Synced `A-P1` across `sp6_report.py:298-300`, `sp6-metrics-report-oracle.md`, and `sp6-handover-ledger.md`. |

---

### `R23-A-P2-3`..`P2-7` & `de9fb05f P2-2`: Non-Finite Aggregation Fence, Published Parity, Fixture Audit Coverage & Genuine Causal Cohort Twins

#### 1. Invariant
Every domain and application entry point evaluating lesson benefit must reject non-finite or contradictory estimates before labeling causal results, published policy/dictionary surfaces and oracle assertions must cover all declared decisions and expected audit fields, and causal downgrade claims must pair a verified clean causal cohort (`>= 30`/arm `multi_user`) with single-axis negative twins and directly targeted single-site mutations.

#### 2. Sibling Sweep
Checked [`metrics/__init__.py`](../../src/superbrain/domain/measurement/metrics/__init__.py#L252-L274), [`sp6_report.py`](../../src/superbrain/application/sp6_report.py#L297-L314), [`test_sp6_metrics_oracle.py`](../../tests/domain/test_sp6_metrics_oracle.py), [`funnel_retries_and_dups.json`](../../tests/fixtures/sp6/metrics/funnel_retries_and_dups.json), [`sp6-metrics-report-oracle.md`](../design/sp6-metrics-report-oracle.md), [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L374-L386), [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L166-L208), and Round-22 Errata:
- Updated `_compute_lessons` (`metrics/__init__.py:258`) to invoke `item.__post_init__()` on every lesson row (failing closed with `BrainError(ErrorCode.INVALID_INPUT)` on constructor-bypassed `NaN`/`+/-inf` bounds and contradictory flags `R23_A8`), verified across `effect_estimate`/`ci_low`/`ci_high`, `29/30` arm boundaries, finite `ci_low == 0.0`, and conflicting duplicate precedent (`round23_ab.py:166-186`).
- Aligned `A-P1` and `A-P5` wording and dictionary clarity across `sp6_report.py:298-314`, `metrics/__init__.py:167-227`, `funnel_retries_and_dups.json`, `sp6-metrics-report-oracle.md`, `sp6-handover-ledger.md`, and `test_sp6_metrics_oracle.py` (`25`-row `METRIC_DICTIONARY`, `A-P1..A-P6` policy parity, exact slice/lesson cardinality, and all `10` `funnel_audit` fields incl. `invalid_send_receipt_count` and `explicit_served_count`).
- Added clean `32+32` `MULTI_USER` causal cohort (`clean_c`, `clean_d`) downgraded solely by `PARTIAL` `conflicting_task_outcomes` in both input orders (`round23_ab.py:188-208`) alongside `round20_ab.py:374-386`'s clean `(False, False)` `HOLDOUT` twin, and closed Errata in `Round-22 Errata` below + `run_r23_mutations.py`.

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure synchronous metrics & policy parity checks. |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple lesson identity `(lesson_id, revision_epoch, revision, digest)` preserved cleanly. |
| 3. Old binaries, old data, version fences | holds | Constructor-bypassed non-finite values fail `INVALID_INPUT` ahead of canonical JSON serialization. |
| 4. Every path to the same invariant | fixed here | `_compute_lessons`, `compute_metrics_oracle`, `build_sp6_metrics_report`, and dict parsers share `__post_init__()` validation (`R23_A8`). |
| 5. Concurrency, shutdown and cutoffs | holds | Sorted lesson rows and order-independent cohort evaluation verified in both input orders. |
| 6. Authority, identity and scope | holds | Single-user stays `"tương quan"`; `INTEGRITY_FAILURE` raised deterministically on conflicting duplicate lesson rows before causal check. |
| 7. Fail closed at limits and on the unknown | fixed here | `NaN`/`+/-inf` `effect_estimate`/`ci_low`/`ci_high` fail `INVALID_INPUT`; `29/30` stays `"tương quan"` while `30/30` with `ci_low==0.0` reaches causal check. |
| 8. What actually left, and to whom | holds | Policy DTOs accurately advertise exact eligibility conditions without misleading consumers. |
| 9. The world outside the daemon | not applicable | Pure oracle domain/application tests without external host I/O. |
| 10. Evidence and oracles | fixed here | All `10` funnel audit keys, exact result keys, clean `32+32` causal cohort downgrade, `round20_ab.py:374-386`, and `R23_A8` kill verified. |
| 11. The document agrees with itself | fixed here | Aligned `sp6_report.py`, `sp6-metrics-report-oracle.md`, `funnel_retries_and_dups.json`, `sp6-handover-ledger.md`, and Round-22 Errata. |

---

## Stream B Findings (`codex-review-r23-b1.md`, `codex-review-r23-b2.md`, `de9fb05f P2-1`)

### `R23-B1-P1-1..P1-3` & `R23-B2-P1-1..P1-3` & `de9fb05f P2-1`: Inactive Lifecycle Exclusion, Order-Independent Contamination, and `DeliveryHoldoutRecord` Envelope Invariants

#### 1. Invariant
Every assignment, delivery envelope, and batch classifier must reject self-contradictory `DeliveryHoldoutRecord` metadata and non-`ACTIVE` excluded/skill deliveries, route non-`ACTIVE` observations out of randomized ITT/BH populations before cohort aggregation, and count holdout contamination deterministically across all observations of a `HOLDOUT`-assigned `(task_id, lesson_ref)` trial while keeping `holdout_leakage_rate` in `[0, 1]`.

#### 2. Sibling Sweep
Checked [`_validate.py`](../../src/superbrain/domain/measurement/holdout/_validate.py#L86-L171), [`_classify.py`](../../src/superbrain/domain/measurement/holdout/_classify.py#L116-L195), [`holdout/models.py`](../../src/superbrain/domain/measurement/holdout/models.py#L313-L369), [`_evaluate_lesson_preliminary`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L176-L314), [`evaluate_holdout_batch`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L350-L491), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py#L214-L237), and [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L211-L260):
- `_validate.py:78-85` enforces `active_or_none` on `EXCLUDED_ALWAYS_SHOW` and `NOT_ELIGIBLE_SKILL` in `validate_candidate_arm_invariants` (`R23_B1`), and `validate_delivery_envelope` (`_validate.py:127-153`, called from `DeliveryHoldoutRecord.__post_init__` `models.py:378-383`) enforces unique `lesson_ref`, matching `policy_version`/`in_denominator`/`carryover_detected`, zero `focal_lesson_ref` in `DISCOVER`/`OPTION_II`, and `OPTION_I` max-1 focal/denominator/holdout consistency (`R23_B2`).
- `_classify.py:175-180` routes explicit non-`ACTIVE` `SHOW`/`HOLDOUT` rows to `"inactive"` (`inactive_lesson_in_randomized_arm`), and `evaluator.py:422-498` (`is_inact`, `by_lesson_task`) excludes inactive rows from `by_lesson_task`, ITT counts, and `num_hypotheses_tested` while incrementing `excluded_inactive_count` and isolating clean siblings (`R23_B5`).
- `evaluator.py:412-455` collects `all_holdout_tasks`, `all_exposed_tasks` (any non-inactive delivered OR non-`UNKNOWN` exposure), `all_delivered_tasks`, and `mixed_holdout_leak_tasks` independently of `delivery_id` sorting (`R23_B6`), and computes `holdout_leakage_rate = len(leaked_in_scope) / len(all_holdout_tasks | mixed_holdout_leak_tasks)` strictly in `[0.0, 1.0]` (`test_r23_b_lifecycle_envelope_contamination_and_manski`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | Exact retry replay returns cached consistent record without mutating visit sequences. |
| 2. Restore, rollback and migration rewind state | holds | 4-tuple `LessonRef` with `revision_epoch` separates pre/post-restore evaluation cohorts. |
| 3. Old binaries, old data, version fences | holds | `lifecycle_state=None` legacy rows remain supported alongside strict rejection of contradictory active/inactive states. |
| 4. Every path to the same invariant | fixed here | Constructor (`CandidateAssignment`, `DeliveryHoldoutRecord`), classifier, and evaluator enforce identical eligibility/envelope rules (`R23_B1`, `R23_B2`, `R23_B5`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Mixed `SHOW+HOLDOUT` leakage detection is invariant under `delivery_id` ordering (`del-a`/`del-b` vs `del-z`/`del-a`). |
| 6. Authority, identity and scope | fixed here | Duplicate `lesson_ref`, Option (i) multi-focal violations, and denominator mismatches fail in `DeliveryHoldoutRecord`. |
| 7. Fail closed at limits and on the unknown | fixed here | `holdout_leakage_rate` stays strictly in `[0.0, 1.0]` (never `2.0`), and inactive rows cannot trigger BH `num_hypotheses_tested` drift. |
| 8. What actually left, and to whom | fixed here | Both `delivered=True` and exposure-only (`READ_ACK`/`SERVED_ONLY`, `delivered=False`) siblings on `HOLDOUT` tasks increment `holdout_leakage_count` (`R23_B6`). |
| 9. The world outside the daemon | not applicable | Pure domain evaluation; host receipt mapping stays tracked in handover ledger §3.2. |
| 10. Evidence and oracles | fixed here | `round23_ab.py:211-260` covers inactive ITT/BH exclusion, mixed `SHOW+HOLDOUT` both orders, `2/3` rate bound, and envelope rejections; `R23_B1,B2,B5,B6` killed. |
| 11. The document agrees with itself | fixed here | Updated `sp6-holdout-design.md` §2/§3/§5 and `D-H6` (`rate in [0,1]`). |

---

### `R23-B1-P1-4` & `R23-B1/B2-P2-1..P2-6`: Option (i) Estimand Scope, Manski Sign Agreement, Tie-Break Normalization, `O(cooldown)` Sliding Window, Unified Parser & Design Sync

#### 1. Invariant
Causal benefit and dormant harm recommendations must agree strictly in sign under Manski missingness bounds as well as complete-case CIs, observation normalization and parsing must canonicalize float representations, permutation tie-breaks, and missing/null fields identically across all fixture consumers, `HoldoutSimulator` cooldown lookups must bound cost to `carryover_cooldown_tasks`, and design docs must state exact code semantics.

#### 2. Sibling Sweep
Checked [`evaluator.py`](../../src/superbrain/domain/measurement/holdout/evaluator.py#L325-L355), [`normalize_task_trial`](../../src/superbrain/domain/measurement/holdout/_classify.py#L48-L113), [`parse_holdout_observation`](../../src/superbrain/domain/measurement/holdout/_classify.py#L349-L430), [`DeliveryHoldoutRecord`](../../src/superbrain/domain/measurement/holdout/models.py#L317-L371), [`HoldoutTrialObservation`](../../src/superbrain/domain/measurement/holdout/models.py#L373-L429), [`HoldoutSimulator`](../../src/superbrain/domain/measurement/holdout/simulator.py#L94-L333), [`sp6_holdout_report.py`](../../src/superbrain/application/sp6_holdout_report.py#L100-L138), [`test_sp6_holdout_oracle.py`](../../tests/domain/test_sp6_holdout_oracle.py#L85-L230), [`sp6-holdout-design.md`](../design/sp6-holdout-design.md), and [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L261-L324):
- Added Manski sign agreement (`m_lo > config.benefit_margin` / `m_hi < -config.harm_margin`) in `evaluator.py:368-375` (`R23_B3`, `R23_B4`) and synced `D-H9` in `sp6_holdout_report.py:122-125`.
- Canonicalized `selection_probability` / `assignment_probability` via `float(require_probability(...))` on construction (`models.py:326,429`) and verified isolated `lifecycle_state` (`R23_B7`) and `consistent_with_prior_task_delivery` (`R23_B8`) tie-break determinism (`_classify.py:58-59`, `round23_ab.py:273-280`).
- Replaced full history iteration in `HoldoutSimulator._has_cooldown_carryover` with indexed `_lesson_shows_by_vseq` bounded to `range(max(1, v_seq - cooldown), v_seq)` ($O(\text{cooldown})$ per visit, `simulator.py:119,127-143,178-180`), verified on non-adjacent `cd=1` mixed-arm sequences (`round23_ab.py:289-310`, `R23_B9`).
- Extracted `parse_holdout_observation` (`_classify.py:343-407`) rejecting explicit JSON `null` (`lifecycle_state`, `delivery_sequence`), string booleans (`"true"`/`"false"`), and unknown keys while honoring `allow_legacy_omitted`, shared across all `test_sp6_holdout_oracle.py` and `round22_ab.py` fixture twins, with isolated single-gate missingness/diff/carryover twins and per-candidate `option_comparison` assignment assertions.
- Updated `sp6-holdout-design.md` (`0494603f`) clarifying Option (i) focal-task estimand scope, Manski bounds, one-way `DISCOVER` `delivered=True -> HANDOFF & ACTIVE`, `_classify.py` duplicate-sequence placement, `allow_uncorrected_peeking`, and default margins in the §2 decision table (`D-H6`, `D-H8`, `D-H9`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | not applicable | Pure in-memory evaluation & simulation; host replay persistence stays scoped in handover §3.2. |
| 2. Restore, rollback and migration rewind state | holds | Epoch-tagged `LessonRef` keys `_lesson_shows_by_vseq` safely across epochs. |
| 3. Old binaries, old data, version fences | fixed here | `parse_holdout_observation` rejects explicit `null`/`"false"` while preserving `allow_legacy_omitted=True` for legacy omitted fields. |
| 4. Every path to the same invariant | fixed here | `round22_ab` and `test_sp6_holdout_oracle.py` share one strict `parse_holdout_observation` helper. |
| 5. Concurrency, shutdown and cutoffs | fixed here | Canonical `float` storage + full-field sort guarantee permutation-invariant serialization (`R23_B7`, `R23_B8`); cooldown check runs in $O(\text{cooldown})$ (`R23_B9`). |
| 6. Authority, identity and scope | fixed here | Option (i) design doc & DTO explicitly bind estimand to focal-selected randomized tasks. |
| 7. Fail closed at limits and on the unknown | fixed here | Manski bounds overlapping `[-harm_margin, +benefit_margin]` force `CAUSAL_INCONCLUSIVE_NEUTRAL` even on large `1000/1000` complete-case CIs (`R23_B3`, `R23_B4`). |
| 8. What actually left, and to whom | holds | All holdout leakage and Manski uncertainty are surfaced explicitly in reports without overstating causal benefit/harm. |
| 9. The world outside the daemon | not applicable | Domain simulator/evaluator perform no host I/O. |
| 10. Evidence and oracles | fixed here | Single-gate isolated harm twins, per-candidate option checks, strict parser checks, and `R23_B3,B4,B7,B8,B9` kills verified. |
| 11. The document agrees with itself | fixed here | Synced `sp6-holdout-design.md`, `sp6_holdout_report.py`, and `sp6-handover-ledger.md` on `D-H6/8/9`, Option (i) estimand, `DISCOVER` rule, and default margins. |

---

## Stream C Findings (`codex-review-r23-c.md`)

### `R23-C-P1-1`..`P1-4`: Policy-Bound Reconciliation, Epoch/Marker Unit Parity, Closure Bijection, and Schema v2 Upgrade Fences

#### 1. Invariant
Warm and cold policy reconciliation must bind effective `O1` (including compatible resource licenses) and mapping-key-verified `repo_policies` into the signed subject ID, security epoch progression must count unique security markers rather than metadata edits, every exported or retained intent slot must satisfy full `skills` closure before completion/coverage checks, and schema `v2` write fences must block `v1` mutations while migrating legacy `v1` records cleanly.

#### 2. Sibling Sweep
Checked [`public_bundle/models.py`](../../src/superbrain/domain/improvement/public_bundle/models.py#L30), [`_reconcile.py`](../../src/superbrain/domain/improvement/public_bundle/_reconcile.py#L33-L493), [`_schema.py`](../../src/superbrain/domain/improvement/public_bundle/_schema.py), [`PolicyBundleState`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L83-L122), [`record_export_completed`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L287-L302)..[`reconcile_policy_exports`](../../src/superbrain/domain/improvement/public_bundle/revocation.py#L443-L499), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L75-L236):
- `_reconcile.py:263-277,466-472` now validates `k == p.repo_id` (`R23_C1`), embeds `mapping_key`, and embeds `sorted(o1_policy.compatible_resource_licenses)` (`R23_C2`) inside `reconcile_subject_id`; `revocation.py:462-469` passes `policy.repo_policies` and `policy.o1_policy` unconditionally on **both** warm and cold reconciliations (`reconcile_public_bundle_history` passes them too).
- `revocation.py:317-324` keeps `security_epoch` unchanged when `_update_rev_map` updates metadata on an already revoked `key in cur`; `needs_reverify` (`revocation.py:460-461`) triggers on `policy.security_epoch < lock.security_epoch_hwm` even when `security_markers_unverified=False` (`R23_C7`) and enforces `added_marker_count >= required_new_markers` (`_reconcile.py:463`, `R23_C4`).
- `_reconcile.py:57-101,306,362,383` and `revocation.py:253-301` enforce unique `source_skill_ref`, non-empty `skills` closure (`validate_intent_skills_closure` / `validate_retained_intent_skills`), and `UNEMITTED_WITHDRAWN` completion blocking (`round23_cd.py:155-173`).
- Bumped `POLICY_SCHEMA_VERSION = LOCK_SCHEMA_VERSION = EXPORT_INTENT_SCHEMA_VERSION = 2` (`models.py:30`), enforced `_require_policy_v2` before idempotent returns (`revocation.py:116-120`, `R23_C3`), and extracted `_schema.py` (`migrate_v1_store_state`) deterministically upgrading v1 backups + v1 `reconciled-unemitted-seq-*` placeholders to `UNEMITTED_WITHDRAWN` while rejecting corrupt/future versions (`_schema.py:39-41` & `round23_cd.py:175-243`, `R23_C5`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | holds | `commit_export_intent` and `record_export_completed` enforce schema `v2`, `UNEMITTED_WITHDRAWN` fencing, and non-empty `skills` closures. |
| 2. Restore, rollback and migration rewind state | fixed here | Warm reconciles cannot bypass `o1_policy`/`repo_policies`; metadata edits no longer inflate `security_epoch`; v1 stores migrate deterministically to `v2` (`R23_C1..C5,C7`). |
| 3. Old binaries, old data, version fences | fixed here | `_require_policy_v2` rejects v1 writes even on idempotent paths (`R23_C3`), and `_schema.py` rejects corrupt v1 records or unknown versions (`R23_C5`). |
| 4. Every path to the same invariant | fixed here | Reconstructed manifests, retained intents (`record_export_completed`, manifestless slots), and fresh commits share `validate_intent_skills_closure` / `validate_retained_intent_skills`. |
| 5. Concurrency, shutdown and cutoffs | holds | Monotonic `trust_generation`, `export_sequence_hwm`, and `security_epoch_hwm` preserved cleanly. |
| 6. Authority, identity and scope | fixed here | `reconcile_subject_id` binds `o1_policy` compat allowlist and `k == p.repo_id` repo policies across warm & cold paths (`R23_C1`, `R23_C2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Missing/corrupt v1 fields, insufficient marker recovery (`1 < 2`), and unverified epoch deficits (`R23_C4`, `R23_C7`) fail closed. |
| 8. What actually left, and to whom | holds | Retained/reconciled `skills` bijections preserve exact resource digest provenance for future revocations. |
| 9. The world outside the daemon | holds | Upgrade of legacy unemitted placeholders prevents false rejections when late manifests arrive. |
| 10. Evidence and oracles | fixed here | `round23_cd.py:80-243` exercises every path (`R23_C1..C5,C7` killed cleanly). |
| 11. The document agrees with itself | fixed here | Updated `sp6-public-bundle-revocation.md` §5.1/§8 (`schema_version=2`, `migrate_v1_store_state`, policy binding, epoch parity). |

---

### `R23-C-P1-5`..`P1-7`, `P2-1`, `P2-2` & `R23-D-P1-3`: Shared Archive Privacy Parity, Transport Crash Preservation, Cross-Candidate Scrubbing & Case 104 Doc Sync

#### 1. Invariant
Archive export checks and reconciliation/readiness/ledger/publish projections must apply identical SP1 path and content privacy rules using batch-wide forbidden tokens, `publish_approved_bundle` must confirm transmission only on strict boolean `emit_fn(...) is True`, and `publish_public_bundle_checked` must preserve `PublishLifecycleOutcome` (`export_id` intact) across post-commit persistence or transport exceptions (`TimeoutError`/`OSError`/`BrainError`) while design docs match exact callback/durability contracts.

#### 2. Sibling Sweep
Checked [`_sp6_bundle_paths.py`](../../src/superbrain/application/_sp6_bundle_paths.py), [`_sp6_bundle_dtos.py`](../../src/superbrain/application/_sp6_bundle_dtos.py), [`_sp6_bundle_privacy.py`](../../src/superbrain/application/_sp6_bundle_privacy.py#L325-L388), [`_sp6_bundle_helpers.py`](../../src/superbrain/application/_sp6_bundle_helpers.py#L83-L276), [`sp6_public_bundle.py`](../../src/superbrain/application/sp6_public_bundle.py#L107-L400), [`publish_approved_bundle`](../../src/superbrain/domain/improvement/public_bundle/exporter.py#L337-L401), [`test_sp6_public_bundle_oracle.py`](../../tests/domain/test_sp6_public_bundle_oracle.py), [`sp6-public-bundle-revocation.md`](../design/sp6-public-bundle-revocation.md), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L239-L326):
- Extracted `_sp6_bundle_paths.py` (`146L`) and `_sp6_bundle_dtos.py` (`232L`) keeping all Stream C modules `<= 500` lines; unified manifest/revocation privacy checks in `_sp6_bundle_privacy.py:325-378` (`assert_revocation_entry_privacy_clean` + `assert_manifest_privacy_clean`), shared by both `assert_archive_privacy_clean` and `are_observed_manifests_privacy_clean` (`_sp6_bundle_helpers.py:162-210`, `R23_C6`).
- Switched `publish_public_bundle_checked` confirmation to strict `(res_em := emit_fn(arch)) is True` (`sp6_public_bundle.py:242`, `R23_C8`), and implemented `classify_publish_exception` (`_sp6_bundle_helpers.py:213-229`, `R23_C9`) catching `TimeoutError`/`OSError`/`RuntimeError` after intent staging/commit so `intent_commit_uncertain` (`persistence_error`) and `maybe_exported_after_crash` (`transport_error` or `.code.value`) retain `PublishLifecycleOutcome` (`export_id` intact) while sanitizing DTO `export_id` (`round23_cd.py:289-328`).
- Applied batch-wide `collect_candidates_forbidden_tokens` across readiness (`sanitize_candidate_public_name` + `extra_forbidden_tokens`), ledger (`query_revocation_ledger(..., known_candidates=...)`), reconcile (`reconcile_public_bundle_history` clearing `destination=None`, `public_skill_ids=()`, `revoked_public_ids=()` on leak), and publish `safe_eid`.
- Updated `test_sp6_public_bundle_oracle.py` to assert fixture-derived Case 104 states and exact component quarantine propagation on subsequent manifests, and reconciled `sp6-public-bundle-revocation.md` (`5ee49dae`, closing `C-P2-2`: optional `on_export_completed` -> `MAYBE_EXPORTED`, strict `emit_fn(...) is True`, oracle snapshot callbacks vs §7.1 production WAL/network persistence prerequisites, and 5-field `writer.lock` list).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Strict `is True` confirmation + `classify_publish_exception` preserves `PublishLifecycleOutcome` & `export_id` across `TimeoutError`/`OSError`/commit-hook failures (`R23_C8`, `R23_C9`). |
| 2. Restore, rollback and migration rewind state | holds | Post-crash `MAYBE_EXPORTED` intents carry full `skills` closures for deterministic reconciliation. |
| 3. Old binaries, old data, version fences | holds | `_sp6_bundle_dtos.py` and archive checks validate manifest/archive versions ahead of serialization. |
| 4. Every path to the same invariant | fixed here | `assert_archive_privacy_clean` and `are_observed_manifests_privacy_clean` execute identical `assert_manifest_privacy_clean` + `assert_revocation_entry_privacy_clean` logic (`R23_C6`). |
| 5. Concurrency, shutdown and cutoffs | holds | Linear `O(N)` privacy path checks (`_sp6_bundle_paths.py`, `146L`) preserve bounded execution. |
| 6. Authority, identity and scope | holds | Internal `PublishLifecycleOutcome.export_id` stays intact for recovery while outward DTOs redact leaked identifiers. |
| 7. Fail closed at limits and on the unknown | fixed here | Non-`True` (`None`, `1`) emit returns, persistence errors, and `TimeoutError`/`OSError` stay `completed=False` / `MAYBE_EXPORTED` (`R23_C8`, `R23_C9`). |
| 8. What actually left, and to whom | fixed here | Revocation path privacy parity (`round23_cd.py:248-260`) and cross-candidate `collect_candidates_forbidden_tokens` scrubbing prevent secret leakage across all 4 projections (`C-P1-5`, `C-P1-7`). |
| 9. The world outside the daemon | fixed here | Transport exceptions retain reconcileable `MAYBE_EXPORTED` tracking without dropping external transmission possibility; doc separates oracle callbacks from real transport persistence (`C-P2-2`). |
| 10. Evidence and oracles | fixed here | Fixture-driven Case 104 tests, `round23_cd.py:246-328`, and `R23_C6,C8,C9` mutation kills verified. |
| 11. The document agrees with itself | fixed here | Reconciled `sp6-public-bundle-revocation.md` §5.1, §6, §7.1, §8 (`on_export_completed` optional, 5 HWM fields, oracle vs production persistence). |

---

## Stream D & Boundary Findings (`codex-review-r23-d.md`)

### `R23-D-P1-1` & `R23-D-P1-2`: C6 Phase-2 vs Phase-3 Approval Separation & Atomic `issue_recovery_grant`

#### 1. Invariant
Every Phase-3 `apply` or `issue_recovery_grant` turn—including `c6` `skill_activate`/`skill_promote`/`skill_publish`—must validate a Phase-3 challenge domain-separated from Phase-2 `challenge_preview` (with distinct nonce and verified Phase-2 `apr-rcpt-` origin) and consume the one-time approval nonce atomically only after `RecoveryGrant` construction succeeds.

#### 2. Sibling Sweep
Checked [`expected_phase2_receipt_id`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L29-L32) & [`expected_phase3_resource_digests`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L46-L70), [`validate_apply_grant_binding`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L205-L269) & [`verify_apply_approval`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L272-L320), [`issue_recovery_grant`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L248-L290) & [`apply_proposal`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L346-L407), [`build_apply_challenge`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L472-L496), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`test_sp6_review_round22_cd.py`](../../tests/domain/test_sp6_review_round22_cd.py), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L329-L400):
- Added `expected_phase2_receipt_id(record)` (`_drift.py:29-32`) and `expected_phase3_resource_digests(record)` (`_drift.py:35-56`, domain-separating `RESERVED_SKILL_SCOPE_DIGEST_NAME = "skill_scope"` via `digest_bytes(canonical_json({"phase": "apply", "proposal_id": ..., "approval_receipt_id": ..., "scope": ...}))` within `<= 1024`, `R23_D1`).
- Extended `build_apply_challenge(record, nonce=..., now=...)` (`oracle.py:460-488`) to generate C6 Phase-3 challenges (`ProposalStatus.APPROVED`, valid `expected_phase2_receipt_id`, `expected_phase3_resource_digests`), and moved shared `verify_apply_approval(..., consume_nonce=True)` into `_drift.py:231-275`, enforcing `record.approval_receipt_id == expected_phase2_receipt_id(record)` (`R23_D3`), `expected_phase3_resource_digests`, and `apply_approval.nonce != record.challenge_preview.nonce` (`R23_D2`).
- Hardened `issue_recovery_grant` (`oracle.py:245-285`) to check `len(live.policy.active_recovery_grants) > 1024`, `any(g.journal_id == journal_id ...)` (`R23_D5`), live drift, and `verify_apply_approval(..., consume_nonce=False)` (`R23_D4`), construct `RecoveryGrant`, and ONLY THEN add `apply_approval.nonce` to `consumed_nonces` (`round23_cd.py:374-400` verifies failed `journal_id="bad/id"`, `active="yes"`, and duplicate `journal_id` leave `consumed_nonces` empty and permit valid retry).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Nonce consumption moves strictly AFTER `RecoveryGrant` construction/validation succeeds, preventing leaked nonces on invalid grant attempts (`R23_D4`, `R23_D5`). |
| 2. Restore, rollback and migration rewind state | holds | `expected_phase2_receipt_id`, `trust_generation`, and `restore_epoch` stay checked at approve, grant issuance, and apply. |
| 3. Old binaries, old data, version fences | holds | `apr-rcpt-` vs `apply-rcpt-` origin binding prevents forged or cross-proposal Phase-2 receipts from passing Phase-3 (`R23_D3`). |
| 4. Every path to the same invariant | fixed here | `apply_proposal`, `issue_recovery_grant`, and `validate_apply_grant_binding` share `verify_apply_approval`, `expected_phase2_receipt_id`, and `expected_phase3_resource_digests` across `skill_activate`, `skill_promote`, and `skill_publish` (`R23_D1..D3`). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Single-use Phase-3 nonce distinct from Phase-2 nonce + duplicate `journal_id` check prevents double issuance (`R23_D2`, `R23_D5`). |
| 6. Authority, identity and scope | fixed here | Phase-2 `challenge_preview` (even with fresh nonce) and Phase-2 nonce reuse on Phase-3 payload are rejected across direct apply and `issue_recovery_grant` (`R23_D1`, `R23_D2`). |
| 7. Fail closed at limits and on the unknown | fixed here | Forged `approval_receipt_id`, bad `journal_id`, invalid `active`, duplicate `journal_id`, and Phase-2 replays fail closed without consuming nonces. |
| 8. What actually left, and to whom | holds | C6 Phase-3 oracle simulates `skill_head_updated=True` with zero checkout/egress mutations. |
| 9. The world outside the daemon | holds | `detect_policy_and_target_drift` runs before grant minting and apply (`oracle.py:259,373`). |
| 10. Evidence and oracles | fixed here | Updated `test_sp6_proposal_oracle.py`, `round19_cd.py`, `round22_cd.py`, and `round23_cd.py:331-400`; `R23_D1..D5` killed cleanly. |
| 11. The document agrees with itself | fixed here | Synced `sp6-change-proposal-oracle.md` §1/§3/§6 (`build_apply_challenge`, `expected_phase3_resource_digests`, atomic `issue_recovery_grant`). |

---

### `R23-D-P2-1`..`P2-5`: Pre-Iteration Cardinality Caps, Matrix/Twin Semantic Parity, Bidirectional `C <-> D` Isolation, Grant E2E & Spec-Accurate Persistence Attribution

#### 1. Invariant
Every bounded collection (`<= 1024` resources, targets, or grants; `<= 1023` C6 text-only inputs) must check cardinality before element type/sort loops, fixture parity suites must enforce exact expected matrix resources, same-component negative twins, and strict boolean loading, E2E and bidirectional `C <-> D` tests must isolate single-field/state controls while driving Phase-3 to completion, and documentation must attribute physical checkout/journal persistence to SP1 Phase 3 per the system spec.

#### 2. Sibling Sweep
Checked [`_grant.py`](../../src/superbrain/domain/improvement/proposal_gen/_grant.py#L45-L55), [`proposal_gen/models.py`](../../src/superbrain/domain/improvement/proposal_gen/models.py#L331-L369), [`_drift.py`](../../src/superbrain/domain/improvement/proposal_gen/_drift.py#L35-L248), [`generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L206-L324), [`apply_proposal`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L346-L407) & [`evaluate_end_to_end_oracle`](../../src/superbrain/domain/improvement/proposal_gen/oracle.py#L410-L469), [`test_sp6_proposal_oracle.py`](../../tests/domain/test_sp6_proposal_oracle.py), [`valid_and_evidence_cases.json`](../../tests/fixtures/sp6/proposal_gen/valid_and_evidence_cases.json), [`drift_and_q25_cases.json`](../../tests/fixtures/sp6/proposal_gen/drift_and_q25_cases.json), [`sp6-change-proposal-oracle.md`](../design/sp6-change-proposal-oracle.md), and [`test_sp6_review_round23_cd.py`](../../tests/domain/test_sp6_review_round23_cd.py#L402-L498):
- Reordered length `> 1024` / `+ 1 > 1024` checks BEFORE `any(...)` element checks and `sorted(...)` across `_grant.py:45-52` (`R23_D6`), `models.py:360-365`, `_drift.py` (`expected_phase3_resource_digests`, `detect_policy_and_target_drift`, `matches_approval_message`, `validate_apply_grant_binding`), and `generator.py` (`round23_cd.py:402-434` tests `1024`/`1025` non-typed sentinels, C6 text-only `1023`/`1024` bypass cap, drift pre-sort cap, and bypassed-policy grant cap).
- Hardened `oracle.py:440-456` (`evaluate_end_to_end_oracle`) to register grants on `not grant_active or grant_trust_generation is not None` (`R23_D7`, `R23_D8`), isolating `grant_active=False` and `grant_trust_generation=1` cleanly against registered snapshots (`round23_cd.py:435-439` + direct `apply_proposal(..., grant_active=False)` & `grant_trust_generation=1` at `round23_cd.py:364-367,390-393`).
- Strengthened `test_sp6_proposal_oracle.py` (`_sb` strict bool checks, `_ALLOWED_EXPECTED_KEYS`, exact `affected_resources` on all 12 `eligibility_matrix.json` rows, same-component negative `twin_of` pointers across all 61 fixture cases preserving only intentional `DEC-SP6-P02` contrast).
- Added bidirectional `C <-> D` single-field isolation (`round23_cd.py:442-500`) running Stream D `c6-dynamic-publish-public` through Phase-3 `skill_head_updated=True`, verifying `D -> C` single-field rejections (`subject_id`, `resource_digests`, `action+recovery_scope`) with `0` uploads/commits alongside clean positive twin, AND verifying `C -> D` Phase-2 & single-field Phase-3 rejections without consuming Stream D nonces.
- Updated `sp6-change-proposal-oracle.md` (`cf0a9672`) and `sp6-handover-ledger.md` (`38fe1419`) to assign physical checkout writes & `ApplyJournal`/`ApplyTurnIntent` persistence to **SP1 Phase 3 (`ReviewApplyService`)** per spec §§11, 15 (closing `D-P2-5`).

#### 3. Lens Table

| Lens | Status | Notes |
| --- | --- | --- |
| 1. Crash between two durable steps | fixed here | Accurately scopes `ApplyJournal`/checkout writes to SP1 Phase 3 while SP6 Phase-3 oracle emits deterministic flags and enforces registered grant `active`/generation checks (`R23_D7`, `R23_D8`). |
| 2. Restore, rollback and migration rewind state | holds | Isolated `grant_trust_generation` stale-generation checks verify post-restore invalidation cleanly (`R23_D8`). |
| 3. Old binaries, old data, version fences | holds | Strict JSON `_sb` loader rejects string/int bool coercions in fixtures; oversized tuple sentinels fail before element coercion (`R23_D6`). |
| 4. Every path to the same invariant | fixed here | Pre-iteration `> 1024` limits hold uniformly across `_grant.py`, `PolicySnapshot`, `_drift.py`, and `generator.py` (incl. `1023` C6 text-only bypass). |
| 5. Concurrency, shutdown and cutoffs | fixed here | Bounded caps fail in $O(1)$ length check ahead of `O(N log N)` sorting (`round23_cd.py:402-434`). |
| 6. Authority, identity and scope | fixed here | Bidirectional `C <-> D` tests confirm Stream C and Stream D `SKILL_PUBLISH` approvals cannot cross-authorize even on single-field swaps. |
| 7. Fail closed at limits and on the unknown | fixed here | `1024+1` sentinels, `1024` C6 text-only resources, unknown JSON expected keys, non-bool flags, and `grant_active=False` all fail closed (`R23_D6..D8`). |
| 8. What actually left, and to whom | fixed here | `D -> C` single-field rejections record `0` registry bundles & `0` intent commits, while valid Stream C approval commits cleanly. |
| 9. The world outside the daemon | holds | `ReviewApplyService.create_proposal` Q25 & zero-disk-write tests remain verified; physical apply belongs to SP1 Phase 3. |
| 10. Evidence and oracles | fixed here | `test_sp6_proposal_oracle.py` (12-row `affected_resources` + 61 same-component twins), `round23_cd.py:402-500`, `PART 1A D1/D2`, and `R23_D6..D8` kills verified. |
| 11. The document agrees with itself | fixed here | Synced `sp6-change-proposal-oracle.md`, `sp6-handover-ledger.md`, and Round-22 Errata (`D-P2-5`). |

---

## Errata on Round-22 Fix Notes & Handover Ledger (Audited in Round 23)

1. **`2026-12-06-sp6-round22-fix-notes.md:52` (`round20_ab.py` causal downgrade & clean twin claim):** Line `52` overstated `round20_ab.py:243-261` as proving a `multi_user >= 30/arm` causal downgrade on `PARTIAL`-only conflict; Round 23 closed that gap directly in [`test_sp6_review_round23_ab.py`](../../tests/domain/test_sp6_review_round23_ab.py#L188-L208) (`32+32` `MULTI_USER` cohort downgraded solely by `PARTIAL` `conflicting_task_outcomes` in both input orders), alongside [`test_sp6_review_round20_ab.py`](../../tests/domain/test_sp6_review_round20_ab.py#L374-L386)'s clean 2-delivery `(False, False)` `HOLDOUT` twin paired against `base_h`.
2. **`2026-12-06-sp6-round22-fix-notes.md:319` (`generator.py:283` -> `284`):** `_generate_static`'s `+1 > _MAX_RESOURCES` closure guard on `32855fc4` resided at [`generator.py`](../../src/superbrain/domain/improvement/proposal_gen/generator.py#L284).
3. **`sp6-handover-ledger.md:24, 147-151, 301`:** Corrected Round-22 added-file sum (`49` historical `.py`/fix-notes; `95` total SP6 files in Round 23 = `55` `.py` + `12` fixtures + `5` design/ledger + `23` fix-notes), aligned `A-P1`/`A-P5` prose verbatim with `sp6_report.py:298-311`, attributed physical checkout writes/`ApplyJournal` to SP1 Phase 3 (`D-P2-5`), and distinguished summary fix-note listings from full tracebacks/diffs in session mutation receipt artifacts.

---

## Verification, Pre-Fix RED & Mutation Receipts (`COMMIT1_R23_SHA = 102dfb156f960408e71f9ce949a4b597b72848c2`)

- **Environment:** `Windows | Python 3.14.7 | ruff 0.17.3 | mypy 2.4.1 | pytest 9.2.0 | import-linter 2.15`
- **Pinned Design Document & JSON Fixture Blob SHAs (`git hash-object`, Commit R23-2 snapshot `5dfbfd8d`):**
  - `docs/design/sp6-change-proposal-oracle.md`: `cf0a96722a36a1fef62dc913a028c6b22b83247c` (`112` lines)
  - `docs/design/sp6-holdout-design.md`: `0494603f8e7aeb3392aa32f02848ca8031bab2a4` (`118` lines)
  - `docs/design/sp6-metrics-report-oracle.md`: `585b479eb41e4c20855c0b66fb0df3899e4b7b66` (`831` lines)
  - `docs/design/sp6-public-bundle-revocation.md`: `5ee49dae890d22f778d849242d124c02064d7123` (`186` lines)
  - `docs/design/sp6-handover-ledger.md`: `baac5b267f1f8b0ed7902fce0b130688a0ac344a` (`302` lines)
  - `12` JSON fixtures at `102dfb15`:
    - `causal_gates_positive_and_negative_twins.json`: `a085d5ab6d75d2d6aff13b12ce1732713ae56a94` (`20738` lines)
    - `edge_invariants_restore_epoch_and_dedup.json`: `a578928c6a6b0edb6d04630a6ad7784db368aeea` (`10231` lines)
    - `option_comparison_multi_lesson_multi_delivery.json`: `425535e772d339bf9f295e7f588059d817b9fa5a` (`1866` lines)
    - `funnel_retries_and_dups.json`: `4195d74b09b4904c2932f429170d5a9c7d32d143` (`469` lines)
    - `jev_cost_approvals_durability.json`: `77d0f12fd15f36de88f766ae82787dfdda74edea` (`327` lines)
    - `local_file_pin_restore_epochs.json`: `95ae1fdfee029ddfd625f8cf057a9f46b629823f` (`451` lines)
    - `passive_missing_capture_flags.json`: `9f8551aeada0a3e8faf21652f307a8801997601e` (`269` lines)
    - `drift_and_q25_cases.json`: `5d5012a896b3e22599066a49df4b397cea1c7c85` (`759` lines)
    - `eligibility_matrix.json`: `c7f1b3e756c9290c43702dfd8f46a5cf0b244d8f` (`287` lines)
    - `valid_and_evidence_cases.json`: `a44336647b3b63f9eb47a819ee8e3243f1c9ceed` (`1146` lines)
    - `manifest_and_rights_cases.json`: `9c56f021fb1dbd2fa04bb124924e78fdb53feb18` (`2514` lines)
    - `revocation_crash_restore_cases.json`: `c0032f3824337ab49cbcb2420b8277eefb6b9a42` (`241` lines)
- **`PRE_FIX_RED` Receipts (`32855fc4:src` copied to isolated temp tree, zero repo edits):**
  - `PART 1A` (`15/15` pure behavioral RED probes using baseline APIs): `A1_discover_redaction_isol=RED(claimed=0)`, `A2_patch_principal_ambig=RED(p_ack=1)`, `A3_nonfinite_lesson=RED(accepted_nan)`, `B1_suspended_cand=RED(accepted_suspended_excluded)`, `B2_inactive_itt=RED(excl=0,itt_show=1)`, `B3_holdout_leak_rate=RED(rate=2.0)`, `B4_delivery_envelope=RED(accepted_contradiction)`, `B5_manski_sign=RED(causal_benefit_supported=True)`, `C1_o1_compat_subject=RED(o1_compat_ignored)`, `C2_meta_revocation_epoch=RED(epoch=1->2)`, `C3_exported_empty_skills=RED(accepted_empty_exported)`, `C4_cross_cand_readiness=RED(leaked=...)`, `C5_transport_timeout=RED(raised TimeoutError: net)`, `D1_c6_phase2_apply=RED(phase2_challenge_accepted_at_apply)`, `D2_atomic_grant_nonce=RED(leaked_nonce={'n-gr'})` -> `BEHAVIORAL_RED_COUNT=15/15`.
  - `PART 1B` (`32855fc4:src` on Round-23 tests): `test_sp6_review_round23_ab.py` **exit=2 (`1 error in 0.50s`)**; `test_sp6_review_round23_cd.py` **exit=1 (`4 failed in 0.29s`)**.
  - `PART 1C` (`102dfb15:src` on Round-23 tests): **exit=0 (`8 passed in 1.75s`)**.
- **`34/34` Strict Single-Site Behavioral Mutations on `102dfb15:src` (`cnt == 1` per file, zero non-behavioral exceptions, `survived=[]`):**
  - **Stream A (`8/8` -> `test_sp6_review_round23_ab.py`):** `R23_A1` (`work_d`->`all_d` in `calculator.py`), `R23_A2` (`_is_red(r...)`->`False` in `calculator.py`), `R23_A3` (unlinked claim redaction bypass in `calculator.py`), `R23_A4` (obs explicit `delivery_id` redaction bypass in `calculator.py`), `R23_A5` (`redacted_by_delivery` lookup->`False` in `_funnel_helpers.py`), `R23_A6` (cross-principal ACK borrowing in `_funnel_helpers.py`), `R23_A7` (multi-principal `len(pids)==1`->`pids` in `_funnel_helpers.py`), `R23_A8` (`item.__post_init__()`->`pass` in `metrics/__init__.py`).
  - **Stream B (`9/9` -> `test_sp6_review_round23_ab.py`):** `R23_B1` (lifecycle arg `None` in `holdout/models.py`), `R23_B2` (`validate_delivery_envelope`->`pass` in `holdout/models.py`), `R23_B3` (`m_lo > config.benefit_margin` removed in `evaluator.py`), `R23_B4` (`m_hi < -config.harm_margin` removed in `evaluator.py`), `R23_B5` (`is_inact = False` in `evaluator.py`), `R23_B6` (`mixed_holdout_leak_tasks` branch disabled in `evaluator.py`), `R23_B7` (`lifecycle_state` tie-break dropped in `_classify.py`), `R23_B8` (`consistent_with_prior_task_delivery` tie-break dropped in `_classify.py`), `R23_B9` (`range(max(1, v_seq - cooldown), v_seq)`->`range(1, v_seq)` in `simulator.py`).
  - **Stream C (`9/9` -> `test_sp6_review_round23_cd.py`):** `R23_C1` (`k != p.repo_id` dropped in `_reconcile.py`), `R23_C2` (`compatible_resource_licenses`->`[]` in `_reconcile.py`), `R23_C3` (`_require_policy_v2`->`return None` in `revocation.py`), `R23_C4` (`added_marker_count < required_new_markers`->`False` in `_reconcile.py`), `R23_C5` (`raw != 1`->`raw not in (1, 9)` in `_schema.py`), `R23_C6` (`assert_revocation_entry_privacy_clean`->`pass` in `_sp6_bundle_helpers.py`), `R23_C7` (`policy.security_epoch < lock.security_epoch_hwm` dropped in `revocation.py`), `R23_C8` (`is True`->`bool(...)` in `sp6_public_bundle.py`), `R23_C9` (`BrainError` removed in `classify_publish_exception` in `_sp6_bundle_helpers.py`).
  - **Stream D (`8/8` -> `test_sp6_review_round23_cd.py`):** `R23_D1` (C6 Phase-3 `skill_scope` re-hash bypassed in `_drift.py`), `R23_D2` (`apply_approval.nonce == challenge_preview.nonce` check dropped in `_drift.py`), `R23_D3` (`expected_phase2_receipt_id` check disabled in `_drift.py`), `R23_D4` (`consume_nonce=True` before `RecoveryGrant` construction in `oracle.py`), `R23_D5` (`duplicate_recovery_grant_journal_id` check disabled in `oracle.py`), `R23_D6` (`len > _MAX_GRANT_ITEMS` swapped after `any(...)` in `_grant.py`), `R23_D7` (`not grant_active` dropped in `_drift.py`), `R23_D8` (`eff_gen != trust_generation` dropped in `oracle.py`).
- **Commit R23-1 (`102dfb156f960408e71f9ce949a4b597b72848c2`) 4-Gate Check (`SP6_PY_COUNT=55`, `OVER500=[]`, `tests/domain/__init__.py exists: False`, `FORBIDDEN_DIFF=''`):**
  - `uv run --locked ruff check ...` (`55` SP6 `src` + `21` `test_sp6_*.py` files) -> `rc=0` (`All checks passed!`)
  - `uv run --locked lint-imports` -> `rc=0` (`Contracts: 2 kept, 0 broken`; `Analyzed 215 files, 1346 dependencies`)
  - `uv run --locked mypy ...` -> `rc=0` (`Success: no issues found in 34 source files`)
  - `uv run --locked pytest -q tests/architecture/test_imports.py <21 test_sp6_*.py>` (`22` files) -> `rc=0` (**`130 passed, 11 warnings in 22.08s`**; `0` SP6 warnings)
- **Commit R23-2 (`docs/` only) Post-Commit Check:** `git diff 102dfb156f960408e71f9ce949a4b597b72848c2..HEAD -- src/ tests/` empty; `check_docs_portability.py` -> `ALL_DOCS_PORTABLE_AND_VALID=True`; `uv run --locked graphify update .` clean (`graphify-out/` untracked).
